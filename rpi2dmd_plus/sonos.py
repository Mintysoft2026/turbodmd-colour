"""Sonos Now Playing: what the owner's own Sonos speakers are playing, whichever music service it comes from.

Sonos is asked over the internet, in its Control API. Sonos's terms do not allow a product to read the speakers directly
over the home network (UPnP), so that is not done here and must not be added.

Each owner makes a key of their own at Sonos (developer.sonos.com, "New control integration") and types its Key and Secret
here. Sonos returns people only to an https address, so they come back by way of a small page on the update website
(docs/sonos/index.html), as with Spotify: see spotify.py for "state" and the board's address in it.

Sonos is asked only while the panel shows what Sonos is playing. It allows 20,000 questions a day for each owner; the times
below stay well under that even when it shows all day. Nothing about the music is kept or written in the log."""
import base64
import hmac
import json
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import VERSION
from .feed import clean_text
from .spotify import Problem, Refused, _NoRedirect, home_address

RETURN_URL = "https://mintysoft2026.github.io/turbodmd-colour/sonos/"
AUTH_URL = "https://api.sonos.com/login/v3/oauth"
TOKEN_URL = "https://api.sonos.com/login/v3/oauth/access"
API_URL = "https://api.ws.sonos.com/control/api/v1"
SCOPE = "playback-control-all"    # the only one Sonos has; the board only ever reads
TRY_S = 900                       # how long an attempt to sign in may take
EVERY_S, IDLE_S = 15, 30          # between two looks: while music plays, and while none does
STALE_S = 75
MAX_GROUPS, MAX_HOMES = 4, 3      # of the groups playing, how many are asked what; and households
MAX_BYTES = 1000000
KEY = re.compile(r"^[0-9A-Za-z-]{16,80}$")
PLAYING = ("PLAYBACK_STATE_PLAYING", "PLAYBACK_STATE_BUFFERING")


class Gone(Exception):
    """The group of speakers is not there any more."""


def _d(v):
    return v if isinstance(v, dict) else {}


