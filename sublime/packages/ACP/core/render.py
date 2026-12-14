"""
The panel's phantoms, measured off the mock (ACP chat window for Sublime —
mock, Main board): every number below is the mock's px at a 13px font, scaled
by `k` to the editor's font size.  minihtml has no flex: a row with a left
and a right side is two inline-block cells of fixed width.  Every style is
inline and every color concrete (see the minihtml notes in the Git package).
"""
from __future__ import annotations
import re
from html import escape
from typing import Dict, List, Optional

from .colors import Colors

SYSTEM = "font-family: system;"
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


SLACK = 12  # chat.py takes this off the column for W


class Metrics:
    """Sizes for one drawing: k (the scale), W (the column's width in px),
    the editor font for code, a monospace character's width."""

    def __init__(self, k: float, width: int, font_face: str, em: float) -> None:
        self.k = k
        self.W = width
        self.mono = " font-family: '{}';".format(font_face) if font_face else " font-family: monospace;"
        self.em = em  # one character of the editor font, at the editor's size
        # The input box: as wide as the composer's fill, which runs to where
        # the right margin starts (W keeps SLACK px off that for the cards).
        self.BW = width + SLACK

    def px(self, n: float) -> int:
        return int(round(n * self.k))

    def cw(self, size: float) -> float:
        """A monospace character's width at the mock's `size`."""
        # Measured in Sublime 4215: a phantom's monospace glyph is ~8% wider
        # than the editor's em at the same px size.
        return self.em * size / 13.0 * 1.06


def nb(text: str) -> str:
    return escape(text).replace(" ", "&nbsp;")


def fit(text: str, n: int) -> str:
    return text if len(text) <= n else text[:max(1, n - 1)] + "…"


def cut_path(path: str, n: int) -> str:
    """`path` in `n` characters: the file name whole, the folders cut."""
    if len(path) <= n:
        return path
    base = path.rsplit("/", 1)[-1]
    if len(base) + 2 >= n:
        return fit(base, max(4, n))
    return path[:n - len(base) - 2] + "…/" + base


def cell(width: float, inner: str, align: str = "left", extra: str = "") -> str:
    return '<span style="display: inline-block; width: {}px; text-align: {};{}">{}</span>'.format(
        max(0, int(width)), align, extra, inner)


# An image in an inline-block under a parent's px line-height is drawn that
# much taller (the copy and retry icons came out stretched): cells that hold
# icons reset it.
ICONS = " line-height: 1;"


def code_blocks(text: str) -> List[str]:
    """The ```fenced``` blocks of a message, each without its fence line,
    in the order `rich` draws them (their copy and insert links name them
    by that order)."""
    out = []
    for n, part in enumerate(text.split("```")):
        if n % 2 == 1:
            out.append((part.split("\n", 1)[1] if "\n" in part else part).rstrip("\n"))
    return out


def copy_icon(href: str, copied: bool, c: Colors, m: Metrics, color: Optional[str] = None, size: float = 12.5) -> str:
    """The copy picture as a link (the Markdown preview's), a green check
    for a moment once it was clicked; drawn at twice the size for a sharp
    picture, and a little low so it sits level with text."""
    from . import drawn
    s = int(round(size * m.k * 1.1))
    uri = drawn.icon("check" if copied else "copy", c.green if copied else (color or c.muted), s * 2, 2.6)
    return '<a href="{}"><img src="{}" width="{}" height="{}"></a>'.format(href, uri, s, s)


def retry_icon(href: str, c: Colors, m: Metrics, size: float = 12.5) -> str:
    """Try again, as a picture the size of the copy one beside it."""
    from . import drawn
    s = int(round(size * m.k * 1.1))
    return '<a href="{}"><img src="{}" width="{}" height="{}"></a>'.format(href, drawn.icon("retry", c.muted, s * 2, 2.6), s, s)


def small_link(href: str, label: str, c: Colors, m: Metrics, color: Optional[str] = None) -> str:
    """A quiet link in the system font: insert at cursor, under a code block."""
    return '<a href="{}" style="{} font-size: {}px; color: {}; text-decoration: none;">{}</a>'.format(
        href, SYSTEM, m.px(11), color or c.muted, nb(label))


# A message's blocks, drawn: (the block's text, how it is drawn) -> its HTML.
# A reply that streams is drawn again with every chunk, and all of it but
# its last block is what it was a moment ago: those come from here, so a
# long reply costs its last block and not its length.  A message that is
# done is kept whole one level up (page_parts' cache).
BLOCKS: Dict[tuple, str] = {}
BLOCKS_MAX = 6000


def block_html(key: tuple, make) -> str:
    html = BLOCKS.get(key)
    if html is None:
        if len(BLOCKS) >= BLOCKS_MAX:
            BLOCKS.clear()
        html = BLOCKS[key] = make()
    return html


def code_html(body: str, c: Colors, m: Metrics) -> str:
    lines = []
    for line in body.rstrip("\n").split("\n"):
        lead = len(line) - len(line.lstrip(" "))
        lines.append("&nbsp;" * lead + escape(line.lstrip(" ")))
    # font-family last: a quoted face drops the declarations after it.
    return ('<div style="background-color: {}; color: {}; padding: {}px {}px; border-radius: {}px; '
            'font-size: {}px; line-height: {}px; margin: {}px 0;{}">{}</div>').format(
                c.code, c.text, m.px(6), m.px(10), m.px(4), m.px(12), m.px(18), m.px(4), m.mono, "<br>".join(lines))


def rich(text: str, c: Colors, m: Metrics, user: bool, width: Optional[int] = None, ref: Optional[int] = None,
         copied=None, live: bool = False) -> str:
    """A message's Markdown, as minihtml: ```fences``` as code blocks, then
    block by block headings, lists (nested, with a hanging indent so a
    wrapped item lines up under its text), task lists, quotes, rules,
    tables (aligned monospace rows) and paragraphs; inline `code`, **bold**,
    *italics* and links (clicking one opens it: Panel.navigate "link:").
    minihtml has no <pre>: code keeps its indentation with non-breaking
    spaces.

    The prose between fences is drawn a stretch at a time (what blank lines
    set apart), each kept in BLOCKS; of a `live` message, one still being
    streamed, the last stretch is not kept: it is another text with every
    chunk."""
    width = width or m.W
    look = (user, width, m.k, m.mono, c.text, c.prose, c.muted, c.code, c.link, c.border)
    out = []
    parts = text.split("```")
    for n, part in enumerate(parts):
        final = live and n == len(parts) - 1
        if n % 2 == 1:
            body = part.split("\n", 1)[1] if "\n" in part else part
            out.append(code_html(body, c, m) if final else block_html(("code", body, look), lambda: code_html(body, c, m)))
            if ref is not None:
                # The text of a phantom cannot be selected: a block is taken
                # whole, to the clipboard or to the caret of the file in front.
                k = n // 2
                quiet = c.bubble_muted if user else None
                links = (small_link("code:{}:{}:insert".format(ref, k), "insert at cursor", c, m, quiet) + nb("   ")
                         + copy_icon("code:{}:{}:copy".format(ref, k), copied == k, c, m, quiet))
                out.append('<div style="padding-bottom: {}px;">{}</div>'.format(m.px(4), cell(width, links, "right", ICONS)))
        elif part.strip():
            stretches = [x for x in re.split(r"\n[ \t]*\n", part.strip("\n")) if x.strip()]
            for j, stretch in enumerate(stretches):
                if final and j == len(stretches) - 1:
                    html = md_blocks(stretch, c, m, user, width)
                else:
                    html = block_html(("md", stretch, look), lambda: md_blocks(stretch, c, m, user, width))
                # What a blank line put between two blocks, a little more over a heading.
                top = (m.px(10) if _HEAD.match(stretch.split("\n", 1)[0]) else m.px(8)) if j else 0
                out.append('<div style="padding-top: {}px;">{}</div>'.format(top, html) if top else html)
    return "".join(out)


