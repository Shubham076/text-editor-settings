"""GitHub-style look for the preview, drawn with inline styles.

The preview follows GitHub's Markdown styling (as markdownviewer.pages.dev
shows it): sans-serif text, ruled h1/h2, bordered code boxes with a toolbar,
quote bars, GitHub alerts, task checkboxes, striped tables. Its neutral colours
are mixed from the colour scheme at GitHub's ratios, so the page sits on the
editor's own background; the accents (links, alerts, checkboxes) are GitHub's
own light or dark ones, picked by the scheme's background, except blue,
which is the scheme's own.

Sublime applies few stylesheet rules to an mdpopups phantom, so everything
here rides on `style=""` attributes of the HTML that mdpopups made.
"""

import html
import re

# What mdpopups converts with: GitHub Flavored Markdown, near enough. nl2br is
# left out, as GitHub does not break lines in documents.
MARKDOWN_EXTENSIONS_FRONTMATTER = """---
allow_code_wrap: true
markdown_extensions:
  - markdown.extensions.abbr
  - markdown.extensions.admonition
  - markdown.extensions.attr_list
  - markdown.extensions.def_list
  - markdown.extensions.footnotes
  - markdown.extensions.md_in_html
  - markdown.extensions.sane_lists
  - pymdownx.betterem
  - pymdownx.caret
  - pymdownx.keys
  - pymdownx.magiclink
  - pymdownx.mark
  - pymdownx.tasklist
  - pymdownx.tilde
---
"""

# GitHub's accents: (light, dark)
_ACCENTS = {
    "link": ("#0969da", "#4493f8"),
    "note": ("#0969da", "#4493f8"),
    "tip": ("#1a7f37", "#3fb950"),
    "important": ("#8250df", "#ab7df8"),
    "warning": ("#9a6700", "#d29922"),
    "caution": ("#cf222e", "#f85149"),
    "mark": ("#fff8c5", "#bb8009"),
}

ALERT_TITLES = {
    "note": "Note", "tip": "Tip", "important": "Important",
    "warning": "Warning", "caution": "Caution",
}

# admonition types (Python-Markdown `!!! type`) as GitHub alert kinds
_ADMONITION_KINDS = {
    "note": "note", "info": "note", "abstract": "note", "summary": "note", "tldr": "note",
    "tip": "tip", "hint": "tip", "success": "tip", "check": "tip", "done": "tip",
    "important": "important", "question": "important", "help": "important", "faq": "important",
    "example": "important", "quote": "important", "cite": "important",
    "warning": "warning", "attention": "warning",
    "caution": "caution", "danger": "caution", "error": "caution", "failure": "caution",
    "fail": "caution", "missing": "caution", "bug": "caution",
}


def _rgb(color, fallback):
    try:
        return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
    except (TypeError, ValueError, IndexError):
        return fallback


def _hex(rgb):
    return "#" + "".join("{:02x}".format(max(0, min(255, int(round(c))))) for c in rgb)


def mix(base, other, amount):
    """`base` with `amount` (0..1) of `other` blended in; colours as #rrggbb."""
    b, o = _rgb(base, (255, 255, 255)), _rgb(other, (0, 0, 0))
    return _hex(b[i] + (o[i] - b[i]) * amount for i in range(3))


