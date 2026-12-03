"""Draw the link preview image (adapters/web/static/og.png, 1200x630) with Pillow.

Run once after changing the title: python3 scripts/make_og_image.py
Pillow is not a project dependency; any Python with Pillow can run this.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "adapters" / "web" / "static" / "og.png"
BG, TEXT, ACCENT, MUTED, GHOST, LINE = "#1b1024", "#f5e9ff", "#ff7a00", "#c9b6dd", "#f5e9ff", "#5b4073"
FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"]


def font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONTS:
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def ghost(draw: ImageDraw.ImageDraw, x: int, y: int, s: float) -> None:
    """The idle mascot from mascot/idle.svg, scaled: a body with a wavy hem, two eyes, a mouth."""
    body = [(20, 100), (20, 56)] + [(60 + 40 * c, 56 - 42 * d) for c, d in
            [(-1, 0), (-0.95, 0.3), (-0.8, 0.6), (-0.5, 0.88), (0, 1), (0.5, 0.88), (0.8, 0.6), (0.95, 0.3), (1, 0)]]
    body += [(100, 100), (90, 92), (80, 100), (70, 92), (60, 100), (50, 92), (40, 100), (30, 92), (20, 100)]
    draw.polygon([(x + px * s, y + py * s) for px, py in body], fill=GHOST, outline=LINE, width=int(4 * s))
    for cx in (46, 74):
        draw.ellipse([x + (cx - 6) * s, y + 46 * s, x + (cx + 6) * s, y + 58 * s], fill=BG)
    draw.line([x + 52 * s, y + 72 * s, x + 68 * s, y + 72 * s], fill=BG, width=int(4 * s))


def main() -> None:
    image = Image.new("RGB", (1200, 630), BG)
    draw = ImageDraw.Draw(image)
    ghost(draw, 60, 175, 2.4)
    draw.text((380, 170), "Receipt Checker", font=font(72), fill=TEXT)
    draw.text((382, 265), "AI reads. Rules check. You approve.", font=font(38), fill=ACCENT)
    draw.text((382, 340), "Nothing is saved until a human says so.", font=font(28), fill=MUTED)
    draw.text((382, 400), "Plus RepoNecromancer: claims about code, tested.", font=font(24), fill=MUTED)
    draw.rectangle([0, 600, 1200, 630], fill=ACCENT)
    image.save(OUT, optimize=True)
    print(OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