_LIST = re.compile(r"^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$")
_HEAD = re.compile(r"^(#{1,6})\s+(.*?)\s*#*$")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")


def md_blocks(text: str, c: Colors, m: Metrics, user: bool, width: int, size_px: float = 0) -> str:
    out: List[str] = []
    para: List[str] = []
    table: List[str] = []
    gap = [False]

    def top() -> str:
        g = m.px(8) if gap[0] and out else (m.px(2) if out else 0)
        gap[0] = False
        return "padding-top: {}px;".format(g)

    def flush() -> None:
        if para:
            out.append('<div style="{} {}">{}</div>'.format(SYSTEM, top(), "<br>".join(inline(l, c, m, user) for l in para)))
            del para[:]
        if table:
            out.append(md_table(table, c, m, top()))
            del table[:]

    for raw in text.strip("\n").split("\n"):
        line = raw.rstrip()
        if not line.strip():
            flush()
            gap[0] = True
            continue
        if line.lstrip().startswith("|") and line.rstrip().endswith("|"):
            if para:
                flush()
            table.append(line.strip())
            continue
        if table:
            flush()
        head = _HEAD.match(line)
        item = _LIST.match(line)
        if _RULE.match(line) and not item:
            flush()
            out.append('<div style="{} padding-bottom: {}px;"><div style="width: {}px; border-top: 1px solid {};"></div></div>'.format(
                top(), m.px(4), width, c.border))
        elif head:
            flush()
            level = len(head.group(1))
            size = {1: 16, 2: 15, 3: 14}.get(level, 13.5)
            gap[0] = False
            out.append('<div style="{} padding-top: {}px; font-size: {}px; color: {};"><b>{}</b></div>'.format(SYSTEM,
                m.px(10) if out else 0, m.px(size), c.text, inline(head.group(2), c, m, user)))
        elif item:
            flush()
            indent, marker, body = item.groups()
            level = min(4, len(indent.replace("\t", "  ")) // 2)
            task = re.match(r"^\[([ xX])\]\s+(.*)$", body)
            if task:
                mark = "☑" if task.group(1).lower() == "x" else "☐"
                body = task.group(2)
            elif marker[0].isdigit():
                mark = marker.rstrip(").") + "."
            else:
                mark = "•" if level % 2 == 0 else "◦"
            indent_px = level * m.px(16)
            mark_w = m.px(18) if not marker[0].isdigit() else int(m.px(10) + len(mark) * 13.5 * m.k * 0.56)
            # Wrapped here, a row a line: an inline block sits on its last
            # line's baseline, which would put the marker by the last line.
            text_w = width - indent_px - mark_w - m.px(4)
            lead = cell(indent_px, "") if indent_px else ""
            rows = []
            # The row's width in ems of the message's own text size, a little
            # short of it: a line that came out too long would wrap by itself.
            for k, part in enumerate(wrap_words(body, 0.97 * text_w / (size_px or m.px(13.5)))):
                marker = '<span style="color: {};">{}</span>'.format(c.muted, mark) if k == 0 else ""
                rows.append('<div style="{}">{}{}{}</div>'.format(SYSTEM, lead, cell(mark_w, marker), cell(text_w, inline(part, c, m, user))))
            out.append('<div style="{}">{}</div>'.format(top(), "".join(rows)))
        elif line.lstrip().startswith(">"):
            flush()
            body = re.sub(r"^\s*>\s?", "", line)
            out.append('<div style="{}"><div style="{} border-left: {}px solid {}; padding-left: {}px; color: {};">{}</div></div>'.format(
                top(), SYSTEM, m.px(2), c.border, m.px(10), c.muted, inline(body, c, m, user)))
        else:
            para.append(line)
    flush()
    return "".join(out)


# The system font's letters, in ems, near enough to fill a line: narrow ones,
# wide ones, capitals and digits; the rest (lowercase) at the last figure.
_NARROW = set("iljtfIr.,:;'|!()[]{}\"`/ ")
_WIDE = set("mwMW@%—")


def text_em(text: str) -> float:
    """About how wide `text` is in the system font, in ems."""
    w = 0.0
    for ch in text:
        if ch in _NARROW:
            w += 0.30
        elif ch in _WIDE:
            w += 0.86
        elif ch.isupper() or ch.isdigit():
            w += 0.64
        else:
            w += 0.53
    return w


_WORD_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")


def shown(word: str) -> str:
    """A word as it is drawn: a link is its label, and the marks of code,
    bold and italics take no room."""
    return re.sub(r"[`*]", "", _WORD_LINK.sub(lambda mo: mo.group(1), word))


def wrap_words(text: str, ems: float) -> List[str]:
    """`text` in lines about `ems` wide, broken between words and never
    inside a `code` span or a link: a [link of several words](url) is made
    a link a word first, so it can break between them and each line still
    holds whole links."""
    text = _WORD_LINK.sub(lambda mo: " ".join("[{}]({})".format(w, mo.group(2)) for w in mo.group(1).split()), text)
    words, buf, inside = [], "", False
    for ch in text:
        if ch == "`":
            inside = not inside
        if ch == " " and not inside:
            if buf:
                words.append(buf)
            buf = ""
        else:
            buf += ch
    if buf:
        words.append(buf)
    space = text_em(" ")
    lines, line, used = [], "", 0.0
    for w in words:
        width = text_em(shown(w))
        if line and used + space + width > ems:
            lines.append(line)
            line, used = w, width
        else:
            line, used = ((line + " " + w), used + space + width) if line else (w, width)
    return lines + [line] if line else lines or [""]


def md_table(rows: List[str], c: Colors, m: Metrics, top: str) -> str:
    """A Markdown table as aligned monospace rows, the header in bold."""
    cells = []
    for r in rows:
        parts = [x.strip() for x in r.strip("|").split("|")]
        if all(re.match(r"^:?-{2,}:?$", x) for x in parts if x):
            continue
        cells.append(parts)
    if not cells:
        return ""
    cols = max(len(r) for r in cells)
    widths = [max(len(r[i]) if i < len(r) else 0 for r in cells) for i in range(cols)]
    lines = []
    for n, r in enumerate(cells):
        text = "  ".join((r[i] if i < len(r) else "").ljust(widths[i]) for i in range(cols)).rstrip()
        line = nb(text)
        lines.append("<b>{}</b>".format(line) if n == 0 else line)
    return '<div style="{} font-size: {}px; line-height: {}px; color: {};{}">{}</div>'.format(
        top, m.px(12), m.px(19), c.prose, m.mono, "<br>".join(lines))


_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_URL = re.compile(r"(?<![\"'=(])\bhttps?://[^\s<>()]+[^\s<>().,;:!?'\"]")


def inline(text: str, c: Colors, m: Metrics, user: bool) -> str:
    """Inline Markdown: `code` (blue in the user's words, a chip in the
    agent's), **bold**, *italics*, [links](url) and bare URLs."""
    out = []
    for i, part in enumerate(text.split("`")):
        if i % 2 == 0:
            out.append(inline_text(part, c))
        elif user:
            out.append('<span style="color: {};{}">{}</span>'.format(c.link, m.mono, escape(part)))
        else:
            out.append('<span style="background-color: {}; color: {}; padding: {}px {}px; '
                       'border-radius: {}px; font-size: {}px;{}">{}</span>'.format(
                           c.code, c.text, m.px(1), m.px(5), m.px(3), m.px(12), m.mono, escape(part)))
    return "".join(out)


def inline_text(part: str, c: Colors) -> str:
    links: List[str] = []

    def keep(html: str) -> str:
        links.append(html)
        return "\x00{}\x00".format(len(links) - 1)
    link = '<a href="link:{}" style="color: {}; text-decoration: none;">{}</a>'
    part = _LINK.sub(lambda mo: keep(link.format(escape(mo.group(2), quote=True), c.link, escape(mo.group(1)))), part)
    part = _URL.sub(lambda mo: keep(link.format(escape(mo.group(0), quote=True), c.link, escape(mo.group(0)))), part)
    html = escape(part)
    html = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html)
    html = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", html)
    html = re.sub(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])", r"<i>\1</i>", html)
    return re.sub("\x00(\\d+)\x00", lambda mo: links[int(mo.group(1))], html)


