"""Draws the PC Remote icon (a monitor with a live dot on the dark app tile) as pc-remote.ico and web/icon.png.
Standard library only: shapes are signed distance fields, so the edges are anti-aliased at every size.
Run: py -3 tools/make_icon.py"""
import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACCENT, SCREEN, LIVE = (106, 168, 255), (14, 18, 38), (126, 240, 176)


def rrect(px, py, x0, y0, x1, y1, r):
    hx, hy = (x1 - x0) / 2 - r, (y1 - y0) / 2 - r
    qx, qy = abs(px - (x0 + x1) / 2) - hx, abs(py - (y0 + y1) / 2) - hy
    return math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r


def draw(size: int, dot=LIVE) -> bytes:
    rows = []
    for j in range(size):
        row = bytearray([0])  # PNG filter: none
        for i in range(size):
            u, v = (i + .5) / size, (j + .5) / size
            top = (42, 53, 102)
            bg = tuple(round(t + (b - t) * v) for t, b in zip(top, (11, 12, 18)))
            layers = [(bg, rrect(u, v, .03, .03, .97, .97, .23)),
                      (ACCENT, rrect(u, v, .17, .24, .83, .68, .06)),
                      (SCREEN, rrect(u, v, .22, .29, .78, .63, .03)),
                      (ACCENT, rrect(u, v, .45, .66, .55, .76, .0)),
                      (ACCENT, rrect(u, v, .32, .74, .68, .80, .03)),
                      (dot, math.hypot(u - .5, v - .46) - .075)]
            p, a = [0.0, 0.0, 0.0], 0.0  # premultiplied colour and alpha
            for colour, dist in layers:
                cover = min(1.0, max(0.0, .5 - dist * size))
                p = [c * cover + q * (1 - cover) for c, q in zip(colour, p)]
                a = cover + a * (1 - cover)
            row += bytes([round(c / a) if a else 0 for c in p] + [round(a * 255)])
        rows.append(bytes(row))
    return png(size, b"".join(rows))


def png(size: int, raw: bytes) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico(pngs: dict[int, bytes]) -> bytes:
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset, entries, blobs = 6 + 16 * len(pngs), b"", b""
    for size, data in pngs.items():
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return head + entries + blobs


if __name__ == "__main__":
    sizes = (16, 24, 32, 48, 64, 256)
    (ROOT / "pc-remote.ico").write_bytes(ico({s: draw(s) for s in sizes}))
    (ROOT / "web" / "icon.png").write_bytes(draw(192))
    print("wrote pc-remote.ico and web/icon.png")
