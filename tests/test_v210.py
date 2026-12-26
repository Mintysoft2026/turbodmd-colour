"""2.10.0: stock market and live football, Home Assistant read with an access token, one switch for the
built-in feeds, Mini clock setup, files checked before they are added, and a Firmware update page that
checks by itself. Tried on a brand-new board and on a board carrying the settings file that the
published 2.9.1 wrote (tests/data/settings-saved-by-2.9.1.json)."""
import calendar
import http.server
import io
import json
import os
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import pytest
from PIL import Image

from rpi2dmd_plus import VERSION, football, ha, live, order, screens, stocks, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.settings import Settings
from rpi2dmd_plus.web.server import WebServer
from test_v26 import free_port
from test_v28 import Board

ROOT = os.path.dirname(os.path.dirname(__file__))
SAVED_BY_2_9_1 = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.9.1.json")
TOKEN = "good.token-123"


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.9.1"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif" / "Arcade").mkdir(parents=True)
    Image.new("RGB", (8, 8), (200, 0, 0)).save(str(d / "media" / "gif" / "Arcade" / "A.gif"))
    if request.param:
        shutil.copy(SAVED_BY_2_9_1, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    app.library.scan()
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.15)
    return Board(app, "http://127.0.0.1:%d" % port, request.param)


# ---------------- the upgrade ----------------
def test_the_upgrade(b):
    s = b.app.settings
    snap = s.snapshot()
    assert s["schema"] == 10 and s["builtin_on"] is True and s["ha_linked"] is False and s["ha_on"] == []
    assert not [k for k in snap if k.startswith("trains_") or k in ("feat_trains", "info_colours", "football_team")]
    if not b.up:
        assert s["use_ha"] is False and s["feat_mqtt"] is False and s["mqtt_host"] == ""
        return
    old = json.load(open(SAVED_BY_2_9_1))
    assert old["feat_trains"] and old["info_colours"] == "red"
    changed = {k for k in old if k in snap and snap[k] != old[k]}
    assert changed <= {"schema", "written_by", "football_comps"}, changed
    assert s["football_teams"] == "LIV" and s["football_only"] is True and s["football_comps"] == [] and s["football_key"] == "old-football-key"
    assert s["feat_feed"] and s["feat_mqtt"] and s["mqtt_host"] == "192.168.1.103" and s["mqtt_password"] == "old-mqtt-pass"
    assert "Not linked yet" in b.page("/feeds")
    again = Settings(s.path)
    assert {k: v for k, v in again.snapshot().items()} == s.snapshot()                  # and nothing more after a restart
    assert os.path.exists(os.path.join(os.path.dirname(s.path), "settings.before-schema-10.json"))


# ---------------- built-in feeds ----------------
def test_one_switch_for_the_built_in_feeds(b):
    s = b.app.settings
    s.update({"feat_news": True, "feat_weather": False, "feat_football": False, "feat_countdown": False})
    b.app.live.data["news"] = ["HEADLINE"]
    assert b.app.info_available("news")
    b.post("/feeds/toggle", k="builtin", back="/feeds/builtin")
    assert s["builtin_on"] is False and s["feat_news"] is True and not b.app.info_available("news")
    body = b.page("/feeds/builtin")
    assert body.count("srow sup") == 5 and "Switched off" in b.page("/feeds")
    b.post("/feeds/toggle", k="b:news", back="/feeds/builtin")                            # greyed: nothing happens
    assert s["feat_news"] is True
    b.post("/feeds/toggle", k="builtin", back="/feeds/builtin")
    assert b.app.info_available("news")
    names = [n for n in ("Weather", "News", "Stock market", "Football", "Countdown") if "<b>%s</b>" % n in b.page("/feeds/builtin")]
    assert len(names) == 5 and "train" not in b.page("/feeds/builtin").lower()


def yahoo(level, prev, opened, closed):
    return {"chart": {"result": [{"meta": {"regularMarketPrice": level, "chartPreviousClose": prev,
                                              "currentTradingPeriod": {"regular": {"start": opened, "end": closed}}}}]}}


