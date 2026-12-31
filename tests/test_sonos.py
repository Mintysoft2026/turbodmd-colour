"""Sonos Now Playing (sonos.py): the owner's own Sonos key and sign-in, TurboDMD Colour only. A stand-in for Sonos answers as
its documents say. Tried on a brand-new board and on a board carrying the settings file that the published 2.18.0 wrote."""
import base64
import json
import os
import re
import shutil
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

from rpi2dmd_plus import diagnostics, screens, sonos, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.web.server import WebServer
from test_v219 import SAVED, ask
from test_v26 import free_port
from test_v28 import Board

S = "/feeds/set?f=sonos"
KEY, SECRET = "0a1b2c3d-1111-2222-3333-444455556666", "99998888-7777-6666-5555-444433332222"
BASIC = "Basic " + base64.b64encode(("%s:%s" % (KEY, SECRET)).encode()).decode()
MUSIC = {"container": {"name": "Substance", "type": "album", "service": {"name": "Apple Music"}, "imageUrl": "https://img/album"},
         "currentItem": {"track": {"type": "track", "name": "Blue Monday", "imageUrl": "https://img/track", "artist": {"name": "New Order"}, "durationMillis": 449000}}}
TV = {"container": {"name": "TV Audio", "type": "linein.homeTheater"}}
ON, PAUSED, IDLE = "PLAYBACK_STATE_PLAYING", "PLAYBACK_STATE_PAUSED", "PLAYBACK_STATE_IDLE"


class FakeSonos:
    def __init__(self):
        fake = self
        self.groups = {"RINCON_1:1": [ON, MUSIC, 83000]}
        self.status, self.headers = 200, {}
        self.n, self.asked, self.codes, self.access, self.refresh, self.dead = 0, [], {}, None, None, False

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, code, d=None):
                body = json.dumps(d or {}).encode()
                self.send_response(code)
                for k, v in dict(fake.headers, **{"Content-Length": str(len(body))}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                f = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
                assert self.path == "/token"                       # the board never tells the speakers to do anything
                if self.headers["Authorization"] != BASIC:
                    return self.answer(401, {"error": "invalid_client"})
                ok = (fake.codes.pop(f["code"], None) == f["redirect_uri"] if f["grant_type"] == "authorization_code"
                      else f["refresh_token"] == fake.refresh and not fake.dead)
                if not ok:
                    return self.answer(400, {"error": "invalid_grant"})
                fake.n += 1
                fake.access, fake.refresh = "ACCESS-%d" % fake.n, fake.refresh or "REFRESH"
                self.answer(200, {"access_token": fake.access, "refresh_token": fake.refresh, "expires_in": 86400})

            def do_GET(self):
                p = urllib.parse.unquote(self.path)
                fake.asked.append(p)
                if self.headers["Authorization"] != "Bearer %s" % fake.access:
                    return self.answer(401)
                if fake.status != 200:
                    return self.answer(fake.status)
                if p == "/households":
                    return self.answer(200, {"households": [{"id": "Sonos_HH.1"}]})
                if p == "/households/Sonos_HH.1/groups":
                    return self.answer(200, {"players": [], "groups": [{"id": k, "name": "Room", "playbackState": v[0]} for k, v in fake.groups.items()]})
                m = re.match(r"^/groups/([^/]+)/(playback|playbackMetadata)$", p)
                g = fake.groups.get(m.group(1))
                if not g:
                    return self.answer(410)
                self.answer(200, g[1] if m.group(2) == "playbackMetadata" else {"playbackState": g[0], "positionMillis": g[2]})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_port
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def agree(self, address):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query))
        assert (q["client_id"], q["response_type"], q["scope"]) == (KEY, "code", "playback-control-all") and SECRET not in address
        self.codes["CODE"] = q["redirect_uri"]
        return q


@pytest.fixture
def so(monkeypatch):
    f = FakeSonos()
    monkeypatch.setattr(sonos, "TOKEN_URL", f.url + "/token")
    monkeypatch.setattr(sonos, "API_URL", f.url)
    yield f
    f.httpd.shutdown()


@pytest.fixture(params=["new", "upgraded"])
def b(request, tmp_path, monkeypatch, so):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param == "upgraded":
        shutil.copy(SAVED, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    app.settings.update({"feat_feed": False, "use_ha": False})
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.1)
    return Board(app, "http://127.0.0.1:%d" % port, request.param != "new")


