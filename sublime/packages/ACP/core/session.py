"""
Between the agents and the panel: starts sessions for threads, turns what
the agent streams (session/update) into the thread's messages, and answers
what the agent asks of the editor (permissions, reading and writing files).

A thread (a dict in chat.states) gets these keys once it has a session:
    session_id, conn ("connecting", "ready", "busy", "failed"),
    models [(id, name, detail)], model, model_via ("set_model" or a config id),
    modes [(id, name, detail)], mode, commands [(name, detail)]
"""
from __future__ import annotations
import difflib
import os
from typing import Any, Dict, List, Optional

import sublime

from . import acp, dummy, store, tools

STATUS_GLYPH = {"pending": "·", "in_progress": "…", "completed": "✓", "failed": "✕"}


def file_uri(path: str) -> str:
    return "file://" + path


class Client:
    def __init__(self) -> None:
        self.agents: Dict[str, Any] = {}
        self.sessions: Dict[str, tuple] = {}   # session id -> (window id, thread)
        self.draw_queued: Dict[int, bool] = {}

    # Agents

    def agent(self, key: str):
        a = self.agents.get(key)
        if a is None:
            if key == "local":
                a = acp.LocalAgent(self)
            else:
                name = dummy.provider(key)[1]
                a = acp.Agent(key, name, acp.command_for(key), self)
            self.agents[key] = a
        return a

    def close_all(self) -> None:
        for a in self.agents.values():
            a.close()
        self.agents.clear()
        self.sessions.clear()

    # Drawing, batched: an agent streams many small updates

    def redraw(self, window_id: int, scroll: bool = True) -> None:
        if self.draw_queued.get(window_id):
            return
        self.draw_queued[window_id] = True

        def go() -> None:
            self.draw_queued[window_id] = False
            from .chat import panels
            p = panels.get(window_id)
            if p and p.view.is_valid():
                p.draw(scroll=scroll and p.mode == "chat")
            else:
                # no panel to draw: the status bar still says who waits
                from .chat import show_attention
                show_attention(next((w for w in sublime.windows() if w.id() == window_id), None))
        sublime.set_timeout(go, 40)

    # Sessions

    def start(self, window: sublime.Window, thread: Dict, then=None) -> None:
        """A session for `thread` (once): the agent started and initialized
        first.  `then()` runs when the session is ready."""
        if thread.get("session_id"):
            if then:
                then()
            return
        waiting = thread.setdefault("_waiting", [])
        if then:
            waiting.append(then)
        if thread.get("conn") == "connecting":
            return
        thread["conn"] = "connecting"
        wid = window.id()
        cwd = cwd_for(window)
        agent = self.agent(thread.get("provider", "claude"))
        self.redraw(wid)

        def started(err: Optional[str]) -> None:
            if err:
                self._fail(wid, thread, err)
                return
            servers, skipped = mcp_servers(window, agent)
            if skipped:
                note(thread, "{} cannot use HTTP/SSE MCP servers; left out: {}".format(agent.name, ", ".join(skipped)), "warn")
            resume = thread.get("resume_id")
            if resume and hasattr(agent, "caps") and agent.caps().get("loadSession"):
                # A thread from disk: the agent's own session again, history
                # and all.  It replays that history as session/update; the
                # thread already shows it, so the replay is skipped.
                thread["_replaying"] = True
                self.sessions[resume] = (wid, thread)
                agent.load_session(resume, cwd, servers, lambda r, e: self._loaded(wid, thread, agent, resume, cwd, servers, r, e))
                return
            if resume:
                thread["resume_id"] = None
                if any(m["kind"] == "user" for m in thread["messages"]):
                    note(thread, "{} can't resume its earlier session: this is a new one, without the messages above.".format(agent.name), "muted")
            agent.new_session(cwd, servers, lambda r, e: self._session(wid, thread, agent, r, e))
        agent.ensure(cwd, started)

    def _session(self, wid: int, thread: Dict, agent, result, err) -> None:
        if err:
            if getattr(err, "code", None) == -32000 and agent.auth_methods():
                thread["conn"] = "failed"
                note(thread, "{} needs you to sign in.".format(agent.name), "warn",
                     actions=[("auth:" + m.get("id", ""), m.get("name") or m.get("id", "Sign in"))
                              for m in agent.auth_methods()])
                self.redraw(wid)
                return
            self._fail(wid, thread, "session/new failed: {}".format(err))
            return
        result = result or {}
        sid = result.get("sessionId")
        thread["session_id"] = sid
        thread["conn"] = "ready"
        self.sessions[sid] = (wid, thread)
        read_modes_models(thread, result)
        if getattr(agent, "key", "") == "local" and hasattr(agent, "histories"):
            # Local keeps the conversation itself: give it the thread's.
            agent.histories[sid] = [{"role": "user" if m["kind"] == "user" else "assistant", "content": m["text"]}
                                    for m in thread["messages"] if m["kind"] in ("user", "agent") and m.get("text")]
        store.save(thread)
        waiting, thread["_waiting"] = thread.get("_waiting", []), []
        for fn in waiting:
            fn()
        self.redraw(wid)

    def _loaded(self, wid: int, thread: Dict, agent, sid: str, cwd: str, servers, result, err) -> None:
        thread["_replaying"] = False
        if err:
            # The agent no longer has it: a new session instead.
            self.sessions.pop(sid, None)
            thread["resume_id"] = None
            note(thread, "{} couldn't resume its earlier session ({}): this is a new one.".format(agent.name, err), "muted")
            agent.new_session(cwd, servers, lambda r, e: self._session(wid, thread, agent, r, e))
            return
        result = dict(result or {})
        result["sessionId"] = sid
        thread["resume_id"] = None
        self._session(wid, thread, agent, result, None)

    def _fail(self, wid: int, thread: Dict, text: str) -> None:
        thread["conn"] = "failed"
        thread["_waiting"] = []
        note(thread, text, "error")
        self.redraw(wid)

    def authenticate(self, window: sublime.Window, thread: Dict, method_id: str) -> None:
        agent = self.agent(thread.get("provider", "claude"))
        wid = window.id()

        def done(result, err) -> None:
            if err:
                self._fail(wid, thread, "sign-in failed: {}".format(err))
                return
            thread["conn"] = None
            self.start(window, thread)
        agent.authenticate(method_id, done)

    # A turn

    def send(self, window: sublime.Window, thread: Dict, text: str, context: List[Dict]) -> None:
        wid = window.id()
        agent = self.agent(thread.get("provider", "claude"))

        def go() -> None:
            # Built once the agent is initialized: its capabilities decide
            # whether a selection goes as an embedded resource or as text.
            blocks = prompt_blocks(window, agent, text, context)
            thread["conn"] = "busy"
            self.redraw(wid)
            agent.prompt(thread["session_id"], blocks, lambda r, e: self._turn_done(wid, thread, r, e))
        if thread.get("conn") == "failed":
            thread["conn"] = None
        self.start(window, thread, go)

    def _turn_done(self, wid: int, thread: Dict, result, err) -> None:
        end_streaming(thread)
        thread["conn"] = "ready" if thread.get("session_id") else "failed"
        thread["turn"] = thread.get("turn", 0) + 1
        if err:
            note(thread, "The turn failed: {}".format(err), "error")
        else:
            reason = (result or {}).get("stopReason", "end_turn")
            if reason == "cancelled":
                note(thread, "Stopped.", "muted")
            elif reason != "end_turn":
                note(thread, {"max_tokens": "Stopped: the reply hit the token limit.",
                              "max_turn_requests": "Stopped: too many requests in one turn.",
                              "refusal": "The agent refused."}.get(reason, "Stopped: " + reason), "warn")
        for m in thread["messages"]:
            if m["kind"] == "permission" and not m.get("state"):
                m["state"] = "expired"
        store.touch(thread)
        self.redraw(wid)

    def cancel(self, thread: Dict) -> None:
        sid = thread.get("session_id")
        if not sid:
            return
        agent = self.agent(thread.get("provider", "claude"))
        # Pending permission requests are answered "cancelled" first.
        for m in thread["messages"]:
            if m["kind"] == "permission" and not m.get("state") and m.get("rid") is not None:
                agent.respond(m["rid"], {"outcome": {"outcome": "cancelled"}})
                m["state"] = "cancelled"
        agent.cancel(sid)

    def answer_permission(self, thread: Dict, index: int, option_id: str) -> None:
        m = thread["messages"][index]
        if m.get("state"):
            return
        agent = self.agent(thread.get("provider", "claude"))
        agent.respond(m["rid"], {"outcome": {"outcome": "selected", "optionId": option_id}})
        chosen = next((o for o in m.get("options", []) if o.get("optionId") == option_id), {})
        m["state"] = chosen.get("kind") or "selected"
        m["chosen"] = chosen.get("name") or option_id
        store.save(thread)

    def choose_model(self, window: sublime.Window, thread: Dict, model_id: str) -> None:
        agent = self.agent(thread.get("provider", "claude"))
        sid = thread.get("session_id")
        thread["model"] = model_id
        store.save(thread)
        if not sid or not offered(thread, "models", model_id):
            return
        via = thread.get("model_via", "set_model")
        if via == "set_model":
            agent.set_model(sid, model_id, lambda r, e: e and note(thread, "Could not switch the model: {}".format(e), "error"))
        else:
            self._set_option(window, thread, via, model_id, "model")

    def choose_mode(self, window: sublime.Window, thread: Dict, mode_id: str) -> None:
        agent = self.agent(thread.get("provider", "claude"))
        thread["mode"] = mode_id
        store.save(thread)
        if not thread.get("session_id") or not offered(thread, "modes", mode_id):
            return
        if thread.get("mode_via"):
            self._set_option(window, thread, thread["mode_via"], mode_id, "mode")
        else:
            agent.set_mode(thread["session_id"], mode_id,
                           lambda r, e: e and note(thread, "Could not switch the mode: {}".format(e), "error"))

    def choose_effort(self, window: sublime.Window, thread: Dict, value: str) -> None:
        """The effort chip: the agent's thought_level option."""
        thread["effort"] = value
        store.save(thread)
        if thread.get("session_id") and thread.get("effort_via"):
            self._set_option(window, thread, thread["effort_via"], value, "effort")

    def _set_option(self, window: sublime.Window, thread: Dict, config_id: str, value: str, what: str) -> None:
        """session/set_config_option.  The reply is every option with its
        current value (one change can change others, as a model's efforts),
        so the chips are read again from it."""
        agent = self.agent(thread.get("provider", "claude"))
        wid = window.id()

        def done(result, err) -> None:
            if err:
                note(thread, "Could not switch the {}: {}".format(what, err), "error")
            elif result and result.get("configOptions"):
                read_modes_models(thread, result)
                store.save(thread)
            self.redraw(wid, scroll=False)
        agent.set_config_option(thread["session_id"], config_id, value, done)

    # From the agent

    def session_update(self, agent, sid: str, update: Dict) -> None:
        hit = self.sessions.get(sid)
        if not hit:
            return
        wid, thread = hit
        if thread.get("_replaying"):
            return
        apply_update(thread, update)
        store.save_later(thread)
        self.redraw(wid)

    def agent_request(self, agent, rid: Any, method: str, params: Dict) -> None:
        try:
            if method == "session/request_permission":
                hit = self.sessions.get(params.get("sessionId"))
                if not hit:
                    agent.respond(rid, {"outcome": {"outcome": "cancelled"}})
                    return
                wid, thread = hit
                end_streaming(thread)
                tc = params.get("toolCall") or {}
                raw = tc.get("rawInput") or {}
                detail = raw.get("command") or raw.get("file_path") or raw.get("path") or ""
                if not detail and tc.get("locations"):
                    detail = tc["locations"][0].get("path", "")
                known = next((m for m in thread["messages"] if m.get("id") == tc.get("toolCallId")), None)
                title = tc.get("title") or (known or {}).get("title") or "use a tool"
                thread["messages"].append({"kind": "permission", "rid": rid, "title": title,
                                           "command": str(detail), "options": params.get("options") or [],
                                           "state": None})
                self.redraw(wid)
                from . import chat
                chat.needs_you(wid, thread)
            elif method == "fs/read_text_file":
                path = allowed_path(self.window_of(params.get("sessionId")), params.get("path", ""), False)
                agent.respond(rid, {"content": read_text(path, params.get("line"), params.get("limit"))})
            elif method == "fs/write_text_file":
                path = allowed_path(self.window_of(params.get("sessionId")), params.get("path", ""), True)
                write_text(path, params.get("content", ""))
                agent.respond(rid, {})
            else:
                agent.respond(rid, error={"code": -32601, "message": "method not found: " + method})
        except FileNotFoundError as e:
            agent.respond(rid, error={"code": -32002, "message": str(e)})
        except PermissionError as e:
            agent.respond(rid, error={"code": -32000, "message": str(e)})
        except Exception as e:
            agent.respond(rid, error={"code": -32603, "message": str(e)})

    def window_of(self, sid: Optional[str]) -> Optional[sublime.Window]:
        """The window whose thread holds the session `sid`."""
        hit = self.sessions.get(sid)
        return next((w for w in sublime.windows() if hit and w.id() == hit[0]), None)

    def agent_exited(self, agent, stderr_tail: str) -> None:
        for sid, (wid, thread) in list(self.sessions.items()):
            if thread.get("provider", "claude") != agent.key:
                continue
            del self.sessions[sid]
            thread["session_id"] = None
            if thread.get("conn") in ("busy", "ready"):
                end_streaming(thread)
                note(thread, "{} stopped. The next message starts a new session.".format(agent.name)
                     + ("\n" + stderr_tail if stderr_tail else ""), "error")
            thread["conn"] = None
            self.redraw(wid)


