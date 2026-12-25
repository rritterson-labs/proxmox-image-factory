"""Boot a disposable overlay. Exercise real QGA with only inert input."""
import base64
import json
import os
import socket
import subprocess
import sys
import time

READY = "/usr/local/libexec/runner-ready"
INBOX = "/opt/actions-runner/jitconfig.env"
LISTENER = "/opt/runner/bin/Runner.Listener"


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def request(cmd, **args):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(20)
        sock.connect("qga.sock")
        # Discard responses still in the channel from a previous boot.
        tag = time.monotonic_ns()
        msg = {"execute": cmd, "arguments": args, "id": tag}
        sock.sendall(json.dumps(msg).encode() + b"\n")
        with sock.makefile("rb") as stream:
            while line := stream.readline(131072):
                response = json.loads(line)
                if response.get("id") == tag:
                    check("return" in response, f"{cmd} failed")
                    return response["return"]
        raise RuntimeError("agent disconnected")


def execute(path, *args):
    job = request("guest-exec", path=path, arg=args, **{"capture-output": True})
    for _ in range(120):
        info = request("guest-exec-status", pid=job["pid"])
        if info.get("exited"):
            check(info.get("exitcode") == 0 and not info.get("out-truncated"),
                  f"guest check failed at {path}")
            return base64.b64decode(info.get("out-data", "")).decode().strip()
        time.sleep(.25)
    raise TimeoutError(path)


def write(path, data):
    handle = request("guest-file-open", path=path, mode="w")
    try:
        result = request("guest-file-write", handle=handle,
                         **{"buf-b64": base64.b64encode(data).decode()})
        check(result["count"] == len(data), "short write")
    finally:
        request("guest-file-close", handle=handle)


def wait_guest(process, marker):
    deadline = time.monotonic() + 480
    while time.monotonic() < deadline and process.poll() is None:
        try:
            request("guest-ping")
            if marker.endswith("/prepared"):
                state = execute("/usr/bin/systemctl", "show", "-p", "ActiveState",
                                "--value", "runner-prepare.service")
                if state == "failed":
                    raise AssertionError("runner preparation failed")
            if execute("/usr/bin/test", "-e", marker) == "":
                return
        except (OSError, ValueError, RuntimeError):
            pass
        time.sleep(2)
    raise RuntimeError("guest did not reach " + marker)


def run_guest(argv, stage):
    # Process output is never interpreted as Actions workflow commands.
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL) as vm:
        try:
            stage(vm)
            check(vm.wait(timeout=90) == 0, "unexpected guest exit")
        finally:
            if vm.poll() is None:
                vm.kill()


def probe(vm):
    wait_guest(vm, "/var/lib/runner-guard/prepared")
    pending = execute("/usr/bin/cat", "/var/lib/runner-guard/pending").split()
    check(execute("/usr/bin/systemctl", "show", "-p", "LoadState", "--value", "ssh.socket") == "masked",
          "SSH socket not masked")
    check(execute("/usr/bin/systemctl", "show", "-p", "LoadState", "--value", "ssh.service") == "masked",
          "SSH service not masked")
    status = json.loads(execute(READY, "--json"))
    check(status["boot_id"] != pending[0] and status["instance_id"] == pending[1] == "iid-runner-test",
          "expected one identity across the required reboot")
    generation = "-".join(os.environ[k] for k in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    check(status["version"] == 1 and status["generation"] == generation, "wrong generation or protocol")
    check(status["state"] == "starting", "isolated guest reported ready too early")
    check(execute("/usr/bin/id", "-Gn", "runner") == "runner", "unexpected groups")
    check(execute("/usr/bin/stat", "-c", "%u:%g:%a", "/opt/actions-runner") == "0:0:700",
          "unsafe inbox")
    execute("/bin/sh", "-ec", """
        ! grep -Eq '^(ubuntu|codex|vmadmin):' /etc/passwd || exit 1
        test "$(getent passwd runner | cut -d: -f7)" = /usr/sbin/nologin
        test "$(passwd -S runner | cut -d' ' -f2)" = L
        if command -v sudo >/dev/null; then
            if runuser -u runner -- sudo -n true >/dev/null 2>&1; then exit 1; fi
        fi
    """)
    print("QGA online after required reboot; isolated guest withheld readiness", flush=True)
    # No upstream DNS or NTP on restricted SLIRP. Supply evidence only in
    # this disposable overlay, after proving that missing evidence blocks.
    write("/run/test-dns", b"#!/bin/sh\necho '192.0.2.1 STREAM github.com'\n")
    execute("/usr/bin/chmod", "755", "/run/test-dns")
    execute("/usr/bin/mount", "--bind", "/run/test-dns", "/usr/bin/getent")
    write("/run/test-clock", b"#!/bin/sh\necho yes\n")
    execute("/usr/bin/chmod", "755", "/run/test-clock")
    execute("/usr/bin/mount", "--bind", "/run/test-clock", "/usr/bin/timedatectl")
    ready = json.loads(execute(READY, "--json"))
    check(ready == dict(status, state="ready"), "readiness contract failed")
    check(json.loads(execute(READY, "--json")) == ready, "unstable readiness report")
    config = base64.b64encode(b'{".runner":"e30=",".credentials":"e30="}')
    write(INBOX + ".tmp", b"JIT_CONFIG='" + config + b"'\n")
    mode = execute("/usr/bin/stat", "-c", "%u:%g:%a", INBOX + ".tmp")
    check(mode == "0:0:600", "unexpected QGA staging ownership or mode")
    check(json.loads(execute(READY, "--json"))["state"] == "starting", "staged guest reusable")
    # Replace only the listener on the test overlay after the version check.
    write("/run/test-listener", b"""#!/bin/sh
set -eu
test "$(id -un)" = runner
test "$1" = run
test "$#" = 1
test -n "$ACTIONS_RUNNER_INPUT_JITCONFIG"
test ! -r /opt/actions-runner
test ! -w /var/lib/runner-guard
echo consumed >> /home/runner/events
""")
    execute("/usr/bin/chmod", "755", "/run/test-listener")
    execute("/usr/bin/mount", "--bind", "/run/test-listener", LISTENER)
    execute("/usr/bin/mv", INBOX + ".tmp", INBOX)
    print("Atomic delivery through QGA completed", flush=True)


def shutdown():
    # guest-shutdown has no success response. A normal QEMU exit under
    # run_guest's deadline confirms poweroff. Do not poll a dying agent.
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(10)
        sock.connect("qga.sock")
        sock.sendall(b'{"execute":"guest-shutdown","arguments":{"mode":"powerdown"}}\n')


def recovery(vm):
    wait_guest(vm, "/var/lib/runner-guard/spent")
    check(json.loads(execute(READY, "--json"))["state"] == "spent", "lost claim")
    check(execute("/usr/bin/cat", "/home/runner/events") == "consumed", "wrong invocation count")
    execute("/usr/bin/test", "!", "-e", INBOX)
    shutdown()
    print("One restricted invocation and persistent spent state verified", flush=True)


if __name__ == "__main__":
    run_guest(sys.argv[1:], probe)
    run_guest(sys.argv[1:], recovery)
