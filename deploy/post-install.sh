#!/bin/bash
# Runs as root when a new version is installed (by install.sh or by the app's updater),
# before the version becomes current. Must be safe to run more than once.
# $1 = the new version's folder.
set -e
NEW="$1"
install -m 644 "$NEW/deploy/rpi2dmd-plus.service" /etc/systemd/system/rpi2dmd-plus.service
install -m 755 "$NEW/deploy/guard.sh" /opt/rpi2dmd-plus/guard.sh.next
# captive portal: while the setup hotspot is open, every web address leads to the setup page
if [ -d /etc/NetworkManager ]; then
  mkdir -p /etc/NetworkManager/dnsmasq-shared.d
  echo "address=/#/10.42.0.1" > /etc/NetworkManager/dnsmasq-shared.d/rpi2dmd-captive.conf
fi
# PLEASE WAIT on the panel before the logo: nothing may depend on it
install -m 644 "$NEW/deploy/rpi2dmd-plus-wait.service" /etc/systemd/system/rpi2dmd-plus-wait.service || true
systemctl daemon-reload || true
systemctl enable rpi2dmd-plus-wait.service 2>/dev/null || true