def box(m: Metrics, pad_y: float, pad_x: float, border: str, bg: str, inner: str, radius: float = 6,
        extra: str = "") -> str:
    b = 1 if border else 0
    w = m.W - 2 * m.px(pad_x) - 2 * b
    style = "width: {}px; padding: {}px {}px; border-radius: {}px;".format(w, m.px(pad_y), m.px(pad_x), m.px(radius))
    if border:
        style += " border: 1px solid {};".format(border)
    if bg:
        style += " background-color: {};".format(bg)
    return '<div style="{}{}">{}</div>'.format(style, extra, inner)


def right_w(m: Metrics, chars: int, size: float = 12) -> float:
    return chars * m.cw(size) + m.px(4)


def two_sides(m: Metrics, width: float, left: str, right: str, right_chars: int, size: float = 12) -> str:
    rw = right_w(m, right_chars, size)
    return cell(width - rw - m.px(6), left) + cell(rw, right, "right")


def room(m: Metrics, width: float, used: int, size: float = 12) -> int:
    """Characters left in `width` once `used` are taken."""
    return max(4, int(width / m.cw(size)) - used - 1)


# The messages -------------------------------------------------------------

def user_msg(msg: Dict, c: Colors, m: Metrics, i: int) -> str:
    w = m.W - 2 * m.px(14)
    copy = copy_icon("copy:{}".format(i), msg.get("_copied") == "msg", c, m, c.bubble_muted)
    label = '<div style="{} font-size: {}px; color: {}; padding-bottom: {}px;">{}{}</div>'.format(
        SYSTEM, m.px(11), c.bubble_muted, m.px(2), cell(w - m.px(40), "you"), cell(m.px(40), copy, "right", ICONS))
    body = '<div style="font-size: {}px; line-height: {}px; color: {};">{}</div>'.format(
        m.px(13.5), m.px(21), c.on_bubble, rich(msg["text"], c, m, True, w, ref=i, copied=msg.get("_copied")))
    # No font on the box: minihtml ignores a block's own font-family
    # inside a parent that set one (code and tables need monospace).
    return box(m, 10, 14, "", c.bubble, label + body)


def agent_msg(msg: Dict, c: Colors, m: Metrics, i: int) -> str:
    w = m.W - 2 * m.px(2)
    done = not msg.get("streaming") and msg["text"].strip()
    # Once the message is whole: copy, the Markdown as the agent wrote it.
    copy = copy_icon("copy:{}".format(i), msg.get("_copied") == "msg", c, m) if done else ""
    label = '<div style="{} font-size: {}px; color: {}; padding-bottom: {}px;">{}{}</div>'.format(
        SYSTEM, m.px(11), c.accent, m.px(2), cell(w - m.px(40), escape(msg.get("who", "claude"))), cell(m.px(40), copy, "right", ICONS))
    caret = ' <span style="color: {};">▍</span>'.format(c.accent) if msg.get("streaming") else ""
    body = '<div style="font-size: {}px; line-height: {}px; color: {};">{}{}</div>'.format(
        m.px(13.5), m.px(21), c.prose, rich(msg["text"], c, m, False, w, ref=i if done else None, copied=msg.get("_copied"),
                                                    live=bool(msg.get("streaming"))) or "&nbsp;", caret)
    return '<div style="width: {}px; padding: 0 {}px;">{}{}</div>'.format(
        m.W - 2 * m.px(2), m.px(2), label, body)


def tool_msg(msg: Dict, c: Colors, m: Metrics, i: int) -> str:
    """An ACP tool call, a quiet filled row: how it stands, its title, and
    the arrow that opens its output.  Done is the usual end and stays grey;
    only a call at work (the accent) and a failure (red) have a color.  A
    tool call carrying a diff is drawn as an edit card."""
    if msg.get("diffs"):
        return diff_card(msg, c, m, i)
    inner_w = m.W - 2 * m.px(10)
    arrow = "▾" if msg.get("open") else "▸"
    if "verb" in msg:   # demo data
        title, glyph, color, note = msg["verb"] + "  " + msg["path"], "✓", c.muted, msg["result"]
    else:
        title = msg.get("title") or msg.get("tool_kind") or "tool"
        st = msg.get("status", "pending")
        glyph, color = {"pending": ("○", c.muted), "in_progress": ("◐", c.accent), "completed": ("✓", c.muted),
                        "failed": ("✕", c.red)}.get(st, ("·", c.muted))
        note = "failed" if st == "failed" else ""
    gw = m.cw(12) * 3
    right_text = (note + "  " if note else "") + arrow
    rw = right_w(m, len(right_text))
    title = fit(title.replace("\n", " "), room(m, inner_w - gw - rw, 1))
    link = '<a href="tool:{}" style="color: {}; text-decoration: none;">{}</a>'
    left = cell(gw, '<span style="color: {};">{}</span>'.format(color, glyph)) + cell(
        inner_w - gw - rw - m.px(4), link.format(i, c.prose if note != "failed" else c.red, nb(title)))
    right = ('<span style="color: {};">{}</span>'.format(c.red if note == "failed" else c.muted, nb(note + "  ")) if note else "") \
        + link.format(i, c.muted, arrow)
    row = left + cell(rw + m.px(4), right, "right")
    body = ""
    if msg.get("open"):
        text = msg.get("text") or ""
        if not text and msg.get("raw") is not None:
            import json
            text = json.dumps(msg["raw"], indent=1)[:1500]
        body = '<div style="margin-top: {}px; border-top: 1px solid {};">{}</div>'.format(
            m.px(6), c.card_border, tool_output(text or "(no output)", c, m, inner_w, failed=msg.get("status") == "failed"))
    return box(m, 5, 10, "", c.chip, '<div style="color: {};">{}</div>{}'.format(c.muted, row, body),
               extra="{} font-size: {}px;".format(m.mono, m.px(12)))


