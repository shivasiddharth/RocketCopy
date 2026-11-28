"""Builds RocketCopy's icons and images from the design sheet art/icon-sheet.png.

The sheet shows two forms of the mark, and this keeps to them:

- the free-standing rocket with its document (the sheet's taskbar and tray
  icon) for every small size: title bar, taskbar, tray, notifications,
  desktop shortcut and Start menu (16-96 px);
- the blue tile with the name (the sheet's program icon) for the large sizes
  Explorer shows in its big icon views (128 and 256 px), and for the setup
  window and the README header.

Writes:
    rocketcopy/assets/app.ico        all sizes, used by the .exe and windows
    rocketcopy/assets/app-256.png    the tile (setup window)
    rocketcopy/assets/app-32.png     the small mark
    docs/banner.png                  README header, 1280 x 400
    docs/social-preview.png          GitHub social preview, 1280 x 640

Needs Pillow and NumPy (development tools; the app itself uses neither):

    python tools/make_icon.py
    python tools/make_icon.py --preview out.png
"""
from __future__ import annotations

import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHEET = os.path.join(ROOT, "art", "icon-sheet.png")
ASSETS = os.path.join(ROOT, "rocketcopy", "assets")
DOCS = os.path.join(ROOT, "docs")

# Where the two forms sit on the sheet (pixels), measured from it.
TILE_BOX = (181, 39, 634, 494)       # blue tile, without its drop shadow
TILE_RADIUS = 100                    # its corners are circles of this radius
MARK_BOX = (1234, 237, 1393, 395)    # free-standing rocket (tray icon)

SMALL = [16, 20, 24, 32, 40, 48, 64, 96]   # from the free-standing mark
LARGE = [128, 256]                         # from the tile

DEEP_BLUE = (12, 44, 140)
NIGHT_BLUE = (6, 22, 84)


def load_sheet() -> Image.Image:
    return Image.open(SHEET).convert("RGB")


def tile(sheet: Image.Image) -> Image.Image:
    """The program tile, cut out along its rounded corners (anti-aliased)."""
    crop = sheet.crop(TILE_BOX).convert("RGBA")
    w, h = crop.size
    ss = 4
    mask = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1),
                                           radius=TILE_RADIUS * ss, fill=255)
    crop.putalpha(mask.resize((w, h), Image.LANCZOS))
    return crop


