"""2.11.0, the first five changes of the usability review: a feed that is switched on joins the Display
order; a Schedule button; Home says when the panel is paused, dark or not answering; the way back is easy
to hit and unsaved changes are asked about (both in the shared files, tried in a browser before a
release); Undo after a bin. Tried on a brand-new board and on a board carrying the settings file that the
published 2.10.1 wrote (tests/data/settings-saved-by-2.10.1.json)."""
import json
import os
import shutil
import time

import pytest

from rpi2dmd_plus import VERSION, order, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.web.server import WebServer
from test_v26 import free_port
from test_v28 import Board

SAVED_BY_2_10_1 = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.10.1.json")
PLAIN = [["clock", 45], ["anim", 45]]
LOST = "Not in Display order"


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.10.1"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param:
        shutil.copy(SAVED_BY_2_10_1, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    app.library.scan()
    app.ha.refresh_list = lambda now=False: None
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.15)
    return Board(app, "http://127.0.0.1:%d" % port, request.param)


def press(b, k, on):
    return b.post("/feeds/toggle", k=k, back="/feeds/builtin", on=on)


def test_an_upgrade_keeps_everything(b):
    assert VERSION >= "2.11"
    if b.up:
        old, s = json.load(open(SAVED_BY_2_10_1)), b.app.settings
        assert {k for k in old if s.snapshot().get(k) != old[k]} <= {"splash_on", "splash_secs", "written_by", "schema", "builtin_on"}
        assert s["feat_weather"] and s["order"] == [["clock", 45], ["anim", 60]]      # an order somebody set is not changed for them ...
        assert LOST in b.page("/feeds/builtin")                                       # ... but the page says why there is no weather


def test_a_feed_that_is_switched_on_joins_the_order(b):
    s = b.app.settings
    s.update({"feat_weather": False, "feat_news": False, "feat_football": False, "feat_countdown": False, "football_key": "x",
              "feat_feed": False, "weather_lat": "53.8", "weather_lon": "-1.5", "order": PLAIN})
    press(b, "b:football", 1)                          # it has its own button on Home
    assert s["feat_football"] and s["order"] == PLAIN
    press(b, "b:weather", 1)
    assert s["order"] == PLAIN + [["builtin", 45]] and LOST not in b.page("/feeds/builtin")
    assert "Built-in feeds" in b.page("/")
    s.update({"order": PLAIN})                         # taken out on purpose: a second feed doesn't bring it back
    press(b, "b:news", 1)
    assert s["order"] == PLAIN and b.page("/feeds/builtin").count(LOST) == 2
    press(b, "b:news", 0)
    press(b, "b:weather", 0)
    assert s["order"] == PLAIN and LOST not in b.page("/feeds/builtin")
    press(b, "b:weather", 1)                           # but the first one of all does
    assert s["order"] == PLAIN + [["builtin", 45]]
    full = [["clock", 45], ["anim", 45]] * 4
    s.update({"order": full, "feat_weather": False, "feat_news": False})
    press(b, "b:weather", 1)                           # no room: it says so
    assert s["order"] == full and LOST in b.page("/feeds/builtin")
    s.update({"order": PLAIN})
    for on in (1, 0, 1):
        press(b, "mintyserver", on)
    assert s["order"] == PLAIN + [["minty", 45]]


def test_the_step_joins_once():
    for kind in ("builtin", "minty", "ha"):
        assert order.with_step(PLAIN, kind) == PLAIN + [[kind, 45]] == order.with_step(order.with_step(PLAIN, kind), kind)


def test_schedule_has_its_own_button(b):
    page = b.page("/message")
    assert '<button type=button class="send sec" id=sl>Schedule</button><button type=button class=send id=sb>Send now</button>' in page
    assert 'data-ask="Leave without sending?"' in page


