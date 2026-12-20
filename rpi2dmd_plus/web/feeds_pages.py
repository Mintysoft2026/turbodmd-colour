"""The Feeds pages (2.2.0). One rule for every page here: it fits a single phone screen with
no scrolling, so the pages are short stacks of rows and anything longer is split into
sub-pages. A row is either a way in (name, one status line, an arrow) or a feed (name,
status, a cog for its settings, and an ON/OFF button that never changes size).

  /feeds                      the menu
  /feeds/builtin              the board's own feeds          /feeds/group?g=sport
  /feeds/set?f=weather        one feed's settings (Save at the bottom left, then back)
  /feeds/source?src=m|h       readings sent by Mintyserver / Home Assistant, by group
  /feeds/readings?src=&g=     the single readings of one group
  /feeds/schedule             how often and how long
  /feeds/setup                colour of the feeds, Always show clock, Clock size
  /feeds/connection           the broker (Home Assistant setup / Mintyserver connection)
  /mintyserver                private, linked from nowhere: switches the Mintyserver feed on
"""
import urllib.parse

from .. import feed, gfx
from ..feed import DEFAULT_PREFIX, clean_prefix, group_name
from ..live import outcode_to_place, postcode_to_place
from ..timers import countdown_days

APP = "TurboDMD Colour"
PER_PAGE = 6                      # rows of readings on one phone screen
GAUGE_PER_PAGE = 5                # and on a page that also shows the 24 squares

_ICONS = {
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    "server": '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
    "home": '<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "link": '<path d="M5 12a7 7 0 0 1 14 0"/><path d="M8.5 15a3.5 3.5 0 0 1 7 0"/><path d="M12 18h.01"/><path d="M2 9a10 10 0 0 1 20 0"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5"/>',
    "news": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 8h10M7 12h10M7 16h6"/>',
    "ball": '<circle cx="12" cy="12" r="9"/><path d="M12 7.5l4 3-1.5 4.5h-5L8 10.5z"/>',
    "train": '<rect x="5" y="3" width="14" height="14" rx="3"/><path d="M5 11h14M8 21l2-4M16 21l-2-4M9 14h.01M15 14h.01"/>',
    "cal": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "music": '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    "bolt": '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    "car": '<path d="M3 13l2-6h14l2 6v5H3z"/><circle cx="7.5" cy="18" r="1.5"/><circle cx="16.5" cy="18" r="1.5"/>',
    "dot": '<circle cx="12" cy="12" r="3"/>',
    # a toothed cog wheel (2.5.0; the first one, a ring with spokes, read as a sun)
    "cog": '<path d="M9.9 4.9L10 2.2L14 2.2L14.1 4.9L15.5 5.5L17.6 3.7L20.3 6.4L18.5 8.5L19.1 9.9L21.8 10L21.8 14L19.1 14.1L18.5 15.5L20.3 17.6L17.6 20.3L15.5 18.5L14.1 19.1L14 21.8L10 21.8L9.9 19.1L8.5 18.5L6.4 20.3L3.7 17.6L5.5 15.5L4.9 14.1L2.2 14L2.2 10L4.9 9.9L5.5 8.5L3.7 6.4L6.4 3.7L8.5 5.5z"/><circle cx="12" cy="12" r="3"/>',
    "font": '<path d="M4 20l6-16h4l6 16M7 13h10"/>',
}


def svg(name):
    return ('<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">%s</svg>') % _ICONS.get(name, _ICONS["dot"])


def group_icon(name):
    n = name.lower()
    for words, icon in ((("power", "solar", "battery", "energy"), "bolt"), (("spotify", "music", "playing", "sonos"), "music"),
                        (("lexus", "fiat", "car", "tesla", "ev"), "car"), (("house", "home"), "home"),
                        (("weather",), "sun"), (("train", "rail", "tube"), "train")):
        if any(w in n for w in words):
            return icon
    return "dot"


# The board's own feeds. "group": the sub-page a feed lives on ("" = the first list).
BUILTIN = [
    {"k": "weather", "name": "Weather", "icon": "sun", "group": ""},
    {"k": "news", "name": "News", "icon": "news", "group": ""},
    {"k": "football", "name": "Football", "icon": "ball", "group": "sport"},
    {"k": "trains", "name": "UK trains", "icon": "train", "group": "travel"},
    {"k": "countdown", "name": "Countdown", "icon": "cal", "group": ""},
]
GROUPS = {"sport": ("Sport", "ball"), "travel": ("Travel", "train")}
ORDER = ["weather", "news", "@sport", "@travel", "countdown"]       # the first list, top to bottom
BY_KEY = {f["k"]: f for f in BUILTIN}


