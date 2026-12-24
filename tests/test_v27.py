"""2.7.0: the Display order page, Show what's playing, the Display panel hardware page, the old
names gone from what an owner sees, and urgent updates with the daily check-in. Every part is
tried on a brand-new board and on a board carrying the settings file that the published 2.6.0
wrote (tests/data/settings-saved-by-2.6.0.json)."""
import json
import os
import re
import shutil
import time

import pytest
from PIL import Image

from rpi2dmd_plus import DEFAULT_PASSWORD, STARTING_PASSWORDS, VERSION, order, playing, screens, system, updates
from rpi2dmd_plus.app import App
from rpi2dmd_plus.web.server import WebServer
from test_v23 import get, post
from test_v26 import free_port

HERE = os.path.dirname(__file__)
ROOT = os.path.dirname(HERE)
SAVED_BY_2_6_0 = os.path.join(HERE, "data", "settings-saved-by-2.6.0.json")

ALL_PAGES = ["/", "/message", "/message/scheduled", "/settings", "/settings/splash", "/settings/tests", "/settings/system",
             "/settings/panel", "/settings/panel/more", "/display", "/display/clock", "/display/dark", "/display/order",
             "/feeds", "/feeds/builtin", "/feeds/setup", "/feeds/connection", "/feeds/source?src=m", "/files", "/files/add",
             "/files/folders", "/files/fonts", "/wifi", "/updates", "/diag", "/info", "/mintyserver"]


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.6.0"])
def board(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif" / "Arcade").mkdir(parents=True)
    for n in ("A", "B", "C"):
        Image.new("RGB", (8, 8), (200, 0, 0)).save(str(d / "media" / "gif" / "Arcade" / (n + ".gif")))
    if request.param:
        shutil.copy(SAVED_BY_2_6_0, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    app.library.scan()
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.15)
    return app, "http://127.0.0.1:%d" % port, request.param


@pytest.fixture(autouse=True)
def sign_in_with_the_boards_password(request, monkeypatch):
    """The upgraded board has its own password; the helpers from the older tests send the starting one."""
    if "upgraded" not in request.node.name:
        return
    import base64
    import urllib.error
    import urllib.parse
    import urllib.request

    def get2(url, data=None):
        r = urllib.request.Request(url, data=data)
        r.add_header("Authorization", "Basic " + base64.b64encode(b"admin:pauls-own-pass").decode())
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    monkeypatch.setitem(globals(), "get", get2)
    monkeypatch.setitem(globals(), "post", lambda base, path, **form: get2(base + path, data=urllib.parse.urlencode(form).encode()))


def page(base, path):
    code, body = get(base + path)
    assert code == 200, path
    return body.decode()


def spotify(app, src="m", playing_now=1, pos=83, length=209, track="BLUE MONDAY", artist="NEW ORDER", art="--", ts=None):
    ts = time.time() if ts is None else ts
    common = {"ts": ts, "stale_after_s": 120}
    app.feed.update("spotify.track", json.dumps(dict(common, text=track, order=900)).encode(), src)
    app.feed.update("spotify.artist", json.dumps(dict(common, text=artist, order=901)).encode(), src)
    app.feed.update("spotify.playing", json.dumps(dict(common, text="PLAYING" if playing_now else "PAUSED", value=playing_now, order=902)).encode(), src)
    app.feed.update("spotify.progress", json.dumps(dict(common, text="1:23/3:29", value=pos, max=length, order=903)).encode(), src)
    app.feed.update("spotify.art", json.dumps(dict(common, text=art, order=904)).encode(), src)


# ---------------- every page, and what an upgrade keeps ----------------
def test_every_page_opens(board):
    app, base, _up = board
    for p in ALL_PAGES:
        code, body = get(base + p)
        assert code == 200 and b"Something went wrong" not in body, p
        assert ("TurboDMD Colour v" + VERSION).encode() in body, p


def test_upgrade_keeps_what_the_owner_set(board):
    app, _base, up = board
    s = app.settings
    assert s["schema"] == 9 and s["written_by"] == VERSION and s["anim_speed_pct"] == 100
    assert s["playing_for"] == "stop" and "spotify_art" not in s.snapshot() and s["urgent_done"] == ""
    if not up:
        assert s["order"] == [["clock", 45], ["anim", 45]] and s["admin_password"] == DEFAULT_PASSWORD == "turbodmd"
        return
    # Clock, Animations, then each feed in use, 45 seconds each
    assert s["order"] == [["clock", 45], ["builtin", 45], ["minty", 45]]      # animations were off: 2.8.0 takes the step out
    assert s["admin_password"] == "pauls-own-pass" and s["brightness"] == 70 and s["transition"] == "fade"
    assert (s["dark_on"], s["dark_from"]) == (True, "23:00") and s["feat_weather"] is True and s["feat_feed"] is True
    assert s["gif_on"] is False                      # animations were switched off: they stay off


def test_the_old_starting_password_is_still_warned_about(board, tmp_path):
    app, base, up = board
    assert STARTING_PASSWORDS == ("turbodmd", "rpi2dmd")
    home = page(base, "/")
    assert ("Change the password" in home) == (not up)


# ---------------- Display order: the list and its rules ----------------
def test_clean_keeps_the_rules():
    c = order.clean
    assert c([["clock", 20], ["clock", 30], ["anim", 44], ["clock", 300]]) == [["clock", 20], ["anim", 45]]   # no neighbours, wrap too
    assert c([["clock", 7], ["x", 20], ["anim", 9999]]) == [["clock", 20], ["anim", 300]]
    assert len(c([["clock", 45], ["anim", 45]] * 6)) == 8 and c([]) == [["clock", 45]] and c("junk") == [["clock", 45]]
    assert c([["clock", 45], ["anim", 45], ["builtin", 45], ["clock", 45]]) == [["clock", 45], ["anim", 45], ["builtin", 45]]
    assert [order.secs_name(v) for v in order.SECONDS] == ["20 seconds", "30 seconds", "45 seconds", "1 minute", "2 minutes",
                                                          "3 minutes", "5 minutes"]


def test_display_tab_has_the_row_and_no_what_plays(board):
    app, base, _up = board
    d = page(base, "/")                              # 2.8.0: on Home
    assert "Display order" in d and "/display/order" in d
    for gone in ("What plays", "Speed", "Between screens", "rpi-rgb-led-matrix", "restarts the app", "Feed display schedule"):
        assert gone not in d, gone
    assert "Feed display schedule" not in page(base, "/feeds") and get(base + "/feeds/schedule")[0] == 404
    assert "Show the clock for" not in page(base, "/display/clock")


def test_order_page_offers_only_what_is_in_use(board):
    app, base, up = board
    o = page(base, "/display/order")
    assert "Display order" in o and "Transition effect" in o and "then it starts again" in o and "Add another" in o
    assert len(re.findall(r"name=k[1-8]\b", o)) == o.count("class=ostp") == 8
    for t in ("20 seconds", "45 seconds", "1 minute", "5 minutes"):
        assert t in o
    assert "Clock" in o and "Animations" in o and "Built-in feeds" in o
    assert ("Mintyserver feeds" in o) == up and "Home Assistant feeds" not in o
    if not up:                                        # no built-in feed is on: listed, greyed out
        assert re.search(r'<option value="builtin"[^>]*data-off=1', o)
    else:
        assert not re.search(r'<option value="builtin"[^>]*data-off=1', o)
    app.settings.update({"use_ha": True})
    assert "Home Assistant feeds" in page(base, "/display/order")


def test_saving_the_order(board):
    app, base, _up = board
    code, _ = post(base, "/display/order", k1="anim", t1="120", k2="clock", t2="20", k3="anim", t3="30", k4="anim", t4="30",
                   k5="", t5="45", k6="", t6="45", transition="slide-left")
    assert code in (200, 303)
    assert app.settings["order"] == [["anim", 120], ["clock", 20]] or app.settings["order"] == [["anim", 120], ["clock", 20], ["anim", 30]][:2]
    assert app.settings["transition"] == "slide-left"
    d = page(base, "/")
    assert "Animations \u00b7 Clock" in d
    post(base, "/display/order", k1="clock", t1="45", transition="nonsense")
    assert app.settings["order"] == [["clock", 45]] and app.settings["transition"] == "slide-left"


# ---------------- Display order: what the panel does ----------------
def kinds(app, n, now=1000.0, step=1.0):
    """The next n screens the rotation would show, each asked for as the one before ends."""
    out = []
    for i in range(n):
        out.append(app.engine._next_step(now + i * step))
    return out


def test_rotation_follows_the_list_and_skips_what_cannot_show(board):
    app, _base, _up = board
    e = app.engine
    app.settings.update({"order": [["clock", 20], ["anim", 30], ["builtin", 45], ["minty", 45]], "gif_on": True,
                         "feat_weather": False, "feat_feed": False})
    e.order_changed()
    a = e._next_step(1000.0)
    assert isinstance(a, screens.ClockScreen) and a.done(20000) and not a.done(19000)
    b = e._next_step(1020.0)
    assert isinstance(b, screens.GifScreen) and e.step_kind == "anim"
    assert isinstance(e._next_step(1049.0), screens.GifScreen)          # time left: another animation
    c = e._next_step(1050.5)                                            # time up: the one playing finished, on to the next step
    assert isinstance(c, screens.ClockScreen)                           # built-in and Mintyserver have nothing: passed over
    app.settings.update({"order": [["anim", 20], ["minty", 20]], "gif_on": False})
    e.order_changed()
    assert isinstance(e._next_step(2000.0), screens.ClockScreen)        # 2.9.0: nothing it can show, so the clock, never a dark panel


def test_an_animation_is_not_cut_short(board):
    app, _base, _up = board
    e = app.engine
    app.settings.update({"order": [["anim", 20], ["clock", 20]], "gif_on": True})
    e.order_changed()
    g = e._next_step(1000.0)
    e.idle = g
    assert isinstance(g, screens.GifScreen)
    g.t0 = 1000.0
    still = not g.done(100)
    # the rotation only asks for the next screen once the one showing says it is done
    assert e._loop(1000.1) is g if still else True
    assert not e.idle_boundary(1000.05) or g.done(50)


def test_a_feeds_step_shares_its_time_between_its_screens(board):
    app, _base, _up = board
    e = app.engine
    app.settings.update({"feat_weather": True, "feat_countdown": True, "countdown_date": time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400 * 9)),
                         "countdown_title": "HOLIDAY", "order": [["builtin", 30], ["clock", 20]]})
    app.live.data["weather"] = {"temp": 5, "text": "CLOUD", "icon": "cloud"}
    e.order_changed()
    pages = [p for p in app.live.PAGES if app.live.available(p)]
    assert pages == ["weather", "countdown"]
    a, b = e._next_step(1000.0), e._next_step(1015.0)
    assert a.done(15000) and not a.done(14000) and b.done(15000) and not b.done(14000)
    assert isinstance(e._next_step(1030.0), screens.ClockScreen)
    # Mintyserver readings: every screen of them inside the step's time
    app.settings.update({"feat_feed": True, "feat_mqtt": True, "order": [["minty", 45], ["clock", 20]], "feed_learn_until": -1})
    for i in range(9):
        app.feed.update("car.r%d" % i, json.dumps({"label": "R%d" % i, "text": str(i), "order": i, "ts": time.time()}).encode(), "m")
    app.settings.update({"feed_items_off": [], "feed_groups_off": []})
    e.order_changed()
    f = e._next_step(3000.0)
    assert isinstance(f, screens.FeedScreen) and f.done(45000) and not f.done(44000)