client = Client()


# Turning updates into messages ----------------------------------------------

def note(thread: Dict, text: str, tone: str = "muted", actions=None) -> None:
    thread["messages"].append({"kind": "notice", "text": text, "tone": tone, "actions": actions or []})


def end_streaming(thread: Dict) -> None:
    for m in thread["messages"]:
        if m.get("streaming"):
            m["streaming"] = False


def content_text(c: Any) -> str:
    if isinstance(c, dict):
        if c.get("type") == "text":
            return c.get("text", "")
        if c.get("type") == "resource_link":
            return c.get("uri", "")
        if c.get("type") == "resource":
            return (c.get("resource") or {}).get("text", "")
    return ""


def append_chunk(thread: Dict, kind: str, text: str) -> None:
    msgs = thread["messages"]
    if msgs and msgs[-1]["kind"] == kind and msgs[-1].get("streaming"):
        msgs[-1]["text"] += text
    else:
        end_streaming(thread)
        msgs.append({"kind": kind, "text": text, "streaming": True})


def tool_fields(msg: Dict, u: Dict) -> None:
    for key in ("title", "status"):
        if u.get(key) is not None:
            msg[key] = u[key]
    if u.get("kind") is not None:
        msg["tool_kind"] = u["kind"]
    if u.get("locations"):
        msg["path"] = u["locations"][0].get("path", "")
    if u.get("rawInput") is not None:
        msg["raw"] = u["rawInput"]
    if u.get("content") is not None:
        diffs, texts = [], []
        for c in u["content"]:
            if c.get("type") == "diff":
                diffs.append((c.get("path", ""), c.get("oldText") or "", c.get("newText") or ""))
            elif c.get("type") == "content":
                texts.append(content_text(c.get("content")))
        msg["diffs"] = diffs
        msg["text"] = "\n".join(t for t in texts if t)
        if diffs and "_shown" not in msg:
            msg["open"], msg["_shown"] = True, True   # an edit shows its lines
    if u.get("status") == "failed" and "_failed_shown" not in msg:
        msg["open"], msg["_failed_shown"] = True, True   # a failure shows its error


