"""Home, Send a message, What to display and Settings (2.3.0). Like the Feeds pages, each
one fits a phone screen without scrolling, and the button that finishes a page sits at
the bottom of the screen."""
import time
import urllib.parse

from .. import APP_NAME, STARTING_PASSWORDS, VERSION, messages, note, playing, system
from ..screens import PANEL_TESTS
from .feeds_pages import svg

HOLD_NUMBERS = (1, 2, 3, 4, 5, 10, 15, 20, 30, 45)
HOLD_UNITS = (("minutes", "minutes"), ("hours", "hours"), ("forever", "Until I change it"))
SPLASH_SECONDS = (1, 2, 3, 4, 5, 8, 10)
UNIT_S = {"minutes": 60, "hours": 3600}


def routes(app, page, esc):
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
            out += '<div class="banner warn"><a href=/wifi><b>Change the password</b></a></div>'
        u = app.updater
        if u.trial:
            out += "<div class=banner><b>Version %s is on trial</b></div>" % VERSION
        elif u.available():
            out += '<div class=banner><a href=/updates><b>Version %s is available</b></a></div>' % esc(u.latest["version"])
        return out

    def what_summary():
        on = [n for k, n in (("gif_on", "Animations"), ("clock_on", "Clock")) if s[k]]
        return ", ".join(on) if on else "Clock"

    def home(req):
        pv = ('<img id=pv class=hpv style="aspect-ratio:%s" src="/preview.png" alt="What the panel shows">'
              '<script>setInterval(function(){var i=document.getElementById("pv");if(i&&!document.hidden)'
              'i.src="/preview.png?"+Date.now()},700)</script>') % ratio()
        rows = nav_row("news", "Send a message to your " + APP_NAME, "%d waiting" % len(app.scheduled.list())
                       if app.scheduled.list() else "", "/message")
        rows += nav_row("grid", "What to display", what_summary(), "/what")
        remove = ""
        if app.engine.note_mode:      # a command, not a way into a page, so it is a button
            remove = ('<form method=post action=/action class=acts><input type=hidden name=a value=mode><input type=hidden name=m value=dmd>'
                      '<button>Remove message now</button></form>')
        if app.engine.playing:
            remove += ('<form method=post action=/playing class=acts><input type=hidden name=a value=stop>'
                       '<button>Stop showing Spotify</button></form>')
        elif app.playing.available():
            remove += ('<form method=post action=/playing class=hplay><input type=hidden name=a value=show>'
                       '<select name=how aria-label="For how long">%s</select><button>Show what&#39;s playing</button></form>') % "".join(
                '<option value="%s"%s>%s</option>' % (k, " selected" if k == s["playing_for"] else "", n) for k, n in playing.HOW_LONG)
        return frame("Home", None, banners() + pv + "<div class=stack>%s</div>" % rows + remove, heading=False)

    def playing_action(req):
        if req.method == "POST":
            if req.form.get("a") == "stop":
                app.engine.stop_playing()
            elif req.form.get("how") in dict(playing.HOW_LONG):
                s.update({"playing_for": req.form["how"]})
                app.engine.show_playing(req.form["how"])
        return ("redirect", "/")

    # ---------------- What to display ----------------
    WHAT = (("gif_on", "Animations"), ("clock_on", "Clock"), ("spotify_art", "Album picture with what's playing"))

    def what(req):
        rows = "".join(switch_row(n, "/what/toggle", k, bool(s[k]), "/what") for k, n in WHAT
                       if k != "spotify_art" or app.playing.available())
        return frame("What to display", ("/", "Home"), "<div class=stack>%s</div>" % rows)

    def what_toggle(req):
        k = req.form.get("k", "")
        if req.method == "POST" and k in dict(WHAT):
            s.update({k: not s[k]})
        return ("redirect", "/what")

    # ---------------- Send a message ----------------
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
        label = "Schedule" if it else "Send"
        body = ("""<form method=post action=/message/send class="f mform" id=mf>
<input type=hidden name=edit value="%(edit)s">
<textarea name=text id=mt rows=2 maxlength=255 required>%(text)s</textarea>
<div class=rad><span>Send as</span><label><input type=radio name=as value=dmd%(asd)s> DMD</label><label><input type=radio name=as value=vesta%(asv)s> Vestaboard</label></div>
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
<button type=button class=send id=sb>%(label)s</button></div>
<div class=shade id=sh hidden></div>
<div class=sheet id=st hidden><div class=title>When to send</div>
<div class=two><label><span>Send</span>%(when)s</label><label><span>&nbsp;</span>%(inn)s</label><label><span>&nbsp;</span>%(inu)s</label></div>
<button class=send>Schedule</button></div>
</form>
<script>(function(){var f=document.getElementById("mf"),b=document.getElementById("sb"),sheet=document.getElementById("st"),
shade=document.getElementById("sh"),img=document.getElementById("mp"),box=document.getElementById("ml"),t,held=false,edit=%(isedit)s,pw=%(pw)d,ph=%(ph)d,d,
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
b.onpointerup=function(){clearTimeout(t);if(held||edit){held=false;b.textContent="%(label)s";open()}else now()};
b.onpointerleave=b.onpointercancel=function(){clearTimeout(t);held=false;b.textContent="%(label)s"};
b.oncontextmenu=function(){return false};
b.onkeydown=function(e){if(e.key=="Enter"||e.key==" "){e.preventDefault();if(edit)open();else now()}};
shade.onclick=function(){sheet.hidden=true;shade.hidden=true};
mode()})()</script>""") % {
            "edit": esc(it["id"]) if it else "", "text": esc(it["text"]) if it else "",
            "asd": "" if vesta else " checked", "asv": " checked" if vesta else "",
            "flap": " checked" if flap else "",
            "strategy": sel("strategy", [(k, note.STANDARD_NAMES[k]) for k in note.STANDARD], strategy),
            "vmin": sel("vmin", [(v, "%d minute%s" % (v, "" if v == 1 else "s")) for v, _l in numbers(vmin)], vmin),
            "font": sel("font", messages.font_choices(app.media_dir), font), "size": sel("size", messages.SIZES, size),
            "colour": colour_select(colour), "hn": sel("hold_n", numbers(hold_n), hold_n), "hu": sel("hold_unit", HOLD_UNITS, hold_unit),
            "ratio": ratio(), "waiting": waiting, "max": messages.MAX_WAITING, "label": label,
            "when": sel("when", (("in", "In"), ("now", "Now")), "in"), "inn": sel("in_n", numbers(in_n), in_n),
            "inu": sel("in_unit", (("minutes", "minutes"), ("hours", "hours")), in_unit),
            "isedit": "true" if it else "false", "pw": app.size[0], "ph": app.size[1]}
        msg = "Five messages are already waiting" if req.arg("full") else ""
        return frame("Send a message to your " + APP_NAME, ("/", "Home"), body, msg=msg)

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
                     '<form method=post action=/message/cancel><input type=hidden name=id value="%s"><button class=bad>Cancel</button></form></div>') % (
                ratio(), esc(q), esc(i["text"]), esc(when_text(i["at"])), esc(hold_text(int(i["hold_s"]))), esc(i["id"]), esc(i["id"]))
        if not rows:
            rows = "<div class=note>None waiting</div>"
        return frame("Scheduled messages", ("/message", "Send a message"), rows)

    def message_cancel(req):
        if req.method == "POST":
            app.scheduled.cancel(req.form.get("id", ""))
        return ("redirect", "/message/scheduled")

    # ---------------- Settings ----------------
    def settings_menu(req):
        rows = nav_row("sun", "Splash screen", "%d seconds" % int(s["splash_secs"]) if s["splash_on"] else "Off", "/settings/splash")
        from .panel_pages import summary as panel_summary
        rows += nav_row("chip", "Display panel hardware", panel_summary(s), "/settings/panel")
        rows += nav_row("grid", "Tests", "", "/settings/tests")
        rows += nav_row("bolt", "System", "Paused" if app.engine.paused else "", "/settings/system")
        return frame("Settings", None, "<div class=stack>%s</div>" % rows, "/settings")

    def splash(req):
        if req.method == "POST":
            if req.form.get("k") == "splash":
                s.update({"splash_on": not s["splash_on"]})
            else:
                s.update({"splash_secs": _int(req.form.get("splash_secs"), 3, 1, 10)})
                return ("redirect", "/settings")
            return ("redirect", "/settings/splash")
        body = ('<div class=stack>%s</div><form method=post action=/settings/splash class=f><label><span>Seconds</span>%s</label>'
                '<div class=savebar><button class=big>Save</button></div></form>') % (
            switch_row("Splash screen", "/settings/splash", "splash", bool(s["splash_on"]), "/settings/splash"),
            sel("splash_secs", [(v, str(v)) for v in SPLASH_SECONDS], int(s["splash_secs"])))
        return frame("Splash screen", ("/settings", "Settings"), body, "/settings")

    def tests(req):
        btn = lambda v, n: '<button class=alt name=t value="%s">%s</button>' % (esc(v), esc(n))
        buttons = btn("colour", "Colour test") + "".join(btn(k, n) for k, n, _e, _f in PANEL_TESTS[:5]) + btn("logo", "Show logo")
        body = ('<form method=post action=/action class="acts two"><input type=hidden name=a value=test>'
                '<input type=hidden name=back value=/settings/tests>%s</form>'
                '<form method=post action=/action class=acts><input type=hidden name=a value=stoptest>'
                '<input type=hidden name=back value=/settings/tests><button class=alt>Stop the test</button></form>'
                '<a class=slim href=/diag>More panel tests &rsaquo;</a>') % buttons
        return frame("Tests", ("/settings", "Settings"), body, "/settings")

    def system_page(req):
        paused = app.engine.paused
        old = ('<button class=alt name=do value=old onclick="return confirm(\'Restart into the old system?\')">Switch to the old system</button>'
               if system.can_switch_old() else "")
        body = ('<form method=post action=/action class=acts><input type=hidden name=a value=system>'
                '<input type=hidden name=back value=/settings/system>'
                '<button class=alt name=do value=%s>%s</button>'
                '<button class=alt name=do value=reboot onclick="return confirm(\'Restart the Raspberry Pi?\')">Restart</button>'
                '<button class=bad name=do value=shutdown onclick="return confirm(\'Shut down? Switch the power off and on to start it again.\')">Shut down</button>'
                '%s</form>') % ("resume" if paused else "pause", "Resume display" if paused else "Pause display", old)
        return frame("System", ("/settings", "Settings"), body, "/settings")

    return {
        "/": (home, False), "/what": (what, False), "/what/toggle": (what_toggle, False),
        "/message": (message, False), "/message/send": (message_send, False), "/message/preview.png": (message_preview, False),
        "/message/scheduled": (scheduled, False), "/message/cancel": (message_cancel, False),
        "/playing": (playing_action, False),
        "/settings": (settings_menu, False), "/settings/splash": (splash, False), "/settings/tests": (tests, False),
        "/settings/system": (system_page, False),
    }
