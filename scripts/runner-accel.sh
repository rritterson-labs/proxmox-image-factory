#!/bin/bash
# Run the probe and the builder with the same unprivileged process credentials.
set -euo pipefail
case "${1:-}" in
    check|build|packages|firmware|candidate-boot) ;;
    *) exit 2 ;;
esac
if [[ -c /dev/kvm && $(stat -c %G /dev/kvm) == kvm && $(id -gn) != kvm ]] &&
    ! id -nG | tr ' ' '\n' | grep -qx kvm; then
    # Test group setup separately so a failed build is never retried as TCG.
    if command -v sg >/dev/null && sudo usermod -aG kvm "$(id -un)" &&
        sg kvm -c "id -gn" | grep -qx kvm; then
        exec sg kvm -c "bash scripts/runner-accel.sh $1"
    fi
    echo "::warning::Could not activate the KVM group. Probing existing access."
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
# Select QEMU user networking for networked libguestfs operations only.
# libguestfs 1.58 probes "passt --help" and falls back to SLIRP when absent.
# Avoid changing the host package installation or the guest configuration.
if [[ $1 == packages || $1 == build ]]; then
    netdir=$(mktemp -d)
    printf '#!/bin/sh\nexit 127\n' > "$netdir/passt"
    chmod 700 "$netdir/passt"
    export PATH="$netdir:$PATH"
fi
case "$1" in
    build) exec /usr/bin/python3 scripts/build_candidate.py ;;
    packages|firmware) exec /usr/bin/python3 scripts/check_guest.py "$1" ;;
    candidate-boot) exec bash tests/boot-uefi.sh candidate/ubuntu-codex-26.04-amd64.qcow2 ;;
esac
