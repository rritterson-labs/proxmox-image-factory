import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from profiles.runner import ready
from scripts import build_candidate as builder


def line(config):
    return b"JIT_CONFIG='" + base64.b64encode(json.dumps(config).encode()) + b"'\n"


VALID = {".runner": "e30=", ".credentials": "e30="}


class Runner(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        for name in ("STATE", "ROOT", "INBOX", "GENERATION", "BOOT", "REBOOT"):
            self.enterContext(patch.object(ready, name, self.work / name))
        for directory in (ready.STATE, ready.ROOT, ready.INBOX):
            directory.mkdir()
        ready.BOOT.write_text("boot-A")
        ready.GENERATION.write_text("generation")
        self.enterContext(patch.object(ready, "identity", return_value="iid-1"))
        self.command = self.enterContext(patch.object(ready, "command", return_value="active"))

    def test_archive_digest_before_upload(self):
        with patch.object(builder, "fetch", side_effect=lambda url, path: path.write_bytes(b"wrong")):
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                builder.runner_archive(self.work)

    def test_distinct_customization(self):
        with patch.object(builder, "runner_archive", return_value="archive"), \
                patch.object(builder, "generation", return_value="build-1"), \
                patch.object(builder, "run") as run:
            builder.customize("disk", profile=builder.RUNNER)
            env = run.call_args.kwargs["env"]
            self.assertEqual(env["PROFILE"], "ubuntu-runner")
            self.assertEqual(env["RUNNER_GENERATION"], "build-1")

    def test_reboot_required(self):
        ready.REBOOT.touch()
        ready.prepare()
        self.command.assert_called_with("systemctl", "--no-block", "reboot")
        ready.REBOOT.unlink()
        with self.assertRaises(ValueError):
            ready.prepare()
        self.assertEqual(ready.report()["state"], "starting")

    def test_clock_and_reuse(self):
        ready.record("prepared", "boot-A iid-1")
        self.assertEqual(ready.report()["state"], "starting")
        self.assertFalse((ready.STATE / "armed").exists())
        self.command.side_effect = lambda name, *args: "yes" if name == "timedatectl" else "active"
        self.assertEqual(ready.report()["state"], "ready")
        self.command.side_effect = None
        self.assertEqual(ready.report()["state"], "starting")
        ready.BOOT.write_text("boot-B")
        self.assertNotEqual(ready.report()["state"], "ready")
        ready.record("spent", "boot-A")
        self.assertEqual(ready.report()["state"], "spent")
        with self.assertRaises(FileExistsError):
            ready.claim()

    def test_unexpected_files(self):
        ready.record("prepared", "boot-A iid-1")
        for path in (ready.ROOT / ".runner", ready.ROOT / ".credentials",
                     ready.ROOT / "_work", ready.INBOX / "jitconfig.env.tmp"):
            path.touch()
            self.assertEqual(ready.report()["state"], "failed")
            path.unlink()

    def test_wire(self):
        self.assertTrue(ready.parse(line(VALID)))
        for data in (line({}), line(VALID | {"../other": "e30="}),
                     line(VALID | {".runner": "!!!"}), line(VALID) * 2,
                     line(VALID)[:-1], line(VALID | {".runner": "A" * ready.LIMIT})):
            with self.assertRaises(ValueError):
                ready.parse(data)

    def test_bad_input_burns_claim(self):
        path = ready.INBOX / "jitconfig.env"
        os.symlink(ready.BOOT, path)
        with self.assertRaises(OSError):
            ready.claim()
        self.assertEqual(ready.report()["state"], "spent")
        with self.assertRaises(FileExistsError):
            ready.claim()

    def test_drop_privileges_before_launch(self):
        ready.record("armed", "boot-A iid-1")
        account = type("Account", (), dict(pw_uid=900, pw_gid=901, pw_dir="/home/runner"))
        with patch.object(ready, "claim", return_value="inert"), patch.object(ready, "conditions"), \
                patch.object(ready.pwd, "getpwnam", return_value=account), \
                patch.object(ready, "os") as system:
            ready.consume()
            self.assertEqual([call[0] for call in system.mock_calls],
                             ["setgroups", "setgid", "setuid", "chdir", "execve"])
            _, argv, env = system.execve.call_args.args
            self.assertNotIn("inert", argv)
            self.assertEqual(env["ACTIONS_RUNNER_INPUT_JITCONFIG"], "inert")
