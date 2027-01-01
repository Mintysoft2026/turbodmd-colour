"""The logo before everything else (after 2.22.0), on a brand-new board and on one with settings from before, and
the way back to a version that starts the old way."""
import os
import shutil
import subprocess
import sys
import time
import types

import pytest
from PIL import Image

from rpi2dmd_plus import VERSION, early, logo, screens, startup, undissolve, updates
from rpi2dmd_plus.app import App

ROOT = os.path.join(os.path.dirname(__file__), "..")
SAVED = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.17.0.json")
UNIT = os.path.join(ROOT, "deploy", "rpi2dmd-plus.service")


@pytest.fixture(params=["new", "upgraded"])
def dirs(request, tmp_path, monkeypatch):
    (tmp_path / "state").mkdir()
    (tmp_path / "media" / "gif").mkdir(parents=True)
    if request.param == "upgraded":
        shutil.copy(SAVED, str(tmp_path / "state" / "settings.json"))
    monkeypatch.setattr(startup, "_marks", {})
    return str(tmp_path / "state"), str(tmp_path / "media")


def lit(state, media):
    e = early.Early(state)
    e.light(media, simulate=True)
    e.finish()
    return e


def own_logo(path, colour):
    Image.new("RGB", (128, 32), colour).save(path)


def test_the_logo_then_the_app_on_the_same_panel(dirs):
    e = lit(*dirs)
    assert e.backend._last.tobytes() == logo.splash_image((128, 32)).tobytes() and e.backend.brightness >= 1
    app = App(*dirs, simulate=True, early=e)
    assert app.backend is e.backend and app.settings is e.settings and app.log is e.log
    app.engine.show_startup()
    assert app.engine.render()[0].tobytes() == e.backend._last.tobytes()         # no change to be seen
    m = startup._marks
    assert m["panel ready"] <= m["first picture"] <= m["animations listed"]


def test_a_panel_that_does_not_start_is_tried_again(dirs, monkeypatch):
    bad = types.SimpleNamespace(ok=False)
    monkeypatch.setattr(early, "make_backend", lambda *a: bad)
    e = lit(*dirs)
    assert e.backend is None
    e.close()
    assert App(*dirs, simulate=True, early=e).backend.ok


def test_a_logo_that_cannot_be_drawn_does_no_harm(dirs, monkeypatch):
    monkeypatch.setattr(logo, "splash_image", lambda *a: 1 / 0)
    assert lit(*dirs).backend.ok


def test_the_owners_own_logo_is_there_before_its_partition(dirs):
    state, media = dirs
    own = os.path.join(media, "splash.png")
    own_logo(own, (200, 0, 0))
    App(state, media, simulate=True)
    os.rename(media, media + "-away")                                            # a power on: not mounted yet
    e = lit(state, media)
    assert e.backend._last.getpixel((5, 5)) == (200, 0, 0)
    app = App(state, media, simulate=True, early=e)
    assert screens.StartupScreen(app).logo.getpixel((5, 5)) == (200, 0, 0)       # kept, and still shown
    os.rename(media + "-away", media)
    own_logo(own, (0, 200, 0))
    App(state, media, simulate=True)
    assert Image.open(os.path.join(state, early.KEPT)).getpixel((5, 5)) == (0, 200, 0)
    os.remove(own)
    App(state, media, simulate=True)
    assert not os.path.exists(os.path.join(state, early.KEPT))


def test_the_undissolve_is_first_and_plays_once(dirs, tmp_path, monkeypatch):
    boot = tmp_path / "boot"
    boot.write_text("two")
    monkeypatch.setattr(undissolve, "BOOT_ID", str(boot))
    monkeypatch.setattr(undissolve, "LENGTH_MS", 300)
    monkeypatch.setattr(undissolve, "SOON_S", 1e9)
    with open(os.path.join(dirs[0], "boot-id"), "w") as f:
        f.write("one")
    whole = logo.splash_image((128, 32))
    e = early.Early(dirs[0])
    assert e.appear
    t0 = time.monotonic()
    e.light(*dirs[1:], simulate=True)
    assert time.monotonic() - t0 < 0.25                                          # the program goes on loading
    time.sleep(0.1)
    assert e.backend._last.tobytes() != whole.tobytes()
    e.finish()
    assert e.backend._last.tobytes() == whole.tobytes()
    app = App(*dirs, simulate=True, early=e)
    assert app.switched_on is False and 10000 < app.logo_left() <= 12000
    for ago, left in ((4, 8000), (12, 0), (40, 0)):                              # loading took that long
        e.whole_at = time.monotonic() - ago
        app.engine.show_startup(appear=app.switched_on, logo_ms=app.logo_left())
        sc = app.engine.startup
        assert sc.before == 0 and left - 200 <= sc.logo_ms <= left and sc.length_ms == sc.logo_ms + 10000
        assert (sc.frame(0).tobytes() == whole.tobytes()) is (left > 0)
        assert sc.frame(sc.logo_ms).tobytes() != whole.tobytes()
    again = early.Early(dirs[0])                                                 # only the app restarts: no undissolve
    assert not again.appear and again.logo_left() is None
    boot.write_text("three")
    monkeypatch.setattr(early, "make_backend", lambda *a: types.SimpleNamespace(ok=False))
    failed = lit(*dirs)
    assert failed.backend is None and App(*dirs, simulate=True, early=failed).switched_on    # then the app plays it