def apply_update(thread: Dict, u: Dict) -> None:
    kind = u.get("sessionUpdate")
    msgs = thread["messages"]
    if kind == "agent_message_chunk":
        append_chunk(thread, "agent", content_text(u.get("content")))
    elif kind == "agent_thought_chunk":
        append_chunk(thread, "thought", content_text(u.get("content")))
    elif kind == "user_message_chunk":
        append_chunk(thread, "user", content_text(u.get("content")))
    elif kind == "tool_call":
        end_streaming(thread)
        msg = {"kind": "tool", "id": u.get("toolCallId"), "title": "", "status": "pending", "open": False}
        tool_fields(msg, u)
        msgs.append(msg)
    elif kind == "tool_call_update":
        msg = next((m for m in reversed(msgs) if m.get("id") == u.get("toolCallId")), None)
        if msg is None:
            msg = {"kind": "tool", "id": u.get("toolCallId"), "title": "", "status": "pending", "open": False}
            msgs.append(msg)
        tool_fields(msg, u)
    elif kind == "plan":
        end_streaming(thread)
        entries = u.get("entries") or []
        last = next((m for m in reversed(msgs) if m["kind"] in ("plan", "user")), None)
        if last and last["kind"] == "plan":
            last["entries"] = entries
        else:
            msgs.append({"kind": "plan", "entries": entries})
    elif kind == "available_commands_update":
        thread["commands"] = [("/" + c.get("name", ""), c.get("description", ""))
                              for c in u.get("availableCommands") or []]
    elif kind == "usage_update":
        # How full the context is, and what the session has cost so far.
        used, size = u.get("used"), u.get("size")
        if isinstance(used, (int, float)) and isinstance(size, (int, float)) and size > 0:
            thread["ctx_used"], thread["ctx_size"] = int(used), int(size)
            thread["ctx_pct"] = max(1, int(round(100.0 * used / size))) if used else 0
        cost = u.get("cost")
        if isinstance(cost, dict) and isinstance(cost.get("amount"), (int, float)):
            thread["cost"] = (float(cost["amount"]), cost.get("currency") or "USD")
    elif kind == "session_info_update":
        # The agent's own name for the thread, unless the user gave it one.
        title = (u.get("title") or "").strip()
        if title and not thread.get("renamed"):
            thread["title"] = title
    elif kind == "current_mode_update":
        thread["mode"] = u.get("currentModeId") or thread.get("mode")
    elif kind == "config_option_update":
        read_modes_models(thread, {"configOptions": u.get("configOptions") or []})


