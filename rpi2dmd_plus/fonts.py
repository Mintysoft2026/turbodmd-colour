"""Fonts: a built-in 5x7 pixel font for info screens, and TrueType fonts for the clock.

Fonts shipped in the repository are all SIL Open Font Licence (see fonts/OFL-*.txt).
Your own fonts (Retro Gaming, Goudy Stout...) are read from the card's fonts folder
and never go into the repository or releases.
"""
import functools
import os

from PIL import Image, ImageDraw, ImageFont

BUILTIN_DIR = os.path.join(os.path.dirname(__file__), "fonts")

# 5x7 glyphs, 5 columns each, bit 0 = top row (classic LCD style, same table the
# Vestaboard emulator uses).
_G = {
    ' ': '0000000000', '!': '00005F0000', '"': '0007000700', '#': '147F147F14', '$': '242A7F2A12',
    '%': '2313086462', '&': '3649562050', "'": '0000030000', '(': '001C224100', ')': '0041221C00',
    '+': '08083E0808', ',': '0050300000', '-': '0808080808', '.': '0060600000', '/': '2010080402',
    '0': '3E5149453E', '1': '00427F4000', '2': '7249494946', '3': '2141494D33', '4': '1814127F10',
    '5': '2745454539', '6': '3C4A494931', '7': '4121110907', '8': '3649494936', '9': '464949291E',
    ':': '0036360000', ';': '0056360000', '=': '1414141414', '?': '0201590906', '@': '3E415D594E',
    'A': '7C1211127C', 'B': '7F49494936', 'C': '3E41414122', 'D': '7F4141413E', 'E': '7F49494941',
    'F': '7F09090901', 'G': '3E41415173', 'H': '7F0808087F', 'I': '00417F4100', 'J': '2040413F01',
    'K': '7F08142241', 'L': '7F40404040', 'M': '7F021C027F', 'N': '7F0408107F', 'O': '3E4141413E',
    'P': '7F09090906', 'Q': '3E4151215E', 'R': '7F09192946', 'S': '2649494932', 'T': '03017F0103',
    'U': '3F4040403F', 'V': '1F2040201F', 'W': '3F4038403F', 'X': '6314081463', 'Y': '0304780403',
    'Z': '6159494D43', '<': '0814224100', '>': '0041221408', '*': '14083E0814', '_': '4040404040',
    '[': '007F414100', ']': '0041417F00', '|': '00007F0000', '\\': '0204081020', '^': '0402010204',
    '~': '0804081008', '£': '487E494142', '°': '0006090600', '♥': '0C1E3C1E0C',
}
GLYPHS = {k: [int(v[i:i + 2], 16) for i in range(0, 10, 2)] for k, v in _G.items()}

_ASCII = {
    '‘': "'", '’': "'", '“': '"', '”': '"', '–': '-', '—': '-',
    '…': '...', ' ': ' ',
}


def plain(text, upper=True):
    """Text the 5x7 font can draw: curly quotes and dashes made plain, upper case."""
    out = []
    for ch in str(text):
        ch = _ASCII.get(ch, ch)
        out.append(ch)
    s = "".join(out)
    return s.upper() if upper else s


def text_width(text, scale=1):
    text = plain(text)
    return max(0, len(text) * 6 * scale - scale)


def draw_text(img, text, x, y, colour, scale=1, align=0, width=None):
    """Draw with the 5x7 font. align 0 = left at x, 1 = centred, 2 = right edge.
    For align 1 and 2, width (default the image width) is the box measured from x."""
    text = plain(text)
    if width is None:
        width = img.width - x
    w = text_width(text, scale)
    if align == 1:
        x = x + (width - w) // 2
    elif align == 2:
        x = x + width - w
    px = img.load()
    W, H = img.size
    cx = x
    for ch in text:
        g = GLYPHS.get(ch, GLYPHS['?'])
        for col in range(5):
            bits = g[col]
            for row in range(7):
                if bits >> row & 1:
                    for dx in range(scale):
                        for dy in range(scale):
                            xx, yy = cx + col * scale + dx, y + row * scale + dy
                            if 0 <= xx < W and 0 <= yy < H:
                                px[xx, yy] = colour
        cx += 6 * scale
    return w


def font_dirs(media_dir):
    return [os.path.join(media_dir, "fonts"), BUILTIN_DIR]


def list_fonts(media_dir):
    """Every TrueType/OpenType font: built-in ones first ("builtin:name"), then the card's."""
    out = []
    for f in sorted(os.listdir(BUILTIN_DIR)):
        if f.lower().endswith((".ttf", ".otf")):
            out.append("builtin:" + f)
    root = os.path.join(media_dir, "fonts")
    for dirpath, _dirs, files in os.walk(root):
        for f in sorted(files):
            if f.lower().endswith((".ttf", ".otf")):
                out.append(os.path.relpath(os.path.join(dirpath, f), root).replace(os.sep, "/"))
    return out


def font_path(name, media_dir):
    if name.startswith("builtin:"):
        return os.path.join(BUILTIN_DIR, os.path.basename(name[8:]))
    p = os.path.normpath(os.path.join(media_dir, "fonts", name))
    if not p.startswith(os.path.normpath(os.path.join(media_dir, "fonts"))):
        return None
    return p


@functools.lru_cache(maxsize=32)
def _load(path, size):
    return ImageFont.truetype(path, size)


def truetype(name, size, media_dir):
    p = font_path(name, media_dir)
    try:
        if p and os.path.exists(p):
            return _load(p, int(size))
    except OSError:
        pass
    return _load(os.path.join(BUILTIN_DIR, "PressStart2P-Regular.ttf"), max(8, int(size)))


def text_mask(text, font, smooth=False):
    """Render text to an 'L' mask cropped to the ink. smooth=False gives crisp pixels."""
    bbox = font.getbbox(text)
    w, h = max(1, bbox[2] - bbox[0]), max(1, bbox[3] - bbox[1])
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    if not smooth:
        d.fontmode = "1"
    d.text((-bbox[0], -bbox[1]), text, font=font, fill=255)
    return m
