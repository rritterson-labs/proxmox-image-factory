"""Manual, single-use Linux builder. Run from a clean checkout on a disposable host."""
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import time

if __package__:
    from .verified_copy import IMAGE, prepare
else:
    from verified_copy import IMAGE, prepare

# https://ubuntu.com/docs/public-images/public-images-how-to/verify-image-checksum/
SIGNER = "D2EB44626FDDC30B513D5BB71A5D6C4C7DB87C81"
SOURCE = "https://cloud-images.ubuntu.com/releases/resolute/release/"
NAME = "ubuntu-codex-26.04-amd64.qcow2"
RUNNER = "ubuntu-runner"
CODEX = "ubuntu-codex"
RUNNER_NAME = "ubuntu-runner-26.04-amd64.qcow2"
RUNNER_FILES = Path(__file__).resolve().parents[1] / "profiles/runner"
GIB = 1024**3
SIZE = 32 * GIB


class ImageCheckError(ValueError):
    """A failed invariant described by the builder, never by the guest."""


def require(condition, message):
    if not condition:
        raise ImageCheckError(message)


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def fetch(url, path):
    run("curl", "--proto", "=https", "--proto-redir", "=https", "-fsSL",
        "--retry", "3", "--max-time", "900", "-o", path, url)


def download(work, disk):
    home = work / "gnupg"
    home.mkdir(mode=0o700)
    key = work / "signer.asc"
    fetch("https://keyserver.ubuntu.com/pks/lookup?op=get&search=0x" + SIGNER, key)
    gpg = ("gpg", "--no-options", "--homedir", home, "--batch")
    run(*gpg, "--import", key)
    ring = work / "ubuntu.gpg"
    run(*gpg, "--output", ring, "--export", SIGNER)
    require(ring.stat().st_size > 0, "Ubuntu signing key unavailable")
    for filename in ("SHA256SUMS", "SHA256SUMS.gpg", IMAGE):
        fetch(SOURCE + filename, work / filename)
    digest = prepare(work, ring, disk)
    (work / IMAGE).unlink()
    return digest


def check_disk(disk, *, final=False):
    info = json.loads(subprocess.check_output(
        ["qemu-img", "info", "--output=json", "-f", "qcow2", disk]))
    require(info["format"] == "qcow2" and "backing-filename" not in info,
            "Expected standalone QCOW2")
    size = info["virtual-size"]
    require(size == SIZE if final else 0 < size < SIZE, "Unexpected virtual size")
    run("qemu-img", "check", "-f", "qcow2", disk)


@contextmanager
def appliance(disk, readonly):
    import guestfs  # Ubuntu system Python, only needed by manual builds
    g = guestfs.GuestFS(python_return_dict=True)
    try:
        g.add_drive_opts(str(disk), format="qcow2", readonly=readonly)
        g.launch()
        yield g
        g.umount_all()
        g.shutdown()
    finally:
        g.close()


def grow_root(g):
    devices = g.list_devices()
    require(len(devices) == 1, "Expected one disk")
    device = devices[0]
    require(g.blockdev_getsize64(device) == SIZE and g.part_get_parttype(device) == "gpt",
            "Expected resized GPT disk")
    root = g.findfs_label("cloudimg-rootfs")
    require(g.vfs_type(root) == "ext4", "Expected ext4 root")
    number = g.part_to_partnum(root)
    last = max(g.part_list(device), key=lambda p: p["part_end"])
    require(number == last["part_num"], "Root is not the last physical partition")
    # Keep boot partitions, GUIDs and the root start sector intact.
    g.part_expand_gpt(device)
    end = (SIZE - 1024**2) // g.blockdev_getss(device) - 1
    g.part_resize(device, number, end)
    g.e2fsck(root, correct=True)
    g.resize2fs(root)


def expand(disk):
    run("qemu-img", "resize", "-f", "qcow2", disk, str(SIZE))
    with appliance(disk, False) as g:
        grow_root(g)