EFFORT_IDS = ("effort", "reasoning_effort", "reasoning", "thought_level", "thinking", "thinking_level")


def _choices(opt: Dict) -> List[tuple]:
    """A select option's choices as (value, name, description), groups
    flattened (ACP lets an agent group them)."""
    out = []
    for c in opt.get("options") or []:
        if not isinstance(c, dict):
            continue
        if "group" in c and isinstance(c.get("options"), list):
            out += [(x.get("value"), x.get("name") or x.get("value"), x.get("description") or "")
                    for x in c["options"] if isinstance(x, dict)]
        else:
            out.append((c.get("value"), c.get("name") or c.get("value"), c.get("description") or ""))
    return out


def offered(thread: Dict, what: str, key: str) -> bool:
    """Whether the agent itself listed `key` among its models or modes: an id
    it never offered (a placeholder of the registry) is not sent to it."""
    return any(k == key for k, _, _ in thread.get(what) or [])


def read_modes_models(thread: Dict, result: Dict) -> None:
    """Modes, models and effort from session/new, session/load, a config
    update or a set_config_option reply.

    `modes` (deprecated) and `models` (some agents) first; then
    `configOptions`, which win when present: an option of category "model",
    "mode" or "thought_level" (reasoning effort; or a known id such as
    "effort") fills that chip, with the option's id kept to set it."""
    modes = result.get("modes")
    if modes:
        thread["modes"] = [(m.get("id"), m.get("name") or m.get("id"), m.get("description") or "")
                           for m in modes.get("availableModes") or []]
        thread["mode"] = modes.get("currentModeId") or thread.get("mode")
    models = result.get("models")
    if models:
        thread["models"] = [(m.get("modelId"), m.get("name") or m.get("modelId"), m.get("description") or "")
                            for m in models.get("availableModels") or []]
        thread["model"] = models.get("currentModelId") or thread.get("model")
        thread["model_via"] = "set_model"
    for opt in result.get("configOptions") or []:
        if not isinstance(opt, dict) or opt.get("type", "select") != "select":
            continue
        oid = str(opt.get("id", ""))
        cat = str(opt.get("category") or "").lower()
        current = opt.get("currentValue")
        if cat == "model" or (not cat and oid.lower() == "model"):
            thread["models"], thread["model"], thread["model_via"] = _choices(opt), current, oid
        elif cat == "thought_level" or (not cat and oid.lower() in EFFORT_IDS):
            thread["efforts"], thread["effort"], thread["effort_via"] = _choices(opt), current, oid
            thread["effort_label"] = opt.get("name") or "effort"
        elif cat == "mode" or (not cat and oid.lower() == "mode"):
            thread["modes"], thread["mode"], thread["mode_via"] = _choices(opt), current, oid


