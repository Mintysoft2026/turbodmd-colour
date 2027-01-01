"""PLEASE WAIT on the panel, from as early as anything of ours can run until the logo takes over (early.py), so that
nobody thinks the board is faulty. Nothing waits for it and nothing needs it: without it the board starts just the same.

It is a program of its own (deploy/rpi2dmd-plus-wait.service) because the main one must wait until the card can be
written to. This one writes only to /run, which is in memory. The words are fixed dots, and neither Pillow nor the
Settings class is used: loading them takes time.

Only one program may drive the panel. The main one puts up TAKEN and then stops this one; this one writes its
number and then looks for TAKEN. Whichever is first, they are never both at it."""
import json
import os
import signal
import sys
import time

TAKEN = "/run/rpi2dmd-panel-taken"
PID = "/run/rpi2dmd-wait.pid"
LIT_AT = "/run/rpi2dmd-wait.lit"          # when the panel was first lit, in seconds since Linux started
STATE = "/var/lib/rpi2dmd-plus/settings.json"
COLOUR = (253, 182, 107)                  # out of the logo
GAP = 7                                   # between the words
GIVE_UP_S = 60                            # the main program never came
STOP_S = 1.5

PLEASE = (
    "####..#.....#####...#....###..#####",
    "#...#.#.....#......#.#..#...#.#....",
    "#...#.#.....#.....#...#.#.....#....",
    "####..#.....####..#...#..###..####.",
    "#.....#.....#.....#####.....#.#....",
    "#.....#.....#.....#...#.#...#.#....",
    "#.....#####.#####.#...#..###..#####",
)
WAIT = (
    "#...#...#....###..#####",
    "#...#..#.#....#...#.#.#",
    "#...#.#...#...#.....#..",
    "#.#.#.#...#...#.....#..",
    "#.#.#.#####...#.....#..",
    "#.#.#.#...#...#.....#..",
    ".#.#..#...#..###....#..",
)


def lights(width, height):
    """[(x, y)] of the lights that are on: the words beside each other, or one above the other on a narrow panel."""
    a, b = len(PLEASE[0]), len(WAIT[0])
    if a + GAP + b <= width:
        x, y = (width - a - GAP - b) // 2, (height - 7) // 2
        places = ((PLEASE, x, y), (WAIT, x + a + GAP, y))
    else:
        y = (height - 16) // 2
        places = ((PLEASE, (width - a) // 2, y), (WAIT, (width - b) // 2, y + 9))
    return [(x + i, y + j) for word, x, y in places for j, row in enumerate(word) for i, c in enumerate(row) if c == "#"]


def _write(path, text):
    with open(path, "w") as f:
        f.write(text)


def main():
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    _write(PID, str(os.getpid()))
    if os.path.exists(TAKEN):
        return
    from rgbmatrix import RGBMatrix, RGBMatrixOptions
    from .panel import one_panel, options, where
    from .settings import DEFAULTS
    s = dict(DEFAULTS)
    try:
        with open(STATE) as f:
            s.update(json.load(f))
    except (OSError, ValueError, TypeError):
        pass                              # a new board
    o = options(s, RGBMatrixOptions)
    matrix = RGBMatrix(options=o)
    matrix.brightness = max(1, min(100, int(s["brightness"])))
    canvas = matrix.CreateFrameCanvas()
    size = (matrix.width, matrix.height)
    for x, y in lights(*size):
        x, y = where(x, y, size, one_panel(size, o), s["panel_swap"], s["panel_picture"])
        canvas.SetPixel(x, y, *COLOUR)
    canvas = matrix.SwapOnVSync(canvas)
    t0 = time.monotonic()
    _write(LIT_AT, "%.2f" % t0)
    while not stop and not os.path.exists(TAKEN) and time.monotonic() - t0 < GIVE_UP_S:
        time.sleep(0.02)
    matrix.Clear()
    del canvas, matrix                    # the library lets go of the panel in an orderly way
    os.remove(PID)                        # from here on the panel is free


def _running(pid):
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return b"rpi2dmd_plus.wait" in f.read()
    except OSError:
        return False


def take_over():
    """Called by the main program before it touches the panel: the words are gone when this returns. Never raises."""
    try:
        _write(TAKEN, "")
        with open(PID) as f:
            pid = int(f.read())
        if not _running(pid):
            return
        os.kill(pid, signal.SIGTERM)
        end = time.monotonic() + STOP_S
        while os.path.exists(PID) and _running(pid) and time.monotonic() < end:
            time.sleep(0.01)
        if os.path.exists(PID) and _running(pid):
            os.kill(pid, signal.SIGKILL)
            time.sleep(0.05)
    except (OSError, ValueError):
        pass


def lit_at():
    try:
        with open(LIT_AT) as f:
            return float(f.read())
    except (OSError, ValueError):
        return None


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                # a line in the journal, and the board starts as if there were no such words
        print("No PLEASE WAIT: %s" % e, file=sys.stderr)
