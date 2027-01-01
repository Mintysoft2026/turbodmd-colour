"""Settings: one JSON file kept outside the version folders, so updates never touch it.

Secrets (passwords, API keys) live in the same file but are never shown back in
web pages, reports or logs: see SECRET_KEYS and public().
"""
import copy
import json
import os
import shutil
import threading

from . import DEFAULT_HOSTNAME, DEFAULT_PASSWORD, VERSION

# The layout number of the settings file. It goes up whenever a new version changes what a
# saved setting means. Before the first change the old file is copied to
# settings.before-schema-N.json (N = the new number) so it can be put back by hand.
SCHEMA = 11
TEXT_COLOUR_KEYS = ("weather_text_colour", "mini_clock_colour", "news_text_colour", "countdown_text_colour", "spotify_text_colour", "sonos_text_colour")

SECRET_KEYS = {
    "admin_password", "openweather_key", "football_key",
    "mqtt_password", "ha_token", "spotify_token", "sonos_secret", "sonos_token",
}

DEFAULTS = {
    # --- panel (rpi-rgb-led-matrix options, same names as the old RPI2DMD) ---
    "panel_cols": 64, "panel_rows": 32, "panel_chain": 2, "panel_parallel": 1,
    "gpio_slowdown": 2, "rgb_order": "RGB", "pwm_bits": 11, "pwm_lsb_ns": 130,
    "multiplexing": 0, "row_addr_type": 0, "hardware_mapping": "regular",
    "panel_type": "", "pixel_mapper": "", "scan_mode": 0, "limit_refresh_hz": 0,
    "panel_swap": False,              # 2.17.0: the left and right panels are wired the other way round
    "panel_picture": "normal",        # and panels fitted upside down: normal, upside, left or right (backend.PICTURES)
    "disable_hw_pulsing": False, "inverse_colors": False, "led_extra_options": "",
    "fps": 30,

    # --- brightness ---
    "brightness": 80,                 # % whenever the screen is on
    "dark_on": False,                 # 2.5.0 "Dark period": the screen is off between the two times
    "dark_from": "00:00", "dark_to": "08:00",
    # Before 2.5.0: a brightness schedule. No longer used; kept so an older version still finds them.
    "schedule_on": False,
    "schedule_mode": "hourly",
    "hourly_brightness": [30] * 24,
    "periods": [],
    "wake_pct": 40, "wake_secs": 60,

    # --- what plays when nothing else is showing (old RPI2DMD loop) ---
    "gif_on": True, "date_on": False, "weather_screen_on": False,
    "gif_categories": [],             # old rule (1.0): empty = every folder; replaced by gif_off
    "gif_off": [],                    # GIF folders turned off under Installed animations
    "anim_every_min": 0,              # 0 = a GIF between every clock (old RPI2DMD); N = one every N minutes
    "anim_speed_pct": 100,
    # 2.7.0 "Display order": up to eight steps of [what, seconds], round and round (order.py).
    # It replaced clock_secs, anim_every_min, weather_screen_on, info_every_min and info_secs.
    "order": [["clock", 45], ["anim", 45]],
    "playing_for": "stop",            # the "how long" last chosen with Show what's playing (playing.HOW_LONG)
    "transition": "cut",              # cut, wipe-left, wipe-right, slide-left, slide-up, fade, dissolve, random

    # --- clock ---
    # 2.5.0: 10 to 60 seconds; "%l:%M %p" (12h) or "%H:%M" (24h); always in the middle
    "clock_secs": 30, "clock_format": "%l:%M %p", "clock_align": 4, "clock_x": 1, "clock_y": 1,
    "clock_colour": "red",             # 2.5.0: red, green, white, fire, rainbow, ice (clockfonts.COLOURS)
    "clock_font": "builtin:PressStart2P-Regular.ttf", "clock_size": 16, "clock_smooth": False,
    "clock_style": "run18",            # run18, run15, bold18, bold15 (ready-drawn digits) or "own" (the font below)
    "clock_fill": "colour",            # before 2.5.0 a pattern could fill the clock; now always clock_colour
    "clock_pattern": "PatternSpiral.gif", "clock_background": "None",
    # --- date ---
    "date_secs": 2.5, "date_format": "%d %b %y", "date_locale": "en_GB", "date_align": 4,
    "date_x": 1, "date_y": 1, "date_font": "builtin:Silkscreen-Regular.ttf", "date_size": 16,
    "date_smooth": False, "date_fill": "pattern", "date_pattern": "PatternXenon2Small.png",
    "date_background": "None",

    # --- colours (Runboard colour modes, in full RGB) ---
    "colour_mode": "one",             # one, fire, traffic (red-amber-green), gradient, rainbow
    "colour": "#ff3c00",              # one-colour pick
    "colour2": "#ffd000",             # second colour for "gradient"
    "theme": "",                      # name of a saved theme ("" = none)
    "themes": {},
    "night_theme_on": False, "night_theme": "", "night_from": "22:00", "night_to": "07:00",
    "colour_up": "#00ff40", "colour_other": "#ff0000",

    # --- messages on the Vestaboard grid (sent "as Vestaboard" from the web page, or from Home
    #     Assistant). The port 7000 service and its key were removed in 2.6.0. ---
    "hold_min": 10, "flip_effect": True, "flap_ms": 96, "flip_steps": 0,
    "tile_grey": 22, "hinge": False, "note_text_colour": "#fff0c8",

    # --- features (each also a Home Assistant switch) ---
    "feat_weather": False, "feat_news": False, "feat_football": False,
    "feat_countdown": False, "feat_scoreboard": False, "feat_timers": False, "feat_mqtt": False,
    "feat_feed": False,               # data feed pieces over MQTT (shared-contract.md section 3)
    "feed_prefix": "mintyserver/feed/turbodmd_colour",
    "always_clock": True,             # a small clock at the top right while feeds and animations show
    "corner_clock_size": "regular",   # the small clock: regular (3 x 5 digits), large (5 x 7) or adaptive (large where the top line fits beside it)
    "mini_clock_colour": "#ff0000",
    "feed_groups_off": [],            # groups switched off on the Feeds pages: "m:lexus" (m Mintyserver, h Home Assistant)
    "feed_items_off": [],             # and single Mintyserver readings: "m:lexus.odometer"
    # Home Assistant feeds (2.10.0, ha.py). Its readings are off unless they are in ha_on.
    "use_ha": False, "ha_url": "", "ha_token": "", "ha_linked": False,
    # The Spotify row on the Mintyserver and Home Assistant pages: is its button on Home? (2.10.1)
    "spotify_m": True, "spotify_h": False, "spotify_cover": True, "spotify_bar": True,
    # Spotify asked directly (2.19.0, spotify.py): the owner's own Client ID, the sign-in and when it was given
    "feat_spotify": False, "spotify_id": "", "spotify_token": "", "spotify_at": 0,
    # Sonos (sonos.py): the owner's own Key and Secret, the sign-in and when it was given
    "feat_sonos": False, "sonos_id": "", "sonos_secret": "", "sonos_token": "", "sonos_at": 0, "sonos_cover": True, "sonos_bar": True,
    "ha_on": [], "ha_removed": [], "ha_groups_removed": [],     # entity ids; removed = not listed any more
    "ha_names": {},                   # names typed for the panel: entity id -> name
    # 2.5.0: a reading the board has not met before arrives switched off. These are the ones it has met.
    "feed_items_seen": [],
    "feed_learn_until": 0,            # -1 = an upgraded board: the readings it already shows are learnt, not switched off
    # --- messages from the web page (2.3.0): the choices last used ---
    "msg_font": "arcade", "msg_size": "medium", "msg_colour": "white",
    "msg_hold_n": 30, "msg_hold_unit": "minutes",      # minutes, hours or forever
    "msg_as": "dmd", "msg_strategy": "column",         # 2.6.0: Send as DMD or Vestaboard, and the Vestaboard transition
    "guest_scoreboard": False,
    "info_every_min": 2, "info_secs": 10,
    # feed settings
    "weather_lat": "51.51", "weather_lon": "-0.13", "weather_place": "LONDON",
    "weather_postcode": "", "openweather_key": "", "weather_text_colour": "#ffff00",
    "news_url": "https://feeds.bbci.co.uk/news/rss.xml",
    "football_key": "", "football_on": False,         # on = its button on Home was pressed (2.10.1)
    "countdown_name": "CHRISTMAS", "countdown_date": "2027-12-25",
    # 2.22.0: chosen on each feed's page. A song's artist is a darker shade of the colour of its track.
    "news_text_colour": "#ffffff", "countdown_text_colour": "#ffffff", "spotify_text_colour": "#ffffff", "sonos_text_colour": "#ffffff",
    # the broker Mintyserver sends its readings to
    "mqtt_host": "", "mqtt_port": 1883, "mqtt_user": "", "mqtt_password": "",

    # --- web / system ---
    "admin_user": "admin", "admin_password": DEFAULT_PASSWORD, "hostname": DEFAULT_HOSTNAME,
    "hostname_apply": False,          # True = the system's network name still has to be set to "hostname"
    "timezone": "Europe/London",
    "update_url": "https://mintysoft2026.github.io/turbodmd-colour/latest.json",
    "auto_update": True, "skip_version": "",
    "urgent_done": "",                # the last version installed because it was marked urgent (forced once only)
    "show_ip_on_change": True,
    "schema": SCHEMA,
    "written_by": VERSION,            # the version that last wrote the file (2.6.0)
}


