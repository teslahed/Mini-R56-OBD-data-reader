"""Build assets/icon.ico from the 700 px car render for the Windows shortcut.

Reads an 8-bit RGBA, non-interlaced PNG (standard library only), crops to the
visible car, and scales it to fill most of each square size. Each output pixel
takes one source pixel at its centre (nearest neighbour), composited onto white,
so edges are hard with no blended pixels. Each size is stored as an uncompressed
32-bit bitmap entry, the most widely supported ICO layout. Run from the project
root: `python tools/make_ico.py`.
"""

import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "assets" / "MiniR56.png"
TARGET = ROOT / "assets" / "icon.ico"
SIZES = (16, 32, 48, 256)
FILL_RATIO = 248 / 256
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
WHITE = (255, 255, 255)
CONTENT_THRESHOLD = 740


def load_rgba(path: Path) -> tuple[int, int, list[bytearray]]:
    data = path.read_bytes()
    if data[:8] != PNG_SIGNATURE:
        raise ValueError(f"{path} is not a PNG file")
    pos, width, height, idat = 8, 0, 0, []
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if tag == b"IHDR":
            width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", body)
            if (depth, colour, interlace) != (8, 6, 0):
                raise ValueError("only 8-bit RGBA, non-interlaced PNG is supported")
        elif tag == b"IDAT":
            idat.append(body)
        elif tag == b"IEND":
            break
        pos += 12 + length

    raw = zlib.decompress(b"".join(idat))
    stride = width * 4
    rows: list[bytearray] = []
    prev = bytearray(stride)
    for y in range(height):
        kind = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        unfilter(kind, line, prev)
        rows.append(line)
        prev = line
    return width, height, rows


def unfilter(kind: int, line: bytearray, prev: bytearray, bpp: int = 4) -> None:
    if kind == 0:
        return
    for i in range(len(line)):
        a = line[i - bpp] if i >= bpp else 0
        b = prev[i]
        c = prev[i - bpp] if i >= bpp else 0
        if kind == 1:
            predicted = a
        elif kind == 2:
            predicted = b
        elif kind == 3:
            predicted = (a + b) >> 1
        elif kind == 4:
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            predicted = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
        else:
            raise ValueError(f"unknown PNG filter type {kind}")
        line[i] = (line[i] + predicted) & 0xFF


def content_box(width: int, height: int, rows: list[bytearray]) -> tuple[int, int, int, int]:
    xs, ys = [], []
    for y, row in enumerate(rows):
        for x in range(width):
            i = x * 4
            if row[i + 3] and row[i] + row[i + 1] + row[i + 2] < CONTENT_THRESHOLD:
                xs.append(x)
                ys.append(y)
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1


def pixel_over_white(row: bytearray, x: int) -> tuple[int, int, int]:
    i = x * 4
    a = row[i + 3] / 255
    return tuple(round(row[i + k] * a + 255 * (1 - a)) for k in range(3))


def fitted_pixels(rows: list[bytearray], box: tuple[int, int, int, int], size: int) -> list[list[tuple[int, int, int]]]:
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    dest_per_src = max(1, round(size * FILL_RATIO)) / max(w, h)
    out_w, out_h = max(1, round(w * dest_per_src)), max(1, round(h * dest_per_src))
    left, top = (size - out_w) // 2, (size - out_h) // 2
    src_per_dest = 1 / dest_per_src

    canvas = [[WHITE] * size for _ in range(size)]
    for dy in range(out_h):
        row = rows[y0 + min(int((dy + 0.5) * src_per_dest), h - 1)]
        for dx in range(out_w):
            x = x0 + min(int((dx + 0.5) * src_per_dest), w - 1)
            canvas[top + dy][left + dx] = pixel_over_white(row, x)
    return canvas


def bitmap_entry(pixels: list[list[tuple[int, int, int]]]) -> bytes:
    size = len(pixels)
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    colour = bytearray()
    for row in reversed(pixels):
        for r, g, b in row:
            colour += bytes((b, g, r, 255))
    mask_row = ((size + 31) // 32) * 4
    return header + bytes(colour) + bytes(mask_row * size)


def ico_bytes(entries: list[tuple[int, bytes]]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(entries))
    directory = b""
    body = b""
    offset = 6 + 16 * len(entries)
    for size, data in entries:
        dim = size if size < 256 else 0
        directory += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        body += data
        offset += len(data)
    return header + directory + body


def main() -> None:
    width, height, rows = load_rgba(SOURCE)
    box = content_box(width, height, rows)
    entries = [(size, bitmap_entry(fitted_pixels(rows, box, size))) for size in SIZES]
    TARGET.write_bytes(ico_bytes(entries))
    print("wrote", TARGET)


if __name__ == "__main__":
    main()
