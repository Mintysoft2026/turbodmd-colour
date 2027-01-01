"""The undissolve: a picture that appears on the panel light by light, in random order. The reverse of goodbye.py's dissolve.

It plays before the logo when the Raspberry Pi was switched on or restarted, and the very first time this software runs on a
board; not when only the software starts again (an update, a changed panel setting, a fault).

Kept to Pillow and the files it reads, so that it can also be used before the rest of the program is loaded."""
import os
import random
import time

from PIL import Image

LENGTH_MS = 3000
SOON_S = 300                      # our program starts well within this time of the Raspberry Pi
BOOT_ID = "/proc/sys/kernel/random/boot_id"       # a new one each time Linux starts


class Undissolve:
    def __init__(self, picture):
        self.whole = picture.convert("RGB")
        self.img = Image.new("RGB", self.whole.size)
        self.dots, self.to = self.whole.load(), self.img.load()
        w, h = self.whole.size
        self.waiting = [(x, y) for y in range(h) for x in range(w) if self.dots[x, y] != (0, 0, 0)]
        random.shuffle(self.waiting)
        self.count = len(self.waiting)

    def frame(self, ms):
        left = self.count - int(self.count * min(1.0, max(0.0, ms / LENGTH_MS)))
        while len(self.waiting) > left:
            at = self.waiting.pop()
            self.to[at] = self.dots[at]
        return self.img.copy()


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except (OSError, ValueError):
        return ""


def wanted(state_dir, first_run):
    """Was the board switched on, or is this the first run ever (first_run: there is nothing saved yet)? Call it once each time
    the program starts: it remembers this start."""
    path, now = os.path.join(state_dir, "boot-id"), _read(BOOT_ID)
    was = _read(path)
    first_run = first_run and not was
    if now != was:
        try:
            with open(path, "w") as f:
                f.write(now)
        except OSError:
            return first_run      # it can't be remembered: better never than after every update
    if first_run:
        return True
    # Nothing remembered on a board that is in use: it was just updated from a version without this. A start of the
    # Raspberry Pi we didn't see (an older version ran then) was long ago by now.
    return bool(was) and now != was and time.monotonic() < SOON_S
