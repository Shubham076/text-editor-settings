"""
Sublime's own tools for the agents, as an MCP server running inside Sublime.

The server listens on 127.0.0.1 (a random port, a random token) and speaks
MCP's JSON-RPC over plain HTTP POSTs.  Agents get it as a stdio MCP server:
bin/mcp_bridge.py, started by the agent, forwards each line to this server
and prints the reply.  Stdio is the one MCP transport every ACP agent must
support; HTTP is optional.

The tools read Sublime's state on the main thread: its symbol index (fast,
already built, no grep), the open buffers (with unsaved edits), the
selection in front, the project's folders; one opens a file at a line so an
agent can show you something.
"""
from __future__ import annotations
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional

import sublime

from .acp import log

SERVER_NAME = "sublime"
MCP_VERSION = "2025-06-18"


def on_main(fn: Callable[[], Any], timeout: float = 5.0) -> Any:
    """Run `fn` on Sublime's main thread and wait for its result."""
    box: Dict[str, Any] = {}
    done = threading.Event()

    def run() -> None:
        try:
            box["value"] = fn()
        except Exception as e:
            box["error"] = e
        done.set()
    sublime.set_timeout(run, 0)
    if not done.wait(timeout):
        raise TimeoutError("Sublime did not answer in time")
    if "error" in box:
        raise box["error"]
    return box["value"]


def front_window() -> Optional[sublime.Window]:
    return sublime.active_window()


def is_panel(view: sublime.View) -> bool:
    return bool(view.settings().get("acp.chat"))


def editor_view(window: sublime.Window) -> Optional[sublime.View]:
    """The file view in front: the ACP panel is skipped."""
    v = window.active_view()
    if v and not is_panel(v):
        return v
    for g in range(window.num_groups()):
        v = window.active_view_in_group(g)
        if v and not is_panel(v):
            return v
    return None


# The tools ------------------------------------------------------------------

def _locations(found) -> List[Dict]:
    out = []
    for loc in found[:50]:
        out.append({"path": loc.path, "line": loc.row, "column": loc.col})
    return out


def find_symbol(args: Dict) -> Any:
    name = args.get("name", "")
    w = front_window()
    found = w.symbol_locations(name, sublime.SYMBOL_SOURCE_ANY, sublime.SYMBOL_TYPE_DEFINITION) if w else []
    return _locations(found) or "No definition of {!r} in Sublime's index.".format(name)


def find_references(args: Dict) -> Any:
    name = args.get("name", "")
    w = front_window()
    found = w.symbol_locations(name, sublime.SYMBOL_SOURCE_ANY, sublime.SYMBOL_TYPE_REFERENCE) if w else []
    return _locations(found) or "No references to {!r} in Sublime's index.".format(name)


def file_symbols(args: Dict) -> Any:
    path = args.get("path", "")
    for w in sublime.windows():
        v = w.find_open_file(path)
        if v:
            return [{"name": s.name, "line": v.rowcol(s.region.begin())[0] + 1, "kind": s.kind[2] if s.kind else ""}
                    for s in v.symbol_regions()][:300]
    return "{} is not open; open_file it first to list its symbols.".format(path)


def open_files(args: Dict) -> Any:
    out = []
    for w in sublime.windows():
        active = w.active_view()
        for v in w.views():
            if is_panel(v) or not v.file_name():
                continue
            out.append({"path": v.file_name(), "unsaved_changes": v.is_dirty(), "in_front": v == active})
    return out


def selection(args: Dict) -> Any:
    w = front_window()
    v = editor_view(w) if w else None
    if not v:
        return "No file is in front."
    sels = []
    for r in v.sel():
        a, b = v.rowcol(r.begin())[0] + 1, v.rowcol(r.end())[0] + 1
        sels.append({"start_line": a, "end_line": b, "text": v.substr(r)[:20000]})
    return {"path": v.file_name() or v.name() or "untitled", "selections": sels,
            "cursor_line": v.rowcol(v.sel()[0].begin())[0] + 1 if len(v.sel()) else None}


def buffer_text(args: Dict) -> Any:
    path = args.get("path", "")
    for w in sublime.windows():
        v = w.find_open_file(path)
        if v:
            return v.substr(sublime.Region(0, v.size()))
    return "{} is not open in Sublime (read it from disk instead).".format(path)


def project_folders(args: Dict) -> Any:
    w = front_window()
    return {"folders": w.folders() if w else [], "project_file": (w.project_file_name() if w else None)}


def open_file(args: Dict) -> Any:
    w = front_window()
    path = args.get("path", "")
    line = int(args.get("line") or 0)
    if not w or not path:
        return "Nothing opened."
    # Into the editor's group, never over the ACP panel.
    panel_group = next((w.get_view_index(v)[0] for v in w.views() if is_panel(v)), None)
    if panel_group is not None and w.active_group() == panel_group:
        w.focus_group(0 if panel_group != 0 else min(1, w.num_groups() - 1))
    w.open_file("{}:{}".format(path, line) if line else path, sublime.ENCODED_POSITION if line else 0)
    return "Opened {}{}.".format(path, ":{}".format(line) if line else "")


