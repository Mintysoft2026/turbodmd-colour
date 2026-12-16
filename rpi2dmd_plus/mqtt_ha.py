"""Home Assistant over MQTT with discovery: the board appears as a device with no YAML.
Same entities as the Runboard, plus an RGB light for the colour and a picture of the screen."""
import io
import json
import threading
import time

from . import APP_NAME, VERSION, gfx, system

FEATURES = ["weather", "news", "football", "trains", "countdown", "scoreboard", "timers", "animations", "schedule", "mqtt"]
COLOUR_OPTIONS = list(gfx.COLOUR_MODES.values())


class HomeAssistant:
    def __init__(self, app):
        self.app = app
        self.client = None
        self.connected = False
        self.last_error = ""
        self.dirty = threading.Event()
        self.dev_id = "rpi2dmd_" + system.board_id()[3:].lower()
        self.base = "rpi2dmd/" + self.dev_id
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._cfg = None

    def status(self):
        if not self.app.settings["feat_mqtt"]:
            return "off"
        if self.connected:
            return "connected to " + self.app.settings["mqtt_host"]
        return "not connected" + (" (%s)" % self.last_error if self.last_error else "")

    def start(self):
        threading.Thread(target=self._run, name="mqtt", daemon=True).start()

    def changed(self):
        self.dirty.set()

    # ---------------- connection ----------------
    def _wanted(self):
        s = self.app.settings
        return (s["feat_mqtt"], s["mqtt_host"], int(s["mqtt_port"] or 1883), s["mqtt_user"], s["mqtt_password"])

    def _connect(self):
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            self.last_error = "paho-mqtt is not installed"
            return
        on, host, port, user, pw = self._cfg = self._wanted()
        try:
            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.dev_id)
        except AttributeError:          # paho-mqtt 1.x
            c = mqtt.Client(client_id=self.dev_id)
        if user:
            c.username_pw_set(user, pw)
        c.will_set(self.base + "/status", "offline", retain=True)
        c.on_connect = self._on_connect
        c.on_disconnect = self._on_disconnect
        c.on_message = self._on_message
        c.reconnect_delay_set(5, 60)
        try:
            c.connect_async(host, port, keepalive=60)
            c.loop_start()
            self.client = c
        except Exception as e:
            self.last_error = str(e)

    def _disconnect(self):
        c, self.client = self.client, None
        if c:
            try:
                c.publish(self.base + "/status", "offline", retain=True)
                c.disconnect()
                c.loop_stop()
            except Exception:
                pass
        self.connected = False

    def _on_connect(self, client, userdata, flags, rc, *a):
        ok = (rc == 0) if isinstance(rc, int) else not getattr(rc, "is_failure", False)
        if not ok:
            self.last_error = "refused (%s)" % rc
            self.app.log.add("Home Assistant: connection refused (%s)" % rc)
            return
        self.connected = True
        self.last_error = ""
        self.app.log.add("Home Assistant: connected to " + self.app.settings["mqtt_host"])
        client.subscribe(self.base + "/+/set")
        client.subscribe(self.base + "/feature/+/set")
        self._discovery(client)
        client.publish(self.base + "/status", "online", retain=True)
        self.dirty.set()

    def _on_disconnect(self, client, userdata, *a):
        if self.connected:
            self.app.log.add("Home Assistant: disconnected")
        self.connected = False

    def _on_message(self, client, userdata, msg):
        t = msg.topic[len(self.base) + 1:]
        if not t.endswith("/set"):
            return
        try:
            v = msg.payload.decode("utf-8", "replace")
        except Exception:
            return
        self.app.command(t[:-4], v, source="Home Assistant")

    def _run(self):
        last_pub = 0
        last_pic = 0
        while not self._stop.is_set():
            try:
                want = self._wanted()
                if want != self._cfg:
                    self._disconnect()
                    self._cfg = want
                    if want[0] and want[1]:
                        self._connect()
                if self.connected and self.client:
                    every = 5 if self.app.timers.running() else 60
                    if self.dirty.is_set() or time.time() - last_pub >= every:
                        self.dirty.clear()
                        last_pub = time.time()
                        self.client.publish(self.base + "/state", json.dumps(self.state()), retain=True)
                    if time.time() - last_pic >= 10:
                        last_pic = time.time()
                        self.client.publish(self.base + "/screen", self.app.backend.last_png(scale=4))
            except Exception as e:
                self.last_error = str(e)
            self.dirty.wait(2)

    # ---------------- discovery ----------------
    def _cfgmsg(self, client, comp, obj, extra):
        topic = "homeassistant/%s/%s/%s/config" % (comp, self.dev_id, obj)
        p = {"~": self.base, "uniq_id": "%s_%s" % (self.dev_id, obj), "def_ent_id": "%s.turbodmd_%s" % (comp, obj),
             "avty_t": "~/status",
             "dev": {"ids": [self.dev_id], "name": "TurboDMD Colour", "mf": "Mintysoft", "mdl": APP_NAME,
                     "sw": VERSION, "cu": "http://%s/" % (self.app.ip or "turbodmd.local")}}
        p.update(extra)
        client.publish(topic, json.dumps(p), retain=True)

    def _discovery(self, c):
        st = {"stat_t": "~/state"}
        self._cfgmsg(c, "text", "message", {"name": "Message", "cmd_t": "~/message/set", "max": 255, "icon": "mdi:message-text"})
        self._cfgmsg(c, "text", "timer", {"name": "Start timer (minutes or m:ss)", "cmd_t": "~/timer/set", "icon": "mdi:timer-outline"})
        self._cfgmsg(c, "button", "timer_stop", {"name": "Stop timer", "cmd_t": "~/timer/set", "pl_prs": "stop", "icon": "mdi:timer-off"})
        self._cfgmsg(c, "number", "brightness", dict(st, name="Brightness", cmd_t="~/brightness/set",
                                                     val_tpl="{{ value_json.brightness }}", min=0, max=100,
                                                     unit_of_meas="%", icon="mdi:brightness-6"))
        self._cfgmsg(c, "select", "colour", dict(st, name="Colour", cmd_t="~/colour/set", val_tpl="{{ value_json.colour }}",
                                                 ops=COLOUR_OPTIONS, icon="mdi:palette"))
        self._cfgmsg(c, "light", "colour_light", dict(st, name="Clock colour", schema="json", cmd_t="~/rgb/set",
                                                      supported_color_modes=["rgb"], brightness=False,
                                                      json_attr_t="~/state", icon="mdi:palette",
                                                      stat_t="~/light"))
        self._cfgmsg(c, "select", "display", dict(st, name="Display", cmd_t="~/display/set", val_tpl="{{ value_json.display }}",
                                                  ops=["Clock", "Last message", "Live info"], icon="mdi:television"))
        self._cfgmsg(c, "button", "random_anim", {"name": "Random animation", "cmd_t": "~/animation/set", "pl_prs": "random", "icon": "mdi:pinball"})
        self._cfgmsg(c, "text", "animation", {"name": "Play animation", "cmd_t": "~/animation/set", "icon": "mdi:movie-play"})
        self._cfgmsg(c, "button", "info_now", {"name": "Show live info now", "cmd_t": "~/display/set", "pl_prs": "Live info", "icon": "mdi:information"})
        self._cfgmsg(c, "sensor", "showing", dict(st, name="Showing", val_tpl="{{ value_json.showing }}", icon="mdi:eye"))
        self._cfgmsg(c, "sensor", "timer_left", dict(st, name="Timer", val_tpl="{{ value_json.timer }}", icon="mdi:timer"))
        self._cfgmsg(c, "sensor", "last_message", dict(st, name="Last message", val_tpl="{{ value_json.message }}", icon="mdi:message"))
        self._cfgmsg(c, "sensor", "cpu_temp", dict(st, name="CPU temperature", val_tpl="{{ value_json.cpu_temp }}",
                                                   unit_of_meas="°C", dev_cla="temperature", ent_cat="diagnostic"))
        self._cfgmsg(c, "image", "screen", {"name": "Screen", "image_topic": "~/screen", "content_type": "image/png", "icon": "mdi:monitor"})
        for f in FEATURES:
            if f == "mqtt":
                continue
            nice = "Brightness schedule" if f == "schedule" else f.capitalize()
            self._cfgmsg(c, "switch", "f_" + f, dict(st, name=nice, cmd_t="~/feature/%s/set" % f,
                                                     val_tpl="{{ value_json.f_%s }}" % f, ent_cat="config"))

    def state(self):
        app, s = self.app, self.app.settings
        from .note import board_text
        d = {
            "brightness": app.bright.current(),
            "colour": gfx.COLOUR_MODES.get(s["colour_mode"], "One colour"),
            "display": app.engine.display_mode(),
            "showing": app.engine.showing(),
            "timer": app.timers.text(),
            "message": board_text(app.engine.board)[:250],
            "cpu_temp": system.cpu_temp(),
        }
        for f in FEATURES:
            d["f_" + f] = "ON" if app.feature(f) else "OFF"
        if self.client:
            r, g, b = gfx.hex_rgb(s["colour"])
            self.client.publish(self.base + "/light", json.dumps({"state": "ON", "color_mode": "rgb",
                                                                  "color": {"r": r, "g": g, "b": b}}), retain=True)
        return d