def tool_output(text: str, c: Colors, m: Metrics, width: int, failed: bool = False, limit: int = 40) -> str:
    """A tool's output in its open card, whole lines wrapped (never cut, so
    an error reads to its end); ``` fences dropped (agents send output
    fenced), indentation kept; at most `limit` lines, then how many more."""
    text = re.sub(r"^\s*```[\w+-]*\s*$", "", text.strip("\n"), flags=re.M).strip("\n")
    lines = text.split("\n")
    more = len(lines) - limit
    out = []
    for line in lines[:limit]:
        lead = len(line) - len(line.lstrip(" "))
        out.append("&nbsp;" * lead + escape(line.lstrip(" ")))
    if more > 0:
        out.append('<span style="color: {};">… {} more line{}</span>'.format(c.muted, more, "s" if more > 1 else ""))
    return '<div style="padding-top: {}px; width: {}px; color: {}; line-height: {}px;">{}</div>'.format(
        m.px(6), width, c.red if failed else c.muted, m.px(18), "<br>".join(out))


def diff_card(msg: Dict, c: Colors, m: Metrics, i: int) -> str:
    from .session import diff_lines
    path, old, new = msg["diffs"][0]
    lines = diff_lines(old, new)
    a, d = sum(1 for l in lines if l[0] == "+"), sum(1 for l in lines if l[0] == "-")
    shown = {"kind": "edit", "path": path.rsplit("/", 1)[-1] or path, "add": a, "del": d,
             "lines": lines, "open": msg.get("open", True),
             "title": msg.get("title") or "Edit"}
    return edit_msg(shown, c, m, i)


def edit_msg(msg: Dict, c: Colors, m: Metrics, i: int) -> str:
    inner_w = m.W - 2 * m.px(12) - 2
    arrow = "▾" if msg.get("open") else "▸"
    counts = "+{}  −{}   open diff".format(msg["add"], msg["del"])
    path = cut_path(msg["path"], room(m, inner_w - right_w(m, len(counts)), 10))
    left = '<a href="tool:{}" style="color: {}; text-decoration: none;">{}</a>{}<span style="color: {};">Edit</span>{}{}'.format(
        i, c.muted, arrow, nb("  "), c.fg, nb("  "), nb(path))

    right = '<span style="color: {};">+{}</span>{}<span style="color: {};">−{}</span>{}<a href="diff:{}" style="color: {}; text-decoration: none;">open&nbsp;diff</a>'.format(
        c.green, msg["add"], nb("  "), c.red, msg["del"], nb("   "), i, c.link)
    head = '<div style="width: {}px; padding: {}px {}px; background-color: {}; color: {};">{}</div>'.format(
        inner_w, m.px(7), m.px(12), c.card_head, c.muted, two_sides(m, inner_w, left, right, len(counts)))
    lines = ""
    if msg.get("open"):
        rows = []
        for sign, num, text in msg["lines"]:
            bg, fg = {"-": (c.del_bg, c.on_del), "+": (c.add_bg, c.on_add)}.get(sign, ("", c.muted))
            mark = "−" if sign == "-" else sign
            rows.append('<div style="width: {}px; padding: 0 {}px; line-height: {}px; color: {};{}">{}</div>'.format(
                inner_w, m.px(12), m.px(19), fg, " background-color: {};".format(bg) if bg else "",
                nb(fit("{} {}    {}".format(mark, num, text), room(m, inner_w, 1)))))
        lines = '<div style="padding: {}px 0;">{}</div>'.format(m.px(6), "".join(rows))
    return '<div style="{} font-size: {}px; width: {}px; border: 1px solid {}; border-radius: {}px;">{}{}</div>'.format(
        m.mono, m.px(12), m.W - 2, c.border, m.px(6), head, lines)


def permission_msg(msg: Dict, c: Colors, m: Metrics, i: int) -> str:
    """session/request_permission: what the agent wants to do, and its
    options as buttons (allow once, always, reject...), all one grey."""
    state = msg.get("state")
    if state:
        if "options" in msg:
            ok = state in ("allow_once", "allow_always", "selected")
            label = {"cancelled": "Cancelled", "expired": "Not answered"}.get(state, msg.get("chosen") or state)
            text, color = ("✓  " if ok else "✕  ") + label, (c.green if ok else c.muted if state in ("cancelled", "expired") else c.red)
        else:   # demo data
            text, color = {"once": ("✓  Allowed once", c.green), "always": ("✓  Always allowed", c.green),
                           "reject": ("✕  Rejected", c.red)}.get(state, (state, c.muted))
        return '<div style="font-size: {}px; color: {};{}"><span style="color: {};">{}</span>{}{}</div>'.format(
            m.px(12), c.muted, m.mono, color, nb(text), nb("  ·  "),
            nb(fit(msg.get("command") or msg.get("title", ""), room(m, m.W, len(text) + 5))))
    w = m.W - 2 * m.px(12) - 2
    title = '<div style="color: {}; padding-bottom: {}px;">{}{}</div>'.format(
        c.on_warn, m.px(8), nb("⚠  "), escape(msg["title"]))
    cmd = ""
    if msg.get("command"):
        cmd = '<div style="width: {}px; background-color: {}; border-radius: {}px; padding: {}px {}px; color: {};">{}</div>'.format(
            w - 2 * m.px(10), c.bg, m.px(4), m.px(6), m.px(10), c.text, escape(msg["command"]))
    options = msg.get("options") or [{"optionId": "once", "name": "Allow once"}, {"optionId": "always", "name": "Always"},
                                     {"optionId": "reject", "name": "Reject"}]
    btn = ('<a href="perm:{i}:{key}" style="background-color: {bg}; color: {fg}; padding: {py}px {px}px; '
           'border-radius: {r}px; text-decoration: none;">{label}</a>')
    # Buttons at the text's own line height (a taller one makes each grey
    # fill taller), apart by two non-breaking spaces.
    gap = '<span style="font-size: {}px;">&nbsp;&nbsp;</span>'.format(m.px(8))
    buttons = gap.join(btn.format(i=i, key=escape(o.get("optionId", "")), bg=c.button, fg=c.on_button, py=m.px(4),
                                  px=m.px(12), r=m.px(4), label=nb(o.get("name") or o.get("optionId", "")))
                       for o in options)
    row = '<div style="{} font-size: {}px; padding-top: {}px; padding-bottom: {}px;">{}</div>'.format(
        SYSTEM, m.px(12), m.px(12), m.px(4), buttons)
    return box(m, 10, 12, c.card_border, c.card, title + cmd + row,
               extra="{} font-size: {}px;".format(m.mono, m.px(12)))


