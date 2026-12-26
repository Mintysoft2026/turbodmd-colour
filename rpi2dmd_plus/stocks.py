"""Stock market (2.10.0): the same feed as Mintyserver's, from the chart service behind Yahoo
Finance's own web pages. No key.

REPLACE THIS SOURCE BEFORE BOARDS ARE SOLD: it is not an official service, Yahoo gives no
permission for its use in a product, and it can change or stop without notice. Everything
that belongs to it is in this file, so another source can take its place.

Most of this is about not asking: every 15 minutes while a chosen market is open and for 20
minutes after it closes, then nothing until the next opening time. One that did not answer is
asked again, before the others, at the next quarter of an hour, whatever its market is doing."""
import math
import time
import urllib.parse

INDICES = [("^FTSE", "FTSE 100", "FTSE"), ("^FTMC", "FTSE 250", "FTSE250"), ("^IXIC", "Nasdaq", "NASDAQ"), ("^DJI", "Dow Jones", "DOW"),
           ("^GSPC", "S&P 500", "S&P 500"), ("^GDAXI", "DAX", "DAX"), ("^FCHI", "CAC 40", "CAC 40"), ("^N225", "Nikkei 225", "NIKKEI")]
SHORT = {c: s for c, _n, s in INDICES}
DEFAULT = ["^FTSE", "^FTMC", "^IXIC", "^DJI"]
MAX_INDICES, MAX_SHARES = 4, 2
DAY_LIMIT = 700                   # requests a day, one for each index or share
EVERY_S, SETTLE_S = 900, 1200
REFUSED_S = 1800                  # "too many requests": this long before asking again
SLOW_S, SLOW_AFTER = 6 * 3600, 4  # after four rounds with no answer
PAUSE_S = 1                       # between one request and the next
DIM_S, DROP_S = 1800, 24 * 3600   # failing this long: shown dimmer, then not shown
# the service turns away anything that does not look like a browser
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
           "Accept": "application/json"}


def clean_shares(text):
    """"vod.l, aapl" -> ["VOD.L", "AAPL"], as Yahoo writes them."""
    out = []
    for t in str(text or "").upper().replace(";", ",").replace(" ", ",").split(","):
        t = "".join(ch for ch in t if ch.isascii() and (ch.isalnum() or ch in ".-^="))[:16].strip(".-")
        if t and t not in out:
            out.append(t)
    return out[:MAX_SHARES]


def url(symbol):
    return "https://query1.finance.yahoo.com/v8/finance/chart/%s?range=1d&interval=1d" % urllib.parse.quote(symbol, safe="")


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def parse(d):
    """{"level", "pct", "open", "close"}: the level, its change on the day, and the day's trading hours."""
    m = d["chart"]["result"][0]["meta"]
    level = _num(m.get("regularMarketPrice"))
    if level is None:
        raise ValueError("no level")
    prev = _num(m.get("chartPreviousClose")) or _num(m.get("previousClose"))
    hours = (m.get("currentTradingPeriod") or {}).get("regular") or {}
    return {"level": level, "pct": (level - prev) / prev * 100 if prev else None,
            "open": _num(hours.get("start")), "close": _num(hours.get("end"))}


def line(symbol, q, now):
    """(name, "9483 +0.4", up 1 or down -1, dimmer), or None when it has failed for too long to show."""
    if "level" not in q:
        return None
    failing = now - q["bad"] if q.get("bad") else 0
    if failing > DROP_S:
        return None
    v, p = q["level"], q["pct"]
    text = ("%d" % round(v) if abs(v) >= 1000 else "%.2f" % v) + (" %+.1f%%" % p if p is not None else "")
    return SHORT.get(symbol, symbol.split(".")[0].lstrip("^"))[:8], text, 0 if not p else (1 if p > 0 else -1), failing > DIM_S


def _next_open(start, now):
    """The next weekday at the same opening time."""
    t = start
    while t <= now or time.gmtime(t).tm_wday >= 5:
        t += 86400
    return t


def failing(q):
    """It did not answer last time (not the same as a code the service does not know)."""
    return bool(q.get("bad") or "level" not in q) and not q.get("missing")


def to_ask(symbols, data, now):
    """The ones to ask in this round, those that did not answer last time first, so that the same
    ones never lose out each time the service has had enough. A closed market is left alone."""
    first, then, unknown = [], [], []
    for k in symbols:
        q = data.get(k, {})
        if q.get("missing"):
            unknown.append(k)
        elif failing(q):
            first.append(k)
        elif now >= next_ask([q], q.get("at", 0)) - 120:
            then.append(k)
    return first + then + unknown


def next_ask(quotes, now):
    times = []
    for q in quotes:
        o, c = q.get("open"), q.get("close")
        if failing(q) and q.get("tries", 0) < SLOW_AFTER:
            times.append(now + EVERY_S)
        elif not o or not c or failing(q):
            times.append(now + SLOW_S)
        elif o <= now < c + SETTLE_S:
            times.append(now + EVERY_S)
        else:
            times.append(_next_open(o, now) + 60)
    return min(times) if times else now + SLOW_S