def test_stock_market(b, monkeypatch):
    s, L = b.app.settings, b.app.live
    now = time.time()
    asked, answer = [], {}
    monkeypatch.setattr(stocks, "PAUSE_S", 0)

    def get(url, headers=None, timeout=12, redirect=True):
        code = urllib.parse.unquote(url.split("/chart/")[1].split("?")[0])
        asked.append(code)
        assert "Mozilla" in headers["User-Agent"] and redirect is False
        r = answer.get(code, yahoo(9500.4, 9462.3, now - 3600, now + 3600))
        if isinstance(r, Exception):
            raise r
        return json.dumps(r).encode()
    monkeypatch.setattr(live, "http_get", get)
    b.post("/feeds/set?f=stocks", index0="^FTSE", index1="^GSPC", index2="", index3="^FTSE", stocks_shares="vod.l; <x>, aapl")
    assert s["stocks_indices"] == ["^FTSE", "^GSPC"] and s["stocks_shares"] == "VOD.L, X"
    b.post("/feeds/set?f=stocks", index0="^FTSE", index1="^GSPC", index2="", index3="", stocks_shares="VOD.L")
    b.post("/feeds/toggle", k="b:stocks", back="/feeds/builtin")
    assert L.feature("stocks") and L.poll("stocks", now) and asked == ["^FTSE", "^GSPC", "VOD.L"]
    assert L.stock_lines(now)[0] == ("FTSE", "9500 +0.4%", 1, False)
    assert L.next["stocks"] == pytest.approx(now + 900)                                   # the market is open
    assert screens.StocksScreen(b.app, "stocks", 5000).frame(1500).getbbox()
    # one share the service does not know: the others still show, and the row names it
    answer["VOD.L"] = urllib.error.HTTPError("u", 404, "no", {}, None)
    L.poll("stocks", now + 1000)
    assert L.err["stocks"].startswith("ok") and "VOD.L not found" in b.page("/feeds/builtin") and len(L.stock_lines()) == 3
    # everything fails: the last levels stay, dimmer after half an hour, gone after a day
    for c in ("^FTSE", "^GSPC", "VOD.L"):
        answer[c] = OSError("down")
    L.poll("stocks", now + 2000)
    assert "Not available" in b.page("/feeds/builtin")
    t = time.time()
    assert [x[3] for x in L.stock_lines(t + 60)][:1] == [False] and [x[3] for x in L.stock_lines(t + 1900)][:1] == [True]
    assert L.stock_lines(t + 25 * 3600) == []
    assert L.available("stocks") is True
    for q in L.data["stocks"].values():
        q["bad"] = t - 25 * 3600
    assert L.available("stocks") is False
    assert '<span class="st-bad">Not available</span>' in b.page("/feeds/builtin")
    for i in range(4):
        L.poll("stocks", now + 3000 + i * 1000)
    assert L.next["stocks"] == pytest.approx(now + 6000 + stocks.SLOW_S)                  # no answer for four rounds: 6 hours
    # told to wait: the rest of the round is left out, and half an hour's rest
    answer["^FTSE"] = urllib.error.HTTPError("u", 429, "slow", {}, None)
    asked.clear()
    L.poll("stocks", now + 9000)
    assert asked == ["^FTSE"] and L.next["stocks"] == pytest.approx(now + 9000 + stocks.REFUSED_S)


def test_a_closed_market_is_left_alone_until_it_opens():
    fri = calendar.timegm((2026, 12, 18, 8, 0, 0))                                        # a Friday
    q = [{"level": 1.0, "open": fri, "close": fri + 8.5 * 3600}]
    assert stocks.next_ask(q, fri + 3600) == fri + 3600 + 900
    assert stocks.next_ask(q, fri + 9 * 3600) == fri + 3 * 86400 + 60                     # Monday's opening
    assert stocks.parse(yahoo(100, None, 1, 2))["pct"] is None
    with pytest.raises(Exception):
        stocks.parse({"chart": {"result": None, "error": {}}})


def fd(i, h, a, hs, as_, status, ko, comp="PL"):
    return {"id": i, "status": status, "utcDate": time.strftime("%Y-%m-%dT%H:%M:00Z", time.gmtime(ko)), "competition": {"code": comp},
            "homeTeam": {"id": i * 10, "tla": h, "name": h}, "awayTeam": {"id": i * 10 + 1, "tla": a, "name": a},
            "score": {"fullTime": {"home": hs, "away": as_}}}


