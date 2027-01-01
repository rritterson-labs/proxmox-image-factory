#!/usr/bin/python3 -I
"""Single-use Ubuntu worker. No network listener or reusable credentials."""
import base64
from contextlib import contextmanager
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys

STATE = Path("/var/lib/runner-guard")
INBOX = Path("/opt/actions-runner")
ROOT = Path("/opt/runner")
BOOT = Path("/proc/sys/kernel/random/boot_id")
REBOOT = Path("/run/reboot-required")
GENERATION = Path("/etc/runner-generation")
LIMIT = 60 * 1024
WATCH = "runner-inbox.path"


def check(ok):
    if not ok:
        raise ValueError("worker check failed")


def command(*args):
    return subprocess.check_output(args, text=True, timeout=15,
                                   stderr=subprocess.DEVNULL).strip()


def boot():
    return BOOT.read_text().strip()


def record(name, value):
    # Exclusive and durable before any credential use. Partial records fail closed.
    with (STATE / name).open("x") as f:
        f.write(value)
        f.flush()
        os.fsync(f.fileno())
    fd = os.open(STATE, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def identity():
    check(command("cloud-init", "status") == "status: done")
    check(command("cloud-id") == "nocloud")
    instance = command("cloud-init", "query", "instance_id")
    check(re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", instance))
    return instance


def pristine():
    return not any(os.path.lexists(ROOT / name) for name in (
        ".runner", ".runner_migrated", ".credentials", ".credentials_migrated", ".credentials_rsaparams",
        ".service", "_work", ".env", ".path"))


def listener_check():
    version = Path("/etc/runner-release").read_text().split()[0]
    check(command("runuser", "-u", "runner", "--", str(ROOT / "bin/Runner.Listener"),
                  "--version") == version)


def prepare():
    instance = identity()
    check(not any((STATE / name).exists() for name in ("failed", "spent", "prepared", "armed")))
    check(pristine() and not any(INBOX.iterdir()))
    pending = STATE / "pending"
    if pending.exists():
        previous, original = pending.read_text().split()
        check(previous != boot() and original == instance and not REBOOT.exists())
    elif REBOOT.exists():
        record("pending", boot() + " " + instance)
        command("systemctl", "--no-block", "reboot")
        return
    listener_check()
    record("prepared", boot() + " " + instance)
    command("systemctl", "start", WATCH)


POLICY = Path("/etc/runner-network.json")
BUNDLE = Path("/etc/ssl/certs/ca-certificates.crt")


def policy(instance):
    if not instance.startswith("iid-isolated-"):
        check(not os.path.lexists(POLICY))
        return None
    st = POLICY.lstat()
    check(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022)
    data = json.loads(POLICY.read_text(), object_pairs_hook=unique)
    check(set(data) == {"instance", "mac", "addresses", "gateway", "dns", "ntp",
                        "lookup", "proxy", "trust", "checks", "live"})
    check(data["instance"] == instance and type(data["live"]) is bool)
    check(re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,251}", data["lookup"]))
    check(data["dns"] and data["ntp"])
    return data


def proxy_env(data):
    if not data or not data["live"]:
        return {}
    proxy = data["proxy"]
    match = re.fullmatch(r"https?://[a-zA-Z0-9][a-zA-Z0-9.-]*:([1-9][0-9]{0,4})", proxy)
    check(match and int(match[1]) <= 65535)
    check(data["checks"] and all(re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,251}", h)
                                 for h in data["checks"]))
    check(hashlib.sha256(BUNDLE.read_bytes()).hexdigest() == data["trust"])
    return {"https_proxy": proxy, "http_proxy": proxy, "SSL_CERT_FILE": str(BUNDLE),
            "NODE_EXTRA_CA_CERTS": str(BUNDLE)}


def addresses(data, links):
    link, = [x for x in links if x["ifname"] != "lo"]
    check(link["address"].lower() == data["mac"])
    observed = []
    for addr in link["addr_info"]:
        for flag in ("temporary", "tentative", "dadfailed", "deprecated", "stable-privacy"):
            check(not addr.get(flag) and flag not in addr.get("flags", []))
        observed.append(str(ipaddress.ip_address(addr["local"])))
    check(len(observed) == 3 and sorted(observed) == sorted(data["addresses"]))
    return link["ifname"]


def network_checks(data):
    nic = addresses(data, json.loads(command("ip", "-j", "address", "show")))
    route, = json.loads(command("ip", "-j", "-4", "route", "show", "default"))
    check(route["dev"] == nic and route["gateway"] == data["gateway"])
    check(command("resolvectl", "dns", nic).partition(":")[2].split() == data["dns"])
    check(not command("resolvectl", "domain", nic).partition(":")[2].strip())
    check(command("getent", "-s", "dns", "ahostsv4", data["lookup"]))
    sources = command("chronyc", "-n", "-c", "sources").splitlines()
    check({line.split(",")[2] for line in sources} == set(data["ntp"]))
    check(any(line.startswith("^,*,") for line in sources))
    check(not re.search(r" - (?:cifs|smb3|nfs4?) ", Path("/proc/self/mountinfo").read_text()))
    check(not set(command("id", "-nG", "runner").split()) & {"root", "sudo", "docker", "lxd", "disk"})
    env = proxy_env(data)
    if env:
        for host in data["checks"]:
            command("curl", "-q", "--silent", "--max-time", "4", "--proxy", env["https_proxy"],
                    "--noproxy", "", "--cacert", str(BUNDLE), "--output", "/dev/null",
                    "--head", "https://" + host + "/")
    return env


def conditions(instance):
    check(not (STATE / "failed").exists() and not REBOOT.exists() and pristine())
    check(os.access(ROOT / "bin/Runner.Listener", os.X_OK))
    check((STATE / "prepared").read_text() == boot() + " " + instance)
    check(command("systemctl", "is-active", WATCH) == "active")
    check(command("ip", "-4", "route", "show", "default"))
    data = policy(instance)
    if data:
        env = network_checks(data)
    else:
        check(command("getent", "-s", "dns", "ahostsv4", "github.com"))
        env = {}
    check(command("timedatectl", "show", "--property=NTPSynchronized", "--value") == "yes")
    return env


def bound_file(st):
    check(stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600)
    check(st.st_uid == st.st_gid == 0 and st.st_nlink == 1)
    return f"{st.st_dev}:{st.st_ino}"


@contextmanager
def serialized():
    # Share a lock across QGA invocations and the systemd watcher. The
    # descriptor is close-on-exec, including when the listener takes over.
    fd = os.open(STATE, os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def arm(instance):
    # QGA can override the service umask on creation. It preserves the
    # mode of an existing file, so reserve a private inode before delivery.
    tmp = INBOX / "jitconfig.env.tmp"
    armed = STATE / "armed"
    if not armed.exists():
        check(not any(INBOX.iterdir()))
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            st = os.fstat(fd)
            record("armed", f"{boot()} {instance} {bound_file(st)} {st.st_ctime_ns}")
        finally:
            os.close(fd)
    # The agent's rename is outside our lock. Seeing the same inode
    # under its final name means delivery is underway, not corrupt.
    final = INBOX / "jitconfig.env"
    check(all(path in (tmp, final) for path in INBOX.iterdir()))
    expected_boot, expected_instance, inode, original_time = armed.read_text().split()
    check((expected_boot, expected_instance) == (boot(), instance))
    try:
        st = tmp.lstat()
    except FileNotFoundError:
        check(bound_file(final.lstat()) == inode)
        return False
    check(bound_file(st) == inode)
    # Opening an empty file for truncation may change ctime before
    # any bytes arrive. Never issue another grant during that window.
    return (not st.st_size and str(st.st_ctime_ns) == original_time
            and not os.path.lexists(final))


def report():
    info = dict(version=1, state="starting", boot_id=boot(), instance_id="",
                generation=GENERATION.read_text().strip())
    if (STATE / "spent").exists():
        info["state"] = "spent"
        return info
    try:
        check(not (STATE / "failed").exists())
        check(command("systemctl", "show", "-p", "ActiveState", "--value",
                      "runner-prepare.service") != "failed")
        if not (STATE / "prepared").exists():
            return info
        instance = info["instance_id"] = identity()
        check(pristine() and not REBOOT.exists())
        check((STATE / "prepared").read_text() == boot() + " " + instance)
        if not (STATE / "armed").exists():
            check(not any(INBOX.iterdir()))
        listener_check()
        try:
            env = conditions(instance)
        except (OSError, ValueError, subprocess.SubprocessError):
            return info
        if instance.startswith("iid-isolated-") and not env:
            check(not (STATE / "armed").exists() and not any(INBOX.iterdir()))
            info["state"] = "ready"
            return info
        if arm(instance) and not (STATE / "spent").exists():
            info["state"] = "ready"
    except (OSError, ValueError, subprocess.SubprocessError):
        if not (STATE / "failed").exists():
            record("failed", boot())
        info["state"] = "failed"
    return info


def unique(pairs):
    check(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def parse(data):
    check(len(data) <= LIMIT)
    match = re.fullmatch(rb"JIT_CONFIG='([A-Za-z0-9+/]+={0,2})'\n", data)
    check(match)
    raw = base64.b64decode(match[1], validate=True)
    config = json.loads(raw.decode("utf8"), object_pairs_hook=unique)
    check(isinstance(config, dict) and {".runner", ".credentials"} <= config.keys())
    check(config.keys() <= {".runner", ".credentials", ".credentials_rsaparams"})
    for value in config.values():
        check(isinstance(value, str) and base64.b64decode(value, validate=True))
    return match[1].decode("ascii")


def claim():
    record("spent", boot())
    path = INBOX / "jitconfig.env"
    check(not os.path.lexists(INBOX / "jitconfig.env.tmp"))
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        st = os.fstat(f.fileno())
        check(bound_file(st) == (STATE / "armed").read_text().split()[2])
        data = f.read(LIMIT + 1)
    path.unlink()
    return parse(data)


def consume():
    encoded = claim()
    instance = identity()
    check((STATE / "armed").read_text().split()[:2] == [boot(), instance])
    env = conditions(instance)
    check(not instance.startswith("iid-isolated-") or env)
    command("systemctl", "--no-block", "stop", WATCH)
    user = pwd.getpwnam("runner")
    check(user.pw_uid > 0 and user.pw_gid > 0)
    os.setgroups([])
    os.setgid(user.pw_gid)
    os.setuid(user.pw_uid)
    os.chdir(ROOT)
    listener = str(ROOT / "bin/Runner.Listener")
    os.execve(listener, [listener, "run"], {
        **env,
        "HOME": user.pw_dir, "USER": "runner", "LANG": "C.UTF-8",
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "ACTIONS_RUNNER_INPUT_JITCONFIG": encoded,
    })


if __name__ == "__main__":
    try:
        action, = sys.argv[1:]
        if action == "--prepare":
            prepare()
        elif action == "--json":
            with serialized():
                print(json.dumps(report()))
        elif action == "--consume":
            with serialized():
                consume()
        else:
            sys.exit(2)
    except Exception:
        # Do not include exception text, payloads or the environment in logs.
        if sys.argv[1:] == ["--prepare"] and not (STATE / "failed").exists():
            record("failed", boot())
        if sys.argv[1:] == ["--json"]:
            print('{"version":1,"state":"failed"}')
        sys.exit(1)
