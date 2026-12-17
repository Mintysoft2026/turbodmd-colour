#!/bin/bash
# Refuses a build that would publish something private or not ours to share:
# Wi-Fi passwords, API keys, private keys, the old RPI2DMD app, its fonts or animations.
# Run from the top of the repository. Exit code 1 = refused.
set -u
fail=0
bad() { echo "REFUSED: $*"; fail=1; }
files=$(git ls-files 2>/dev/null || find . -type f -not -path './.git/*')

# 1. Pictures, animations and fonts: only the openly licensed fonts in rpi2dmd_plus/fonts/
for f in $files; do
  case "${f,,}" in
    rpi2dmd_plus/fonts/*.ttf|rpi2dmd_plus/fonts/ofl-*.txt) ;;
    *.gif|*.ttf|*.otf|*.woff|*.woff2|*.fon|*.bdf) bad "$f (fonts and animations stay on your own card)" ;;
    *.img|*.img.xz|*.img.gz|*.zip) bad "$f (card images and archives don't belong in the repository)" ;;
  esac
  case "$f" in
    *opt/RPI2DMD*|*RPI2DMD_Anim_clock*|*RPI2DMD_Show_Image*|*go.sh) bad "$f (looks like part of the old RPI2DMD app)" ;;
    *.pem|*.key|*id_rsa*|*id_ed25519*)
      [ "$f" = rpi2dmd_plus/release_key.pem ] && grep -q "BEGIN PUBLIC KEY" "$f" || bad "$f (key file)" ;;
    *wpa_supplicant*|*.nmconnection|*rpi2dmd-wifi.txt) bad "$f (Wi-Fi settings file)" ;;
  esac
done

# 2. Secrets inside text files
scan() { grep -nIE "$1" $files 2>/dev/null | grep -v '^scripts/check_no_secrets.sh:' | grep -vE "$2"; }
hits=$(scan 'BEGIN (RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY' '^$')
[ -n "$hits" ] && bad "private key found:"$'\n'"$hits"
hits=$(scan '^[[:space:]]*(psk|wifi_psk|Wifi_psk)[[:space:]]*=[[:space:]]*"?[^"[:space:]]{8,}' 'example|YOUR_|\$\{?PSK|<')
[ -n "$hits" ] && bad "Wi-Fi password found:"$'\n'"$hits"
hits=$(scan '(OpenWeather_ID|appid|api_key|apikey|X-Auth-Token|token)["'\'']?[[:space:]]*[:=][[:space:]]*["'\'']?[0-9a-f]{32}' 'example|YOUR_')
[ -n "$hits" ] && bad "API key found:"$'\n'"$hits"
hits=$(scan 'gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{40,}|AKIA[0-9A-Z]{16}' '^$')
[ -n "$hits" ] && bad "access token found:"$'\n'"$hits"

[ $fail = 0 ] && echo "No secrets, fonts or animations found: OK"
exit $fail
