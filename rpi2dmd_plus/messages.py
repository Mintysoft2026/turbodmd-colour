"""Messages typed on the web page (2.3.0): ordinary text in a chosen font, size and colour.
A message that fits is shown still, on as many lines as it needs; one that does not fit
scrolls along a single line. Up to five messages can wait to be shown later."""
import json
import os
import threading
import time
import uuid

from PIL import Image

from . import fonts
from .fonts import draw_text, text_width
from .screens import Screen

FONTS = [("classic", "Classic"), ("arcade", "Arcade"), ("silkscreen", "Silkscreen"), ("terminal", "Terminal")]
SIZES = [("small", "Small"), ("medium", "Medium"), ("large", "Large")]
COLOURS = [("white", "White", (255, 255, 255)), ("red", "Red", (255, 0, 0)),
           ("green", "Green", (0, 220, 40)), ("purple", "Purple", (170, 60, 255))]
_TTF = {"arcade": ("builtin:PressStart2P-Regular.ttf", {"small": 8, "medium": 16, "large": 24}),
        "silkscreen": ("builtin:Silkscreen-Regular.ttf", {"small": 8, "medium": 16, "large": 24}),
        "terminal": ("builtin:VT323-Regular.ttf", {"small": 16, "medium": 24, "large": 32})}
_SCALE = {"small": 1, "medium": 2, "large": 3}
MAX_WAITING = 5
MAX_TEXT = 255
SCROLL_PX_S = 60


def colour_rgb(key):
    for k, _n, rgb in COLOURS:
        if k == key:
            return rgb
    return COLOURS[0][2]


def card_fonts(media_dir):
    """The fonts in the card's fonts folder: [(name as stored, name as shown)]."""
    if not media_dir:
        return []
    return [(f, os.path.basename(f).rsplit(".", 1)[0]) for f in fonts.list_fonts(media_dir) if not f.startswith("builtin:")]


def font_choices(media_dir):
    """Every font a message can use, in one list: the four that come with the board, then the card's."""
    return FONTS + card_fonts(media_dir)


def clean(font, size, colour, media_dir=None):
    """Choices from a form, made safe."""
    font = font if font in dict(font_choices(media_dir)) else "arcade"
    size = size if size in dict(SIZES) else "medium"
    colour = colour if colour in [c[0] for c in COLOURS] else "white"
    return font, size, colour


class _Face:
    """One font at one size: how wide a piece of text is, and its picture."""

    def __init__(self, font, size, media_dir):
        self.classic = font == "classic"
        if self.classic:
            self.scale = _SCALE[size]
            self.line_h = 7 * self.scale
            self.gap = self.scale
        else:
            name, px = _TTF.get(font) or (font, {"small": 8, "medium": 16, "large": 24})     # a font from the card
            self.font = fonts.truetype(name, px[size], media_dir)
            b = self.font.getbbox("Ag")
            self.top, self.line_h = b[1], b[3] - b[1]
            self.gap = 1 if px[size] <= 16 else 2

    def prepare(self, text):
        return fonts.plain(text, upper=self.classic)

    def width(self, text):
        return text_width(text, self.scale) if self.classic else int(self.font.getlength(text))

    def mask(self, text):
        """An 'L' picture of one line, line_h high."""
        w = max(1, self.width(text))
        if self.classic:
            rgb = Image.new("RGB", (w, self.line_h))
            draw_text(rgb, text, 0, 0, (255, 255, 255), self.scale)
            return rgb.convert("L")
        m = Image.new("L", (w + 2, self.line_h), 0)
        from PIL import ImageDraw
        d = ImageDraw.Draw(m)
        d.fontmode = "1"
        d.text((0, -self.top), text, font=self.font, fill=255)
        return m


def _wrap(text, face, width):
    """Lines that fit the width, or None when a single word is too wide."""
    lines = []
    for para in text.replace("|", "\n").split("\n"):
        cur = ""
        for word in para.split():
            t = (cur + " " + word).strip()
            if face.width(t) <= width:
                cur = t
                continue
            if face.width(word) > width:
                return None
            if cur:
                lines.append(cur)
            cur = word
        if cur:
            lines.append(cur)
    return lines or None


