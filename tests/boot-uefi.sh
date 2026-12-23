#!/bin/bash
# Never boot the input. An isolated overlay owns every guest write.
set -euo pipefail
disk=$(realpath "$1")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
qemu-img create -q -f qcow2 -F qcow2 -b "$disk" clone.qcow2
cp /usr/share/OVMF/OVMF_VARS_4M.fd vars.fd
echo 'instance-id: iid-firmware-test' > meta-data
cat > user-data <<'CLOUD'
#cloud-config
bootcmd:
  - |
    set -eu
    test -d /sys/firmware/efi
    if test -f /var/lib/firmware-first-boot; then
        echo EFI-SECOND-BOOT > /dev/ttyS0
        systemctl --no-block poweroff
    else
        touch /var/lib/firmware-first-boot
        sync
        echo EFI-FIRST-BOOT > /dev/ttyS0
        systemctl --no-block reboot
    fi
CLOUD
genisoimage -quiet -output seed.iso -volid cidata -joliet -rock user-data meta-data
case "$LIBGUESTFS_BACKEND_SETTINGS" in
    force_kvm) accel=kvm cpu=host ;;
    force_tcg) accel=tcg cpu=max ;;
    *) exit 2 ;;
esac
# Keep guest console output out of the Actions command stream.
trap 'tail -40 serial.log 2>/dev/null | sed "s/^/guest | /" || true' ERR
timeout 360s qemu-system-x86_64 -machine "q35,accel=$accel" -cpu "$cpu" -m 2048 -smp 2 \
    -display none -serial file:serial.log -monitor none -nic none \
    -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
    -drive if=pflash,format=raw,file=vars.fd -device virtio-scsi-pci,id=scsi0 \
    -drive if=none,id=os,format=qcow2,file=clone.qcow2 \
    -device scsi-hd,drive=os,bus=scsi0.0,bootindex=1 \
    -drive if=none,id=seed,format=raw,readonly=on,file=seed.iso \
    -device scsi-cd,drive=seed,bus=scsi0.0
grep -F 'EFI-FIRST-BOOT' serial.log
grep -F 'EFI-SECOND-BOOT' serial.log
