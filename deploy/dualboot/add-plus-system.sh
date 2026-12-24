#!/bin/bash
# Put RPI2DMD Plus's own Raspberry Pi OS on the empty 4th partition of an old RPI2DMD card,
# next to the old system, without taking the card out. Run it ON THE OLD RPI2DMD over SSH:
#
#   sudo bash add-plus-system.sh --check      look only: says what it would do, changes nothing
#   sudo bash add-plus-system.sh              do it (about 20-40 minutes)
#
# What it does:
#   1. Streams the latest Raspberry Pi OS Lite (64-bit) image straight into partition 4.
#   2. Copies the new system's start-up files into /boot/plus/ and keeps the old ones.
#   3. Moves the new system's files to the start of partition 4.
#   4. Writes config-rpi2dmd.txt (the old start-up settings, unchanged) and config-plus.txt,
#      and a first-start script that sets up user pi (same password as now), SSH, your Wi-Fi,
#      the clock chip and the pictures partition.
#   5. Does NOT switch over. Switch when ready with:  sudo bash /boot/rpi2dmd-switch.sh plus
#
# Going back at any time: from the new system's hidden web page, turbodmd-colour.local/old-system,
# or `sudo rpi2dmd-switch old` over SSH. If the new system ever fails to start: take the card
# out, open it on a PC, delete config.txt and rename config-rpi2dmd.txt to config.txt.
set -euo pipefail

IMG_URL="${IMG_URL:-https://downloads.raspberrypi.com/raspios_lite_arm64_latest}"
CHECK=0; REDO=0
[ "${1:-}" = "--check" ] && CHECK=1
[ "${1:-}" = "--firstrun-only" ] && REDO=1   # new system already written: only redo its first-start set-up

say() { printf '\n\033[1;33m== %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31mSTOPPED: %s\033[0m\nNothing more was changed.\n' "$*"; exit 1; }
[ "$(id -u)" = 0 ] || die "please run with sudo"
trap 'printf "\n\033[1;31mSTOPPED at line %s. Please send this log to Claude.\033[0m\n" "$LINENO"' ERR

DISK=/dev/mmcblk0
P1=${DISK}p1; P3=${DISK}p3; P4=${DISK}p4
BOOT=/boot

say "Checking the card"
grep -q "Raspberry Pi 3" /proc/device-tree/model || die "this is not a Raspberry Pi 3 ($(tr -d '\0' </proc/device-tree/model))"
mountpoint -q $BOOT || die "$BOOT is not mounted"
[ "$(findmnt -no SOURCE $BOOT)" = "$P1" ] || die "$BOOT is not partition 1"
[ "$(blkid -o value -s PTTYPE $DISK)" = dos ] || die "the card's partition table is not the usual (dos) type"
NEW_P4=0
if [ -b $P4 ]; then
  if [ -n "$(blkid -o value -s TYPE $P4 2>/dev/null || true)" ] && [ ! -f $BOOT/plus/.rpi2dmd-plus ]; then
    die "partition 4 is not empty (it has a $(blkid -o value -s TYPE $P4) file system). Not touching it."
  fi
  grep -q "$P4" /proc/mounts && die "partition 4 is in use"
  P4_BYTES=$(blockdev --getsize64 $P4)
else
  # no 4th partition yet: use the unused space after partition 3
  [ -b $P3 ] || die "there is no partition 3 on the card"
  P3_END=$(( $(cat /sys/block/mmcblk0/mmcblk0p3/start) + $(cat /sys/block/mmcblk0/mmcblk0p3/size) ))
  DISK_SECTORS=$(cat /sys/block/mmcblk0/size)
  P4_START=$(( (P3_END + 2047) / 2048 * 2048 ))
  P4_BYTES=$(( (DISK_SECTORS - P4_START) * 512 ))
  [ "$P4_BYTES" -gt 0 ] || die "there is no unused space after partition 3"
  NEW_P4=1
  echo "Partition 4 will be made in the unused space: sector $P4_START to the end of the card"
