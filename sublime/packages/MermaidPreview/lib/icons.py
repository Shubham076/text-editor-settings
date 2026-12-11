"""Line icons rasterised to PNG data URIs in a colour of the scheme.

minihtml draws no SVG (checked on build 4215: an SVG <img>, data URI or file,
shows the broken-image box), so each icon is a distance function over Lucide's
24-unit grid, antialiased here in pure Python, as MarkdownPreviewOverlay's
overlay/icons.py does.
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


def _polyline(x, y, points):
    return min(_segment(x, y, points[i], points[i + 1]) for i in range(len(points) - 1))


def _arc(x, y, centre, radius, start, end):
    """An arc from `start` to `end` degrees, measured clockwise (y grows down)."""
    cx, cy = centre
    angle = math.degrees(math.atan2(y - cy, x - cx)) % 360
    if start <= angle <= end:
        return abs(math.hypot(x - cx, y - cy) - radius)
    ends = [(cx + radius * math.cos(math.radians(a)), cy + radius * math.sin(math.radians(a)))
            for a in (start, end)]
    return min(math.hypot(x - ex, y - ey) for ex, ey in ends)


def _eye(x, y):
    # the lids: two arcs through (2, 12), (12, 5) / (12, 19) and (22, 12); the pupil
    return min(
        _arc(x, y, (12, 15.64), 10.64, 200, 340),
        _arc(x, y, (12, 8.36), 10.64, 20, 160),
        abs(math.hypot(x - 12, y - 12) - 3),
    )


def _code(x, y):
    return min(_polyline(x, y, [(16, 18), (22, 12), (16, 6)]),
               _polyline(x, y, [(8, 6), (2, 12), (8, 18)]))


def _minus(x, y):
    return _segment(x, y, (5, 12), (19, 12))


def _plus(x, y):
    return min(_segment(x, y, (5, 12), (19, 12)), _segment(x, y, (12, 5), (12, 19)))


def _fit(x, y):
    return min(
        _polyline(x, y, [(3, 8), (3, 3), (8, 3)]),
        _polyline(x, y, [(16, 3), (21, 3), (21, 8)]),
        _polyline(x, y, [(21, 16), (21, 21), (16, 21)]),
        _polyline(x, y, [(8, 21), (3, 21), (3, 16)]),
    )


def _fullscreen(x, y):
    # four rounded corners, as Lucide's "scan"
    return min(
        _polyline(x, y, [(3, 8), (3, 6)]), _arc(x, y, (6, 6), 3, 180, 270), _polyline(x, y, [(6, 3), (8, 3)]),
        _polyline(x, y, [(16, 3), (18, 3)]), _arc(x, y, (18, 6), 3, 270, 360), _polyline(x, y, [(21, 6), (21, 8)]),
        _polyline(x, y, [(21, 16), (21, 18)]), _arc(x, y, (18, 18), 3, 0, 90), _polyline(x, y, [(18, 21), (16, 21)]),
        _polyline(x, y, [(8, 21), (6, 21)]), _arc(x, y, (6, 18), 3, 90, 180), _polyline(x, y, [(3, 18), (3, 16)]),
    )


def _back(x, y):
    return min(_segment(x, y, (19, 12), (5, 12)), _polyline(x, y, [(12, 5), (5, 12), (12, 19)]))


def _download(x, y):
    return min(
        _polyline(x, y, [(3, 15), (3, 21), (21, 21), (21, 15)]),
        _polyline(x, y, [(7, 10), (12, 15), (17, 10)]),
        _segment(x, y, (12, 15), (12, 3)),
    )


def _copy(x, y):
    def rrect(x0, y0, x1, y1):
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        qx = abs(x - cx) - ((x1 - x0) / 2 - 2)
        qy = abs(y - cy) - ((y1 - y0) / 2 - 2)
        return abs(math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - 2)
    return min(rrect(8, 8, 22, 22), _polyline(x, y, [(4, 16), (2, 14), (2, 4), (4, 2), (14, 2), (16, 4)]))


def _check(x, y):
    return _polyline(x, y, [(5, 12.5), (10, 17.5), (19.5, 7)])


_SHAPES = {
    "eye": _eye, "code": _code, "minus": _minus, "plus": _plus, "fit": _fit,
    "download": _download, "fullscreen": _fullscreen, "back": _back, "copy": _copy, "check": _check,
}


def _png(width, height, rows):
    def chunk(kind, data):
        payload = kind + data
        return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
            + chunk(b"IEND", b""))


@lru_cache(maxsize=64)
def icon_data_uri(name, color, size, alpha=1.0, scale=1.0, drop=0.0):
    """PNG data URI of icon `name` in `color` (#rrggbb), `size` pixels square.

    `scale` shrinks the glyph about the centre and `drop` moves it down, in grid
    units. An image stands on the text's baseline and no CSS moves it, so an
    icon meant to sit level with a word is drawn smaller and low in its square.
    """
    distance = _SHAPES[name]
    rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
    pixel = 24.0 / size
    half = _STROKE / 2
    rows = bytearray()
    for row in range(size):
        rows.append(0)
        py = 12 + ((row + 0.5) * pixel - 12 - drop) / scale
        for column in range(size):
            px = 12 + ((column + 0.5) * pixel - 12) / scale
            d = (distance(px, py) - half) * scale
            coverage = max(0.0, min(1.0, 0.5 - d / pixel))
            rows.extend((rgb[0], rgb[1], rgb[2], int(round(coverage * alpha * 255))))
    return "data:image/png;base64," + base64.b64encode(_png(size, size, rows)).decode("ascii")
