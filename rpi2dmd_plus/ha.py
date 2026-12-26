"""Home Assistant feeds (2.10.0): the board reads the owner's Home Assistant over the home network.

The owner gives two things: the address and a long-lived access token. The board only reads
(GET /api/, /api/states and /api/states/<entity>), so the token's user needs no administrator
rights. Every reading starts switched off. The list is read when its pages are opened and once
an hour; the readings that are switched on, every half minute."""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from . import VERSION
from .feed import clean_text, of_spotify

DEFAULT_URL = "http://homeassistant.local:8123"
VALUES_S, LIST_S, LIST_GAP_S, MUSIC_S = 30, 3600, 15, 10
STALE_S = 300
MAX_BYTES = 12 * 1024 * 1024
MAX_LISTED = 1500
ENTITY = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")

# (group, its name on the page), in the order the groups are listed
KINDS = [("temperature", "Temperatures"), ("energy", "Energy"), ("battery", "Batteries"), ("weather", "Weather"),
         ("heating", "Heating"), ("doors", "Doors"), ("motion", "Motion"), ("humidity", "Humidity"), ("air", "Air quality"),
         ("people", "People"), ("music", "Music"), ("switches", "Lights and switches"), ("other", "Other")]
KIND_NAMES = dict(KINDS)
KIND_ORDER = {k: i for i, (k, _n) in enumerate(KINDS)}
_BY_CLASS = {
    "temperature": "temperature", "humidity": "humidity", "moisture": "humidity", "battery": "battery",
    "power": "energy", "energy": "energy", "energy_storage": "energy", "current": "energy", "voltage": "energy",
    "apparent_power": "energy", "gas": "energy", "water": "energy", "monetary": "energy",
    "door": "doors", "window": "doors", "garage_door": "doors", "garage": "doors", "opening": "doors", "lock": "doors",
    "motion": "motion", "occupancy": "motion", "presence": "motion",
    "aqi": "air", "carbon_dioxide": "air", "carbon_monoxide": "air", "pm25": "air", "pm10": "air", "pm1": "air",
    "volatile_organic_compounds": "air", "smoke": "air",
    "atmospheric_pressure": "weather", "precipitation": "weather", "precipitation_intensity": "weather", "wind_speed": "weather",
}
_BY_DOMAIN = {"sensor": "other", "binary_sensor": "other", "weather": "weather", "climate": "heating", "water_heater": "heating",
              "lock": "doors", "cover": "doors", "person": "people", "device_tracker": "people", "media_player": "music",
              "switch": "switches", "light": "switches", "fan": "switches", "counter": "other", "input_number": "other",
              "input_boolean": "switches", "input_select": "other", "input_text": "other"}
_OPEN = {"door", "window", "garage_door", "garage", "opening"}


def clean_url(v):
    """The address as typed, made whole: "homeassistant.local" -> "http://homeassistant.local:8123"."""
    v = str(v or "").strip().rstrip("/")
    if not v or any(ch.isspace() for ch in v):
        return ""
    if "://" not in v:
        v = "http://" + v
    try:
        p = urllib.parse.urlsplit(v)
        if p.scheme not in ("http", "https") or not p.hostname or p.username:
            return ""
        host = "[%s]" % p.hostname if ":" in p.hostname else p.hostname
        port = p.port or (8123 if p.scheme == "http" else None)
    except ValueError:
        return ""
    return "%s://%s%s" % (p.scheme, host, ":%d" % port if port else "")


def kind_of(entity, attrs):
    """The group an entity belongs to, or None if the panel can't show it."""
    domain = entity.split(".", 1)[0]
    if domain not in _BY_DOMAIN:
        return None
    if domain in ("sensor", "binary_sensor"):
        return _BY_CLASS.get(attrs.get("device_class"), "other")
    return _BY_DOMAIN[domain]


def reading(entity, state, attrs):
    """(text, value, unit, level) as the panel shows it."""
    st, unit = str(state), str(attrs.get("unit_of_measurement") or "")
    if st in ("unavailable", "unknown", "None", ""):
        return "--", None, unit[:8], ""
    domain, cls = entity.split(".", 1)[0], attrs.get("device_class")
    if domain == "binary_sensor":
        words = ("OPEN", "CLOSED") if cls in _OPEN else ("UNLOCKED", "LOCKED") if cls == "lock" else ("YES", "NO")
        return words[0 if st == "on" else 1], 1 if st == "on" else 0, "", ""
    if domain == "climate" and attrs.get("current_temperature") is not None:
        st, unit = str(attrs["current_temperature"]), "C"
    if domain == "weather" and attrs.get("temperature") is not None:
        st, unit = str(attrs["temperature"]), str(attrs.get("temperature_unit") or "C")
    try:
        v = float(st)
        if v != v or abs(v) == float("inf"):
            raise ValueError
    except ValueError:
        if re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d", st):
            try:
                st = datetime.fromisoformat(st.replace("Z", "+00:00")).astimezone().strftime("%d %b %H:%M")
            except ValueError:
                pass
        return clean_text(st.replace("_", " "), 15) or "--", None, "", ""
    num = "%d" % round(v) if abs(v) >= 100 or v == int(v) else ("%.2f" % v if abs(v) < 1 else "%.1f" % v)
    short = clean_text(unit.replace("\u00b0", "").replace("\u00b3", "3").replace("\u00b2", "2").replace("\u00b5", "U"), 6)
    text = num + ("" if not short else short if short in ("%", "C", "F") else " " + short)
    level = ""
    if cls == "battery" and unit == "%":
        level = "alert" if v <= 15 else "warn" if v <= 30 else "ok"
    return text[:15], v, unit[:8], level


