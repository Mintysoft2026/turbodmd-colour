"""The Feeds pages (2.2.0; 2.10.0: three rows, and Home Assistant set up on its own page). One
rule for every page here: it fits a single phone screen with no scrolling, so the pages are
short stacks of rows and anything longer is split into sub-pages. A row is either a way in
(name, one status line, an arrow) or a feed (name, status, a cog for its settings, an ON/OFF
button that never changes size and, for Home Assistant, a bin).

  /feeds                      the menu
  /feeds/builtin              the board's own feeds
  /feeds/set?f=weather        one feed's settings
  /feeds/source?src=m|h       readings from Mintyserver / Home Assistant, by group. For Home
                              Assistant it is also the switch and the set-up, until it is linked
  /feeds/readings?src=&g=     the single readings of one group
  /feeds/reading?i=           one Home Assistant reading: its name on the panel
  /feeds/connection?src=m|h   Connection information: the broker, or Home Assistant's address
  /mintyserver                private, linked from nowhere: switches the Mintyserver feed on
"""
import base64
import io
import json
import time
import urllib.parse

from PIL import Image

from .. import feed, fonts, gfx, ha, order, sonos, spotify
from ..feed import DEFAULT_PREFIX, clean_prefix
from ..live import find_places, panel_place
from ..screens import CountdownScreen, NewsScreen, PlayingScreen, WeatherScreen, corner_fit, corner_size, draw_corner_clock
from ..timers import countdown_days

APP = "TurboDMD Colour"
GAUGE_PER_PAGE = 5                # rows of readings on a phone screen that also shows the 24 squares
BUTTON_PER_PAGE = 4               # and with a button or a search box as well
GROUPS_PER_PAGE = 6               # Mintyserver's groups, in lower rows: seven fit when there is no Previous and Next
SEARCH_FROM = 12                  # a group with more readings than this gets a search box


def already(req, now):
    """The page says how an ON/OFF button should stand (on=1 or 0), so a press that arrives twice
    changes nothing. Without it the button just changes over."""
    return now is not None and "on" in req.form and now == (req.form["on"] == "1")


UNDO_S = 10                       # how long the strip with Undo stays on the page
UNDO_LATE_S = 60                  # and how late a press on it still counts


def set_undo(app, kind, what, back, do):
    """A bin removed something: remember how to put it back. Only the last one can be undone."""
    app.undo = {"kind": kind, "what": what, "back": back, "do": do, "at": time.time()}


def undo_bar(app, esc, kind):
    """"Energy removed  Undo", over the bottom of the page for ten seconds."""
    u = app.undo
    left = u["at"] + UNDO_S - time.time() if u and u["kind"] == kind else 0
    if left <= 0:
        return ""
    return ('<div class=undo id=un><b>%s removed</b><form method=post action=/undo><button>Undo</button></form></div>'
            '<script>setTimeout(function(){var u=document.getElementById("un");if(u)u.remove()},%d)</script>') % (esc(u["what"]), left * 1000)


def pager(esc, base, p, last):
    """Previous, "Page 2 of 5", Next: the last row of every list that runs over pages. base ends in ? or &."""
    def go(to, name):
        return '<a class="btn alt" href="%sp=%d">%s</a>' % (esc(base), to, name) if 0 <= to <= last else '<span class="btn none">%s</span>' % name
    return "<div class=pager>%s<small>Page %d of %d</small>%s</div>" % (go(p - 1, "Previous"), p + 1, last + 1, go(p + 1, "Next"))


_ICONS = {
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    "server": '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
    "home": '<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
    "mini": '<rect x="2" y="5" width="20" height="14" rx="2"/><circle cx="15.5" cy="11" r="3.2"/><path d="M15.5 9.6V11l1 .6"/>',
    "slide": '<path d="M3 8h8M17 8h4M3 16h4M13 16h8"/><circle cx="14" cy="8" r="3"/><circle cx="10" cy="16" r="3"/>',
    "star": '<path d="M12 3l2.7 5.7 6.3.8-4.6 4.3 1.2 6.2L12 17l-5.6 3 1.2-6.2L3 9.5l6.3-.8z"/>',
    "hahome": '<path d="M12 3l9 8v9H3v-9z"/><path d="M12 20v-9M12 17l-4-3M12 14.5l4-3"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "link": '<path d="M5 12a7 7 0 0 1 14 0"/><path d="M8.5 15a3.5 3.5 0 0 1 7 0"/><path d="M12 18h.01"/><path d="M2 9a10 10 0 0 1 20 0"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5"/>',
    "news": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 8h10M7 12h10M7 16h6"/>',
    "ball": '<circle cx="12" cy="12" r="9"/><path d="M12 7.5l4 3-1.5 4.5h-5L8 10.5z"/>',
    "temp": '<path d="M10 4a2 2 0 0 1 4 0v9a4 4 0 1 1-4 0z"/>',
    "drop": '<path d="M12 3s6 7 6 11a6 6 0 0 1-12 0c0-4 6-11 6-11z"/>',
    "batt": '<rect x="2" y="7" width="17" height="10" rx="2"/><path d="M22 11v2M6 10v4M10 10v4"/>',
    "door": '<path d="M6 21V3h12v18M3 21h18M14 12h.01"/>',
    "person": '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    "bulb": '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9V15h7v-1.1A6 6 0 0 0 12 3z"/>',
    "train": '<rect x="5" y="3" width="14" height="14" rx="3"/><path d="M5 11h14M8 21l2-4M16 21l-2-4M9 14h.01M15 14h.01"/>',
    "cal": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "music": '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    "bolt": '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    "car": '<path d="M3 13l2-6h14l2 6v5H3z"/><circle cx="7.5" cy="18" r="1.5"/><circle cx="16.5" cy="18" r="1.5"/>',
    "dot": '<circle cx="12" cy="12" r="3"/>',
    # a toothed cog wheel (2.5.0; the first one, a ring with spokes, read as a sun)
    "cog": '<path d="M9.9 4.9L10 2.2L14 2.2L14.1 4.9L15.5 5.5L17.6 3.7L20.3 6.4L18.5 8.5L19.1 9.9L21.8 10L21.8 14L19.1 14.1L18.5 15.5L20.3 17.6L17.6 20.3L15.5 18.5L14.1 19.1L14 21.8L10 21.8L9.9 19.1L8.5 18.5L6.4 20.3L3.7 17.6L5.5 15.5L4.9 14.1L2.2 14L2.2 10L4.9 9.9L5.5 8.5L3.7 6.4L6.4 3.7L8.5 5.5z"/><circle cx="12" cy="12" r="3"/>',
    "list": '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1.2"/><circle cx="4.5" cy="12" r="1.2"/><circle cx="4.5" cy="18" r="1.2"/>',
    "bin": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    "chip": '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
    "up": '<path d="M12 16V4M7 9l5-5 5 5M4 20h16"/>',
    "down": '<path d="M12 4v12M7 11l5 5 5-5M4 20h16"/>',
    "film": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M8 5v14M16 5v14M3 12h18"/>',
    "pulse": '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5h.01"/>',
    "power": '<path d="M12 3v9M6.5 6.5a8 8 0 1 0 11 0"/>',
    "doc": '<path d="M6 3h8l4 4v14H6zM9 12h6M9 16h6"/>',
    "lock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "font": '<path d="M4 20l6-16h4l6 16M7 13h10"/>',
}


def svg(name):
    return ('<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">%s</svg>') % _ICONS.get(name, _ICONS["dot"])


HA_ICONS = {"temperature": "temp", "energy": "bolt", "battery": "batt", "weather": "sun", "heating": "temp", "doors": "door",
            "motion": "pulse", "humidity": "drop", "air": "moon", "people": "person", "music": "music", "switches": "bulb"}


def group_icon(name):
    n = name.lower()
    for words, icon in ((("power", "solar", "battery", "energy"), "bolt"), (("spotify", "music", "playing", "sonos"), "music"),
                        (("lexus", "fiat", "car", "tesla", "ev"), "car"), (("house", "home"), "home"),
                        (("weather",), "sun"), (("train", "rail", "tube"), "train")):
        if any(w in n for w in words):
            return icon
    return "dot"


