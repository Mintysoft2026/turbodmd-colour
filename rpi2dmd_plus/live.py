"""Live info: weather (Open-Meteo, or OpenWeather with your own key), news (any RSS feed),
football (football-data.org), trains (Rail Data Marketplace Live Departure Board) and a
countdown. Each user brings their own keys; none are shipped."""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import VERSION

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


def http_get(url, headers=None, timeout=12):
    h = {"User-Agent": UA}
    h.update(headers or {})
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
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


def _tla(t):
    return (t.get("tla") or t.get("shortName") or t.get("name") or "?").upper()[:10]


def _when(iso, with_time):
    try:
        t = time.strptime(iso[:16], "%Y-%m-%dT%H:%M")
        import calendar
        lt = time.localtime(calendar.timegm(t))
        return time.strftime("%a %d %b %H:%M" if with_time else "%a %d %b", lt).upper()
    except (ValueError, TypeError):
        return ""


def parse_football(d):
    last = nxt = None
    for m in d.get("matches", []):
        st = m.get("status", "")
        sc = (m.get("score") or {}).get("fullTime") or {}
        line = "%s %s-%s %s" % (_tla(m["homeTeam"]), sc.get("home") or 0, sc.get("away") or 0, _tla(m["awayTeam"]))
        if st == "FINISHED":
            last = {"text": line, "when": _when(m.get("utcDate", ""), False),
                    "home_crest": m["homeTeam"].get("crest", ""), "away_crest": m["awayTeam"].get("crest", "")}
        elif nxt is None and st in ("SCHEDULED", "TIMED", "IN_PLAY", "PAUSED"):
            live = st in ("IN_PLAY", "PAUSED")
            nxt = {"text": line if live else "%s V %s" % (_tla(m["homeTeam"]), _tla(m["awayTeam"])),
                   "when": "LIVE" if live else _when(m.get("utcDate", ""), True),
                   "home_crest": m["homeTeam"].get("crest", ""), "away_crest": m["awayTeam"].get("crest", "")}
    if not last and not nxt:
        raise ValueError("no matches")
    return {"last": last, "next": nxt}


def parse_trains(d, rows=3):
    out = []
    for s in (d.get("trainServices") or [])[:rows]:
        dest = (s.get("destination") or [{}])[0].get("locationName", "?")
        out.append({"std": s.get("std", ""), "etd": s.get("etd", ""), "plat": s.get("platform") or "",
                    "dest": dest.upper()})
    if d.get("locationName") is None:
        raise ValueError("no station")
    return {"station": d["locationName"].upper(), "trains": out}


# ---------------- the fetcher ----------------
class Live:
    PAGES = ["weather", "news", "football", "trains", "countdown"]

    def __init__(self, settings, log):
        self.s = settings
        self.log = log
        self.data = {}            # page -> parsed data
        self.err = {}             # page -> "ok at 12:00" or a problem
        self.next = {p: 0 for p in self.PAGES}
        self.crest_cache = {}
        self._stop = threading.Event()
        self._kick = threading.Event()

    def feature(self, page):
        return bool(self.s["feat_" + page])

    def available(self, page):
        if not self.feature(page):
            return False
        if page == "countdown":
            from .timers import countdown_days
            return countdown_days(self.s["countdown_date"]) >= 0
        return page in self.data

    def refetch_soon(self):
        for p in self.next:
            self.next[p] = 0
        self._kick.set()

    def start(self):
        threading.Thread(target=self._run, name="live", daemon=True).start()

    def stop(self):
        self._stop.set()
        self._kick.set()

    def _run(self):
        while not self._stop.is_set():
            now = time.time()
            for page in ("weather", "news", "football", "trains"):
                if self.feature(page) and now >= self.next[page]:
                    ok = self.fetch(page)
                    every = {"weather": 15, "news": 20, "football": 30, "trains": 2}[page]
                    self.next[page] = time.time() + (every if ok else min(every, 5)) * 60
            self._kick.wait(20)
            self._kick.clear()

    def fetch(self, page):
        try:
            getattr(self, "_fetch_" + page)()
            self.err[page] = "ok at " + now_hm()
            return True
        except Exception as e:
            msg = err_text(e)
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
        if not self.s["football_key"]:
            raise RuntimeError("needs a football-data.org key")
        d = json.loads(http_get("https://api.football-data.org/v4/teams/%s/matches" % urllib.parse.quote(str(self.s["football_team"])),
                                {"X-Auth-Token": self.s["football_key"]}))
        self.data["football"] = parse_football(d)

    def _fetch_trains(self):
        s = self.s
        if not s["trains_key"] or not s["trains_from"]:
            raise RuntimeError("needs a Rail Data key and a station code")
        rows = max(1, min(8, int(s["trains_rows"] or 3)))
        url = "%s/GetDepartureBoard/%s?numRows=%d" % (s["trains_base"], urllib.parse.quote(s["trains_from"].upper()[:3]), rows)
        if s["trains_to"]:
            url += "&filterCrs=%s&filterType=to" % urllib.parse.quote(s["trains_to"].upper()[:3])
        d = json.loads(http_get(url, {"x-apikey": s["trains_key"]}))
        self.data["trains"] = parse_trains(d, rows)

    def crest(self, url, size):
        """A team crest (PNG) shrunk to size, or None. SVG crests can't be drawn."""
        if not url or url.lower().endswith(".svg"):
            return None
        key = (url, size)
        if key not in self.crest_cache:
            try:
                import io
                from PIL import Image
                im = Image.open(io.BytesIO(http_get(url, timeout=8))).convert("RGBA")
                im.thumbnail(size)
                self.crest_cache[key] = im
            except Exception:
                self.crest_cache[key] = None
        return self.crest_cache[key]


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
