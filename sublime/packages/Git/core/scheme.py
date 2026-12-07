"""
The Changes tab tints its added and deleted lines with scopes of its own.  So
that they draw in the user's colors, the view gets a copy of the user's color
scheme with those rules added (Packages/User/Git/Generated), never the
user's scheme itself.
"""
from __future__ import annotations
import json
import os
from typing import Optional

import sublime

FOLDER = "Generated"
# A copy's extension: a color scheme Sublime loads but does not list among
# the schemes to choose from (nor finds by the user's scheme's own name).
COPY = ".hidden-color-scheme"
# Each tint: (scope, the scheme color it is made of, its strength).  The
# colors are the scheme's own (history.theme_palette); diff.py and merge.py
# paint the phantoms next to these lines with the same mix.
TINTS = {
    "added": ("green", 0x26),
    "deleted": ("red", 0x1f),
    "current": ("green", 0x1f),
    "incoming": ("blue", 0x1f),
    "open": ("red", 0x17),
}
# An added or deleted line and the words that changed inside it are in the
# scheme's own diff colors when it has them: the background of the first of
# the line's scopes that has one, and of the words' scope.  Without the
# line's, it is the tint above; without the words' (or the line's: the two
# go together), the line's color with WORD_DEEPER more of the green or red.
SCHEME_DIFF = {
    "added": ("green", ("diff.inserted", "markup.inserted"), "diff.inserted.char"),
    "deleted": ("red", ("diff.deleted", "markup.deleted"), "diff.deleted.char"),
}
WORD_DEEPER = 0.15


def _rgb(color: str) -> list:
    return [int(color[i:i + 2], 16) for i in (1, 3, 5)]


def _hex(c) -> str:
    return "#" + "".join("{:02x}".format(max(0, min(255, int(round(v))))) for v in c)


def _mix(a, b, t: float) -> list:
    return [x * t + y * (1 - t) for x, y in zip(a, b)]


def diff_colors(view: sublime.View) -> dict:
    """{"added": (line, words), "deleted": (line, words)}: the colors of the
    Changes tab's lines and of the changed words in them, as they show on
    the page."""
    from .history import theme_palette
    pal = theme_palette(view)
    page = _rgb((view.style().get("background") or "#ffffff")[:7])

    def scheme_bg(scope: str):
        c = (view.style_for_scope(scope).get("background") or "").lower()
        if len(c) not in (7, 9) or not c.startswith("#"):
            return None
        rgb = _mix(_rgb(c), page, int(c[7:9], 16) / 255) if len(c) == 9 else _rgb(c)
        return None if _hex(rgb) == _hex(page) else rgb

    out = {}
    for name, (color, line_scopes, word_scope_) in SCHEME_DIFF.items():
        base = _rgb(pal[color])
        own = next((c for c in map(scheme_bg, line_scopes) if c), None)
        line = own or _mix(base, page, TINTS[name][1] / 255)
        word = scheme_bg(word_scope_) if own else None
        if word is None or _hex(word) == _hex(line):
            word = _mix(base, line, WORD_DEEPER)
        out[name] = (_hex(line), _hex(word))
    return out


# The word scopes each scheme copy has, by its path (word_rules).
KNOWN: dict = {}


def _style_key(style: dict) -> tuple:
    return ((style.get("foreground") or "").lower(), bool(style.get("bold")), bool(style.get("italic")))


def _word_scope(name: str, key: tuple) -> str:
    fg, bold, italic = key
    return "git.tab.word.{}.c{}{}{}".format(name, "".join(ch for ch in fg if ch.isalnum()),
                                            "b" if bold else "", "i" if italic else "")


