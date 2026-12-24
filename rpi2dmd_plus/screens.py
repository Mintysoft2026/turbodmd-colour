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
from . import APP_NAME, VERSION, clockfonts, fonts, gfx, note
from .fonts import draw_text as _draw_text, text_width
from .scoreboard import fmt_score
from .timers import countdown_days, fmt_clock


# ---------------- the always-on clock (2.2.0) ----------------
# "The product is fundamentally a clock": while a feed or an animation shows, a small red clock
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


def corner_size(app, now=None):
    """(width, height) the clock needs, with a clear line to its left and beneath it."""
    text = corner_clock_text(app, now)
    if app.settings["corner_clock_size"] == "large":
        return text_width(text) + 2, 8
    return _small_width(text) + 2, 6


def draw_corner_clock(img, app, now=None):
    """The clock itself: red, on black, in the top right corner. Returns the image."""
    text = corner_clock_text(app, now)
    w, h = corner_size(app, now)
    W = img.width
    ImageDraw.Draw(img).rectangle([W - w, 0, W - 1, h - 1], fill=(0, 0, 0))
    red = gfx.RED
    if app.settings["corner_clock_size"] == "large":
        _draw_text(img, text, W - w + 2, 0, red)
        return img
    x = W - w + 2
    px = img.load()
    for ch in text:
        if ch == ":":
            px[x, 1] = red
            px[x, 3] = red
            x += 2
            continue
        g = _SMALL[ch]
        for r in range(5):
            for q in range(3):
                if g[r * 3 + q] == "1":
                    px[x + q, r] = red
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


SPLASH = os.path.join(os.path.dirname(__file__), "assets", "splash.png")


def splash_image(size, media_dir=None):
    """The logo for the panel: splash.png in the media folder if you put one there, else the built-in one."""
    for p in ([os.path.join(media_dir, "splash.png")] if media_dir else []) + [SPLASH]:
        try:
            im = Image.open(p).convert("RGB")
        except OSError:
            continue
        if im.size != tuple(size):
            im.thumbnail(size, Image.LANCZOS)
            bg = Image.new("RGB", size)
            bg.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
            im = bg
        return im
    return None


class IpScreen(Screen):
    """Name, IP address, version and network name."""
    name = "IP address"
    length_ms = 6000

    def info(self):
        img = self.blank()
        c = gfx.InfoColours(self.app.settings)
        draw_text(img, APP_NAME.upper(), 0, 1, c.head, align=1)
        ip = self.app.ip or local_ip()
        draw_text(img, ip or "NO NETWORK", 0, 12, c.text if ip else gfx.RED, align=1)
        host = (self.app.settings["hostname"] or "turbodmd-colour").upper() + ".LOCAL"
        line = "V%s %s" % (VERSION, host)
        draw_text(img, line if text_width(line) <= self.W else "V" + VERSION, 0, 23, c.dim_, align=1)
        return img

    def frame(self, ms):
        return self.info()


class StartupScreen(IpScreen):
    """At power-on: the logo for 5 seconds, then the information for 10 seconds."""
    name = "start-up screen"
    SPLASH_MS = 5000
    length_ms = SPLASH_MS + 10000

    def __init__(self, app):
        super().__init__(app)
        self.logo = splash_image(self.size, getattr(app, "media_dir", None))

    def frame(self, ms):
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


