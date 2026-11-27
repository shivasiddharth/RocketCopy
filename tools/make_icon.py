"""Draws ParaCopy's icon and writes paracopy/assets/app.ico (plus PNGs).

The mark: three parallel arrows ("many files at once"), staggered so they
read as streams in motion, white on a blue rounded square.

Each size is drawn on its own pixel grid rather than shrunk from the large
one, so the arrows stay sharp in the title bar (16 px) and taskbar (24-32 px).
Needs Pillow (a development tool only; the app itself does not use it):

    python tools/make_icon.py
"""
from __future__ import annotations

import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), "paracopy", "assets")

SS = 8  # supersampling factor
TOP_LEFT = (56, 189, 248)      # sky blue
BOTTOM_RIGHT = (37, 70, 214)   # deep blue
SIZES = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]

# Per size: corner radius, arrow thickness, arrowhead half-height and length,
# and each arrow as (centre y, tail x, tip x), all in that size's pixels.
# Thickness and centres are chosen so line edges fall on pixel boundaries.
SPECS = {
    16: dict(radius=3, thick=2, head=2.5, head_len=3.5,
             arrows=[(4, 2, 12), (8, 4, 14.5), (12, 2, 11)]),
    20: dict(radius=4, thick=2, head=3, head_len=4,
             arrows=[(5, 3, 15), (10, 5, 18), (15, 3, 14)]),
    24: dict(radius=5, thick=2, head=3.5, head_len=5,
             arrows=[(6, 3, 18), (12, 6, 21.5), (18, 3, 16)]),
    32: dict(radius=7, thick=3, head=4.5, head_len=6,
             arrows=[(8.5, 4, 24), (16, 8, 28.5), (23.5, 4, 21)]),
}


def big_spec(size: int) -> dict:
    """Geometry for 40 px and up, scaled from a 256-unit design."""
    k = size / 256
    arrows = [(68, 36, 186), (128, 72, 226), (188, 36, 166)]
    return dict(radius=52 * k, thick=24 * k, head=34 * k, head_len=46 * k,
                arrows=[(y * k, a * k, b * k) for y, a, b in arrows],
                margin=10 * k, fade=size >= 64)


def gradient(n: int) -> Image.Image:
    """Diagonal gradient from top-left to bottom-right."""
    k = 128  # a smooth gradient needs no more; scaled up afterwards
    g = Image.new("RGB", (k, k))
    px = g.load()
    for y in range(k):
        for x in range(k):
            t = (x + y) / (2 * (k - 1))
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(TOP_LEFT, BOTTOM_RIGHT))
    return g.resize((n, n), Image.BILINEAR)


def draw(size: int) -> Image.Image:
    s = SPECS.get(size) or big_spec(size)
    n = size * SS
    m = s.get("margin", 0) * SS

    # Background: gradient clipped to a rounded square.
    mask = Image.new("L", (n, n), 0)
    ImageDraw.Draw(mask).rounded_rectangle((m, m, n - 1 - m, n - 1 - m), radius=s["radius"] * SS, fill=255)
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    img.paste(gradient(n), (0, 0), mask)

    # Arrows, drawn as a white layer whose alpha fades towards the tail on
    # large sizes (a hint of speed); solid on small sizes for legibility.
    layer = Image.new("L", (n, n), 0)
    d = ImageDraw.Draw(layer)
    t, h, hl_ = s["thick"] * SS, s["head"] * SS, s["head_len"] * SS
    for cy, x0, x1 in s["arrows"]:
        cy, x0, x1 = cy * SS, x0 * SS, x1 * SS
        base = x1 - hl_
        if s.get("fade"):
            steps = 48
            for i in range(steps):
                a = x0 + (base - x0) * i / steps
                b = x0 + (base - x0) * (i + 1) / steps + 1
                d.rectangle((a, cy - t / 2, b, cy + t / 2), fill=round(90 + 165 * (i + 1) / steps))
            d.ellipse((x0 - t / 2, cy - t / 2, x0 + t / 2, cy + t / 2), fill=90)
        else:
            d.rectangle((x0, cy - t / 2, base, cy + t / 2), fill=255)
        d.polygon([(base, cy - h), (x1, cy), (base, cy + h)], fill=255)
    white = Image.new("RGBA", (n, n), (255, 255, 255, 255))
    img.paste(white, (0, 0), layer)
    return img.resize((size, size), Image.LANCZOS if size >= 40 else Image.BOX)


def main() -> None:
    os.makedirs(ASSETS, exist_ok=True)
    images = {size: draw(size) for size in SIZES}
    ico = os.path.join(ASSETS, "app.ico")
    # Pillow writes one entry per size, each taken from the matching image.
    images[256].save(ico, format="ICO", sizes=[(k, k) for k in SIZES],
                     append_images=[images[k] for k in SIZES if k != 256])
    images[256].save(os.path.join(ASSETS, "app-256.png"))
    images[32].save(os.path.join(ASSETS, "app-32.png"))
    print("wrote", ico)


if __name__ == "__main__":
    main()
