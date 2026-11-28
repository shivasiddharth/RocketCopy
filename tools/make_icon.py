"""Draws RocketCopy's icon and writes rocketcopy/assets/app.ico (plus PNGs).

The mark: the familiar "copy" symbol (two overlapping pages) with speed
lines trailing behind it, white on a blue rounded square: fast copying.

The design is described in 256 units. Small sizes snap every edge to whole
pixels and drop details that would only blur (the page's text lines, the
folded corner), so the icon stays sharp in the title bar (16 px) and the
taskbar (24-32 px). Needs Pillow (a development tool; the app does not):

    python tools/make_icon.py            # writes the icon
    python tools/make_icon.py --preview out.png [variant ...]
"""
from __future__ import annotations

import os
import sys

from PIL import Image, ImageChops, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), "rocketcopy", "assets")

SS = 8  # supersampling factor
TOP_LEFT = (56, 189, 248)      # sky blue
BOTTOM_RIGHT = (37, 70, 214)   # deep blue
INK = (37, 99, 235)            # blue used on the white page
SIZES = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]

# Each variant: pages as (x0, y0, x1, y1) in 256 units, speed lines as
# (y, x0, x1, opacity), and what to print on the front page.
VARIANTS = {
    # Pages to the right, three speed lines trailing on the left.
    "streak": dict(back=(100, 40, 186, 150), front=(134, 92, 220, 214),
                   lines=[(92, 40, 82, 0.7), (132, 22, 82, 1.0), (172, 46, 82, 0.7)],
                   mark="text"),
    # Centred pages with a forward double chevron on the front page.
    "chevron": dict(back=(52, 36, 160, 168), front=(96, 88, 204, 220),
                    lines=[], mark="chevron"),
    # Speed lines and a chevron on the front page.
    "streak-chevron": dict(back=(100, 40, 186, 150), front=(134, 92, 220, 214),
                           lines=[(92, 40, 82, 0.7), (132, 22, 82, 1.0), (172, 46, 82, 0.7)],
                           mark="chevron"),
}
DEFAULT = "chevron"


def gradient(n: int) -> Image.Image:
    k = 128  # a smooth gradient needs no more; scaled up afterwards
    g = Image.new("RGB", (k, k))
    px = g.load()
    for y in range(k):
        for x in range(k):
            t = (x + y) / (2 * (k - 1))
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(TOP_LEFT, BOTTOM_RIGHT))
    return g.resize((n, n), Image.BILINEAR)


