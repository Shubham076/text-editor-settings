"""
The composer's input box is the scope meta.acp.composer with a background,
which the scheme draws through each line's newline to the view's right edge.
The view gets a copy of the user's color scheme with that rule
(Packages/User/ACP/Generated), never the user's scheme itself.
"""
from __future__ import annotations
import json
import os
from typing import Optional

import sublime

FOLDER = os.path.join("User", "ACP", "Generated")


def current_base(window: Optional[sublime.Window]) -> str:
    """The scheme the window shows: its project's, else the global one
    (resolved when it is "auto")."""
    if window:
        project = (window.project_data() or {}).get("settings", {}).get("color_scheme")
        if project and project != "auto":
            return project
    try:
        resolved = sublime.ui_info()["color_scheme"]["resolved_value"]
        if resolved:
            return resolved
    except Exception:
        pass
    return sublime.load_settings("Preferences.sublime-settings").get("color_scheme") or ""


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


def use(view: sublime.View, path: Optional[str], then=None, tries: int = 40) -> None:
    """Show `view` in the copy `path` (None: nothing to set), then `then`.
    A copy only just written is not one of Sublime's resources yet, and
    setting it then is an error ("Unable to find ..."): it is set once
    Sublime lists it."""
    if not view.is_valid():
        return
    if path:
        if path not in sublime.find_resources(os.path.basename(path)) and tries > 0:
            sublime.set_timeout(lambda: use(view, path, then, tries - 1), 100)
            return
        view.settings().set("color_scheme", path)
    if then:
        then()


def write_copy(base: str, input_bg: str) -> Optional[str]:
    """`base` with the composer's rule added; its resource path, or None
    (a .tmTheme, or a scheme that cannot be read)."""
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
    data["rules"] = [r for r in data.get("rules", []) if not str(r.get("scope", "")).startswith("meta.acp.")]
    data["rules"].append({"name": "ACP composer", "scope": "meta.acp.composer", "background": input_bg})
    # Hidden: Sublime loads it but does not list it among the schemes to choose from.
    name = os.path.splitext(os.path.basename(res))[0] + ".hidden-color-scheme"
    folder = os.path.join(sublime.packages_path(), FOLDER)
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
    return "Packages/User/ACP/Generated/" + name
