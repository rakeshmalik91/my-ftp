"""The my-ftp icon, drawn in code and written as .ico / .png.

Run this file directly to (re)generate my-ftp.ico and docs/icon.png:

    python icon.py
"""

import os
import struct
import zlib

BLUE = (37, 99, 235)
BLUE_DARK = (30, 64, 175)
WHITE = (255, 255, 255)
GRAY = (203, 213, 225)
LED = (74, 222, 128)
# Background in (b, g, r) for #171a21 (r=23, g=26, b=33)
CARD_BG = (33, 26, 23)


def draw(size, bg=None):
    """Return a size x size grid of (b, g, r, a) tuples, top-down."""
    bg_pixel = (bg[0], bg[1], bg[2], 255) if bg else (0, 0, 0, 0)
    px = [[bg_pixel] * size for _ in range(size)]
    last = size - 1

    def box(x0, y0, x1, y1, color):
        for y in range(max(0, y0), min(size, y1 + 1)):
            row = px[y]
            for x in range(max(0, x0), min(size, x1 + 1)):
                row[x] = (color[0], color[1], color[2], 255)

    def px_of(value):
        return int(round(value * last))

    def rounded(x0, y0, x1, y1, r, color):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                corner = None
                if x < x0 + r and y < y0 + r:
                    corner = (x0 + r, y0 + r)
                elif x > x1 - r and y < y0 + r:
                    corner = (x1 - r, y0 + r)
                elif x < x0 + r and y > y1 - r:
                    corner = (x0 + r, y1 - r)
                elif x > x1 - r and y > y1 - r:
                    corner = (x1 - r, y1 - r)
                if corner and ((x - corner[0]) ** 2 + (y - corner[1]) ** 2 > r * r):
                    continue
                px[y][x] = (color[0], color[1], color[2], 255)

    # values are fractions of the icon so the same art scales to any size
    rounded(px_of(1 / 32), px_of(1 / 32), px_of(31 / 32), px_of(31 / 32),
            px_of(8 / 32), BLUE)
    rounded(px_of(3 / 32), px_of(3 / 32), px_of(29 / 32), px_of(29 / 32),
            px_of(6 / 32), BLUE_DARK)
    rounded(px_of(6 / 32), px_of(9 / 32), px_of(25 / 32), px_of(13 / 32),
            px_of(2 / 32), WHITE)
    rounded(px_of(6 / 32), px_of(18 / 32), px_of(25 / 32), px_of(22 / 32),
            px_of(2 / 32), WHITE)
    box(px_of(9 / 32), px_of(10 / 32), px_of(10 / 32), px_of(11 / 32), LED)
    box(px_of(9 / 32), px_of(19 / 32), px_of(10 / 32), px_of(20 / 32), GRAY)
    box(px_of(14 / 32), px_of(11 / 32), px_of(23 / 32), px_of(11 / 32), GRAY)
    box(px_of(14 / 32), px_of(20 / 32), px_of(23 / 32), px_of(20 / 32), GRAY)
    return px


def _dib(pixels, size):
    """BITMAPINFOHEADER + bottom-up BGRA data + empty AND mask."""
    head = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    xor = bytearray()
    for y in range(size - 1, -1, -1):
        for b, g, r, a in pixels[y]:
            xor += bytes((b, g, r, a))
    return head + bytes(xor) + bytes((size * size) // 8)


def write_ico(path, sizes=(16, 32, 48)):
    """Write a multi-size 32bpp .ico file."""
    images = [(size, _dib(draw(size), size)) for size in sizes]
    with open(path, "wb") as f:
        f.write(struct.pack("<HHH", 0, 1, len(images)))
        offset = 6 + 16 * len(images)
        for size, image in images:
            f.write(struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32,
                                len(image), offset))
            offset += len(image)
        for _, image in images:
            f.write(image)
    return path


def _png_bytes(size, bg=None):
    """A size x size RGBA .png as bytes."""
    pixels = draw(size, bg=bg)
    raw = bytearray()
    for row in pixels:
        raw.append(0)  # no per-scanline filter
        for b, g, r, a in row:
            raw += bytes((r, g, b, a))

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def write_png(path, size=256, bg=None):
    """Write a size x size RGBA .png file."""
    with open(path, "wb") as f:
        f.write(_png_bytes(size, bg=bg))
    return path


def write_icns(path):
    """Write a macOS .icns holding PNG-packed icons at the standard sizes.

    Each entry is an OSType + length + the PNG bytes for that size
    (ic07=128, ic08=256, ic09=512, ic10=1024), which is the form modern
    macOS accepts without needing the older OSType-compressed encodings.
    """
    entries = b""
    for tag, size in ((b"ic07", 128), (b"ic08", 256), (b"ic09", 512),
                      (b"ic10", 1024)):
        data = _png_bytes(size)
        entries += tag + struct.pack(">I", len(data) + 8) + data
    with open(path, "wb") as f:
        f.write(b"icns" + struct.pack(">I", len(entries) + 8) + entries)
    return path


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    # <root>/assets
    root = os.path.dirname(os.path.dirname(here))
    assets = os.path.join(root, "assets")
    os.makedirs(assets, exist_ok=True)
    print("wrote", write_ico(os.path.join(assets, "my-ftp.ico")))
    print("wrote", write_icns(os.path.join(assets, "my-ftp.icns")))
    print("wrote", write_png(os.path.join(assets, "icon.png"), 256))
    print("wrote", write_png(os.path.join(assets, "apple-touch-icon.png"), 256, bg=CARD_BG))
