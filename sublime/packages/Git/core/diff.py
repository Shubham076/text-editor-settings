"""
The Changes tab: a file's changes (or every changed file's) as rhun shows
them.  In a panel under the editor, where it stays while the diff scrolls,
the toolbar: unified or side by side, every file or one, the
previous and next block, "1 of 4 files, not staged +570 -3", Stage All and
Commit.  Each file has a header with its path, open, restore and stage (or
unstage); each block of changes a header with restore and stage.

The code lines are the buffer's text, so they keep the file's syntax colors;
everything else is phantoms: the toolbar in its panel, the headers as
blocks between lines, and at the start of each code line its numbers and
+/- marker, tinted like the line.  Added and deleted lines are tinted with
scopes of a copy of the user's color scheme (scheme.py).

    git_tab_changes {"staged": false, "path": null}
"""
from __future__ import annotations
import difflib
import os
import re
from html import escape
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

import sublime
from sublime_plugin import EventListener, TextCommand, WindowCommand

from . import actions, drawn
from .history import CHAR, DOT, LANE, LINE_W, Colors, cell, fit, hexc, lane_color, nb, px, strong
from .runner import Git, repo_for_window
from .scheme import diff_syntax, scheme_with_rules, use_scheme

__all__ = (
    "git_tab_changes",
    "git_tab_changes_key",
    "git_tab_changes_replace",
    "GitTabChangesListener",
)

SETTING = "git_tab.changes"
FILE_HISTORY = "git_tab.file_history"    # a view's setting: the tab with a file's (or some lines') history
HEAD = "git_tab.history_head"     # a view's setting: the timeline of a file's history, left of its diff,
                                  # or the panel of some lines' history
HISTORY_ROWS = 8                  # commits that panel lists at a time
PANEL = "git_tab_file_history"    # that panel: the icons and the commits, under the diff
PRIOR = "git_tab.panel_before"   # a window's setting: the panel that was open before that one took its place
ZOOM = "git_tab.zoom"            # a window's setting: its layout before a Changes tab took the whole editor
HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)")
ICON = 17.0
# An icon beside text: nothing in a line of minihtml can be moved up or down,
# an image stands on the text's baseline, and its drawing cannot go under its
# own bottom edge.  So the icons are drawn as low as they can be, the lowest
# stroke of the tallest (22 of the grid's 24) on that edge, and a little
# smaller than the image would allow: their middle is then within a pixel of
# the text's.  (scale, drop) for drawn.icon.
LOW = (0.76, 12 - 11 * 0.76)
PILL_ICON = 13.0     # in the box on a changed line: no taller than the text
# The numbers beside a line are tinted as the line is (scheme.diff_colors).
ADDED_GUTTER = ADDED_LINE = "added"
DELETED_GUTTER = DELETED_LINE = "deleted"


# The diff

class Hunk(NamedTuple):
    header: str
    old_start: int
    new_start: int
    lines: List[Tuple[str, str]]      # (" " | "-" | "+" | "\\", text)

    def patch(self) -> str:
        return self.header + "\n" + "".join(tag + text + "\n" for tag, text in self.lines)


class FileDiff(NamedTuple):
    path: str
    old_path: Optional[str]
    head: str                         # "diff --git" up to the first hunk
    hunks: List[Hunk]
    untracked: bool
    binary: bool
    added: int
    deleted: int
    conflicted: bool = False


def parse_diff(text: str) -> List[FileDiff]:
    files: List[FileDiff] = []
    for block in re.split(r"^(?=diff --git )", text, flags=re.M):
        if not block.startswith("diff --git "):
            continue
        lines = block.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        head: List[str] = []
        i = 0
        while i < len(lines) and not lines[i].startswith("@@"):
            head.append(lines[i])
            i += 1
        path = old_path = None
        binary = False
        for h in head:
            if h.startswith("+++ "):
                path = h[4:].split("\t")[0]
                path = path[2:] if path.startswith("b/") else path
            elif h.startswith("--- "):
                old = h[4:].split("\t")[0]
                old_path = old[2:] if old.startswith("a/") else None
            elif h.startswith("rename to "):
                path = h[len("rename to "):]
            elif h.startswith("rename from "):
                old_path = h[len("rename from "):]
            elif h.startswith("Binary files"):
                binary = True
        if path in (None, "/dev/null"):
            m = re.match(r"diff --git a/(.*) b/(.*)", head[0])
            path = (old_path if path == "/dev/null" else None) or (m.group(2) if m else "?")
        hunks: List[Hunk] = []
        added = deleted = 0
        while i < len(lines):
            m = HUNK_RE.match(lines[i])
            if not m:
                i += 1
                continue
            header = lines[i]
            i += 1
            body: List[Tuple[str, str]] = []
            while i < len(lines) and not lines[i].startswith("@@"):
                line = lines[i]
                tag, rest = line[:1], line[1:]
                if tag and tag in " -+\\":
                    body.append((tag, rest))
                    added += tag == "+"
                    deleted += tag == "-"
                i += 1
            hunks.append(Hunk(header, int(m.group(1)), int(m.group(3)), body))
        files.append(FileDiff(path, old_path if old_path != path else None, "\n".join(head) + "\n",
                              hunks, False, binary, added, deleted))
    return files


def untracked_diff(repo: str, path: str) -> FileDiff:
    try:
        with open(os.path.join(repo, path), "rb") as fh:
            raw = fh.read(512 * 1024)
    except OSError:
        raw = b""
    if b"\0" in raw[:8000]:
        return FileDiff(path, None, "", [], True, True, 0, 0)
    lines = raw.decode("utf-8", errors="replace").splitlines()
    head = "diff --git a/{0} b/{0}\nnew file mode 100644\n--- /dev/null\n+++ b/{0}\n".format(path)
    hunk = Hunk("@@ -0,0 +1,{} @@".format(len(lines)), 0, 1, [("+", l) for l in lines])
    return FileDiff(path, None, head, [hunk] if lines else [], True, False, len(lines), 0)


# Opening

controllers: Dict[int, "Changes"] = {}
lefts: Dict[int, "Changes"] = {}      # the "Before" view of a side by side tab -> its tab
heads: Dict[int, "Changes"] = {}      # the timeline of a file's history -> its tab
bars: Dict[int, tuple] = {}           # a window -> its input panel with the icons, while it is open, and its phantoms
BAR_OPEN = "git_tab.bar_open"         # a window's setting: its input panel is the one with the icons
shut: set = set()                     # windows where another panel (Find, a prompt) took that panel's place
taken: set = set()                    # ...of those, where that other panel is still open: ours is back when it closes


def pairs(lines: List[Tuple[str, str]]):
    """Rows of the side by side layout: what went next to what came, context on both sides."""
    out = []
    i = 0
    while i < len(lines):
        tag, text = lines[i]
        if tag == " ":
            out.append(((" ", text), (" ", text)))
            i += 1
        elif tag == "\\":
            i += 1
        else:
            dels, adds = [], []
            while i < len(lines) and lines[i][0] in "-\\":
                if lines[i][0] == "-":
                    dels.append(lines[i][1])
                i += 1
            while i < len(lines) and lines[i][0] in "+\\":
                if lines[i][0] == "+":
                    adds.append(lines[i][1])
                i += 1
            for n in range(max(len(dels), len(adds))):
                out.append((("-", dels[n]) if n < len(dels) else (None, ""),
                            ("+", adds[n]) if n < len(adds) else (None, "")))
    return out


TOKEN_RE = re.compile(r"\w+|\s+|[^\w\s]")


def word_spans(old: str, new: str) -> Tuple[List[Tuple[int, int]], List[Tuple[int, int]]]:
    """What changed inside a line that replaced another: the (start, end)
    spans of `old` that went and of `new` that came, by words.  Nothing for
    two lines with too little in common: the line's own tint says it all."""
    if old == new or not old.strip() or not new.strip():
        return [], []
    a, b = TOKEN_RE.findall(old), TOKEN_RE.findall(new)
    if len(a) > 400 or len(b) > 400:
        return [], []
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    blocks = sm.get_opcodes()
    same = sum(len("".join(a[i1:i2]).strip()) for op, i1, i2, _, _ in blocks if op == "equal")
    if same < min(len(old.strip()), len(new.strip())) * 0.25:
        return [], []
    a_at, b_at = [0], [0]
    for t in a:
        a_at.append(a_at[-1] + len(t))
    for t in b:
        b_at.append(b_at[-1] + len(t))

    def spans(text: str, at: List[int], which: int) -> List[Tuple[int, int]]:
        out: List[Tuple[int, int]] = []
        for op in blocks:
            if op[0] == "equal":
                continue
            start, end = at[op[1 + which]], at[op[2 + which]]
            # Not the blanks around what changed.
            while start < end and text[start].isspace():
                start += 1
            while end > start and text[end - 1].isspace():
                end -= 1
            if start == end:
                continue
            # Two changes with only blanks between them: one span.
            if out and not text[out[-1][1]:start].strip():
                out[-1] = (out[-1][0], end)
            else:
                out.append((start, end))
        return out
    return spans(old, a_at, 0), spans(new, b_at, 2)


def show(text: str) -> str:
    """A diff line's text as the tab shows it."""
    return text.rstrip("\r").expandtabs(4)


def open_file_history(window: sublime.Window, repo: str, group: int, path: str,
                      lines: Optional[Tuple[int, int]] = None) -> None:
    """A tab of its own with the commits that changed `path` (or its `lines`,
    first and last, from 1), newest first, and under them what the selected
    one changed there."""
    open_changes(window, repo, group, path=path, history={
        "path": path, "lines": list(lines) if lines else None, "commits": None, "patches": {}, "paths": {}, "first": 0})


