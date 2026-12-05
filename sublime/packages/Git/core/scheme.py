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
    return [{"name": "Git tab " + name, "scope": "git.tab." + name,
             "background": pal[color] + "{:02x}".format(alpha)} for name, (color, alpha) in TINTS.items()]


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