fi
[ "$P4_BYTES" -ge $((5 * 1024 * 1024 * 1024)) ] || die "partition 4 is smaller than 5 GB"
FREE_BOOT=$(df -B1 --output=avail $BOOT | tail -1)
DISKID=$(blkid -o value -s PTUUID $DISK)
[ -n "$DISKID" ] || die "can't read the card's disk ID"
OLDROOT=$(sed -n 's/.*root=\([^ ]*\).*/\1/p' $BOOT/cmdline.txt)
echo "Card disk ID: $DISKID"
echo "Partition 4: $((P4_BYTES / 1024 / 1024)) MB, empty$([ $NEW_P4 = 1 ] && echo ' (to be made)')"
echo "Start-up partition free: $((FREE_BOOT / 1024 / 1024)) MB"
echo "Old system starts from: $OLDROOT"
[ "$FREE_BOOT" -ge $((150 * 1024 * 1024)) ] || die "the start-up partition needs 150 MB free"
case "$OLDROOT" in
  PARTUUID=*-02|/dev/mmcblk0p2) ;;
  *) die "the old system's start-up line is unusual ($OLDROOT): stopping to be safe" ;;
esac
command -v xz >/dev/null || die "xz is missing: run  sudo apt-get install -y xz-utils"
command -v curl >/dev/null || die "curl is missing"
DLDIR=$(findmnt -no TARGET $P3 || true)
[ -n "$DLDIR" ] && touch "$DLDIR/.rpi2dmd-write-test" 2>/dev/null && rm -f "$DLDIR/.rpi2dmd-write-test" || \
  die "the pictures partition (partition 3) isn't mounted for writing"
DL_FREE=$(( $(df -B1 --output=avail "$DLDIR" | tail -1) + $(stat -c %s "$DLDIR/plus-os-download.img.xz" 2>/dev/null || echo 0) ))
echo "Pictures partition free for the download: $((DL_FREE / 1024 / 1024)) MB"
[ "$DL_FREE" -ge $((700 * 1024 * 1024)) ] || die "the pictures partition needs 700 MB free for the download"
curl -fsIL --max-time 30 "$IMG_URL" >/dev/null || die "can't reach $IMG_URL (no internet, or old certificates: run  sudo apt-get install -y ca-certificates)"
echo "Raspberry Pi OS download: reachable"

# Wi-Fi details and the pi password from the old system, for the new one
WPA=/etc/wpa_supplicant/wpa_supplicant.conf
SSID=$(sed -n 's/^[[:space:]]*ssid="\(.*\)"/\1/p' $WPA | head -1)
PSK=$(sed -n 's/^[[:space:]]*psk=\(.*\)/\1/p' $WPA | head -1 | sed 's/^"\(.*\)"$/\1/')
COUNTRY=$(sed -n 's/^country=//p' $WPA | head -1); COUNTRY=${COUNTRY:-GB}
PIHASH=$(getent shadow pi | cut -d: -f2)
[ -n "$SSID" ] || die "can't find the Wi-Fi name in $WPA"
[ -n "$PIHASH" ] || die "can't read the pi user's password"
echo "Wi-Fi for the new system: $SSID (country $COUNTRY)"
echo "User pi on the new system gets the same password as now."

if [ $CHECK = 1 ]; then
  say "Check finished: everything looks right. Run again without --check to go ahead."
  exit 0
fi

if [ $REDO = 1 ]; then
  [ -f $BOOT/plus/kernel8.img ] || die "the new system isn't on the card yet: run without --firstrun-only"
  say "Redoing the new system's first-start set-up only"
fi
if [ $REDO = 0 ] && [ $NEW_P4 = 1 ]; then
  say "0/5 Making partition 4 in the unused space"
  sfdisk -d $DISK > $BOOT/partition-table-backup.txt
  echo "start=$P4_START, type=83" | sfdisk --append --no-reread $DISK
  partx -a -n 4 $DISK 2>/dev/null || partprobe $DISK 2>/dev/null || true
  sleep 2
  [ -b $P4 ] || die "partition 4 was made but this system can't see it yet: restart (sudo reboot) and run this again"
  [ "$(blkid -o value -s PTUUID $DISK)" = "$DISKID" ] || die "the card's disk ID changed unexpectedly"
fi

if [ $REDO = 0 ]; then
mkdir -p $BOOT/plus && touch $BOOT/plus/.rpi2dmd-plus   # marks partition 4 as ours, so a re-run may reuse it

say "1/5 Streaming Raspberry Pi OS Lite (64-bit) into partition 4 (30-60 minutes, depending on your internet)"
echo "From $IMG_URL"
# Download to the pictures partition first (it resumes if the connection drops), check it, then write it.
URL=$(curl -fsIL -o /dev/null -w '%{url_effective}' "$IMG_URL")
echo "Image: $URL"
DL=$DLDIR/plus-os-download.img.xz
for try in $(seq 1 30); do
  curl -fL -C - --retry 5 --retry-delay 15 --speed-limit 1000 --speed-time 120 -o "$DL" "$URL" && break
  echo "Download interrupted (try $try of 30): carrying on from where it stopped in 20 seconds"
  sleep 20
