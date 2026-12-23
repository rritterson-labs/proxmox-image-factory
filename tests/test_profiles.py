"""No actual guest tools, network traffic, upgrades or disk operations."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


class Profiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.log = self.work / "log"
        self.env = {"PATH": str(self.work), "LOG": str(self.log)}
        for name in ("dirname", "touch"):
            (self.work / name).symlink_to("/usr/bin/" + name)
        self.stub("virt-customize")

    def stub(self, name, body=":"):
        path = self.work / name
        path.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "$LOG"\n' + body + "\n")
        path.chmod(0o700)

    def customize(self, profile):
        disk = self.work / "fixture with spaces"
        disk.write_text("text only")
        return subprocess.run(
            ["/bin/bash", str(SCRIPTS / "customize.sh"), str(disk)],
            env=dict(self.env, PROFILE=profile), capture_output=True, text=True,
        )

    def test_profiles(self):
        for profile in ("ubuntu-base", "ubuntu-codex"):
            result = self.customize(profile)
            self.assertEqual(result.returncode, 0, result.stderr)
            args = self.log.read_text()
            self.log.unlink()
            self.assertIn("--format qcow2", args)
            self.assertIn("/var/lib/cloud/scripts/per-instance/10-image-factory", args)
            self.assertIn("qemu-guest-agent", args)
            for tool in ("build-essential", "golang-go", "npm", "image-factory-install-codex"):
                self.assertEqual(tool in args, profile == "ubuntu-codex")
            self.assertNotIn("examples/access", args)

    def test_invalid_profile(self):
        self.assertNotEqual(self.customize("../../other").returncode, 0)
        self.assertFalse(self.log.exists())

    def test_failure_propagates(self):
        self.stub("virt-customize", "exit 19")
        self.assertEqual(self.customize("ubuntu-codex").returncode, 19)

    def first_boot(self, fail=""):
        self.stub("apt-get", '[[ -z "$FAIL" || "$*" != *"$FAIL"* ]]')
        self.stub("refresh", 'echo refresh >> "$LOG"; [[ "$FAIL" != refresh ]]')
        script = (SCRIPTS / "first-boot.sh").read_text()
        script = script.replace("/usr/local/sbin/image-factory-install-codex", str(self.work / "refresh"))
        script = script.replace("/run/image-factory-upgraded", str(self.work / "done"))
        return subprocess.run(["/bin/bash", "-c", script], env=dict(self.env, FAIL=fail))

    def test_first_boot_order(self):
        self.assertEqual(self.first_boot().returncode, 0)
        log = self.log.read_text()
        self.assertLess(log.index("update"), log.index("full-upgrade"))
        self.assertLess(log.index("full-upgrade"), log.index("refresh"))
        self.assertTrue((self.work / "done").exists())

    def test_failures_block_success(self):
        for step in ("update", "full-upgrade", "refresh"):
            with self.subTest(step=step):
                self.assertNotEqual(self.first_boot(step).returncode, 0)
                self.assertFalse((self.work / "done").exists())

    def test_floating_codex(self):
        script = (SCRIPTS / "install-codex.sh").read_text()
        self.assertIn("@openai/codex@latest", script)
        self.assertIn("codex --version", script)