def diff_lines(old: str, new: str, limit: int = 14) -> List[tuple]:
    """(sign, line number, text) for a tool's diff card: the changed lines
    with a line of context, at most `limit`."""
    out = []
    a, b = old.splitlines(), new.splitlines()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
        if tag == "equal":
            continue
        if i1 > 0 and (not out or out[-1][1] != str(i1)):
            out.append((" ", str(i1), a[i1 - 1]))
        for k in range(i1, i2):
            out.append(("-", str(k + 1), a[k]))
        for k in range(j1, j2):
            out.append(("+", str(k + 1), b[k]))
        if len(out) >= limit:
            break
    return out[:limit]


# The prompt -------------------------------------------------------------------

def prompt_blocks(window: sublime.Window, agent, text: str, context: List[Dict]) -> List[Dict]:
    blocks: List[Dict] = [{"type": "text", "text": text}]
    folders = window.folders()
    for item in context:
        path = item.get("path", "")
        if path and not os.path.isabs(path) and folders:
            path = os.path.join(folders[0], path)
        if item.get("text") is not None:
            a, b = (item.get("lines") or [0, 0])
            if agent.embedded_context():
                blocks.append({"type": "resource", "resource": {
                    "uri": file_uri(path) + ("#L{}-L{}".format(a, b) if a else ""),
                    "text": item["text"], "mimeType": "text/plain"}})
            else:
                blocks.append({"type": "text", "text": "{} lines {}-{}:\n```\n{}\n```".format(path, a, b, item["text"])})
        elif path:
            blocks.append({"type": "resource_link", "uri": file_uri(path), "name": os.path.basename(path)})
    return blocks


