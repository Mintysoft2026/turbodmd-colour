"""The Animation and font manager (2.8.0; the Files pages of 2.4.0). Each fits a phone screen without scrolling.

  /files            the menu: Add animations, Add fonts, Installed animations, Installed fonts
  /files/add        send animations to the card
  /files/addfonts   send fonts to the card
  /files/folders    the animation folders: ON/OFF to play each one, a bin to delete it
  /files/fonts      every font by name with a picture of it, Delete for the ones on the card
  /files/font.png   that picture: the first letters of the font's name drawn in the font
  /files/copy       for the TurboDMD card maker, a Windows program: the folders, the animations in one (f), one of those (g)
"""
import io
import json
import os
import shutil

from PIL import Image

from .. import fonts, messages, uploads
from .feeds_pages import already, svg

# Shows as many rows as the screen has room for. When there are more, Previous and Next stand at the foot. The
# page holds every row, so turning a page asks the board for nothing. p, the first row shown, goes along with
# ON/OFF and Delete, so that the same rows are there afterwards.
FILLER = """<script>(function(){var d=document,box=d.querySelector(".fill"),rows=[].slice.call(box.children),n=rows.length,first=%d,per,
bar=d.querySelector(".pager"),b=bar.querySelectorAll("button");
function lay(){if(!d.contains(box))return;rows.forEach(function(r){r.hidden=false});bar.hidden=true;
var h=Math.max.apply(null,rows.map(function(r){return r.getBoundingClientRect().height})),room=innerHeight-76-(box.getBoundingClientRect().top+scrollY);
per=Math.floor(room/h);if(per<n){bar.hidden=false;per=Math.max(1,Math.floor((room-bar.offsetHeight)/h))}show(first)}
function show(at){first=Math.floor(Math.max(0,Math.min(at,n-1))/per)*per;rows.forEach(function(r,i){r.hidden=i<first||i>=first+per});
b[0].classList.toggle("none",!first);b[1].classList.toggle("none",first+per>=n);
bar.querySelector("small").textContent="Page "+(first/per+1)+" of "+Math.ceil(n/per);
[].forEach.call(d.querySelectorAll("input[name=p]"),function(i){i.value=first})}
b[0].onclick=function(){show(first-per)};b[1].onclick=function(){show(first+per)};
window.onresize=lay;lay()})()</script>"""
PAGER = ('<div class="pager foot" hidden><button type=button class="btn alt">Previous</button><small></small>'
         '<button type=button class="btn alt">Next</button></div>')
LOOSE = "(no folder)"
BIN = ('<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
       'stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>')
PREVIEW_LETTERS = 7
PREVIEW_SIZE = (118, 20)
PREVIEW_COLOUR = (255, 179, 0)


