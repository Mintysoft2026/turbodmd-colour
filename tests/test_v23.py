"""2.3.0: splash screen, Settings tab, Home, Send a message, clock styles Run and Bold,
no date, and the 24 squares. Every part is tried on a brand-new board and on a board
carrying settings saved by 2.2.1."""
import base64
import io
import json
import socket
import time
import os
import urllib.error
import urllib.parse
import urllib.request

import pytest
from PIL import Image

from rpi2dmd_plus import clockfonts, feed, messages, screens, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.settings import DEFAULTS, Settings
from rpi2dmd_plus.web.server import WebServer

# What 2.2.1 really wrote to settings.json on a board like Paul's (only the keys that matter here).
SAVED_BY_2_2_1 = {"schema": 3, "clock_size": 20, "clock_font": "builtin:VT323-Regular.ttf", "clock_align": 1, "clock_x": 5, "clock_y": 3,
                  "date_on": True, "date_format": "%d %b %y", "corner_clock_size": "regular", "always_clock": True, "brightness": 20,
                  "info_secs": 20.5, "feat_feed": True, "feat_mqtt": True, "feed_items_off": ["m:heating.hall"], "hold_min": 10}


def make(tmp_path, upgraded):
    d = tmp_path / ("up" if upgraded else "new")
    d.mkdir()
    if upgraded:
        (d / "settings.json").write_text(json.dumps(SAVED_BY_2_2_1))
    return App(str(d), str(d / "media"), simulate=True)


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.2.1"])
def board(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    app = make(tmp_path, request.param)
    s = socket.socket(); s.bind(("", 0)); port = s.getsockname()[1]; s.close()
    WebServer(app, port).start()
    time.sleep(0.15)
    return app, "http://127.0.0.1:%d" % port, request.param


def get(url, data=None):
    req = urllib.request.Request(url, data=data)
    req.add_header("Authorization", "Basic " + base64.b64encode(b"admin:turbodmd").decode())
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def post(base, path, **form):
    return get(base + path, data=urllib.parse.urlencode(form).encode())


ALL_PAGES = ["/", "/what", "/message", "/message/scheduled", "/settings", "/settings/splash", "/settings/tests", "/settings/system",
             "/display", "/feeds", "/feeds/builtin", "/feeds/setup", "/display/order", "/feeds/connection", "/feeds/source?src=m",
             "/files", "/wifi", "/updates", "/diag", "/info", "/mintyserver"]


def test_every_page_opens(board):
    app, base, _up = board
    app.settings.update({"feat_feed": True})
    for p in ALL_PAGES:
        code, body = get(base + p)
        assert code == 200 and b"Something went wrong" not in body, p


# ---------------- clock styles, and no date ----------------
def test_clock_styles_hold_every_digit():
    for key, _name in clockfonts.STYLES:
        g = clockfonts.glyphs(key)
        assert set(g) == set("0123456789:APM"), key
        for ch, rows in g.items():
            assert rows and len({len(r) for r in rows}) == 1, (key, ch)
    assert clockfonts.mask("run18", "12:01AM").size == (91, 18)
    assert clockfonts.mask("run18", "10:56AM").width == 94 and clockfonts.mask("run15", "23:48").size == (59, 15)
    assert clockfonts.mask("run18", "12 01").size == clockfonts.mask("run18", "12:01").size      # a blinking colon keeps its place


def test_clock_is_run_18_and_the_date_is_gone(board):
    app, base, up = board
    s = app.settings
    assert s["clock_style"] == "run18" and s["date_on"] is False and s["schema"] == 7
    assert (s["clock_align"], s["clock_x"], s["clock_y"]) == (4, 1, 1)
    assert s["corner_clock_size"] == "regular"
    sc = screens.ClockScreen(app)
    img = sc.frame(0)
    box = img.getbbox()
    assert box and box[3] - box[1] == 18 and abs((box[0] + box[2]) - 128) <= 2                    # 18 lights high, centred
    s.update({"date_on": True})
    app.engine.order_changed()
    kinds = set()
    for _ in range(6):
        kinds.add(app.engine._next_step(0).name)
    assert "date" not in kinds
    body = get(base + "/display")[1].decode()
    assert "Run 18" in body and "<legend>Date</legend>" not in body and "date_format" not in body
    body = get(base + "/display/clock")[1].decode()                  # 2.5.0: the clock has its own page
    # one Font list: Run and Bold, then Arcade, Silkscreen and Terminal (and any fonts on the card)
    assert "Own font" not in body and "Built-in:" not in body and ">PressStart2P" not in body and "name=\"clock_style\"" not in body
    for name in (">Run<", ">Bold<", ">Arcade<", ">Silkscreen<", ">Terminal<"):
        assert name in body
    assert 'value="run" selected' in body
    assert "Date" not in get(base + "/what")[1].decode()
    s.update({"clock_style": "own"})
    assert screens.ClockScreen(app).frame(0).getbbox()
    post(base, "/display/clock", font="bold", size="15", h24="1", clock_on="1")
    assert s["clock_style"] == "bold15"
    post(base, "/display/clock", font="nonsense", size="15", h24="1", clock_on="1")
    assert s["clock_style"] == "bold15"
    post(base, "/display/clock", font="builtin:VT323-Regular.ttf", size="16", h24="1", clock_on="1")
    assert s["clock_style"] == "own" and s["clock_font"] == "builtin:VT323-Regular.ttf"
    assert 'value="builtin:VT323-Regular.ttf" selected>Terminal<' in get(base + "/display/clock")[1].decode()
    post(base, "/display/clock", font="run", size="18", h24="1", clock_on="1")
    assert s["clock_style"] == "run18" and s["clock_font"] == "builtin:VT323-Regular.ttf"


# ---------------- splash, Settings, Home ----------------
def test_splash_screen(board):
    app, base, _up = board
    body = get(base + "/")[1].decode()
    assert "<div id=splash><img src=/static/logo.png" in body and "Version 2." in body and "},3000)" in body
    post(base, "/settings/splash", splash_secs="5")
    assert app.settings["splash_secs"] == 5 and "},5000)" in get(base + "/feeds")[1].decode()
    post(base, "/settings/splash", k="splash")
    assert app.settings["splash_on"] is False and "id=splash" not in get(base + "/")[1].decode()
    post(base, "/settings/splash", k="splash")
    assert app.settings["splash_on"] is True


def test_home_and_settings(board):
    app, base, _up = board
    app.engine.exit_note()
    body = get(base + "/")[1].decode()
    assert "class=one" in body and "Send a message to your TurboDMD Colour" in body and "What to display" in body
    for gone in ("Showing:", "Feeds and animations", "<legend>Tests", "<legend>System", "Shut down", "Remove message now"):
        assert gone not in body, gone
    st = get(base + "/settings")[1].decode()
    assert "Splash screen" in st and "/settings/tests" in st and "/settings/system" in st and 'href="/settings" class=on' in st
    assert "Colour test" in get(base + "/settings/tests")[1].decode() and "Shut down" in get(base + "/settings/system")[1].decode()
    was = app.settings["gif_on"]
    post(base, "/what/toggle", k="gif_on")
    assert app.settings["gif_on"] is (not was)
    post(base, "/what/toggle", k="admin_password")
    post(base, "/what/toggle", k="gif_on")
    assert app.settings["gif_on"] is was


def test_preview_is_at_full_brightness(board):
    app, base, _up = board
    app.backend.show(Image.new("RGB", app.size, (200, 100, 50)), 5)
    img = Image.open(io.BytesIO(get(base + "/preview.png")[1])).convert("RGB")
    assert img.getpixel((10, 10)) == (200, 100, 50)


# ---------------- Send a message ----------------
def test_message_fits_or_scrolls(board):
    app, _base, _up = board
    sc = messages.MessageScreen(app, "Hi", "arcade", "large", "purple")
    assert sc.kind == "still" and (170, 60, 255) in {c for _n, c in sc.frame(0).getcolors()}
    two = messages.MessageScreen(app, "DINNER IS READY NOW COME AND GET IT", "classic", "small", "white")
    rows = {y for y in range(32) for x in range(128) if two.frame(0).getpixel((x, y)) != (0, 0, 0)}
    assert two.kind == "still" and max(rows) - min(rows) > 8                                      # it wrapped onto a second line
    long = messages.MessageScreen(app, "This message is far too long to fit on the panel", "terminal", "large", "green")
    assert long.kind == "scroll" and long.frame(0).getbbox() is None                              # starts off the right-hand edge
    assert long.frame(long.pass_ms // 2).getbbox() and long.frame(100) != long.frame(1500)
    for f, _n in messages.FONTS:
        for z, _m in messages.SIZES:
            assert messages.MessageScreen(app, "TEST 123", f, z, "red").frame(400).size == app.size
    assert messages.clean("x", "y", "z") == ("arcade", "medium", "white")


def test_fonts_on_the_card_are_listed_with_the_others(board):
    """Paul, 19 Dec 2026: wherever a font is asked for, one list of the fonts available, with no built-in or card distinction."""
    import shutil
    app, base, _up = board
    d = os.path.join(app.media_dir, "fonts", "Polices")
    os.makedirs(d, exist_ok=True)
    shutil.copy(os.path.join(os.path.dirname(messages.__file__), "fonts", "VT323-Regular.ttf"), os.path.join(d, "Chunky.ttf"))
    assert messages.font_choices(app.media_dir)[-1] == ("Polices/Chunky.ttf", "Chunky")
    for path in ("/message", "/display/clock", "/files/fonts"):
        body = get(base + path)[1].decode()
        assert "Chunky" in body and "uilt-in" not in body and "Polices/Chunky<" not in body, path
    msg = get(base + "/message")[1].decode()
    assert msg.index(">Terminal<") < msg.index(">Chunky<")
    sc = messages.MessageScreen(app, "Hi", "Polices/Chunky.ttf", "large", "red")
    assert sc.font == "Polices/Chunky.ttf" and sc.frame(0).getbbox()
    assert get(base + "/message/preview.png?" + urllib.parse.urlencode({"t": "Hi", "f": "Polices/Chunky.ttf", "z": "medium", "c": "green"}))[0] == 200
    post(base, "/message/send", text="From the card", font="Polices/Chunky.ttf", size="small", colour="white", hold_n="5", hold_unit="minutes", when="now")
    assert app.settings["msg_font"] == "Polices/Chunky.ttf" and app.engine.note_mode
    assert 'value="Polices/Chunky.ttf" selected>Chunky<' in get(base + "/message")[1].decode()
    post(base, "/display/clock", font="Polices/Chunky.ttf", size="16", h24="1", clock_on="1")
    assert app.settings["clock_style"] == "own" and app.settings["clock_font"] == "Polices/Chunky.ttf"
    assert messages.clean("../../etc/passwd", "small", "red", app.media_dir)[0] == "arcade"


def test_send_now_and_how_long_it_stays(board):
    app, base, _up = board
    page = get(base + "/message")[1].decode()
    for want in ("Classic", "Arcade", "Silkscreen", "Terminal", "Small", "Large", "White", "Purple", "Until I change it",
                 "Scheduled messages &middot; 0 of 5 waiting", "class=send id=sb>Send<", "class=actbar"):
        assert want in page, want
    t0 = time.time()
    post(base, "/message/send", text="Hello Paul", font="terminal", size="large", colour="green", hold_n="2", hold_unit="hours", when="now")
    e = app.engine
    assert e.note_mode and isinstance(e.note_screen, messages.MessageScreen) and e.note_screen.text == "Hello Paul"
    assert 7190 <= e.hold_until - t0 <= 7210
    s = app.settings
    assert (s["msg_font"], s["msg_size"], s["msg_colour"], s["msg_hold_n"], s["msg_hold_unit"]) == ("terminal", "large", "green", 2, "hours")
    assert "Remove message now" in get(base + "/")[1].decode()
    post(base, "/message/send", text="Stay", font="classic", size="small", colour="red", hold_n="5", hold_unit="forever", when="now")
    assert e.note_mode and e.hold_until == 0
    post(base, "/action", a="mode", m="dmd")
    assert not e.note_mode
    post(base, "/message/send", text="   ", when="now")
    assert not e.note_mode
    code, png = get(base + "/message/preview.png?t=Hi&f=arcade&z=medium&c=red")
    assert code == 200 and Image.open(io.BytesIO(png)).size == (128 * 4, 32 * 4)
    wide = Image.open(io.BytesIO(get(base + "/message/preview.png?t=" + "long+" * 20 + "&f=arcade&z=large&c=red")[1]))
    assert wide.width > 128 * 4 and wide.height == 32 * 4


def test_schedule_up_to_five(board, tmp_path):
    app, base, _up = board
    for i in range(5):
        post(base, "/message/send", text="Later %d" % i, font="arcade", size="small", colour="white", hold_n="30", hold_unit="minutes",
             when="in", in_n=str(10 + i), in_unit="minutes")
    assert len(app.scheduled.list()) == 5 and not app.engine.note_mode
    post(base, "/message/send", text="Sixth", when="in", in_n="5", in_unit="minutes")
    assert len(app.scheduled.list()) == 5
    assert "Five messages are already waiting" in get(base + "/message?full=1")[1].decode()
    page = get(base + "/message/scheduled")[1].decode()
    assert page.count("class=sched") == 5 and "for 30 minutes" in page and "Edit" in page and "Cancel" in page
    first = app.scheduled.list()[0]
    assert 590 <= first["at"] - time.time() <= 610
    edit = get(base + "/message?edit=" + first["id"])[1].decode()
    assert ">Later 0</textarea>" in edit and "id=sb>Schedule<" in edit
    post(base, "/message/send", text="Changed", edit=first["id"], font="arcade", size="small", colour="white", hold_n="1", hold_unit="hours",
         when="in", in_n="2", in_unit="hours")
    texts = [i["text"] for i in app.scheduled.list()]
    assert len(texts) == 5 and "Changed" in texts and "Later 0" not in texts
    post(base, "/message/cancel", id=app.scheduled.list()[0]["id"])
    assert len(app.scheduled.list()) == 4
    # kept through a restart, and shown when the time comes
    again = messages.Scheduler(app, app.scheduled.path)
    assert len(again.list()) == 4
    app.scheduled.service(time.time() + 12 * 60)
    assert app.engine.note_mode and app.engine.note_screen.text.startswith("Later") and len(app.scheduled.list()) < 4
    assert 1790 <= app.engine.hold_until - time.time() <= 1810


# ---------------- the 24 squares ----------------
def piece(n):
    return json.dumps({"label": "R%d" % n, "text": "%d%%" % n, "order": n, "ts": time.time()}).encode()


def test_24_squares(board):
    app, base, up = board
    app.settings.update({"feat_feed": True, "feat_mqtt": True})
    for n in range(30):
        app.feed.update("grp%d.r%d" % (n // 6, n), piece(n), "m")
    assert app.feed.count("m") == 30 and app.feed.chosen() == 24 and len(app.feed.shown()) == 24
    off = app.settings["feed_items_off"]
    assert "m:grp4.r24" in off and "m:grp4.r29" in off and ("m:heating.hall" in off) is up          # a new reading arrives off when full
    page = get(base + "/feeds/source?src=m")[1].decode()
    assert "<b>24 of 24</b> readings chosen" in page and page.count('class="f full"') == 24 and "No more space" not in page
    code, body = post(base, "/feeds/toggle", k="i:m:grp4.r24", back="/feeds/readings?src=m&g=grp4")
    assert "m:grp4.r24" in app.settings["feed_items_off"]
    assert "No more space. Switch off one or more readings before trying to add more." in body.decode()
    post(base, "/feeds/toggle", k="i:m:grp0.r0", back="/feeds/readings?src=m&g=grp0")               # make room
    assert app.feed.chosen() == 23
    page = get(base + "/feeds/readings?src=m&g=grp0")[1].decode()
    assert "<b>23 of 24</b>" in page and page.count('<i class="f"></i>') == 23
    post(base, "/feeds/toggle", k="i:m:grp4.r24", back="/feeds/readings?src=m&g=grp4")
    assert "m:grp4.r24" not in app.settings["feed_items_off"] and app.feed.chosen() == 24
    post(base, "/feeds/toggle", k="g:m:grp1", back="/feeds/source?src=m")                           # a whole group off, then on again
    assert app.feed.chosen() == 18
    post(base, "/feeds/toggle", k="g:m:grp1", back="/feeds/source?src=m")
    assert app.feed.chosen() == 24
    app.settings.update({"use_ha": True})                                                           # both sources share the squares
    app.feed.update("ha.one", piece(1), "h")
    assert app.feed.chosen() == 24 and "h:ha.one" in app.settings["feed_items_off"]
    assert DEFAULTS["feed_items_off"] == []


def test_settings_file_from_2_2_1_is_copied_aside(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps(SAVED_BY_2_2_1))
    s = Settings(str(p))
    assert (tmp_path / "settings.before-schema-7.json").exists() and s["clock_style"] == "run18" and s["info_secs"] == 20.5
    assert s["splash_on"] is True and s["splash_secs"] == 3 and s["msg_font"] == "arcade"
