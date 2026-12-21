"""Home Assistant over MQTT with discovery: the board appears as a device with no YAML.
Same entities as the Runboard, plus an RGB light for the colour and a picture of the screen.

The same connection also carries the data feed (feed.py): the board listens on
<feed prefix>/+ and mintyserver/status, and says what it can do on <base>/capabilities."""
import io
import json
import threading
import time

from . import APP_NAME, PRODUCT, VERSION, feed, gfx, system

FEATURES = ["weather", "news", "football", "trains", "countdown", "feed", "animations", "schedule", "mqtt"]
COLOUR_OPTIONS = list(gfx.COLOUR_MODES.values())


class HomeAssistant:
    def __init__(self, app):
        self.app = app
        self.client = None
        self.connected = False
        self.last_error = ""
        self.dirty = threading.Event()
        # 2.7.0: the board's own topics are turbodmd_colour/<id> (shared-contract.md v0.10).
        # dev_id keeps its old form on purpose: Home Assistant knows the device and every
        # entity by it, so their names, history and automations survive the change.
        bid = system.board_id()[3:].lower()
        self.dev_id = "rpi2dmd_" + bid
        self.base = "turbodmd_colour/" + bid
        self.old_base = "rpi2dmd/" + self.dev_id       # still listened to, for automations written before 2.7.0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._cfg = None
        self._anims_sent = None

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
        return (s["feat_mqtt"], s["mqtt_host"], int(s["mqtt_port"] or 1883), s["mqtt_user"], s["mqtt_password"],
                self.feed_prefix(), bool(s["use_ha"]))

    def feed_prefix(self):
        """The topic the data feed is read from ("" = feed off or the topic is not usable)."""
        s = self.app.settings
        return feed.clean_prefix(s["feed_prefix"]) if s["feat_feed"] else ""

    def capabilities(self):
        """What this board can do with the data feed (shared-contract.md, "Abilities")."""
        s = self.app.settings
        return {"product": PRODUCT, "version": VERSION, "feed": 1, "feed_on": bool(self.feed_prefix()),
                "feed_prefix": feed.clean_prefix(s["feed_prefix"]), "cols": 15, "rows": 3, "scroll": False,
                "colours": "rgb", "bars": True, "max_pieces": feed.MAX_PIECES}

    def _connect(self):
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            self.last_error = "paho-mqtt is not installed"
            return
        on, host, port, user, pw, _prefix, _ha = self._cfg = self._wanted()
        try:
            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="turbodmd_colour_" + self.base.rsplit("/", 1)[1])
        except AttributeError:          # paho-mqtt 1.x
            c = mqtt.Client(client_id="turbodmd_colour_" + self.base.rsplit("/", 1)[1])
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
        self.app.feed.clear()                    # the broker or the feed topic changed: start again

    def _on_connect(self, client, userdata, flags, rc, *a):
        ok = (rc == 0) if isinstance(rc, int) else not getattr(rc, "is_failure", False)
        if not ok:
            self.last_error = "refused (%s)" % rc
            self.app.log.add("Home Assistant: connection refused (%s)" % rc)
            return
        self.connected = True
        self.last_error = ""
        self.app.log.add("Home Assistant: connected to " + self.app.settings["mqtt_host"])
        for base in (self.base, self.old_base):
            client.subscribe(base + "/+/set")
            client.subscribe(base + "/feature/+/set")
        for t in ("status", "capabilities", "state", "light"):      # nothing is left behind under the old name
            client.publish("%s/%s" % (self.old_base, t), b"", retain=True)
        self._feed_prefix = self.feed_prefix()
        self.app.feed.clear()                    # the broker sends every retained piece again
        if self._feed_prefix:
            client.subscribe(self._feed_prefix + "/+")
            client.subscribe(feed.STATUS_TOPIC)
        if self.app.settings["use_ha"]:
            client.subscribe(self.base + "/feed/+")        # readings sent by Home Assistant
            client.subscribe(self.old_base + "/feed/+")
        client.publish(self.base + "/capabilities", json.dumps(self.capabilities()), retain=True)
        self._discovery(client)
        client.publish(self.base + "/status", "online", retain=True)
        self.dirty.set()

    def _on_disconnect(self, client, userdata, *a):
        if self.connected:
            self.app.log.add("Home Assistant: disconnected")
        self.connected = False

    def _on_message(self, client, userdata, msg):
        topic = msg.topic
        if topic.startswith(self.old_base + "/"):
            topic = self.base + topic[len(self.old_base):]
        if not topic.startswith(self.base + "/"):
            prefix = getattr(self, "_feed_prefix", "")
            if prefix:
                self.app.feed.message(msg.topic, msg.payload, prefix)
            return
        t = topic[len(self.base) + 1:]
        if t.startswith("feed/"):
            item = t[5:]
            if self.app.settings["use_ha"] and item and "/" not in item and not any(ch.isspace() for ch in item):
                self.app.feed.update(item, bytes(msg.payload), "h")
            return
        if not t.endswith("/set"):
            return
        if t == "picture/set":
            self.app.bright.wake()
            self.app.show_picture(bytes(msg.payload), source="Home Assistant")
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
                    if self._anim_options() != self._anims_sent:
                        self._anim_select(self.client)
                    every = 60
                    if self.dirty.is_set() or time.time() - last_pub >= every:
                        if self.dirty.is_set():
                            time.sleep(0.5)       # let the panel switch to the new screen first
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
        for old in ("text/%s/timer", "button/%s/timer_stop", "sensor/%s/timer_left", "switch/%s/f_timers"):   # Timers removed in 2.2.0
            c.publish("homeassistant/%s/config" % (old % self.dev_id), "", retain=True)
        self._cfgmsg(c, "number", "brightness", dict(st, name="Brightness", cmd_t="~/brightness/set",
                                                     val_tpl="{{ value_json.brightness }}", min=0, max=100,
                                                     unit_of_meas="%", icon="mdi:brightness-6"))
        self._cfgmsg(c, "select", "colour", dict(st, name="Colour", cmd_t="~/colour/set", val_tpl="{{ value_json.colour }}",
                                                 ops=COLOUR_OPTIONS, icon="mdi:palette"))
        c.publish("homeassistant/light/%s/colour_light/config" % self.dev_id, "", retain=True)   # 1.0 name
        c.publish("homeassistant/switch/%s/f_scoreboard/config" % self.dev_id, "", retain=True)  # Scoreboard removed in 1.1.0
        self._cfgmsg(c, "light", "panel", dict(name="Panel", schema="json", cmd_t="~/panel/set", stat_t="~/light",
                                               supported_color_modes=["rgb"], brightness=True, brightness_scale=100,
                                               icon="mdi:led-strip-variant"))
        self._cfgmsg(c, "text", "screen_text", {"name": "Screen text", "cmd_t": "~/text/set", "max": 255,
                                                "icon": "mdi:format-text"})
        self._cfgmsg(c, "text", "picture", {"name": "Picture (link)", "cmd_t": "~/picture/set", "max": 255,
                                            "icon": "mdi:image"})
        self._cfgmsg(c, "select", "display", dict(st, name="Display", cmd_t="~/display/set", val_tpl="{{ value_json.display }}",
                                                  ops=["Clock", "Last message", "Feeds"], icon="mdi:television"))
        self._cfgmsg(c, "button", "random_anim", {"name": "Random animation", "cmd_t": "~/animation/set", "pl_prs": "random", "icon": "mdi:pinball"})
        c.publish("homeassistant/text/%s/animation/config" % self.dev_id, "", retain=True)       # 1.0: was a text box
        self._anim_select(c)
        self._cfgmsg(c, "button", "info_now", {"name": "Show the feeds now", "cmd_t": "~/display/set", "pl_prs": "Feeds", "icon": "mdi:information"})
        self._cfgmsg(c, "sensor", "showing", dict(st, name="Showing", val_tpl="{{ value_json.showing }}", icon="mdi:eye"))
        self._cfgmsg(c, "sensor", "last_message", dict(st, name="Last message", val_tpl="{{ value_json.message }}", icon="mdi:message"))
        self._cfgmsg(c, "sensor", "cpu_temp", dict(st, name="CPU temperature", val_tpl="{{ value_json.cpu_temp }}",
                                                   unit_of_meas="°C", dev_cla="temperature", ent_cat="diagnostic"))
        self._cfgmsg(c, "image", "screen", {"name": "Screen", "image_topic": "~/screen", "content_type": "image/png", "icon": "mdi:monitor"})
        for f in FEATURES:
            if f == "mqtt":
                continue
            nice = {"schedule": "Dark period", "feed": "Data feed"}.get(f, f.capitalize())
            self._cfgmsg(c, "switch", "f_" + f, dict(st, name=nice, cmd_t="~/feature/%s/set" % f,
                                                     val_tpl="{{ value_json.f_%s }}" % f, ent_cat="config"))

    def _anim_options(self):
        return ["Random animation"] + sorted(set(self.app.library.names(self.app.settings["gif_off"])), key=str.lower)

    def _anim_select(self, c):
        """A drop-down of the GIFs on the card (sent again whenever the library changes)."""
        ops = self._anim_options()
        self._anims_sent = ops
        self._cfgmsg(c, "select", "animation", {"name": "Play animation", "cmd_t": "~/animation/set",
                                                "stat_t": "~/state", "val_tpl": "{{ value_json.animation }}",
                                                "ops": ops, "icon": "mdi:movie-play"})

    def state(self):
        app, s = self.app, self.app.settings
        from .note import board_text
        d = {
            "brightness": app.bright.current(),
            "colour": gfx.COLOUR_MODES.get(s["colour_mode"], "One colour"),
            "display": app.engine.display_mode(),
            "showing": app.engine.showing(),
            "message": board_text(app.engine.board)[:250],
            "cpu_temp": system.cpu_temp(),
            "animation": self._anim_state(),
        }
        for f in FEATURES:
            d["f_" + f] = "ON" if app.feature(f) else "OFF"
        if self.client:
            r, g, b = gfx.hex_rgb(s["colour"])
            bright = app.bright.scheduled()
            light = {"state": "ON" if bright > 0 else "OFF", "color_mode": "rgb", "color": {"r": r, "g": g, "b": b}}
            if bright > 0:
                light["brightness"] = bright
            self.client.publish(self.base + "/light", json.dumps(light), retain=True)
        return d

    def _anim_state(self):
        """The GIF playing now if it is in the list, otherwise "Random animation"."""
        sh = self.app.engine.showing()
        if sh.startswith("animation "):
            name = sh[10:]
            if name in (self._anims_sent or []):
                return name
        return "Random animation"