def _half_hour(minutes):
    m = int(round(minutes / 30.0)) * 30 % 1440
    return "%02d:%02d" % (m // 60, m % 60)


def _old_dark_period(d):
    """The time the screen was switched off by the brightness schedule of 2.4.0 and before, as
    (from, to) in half hours, or None if it never was. The longest dark time is the one kept."""
    if not d.get("schedule_on"):
        return None
    runs = []
    if d.get("schedule_mode", "hourly") == "hourly":
        hb = d.get("hourly_brightness")
        if not isinstance(hb, list) or len(hb) != 24:
            return None
        off = [not _num(v) for v in hb]
        if all(off) or not any(off):
            return None
        for h in range(24):
            if off[h] and not off[h - 1]:              # a dark time starts at h
                n = 1
                while off[(h + n) % 24]:
                    n += 1
                runs.append((n * 60, h * 60, (h + n) % 24 * 60))
    else:
        from .brightness import parse_hhmm
        for p in d.get("periods") or []:
            if not isinstance(p, dict) or _num(p.get("pct")) or p.get("days", "every") != "every":
                continue
            a, b = parse_hhmm(p.get("start", "")), parse_hhmm(p.get("end", ""))
            if a >= 0 and b >= 0 and a % 1440 != b % 1440:
                runs.append(((b - a) % 1440, a, b))
    if not runs:
        return None
    _n, a, b = max(runs)
    a, b = _half_hour(a), _half_hour(b)
    return None if a == b else (a, b)


def _num(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


# What 2.10.0 stored for the stock market feed and for choosing teams and competitions (both went in 2.10.1), and
# the splash screen choices of 2.3.0 to 2.22.0 (it always shows now, for three seconds)
GONE = ("feat_stocks", "stocks_indices", "stocks_shares", "football_comps", "football_teams", "football_only", "football_goals",
        "splash_on", "splash_secs")


class Settings:
    """Thread-safe settings store. s["key"] reads, s.update({...}) writes and saves."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.RLock()
        self._file_lock = threading.Lock()     # held while the file is written; never taken while holding _lock for long
        self._asked = self._written = 0        # which save is on the card
        self._data = copy.deepcopy(DEFAULTS)
        self._listeners = []
        self.migrated = []            # plain-word notes on what load() changed, for the event log
        self._frozen = False          # True once older settings were put back for a revert: nothing more is written
        self.load()

    def load(self):
        with self._lock:
            try:
                with open(self.path) as f:
                    stored = json.load(f)
                if isinstance(stored, dict):
                    self._keep_copy(stored)
                    for k, v in stored.items():
                        self._data[k] = v
                    if stored.get("ha_linked") and "spotify_h" not in stored:
                        self._data["spotify_h"] = True          # 2.10.0 had the button without a switch
                    for k in GONE:
                        self._data.pop(k, None)
                    self._migrate(stored)
                    if stored.get("written_by") != VERSION:
                        self._data["written_by"] = VERSION       # so the copy is made once only
                        self.save()
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                # a damaged file: keep it for inspection, start from defaults
                try:
                    os.replace(self.path, self.path + ".damaged")
                except OSError:
                    pass
            self._fix()

    def _keep_copy(self, stored):
        """The first time this version reads settings an older version wrote, the file is
        copied to settings.before-X.Y.Z.json. "Revert" on the hidden /revert page puts it back."""
        from .updates import cmp_version, snapshot_path
        by = stored.get("written_by")
        if by == VERSION or (by and cmp_version(by, VERSION) > 0):
            return                    # our own file, or one a newer version left behind
        snap = snapshot_path(self.path, VERSION)
        try:
            shutil.copy2(self.path, snap)
            os.chmod(snap, 0o600)                 # it holds the same passwords and keys
        except OSError as e:
            self.migrated.append("Could not keep a copy of the earlier settings (%s)" % e)

    def replace_and_freeze(self, data):
        """Write these settings to the file as they are and write nothing after that: the app
        is about to restart into the older version they belong to."""
        with self._file_lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f, indent=1, sort_keys=True)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
            self._frozen = True

    def _migrate(self, stored):
        """Bring a settings file written by an older version up to date. The old file is
        copied aside first, and nothing is written unless something really changed."""
        try:
            old = int(stored.get("schema", 1))
        except (TypeError, ValueError):
            old = 1
        if old >= SCHEMA:
            return
        backup = "%s.before-schema-%d.json" % (self.path[:-5] if self.path.endswith(".json") else self.path, SCHEMA)
        try:
            if not os.path.exists(backup):
                shutil.copy2(self.path, backup)
                os.chmod(backup, 0o600)           # it holds the same passwords and keys
            self.migrated.append("Settings copied to %s before updating them" % os.path.basename(backup))
        except OSError as e:
            self.migrated.append("Could not copy the old settings aside (%s)" % e)
        d = self._data
        if old < 2:
            # 2.0.0: the Colour board gets its own network name, so it can never clash
            # with a TurboDMD (which is turbodmd.local). Only the two old built-in names
            # move; a name you chose yourself is left alone.
            if d.get("hostname") in ("turbodmd", "rpi2dmd", "", None):
                d["hostname"] = DEFAULT_HOSTNAME
                d["hostname_apply"] = True
                self.migrated.append("Network name changed to %s.local" % DEFAULT_HOSTNAME)
        if old < 3:
            # 2.2.0: the Feeds pages. A board that already talks to a broker without the
            # Mintyserver feed is taken to be a Home Assistant board. Timers are gone.
            d["use_ha"] = bool(d.get("feat_mqtt")) and not d.get("feat_feed")
            d["feat_timers"] = False
        if old < 4:
            # 2.3.0: the clock is drawn in the Run 18 style, in the middle of the panel. The date is gone.
            d["clock_style"] = "run18"
            d["clock_align"], d["clock_x"], d["clock_y"] = 4, 1, 1
            d["date_on"] = False
            self.migrated.append("The clock now uses the Run 18 style. You can change it under Settings, Clock setup")
        if old < 5:
            self._to_2_5_0(d)
        if old < 6:
            # 2.6.0: Mintyserver no longer sends Vestaboard messages, so the port 7000 service
            # and its key are gone. Messages on the grid are near white.
            d.pop("api_key", None)
            d["note_text_colour"] = DEFAULTS["note_text_colour"]
            if _num(d.get("hold_min")) < 1:
                d["hold_min"] = 10
        if old < 7:
            # 2.7.0: the Display order. Clock, Animations, then each feed in use, 45 seconds each.
            from . import order
            d["order"] = order.starting(d)
            d["anim_speed_pct"] = 100
            self.migrated.append("The Display order page (on Home) now decides what shows and for how long")
        if old < 8:
            # 2.8.0: What to display is gone, so listing Animations in the Display order is what
            # switches them on. A board that had them switched off keeps them off: the step goes.
            from . import order
            if not d.get("gif_on", True):
                d["order"] = order.clean([st for st in order.clean(d.get("order")) if st[0] != "anim"])
            d.pop("spotify_art", None)             # the album picture always shows
        if old < 9:
            # 2.9.0: the clock has no off switch. The Display order alone says whether it shows.
            d.pop("clock_on", None)
        if old < 10:
            self._to_2_10_0(d, stored)
        if old < 11:
            # 2.17.0: no switch for all the built-in feeds together. A board that had it OFF showed none of
            # them, so each of them is OFF now.
            if not d.pop("builtin_on", True):
                for k in ("feat_weather", "feat_news", "feat_football", "feat_countdown", "football_on"):
                    d[k] = False
        d["schema"] = SCHEMA
        self.save()

    def _to_2_10_0(self, d, stored):
        """2.10.0: no UK trains, one fixed set of feed colours, and Home Assistant read directly (it has to be linked again)."""
        for k in [k for k in d if k.startswith("trains_") or k in ("feat_trains", "info_colours")]:
            del d[k]
        d.pop("football_team", None)
        if d.get("mqtt_host") == "homeassistant.local" and not d.get("feat_feed"):
            d["mqtt_host"] = ""                           # the old starting value, never filled in
        d["feat_mqtt"] = bool(d.get("feat_feed") and d.get("mqtt_host"))
        if d.get("use_ha"):
            self.migrated.append("Home Assistant feeds are set up in a new way: open Feeds, Home Assistant feeds")

    def _to_2_5_0(self, d):
        """2.5.0: one brightness and a dark period instead of the schedule, and the Clock page."""
        from . import clockfonts
        dark = _old_dark_period(d)
        d["brightness"] = 80
        d["dark_on"] = dark is not None
        if dark:
            d["dark_from"], d["dark_to"] = dark
        d["schedule_on"] = False
        d["night_theme_on"] = False            # the Colours panel is gone, so nothing could switch it off again
        d["clock_format"] = "%H:%M" if any(c in str(d.get("clock_format", "")) for c in ("%H", "%k", "%R", "%T")) else "%l:%M %p"
        d["clock_colour"], d["clock_fill"], d["clock_background"] = "red", "colour", "None"
        d["clock_secs"] = 30
        d["clock_align"], d["clock_x"], d["clock_y"] = 4, 1, 1
        if not clockfonts.is_style(d.get("clock_style")):
            d["clock_style"] = "own"
            d["clock_size"] = clockfonts.nearest_size(d.get("clock_font", ""), d.get("clock_size", 16))
        if d.get("feat_feed") or d.get("use_ha"):
            d["feed_learn_until"] = -1         # readings already on stay on
        self.migrated.append("Brightness is now 80%%%s. The clock is red: change it under Settings, Clock setup" % (
            ", with the screen off from %s to %s" % dark if dark else ""))

    def _fix(self):
        d = self._data
        for k in ("feed_items_seen", "feed_items_off", "feed_groups_off", "ha_on", "ha_removed", "ha_groups_removed"):
            if not isinstance(d.get(k), list):
                d[k] = []
        if not isinstance(d.get("ha_names"), dict):
            d["ha_names"] = {}
        hb = d.get("hourly_brightness")
        if not isinstance(hb, list) or len(hb) != 24:
            d["hourly_brightness"] = [d.get("brightness", 30)] * 24
        if not isinstance(d.get("periods"), list):
            d["periods"] = []
        d["periods"] = d["periods"][:6]
        from . import order
        d["order"] = order.clean(d.get("order"))
        if not isinstance(d.get("gif_categories"), list):
            d["gif_categories"] = []
        if not isinstance(d.get("gif_off"), list):
            d["gif_off"] = []
        if not isinstance(d.get("clock_size"), (int, float)) or isinstance(d.get("clock_size"), bool):
            d["clock_size"] = 16               # 2.2.0 could store a word here; it is the main clock's height
        if d.get("corner_clock_size") not in ("regular", "large", "adaptive"):
            d["corner_clock_size"] = "regular"
        # 2.22.0: a colour too dark to see on the panel is made just light enough, also one saved by an earlier version
        from . import gfx
        for k in TEXT_COLOUR_KEYS:
            d[k] = gfx.rgb_hex(gfx.visible(gfx.hex_rgb(d.get(k), gfx.hex_rgb(DEFAULTS[k]))))
        for k in ("clock_colour", "msg_colour"):
            d[k] = gfx.visible_hex(d.get(k))
        d["date_on"] = False                   # the date screen was removed in 2.3.0
        if not isinstance(d.get("themes"), dict):
            d["themes"] = {}
        if d.get("update_url") == "https://mintysoft2026.github.io/rpi2dmd-plus/latest.json":
            d["update_url"] = DEFAULTS["update_url"]          # the project was renamed TurboDMD Colour

    def save(self):
        """Returns once the settings are safely on the card. The display reads settings for every
        picture, so they stay readable while the card, which can be slow, is being written."""
        with self._lock:
            text = json.dumps(self._data, indent=1, sort_keys=True)
            self._asked += 1
            mine = self._asked
        with self._file_lock:
            if self._frozen or self._written > mine:      # a later save, which holds this one too, is already there
                return
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            self._written = mine
            try:
                os.chmod(self.path, 0o600)    # holds passwords and keys
            except OSError:
                pass

    def __getitem__(self, k):
        with self._lock:
            v = self._data.get(k, DEFAULTS.get(k))
            return copy.deepcopy(v) if isinstance(v, (list, dict)) else v

    def get(self, k, default=None):
        with self._lock:
            return self._data.get(k, default)

    def update(self, changes, save=True):
        with self._lock:
            changed = {k: v for k, v in changes.items() if self._data.get(k) != v}
            self._data.update(changes)
            self._fix()
        if save:
            self.save()
        if changed:
            for fn in list(self._listeners):
                try:
                    fn(changed)
                except Exception:   # a listener must never break saving
                    pass
        return changed

    def on_change(self, fn):
        self._listeners.append(fn)

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self._data)

    def public(self):
        """Settings with every password and key replaced by set / not set."""
        d = self.snapshot()
        for k in SECRET_KEYS:
            d[k] = "(set)" if d.get(k) else "(not set)"
        return d
