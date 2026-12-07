"""
Pictures the Git tab draws itself: its icons, and each row's piece of the
commit graph.

Icons are line drawings on a 24-unit grid with 2-unit round strokes, the way
the Debugger package draws its own: path data flattened to polylines, then
rasterized with signed-distance antialiasing into a PNG tinted the color
asked for.  Pure Python, cached.

minihtml stands an <img> on the baseline of the text beside it and moves it
for no css, so `drop` draws the shape lower inside its square to bring it to
the middle of the line.
"""
from __future__ import annotations
import base64
import math
import re
import struct
import zlib
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

Point = Tuple[float, float]
RGBA = Tuple[int, int, int, int]


# Path data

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


def _star(cx: float, cy: float, outer: float, inner: float) -> tuple:
    """A four-pointed star with sides that curve in, filled."""
    pts: List[Point] = []
    for k in range(4):
        a = math.radians(-90 + 90 * k)
        b = math.radians(-90 + 90 * (k + 1))
        tip = (cx + outer * math.cos(a), cy + outer * math.sin(a))
        nxt = (cx + outer * math.cos(b), cy + outer * math.sin(b))
        mid = (cx + inner * math.cos((a + b) / 2), cy + inner * math.sin((a + b) / 2))
        for s in range(12):
            t = s / 12
            u = 1 - t
            pts.append((u * u * tip[0] + 2 * u * t * mid[0] + t * t * nxt[0],
                        u * u * tip[1] + 2 * u * t * mid[1] + t * t * nxt[1]))
    return ("solid", tuple(pts))


# The icons.  Each a list of shapes on the 24-unit grid.
ICONS: Dict[str, List[tuple]] = {
    "branch": path("M6 3v12 M9 18a3 3 0 1 1 -6 0a3 3 0 1 1 6 0 M21 6a3 3 0 1 1 -6 0a3 3 0 1 1 6 0 M18 9a9 9 0 0 1 -9 9"),
    "pull": path("M12 5v14 M19 12l-7 7l-7 -7"),
    "push": path("M12 19v-14 M5 12l7 -7l7 7"),
    "fetch": path("M3 12a9 9 0 1 0 9 -9a9.75 9.75 0 0 0 -6.74 2.74l-2.26 2.26 M3 3v5h5"),
    "reset": path("M3 12a9 9 0 1 0 9 -9a9.75 9.75 0 0 0 -6.74 2.74l-2.26 2.26 M3 3v5h5"),
    "check": path("M20 6l-11 11l-5 -5"),
    "minus": path("M5 12h14"),
    "plus": path("M12 5v14 M5 12h14"),
    "discard": path("M9 14l-5 -5l5 -5 M4 9h10.5a5.5 5.5 0 0 1 0 11h-3.5"),
    "generate": [_star(12, 12, 9.5, 1.6)],
    "file": path("M14 3v4a1 1 0 0 0 1 1h4 M17 21h-10a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2h7l5 5v11a2 2 0 0 1 -2 2z"),
    "left": path("M19 12h-14 M11 18l-6 -6l6 -6"),
    "right": path("M5 12h14 M13 18l6 -6l-6 -6"),
    "columns": path("M4 6a2 2 0 0 1 2 -2h12a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2z M9.5 4v16 M14.5 4v16"),
    "blank": [],
    # Stage and unstage in the Changes tab's bar: the mark in a rounded square's outline (BOXED).
    # Stage and unstage over a list in the Git tab: heavier and wider than the line icons (STROKES).
    "plus_heavy": path("M12 4v16 M4 12h16"),
    "minus_heavy": path("M4 12h16"),
    # The Changes tab's bar: the arrows and the whole-editor toggle, longer and heavier (STROKES).
    "up_bold": path("M12 20v-16 M5 11l7 -7l7 7"),
    "down_bold": path("M12 4v16 M19 13l-7 7l-7 -7"),
    "left_bold": path("M20 12h-16 M11 19l-7 -7l7 -7"),
    "maximize_bold": path("M3.5 8v-2.5a2 2 0 0 1 2 -2h2.5 M3.5 16v2.5a2 2 0 0 0 2 2h2.5"
                          " M16 3.5h2.5a2 2 0 0 1 2 2v2.5 M16 20.5h2.5a2 2 0 0 0 2 -2v-2.5"),
    "plus_box": path("M12 8v8 M8 12h8"),
    "minus_box": path("M8 12h8"),
    "box": path("M4 6a2 2 0 0 1 2 -2h12a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2z"),
    "box_check": path("M4 6a2 2 0 0 1 2 -2h12a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2z M8.5 12l2.5 2.5l4.5 -5"),
    "box_some": path("M4 6a2 2 0 0 1 2 -2h12a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2z M8.5 12h7"),
    "unified": path("M4 6a2 2 0 0 1 2 -2h12a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2z M4 12h16"),
    "split": path("M4 6a2 2 0 0 1 2 -2h12a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2z M12 4v16"),
    "list": path("M9 6h11 M9 12h11 M9 18h11 M4 6h1 M4 12h1 M4 18h1"),
    "up": path("M12 19v-14 M5 12l7 -7l7 7"),
    "down": path("M12 5v14 M19 12l-7 7l-7 -7"),
    "words": path("M4 17l4 -10l4 10 M5.5 13.5h5 M15 7v10 M15 13a2.5 2.5 0 1 1 5 0v1.5a2.5 2.5 0 1 1 -5 0 M3 21h18"),
    "maximize": path("M4 8v-2a2 2 0 0 1 2 -2h2 M4 16v2a2 2 0 0 0 2 2h2 M16 4h2a2 2 0 0 1 2 2v2 M16 20h2a2 2 0 0 0 2 -2v-2"),
    "stash": path("M3 6a2 2 0 0 1 2 -2h14a2 2 0 0 1 2 2a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2 M5 8v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2 -2v-10 M10 12h4"),
    "copy": path("M8 10a2 2 0 0 1 2 -2h8a2 2 0 0 1 2 2v8a2 2 0 0 1 -2 2h-8a2 2 0 0 1 -2 -2z M16 8v-2a2 2 0 0 0 -2 -2h-8a2 2 0 0 0 -2 2v8a2 2 0 0 0 2 2h2"),
}
STROKE = 2.0
STROKES = {"plus_heavy": 3.0, "minus_heavy": 3.0, "up_bold": 2.6, "down_bold": 2.6, "left_bold": 2.6,
           "maximize_bold": 2.6}    # an icon drawn with a stroke of its own
