"""2.9.0: four tabs at the bottom, Clock setup and Board setup under Settings, a clock with no off
switch, eight steps in the Display order, the Firmware update page and the hidden Revert page.
Every part is tried on a brand-new board and on a board carrying the settings file that the
published 2.8.0 wrote (tests/data/settings-saved-by-2.8.0.json, with Show clock unticked and
six steps in its Display order)."""
import json
import os
import re
import shutil
import time

import pytest
from PIL import Image

from rpi2dmd_plus import VERSION, order, screens, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.settings import Settings
from rpi2dmd_plus.web.server import WebServer
from test_v26 import free_port, with_previous
from test_v28 import Board

HERE = os.path.dirname(__file__)
SAVED_BY_2_8_0 = os.path.join(HERE, "data", "settings-saved-by-2.8.0.json")


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.8.0"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif" / "Arcade").mkdir(parents=True)
    Image.new("RGB", (8, 8), (200, 0, 0)).save(str(d / "media" / "gif" / "Arcade" / "A.gif"))
    if request.param:
        shutil.copy(SAVED_BY_2_8_0, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    app.library.scan()
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.15)
    return Board(app, "http://127.0.0.1:%d" % port, request.param)


def test_an_upgrade_keeps_everything_but_the_clock_switch(b):
    s = b.app.settings
    assert s["schema"] == 11 and "clock_on" not in s.snapshot()
    if not b.up:
        assert s["order"] == [["clock", 45], ["anim", 45]]
        return
    old = json.load(open(SAVED_BY_2_8_0))
    assert old["clock_on"] is False
    for k in old:
        if k not in ("splash_on", "splash_secs", "clock_on", "builtin_on", "schema", "written_by", "feat_trains", "info_colours", "football_team") and not k.startswith("trains_"):
            assert s[k] == old[k], k
    assert "clock_on" not in Settings(s.path).snapshot()                             # and after a restart


def test_the_clock_always_shows_when_it_is_in_the_list(b):
    e = b.app.engine
    e.order_changed()
    assert isinstance(e._next_step(0), screens.ClockScreen)
    b.app.settings.update({"order": [["minty", 45]], "feat_feed": True})              # listed, but nothing to show
    e.order_changed()
    assert isinstance(e._next_step(0), screens.ClockScreen)
    assert "Show clock" not in b.page("/display/clock") and "clock_on" not in b.page("/diag/report")
    b.post("/action", a="switch", k="clock_on", v="0")                               # an old page's switch does nothing
    assert "clock_on" not in b.app.settings.snapshot()


def test_eight_steps(b):
    want = [["clock", 20], ["anim", 30], ["clock", 45], ["builtin", 60], ["clock", 120], ["anim", 180], ["clock", 300], ["builtin", 45]]
    b.post("/display/order", **{k: v for i, (kind, secs) in enumerate(want, 1) for k, v in (("k%d" % i, kind), ("t%d" % i, str(secs)))})
    assert b.app.settings["order"] == want and Settings(b.app.settings.path)["order"] == want
    o = b.page("/display/order")
    assert o.count("class=ostp") == 8 and "n>=8" in o and [int(n) for n in re.findall(r"class=n>(\d)<", o)] == list(range(1, 9))
    assert re.findall(r'<option value="(\w+)" selected', o)[:4] == ["clock", "20", "anim", "30"]
    assert "Clock" in b.page("/") and len(order.clean(want + [["anim", 45]])) == 8


def test_clock_is_offered_unless_a_neighbour_is_the_clock(b):
    """The page's own script does this in the browser; what is stored follows the same rule."""
    o = b.page("/display/order")
    assert not re.search(r'<option value="clock"[^>]*data-off', o)                   # never greyed out for good
    b.post("/display/order", k1="clock", t1="45", k2="clock", t2="45", k3="anim", t3="45", k4="clock", t4="45")
    assert b.app.settings["order"] == [["clock", 45], ["anim", 45]]


def test_firmware_update_page(b):
    u = b.app.updater
    body = b.page("/updates")
    assert "<div class=title>Firmware update</div>" in body and "Firmware version <b>%s</b> installed" % VERSION in body
    assert "<div class=ucheck>Checking for updates... please wait</div>" in body
    u.check = lambda: True
    u.latest = {"version": VERSION, "package": "x"}
    assert json.loads(b.page("/api/firmware"))["available"] == ""
    u.error = "could not read it"
    assert json.loads(b.page("/api/firmware"))["error"] == "Could not check for updates"
    u.error, u.latest = "", {"version": "9.9.9", "package": "x"}
    assert json.loads(b.page("/api/firmware"))["available"] == "9.9.9"


def test_revert_page(b, tmp_path, monkeypatch):
    restarts = []
    monkeypatch.setattr(b.app.updater, "restart", lambda: restarts.append(1))
    monkeypatch.setattr(system, "can_switch_old", lambda: False)
    body = b.page("/revert")
    assert "There is no previous version on this board" in body and "Original software" not in body and "<button" not in body
    assert b.get("/revert", auth=False)[0] == 401
    assert b.get("/old-system")[2].endswith("/revert")
    with_previous(b.app, tmp_path)
    body = b.page("/revert")
    assert "Revert to version 2.5.0</button>" in body and "confirm(" in body and " class=on" not in body.split("<nav>")[1]
    b.post("/revert")                                                                # nothing asked for: nothing done
    assert restarts == []
    assert "Going back to version 2.5.0" in b.post("/revert", a="rollback")[1] and restarts == [1]
    if b.up:                                                                         # 2.8.0's own settings are back, switch and all
        now = json.load(open(b.app.settings.path))
        assert now["clock_on"] is False and now["schema"] == 8 and now["skip_version"] == VERSION


def test_board_setup_keeps_each_choice(b):
    s = b.app.settings
    for form in ({"brightness": "40"}, {"k": "dark", "on": "1"}, {"dark_from": "21:00"}, {"dark_to": "05:30"}):      # 2.13.0: one at a time, no Save
        _, _, url = b.post("/display", **form)
    assert url.endswith("/display") and (s["brightness"], s["dark_on"], s["dark_from"], s["dark_to"]) == (40, True, "21:00", "05:30")
    assert "Brightness 40% · Dark period 21:00 to 05:30" in b.page("/settings")
    b.post("/display", brightness="50")                                              # from a page left open since 2.8.0
    assert s["brightness"] == 50 and s["dark_on"] is True


def test_website_help_gives_the_address():
    site = open(os.path.join(os.path.dirname(HERE), "docs", "index.html")).read()
    assert "http://turbodmd-colour.local/revert" in site
