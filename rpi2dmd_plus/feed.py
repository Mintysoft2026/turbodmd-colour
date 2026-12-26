"""The data feed: ready-made pieces from Mintyserver over MQTT (Home Assistant's come from ha.py),
shown with the other feeds. Follows shared-contract.md v0.3, section 3.

  Topic    <feed prefix>/<item id>      retained, one piece per message, at most 300 bytes
  Piece    {"id":"lexus.battery","label":"LEXUS BATTERY","short":"LEX","text":"67%","value":67,
            "unit":"%","level":"ok","order":10,"min":0,"max":100,"ts":1797540000,"stale_after_s":28800}
  Remove   an empty retained message on the piece's topic
  Status   mintyserver/status = online | offline (ignored until something is published there)

The board only listens. It never asks anything for a reading and never causes one to be taken,
and it has no stale limit of its own: a piece is stale when its reading is older than the
piece's own stale_after_s, or while Mintyserver says it is offline.
"""
import json
import threading
import time

from . import note, system

MAX_PIECES = 60                   # readings listed from one source
MAX_SHOWN = 24                    # readings that can be switched on at once, both sources together
MAX_BYTES = 300
MAX_KNOWN = 400                   # readings remembered as met, and as switched off
LEARN_S = 600                     # an upgraded board learns the readings it already shows for this long
STATUS_TOPIC = "mintyserver/status"
DEFAULT_PREFIX = "mintyserver/feed/turbodmd_colour"
LEVELS = ("ok", "warn", "alert")
_ALLOWED = set(note.CHAR_CODE) | {" "}


def clean_prefix(p):
    """The feed prefix as typed, made safe to subscribe to ("" = not usable)."""
    p = str(p or "").strip().strip("/")
    if not p or any(ch in p for ch in "+#") or any(ch.isspace() for ch in p):
        return ""
    return p[:120]


def clean_text(v, limit):
    """Capitals and Vestaboard characters only; anything else is shown as a blank."""
    if v is None:
        return ""
    s = "".join(ch if ch in _ALLOWED else " " for ch in str(v).upper())
    return s.strip()[:limit].rstrip()