def _luminance(color):
    r, g, b = _rgb(color, (255, 255, 255))
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def palette(background, foreground, font_px=16.0, blue=None):
    """The preview's colours and sizes for a scheme's background and foreground.

    `blue`, the scheme's own blue, takes the place of GitHub's for links,
    notes and checkboxes.
    """

    bg = _hex(_rgb(background, (255, 255, 255)))
    fg = _hex(_rgb(foreground, (36, 41, 46)))
    dark = _luminance(bg) < 0.5
    side = 1 if dark else 0
    pal = {name: pair[side] for name, pair in _ACCENTS.items()}
    if blue and _rgb(blue, None):
        pal["link"] = pal["note"] = _hex(_rgb(blue, None))
    # GitHub's headings are its text colour; schemes often keep text soft, so
    # headings are drawn a little stronger than the body.
    contrast = "#ffffff" if dark else "#000000"
    pal.update({
        "dark": dark,
        "font_px": float(font_px),
        "bg": bg,
        "fg": fg,
        "heading": mix(fg, contrast, 0.28),
        "muted": mix(fg, bg, 0.38),
        "border": mix(bg, fg, 0.16),
        "border_muted": mix(bg, fg, 0.10),
        "subtle": mix(bg, fg, 0.035 if not dark else 0.05),
        "chip": mix(bg, fg, 0.085 if not dark else 0.11),
        "toolbar": mix(bg, fg, 0.055 if not dark else 0.075),
    })
    if dark:
        pal["mark"] = mix(bg, pal["mark"], 0.3)
    return pal


# ---------------------------------------------------------------- inline styles

def page_style(pal):
    # font-family last: a quoted or unknown face drops what follows it
    return ("color: {fg}; font-size: 1rem; line-height: 1.5; "
            "padding: 0.4rem 1.6rem 3rem 1.6rem; font-family: system;").format(**pal)


def inline_code_style(pal):
    # a smaller line-height than the text's keeps chips on wrapped lines apart
    return ("background-color: {chip}; color: {fg}; border-width: 0; border-radius: 6px; "
            "padding: 0 0.35em; font-size: 0.86em; line-height: 1.15;").format(**pal)


_HEADINGS = {
    "h1": "font-size: 2em; padding-bottom: 0.3em; border-bottom: 1px solid {border_muted};",
    "h2": "font-size: 1.5em; padding-bottom: 0.3em; border-bottom: 1px solid {border_muted};",
    "h3": "font-size: 1.25em;",
    "h4": "font-size: 1em;",
    "h5": "font-size: 0.875em;",
    "h6": "font-size: 0.85em; color: {muted};",
}


def _heading_style(tag, pal, first):
    margin = "0 0 16px 0" if first else "24px 0 16px 0"
    return ("font-weight: bold; line-height: 1.25; color: {heading}; margin: " + margin + "; "
            + _HEADINGS[tag]).format(**pal)


def code_box_html(pal, language, copy_link, code_html):
    """A fenced block: a toolbar row (language left, copy button right) over the code.

    minihtml has no floats, so the language label is an inline-block as wide
    as the row less the button; `pal["content_px"]` is the page's inner width.
    """
    label_px = max(40, int(pal.get("content_px", 600) - 2 - 2 * 14 - pal["font_px"] * 1.1 - 14))
    label = html.escape(language) if language else "&nbsp;"
    return (
        '<div class="markdown-preview-overlay-code" style="border: 1px solid {border}; '
        'border-radius: 6px; margin: 0 0 16px 0; background-color: {subtle};">'
        '<div style="background-color: {toolbar}; border-bottom: 1px solid {border}; '
        'border-radius: 6px 6px 0 0; padding: 0.3rem 14px 0.2rem 14px;">'
        '<span style="display: inline-block; width: {label_px}px; color: {muted}; '
        'font-size: 0.8em; font-family: system;">{label}</span>{copy}</div>'
        '<div style="padding: 0.75rem 16px 0.85rem 16px; line-height: 1.45; font-size: 0.9em;">{code}</div>'
        '</div>'
    ).format(label_px=label_px, label=label, copy=copy_link, code=code_html, **pal)


