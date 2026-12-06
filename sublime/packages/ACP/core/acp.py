"""
The Agent Client Protocol, client side: one process per agent, JSON-RPC 2.0
as one JSON object a line over its stdin and stdout.

    Connection   the process and the JSON-RPC plumbing (ids, replies,
                 requests and notifications from the agent)
    Agent        one ACP agent (Claude, Codex, Copilot, OpenCode, Antigravity,
                 Grok, Gemini CLI, Cursor, Kimi, Augment, Kiro, Mistral Vibe,
                 OpenHands, Junie):
                 initialize once, then sessions, prompts, cancel, modes
    LocalAgent   the "Local" provider: no ACP agent exists for a plain
                 OpenAI-compatible server, so this speaks its HTTP API and
                 reports back in the same session/update shapes

Everything the agent sends is handed to the main thread (sublime.set_timeout)
before any view is touched.  Traffic is logged to ACP.log in Sublime's cache
folder when the setting "log" is on.
"""
from __future__ import annotations
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from typing import Any, Callable, Dict, List, Optional

import sublime

PROTOCOL_VERSION = 1
CLIENT_INFO = {"name": "sublime-acp", "title": "Sublime Text ACP", "version": "0.1.0"}


def settings() -> sublime.Settings:
    return sublime.load_settings("ACP.sublime-settings")


SECRET_KEYS = re.compile(r"(env|headers?|authorization|api[_-]?key|token|secret|password|cookie)$", re.I)
LOG_TEXT = 200      # a longer string is cut in the log: a file, a reply, a diff


