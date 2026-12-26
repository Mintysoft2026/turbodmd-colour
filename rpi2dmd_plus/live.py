"""Live info: weather (Open-Meteo, or OpenWeather with your own key), news (any RSS feed),
live football (football.py), the stock market (stocks.py) and a countdown. Each user brings their own keys; none are shipped."""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import VERSION, football, stocks

UA = "TurboDMD-Colour/" + VERSION

def wmo_text(c):
    c = int(c)
    if c == 0:
        return "CLEAR"
    if c <= 2:
        return "PARTLY CLOUDY"
    if c == 3:
        return "CLOUDY"
    if c in (45, 48):
        return "FOG"
    if 51 <= c <= 57:
        return "DRIZZLE"
    if 61 <= c <= 67:
        return "HEAVY RAIN" if c >= 65 else "RAIN"
    if 71 <= c <= 77:
        return "SNOW"
    if 80 <= c <= 82:
        return "SHOWERS"
    if c in (85, 86):
        return "SNOW SHOWERS"
    if c >= 95:
        return "THUNDER"
    return ""


def wmo_icon(c):
    """Icon name for a WMO weather code (drawn by screens.weather_icon)."""
    c = int(c)
    if c == 0:
        return "sun"
    if c <= 2:
        return "partsun"
    if c == 3 or c in (45, 48):
        return "cloud"
    if 71 <= c <= 77 or c in (85, 86):
        return "snow"
    if c >= 95:
        return "storm"
    return "rain"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def http_get(url, headers=None, timeout=12, redirect=True):
    h = {"User-Agent": UA}
    h.update(headers or {})
    req = urllib.request.Request(url, headers=h)
    opener = urllib.request.build_opener() if redirect else urllib.request.build_opener(_NoRedirect())
    with opener.open(req, timeout=timeout) as r:
        return r.read()


def err_text(e):
    if isinstance(e, urllib.error.HTTPError):
        if e.code in (401, 403):
            return "key refused (HTTP %d)" % e.code
        return "HTTP %d" % e.code
    if isinstance(e, urllib.error.URLError):
        return "no connection (%s)" % getattr(e, "reason", e)
    if isinstance(e, (ValueError, KeyError, TypeError, ET.ParseError)):
        return "unexpected reply"
    return str(e) or e.__class__.__name__


def now_hm():
    return time.strftime("%H:%M")


# ---------------- parsers (kept separate so they can be tested without the internet) ----------------
def parse_open_meteo(d):
    cur, daily, hourly = d["current"], d.get("daily", {}), d.get("hourly", {})
    return {
        "temp": float(cur["temperature_2m"]), "code": int(cur.get("weather_code", 0)),
        "wind": float(cur.get("wind_speed_10m", 0)),
        "hi": float((daily.get("temperature_2m_max") or [0])[0]),
        "lo": float((daily.get("temperature_2m_min") or [0])[0]),
        "rain": int((daily.get("precipitation_probability_max") or [0])[0] or 0),
        "hours": [float(v) for v in (hourly.get("temperature_2m") or [])[:24]],
        "hour_codes": [int(v) for v in (hourly.get("weather_code") or [])[:24]],
    }


def parse_openweather(d):
    m = d["main"]
    wid = int(d["weather"][0]["id"])
    code = 0 if wid == 800 else 2 if wid in (801, 802) else 3 if wid in (803, 804) else \
        45 if 700 <= wid < 800 else 71 if 600 <= wid < 700 else 95 if 200 <= wid < 300 else 61
    return {"temp": float(m["temp"]), "code": code, "wind": float(d.get("wind", {}).get("speed", 0)) * 2.237,
            "hi": float(m.get("temp_max", m["temp"])), "lo": float(m.get("temp_min", m["temp"])),
            "rain": 0, "hours": [], "hour_codes": []}


def parse_rss(data, limit=10):
    root = ET.fromstring(data)
    out = []
    for item in root.iter():
        tag = item.tag.split("}")[-1]
        if tag in ("item", "entry"):
            for ch in item:
                if ch.tag.split("}")[-1] == "title" and (ch.text or "").strip():
                    out.append(" ".join(ch.text.split()))
                    break
        if len(out) >= limit:
            break
    return out


