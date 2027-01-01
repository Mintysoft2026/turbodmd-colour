"""Everything that can be on the panel. Each screen draws one frame at a time:
frame(ms) -> RGB image, where ms counts from when the screen started."""
import locale
import math
import os
import random
import socket
import time

from PIL import Image, ImageDraw

from .playing import fmt as playing_fmt
from . import APP_NAME, VERSION, clockfonts, fonts, football, gfx, note, undissolve
from .fonts import draw_text as _draw_text, text_width
from .scoreboard import fmt_score
from .timers import countdown_days, fmt_clock


# ---------------- the always-on clock (2.2.0) ----------------
# "The product is fundamentally a clock": while a feed or an animation shows, a small clock
# stays at the top right, like the time at the top of a phone. Nothing is drawn under it.
CORNER = [0, 0]           # width and height kept clear at the top right while a feed is being drawn
_SMALL = {"0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
          "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001001001001",
          "8": "111101111101111", "9": "111101111001111", "P": "111101111100100", "A": "111101111101101",
          "M": "101111111101101"}


def draw_text(img, text, x, y, colour, scale=1, align=0, width=None):
    """fonts.draw_text, except that text put against the right edge stops short of the clock."""
    if align == 2 and width is None and CORNER[0] and y < CORNER[1]:
        width = img.width - x - CORNER[0]
    return _draw_text(img, text, x, y, colour, scale, align, width)


def corner_clock_text(app, now=None):
    """15:54, or 3:54PM when the clock is set to 12 hours."""
    t = time.localtime(now)
    fmt = str(app.settings["clock_format"])
    if any(k in fmt for k in ("%I", "%l", "%p", "%P", "%r")):
        return "%d:%02d%s" % (t.tm_hour % 12 or 12, t.tm_min, "PM" if t.tm_hour >= 12 else "AM")
    return "%02d:%02d" % (t.tm_hour, t.tm_min)


def _small_width(text):
    return sum(2 if ch == ":" else 4 for ch in text) - 1


LARGE_GAP = 7             # dark lights between the top line and the large clock: a whole empty character, as a typed space leaves


def corner_size(app, now=None, size=None):
    """(width, height) a feed keeps clear for the clock: the clock, the gap to its left and a line beneath it.
    Adaptive counts as large here; corner_fit says which of the two a picture gets."""
    text = corner_clock_text(app, now)
    if (size or app.settings["corner_clock_size"]) != "regular":
        return text_width(text) + LARGE_GAP, 8
    return _small_width(text) + 2, 6


def corner_fit(app, sc, ms, now=None, size=None):
    """regular or large: the clock's size on this picture. Adaptive is large, unless the screen's top line would have to be cut short beside it."""
    size = size or app.settings["corner_clock_size"]
    if size != "adaptive":
        return size
    if not isinstance(sc, InfoScreen):                  # an animation has no top line
        return "large"
    w, h = corner_size(app, now, "large")
    return "large" if sc.top_fits(ms, sc.W - w, h) else "regular"


def draw_corner_clock(img, app, now=None, size=None, colour=None):
    """The clock itself, on black, in the top right corner. Returns the image. size and colour: the choices on its page,
    before they are saved."""
    text = corner_clock_text(app, now)
    large = (size or app.settings["corner_clock_size"]) != "regular"
    w, h = (text_width(text) + 2, 8) if large else (_small_width(text) + 2, 6)
    W = img.width
    ImageDraw.Draw(img).rectangle([W - w, 0, W - 1, h - 1], fill=(0, 0, 0))
    col = gfx.hex_rgb(colour or app.settings["mini_clock_colour"], gfx.RED)
    if large:
        _draw_text(img, text, W - w + 2, 0, col)
        return img
    x = W - w + 2
    px = img.load()
    for ch in text:
        if ch == ":":
            px[x, 1] = col
            px[x, 3] = col
            x += 2
            continue
        g = _SMALL[ch]
        for r in range(5):
            for q in range(3):
                if g[r * 3 + q] == "1":
                    px[x + q, r] = col
        x += 4
    return img


class Screen:
    name = "screen"
    length_ms = None          # None = until replaced

    def __init__(self, app):
        self.app = app
        self.size = app.size
        self.W, self.H = self.size

    def blank(self):
        return Image.new("RGB", self.size)

    def done(self, ms):
        return self.length_ms is not None and ms >= self.length_ms

    def frame(self, ms):
        return self.blank()

    def still(self, ms):
        """Everything the picture at ms is made from: while this stays the same, the picture does, and it is
        not drawn again. None = moving, or not known: draw it every time."""
        return None


# ---------------- clock and date (original look: TTF font, pattern fill, background) ----------------
_locale_set = [None]


def set_time_locale(loc):
    if _locale_set[0] == loc:
        return
    _locale_set[0] = loc
    for cand in (loc + ".UTF-8", loc + ".utf8", loc, "C"):
        try:
            locale.setlocale(locale.LC_TIME, cand)
            return
        except (locale.Error, ValueError):
            continue