def cwd_for(window: sublime.Window) -> str:
    folders = window.folders()
    if folders:
        return folders[0]
    v = window.active_view()
    if v and v.file_name():
        return os.path.dirname(v.file_name())
    return os.path.expanduser("~")


def mcp_servers(window: sublime.Window, agent) -> tuple:
    """The MCP servers a new session gets: Sublime's own tools (unless
    "sublime_tools" is off), then the user's, from ACP-mcp.json
    (core/mcpfile.py) and the project's settings "acp_mcp_servers".

    An entry is {"name", "command", "args", "env": {...}} (stdio), or
    {"name", "type": "http" | "sse", "url", "headers": {...}}.  ACP wants
    env and headers as [{name, value}].  HTTP and SSE go only to agents
    that say they support them.  Returns (servers, names left out)."""
    conf = acp.settings()
    out: List[Dict] = []
    skipped: List[str] = []
    if getattr(agent, "key", "") != "local" and conf.get("sublime_tools", True):
        out.append(tools.stdio_entry(conf.get("python") or "python3"))
    project = ((window.project_data() or {}).get("settings") or {}).get("acp_mcp_servers") or []
    mcp_caps = (agent.caps().get("mcpCapabilities") or {}) if hasattr(agent, "caps") else {}
    from . import mcpfile
    for entry in mcpfile.entries() + list(project):
        if not isinstance(entry, dict) or entry.get("enabled") is False:
            continue
        name = entry.get("name") or entry.get("command") or entry.get("url") or "mcp"
        kind = entry.get("type", "stdio")
        if kind in ("http", "sse"):
            if not mcp_caps.get(kind):
                skipped.append(name)
                continue
            out.append({"type": kind, "name": name, "url": entry.get("url", ""),
                        "headers": [{"name": k, "value": str(v)} for k, v in (entry.get("headers") or {}).items()]})
        else:
            out.append({"name": name, "command": entry.get("command", ""), "args": list(entry.get("args") or []),
                        "env": [{"name": k, "value": str(v)} for k, v in (entry.get("env") or {}).items()]})
    if getattr(agent, "key", "") == "local":
        return [], []
    return out, skipped