def word_rules(view: sublime.View, base_rules: list) -> list:
    """The text in a filled region is painted in the region's own color, not
    the syntax's.  So there is a word scope for each text style the scheme
    has: the tint as its background, that style's color as its foreground,
    and diff.py gives each token of a changed word the scope of its style."""
    diff = diff_colors(view)
    keys = {_style_key(view.style())}
    for r in base_rules:
        if "foreground" not in r and "font_style" not in r:
            continue
        for sel in str(r.get("scope", "")).split(","):
            # The selector's last name is enough to ask for its style.
            names = [n for n in sel.replace("(", " ").replace(")", " ").split("-")[0].split() if n not in ("|", "&")]
            if names:
                keys.add(_style_key(view.style_for_scope(names[-1])))
    out = []
    for name in SCHEME_DIFF:
        bg = diff[name][1]
        for key in sorted(keys):
            if not key[0]:
                continue
            rule = {"name": "Git tab changed words " + name, "scope": _word_scope(name, key),
                    "foreground": key[0], "background": bg}
            style = " ".join(w for w, on in (("bold", key[1]), ("italic", key[2])) if on)
            if style:
                rule["font_style"] = style
            out.append(rule)
    return out


def word_scope(view: sublime.View, name: str, style: dict) -> str:
    """The scope for a token of `style` in a changed word of an added or
    deleted line (`name`); the plain text's when the scheme copy has none."""
    known = KNOWN.get(view.settings().get("color_scheme") or "", ())
    scope = _word_scope(name, _style_key(style))
    return scope if scope in known else _word_scope(name, _style_key(view.style()))


def rules(view: sublime.View) -> list:
    from .history import theme_palette
    pal = theme_palette(view)
    diff = diff_colors(view)
    out = [{"name": "Git tab " + name, "scope": "git.tab." + name + ", git.tab.line." + name,
            "background": diff[name][0] if name in diff else pal[color] + "{:02x}".format(alpha)}
           for name, (color, alpha) in TINTS.items()]
    # The + and - at the start of a diff's line: muted, as the numbers are.
    from .history import Colors
    col = Colors(view)
    out.append({"name": "Git tab marker", "scope": "git.tab.marker", "foreground": col.muted})

    # A Merge line's marker in its own line's tint (a transparent color
    # still shows): as the scheme mixes the tint over the page.
    bg = [int(col.bg[i:i + 2], 16) for i in (1, 3, 5)]
    for name in ("current", "incoming", "open"):
        color, alpha = TINTS[name]
        c = [int(pal[color][i:i + 2], 16) for i in (1, 3, 5)]
        t = alpha / 255
        mixed = "#" + "".join("{:02x}".format(int(round(a * t + b * (1 - t)))) for a, b in zip(c, bg))
        out.append({"name": "Git tab hidden marker " + name, "scope": "git.tab.marker.hidden." + name,
                    "foreground": mixed})
    return out


def _resource(name: str) -> Optional[str]:
    # Never a copy this package or another made (Packages/User/<package>/Generated):
    # a copy of a copy, were one of those chosen as the scheme.
    if "/Generated/" in name:
        name = os.path.basename(name)
        for prefix in ("History-",):
            while name.startswith(prefix):
                name = name[len(prefix):]
        name = os.path.splitext(name)[0] + ".sublime-color-scheme"
    if name.startswith("Packages/"):
        return name
    found = [r for r in sublime.find_resources(os.path.basename(name)) if "/Generated/" not in r]
    return found[0] if found else None


def current_base() -> str:
    """The color scheme Sublime shows now: the resolved one when the
    preference is "auto" (following the system's light or dark mode)."""
    try:
        resolved = sublime.ui_info()["color_scheme"]["resolved_value"]
        if resolved:
            return resolved
    except Exception:
        pass
    return sublime.load_settings("Preferences.sublime-settings").get("color_scheme") or ""


def base_for(window: Optional[sublime.Window]) -> str:
    """The scheme a view of `window` shows: its project's setting if it has
    one, else the global one (resolved when it is "auto")."""
    if window:
        project = (window.project_data() or {}).get("settings", {}).get("color_scheme")
        if project and project != "auto":
            return project
    return current_base()


# Theme changes: one listener for the package, no polling.  The Preferences'
# color_scheme, light_color_scheme, dark_color_scheme and theme are watched;
# a project's own scheme and the system's light or dark mode (with "auto")
# have no event of their own, so the Git views also check when one of them
# is activated, a project loads or a project file is saved (history.py).

