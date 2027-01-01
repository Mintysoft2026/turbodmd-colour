"""2.23.0: the logo appears light by light when the board is switched on and on the first run ever, not after an update."""
import os
import shutil

import pytest

from rpi2dmd_plus import screens, undissolve
from rpi2dmd_plus.app import App

SAVED = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.22.0.json")


def lit(img):
    return {i for i, c in enumerate(zip(*[iter(img.convert("RGB").tobytes())] * 3)) if c != (0, 0, 0)}


@pytest.fixture
def pi(tmp_path, monkeypatch):
    """A board whose starts we make: start(boot id, seconds since the Raspberry Pi started) -> does the logo appear light by light?"""
    (tmp_path / "media" / "gif").mkdir(parents=True)
    boot = tmp_path / "linux-boot-id"
    monkeypatch.setattr(undissolve, "BOOT_ID", str(boot))
    clock = [0]
    monkeypatch.setattr(undissolve, "time", type("T", (), {"monotonic": staticmethod(lambda: clock[0])}))

    def start(n, up=30):
        boot.write_text(n + "\n")
        clock[0] = up
        start.app = App(str(tmp_path), str(tmp_path / "media"), simulate=True)
        start.app.engine.show_startup(appear=start.app.switched_on)
        return start.app.engine.startup.before > 0
    start.dir = tmp_path
    return start


def test_a_new_board(pi):
    assert pi("one", 9000)                       # the very first run, straight after installing
    assert not pi("one", 9100)                   # the software alone: an update, a changed setting, a fault
    assert pi("two") and not pi("two", 60) and pi("three")


def test_an_updated_board_whose_owner_never_changed_a_setting(pi):
    (pi.dir / "events.log").write_text("2026-12-31 10:00:00 TurboDMD Colour v2.22.0 starting\n")
    assert not pi("one", 9000) and pi("two")


def test_an_updated_board(pi):
    shutil.copy(SAVED, str(pi.dir / "settings.json"))
    assert not pi("one", 9000)                   # just updated from 2.22.0
    assert pi("two")
    assert not pi("nine", 9000)                  # gone back to 2.22.0, switched off and on there, then updated again


def test_a_card_that_cannot_be_written(pi, monkeypatch):
    shutil.copy(SAVED, str(pi.dir / "settings.json"))
    (pi.dir / "boot-id").mkdir()
    assert not pi("one") and not pi("two")


def test_the_picture(pi):
    pi("one")
    e, sc = pi.app.engine, pi.app.engine.startup
    whole, was = lit(sc.logo), set()
    assert sc.length_ms == 21000 and not lit(sc.frame(0))
    for ms, share in ((1500, .25), (3000, .5), (4500, .75), (5999, 1)):
        now = lit(sc.frame(ms))
        assert was < now <= whole and abs(len(now) / len(whole) - share) < .01
        was = now
    for ms in (6000, 10999):
        assert sc.frame(ms).tobytes() == sc.logo.tobytes()
    assert sc.frame(11001).tobytes() == screens.IpScreen(pi.app).frame(0).tobytes()
    assert not sc.done(20999) and sc.done(21000)
    assert e.render()[1]                         # seen in the dark period too


def test_without_it_nothing_changed(pi):
    sc = screens.StartupScreen(pi.app if hasattr(pi, "app") else (pi("one"), pi.app)[1])
    assert sc.length_ms == 15000 and sc.frame(0).tobytes() == sc.logo.tobytes()


def test_no_logo_file(pi, monkeypatch):
    monkeypatch.setattr(screens, "splash_image", lambda *a: None)
    assert not pi("one") and lit(pi.app.engine.startup.frame(0))
