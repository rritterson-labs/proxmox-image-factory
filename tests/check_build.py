"""Independent assertions for a disposable local-mode build on a hosted runner."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

profile, output = sys.argv[1:]
bundle = Path(output) / "candidate"
meta = json.loads((bundle / "manifest.json").read_text())
report = json.loads((Path(output) / "diagnostics/results.json").read_text())
assert report["status"] == "passed" and report["origin"] == "local"
assert report["failed_stage"] is None
assert report["profile"] == profile == meta["profile"]
assert meta["ref"] == "local"
assert report["commit"] == meta["commit"] == subprocess.check_output(
    ["git", "rev-parse", "HEAD"], text=True).strip()
assert report["bundle_sha256sums"] == hashlib.sha256((bundle / "SHA256SUMS").read_bytes()).hexdigest()
assert set(report["stages"]) == {"preflight", "source", "expand", "customize", "compress",
                                 "inspect", "manifest", "boot", "verify", "publish"}
assert all(stage["status"] == "passed" for stage in report["stages"].values())
assert meta["image"] == f"{profile}-26.04-amd64.qcow2"
assert meta["file_bytes"] == (bundle / meta["image"]).stat().st_size > 0
assert meta["virtual_bytes"] == 32 * 1024**3
if profile == "ubuntu-runner":
    assert meta["generation"] == f"{meta['commit']}-{report['run_id']}-1"
    assert re.fullmatch("[0-9a-f]{40}-[1-9][0-9]{0,19}-1", meta["generation"])
