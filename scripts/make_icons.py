"""Generate the PWA icons (broom on teal). Requires Pillow: python scripts/make_icons.py"""
from pathlib import Path

from PIL import Image, ImageDraw

TEAL = (31, 181, 163, 255)
DARK = (32, 32, 32, 255)
OUT = Path(__file__).resolve().parents[1] / "frontend" / "public" / "icons"


def draw(size: int) -> Image.Image:
    scale = 4  # supersample for smooth edges
    s = size * scale
    img = Image.new("RGBA", (s, s), TEAL)
    d = ImageDraw.Draw(img)
    u = s / 100

    def pt(x: float, y: float) -> tuple[float, float]:
        return (x * u, y * u)

    # handle: diagonal stick from top-right toward the bristles (kept inside the maskable safe zone)
    d.line([pt(68, 24), pt(46, 54)], fill=DARK, width=int(5 * u))
    # bristle head: trapezoid at the lower-left end of the handle
    d.polygon([pt(40, 50), pt(54, 58), pt(40, 80), pt(24, 70)], fill=DARK)
    # bristle lines
    for a, b in (((33, 61), (40, 73)), ((38, 56), (46, 71)), ((29, 66), (34, 75))):
        d.line([pt(*a), pt(*b)], fill=TEAL, width=max(1, int(1.6 * u)))
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for size in (192, 512):
        draw(size).save(OUT / f"icon-{size}.png")
        print("wrote", OUT / f"icon-{size}.png")
