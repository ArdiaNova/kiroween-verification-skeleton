"""Renders the sample receipts of one currency as PNG pictures, for testers to upload as photos.

This is an optional tool. It needs Pillow, which is NOT a project dependency and is not in
the virtualenv. Run it with a Python that has Pillow, from the repository root:
  python3 -m apps.receipt_checker.samples.render_images            USD receipts (default)
  python3 -m apps.receipt_checker.samples.render_images --currency IDR
  python3 -m apps.receipt_checker.samples.render_images --currency EUR   the receipt that must be rejected
The pictures show exactly the text of the matching .txt sample, so the expected findings in
generate.py apply to them. The output goes to samples/images/<currency>/.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from apps.receipt_checker.samples.generate import Receipt, Sample, build_samples, render_text

HERE = Path(__file__).parent
FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansMono-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
)
FONT_SIZE = 24
PAD = 34
MARGIN = 46
PAPER, TABLE, INK = (252, 251, 247), (200, 200, 196), (28, 28, 30)


def _load_font(image_font):
    for path in FONT_PATHS:
        if Path(path).is_file():
            return image_font.truetype(path, FONT_SIZE)
    raise SystemExit("No monospace font found. Install DejaVu Sans Mono or edit FONT_PATHS.")


def draw_receipt(receipt: Receipt, pil) -> object:
    """A PNG-ready image of one receipt: dark text on a paper strip lying on a plain table."""
    image_mod, draw_mod, font_mod = pil
    font = _load_font(font_mod)
    lines = render_text(receipt).rstrip("\n").split("\n")
    ascent, descent = font.getmetrics()
    line_height = ascent + descent + 6
    char_width = font.getlength("M")
    width = int(char_width * 40) + 2 * PAD
    height = line_height * len(lines) + 2 * PAD
    canvas = image_mod.new("RGB", (width + 2 * MARGIN, height + 2 * MARGIN), TABLE)
    draw = draw_mod.Draw(canvas)
    draw.rectangle([MARGIN + 6, MARGIN + 6, MARGIN + width + 6, MARGIN + height + 6], fill=(178, 178, 174))  # shadow
    draw.rectangle([MARGIN, MARGIN, MARGIN + width, MARGIN + height], fill=PAPER)
    for row, line in enumerate(lines):
        draw.text((MARGIN + PAD, MARGIN + PAD + row * line_height), line, font=font, fill=INK)
    return canvas


def pictures(samples: list[Sample], currency: str) -> dict[str, Receipt]:
    """File name -> receipt. A sample's earlier receipts are named <sample>_history_<n> (oldest first)."""
    files: dict[str, Receipt] = {}
    for sample in samples:
        if sample.receipt.currency != currency:
            continue
        files[f"{sample.name}.png"] = sample.receipt
        ordered = sorted(sample.history, key=lambda r: r.date or "")
        for number, earlier in enumerate(ordered, start=1):
            files[f"{sample.name}_history_{number}.png"] = earlier
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--currency", default="USD", choices=["USD", "IDR", "EUR"])
    currency = parser.parse_args(argv).currency
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ModuleNotFoundError:
        print("Pillow is needed for this optional tool. Use a Python that has it (for example the system python3).",
              file=sys.stderr)
        return 1
    target = HERE / "images" / currency.lower()
    target.mkdir(parents=True, exist_ok=True)
    for name, receipt in pictures(build_samples(), currency).items():
        draw_receipt(receipt, (Image, ImageDraw, ImageFont)).save(target / name, "PNG", optimize=True)
        print("wrote", (target / name).relative_to(HERE.parent.parent.parent))
    return 0


if __name__ == "__main__":
    sys.exit(main())
