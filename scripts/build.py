"""Build and qualify one Ubuntu image in a new output directory."""
import argparse
import hashlib
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

if __package__:
    from . import build_candidate as builder
else:
    import build_candidate as builder

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("preflight", "source", "expand", "customize", "compress", "inspect",
          "manifest", "boot", "verify", "publish")


def utc():
    return datetime.now(timezone.utc).isoformat()


class PreflightError(Exception):
    """Only fixed, public error codes may be used here."""


def preflight(github, scratch):
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if not re.fullmatch("[0-9a-f]{40}", commit) or subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=all"]):
        raise PreflightError("unclean_checkout")
    if github:
        if os.environ.get("GITHUB_SHA") != commit or not os.environ.get("GITHUB_REF"):
            raise PreflightError("checkout_mismatch")
        for field in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"):
            if not re.fullmatch("[1-9][0-9]{0,19}", os.environ.get(field, "")):
                raise PreflightError("invalid_run_identity")
    else:
        # The existing manifest, guest and QGA probe use the same numeric identity.
        os.environ.update(GITHUB_SHA=commit, GITHUB_REF="local",
                          GITHUB_RUN_ID=str(secrets.randbelow(10**19 - 1) + 1),
                          GITHUB_RUN_ATTEMPT="1")
    if shutil.disk_usage(scratch).free < 8 * builder.GIB:
        raise PreflightError("scratch_space")
    for tool in ("curl", "gpg", "gpgv", "qemu-img", "qemu-system-x86_64",
                 "virt-customize", "genisoimage", "sha256sum"):
        if not shutil.which(tool):
            raise PreflightError("missing_" + tool)
    import guestfs  # noqa: F401 - verify the system Python binding before downloading
    accel = subprocess.check_output(["bash", "scripts/runner-accel.sh", "probe"],
                                    text=True).strip()
    if accel not in ("force_kvm", "force_tcg"):
        raise PreflightError("acceleration")
    os.environ.update(LIBGUESTFS_BACKEND="direct", LIBGUESTFS_BACKEND_SETTINGS=accel)
    return dict(commit=commit, run_id=os.environ["GITHUB_RUN_ID"],
                run_attempt=os.environ["GITHUB_RUN_ATTEMPT"], acceleration=accel)


def failure(exc):
    # Never persist exception text, command arguments, subprocess output or guest data.
    if isinstance(exc, PreflightError):
        return str(exc)
    if isinstance(exc, (KeyboardInterrupt, SystemExit)):
        return "interrupted"
    if isinstance(exc, subprocess.CalledProcessError):
        return "timeout" if exc.returncode == 124 else "command"
    if isinstance(exc, ImportError):
        return "missing_module"
    if isinstance(exc, OSError):
        return "io"
    if isinstance(exc, ValueError):
        return "validation"
    return "internal"


class Report:
    def __init__(self, path, profile, github):
        self.path = path
        self.path.mkdir()
        self.start = time.monotonic()
        self.data = dict(schema=1, profile=profile, origin="github" if github else "local",
                         started=utc(), status="running", failed_stage=None,
                         stages={name: {"status": "skipped"} for name in STAGES})

    def save(self):
        self.data["elapsed_seconds"] = round(time.monotonic() - self.start, 3)
        temp = self.path / ".results.tmp"
        temp.write_text(json.dumps(self.data, indent=2) + "\n")
        temp.replace(self.path / "results.json")

    @contextmanager
    def stage(self, name):
        item = self.data["stages"][name]
        start = time.monotonic()
        item.update(started=utc(), status="running")
        print(f"Starting {name}", flush=True)
        # Leave the checkout clean until the preflight Git check has run.
        if name != "preflight":
            self.save()
        try:
            yield
        except BaseException as exc:
            item.update(status="failed", category=failure(exc))
            if isinstance(exc, builder.ImageCheckError):
                print(f"Image check failed: {exc}", file=sys.stderr)
            if isinstance(exc, subprocess.CalledProcessError):
                item["exit_code"] = exc.returncode
            self.data.update(failed_stage=name, status="failed")
            raise
        else:
            item["status"] = "passed"
        finally:
            item["elapsed_seconds"] = round(time.monotonic() - start, 3)
            self.save()
            (self.path / f"{name}.log").write_text(json.dumps(item) + "\n")

    def finish(self):
        self.data["finished"] = utc()
        self.save()
        files = [self.path / "results.json", *sorted(self.path.glob("*.log"))]
        (self.path / "SHA256SUMS").write_text("".join(
            f"{builder.checksum(f)}  {f.name}\n" for f in files))
        verify(self.path)