# What an agent may reach through the client ----------------------------------

def inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:      # another drive
        return False


def allowed_path(window: Optional[sublime.Window], path: str, write: bool) -> str:
    """`path` when the agent may read (or `write`) it through the editor,
    else a PermissionError that says why, which goes back to the agent.

    The project is the limit: the window's folders (or, with none, the
    folder the session runs in).  A file the user has open in the window may
    be read wherever it is.  Symlinks and .. are resolved first, so neither
    leads out.  "fs_outside_project": true in the settings lifts the limit."""
    if not path or not os.path.isabs(path):
        raise PermissionError("the path must be absolute: {!r}".format(path))
    real = os.path.realpath(path)
    if acp.settings().get("fs_outside_project", False):
        return real
    if window is None:
        raise PermissionError("no window for this session")
    roots = [os.path.realpath(f) for f in window.folders()] or [os.path.realpath(cwd_for(window))]
    if any(inside(real, root) for root in roots):
        return real
    if not write and window.find_open_file(path):
        return real
    raise PermissionError("{} is outside the project ({}); set \"fs_outside_project\": true in ACP.sublime-settings "
                          "to let agents {} files anywhere".format(path, ", ".join(roots), "write" if write else "read"))


# The client's file system: open buffers win over the disk ---------------------

def view_for(path: str) -> Optional[sublime.View]:
    for w in sublime.windows():
        v = w.find_open_file(path)
        if v:
            return v
    return None


def read_text(path: str, line: Optional[int] = None, limit: Optional[int] = None) -> str:
    v = view_for(path)
    if v:
        text = v.substr(sublime.Region(0, v.size()))
    else:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    if line or limit:
        lines = text.split("\n")
        start = max(0, (line or 1) - 1)
        end = start + limit if limit else len(lines)
        text = "\n".join(lines[start:end])
    return text


def write_text(path: str, content: str) -> None:
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    v = view_for(path)
    if v and not v.is_dirty():
        sublime.set_timeout(lambda: v.is_valid() and v.run_command("revert"), 50)
