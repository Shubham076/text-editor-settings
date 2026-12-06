"""
The ACP panel: one buffer per window, in a column of its own on the right.

    line 1          empty: the top padding, and the anchor of the phantom
                    that draws the header and the thread
    line 2          empty: the input box's top
    line 3 …        the composer: plain text you type, with real cursors,
                    undo, completions and your key bindings
    the last line   empty: the input box's foot; the key hints under it

Lines 2 to the last are the input box: the syntax scopes them
meta.acp.composer through their newlines, and the scheme copy fills that
scope to the view's edge.  The box is all fill: a phantom stops ~9px short
of the scrollbar, and the fill does not paint behind an inline phantom (which
also sits on the baseline), so phantom pieces could not line up with it.
The chips sit just above the box, in the thread's phantom.  The thread is never buffer
text, so typing and the agent's replies never touch each other; the empty
lines around the composer are guarded.
"""
from __future__ import annotations
import os
import re
import time
from typing import Dict, List, Optional

import sublime
import sublime_plugin

from . import dummy, render, scheme
from .session import client
from . import mcpfile, store
from .colors import Colors

SETTING = "acp.chat"
SYNTAX = "Packages/ACP/ACP Composer.sublime-syntax"
NAME = "ACP"
LAYOUT_KEY = "acp.saved_layout"
PANEL_SHARE = 0.42
MAX_COL = 760   # the mock's column, px at 13px
SIDE = 24       # the mock's padding beside the column
NARROW_SIDE = 14  # beside it when the panel is narrower than the mock
WATCH_KEY = "acp.theme"

VIEW_SETTINGS = {
    SETTING: True,
    "line_numbers": False, "gutter": False, "fold_buttons": False, "draw_indent_guides": False,
    "word_wrap": True, "wrap_width": 0, "highlight_line": False, "scroll_past_end": False,
    "rulers": [], "draw_white_space": "none", "spell_check": False, "mini_diff": False,
    "show_definitions": False, "match_brackets": False, "match_selection": False,
    "draw_centered": False, "auto_indent": False, "tab_completion": False, "repl": True,
    "auto_complete": True, "auto_complete_selector": "text.acp",
    "auto_complete_triggers": [{"characters": "@/", "selector": "text.acp"}],
    # Paths stay one word, so @core/chat.py completes as a whole; @ is a
    # separator, so the word after it is the path alone.
    "word_separators": "\\()\"':,;<>~!@#$%^&*|+=[]{}`?",
    "translate_tabs_to_spaces": True, "indent_subsequent_lines": True,
}

panels: Dict[int, "Panel"] = {}     # window id -> its open panel
states: Dict[int, Dict] = {}        # window id -> {"threads": [...], "current": i}


def state_for(window: sublime.Window) -> Dict:
    st = states.get(window.id())
    if st is None:
        demo = sublime.load_settings("ACP.sublime-settings").get("demo_threads", False)
        threads = dummy.threads() if demo else store.load_all(window.folders()[0] if window.folders() else None)
        st = states[window.id()] = {"threads": threads, "current": 0}
    return st


def is_chat(view: Optional[sublime.View]) -> bool:
    return bool(view and view.is_valid() and view.settings().get(SETTING))


# The composer's left padding inside the box: real spaces at the start of
# each line (the fill starts where the text starts, so only text can pad it).
# The cursor never goes into them, composer() leaves them out, and wrapped
# lines keep them (indent_subsequent_lines).
PAD = "  "


class Fuse:
    """A breaker for the listener's hooks: they edit the view or its
    selection, which fires them again.  If one fires more than LIMIT times
    in a second, the hooks switch off for the session and what they saw is
    written to the package's log, instead of the plugin host spinning (it
    did once, 2026-12-05)."""
    LIMIT = 300

    def __init__(self) -> None:
        self.blown = False
        self.window_start = 0.0
        self.count = 0

    def ok(self, view: sublime.View, hook: str) -> bool:
        if self.blown:
            return False
        now = time.time()
        if now - self.window_start > 1.0:
            self.window_start, self.count = now, 0
        self.count += 1
        if self.count <= self.LIMIT:
            return True
        self.blown = True
        try:
            path = os.path.join(sublime.cache_path(), "ACP-fuse.log")
            with open(path, "a", encoding="utf-8") as fh:
                fh.write("{} {} fired {} times in 1s; text={!r} sel={}\n".format(
                    time.strftime("%H:%M:%S"), hook, self.count, view.substr(sublime.Region(0, min(view.size(), 400))),
                    [(r.a, r.b) for r in view.sel()]))
        except Exception:
            pass
        sublime.status_message("ACP: input guards switched off (they looped); see ACP-fuse.log")
        return False


fuse = Fuse()


def top_of(view: sublime.View) -> int:
    """Where the composer starts: after line 1 and the box's top line."""
    return 2


def title_from(text: str, limit: int = 40) -> str:
    """A thread's name from its first message: the first line with text,
    @mentions and extra spaces out, cut at a word near `limit` with "…"."""
    import re
    line = next((l for l in text.splitlines() if l.strip()), "")
    line = re.sub(r"@\S+", "", line)
    line = re.sub(r"\s+", " ", line).strip(" .,:;-")
    if len(line) <= limit:
        return line
    cut = line[:limit + 1].rsplit(" ", 1)[0] if " " in line[:limit + 1] else line[:limit]
    if len(cut) < limit * 0.6:      # one long word: cut it instead
        cut = line[:limit]
    return cut.rstrip(" .,:;-") + "…"


def agent_name(t: Dict) -> str:
    return dummy.provider(t.get("provider", "claude"))[1]


def home(path: str) -> str:
    h = os.path.expanduser("~")
    return "~" + path[len(h):] if path.startswith(h) else path


# The panel ----------------------------------------------------------------

