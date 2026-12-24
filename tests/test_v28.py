"""2.8.0: two tabs (Home and Settings), Board setup, the Animation and font manager, Diagnostics and
Wi-Fi settings as short menus, the hidden old-system page, and the Wi-Fi setup steps on the panel.
Every part is tried on a brand-new board and on a board carrying the settings file that the
published 2.7.0 wrote (tests/data/settings-saved-by-2.7.0.json, with animations switched off)."""
import base64
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest
from PIL import Image

from rpi2dmd_plus import order, screens, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.settings import Settings
from rpi2dmd_plus.web.server import WebServer
from test_v26 import free_port

HERE = os.path.dirname(__file__)
SAVED_BY_2_7_0 = os.path.join(HERE, "data", "settings-saved-by-2.7.0.json")

HOME = ["/message", "/message/scheduled", "/display/order", "/feeds", "/feeds/builtin",
        "/feeds/setup", "/feeds/connection"]
SETTINGS = ["/display", "/display/clock", "/files", "/files/add", "/files/addfonts", "/files/folders", "/files/fonts", "/wifi", "/wifi/network", "/wifi/password",
            "/wifi/name", "/wifi/timezone", "/diag", "/diag/report", "/diag/readout", "/settings/tests", "/settings/system",
            "/settings/panel", "/settings/panel/more", "/settings/splash"]


class Board:
    def __init__(self, app, base, up):
        self.app, self.base, self.up, self.pw = app, base, up, app.settings["admin_password"]

    def get(self, path, data=None, auth=True):
        r = urllib.request.Request(self.base + path, data=data)
        if auth:
            r.add_header("Authorization", "Basic " + base64.b64encode(("admin:" + self.pw).encode()).decode())
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, resp.read().decode(), resp.url
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), e.url

    def page(self, path):
        code, body, _ = self.get(path)
        assert code == 200 and "Something went wrong" not in body, path
        return body

    def post(self, path, **form):
        return self.get(path, data=urllib.parse.urlencode(form).encode())


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.7.0"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif" / "Arcade").mkdir(parents=True)
    for n in ("A", "B"):
        Image.new("RGB", (8, 8), (200, 0, 0)).save(str(d / "media" / "gif" / "Arcade" / (n + ".gif")))
    if request.param:
        shutil.copy(SAVED_BY_2_7_0, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    app.library.scan()
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.15)
    return Board(app, "http://127.0.0.1:%d" % port, request.param)


# ---------------- the menus ----------------
def test_four_tabs_and_the_right_one_is_lit(b):
    for tab, paths in (("/", ["/"] + HOME), ("/settings", ["/settings"] + SETTINGS), ("/updates", ["/updates"]), ("/info", ["/info"])):
        for p in paths:
            nav = b.page(p).split("<nav>")[1].split("</nav>")[0]
            assert re.findall(r"<span>(.*?)</span></a>", nav) == ["Home", "Settings", "Firmware<br>update", "About"], p
            assert re.findall(r'href="([^"]+)" class=on', nav) == [tab], p


def test_every_page_has_a_way_back_and_can_be_reached(b):
    for p in HOME + SETTINGS:
        assert "class=back" in b.page(p), p
    for p in ("/", "/settings", "/updates", "/info"):
        assert "class=back" not in b.page(p), p
    seen, todo = set(), ["/", "/settings"]
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        for h in re.findall(r'href="?(/[^">\s]*)', b.page(p)):
            if not h.startswith(("/static", "/apple", "/manifest", "/diag.txt")):
                todo.append(h.replace("&amp;", "&"))
    assert set(HOME + SETTINGS) <= seen, set(HOME + SETTINGS) - seen
    assert not any("old-system" in p or "revert" in p or "mintyserver" in p for p in seen)


def rows(body):
    return re.findall(r"<b>([^<]+)</b>", body.split("<main>")[1].split("<footer>")[0])