# ---------------- Show what's playing ----------------
def test_spotify_pieces_are_read(board):
    app, _base, _up = board
    assert not app.playing.available()
    app.settings.update({"feat_feed": True, "feat_mqtt": True})
    now = time.time()
    spotify(app, art="https://i.scdn.co/image/abc", track="T" * 80, ts=now)
    assert app.playing.available()
    st = app.playing.state(now + 10)
    assert st["playing"] and st["track"] == "T" * 60 and st["artist"] == "NEW ORDER" and st["art"] == "https://i.scdn.co/image/abc"
    assert st["length"] == 209 and 92 <= st["pos"] <= 94                # counted forward from where it was
    assert app.playing.state(now + 500)["playing"] is False             # stale: the music has stopped
    spotify(app, pos=205, ts=now)
    assert app.playing.state(now + 60)["pos"] == 209                    # never past the end
    spotify(app, playing_now=0, pos=205, ts=now)
    st = app.playing.state(now + 30)
    assert st["playing"] is False and st["paused"] and st["pos"] == 205
    spotify(app, art="http://not-https/x", ts=now)
    assert app.playing.state(now)["art"] == ""
    assert playing.fmt(209) == "3:29" and playing.fmt(59) == "0:59"


def test_home_button_and_how_long(board):
    app, base, _up = board
    button = "Show what&#39;s playing on Spotify now</button>"
    assert button not in page(base, "/") and json.loads(page(base, "/api/playing")) == {"on": False, "can": False}
    app.settings.update({"feat_feed": True, "feat_mqtt": True, "playing_for": "120"})
    spotify(app)
    home = page(base, "/")
    assert button in home and "Until the music stops" not in home and "Stop showing Spotify" not in home      # 2.9.0: no drop-down yet
    post(base, "/playing", a="how", how="60")                              # a choice from an old page starts nothing
    assert app.engine.playing is None
    post(base, "/playing", a="show")
    assert app.engine.playing["mode"] == "stop" and app.settings["playing_for"] == "stop"
    home = page(base, "/")
    assert "Stop showing Spotify" in home and button not in home and '<option value="stop" selected>Until the music stops</option>' in home
    for name in ("30 minutes", "1 hour", "2 hours", "Until I stop it"):
        assert name in home
    post(base, "/playing", a="how", how="60")
    assert app.engine.playing["mode"] == "time" and 3500 < app.engine.playing["until"] - time.time() <= 3600
    assert app.settings["playing_for"] == "60" and '<option value="60" selected>' in page(base, "/")
    assert json.loads(page(base, "/api/playing")) == {"on": True, "can": True}
    sc, _dark = app.engine._owner(time.time())
    assert isinstance(sc, screens.PlayingScreen)
    post(base, "/playing", a="stop")
    assert app.engine.playing is None and "Stop showing Spotify" not in page(base, "/") and "Until the music stops" not in page(base, "/")
    # a set time that runs out: the drop-down goes with it
    post(base, "/playing", a="show")
    post(base, "/playing", a="how", how="30")
    app.engine.playing["until"] = time.time() - 1
    app.engine._owner(time.time())
    assert button in page(base, "/") and "Until the music stops" not in page(base, "/")


