import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from scripts import build_candidate as builder


class Candidate(unittest.TestCase):
    def setUp(self):
        g = self.g = MagicMock()
        g.list_devices.return_value = ["/dev/sda"]
        g.blockdev_getsize64.return_value = 32 * 1024**3
        g.blockdev_getss.return_value = 512
        g.part_get_gpt_type.side_effect = lambda dev, n: (
            "C12A7328-F81F-11D2-BA4B-00A0C93EC93B" if n == 15 else "root")
        g.list_partitions.return_value = ["/dev/sda1", "/dev/sda15"]
        g.part_get_parttype.return_value = "gpt"
        g.findfs_label.return_value = "/dev/sda1"
        g.vfs_type.return_value = "ext4"
        g.part_to_partnum.side_effect = lambda path: int(path[8:])
        g.part_list.return_value = [{"part_num": 1, "part_end": 9000},
                                    {"part_num": 15, "part_end": 8000}]

    def test_network_selection_is_scoped_even_on_failure(self):
        original = os.environ["PATH"]
        paths = []

        def fail(*args, env):
            self.assertIn("--check-packages", args)
            probe = Path(env["PATH"].split(os.pathsep)[0]) / "passt"
            self.assertTrue(os.access(probe, os.X_OK))
            self.assertEqual(os.environ["PATH"], original)
            paths.append(probe)
            raise RuntimeError("probe failure")

        with patch.object(builder, "run", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "probe failure"):
                builder.customize("fixture", check_packages=True)
        self.assertFalse(paths[0].parent.exists())

    def test_missing_efi_loader(self):
        self.g.vfs_type.return_value = "vfat"
        self.g.is_file.return_value = False
        with self.assertRaisesRegex(ValueError, "fallback loader"):
            builder.inspect_efi(self.g)

    def test_grow_physical_last_partition(self):
        builder.grow_root(self.g)
        self.g.part_resize.assert_called_once_with("/dev/sda", 1, 67106815)
        self.g.resize2fs.assert_called_once_with("/dev/sda1")

    def test_refuse_trailing_partition(self):
        self.g.part_list.return_value.reverse()
        self.g.part_list.return_value[0]["part_end"] = 10000
        with self.assertRaises(ValueError):
            builder.grow_root(self.g)
        self.g.part_resize.assert_not_called()

    def test_invalid_output(self):
        for info in ({"virtual-size": 123}, {"backing-filename": "parent"}):
            with patch.object(builder.subprocess, "check_output",
                              return_value=json.dumps(dict(info, format="qcow2"))):
                with self.assertRaises(ValueError):
                    builder.check_disk("fixture", final=True)

    @patch.dict(os.environ, GITHUB_SHA="abc", GITHUB_RUN_ID="1", GITHUB_RUN_ATTEMPT="2",
                GITHUB_REF="refs/heads/test", LIBGUESTFS_BACKEND_SETTINGS="force_kvm")
    @patch.object(builder, "download", return_value="source-digest")
    @patch.object(builder, "check_disk")
    @patch.object(builder, "appliance")
    @patch.object(builder, "run")
    @patch.object(builder, "inspect_root", return_value="codex-cli example")
    def test_bundle(self, inspect, run, appliance, check, download):
        self.g.vfs_type.side_effect = ["ext4", "vfat"]
        self.g.filesize.return_value = 4096
        appliance.return_value.__enter__.return_value = self.g

        def fixture(*args, **kwargs):
            if args[:2] == ("qemu-img", "convert"):
                args[-1].write_bytes(b"fixture")

        run.side_effect = fixture
        with tempfile.TemporaryDirectory() as directory:
            out = builder.build(Path(directory))
            check.assert_called_with(out / builder.NAME, final=True)
            meta = json.loads((out / "manifest.json").read_text())
            self.assertEqual(meta["source_sha256"], "source-digest")
            self.assertEqual(meta["virtual_bytes"], 32 * 1024**3)
            self.assertEqual(meta["file_bytes"], 7)
            self.assertEqual(meta["ref"], "refs/heads/test")
            self.assertEqual(meta["acceleration"], "force_kvm")
            for name in (builder.NAME, "manifest.json"):
                digest = hashlib.sha256((out / name).read_bytes()).hexdigest()
                self.assertIn(f"{digest}  {name}\n", (out / "SHA256SUMS").read_text())

        with tempfile.TemporaryDirectory() as directory:
            version, digest = builder.runner_release()
            inspect.return_value = version, ["test-generic"]
            self.g.vfs_type.side_effect = ["ext4", "vfat"]
            self.enterContext(patch.object(builder, "runner_archive", return_value="fixture"))
            out = builder.build(Path(directory), builder.RUNNER)
            check.assert_called_with(out / builder.RUNNER_NAME, final=True)
            meta = json.loads((out / "manifest.json").read_text())
            self.assertEqual(meta["runner_sha256"], digest)
            self.assertEqual(meta["generation"], "abc-1-2")
            self.assertEqual(meta["kernel_releases"], ["test-generic"])
            self.assertNotIn("codex", meta)
            self.assertIn(builder.RUNNER_NAME, (out / "SHA256SUMS").read_text())
