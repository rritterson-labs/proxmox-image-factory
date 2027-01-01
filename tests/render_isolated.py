"""Use the hosted distribution renderer on temporary files only."""
from pathlib import Path
import subprocess
import tempfile
import yaml


def render(root):
    (root / "etc/netplan").mkdir(parents=True)
    seed = Path(__file__).with_name("isolated-network.yaml")
    subprocess.run(["cloud-init", "devel", "net-convert", "-p", str(seed), "-k", "yaml",
                    "-d", str(root), "-D", "ubuntu", "-O", "netplan"], check=True)
    output, = (root / "etc/netplan").glob("*.yaml")
    rendered = yaml.safe_load(output.read_text())["network"]
    print(rendered)
    if rendered != yaml.safe_load(seed.read_text()):
        raise ValueError("cloud-init changed network semantics")
    subprocess.run(["netplan", "generate", "--root-dir", str(root)], check=True)
    unit, = (root / "run/systemd/network").glob("*.network")
    lines = unit.read_text().splitlines()
    print(unit.read_text())
    for item in ("Address=192.0.2.10/24", "Gateway=192.0.2.1",
                 "IPv6AcceptRA=yes", "UseDNS=false", "UseDomains=false"):
        if item not in lines:
            raise ValueError(item)
    if any(line.startswith(("DHCP=", "Name=", "IPv6PrivacyExtensions=yes")) for line in lines):
        raise ValueError("unexpected DHCP, interface name or temporary address")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        render(Path(root))