def test_live_football_and_the_goal_screen(b, monkeypatch):
    s, L, e = b.app.settings, b.app.live, b.app.engine
    b.post("/feeds/set?f=football", football_key="KEY1", comp0="PL", comp1="CL", comp2="PL", football_teams="ars liv", football_goals="1")
    assert s["football_comps"] == ["PL", "CL"] and s["football_teams"] == "ARS, LIV" and s["football_only"] is False and s["football_goals"] is True
    s.update({"feat_football": True})
    now = time.time()
    reply = {"matches": [fd(1, "ARS", "CHE", 0, 0, "IN_PLAY", now - 1800), fd(2, "EVE", "NEW", 1, 0, "PAUSED", now - 3000)]}
    urls = []

    def get(url, headers=None, **k):
        urls.append(url)
        assert headers == {"X-Auth-Token": "KEY1"}
        return json.dumps(reply).encode()
    monkeypatch.setattr(live, "http_get", get)
    assert L.poll("football", now) and "competitions=PL%2CCL" in urls[0] and "KEY1" not in urls[0]
    assert L.football_lines()[0] == ("ARS 0-0 CHE", "", "live") and L.football_lines()[1][1] == "HT"
    assert L.next["football"] == pytest.approx(now + 100) and not e.goals
    reply["matches"][0]["score"]["fullTime"]["home"] = 1
    L.poll("football", now + 100)
    assert len(e.goals) == 1 and e.goals[0].frame(0).getbbox()
    e.goals.clear()
    b.app.engine.show_message([[1] * 15 for _ in range(3)])                                # a message sent by hand is never interrupted
    reply["matches"][0]["score"]["fullTime"]["home"] = 2
    L.poll("football", now + 200)
    assert not e.goals
    e.exit_note()
    s.update({"football_only": True, "football_teams": "EVE"})
    reply["matches"][0]["score"]["fullTime"]["home"] = 3
    L.poll("football", now + 300)
    assert not e.goals and [x[0] for x in L.football_lines()] == ["EVE 1-0 NEW"]           # not one of the owner's teams


def test_football_list_stays_short():
    now = time.mktime((2026, 12, 26, 12, 0, 0, 0, 0, -1))
    m = [{"id": i, "ko": now + 3600, "state": "up", "h": "AAA", "a": "BBB", "hid": "1", "aid": "2", "hs": 0, "as": 0, "hr": 0, "ar": 0} for i in range(30)]
    m[29]["h"] = "LIV"
    assert len(football.lines(m, ["LIV"], now)) == 9 and football.lines(m, ["LIV"], now)[0][0] == "LIV V BBB"
    old = [dict(m[0], ko=now - 3 * 86400, state="live")]                                       # the scores have not been read for days
    assert football.lines(old, [], now) == []


def test_football_only_asks_when_it_matters():
    day = time.mktime((2026, 12, 19, 12, 0, 0, 0, 0, -1))
    up = lambda ko: {"id": 1, "state": "up", "ko": ko}
    assert football.next_ask([], day) == time.mktime((2026, 12, 20, 10, 0, 0, 0, 0, -1))
    assert football.next_ask([up(day + 7200)], day) == day + 7200 - 900                    # a quarter of an hour before
    assert football.next_ask([up(day + 600)], day) == day + 660                            # and a minute after
    assert football.next_ask([up(day - 60)], day) == day + 100                             # should have started
    assert football.next_ask([up(day - 4 * 3600)], day) > day + 3600                       # never did


# ---------------- Home Assistant ----------------
STATES = [
    ("sensor.solar", "2.413", {"friendly_name": "Solar power", "unit_of_measurement": "kW", "device_class": "power"}),
    ("sensor.grid", "6.1", {"friendly_name": "Grid import today", "unit_of_measurement": "kWh", "device_class": "energy"}),
    ("binary_sensor.front", "on", {"friendly_name": "Front door", "device_class": "door"}),
    ("sensor.hall", "19.46", {"friendly_name": "Hall <b>temp</b>", "unit_of_measurement": "\u00b0C", "device_class": "temperature"}),
    ("automation.secret", "on", {"friendly_name": "Not a reading"}),
    ("media_player.spotify_owner", "playing", {"friendly_name": "Spotify", "media_title": "A Song", "media_artist": "A Band",
                                                "media_duration": 200, "media_position": 20, "entity_picture": "/api/media_player_proxy/x?token=1"}),
]