def test_the_rows_of_each_menu(b):
    home = rows(b.page("/"))
    assert [r for r in home if r != "Change the password"] == ["Display order", "Feeds", "Display a custom message"]
    assert rows(b.page("/display")) == ["Display brightness", "Dark period"]
    assert rows(b.page("/settings")) == ["Clock setup", "Board setup", "Animation and font manager", "Wi-Fi settings",
                                           "Diagnostics", "Splash screen"]
    assert rows(b.page("/files")) == ["Add animations", "Add fonts", "Installed animations", "Installed fonts"]
    assert rows(b.page("/diag")) == ["Panel tests", "Status report", "Display panel hardware", "Settings readout", "Pause, restart or shut down"]
    assert rows(b.page("/wifi")) == ["Network", "Admin password", "Name on the network", "Time zone"]


def test_what_to_display_is_gone(b):
    assert "What to display" not in "".join(b.page(p) for p in ["/", "/settings"] + HOME)
    code, body, url = b.get("/what")                       # an old bookmark lands on the page that replaced it
    assert code == 200 and url.endswith("/display/order") and "Display order" in body


# ---------------- animations: the Display order is their only switch ----------------
def test_animations_that_were_off_stay_off_and_can_be_switched_on(b):
    s = b.app.settings
    assert s["schema"] == 9 and "spotify_art" not in s.snapshot()
    if not b.up:
        assert s["order"] == [["clock", 45], ["anim", 45]] and s["gif_on"] is True
        return
    assert s["order"] == [["clock", 45], ["builtin", 45], ["minty", 45]] and s["gif_on"] is False
    assert Settings(s.path)["order"] == s["order"]                                   # and after a restart
    b.post("/display/order", k1="clock", t1="45", k2="builtin", t2="45")
    assert s["gif_on"] is False
    b.post("/display/order", k1="clock", t1="45", k2="anim", t2="30")
    assert s["gif_on"] is True and s["order"] == [["clock", 45], ["anim", 30]]
    names = [b.app.engine._next_step(0).name for _ in range(2)]
    assert len(set(names)) == 2                                                      # an animation really comes up


def test_an_owner_with_animations_on_keeps_the_step(tmp_path):
    import json
    d = json.load(open(SAVED_BY_2_7_0))
    d["gif_on"] = True
    (tmp_path / "settings.json").write_text(json.dumps(d))
    assert Settings(str(tmp_path / "settings.json"))["order"] == d["order"]
    d.update(gif_on=False, order=[["anim", 45]])                                      # nothing else listed: the clock
    (tmp_path / "settings.json").write_text(json.dumps(d))
    assert Settings(str(tmp_path / "settings.json"))["order"] == [["clock", 45]]


def test_home_assistants_animations_switch_adds_the_step(b):
    s = b.app.settings
    s.update({"gif_on": False, "order": [["clock", 45], ["builtin", 60]]})
    b.app.set_feature("animations", True)
    assert s["gif_on"] is True and s["order"] == [["clock", 45], ["builtin", 60], ["anim", 45]]
    b.app.set_feature("animations", True)
    assert len(s["order"]) == 3
    full = [["clock", 45], ["builtin", 45], ["clock", 45], ["builtin", 45], ["clock", 45], ["builtin", 45], ["clock", 45], ["builtin", 45]]
    assert order.with_animations(full) == full[:7] + [["anim", 45]]


# ---------------- Diagnostics ----------------
def test_panel_tests(b):
    body = b.page("/settings/tests")
    assert body.count("<option") == len(screens.PANEL_TESTS) + 2 and "data-ok=\"Every dot lit red on all panels.\"" in body
    _, body, url = b.post("/settings/tests", t="rowA")
    assert url.endswith("?t=rowA") and '<option value="rowA" selected' in body and b.app.engine.test
    b.post("/settings/tests", t="stop")
    assert b.app.engine.test is None
    b.post("/settings/tests", t="<script>")
    assert b.app.engine.test is None
    for t in ("colour", "logo"):
        b.post("/settings/tests", t=t)
        assert b.app.engine.test.frame(0).size == b.app.size


