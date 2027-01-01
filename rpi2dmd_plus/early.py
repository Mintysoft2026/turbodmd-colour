"""The logo first (after 2.22.0). The service starts as soon as the card can be used, long before the
network, and this lights the panel. Only then is the rest of the program loaded, and it waits here until
the system is as far as it used to be when the service started, so nothing else notices the difference.

Keep this module's imports few: each one is time the panel stays dark."""
import os
import re
import shutil
import threading
import time

from . import logo, startup, undissolve, wait
from .backend import make_backend
from .eventlog import EventLog
from .settings import Settings
from .system import run

# What the service itself used to wait for
WAIT_FOR = ("basic.target", "network.target", "time-sync.target")
GIVE_UP_S, ASK_AGAIN_S = 90, 0.5
FRAME_S = 1 / 30
LOGO_MS = 12000                    # Paul, 1 Jan 2027: undissolve 6 seconds, then the logo 12
KEPT = "splash-kept.png"           # a copy of the owner's own logo: its partition is not there yet at power on


class Early:
    """What the app takes over: the event log, the settings and, once light() was called, the lit panel."""

    def __init__(self, state_dir):
        self.state_dir = state_dir
        os.makedirs(state_dir, exist_ok=True)
        # settings.json is only there once something was changed, the log from the first run on
        first_run = not any(os.path.exists(os.path.join(state_dir, f)) for f in ("settings.json", "events.log"))
        self.log = EventLog(os.path.join(state_dir, "events.log"))
        self.appear = undissolve.wanted(state_dir, first_run)       # is the logo still to appear light by light?
        self.whole_at = None                                        # when it had done so, here
        self.settings = Settings(os.path.join(state_dir, "settings.json"))
        startup.mark("settings read")
        self.backend = None
        self._playing = None
        self._stop = threading.Event()

    def light(self, media_dir, simulate=False):
        """The logo on the panel. Light by light it goes on by itself, while the rest of the program is loaded."""
        if not simulate:
            wait.take_over()                # PLEASE WAIT goes
            lit = wait.lit_at()
            if lit:
                startup.mark("first light", lit)
        backend = make_backend(self.settings, self.log, simulate)
        if not backend.ok:
            return                          # the app tries again when the system is ready
        self.backend = backend
        startup.mark("panel ready")
        try:
            img = logo.splash_image(backend.size, media_dir, os.path.join(self.state_dir, KEPT))
            if img is None:
                return
            if self.appear:
                self._playing = threading.Thread(target=self._play, args=(img,), name="logo", daemon=True)
                self.appear = False         # the app must not play it a second time
                self._playing.start()
            else:
                self._show(img)
        except Exception as e:              # the logo is never worth not starting for
            self.log.add("Early logo: %s" % e)

    def _show(self, img):
        self.backend.show(img, max(1, min(100, int(self.settings["brightness"]))))
        startup.mark("first picture")

    def _play(self, img):
        try:
            u, t0, ms = undissolve.Undissolve(img), time.monotonic(), 0
            while ms < undissolve.LENGTH_MS and not self._stop.is_set():
                ms = (time.monotonic() - t0) * 1000
                self._show(u.frame(ms))
                time.sleep(FRAME_S)
            self.whole_at = time.monotonic()
        except Exception as e:
            self.log.add("Early logo: %s" % e)

    def logo_left(self):
        """How many ms more the app is to show the logo: LOGO_MS in all after the undissolve, and no longer at all when
        loading took that long. None without an undissolve: the usual time."""
        if self.whole_at is None:
            return None
        return max(0, int(LOGO_MS - (time.monotonic() - self.whole_at) * 1000))

    def finish(self):
        """Until the whole logo is there. After this the panel is the app's."""
        if self._playing:
            self._playing.join()

    def close(self):
        self._stop.set()
        self.finish()
        if self.backend:
            self.backend.close()


def wait_for_system():
    """Until nothing in WAIT_FOR is still due to start. At once when the app alone restarts, or without systemd."""
    end = time.monotonic() + GIVE_UP_S
    while time.monotonic() < end:
        code, out = run(["systemctl", "show", "--property=Job"] + list(WAIT_FOR), 10)
        if code != 0 or not re.search(r"^Job=[1-9]", out, re.M):
            return True
        time.sleep(ASK_AGAIN_S)
    return False


def keep_logo(state_dir, media_dir):
    """Called once the app runs: remember the owner's own logo for the next power on, or that it is gone."""
    own, kept = os.path.join(media_dir, "splash.png"), os.path.join(state_dir, KEPT)
    try:
        if os.path.exists(own):
            if not os.path.exists(kept) or open(own, "rb").read() != open(kept, "rb").read():
                shutil.copyfile(own, kept + ".tmp")
                os.replace(kept + ".tmp", kept)
        elif os.path.isdir(os.path.join(media_dir, "gif")) and os.path.exists(kept):
            os.remove(kept)                 # the pictures are there, the logo is not: taken away
    except OSError:
        pass