def frontmatter_html(meta, pal):
    """Front matter as the reference viewer shows it: a key/value table, lists as chips."""

    if not isinstance(meta, dict) or not meta:
        return ""
    key_px = int(pal["font_px"] * 0.56 * max(4, max(len(str(k)) for k in meta)) + 4)
    value_px = max(120, int(pal.get("content_px", 600) - key_px - 4 * 13 - 4))
    rows = []
    for index, (key, value) in enumerate(meta.items()):
        if isinstance(value, (list, tuple)):
            body = " ".join(
                '<span style="color: {link}; background-color: {chip}; border-radius: 10px; '
                'padding: 0 0.6em; font-size: 0.8em;">{t}</span>'.format(t=html.escape(str(v)), **pal)
                for v in value)
        elif isinstance(value, dict):
            body = html.escape(", ".join("{}: {}".format(k, v) for k, v in value.items()))
        else:
            body = html.escape("" if value is None else str(value))
        top = "" if index == 0 else "border-top: 1px solid {border};".format(**pal)
        rows.append(
            '<div style="{top}">'
            '<span style="display: inline-block; width: {kw}px; padding: 0 13px; font-weight: bold; '
            'text-align: right;">{k}</span>'
            '<span style="display: inline-block; width: {vw}px; padding: 0 13px; '
            'border-left: 1px solid {border};">{v}</span></div>'.format(
                top=top, kw=key_px, vw=value_px, k=_padded(html.escape(str(key))), v=_padded(body or "&nbsp;"),
                **pal))
    return ('<div style="border: 1px solid {border}; border-radius: 6px; margin: 0 0 16px 0; '
            'font-size: 0.9em;">'.format(**pal) + "".join(rows) + "</div>")


_SPACER = '<span style="font-size: 0.3em;">&nbsp;</span>'


def _padded(cell):
    # minihtml leaves out an inline-block's vertical padding: thin lines
    # above and below stand in for it
    return _SPACER + '<br>' + cell + '<br>' + _SPACER


# ------------------------------------------------------------- list indentation

_LIST_MARKER_RE = re.compile(r'^( *)([-*+]|\d{1,9}[.)])( +|$)')
_FENCE_RE = re.compile(r'^ *(`{3,}|~{3,})')


def normalize_list_indents(text):
    """Re-indent nested lists to four spaces a level, as Python-Markdown wants them.

    GitHub nests a list under an item when it is indented to the item's text
    (two spaces for `- `); Python-Markdown wants four. Item lines and the
    lines that continue an item (fences included) are moved to 4 * depth.
    """
    lines = text.split('\n')
    out = []
    stack = []          # (source indent, output indent, source content column)
    fence = None        # (marker, shift) while inside a fenced block
    previous_blank = False
    for line in lines:
        if fence is not None:
            marker, shift = fence
            stripped = line.lstrip(' ')
            if stripped.startswith(marker[0] * len(marker)) and not stripped.strip(marker[0]).strip():
                fence = None
            out.append(_shift(line, shift))
            continue

        if not line.strip():
            out.append(line)
            previous_blank = True
            continue

        indent = len(line) - len(line.lstrip(' '))
        match = _LIST_MARKER_RE.match(line)
        if match and (indent < 4 or stack):
            while stack and indent < stack[-1][0] and indent < stack[-1][2]:
                stack.pop()
            if stack and indent >= stack[-1][2]:
                new = stack[-1][1] + 4
            elif stack:
                new = stack[-1][1]
                stack.pop()
            else:
                new = 0
            content = match.end(2) + max(1, len(match.group(3)))
            stack.append((indent, new, content))
            out.append(' ' * new + line[indent:])
            shift = new - indent
        elif stack and (indent > 0 or not previous_blank):
            # a continuation of the deepest item it is indented under
            owner = next((s for s in reversed(stack) if indent >= s[2]), stack[0])
            shift = owner[1] + 4 - owner[2] if indent >= owner[2] else 0
            out.append(_shift(line, shift))
        else:
            stack = []
            shift = 0
            out.append(line)

        fence_match = _FENCE_RE.match(line)
        if fence_match:
            fence = (fence_match.group(1), shift)
        previous_blank = False
    return '\n'.join(out)


_QUOTE_RE = re.compile(r'^ {0,3}>')