def mark(sheet: Image.Image) -> Image.Image:
    """The free-standing rocket, with the sheet's white background removed.

    The background is found by flooding near-white pixels in from the edges,
    so the white rocket body (inside its dark outline) stays opaque. Edge
    pixels get partial transparency, with the white blended out of them."""
    rgb = np.asarray(sheet.crop(MARK_BOX)).astype(float)
    h, w, _ = rgb.shape
    whiteness = 255 - rgb.min(axis=2)            # 0 = pure white
    near_white = whiteness < 48
    bg = np.zeros((h, w), bool)
    stack = [(y, x) for y in range(h) for x in (0, w - 1)] + [(y, x) for x in range(w) for y in (0, h - 1)]
    while stack:
        y, x = stack.pop()
        if 0 <= y < h and 0 <= x < w and not bg[y, x] and near_white[y, x]:
            bg[y, x] = True
            stack += [(y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)]
    # Alpha: 0 in the background; on the rim next to it, as much as the
    # pixel differs from white; 1 inside.
    alpha = np.ones((h, w))
    alpha[bg] = 0
    grown = Image.fromarray((bg * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(5))
    rim = (np.asarray(grown) > 0) & ~bg
    alpha[rim] = np.clip(whiteness[rim] / 110.0, 0, 1)
    # Remove the white the rim pixels were blended with.
    a = np.where(alpha > 0.01, alpha, 1)[..., None]
    fg = np.clip((rgb - 255 * (1 - a)) / a, 0, 255)
    out = np.dstack([fg, alpha * 255]).astype(np.uint8)
    img = Image.fromarray(out, "RGBA")
    return img.crop(img.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox())


def square(img: Image.Image, size: int, margin: float = 0.0, sharpen: bool = False) -> Image.Image:
    """img scaled to fit a size x size square, centred, with a margin."""
    inner = max(1, round(size * (1 - 2 * margin)))
    w, h = img.size
    k = inner / max(w, h)
    small = img.resize((max(1, round(w * k)), max(1, round(h * k))), Image.LANCZOS)
    if sharpen:
        small = small.filter(ImageFilter.UnsharpMask(radius=0.6, percent=60, threshold=2))
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.alpha_composite(small, ((size - small.width) // 2, (size - small.height) // 2))
    return out


def icon_images(sheet: Image.Image) -> dict[int, Image.Image]:
    m, t = mark(sheet), tile(sheet)
    images = {s: square(m, s, margin=0.0 if s <= 24 else 0.02, sharpen=s <= 32) for s in SMALL}
    images.update({s: square(t, s, margin=0.02) for s in LARGE})
    return images


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    windir = os.environ.get("WINDIR", r"C:\Windows")
    names = ["seguibl.ttf", "segoeuib.ttf"] if bold else ["segoeui.ttf"]
    for name in names:
        path = os.path.join(windir, "Fonts", name)
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def banner(sheet: Image.Image, width: int, height: int) -> Image.Image:
    """A header image in the tile's own blues, so it reads the same on
    GitHub's light and dark themes."""
    # Background: diagonal gradient between the tile's blues.
    yy, xx = np.mgrid[0:height, 0:width]
    t = (xx / width * 0.7 + yy / height * 0.3)[..., None]
    bg = (np.array(DEEP_BLUE) * (1 - t) + np.array(NIGHT_BLUE) * t).astype(np.uint8)
    img = Image.fromarray(bg, "RGB").convert("RGBA")
    # Soft light behind the mark.
    glow = Image.new("L", (width, height), 0)
    r = int(height * 0.55)
    cx, cy = int(height * 0.62), height // 2
    ImageDraw.Draw(glow).ellipse((cx - r, cy - r, cx + r, cy + r), fill=70)
    glow = glow.filter(ImageFilter.GaussianBlur(height * 0.12))
    img = Image.composite(Image.new("RGBA", img.size, (70, 140, 255, 255)), img, glow)

    # The program tile (it carries the name), with a soft shadow.
    size = min(int(height * 0.74), 300)
    t = square(tile(sheet), size)
    tx, ty = int(height * 0.62) - size // 2 if height < 500 else 110, (height - size) // 2
    shadow = Image.new("L", img.size, 0)
    shadow.paste(t.getchannel("A").point(lambda v: v * 0.55), (tx, ty + size // 30))
    shadow = shadow.filter(ImageFilter.GaussianBlur(size / 18))
    img = Image.composite(Image.new("RGBA", img.size, (2, 8, 40, 255)), img, shadow)
    img.alpha_composite(t, (tx, ty))

    d = ImageDraw.Draw(img)
    x = tx + size + int(width * 0.05)
    head = _font(int(size * 0.17))
    stat = _font(int(size * 0.085))
    lines = ["Fast file and folder", "copies for Windows"]
    lh = int(size * 0.205)
    y = ty + int(size * 0.12)
    for line in lines:
        d.text((x, y), line, font=head, fill=(255, 255, 255))
        y += lh
    y += int(size * 0.08)
    d.text((x, y), "20,000 small files:  57 s with Explorer  \u2192  4.6 s", font=stat,
           fill=(255, 176, 92))
    y += int(size * 0.13)
    d.text((x, y), "Paste with RocketCopy  \u00b7  pause and resume  \u00b7  verified copies", font=_font(
        int(size * 0.07), bold=False), fill=(190, 208, 245))
    return img.convert("RGB")


def preview(path: str) -> None:
    """Every icon size on light and dark backgrounds, enlarged."""
    sheet = load_sheet()
    images = icon_images(sheet)
    zoom = {16: 4, 20: 4, 24: 3, 32: 3, 40: 2, 48: 2, 64: 2, 96: 1, 128: 1, 256: 1}
    w = sum(s * zoom[s] + 20 for s in images) + 20
    rowh = 256 + 40
    out = Image.new("RGBA", (w, rowh * 2))
    for j, colour in enumerate([(243, 243, 243), (32, 32, 32)]):
        out.paste(Image.new("RGBA", (w, rowh), colour + (255,)), (0, j * rowh))
        x = 20
        for s, im in images.items():
            big = im.resize((s * zoom[s], s * zoom[s]), Image.NEAREST)
            out.alpha_composite(big, (x, j * rowh + 20))
            x += s * zoom[s] + 20
    out.save(path)


def main() -> None:
    if len(sys.argv) > 2 and sys.argv[1] == "--preview":
        preview(sys.argv[2])
        return
    sheet = load_sheet()
    images = icon_images(sheet)
    os.makedirs(ASSETS, exist_ok=True)
    os.makedirs(DOCS, exist_ok=True)
    sizes = SMALL + LARGE
    ico = os.path.join(ASSETS, "app.ico")
    images[256].save(ico, format="ICO", sizes=[(s, s) for s in sizes],
                     append_images=[images[s] for s in sizes if s != 256])
    images[256].save(os.path.join(ASSETS, "app-256.png"))
    images[32].save(os.path.join(ASSETS, "app-32.png"))
    banner(sheet, 1280, 400).save(os.path.join(DOCS, "banner.png"), optimize=True)
    banner(sheet, 1280, 640).save(os.path.join(DOCS, "social-preview.png"), optimize=True)
    print("wrote", ico, "and the images in", DOCS)


if __name__ == "__main__":
    main()
