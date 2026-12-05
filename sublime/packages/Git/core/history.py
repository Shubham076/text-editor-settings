"""
The Git tab, as rhun has it: the history on the left, each commit a row with
its piece of the graph, its subject, author and age (the panel's Branches tab
limits it to one branch); on the right a panel
with the branch, Commit, Pull, Push, Fetch, Reset All Changes and the
changed files.  Selecting "Uncommitted changes" shows that panel; selecting a
commit shows the commit.  A file opens its changes in the Changes tab
(diff.py).

    git_tab_open_history

Sizes below are the ones measured on rhun's screenshot, in its pixels, where
a character is 7.45 px wide; `k` scales them to the font here.
"""
from __future__ import annotations
import os
from html import escape
from typing import Dict, List, NamedTuple, Optional, Tuple

import sublime
from sublime_plugin import EventListener, TextCommand, WindowCommand

from . import actions, drawn


__all__ = (
    "git_tab_toggle",
    "git_tab_open_history",
    "git_tab_select",
    "git_tab_mode",
    "git_tab_stash",
    "GitTabListener",
)

ROW_EXTRA = 12          # px a history row has beyond the editor's line padding...
ROW_SCALE = 0.5         # ...and that whole space halved: 14 px with the editor's 16
HISTORY_SETTING = "git_tab.history"
PANEL_SETTING = "git_tab.panel"
LAYOUT_KEY = "git_tab.layout"
SYNTAX = "Packages/Text/Plain text.tmLanguage"

# Measured on the screenshot (its px; one character is CHAR wide).
CHAR = 7.45
ROW = 25.6              # a row of the history and of the file lists
LANE = 14.5             # between lanes; the first lane is LANE from the left
GRAPH = 73.0            # where a row's text starts
LINE_W = 2.0            # a lane's line
DOT = 4.6               # a commit's dot, radius
RING = 4.1              # the uncommitted changes' ring, radius
PANEL_SHARE = 0.4       # of the window's width
PAD_L, PAD_R = 16.0, 12.5
ICON = 14.0             # icons in the panel
BOX_H, COMMIT_H, BUTTON_H = 28.0, 30.0, 27.0
GAP = 7.5
RADIUS = 5.0

# Colors, as the screenshot has them.
LANES = ["#7a55b4", "#8a9a3d", "#b75db5", "#c19a4b", "#4f86c6", "#3fa39a", "#d06a4c"]


# Made up data, shaped like the screenshot's.

class Commit(NamedTuple):
    hash: str
    subject: str
    author: str
    age: str
    parents: Tuple[str, ...]
    refs: Tuple[str, ...] = ()
    body: str = ""
    files: Tuple[Tuple[str, str, int, int], ...] = ()   # (status, path, added, deleted)


UNCOMMITTED = "uncommitted"
NO_STASHES = "no-stashes"
TOP = 1                 # the History / Stashes switch: the history's first line
PHANTOM_KEY = "git_tab_graph"


class Data(NamedTuple):
    """What the tab shows: made up (dummy_data) or read from the repository
    (RepoData)."""
    branch: str
    upstream: str
    staged: List[Tuple[str, str]]       # (letter, path)
    changes: List[Tuple[str, str]]
    commits: List[Commit]
    head: str                           # the commit "Uncommitted changes" sits on
    load_files: Optional[object] = None # commit -> files, when not in the commit
    repo: str = ""
    stashes: Tuple[Commit, ...] = ()    # data.stashes: a stash as a commit
    branches: Tuple[Tuple[str, str, bool], ...] = ()   # (local/remote/tag, full ref, checked out)
    filter: str = ""                    # the full ref the history is limited to, or every branch


def graph(commits: List[Commit], mid: float = 0.5, bg: str = "#ffffff") -> List[Tuple[tuple, ...]]:
    """Each row's shapes (see drawn.graph_row): lanes run down, a commit's
    dot sits in the middle of its row, lines bend to it in the top half and
    away from it to its parents' lanes in the bottom half."""
    lanes: List[Optional[str]] = []
    rows: List[Tuple[tuple, ...]] = []
    for c in commits:
        incoming = [i for i, x in enumerate(lanes) if x == c.hash]
        if incoming:
            col = incoming[0]
        else:
            col = lanes.index(None) if None in lanes else len(lanes)
            if col == len(lanes):
                lanes.append(None)
        shapes: List[tuple] = []
        for i, x in enumerate(lanes):
            if x is None:
                continue
            if x == c.hash:
                shapes.append(("seg", (i, 0.0), (col, mid), lane_color(i)))
            else:
                shapes.append(("seg", (i, 0.0), (i, 1.0), lane_color(i)))
        for i in incoming:
            lanes[i] = None
        ends = []
        if c.parents:
            lanes[col] = c.parents[0]
            ends.append(col)
            for p in c.parents[1:]:
                if p in lanes:
                    k = lanes.index(p)
                else:
                    k = lanes.index(None) if None in lanes else len(lanes)
                    if k == len(lanes):
                        lanes.append(p)
                    else:
                        lanes[k] = p
                ends.append(k)
        for k in ends:
            shapes.append(("seg", (col, mid), (k, 1.0), lane_color(k)))
        if c.hash == UNCOMMITTED:
            shapes.append(("ring", (col, mid), None, lane_color(col), bg))
        else:
            shapes.append(("disc", (col, mid), None, lane_color(col)))
        while lanes and lanes[-1] is None:
            lanes.pop()
        rows.append(tuple(shapes))
    return rows


def lane_color(i: int) -> str:
    return LANES[i % len(LANES)]


