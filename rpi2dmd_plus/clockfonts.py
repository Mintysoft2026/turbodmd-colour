"""The ready-drawn clock styles Run and Bold: every digit was drawn light by light at the
size it is shown, the way the original Run-DMD clock did it. Each style holds the digits
and the colon at one height, and a smaller A, P and M for 12 hour clocks."""
import functools
import os

from PIL import Image

from . import gfx

DIR = os.path.join(os.path.dirname(__file__), "clockfonts")
STYLES = [("run18", "Run 18"), ("run15", "Run 15"), ("bold18", "Bold 18"), ("bold15", "Bold 15")]
FILES = {"run18": "Run-18.txt", "run15": "Run-15.txt", "bold18": "Bold-18.txt", "bold15": "Bold-15.txt"}
DEFAULT = "run18"
GAP = 2                               # dark columns between two characters


@functools.lru_cache(maxsize=8)
def glyphs(style):
    """{character: rows of '#' and '.'} for one style."""
    out, cur = {}, None
    with open(os.path.join(DIR, FILES[style]), encoding="ascii") as f:
        for line in f.read().splitlines():
            if line.startswith("CHAR "):
                cur = out.setdefault(line.split()[1], [])
            elif not line.strip():
                cur = None
            elif cur is not None:
                cur.append(line)
    return out


def is_style(name):
    return name in FILES


def mask(style, text):
    """The text as an 'L' mask. Characters the style has no drawing for are left out;
    a space keeps the place of a colon, so a blinking colon does not move the digits."""
    g = glyphs(style if style in FILES else DEFAULT)
    parts = []
    for ch in str(text).upper():
        if ch == " ":
            parts.append(["." * len(g[":"][0])] * len(g[":"]))
        elif ch in g:
            parts.append(g[ch])
    if not parts:
        return Image.new("L", (1, 1), 0)
    h = max(len(p) for p in parts)
    w = sum(len(p[0]) for p in parts) + GAP * (len(parts) - 1)
    m = Image.new("L", (w, h), 0)
    px = m.load()
    x = 0
    for p in parts:
        top = h - len(p)              # the small letters sit on the same bottom line
        for j, row in enumerate(p):
            for i, c in enumerate(row):
                if c == "#":
                    px[x + i, top + j] = 255
        x += len(p[0]) + GAP
    return m


# ---------------- 2.5.0: the Clock page ----------------
# One list of fonts and, for each, the sizes it is drawn cleanly at. Run and Bold are the
# ready-drawn styles above. The three fonts that come with the board are made for a grid of
# lights, so they are offered only at the sizes that land on it and are never smoothed.
# A font the owner added is offered at a range of sizes and is always smoothed.
FAMILIES = [("run", "Run", (15, 18)), ("bold", "Bold", (15, 18))]
BUILTIN_SIZES = {"builtin:PressStart2P-Regular.ttf": (8, 16, 24), "builtin:Silkscreen-Regular.ttf": (8, 16, 24),
                 "builtin:VT323-Regular.ttf": (16, 32)}
CARD_SIZES = (12, 14, 16, 18, 20, 24)
SECONDS = (10, 20, 30, 40, 50, 60)

RED, GREEN, WHITE = (255, 0, 0), (0, 220, 40), (255, 255, 255)
# key, name, colour stops, and how they run: "" one colour, "up" bottom to top, "across" moving left to right
COLOURS = [
    ("red", "Red", [RED], ""), ("green", "Green", [GREEN], ""), ("white", "White", [WHITE], ""),
    ("fire", "Fire", [(160, 0, 0), (255, 60, 0), (255, 208, 0)], "up"),
    ("rainbow", "Rainbow", [], "across"),
    ("ice", "Ice", [(0, 80, 255), (0, 208, 255), (255, 255, 255)], "up"),
]
COLOUR_KEYS = [c[0] for c in COLOURS]


def known(colour):
    """True for one of the colours in the list, or one picked behind "Custom…"."""
    return colour in COLOUR_KEYS or gfx.custom(colour)


