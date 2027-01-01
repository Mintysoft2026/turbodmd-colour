"""The start-up logo, in a module of its own so that it can be drawn before the rest is loaded (early.py)."""
import os

from PIL import Image

SPLASH = os.path.join(os.path.dirname(__file__), "branding", "splash.png")   # not under the GPL, see BRANDING.md


def splash_image(size, media_dir=None, kept=None):
    """The logo for the panel: splash.png in the media folder if you put one there (kept: a copy of it, for when
    that folder can't be read yet), else the built-in one."""
    for p in ([os.path.join(media_dir, "splash.png")] if media_dir else []) + ([kept] if kept else []) + [SPLASH]:
        try:
            im = Image.open(p).convert("RGB")
        except OSError:
            continue
        return fitted(im, size)
    return None


def fitted(im, size):
    """A logo on a panel of another size: made smaller if it must be, and in the middle."""
    if im.size == tuple(size):
        return im
    im.thumbnail(size, Image.LANCZOS)
    bg = Image.new("RGB", size)
    bg.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
    return bg