@pytest.fixture
def fake():
    class F:
        asked, states, up = [], {e: {"entity_id": e, "state": s, "attributes": a} for e, s, a in STATES}, True

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            F.asked.append(self.path)
            if self.headers.get("Authorization") != "Bearer " + TOKEN:
                code, d = 401, {}
            elif not F.up:
                code, d = 502, {}
            elif self.path == "/api/":
                code, d = 200, {"message": "API running."}
            elif self.path == "/api/states":
                code, d = 200, list(F.states.values())
            else:
                d = F.states.get(self.path.rsplit("/", 1)[1])
                code = 200 if d else 404
            body = json.dumps(d).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    F.url = "http://127.0.0.1:%d" % srv.server_port
    yield F
    srv.shutdown()


def linked(b, fake):
    b.app.settings.update({"use_ha": True})
    return b.post("/feeds/source?src=h", ha_url=fake.url, ha_token=TOKEN)


def test_linking_home_assistant(b, fake):
    s = b.app.settings
    s.update({"use_ha": False})
    body = b.page("/feeds/source?src=h")
    assert "Use Home Assistant" in body and "ha_token" not in body
    b.post("/feeds/toggle", k="ha", back="/feeds/source?src=h")
    body = b.page("/feeds/source?src=h")
    assert s["use_ha"] and "How to get an access token" in body and ">Link</button>" in body and "homeassistant.local:8123" in body
    _, body, _ = b.post("/feeds/source?src=h", ha_url=fake.url, ha_token="wrong")
    assert "refused the access token" in body and 'value="wrong"' in body and not s["ha_linked"]
    _, body, _ = b.post("/feeds/source?src=h", ha_url="127.0.0.1:%d" % free_port(), ha_token=TOKEN)
    assert "reach Home Assistant" in body and not s["ha_linked"]
    _, body, _ = linked(b, fake)
    assert s["ha_linked"] and s["ha_url"] == fake.url and s["ha_token"] == TOKEN
    for name in ("Temperatures", "Energy", "Doors", "Connection information"):
        assert name in body, name
    assert "Not a reading" not in body and TOKEN not in body and "0 of 2 shown" in body
    assert not [p for p in b.app.feed.shown() if p["src"] == "h"]                          # everything starts off
    for p in ("/diag.txt", "/config.txt", "/feeds/connection?src=h", "/diag/readout"):
        assert TOKEN not in b.page(p), p


def test_home_assistant_readings_on_off_and_bin(b, fake):
    s, f = b.app.settings, b.app.feed
    linked(b, fake)
    s.update({"feat_feed": False, "order": [["clock", 45]]})
    # a group with nothing chosen leads to its own page
    _, _, url = b.post("/feeds/toggle", k="g:h:energy", back="/feeds/source?src=h")
    assert "/feeds/readings?src=h&g=" in url
    b.post("/feeds/toggle", k="i:h:sensor.solar", back="/feeds/readings?src=h&g=energy")
    assert [(p["label"], p["text"]) for p in f.shown()] == [("SOLAR POWER", "2.4 KW")]
    assert s["order"] == [["clock", 45], ["ha", 45]]                                        # it takes its turn on the panel
    fake.states["sensor.solar"]["state"] = "3.1"
    b.app.ha.read_values()
    assert f.shown()[0]["text"] == "3.1 KW" and fake.asked[-1] == "/api/states/sensor.solar"
    b.post("/feeds/toggle", k="g:h:energy", back="/feeds/source?src=h")
    assert f.shown() == [] and s["ha_on"] == ["sensor.solar"]
    b.post("/feeds/toggle", k="g:h:energy", back="/feeds/source?src=h")
    assert len(f.shown()) == 1
    b.post("/feeds/reading?i=sensor.solar", name="sun power")
    assert f.shown()[0]["label"] == "SUN POWER"
    b.app.ha.read_list()
    assert f.shown()[0]["label"] == "SUN POWER" and "<b>temp</b>" not in b.page("/feeds/readings?src=h&g=temperature")
    # the bin, and bringing things back
    b.post("/feeds/remove", k="i:h:sensor.solar", back="/feeds/readings?src=h&g=energy")
    b.post("/feeds/remove", k="g:h:doors", back="/feeds/source?src=h")
    b.app.ha.read_list()
    body = b.page("/feeds/source?src=h")
    assert "Doors" not in body and "0 of 1 shown" in body and s["ha_on"] == [] and f.shown() == []
    assert "Bring back removed feeds (2)" in b.page("/feeds/connection?src=h")
    b.post("/feeds/connection?src=h", a="restore")
    b.app.ha.read_list()
    assert "Doors" in b.page("/feeds/source?src=h") and "Bring back" not in b.page("/feeds/connection?src=h")


