"""The data feed: ready-made pieces from Mintyserver (or a Home Assistant automation) over MQTT,
shown as a Live info page. Follows shared-contract.md v0.3, section 3.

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

MAX_PIECES = 24
MAX_BYTES = 300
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


class Feed:
    def __init__(self, app):
        self.app = app
        self.pieces = {}              # item id -> piece
        self.server = None            # None (never said), "online" or "offline"
        self.ignored = 0
        self._lock = threading.Lock()
        self._warned = set()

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

    def update(self, item, payload):
        if not payload.strip():
            with self._lock:
                gone = self.pieces.pop(item, None)
            if gone:
                self.app.changed()
            return
        p = self.parse(item, payload)
        if p is None:
            self.ignored += 1
            return
        with self._lock:
            if item not in self.pieces and len(self.pieces) >= MAX_PIECES:
                self._warn("full", "Data feed: more than %d pieces, the extra ones are ignored" % MAX_PIECES)
                self.ignored += 1
                return
            self.pieces[item] = p
        self.app.changed()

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
        text = clean_text(d.get("text"), 15) or "--"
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

    def clear(self):
        with self._lock:
            had = bool(self.pieces)
            self.pieces = {}
            self.server = None
        if had:
            self.app.changed()

    # ---------------- what to show ----------------
    def list(self):
        """Pieces lowest order first (ties by id)."""
        with self._lock:
            return sorted(self.pieces.values(), key=lambda p: (p["order"], p["id"]))

    def count(self):
        with self._lock:
            return len(self.pieces)

    def stale(self, piece, now=None):
        if self.server == "offline":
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
            return "on, but the MQTT connection is switched off"
        prefix = clean_prefix(s["feed_prefix"])
        if not prefix:
            return "on, but the feed topic is not usable"
        pcs = self.list()
        n_stale = sum(1 for p in pcs if self.stale(p))
        srv = {"online": "Mintyserver online", "offline": "Mintyserver offline",
               None: "no Mintyserver status seen"}[self.server]
        return "%d piece%s (%d stale) on %s, %s%s" % (
            len(pcs), "" if len(pcs) == 1 else "s", n_stale, prefix, srv,
            ", %d ignored" % self.ignored if self.ignored else "")