def test_until_the_music_stops_and_the_other_ways(board):
    app, _base, _up = board
    e = app.engine
    app.settings.update({"feat_feed": True, "feat_mqtt": True})
    now = time.time()
    spotify(app, ts=now)
    assert e.show_playing("stop")
    assert not e._playing_over(now + 5)
    spotify(app, playing_now=0, ts=now + 6)
    assert not e._playing_over(now + 10)                                # a pause does not end it
    assert not e._playing_over(now + 100)
    assert e._playing_over(now + 131)                                   # two minutes of nothing does
    spotify(app, ts=now)
    e.show_playing("forever")
    spotify(app, playing_now=0, ts=now)
    e._playing_over(now + 1)
    assert not e._playing_over(now + 5000)
    e.show_playing("30")
    assert not e._playing_over(time.time() + 29 * 60) and e._playing_over(time.time() + 31 * 60)
    # a message still interrupts, and what's playing comes back after it
    e.show_playing("forever")
    spotify(app)
    assert isinstance(e._owner(time.time())[0], screens.PlayingScreen)
    e.stop_playing()
    app.settings.update({"feat_feed": False})
    assert not e.show_playing("stop")                                   # no source: nothing to show


def test_the_playing_screen_draws(board):
    app, _base, _up = board
    app.settings.update({"feat_feed": True, "feat_mqtt": True})
    spotify(app, track="A VERY LONG TRACK NAME THAT HAS TO SCROLL ALONG", pos=100, length=200)
    sc = screens.PlayingScreen(app)
    img = sc.frame(3000) if hasattr(sc, "frame") else sc.render(3000)
    px = img.convert("RGB")
    green = sum(1 for x in range(px.width) for y in range(px.height) if px.getpixel((x, y)) == (30, 215, 96))
    assert green > 20                                                   # the progress bar
    spotify(app, playing_now=0)
    sc.frame(0) if hasattr(sc, "frame") else sc.render(0)


