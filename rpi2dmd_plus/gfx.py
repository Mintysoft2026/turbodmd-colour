"""Drawing helpers: colours, colour modes, pattern-filled text, 9-position layout, transitions."""
import re
import colorsys
import math
import random

from PIL import Image, ImageChops

RED = (255, 0, 0)
ORANGE = (255, 110, 0)
AMBER = (255, 170, 0)
YELLOW = (255, 220, 0)
GREEN = (0, 220, 40)
BLUE = (0, 90, 255)
VIOLET = (150, 0, 220)
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)

# Runboard quick picks, as full RGB
QUICK_PICKS = {
    "Red": "#ff0000", "Red-orange": "#ff3c00", "Orange": "#ff6e00", "Amber": "#ffaa00",
    "Yellow-green": "#b4ff00", "Green": "#00dc28", "Blue": "#005aff", "Violet": "#9600dc",
    "White": "#ffffff", "Warm white": "#fff0c8",
}
COLOUR_MODES = {
    "one": "One colour", "fire": "Fire", "traffic": "Red to amber to green",
    "gradient": "Two-colour gradient", "rainbow": "Rainbow (moving)",
}


def custom(colour):
    """True for a colour the owner picked in the square behind "Custom…" (2.20.0): "#rrggbb", small letters."""
    return isinstance(colour, str) and re.fullmatch(r"#[0-9a-f]{6}", colour) is not None


