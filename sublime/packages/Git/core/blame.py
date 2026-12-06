"""
In a file of a repository:

- the inline blame: after the caret's line, who changed it last, when, and
  the commit's subject, muted ("inline_blame" in Git.sublime-settings turns
  it off; its color, style and font are note_css's);
- the right-click menu's Git > Show History for Selection and Show History
  for File (Context.sublime-menu): a tab with the commits that changed those
  lines, or the file, and what each changed (diff.open_file_history).
"""
from __future__ import annotations
import os
import re
import time
from html import escape
from typing import Dict, Optional, Tuple

import sublime
from sublime_plugin import EventListener, TextCommand

from .runner import Git, toplevel

__all__ = (
    "GitInlineBlameListener",
    "git_inline_blame_refresh",
    "git_tab_history_for_selection",
    "git_tab_history_for_file",
)

KEY = "git_inline_blame"
DELAY = 250                 # ms the caret rests on a line before git is asked
ZERO = "0" * 40             # the hash git blames a line not committed yet on
MAX_CHARS = 110
# The Debugger's regions on the lines it writes at the end of while stopped:
# the stopped line ("Stopped: breakpoint") and the lines with inline values.
DEBUGGER_KEYS = ("debugger.selection", "debugger.inline_values")
# The scope a color scheme styles the blame with; a rule for
# "markup.inline-note" is every note beside the code at once (the Debugger's
# inline values are "markup.inline-note.debugger.value").
SCOPE = "markup.inline-note.git.blame"
OPACITY = 0.45              # of the text color, when nothing gives a color
# What a color or a font name is made of: anything else would end the
# declaration it is written into and start another.
COLOR = re.compile(r"^[A-Za-z0-9#(),.%\s-]+$")
FACE = re.compile(r"^[A-Za-z0-9 _.-]+$")

roots: Dict[str, Optional[str]] = {}        # a folder: its repository
phantoms: Dict[int, sublime.PhantomSet] = {}
shown: Dict[int, Tuple[int, int]] = {}      # a view: (line, change count) its blame is for
tokens: Dict[int, int] = {}


def enabled() -> bool:
    return bool(sublime.load_settings("Git.sublime-settings").get("inline_blame", True))


def note_css(scheme: Optional[dict], face: object = None, size: object = None) -> str:
    """The declarations the blame is drawn with.  Its color and its style
    (bold, italic) are the color scheme's rule for the blame's scope
    (`scheme`: view.style_for_scope), its font the preferences'
    "inline_note.font_face" and "inline_note.font_size".  What none of them
    says is the file's: its font, its style, and its text color, faded."""
    scheme = scheme if isinstance(scheme, dict) else {}
    color = scheme.get("foreground")
    line = scheme.get("source_line")
    # Sublime answers for a scope no rule is about too, with the text color:
    # only a rule's color has a line of the scheme it was read from.
    ruled = isinstance(line, int) and not isinstance(line, bool) and line >= 0
    if not (ruled and isinstance(color, str) and COLOR.match(color.strip())):
        color = "color(var(--foreground) alpha({:g}))".format(OPACITY)
    out = ["color: {}".format(color.strip()),
           "font-style: {}".format("italic" if scheme.get("italic") is True else "normal"),
           "font-weight: {}".format("bold" if scheme.get("bold") is True else "normal")]
    if isinstance(size, (int, float)) and not isinstance(size, bool) and size > 0:
        out.append("font-size: {:g}px".format(size))
    # font-family last: a quoted face drops the declarations after it.
    if isinstance(face, str) and FACE.match(face.strip()):
        out.append("font-family: '{}'".format(face.strip()))
    return "; ".join(out) + ";"


def note_style(view: sublime.View) -> str:
    prefs = view.settings()
    return note_css(view.style_for_scope(SCOPE), prefs.get("inline_note.font_face"), prefs.get("inline_note.font_size"))


def repo_of(path: str) -> Optional[str]:
    folder = os.path.dirname(path)
    if folder not in roots:
        roots[folder] = toplevel(folder)
    return roots[folder]


def is_file_view(view: sublime.View) -> bool:
    s = view.settings()
    return bool(view.file_name()) and not s.get("is_widget") and not any(
        s.get(k) for k in ("git_tab.history", "git_tab.changes", "git_tab.panel", "git_tab.repo"))


def clear(view: sublime.View) -> None:
    shown.pop(view.id(), None)
    ps = phantoms.get(view.id())
    if ps:
        ps.update([])
    else:
        # A blame drawn before the package was reloaded: `phantoms` began
        # empty again, and the set that could take it off went with the
        # module that drew it.
        view.erase_phantoms(KEY)


def taken(view: sublime.View, row: int) -> bool:
    """Whether the Debugger writes at the end of this line: the blame after
    its note would run off the view, or read as more of its values."""
    return any(view.rowcol(r.begin())[0] == row for key in DEBUGGER_KEYS for r in view.get_regions(key))