# ---------------- the fetcher ----------------
class Live:
    PAGES = ["weather", "news", "stocks", "football", "countdown"]
    FETCHED = PAGES[:-1]
    # Request limits no setting can get round, so a source never restricts or locks out the
    # board's owner. EVERY: minutes between routine requests. GAP: the shortest time in seconds
    # between any two requests (changing a setting asks again, but never sooner than this).
    # DAY: the most requests in one day. When a limit is reached the board keeps showing the
    # data it already has, however old, until the source may be asked again.
    # Football and the stock market choose their own times (football.next_ask, stocks.next_ask);
    # EVERY is then only the wait after a failure.
    EVERY = {"weather": 15, "news": 20, "stocks": 15, "football": 5}
    GAP = {"weather": 300, "news": 300, "stocks": 60, "football": 60}
    DAY = {"weather": 150, "news": 100, "stocks": stocks.DAY_LIMIT, "football": 700}

    def __init__(self, settings, log, cache_path=None):
        self.s = settings
        self.log = log
        self.data = {}            # page -> parsed data
        self.err = {}             # page -> "ok at 12:00" or a problem
        self.next = {p: 0 for p in self.PAGES}
        self.last = {p: 0 for p in self.PAGES}        # when each source was last asked
        self.calls = {}                               # page -> [day, requests made that day]
        self.cache_path = cache_path
        self._load_cache()
        self.stock_fails, self.stock_err = 0, ""
        self.ticker_next = 0                # the index the ticker starts with next time
        self.wait = 0
        self.goal = lambda kind, match, side: None    # called for a goal or a red card while a match is on
        self._stop = threading.Event()
        self._kick = threading.Event()

    def feature(self, page):
        return bool(self.s["builtin_on"] and self.s["feat_" + page])

    def available(self, page):
        if not self.feature(page):
            return False
        if page == "countdown":
            from .timers import countdown_days
            return countdown_days(self.s["countdown_date"]) >= 0
        if page == "football":
            return bool(self.football_lines())
        if page == "stocks":
            return bool(self.stock_lines())
        return page in self.data

    # ---------------- what the screens show ----------------
    def matches(self):
        s = self.s
        d = self.data.get("football") or {}
        return football.wanted(d.get("matches", []), s["football_comps"], football.clean_teams(s["football_teams"]), s["football_only"])

    def football_lines(self, now=None):
        return football.lines(self.matches(), football.clean_teams(self.s["football_teams"]), time.time() if now is None else now)

    def symbols(self):
        return list(self.s["stocks_indices"]) + stocks.clean_shares(self.s["stocks_shares"])

    def quotes(self):
        d = self.data.get("stocks") or {}
        return [d[k] for k in self.symbols() if k in d]

    def stock_lines(self, now=None):
        d = self.data.get("stocks") or {}
        now = time.time() if now is None else now
        return [ln for ln in (stocks.line(k, d[k], now) for k in self.symbols() if k in d) if ln]

    def refetch_soon(self, pages=None):
        """A setting changed: ask those sources again as soon as their limits allow."""
        for p in (pages if pages is not None else list(self.next)):
            if p in self.next:
                self.next[p] = 0
        self._kick.set()

    # ---------------- request limits ----------------
    def _today(self, page, now):
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        c = self.calls.get(page)
        if not c or c[0] != day:
            c = self.calls[page] = [day, 0]
        return c

    def may_ask(self, page, now=None):
        """"" if the source may be asked now, otherwise why not."""
        now = time.time() if now is None else now
        if self._today(page, now)[1] >= self.DAY[page]:
            return "today's %d requests are used: showing saved data" % self.DAY[page]
        if now - self.last[page] < self.GAP[page]:
            return "asked a moment ago: showing saved data"
        return ""

    def _count(self, page, now):
        self.last[page] = now
        if page != "stocks":                  # that one counts each index and share as it asks
            self._today(page, now)[1] += 1
        self._save_cache()

    def _load_cache(self):
        """Data and request counts from before the restart, so a restart neither blanks a feed
        nor gives it a fresh day's allowance."""
        if not self.cache_path:
            return
        try:
            with open(self.cache_path) as f:
                d = json.load(f)
            self.data = {p: v for p, v in d.get("data", {}).items() if p in self.PAGES}
            self.calls = {p: [str(v[0]), int(v[1])] for p, v in d.get("calls", {}).items() if p in self.DAY}
            self.last.update({p: float(v) for p, v in d.get("last", {}).items() if p in self.last})
        except (OSError, ValueError, TypeError, IndexError, AttributeError):
            pass

    def _save_cache(self):
        if not self.cache_path:
            return
        try:
            tmp = self.cache_path + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"data": self.data, "calls": self.calls, "last": self.last}, f)
            os.replace(tmp, self.cache_path)
        except (OSError, TypeError, ValueError):
            pass

    def start(self):
        threading.Thread(target=self._run, name="live", daemon=True).start()

    def stop(self):
        self._stop.set()
        self._kick.set()

    def _run(self):
        while not self._stop.is_set():
            now = time.time()
            for page in self.FETCHED:
                if self.feature(page) and now >= self.next[page]:
                    self.poll(page, now)
            self._kick.wait(20)
            self._kick.clear()

    def poll(self, page, now=None):
        """Ask one source if its limits allow. Returns True if it was asked."""
        now = time.time() if now is None else now
        why = self.may_ask(page, now)
        if why:
            if page in self.data:
                self.err[page] = why
            self.next[page] = now + 60
            return False
        self._count(page, now)
        self.wait = 0                         # seconds the source asked for ("Retry-After")
        ok = self.fetch(page)
        every = self.EVERY[page]
        if ok:
            self.next[page] = max(now + self.wait,
                                  football.next_ask(self.matches(), now) if page == "football" else
                                  stocks.next_ask(self.quotes(), now) if page == "stocks" else now + every * 60)
        else:
            self.next[page] = now + max(min(every, 5) * 60 if page != "stocks" else every * 60, self.wait)
        if ok:
            self._save_cache()
        return True

    def fetch(self, page):
        try:
            getattr(self, "_fetch_" + page)()
            self.err[page] = "ok at " + now_hm()
            return True
        except Exception as e:
            msg = err_text(e)
            if isinstance(e, urllib.error.HTTPError) and e.code == 429:
                msg = "asked to wait: showing saved data"
                try:
                    self.wait = self.wait or min(86400, int(e.headers.get("Retry-After") or 0))
                except (TypeError, ValueError):
                    pass
            if self.err.get(page, "").startswith("ok") or page not in self.err or self.err[page] != msg:
                self.log.add("%s: %s" % (page.capitalize(), msg))
            self.err[page] = msg
            return False

    def _fetch_weather(self):
        s = self.s
        if s["openweather_key"]:
            q = urllib.parse.urlencode({"lat": s["weather_lat"], "lon": s["weather_lon"],
                                        "appid": s["openweather_key"], "units": "metric"})
            d = json.loads(http_get("https://api.openweathermap.org/data/2.5/weather?" + q))
            self.data["weather"] = parse_openweather(d)
            return
        q = urllib.parse.urlencode({
            "latitude": s["weather_lat"], "longitude": s["weather_lon"],
            "current": "temperature_2m,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "hourly": "temperature_2m,weather_code", "timezone": s["timezone"] or "Europe/London",
            "forecast_days": 2, "wind_speed_unit": "mph"})
        d = json.loads(http_get("https://api.open-meteo.com/v1/forecast?" + q))
        w = parse_open_meteo(d)
        # hourly from now on
        h = time.localtime().tm_hour
        w["hours"] = [float(v) for v in d.get("hourly", {}).get("temperature_2m", [])[h:h + 24]]
        self.data["weather"] = w

    def _fetch_news(self):
        heads = parse_rss(http_get(self.s["news_url"]))
        if not heads:
            raise ValueError("no headlines found")
        self.data["news"] = heads

    def _fetch_football(self):
        s, now = self.s, time.time()
        if not s["football_key"]:
            raise RuntimeError("needs a football-data.org key")
        old = self.data.get("football") or {}
        comps = [c for c in s["football_comps"] if c in football.CODES]
        today = time.strftime("%Y-%m-%d", time.localtime(now))
        # once a day (and after a change of competition) the week ahead; otherwise today and tomorrow
        wide = old.get("wide") != today or old.get("comps") != comps
        day = lambda n: time.strftime("%Y-%m-%d", time.gmtime(now + n * 86400))
        late = any(m["state"] in ("live", "ht") for m in old.get("matches", []))      # one still on after midnight
        q = {"dateFrom": day(-1 if late else 0), "dateTo": day(football.DAYS_AHEAD if wide else 1)}
        if comps:
            q["competitions"] = ",".join(comps)
        d = json.loads(http_get(football.URL + "?" + urllib.parse.urlencode(q), {"X-Auth-Token": s["football_key"]}))
        got = football.parse(d)
        before = old.get("matches", [])
        if not wide:                          # the days further ahead stay as the morning's look found them
            ids = {m["id"] for m in got}
            got += [m for m in before if m["id"] not in ids and m["ko"] > now + 86400]
        self.data["football"] = {"matches": got, "wide": today, "comps": comps, "at": now}
        if now - old.get("at", 0) < 600 and s["football_goals"]:         # never a goal from before a restart
            teams = football.clean_teams(s["football_teams"])
            for kind, m, side in football.news(before, football.wanted(got, comps, teams, s["football_only"])):
                self.goal(kind, m, side)

    def _fetch_stocks(self):
        """One request for each index or share. One that fails keeps its last figures and never
        holds up the others; it is shown dimmer after a while, and then not at all."""
        now, good, last = time.time(), 0, None
        asked = self.last.get("stocks") or now            # when this round began
        old, codes = self.data.get("stocks") or {}, self.symbols()
        data = {k: dict(old.get(k, {})) for k in codes}
        for n, k in enumerate(stocks.to_ask(codes, old, asked)):
            q = data[k]
            if getattr(last, "code", 0) == 429:
                q.setdefault("bad", now)                 # told to wait: leave the rest of this round
                continue
            c = self._today("stocks", now)
            if c[1] >= self.DAY["stocks"]:
                last = RuntimeError("today's %d requests are used: showing saved data" % self.DAY["stocks"])
                break
            if n:
                self._stop.wait(stocks.PAUSE_S)
            c[1] += 1
            try:
                data[k] = dict(stocks.parse(json.loads(http_get(stocks.url(k), stocks.HEADERS, 10, redirect=False))), at=asked)
                good += 1
            except Exception as e:
                last = e
                q.setdefault("bad", now)
                q["tries"] = q.get("tries", 0) + 1
                q["missing"] = isinstance(e, urllib.error.HTTPError) and e.code == 404
        self.data["stocks"] = data
        refused = isinstance(last, urllib.error.HTTPError) and last.code == 429
        if good or any("level" in q and not q.get("bad") for q in data.values()):
            self.stock_fails = 0
            self.wait = stocks.REFUSED_S if refused else 0
            if last and err_text(last) != self.stock_err:
                self.log.add("Stock market, some did not answer: " + err_text(last))
            self.stock_err = err_text(last) if last else ""
        else:
            self._save_cache()                           # so that "failing since" survives a restart
            self.stock_fails += 1
            self.wait = stocks.REFUSED_S if refused else \
                stocks.SLOW_S if self.stock_fails >= stocks.SLOW_AFTER else 0
            raise last or RuntimeError("nothing chosen")

    def stocks_silent(self):
        """The ones not on the panel because the service has not answered for them yet."""
        d, now = self.data.get("stocks") or {}, time.time()
        return [k for k in self.symbols() if k in d and not d[k].get("missing") and not stocks.line(k, d[k], now)]

    def stocks_missing(self):
        """Codes the service does not know."""
        d = self.data.get("stocks") or {}
        return [k for k in self.symbols() if d.get(k, {}).get("missing")]


def postcode_to_place(postcode):
    """UK postcode -> (lat, lon, place) using postcodes.io (free, no key)."""
    pc = urllib.parse.quote(postcode.replace(" ", ""))
    d = json.loads(http_get("https://api.postcodes.io/postcodes/" + pc))
    r = d["result"]
    place = (r.get("admin_district") or r.get("parish") or postcode).upper()
    return "%.4f" % r["latitude"], "%.4f" % r["longitude"], place


def outcode_to_place(outcode):
    """UK postcode district such as RG9 -> (lat, lon, place)."""
    d = json.loads(http_get("https://api.postcodes.io/outcodes/" + urllib.parse.quote(outcode.strip())))
    r = d["result"]
    place = ((r.get("admin_district") or [outcode])[0]).upper()
    return "%.4f" % r["latitude"], "%.4f" % r["longitude"], place
