"""Live football (2.10.0): football-data.org, version 4, with the owner's own free key.

Most of this file is about not asking. While a match is on, or one should have started, the
scores are read every 100 seconds. Otherwise nothing is asked until the daily look at the
fixture list (10 in the morning), a quarter of an hour before the next kick-off and a minute
after it. Whether the scores are live or delayed depends on the owner's football-data.org plan."""
import calendar
import time

URL = "https://api.football-data.org/v4/matches"
COMPETITIONS = [("PL", "Premier League"), ("ELC", "Championship"), ("CL", "Champions League"), ("PD", "La Liga"),
                ("BL1", "Bundesliga"), ("SA", "Serie A"), ("FL1", "Ligue 1"), ("DED", "Eredivisie"),
                ("PPL", "Primeira Liga"), ("BSA", "Brazil Serie A"), ("WC", "World Cup"), ("EC", "European Championship")]
CODES = [c for c, _n in COMPETITIONS]
MAX_COMPS, MAX_TEAMS = 3, 10
LIVE_EVERY = 100
OVERDUE_S = 3 * 3600              # a match that should have started this long ago is no longer waited for
LOOK_HOUR = 10
DAYS_AHEAD = 6
KNOWN = {"57": "ARS", "64": "LIV", "65": "MCI", "66": "MUN", "61": "CHE", "73": "TOT"}     # numbers the page used to suggest


def clean_teams(text):
    """"ars, LIV" -> ["ARS", "LIV"]: three-letter codes (or football-data.org team numbers)."""
    out = []
    for t in str(text or "").upper().replace(";", ",").replace(" ", ",").split(","):
        t = "".join(ch for ch in t if ch.isalnum())[:8]
        if t and t not in out:
            out.append(t)
    return out[:MAX_TEAMS]


def _code(team):
    return str(team.get("tla") or (team.get("name") or "?")[:3]).upper()[:4]


def parse(d):
    """The matches in one reply, earliest first. Raises if the reply is not a match list."""
    out = []
    for m in d["matches"]:
        st = m.get("status", "")
        state = {"IN_PLAY": "live", "PAUSED": "ht", "FINISHED": "ft", "SCHEDULED": "up", "TIMED": "up"}.get(st)
        if not state:
            continue                                   # postponed, cancelled, suspended
        try:
            ko = calendar.timegm(time.strptime(m["utcDate"][:16], "%Y-%m-%dT%H:%M"))
        except (KeyError, TypeError, ValueError):
            continue
        h, a = m.get("homeTeam") or {}, m.get("awayTeam") or {}
        full = (m.get("score") or {}).get("fullTime") or {}
        red = {"h": 0, "a": 0}
        for b in m.get("bookings") or []:
            if "RED" in str(b.get("card", "")):
                red["h" if (b.get("team") or {}).get("id") == h.get("id") else "a"] += 1
        out.append({"id": m.get("id"), "ko": ko, "state": state, "comp": (m.get("competition") or {}).get("code", ""),
                    "h": _code(h), "a": _code(a), "hid": str(h.get("id", "")), "aid": str(a.get("id", "")),
                    "hs": int(full.get("home") or 0), "as": int(full.get("away") or 0), "hr": red["h"], "ar": red["a"]})
    return sorted(out, key=lambda m: (m["ko"], m["h"]))


def follows(m, teams):
    return any(t in teams for t in (m["h"], m["a"], m["hid"], m["aid"]))


def wanted(matches, comps, teams, only):
    """The matches the owner asked for."""
    return [m for m in matches if (not comps or m["comp"] in comps) and (not only or not teams or follows(m, teams))]


def _day(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts))


MAX_LINES = 9            # three pages of the panel: a Saturday in every league would go by too fast


def lines(matches, teams, now):
    """[(text, right-hand word, state)]: today's matches, live ones first and followed teams
    before the rest. On a day without matches, the next three to come."""
    today = [m for m in matches if (m["state"] in ("live", "ht") and now - m["ko"] < 6 * 3600) or _day(m["ko"]) == _day(now)]
    if not today:
        ahead = [m for m in matches if m["state"] == "up" and m["ko"] > now]
        mine = [m for m in ahead if follows(m, teams)]
        return [("%s V %s" % (m["h"], m["a"]), time.strftime("%a %H:%M", time.localtime(m["ko"])).upper(), "up")
                for m in (mine or ahead)[:3]]
    rank = {"live": 0, "ht": 0, "up": 1, "ft": 1}
    out = []
    for m in sorted(today, key=lambda m: (rank[m["state"]], not follows(m, teams), m["ko"])):
        if m["state"] == "up":
            out.append(("%s V %s" % (m["h"], m["a"]), time.strftime("%H:%M", time.localtime(m["ko"])), "up"))
        else:
            out.append(("%s %d-%d %s" % (m["h"], m["hs"], m["as"], m["a"]), {"live": "", "ht": "HT", "ft": "FT"}[m["state"]], m["state"]))
    return out[:MAX_LINES]


def next_ask(matches, now):
    """When the scores should be read again."""
    if any(m["state"] in ("live", "ht") or (m["state"] == "up" and 0 <= now - m["ko"] < OVERDUE_S) for m in matches):
        return now + LIVE_EVERY
    t = time.localtime(now)
    look = time.mktime((t.tm_year, t.tm_mon, t.tm_mday + (1 if t.tm_hour >= LOOK_HOUR else 0), LOOK_HOUR, 0, 0, 0, 0, -1))
    times = [look]
    for m in matches:
        if m["state"] == "up" and m["ko"] > now:
            times.append(m["ko"] - 900 if m["ko"] - 900 > now + 60 else m["ko"] + 60)
    return min(times)


def news(old, new):
    """[(kind, match, side)] for goals and red cards since the last reading of the same matches."""
    was, out = {m["id"]: m for m in old}, []
    for m in new:
        o = was.get(m["id"])
        if not o or o["state"] == "ft":
            continue
        for kind, h, a in (("goal", "hs", "as"), ("red", "hr", "ar")):
            for key, side in ((h, "h"), (a, "a")):
                if m[key] > o[key]:
                    out.append((kind, m, side))
    return out
