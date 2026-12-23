#!/bin/bash
# Run the probe and the builder with the same unprivileged process credentials.
set -euo pipefail
case "${1:-}" in
    check|build) ;;
    *) exit 2 ;;
esac
if [[ -c /dev/kvm && $(stat -c %G /dev/kvm) == kvm ]] && ! id -nG | tr ' ' '\n' | grep -qx kvm; then
    sudo usermod -aG kvm "$(id -un)"
    # Existing Actions shells do not inherit newly added groups.
    exec sg kvm -c "bash scripts/runner-accel.sh $1"
fi

# Use a paused, diskless QEMU process. Require the reported accelerator, not
# just permission to open the device. No guest code runs during the probe.
probe() {
    printf 'info kvm\nquit\n' | timeout 15s qemu-system-x86_64 \
        -machine "pc,accel=$1" -nodefaults -display none -S -monitor stdio
}
if [[ -r /dev/kvm && -w /dev/kvm ]] && probe kvm | grep -F 'kvm support: enabled' >/dev/null; then
    export LIBGUESTFS_BACKEND_SETTINGS=force_kvm
else
    echo "::warning::KVM unavailable. Checking software emulation (TCG) instead."
    probe tcg >/dev/null
    export LIBGUESTFS_BACKEND_SETTINGS=force_tcg
fi
echo "libguestfs acceleration: $LIBGUESTFS_BACKEND_SETTINGS"
if [[ $1 == build ]]; then
    exec /usr/bin/python3 scripts/build_candidate.py
fi
