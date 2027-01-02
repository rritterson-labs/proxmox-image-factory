#!/bin/bash
# Run the probe and the builder with the same unprivileged process credentials.
set -euo pipefail
case "${1:-}" in
    check|build|build-runner|runner|benchmark|packages|network|firmware|probe) ;;
    *) exit 2 ;;
esac
if [[ $1 != probe && -c /dev/kvm && $(stat -c %G /dev/kvm) == kvm && $(id -gn) != kvm ]] &&
    ! id -nG | tr ' ' '\n' | grep -qx kvm; then
    # Test group setup separately so a failed build is never retried as TCG.
    if command -v sg >/dev/null && sudo usermod -aG kvm "$(id -un)" &&
        sg kvm -c "id -gn" | grep -qx kvm; then
        exec sg kvm -c "bash scripts/runner-accel.sh $1"
    fi
    echo "::warning::Could not activate the KVM group. Probing existing access."
fi

# Only hosted builds pass through group activation. Local builds call probe directly.
case "$1" in
    build) exec /usr/bin/python3 -B scripts/build.py ubuntu-codex --github --output build-output ;;
    build-runner) exec /usr/bin/python3 -B scripts/build.py ubuntu-runner --github --output build-output ;;
esac

# Use a paused, diskless QEMU process. Require the reported accelerator, not
# just permission to open the device. No guest code runs during the probe.
probe() {
    printf 'info kvm\nquit\n' | timeout 15s qemu-system-x86_64 \
        -machine "pc,accel=$1" -nodefaults -display none -S -monitor stdio
}
if [[ -r /dev/kvm && -w /dev/kvm ]] && probe kvm | grep -F 'kvm support: enabled' >/dev/null; then
    export LIBGUESTFS_BACKEND_SETTINGS=force_kvm
else
    echo "::warning::KVM unavailable. Checking software emulation (TCG) instead." >&2
    probe tcg >/dev/null
    export LIBGUESTFS_BACKEND_SETTINGS=force_tcg
fi
if [[ $1 == probe ]]; then
    echo "$LIBGUESTFS_BACKEND_SETTINGS"
    exit 0
fi
echo "libguestfs acceleration: $LIBGUESTFS_BACKEND_SETTINGS"
if [[ $1 == benchmark ]]; then exec /usr/bin/python3 -B scripts/benchmark_candidate.py; fi
if [[ $1 != check ]]; then
    exec /usr/bin/python3 scripts/check_guest.py "$1"
fi