def redacted(value: Any, key: str = "") -> Any:
    """`value` as it may be written to the log: what is under a key that
    holds credentials (env, headers, a token, a key) is left out whole, and
    a long string (the text of a file, a tool's output) is cut to its start.
    The log is for reading the protocol, not for keeping what went over it."""
    if SECRET_KEYS.search(key) and value not in (None, "", [], {}):
        if isinstance(value, dict):
            return {k: "***" for k in value}
        if isinstance(value, list):
            return [dict(v, value="***") if isinstance(v, dict) and "value" in v else "***" for v in value]
        return "***"
    if isinstance(value, dict):
        return {k: redacted(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [redacted(v, key) for v in value]
    if isinstance(value, str) and len(value) > LOG_TEXT:
        return "{}… ({} chars)".format(value[:LOG_TEXT], len(value))
    return value


def log_message(name: str, arrow: str, msg: Any) -> None:
    """A message to or from an agent, in the log: redacted unless the
    "log_full" setting asks for all of it."""
    if not settings().get("log", True):
        return
    full = settings().get("log_full", False)
    try:
        text = json.dumps(msg if full else redacted(msg), ensure_ascii=False)
    except Exception:
        text = "(a message that cannot be written)"
    log("[{}] {} {}".format(name, arrow, text), limit=None if full else 4000)


def log(line: str, limit: Optional[int] = 4000) -> None:
    if not settings().get("log", True):
        return
    try:
        path = os.path.join(sublime.cache_path(), "ACP.log")
        if os.path.exists(path) and os.path.getsize(path) > 4_000_000:
            os.replace(path, path + ".old")
        # the user's alone to read: it still says which files and commands
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write("{} {}\n".format(time.strftime("%H:%M:%S"), line[:limit] if limit else line))
    except Exception:
        pass


def main(fn: Callable, *args) -> None:
    sublime.set_timeout(lambda: fn(*args), 0)


# The environment of a login shell ----------------------------------------
# Sublime started from the Dock has the system PATH only: no nvm, Homebrew or
# ~/.local/bin, where npx, copilot, opencode and agy live.

_shell_env: Optional[Dict[str, str]] = None


def shell_env() -> Dict[str, str]:
    global _shell_env
    if _shell_env is not None:
        return dict(_shell_env)
    env = dict(os.environ)
    shell = os.environ.get("SHELL", "/bin/zsh")
    try:
        out = subprocess.run([shell, "-ilc", "echo __ACP_ENV__; env"], capture_output=True, text=True,
                             timeout=10, stdin=subprocess.DEVNULL).stdout
        body = out.split("__ACP_ENV__", 1)[-1]
        for line in body.splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                if k and k.replace("_", "").isalnum():
                    env[k] = v
    except Exception as e:
        log("shell env failed: {}".format(e))
    _shell_env = env
    return dict(env)


# JSON-RPC over a process's stdio ----------------------------------------

class RpcError(Exception):
    def __init__(self, error: Dict) -> None:
        super().__init__(error.get("message", "error"))
        self.code = error.get("code")
        self.data = error.get("data")


class Connection:
    def __init__(self, name: str, command: List[str], cwd: str, env: Dict[str, str],
                 on_notify: Callable[[str, Dict], None],
                 on_request: Callable[[Any, str, Dict], None],
                 on_exit: Callable[[str], None]) -> None:
        self.name = name
        self.command = command
        self.cwd = cwd
        self.env = env
        self.on_notify = on_notify
        self.on_request = on_request
        self.on_exit = on_exit
        self.proc: Optional[subprocess.Popen] = None
        self.next_id = 0
        self.pending: Dict[int, Callable[[Any, Optional[RpcError]], None]] = {}
        self.lock = threading.Lock()
        self.stderr_tail: List[str] = []
        self.err_thread: Optional[threading.Thread] = None

    def start(self) -> None:
        log("[{}] start {} in {}".format(self.name, " ".join(self.command), self.cwd))
        # A process group of its own: npx starts the agent as its child and
        # does not pass a terminate on, so close() stops the whole group.
        self.proc = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, cwd=self.cwd, env=self.env, bufsize=0,
                                     start_new_session=True)
        self.err_thread = threading.Thread(target=self._read_err, daemon=True)
        self.err_thread.start()
        threading.Thread(target=self._read, daemon=True).start()

    def alive(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def _write(self, msg: Dict) -> None:
        data = json.dumps(msg, ensure_ascii=False)
        log_message(self.name, "→", msg)
        if not self.alive():
            raise RpcError({"code": -32603, "message": "the agent is not running"})
        with self.lock:
            self.proc.stdin.write((data + "\n").encode("utf-8"))
            self.proc.stdin.flush()

    def request(self, method: str, params: Dict, callback: Callable[[Any, Optional[RpcError]], None]) -> None:
        with self.lock:
            self.next_id += 1
            rid = self.next_id
        self.pending[rid] = callback
        try:
            self._write({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        except Exception as e:
            self.pending.pop(rid, None)
            callback(None, e if isinstance(e, RpcError) else RpcError({"message": str(e)}))

    def notify(self, method: str, params: Dict) -> None:
        try:
            self._write({"jsonrpc": "2.0", "method": method, "params": params})
        except Exception as e:
            log("[{}] notify failed: {}".format(self.name, e))

    def respond(self, rid: Any, result: Any = None, error: Optional[Dict] = None) -> None:
        msg: Dict[str, Any] = {"jsonrpc": "2.0", "id": rid}
        if error is not None:
            msg["error"] = error
        else:
            msg["result"] = result
        try:
            self._write(msg)
        except Exception as e:
            log("[{}] respond failed: {}".format(self.name, e))

    def _read(self) -> None:
        assert self.proc and self.proc.stdout
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                log("[{}] ← (not a message) {}".format(self.name, line[:LOG_TEXT]))
                continue  # an agent printing something else on stdout
            log_message(self.name, "←", msg)
            if not isinstance(msg, dict):
                continue  # valid JSON but no message (a number, a list)
            if "method" in msg and "id" in msg:
                main(self.on_request, msg["id"], msg["method"], msg.get("params") or {})
            elif "method" in msg:
                main(self.on_notify, msg["method"], msg.get("params") or {})
            elif "id" in msg:
                cb = self.pending.pop(msg["id"], None)
                if cb:
                    err = RpcError(msg["error"]) if msg.get("error") else None
                    main(cb, msg.get("result"), err)
        code = self.proc.wait()
        # the other thread may still be reading what the agent printed last
        if self.err_thread:
            self.err_thread.join(1.0)
        tail = "\n".join(self.stderr_tail[-12:])
        log("[{}] exited {}".format(self.name, code))
        for cb in list(self.pending.values()):
            main(cb, None, RpcError({"code": -32603, "message": "the agent exited ({})".format(code)}))
        self.pending.clear()
        main(self.on_exit, tail)

    def _read_err(self) -> None:
        assert self.proc and self.proc.stderr
        for raw in self.proc.stderr:
            line = raw.decode("utf-8", errors="replace").rstrip()
            self.stderr_tail = (self.stderr_tail + [line])[-40:]
            log("[{}] stderr {}".format(self.name, line))

    def close(self) -> None:
        """Stop the agent and everything it started (its process group)."""
        if not self.alive():
            return
        import signal
        try:
            os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
        except Exception:
            try:
                self.proc.terminate()
            except Exception:
                pass
        log("[{}] stopped".format(self.name))


# An ACP agent -------------------------------------------------------------

class Agent:
    """One agent process, shared by every thread that uses it; each thread
    is a session.  `client` answers the agent's requests (permissions, files)
    and receives its session updates."""

    def __init__(self, key: str, name: str, command: List[str], client) -> None:
        self.key = key
        self.name = name
        self.command = command
        self.client = client
        self.conn: Optional[Connection] = None
        self.state = "stopped"      # stopped, starting, ready, failed
        self.info: Dict = {}        # the initialize response
        self.waiting: List[Callable[[Optional[str]], None]] = []
        self.error = ""

    # Starting

    def ensure(self, cwd: str, then: Callable[[Optional[str]], None]) -> None:
        """`then(None)` once initialized, or `then(error text)`."""
        if self.state == "ready" and self.conn and self.conn.alive():
            then(None)
            return
        self.waiting.append(then)
        if self.state == "starting":
            return
        self.state = "starting"

        def boot() -> None:
            env = shell_env()
            env.update({k: str(v) for k, v in (settings().get("env") or {}).items()})
            env.update({k: str(v) for k, v in (provider_settings(self.key).get("env") or {}).items()})
            self.conn = Connection(self.name, self.command, cwd, env, self._notify, self._request, self._exit)
            try:
                self.conn.start()
            except Exception as e:
                main(self._failed, "could not start `{}`: {}".format(" ".join(self.command), e))
                return
            main(self._initialize)
        threading.Thread(target=boot, daemon=True).start()

    def _initialize(self) -> None:
        params = {
            "protocolVersion": PROTOCOL_VERSION,
            "clientCapabilities": {"fs": {"readTextFile": True, "writeTextFile": True}, "terminal": False},
            "clientInfo": CLIENT_INFO,
        }

        def done(result, err) -> None:
            if err:
                self._failed("initialize failed: {}".format(err))
                return
            self.info = result or {}
            self.state = "ready"
            waiting, self.waiting = self.waiting, []
            for fn in waiting:
                fn(None)
        self.conn.request("initialize", params, done)

    def _failed(self, text: str) -> None:
        # What the agent printed as it went down is the reason (npm cannot
        # sign in, node is missing, a key is not set): it goes with the
        # error, and the command, so the notice says what to fix.
        conn = getattr(self, "conn", None)
        tail = "\n".join(l for l in (conn.stderr_tail[-12:] if conn else []) if l.strip())
        if tail and tail not in text:
            text += "\n" + tail
        if conn and "`" not in text:
            text += "\ncommand: " + " ".join(conn.command)
        self.state = "failed"
        self.error = text
        log("[{}] {}".format(self.name, text))
        waiting, self.waiting = self.waiting, []
        for fn in waiting:
            fn(text)

    def _exit(self, stderr_tail: str) -> None:
        was = self.state
        self.state = "stopped"
        if was == "starting":
            self._failed("the agent exited while starting" + (":\n" + stderr_tail if stderr_tail else ""))
        self.client.agent_exited(self, stderr_tail)

    # Capabilities

    def caps(self) -> Dict:
        return self.info.get("agentCapabilities") or {}

    def embedded_context(self) -> bool:
        return bool((self.caps().get("promptCapabilities") or {}).get("embeddedContext"))

    def auth_methods(self) -> List[Dict]:
        return self.info.get("authMethods") or []

    # Requests

    def new_session(self, cwd: str, mcp_servers: List[Dict], cb: Callable[[Any, Optional[RpcError]], None]) -> None:
        self.conn.request("session/new", {"cwd": cwd, "mcpServers": mcp_servers}, cb)

    def load_session(self, session_id: str, cwd: str, mcp_servers: List[Dict], cb) -> None:
        self.conn.request("session/load", {"sessionId": session_id, "cwd": cwd, "mcpServers": mcp_servers}, cb)

    def authenticate(self, method_id: str, cb) -> None:
        self.conn.request("authenticate", {"methodId": method_id}, cb)

    def prompt(self, session_id: str, blocks: List[Dict], cb) -> None:
        self.conn.request("session/prompt", {"sessionId": session_id, "prompt": blocks}, cb)

    def cancel(self, session_id: str) -> None:
        if self.conn:
            self.conn.notify("session/cancel", {"sessionId": session_id})

    def set_mode(self, session_id: str, mode_id: str, cb) -> None:
        self.conn.request("session/set_mode", {"sessionId": session_id, "modeId": mode_id}, cb)

    def set_model(self, session_id: str, model_id: str, cb) -> None:
        self.conn.request("session/set_model", {"sessionId": session_id, "modelId": model_id}, cb)

    def set_config_option(self, session_id: str, config_id: str, value: Any, cb) -> None:
        self.conn.request("session/set_config_option",
                          {"sessionId": session_id, "configId": config_id, "value": value}, cb)

    def respond(self, rid: Any, result: Any = None, error: Optional[Dict] = None) -> None:
        if self.conn:
            self.conn.respond(rid, result, error)

    # From the agent

    def _notify(self, method: str, params: Dict) -> None:
        if method == "session/update":
            self.client.session_update(self, params.get("sessionId"), params.get("update") or {})

    def _request(self, rid: Any, method: str, params: Dict) -> None:
        self.client.agent_request(self, rid, method, params)

    def close(self) -> None:
        if self.conn:
            self.conn.close()
        self.state = "stopped"


# The Local provider: an OpenAI-compatible server ---------------------------

class LocalAgent:
    """Chat with any server that speaks the OpenAI API (/v1/chat/completions,
    streamed).  No tools: it answers in text.  It reports through the same
    client calls as an ACP agent, so the panel treats it the same."""

    key = "local"
    name = "Local"

    def __init__(self, client) -> None:
        self.client = client
        self.state = "ready"
        self.info: Dict = {}
        self.histories: Dict[str, List[Dict]] = {}
        self.stopped: Dict[str, bool] = {}
        self.next = 0

    def conf(self) -> Dict:
        return provider_settings("local")

    def ensure(self, cwd: str, then) -> None:
        then(None)

    def embedded_context(self) -> bool:
        return True

    def auth_methods(self) -> List[Dict]:
        return []

    def _headers(self) -> Dict[str, str]:
        h = {"Content-Type": "application/json"}
        key = self.conf().get("api_key") or ""
        if key:
            h["Authorization"] = "Bearer " + key
        return h

    def models(self) -> List[str]:
        base = (self.conf().get("base_url") or "http://localhost:11434/v1").rstrip("/")
        try:
            req = urllib.request.Request(base + "/models", headers=self._headers())
            with urllib.request.urlopen(req, timeout=4) as r:
                data = json.loads(r.read().decode("utf-8"))
            return [m.get("id") for m in data.get("data", []) if m.get("id")]
        except Exception as e:
            log("[Local] models: {}".format(e))
            return []

    def new_session(self, cwd: str, mcp_servers, cb) -> None:
        self.next += 1
        sid = "local-{}".format(self.next)
        self.histories[sid] = []
        model = self.conf().get("model") or ""

        def work() -> None:
            names = self.models()
            current = model or (names[0] if names else "")
            result = {"sessionId": sid, "models": {
                "currentModelId": current,
                "availableModels": [{"modelId": n, "name": n} for n in (names or ([current] if current else []))]}}
            main(cb, result, None)
        threading.Thread(target=work, daemon=True).start()

    def set_model(self, session_id: str, model_id: str, cb) -> None:
        self.histories.setdefault(session_id, [])
        self.conf_model = model_id
        self._model = model_id
        cb({}, None)

    def set_mode(self, session_id, mode_id, cb) -> None:
        cb({}, None)

    def prompt(self, session_id: str, blocks: List[Dict], cb) -> None:
        text = "\n\n".join(_block_text(b) for b in blocks)
        history = self.histories.setdefault(session_id, [])
        history.append({"role": "user", "content": text})
        self.stopped[session_id] = False
        conf = self.conf()
        base = (conf.get("base_url") or "http://localhost:11434/v1").rstrip("/")
        model = getattr(self, "_model", "") or conf.get("model") or ""
        body = json.dumps({"model": model, "messages": history, "stream": True}).encode("utf-8")

        def work() -> None:
            reply = []
            try:
                req = urllib.request.Request(base + "/chat/completions", data=body, headers=self._headers())
                with urllib.request.urlopen(req, timeout=300) as r:
                    for raw in r:
                        if self.stopped.get(session_id):
                            break
                        line = raw.decode("utf-8", errors="replace").strip()
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            delta = json.loads(data)["choices"][0].get("delta", {}).get("content") or ""
                        except Exception:
                            continue
                        if delta:
                            reply.append(delta)
                            main(self.client.session_update, self, session_id, {
                                "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": delta}})
            except Exception as e:
                main(cb, None, RpcError({"code": -32603, "message": "{} ({})".format(e, base)}))
                return
            history.append({"role": "assistant", "content": "".join(reply)})
            main(cb, {"stopReason": "cancelled" if self.stopped.get(session_id) else "end_turn"}, None)
        threading.Thread(target=work, daemon=True).start()

    def cancel(self, session_id: str) -> None:
        self.stopped[session_id] = True

    def respond(self, *a, **k) -> None:
        pass

    def close(self) -> None:
        pass


def _block_text(b: Dict) -> str:
    if b.get("type") == "text":
        return b.get("text", "")
    if b.get("type") == "resource":
        r = b.get("resource") or {}
        return "{}:\n```\n{}\n```".format(r.get("uri", ""), r.get("text", ""))
    if b.get("type") == "resource_link":
        return "File: {}".format(b.get("uri", ""))
    return ""


# Providers ------------------------------------------------------------------

DEFAULT_COMMANDS = {
    "claude": ["npx", "-y", "@agentclientprotocol/claude-agent-acp"],
    "codex": ["npx", "-y", "@agentclientprotocol/codex-acp"],
    "copilot": ["copilot", "--acp", "--stdio"],
    "opencode": ["opencode", "acp"],
    "antigravity": ["agy", "acp"],
    "grok": ["grok", "agent", "stdio"],
    "gemini": ["gemini", "--acp"],
    "cursor": ["cursor-agent", "acp"],
    "kimi": ["kimi", "acp"],
    "augment": ["auggie", "--acp"],
    "kiro": ["kiro-cli", "acp"],
    "vibe": ["vibe-acp"],
    "openhands": ["openhands", "acp"],
    "junie": ["junie", "--acp", "true"],
}


def provider_settings(key: str) -> Dict:
    return (settings().get("providers") or {}).get(key) or {}


def command_for(key: str) -> List[str]:
    cmd = provider_settings(key).get("command")
    return list(cmd) if cmd else list(DEFAULT_COMMANDS.get(key, []))