def sign_in(b, so, auth=True):
    code, to, _ = ask(b, S, sonos_id=KEY, sonos_secret=SECRET)
    assert code == 303 and to.startswith("https://api.sonos.com/login/v3/oauth?")
    q = so.agree(to)
    assert q["redirect_uri"] == sonos.RETURN_URL and q["state"].endswith("~127.0.0.1:" + b.base.rsplit(":", 1)[1])
    return ask(b, "/sonos?" + urllib.parse.urlencode({"code": "CODE", "state": q["state"]}), auth=auth)


def turn_on(b, so):
    sign_in(b, so)
    b.post("/feeds/toggle", k="b:sonos", back="/feeds/builtin", on="1")


def test_it_starts_off_and_needs_setting_up(b):
    s = b.app.settings
    assert (s["feat_sonos"], s["sonos_id"], s["sonos_secret"], s["sonos_token"]) == (False, "", "", "")
    p = b.page("/feeds/builtin")
    assert "<b>Sonos Now Playing</b><span class=\"\">Needs signing in</span>" in p
    b.post("/feeds/toggle", k="b:sonos", back="/feeds/builtin", on="1")
    assert not s["feat_sonos"] and "Show Sonos" not in b.page("/")
    p = b.page(S)
    assert p.index("How to set up Sonos Now Playing") < p.index("Redirect URI</span>") < p.index("name=\"sonos_id\"") < p.index("name=\"sonos_secret\"")


def test_from_signing_in_to_the_panel(b, so):
    s = b.app.settings
    assert sign_in(b, so)[:2] == (303, "/feeds/builtin")
    assert s["sonos_token"] == "REFRESH" and not s["feat_sonos"] and "Show Sonos" not in b.page("/")     # off until the owner says ON
    assert "How to set up" not in b.page(S)
    b.post("/feeds/toggle", k="b:sonos", back="/feeds/builtin", on="1")
    assert "Show Sonos &ldquo;Now Playing&rdquo;" in b.page("/") and "Show Spotify" not in b.page("/") and so.asked == []
    b.post("/playing", a="show", w="sonos")
    st = b.app.playing.state()
    assert (st["track"], st["artist"], st["playing"], st["length"], st["art"]) == ("BLUE MONDAY", "NEW ORDER", True, 449.0, "https://img/track") and 82 < st["pos"] < 86
    assert b.app.sonos.wanted() and not b.app.spotify.wanted() and "Stop Sonos &ldquo;Now Playing&rdquo;" in b.page("/")
    b.post("/playing", a="how", how="30")
    assert b.app.playing.which() == "sonos" and b.app.engine.playing["mode"] == "time"       # still Sonos
    b.post("/playing", a="stop")
    assert not b.app.sonos.wanted() and "Show Sonos" in b.page("/")


def test_an_owner_with_spotify_too_has_a_button_for_each(b, so):
    turn_on(b, so)
    b.app.settings.update({"feat_feed": True, "spotify_m": True})
    for n, (t, v) in {"track": ("OTHER SONG", None), "artist": ("X", None), "playing": ("PLAYING", 1), "progress": ("", None), "art": ("--", None)}.items():
        b.app.feed.pieces["m:spotify." + n] = {"id": "spotify." + n, "key": "m:spotify." + n, "src": "m", "text": t, "value": v, "max": None, "ts": time.time(), "stale_after_s": 120}
    p = b.page("/")
    assert "Show Spotify" in p and "Show Sonos" in p
    b.post("/playing", a="show", w="sonos")
    assert b.app.playing.state()["track"] == "BLUE MONDAY"
    p = b.page("/")
    assert "Stop Sonos" in p and "Show Spotify" in p and "Show Sonos" not in p
    b.post("/playing", a="show", w="spotify")                      # one press swaps straight over, and back
    p = b.page("/")
    assert b.app.playing.state()["track"] == "OTHER SONG" and "Stop Spotify" in p and "Show Sonos" in p and "Show Spotify" not in p and not b.app.sonos.wanted()
    n = len(so.asked)
    b.post("/playing", a="show", w="sonos")
    assert b.app.playing.state()["track"] == "BLUE MONDAY" and "Stop Sonos" in b.page("/") and len(so.asked) > n


def test_swapping_to_spotify_asks_spotify_at_once(b, so, monkeypatch):
    """Spotify asked directly: its song is there from the first moment, also when Sonos was showing."""
    turn_on(b, so)
    b.app.settings.update({"feat_spotify": True, "spotify_id": "c" * 32, "spotify_token": "t", "spotify_at": int(time.time())})
    b.post("/playing", a="show", w="sonos")
    asked = []
    monkeypatch.setattr(b.app.spotify, "service", lambda now=None: asked.append(1))
    b.post("/playing", a="show", w="spotify")
    assert asked and b.app.spotify.wanted() and not b.app.sonos.wanted()