def font_preview(key, shown, media_dir):
    """The first letters of the font's name, drawn in that font as lit dots on black."""
    text = shown[:PREVIEW_LETTERS]
    w, h = PREVIEW_SIZE
    img = Image.new("RGB", (w, h), (0, 0, 0))
    if key == "classic":
        fonts.draw_text(img, text, 2, (h - 14) // 2, PREVIEW_COLOUR, scale=2)
        return img
    name, size = (messages._TTF[key][0], messages._TTF[key][1]["medium"]) if key in messages._TTF else (key, 16)
    for _try in range(4):                               # a tall or wide font is drawn smaller until it fits
        mask = fonts.text_mask(text, fonts.truetype(name, size, media_dir))
        if (mask.width <= w - 4 and mask.height <= h - 2) or size <= 8:
            break
        size = max(8, int(size * min((w - 4) / mask.width, (h - 2) / mask.height)))
    mask = mask.crop((0, 0, min(mask.width, w - 4), min(mask.height, h - 2)))
    img.paste(Image.new("RGB", mask.size, PREVIEW_COLOUR), (2, (h - mask.height) // 2), mask)
    return img


def routes(app, page, esc):
    s = app.settings
    BACK = ("/files", "Animation and font manager")

    def frame(title, back, inner, msg=""):
        b = '<a class=back href="%s">&lsaquo; %s</a>' % (esc(back[0]), esc(back[1])) if back else ""
        m = '<div class="banner warn">%s</div>' % esc(msg) if msg else ""
        return page(title, b + "<div class=title>%s</div>" % esc(title) + m + inner, "/settings", one=True)

    def nav_row(icon, name, st, href):
        return ('<a class=srow href="%s"><span class=ic>%s</span><span class=tx><b>%s</b><span>%s</span></span>'
                '<span class=go>&rsaquo;</span></a>') % (esc(href), svg(icon), esc(name), esc(st))

    def first_row(req):
        p = req.arg("p", "0")
        return int(p) if p.isascii() and p.isdigit() and len(p) < 6 else 0

    def filled(rows, first):
        return '<div class="stack fill">%s</div>%s%s' % (rows, PAGER, FILLER % first)

    def plural(n, word):
        return "%d %s%s" % (n, word, "" if n == 1 else "s")

    # ---------------- the menu ----------------
    def menu(req):
        cats = app.library.categories
        rows = nav_row("up", "Add animations", "", "/files/add") + nav_row("up", "Add fonts", "", "/files/addfonts")
        rows += nav_row("film", "Installed animations", "%s · %s" % (plural(len(cats), "folder"), plural(app.library.total, "animation")),
                        "/files/folders")
        rows += nav_row("font", "Installed fonts", plural(len(messages.font_choices(app.media_dir)), "font"), "/files/fonts")
        return frame("Animation and font manager", ("/settings", "Settings"), "<div class=stack>%s</div>" % rows)

    # ---------------- sending things to the card ----------------
    def upload(fields, accept, dest, word, about):
        """The drop box. dest: the JavaScript that gives the folder's address and its name for the
        message, or nothing when no name has been typed yet."""
        return """%s<input type=file id=pick multiple accept="%s" hidden>
<div id=drop class="card drop"><b class=mouse>Drop files here</b><small class=mouse>or click to choose files</small><b class=touch>Choose files</b></div>
<details class="inf under"><summary aria-label='More information'>i</summary><div>%s</div></details>
<div id=msg class=upmsg></div>
<script>(function(){
var q=function(s){return document.querySelector(s)},box=q('#msg'),busy=false;
function line(t,c){var d=document.createElement('div');d.className=c;d.textContent=t;box.appendChild(d)}
function dest(){%s}
async function send(files){
if(busy||!files.length)return;box.textContent='';var to=dest();if(!to)return;busy=true;var n=0,no=[],more=0;
for(var i=0;i<files.length;i++){var f=files[i];box.textContent='';line('Sending '+f.name+(files.length>1?' ('+(i+1)+' of '+files.length+')':'')+'...','dim');
try{var r=await fetch('/files/upload?dir='+encodeURIComponent(to[0])+'&name='+encodeURIComponent(f.name),{method:'PUT',body:f});
var j=await r.json();if(j.error)no.push([f.name,j.error]);else{n+=j.added;more+=j.more;j.refused.forEach(function(x){no.push([x.name,x.why])})}}
catch(e){no.push([f.name,'the board did not answer.'])}}
busy=false;box.textContent='';if(n)line(n+' %s'+(n==1?'':'s')+' added'+to[1],'ok');
no.slice(0,4).forEach(function(x){line(x[0]+' was not added: '+x[1],'bad-t')});more+=Math.max(0,no.length-4);
if(more)line('and '+more+' more not added','bad-t');if(n&&to[2])to[2]();q('#pick').value=''}
q('#pick').onchange=function(e){send(Array.from(e.target.files))};var dr=q('#drop');dr.onclick=function(){q('#pick').click()};
dr.ondragover=function(e){e.preventDefault()};dr.ondrop=function(e){e.preventDefault();send(Array.from(e.dataTransfer.files))};
var d=q('#dir');if(d){d.onchange=function(){q('#newl').hidden=!!d.value};d.onchange()}
})()</script>""" % (fields, accept, about, dest, word)

    def add(req):
        cats = sorted((c for c in app.library.categories if c != LOOSE), key=str.lower)
        fields = ('<div class=f><label><span>Add animations to folder:</span><select id=dir autocomplete=off><option value="">New folder</option>%s</select></label>'
                  '<label id=newl><span>New folder name</span><input id=newf maxlength=40 autocomplete=off></label></div>') % "".join(
            '<option value="%s"%s>%s</option>' % (esc(c), "" if i else " selected", esc(c)) for i, c in enumerate(cats))
        # a folder just made joins the list and stays chosen, so more files can follow
        dest = ("var d=q('#dir'),v=d.value,n=v||q('#newf').value.replace(/[^A-Za-z0-9 _-]/g,'').trim();"
                "if(!n){line('Type a name for the new folder first','bad-t');q('#newf').focus();return}"
                "return ['gif/'+n,' to '+n,function(){if(v)return;if(!Array.from(d.options).some(function(o){return o.value==n}))d.add(new Option(n,n));"
                "d.value=n;q('#newf').value='';d.onchange()}]")
        return frame("Add animations", BACK, upload(fields, ".gif,.zip", dest, "animation",
                     "Animations must be static or animated GIFs. %d x %d looks best. Max %s frames per GIF. "
                     "You can also submit a ZIP file containing GIFs." % (
                         app.size[0], app.size[1], format(uploads.MAX_FRAMES, ","))))

    def add_fonts(req):
        return frame("Add fonts", BACK, upload("", ".ttf,.otf,.zip", "return ['fonts','']", "font",
                     "TrueType (.ttf) or OpenType (.otf) font files. You can also submit a ZIP file containing fonts in these formats."))

    # ---------------- for the TurboDMD card maker ----------------
    def copy(req):
        cats = app.library.categories
        if not req.has("f"):
            return {"folders": [{"name": c, "count": len(cats[c])} for c in sorted(cats, key=str.lower) if cats[c]]}
        name = req.arg("f")
        root = os.path.join(app.media_dir, "gif", *([] if name == LOOSE else [name]))
        files = {os.path.relpath(p, root).replace(os.sep, "/"): p for p in cats.get(name, [])}      # only what the library found
        if not req.has("g"):
            return {"files": sorted(files)}
        try:
            with open(files[req.arg("g")], "rb") as fh:
                return ("raw", 200, fh.read(), "image/gif", {})
        except (KeyError, OSError):
            return ("raw", 404, "No such animation", "text/plain", {})

    # ---------------- Installed animations ----------------
    def delete_folder(name):
        root = os.path.realpath(os.path.join(app.media_dir, "gif"))
        files = app.library.categories.get(name)
        if files is None:
            return
        if name == LOOSE:                                # animations lying beside the folders
            for p in files:
                if os.path.dirname(os.path.realpath(p)) == root:
                    os.remove(p)
        else:
            p = os.path.realpath(os.path.join(root, name))
            if os.path.dirname(p) != root or not os.path.isdir(p):
                return
            shutil.rmtree(p)
        app.log.add("Deleted the animation folder %s (%s)" % (name, plural(len(files), "animation")))
        app.library.scan()
        s.update({"gif_off": [c for c in s["gif_off"] if c != name]})
        app.engine.refresh()
        app.changed()

    def folders(req):
        if req.method == "POST":
            a = req.arg("a")
            if a == "delete":
                delete_folder(req.arg("f"))
            elif req.arg("k") in app.library.categories:
                c, off = req.arg("k"), set(s["gif_off"])
                if not already(req, c not in off):
                    s.update({"gif_off": sorted(x for x in off ^ {c} if x in app.library.categories)})
                    app.engine.refresh()
                    app.changed()
            return ("redirect", "/files/folders?p=%d" % first_row(req))
        cats = sorted(app.library.categories, key=str.lower)
        p = first_row(req)
        off = set(s["gif_off"])
        rows = ""
        for c in cats:
            n = len(app.library.categories[c])
            ask = "Delete %s and its %s?" % (c, plural(n, "animation"))
            rows += ('<div class=srow style="min-height:58px"><span class=tx><b>%s</b><span>%s</span></span>'
                     '<form method=post action=/files/folders><input type=hidden name=k value="%s"><input type=hidden name=p value=%d>'
                     '<button class="oo %s</button></form>'
                     '<button class="cogb binb" form=delf name=f value="%s" title="Delete" aria-label="Delete %s" onclick="return confirm(%s)">%s</button></div>') % (
                esc(c), plural(n, "animation"), esc(c), p, 'off">OFF' if c in off else 'on">ON', esc(c), esc(c), esc(json.dumps(ask)), BIN)
        if not cats:
            rows = "<div class=srow><span class=tx><b>No animation folders yet</b></span></div>"
        body = ('<form method=post action=/files/folders id=delf><input type=hidden name=a value=delete><input type=hidden name=p value=%d></form>'
                '%s') % (p, filled(rows, p))
        return frame("Installed animations", BACK, body)

    # ---------------- Fonts ----------------
    def delete_font(name):
        root = os.path.realpath(os.path.join(app.media_dir, "fonts"))
        p = os.path.realpath(os.path.join(root, name))
        if not p.startswith(root + os.sep) or not os.path.isfile(p) or not p.lower().endswith((".ttf", ".otf")):
            return
        os.remove(p)
        fonts._load.cache_clear()
        app.log.add("Deleted the font " + name)
        c = {}
        if s["clock_font"] == name:                      # the clock was using it: back to Run 18
            c["clock_font"] = "builtin:PressStart2P-Regular.ttf"
            if s["clock_style"] == "own":
                c["clock_style"] = "run18"
        if s["msg_font"] == name:
            c["msg_font"] = "arcade"
        if c:
            s.update(c)
        app.engine.refresh()
        app.changed()

    def fonts_page(req):
        if req.method == "POST":
            if req.arg("a") == "delete":
                delete_font(req.arg("f"))
            return ("redirect", "/files/fonts?p=%d" % first_row(req))
        own = {k for k, _n in messages.card_fonts(app.media_dir)}
        every = messages.font_choices(app.media_dir)
        p = first_row(req)
        rows = ""
        for key, shown in every:
            delete = ""
            if key in own:
                delete = ('<form method=post action=/files/fonts><input type=hidden name=a value=delete><input type=hidden name=p value=%d>'
                          '<input type=hidden name=f value="%s"><button class=bad style="margin:0" onclick="return confirm(%s)">Delete</button></form>') % (
                    p, esc(key), esc(json.dumps("Delete the font %s?" % shown)))
            rows += ('<div class=srow style="min-height:0;padding:4px 0"><span class=tx><b>%s</b>'
                     '<img src="/files/font.png?f=%s" alt="" loading=lazy width=236 height=40 style="display:block;margin-top:3px;image-rendering:pixelated;'
                     'background:#000;border:1px solid var(--line);border-radius:4px"></span>%s</div>') % (
                esc(shown), esc(urlquote(key)), delete)
        return frame("Installed fonts", BACK, filled(rows, p))

    def font_png(req):
        every = dict(messages.font_choices(app.media_dir))
        key = req.arg("f", "")
        if key not in every:
            return ("raw", 404, b"", "image/png", {})
        img = font_preview(key, every[key], app.media_dir)
        img = img.resize((img.width * 2, img.height * 2), Image.NEAREST)
        out = io.BytesIO()
        img.save(out, "PNG")
        return ("raw", 200, out.getvalue(), "image/png", {"Cache-Control": "no-store"})

    return {
        "/files": (menu, False), "/files/add": (add, False), "/files/addfonts": (add_fonts, False), "/files/folders": (folders, False),
        "/files/fonts": (fonts_page, False), "/files/font.png": (font_png, False), "/files/copy": (copy, False),
    }


def urlquote(v):
    import urllib.parse
    return urllib.parse.quote(v, safe="")
