import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.verified_copy import IMAGE, prepare


class Verification(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"
        self.out.mkdir()
        self.output = self.out / "copy"
        self.keyring = self.root / "trusted.gpg"
        self.data = b"ordinary fixture text"
        (self.root / IMAGE).write_bytes(self.data)
        self.sums = self.root / "SHA256SUMS"
        self.digest = hashlib.sha256(self.data).hexdigest()
        self.entry = f"{self.digest} *{IMAGE}\n"
        self.sums.write_text(self.entry)

    def copy(self):
        return prepare(self.root, self.keyring, self.output)

    @patch("scripts.verified_copy.subprocess.run")
    def test_success_and_no_overwrite(self, run):
        self.assertEqual(self.copy(), self.digest)
        run.assert_called_once()
        self.assertTrue(run.call_args.kwargs["check"])
        self.assertEqual(self.output.read_bytes(), self.data)
        with self.assertRaises(FileExistsError):
            self.copy()

    @patch("scripts.verified_copy.subprocess.run")
    def test_reject_manifest_and_corrupt_input(self, _):
        for bad in ("", self.entry * 2, self.entry.replace("amd64", "arm64"),
                    "malformed\n", f"{'0' * 64}  {IMAGE}\n"):
            with self.subTest(bad=bad):
                self.sums.write_text(bad)
                with self.assertRaises(ValueError):
                    self.copy()
                self.assertEqual(list(self.out.iterdir()), [])

    @patch("scripts.verified_copy.subprocess.run")
    def test_interruption_cleans_partial_output(self, _):
        with patch("scripts.verified_copy.os.link", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.copy()
        self.assertEqual(list(self.out.iterdir()), [])

    @patch("scripts.verified_copy.subprocess.run")
    def test_bad_signature_stops_before_copy(self, run):
        run.side_effect = subprocess.CalledProcessError(1, "gpgv")
        with self.assertRaises(subprocess.CalledProcessError):
            self.copy()
        self.assertEqual(list(self.out.iterdir()), [])

    @unittest.skipUnless(shutil.which("gpg") and shutil.which("gpgv"), "needs GnuPG")
    def test_real_detached_signature_and_tamper(self):
        gpg = ["gpg", "--homedir", str(self.root), "--batch", "--pinentry-mode",
               "loopback", "--passphrase", ""]
        subprocess.run(gpg + ["--quick-generate-key", "Fixture <test@example.invalid>",
                              "ed25519", "sign", "1d"], check=True)
        self.keyring.write_bytes(subprocess.check_output(gpg + ["--export"]))
        subprocess.run(gpg + ["--output", str(self.root / "SHA256SUMS.gpg"), "--detach-sign", str(self.sums)], check=True)
        self.assertEqual(self.copy(), self.digest)
        self.output.unlink()
        self.sums.write_text(self.entry.replace("*", " "))
        with self.assertRaises(subprocess.CalledProcessError):
            self.copy()
        self.assertFalse(self.output.exists())