def inspect_efi(g):
    device, = g.list_devices()
    esp, = [p["part_num"] for p in g.part_list(device)
            if g.part_get_gpt_type(device, p["part_num"]).lower()
            == "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"]
    partition, = [p for p in g.list_partitions() if g.part_to_partnum(p) == esp]
    require(g.vfs_type(partition) == "vfat", "EFI System Partition must be FAT")
    g.mount_ro(partition, "/")
    require(g.is_file("/EFI/BOOT/BOOTX64.EFI") and g.filesize("/EFI/BOOT/BOOTX64.EFI") > 0,
            "Missing x64 UEFI fallback loader")
    g.umount_all()


def runner_release():
    version, digest = (RUNNER_FILES / "release").read_text().split()
    require(re.fullmatch(r"2[.]\d+[.]\d+", version) and re.fullmatch("[a-f0-9]{64}", digest),
            "Invalid runner release pin")
    return version, digest


def runner_archive(directory):
    version, digest = runner_release()
    filename = f"actions-runner-linux-x64-{version}.tar.gz"
    path = directory / filename
    fetch(f"https://github.com/actions/runner/releases/download/v{version}/{filename}", path)
    require(checksum(path) == digest, "Runner archive digest mismatch")
    return path


def generation():
    return "-".join(os.environ[key] for key in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))


def inspect_runner(g):
    version, digest = runner_release()
    require(g.cat("/etc/runner-release").split() == [version, digest], "Runner pin mismatch")
    require(g.cat("/etc/runner-generation").strip() == generation(), "Wrong generation")
    require(g.is_file("/opt/runner/bin/Runner.Listener"), "Runner missing")
    require(g.is_symlink("/etc/systemd/system/cloud-init.target.wants/runner-prepare.service"),
            "Bootstrap not enabled")
    for unit in ("ssh.service", "ssh.socket"):
        require(g.readlink("/etc/systemd/system/" + unit) == "/dev/null", "SSH not masked")
    for name in ("codex", "vmadmin", "ubuntu"):
        require(not any(line.startswith(name + ":") for line in g.cat("/etc/passwd").splitlines()),
                "Unexpected user")
    for pattern in ("/opt/actions-runner/*", "/var/lib/runner-guard/*", "/opt/runner/.runner*",
                    "/opt/runner/.credentials*", "/opt/runner/_work", "/opt/runner/_diag",
                    "/runner.tar.gz", "/usr/local/bin/codex", "/var/lib/cloud/scripts/per-instance/10-image-factory"):
        require(not g.glob_expand(pattern), f"Unexpected runner state matching {pattern}")
    kernels = sorted(Path(path).name for path in g.glob_expand("/usr/lib/modules/*")
                     if g.is_dir(path) and g.is_file(path + "/modules.dep"))
    require(kernels, "No installed runner kernel")
    return version, kernels


