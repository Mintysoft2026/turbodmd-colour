"""TurboDMD Colour: full-colour LED display app for a Raspberry Pi driving HUB75 panels.

Copyright (C) 2026 Paul Rubens (Mfresh). Released under the GNU General Public License v3
(or any later version). See LICENSE. The names and logos are not covered by it: see BRANDING.md.
"""

# Every release gets a new, higher version (major.minor.patch) and a
# release-notes/vX.Y.Z.md file. Shown on the start-up screen and every web page.
VERSION = "2.23.0"
# What the Firmware update page lists under the version that is running: the "## Summary" of its
# release notes, word for word (a test compares them), so the page needs no internet for it.
WHATS_NEW = ("The logo appears light by light at power on",
             "MintySoft logo at shut down and restart",
             "Board address easier to read at start-up",
             "One Status report with every setting")
APP_NAME = "TurboDMD Colour"
# The name the update feed must carry, so a package for the other TurboDMD is refused.
PRODUCT = "turbodmd-colour"
DEFAULT_HOSTNAME = "turbodmd-colour"
DEFAULT_PASSWORD = "turbodmd"         # the starting web password: the pages nag until it is changed
# Boards set up before 2.7.0 started with this one; a board still on it is nagged just the same.
STARTING_PASSWORDS = (DEFAULT_PASSWORD, "rpi2dmd")
