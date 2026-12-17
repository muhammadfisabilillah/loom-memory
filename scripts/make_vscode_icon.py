"""Generate the VS Code extension icon (128x128 PNG, stdlib only).

Design: dark tile, dim vertical warp threads, and three horizontal weft
bands — cyan, magenta, yellow — with white knots where they cross, a
nod to Loom's threads woven into one fabric. Regenerate with:

    python scripts/make_vscode_icon.py
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "vscode-extension" / "icon.png"
SIZE = 128

BG = (13, 17, 23)
WARP = (72, 79, 88)
WEFT = [(34, 211, 238), (232, 121, 249), (250, 204, 21)]  # cyan, magenta, yellow
KNOT = (240, 244, 248)
WARP_X = [30, 62, 94]
WEFT_Y = [28, 62, 96]


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


def main() -> None:
    rows: list[bytes] = []
    for y in range(SIZE):
        row = bytearray(b"\x00")
        for x in range(SIZE):
            color = BG
            for wx in WARP_X:
                if abs(x - wx) <= 1:
                    color = WARP
            for band, wy in zip(WEFT, WEFT_Y):
                if abs(y - wy) <= 2:
                    color = band
            for wx in WARP_X:
                for wy in WEFT_Y:
                    if (x - wx) ** 2 + (y - wy) ** 2 <= 49:
                        color = KNOT
            row += bytes(color)
        rows.append(bytes(row))
    png = b"".join([
        b"\x89PNG\r\n\x1a\n",
        _chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)),
        _chunk(b"IDAT", zlib.compress(b"".join(rows))),
        _chunk(b"IEND", b""),
    ])
    OUT.write_bytes(png)
    print(f"wrote {OUT} ({len(png)} bytes)")


if __name__ == "__main__":
    main()
