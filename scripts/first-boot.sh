#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

profile=$(</etc/image-factory-profile)
case "$profile" in
    ubuntu-base|ubuntu-codex) ;;
    *) echo "Invalid image profile" >&2; exit 1 ;;
esac

# cloud-init runs this once for each new instance ID.
apt-get -o APT::Update::Error-Mode=any update
apt-get -o DPkg::Lock::Timeout=300 -o Dpkg::Options::=--force-confold -y full-upgrade
if [[ $profile == ubuntu-codex ]]; then
    /usr/local/sbin/image-factory-install-codex
    # cloud-init has created the restricted account by this stage.
    loginctl enable-linger codex
fi
touch /run/image-factory-upgraded