class Panel:
    def __init__(self, window: sublime.Window, view: sublime.View) -> None:
        self.window = window
        self.view = view
        # Phantoms an earlier load of the package drew under these keys.
        view.erase_phantoms("acp")
        view.erase_phantoms("acp.hint")
        # What is drawn over the box, top to bottom: (html, phantom id).
        self.shown: List[tuple] = []
        self.cache: Dict = {}         # render.page_parts: a message's HTML
        self.cache_for = None         # the thread and the look the cache holds
        self.hints = sublime.PhantomSet(view, "acp.hint")
        view.erase_phantoms("acp.chips")
        self.drawn = None
        self.gen = 0          # bumps to cancel a running stream or spinner
        # "chat", or "threads": the thread list, the box searching it.
        self.mode = "chat"
        self.query = ""
        self.sel = 0          # the selected row of the thread list
        self.frame = 0        # the spinner's frame; spinning while waiting
        self.spinning = False
        view.set_name(NAME)   # also renames a panel an earlier version opened
        panels[window.id()] = self
        self.tick()

    @property
    def state(self) -> Dict:
        return state_for(self.window)

    @property
    def thread(self) -> Dict:
        st = self.state
        if not st["threads"]:
            key = sublime.load_settings("ACP.sublime-settings").get("default_provider", "claude")
            # No agent starts here: the first message (or + New) starts it.
            st["threads"].append(self.fresh_thread(key))
            st["current"] = 0
        st["current"] = max(0, min(st["current"], len(st["threads"]) - 1))
        return st["threads"][st["current"]]

    # Sizes and colors

    def total_width(self) -> float:
        """The view's whole width: viewport_extent leaves out the margins."""
        return self.view.viewport_extent()[0] + 2 * (self.view.settings().get("margin") or 0)

    def _key(self):
        s = self.view.settings()
        return (self.view.style().get("background"), int(self.total_width()),
                s.get("font_size"), s.get("font_face"), scheme.current_base(self.window))

    def metrics(self) -> render.Metrics:
        s = self.view.settings()
        size = float(s.get("font_size") or 13)
        k = size / 13.0
        vw = self.total_width()
        side = int(round((SIDE if vw >= (MAX_COL + 2 * SIDE) * k else NARROW_SIDE) * k))
        col = min(vw - 2 * side, MAX_COL * k)
        # The column centred, as in the mock: the margin both sides of it.
        margin = max(side, int((vw - col) / 2))
        if s.get("margin") != margin:
            s.set("margin", margin)
        # Fonts: the composer's 13/21 in the mock is the editor's size here.
        pad = int(round(6 * k))
        if s.get("line_padding_top") != pad // 2:
            s.set("line_padding_top", pad // 2)
            s.set("line_padding_bottom", pad - pad // 2)
        width = int(vw - 2 * margin) - render.SLACK
        return render.Metrics(k, width, s.get("font_face") or "", self.view.em_width())

    def cwd(self) -> str:
        folders = self.window.folders()
        return home(folders[0]) if folders else "~"

    # Drawing

    def draw(self, scroll: bool = False) -> None:
        if not self.view.is_valid():
            return
        base = scheme.current_base(self.window)
        if self.view.settings().get("acp.base") != base:
            self.retheme(base, scroll)
            return
        c = Colors(self.view)
        m = self.metrics()
        t = self.thread
        if self.mode == "threads":
            rows = self.rows()
            self.sel = max(0, min(self.sel, len(rows) - 1))
            parts = [render.threads_page(rows, self.sel, self.query, "acp", c, m)]
            status = "ACP · {} threads".format(len(self.state["threads"]))
        elif self.mode == "mcp":
            rows = self.mcp_rows()
            self.sel = max(0, min(self.sel, len(rows) - 1))
            parts = [render.mcp_page(rows, self.sel, self.query, c, m)]
            status = "ACP · MCP servers"
        else:
            # The cache is for one thread drawn one way: another thread, or
            # other colors or sizes, starts it again.
            look = (id(t), self._key(), m.W, m.k)
            if self.cache_for != look:
                self.cache_for = look
                self.cache.clear()
            parts = render.page_parts(t, agent_name(t), self.cwd(), c, m, self.cache)
            status = "ACP · {}   ·   {}   ·   turn {}".format(
                agent_name(t), {"connecting": "starting…", "busy": "working…", "failed": "not connected",
                                "ready": "ready"}.get(t.get("conn"), "idle"), t.get("turn", 0))
        self.show_parts(parts)
        self._c, self._m = c, m
        self.place_hint()
        self.view.set_status("acp", status)
        show_attention(self.window)
        self.drawn = self._key()
        if scroll:
            # The phantom's new height is laid out after this call returns.
            self.view.show(self.view.size(), True)
            sublime.set_timeout(lambda: self.view.is_valid() and self.view.show(self.view.size(), True), 60)

    def show_parts(self, parts: List[str]) -> None:
        """The phantoms over the box become `parts`, top to bottom.

        Sublime stacks the phantoms of one place in the order they were
        added, so one that changes cannot be replaced where it stands: it
        would land under the ones after it.  From the first part that
        differs down, the old ones are taken away and the new ones added,
        in order.  A streamed chunk changes the last message, so that is
        one phantom (and the chips under it); what is above is not touched,
        which is what keeps a long thread quick."""
        same = 0
        while same < len(parts) and same < len(self.shown) and self.shown[same][0] == parts[same]:
            same += 1
        for _, pid in self.shown[same:]:
            self.view.erase_phantom_by_id(pid)
        del self.shown[same:]
        for html in parts[same:]:
            pid = self.view.add_phantom("acp", sublime.Region(0, 0), html, sublime.LAYOUT_BLOCK, self.navigate)
            self.shown.append((html, pid))

    def retheme(self, base: str, scroll: bool = False) -> None:
        """A new scheme: back to the user's for a moment so its colors can be
        read, then a copy of it with the input box's fill."""
        s = self.view.settings()
        s.erase("color_scheme")
        s.set("acp.base", base)

        def later() -> None:
            if not self.view.is_valid():
                return
            path = scheme.write_copy(base, Colors(self.view).input_bg)
            if path:
                s.set("color_scheme", path)
            sublime.set_timeout(lambda: self.draw(scroll), 50)
        sublime.set_timeout(later, 150)

    def place_hint(self) -> None:
        if not getattr(self, "_c", None):
            return
        # Under the box's foot line.
        end = max(1, self.view.size() - 1)
        spin = self.waiting_label() if self.mode == "chat" else None
        spinner = (render.SPIN[self.frame % len(render.SPIN)], spin) if spin else None
        self.hints.update([sublime.Phantom(sublime.Region(end, end),
                                           render.hint(self.thread, self._c, self._m, self.mode, spinner),
                                           sublime.LAYOUT_BLOCK, self.navigate)])
        if spin and not self.spinning:
            self.spinning = True
            sublime.set_timeout(self._spin, 100)

    def waiting_label(self) -> Optional[str]:
        """What the panel is waiting on, while it waits: shown by the spinner
        under the box.  Nothing while a permission card waits for you."""
        t = self.thread
        conn = t.get("conn")
        if conn == "connecting":
            return "Starting {}…".format(agent_name(t))
        if conn != "busy":
            return None
        msgs = t["messages"]
        if any(m["kind"] == "permission" and not m.get("state") for m in msgs):
            return None
        last = msgs[-1] if msgs else {}
        if last.get("kind") == "tool" and last.get("status") in ("pending", "in_progress"):
            return "Running: {}".format((last.get("title") or "a tool").splitlines()[0][:60])
        if last.get("kind") == "agent" and last.get("streaming"):
            return "Writing…"
        return "Thinking…"

    def _spin(self) -> None:
        """The spinner's next frame: only the small hints phantom redraws."""
        if not self.view.is_valid() or panels.get(self.window.id()) is not self or not getattr(self, "_c", None):
            self.spinning = False
            return
        if not (self.mode == "chat" and self.waiting_label()):
            self.spinning = False
            self.place_hint()
            return
        self.frame += 1
        self.place_hint_only()
        sublime.set_timeout(self._spin, 100)

    def place_hint_only(self) -> None:
        end = max(1, self.view.size() - 1)
        spin = self.waiting_label()
        spinner = (render.SPIN[self.frame % len(render.SPIN)], spin) if spin else None
        self.hints.update([sublime.Phantom(sublime.Region(end, end),
                                           render.hint(self.thread, self._c, self._m, self.mode, spinner),
                                           sublime.LAYOUT_BLOCK, self.navigate)])

    def tick(self) -> None:
        """Redraw when the scheme, the theme, the font or the width changed:
        the phantoms carry the colors and sizes they were drawn with."""
        if not self.view.is_valid() or panels.get(self.window.id()) is not self:
            return
        if self._key() != self.drawn:
            self.draw()
        sublime.set_timeout(self.tick, 500)

    # The composer

    @property
    def top(self) -> int:
        return top_of(self.view)

    def composer(self) -> str:
        raw = self.view.substr(sublime.Region(self.top, max(self.top, self.view.size() - 2)))
        return "\n".join(line[len(PAD):] if line.startswith(PAD) else line for line in raw.split("\n"))

    def set_composer(self, text: str) -> None:
        body = "\n".join(PAD + line for line in text.split("\n"))
        self.view.run_command("acp_replace", {"text": "\n" * self.top + body + "\n\n"})
        end = self.view.size() - 2
        self.view.sel().clear()
        self.view.sel().add(end)
        self.place_hint()

    def save_draft(self) -> None:
        if self.view.is_valid() and self.mode == "chat":
            self.thread["draft"] = self.composer()

    # The thread list

    def fresh_thread(self, provider_key: str, title: str = "") -> Dict:
        """A new thread for this window's project (written to disk once
        something is said in it)."""
        t = dummy.new_thread(provider_key, title)
        folders = self.window.folders()
        t["cwd"] = folders[0] if folders else None
        store.stamp(t)
        return t

    def rows(self) -> List[Dict]:
        """The threads the search lets through, grouped as listed."""
        q = self.query.lower()
        out = []
        for i, t in enumerate(self.state["threads"]):
            snip = dummy.snippet(t)
            if q and q not in (t["title"] + " " + snip).lower():
                continue
            n = len([m for m in t["messages"] if m["kind"] in ("user", "agent")])
            when = store.when_text(t.get("updated")) if "updated" in t else t.get("when", "")
            group = store.group_of(t) if "updated" in t else dummy.group_of(t)
            out.append({"index": i, "title": t["title"], "when": "current" if i == self.state["current"] else when,
                        "flag": render.NEEDS_YOU if waiting(t) else render.WORKING if t.get("conn") == "busy" else "",
                        "snippet": snip, "group": group,
                        "meta": "{} · {} · {} msgs".format(agent_name(t), t["model"], n)})
        order = {g: k for k, g in enumerate(dummy.GROUPS)}
        out.sort(key=lambda r: order[r["group"]])
        return out

    def show_threads(self) -> None:
        self.save_draft()
        self.gen += 1
        self.mode = "threads"
        self.view.settings().set("acp.threads", True)
        self.query = ""
        cur = self.state["current"]
        self.sel = next((n for n, r in enumerate(self.rows()) if r["index"] == cur), 0)
        self.clear_box()
        self.draw()

    def clear_box(self) -> None:
        """The lists (threads, MCP servers) have no input box: the buffer is
        one empty line, so nothing is filled grey, and no cursor (nothing to
        type).  show_chat puts the box back."""
        self.view.run_command("acp_replace", {"text": "\n"})
        self.view.sel().clear()
        self.view.set_viewport_position((0, 0), False)

    def show_chat(self, index: Optional[int] = None) -> None:
        if index is not None:
            self.save_draft()
            self.gen += 1
            self.state["current"] = index
        self.mode = "chat"
        self.view.settings().set("acp.threads", False)
        self.set_composer(self.thread.get("draft", ""))
        self.draw(scroll=True)

    def move(self, delta: int) -> None:
        n = len(self.mcp_rows() if self.mode == "mcp" else self.rows())
        self.sel = max(0, min(self.sel + delta, n - 1))
        self.draw()

    def open_selected(self) -> None:
        rows = self.rows()
        if rows:
            self.show_chat(rows[self.sel]["index"])
        else:
            # Nothing matches: a new thread named after the search.
            self.window.run_command("acp_new_thread", {"title": self.query})

    def delete_selected(self) -> None:
        rows = self.rows()
        if rows:
            self.delete_thread(rows[self.sel]["index"])

    def delete_thread(self, i: int) -> None:
        """The trash icon (or ⌘⌫): a thread with messages asks first; a
        running turn is stopped."""
        st = self.state
        if not 0 <= i < len(st["threads"]):
            return
        t = st["threads"][i]
        if any(m["kind"] == "user" for m in t["messages"]) and not sublime.ok_cancel_dialog(
                "Delete the thread “{}”?".format(t["title"]), "Delete"):
            return
        if t.get("conn") == "busy":
            client.cancel(t)
        if t.get("session_id"):
            client.sessions.pop(t["session_id"], None)
        store.delete(t)
        del st["threads"][i]
        if not st["threads"]:
            st["threads"].append(dummy.new_thread())
        if st["current"] > i or st["current"] >= len(st["threads"]):
            st["current"] = max(0, st["current"] - 1)
        self.draw()

    def new_thread(self, provider_key: str, title: str = "") -> None:
        self.save_draft()
        self.state["threads"].insert(0, self.fresh_thread(provider_key, title))
        self.state["current"] = 0
        self.mode = "chat"
        # Start its agent and session now, so the first message goes out at once.
        client.start(self.window, self.thread)
        self.show_chat()

    # The MCP servers list

    def mcp_rows(self) -> List[Dict]:
        q = self.query.lower()
        conf = sublime.load_settings("ACP.sublime-settings")
        rows = [{"key": "", "builtin": True, "name": "sublime", "enabled": conf.get("sublime_tools", True) is not False,
                 "summary": "Sublime's tools: find_symbol, find_references, file_symbols, selection, buffer_text…"}]
        for e in mcpfile.entries():
            if e.get("type") in ("http", "sse"):
                summary = "{}  {}".format(e.get("type"), e.get("url", ""))
            else:
                summary = " ".join([e.get("command", "")] + [str(a) for a in e.get("args") or []])
            rows.append({"key": e["name"], "name": e["name"], "summary": summary,
                         "enabled": e.get("enabled", True) is not False})
        return [r for r in rows if not q or q in (r["name"] + " " + r["summary"]).lower()]

    def show_mcp(self) -> None:
        self.save_draft()
        self.mode = "mcp"
        self.view.settings().set("acp.threads", True)   # the list keys
        self.query = ""
        self.sel = 0
        self.clear_box()
        self.draw()

    def mcp_toggle(self, name: str) -> None:
        """A server's switch: the built-in one ("") is the sublime_tools
        setting, yours are in ACP-mcp.json."""
        if not name:
            conf = sublime.load_settings("ACP.sublime-settings")
            save_user_setting("sublime_tools", conf.get("sublime_tools", True) is False)
        else:
            mcpfile.toggle(name)
        self.draw()

    def mcp_delete(self, name: str) -> None:
        if not name or not sublime.ok_cancel_dialog(
                "Delete the MCP server “{}” from {}?".format(name, mcpfile.NAME), "Delete"):
            return
        mcpfile.delete(name)
        self.draw()

    def mcp_edit(self, name: Optional[str]) -> None:
        """Edit: the servers' file, the cursor on this one.  + Add: a new
        server (off until edited) and the cursor on it."""
        if name is None:
            name = mcpfile.add_template()
            self.draw()
            if name is None:      # it went into the open tab
                return
        self.window.focus_group(self.left_group())
        mcpfile.open_at(self.window, name)

    def query_changed(self) -> None:
        q = self.composer().strip()
        if q != self.query:
            self.query = q
            self.sel = 0
            self.draw()

    # Clicks in the phantom

    def navigate(self, href: str) -> None:
        kind, _, rest = href.partition(":")
        t = self.thread
        if kind == "threads":
            self.show_threads()
        elif kind == "link":
            self.open_link(rest)
        elif kind == "rename":
            self.window.run_command("acp_rename_thread")
        elif kind == "mcp":
            self.show_mcp()
        elif kind == "mcp-add":
            self.mcp_edit(None)
        elif kind == "mcp-toggle":
            self.mcp_toggle(rest)
        elif kind == "mcp-edit":
            self.mcp_edit(rest)
        elif kind == "mcp-del":
            self.mcp_delete(rest)
        elif kind == "thread":
            self.show_chat(int(rest))
        elif kind == "thread-del":
            self.delete_thread(int(rest))
        elif kind == "new":
            self.window.run_command("acp_new_thread")
        elif kind == "send":
            self.send()
        elif kind == "add":
            self.window.run_command("acp_add_selection")
        elif kind in ("model", "mode", "effort"):
            self.window.run_command("acp_pick", {"what": kind})
        elif kind == "ctx":
            del t["context"][int(rest)]
            self.draw()
        elif kind == "open":
            self.open_context(t["context"][int(rest)])
        elif kind == "tool":
            msg = t["messages"][int(rest)]
            msg["open"] = not msg.get("open")
            self.draw()
        elif kind == "diff":
            self.open_diff(t["messages"][int(rest)])
        elif kind == "perm":
            i, _, answer = rest.partition(":")
            self.answer(int(i), answer)
        elif kind == "auth":
            client.authenticate(self.window, t, rest)
        elif kind == "think":
            msg = t["messages"][int(rest)]
            msg["open"] = not msg.get("open")
            self.draw()
        elif kind == "retry":
            self.retry(int(rest))
        elif kind == "copy":
            msg = t["messages"][int(rest)]
            sublime.set_clipboard(msg.get("text", ""))
            sublime.status_message("ACP: copied")
            self.show_copied(msg, "msg")
        elif kind == "code":
            i, k, what = rest.split(":")
            msg = t["messages"][int(i)]
            blocks = render.code_blocks(msg.get("text", ""))
            if int(k) < len(blocks):
                self.take_code(blocks[int(k)], what == "insert")
                if what == "copy":
                    self.show_copied(msg, int(k))

    def retry(self, i: int) -> None:
        """An error's retry button: the error goes, and the last message of
        the user's is sent again with what was attached to it (the agent is
        started again if that is what failed)."""
        t = self.thread
        msgs = t["messages"]
        if t.get("conn") == "busy" or i != len(msgs) - 1 or msgs[i].get("tone") != "error":
            return
        last = next((m for m in reversed(msgs) if m["kind"] == "user"), None)
        if not last:
            return
        del msgs[i]
        client.send(self.window, t, last["text"], last.get("_context") or [])
        self.draw(scroll=True)

    def show_copied(self, msg: Dict, what) -> None:
        """The copy button that was clicked is a check for a moment: `what`
        is "msg" for the message's own, or the number of its code block."""
        msg["_copied"] = what
        self.draw()

        def back() -> None:
            if msg.get("_copied") == what:
                del msg["_copied"]
                if self.view.is_valid():
                    self.draw()
        sublime.set_timeout(back, 1500)

    def take_code(self, code: str, insert: bool) -> None:
        """A code block's links: to the clipboard, or over the selections of
        the file in front (at its carets when nothing is selected)."""
        if not insert:
            sublime.set_clipboard(code)
            sublime.status_message("ACP: code copied")
            return
        view = editor_view(self.window)
        if not view or view.is_read_only():
            sublime.status_message("ACP: no file in front to insert into")
            return
        view.run_command("acp_put", {"text": code})
        self.window.focus_view(view)

    def open_link(self, url: str) -> None:
        """A link in a message: a web address in the browser, a path (with
        :line) in the editor, relative to the project's first folder."""
        if re.match(r"^[a-z][a-z0-9+.-]*://", url) and not url.startswith("file://"):
            sublime.run_command("open_url", {"url": url})
            return
        path = url[7:] if url.startswith("file://") else url
        path = path.split("#", 1)[0]
        folders = self.window.folders()
        if not os.path.isabs(path) and folders:
            path = os.path.join(folders[0], path)
        self.window.focus_group(self.left_group())
        self.window.open_file(path, sublime.ENCODED_POSITION)

    def left_group(self) -> int:
        g = self.window.get_view_index(self.view)[0]
        return 0 if g != 0 else min(1, self.window.num_groups() - 1)

    def open_context(self, item: Dict) -> None:
        folders = self.window.folders()
        path = item["path"] if os.path.isabs(item["path"]) or not folders else os.path.join(folders[0], item["path"])
        lines = item.get("lines")
        target = "{}:{}".format(path, lines[0]) if lines else path
        self.window.focus_group(self.left_group())
        self.window.open_file(target, sublime.ENCODED_POSITION)

    def open_diff(self, msg: Dict) -> None:
        self.window.focus_group(self.left_group())
        v = self.window.new_file()
        v.set_name("Edit · " + msg.get("path", ""))
        v.set_scratch(True)
        v.assign_syntax("Packages/Diff/Diff.sublime-syntax")
        if msg.get("diffs"):
            import difflib
            body = []
            for path, old, new in msg["diffs"]:
                body += list(difflib.unified_diff(old.splitlines(), new.splitlines(),
                                                  "a/" + path, "b/" + path, lineterm=""))
            v.set_name("Edit · " + os.path.basename(msg["diffs"][0][0]))
        else:
            body = ["--- a/" + msg["path"], "+++ b/" + msg["path"], "@@ -211,2 +211,4 @@"]
            body += [sign + text for sign, _, text in msg["lines"]]
        v.run_command("append", {"characters": "\n".join(body) + "\n"})
        v.set_read_only(True)

    def answer(self, i: int, option_id: str) -> None:
        """A permission card's button: the option goes back to the agent."""
        client.answer_permission(self.thread, i, option_id)
        self.draw()

    def send(self) -> None:
        if self.mode == "threads":
            self.open_selected()
            return
        text = self.composer().strip()
        if not text:
            return
        if text in ("/model", "/mode"):
            self.set_composer("")
            self.window.run_command("acp_pick", {"what": text[1:]})
            return
        if text == "/clear":
            self.set_composer("")
            self.window.run_command("acp_new_thread")
            return
        t = self.thread
        if t.get("conn") == "busy":
            sublime.status_message("ACP: the agent is still answering (⌘. stops it)")
            return
        if not any(m["kind"] == "user" for m in t["messages"]) and t["title"] == "New thread" and not t.get("renamed"):
            t["title"] = title_from(text) or t["title"]
        context, t["context"] = t["context"], []
        # kept with the message, for a retry after an error
        t["messages"].append({"kind": "user", "text": text, "_context": context})
        t["draft"] = ""
        store.touch(t)
        self.set_composer("")
        client.send(self.window, t, text, context)
        self.draw(scroll=True)

    def stop(self) -> None:
        client.cancel(self.thread)
        self.draw()

    def add_context(self, items: List[Dict]) -> None:
        ctx = self.thread["context"]
        for item in items:
            if all(c["label"] != item["label"] for c in ctx):
                ctx.append(item)
        self.draw()


# Opening and closing --------------------------------------------------------

def restore_layout(window: sublime.Window) -> None:
    saved = window.settings().get(LAYOUT_KEY)
    if not saved:
        return
    n = len(saved["cells"])
    if window.num_groups() > n and all(not window.views_in_group(g) for g in range(n, window.num_groups())):
        window.set_layout(saved)
    window.settings().erase(LAYOUT_KEY)


def open_panel(window: sublime.Window, focus: bool = True) -> Panel:
    p = panels.get(window.id())
    if not (p and p.view.is_valid()) and any(is_chat(v) for v in window.views()):
        adopt(window, "open_panel")
        p = panels.get(window.id())
    if p and p.view.is_valid():
        if focus:
            window.focus_view(p.view)
        return p
    back = window.active_view()
    layout = window.layout()
    window.settings().set(LAYOUT_KEY, layout)
    cols, rows, cells = layout["cols"], layout["rows"], layout["cells"]
    n = len(cols)
    window.set_layout({
        "cols": [c * (1 - PANEL_SHARE) for c in cols] + [1.0],
        "rows": rows,
        "cells": cells + [[n - 1, 0, n, len(rows) - 1]],
    })
    window.focus_group(window.num_groups() - 1)
    v = window.new_file(syntax=SYNTAX)
    s = v.settings()
    for key, value in VIEW_SETTINGS.items():
        s.set(key, value)
    v.set_scratch(True)
    v.set_name(NAME)
    p = Panel(window, v)
    p.set_composer(p.thread.get("draft", ""))
    p.draw(scroll=True)
    if focus:
        window.focus_view(v)
    elif back:
        window.focus_view(back)
    return p


def close_panel(window: sublime.Window) -> None:
    p = panels.pop(window.id(), None)
    if p and p.view.is_valid():
        p.save_draft()
        p.gen += 1
        p.view.settings().set("acp.closing", True)
        p.view.close()
    sublime.set_timeout(lambda: restore_layout(window), 50)


def life(text: str) -> None:
    """Opening, closing, quitting and starting: in ACP.log, tagged [life]."""
    from .acp import log
    log("[life] " + text)


def is_orphan(view: Optional[sublime.View]) -> bool:
    """An ACP tab with no panel behind it: one a session or a workspace
    brought back by itself."""
    if not is_chat(view) or view.settings().get("acp.closing") or not view.window():
        return False
    p = panels.get(view.window().id())
    return not (p and p.view == view)


def adopt(window: sublime.Window, why: str) -> None:
    """An ACP tab with no panel behind it (a session restored it after a
    quit that was not cmd+Q, or this package was reloaded): make it a
    working panel again, in place.  Nothing is closed at startup."""
    if window.id() in panels and panels[window.id()].view.is_valid():
        return
    chats = [v for v in window.views() if is_chat(v) and not v.settings().get("acp.closing")]
    if not chats:
        return
    for extra in chats[1:]:          # one panel a window
        extra.settings().set("acp.closing", True)
        extra.close()
    p = Panel(window, chats[0])
    p.mode = "chat"
    chats[0].settings().set("acp.threads", False)
    p.set_composer(p.thread.get("draft", ""))
    p.draw(scroll=True)
    life("{}: ACP tab in window {} picked up as a panel again".format(why, window.id()))


def adopt_later(view: sublime.View, why: str) -> None:
    """Adopt `view`'s window's tab if it is still an orphan a moment later
    (open_panel makes the tab just before its Panel exists)."""
    def check() -> None:
        if view.is_valid() and is_orphan(view):
            adopt(view.window(), why)
    sublime.set_timeout(check, 50)


def close_acp_views(window: sublime.Window) -> None:
    """Every ACP tab in `window` closed, its draft kept, the layout put
    back (the panel's column taken away)."""
    p = panels.pop(window.id(), None)
    if p and p.view.is_valid():
        p.save_draft()
        p.gen += 1
    chats = [v for v in window.views() if is_chat(v)]
    group = window.get_view_index(chats[0])[0] if chats else -1
    # Sublime closes a window when its last tab closes
    # (close_windows_when_empty): never because of an ACP tab.  A restored
    # window whose only tab is the ACP one vanished at startup.  The
    # preference is off (in memory only) while the tabs close.
    last = chats and len(window.sheets()) <= len(chats)
    prefs = sublime.load_settings("Preferences.sublime-settings")
    keep = prefs.get("close_windows_when_empty")
    if last:
        prefs.set("close_windows_when_empty", False)
    try:
        for v in chats:
            v.settings().set("acp.closing", True)
            v.close()
    finally:
        if last:
            if keep is None:
                prefs.erase("close_windows_when_empty")
            else:
                prefs.set("close_windows_when_empty", keep)
            life("window {}: the ACP tab was its last tab; the window stays".format(window.id()))
    had_layout = bool(window.settings().get(LAYOUT_KEY))
    if had_layout:
        restore_layout(window)
    elif group >= 0:
        drop_column(window, group)
    if chats or had_layout:
        life("closed {} ACP tab(s) in window {}; layout {} -> {} group(s)".format(
            len(chats), window.id(), "restored" if had_layout else "column dropped", window.num_groups()))


def drop_column(window: sublime.Window, group: int) -> None:
    """No saved layout (it was lost with the session): take the panel's
    group away if it is the last column and empty now."""
    layout = window.layout()
    cols, cells = layout["cols"], layout["cells"]
    if (group == window.num_groups() - 1 and len(cols) > 2 and not window.views_in_group(group)
            and cells[group][0] == len(cols) - 2):
        width = cols[-2]
        window.set_layout({"cols": [c / width for c in cols[:-1]], "rows": layout["rows"], "cells": cells[:-1]})


def adopt_leftovers(why: str = "load") -> None:
    for w in sublime.windows():
        adopt(w, why)


def redraw_all() -> None:
    for p in list(panels.values()):
        p.draw()


def watch_theme() -> None:
    prefs = sublime.load_settings("Preferences.sublime-settings")
    prefs.clear_on_change(WATCH_KEY)
    prefs.add_on_change(WATCH_KEY, lambda: sublime.set_timeout(redraw_all, 200))
    # Nothing is closed at startup: cmd+Q (acp_quit) keeps the tab out of the
    # saved session; a tab that came back anyway is picked up as a panel.
    windows = sublime.windows()
    life("package loaded: {} window(s), ACP tabs: {}".format(
        len(windows), sum(1 for w in windows for v in w.views() if is_chat(v))))
    adopt_leftovers()
    for delay in (500, 2000):       # windows still being restored
        sublime.set_timeout(adopt_leftovers, delay)


def unwatch_theme() -> None:
    sublime.load_settings("Preferences.sublime-settings").clear_on_change(WATCH_KEY)
    client.close_all()
    from .tools import server
    server.stop()
    for p in panels.values():
        p.gen += 1
    panels.clear()


# Commands -----------------------------------------------------------------

class acp_toggle_panel(sublime_plugin.WindowCommand):
    """ctrl+\\: the panel open, or closed when it is open."""

    def run(self) -> None:
        p = panels.get(self.window.id())
        if p and p.view.is_valid():
            close_panel(self.window)
        else:
            open_panel(self.window)


def editor_view(window: sublime.Window) -> Optional[sublime.View]:
    """The file in front that is not the chat: the active view, or with the
    chat focused the one shown in the first other group that has one."""
    view = window.active_view()
    if view and not is_chat(view):
        return view
    for g in range(window.num_groups()):
        v = window.active_view_in_group(g)
        if v and not is_chat(v):
            return v
    return None


def selection_items(window: sublime.Window, view: Optional[sublime.View]) -> List[Dict]:
    """Each selection of `view` as a context chip, or the whole file when
    nothing is selected."""
    if not view or is_chat(view):
        return []
    path = view.file_name() or ""
    folders = window.folders()
    rel = os.path.relpath(path, folders[0]) if path and folders and path.startswith(folders[0]) else path
    name = os.path.basename(path) if path else (view.name() or "untitled")
    items = []
    for r in view.sel():
        if r.empty():
            continue
        a = view.rowcol(r.begin())[0] + 1
        b = view.rowcol(r.end() - 1)[0] + 1
        lines = "L{}".format(a) if a == b else "L{}–{}".format(a, b)
        items.append({"label": "{} {}".format(name, lines), "path": rel, "lines": [a, b],
                      "text": view.substr(r)})
    if not items:
        items.append({"label": name, "path": rel})
    return items


def waiting(thread: Dict) -> bool:
    """Whether the thread's agent waits on a permission card."""
    return any(m["kind"] == "permission" and not m.get("state") and "rid" in m for m in thread["messages"])


def attention_text(window_id: int) -> str:
    """What the status bar says while threads of the window wait on the user."""
    st = states.get(window_id)
    names = [t["title"] for t in st["threads"] if waiting(t)] if st else []
    if not names:
        return ""
    return "ACP ⚠ {} needs you".format("“{}”".format(names[0]) if len(names) == 1 else "{} threads".format(len(names)))


def show_attention(window: Optional[sublime.Window], view: Optional[sublime.View] = None) -> None:
    """The status bar of `view` (or of the window's view in front, and its
    chat) says whether a thread waits on a permission: it shows whatever
    file is being looked at, with the panel closed or on another thread."""
    if not window:
        return
    text = attention_text(window.id())
    p = panels.get(window.id())
    for v in {x.id(): x for x in (view, window.active_view(), p.view if p else None) if x and x.is_valid()}.values():
        if text:
            v.set_status("acp_wait", text)
        else:
            v.erase_status("acp_wait")


def needs_you(window_id: int, thread: Dict) -> None:
    """A permission card arrived.  Looked at (the panel in front on that
    thread) it speaks for itself; otherwise the status bar says so at once,
    and keeps saying it until it is answered (show_attention)."""
    window = next((w for w in sublime.windows() if w.id() == window_id), None)
    if not window:
        return
    show_attention(window)
    p = panels.get(window_id)
    seen = p and p.view.is_valid() and p.mode == "chat" and p.thread is thread and window.active_view() == p.view
    if not seen:
        window.status_message("ACP: “{}” is waiting for your permission".format(thread["title"]))


def transcript(thread: Dict, agent: str) -> str:
    """The thread as Markdown text: what was said, the tools run and what
    they printed."""
    out = ["# " + thread["title"], ""]
    for m in thread["messages"]:
        kind = m["kind"]
        if kind in ("user", "agent"):
            out += ["## " + ("You" if kind == "user" else agent), "", m.get("text", "").rstrip(), ""]
        elif kind == "thought" and m.get("text", "").strip():
            out += ["> " + line for line in m["text"].strip().splitlines()] + [""]
        elif kind == "tool":
            out += ["- {} ({})".format(m.get("title") or "tool", m.get("status") or "")]
            if m.get("text", "").strip():
                out += ["", "```", m["text"].rstrip(), "```"]
            out.append("")
        elif kind == "plan":
            out += ["- [{}] {}".format("x" if e.get("status") == "completed" else " ", e.get("content", ""))
                    for e in m.get("entries") or []] + [""]
        elif kind == "permission":
            out += ["- permission: {} {} ({})".format(m.get("title", ""), m.get("command", ""), m.get("chosen") or m.get("state") or "waiting"), ""]
        elif kind == "notice":
            out += ["_{}_".format(m.get("text", "").strip()), ""]
    return "\n".join(out).rstrip() + "\n"


class acp_open_transcript(sublime_plugin.WindowCommand):
    """The current thread as text in a tab of its own, where it can be
    selected, searched and copied (the panel draws it as a picture)."""

    def run(self) -> None:
        p = panels.get(self.window.id())
        t = p.thread if p else None
        if not t:
            sublime.status_message("ACP: no thread open")
            return
        text = transcript(t, agent_name(t))
        self.window.focus_group(p.left_group())
        v = self.window.new_file()
        v.set_name(t["title"])
        v.set_scratch(True)
        v.assign_syntax("Packages/Markdown/Markdown.sublime-syntax")
        v.run_command("append", {"characters": text})
        v.set_read_only(True)


class acp_put(sublime_plugin.TextCommand):
    """A code block from the chat over each selection of this file."""

    def run(self, edit, text: str = "") -> None:
        for r in reversed(list(self.view.sel())):
            self.view.replace(edit, r, text)


class acp_erase(sublime_plugin.TextCommand):
    """Takes a stretch of the composer away (an accepted @selection)."""

    def run(self, edit, a: int = 0, b: int = 0) -> None:
        self.view.erase(edit, sublime.Region(a, b))


class acp_add_selection(sublime_plugin.WindowCommand):
    """ctrl+shift+\\: each selection of the file in front, or the whole file
    when nothing is selected, as a chip over the composer."""

    def run(self) -> None:
        items = selection_items(self.window, editor_view(self.window))
        if not items:
            return
        p = open_panel(self.window)
        p.add_context(items)
        sublime.status_message("ACP: added " + ", ".join(i["label"] for i in items))


class acp_toggle_threads(sublime_plugin.WindowCommand):
    """alt+t: the panel's thread list, or back to the chat."""

    def run(self) -> None:
        p = open_panel(self.window)
        if p.mode == "threads":
            p.show_chat()
        else:
            p.show_threads()


class acp_threads_key(sublime_plugin.TextCommand):
    """The thread list's keys: up, down, open, delete, back."""

    def run(self, edit, action: str) -> None:
        p = panels.get(self.view.window().id()) if self.view.window() else None
        if not p or p.mode not in ("threads", "mcp"):
            return
        if p.mode == "mcp":
            rows = p.mcp_rows()
            row = rows[p.sel] if rows and p.sel < len(rows) else None
            if action in ("up", "down"):
                p.move(-1 if action == "up" else 1)
            elif action == "open" and row:
                p.mcp_toggle(row["key"])
            elif action == "delete" and row and not row.get("builtin"):
                p.mcp_delete(row["key"])
            elif action == "back":
                p.show_threads()
            return
        if action == "up":
            p.move(-1)
        elif action == "down":
            p.move(1)
        elif action == "open":
            p.open_selected()
        elif action == "delete":
            p.delete_selected()
        elif action == "back":
            p.show_chat()


class acp_rename_thread(sublime_plugin.WindowCommand):
    """The chat header's name, clicked: a new name for the thread."""

    def run(self) -> None:
        p = open_panel(self.window, focus=False)
        t = p.thread

        def done(name: str) -> None:
            name = name.strip()
            if name:
                t["title"] = name
                t["renamed"] = True   # the first message no longer names it
                store.touch(t)
            p.draw()
            self.window.focus_view(p.view)
        v = self.window.show_input_panel("Thread name:", t["title"], done, None, lambda: self.window.focus_view(p.view))
        v.run_command("select_all")


class acp_new_thread(sublime_plugin.WindowCommand):
    """+ New: pick the agent for the new thread (dummy.PROVIDERS)."""

    def run(self, title: str = "") -> None:
        items = [sublime.QuickPanelItem(name, detail, "", (sublime.KIND_ID_NAVIGATION, name[0], "agent"))
                 for _, name, detail, _ in dummy.PROVIDERS]

        def done(i: int) -> None:
            if i < 0:
                return
            p = open_panel(self.window)
            p.new_thread(dummy.PROVIDERS[i][0], title)
        self.window.show_quick_panel(items, done, placeholder="New thread with…")


class acp_threads(sublime_plugin.WindowCommand):
    """The window's threads in a quick panel, a new one at the top."""

    def run(self, pick: str = "") -> None:
        st = state_for(self.window)
        if pick == "new":
            self._choose(0)
            return
        items = [sublime.QuickPanelItem("New thread", "pick an agent", "", sublime.KIND_AMBIGUOUS)]
        for i, t in enumerate(st["threads"]):
            n = len([m for m in t["messages"] if m["kind"] in ("user", "agent")])
            items.append(sublime.QuickPanelItem(
                t["title"], "{} · {} · {} messages".format(agent_name(t), t["model"], n),
                "current" if i == st["current"] else
                store.when_text(t.get("updated")) if "updated" in t else t.get("when", ""),
                (sublime.KIND_ID_NAVIGATION, "t", "thread")))
        self.window.show_quick_panel(items, self._choose, selected_index=st["current"] + 1,
                                     placeholder="Threads")

    def _choose(self, i: int) -> None:
        if i < 0:
            return
        st = state_for(self.window)
        p = panels.get(self.window.id())
        if p:
            p.save_draft()
            p.gen += 1
        if i == 0:
            self.window.run_command("acp_new_thread")
            return
        p = open_panel(self.window)
        p.show_chat(i - 1)


class acp_pick(sublime_plugin.WindowCommand):
    """The chips' pickers: the model or the mode, in a quick panel."""

    def run(self, what: str = "model") -> None:
        p0 = open_panel(self.window, focus=False)
        t = p0.thread
        # Only what the agent itself offers: the registry's placeholder ids
        # mean nothing to it. The demo threads have no agent and keep them.
        demo = sublime.load_settings("ACP.sublime-settings").get("demo_threads", False)
        if what == "model":
            choices = t.get("models") or (dummy.models_for(t.get("provider", "claude")) if demo else [])
        elif what == "effort":
            choices = t.get("efforts") or []
        else:
            choices = t.get("modes") or ([(k, k, d) for k, d in dummy.MODES] if demo else [])
        keys = [k for k, _, _ in choices]
        items = [sublime.QuickPanelItem(name, detail, "current" if k == t.get(what) else "")
                 for k, name, detail in choices]
        if not items:
            sublime.status_message("ACP: this agent offers no {} choice".format(what))
            return

        def done(i: int) -> None:
            if i < 0:
                return
            if what == "model":
                client.choose_model(self.window, t, keys[i])
            elif what == "effort":
                client.choose_effort(self.window, t, keys[i])
            else:
                client.choose_mode(self.window, t, keys[i])
            p = panels.get(self.window.id())
            if p:
                p.draw()
                self.window.focus_view(p.view)
        self.window.show_quick_panel(items, done, selected_index=keys.index(t.get(what)) if t.get(what) in keys else 0,
                                     placeholder={"model": "Model", "effort": "Effort"}.get(what, "Mode"))


class acp_browse_files(sublime_plugin.TextCommand):
    """"browse files…" in the @ completions: every file, in a quick panel."""

    def run(self, edit) -> None:
        window = self.view.window()
        if not window:
            return
        files = project_files(window)

        def done(i: int) -> None:
            if i >= 0:
                self.view.run_command("insert", {"characters": files[i]})
                p = panels.get(window.id())
                if p:
                    p.add_context([{"label": os.path.basename(files[i]), "path": files[i]}])
        window.show_quick_panel(files, done, placeholder="Add a file to the context")


class acp_send(sublime_plugin.TextCommand):
    def run(self, edit) -> None:
        p = panels.get(self.view.window().id()) if self.view.window() else None
        if p and p.view == self.view:
            p.send()


class acp_stop(sublime_plugin.TextCommand):
    def run(self, edit) -> None:
        p = panels.get(self.view.window().id()) if self.view.window() else None
        if p:
            p.stop()


def close_everything(why: str) -> None:
    """Before Sublime quits: every ACP tab closed (so none is saved with
    the session and drawn again at the next start), agents stopped."""
    life("{}: closing ACP tabs before the quit".format(why))
    for w in sublime.windows():
        try:
            close_acp_views(w)
        except Exception as e:
            life("{}: closing in a window failed: {!r}".format(why, e))
    client.close_all()


class acp_quit(sublime_plugin.ApplicationCommand):
    """cmd+Q while an ACP panel is open: close the panel, then quit.
    Sublime saves its windows before any close event reaches a package, so
    this is the only way the tab stays out of the saved session."""

    def run(self) -> None:
        close_everything("acp_quit")
        sublime.run_command("exit")


class acp_insert_at(sublime_plugin.TextCommand):
    def run(self, edit, point: int, text: str) -> None:
        self.view.insert(edit, point, text)


class acp_replace(sublime_plugin.TextCommand):
    def run(self, edit, text: str) -> None:
        self.view.replace(edit, sublime.Region(0, self.view.size()), text)


class acp_guard(sublime_plugin.TextCommand):
    """Line 1 back to empty when an edit reached it."""

    def run(self, edit) -> None:
        v = self.view
        top = top_of(v)
        for _ in range(top + 4):
            if v.size() >= top + 2 and v.substr(sublime.Region(0, top)) == "\n" * top:
                break
            head = v.substr(sublime.Region(0, top))
            v.insert(edit, len(head) - len(head.lstrip("\n")), "\n")
        for _ in range(3):
            if v.substr(sublime.Region(v.size() - 2, v.size())) == "\n\n":
                break
            v.insert(edit, v.size(), "\n")
        # Each composer line starts with PAD (a paste, a join, a new line).
        for line in reversed(composer_lines(v)):
            text = v.substr(line)
            have = len(text) - len(text.lstrip(" ")) if text.startswith(" ") else 0
            if have < len(PAD):
                v.insert(edit, line.begin(), PAD[have:])


def composer_lines(view: sublime.View) -> List[sublime.Region]:
    top = top_of(view)
    end = max(top, view.size() - 2)
    return view.lines(sublime.Region(top, end)) if end >= top else []


def needs_guard(view: sublime.View) -> bool:
    top = top_of(view)
    if (view.size() < top + 2 or view.substr(sublime.Region(0, top)) != "\n" * top
            or view.substr(sublime.Region(view.size() - 2, view.size())) != "\n\n"):
        return True
    return any(not view.substr(sublime.Region(l.begin(), l.begin() + len(PAD))) == PAD for l in composer_lines(view))


class acp_join(sublime_plugin.TextCommand):
    """Backspace at a line's padding joins it to the line above (the first
    line's padding stays); Delete at a line's end joins the next one."""

    def run(self, edit, forward: bool = False) -> None:
        v = self.view
        top = top_of(v)
        for r in reversed(list(v.sel())):
            if not r.empty():
                v.erase(edit, r)
                continue
            pt = r.begin()
            line = v.line(pt)
            if forward:
                if pt == line.end() and pt < v.size() - 2:
                    v.erase(edit, sublime.Region(pt, pt + 1 + len(PAD)))
                elif pt < v.size() - 2:
                    v.erase(edit, sublime.Region(pt, pt + 1))
            elif pt - line.begin() <= len(PAD):
                if line.begin() > top:
                    v.erase(edit, sublime.Region(line.begin() - 1, line.begin() + len(PAD)))
            else:
                v.erase(edit, sublime.Region(pt - 1, pt))


class acp_noop(sublime_plugin.TextCommand):
    def run(self, edit) -> None:
        pass


# MCP servers in the settings ---------------------------------------------------

def save_user_setting(key: str, value) -> None:
    """One key into the user's ACP.sublime-settings (Packages/User), the
    rest of that file kept.  Not sublime.save_settings: it writes every
    default into the user file, freezing them there."""
    import json
    path = os.path.join(sublime.packages_path(), "User", "ACP.sublime-settings")
    data: Dict = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                data = sublime.decode_value(fh.read()) or {}
        except Exception as e:
            sublime.error_message("ACP: could not read {}: {}\nNothing was changed.".format(path, e))
            return
    data[key] = value
    sublime.load_settings("ACP.sublime-settings").set(key, value)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(data, indent=4, ensure_ascii=False) + "\n")


class acp_mcp_edit(sublime_plugin.WindowCommand):
    """Open the MCP servers' file: at `name`, or with a new server."""

    def run(self, name: str = "") -> None:
        p = open_panel(self.window, focus=False)
        p.mcp_edit(name or None)


# Completions --------------------------------------------------------------

_files_cache: Dict[int, tuple] = {}
SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".idea"}


