"""Vestaboard Note: character codes, drawing, flap animation and the transition strategies.

Follows Paul's "Mintyboard display spec" (one Vestaboard Note contract for all boards,
12 Dec 2026) with vesta_emu.py as the reference: 3 rows x 15 tiles, codes 0-71.
"""
import random

from PIL import Image, ImageDraw

from .fonts import GLYPHS

ROWS, COLS = 3, 15

# Vestaboard character codes -> glyph
CODE_CHAR = {0: ' '}
CODE_CHAR.update({i: chr(64 + i) for i in range(1, 27)})
CODE_CHAR.update({27 + i: str(i + 1) for i in range(9)})
CODE_CHAR.update({36: '0', 37: '!', 38: '@', 39: '#', 40: '$', 41: '(', 42: ')', 44: '-', 46: '+',
                  47: '&', 48: '=', 49: ';', 50: ':', 52: "'", 53: '"', 54: '%', 55: ',', 56: '.',
                  59: '/', 60: '?', 62: '♥'})
CHAR_CODE = {v: k for k, v in CODE_CHAR.items() if k}
CHAR_CODE['0'] = 36
# Colour tiles 63-71 in full colour (spec: red, orange, yellow, green, blue, violet, white)
CHIP = {63: (255, 0, 0), 64: (255, 110, 0), 65: (255, 200, 0), 66: (0, 200, 40), 67: (0, 90, 255),
        68: (150, 0, 220), 69: (255, 255, 255), 70: (0, 0, 0), 71: (255, 255, 255)}

# Order of the flaps on the drum: a tile can only flip forwards through this list.
DRUM = [c for c in range(71) if c not in (43, 45, 51, 57, 58, 61)]

# The six real Vestaboard strategies, then extras only the emulators offer.
STRATEGIES = {
    'column': lambda r, c: c,
    'reverse-column': lambda r, c: COLS - 1 - c,
    'edges-to-center': lambda r, c: min(c, COLS - 1 - c),
    'row': lambda r, c: r,
    'diagonal': lambda r, c: r + c,
    'random': None,
    'center-to-edges': lambda r, c: COLS // 2 - min(c, COLS - 1 - c),
    'reverse-row': lambda r, c: ROWS - 1 - r,
    'reverse-diagonal': lambda r, c: (ROWS - 1 - r) + (COLS - 1 - c),
    'typewriter': lambda r, c: r * COLS + c,
    'rain': None,
    'sync-arrival': None,
}


# The Vestaboard's own six, in the order the Send a message page lists them.
STANDARD = ("column", "reverse-column", "edges-to-center", "row", "diagonal", "random")
STANDARD_NAMES = {"column": "Column", "reverse-column": "Reverse column", "edges-to-center": "Edges to centre",
                  "row": "Row", "diagonal": "Diagonal", "random": "Random"}
TEXT_RGB = (255, 240, 200)          # the near white of every message on the grid


def fits(text):
    """True if the text goes on the 3 x 15 grid whole, wrapped the way text_to_board wraps it."""
    return _line_count(text) <= ROWS


def _line_count(text):
    lines = []
    for para in str(text).replace("|", "\n").split("\n"):
        cur = ""
        for word in para.split():
            while len(word) > COLS:
                if cur:
                    lines.append(cur); cur = ""
                lines.append(word[:COLS]); word = word[COLS:]
            if cur and len(cur) + 1 + len(word) > COLS:
                lines.append(cur); cur = ""
            cur = (cur + " " + word) if cur else word
        lines.append(cur)
    while lines and not lines[-1]:
        lines.pop()
    return len(lines)


def blank():
    return [[0] * COLS for _ in range(ROWS)]


def valid(b):
    """Exactly 3 rows of 15 whole numbers 0-71 (true/false are not numbers)."""
    return (isinstance(b, list) and len(b) == ROWS and
            all(isinstance(r, list) and len(r) == COLS and
                all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 71 for x in r)
                for r in b))


def char_code(ch):
    ch = ch.upper()
    if ch == '♥' or ch == '❤':
        return 62
    return CHAR_CODE.get(ch, 0)


def text_to_board(text):
    """Text -> 3 x 15 codes: word wrap, '|' or a new line starts a line, each line centred."""
    out = blank()
    lines, line, word = [], "", ""

    def flush():
        nonlocal line, word
        if not word:
            return
        while len(word) > COLS:                 # a very long word: break it
            if line:
                lines.append(line); line = ""
            lines.append(word[:COLS]); word = word[COLS:]
        if line and len(line) + 1 + len(word) > COLS:
            lines.append(line); line = ""
        line = (line + " " + word) if line else word
        word = ""

    for ch in str(text) + "\n":
        if ch in "\n|":
            flush(); lines.append(line); line = ""
        elif ch == " ":
            flush()
        elif ch != "\r":
            word += ch
    while lines and not lines[-1]:
        lines.pop()
    n = min(len(lines), ROWS)
    top = (ROWS - n) // 2
    for r in range(n):
        L = lines[r][:COLS]
        left = (COLS - len(L)) // 2
        for c, ch in enumerate(L):
            out[top + r][left + c] = char_code(ch)
    return out


def board_text(board):
    """Board as plain text, lines joined with ' / ' (for Home Assistant and the web page)."""
    out = []
    for row in board:
        s = "".join(CODE_CHAR.get(k, '#' if k >= 63 else ' ') for k in row).strip()
        if s:
            out.append(s)
    return " / ".join(out)