def test_the_two_switches_are_sonos_own(b, so):
    s = b.app.settings
    assert s["sonos_cover"] and s["sonos_bar"] and "Time bar" not in b.page(S)
    turn_on(b, so)
    p = b.page(S)
    assert "<b>Album art</b>" in p and "<b>Time bar</b>" in p and "Sign in" not in p and len(re.findall("<img class=.ex", p)) == 4
    b.post("/playing", a="show", w="sonos")
    asked = []
    b.app.playing.picture = lambda url, size: asked.append(url) or Image.new("RGB", (size, size), (9, 200, 9))
    shot = lambda: screens.PlayingScreen(b.app).frame(0)
    full = shot()
    for k in ("sonos_cover", "sonos_bar"):
        b.post("/feeds/toggle", k="o:" + k, back=S, on="0")
        assert s[k] is False and s["spotify" + k[5:]] is True      # Spotify's stay as they are
    del asked[:]
    assert shot().tobytes() != full.tobytes() and not asked and shot().getpixel((0, 0)) == (0, 0, 0)
    b.app.engine.playing["which"] = "spotify"
    s.update({"feat_spotify": True, "spotify_id": "c" * 32, "spotify_token": "t", "spotify_at": int(time.time())})
    b.app.spotify.now = dict(b.app.sonos.now)
    assert shot().getpixel((0, 0)) == (9, 200, 9)


def test_only_the_owner_can_sign_in(b, so):
    s = b.app.settings
    assert "too old" in ask(b, "/sonos?code=CODE&state=x~127.0.0.1", auth=False)[2]
    assert ask(b, S, auth=False, sonos_id=KEY, sonos_secret=SECRET)[0] == 401
    _, to, _ = ask(b, S, sonos_id=KEY, sonos_secret=SECRET)
    q = so.agree(to)
    assert "too old" in ask(b, "/sonos?code=CODE&state=guess~127.0.0.1", auth=False)[2] and not s["sonos_token"]
    path = "/sonos?" + urllib.parse.urlencode({"code": "CODE", "state": q["state"]})
    code, _, body = ask(b, path, auth=False)                       # an iPhone may come back in another browser
    assert code == 200 and "You are signed in" in body and "<nav>" not in body and s["sonos_token"]
    assert "too old" in ask(b, path, auth=False)[2]


def test_mistakes(b, so):
    for f, words in (({"sonos_id": " ", "sonos_secret": SECRET}, "Type the Key"), ({"sonos_id": "<b>x</b>", "sonos_secret": SECRET}, "That is not a Sonos Key"),
                     ({"sonos_id": KEY, "sonos_secret": " "}, "Type the Secret"), ({"sonos_id": KEY, "sonos_secret": "no"}, "That is not a Sonos Secret")):
        code, _, body = ask(b, S, **f)
        assert code == 200 and words in body and "<b>x</b>" not in body
    assert 'value="%s"' % KEY in b.page(S)
    wrong = "f" * 36
    _, to, _ = ask(b, S, sonos_id=KEY, sonos_secret=wrong)
    q = so.agree(to)
    p = ask(b, "/sonos?" + urllib.parse.urlencode({"code": "CODE", "state": q["state"]}))[2]
    assert "Check the Key and the Secret" in p and wrong not in p and not b.app.settings["sonos_token"]
    _, to, _ = ask(b, S, sonos_id=KEY, sonos_secret=SECRET)
    p = ask(b, "/sonos?" + urllib.parse.urlencode({"error": "access_denied", "state": so.agree(to)["state"]}))[2]
    assert "You did not agree on Sonos" in p
    assert ask(b, S, sonos_id=KEY, sonos_secret="")[0] == 303          # the Secret already typed is still good


def test_disconnect_leaves_nothing(b, so):
    assert "Disconnect" not in b.page(S)
    turn_on(b, so)
    assert "Disconnect Sonos?" in b.page(S)
    b.post(S, a="out")
    s, kept = b.app.settings, open(b.app.settings.path).read()
    assert not s["feat_sonos"] and not any(x in kept for x in (KEY, SECRET, "REFRESH"))
    p = b.page(S)
    assert "How to set up Sonos Now Playing" in p and "Disconnect" not in p and KEY not in p


def test_sonos_ends_the_sign_in(b, so):
    turn_on(b, so)
    so.dead, b.app.sonos._access = True, ""
    b.post("/playing", a="show", w="sonos")
    assert not b.app.settings["sonos_token"] and not b.app.engine.playing and "Sign in again<" in b.page("/feeds/builtin")
    p = b.page(S)
    assert SECRET not in p and KEY not in p and "Sign in again</button>" in p and "How to set up" not in p and "Time bar" in p
    so.dead = False
    _, to, _ = ask(b, S, x="")                                     # one press: the Key and the Secret are still there
    ask(b, "/sonos?" + urllib.parse.urlencode({"code": "CODE", "state": so.agree(to)["state"]}))
    assert "Show Sonos" in b.page("/")                             # it was on, so it is on again