def project_files(window: sublime.Window, limit: int = 4000) -> List[str]:
    hit = _files_cache.get(window.id())
    if hit and time.time() - hit[0] < 30:
        return hit[1]
    out: List[str] = []
    for folder in window.folders()[:1]:
        for root, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if d not in SKIP and not d.startswith(".")]
            for f in files:
                out.append(os.path.relpath(os.path.join(root, f), folder))
                if len(out) >= limit:
                    break
            if len(out) >= limit:
                break
    _files_cache[window.id()] = (time.time(), out)
    return out


def file_completions(window: sublime.Window, prefix: str) -> sublime.CompletionList:
    items = []
    low = prefix.lower()
    for path in project_files(window):
        name = os.path.basename(path)
        if low and low not in path.lower():
            continue
        folder = os.path.dirname(path)
        items.append(sublime.CompletionItem(
            path if "/" in prefix else name, annotation=(folder.rsplit("/", 1)[-1] + "/") if folder else "",
            completion=path, kind=(sublime.KIND_ID_NAVIGATION, "f", "file")))
        if len(items) >= 200:
            break
    items.append(sublime.CompletionItem("selection", annotation="active view",
                                        completion="selection", kind=(sublime.KIND_ID_MARKUP, "s", "selection")))
    items.append(sublime.CompletionItem.command_completion(
        "browse files…", "acp_browse_files", annotation="panel", kind=(sublime.KIND_ID_AMBIGUOUS, "…", "")))
    return sublime.CompletionList(items, sublime.INHIBIT_WORD_COMPLETIONS | sublime.INHIBIT_EXPLICIT_COMPLETIONS)


