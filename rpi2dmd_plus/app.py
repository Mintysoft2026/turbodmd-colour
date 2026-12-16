"""Ties everything together and runs the background jobs."""
import os
import threading
import time

from . import APP_NAME, VERSION, note, system
from .backend import make_backend
from .brightness import Brightness
from .engine import Engine
from .eventlog import EventLog
from .live import Live
from .localapi import LocalApi
from .media import Library
from .migrate import import_once
from .mqtt_ha import HomeAssistant
from .scoreboard import Scoreboard
from .settings import Settings
from .timers import Timers, parse_duration
from .updates import Updater
from .wifi import Wifi

COLOUR_BY_NAME = {"One colour": "one", "Fire": "fire", "Red to amber to green": "traffic",
                  "Two-colour gradient": "gradient", "Rainbow (moving)": "rainbow"}


class App:
    def __init__(self, state_dir, media_dir, simulate=False, web_port=80, api_port=7000, root="/opt/rpi2dmd-plus"):
        self.started = time.time()
        self.state_dir = state_dir
        self.media_dir = media_dir
        os.makedirs(state_dir, exist_ok=True)
        self.log = EventLog(os.path.join(state_dir, "events.log"))
        self.settings = Settings(os.path.join(state_dir, "settings.json"))
        self.log.add("%s v%s starting" % (APP_NAME, VERSION))
        self.library = Library(media_dir, self.log)
        import_once(self)
        if not simulate:
            system.set_timezone(self.settings["timezone"])
        self.bright = Brightness(self.settings)
        self.backend = make_backend(self.settings, self.log, simulate)
        self.size = self.backend.size
        self.scores = Scoreboard(os.path.join(state_dir, "scores.json"), self.changed)
        self.timers = Timers(self.changed)
        self.live = Live(self.settings, self.log)
        self.engine = Engine(self)
        self.mqtt = HomeAssistant(self)
        self.wifi = Wifi(self) if not simulate else _NoWifi()
        self.updater = Updater(self, root)
        self.ip = ""
        self.web_ok = False
        self.web_port, self.api_port = web_port, api_port
        self.simulate = simulate
        self.settings.on_change(self._settings_changed)
        self.last_message_from = ""

    # ---------------- start ----------------
    def start(self):
        from .web.server import WebServer
        if not self.simulate and self.settings["hostname"] == "rpi2dmd":
            # product renamed to TurboDMD Colour: the network name follows once
            self.settings.update({"hostname": system.set_hostname("turbodmd") or "turbodmd"})
            self.log.add("Network name changed to turbodmd.local")
        self.engine.show_startup()
        self.engine.start()
        self.api = LocalApi(self, self.api_port)
        self.api.start()
        self.web = WebServer(self, self.web_port)
        self.web.start()
        self.web_ok = True
        self.live.start()
        self.mqtt.start()
        self.wifi.start()
        threading.Thread(target=self._housekeeping, name="housekeeping", daemon=True).start()
        self.log.add("Web pages on port %d, Local API on port %d, panel %dx%d (%s)" % (
            self.web_port, self.api_port, self.size[0], self.size[1], self.backend.name))

    def _housekeeping(self):
        n = 0
        while True:
            try:
                self.timers.service()
                if n % 5 == 0:
                    ip = _ip()
                    if ip != self.ip:
                        if self.ip and ip and self.settings["show_ip_on_change"]:
                            self.engine.show_startup(ip_only=True)
                        if ip:
                            self.log.add("IP address " + ip)
                        self.ip = ip
                    self.updater.service()
                if n % 300 == 0 and n:
                    self.library.scan()
            except Exception as e:
                self.log.add("Housekeeping: %s" % e)
            n += 1
            time.sleep(1)

    def network_ok(self):
        return bool(self.ip) and not self.wifi.ap

    # ---------------- changes ----------------
    def changed(self):
        """Something on screen changed: tell Home Assistant."""
        try:
            self.mqtt.changed()
        except AttributeError:
            pass

    def _settings_changed(self, changed):
        self.engine.refresh()
        if any(k.startswith("feat_") or k.startswith(("weather_", "news_", "football_", "trains_")) for k in changed):
            self.live.refetch_soon()
        if "timezone" in changed and not self.simulate:
            system.set_timezone(self.settings["timezone"])
        self.changed()

    def log_message(self, source):
        self.last_message_from = source

    # ---------------- features (web page and Home Assistant switches) ----------------
    def feature(self, f):
        s = self.settings
        if f == "animations":
            return bool(s["gif_on"])
        if f == "schedule":
            return bool(s["schedule_on"])
        if f in ("scoreboard", "timers", "mqtt", "weather", "news", "football", "trains", "countdown"):
            return bool(s["feat_" + f])
        return False

    def set_feature(self, f, on):
        key = {"animations": "gif_on", "schedule": "schedule_on"}.get(f, "feat_" + f)
        if key not in self.settings.snapshot():
            return
        self.settings.update({key: bool(on)})
        if f == "scoreboard" and not on and self.scores.game:
            self.scores.end_game(False)
        if f == "timers" and not on:
            self.timers.stop()

    # ---------------- commands shared by the web pages and Home Assistant ----------------
    def send_text(self, text):
        """A typed message: on the 3 x 15 grid if it fits, otherwise it scrolls."""
        text = str(text).strip()
        if not text:
            return
        board = note.text_to_board(text)
        shown = note.board_text(board).replace(" / ", " ").replace(" ", "")
        wanted = "".join(ch for ch in text.upper() if not ch.isspace() and ch != "|")
        if len(shown) >= len(wanted):
            self.engine.show_message(board)
        else:
            self.engine.show_scroll(text)

    def command(self, what, value, source="web"):
        v = str(value).strip()
        self.bright.wake()
        if what == "message":
            self.send_text(v)
            self.log_message(source)
        elif what == "timer":
            if not self.settings["feat_timers"]:
                return
            l = v.lower()
            if l in ("stop", "0", ""):
                self.timers.stop()
            elif l == "pause":
                self.timers.pause()
            else:
                label = ""
                if " " in v:
                    v, label = v.split(" ", 1)
                self.timers.start(parse_duration(v), label)
        elif what == "brightness":
            try:
                b = max(0, min(100, int(float(v))))
            except ValueError:
                return
            self.settings.update({"brightness": b, "schedule_on": False})
        elif what == "colour":
            mode = COLOUR_BY_NAME.get(v, v if v in COLOUR_BY_NAME.values() else None)
            if mode:
                self.settings.update({"colour_mode": mode})
        elif what == "rgb":
            import json
            try:
                d = json.loads(v)
                c = d.get("color") or {}
                if c:
                    self.settings.update({"colour": "#%02x%02x%02x" % (int(c["r"]), int(c["g"]), int(c["b"])),
                                          "colour_mode": "one"})
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        elif what == "display":
            if v == "Clock":
                self.engine.show_clock()
            elif v == "Last message":
                self.engine.enter_note()
                self.engine._arm_hold()
            elif v == "Live info":
                self.engine.show_info_now()
        elif what == "animation":
            if v.lower() == "random" or not v:
                self.engine.play_random()
            else:
                f = self.library.find(v)
                if f:
                    self.engine.play(f)
        elif what.startswith("feature/"):
            self.set_feature(what[8:], v.upper() in ("ON", "1", "TRUE"))
        self.changed()


class _NoWifi:
    ap = False
    forced = False
    networks = []
    last_error = ""
    available = False

    def start(self):
        pass


def _ip():
    from .screens import local_ip
    return local_ip()