def layout(text, font, size, panel, media_dir):
    """('still', mask the size of the panel) or ('scroll', one long line as a mask)."""
    W, H = panel
    face = _Face(font, size, media_dir)
    text = face.prepare(str(text))[:MAX_TEXT]
    lines = _wrap(text, face, W)
    if lines:
        total = face.line_h * len(lines) + face.gap * (len(lines) - 1)
        if total <= H:
            m = Image.new("L", (W, H), 0)
            y = (H - total) // 2
            for ln in lines:
                lm = face.mask(ln)
                m.paste(lm, ((W - face.width(ln)) // 2, y))
                y += face.line_h + face.gap
            return "still", m
    line = " ".join(text.replace("|", " ").split()) or " "
    lm = face.mask(line)
    strip = Image.new("L", (lm.width, H), 0)
    strip.paste(lm, (0, max(0, (H - face.line_h) // 2)))
    return "scroll", strip


class MessageScreen(Screen):
    name = "message"

    def __init__(self, app, text, font="arcade", size="medium", colour="white"):
        super().__init__(app)
        self.font, self.msize, self.colour = clean(font, size, colour, app.media_dir)
        self.text = str(text)
        self.rgb = colour_rgb(self.colour)
        self.kind, self.mask = layout(self.text, self.font, self.msize, self.size, app.media_dir)
        self.pass_ms = int((self.W + self.mask.width) / float(SCROLL_PX_S) * 1000) if self.kind == "scroll" else 0

    def frame(self, ms):
        img = self.blank()
        fill = Image.new("RGB", self.size, self.rgb)
        if self.kind == "still":
            img.paste(fill, (0, 0), self.mask)
            return img
        x = self.W - int((ms % self.pass_ms) * SCROLL_PX_S / 1000)
        m = Image.new("L", self.size, 0)
        m.paste(self.mask, (x, 0))
        img.paste(fill, (0, 0), m)
        return img


def preview(text, font, size, colour, panel, media_dir):
    """A picture for the web page: the panel itself for a still message, the whole line for one that scrolls."""
    font, size, colour = clean(font, size, colour, media_dir)
    kind, m = layout(text, font, size, panel, media_dir)
    img = Image.new("RGB", m.size)
    img.paste(Image.new("RGB", m.size, colour_rgb(colour)), (0, 0), m)
    return kind, img


class Recent:
    """The last five messages sent from the web page, newest first, each with its look. Kept in a file."""

    KEEP = 5

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self.items = []
        try:
            with open(path) as f:
                data = json.load(f)
            if isinstance(data, list):
                self.items = [d for d in data if isinstance(d, dict) and isinstance(d.get("text"), str) and d["text"]][:self.KEEP]
        except (OSError, ValueError):
            pass

    def _save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.items, f)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def list(self):
        with self._lock:
            return [dict(i) for i in self.items]

    def add(self, item):
        """The same words again move to the top, with the look they have now."""
        with self._lock:
            self.items = ([dict(item)] + [i for i in self.items if i["text"] != item["text"]])[:self.KEEP]
            self._save()

    def clear(self):
        with self._lock:
            self.items = []
            self._save()


class Scheduler:
    """Messages waiting to be shown. Kept in a file, so they survive a restart."""

    def __init__(self, app, path):
        self.app, self.path = app, path
        self._lock = threading.Lock()
        self.items = []
        try:
            with open(path) as f:
                data = json.load(f)
            if isinstance(data, list):
                self.items = [d for d in data if isinstance(d, dict) and "at" in d and "text" in d][:MAX_WAITING]
        except (OSError, ValueError):
            pass

    def _save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.items, f)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def list(self):
        with self._lock:
            return sorted((dict(i) for i in self.items), key=lambda i: i["at"])

    def get(self, ident):
        with self._lock:
            for i in self.items:
                if i.get("id") == ident:
                    return dict(i)
        return None

    def add(self, text, font, size, colour, hold_s, at, replace=None, extra=None):
        """False when five are already waiting. extra: for a message sent as a Vestaboard,
        {"as": "vesta", "flap": yes or no, "strategy": its transition}."""
        font, size, colour = clean(font, size, colour, self.app.media_dir)
        with self._lock:
            if replace:
                self.items = [i for i in self.items if i.get("id") != replace]
            if len(self.items) >= MAX_WAITING:
                return False
            self.items.append({"id": uuid.uuid4().hex[:10], "text": str(text)[:MAX_TEXT], "font": font, "size": size,
                               "colour": colour, "hold_s": int(hold_s), "at": float(at), **(extra or {})})
            self._save()
        return True

    def bring_back(self, item):
        """Undo: a message that was just removed, unless five others are waiting by now."""
        with self._lock:
            if len(self.items) < MAX_WAITING and all(i.get("id") != item["id"] for i in self.items):
                self.items.append(item)
                self._save()

    def cancel(self, ident):
        with self._lock:
            n = len(self.items)
            self.items = [i for i in self.items if i.get("id") != ident]
            if len(self.items) != n:
                self._save()

    def service(self, now=None):
        """Show the messages whose time has come (the latest wins if two are due together)."""
        now = time.time() if now is None else now
        with self._lock:
            due = sorted((i for i in self.items if i["at"] <= now), key=lambda i: i["at"])
            if not due:
                return
            self.items = [i for i in self.items if i["at"] > now]
            self._save()
        i = due[-1]
        if i.get("as") == "vesta":
            self.app.show_vesta_message(i["text"], i.get("flap", True), i.get("strategy", ""), i["hold_s"], "schedule")
            return
        self.app.show_web_message(i["text"], i["font"], i["size"], i["colour"], i["hold_s"], "schedule")
