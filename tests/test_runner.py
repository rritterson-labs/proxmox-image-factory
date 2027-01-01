import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from profiles.runner import ready
from scripts import build_candidate as builder
import runner_boot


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
        (ready.ROOT / "bin").mkdir()
        (ready.ROOT / "bin/Runner.Listener").touch(mode=0o755)
        self.enterContext(patch.object(ready, "listener_check"))
        self.bound_file = ready.bound_file
        self.enterContext(patch.object(ready, "bound_file",
                                       side_effect=lambda st: f"{st.st_dev}:{st.st_ino}"))
        self.command = self.enterContext(patch.object(ready, "command", return_value="active"))

    def test_inert_ready_never_arms(self):
        instance = "iid-isolated-test"
        ready.identity.return_value = instance
        ready.record("prepared", "boot-A " + instance)
        with patch.object(ready, "conditions", return_value={}):
            self.assertEqual(ready.report()["state"], "ready")
            self.assertFalse((ready.STATE / "armed").exists())
            self.assertFalse(any(ready.INBOX.iterdir()))
            ready.record("armed", "stale")
            self.assertEqual(ready.report()["state"], "failed")

    def test_inert_rejects_delivery(self):
        ready.identity.return_value = "iid-isolated-test"
        ready.record("armed", "boot-A iid-isolated-test")
        with patch.object(ready, "conditions", return_value={}), \
                patch.object(ready, "claim", return_value="fixture"), \
                patch.object(os, "execve") as execute:
            with self.assertRaises(ValueError):
                ready.consume()
            execute.assert_not_called()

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

    def test_stage_and_retirement(self):
        ready.record("prepared", "boot-A iid-1")
        self.command.side_effect = lambda name, *args: "yes" if name == "timedatectl" else "active"
        for _ in range(2):
            self.assertEqual(ready.report()["state"], "ready")
        tmp = ready.INBOX / "jitconfig.env.tmp"
        self.assertEqual(tmp.stat().st_mode & 0o777, 0o600)
        tmp.write_bytes(line(VALID))
        self.assertEqual(ready.report()["state"], "starting")
        tmp.rename(ready.INBOX / "jitconfig.env")
        self.assertEqual(ready.report()["state"], "starting")
        self.assertFalse((ready.STATE / "failed").exists())
        self.assertEqual(ready.claim(), ready.parse(line(VALID)))
        self.assertEqual(ready.report()["state"], "spent")

    def test_overlapping_admission(self):
        from concurrent.futures import ThreadPoolExecutor

        ready.record("prepared", "boot-A iid-1")
        self.command.side_effect = lambda name, *args: "yes" if name == "timedatectl" else "active"

        def probe(_):
            with ready.serialized():
                return ready.report()["state"]

        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(probe, range(8))), ["ready"] * 8)
        self.assertEqual(len(list(ready.INBOX.iterdir())), 1)

    def test_private_regular_file(self):
        tmp = ready.INBOX / "fixture"
        tmp.touch(mode=0o600)
        fields = dict(st_uid=0, st_gid=0, st_nlink=1, st_mode=tmp.stat().st_mode,
                      st_dev=1, st_ino=2)
        self.assertEqual(self.bound_file(type("Stat", (), fields)), "1:2")
        for key, value in (("st_uid", 1), ("st_gid", 1), ("st_nlink", 2),
                           ("st_mode", 0o100666), ("st_mode", 0o120600)):
            with self.assertRaises(ValueError):
                self.bound_file(type("Stat", (), fields | {key: value}))

    def test_replaced_staging_file(self):
        ready.record("prepared", "boot-A iid-1")
        self.command.side_effect = lambda name, *args: "yes" if name == "timedatectl" else "active"
        self.assertEqual(ready.report()["state"], "ready")
        replacement = self.work / "other"
        replacement.write_bytes(line(VALID))
        replacement.replace(ready.INBOX / "jitconfig.env.tmp")
        self.assertEqual(ready.report()["state"], "failed")

    def test_broken_listener(self):
        ready.record("prepared", "boot-A iid-1")
        ready.listener_check.side_effect = ValueError()
        self.assertEqual(ready.report()["state"], "failed")

    def test_stale_registration_cannot_rearm(self):
        ready.record("prepared", "boot-A iid-1")
        self.command.side_effect = lambda name, *args: "yes" if name == "timedatectl" else "active"
        self.assertEqual(ready.report()["state"], "ready")
        marker = ready.ROOT / ".credentials_migrated"
        marker.touch()
        self.assertEqual(ready.report()["state"], "failed")
        marker.unlink()
        self.assertEqual(ready.report()["state"], "failed")
        with self.assertRaises(ValueError):
            ready.conditions("iid-1")

    def test_unexpected_files(self):
        ready.record("prepared", "boot-A iid-1")
        for path in (ready.ROOT / ".runner", ready.ROOT / ".credentials",
                     ready.ROOT / "_work", ready.INBOX / "jitconfig.env.tmp"):
            path.touch()
            self.assertEqual(ready.report()["state"], "failed")
            path.unlink()
            (ready.STATE / "failed").unlink()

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

    def test_shutdown_uses_vm_exit_instead_of_qga_polling(self):
        with patch.object(runner_boot.socket, "socket") as socket:
            sock = socket.return_value.__enter__.return_value
            runner_boot.shutdown()
            sock.connect.assert_called_once_with("qga.sock")
            payload, = sock.sendall.call_args.args
            self.assertEqual(json.loads(payload), {"execute": "guest-shutdown",
                                                   "arguments": {"mode": "powerdown"}})
            sock.makefile.assert_not_called()
            sock.recv.assert_not_called()
        with patch.object(runner_boot.subprocess, "Popen") as popen:
            vm = popen.return_value.__enter__.return_value
            vm.wait.return_value = 1
            with self.assertRaisesRegex(RuntimeError, "unexpected guest exit"):
                runner_boot.run_guest(["qemu"], lambda _: None)
            vm.wait.assert_called_once_with(timeout=90)
