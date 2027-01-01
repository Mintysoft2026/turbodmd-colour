"""The start-up times in the Status report (after 2.22.0), on a brand-new board and on one with settings from before."""
import json
import os
import shutil

import pytest

from rpi2dmd_plus import diagnostics, startup
from rpi2dmd_plus.app import App

SAVED = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.17.0.json")
SHOW = "UserspaceTimestampMonotonic=4200000\nInitRDTimestampMonotonic=0\nFinishTimestampMonotonic=%d\n"
CHAIN = """The time when unit became active or started is printed after the "@" character.
The time the unit took to start is printed after the "+" character.

rpi2dmd-plus.service @17.100s
└─network.target @17.050s
  └─NetworkManager.service @11.000s +6.040s
"""
BLAME = "6.040s NetworkManager.service\n" + "\n".join("1.%03ds a-service-with-a-long-name-%d.service" % (i, i) for i in range(30))


@pytest.fixture(params=["new", "upgraded"])
def app(request, tmp_path, monkeypatch):
    (tmp_path / "media" / "gif").mkdir(parents=True)
    if request.param == "upgraded":
        shutil.copy(SAVED, str(tmp_path / "settings.json"))
    monkeypatch.setattr(startup, "_marks", {})
    monkeypatch.setattr(startup, "FIRST_LOOK_S", 0)
    monkeypatch.setattr(startup, "LOOK_AGAIN_S", 0)
    return App(str(tmp_path), str(tmp_path / "media"), simulate=True)


def system(monkeypatch, finish=(40,), began=17.2, boot="one", firmware=""):
    """A Pi that answers as a real one does. finish: what each question after the end of the start gets."""
    left = list(finish)

    def run(cmd, timeout=20):
        if cmd[0] == "vclog":
            return (0, firmware) if firmware else (127, "not found")
        if "critical-chain" in cmd:
            return 0, CHAIN
        if "blame" in cmd:
            return 0, BLAME
        if startup.UNIT in cmd:
            return 0, "InactiveExitTimestampMonotonic=17100000"
        return 0, SHOW % (1e6 * (left.pop(0) if len(left) > 1 else left[0]))
    monkeypatch.setattr(startup, "run", run)
    monkeypatch.setattr(startup, "process_start", lambda: began)
    monkeypatch.setattr(startup, "boot_id", lambda: boot)


def steps():
    startup._marks.update({s: 18.0 + i for i, s in enumerate(startup.STEPS)})


def test_nothing_measured_yet(app):
    assert "Start-up: not measured yet" in diagnostics.report(app)
    assert "Start-up: not measured yet" in diagnostics.email_report(app, [])


def test_a_power_on(app, monkeypatch):
    system(monkeypatch, finish=(0, 0, 40), firmware="006790.801: Watchdog stopped\n006794.412: arm_loader: Starting ARM with 948MB")
    steps()
    app.startup_times._measure()
    r = diagnostics.report(app)
    assert "Start-up: first picture about 28.8 s after power on (6.8 s before Linux, then 22.0 s)" in r
    assert "  17.1  the system reached our program" in r and "  40.0  the whole system ready" in r
    assert "└─NetworkManager.service @11.000s +6.040s" in r and "The time the unit took" not in r
    assert r.index("Start-up in detail") < r.index("Recent events") < r.index("All settings:")
    mail = diagnostics.email_report(app, ["x" * 100] * 9)
    assert len(mail) <= diagnostics.EMAIL_ALL + 60
    for line in ("Start-up: first picture", "Start-up steps: Linux 4.2, our turn 17.1", "Start-up slowest: 6.040s NetworkManager"):
        assert line in mail
    assert "Start-up in detail" not in mail


def test_it_is_kept_when_only_the_app_restarts(app, monkeypatch):
    system(monkeypatch)
    steps()
    app.startup_times._measure()
    again = startup.Times(app.state_dir)
    again.start()                                       # the same start of the Pi: not measured again
    assert not again.waiting and again.data == app.startup_times.data
    system(monkeypatch, boot="two", began=900)          # the next one, but the app was started long after it
    again._measure()
    assert again.data["boot"] == "one"


def test_an_update_is_not_a_power_on(app, monkeypatch):
    system(monkeypatch, began=5000)
    app.startup_times._measure()
    assert app.startup_times.data is None and not os.path.exists(app.startup_times.path)
    assert "not measured yet" in diagnostics.report(app)


@pytest.mark.parametrize("text", ["", "[]", "{\"steps\": 3}", "nonsense"])
def test_a_damaged_file_does_no_harm(app, text):
    with open(app.startup_times.path, "w") as f:
        f.write(text)
    assert startup.Times(app.state_dir).data is None


def test_no_system_to_ask(app, monkeypatch):
    monkeypatch.setattr(startup, "run", lambda *a: (127, "no such command"))
    app.startup_times._measure()
    assert app.startup_times.data is None and not app.startup_times.waiting


def test_firmware_log_and_real_process_start():
    assert startup._firmware("MESS:00:00:06.794412:0: arm_loader: Starting ARM with 948MB") == pytest.approx(6.794412)
    assert startup._firmware("nothing of use") is None
    import time
    assert 0 < startup.process_start() <= time.monotonic() + 1


def test_the_steps_are_marked(app):
    import time
    app.engine.start()
    for _ in range(50):
        if "first picture" in startup._marks:
            break
        time.sleep(0.05)
    app.engine.stop()
    m = startup._marks
    assert m["settings read"] <= m["animations listed"] <= m["time zone set"] <= m["panel ready"] <= m["first picture"]
    json.dumps(m)