def open_changes(window: sublime.Window, repo: str, group: int, path: Optional[str] = None,
                 staged: bool = False, commit: Optional[str] = None, label: Optional[str] = None,
                 history: Optional[dict] = None) -> None:
    """`label` names a commit that is not one of the history's (a stash: stash@{0}).
    `history`: the tab for a file's history (open_file_history), apart from the Changes tab."""
    view = next((v for v in window.views() if v.settings().get(SETTING)
                 and bool(v.settings().get(FILE_HISTORY)) == (history is not None)), None)
    if view is None:
        window.focus_group(group)
        view = window.new_file()
        s = view.settings()
        s.set(SETTING, True)
        s.set(FILE_HISTORY, history is not None)
        prefs = sublime.load_settings("Preferences.sublime-settings")
        pad = int(prefs.get("line_padding_top", 0) or 0) + int(prefs.get("line_padding_bottom", 0) or 0)
        for key, value in {
            "line_numbers": False, "gutter": False, "margin": 0, "fold_buttons": False, "word_wrap": False,
            "highlight_line": False, "scroll_past_end": False, "rulers": [], "draw_white_space": "none",
            "spell_check": False, "line_padding_top": 0, "line_padding_bottom": pad, "git_tab.pad": pad,
            "translate_tabs_to_spaces": True, "tab_size": 4, "mini_diff": False, "show_definitions": False,
            "auto_complete": False, "draw_minimap_border": False, "git_tab.repo": repo,
            # Not a file: language servers keep away (LSP skips views marked repl).
            "repl": True,
        }.items():
            s.set(key, value)
        use_scheme(view, scheme_with_rules(view))
        view.set_scratch(True)
        view.set_read_only(True)
        controllers[view.id()] = Changes(window, view)
    window.focus_view(view)
    from .history import hide_minimap
    hide_minimap(window)
    c = controllers.get(view.id())
    if c is None:
        c = controllers[view.id()] = Changes(window, view)
    c.repo = repo
    c.staged = staged
    c.commit = commit
    c.label = label
    c.path = path
    c.one = path is not None
    c.history = history
    if history is not None and not history["lines"]:
        c.split = False     # a file's history has its timeline beside it: the diff is one column
    c.load(top=True)


def refresh_all(window: sublime.Window) -> None:
    for v in window.views():
        c = controllers.get(v.id())
        if c:
            c.load()


class git_tab_changes(WindowCommand):
    """The Changes tab for the window's repository: what is not staged, or with
    `staged` what is."""

    def run(self, staged: bool = False, path: Optional[str] = None) -> None:
        repo = repo_for_window(self.window)
        if not repo:
            sublime.status_message("Not in a git repository")
            return
        open_changes(self.window, repo, self.window.active_group(), path=path, staged=staged)


class git_tab_changes_key(TextCommand):
    def run(self, edit, action: str) -> None:
        c = controllers.get(self.view.id())
        if c:
            c.key(action)


class git_tab_changes_replace(TextCommand):
    def run(self, edit, text: str) -> None:
        self.view.set_read_only(False)
        self.view.replace(edit, sublime.Region(0, self.view.size()), text)
        self.view.set_read_only(True)
        self.view.sel().clear()
        self.view.sel().add(0)


def unzoom(window: sublime.Window) -> None:
    """The layout as it was before a Changes tab took the whole editor."""
    saved = window.settings().get(ZOOM)
    window.settings().erase(ZOOM)
    if saved and len(saved.get("cells", ())) == window.num_groups():
        window.set_layout(saved)


def owner_of(view: Optional[sublime.View]) -> Optional["Changes"]:
    """The Changes tab a view is, or is a side of."""
    if view is None:
        return None
    return controllers.get(view.id()) or lefts.get(view.id()) or heads.get(view.id())


def settle_panel(w: sublime.Window, view: Optional[sublime.View]) -> None:
    """A Changes tab has its icons in a panel under the editor (some lines'
    history: its icons and commits) while it is the tab shown; another tab
    has the panel that was open before, or none."""
    c = owner_of(view)
    lines = "output." + PANEL
    active = w.active_panel()
    if c and c.head and c.head_panel:
        if active != lines:
            keep_panel(w, active)
            w.run_command("show_panel", {"panel": lines})
            w.focus_view(view)
    elif c:
        shut.discard(w.id())
        taken.discard(w.id())
        c._draw_bar()
    elif w.id() in bars or active == lines:
        bars.pop(w.id(), None)
        w.settings().erase(BAR_OPEN)
        before = w.settings().get(PRIOR)
        w.settings().erase(PRIOR)
        if before:
            w.run_command("show_panel", {"panel": before})
        else:
            w.run_command("hide_panel", {"cancel": True})


def keep_panel(w: sublime.Window, active: Optional[str]) -> None:
    """The output panel that is open, to show again after ours."""
    if active and active.startswith("output.") and active != "output." + PANEL:
        w.settings().set(PRIOR, active)
    elif active != "output." + PANEL and w.id() not in bars:
        w.settings().erase(PRIOR)


class GitTabChangesListener(EventListener):
    def on_close(self, view: sublime.View) -> None:
        if view.id() in controllers:
            # The last tab closed activates nothing: the panel goes then too.
            w = controllers[view.id()].window
            sublime.set_timeout(lambda: w.is_valid() and settle_panel(w, w.active_view()), 50)
        c = controllers.pop(view.id(), None)
        if c and c.window.settings().get(ZOOM):
            # The tab that had the whole editor is closed: the layout comes back.
            sublime.set_timeout(lambda: unzoom(c.window), 10)
        if c and c.left and c.left.is_valid():
            c.left.close()
        if c and c.head:
            # A file's history closed: its timeline, or its panel, goes with it.
            c._drop_head()
        owner = heads.pop(view.id(), None)
        if owner and owner.head is not None and owner.head.id() == view.id():
            # The timeline closed by hand: the history's tab closes too.
            owner.head = None
            if owner.view.is_valid():
                owner.view.close()
        owner = lefts.pop(view.id(), None)
        if owner and owner.left is not None and owner.left.id() == view.id():
            # The "Before" side closed by hand: the tab closes with it.
            owner.left = None
            if owner.view.is_valid():
                owner.view.close()

    def on_activated(self, view: sublime.View) -> None:
        w = view.window()
        s = view.settings()
        # Not for a panel or an input: only a tab says which panel is shown.
        if not w or view.element() is not None or s.get("is_widget") or w.active_group() != (w.get_view_index(view)[0]):
            return
        settle_panel(w, view)

    def on_activated_async(self, view: sublime.View) -> None:
        c = controllers.get(view.id())
        if c and c.files is not None:
            c.load()


# The tab

class Row(NamedTuple):
    tag: str          # " ", "+", "-"
    file: int
    hunk: int
    old: int
    new: int