class FreeTextScreen(Screen):
    """Home Assistant "Screen text": ordinary text on the whole panel, any case, the biggest
    size that fits (1 big line down to 3 small ones). Scrolls only if it still won't fit.
    A | or a new line forces a line break."""
    name = "text"
    FONT = "builtin:VT323-Regular.ttf"
    SIZES = (32, 24, 20, 16, 12)

    def __init__(self, app, text):
        super().__init__(app)
        self.text = " ".join(fonts.plain(str(text), upper=False).replace("|", "\n").split(" "))
        self.scroll = None
        for size in self.SIZES:
            font = fonts.truetype(self.FONT, size, app.media_dir)
            lines = _wrap(self.text, font, self.W)
            if not lines:
                continue
            pitch = _line_height(font) + (1 if size <= 16 else 2)
            if pitch * len(lines) - (pitch - _line_height(font)) <= self.H:
                self.lines, self.font, self.pitch = lines, font, pitch
                break
        else:
            font = fonts.truetype(self.FONT, 20 if self.H >= 20 else 12, app.media_dir)
            line = " ".join(self.text.split())
            self.scroll = fonts.text_mask(line, font)
            self.pass_ms = int((self.W + self.scroll.width) / 60.0 * 1000)    # 60 pixels a second
        if self.scroll is None:
            self.mask = Image.new("L", self.size, 0)
            top = (self.H - (self.pitch * len(self.lines) - (self.pitch - _line_height(self.font)))) // 2
            for i, ln in enumerate(self.lines):
                if not ln:
                    continue
                m = fonts.text_mask(ln, self.font)
                y = top + i * self.pitch + self.font.getbbox(ln)[1] - self.font.getbbox("Ag")[1]
                self.mask.paste(m, ((self.W - m.width) // 2, max(0, y)))

    def frame(self, ms):
        fill = gfx.colour_fill(self.app.settings, self.size, ms)
        img = self.blank()
        if self.scroll is None:
            img.paste(fill, (0, 0), self.mask)
            return img
        x = self.W - int((ms % self.pass_ms) * 60 / 1000)
        m = Image.new("L", self.size, 0)
        m.paste(self.scroll, (x, (self.H - self.scroll.height) // 2))
        img.paste(fill, (0, 0), m)
        return img


def _line_height(font):
    b = font.getbbox("Ag")
    return b[3] - b[1]


def _wrap(text, font, width):
    """Word-wrap to the width, or None if one word alone is too wide."""
    lines = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split():
            t = (cur + " " + word).strip()
            if font.getlength(t) <= width:
                cur = t
                continue
            if font.getlength(word) > width:
                return None
            if cur:
                lines.append(cur)
            cur = word
        lines.append(cur)
    while lines and not lines[-1]:
        lines.pop()
    return lines or None


class PictureScreen(Screen):
    """Home Assistant "Picture": a still or animated picture scaled to the panel."""
    name = "picture"

    def __init__(self, app, frames, title=""):
        super().__init__(app)
        self.frames = frames
        self.title = title

    def frame(self, ms):
        return self.frames.at(ms) if self.frames else self.blank()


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


class WeatherScreen(InfoScreen):
    def frame(self, ms):
        img = self.blank()
        w, c, s = self.data, self.c, self.app.settings
        if not w:
            return img
        tc = gfx.hex_rgb(s["weather_text_colour"], c.text) if s["info_colours"] == "mixed" else c.text
        draw_text(img, s["weather_place"][:12], 0, 0, c.head)
        icon = weather_icon(__import__("rpi2dmd_plus.live", fromlist=["wmo_icon"]).wmo_icon(w["code"]), 14, ms)
        img.paste(icon, (self.W - 16 - CORNER[0], 0), icon)
        temp = "%d°C" % round(w["temp"])
        draw_text(img, temp, 0, 9, tc, 2)
        x = text_width(temp, 2) + 4
        from .live import wmo_text
        cond = wmo_text(w["code"])
        draw_text(img, cond[:12], x, 9, c.text)
        draw_text(img, "HI %d LO %d" % (round(w["hi"]), round(w["lo"])), x, 17, c.head)
        hours = w.get("hours") or []
        if ms > self.length_ms / 2 and len(hours) >= 6:
            # second half: a temperature graph for the next 24 hours
            img = self.blank()
            draw_text(img, "NEXT 24H", 0, 0, c.head)
            draw_text(img, "%d-%d°C" % (round(min(hours)), round(max(hours))), 0, 0, c.text, align=2)
            lo, hi = min(hours), max(hours)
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
            self.passes.append((t, dur, h, (self.idx + i) % max(1, len(self.heads))))
            t += dur
        self.length_ms = max(t, 1)

    def frame(self, ms):
        img = self.blank()
        if not self.heads:
            return img
        for start, dur, h, k in self.passes:
            if start <= ms < start + dur or (start + dur >= self.length_ms and ms >= start):
                draw_text(img, "NEWS", 0, 0, self.c.head)
                draw_text(img, "%d/%d" % (k + 1, len(self.heads)), 0, 0, self.c.dim_, align=2)
                x = self.W - int((ms - start) * 60 / 1000)
                draw_text(img, h, x, 12, self.c.text, 2)
                break
        return img


class FootballScreen(InfoScreen):
    def frame(self, ms):
        img = self.blank()
        f, c = self.data, self.c
        if not f:
            return img
        y = 0
        for key, label in (("last", "LAST "), ("next", "NEXT ")):
            m = f.get(key)
            if not m:
                continue
            live = m["when"] == "LIVE"
            draw_text(img, "LIVE NOW" if live else label + m["when"], 0, y, c.head)
            draw_text(img, m["text"], 0, y + 8, c.good if live else c.text, align=1)
            y += 16
        return img


class TrainsScreen(InfoScreen):
    def frame(self, ms):
        img = self.blank()
        t, c = self.data, self.c
        if not t:
            return img
        draw_text(img, t["station"][:21], 0, 0, c.head)
        rows = t["trains"]
        if not rows:
            draw_text(img, "NO TRAINS", 0, 12, c.warn, align=1)
            return img
        per = max(1, (self.H - 8) // 8)
        # more rows than fit: page through them
        page = (ms // 4000) % max(1, math.ceil(len(rows) / per))
        y = 8
        for tr in rows[page * per:(page + 1) * per]:
            e = tr["etd"].upper()
            col = c.text
            if e == "ON TIME":
                right = ("P" + tr["plat"]) if tr["plat"] else "OK"
            elif e == "CANCELLED":
                right, col = "CANC", c.warn
            elif e == "DELAYED":
                right, col = "LATE", c.warn
            else:
                right, col = e[:5], c.warn
            room = 21 - 6 - len(right) - 1
            draw_text(img, "%s %s" % (tr["std"], tr["dest"][:max(1, room)]), 0, y, c.text)
            draw_text(img, right, 0, y, col, align=2)
            y += 8
        return img


class CountdownScreen(InfoScreen):
    def frame(self, ms):
        img = self.blank()
        s, c = self.app.settings, self.c
        d = countdown_days(s["countdown_date"])
        draw_text(img, s["countdown_name"][:21], 0, 2, c.head, align=1)
        big = "TODAY!" if d == 0 else "TOMORROW" if d == 1 else "%d DAYS" % d
        draw_text(img, big, 0, 14, c.text, 2 if len(big) <= 10 else 1, align=1)
        return img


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
        if self.app.settings["info_colours"] == "red":
            return c.text
        return {"ok": gfx.GREEN, "warn": gfx.AMBER, "alert": gfx.RED}.get(level, c.text)

    def row_text(self, p, lost=0):
        """(name, reading): the full label if it fits beside the reading, otherwise the short one.
        lost: letters of the row's width taken by the always-on clock."""
        text = p["text"][:self.cols]
        room = self.cols - lost - len(text) - 1
        name = p["label"] if len(p["label"]) <= room else p["short"]
        return name[:max(0, room)], text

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

    def frame(self, ms):
        img = self.blank()
        n = min(self.pages - 1, int(ms // self.page_ms))
        shown = self.pieces[n * self.rows:(n + 1) * self.rows]
        bars = [self.bar_fraction(p) for p in shown]
        last = 10 if shown and bars[-1] is not None else 7          # the last row's height, with its bar
        top = max(0, (self.H - (self.PITCH * (len(shown) - 1) + last)) // 2)
        now = time.time()
        d = ImageDraw.Draw(img)
        for i, p in enumerate(shown):
            y = top + i * self.PITCH
            name, text = self.row_text(p, -(-CORNER[0] // 6) if y < CORNER[1] else 0)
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


INFO_SCREENS = {"weather": WeatherScreen, "news": NewsScreen, "football": FootballScreen,
                "trains": TrainsScreen, "countdown": CountdownScreen, "feed": FeedScreen}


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
PANEL_TESTS = [
    ("red", "All red", "Every dot lit red on all panels.",
     "Top half dark or patchy: the R1 line. Bottom half: R2. One whole panel dark: the ribbon between the panels."),
    ("green", "All green", "Every dot lit green.",
     "Top half dark: G1. Bottom half dark: G2. Another colour showing: the colour order (Colour order under Display panel hardware)."),
    ("blue", "All blue", "Every dot lit blue.",
     "Top half dark: B1. Bottom half dark: B2."),
    ("white", "All white", "Every dot white, the same all over.",
     "Pink, yellow or cyan areas: one colour line is missing there. Flicker or dimming: the power supply or its wires."),
    ("halves", "Top red, bottom blue", "The top half red, the bottom half blue.",
     "Swapped: the R1/B1 and R2/B2 lines are swapped. Both the same: the lower lines are joined to the upper ones."),
    ("rowA", "Address line A", "Thin stripes: one row on, one row off, all the way down.",
     "Solid block, or stripes twice as thick: the A line."),
    ("rowB", "Address line B", "Stripes two rows on, two rows off.", "Wrong stripe width: the B line."),
    ("rowC", "Address line C", "Stripes four rows on, four rows off.", "Wrong stripe width: the C line."),
    ("rowD", "Address line D", "Eight rows on, eight rows off.", "Wrong pattern: the D line."),
    ("rowE", "Address line E (64-row panels)", "On 64-row panels: the top 16 rows of each half on, the next 16 off.",
     "Only matters for 64-row panels: the E line (and the E jumper on the hat)."),
    ("cols", "Columns", "Thin vertical lines every 8 dots, straight and evenly spaced.",
     "Wobbly or smeared lines: CLK or LAT, try a higher signal slowdown. Random dots: a ground wire."),
    ("walk", "Moving dot", "One bright dot travelling along the top row, then down.",
     "Dot jumps or appears twice: CLK or LAT wiring, or signal slowdown too low."),
    ("bright", "Brightness steps", "8 blocks from very dim to full brightness.",
     "All blocks the same: the OE line. Flicker: the power supply."),
    ("gradient", "Colour gradient", "A smooth rainbow left to right, getting darker downwards.",
     "Banding or missing colours: try more colour depth (Display panel hardware, More panel settings)."),
    ("sides", "Panel order", "Each panel shows its number, 1 on the left.",
     "Numbers in the wrong order or upside down: the order the panels are wired in, or the settings under Display panel hardware."),
]


class LogoScreen(Screen):
    """Tests > Show logo: the TurboDMD Colour logo for 30 seconds."""
    name = "logo"
    length_ms = 30000

    def __init__(self, app):
        super().__init__(app)
        self.logo = splash_image(self.size, getattr(app, "media_dir", None))

    def frame(self, ms):
        return self.logo.copy() if self.logo is not None else self.blank()


class TestScreen(Screen):
    name = "test pattern"
    length_ms = 30000

    def __init__(self, app, key):
        super().__init__(app)
        self.key = key
        self.name = "test: " + key

    def frame(self, ms):
        W, H, k = self.W, self.H, self.key
        img = self.blank()
        if k in ("red", "green", "blue", "white"):
            img.paste({"red": gfx.RED, "green": (0, 255, 0), "blue": (0, 0, 255), "white": gfx.WHITE}[k], (0, 0, W, H))
            return img
        if k == "halves":
            img.paste(gfx.RED, (0, 0, W, H // 2)); img.paste((0, 0, 255), (0, H // 2, W, H))
            return img
        px = img.load()
        if k.startswith("row"):
            bit = {"rowA": 1, "rowB": 2, "rowC": 4, "rowD": 8, "rowE": 16}[k]
            for y in range(H):
                if not ((y % 32) & bit):
                    for x in range(W):
                        px[x, y] = gfx.RED
            return img
        if k == "cols":
            for x in range(0, W, 8):
                for y in range(H):
                    px[x, y] = gfx.WHITE
            return img
        if k == "walk":
            p = (ms // 30) % (W * H)
            px[p % W, p // W] = gfx.WHITE
            return img
        if k == "bright":
            levels = [4, 12, 28, 52, 90, 140, 200, 255]
            bw = W // 8
            for i, v in enumerate(levels):
                img.paste((v, v, v), (i * bw, 4, i * bw + bw - 2, H - 4))
            return img
        if k == "gradient":
            g = gfx.rainbow((W, H), 0)
            mask = gfx.gradient((W, H), [(255, 255, 255), (0, 0, 0)], vertical=True).convert("L")
            return Image.composite(g, img, mask)
        if k == "sides":
            pw = self.app.settings["panel_cols"]
            ph = self.app.settings["panel_rows"]
            n = 0
            for py in range(0, H, ph):
                for pxl in range(0, W, pw):
                    n += 1
                    ImageDraw.Draw(img).rectangle([pxl, py, pxl + pw - 1, py + ph - 1], outline=gfx.GREEN)
                    draw_text(img, str(n), pxl, py + (ph - 14) // 2, gfx.WHITE, 2, align=1, width=pw)
            return img
        return img


class ColourTestScreen(Screen):
    """Runboard 'Colour test': bands in the current colours for 30 seconds."""
    name = "colour test"
    length_ms = 30000

    def frame(self, ms):
        img = self.blank()
        s = self.app.settings
        fill = gfx.colour_fill(s, (self.W, self.H // 2), ms)
        img.paste(fill, (0, 0))
        c = gfx.InfoColours(s)
        bw = self.W // 4
        for i, col in enumerate((c.text, c.head, c.up, c.warn)):
            img.paste(col, (i * bw, self.H // 2 + 2, i * bw + bw - 2, self.H))
        return img


class PlayingScreen(Screen):
    """Show what's playing: the album picture on the left (if wanted and it has arrived), the track
    and the artist, and along the bottom a bar of how far through the song it is with the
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
        img = self.blank()
        st = self.app.playing.state()
        if not st or not (st["track"] or st["artist"]):
            draw_text(img, "NOTHING PLAYING", 0, (self.H - 7) // 2, (150, 150, 150), align=1, width=self.W)
            return img
        x0 = 0
        if st["art"]:
            pic = self.app.playing.picture(st["art"], self.H)
            if pic is not None:
                img.paste(pic, (0, 0))
                x0 = self.H + 3
        top = max(0, (self.H - 30) // 2)
        self.line(img, st["track"], x0, top + 1, (255, 255, 255), ms)
        self.line(img, st["artist"], x0, top + 11, (150, 150, 150), ms)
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


class BlankScreen(Screen):
    """A dark panel: the Display order has nothing it can show."""
    name = "nothing"
    length_ms = 5000

    def frame(self, ms):
        return self.blank()


class PausedScreen(Screen):
    name = "paused"