def blame_line(repo: str, rel: str, line: int, contents: Optional[str]) -> Optional[str]:
    """"Author, 21/08/25, 11:28 am • the commit's subject" for `line` (from 1)."""
    args = ["blame", "--porcelain", "-L", "{0},{0}".format(line)]
    if contents is not None:
        args += ["--contents", "-"]
    out = Git(repo).run(*args, "--", rel, stdin=contents)
    lines = out.splitlines()
    if not lines:
        return None
    fields = dict(l.split(" ", 1) for l in lines[1:] if " " in l and not l.startswith("\t"))
    if lines[0].split(" ", 1)[0] == ZERO:
        return "Not committed yet"
    try:
        when = time.strftime("%d/%m/%y, %I:%M %p", time.localtime(int(fields.get("author-time", "0"))))
        when = when[:-2] + when[-2:].lower()
    except (ValueError, OverflowError):
        when = ""
    text = "{}, {} • {}".format(fields.get("author", "?"), when, fields.get("summary", ""))
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS - 1] + "…"


def update(view: sublime.View) -> None:
    """Ask for the caret's line once it has rested there (async thread)."""
    if not view.is_valid() or not is_file_view(view):
        return
    if not enabled() or len(view.sel()) != 1:
        clear(view)
        return
    row = view.rowcol(view.sel()[0].b)[0]
    if taken(view, row):
        clear(view)
        return
    state = (row, view.change_count())
    if shown.get(view.id()) == state:
        return
    clear(view)
    token = tokens[view.id()] = tokens.get(view.id(), 0) + 1

    def work() -> None:
        if tokens.get(view.id()) != token or not view.is_valid():
            return
        path = view.file_name() or ""
        repo = repo_of(path)
        if not repo:
            return
        rel = os.path.relpath(os.path.realpath(path), os.path.realpath(repo))
        contents = view.substr(sublime.Region(0, view.size())) if view.is_dirty() else None
        text = blame_line(repo, rel, row + 1, contents)
        if not text or tokens.get(view.id()) != token or not view.is_valid():
            return
        if len(view.sel()) != 1 or view.rowcol(view.sel()[0].b)[0] != row or taken(view, row):
            return
        ps = phantoms.get(view.id())
        if ps is None:
            ps = phantoms[view.id()] = sublime.PhantomSet(view, KEY)
        html = ('<body id="git-inline-blame" style="margin: 0; padding: 0;">'
                '<span style="{}">&nbsp;&nbsp;&nbsp;&nbsp;{}</span></body>').format(
                    note_style(view), escape(text).replace(" ", "&nbsp;"))
        ps.update([sublime.Phantom(sublime.Region(view.line(view.text_point(row, 0)).end()), html,
                                   sublime.LAYOUT_INLINE)])
        shown[view.id()] = state
    sublime.set_timeout_async(work, DELAY)


class GitInlineBlameListener(EventListener):
    def on_selection_modified_async(self, view: sublime.View) -> None:
        update(view)

    def on_activated_async(self, view: sublime.View) -> None:
        update(view)

    def on_post_save_async(self, view: sublime.View) -> None:
        shown.pop(view.id(), None)
        update(view)

    def on_close(self, view: sublime.View) -> None:
        for d in (phantoms, shown, tokens):
            d.pop(view.id(), None)


class git_inline_blame_refresh(TextCommand):
    """The Debugger runs this when the lines it writes at the end of change
    (it stopped, stepped, went on): the blame leaves a line it took, and
    comes back to one it left."""

    def run(self, edit) -> None:
        shown.pop(self.view.id(), None)
        sublime.set_timeout_async(lambda: update(self.view))


# Git > Show History for Selection / for File

def _history(view: sublime.View, lines: Optional[Tuple[int, int]]) -> None:
    from . import diff
    window = view.window()
    path = view.file_name()
    repo = repo_of(path) if path else None
    if not window or not repo:
        sublime.status_message("Not a file of a git repository")
        return
    rel = os.path.relpath(os.path.realpath(path), os.path.realpath(repo)).replace(os.sep, "/")
    diff.open_file_history(window, repo, window.active_group(), rel, lines)


class git_tab_history_for_selection(TextCommand):
    """The commits that changed the selected lines (the caret's line, with
    nothing selected), newest first, and what each changed in them."""

    def run(self, edit) -> None:
        v = self.view
        sel = v.sel()[0] if len(v.sel()) else sublime.Region(0)
        first = v.rowcol(sel.begin())[0]
        last = v.rowcol(sel.end())[0]
        if last > first and v.rowcol(sel.end())[1] == 0:
            last -= 1       # a selection of whole lines ends at the start of the next
        _history(v, (first + 1, last + 1))

    def is_enabled(self) -> bool:
        return is_file_view(self.view)


class git_tab_history_for_file(TextCommand):
    """The commits that changed this file, newest first, and what each changed."""

    def run(self, edit) -> None:
        _history(self.view, None)

    def is_enabled(self) -> bool:
        return is_file_view(self.view)
