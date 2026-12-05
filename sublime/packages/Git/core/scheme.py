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


def rules(view: sublime.View) -> list:
    from .history import theme_palette
    pal = theme_palette(view)
    out = [{"name": "Git tab " + name, "scope": "git.tab." + name + ", git.tab.line." + name,
            "background": pal[color] + "{:02x}".format(alpha)} for name, (color, alpha) in TINTS.items()]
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
    if name.startswith("Packages/"):
        return name
    found = sublime.find_resources(os.path.basename(name))
    return found[0] if found else None


def scheme_with_rules(view: sublime.View) -> Optional[str]:
    """A scheme path for `view`: the user's, with RULES, or None (a .tmTheme)."""
    base = view.settings().get("color_scheme") or sublime.load_settings(
        "Preferences.sublime-settings").get("color_scheme")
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
    data["rules"] = [r for r in data.get("rules", []) if not str(r.get("scope", "")).startswith("git.tab.")] + rules(view)
    name = os.path.basename(res)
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
    return "Packages/User/Git/{}/{}".format(FOLDER, name)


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
