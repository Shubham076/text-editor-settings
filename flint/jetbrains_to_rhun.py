#!/usr/bin/env python3
"""
JetBrains to rhun theme converter.

Reads JetBrains UI themes (*.theme.json, which point at an editor scheme via
"editorScheme") or bare editor schemes (*.xml / *.icls) and writes rhun
.theme files (https://github.com/vshvedov/rhun, runtime/themes/*.theme).

    ./jetbrains_to_rhun.py                          convert every theme in the default source dir
    ./jetbrains_to_rhun.py --kind light             only light themes
    ./jetbrains_to_rhun.py path/to/foo.theme.json   convert specific files or directories
    ./jetbrains_to_rhun.py -o out/ ...              write somewhere other than ./themes

Colors missing from a scheme fall back along a chain of related JetBrains keys,
then to colors derived from bg/fg, so every rhun key is always written.
"""

import argparse
import colorsys
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_SRC = Path.home() / "IdeaProjects/Dark-Themes/src/main/resources/themes"
DEFAULT_OUT = HERE / "themes"

# flint's built-in theme ids that are not made here (runtime/themes/*.theme). Themes are keyed
# by file stem, so a converted theme with one of these ids gets a "-jb" suffix. (The other
# built-in themes are this converter's own output since 2026-12-30.)
RHUN_BUILTINS = {"flint-dark", "flint-light"}

# Changes in the gutter, tabs, explorer and diffs: one muted set per kind for every
# theme, not the scheme's success / warning / error that rhun would fall back to.
GIT_COLORS = {
    "light": {"git_added": "#838a52", "git_modified": "#988765", "git_deleted": "#9a6b6b"},
    "dark": {"git_added": "#a9cf90", "git_modified": "#dcbc7c", "git_deleted": "#e69a98"},
}
# On a dark theme the three are set to the theme: never brighter than its own text (a pale
# status color glowed among the file names of a theme with soft text), never under this
# contrast on the editor's ground.
GIT_CONTRAST = 4.5
# The selected row of a list on a dark theme: the theme's text has to read on it. The accent
# tint is thinned until the text has this contrast on the row (a pale accent at full tint
# gave a bright row with washed-out text on it: Blue Dolphin's was at 2.2).
ACTIVE_TEXT_CONTRAST = 3.2
# nor is the row itself more than this much lighter (CIE L*) than the ground around it: a
# pale accent on a saturated ground made a row that glared whatever the text on it
ACTIVE_LIFT = 18.0
# and the pointed-at row, a grey step toward the text, by the same rule a little stricter,
# and at least this much (L*) under the selected row, so it stays the quieter of the two
HOVER_TEXT_CONTRAST = 3.6
HOVER_UNDER_ACTIVE = 4.0
# a light theme's status colors, as text on the page (the set above sat near 3.3 on a
# soft page, faint for a file name)
LIGHT_GIT_CONTRAST = 4.0
# a light theme's warning color, as text on a panel (a note under a row, a count in the status
# bar): a scheme's warning yellow is drawn to underline code, and as words it sat near 1.9 on a
# light panel. It keeps the scheme's hue and is darkened to this, which turns a yellow ochre.
LIGHT_WARNING_CONTRAST = 3.5


# ---------------------------------------------------------------- color utils

def norm_hex(value):
    """IntelliJ writes colors without '#' and strips leading zeros ("ff" is #0000ff)."""
    if not value:
        return None
    value = value.strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{1,8}", value):
        return None
    if len(value) == 8:  # RRGGBBAA, drop alpha
        value = value[:6]
    return "#" + value.zfill(6).lower()


def to_rgb(hex_color):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t):
    """Blend a toward b by t (0..1)."""
    ra, rb = to_rgb(a), to_rgb(b)
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ra, rb))


def hsv(hex_color):
    return colorsys.rgb_to_hsv(*(c / 255 for c in to_rgb(hex_color)))


def chromatic(hex_color):
    _, sat, val = hsv(hex_color)
    return sat > 0.25 and val > 0.25


