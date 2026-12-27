"""Home, Display a message and Settings (2.3.0; 2.8.0: every page is reached from one of the two). Like the Feeds pages, each
one fits a phone screen without scrolling, and the button that finishes a page sits at
the bottom of the screen."""
import time
import urllib.parse

from .. import STARTING_PASSWORDS, clockfonts, diagnostics, messages, note, order, playing
from .feeds_pages import BUILTIN, already, set_undo, svg, undo_bar

HOLD_NUMBERS = (1, 2, 3, 4, 5, 10, 15, 20, 30, 45)
HOLD_UNITS = (("minutes", "minutes"), ("hours", "hours"), ("forever", "Until I change it"))
CLOCK_SIZES = {"regular": "Regular", "large": "Large"}
SPLASH_SECONDS = (1, 2, 3, 4, 5, 8, 10)
UNIT_S = {"minutes": 60, "hours": 3600}


def routes(app, page, esc, font_name):
    s = app.settings

    def frame(title, back, inner, active="/", msg="", heading=True):
        b = '<a class=back href="%s">&lsaquo; %s</a>' % (esc(back[0]), esc(back[1])) if back else ""
        m = '<div class="banner warn">%s</div>' % esc(msg) if msg else ""
        h = "<div class=title>%s</div>" % esc(title) if heading else ""
        return page(title, b + h + m + inner, active, one=True)

    def nav_row(icon, name, st, href):
        return ('<a class="srow wrap" href="%s"><span class=ic>%s</span><span class=tx><b>%s</b><span>%s</span></span>'
                '<span class=go>&rsaquo;</span></a>') % (esc(href), svg(icon), esc(name), esc(st))

    def sel(name, items, cur, extra=""):
        return '<select name="%s" %s>%s</select>' % (name, extra, "".join(
            '<option value="%s"%s>%s</option>' % (esc(v), " selected" if str(v) == str(cur) else "", esc(l)) for v, l in items))

    def onoff(action, key, on, back):
        return ('<form method=post action="%s"><input type=hidden name=k value="%s"><input type=hidden name=back value="%s">'
                '<button class="oo %s">%s</button></form>') % (action, esc(key), esc(back), "on" if on else "off", "ON" if on else "OFF")

    def switch_row(name, action, key, on, back, icon=""):
        ic = "<span class=ic>%s</span>" % svg(icon) if icon else ""
        return '<div class=srow>%s<span class=tx><b>%s</b></span>%s</div>' % (ic, esc(name), onoff(action, key, on, back))

    def safe_back(req, default, roots):
        back = req.form.get("back", default)
        if not back.startswith(roots) or "//" in back or "\n" in back or "\r" in back:
            return default
        return back

    def ratio():
        return "%d/%d" % (app.size[0], app.size[1])

    # ---------------- Home ----------------
    def banners():
        out = ""
        if s["admin_password"] in STARTING_PASSWORDS:
            out += '<div class="banner warn"><a href=/wifi/password><b>Change the password</b></a></div>'
        u = app.updater
        if u.available() and not u.trial:
            out += '<div class="banner uup"><a href=/updates><b>Version %s is available</b></a></div>' % esc(u.latest["version"])
        return out

    def feeds_summary():
        n = sum(1 for f in BUILTIN if app.live.feature(f["k"]))
        out = ["%d built-in on" % n] if n else []
        for src, name, used in (("m", "Mintyserver", s["feat_feed"]), ("h", "Home Assistant", app.ha.on())):
            if used:
                out.append("%s %d of %d on" % ((name,) + tuple(app.feed.on_of(src))))
        return " · ".join(out) or "None on"

    def panel_state():
        """What the panel is doing that its picture does not tell: "paused", "dark" or ""."""
        if app.engine.paused:
            return "paused"
        return "dark" if app.bright.dark() and time.time() >= app.bright.wake_until else ""

    def state_line(st):
        """Below the picture: why the panel is dark. The other line shows while the board does not answer."""
        out = '<div class="hst off" id=off hidden><b>Can\'t reach the board</b><span>Trying again</span></div>'
        if st == "paused":
            out += ('<div class=hst id=hst><b>The display is paused</b><form method=post action=/action><input type=hidden name=a value=system>'
                    '<input type=hidden name=do value=resume><button>Resume</button></form></div>')
        elif st == "dark":
            out += "<div class=hst id=hst><b>Dark period until %s</b></div>" % esc(s["dark_to"])
        return out

    def home(req):
        pv = ('<img id=pv class=hpv style="aspect-ratio:%s" src="/preview.png" alt="What the panel shows">'
              '<script>setInterval(function(){var i=document.getElementById("pv");if(i&&!document.hidden)'
              'i.src="/preview.png?"+Date.now()},700)</script>') % ratio()
        rows = nav_row("list", "Display order", order.summary(s["order"]), "/display/order")
        rows += nav_row("grid", "Feeds", feeds_summary(), "/feeds")
        rows += nav_row("news", "Display a message", "%d waiting" % len(app.scheduled.list()) if app.scheduled.list() else "", "/message")
        remove = ""
        if app.engine.note_mode:      # a command, not a way into a page, so it is a button
            remove = ('<form method=post action=/action class=acts><input type=hidden name=a value=mode><input type=hidden name=m value=dmd>'
                      '<button>Remove message now</button></form>')
        on, can = bool(app.engine.playing), app.playing.available()
        if on:           # the drop-down is there only while the panel shows Spotify; a choice counts at once
            remove += ('<div class=hplay><form method=post action=/playing><input type=hidden name=a value=stop><button class=alt>Stop Spotify &ldquo;Now Playing&rdquo;</button></form>'
                       '<form method=post action=/playing><input type=hidden name=a value=how><label for=how>Show it</label>'
                       '<select name=how id=how onchange="this.form.submit()">%s</select></form></div>') % "".join(
                '<option value="%s"%s>%s</option>' % (k, " selected" if k == s["playing_for"] else "", n) for k, n in playing.HOW_LONG)
        elif can:
            remove += ('<form method=post action=/playing class=hplay><input type=hidden name=a value=show>'
                       '<button>Show Spotify &ldquo;Now Playing&rdquo;</button></form>')
        fb = "" if not app.live.football_ready() else "on" if s["football_on"] else "off"
        if fb:
            remove += ('<form method=post action=/football class=hplay><input type=hidden name=on value=%s><button class=%s>%s football scores</button></form>'
                       % (("0", "alt", "Stop") if fb == "on" else ("1", "fb", "Show")))
        st = panel_state()
        # three questions without an answer (twelve seconds) and the page says so; a single one is only weak Wi-Fi
        remove += ("""<script>(function(){var miss=0;function E(i){return document.getElementById(i)}
function heard(ok){if(!E("pv"))return;miss=ok?0:miss+1;var away=miss>2;E("off").hidden=!away;if(E("hst"))E("hst").hidden=away;E("pv").style.opacity=away?.35:""}
setInterval(function(){if(document.hidden)return;var c=new AbortController(),t=setTimeout(function(){c.abort()},3500);
fetch("/api/playing",{cache:"no-store",signal:c.signal}).then(function(r){clearTimeout(t);heard(true);if(r.status==401){location.reload();return}
return r.json().then(function(d){if(E("pv")&&(d.on!=%s||d.can!=%s||d.fb!="%s"||d.st!="%s"))location.reload()})},function(){heard(false)}).catch(function(){})},4000)})()</script>""") % (
            "true" if on else "false", "true" if can else "false", fb, st)
        return frame("Home", None, "<style>.one main{padding-bottom:78px}.banner{margin:6px 0;padding:7px 14px}.banner~.stack .srow{min-height:52px;padding:4px 0}</style>" + banners() + pv + state_line(st) + "<div class=stack>%s</div>" % rows + remove, heading=False)

    def api_playing(req):
        """Home asks every few seconds, so its buttons and the line below the picture follow the board."""
        fb = "" if not app.live.football_ready() else "on" if s["football_on"] else "off"
        return {"on": bool(app.engine.playing), "can": app.playing.available(), "fb": fb, "st": panel_state()}

    def playing_action(req):
        if req.method == "POST":
            if req.form.get("a") == "stop":
                app.engine.stop_playing()
            elif req.form.get("a") == "show":
                s.update({"playing_for": playing.HOW_LONG[0][0]})        # always starts as "Until the music stops"
                app.engine.show_playing(s["playing_for"])
            elif req.form.get("a") == "how" and app.engine.playing and req.form.get("how") in dict(playing.HOW_LONG):
                s.update({"playing_for": req.form["how"]})
                app.engine.show_playing(req.form["how"])
        return ("redirect", "/")

    def football_action(req):
        if req.method == "POST" and req.form.get("on") in ("0", "1") and app.live.football_ready():
            app.engine.show_football(req.form["on"] == "1")
        return ("redirect", "/")

    # ---------------- Display a message ----------------
    def colour_select(cur):
        names = {k: n for k, n, _rgb in messages.COLOURS}
        hexes = {k: "#%02x%02x%02x" % rgb for k, _n, rgb in messages.COLOURS}
        menu = "".join('<button type=button data-v="%s" data-c="%s"><i style="background:%s"></i>%s</button>' % (k, hexes[k], hexes[k], esc(names[k]))
                       for k, _n, _rgb in messages.COLOURS)
        return ('<label><span>Colour</span><div class=csel><input type=hidden name=colour id=mc value="%s">'
                '<button type=button class=cbtn id=cb aria-haspopup=listbox><i style="background:%s"></i><span>%s</span><b></b></button>'
                '<div class=cmenu id=cm hidden>%s</div></div></label>') % (cur, hexes[cur], esc(names[cur]), menu)

    def numbers(cur):
        vals = sorted(set(HOLD_NUMBERS) | {int(cur)})
        return [(v, str(v)) for v in vals]

    def message(req):
        it = app.scheduled.get(req.arg("edit", "")) if req.arg("edit", "") else None
        font, size, colour = messages.clean(*((it["font"], it["size"], it["colour"]) if it else (s["msg_font"], s["msg_size"], s["msg_colour"])), media_dir=app.media_dir)
        hold_n, hold_unit = int(s["msg_hold_n"] or 30), s["msg_hold_unit"]
        in_n, in_unit = 15, "minutes"
        vesta = (it.get("as") if it else s["msg_as"]) == "vesta"
        flap, strategy = bool(s["flip_effect"]), s["msg_strategy"]
        vmin = int(s["hold_min"] or 10)
        if it:
            hs = int(it["hold_s"])
            hold_n, hold_unit = (30, "forever") if hs <= 0 else ((hs // 3600, "hours") if hs % 3600 == 0 else (max(1, hs // 60), "minutes"))
            left = max(60, it["at"] - time.time())
            in_n, in_unit = (max(1, int(round(left / 3600.0))), "hours") if left >= 5400 else (max(1, int(round(left / 60.0))), "minutes")
            if vesta:
                flap, strategy, vmin = bool(it.get("flap", True)), it.get("strategy", strategy), max(1, hs // 60)
                hold_n, hold_unit = int(s["msg_hold_n"] or 30), s["msg_hold_unit"]
        if strategy not in note.STANDARD:
            strategy = note.STANDARD[0]
        waiting = len(app.scheduled.list())
        body = ("""<form method=post action=/message/send class="f mform" id=mf data-ask="Leave without sending?">
<input type=hidden name=edit value="%(edit)s">
<textarea name=text id=mt rows=2 maxlength=255 required>%(text)s</textarea>
<div class=rad><span>Send as</span><label><input type=radio name=as value=dmd%(asd)s> DMD</label><label><input type=radio name=as value=vesta%(asv)s> Vestaboard</label>%(i)s</div>
<div id=dmd>
<div class=two><label><span>Font</span>%(font)s</label><label><span>Text size</span>%(size)s</label></div>
<div class=two>%(colour)s<label><span>Display message for</span><span class=pair>%(hn)s%(hu)s</span></label></div>
</div>
<div id=vb hidden>
<label class=drow><b>Virtual flip flaps</b><input type=checkbox name=flap value=1%(flap)s></label>
<div class=two><label><span>Transition</span>%(strategy)s</label><label><span>Show a message for</span>%(vmin)s</label></div>
</div>
<div class=mled id=ml style="aspect-ratio:%(ratio)s"><img id=mp alt="Preview"></div>
<div class=actbar><a class=slim href=/message/scheduled>Scheduled messages &middot; %(waiting)d of %(max)d waiting &rsaquo;</a>
<div class=two2><button type=button class="send sec" id=sl>Schedule</button><button type=button class=send id=sb>Send now</button></div></div>
<div class=shade id=sh hidden></div>
<div class=sheet id=st hidden><div class=title>When to send</div>
<div class=two><label><span>Send</span>%(when)s</label><label><span>&nbsp;</span>%(inn)s</label><label><span>&nbsp;</span>%(inu)s</label></div>
<button class=send>Schedule</button></div>
<div class=sheet id=hs hidden><div class=title>DMD or Vestaboard</div>
<p><b>DMD</b> shows a message of up to %(maxt)d characters in the colour you choose. A long one scrolls.</p>
<p><b>Vestaboard</b> shows a white message on a virtual flip-flap board, up to 3 rows of 15 characters.</p>
<button type=button class=wide id=hc>Close</button></div>
</form>
<script>(function(){var f=document.getElementById("mf"),b=document.getElementById("sb"),sheet=document.getElementById("st"),
shade=document.getElementById("sh"),img=document.getElementById("mp"),box=document.getElementById("ml"),t,held=false,pw=%(pw)d,ph=%(ph)d,d,
ta=f.elements.text,good=ta.value;
function q(n){return encodeURIComponent(f.elements[n].value)}
function vesta(){return f.elements.as.value=="vesta"}
function vfit(s){var L=[];s.replace(/\\|/g,"\\n").split("\\n").forEach(function(p){var cur="";
p.split(/\\s+/).filter(Boolean).forEach(function(w){while(w.length>15){if(cur){L.push(cur);cur=""}L.push(w.slice(0,15));w=w.slice(15)}
if(cur&&cur.length+1+w.length>15){L.push(cur);cur=""}cur=cur?cur+" "+w:w});L.push(cur)});
while(L.length&&!L[L.length-1])L.pop();return L.length<=3}
function draw(){img.src=vesta()?"/message/preview.png?as=vesta&t="+q("text"):
"/message/preview.png?t="+q("text")+"&f="+q("font")+"&z="+q("size")+"&c="+q("colour")}
img.onload=function(){var long=!vesta()&&img.naturalWidth/img.naturalHeight>pw/ph+0.01;box.className=long?"mled sc":"mled";
if(long){box.style.setProperty("--w",box.clientWidth+"px");box.style.setProperty("--d",((pw+img.naturalWidth/4)/60)+"s")}};
function later(){clearTimeout(d);d=setTimeout(draw,250)}
function mode(){var v=vesta();document.getElementById("dmd").hidden=v;document.getElementById("vb").hidden=!v;
if(v){while(ta.value&&!vfit(ta.value))ta.value=ta.value.slice(0,-1);good=ta.value}draw()}
ta.oninput=function(){if(vesta()){if(vfit(ta.value))good=ta.value;else ta.value=good}later()};
f.elements.font.onchange=draw;f.elements.size.onchange=draw;
Array.prototype.forEach.call(f.elements.as,function(r){r.onchange=mode});
var cb=document.getElementById("cb"),cm=document.getElementById("cm");
cb.onclick=function(){cm.hidden=!cm.hidden};
Array.prototype.forEach.call(cm.children,function(o){o.onclick=function(){f.elements.colour.value=o.dataset.v;
cb.children[0].style.background=o.dataset.c;cb.children[1].textContent=o.textContent;cm.hidden=true;draw()}});
function open(){if(!f.reportValidity())return;sheet.hidden=false;shade.hidden=false}
function now(){if(!f.reportValidity())return;f.elements.when.value="now";f.submit()}
b.onpointerdown=function(){held=false;clearTimeout(t);t=setTimeout(function(){held=true;b.textContent="Schedule"},500)};
b.onpointerup=function(){clearTimeout(t);if(held){held=false;b.textContent="Send now";open()}else now()};
b.onpointerleave=b.onpointercancel=function(){clearTimeout(t);held=false;b.textContent="Send now"};
document.getElementById("sl").onclick=open;
b.oncontextmenu=function(){return false};
b.onkeydown=function(e){if(e.key=="Enter"||e.key==" "){e.preventDefault();now()}};
var help=document.getElementById("hs");
document.getElementById("hi").onclick=function(){help.hidden=false;shade.hidden=false};
document.getElementById("hc").onclick=shade.onclick=function(){sheet.hidden=help.hidden=shade.hidden=true};
mode()})()</script>""") % {
            "edit": esc(it["id"]) if it else "", "text": esc(it["text"]) if it else "",
            "asd": "" if vesta else " checked", "asv": " checked" if vesta else "",
            "flap": " checked" if flap else "",
            "strategy": sel("strategy", [(k, note.STANDARD_NAMES[k]) for k in note.STANDARD], strategy),
            "vmin": sel("vmin", [(v, "%d minute%s" % (v, "" if v == 1 else "s")) for v, _l in numbers(vmin)], vmin),
            "font": sel("font", messages.font_choices(app.media_dir), font), "size": sel("size", messages.SIZES, size),
            "colour": colour_select(colour), "hn": sel("hold_n", numbers(hold_n), hold_n), "hu": sel("hold_unit", HOLD_UNITS, hold_unit),
            "i": '<button type=button class=ibtn id=hi aria-label="About DMD and Vestaboard">%s</button>' % svg("info"), "maxt": messages.MAX_TEXT,
            "ratio": ratio(), "waiting": waiting, "max": messages.MAX_WAITING,
            "when": sel("when", (("in", "In"), ("now", "Now")), "in"), "inn": sel("in_n", numbers(in_n), in_n),
            "inu": sel("in_unit", (("minutes", "minutes"), ("hours", "hours")), in_unit),
            "pw": app.size[0], "ph": app.size[1]}
        msg = "Five messages are already waiting" if req.arg("full") else ""
        return frame("Display a message", ("/", "Home"), body, msg=msg)

    def _int(v, default, lo, hi):
        try:
            return max(lo, min(hi, int(float(v))))
        except (TypeError, ValueError):
            return default

    def message_send(req):
        if req.method != "POST":
            return ("redirect", "/message")
        text = req.form.get("text", "").strip()[:messages.MAX_TEXT]
        if not text:
            return ("redirect", "/message")
        font, size, colour = messages.clean(req.form.get("font"), req.form.get("size"), req.form.get("colour"), app.media_dir)
        edit = req.form.get("edit", "")
        later = req.form.get("when") == "in"
        at = time.time() + _int(req.form.get("in_n"), 15, 1, 999) * UNIT_S.get(req.form.get("in_unit", "minutes"), 60)
        if req.form.get("as") == "vesta":
            # As a Vestaboard (2.6.0): 3 rows of 15 tiles, flap flips or not, one of its six transitions.
            if not note.fits(text):
                return ("redirect", "/message")
            flap = req.form.get("flap") == "1"
            strategy = req.form.get("strategy") if req.form.get("strategy") in note.STANDARD else note.STANDARD[0]
            vmin = _int(req.form.get("vmin"), 10, 1, 999)
            s.update({"msg_as": "vesta", "flip_effect": flap, "msg_strategy": strategy, "hold_min": vmin})
            if later:
                if not app.scheduled.add(text, font, size, colour, vmin * 60, at, replace=edit or None,
                                         extra={"as": "vesta", "flap": flap, "strategy": strategy}):
                    return ("redirect", "/message?full=1")
                return ("redirect", "/message/scheduled")
            if edit:
                app.scheduled.cancel(edit)
            app.show_vesta_message(text, flap, strategy, vmin * 60)
            return ("redirect", "/")
        unit = req.form.get("hold_unit", "minutes")
        unit = unit if unit in ("minutes", "hours", "forever") else "minutes"
        n = _int(req.form.get("hold_n"), 30, 1, 999)
        hold_s = 0 if unit == "forever" else n * UNIT_S[unit]
        s.update({"msg_as": "dmd", "msg_font": font, "msg_size": size, "msg_colour": colour, "msg_hold_n": n, "msg_hold_unit": unit})
        if later:
            if not app.scheduled.add(text, font, size, colour, hold_s, at, replace=edit or None):
                return ("redirect", "/message?full=1")
            return ("redirect", "/message/scheduled")
        if edit:
            app.scheduled.cancel(edit)
        app.show_web_message(text, font, size, colour, hold_s)
        return ("redirect", "/")

    def message_preview(req):
        import io
        from PIL import Image
        if req.arg("as") == "vesta":                     # the grid of tiles, as the panel will show it
            img = note.render(note.text_to_board(req.arg("t", "")[:messages.MAX_TEXT]), app.size, note.TEXT_RGB,
                              int(s["tile_grey"]), bool(s["hinge"]))
        else:
            _kind, img = messages.preview(req.arg("t", "")[:messages.MAX_TEXT], req.arg("f", ""), req.arg("z", ""), req.arg("c", ""),
                                          app.size, app.media_dir)
        if req.arg("crop"):                              # the list of waiting messages: the start of the line is enough
            img = img.crop((0, 0, app.size[0], app.size[1]))
        img = img.resize((img.width * 4, img.height * 4), Image.NEAREST)
        out = io.BytesIO()
        img.save(out, "PNG")
        return ("raw", 200, out.getvalue(), "image/png", {"Cache-Control": "no-store"})

    def when_text(at):
        lt, now = time.localtime(at), time.localtime()
        day = "Today" if lt[:3] == now[:3] else ("Tomorrow" if time.localtime(time.time() + 86400)[:3] == lt[:3] else time.strftime("%a", lt))
        return "%s %s" % (day, time.strftime("%H:%M", lt))

    def hold_text(hold_s):
        if hold_s <= 0:
            return "until changed"
        if hold_s % 3600 == 0:
            return "for %d hour%s" % (hold_s // 3600, "" if hold_s == 3600 else "s")
        return "for %d minute%s" % (hold_s // 60, "" if hold_s == 60 else "s")

    def scheduled(req):
        rows = ""
        for i in app.scheduled.list():
            q = urllib.parse.urlencode({"t": i["text"], "f": i["font"], "z": i["size"], "c": i["colour"], "crop": 1,
                                        **({"as": "vesta"} if i.get("as") == "vesta" else {})})
            rows += ('<div class=sched><div class=l><img style="aspect-ratio:%s" src="/message/preview.png?%s" alt="%s"><small>%s &middot; %s</small></div>'
                     '<a class="btn alt" href="/message?edit=%s">Edit</a>'
                     '<form method=post action=/message/cancel><input type=hidden name=id value="%s"><button class=bad>Remove</button></form></div>') % (
                ratio(), esc(q), esc(i["text"]), esc(when_text(i["at"])), esc(hold_text(int(i["hold_s"]))), esc(i["id"]), esc(i["id"]))
        if not rows:
            rows = "<div class=note>None waiting</div>"
        return frame("Scheduled messages", ("/message", "Display a message"), rows + undo_bar(app, esc, "message"))

    def message_cancel(req):
        if req.method == "POST":
            it = app.scheduled.get(req.form.get("id", ""))
            if it:
                app.scheduled.cancel(it["id"])
                set_undo(app, "message", "Message", "/message/scheduled", lambda: app.scheduled.bring_back(it))
        return ("redirect", "/message/scheduled")

    # ---------------- Settings ----------------
    def settings_menu(req):
        probs = len(diagnostics.problems(app))
        font, size = clockfonts.picked(s)
        colour = dict((k, n) for k, n, _s, _h in clockfonts.COLOURS).get(s["clock_colour"], "Red")
        rows = nav_row("clock", "Clock setup", "%s %d · %s · %s" % (font_name(font), size, colour, "24h" if "%H" in s["clock_format"] else "12h"),
                       "/display/clock")
        rows += nav_row("mini", "Mini clock setup", CLOCK_SIZES[s["corner_clock_size"]] if s["always_clock"] else "Off", "/settings/miniclock")
        rows += nav_row("slide", "Board setup", "Brightness %d%% · Dark period %s" % (
            int(s["brightness"]), "%s to %s" % (s["dark_from"], s["dark_to"]) if s["dark_on"] else "off"), "/display")
        rows += nav_row("film", "Animation and font manager", "%d animations · %d fonts" % (
            app.library.total, len(messages.font_choices(app.media_dir))), "/files")
        rows += nav_row("link", "Wi-Fi settings", "Connected" if app.network_ok() else "Not connected", "/wifi")
        rows += nav_row("pulse", "Diagnostics", "Paused" if app.engine.paused else "No problems found" if not probs
                        else "%d thing%s to look at" % (probs, "" if probs == 1 else "s"), "/diag")
        rows += nav_row("star", "Splash screen", "%d second%s" % (int(s["splash_secs"]), "" if int(s["splash_secs"]) == 1 else "s")
                        if s["splash_on"] else "Off", "/settings/splash")
        return frame("Settings", None, "<div class=stack>%s</div>" % rows, "/settings")

    def miniclock(req):
        """The small clock at the top right of feeds and animations."""
        here = "/settings/miniclock"
        if req.method == "POST":
            if req.form.get("k") == "clock":
                if not already(req, bool(s["always_clock"])):
                    s.update({"always_clock": not s["always_clock"]})
                return ("redirect", here)
            if req.form.get("size") in CLOCK_SIZES:
                s.update({"corner_clock_size": req.form["size"]})
            return ("redirect", "/settings")
        body = ('<div class=stack>%s</div><form method=post action=%s class=f><label><span>Mini clock size</span>%s</label>'
                '<div class=actbar><button class=send>Save</button></div></form>') % (
            switch_row("Show mini clock", here, "clock", bool(s["always_clock"]), here, "mini"), here,
            sel("size", list(CLOCK_SIZES.items()), s["corner_clock_size"]))
        return frame("Mini clock setup", ("/settings", "Settings"), body, "/settings")

    def splash(req):
        if req.method == "POST":
            if req.form.get("k") == "splash":
                if not already(req, bool(s["splash_on"])):
                    s.update({"splash_on": not s["splash_on"]})
            else:
                s.update({"splash_secs": _int(req.form.get("splash_secs"), 3, 1, 10)})
                return ("redirect", "/settings")
            return ("redirect", "/settings/splash")
        body = ('<div class=stack>%s</div><form method=post action=/settings/splash class=f><label><span>Seconds</span>%s</label>'
                '<div class=actbar><button class=send>Save</button></div></form>') % (
            switch_row("Splash screen", "/settings/splash", "splash", bool(s["splash_on"]), "/settings/splash"),
            sel("splash_secs", [(v, str(v)) for v in SPLASH_SECONDS], int(s["splash_secs"])))
        return frame("Splash screen", ("/settings", "Settings"), body, "/settings")

    return {
        "/": (home, False), "/api/playing": (api_playing, False), "/what": (lambda req: ("redirect", "/display/order"), False),      # What to display, gone in 2.8.0
        "/message": (message, False), "/message/send": (message_send, False), "/message/preview.png": (message_preview, False),
        "/message/scheduled": (scheduled, False), "/message/cancel": (message_cancel, False),
        "/playing": (playing_action, False), "/football": (football_action, False),
        "/settings": (settings_menu, False), "/settings/splash": (splash, False), "/settings/miniclock": (miniclock, False),
    }
