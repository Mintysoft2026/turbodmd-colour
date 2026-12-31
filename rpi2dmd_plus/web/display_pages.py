"""The Clock setup page (2.5.0), reached from Settings, and the Display order page (2.7.0),
reached from Home. Each fits a phone screen without scrolling and its Save button sits at the
bottom of the screen. The Clock page shows the clock as it is set up while you change it."""
import io
import json

from PIL import Image

from .. import clockfonts, fonts, gfx, order, system


def routes(app, page, esc, font_name):
    from .feeds_pages import custom_choice, svg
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
        colour = s["clock_colour"] if clockfonts.known(s["clock_colour"]) else "red"
        names = {k: n for k, n, _st, _h in clockfonts.COLOURS}
        menu = "".join('<button type=button data-v="%s" data-c="%s"><i style="background:%s"></i>%s</button>' % (
            k, esc(clockfonts.swatch(k)), esc(clockfonts.swatch(k)), esc(names[k])) for k in clockfonts.COLOUR_KEYS) + custom_choice(colour)
        h24 = "%H" in s["clock_format"]
        body = ("""<a class=back href=/settings>&lsaquo; Settings</a><div class=title>Clock setup</div>
<form method=post action=/display/clock class="f cform" id=cf>
<div class=mled style="aspect-ratio:%(ratio)s"><img id=cp alt="The clock as it is set up"></div>
<div class=cap>Time format</div>
<div class=rad><label><input type=radio name=h24 value=0%(h12)s> 12h clock</label><label><input type=radio name=h24 value=1%(h24)s> 24h clock</label></div>
<label><span>Clock digits colour</span><div class=csel><input type=hidden name=colour value="%(colour)s">
<button type=button class=cbtn id=cb aria-haspopup=listbox><i style="background:%(sw)s"></i><span>%(cname)s</span><b></b></button>
<div class=cmenu id=cm hidden>%(menu)s</div></div></label>
<div class=two><label><span>Font</span>%(font)s</label><label><span>Size</span>%(size)s</label></div>
<label><span>Time zone</span>%(zone)s</label>
<div class=actbar><button class="send sv">Save</button></div></form>
<script>(function(){var f=document.getElementById("cf"),img=document.getElementById("cp"),
sizes=%(sizes)s,fs=f.elements.font,zs=f.elements.size,cb=document.getElementById("cb"),cm=document.getElementById("cm");
function q(n){return encodeURIComponent(f.elements[n].value)}
function draw(){img.src="/display/clock/preview.png?h="+q("h24")+"&c="+q("colour")+"&f="+q("font")+"&z="+q("size")+"&t="+Date.now()}
function fill(){var want=+zs.value,l=sizes[fs.value]||[16],best=l[0];zs.innerHTML="";
l.forEach(function(v){var o=document.createElement("option");o.value=v;o.textContent=v;zs.appendChild(o);
if(Math.abs(v-want)<Math.abs(best-want))best=v});zs.value=best}
fs.onchange=function(){fill();draw()};zs.onchange=draw;
Array.prototype.forEach.call(f.elements.h24,function(r){r.onchange=draw});
cb.onclick=function(){cm.hidden=!cm.hidden};
Array.prototype.forEach.call(cm.children,function(o){o.onclick=function(){f.elements.colour.value=o.dataset.v;
cb.children[0].style.background=o.dataset.c;cb.children[1].textContent=o.textContent;cm.hidden=true;draw()}});
setInterval(function(){if(!document.hidden)draw()},10000);draw();
var tz=f.elements.timezone;fetch("/api/timezones",{cache:"no-store"}).then(function(r){return r.json()}).then(function(d){var l=d.zones,v=tz.value;
if(l.indexOf(v)<0)l.unshift(v);tz.textContent="";l.forEach(function(z){tz.add(new Option(z.replace(/_/g," "),z,z==v,z==v))})}).catch(function(){})})()</script>""") % {
            "ratio": "%d/%d" % app.size,
            "h12": "" if h24 else " checked", "h24": " checked" if h24 else "",
            "colour": colour, "sw": esc(clockfonts.swatch(colour)), "cname": esc(clockfonts.colour_name(colour)), "menu": menu,
            "font": sel("font", [(k, font_name(k)) for k in fl], font),
            "size": sel("size", [(v, str(v)) for v in clockfonts.sizes_for(font)], size),
            "zone": sel("timezone", [(s["timezone"], s["timezone"].replace("_", " "))], s["timezone"]),
            "sizes": json.dumps({k: list(clockfonts.sizes_for(k)) for k in fl}),
        }
        return page("Clock setup", body, "/settings", one=True)

    def zones(req):
        """The several hundred time zones, asked for once the page is up, so that they don't hold it back."""
        return {"zones": system.timezones()}

    def save(req):
        f = req.form
        c = {"clock_fill": "colour", "clock_background": "None", "clock_align": 4, "clock_x": 1, "clock_y": 1}
        if f.get("h24") in ("0", "1"):
            c["clock_format"] = "%H:%M" if f["h24"] == "1" else "%l:%M %p"
        if clockfonts.known(f.get("colour")):
            c["clock_colour"] = f["colour"]
        if f.get("font") in font_list():
            c.update(clockfonts.store(f["font"], f.get("size", 18)))
        if f.get("timezone") in system.timezones():
            c["timezone"] = f["timezone"]
        s.update(c)
        return ("redirect", "/display/clock")

    def preview(req):
        font = req.arg("f", "run")
        if font not in font_list():
            font = "run"
        img = clockfonts.face(app.size, req.arg("h", "1") == "1", req.arg("c", "red"), font, req.arg("z", "18"), app.media_dir)
        img = img.resize((img.width * 4, img.height * 4), Image.NEAREST)
        out = io.BytesIO()
        img.save(out, "PNG")
        return ("raw", 200, out.getvalue(), "image/png", {"Cache-Control": "no-store"})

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
            return ("redirect", "/display/order")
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
<button type=button class=oadd id=oa>+ Add another</button><div class=oagain>&#8635; Repeat</div>
<label class=otr><span>Transition effect</span>%s</label>
<div class=actbar><button class="send sv">Save</button></div></form>
<script>(function(){var rows=[].slice.call(document.querySelectorAll(".ostp")),n=%d,add=document.getElementById("oa");
function K(i){return rows[i].querySelector(".k")}function T(i){return rows[i].querySelector(".t")}
function usable(o){return o.value&&o.dataset.off!="1"}
function free(){var a=K(n-1).value,b=K(0).value;return [].filter.call(K(0).options,function(o){return usable(o)&&o.value!=a&&o.value!=b})[0]}
function paint(){rows.forEach(function(r,i){r.hidden=i>=n;if(i>=n){K(i).options[0].disabled=false;K(i).value=""}r.querySelector(".bin").style.visibility=n>1?"":"hidden"});
for(var i=0;i<n;i++){var k=K(i),p=n>1?K((i+n-1)%%n).value:"",x=n>1?K((i+1)%%n).value:"";
[].forEach.call(k.options,function(o){o.hidden=!o.value;o.disabled=o.value!=k.value&&(!usable(o)||o.value==p||o.value==x)})}
add.hidden=n>=%d||!free();var c=add.form.classList,d=document.documentElement;c.toggle("roomy",n<=5);if(d.scrollHeight>innerHeight)c.remove("roomy")}
function tidy(){for(var i=n-1;i>=0&&n>1;i--){if(K(i).value==K((i+n-1)%%n).value)drop(i)}}
function drop(i){for(var j=i;j<n-1;j++){K(j).value=K(j+1).value;T(j).value=T(j+1).value}n--;K(n).value=""}
rows.forEach(function(r,i){r.querySelector(".bin").onclick=function(){if(n>1){drop(i);tidy();paint()}};K(i).onchange=paint});
add.onclick=function(){var o=free();if(!o||n>=%d)return;K(n).value=o.value;T(n).value="%d";n++;paint()};paint()})()</script>""") % (
            "".join(rows), trans, len(steps), order.MAX_STEPS, order.MAX_STEPS, order.DEFAULT_SECS)
        return page("Display order", body, "/", one=True)

    return {"/display/clock": (clock, False), "/api/timezones": (zones, False), "/display/clock/preview.png": (preview, False), "/display/dark": (lambda req: ("redirect", "/display"), False),      # on Board setup since 2.9.0
            "/display/order": (order_page, False)}