def hex_rgb(s, default=(255, 255, 255)):
    try:
        s = str(s).strip()
        if s.startswith("#"):
            s = s[1:]
        if len(s) == 3:
            s = "".join(c * 2 for c in s)
        if "," in s:
            r, g, b = (int(float(v)) for v in s.split(",")[:3])
            return (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except (ValueError, IndexError):
        return default


def rgb_hex(c):
    return "#%02x%02x%02x" % tuple(int(v) for v in c[:3])


def _light(c):
    """How bright a colour looks on the panel, 0 to 1: the panel's own curve, and the eye, which sees blue as darkest and green as lightest."""
    return sum(w * ((v / 2.55 + 16) / 116) ** 3 for w, v in zip((0.2126, 0.7152, 0.0722), c))


def visible(c):
    """c, or if it is so dark that it might not be seen on the panel, the same hue made just light enough (2.22.0, Paul: a colour that
    can't be seen looks like a broken board). The limit: at least half strength, and about as bright as pure blue, the darkest of
    the full colours. The brightness setting dims every colour alike, so what passes stays about as clear as pure blue. The colour
    square in tabs.js stops at the same limit."""
    c = tuple(int(v) for v in c[:3])
    top = max(c)
    if not top:
        return 128, 128, 128
    for m in range(max(top, 128), 256):
        lit = c if m == top else tuple(round(v * m / top) for v in c)
        if _light(lit) >= 0.06:
            return lit
    return lit


def visible_hex(colour):
    """The same for "#rrggbb"; anything else (a colour from a list, by its name) is left as it is."""
    return rgb_hex(visible(hex_rgb(colour))) if custom(colour) else colour


def dim(c, f):
    return tuple(max(0, min(255, int(v * f))) for v in c[:3])


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(size, stops, vertical=False):
    """An image with a smooth gradient through the colour stops."""
    W, H = size
    n = H if vertical else W
    line = Image.new("RGB", (1, n) if vertical else (n, 1))
    px = line.load()
    for i in range(n):
        t = i / max(1, n - 1) * (len(stops) - 1)
        k = min(int(t), len(stops) - 2) if len(stops) > 1 else 0
        c = lerp(stops[k], stops[min(k + 1, len(stops) - 1)], t - k) if len(stops) > 1 else stops[0]
        if vertical:
            px[0, i] = c
        else:
            px[i, 0] = c
    return line.resize((W, H), Image.NEAREST)


def rainbow(size, ms, speed=0.05):
    W, H = size
    line = Image.new("RGB", (W, 1))
    px = line.load()
    for x in range(W):
        h = ((x / W) + ms * speed / 1000.0) % 1.0
        r, g, b = colorsys.hsv_to_rgb(h, 1, 1)
        px[x, 0] = (int(r * 255), int(g * 255), int(b * 255))
    return line.resize((W, H), Image.NEAREST)


THEME_KEYS = ("colour_mode", "colour", "colour2", "colour_up", "colour_other", "note_text_colour")


def _mins(hhmm):
    try:
        h, m = str(hhmm).split(":")
        return int(h) * 60 + int(m)
    except ValueError:
        return -1


def active(settings):
    """The colour settings in use now: the night theme during its hours, else the normal ones."""
    d = {k: settings[k] for k in THEME_KEYS}
    if settings["night_theme_on"] and settings["night_theme"] in settings["themes"]:
        import time
        t = time.localtime()
        now, a, b = t.tm_hour * 60 + t.tm_min, _mins(settings["night_from"]), _mins(settings["night_to"])
        if a >= 0 and b >= 0 and ((a < b and a <= now < b) or (a > b and (now >= a or now < b))):
            d.update(settings["themes"][settings["night_theme"]])
    return d


def colour_fill(settings, size, ms=0):
    """The clock colour as a fill image, following the colour mode (Runboard modes in RGB)."""
    settings = active(settings)
    mode = settings["colour_mode"]
    c1 = hex_rgb(settings["colour"])
    if mode == "fire":
        return gradient(size, [(120, 0, 0), (255, 60, 0), (255, 200, 0)], vertical=True)
    if mode == "traffic":
        return gradient(size, [RED, AMBER, GREEN])
    if mode == "gradient":
        return gradient(size, [c1, hex_rgb(settings["colour2"])])
    if mode == "rainbow":
        return rainbow(size, ms)
    return Image.new("RGB", size, c1)


def main_colour(settings):
    """One colour that stands for the clock colour (for 'follow the clock colour' text)."""
    settings = active(settings)
    mode = settings["colour_mode"]
    if mode == "fire":
        return (255, 120, 0)
    if mode == "traffic":
        return AMBER
    return hex_rgb(settings["colour"])


class InfoColours:
    """The colours of the feeds. One fixed set since 2.10.0: names in orange, text in white,
    good readings green, warnings red."""

    def __init__(self, settings):
        settings = active(settings)
        self.text, self.head, self.dim_ = WHITE, ORANGE, dim(RED, 0.6)
        self.up = hex_rgb(settings["colour_up"])
        self.other = hex_rgb(settings["colour_other"])
        self.warn = RED
        self.good = GREEN


def place(box_w, box_h, w, h, align, x_off=0, y_off=0):
    """9 positions like the old RPI2DMD: 0 top-left, 1 left, 2 bottom-left, 3 top-middle,
    4 middle, 5 bottom-middle, 6 top-right, 7 right, 8 bottom-right. Offsets move it."""
    col, row = divmod(int(align) % 9, 3)
    x = [0, (box_w - w) // 2, box_w - w][col]
    y = [0, (box_h - h) // 2, box_h - h][row]
    return x + int(x_off), y + int(y_off)


def fill_through(mask, fill, size, pos):
    """An RGBA layer: the fill image shown through the text mask at pos."""
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    full = Image.new("L", size, 0)
    full.paste(mask, pos)
    if fill.size != size:
        tiled = Image.new("RGB", size)
        for y in range(0, size[1], fill.height):
            for x in range(0, size[0], fill.width):
                tiled.paste(fill, (x, y))
        fill = tiled
    layer.paste(fill, (0, 0))
    layer.putalpha(full)
    return layer


# ---------------- transitions between screens ----------------
TRANSITIONS = ["cut", "wipe-left", "wipe-right", "slide-left", "slide-right", "slide-up",
               "slide-down", "fade", "dissolve", "curtain"]


def blend_transition(kind, a, b, t, seed=1):
    """Frame t (0..1) of the change from image a to image b."""
    if t >= 1 or kind == "cut":
        return b
    if t <= 0:
        return a
    W, H = b.size
    if kind == "fade":
        return Image.blend(a, b, t)
    if kind == "wipe-left":
        out = a.copy()
        x = int(W * t)
        out.paste(b.crop((0, 0, x, H)), (0, 0))
        return out
    if kind == "wipe-right":
        out = a.copy()
        x = int(W * (1 - t))
        out.paste(b.crop((x, 0, W, H)), (x, 0))
        return out
    if kind in ("slide-left", "slide-right", "slide-up", "slide-down"):
        out = Image.new("RGB", (W, H))
        e = 1 - (1 - t) ** 2
        if kind == "slide-left":
            d = int(W * e)
            out.paste(a, (-d, 0)); out.paste(b, (W - d, 0))
        elif kind == "slide-right":
            d = int(W * e)
            out.paste(a, (d, 0)); out.paste(b, (d - W, 0))
        elif kind == "slide-up":
            d = int(H * e)
            out.paste(a, (0, -d)); out.paste(b, (0, H - d))
        else:
            d = int(H * e)
            out.paste(a, (0, d)); out.paste(b, (0, d - H))
        return out
    if kind == "curtain":
        out = a.copy()
        half = int(W / 2 * t)
        out.paste(b.crop((W // 2 - half, 0, W // 2 + half, H)), (W // 2 - half, 0))
        return out
    if kind == "dissolve":
        rnd = random.Random(seed)
        mask = Image.new("L", (W, H), 0)
        mp = mask.load()
        for y in range(H):
            for x in range(W):
                if rnd.random() < t:
                    mp[x, y] = 255
        return Image.composite(b, a, mask)
    return b


def scale_brightness(img, pct):
    if pct >= 100:
        return img
    return Image.eval(img, lambda v: v * pct // 100)


def is_dark(img):
    return not img.getbbox()


def add(a, b):
    return ImageChops.add(a, b)


def sin01(ms, period_ms):
    return 0.5 + 0.5 * math.sin(2 * math.pi * ms / period_ms)