BOXED = {"plus_box", "minus_box"}       # an icon drawn inside a rounded square's outline


# Rasterizing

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


def _png(w: int, h: int, rows: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def _uri(data: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def hex_rgb(color: str) -> Tuple[int, int, int]:
    c = color.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


ICON_SCALE = 0.84   # the shape inside its square, leaving room to draw it lower


@lru_cache(maxsize=512)
def icon(name: str, color: str, size: int, drop: float = 0.0, scale: float = ICON_SCALE) -> str:
    """`name` in `color`, `size` device pixels square, as a data uri.

    The shape is drawn at `scale` about the middle and `drop` grid units
    lower, so that lowering it (to sit level with text) never cuts off its
    bottom stroke.
    """
    shapes = ICONS[name]
    r, g, b = hex_rgb(color)
    boxed = name in BOXED
    if boxed:
        # Shown in an image 1.15 times the line icons': drawn this much
        # smaller and lower, its middle is level with theirs.
        # The outline is as tall as the tallest line icon drawn low (diff.LOW).
        scale, drop = 0.807, 4.74
    unit = 24 / size
    pixel = unit / scale
    half = STROKES.get(name, STROKE) / 2
    rows = bytearray()
    for row in range(size):
        rows.append(0)
        y = ((row + 0.5) * unit - drop - 12) / scale + 12
        for col in range(size):
            x = ((col + 0.5) * unit - 12) / scale + 12
            a = 0.0
            for s in shapes:
                a = max(a, max(0.0, min(1.0, 0.5 - _distance(s, x, y, half) / pixel)))
                if a >= 1:
                    break
            if boxed and a < 1:
                # The outline: a square 4 to 20, its corners rounded by 6 (a squircle, nearly).
                qx, qy = abs(x - 12) - 2, abs(y - 12) - 2
                d = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - 6
                a = max(a, max(0.0, min(1.0, 0.5 - (abs(d) - half) / pixel)))
            rows.extend((r, g, b, int(round(a * 255))))
    return _uri(_png(size, size, bytes(rows)))


MARKS = {"box_check": path("M7.5 12.5l3 3l6 -6.5"), "box_some": path("M7.5 12h9")}


@lru_cache(maxsize=64)
def check_box(name: str, color: str, ink: str, size: int, drop: float = 0.0, scale: float = ICON_SCALE) -> str:
    """A ticked box ("box_check") or a partly ticked one ("box_some"): a
    rounded square filled with `color`, its mark in `ink`; drawn as icon()
    draws, as a data uri."""
    r, g, b = hex_rgb(color)
    ir, ig, ib = hex_rgb(ink)
    shapes = MARKS[name]
    unit = 24 / size
    pixel = unit / scale
    rows = bytearray()
    for row in range(size):
        rows.append(0)
        y = ((row + 0.5) * unit - drop - 12) / scale + 12
        for col in range(size):
            x = ((col + 0.5) * unit - 12) / scale + 12
            # The square: 3 to 21, its corners rounded by 3.
            qx, qy = abs(x - 12) - 6, abs(y - 12) - 6
            d = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - 3
            a = max(0.0, min(1.0, 0.5 - d / pixel))
            m = 0.0
            if a:
                for sh in shapes:
                    m = max(m, max(0.0, min(1.0, 0.5 - _distance(sh, x, y, 1.15) / pixel)))
            rows.extend((int(round(r + (ir - r) * m)), int(round(g + (ig - g) * m)), int(round(b + (ib - b) * m)),
                         int(round(a * 255))))
    return _uri(_png(size, size, bytes(rows)))


@lru_cache(maxsize=256)
def pill_part(name: str, color: str, fill: str, edge: str, page: str, w: int, h: int, box_h: int,
              radius: float, left: bool, right: bool, icon_px: int, margin: int = 0) -> str:
    """One icon's share of a rounded box, as a data uri `w` x `h` device
    pixels: the page color around a box `box_h` tall in the middle, filled
    `fill` with a one pixel `edge`, rounded on the `left` and/or `right` end
    (open on the other, where the next part goes on), the icon `icon_px`
    square in its middle; `margin` pixels of page after a right end.  Drawn whole, so it lines up to the pixel where
    markup would not (an annotation leaves room before a box drawn in CSS)."""
    ic, fc, ec, pc = hex_rgb(color), hex_rgb(fill), hex_rgb(edge), hex_rgb(page)
    shapes = ICONS[name]
    top = (h - box_h) / 2
    x0, x1 = (0.5 if left else -radius - 2), (w - margin - 0.5 if right else w + radius + 2)
    y0, y1 = top + 0.5, top + box_h - 0.5
    ix, iy = (w - margin - icon_px) / 2, (h - icon_px) / 2
    unit = 24 / icon_px
    pixel = unit / ICON_SCALE
    half = STROKE / 2
    rows = bytearray()
    for row in range(h):
        rows.append(0)
        py = row + 0.5
        for col in range(w):
            px_ = col + 0.5
            # Signed distance to the rounded box (negative inside).
            qx = max(x0 + radius - px_, px_ - (x1 - radius), 0.0)
            qy = max(y0 + radius - py, py - (y1 - radius), 0.0)
            d = (qx * qx + qy * qy) ** 0.5 - radius
            inside = max(0.0, min(1.0, 0.5 - d))
            ring = max(0.0, min(1.0, 0.5 - abs(d + 0.5)))
            c = [p * (1 - inside) + f * inside for p, f in zip(pc, fc)]
            c = [a * (1 - ring) + e * ring for a, e in zip(c, ec)]
            # The icon over it.
            a = 0.0
            if ix <= col < ix + icon_px and iy <= row < iy + icon_px:
                x = ((col - ix + 0.5) * unit - 12) / ICON_SCALE + 12
                y = ((row - iy + 0.5) * unit - 12) / ICON_SCALE + 12
                for sh in shapes:
                    a = max(a, max(0.0, min(1.0, 0.5 - _distance(sh, x, y, half) / pixel)))
                    if a >= 1:
                        break
            c = [b * (1 - a) + i * a for b, i in zip(c, ic)]
            rows.extend((int(round(c[0])), int(round(c[1])), int(round(c[2])), 255))
    return _uri(_png(w, h, bytes(rows)))


# The commit graph, one row at a time.  Coordinates are device pixels.

@lru_cache(maxsize=4096)
def graph_row(width: int, height: int, lane: float, first: float, stroke: float, dot: float,
              shapes: Tuple[tuple, ...], background: Optional[str]) -> str:
    """One row's piece of the graph.

    `shapes` are ("seg", (x0, y0), (x1, y1), color), ("disc", (x, y), r, color)
    and ("ring", (x, y), r, color, fill) with x in lanes (0 = the first) and y
    in rows (0 = the top, 1 = the bottom); drawn in order.

    Most of a row is lanes running straight down, whose coverage depends on x
    alone: those are worked out once per column, not per pixel.
    """
    bg = (hex_rgb(background) + (255,)) if background else (0, 0, 0, 0)
    canvas = bytearray(bytes(bg) * (width * height))
    half = stroke / 2

    def X(l: float) -> float:
        return first + l * lane

    def blend(i: int, cr: int, cg: int, cb: int, a: float) -> None:
        da = canvas[i + 3] / 255
        oa = a + da * (1 - a)
        if oa <= 0:
            return
        k = da * (1 - a)
        canvas[i] = int((cr * a + canvas[i] * k) / oa)
        canvas[i + 1] = int((cg * a + canvas[i + 1] * k) / oa)
        canvas[i + 2] = int((cb * a + canvas[i + 2] * k) / oa)
        canvas[i + 3] = int(oa * 255)

    def paint(geom: tuple, color: str, box: Tuple[float, float, float, float]) -> None:
        cr, cg, cb = hex_rgb(color)
        x0, x1 = max(0, int(box[0])), min(width, int(math.ceil(box[1])) + 1)
        y0, y1 = max(0, int(box[2])), min(height, int(math.ceil(box[3])) + 1)
        for yy in range(y0, y1):
            base = yy * width * 4
            for xx in range(x0, x1):
                a = 0.5 - _distance(geom, xx + 0.5, yy + 0.5, half)
                if a > 0:
                    blend(base + xx * 4, cr, cg, cb, a if a < 1 else 1.0)

    for s in shapes:
        kind = s[0]
        if kind == "seg":
            (l0, r0), (l1, r1), color = s[1], s[2], s[3]
            if l0 == l1:
                # Straight down: one row of coverage, laid on every row it spans.
                cx = X(l0)
                cr, cg, cb = hex_rgb(color)
                xs = [(xx, 0.5 - (abs(xx + 0.5 - cx) - half)) for xx in range(max(0, int(cx - stroke)),
                                                                             min(width, int(cx + stroke) + 2))]
                xs = [(xx, a if a < 1 else 1.0) for xx, a in xs if a > 0]
                for yy in range(max(0, int(min(r0, r1) * height)), min(height, int(math.ceil(max(r0, r1) * height)))):
                    base = yy * width * 4
                    for xx, a in xs:
                        blend(base + xx * 4, cr, cg, cb, a)
                continue
            geom = ("seg", (X(l0), r0 * height), (X(l1), r1 * height))
            paint(geom, color, (min(X(l0), X(l1)) - stroke, max(X(l0), X(l1)) + stroke,
                                min(r0, r1) * height - stroke, max(r0, r1) * height + stroke))
        elif kind == "disc":
            (l, rr), radius, color = s[1], s[2], s[3]
            c = (X(l), rr * height)
            paint(("disc", c, radius), color, (c[0] - radius - 2, c[0] + radius + 2, c[1] - radius - 2, c[1] + radius + 2))
        else:  # ring with a fill inside
            (l, rr), radius, color, fill = s[1], s[2], s[3], s[4]
            c = (X(l), rr * height)
            box = (c[0] - radius - stroke, c[0] + radius + stroke, c[1] - radius - stroke, c[1] + radius + stroke)
            paint(("disc", c, radius), fill, box)
            paint(("ring", c, radius), color, box)
    raw = bytearray()
    stride = width * 4
    for yy in range(height):
        raw.append(0)
        raw.extend(canvas[yy * stride:(yy + 1) * stride])
    return _uri(_png_fast(width, height, bytes(raw)))


def _png_fast(w: int, h: int, rows: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b""))


def sheet(names: Sequence[str], color: str = "#2b2b2b", size: int = 96) -> bytes:
    """The icons side by side on white, to look at them."""
    pad = size // 4
    W = len(names) * (size + pad) + pad
    H = size + 2 * pad
    canvas = [[(255, 255, 255)] * W for _ in range(H)]
    r, g, b = hex_rgb(color)
    for i, name in enumerate(names):
        ox = pad + i * (size + pad)
        pixel = 24 / size
        for row in range(size):
            for col in range(size):
                a = 0.0
                for s in ICONS[name]:
                    a = max(a, max(0.0, min(1.0, 0.5 - _distance(s, (col + 0.5) * pixel, (row + 0.5) * pixel, 1) / pixel)))
                if a:
                    canvas[pad + row][ox + col] = (int(255 * (1 - a) + r * a), int(255 * (1 - a) + g * a), int(255 * (1 - a) + b * a))
    raw = bytearray()
    for row in canvas:
        raw.append(0)
        for px in row:
            raw.extend((*px, 255))
    return _png(W, H, bytes(raw))