class Changes:
    def __init__(self, window: sublime.Window, view: sublime.View) -> None:
        self.window = window
        self.view = view
        self.repo = ""
        self.staged = False
        self.commit: Optional[str] = None
        self.label: Optional[str] = None
        self.path: Optional[str] = None
        self.one = True
        self.history: Optional[dict] = None     # a file's history (open_file_history), not the changes
        self.head: Optional[sublime.View] = None            # ...its timeline: the commits, left of the diff
        self.head_panel = False                             # ...or, for some lines' history, a panel under it
        self.head_images: Dict[tuple, str] = {}
        self.head_phantoms: Optional[sublime.PhantomSet] = None
        self.head_width = 0
        self.bar_width = 0
        self.files: Optional[List[FileDiff]] = None
        self.names: List[str] = []
        self.rows: List[Optional[Row]] = []
        self.hunk_rows: List[int] = []
        self.file_rows: List[int] = []          # each file's first line: its header is drawn above it
        self.links: Dict[str, Callable[[], None]] = {}
        self.phantoms = sublime.PhantomSet(view, "git_tab_changes")
        self.width = 0
        self.ticking = False
        self.split = bool(sublime.load_settings("Git.sublime-settings").get("changes_side_by_side", False))
        # The words that changed in a line tinted deeper than the line: the
        # setting changes_word_diff, and the toolbar's "ab" icon.
        self.words = bool(sublime.load_settings("Git.sublime-settings").get("changes_word_diff", True))
        self.left: Optional[sublime.View] = None
        self.left_phantoms: Optional[sublime.PhantomSet] = None
        self.syncing = False
        self.last_y = (-1.0, -1.0)
        self.rescheming = False
        self.word_keys: Dict[int, set] = {}     # a view's id: its word regions' keys

    @property
    def read_only(self) -> bool:
        return bool(self.commit) or self.history is not None

    # Reading

    def load(self, top: bool = False) -> None:
        sublime.set_timeout_async(lambda: self._load(top))

    def _load(self, top: bool) -> None:
        """The diff and the list of files, read with as few git runs as can
        be, side by side: one git status (staged, not staged, new and
        conflicted files at once) and the diff itself."""
        import threading
        if self.history is not None:
            self._load_history(top)
            return
        git = Git(self.repo)
        only = [self.path] if self.one and self.path else []
        out: Dict[str, str] = {}

        def run(key: str, *args: str) -> None:
            out[key] = git.run(*args)

        jobs = []
        if self.commit:
            jobs.append(("diff", ["show", "--format=", "--no-color", "--no-ext-diff", "-U3", "--find-renames",
                                  "--first-parent", "-m", self.commit] + (["--"] + only if only else [])))
            jobs.append(("names", ["show", "--format=", "--name-only", "--first-parent", "-m", self.commit]))
        else:
            jobs.append(("diff", ["diff", "--no-color", "--no-ext-diff", "-U3", "--find-renames"]
                         + (["--cached"] if self.staged else []) + (["--"] + only if only else [])))
            jobs.append(("status", ["status", "--porcelain=v1", "-z", "--untracked-files=all"]))
        threads = [threading.Thread(target=run, args=(key, *args)) for key, args in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        untracked: List[str] = []
        conflicts: List[str] = []
        if self.commit:
            names = out.get("names", "").split("\n")
        else:
            staged, changed = [], []
            items = out.get("status", "").split("\0")
            i = 0
            while i < len(items):
                item = items[i]
                i += 1
                if len(item) < 4:
                    continue
                x, y, path = item[0], item[1], item[3:]
                if x in "RC":
                    i += 1      # the name it had
                if x == "?":
                    untracked.append(path)
                elif x + y in ("DD", "AU", "UD", "UA", "DU", "AA", "UU"):
                    conflicts.append(path)
                else:
                    if x != " ":
                        staged.append(path)
                    if y != " ":
                        changed.append(path)
            names = staged if self.staged else changed + conflicts + untracked
        names = sorted({n for n in names if n}, key=str.lower)
        if self.path and self.path not in names and names and self.one:
            # The file is no longer in this list (staged, say): the first that is.
            self.path = names[0]
            only = [self.path]
            args = jobs[0][1]
            if "--" in args:
                args = args[:args.index("--")]
            out["diff"] = git.run(*args, "--", self.path)
        files = parse_diff(out.get("diff", ""))
        if not self.staged and not self.commit:
            # A conflicted file's diff is a combined one: show it against HEAD,
            # its conflict markers and all.
            if only:
                conflicts = [c for c in conflicts if c in only]
                untracked = [u for u in untracked if u in only]
            if conflicts:
                files = [f for f in files if f.path not in conflicts]
                files += [f._replace(conflicted=True) for f in parse_diff(
                    git.run("diff", "--no-color", "--no-ext-diff", "-U3", "HEAD", "--", *conflicts))]
            files += [untracked_diff(self.repo, p) for p in sorted(untracked)]
        files.sort(key=lambda f: f.path.lower())
        sublime.set_timeout(lambda: self._show(files, names, top))

    def _load_history(self, top: bool) -> None:
        """A file's history: the commits once (with -L, for some lines, git
        gives each one's changes to those lines along with it), then what
        the selected commit changed."""
        git = Git(self.repo)
        h = self.history
        path = h["path"]
        if h["commits"] is None:
            common = ["log", "-n", "100", "--no-color", "--date=format:%d/%m/%y, %H:%M",
                      "--format=\x1e%H\x1f%ad\x1f%an\x1f%s\x1d"]
            if h["lines"]:
                out = git.run(*common, "-L{},{}:{}".format(h["lines"][0], h["lines"][1], path))
            else:
                out = git.run(*common, "--follow", "--name-only", "--", path)
            commits = []
            for record in out.split("\x1e"):
                head, sep, rest = record.partition("\x1d")
                parts = head.split("\x1f")
                if not sep or len(parts) < 4:
                    continue
                commits.append(tuple(parts[:4]))
                if h["lines"]:
                    h["patches"][parts[0]] = rest.lstrip("\n")
                else:
                    h["paths"][parts[0]] = rest.strip() or path     # the name the file had then
            h["commits"] = commits
        hashes = [c[0] for c in h["commits"]]
        if self.commit not in hashes:
            self.commit = hashes[0] if hashes else None
        if not self.commit:
            files: List[FileDiff] = []
        elif h["lines"]:
            files = parse_diff(h["patches"].get(self.commit, ""))
        else:
            files = parse_diff(git.run("show", "--format=", "--no-color", "--no-ext-diff", "-U3", "--first-parent",
                                       "-m", self.commit, "--", h["paths"].get(self.commit, path)))
        sublime.set_timeout(lambda: self._show(files, [path], top))

    def _pick_commit(self, commit: str) -> None:
        self.commit = commit
        self.load()

    def _page_history(self, step: int) -> None:
        h = self.history
        h["first"] = max(0, min(len(h["commits"]) - HISTORY_ROWS, h["first"] + step * HISTORY_ROWS))
        self.draw()

    def _history_block(self, W: int, col: Colors) -> str:
        """The commits of some lines' history, HISTORY_ROWS at a time: version,
        date, author and message; a click shows what that one changed."""
        h = self.history
        commits = h["commits"] or []
        k = self.k
        em = self.view.em_width() or CHAR
        pad = px(3 * k)
        if not commits:
            return self._note("No commit changed {}.".format("these lines" if h["lines"] else "this file"), W, col)
        hashes = [c[0] for c in commits]
        at = hashes.index(self.commit) if self.commit in hashes else 0
        first = max(0, min(h["first"], len(commits) - HISTORY_ROWS))
        if not first <= at < first + HISTORY_ROWS:
            first = max(0, min(at, len(commits) - HISTORY_ROWS))
        h["first"] = first
        total = max(40, int((W - px(24 * k)) / em))
        date_w = max(len(c[1]) for c in commits) + 2
        author_w = min(22, max(len(c[2]) for c in commits) + 2)
        version_w = 10
        message_w = max(10, total - version_w - date_w - author_w)

        def row(cells: List[Tuple[int, str]], color: str, fn: Optional[Callable[[], None]] = None, bg: str = "",
                title: str = "") -> str:
            inner = "".join(cell(w * em, '<span style="color: {};">{}</span>'.format(
                color, nb(fit(text, w - 1)))) for w, text in cells)
            style = "display: block; text-decoration: none; padding: {0}px 0 {0}px {1}px;{2}".format(
                pad, px(12 * k), " background-color: {};".format(bg) if bg else "")
            if fn:
                return '<a href="{}" title="{}" style="{}">{}</a>'.format(self.href(fn), escape(title, quote=True), style, inner)
            return '<div style="{}">{}</div>'.format(style, inner)

        out = [row([(version_w, "Version"), (date_w, "Date"), (author_w, "Author"), (message_w, "Commit Message")],
                   col.muted)]
        if first > 0:
            out.append(row([(total, "▲ {} newer".format(first))], col.muted, lambda: self._page_history(-1)))
        for commit, date, author, subject in commits[first:first + HISTORY_ROWS]:
            out.append(row([(version_w, commit[:8]), (date_w, date), (author_w, author), (message_w, subject)],
                           col.fg, lambda commit=commit: self._pick_commit(commit),
                           col.selected if commit == self.commit else "", subject))
        older = len(commits) - first - HISTORY_ROWS
        if older > 0:
            out.append(row([(total, "▼ {} older".format(older))], col.muted, lambda: self._page_history(1)))
        return '<div style="width: {}px; padding: {}px 0 {}px 0;">{}</div>'.format(
            W - px(8 * k), px(4 * k), px(4 * k), "".join(out))

    def _show(self, files: List[FileDiff], names: List[str], top: bool) -> None:
        if not self.view.is_valid():
            return
        self.files = files
        self.names = names
        title = os.path.basename(self.path) if self.one and self.path else "Changes"
        self.view.set_name(((self.label or "Commit " + self.commit[:8]) + ": " if self.commit else "") + title
                           if self.commit else ("Changes: " + title if self.one and self.path else "Changes"))
        # One syntax per view: one file shows in its own (Python for a .py
        # and so on), every file together as plain text; inside the Changes
        # syntax (scheme.py), which tints a + or - line and keeps the colors.
        base = sublime.find_syntax_for_file(self.path) if self.one and self.path else None
        self.syntax_path = diff_syntax(base)
        self._assign_syntax(self.view)
        position = self.view.viewport_position()
        self.draw()
        self._show_both()
        if top:
            self.view.set_viewport_position((0, 0), False)
            # Again once the phantoms are laid out: they move what "the top" is.
            sublime.set_timeout(lambda: self.view.set_viewport_position((0, 0), False), 60)
        else:
            self.view.set_viewport_position(position, False)
        if not self.ticking:
            self.ticking = True
            sublime.set_timeout(self._tick, 600)

    def _assign_syntax(self, view: sublime.View, waited: bool = False) -> None:
        """The Changes syntax, once Sublime has read the file just written."""
        path = getattr(self, "syntax_path", None)
        if not path or view.settings().get("syntax") == path:
            return
        syntax = sublime.syntax_from_path(path)
        if syntax:
            view.assign_syntax(syntax)
            # A syntax file Sublime only just read loads after the first
            # drawing and takes its phantoms with it: draw again then (only).
            if waited and self.files is not None:
                sublime.set_timeout(lambda: self.view.is_valid() and self.draw(), 150)
        else:
            sublime.set_timeout(lambda: view.is_valid() and self._assign_syntax(view, waited=True), 200)

    def retheme(self) -> None:
        """The theme or the color scheme changed (scheme.refresh_theme): a
        fresh copy of the scheme for each side, then one drawing."""
        if self.rescheming:
            return
        from .scheme import apply_scheme
        self.rescheming = True

        def done() -> None:
            self.rescheming = False
            if self.files is not None and self.view.is_valid():
                self.draw()
        for other in (self.left, None if self.head_panel else self.head):
            if other and other.is_valid():
                apply_scheme(other)
        apply_scheme(self.view, done)

    def _tick(self) -> None:
        if not self.view.is_valid():
            return
        if self.files is not None and (int(self.view.viewport_extent()[0]) != self.width or (
                self.head and self.head.is_valid() and int(self.head.viewport_extent()[0]) != self.head_width)):
            self.draw()
        elif self.files is not None and self._shown():
            wid = self.window.id()
            got = bars.get(wid)
            if got and int(got[0].viewport_extent()[0]) != self.bar_width:
                self._draw_bar()
            elif not got and wid in taken and not self.window.active_panel():
                # The panel that took the icons' place is closed: they are back.
                taken.discard(wid)
                shut.discard(wid)
                self._draw_bar()
        sublime.set_timeout(self._tick, 600)

    # Drawing

    def col(self) -> Colors:
        return Colors(self.view)

    def tint(self, name) -> str:
        """scheme.py's tint `name`, mixed over the page as the scheme draws it
        (or a (color, strength) pair)."""
        col = self.col()
        bg = drawn.hex_rgb(col.bg)
        if name in (ADDED_LINE, DELETED_LINE):
            from .scheme import diff_colors
            return diff_colors(self.view)[name][0]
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
        return '<img src="{}" width="{}" height="{}">'.format(drawn.icon(name, color, s * 2, LOW[1], LOW[0]), s, s)

    def rise(self) -> int:
        """How far an icon's middle is above the middle of the text beside it
        (measured: the capitals' middle is a third of the font's size above
        the baseline).  A pressed toggle's fill is raised by as much, to be
        around its icon."""
        font = float(self.view.settings().get("font_size") or 12)
        return max(0, int(round(LOW[0] * 11 / 24 * ICON * self.k - 0.333 * font)))

    def icon(self, name: str, title: str, fn: Callable[[], None], active: bool = False,
             size: float = ICON, pad_v: float = 3, color: str = "") -> str:
        col = self.col()
        bg = " background-color: {};".format(self.fill()) if active else ""
        up = self.rise()
        return ('<a href="{}" title="{}" style="text-decoration: none; padding: {}px {}px {}px {}px; border-radius: {}px;{}">{}</a>'
                .format(self.href(fn), escape(title), px(pad_v * self.k) + up, px(5 * self.k),
                        max(0, px(pad_v * self.k) - up), px(5 * self.k), px(4 * self.k), bg,
                        self.img(name, color or self.ink(), size)))

    def fill(self) -> str:
        """Behind a button and a pressed toggle: the text color at a fifth over
        the page, so that it stands out from the bar it is on."""
        return self.tint((self.col().fg, 0.2))

    def readable(self, color: str) -> str:
        """`color` for text on the page: darkened (lightened on a dark page) until it reads at 4.6:1."""
        return hexc(strong(drawn.hex_rgb(color), drawn.hex_rgb(self.col().bg), 4.6))

    def ink(self) -> str:
        """The icons and a button's label: the text color, darkened (lightened
        on a dark page) until it reads at 12:1 on the page; a scheme's own
        text color may be a gray."""
        col = self.col()
        return hexc(strong(drawn.hex_rgb(col.fg), drawn.hex_rgb(col.bg), 12.0))

    def button(self, label: str, fn: Callable[[], None], kind: str = "soft") -> str:
        """A filled button: "soft" (neutral), "success" (solid green), "primary" (solid purple)."""
        col = self.col()
        bg, fg = {
            # The scheme's green, darkened until white reads on it.
            "success": (hexc(strong(col.base["green"], (255, 255, 255), 4.5)), "#ffffff"),
            "primary": (col.primary, col.on_primary),
        }.get(kind, (self.fill(), self.ink()))
        # The border is the fill: the button keeps the size it had with an outline.
        return ('<a href="{}" style="text-decoration: none; color: {}; background-color: {}; border: 1px solid {};'
                ' border-radius: {}px; padding: {}px {}px;">{}</a>'.format(
                    self.href(fn), fg, bg, bg, px(4 * self.k), px(3 * self.k), px(8 * self.k), nb(label)))

    @property
    def k(self) -> float:
        return (self.view.em_width() or CHAR) / CHAR

    def draw(self) -> None:
        if self.split:
            self._draw_split()
        else:
            if self.left and self.left.is_valid():
                left, self.left = self.left, None
                left.close()
            self._draw_unified()
        if self.history is not None and self.view.is_valid():
            self._draw_head()
        if self.view.is_valid():
            self._draw_bar()

    # The icons: one line in an input panel (Sublime's own, under the editor,
    # one line tall), where they stay while the diff scrolls.  One panel a
    # window: the tab shown draws it (settle_panel).  Find or a prompt takes
    # its place; it is back when the tab is next the one shown.

    def _shown(self) -> bool:
        return owner_of(self.window.active_view()) is self

    def _draw_bar(self) -> None:
        if self.paneled() or self.files is None or not self._shown():
            return
        w = self.window
        wid = w.id()
        got = bars.get(wid)
        if not got:
            # A panel of ours from before the package was loaded again is still
            # open, and nothing here knows its view: a new one takes its place.
            ours = bool(w.settings().get(BAR_OPEN)) and w.active_panel() == "input"
            if wid in shut or (w.active_panel() == "input" and not ours):
                return      # another panel has the place, or someone's prompt is open
            keep_panel(w, w.active_panel())
            focused = w.active_view()
            mark: list = []

            def closed() -> None:
                # By another panel (we take ours out of bars before hiding it).
                if bars.get(wid) and bars[wid][2] is mark:
                    del bars[wid]
                    shut.add(wid)
                    w.settings().erase(BAR_OPEN)
                    # Closed by hand (escape), no panel is open after it and it
                    # stays closed; another panel in its place (a terminal,
                    # Find) and it is back when that one closes (_tick).
                    sublime.set_timeout(lambda: w.is_valid() and w.active_panel() and taken.add(wid), 100)
            v = w.show_input_panel("", "", None, None, closed)
            s = v.settings()
            s.set("color_scheme", self.view.settings().get("color_scheme"))
            s.set("line_padding_top", 0)
            s.set("line_padding_bottom", 0)
            v.set_read_only(True)
            v.erase_phantoms("git_tab_changes_bar")     # the widget is Sublime's one: of the time before
            got = bars[wid] = (v, sublime.PhantomSet(v, "git_tab_changes_bar"), mark)
            w.settings().set(BAR_OPEN, True)
            if focused:
                w.focus_view(focused)
        v, phantoms = got[0], got[1]
        if not w.settings().get(BAR_OPEN):
            w.settings().set(BAR_OPEN, True)    # a panel this one replaced says, late, that it closed
        # The panel's scheme is the tab's as it is now, not as it was when the panel was made.
        scheme = self.view.settings().get("color_scheme")
        if scheme and v.settings().get("color_scheme") != scheme:
            v.settings().set("color_scheme", scheme)
        em = self.view.em_width() or CHAR
        self.bar_width = int(v.viewport_extent()[0])
        # A panel only just made has no width yet: the tab's own, then (_tick draws again).
        W = max(px(30 * em), (self.bar_width or int(self.view.viewport_extent()[0])) - 2)
        phantoms.update([sublime.Phantom(sublime.Region(0), self._body(self._toolbar(W, self.col(), self.files or [], True)),
                                         sublime.LAYOUT_INLINE, self._navigate)])

    # A file's history: left of the diff its timeline, a view of its own
    # shown next to the tab (as a side by side view's "Before" side is): a
    # line of commits, newest first, each a dot and its subject; a click
    # shows what that one changed.  It scrolls apart from the diff.

    # Some lines' history: the icons and the commits, a table, in a panel
    # (Sublime's own, under the editor), as wide as the window, so that they
    # stay where they are while the diff scrolls and no line of a side by
    # side view's two sides runs through them.

    def paneled(self) -> bool:
        return self.history is not None and bool(self.history["lines"])

    def _drop_head(self) -> None:
        head, self.head = self.head, None
        if not head:
            return
        if self.head_panel:
            self.window.destroy_output_panel(PANEL)
        else:
            heads.pop(head.id(), None)
            if head.is_valid():
                head.close()

    def _head_panel(self) -> sublime.View:
        w = self.window
        v = w.create_output_panel(PANEL, True)
        s = v.settings()
        for key in ("line_padding_top", "line_padding_bottom", "git_tab.pad", "color_scheme", "git_tab.repo"):
            s.set(key, self.view.settings().get(key))
        for key, value in {
            "line_numbers": False, "gutter": False, "margin": 0, "fold_buttons": False, "word_wrap": False,
            "highlight_line": False, "scroll_past_end": False, "rulers": [], "draw_white_space": "none",
            "spell_check": False, "mini_diff": False, "show_definitions": False, "auto_complete": False,
            "repl": True, HEAD: True,
        }.items():
            s.set(key, value)
        v.run_command("git_tab_changes_replace", {"text": " "})
        self.head = v
        self.head_panel = True
        self.head_phantoms = sublime.PhantomSet(v, "git_tab_changes_head")
        keep_panel(w, w.active_panel())
        w.run_command("show_panel", {"panel": "output." + PANEL})
        w.focus_view(self.view)
        return v

    def _draw_head_panel(self) -> None:
        head = self._head()
        em = self.view.em_width() or CHAR
        self.head_width = int(head.viewport_extent()[0])
        # A panel only just made has no width yet: the tab's own, then (_tick draws again).
        W = max(px(30 * em), (self.head_width or int(self.view.viewport_extent()[0])) - 2)
        col = self.col()
        self.view.set_name("History: " + (os.path.basename(self.path) if self.path else "file"))
        self.head_phantoms.update([
            sublime.Phantom(sublime.Region(0), self._body(self._toolbar(W, col, self.files or [])),
                            sublime.LAYOUT_INLINE, self._navigate),
            sublime.Phantom(sublime.Region(head.size()), self._body(self._history_block(W, col)),
                            sublime.LAYOUT_BLOCK, self._navigate),
        ])

    def _head(self) -> sublime.View:
        if self.head and self.head.is_valid() and self.head_panel == self.paneled():
            return self.head
        self._drop_head()       # the tab had the other kind of history
        if self.paneled():
            return self._head_panel()
        self.head_panel = False
        w = self.window
        first = self.left if self.left and self.left.is_valid() else self.view
        group, index = w.get_view_index(first)
        w.focus_group(group)
        v = w.new_file()
        w.set_view_index(v, group, max(0, index))
        s = v.settings()
        for key in ("line_padding_top", "line_padding_bottom", "git_tab.pad", "color_scheme", "git_tab.repo"):
            s.set(key, self.view.settings().get(key))
        for key, value in {
            "line_numbers": False, "gutter": False, "margin": 0, "fold_buttons": False, "word_wrap": False,
            "highlight_line": True, "scroll_past_end": False, "rulers": [], "draw_white_space": "none",
            "spell_check": False, "mini_diff": False, "show_definitions": False, "auto_complete": False,
            "caret_extra_width": 0, "caret_style": "solid", "repl": True, HEAD: True,
        }.items():
            s.set(key, value)
        use_scheme(v, scheme_with_rules(v))       # with the selected row's tint for the caret's line
        v.set_scratch(True)
        v.set_read_only(True)
        self.head = v
        heads[v.id()] = self
        self.head_phantoms = sublime.PhantomSet(v, "git_tab_changes_head")
        self._show_both()
        return v

    def _head_image(self, where: str, lh: int, mid: float) -> str:
        """A row's piece of the timeline: the dot, and the line to the rows
        above and below it (`where`: "first", "last", "only" or "")."""
        k = self.k
        key = (where, lh, mid, k)
        if key not in self.head_images:
            color = lane_color(0)
            top = mid if where in ("first", "only") else 0.0
            bottom = mid if where in ("last", "only") else 1.0
            shapes = (("seg", (0, top), (0, bottom), color),) if bottom > top else ()
            shapes += (("disc", (0, mid), DOT * k * 2, color),)
            self.head_images[key] = drawn.graph_row(px(LANE * 2 * k) * 2, lh * 2, LANE * k * 2, LANE * k * 2,
                                                    LINE_W * k * 2, DOT * k * 2, shapes, None)
        return self.head_images[key]

    def _draw_head(self) -> None:
        if self.paneled():
            return self._draw_head_panel()
        head = self._head()
        h = self.history
        commits = h["commits"] or []
        em = self.view.em_width() or CHAR
        k = self.k
        self.head_width = int(head.viewport_extent()[0])
        # A view only just made has no width yet: the tab's own, then (_tick draws again).
        W = max(px(24 * em), (self.head_width or int(self.view.viewport_extent()[0])) - 2)
        col = self.col()
        head.set_name("History: " + (os.path.basename(self.path) if self.path else "file"))
        self.view.set_name("Commit " + self.commit[:8] if self.commit else "Changes")
        # Line 0 has the bar, as tall as the diff's; then a line a commit.
        text = "\n".join([" "] + ["  "] * len(commits))
        if head.substr(sublime.Region(0, head.size())) != text:
            head.run_command("git_tab_changes_replace", {"text": text})
        lines = h["lines"]
        what = "{} commit{}, {}".format(len(commits), "" if len(commits) == 1 else "s", "the file" if not lines
                                       else "line {}".format(lines[0]) if lines[0] == lines[1]
                                       else "lines {}–{}".format(*lines))
        bar = ('<div style="width: {w}px; padding: {p}px 0 {p}px {pl}px; background-color: {bg};'
               ' border-bottom: 1px solid {line};"><span style="padding: {iv}px {ih}px;">{img}</span>'
               '<span style="color: {fg};">{what}</span></div>').format(
            w=W - px(8 * k), p=px(6 * k), pl=px(8 * k), bg=col.button_bg, line=col.border, iv=px(3 * k),
            ih=px(5 * k), img=self.img("blank", col.strong), fg=col.muted, what=nb(what))
        out = [sublime.Phantom(sublime.Region(0), self._body(bar), sublime.LAYOUT_INLINE, self._navigate)]
        if not commits:
            out.append(sublime.Phantom(sublime.Region(head.size()), self._body(self._note(
                "No commit changed {}.".format("these lines" if lines else "this file"), W, col)),
                sublime.LAYOUT_BLOCK, self._navigate))
        lh = int(round(head.line_height()))
        # The text sits above the line's padding: the dots at its middle.
        mid = (lh - (head.settings().get("git_tab.pad", 0) or 0)) / 2 / lh
        gw = px(LANE * 2 * k)
        total = max(12, int((W - gw - px(8 * k)) / em) - 1)
        date_w = (max(len(c[1]) for c in commits) + 1) if commits and total >= 60 else 0
        selected = 0
        for i, (commit, date, author, subject) in enumerate(commits):
            if commit == self.commit:
                selected = i + 1
            where = "only" if len(commits) == 1 else "first" if i == 0 else "last" if i == len(commits) - 1 else ""
            href = self.href(lambda commit=commit: self._pick_commit(commit))
            title = escape("{} · {} · {}".format(commit[:8], author, date), quote=True)
            row = ('<a href="{h}" title="{t}" style="text-decoration: none;"><img src="{src}" width="{gw}" height="{lh}"></a>'
                   ).format(h=href, t=title, src=self._head_image(where, lh, mid), gw=gw, lh=lh)
            label = ('<a href="{h}" title="{t}" style="text-decoration: none;">{subject}{date}</a>').format(
                h=href, t=title,
                subject=cell((total - date_w) * em, '<span style="color: {};">{}</span>'.format(
                    col.fg, nb(fit(subject, total - date_w - 1)))),
                date=cell(date_w * em, '<span style="color: {};">{}</span>'.format(col.muted, nb(date)), "right")
                if date_w else "")
            at = head.text_point(i + 1, 0)
            out.append(sublime.Phantom(sublime.Region(at), self._body(row), sublime.LAYOUT_INLINE, self._navigate))
            out.append(sublime.Phantom(sublime.Region(at + 1), self._body(label), sublime.LAYOUT_INLINE, self._navigate))
        self.head_phantoms.update(out)
        # The caret on the selected commit's line: the scheme highlights it.
        head.sel().clear()
        if selected:
            head.sel().add(sublime.Region(head.text_point(selected, 0)))

    def _draw_unified(self) -> None:
        v = self.view
        files = self.files or []
        em = v.em_width() or CHAR
        k = self.k
        self.width = int(v.viewport_extent()[0])
        W = max(px(30 * em), self.width - 2)
        self.links = {}
        col = self.col()
        pad = v.settings().get("git_tab.pad", 0) or 0

        max_no = max([h.old_start + len(h.lines) for f in files for h in f.hunks]
                     + [h.new_start + len(h.lines) for f in files for h in f.hunks] + [99])
        nw = len(str(max_no))
        gutter_px = px((nw + 2) * em) + 6    # the number, and room for the border
        gutter_px += px(em)                               # the gap before the code
        cols = max(20, int((W - gutter_px) / em) - 1)

        # Line 0 is one blank: the toolbar's phantom before it, the first
        # header's after it.  Two phantoms at one point do not keep their order.
        lines: List[str] = [" "]
        rows: List[Optional[Row]] = [None]
        blocks: Dict[int, List[str]] = {}
        hunk_rows: List[int] = []
        file_rows: List[int] = []
        added_lines: List[int] = []
        deleted_lines: List[int] = []
        pills: List[tuple] = []         # (line, icons, tag): annotations at the line's right edge
        words: Dict[str, List[tuple]] = {"+": [], "-": []}    # (line, start, end): what changed in it
        for fi, f in enumerate(files):
            file_rows.append(len(lines))
            blocks.setdefault(len(lines) - 1, []).append(self._file_header(f, W, col))
            if not f.hunks:
                blocks[len(lines) - 1].append(self._note("Binary file" if f.binary else "No changes in the text", W, col))
            for hi, h in enumerate(f.hunks):
                blocks.setdefault(len(lines) - 1, []).append(self._hunk_header(f, h, W, col))
                hunk_rows.append(len(lines))
                old, new = h.old_start, h.new_start
                icons = self._hunk_icons(f, h)
                changed: List[tuple] = []       # (line, length, tag): where the icons may go
                context: List[tuple] = []       # ...and failing those
                # A deleted line and the added one that took its place: the
                # words that differ are tinted deeper.  The n-th deleted line
                # of a run is `went[n]`, to meet the n-th added one.
                went: List[Tuple[int, str]] = []
                came = 0
                for tag, text in h.lines:
                    if tag == "\\":
                        continue
                    text = tag + show(text)
                    if tag == "-":
                        if came:
                            went, came = [], 0
                        went.append((len(lines), text))
                    elif tag == "+":
                        if came < len(went):
                            line, before = went[came]
                            gone, new_ = word_spans(before[1:], text[1:])
                            words["-"] += [(line, a + 1, b + 1) for a, b in gone]
                            words["+"] += [(len(lines), a + 1, b + 1) for a, b in new_]
                        came += 1
                    else:
                        went, came = [], 0
                    if tag != " ":
                        # The tint (the syntax's, through the newline) runs to the right edge by itself.
                        changed.append((len(lines), len(text), tag))
                        (added_lines if tag == "+" else deleted_lines).append(len(lines))
                    else:
                        context.append((len(lines), len(text), tag))
                    lines.append(text)
                    rows.append(Row(tag, fi, hi, old if tag != "+" else 0, new if tag != "-" else 0))
                    if tag != "+":
                        old += 1
                    if tag != "-":
                        new += 1
                if icons and changed:
                    line, _, tag = self._pill_line(changed + context, cols, len(icons))
                    pills.append((line, icons, tag))
        if not files:
            blocks.setdefault(0, []).append(self._note("Nothing {}.".format(
                "staged" if self.staged else "changed"), W, col))
        self.rows = rows
        self.hunk_rows = hunk_rows
        self.file_rows = file_rows

        # Ending in a newline: the last line's tint runs through it to the edge too.
        v.run_command("git_tab_changes_replace", {"text": "\n".join(lines) + "\n"})
        # The tints are the syntax's (scheme.py): a region's fill would paint
        # over the syntax colors.
        v.erase_regions("git_tab_added")
        v.erase_regions("git_tab_deleted")
        self._words(v, words if self.words else {})

        # The icons are in the panel under the diff (_draw_bar, _draw_head_panel).
        phantoms = []
        for line, htmls in blocks.items():
            # At the end of the line, apart from the numbers' phantom at its start.
            # Line 0 is blank: its headers in it, not under it, so no gap is above them.
            phantoms.append(sublime.Phantom(sublime.Region(v.line(v.text_point(line, 0)).end() if line else 0),
                                            self._body("".join(htmls)),
                                            sublime.LAYOUT_BLOCK if line else sublime.LAYOUT_INLINE, self._navigate))
        self._pills(v, pills, col)
        added_bg, deleted_bg = self.tint(ADDED_GUTTER), self.tint(DELETED_GUTTER)
        cell_w = (nw + 2) * em
        for i, r in enumerate(rows):
            if r is None:
                continue
            bg = added_bg if r.tag == "+" else deleted_bg if r.tag == "-" else ""
            marker_color = col.muted
            # One number: the line's in the new file, or for a deleted line
            # its number in the old one; the + or - before the code tells which.
            number = r.old if r.tag == "-" else r.new
            inner = cell(cell_w, nb(str(number) if number else ""), "right")
            # A link, as the history's rows: the padding below the text then
            # counts, so the tint is as tall as the line's.  Clicking opens
            # the file at that line.
            path = files[r.file].path if files else ""
            html = ('<a href="{h}" title="Open {t}" style="display: block; text-decoration: none; width: {w}px;'
                    ' color: {fg}; padding-bottom: {pb}px; border-right: 1px solid {line};{bg}">{inner}</a>').format(
                h=self.href(lambda p=path, n=(r.new or r.old): actions.open_file(self.window, self.repo, p, n)),
                t=escape(path), w=gutter_px - em, fg=col.muted, pb=pad, line=col.border,
                bg=" background-color: {};".format(bg) if bg else "", inner=inner)
            phantoms.append(sublime.Phantom(sublime.Region(v.text_point(i, 0)), self._body(html),
                                            sublime.LAYOUT_INLINE, self._navigate))
        self.phantoms.update(phantoms)

    # Side by side: the text before on the left, in a view of its own shown
    # next to this one (two selected tabs share the group), so both sides keep
    # their syntax colors.  Blank lines on one side keep the rows level; the
    # two scroll together.

    def set_split(self, split: bool) -> None:
        self.split = split
        sublime.load_settings("Git.sublime-settings").set("changes_side_by_side", split)
        sublime.save_settings("Git.sublime-settings")
        if not split and self.left and self.left.is_valid():
            left, self.left = self.left, None
            left.close()
        self.draw()
        self._show_both()

    def toggle_words(self) -> None:
        self.words = not self.words
        sublime.load_settings("Git.sublime-settings").set("changes_word_diff", self.words)
        sublime.save_settings("Git.sublime-settings")
        self.draw()

    def _show_both(self) -> None:
        """The tab's views next to each other: a file's history's timeline,
        the "Before" side of a side by side view, the tab itself."""
        if not self.view.is_valid():
            return
        sheets = [v.sheet() for v in (None if self.head_panel else self.head, self.left) if v and v.is_valid()]
        if sheets:
            self.window.select_sheets(sheets + [self.view.sheet()])
            self.window.focus_view(self.view)

    def _companion(self) -> sublime.View:
        if self.left and self.left.is_valid():
            return self.left
        w = self.window
        group, index = w.get_view_index(self.view)
        w.focus_group(group)
        v = w.new_file()
        w.set_view_index(v, group, max(0, index))
        s = v.settings()
        for key in ("line_padding_top", "line_padding_bottom", "git_tab.pad", "color_scheme", "tab_size",
                    "git_tab.repo"):
            s.set(key, self.view.settings().get(key))
        for key, value in {
            "line_numbers": False, "gutter": False, "margin": 0, "fold_buttons": False, "word_wrap": False,
            "highlight_line": False, "scroll_past_end": False, "rulers": [], "draw_white_space": "none",
            "spell_check": False, "mini_diff": False, "show_definitions": False, "auto_complete": False,
            "repl": True, "git_tab.changes_left": True,
        }.items():
            s.set(key, value)
        self._assign_syntax(v)
        v.set_scratch(True)
        v.set_read_only(True)
        v.set_name("Before")
        self.left = v
        lefts[v.id()] = self
        self.left_phantoms = sublime.PhantomSet(v, "git_tab_changes_left")
        return v

    def _sync(self) -> None:
        """Scroll the two sides together."""
        if not (self.split and self.left and self.left.is_valid() and self.view.is_valid()):
            self.syncing = False
            return
        a, b = self.view.viewport_position(), self.left.viewport_position()
        if a[1] != self.last_y[0]:
            self.left.set_viewport_position((b[0], a[1]), False)
            self.last_y = (a[1], a[1])
        elif b[1] != self.last_y[1]:
            self.view.set_viewport_position((a[0], b[1]), False)
            self.last_y = (b[1], b[1])
        sublime.set_timeout(self._sync, 30)

    def _draw_split(self) -> None:
        right = self.view
        left = self._companion()
        files = self.files or []
        em = right.em_width() or CHAR
        self.width = int(right.viewport_extent()[0])
        self.links = {}
        col = self.col()
        pad = right.settings().get("git_tab.pad", 0) or 0
        widths = {"r": max(px(24 * em), self.width - 2), "l": max(px(24 * em), int(left.viewport_extent()[0]) - 2)}

        max_no = max([h.old_start + len(h.lines) for f in files for h in f.hunks]
                     + [h.new_start + len(h.lines) for f in files for h in f.hunks] + [99])
        nw = len(str(max_no))
        gutter_px = px((nw + 2) * em) + 6 + px(em)
        cols = {side: max(10, int((widths[side] - gutter_px) / em) - 1) for side in widths}

        text = {"l": [" "], "r": [" "]}
        rows: Dict[str, List[Optional[Row]]] = {"l": [None], "r": [None]}
        blocks: Dict[int, List[Callable[[int], str]]] = {}
        tinted = {"l": [], "r": []}
        words = {"l": {"+": [], "-": []}, "r": {"+": [], "-": []}}
        pills: List[tuple] = []         # (right side line, icons, tag)
        hunk_rows: List[int] = []
        file_rows: List[int] = []
        for fi, f in enumerate(files):
            at = len(text["r"]) - 1
            file_rows.append(at + 1)
            blocks.setdefault(at, []).append(lambda W, f=f: self._file_header(f, W, col))
            if not f.hunks:
                blocks[at].append(lambda W, f=f: self._note("Binary file" if f.binary else "No changes in the text", W, col))
            for hi, h in enumerate(f.hunks):
                blocks.setdefault(len(text["r"]) - 1, []).append(lambda W, f=f, h=h: self._hunk_header(f, h, W, col))
                hunk_rows.append(len(text["r"]))
                old, new = h.old_start, h.new_start
                icons = self._hunk_icons(f, h)
                changed: List[tuple] = []       # right side (line, length, tag): where the icons may go
                context: List[tuple] = []       # ...and failing those
                for (lt, ltext), (rt, rtext) in pairs(h.lines):
                    pill_here = lt not in (" ", None) or rt not in (" ", None)
                    if lt == "-" and rt == "+":
                        gone, new_ = word_spans(show(ltext), show(rtext))
                        words["l"]["-"] += [(len(text["l"]), a + 1, b + 1) for a, b in gone]
                        words["r"]["+"] += [(len(text["r"]), a + 1, b + 1) for a, b in new_]
                    for side, tag, body in (("l", lt, ltext), ("r", rt, rtext)):
                        if tag is None:
                            if pill_here and side == "r":
                                changed.append((len(text[side]), 0, None))
                            text[side].append("")
                            rows[side].append(Row("~", fi, hi, 0, 0))
                            continue
                        body = tag + body.rstrip("\r").expandtabs(4)
                        n = old if side == "l" else new
                        if side == "r":
                            (changed if pill_here else context).append((len(text[side]), len(body), rt))
                        if tag != " ":
                            tinted[side].append(len(text[side]))
                        text[side].append(body)
                        rows[side].append(Row(tag, fi, hi, n if side == "l" else 0, n if side == "r" else 0))
                    if lt is not None:
                        old += 1
                    if rt is not None:
                        new += 1
                if icons and changed:
                    line, _, tag = self._pill_line(changed + context, cols["r"], len(icons))
                    pills.append((line, icons, tag))
        if not files:
            blocks.setdefault(0, []).append(lambda W: self._note("Nothing {}.".format(
                "staged" if self.staged else "changed"), W, col))
        self.rows = rows["r"]
        self.hunk_rows = hunk_rows
        self.file_rows = file_rows

        added_bg, deleted_bg = self.tint(ADDED_GUTTER), self.tint(DELETED_GUTTER)
        for side, view in (("l", left), ("r", right)):
            W = widths[side]
            view.run_command("git_tab_changes_replace", {"text": "\n".join(text[side]) + "\n"})
            self._assign_syntax(view)
            view.erase_regions("git_tab_added")
            view.erase_regions("git_tab_deleted")
            self._words(view, words[side] if self.words else {})
            # The icons are once, in the panel under the two (_draw_bar, _draw_head_panel).
            out = []
            for line, makers in blocks.items():
                out.append(sublime.Phantom(sublime.Region(view.line(view.text_point(line, 0)).end() if line else 0),
                                           self._body("".join(m(W) for m in makers)),
                                           sublime.LAYOUT_BLOCK if line else sublime.LAYOUT_INLINE, self._navigate))
            for i, r in enumerate(rows[side]):
                if r is None:
                    continue
                bg = added_bg if r.tag == "+" else deleted_bg if r.tag == "-" else ""
                number = r.old if side == "l" else r.new
                inner = cell((nw + 2) * em, nb(str(number) if number else ""), "right")
                path = files[r.file].path if files else ""
                html = ('<a href="{h}" style="display: block; text-decoration: none; width: {w}px; color: {fg};'
                        ' padding-bottom: {pb}px; border-right: 1px solid {line};{bg}">{inner}</a>').format(
                    h=self.href(lambda p=path, n=number, s=side: s == "r" and actions.open_file(
                        self.window, self.repo, p, n)),
                    w=gutter_px - em, fg=col.muted, pb=pad, line=col.border,
                    bg=" background-color: {};".format(bg) if bg else "", inner=inner)
                out.append(sublime.Phantom(sublime.Region(view.text_point(i, 0)), self._body(html),
                                           sublime.LAYOUT_INLINE, self._navigate))
            self._pills(view, pills if side == "r" else [], col)
            (self.left_phantoms if side == "l" else self.phantoms).update(out)
        if not self.syncing:
            self.syncing = True
            self.last_y = (-1.0, -1.0)
            sublime.set_timeout(self._sync, 30)

    def _words(self, view: sublime.View, words: Dict[str, List[tuple]]) -> None:
        """The words that changed in a line, tinted deeper than the line: a
        fill over the line's tint.  Each token gets the word scope of its own
        style (scheme.word_scope), so that it keeps its syntax color."""
        from .scheme import word_scope
        groups: Dict[str, List[sublime.Region]] = {}
        styles: Dict[str, dict] = {}
        for tag, name in (("+", "added"), ("-", "deleted")):
            for line, a, b in words.get(tag, ()):
                span = sublime.Region(view.text_point(line, a), view.text_point(line, b))
                for r, scopes in view.extract_tokens_with_scopes(span):
                    r = sublime.Region(max(r.a, span.a), min(r.b, span.b))
                    if r.empty():
                        continue
                    if scopes not in styles:
                        styles[scopes] = view.style_for_scope(scopes)
                    regions = groups.setdefault(word_scope(view, name, styles[scopes]), [])
                    if regions and regions[-1].b == r.a:
                        regions[-1] = sublime.Region(regions[-1].a, r.b)
                    else:
                        regions.append(r)
        old = self.word_keys.get(view.id(), set())
        for key in old - set(groups):
            view.erase_regions(key)
        for scope, regions in groups.items():
            view.add_regions(scope, regions, scope, "", sublime.DRAW_NO_OUTLINE | sublime.HIDE_ON_MINIMAP)
        self.word_keys[view.id()] = set(groups)

    def _body(self, inner: str) -> str:
        from .history import font_css
        return ('<body style="margin: 0; padding: 0; background-color: transparent;' + font_css(self.view)
                + '">{}</body>').format(inner)

    def _toolbar(self, W: int, col: Colors, files: List[FileDiff], slim: bool = False) -> str:
        """One line whatever the width: the summary goes first, then the buttons.
        `slim`: in the input panel, which has its own edge and is one line tall."""
        k = self.k
        em = self.view.em_width() or CHAR
        I = self.icon
        # The whole editor for the changes (the other groups folded away),
        # or back to the layout as it was.  Not on a file's history: that
        # tab already has the editor to itself.
        # Colors say what an icon is for: the scheme's purple for the whole
        # editor, its blue for moving between files, green and yellow for
        # staging; the ones that only change the view are a quieter gray.
        tones = col.icons
        quiet = hexc(strong(drawn.hex_rgb(col.fg), drawn.hex_rgb(col.bg), 5.5))
        zoom = [] if self.history is not None else [
            I("left_bold", "Back", self.unzoom, color=tones["purple"]) if self.zoomed()
            else I("maximize_bold", "Use the whole editor", self.zoom, color=tones["purple"]),
            "&nbsp;",
        ]
        icons = zoom + [
            I("unified", "Unified", lambda: self.set_split(False), active=not self.split, color=quiet),
            I("split", "Side by side", lambda: self.set_split(True), active=self.split, color=quiet),
            "&nbsp;",
        ] + [
            I("words", "Highlight the words that changed", self.toggle_words, active=self.words, color=quiet),
            "&nbsp;",
            I("list", "Every file", self.all_files, active=not self.one, color=quiet),
            I("file", "One file", self.one_file, active=self.one, color=quiet),
            "&nbsp;",
            I("up_bold", *(("Previous change", lambda: self.jump(-1)) if self.history is not None
                      else ("Previous file", lambda: self.jump_file(-1))), color=tones["blue"]),
            I("down_bold", *(("Next change", lambda: self.jump(1)) if self.history is not None
                        else ("Next file", lambda: self.jump_file(1))), color=tones["blue"]),
            "&nbsp;",
        ]
        if self.history is not None and not self.paneled():
            icons = icons[3:]       # ...nor side by side: its timeline is beside it already
        count, gaps = (8, 5) if zoom else (7, 4) if self.paneled() else (5, 3)
        icons_px = count * (px(ICON * k) + 2 * px(5 * k)) + gaps * em
        n = len(self.names)
        added = sum(f.added for f in files)
        deleted = sum(f.deleted for f in files)
        where = (self.label or "commit " + self.commit[:8]) if self.commit else "staged" if self.staged else "not staged"
        if self.history is not None:
            count = len(self.history["commits"] or [])
            lines = self.history["lines"]
            what = "{} commit{}, {}".format(count, "" if count == 1 else "s", "the file" if not lines
                                           else "line {}".format(lines[0]) if lines[0] == lines[1]
                                           else "lines {}–{}".format(*lines))
        elif self.one and self.path in self.names:
            what = "{} of {} file{}, {}".format(self.names.index(self.path) + 1, n, "" if n == 1 else "s", where)
        else:
            what = "{} file{}, {}".format(len(files), "" if len(files) == 1 else "s", where)
        stats = "+{} −{}".format(added, deleted)
        summary = ('<span style="color: {};">{}</span>&nbsp;&nbsp;<span style="color: {};">+{}</span>'
                   '&nbsp;<span style="color: {};">−{}</span>').format(self.readable(tones["blue"]), nb(what), self.green(), added,
                                                                      self.red(), deleted)
        summary_px = (len(what) + 2 + len(stats)) * em
        # One file shown: the plus stages that file (the minus takes it out of
        # what is staged).  Every file: all of them.  Commit is the Git tab's,
        # beside the list of files.
        if not self.read_only and files:
            paths = [f.path for f in files]
            if self.staged:
                icons += [I("minus_box", "Unstage the file", lambda: actions.unstage(self.window, self.repo, paths),
                            color=tones["yellow"], size=ICON * 1.15) if self.one
                          else I("minus_box", "Unstage all", lambda: actions.unstage_all(self.window, self.repo),
                                 color=tones["yellow"], size=ICON * 1.15), "&nbsp;"]
            else:
                icons += [I("plus_box", "Stage the file", lambda: actions.stage(self.window, self.repo, paths),
                            color=tones["green"], size=ICON * 1.15) if self.one
                          else I("plus_box", "Stage all", lambda: actions.stage_all(self.window, self.repo),
                                 color=tones["green"], size=ICON * 1.15), "&nbsp;"]
            icons_px += px(ICON * 1.15 * k) + 2 * px(5 * k) + em
        room = W - px(24 * k)
        show_summary = icons_px + summary_px <= room
        left = "".join(icons) + (summary if show_summary else "")
        # The line's own middle is under the bar's: less room above it than below.
        lift = px(1.5 * k)
        return ('<div style="width: {w}px; padding: {pt}px 0 {pb}px {pl}px;{edge}">{l}{r}</div>').format(
            w=W - px(8 * k), pt=max(0, px((3 if slim else 6) * k) - lift), pb=px((3 if slim else 6) * k) + lift + 1,
            pl=px(8 * k),
            # The panel is the theme's, darker than the page: the page's color under the icons.
            edge=" background-color: {}; border-radius: {}px;".format(col.bg, px(4 * k)) if slim
            else " background-color: {}; border-bottom: 1px solid {};".format(col.button_bg, col.border),
            l=cell(W - px(20 * k), left), r="")

    # The whole editor: the layout's lines moved so that this tab's group
    # covers the window (both sides of a side by side view are in it), the
    # layout as it was kept in the window's settings for the way back.

    def zoomed(self) -> bool:
        return bool(self.window.settings().get(ZOOM))

    def zoom(self) -> None:
        w = self.window
        if self.zoomed() or w.num_groups() < 2:
            return
        layout = w.layout()
        x1, y1, x2, y2 = layout["cells"][w.get_view_index(self.view)[0]]
        w.settings().set(ZOOM, layout)
        w.set_layout({"cells": layout["cells"],
                      "cols": [0.0 if i <= x1 else 1.0 for i in range(len(layout["cols"]))],
                      "rows": [0.0 if i <= y1 else 1.0 for i in range(len(layout["rows"]))]})
        self._after_zoom()

    def unzoom(self) -> None:
        unzoom(self.window)
        self._after_zoom()

    def _after_zoom(self) -> None:
        if self.view.is_valid():
            self.window.focus_view(self.view)
            self._show_both()
            sublime.set_timeout(lambda: self.view.is_valid() and self.draw(), 60)

    def green(self) -> str:
        return self.col().green

    def red(self) -> str:
        return self.col().red

    def _dark(self) -> bool:
        r, g, b = drawn.hex_rgb(self.view.style().get("background", "#ffffff")[:7])
        return (0.2126 * r + 0.7152 * g + 0.0722 * b) < 110

    def _file_header(self, f: FileDiff, W: int, col: Colors) -> str:
        k = self.k
        I = self.icon
        em = self.view.em_width() or CHAR
        # As in the bar and the Git tab's lists: a quiet gray to open the file,
        # the scheme's red to throw its changes away, green and yellow to stage.
        tones = col.icons
        quiet = hexc(strong(drawn.hex_rgb(col.fg), drawn.hex_rgb(col.bg), 5.5))
        icons = [I("file", "Open the file", lambda f=f: actions.open_file(self.window, self.repo, f.path), color=quiet)]
        if not self.read_only:
            if self.staged:
                icons.append(I("minus_heavy", "Unstage the file",
                               lambda f=f: actions.unstage(self.window, self.repo, [f.path]), color=tones["yellow"]))
            elif f.conflicted:
                icons.append(I("plus_heavy", "Mark resolved (stage it)",
                               lambda f=f: actions.stage(self.window, self.repo, [f.path]), color=tones["green"]))
            else:
                icons.append(I("discard", "Restore the file", lambda f=f: self.restore_file(f), color=tones["red"]))
                icons.append(I("plus_heavy", "Stage the file",
                               lambda f=f: actions.stage(self.window, self.repo, [f.path]), color=tones["green"]))
        stats = '<span style="color: {};">+{}</span>&nbsp;<span style="color: {};">−{}</span>'.format(
            self.green(), f.added, self.red(), f.deleted)
        name = f.path if not f.old_path else "{} → {}".format(f.old_path, f.path)
        stats_w = px(12 * em)
        room = int((W - stats_w - 130 * k) / em)
        return ('<div style="width: {w}px; padding: {p}px 0 {p}px {pl}px; background-color: {bg};">{l}{r}</div>').format(
            w=W - px(8 * k), p=px(5 * k), pl=px(8 * k), bg=self.col().file_header,
            l=cell(W - stats_w - px(16 * k), '<span style="color: {};">{}</span>&nbsp;&nbsp;{}'.format(
                col.name, nb(fit(name, room)), "".join(icons))),
            r=cell(stats_w, stats, "right"))

    def _hunk_icons(self, f: FileDiff, h: Hunk) -> List[str]:
        """Restore and stage (or unstage) for a block of changes."""
        I = lambda name, title, fn: (name, title, fn)     # drawn by _pills
        if self.read_only or f.conflicted:
            return []
        patch = f.head + h.patch()
        if f.untracked:
            if self.staged:
                return []
            return [I("discard", "Delete the new file", lambda f=f: self.restore_file(f)),
                    I("plus", "Stage the file", lambda f=f: actions.stage(self.window, self.repo, [f.path]))]
        if self.staged:
            return [I("minus", "Unstage this block",
                      lambda p=patch: actions.apply_patch(self.window, self.repo, p, "unstage"))]
        return [I("discard", "Restore this block",
                  lambda p=patch: actions.apply_patch(self.window, self.repo, p, "restore")),
                I("plus", "Stage this block", lambda p=patch: actions.apply_patch(self.window, self.repo, p, "stage"))]

    def _pill_line(self, changed: List[tuple], cols: int, n: int) -> tuple:
        """Of a block's lines (line, length, tag), changed ones first, the
        first with room for its icons at the right edge: Sublime folds an
        annotation the text runs into (a fade and a return mark).  The first
        line if none has room."""
        em = self.view.em_width() or CHAR
        # The pill, the room Sublime keeps before an annotation and its bar.
        need = int((n * 30 + 6 + 34) * self.k / em) + 2
        return next((c for c in changed if c[1] <= cols - need), changed[0])

    def _pills(self, view: sublime.View, pills: List[tuple], col: Colors) -> None:
        """Each block's icons in a rounded box at the right edge of its first
        changed line, as an annotation (a phantom there leaves margins of the
        page's color in the line's tint).  The box is drawn as pictures, one
        per icon (drawn.pill_part): markup in an annotation is laid out with
        room to spare before it, so a box drawn in CSS never sits centred.
        The annotation's bar and its own room are in the line's tint."""
        k = self.k
        line_h = int(round(view.line_height())) or 20
        box_h = min(px(22 * k), line_h - 2)
        part_w, icon, margin = px(30 * k), px(PILL_ICON * k), px(6 * k)
        groups: Dict[Optional[str], tuple] = {}
        for line, icons, tag in pills:
            regions, htmls = groups.setdefault(tag, ([], []))
            end = view.line(view.text_point(line, 0)).end()
            regions.append(sublime.Region(end, end))
            page = self.tint(ADDED_LINE) if tag == "+" else self.tint(DELETED_LINE) if tag == "-" else col.bg
            parts = []
            for n, (name, title, fn) in enumerate(icons):
                last = n == len(icons) - 1
                w = part_w + (margin if last else 0)
                uri = drawn.pill_part(name, col.strong, col.button_bg, col.border, page, w * 2, line_h * 2, box_h * 2,
                                      px(6 * k) * 2.0, n == 0, last, icon * 2, (margin if last else 0) * 2)
                parts.append('<a href="{}" title="{}" style="text-decoration: none;"><img src="{}" width="{}" height="{}"></a>'
                             .format(self.href(fn), escape(title, quote=True), uri, w, line_h))
            htmls.append('<body style="margin: 0; padding: 0; background-color: {};">{}</body>'.format(page, "".join(parts)))
        for tag in ("+", "-", " ", None):
            key = "git_tab_pill_" + {"+": "added", "-": "deleted", " ": "context", None: "none"}[tag]
            if tag not in groups:
                view.erase_regions(key)
                continue
            regions, htmls = groups[tag]
            bar = self.tint(ADDED_LINE) if tag == "+" else self.tint(DELETED_LINE) if tag == "-" else col.bg
            view.add_regions(key, regions, "", "", sublime.DRAW_NO_FILL | sublime.DRAW_NO_OUTLINE | sublime.HIDE_ON_MINIMAP,
                             annotations=htmls, annotation_color=bar, on_navigate=self._navigate)

    def _hunk_header(self, f: FileDiff, h: Hunk, W: int, col: Colors) -> str:
        k = self.k
        em = self.view.em_width() or CHAR
        m = HUNK_RE.match(h.header)
        ranges = h.header[:h.header.index("@@", 2) + 2] if "@@" in h.header[2:] else h.header
        context = m.group(5).strip() if m else ""
        room = int((W - 30 * k) / em) - len(ranges) - 2
        text = '<span style="color: {};">{}</span>&nbsp;&nbsp;<span style="color: {};">{}</span>'.format(
            col.muted, nb(ranges), col.fg, nb(fit(context, max(0, room))) if room > 3 else "")
        return ('<div style="width: {w}px; padding: {p}px 0 {p}px {pl}px; background-color: {bg};">{t}</div>').format(
            w=W - px(8 * k), p=px(4 * k), pl=px(8 * k), bg=col.button_bg, t=text)

    def _note(self, text: str, W: int, col: Colors) -> str:
        return '<div style="padding: {}px {}px; color: {};">{}</div>'.format(px(10 * self.k), px(12 * self.k), col.muted,
                                                                            nb(text))

    # What the toolbar and the keys do

    def all_files(self) -> None:
        self.one = False
        self.load(top=True)

    def one_file(self) -> None:
        if not self.path and self.names:
            self.path = self.names[0]
        self.one = True
        self.load(top=True)

    def jump(self, step: int) -> None:
        v = self.view
        if not self.hunk_rows:
            return
        top = v.viewport_position()[1]
        ys = [v.text_to_layout(v.text_point(r, 0))[1] for r in self.hunk_rows]
        margin = (v.line_height() or 20) * 2.5
        if step > 0:
            target = next((y for y in ys if y - margin > top + 2), None)
        else:
            target = next((y for y in reversed(ys) if y - margin < top - 2), None)
        if target is None and self.one and self.names and self.path in self.names:
            # Past the last block of the file: the next file (or before the first: the previous one).
            i = self.names.index(self.path) + step
            if 0 <= i < len(self.names):
                self.path = self.names[i]
                self.load(top=True)
            return
        if target is not None:
            v.set_viewport_position((0, max(0, target - margin)), True)

    def jump_file(self, step: int) -> None:
        """The toolbar's arrows: the next file, or the one before.  One file
        shown: the diff becomes that file's.  Every file: its header comes
        to the top."""
        v = self.view
        if self.one:
            if self.names and self.path in self.names:
                i = self.names.index(self.path) + step
                if 0 <= i < len(self.names):
                    self.path = self.names[i]
                    self.load(top=True)
            return
        if not self.file_rows:
            return
        top = v.viewport_position()[1]
        # The file's header and its first block's are drawn above the line.
        margin = (v.line_height() or 20) * 4.5
        ys = [max(0, v.text_to_layout(v.text_point(r, 0))[1] - margin) for r in self.file_rows]
        if step > 0:
            target = next((y for y in ys if y > top + 2), None)
        else:
            target = next((y for y in reversed(ys) if y < top - 2), None)
        if target is not None:
            v.set_viewport_position((0, target), True)

    def restore_file(self, f: FileDiff) -> None:
        if f.untracked:
            actions.discard(self.window, self.repo, [], [f.path])
        else:
            actions.discard(self.window, self.repo, [f.path], [])

    def key(self, action: str) -> None:
        if action == "next":
            self.jump(1)
        elif action == "prev":
            self.jump(-1)
        elif action == "refresh":
            self.load()
        elif action == "open":
            v = self.view
            r = v.rowcol(v.sel()[0].b)[0] if v.sel() else 0
            row = self.rows[r] if r < len(self.rows) else None
            if row and self.files:
                actions.open_file(self.window, self.repo, self.files[row.file].path, row.new or row.old)