def draw(size: int, variant: str = DEFAULT) -> Image.Image:
    v = VARIANTS[variant]
    k = size / 256
    small = size < 40          # snap to pixels, fewer details
    n = size * SS

    def px(u: float) -> float:
        """256 units -> supersampled pixels, snapped to whole pixels when small."""
        p = u * k
        return (round(p) if small else p) * SS

    def box(b):
        return tuple(px(c) for c in b)

    def thick(u: float, minimum: int = 1) -> float:
        p = u * k
        return (max(minimum, round(p)) if small else p) * SS

    # Background: gradient clipped to a rounded square.
    m = 0 if small else 10 * k * SS
    radius = max(2, round(52 * k)) * SS if small else 52 * k * SS
    bg = Image.new("L", (n, n), 0)
    ImageDraw.Draw(bg).rounded_rectangle((m, m, n - 1 - m, n - 1 - m), radius=radius, fill=255)
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    img.paste(gradient(n), (0, 0), bg)

    white = Image.new("RGBA", (n, n), (255, 255, 255, 255))
    page_r = thick(14, 1) if size >= 24 else SS * 0.75
    gap = thick(9, 1)

    # Back page, cut away around the front page so the two read as separate.
    back = Image.new("L", (n, n), 0)
    ImageDraw.Draw(back).rounded_rectangle(box(v["back"]), radius=page_r, fill=150)
    fx0, fy0, fx1, fy1 = box(v["front"])
    cut = Image.new("L", (n, n), 0)
    ImageDraw.Draw(cut).rounded_rectangle((fx0 - gap, fy0 - gap, fx1 + gap, fy1 + gap),
                                          radius=page_r + gap, fill=255)
    back = ImageChops.subtract(back, cut)
    img.paste(white, (0, 0), back)

    # Front page, with a folded top-right corner on larger sizes.
    front = Image.new("L", (n, n), 0)
    d = ImageDraw.Draw(front)
    d.rounded_rectangle((fx0, fy0, fx1, fy1), radius=page_r, fill=255)
    fold = thick(30) if size >= 32 else 0
    if fold:
        d.polygon([(fx1 - fold, fy0 - 1), (fx1 + 1, fy0 - 1), (fx1 + 1, fy0 + fold)], fill=0)
    img.paste(white, (0, 0), front)
    if fold:
        flap = Image.new("L", (n, n), 0)
        ImageDraw.Draw(flap).polygon([(fx1 - fold, fy0), (fx1 - fold, fy0 + fold), (fx1, fy0 + fold)], fill=255)
        img.paste(Image.new("RGBA", (n, n), (191, 219, 254, 255)), (0, 0), flap)

    # What is printed on the front page.
    ink = Image.new("RGBA", (n, n), INK + (255,))
    mark = Image.new("L", (n, n), 0)
    d = ImageDraw.Draw(mark)
    pw, ph = fx1 - fx0, fy1 - fy0
    if v["mark"] == "text" and size >= 32:
        t = thick(11)
        for i, frac in enumerate((0.72, 0.6, 0.42)):
            y = fy0 + ph * (0.42 + 0.2 * i)
            x0 = fx0 + pw * 0.18
            d.rounded_rectangle((x0, y - t / 2, x0 + pw * frac, y + t / 2), radius=t / 2, fill=255)
    elif v["mark"] == "chevron" and size >= 40:
        t = thick(15, 1)
        cy = fy0 + ph * 0.56
        h = ph * 0.2
        for cx in (fx0 + pw * 0.38, fx0 + pw * 0.62):
            d.line([(cx - h * 0.55, cy - h), (cx + h * 0.45, cy), (cx - h * 0.55, cy + h)],
                   fill=255, width=round(t), joint="curve")
    img.paste(ink, (0, 0), mark)

    # Speed lines.
    for y, x0, x1, alpha in v["lines"]:
        t = thick(15)
        cy = px(y)
        layer = Image.new("L", (n, n), 0)
        ImageDraw.Draw(layer).rounded_rectangle((px(x0), cy - t / 2, px(x1), cy + t / 2),
                                                radius=0 if small else t / 2, fill=round(255 * alpha))
        img.paste(white, (0, 0), layer)

    img.putalpha(ImageChops.multiply(img.getchannel("A"), bg))
    out = img.resize((size, size), Image.LANCZOS if size >= 40 else Image.BOX)
    if v["mark"] == "chevron" and size < 40:
        # Too small to draw smoothly: set the chevron's pixels one by one,
        # centred on the front page.
        pixels = chevron_pixels(size)
        w = max(x for x, _ in pixels) + 1
        h = max(y for _, y in pixels) + 1
        x0 = round((fx0 + fx1) / 2 / SS - w / 2)
        y0 = round((fy0 + (fy1 - fy0) * 0.56) / SS - h / 2)
        for x, y in pixels:
            out.putpixel((x0 + x, y0 + y), INK + (255,))
    return out


def chevron_pixels(size: int) -> list[tuple[int, int]]:
    """A ">>" drawn on the pixel grid: (arm length, stroke, gap) per size."""
    arm, stroke, gap = {16: (2, 1, 1), 20: (3, 1, 1), 24: (3, 2, 1), 32: (4, 2, 1)}.get(size, (3, 2, 1))
    pts = []
    for row in range(2 * arm + 1):
        off = arm - abs(arm - row)
        for c in range(2):
            start = off + c * (stroke + gap)
            pts += [(start + i, row) for i in range(stroke)]
    return pts


def preview(path: str, variants: list[str]) -> None:
    """A sheet of each variant at the sizes Windows uses, on light and dark."""
    show = [16, 24, 32, 48, 256]
    zoom = {16: 4, 24: 3, 32: 3, 48: 2, 256: 1}
    w = sum(s * zoom[s] + 24 for s in show) + 24
    row_h = 256 + 24
    sheet = Image.new("RGBA", (w, row_h * 2 * len(variants)))
    for r, name in enumerate(variants):
        for j, bgc in enumerate([(243, 243, 243), (32, 32, 32)]):
            y0 = (2 * r + j) * row_h
            sheet.paste(Image.new("RGBA", (w, row_h), bgc + (255,)), (0, y0))
            x = 24
            for s in show:
                im = draw(s, name).resize((s * zoom[s],) * 2, Image.NEAREST)
                sheet.alpha_composite(im, (x, y0 + 12))
                x += s * zoom[s] + 24
    sheet.save(path)


def main() -> None:
    if len(sys.argv) > 2 and sys.argv[1] == "--preview":
        preview(sys.argv[2], sys.argv[3:] or list(VARIANTS))
        return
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