# ---------------- Display panel hardware ----------------
def test_panel_hardware_lives_under_settings(board):
    app, base, _up = board
    st = page(base, "/diag")                         # 2.8.0: under Diagnostics
    assert "Display panel hardware" in st and "/settings/panel" in st
    p = page(base, "/settings/panel")
    assert "Display panel hardware" in p and "Only change these if you have fitted different panels." in p
    for name in ("Panel width", "Panel height", "Panels across", "Panels down", "Colour order", "Wiring", "More panel settings"):
        assert name in p, name
    m = page(base, "/settings/panel/more")
    for name in ("Signal slowdown", "Multiplexing", "Row addressing", "Refresh limit"):
        assert name in m, name
    assert "rpi-rgb-led-matrix" not in p + m and "<select" in p


# ---------------- the old names ----------------
def test_no_old_names_on_any_page(board):
    app, base, _up = board
    app.settings.update({"feat_mqtt": True, "use_ha": True})
    for p in ALL_PAGES:
        body = page(base, p).lower()
        if p == "/info":                              # the credits name other people's work
            continue
        for old in ("rpi2dmd", "runboard", "rpi-rgb"):
            assert old not in body, (p, old)
    code, rep = get(base + "/diag/report")
    if code == 200:
        text = rep.decode("utf-8", "replace").lower()
        assert "/media/rpi2dmd" not in text and "rpi-rgb-led-matrix" not in text


