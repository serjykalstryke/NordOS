#!/usr/bin/env python3

import struct
import sys

w, h = 960, 540
stride = (w * 3 + 3) & ~3
size = stride * h

with open(sys.argv[1], "wb") as f:
    f.write(struct.pack(
        "<2sIHHI", b"BM", 54 + size, 0, 0, 54
    ))

    f.write(struct.pack(
        "<IiiHHIIiiII",
        40, w, -h, 1, 24, 0,
        size, 2835, 2835, 0, 0
    ))

    for y in range(h):
        row = bytearray()

        for x in range(w):
            r = int(15 + 100 * x / w)
            g = int(30 + 150 * y / h)
            b = int(180 - 90 * x / w)

            if (x // 80 + y // 80) % 2:
                r = min(255, r + 45)
                g = min(255, g + 45)
                b = min(255, b + 45)

            row.extend((b, g, r))

        row.extend(b"\0" * (stride - len(row)))
        f.write(row)

print("PASS: Diagnostic wallpaper created")
