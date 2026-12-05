"""
The Merge tab: a conflicted file, resolved conflict by conflict.

Two layouts, toggled from the toolbar:

- 3-way: Current | Result | Incoming, three views side by side (selected tabs
  share the group, each keeps the file's syntax colors).  Rows stay level
  across the three; a conflict has an arrow on each side: -> takes the
  current text into the result, <- the incoming one.
- Inline: one view; each conflict shows its current lines and its incoming
  lines, with Accept current and Accept incoming above them.

The toolbar: the layout toggle, Accept all current, Accept all incoming, the
previous and next conflict, "1 of 2 conflicts left", Open file and Apply.
Apply writes the result to the file (a conflict still open keeps its
markers) and stages the file once no conflict is left.

    git_tab_merge {"path": "src/app.py"}
"""
from __future__ import annotations
import os
import re
from html import escape
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

import sublime
from sublime_plugin import EventListener, WindowCommand

from . import actions, drawn
from .history import CHAR, Colors, cell, fit, font_css, hide_minimap, nb, px
from .runner import Git, repo_for_window
from .scheme import diff_syntax, scheme_with_rules

__all__ = (
    "git_tab_merge",
    "GitTabMergeListener",
)

SETTING = "git_tab.merge"
SIDE_SETTING = "git_tab.merge_side"
ICON = 17.0
CURRENT, INCOMING, OPEN = "current", "incoming", "open"   # scheme.py's TINTS


# The file

class Conflict(NamedTuple):
    ours: List[str]
    theirs: List[str]
    ours_label: str
    theirs_label: str


Segment = object   # a List[str] of plain lines, or a Conflict


def parse(text: str) -> List[Segment]:
    """Plain lines and conflicts, in order.  A diff3 base section is dropped."""
    out: List[Segment] = []
    plain: List[str] = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("<<<<<<<"):
            j = i + 1
            ours: List[str] = []
            theirs: List[str] = []
            part = "ours"
            end = None
            while j < len(lines):
                l = lines[j]
                if l.startswith("|||||||") and part == "ours":
                    part = "base"
                elif l.startswith("=======") and part in ("ours", "base"):
                    part = "theirs"
                elif l.startswith(">>>>>>>") and part == "theirs":
                    end = j
                    break
                elif part == "ours":
                    ours.append(l)
                elif part == "theirs":
                    theirs.append(l)
                j += 1
            if end is not None:
                if plain:
                    out.append(plain)
                    plain = []
                out.append(Conflict(ours, theirs, line[7:].strip() or "current", lines[end][7:].strip() or "incoming"))
                i = end + 1
                continue
        plain.append(line)
        i += 1
    if plain:
        out.append(plain)
    return out


# Opening

controllers: Dict[int, "Merge"] = {}     # the Result view (the tab) -> its merge
sides: Dict[int, "Merge"] = {}           # the Current and Incoming views -> their merge


def open_merge(window: sublime.Window, repo: str, group: int, path: str) -> None:
    for v in window.views():
        c = controllers.get(v.id())
        if c and c.path == path and c.repo == repo:
            window.focus_view(v)
            c.show()
            return
    window.focus_group(group)
    view = window.new_file()
    c = Merge(window, view, repo, path)
    controllers[view.id()] = c
    c.load()


class git_tab_merge(WindowCommand):
    """The Merge tab for a conflicted file of the window's repository."""

    def run(self, path: str = "") -> None:
        repo = repo_for_window(self.window)
        if not repo or not path:
            sublime.status_message("Not in a git repository" if not repo else "Which file?")
            return
        open_merge(self.window, repo, self.window.active_group(), path)


class GitTabMergeListener(EventListener):
    def on_close(self, view: sublime.View) -> None:
        c = controllers.pop(view.id(), None)
        if c:
            for side in (c.left, c.right):
                if side and side.is_valid():
                    sides.pop(side.id(), None)
                    side.close()
            sublime.set_timeout(c._restore, 20)
            return
        owner = sides.pop(view.id(), None)
        if owner and owner.view.is_valid() and owner.three_way:
            # A side closed by hand: back to the inline layout.
            owner.left = owner.right = None
            owner.three_way = False
            sublime.set_timeout(owner.draw, 10)


