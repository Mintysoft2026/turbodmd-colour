#!/bin/bash
# TurboDMD Colour installer for Raspberry Pi OS (Bookworm or newer, Lite is fine).
#
#   curl -sSL https://mintysoft2026.github.io/turbodmd-colour/install.sh | sudo bash
#
# Options (after "sudo bash -s --" when piped, or directly when run from a file):
#   --local DIR        install from a copy of the source (no download)
#   --version X.Y.Z    install that release instead of the newest
#   --keep-hostname    don't rename the Pi to "turbodmd-colour"
#   --no-reboot        don't offer to restart at the end
#
# Safe to run again: it updates what is there and keeps your settings
# (/var/lib/rpi2dmd-plus) and pictures (/media/rpi2dmd).
set -euo pipefail

SITE="https://mintysoft2026.github.io/turbodmd-colour"
ROOT=/opt/rpi2dmd-plus
STATE=/var/lib/rpi2dmd-plus
MEDIA=/media/rpi2dmd
# rpi-rgb-led-matrix, pinned to a tested commit (GPL-2.0-or-later)
HZELLER_URL="https://github.com/hzeller/rpi-rgb-led-matrix"
HZELLER_COMMIT="6d137a4abea24dbb543844462862b508938670f7"

LOCAL="" WANT="" KEEP_HOST=0 REBOOT=1
while [ $# -gt 0 ]; do
  case "$1" in
    --local) LOCAL="$2"; shift ;;
    --version) WANT="$2"; shift ;;
    --keep-hostname) KEEP_HOST=1 ;;
    --no-reboot) REBOOT=0 ;;
    *) echo "Unknown option $1"; exit 1 ;;
  esac
  shift
done

say() { printf '\n\033[1;33m== %s\033[0m\n' "$*"; }
[ "$(id -u)" = 0 ] || { echo "Please run with sudo."; exit 1; }
BOOT=/boot/firmware; [ -d $BOOT ] || BOOT=/boot

say "1/8 Installing the system packages (this can take 10 minutes)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3 python3-venv python3-dev python3-pil python3-paho-mqtt python3-pip \
  git build-essential cmake ninja-build openssl iw network-manager unattended-upgrades curl locales

say "2/8 The LED panel library (rpi-rgb-led-matrix)"
mkdir -p $ROOT/versions $STATE
if [ ! -x $ROOT/venv/bin/python ]; then
  python3 -m venv --system-site-packages $ROOT/venv
fi
if ! $ROOT/venv/bin/python -c "import rgbmatrix" 2>/dev/null; then
  $ROOT/venv/bin/pip install --no-cache-dir "rgbmatrix @ git+$HZELLER_URL@$HZELLER_COMMIT"
fi

say "3/8 The pictures folder"
if blkid -L RPI2DMDGIF >/dev/null 2>&1; then
  # the old RPI2DMD data partition: use its GIFs and fonts where they are
  mkdir -p $MEDIA
  grep -q "LABEL=RPI2DMDGIF" /etc/fstab || \
    echo "LABEL=RPI2DMDGIF $MEDIA vfat defaults,nofail,uid=0,gid=0,umask=022,shortname=mixed,utf8 0 2" >> /etc/fstab
  systemctl daemon-reload
  mountpoint -q $MEDIA || mount $MEDIA || true
  echo "Using the old pictures partition at $MEDIA"
else
  mkdir -p $MEDIA/gif $MEDIA/fonts
fi

say "4/8 Getting TurboDMD Colour"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
if [ -n "$LOCAL" ]; then
  VERSION=$(sed -nE 's/^VERSION = "([0-9.]+)".*/\1/p' "$LOCAL/rpi2dmd_plus/__init__.py")
  mkdir -p "$TMP/pkg"
  cp -r "$LOCAL/rpi2dmd_plus" "$LOCAL/deploy" "$LOCAL/LICENSE" "$LOCAL/BRANDING.md" "$LOCAL/THIRD-PARTY.md" "$TMP/pkg/"
  SRC="$TMP/pkg"
else
  curl -fsSL "$SITE/latest.json" -o "$TMP/latest.json"
  read -r VERSION PKG SUM SIG < <(python3 - "$TMP/latest.json" "$WANT" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); want = sys.argv[2]