# JetBrains' stock console/error colors: schemes that never customised them still
# carry these, and pure #ff0000 / #0000ff look out of place in a themed terminal.
STOCK = {
    "#ff0000", "#008000", "#ffcc00", "#ffff00", "#0000ff", "#ff00ff", "#00b2b2",
    "#ff6b68", "#a8c023", "#d6bf55", "#5394ec", "#ae8abe", "#299999",
}

# WCAG contrast the dim text (muted) and the dividers are pushed to, on the panel.
MUTED_CONTRAST = 4.5
# (1.75: at 2.2 the panels' dividers and the cards' outlines were too strong on a light theme.
# That value was for a plain button's outline, Pull or Cancel, hard to see at 1.4 and faint at
# 1.6: a dialog's buttons have an edge of their own now, flint's theme_button_rule)
BORDER_CONTRAST = 1.75
# the same on a dark theme, where a lighter line on a dark ground reads at a lower ratio
DARK_BORDER_CONTRAST = 2.0
# A light theme's ground at its brightest: CIE lightness past LIGHT_BG_KNEE is squeezed to a
# fifth, so pure white lands at 96 (#f3f3f3) and an off-white a little under it. A white
# page glares behind code; the tint of the ground is kept.
LIGHT_BG_KNEE = 95.0
LIGHT_BG_SQUEEZE = 0.2
# Plain text on a light theme, in the editor and the interface alike (they are one color):
# several schemes write it in a grey at 3.4 to 4.2 on the page, faint for code and fainter
# still for file names in the sidebar. Its lightness is lowered to this, hue kept.
LIGHT_TEXT_CONTRAST = 4.5
# ANSI hues on a light terminal: JetBrains console colors are often pale pastels that hold
# up as a solid glyph (a check mark) but wash out in thin letters next to them.
ANSI_CONTRAST = 4.5

# Target hues (degrees) for picking ANSI colors out of the scheme's own palette.
HUES = {"red": 355, "yellow": 45, "green": 120, "cyan": 185, "blue": 220, "magenta": 295}


