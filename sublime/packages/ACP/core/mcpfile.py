"""
Your MCP servers, in one file of their own: ACP-mcp.json, next to your
ACP.sublime-settings (in your settings repo when that file is a link into
it, else Packages/User).  The shape is the one other tools use:

    {
        "mcpServers": {
            "deepwiki": {"type": "http", "url": "https://mcp.deepwiki.com/mcp"},
            "github": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"],
                       "env": {"GITHUB_TOKEN": "..."}, "enabled": false}
        }
    }

The file is read each time it is needed (it is small), so saving it in
Sublime is all it takes; the MCP page redraws on save.  Comments are allowed.
"""
from __future__ import annotations
import json
import os
import re
from typing import Dict, List, Optional

import sublime

NAME = "ACP-mcp.json"
HEADER = """// Your MCP servers for the ACP panel, given to every new session.
// stdio:    "name": {"command": "npx", "args": ["-y", "..."], "env": {"KEY": "value"}}
// http/sse: "name": {"type": "http", "url": "https://...", "headers": {"Authorization": "Bearer ..."}}
// "enabled": false keeps a server but leaves it out.  Save the file and the panel picks it up.
"""


def path() -> str:
    """Next to the user's ACP.sublime-settings, following its link."""
    settings = os.path.join(sublime.packages_path(), "User", "ACP.sublime-settings")
    folder = os.path.dirname(os.path.realpath(settings)) if os.path.islink(settings) else os.path.dirname(settings)
    if not os.path.isdir(folder):
        folder = os.path.join(sublime.packages_path(), "User")
    return os.path.join(folder, NAME)


def read() -> Dict[str, Dict]:
    """name -> server, in the file's order.  Moves servers an earlier
    version kept in ACP.sublime-settings ("mcp_servers") into the file."""
    p = path()
    servers: Dict[str, Dict] = {}
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as fh:
                data = sublime.decode_value(fh.read()) or {}
            servers = dict(data.get("mcpServers") or {})
        except Exception as e:
            sublime.status_message("ACP: {} is not valid JSON: {}".format(NAME, e))
            return {}
    old = sublime.load_settings("ACP.sublime-settings").get("mcp_servers") or []
    if old:
        for e in old:
            if isinstance(e, dict) and e.get("name"):
                servers.setdefault(e["name"], {k: v for k, v in e.items() if k != "name"})
        write(servers)
        _drop_old_setting()
    return servers


def entries() -> List[Dict]:
    """The servers as a list, each with its "name" (what session.py wants)."""
    return [dict(v, name=k) for k, v in read().items() if isinstance(v, dict)]


def write(servers: Dict[str, Dict]) -> None:
    p = path()
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(HEADER + json.dumps({"mcpServers": servers}, indent=4, ensure_ascii=False) + "\n")


def _drop_old_setting() -> None:
    settings = os.path.join(sublime.packages_path(), "User", "ACP.sublime-settings")
    try:
        with open(settings, encoding="utf-8") as fh:
            data = sublime.decode_value(fh.read()) or {}
    except Exception:
        return
    if "mcp_servers" in data:
        del data["mcp_servers"]
        with open(settings, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=4, ensure_ascii=False) + "\n")
    sublime.load_settings("ACP.sublime-settings").erase("mcp_servers")


def open_view() -> Optional[sublime.View]:
    """The file's tab, if it is open in any window."""
    real = os.path.realpath(path())
    for w in sublime.windows():
        for v in w.views():
            if v.file_name() and os.path.realpath(v.file_name()) == real:
                return v
    return None


def busy() -> bool:
    """The file is open with unsaved changes: writing it now would fight
    the tab (its save would put the old servers back)."""
    v = open_view()
    if v and v.is_dirty():
        sublime.status_message("ACP: save or revert {} first".format(NAME))
        return True
    return False


def toggle(name: str) -> None:
    if busy():
        return
    servers = read()
    if name in servers:
        servers[name]["enabled"] = servers[name].get("enabled", True) is False
        if servers[name]["enabled"]:
            del servers[name]["enabled"]
        write(servers)


def delete(name: str) -> None:
    if busy():
        return
    servers = read()
    if servers.pop(name, None) is not None:
        write(servers)


TEMPLATE = '"command": "npx", "args": ["-y", "package-name"], "env": {}, "enabled": false'


def _free_name(taken) -> str:
    name, n = "new-server", 1
    while name in taken:
        n += 1
        name = "new-server-{}".format(n)
    return name


def add_template() -> Optional[str]:
    """A new server named new-server (new-server-2, ...), turned off until
    you edit it; its name.  With the file open in a tab, the entry goes into
    the tab (you save it) and None comes back: the tab already shows it."""
    v = open_view()
    if v:
        text = v.substr(sublime.Region(0, v.size()))
        name = _free_name(set(re.findall(r'^\s*"([^"]+)"\s*:\s*\{', text, re.M)))
        r = v.find(r'"mcpServers"\s*:\s*\{', 0)
        at = r.end() if r else v.size()
        v.run_command("acp_insert_at", {"point": at, "text": '\n        "{}": {{{}}},'.format(name, TEMPLATE)})
        key = v.find('"{}"'.format(name), at, sublime.LITERAL)
        if key:
            v.sel().clear()
            v.sel().add(sublime.Region(key.begin() + 1, key.end() - 1))
            v.show_at_center(key)
        if v.window():
            v.window().focus_view(v)
        return None
    servers = read()
    name = _free_name(servers)
    servers[name] = {"command": "npx", "args": ["-y", "package-name"], "env": {}, "enabled": False}
    write(servers)
    return name


def open_at(window: sublime.Window, name: Optional[str]) -> sublime.View:
    """Open the file with the cursor on `name`'s entry (its key selected)."""
    p = path()
    if not os.path.exists(p):
        write(read())
    view = window.open_file(p)

    def place(tries: int = 0) -> None:
        if view.is_loading() and tries < 50:
            sublime.set_timeout(lambda: place(tries + 1), 50)
            return
        if not name:
            return
        r = view.find(r'^\s*"{}"\s*:'.format(re.escape(name)), 0)
        if r:
            key = view.find(r'"{}"'.format(re.escape(name)), r.begin())
            view.sel().clear()
            view.sel().add(sublime.Region(key.begin() + 1, key.end() - 1))
            view.show_at_center(key)
    place()
    return view
