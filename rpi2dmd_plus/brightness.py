"""Brightness (2.5.0): one brightness for whenever the screen is on, and an optional dark
period, two times of day between which the screen is off. A message lights a dark screen
for a minute. The hour-by-hour grid and the six periods of earlier versions are gone;
period_percent() is kept for settings.py, which turns an old schedule into a dark period."""
import time

DAYS = {"every": "Every day", "weekdays": "Mon-Fri", "weekend": "Sat-Sun"}


def parse_hhmm(s):
    """'8', '08:00', '8.30', '24:00' -> minutes, or -1."""
    s = str(s).strip().replace(".", ":")
    if not s:
        return -1
    try:
        if ":" in s:
            h, m = s.split(":", 1)
            h, m = int(h), int(m)
        else:
            h, m = int(s), 0
    except ValueError:
        return -1
    if not (0 <= h <= 24 and 0 <= m < 60) or (h == 24 and m):
        return -1
    return h * 60 + m


def fmt_hhmm(m):
    return "%02d:%02d" % (m // 60, m % 60) if m >= 0 else ""


def day_matches(days, wday):
    """wday: Monday = 0 ... Sunday = 6 (Python)."""
    if days == "weekdays":
        return wday <= 4
    if days == "weekend":
        return wday >= 5
    return True


def period_percent(periods, minute, wday):
    """Brightness from the first matching period, or None. A period that crosses midnight
    counts for the day it starts on."""
    for p in periods:
        a, b = parse_hhmm(p.get("start", "")), parse_hhmm(p.get("end", ""))
        if a < 0 or b < 0 or a == b:
            continue
        days = p.get("days", "every")
        if a < b:
            if a <= minute < b and day_matches(days, wday):
                return int(p.get("pct", 0))
        else:   # crosses midnight
            if minute >= a and day_matches(days, wday):
                return int(p.get("pct", 0))
            if minute < b and day_matches(days, (wday - 1) % 7):
                return int(p.get("pct", 0))
    return None


TIMES = ["%02d:%02d" % (m // 60, m % 60) for m in range(0, 1440, 30)]     # the two drop-downs
LEVELS = list(range(10, 101, 10))


def in_dark(start, end, minute):
    """True if minute (of the day) is between the two times; the period may cross midnight."""
    a, b = parse_hhmm(start), parse_hhmm(end)
    if a < 0 or b < 0 or a % 1440 == b % 1440:
        return False
    a, b = a % 1440, b % 1440
    return a <= minute < b if a < b else (minute >= a or minute < b)


class Brightness:
    def __init__(self, settings):
        self.s = settings
        self.wake_until = 0.0

    def dark(self, now=None):
        s = self.s
        if not s["dark_on"]:
            return False
        t = time.localtime(now if now is not None else time.time())
        return in_dark(s["dark_from"], s["dark_to"], t.tm_hour * 60 + t.tm_min)

    def scheduled(self, now=None):
        return 0 if self.dark(now) else int(self.s["brightness"])

    def wake(self):
        """A message or Home Assistant: light a dark screen for a while."""
        self.wake_until = time.time() + int(self.s["wake_secs"])

    def current(self, keep_visible=False):
        """keep_visible: timers, games and tests stay visible in the dark period."""
        b = self.scheduled()
        if b == 0 and (keep_visible or time.time() < self.wake_until):
            return max(1, int(self.s["wake_pct"]))
        return max(0, min(100, b))

    def status(self):
        s = self.s
        if not s["dark_on"]:
            return "%d%%, screen on all the time" % int(s["brightness"])
        return "%d%%, screen off from %s to %s%s" % (int(s["brightness"]), s["dark_from"], s["dark_to"], " (dark now)" if self.dark() else "")
