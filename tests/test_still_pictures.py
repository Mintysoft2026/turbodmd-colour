"""A picture that has not changed is not drawn or sent to the panel again, except once a second.
What the panel shows is compared, frame by frame, with drawing everything every time."""
import json
import os
import shutil
import sys
import time
import types

import pytest
from PIL import Image

from rpi2dmd_plus import clockfonts, engine as engine_mod, football, messages, screens, system
from rpi2dmd_plus.app import App
from test_next_animation import SAVED_BY_2_13_0, gif

T0 = 1798459170.0                 # 28 Dec 2026, half a minute before a new minute


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.13.0"])
def app(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif" / "Show").mkdir(parents=True)
    if request.param:
        shutil.copy(SAVED_BY_2_13_0, str(d / "settings.json"))
    a = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    a.settings.update({"transition": "fade", "football_on": False, "dark_on": False})
    a.engine.startup = None
    a.clip = gif(d / "media" / "gif" / "Show" / "a.gif", 30, 1, ms=100)
    return a


class Clock:
    """time.time() and time.localtime() moved along by hand."""

    def __init__(self, monkeypatch, start=T0):
        self.now = start
        real = time.localtime
        monkeypatch.setattr(time, "time", lambda: self.now)
        monkeypatch.setattr(time, "localtime", lambda t=None: real(self.now if t is None else t))


def run(app, clock, make, seconds, every=False, monkeypatch=None, events=()):
    """The dots of each frame while a screen has the panel, and how many times it was really drawn."""
    e = app.engine
    clock.now = T0
    if every:
        monkeypatch.setattr(engine_mod, "REDRAW_S", -1.0)
    else:
        monkeypatch.setattr(engine_mod, "REDRAW_S", 1.0)
    e.current = e.drawn = e.trans_from = None
    e.last_frame = Image.new("RGB", app.size)
    sc = make()
    sc.t0 = clock.now
    e.anim, e.idle, e.note_mode = None, None, False
    drawn, real = [], sc.frame
    sc.frame = lambda ms: (drawn.append(ms), real(ms))[1]
    if isinstance(sc, (screens.NoteScreen, messages.MessageScreen)):
        e.note_screen, e.note_mode, e.hold_until = sc, True, 0
    else:
        sc.length_ms = None
        e.anim = sc
    out, todo = [], list(events)
    for i in range(int(seconds * 30)):
        clock.now = T0 + i / 30.0
        while todo and todo[0][0] <= i / 30.0:
            todo.pop(0)[1]()
        img, _ = e.render()
        out.append(img.convert("RGB").tobytes())
    return out, len(drawn)


def kinds(app):
    app.settings.update({"feat_feed": True, "feat_mqtt": True, "feed_learn_until": -1, "feed_items_off": [], "feed_groups_off": [],
                         "countdown_date": "2027-01-05", "countdown_name": "HOLIDAY"})
    for i in range(7):
        app.feed.update("car.r%d" % i, json.dumps({"label": "R%d" % i, "text": "%d%%" % i, "value": i * 10, "unit": "%", "order": i,
                                                   "ts": T0 - 90, "stale_after_s": 100 if i % 2 else 9999}).encode(), "m")
    board = [[1 + (r * c) % 26 for c in range(15)] for r in range(3)]
    flaps = [[[(r + c + k) % 27 for c in range(15)] for r in range(3)] for k in range(8)]
    app.live.data["weather"] = {"code": 61, "temp": 5, "hi": 7, "lo": 1, "rain": 40, "wind": 9, "hours": list(range(24))}
    app.live.data["news"] = ["ONE HEADLINE", "ANOTHER HEADLINE"]
    match = {"h": "ARS", "a": "CHE", "hs": 2, "as": 1, "state": "live"}
    return {
        "clock": (lambda: screens.ClockScreen(app), True),
        "animation": (lambda: screens.GifScreen(app, app.clip), True),
        "message": (lambda: messages.MessageScreen(app, "HI", "arcade", "medium", "white"), True),
        "scrolling message": (lambda: messages.MessageScreen(app, "A LONG MESSAGE " * 8, "arcade", "large", "white"), False),
        "vestaboard": (lambda: screens.NoteScreen(app, flaps, 90, board), True),
        "feed": (lambda: screens.FeedScreen(app, "feed", 4000), True),
        "countdown": (lambda: screens.CountdownScreen(app, "countdown", 9000), True),
        "goal": (lambda: screens.GoalScreen(app, "goal", match, "h"), False),
        "ip": (lambda: screens.IpScreen(app), False),
        "test": (lambda: screens.TestScreen(app, "walk"), False),
    }


@pytest.mark.parametrize("corner", [False, True])
@pytest.mark.parametrize("name", ["clock", "animation", "message", "scrolling message", "vestaboard", "feed", "countdown", "goal", "ip", "test"])
def test_every_frame_is_the_same_as_before(app, monkeypatch, name, corner):
    clock = Clock(monkeypatch)
    make, saves = kinds(app)[name]
    app.settings.update({"always_clock": corner, "clock_colour": "red"})
    was, n = run(app, clock, make, 35, True, monkeypatch)
    now, m = run(app, clock, make, 35, False, monkeypatch)
    assert len(was) == len(now) == 1050 and [i for i in range(1050) if was[i] != now[i]] == []
    assert n == 1050 and (m < 420 if saves else m == n)


def test_the_rainbow_clock_keeps_moving(app, monkeypatch):
    clock = Clock(monkeypatch)
    key = next(k for k in clockfonts.COLOUR_KEYS if clockfonts.moving(k))
    app.settings.update({"clock_colour": key})
    assert run(app, clock, lambda: screens.ClockScreen(app), 3, False, monkeypatch)[1] == 90
    assert sum(clockfonts.moving(k) for k in clockfonts.COLOUR_KEYS) == 1


def test_a_colour_that_moves_is_known_to_move():
    for k in clockfonts.COLOUR_KEYS:
        changes = any(clockfonts.fill(k, (60, 20), 0).tobytes() != clockfonts.fill(k, (60, 20), ms).tobytes() for ms in range(33, 4000, 33))
        assert changes == clockfonts.moving(k)


def test_changes_show_on_the_very_next_frame(app, monkeypatch):
    clock = Clock(monkeypatch)
    for size in ("regular", "large"):
        app.settings.update({"always_clock": True, "corner_clock_size": size})
        flip = [(2.5, lambda: app.settings.update({"always_clock": False})), (4.4, lambda: app.settings.update({"always_clock": True})),
                (5.5, lambda: app.settings.update({"corner_clock_size": "large" if size == "regular" else "regular"})),
                (6.6, lambda: app.settings.update({"countdown_name": "PARTY"}))]
        make = kinds(app)["countdown"][0]
        was = run(app, clock, make, 9, True, monkeypatch, flip)[0]
        app.settings.update({"always_clock": True, "corner_clock_size": size, "countdown_name": "HOLIDAY"})
        assert was == run(app, clock, make, 9, False, monkeypatch, flip)[0] and len(set(was)) > 3


def test_football_scores_change_at_once(app, monkeypatch):
    clock = Clock(monkeypatch)
    rows = [{"h": "ARS", "a": "CHE", "hs": 0, "as": 0, "state": "live"}] * 4
    monkeypatch.setattr(app.live, "football_panel", lambda now=None: (rows, False))

    def goal():
        nonlocal rows
        rows = [dict(rows[0], hs=1)] + rows[1:]

    def go(every):
        nonlocal rows
        rows = [dict(r, hs=0) for r in rows]
        return run(app, clock, lambda: screens.FootballScreen(app), 20, every, monkeypatch, [(3.3, goal)])
    app.settings.update({"always_clock": False})
    (was, _), (now, m) = go(True), go(False)
    assert was == now and len(set(now)) >= 3 and m < 40 and football.PAGE_S


def test_transitions_are_drawn_in_full(app, monkeypatch):
    clock = Clock(monkeypatch)
    e = app.engine
    monkeypatch.setattr(e, "_prepare_gif", lambda: None)

    def go(redraw):
        monkeypatch.setattr(engine_mod, "REDRAW_S", redraw)
        clock.now, e.current, e.idle, e.anim, e.note_mode, e.drawn = T0, None, None, None, False, None
        app.settings.update({"order": [["clock", 5], ["anim", 5]], "gif_on": True, "transition": "fade", "clock_colour": "red"})
        e.last_frame = Image.new("RGB", app.size)
        e.order_changed()
        out = []
        for i in range(600):
            clock.now = T0 + i / 30.0
            out.append(e.render()[0].convert("RGB").tobytes())
        return out
    assert go(-1.0) == go(1.0)


# ---------------- what is sent to the LEDs ----------------
@pytest.fixture
def panel(monkeypatch, tmp_path):
    """The real MatrixBackend with a stand-in for the panel library."""
    sent = []

    class Canvas:
        brightness = 100

        def SetImage(self, img):
            self.img = img.tobytes()

        def Clear(self):
            self.img = b"dark"

    class Matrix:
        width, height, brightness = 128, 32, 100

        def __init__(self, options=None):
            self.other = Canvas()

        CreateFrameCanvas = staticmethod(Canvas)

        def SwapOnVSync(self, c):
            sent.append((c.img, c.brightness))
            c, self.other = self.other, c
            return c
    monkeypatch.setitem(sys.modules, "rgbmatrix", types.SimpleNamespace(RGBMatrix=Matrix, RGBMatrixOptions=types.SimpleNamespace))
    from rpi2dmd_plus.backend import MatrixBackend
    from rpi2dmd_plus.settings import Settings
    clock = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    b = MatrixBackend(Settings(str(tmp_path / "s.json")), None)
    return b, sent, clock


def test_the_panel_is_only_sent_what_has_changed(panel):
    b, sent, clock = panel
    red, blue = Image.new("RGB", (128, 32), (255, 0, 0)), Image.new("RGB", (128, 32), (0, 0, 255))
    for _ in range(10):
        b.show(red.copy(), 80)
    assert len(sent) == 1
    b.show(red, 40)                                       # brightness alone
    assert sent[-1] == (red.tobytes(), 40)
    b.show(blue, 40)
    b.show(red, 40)
    assert [s[0] for s in sent[-2:]] == [blue.tobytes(), red.tobytes()]
    b.show(red, 0)
    b.show(blue, 0)                                       # the dark period
    assert sent[-1][0] == b"dark" and len(sent) == 5
    assert b.last_sign() and b._last is blue              # the preview still follows
    b.show(blue, 40)
    assert sent[-1] == (blue.tobytes(), 40)
    clock[0] += 1.01                                      # and once a second all the same
    b.show(blue, 40)
    assert len(sent) == 7