TOOLS: List[Dict] = [
    {"name": "find_symbol", "fn": find_symbol,
     "description": "Where a symbol (function, class, method, variable) is defined, from Sublime's symbol index of "
                    "the open project. Instant, no grep. Returns path, line, column.",
     "schema": {"type": "object", "properties": {"name": {"type": "string", "description": "The exact symbol name"}},
                "required": ["name"]}},
    {"name": "find_references", "fn": find_references,
     "description": "Where a symbol is used, from Sublime's index. Returns path, line, column.",
     "schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "file_symbols", "fn": file_symbols,
     "description": "The symbols of a file open in Sublime, with their lines: an outline.",
     "schema": {"type": "object", "properties": {"path": {"type": "string", "description": "Absolute path"}},
                "required": ["path"]}},
    {"name": "open_files", "fn": open_files,
     "description": "The files open in Sublime, which have unsaved changes, and which is in front.",
     "schema": {"type": "object", "properties": {}}},
    {"name": "selection", "fn": selection,
     "description": "The user's selection(s) and cursor line in the file in front in Sublime.",
     "schema": {"type": "object", "properties": {}}},
    {"name": "buffer_text", "fn": buffer_text,
     "description": "The text of a file as it is in Sublime's buffer, unsaved edits included.",
     "schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "project_folders", "fn": project_folders,
     "description": "The folders of the Sublime window's project.",
     "schema": {"type": "object", "properties": {}}},
    {"name": "open_file", "fn": open_file,
     "description": "Open a file in Sublime at a line, to show the user something.",
     "schema": {"type": "object", "properties": {"path": {"type": "string"}, "line": {"type": "integer"}},
                "required": ["path"]}},
]
BY_NAME = {t["name"]: t for t in TOOLS}


def call_tool(name: str, args: Dict) -> Dict:
    tool = BY_NAME.get(name)
    if not tool:
        return {"content": [{"type": "text", "text": "No tool named " + name}], "isError": True}
    try:
        value = on_main(lambda: tool["fn"](args or {}))
        text = value if isinstance(value, str) else json.dumps(value, indent=1, ensure_ascii=False)
        return {"content": [{"type": "text", "text": text}]}
    except Exception as e:
        return {"content": [{"type": "text", "text": "{}: {}".format(type(e).__name__, e)}], "isError": True}


# MCP over HTTP ----------------------------------------------------------------

def handle(msg: Dict) -> Optional[Dict]:
    """One MCP JSON-RPC message in, its reply out (None for a notification)."""
    method, rid = msg.get("method"), msg.get("id")
    if rid is None:
        return None
    if method == "initialize":
        version = (msg.get("params") or {}).get("protocolVersion") or MCP_VERSION
        result: Any = {"protocolVersion": version, "capabilities": {"tools": {}},
                       "serverInfo": {"name": SERVER_NAME, "version": "0.1.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["schema"]}
                            for t in TOOLS]}
    elif method == "tools/call":
        p = msg.get("params") or {}
        result = call_tool(p.get("name", ""), p.get("arguments") or {})
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "method not found: {}".format(method)}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


class Server:
    def __init__(self) -> None:
        self.httpd: Optional[ThreadingHTTPServer] = None
        self.token = secrets.token_hex(16)

    @property
    def port(self) -> int:
        return self.httpd.server_address[1] if self.httpd else 0

    def start(self) -> None:
        if self.httpd:
            return
        token = self.token

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                if self.headers.get("X-ACP-Token") != token:
                    self.send_response(403)
                    self.end_headers()
                    return
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                try:
                    reply = handle(json.loads(body.decode("utf-8")))
                except Exception as e:
                    reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(e)}}
                data = json.dumps(reply).encode("utf-8") if reply else b""
                self.send_response(200 if reply else 204)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if data:
                    self.wfile.write(data)

            def log_message(self, *a) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        log("[tools] MCP server on 127.0.0.1:{}".format(self.port))

    def stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None


server = Server()


def bridge_path() -> str:
    return os.path.join(sublime.packages_path(), "ACP", "bin", "mcp_bridge.py")


def stdio_entry(python: str) -> Dict:
    """The Sublime tools as an ACP stdio MCP server entry for session/new."""
    server.start()
    return {"name": SERVER_NAME, "command": python, "args": [bridge_path()],
            "env": [{"name": "ACP_SUBLIME_PORT", "value": str(server.port)},
                    {"name": "ACP_SUBLIME_TOKEN", "value": server.token}]}