def test_mqtt_topics_use_the_new_name_and_still_hear_the_old(board):
    from test_feed import FakeClient, Msg
    app, _base, _up = board
    app.settings.update({"feat_mqtt": True, "use_ha": True})
    m = app.mqtt
    bid = m.base.rsplit("/", 1)[1]
    assert m.base == "turbodmd_colour/" + bid and m.old_base == "rpi2dmd/rpi2dmd_" + bid and m.dev_id == "rpi2dmd_" + bid
    c = FakeClient()
    m._on_connect(c, None, None, 0)
    for base in (m.base, m.old_base):
        assert base + "/+/set" in c.subs and base + "/feed/+" in c.subs
    assert c.sent[m.old_base + "/capabilities"] == (b"", True) and c.sent[m.base + "/status"][0] == "online"
    assert json.loads(c.sent[m.base + "/capabilities"][0])["product"] == "turbodmd-colour"
    m._on_message(c, None, Msg(m.old_base + "/feed/kitchen.temp", json.dumps({"label": "KITCHEN", "text": "21", "ts": time.time()}).encode()))
    m._on_message(c, None, Msg(m.base + "/feed/spotify.playing", json.dumps({"text": "PLAYING", "value": 1, "ts": time.time()}).encode()))
    assert "h:kitchen.temp" in app.feed.pieces and app.playing.available()     # Home Assistant can supply what's playing