WATCH_KEY = "git_tab.theme"


def watch() -> None:
    prefs = sublime.load_settings("Preferences.sublime-settings")
    prefs.clear_on_change(WATCH_KEY)
    prefs.add_on_change(WATCH_KEY, lambda: sublime.set_timeout(refresh_theme, 200))


def unwatch() -> None:
    sublime.load_settings("Preferences.sublime-settings").clear_on_change(WATCH_KEY)


def refresh_theme(window: Optional[sublime.Window] = None) -> None:
    """Bring every Git view (of `window`, or of all windows) to the scheme it
    should show now, each once, all in one pass."""
    from . import diff, history, merge
    for w in ([window] if window else sublime.windows()):
        base = base_for(w)
        c = history.controllers.get(w.id())
        if c and c.history.is_valid():
            c.retheme()
        for v in w.views():
            was = v.settings().get("git_tab.base_scheme")
            # Up to date: made for this scheme, and showing that copy.
            if was is None or (was == base and shows_copy(v, base)):
                continue
            changes = diff.controllers.get(v.id())
            if changes:
                changes.retheme()
            m = merge.controllers.get(v.id())
            if m:
                m.retheme()


def apply_scheme(view: sublime.View, then=None) -> None:
    """Give `view` a fresh copy of the scheme shown now (after a theme or
    scheme change): back to the user's scheme for a moment, so the palette is
    read from it, then the copy with our rules."""
    view.settings().erase("color_scheme")

    def later() -> None:
        if not view.is_valid():
            return
        path = scheme_with_rules(view)

        def shown() -> None:
            if then:
                then()
            sublime.set_timeout(lambda: settle(path), 600)
        use_scheme(view, path, shown)

    def settle(path) -> None:
        # Sublime may not have had the new scheme loaded when the copy was
        # made: its colors were then the old scheme's (a dark tint on a light
        # page).  Made again now that the view shows the copy, it is the same
        # file unless that happened; then it is written anew and drawn again.
        if not view.is_valid() or not path or view.settings().get("color_scheme") != path:
            return
        before = _copy_text(path)
        if scheme_with_rules(view) == path and _copy_text(path) != before and then:
            then()
    sublime.set_timeout(later, 150)


def use_scheme(view: sublime.View, path: Optional[str], then=None, tries: int = 40) -> None:
    """Show `view` in the scheme copy `path` (None: nothing to set), then
    `then`.  A copy only just written is not one of Sublime's resources yet:
    setting it then is an error ("Unable to find ...") and the view is left
    in the scheme it had (or, silently, in the user's scheme of that name,
    which has no tints).  So it is set once Sublime lists it: reading the
    file is no test, Sublime reads it from the disk before it knows of it."""
    if not view.is_valid():
        return
    if path:
        if path not in sublime.find_resources(os.path.basename(path)) and tries > 0:
            sublime.set_timeout(lambda: use_scheme(view, path, then, tries - 1), 100)
            return
        view.settings().set("color_scheme", path)
    if then:
        then()


def shows_copy(view: sublime.View, base: str) -> bool:
    """Whether a Git view shows a copy of the scheme `base` (or `base`
    itself, which has no copy: a .tmTheme)."""
    shown = view.settings().get("color_scheme") or ""
    if not shown.startswith("Packages/User/Git/" + FOLDER + "/"):
        return True
    name = os.path.splitext(os.path.basename(shown))[0]
    stem = os.path.splitext(os.path.basename(base))[0]
    return shown.endswith(COPY) and name in (stem, "History-" + stem)


