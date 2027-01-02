"""Build an offline x86 appliance for the pinned ARM Linux experiment."""
import json
import os
from pathlib import Path
import shutil
import tempfile

import build_candidate as base


def main():
    work = Path("build-output").resolve()
    work.mkdir()
    disk = work / "work.qcow2"
    source = base.download(work, disk)
    base.check_disk(disk)
    base.expand(disk)
    base.customize(disk, profile="ubuntu-benchmark")
    out = work / "candidate"
    out.mkdir()
    image = out / "ubuntu-benchmark-26.04-amd64.qcow2"
    base.run("qemu-img", "convert", "-f", "qcow2", "-O", "qcow2", "-c", disk, image)
    base.check_disk(image, final=True)
    with base.appliance(image, True) as g:
        base.inspect_efi(g)
        g.mount_ro(g.findfs_label("cloudimg-rootfs"), "/")
        base.require(g.cat("/etc/image-factory-profile").strip() == "ubuntu-benchmark", "profile")
        for path in ("/opt/benchmark/run.sh", "/etc/systemd/system/benchmark.service",
                     "/usr/bin/qemu-system-aarch64", "/opt/benchmark/guest.tar.gz"):
            stat = g.statns(path)
            base.require(stat["st_uid"] == stat["st_gid"] == 0 and not stat["st_mode"] & 0o022, "owner")
        base.require(g.readlink("/etc/systemd/system/ssh.socket") == "/dev/null" and
                     g.readlink("/etc/systemd/system/ssh.service") == "/dev/null", "SSH")
        base.require(not g.exists("/var/lib/benchmark/started"), "spent")
    digest = base.checksum(image)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        shutil.copyfile("/usr/share/OVMF/OVMF_VARS_4M.fd", Path(tmp) / "vars.fd")
        base.run("qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b", image,
                 "clone.qcow2", cwd=tmp)
        base.run("/usr/bin/python3", Path("tests/benchmark_boot.py").resolve(), cwd=tmp, timeout=1600)
    base.require(digest == base.checksum(image), "changed candidate")
    meta = out / "manifest.json"
    meta.write_text(json.dumps(dict(profile="ubuntu-benchmark", image=image.name,
        virtual_bytes=base.SIZE, sha256=digest, source=base.SOURCE + base.IMAGE,
        signer=base.SIGNER, source_sha256=source, commit=os.environ["GITHUB_SHA"],
        run_id=os.environ["GITHUB_RUN_ID"], run_attempt=os.environ["GITHUB_RUN_ATTEMPT"],
        payload=Path("profiles/benchmark/SHA256SUMS").read_text().splitlines()), indent=2)+"\n")
    (out / "SHA256SUMS").write_text(f"{digest}  {image.name}\n{base.checksum(meta)}  manifest.json\n")
    base.run("sha256sum", "-c", "SHA256SUMS", cwd=out)


if __name__ == "__main__":
    main()
