"""Show what's playing (2.7.0): the track playing on Spotify, from the five "spotify" pieces of the
data feed (shared-contract.md v0.9): spotify.track, .artist, .playing, .progress and .art.
Mintyserver sends them; with Home Assistant linked, ha.py makes the same five from its Spotify
player, and an owner with neither can sign in to Spotify on the board itself (spotify.py, 2.19.0).
The board uses them whether or not they are switched on as readings. The small album picture is
downloaded from the address that comes with them.
What Sonos is playing (sonos.py) comes as the same five pieces and shows on the same screen, but by a button of its own on
Home: an owner may have both, and the button pressed says which one the panel shows."""
import io
import threading
import time
import urllib.request

NAMES = ("track", "artist", "playing", "progress", "art")
QUIET_S = 120                     # "Until the music stops": this long with nothing playing
HOW_LONG = (("stop", "Until the music stops"), ("30", "30 minutes"), ("60", "1 hour"), ("120", "2 hours"),
            ("forever", "Until I stop it"))
ART_MAX_BYTES = 400000
NAME = {"spotify": "Spotify", "sonos": "Sonos"}


def fmt(secs):
    secs = max(0, int(secs))
    return "%d:%02d" % (secs // 60, secs % 60)


class Playing:
    def __init__(self, app):
        self.app = app
        self._art = {}                # address -> picture, None while it cannot be had
        self._lock = threading.Lock()

    def which(self):
        """"spotify" or "sonos": what the panel shows now, or Spotify while it shows neither."""
        pl = self.app.engine.playing
        return pl.get("which", "spotify") if pl else "spotify"

    def _found(self, which=None):
        if (which or self.which()) == "sonos":
            ps = self.app.sonos.pieces()
            return ("s", ps) if ps else ("", None)
        fp = self.app.feed.pieces
        s = self.app.settings
        if self.app.feed.source_on("m") and s["spotify_m"] and "m:spotify.playing" in fp:
            return "m", {n: fp.get("m:spotify." + n) for n in NAMES}
        ps = self.app.ha.spotify() if s["spotify_h"] else None
        if ps:
            return "h", ps
        ps = self.app.spotify.pieces()
        return ("d", ps) if ps else ("", None)

    def pieces(self, which=None):
        """The five pieces: for Spotify from the first source that sends them: Mintyserver, Home Assistant, then Spotify itself."""
        return self._found(which)[1]

    def source(self, which=None):
        """"m", "h", "d" (Spotify asked directly), "s" (Sonos) or ""."""
        return self._found(which)[0]

    def offered(self, src):
        """Does this source send what Spotify is playing? Then its page has a Spotify row."""
        return "m:spotify.playing" in self.app.feed.pieces if src == "m" else self.app.ha.has_spotify()

    def _art_ok(self, url):
        """Pictures come from an https address, or from the owner's own Home Assistant."""
        own = self.app.settings["ha_url"]
        return url.startswith("https://") or bool(own and self.app.ha.on() and url.startswith(own + "/"))

    def available(self, which=None):
        return self.pieces(which) is not None

    def state(self, now=None):
        """What to draw: None if no source sends the pieces."""
        ps = self.pieces()
        if ps is None:
            return None
        now = time.time() if now is None else now
        word = lambda n: (ps[n]["text"] if ps[n] and ps[n]["text"] != "--" else "")
        on = bool(ps["playing"]["value"] == 1 and not self.app.feed.stale(ps["playing"], now))
        st = {"track": word("track"), "artist": word("artist"), "playing": on, "pos": None, "length": None,
              "art": word("art") if self._art_ok(word("art")) else "",
              "paused": not on and ps["playing"]["text"] == "PAUSED" and not self.app.feed.stale(ps["playing"], now)}
        pr = ps["progress"]
        if pr and pr["value"] is not None and pr["max"]:
            pos = pr["value"] + (now - pr["ts"] if on and pr["ts"] else 0)
            st["length"] = pr["max"]
            st["pos"] = max(0, min(pr["max"], pos))
        return st

    def picture(self, url, size):
        """The album picture at this address, size x size, or None while it is not here yet.
        It is fetched once, in the background."""
        if not self._art_ok(url):
            return None
        with self._lock:
            if url in self._art:
                return self._art[url]
            self._art = {url: None}                # one picture kept: the address changes with the track
        threading.Thread(target=self._fetch, args=(url, size), daemon=True).start()
        return None

    def _fetch(self, url, size):
        img = None
        try:
            from PIL import Image
            req = urllib.request.Request(url, headers={"User-Agent": "TurboDMD-Colour"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = r.read(ART_MAX_BYTES + 1)
            if len(data) <= ART_MAX_BYTES:
                img = Image.open(io.BytesIO(data)).convert("RGB").resize((size, size), Image.LANCZOS)
        except Exception as e:                     # no picture is never a fault: the track still shows
            self.app.log.add("Album picture not loaded (%s)" % type(e).__name__)
        with self._lock:
            if url in self._art:
                self._art[url] = img
