"""Pictures on the card: the GIF library (one folder per category), font patterns and backgrounds.

The media folder has the same layout as the old RPI2DMD data partition, so the old
partition can be used as it is:
    gif/<Category>/*.gif      animations
    fonts/                    TrueType fonts, Pattern*.png/gif fills, Background_*.gif
    Config/config.txt         old RPI2DMD settings (imported once)
"""
import collections
import fnmatch
import os
import random
import threading
import time

from PIL import Image, ImageSequence

IMG_EXT = (".gif", ".png", ".jpg", ".jpeg", ".bmp", ".webp")
CACHE_BYTES = 16 * 1024 * 1024    # pictures kept ready to show again


class Frames:
    """A decoded picture: a list of RGB frames sized for the panel and their times in ms."""

    def __init__(self, frames, durations):
        self.frames = frames or [Image.new("RGB", (1, 1))]
        self.durations = durations or [100]
        self.total = max(1, sum(self.durations))
        self.bytes = sum(f.width * f.height * 4 for f in self.frames)     # Pillow keeps 4 bytes a dot

    @property
    def animated(self):
        return len(self.frames) > 1

    def at(self, ms):
        """Frame showing ms after the start (loops)."""
        if not self.animated:
            return self.frames[0]
        t = ms % self.total
        for f, d in zip(self.frames, self.durations):
            if t < d:
                return f
            t -= d
        return self.frames[-1]


def decode(path, size, fit="fit", max_frames=2000, rest=None):
    """Read a still or animated picture. fit: 'fit' (letterbox), 'fill' (crop), 'tile', 'none'.
    rest(seconds) is called after each frame with the time it took."""
    W, H = size
    out, durs = [], []
    with Image.open(path) as im:
        t0 = time.monotonic()
        for i, fr in enumerate(ImageSequence.Iterator(im)):
            if i >= max_frames:
                break
            d = fr.info.get("duration", im.info.get("duration", 100)) or 100
            rgb = fr.convert("RGBA")
            out.append(_fit(rgb, W, H, fit))
            durs.append(max(20, int(d)))
            if rest:
                rest(time.monotonic() - t0)
                t0 = time.monotonic()
    return Frames(out, durs)