def split_blockquotes(text):
    """Keep quotes that a blank line parts as separate quotes, as GitHub does.

    Python-Markdown joins them into one, which would run GitHub alerts
    together. An empty HTML comment between them ends the first.
    """
    lines = text.split('\n')
    out = []
    fence = None
    for index, line in enumerate(lines):
        fence_match = _FENCE_RE.match(line)
        if fence is None and fence_match and not _QUOTE_RE.match(line):
            fence = fence_match.group(1)
        elif fence is not None and line.strip().startswith(fence[0] * len(fence)) \
                and not line.strip().strip(fence[0]):
            fence = None
        out.append(line)
        if fence is None and not line.strip() and index + 1 < len(lines) \
                and _QUOTE_RE.match(lines[index + 1]):
            previous = next((l for l in reversed(out[:-1]) if l.strip()), '')
            if _QUOTE_RE.match(previous):
                out.extend(['<!-- -->', ''])
    return '\n'.join(out)


def _shift(line, shift):
    if shift >= 0:
        return ' ' * shift + line
    indent = len(line) - len(line.lstrip(' '))
    return line[min(indent, -shift):]


# ----------------------------------------------------------- HTML post-processing

_TAG_RE = re.compile(r'<(/?)([a-zA-Z][a-zA-Z0-9]*)((?:[^>"\']|"[^"]*"|\'[^\']*\')*)>')
_CLASS_RE = re.compile(r'class="([^"]*)"')
_ALERT_RE = re.compile(
    r'<blockquote>\s*<p>\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\][ \t]*(?:\n|<br\s*/?>)?\s*', re.I)
_PROTECTED_RE = re.compile(
    r'^<div class="(?:markdown-preview-overlay-code|markdown-preview-overlay-table)".*$', re.M)
_DEL_RE = re.compile(r'<del>(.*?)</del>', re.S)
_CHECKBOX_RE = re.compile(r'<input type="checkbox"[^>]*?(checked)?[^>]*>')
_STRIKE = '\u0336'
_VOID = {'br', 'img', 'hr', 'input', 'meta', 'link', 'wbr', 'col', 'source'}


def _strike(fragment):
    """Strike text through with a combining overlay: minihtml has no line-through."""
    parts = re.split(r'(<[^>]*>|&[#a-zA-Z0-9]+;)', fragment)
    for i, part in enumerate(parts):
        if part.startswith('<'):
            continue
        if part.startswith('&') and part.endswith(';'):
            parts[i] = part + _STRIKE
        else:
            parts[i] = ''.join(c + _STRIKE if not c.isspace() else c for c in part)
    return ''.join(parts)


