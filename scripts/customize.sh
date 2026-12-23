#!/bin/bash
# Operates in-place on a verified disposable copy. Never pass an active VM disk.
set -euo pipefail

[[ $# == 1 && -f $1 && ! -L $1 ]] || { echo "Expected one working QCOW2 file" >&2; exit 2; }
root=$(cd "$(dirname "$0")/.." && pwd)
profile=${PROFILE:-ubuntu-codex}
lists=("$root/profiles/ubuntu-base.packages")
# virt-customize preserves host ownership on upload. Guest users can share
# the build user's numeric UID, so normalize every file before first use.
extra=(--mkdir /usr/local/sbin --write "/etc/image-factory-profile:$profile")
upload() {
    local source=$1 dest=$2 mode=$3
    extra+=(--upload "$source:$dest" --run-command "chown 0:0 -- '$dest'" --chmod "$mode:$dest")
}
upload "$root/profiles/99-image-factory.cfg" /etc/cloud/cloud.cfg.d/99-image-factory.cfg 0644
extra+=(--mkdir /var/lib/cloud/scripts/per-instance)
upload "$root/scripts/first-boot.sh" /var/lib/cloud/scripts/per-instance/10-image-factory 0755
case "$profile" in
    ubuntu-base) ;;
    ubuntu-codex)
        lists+=("$root/profiles/ubuntu-codex.packages")
        upload "$root/profiles/99-image-factory-codex.cfg" /etc/cloud/cloud.cfg.d/99-image-factory-codex.cfg 0644
        upload "$root/scripts/install-codex.sh" /usr/local/sbin/image-factory-install-codex 0755
        extra+=(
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
    --no-logfile \
    --run-command 'set -e
        apt-get clean
        rm -rf /root/.npm /var/lib/apt/lists/*
        rm -f /etc/ssh/ssh_host_* /var/lib/systemd/random-seed
        if [ ! -L /var/lib/dbus/machine-id ]; then rm -f /var/lib/dbus/machine-id; fi
        : > /etc/machine-id'
