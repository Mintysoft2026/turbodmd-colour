"""2.14.0, the first speed changes: answers sent at once, the style and script compressed, the picture of
the panel sent only when it has changed, settings saved without holding up the display, readings kept ready for
Settings, and Wi-Fi power saving off only while the web pages are in use.
Tried on a brand-new board and on a board carrying the settings file that the published 2.13.0 wrote."""
import gzip
import http.client
import json
import os
import shutil
import threading
import time

import pytest

from rpi2dmd_plus import diagnostics, system, webuse
from rpi2dmd_plus.app import App
from rpi2dmd_plus.settings import Settings
from rpi2dmd_plus.web.server import STATIC, WebServer
from test_v26 import free_port
from test_v28 import Board

SAVED_BY_2_13_0 = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.13.0.json")


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.13.0"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param:
        shutil.copy(SAVED_BY_2_13_0, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.1)
    board = Board(app, "http://127.0.0.1:%d" % port, request.param)
    board.port = port
    return board


def ask(b, path, **headers):
    import base64
    s = b.app.settings
    c = http.client.HTTPConnection("127.0.0.1", b.port, timeout=5)
    headers["Authorization"] = "Basic " + base64.b64encode(("%s:%s" % (s["admin_user"], s["admin_password"])).encode()).decode()
    c.request("GET", path, headers=headers)
    r = c.getresponse()
    return r.status, r.headers, r.read()


def test_an_upgrade_keeps_everything(b):
    if b.up:
        old, s = json.load(open(SAVED_BY_2_13_0)), b.app.settings.snapshot()
        assert {k for k in old if s.get(k) != old[k]} <= {"splash_on", "splash_secs", "written_by", "schema", "builtin_on"} and s["brightness"] == 65


# ---------------- answers ----------------
def test_an_answer_is_not_held_back(b):
    assert b.app and WebServer(b.app, free_port()).httpd.RequestHandlerClass.disable_nagle_algorithm is True


def test_style_and_script_are_sent_compressed(b):
    for f in ("family.css", "tabs.js", "style.css"):
        plain = open(os.path.join(STATIC, f), "rb").read()
        _, h, body = ask(b, "/static/" + f, **{"Accept-Encoding": "gzip, deflate"})
        assert h["Content-Encoding"] == "gzip" and h["Vary"] == "Accept-Encoding" and gzip.decompress(body) == plain
        _, h, body = ask(b, "/static/" + f)                            # a program that can't unpack
        assert h["Content-Encoding"] is None and body == plain
    _, h, body = ask(b, "/static/logo.webp", **{"Accept-Encoding": "gzip"})
    assert h["Content-Encoding"] is None and body[:4] == b"RIFF"


def test_the_picture_is_sent_only_when_it_has_changed(b):
    from PIL import Image
    code, h, body = ask(b, "/preview.png?scale=1")
    assert code == 200 and h["X-Picture"] and body[:4] == b"\x89PNG"
    code, h2, body = ask(b, "/preview.png?scale=1&seen=" + h["X-Picture"])
    assert (code, body, h2["X-Picture"]) == (204, b"", h["X-Picture"]) and h2["Content-Length"] is None
    b.app.backend.show(Image.new("RGB", b.app.size, (1, 2, 3)), 50)
    code, h3, _ = ask(b, "/preview.png?scale=1&seen=" + h["X-Picture"])
    assert code == 200 and h3["X-Picture"] != h["X-Picture"]
    assert ask(b, "/preview.png")[2] != ask(b, "/preview.png?scale=1")[2]      # as before for a program: six times the size
    assert "/preview.png?scale=1&seen=" in b.page("/")


def test_forms_that_restart_the_board_are_left_to_the_browser(b):
    assert "data-whole" in b.page("/settings/system") and "data-whole" in b.page("/settings/tests")
    assert "data-whole" not in b.page("/message") + b.page("/display/clock")


# ---------------- settings ----------------
def test_a_slow_card_does_not_hold_up_the_display(tmp_path, monkeypatch):
    s = Settings(str(tmp_path / "settings.json"))
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (time.sleep(0.4), real(fd)))
    t = threading.Thread(target=s.update, args=({"brightness": 33},))
    t.start()
    time.sleep(0.1)
    a = time.monotonic()
    assert s["brightness"] == 33 and time.monotonic() - a < 0.1 and t.is_alive()
    t.join()
    assert json.load(open(s.path))["brightness"] == 33


def test_an_answered_save_is_on_the_card_and_the_last_one_wins(tmp_path):
    s = Settings(str(tmp_path / "settings.json"))
    wrong = []

    def many(k):
        for i in range(40):
            s.update({k: "%s-%d" % (k, i)})
            if json.load(open(s.path))[k] != "%s-%d" % (k, i):
                wrong.append((k, i))

    ts = [threading.Thread(target=many, args=(k,)) for k in ("news_url", "weather_place", "countdown_name", "timezone")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not wrong
    d = json.load(open(s.path))
    assert all(d[k] == k + "-39" for k in ("news_url", "weather_place", "countdown_name", "timezone"))
    s.replace_and_freeze({"brightness": 7})
    s.update({"brightness": 50})
    assert json.load(open(s.path)) == {"brightness": 7}


# ---------------- readings ----------------
def test_readings_are_kept_ready_and_never_old(b, monkeypatch):
    n = []
    monkeypatch.setattr(system, "service_restarts", lambda: n.append(1) or 2)
    r = b.app.webuse.readings
    assert any("restarted by itself 2" in p for p in diagnostics.problems(b.app)) and len(n) == 1
    b.page("/settings")
    assert len(n) == 1                                     # Settings uses those
    diagnostics.problems(b.app)
    assert len(n) == 2                                     # the report never does
    r._at -= webuse.STALE_S + 1
    b.page("/settings")
    assert len(n) == 3


# ---------------- Wi-Fi ----------------
@pytest.fixture
def w(b, monkeypatch):
    b.now, b.calls = 10000.0, []
    monkeypatch.setattr(webuse.time, "monotonic", lambda: b.now)
    monkeypatch.setattr(system, "wifi_power_save", lambda on: b.calls.append(on) or True)
    b.app.simulate = False
    return b


def test_wifi_rests_half_an_hour_after_the_last_use(w):
    u = w.app.webuse
    u.service()
    assert w.calls == []                                   # nothing has happened yet
    w.page("/settings")
    u.service()
    assert w.calls == [False] and u.awake
    w.now += 30
    u.service()
    assert w.calls == [False]
    w.now += 40
    u.service()
    assert w.calls == [False, False]                       # joining a network can put it back
    w.now += webuse.REST_AFTER_S
    u.service()
    assert w.calls[-1] is True and not u.awake
    n = len(w.calls)
    w.now += 3600
    u.service()
    assert len(w.calls) == n                               # and then it is left alone
    w.page("/")
    u.service()
    assert w.calls[-1] is False and len(w.calls) == n + 1   # the next use wakes it at once


def test_an_open_page_by_itself_is_not_use(w):
    u = w.app.webuse
    for p in ("/preview.png?scale=1", "/api/playing", "/api/state", "/static/tabs.js", "/display/clock/preview.png?c=red"):
        ask(w, p)
    ask(w, "/", Cookie="auto=1")                           # Home loading itself again
    assert u.last is None
    w.post("/display", brightness="40")
    assert u.last == w.now


def test_wifi_is_left_alone_in_the_setup_hotspot(w):
    w.app.wifi.ap = True
    w.app.webuse.used()
    w.app.webuse.service()
    assert w.calls == []