def test_the_speakers_change(b, so):
    turn_on(b, so)
    t = b.app.sonos
    t.read()
    assert t.now["track"] == "BLUE MONDAY" and len(so.asked) == 4
    t.read()
    assert len(so.asked) == 6                                      # only that group from now on
    so.groups = {"RINCON_1:2": [ON, MUSIC, 1000]}                  # grouped another way: the old group is gone
    t.read()
    assert t.now["playing"] and t._group == "RINCON_1:2"
    so.groups["RINCON_1:2"][0] = PAUSED
    t.read()
    assert (t.now["playing"], t.now["paused"], t.now["track"]) == (False, True, "BLUE MONDAY")
    other = {"currentItem": {"track": {"name": "True Faith", "artist": {"name": "New Order"}}}}
    so.groups["RINCON_2:1"] = [ON, other, 5]                       # another room starts
    t.read()
    assert t.now["track"] == "TRUE FAITH"
    so.groups = {"RINCON_3:1": [ON, TV, 0], "RINCON_2:1": [IDLE, other, 0]}      # the television is not music
    t.read()
    assert t.now["track"] == "" and not t.now["playing"]
    so.groups = {}
    t.read()
    assert not t.now["playing"]


def test_radio_and_odd_answers(b, so):
    radio = {"container": {"name": "Absolute 80s", "type": "station", "imageUrl": "http://192.168.1.9/x"}, "streamInfo": "OMD - Enola Gay"}
    assert sonos.song(radio) == {"track": "OMD - ENOLA GAY", "artist": "ABSOLUTE 80S", "length": None, "art": ""}
    assert sonos.song({"container": {"name": "Absolute 80s"}})["track"] == "ABSOLUTE 80S"
    turn_on(b, so)
    for d in ({}, [1], {"currentItem": None, "container": 5}, {"currentItem": {"track": {"name": None, "artist": "x", "durationMillis": "y"}}}, {"currentItem": {"track": {"name": "A", "artist": None}}}):
        so.groups["RINCON_1:1"][1] = d
        b.app.sonos.read()
        b.app.playing.state()
        assert b.app.sonos.pieces()["playing"]["value"] in (0, 1)


def test_how_often_sonos_is_asked(b, so):
    turn_on(b, so)
    t, now = b.app.sonos, time.time()
    t.service(now)
    n = len(so.asked)
    t.service(now + sonos.EVERY_S - 1)
    assert len(so.asked) == n
    t.service(now + sonos.EVERY_S + 1)
    assert len(so.asked) == n + 2
    assert 2 * 86400 / sonos.EVERY_S < 0.7 * 20000 and 4 * 86400 / sonos.IDLE_S < 0.7 * 20000       # Sonos's limit for one day
    so.groups["RINCON_1:1"][2] = 446000                            # three seconds to go
    t.service(now + 40)
    assert 43 < t._next - now < 45
    so.status, so.headers = 429, {"Retry-After": "600"}
    t.service(now + 60)
    n = len(so.asked)
    t.service(time.time() + 500)
    assert len(so.asked) == n and t.error == "Sonos asked the board to wait" and t.error in b.page("/feeds/builtin")
    so.status, so.headers, t._rest, t._next = 500, {}, 0, 0
    t.service()
    assert t.error == "Sonos is not working at the moment"


def test_a_new_access_token(b, so):
    turn_on(b, so)
    t = b.app.sonos
    t._access_until = 0
    t.read()
    so.access = "another"
    t.read()
    assert so.n == 3 and t.now["playing"]


def test_the_sign_in_is_never_shown(b, so):
    turn_on(b, so)
    b.app.settings.update({"sonos_token": "SECRET-TOKEN"})
    b.app.log.add("SECRET-TOKEN " + SECRET)
    for t in (b.page(S), b.page("/diag/export"), b.page("/diag/report"), diagnostics.export_settings(b.app), diagnostics.export_settings(b.app, email=True)):
        assert "SECRET-TOKEN" not in t and SECRET not in t


def test_the_return_page():
    root = os.path.join(os.path.dirname(__file__), "..", "docs")
    mine, spot = (open(os.path.join(root, n, "index.html")).read() for n in ("sonos", "spotify"))
    script = lambda t: t[t.index("<script>"):].replace("/sonos?", "/spotify?")
    assert "'/sonos?'" in mine and script(mine) == script(spot)     # the same checks: only ever to a home address
