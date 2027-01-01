"""2.9.1: pages don't move while they load, the phone keeps the logo and the style, and nothing says
"on trial". Tried on a brand-new board and on a board carrying the settings file that the published
2.9.0 wrote (tests/data/settings-saved-by-2.9.0.json)."""
import hashlib
import json
import os
import shutil
import time
import urllib.request

import pytest
from PIL import Image

from rpi2dmd_plus import VERSION, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.web.server import BRANDING, STATIC, WebServer
from test_family import TABS_JS_SHA256
from test_v26 import free_port
from test_v28 import Board

SAVED_BY_2_9_0 = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.9.0.json")


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.9.0"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif" / "Arcade").mkdir(parents=True)
    Image.new("RGB", (8, 8), (200, 0, 0)).save(str(d / "media" / "gif" / "Arcade" / "A.gif"))
    if request.param:
        shutil.copy(SAVED_BY_2_9_0, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    app.library.scan()
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.15)
    return Board(app, "http://127.0.0.1:%d" % port, request.param)


def get(url):
    r = urllib.request.urlopen(url)
    return r.headers, r.read()


def test_an_upgrade_keeps_everything(b):
    if b.up:
        old, s = json.load(open(SAVED_BY_2_9_0)), b.app.settings
        assert len(old["order"]) == 8
        for k in old:
            if k not in ("splash_on", "splash_secs", "written_by", "schema", "builtin_on", "feat_trains", "info_colours", "football_team") and not k.startswith("trains_"):
                assert s[k] == old[k], k


def test_the_phone_keeps_what_every_page_uses(b):
    base = b.base
    body = b.page("/")
    for f, ctype in (("family.css", "text/css"), ("style.css", "text/css"), ("tabs.js", "application/javascript"), ("logo.webp", "image/webp")):
        url = "/static/%s?v=%s" % (f, VERSION)
        assert url in body
        h, _ = get(base + url)
        assert h.get_all("Cache-Control") == ["max-age=31536000, immutable"] and h["Content-Type"] == ctype
        h, _ = get(base + "/static/" + f)                      # without the version: only for a while
        assert h.get_all("Cache-Control") == ["max-age=3600"]
    h, _ = get(base + "/login")
    assert h.get_all("Cache-Control") == ["no-store"]          # pages themselves are never kept


def test_the_logo_has_its_place_before_it_arrives(b):
    w, h = Image.open(os.path.join(BRANDING, "logo.webp")).size
    assert (w, h) == (720, 240) and os.path.getsize(os.path.join(BRANDING, "logo.webp")) < 25000
    for path in ("/", "/settings", "/updates", "/info", "/display/order", "/revert"):
        assert "?v=%s width=720 height=240 style='aspect-ratio:3/1'" % VERSION in b.page(path).split("<header>")[1].split("</header>")[0]


def test_nothing_says_on_trial(b, monkeypatch):
    b.app.updater.trial = {"previous": "2.9.0"}
    for path in ("/", "/settings", "/updates", "/revert", "/info", "/diag"):
        assert "on trial" not in b.page(path)
    assert "Try again in a minute" in b.page("/revert")
    b.app.updater.latest = {"version": "99.0.0", "package": "x", "notes": ""}
    assert "is available" not in b.page("/")
    b.app.updater.trial = None
    assert "Version 99.0.0 is available" in b.page("/") and "There is no previous version" in b.page("/revert")


def test_tabs_js_is_the_shared_file():
    assert hashlib.sha256(open(os.path.join(STATIC, "tabs.js"), "rb").read()).hexdigest() == TABS_JS_SHA256