# The board's own feeds, in the order they are listed.
BUILTIN = [
    {"k": "weather", "name": "Weather", "icon": "sun"},
    {"k": "news", "name": "News", "icon": "news"},
    {"k": "football", "name": "Football", "icon": "ball"},
    {"k": "countdown", "name": "Countdown", "icon": "cal"},
    {"k": "spotify", "name": "Spotify Now Playing", "icon": "music"},
    {"k": "sonos", "name": "Sonos Now Playing", "icon": "music"},
]
BY_KEY = {f["k"]: f for f in BUILTIN}
OPTIONS = ("spotify_cover", "spotify_bar", "sonos_cover", "sonos_bar")          # what a feed's page switches on the panel (panel_switches)
WHO = {"m": "Mintyserver", "h": "Home Assistant"}
NOT_LISTED = "Not in Display order"
# connecting takes a moment: the line that says how the broker is doing keeps itself up to date
PILL_LIVE = ("<script>setInterval(function(){fetch(location.href,{cache:'no-store'}).then(function(r){return r.text()})"
             ".then(function(t){var n=new DOMParser().parseFromString(t,'text/html').querySelector('.pillrow'),o=document.querySelector('.pillrow');"
             "if(n&&o&&n.innerHTML!=o.innerHTML)o.replaceWith(n)}).catch(function(){})},4000)</script>")
TEXT_COLOURS = [("#ffff00", "Yellow"), ("#ffffff", "White"), ("#ff0000", "Red"), ("#00dc28", "Green"), ("#00a0ff", "Blue"), ("#ff8000", "Orange"),
                   ("#aa3cff", "Purple")]


def custom_choice(cur):
    """The last choice of every colour drop-down (2.20.0). tabs.js opens the colour square when it is chosen. Its box is a dropper
    until a colour has been picked, and then that colour. cur: the colour chosen now, "#rrggbb" when it is a custom one."""
    own = gfx.custom(cur)
    c = cur if own else "#ff8000"
    return '<button type=button class=cust data-v="%s" data-c="%s"><i%s></i>Custom…</button>' % (c, c, ' style="background:%s"' % c if own else "")


def colour_drop(name, label, cur, also=()):
    """The drop-down of colours for text on the panel (2.22.0: the mini clock and every feed with a text colour). A colour that isn't in
    the list is a custom one. The pictures of the panel on the page are asked for again with what is chosen: the colour, and the other
    boxes of the form named in also."""
    cur = gfx.rgb_hex(gfx.hex_rgb(cur))
    names = dict(TEXT_COLOURS)
    menu = "".join('<button type=button data-c="%s"><i style="background:%s"></i>%s</button>' % (c, c, n) for c, n in TEXT_COLOURS) + custom_choice("" if cur in names else cur)
    return ('<label><span>%s</span><div class=csel><input type=hidden name=%s id=wc value="%s">'
            '<button type=button class=cbtn id=cb aria-haspopup=listbox><i style="background:%s"></i><span>%s</span><b></b></button>'
            '<div class="cmenu up" id=cm hidden>%s</div></div></label>'
            '<script>(function(){var cb=document.getElementById("cb"),cm=document.getElementById("cm"),wc=document.getElementById("wc"),e=wc.form.elements,also=%s,t;'
            'function draw(){var q="&c="+encodeURIComponent(wc.value);also.forEach(function(n){q+="&"+n+"="+encodeURIComponent(e[n].value)});'
            '[].forEach.call(document.querySelectorAll(".pv img"),function(i){i.src=i.dataset.u+q})}'
            'also.forEach(function(n){e[n].oninput=function(){clearTimeout(t);t=setTimeout(draw,250)}});cb.onclick=function(){cm.hidden=!cm.hidden};'
            '[].forEach.call(cm.children,function(o){o.onclick=function(){wc.value=o.dataset.c;'
            'cb.children[0].style.background=o.dataset.c;cb.children[1].textContent=o.textContent;cm.hidden=true;draw()}})})()</script>') % (
        label, name, cur, cur, names.get(cur, "Custom…"), menu, json.dumps(list(also)))


def mini_pictures(size):
    """The mini clock's picture. Adaptive has two, with both of its sizes, and says which is which; they appear when it is chosen."""
    return ("<style>.duo .cap{margin:0 0 3px;line-height:1.2}.duo .pv{margin-bottom:8px}.sheet .duo .mled{margin:0 0 6px;max-height:11vh;max-height:11dvh}@media(max-height:720px){.duo>div{display:flex;align-items:center;gap:10px;margin:0 0 4px}.duo .cap{flex:0 0 58px;font-size:12px;margin:0}.duo .pv,.sheet .duo .mled{flex:1;margin:0}}@media(max-height:620px){.duo .pv,.sheet .duo .mled{flex:0 1 180px;margin:0 auto}.f:has([name=size])>label{display:flex;align-items:center;gap:10px}.f:has([name=size])>label>span{flex:0 0 92px;margin:0}.f:has([name=size])>label>:last-child{flex:1;min-width:0}}body:not(:has([name=size] [value=adaptive]:checked)) .duo .ad{display:none}</style>"
            '<div class=duo><div><p class="cap ad">Short top line</p>%s</div><div class=ad><p class=cap>Long top line</p>%s</div></div>') % (
        picture("mini", size, "The mini clock as the panel shows it"), picture("mini&amp;line=long", size, "The mini clock beside a long top line"))


def picture(k, size, alt):
    """The panel's picture on a page with colour_drop. k: which one, see preview. In the colour square tabs.js shows it as well."""
    u = "/feeds/preview.png?k=" + k
    return '<div class="mled pv" style="aspect-ratio:%d/%d"><img src="%s" data-u="%s" alt="%s"></div>' % (size + (u, u, alt))


def plain(e):
    """What went wrong with a feed in a few everyday words. The whole text is in the Status report."""
    e = e.split(" (")[0]
    if e.startswith("HTTP") or e == "unexpected reply":
        return "Not working at the moment"
    if e.startswith(("key refused", "asked ", "today's ", "no headlines", "needs ")):
        return e[:1].upper() + e[1:]
    return "No connection"


