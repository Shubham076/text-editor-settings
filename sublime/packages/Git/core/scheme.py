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
RULES = [
    {"name": "Git tab added line", "scope": "git.tab.added", "background": "#2da44e26"},
    {"name": "Git tab deleted line", "scope": "git.tab.deleted", "background": "#cf222e1f"},
    {"name": "Git tab merge current", "scope": "git.tab.current", "background": "#4f8a3c1f"},
    {"name": "Git tab merge incoming", "scope": "git.tab.incoming", "background": "#7350a81f"},
    {"name": "Git tab merge open", "scope": "git.tab.open", "background": "#cf222e17"},
]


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
    data["rules"] = [r for r in data.get("rules", []) if not str(r.get("scope", "")).startswith("git.tab.")] + RULES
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
