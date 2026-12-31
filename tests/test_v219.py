"""2.19.0: Spotify asked directly, each owner with a Spotify app of their own. A stand-in for Spotify checks the
sign-in as the real one does (address, secret, one go per code). Tried on a brand-new board and on a board carrying the
settings file that the published 2.18.0 wrote."""
import re
import base64
import html
import io
import hashlib
import json
import os
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

from rpi2dmd_plus import diagnostics, screens, spotify, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.settings import DEFAULTS
from rpi2dmd_plus.web.server import WebServer
from test_v26 import free_port
from test_v28 import Board

SAVED = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.18.0.json")
S = "/feeds/set?f=spotify"
CID = "0123456789abcdef0123456789abcdef"
SONG = {"is_playing": True, "progress_ms": 83000, "currently_playing_type": "track", "item": {
    "name": "Blue Monday", "duration_ms": 449000, "artists": [{"name": "New Order"}, {"name": "Someone"}],
    "album": {"images": [{"url": "https://i.scdn.co/image/big", "width": 640}, {"url": "https://i.scdn.co/image/mid", "width": 300},
                         {"url": "https://i.scdn.co/image/small", "width": 64}]}}}


class FakeSpotify:
    """Spotify's two addresses, as far as the board uses them."""
    def __init__(self):
        fake = self
        self.playing, self.status, self.headers = SONG, 200, {}
        self.access = self.refresh = None
        self.n, self.asked, self.codes, self.dead = 0, 0, {}, False

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, code, d=None, headers=None):
                body = b"" if d is None else json.dumps(d).encode()
                self.send_response(code)
                for k, v in dict(headers or {}, **{"Content-Length": str(len(body))}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                f = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
                assert "client_secret" not in f and f["client_id"] == CID
                if f["grant_type"] == "authorization_code":
                    want = fake.codes.pop(f["code"], None)
                    made = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                    ok = want and want["code_challenge"] == made and want["redirect_uri"] == f["redirect_uri"]
                else:
                    ok = f["refresh_token"] == fake.refresh and not fake.dead
                if not ok:
                    return self.answer(400, {"error": "invalid_grant"})
                fake.n += 1
                fake.access, fake.refresh = "ACCESS-%d" % fake.n, "REFRESH-%d" % fake.n
                self.answer(200, {"access_token": fake.access, "refresh_token": fake.refresh, "expires_in": 3600})

            def do_GET(self):
                fake.asked += 1
                if self.headers["Authorization"] != "Bearer %s" % fake.access:
                    return self.answer(401, {})
                self.answer(fake.status, fake.playing if fake.status == 200 else None, fake.headers)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_port
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def agree(self, address):
        """The owner logs in and agrees: the address of the return page, as Spotify would open it."""
        u = urllib.parse.urlsplit(address)
        q = dict(urllib.parse.parse_qsl(u.query))
        assert q["response_type"] == "code" and q["code_challenge_method"] == "S256" and q["scope"] == "user-read-currently-playing"
        self.codes["CODE"] = q
        return q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": "CODE", "state": q["state"]}), q


@pytest.fixture
def sp(monkeypatch):
    f = FakeSpotify()
    monkeypatch.setattr(spotify, "TOKEN_URL", f.url + "/api/token")
    monkeypatch.setattr(spotify, "NOW_URL", f.url + "/now")
    yield f
    f.httpd.shutdown()


@pytest.fixture(params=["new", "upgraded"])
def b(request, tmp_path, monkeypatch, sp):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param == "upgraded":
        shutil.copy(SAVED, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    app.settings.update({"feat_feed": False, "use_ha": False})          # the owner this is for has neither
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.1)
    return Board(app, "http://127.0.0.1:%d" % port, request.param != "new")


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def ask(b, path, auth=True, **form):
    """(status, where it sends the browser, body), without going there."""
    r = urllib.request.Request(b.base + path, data=urllib.parse.urlencode(form).encode() if form else None)
    if auth:
        r.add_header("Authorization", "Basic " + base64.b64encode(("admin:" + b.pw).encode()).decode())
    try:
        with urllib.request.build_opener(_Stay()).open(r) as a:
            return a.status, "", a.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location", ""), e.read().decode()


def sign_in(b, sp, auth=True):
    code, to, _ = ask(b, S, spotify_id=CID)
    assert code == 303 and to.startswith("https://accounts.spotify.com/authorize?")
    back, q = sp.agree(to)
    assert back.startswith("https://mintysoft2026.github.io/turbodmd-colour/spotify/?") and q["state"].endswith("~127.0.0.1:" + b.base.rsplit(":", 1)[1])
    return ask(b, "/spotify?" + back.split("?", 1)[1], auth=auth)


def test_an_upgrade_only_adds_a_spotify_that_is_off(b):
    s = b.app.settings
    assert (s["feat_spotify"], s["spotify_id"], s["spotify_token"], s["spotify_at"]) == (False, "", "", 0)
    if b.up:
        old = json.load(open(SAVED))
        assert {k for k, v in old.items() if s[k] != v} <= {"written_by", "feat_feed", "use_ha", "feat_mqtt"}
    p = b.page("/feeds/builtin")
    assert "<b>Spotify Now Playing</b><span class=\"\">Needs signing in</span>" in p and p.count('class="oo na" disabled>OFF') >= 1
    assert "Now Playing" not in b.page("/")
    b.post("/feeds/toggle", k="b:spotify", back="/feeds/builtin", on="1")
    assert not s["feat_spotify"]                                    # nothing to switch on yet


def test_the_steps_are_on_the_page_until_it_is_set_up(b, sp):
    p = b.page(S)
    steps = re.sub("<[^>]+>", "", p[p.index("<b>How to set up Spotify Now Playing"):p.index("<label", p.index("<b>How to set up Spotify Now Playing"))].replace("<br>", "\n"))
    assert steps.strip() == """How to set up Spotify Now Playing
You need Spotify Premium. You only do this once.
1. Press Copy below.
2. Open developer.spotify.com/dashboard and log in.
3. Press Create app. Any name and description will do.
4. Paste into Redirect URI, tick Web API and save.
5. Copy the app's Client ID and paste it in the box below.
6. Press Sign in to Spotify."""
    assert p.index("How to set up Spotify Now Playing") < p.index("Redirect URI</span>") < p.index("spotify_id") and "class=inf" not in p
    sign_in(b, sp)
    assert "How to set up Spotify Now Playing" not in b.page(S)


def pictures(p):
    """{"ex c b": picture}: c with the album art, b with the time bar."""
    return {k: Image.open(io.BytesIO(base64.b64decode(v))).convert("RGB") for k, v in re.findall(r'<img class="([^"]+)" src="data:image/png;base64,([^"]+)"', p)}


def flick(b, k, on, back=S):
    code, to, _ = ask(b, "/feeds/toggle", k="o:" + k, back=back, on=on)
    assert (code, to) == (303, back)


def test_the_picture_and_the_two_switches(b, sp):
    """The page's picture is the panel's own drawing of a made-up song, one for each way the switches can stand."""
    p, s = b.page(S), b.app.settings
    assert list(pictures(p)) == ["ex c b"] and p.index('class="ex') < p.index("How to set up") and "Time bar" not in p
    assert s["spotify_cover"] and s["spotify_bar"]                  # both on, also after an upgrade
    sign_in(b, sp)
    p = b.page(S)
    pics = pictures(p)
    assert sorted(pics) == ["ex", "ex b", "ex c", "ex c b"] and len({i.tobytes() for i in pics.values()}) == 4
    assert "<b>Album art</b>" in p and "<b>Time bar</b>" in p
    cover, asked = pics["ex c b"].crop((0, 0, 32, 32)), []
    b.app.playing.state = lambda now=None: {"track": "MIDNIGHT DRIVE", "artist": "NEON HARBOUR", "playing": True, "paused": False, "length": 222.0, "pos": 98.0, "art": "x"}
    b.app.playing.picture = lambda url, size: asked.append(url) or cover
    for c in (True, False):
        for t in (True, False):
            for k, want in (("spotify_cover", c), ("spotify_bar", t)):
                flick(b, k, "1" if want else "0")
                flick(b, k, "1" if want else "0")                   # pressed twice, it stays as asked
                assert s[k] is want and json.load(open(s.path))[k] is want
            del asked[:]
            img = screens.PlayingScreen(b.app).frame(0)
            assert img.tobytes() == pics["ex" + " c" * c + " b" * t].tobytes() and bool(asked) is c      # no album art: none is fetched
            if not t:
                box = img.crop((35, 0, 128, 32)).getbbox()
                assert box[1] >= 6 and box[3] <= 25                 # the names are in the middle
    ask(b, "/feeds/toggle", k="o:admin_password", back=S, on="1")
    assert s["admin_password"] == json.load(open(s.path))["admin_password"]


def test_sign_in_again_only_when_it_is_needed(b, sp):
    sign_in(b, sp)
    s, p = b.app.settings, b.page(S)
    assert "Signed in until" in p and "Sign in" not in p and "spotify_id" not in p.replace("spotify_id=", "") and "Disconnect" in p
    s.update({"spotify_at": int(time.time()) - 170 * 86400})        # it ends soon
    p = b.page(S)
    assert "Sign in again</button>" in p and 'name="spotify_id"' not in p and "Time bar" in p
    assert ask(b, S, a="")[1].startswith(spotify.AUTH_URL)          # one press: the Client ID is known
    s.update({"spotify_at": int(time.time()) - 181 * 86400})        # it has ended
    p = b.page(S)
    assert "Sign in again</button>" in p and "every six months" in p and "Time bar" in p


def test_the_switches_when_mintyserver_sends_it(b, sp):
    s = b.app.settings
    s.update({"feat_feed": True, "mqtt_host": "broker", "spotify_m": True})
    b.app.feed.pieces["m:spotify.playing"] = {"id": "spotify.playing", "key": "m:spotify.playing", "src": "m", "group": "m:spotify", "name": "Spotify", "label": "PLAYING",
                                              "text": "PLAYING", "value": 1, "ts": time.time(), "stale_after_s": 120, "order": 1}
    F = S + "&from=m"
    assert F in html.unescape(b.page("/feeds/source?src=m"))
    p = html.unescape(b.page(F))
    assert "Mintyserver sends what is playing" in p and "Album art" in p and "Time bar" in p and "/feeds/source?src=m" in p
    assert "How to set up" not in p and "Disconnect" not in p and F + "&setup=1" in p
    flick(b, "spotify_bar", "0", F)
    assert not s["spotify_bar"]
    p = b.page(F + "&setup=1")
    assert "How to set up Spotify Now Playing" in p and "Time bar" not in p
    sign_in(b, sp)                                                  # both: the sign-in's own page, and Disconnect leads to the steps
    assert "Disconnect" in b.page(F)
    assert ask(b, F, a="out")[1] == F + "&setup=1"
    assert "from=x" not in b.page(S + "&from=x")


def test_signing_in_then_on_then_the_panel(b, sp):
    s = b.app.settings
    code, to, _ = sign_in(b, sp)
    assert (code, to) == (303, "/feeds/builtin")
    assert s["spotify_id"] == CID and s["spotify_token"] == "REFRESH-1" and abs(s["spotify_at"] - time.time()) < 5
    assert not s["feat_spotify"] and "Now Playing" not in b.page("/")      # it stays off until the owner says so
    assert "No button on Home" in b.page("/feeds/builtin")
    b.post("/feeds/toggle", k="b:spotify", back="/feeds/builtin", on="1")
    assert s["feat_spotify"] and "Show Spotify" in b.page("/") and sp.asked == 0      # and nothing is asked before it is shown
    assert not b.app.spotify.wanted()
    b.post("/playing", a="show")
    st = b.app.playing.state()
    assert sp.asked == 1 and b.app.spotify.wanted() and b.app.playing.source() == "d"
    assert (st["track"], st["artist"], st["playing"], st["length"]) == ("BLUE MONDAY", "NEW ORDER, SOMEONE", True, 449.0) and 82 < st["pos"] < 86
    assert st["art"] == "https://i.scdn.co/image/small"
    b.post("/playing", a="stop")
    assert not b.app.spotify.wanted()
    b.post("/feeds/toggle", k="b:spotify", back="/feeds/builtin", on="0")
    assert "Now Playing" not in b.page("/")


def test_the_phone_that_comes_back_need_not_be_signed_in_to_the_board(b, sp):
    code, to, body = sign_in(b, sp, auth=False)
    assert code == 200 and "You are signed in. Now switch Spotify on" in body and "<nav>" not in body
    assert b.app.spotify.signed_in()


def test_nobody_else_can_finish_a_sign_in(b, sp):
    s = b.app.settings
    assert "too old" in ask(b, "/spotify?code=CODE&state=x~127.0.0.1", auth=False)[2]      # none was started
    _, to, _ = ask(b, S, spotify_id=CID)
    back, q = sp.agree(to)
    assert "too old" in ask(b, "/spotify?code=CODE&state=guess~127.0.0.1", auth=False)[2] and not s["spotify_token"]
    assert "too old" in ask(b, "/spotify?code=CODE", auth=False)[2]
    path = "/spotify?" + back.split("?", 1)[1]
    assert ask(b, path, auth=False)[0] == 200 and s["spotify_token"]
    s.update({"spotify_token": ""})
    assert "too old" in ask(b, path, auth=False)[2] and not s["spotify_token"]            # one go only
    _, to, _ = ask(b, S, spotify_id=CID)
    b.app.spotify._try["at"] -= spotify.TRY_S + 1
    assert "too old" in ask(b, "/spotify?" + sp.agree(to)[0].split("?", 1)[1], auth=False)[2]
    assert ask(b, S, auth=False, spotify_id=CID)[0] == 401                                 # and only the owner can start one


def test_cancel_and_mistakes(b, sp):
    _, to, _ = ask(b, S, spotify_id=CID)
    state = sp.agree(to)[1]["state"]
    assert "You did not agree on Spotify&#x27;s page" in ask(b, "/spotify?" + urllib.parse.urlencode({"error": "access_denied", "state": state}))[2].replace("&#39;", "&#x27;")
    assert 'value="%s"' % CID in b.page(S)                                                 # the Client ID is still there
    for wrong in ("my app", "<b>x</b>", "a" * 200):
        code, _, body = ask(b, S, spotify_id=wrong)
        assert code == 200 and "That is not a Client ID" in body and "<b>x</b>" not in body
    b.app.spotify._try = None
    assert "Type the Client ID" in ask(b, S, spotify_id=" ")[2]


def test_a_new_access_token_each_hour_and_when_refused(b, sp):
    sign_in(b, sp)
    s, t = b.app.settings, b.app.spotify
    t.read()
    assert sp.n == 1
    t._access_until = 0
    t.read()
    assert sp.n == 2 and s["spotify_token"] == "REFRESH-2"          # the new one is kept: the old one stops working
    sp.access = "another"
    t.read()
    assert sp.n == 3 and t.now["track"] == "BLUE MONDAY"
    again = App(b.app.state_dir if hasattr(b.app, "state_dir") else os.path.dirname(s.path), b.app.media_dir, simulate=True, root="/tmp/none")
    again.spotify.read()                                            # after a restart
    assert again.spotify.now["track"] == "BLUE MONDAY"


def test_six_months(b, sp):
    sign_in(b, sp)
    s = b.app.settings
    s.update({"feat_spotify": True})
    assert "Signed in until " + spotify.day_text(s["spotify_at"] + 180 * 86400) in b.page(S)
    s.update({"spotify_at": int(time.time()) - 170 * 86400})
    assert "Sign in again by " in b.page("/feeds/builtin") and "Now Playing" in b.page("/")
    s.update({"spotify_at": int(time.time()) - 181 * 86400})
    assert "Sign in again<" in b.page("/feeds/builtin") and "Now Playing" not in b.page("/")
    p = b.page(S)
    assert "every six months" in p and 'name="spotify_id"' not in p
    assert "How to set up Spotify Now Playing" not in p                        # all done before: only the sign-in again
    sign_in(b, sp)
    assert "Now Playing" in b.page("/")                             # it was on, so it is on again


def test_spotify_ends_the_sign_in(b, sp):
    sign_in(b, sp)
    b.app.settings.update({"feat_spotify": True})
    sp.dead, b.app.spotify._access = True, ""
    b.post("/playing", a="show")
    assert not b.app.settings["spotify_token"] and not b.app.engine.playing and "Sign in again<" in b.page("/feeds/builtin")


def test_disconnect(b, sp):
    assert "Disconnect" not in b.page(S)                           # nothing to disconnect yet
    sign_in(b, sp)
    p = b.page(S)
    assert "Disconnect Spotify?" in p and "Sign out of" not in p and "id=dq hidden" in p
    b.app.settings.update({"feat_spotify": True})
    b.post(S, a="out")
    s = b.app.settings
    assert not s["spotify_token"] and not s["feat_spotify"] and "Needs signing in" in b.page("/feeds/builtin")
    assert (s["spotify_id"], s["spotify_at"]) == ("", 0) and CID not in open(s.path).read()
    p = b.page(S)
    assert CID not in p and "How to set up Spotify Now Playing" in p and "Disconnect" not in p        # as it was before it was set up
    _, to, _ = ask(b, S, spotify_id="f" * 32)                      # another account, with its own app
    assert "client_id=" + "f" * 32 in to and "show_dialog=true" in to
    b.post(S, a="out")
    s.update({"spotify_id": CID, "spotify_token": "", "spotify_at": 1})
    assert "Disconnect Spotify?" in b.page(S)                      # also when the six months are over


def test_how_often_spotify_is_asked(b, sp):
    sign_in(b, sp)
    b.app.settings.update({"feat_spotify": True})
    t = b.app.spotify
    now = time.time()
    t.service(now)
    t.service(now + 9)
    assert sp.asked == 1
    t.service(now + 10.1)
    assert sp.asked == 2
    sp.playing = dict(SONG, progress_ms=446000)                    # three seconds to go: the next song is not missed
    t.service(now + 21)
    assert 24 < t._next - now < 26
    sp.playing, sp.status = None, 204                              # nothing playing
    t.service(now + 40)
    assert t.now["playing"] is False and t._next == now + 50
    t.service(now + 40 + 200)
    assert t._next == now + 270
    sp.status, sp.headers = 429, {"Retry-After": "600"}            # and Spotify's own limit is obeyed
    t.service(now + 300)
    asked = sp.asked
    t.service(time.time() + 500)
    assert sp.asked == asked and t.error == "Spotify asked the board to wait"
    sp.status = 403
    t._next = t._rest = 0
    t.service()
    assert "Check that the account has Premium" in b.page("/feeds/builtin")


def test_stop_and_show_again_asks_again(b, sp):
    sign_in(b, sp)
    b.app.settings.update({"feat_spotify": True})
    for n in (1, 2, 3):
        b.post("/playing", a="show")
        assert sp.asked == n and b.app.playing.state()["track"] == "BLUE MONDAY"
        b.post("/playing", a="stop")
    sp.status, sp.headers = 429, {"Retry-After": "600"}
    b.post("/playing", a="show")
    b.post("/playing", a="show")
    assert sp.asked == 4                                           # told to wait: the button waits as well


def test_odd_answers(b, sp):
    sign_in(b, sp)
    t = b.app.spotify
    for d in ({}, {"item": None, "is_playing": True, "currently_playing_type": "ad"}, {"item": {"name": None, "artists": None, "album": None, "duration_ms": None}, "is_playing": True}):
        sp.playing = d
        t.read()
        b.app.settings.update({"feat_spotify": True})
        b.app.playing.state()
    sp.playing = {"is_playing": False, "progress_ms": 1000, "item": {"name": "Episode 4", "duration_ms": 60000, "show": {"name": "A Podcast", "images": []}, "images": [{"url": "http://plain", "width": 64}]}}
    t.read()
    st = b.app.playing.state()
    assert (st["track"], st["artist"], st["paused"], st["art"]) == ("EPISODE 4", "A PODCAST", True, "")
    sp.playing = [1]
    with pytest.raises(spotify.Problem):
        t.read()


def test_mintyserver_and_home_assistant_come_first(b, sp):
    sign_in(b, sp)
    b.app.settings.update({"feat_spotify": True, "feat_feed": True, "spotify_m": True})
    assert b.app.playing.source() == "d"
    p = {"id": "spotify.playing", "key": "m:spotify.playing", "src": "m", "text": "STOPPED", "value": 0, "ts": time.time(), "stale_after_s": 120}
    b.app.feed.pieces["m:spotify.playing"] = p
    assert b.app.playing.source() == "m"


def test_the_sign_in_is_never_shown(b, sp):
    sign_in(b, sp)
    b.app.settings.update({"spotify_token": "SECRET-TOKEN"})
    b.app.log.add("SECRET-TOKEN")
    for t in (b.page(S), b.page("/diag/export"), diagnostics.export_settings(b.app), diagnostics.export_settings(b.app, email=True), diagnostics.report(b.app) if hasattr(diagnostics, "report") else b.page("/diag/report")):
        assert "SECRET-TOKEN" not in t
    assert DEFAULTS["feat_spotify"] is False


def test_home_addresses_only():
    for ok in ("192.168.1.20", "10.0.0.5:8080", "172.16.3.4", "100.101.5.6", "turbodmd-colour.local", "TurboDMD.local:80"):
        assert spotify.home_address(ok) == ok.lower()
    for no in ("", None, "evil.com", "8.8.8.8", "x.local.evil.com", "a@192.168.1.2", "192.168.1.2/x", "192.168.1.2:99999999", "[::1]", "100.1.2.3"):
        assert spotify.home_address(no) == ""
