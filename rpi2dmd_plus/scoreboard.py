"""Pinball scorekeeper and high score tables (top 5 per machine, plus monthly tables)."""
import json
import os
import re
import threading
import time

TOP_N = 5
GAME_OVER_SHOW_S = 60
GAME_IDLE_S = 3 * 3600


def fmt_score(v):
    return "{:,}".format(int(v))


def parse_score(s):
    digits = re.sub(r"[^0-9]", "", str(s))
    return int(digits) if digits else 0


def initials(s, i=0):
    s = re.sub(r"[^A-Za-z0-9]", "", str(s)).upper()[:3]
    return s or "P%d" % (i + 1)


def machine_key(m):
    return re.sub(r"\s+", " ", str(m)).strip().upper()[:30]


class Game:
    def __init__(self, players=1, balls=3, machine="", inits=None):
        self.active = True
        self.over = False
        self.players = max(1, min(4, int(players)))
        self.balls = max(1, min(9, int(balls)))
        self.machine = machine_key(machine)
        inits = inits or []
        self.ini = [initials(inits[i] if i < len(inits) else "", i) for i in range(self.players)]
        self.score = [0] * self.players
        self.up = 0
        self.ball = 1
        self.made = [False] * self.players
        self.over_at = 0.0
        self.touched = time.time()


class Scoreboard:
    def __init__(self, path, on_change=None):
        self.path = path
        self.lock = threading.RLock()
        self.game = None
        self.table = []          # [{"ini","machine","score","when"}]
        self.on_change = on_change or (lambda: None)
        try:
            with open(path) as f:
                self.table = json.load(f)
        except (OSError, ValueError):
            self.table = []

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.table, f)
        os.replace(tmp, self.path)

    # ---- game ----
    def new_game(self, players, balls, machine, inits):
        with self.lock:
            self.game = Game(players, balls, machine, inits)
        self.on_change()

    def set_score(self, player, score):
        with self.lock:
            g = self.game
            if g and g.active and 0 <= player < g.players:
                g.score[player] = max(0, int(score))
                g.touched = time.time()
        self.on_change()

    def next_player(self):
        with self.lock:
            g = self.game
            if not g or not g.active:
                return
            g.up += 1
            if g.up >= g.players:
                g.up = 0
                g.ball = min(g.ball + 1, g.balls)   # stays on the last ball until Game over
            g.touched = time.time()
        self.on_change()

    def end_game(self, record=True):
        with self.lock:
            g = self.game
            if not g or not g.active:
                return
            g.active = False
            if record:
                g.made = [self.add(g.ini[p], g.machine, g.score[p]) > 0 for p in range(g.players)]
                g.over = True
                g.over_at = time.time()
            else:
                self.game = None
        self.on_change()

    def on_screen(self):
        with self.lock:
            g = self.game
            if not g:
                return False
            if g.active and time.time() - g.touched > GAME_IDLE_S:
                self.end_game(False)
                return False
            return g.active or (g.over and time.time() - g.over_at < GAME_OVER_SHOW_S)

    # ---- high scores ----
    def add(self, ini, machine, score):
        """Adds a score if it makes the machine's top 5. Returns its place (1-5) or 0."""
        if score <= 0:
            return 0
        mk = machine_key(machine)
        with self.lock:
            mine = sorted([e for e in self.table if e["machine"] == mk], key=lambda e: -e["score"])
            place = 1 + sum(1 for e in mine if e["score"] >= score)
            entry = {"ini": initials(ini), "machine": mk, "score": int(score), "when": int(time.time())}
            self.table.append(entry)
            # keep everything for history, the tables are worked out when shown
            if len(self.table) > 5000:
                self.table = self.table[-5000:]
            self._save()
        return place if place <= TOP_N else 0

    def top(self, machine, n=TOP_N, month=None):
        """month 'YYYY-MM' for a monthly table."""
        mk = machine_key(machine)
        with self.lock:
            rows = [e for e in self.table if e["machine"] == mk]
        if month:
            rows = [e for e in rows if time.strftime("%Y-%m", time.localtime(e["when"])) == month]
        return sorted(rows, key=lambda e: (-e["score"], e["when"]))[:n]

    def machines(self):
        with self.lock:
            return sorted({e["machine"] for e in self.table})

    def clear(self, machine=""):
        mk = machine_key(machine)
        with self.lock:
            self.table = [e for e in self.table if machine and e["machine"] != mk]
            self._save()

    def count(self):
        with self.lock:
            return len(self.table)

    def state(self):
        with self.lock:
            g = self.game
            if not g:
                return {"active": False, "over": False}
            return {"active": g.active, "over": g.over, "players": g.players, "balls": g.balls,
                    "ball": g.ball, "up": g.up, "machine": g.machine, "ini": g.ini,
                    "score": g.score, "made": g.made}
