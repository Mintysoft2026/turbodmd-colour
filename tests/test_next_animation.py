"""The next animation is read in the background while the one before it plays, and the pictures kept ready are
limited by size. What is shown, and in which order, is the same as when each was read at the moment it started."""
import os
import random
import shutil
import threading
import time

import pytest
from PIL import Image, ImageSequence

from rpi2dmd_plus import media, screens, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.media import Library

SAVED_BY_2_14_0 = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.14.0.json")
SIZE = (128, 32)


def gif(path, n=8, seed=0, size=SIZE, ms=40):
    rnd = random.Random(seed)
    frames = []
    for i in range(n):
        im = Image.new("RGB", size, (seed * 37 % 256, i * 29 % 256, 40))
        im.paste((255, 255, 255), (rnd.randrange(size[0] - 8), rnd.randrange(size[1] - 8), size[0] - 4, size[1] - 2))
        frames.append(im)
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=ms, loop=0)
    return str(path)


def settle(lib, limit=10):
    end = time.time() + limit
    while lib._preparing:
        assert time.time() < end, "still preparing"
        time.sleep(0.005)


@pytest.fixture
def lib(tmp_path):
    (tmp_path / "gif" / "A").mkdir(parents=True)
    log = []
    lb = Library(str(tmp_path), type("Log", (), {"add": lambda self, m: log.append(m)})())
    lb.lines, lb.folder = log, tmp_path / "gif" / "A"
    return lb


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.14.0"])
def app(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif" / "Show").mkdir(parents=True)
    if request.param:
        shutil.copy(SAVED_BY_2_14_0, str(d / "settings.json"))
    for i in range(6):
        gif(d / "media" / "gif" / "Show" / ("G%d.gif" % i), seed=i)
    a = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    a.settings.update({"gif_on": True, "gif_categories": [], "gif_off": [], "order": [["anim", 600]], "transition": "cut",
                       "always_clock": False})
    a.engine.order_changed()
    return a


# ---------------- the store ----------------
def test_prepared_frames_are_the_same_as_read_at_once(lib):
    p = gif(lib.folder / "a.gif", 30, 3, size=(200, 60))
    plain = media.decode(p, SIZE)
    lib.prepare([p], SIZE)
    settle(lib)
    got = lib.load(p, SIZE)
    assert got.durations == plain.durations and [f.tobytes() for f in got.frames] == [f.tobytes() for f in plain.frames]


def test_a_picture_is_read_once_even_when_needed_before_it_is_ready(lib, monkeypatch):
    p, real, calls = gif(lib.folder / "a.gif", 60), media.decode, []

    def slow(path, size, fit="fit", rest=None, **k):
        calls.append(path)
        return real(path, size, fit, rest=(lambda s: rest(0.05)) if rest else None)      # 3 s of rests in all
    monkeypatch.setattr(media, "decode", slow)
    lib.prepare([p], SIZE)
    while not calls:
        time.sleep(0.001)
    t0 = time.time()
    assert len(lib.load(p, SIZE).frames) == 60
    assert time.time() - t0 < 1.5 and len(calls) == 1         # the rests ended when it was needed


def test_damaged_and_deleted_files_are_passed_over(lib):
    bad, good = lib.folder / "bad.gif", gif(lib.folder / "good.gif")
    bad.write_bytes(b"GIF89a not really")
    gone = str(lib.folder / "gone.gif")
    for _ in range(3):                                        # asked again with every screen: said once
        lib.prepare([str(bad), gone, good], SIZE)
        settle(lib)
    assert len(lib.lines) == 1 and "bad.gif" in lib.lines[0]
    assert lib.load(str(bad), SIZE) is None and len(lib.lines) == 1
    assert lib.load(gone, SIZE) is None and "gone.gif" in lib.lines[1]
    assert lib.load(good, SIZE)
    os.remove(good)
    assert lib.load(good, SIZE) is None                       # deleted while it was waiting to play


def test_a_replaced_file_is_read_again(lib):
    p = gif(lib.folder / "a.gif", 4, 1)
    assert len(lib.load(p, SIZE).frames) == 4
    gif(p, 9, 2)
    assert len(lib.load(p, SIZE).frames) == 9


def test_the_store_is_limited_by_size(lib, monkeypatch):
    each = 10 * 128 * 32 * 4
    monkeypatch.setattr(media, "CACHE_BYTES", int(each * 3.5))
    fill = gif(lib.folder / "fill.gif", 2)
    lib.load(fill, SIZE, "tile")
    ps = [gif(lib.folder / ("%d.gif" % i), 10, i) for i in range(8)]
    lib.prepare([ps[0]], SIZE)
    settle(lib)
    for p in ps[1:]:
        lib.load(p, SIZE)
        assert sum(f.bytes for f in lib._cache.values()) <= media.CACHE_BYTES
    kept = [k[0] for k in lib._cache]
    assert ps[0] in kept and ps[7] in kept and fill in kept and ps[1] not in kept
    big = gif(lib.folder / "big.gif", 60)
    assert len(lib.load(big, SIZE).frames) == 60              # larger than the store: still shown
    assert {k[0] for k in lib._cache} == {big, ps[0]}


# ---------------- the display ----------------
def test_the_next_animation_is_ready_before_it_starts(app, monkeypatch):
    e, readers, real = app.engine, [], media.decode

    def noted(path, *a, **k):
        readers.append((os.path.basename(path), threading.current_thread().name))
        return real(path, *a, **k)
    monkeypatch.setattr(media, "decode", noted)
    seen = []
    for _ in range(6):
        e._loop(time.time())
        seen.append(e.idle.title)
        settle(app.library)
        e.idle.t0 -= 60                                       # it has finished
    assert sorted(seen) == ["G%d" % i for i in range(6)]      # each one once before any repeats
    assert [t for _n, t in readers[1:]] == ["next animation"] * (len(readers) - 1)


def test_folders_switched_off_take_effect_at_once(app):
    e = app.engine
    e._loop(time.time())
    settle(app.library)
    d = os.path.join(app.media_dir, "gif", "Other")
    os.makedirs(d)
    gif(os.path.join(d, "X.gif"), seed=9)
    app.library.scan()
    app.settings.update({"gif_off": ["Show"]})
    e.refresh()
    e.idle.t0 -= 60
    e._loop(time.time())
    assert e.idle.title == "X"


def test_nothing_is_read_ahead_when_animations_are_not_shown(app):
    e = app.engine
    app.settings.update({"gif_on": False})
    e._loop(time.time())
    app.settings.update({"gif_on": True, "order": [["clock", 20]]})
    e.order_changed()
    e._loop(time.time())
    assert not app.library._preparing and not [k for k in app.library._cache if k[2] == "fit"]


def test_the_order_is_the_same_as_reading_each_when_it_starts(app, monkeypatch):
    def run(ahead):
        e = app.engine
        monkeypatch.setattr(app.library, "prepare", real if ahead else (lambda *a, **k: None))
        e.gif_bag, out = [], []
        e.order_changed()
        random.seed(5)
        for _ in range(20):
            e._loop(time.time())
            out.append(e.idle.title)
            settle(app.library)
            e.idle.t0 -= 60
        return out
    real = app.library.prepare
    assert run(False) == run(True)