def test_waiting_for_the_system(monkeypatch):
    answers = [(0, "Job=12\n\nJob=7"), (0, "Job=7"), (0, "Job=0\n\n")]
    monkeypatch.setattr(early, "ASK_AGAIN_S", 0)
    monkeypatch.setattr(early, "run", lambda *a: answers.pop(0))
    assert early.wait_for_system() and not answers
    monkeypatch.setattr(early, "run", lambda *a: (127, "no systemctl"))
    assert early.wait_for_system()
    monkeypatch.setattr(early, "run", lambda *a: (0, "Job=7"))
    monkeypatch.setattr(early, "GIVE_UP_S", 0.05)
    assert early.wait_for_system() is False                                      # never for ever


def test_the_logo_needs_little_loaded():
    code = "import sys, rpi2dmd_plus.early; print([m for m in ('urllib.request', 'paho', 'rpi2dmd_plus.screens', 'rpi2dmd_plus.app') if m in sys.modules])"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT).stdout.strip() == "[]"


def versions(tmp_path, monkeypatch):
    """This version running, 2.22.0 (which waits for the network) before it. Returns the service file in use."""
    for v, text in (("2.22.0", "After=network.target\n"), (VERSION + ".1", open(UNIT).read())):
        d = tmp_path / "opt" / "versions" / v / "deploy"
        d.mkdir(parents=True)
        (d / "rpi2dmd-plus.service").write_text(text)
        (d / "guard.sh").write_text("#!/bin/bash\n")
    unit = tmp_path / "in-use.service"
    unit.write_text(open(UNIT).read())
    monkeypatch.setattr(updates, "UNIT_FILE", str(unit))
    return unit


def test_going_back_puts_the_service_file_back(dirs, tmp_path, monkeypatch):
    app = App(*dirs, simulate=True, root=str(tmp_path / "opt"))
    unit, asked = versions(tmp_path, monkeypatch), []
    monkeypatch.setattr(updates, "run", lambda cmd, *a: asked.append(cmd) or (0, ""))
    app.updater.switch_to(VERSION + ".1")
    assert asked == []                                                           # the same file: nothing to do
    app.updater.switch_to("2.22.0")
    assert unit.read_text() == "After=network.target\n" and asked == [["systemctl", "daemon-reload"]]


def test_a_failed_trial_puts_the_service_file_back(dirs, tmp_path, monkeypatch):
    state, _ = dirs
    unit = versions(tmp_path, monkeypatch)
    with open(os.path.join(state, "trial"), "w") as f:
        f.write("version=%s\nprevious=2.22.0\nstarts=1\nat=1\n" % VERSION)
    s = open(os.path.join(ROOT, "deploy", "guard.sh")).read()
    for a, b in (("STATE=/var/lib/rpi2dmd-plus", "STATE=" + state), ("ROOT=/opt/rpi2dmd-plus", "ROOT=%s" % (tmp_path / "opt")),
                 ("UNIT=/etc/systemd/system/rpi2dmd-plus.service", "UNIT=%s" % unit)):
        assert a in s
        s = s.replace(a, b)
    assert subprocess.run(["bash", "-c", s]).returncode == 0
    assert unit.read_text() == "After=network.target\n"
    assert os.path.realpath(str(tmp_path / "opt" / "current")).endswith("2.22.0")


def test_the_service_starts_early_and_stops_properly():
    s = open(UNIT).read()
    assert "DefaultDependencies=no" in s and "After=network" not in s
    assert "Conflicts=shutdown.target" in s and "Before=shutdown.target" in s
