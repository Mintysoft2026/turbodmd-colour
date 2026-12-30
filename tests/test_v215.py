"""2.15.0: Save on every page that has choices, grey until something differs (the colours are tried in a browser), the page
staying where it is after Save, "by MintySoft" on the splash screen, an i for the mini clock, and the lists of animations
and fonts. Tried on a brand-new board and on a board carrying the settings file that the published 2.14.0 wrote."""
import io
import json
import os
import re
import shutil
import time
import urllib.request

import pytest
from PIL import Image

from rpi2dmd_plus import system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.web.server import BRANDING, STATIC, WebServer
from test_v26 import free_port
from test_v28 import Board

SAVED_BY_2_14_0 = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.14.0.json")


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.14.0"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param:
        shutil.copy(SAVED_BY_2_14_0, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.1)
    board = Board(app, "http://127.0.0.1:%d" % port, request.param)
    return board


def test_an_upgrade_keeps_everything(b):
    if b.up:
        old, s = json.load(open(SAVED_BY_2_14_0)), b.app.settings.snapshot()
        assert {k for k in old if s.get(k) != old[k]} <= {"written_by", "schema", "builtin_on"} and s["brightness"] == 65


# ---------------- Save ----------------
SAVES = {"/display": {"brightness": "40", "dark_from": "21:00", "dark_to": "05:30"}, "/display/clock": {"colour": "ice"}, "/display/order": {"k1": "clock", "t1": "60"},
         "/settings/miniclock": {"size": "large"}, "/settings/splash": {"splash_secs": "5"}, "/settings/panel": {"panel_cols": "64"}, "/settings/panel/more": {"fps": "30"},
         "/feeds/set?f=news": {"news_url": "https://example.com/rss"}, "/feeds/set?f=countdown": {"countdown_name": "Sam"}, "/mintyserver": {"feed_prefix": "x"},
         "/wifi/name": {"hostname": "games-room"}}


def test_every_page_with_choices_has_save_and_stays_after_it(b):
    for p, choice in SAVES.items():
        assert b.page(p).count('<button class="send sv">Save</button>') == 1, p
        code, _page, url = b.post(p, **choice)
        assert code == 200 and url.endswith(p), (p, url)
    s = b.app.settings
    assert (s["brightness"], s["dark_from"], s["dark_to"], s["corner_clock_size"], int(s["splash_secs"])) == (40, "21:00", "05:30", "large", 5)


def test_board_setup_belongs_to_one_save(b):
    page = b.page("/display")
    assert len(re.findall(r"<select form=bs ", page)) == 3 == page.count("<select ") and "<form method=post action=/display id=bs>" in page
    dark = b.app.settings["dark_on"]
    b.post("/display", brightness="30", dark_from="22:00", dark_to="06:00")
    assert b.app.settings["dark_on"] is dark                                      # Save leaves the ON/OFF button alone


def test_no_page_saves_by_itself_any_more(b):
    for p in SAVES:
        assert "now drow" not in b.page(p) and 'class="f now"' not in b.page(p), p
    assert "form.now" not in open(os.path.join(STATIC, "tabs.js")).read()


# ---------------- the splash screen and the mini clock ----------------
def test_by_mintysoft_on_the_splash_screen(b):
    page = b.page("/")
    src = re.search(r"<img class=by src=(/static/by-mintysoft\.webp)\?v=\S+ width=480 height=(\d+)", page)
    im = Image.open(os.path.join(BRANDING, "by-mintysoft.webp"))
    assert im.size == (480, int(src.group(2))) and urllib.request.urlopen(b.base + src.group(1)).status == 200
    b.app.settings.update({"splash_on": False})
    assert "by-mintysoft" not in b.page("/")


def test_the_i_on_mini_clock_setup(b):
    page = b.page("/settings/miniclock")
    assert ("<p>The mini clock is a small clock in the top right corner of the display. It keeps the time in view while feeds and animations "
            "are showing.</p>") in page and page.count("<div class=title>Mini clock setup") == 1 and 'aria-label="About the mini clock"' in page


# ---------------- the Animation and font manager (TurboDMD Colour only) ----------------
def folders(b, *names):
    for n in names:
        os.makedirs(os.path.join(b.app.media_dir, "gif", n), exist_ok=True)
        out = io.BytesIO()
        Image.new("RGB", (8, 8)).save(out, "GIF")
        open(os.path.join(b.app.media_dir, "gif", n, "A.gif"), "wb").write(out.getvalue())
    b.app.library.scan()


def test_add_animations_opens_on_the_first_folder(b):
    menu = lambda: re.search(r"<select id=dir.*?</select>", b.page("/files/add")).group(0)
    assert " selected" not in menu() and "New folder" in menu()                    # none yet: a new one
    folders(b, "Pinball", "arcade", "Cars")
    assert re.findall(r"<option[^>]*>[^<]*", menu()) == ['<option value="">New folder', '<option value="arcade" selected>arcade', '<option value="Cars">Cars',
                                                         '<option value="Pinball">Pinball']


def test_information_texts(b):
    assert ("Animations must be static or animated GIFs. 128 x 32 looks best. Max 2,000 frames per GIF. You can also submit a ZIP file containing GIFs."
            in b.page("/files/add"))
    assert "TrueType (.ttf) or OpenType (.otf) font files. You can also submit a ZIP file containing fonts in these formats." in b.page("/files/addfonts")


def test_lists_that_fill_the_screen(b):
    folders(b, *("F%02d" % i for i in range(23)))
    page = b.page("/files/folders?p=8")
    assert page.count("<div class=srow ") == 23 and "Refresh" not in page and "first=8," in page and page.count("name=p value=8") == 24
    assert b.post("/files/folders", k="F09", on="0", p="8")[2].endswith("/files/folders?p=8") and b.app.settings["gif_off"] == ["F09"]
    assert b.post("/files/folders", a="delete", f="F22", p="16")[2].endswith("?p=16") and len(b.app.library.categories) == 22
    for bad in ("-1", "x", "9" * 30, "<b>", "\u00b2"):
        assert "first=0," in b.page("/files/folders?p=" + urllib.request.quote(bad)), bad
    assert "Refresh" not in b.page("/files/fonts") and b.page("/files/fonts").count("loading=lazy") >= 4
