"""
Pictures the panel draws itself, where minihtml's CSS cannot: no shadows,
and rounded boxes inside rounded boxes do not line up.  Pure Python PNGs,
anti-aliased with signed distances, transparent around the shape so they sit
on any background (a card's grey band, the page), cached.

    toggle(on, ...)   a switch: a rounded track and a round knob with a soft
                      shadow, the knob to the right when on
    icon(name, ...)   a line icon (trash) on a 24-unit grid, 2-unit round
                      strokes, as the Git package draws its own (the path
                      helpers are copied from Git/core/drawn.py)

minihtml stands an <img> on the text's baseline and no CSS moves it, so a
picture meant to sit level with text is drawn about text height.
"""
from __future__ import annotations
import base64
import math
import re
import struct
import zlib
from functools import lru_cache
from typing import Dict, List, Tuple

Point = Tuple[float, float]

RGB = Tuple[int, int, int]


def _png(w: int, h: int, rows: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def _uri(data: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def _rgb(c: str) -> RGB:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _over(dst: Tuple[float, float, float, float], rgb: RGB, a: float) -> Tuple[float, float, float, float]:
    """`rgb` at alpha `a` over `dst` (straight alpha)."""
    r, g, b, da = dst
    out = a + da * (1 - a)
    if out <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    mix = lambda s, d: (s * a + d * da * (1 - a)) / out
    return (mix(rgb[0], r), mix(rgb[1], g), mix(rgb[2], b), out)


def _pill_distance(px: float, py: float, x0: float, y0: float, x1: float, y1: float) -> float:
    """Signed distance to a pill (a box with round ends), negative inside."""
    r = (y1 - y0) / 2
    cy = (y0 + y1) / 2
    cx = min(max(px, x0 + r), x1 - r)
    return math.hypot(px - cx, py - cy) - r


@lru_cache(maxsize=64)
def toggle(on: bool, track_on: str, track_off: str, knob: str, edge: str, w: int, h: int) -> str:
    """A switch `w` x `h` device pixels as a data uri.

    minihtml stands a picture on the text's baseline and nothing moves it,
    so the switch is drawn about text height with its knob down to the
    picture's bottom (the baseline): it then sits level with the words
    beside it.  The knob is a circle a little taller than the track, with a
    soft shadow below it; `edge` is a faint ring that keeps a white knob
    visible on a light page.
    """
    pad_top, pad_bottom = h * 0.03, h * 0.13
    kr = (h - pad_top - pad_bottom) / 2          # the knob's radius
    ky = pad_top + kr
    pad_x = h * 0.10
    th = 2 * kr * 0.78                           # the track's height
    tx0, tx1 = pad_x + kr * 0.30, w - pad_x - kr * 0.30
    ty0, ty1 = ky - th / 2, ky + th / 2
    kx = (w - pad_x - kr) if on else (pad_x + kr)
    track = _rgb(track_on if on else track_off)
    knob_c, edge_c, shadow = _rgb(knob), _rgb(edge), (0, 0, 0)
    blur = max(2.0, h * 0.14)
    rows = bytearray()
    for row in range(h):
        rows.append(0)
        py = row + 0.5
        for col in range(w):
            px = col + 0.5
            c = (0.0, 0.0, 0.0, 0.0)
            d = _pill_distance(px, py, tx0, ty0, tx1, ty1)
            c = _over(c, track, max(0.0, min(1.0, 0.5 - d)))
            # The knob's shadow: a blurred disc a little below the knob.
            ds = math.hypot(px - kx, py - (ky + h * 0.05)) - kr
            s = max(0.0, min(1.0, 1 - (ds + blur * 0.3) / blur)) if ds < blur else 0.0
            c = _over(c, shadow, 0.26 * s * s)
            dk = math.hypot(px - kx, py - ky) - kr
            c = _over(c, edge_c, max(0.0, min(1.0, 0.5 - dk)) * 0.35)
            c = _over(c, knob_c, max(0.0, min(1.0, 0.5 - (dk + 0.9))))
            rows.extend((int(round(c[0])), int(round(c[1])), int(round(c[2])), int(round(c[3] * 255))))
    return _uri(_png(w, h, bytes(rows)))


# Line icons ------------------------------------------------------------------

def _arc_points(x1, y1, rx, ry, large, sweep, x2, y2) -> List[Point]:
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    scale = dx * dx / (rx * rx) + dy * dy / (ry * ry)
    if scale > 1:
        rx, ry = rx * math.sqrt(scale), ry * math.sqrt(scale)
    num = rx * rx * ry * ry - rx * rx * dy * dy - ry * ry * dx * dx
    den = rx * rx * dy * dy + ry * ry * dx * dx
    k = math.sqrt(max(0.0, num / den)) * (-1 if large == sweep else 1) if den else 0
    cxp, cyp = k * rx * dy / ry, -k * ry * dx / rx
    cx, cy = cxp + (x1 + x2) / 2, cyp + (y1 + y2) / 2
    a0 = math.atan2((dy - cyp) / ry, (dx - cxp) / rx)
    delta = math.atan2((-dy - cyp) / ry, (-dx - cxp) / rx) - a0
    if sweep and delta < 0:
        delta += 2 * math.pi
    elif not sweep and delta > 0:
        delta -= 2 * math.pi
    steps = max(2, math.ceil(abs(delta) / (math.pi / 10)))
    return [(cx + rx * math.cos(a0 + delta * i / steps), cy + ry * math.sin(a0 + delta * i / steps))
            for i in range(1, steps)] + [(x2, y2)]


def path(data: str) -> List[tuple]:
    """Svg path data (M L H V C Q A Z, absolute or relative) as polylines."""
    tokens = re.findall(r"[MmLlHhVvCcQqAaZz]|-?\d*\.?\d+(?:e-?\d+)?", data)
    shapes: List[tuple] = []
    pts: List[Point] = []
    x = y = 0.0
    i = 0
    cmd = ""

    def take(n):
        nonlocal i
        vals = [float(t) for t in tokens[i:i + n]]
        i += n
        return vals

    def end(closed):
        if len(pts) > 1:
            shapes.append(("poly", tuple(pts), closed))

    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
        rel = cmd.islower()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        kind = cmd.upper()
        if kind == "Z":
            end(True)
            x, y = pts[0]
            pts = [(x, y)]
            continue
        if kind == "M":
            end(False)
            a, b = take(2)
            x, y = a + ox, b + oy
            pts = [(x, y)]
            cmd = "l" if rel else "L"
            continue
        if kind == "L":
            a, b = take(2)
            x, y = a + ox, b + oy
        elif kind == "H":
            x = take(1)[0] + ox
        elif kind == "V":
            y = take(1)[0] + oy
        elif kind == "C":
            x1, y1, x2, y2, x3, y3 = take(6)
            for s in range(1, 8):
                t = s / 8
                u = 1 - t
                pts.append((u ** 3 * x + 3 * u * u * t * (x1 + ox) + 3 * u * t * t * (x2 + ox) + t ** 3 * (x3 + ox),
                            u ** 3 * y + 3 * u * u * t * (y1 + oy) + 3 * u * t * t * (y2 + oy) + t ** 3 * (y3 + oy)))
            x, y = x3 + ox, y3 + oy
        elif kind == "Q":
            x1, y1, x2, y2 = take(4)
            for s in range(1, 8):
                t = s / 8
                u = 1 - t
                pts.append((u * u * x + 2 * u * t * (x1 + ox) + t * t * (x2 + ox),
                            u * u * y + 2 * u * t * (y1 + oy) + t * t * (y2 + oy)))
            x, y = x2 + ox, y2 + oy
        elif kind == "A":
            rx, ry, _, large, sweep, x2, y2 = take(7)
            pts.extend(_arc_points(x, y, rx, ry, bool(large), bool(sweep), x2 + ox, y2 + oy)[:-1])
            x, y = x2 + ox, y2 + oy
        pts.append((x, y))
    end(False)
    return shapes


def _seg(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    n = dx * dx + dy * dy
    t = 0.0 if not n else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / n))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _distance(shape: tuple, x: float, y: float, half: float) -> float:
    kind = shape[0]
    if kind == "poly":
        pts, closed = shape[1], shape[2]
        pairs = zip(pts, pts[1:] + ((pts[0],) if closed else ()))
        return min(_seg(x, y, a[0], a[1], b[0], b[1]) for a, b in pairs) - half
    if kind == "solid":
        pts = shape[1]
        pairs = list(zip(pts, pts[1:] + pts[:1]))
        d = min(_seg(x, y, a[0], a[1], b[0], b[1]) for a, b in pairs)
        inside = sum(1 for a, b in pairs if (a[1] > y) != (b[1] > y)
                     and x < a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])) % 2
        return -d if inside else d
    if kind == "disc":
        (cx, cy), r = shape[1], shape[2]
        return math.hypot(x - cx, y - cy) - r
    if kind == "ring":
        (cx, cy), r = shape[1], shape[2]
        return abs(math.hypot(x - cx, y - cy) - r) - half
    if kind == "seg":
        (ax, ay), (bx, by) = shape[1], shape[2]
        return _seg(x, y, ax, ay, bx, by) - half
    raise ValueError(kind)


