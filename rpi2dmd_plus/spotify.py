"""Spotify asked directly (2.19.0), for owners with neither Mintyserver nor Home Assistant.

Signing in is Spotify's "Authorization Code with PKCE": the board makes a secret for each attempt and
keeps it, so no client secret is needed and the code that comes back is worth nothing to anyone else.
Spotify returns people only to an https address, and a board has none, so they come back by way of a
small page on the update website (docs/spotify/index.html), which passes the code on to the board's
address on the home network. That address travels in "state", after a random part that only this board
knows and takes once.

Each owner has Spotify Premium, makes an app of their own at Spotify (its Personal tier) and types that
app's Client ID here. There is no app of MintySoft's, and none is wanted (Paul, 31 December 2026).

Spotify is asked only while the panel shows what is playing. A sign-in lasts six months, whatever the
board does (Spotify's rule), so the pages say until when."""
import base64
import hashlib
import hmac
import ipaddress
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

RETURN_URL = "https://mintysoft2026.github.io/turbodmd-colour/spotify/"
AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
NOW_URL = "https://api.spotify.com/v1/me/player/currently-playing?additional_types=track,episode"
SCOPE = "user-read-currently-playing"
LASTS_S = 180 * 86400             # a sign-in, from the moment it was given
SOON_S = 14 * 86400               # this long before the end the pages ask for a new one
TRY_S = 900                       # how long an attempt to sign in may take
EVERY_S, IDLE_S = 10, 30          # between two questions: while music plays, and while none has for a while
IDLE_AFTER_S = 180
STALE_S = 60
MAX_BYTES = 400000
CLIENT_ID = re.compile(r"^[0-9A-Za-z]{16,64}$")
CGNAT = ipaddress.ip_network("100.64.0.0/10")      # Tailscale's addresses


def home_address(host):
    """A Host header, if it is an address on a home network: "192.168.1.20", "turbodmd-colour.local:8080"."""
    m = re.match(r"^([0-9A-Za-z.-]{1,80})(:\d{1,5})?$", str(host or ""))
    if not m:
        return ""
    try:
        ip = ipaddress.IPv4Address(m.group(1))
        ok = ip.is_private or ip in CGNAT
    except ValueError:
        ok = bool(re.match(r"^[0-9a-z-]+\.local$", m.group(1), re.I))
    return m.group(0).lower() if ok else ""


def day_text(ts):
    t = time.localtime(ts)
    return "%d %s" % (t.tm_mday, time.strftime("%B %Y", t))


class Refused(Exception):
    """Spotify ended the sign-in: the owner has to sign in again."""