def routes(app, page, esc):
    s = app.settings

    # ---------------- the built-in feeds ----------------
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
                return "Needs a football-data.org key"
        elif k == "countdown":
            if countdown_days(s["countdown_date"]) < 0:
                return "Needs a date"
        elif k == "spotify":
            if not app.spotify.signed_in():
                return "Sign in again" if app.spotify.ran_out() else "Needs signing in"
        elif k == "sonos":
            if not app.sonos.signed_in():
                return "Sign in again" if app.sonos.ran_out() else "Needs signing in"
        return ""

    def summary(k):
        if k == "weather":
            return s["weather_place"] or "%s, %s" % (s["weather_lat"], s["weather_lon"])
        if k == "news":
            host = urllib.parse.urlsplit(str(s["news_url"])).netloc
            return "BBC News" if "bbc" in host else (host or "News")
        if k == "football":
            return "Button on Home" if app.live.football_ready() else "No button on Home"
        if k == "spotify":
            return "Button on Home" if app.spotify.on() else "No button on Home"
        if k == "sonos":
            return "Button on Home" if app.sonos.on() else "No button on Home"
        if k == "countdown":
            return "%s · %s" % (s["countdown_name"], s["countdown_date"])
        return ""

    def state(k):
        """na (grey OFF, needs setting up), on or off."""
        return "na" if needs(k) else "on" if s["feat_" + k] else "off"

    def status(k):
        """(text, css class) for a built-in feed's status line."""
        need = needs(k)
        if need:
            return need, "st-bad" if k == "spotify" and app.spotify.ran_out() or k == "sonos" and app.sonos.ran_out() else ""
        if k == "spotify":                    # its own button on Home shows it, so the Display order says nothing about it
            if app.spotify.soon():
                return "Sign in again by " + spotify.day_text(app.spotify.ends()), "st-bad"
            return (app.spotify.error, "st-bad") if app.spotify.on() and app.spotify.error else (summary(k), "")
        if k == "sonos":
            return (app.sonos.error, "st-bad") if app.sonos.on() and app.sonos.error else (summary(k), "")
        if app.live.feature(k):
            e = app.live.err.get(k, "")
            bad = bool(e) and not e.startswith("ok")
            if bad:
                return plain(e), "st-bad" if k not in app.live.data else ""
            if k != "football" and not order.has(s["order"], "builtin"):      # it is on, and the panel still never shows it
                return NOT_LISTED, "st-bad"
        return summary(k), ""

    # ---------------- the pieces of a page ----------------
    def frame(title, back, inner, msg=""):
        b = '<a class=back href="%s">&lsaquo; %s</a>' % (esc(back[0]), esc(back[1])) if back else ""
        m = '<div class="banner warn">%s</div>' % esc(msg) if msg else ""
        return page(title, b + "<div class=title>%s</div>%s%s" % (esc(title), m, inner), "/", one=True)

    def nav_row(icon, name, st, href, cls="", grey=False):
        return ('<a class="srow%s" href="%s"><span class=ic>%s</span><span class=tx><b>%s</b><span class="%s">%s</span></span>'
                '<span class=go>&rsaquo;</span></a>') % (" grey" if grey else "", esc(href), svg(icon), esc(name), cls, esc(st))

    def button(st, key, back):
        if st == "na":
            return '<button class="oo na" disabled>%s</button>' % ("ON" if st == "on" else "OFF")
        return ('<form method=post action=/feeds/toggle><input type=hidden name=k value="%s"><input type=hidden name=back value="%s">'
                '<button class="oo %s">%s</button></form>') % (esc(key), esc(back), st, "ON" if st == "on" else "OFF")

    def feed_row(icon, name, st, cog, state_, key, back, cls="", bin_=False):
        ic = "<span class=ic>%s</span>" % svg(icon) if icon else ""
        c = '<a class=cogb href="%s" title="Settings" aria-label="%s settings">%s</a>' % (esc(cog), esc(name), svg("cog")) if cog else ""
        b = ('<form method=post action=/feeds/remove><input type=hidden name=k value="%s"><input type=hidden name=back value="%s">'
             '<button class="cogb binb" title="Remove" aria-label="Remove %s">%s</button></form>') % (
            esc(key), esc(back), esc(name), svg("bin")) if bin_ else ""
        return '<div class=srow>%s<span class=tx><b>%s</b><span class="%s">%s</span></span>%s%s%s</div>' % (
            ic, esc(name), cls, esc(st), c, button(state_, key, back), b)

    def info(html_text):
        """The round "i": everything that explains is hidden until it is pressed."""
        return "<details class=inf><summary aria-label='More information'>i</summary><div>%s</div></details>" % html_text

    def field(label, name, value, typ="text", extra=""):
        return '<label><span>%s</span><input type=%s name="%s" value="%s" %s></label>' % (label, typ, esc(name), esc(value), extra)

    def key_field(label, name, about=""):
        """A saved password or key shows as five asterisks, with a tick box to clear it."""
        is_set = bool(s[name])
        return ('<label><span>%s%s%s</span><input type=password name="%s" autocomplete=new-password placeholder="%s"></label>') % (
            label, ' &nbsp;<label class=clr><input type=checkbox name="%s__clear" value=1> clear</label>' % esc(name) if is_set else "",
            info(about) if about else "", esc(name), "*****" if is_set else "")

    def save_key(req, c, name):
        if req.form.get(name + "__clear") == "1":
            c[name] = ""
        elif req.form.get(name, "").strip() and req.form[name] != "*****":
            c[name] = req.form[name].strip()

    def final(label="Save"):
        return '<div class=actbar><button class="send%s">%s</button></div>' % (" sv" if label == "Save" else "", label)

    def paged(rows, req, base, per):
        """Rows that would run off the screen are split over pages. A short last page is filled up
        with empty rows, so that Previous and Next stay where they are."""
        try:
            p = max(0, int(req.arg("p", "0")))
        except ValueError:
            p = 0
        if len(rows) <= per + 1:
            return "".join(rows)
        last = (len(rows) - 1) // per
        p = min(p, last)
        show = rows[p * per:(p + 1) * per]
        return "".join(show) + '<div class="srow pad"></div>' * (per - len(show)) + pager(esc, base + "&", p, last)

    def on_first(req, base, rows):
        """rows: (key, on, html). What is on comes first, worked out when the list is opened: pressing a
        button, turning a page or Undo (keep=1) never moves a row."""
        was = app.opened_list if req.arg("keep") and app.opened_list[0] == base else None
        if was:
            at = {k: i for i, k in enumerate(was[1])}
            rows = sorted(rows, key=lambda r: at.get(r[0], len(at)))
        else:
            rows = sorted(rows, key=lambda r: not r[1])
            app.opened_list = (base, [r[0] for r in rows])
        return [r[2] for r in rows]

    # ---------------- /feeds ----------------
    def source_status(src):
        on, n = app.feed.on_of(src)
        txt = "%d of %d on" % (on, n) if n else "No readings yet"
        if on and not order.has(s["order"], "ha" if src == "h" else "minty"):
            txt += " · " + NOT_LISTED
        if src == "h":
            if not s["use_ha"]:
                return "Switched off", "st-bad"
            if not app.ha.on():
                return "Not linked yet", "st-bad"
            if app.ha.error:
                return "Not connected", "st-bad"
            return ("Linked · " + txt, "st-ok") if app.ha.connected else (txt, "")
        if not app.mqtt.connected:
            return "Not connected" if s["mqtt_host"] else "No broker address yet", "st-bad"
        if app.feed.server == "offline":
            return "Mintyserver offline · " + txt, "st-bad"
        return ("Mintyserver online · " if app.feed.server == "online" else "") + txt, "st-ok" if app.feed.server == "online" else ""

    def menu(req):
        on = sum(1 for f in BUILTIN if state(f["k"]) == "on")
        rows = nav_row("grid", "Built-in feeds", "%d of %d switched on" % (on, len(BUILTIN)), "/feeds/builtin")
        if s["feat_feed"]:
            rows += nav_row("server", "Mintyserver feeds", source_status("m")[0], "/feeds/source?src=m", source_status("m")[1])
        rows += nav_row("hahome", "Home Assistant feeds", source_status("h")[0], "/feeds/source?src=h", source_status("h")[1], grey=not s["use_ha"])
        return frame("Feeds", ("/", "Home"), "<div class=stack>%s</div>" % rows)

    # ---------------- built-in feeds ----------------
    def builtin(req):
        rows, here = "", "/feeds/builtin"
        for f in BUILTIN:
            st = status(f["k"])
            rows += feed_row(f["icon"], f["name"], st[0], "/feeds/set?f=" + f["k"], state(f["k"]), "b:" + f["k"], here, st[1])
        return frame("Built-in feeds", ("/feeds", "Feeds"), "<style>.srow .tx b{white-space:normal}@media(max-width:350px){.srow .tx b{font-size:14px;line-height:1.15}.srow .tx span{font-size:11px}}@media(max-height:620px){.stack .srow{min-height:48px;padding:2px 0}}</style><div class=stack>%s</div>" % rows)

    # 2.22.0: what the pictures show before the board has any weather or news
    SAMPLE = {"code": 2, "temp": 18, "hi": 21, "lo": 12, "rain": 10, "wind": 8}
    HEADLINE = "HEADLINES GO HERE"

    def preview(req):
        """A feed as the panel shows it (k), with the choices on its page before they are saved. See colour_drop and picture."""
        k, c = req.arg("k", ""), req.arg("c", "")
        c = gfx.visible_hex(c) if gfx.custom(c) else None
        if k in ("weather", "mini"):
            scr = WeatherScreen(app, "weather", 1000)
            scr.data, scr.corner = scr.data or SAMPLE, 0
            if k == "mini" and (req.arg("size", "") or s["corner_clock_size"]) == "adaptive":      # its two pictures: a line that fits beside the large clock, and one that doesn't
                scr = CountdownScreen(app, "countdown", 1000)
                scr.what = "GRANDMAS BIRTHDAY" if req.arg("line", "") == "long" else "BIRTHDAY"
                scr.date = time.strftime("%Y-%m-%d", time.localtime(time.time() + 45 * 86400))
            if k == "weather":
                scr.colour, scr.place = c, req.arg("weather_place", s["weather_place"]).upper()
        elif k == "news":
            scr = NewsScreen(app, "news", 1000, 1)
            scr.heads = scr.heads or [HEADLINE]
            scr.passes, scr.colour = [(-scr.W * 1000 // 60, 10 ** 9, fonts.plain(scr.heads[0]))], c      # it has just come all the way in
        elif k == "countdown":
            scr = CountdownScreen(app, "countdown", 1000)
            scr.colour, scr.what, scr.date = c, req.arg("countdown_name", s["countdown_name"]).upper(), req.arg("countdown_date", "")
        elif k in ("spotify", "sonos"):
            v = req.arg("v", "")
            return ("raw", 200, base64.b64decode(panel_picture("c" in v, "b" in v, c or s[k + "_text_colour"])), "image/png", {"Cache-Control": "no-store"})
        else:
            return ("raw", 404, b"", "image/png", {})
        size = req.arg("size", "")
        if k == "mini":
            size = corner_fit(app, scr, 0, None, size)
            scr.corner = corner_size(app, None, size)[0]
        img = scr.frame(0)
        if k == "mini":
            img = draw_corner_clock(img, app, None, size, c)
        out = io.BytesIO()
        img.resize((img.width * 4, img.height * 4), Image.NEAREST).save(out, "PNG")
        return ("raw", 200, out.getvalue(), "image/png", {"Cache-Control": "no-store"})

    # Open-Meteo asks for this wherever its data is used; with an OpenWeather key the weather is not theirs
    WEATHER_CREDIT = ("<style>.wxc{text-align:center;font-size:13px;color:var(--dim);margin:14px 0 0}</style>"
                      "<p class=wxc>Weather data from <a href=https://open-meteo.com/>Open-Meteo.com</a> (<a href=https://creativecommons.org/licenses/by/4.0/>licence</a>)</p>")

    def feed_form(k):
        if k == "weather":                                 # the position is not shown (2.16.0): Find fills it in, and Save leaves it alone
            return ('%s<div class=two>%s%s</div>%s') % (
                field("Location displayed on panel", "weather_place", s["weather_place"], extra="maxlength=12"),
                key_field("OpenWeather key", "openweather_key", "Leave this blank and the board uses Open-Meteo, which is free and needs no key."),
                colour_drop("weather_text_colour", "Text colour", s["weather_text_colour"], ["weather_place"]), "" if s["openweather_key"] else WEATHER_CREDIT)
        if k == "news":
            return field("Feed address" + info("Any RSS feed. The board starts with BBC News."), "news_url", s["news_url"], "url") + \
                colour_drop("news_text_colour", "Text colour", s["news_text_colour"])
        if k == "football":
            return key_field("football-data.org key", "football_key",
                             "Premier League scores need a free key from football-data.org. They may be a few minutes late.")
        if k == "countdown":
            return field("Counting down to", "countdown_name", s["countdown_name"], extra="maxlength=16") + \
                "<div class=two>%s%s</div>" % (field("Date", "countdown_date", s["countdown_date"], "date"),
                                               colour_drop("countdown_text_colour", "Text colour", s["countdown_text_colour"], ["countdown_name", "countdown_date"]))
        return ""

    def feed_set(req):
        k = req.arg("f")
        if k not in BY_KEY:
            return ("redirect", "/feeds/builtin")
        if k == "spotify":
            return spotify_set(req)
        if k == "sonos":
            return sonos_set(req)
        msg = ""
        if k == "weather" and req.arg("town", "").strip():
            return towns(req.arg("town").strip()[:60])
        if req.method == "POST":
            f, c = req.form, {}
            keys = {"weather": ("weather_place", "weather_lat", "weather_lon"), "news": ("news_url",),
                    "countdown": ("countdown_name", "countdown_date")}.get(k, ())
            for name in keys:
                if name in f:
                    c[name] = f[name].strip()
            for name in ("weather_place", "countdown_name"):
                if name in c:
                    c[name] = c[name].upper()
            if k == "weather":
                save_key(req, c, "openweather_key")
            elif k == "football":
                save_key(req, c, "football_key")
            if gfx.custom(f.get(k + "_text_colour")) and k in ("weather", "news", "countdown"):
                c[k + "_text_colour"] = f[k + "_text_colour"]
            s.update(c)
            if needs(k) and s["feat_" + k]:
                s.update({"feat_" + k: False})        # no longer fully set up: back to a grey OFF
            return ("redirect", "/feeds/set?f=" + k)
        body = picture(k, app.size, "What the panel shows") if k in ("weather", "news", "countdown") else ""
        body += find_box("") if k == "weather" else ""
        body += '<form method=post action="/feeds/set?f=%s" class=f>%s%s</form>' % (k, feed_form(k), final())
        return frame(BY_KEY[k]["name"], ("/feeds/builtin", "Built-in feeds"), body)

    # ---------------- Spotify, asked directly (2.19.0, spotify.py) ----------------
    # What the owner gets, on the feed's page: a made-up song with a made-up cover, drawn by the panel's own code. The cover is 32 x 32, PNG
    COVER = ("iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAABNklEQVR42mPU4MpjoCVgYWH4T1sLWBlpbgHDkPfB4AiiXbP3oYm4pToRo5HRUyATv4pts/bj"
             "kfVKc8SvnYmV8T8ehN90iPX4TWBiZWTAhTbOPEBMIGyceQCPITh9sGbGAeJjcs2MA7jMoVoqwmUO9iBaNO0QqRYsmnYIq1EsLNTLB1iNomZGY8VhARal00vM"
             "ybKA6KIis+ckGRaU5VvTtjQlwQfkBhG2OMAa9W//MdX0HSfJ9JYiS6xG4SwqOostiTe9s9gSlzmMvXIJmBo4yaqovzMwEhsHf5DYud34UtTkUkRssWJzFuN0"
             "hXhiXJfRhW7NjDKiEgKjJIcN8YHgqODGwMCw/8Eu4rUwkWr60i03IAwqW4BmKPF2MJFhOkl2MDHQGDCR53ziPcFEtulEKmCiRDMxygDuFnRoV/iwRQAAAABJ"
             "RU5ErkJggg==")
    SONG = {"track": "MIDNIGHT DRIVE", "artist": "NEON HARBOUR", "playing": True, "paused": False, "length": 222.0, "pos": 98.0, "art": ""}
    drawn = {}

    def panel_picture(cover, bar, colour="#ffffff"):
        """The song as a PNG of 128 x 32, in base64."""
        key = (cover, bar, colour)
        if key not in drawn:
            scr = PlayingScreen(app)
            scr.size = scr.W, scr.H = 128, 32
            out = io.BytesIO()
            scr.draw(SONG, Image.open(io.BytesIO(base64.b64decode(COVER))).convert("RGB") if cover else None, bar, 0, colour).save(out, "PNG", optimize=True)
            if len(drawn) > 24:                       # colours that were only tried
                drawn.clear()
            drawn[key] = base64.b64encode(out.getvalue()).decode()
        return drawn[key]

    def panel_pictures(feed_, switches):
        """The picture under a feed's name. With the switches on the page there is one for each way they can stand, and the style shows
        the one that fits, so that it changes the moment a switch is pressed."""
        ways = [(True, True), (False, True), (True, False), (False, False)] if switches else [(True, True)]
        return ("<style>.pv .ex{width:100%}"
                "body:has(#oc .on) .ex:not(.c),body:has(#oc .off) .ex.c,body:has(#ob .on) .ex:not(.b),body:has(#ob .off) .ex.b{display:none}</style>"
                '<div class="mled pv" style="aspect-ratio:4/1">'
                + "".join('<img class="ex%s%s" src="data:image/png;base64,%s" data-u="/feeds/preview.png?k=%s&amp;v=%s%s" alt="The panel showing a song">' % (
                    " c" if c else "", " b" if b else "", panel_picture(c, b, s[feed_ + "_text_colour"] if switches else "#ffffff"), feed_, "c" * c, "b" * b) for c, b in ways) + "</div>")

    def panel_switches(feed_, back):
        """Album art and Time bar. feed_: "spotify" or "sonos"; the settings are spotify_cover, spotify_bar and so on (see OPTIONS)."""
        return "<div class=stack>%s</div>" % "".join('<div class=drow id=%s><b>%s</b>%s</div>' % (i, name, button("on" if s[feed_ + k] else "off", "o:" + feed_ + k, back))
                                                     for i, name, k in (("oc", "Album art", "_cover"), ("ob", "Time bar", "_bar")))

    def song_colour(feed_, here):
        """The colour of a song's text, with its Save."""
        return '<form method=post action="%s" class="f songf"><input type=hidden name=a value=colour>%s%s</form>' % (
            esc(here), colour_drop(feed_ + "_text_colour", "Text colour", s[feed_ + "_text_colour"]), final())

    def save_colour(req, feed_):
        c = req.form.get(feed_ + "_text_colour", "")
        if gfx.custom(c):
            s.update({feed_ + "_text_colour": c})

    SPOTIFY_STEPS = ("<style>#how{font-size:13px;line-height:1.45;color:var(--dim);margin:0 0 14px}#cp{margin:0}@media(max-height:700px){.f label{display:flex;align-items:center;gap:10px}.f label>span{flex:0 0 58px;margin:0}.f label>:last-child{flex:1;min-width:0}}@media(max-height:620px){#how{font-size:12.5px;line-height:1.27;margin:0 0 4px}.f label{margin:4px 0}}@media(max-height:620px) and (max-width:350px){#how{font-size:11.5px;line-height:1.25}}</style>"   # a short phone: smaller, and the boxes beside their names, so that no step is behind the button
                     "<div id=how>"
                     "<b>How to set up Spotify Now Playing</b><br>You need Spotify Premium. You only do this once.<br>1. Press <b>Copy</b> below.<br>2. Open <a href=https://developer.spotify.com/dashboard target=_blank rel=noopener>developer.spotify.com/dashboard</a> and log in.<br>"
                     "3. Press <b>Create app</b>. Any name and description will do.<br>4. Paste into <b>Redirect URI</b>, tick <b>Web API</b> and save.<br>"
                     "5. Copy the app's <b>Client ID</b> and paste it in the box below.<br>6. Press <b>Sign in to Spotify</b>.</div>")
    COPY_JS = ("<script>document.getElementById('cp').onclick=function(){var r=document.getElementById('ru'),b=this;r.focus();r.select();r.setSelectionRange(0,999);"
               "var ok=false;try{ok=document.execCommand('copy')}catch(x){}b.textContent=ok?'Copied':'Copy';setTimeout(function(){b.textContent='Copy'},2000)}</script>")

    def redirect_box(url):
        return ('<label><span>Redirect URI</span><div style="display:flex;gap:8px"><input id=ru readonly value="%s" style="flex:1;min-width:0">'
                '<button type=button class=alt id=cp style="flex:none">Copy</button></div></label>') % esc(url)

    def disconnect_sheet(here, name, text, beside=""):
        """The Disconnect button and the question it asks (its form sends a=out). text: what the question says, as HTML. beside: another button."""
        return ("<div class=side>%s<button type=button class=lineb id=dx>Disconnect %s</button></div><div class=shade id=ds hidden></div><div class='sheet ask' id=dq hidden><div class=title>Disconnect %s?</div>"
                "%s"
                "<form method=post action='%s'><input type=hidden name=a value=out><button class=send>Disconnect</button></form><button type=button class=wide id=dn>Cancel</button></div>"
                "<script>(function(){function E(i){return document.getElementById(i)}function s(h){E('ds').hidden=E('dq').hidden=h}E('dx').onclick=function(){s(false)};E('dn').onclick=E('ds').onclick=function(){s(true)}})()</script>") % (beside, name, name, text, here)

    DISCONNECT_TEXT = ("<p>The board forgets your sign-in and your Client ID.</p><p>To connect a different account, first log out of the old one at "
                       "<a href=https://www.spotify.com target=_blank rel=noopener>spotify.com</a>.</p>")

    def spotify_set(req, msg=""):
        """The page behind the cog. Before the sign-in it has the steps, after it the switches. An owner whose Spotify comes from
        Mintyserver or Home Assistant needs no sign-in: the switches, and a button to the steps (setup=1)."""
        sp, from_ = app.spotify, req.arg("from", "")
        here = "/feeds/set?f=spotify" + ("&from=" + from_ if from_ in WHO else "")
        steps = req.arg("setup", "") == "1" or req.method == "POST"
        if req.method == "POST":
            if req.form.get("a") == "colour":
                save_colour(req, "spotify")
                return ("redirect", here)
            if req.form.get("a") == "out":
                sp.disconnect()
                return ("redirect", here + "&setup=1")
            try:
                return ("redirect", sp.begin(req.form.get("spotify_id", ""), req.h.headers.get("Host")))
            except spotify.Problem as e:
                msg = str(e)
        in_, out = sp.signed_in(), sp.ran_out()
        sender = next((WHO[k] for k in ("m", "h") if (app.feed.source_on("m") if k == "m" else app.ha.on()) and app.playing.offered(k)), "")
        sent = bool(sender and not in_ and not out and not steps)
        switches = in_ or out or sent
        body = panel_pictures("spotify", switches)
        if in_:
            bad = sp.error if sp.on() else ""
            body += '<p class=pillrow><span class="pill %s">%s</span></p>' % (("bad", esc(bad)) if bad else ("bad" if sp.soon() else "ok", "Signed in until " + spotify.day_text(sp.ends())))
        elif out:
            body += '<p class=pillrow><span class="pill bad">Spotify needs a sign-in every six months</span></p>'
        elif sent:
            body += '<p class=pillrow><span class="pill ok">%s sends what is playing</span></p>' % sender
        if switches:
            body += panel_switches("spotify", here)
        fields = ""
        if not in_ and not out and not sent:      # an owner whose six months are over has done all this: only the sign-in again
            typed = req.form.get("spotify_id", "").strip()[:80] or sp.typed()
            fields = SPOTIFY_STEPS + redirect_box(spotify.RETURN_URL) + field("Client ID", "spotify_id", typed, extra="autocapitalize=off autocorrect=off autocomplete=off spellcheck=false maxlength=80")
        if in_ or sent:                           # one button at the bottom: Save, or the sign-in where nothing can play without it
            body += song_colour("spotify", here)
        if fields or out:
            body += '<form method=post action="%s" class=f data-whole>%s%s</form>' % (esc(here), fields, final("Sign in again" if out else "Sign in to Spotify"))
        if in_ or out:
            body += disconnect_sheet(esc(here), "Spotify", DISCONNECT_TEXT, '<form method=post action="%s" data-whole><button class=lineb>Sign in again</button></form>' % esc(here) if in_ and sp.soon() else "")
        elif sent:
            body += '<div class=side><a class=lineb href="%s&amp;setup=1">Set up Spotify sign-in</a></div>' % esc(here)
        back = ("/feeds/source?src=" + from_, WHO[from_] + " feeds") if from_ in WHO else ("/feeds/builtin", "Built-in feeds")
        return frame("Spotify Now Playing", back, body + (COPY_JS if fields else ""), msg)

    def spotify_back(req):
        """Back from Spotify, by way of the page on the update website. Anyone may open this address: it does nothing without the
        random "state" of a sign-in started on this board. The browser that comes back may not be the one that is signed in here
        (a board on an iPhone's Home Screen opens Spotify in Safari), so it gets a page that needs no board password."""
        msg = app.spotify.finish(req.query.get("code", "")[:2000], req.query.get("state", "")[:300], req.query.get("error", "")[:60])
        if req.h.authed() and not msg:
            return ("redirect", "/feeds/builtin")              # where its ON/OFF button is
        return page("Spotify Now Playing", "<p>%s</p><p><a href='%s'>Back to %s</a></p>" % (
            esc(msg + "." if msg else "You are signed in. Now switch Spotify on under Built-in feeds."), "/feeds/set?f=spotify" if msg else "/feeds/builtin", APP), bare=True)

    # ---------------- Sonos (sonos.py) ----------------
    SONOS_STEPS = ("<style>#how{font-size:13px;line-height:1.45;color:var(--dim);margin:0 0 12px}#cp{margin:0}@media(max-height:700px){#how{line-height:1.35;margin:0 0 6px}.f label{margin:4px 0}.f>label{display:flex;align-items:center;gap:10px}.f>label>span{flex:0 0 58px;margin:0}.f>label>:last-child{flex:1;min-width:0}}@media(max-height:620px){#how{font-size:12px;line-height:1.24;margin:0 0 3px}.f label{margin:2px 0}.f input,#cp{min-height:38px;padding-top:5px;padding-bottom:5px}}@media(max-height:620px) and (max-width:350px){#how{font-size:11px;line-height:1.2}}</style>"   # as SPOTIFY_STEPS, with the last two boxes side by side
                   "<div id=how><b>How to set up Sonos Now Playing</b><br>You need a Sonos speaker. You only do this once.<br>1. Press <b>Copy</b> below.<br>"
                   "2. Open <a href=https://integration.sonos.com/integrations target=_blank rel=noopener>integration.sonos.com</a> and log in.<br>"
                   "3. Press <b>New control integration</b>. Any name will do.<br>"
                   "4. Name the key, paste into <b>Redirect URI</b> and save.<br>"
                   "5. Copy the <b>Key</b> and <b>Secret</b> into the boxes below.<br>6. Press <b>Sign in to Sonos</b>.</div>")

    def sonos_set(req, msg=""):
        here, so = "/feeds/set?f=sonos", app.sonos
        if req.method == "POST":
            if req.form.get("a") == "colour":
                save_colour(req, "sonos")
                return ("redirect", here)
            if req.form.get("a") == "out":
                so.disconnect()
                return ("redirect", here)
            try:
                return ("redirect", so.begin(req.form.get("sonos_id", ""), req.form.get("sonos_secret", ""), req.h.headers.get("Host")))
            except sonos.Problem as e:
                msg = str(e)
        in_, out = so.signed_in(), so.ran_out()
        body = panel_pictures("sonos", in_ or out)
        if in_ or out:
            bad = so.error if so.on() else ""
            body += '<p class=pillrow><span class="pill %s">%s</span></p>' % (
                ("bad", esc(bad)) if bad else ("ok", "Signed in") if in_ else ("bad", "Sonos needs a new sign-in"))
            body += panel_switches("sonos", here)
        fields = ""
        if not in_ and not out:                   # signed in once: the Key and the Secret are here already
            key, secret = so.typed()
            key = req.form.get("sonos_id", "").strip()[:80] or key
            box = "autocapitalize=off autocorrect=off spellcheck=false maxlength=80 "
            fields = SONOS_STEPS + redirect_box(sonos.RETURN_URL) + "<div class=two>%s%s</div>" % (
                field("Key", "sonos_id", key, extra=box + "autocomplete=off"),
                field("Secret", "sonos_secret", "", "password", box + "autocomplete=new-password placeholder='%s'" % ("*****" if secret else "")))
        if not in_:
            body += '<form method=post action="%s" class=f data-whole>%s%s</form>' % (here, fields, final("Sign in again" if out else "Sign in to Sonos"))
        if in_:
            body += song_colour("sonos", here)
        if in_ or out:
            body += disconnect_sheet(here, "Sonos", "<p>The board forgets your sign-in, your Key and your Secret.</p>")
        return frame("Sonos Now Playing", ("/feeds/builtin", "Built-in feeds"), body + (COPY_JS if fields else ""), msg)

    def sonos_back(req):
        """Back from Sonos, as spotify_back."""
        msg = app.sonos.finish(req.query.get("code", "")[:2000], req.query.get("state", "")[:300], req.query.get("error", "")[:60])
        if req.h.authed() and not msg:
            return ("redirect", "/feeds/builtin")
        return page("Sonos", "<p>%s</p><p><a href='%s'>Back to %s</a></p>" % (
            esc(msg + "." if msg else "You are signed in. Now switch Sonos Now Playing on under Built-in feeds."), "/feeds/set?f=sonos" if msg else "/feeds/builtin", APP), bare=True)

    def find_box(q):
        return ('<form method=get action=/feeds/set class=find><input type=hidden name=f value=weather>'
                '<input type=search name=town value="%s" placeholder="Town or postcode" required><button class=alt>Find</button></form>') % esc(q)

    def towns(q):
        """The places called that: a tap on one fills in the weather's place."""
        try:
            found = find_places(q)
            msg = "" if found else "Nothing found. Check the spelling."
        except Exception as e:
            app.log.add("Looking up a place: %s" % e)
            found, msg = [], "No connection"
        rows = "".join('<form method=post action="/feeds/set?f=weather"><input type=hidden name=weather_place value="%s"><input type=hidden name=weather_lat value="%s">'
                       '<input type=hidden name=weather_lon value="%s"><button class="srow rowbtn"><span class=tx><b>%s</b><span>%s</span></span><span class=go>&rsaquo;</span></button></form>' % (
                           esc(panel_place(n)), esc(lat), esc(lon), esc(n), esc(about)) for n, about, lat, lon in found)
        return frame("Weather place", ("/feeds/set?f=weather", "Weather"), find_box(q) + (
            "<div class=stack>%s</div>%s" % (rows, "<div class=note>Not there? Add the country, such as Newport, Wales.</div>" if len(found) > 4 else "")
            if rows else "<div class=note>%s</div>" % msg))

    # ---------------- readings from Mintyserver and Home Assistant ----------------
    def gauge(req, src, up=False):
        """Two rows of twelve squares: one fills for each reading switched on."""
        n = app.feed.chosen()
        full = n >= feed.MAX_SHOWN
        sq = "".join('<i class="%s"></i>' % (("f full" if full else "f") if i < n else "") for i in range(feed.MAX_SHOWN))
        msg = ('<style>.srow{min-height:50px;padding:2px 0}</style><div class=fullmsg>No more space. Switch off one or more readings before trying to add more.</div>'
               if req.arg("full") else "")
        cap = "<b>%d of %d</b> readings chosen" % (n, feed.MAX_SHOWN)
        if req.arg("pick") and not any(p["group"] == src + ":" + req.arg("g") and app.feed.picked(p) for p in app.feed.list()):
            cap = "<b>Choose at least one reading</b>"          # OFF was pressed on a group with none chosen
        if src == "h" and app.ha.error:
            cap = "<span class=st-bad>%s</span>" % esc(app.ha.error)
        return '<div class="gauge%s">%s<div class=gcap>%s</div><div class=gsq>%s</div></div>' % (" up" if up else "", msg, cap, sq)

    def src_of(req):
        return "h" if req.arg("src") == "h" else "m"

    def page_arg(req):
        return req.arg("p", "0") if req.arg("p", "0").isdigit() else "0"

    def ha_switch(back):
        st = ("", "") if not s["use_ha"] else ("Not linked yet", "st-bad") if not app.ha.on() else \
            ("Not connected", "st-bad") if app.ha.error else ("Linked", "st-ok")
        return "<div class=stack>%s</div>" % feed_row("hahome", "Use Home Assistant", st[0], "", "on" if s["use_ha"] else "off", "ha", back, st[1])

    TOKEN_HELP = ("<b>How to get an access token</b><br>1. Open Home Assistant and click your name, bottom left.<br>2. Open the Security tab.<br>"
                  "3. Under Long-lived access tokens press Create token and call it %s.<br>4. Copy the whole token and paste it here." % APP)

    def ha_link(req):
        """Home Assistant feeds until it is linked: the switch, then the address and the token."""
        here, msg = "/feeds/source?src=h", ""
        url, token = s["ha_url"] or ha.DEFAULT_URL, ""
        if req.method == "POST" and s["use_ha"]:
            url, token = req.form.get("ha_url", "").strip(), req.form.get("ha_token", "").strip()
            msg = app.ha.link(url, token)
            if not msg:
                return ("redirect", here)
        form = ""
        if s["use_ha"]:       # a token is shown only once by Home Assistant, so one that did not work stays in its box
            form = '<form method=post action="%s" class=f>%s%s%s</form>' % (
                here, field("Home Assistant address", "ha_url", url, extra="autocapitalize=off autocorrect=off"),
                field("Access token" + info(TOKEN_HELP), "ha_token", token, "password", "autocomplete=off"), final("Link"))
        return frame("Home Assistant feeds", ("/feeds", "Feeds"), ha_switch(here) + form, msg)

    def source(req):
        src = src_of(req)
        if src == "h":
            if not app.ha.on():
                return ha_link(req)
            app.ha.refresh_list()
        elif not app.feed.source_on(src):
            return ("redirect", "/feeds")
        base = "/feeds/source?src=" + src
        rows = []
        if app.playing.offered(src):              # not a reading: it decides whether Home has the Spotify button
            on = s["spotify_" + src]
            rows.append(feed_row("music", "Spotify Now Playing", "Button on Home" if on else "No button on Home", "/feeds/set?f=spotify&from=" + src, "on" if on else "off", "s:" + src, base + "&p=" + page_arg(req)))
        for g, name, pcs in app.feed.groups(src):
            shown = sum(1 for p in pcs if app.feed.picked(p))
            on = g not in s["feed_groups_off"] and (shown or src == "m")
            key = g.split(":", 1)[1]
            rows.append(feed_row(HA_ICONS.get(key, "dot") if src == "h" else group_icon(name), name,
                                 "%d of %d %sshown" % (shown, len(pcs), "" if src == "h" else "readings " if len(pcs) != 1 else "reading "),
                                 "/feeds/readings?src=%s&g=%s" % (src, urllib.parse.quote(key)), "on" if on else "off", "g:" + g,
                                 base + "&p=" + page_arg(req), bin_=src == "h"))
        tight = src == "m" and len(rows) > 5
        inner = '<div class="stack%s">%s</div>' % (" tight" if tight else "", paged(rows, req, base, GROUPS_PER_PAGE if tight else BUTTON_PER_PAGE)) if rows else \
            "<p class=note>No readings have arrived from %s yet.</p>" % WHO[src]
        inner += gauge(req, src, True) + '<div class=actbar><a class=lineb href="/feeds/connection?src=%s">Connection information</a></div>' % src
        return frame(WHO[src] + " feeds", ("/feeds", "Feeds"), inner + undo_bar(app, esc, "ha"))

    def readings(req):
        src = src_of(req)
        key = req.arg("g").lower()
        g = src + ":" + key
        if not app.feed.source_on(src):
            return ("redirect", "/feeds")
        found = [x for x in app.feed.groups(src) if x[0] == g]
        if not found:
            return ("redirect", "/feeds/source?src=" + src)
        if src == "h":
            app.ha.refresh_list()
        q = req.arg("q", "").strip()[:30]
        base = "/feeds/readings?src=%s&g=%s%s" % (src, urllib.parse.quote(key), "&q=" + urllib.parse.quote(q) if q else "")
        pcs, rows = found[0][2], []
        for p in pcs:
            name = p.get("full") or p["label"].title()
            if q and q.lower() not in name.lower():
                continue
            st = p["text"] + (" · old reading" if app.feed.stale(p) else "")
            rows.append((p["key"], app.feed.picked(p), feed_row("", name, st, "/feeds/reading?i=" + urllib.parse.quote(p["id"]) if src == "h" else "",
                                 "on" if app.feed.picked(p) else "off", "i:" + p["key"], base + "&keep=1&p=" + page_arg(req), bin_=src == "h")))
        find = len(pcs) > SEARCH_FROM
        box = ('<form method=get action=/feeds/readings class=find><input type=hidden name=src value=%s><input type=hidden name=g value="%s">'
               '<input type=search name=q value="%s" placeholder="Search" autocapitalize=off><button class=alt>Search</button></form>') % (
            src, esc(key), esc(q)) if find else ""
        rows = on_first(req, base, rows) or ["<div class=note>Nothing found</div>"]
        return frame(found[0][1], ("/feeds/source?src=" + src, WHO[src] + " feeds"), box + "<div class=stack>%s</div>" % paged(
            rows, req, base + "&keep=1", BUTTON_PER_PAGE if find else GAUGE_PER_PAGE) + gauge(req, src) + undo_bar(app, esc, "ha"))

    def reading(req):
        """One Home Assistant reading: the name the panel shows for it."""
        i = req.arg("i")
        p = app.feed.pieces.get("h:" + i)
        if not p:
            return ("redirect", "/feeds/source?src=h")
        back = ("/feeds/readings?src=h&g=" + p["group"][2:], p["gname"])
        if req.method == "POST":
            names = dict(s["ha_names"])
            new = feed.clean_text(req.form.get("name"), 15)
            if new and new != feed.clean_text(p["full"], 15):
                names[i] = new
            else:
                names.pop(i, None)
            s.update({"ha_names": names})
            label = new or feed.clean_text(p["full"], 15) or "READING"
            app.feed.put(dict(p, label=label, short=label[:4]))
            app.changed()
            return ("redirect", "/feeds/reading?i=" + urllib.parse.quote(i))
        body = '<form method=post action="/feeds/reading?i=%s" class=f>%s%s</form>' % (
            esc(urllib.parse.quote(i)), field("Name on the panel", "name", p["label"], extra="maxlength=15 autocapitalize=characters"), final())
        return frame(p["full"], back, body)

    # ---------------- ON/OFF buttons and bins ----------------
    def safe_back(req):
        back = req.form.get("back", "/feeds")
        if not back.startswith(("/feeds", "/mintyserver")) or "//" in back or "\\" in back or "\n" in back or "\r" in back:
            return "/feeds"
        return back

    def flip(name, value):
        cur = list(s[name])
        if value in cur:
            cur.remove(value)
        else:
            cur.append(value)
        s.update({name: cur[-feed.MAX_KNOWN:]})

    def ha_flip(kind, key):
        """A Home Assistant group or reading. Returns "full" when no square is left, or the page to go to."""
        gone = s["feed_groups_off"]
        if kind == "g":
            picked = [p for p in app.feed.list() if p["group"] == key and app.feed.picked(p)]
            if key in gone or not picked:                # it shows OFF
                if not picked:
                    s.update({"feed_groups_off": [g for g in gone if g != key]})
                    return "/feeds/readings?src=h&g=%s&pick=1" % urllib.parse.quote(key[2:])      # choose some first
                if not app.feed.room_for("g", key):
                    return "full"
            flip("feed_groups_off", key)
            return ""
        p = app.feed.pieces.get(key)
        if not p:
            return ""
        on = list(s["ha_on"])
        if p["id"] in on:
            on.remove(p["id"])
            s.update({"ha_on": on})
            return ""
        was_off = p["group"] in gone                     # switching a reading on switches its group on too
        more = 1 + (sum(1 for x in app.feed.list() if x["group"] == p["group"] and app.feed.picked(x)) if was_off else 0)
        if app.feed.chosen() + more > feed.MAX_SHOWN:
            return "full"
        s.update({"ha_on": (on + [p["id"]])[-feed.MAX_KNOWN:], "feed_groups_off": [g for g in gone if g != p["group"]],
                  "order": order.with_step(s["order"], "ha")})
        return ""

    def stands(k):
        """How a button shows now: True, False, or None for one that isn't known."""
        if k in ("ha", "mintyserver"):
            return bool(s[{"ha": "use_ha", "mintyserver": "feat_feed"}[k]])
        if k in ("s:m", "s:h"):
            return bool(s["spotify_" + k[2]])
        if k[:2] == "o:" and k[2:] in OPTIONS:
            return bool(s[k[2:]])
        if k[:2] == "b:" and k[2:] in BY_KEY:
            return state(k[2:]) == "on"
        if k[:4] in ("g:h:", "g:m:"):
            g = k[2:]
            return g not in s["feed_groups_off"] and (k[2] == "m" or any(p["group"] == g and app.feed.picked(p) for p in app.feed.list()))
        if k[:4] == "i:h:":
            return k[4:] in s["ha_on"]
        if k[:4] == "i:m:":
            return k[2:] not in s["feed_items_off"]
        return None

    def list_step(kind):
        """These feeds get a step in the Display order, if they have none and there is room."""
        steps = order.with_step(s["order"], kind)
        if len(steps) != len(order.clean(s["order"])):
            s.update({"order": steps})
            app.engine.order_changed()

    def toggle(req):
        back, k = safe_back(req), req.form.get("k", "")
        if req.method != "POST":
            return ("redirect", back)
        if k == "ha":
            back = "/feeds/source?src=h"
        if already(req, stands(k)):
            return ("redirect", back)
        full = ("redirect", back + ("&" if "?" in back else "?") + "full=1")
        used = order.builtin_used(app)
        if k in ("s:m", "s:h"):
            s.update({"spotify_" + k[2]: not s["spotify_" + k[2]]})
            app.changed()
        elif k[:2] == "o:" and k[2:] in OPTIONS:
            s.update({k[2:]: not s[k[2:]]})
        elif k.startswith("b:") and k[2:] in BY_KEY:
            f = k[2:]
            if state(f) in ("on", "off"):
                s.update({"feat_" + f: not s["feat_" + f]})
        elif k[:4] in ("g:h:", "i:h:"):
            r = ha_flip(k[0], k[2:][:140])
            if r:
                return full if r == "full" else ("redirect", r)
        elif k[:4] in ("g:m:", "i:m:"):
            name, value = ("feed_groups_off", k[2:][:80]) if k[0] == "g" else ("feed_items_off", k[2:][:120])
            if value in s[name] and not app.feed.room_for(k[0], value):      # switching on, and no square left
                return full
            flip(name, value)
        elif k == "ha":
            s.update({"use_ha": not s["use_ha"]})
        elif k == "mintyserver":
            on = not s["feat_feed"]
            s.update({"feat_feed": on, "feat_mqtt": bool(on and s["mqtt_host"])})
            if on:
                list_step("minty")
        if not used and order.builtin_used(app):         # the first one: what is switched on should show
            list_step("builtin")
        return ("redirect", back)

    def can_undo(what, back, pieces, name, value):
        """Undo puts the readings back with the ones that were on still on, as far as there are squares."""
        on = [p["id"] for p in pieces if p["id"] in s["ha_on"]]

        def do():
            s.update({name: [v for v in s[name] if v != value]})
            app.feed.bring_back(pieces)
            for i in on:
                if i not in s["ha_on"] and app.feed.room_for("i", "h:" + i):
                    s.update({"ha_on": (s["ha_on"] + [i])[-feed.MAX_KNOWN:]})
            app.ha.refresh_list(now=True)
        set_undo(app, "ha", what, back, do)

    def undo(req):
        u, app.undo = (app.undo, None) if req.method == "POST" else (None, app.undo)
        if u and time.time() - u["at"] < UNDO_LATE_S:
            u["do"]()
            app.changed()
        return ("redirect", u["back"] if u else "/")

    def remove(req):
        """The bin: a Home Assistant group or reading leaves the list until it is brought back."""
        back, k = safe_back(req), req.form.get("k", "")
        if req.method == "POST" and k.startswith("g:h:") and k[4:] in ha.KIND_NAMES:
            gone = [p for p in app.feed.list() if p["group"] == k[2:]]
            ids = {p["id"] for p in gone}
            can_undo(ha.KIND_NAMES[k[4:]], back, gone, "ha_groups_removed", k[4:])
            s.update({"ha_groups_removed": sorted(set(s["ha_groups_removed"]) | {k[4:]}), "ha_on": [i for i in s["ha_on"] if i not in ids]})
            app.feed.forget("h", lambda p: p["group"] == k[2:])
        elif req.method == "POST" and k.startswith("i:h:") and k[2:] in app.feed.pieces:
            i, p = k[4:], app.feed.pieces[k[2:]]
            can_undo(p.get("full") or p["label"].title(), back, [p], "ha_removed", i)
            s.update({"ha_removed": (s["ha_removed"] + [i])[-ha.MAX_LISTED:], "ha_on": [x for x in s["ha_on"] if x != i]})
            app.feed.forget("h", lambda p: p["id"] == i)
        app.changed()
        return ("redirect", back)

    # ---------------- Connection information ----------------
    def connection(req):
        return ha_connection(req) if src_of(req) == "h" else minty_connection(req)

    def ha_connection(req):
        here, back = "/feeds/connection?src=h", ("/feeds/source?src=h", "Home Assistant feeds")
        if not app.ha.on():
            return ("redirect", back[0])
        msg, gone = "", len(s["ha_removed"]) + len(s["ha_groups_removed"])
        if req.method == "POST":
            if req.form.get("a") == "restore":
                s.update({"ha_removed": [], "ha_groups_removed": []})
                app.ha.refresh_list(now=True)
                return ("redirect", back[0])
            c = {}
            save_key(req, c, "ha_token")
            if c.get("ha_token") == "":                       # cleared: back to setting it up
                s.update({"ha_token": "", "ha_linked": False})
                return ("redirect", back[0])
            url = req.form.get("ha_url", "").strip()
            if c or ha.clean_url(url) != s["ha_url"]:
                msg = app.ha.link(url, c.get("ha_token") or s["ha_token"])
            if not msg:
                return ("redirect", here)
        form = '<form method=post action="%s" class=f>%s%s%s</form>' % (
            here, field("Home Assistant address", "ha_url", s["ha_url"], extra="autocapitalize=off autocorrect=off"),
            key_field("Access token", "ha_token"), final())
        if gone:
            form += ('<form method=post action="%s"><input type=hidden name=a value=restore><button class="lineb">Bring back removed feeds (%d)</button></form>'
                     % (here, gone))
        return frame("Connection information", back, ha_switch(here) + form, msg)

    def minty_connection(req):
        if not s["feat_feed"]:
            return ("redirect", "/feeds")
        back = ("/feeds/source?src=m", "Mintyserver feeds")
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
            c["feat_mqtt"] = bool(c.get("mqtt_host", s["mqtt_host"]))
            s.update(c)
            return ("redirect", "/feeds/connection?src=m")
        if app.mqtt.connected:
            pill = ("ok", "Connected to %s" % s["mqtt_host"])
        else:                                                  # the reason, so nobody has to look in Diagnostics
            e = app.mqtt.last_error
            pill = ("bad", "Not connected" + ("" if not e or not s["mqtt_host"] else ": broker user name or password refused" if e.startswith("refused")
                                              else ": nothing answers at " + s["mqtt_host"]))
        form = ('<form method=post action="/feeds/connection?src=m" class=f><div class=two><label style="flex:2"><span>Broker address</span>'
                '<input name=mqtt_host value="%s" autocapitalize=off autocorrect=off></label>%s</div><div class=two>%s%s</div>%s</form>') % (
            esc(s["mqtt_host"]), field("Port", "mqtt_port", s["mqtt_port"], "number", "min=1 max=65535"),
            field("Broker user name", "mqtt_user", s["mqtt_user"], extra="autocapitalize=off autocomplete=off"),
            key_field("Broker password", "mqtt_password"), final())
        return frame("Connection information", back, '<p class=pillrow><span class="pill %s">%s</span></p>%s%s' % (pill[0], esc(pill[1]), form, PILL_LIVE))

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
            field("Feed topic", "feed_prefix", s["feed_prefix"], extra="autocapitalize=off"), final())
        return frame("Mintyserver", ("/feeds", "Feeds"), warn + "<div class=stack>%s</div>%s" % (row, form))

    def to(where):
        return (lambda req: ("redirect", where), False)

    return {
        "/feeds": (menu, False), "/feeds/builtin": (builtin, False), "/feeds/group": to("/feeds/builtin"),
        "/feeds/set": (feed_set, False), "/feeds/preview.png": (preview, False), "/spotify": (spotify_back, True), "/sonos": (sonos_back, True), "/feeds/source": (source, False), "/feeds/readings": (readings, False),
        "/feeds/reading": (reading, False), "/feeds/toggle": (toggle, False), "/feeds/remove": (remove, False), "/undo": (undo, False),
        "/feeds/connection": (connection, False), "/feeds/setup": to("/settings/miniclock"),
        "/mintyserver": (mintyserver, False), "/features": to("/feeds"),
    }