def style_html(text, pal, checkbox_uri=None, alert_icon_uri=None, first=True):
    """Put GitHub's look on the HTML mdpopups made, element by element.

    `checkbox_uri(checked)` and `alert_icon_uri(kind)` give image data URIs;
    without them, glyphs stand in.
    """
    protected = []

    def protect(match):
        protected.append(match.group(0))
        return '\x00{}\x00'.format(len(protected) - 1)

    text = _PROTECTED_RE.sub(protect, text)
    # minihtml drops everything after an HTML comment
    text = re.sub(r'<!--.*?-->', '', text, flags=re.S)
    text = _DEL_RE.sub(lambda m: _strike(m.group(1)), text)
    text = _ALERT_RE.sub(lambda m: '<blockquote data-alert="{}"><p>'.format(m.group(1).lower()), text)

    def checkbox(match):
        checked = bool(match.group(1)) or ' checked' in match.group(0)
        if checkbox_uri:
            return '<img style="width: 0.95em; height: 0.95em;" src="{}">&nbsp;'.format(checkbox_uri(checked))
        return '<span style="color: {}">{}</span>&nbsp;'.format(
            pal["link"] if checked else pal["muted"], "☑" if checked else "☐")

    text = _CHECKBOX_RE.sub(checkbox, text)

    out = []
    stack = []          # (tag, kind) of open elements we rewrote, to close them alike
    ol_counters = []
    list_depth = 0
    first_block = [first]
    pos = 0

    def block_margin():
        if first_block[0]:
            first_block[0] = False
        return "0 0 16px 0"

    def alert_title(kind):
        color = pal[kind]
        icon = ('<img style="width: 1em; height: 1em;" src="{}">&nbsp;'.format(alert_icon_uri(kind))
                if alert_icon_uri else "")
        return ('<div style="color: {c}; font-weight: bold; margin: 0 0 4px 0; line-height: 1.5;">'
                '{i}{t}</div>').format(c=color, i=icon, t=ALERT_TITLES[kind])

    for match in _TAG_RE.finditer(text):
        out.append(text[pos:match.start()])
        pos = match.end()
        closing, tag, attrs = match.group(1), match.group(2).lower(), match.group(3)
        cls = _CLASS_RE.search(attrs)
        cls = cls.group(1).split() if cls else []

        if closing:
            # find the matching open element we tracked
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == tag:
                    _, kind, close = stack.pop(i)
                    if kind == "ol":
                        ol_counters.pop()
                    if kind in ("ul", "ol", "tasks"):
                        list_depth -= 1
                    out.append(close)
                    break
            else:
                out.append(match.group(0))
            continue

        def push(kind, open_html, close_html):
            if not attrs.rstrip().endswith('/'):
                stack.append((tag, kind, close_html))
            out.append(open_html)

        if tag in _HEADINGS:
            push(tag, '<{} style="{}">'.format(tag, _heading_style(tag, pal, first_block[0])), '</{}>'.format(tag))
            first_block[0] = False
        elif tag == "p":
            if "admonition-title" in cls:
                push("p", '<div style="display: none;">', '</div>')
            else:
                if stack and stack[-1][1] == "oli" and ''.join(out[-2:]).rstrip().endswith('.</span>'):
                    # a loose item's first paragraph stays beside its number
                    push("p", '<span>', '</span>')
                    continue
                inside = stack and stack[-1][1] in ("li", "oli", "alert", "quote", "dd", "footnotes")
                margin = "0 0 8px 0" if stack and stack[-1][1] in ("li", "oli") else (
                    "0 0 8px 0" if inside else block_margin())
                push("p", '<p style="margin: {}; line-height: 1.6;">'.format(margin), '</p>')
        elif tag == "ul" and "task-list" in cls:
            list_depth += 1
            margin = "0 0 16px 0" if list_depth == 1 else "4px 0 0 0"
            push("tasks", '<div style="margin: {}; padding-left: {};">'.format(
                margin, "0.15em" if list_depth == 1 else "1.6em"), '</div>')
        elif tag in ("ul", "ol"):
            list_depth += 1
            margin = block_margin() if list_depth == 1 else "4px 0 0 0"
            if tag == "ol":
                start = re.search(r'start="(\d+)"', attrs)
                ol_counters.append(int(start.group(1)) - 1 if start else 0)
                push("ol", '<div style="margin: {}; padding-left: 0.6em;">'.format(margin), '</div>')
            else:
                bullet = ("square" if list_depth >= 3 else "disc")
                push("ul", '<ul style="margin: {}; padding-left: 1.6em; list-style-type: {};">'.format(
                    margin, bullet), '</ul>')
        elif tag == "li":
            parent = stack[-1][1] if stack else None
            if parent == "ol" and ol_counters:
                ol_counters[-1] += 1
                number = '<span style="display: inline-block; width: 1.6em; color: {};">{}.</span>'.format(
                    pal["muted"], ol_counters[-1])
                push("oli", '<div style="margin: 4px 0 0 0; line-height: 1.6;">' + number, '</div>')
            elif parent == "tasks" or "task-list-item" in cls:
                push("li", '<div style="margin: 4px 0 0 0; line-height: 1.6;">', '</div>')
            else:
                push("li", '<li style="margin: 4px 0 0 0; line-height: 1.6;">', '</li>')
        elif tag == "blockquote":
            kind = re.search(r'data-alert="(\w+)"', attrs)
            if kind:
                kind = kind.group(1)
                push("alert", '<div style="border-left: 0.25em solid {}; padding: 6px 1em; margin: {}; color: {};">'.format(
                    pal[kind], block_margin(), pal["fg"]) + alert_title(kind), '</div>')
            else:
                push("quote", '<div style="border-left: 0.25em solid {}; padding: 0 1em; margin: {}; '
                     'color: {};">'.format(pal["border"], block_margin(), pal["muted"]), '</div>')
        elif tag == "div" and "admonition" in cls:
            kind = next((_ADMONITION_KINDS[c] for c in cls if c in _ADMONITION_KINDS), "note")
            title = ALERT_TITLES[kind]
            rest = text[pos:]
            title_match = re.match(r'\s*<p class="admonition-title">(.*?)</p>', rest, re.S)
            if title_match:
                title = title_match.group(1)
            icon = ('<img style="width: 1em; height: 1em;" src="{}">&nbsp;'.format(alert_icon_uri(kind))
                    if alert_icon_uri else "")
            head = ('<div style="color: {}; font-weight: bold; margin: 0 0 4px 0;">{}{}</div>'.format(
                pal[kind], icon, title))
            push("alert", '<div style="border-left: 0.25em solid {}; padding: 6px 1em; margin: {}; color: {};">'.format(
                pal[kind], block_margin(), pal["fg"]) + head, '</div>')
        elif tag == "div" and "footnote" in cls:
            push("footnotes", '<div style="font-size: 0.85em; color: {}; margin: 32px 0 0 0;">'.format(
                pal["muted"]), '</div>')
        elif tag == "hr":
            out.append('<div style="height: 0.25em; background-color: {}; margin: 24px 0 24px 0;"></div>'.format(
                pal["border_muted"]))
        elif tag == "a":
            style = "color: {}; text-decoration: none;".format(pal["link"])
            push("a", '<a{} style="{}">'.format(attrs.rstrip(), style), '</a>')
        elif tag == "mark":
            push("mark", '<span style="background-color: {}; color: {};">'.format(
                pal["mark"], pal["fg"] if pal["dark"] else "#1f2328"), '</span>')
        elif tag == "kbd":
            push("kbd", '<span style="background-color: {}; color: {}; border: 1px solid {}; '
                 'border-radius: 6px; padding: 0 0.35em; font-size: 0.8em; line-height: 1.15;">'.format(
                     pal["subtle"], pal["fg"], pal["border"]), '</span>')
        elif tag in ("sub", "sup") and "footnote" not in attrs:
            # minihtml does not raise or lower them; smaller at least sets them apart
            push(tag, '<span style="font-size: 0.75em;">', '</span>')
        elif tag == "dl":
            push("dl", '<div style="margin: {};">'.format(block_margin()), '</div>')
        elif tag == "dt":
            push("dt", '<div style="font-weight: bold; margin: 12px 0 0 0;">', '</div>')
        elif tag == "dd":
            push("dd", '<div style="padding: 0 0 0 1em; margin: 4px 0 8px 0;">', '</div>')
        elif tag == "div" and "highlight" in cls and not stack:
            # an indented code block, or a fence Markdown kept (inside a list or quote)
            push("pre", '<div style="background-color: {}; border: 1px solid {}; border-radius: 6px; '
                 'padding: 0.75rem 16px; margin: {}; line-height: 1.45; font-size: 0.9em;">'.format(
                     pal["subtle"], pal["border"], block_margin()), '</div>')
        elif tag in _VOID:
            out.append(match.group(0))
        else:
            if tag in ("div", "table", "pre") and not stack:
                first_block[0] = False
            push("raw", match.group(0), '</{}>'.format(tag))
    out.append(text[pos:])
    result = ''.join(out)
    return re.sub('\x00(\\d+)\x00', lambda m: protected[int(m.group(1))], result)
