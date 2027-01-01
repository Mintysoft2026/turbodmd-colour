"""PLEASE WAIT before the logo: the words, the change-over to the main program, and that nothing depends on them."""
import os
import subprocess
import sys
import time

import pytest
from PIL import Image

from rpi2dmd_plus import early, startup, wait
from rpi2dmd_plus.backend import PICTURES, as_fitted
from rpi2dmd_plus.fonts import draw_text
from rpi2dmd_plus.panel import where

ROOT = os.path.join(os.path.dirname(__file__), "..")
PANEL = '''
import os
def say(t):
    with open(os.environ["PANEL_LOG"], "a") as f: f.write(t + "\\n")
class RGBMatrixOptions: pass
class Canvas:
    n = 0
    def SetPixel(self, x, y, r, g, b): self.n += 1
class RGBMatrix:
    width, height = 128, 32
    def __init__(self, options): say("start %d" % options.cols)
    def CreateFrameCanvas(self): return Canvas()
    def SwapOnVSync(self, c): say("lit %d" % c.n); return Canvas()
    def Clear(self): say("clear")
    def __del__(self): say("let go")
'''


def test_the_words_are_the_boards_own_letters():
    im = Image.new("RGB", (128, 32))
    draw_text(im, "PLEASE WAIT", 0, 12, (255, 255, 255), align=1)
    want = sorted((x, y) for x in range(128) for y in range(32) if im.getpixel((x, y))[0])
    got = sorted(wait.lights(128, 32))
    dx = want[0][0] - got[0][0]
    assert abs(dx) <= 1 and [(x + dx, y) for x, y in got] == want


@pytest.mark.parametrize("size", [(128, 32), (64, 32), (128, 64), (64, 64), (192, 32)])
def test_the_words_fit(size):
    p = wait.lights(*size)
    assert len(p) == len(set(p)) and all(0 <= x < size[0] and 0 <= y < size[1] for x, y in p)


@pytest.mark.parametrize("size", [(128, 32), (128, 64), (192, 32), (64, 32)])
@pytest.mark.parametrize("swap", [False, True])
@pytest.mark.parametrize("picture", PICTURES)
def test_panels_fitted_the_other_way_round(size, swap, picture):
    im = Image.new("RGB", size)
    for p in wait.lights(*size):
        im.putpixel(p, (255, 255, 255))
    seen = as_fitted(im, 64, 32, swap, picture)
    assert {where(x, y, size, (64, 32), swap, picture) for x, y in wait.lights(*size)} == {
        (x, y) for x in range(size[0]) for y in range(size[1]) if seen.getpixel((x, y))[0]}


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Starts the real small program, with a stand-in for the panel library and /run."""
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "rgbmatrix.py").write_text(PANEL)
    for n in ("TAKEN", "PID", "LIT_AT", "STATE"):
        monkeypatch.setattr(wait, n, str(tmp_path / n))
    log, procs = tmp_path / "log", []
    log.write_text("")

    def start(extra=""):
        code = "import sys; sys.argv[0] = 'rpi2dmd_plus.wait'; from rpi2dmd_plus import wait as w\n"
        code += "".join("w.%s = %r\n" % (n, getattr(wait, n)) for n in ("TAKEN", "PID", "LIT_AT", "STATE", "GIVE_UP_S")) + extra + "\nw.main()"
        p = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, env=dict(
            os.environ, PANEL_LOG=str(log), PYTHONPATH="%s:%s" % (ROOT, tmp_path / "lib")))
        procs.append(p)
        return p
    start.log = lambda: log.read_text().split("\n")[:-1]
    start.until = lambda what: [time.sleep(0.02) for _ in range(250) if not any(x.startswith(what) for x in log.read_text().split("\n"))]
    yield start
    for p in procs:
        p.kill()
        p.wait()


def test_the_main_program_takes_over(run):
    p = run()
    run.until("lit")
    assert wait.lit_at() <= time.monotonic()
    import threading
    threading.Thread(target=p.wait, daemon=True).start()          # as systemd does: no zombie is left
    t0 = time.monotonic()
    wait.take_over()
    assert time.monotonic() - t0 < 1
    assert run.log() == ["start 64", "lit %d" % len(wait.lights(128, 32)), "clear", "let go"]


def test_it_keeps_off_a_panel_that_is_in_use(run):
    wait.take_over()                                              # the main program was first
    assert run().wait(10) == 0 and run.log() == []


def test_it_stops_by_itself_when_nobody_comes(run, monkeypatch):
    monkeypatch.setattr(wait, "GIVE_UP_S", 0.2)
    assert run().wait(10) == 0 and run.log()[-2:] == ["clear", "let go"]


def test_one_that_hangs_is_ended(run, monkeypatch):
    monkeypatch.setattr(wait, "STOP_S", 0.2)
    p = run("import signal, time; signal.signal = lambda *a: None; w.signal.signal(w.signal.SIGTERM, 0)\n"
            "import signal as g\ng.pthread_sigmask(g.SIG_BLOCK, [g.SIGTERM]); real = w.os.path.exists\nw.os.path.exists = lambda p: False\n")
    run.until("lit")
    import threading
    threading.Thread(target=p.wait, daemon=True).start()
    wait.take_over()
    time.sleep(0.1)
    assert p.poll() == -9


@pytest.mark.parametrize("pid", ["", "nonsense", "1", "999999999"])
def test_a_wrong_number_hurts_nobody(run, pid):
    with open(wait.PID, "w") as f:
        f.write(pid)
    wait.take_over()
    assert os.path.exists(wait.TAKEN)


def test_damaged_settings_and_no_panel_library(run):
    with open(wait.STATE, "w") as f:
        f.write("[1")
    run()
    run.until("lit")
    assert run.log()[:1] == ["start 64"]
    r = subprocess.run([sys.executable, "-m", "rpi2dmd_plus.wait"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0 and "Traceback" not in r.stderr


def test_the_first_light_is_in_the_report(run, tmp_path, monkeypatch):
    monkeypatch.setattr(startup, "_marks", {})
    with open(wait.LIT_AT, "w") as f:
        f.write("4.25")
    monkeypatch.setattr(early, "make_backend", lambda *a: type("B", (), {"ok": False}))
    early.Early(str(tmp_path / "state")).light(str(tmp_path))
    assert startup._marks["first light"] == 4.25
    os.remove(wait.LIT_AT)
    monkeypatch.setattr(startup, "_marks", {})
    early.Early(str(tmp_path / "state")).light(str(tmp_path))
    assert "first light" not in startup._marks


def test_nothing_depends_on_it():
    unit = open(os.path.join(ROOT, "deploy", "rpi2dmd-plus-wait.service")).read()
    main = open(os.path.join(ROOT, "deploy", "rpi2dmd-plus.service")).read()
    assert "plus-wait" not in main and "Restart=no" in unit and "After=" not in unit
    for line in open(os.path.join(ROOT, "deploy", "post-install.sh")):
        if "plus-wait" in line:
            assert "|| true" in line                              # set -e: it may never stop an update
    code = "import sys, rpi2dmd_plus.wait, rpi2dmd_plus.panel, rpi2dmd_plus.settings; print('PIL' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT).stdout.strip() == "False"