def test_report_and_readout(b):
    b.app.settings.update({"trains_key": "SECRET-TRAINS"})
    rep, out = b.page("/diag/report"), b.page("/diag/readout")
    assert "Board ID: TC-" in rep and "Send report by email" in rep and "/diag.txt" in rep
    assert "brightness" in out
    assert "SECRET-TRAINS" not in rep + out
    if b.up:                                               # (a new board's password is also part of its name)
        assert b.pw not in rep + out
    assert "Sign out" in b.page("/diag")


# ---------------- Wi-Fi settings ----------------
def test_wifi_pages(b):
    assert ("Still the starting password" in b.page("/wifi")) is (not b.up)
    assert "turbodmd-wifi.txt" in b.page("/wifi/network")
    _, _, url = b.post("/wifi/name", hostname="games-room")
    assert url.endswith("/wifi") and b.app.settings["hostname"] == "games-room" and "games-room.local" in b.page("/wifi")
    b.post("/wifi/timezone", timezone="Europe/Paris")
    assert b.app.settings["timezone"] == "Europe/Paris"
    assert "NOT changed" in b.post("/wifi/password", p1="abc", p2="abc")[1]
    b.post("/wifi/password", p1="brand-new-pw", p2="brand-new-pw")
    assert b.app.settings["admin_password"] == "brand-new-pw" and b.get("/wifi")[0] == 401


# ---------------- the old system ----------------
def test_old_system_page_is_hidden_and_shows_the_way_back(b, monkeypatch):
    ran = []
    monkeypatch.setattr(system, "switch_to_old", lambda: ran.append(1))
    assert "Original software" not in b.page("/old-system")          # 2.9.0: this address leads to /revert
    b.post("/revert", a="original")
    assert "old system" not in b.page("/settings/system").lower() + b.page("/diag").lower()
    monkeypatch.setattr(system, "can_switch_old", lambda: True)
    b.app.ip = "192.168.1.50"
    assert b.get("/revert", auth=False)[0] == 401
    body = b.page("/revert")
    for want in ("ssh pi@192.168.1.50", "ssh-keygen -R 192.168.1.50", "sudo bash /boot/*-switch.sh plus", "confirm("):
        assert want in body, want
    assert "old system" not in b.page("/settings/system").lower() + b.page("/diag").lower()
    b.post("/old-system")
    b.post("/action", a="system", do="old")                # the old button's address no longer does it
    time.sleep(1.7)
    assert ran == []
    assert "ssh pi@192.168.1.50" in b.post("/revert", a="original")[1]
    time.sleep(1.7)
    assert ran == [1]


# ---------------- Wi-Fi setup steps on the panel ----------------
def test_setup_steps_take_turns(b):
    e = b.app.engine
    e.set_setup(True, "TurboDMD-Colour-Setup", "10.42.0.1")
    sc = e._owner(time.time())[0]
    assert isinstance(sc, screens.SetupScreen) and time.time() - sc.t0 < 2
    assert [t[1] for t in sc.steps] == ["OPEN WI-FI SETTINGS", "TurboDMD-Colour-Setup", "HOME WI-FI NETWORK", "10.42.0.1"]
    frames = [sc.frame(i * sc.STEP_MS + 10) for i in range(5)]
    assert len({f.tobytes() for f in frames}) == 4 and frames[4].tobytes() == frames[0].tobytes()
    for f in frames:                                       # nothing runs off the side
        assert f.size == (128, 32) and f.getbbox()[0] >= 0 and f.getbbox()[2] <= 128
    assert screens.text_width("TurboDMD-Colour-Setup") <= 128
    e.set_setup(False)


def test_connected_screen_shows_the_address_for_a_minute(b):
    e = b.app.engine
    b.app.ip = "192.168.1.50"
    e.show_connected()
    e.show_startup(ip_only=True)                           # the "new address" screen does not push it off
    sc = e._owner(time.time())[0]
    assert isinstance(sc, screens.ConnectedScreen) and sc.length_ms == 60000 and not sc.done(59000) and sc.done(60001)
    one = sc.frame(0).tobytes()
    b.app.settings.update({"hostname": "a-very-long-name-for-one-board"})     # too long to show: the IP address instead
    assert sc.frame(0).tobytes() != one and sc.frame(0).getbbox()
