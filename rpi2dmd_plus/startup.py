"""How long the board takes from power on to the first picture, for the Status report.

Every time here is in seconds since Linux started, which needs no right clock. The Raspberry Pi's own
firmware runs before that; its time comes from the firmware's log, where there is one.
The app's steps are marked as they happen. Two minutes or so after a power on, when everything has
settled, the system is asked once what the rest of the time went on, and the result is kept in
startup.json: an app restart or an update afterwards must not lose it."""
import json
import os
import re
import threading
import time

from . import VERSION
from .system import read, run

UNIT = "rpi2dmd-plus.service"
STEPS = ("first light", "program loaded", "settings read", "panel ready", "first picture", "all loaded", "system ready", "animations listed", "time zone set",
         "web pages ready", "network address")
FIRST_LOOK_S, LOOK_AGAIN_S, GIVE_UP_S = 90, 20, 600
SLOWEST = 15

_marks = {}


def mark(step, at=None):
    """Called where a step ends. Only the first time counts. at: when it was, if not now."""
    if step not in _marks:
        _marks[step] = time.monotonic() if at is None else at


def boot_id():
    return read("/proc/sys/kernel/random/boot_id")


def process_start():
    """When this program was started, in seconds since Linux started; None if it can't be told."""
    try:
        return int(read("/proc/self/stat").rsplit(")", 1)[1].split()[19]) / os.sysconf("SC_CLK_TCK")
    except (IndexError, ValueError, OSError):
        return None


def _stamps(text):
    """systemctl's "NameTimestampMonotonic=microseconds" lines, in seconds. 0 means it has not happened."""
    return {k: int(v) / 1e6 for k, v in re.findall(r"^(\w+)TimestampMonotonic=(\d+)$", text, re.M) if int(v)}


def _firmware(text):
    """Seconds the firmware took before it started Linux, from its log (two ways of writing the time), or None."""
    for line in text.splitlines():
        if "Starting ARM" in line:
            m = re.search(r"(\d+):(\d+):(\d+\.\d+)", line)
            if m:
                return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
            m = re.match(r"\s*(\d+\.\d+):", line)
            if m:
                return float(m.group(1)) / 1000
    return None


def _n(v):
    return "%.1f" % v


class Times:
    def __init__(self, state_dir):
        self.path = os.path.join(state_dir, "startup.json")
        self.waiting = False            # a power on is being measured now
        try:
            with open(self.path) as f:
                d = json.load(f)
            self.data = d if isinstance(d, dict) and isinstance(d.get("steps"), dict) else None
        except (OSError, ValueError):
            self.data = None

    # ---------------- measuring ----------------
    def start(self):
        if not (self.data and self.data.get("boot") == boot_id()):      # otherwise: measured, this is a later start
            self.waiting = True
            threading.Thread(target=self._measure, name="startup-times", daemon=True).start()

    def _measure(self):
        try:
            time.sleep(FIRST_LOOK_S)
            end = time.monotonic() + GIVE_UP_S
            while True:
                code, out = run(["systemctl", "show", "--property=UserspaceTimestampMonotonic,InitRDTimestampMonotonic,"
                                 "FinishTimestampMonotonic"])
                if code != 0:
                    return
                system = _stamps(out)
                if "Finish" in system or time.monotonic() > end:
                    break
                time.sleep(LOOK_AGAIN_S)
            began = process_start()
            # started after the system had finished starting: an update or an app restart, not a power on
            if began is not None and ("Finish" not in system or began < system["Finish"]):
                self.collect(system, began)
        finally:
            self.waiting = False

    def collect(self, system, began):
        unit = _stamps(run(["systemctl", "show", UNIT, "--property=InactiveExitTimestampMonotonic"])[1])
        code, chain = run(["systemd-analyze", "--no-pager", "critical-chain", UNIT], 60)
        chain = [x.rstrip() for x in chain.splitlines() if re.search(r"[@+]\d", x)] if code == 0 else []
        code, blame = run(["systemd-analyze", "--no-pager", "blame"], 60)
        blame = [x.strip() for x in blame.splitlines() if x.strip()][:SLOWEST] if code == 0 else []
        code, log = run(["vclog", "--msg"])
        self.data = {"boot": boot_id(), "version": VERSION, "at": time.time(), "firmware": _firmware(log) if code == 0 else None,
                     "userspace": system.get("Userspace"), "finish": system.get("Finish"), "reached": unit.get("InactiveExit"),
                     "began": began, "steps": dict(_marks), "chain": chain[:20], "slowest": blame}
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.data, f, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            pass                        # the report has it until the next restart

    # ---------------- the lines of the Status report ----------------
    def short(self):
        """The lines that also go in the email."""
        d = self.data
        if self.waiting:
            return ["Start-up: being measured, open this report again in a few minutes"]
        if not d:
            return ["Start-up: not measured yet. Switch the power off and on, wait 3 minutes, then open this report again"]
        fw, first = d.get("firmware"), d["steps"].get("first picture")
        if not first:
            L = ["Start-up: no picture was drawn"]
        elif fw:
            L = ["Start-up: first picture about %s s after power on (%s s before Linux, then %s s)" % (_n(fw + first), _n(fw), _n(first))]
        else:
            L = ["Start-up: first picture %s s after Linux started (the seconds before that are not known)" % _n(first)]
        parts = [(name, d.get(k)) for name, k in (("Linux", "userspace"), ("our turn", "reached"), ("program", "began"))]
        parts += [(s, d["steps"].get(s)) for s in STEPS[:9] if s not in ("program loaded", "settings read")]
        L.append("Start-up steps: " + ", ".join("%s %s" % (name, _n(v)) for name, v in parts if v is not None))
        if d.get("slowest"):
            L.append("Start-up slowest: " + ", ".join(x.replace(".service", "") for x in d["slowest"][:5]))
        return L

    def full(self):
        d = self.data
        if self.waiting or not d:
            return []
        L = ["Start-up in detail (power on or restart, measured %s, v%s). Seconds since Linux started:" % (
            time.strftime("%Y-%m-%d %H:%M", time.localtime(d.get("at") or 0)), d.get("version"))]
        rows = [("Linux itself ready", d.get("userspace")), ("the system reached our program", d.get("reached")),
                ("our program began", d.get("began"))]
        rows += [(s, d["steps"].get(s)) for s in STEPS]
        rows.append(("the whole system ready", d.get("finish")))
        L += ["  %6s  %s" % (_n(v), name) for name, v in sorted((r for r in rows if r[1] is not None), key=lambda r: r[1])]
        if d.get("chain"):
            L += ["  What our program waited for (@ when it was ready, + how long it took):"] + ["    " + x for x in d["chain"]]
        if d.get("slowest"):
            L += ["  Slowest parts of the system:"] + ["    " + x for x in d["slowest"]]
        return L