def setup(view: sublime.View, repo: str, path: str, pad: int, ready: Optional[Callable[[], None]] = None) -> None:
    s = view.settings()
    for key, value in {
        "line_numbers": False, "gutter": False, "margin": 0, "fold_buttons": False, "word_wrap": False,
        "highlight_line": False, "scroll_past_end": False, "rulers": [], "draw_white_space": "none",
        "spell_check": False, "line_padding_top": 0, "line_padding_bottom": pad, "git_tab.pad": pad,
        "translate_tabs_to_spaces": True, "tab_size": 4, "mini_diff": False, "show_definitions": False,
        "auto_complete": False, "draw_minimap_border": False, "git_tab.repo": repo, "repl": True,
    }.items():
        s.set(key, value)
    scheme = scheme_with_rules(view)
    if scheme:
        s.set("color_scheme", scheme)
    # The file's syntax inside the Changes one (scheme.py): its tints are
    # the scheme's, so the syntax keeps its colors under them.
    syntax_path = diff_syntax(sublime.find_syntax_for_file(path))

    def assign() -> None:
        sx = sublime.syntax_from_path(syntax_path)
        if sx:
            if view.settings().get("syntax") != syntax_path:
                view.assign_syntax(sx)
                # A syntax that loads after the first drawing takes its
                # phantoms with it: draw again.
                if ready:
                    sublime.set_timeout(ready, 150)
        elif view.is_valid():
            sublime.set_timeout(assign, 200)
    assign()
    view.set_scratch(True)
    view.set_read_only(True)


# The tab

class Row(NamedTuple):
    text: str
    number: int          # 0: no number (a filler)
    tint: str            # "", "current", "incoming", "open"


