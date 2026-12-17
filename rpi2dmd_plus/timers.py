"""Countdown timers: '5' = 5 min, '4:30' = 4 min 30 s, '1:00:00' = 1 hour. Several can run;
the one ending soonest is on screen. TIME'S UP flashes for 30 seconds."""
import datetime
import re
import threading
import time

ALARM_S = 30


def parse_duration(s):
    s = str(s).strip()
    if not re.fullmatch(r"[0-9]+([:.][0-9]+){0,2}", s.replace(" ", "")):
        return 0
    parts = [int(p) for p in re.split(r"[:.]", s.replace(" ", ""))]
    if len(parts) == 1:
        t = parts[0] * 60
    elif len(parts) == 2:
        t = parts[0] * 60 + parts[1]
    else:
        t = parts[0] * 3600 + parts[1] * 60 + parts[2]
    return min(t, 24 * 3600)


def fmt_clock(secs):
    secs = int(secs)
    h, m, s = secs // 3600, secs // 60 % 60, secs % 60
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


class Timer:
    def __init__(self, secs, label=""):
        self.total = secs
        self.end = time.time() + secs
        self.label = label.upper()[:21]
        self.paused_left = None

    def left(self):
        if self.paused_left is not None:
            return self.paused_left
        return max(0.0, self.end - time.time())


class Timers:
    def __init__(self, on_change=None):
        self.lock = threading.RLock()
        self.timers = []
        self.alarm_until = 0.0
        self.alarm_label = ""
        self.on_change = on_change or (lambda: None)

    def start(self, secs, label=""):
        if secs <= 0:
            return False
        with self.lock:
            self.timers.append(Timer(secs, label))
            self.alarm_until = 0
        self.on_change()
        return True

    def stop(self, all_=True):
        with self.lock:
            if all_:
                self.timers = []
            elif self.timers:
                self.timers.pop(0)
            self.alarm_until = 0
        self.on_change()

    def pause(self):
        with self.lock:
            t = self.current()
            if not t:
                return
            if t.paused_left is None:
                t.paused_left = t.left()
            else:
                t.end = time.time() + t.paused_left
                t.paused_left = None
        self.on_change()

    def current(self):
        with self.lock:
            if not self.timers:
                return None
            return min(self.timers, key=lambda t: t.left())

    def service(self):
        """Call often: turns a finished timer into the alarm. True if something changed."""
        with self.lock:
            done = [t for t in self.timers if t.paused_left is None and t.left() <= 0]
            if not done:
                return False
            for t in done:
                self.timers.remove(t)
            self.alarm_until = time.time() + ALARM_S
            self.alarm_label = done[0].label
        self.on_change()
        return True

    def alarm_on(self):
        return time.time() < self.alarm_until

    def running(self):
        with self.lock:
            return bool(self.timers)

    def text(self):
        t = self.current()
        return fmt_clock((t.left() + 0.999)) if t else "off"


def countdown_days(date_str, today=None):
    """Days from today to YYYY-MM-DD, or -1 if not set or passed."""
    try:
        d = datetime.date.fromisoformat(str(date_str)[:10])
    except ValueError:
        return -1
    today = today or datetime.date.today()
    n = (d - today).days
    return n if n >= 0 else -1
