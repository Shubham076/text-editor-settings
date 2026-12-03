"""Small line icons rasterised to PNG data URIs, tinted from the colour scheme.

minihtml has no svg and Unicode glyphs vary by font, so the icon is drawn here
in pure Python with distance-based antialiasing (same approach as Debugger's
modules/ui/icons.py). Geometry is Lucide's 24-unit `copy` icon, 2-unit stroke.
"""

import base64
import math
import struct
import zlib
from functools import lru_cache

_STROKE = 2.0


def _segment(x, y, a, b):
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(x - ax - t * dx, y - ay - t * dy)


def _arc(x, y, centre, radius, start, end):
    cx, cy = centre
    angle = math.degrees(math.atan2(y - cy, x - cx)) % 360
    if start <= angle <= end:
        return abs(math.hypot(x - cx, y - cy) - radius)
    ends = [(cx + radius * math.cos(math.radians(a)), cy + radius * math.sin(math.radians(a)))
            for a in (start, end)]
    return min(math.hypot(x - ex, y - ey) for ex, ey in ends)


def _rrect(x, y, x0, y0, x1, y1, r):
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    qx = abs(x - cx) - ((x1 - x0) / 2 - r)
    qy = abs(y - cy) - ((y1 - y0) / 2 - r)
    return abs(math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r)


def _copy_distance(x, y):
    # the front sheet, and the back sheet's visible top-left corner
    return min(
        _rrect(x, y, 8, 8, 22, 22, 2),
        _arc(x, y, (4, 14), 2, 90, 180),
        _segment(x, y, (2, 14), (2, 4)),
        _arc(x, y, (4, 4), 2, 180, 270),
        _segment(x, y, (4, 2), (14, 2)),
        _arc(x, y, (14, 4), 2, 270, 360),
    )


def _check_distance(x, y):
    return min(_segment(x, y, (5, 12.5), (10, 17.5)), _segment(x, y, (10, 17.5), (19.5, 7)))


_SHAPES = {"copy": _copy_distance, "check": _check_distance}


def _png(size, rows):
    def chunk(kind, data):
        payload = kind + data
        return struct.pack('>I', len(data)) + payload + struct.pack('>I', zlib.crc32(payload) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(bytes(rows), 9))
            + chunk(b'IEND', b''))


@lru_cache(maxsize=32)
def icon_data_uri(name, color, size, alpha=1.0):
    """PNG data URI of icon `name` in `color` (#rrggbb), `size` pixels square."""
    distance = _SHAPES[name]
    rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
    pixel = 24.0 / size
    half = _STROKE / 2
    rows = bytearray()
    for row in range(size):
        rows.append(0)
        y = (row + 0.5) * pixel
        for column in range(size):
            d = distance((column + 0.5) * pixel, y) - half
            coverage = max(0.0, min(1.0, 0.5 - d / pixel))
            rows.extend((*rgb, int(round(coverage * alpha * 255))))
    return 'data:image/png;base64,' + base64.b64encode(_png(size, rows)).decode('ascii')
