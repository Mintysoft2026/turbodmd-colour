"""Ties everything together and runs the background jobs."""
import os
import threading
import time

from . import APP_NAME, VERSION, messages, note, startup, system, undissolve
from .backend import make_backend
from .brightness import Brightness
from .engine import Engine
from .eventlog import EventLog
from .live import Live
from .media import Library
from .migrate import import_once
from .feed import Feed
from .broker import Broker
from .ha import HomeAssistant
from .scoreboard import Scoreboard
from .sessions import Sessions
from .settings import Settings
from .timers import Timers
from .updates import Updater
from .webuse import WebUse
from .wifi import Wifi

class App:
    def __init__(self, state_dir, media_dir, simulate=False, web_port=80, api_port=7000, root="/opt/rpi2dmd-plus"):
        self.started = time.time()
        self.state_dir = state_dir
        self.media_dir = media_dir
        os.makedirs(state_dir, exist_ok=True)
        # settings.json is only there once something was changed, the log from the first run on
        first_run = not any(os.path.exists(os.path.join(state_dir, f)) for f in ("settings.json", "events.log"))
        self.log = EventLog(os.path.join(state_dir, "events.log"))
        self.switched_on = undissolve.wanted(state_dir, first_run)
        self.settings = Settings(os.path.join(state_dir, "settings.json"))
        self.sessions = Sessions(os.path.join(state_dir, "sessions.json"))
        self.log.add("%s v%s starting" % (APP_NAME, VERSION))
        for note_ in self.settings.migrated:
            self.log.add(note_)
        startup.mark("settings read")
        self.library = Library(media_dir, self.log)
        startup.mark("animations listed")
        import_once(self)
        if not simulate:
            system.set_timezone(self.settings["timezone"])
        self.bright = Brightness(self.settings)
        startup.mark("time zone set")
        self.backend = make_backend(self.settings, self.log, simulate)
        startup.mark("panel ready")
        self.size = self.backend.size
        self.scores = Scoreboard(os.path.join(state_dir, "scores.json"), self.changed)
        self.timers = Timers(self.changed)
        self.live = Live(self.settings, self.log, os.path.join(state_dir, "feeds-cache.json"))
        self.engine = Engine(self)
        self.feed = Feed(self)
        from .playing import Playing
        from .spotify import Spotify
        from .sonos import Sonos
        self.spotify = Spotify(self)
        self.sonos = Sonos(self)
        self.playing = Playing(self)          # Show what's playing (the Spotify pieces of the feed, or Sonos)
        self.scheduled = messages.Scheduler(self, os.path.join(state_dir, "scheduled.json"))
        try:
            os.remove(os.path.join(state_dir, "recent.json"))      # the recent messages of 2.13.0 and 2.14.0
        except OSError:
            pass
        self.opened_list = ("", [])           # the list of readings opened last, and its order (feeds_pages.py)
        self.live.goal = self.engine.show_goal
        self.mqtt = Broker(self)
        self.ha = HomeAssistant(self)
        self.wifi = Wifi(self) if not simulate else _NoWifi()
        self.updater = Updater(self, root)
        self.webuse = WebUse(self)
        self.startup_times = startup.Times(state_dir)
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
        self.undo = None                  # what the last bin removed, see feeds_pages.undo_bar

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
        self.engine.show_startup(appear=self.switched_on)
        self.engine.start()
        self.web = WebServer(self, self.web_port)
        self.web.start()
        self.web_ok = True
        startup.mark("web pages ready")
        self.live.start()
        self.mqtt.start()
        self.ha.start()
        self.spotify.start()
        self.sonos.start()
        self.wifi.start()
        self.webuse.start()
        if not self.simulate:
            self.startup_times.start()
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
                            startup.mark("network address")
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
        """Something was changed on a page: the connections look at their settings again at once."""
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
        if changed.keys() & {"use_ha", "ha_linked"}:
            self.updater.checkin_at = 0          # the board list shows whether Home Assistant is used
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
        if f in ("mqtt", "weather", "news", "football", "countdown", "feed"):
            return bool(s["feat_" + f])
        return False

    def info_pages(self):
        """Feed pages in the order they are shown (readings sent to the board come last)."""
        return list(self.live.PAGES) + ["feed"]

    def info_available(self, page):
        if page == "feed":
            return bool(self.feed.shown())
        return self.live.available(page)

    # ---------------- messages from the web pages ----------------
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
