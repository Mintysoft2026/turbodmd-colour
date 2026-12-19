"""Settings: one JSON file kept outside the version folders, so updates never touch it.

Secrets (passwords, API keys) live in the same file but are never shown back in
web pages, reports or logs: see SECRET_KEYS and public().
"""
import copy
import json
import os
import shutil
import threading

from . import DEFAULT_HOSTNAME, DEFAULT_PASSWORD

# The layout number of the settings file. It goes up whenever a new version changes what a
# saved setting means. Before the first change the old file is copied to
# settings.before-schema-N.json (N = the new number) so it can be put back by hand.
SCHEMA = 4

SECRET_KEYS = {
    "admin_password", "api_key", "openweather_key", "football_key", "trains_key",
    "mqtt_password",
}

DEFAULTS = {
    # --- panel (rpi-rgb-led-matrix options, same names as the old RPI2DMD) ---
    "panel_cols": 64, "panel_rows": 32, "panel_chain": 2, "panel_parallel": 1,
    "gpio_slowdown": 2, "rgb_order": "RGB", "pwm_bits": 11, "pwm_lsb_ns": 130,
    "multiplexing": 0, "row_addr_type": 0, "hardware_mapping": "regular",
    "panel_type": "", "pixel_mapper": "", "scan_mode": 0, "limit_refresh_hz": 0,
    "disable_hw_pulsing": False, "inverse_colors": False, "led_extra_options": "",
    "fps": 30,

    # --- brightness ---
    "brightness": 30,                 # % used when no schedule applies
    "schedule_on": True,
    "schedule_mode": "hourly",        # "hourly" (old RPI2DMD grid) or "periods" (Runboard)
    "hourly_brightness": [30] * 24,   # one value per hour, 0 = panel off
    "periods": [],                    # [{"start":"22:00","end":"07:00","pct":0,"days":"every"}] up to 6
    "wake_pct": 40, "wake_secs": 60,

    # --- what plays when nothing else is showing (old RPI2DMD loop) ---
    "gif_on": True, "clock_on": True, "date_on": False, "weather_screen_on": False,
    "gif_categories": [],             # old rule (1.0): empty = every folder; replaced by gif_off
    "gif_off": [],                    # GIF folders turned off on the Files page
    "anim_every_min": 0,              # 0 = a GIF between every clock (old RPI2DMD); N = one every N minutes
    "anim_speed_pct": 100,
    "transition": "cut",              # cut, wipe-left, wipe-right, slide-left, slide-up, fade, dissolve, random

    # --- clock ---
    "clock_secs": 7.0, "clock_format": "%l:%M %p", "clock_align": 4, "clock_x": 1, "clock_y": 1,
    "clock_font": "builtin:PressStart2P-Regular.ttf", "clock_size": 16, "clock_smooth": False,
    "clock_style": "run18",            # run18, run15, bold18, bold15 (ready-drawn digits) or "own" (the font below)
    "clock_fill": "pattern",           # solid, gradient, pattern, rainbow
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
    "info_colours": "follow",         # follow (the clock colour), mixed, red
    "theme": "",                      # name of a saved theme ("" = none)
    "themes": {},
    "night_theme_on": False, "night_theme": "", "night_from": "22:00", "night_to": "07:00",
    "colour_up": "#00ff40", "colour_other": "#ff0000",

    # --- Vestaboard Note emulation (port 7000) ---
    "api_key": "", "hold_min": 10, "flip_effect": True, "flap_ms": 96, "flip_steps": 0,
    "tile_grey": 22, "hinge": False, "note_text_colour": "#fff0c8",

    # --- features (each also a Home Assistant switch) ---
    "feat_weather": False, "feat_news": False, "feat_football": False, "feat_trains": False,
    "feat_countdown": False, "feat_scoreboard": False, "feat_timers": False, "feat_mqtt": False,
    "feat_feed": False,               # data feed pieces over MQTT (shared-contract.md section 3)
    "feed_prefix": "mintyserver/feed/turbodmd_colour",
    "always_clock": True,             # a small red clock at the top right while feeds and animations show
    "corner_clock_size": "regular",   # the small clock: regular (3 x 5 digits) or large (5 x 7)
    "use_ha": False,                  # "Do you want to use your TurboDMD Colour with Home Assistant?"
    "feed_groups_off": [],            # readings switched off on the Feeds pages: "m:lexus" (m Mintyserver, h Home Assistant)
    "feed_items_off": [],             # and single readings: "m:lexus.odometer"
    # --- messages from the web page (2.3.0): the choices last used, and the splash screen ---
    "msg_font": "arcade", "msg_size": "medium", "msg_colour": "white",
    "msg_hold_n": 30, "msg_hold_unit": "minutes",      # minutes, hours or forever
    "splash_on": True, "splash_secs": 3,
    "guest_scoreboard": False,
    "info_every_min": 2, "info_secs": 10,
    # feed settings
    "weather_lat": "51.51", "weather_lon": "-0.13", "weather_place": "LONDON",
    "weather_postcode": "", "openweather_key": "", "weather_text_colour": "#ffff00",
    "news_url": "https://feeds.bbci.co.uk/news/rss.xml",
    "football_key": "", "football_team": "57",
    "trains_key": "", "trains_from": "", "trains_to": "", "trains_rows": 3,
    "trains_base": "https://api1.raildata.org.uk/1010-live-departure-board-dep1_2/LDBWS/api/20220120",
    "countdown_name": "CHRISTMAS", "countdown_date": "2026-12-25",
    # Home Assistant
    "mqtt_host": "homeassistant.local", "mqtt_port": 1883, "mqtt_user": "", "mqtt_password": "",

    # --- web / system ---
    "admin_user": "admin", "admin_password": DEFAULT_PASSWORD, "hostname": DEFAULT_HOSTNAME,
    "hostname_apply": False,          # True = the system's network name still has to be set to "hostname"
    "timezone": "Europe/London",
    "update_url": "https://mintysoft2026.github.io/turbodmd-colour/latest.json",
    "auto_update": True, "skip_version": "",
    "show_ip_on_change": True,
    "schema": SCHEMA,
}


