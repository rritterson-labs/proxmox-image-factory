"""Prepare an authenticated working copy from a local Canonical release directory."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

IMAGE = "ubuntu-26.04-server-cloudimg-amd64.img"


def prepare(source, keyring, output):
    """Verify the signed manifest and publish a new copy only after checking its bytes."""
    if os.path.lexists(output):
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        manifest = work / "SHA256SUMS"
        manifest.write_bytes((source / manifest.name).read_bytes())
        subprocess.run(
            ["gpgv", "--homedir", str(work.resolve()), "--keyring", str(keyring.resolve()),
             str((source / "SHA256SUMS.gpg").resolve()), str(manifest.resolve())],
            check=True,
        )
        entries = []
        for line in manifest.read_text(encoding="utf-8").splitlines():
            match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", line)
            if not match:
                raise ValueError("malformed signed checksum entry")
            if match[2] == IMAGE:
                entries.append(match[1].lower())
        if len(entries) != 1:
            raise ValueError(f"expected one signed checksum for {IMAGE}")

        candidate = work / "candidate"
        digest = hashlib.sha256()
        with (source / IMAGE).open("rb") as src, candidate.open("xb") as dest:
            for chunk in iter(lambda: src.read(1024 * 1024), b""):
                digest.update(chunk)
                dest.write(chunk)
        if digest.hexdigest() != entries[0]:
            raise ValueError("Ubuntu image digest mismatch")
        # Same filesystem, atomic and no replacement even if another job won a race.
        os.link(candidate, output)
        return digest.hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("keyring", type=Path, help="Independent Ubuntu cloud signing keyring")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(prepare(args.source, args.keyring, args.output))