def test_home_says_why_the_panel_is_dark(b):
    app, s = b.app, b.app.settings
    s.update({"dark_on": False})
    state = lambda: json.loads(b.page("/api/playing"))["st"]
    assert "id=hst" not in b.page("/") and "id=off hidden" in b.page("/") and state() == ""
    app.engine.set_paused(True)
    page = b.page("/")
    assert "The display is paused" in page and 'd.st!="paused"' in page and state() == "paused"
    b.post("/action", a="system", do="resume")
    assert not app.engine.paused and "id=hst" not in b.page("/")
    m = int(time.strftime("%H")) * 60 + int(time.strftime("%M")) // 30 * 30
    hhmm = lambda v: "%02d:%02d" % (v % 1440 // 60, v % 60)
    s.update({"dark_on": True, "dark_from": hhmm(m), "dark_to": hhmm(m + 60)})
    assert "Dark period until %s</b>" % hhmm(m + 60) in b.page("/") and state() == "dark"
    app.bright.wake()                                  # a message lights the screen for a while
    assert state() == "" and "Dark period until" not in b.page("/")


def test_a_removed_message_can_come_back(b):
    app = b.app
    for i in range(3):
        assert app.scheduled.add("Later %d" % i, "arcade", "small", "white", 60, time.time() + 600 * (i + 1))
    first = app.scheduled.list()[0]
    assert "class=undo" not in b.page("/message/scheduled")
    _, page, _ = b.post("/message/cancel", id=first["id"])
    assert "<b>Message removed</b>" in page and len(app.scheduled.list()) == 2
    _, page, url = b.post("/undo")
    assert url.endswith("/message/scheduled") and app.scheduled.list()[0] == first and "class=undo" not in page
    b.post("/undo")                                    # once only
    assert len(app.scheduled.list()) == 3
    b.post("/message/cancel", id=first["id"])
    app.undo["at"] -= 11                               # the strip has gone
    assert "class=undo" not in b.page("/message/scheduled")
    app.undo["at"] -= 60                               # and later still, a press does nothing
    b.post("/undo")
    assert len(app.scheduled.list()) == 2
    b.post("/message/cancel", id=app.scheduled.list()[0]["id"])
    while app.scheduled.add("More", "arcade", "small", "white", 60, time.time() + 9000):
        pass
    b.post("/undo")
    assert len(app.scheduled.list()) == 5
    assert b.get("/undo")[0] == 200 and len(app.scheduled.list()) == 5


def test_a_removed_reading_comes_back_as_it_was(b):
    app, s = b.app, b.app.settings
    s.update({"use_ha": True, "ha_url": "http://ha.local:8123", "ha_token": "t", "ha_linked": True, "ha_on": ["sensor.a", "sensor.b"],
              "ha_removed": [], "ha_groups_removed": [], "feed_groups_off": [], "feat_feed": False})
    app.feed.replace("h", [app.ha.piece({"entity_id": "sensor." + i, "state": "20", "attributes": {
        "friendly_name": n, "device_class": "temperature", "unit_of_measurement": "C"}}) for i, n in (("a", "Attic"), ("b", "Bath"), ("c", "Cellar"))])
    group, room = "/feeds/source?src=h", "/feeds/readings?src=h&g=temperature"
    assert "2 of 3 shown" in b.page(group)
    _, page, _ = b.post("/feeds/remove", k="g:h:temperature", back=group)
    assert "Temperatures removed</b>" in page and s["ha_on"] == [] and s["ha_groups_removed"] == ["temperature"]
    _, page, url = b.post("/undo")
    assert url.endswith(group) and "2 of 3 shown" in page and s["ha_groups_removed"] == [] and set(s["ha_on"]) == {"sensor.a", "sensor.b"}
    for i, name, on in (("sensor.b", "Bath", True), ("sensor.c", "Cellar", False)):
        _, page, _ = b.post("/feeds/remove", k="i:h:" + i, back=room)
        assert "<b>%s removed</b>" % name in page and "<b>%s</b>" % name not in page and s["ha_removed"] == [i]
        _, page, _ = b.post("/undo")
        assert "<b>%s</b>" % name in page and s["ha_removed"] == [] and (i in s["ha_on"]) is on
    s.update({"order": PLAIN})
    assert LOST in b.page("/feeds")


def test_undo_needs_the_password(b):
    b.app.scheduled.add("Later", "arcade", "small", "white", 60, time.time() + 600)
    b.post("/message/cancel", id=b.app.scheduled.list()[0]["id"])
    b.pw = "wrong"
    assert b.post("/undo")[0] == 401 and b.app.scheduled.list() == []