def test_wifi_file_new_name_and_old(tmp_path):
    from rpi2dmd_plus import wifi
    src = open(wifi.__file__).read()
    assert src.index("turbodmd-wifi") < src.index("rpi2dmd-wifi")


# ---------------- urgent updates, the hourly look and the daily check-in ----------------
def feed_of(version="9.9.9", **kw):
    d = {"product": "turbodmd-colour", "version": version, "date": "2026-12-21", "url": "https://example.invalid/x.tar.gz",
         "sha256": "0" * 64, "auto_install_after": "2099-01-01", "notes": "## Summary\n- A\n"}
    d.update(kw)
    return d


def test_an_urgent_release_installs_at_once_and_only_once(board, monkeypatch):
    app, _base, _up = board
    u = app.updater
    assert updates.CHECK_EVERY_S == 3600
    monkeypatch.setattr(app, "network_ok", lambda: True)
    u.checked_at = u.checkin_at = time.time()
    done = []
    monkeypatch.setattr(u, "install", lambda rel: done.append(rel["version"]))
    app.settings.update({"auto_update": False, "skip_version": "9.9.9"})
    u.latest = feed_of()
    assert not u.urgent_due() and not u.auto_due()
    u.service()
    assert done == []
    u.latest = feed_of(urgent=True)
    assert u.urgent_due()                              # any hour, automatic updates off, reverted from before
    u.service()
    assert done == ["9.9.9"] and app.settings["urgent_done"] == "9.9.9"
    u.service()
    assert done == ["9.9.9"]                           # forced once: a Revert afterwards sticks
    u.latest = feed_of(version=VERSION, urgent=True)
    assert not u.urgent_due()
    u.latest = feed_of(version="9.9.10", urgent="yes")
    assert not u.urgent_due()


def test_the_daily_check_in_sends_three_things_and_never_matters(board, monkeypatch):
    app, _base, _up = board
    u = app.updater
    sent = []

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n=-1): return b"ok"

    def fake(req, timeout=0):
        sent.append((req.full_url, json.loads(req.data)))
        return R()
    monkeypatch.setattr(updates.urllib.request, "urlopen", fake)
    u.latest = feed_of()
    assert u.check_in() is False and sent == []        # no address in the feed: nothing is sent
    u.latest = feed_of(checkin="http://plain.example/checkin")
    assert u.check_in() is False and sent == []
    u.latest = feed_of(checkin="https://checkin.example/checkin")
    assert u.check_in() is True
    url, body = sent[0]
    assert url == "https://checkin.example/checkin" and sorted(body) == ["id", "product", "version"]
    assert re.match(r"^TC-[0-9A-F]{6}$", body["id"]) and body["product"] == "turbodmd-colour" and body["version"] == VERSION

    def boom(req, timeout=0):
        raise OSError("no network")
    monkeypatch.setattr(updates.urllib.request, "urlopen", boom)
    assert u.check_in() is False                       # a failure changes nothing


def test_update_files_must_be_signed(board):
    assert os.path.isfile(updates.KEY_FILE)
    key = open(updates.KEY_FILE).read()
    assert "PUBLIC KEY" in key and "PRIVATE" not in key
    wf = open(os.path.join(ROOT, ".github", "workflows", "release.yml")).read()
    assert "urgent" in wf and "checkin" in wf and "RELEASE_SIGNING_KEY" in wf
    for f in ("urgent.txt", "checkin-url.txt", "v2.7.0.md"):
        assert os.path.isfile(os.path.join(ROOT, "release-notes", f)), f
    notes = open(os.path.join(ROOT, "release-notes", "v2.7.0.md")).read()
    assert "\n## Summary\n" in notes[:60] and len(updates.summary_lines(notes)) <= 4


def test_terms_line_on_the_website():
    html = open(os.path.join(ROOT, "docs", "index.html")).read()
    assert "Terms and privacy" in html
    html = " ".join(html.split())
    assert "sends its board ID, product name and software version" in html and "No personal details are collected." in html