def _number(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v if v == v and abs(v) != float("inf") else None


def group_of(item):
    """lexus.battery -> lexus: readings are switched on and off together by the first part of their id."""
    return item.split(".", 1)[0].lower()


def group_name(group):
    return group.replace("_", " ").replace("-", " ").strip().title() or "Other"


class Feed:
    def __init__(self, app):
        self.app = app
        self.pieces = {}              # item id -> piece
        self.server = None            # None (never said), "online" or "offline"
        self.ignored = 0
        self._lock = threading.Lock()
        self._warned = set()
        self._learn_end = None        # time.monotonic() at which an upgraded board stops learning

    # ---------------- messages from the broker ----------------
    def message(self, topic, payload, prefix):
        """One MQTT message. Returns True if it belonged to the feed."""
        if topic == STATUS_TOPIC:
            v = bytes(payload).decode("utf-8", "replace").strip().lower()
            self.server = v if v in ("online", "offline") else None
            self.app.changed()
            return True
        if not prefix or not topic.startswith(prefix + "/"):
            return False
        item = topic[len(prefix) + 1:]
        if not item or "/" in item or any(ch.isspace() for ch in item):
            return True
        self.update(item, bytes(payload))
        return True

    def update(self, item, payload, src="m"):
        """A reading from Mintyserver ("m"). 60 can be listed; 24 can be switched on."""
        key = src + ":" + item
        if not payload.strip():
            with self._lock:
                gone = self.pieces.pop(key, None)
            if gone:
                self.app.changed()
            return
        p = self.parse(item, payload)
        if p is None:
            self.ignored += 1
            return
        p["src"], p["key"], p["group"] = src, key, src + ":" + group_of(item)
        park = False
        with self._lock:
            new = key not in self.pieces
            if new and sum(1 for q in self.pieces.values() if q["src"] == src) >= MAX_PIECES:
                self._warn("full" + src, "Data feed: more than %d pieces, the extra ones are ignored" % MAX_PIECES)
                self.ignored += 1
                return
            if new and self.is_on(p) and sum(1 for q in self.pieces.values() if self.is_on(q)) >= MAX_SHOWN:
                park = True                    # no square left
            self.pieces[key] = p
        if new:
            self._meet(key, park)
        self.app.changed()

    def put(self, piece):
        """A new value for a reading Home Assistant has already listed."""
        with self._lock:
            if piece["key"] in self.pieces:
                self.pieces[piece["key"]] = piece

    def replace(self, src, pieces):
        """The whole list of one source."""
        with self._lock:
            self.pieces = {k: p for k, p in self.pieces.items() if p["src"] != src}
            self.pieces.update((p["key"], p) for p in pieces)
        self.app.changed()

    def forget(self, src, test):
        """Take readings off the list (the bin on the Home Assistant pages)."""
        with self._lock:
            self.pieces = {k: p for k, p in self.pieces.items() if p["src"] != src or not test(p)}

    def _meet(self, key, park=False):
        """A reading the board has not met before arrives switched off (2.5.0), so the 24 squares
        only ever fill with readings the owner picked. One it has met keeps the state it was left in.
        A board upgraded from an older version first learns the readings it is already showing:
        for ten minutes from the first one, they are met without being switched off."""
        s = self.app.settings
        seen = list(s["feed_items_seen"])
        if key in seen:
            return
        ch = {"feed_items_seen": (seen + [key])[-MAX_KNOWN:]}
        learning = False
        if s["feed_learn_until"] == -1:
            now = time.monotonic()
            if self._learn_end is None:
                self._learn_end = now + LEARN_S
            learning = now < self._learn_end
            if not learning:
                ch["feed_learn_until"] = 0
        if not learning or park:
            off = list(s["feed_items_off"])
            if key not in off:
                ch["feed_items_off"] = (off + [key])[-MAX_KNOWN:]
        s.update(ch)

    def parse(self, item, payload):
        if len(payload) > MAX_BYTES:
            self._warn("big:" + item, "Data feed: piece %s ignored, it is bigger than %d bytes" % (item[:40], MAX_BYTES))
            return None
        try:
            d = json.loads(payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            d = None
        if not isinstance(d, dict):
            self._warn("bad:" + item, "Data feed: piece %s ignored, it is not a JSON object" % item[:40])
            return None
        # shared-contract.md v0.9: the track and the artist may be 60 characters, and the album
        # picture's piece carries a web address, kept exactly as sent
        if item == "spotify.art":
            text = str(d.get("text") or "").strip()[:120]
            text = text if text.startswith("https://") and not any(ch.isspace() for ch in text) else "--"
        else:
            text = clean_text(d.get("text"), 60 if item in ("spotify.track", "spotify.artist") else 15) or "--"
        label = clean_text(d.get("label"), 15)
        short = clean_text(d.get("short"), 4)
        level = d.get("level") if d.get("level") in LEVELS else ""
        order = _number(d.get("order"))
        ts, after = _number(d.get("ts")), _number(d.get("stale_after_s"))
        return {"id": item, "label": label or short or clean_text(item, 15), "short": short or label[:4],
                "text": text, "value": _number(d.get("value")), "unit": str(d.get("unit") or "")[:8],
                "level": level, "order": int(order) if order is not None else 1000000,
                "min": _number(d.get("min")), "max": _number(d.get("max")),
                "ts": ts, "stale_after_s": after if after and after > 0 else None}

    def _warn(self, key, text):
        if key not in self._warned and len(self._warned) < 100:
            self._warned.add(key)
            self.app.log.add(text)

    def clear(self, src=None):
        with self._lock:
            had = bool(self.pieces)
            self.pieces = {} if src is None else {k: p for k, p in self.pieces.items() if p["src"] != src}
            if src in (None, "m"):
                self.server = None
        if had:
            self.app.changed()

    # ---------------- what to show ----------------
    def list(self):
        """Pieces lowest order first (ties by id)."""
        with self._lock:
            return sorted(self.pieces.values(), key=lambda p: (p["src"] == "h", p["order"], p.get("full", "").lower(), p["id"]))

    def count(self, src=None):
        with self._lock:
            return sum(1 for p in self.pieces.values() if src is None or p["src"] == src)

    def source_on(self, src):
        s = self.app.settings
        return bool(s["feat_feed"]) if src == "m" else bool(s["use_ha"] and s["ha_linked"])

    def picked(self, piece):
        """The reading's own switch. Mintyserver's are on unless switched off, Home Assistant's off unless switched on."""
        s = self.app.settings
        return piece["key"][2:] in s["ha_on"] if piece["src"] == "h" else piece["key"] not in s["feed_items_off"]

    def is_on(self, piece):
        """Switched on by the owner: its source, its group and the reading itself."""
        s = self.app.settings
        return (self.source_on(piece["src"]) and piece["group"] not in s["feed_groups_off"]
                and self.picked(piece))

    def shown(self):
        """The readings the panel shows: only the ones switched on, lowest order first, 24 at most."""
        return [p for p in [p for p in self.list() if self.is_on(p)][:MAX_SHOWN] if self.worth_showing(p)]

    def worth_showing(self, piece):
        """Spotify's readings show only while music is playing: paused or stopped they say nothing.
        The album picture's is a web address, so never."""
        if piece["src"] == "h":
            return not (piece["id"].startswith("media_player.") and "spotify" in piece["id"]) or piece["text"].upper() == "PLAYING"
        if not piece["id"].startswith("spotify."):
            return True
        on = self.pieces.get("m:spotify.playing")
        if piece["id"] == "spotify.art":
            return False
        if on is None:                               # that one was not ticked in Mintyserver: go by this one
            return piece["text"] != "--" and not self.stale(piece)
        return on["value"] == 1 and not self.stale(on)

    def on_of(self, src):
        """(readings switched on, readings listed) for one source: the "3 of 12 on" of the Feeds tab."""
        pcs = [p for p in self.list() if p["src"] == src]
        return sum(1 for p in pcs if self.is_on(p)), len(pcs)

    def chosen(self):
        """How many of the 24 squares are filled."""
        return min(MAX_SHOWN, sum(1 for p in self.list() if self.is_on(p)))

    def room_for(self, kind, key):
        """True if switching this group ("g") or reading ("i") on still fits in the 24 squares."""
        if kind == "g":
            add = sum(1 for p in self.list() if p["group"] == key and self.source_on(p["src"]) and self.picked(p))
        else:
            add = sum(1 for p in self.list() if p["key"] == key and self.source_on(p["src"]) and not self.is_on(p))
        return sum(1 for p in self.list() if self.is_on(p)) + add <= MAX_SHOWN

    def groups(self, src):
        """[(group key, name, pieces)] for one source, in the order the readings are shown."""
        out, seen = [], {}
        for p in self.list():
            if p["src"] != src:
                continue
            if p["group"] not in seen:
                seen[p["group"]] = []
                out.append((p["group"], p.get("gname") or group_name(p["group"].split(":", 1)[1]), seen[p["group"]]))
            seen[p["group"]].append(p)
        return out

    def stale(self, piece, now=None):
        if self.server == "offline" and piece.get("src") != "h":
            return True
        if piece["ts"] is None or piece["stale_after_s"] is None:
            return False
        if not system.clock_synced():        # no time yet: no stale mark
            return False
        return (now if now is not None else time.time()) - piece["ts"] > piece["stale_after_s"]

    def status(self):
        s = self.app.settings
        if not s["feat_feed"]:
            return "off"
        if not s["feat_mqtt"]:
            return "on, but it has no broker address"
        prefix = clean_prefix(s["feed_prefix"])
        if not prefix:
            return "on, but the feed topic is not usable"
        pcs = [p for p in self.list() if p["src"] == "m"]
        n_stale = sum(1 for p in pcs if self.stale(p))
        srv = {"online": "Mintyserver online", "offline": "Mintyserver offline",
               None: "no Mintyserver status seen"}[self.server]
        return "%d piece%s (%d stale) on %s, %s%s" % (
            len(pcs), "" if len(pcs) == 1 else "s", n_stale, prefix, srv,
            ", %d ignored" % self.ignored if self.ignored else "")