def thought_msg(msg: Dict, c: Colors, m: Metrics, i: int) -> str:
    """agent_thought_chunk: one muted line, the thinking under it when open."""
    arrow = "▾" if msg.get("open") else "▸"
    label = "thinking…" if msg.get("streaming") else "thought"
    head = '<a href="think:{}" style="color: {}; text-decoration: none;">{}{}{}</a>'.format(
        i, c.muted, arrow, nb("  "), label)
    body = ""
    if msg.get("open"):
        body = '<div style="color: {}; padding-top: {}px; font-size: {}px; line-height: {}px;">{}</div>'.format(
            c.muted, m.px(4), m.px(12.5), m.px(19), rich(msg["text"], c, m, False))
    return '<div style="{} font-size: {}px; width: {}px;">{}{}</div>'.format(SYSTEM, m.px(12), m.W, head, body)


def plan_msg(msg: Dict, c: Colors, m: Metrics, i: int) -> str:
    """The agent's plan: one line an entry, its mark in a fixed column so
    the entries line up; marks of the text's own size (a ● draws larger)."""
    rows = []
    mark_w = m.px(20)
    for e in msg.get("entries") or []:
        st = e.get("status", "pending")
        mark, color = {"completed": ("✓", c.green), "in_progress": ("›", c.accent)}.get(st, ("·", c.muted))
        text_color = c.muted if st == "completed" else c.prose
        rows.append('<div style="padding-top: {}px;">{}<span style="color: {};">{}</span></div>'.format(
            m.px(4), cell(mark_w, '<span style="color: {}; font-weight: bold;">{}</span>'.format(color, mark)),
            text_color, escape(e.get("content", ""))))
    inner = '<div style="color: {}; font-size: {}px; padding-bottom: {}px;">Plan</div>{}'.format(
        c.muted, m.px(11), m.px(2), "".join(rows))
    return box(m, 10, 12, c.border, "", inner, extra=" {} font-size: {}px; line-height: {}px;".format(SYSTEM, m.px(13), m.px(20)))


def notice_msg(msg: Dict, c: Colors, m: Metrics, i: int) -> str:
    """A line from the panel itself: an error, a stop, a sign-in.  An error
    shows what came with it (the agent's last lines) in monospace, and has
    a copy button for all of it."""
    error = msg.get("tone") == "error"
    color = {"error": c.red, "warn": c.on_warn}.get(msg.get("tone"), c.muted)
    lines = msg["text"].split("\n")
    actions = "".join('{}<a href="{}" style="background-color: {}; color: {}; padding: {}px {}px; border-radius: {}px; '
                      'text-decoration: none;">{}</a>'.format(nb("  "), escape(href), c.button, c.on_button, m.px(3),
                                                              m.px(10), m.px(4), nb(label))
                      for href, label in msg.get("actions") or [])
    # An error can be copied, and tried again when there is a message of
    # the user's to send again and nothing came after the error (`retry`).
    retry = retry_icon("retry:{}".format(i), c, m) + nb("   ") if error and msg.get("retry") else ""
    iw = (m.px(52) if retry else m.px(24)) if error else 0
    head = cell(m.W - iw, escape(lines[0]) + actions)
    if error:
        head += cell(iw, retry + copy_icon("copy:{}".format(i), msg.get("_copied") == "msg", c, m), "right", ICONS)
    detail = ""
    rest = [l for l in lines[1:] if l.strip()]
    if rest:
        shown = rest[:14]
        body = "<br>".join(escape(l) for l in shown)
        if len(rest) > len(shown):
            body += "<br>… {} more lines (copy has them all)".format(len(rest) - len(shown))
        # font-family last: a quoted face drops the declarations after it.
        detail = ('<div style="margin-top: {}px; background-color: {}; color: {}; padding: {}px {}px; border-radius: {}px; '
                  'font-size: {}px; line-height: {}px;{}">{}</div>').format(
                      m.px(6), c.code, c.text, m.px(6), m.px(10), m.px(4), m.px(11.5), m.px(17), m.mono, body)
    return '<div style="{} font-size: {}px; line-height: {}px; color: {}; width: {}px;">{}{}</div>'.format(
        SYSTEM, m.px(12.5), m.px(20), color, m.W, head, detail)


def status_msg(msg: Dict, c: Colors, m: Metrics, i: int) -> str:
    glyph = SPIN[msg.get("frame", 2) % len(SPIN)]
    return '<div style="{} font-size: {}px; color: {};">{}</div>'.format(
        m.mono, m.px(12), c.muted, nb("{}  {}".format(glyph, msg["text"])))


RENDER = {"user": user_msg, "agent": agent_msg, "tool": tool_msg, "edit": edit_msg,
          "permission": permission_msg, "status": status_msg, "thought": thought_msg,
          "plan": plan_msg, "notice": notice_msg}


# The page -----------------------------------------------------------------

def header(agent: str, cwd: str, c: Colors, m: Metrics) -> str:
    # A narrow panel keeps the dot and drops the word.
    state = " connected" if room(m, m.W, len(agent) + 2 + 5 + 5 + 11, 13) >= 12 else ""
    cwd = cut_path(cwd, room(m, m.W, len(agent) + 2 + 5 + 5 + 1 + len(state), 13))
    text = '<span style="color: {};">{}</span>{}{}{}<span style="color: {};">●</span>{}'.format(
        c.accent, nb("◆ " + agent), nb("  ·  "), nb(cwd), nb("  ·  "), c.green, nb(state))
    return '<div style="{} font-size: {}px; color: {}; width: {}px; padding-bottom: {}px; border-bottom: 1px solid {};">{}</div>'.format(
        m.mono, m.px(13), c.muted, m.W, m.px(14), c.rule, text)


def short_count(n: int) -> str:
    """46486 -> 46k, 1000000 -> 1M."""
    if n >= 1_000_000:
        return "{:g}M".format(round(n / 1_000_000.0, 1))
    if n >= 1000:
        return "{}k".format(int(round(n / 1000.0)))
    return str(n)


def usage_text(thread: Dict) -> str:
    """How full the context is (the agent's usage_update): its share, the
    tokens of its size, and what the session has cost when the agent says."""
    parts = []
    if thread.get("ctx_pct"):
        parts.append("ctx {}%".format(thread["ctx_pct"]))
    if thread.get("ctx_size"):
        parts.append("{} / {}".format(short_count(thread.get("ctx_used", 0)), short_count(thread["ctx_size"])))
    cost = thread.get("cost")
    if cost and cost[0] > 0:
        parts.append(("${:.2f}" if cost[1] == "USD" else "{:.2f} " + str(cost[1])).format(cost[0]))
    return "  ·  ".join(parts)


