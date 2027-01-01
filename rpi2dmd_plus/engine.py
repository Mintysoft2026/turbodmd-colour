"""The display engine: decides what owns the panel and draws it, about 30 times a second.

Who owns the screen, highest first (Runboard rules, plus the RPI2DMD extras):
  shutting down or restarting > update progress > panel test > timer alarm > Wi-Fi setup > start-up screen > paused >
  requested animation > message pop-up over a game/timer > scoreboard > running timer >
  message (Note) > feeds > the normal loop (weather, GIF, clock, date as in the old app).
"""
import random
import threading
import time

from PIL import Image

from . import gfx, note, screens, startup

POPUP_S = 15
GOAL_S = 30                       # how long a goal or a red card holds the panel
TRANSITION_MS = 500
REDRAW_S = 1.0                    # a still picture is drawn again this often all the same
GIF_TRIES = 5                     # damaged animations passed over in one go


class Engine:
    def __init__(self, app):
        self.app = app
        self.s = app.settings
        self.lock = threading.RLock()
        self.size = app.size
        # Note (Vestaboard) state
        self.board = note.blank()           # last message (what GET returns)
        self.note_mode = False
        self.note_screen = None
        self.hold_until = 0.0               # 0 = held forever (when note_mode)
        self.popup_until = 0.0
        # other owners
        self.goodbye = None                 # the last picture before Shut down or Restart (goodbye.py)
        self.progress = None
        self.test = None
        self.setup = None
        self.startup = None
        self.paused = False
        self.anim = None
        self.info = None
        self.info_queue = []
        self.last_info_end = time.time()
        self.idle = None
        self.idle_queue = []
        self.last_anim = time.time()
        self.step_i = -1                    # where the Display order has got to
        self.step_kind = ""
        self.step_end = 0.0
        self.step_queue = []                # the pages still to come in a feeds step
        self.playing = None                 # "Show what's playing": None, or {"mode": ..., "until": ...}
        self.goals = []                     # goals and red cards waiting to be shown
        self.goal = None
        self.gif_bag = []
        # drawing
        self.current = None
        self.current_start = 0.0
        self.trans_from = None
        self.trans_start = 0.0
        self.trans_kind = "cut"
        self.last_frame = Image.new("RGB", self.size)
        self.drawn = None                   # what last_frame was made from, None = draw the next one
        self.drawn_at = 0.0
        self._stop = threading.Event()
        self.fps_measured = 0.0
        self.frame_ms = 0.0
        self.running = False

    # ---------------- start / stop ----------------
    def start(self):
        self.running = True
        threading.Thread(target=self._run, name="display", daemon=True).start()

    def stop(self):
        self._stop.set()

    def _run(self):
        fps = max(5, min(60, int(self.s["fps"] or 30)))
        period = 1.0 / fps
        n, t0 = 0, time.time()
        while not self._stop.is_set():
            start = time.time()
            try:
                img, keep = self.render()
                b = self.app.bright.current(keep_visible=keep)
                if self.paused and not keep:
                    b = 0
                self.app.backend.show(img, b)
                startup.mark("first picture")
            except Exception as e:     # never let one bad frame stop the panel
                self.app.log.add("Display error: %s" % e)
                with self.lock:
                    self.anim = None
                    self.info = None
                    self.idle = None
                time.sleep(0.5)
            n += 1
            if time.time() - t0 >= 5:
                self.fps_measured = n / (time.time() - t0)
                n, t0 = 0, time.time()
            self.frame_ms = (time.time() - start) * 1000
            time.sleep(max(0.001, period - (time.time() - start)))
        self.running = False

    # ---------------- choosing the screen ----------------
    def _owner(self, now):
        """The screen that owns the panel now, and whether it stays visible on a dark schedule."""
        app = self.app
        if self.goodbye:
            return self.goodbye, True
        if self.progress:
            return self.progress, True
        if self.test and not self.test.done((now - self.test.t0) * 1000):
            return self.test, True
        self.test = None
        if app.timers.alarm_on():
            if not isinstance(self.current, screens.AlarmScreen):
                return screens.AlarmScreen(app), True
            return self.current, True
        if self.setup:
            return self.setup, True
        if self.startup:
            if not self.startup.done((now - self.startup.t0) * 1000):
                return self.startup, True
            self.startup = None
        if self.paused:
            return self._keep(screens.PausedScreen), False
        if self.anim:
            if not self.anim.done((now - self.anim.t0) * 1000):
                return self.anim, False
            self.anim = None
            self.last_anim = now
        score_on = False          # the Scoreboard was removed in 1.1.0
        timer_on = self.s["feat_timers"] and app.timers.running()
        overlay = score_on or timer_on
        if overlay and now < self.popup_until and self.note_screen:
            return self.note_screen, True
        if score_on:
            return self._keep(screens.ScoreScreen), True
        if timer_on:
            return self._keep(screens.TimerScreen), True
        if self.note_mode:
            if self.hold_until and now >= self.hold_until:
                self.exit_note()
            else:
                return self.note_screen, False
        if self.goal and now - self.goal.t0 >= GOAL_S:
            self.goal = None
        if self.goal is None and self.goals:                 # the next one straight away, with no scores in between
            self.goal = self.goals.pop(0)
            self.goal.t0 = now
        if self.goal:
            return self.goal, False
        if self.playing:
            if self._playing_over(now):
                self.playing = None
                self.app.changed()
            else:
                return self._keep(screens.PlayingScreen), False
        if app.live.football_panel(now)[0]:                  # matches are on: everything below waits
            return self._keep(screens.FootballScreen), False
        return self._loop(now), False

    def show_goal(self, kind, match, side):
        """A goal or a red card: 30 seconds each, one after another. A message sent by hand and
        Spotify are never interrupted: goals behind them are dropped."""
        with self.lock:
            if not self.note_mode and not self.playing and len(self.goals) < 10:
                self.goals.append(screens.GoalScreen(self.app, kind, match, side))

    def _playing_over(self, now):
        """Has "Show what's playing" run its course? A set time ends on the clock; "until the music
        stops" ends once nothing has played for two minutes, so a pause does not end it."""
        from . import playing
        pl, st = self.playing, self.app.playing.state(now)
        if st is None:
            return True
        if pl["mode"] == "time":
            return now >= pl["until"]
        if pl["mode"] == "stop":
            if st["playing"]:
                pl["quiet"] = None
            elif pl.get("quiet") is None:
                pl["quiet"] = now
            return pl["quiet"] is not None and now - pl["quiet"] >= playing.QUIET_S
        return False

    def show_playing(self, how, which=None):
        """how: "stop" (until the music stops), a number of minutes, or "forever". which: "spotify" or "sonos", None for
        the one showing now."""
        which = which or self.app.playing.which()
        if not self.app.playing.available(which):
            return False
        with self.lock:
            self.goals, self.goal = [], None
            if str(how).isdigit():
                self.playing = {"which": which, "mode": "time", "until": time.time() + int(how) * 60}
            else:
                self.playing = {"which": which, "mode": "forever" if how == "forever" else "stop", "quiet": None}
        self.app.changed()
        return True

    def show_football(self, on):
        """The football button on Home. It stays as it is left."""
        with self.lock:
            self.goals, self.goal = [], None
        self.s.update({"football_on": bool(on)})
        if on:
            self.app.live.refetch_soon(["football"])
        self.app.changed()

    def stop_playing(self):
        with self.lock:
            self.playing = None
        self.app.changed()

    def _keep(self, cls):
        if isinstance(self.current, cls):
            return self.current
        sc = cls(self.app)
        sc.t0 = time.time()
        return sc

    def _loop(self, now):
        """The Display order (2.7.0): the steps the owner listed, one after another, round and
        round. A "Show the feeds now" request runs first."""
        if self.info and not self.info.done((now - self.info.t0) * 1000):
            return self.info
        if self.info:
            self.info = None
            self._next_info()
            if self.info:
                return self.info
        if self.idle is None or self.idle.done((now - self.idle.t0) * 1000):
            self.idle = self._next_step(now)
            self._prepare_gif()
        return self.idle

    def idle_boundary(self, now):
        """Only interrupt the loop between screens or while the clock is up (never mid-GIF)."""
        return not isinstance(self.idle, screens.GifScreen) or self.idle.done((now - self.idle.t0) * 1000)

    def _fill_gif_bag(self):
        """Shuffled, every GIF once before repeats. False when there is nothing to play."""
        pool = self.app.library.pool(self.s["gif_categories"], self.s["gif_off"])
        if pool and not self.gif_bag:
            self.gif_bag = random.sample(pool, len(pool))
        return bool(pool)

    def _prepare_gif(self):
        """Read the animation that comes next while something else is showing."""
        from . import order as order_mod
        if self.s["gif_on"] and any(k == "anim" for k, _ in order_mod.clean(self.s["order"])) and self._fill_gif_bag():
            self.app.library.prepare(self.gif_bag[:-GIF_TRIES - 1:-1], self.size)

    def _gif(self):
        if not self._fill_gif_bag():
            return None
        for _ in range(GIF_TRIES):
            if not self.gif_bag:
                break
            g = screens.GifScreen(self.app, self.gif_bag.pop())
            if g.frames:
                g.t0 = time.time()
                return g
        return None

    def _next_step(self, now):
        """The next screen of the Display order. Inside an Animations step animations follow each
        other until the step's time is up, and the one playing then is allowed to finish. A
        feeds step shares its time equally between its pages. A step with nothing to show
        (switched off, no animations, no readings) is passed over."""
        from . import order as order_mod
        if self.step_kind == "anim" and now < self.step_end:
            g = self._gif()
            if g:
                return g
        if self.step_queue:
            sc = self.step_queue.pop(0)()
            sc.t0 = time.time()
            return sc
        steps = order_mod.clean(self.s["order"])
        for _ in range(len(steps)):
            self.step_i = (self.step_i + 1) % len(steps)
            kind, secs = steps[self.step_i]
            sc = self._start_step(kind, secs, now)
            if sc is not None:
                self.step_kind = kind
                sc.t0 = time.time()
                return sc
        self.step_kind = ""
        sc = screens.ClockScreen(self.app, 60000)           # nothing else to show: the clock, rebuilt each minute
        sc.t0 = time.time()
        return sc

    def _start_step(self, kind, secs, now):
        app, s = self.app, self.s
        ms = int(secs * 1000)
        self.step_queue = []
        if kind == "clock":
            return screens.ClockScreen(app, ms)
        if kind == "anim":
            g = self._gif() if s["gif_on"] else None
            if g:
                self.step_end = now + secs
            return g
        if kind == "builtin":
            pages = [p for p in app.live.PAGES if app.live.available(p)]
            if not pages:
                return None
            each = max(1000, ms // len(pages))
            self.step_queue = [lambda p=p: screens.INFO_SCREENS[p](app, p, each) for p in pages[1:]]
            return screens.INFO_SCREENS[pages[0]](app, pages[0], each)
        src = {"minty": "m", "ha": "h"}.get(kind)
        if src and any(p["src"] == src for p in app.feed.shown()):
            return screens.FeedScreen(app, "feed", None, src=src, total_ms=ms)
        return None

    def _next_info(self, one=False):
        app = self.app
        pages = app.info_pages()
        if one:
            # the next available page in the rotation
            start = getattr(self, "_info_next", 0)
            for i in range(len(pages)):
                p = pages[(start + i) % len(pages)]
                if app.info_available(p):
                    self._info_next = (start + i + 1) % len(pages)
                    self.info = self._info_screen(p)
                    return
            self.info = None
            return
        while self.info_queue:
            p = self.info_queue.pop(0)
            if app.info_available(p):
                self.info = self._info_screen(p)
                return
        self.info = None

    def _info_screen(self, page):
        ms = 10000
        cls = screens.INFO_SCREENS[page]
        sc = cls(self.app, page, ms)
        sc.t0 = time.time()
        return sc

    # ---------------- drawing ----------------
    def render(self):
        now = time.time()
        with self.lock:
            owner, keep = self._owner(now)
            if owner is not self.current:
                prev_idle = isinstance(self.current, (screens.TextStyleScreen, screens.GifScreen, screens.InfoScreen))
                new_idle = isinstance(owner, (screens.TextStyleScreen, screens.GifScreen, screens.InfoScreen))
                kind = self.s["transition"]
                if kind == "random":
                    kind = random.choice(gfx.TRANSITIONS[1:])
                if prev_idle and new_idle and kind != "cut":
                    self.trans_from = self.last_frame
                    self.trans_start = now
                    self.trans_kind = kind
                else:
                    self.trans_from = None
                self.current = owner
                if not hasattr(owner, "t0"):
                    owner.t0 = now
            sc = self.current
        ms = (now - sc.t0) * 1000
        # the always-on clock: feeds keep the corner clear for it, an animation has it laid on top
        corner = bool(self.s["always_clock"]) and isinstance(sc, (screens.InfoScreen, screens.GifScreen))
        still = sc.still(ms) if self.trans_from is None else None
        made_from = None
        if still is not None:
            made_from = (sc, still, (screens.corner_clock_text(self.app, now), self.s["corner_clock_size"], self.s["mini_clock_colour"]) if corner else None)
            if made_from == self.drawn and 0 <= now - self.drawn_at < REDRAW_S:
                return self.last_frame, keep
        self.drawn, self.drawn_at = None, now
        size = screens.corner_fit(self.app, sc, ms, now) if corner else None
        if corner and isinstance(sc, screens.InfoScreen):
            screens.CORNER[:] = screens.corner_size(self.app, now, size)
        try:
            img = sc.frame(ms)
        finally:
            screens.CORNER[:] = [0, 0]
        if corner:
            img = screens.draw_corner_clock(img.copy().convert("RGB"), self.app, now, size)
        if self.trans_from is not None:
            t = (now - self.trans_start) * 1000 / TRANSITION_MS
            if t >= 1:
                self.trans_from = None
            else:
                img = gfx.blend_transition(self.trans_kind, self.trans_from, img, t, seed=int(self.trans_start))
        self.last_frame, self.drawn = img, made_from
        return img, keep

    # ---------------- commands ----------------
    def show_message(self, board, strategy=None, step_ms=0, step_size=1, flip=None, hold_s=None):
        """A new message on the Vestaboard grid: switch to it at once, restart the hold timer.
        flip: flap flips yes or no (None = as last chosen); hold_s: seconds to stay (None = as last chosen)."""
        s = self.s
        flip = bool(s["flip_effect"]) if flip is None else bool(flip)
        with self.lock:
            old = self.note_screen.board if (self.note_mode and isinstance(self.note_screen, screens.NoteScreen)) else note.blank()
            self.board = [list(r) for r in board]
            flap = int(s["flap_ms"] or 0)
            if strategy and not flip:
                frames, step = note.reveal_frames(old, self.board, strategy, step_ms or 60, step_size)
            elif flip and flap > 0:
                frames = note.flap_frames(old, self.board, flap, strategy, step_ms, step_size,
                                          int(s["flip_steps"] or 0))
                step = flap
            else:
                frames, step = [], 100
            sc = screens.NoteScreen(self.app, frames, step, self.board)
            sc.t0 = time.time()
            self.note_screen = sc
            self.note_mode = True
            if hold_s is None:
                self._arm_hold()
            else:
                self.hold_until = time.time() + hold_s if hold_s > 0 else 0
            self.anim = None
            self.info = None
            self.info_queue = []
            self.popup_until = time.time() + POPUP_S
        self.app.bright.wake()
        self.app.changed()

    def show_scroll(self, text):
        """Text too long for the grid: scroll it, held like a message."""
        self.show_held(screens.ScrollScreen(self.app, text))

    def show_held(self, sc, hold_s=None):
        """Any screen shown like a message: at once, held for the hold time
        (hold_s seconds when given; 0 = until something else replaces it)."""
        with self.lock:
            sc.t0 = time.time()
            self.note_screen = sc
            self.note_mode = True
            if hold_s is None:
                self._arm_hold()
            else:
                self.hold_until = time.time() + hold_s if hold_s > 0 else 0
            self.info_queue = []
            self.anim = None
            self.info = None
            self.popup_until = time.time() + POPUP_S
        self.app.bright.wake()
        self.app.changed()

    def _arm_hold(self):
        h = float(self.s["hold_min"] or 0)
        self.hold_until = time.time() + h * 60 if h > 0 else 0

    def enter_note(self):
        """Show the last message again (timer untouched), like vesta_emu.py."""
        with self.lock:
            if self.note_mode:
                return
            sc = screens.NoteScreen(self.app, [], 100, self.board)
            sc.t0 = time.time()
            self.note_screen = sc
            self.note_mode = True
            self.anim = None
            self.info = None
        self.app.changed()

    def exit_note(self):
        with self.lock:
            self.hold_until = 0
            if not self.note_mode:
                return
            self.note_mode = False
            self.idle = None
            self.last_anim = time.time()
        self.app.changed()

    def toggle_note(self):
        with self.lock:
            if self.note_mode:
                self.exit_note()
            else:
                self.enter_note()
                self._arm_hold()

    def play(self, path):
        g = screens.GifScreen(self.app, path)
        if not g.frames:
            return False
        with self.lock:
            g.t0 = time.time()
            self.anim = g
            self.test = None
        self.app.changed()
        return True

    def play_random(self):
        g = self._gif()
        if not g:
            return False
        with self.lock:
            self.anim = g
        self.app.changed()
        return True

    def order_changed(self):
        """The Display order was saved: start it again from its first step."""
        with self.lock:
            self.step_i, self.step_kind, self.step_queue, self.step_end = -1, "", [], 0.0
            self.idle = None

    def show_info_now(self):
        """Run through every switched-on feed once."""
        with self.lock:
            pages = [p for p in self.app.info_pages() if self.app.info_available(p)]
            if not pages:
                return False
            self.exit_note()
            self.anim = None
            self.info_queue = pages
            self.info = None
            self._next_info()
            self.idle = None
        self.app.changed()
        return True

    def show_clock(self):
        with self.lock:
            self.exit_note()
            self.info = None
            self.info_queue = []
            self.anim = None
            sc = screens.ClockScreen(self.app, 30000)
            sc.t0 = time.time()
            self.idle = sc
        self.app.changed()

    def run_test(self, key):
        if key not in [t[0] for t in screens.DISPLAY_TESTS]:
            return
        sc = screens.TestScreen(self.app, key)
        with self.lock:
            sc.t0 = time.time()
            self.test = sc
        self.app.log.add("Display test: " + key)

    def stop_test(self):
        with self.lock:
            self.test = None

    def test_running(self):
        """(which display test is on the panel, for how many more ms), or ("", 0)."""
        with self.lock:
            left = int(self.test.length_ms - (time.time() - self.test.t0) * 1000) if self.test else 0
            return (self.test.key, left) if left > 0 else ("", 0)

    def show_startup(self, ip_only=False, appear=False, logo_ms=None):
        sc = screens.IpScreen(self.app) if ip_only else screens.StartupScreen(self.app, appear, logo_ms)
        with self.lock:
            if ip_only and isinstance(self.startup, screens.ConnectedScreen):
                return                        # it shows the new address already
            sc.t0 = time.time()
            self.startup = sc

    def show_connected(self):
        """The board has just joined the home Wi-Fi network: say so, with the address to open."""
        sc = screens.ConnectedScreen(self.app)
        with self.lock:
            sc.t0 = time.time()
            self.startup = sc

    def set_setup(self, on, ssid="TurboDMD-Colour-Setup", addr="10.42.0.1"):
        with self.lock:
            self.setup = screens.SetupScreen(self.app, ssid, addr) if on else None
            if on:
                self.setup.t0 = time.time()         # from the first step

    def set_progress(self, pct=None, msg="UPDATING..."):
        with self.lock:
            if pct is None:
                self.progress = None
            else:
                if not self.progress:
                    self.progress = screens.ProgressScreen(self.app, msg)
                    self.progress.t0 = time.time()
                self.progress.pct, self.progress.msg = pct, msg

    def set_paused(self, on):
        with self.lock:
            self.paused = bool(on)
        self.app.changed()

    def refresh(self):
        """Settings changed: rebuild the loop screens so the change shows at once."""
        with self.lock:
            if isinstance(self.idle, screens.TextStyleScreen):
                self.idle = None
            self.idle_queue = []
            self.gif_bag = []
            if self.note_mode and isinstance(self.note_screen, screens.NoteScreen):
                sc = screens.NoteScreen(self.app, [], 100, self.board)
                sc.t0 = time.time()
                self.note_screen = sc

    # ---------------- what's showing (Home Assistant, Diagnostics) ----------------
    def showing(self):
        app = self.app
        with self.lock:
            c = self.current
            if self.setup:
                return "Wi-Fi setup"
            if c is None:
                return "starting"
            if isinstance(c, screens.GifScreen):
                return "animation " + c.title
            if isinstance(c, screens.ScoreScreen):
                st = app.scores.state()
                return "final scores" if st.get("over") else "scoreboard"
            if isinstance(c, (screens.TextStyleScreen, screens.InfoScreen)):
                return c.name
            return c.name

    def display_mode(self):
        with self.lock:
            if self.info:
                return "Feeds"
            if self.note_mode:
                return "Last message"
            return "Clock"

    def busy(self):
        """True while a game, timer, held message, test or requested animation is on:
        automatic updates wait."""
        app = self.app
        with self.lock:
            return bool(self.test or self.anim or app.timers.running() or app.timers.alarm_on() or
                        (self.note_mode and self.hold_until))