done
SUM=$(curl -fsSL "$URL.sha256" 2>/dev/null | awk '{print $1}' || true)
if [ -n "$SUM" ]; then
  echo "$SUM  $DL" | sha256sum -c - || { rm -f "$DL"; die "the download is damaged (deleted it): please run this again"; }
else
  xz -t "$DL" || { rm -f "$DL"; die "the download is damaged (deleted it): please run this again"; }
fi
xz -dc "$DL" | dd of=$P4 bs=4M conv=fsync status=progress
sync
rm -f "$DL"

say "2/5 Reading the new system's layout"
# the image's own partition table is now at the start of partition 4
read -r S1 N1 S2 N2 < <(sfdisk -d $P4 | awk -F'[=,]' '/start=/{gsub(/ /,""); s[++n]=$2; z[n]=$4} END{print s[1], z[1], s[2], z[2]}')
echo "boot: start $S1 size $N1 · root: start $S2 size $N2 (sectors)"
[ -n "$N2" ] && [ "$N2" -gt 0 ] || die "couldn't read the image's partitions"
[ $(( (S2 + N2) * 512 )) -le "$P4_BYTES" ] || die "the image is bigger than partition 4"

say "3/5 Copying the new start-up files into $BOOT/plus"
LOOP=$(losetup -f --show -o $((S1 * 512)) --sizelimit $((N1 * 512)) $P4)
MNT=$(mktemp -d)
mount -o ro "$LOOP" "$MNT"
mkdir -p $BOOT/old-firmware-backup $BOOT/plus
# keep the old firmware files once, then use the new ones (they still start the old system)
for f in bootcode.bin start.elf start_x.elf start_cd.elf start_db.elf fixup.dat fixup_x.dat fixup_cd.dat fixup_db.dat; do
  [ -f $BOOT/$f ] && [ ! -f $BOOT/old-firmware-backup/$f ] && cp $BOOT/$f $BOOT/old-firmware-backup/
done
cp -r "$MNT"/kernel8.img "$MNT"/initramfs8 "$MNT"/*.dtb "$MNT"/overlays $BOOT/plus/ 2>/dev/null || \
  cp -r "$MNT"/kernel8.img "$MNT"/*.dtb "$MNT"/overlays $BOOT/plus/
cp "$MNT"/config.txt $BOOT/plus/image-config.txt
for f in bootcode.bin start.elf fixup.dat start_cd.elf fixup_cd.dat start_x.elf fixup_x.dat start_db.elf fixup_db.dat; do
  [ -f "$MNT/$f" ] && cp "$MNT/$f" $BOOT/
done
umount "$MNT"; losetup -d "$LOOP"; rmdir "$MNT"
touch $BOOT/plus/.rpi2dmd-plus

say "4/5 Moving the new system to the start of partition 4"
dd if=$P4 of=$P4 bs=4M iflag=skip_bytes,count_bytes oflag=seek_bytes skip=$((S2 * 512)) count=$((N2 * 512)) conv=notrunc,fsync status=progress
sync

fi

say "5/5 Start-up settings for both systems"
[ -f $BOOT/config-rpi2dmd.txt ] || cp $BOOT/config.txt $BOOT/config-rpi2dmd.txt
cat > $BOOT/config-plus.txt <<EOF
# RPI2DMD Plus (new system on partition 4). The old one's settings are in config-rpi2dmd.txt.
os_prefix=plus/
arm_64bit=1
kernel=kernel8.img
auto_initramfs=1
disable_overscan=1
dtparam=audio=off
dtparam=i2c_arm=on
dtoverlay=i2c-rtc,ds1307
EOF
# first start: fstab is ignored until firstrun.sh writes a correct one for this card
cat > $BOOT/plus/cmdline.txt <<EOF
console=serial0,115200 console=tty1 root=PARTUUID=${DISKID}-04 rootfstype=ext4 rootwait rw fsck.repair=yes fstab=no systemd.mount-extra=PARTUUID=${DISKID}-01:/boot/firmware:vfat:defaults systemd.run=/boot/firmware/plus/firstrun.sh systemd.run_success_action=reboot systemd.unit=kernel-command-line.target cfg80211.ieee80211_regdom=${COUNTRY}
EOF
cat > $BOOT/plus/cmdline-normal.txt <<EOF
console=serial0,115200 console=tty1 root=PARTUUID=${DISKID}-04 rootfstype=ext4 rootwait fsck.repair=yes cfg80211.ieee80211_regdom=${COUNTRY}
EOF
cat > $BOOT/plus/firstrun.sh <<EOF
#!/bin/bash
# Runs once, the first time the new system starts. Deletes itself (and the Wi-Fi password) when done.
set +e
exec >>/boot/firmware/plus/firstrun.log 2>&1
echo "first start \$(date)"
cat > /etc/fstab <<FST
proc /proc proc defaults 0 0
PARTUUID=${DISKID}-01 /boot/firmware vfat defaults 0 2
PARTUUID=${DISKID}-04 / ext4 defaults,noatime 0 1
LABEL=RPI2DMDGIF /media/rpi2dmd vfat defaults,nofail,uid=0,gid=0,umask=022,shortname=mixed,utf8 0 2
FST
mkdir -p /media/rpi2dmd
resize2fs /dev/mmcblk0p4
echo turbodmd-colour > /etc/hostname
sed -i 's/^127\.0\.1\.1.*/127.0.1.1\tturbodmd-colour/' /etc/hosts
# Pi OS images already contain a locked "pi" user (or none): make sure pi exists, then set its password
if ! id pi >/dev/null 2>&1; then
  G=\$(for g in sudo adm dialout audio video plugdev users input netdev gpio i2c spi; do getent group \$g >/dev/null && printf '%s,' \$g; done)
  useradd -m -s /bin/bash -G "\${G%,}" pi