def usage_fits(thread: Dict) -> List[str]:
    """usage_text, and shorter ways to say it for a narrow panel: without
    the tokens, then the share alone."""
    full = usage_text(thread)
    parts = full.split("  ·  ") if full else []
    out = [full]
    if len(parts) == 3:
        out.append("  ·  ".join((parts[0], parts[2])))
    if len(parts) > 1:
        out.append(parts[0])
    return [t for t in out if t]


def chips(thread: Dict, c: Colors, m: Metrics) -> str:
    """Over the input box: ‹, the model and mode pickers, the context chips and
    the context's share, in rows laid out here (minihtml lets wrapped chip
    fills run together).  Grey fills that stand clear of the page."""
    size = 11.5
    pill = ('<a href="{href}" style="background-color: {bg}; color: {fg}; padding: {py}px {px}px; '
            'border-radius: {r}px; text-decoration: none;">{label}</a>')
    common = dict(bg=c.button, fg=c.on_button, py=m.px(3), px=m.px(9), r=m.px(4))

    def width(text: str) -> float:
        return len(text) * size * m.k * 0.56 + 2 * m.px(9) + m.px(6)
    # ‹ (the thread list) first: it stays next to the box however long the
    # thread is.  + (a new thread) is in the header and in the list.
    items = [(pill.format(href="threads", label="‹", **dict(common, px=m.px(8))), width("‹"))]

    def name_of(key: str, choices) -> str:
        return next((n for k, n, _ in choices or [] if k == key), key or "")
    model = name_of(thread.get("model"), thread.get("models"))
    picks = [("model", (model or "model") + " ▾")]
    if thread.get("modes") or thread.get("mode"):
        picks.append(("mode", "mode: " + name_of(thread.get("mode"), thread.get("modes")) + " ▾"))
    if thread.get("efforts"):
        # Only when the agent offers it (an ACP thought_level option).
        picks.append(("effort", "effort: " + name_of(thread.get("effort"), thread.get("efforts")) + " ▾"))
    for href, text in picks:
        items.append((pill.format(href=href, label=nb(text), **common), width(text)))
    for j, item in enumerate(thread["context"]):
        text = "@ " + item["label"] + "  ×"
        # One filled span holding the label and its ×: two links side by
        # side would show a seam.
        items.append(('<span style="background-color: {bg}; padding: {py}px {px}px; border-radius: {r}px;">'
                      '<a href="open:{j}" style="color: {fg}; text-decoration: none;">{label}</a>{sp}'
                      '<a href="ctx:{j}" style="color: {fg}; text-decoration: none;">×</a></span>'.format(
                          j=j, label=nb("@ " + item["label"]), sp=nb("  "), **common), width(text)))
    def usage_w(text: str) -> float:
        return len(text) * size * m.k * 0.56 + m.px(8)
    # The chips fill each row to the panel's width.  The usage goes at the
    # right of the last row when there is room beside its chips, in the
    # longest wording that fits; in a panel too narrow for that it has a
    # row of its own under them.
    rows, row, used = [], [], 0.0
    for html, w in items:
        if row and used + w > m.W:
            rows.append((row, used))
            row, used = [], 0.0
        row.append(html)
        used += w
    rows.append((row, used))
    fits = usage_fits(thread)
    beside = next((t for t in fits if rows[-1][1] + usage_w(t) <= m.W), "")
    below = "" if beside or not fits else next((t for t in fits if usage_w(t) <= m.W), fits[-1])
    gap = '<span style="font-size: {}px;">&nbsp;</span>'.format(m.px(6))
    out = []
    for n, (r, _) in enumerate(rows):
        last = n == len(rows) - 1
        line = gap.join(r)
        if last and beside:
            pw = usage_w(beside)
            line = cell(m.W - pw, line) + cell(pw, '<span style="color: {};">{}</span>'.format(c.muted, nb(beside)), "right")
        out.append('<div style="padding-bottom: {}px;">{}</div>'.format(m.px(10) if last and not below else m.px(9), line))
    if below:
        out.append('<div style="padding-bottom: {}px; padding-left: {}px; color: {};">{}</div>'.format(
            m.px(10), m.px(2), c.muted, nb(below)))
    return '<div style="{} font-size: {}px;">{}</div>'.format(SYSTEM, m.px(size), "".join(out))


def sys_room(m: Metrics, width: float, size: float) -> int:
    """Characters of the system font that fit in `width` at the mock's `size`."""
    return max(4, int(width / (size * m.k * 0.56)))


def chat_header(title: str, agent: str, c: Colors, m: Metrics, conn: Optional[str] = "ready") -> str:
    """‹ (the thread list) and + (a new thread), the thread's name (click:
    rename it), and the agent with its connection dot on the right.  ‹ is
    in the row over the box as well: a long thread scrolls this away."""
    pill = ('<a href="{}" style="{} background-color: {}; color: {}; padding: {}px {}px; border-radius: {}px; '
            'text-decoration: none;">{}</a>')
    gap = '<span style="font-size: {}px;">&nbsp;</span>'.format(m.px(6))
    nav = gap.join(pill.format(href, SYSTEM, c.button, c.on_button, m.px(3), m.px(8), m.px(4), label)
                   for href, label in (("threads", "‹"), ("new", "+")))
    nw = 2 * (13 * m.k * 0.6 + 2 * m.px(8)) + m.px(6) + m.px(12)
    right_text = "◆ " + agent + "  ●"
    rw = right_w(m, len(right_text), 13) + m.px(8)
    # A panel too narrow for the buttons, a few letters of the name and the
    # agent keeps the agent's dot and drops its name.
    named = m.W - nw - rw >= m.px(70)
    if not named:
        rw = right_w(m, 1, 13) + m.px(8)
    name = fit(title, room(m, m.W - nw - rw - m.px(16), 0, 13))
    left = '<a href="rename" style="color: {}; text-decoration: none;">{}</a>'.format(c.text, nb(name))
    dot = {"connecting": c.on_warn, "busy": c.accent, "failed": c.red, None: c.muted}.get(conn, c.green)
    right = '<span style="color: {};">●</span>'.format(dot)
    if named:
        right = '<span style="color: {};">{}</span>{}{}'.format(c.accent, nb("◆ " + agent), nb("  "), right)
    return '<div style="{} font-size: {}px; color: {}; width: {}px; padding-bottom: {}px; border-bottom: 1px solid {};">{}</div>'.format(
        m.mono, m.px(13), c.muted, m.W, m.px(14), c.rule,
        cell(nw, nav) + cell(m.W - nw - rw, left) + cell(rw, right, "right"))


def button_w(m: Metrics, label: str, size: float = 13) -> float:
    """A button's width: its label in the system font (~0.6em a character)
    and its padding."""
    return len(label) * size * m.k * 0.6 + 2 * m.px(10) + m.px(4)