class Problem(Exception):
    """Anything else that went wrong, in a few plain words."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):          # a token never follows a redirect to another address
        return None


class Spotify:
    def __init__(self, app):
        self.app = app
        self.error = ""
        self.now = None                           # what Spotify last said, see _take()
        self._try = None                          # the attempt to sign in: state, verifier, client ID, when
        self._access, self._access_until = "", 0
        self._next = self._rest = self._quiet_since = 0      # _rest: until when Spotify told the board to wait
        self._ask = threading.Lock()              # one question at a time
        self._open = urllib.request.build_opener(_NoRedirect()).open

    # ---------------- signed in? ----------------
    def client_id(self):
        return self.app.settings["spotify_id"]

    def ends(self):
        return self.app.settings["spotify_at"] + LASTS_S

    def signed_in(self, now=None):
        s = self.app.settings
        return bool(s["spotify_token"] and self.client_id()) and (time.time() if now is None else now) < self.ends()

    def ran_out(self):
        """Signed in once, and not any more."""
        return bool(self.app.settings["spotify_at"]) and not self.signed_in()

    def soon(self):
        return self.signed_in() and self.ends() - time.time() < SOON_S

    def on(self):
        return bool(self.app.settings["feat_spotify"] and self.signed_in())

    def status(self):
        if not self.signed_in():
            return "the sign-in has run out" if self.ran_out() else "not signed in"
        return "%s, signed in until %s%s" % ("on" if self.on() else "off", day_text(self.ends()), " (%s)" % self.error if self.error else "")

    # ---------------- signing in ----------------
    def begin(self, client_id, host):
        """The Spotify address to send the owner to. Raises Problem if the Client ID can't be one."""
        cid = "".join(str(client_id or "").split()) or self.client_id()
        if not cid:
            raise Problem("Type the Client ID")
        if not CLIENT_ID.match(cid):
            raise Problem("That is not a Client ID. It is 32 letters and numbers")
        back = home_address(host) or home_address(self.app.ip)
        if not back:
            raise Problem("Open this page at the board's home address first")
        verifier = secrets.token_urlsafe(48)
        state = secrets.token_urlsafe(24) + "~" + back
        self._try = {"state": state, "verifier": verifier, "id": cid, "at": time.time()}
        digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": cid, "response_type": "code", "redirect_uri": RETURN_URL, "scope": SCOPE, "state": state,
            "show_dialog": "true",                # always ask, so that the owner sees which account it is
           
            "code_challenge_method": "S256", "code_challenge": digest})

    def typed(self):
        """The Client ID for the page's box: the one just tried, or the one in use."""
        return self._try["id"] if self._try else self.app.settings["spotify_id"]

    def finish(self, code, state, error=""):
        """Back from Spotify. Returns "" when signed in, or what went wrong."""
        t = self._try
        if not t or not t.get("state") or time.time() - t["at"] > TRY_S or not hmac.compare_digest(str(state).encode(), t["state"].encode()):
            return "That sign-in is too old. Please try again"
        t["state"] = ""                           # good for one go only
        if error or not code:
            return "You did not agree on Spotify's page" if error == "access_denied" else "Spotify did not accept the sign-in"
        try:
            d = self._token({"grant_type": "authorization_code", "code": code, "redirect_uri": RETURN_URL,
                             "client_id": t["id"], "code_verifier": t["verifier"]})
            if not d.get("refresh_token"):
                raise Problem("Spotify did not accept the sign-in")
        except Refused:
            return "Spotify did not accept the sign-in"
        except Problem as e:
            return str(e)
        self._try, self.now, self.error = None, None, ""
        self.app.settings.update({"spotify_id": t["id"], "spotify_token": d["refresh_token"], "spotify_at": int(time.time())})      # feat_spotify stays as it is: off until the owner says ON
        self._keep_access(d)
        self.app.log.add("Spotify: signed in until " + day_text(self.ends()))
        return ""

    def disconnect(self):
        """As it was before it was set up: off, and nothing of the account or of the owner's Spotify app is left on the board."""
        self._forget()
        self.error = ""
        self.app.settings.update({"spotify_id": "", "spotify_at": 0, "feat_spotify": False})
        self.app.log.add("Spotify: disconnected")

    def _forget(self):
        self._access, self.now, self._try = "", None, None
        self.app.settings.update({"spotify_token": ""})

    # ---------------- asking ----------------
    def _send(self, req):
        try:
            with self._open(req, timeout=10) as r:
                return r.status, r.read(MAX_BYTES), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(MAX_BYTES), e.headers
        except Exception:
            raise Problem("No connection")

    def _wait(self, headers):
        """Spotify asked for a rest: at least as long as it says."""
        try:
            s = int(headers.get("Retry-After") or 60)
        except ValueError:
            s = 60
        self._rest = time.time() + max(5, min(86400, s))
        return Problem("Spotify asked the board to wait")

    def _token(self, form):
        req = urllib.request.Request(TOKEN_URL, data=urllib.parse.urlencode(form).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "TurboDMD-Colour/" + VERSION})
        code, body, headers = self._send(req)
        if code == 429:
            raise self._wait(headers)
        try:
            d = json.loads(body)
        except ValueError:
            d = None
        if code == 200 and isinstance(d, dict) and d.get("access_token"):
            return d
        if code in (400, 401) and isinstance(d, dict) and d.get("error") in ("invalid_grant", "invalid_client", "unauthorized_client"):
            raise Refused()
        raise Problem("Spotify is not working at the moment")

    def _keep_access(self, d):
        try:
            lasts = float(d.get("expires_in") or 3600)
        except (TypeError, ValueError):
            lasts = 3600
        self._access, self._access_until = d["access_token"], time.time() + lasts - 60

    def _refresh(self):
        s = self.app.settings
        was = s["spotify_token"]
        d = self._token({"grant_type": "refresh_token", "refresh_token": was, "client_id": self.client_id()})
        if s["spotify_token"] != was:
            raise Problem("The sign-in changed")            # signed out, or in again, meanwhile
        self._keep_access(d)
        new = d.get("refresh_token")
        if new and new != was:
            s.update({"spotify_token": new})                # the old one stops working

    def read(self):
        """Ask what is playing. Raises Refused or Problem."""
        for again in (True, False):
            if not self._access or time.time() >= self._access_until:
                self._refresh()
            t0 = time.time()
            code, body, headers = self._send(urllib.request.Request(NOW_URL, headers={
                "Authorization": "Bearer " + self._access, "User-Agent": "TurboDMD-Colour/" + VERSION}))
            if code == 401 and again:
                self._access = ""
                continue
            break
        if code == 429:
            raise self._wait(headers)
        if code == 403:
            raise Problem("Spotify refused. Check that the account has Premium")
        if code not in (200, 204):
            raise Problem("Spotify is not working at the moment")
        try:
            self._take(json.loads(body) if code == 200 and body.strip() else {}, (t0 + time.time()) / 2)
        except (ValueError, TypeError, AttributeError):
            raise Problem("Spotify is not working at the moment")

    def _take(self, d, at):
        item = d.get("item") or {}
        num = lambda v: v / 1000.0 if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None
        show = item.get("show") or {}
        who = ", ".join(a.get("name") or "" for a in item.get("artists") or []) or show.get("name") or ""
        pics = [p for p in (item.get("album") or {}).get("images") or item.get("images") or show.get("images") or []
                if str(p.get("url") or "").startswith("https://")]
        big = [p for p in pics if (p.get("width") or 0) >= 64] or pics
        art = min(big, key=lambda p: p.get("width") or 9999)["url"] if big else ""
        self.now = {"track": clean_text(item.get("name"), 60), "artist": clean_text(who, 60), "playing": bool(d.get("is_playing")),
                    "paused": bool(item) and not d.get("is_playing"), "pos": num(d.get("progress_ms")), "length": num(item.get("duration_ms")),
                    "art": art, "at": at}

    # ---------------- for playing.py ----------------
    def pieces(self):
        """The five "what's playing" pieces, as Home Assistant's (ha.spotify), or None if this source is not in use.
        Until Spotify has been asked they say that nothing is playing."""
        if not self.on():
            return None
        n = self.now or {"track": "", "artist": "", "playing": False, "paused": False, "pos": None, "length": None, "art": "", "at": time.time()}

        def pc(name, text, value=None, **kw):
            d = {"id": "spotify." + name, "key": "d:spotify." + name, "src": "d", "text": text or "--", "value": value,
                 "min": None, "max": None, "ts": n["at"], "stale_after_s": STALE_S}
            d.update(kw)
            return d
        return {"track": pc("track", n["track"]), "artist": pc("artist", n["artist"]),
                "playing": pc("playing", "PLAYING" if n["playing"] else "PAUSED" if n["paused"] else "STOPPED", 1 if n["playing"] else 0),
                "progress": pc("progress", "", n["pos"] if n["length"] else None, min=0, max=n["length"]), "art": pc("art", n["art"])}

    # ---------------- the background job ----------------
    def wanted(self):
        """Is the panel showing what's playing, and from here?"""
        return bool(self.app.engine.playing) and self.on() and self.app.playing.source() == "d"

    def service(self, now=None):
        """One question, if it is time for one."""
        with self._ask:
            now = time.time() if now is None else now
            if now < max(self._next, self._rest) or not self.signed_in(now):
                return
            self._next = now + EVERY_S
            try:
                self.read()
                self.error = ""
            except Refused:
                self._forget()
                self.error = ""
                self.app.log.add("Spotify: the sign-in has ended. Sign in again under Feeds, Built-in feeds, Spotify")
                self.app.changed()
                return
            except Problem as e:
                if self.error != str(e):
                    self.app.log.add("Spotify: %s" % e)
                self.error = str(e)
                self._next = now + IDLE_S
                return
            n = self.now
            if n["playing"]:
                self._quiet_since = 0
                if n["length"] and n["pos"] is not None:             # the next song, as soon as it starts
                    self._next = min(self._next, now + max(2, n["length"] - n["pos"] + 1))
            else:
                self._quiet_since = self._quiet_since or now
                if now - self._quiet_since > IDLE_AFTER_S:
                    self._next = now + IDLE_S

    def fresh(self, wait=3.0):
        """The button on Home was pressed: ask at once, so the panel starts with the song. Gives up waiting, not asking."""
        if self.on() and self.app.playing.source("spotify") == "d":
            if self.now and time.time() - self.now["at"] > STALE_S:
                self.now = None                             # an old song must not flash past
            self._next = self._quiet_since = 0
            t = threading.Thread(target=self.service, daemon=True)
            t.start()
            t.join(wait)

    def start(self):
        threading.Thread(target=self._run, name="spotify", daemon=True).start()

    def _run(self):
        while True:
            try:
                if self.wanted():
                    self.service()
            except Exception as e:
                self.app.log.add("Spotify: %s" % type(e).__name__)
                self._next = time.time() + IDLE_S
            time.sleep(1)