def routes(app, page, esc):
    s = app.settings

    # ---------------- what a built-in feed needs before it can be switched on ----------------
    def needs(k):
        """"" when the feed is fully set up, otherwise the few words shown beside its grey OFF."""
        if k == "weather":
            try:
                float(s["weather_lat"]), float(s["weather_lon"])
            except (TypeError, ValueError):
                return "Needs a place"
        elif k == "news":
            if not str(s["news_url"]).strip().lower().startswith(("http://", "https://")):
                return "Needs a feed address"
        elif k == "football":
            if not s["football_key"]:
                return "football-data.org · Enter key to enable"
            if not str(s["football_team"]).strip():
                return "Needs a team number"
        elif k == "trains":
            if not s["trains_key"]:
                return "Rail Data · Enter key to enable"
            if not s["trains_from"]:
                return "Needs a station"
        elif k == "countdown":
            if countdown_days(s["countdown_date"]) < 0:
                return "Needs a date"
        return ""

    def supplied_by(k):
        """A feed the owner already gets from Mintyserver or Home Assistant is greyed, but still
        listed so they can see the board has it built in. (No built-in feed has a second
        source yet: the first will be Now playing.)"""
        return ""

    def summary(k):
        if k == "weather":
            return s["weather_place"] or "%s, %s" % (s["weather_lat"], s["weather_lon"])
        if k == "news":
            host = urllib.parse.urlsplit(str(s["news_url"])).netloc
            return "BBC News" if "bbc" in host else (host or "News")
        if k == "football":
            return "Team %s" % s["football_team"]
        if k == "trains":
            return "From %s%s" % (s["trains_from"], " to %s" % s["trains_to"] if s["trains_to"] else "")
        if k == "countdown":
            return "%s · %s" % (s["countdown_name"], s["countdown_date"])
        return ""

    def state(k):
        """sup (greyed, supplied elsewhere), na (grey OFF, needs setting up), on or off."""
        if supplied_by(k):
            return "sup"
        if needs(k):
            return "na"
        return "on" if s["feat_" + k] else "off"

    def status(k):
        """(text, css class) for a built-in feed's status line."""
        sup, need = supplied_by(k), needs(k)
        if sup:
            return "Supplied by " + sup, ""
        if need:
            return need, ""
        e = app.live.err.get(k, "")
        if s["feat_" + k] and e and not e.startswith("ok"):
            return e[:1].upper() + e[1:], "st-bad" if k not in app.live.data else ""
        return summary(k), ""

    # ---------------- the pieces of a page ----------------
    def frame(title, back, inner, msg=""):
        b = '<a class=back href="%s">&lsaquo; %s</a>' % (esc(back[0]), esc(back[1])) if back else ""
        m = '<div class="banner warn">%s</div>' % esc(msg) if msg else ""
        return page(title, b + "<div class=title>%s</div>%s%s" % (esc(title), m, inner), "/feeds", one=True)

    def nav_row(icon, name, st, href, cls=""):
        return ('<a class=srow href="%s"><span class=ic>%s</span><span class=tx><b>%s</b><span class="%s">%s</span></span>'
                '<span class=go>&rsaquo;</span></a>') % (esc(href), svg(icon), esc(name), cls, esc(st))

    def onoff(st, key, back):
        if st in ("na", "sup"):
            return '<button class="oo na" disabled>OFF</button>'
        return ('<form method=post action=/feeds/toggle><input type=hidden name=k value="%s"><input type=hidden name=back value="%s">'
                '<button class="oo %s">%s</button></form>') % (esc(key), esc(back), st, "ON" if st == "on" else "OFF")

    def feed_row(icon, name, st, cog, state_, key, back, cls=""):
        ic = "<span class=ic>%s</span>" % svg(icon) if icon else ""
        if not cog:
            c = ""
        elif state_ == "sup":
            c = "<span class='cogb na'>%s</span>" % svg("cog")
        else:
            c = '<a class=cogb href="%s" title="Settings" aria-label="%s settings">%s</a>' % (esc(cog), esc(name), svg("cog"))
        return ('<div class="srow%s">%s<span class=tx><b>%s</b><span class="%s">%s</span></span>%s%s</div>') % (
            " sup" if state_ == "sup" else "", ic, esc(name), cls, esc(st), c, onoff(state_, key, back))

    def info(html_text):
        """The round "i": everything that explains is hidden until it is pressed."""
        return "<details class=inf><summary aria-label='More information'>i</summary><div>%s</div></details>" % html_text

    def field(label, name, value, typ="text", extra="", hint=""):
        return '<label><span>%s</span><input type=%s name="%s" value="%s" %s>%s</label>' % (
            label, typ, esc(name), esc(value), extra, hint)

    def key_field(label, name):
        is_set = bool(s[name])
        return ('<label><span>%s%s</span><input type=password name="%s" autocomplete=new-password placeholder="%s"></label>') % (
            label, ' &nbsp;<label class=clr><input type=checkbox name="%s__clear" value=1> clear</label>' % esc(name) if is_set else "",
            esc(name), "saved: leave blank to keep" if is_set else "not set")

    def save_key(req, c, name):
        if req.form.get(name + "__clear") == "1":
            c[name] = ""
        elif req.form.get(name):
            c[name] = req.form[name].strip()

    SAVE = "<div class=savebar><button class=big>Save</button></div>"

    def paged(rows, req, base, per=PER_PAGE):
        """Rows that would run off the screen are split over pages, with a way on and back."""
        try:
            p = max(0, int(req.arg("p", "0")))
        except ValueError:
            p = 0
        if len(rows) <= per + 1:
            return "".join(rows)
        last = (len(rows) - 1) // per
        p = min(p, last)
        out = "".join(rows[p * per:(p + 1) * per])
        nxt = p + 1 if p < last else 0
        out += ('<a class=srow href="%s&p=%d"><span class=tx><b>%s</b><span>Page %d of %d</span></span><span class=go>&rsaquo;</span></a>'
                % (esc(base), nxt, "More" if p < last else "Back to the first", p + 1, last + 1))
        return out

    # ---------------- connection ----------------
    def conn_title():
        if s["use_ha"]:
            return "Home Assistant setup"
        return "Mintyserver connection" if s["feat_feed"] else "Home Assistant"

    def conn_status():
        """(text, css class)"""
        if not s["use_ha"] and not s["feat_feed"]:
            return "Not used", ""
        if not s["feat_mqtt"]:
            return "Switched off", "st-bad"
        if app.mqtt.connected:
            return "Connected to %s" % s["mqtt_host"], "st-ok"
        return "Not connected", "st-bad"

    def source_status(src):
        on, n = app.feed.on_of(src)
        txt = "%d of %d on" % (on, n) if n else "No readings yet"
        if src == "m":
            if not app.mqtt.connected:
                return "Not connected", "st-bad"
            if app.feed.server == "offline":
                return "Mintyserver offline · " + txt, "st-bad"
            return ("Mintyserver online · " if app.feed.server == "online" else "") + txt, "st-ok" if app.feed.server == "online" else ""
        return txt, ""

    # ---------------- /feeds ----------------
    def menu(req):
        on = sum(1 for f in BUILTIN if state(f["k"]) == "on")
        rows = nav_row("grid", APP + " built-in feeds", "%d of %d switched on" % (on, len(BUILTIN)), "/feeds/builtin")
        if s["feat_feed"]:
            rows += nav_row("server", "Mintyserver feeds", source_status("m")[0], "/feeds/source?src=m", source_status("m")[1])
        if s["use_ha"]:
            rows += nav_row("home", "Home Assistant feeds", source_status("h")[0], "/feeds/source?src=h", source_status("h")[1])
        every = float(s["info_every_min"] or 0)
        sched = ("Every %g minute%s" % (every, "" if every == 1 else "s") if every > 0 else "Only when asked") + \
            " · %g seconds each" % float(s["info_secs"])
        rows += nav_row("clock", "Feed display schedule", sched, "/feeds/schedule")
        colours = {"follow": "Clock colour", "mixed": "Mixed colours", "red": "Red only"}.get(s["info_colours"], "Clock colour")
        rows += nav_row("cog", "Feeds setup", "%s · %s" % (colours, "%s clock always shown" % s["corner_clock_size"].capitalize()
                                                         if s["always_clock"] else "Clock not shown"), "/feeds/setup")
        cs = conn_status()
        rows += nav_row("link", conn_title(), cs[0], "/feeds/connection", cs[1])
        return frame("Feeds", None, "<div class=stack>%s</div>" % rows)

    # ---------------- built-in feeds ----------------
    def builtin_row(k, back):
        f = BY_KEY[k]
        st = status(k)
        return feed_row(f["icon"], f["name"], st[0], "/feeds/set?f=" + k, state(k), "b:" + k, back, st[1])

    def builtin(req):
        rows = ""
        for item in ORDER:
            if not item.startswith("@"):
                rows += builtin_row(item, "/feeds/builtin")
                continue
            g = item[1:]
            words = {"on": "on", "off": "off", "na": "needs setting up", "sup": "supplied elsewhere"}
            parts = ["%s · %s" % (f["name"], words[state(f["k"])]) for f in BUILTIN if f["group"] == g]
            rows += nav_row(GROUPS[g][1], GROUPS[g][0], ", ".join(parts), "/feeds/group?g=" + g)
        return frame(APP + " built-in feeds", ("/feeds", "Feeds"), "<div class=stack>%s</div>" % rows)

    def group(req):
        g = req.arg("g")
        if g not in GROUPS:
            return ("redirect", "/feeds/builtin")
        back = "/feeds/group?g=" + g
        rows = "".join(builtin_row(f["k"], back) for f in BUILTIN if f["group"] == g)
        return frame(GROUPS[g][0], ("/feeds/builtin", "Built-in feeds"), "<div class=stack>%s</div>" % rows)

    def parent(k):
        g = BY_KEY[k]["group"]
        return ("/feeds/group?g=" + g, GROUPS[g][0]) if g else ("/feeds/builtin", "Built-in feeds")

    def feed_form(k):
        if k == "weather":
            return ('<div class=two>%s<label><span>&nbsp;</span><button class=alt name=a value=postcode>Look up</button></label></div>%s'
                    '<div class=two>%s%s</div><div class=two>%s<label class=col><span>Text colour</span><input type=color name=weather_text_colour value="%s"></label></div>') % (
                field("UK postcode", "weather_postcode", s["weather_postcode"]),
                field("Place name", "weather_place", s["weather_place"], extra="maxlength=12"),
                field("Latitude", "weather_lat", s["weather_lat"]), field("Longitude", "weather_lon", s["weather_lon"]),
                key_field("OpenWeather key (optional)" + info(
                    "Leave this blank and the board uses Open-Meteo, which is free and needs no key. "
                    "<b>Look up</b> fills in the place from a UK postcode or a district such as RG9. "
                    "The text colour is used when Display colours are set to Mixed."), "openweather_key"),
                esc(gfx.rgb_hex(gfx.hex_rgb(s["weather_text_colour"]))))
        if k == "news":
            return field("Feed address" + info("Any RSS feed. The board starts with BBC News."), "news_url", s["news_url"], "url")
        if k == "football":
            return key_field("football-data.org key" + info(
                "A free key from football-data.org. Team number: for example 57 Arsenal, 64 Liverpool, 65 Man City, "
                "66 Man Utd, 61 Chelsea, 73 Spurs."), "football_key") + \
                field("Team number", "football_team", s["football_team"], "text", "inputmode=numeric")
        if k == "trains":
            return key_field("Rail Data key" + info(
                "A free key from the Rail Data Marketplace (raildata.org.uk), Live Departure Board. "
                "Stations are three-letter codes such as PAD or RDG."), "trains_key") + \
                "<div class=two>%s%s</div>" % (field("From station", "trains_from", s["trains_from"], extra="maxlength=3"),
                                               field("To (optional)", "trains_to", s["trains_to"], extra="maxlength=3")) + \
                field("Trains to show", "trains_rows", s["trains_rows"], "number", "min=1 max=8")
        if k == "countdown":
            return field("Counting down to", "countdown_name", s["countdown_name"], extra="maxlength=16") + \
                field("Date", "countdown_date", s["countdown_date"], "date")
        return ""

    def feed_set(req):
        k = req.arg("f")
        if k not in BY_KEY:
            return ("redirect", "/feeds/builtin")
        msg = ""
        if req.method == "POST":
            f, c = req.form, {}
            keys = {"weather": ("weather_postcode", "weather_place", "weather_lat", "weather_lon"), "news": ("news_url",),
                    "football": ("football_team",), "trains": ("trains_from", "trains_to"),
                    "countdown": ("countdown_name", "countdown_date")}[k]
            for name in keys:
                if name in f:
                    c[name] = f[name].strip()
            for name in ("weather_place", "countdown_name", "trains_from", "trains_to"):
                if name in c:
                    c[name] = c[name].upper()
            if k == "weather":
                save_key(req, c, "openweather_key")
                if "weather_text_colour" in f:
                    c["weather_text_colour"] = gfx.rgb_hex(gfx.hex_rgb(f["weather_text_colour"]))
                if f.get("a") == "postcode" and c.get("weather_postcode"):
                    pc = c["weather_postcode"]
                    try:
                        lat, lon, place = (postcode_to_place if len(pc.replace(" ", "")) > 4 else outcode_to_place)(pc)
                        c.update(weather_lat=lat, weather_lon=lon, weather_place=place)
                    except Exception as e:
                        msg = "Couldn't look up %s: %s" % (pc, e)
            elif k == "football":
                save_key(req, c, "football_key")
            elif k == "trains":
                save_key(req, c, "trains_key")
                try:
                    c["trains_rows"] = max(1, min(8, int(float(f.get("trains_rows", 3)))))
                except ValueError:
                    pass
            s.update(c)
            if needs(k) and s["feat_" + k]:
                s.update({"feat_" + k: False})        # no longer fully set up: back to a grey OFF
            if f.get("a") != "postcode" and not msg:
                return ("redirect", parent(k)[0])
        body = '<form method=post action="/feeds/set?f=%s" class=f>%s%s</form>' % (k, feed_form(k), SAVE)
        return frame(BY_KEY[k]["name"], parent(k), body, msg)

    # ---------------- readings sent to the board ----------------
    def gauge(req):
        """Two rows of twelve squares: one fills for each reading switched on."""
        n = app.feed.chosen()
        full = n >= feed.MAX_SHOWN
        sq = "".join('<i class="%s"></i>' % (("f full" if full else "f") if i < n else "") for i in range(feed.MAX_SHOWN))
        msg = ('<div class=fullmsg>No more space. Switch off one or more readings before trying to add more.</div>'
               if req.arg("full") else "")
        return '<div class=gauge>%s<div class=gcap><b>%d of %d</b> readings chosen</div><div class=gsq>%s</div></div>' % (
            msg, n, feed.MAX_SHOWN, sq)

    def source(req):
        src = "h" if req.arg("src") == "h" else "m"
        if not app.feed.source_on(src):
            return ("redirect", "/feeds")
        base = "/feeds/source?src=" + src
        rows = []
        for g, name, pcs in app.feed.groups(src):
            shown = sum(1 for p in pcs if p["key"] not in s["feed_items_off"])
            st = "%d of %d reading%s shown" % (shown, len(pcs), "" if len(pcs) == 1 else "s")
            rows.append(feed_row(group_icon(name), name, st, "/feeds/readings?src=%s&g=%s" % (src, urllib.parse.quote(g.split(":", 1)[1])),
                                 "off" if g in s["feed_groups_off"] else "on", "g:" + g, base + "&p=" + req.arg("p", "0")))
        who = "Home Assistant" if src == "h" else "Mintyserver"
        if rows:
            inner = "<div class=stack>%s</div>" % paged(rows, req, base, GAUGE_PER_PAGE) + gauge(req)
        else:
            inner = "<p class=note>No readings have arrived from %s yet.</p>" % who
        return frame(who + " feeds", ("/feeds", "Feeds"), inner)

    def readings(req):
        src = "h" if req.arg("src") == "h" else "m"
        g = src + ":" + req.arg("g").lower()
        who = "Home Assistant" if src == "h" else "Mintyserver"
        found = [x for x in app.feed.groups(src) if x[0] == g]
        if not found:
            return ("redirect", "/feeds/source?src=" + src)
        base = "/feeds/readings?src=%s&g=%s" % (src, urllib.parse.quote(req.arg("g").lower()))
        rows = []
        for p in found[0][2]:
            st = p["text"] + (" · old reading" if app.feed.stale(p) else "")
            rows.append(feed_row("", p["label"].title(), st, "", "off" if p["key"] in s["feed_items_off"] else "on",
                                 "i:" + p["key"], base + "&p=" + req.arg("p", "0")))
        return frame(found[0][1], ("/feeds/source?src=" + src, who + " feeds"), "<div class=stack>%s</div>" % paged(rows, req, base, GAUGE_PER_PAGE) + gauge(req))

    # ---------------- ON/OFF buttons ----------------
    def toggle(req):
        k = req.form.get("k", "")
        back = req.form.get("back", "/feeds")
        if not back.startswith(("/feeds", "/mintyserver")) or "//" in back or "\n" in back or "\r" in back:
            back = "/feeds"
        if req.method != "POST":
            return ("redirect", back)

        def flip(name, value):
            cur = list(s[name])
            if value in cur:
                cur.remove(value)
            else:
                cur.append(value)
            s.update({name: cur[-feed.MAX_KNOWN:]})

        if k.startswith("b:") and k[2:] in BY_KEY:
            f = k[2:]
            if state(f) in ("on", "off"):
                s.update({"feat_" + f: not s["feat_" + f]})
        elif k[:2] in ("g:", "i:") and k[2:4] in ("m:", "h:"):
            name, value = ("feed_groups_off", k[2:][:80]) if k[0] == "g" else ("feed_items_off", k[2:][:120])
            if value in s[name] and not app.feed.room_for(k[0], value):      # switching on, and no square left
                return ("redirect", back + ("&" if "?" in back else "?") + "full=1")
            flip(name, value)
        elif k == "clock":
            s.update({"always_clock": not s["always_clock"]})
        elif k == "ha":
            s.update({"use_ha": not s["use_ha"]})
        elif k == "mqtt":
            s.update({"feat_mqtt": not s["feat_mqtt"]})
        elif k == "mintyserver":
            s.update({"feat_feed": not s["feat_feed"]})
        return ("redirect", back)

    # ---------------- schedule ----------------
    def schedule(req):
        if req.method == "POST":
            if req.form.get("a") == "now":
                app.engine.show_info_now()
                return ("redirect", "/feeds/schedule")
            c = {}
            try:
                c["info_every_min"] = max(0, min(1440, int(float(req.form.get("info_every_min", 2)))))
            except ValueError:
                pass
            try:
                c["info_secs"] = max(3.0, min(600.0, float(req.form.get("info_secs", 10))))
            except ValueError:
                pass
            s.update(c)
            return ("redirect", "/feeds")
        body = ('<form method=post action=/feeds/schedule class=f>%s%s'
                '<p><button class=alt name=a value=now formnovalidate>Show the feeds now</button></p>%s</form>') % (
            field("Show all the switched-on feeds every &hellip; minutes (0 = only when asked)", "info_every_min",
                  "%g" % float(s["info_every_min"] or 0), "number", "min=0 max=1440 step=1 inputmode=numeric"),
            field("Show each feed for &hellip; seconds (any number from 3 to 600)", "info_secs", "%g" % float(s["info_secs"]),
                  "number", "min=3 max=600 step=any inputmode=decimal"), SAVE)
        return frame("Feed display schedule", ("/feeds", "Feeds"), body)

    # ---------------- setup: colours and the always-on clock ----------------
    def opt_select(label, name, items, cur):
        return "<label><span>%s</span><select name=%s>%s</select></label>" % (label, name, "".join(
            '<option value="%s"%s>%s</option>' % (v, " selected" if v == cur else "", esc(n)) for v, n in items))

    def setup(req):
        if req.method == "POST":
            c = {}
            if req.form.get("info_colours") in ("follow", "mixed", "red"):
                c["info_colours"] = req.form["info_colours"]
            if req.form.get("clock_size") in ("regular", "large"):
                c["corner_clock_size"] = req.form["clock_size"]
            s.update(c)
            return ("redirect", "/feeds")
        row = feed_row("clock", "Always show clock", "A small red clock at the top right of feeds and animations", "",
                       "on" if s["always_clock"] else "off", "clock", "/feeds/setup")
        body = '<div class=stack>%s</div><form method=post action=/feeds/setup class=f>%s%s%s</form>' % (
            row,
            opt_select("Clock size", "clock_size", [("regular", "Regular"), ("large", "Large")], s["corner_clock_size"]),
            opt_select("Colour of the feeds" + info("Mixed gives names and readings their own colours. Readings sent with a level "
                                                    "keep green, amber and red unless you choose Red only. Warnings such as late "
                                                    "trains always stay red."),
                       "info_colours", [("follow", "Follow the clock colour"), ("mixed", "Mixed"), ("red", "Red only")], s["info_colours"]),
            SAVE)
        return frame("Feeds setup", ("/feeds", "Feeds"), body)

    # ---------------- connection ----------------
    def connection(req):
        if req.method == "POST":
            f, c = req.form, {}
            for name in ("mqtt_host", "mqtt_user"):
                if name in f:
                    c[name] = f[name].strip()
            try:
                c["mqtt_port"] = max(1, min(65535, int(float(f.get("mqtt_port", 1883)))))
            except ValueError:
                pass
            save_key(req, c, "mqtt_password")
            if c.get("mqtt_host") and (s["use_ha"] or s["feat_feed"]):
                c["feat_mqtt"] = True
            s.update(c)
            return ("redirect", "/feeds")
        cs = conn_status()
        used = s["use_ha"] or s["feat_feed"]
        why = app.mqtt.last_error if cs[0] == "Not connected" else ""       # the reason, so nobody has to look in Diagnostics
        pill = '<span class="pill %s">%s</span>' % ("ok" if cs[1] == "st-ok" else "bad" if cs[1] == "st-bad" else "",
                                                     esc(cs[0] + (": " + why[:60] if why else "")))
        about = info(
            "This is the MQTT broker the board connects to: Home Assistant's Mosquitto add-on%s. "
            "In Home Assistant install the Mosquitto broker add-on and the MQTT integration, make a Home Assistant user for the "
            "board, and enter that user's name and password here. The board then appears by itself under Settings, Devices. "
            "Home Assistant can also send readings for the panel: publish each one, retained, to "
            "<b>%s/feed/&lt;name&gt;</b> in the format in the README, and it appears under Home Assistant feeds. "
            "The board only listens. It never asks for a reading." % (
                ", or Mosquitto on the computer that runs Mintyserver" if s["feat_feed"] else "", esc(app.mqtt.base)))
        rows = feed_row("home", "Use with Home Assistant", "Do you want to use your %s with Home Assistant?" % APP, "",
                        "on" if s["use_ha"] else "off", "ha", "/feeds/connection")
        form = ""
        if used:
            rows += feed_row("link", "Connection", "The board connects to the broker below", "",
                             "on" if s["feat_mqtt"] else "off", "mqtt", "/feeds/connection")
            form = ('<form method=post action=/feeds/connection class=f><div class=two><label style="flex:2"><span>Broker address</span>'
                    '<input name=mqtt_host value="%s" autocapitalize=off></label>%s</div><div class=two>%s%s</div>%s</form>') % (
                esc(s["mqtt_host"]), field("Port", "mqtt_port", s["mqtt_port"], "number", "min=1 max=65535"),
                field("User name", "mqtt_user", s["mqtt_user"], extra="autocapitalize=off autocomplete=off"),
                key_field("Password", "mqtt_password"), SAVE)
        return frame(conn_title(), ("/feeds", "Feeds"), "<p class=pillrow>%s%s</p><div class=stack>%s</div>%s" % (pill, about, rows, form))

    # ---------------- /mintyserver: private, linked from nowhere ----------------
    def mintyserver(req):
        if req.method == "POST":
            p = clean_prefix(req.form.get("feed_prefix", "")) or DEFAULT_PREFIX
            s.update({"feed_prefix": p})
            return ("redirect", "/mintyserver")
        warn = ('<div class="banner warn skull"><b>Caution - Do not activate MintyServer! Doing so could cause irreparable damage '
                "to your screen. Don't say you weren't warned!!</b><div class=flag>&#x1F3F4;&#x200D;&#x2620;&#xFE0F;</div></div>")
        row = feed_row("server", "Mintyserver", "Readings sent by Mintyserver", "", "on" if s["feat_feed"] else "off",
                       "mintyserver", "/mintyserver")
        form = '<form method=post action=/mintyserver class=f>%s%s</form>' % (
            field("Feed topic", "feed_prefix", s["feed_prefix"], extra="autocapitalize=off"), SAVE)
        return frame("Mintyserver", ("/feeds", "Feeds"), warn + "<div class=stack>%s</div>%s" % (row, form))

    return {
        "/feeds": (menu, False), "/feeds/builtin": (builtin, False), "/feeds/group": (group, False),
        "/feeds/set": (feed_set, False), "/feeds/source": (source, False), "/feeds/readings": (readings, False),
        "/feeds/toggle": (toggle, False), "/feeds/schedule": (schedule, False), "/feeds/connection": (connection, False), "/feeds/setup": (setup, False),
        "/mintyserver": (mintyserver, False), "/features": (lambda req: ("redirect", "/feeds"), False),
    }
