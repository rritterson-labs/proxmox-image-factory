#!/bin/bash
# Never boot the input. An isolated overlay owns every guest write.
set -euo pipefail
disk=$(realpath "$1")
root=$(cd "$(dirname "$0")/.." && pwd)
mode=${2:-firmware}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
qemu-img create -q -f qcow2 -F qcow2 -b "$disk" clone.qcow2
cp /usr/share/OVMF/OVMF_VARS_4M.fd vars.fd
echo "instance-id: iid-$mode-test" > meta-data
seed=(user-data meta-data)
nic=none
if [[ $mode == network || $mode == runner ]]; then
    mac=52:54:00:12:34:56
    nic="user,model=virtio-net-pci,mac=$mac,restrict=on,ipv6=off"
    sed "s/REPLACE_WITH_VM_MAC/$mac/" "$root/examples/network-config.yaml" > network-config
    # Restricted SLIRP omits DHCP router and DNS options. Exercise the
    # site's static override path for networkd-wait-online --dns while
    # retaining restrict=on. No external resolution is required.
    cat >> network-config <<'NET'
    nameservers:
      addresses: [10.0.2.3]
    routes:
      - to: default
        via: 10.0.2.2
NET
    seed+=(network-config)
    if [[ $mode == runner ]]; then
        cp "$root/tests/runner-boot.yaml" user-data
    else
        cat "$root/profiles/99-image-factory.cfg" "$root/tests/network-boot.yaml" > user-data
    fi
    first=NETWORK-FIRST-OK
    second=NETWORK-SECOND-OK
else
    first=EFI-FIRST-BOOT
    second=EFI-SECOND-BOOT
    cat > user-data <<'CLOUD'
#cloud-config
bootcmd:
  - |
    set -eu
    test -d /sys/firmware/efi
    boot_id=$(cat /proc/sys/kernel/random/boot_id)
    if test -f /var/lib/firmware-first-boot; then
        test "$boot_id" != "$(cat /var/lib/firmware-first-boot)"
        echo EFI-SECOND-BOOT > /dev/ttyS0
        systemctl --no-block poweroff
    else
        echo "$boot_id" > /var/lib/firmware-first-boot
        sync
        echo EFI-FIRST-BOOT > /dev/ttyS0
        systemctl --no-block reboot
    fi
CLOUD
fi
if [[ $mode == network ]]; then
    # Install the production unit on the overlay with an inert CLI.
    sed 's/^/      /' "$root/profiles/codex-remote.service" > unit-content
    sed -i '/^      # CODEX_UNIT$/r unit-content' user-data
fi
genisoimage -quiet -output seed.iso -volid cidata -joliet -rock "${seed[@]}"
case "$LIBGUESTFS_BACKEND_SETTINGS" in
    force_kvm) accel=kvm cpu=host ;;
    force_tcg) accel=tcg cpu=max ;;
    *) exit 2 ;;
esac
# Keep guest console output out of the Actions command stream.
report_failure() {
    echo "UEFI probe failed. Checking boot milestones."
    if [[ $mode == runner ]]; then
        # Report only fixed milestones. Never replay the guest console.
        for stage in 'Cloud-init' 'runner-prepare.service' 'QEMU Guest Agent' 'Rebooting' 'Powering off'; do
            if grep -aiqF "$stage" serial.log; then echo "Observed $stage"; fi
        done
        return
    fi
    if grep -aqF "$first" serial.log; then echo "First boot reached"; fi
    if [[ $mode == network ]]; then
        # Only the disposable public fixture has diagnostic output. Strip
        # controls and punctuation that could form runner commands.
        LC_ALL=C grep -aE 'NETWORK-(LEASE-OK|FIRST-OK|REBOOT|SECOND-OK|CLOUD-OK)|cloud-init.*(WARNING|[Ff]ail|ERROR|finished)|status:|^ *- .*([Ee]rror|[Ff]ail)' serial.log |
            LC_ALL=C tr -cd 'a-zA-Z0-9 ./_()=\n-' | cut -c1-200 | tail -25 || true
    fi
}
trap report_failure ERR
# shellcheck disable=SC2054 # Commas separate QEMU drive options within each argument.
qemu=(qemu-system-x86_64 -machine "q35,accel=$accel" -cpu "$cpu" -m 2048 -smp 2 \
    -display none -serial file:serial.log -monitor none -nic "$nic" \
    -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
    -drive if=pflash,format=raw,file=vars.fd -device virtio-scsi-pci,id=scsi0 \
    -drive if=none,id=os,format=qcow2,file=clone.qcow2 \
    -device scsi-hd,drive=os,bus=scsi0.0,bootindex=1 \
    -drive if=none,id=seed,format=raw,readonly=on,file=seed.iso \
    -device scsi-cd,drive=seed,bus=scsi0.0)
if [[ $mode == runner ]]; then
    timeout 1000s python3 "$root/tests/runner_boot.py" "${qemu[@]}" \
        -device virtio-serial-pci -chardev socket,path=qga.sock,server=on,wait=off,id=qga \
        -device virtserialport,chardev=qga,name=org.qemu.guest_agent.0
    exit 0
fi
timeout 540s "${qemu[@]}"
grep -aqF "$first" serial.log
grep -aqF "$second" serial.log
echo 'q35 UEFI boot and reboot passed with distinct kernel boot IDs'