def header_row(m: Metrics, c: Colors, left: str, left_chars: int, buttons, gap: str) -> str:
    """A list page's header: the title on the left, buttons on the right; in
    a panel too narrow for both on one line, the buttons go on their own row
    under the title (a row that wraps by itself lands out of line)."""
    bw = sum(button_w(m, label) for _, label in buttons) + m.px(12) * (len(buttons) - 1)
    lw = left_chars * m.cw(13) + m.px(16)
    html_buttons = gap.join(b for b, _ in buttons)
    style = '{} font-size: {}px; color: {}; width: {}px; padding-bottom: {}px; border-bottom: 1px solid {};'.format(
        m.mono, m.px(13), c.muted, m.W, m.px(14), c.rule)
    if lw + bw <= m.W:
        return '<div style="{}">{}{}</div>'.format(style, cell(m.W - bw, left), cell(bw, html_buttons, "right"))
    return '<div style="{}"><div>{}</div><div style="padding-top: {}px;">{}</div></div>'.format(
        style, left, m.px(10), html_buttons)


NEEDS_YOU = "⚠ needs you"
WORKING = "working…"


def threads_page(rows: List[Dict], sel: int, query: str, agent: str, c: Colors, m: Metrics) -> str:
    """The thread list: a header with View MCP Servers and + New, then the
    threads grouped by day, the selected one on a grey band."""
    new = ('<a href="new" style="{} background-color: {}; color: {}; padding: {}px {}px; border-radius: {}px; '
           'text-decoration: none;">+&nbsp;New</a>').format(SYSTEM, c.button, c.on_button, m.px(3), m.px(10), m.px(4))
    mcp = ('<a href="mcp" style="{} background-color: {}; color: {}; padding: {}px {}px; border-radius: {}px; '
           'text-decoration: none;">View&nbsp;MCP&nbsp;Servers</a>').format(SYSTEM, c.button, c.on_button, m.px(3), m.px(10), m.px(4))
    left = '<span style="color: {};">{}</span>{}Threads'.format(c.accent, nb("◆ " + agent), nb("  ·  "))
    gap = '<span style="font-size: {}px;">&nbsp;&nbsp;</span>'.format(m.px(8))
    head = header_row(m, c, left, len("◆ " + agent + "  ·  Threads"),
                      [(mcp, "View MCP Servers"), (new, "+ New")], gap)
    parts = [head]
    if not rows:
        msg = "No thread matches “{}”. ⏎ starts a new one with it as the title.".format(query) if query else "No threads yet. ⏎ starts one."
        parts.append('<div style="{} font-size: {}px; color: {}; padding-top: {}px;">{}</div>'.format(
            SYSTEM, m.px(13), c.muted, m.px(24), escape(msg)))
    inner = m.W - 2 * m.px(12)
    group = None
    for n, r in enumerate(rows):
        if r["group"] != group:
            group = r["group"]
            parts.append('<div style="{} font-size: {}px; color: {}; padding: {}px {}px {}px {}px;">{}</div>'.format(
                SYSTEM, m.px(11), c.muted, m.px(16), m.px(4), m.px(6), m.px(4), group))
        trash = trash_icon("thread-del:{}".format(r["index"]), c, m)
        tw = int(round(13.5 * m.k)) + m.px(14)
        # A thread that waits on the user, or works, says so where its time is.
        flag = r.get("flag")
        when, when_color = (flag, c.on_warn if flag == NEEDS_YOU else c.accent) if flag else (r["when"], c.muted)
        when_w = (len(when) + 1) * 11 * m.k * 0.56
        title = fit(r["title"], sys_room(m, inner - when_w - tw - m.px(8), 13.5))
        line1 = (cell(inner - when_w - tw, '<a href="thread:{}" style="color: {}; text-decoration: none;">{}</a>'.format(
            r["index"], c.text, nb(title)))
            + cell(when_w, '<span style="font-size: {}px; color: {};">{}</span>'.format(m.px(11), when_color, nb(when)), "right")
            + cell(tw, trash, "right"))
        snip = '<div style="font-size: {}px; color: {}; padding-top: {}px;"><a href="thread:{}" style="color: {}; text-decoration: none;">{}</a></div>'.format(
            m.px(12), c.prose if n == sel else c.muted, m.px(3), r["index"], c.prose if n == sel else c.muted,
            nb(fit(r["snippet"], sys_room(m, inner, 12))))
        # font-family last: a quoted face cancels the declarations after it.
        meta = '<div style="font-size: {}px; color: {}; padding-top: {}px;{}">{}</div>'.format(
            m.px(11), c.muted, m.px(4), m.mono, nb(fit(r["meta"], room(m, inner, 0, 11))))
        bg = " background-color: {};".format(c.bubble) if n == sel else ""
        parts.append('<div style="{} width: {}px; padding: {}px {}px; border-radius: {}px; font-size: {}px;{}">{}{}{}</div>'.format(
            SYSTEM, inner, m.px(9), m.px(12), m.px(6), m.px(13.5), bg, line1, snip, meta))
    parts.append('<div style="padding-top: {}px; font-size: 1px;">&nbsp;</div>'.format(m.px(20)))
    return '<body style="margin: 0; padding: 0;">{}</body>'.format("".join(parts))


def trash_icon(href: str, c: Colors, m: Metrics, size: float = 13.5) -> str:
    """The delete icon (drawn.icon "trash"), about the text's height, muted;
    drawn at twice the size for a sharp picture."""
    from . import drawn
    s = int(round(size * m.k * 1.05))
    return '<a href="{}"><img src="{}" width="{}" height="{}"></a>'.format(
        href, drawn.icon("trash", c.muted, s * 2, 2.6), s, s)


def switch(on: bool, href: str, c: Colors, m: Metrics, size: float = 13.5) -> str:
    """A toggle switch picture (drawn.toggle), about the text's height so it
    sits level with it; drawn at twice the size for a sharp picture."""
    from . import drawn
    h = int(round(size * m.k * 1.25))
    w = int(round(h * 1.8))
    uri = drawn.toggle(on, c.toggle_on, c.toggle_off, c.knob, c.knob_edge, w * 2, h * 2)
    return '<a href="{}"><img src="{}" width="{}" height="{}"></a>'.format(href, uri, w, h)