def render(board, size, text_rgb=(255, 240, 200), tile_grey=22, hinge=False, seams=None):
    """Draw the Note: 15 x 3 tiles centred on the panel. 128x32 gives 8x10 px tiles."""
    W, H = size
    img = Image.new('RGB', (W, H))
    d = ImageDraw.Draw(img)
    cw, ch = W // COLS, H // ROWS
    ox, oy = (W - cw * COLS) // 2, (H - ch * ROWS) // 2
    s = max(1, min((cw - 1) // 6, (ch - 1) // 8))
    gw, gh = 5 * s, 7 * s
    tile = (tile_grey,) * 3
    px = img.load()
    for r in range(ROWS):
        for c in range(COLS):
            code = board[r][c] if r < len(board) and c < len(board[r]) else 0
            x0, y0 = ox + c * cw, oy + r * ch
            th = ch - 1
            split = y0 + th // 2
            seam = hinge or (seams and seams[r][c])
            if code in CHIP:
                d.rectangle([x0, y0, x0 + cw - 2, y0 + th - 1], fill=CHIP[code])
                if seam:
                    d.line([x0, split, x0 + cw - 2, split], fill=(0, 0, 0))
                continue
            if tile_grey:
                d.rectangle([x0, y0, x0 + cw - 2, y0 + th - 1], fill=tile)
            if seam:
                d.line([x0, split, x0 + cw - 2, split], fill=(0, 0, 0))
            g = GLYPHS.get(CODE_CHAR.get(code, ' '), GLYPHS[' '])
            gx, gy = x0 + (cw - 1 - gw) // 2, y0 + (ch - 1 - gh) // 2
            for col in range(5):
                bits = g[col]
                for row in range(7):
                    if bits >> row & 1:
                        for dx in range(s):
                            for dy in range(s):
                                px[gx + col * s + dx, gy + row * s + dy] = text_rgb
    return img


def flap_frames(old, new, flap_ms=96, strategy=None, step_ms=0, step_size=1, max_steps=0):
    """Boards to show, one per flap_ms, so every tile flips forward through the drum from
    its old character to its new one, like a real split-flap. With a strategy, tiles start
    one group after another, step_ms apart. max_steps > 0 skips ahead to keep it brisk."""
    n = len(DRUM)
    pos = {c: i for i, c in enumerate(DRUM)}
    start = [[pos.get(old[r][c], 0) for c in range(COLS)] for r in range(ROWS)]
    steps = [[(pos.get(new[r][c], pos[69]) - start[r][c]) % n for c in range(COLS)] for r in range(ROWS)]
    if max_steps and max_steps > 0:
        for r in range(ROWS):
            for c in range(COLS):
                if steps[r][c] > max_steps:
                    start[r][c] = (start[r][c] + steps[r][c] - max_steps) % n
                    steps[r][c] = max_steps
    group = [[0] * COLS for _ in range(ROWS)]
    if strategy == 'random':
        cells = [(r, c) for r in range(ROWS) for c in range(COLS)]
        random.shuffle(cells)
        for i, (r, c) in enumerate(cells):
            group[r][c] = i
    elif strategy == 'rain':
        starts = [random.randint(0, COLS) for _ in range(COLS)]
        group = [[starts[c] for c in range(COLS)] for r in range(ROWS)]
    elif STRATEGIES.get(strategy):
        group = [[STRATEGIES[strategy](r, c) for c in range(COLS)] for r in range(ROWS)]
    interval = (step_ms or flap_ms * 2) if strategy else 0
    size = max(1, int(step_size or 1))
    delay = [[int(round((group[r][c] // size) * interval / max(1, flap_ms))) for c in range(COLS)] for r in range(ROWS)]
    if strategy == 'sync-arrival':
        longest = max(max(row) for row in steps)
        delay = [[longest - steps[r][c] for c in range(COLS)] for r in range(ROWS)]
    total = max(delay[r][c] + steps[r][c] for r in range(ROWS) for c in range(COLS))
    frames = []
    for k in range(1, total + 1):
        frames.append([[DRUM[(start[r][c] + min(max(k - delay[r][c], 0), steps[r][c])) % n]
                        for c in range(COLS)] for r in range(ROWS)])
    if frames:
        frames[-1] = [list(r) for r in new]
    return frames


def reveal_frames(old, new, strategy, step_ms=60, step_size=1):
    """No flaps: tiles change straight to the new character, group by group (Runboard style).
    Returns (frames, ms per frame)."""
    group = [[0] * COLS for _ in range(ROWS)]
    if strategy == 'random' or strategy not in STRATEGIES or STRATEGIES[strategy] is None:
        cells = [(r, c) for r in range(ROWS) for c in range(COLS)]
        random.shuffle(cells)
        for i, (r, c) in enumerate(cells):
            group[r][c] = i
    else:
        group = [[STRATEGIES[strategy](r, c) for c in range(COLS)] for r in range(ROWS)]
    ng = max(max(row) for row in group) + 1
    size = max(1, int(step_size or 1))
    frames, shown = [], [list(r) for r in old]
    for g in range(0, ng, size):
        for r in range(ROWS):
            for c in range(COLS):
                if group[r][c] < g + size:
                    shown[r][c] = new[r][c]
        frames.append([list(r) for r in shown])
    return frames, max(40, int(step_ms or 60))
