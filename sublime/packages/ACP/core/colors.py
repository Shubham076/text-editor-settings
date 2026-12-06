"""
The panel's colors, all made from the view's color scheme, so a dark scheme
gives the mock's dark look and a light one its light twin.

The mock was drawn on #1b1d23 with text #c9ced8; each color here is the
mock's color written as a mix of the scheme's text into its background (or
of one of its accents into the background), then made readable.
"""
from __future__ import annotations
from typing import Dict, Tuple

import sublime

RGB = Tuple[float, float, float]


def hex_rgb(c: str) -> RGB:
    c = (c or "#000000").lstrip("#")[:6]
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
    except ValueError:
        return (0, 0, 0)


def hexc(c: RGB) -> str:
    return "#" + "".join("{:02x}".format(max(0, min(255, int(round(v))))) for v in c)


def mix(a: RGB, b: RGB, t: float) -> RGB:
    """`t` of a over b."""
    return tuple(x * t + y * (1 - t) for x, y in zip(a, b))  # type: ignore


def lum(c: RGB) -> float:
    def ch(v: float) -> float:
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])


def contrast(a: RGB, b: RGB) -> float:
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def strong(fg: RGB, bg: RGB, ratio: float) -> RGB:
    """`fg`, darkened on a light page or lightened on a dark one, until it
    reads at `ratio` on `bg`."""
    toward = (0, 0, 0) if lum(bg) > 0.4 else (255, 255, 255)
    c = fg
    for _ in range(30):
        if contrast(c, bg) >= ratio:
            break
        c = mix(toward, c, 0.1)
    return c


def scheme_colors(view: sublime.View) -> Dict[str, str]:
    """Orange, green, red, yellow and blue from the scheme: its diff scopes,
    then Sublime's names for its colors, then defaults."""
    st = view.style()
    fg = (st.get("foreground") or "#000000")[:7].lower()

    def pick(scopes, names, default: str) -> str:
        for scope in scopes:
            c = (view.style_for_scope(scope).get("foreground") or "")[:7].lower()
            if c and c != fg:
                return c
        for name in names:
            c = (st.get(name) or "")[:7].lower()
            if c and c != fg:
                return c
        return default

    return {
        "orange": pick((), ("orangish", "yellowish"), "#e5a35a"),
        "green": pick(("markup.inserted.diff", "markup.inserted"), ("greenish",), "#7ec699"),
        "red": pick(("markup.deleted.diff", "markup.deleted"), ("redish",), "#f07178"),
        "yellow": pick(("markup.changed.diff", "markup.changed"), ("yellowish", "orangish"), "#e8c48f"),
        "blue": pick((), ("bluish", "accent"), "#6cb6ff"),
    }


