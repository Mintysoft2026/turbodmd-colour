"""What the board does only while somebody is using its web pages: the Wi-Fi runs at full speed, and the
readings that Settings shows are kept ready. Opening a page or pressing a button counts as use; what an open
page asks for by itself (the picture, the state of the buttons, the check for updates) does not, so a
page forgotten in a browser lets the Wi-Fi rest again."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import system

REST_AFTER_S = 30 * 60         # Wi-Fi power saving comes back this long after the last use
AGAIN_S = 60                   # joining a network can put power saving back, so it is switched off again
FRESH_S = 10                   # how often the readings are taken while the pages are in use
STALE_S = 30                   # readings older than this are never shown
WATCH_S = 120                  # readings are kept ready for this long after the last use


class Readings:
    """The four readings that each need another program to be run, taken at the same time."""

    def __init__(self):
        self._lock = threading.Lock()
        self._got, self._at = None, 0.0

    def age(self):
        return time.monotonic() - self._at if self._got else 1e9

    def take(self):
        asked = time.monotonic()
        with self._lock:
            if self._got and self._at >= asked:        # somebody else took them while we waited
                return self._got
            at = time.monotonic()
            with ThreadPoolExecutor(4) as pool:
                jobs = {k: pool.submit(f) for k, f in (("wifi", system.wifi_signal), ("synced", system.time_synced),
                                                       ("power", system.throttled), ("restarts", system.service_restarts))}
                self._got = {k: j.result() for k, j in jobs.items()}
            self._at = at
            return self._got

    def recent(self):
        """Readings at most STALE_S old: those kept ready, or new ones."""
        got = self._got
        return got if got and self.age() < STALE_S else self.take()


class WebUse:
    def __init__(self, app):
        self.app = app
        self.readings = Readings()
        self.last = None               # when the pages were last used
        self.awake = False             # Wi-Fi power saving is off because the pages are in use
        self._set_at = -1e9
        self._wake = threading.Event()

    def start(self):
        self.last = time.monotonic() - WATCH_S      # starting up counts as use for the Wi-Fi: it rests half an hour later
        self._wake.set()
        threading.Thread(target=self._run, name="web-use", daemon=True).start()

    def used(self):
        self.last = time.monotonic()
        self._wake.set()

    def _run(self):
        while True:
            busy = self.last is not None and (self.awake or time.monotonic() - self.last < WATCH_S)
            self._wake.wait(5 if busy else None)
            self._wake.clear()
            try:
                self.service()
            except Exception as e:
                self.app.log.add("Web use: %s" % e)
            time.sleep(1)              # several requests for one page are one use

    def service(self):
        if self.last is None:
            return
        now = time.monotonic()
        idle = now - self.last
        if idle < REST_AFTER_S:
            if now - self._set_at >= AGAIN_S:
                self._power_save(False)
        elif self.awake:
            self._power_save(True)
        if idle < WATCH_S and self.readings.age() >= FRESH_S:
            self.readings.take()

    def _power_save(self, on):
        """A board on a cable, or in the setup hotspot, is left alone."""
        self._set_at = time.monotonic()
        if self.app.simulate or self.app.wifi.ap:
            return
        if system.wifi_power_save(on):
            if self.awake == on:                    # a change, not a repeat
                self.app.log.add("Wi-Fi power saving %s" % ("on: the web pages are not in use" if on else "off while the web pages are in use"))
            self.awake = not on
            if on:
                self._set_at = -1e9     # the next use switches it off at once
        elif on:
            self.awake = False          # nothing to put back (the Wi-Fi is gone)