class Settings:
    """Thread-safe settings store. s["key"] reads, s.update({...}) writes and saves."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.RLock()
        self._data = copy.deepcopy(DEFAULTS)
        self._listeners = []
        self.migrated = []            # plain-word notes on what load() changed, for the event log
        self.load()

    def load(self):
        with self._lock:
            try:
                with open(self.path) as f:
                    stored = json.load(f)
                if isinstance(stored, dict):
                    for k, v in stored.items():
                        self._data[k] = v
                    self._migrate(stored)
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                # a damaged file: keep it for inspection, start from defaults
                try:
                    os.replace(self.path, self.path + ".damaged")
                except OSError:
                    pass
            self._fix()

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
            self.migrated.append("The clock now uses the Run 18 style. You can change it on the Display page")
        d["schema"] = SCHEMA
        self.save()

    def _fix(self):
        d = self._data
        hb = d.get("hourly_brightness")
        if not isinstance(hb, list) or len(hb) != 24:
            d["hourly_brightness"] = [d.get("brightness", 30)] * 24
        if not isinstance(d.get("periods"), list):
            d["periods"] = []
        d["periods"] = d["periods"][:6]
        if not isinstance(d.get("gif_categories"), list):
            d["gif_categories"] = []
        if not isinstance(d.get("gif_off"), list):
            d["gif_off"] = []
        if not isinstance(d.get("clock_size"), (int, float)) or isinstance(d.get("clock_size"), bool):
            d["clock_size"] = 16               # 2.2.0 could store a word here; it is the main clock's height
        if d.get("corner_clock_size") not in ("regular", "large"):
            d["corner_clock_size"] = "regular"
        d["date_on"] = False                   # the date screen was removed in 2.3.0
        if not isinstance(d.get("themes"), dict):
            d["themes"] = {}
        if d.get("update_url") == "https://mintysoft2026.github.io/rpi2dmd-plus/latest.json":
            d["update_url"] = DEFAULTS["update_url"]          # the project was renamed TurboDMD Colour

    def save(self):
        with self._lock:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self._data, f, indent=1, sort_keys=True)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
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