def verify(bundle):
    builder.run("sha256sum", "--strict", "-c", "SHA256SUMS", cwd=bundle)


def bundle_digest(bundle, name):
    expected = {name, "manifest.json", "SHA256SUMS"}
    files = list(bundle.iterdir())
    builder.require({p.name for p in files} == expected and
                    all(p.is_file() and not p.is_symlink() for p in files),
                    "Unexpected candidate contents")
    data = (bundle / "SHA256SUMS").read_bytes()
    pattern = r"[0-9a-f]{64}  " + re.escape(name) + r"\n[0-9a-f]{64}  manifest[.]json\n"
    builder.require(re.fullmatch(pattern.encode(), data), "Incomplete candidate checksum list")
    return hashlib.sha256(data).hexdigest()


def qualify(profile, output, scratch, github=False):
    output.mkdir(mode=0o700)  # One writer per attempt. Never reuse even a failed run.
    report = Report(output / "diagnostics", profile, github)
    try:
        with report.stage("preflight"):
            report.data.update(preflight(github, scratch))
        name = builder.RUNNER_NAME if profile == builder.RUNNER else builder.NAME
        mode = "runner" if profile == builder.RUNNER else "firmware"
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            bundle = builder.build(Path(directory), profile, report.stage)
            with report.stage("boot"):
                pinned = bundle_digest(bundle, name)
                builder.run("bash", "tests/boot-uefi.sh", bundle / name, mode)
            with report.stage("verify"):
                builder.require(bundle_digest(bundle, name) == pinned, "Checksums changed during boot")
                verify(bundle)
                report.data["bundle_sha256sums"] = pinned
            with report.stage("publish"):
                # The destination can be a different filesystem. Verify its bytes
                # before exposing the final directory under the candidate name.
                with tempfile.TemporaryDirectory(dir=output, prefix=".pending-") as staging:
                    copy = shutil.copytree(bundle, Path(staging) / "bundle")
                    builder.require(bundle_digest(copy, name) == pinned, "Checksum copy mismatch")
                    verify(copy)
                    copy.rename(output / "candidate")
        report.data["status"] = "passed"
    except BaseException as exc:
        if not report.data["failed_stage"]:
            report.data.update(status="failed", failed_stage="workspace", category=failure(exc))
        raise
    finally:
        report.finish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=[builder.CODEX, builder.RUNNER])
    parser.add_argument("--output", type=Path, required=True, help="new directory in an existing parent")
    parser.add_argument("--scratch", type=Path, default=Path(tempfile.gettempdir()))
    parser.add_argument("--github", action="store_true", help="use the current Actions run identity")
    args = parser.parse_args()
    output, scratch = args.output.absolute(), args.scratch.resolve()
    os.chdir(ROOT)
    try:
        qualify(args.profile, output, scratch, args.github)
    except (Exception, KeyboardInterrupt) as exc:
        if isinstance(exc, RuntimeError):
            # Keep library diagnostics on the operator console, out of the report.
            print("Builder runtime failure:", ascii(str(exc))[:1500], file=sys.stderr)
        print(f"Build failed ({failure(exc)}). Check output access and diagnostics/results.json.",
              file=sys.stderr)
        return 1
    print("Candidate and diagnostics verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
