"""Exercise the shared driver without a guest or network."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import build


class Portable(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "attempt"
        self.diag = self.out / "diagnostics"
        self.enterContext(patch.dict(os.environ, clear=False))

    def report(self):
        subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=self.diag, check=True)
        return json.loads((self.diag / "results.json").read_text())

    def test_metadata(self):
        commit = "a" * 40
        self.enterContext(patch.dict(sys.modules, guestfs=object()))
        self.enterContext(patch.object(build.shutil, "which", return_value=True))
        self.enterContext(patch.object(build.shutil, "disk_usage")).return_value.free = 20 * 1024**3
        os.environ.update(GITHUB_SHA=commit, GITHUB_REF="refs/heads/main",
                          GITHUB_RUN_ID="22", GITHUB_RUN_ATTEMPT="3")
        with patch.object(subprocess, "check_output", side_effect=[commit, b"", "force_kvm"]):
            self.assertEqual(build.preflight(True, self.root)["run_attempt"], "3")
            self.assertEqual(build.builder.generation(), commit + "-22-3")
        with patch.object(subprocess, "check_output", side_effect=[commit, b"", "force_tcg"]):
            self.assertEqual(build.preflight(False, self.root)["acceleration"], "force_tcg")
            self.assertRegex(build.builder.generation(), "^a{40}-[1-9][0-9]{0,18}-1$")
            self.assertEqual(os.environ["GITHUB_REF"], "local")
        with patch.object(subprocess, "check_output", side_effect=["b" * 40, b""]):
            with self.assertRaisesRegex(build.PreflightError, "checkout_mismatch"):
                build.preflight(True, self.root)

    def test_dirty_checkout(self):
        with patch.object(subprocess, "check_output", side_effect=["a" * 40, b"private"]):
            with self.assertRaises(build.PreflightError):
                build.qualify(build.builder.CODEX, self.out, self.root)
        self.assertEqual(self.report()["stages"]["preflight"]["category"], "unclean_checkout")
        self.assertFalse((self.out / "candidate").exists())

    def simulate(self, profile, boot):
        def fixture(work, profile, stage):
            for name in build.STAGES[1:7]:
                with stage(name):
                    pass
            image = work / (build.builder.NAME if profile == build.builder.CODEX
                            else build.builder.RUNNER_NAME)
            image.write_bytes(b"test")
            (work / "SHA256SUMS").write_text(f"{build.builder.checksum(image)}  {image.name}\n")
            return work

        original = build.builder.run

        def run(*args, **kwargs):
            if args[0] == "bash":
                return boot(*args[2:])
            return original(*args, **kwargs)

        with patch.object(build, "preflight", return_value={}), \
                patch.object(build.builder, "build", side_effect=fixture), \
                patch.object(build.builder, "run", side_effect=run):
            build.qualify(profile, self.out, self.root)

    def test_failure_is_sanitized(self):
        def fail(image, mode):
            self.assertEqual(mode, "runner")
            raise subprocess.CalledProcessError(124, ["private-value"], stderr=b"private-value")

        with self.assertRaises(subprocess.CalledProcessError):
            self.simulate(build.builder.RUNNER, fail)
        report = self.report()
        self.assertEqual(report["failed_stage"], "boot")
        self.assertEqual(report["stages"]["boot"]["category"], "timeout")
        self.assertEqual(report["stages"]["publish"]["status"], "skipped")
        self.assertFalse((self.out / "candidate").exists())
        for path in self.diag.iterdir():
            self.assertNotIn("private-value", path.read_text())

    def test_changed_disk_blocks_publication(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.simulate(build.builder.CODEX, lambda path, mode: path.write_bytes(b"changed"))
        self.assertEqual(self.report()["failed_stage"], "verify")
        self.assertFalse((self.out / "candidate").exists())

    def test_bad_destination_copy(self):
        original = build.shutil.copytree

        def corrupt(src, dest):
            result = original(src, dest)
            (dest / build.builder.NAME).write_bytes(b"corrupt")
            return result

        with patch.object(build.shutil, "copytree", side_effect=corrupt):
            with self.assertRaises(subprocess.CalledProcessError):
                self.simulate(build.builder.CODEX, lambda *args: None)
        self.assertEqual(self.report()["failed_stage"], "publish")
        self.assertEqual(list(self.out.iterdir()), [self.diag])

    def test_publish_once(self):
        self.simulate(build.builder.CODEX, lambda path, mode: self.assertEqual(mode, "firmware"))
        self.assertEqual(self.report()["status"], "passed")
        with self.assertRaises(FileExistsError):
            self.simulate(build.builder.CODEX, lambda *args: None)
        self.assertEqual((self.out / "candidate" / build.builder.NAME).read_bytes(), b"test")
