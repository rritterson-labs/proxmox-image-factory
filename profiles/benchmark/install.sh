#!/bin/bash
set -euo pipefail
touch /etc/cloud/cloud-init.disabled
systemctl mask ssh.socket ssh.service apt-daily.timer apt-daily-upgrade.timer
useradd --system --user-group --home-dir /var/lib/benchmark --shell /usr/sbin/nologin bench
install -d -m0700 -o bench -g bench /var/lib/benchmark
cd /opt/benchmark
chown -R root:root .
chmod -R go-w,a+rX .
sha256sum -c SHA256SUMS
systemctl enable benchmark.service
