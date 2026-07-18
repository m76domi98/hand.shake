"""Pure-stdlib image helpers for qnx where we have no PIL.

Converts the BMP files that qnx's `screenshot` writes into downscaled PNGs
that the vision models accept. Handles 24bpp and 32bpp uncompressed BMPs.
"""

import struct
import zlib


def bmp_to_png(bmp, max_width=800):
    """Convert BMP bytes to PNG bytes, downscaling to at most max_width."""
    if bmp[:2] != b"BM":
        raise ValueError("not a bmp file")
    pixel_offset = struct.unpack_from("<I", bmp, 10)[0]
    width = struct.unpack_from("<i", bmp, 18)[0]
    height = struct.unpack_from("<i", bmp, 22)[0]
    bpp = struct.unpack_from("<H", bmp, 28)[0]
    compression = struct.unpack_from("<I", bmp, 30)[0]
    if bpp not in (24, 32) or compression not in (0, 3):
        raise ValueError(f"unsupported bmp: {bpp}bpp compression={compression}")

    bottom_up = height > 0
    height = abs(height)
    bytes_px = bpp // 8
    stride = ((bpp * width + 31) // 32) * 4
    step = max(1, (width + max_width - 1) // max_width)
    out_w = len(range(0, width, step))

    rows = []
    for y in range(0, height, step):
        src_y = (height - 1 - y) if bottom_up else y
        base = pixel_offset + src_y * stride
        row = bytearray()
        for x in range(0, width, step):
            p = base + x * bytes_px
            # bmp stores pixels as BGR(A)
            row += bytes((bmp[p + 2], bmp[p + 1], bmp[p]))
        rows.append(bytes(row))

    return _png(out_w, len(rows), rows)


def _png(width, height, rgb_rows):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + r for r in rgb_rows)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw, 6))
            + chunk(b"IEND", b""))