class Merge:
    def __init__(self, window: sublime.Window, view: sublime.View, repo: str, path: str) -> None:
        self.window = window
        self.view = view               # the Result in 3-way, the whole merge inline
        self.repo = repo
        self.path = path
        self.segments: List[Segment] = []
        self.ours_name, self.theirs_name = "current", "incoming"
        self.choice: Dict[int, str] = {}   # segment index -> "ours" | "theirs"
        self.three_way = bool(sublime.load_settings("Git.sublime-settings").get("merge_three_way", True))
        self.left: Optional[sublime.View] = None
        self.right: Optional[sublime.View] = None
        self.links: Dict[str, Callable[[], None]] = {}
        self.phantoms: Dict[int, sublime.PhantomSet] = {}
        self.anchors: List[int] = []      # the line above each conflict, for the arrows
        self.syncing = False
        self.last_y: Tuple[float, ...] = ()
        self.width = 0
        self.widths: Tuple[int, ...] = ()
        self.rescheming = False
        prefs = sublime.load_settings("Preferences.sublime-settings")
        self.pad = int(prefs.get("line_padding_top", 0) or 0) + int(prefs.get("line_padding_bottom", 0) or 0)
        view.settings().set(SETTING, True)
        setup(view, repo, path, self.pad, lambda: self.draw(keep_position=True))
        view.set_name("Merge: " + os.path.basename(path))

    # Reading and writing

    def load(self) -> None:
        try:
            with open(os.path.join(self.repo, self.path), encoding="utf-8", errors="replace", newline="") as fh:
                text = fh.read()
        except OSError as e:
            sublime.error_message("Git: cannot read {}: {}".format(self.path, e))
            return
        self.newline = "\r\n" if "\r\n" in text else "\n"
        self.segments = parse(text.replace("\r\n", "\n"))
        self.ours_name, self.theirs_name = self._names()
        self.choice = {}
        self.show()

    def _names(self) -> Tuple[str, str]:
        """The two sides as branch names: the branch checked out, and what is
        coming in (a merge's, rebase's, cherry-pick's or revert's head).  The
        conflict markers' own labels when git cannot name them."""
        git = Git(self.repo)
        first = next((s for s in self.segments if isinstance(s, Conflict)), None)
        ours = git.run("rev-parse", "--abbrev-ref", "HEAD").strip()
        if not ours or ours == "HEAD":
            ours = git.run("rev-parse", "--short", "HEAD").strip()
        theirs = ""
        for head in ("MERGE_HEAD", "REBASE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
            sha = git.run("rev-parse", "-q", "--verify", head).strip()
            if sha:
                theirs = git.run("name-rev", "--name-only", "--exclude=tags/*", sha).strip()
                theirs = re.sub(r"^remotes/", "", theirs)
                if not theirs or theirs == "undefined":
                    theirs = sha[:8]
                break
        if not ours and first:
            ours = first.ours_label
        if not theirs and first:
            theirs = first.theirs_label
        return ours or "current", theirs or "incoming"

    def conflicts(self) -> List[int]:
        return [i for i, s in enumerate(self.segments) if isinstance(s, Conflict)]

    def open_conflicts(self) -> List[int]:
        return [i for i in self.conflicts() if i not in self.choice]

    def result_text(self, keep_open: bool = True) -> str:
        out: List[str] = []
        for i, seg in enumerate(self.segments):
            if not isinstance(seg, Conflict):
                out += seg
            elif i in self.choice:
                out += seg.ours if self.choice[i] == "ours" else seg.theirs
            elif keep_open:
                out += ["<<<<<<< " + seg.ours_label] + seg.ours + ["======="] + seg.theirs + [">>>>>>> " + seg.theirs_label]
        return self.newline.join(out)

    def choose(self, index: int, side: str) -> None:
        if self.choice.get(index) == side:
            # The arrow of the side already taken: undo it.
            self.choice.pop(index)
            self.draw(keep_position=True)
            return
        self.choice[index] = side
        self.draw(keep_position=True)

    def choose_all(self, side: str) -> None:
        for i in self.conflicts():
            self.choice[i] = side
        self.draw(keep_position=True)

    def apply(self) -> None:
        left = len(self.open_conflicts())
        try:
            with open(os.path.join(self.repo, self.path), "w", encoding="utf-8", newline="") as fh:
                fh.write(self.result_text())
        except OSError as e:
            sublime.error_message("Git: cannot write {}: {}".format(self.path, e))
            return
        if left:
            sublime.status_message("Saved; {} conflict{} still open".format(left, "" if left == 1 else "s"))
            actions.refresh(self.window, self.repo)
            return
        actions.stage(self.window, self.repo, [self.path])
        sublime.status_message("Resolved and staged " + self.path)
        self._restore()
        sublime.set_timeout(self.view.close, 50)

    # Layout

    LAYOUT_KEY = "git_tab.merge_layout"

    def _maximize(self) -> None:
        """3-way takes the whole window: the other columns (the Git panel's)
        shrink to nothing.  Their views stay where they are; _restore puts the
        layout back."""
        w = self.window
        if w.num_groups() < 2 or w.settings().get(self.LAYOUT_KEY):
            return
        layout = w.layout()
        group = w.get_view_index(self.view)[0]
        x1, _, x2, _ = layout["cells"][group]
        n = len(layout["cols"])
        tiny = 0.0005
        cols = []
        for i in range(n):
            if i <= x1:
                cols.append(i * tiny)
            elif i >= x2:
                cols.append(1 - (n - 1 - i) * tiny)
            else:
                cols.append(x1 * tiny + (1 - x1 * tiny - (n - 1 - x2) * tiny) * (i - x1) / (x2 - x1))
        w.settings().set(self.LAYOUT_KEY, layout)
        w.set_layout({"cols": cols, "rows": layout["rows"], "cells": layout["cells"]})

    def _restore(self) -> None:
        w = self.window
        saved = w.settings().get(self.LAYOUT_KEY)
        if saved:
            w.settings().erase(self.LAYOUT_KEY)
            if w.num_groups() == len(saved["cells"]):
                w.set_layout(saved)

    def back(self) -> None:
        """Out of 3-way: the inline view, the Git panel back."""
        self.set_three_way(False)

    def set_three_way(self, on: bool) -> None:
        self.three_way = on
        sublime.load_settings("Git.sublime-settings").set("merge_three_way", on)
        sublime.save_settings("Git.sublime-settings")
        if not on:
            for side in (self.left, self.right):
                if side and side.is_valid():
                    sides.pop(side.id(), None)
                    side.close()
            self.left = self.right = None
            self._restore()
        self.show()

    def show(self) -> None:
        hide_minimap(self.window)
        if not self.syncing:
            self.syncing = True
            self.last_y = ()
            sublime.set_timeout(self._sync, 120)
        if self.three_way:
            self._maximize()
        self.draw()
        if self.three_way and self.left and self.right:
            self.window.select_sheets([self.left.sheet(), self.view.sheet(), self.right.sheet()])
        self.window.focus_view(self.view)
        sublime.set_timeout(lambda: self.view.set_viewport_position((0, 0), False), 60)

    def _side(self, which: str) -> sublime.View:
        v = self.left if which == "left" else self.right
        if v and v.is_valid():
            return v
        w = self.window
        group, index = w.get_view_index(self.view)
        w.focus_group(group)
        v = w.new_file()
        w.set_view_index(v, group, index if which == "left" else index + 1)
        setup(v, self.repo, self.path, self.pad, lambda: self.draw(keep_position=True))
        v.settings().set(SIDE_SETTING, True)
        v.set_name(self.ours_name if which == "left" else self.theirs_name)
        sides[v.id()] = self
        if which == "left":
            self.left = v
        else:
            self.right = v
        return v

    # Drawing helpers

    def col(self) -> Colors:
        return Colors(self.view)

    @property
    def k(self) -> float:
        return (self.view.em_width() or CHAR) / CHAR

    def tint(self, name) -> str:
        """scheme.py's tint `name` (or a (color, alpha) pair), mixed over the page."""
        col = self.col()
        bg = drawn.hex_rgb(col.bg)
        if isinstance(name, str):
            from .scheme import TINTS
            base, alpha = TINTS[name]
            c, t = col.base[base], alpha / 255
        else:
            c, t = drawn.hex_rgb(name[0]), name[1]
        return "#" + "".join("{:02x}".format(int(round(a * t + b * (1 - t)))) for a, b in zip(c, bg))

    def href(self, fn: Callable[[], None]) -> str:
        key = str(len(self.links))
        self.links[key] = fn
        return key

    def _navigate(self, href: str) -> None:
        fn = self.links.get(href)
        if fn:
            sublime.set_timeout(fn)

    def img(self, name: str, color: str, size: float = ICON) -> str:
        s = px(size * self.k)
        return '<img src="{}" width="{}" height="{}">'.format(drawn.icon(name, color, s * 2, 2.6), s, s)

    def icon(self, name: str, title: str, fn: Callable[[], None], active: bool = False) -> str:
        col = self.col()
        bg = " background-color: {};".format(col.active) if active else ""
        return ('<a href="{}" title="{}" style="text-decoration: none; padding: {}px {}px; border-radius: {}px;{}">{}</a>'
                .format(self.href(fn), escape(title, quote=True), px(3 * self.k), px(5 * self.k), px(4 * self.k), bg,
                        self.img(name, col.strong)))

    def button(self, label: str, fn: Callable[[], None], kind: str = "soft", title: str = "") -> str:
        col = self.col()
        bg, fg = {"primary": (col.primary, col.on_primary)}.get(kind, (col.soft, col.on_soft))
        return ('<a href="{}" title="{}" style="text-decoration: none; color: {}; background-color: {}; border: 1px solid {};'
                ' border-radius: {}px; padding: {}px {}px;">{}</a>'.format(
                    self.href(fn), escape(title or label, quote=True), fg, bg, bg, px(4 * self.k), px(3 * self.k),
                    px(8 * self.k), nb(label)))

    def btn_w(self, label: str) -> float:
        """The width a button with `label` takes."""
        return (len(label) + 1) * (self.view.em_width() or CHAR) + 2 * px(8 * self.k) + 2

    def accept_all_label(self, side: str, room: float) -> str:
        """"Accept all <branch>" in `room` px: the name cut to fit, then "All
        <branch>", then "All current" / "All incoming"."""
        name = self.ours_name if side == "ours" else self.theirs_name
        em = self.view.em_width() or CHAR
        chars = int((room - 2 * px(8 * self.k) - 2) / em) - 1
        for prefix in ("Accept all ", "All "):
            if chars - len(prefix) >= min(len(name), 8):
                return prefix + fit(name, chars - len(prefix))
        return "All current" if side == "ours" else "All incoming"

    def body(self, view: sublime.View, inner: str) -> str:
        return ('<body style="margin: 0; padding: 0; background-color: transparent;' + font_css(view)
                + '">{}</body>').format(inner)

    # Drawing

    def draw(self, keep_position: bool = False) -> None:
        if not self.view.is_valid():
            return
        self.links = {}
        position = self.view.viewport_position()
        if self.three_way:
            self._draw_three()
        else:
            self._draw_inline()
        if keep_position:
            self.view.set_viewport_position(position, False)
            for side in (self.left, self.right):
                if side and side.is_valid():
                    side.set_viewport_position(position, False)

    def _gutter(self, view: sublime.View, number: int, tint: str, nw: int) -> str:
        col = self.col()
        em = view.em_width() or CHAR
        bg = {"current": self.tint(CURRENT), "incoming": self.tint(INCOMING), "open": self.tint(OPEN)}.get(tint, "")
        return ('<a href="{h}" style="display: block; text-decoration: none; width: {w}px; color: {fg};'
                ' padding-bottom: {pb}px; border-right: 1px solid {line};{bg}">{n}</a>').format(
            h=self.href(lambda n=number: number and actions.open_file(self.window, self.repo, self.path, n)),
            w=px((nw + 3) * em), fg=col.muted, pb=self.pad, line=col.border,
            bg=" background-color: {};".format(bg) if bg else "",
            n=cell((nw + 2) * em, nb(str(number) if number else ""), "right"))

    def _fill(self, view: sublime.View, rows: List[Optional[Row]], blocks: Dict[int, List[str]], toolbar: str) -> None:
        """Put `rows` in `view`: line 0 a blank for the toolbar, then the rows,
        each with its numbers before it, tinted; `blocks` go under their line."""
        em = view.em_width() or CHAR
        W = int(view.viewport_extent()[0])
        nw = max(2, len(str(max([r.number for r in rows if r] + [9]))))
        cols = max(10, int((W - px((nw + 4) * em)) / em) - 1)
        # Each line starts with its marker (scheme.py's syntax): the tint is
        # the scheme's, under the syntax colors.
        markers = {"": " ", "current": "<", "incoming": ">", "open": "!"}
        text = [" "]
        for r in rows:
            if r is None:
                continue
            text.append(markers[r.tint] + r.text.expandtabs(4))
        view.run_command("git_tab_changes_replace", {"text": "\n".join(text)})
        for name in ("current", "incoming", "open"):
            view.erase_regions("git_tab_merge_" + name)
        out = [sublime.Phantom(sublime.Region(0), self.body(view, toolbar), sublime.LAYOUT_INLINE, self._navigate)]
        line = 1
        for r in rows:
            if r is None:
                continue
            out.append(sublime.Phantom(sublime.Region(view.text_point(line, 0)),
                                       self.body(view, self._gutter(view, r.number, r.tint, nw)),
                                       sublime.LAYOUT_INLINE, self._navigate))
            line += 1
        for at, htmls in blocks.items():
            out.append(sublime.Phantom(sublime.Region(view.line(view.text_point(at, 0)).end()),
                                       self.body(view, "".join(htmls)), sublime.LAYOUT_BLOCK, self._navigate))
        ps = self.phantoms.get(view.id())
        if ps is None:
            ps = self.phantoms[view.id()] = sublime.PhantomSet(view, "git_tab_merge")
        ps.update(out)

    def _bar(self, view: sublime.View, inner_left: str, inner_right: str = "", right_w: int = 0) -> str:
        col = self.col()
        k = self.k
        W = int(view.viewport_extent()[0]) - 2
        return ('<div style="width: {w}px; padding: {p}px 0 {p}px {pl}px; background-color: {bg};'
                ' border-bottom: 1px solid {line};">{l}{r}</div>').format(
            w=W - px(8 * k), p=px(6 * k), pl=px(8 * k), bg=col.button_bg, line=col.border,
            l=cell(W - right_w - px(20 * k), inner_left), r=cell(right_w, inner_right, "right") if right_w else "")

    def _label(self, view: sublime.View, text: str) -> str:
        col = self.col()
        k = self.k
        return '<div style="padding: {}px {}px; color: {}; border-bottom: 1px solid {};">{}</div>'.format(
            px(4 * k), px(8 * k), col.muted, col.border, nb(text))

    def _summary(self) -> str:
        col = self.col()
        conflicts = self.conflicts()
        left = self.open_conflicts()
        if not conflicts:
            text = "no conflicts"
        elif not left:
            text = "all {} resolved".format(len(conflicts))
        else:
            at = self._current_conflict()
            n = (left.index(at) + 1) if at in left else 1
            text = "{} of {} conflict{} left".format(n, len(left), "" if len(left) == 1 else "s")
        return '<span style="color: {};">{}</span>'.format(col.muted, nb(text))

    def _toggles(self) -> str:
        return (self.icon("unified", "Inline", lambda: self.set_three_way(False), active=not self.three_way)
                + self.icon("columns", "3-way", lambda: self.set_three_way(True), active=self.three_way))

    def _nav(self) -> str:
        return self.icon("up", "Previous conflict", lambda: self.jump(-1)) + self.icon("down", "Next conflict",
                                                                                   lambda: self.jump(1))

    def _actions_right(self) -> Tuple[str, int]:
        em = self.view.em_width() or CHAR
        k = self.k
        labels = [("Open file", lambda: actions.open_file(self.window, self.repo, self.path)),
                  ("Apply", self.apply)]
        html = "&nbsp;".join(self.button(l, fn, "primary" if l == "Apply" else "soft") for l, fn in labels)
        return html, int(sum((len(l) + 1) * em + 2 * px(8 * k) + 2 for l, _ in labels))

    def _accept_all(self) -> str:
        return (self.button("Accept all current", lambda: self.choose_all("ours")) + "&nbsp;"
                + self.button("Accept all incoming", lambda: self.choose_all("theirs")))

    # 3-way

    def _draw_three(self) -> None:
        left, right = self._side("left"), self._side("right")
        panes: Dict[str, List[Optional[Row]]] = {"l": [], "m": [], "r": []}
        blocks: Dict[str, Dict[int, List[str]]] = {"l": {}, "m": {}, "r": {}}
        nums = {"l": 1, "m": 1, "r": 1}
        self.anchors = []
        col = self.col()
        k = self.k

        def add(side: str, text: str, tint: str, numbered: bool = True) -> None:
            panes[side].append(Row(text, nums[side] if numbered else 0, tint))
            if numbered:
                nums[side] += 1

        labels = {"l": self.ours_name + " · current", "m": "Result", "r": self.theirs_name + " · incoming"}
        view_of = {"l": left, "m": self.view, "r": right}
        for i, seg in enumerate(self.segments):
            if not isinstance(seg, Conflict):
                for line in seg:
                    for side in "lmr":
                        add(side, line, "")
                continue
            at = len(panes["m"])          # the line above (0 is the toolbar's)
            self.anchors.append(at)
            chosen = self.choice.get(i)
            result = seg.ours if chosen == "ours" else seg.theirs if chosen == "theirs" else []
            height = max(len(seg.ours), len(seg.theirs), len(result), 1)
            # The side taken loses its tint: what it gave is in the result now.
            left_tint = "" if chosen == "ours" else "current"
            right_tint = "" if chosen == "theirs" else "incoming"
            for n in range(height):
                if n < len(seg.ours):
                    add("l", seg.ours[n], left_tint)
                else:
                    add("l", "", left_tint, False)
                if n < len(seg.theirs):
                    add("r", seg.theirs[n], right_tint)
                else:
                    add("r", "", right_tint, False)
                if n < len(result):
                    add("m", result[n], "current" if chosen == "ours" else "incoming")
                else:
                    add("m", "", "open" if chosen is None else "", False)
            # The arrows, one row above the conflict on each side; the result
            # gets a row as tall, so the three stay level.
            W = {s: int(v.viewport_extent()[0]) - 2 for s, v in (("l", left), ("m", self.view), ("r", right))}
            row = '<div style="width: {w}px; padding: {p}px {pr}px {p}px {pl}px; text-align: {a};">{i}</div>'
            blocks["l"].setdefault(at, []).append(row.format(
                w=W["l"] - px(16 * k), p=px(2 * k), pl=px(8 * k), pr=px(8 * k), a="right",
                i=self.icon("right", "Take " + self.ours_name, lambda i=i: self.choose(i, "ours"),
                            active=chosen == "ours")))
            blocks["r"].setdefault(at, []).append(row.format(
                w=W["r"] - px(16 * k), p=px(2 * k), pl=px(8 * k), pr=px(8 * k), a="left",
                i=self.icon("left", "Take " + self.theirs_name, lambda i=i: self.choose(i, "theirs"),
                            active=chosen == "theirs")))
            blocks["m"].setdefault(at, []).append(row.format(
                w=W["m"] - px(16 * k), p=px(2 * k), pl=px(8 * k), pr=px(8 * k), a="center",
                # As tall as the arrows beside it: an icon padded as they are, the
                # undo once a side is taken, else an empty one.
                i=(self.icon("discard", "Undo: open the conflict again", lambda i=i: self.undo(i))
                   if chosen is not None else
                   '<span style="padding: {}px {}px;">{}</span>'.format(px(3 * k), px(5 * k), self.img("blank", col.bg)))))
        for side in "lmr":
            pane_chars = int((int(view_of[side].viewport_extent()[0]) - px(20 * k)) / (self.view.em_width() or CHAR))
            blocks[side].setdefault(0, []).insert(0, self._label(self.view, fit(labels[side], max(8, pane_chars))))

        # The toolbar, split across the three: the toggle and Accept all on the
        # left, the conflicts in the middle, Open file and Apply on the right.
        # Each side's own Accept all sits on its side: the current one with
        # the layout toggle on the left, the incoming one with Apply on the right.
        em = self.view.em_width() or CHAR
        icon_w = px(ICON * k) + 2 * px(5 * k)
        pane = {s: int(v.viewport_extent()[0]) - px(28 * k) for s, v in (("l", left), ("r", right))}
        all_ours = self.accept_all_label(
            "ours", pane["l"] - self.btn_w("← Back") - 2 * icon_w - 4 * em)
        all_theirs = self.accept_all_label(
            "theirs", pane["r"] - icon_w - self.btn_w("Apply") - 3 * em)
        right_html = (self.button(all_theirs, lambda: self.choose_all("theirs"),
                                  title="Accept all " + self.theirs_name) + "&nbsp;"
                      + self.icon("file", "Open the file", lambda: actions.open_file(self.window, self.repo, self.path))
                      + "&nbsp;" + self.button("Apply", self.apply, "primary"))
        right_w = int(self.btn_w(all_theirs) + icon_w + self.btn_w("Apply") + 2 * em)
        bars = {
            "l": self._bar(left, self.button("← Back", self.back) + "&nbsp;&nbsp;" + self._toggles() + "&nbsp;&nbsp;"
                           + self.button(all_ours, lambda: self.choose_all("ours"), title="Accept all " + self.ours_name)),
            "m": self._bar(self.view, self._nav() + "&nbsp;&nbsp;" + self._summary()),
            "r": self._bar(right, "", right_html, right_w),
        }
        for side, view in (("l", left), ("m", self.view), ("r", right)):
            self._fill(view, panes[side], blocks[side], bars[side])
        self.window.select_sheets([left.sheet(), self.view.sheet(), right.sheet()])
        self.window.focus_view(self.view)
        if not self.syncing:
            self.syncing = True
            self.last_y = ()
            sublime.set_timeout(self._sync, 30)

    def _sync(self) -> None:
        """Every 30 ms while the tab is open: draw again when a pane's width
        changes (the window or a group resized) and, in 3-way, scroll the
        three together."""
        if not self.view.is_valid():
            self.syncing = False
            return
        views = [v for v in (self.left, self.view, self.right) if v and v.is_valid()]
        if not self.three_way or len(views) < 3:
            widths = (int(self.view.viewport_extent()[0]),)
            if widths != self.widths:
                self.widths = widths
                self.draw(keep_position=True)
            sublime.set_timeout(self._sync, 120)
            return
        ys = tuple(v.viewport_position()[1] for v in views)
        if self.last_y and ys != self.last_y:
            moved = next(i for i, y in enumerate(ys) if y != self.last_y[i])
            y = ys[moved]
            for v in views:
                if v.viewport_position()[1] != y:
                    v.set_viewport_position((v.viewport_position()[0], y), False)
            ys = tuple(y for _ in views)
        self.last_y = ys
        widths = tuple(int(v.viewport_extent()[0]) for v in views)
        if widths != self.widths:
            # The panes get their widths only once they are laid out side by side.
            self.widths = widths
            self.draw(keep_position=True)
        sublime.set_timeout(self._sync, 30)

    # Inline

    def _draw_inline(self) -> None:
        rows: List[Optional[Row]] = []
        blocks: Dict[int, List[str]] = {}
        self.anchors = []
        n = 1
        col = self.col()
        k = self.k
        W = int(self.view.viewport_extent()[0]) - 2
        for i, seg in enumerate(self.segments):
            if not isinstance(seg, Conflict):
                for line in seg:
                    rows.append(Row(line, n, ""))
                    n += 1
                continue
            at = len(rows)
            self.anchors.append(at)
            chosen = self.choice.get(i)
            if chosen is None:
                # Each name gets what is left of the row, half each.
                each = max(6, int((W - px(40 * k)) / (self.view.em_width() or CHAR) / 2) - 10)
                buttons = (self.button("Accept " + fit(self.ours_name, each), lambda i=i: self.choose(i, "ours"),
                                       title="Accept " + self.ours_name) + "&nbsp;"
                           + self.button("Accept " + fit(self.theirs_name, each), lambda i=i: self.choose(i, "theirs"),
                                         title="Accept " + self.theirs_name))
                # The note gets what the buttons leave; none if that is too little.
                em = self.view.em_width() or CHAR
                left_px = W - px(16 * k) - self.btn_w("Accept " + fit(self.ours_name, each)) \
                    - self.btn_w("Accept " + fit(self.theirs_name, each)) - 3 * em
                text = "{} is current · {} is incoming".format(self.ours_name, self.theirs_name)
                room = int(left_px / em)
                note = ('&nbsp;&nbsp;<span style="color: {};">{}</span>'.format(col.muted, nb(fit(text, room)))
                        if room >= 16 else "")
                for line in seg.ours:
                    rows.append(Row(line, n, "current"))
                    n += 1
                for line in seg.theirs:
                    rows.append(Row(line, n, "incoming"))
                    n += 1
            else:
                buttons = self.button("Undo", lambda i=i: self.undo(i))
                note = '&nbsp;&nbsp;<span style="color: {};">{}</span>'.format(
                    col.muted, nb("took " + (self.ours_name if chosen == "ours" else self.theirs_name)))
                for line in (seg.ours if chosen == "ours" else seg.theirs):
                    rows.append(Row(line, n, "current" if chosen == "ours" else "incoming"))
                    n += 1
            # Room above and below the buttons: they overflow a tight row.
            blocks.setdefault(at, []).append(
                '<div style="width: {w}px; padding: {p}px 0 {p}px {pl}px; background-color: {bg};">{b}{n}</div>'.format(
                    w=W - px(8 * k), p=px(11 * k), pl=px(8 * k), bg=col.button_bg, b=buttons, n=note))
        self._fill(self.view, rows, blocks, self._inline_bar())

    def _inline_bar(self) -> str:
        """One line whatever the width: the count goes first, then Accept all
        shortens, then Open file becomes an icon."""
        em = self.view.em_width() or CHAR
        k = self.k
        W = int(self.view.viewport_extent()[0]) - px(28 * k)
        icon_w = px(ICON * k) + 2 * px(5 * k)

        def btn_w(label: str) -> float:
            return (len(label) + 1) * em + 2 * px(8 * k) + 2

        summary_text = re.sub(r"<[^>]+>", "", self._summary())
        for summary, long_all, open_text in ((True, True, True), (False, True, True), (False, False, True),
                                             (False, False, False)):
            a, b = (("Accept all " + fit(self.ours_name, 18), "Accept all " + fit(self.theirs_name, 18)) if long_all
                    else ("All " + fit(self.ours_name, 12), "All " + fit(self.theirs_name, 12)))
            need = (2 * icon_w + 2 * em + btn_w(a) + btn_w(b) + 2 * em + 2 * icon_w
                    + (2 * em + len(summary_text) * em if summary else 0)
                    + (btn_w("Open file") if open_text else icon_w) + btn_w("Apply") + 3 * em)
            if need <= W:
                break
        left = (self._toggles() + "&nbsp;&nbsp;" + self.button(a, lambda: self.choose_all("ours")) + "&nbsp;"
                + self.button(b, lambda: self.choose_all("theirs")) + "&nbsp;&nbsp;" + self._nav()
                + ("&nbsp;&nbsp;" + self._summary() if summary else ""))
        open_html = (self.button("Open file", lambda: actions.open_file(self.window, self.repo, self.path)) if open_text
                     else self.icon("file", "Open the file", lambda: actions.open_file(self.window, self.repo, self.path)))
        right = open_html + "&nbsp;" + self.button("Apply", self.apply, "primary")
        right_w = int((btn_w("Open file") if open_text else icon_w) + btn_w("Apply") + em)
        return self._bar(self.view, left, right, right_w)

    def retheme(self) -> None:
        """The theme or the color scheme changed (scheme.refresh_theme): fresh
        copies for the panes, then one drawing."""
        if self.rescheming:
            return
        from .scheme import apply_scheme
        self.rescheming = True

        def done() -> None:
            self.rescheming = False
            if self.view.is_valid():
                self.draw(keep_position=True)
        for v in (self.left, self.right):
            if v and v.is_valid():
                apply_scheme(v)
        apply_scheme(self.view, done)

    def undo(self, index: int) -> None:
        self.choice.pop(index, None)
        self.draw(keep_position=True)

    # Moving between conflicts

    def _current_conflict(self) -> Optional[int]:
        """The conflict at the top of the view, as a segment index."""
        v = self.view
        top = v.viewport_position()[1]
        idx = self.conflicts()
        best = idx[0] if idx else None
        for seg, at in zip(idx, self.anchors):
            if v.text_to_layout(v.text_point(at + 1, 0))[1] <= top + (v.line_height() or 20) * 3:
                best = seg
        return best

    def jump(self, step: int) -> None:
        v = self.view
        if not self.anchors:
            return
        top = v.viewport_position()[1]
        margin = (v.line_height() or 20) * 3
        ys = [v.text_to_layout(v.text_point(at + 1, 0))[1] - margin for at in self.anchors]
        if step > 0:
            target = next((y for y in ys if y > top + 2), None)
        else:
            target = next((y for y in reversed(ys) if y < top - 2), None)
        if target is not None:
            v.set_viewport_position((0, max(0, target)), True)
