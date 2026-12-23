#!/bin/bash
# Operates in-place on a verified disposable copy. Never pass an active VM disk.
set -euo pipefail

[[ $# == 1 || ( $# == 2 && $2 == --check-packages ) ]] || exit 2
[[ -f $1 && ! -L $1 ]] || { echo "Expected one working QCOW2 file" >&2; exit 2; }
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
# Resolve from inside the same libguestfs appliance used for installation.
# Only validated Debian package names can enter this command.
hosts="archive.ubuntu.com security.ubuntu.com"
if [[ $profile == ubuntu-codex ]]; then hosts+=" registry.npmjs.org"; fi
# The temporary appliance may have working TCP but no usable DNS server.
# Resolve only the public package endpoints on the runner and restore the
# original hosts file before the disk can leave this process.
network=(--network --format qcow2 -a "$1" --no-logfile
    --run-command 'set -e
        test ! -e /etc/hosts.factory-original
        cp -p /etc/hosts /etc/hosts.factory-original
        sha256sum /etc/hosts > /etc/hosts.factory-sha256')
for host in $hosts; do
    answers=$(getent ahostsv4 "$host") || { echo "Runner DNS failed for $host" >&2; exit 1; }
    while read -r ip type _; do
        [[ $type == STREAM ]] || continue
        [[ $ip =~ ^[0-9]+(\.[0-9]+){3}$ ]] || exit 1
        network+=(--append-line "/etc/hosts:$ip $host")
    done <<< "$answers"
done
restore=(--run-command 'set -e
    mv -f /etc/hosts.factory-original /etc/hosts
    sha256sum -c /etc/hosts.factory-sha256
    rm /etc/hosts.factory-sha256')
# shellcheck disable=SC2016  # Expand host inside the guest.
preflight='set -e
    ip -4 route || true
    for host in '"$hosts"'; do
        getent ahostsv4 "$host" >/dev/null || { echo "Guest DNS failed for $host" >&2; exit 1; }
    done
    apt-get -o Acquire::Retries=2 -o APT::Update::Error-Mode=any update'
customize=(virt-customize "${network[@]}" --run-command "$preflight")
if [[ ${2:-} == --check-packages ]]; then
    if [[ $profile == ubuntu-codex ]]; then
        customize+=(--run-command 'curl -fsS --retry 2 --max-time 30 https://registry.npmjs.org/@openai%2fcodex/latest -o /dev/null')
    fi
    exec "${customize[@]}" --run-command "apt-get -s install ${packages[*]}" "${restore[@]}"
fi
"${customize[@]}" \
    --run-command 'DEBIAN_FRONTEND=noninteractive apt-get -y -o Dpkg::Options::=--force-confnew upgrade' \
    --run-command "DEBIAN_FRONTEND=noninteractive apt-get -y -o Dpkg::Options::=--force-confnew install ${packages[*]}" \
    "${extra[@]}" "${restore[@]}" \
    --run-command 'set -e
        apt-get clean
        rm -rf /root/.npm /var/lib/apt/lists/*
        rm -f /etc/ssh/ssh_host_* /var/lib/systemd/random-seed
        if [ ! -L /var/lib/dbus/machine-id ]; then rm -f /var/lib/dbus/machine-id; fi
        : > /etc/machine-id'
