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
if [[ $profile != ubuntu-runner && $profile != ubuntu-benchmark ]]; then
    upload "$root/profiles/99-image-factory.cfg" /etc/cloud/cloud.cfg.d/99-image-factory.cfg 0644
    extra+=(--mkdir /var/lib/cloud/scripts/per-instance)
    upload "$root/scripts/first-boot.sh" /var/lib/cloud/scripts/per-instance/10-image-factory 0755
fi
case "$profile" in
    ubuntu-runner)
        lists=("$root/profiles/ubuntu-runner.packages")
        files="$root/profiles/runner"
        extra+=(--mkdir /usr/local/libexec --mkdir /etc/systemd/system/qemu-guest-agent.service.d)
        upload "$files/cloud.cfg" /etc/cloud/cloud.cfg.d/99-image-factory-runner.cfg 0644
        upload "$files/agent.conf" /etc/systemd/system/qemu-guest-agent.service.d/runner.conf 0644
        upload "$files/release" /etc/runner-release 0644
        upload "$files/ready.py" /usr/local/libexec/runner-ready 0755
        for unit in runner-prepare.service runner-inbox.path runner-inbox.service; do
            upload "$files/$unit" "/etc/systemd/system/$unit" 0644
        done
        if [[ ${2:-} != --check-packages ]]; then
            [[ -f ${RUNNER_ARCHIVE:-} && ! -L $RUNNER_ARCHIVE && ${RUNNER_GENERATION:-} =~ ^[a-zA-Z0-9.-]{1,128}$ ]] || exit 2
            upload "$RUNNER_ARCHIVE" /runner.tar.gz 0600
            upload "$root/scripts/install-runner.sh" /install-runner.sh 0700
            extra+=(--write "/etc/runner-generation:$RUNNER_GENERATION" --run-command "/install-runner.sh" --delete /install-runner.sh)
        fi
        ;;
    ubuntu-benchmark)
        lists=("$root/profiles/ubuntu-benchmark.packages")
        files="$root/profiles/benchmark"
        if [[ ${2:-} != --check-packages ]]; then
            extra+=(--mkdir /opt/benchmark/qualification)
            upload "$files/SHA256SUMS" /opt/benchmark/SHA256SUMS 0644
            upload "$files/benchmark.service" /etc/systemd/system/benchmark.service 0644
            upload "$files/run.sh" /opt/benchmark/run.sh 0755
            upload "$files/install.sh" /opt/benchmark/install.sh 0755
            while read -r hash name; do
                [[ $hash =~ ^[0-9a-f]{64}$ && $name =~ ^(guest[.]tar[.]gz|qualification/[a-z_]+[.](json|py))$ ]] || exit 2
                upload "$root/payload/$name" "/opt/benchmark/$name" 0644
            done < "$files/SHA256SUMS"
            extra+=(--run-command /opt/benchmark/install.sh)
        fi
        ;;
    ubuntu-base) ;;
    ubuntu-codex)
        lists+=("$root/profiles/ubuntu-codex.packages")
        upload "$root/profiles/99-image-factory-codex.cfg" /etc/cloud/cloud.cfg.d/99-image-factory-codex.cfg 0644
        extra+=(--mkdir /etc/systemd/user)
        upload "$root/profiles/codex-remote.service" /etc/systemd/user/codex-remote.service 0644
        extra+=(--run-command 'systemctl --global enable codex-remote.service')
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
# shellcheck disable=SC2016  # Expand host inside the guest.
preflight='set -e
    ip -4 route
    grep -q "^nameserver " /etc/resolv.conf || { echo "Missing appliance resolver" >&2; exit 1; }
    ip -4 route show default | grep -q "via " || { echo "Missing appliance gateway" >&2; exit 1; }
    for host in '"$hosts"'; do
        getent ahostsv4 "$host" >/dev/null || { echo "Guest DNS failed for $host" >&2; exit 1; }
    done
    apt-get -o Acquire::Retries=2 -o APT::Update::Error-Mode=any update'
customize=(virt-customize --network --format qcow2 -a "$1" --no-logfile --run-command "$preflight")
if [[ ${2:-} == --check-packages ]]; then
    if [[ $profile == ubuntu-codex ]]; then
        customize+=(--run-command 'curl -fsS --retry 2 --max-time 30 https://registry.npmjs.org/@openai%2fcodex/latest -o /dev/null')
    fi
    exec "${customize[@]}" --run-command "apt-get -s install ${packages[*]}"
fi
"${customize[@]}" \
    --run-command 'DEBIAN_FRONTEND=noninteractive apt-get -y -o Dpkg::Options::=--force-confnew upgrade' \
    --run-command "DEBIAN_FRONTEND=noninteractive apt-get -y -o Dpkg::Options::=--force-confnew install ${packages[*]}" \
    "${extra[@]}" \
    --run-command 'set -e
        apt-get clean
        rm -rf /root/.npm /var/lib/apt/lists/*
        rm -f /etc/ssh/ssh_host_* /var/lib/systemd/random-seed
        if [ ! -L /var/lib/dbus/machine-id ]; then rm -f /var/lib/dbus/machine-id; fi
        : > /etc/machine-id'