def _copy_text(resource: str) -> str:
    """What a scheme copy (Packages/User/Git/Generated/...) holds on disk."""
    path = os.path.join(os.path.dirname(sublime.packages_path()), *resource.split("/"))
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def scheme_with_rules(view: sublime.View) -> Optional[str]:
    """A scheme path for `view`: the user's, with RULES, or None (a .tmTheme)."""
    # The scheme the window shows, not the view's own setting (which may be a copy).
    base = base_for(view.window())
    view.settings().set("git_tab.base_scheme", base)
    if not base or base.endswith(".tmTheme"):
        return None
    res = _resource(base)
    if not res:
        return None
    try:
        data = sublime.decode_value(sublime.load_resource(res))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    base_rules = [r for r in data.get("rules", []) if not str(r.get("scope", "")).startswith("git.tab.")]
    words = word_rules(view, base_rules)
    data["rules"] = base_rules + rules(view) + words
    name = os.path.splitext(os.path.basename(res))[0] + COPY
    if view.settings().get("git_tab.history") or view.settings().get("git_tab.history_head"):
        # The history (and a file's history's timeline): its selected row is the caret's line, highlighted
        # across the whole width in the row tint (phantoms leave gaps that
        # nothing else fills); the caret itself unseen.
        from .history import Colors
        col = Colors(view)
        data["globals"] = dict(data.get("globals") or {}, line_highlight=col.selected, caret="#00000000")
        name = "History-" + name
    folder = os.path.join(sublime.packages_path(), "User", "Git", FOLDER)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    text = json.dumps(data, indent=2)
    try:
        with open(path, encoding="utf-8") as fh:
            same = fh.read() == text
    except OSError:
        same = False
    if not same:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    resource = "Packages/User/Git/{}/{}".format(FOLDER, name)
    KNOWN[resource] = {r["scope"] for r in words}
    return resource


# A diff's lines in the file's own syntax, tinted by the color scheme

DIFF_SYNTAX = """%YAML 1.2
---
# Written by the Git package (core/scheme.py): a line starting with + or -
# is an added or deleted line of the Changes tab, < > ! a line of the Merge
# tab's current side, incoming side or open conflict; the rest is {name}.  The
# tint is the scope git.tab.line.*, which the scheme copy gives a background
# only: the syntax keeps its colors under it.  Each line is highlighted on
# its own: the embedded syntax ends at the line's end.
name: Git Changes ({name})
hidden: true
scope: text.git-tab.diff
contexts:
  main:
    - match: '^\\+'
      scope: git.tab.marker.added
      push: added
    - match: '^-'
      scope: git.tab.marker.deleted
      push: deleted
    - match: '^ '
      scope: git.tab.marker
      push: context
    # The Merge tab's lines: its current side, its incoming side, a
    # conflict not resolved yet.  The marker is drawn in the background color.
    - match: '^<'
      scope: git.tab.marker.hidden.current
      push: current
    - match: '^>'
      scope: git.tab.marker.hidden.incoming
      push: incoming
    - match: '^!'
      scope: git.tab.marker.hidden.open
      push: open

  added:
    - meta_scope: git.tab.line.added
    - include: line

  deleted:
    - meta_scope: git.tab.line.deleted
    - include: line

  context:
    - include: line

  current:
    - meta_scope: git.tab.line.current
    - include: line

  incoming:
    - meta_scope: git.tab.line.incoming
    - include: line

  open:
    - meta_scope: git.tab.line.open
    - include: line

  line:
    - match: '\\n'
      pop: true
    - match: '(?=.)'
      embed: scope:{base}
      escape: '(?=\\n)'
"""


def diff_syntax(base: Optional["sublime.Syntax"]) -> str:
    """A syntax for the Changes tab around `base` (None: plain text), written
    to Packages/User/Git/Generated; its resource path."""
    scope = base.scope if base else "text.plain"
    name = base.name if base else "Plain Text"
    safe = "".join(ch if ch.isalnum() else "_" for ch in name)
    folder = os.path.join(sublime.packages_path(), "User", "Git", FOLDER)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "Changes-{}.sublime-syntax".format(safe))
    text = DIFF_SYNTAX.format(name=name, base=scope)
    try:
        with open(path, encoding="utf-8") as fh:
            same = fh.read() == text
    except OSError:
        same = False
    if not same:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    return "Packages/User/Git/{}/Changes-{}.sublime-syntax".format(FOLDER, safe)