class TextStyleScreen(Screen):
    """Clock or date, drawn the way the original app did."""

    def __init__(self, app, kind="clock", length_ms=None):
        super().__init__(app)
        s = app.settings
        self.kind = kind
        self.name = kind
        self.length_ms = length_ms
        p = kind + "_"
        self.fmt = s[p + "format"]
        self.style = s["clock_style"] if kind == "clock" and clockfonts.is_style(s["clock_style"]) else None
        self.font = None if self.style else fonts.truetype(s[p + "font"], s[p + "size"], app.media_dir)
        self.smooth = bool(s[p + "smooth"])
        self.align, self.xo, self.yo = int(s[p + "align"]), int(s[p + "x"]) - 1, int(s[p + "y"]) - 1
        lib = app.library
        self.fill = None
        if s[p + "fill"] == "pattern":
            path = lib.resolve(s[p + "pattern"], "pattern")
            if path:
                self.fill = lib.load(path, self.size, fit="tile")
        bpath = lib.resolve(s[p + "background"], "background")
        self.bg = lib.load(bpath, self.size, fit="fill") if bpath else None
        if kind == "date":
            set_time_locale(s["date_locale"] or "en_GB")
        self._cache_text = None
        self._cache_mask = None

    def text(self):
        t = time.strftime(self.fmt.replace("%-", "%"), time.localtime())
        t = " ".join(t.split())                # %l pads with a space
        if self.style:                         # 3:45 PM is drawn 3:45PM, as on the Run-DMD clock
            t = t.replace(" ", "")
        return t

    def frame(self, ms):
        img = self.bg.at(ms).copy() if self.bg else self.blank()
        t = self.text()
        if t != self._cache_text:
            self._cache_text = t
            self._cache_mask = clockfonts.mask(self.style, t) if self.style else fonts.text_mask(t, self.font, self.smooth)
        m = self._cache_mask
        pos = gfx.place(self.W, self.H, m.width, m.height, self.align, self.xo, self.yo)
        fill = self.fill.at(ms) if self.fill else gfx.colour_fill(self.app.settings, self.size, ms)
        layer = gfx.fill_through(m, fill, self.size, pos)
        img.paste(layer, (0, 0), layer)
        return img


