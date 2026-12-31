# TurboDMD Colour

Open-source app for a Raspberry Pi 3 driving HUB75 RGB LED panels (2 × 64×32 = 128×32), written
from scratch in Python as a replacement for the closed RPI2DMD clock. It does everything the
original did (clock, animations by category, hour-by-hour brightness, file upload, pause,
restart, shut down, Wi-Fi from a file on the card, the DS1307 clock chip) plus:

- **Messages** typed on the board's own web page, shown as a DMD message or in the style of a Vestaboard (3 rows of 15 tiles, flip-flap animation, the six real transitions). The port 7000 Local API was removed in 2.6.0
- **Countdown** to a date
- **Built-in feeds**, each with its own settings page and ON/OFF button on the Feeds pages, with request limits no setting can get round: weather (Open-Meteo, no key), RSS news, Premier League scores (football-data.org, your own key), started and stopped by a button on Home, and Spotify "Now Playing" (your own Spotify Premium and Spotify app) and Sonos "Now Playing" (your own Sonos key; asked over the internet, only while it shows)
- **Home Assistant feeds**: any reading from your own Home Assistant, read over the home network with an access token (`rpi2dmd_plus/ha.py`, from 2.10.0)
- **Data feed** over MQTT: ready-made readings ("pieces") from Mintyserver, shown with the other feeds, switched on and off by group or one by one, with a colour per reading and stale readings dimmer (`rpi2dmd_plus/feed.py`, from 2.1.0)
- **Wi-Fi setup hotspot** `TurboDMD-Colour-Setup` when no Wi-Fi is found for 3 minutes
- **Display order**: up to eight steps of clock, animations and feeds, each for a set time, round and round
- **Show what's playing on Spotify now**: the track from the data feed's five `spotify` pieces or Home Assistant's Spotify player, with a progress bar and album picture
- **Safe updates** from GitHub releases: 30-day automatic install, hold list, automatic roll-back, and Revert on a page of its own (`/revert`, linked from nowhere)
- **Diagnostics**: display tests with how to fix faults, system information, event log, a report you can email

## Install

On Raspberry Pi OS Lite (64-bit):

```
curl -sSL https://mintysoft2026.github.io/turbodmd-colour/install.sh | sudo bash
```

Then open `http://turbodmd-colour.local` (user `admin`, board password `turbodmd`: change it under Settings, Board password).

To put it next to an old RPI2DMD system on the same card instead, see `deploy/dualboot/add-plus-system.sh`.

## Fonts and animations

None are included. Copy your own `.ttf` fonts into `fonts/` and GIFs into `gif/<Category>/` on the
card's pictures partition, or drag them onto the Add animations and Add fonts pages. Three openly licensed pixel fonts
(SIL OFL) come built in.

## Developing

```
pip install pillow paho-mqtt pytest
python -m pytest -q
python -m rpi2dmd_plus --simulate --state-dir /tmp/state --media-dir /tmp/media --web-port 8080
```

Releases: bump `VERSION` in `rpi2dmd_plus/__init__.py`, add `release-notes/vX.Y.Z.md`, merge to
`main`. List a version in `release-notes/hold.txt` to stop boards installing it on their own.
`scripts/check_no_secrets.sh` refuses any build containing keys, Wi-Fi passwords, fonts or GIFs.

Signing (from 2.7.0): the Ed25519 public key is `rpi2dmd_plus/release_key.pem` and the matching
private key is the repository secret `RELEASE_SIGNING_KEY`. Boards from 2.7.0 refuse an update file
that is not signed with it, and the release workflow refuses to build without the secret.

An urgent release: put its version number on a line of `release-notes/urgent.txt`. Boards on 2.7.0
or later look for updates hourly and install an urgent one as soon as they see it.

The daily check-in (board ID, product, version, Home Assistant on or off) goes to the address in
`release-notes/checkin-url.txt`; the service is in `service/checkin/`.

## Licence, names and logos

Copyright © 2026 Paul Rubens (Mfresh).

- **The software** is under the GPL-3.0 or later: see `LICENSE`.
- **The names and logos** are not. You may give away exact, unchanged copies with them. They must come out of any
  changed version you share, and may not be on anything sold without permission. See [BRANDING.md](BRANDING.md); the logo
  files are all in `rpi2dmd_plus/branding/`.
- **Other people's work** in it is listed in [THIRD-PARTY.md](THIRD-PARTY.md).

**Source code:** the whole source of every version is in this repository, under its tag (such as `v2.16.0`), and each
package is itself the source.

**Installing your own changed version:** copy the source to the Raspberry Pi and run
`sudo bash deploy/install.sh --local <folder>`. No signing key is needed for that. The key only protects updates that boards
fetch by themselves, so turn automatic updates off on a board that runs your own version.