ICONS: Dict[str, List[tuple]] = {
    "trash": path("M4 7h16 M10 11v6 M14 11v6 M5 7l1 12a2 2 0 0 0 2 2h8a2 2 0 0 0 2 -2l1 -12 "
                  "M9 7v-3a1 1 0 0 1 1 -1h4a1 1 0 0 1 1 1v3"),
    # Lucide's copy, as the Markdown preview draws it: the front sheet and
    # the corner of the one behind it.  The check it turns into once copied.
    "copy": path("M10 8h10a2 2 0 0 1 2 2v10a2 2 0 0 1 -2 2h-10a2 2 0 0 1 -2 -2v-10a2 2 0 0 1 2 -2 "
                 "M4 16a2 2 0 0 1 -2 -2v-10a2 2 0 0 1 2 -2h10a2 2 0 0 1 2 2"),
    "check": path("M5 12.5l5 5l9.5 -10.5"),
    # Tabler's refresh: try again.
    "retry": path("M20 11a8.1 8.1 0 0 0 -15.5 -2 M4 5v4h4 M4 13a8.1 8.1 0 0 0 15.5 2 M20 19v-4h-4"),
}
STROKE = 2.0
ICON_SCALE = 0.84


@lru_cache(maxsize=256)
def icon(name: str, color: str, size: int, drop: float = 0.0) -> str:
    """`name` in `color`, `size` device pixels square, as a data uri; drawn
    `drop` grid units lower so it sits level with text."""
    shapes = ICONS[name]
    r, g, b = _rgb(color)
    unit = 24 / size
    pixel = unit / ICON_SCALE
    half = STROKE / 2
    rows = bytearray()
    for row in range(size):
        rows.append(0)
        y = ((row + 0.5) * unit - drop - 12) / ICON_SCALE + 12
        for col in range(size):
            x = ((col + 0.5) * unit - 12) / ICON_SCALE + 12
            a = 0.0
            for s in shapes:
                a = max(a, max(0.0, min(1.0, 0.5 - _distance(s, x, y, half) / pixel)))
                if a >= 1:
                    break
            rows.extend((r, g, b, int(round(a * 255))))
    return _uri(_png(size, size, bytes(rows)))
