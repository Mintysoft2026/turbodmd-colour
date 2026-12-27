"""2.12.0, five more changes of the usability review: larger Display order controls, "Saved" (both in the
shared files, tried in a browser before a release), plain error messages, small inconsistencies tidied and
icons of their own. Tried on a brand-new board and on a board carrying the settings file that the published
2.11.0 wrote (tests/data/settings-saved-by-2.11.0.json)."""
import json
import os
import re
import shutil
import time
import urllib.error

import pytest

from rpi2dmd_plus import VERSION, live, messages, note, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.web import feeds_pages
from rpi2dmd_plus.web.server import WebServer
from test_v26 import free_port
from test_v28 import Board

SAVED_BY_2_11_0 = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.11.0.json")


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.11.0"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param:
        shutil.copy(SAVED_BY_2_11_0, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    app.library.scan()
    app.ha.refresh_list = lambda now=False: None
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.15)
    return Board(app, "http://127.0.0.1:%d" % port, request.param)


def test_an_upgrade_keeps_everything(b):
    assert VERSION == "2.12.0"
    if b.up:
        old, s = json.load(open(SAVED_BY_2_11_0)), b.app.settings
        assert {k for k in old if s.snapshot().get(k) != old[k]} <= {"written_by"}
        assert b.page("/display/order").count(" selected>") >= 12


def test_a_failing_feed_says_so_in_plain_words(b):
    b.app.settings.update({"feat_weather": True, "weather_lat": "53.8", "weather_lon": "-1.5"})
    raw = live.err_text(urllib.error.URLError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed (_ssl.c:1000)"))
    b.app.live.err["weather"] = raw
    page = b.page("/feeds/builtin")
    assert "No connection" in page and "SSL" not in page
    assert "SSL" in b.page("/diag/report")                       # the details are kept for the report


@pytest.mark.parametrize("raw,shown", [
    ("no connection ([Errno -3] Temporary failure in name resolution)", "No connection"), ("The read operation timed out", "No connection"),
    ("HTTP 502", "Not working at the moment"), ("unexpected reply", "Not working at the moment"), ("key refused (HTTP 401)", "Key refused"),
    ("asked to wait: showing saved data", "Asked to wait: showing saved data"), ("no headlines found", "No headlines found"),
    ("today's 90 requests are used: showing saved data", "Today's 90 requests are used: showing saved data")])
def test_plain_words(raw, shown):
    assert feeds_pages.plain(raw) == shown


def test_a_postcode_that_is_not_found(b, monkeypatch):
    def fail(e):
        def f(pc):
            raise e
        monkeypatch.setattr(feeds_pages, "outcode_to_place", f)
        return b.post("/feeds/set?f=weather", a="postcode", weather_postcode="ZZ9")[1]
    assert "find ZZ9<" in fail(urllib.error.HTTPError("u", 404, "Not Found", {}, None))
    page = fail(urllib.error.URLError("[Errno 111] refused"))
    assert "look up ZZ9: no connection<" in page and "Errno" not in page


def test_the_broker_pill(b):
    b.app.settings.update({"feat_feed": True, "mqtt_host": "192.168.1.10"})
    b.app.mqtt.connected = False
    for e, words in (("refused (Not authorized)", "Not connected: user name or password refused<"),
                     ("[Errno 113] No route to host", "Not connected: nothing answers at 192.168.1.10<"), ("", "Not connected<")):
        b.app.mqtt.last_error = e
        assert words in b.page("/feeds/connection?src=m")


def test_the_weather_colour_is_a_drop_down(b):
    page = b.page("/feeds/set?f=weather")
    assert "type=color" not in page and ">Yellow</button>" in page
    s = b.app.settings
    assert (">As now</button>" in page) == b.up and 'value="%s"' % s["weather_text_colour"] in page      # a colour of the owner's own stays
    b.post("/feeds/set?f=weather", weather_lat="53.8", weather_lon="-1.5", weather_text_colour="#00a0ff")
    assert s["weather_text_colour"] == "#00a0ff" and ">As now<" not in b.page("/feeds/set?f=weather")


def test_off_on_an_empty_group_says_why(b):
    app = b.app
    app.settings.update({"use_ha": True, "ha_url": "http://x:8123", "ha_token": "T", "ha_linked": True, "ha_on": []})
    app.feed.replace("h", [app.ha.piece({"entity_id": "sensor.t%d" % i, "state": "20", "attributes": {
        "friendly_name": "Room %d" % i, "device_class": "temperature", "unit_of_measurement": "C"}}) for i in range(3)])
    _c, page, url = b.post("/feeds/toggle", k="g:h:temperature", back="/feeds/source?src=h", on=1)
    assert url.endswith("/feeds/readings?src=h&g=temperature&pick=1") and "Choose at least one reading" in page
    b.post("/feeds/toggle", k="i:h:sensor.t1", back="/feeds/readings?src=h&g=temperature", on=1)
    assert "Choose at least one" not in b.page("/feeds/readings?src=h&g=temperature&pick=1")


def test_the_same_save_button_everywhere(b):
    for p in ("/settings/splash", "/settings/miniclock", "/display", "/display/clock", "/display/order", "/files/folders", "/feeds/set?f=news"):
        page = b.page(p)
        assert "savebar" not in page and "<button class=send>Save</button>" in page, p


def test_new_password_boxes_start_empty(b):
    page = b.page("/wifi/password")
    assert "*****" not in page and page.count('type=password') >= 2


def test_every_row_of_settings_has_its_own_icon(b):
    for p in ("/settings", "/wifi", "/feeds"):
        page = b.page(p)
        icons = re.findall(r"<span class=ic>(.*?)</span>", page) + re.findall(r"<a href=[^>]*>(<svg.*?</svg>)", page.split("<nav>")[1])
        shapes = [re.sub(r"^<svg[^>]*>", "", i) for i in icons]
        assert len(shapes) >= 6 and len(set(shapes)) == len(shapes), p


def test_display_a_message_explains_dmd_and_vestaboard(b):
    home, page = b.page("/"), b.page("/message")
    assert "<b>Display a message</b>" in home and "<div class=title>Display a message</div>" in page and "custom message" not in home + page
    row = page.split("<span>Send as</span>")[1].split("</div>")[0]
    assert row.index("> DMD</label>") < row.index("> Vestaboard</label>") < row.index("id=hi")
    for words in ("<b>DMD</b> shows a message of up to 255 characters in the colour you choose",
                  "<b>Vestaboard</b> shows a white message on a virtual flip-flap board, up to 3 rows of 15 characters"):
        assert words in page
    assert (note.ROWS, note.COLS, messages.MAX_TEXT) == (3, 15, 255)


def test_a_waiting_update_is_amber_and_up_to_date_is_green(b):
    assert "uup" not in b.page("/")
    b.app.updater.latest = {"version": "99.0.0", "notes": ""}
    assert '<div class="banner uup"><a href=/updates><b>Version 99.0.0 is available' in b.page("/")
    page, css = b.page("/updates"), b.page("/static/family.css")
    assert '"uup","Firmware version "' in page and '"uok","Your board is running the latest firmware version"' in page
    assert ".banner.uup{background:#ffb300" in css and ".uok{color:var(--ok)" in css
