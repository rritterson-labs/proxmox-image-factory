#!/bin/bash
# Operates in-place on a verified disposable copy. Never pass an active VM disk.
set -euo pipefail

[[ $# == 1 && -f $1 && ! -L $1 ]] || { echo "Expected one working QCOW2 file" >&2; exit 2; }
root=$(cd "$(dirname "$0")/.." && pwd)
profile=${PROFILE:-ubuntu-codex}
lists=("$root/profiles/ubuntu-base.packages")
extra=(--mkdir /usr/local/sbin)
case "$profile" in
    ubuntu-base) ;;
    ubuntu-codex)
        lists+=("$root/profiles/ubuntu-codex.packages")
        extra+=(
            --upload "$root/profiles/99-image-factory-codex.cfg:/etc/cloud/cloud.cfg.d/99-image-factory-codex.cfg"
            --upload "$root/scripts/install-codex.sh:/usr/local/sbin/image-factory-install-codex"
            --chown 0:0:/usr/local/sbin/image-factory-install-codex
            --chmod 0755:/usr/local/sbin/image-factory-install-codex
            --run-command /usr/local/sbin/image-factory-install-codex
            --run-command 'cp /var/lib/image-factory/codex-version /var/lib/image-factory/codex-build-version'
        )
        ;;
    *) echo "Unknown profile: $profile" >&2; exit 2 ;;
esac
packages=()
for list in "${lists[@]}"; do
    [[ -s $list ]] || exit 2
    while IFS= read -r name || [[ -n $name ]]; do
        [[ $name =~ ^[a-z0-9][a-z0-9+.-]+$ ]] || { echo "Invalid package name" >&2; exit 2; }
        packages+=("$name")
    done < "$list"
done
csv=$(IFS=,; echo "${packages[*]}")
virt-customize --format qcow2 -a "$1" \
    --update --install "$csv" \
    "${extra[@]}" \
    --upload "$root/profiles/99-image-factory.cfg:/etc/cloud/cloud.cfg.d/99-image-factory.cfg" \
    --mkdir /var/lib/cloud/scripts/per-instance \
    --upload "$root/scripts/first-boot.sh:/var/lib/cloud/scripts/per-instance/10-image-factory" \
    --chown 0:0:/var/lib/cloud/scripts/per-instance/10-image-factory \
    --chmod 0755:/var/lib/cloud/scripts/per-instance/10-image-factory \
    --run-command 'apt-get clean'
