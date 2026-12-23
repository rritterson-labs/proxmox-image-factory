"""No actual guest tools, network traffic, upgrades or disk operations."""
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
        self.stub("getent", 'echo "192.0.2.1 STREAM fixture"')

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
            self.assertIn("archive.ubuntu.com security.ubuntu.com", args)
            self.assertIn("--append-line /etc/hosts:192.0.2.1 archive.ubuntu.com", args)
            self.assertIn("mv -f /etc/hosts.factory-original /etc/hosts", args)
            self.assertEqual("registry.npmjs.org" in args, profile == "ubuntu-codex")
            self.assertLess(args.index("getent ahostsv4"), args.index("APT::Update::Error-Mode=any"))
            packages = args.split("--force-confnew install ")[1].split(" --")[0].split()
            for tool in ("build-essential", "golang-go", "npm"):
                self.assertEqual(tool in packages, profile == "ubuntu-codex")
            self.assertEqual("image-factory-install-codex" in args, profile == "ubuntu-codex")
            self.assertNotIn("examples/access", args)
            self.assertIn(f"--write /etc/image-factory-profile:{profile}", args)
            uploads = args.split("--upload ")[1:]
            self.assertEqual(len(uploads), 4 if profile == "ubuntu-codex" else 2)
            for upload in uploads:
                dest = upload.split(" --run-command")[0].rsplit(":", 1)[1]
                mode = "0644" if dest.endswith(".cfg") else "0755"
                self.assertIn(f"--run-command chown 0:0 -- '{dest}' --chmod {mode}:{dest}", upload)

    def test_package_probe(self):
        disk = self.work / "fixture"
        disk.touch()
        subprocess.run(["/bin/bash", str(SCRIPTS / "customize.sh"), str(disk),
                        "--check-packages"], env=self.env, check=True)
        args = self.log.read_text()
        self.assertIn("--network", args)
        self.assertIn("APT::Update::Error-Mode=any", args)
        self.assertIn("apt-get -s install", args)
        self.assertIn("golang-go", args)
        self.assertNotIn("--upload", args)
        self.assertNotIn(" upgrade", args)

    def test_invalid_profile(self):
        self.assertNotEqual(self.customize("../../other").returncode, 0)
        self.assertFalse(self.log.exists())

    def test_failure_propagates(self):
        self.stub("virt-customize", "exit 19")
        self.assertEqual(self.customize("ubuntu-codex").returncode, 19)

    def first_boot(self, fail="", profile="ubuntu-codex", installer=True):
        (self.work / "profile").write_text(profile)
        self.stub("apt-get", '[[ -z "$FAIL" || "$*" != *"$FAIL"* ]]')
        if installer:
            self.stub("refresh", 'echo refresh >> "$LOG"; [[ "$FAIL" != refresh ]]')
        script = (SCRIPTS / "first-boot.sh").read_text()
        script = script.replace("/etc/image-factory-profile", str(self.work / "profile"))
        script = script.replace("/usr/local/sbin/image-factory-install-codex", str(self.work / "refresh"))
        script = script.replace("/run/image-factory-upgraded", str(self.work / "done"))
        return subprocess.run(["/bin/bash", "-c", script], env=dict(self.env, FAIL=fail), capture_output=True)

    def test_first_boot_order(self):
        self.assertEqual(self.first_boot().returncode, 0)
        log = self.log.read_text()
        self.assertLess(log.index("update"), log.index("full-upgrade"))
        self.assertLess(log.index("full-upgrade"), log.index("refresh"))
        self.assertTrue((self.work / "done").exists())

    def test_base_without_cli(self):
        self.assertEqual(self.first_boot(profile="ubuntu-base", installer=False).returncode, 0)
        self.assertIn("full-upgrade", self.log.read_text())
        self.assertTrue((self.work / "done").exists())

    def test_missing_installer_blocks_codex(self):
        self.assertNotEqual(self.first_boot(installer=False).returncode, 0)
        self.assertFalse((self.work / "done").exists())

    def test_non_executable_installer_blocks_codex(self):
        (self.work / "refresh").write_text("exit 0")
        (self.work / "refresh").chmod(0o644)
        self.assertNotEqual(self.first_boot(installer=False).returncode, 0)
        self.assertFalse((self.work / "done").exists())

    def test_unknown_profile_blocks_bootstrap(self):
        self.assertNotEqual(self.first_boot(profile="other").returncode, 0)
        self.assertFalse(self.log.exists())
        self.assertFalse((self.work / "done").exists())

    def test_failures_block_success(self):
        for step in ("update", "full-upgrade", "refresh"):
            with self.subTest(step=step):
                self.assertNotEqual(self.first_boot(step).returncode, 0)
                self.assertFalse((self.work / "done").exists())

    def test_floating_codex(self):
        script = (SCRIPTS / "install-codex.sh").read_text()
        self.assertIn("@openai/codex@latest", script)
        self.assertIn("codex --version", script)
