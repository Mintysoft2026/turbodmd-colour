"""Ties everything together and runs the background jobs."""
import os
import threading
import time

from . import APP_NAME, VERSION, messages, note, order, system
from .backend import make_backend
from .brightness import Brightness
from .engine import Engine
from .eventlog import EventLog
from .live import Live
from .media import Library
from .migrate import import_once
from .feed import Feed
from .mqtt_ha import HomeAssistant
from .scoreboard import Scoreboard
from .sessions import Sessions
from .settings import Settings
from .timers import Timers, parse_duration
from .updates import Updater
from .wifi import Wifi
from . import screens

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
        self.sessions = Sessions(os.path.join(state_dir, "sessions.json"))
        self.log.add("%s v%s starting" % (APP_NAME, VERSION))
        for note_ in self.settings.migrated:
            self.log.add(note_)
        self.library = Library(media_dir, self.log)
        import_once(self)
        if not simulate:
            system.set_timezone(self.settings["timezone"])
        self.bright = Brightness(self.settings)
        self.backend = make_backend(self.settings, self.log, simulate)
        self.size = self.backend.size
        self.scores = Scoreboard(os.path.join(state_dir, "scores.json"), self.changed)
        self.timers = Timers(self.changed)
        self.live = Live(self.settings, self.log, os.path.join(state_dir, "feeds-cache.json"))
        self.engine = Engine(self)
        self.feed = Feed(self)
        from .playing import Playing
        self.playing = Playing(self)          # Show what's playing (the Spotify pieces of the feed)
        self.scheduled = messages.Scheduler(self, os.path.join(state_dir, "scheduled.json"))
        self.mqtt = HomeAssistant(self)
        self.wifi = Wifi(self) if not simulate else _NoWifi()
        self.updater = Updater(self, root)
        self.ip = ""
        self.web_ok = False
        self.web_port = web_port          # api_port: the Vestaboard message service on port 7000 was removed in 2.6.0
        self.simulate = simulate
        if self.settings["gif_categories"]:     # 1.0's "folders to play" becomes "folders turned off"
            chosen = set(self.settings["gif_categories"])
            self.settings.update({"gif_categories": [],
                                  "gif_off": sorted(c for c in self.library.categories if c not in chosen)})
        if self.settings["feat_scoreboard"] or self.settings["guest_scoreboard"]:
            self.settings.update({"feat_scoreboard": False, "guest_scoreboard": False})   # removed in 1.1.0
        self.settings.on_change(self._settings_changed)
        self.last_message_from = ""

    # ---------------- start ----------------
    def start(self):
        from .web.server import WebServer
        if self.settings["hostname_apply"]:
            # the settings were moved to a new network name (see Settings._migrate): tell the
            # system once. The IP address does not change, only the .local name.
            name = self.settings["hostname"]
            if not self.simulate:
                name = system.set_hostname(name) or name
            self.settings.update({"hostname": name, "hostname_apply": False})
            self.log.add("This board is now %s.local (its IP address has not changed)" % name)
        self.engine.show_startup()
        self.engine.start()
        self.web = WebServer(self, self.web_port)
        self.web.start()
        self.web_ok = True
        self.live.start()
        self.mqtt.start()
        self.wifi.start()
        threading.Thread(target=self._housekeeping, name="housekeeping", daemon=True).start()
        self.log.add("Web pages on port %d, panel %dx%d (%s)" % (
            self.web_port, self.size[0], self.size[1], self.backend.name))

    def _housekeeping(self):
        n = 0
        while True:
            try:
                self.timers.service()
                self.scheduled.service()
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
        pages = [p for p in self.live.PAGES if any(k == "feat_" + p or k.startswith(p + "_") or
                                                   (p == "weather" and k == "openweather_key") for k in changed)]
        if pages:
            self.live.refetch_soon(pages)
        if "timezone" in changed and not self.simulate:
            system.set_timezone(self.settings["timezone"])
        self.changed()

    def show_web_message(self, text, font, size, colour, hold_s, source="web page"):
        """A message from the Send a message page: shown at once, for hold_s seconds (0 = until changed)."""
        text = str(text).strip()
        if not text:
            return
        self.bright.wake()
        self.engine.show_held(messages.MessageScreen(self, text, font, size, colour), hold_s=max(0, int(hold_s)))
        self.log_message(source)

    def show_vesta_message(self, text, flap, strategy, hold_s, source="web page"):
        """A message sent "as Vestaboard" from the Send a message page (2.6.0): on the 3 x 15
        grid of tiles, with or without flap flips, arriving in one of the Vestaboard's own transitions."""
        text = str(text).strip()
        if not text:
            return
        if strategy not in note.STANDARD:
            strategy = note.STANDARD[0]
        self.engine.show_message(note.text_to_board(text), strategy, flip=bool(flap), hold_s=max(0, int(hold_s)))
        self.log_message(source)

    def log_message(self, source):
        self.last_message_from = source

    # ---------------- features (web page and Home Assistant switches) ----------------
    def feature(self, f):
        s = self.settings
        if f == "animations":
            return bool(s["gif_on"])
        if f == "schedule":
            return bool(s["dark_on"])
        if f in ("mqtt", "weather", "news", "football", "trains", "countdown", "feed"):
            return bool(s["feat_" + f])
        return False

    def info_pages(self):
        """Feed pages in the order they are shown (readings sent to the board come last)."""
        return list(self.live.PAGES) + ["feed"]

    def info_available(self, page):
        if page == "feed":
            return bool(self.feed.shown())
        return self.live.available(page)

    def set_feature(self, f, on):
        key = {"animations": "gif_on", "schedule": "dark_on"}.get(f, "feat_" + f)
        if key not in self.settings.snapshot():
            return
        c = {key: bool(on)}
        if f == "animations" and on:            # they play as a step of the Display order, so make sure there is one
            c["order"] = order.with_animations(self.settings["order"])
        self.settings.update(c)
        if f == "scoreboard" and not on and self.scores.game:
            self.scores.end_game(False)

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
        elif what == "brightness":
            try:
                b = max(0, min(100, int(float(v))))
            except ValueError:
                return
            self.settings.update({"brightness": b, "dark_on": False})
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
        elif what == "text":
            if v:
                self.engine.show_held(screens.FreeTextScreen(self, v))
                self.log_message(source)
        elif what == "picture":
            self.show_picture(value, source)
        elif what == "panel":
            self.panel_light(v)
        elif what == "display":
            if v == "Clock":
                self.engine.show_clock()
            elif v == "Last message":
                self.engine.enter_note()
                self.engine._arm_hold()
            elif v in ("Feeds", "Live info"):
                self.engine.show_info_now()
        elif what == "animation":
            if v.lower() in ("random", "random animation") or not v:
                self.engine.play_random()
            else:
                f = self.library.find(v)
                if f:
                    self.engine.play(f)
        elif what.startswith("feature/"):
            self.set_feature(what[8:], v.upper() in ("ON", "1", "TRUE"))
        self.changed()


    # ---------------- Home Assistant extras ----------------
    PICTURE_MAX = 8 * 1024 * 1024

    def show_picture(self, value, source="Home Assistant"):
        """A picture as raw bytes (PNG/JPEG/GIF...) or an http(s) link to one. Links are
        fetched in the background so Home Assistant is never kept waiting."""
        def work():
            import io
            from urllib.request import Request, urlopen
            from .media import decode
            data, title = value, "picture"
            try:
                if isinstance(data, str) or not data[:4] or bytes(data[:8]).lower().startswith((b"http://", b"https:/")):
                    url = (data if isinstance(data, str) else bytes(data).decode("utf-8", "replace")).strip()
                    if not url.lower().startswith(("http://", "https://")):
                        self.log.add("Picture from %s ignored: not a picture or a http(s) link" % source)
                        return
                    title = url.rsplit("/", 1)[-1][:60]
                    with urlopen(Request(url, headers={"User-Agent": "TurboDMD"}), timeout=15) as r:
                        data = r.read(self.PICTURE_MAX + 1)
                if len(data) > self.PICTURE_MAX:
                    self.log.add("Picture from %s ignored: bigger than 8 MB" % source)
                    return
                frames = decode(io.BytesIO(bytes(data)), self.size, fit="fit", max_frames=500)
            except Exception as e:
                self.log.add("Picture from %s could not be shown: %s" % (source, e))
                return
            self.bright.wake()
            self.engine.show_held(screens.PictureScreen(self, frames, title))
            self.log.add("Picture from %s" % source)
            self.changed()
        threading.Thread(target=work, name="picture", daemon=True).start()

    def panel_light(self, v):
        """Home Assistant's "Panel" light: on/off, brightness and colour in one control.
        Off = brightness 0 (the old brightness comes back with on)."""
        import json
        try:
            d = json.loads(v)
            assert isinstance(d, dict)
        except (ValueError, AssertionError):
            d = {"state": v.upper()}
        ch = {}
        st = str(d.get("state", "ON")).upper()
        cur = int(self.settings["brightness"])
        if st == "OFF":
            if cur > 0 or self.settings["dark_on"]:
                self._panel_was = cur if cur > 0 else 50
            ch.update(brightness=0, dark_on=False)
            self.bright.wake_until = 0
        else:
            if "brightness" in d:
                try:
                    ch["brightness"] = max(1, min(100, int(round(float(d["brightness"])))))
                except (TypeError, ValueError):
                    pass
            elif cur == 0:
                ch["brightness"] = getattr(self, "_panel_was", 50) or 50
            if "brightness" in ch:
                ch["dark_on"] = False
            c = d.get("color") or {}
            try:
                if c:
                    ch.update(colour="#%02x%02x%02x" % (int(c["r"]), int(c["g"]), int(c["b"])), colour_mode="one")
            except (KeyError, TypeError, ValueError):
                pass
        if ch:
            self.settings.update(ch)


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