class Colors:
    def __init__(self, view: sublime.View) -> None:
        st = view.style()
        bg = hex_rgb(st.get("background", "#ffffff"))
        fg = hex_rgb(st.get("foreground", "#000000"))
        self.dark = lum(bg) < 0.4
        pal = {k: hex_rgb(v) for k, v in scheme_colors(view).items()}

        self.bg = hexc(bg)
        self.fg = hexc(fg)
        # #e6e9ef in the mock: the user's words and code, a step brighter.
        self.text = hexc(strong(fg, bg, 9.0))
        # #d4d8e0: the agent's prose.
        self.prose = hexc(strong(fg, bg, 7.0))
        # #8a919e: labels, paths, hints.
        self.muted = hexc(strong(mix(fg, bg, 0.55), bg, 4.6))
        # #232730 the user's bubble, #262a32 chips and inline code,
        # #1f2228 a card's header, #2a2e36 / #2e323b borders.
        self.bubble = hexc(mix(fg, bg, 0.10))
        self.on_bubble = hexc(strong(fg, mix(fg, bg, 0.10), 9.0))
        self.bubble_muted = hexc(strong(mix(fg, bg, 0.55), mix(fg, bg, 0.10), 4.6))
        self.chip = hexc(mix(fg, bg, 0.065))
        self.code = self.chip
        self.card_head = hexc(mix(fg, bg, 0.025))
        self.border = hexc(mix(fg, bg, 0.085))
        self.rule = hexc(mix(fg, bg, 0.065))
        self.on_chip = hexc(strong(fg, mix(fg, bg, 0.065), 7.0))
        # Buttons are grey: a fill that stands clear of the card or box
        # behind it, a stronger one for the main choice.
        self.button = hexc(mix(fg, bg, 0.14))
        self.on_button = hexc(strong(fg, mix(fg, bg, 0.14), 7.0))
        self.button_strong = hexc(mix(fg, bg, 0.22))
        self.on_button_strong = hexc(strong(fg, mix(fg, bg, 0.22), 7.0))
        # The permission card: a clear grey card, its border a step darker.
        self.card = hexc(mix(fg, bg, 0.065))
        self.card_border = hexc(mix(fg, bg, 0.13))
        # The input box, and the chips inside it a clear step darker.
        self.input_bg = hexc(mix(fg, bg, 0.08))
        self.input_button = hexc(mix(fg, bg, 0.16))
        self.on_input = hexc(strong(fg, mix(fg, bg, 0.16), 7.0))
        self.input_muted = hexc(strong(mix(fg, bg, 0.55), mix(fg, bg, 0.08), 4.6))
        # The send button: a round grey, its arrow in the page color.
        self.send = hexc(strong(mix(fg, bg, 0.45), bg, 3.0))
        self.on_send = hexc(bg)

        # The accent (#e5a35a): "claude", the agent's name, the solid button.
        orange = pal["orange"]
        self.accent = hexc(strong(orange, bg, 4.6))
        self.accent_fill = hexc(orange)
        self.on_accent = self.bg if contrast(bg, orange) >= 4.5 else hexc(
            max(((0, 0, 0), (255, 255, 255)), key=lambda c: contrast(c, orange)))

        # #6cb6ff: links, file names, context chips (#1e2a38, text #9ccfff).
        blue = pal["blue"]
        self.link = hexc(strong(blue, bg, 4.6))
        ctx = mix(blue, bg, 0.13)
        self.ctx_chip = hexc(ctx)
        self.on_ctx = hexc(strong(mix(blue, (255, 255, 255) if self.dark else (0, 0, 0), 0.75), ctx, 5.5))

        green, red = pal["green"], pal["red"]
        # A scheme's "greenish" is often a pure green its syntax never uses,
        # which shouts in a muted scheme: a third of the way to the text's
        # own color, it sits in the palette and still reads as green.
        green = mix(fg, green, 0.35)
        self.green = hexc(strong(green, bg, 4.6))
        self.red = hexc(strong(red, bg, 4.6))
        add, rem = mix(green, bg, 0.14), mix(red, bg, 0.14)
        self.add_bg, self.del_bg = hexc(add), hexc(rem)
        self.on_add = hexc(strong(green, add, 5.5))
        self.on_del = hexc(strong(red, rem, 5.5))

        # The permission card: #241e16 fill, #4a3a22 border, #e8c48f text.
        yellow = pal["yellow"]
        warn = mix(yellow, bg, 0.07)
        self.warn_bg = hexc(warn)
        self.warn_border = hexc(mix(yellow, bg, 0.28))
        self.on_warn = hexc(strong(yellow, warn, 5.0))

        # The switches (drawn.toggle): the scheme's blue, light, when on; grey off.
        self.toggle_on = hexc(mix(blue, bg, 0.75 if self.dark else 0.55))
        self.toggle_off = hexc(mix(fg, bg, 0.36 if self.dark else 0.20))
        self.knob = "#f2f2f2" if self.dark else "#ffffff"
        self.knob_edge = hexc(mix(fg, bg, 0.30))
