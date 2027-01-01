"""Panel output: hzeller's rpi-rgb-led-matrix, or a stand-in that only keeps the picture
(for testing on a PC, and for the live preview in the web page)."""
import io
import threading
import time
import zlib

from PIL import Image

from .panel import one_panel, options


PICTURES = ("normal", "upside", "left", "right")        # the "panel_picture" setting


def as_fitted(img, cols, rows, swap, picture):
    """The picture as the panels must be sent it, when they are wired the other way round (swap: the
    row of panels runs from right to left) or fitted upside down (picture: all of it, or only the left
    or the right panel as you look at it). cols, rows: the size of one panel. The web pages show the
    picture itself, so nothing of this is seen there."""
    W, H = img.size
    if picture == "upside":
        img = img.transpose(Image.ROTATE_180)
    elif picture in ("left", "right"):
        img, x = img.copy(), 0 if picture == "left" else W - cols
        for y in range(0, H, rows):
            box = (x, y, x + cols, y + rows)
            img.paste(img.crop(box).transpose(Image.ROTATE_180), box)
    if swap and W > cols:
        out = Image.new(img.mode, (W, H))
        for x in range(0, W, cols):
            out.paste(img.crop((x, 0, x + cols, H)), (W - cols - x, 0))
        img = out
    return img


class Backend:
    name = "preview"

    def __init__(self, settings, log):
        self.s = settings
        self.log = log
        self.size = (settings["panel_cols"] * settings["panel_chain"],
                     settings["panel_rows"] * settings["panel_parallel"])
        self._last = Image.new("RGB", self.size)
        self._lock = threading.Lock()
        self.brightness = 100
        self.ok = True
        self.error = ""

    def show(self, img, brightness):
        with self._lock:
            self._last = img
            self.brightness = brightness

    def last_sign(self):
        """The same for the same picture, so that a page is not sent one it already has."""
        with self._lock:
            img = self._last
        return "%08x" % zlib.crc32(img.convert("RGB").tobytes())

    def last_png(self, scale=6):
        with self._lock:
            img = self._last.copy()
        # always at full brightness: a dim panel must still be easy to read on a phone
        big = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
        out = io.BytesIO()
        big.save(out, "PNG")
        return out.getvalue()

    def close(self):
        pass


class MatrixBackend(Backend):
    name = "rpi-rgb-led-matrix"

    def __init__(self, settings, log):
        super().__init__(settings, log)
        from rgbmatrix import RGBMatrix, RGBMatrixOptions   # only on the Pi
        s = settings
        o = options(s, RGBMatrixOptions)
        self.matrix = RGBMatrix(options=o)
        self.canvas = self.matrix.CreateFrameCanvas()
        self.size = (self.matrix.width, self.matrix.height)
        self._last = Image.new("RGB", self.size)
        self._applied = -1
        self._panel = one_panel(self.size, o)
        self._sent = (None, None, 0.0)          # what is on the panel: the dots, the brightness and when

    def show(self, img, brightness):
        super().show(img, brightness)
        b = max(0, min(100, int(brightness)))
        if self.s["panel_swap"] or self.s["panel_picture"] != "normal":
            img = as_fitted(img.convert("RGB"), *self._panel, self.s["panel_swap"], self.s["panel_picture"])
        # the library keeps the LEDs lit by itself, so the same picture is only sent again once a second
        dots = img.convert("RGB").tobytes() if b else b""
        now = time.monotonic()
        if (dots, b) == self._sent[:2] and now - self._sent[2] < 1:
            return
        if b == 0:
            self.canvas.Clear()                     # 0% = panel dark
        else:
            if b != self._applied:
                self.matrix.brightness = b
                self._applied = b
            self.canvas.brightness = b
            self.canvas.SetImage(img if img.mode == "RGB" else img.convert("RGB"))
        self.canvas = self.matrix.SwapOnVSync(self.canvas)
        self._sent = (dots, b, now)

    def close(self):
        try:
            self.matrix.Clear()
        except Exception:
            pass


def make_backend(settings, log, simulate=False):
    if not simulate:
        try:
            return MatrixBackend(settings, log)
        except ImportError:
            log.add("Panel library (rgbmatrix) not installed: running without the panel")
        except Exception as e:
            log.add("Panel could not start: %s" % e)
            b = Backend(settings, log)
            b.ok, b.error = False, str(e)
            return b
    return Backend(settings, log)