def _dicts(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _secs(v):
    return v / 1000.0 if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


def song(meta):
    """Sonos's metadataStatus as {"track", "artist", "length", "art"}, or None if it is not music (the television, a line-in)."""
    box, tr = _d(meta.get("container")), _d(_d(meta.get("currentItem")).get("track"))
    if str(box.get("type") or "").startswith("linein"):
        return None
    name, who = tr.get("name"), _d(tr.get("artist")).get("name")
    if not name and meta.get("streamInfo"):                   # a radio station that says what is on in a line of its own
        name, who = meta["streamInfo"], box.get("name")
    if not name:
        name = box.get("name")
    if not name:
        return None
    art = next((u for u in (tr.get("imageUrl"), box.get("imageUrl")) if str(u or "").startswith("https://")), "")
    return {"track": clean_text(name, 60), "artist": clean_text(who, 60), "length": _secs(tr.get("durationMillis")) or None, "art": art}


class Sonos:
    def __init__(self, app):
        self.app = app
        self.error = ""
        self.now = None                           # what Sonos last said, see _look()
        self._try = None                          # the attempt to sign in: state, key, secret, when
        self._access, self._access_until = "", 0
        self._next = self._rest = 0               # _rest: until when Sonos told the board to wait
        self._homes, self._group = [], ""          # the owner's households; the group of speakers shown now
        self._ask = threading.Lock()
        self._open = urllib.request.build_opener(_NoRedirect()).open

    # ---------------- signed in? ----------------
    def signed_in(self):
        s = self.app.settings
        return bool(s["sonos_token"] and s["sonos_id"] and s["sonos_secret"])

    def ran_out(self):
        """Signed in once, and not any more."""
        return bool(self.app.settings["sonos_at"]) and not self.signed_in()

    def on(self):
        return bool(self.app.settings["feat_sonos"] and self.signed_in())

    def status(self):
        if not self.signed_in():
            return "the sign-in has ended" if self.ran_out() else "not signed in"
        return "%s, signed in%s" % ("on" if self.on() else "off", " (%s)" % self.error if self.error else "")

    # ---------------- signing in ----------------
    def begin(self, key, secret, host):
        """The Sonos address to send the owner to. An empty or untouched Secret means the one already here."""
        s, old = self.app.settings, self._try or {}
        key = "".join(str(key or "").split())
        secret = "".join(str(secret or "").split())
        if not key and self.ran_out():
            key = s["sonos_id"]
        if secret in ("", "*****"):
            secret = old.get("secret", "") if key == old.get("id") else s["sonos_secret"] if key == s["sonos_id"] else ""
        if key and KEY.match(key):                # typed right: still there if the rest was not
            self._try = {"state": "", "id": key, "secret": secret, "at": 0}
        if not key:
            raise Problem("Type the Key")
        if not KEY.match(key):
            raise Problem("That is not a Sonos Key")
        if not secret:
            raise Problem("Type the Secret")
        if not KEY.match(secret):
            self._try["secret"] = ""
            raise Problem("That is not a Sonos Secret")
        back = home_address(host) or home_address(self.app.ip)
        if not back:
            raise Problem("Open this page at the board's home address first")
        state = secrets.token_urlsafe(24) + "~" + back
        self._try.update({"state": state, "at": time.time()})
        return AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": key, "response_type": "code", "state": state, "scope": SCOPE, "redirect_uri": RETURN_URL})

    def typed(self):
        """(Key, is there a Secret) for the page's boxes: just tried, or in use."""
        s = self.app.settings
        return (self._try["id"], bool(self._try["secret"])) if self._try else (s["sonos_id"], bool(s["sonos_secret"]))

    def finish(self, code, state, error=""):
        """Back from Sonos. Returns "" when signed in, or what went wrong."""
        t = self._try
        if not t or not t["state"] or time.time() - t["at"] > TRY_S or not hmac.compare_digest(str(state).encode(), t["state"].encode()):
            return "That sign-in is too old. Please try again"
        t["state"] = ""                           # good for one go only
        if error or not code:
            return "You did not agree on Sonos's page" if error == "access_denied" else "Sonos did not accept the sign-in"
        try:
            d = self._token({"grant_type": "authorization_code", "code": code, "redirect_uri": RETURN_URL}, t["id"], t["secret"])
            if not d.get("refresh_token"):
                raise Refused()
        except Refused:
            return "Sonos did not accept the sign-in. Check the Key and the Secret"
        except Problem as e:
            return str(e)
        self._forget()
        self.error = ""
        self.app.settings.update({"sonos_id": t["id"], "sonos_secret": t["secret"], "sonos_token": d["refresh_token"], "sonos_at": int(time.time())})
        self._keep_access(d)
        self.app.log.add("Sonos: signed in")
        return ""

    def disconnect(self):
        """As it was before it was set up: off, and nothing of the account or of the owner's key is left on the board."""
        self._forget()
        self.error = ""
        self.app.settings.update({"sonos_id": "", "sonos_secret": "", "sonos_at": 0, "feat_sonos": False})
        self.app.log.add("Sonos: disconnected")

    def _forget(self):
        self._access, self.now, self._try = "", None, None
        self._homes, self._group = [], ""
        self.app.settings.update({"sonos_token": ""})

    # ---------------- asking ----------------
    def _send(self, req):
        req.add_header("User-Agent", "TurboDMD-Colour/" + VERSION)
        try:
            with self._open(req, timeout=10) as r:
                code, body, headers = r.status, r.read(MAX_BYTES), r.headers
        except urllib.error.HTTPError as e:
            code, body, headers = e.code, e.read(MAX_BYTES), e.headers
        except Exception:
            raise Problem("No connection")
        if code == 429:
            try:
                s = int(headers.get("Retry-After") or 60)
            except ValueError:
                s = 60
            self._rest = time.time() + max(5, min(86400, s))
            raise Problem("Sonos asked the board to wait")
        try:
            d = json.loads(body)
        except ValueError:
            d = None
        return code, _d(d)

    def _token(self, form, key, secret):
        code, d = self._send(urllib.request.Request(TOKEN_URL, data=urllib.parse.urlencode(form).encode(), headers={
            "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
            "Authorization": "Basic " + base64.b64encode(("%s:%s" % (key, secret)).encode()).decode()}))
        if code == 200 and d.get("access_token"):
            return d
        if code in (400, 401):
            raise Refused()
        raise Problem("Sonos is not working at the moment")

    def _keep_access(self, d):
        try:
            lasts = float(d.get("expires_in") or 86400)
        except (TypeError, ValueError):
            lasts = 86400
        self._access, self._access_until = d["access_token"], time.time() + lasts - 60

    def _refresh(self):
        s = self.app.settings
        was = s["sonos_token"]
        try:
            d = self._token({"grant_type": "refresh_token", "refresh_token": was}, s["sonos_id"], s["sonos_secret"])
        finally:
            if s["sonos_token"] != was:
                raise Problem("The sign-in changed")            # disconnected, or signed in again, meanwhile
        self._keep_access(d)
        if d.get("refresh_token") and d["refresh_token"] != was:
            s.update({"sonos_token": d["refresh_token"]})

    def _get(self, path):
        for again in (True, False):
            if not self._access or time.time() >= self._access_until:
                self._refresh()
            code, d = self._send(urllib.request.Request(API_URL + path, headers={
                "Authorization": "Bearer " + self._access, "Content-Type": "application/json"}))
            if code == 401 and again:
                self._access = ""
                continue
            break
        if code in (404, 410):
            raise Gone()
        if code != 200:
            raise Problem("Sonos is not working at the moment")
        return d

    def _find(self):
        """The groups of speakers that are playing."""
        if not self._homes:
            self._homes = [str(h["id"]) for h in _dicts(self._get("/households").get("households")) if h.get("id")][:MAX_HOMES]
            if not self._homes:
                raise Problem("No Sonos speakers on that account")
        busy = []
        for h in self._homes:
            for g in _dicts(self._get("/households/%s/groups" % urllib.parse.quote(h, safe="")).get("groups")):
                if g.get("id") and g.get("playbackState") in PLAYING:
                    busy.append(str(g["id"]))
        return busy[:MAX_GROUPS]

    def _look(self, group):
        """What this group plays, or None if it plays no music."""
        base = "/groups/%s" % urllib.parse.quote(group, safe="")
        got = song(self._get(base + "/playbackMetadata"))
        if not got:
            return None
        t0 = time.time()
        p = self._get(base + "/playback")
        st = p.get("playbackState")
        if st not in PLAYING and st != "PLAYBACK_STATE_PAUSED":
            return None
        return dict(got, playing=st in PLAYING, paused=st == "PLAYBACK_STATE_PAUSED", pos=_secs(p.get("positionMillis")), at=(t0 + time.time()) / 2)

    def read(self):
        """Ask what is playing. Raises Refused or Problem. It stays with one group of speakers while that plays; when it
        stops, any other that plays music is shown instead."""
        got = None
        try:
            if self._group:
                got = self._look(self._group)
        except Gone:                              # the speakers were grouped another way
            self._group = ""
        if not got or not got["playing"]:
            try:
                for g in self._find():
                    other = self._look(g)
                    if other and other["playing"]:
                        self._group, got = g, other
                        break
            except Gone:                          # they moved while being asked about: again next time
                self._homes = []
        self.now = got or {"track": "", "artist": "", "playing": False, "paused": False, "pos": None, "length": None, "art": "", "at": time.time()}

    # ---------------- for playing.py ----------------
    def pieces(self):
        """The five "what's playing" pieces, as Spotify's (spotify.pieces), or None if Sonos is not in use."""
        if not self.on():
            return None
        n = self.now or {"track": "", "artist": "", "playing": False, "paused": False, "pos": None, "length": None, "art": "", "at": time.time()}

        def pc(name, text, value=None, **kw):
            d = {"id": "sonos." + name, "key": "d:sonos." + name, "src": "d", "text": text or "--", "value": value,
                 "min": None, "max": None, "ts": n["at"], "stale_after_s": STALE_S}
            d.update(kw)
            return d
        return {"track": pc("track", n["track"]), "artist": pc("artist", n["artist"]),
                "playing": pc("playing", "PLAYING" if n["playing"] else "PAUSED" if n["paused"] else "STOPPED", 1 if n["playing"] else 0),
                "progress": pc("progress", "", n["pos"] if n["length"] else None, min=0, max=n["length"]), "art": pc("art", n["art"])}

    # ---------------- the background job ----------------
    def wanted(self):
        """Is the panel showing what Sonos plays?"""
        return self.on() and bool(self.app.engine.playing) and self.app.playing.which() == "sonos"

    def service(self, now=None):
        """One look, if it is time for one."""
        with self._ask:
            now = time.time() if now is None else now
            if now < max(self._next, self._rest) or not self.signed_in():
                return
            self._next = now + EVERY_S
            try:
                self.read()
                self.error = ""
            except Refused:
                self._forget()
                self.error = ""
                self.app.log.add("Sonos: the sign-in has ended. Sign in again under Feeds, Built-in feeds, Sonos Now Playing")
                self.app.changed()
                return
            except Problem as e:
                if self.error != str(e):
                    self.app.log.add("Sonos: %s" % e)
                self.error = str(e)
                self._next = now + IDLE_S
                return
            n = self.now
            if not n["playing"]:
                self._next = now + IDLE_S
            elif n["length"] and n["pos"] is not None:               # the next song, as soon as it starts
                self._next = min(self._next, now + max(3, n["length"] - n["pos"] + 1))

    def fresh(self, wait=3.0):
        """The button on Home was pressed: ask at once, so the panel starts with the song. Gives up waiting, not asking."""
        if self.on():
            if self.now and time.time() - self.now["at"] > STALE_S:
                self.now = None                             # an old song must not flash past
            self._next = 0
            t = threading.Thread(target=self.service, daemon=True)
            t.start()
            t.join(wait)

    def start(self):
        threading.Thread(target=self._run, name="sonos", daemon=True).start()

    def _run(self):
        while True:
            try:
                if self.wanted():
                    self.service()
            except Exception as e:
                self.app.log.add("Sonos: %s" % type(e).__name__)
                self._next = time.time() + IDLE_S
            time.sleep(1)