def colour_name(colour):
    return "Custom…" if gfx.custom(colour) else {c[0]: c[1] for c in COLOURS}.get(colour, "Red")


def sizes_for(font):
    """The sizes offered for a font: "run", "bold", a built-in font or one on the card."""
    for k, _n, sizes in FAMILIES:
        if font == k:
            return sizes
    return BUILTIN_SIZES.get(font, CARD_SIZES)


def nearest_size(font, size):
    try:
        size = int(float(size))
    except (TypeError, ValueError):
        size = 18
    return min(sizes_for(font), key=lambda v: (abs(v - size), v))


def picked(settings):
    """(font, size) as the Clock page shows them, from the stored clock_style / clock_font / clock_size."""
    st = settings["clock_style"]
    if is_style(st):
        return st[:-2], int(st[-2:])
    return settings["clock_font"], nearest_size(settings["clock_font"], settings["clock_size"])


def store(font, size):
    """The settings for a font and size picked on the Clock page."""
    size = nearest_size(font, size)
    if font in ("run", "bold"):
        return {"clock_style": "%s%d" % (font, size)}
    return {"clock_style": "own", "clock_font": font, "clock_size": size}


def time_text(h24, now=None):
    import time
    t = time.localtime(now)
    if h24:
        return "%02d:%02d" % (t.tm_hour, t.tm_min)
    return "%d:%02d%s" % (t.tm_hour % 12 or 12, t.tm_min, "AM" if t.tm_hour < 12 else "PM")


def text_mask(text, font, size, media_dir, max_w):
    """The time as a mask in the picked font. If it is too wide for the panel at that size
    (12:00 PM in a wide font), the next size down that fits is used instead."""
    if font in ("run", "bold"):
        return mask("%s%d" % (font, nearest_size(font, size)), text)
    from . import fonts
    if not font.startswith("builtin:"):
        text = text.replace("AM", " AM").replace("PM", " PM")
    sizes = [v for v in sizes_for(font) if v <= nearest_size(font, size)]
    m = None
    for v in sorted(sizes, reverse=True) + [8]:
        m = fonts.text_mask(text, fonts.truetype(font, v, media_dir), smooth=not font.startswith("builtin:"))
        if m.width <= max_w:
            break
    return m


def fill(colour, size, ms=0):
    """The clock colour as a picture the size of the digits."""
    if gfx.custom(colour):
        return Image.new("RGB", size, gfx.visible(gfx.hex_rgb(colour)))
    for k, _n, stops, how in COLOURS:
        if k == colour:
            if how == "across":
                return gfx.rainbow(size, ms)
            if how == "up":
                return gfx.gradient(size, list(reversed(stops)), vertical=True)
            return Image.new("RGB", size, stops[0])
    return Image.new("RGB", size, RED)


def moving(colour):
    """True for the one colour that changes by itself."""
    return any(k == colour and how == "across" for k, _n, _stops, how in COLOURS)


def swatch(colour):
    """A CSS background that shows the colour in a drop-down."""
    if gfx.custom(colour):
        return colour
    for k, _n, stops, how in COLOURS:
        if k == colour:
            if how == "across":
                return "linear-gradient(90deg,#f00,#fd0,#0d2,#0bf,#90d)"
            if how == "up":
                return "linear-gradient(0deg,%s)" % ",".join("#%02x%02x%02x" % c for c in stops)
            return "#%02x%02x%02x" % stops[0]
    return "#f00"


def face(panel, h24, colour, font, size, media_dir, now=None, ms=0):
    """The clock as the panel shows it: the time in the middle, in its colour, on black."""
    m = text_mask(time_text(h24, now), font, size, media_dir, panel[0])
    img = Image.new("RGB", panel)
    pos = ((panel[0] - m.width) // 2, (panel[1] - m.height) // 2)
    img.paste(fill(colour if known(colour) else "red", m.size, ms), pos, m)
    return img
