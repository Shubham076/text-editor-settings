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


def _point(x, y, px, py):
    return math.hypot(x - px, y - py)


def _bang(x, y, top=8.0, bottom=12.5, dot=16.0):
    # an exclamation mark, as in GitHub's alert icons
    return min(_segment(x, y, (12, top), (12, bottom)), _point(x, y, 12, dot))


def _note_distance(x, y):
    return min(abs(math.hypot(x - 12, y - 12) - 9.5),
               _segment(x, y, (12, 11), (12, 16.5)), _point(x, y, 12, 7.6))


def _tip_distance(x, y):
    # a light bulb: the glass (open below), its neck and the screw line
    glass = abs(math.hypot(x - 12, y - 9.5) - 6.5) if y < 14.2 else 99.0
    return min(
        glass,
        _segment(x, y, (7.4, 14.0), (9, 16.5)), _segment(x, y, (16.6, 14.0), (15, 16.5)),
        _segment(x, y, (9, 16.5), (15, 16.5)), _segment(x, y, (9.5, 20), (14.5, 20)),
    )


def _important_distance(x, y):
    return min(
        _rrect(x, y, 2.5, 3, 21.5, 17.5, 2.5),
        _segment(x, y, (6.5, 17.5), (6.5, 21.5)), _segment(x, y, (6.5, 21.5), (10.5, 17.5)),
        _bang(x, y, 6.6, 10.6, 13.9),
    )


def _warning_distance(x, y):
    return min(
        _segment(x, y, (12, 3), (22, 20.5)), _segment(x, y, (22, 20.5), (2, 20.5)),
        _segment(x, y, (2, 20.5), (12, 3)), _bang(x, y, 9, 13.5, 17),
    )


def _caution_distance(x, y):
    points = [(8.3, 2.5), (15.7, 2.5), (21.5, 8.3), (21.5, 15.7),
              (15.7, 21.5), (8.3, 21.5), (2.5, 15.7), (2.5, 8.3)]
    edges = min(_segment(x, y, points[i], points[(i + 1) % 8]) for i in range(8))
    return min(edges, _bang(x, y, 7.5, 12.5, 16.3))


def _eye_distance(x, y):
    # Lucide's `eye`: a lens of two arcs from (2, 12) to (22, 12), rising 7
    # units, its tips rounded off (radius 1.5), around a pupil of radius 3
    rounding, offset = 1.5, 3.64
    radius = 10.64 - rounding
    across, along = abs(y - 12), abs(x - 12)
    tip = math.sqrt(radius * radius - offset * offset)
    if (along - tip) * offset > across * tip:
        lens = math.hypot(across, along - tip)
    else:
        lens = math.hypot(across + offset, along) - radius
    return min(abs(lens - rounding), abs(_point(x, y, 12, 12) - 3))


_SHAPES = {
    "eye": _eye_distance,
    "copy": _copy_distance, "check": _check_distance,
    "note": _note_distance, "tip": _tip_distance, "important": _important_distance,
    "warning": _warning_distance, "caution": _caution_distance,
}


def _rrect_signed(x, y, x0, y0, x1, y1, r):
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    qx = abs(x - cx) - ((x1 - x0) / 2 - r)
    qy = abs(y - cy) - ((y1 - y0) / 2 - r)
    return math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r


@lru_cache(maxsize=16)
def checkbox_data_uri(checked, border, fill, mark, size):
    """A GitHub task checkbox: an outlined rounded square, or a filled one with a check.

    The box sits low in its image: an image stands on the text's baseline,
    so this lines the box up with the capitals beside it.
    """
    colours = [tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (border, fill, mark)]
    pixel = 24.0 / size
    rows = bytearray()
    box = (3.0, 5.0, 21.0, 23.0)
    for row in range(size):
        rows.append(0)
        y = (row + 0.5) * pixel
        for column in range(size):
            x = (column + 0.5) * pixel
            d = _rrect_signed(x, y, *box, 4.0)
            if checked:
                inside = max(0.0, min(1.0, 0.5 - d / pixel))
                tick = _segment(x, y, (7.5, 14.5), (10.8, 17.8))
                tick = min(tick, _segment(x, y, (10.8, 17.8), (16.8, 10.6))) - 1.15
                on_tick = max(0.0, min(1.0, 0.5 - tick / pixel)) * inside
                rgb = [colours[1][i] + (colours[2][i] - colours[1][i]) * on_tick for i in range(3)]
                alpha = inside
            else:
                ring = abs(d + 0.75) - 0.75
                alpha = max(0.0, min(1.0, 0.5 - ring / pixel))
                rgb = colours[0]
            rows.extend((*(int(round(c)) for c in rgb), int(round(alpha * 255))))
    return 'data:image/png;base64,' + base64.b64encode(_png(size, rows)).decode('ascii')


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