class Problem(Exception):
    """Something the owner can act on, in plain words."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):          # the token must never follow a redirect to another address
        return None


class HomeAssistant:
    def __init__(self, app):
        self.app = app
        self.error = ""
        self.connected = False
        self.listed_at = 0
        self.music = None                         # {"entity", "state", "attrs", "at"}: the Spotify player, if there is one
        self._music_id = ""
        self._values_at = self._music_at = 0
        self._want_list = False
        self._kick = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._open = urllib.request.build_opener(_NoRedirect()).open

    # ---------------- asking ----------------
    def get(self, path, url=None, token=None):
        s = self.app.settings
        url, token = url or s["ha_url"], token or s["ha_token"]
        req = urllib.request.Request(url + path, headers={"Authorization": "Bearer " + token, "User-Agent": "TurboDMD-Colour/" + VERSION})
        try:
            with self._open(req, timeout=12) as r:
                data = r.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise Problem("Home Assistant refused the access token")
            if e.code == 404 and path.startswith("/api/states/"):
                return None                       # the entity is gone
            raise Problem("That address answered, but not as Home Assistant (error %d)" % e.code)
        except Exception as e:
            why = str(getattr(e, "reason", e))
            if "CERTIFICATE" in why.upper():
                raise Problem("Home Assistant's security certificate is not trusted: use its http address")
            raise Problem("Can't reach Home Assistant at that address")
        if len(data) > MAX_BYTES:
            raise Problem("Home Assistant's list is too long for the board")
        try:
            return json.loads(data)
        except ValueError:
            raise Problem("That address answered, but not as Home Assistant")

    def link(self, url, token):
        """Try an address and a token. Returns "" when they work (and stores them), or what is wrong."""
        url, token = clean_url(url), "".join(str(token or "").split())
        if not url:
            return "Type the address of Home Assistant, such as " + DEFAULT_URL
        if not token:
            return "Paste an access token"
        if not token.isascii():
            return "Home Assistant refused the access token"
        try:
            d = self.get("/api/", url, token)
            if not isinstance(d, dict) or "message" not in d:
                raise Problem("That address answered, but not as Home Assistant")
        except Problem as e:
            return str(e)
        self.app.settings.update({"ha_url": url, "ha_token": token, "ha_linked": True})
        self.app.log.add("Home Assistant: linked to " + url)
        self.app.feed.clear("h")
        self.music, self._music_id = None, ""
        try:
            self.read_list()
        except Problem as e:
            self.error = str(e)
        return ""

    def on(self):
        s = self.app.settings
        return bool(s["use_ha"] and s["ha_linked"] and s["ha_url"] and s["ha_token"])

    def status(self):
        s = self.app.settings
        if not s["use_ha"]:
            return "off"
        if not s["ha_linked"]:
            return "on, not linked yet"
        if self.connected:
            return "linked to " + s["ha_url"]
        return "linked, not connected" + (" (%s)" % self.error if self.error else "")

    # ---------------- turning states into readings ----------------
    def piece(self, d):
        """A reading from one Home Assistant state, or None if it is not one the panel can show."""
        entity = d.get("entity_id") if isinstance(d, dict) else None
        attrs = d.get("attributes") if isinstance(d, dict) else None
        if not isinstance(entity, str) or not ENTITY.match(entity) or not isinstance(attrs, dict):
            return None
        kind = kind_of(entity, attrs)
        if kind is None:
            return None
        text, value, unit, level = reading(entity, d.get("state"), attrs)
        full = " ".join(str(attrs.get("friendly_name") or entity.split(".", 1)[1].replace("_", " ")).split())[:60]
        label = clean_text(self.app.settings["ha_names"].get(entity) or full, 15) or "READING"
        return {"id": entity, "key": "h:" + entity, "src": "h", "group": "h:" + kind, "gname": KIND_NAMES[kind], "full": full,
                "label": label, "short": label[:4], "text": text, "value": value, "unit": unit, "level": level,
                "order": KIND_ORDER[kind], "min": None, "max": None, "ts": time.time(), "stale_after_s": STALE_S}

    def read_list(self):
        """Every reading Home Assistant has, in groups."""
        d = self.get("/api/states")
        if not isinstance(d, list):
            raise Problem("That address answered, but not as Home Assistant")
        pcs = [p for p in map(self.piece, d) if p and not of_spotify(p)]
        s = self.app.settings
        gone_g, gone_i, on = set(s["ha_groups_removed"]), set(s["ha_removed"]), set(s["ha_on"])
        pcs = [p for p in pcs if p["group"][2:] not in gone_g and p["id"] not in gone_i]
        pcs.sort(key=lambda p: (p["key"] not in on, p["order"], p["full"].lower()))        # the chosen ones always make the list
        self.app.feed.replace("h", pcs[:MAX_LISTED])
        players = sorted(e["entity_id"] for e in d if isinstance(e, dict) and str(e.get("entity_id", "")).startswith("media_player.")
                         and "spotify" in e["entity_id"])
        self._music_id = players[0] if players and ENTITY.match(players[0]) else ""
        if not self._music_id:
            self.music = None
        self.listed_at, self._want_list = time.time(), False
        self._ok()

    def read_values(self):
        for p in [p for p in self.app.feed.list() if p["src"] == "h" and self.app.feed.is_on(p)]:
            d = self.get("/api/states/" + p["id"])
            new = self.piece(d) if d else None
            if new:
                self.app.feed.put(new)
        self._ok()

    def has_spotify(self):
        return self.on() and bool(self._music_id)

    def read_music(self):
        d = self.get("/api/states/" + self._music_id)
        self.music = {"state": d.get("state"), "attrs": d.get("attributes") or {}, "at": time.time()} if isinstance(d, dict) else None

    def spotify(self):
        """The five "what's playing" pieces (see playing.py) from the Spotify player, or None."""
        m = self.music
        if not self.on() or not m:
            return None
        a, now_ts = m["attrs"], m["at"]
        going = m["state"] in ("playing", "paused")

        def pc(name, text, value=None, **kw):
            d = {"id": "spotify." + name, "key": "h:spotify." + name, "src": "h", "text": text or "--", "value": value,
                 "min": None, "max": None, "ts": now_ts, "stale_after_s": 120}
            d.update(kw)
            return d
        num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None
        length, pos, at = num(a.get("media_duration")), num(a.get("media_position")), now_ts
        try:
            at = datetime.fromisoformat(str(a.get("media_position_updated_at")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
        art = str(a.get("entity_picture") or "")
        if art.startswith("/"):
            art = self.app.settings["ha_url"] + art
        return {"track": pc("track", clean_text(a.get("media_title"), 60) if going else ""),
                "artist": pc("artist", clean_text(a.get("media_artist"), 60) if going else ""),
                "playing": pc("playing", {"playing": "PLAYING", "paused": "PAUSED"}.get(m["state"], "STOPPED"), 1 if m["state"] == "playing" else 0),
                "progress": pc("progress", "", pos if going and length else None, min=0, max=length, ts=at),
                "art": pc("art", art if going else "")}

    # ---------------- the background job ----------------
    def _ok(self):
        if not self.connected:
            self.app.log.add("Home Assistant: connected")
        self.connected, self.error = True, ""
        self._values_at = time.time()

    def refresh_list(self, now=False):
        """A list page was opened: read the list again, unless that was only just done."""
        if self.on() and (now or time.time() - self.listed_at > LIST_GAP_S):
            self._want_list = True
            self._kick.set()

    def service(self, now=None):
        now = time.time() if now is None else now
        if not self.on():
            if self.connected or self.app.feed.count("h"):
                self.connected, self.music = False, None
                self.app.feed.clear("h")
                self.listed_at = 0
            return
        try:
            if self._want_list or now - self.listed_at >= LIST_S:
                self.read_list()
            elif now - self._values_at >= VALUES_S:
                self.read_values()
            if not self.app.settings["spotify_h"]:
                self.music, self._music_at = None, 0
            elif self._music_id and now - self._music_at >= MUSIC_S:
                self._music_at = now
                self.read_music()
        except Problem as e:
            self._want_list = False
            if self.connected or self.error != str(e):
                self.app.log.add("Home Assistant: %s" % e)
            self.connected, self.error = False, str(e)
            self._values_at = now
            if not self.app.feed.count("h"):
                self.listed_at = now - LIST_S + 60          # no list yet: try again in a minute

    def start(self):
        threading.Thread(target=self._run, name="homeassistant", daemon=True).start()

    def _run(self):
        while not self._stop.is_set():
            try:
                if self._lock.acquire(blocking=False):
                    try:
                        self.service()
                    finally:
                        self._lock.release()
            except Exception as e:
                self.app.log.add("Home Assistant: %s" % type(e).__name__)
                self._stop.wait(30)
            self._kick.wait(5)
            self._kick.clear()
