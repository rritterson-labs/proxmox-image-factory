#!/bin/bash
# Ubuntu 26.04 Actions host only. Never change the guest or edit the runner's sources.
set -euo pipefail
sources=$(cd "$(dirname "$0")" && pwd)/builder.sources
apt=(apt-get -o "Dir::Etc::sourcelist=$sources" -o Dir::Etc::sourceparts=-
     -o Acquire::Languages=none -o Acquire::Retries=3)
case "${1:-}" in
    check)
        # Resolve the effective sources without downloading packages or requiring sudo.
        urls=$("${apt[@]}" --print-uris update | cut -d "'" -f 2)
        for suite in resolute resolute-updates resolute-security; do
            host=archive.ubuntu.com
            if [[ $suite == resolute-security ]]; then host=security.ubuntu.com; fi
            grep -Fx "https://$host/ubuntu/dists/$suite/InRelease" <<< "$urls"
        done
        if grep -Ev '^https://(archive|security)\.ubuntu\.com/ubuntu/' <<< "$urls"; then
            echo "Unexpected builder APT source" >&2
            exit 1
        fi
        ;;
    install)
        sudo "${apt[@]}" update -o APT::Update::Error-Mode=any
        sudo "${apt[@]}" install -y --no-install-recommends \
            dhcpcd-base passt ovmf genisoimage acl gnupg gpgv guestfs-tools python3-guestfs qemu-system-x86 qemu-utils
        ;;
    *) echo "Usage: $0 check|install" >&2; exit 2 ;;
esac
