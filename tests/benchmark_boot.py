"""Verify a fresh UEFI overlay with QGA and no external interface."""
import json
import os
import time

from runner_boot import check, execute, run_guest, shutdown, wait_guest


def probe(vm):
    wait_guest(vm, "/var/lib/benchmark/started")
    check(execute("/usr/bin/ls", "/sys/class/net") == "lo", "network attachment")
    for _ in range(250):
        state = execute("/usr/bin/systemctl", "show", "benchmark.service", "-p", "ActiveState", "--value")
        if state == "inactive":
            break
        if state == "failed":
            raise RuntimeError("benchmark unit failed")
        time.sleep(5)
    else:
        raise TimeoutError("guest benchmark")
    rows = [json.loads(line) for line in execute("/usr/bin/cat", "/var/lib/benchmark/results.jsonl").splitlines()]
    check([r["trial"] for r in rows] == [1, 2, 3] and all(r["mode"] == "tcg" for r in rows), "trials")
    print("Verified three ARM trials over QGA", flush=True)
    shutdown()


if __name__ == "__main__":
    kvm = os.environ["LIBGUESTFS_BACKEND_SETTINGS"] == "force_kvm"
    run_guest(["qemu-system-x86_64", "-machine", "q35", "-accel", "kvm" if kvm else "tcg",
               "-cpu", "host" if kvm else "max", "-m", "6144", "-smp", "4", "-nic", "none",
               "-display", "none", "-serial", "file:serial.log", "-monitor", "none",
               "-drive", "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
               "-drive", "if=pflash,format=raw,file=vars.fd", "-device", "virtio-scsi-pci,id=scsi0",
               "-drive", "if=none,id=os,format=qcow2,file=clone.qcow2",
               "-device", "scsi-hd,drive=os,bus=scsi0.0,bootindex=1",
               "-device", "virtio-serial-pci", "-chardev", "socket,path=qga.sock,server=on,wait=off,id=qga",
               "-device", "virtserialport,chardev=qga,name=org.qemu.guest_agent.0"], probe)