def test_home_assistant_shares_the_24_squares(b, fake):
    s, f = b.app.settings, b.app.feed
    for i in range(30):
        fake.states["sensor.r%02d" % i] = {"entity_id": "sensor.r%02d" % i, "state": str(i), "attributes": {"friendly_name": "R%02d" % i, "device_class": "power"}}
    linked(b, fake)
    s.update({"feat_feed": False, "ha_on": ["sensor.r%02d" % i for i in range(24)]})
    _, body, url = b.post("/feeds/toggle", k="i:h:sensor.r25", back="/feeds/readings?src=h&g=energy")
    assert "full=1" in url and "No more space" in body and len(f.shown()) == 24
    body = b.page("/feeds/readings?src=h&g=energy")
    assert 'type=search' in body and "Page 1 of 8" in body
    body = b.page("/feeds/readings?src=h&g=energy&q=grid")
    assert "Grid import today" in body and "<b>R00</b>" not in body


def test_home_assistant_goes_away_and_comes_back(b, fake):
    s, h = b.app.settings, b.app.ha
    linked(b, fake)
    s.update({"feat_feed": False, "ha_on": ["sensor.hall"]})
    fake.up = False
    h._values_at = 0
    h.service()
    assert not h.connected and "Not connected" in b.page("/feeds") and [p["text"] for p in b.app.feed.shown()] == ["19.5C"]
    p = b.app.feed.shown()[0]
    assert b.app.feed.stale(p, p["ts"] + ha.STALE_S + 1)                                    # shown dimmer after five minutes
    fake.up = True
    h.service(time.time() + ha.VALUES_S + 1)
    assert h.connected and "Linked" in b.page("/feeds")
    b.post("/feeds/connection?src=h", ha_url=fake.url, ha_token__clear="1")
    assert s["ha_token"] == "" and not s["ha_linked"] and "How to get an access token" in b.page("/feeds/source?src=h")
    h.service()
    assert b.app.feed.count("h") == 0


def test_spotify_from_home_assistant(b, fake):
    linked(b, fake)
    b.app.ha.read_music()
    st = b.app.playing.state()
    assert st["track"] == "A SONG" and st["artist"] == "A BAND" and st["playing"] and st["length"] == 200
    assert st["art"] == fake.url + "/api/media_player_proxy/x?token=1"
    b.app.settings.update({"use_ha": False})
    assert not b.app.playing.available()


def test_the_token_is_never_sent_after_a_redirect(b, fake):
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(302)
            self.send_header("Location", fake.url + "/api/")
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    assert b.app.ha.link("http://127.0.0.1:%d" % srv.server_port, TOKEN) != "" and seen and not fake.asked
    srv.shutdown()


# ---------------- adding files ----------------
def gif(n=3, size=(32, 8)):
    fr = [Image.effect_noise(size, 60 + i) for i in range(n)]
    o = io.BytesIO()
    fr[0].save(o, "GIF", save_all=True, append_images=fr[1:], duration=50)
    return o.getvalue()