def short_ref(ref: str) -> str:
    for prefix in ("refs/heads/", "refs/remotes/", "refs/tags/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


# The color scheme and the views

# Tints laid over the editor's own background, and the editor's colors for
# everything else: the views keep the user's color scheme, GitSavvy's theme
# generator adds these rules to it.
SELECTED_RGBA = ("#7350a8", 0.30)     # the strength; the color is the theme's accent
HOVER_RGBA = ("#808080", 0.14)
CHIP_RGBA = ("#808080", 0.20)


def rgba(color: str, alpha: float) -> str:
    return color + "{:02x}".format(int(round(alpha * 255)))




VIEW_SETTINGS = {
    "line_numbers": False, "gutter": False, "margin": 0, "fold_buttons": False,
    "draw_indent_guides": False, "word_wrap": False, "highlight_line": False,
    "scroll_past_end": False, "rulers": [], "draw_white_space": "none", "spell_check": False,
    "line_padding_top": 0, "line_padding_bottom": 0, "caret_style": "solid", "draw_centered": False,
    "mini_diff": False, "show_definitions": False, "auto_complete": False, "match_brackets": False,
    "match_selection": False, "draw_minimap_border": False,
}


class git_tab_toggle(WindowCommand):
    """alt+g: the Git tab open, or closed when it is open (closing its history
    closes its panel and puts the layout back)."""

    def run(self) -> None:
        history = next((v for v in self.window.views() if v.settings().get(HISTORY_SETTING)), None)
        if history:
            history.close()
        else:
            self.window.run_command("git_tab_open_history")


class git_tab_open_history(WindowCommand):
    """The Git tab with the repository's own history and changes."""

    def run(self) -> None:
        from .data import read_repo
        data = read_repo(self.window)
        if data:
            open_tab(self.window, data)


def restore_layout(window: sublime.Window, saved: dict) -> None:
    """Put `saved` back when the groups it lacks are empty."""
    n = len(saved["cells"])
    if window.num_groups() > n and all(not window.views_in_group(g) for g in range(n, window.num_groups())):
        window.set_layout(saved)


def open_tab(window: sublime.Window, data: Data) -> None:
    c = controllers.get(window.id())
    if c and c.history.is_valid() and c.panel.is_valid():
        c.set_data(data)
        window.focus_view(c.history)
        hide_minimap(window)
        return
    # Views of a tab this module no longer knows (it was reloaded): close
    # them, which puts the layout back, and open afresh.
    stale = [v for v in window.views()
             if v.settings().get(HISTORY_SETTING) or v.settings().get(PANEL_SETTING)]
    if stale:
        for v in stale:
            v.close()
        sublime.set_timeout(lambda: open_tab(window, data), 50)
        return
    # A layout an earlier tab left behind (its panel's column) comes back first,
    # so opening again never adds a second column.
    saved = window.settings().get(LAYOUT_KEY)
    if saved:
        window.settings().erase(LAYOUT_KEY)
        restore_layout(window, saved)
    prefs = sublime.load_settings("Preferences.sublime-settings")
    # The editor's line pitch, its padding all below the text: padding
    # above would sit over the graph's picture and break the lanes.
    below = int(prefs.get("line_padding_top", 0) or 0) + int(prefs.get("line_padding_bottom", 0) or 0)
    layout = window.layout()
    window.settings().set(LAYOUT_KEY, layout)
    cols, rows, cells = layout["cols"], layout["rows"], layout["cells"]
    n = len(cols)
    window.set_layout({
        "cols": [c * (1 - PANEL_SHARE) for c in cols] + [1.0],
        "rows": rows,
        "cells": cells + [[n - 1, 0, n, len(rows) - 1]],
    })
    left = window.active_group() if window.active_group() < window.num_groups() - 1 else 0

    def make(group: int, setting: str, name: str) -> sublime.View:
        window.focus_group(group)
        v = window.new_file()
        s = v.settings()
        s.set(setting, True)
        for key, value in VIEW_SETTINGS.items():
            s.set(key, value)
        # The history's rows: the editor's line padding and ROW_EXTRA, scaled by ROW_SCALE.
        pad = int(round((below + ROW_EXTRA) * ROW_SCALE)) if setting == HISTORY_SETTING else below
        s.set("line_padding_bottom", pad)
        s.set("git_tab.pad", pad)
        v.set_syntax_file(SYNTAX)
        v.set_scratch(True)
        v.set_name(name)
        return v

    panel = make(window.num_groups() - 1, PANEL_SETTING, "Git panel")
    history = make(left, HISTORY_SETTING, "Git")
    # A scheme copy of its own (scheme.scheme_with_rules): the selected row is
    # the caret's line, highlighted in the row tint, the caret unseen.
    from .scheme import scheme_with_rules
    path = scheme_with_rules(history)
    if path:
        history.settings().set("color_scheme", path)
    history.settings().set("highlight_line", True)
    c = Controller(window, history, panel, data)
    controllers[window.id()] = c
    c.draw()
    c.tick()
    window.focus_view(history)
    hide_minimap(window)


class git_tab_mode(WindowCommand):
    """The Git tab's left side: "history", "stashes", or "toggle"."""

    def run(self, mode: str = "toggle") -> None:
        c = controllers.get(self.window.id())
        if c is None or not c.history.is_valid():
            self.window.run_command("git_tab_open_history")
            c = controllers.get(self.window.id())
            if c is None:
                return
        c.set_mode(("stashes" if c.mode == "history" else "history") if mode == "toggle" else mode)
        self.window.focus_view(c.history)


class git_tab_stash(WindowCommand):
    """Every change put away under a message."""

    def run(self) -> None:
        from .runner import repo_for_window
        repo = repo_for_window(self.window)
        if repo:
            actions.stash_push(self.window, repo)


class git_tab_select(TextCommand):
    def run(self, edit, row: int = -1, delta: int = 0) -> None:
        c = controller_for(self.view)
        if c:
            c.select(row if row >= 0 else c.selected + delta)


controllers: Dict[int, "Controller"] = {}


def controller_for(view: sublime.View) -> Optional["Controller"]:
    window = view.window()
    if not window:
        return None
    s = view.settings()
    if not (s.get(HISTORY_SETTING) or s.get(PANEL_SETTING)):
        return None
    return controllers.get(window.id())


GIT_VIEW_SETTINGS = (HISTORY_SETTING, PANEL_SETTING, "git_tab.changes", "git_tab.changes_left",
                     "git_tab.merge", "git_tab.merge_side")


def is_git_view(view: Optional[sublime.View]) -> bool:
    return bool(view) and any(view.settings().get(k) for k in GIT_VIEW_SETTINGS)


def sync_minimap(window: sublime.Window) -> None:
    """The minimap is the window's, one for every group.  Off while any group
    shows a view of this package in front; back on (if it was on) once none
    does."""
    ws = window.settings()
    shown = any(is_git_view(window.active_view_in_group(g)) for g in range(window.num_groups()))
    if shown:
        if window.is_minimap_visible():
            ws.set("git_tab.minimap_hidden", True)
            window.set_minimap_visible(False)
    elif ws.get("git_tab.minimap_hidden"):
        ws.erase("git_tab.minimap_hidden")
        window.set_minimap_visible(True)


def hide_minimap(window: sublime.Window) -> None:
    """Off now; the tab opening may not be in front yet."""
    ws = window.settings()
    if window.is_minimap_visible():
        ws.set("git_tab.minimap_hidden", True)
        window.set_minimap_visible(False)


def close_git_views(window: sublime.Window) -> None:
    """Every view of this package in `window`: the history and its panel
    (closing the history puts the layout back), the Changes and Merge tabs."""
    history = next((v for v in window.views() if v.settings().get(HISTORY_SETTING)), None)
    if history:
        history.close()
    for v in list(window.views()):
        if v.is_valid() and is_git_view(v):
            v.close()


def close_leftovers() -> None:
    """Git views a session brought back (Sublime saves its windows on quit,
    and no event comes before it does): close them, as a project switch
    does, with the layouts they changed put back.  Run as the package loads,
    so after a restart (or a reload, which leaves them dead) none are left."""
    for window in sublime.windows():
        merge_layout = window.settings().get("git_tab.merge_layout")
        if merge_layout:
            window.settings().erase("git_tab.merge_layout")
            window.set_layout(merge_layout)
        if any(is_git_view(v) for v in window.views()):
            close_git_views(window)
        elif window.settings().get(LAYOUT_KEY):
            saved = window.settings().get(LAYOUT_KEY)
            window.settings().erase(LAYOUT_KEY)
            restore_layout(window, saved)


class GitTabListener(EventListener):
    def on_pre_close_project(self, window: sublime.Window) -> None:
        # Quick Switch Project in the same window: the Git tab belongs to the
        # project being left.  Closed now, it is not saved with its workspace
        # either (and so never comes back as a dead tab).
        close_git_views(window)

    def on_selection_modified(self, view: sublime.View) -> None:
        if view.settings().get(HISTORY_SETTING):
            c = controller_for(view)
            if c and view.sel() and not c.drawing:
                row = view.rowcol(view.sel()[0].b)[0] - TOP
                c.drawing = True
                view.sel().clear()
                c.drawing = False
                if row >= 0:
                    c.select(row)

    def on_activated(self, view: sublime.View) -> None:
        window = view.window()
        if window:
            sync_minimap(window)
            if is_git_view(view):
                # A project's own scheme, or the system's light or dark mode,
                # may have changed with no event: check as a Git view comes up.
                from .scheme import refresh_theme
                refresh_theme(window)

    def on_load_project(self, window: sublime.Window) -> None:
        from .scheme import refresh_theme
        sublime.set_timeout(lambda: refresh_theme(window), 200)

    def on_post_save(self, view: sublime.View) -> None:
        if (view.file_name() or "").endswith(".sublime-project") and view.window():
            from .scheme import refresh_theme
            window = view.window()
            sublime.set_timeout(lambda: refresh_theme(window), 300)

    def on_hover(self, view: sublime.View, point: int, hover_zone: int) -> None:
        if view.settings().get(HISTORY_SETTING):
            c = controller_for(view)
            if c:
                c.hover(view.rowcol(point)[0] - TOP)

    def on_pre_close(self, view: sublime.View) -> None:
        s = view.settings()
        if not (s.get(HISTORY_SETTING) or s.get(PANEL_SETTING)):
            return
        window = view.window()
        if not window:
            return
        c = controllers.pop(window.id(), None)

        def after() -> None:
            sublime.set_timeout(lambda: sync_minimap(window), 50)
            for v in window.views():
                if v.settings().get(HISTORY_SETTING) or v.settings().get(PANEL_SETTING):
                    v.close()
            saved = window.settings().get(LAYOUT_KEY)
            if saved:
                window.settings().erase(LAYOUT_KEY)
                restore_layout(window, saved)
        if not window.settings().get("git_tab.closing"):
            window.settings().set("git_tab.closing", True)

            def done() -> None:
                after()
                window.settings().erase("git_tab.closing")
            sublime.set_timeout(done, 10)


# Drawing

def px(v: float) -> int:
    return int(round(v))


class Controller:
    def __init__(self, window: sublime.Window, history: sublime.View, panel: sublime.View, data: Data) -> None:
        self.window = window
        self.mode = "history"           # or "stashes": what the left side lists
        self.saved_rows: Dict[str, int] = {}
        self.history = history
        self.panel = panel
        self.data = data
        self.commits = self._rows(data)
        self.files: Dict[str, tuple] = {}
        self.col = Colors(history)
        self.shapes: List[Tuple[tuple, ...]] = []
        self.images: Dict[int, str] = {}
        self.opened: set = set()        # the folded groups of the branch list opened
        self.panel_mode = "changes"     # or "branches": the panel's tab
        self.selected = 0
        self.hovered = -1
        self.widths = (0, 0)
        self.row_ids: Dict[int, Tuple[int, int]] = {}
        self.panel_phantoms = sublime.PhantomSet(panel, "git_tab_panel")
        self.links: Dict[str, callable] = {}
        self.drawing = False
        self.panel_fill = 0

    def _rows(self, data: Data) -> List[Commit]:
        if self.mode == "stashes":
            return list(data.stashes) or [Commit(NO_STASHES, "No stashes", "", "", ())]
        head = (data.head,) if data.head else ()
        return [Commit(UNCOMMITTED, "Uncommitted changes", "", "", head)] + list(data.commits)

    def set_data(self, data: Data, keep: bool = False) -> None:
        was = self.commits[self.selected].hash if keep and self.selected < len(self.commits) else None
        self.data = data
        self.commits = self._rows(data)
        self.files = {}
        self.selected = next((i for i, c in enumerate(self.commits) if c.hash == was), 0)
        self.hovered = -1
        self.draw()

    def set_mode(self, mode: str) -> None:
        """History or stashes on the left; each keeps the row it had selected."""
        if mode == self.mode:
            return
        self.saved_rows[self.mode] = self.selected
        self.mode = mode
        self.commits = self._rows(self.data)
        self.selected = min(self.saved_rows.get(mode, 0), len(self.commits) - 1)
        self.hovered = -1
        self.draw()
        self.history.set_viewport_position((0, 0), False)

    def files_of(self, c: Commit) -> tuple:
        if c.files or not self.data.load_files:
            return c.files
        if c.hash not in self.files:
            self.files[c.hash] = tuple(self.data.load_files(c.hash))  # type: ignore[operator]
        return self.files[c.hash]

    # Measures

    @property
    def k(self) -> float:
        return (self.history.em_width() or CHAR) / CHAR

    def tick(self) -> None:
        if not (self.history.is_valid() and self.panel.is_valid()):
            return
        widths = (int(self.history.viewport_extent()[0]), int(self.panel.viewport_extent()[0]))
        if widths != self.widths:
            self.draw()
        elif abs(self.panel.viewport_extent()[1] - self.panel.layout_extent()[1]) > 2 and self.panel_fill >= 0:
            self._fill_panel()
        sublime.set_timeout(self.tick, 600)

    def retheme(self) -> None:
        """The theme or the color scheme changed (scheme.refresh_theme): the
        phantoms carry the colors they were drawn with, so draw again, once
        Sublime has applied the new scheme to the views."""
        from .scheme import apply_scheme, base_for
        if self.history.settings().get("git_tab.base_scheme") not in (None, base_for(self.window)):
            # Its scheme copy is of the scheme it had: a new copy, then draw.
            apply_scheme(self.history, lambda: self.history.is_valid() and self.draw())
            return

        def check() -> None:
            if self.history.is_valid() and Colors(self.history).bg != self.drawn_bg:
                self.draw()
        sublime.set_timeout(check, 100)

    def draw(self) -> None:
        self.col = Colors(self.history)
        self.drawn_bg = self.col.bg
        self.widths = (int(self.history.viewport_extent()[0]), int(self.panel.viewport_extent()[0]))
        v = self.history
        pad = v.settings().get("git_tab.pad", 0) or 0
        line = v.line_height() or 1
        # The text sits under half the padding (_row_html): the dots at its middle.
        mid = (pad // 2 + (line - pad) / 2) / line
        if self.mode == "stashes":
            # No history between stashes: a dot each, no lanes.
            self.shapes = [(("disc", (0, mid), None, lane_color(0)),) if c.hash != NO_STASHES else ()
                           for c in self.commits]
        else:
            self.shapes = graph(self.commits, mid, self.col.bg)
        self.draw_history()
        self.draw_panel()

    # The history
    #
    # Each line of the buffer is one blank.  Before it, a phantom with the
    # row's piece of the graph; after it, a phantom link
    # with the row itself (chips, subject, author, age), so the pointer over a
    # row is the hand and the row paints its own tint, the line's padding
    # included.  The buffer keeps no selection, so no caret shows: the keys
    # move the selected row.

    def draw_history(self) -> None:
        v = self.history
        lines = len(self.commits) + TOP
        self.drawing = True
        try:
            v.set_read_only(False)
            v.run_command("git_tab_replace", {"text": "\n".join(" " for _ in range(lines))})
            v.set_read_only(True)
            v.sel().clear()
        finally:
            self.drawing = False
        self.images = {}
        self._layout_columns()
        first, last = self._visible_rows()
        self._make_images(range(max(0, first - 5), min(len(self.commits), last + 10)))
        self._phantoms()
        self._fill_images_later()

    def _layout_columns(self) -> None:
        v = self.history
        em = v.em_width() or CHAR
        k = self.k
        self.graph_px = px(GRAPH * k)
        self.row_px = max(px(20 * em), self.widths[0] - self.graph_px - px(em))
        cols = int(self.row_px / em)
        date_w = max([11] + [len(c.age) for c in self.commits])
        author_w = min(19, max([6] + [len(c.author) + 1 for c in self.commits]))   # +1: the gap before the age
        subject_w = cols - author_w - date_w - 2
        if subject_w < 30:
            author_w = max(8, author_w - (30 - subject_w))
            subject_w = cols - author_w - date_w - 2
        if subject_w < 12:
            # Too narrow for an author: the subject and the age only.
            author_w = 0
            subject_w = cols - date_w - 2
        if subject_w < 8:
            date_w = 0
            subject_w = cols - 1
        self.cols = (max(4, subject_w), author_w, date_w)

    # The branch list: All, the local branches, remote branches and tags
    # (the last two folded until opened).  A click shows that branch's
    # history only (data.read_repo reads the filter), remembered per repository.

    def _side_items(self) -> List[Tuple[str, str, str, bool]]:
        """(kind, href, label, current): kind all, head or ref."""
        groups = {"local": [], "remote": [], "tag": []}
        for kind, ref, head in self.data.branches:
            groups[kind].append((ref, head))
        out = [("all", "all", "All branches", False)]
        for kind, title in (("local", "LOCAL"), ("remote", "REMOTE"), ("tag", "TAGS")):
            refs = groups[kind]
            if not refs:
                continue
            opened = kind == "local" or kind in self.opened or any(r == self.data.filter for r, _ in refs)
            arrow = "" if kind == "local" else (" ▾" if opened else " ▸")
            out.append(("head", "toggle:" + kind, "{} {}{}".format(title, len(refs), arrow), False))
            if opened:
                for ref, head in refs:
                    out.append(("ref", "ref:" + ref, short_ref(ref), head))
        return out

    def _visible_rows(self) -> Tuple[int, int]:
        v = self.history
        line = v.line_height() or 20
        y = v.viewport_position()[1]
        h = v.viewport_extent()[1] or 800
        return max(0, int(y / line) - TOP), int((y + h) / line) + 1

    def _image(self, i: int) -> str:
        k = self.k
        v = self.history
        w, h = self.graph_px * 2, int(round(v.line_height())) * 2
        sized = tuple(self._sized(s, k) for s in self.shapes[i])
        bg = self.col.selected if i == self.selected else self.col.hover if i == self.hovered else None
        return drawn.graph_row(w, h, LANE * k * 2, LANE * k * 2, LINE_W * k * 2, DOT * k * 2, sized, bg)

    def _make_images(self, rows) -> None:
        for i in rows:
            self.images[i] = self._image(i)

    def _fill_images_later(self) -> None:
        """The rows off screen get their pictures after the tab is up."""
        generation = self.generation = getattr(self, "generation", 0) + 1
        todo = [i for i in range(len(self.commits)) if i not in self.images]

        def work() -> None:
            for n in range(0, len(todo), 40):
                if generation != self.generation or not self.history.is_valid():
                    return
                for i in todo[n:n + 40]:
                    self.images[i] = self._image(i)
            sublime.set_timeout(lambda: generation == self.generation and self._phantoms())
        if todo:
            sublime.set_timeout_async(work, 30)

    def _side_click(self, href: str) -> None:
        if href.startswith("toggle:"):
            kind = href.split(":", 1)[1]
            if kind != "local":
                self.opened ^= {kind}
                self.draw()
            return
        ref = "" if href == "all" else href.split(":", 1)[1]
        if ref == self.data.filter:
            return
        ws = self.window.settings()
        filters = dict(ws.get("git_tab.filters") or {})
        if ref:
            filters[self.data.repo] = ref
        else:
            filters.pop(self.data.repo, None)
        ws.set("git_tab.filters", filters)
        repo = self.data.repo
        sublime.set_timeout_async(lambda: actions.refresh(self.window, repo))

    def _row_html(self, i: int) -> str:
        c = self.commits[i]
        col = self.col
        em = self.history.em_width() or CHAR
        k = self.k
        subject_w, author_w, date_w = self.cols
        pad = self.history.settings().get("git_tab.pad", 0) or 0
        bg = col.selected if i == self.selected else col.hover if i == self.hovered else ""
        if c.hash == NO_STASHES:
            inner = '<span style="color: {};">No&nbsp;stashes</span>'.format(col.muted)
        elif c.hash == UNCOMMITTED:
            n = len({p for _, p in self.data.staged + self.data.changes})
            inner = '<span style="color: {};">Uncommitted&nbsp;changes</span>&nbsp;<span style="color: {};">{}</span>'.format(
                col.fg, col.muted, n)
        else:
            chips, used = "", 0
            for ref in c.refs:
                if used + len(ref) + 1 > subject_w - 12:
                    break
                chips += ('<span style="background-color: {}; color: {}; border-radius: {}px; padding: 0 {}px;">{}</span>&nbsp;'
                          .format(bg or col.chip, col.fg, px(3 * k), px(2 * k), nb(ref)))   # on a tinted row, no grey
                used += len(ref) + 2
            subject = chips + '<span style="color: {};">{}</span>'.format(col.fg, nb(fit(c.subject, subject_w - 2 - used)))
            inner = cell(subject_w * em, subject)
            if author_w:
                inner += cell(author_w * em, '<span style="color: {};">{}</span>'.format(col.fg, nb(fit(c.author, author_w - 1))))
            if date_w:
                inner += cell(date_w * em, '<span style="color: {};">{}</span>'.format(col.fg, nb(c.age)), "right")
        return (
            '<body style="margin: 0; padding: 0; background-color: transparent;' + font_css(self.history) + '">'
            '<a href="{i}" style="text-decoration: none; display: block; width: {w}px; padding-top: {pt}px;'
            ' padding-bottom: {pb}px;{bg}">{inner}</a></body>'
        ).format(i=i, w=self.row_px, pt=pad // 2, pb=pad - pad // 2,
                 bg=" background-color: {};".format(bg) if bg else "", inner=inner)


    # Each row's two phantoms are kept by id, so selecting or hovering a row
    # redraws that row alone: redrawing every row (a PhantomSet update)
    # takes 30 to 100 ms on a long history, and the pointer waits for it.

    def _phantoms(self) -> None:
        v = self.history
        v.erase_phantoms(PHANTOM_KEY)
        v.add_phantom(PHANTOM_KEY, sublime.Region(0), self._switch_html(), sublime.LAYOUT_INLINE, self.set_mode)
        self.row_ids: Dict[int, Tuple[int, int]] = {}
        for i in range(len(self.commits)):
            self._add_row(i)
        self._caret()
        sublime.set_timeout(self._left_edge, 0)

    def _caret(self) -> None:
        """The caret on the selected row: the scheme copy highlights its line
        across the whole width, the blank between graph and text included."""
        v = self.history
        self.drawing = True
        try:
            v.sel().clear()
            v.sel().add(sublime.Region(v.text_point(self.selected + TOP, 0)))
        finally:
            self.drawing = False
    def _add_row(self, i: int) -> None:
        v = self.history
        w, h = self.graph_px, int(round(v.line_height()))
        uri = self.images.get(i) or drawn.graph_row(w * 2, h * 2, 1, 1, 1, 1, (), None)
        graph_html = ('<body style="margin: 0; padding: 0; background-color: transparent;"><a href="{}" style="text-decoration: none;">'
                      '<img src="{}" width="{}" height="{}"></a></body>').format(i, uri, w, h)
        pick = lambda href: self.select(int(href))
        self.row_ids[i] = (
            v.add_phantom(PHANTOM_KEY, sublime.Region(v.text_point(i + TOP, 0)), graph_html, sublime.LAYOUT_INLINE, pick),
            v.add_phantom(PHANTOM_KEY, sublime.Region(v.text_point(i + TOP, 1)), self._row_html(i), sublime.LAYOUT_INLINE, pick))

    def _redraw_rows(self, rows) -> None:
        """Only `rows`, each with its graph picture made again."""
        for i in sorted(set(rows)):
            if not 0 <= i < len(self.commits):
                continue
            self.images[i] = self._image(i)
            for pid in self.row_ids.pop(i, ()):
                self.history.erase_phantom_by_id(pid)
            self._add_row(i)
        self._caret()

    def tabs(self, view: sublime.View, items: List[Tuple[str, str]], active: str, link) -> str:
        """Underlined tabs: the active one's label and its thick underline in
        the scheme's accent, the others in the text color over a thin track.
        `link(key)` gives each tab's href."""
        col = self.col
        k = self.k
        out = []
        for key, label in items:
            on = key == active
            out.append(
                '<a href="{h}" style="text-decoration: none; color: {c}; padding: 0 {ph}px {pb}px {ph}px;'
                ' border-bottom: {bw}px solid {bc};">{l}</a>'.format(
                    h=link(key), c=col.accent if on else col.fg, ph=px(12 * k), pb=px(5 * k),
                    bw=max(2, px(3 * k)), bc=col.accent if on else col.track, l=label))
        return "".join(out)

    def _switch_html(self) -> str:
        """History | Stashes on the first line."""
        col = self.col
        k = self.k
        pad = self.history.settings().get("git_tab.pad", 0) or 0
        n = len(self.data.stashes)
        stashes = "Stashes" + ('&nbsp;<span style="color: {};">{}</span>'.format(col.muted, n) if n else "")
        html = self.tabs(self.history, [("history", "History"), ("stashes", stashes)], self.mode, lambda key: key)
        return ('<body style="margin: 0; padding: 0; background-color: transparent;' + font_css(self.history) + '">'
                '<div style="padding: {pt}px 0 {pb}px {pl}px;">{t}</div></body>').format(
                    pt=pad // 2 + px(8 * k), pb=pad - pad // 2 + px(12 * k), pl=px(4 * k), t=html)


    def _left_edge(self) -> None:
        """The rows fit the view: never leave it scrolled sideways."""
        v = self.history
        x, y = v.viewport_position()
        if x:
            v.set_viewport_position((0, y), False)

    @staticmethod

    @staticmethod
    def _sized(shape: tuple, k: float) -> tuple:
        if shape[0] == "disc":
            return ("disc", shape[1], DOT * k * 2, shape[3])
        if shape[0] == "ring":
            return ("ring", shape[1], RING * k * 2, shape[3], shape[4])
        return shape

    def select(self, row: int) -> None:
        row = max(0, min(row, len(self.commits) - 1))
        if row == self.selected:
            self._caret()
            return
        old, hovered = self.selected, self.hovered
        self.selected = row
        self.hovered = -1
        self.panel_mode = "changes"
        self._redraw_rows((old, row, hovered))
        self.history.show(self.history.text_point(row + TOP, 0), False)
        self._panel_for(self.commits[row])

    def _panel_for(self, c: Commit) -> None:
        """The panel for `c`; a commit's files read in the background first
        (a git run), so the keys and the pointer never wait on it."""
        if c.hash in (UNCOMMITTED, NO_STASHES) or c.files or not self.data.load_files or c.hash in self.files:
            self.draw_panel()
            return
        load = self.data.load_files

        def work() -> None:
            files = tuple(load(c.hash))  # type: ignore[operator]

            def done() -> None:
                self.files[c.hash] = files
                if self.panel.is_valid() and self.commits[self.selected].hash == c.hash:
                    self.draw_panel()
            sublime.set_timeout(done)
        sublime.set_timeout_async(work)

    def move(self, delta: int) -> None:
        self.select(self.selected + delta)

    def hover(self, row: int) -> None:
        row = row if 0 <= row < len(self.commits) else -1
        if row != self.hovered:
            old = self.hovered
            self.hovered = row
            self._redraw_rows((old, row))

    # The panel

    def href(self, fn) -> str:
        key = str(len(self.links))
        self.links[key] = fn
        return key

    def draw_panel(self) -> None:
        v = self.panel
        # The panel's own colors: it is a view of its own.
        self.col = Colors(self.panel)
        self.links = {}
        if v.size() != 0:
            v.run_command("git_tab_replace", {"text": ""})
        k = self.k
        width = self.widths[1] or 400
        cw = max(px(220 * k), width - px((PAD_L + PAD_R) * k))
        c = self.commits[self.selected]
        if self.mode == "stashes":
            inner = self._stash(c, k, cw)
        else:
            first = "Changes" if c.hash == UNCOMMITTED else "Commit"
            n = sum(1 for b in self.data.branches if b[0] == "local")
            branches = "Branches" + ('&nbsp;<span style="color: {};">{}</span>'.format(self.col.muted, n) if n else "")
            tabs = self.tabs(self.panel, [("changes", first), ("branches", branches)], self.panel_mode,
                             lambda key: self.href(lambda key=key: self._panel_tab(key)))
            lh = self._lh()
            inner = self.gap_px(14 * k - lh / 4) + "<div>{}</div>".format(tabs)
            if self.panel_mode == "branches":
                inner += self._branches(k, cw)
            else:
                body = self._scm(k, cw) if c.hash == UNCOMMITTED else self._commit(c, k, cw)
                inner += body
        # Sublime dims a group that is not focused, and the panel seldom is;
        # a phantom is not dimmed, so the panel paints the editor's background
        # itself, down to the bottom of the view (fill: measured below).
        html = ('<body style="margin: 0; padding: 0; background-color: {bg};' + font_css(self.panel)
                + '"><div style="width: {w}px; padding-left: {pl}px; background-color: {bg};">{inner}{fill}</div>'
                '</body>').format(bg=self.col.bg, w=width - px(PAD_L * k), pl=px(PAD_L * k), inner=inner,
                                  fill=self.gap_px(self.panel_fill) if self.panel_fill > 0 else "")
        self.panel_phantoms.update([sublime.Phantom(sublime.Region(0), html, sublime.LAYOUT_INLINE, self._navigate)])
        sublime.set_timeout(self._fill_panel, 40)

    def _panel_tab(self, key: str) -> None:
        if key != self.panel_mode:
            self.panel_mode = key
            self.draw_panel()

    def _branches(self, k: float, cw: int) -> str:
        """The branch list: a click limits the history to that branch."""
        col = self.col
        em = self.history.em_width() or CHAR
        out = [self.gap_px(14 * k)]
        room = int(cw / em) - 4
        for kind, href, label, current in self._side_items():
            if kind == "head":
                fold = href != "toggle:local"
                text = '<span style="color: {};">{}</span>'.format(col.muted, nb(label))
                if fold:
                    text = '<a href="{}" style="text-decoration: none;">{}</a>'.format(
                        self.href(lambda h=href: self._side_click(h)), text)
                out.append(self.gap_px(10 * k))
                out.append(self.file_row(text))
                continue
            on = (href == "all" and not self.data.filter) or href == "ref:" + self.data.filter
            mark = ('<span style="color: {};">●</span>&nbsp;'.format(col.green) if current
                    else "&nbsp;&nbsp;" if kind == "ref" else "")
            p = self.row_pad()
            title = ' title="{}"'.format(escape(label, quote=True)) if kind == "ref" else ""
            out.append(
                '<a href="{h}"{t} style="display: block; width: {w}px; text-decoration: none; color: {c};'
                ' padding: {p}px 0 {p}px {pl}px; border-radius: {r}px;{bg}">{m}{l}</a>'.format(w=cw - px(8 * k),
                    h=self.href(lambda h=href: self._side_click(h)), t=title, c=col.accent if on else col.fg, p=p,
                    pl=px(8 * k), r=px(RADIUS * k), bg=" background-color: {};".format(col.active) if on else "",
                    m=mark, l=nb(fit(label, room))))
        out.append(self.gap_px(30 * k))
        return "".join(out)

    def _fill_panel(self) -> None:
        v = self.panel
        if not v.is_valid():
            return
        want = v.viewport_extent()[1]
        have = v.layout_extent()[1]
        extra = int(want - have)
        if extra > 2 or (self.panel_fill > 0 and extra < -2):
            self.panel_fill = max(0, self.panel_fill + extra)
            self.draw_panel()

    def _unstage_all(self) -> None:
        actions.unstage_all(self.window, self.data.repo)

    def _stage_all(self) -> None:
        actions.stage_all(self.window, self.data.repo)

    def _discard_all(self) -> None:
        actions.discard_all(self.window, self.data.repo)

    def _left_group(self) -> int:
        return self.window.get_view_index(self.history)[0]

    def _open_changes(self, path: str, staged: bool) -> None:
        from . import diff
        sublime.set_timeout(lambda: diff.open_changes(self.window, self.data.repo, self._left_group(),
                                                      path=path, staged=staged))

    def _open_merge(self, path: str) -> None:
        from . import merge
        sublime.set_timeout(lambda: merge.open_merge(self.window, self.data.repo, self._left_group(), path))

    def _open_commit_file(self, commit: str, path: str, label: str = "") -> None:
        from . import diff
        sublime.set_timeout(lambda: diff.open_changes(self.window, self.data.repo, self._left_group(),
                                                      path=path, commit=commit, label=label or None))

    def _navigate(self, href: str) -> None:
        fn = self.links.get(href)
        if fn:
            fn()

    # Pieces of the panel.  A box drawn with padding overflows the line it is
    # on, so each one says how far (`over`), and the space before it makes room.

    def _lh(self) -> float:
        """The height of a line of text in the panel, its line padding left out."""
        v = self.panel
        s = v.settings()
        padding = (s.get("line_padding_top", 0) or 0) + (s.get("line_padding_bottom", 0) or 0)
        return max(10, (v.line_height() or 18) - padding)

    def img(self, name: str, color: str, size: float, drop: float = 2.6) -> str:
        s = px(size)
        return '<img src="{}" width="{}" height="{}">'.format(drawn.icon(name, color, s * 2, drop), s, s)

    def box(self, inner: str, width: int, height: float, bg: str, border: Optional[str], color: str,
            align: str = "center", pad_left: int = 0, href: str = "", radius: float = RADIUS,
            block: bool = False) -> Tuple[str, int]:
        """A button `height` tall.  `block` for one that spans the panel: a block
        paints its vertical padding, an inline box overflows its line with it
        (`over`, which the space before and after makes room for)."""
        lh = self._lh()
        bw = 1 if border else 0
        pad_v = max(0, px((height - lh) / 2) - bw)
        style = (
            "display: {d}; width: {w}px; text-align: {a}; background-color: {bg}; color: {c};"
            " border-radius: {r}px; padding: {pv}px 0 {pv}px {pl}px; text-decoration: none;{b}"
        ).format(d="block" if block else "inline-block", w=width - 2 * bw - pad_left, a=align, bg=bg, c=color,
                 r=px(radius * self.k), pv=pad_v, pl=pad_left, b=" border: 1px solid {};".format(border) if border else "")
        tag = "a" if href else "span"
        link = ' href="{}"'.format(href) if href else ""
        return '<{t}{l} style="{s}">{i}</{t}>'.format(t=tag, l=link, s=style, i=inner), (0 if block else pad_v + bw)

    def row_pad(self) -> int:
        """Half the editor's line padding: a file row is as tall as a line of the editor."""
        prefs = sublime.load_settings("Preferences.sublime-settings")
        return int(((prefs.get("line_padding_top", 0) or 0) + (prefs.get("line_padding_bottom", 0) or 0)) / 2)

    def file_row(self, inner: str) -> str:
        p = self.row_pad()
        return '<div style="padding-top: {0}px; padding-bottom: {0}px;">{1}</div>'.format(p, inner)

    def gap_px(self, n: float) -> str:
        if n <= 0:
            return ""
        return '<div style="font-size: {0}px; line-height: {0}px;">&nbsp;</div>'.format(max(1, px(n)))

    def hspace(self, width: float) -> str:
        return '<span style="display: inline-block; width: {}px;">&nbsp;</span>'.format(max(1, px(width)))

    def _scm(self, k: float, cw: int) -> str:
        lh = self._lh()
        out: List[str] = []
        over_prev = 0

        def place(html: str, over: int, gap: float) -> None:
            nonlocal over_prev
            out.append(self.gap_px(over_prev + gap + over))
            out.append("<div>{}</div>".format(html))
            over_prev = over

        # The branch, centered 21.5 from the top.
        branch = self.img("branch", self.col.strong, ICON * k * 1.05) + self.hspace(9 * k)
        upstream = '<span style="color: {};"> → {}</span>'.format(self.col.muted, escape(self.data.upstream))
        room = int((cw - 23 * k) / (self.history.em_width() or CHAR))
        name = self.data.branch
        up_room = room - len(name) - 3
        if up_room >= 6 and self.data.upstream:
            upstream = '<span style="color: {};"> → {}</span>'.format(self.col.muted, escape(fit(self.data.upstream, up_room)))
        else:
            upstream = ""
            name = fit(name, room)
        place(branch + escape(name) + upstream, 0, 21.5 * k - lh / 2)

        # Commit.
        commit, over2 = self.box(self.img("check", self.col.on_primary, ICON * k) + "&nbsp;Commit", cw,
                                 COMMIT_H * k, self.col.primary, None, self.col.on_primary, href=self.href(lambda: actions.commit(self.window, self.data.repo)),
                                 block=True)
        place(commit, over2, 14 * k)

        # Pull, Push, Fetch.
        third = (cw - 2 * px(GAP * k)) // 3
        buttons = []
        for icon_name, label in (("pull", "Pull"), ("push", "Push"), ("fetch", "Fetch")):
            b, over3 = self.box(self.img(icon_name, self.col.on_soft, ICON * k) + "&nbsp;" + label, third, BUTTON_H * k,
                                self.col.soft, None, self.col.on_soft,
                                href=self.href(lambda label=label: actions.remote(self.window, self.data.repo, label.lower())))
            buttons.append(b)
        place(self.hspace(GAP * k).join(buttons), over3, GAP * k)

        reset, over4 = self.box(self.img("reset", self.col.on_danger, ICON * k) + "&nbsp;Reset All Changes", cw, BUTTON_H * k,
                                self.col.danger_bg, None, self.col.on_danger,
                                href=self.href(lambda: actions.reset_all(self.window, self.data.repo)), block=True)
        place(reset, over4, GAP * k)

        # The file groups: a header 24 below the buttons, rows 25.5 apart.
        first = True
        # Conflicted files get a section of their own, first.
        conflicts = [f for f in self.data.changes if f[0] == "C"]
        changes = [f for f in self.data.changes if f[0] != "C"]
        for title, files, header_icons in (
            ("MERGE CONFLICTS", conflicts, [("plus", "Mark all resolved (stage them)",
                                             lambda: actions.stage(self.window, self.data.repo, [p for _, p in conflicts]))]),
            ("STAGED CHANGES", self.data.staged, [("minus", "Unstage all", self._unstage_all)]),
            ("CHANGES", changes, [("stash", "Stash all changes", lambda: actions.stash_push(self.window, self.data.repo)),
                                  ("discard", "Discard all", self._discard_all),
                                  ("plus", "Stage all", self._stage_all)]),
        ):
            if not files:
                continue
            gap = 24 * k - lh / 2 if first else 33 * k - ROW * k / 2 - lh / 2
            first = False
            icons = self.hspace(14 * k).join(
                '<a href="{}" title="{}" style="text-decoration: none;">{}</a>'.format(
                    self.href(fn), t, self.img(n, self.col.strong, ICON * k * 1.1))
                for n, t, fn in header_icons)
            icons_w = px(len(header_icons) * ICON * k * 1.1 + (len(header_icons) - 1) * 14 * k + 10 * k)
            count = '<span style="background-color: {}; color: {}; border-radius: {}px; padding: 0 {}px;">{}</span>'.format(
                self.col.count, self.col.fg, px(7 * k), px(4 * k), len(files))
            header = (cell(cw - icons_w, '<span style="color: {};">{}</span>&nbsp;&nbsp;{}'.format(self.col.muted, title, count))
                      + cell(icons_w, icons, "right"))
            place(header, 0, gap)
            for i, (letter, path) in enumerate(files):
                color = (self.col.yellow if letter == "M" else self.col.untracked if letter == "U"
                         else self.col.red if letter in "DC" else self.col.green)
                staged = title == "STAGED CHANGES"
                em = self.history.em_width() or CHAR
                room = int((cw - 18.5 * k) / em) - 1
                row = (cell(px(18.5 * k) * 1.0, '<span style="color: {};">{}</span>'.format(color, letter))
                       + '<a href="{}" title="{}" style="text-decoration: none; color: {};">{}</a>'.format(
                           self.href((lambda p=path: self._open_merge(p)) if title == "MERGE CONFLICTS"
                                     else (lambda p=path, st=staged: self._open_changes(p, st))), escape(path, quote=True),
                           self.col.fg, nb(cut_path(path, room))))
                out.append(self.gap_px(over_prev + (6 * k if i == 0 else 0)))
                over_prev = 0
                out.append(self.file_row(row))
        out.append(self.gap_px(over_prev + 30 * k))
        return "".join(out)

    def _commit(self, c: Commit, k: float, cw: int) -> str:
        lh = self._lh()
        em = self.history.em_width() or CHAR
        chars = int(cw / em)
        out = [self.gap_px(20 * k - lh / 2)]
        out.append('<div style="color: {};">{}</div>'.format(self.col.fg, "<br>".join(
            escape(line) for line in wrap(c.subject, chars))))
        out.append(self.gap_px(8 * k))
        meta = "{} · {} · {}".format(c.hash[:8], c.author, c.age)
        out.append('<div style="color: {};">{}</div>'.format(self.col.muted, escape(fit(meta, chars))))
        if c.refs:
            out.append(self.gap_px(8 * k))
            out.append("<div>{}</div>".format("&nbsp;".join(
                '<span style="background-color: {}; color: {}; border-radius: {}px; padding: 0 {}px;">{}</span>'.format(
                    self.col.chip, self.col.fg, px(3 * k), px(4 * k), escape(r)) for r in c.refs)))
        if c.body:
            out.append(self.gap_px(14 * k))
            out.append('<div style="color: {};">{}</div>'.format(self.col.fg, "<br>".join(
                escape(line) for line in wrap(c.body, chars))))
        out.append(self._files(c, k, cw))
        return "".join(out)

    def _files(self, c: Commit, k: float, cw: int, label: str = "") -> str:
        """N FILES CHANGED and a row each, a click opening its diff."""
        em = self.history.em_width() or CHAR
        out: List[str] = []
        files = self.files_of(c)
        added = sum(f[2] for f in files)
        deleted = sum(f[3] for f in files)
        out.append(self.gap_px(24 * k))
        n = len(files)
        summary = '<span style="color: {};">{} FILE{} CHANGED</span>&nbsp;&nbsp;<span style="color: {};">+{}</span>&nbsp;<span style="color: {};">−{}</span>'.format(
            self.col.muted, n, "" if n == 1 else "S", self.col.green, added, self.col.red, deleted)
        out.append("<div>{}</div>".format(summary))
        stat_w = px(9 * em)
        for status, path, a, d in files:
            out.append(self.gap_px(6 * k) if status == files[0][0] and path == files[0][1] else "")
            color = self.col.yellow if status == "M" else self.col.green if status == "A" else self.col.red
            name_room = int((cw - 18.5 * k - stat_w) / em) - 1
            row = (cell(px(18.5 * k), '<span style="color: {};">{}</span>'.format(color, status))
                   + cell(cw - px(18.5 * k) - stat_w, '<a href="{}" style="text-decoration: none; color: {};">{}</a>'.format(
                       self.href(lambda p=path, h=c.hash: self._open_commit_file(h, p, label)), self.col.fg,
                       escape(fit(path, name_room))))
                   + cell(stat_w, '<span style="color: {};">+{}</span>&nbsp;<span style="color: {};">−{}</span>'.format(
                       self.col.green, a, self.col.red, d), "right"))
            out.append(self.file_row(row))
        out.append(self.gap_px(30 * k))
        return "".join(out)

    def _stash(self, c: Commit, k: float, cw: int) -> str:
        """A stash: its message, where it came from, Pop, Apply, Drop, its files."""
        lh = self._lh()
        em = self.history.em_width() or CHAR
        chars = int(cw / em)
        out = [self.gap_px(20 * k - lh / 2)]
        if c.hash == NO_STASHES:
            out.append('<div style="color: {};">No stashes</div>'.format(self.col.muted))
            if self.data.staged or self.data.changes:
                b, over = self.box(self.img("stash", self.col.on_soft, ICON * k) + "&nbsp;Stash changes", cw,
                                   BUTTON_H * k, self.col.soft, None, self.col.on_soft, block=True,
                                   href=self.href(lambda: actions.stash_push(self.window, self.data.repo)))
                out.append(self.gap_px(16 * k))
                out.append("<div>{}</div>".format(b))
            out.append(self.gap_px(30 * k))
            return "".join(out)
        name = c.refs[0] if c.refs else c.hash[:8]
        out.append('<div style="color: {};">{}</div>'.format(self.col.fg, "<br>".join(
            escape(line) for line in wrap(c.subject or name, chars))))
        out.append(self.gap_px(8 * k))
        meta = name + (" · on " + c.author if c.author else "") + " · " + c.age
        out.append('<div style="color: {};">{}</div>'.format(self.col.muted, escape(fit(meta, chars))))
        if c.parents:
            base = next((x for x in self.data.commits if x.hash == c.parents[0]), None)
            based = "based on " + c.parents[0][:8] + (" " + base.subject if base else "")
            out.append(self.gap_px(4 * k))
            out.append('<div style="color: {};">{}</div>'.format(self.col.muted, escape(fit(based, chars))))
        # Pop, Apply, Drop.
        third = (cw - 2 * px(GAP * k)) // 3
        buttons, over = [], 0
        for what, label, bg, fg in (("pop", "Pop", self.col.primary, self.col.on_primary),
                                    ("apply", "Apply", self.col.soft, self.col.on_soft),
                                    ("drop", "Drop", self.col.danger_bg, self.col.on_danger)):
            b, over = self.box(label, third, BUTTON_H * k, bg, None, fg, href=self.href(
                lambda what=what: actions.stash(self.window, self.data.repo, what, name, c.subject)))
            buttons.append(b)
        out.append(self.gap_px(16 * k + over))
        out.append("<div>{}</div>".format(self.hspace(GAP * k).join(buttons)))
        out.append(self.gap_px(over))
        out.append(self._files(c, k, cw, name))
        return "".join(out)


class Colors:
    """The panel's and the graph's colors, from the editor's color scheme."""

    def __init__(self, view: sublime.View) -> None:
        style = view.style()
        bg = drawn.hex_rgb(style.get("background", "#ffffff")[:7])
        fg = drawn.hex_rgb(style.get("foreground", "#000000")[:7])
        self.bg = hexc(bg)
        self.fg = hexc(fg)
        self.muted = hexc(mixc(fg, bg, 0.62))
        self.placeholder = hexc(mixc(fg, bg, 0.5))
        self.border = hexc(mixc(fg, bg, 0.16))
        self.button_bg = hexc(mixc(fg, bg, 0.025))
        self.box_bg = self.bg
        self.count = hexc(mixc(fg, bg, 0.10))
        self.chip = hexc(mixc(drawn.hex_rgb(CHIP_RGBA[0]), bg, CHIP_RGBA[1]))
        accent = drawn.hex_rgb(theme_palette(view)["purple"])
        self.selected = hexc(mixc(accent, bg, SELECTED_RGBA[1]))
        self.file_header = hexc(mixc(accent, bg, 0.10))
        # Tabs: the active label and underline in the accent, readable on the
        # page; the others over a thin track.
        self.accent = hexc(strong(accent, bg, 4.6))
        self.track = hexc(mixc(fg, bg, 0.10))
        # A solid accent button: white text, the fill darkened until it reads.
        self.on_primary = "#ffffff"
        self.primary = hexc(strong(accent, (255, 255, 255), 4.5))
        self.hover = hexc(mixc(drawn.hex_rgb(HOVER_RGBA[0]), bg, HOVER_RGBA[1]))
        # The scheme's own green, red, yellow and blue: bases for tints, and
        # each made readable (4.6:1) for text.
        pal = theme_palette(view)
        self.base = {name: drawn.hex_rgb(c) for name, c in pal.items()}
        self.green = hexc(strong(self.base["green"], bg, 4.6))
        self.red = hexc(strong(self.base["red"], bg, 4.6))
        self.yellow = hexc(strong(self.base["yellow"], bg, 4.6))
        self.blue = hexc(strong(self.base["blue"], bg, 4.6))
        self.untracked = hexc(strong(mixc(self.base["green"], self.base["yellow"], 0.5), bg, 4.6))
        # Icons and button labels: the text color, darkened (or lightened on a
        # dark page) until it reads at 7:1 on the page.
        self.strong = hexc(strong(fg, bg, 7.0))
        # A pressed toggle: the same fill as the buttons beside it.
        self.active = hexc(mixc(fg, bg, 0.12))
        # Filled buttons: a soft fill for the everyday ones, a pale red for
        # what throws work away, a pale green for staging; each with a text
        # color of its own family that reads at 5.5:1 on its fill.
        self.soft = hexc(mixc(fg, bg, 0.12))
        soft = mixc(fg, bg, 0.12)
        danger = mixc(self.base["red"], bg, 0.13)
        success = mixc(self.base["green"], bg, 0.16)
        self.danger_bg, self.success_bg = hexc(danger), hexc(success)
        self.on_soft = hexc(strong(fg, soft, 7.0))
        # Reset All Changes: the pale red fill, the text in the text color.
        self.on_danger = hexc(strong(fg, danger, 7.0))
        self.on_success = hexc(strong(self.base["green"], success, 5.5))


def theme_palette(view: sublime.View) -> Dict[str, str]:
    """Green, red, yellow and blue from the color scheme: its diff colors
    (markup.inserted, markup.deleted, markup.changed) when it has them apart
    from the text color, else Sublime's names for its colors (greenish,
    redish, ...), else defaults.  Base colors: Colors makes them readable."""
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

    out = {
        "green": pick(("markup.inserted.diff", "markup.inserted"), ("greenish",), "#2da44e"),
        "red": pick(("markup.deleted.diff", "markup.deleted"), ("redish",), "#cf222e"),
        "yellow": pick(("markup.changed.diff", "markup.changed"), ("yellowish", "orangish"), "#9a6700"),
        "blue": pick((), ("bluish", "accent"), "#0969da"),
    }
    # The accent (Commit, Apply, the selected row): the scheme's purple, or
    # the next color it has that is not already green, red or yellow.
    taken = {out["green"], out["red"], out["yellow"]}
    out["purple"] = next((c for c in ((st.get(n) or "")[:7].lower() for n in ("purplish", "pinkish", "bluish", "accent"))
                          if c and c != fg and c not in taken), "#7350a8")
    return out


def _lum(c) -> float:
    def ch(v: float) -> float:
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])


def contrast(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def strong(fg, bg, ratio: float):
    toward = (0, 0, 0) if _lum(bg) > 0.4 else (255, 255, 255)
    c = fg
    for _ in range(30):
        if contrast(c, bg) >= ratio:
            break
        c = mixc(toward, c, 0.1)
    return c


def font_css(view: sublime.View) -> str:
    """Phantoms draw the font's family but not its weight: name the editor's
    font itself (UbuntuSansMono-Medium, say) so they match the text."""
    face = view.settings().get("font_face")
    return " font-family: '{}';".format(face) if face else ""


def mixc(a, b, t: float):
    return tuple(x * t + y * (1 - t) for x, y in zip(a, b))


def hexc(c) -> str:
    return "#" + "".join("{:02x}".format(max(0, min(255, int(round(v))))) for v in c)


class git_tab_replace(TextCommand):
    def run(self, edit, text: str) -> None:
        self.view.replace(edit, sublime.Region(0, self.view.size()), text)


__all__ += ("git_tab_replace",)


def nb(text: str) -> str:
    """Escaped, its blanks non-breaking: a cell's text must never wrap."""
    return escape(text).replace(" ", "&nbsp;")


def cell(width: float, inner: str, align: str = "left") -> str:
    return '<span style="display: inline-block; width: {}px; text-align: {};">{}</span>'.format(
        px(width), align, inner)


def cut_path(path: str, n: int) -> str:
    """`path` in `n` characters: the file name kept whole, the folders cut in
    the middle ("internal/…/home.go")."""
    if len(path) <= n:
        return path
    base = path.rsplit("/", 1)[-1]
    if len(base) + 2 >= n:
        return fit(base, max(4, n))
    head = n - len(base) - 2
    return path[:head] + "…/" + base


def fit(s: str, n: int) -> str:
    return s if len(s) <= n else s[:max(1, n - 1)] + "…"


def pad(s: str, n: int) -> str:
    return s + " " * max(0, n - len(s))


def wrap(s: str, n: int) -> List[str]:
    out, line = [], ""
    for word in s.split():
        if line and len(line) + 1 + len(word) > n:
            out.append(line)
            line = word
        else:
            line = (line + " " + word).strip()
    if line:
        out.append(line)
    return out or [""]
