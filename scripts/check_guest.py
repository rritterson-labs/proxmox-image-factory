"""Disposable PR checks using the same signed input as the manual workflow."""
from pathlib import Path
import sys
import tempfile

from build_candidate import customize, download, check_disk, expand, run, inspect_efi, appliance, inspect_root, RUNNER


def check(stage):
    with tempfile.TemporaryDirectory(dir=".") as directory:
        work = Path(directory).resolve()
        disk = work / "test.qcow2"
        download(work, disk)
        check_disk(disk)
        if stage == "packages":
            customize(disk, check_packages=True)
        elif stage == "runner":
            expand(disk)
            customize(disk, profile=RUNNER)
            check_disk(disk, final=True)
            with appliance(disk, True) as g:
                inspect_efi(g)
                inspect_root(g, RUNNER)
            run("bash", "tests/boot-uefi.sh", disk, "runner")
        elif stage == "network":
            run("bash", "tests/boot-uefi.sh", disk, "network")
        elif stage == "firmware":
            expand(disk)
            with appliance(disk, True) as g:
                inspect_efi(g)
            run("bash", "tests/boot-uefi.sh", disk)
        else:
            raise ValueError(stage)


if __name__ == "__main__":
    check(sys.argv[1])
