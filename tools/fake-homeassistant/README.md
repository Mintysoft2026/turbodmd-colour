# Fake Home Assistant (test stand-in)

For checking TurboDMD Colour's Home Assistant support without a Home Assistant server.

It installs a small MQTT broker (mosquitto) on the board and a web page on port 8123 that
behaves like Home Assistant's MQTT side: it picks up the board's discovery messages, builds
the same entities, checks them against Home Assistant's own rules (`ha_rules.json`, generated
from Home Assistant 2026.12.2), and lets you press, type, slide and switch them. Every MQTT
message in and out is listed at the bottom.

Install on the board (SSH):

    curl -sL https://raw.githubusercontent.com/Mintysoft2026/turbodmd-colour/claude/project-thread-7cp1oo/tools/fake-homeassistant/setup.sh | sudo bash

Then on the board's Features page: Home Assistant on, Broker `127.0.0.1`, Port `1883`, no username/password.
Open `http://<board IP>:8123`.

Remove: same command with `| sudo bash -s remove`.

Run on any PC instead: `pip install paho-mqtt jinja2`, run your own broker, then
`python3 fake_ha.py --broker <broker IP>`.
