"""The Animation and font manager (2.8.0; the Files pages of 2.4.0). Each fits a phone screen without scrolling.

  /files            the menu: Add animations, Add fonts, Installed animations, Installed fonts
  /files/add        send animations to the card
  /files/addfonts   send fonts to the card
  /files/folders    the animation folders: a tick to play each one, a bin to delete it
  /files/fonts      every font by name with a picture of it, Delete for the ones on the card
  /files/font.png   that picture: the first letters of the font's name drawn in the font
"""
import io
import json
import os
import shutil

from PIL import Image

from .. import fonts, messages
from .feeds_pages import svg

FOLDERS_PER_PAGE = 5
FONTS_PER_PAGE = 5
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

    def page_no(req, count, per):
        last = max(0, (count - 1) // per)
        try:
            return max(0, min(last, int(req.arg("p", "0")))), last
        except ValueError:
            return 0, last

    def more_row(base, p, last):
        if not last:
            return ""
        return ('<a class=srow href="%s?p=%d" style="min-height:48px"><span class=tx><b>%s</b><span>Page %d of %d</span></span>'
                '<span class=go>&rsaquo;</span></a>') % (base, p + 1 if p < last else 0, "More" if p < last else "Back to the first", p + 1, last + 1)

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
    def upload(fields, accept, dest):
        """The drop box. dest: the JavaScript that names the folder a file goes to."""
        return """%s<input type=file id=pick multiple accept="%s" style="display:none">
<div id=drop class=card style="text-align:center;border-style:dashed;padding:34px 12px;cursor:pointer"><b>Drop files here</b><br><small>or tap to choose</small></div>
<progress id=prog value=0 max=1 style="width:100%%"></progress><div id=msg class=dim></div>
<script>
var q=function(s){return document.querySelector(s)};
function dest(f){if(/\\.(ttf|otf)$/i.test(f.name))return 'fonts';%s}
async function send(files){var i=0,bad='';q('#prog').max=files.length;for(const f of files){q('#msg').textContent='Sending '+f.name+'...';
var r=await fetch('/files/upload?dir='+encodeURIComponent(dest(f))+'&name='+encodeURIComponent(f.name),{method:'PUT',body:f});
var j=await r.json().catch(function(){return {}});if(!r.ok){bad=f.name+': '+(j.error||r.status)}q('#prog').value=++i}
q('#msg').textContent=bad||('Done: '+i+' file'+(i==1?'':'s')+'.');if(!bad)setTimeout(function(){location.reload()},1200)}
q('#pick').onchange=function(e){send(e.target.files)};var dr=q('#drop');dr.onclick=function(){q('#pick').click()};
dr.ondragover=function(e){e.preventDefault()};dr.ondrop=function(e){e.preventDefault();send(e.dataTransfer.files)};
</script>""" % (fields, accept, dest)

    def add(req):
        cats = sorted(c for c in app.library.categories if c != LOOSE)
        into = '<label><span>Into</span><select id=dir>%s</select></label>' % "".join(
            '<option value="gif/%s">%s</option>' % (esc(c), esc(c)) for c in cats) if cats else ""
        fields = '<div class=f>%s<label><span>%s</span><input id=newf placeholder="Christmas"></label></div>' % (
            into, "Or a new folder" if cats else "New folder")
        dest = ("var n=q('#newf').value.replace(/[^A-Za-z0-9 _-]/g,'').trim(),d=q('#dir');"
                "return n?'gif/'+n:d?d.value:'gif/Animations'")
        return frame("Add animations", BACK, upload(fields, ".gif,.png,.jpg,.jpeg,.webp,.bmp,.zip", dest))

    def add_fonts(req):
        return frame("Add fonts", BACK, upload("", ".ttf,.otf,.zip", "return 'fonts'"))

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
            if a == "refresh":
                app.library.scan()
            elif a == "delete":
                delete_folder(req.arg("f"))
            else:                                        # Save: only the folders on the page that was showing change
                shown = set(req.formlists.get("shown", []))
                on = set(req.formlists.get("on", []))
                off = (set(s["gif_off"]) - shown) | (shown - on)
                s.update({"gif_off": sorted(c for c in off if c in app.library.categories)})
                app.engine.refresh()
                app.changed()
            return ("redirect", "/files/folders?p=%s" % esc(req.arg("p", "0")) if req.arg("p", "0").isdigit() else "/files/folders")
        cats = sorted(app.library.categories, key=str.lower)
        p, last = page_no(req, len(cats), FOLDERS_PER_PAGE)
        off = set(s["gif_off"])
        rows = ""
        for c in cats[p * FOLDERS_PER_PAGE:(p + 1) * FOLDERS_PER_PAGE]:
            n = len(app.library.categories[c])
            ask = "Delete %s and its %s?" % (c, plural(n, "animation"))
            rows += ('<div class=srow style="min-height:52px"><input type=hidden name=shown value="%s">'
                     '<label class=tx style="margin:0;display:flex;align-items:center;gap:12px"><input type=checkbox name=on value="%s"%s>'
                     '<div style="min-width:0"><b>%s</b><span>%s</span></div></label>'
                     '<button class=cogb form=delf name=f value="%s" title="Delete" aria-label="Delete %s" '
                     'style="width:44px;min-height:44px;margin:0;padding:0;border:0" onclick="return confirm(%s)">%s</button></div>') % (
                esc(c), esc(c), "" if c in off else " checked", esc(c), plural(n, "animation"), esc(c), esc(c),
                esc(json.dumps(ask)), BIN)
        if not cats:
            rows = "<div class=srow><span class=tx><b>No animation folders yet</b></span></div>"
        body = ('<form method=post action=/files/folders id=delf><input type=hidden name=a value=delete><input type=hidden name=p value=%d></form>'
                '<form method=post action=/files/folders id=reff><input type=hidden name=a value=refresh><input type=hidden name=p value=%d></form>'
                '<form method=post action=/files/folders><input type=hidden name=a value=save><input type=hidden name=p value=%d>'
                '<div class=stack>%s%s</div>'
                '<div class=savebar><button class=alt form=reff style="display:block;margin:0 0 8px">Refresh</button>'
                '<button class=big>Save</button></div></form>') % (p, p, p, rows, more_row("/files/folders", p, last))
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
            return ("redirect", "/files/fonts?p=%s" % req.arg("p") if req.arg("p", "").isdigit() else "/files/fonts")
        own = {k for k, _n in messages.card_fonts(app.media_dir)}
        every = messages.font_choices(app.media_dir)
        p, last = page_no(req, len(every), FONTS_PER_PAGE)
        rows = ""
        for key, shown in every[p * FONTS_PER_PAGE:(p + 1) * FONTS_PER_PAGE]:
            delete = ""
            if key in own:
                delete = ('<form method=post action=/files/fonts><input type=hidden name=a value=delete><input type=hidden name=p value=%d>'
                          '<input type=hidden name=f value="%s"><button class=bad style="margin:0" onclick="return confirm(%s)">Delete</button></form>') % (
                    p, esc(key), esc(json.dumps("Delete the font %s?" % shown)))
            rows += ('<div class=srow style="min-height:0;padding:4px 0"><span class=tx><b>%s</b>'
                     '<img src="/files/font.png?f=%s" alt="" width=236 height=40 style="display:block;margin-top:3px;image-rendering:pixelated;'
                     'background:#000;border:1px solid var(--line);border-radius:4px"></span>%s</div>') % (
                esc(shown), esc(urlquote(key)), delete)
        return frame("Installed fonts", BACK, "<style>.one main{padding-bottom:10px}</style><div class=stack>%s%s</div>" % (
            rows, more_row("/files/fonts", p, last)))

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
        "/files/fonts": (fonts_page, False), "/files/font.png": (font_png, False),
    }


def urlquote(v):
    import urllib.parse
    return urllib.parse.quote(v, safe="")
