#!/bin/bash
# Fake Home Assistant for testing TurboDMD Colour's Home Assistant support.
#   Install:  curl -sL <this file's raw URL> | sudo bash
#   Remove:   curl -sL <this file's raw URL> | sudo bash -s remove
# Installs a small MQTT broker (mosquitto) and the fake Home Assistant web page on port 8123.
set -e
BRANCH="${FAKE_HA_BRANCH:-claude/project-thread-7cp1oo}"
RAW="https://raw.githubusercontent.com/Mintysoft2026/turbodmd-colour/$BRANCH/tools/fake-homeassistant"
DIR=/opt/fake-homeassistant
[ "$(id -u)" = 0 ] || { echo "Please run with sudo"; exit 1; }

if [ "$1" = "remove" ]; then
  systemctl disable --now fake-homeassistant 2>/dev/null || true
  rm -f /etc/systemd/system/fake-homeassistant.service; systemctl daemon-reload
  rm -rf "$DIR"
  apt-get remove -y -q mosquitto >/dev/null 2>&1 || true
  echo "Fake Home Assistant and the MQTT broker are removed."
  exit 0
fi

echo "1/3 Installing the MQTT broker (mosquitto)... this can take a minute"
apt-get update -q >/dev/null
apt-get install -y -q mosquitto python3-paho-mqtt python3-jinja2 >/dev/null
systemctl enable --now mosquitto >/dev/null 2>&1

echo "2/3 Downloading the fake Home Assistant..."
mkdir -p "$DIR"
curl -fsSL "$RAW/fake_ha.py" -o "$DIR/fake_ha.py"
curl -fsSL "$RAW/ha_rules.json" -o "$DIR/ha_rules.json"

echo "3/3 Starting it..."
cat > /etc/systemd/system/fake-homeassistant.service <<UNIT
[Unit]
Description=Fake Home Assistant (test stand-in)
After=network-online.target mosquitto.service
[Service]
ExecStart=/usr/bin/python3 $DIR/fake_ha.py --broker 127.0.0.1 --web-port 8123
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now fake-homeassistant >/dev/null 2>&1
systemctl restart fake-homeassistant
sleep 2
IP=$(hostname -I | awk '{print $1}')
echo
echo "Done. Open  http://$IP:8123  in your browser."
echo "On the board's Features page: turn on Home Assistant, Broker = 127.0.0.1, Port = 1883, no username or password."