def command_completions(thread: Optional[Dict] = None) -> sublime.CompletionList:
    """The agent's own commands (available_commands_update), and the
    panel's /model, /mode and /clear."""
    own = (thread or {}).get("commands") or []
    local = [("/model", "→ quick panel"), ("/mode", "→ quick panel"), ("/clear", "new thread")]
    items = [sublime.CompletionItem(cmd, annotation=detail[:60], completion=cmd,
                                    kind=(sublime.KIND_ID_FUNCTION, "/", "command"))
             for cmd, detail in own + [c for c in local if c[0] not in dict(own)]]
    return sublime.CompletionList(items, sublime.INHIBIT_WORD_COMPLETIONS | sublime.INHIBIT_EXPLICIT_COMPLETIONS)


# The listener -------------------------------------------------------------

class AcpListener(sublime_plugin.EventListener):
    def on_query_completions(self, view, prefix, locations):
        if not is_chat(view) or not view.window():
            return None
        loc = locations[0]
        start = loc - len(prefix)
        before = view.substr(sublime.Region(view.line(loc).begin(), start))
        if start > 0 and view.substr(start - 1) == "@":
            return file_completions(view.window(), prefix)
        if prefix.startswith("/") and not before.strip():
            p = panels.get(view.window().id())
            return command_completions(p.thread if p else None)
        return None

    def on_post_text_command(self, view, name, args):
        # An accepted @file becomes a chip as well.
        if not is_chat(view) or name not in ("commit_completion", "insert_best_completion", "auto_complete"):
            return
        p = panels.get(view.window().id()) if view.window() else None
        if not p:
            return
        pt = view.sel()[0].begin()
        word = view.substr(view.word(pt - 1)) if pt > 1 else ""
        if pt - len(word) - 1 >= top_of(view) and view.substr(pt - len(word) - 1) == "@" and word:
            if word == "selection":
                # The selection of the file in front, as ctrl+shift+\ adds it;
                # the word goes, the chip says what is attached.
                items = selection_items(view.window(), editor_view(view.window()))
                if items:
                    view.run_command("acp_erase", {"a": pt - len(word) - 1, "b": pt})
                    p.add_context(items)
                else:
                    sublime.status_message("ACP: no file in front to take a selection from")
                return
            files = project_files(view.window())
            if word in files:
                p.add_context([{"label": os.path.basename(word), "path": word}])

    def on_text_command(self, view, name, args):
        if not is_chat(view) or view.settings().get("acp.threads"):
            return None
        back = name == "left_delete" or (name == "delete_word" and not (args or {}).get("forward", True))
        fwd = name == "right_delete" or (name == "delete_word" and (args or {}).get("forward", True))
        # At a line's padding (going back) or a line's end (going forward)
        # the edit would eat a newline or the padding: join the lines instead.
        if back and any(r.empty() and r.begin() - view.line(r.begin()).begin() <= len(PAD) for r in view.sel()):
            return ("acp_join", {})
        if fwd and any(r.empty() and r.end() == view.line(r.end()).end() for r in view.sel()):
            return ("acp_join", {"forward": True})
        return None

    def on_selection_modified(self, view):
        if not is_chat(view) or not fuse.ok(view, "on_selection_modified"):
            return
        sel = view.sel()
        if view.settings().get("acp.threads"):
            # A list has nothing to type into: no cursor, even after a click.
            if len(sel):
                sel.clear()
            return
        top = top_of(view)
        last = max(top, view.size() - 2)
        if view.size() < top + 2:
            return

        def clamp(pt: int) -> int:
            pt = min(last, max(top, pt))
            # Never inside a line's padding.
            begin = view.line(pt).begin()
            return max(pt, min(begin + len(PAD), view.line(pt).end()))
        regions = [sublime.Region(clamp(r.a), clamp(r.b)) for r in sel]
        if [(r.a, r.b) for r in regions] != [(r.a, r.b) for r in sel]:
            sel.clear()
            sel.add_all(regions)

    def on_modified(self, view):
        if not is_chat(view) or not fuse.ok(view, "on_modified"):
            return
        if view.settings().get("acp.threads"):
            # A list's buffer stays one empty line.
            if view.substr(sublime.Region(0, view.size())) != "\n":
                view.run_command("acp_replace", {"text": "\n"})
                view.sel().clear()
            return
        # Typing changes nothing drawn: the hints phantom is anchored at the
        # box's foot and moves with the text by itself.  Only a repair (a
        # guard line or padding put back) places it again.
        p = panels.get(view.window().id()) if view.window() else None
        if needs_guard(view):
            view.run_command("acp_guard")
            if p and p.view == view:
                p.place_hint()


    def on_pre_close_project(self, window):
        life("on_pre_close_project: window {}".format(window.id()))
        # Quick Switch Project: the panel belongs to the project being left.
        # Closed now, it is not saved with that workspace either.
        close_acp_views(window)

    def on_load_project(self, window):
        sublime.set_timeout(lambda: adopt(window, "on_load_project"), 300)

    def on_pre_close_window(self, window):
        life("on_pre_close_window: window {}".format(window.id()))
        close_acp_views(window)

    def on_exit(self):
        """Quitting Sublime: it does not unload the package, so this is the
        one chance to stop the agents (else they keep running) and the tools
        server, and to close the ACP tabs (kept out of the saved session if
        Sublime saves after this; the startup close covers it if not)."""
        try:
            windows = sublime.windows()
            life("on_exit: {} window(s), ACP tabs: {}".format(
                len(windows), sum(1 for w in windows for v in w.views() if is_chat(v))))
        except Exception as e:
            windows = []
            life("on_exit: windows not readable: {!r}".format(e))
        for w in windows:
            try:
                close_acp_views(w)
            except Exception as e:
                life("on_exit: closing in a window failed: {!r}".format(e))
        try:
            client.close_all()
            from .tools import server
            server.stop()
            life("on_exit: agents and tools server stopped")
        except Exception as e:
            life("on_exit: stopping failed: {!r}".format(e))

    def on_init(self, views):
        """The views open as the package loads (a restored session's
        included): an ACP tab among them is an orphan."""
        chats = [v for v in views if is_chat(v)]
        life("on_init: {} view(s), ACP tabs: {}".format(len(views), len(chats)))
        for v in chats:
            adopt_later(v, "on_init")

    def on_load(self, view):
        if is_orphan(view):
            adopt_later(view, "on_load")

    def on_post_save(self, view):
        """The MCP servers' file saved: the MCP page shows it at once."""
        if view.file_name() and os.path.realpath(view.file_name()) == os.path.realpath(mcpfile.path()):
            for p in list(panels.values()):
                if p.mode == "mcp":
                    p.draw()

    def on_window_command(self, window, name, args):
        # The menu's Quit (and anything else running "exit"), if Sublime
        # sends it through here.
        if name == "exit":
            close_everything("exit command")
        return None

    def on_query_context(self, view, key, operator, operand, match_all):
        """acp.panel_open: this window has the ACP panel open (for a key such
        as super+shift+k that goes to the panel when it is there).
        acp.any_open: some window has one (for cmd+Q)."""
        if key not in ("acp.panel_open", "acp.any_open"):
            return None
        if key == "acp.any_open":
            value = any(is_chat(v) for w in sublime.windows() for v in w.views())
        else:
            w = view.window()
            p = panels.get(w.id()) if w else None
            value = bool(p and p.view.is_valid())
        want = True if operand is None else bool(operand)
        return value == want if operator in (sublime.OP_EQUAL, None) else value != want

    def on_activated(self, view):
        if is_orphan(view):
            adopt_later(view, "on_activated")
            return
        show_attention(view.window(), view)
        # A project's own scheme, or the system's light/dark switch, has no
        # event: look again when the panel comes to the front.
        if is_chat(view) and view.window():
            p = panels.get(view.window().id())
            if p and p._key() != p.drawn:
                p.draw()

    def on_pre_close(self, view):
        if not is_chat(view) or view.settings().get("acp.closing"):
            return
        window = view.window()
        if not window:
            return
        p = panels.pop(window.id(), None)
        if p:
            p.save_draft()
            p.gen += 1
        sublime.set_timeout(lambda: restore_layout(window), 50)


__all__ = [
    "acp_toggle_panel", "acp_add_selection", "acp_erase", "acp_put", "acp_open_transcript", "acp_threads", "acp_rename_thread", "acp_toggle_threads", "acp_threads_key", "acp_new_thread", "acp_pick", "acp_browse_files",
    "acp_mcp_edit", "acp_insert_at", "acp_quit",
    "acp_send", "acp_stop", "acp_replace", "acp_guard", "acp_join", "acp_noop", "AcpListener",
]
