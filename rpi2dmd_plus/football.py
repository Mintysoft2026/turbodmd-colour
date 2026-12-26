"""Premier League scores (2.10.1, as Mintyserver shows them): football-data.org, version 4, with the
owner's own free key.

A button on Home switches them on and off. While a match is being played they take the panel over;
otherwise the board carries on as usual. Most of this file is about not asking. While a match is on,
or one should have started, the scores are read every 100 seconds. Otherwise nothing is asked until
the daily look at the fixture list (10 in the morning), a quarter of an hour before the next kick-off
and a minute after it. How late the scores are depends on the owner's football-data.org plan, and red
cards come only with a paid one."""
import calendar
import time

URL = "https://api.football-data.org/v4/matches"
COMP = "PL"
LIVE_EVERY = 100
OVERDUE_S = 3 * 3600              # a match that should have started this long ago is no longer waited for
LOOK_HOUR = 10
DAYS_AHEAD = 6
PAGE_S = 10                       # how long each three matches stay up
RESULTS_S = 1800                  # the final results, after the last match
DIM_S, DROP_S = 600, 1800         # scores that have stopped arriving: dimmer, then gone

# Each team's main colour, by the three letters football-data.org sends. Dark blues and clarets are
# drawn brighter than the shirts, or the panel would hardly show them. Any other team is white.
_RED, _BLUE, _SKY, _WHITE = (255, 0, 0), (40, 90, 255), (90, 190, 255), (255, 255, 255)
_CLARET, _AMBER, _YELLOW = (200, 20, 90), (255, 150, 0), (255, 220, 0)
TEAMS = {"ARS": _RED, "AVL": _CLARET, "BHA": _BLUE, "BOU": _RED, "BRE": _RED, "CHE": _BLUE, "COV": _SKY,
         "CRY": _BLUE, "EVE": _BLUE, "FUL": _WHITE, "HUL": _AMBER, "IPS": _BLUE, "LEE": _YELLOW, "LIV": _RED,
         "MCI": _SKY, "MUN": _RED, "NEW": _WHITE, "NOT": _RED, "SUN": _RED, "TOT": _WHITE,
         # clubs that could come up, so that a board is right in August without an update
         "WHU": _CLARET, "BUR": _CLARET, "WOL": _AMBER, "SOU": _RED, "LEI": _BLUE, "NOR": _YELLOW, "WBA": _BLUE,
         "SHU": _RED, "SHE": _RED, "SHW": _BLUE, "MID": _RED, "WAT": _YELLOW, "STK": _RED, "SWA": _WHITE, "DER": _WHITE,
         "BRC": _RED, "BIR": _BLUE, "BLA": _BLUE, "BBR": _BLUE, "MIL": _BLUE, "PNE": _WHITE, "PRE": _WHITE, "POR": _BLUE,
         "QPR": _BLUE, "CHA": _RED, "WRE": _RED, "OXF": _YELLOW, "LUT": _AMBER, "CAR": _BLUE, "BOL": _WHITE}


def team_colour(code):
    return TEAMS.get(code, _WHITE)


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


def _day(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def finished(old, new, ended, now):
    """{match id: when it was seen to end}. Only matches that were seen being played count."""
    was = {m["id"]: m for m in old if m["state"] in ("live", "ht")}
    out = {i: t for i, t in ended.items() if now - t < 86400}
    for m in new:
        if m["state"] == "ft" and m["id"] in was and str(m["id"]) not in out and now - m["ko"] < 4 * 3600:
            out[str(m["id"])] = now
    return out


def on_panel(matches, ended, at, now):
    """(matches to show, dimmed): the ones being played, by kick-off time. When none is, today's results
    for half an hour after the last one ended. An empty list leaves the panel to everything else."""
    by_ko = lambda ms: sorted(ms, key=lambda m: (m["ko"], m["id"]))
    playing = [m for m in matches if m["state"] in ("live", "ht") and now - m["ko"] < 6 * 3600]
    if playing:
        return ([], False) if now - at > DROP_S else (by_ko(playing), now - at > DIM_S)
    recent = {i for i, t in ended.items() if now - t < RESULTS_S}
    if not recent:
        return [], False
    return by_ko(m for m in matches if m["state"] == "ft" and (str(m["id"]) in recent or _day(m["ko"]) == _day(now))), False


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
