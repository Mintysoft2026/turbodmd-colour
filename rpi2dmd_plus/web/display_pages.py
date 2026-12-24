"""The Clock setup page (2.5.0) and the Dark period page (2.6.0), reached from Board setup, and
the Display order page (2.7.0), reached from Home. Each fits a phone screen without scrolling and its Save button sits at the
bottom of the screen. The Clock page shows the clock as it is set up while you change it."""
import io
import json

from PIL import Image

from .. import clockfonts, fonts, gfx, order
from ..brightness import TIMES, fmt_hhmm, parse_hhmm


def routes(app, page, esc, font_name):
    from .feeds_pages import svg
    s = app.settings

    def font_list():
        """One list of fonts by name: Run, Bold, the ones that come with the board, then the card's."""
        return [k for k, _n, _z in clockfonts.FAMILIES] + fonts.list_fonts(app.media_dir)

    def sel(name, items, cur):
        return '<select name="%s" id="c_%s">%s</select>' % (name, name, "".join(
            '<option value="%s"%s>%s</option>' % (esc(v), " selected" if str(v) == str(cur) else "", esc(l)) for v, l in items))

    def clock(req):
        if req.method == "POST":
            return save(req)
        font, size = clockfonts.picked(s)
        fl = font_list()
        if font not in fl:
            font, size = "run", 18
        colour = s["clock_colour"] if s["clock_colour"] in clockfonts.COLOUR_KEYS else "red"
        names = {k: n for k, n, _st, _h in clockfonts.COLOURS}
        menu = "".join('<button type=button data-v="%s" data-c="%s"><i style="background:%s"></i>%s</button>' % (
            k, esc(clockfonts.swatch(k)), esc(clockfonts.swatch(k)), esc(names[k])) for k in clockfonts.COLOUR_KEYS)
        h24 = "%H" in s["clock_format"]
        body = ("""<a class=back href=/display>&lsaquo; Board setup</a><div class=title>Clock setup</div>
<form method=post action=/display/clock class="f cform" id=cf>
<label class=drow><b>Show clock</b><input type=checkbox name=clock_on value=1 id=co%(on)s></label>
<div id=cbody>
<div class=mled style="aspect-ratio:%(ratio)s"><img id=cp alt="The clock as it is set up"></div>
<div class=cap>Time format</div>
<div class=rad><label><input type=radio name=h24 value=0%(h12)s> 12h clock</label><label><input type=radio name=h24 value=1%(h24)s> 24h clock</label></div>
<label><span>Clock digits colour</span><div class=csel><input type=hidden name=colour value="%(colour)s">
<button type=button class=cbtn id=cb aria-haspopup=listbox><i style="background:%(sw)s"></i><span>%(cname)s</span><b></b></button>
<div class=cmenu id=cm hidden>%(menu)s</div></div></label>
<div class=two><label><span>Font</span>%(font)s</label><label><span>Size</span>%(size)s</label></div>
</div>
<div class=actbar><button class=send>Save</button></div></form>
<script>(function(){var f=document.getElementById("cf"),img=document.getElementById("cp"),co=document.getElementById("co"),
sizes=%(sizes)s,fs=f.elements.font,zs=f.elements.size,cb=document.getElementById("cb"),cm=document.getElementById("cm");
function q(n){return encodeURIComponent(f.elements[n].value)}
function draw(){img.src="/display/clock/preview.png?h="+q("h24")+"&c="+q("colour")+"&f="+q("font")+"&z="+q("size")+"&t="+Date.now()}
function show(){document.getElementById("cbody").hidden=!co.checked}
function fill(){var want=+zs.value,l=sizes[fs.value]||[16],best=l[0];zs.innerHTML="";
l.forEach(function(v){var o=document.createElement("option");o.value=v;o.textContent=v;zs.appendChild(o);
if(Math.abs(v-want)<Math.abs(best-want))best=v});zs.value=best}
co.onchange=show;fs.onchange=function(){fill();draw()};zs.onchange=draw;
Array.prototype.forEach.call(f.elements.h24,function(r){r.onchange=draw});
cb.onclick=function(){cm.hidden=!cm.hidden};
Array.prototype.forEach.call(cm.children,function(o){o.onclick=function(){f.elements.colour.value=o.dataset.v;
cb.children[0].style.background=o.dataset.c;cb.children[1].textContent=o.textContent;cm.hidden=true;draw()}});
setInterval(function(){if(!document.hidden&&co.checked)draw()},10000);show();draw()})()</script>""") % {
            "on": " checked" if s["clock_on"] else "", "ratio": "%d/%d" % app.size,
            "h12": "" if h24 else " checked", "h24": " checked" if h24 else "",
            "colour": colour, "sw": esc(clockfonts.swatch(colour)), "cname": esc(names[colour]), "menu": menu,
            "font": sel("font", [(k, font_name(k)) for k in fl], font),
            "size": sel("size", [(v, str(v)) for v in clockfonts.sizes_for(font)], size),
            "sizes": json.dumps({k: list(clockfonts.sizes_for(k)) for k in fl}),
        }
        return page("Clock setup", body, "/", one=True)

    def save(req):
        f = req.form
        c = {"clock_on": f.get("clock_on") == "1"}
        if "h24" in f:                                   # the rest is on the page only while the box is ticked
            c["clock_format"] = "%H:%M" if f.get("h24") == "1" else "%l:%M %p"
            if f.get("colour") in clockfonts.COLOUR_KEYS:
                c["clock_colour"] = f["colour"]
            if f.get("font") in font_list():
                c.update(clockfonts.store(f["font"], f.get("size", 18)))
            c.update(clock_fill="colour", clock_background="None", clock_align=4, clock_x=1, clock_y=1)
        s.update(c)
        return ("redirect", "/display")

    def preview(req):
        font = req.arg("f", "run")
        if font not in font_list():
            font = "run"
        img = clockfonts.face(app.size, req.arg("h", "1") == "1", req.arg("c", "red"), font, req.arg("z", "18"), app.media_dir)
        img = img.resize((img.width * 4, img.height * 4), Image.NEAREST)
        out = io.BytesIO()
        img.save(out, "PNG")
        return ("raw", 200, out.getvalue(), "image/png", {"Cache-Control": "no-store"})

    # ---------------- Dark period (2.6.0: its own page, reached from Board setup) ----------------
    def dark(req):
        if req.method == "POST":
            c = {"dark_on": req.form.get("dark_on") == "1"}
            for k in ("dark_from", "dark_to"):
                if req.form.get(k) in TIMES:
                    c[k] = req.form[k]
            s.update(c)
            return ("redirect", "/display")
        times = lambda k: sel(k, [(v, v) for v in TIMES], fmt_hhmm(parse_hhmm(s[k]) % 1440) if parse_hhmm(s[k]) >= 0 else TIMES[0])
        body = ("""<a class=back href=/display>&lsaquo; Board setup</a><div class=title>Dark period</div>
<form method=post action=/display/dark class="f cform">
<label class=drow><b>Dark period</b><input type=checkbox name=dark_on value=1 id=dk%s></label>
<div class=dnote id=dk0>Screen stays on all the time</div>
<div id=dk1><div class=dnote>Turn off the screen between these times</div><div class=dtimes>%s<span>and</span>%s</div></div>
<div class=actbar><button class=send>Save</button></div></form>
<script>(function(){var c=document.getElementById("dk");function f(){document.getElementById("dk0").hidden=c.checked;
document.getElementById("dk1").hidden=!c.checked}c.onchange=f;f()})()</script>""") % (
            " checked" if s["dark_on"] else "", times("dark_from"), times("dark_to"))
        return page("Dark period", body, "/", one=True)

    # ---------------- Display order (2.7.0) ----------------
    def order_page(req):
        if req.method == "POST":
            f = req.form
            steps = [[f.get("k%d" % i, ""), f.get("t%d" % i, order.DEFAULT_SECS)] for i in range(1, order.MAX_STEPS + 1)]
            c = {"order": order.clean([st for st in steps if st[0]])}
            if f.get("transition") in gfx.TRANSITIONS + ["random"]:
                c["transition"] = f["transition"]
            if any(k == "anim" for k, _t in c["order"]):
                c["gif_on"] = True                       # listing Animations is what switches them on
            s.update(c)
            app.engine.order_changed()
            return ("redirect", "/")
        steps = order.clean(s["order"])
        kinds = order.offered(app)
        listed = [k for k, _n, _u in kinds]
        kinds += [(k, order.NAMES[k], False) for k, _t in steps if k not in listed and not listed.append(k)]
        rows = []
        for i in range(order.MAX_STEPS):
            kind, secs = steps[i] if i < len(steps) else ("", order.DEFAULT_SECS)
            opts = '<option value=""></option>' + "".join(
                '<option value="%s"%s%s>%s</option>' % (k, " selected" if k == kind else "", "" if usable else " data-off=1", esc(n))
                for k, n, usable in kinds)
            times = "".join('<option value="%d"%s>%s</option>' % (v, " selected" if v == secs else "", order.secs_name(v)) for v in order.SECONDS)
            rows.append('<div class=ostp><span class=n>%d</span><select class=k name=k%d aria-label="Step %d shows">%s</select>'
                        '<select class=t name=t%d aria-label="Step %d time">%s</select>'
                        '<button type=button class=bin title="Remove" aria-label="Remove step %d">%s</button></div>' % (
                            i + 1, i + 1, i + 1, opts, i + 1, i + 1, times, i + 1, svg("bin")))
        trans = sel("transition", [(t, "None" if t == "cut" else t.replace("-", " ").capitalize()) for t in gfx.TRANSITIONS] + [("random", "Random")], s["transition"])
        body = ("""<a class=back href=/>&lsaquo; Home</a><div class=title>Display order</div>
<form method=post action=/display/order class="f cform oform" id=of>%s
<button type=button class=oadd id=oa>+ Add another</button><div class=oagain>&#8635; then it starts again</div>
<label class=otr><span>Transition effect</span>%s</label>
<div class=actbar><button class=send>Save</button></div></form>
<script>(function(){var rows=[].slice.call(document.querySelectorAll(".ostp")),n=%d,add=document.getElementById("oa");
function K(i){return rows[i].querySelector(".k")}function T(i){return rows[i].querySelector(".t")}
function usable(o){return o.value&&o.dataset.off!="1"}
function free(){var a=K(n-1).value,b=K(0).value;return [].filter.call(K(0).options,function(o){return usable(o)&&o.value!=a&&o.value!=b})[0]}
function paint(){rows.forEach(function(r,i){r.hidden=i>=n;if(i>=n)K(i).value="";r.querySelector(".bin").style.visibility=n>1?"":"hidden"});
for(var i=0;i<n;i++){var k=K(i),p=n>1?K((i+n-1)%%n).value:"",x=n>1?K((i+1)%%n).value:"";
[].forEach.call(k.options,function(o){o.hidden=!o.value;o.disabled=o.value!=k.value&&(!usable(o)||o.value==p||o.value==x)})}
add.hidden=n>=%d||!free()}
function tidy(){for(var i=n-1;i>=0&&n>1;i--){if(K(i).value==K((i+n-1)%%n).value)drop(i)}}
function drop(i){for(var j=i;j<n-1;j++){K(j).value=K(j+1).value;T(j).value=T(j+1).value}n--;K(n).value=""}
rows.forEach(function(r,i){r.querySelector(".bin").onclick=function(){if(n>1){drop(i);tidy();paint()}};K(i).onchange=paint});
add.onclick=function(){var o=free();if(!o||n>=%d)return;K(n).value=o.value;T(n).value="%d";n++;paint()};paint()})()</script>""") % (
            "".join(rows), trans, len(steps), order.MAX_STEPS, order.MAX_STEPS, order.DEFAULT_SECS)
        return page("Display order", body, "/", one=True)

    return {"/display/clock": (clock, False), "/display/clock/preview.png": (preview, False), "/display/dark": (dark, False),
            "/display/order": (order_page, False)}