# ---------------- GIF animations ----------------
class ClockScreen(TextStyleScreen):
    """The clock (2.5.0): the time in the middle of the panel in the colour, font and size picked on
    the Clock page. No pattern, no background, never off-centre."""
    name = kind = "clock"

    def __init__(self, app, length_ms=None):
        Screen.__init__(self, app)
        s = app.settings
        self.length_ms = length_ms
        self.h24 = "%H" in s["clock_format"]
        self.colour = s["clock_colour"]
        self.font, self.fsize = clockfonts.picked(s)
        self._text = self._mask = None

    def frame(self, ms):
        t = clockfonts.time_text(self.h24)
        if t != self._text:
            self._text, self._mask = t, clockfonts.text_mask(t, self.font, self.fsize, self.app.media_dir, self.W)
        m = self._mask
        img = self.blank()
        img.paste(clockfonts.fill(self.colour, m.size, ms), ((self.W - m.width) // 2, (self.H - m.height) // 2), m)
        return img

    def still(self, ms):
        return None if clockfonts.moving(self.colour) else clockfonts.time_text(self.h24)


class GifScreen(Screen):
    name = "animation"

    def __init__(self, app, path, loops=1, min_ms=0):
        super().__init__(app)
        self.path = path
        self.title = os.path.splitext(os.path.basename(path))[0]
        self.frames = app.library.load(path, self.size, fit="fit")
        speed = 1.0                    # 2.7.0: always the speed the animation was made at
        self.speed = speed
        if self.frames:
            self.length_ms = max(min_ms, int(self.frames.total * loops / speed))
        else:
            self.length_ms = 0

    def frame(self, ms):
        if not self.frames:
            return self.blank()
        return self.frames.at(int(ms * self.speed))

    def still(self, ms):
        return id(self.frames.at(int(ms * self.speed))) if self.frames else 0        # the frames are kept as long as the screen is


# ---------------- start-up, Wi-Fi setup, progress ----------------
def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return ""


SPLASH = os.path.join(os.path.dirname(__file__), "branding", "splash.png")   # not under the GPL, see BRANDING.md


def splash_image(size, media_dir=None):
    """The logo for the panel: splash.png in the media folder if you put one there, else the built-in one."""
    for p in ([os.path.join(media_dir, "splash.png")] if media_dir else []) + [SPLASH]:
        try:
            im = Image.open(p).convert("RGB")
        except OSError:
            continue
        return fitted(im, size)
    return None


def fitted(im, size):
    """A logo on a panel of another size: made smaller if it must be, and in the middle."""
    if im.size == tuple(size):
        return im
    im.thumbnail(size, Image.LANCZOS)
    bg = Image.new("RGB", size)
    bg.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
    return bg


def draw_named_version(img, name, version, y, colour):
    """The name and the version on one centred line. The version's full stops take less room, and the gaps
    between the words get narrower where that is needed; if it still doesn't fit, the name stands alone."""
    words = name.split(" ")
    parts = version.split(".")
    dot = 4                                       # a full stop is 2 lights wide, with one dark light on each side
    wide = sum(text_width(w) for w in words + parts) + dot * (len(parts) - 1)
    gap = min(6, (img.width - wide) // len(words))
    if gap < 3:
        draw_text(img, name, 0, y, colour, align=1)
        return
    x = (img.width - wide - gap * len(words)) // 2
    for w in words:
        _draw_text(img, w, x, y, colour)
        x += text_width(w) + gap
    for i, p in enumerate(parts):
        if i:
            _draw_text(img, ".", x, y, colour)
            x += dot
        _draw_text(img, p, x, y, colour)
        x += text_width(p)


class IpScreen(Screen):
    """Name and version, IP address and network name."""
    name = "IP address"
    length_ms = 6000

    def info(self):
        img = self.blank()
        c = gfx.InfoColours(self.app.settings)
        draw_named_version(img, APP_NAME.upper(), VERSION, 1, c.head)
        ip = self.app.ip or local_ip()
        draw_text(img, ip or "NO NETWORK", 0, 12, c.text if ip else gfx.RED, align=1)
        # the address people type: as bright as the IP address; a long name goes without its ".local"
        host = self.app.settings["hostname"] or "turbodmd-colour"
        full = host + ".local"
        draw_text(img, full if text_width(full) <= self.W else host, 0, 23, c.text, align=1)
        return img

    def frame(self, ms):
        return self.info()


class StartupScreen(IpScreen):
    """The logo for 5 seconds, then the information for 10 seconds. When the board was switched on, the logo first
    appears light by light (undissolve.py)."""
    name = "start-up screen"
    SPLASH_MS = 5000
    length_ms = SPLASH_MS + 10000

    def __init__(self, app, appear=False):
        super().__init__(app)
        self.logo = splash_image(self.size, getattr(app, "media_dir", None))
        self.appear = undissolve.Undissolve(self.logo) if appear and self.logo is not None else None
        self.before = undissolve.LENGTH_MS if self.appear else 0
        self.length_ms = self.before + StartupScreen.length_ms

    def frame(self, ms):
        if ms < self.before:
            return self.appear.frame(ms)
        ms -= self.before
        if self.logo is not None and ms < self.SPLASH_MS:
            return self.logo.copy()
        return self.info()


def draw_tall(img, text, y, colour):
    """One centred line 14 lights high: twice the size where that fits, otherwise twice the height."""
    if text_width(text, 2) <= img.width:
        draw_text(img, text, 0, y, colour, scale=2, align=1)
        return
    line = Image.new("RGB", (img.width, 7), (0, 0, 0))
    _draw_text(line, text, 0, 0, colour, align=1)
    img.paste(line.resize((img.width, 14), Image.NEAREST), (0, y))


def draw_close(img, text, y, colour):
    """One centred line; a line a little too long for the panel gets narrower gaps between its words."""
    gap = 6
    words = text.split(" ")
    wide = lambda g: sum(text_width(w) + 1 for w in words) + g * (len(words) - 1) - 1
    while wide(gap) > img.width and gap > 3:
        gap -= 1
    x = (img.width - wide(gap)) // 2
    for w in words:
        _draw_text(img, w, x, y, colour)
        x += text_width(w) + 1 + gap


class SetupScreen(Screen):
    """While the setup hotspot is open: the four steps, one after another (2.8.0)."""
    name = "Wi-Fi setup"
    STEP_MS = 5000

    def __init__(self, app, ssid="TurboDMD-Colour-Setup", addr="10.42.0.1"):
        super().__init__(app)
        self.steps = (("ON YOUR PHONE", "OPEN WI-FI SETTINGS", ""),
                      ("JOIN THIS NETWORK", ssid, ""),
                      ("PICK YOUR", "HOME WI-FI NETWORK", "ON THE PAGE THAT OPENS"),
                      ("NO PAGE? GO TO", addr, "IN YOUR WEB BROWSER"))

    def frame(self, ms):
        img = self.blank()
        n = int(ms // self.STEP_MS) % len(self.steps)
        top, big, foot = self.steps[n]
        y = max(0, (self.H - 32) // 2) + (0 if foot else 4)
        w = text_width(top) + 12
        x = (self.W - w) // 2
        draw_text(img, str(n + 1), x, y, gfx.ORANGE)
        _draw_text(img, top, x + 12, y, gfx.WHITE)
        draw_tall(img, big, y + 9, gfx.GREEN)
        if foot:
            draw_close(img, foot, y + 25, gfx.WHITE)
        return img


class ConnectedScreen(Screen):
    """Straight after joining the home Wi-Fi network: the address to open, for a minute."""
    name = "Wi-Fi connected"
    length_ms = 60000

    def frame(self, ms):
        img = self.blank()
        ip = self.app.ip if self.app.ip and not self.app.wifi.ap else local_ip()
        host = (self.app.settings["hostname"] or "turbodmd-colour") + ".local"
        fits = text_width(host) <= self.W
        y = max(0, (self.H - 32) // 2)
        draw_text(img, "CONNECTED! NOW OPEN", 0, y, gfx.GREEN, align=1)
        draw_tall(img, host if fits else ip or "", y + 9, gfx.WHITE)
        if fits and ip:
            draw_close(img, "OR " + ip, y + 25, gfx.dim(gfx.WHITE, 0.6))
        return img


class ProgressScreen(Screen):
    name = "update"

    def __init__(self, app, msg="UPDATING..."):
        super().__init__(app)
        self.msg, self.pct = msg, 0

    def frame(self, ms):
        img = self.blank()
        d = ImageDraw.Draw(img)
        draw_text(img, self.msg, 0, 4, gfx.ORANGE, align=1)
        d.rectangle([4, 18, self.W - 5, 25], outline=gfx.WHITE)
        d.rectangle([6, 20, 6 + int((self.W - 12) * max(0, min(100, self.pct)) / 100) - 1, 23], fill=gfx.GREEN)
        return img


# ---------------- the Vestaboard Note ----------------
class NoteScreen(Screen):
    """Shows a board, playing its flap or reveal frames first."""
    name = "message"

    def __init__(self, app, frames, step_ms, board):
        super().__init__(app)
        s = app.settings
        self.frames, self.step_ms, self.board = frames, max(20, step_ms), board
        self.text_rgb = note.TEXT_RGB
        self.grey, self.hinge = int(s["tile_grey"]), bool(s["hinge"])
        self._cache = {}

    def board_at(self, ms):
        k = int(ms // self.step_ms)
        return (self.frames[k], k) if k < len(self.frames) else (self.board, -1)

    def frame(self, ms):
        b, k = self.board_at(ms)
        if k not in self._cache:
            seams = None
            if k > 0:
                prev = self.frames[k - 1]
                seams = [[b[r][c] != prev[r][c] and b[r][c] != self.board[r][c] for c in range(note.COLS)]
                         for r in range(note.ROWS)]
            self._cache = {k: note.render(b, self.size, self.text_rgb, self.grey, self.hinge, seams)}
        return self._cache[k]

    def still(self, ms):
        return self.board_at(ms)[1]


class ScrollScreen(Screen):
    """A message too long for the 3 x 15 grid scrolls across in big letters."""
    name = "message"

    def __init__(self, app, text, loops=0):
        super().__init__(app)
        self.text = fonts.plain(text)
        self.scale = 2 if self.H >= 20 else 1
        self.w = text_width(self.text, self.scale)
        self.loops = loops
        self.pass_ms = int((self.W + self.w) / 60.0 * 1000)    # 60 pixels a second

    def done(self, ms):
        return self.loops and ms >= self.pass_ms * self.loops

    def frame(self, ms):
        img = self.blank()
        x = self.W - int((ms % self.pass_ms) * 60 / 1000)
        c = gfx.main_colour(self.app.settings)
        draw_text(img, self.text, x, (self.H - 7 * self.scale) // 2, c, self.scale)
        return img


# ---------------- live info ----------------
def weather_icon(kind, size=14, ms=0):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size
    sun, cloud, rain, snow = (255, 200, 0), (200, 200, 210), (60, 140, 255), (255, 255, 255)
    if kind in ("sun", "partsun"):
        r = s * 0.28
        cx, cy = (s / 2, s / 2) if kind == "sun" else (s * 0.38, s * 0.38)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=sun)
        for i in range(8):
            a = i * math.pi / 4 + ms / 3000.0
            d.point((cx + math.cos(a) * r * 1.6, cy + math.sin(a) * r * 1.6), fill=sun)
    if kind != "sun":
        y0 = s * 0.35 if kind != "partsun" else s * 0.45
        d.ellipse([s * 0.1, y0, s * 0.55, y0 + s * 0.4], fill=cloud)
        d.ellipse([s * 0.35, y0 - s * 0.12, s * 0.9, y0 + s * 0.4], fill=cloud)
        d.rectangle([s * 0.2, y0 + s * 0.2, s * 0.8, y0 + s * 0.4], fill=cloud)
    if kind in ("rain", "storm"):
        off = (ms // 150) % 3
        for i in range(3):
            x = int(s * (0.25 + i * 0.22))
            y = int(s * 0.8) + (off + i) % 3 - 1
            d.line([x, y, x - 1, y + 2], fill=rain)
    if kind == "snow":
        for i in range(3):
            d.point((int(s * (0.25 + i * 0.22)), int(s * 0.85) + (ms // 300 + i) % 2), fill=snow)
    if kind == "storm":
        d.line([s * 0.55, s * 0.55, s * 0.45, s * 0.75, s * 0.6, s * 0.75, s * 0.5, s * 0.98], fill=(255, 230, 0))
    return img


class InfoScreen(Screen):
    def __init__(self, app, page, length_ms):
        super().__init__(app)
        self.page = page
        self.name = page
        self.length_ms = length_ms
        self.c = gfx.InfoColours(app.settings)
        self.data = app.live.data.get(page)

    def top_fits(self, ms, room, height):
        """Whether everything on the top line at ms fits in room lights, uncut. The clock is height lights high."""
        return True


class WeatherScreen(InfoScreen):
    colour = place = corner = None           # the choices on the page, before they are saved: for the picture there

    def town(self):
        return (self.app.settings["weather_place"] if self.place is None else self.place)[:12]

    def graph(self, ms):
        """(coldest, warmest, hours) in the second half, when the next 24 hours show; None before that."""
        hours = (self.data or {}).get("hours") or []
        return (min(hours), max(hours), hours) if ms > self.length_ms / 2 and len(hours) >= 6 else None

    def top_fits(self, ms, room, height):
        g = self.graph(ms)
        if g:
            return text_width("NEXT 24H " + self.span(g)) <= room
        return text_width(self.town()) + 2 <= self.symbol(self.W - room)[1]

    def words(self):
        """(the temperature, the weather in words as far as they fit beside it, where they start)"""
        from .live import wmo_text
        temp = "%d°C" % round(self.data["temp"])
        x = text_width(temp, 2) + 4
        return temp, wmo_text(self.data["code"])[:(self.W - x + 1) // 6].rstrip(), x

    def symbol(self, lost):
        """(size, x) of the weather symbol, lost lights from the right. It reaches down to the words, so above long ones it is drawn small."""
        end = self.W - lost - (0 if lost > 27 else 2)              # the large clock (over 27 wide) brings a gap of its own
        _temp, words, x = self.words() if self.data else ("", "", 0)
        size = 14 if x + text_width(words) < end - 14 else 8
        return size, end - size

    @staticmethod
    def span(g):
        return "%d-%d°C" % (round(g[0]), round(g[1]))

    def frame(self, ms):
        img = self.blank()
        w, c, s = self.data, self.c, self.app.settings
        if not w:
            return img
        tc = gfx.hex_rgb(self.colour or s["weather_text_colour"], c.text)
        lost = CORNER[0] if self.corner is None else self.corner
        size, at = self.symbol(lost)
        icon = weather_icon(__import__("rpi2dmd_plus.live", fromlist=["wmo_icon"]).wmo_icon(w["code"]), size, ms)
        img.paste(icon, (at, 0), icon)
        draw_text(img, self.town()[:max(0, (at - 1) // 6)].rstrip(), 0, 0, c.head)     # clear of the picture beside it
        temp, words, x = self.words()
        draw_text(img, temp, 0, 9, tc, 2)
        draw_text(img, words, x, 9, c.text)
        draw_text(img, "HI %d LO %d" % (round(w["hi"]), round(w["lo"])), x, 17, c.head)
        g = self.graph(ms)
        if g:
            # second half: a temperature graph for the next 24 hours
            img = self.blank()
            lo, hi, hours = g
            draw_text(img, "NEXT 24H" if text_width("NEXT 24H " + self.span(g)) <= self.W - CORNER[0] else "24H", 0, 0, c.head)
            draw_text(img, self.span(g), 0, 0, c.text, align=2)
            span = max(1.0, hi - lo)
            d = ImageDraw.Draw(img)
            n = len(hours)
            pts = [(int(i * (self.W - 1) / (n - 1)), int(self.H - 2 - (v - lo) / span * (self.H - 11))) for i, v in enumerate(hours)]
            for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
                d.line([x0, y0, x1, y1], fill=gfx.lerp(gfx.BLUE, gfx.ORANGE, ((y0 - 9) / (self.H - 11)) * -1 + 1))
            return img
        draw_text(img, "RAIN %d%%  WIND %dMPH" % (w["rain"], round(w["wind"])), 0, 25, c.head, align=1)
        return img


class NewsScreen(InfoScreen):
    """Headlines scroll across, one after another."""
    colour = None                            # as WeatherScreen's

    def __init__(self, app, page, length_ms, count=2):
        super().__init__(app, page, length_ms)
        self.heads = list(self.data or [])
        self.idx = random.randrange(len(self.heads)) if self.heads else 0
        self.count = count
        self.passes = []
        t = 0
        for i in range(count):
            h = fonts.plain(self.heads[(self.idx + i) % len(self.heads)]) if self.heads else ""
            dur = int((self.W + text_width(h, 2)) / 60.0 * 1000)
            self.passes.append((t, dur, h))
            t += dur
        self.length_ms = max(t, 1)

    def frame(self, ms):
        img = self.blank()
        if not self.heads:
            return img
        for start, dur, h in self.passes:
            if start <= ms < start + dur or (start + dur >= self.length_ms and ms >= start):
                draw_text(img, "NEWS", 0, 0, self.c.head)
                x = self.W - int((ms - start) * 60 / 1000)
                draw_text(img, h, x, 12, gfx.hex_rgb(self.colour or self.app.settings["news_text_colour"]), 2)
                break
        return img


def draw_score(img, m, x, y, dimmed=False):
    """"ARS 2-1 CHE", each team in its own colour. Returns the width."""
    f = (lambda c: gfx.dim(c, 0.4)) if dimmed else (lambda c: c)
    for word, colour in ((m["h"], football.team_colour(m["h"])), ("%d-%d" % (m["hs"], m["as"]), gfx.GREEN if m["state"] in ("live", "ht") else gfx.WHITE),
                         (m["a"], football.team_colour(m["a"]))):
        draw_text(img, word, x, y, f(colour))
        x += len(word) * 6 + 6
    return x


class FootballScreen(InfoScreen):
    """The matches being played, three at a time and round again; after the last one, the results."""
    PITCH = 11

    def __init__(self, app):
        super().__init__(app, "football", None)

    def still(self, ms):
        return int(ms // (football.PAGE_S * 1000)), repr(self.app.live.football_panel())

    def on_page(self, ms):
        """(the matches on the panel at ms, the height the first one starts at, dimmed)"""
        rows, dimmed = self.app.live.football_panel()
        per = max(1, min(3, (self.H + 4) // self.PITCH))
        pages = max(1, -(-len(rows) // per))
        n = int(ms // (football.PAGE_S * 1000)) % pages
        top = max(0, (self.H - (self.PITCH * (min(per, len(rows)) - 1) + 7)) // 2)      # the last page starts at the same height
        return rows[n * per:(n + 1) * per], top, dimmed

    WORDS = {"ht": "HT", "ft": "FT"}

    def width(self, m):
        return text_width(" ".join(["%s %d-%d %s" % (m["h"], m["hs"], m["as"], m["a"])] + [self.WORDS[k] for k in (m["state"],) if k in self.WORDS]))

    def top_fits(self, ms, room, height):
        shown, top, _dimmed = self.on_page(ms)
        return not shown or top >= height or self.width(shown[0]) <= room

    def frame(self, ms):
        img = self.blank()
        shown, top, dimmed = self.on_page(ms)
        for i, m in enumerate(shown):
            y = top + i * self.PITCH
            x = draw_score(img, m, 0, y, dimmed)
            word = self.WORDS.get(m["state"])
            if word and (y >= CORNER[1] or self.width(m) <= self.W - CORNER[0]):          # no room beside a large 12-hour clock: the score alone
                draw_text(img, word, x, y, gfx.dim(self.c.head, 0.4) if dimmed else self.c.head)
        return img


class GoalScreen(InfoScreen):
    """GOAL! (or RED CARD) above the score, with a coloured tile beside the side it belongs to."""

    def __init__(self, app, kind, match, side):
        super().__init__(app, "football", None)
        self.name = "goal" if kind == "goal" else "red card"
        self.kind, self.m, self.side = kind, match, side
        self.big = "GOAL!" if kind == "goal" else "RED CARD"

    def top_fits(self, ms, room, height):
        return text_width(self.big, 2) <= room

    def frame(self, ms):
        img = self.blank()
        m, goal, big = self.m, self.kind == "goal", self.big
        col = gfx.GREEN if goal else gfx.RED
        w = text_width(big, 2)
        under = w > self.W - CORNER[0]                       # too wide to stand beside a large mini clock: just below it
        if not goal or ms > 4000 or int(ms // 400) % 2 == 0:             # GOAL! flashes for the first four seconds
            draw_text(img, big, max(0, min((self.W - w) // 2, self.W - CORNER[0] - w)), CORNER[1] if under else 2, col, 2)      # clear of the mini clock
        w = text_width("%s %d-%d %s" % (m["h"], m["hs"], m["as"], m["a"]))
        x = (self.W - w) // 2
        y = 24 if under else 22
        draw_score(img, dict(m, state="ft"), x, y)
        d, tx = ImageDraw.Draw(img), x - 11 if self.side == "h" else x + w + 4
        d.rectangle([tx, y, tx + 6, y + 6], fill=col)
        return img


class CountdownScreen(InfoScreen):
    colour = what = date = corner = None              # as WeatherScreen's

    def heading(self):
        return (self.app.settings["countdown_name"] if self.what is None else self.what)[:21]

    def top_fits(self, ms, room, height):
        return text_width(self.heading()) <= room

    def frame(self, ms):
        img = self.blank()
        s, c = self.app.settings, self.c
        d = countdown_days(self.date or s["countdown_date"])
        room = self.W - (CORNER[0] if self.corner is None else self.corner)
        name = self.heading()[:(room + 1) // 6].rstrip()
        draw_text(img, name, min((self.W - text_width(name)) // 2, room - text_width(name)), 2, c.head)      # in the middle, or as near as the mini clock lets it
        big = "TODAY!" if d == 0 else "TOMORROW" if d == 1 else "-- DAYS" if d < 0 else "%d DAYS" % d      # -- only in the picture on its page
        draw_text(img, big, 0, 14, gfx.hex_rgb(self.colour or s["countdown_text_colour"]), 2 if len(big) <= 10 else 1, align=1)
        return img

    def still(self, ms):
        s = self.app.settings
        return s["countdown_name"], countdown_days(s["countdown_date"]), s["countdown_text_colour"]


def fit_name(label, short, room):
    """A reading's name in at most room letters. The sender's short form has four letters at most
    (LEXUS becomes LEXU), so it is used only where no more than that fits."""
    if len(label) <= room:
        return label
    if room <= 4:
        return short[:room]
    words = label[:room].split(" ")
    if len(words) > 1 and len(words[-1]) < 3 and label[room] != " ":
        words.pop()                                    # one or two letters of a word say nothing
    return " ".join(words).rstrip()


class FeedScreen(InfoScreen):
    """Data feed pieces (shared-contract.md): the name on the left, the reading on the right,
    three to a page, lowest "order" first. The reading takes its colour from the piece's level
    (ok green, warn amber, alert red). A stale piece keeps its colour but is shown dimmer.
    A piece with a range (min and max, or a unit of %) gets a thin bar under its row."""
    PITCH = 11
    STALE_DIM = 0.35
    BAR_BACK = 0.22           # the unfilled part of a bar, as a fraction of its colour

    def __init__(self, app, page, length_ms, src=None, total_ms=None):
        """src: only that source's readings ("m" Mintyserver, "h" Home Assistant).
        total_ms: the time for all the pages together, shared equally (the Display order)."""
        super().__init__(app, page, length_ms)
        self.name = "data feed"
        self.pieces = [p for p in app.feed.shown() if src is None or p["src"] == src]
        self.rows = max(1, min(3, (self.H + 4) // self.PITCH))
        self.cols = max(6, (self.W + 1) // 6)
        self.pages = max(1, -(-len(self.pieces) // self.rows))
        self.page_ms = max(1000, int(length_ms or 10000))
        if total_ms:
            self.page_ms = max(1000, int(total_ms) // self.pages)
        self.length_ms = self.page_ms * self.pages

    def level_colour(self, level):
        c = self.c
        return {"ok": gfx.GREEN, "warn": gfx.AMBER, "alert": gfx.RED}.get(level, c.text)

    def row_text(self, p, lost=0):
        """(name, reading): the full label if it fits beside the reading, otherwise as much of it
        as does. lost: lights at the end of the row taken by the always-on clock."""
        text = p["text"][:self.cols]
        room = max(0, (self.W - lost - text_width(text) - 2) // 6)          # a letter and its gap are six lights
        return fit_name(p["label"], p["short"], room), text

    @staticmethod
    def bar_fraction(p):
        """How full the piece's bar is (0 to 1), or None if it has no bar: it needs a number
        and a range, where a unit of % means 0 to 100."""
        v, lo, hi = p["value"], p["min"], p["max"]
        if v is None:
            return None
        if lo is None and hi is None and p["unit"].strip() == "%":
            lo, hi = 0, 100
        if lo is None or hi is None or hi <= lo:
            return None
        return max(0.0, min(1.0, (v - lo) / float(hi - lo)))

    def still(self, ms):
        now = time.time()                     # the readings themselves were picked when the screen was made
        return min(self.pages - 1, int(ms // self.page_ms)), tuple(self.app.feed.stale(p, now) for p in self.pieces)

    def on_page(self, ms):
        """(the readings on the panel at ms, how full the bar of each is, the height the first one starts at)"""
        n = min(self.pages - 1, int(ms // self.page_ms))
        shown = self.pieces[n * self.rows:(n + 1) * self.rows]
        bars = [self.bar_fraction(p) for p in shown]
        last = 10 if shown and bars[-1] is not None else 7          # the last row's height, with its bar
        return shown, bars, max(0, (self.H - (self.PITCH * (len(shown) - 1) + last)) // 2)

    def top_fits(self, ms, room, height):
        shown, _bars, top = self.on_page(ms)
        return not shown or top >= height or self.row_text(shown[0], self.W - room)[0] == shown[0]["label"]

    def frame(self, ms):
        img = self.blank()
        shown, bars, top = self.on_page(ms)
        now = time.time()
        d = ImageDraw.Draw(img)
        for i, p in enumerate(shown):
            y = top + i * self.PITCH
            name, text = self.row_text(p, CORNER[0] if y < CORNER[1] else 0)
            head, col = self.c.head, self.level_colour(p["level"])
            if self.app.feed.stale(p, now):
                head, col = gfx.dim(head, self.STALE_DIM), gfx.dim(col, self.STALE_DIM)
            if name:
                draw_text(img, name, 0, y, head)
            draw_text(img, text, 0, y, col, align=2)
            if bars[i] is not None and y + 9 < self.H:
                full = int(round(bars[i] * self.W))
                d.rectangle([0, y + 8, self.W - 1, y + 9], fill=gfx.dim(col, self.BAR_BACK))
                if full > 0:
                    d.rectangle([0, y + 8, full - 1, y + 9], fill=col)
        return img


INFO_SCREENS = {"weather": WeatherScreen, "news": NewsScreen, 
                "countdown": CountdownScreen, "feed": FeedScreen}


# ---------------- scoreboard, timers ----------------
class ScoreScreen(Screen):
    name = "scoreboard"

    def frame(self, ms):
        img = self.blank()
        st = self.app.scores.state()
        c = gfx.InfoColours(self.app.settings)
        if not st.get("players"):
            return img
        n = st["players"]
        head = "GAME OVER" if st["over"] else "BALL %d/%d" % (st["ball"], st["balls"])
        mach = st["machine"][:21]
        big = n == 1 and len(fmt_score(st["score"][0])) <= 10
        if big:
            draw_text(img, head, 0, 0, gfx.ORANGE)
            if mach and len(mach) + len(head) < 21:
                draw_text(img, mach, 0, 0, c.dim_, align=2)
            col = c.good if st["made"][0] else c.up
            draw_text(img, fmt_score(st["score"][0]), 0, 12, col, 2, align=1)
            if st["over"] and st["made"][0]:
                draw_text(img, "HIGH SCORE!", 0, 25, c.good, align=1)
            return img
        y = 0
        if n < 4:
            draw_text(img, head, 0, 0, gfx.ORANGE)
            if mach and len(mach) + len(head) < 20:
                draw_text(img, mach, 0, 0, c.dim_, align=2)
            y = 8
        for p in range(n):
            up = not st["over"] and p == st["up"]
            col = (c.good if st["made"][p] else c.other) if st["over"] else (c.up if up else c.other)
            mark = ">" if up else ("*" if st["over"] and st["made"][p] else " ")
            draw_text(img, mark + st["ini"][p], 0, y, col)
            draw_text(img, fmt_score(st["score"][p]), 0, y, col, align=2)
            y += 8
        return img


class HighScoreScreen(Screen):
    name = "high scores"
    length_ms = 10000

    def __init__(self, app, machine):
        super().__init__(app)
        self.machine = machine

    def frame(self, ms):
        img = self.blank()
        c = gfx.InfoColours(self.app.settings)
        draw_text(img, self.machine[:21] or "HIGH SCORES", 0, 0, gfx.ORANGE, align=1)
        rows = self.app.scores.top(self.machine)
        per = 3
        page = (ms // 4000) % max(1, math.ceil(len(rows) / per))
        for i, e in enumerate(rows[page * per:(page + 1) * per]):
            k = page * per + i
            draw_text(img, "%d %s" % (k + 1, e["ini"]), 0, 8 + i * 8, c.text)
            draw_text(img, fmt_score(e["score"]), 0, 8 + i * 8, c.text, align=2)
        return img


class TimerScreen(Screen):
    name = "timer"

    def frame(self, ms):
        img = self.blank()
        t = self.app.timers.current()
        if not t:
            return img
        c = gfx.InfoColours(self.app.settings)
        secs = int(t.left() + 0.999)
        txt = fmt_clock(secs)
        size = 2 if len(txt) > 7 else 3
        blink_off = t.paused_left is not None and (ms // 500) % 2
        col = c.warn if secs <= 10 else c.up
        if not blink_off:
            y = 0 if t.label else 4
            draw_text(img, txt, 0, y + (1 if size == 2 else 0), col, size, align=1)
        # progress ring along the edge
        d = ImageDraw.Draw(img)
        frac = t.left() / max(1, t.total)
        n = int((2 * (self.W + self.H) - 4) * frac)
        edge = [(x, 0) for x in range(self.W)] + [(self.W - 1, y) for y in range(1, self.H)] + \
               [(x, self.H - 1) for x in range(self.W - 2, -1, -1)] + [(0, y) for y in range(self.H - 2, 0, -1)]
        for p in edge[:n]:
            d.point(p, fill=gfx.dim(col, 0.35))
        if t.label:
            draw_text(img, t.label, 0, 24, gfx.ORANGE, align=1)
        n_more = len(self.app.timers.timers) - 1
        if n_more > 0:
            draw_text(img, "+%d" % n_more, 0, 0, c.dim_, align=2)
        return img


class AlarmScreen(Screen):
    name = "timer alarm"

    def frame(self, ms):
        img = self.blank()
        on = (ms // 400) % 2 == 0
        if on:
            img.paste(gfx.RED, (0, 0, self.W, self.H))
        draw_text(img, "TIME'S UP", 0, 4, gfx.BLACK if on else gfx.WHITE, 2, align=1)
        if self.app.timers.alarm_label:
            draw_text(img, self.app.timers.alarm_label, 0, 23, gfx.BLACK if on else gfx.ORANGE, align=1)
        return img


# ---------------- tests ----------------
# Diagnostics, Display tests (2.17.0): four tests an owner can judge without knowing the wiring. Paul's wording.
DISPLAY_TESTS = (
    ("colours", "Colours", "Detects dead pixels, a missing colour, or a weak power supply"),
    ("slanted", "Slanted lines", "Detects missing, doubled, or muddled rows"),
    ("vertical", "Vertical lines", "Detects a smeared or wobbly display"),
    ("shades", "Shades", "Detects missing dim areas or flickering"),
)
TEST_COLOURS = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255))
TEST_SHADES = (8, 16, 32, 56, 90, 140, 200, 255)


def draw_test(key, size, rows=32, ms=0):
    """One display test. rows: the height of one panel. Its top and bottom half are lit through the same
    row wires, so each half has a slanted line of its own that uses every one of them."""
    W, H = size
    img = Image.new("RGB", size)
    if key == "colours":                              # one after another, sharing the 30 seconds
        n = len(TEST_COLOURS)
        img.paste(TEST_COLOURS[min(n - 1, int(ms) * n // TestScreen.length_ms)], (0, 0, W, H))
    elif key == "slanted":
        half = max(1, rows // 2)
        for y in range(H):
            r = y % half
            img.paste((255, 255, 255), (r * W // half, y, (r + 1) * W // half, y + 1))
    elif key == "vertical":
        for x in range(0, W, 8):
            img.paste((255, 255, 255), (x, 0, x + 1, H))
    elif key == "shades":
        bw, bh = W // len(TEST_SHADES), H // len(TEST_COLOURS)
        for j, c in enumerate(TEST_COLOURS):
            for i, v in enumerate(TEST_SHADES):
                img.paste(tuple(v if part else 0 for part in c), (i * bw, j * bh, i * bw + bw - 1, j * bh + bh - 1))
    return img


class TestScreen(Screen):
    name = "display test"
    length_ms = 30000

    def __init__(self, app, key):
        super().__init__(app)
        self.key = key
        self.name = "display test: " + key

    def frame(self, ms):
        return draw_test(self.key, self.size, int(self.app.settings["panel_rows"]), ms)


class PlayingScreen(Screen):
    """Show what's playing: the album picture on the left (if wanted and it has arrived), the track
    and the artist, and along the bottom, if wanted, a bar of how far through the song it is with the
    song's length at its right. A name too long for its line moves along."""
    name = "what's playing"
    GREEN = (30, 215, 96)

    def line(self, img, text, x0, y, colour, ms):
        room = self.W - x0
        w = text_width(text)
        if w <= room:
            draw_text(img, text, x0, y, colour)
            return
        strip = Image.new("RGB", (room, 7))
        gap = 24
        off = int(max(0, ms - 2000) * 30 / 1000) % (w + gap)       # a pause, then 30 lights a second
        draw_text(strip, text, -off, 0, colour)
        draw_text(strip, text, -off + w + gap, 0, colour)
        img.paste(strip, (x0, y))

    def frame(self, ms):
        s, st, who = self.app.settings, self.app.playing.state(), self.app.playing.which()      # each has its own two switches
        pic = self.app.playing.picture(st["art"], self.H) if st and st["art"] and s[who + "_cover"] else None
        return self.draw(st, pic, s[who + "_bar"], ms, s[who + "_text_colour"])

    def draw(self, st, pic, bar, ms=0, colour="#ffffff"):
        """st: what playing.state() says. pic: the album picture, or None. bar: with the time bar; without it the names are in the middle.
        colour: the track's; the artist is a darker shade of it, still easy to see."""
        col = gfx.hex_rgb(colour)
        img = self.blank()
        if not st or not (st["track"] or st["artist"]):
            draw_text(img, "NOTHING PLAYING", 0, (self.H - 7) // 2, (150, 150, 150), align=1, width=self.W)
            return img
        x0 = 0
        if pic is not None:
            img.paste(pic, (0, 0))
            x0 = self.H + 3
        top = max(0, (self.H - 30) // 2) if bar else (self.H - 17) // 2 - 1
        self.line(img, st["track"], x0, top + 1, col, ms)
        self.line(img, st["artist"], x0, top + 11, gfx.visible([round(v * 150 / 255) for v in col]), ms)
        if not bar:
            return img
        if st["length"]:
            total = playing_fmt(st["length"])
            tw = text_width(total)
            y = top + 22
            draw_text(img, total, self.W - tw, y, (150, 150, 150))
            x1 = self.W - tw - 4
            d = ImageDraw.Draw(img)
            col = self.GREEN if st["playing"] else (150, 150, 150)
            d.rectangle([x0, y + 2, x1, y + 4], fill=gfx.dim(col, 0.22))
            full = int(round((x1 - x0 + 1) * st["pos"] / float(st["length"])))
            if full > 0:
                d.rectangle([x0, y + 2, x0 + full - 1, y + 4], fill=col)
        elif st["paused"]:
            draw_text(img, "PAUSED", x0, top + 22, (150, 150, 150))
        return img


class PausedScreen(Screen):
    name = "paused"