def _fit(img, W, H, fit):
    canvas = Image.new("RGB", (W, H))
    if fit == "tile":
        for y in range(0, H, img.height):
            for x in range(0, W, img.width):
                canvas.paste(img, (x, y), img)
        return canvas
    if fit == "none" or img.size == (W, H):
        canvas.paste(img, ((W - img.width) // 2, (H - img.height) // 2), img)
        return canvas
    if fit == "fill":
        s = max(W / img.width, H / img.height)
    else:
        s = min(W / img.width, H / img.height)
    nw, nh = max(1, round(img.width * s)), max(1, round(img.height * s))
    r = img.resize((nw, nh), Image.NEAREST if s >= 1 else Image.BOX)
    canvas.paste(r, ((W - nw) // 2, (H - nh) // 2), r)
    return canvas


class _Job:
    """One picture being read. Whoever needs it meanwhile waits for it instead of reading it again."""

    def __init__(self):
        self.done = threading.Event()
        self.hurry = threading.Event()      # somebody is waiting: no more rests
        self.result = None


class Library:
    """Finds and caches the card's pictures."""

    def __init__(self, media_dir, log=None):
        self.dir = media_dir
        self.log = log
        self._lock = threading.Lock()
        self._cache = collections.OrderedDict()
        self._jobs = {}            # key -> _Job
        self._bad = set()          # couldn't be read in advance; already in the log
        self._next = None          # the key prepared for the display: never dropped to make room
        self._wanted = None        # what prepare() was last asked for
        self._preparing = False
        self.categories = {}       # name -> [paths]
        self.scan()

    # ---- GIF library ----
    def scan(self):
        cats = {}
        root = os.path.join(self.dir, "gif")
        try:
            for name in sorted(os.listdir(root), key=str.lower):
                p = os.path.join(root, name)
                if os.path.isdir(p):
                    files = []
                    for dirpath, _d, fs in os.walk(p):
                        files += [os.path.join(dirpath, f) for f in fs if f.lower().endswith(".gif")]
                    cats[name] = sorted(files)
            loose = [os.path.join(root, f) for f in os.listdir(root) if f.lower().endswith(".gif")]
            if loose:
                cats.setdefault("(no folder)", sorted(loose))
        except OSError:
            pass
        self.categories = cats
        return cats

    @property
    def total(self):
        return sum(len(v) for v in self.categories.values())

    def pool(self, chosen, off=()):
        """GIFs to play: the chosen categories, or every GIF when none are chosen (old RPI2DMD rule),
        leaving out the folders turned off under Installed animations."""
        chosen = [c for c in (chosen or []) if self.categories.get(c)]
        if not chosen:
            chosen = list(self.categories)
        chosen = [c for c in chosen if c not in set(off or ())]
        files = []
        for c in chosen:
            files += self.categories.get(c, [])
        return files

    def find(self, name):
        """A GIF by name ("MEDIEVAL_MADNESS_012", with or without .gif, any case) or number (1-based)."""
        allf = [f for c in sorted(self.categories) for f in self.categories[c]]
        name = str(name).strip()
        if name.isdigit():
            i = int(name)
            return allf[i - 1] if 1 <= i <= len(allf) else None
        want = name.lower()
        if not want.endswith(".gif"):
            want += ".gif"
        for f in allf:
            if os.path.basename(f).lower() == want:
                return f
        for f in allf:                      # then a part of the name
            if want[:-4] in os.path.basename(f).lower():
                return f
        return None

    def names(self, off=()):
        off = set(off or ())
        return [os.path.basename(f)[:-4] for c in sorted(self.categories) if c not in off for f in self.categories[c]]

    # ---- patterns and backgrounds (in fonts/) ----
    def _fonts_files(self, pattern):
        root = os.path.join(self.dir, "fonts")
        out = []
        for dirpath, _d, fs in os.walk(root):
            for f in fs:
                if f.lower().endswith(IMG_EXT) and fnmatch.fnmatch(f.lower(), pattern):
                    out.append(os.path.relpath(os.path.join(dirpath, f), root).replace(os.sep, "/"))
        return sorted(out, key=str.lower)

    def patterns(self):
        return self._fonts_files("pattern*")

    def backgrounds(self):
        return self._fonts_files("background_*")

    def resolve(self, name, kind="pattern"):
        """A pattern/background name, a wildcard (Pattern_COLOR_*) or Random -> a file path, or None."""
        if not name or name in ("None", "none"):
            return None
        root = os.path.join(self.dir, "fonts")
        if name in ("Random", "random"):
            choices = self.backgrounds() if kind == "background" else self.patterns()
            return os.path.join(root, random.choice(choices)) if choices else None
        if any(ch in name for ch in "*?["):
            choices = [p for p in (self.patterns() + self.backgrounds())
                       if fnmatch.fnmatch(p.lower(), name.lower()) or fnmatch.fnmatch(os.path.basename(p).lower(), name.lower())]
            return os.path.join(root, random.choice(choices)) if choices else None
        p = os.path.normpath(os.path.join(root, name))
        if not p.startswith(os.path.normpath(root)):
            return None
        if os.path.exists(p):
            return p
        # the old card's names were case-insensitive (FAT): find it anyway
        for q in self.patterns() + self.backgrounds():
            if q.lower() == name.lower() or os.path.basename(q).lower() == name.lower():
                return os.path.join(root, q)
        return None

    # ---- decoding with a small cache ----
    def load(self, path, size, fit="fit"):
        return self._load(path, size, fit)[1]

    def _load(self, path, size, fit, ahead=False):
        """(key, Frames or None). ahead: read gently, so the picture on the panel keeps moving."""
        try:
            st = os.stat(path)
            key = (path, tuple(size), fit, st.st_mtime_ns, st.st_size)     # a replaced file is read again
        except OSError as e:
            if not ahead:
                self._cannot(path, e)
            return None, None
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return key, self._cache[key]
            if key in self._bad:
                if not ahead:
                    self._bad.discard(key)
                return key, None
            job = self._jobs.get(key)
            mine = job is None
            if mine:
                job = self._jobs[key] = _Job()
        if not mine:
            if not ahead:
                job.hurry.set()
            job.done.wait()
            if job.result is None and not ahead:
                with self._lock:
                    self._bad.discard(key)
            return key, job.result
        try:
            # in advance, rest as long as each frame took; a rest ends at once when the picture is needed
            job.result = decode(path, size, fit, rest=job.hurry.wait if ahead else None)
        except Exception as e:      # a damaged GIF must not stop the display
            self._cannot(path, e)
        finally:
            with self._lock:
                if job.result is not None:
                    self._cache[key] = job.result
                    if ahead:
                        self._next = key
                    self._make_room(key)
                elif ahead:
                    self._bad.add(key)
                del self._jobs[key]
            job.done.set()
        return key, job.result

    def _cannot(self, path, e):
        if self.log:
            self.log.add("Can't read %s: %s" % (os.path.basename(path), e))

    def _make_room(self, newest):
        """Keep to CACHE_BYTES: the oldest animations go first, then clock fills and backgrounds, which
        come back with every clock. The newest picture and the prepared one always stay."""
        used = sum(f.bytes for f in self._cache.values())
        for key in sorted(self._cache, key=lambda k: k[2] != "fit"):       # sorted() keeps the age order
            if used <= CACHE_BYTES:
                break
            if key not in (newest, self._next):
                used -= self._cache.pop(key).bytes

    def prepare(self, paths, size, fit="fit"):
        """Read the first of these that can be read, in the background, for a load() soon after."""
        with self._lock:
            self._wanted = (list(paths), size, fit)
            if self._preparing:
                return
            self._preparing = True
        threading.Thread(target=self._prepare, name="next animation", daemon=True).start()

    def _prepare(self):
        while True:
            with self._lock:
                want, self._wanted = self._wanted, None
                if want is None:
                    self._preparing = False
                    return
            paths, size, fit = want
            for p in paths:
                key, frames = self._load(p, size, fit, ahead=True)
                if frames:
                    with self._lock:
                        self._next = key
                    break
