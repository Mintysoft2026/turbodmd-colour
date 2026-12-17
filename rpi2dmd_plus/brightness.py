"""Brightness: the old RPI2DMD hour-by-hour grid, or Runboard-style periods (up to 6, with
days, crossing midnight). 0% switches the panel off. Messages wake a dark screen."""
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


class Brightness:
    def __init__(self, settings):
        self.s = settings
        self.wake_until = 0.0

    def scheduled(self, now=None):
        s = self.s
        t = time.localtime(now if now is not None else time.time())
        if not s["schedule_on"]:
            return int(s["brightness"])
        if s["schedule_mode"] == "hourly":
            return int(s["hourly_brightness"][t.tm_hour])
        p = period_percent(s["periods"], t.tm_hour * 60 + t.tm_min, t.tm_wday)
        return int(s["brightness"]) if p is None else p

    def wake(self):
        """A message or Home Assistant: light a dark screen for a while."""
        self.wake_until = time.time() + int(self.s["wake_secs"])

    def current(self, keep_visible=False):
        """keep_visible: timers, games and tests stay visible on a dark schedule."""
        b = self.scheduled()
        if b == 0 and (keep_visible or time.time() < self.wake_until):
            return max(1, int(self.s["wake_pct"]))
        return max(0, min(100, b))

    def status(self):
        s = self.s
        b = self.scheduled()
        if not s["schedule_on"]:
            return "schedule off, brightness %d%%" % b
        return "%s schedule, now %d%%%s" % (s["schedule_mode"], b, " (dark)" if b == 0 else "")
