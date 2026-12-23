#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

# cloud-init runs this once for each new instance ID.
apt-get -o APT::Update::Error-Mode=any update
apt-get -o DPkg::Lock::Timeout=300 -o Dpkg::Options::=--force-confold -y full-upgrade
if [[ -x /usr/local/sbin/image-factory-install-codex ]]; then
    /usr/local/sbin/image-factory-install-codex
fi
touch /run/image-factory-upgraded
