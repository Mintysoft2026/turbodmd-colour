"""The MQTT broker Mintyserver sends its readings to (feed.py, shared-contract.md). The board
listens on <feed prefix>/+ and mintyserver/status, and says what it can do on <base>/capabilities.

Until 2.10.0 this connection also made the board a device in Home Assistant, which could then
control it. That is gone: Home Assistant's readings are now read directly (ha.py). What the
older versions left on the broker is cleared on connecting."""
import json
import threading

from . import PRODUCT, VERSION, feed, system

# the Home Assistant entities of the older versions
_OLD_ENTITIES = [
    "text/message", "number/brightness", "select/colour", "light/colour_light", "light/panel", "text/screen_text", "text/picture",
    "select/display", "button/random_anim", "text/animation", "select/animation", "button/info_now", "sensor/showing",
    "sensor/last_message", "sensor/cpu_temp", "image/screen", "text/timer", "button/timer_stop", "sensor/timer_left",
] + ["switch/f_" + f for f in ("weather", "news", "football", "trains", "countdown", "feed", "animations", "schedule", "timers", "scoreboard")]


class Broker:
    def __init__(self, app):
        self.app = app
        self.client = None
        self.connected = False
        self.last_error = ""
        self._kick = threading.Event()
        # 2.7.0: the board's own topics are turbodmd_colour/<id> (shared-contract.md v0.10)
        bid = system.board_id()[3:].lower()
        self.dev_id = "rpi2dmd_" + bid
        self.base = "turbodmd_colour/" + bid
        self.old_base = "rpi2dmd/" + self.dev_id
        self._stop = threading.Event()
        self._cfg = None

    def status(self):
        if not self._wanted()[0]:
            return "off"
        if self.connected:
            return "connected to " + self.app.settings["mqtt_host"]
        return "not connected" + (" (%s)" % self.last_error if self.last_error else "")

    def start(self):
        threading.Thread(target=self._run, name="mqtt", daemon=True).start()

    def changed(self):
        self._kick.set()

    # ---------------- connection ----------------
    def _wanted(self):
        s = self.app.settings
        return (bool(s["feat_mqtt"] and s["feat_feed"]), s["mqtt_host"], int(s["mqtt_port"] or 1883), s["mqtt_user"], s["mqtt_password"],
                self.feed_prefix())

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
        on, host, port, user, pw, _prefix = self._cfg = self._wanted()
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
        self.app.feed.clear("m")                  # the broker or the feed topic changed: start again

    def _on_connect(self, client, userdata, flags, rc, *a):
        ok = (rc == 0) if isinstance(rc, int) else not getattr(rc, "is_failure", False)
        if not ok:
            self.last_error = "refused (%s)" % rc
            self.app.log.add("Broker: connection refused (%s)" % rc)
            return
        self.connected = True
        self.last_error = ""
        self.app.log.add("Broker: connected to " + self.app.settings["mqtt_host"])
        for t in ("status", "capabilities", "state", "light"):      # nothing is left behind under the old names
            client.publish("%s/%s" % (self.old_base, t), b"", retain=True)
        for t in ("state", "light"):
            client.publish("%s/%s" % (self.base, t), b"", retain=True)
        for e in _OLD_ENTITIES:
            comp, obj = e.split("/")
            client.publish("homeassistant/%s/%s/%s/config" % (comp, self.dev_id, obj), b"", retain=True)
        self._feed_prefix = self.feed_prefix()
        self.app.feed.clear("m")                  # the broker sends every retained piece again
        if self._feed_prefix:
            client.subscribe(self._feed_prefix + "/+")
            client.subscribe(feed.STATUS_TOPIC)
        client.publish(self.base + "/capabilities", json.dumps(self.capabilities()), retain=True)
        client.publish(self.base + "/status", "online", retain=True)

    def _on_disconnect(self, client, userdata, *a):
        if self.connected:
            self.app.log.add("Broker: disconnected")
        self.connected = False

    def _on_message(self, client, userdata, msg):
        prefix = getattr(self, "_feed_prefix", "")
        if prefix:
            self.app.feed.message(msg.topic, msg.payload, prefix)

    def _run(self):
        while not self._stop.is_set():
            try:
                want = self._wanted()
                if want != self._cfg:
                    self._disconnect()
                    self._cfg = want
                    if want[0] and want[1]:
                        self._connect()
            except Exception as e:
                self.last_error = str(e)
            self._kick.wait(2)
            self._kick.clear()
