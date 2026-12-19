"""The ready-drawn clock styles Run and Bold: every digit was drawn light by light at the
size it is shown, the way the original Run-DMD clock did it. Each style holds the digits
and the colon at one height, and a smaller A, P and M for 12 hour clocks."""
import functools
import os

from PIL import Image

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