def nearest_hue(palette, target, max_dist=50):
    """Most frequent palette color whose hue is within max_dist of target."""
    best = None
    for color, count in palette.items():
        if not chromatic(color):
            continue
        dist = abs((hsv(color)[0] * 360 - target + 180) % 360 - 180)
        if dist <= max_dist:
            score = (dist // 15, -count)  # bucket hue distance, then prefer common colors
            if best is None or score < best[0]:
                best = (score, color)
    return best[1] if best else None


def luminance(hex_color):
    r, g, b = (c / 255 for c in to_rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    """WCAG contrast ratio between two colors."""
    def rel(c):
        ch = [x / 255 for x in to_rgb(c)]
        ch = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in ch]
        return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
    hi, lo = sorted((rel(a), rel(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def lightness(hex_color):
    """CIE L* (0 black, 100 white)."""
    ch = [x / 255 for x in to_rgb(hex_color)]
    ch = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in ch]
    y = 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
    return 116 * y ** (1 / 3) - 16 if y > 0.008856 else 903.3 * y


def soften_amount(bg):
    """How far toward black (0..1) a light ground goes to come under the brightness cap.
    Scaling toward black keeps the hue and the saturation."""
    top = lightness(bg)
    if top <= LIGHT_BG_KNEE:
        return 0.0
    target = LIGHT_BG_KNEE + (top - LIGHT_BG_KNEE) * LIGHT_BG_SQUEEZE
    t = 0.0
    while lightness(mix(bg, "#000000", t)) > target and t < 0.2:
        t += 0.002
    return t


def ensure_contrast(color, against, ratio):
    """Move color toward black (on light) or white (on dark) until it reaches ratio."""
    target = "#000000" if luminance(against) > 0.5 else "#ffffff"
    t = 0.0
    out = color
    while contrast(out, against) < ratio and t < 1:
        t += 0.02
        out = mix(color, target, t)
    return out


def darken_to_contrast(color, against, ratio):
    """Lower color's lightness, keeping its hue and saturation, until it reaches ratio
    on a light ground. Mixing toward black would also grey it, and a pale hue darkened
    that way turns muddy."""
    h, l, sat = colorsys.rgb_to_hls(*(c / 255 for c in to_rgb(color)))
    out = color
    while contrast(out, against) < ratio and l > 0:
        l = max(0.0, l - 0.01)
        out = "#" + "".join(f"{round(c * 255):02x}" for c in colorsys.hls_to_rgb(h, l, sat))
    return out


def named_color(colors, key):
    """A theme.json "colors" entry, following names that point at other entries."""
    seen = set()
    while key in colors and key not in seen:
        seen.add(key)
        key = colors[key]
    return norm_hex(key) if isinstance(key, str) and key.startswith("#") else None


# ------------------------------------------------------------- scheme parsing

class Scheme:
    """Flattened view of a JetBrains editor color scheme."""

    def __init__(self, path):
        root = ET.parse(path).getroot()
        self.name = root.get("name", path.stem)
        self.shade = 0.0    # share of black mixed into every color first() hands out
        self.colors = {}
        for opt in root.findall("./colors/option"):
            c = norm_hex(opt.get("value"))
            if c:
                self.colors[opt.get("name")] = c
        self.attrs = {}
        self.bases = {}
        for opt in root.findall("./attributes/option"):
            name = opt.get("name")
            if opt.get("baseAttributes"):
                self.bases[name] = opt.get("baseAttributes")
            vals = {}
            for v in opt.findall("./value/option"):
                c = norm_hex(v.get("value"))
                if c:
                    vals[v.get("name")] = c
            if vals:
                self.attrs[name] = vals

    def palette(self):
        """Foreground colors used by the scheme, with usage counts."""
        counts = {}
        for name, vals in self.attrs.items():
            if name.startswith("CONSOLE_"):
                continue
            c = vals.get("FOREGROUND")
            if c and c not in STOCK:
                counts[c] = counts.get(c, 0) + 1
        return counts

    def attr(self, name, field="FOREGROUND"):
        """Attribute field, following baseAttributes links."""
        seen = set()
        while name and name not in seen:
            seen.add(name)
            val = self.attrs.get(name, {}).get(field)
            if val:
                return val
            name = self.bases.get(name)
        return None

    def first(self, *keys, accept=None):
        """First defined color among keys. "NAME" is a <colors> option,
        "NAME.FIELD" an attribute field (FOREGROUND/BACKGROUND/EFFECT_COLOR...).
        accept, if given, filters candidates (e.g. to skip stock colors)."""
        for key in keys:
            val = None
            if key in self.colors:
                val = self.colors[key]
            elif "." in key:
                name, field = key.rsplit(".", 1)
                if field in ("FOREGROUND", "BACKGROUND", "EFFECT_COLOR", "ERROR_STRIPE_COLOR"):
                    val = self.attr(name, field)
            if val and (accept is None or accept(val)):
                return mix(val, "#000000", self.shade) if self.shade else val
        return None


# ------------------------------------------------------------------- mapping

FG = ".FOREGROUND"

SYNTAX = {
    "keyword":     ["DEFAULT_KEYWORD" + FG],
    "type":        ["DEFAULT_CLASS_NAME" + FG, "DEFAULT_CLASS_REFERENCE" + FG, "DEFAULT_INTERFACE_NAME" + FG],
    "function":    ["DEFAULT_FUNCTION_DECLARATION" + FG, "DEFAULT_FUNCTION_CALL" + FG, "DEFAULT_INSTANCE_METHOD" + FG],
    "string":      ["DEFAULT_STRING" + FG],
    "number":      ["DEFAULT_NUMBER" + FG],
    "comment":     ["DEFAULT_LINE_COMMENT" + FG, "DEFAULT_BLOCK_COMMENT" + FG, "DEFAULT_DOC_COMMENT" + FG],
    "constant":    ["DEFAULT_CONSTANT" + FG, "DEFAULT_STATIC_FIELD" + FG, "DEFAULT_NUMBER" + FG],
    "operator":    ["DEFAULT_OPERATION_SIGN" + FG],
    # braces/parens/brackets only: when unset JetBrains draws them in the text color,
    # and a scheme's dot/comma color would otherwise leak onto every bracket
    "punctuation": ["DEFAULT_BRACES" + FG, "DEFAULT_PARENTHS" + FG, "DEFAULT_BRACKETS" + FG],
    "preproc":     ["DEFAULT_PREPROCESSOR_DIRECTIVE" + FG, "DEFAULT_METADATA" + FG],
    # rhun's builtin is globals like require/Object/print, which JetBrains paints as
    # function calls; DEFAULT_PREDEFINED_SYMBOL is for true/self and reads wrong here
    "builtin":     ["DEFAULT_FUNCTION_CALL" + FG, "DEFAULT_FUNCTION_DECLARATION" + FG],
    # names that are none of the above: unset, rhun draws them in the text color, and a scheme
    # that gives identifiers a shade of their own loses it
    "variable":    ["DEFAULT_LOCAL_VARIABLE" + FG, "DEFAULT_IDENTIFIER" + FG],
    "attribute":   ["DEFAULT_ATTRIBUTE" + FG, "DEFAULT_METADATA" + FG, "DEFAULT_INSTANCE_FIELD" + FG],
    # only a hue of the scheme's own (build_theme): JetBrains' stock tag is a near-black grey,
    # and a scheme without one would leave tags in the text color
    "tag":         ["DEFAULT_TAG" + FG, "HTML_TAG_NAME" + FG, "XML_TAG_NAME" + FG],
    "heading":     ["MARKDOWN_HEADER_LEVEL_1" + FG, "MARKDOWN_HEADER_LEVEL_2" + FG, "DEFAULT_KEYWORD" + FG],
    "escape":      ["DEFAULT_VALID_STRING_ESCAPE" + FG, "DEFAULT_STRING" + FG],
    "link":        ["HYPERLINK_ATTRIBUTES" + FG, "DEFAULT_FUNCTION_DECLARATION" + FG],
}

# Colors rhun derives well enough on its own, written only where the scheme has one: its indent
# guides, the caret row's line number, search matches, the word under the caret (read and written),
# and inlay hints' text and pill.
OPTIONAL_UI = {
    "guide":              ["INDENT_GUIDE"],
    "line_number_active": ["LINE_NUMBER_ON_CARET_ROW_COLOR"],
    "match":              ["TEXT_SEARCH_RESULT_ATTRIBUTES.BACKGROUND", "SEARCH_RESULT_ATTRIBUTES.BACKGROUND"],
    "highlight":          ["IDENTIFIER_UNDER_CARET_ATTRIBUTES.BACKGROUND"],
    "highlight_write":    ["WRITE_IDENTIFIER_UNDER_CARET_ATTRIBUTES.BACKGROUND"],
    "inlay":              ["INLINE_PARAMETER_HINT.FOREGROUND", "INLAY_DEFAULT.FOREGROUND"],
    "inlay_bg":           ["INLINE_PARAMETER_HINT.BACKGROUND", "INLAY_DEFAULT.BACKGROUND"],
}

# rhun terminal key -> JetBrains console attribute(s)
TERMINAL = {
    "black":          ["CONSOLE_BLACK_OUTPUT" + FG],
    "red":            ["CONSOLE_RED_OUTPUT" + FG],
    "green":          ["CONSOLE_GREEN_OUTPUT" + FG],
    "yellow":         ["CONSOLE_YELLOW_OUTPUT" + FG],
    "blue":           ["CONSOLE_BLUE_OUTPUT" + FG],
    "magenta":        ["CONSOLE_MAGENTA_OUTPUT" + FG],
    "cyan":           ["CONSOLE_CYAN_OUTPUT" + FG],
    "white":          ["CONSOLE_GRAY_OUTPUT" + FG],
    "bright_black":   ["CONSOLE_DARKGRAY_OUTPUT" + FG],
    "bright_red":     ["CONSOLE_RED_BRIGHT_OUTPUT" + FG, "CONSOLE_RED_OUTPUT" + FG],
    "bright_green":   ["CONSOLE_GREEN_BRIGHT_OUTPUT" + FG, "CONSOLE_GREEN_OUTPUT" + FG],
    "bright_yellow":  ["CONSOLE_YELLOW_BRIGHT_OUTPUT" + FG, "CONSOLE_YELLOW_OUTPUT" + FG],
    "bright_blue":    ["CONSOLE_BLUE_BRIGHT_OUTPUT" + FG, "CONSOLE_BLUE_OUTPUT" + FG],
    "bright_magenta": ["CONSOLE_MAGENTA_BRIGHT_OUTPUT" + FG, "CONSOLE_MAGENTA_OUTPUT" + FG],
    "bright_cyan":    ["CONSOLE_CYAN_BRIGHT_OUTPUT" + FG, "CONSOLE_CYAN_OUTPUT" + FG],
    "bright_white":   ["CONSOLE_WHITE_OUTPUT" + FG, "CONSOLE_GRAY_OUTPUT" + FG],
}


def build_theme(scheme, name, kind, ui_colors):
    s = scheme
    bg = s.first("TEXT.BACKGROUND", "CONSOLE_BACKGROUND_KEY", "GUTTER_BACKGROUND") \
        or norm_hex(ui_colors.get("background")) or ("#ffffff" if kind == "light" else "#1e1e1e")
    fg = s.first("TEXT.FOREGROUND", "CONSOLE_NORMAL_OUTPUT.FOREGROUND") \
        or norm_hex(ui_colors.get("foreground")) or ("#000000" if kind == "light" else "#d4d4d4")
    if kind is None:
        kind = "light" if luminance(bg) > 0.5 else "dark"

    # a near-white page is dimmed a little, and every other color of the scheme with it by
    # the same share: the caret row and the selection stand off the page as they did, and
    # the text keeps its contrast on it
    if kind == "light":
        s.shade = soften_amount(bg)
    shaded = lambda c: mix(c, "#000000", s.shade) if c and s.shade else c
    bg = shaded(bg)
    fg = s.first("TEXT.FOREGROUND", "CONSOLE_NORMAL_OUTPUT.FOREGROUND") or shaded(fg)

    plain = lambda c: darken_to_contrast(c, bg, LIGHT_TEXT_CONTRAST) if kind == "light" else c
    fg = plain(fg)
    syntax = {"text": fg, **{k: s.first(*keys) or fg for k, keys in SYNTAX.items()}}
    # the greys code is written in beside the text: names, brackets and operators
    for k in ("variable", "punctuation", "operator"):
        if not chromatic(syntax[k]):
            syntax[k] = plain(syntax[k])
    # tags (and what language servers mark as XML, like ty's "<module 'sys'>" hover) read as
    # names of things: a colored tag of the scheme's, else its type color, else its keyword's
    syntax["tag"] = s.first(*SYNTAX["tag"], accept=lambda c: chromatic(c) and c != fg) \
        or next((syntax[k] for k in ("type", "keyword") if syntax[k] != fg), fg)

    palette = s.palette()
    themed = lambda c: c not in STOCK and chromatic(c)

    # ANSI hues: the scheme's console colors unless stock, else the closest hue the scheme
    # itself uses, else a muted default. One that is far more vivid than the code beside it
    # (saturation 0.8 and up: JetBrains' own console reds and greens, kept by many schemes
    # whatever their palette) gives way to the color of that hue code is written in
    # ([syntax]), where there is a calmer one: a terminal, a notebook's traceback or a
    # test's result then reads as the theme's.
    hue_default = {"red": "#d20f39", "yellow": "#df8e1d", "green": "#40a02b",
                   "cyan": "#179299", "blue": "#1e66f5", "magenta": "#8839ef"}
    ansi = {k: s.first(*TERMINAL[k], accept=themed) or nearest_hue(palette, h) or hue_default[k]
            for k, h in HUES.items()}
    vivid = dict(ansi)      # what errors and warnings fall back to: those are meant to stand out
    code = {}
    for c in syntax.values():
        code[c] = code.get(c, 0) + 1
    calm = set()
    for k in ("red", "green", "cyan", "blue"):      # (a dark yellow is saturated by nature)
        own = nearest_hue(code, HUES[k], 35)
        if own and own not in ansi.values() and hsv(ansi[k])[1] >= 0.8 and hsv(own)[1] < hsv(ansi[k])[1]:
            ansi[k] = own
            calm.add(k)

    near = lambda target: lambda c: themed(c) and nearest_hue({c: 1}, target) is not None
    error = s.first("ERRORS_ATTRIBUTES.EFFECT_COLOR", "WRONG_REFERENCES_ATTRIBUTES.FOREGROUND",
                    accept=near(HUES["red"])) or vivid["red"]
    warning = s.first("WARNING_ATTRIBUTES.EFFECT_COLOR", accept=near(HUES["yellow"])) or vivid["yellow"]
    success = ansi["green"]

    line_highlight = s.first("CARET_ROW_COLOR") or mix(bg, fg, 0.05)
    # buttons, toggles and links: the scheme's function color (not theme.json's button color,
    # which was tried and reads worse here)
    accent = syntax["function"] if syntax["function"] != fg else syntax["keyword"]
    # sidebar, tabs, status bar and settings cards: on a light theme a small step off the
    # editor bg toward the text, so the window reads as one surface (a bigger step turns the
    # panels grey); on a dark theme the editor's own ground, the divider alone between them
    # (a step lighter made the sidebar look lit beside the code, and a step darker was not
    # wanted either).
    panel = mix(bg, fg, 0.035) if kind == "light" else bg
    # what rows and code blocks step up from: the panel on a light theme, and on a dark one
    # a step above the editor, so a pointed-at row or a code block stands off the ground
    lift = panel if kind == "light" else mix(bg, fg, 0.07)
    # The interface is written in the scheme's text color, the one code is in: theme.json's
    # own foreground (what JetBrains draws its tree and tabs in) is often another color
    # altogether, near-black beside grey code on a light theme or a cool grey beside cream
    # code on a dark one, and the sidebar then reads as a different theme from the editor.
    # (Nor is it darkened for contrast: the tree and tabs would look heavier than the code.)
    ui_fg = fg
    # a dark theme's selected row: the lift tinted with the accent, less of it where the
    # text would not read on the row
    tint = 0.32
    active = mix(lift, accent, tint)
    while kind == "dark" and tint > 0.1 and (contrast(ui_fg, active) < ACTIVE_TEXT_CONTRAST
                                            or lightness(active) - lightness(bg) > ACTIVE_LIFT):
        tint -= 0.02
        active = mix(lift, accent, tint)
    step = 0.16
    hover = mix(lift, fg, step)
    while kind == "dark" and step > 0.04 and (contrast(ui_fg, hover) < HOVER_TEXT_CONTRAST
                                            or lightness(hover) > lightness(active) - HOVER_UNDER_ACTIVE):
        step -= 0.02
        hover = mix(lift, fg, step)
    git = dict(GIT_COLORS[kind])
    if kind == "light":
        git = {k: darken_to_contrast(c, bg, LIGHT_GIT_CONTRAST) for k, c in git.items()}
    else:
        for k, c in git.items():
            t = 0.0
            while contrast(c, bg) > contrast(ui_fg, bg) and t < 0.5:
                t += 0.02
                c = mix(git[k], bg, t)
            git[k] = ensure_contrast(c, bg, GIT_CONTRAST)
    ui = {
        "bg": bg,
        "fg": ui_fg,
        "panel_fg": ui_fg,
        "accent": accent,
        "panel": panel,
        # rhun derives hover (tree rows, tabs) as panel + 6% fg and active (selected row)
        # as panel + 17% accent. On a light theme both are neutral shades of the panel,
        # hover a light one and active a clear step past it: an accent tint under the
        # selected row is one more hue in the sidebar. Dark themes keep the tint.
        # (hover and active are also the pointed-at and selected rows of a list in a popup,
        # so on a light theme they step with the popup's ground, below, to stay apart from it)
        "hover": mix(lift, fg, 0.13) if kind == "light" else hover,
        "active": mix(lift, fg, 0.26) if kind == "light" else active,
        # Markdown previews: the ground under code spans, code blocks and a table's
        # heading. Much lighter than hover, but still a step off the panel, since a
        # preview can sit on the editor's bg or on a panel.
        "code_bg": mix(lift, fg, 0.055 if kind == "light" else 0.07),
        # agents panel: no user_prompt_bg or agent_input_bg, so your message's bubble and
        # the message box take rhun's own grey step off the editor's ground.
        # rhun draws dividers, button outlines and the off toggle track with border;
        # JetBrains' indent-guide color is meant to be faint, so lift it off the panel
        # (editor indent guides use rhun's separate guide color and stay unchanged)
        # The indent guide is often a hue of its own (a cool grey on a warm dark palette,
        # olive or teal on a neutral light one), so borders are the panel tinted toward the
        # theme's own text, checked against both bg and panel so outlines on the editor
        # area, like the settings buttons, show as well as the dividers.
        "border": ensure_contrast(mix(panel, fg, 0.14), panel, BORDER_CONTRAST)
                  if kind == "light" else ensure_contrast(ensure_contrast(mix(panel, fg, 0.14), bg, DARK_BORDER_CONTRAST),
                                                          panel, DARK_BORDER_CONTRAST),
        # hover card, menus and notifications: rhun's default goes lighter than bg on
        # light themes (white on a white theme), so set it like panel, a step from the
        # editor toward the text, darker on light themes and lighter on dark ones
        # (on a light theme a tenth of the way: at 6% a hover card over code was hard to
        # tell from the page; no further, or it meets hover, a list's pointed-at row)
        "popup": mix(bg, fg, 0.10 if kind == "light" else 41 / 256),
        "selection": s.first("SELECTION_BACKGROUND") or mix(bg, fg, 0.18),
        "line_highlight": line_highlight,
        # rhun derives muted (inactive tabs, sidebar headers) as fg 43% toward bg,
        # which is too faint on light themes whose fg is already soft
        # (the floor never asks for more than the text itself has, or muted ends up darker)
        "muted": ensure_contrast(mix(ui_fg, bg, 0.25 if kind == "light" else 0.3), panel,
                                 min(MUTED_CONTRAST, contrast(ui_fg, panel) * 0.8)),
        "line_number": s.first("LINE_NUMBERS_COLOR") or syntax["comment"],
        "cursor": s.first("CARET_COLOR") or fg,
        # text and knob on accent (buttons, the on toggle). rhun picks near-black or
        # white; on dark themes the theme's own panel reads softer when it's legible.
        **({"accent_fg": panel} if kind == "dark" and contrast(accent, panel) >= 4.5 else {}),
        "error": error,
        "warning": darken_to_contrast(warning, panel, LIGHT_WARNING_CONTRAST) if kind == "light" else warning,
        "success": success,
        **git,
        # (a search match has to show: a scheme that marks matches with an outline gives a
        # ground too close to the editor's, and rhun's own derived color is used instead)
        **{k: v for k, v in ((k, s.first(*keys)) for k, keys in OPTIONAL_UI.items())
           if v and (k != "match" or contrast(v, bg) >= 1.2)},
    }
    # the ground under the matched bracket pair: the scheme's own where it has one that shows
    # on the editor, else the editor's ground tinted with the accent
    brace = s.first("MATCHED_BRACE_ATTRIBUTES.BACKGROUND")
    ui["bracket_match"] = brace if brace and contrast(brace, bg) >= 1.15 else mix(bg, ui["accent"], 0.28)

    dim = lambda c: mix(c, bg, 0.15)
    terminal = {
        "black": s.first(*TERMINAL["black"], accept=lambda c: c != "#000000")
                 or (bg if kind == "light" else mix(bg, fg, 0.1)),
        **{k: ansi[k] for k in ("red", "green", "yellow", "blue", "magenta", "cyan")},
        "white": s.first(*TERMINAL["white"]) or (fg if kind == "light" else dim(fg)),
        "bright_black": s.first(*TERMINAL["bright_black"]) or syntax["comment"],
    }
    for k in ("red", "green", "yellow", "blue", "magenta", "cyan"):
        terminal["bright_" + k] = ansi[k] if k in calm else (
            s.first(*TERMINAL["bright_" + k][:1], accept=themed) or ansi[k])
    if kind == "light":
        for k in ("red", "green", "yellow", "blue", "magenta", "cyan"):
            for key in (k, "bright_" + k):
                terminal[key] = darken_to_contrast(terminal[key], bg, ANSI_CONTRAST)
    # bright black is what a terminal's dim notes are written in (flint's console says "Running
    # without debugging" in it, a shell its hints): where the scheme's grey reads fainter than the
    # interface's own dim text, it is that dim text
    if contrast(terminal["bright_black"], bg) < contrast(ui["muted"], bg):
        terminal["bright_black"] = ui["muted"]
    terminal["bright_white"] = s.first("CONSOLE_WHITE_OUTPUT.FOREGROUND",
                                       accept=lambda c: c != "#ffffff" or kind == "dark") or fg

    terminal = {k: terminal[k] for k in TERMINAL}
    return name, kind, ui, syntax, terminal


def render(name, kind, ui, syntax, terminal):
    def block(d):
        width = max(len(k) for k in d) + 1
        return "\n".join(f"{k.ljust(width)}= {v}" for k, v in d.items())

    return (f"name = {name}\nkind = {kind}\n\n{block(ui)}\n\n"
            f"[syntax]\n{block(syntax)}\n\n[terminal]\n{block(terminal)}\n")


# ---------------------------------------------------------------- discovery

def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def load_source(path):
    """Return (scheme_path, name, kind or None, ui_colors) or None to skip."""
    if path.name.endswith(".theme.json"):
        data = json.loads(path.read_text())
        ref = data.get("editorScheme", "")
        scheme_path = path.parent / Path(ref).name
        if not ref or not scheme_path.is_file():
            print(f"skip {path.name}: editor scheme {ref!r} not found", file=sys.stderr)
            return None
        kind = "dark" if data.get("dark") else "light"
        return scheme_path, data.get("name") or path.stem, kind, data.get("colors", {})
    if path.suffix in (".xml", ".icls"):
        return path, None, None, {}
    return None


def collect(inputs):
    """Directories contribute their *.theme.json (name + dark flag); bare
    .xml/.icls schemes are converted only when passed explicitly."""
    files = []
    for p in inputs:
        if p.is_dir():
            files += sorted(p.glob("*.theme.json"))
        else:
            files.append(p)
    sources, claimed = [], set()
    for f in files:
        if f.name.endswith(".theme.json"):
            src = load_source(f)
            if src:
                sources.append(src)
                claimed.add(src[0].resolve())
    for f in files:
        if not f.name.endswith(".theme.json") and f.resolve() not in claimed:
            src = load_source(f)
            if src:
                sources.append(src)
    return sources


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="*", type=Path, default=[DEFAULT_SRC],
                    help=f"theme.json / xml / icls files or directories (default: {DEFAULT_SRC})")
    ap.add_argument("-o", "--out", type=Path, default=DEFAULT_OUT, help="output directory")
    ap.add_argument("--kind", choices=["light", "dark", "all"], default="all", help="which themes to convert")
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    written = 0
    for scheme_path, name, kind, ui_colors in collect(args.inputs):
        try:
            scheme = Scheme(scheme_path)
        except ET.ParseError as e:
            print(f"skip {scheme_path.name}: {e}", file=sys.stderr)
            continue
        name, kind, *rest = build_theme(scheme, name or scheme.name, kind, ui_colors)
        if args.kind != "all" and kind != args.kind:
            continue
        theme_id = slug(name)
        if theme_id in RHUN_BUILTINS:
            theme_id, name = theme_id + "-jb", name + " JB"
        out = args.out / f"{theme_id}.theme"
        out.write_text(render(name, kind, *rest))
        print(f"{scheme_path.name:32} -> {out.name}")
        written += 1
    print(f"{written} theme(s) written to {args.out}")


if __name__ == "__main__":
    main()
