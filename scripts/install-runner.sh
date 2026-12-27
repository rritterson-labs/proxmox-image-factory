#!/bin/bash
# Executed only by virt-customize inside a disposable guest.
set -euo pipefail
read -r version digest < /etc/runner-release
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && $digest =~ ^[0-9a-f]{64}$ ]]
echo "$digest  /runner.tar.gz" | sha256sum --check --status
useradd --system --user-group --create-home --home-dir /home/runner --shell /usr/sbin/nologin runner
passwd -l runner
install -d -m 0700 /opt/actions-runner /var/lib/runner-guard
install -d -m 0700 -o runner -g runner /opt/runner
# Keep extraction and the listener unprivileged. No upstream dependency script.
runuser -u runner -- tar --no-same-owner -xz -C /opt/runner < /runner.tar.gz
rm /runner.tar.gz
cd /opt/runner
actual=$(runuser -u runner -- env HOME=/home/runner ./bin/Runner.Listener --version)
[[ $actual == "$version" ]]
rm -rf _diag
cd /
systemctl mask ssh.service ssh.socket apt-daily.timer apt-daily-upgrade.timer
systemctl enable runner-prepare.service
# The QGA unit is started by the virtio port's udev rule.
test -f /usr/lib/systemd/system/qemu-guest-agent.service
test "$(id -Gn runner)" = runner