def mcp_page(rows: List[Dict], sel: int, query: str, c: Colors, m: Metrics) -> str:
    """The MCP servers: Sublime's own tools, then yours, each with its state
    and Enable/Disable, Edit, Delete; ‹ goes back to the threads."""
    btn = ('<a href="{href}" style="{sys} background-color: {bg}; color: {fg}; padding: {py}px {px}px; '
           'border-radius: {r}px; text-decoration: none;">{label}</a>')
    common = dict(sys=SYSTEM, bg=c.button, fg=c.on_button, py=m.px(3), px=m.px(10), r=m.px(4))
    back = btn.format(href="threads", label="‹", **dict(common, px=m.px(8)))
    left = '{}{}<span style="color: {};">{}</span>{}MCP servers'.format(back, nb("  "), c.accent, nb("◆ acp"), nb("  ·  "))
    add = btn.format(href="mcp-add", label="+&nbsp;Add", **common)
    head = header_row(m, c, left, len("‹   ◆ acp  ·  MCP servers") + 2, [(add, "+ Add")], "")
    parts = [head, '<div style="{} font-size: {}px; color: {}; padding: {}px {}px {}px {}px;">{}</div>'.format(
        SYSTEM, m.px(11.5), c.muted, m.px(12), m.px(4), m.px(4), m.px(4),
        "Given to every new session. Changes apply to the next session started.")]
    if not rows:
        parts.append('<div style="{} font-size: {}px; color: {}; padding-top: {}px;">{}</div>'.format(
            SYSTEM, m.px(13), c.muted, m.px(16), escape("No server matches “{}”.".format(query) if query else "")))
    inner = m.W - 2 * m.px(12)
    gap = '<span style="font-size: {}px;">&nbsp;&nbsp;</span>'.format(m.px(8))
    for n, r in enumerate(rows):
        on = r["enabled"]
        i = r["key"]
        sw = int(round(13.5 * m.k * 1.25 * 1.8)) + m.px(6)
        title = fit(r["name"], sys_room(m, inner - sw - m.px(8), 13.5))
        line1 = cell(inner - sw, '<span style="color: {};">{}</span>'.format(c.text if on else c.muted, nb(title))) + cell(
            sw, switch(on, "mcp-toggle:{}".format(i), c, m), "right")
        line2 = '<div style="font-size: {}px; color: {}; padding-top: {}px;{}">{}</div>'.format(
            m.px(11.5), c.muted, m.px(3), m.mono, nb(fit(r["summary"], room(m, inner, 0, 11.5))))
        if r.get("builtin"):
            line3 = '<div style="font-size: {}px; color: {}; padding-top: {}px;">{}</div>'.format(
                m.px(11.5), c.muted, m.px(6), nb("built in"))
        else:
            buttons = [btn.format(href="mcp-edit:{}".format(i), label="Edit", **common),
                       btn.format(href="mcp-del:{}".format(i), label="Delete", **common)]
            line3 = '<div style="font-size: {}px; padding-top: {}px; padding-bottom: {}px;">{}</div>'.format(
                m.px(12), m.px(10), m.px(2), gap.join(buttons))
        bg = " background-color: {};".format(c.bubble) if n == sel else ""
        parts.append('<div style="padding-top: {}px;"><div style="{} width: {}px; padding: {}px {}px; border-radius: {}px; font-size: {}px;{}">{}{}{}</div></div>'.format(
            m.px(4), SYSTEM, inner, m.px(10), m.px(12), m.px(6), m.px(13.5), bg, line1, line2, line3))
    parts.append('<div style="padding-top: {}px; font-size: 1px;">&nbsp;</div>'.format(m.px(20)))
    return '<body style="margin: 0; padding: 0;">{}</body>'.format("".join(parts))


BODY = '<body style="margin: 0; padding: 0;">{}</body>'


def page_parts(thread: Dict, agent: str, cwd: str, c: Colors, m: Metrics, cache: Optional[Dict] = None) -> List[str]:
    """The thread as the panel's phantoms, top to bottom: the header, each
    message, the chips over the box.

    A phantom a message, so a streamed chunk replaces the one message it
    belongs to and the rest stay as they are (chat.Panel.show_parts).
    `cache` holds each message's HTML by its number and everything it
    holds: a message that did not change is not rendered again, and comes
    out the very same string, which is how it is known not to have changed.
    The cache is the caller's, emptied when the colors, the sizes or the
    thread change; what this draw did not use is dropped from it."""
    cache = cache if cache is not None else {}
    parts = [BODY.format(chat_header(thread["title"], agent, c, m, thread.get("conn", "ready" if "verb" in str(thread.get("messages")) else None)))]
    msgs = thread["messages"]
    for msg in msgs:
        if msg["kind"] == "agent":
            msg["who"] = agent.lower()
    if not msgs:
        parts.append(BODY.format('<div style="{} font-size: {}px; color: {}; padding-top: {}px;">{}</div>'.format(
            SYSTEM, m.px(13.5), c.muted, m.px(16),
            {"connecting": "Starting {}…".format(agent), "failed": "{} is not connected. Send a message to try again.".format(agent)}.get(
                thread.get("conn"), "New thread with {}. Ask anything; @ adds a file, / runs a command.".format(agent)))))
    # Only the last error can be tried again, while the agent is not at work.
    for i, msg in enumerate(msgs):
        if msg["kind"] == "notice":
            msg["retry"] = (msg.get("tone") == "error" and i == len(msgs) - 1 and thread.get("conn") != "busy"
                            and any(x["kind"] == "user" for x in msgs))
    used = {}
    for i, msg in enumerate(msgs):
        held = repr(sorted(msg.items(), key=lambda kv: kv[0]))
        # after a tool call, a tool call sits closer: part of what it is drawn from
        key = (i, len(held), hash(held), i > 0 and msgs[i - 1]["kind"] == "tool" and not msgs[i - 1].get("diffs"))
        html = cache.get(key)
        if html is None:
            # Tool calls one after another read as a group: close together.
            run = i > 0 and msg["kind"] == "tool" and msgs[i - 1]["kind"] == "tool" \
                and not msg.get("diffs") and not msgs[i - 1].get("diffs")
            top = 16 if i == 0 else 4 if run else 14
            html = BODY.format('<div style="padding-top: {}px;">{}</div>'.format(m.px(top), RENDER[msg["kind"]](msg, c, m, i)))
        used[key] = html
        parts.append(html)
    cache.clear()
    cache.update(used)
    # The chips, then the input box, which starts on the next line.
    parts.append(BODY.format('<div style="padding-top: {}px;">{}</div>'.format(m.px(20), chips(thread, c, m))))
    return parts


def page(thread: Dict, agent: str, cwd: str, c: Colors, m: Metrics) -> str:
    """The whole thread as one document (page_parts, joined)."""
    inner = [p[len(BODY.split("{}")[0]):-len(BODY.split("{}")[1])] for p in page_parts(thread, agent, cwd, c, m)]
    return BODY.format("".join(inner))


def hint(thread: Dict, c: Colors, m: Metrics, mode: str = "chat", spinner=None) -> str:
    """The line under the box: the keys, or while the panel waits on the
    agent, a spinner with what it waits for (and how to stop it)."""
    if spinner:
        glyph, label = spinner
        return ('<body style="margin: 0; padding: 0;"><div style="{} font-size: {}px; color: {}; padding-top: {}px; '
                'padding-bottom: {}px;"><span style="color: {}; font-size: {}px;">{}</span>{}{}{}<span style="color: {};">{}</span></div></body>').format(
            SYSTEM, m.px(11.5), c.prose, m.px(8), m.px(14), c.accent, m.px(13), glyph, nb("  "),
            escape(label), nb("     "), c.muted, nb("⌘. stop"))
    if mode == "threads":
        text = "↑↓ move   ⏎ open   ⌘⌫ delete   ⌥T back"
    elif mode == "mcp":
        text = "↑↓ move   ⏎ on/off   ⌘⌫ delete   esc back"
    else:
        text = "⏎ send   ⇧⏎ newline   @ file   / command   ⌥T threads"
    return '<body style="margin: 0; padding: 0;"><div style="{} font-size: {}px; color: {}; padding-top: {}px; padding-bottom: {}px;">{}</div></body>'.format(
        SYSTEM, m.px(11), c.muted, m.px(8), m.px(14), nb(text))
