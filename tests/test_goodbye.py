"""Shut down and Restart: the MintySoft logo on the panel for 3 seconds, its lights going out at random over 3 more, then the
power-off or restart. Tried on a brand-new board and on boards carrying saved settings from older versions."""
import time

import pytest

from rpi2dmd_plus import goodbye, screens, system, updates
from test_v220 import b  # noqa: F401 (the fixture)


@pytest.fixture
def offs(monkeypatch):
    """Nothing is really switched off, and the clock of the power-off is ours."""
    class Timer:
        made = []

        def __init__(self, secs, do):
            self.secs, self.do = secs, do

        def start(self):
            self.made.append(self)
    Timer.made, calls = [], []
    monkeypatch.setattr(goodbye.threading, "Timer", Timer)
    monkeypatch.setattr(system, "shutdown", lambda: calls.append(1) or 0)
    monkeypatch.setattr(system, "reboot", lambda: calls.append("reboot") or 0)
    return Timer.made, calls


def lit(img):
    return {(i % img.width, i // img.width) for i, c in enumerate(zip(*[iter(img.convert("RGB").tobytes())] * 3)) if c != (0, 0, 0)}


def test_the_screen(b):
    sc = goodbye.GoodbyeScreen(b.app, goodbye.Image.open(goodbye.LOGO).convert("RGB"))
    whole = lit(sc.frame(0))
    assert 1000 < len(whole) < 2500 and lit(sc.frame(2999)) == whole
    was = whole
    for ms, share in ((3750, .75), (4500, .5), (5250, .25), (5900, 1 / 30)):
        now = lit(sc.frame(ms))
        assert now < was and abs(len(now) / len(whole) - share) < .01                    # fewer and fewer, none comes back
        if share == .5:                                                                 # all over the logo, not from one side
            for part in (lambda p: p[0] < 34, lambda p: 36 < p[0] < 88, lambda p: p[0] >= 88, lambda p: p[1] < 16):
                assert .35 < sum(map(part, now)) / sum(map(part, whole)) < .65
        was = now
    assert not lit(sc.frame(6000)) and not lit(sc.frame(60000))


@pytest.mark.parametrize("do,says,done", [("shutdown", "Shutting down: wait 30 seconds before switching off", 1), ("reboot", "Restarting: back in about a minute", "reboot")])
def test_the_power_waits_for_it(b, offs, do, says, done):
    timers, calls = offs
    e, s = b.app.engine, b.app.settings
    s.update({"dark_on": True, "dark_from": "00:00", "dark_to": "23:30", "brightness": 50})
    e.set_progress(10)
    e.set_paused(True)
    p = b.post("/action", a="system", do=do, back="/settings/system")[1]
    assert says in p
    img, keep = e.render()                                   # over everything else, and seen even when paused or dark
    assert keep and lit(img) and e.showing() == "the MintySoft logo" and b.app.bright.current(keep_visible=keep) > 0
    b.post("/action", a="system", do=do, back="/settings/system")                # pressed twice: once is enough
    assert len(timers) == 1 and timers[0].secs == pytest.approx(6.3) and not calls
    e.goodbye.t0 = time.time() - 6.2
    assert not lit(e.render()[0]) and not calls               # dark before the power goes
    timers[0].do()
    assert calls == [done] and e.goodbye and not lit(e.render()[0])


def test_when_it_fails_the_panel_comes_back(b, offs, monkeypatch):
    monkeypatch.setattr(system, "shutdown", lambda: 1)
    goodbye.then(b.app, "shutdown")
    offs[0][0].do()
    assert b.app.engine.goodbye is None and not isinstance(b.app.engine._owner(time.time())[0], goodbye.GoodbyeScreen)


def test_without_the_picture_it_shuts_down_as_before(b, offs, monkeypatch):
    monkeypatch.setattr(goodbye, "LOGO", "/nowhere.png")
    goodbye.then(b.app, "shutdown")
    assert b.app.engine.goodbye is None and offs[0][0].secs == 1.5
    offs[0][0].do()
    assert offs[1] == [1]


def test_an_update_has_none(b, offs, monkeypatch):
    ran = []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda cmd, **k: ran.append(cmd))
    b.app.updater.restart()                       # what an update and a changed panel setting use
    assert len(ran) == 1 and b.app.engine.goodbye is None and not offs[0]


def test_other_panel_sizes():
    for size in ((64, 32), (128, 64), (192, 32)):
        im = screens.fitted(goodbye.Image.open(goodbye.LOGO).convert("RGB"), size)
        assert im.size == size and lit(im)
