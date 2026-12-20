"""The Clock page (2.5.0), reached from the Clock row on the Display page. It fits a phone
screen without scrolling, shows the clock as it is set up while you change it, and its
Save button sits at the bottom of the screen."""
import io
import json

from PIL import Image

from .. import clockfonts, fonts


def routes(app, page, esc, font_name):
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
        secs = min(clockfonts.SECONDS, key=lambda v: abs(v - float(s["clock_secs"])))
        body = ("""<a class=back href=/display>&lsaquo; Display</a><div class=title>Clock</div>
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
<label><span>Show the clock for</span>%(secs)s</label>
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
            "secs": sel("secs", [(v, "%d seconds" % v) for v in clockfonts.SECONDS], secs),
            "sizes": json.dumps({k: list(clockfonts.sizes_for(k)) for k in fl}),
        }
        return page("Clock", body, "/display", one=True)

    def save(req):
        f = req.form
        c = {"clock_on": f.get("clock_on") == "1"}
        if "h24" in f:                                   # the rest is on the page only while the box is ticked
            c["clock_format"] = "%H:%M" if f.get("h24") == "1" else "%l:%M %p"
            if f.get("colour") in clockfonts.COLOUR_KEYS:
                c["clock_colour"] = f["colour"]
            if f.get("font") in font_list():
                c.update(clockfonts.store(f["font"], f.get("size", 18)))
            try:
                if int(f.get("secs", "")) in clockfonts.SECONDS:
                    c["clock_secs"] = int(f["secs"])
            except ValueError:
                pass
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

    return {"/display/clock": (clock, False), "/display/clock/preview.png": (preview, False)}
