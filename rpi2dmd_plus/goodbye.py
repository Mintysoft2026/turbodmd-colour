"""The panel's last picture before Shut down or Restart: the MintySoft logo for 3 seconds, then its lights go out one by one,
in random order, over 3 more. Only then is the Raspberry Pi told to
power off or restart. Restarts the software does itself (an update, a changed panel setting) have none of this.

Kept in one place so that it is easy to take out: this file, its picture in branding/, tests/test_goodbye.py, the
"goodbye" lines in engine.py, and the call in web/pages.py (which would start system.reboot or system.shutdown itself again, after 1.5 seconds)."""
import os
import random
import threading
import time

from PIL import Image

from . import system
from .screens import Screen, fitted

LOGO = os.path.join(os.path.dirname(__file__), "branding", "mintysoft-panel.png")   # not under the GPL, see BRANDING.md
LOGO_MS = 3000
FADE_MS = 3000
DARK_MS = 300                     # all the lights are off for a moment before the power goes


class GoodbyeScreen(Screen):
    name = "the MintySoft logo"

    def __init__(self, app, logo):
        super().__init__(app)
        self.img = fitted(logo, self.size)
        self.dots = self.img.load()
        self.lit = [(x, y) for y in range(self.img.height) for x in range(self.img.width) if self.dots[x, y] != (0, 0, 0)]
        random.shuffle(self.lit)
        self.count = len(self.lit)

    def frame(self, ms):
        left = self.count - int(self.count * min(1.0, max(0.0, (ms - LOGO_MS) / FADE_MS)))
        while len(self.lit) > left:
            self.dots[self.lit.pop()] = (0, 0, 0)
        return self.img.copy()


def then(app, do):
    """Show the screen, then do it: "reboot" or "shutdown". Without the picture it is done at once, as it was before."""
    act = system.reboot if do == "reboot" else system.shutdown
    if app.engine.goodbye:
        return                                    # pressed twice
    try:
        sc = GoodbyeScreen(app, Image.open(LOGO).convert("RGB"))
    except OSError:
        threading.Timer(1.5, act).start()
        return
    sc.t0 = time.time()
    app.engine.goodbye = sc

    def off():
        if act() != 0:                # still here: the panel must not stay dark
            app.log.add("%s did not work" % do.capitalize())
            app.engine.goodbye = None
    threading.Timer((LOGO_MS + FADE_MS + DARK_MS) / 1000, off).start()