fi
# the image's own pi entry is a placeholder with no shell: make it a normal login user
usermod -s /bin/bash -d /home/pi pi
mkdir -p /home/pi && cp -rn /etc/skel/. /home/pi/ && chown -R pi:pi /home/pi
for g in sudo adm dialout audio video plugdev users input netdev gpio i2c spi; do getent group \$g >/dev/null && usermod -aG \$g pi; done
usermod -p '${PIHASH}' pi
usermod -U pi 2>/dev/null
rm -f /etc/ssh/sshd_config.d/rename_user.conf
echo 'pi ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/010_pi-nopasswd; chmod 440 /etc/sudoers.d/010_pi-nopasswd
echo "user pi: \$(getent shadow pi | cut -c1-8)..."
systemctl disable userconfig 2>/dev/null; systemctl enable ssh
mkdir -p /etc/NetworkManager/system-connections
cat > /etc/NetworkManager/system-connections/home-wifi.nmconnection <<NM
[connection]
id=home-wifi
type=wifi
autoconnect=true
[wifi]
mode=infrastructure
ssid=${SSID}
[wifi-security]
key-mgmt=wpa-psk
psk=${PSK}
[ipv4]
method=auto
[ipv6]
method=auto
NM
chmod 600 /etc/NetworkManager/system-connections/home-wifi.nmconnection
raspi-config nonint do_wifi_country ${COUNTRY} 2>/dev/null
timedatectl set-timezone Europe/London 2>/dev/null || ln -sf /usr/share/zoneinfo/Europe/London /etc/localtime
install -m 755 /boot/firmware/rpi2dmd-switch.sh /usr/local/sbin/rpi2dmd-switch
cp /boot/firmware/plus/cmdline-normal.txt /boot/firmware/plus/cmdline.txt
rm -f /boot/firmware/plus/firstrun.sh
echo "done \$(date)"
exit 0
EOF
chmod 600 $BOOT/plus/firstrun.sh
cat > $BOOT/rpi2dmd-switch.sh <<'EOF'
#!/bin/bash
# Choose which system starts next:  rpi2dmd-switch plus   or   rpi2dmd-switch old
# (on the old system:  sudo bash /boot/rpi2dmd-switch.sh plus)
set -e
B=/boot/firmware; [ -f $B/config-rpi2dmd.txt ] || B=/boot
case "$1" in
  plus) cp $B/config-plus.txt $B/config.txt ;;
  old)  cp $B/config-rpi2dmd.txt $B/config.txt ;;
  *) echo "Use: rpi2dmd-switch plus|old"; exit 1 ;;
esac
sync
echo "Next start: $1"
[ "$2" = "--no-reboot" ] || reboot
EOF
sync
say "Ready. The old RPI2DMD still starts as before."
echo "When you're ready to try the new system:  sudo bash /boot/rpi2dmd-switch.sh plus"
