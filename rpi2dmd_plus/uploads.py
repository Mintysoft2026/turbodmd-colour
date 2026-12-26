"""Checking the files sent from the Add animations and Add fonts pages (2.10.0). A file is
judged by what is in it, not by its name, and one that the board can't use is refused with
the reason. An animation is a GIF; a font is a TrueType or OpenType file; a ZIP may hold
several of either."""
import os
import re
import shutil
import zipfile

from PIL import Image, ImageFont

MAX_FRAMES = 2000                 # the same as media.decode reads
MAX_PIXELS = 4000000
MAX_MEMBER = 256 * 1024 * 1024    # one file inside a ZIP, unpacked
MAX_UNPACKED = 4 * 1024 * 1024 * 1024
MAX_REASONS = 6
VIDEO = ("mp4", "mov", "avi", "webm", "mkv", "m4v", "mpg", "mpeg", "wmv")
PICTURE = ("png", "jpg", "jpeg", "bmp", "webp", "heic", "tif", "tiff", "svg")
FONT = ("ttf", "otf")


class Refused(Exception):
    """Why a file was not added, in words that follow "it was not added: "."""


def ext(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def check_gif(path, name):
    e = ext(name)
    if e != "gif":
        if e in VIDEO:
            raise Refused("it is a video. Use GIF files.")
        if e in PICTURE:
            raise Refused("it is a picture of another kind. Use GIF files.")
        if e in FONT:
            raise Refused("it is a font. Use Add fonts.")
        raise Refused("it is not an animation. Use GIF files.")
    with open(path, "rb") as f:
        magic = f.read(6)
    if magic not in (b"GIF87a", b"GIF89a"):
        raise Refused("it is named .gif but is not a GIF file.")
    n = 0
    try:
        with Image.open(path) as im:
            if im.format != "GIF":
                raise Refused("it is named .gif but is not a GIF file.")
            if im.width * im.height > MAX_PIXELS:
                raise Refused("its picture is too large (%d x %d)." % im.size)
            while True:
                im.load()
                n += 1
                if n > MAX_FRAMES:
                    raise Refused("it has more than %s frames." % format(MAX_FRAMES, ","))
                im.seek(n)
    except EOFError:
        pass                                       # past the last frame
    except Refused:
        raise
    except Exception:
        raise Refused("the file is damaged.")
    if not n:
        raise Refused("the file is damaged.")


def check_font(path, name):
    e = ext(name)
    if e not in FONT:
        if e == "gif":
            raise Refused("it is an animation. Use Add animations.")
        if e in ("woff", "woff2", "eot", "ttc", "fon", "pfb"):
            raise Refused("it is a font of another kind. Use .ttf or .otf files.")
        raise Refused("it is not a font. Use .ttf or .otf files.")
    with open(path, "rb") as f:
        magic = f.read(4)
    if magic not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        raise Refused("it is named .%s but is not a font file." % e)
    try:
        font = ImageFont.truetype(path, 16)
        box = font.getbbox("A8")
    except Exception:
        raise Refused("the file is damaged.")
    if box[2] <= box[0] or box[3] <= box[1]:
        raise Refused("it has no letters in it.")


def folder_name(folder):
    """The kind of thing a folder takes: "font", "gif", or None if files can't be sent there."""
    if folder == "fonts":
        return "font"
    return "gif" if re.fullmatch(r"gif/[^/\\\x00-\x1f]{1,60}", folder) and folder[4:].strip(". ") else None


def add(tmp, name, dest_dir, kind):
    """Put an uploaded file in its folder. Returns (how many were added, [(name, reason)]).
    tmp is always gone afterwards."""
    check = check_font if kind == "font" else check_gif
    try:
        if ext(name) != "zip":
            try:
                check(tmp, name)
            except Refused as e:
                return 0, [(name, str(e))]
            os.makedirs(dest_dir, exist_ok=True)
            os.replace(tmp, os.path.join(dest_dir, name))
            return 1, []
        return _unzip(tmp, name, dest_dir, check, kind)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _unzip(tmp, name, dest_dir, check, kind):
    added, refused, total = 0, [], 0
    part = tmp + ".part"
    try:
        with zipfile.ZipFile(tmp) as z:
            for m in z.infolist():
                base = os.path.basename(m.filename)
                if m.is_dir() or not base or base.startswith(".") or "__MACOSX/" in m.filename:
                    continue
                # an animation pack keeps its own folders; fonts all go in the one folder
                target = os.path.realpath(os.path.join(dest_dir, base if kind == "font" else m.filename))
                if not target.startswith(os.path.realpath(dest_dir) + os.sep):
                    continue
                total += m.file_size
                try:
                    if m.file_size > MAX_MEMBER or total > MAX_UNPACKED:
                        raise Refused("it is too big.")
                    try:
                        with z.open(m) as src, open(part, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError):
                        raise Refused("it could not be unpacked.")       # damaged, or has a password
                    check(part, base)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    os.replace(part, target)
                    added += 1
                except Refused as e:
                    refused.append((base, str(e)))
    except (zipfile.BadZipFile, OSError) as e:
        if not isinstance(e, zipfile.BadZipFile):
            raise
        return added, refused + [(name, "the ZIP file is damaged.")]
    finally:
        if os.path.exists(part):
            os.remove(part)
    if not added and not refused:
        refused.append((name, "there is nothing in it."))
    return added, refused