def put(b, folder, name, data):
    import base64
    r = urllib.request.Request(b.base + "/files/upload?" + urllib.parse.urlencode({"dir": folder, "name": name}), data=data, method="PUT")
    r.add_header("Authorization", "Basic " + base64.b64encode(("admin:" + b.pw).encode()).decode())
    try:
        with urllib.request.urlopen(r) as x:
            return x.status, json.load(x)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_only_good_animations_are_added(b):
    media, good, png = b.app.media_dir, gif(), io.BytesIO()
    Image.new("RGB", (4, 4)).save(png, "PNG")
    assert put(b, "gif/New one", "good.gif", good)[1]["added"] == 1 and b.app.library.find("good")
    for name, data, why in (("bad.gif", good[:len(good) // 2], "damaged"), ("pic.gif", png.getvalue(), "not a GIF"),
                            ("film.mp4", b"0" * 50, "a video"), ("photo.png", png.getvalue(), "Use GIF"), ("a.ttf", b"xx", "Use Add fonts"),
                            ("notes.txt", b"hello", "not an animation"), ("z.zip", b"PKrubbish", "ZIP file is damaged")):
        code, d = put(b, "gif/New one", name, data)
        assert code == 200 and d["added"] == 0 and why in d["refused"][0]["why"], (name, d)
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("Pack/one.gif", good)
        f.writestr("Pack/two.gif", good[:60])
        f.writestr("../../evil.gif", good)
        f.writestr("__MACOSX/._one.gif", b"x")
    d = put(b, "gif/Zip", "pack.zip", z.getvalue())[1]
    assert d["added"] == 1 and [r["name"] for r in d["refused"]] == ["two.gif"]
    for folder in ("gif/../..", "", "gif", "Config", "gif/a/b", "/etc", "fonts/.."):
        assert put(b, folder, "good.gif", good)[0] == 400, folder
    left = [f for r, _d, fs in os.walk(os.path.dirname(media)) for f in fs if f.startswith(".upload") or f == "evil.gif" or f.endswith(".part")]
    assert left == [] and sorted(os.listdir(os.path.join(media, "gif", "New one"))) == ["good.gif"]


def test_only_good_fonts_are_added(b):
    from rpi2dmd_plus import fonts
    ttf = open(os.path.join(fonts.BUILTIN_DIR, "Silkscreen-Regular.ttf"), "rb").read()
    assert put(b, "fonts", "Mine.ttf", ttf)[1]["added"] == 1 and "<b>Mine</b>" in b.page("/files/fonts") + b.page("/files/fonts?p=1")
    for name, data, why in (("half.ttf", ttf[:300], "damaged"), ("fake.otf", b"hello there", "not a font file"), ("web.woff2", b"wOF2", "another kind"),
                            ("a.gif", gif(), "Use Add animations")):
        d = put(b, "fonts", name, data)[1]
        assert d["added"] == 0 and why in d["refused"][0]["why"], (name, d)
    assert not [f for f in os.listdir(os.path.join(b.app.media_dir, "fonts")) if f != "Mine.ttf"]


# ---------------- Firmware update ----------------
def test_the_page_checks_by_itself(b, monkeypatch):
    u, n = b.app.updater, []
    monkeypatch.setattr(u, "check", lambda: (n.append(1), setattr(u, "latest", {"version": VERSION, "package": "x"})))
    body = b.page("/updates")
    assert "Checking for updates... please wait" in body and "setInterval(ask,30000)" in body and "Check for updates<" not in body and n == []
    assert json.loads(b.page("/api/firmware"))["available"] == ""
    b.page("/api/firmware")
    assert n == [1]                                                                         # two phones, one check
    assert b.get("/api/firmware", auth=False)[0] == 401


def test_the_board_list_shows_home_assistant(b, fake):
    s, u = b.app.settings, b.app.updater
    u.checkin_at = 5
    linked(b, fake)
    assert u.checkin_at == 0 and b.app.ha.on()                                              # told at the next look, not a day later
    js = open(os.path.join(ROOT, "service", "checkin", "worker.js")).read()
    assert "<th>Home Assistant</th>" in js and "d.ha === true" in js


def test_saved_passwords_show_as_five_asterisks(b, fake):
    b.app.settings.update({"openweather_key": "OWK-1", "football_key": "FBK-1", "mqtt_password": "MQP-1", "feat_feed": True})
    linked(b, fake)
    for p, name in (("/feeds/set?f=weather", "openweather_key"), ("/feeds/set?f=football", "football_key"),
                    ("/feeds/connection?src=m", "mqtt_password"), ("/feeds/connection?src=h", "ha_token")):
        body = b.page(p)
        assert 'placeholder="*****"' in body and 'name="%s__clear"' % name in body and "leave blank" not in body, p
        assert b.app.settings[name] not in body
    b.post("/feeds/connection?src=m", mqtt_host="10.0.0.1", mqtt_port="1883", mqtt_user="u", mqtt_password="")
    assert b.app.settings["mqtt_password"] == "MQP-1"
    b.post("/feeds/connection?src=m", mqtt_host="10.0.0.1", mqtt_port="1883", mqtt_user="u", mqtt_password__clear="1")
    assert b.app.settings["mqtt_password"] == ""


def test_the_ha_step_joins_the_order_once():
    assert order.with_ha([["clock", 45], ["ha", 20]]) == [["clock", 45], ["ha", 20]]
    full = [["clock", 45], ["anim", 45]] * 4
    assert order.with_ha(full) == full
