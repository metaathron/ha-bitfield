#!/usr/bin/env python3
"""Generate the brand images for the Bitfield integration.

Draws a 16-bit word as a 4x4 grid, some bits set, some clear — the thing the
integration is about, still legible at the ~48 px the integration list renders
it at. The grid is square on purpose: the icon has to be square *and* trimmed
to its subject, so a wide 4x2 byte would have left empty bands top and bottom.

Home Assistant 2026.3 and newer read these straight out of the integration's
``brand/`` directory, no submission to the brands repository needed:
https://developers.home-assistant.io/blog/2026/02/24/brands-proxy-api

Requirements the output has to satisfy (from home-assistant/brands):
  * PNG, transparent background, trimmed to the subject
  * icon: exactly 256x256, hDPI exactly 512x512
  * logo: landscape, shortest side 128-256, hDPI 256-512

Run with: python3 scripts/generate_brand.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "custom_components" / "bitfield" / "brand"

FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# The word being decomposed, most significant bit first. True is a set bit.
# Half set, half clear, and deliberately irregular so it reads as data rather
# than as a checkerboard.
PATTERN = [
    [True, False, True, True],
    [False, True, False, False],
    [True, True, False, True],
    [False, False, True, False],
]

# Drawn at 8x and downsampled, which is cheaper than fighting antialiasing.
SS = 8

LIGHT = {
    "on": (14, 165, 233, 255),
    "off_outline": (148, 163, 184, 255),
    "text": (15, 23, 42, 255),
}
DARK = {
    "on": (56, 189, 248, 255),
    "off_outline": (100, 116, 139, 255),
    "text": (241, 245, 249, 255),
}


def draw_byte(size: int, colours: dict) -> Image.Image:
    """Draw the bit grid on a transparent square of the given size."""
    canvas = size * SS
    image = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    columns, rows = len(PATTERN[0]), len(PATTERN)
    gap = canvas * 0.075
    cell = (canvas - gap * (columns - 1)) / columns
    grid_height = cell * rows + gap * (rows - 1)
    top = (canvas - grid_height) / 2
    radius = cell * 0.22
    stroke = max(2, int(cell * 0.14))

    for row, bits in enumerate(PATTERN):
        for column, is_set in enumerate(bits):
            x = column * (cell + gap)
            y = top + row * (cell + gap)
            box = (x, y, x + cell, y + cell)
            if is_set:
                draw.rounded_rectangle(box, radius=radius, fill=colours["on"])
            else:
                draw.rounded_rectangle(
                    box,
                    radius=radius,
                    outline=colours["off_outline"],
                    width=stroke,
                )

    return image.resize((size, size), Image.LANCZOS)


def draw_logo(height: int, colours: dict) -> Image.Image:
    """Draw the mark next to the wordmark, trimmed to the subject."""
    canvas_h = height * SS
    mark = draw_byte(height, colours).resize(
        (canvas_h, canvas_h), Image.LANCZOS
    )

    font_size = int(canvas_h * 0.42)
    font = ImageFont.truetype(FONT_PATH, font_size)

    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    left, top, right, bottom = probe.textbbox((0, 0), "Bitfield", font=font)
    text_w, text_h = right - left, bottom - top

    spacing = int(canvas_h * 0.28)
    canvas_w = canvas_h + spacing + text_w

    image = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    image.alpha_composite(mark, (0, 0))

    draw = ImageDraw.Draw(image)
    draw.text(
        (canvas_h + spacing - left, (canvas_h - text_h) / 2 - top),
        "Bitfield",
        font=font,
        fill=colours["text"],
    )

    # The glyph advance leaves a sliver of empty space after the last letter,
    # and the brands repo asks for images trimmed to their subject.
    image = image.crop(image.getbbox())

    width = round(image.width * height / image.height)
    return image.resize((width, height), Image.LANCZOS)


def save(image: Image.Image, name: str) -> None:
    """Write an optimised PNG."""
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    image.save(path, "PNG", optimize=True)
    print(f"{name:22} {image.width}x{image.height}  {path.stat().st_size:>6} B")


def main() -> None:
    """Generate every variant."""
    for prefix, colours in (("", LIGHT), ("dark_", DARK)):
        save(draw_byte(256, colours), f"{prefix}icon.png")
        save(draw_byte(512, colours), f"{prefix}icon@2x.png")
        save(draw_logo(256, colours), f"{prefix}logo.png")
        save(draw_logo(512, colours), f"{prefix}logo@2x.png")


if __name__ == "__main__":
    main()