def inspect_root(g, profile=CODEX):
    root = g.findfs_label("cloudimg-rootfs")
    g.mount_ro(root, "/")
    stats = g.statvfs("/")
    require(stats["blocks"] * stats["frsize"] > 28 * GIB, "Root did not grow")
    require(stats["bavail"] * stats["frsize"] >= GIB, "Less than 1 GiB free in guest")
    require('VERSION_ID="26.04"' in g.cat("/etc/os-release"), "Unexpected Ubuntu release")
    require(g.cat("/etc/image-factory-profile").strip() == profile, "Wrong profile")
    files = (
        ("/etc/cloud/cloud.cfg.d/99-image-factory.cfg", 0o644),
        ("/etc/cloud/cloud.cfg.d/99-image-factory-codex.cfg", 0o644),
        ("/etc/systemd/user/codex-remote.service", 0o644),
        ("/usr/local/sbin/image-factory-install-codex", 0o755),
        ("/var/lib/cloud/scripts/per-instance/10-image-factory", 0o755),
    )
    if profile == RUNNER:
        files = [
            ("/etc/cloud/cloud.cfg.d/99-image-factory-runner.cfg", 0o644),
            ("/etc/systemd/system/qemu-guest-agent.service.d/runner.conf", 0o644),
            ("/etc/runner-release", 0o644),
            ("/usr/local/libexec/runner-ready", 0o755),
            ("/opt/actions-runner", 0o700), ("/var/lib/runner-guard", 0o700),
        ] + [("/etc/systemd/system/" + unit, 0o644) for unit in
             ("runner-prepare.service", "runner-inbox.service", "runner-inbox.path")]
    for path, mode in files:
        st = g.statns(path)
        require(st["st_uid"] == st["st_gid"] == 0 and st["st_mode"] & 0o7777 == mode,
                f"Unsafe ownership or mode on {path}")
    require(not g.cat("/etc/machine-id").strip(), "Machine ID present")
    for pattern in ("/etc/ssh/ssh_host_*_key", "/root/.ssh/*", "/home/*/.ssh/*",
                    "/root/.codex/auth.json", "/home/*/.codex/auth.json", "/home/*/.codex/app-server-daemon/*",
                    "/var/lib/cloud/instances/*", "/var/lib/cloud/seed/*/*",
                    "/var/lib/systemd/random-seed"):
        require(not g.glob_expand(pattern), f"Unexpected guest state matching {pattern}")
    if profile == RUNNER:
        return inspect_runner(g)
    version = g.cat("/var/lib/image-factory/codex-build-version").strip()
    require(version and g.is_file("/usr/local/bin/codex", followsymlinks=True),
            "Codex CLI missing")
    unit = "/etc/systemd/user/codex-remote.service"
    enabled = "/etc/systemd/user/default.target.wants/codex-remote.service"
    require(g.is_symlink(enabled) and g.realpath(enabled) == unit, "Remote startup unit disabled")
    return version


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def customize(disk, *, check_packages=False, profile=CODEX):
    # libguestfs 1.58 probes "passt --help" and selects QEMU user networking
    # when unavailable. Only change PATH for this child, never the host or disk.
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "passt"
        probe.write_text("#!/bin/sh\nexit 127\n")
        probe.chmod(0o700)
        env = dict(os.environ, PROFILE=profile,
                   PATH=directory + os.pathsep + os.environ["PATH"])
        if profile == RUNNER and not check_packages:
            env.update(RUNNER_ARCHIVE=str(runner_archive(Path(directory))),
                       RUNNER_GENERATION=generation())
        args = ["--check-packages"] if check_packages else []
        run("bash", "scripts/customize.sh", disk, *args, env=env)


def build(work, profile=CODEX, stage=nullcontext):
    require(profile in (CODEX, RUNNER), "Unknown candidate profile")
    name = RUNNER_NAME if profile == RUNNER else NAME
    start = time.monotonic()
    disk = work / "work.qcow2"
    with stage("source"):
        source_hash = download(work, disk)
        check_disk(disk)
    with stage("expand"):
        expand(disk)
    with stage("customize"):
        customize(disk, profile=profile)
    with stage("compress"):
        out = work / "candidate"
        out.mkdir()
        image = out / name
        run("qemu-img", "convert", "-f", "qcow2", "-O", "qcow2", "-c", disk, image)
    with stage("inspect"):
        check_disk(image, final=True)
        with appliance(image, True) as g:
            inspect_efi(g)
            version = inspect_root(g, profile)
    with stage("manifest"):
        manifest = dict(image=name, virtual_bytes=SIZE, file_bytes=image.stat().st_size,
                        sha256=checksum(image), architecture="amd64", ubuntu="26.04",
                        profile=profile, source=SOURCE + IMAGE,
                        source_sha256=source_hash, signer=SIGNER, commit=os.environ["GITHUB_SHA"],
                        ref=os.environ["GITHUB_REF"], acceleration=os.environ["LIBGUESTFS_BACKEND_SETTINGS"],
                        run_id=os.environ["GITHUB_RUN_ID"], run_attempt=os.environ["GITHUB_RUN_ATTEMPT"],
                        elapsed_seconds=round(time.monotonic() - start))
        if profile == RUNNER:
            runner_version, kernels = version
            manifest.update(runner=runner_version, kernel_releases=kernels,
                            runner_sha256=runner_release()[1], generation=generation())
        else:
            manifest.update(codex=version)
        meta = out / "manifest.json"
        meta.write_text(json.dumps(manifest, indent=2) + "\n")
        (out / "SHA256SUMS").write_text(
            f"{manifest['sha256']}  {name}\n{checksum(meta)}  manifest.json\n")
    return out


if __name__ == "__main__":
    raise SystemExit("Use /usr/bin/python3 -B scripts/build.py PROFILE --output NEW_DIRECTORY")