rels = [d] + (d.get("previous") or [])
r = next((x for x in rels if not want or x.get("version") == want), None)
if not r: sys.exit("version %s is not listed" % want)
print(r["version"], r["package"], r.get("sha256", "-"), r.get("sig") or "-")
PY
)
  echo "Version $VERSION"
  curl -fL --progress-bar "$PKG" -o "$TMP/pkg.tar.gz"
  if [ "$SUM" != "-" ]; then
    echo "$SUM  $TMP/pkg.tar.gz" | sha256sum -c - || { echo "The download is damaged. Nothing was changed."; exit 1; }
  fi
  mkdir -p "$TMP/pkg"
  tar -xzf "$TMP/pkg.tar.gz" -C "$TMP/pkg"
  SRC=$(find "$TMP/pkg" -maxdepth 2 -type d -name rpi2dmd_plus -printf '%h\n' | head -1)
  KEY="$SRC/rpi2dmd_plus/release_key.pem"
  if [ -f "$KEY" ] && [ -f "$ROOT/current/rpi2dmd_plus/release_key.pem" ] && [ "$SIG" != "-" ]; then
    curl -fsSL "$SIG" -o "$TMP/pkg.sig"
    openssl pkeyutl -verify -pubin -inkey "$ROOT/current/rpi2dmd_plus/release_key.pem" -rawin \
      -in "$TMP/pkg.tar.gz" -sigfile "$TMP/pkg.sig" || { echo "Signature check failed. Nothing was changed."; exit 1; }
  fi
fi

say "5/8 Installing version $VERSION"
rm -rf "$ROOT/versions/$VERSION"
cp -r "$SRC" "$ROOT/versions/$VERSION"
bash "$ROOT/versions/$VERSION/deploy/post-install.sh" "$ROOT/versions/$VERSION"
install -m 755 "$ROOT/versions/$VERSION/deploy/guard.sh" $ROOT/guard.sh
if [ -L $ROOT/current ]; then
  OLD=$(basename "$(readlink -f $ROOT/current)")
  [ "$OLD" != "$VERSION" ] && echo "{\"previous\": \"$OLD\"}" > $STATE/update-state.json
fi
ln -sfn "versions/$VERSION" $ROOT/current.new && mv -Tf $ROOT/current.new $ROOT/current
rm -f $STATE/trial      # installed by hand: no trial

say "6/8 Raspberry Pi settings for the panel"
CFG=$BOOT/config.txt
add_cfg() { grep -qxF "$1" "$CFG" || echo "$1" >> "$CFG"; }
sed -i 's/^dtparam=audio=on/dtparam=audio=off/' "$CFG"
add_cfg "dtparam=audio=off"                 # the panel library needs the sound hardware's timer
add_cfg "dtparam=i2c_arm=on"
add_cfg "dtoverlay=i2c-rtc,ds1307"          # the clock chip on the HUB75 hat
echo "blacklist snd_bcm2835" > /etc/modprobe.d/rpi2dmd-no-audio.conf
apt-get remove -y -q fake-hwclock >/dev/null 2>&1 || true
timedatectl set-timezone Europe/London || true
timedatectl set-ntp true || true
if [ $KEEP_HOST = 0 ]; then
  hostnamectl set-hostname turbodmd-colour
  sed -i 's/^127\.0\.1\.1.*/127.0.1.1\tturbodmd-colour/' /etc/hosts
fi
# Raspberry Pi OS security updates install by themselves (separate from app updates)
echo 'APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";' > /etc/apt/apt.conf.d/20auto-upgrades

say "7/8 Starting the service"
systemctl daemon-reload
systemctl enable rpi2dmd-plus
systemctl restart rpi2dmd-plus

say "8/8 Done"
IP=$(hostname -I | awk '{print $1}')
echo "TurboDMD Colour v$VERSION is installed."
echo "Web pages: http://$IP/  (or http://$(hostname).local/)  user admin, board password turbodmd on a new board: change it under Settings, Board password."
if [ $REBOOT = 1 ]; then
  echo "A restart is needed once so the panel settings (sound off, clock chip) take effect."
  if [ -t 0 ]; then
    read -r -p "Restart now? [Y/n] " a
    case "$a" in n|N) ;; *) reboot ;; esac
  else
    echo "Restart now with:  sudo reboot"
  fi
fi
