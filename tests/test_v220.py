"""2.20.0: Custom…, the last choice of every colour drop-down. Tried on a brand-new board and on a board carrying the
settings file that the published 2.18.0 wrote."""
import io
import json
import os
import shutil
import time
import urllib.parse
import urllib.request

import pytest
from PIL import Image

from rpi2dmd_plus import clockfonts, gfx, messages, screens, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.settings import Settings
from rpi2dmd_plus.web.server import WebServer
from test_v26 import free_port
from test_v28 import Board

SAVED = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.18.0.json")
C, W = "/display/clock", "/feeds/set?f=weather"
PINK, RGB = "#ff40a5", (255, 64, 165)


@pytest.fixture(params=["new", "upgraded", "upgraded from 2.21.0", "upgraded from 2.22.0"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param == "upgraded":
        shutil.copy(SAVED, str(d / "settings.json"))
    elif request.param != "new":
        shutil.copy(SAVED.replace("2.18.0", request.param.split()[-1]), str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.1)
    return Board(app, "http://127.0.0.1:%d" % port, request.param != "new")


def colours(b, path):
    r = urllib.request.Request(b.base + path)
    import base64
    r.add_header("Authorization", "Basic " + base64.b64encode(("admin:" + b.pw).encode()).decode())
    im = Image.open(io.BytesIO(urllib.request.urlopen(r).read())).convert("RGB")
    return {c for _n, c in im.getcolors(1 << 20)}


def test_custom_is_the_last_choice_in_all_three_lists(b):
    for path in (C, "/message", W):
        p = b.page(path)
        menu = p[p.index("<div class=\"cmenu") if "<div class=\"cmenu" in p else p.index("<div class=cmenu"):].split("</div>")[0]
        assert p.count("class=cust") == 1 and menu.endswith("Custom…</button>")
    assert "As now" not in b.page(W)


def test_the_clock(b):
    s = b.app.settings
    b.post(C, h24="1", colour=PINK, font="run", size="18")
    assert s["clock_colour"] == PINK and Settings(s.path)["clock_colour"] == PINK
    p = b.page(C)
    assert 'name=colour value="%s"' % PINK in p and '<i style="background:%s"></i><span>Custom…</span>' % PINK in p
    assert "· Custom ·" in b.page("/settings")
    assert colours(b, "/display/clock/preview.png?h=1&f=run&z=18&c=" + urllib.parse.quote(PINK)) == {(0, 0, 0), RGB}
    scr = screens.ClockScreen(b.app)
    assert {c for _n, c in scr.frame(0).getcolors()} == {(0, 0, 0), RGB} and scr.still(0)
    for bad in ("#12", "#gggggg", "ff40a5", "", "mauve", "#FF40A5\n"):
        b.post(C, h24="1", colour=bad)
        assert s["clock_colour"] == PINK
    b.post(C, h24="1", colour="ice")
    assert s["clock_colour"] == "ice" and "<span>Ice</span>" in b.page(C)


def test_a_message_now_and_a_waiting_one(b):
    s = b.app.settings
    form = {"text": "HI", "as": "dmd", "font": "arcade", "size": "medium", "colour": PINK, "hold_n": "5", "hold_unit": "minutes"}
    b.post("/message/send", **dict(form, when="now"))
    assert s["msg_colour"] == PINK and "<span>Custom…</span>" in b.page("/message")
    b.post("/message/send", **dict(form, when="in", in_n="5", in_unit="minutes"))
    it = b.app.scheduled.list()[0]
    assert it["colour"] == PINK and "c=%23ff40a5" in b.page("/message/scheduled")
    assert 'id=mc value="%s"' % PINK in b.page("/message?edit=" + it["id"])
    assert colours(b, "/message/preview.png?t=HI&f=arcade&z=medium&c=" + urllib.parse.quote(PINK)) == {(0, 0, 0), RGB}
    assert messages.clean("arcade", "small", "#nope")[2] == "white" and messages.colour_rgb("red") == (255, 0, 0)


def test_the_weather(b):
    b.post(W, weather_place="LEEDS", weather_text_colour=PINK)
    p = b.page(W)
    assert b.app.settings["weather_text_colour"] == PINK and "<span>Custom…</span>" in p and 'data-c="%s"' % PINK in p


def test_an_upgrade_changes_nothing(b):
    s = b.app.settings.snapshot()
    if b.up:
        old = json.load(open(SAVED if b.app.settings["admin_password"] == "pauls-own-pass" else SAVED.replace("2.18.0", "2.21.0")))
        assert all(s[k] == v for k, v in old.items() if k not in ("written_by", "splash_on", "splash_secs"))
    assert not gfx.custom(None) and not gfx.custom("red") and clockfonts.colour_name("fire") == "Fire"


def test_the_weather_page_has_a_picture(b):
    s, u = b.app.settings, "/feeds/preview.png?k=weather"
    s.update({"weather_place": "LEEDS", "weather_text_colour": "#ffff00"})
    p = b.page(W)
    assert p.count("class=\"mled pv\"") == 1 and "aspect-ratio:128/32" in p
    now = colours(b, u)                                          # no weather yet: a sample, in the colour that is saved
    assert (255, 255, 0) in now and RGB not in now
    assert RGB in colours(b, u + "&weather_place=York&c=" + urllib.parse.quote(PINK)) and s["weather_text_colour"] == "#ffff00" and s["weather_place"] == "LEEDS"
    assert (255, 255, 0) in colours(b, u + "&c=nonsense")
    b.app.live.data["weather"] = {"code": 61, "temp": 4.4, "hi": 6, "lo": 1, "rain": 80, "wind": 20, "hours": [1.0] * 24}
    assert RGB in colours(b, u + "&weather_place=&c=" + urllib.parse.quote(PINK))
