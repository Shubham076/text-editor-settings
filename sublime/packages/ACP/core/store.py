"""
Threads on disk: one JSONL file a thread in Packages/User/ACP/threads/, on
this machine only (not in a settings repo: conversations stay private).

    line 1      {"type": "thread", "id", "title", "provider", "model", "mode",
                 "cwd", "created", "updated", "session_id", "pinned", "renamed",
                 "turn", "draft"}
    each next   one message, as the panel keeps it ({"kind": "user", ...})

A file is written whole, to a temporary file then moved over the old one,
so a crash never leaves half a thread.  Streamed updates come many a second:
save_later() writes a thread a few seconds after its last change.
"""
from __future__ import annotations
import json
import os
import time
import uuid
from typing import Dict, List, Optional

import sublime

META_KEYS = ("id", "title", "provider", "model", "mode", "cwd", "created", "updated",
             "pinned", "renamed", "turn", "draft")
# Message keys that only mean something while the panel runs.
RUNTIME = ("rid", "streaming", "_shown", "_failed_shown", "_copied", "_context", "retry", "frame")
_pending: Dict[str, int] = {}


def folder() -> str:
    path = os.path.join(sublime.packages_path(), "User", "ACP", "threads")
    os.makedirs(path, exist_ok=True)
    return path


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def file_of(thread: Dict) -> str:
    return os.path.join(folder(), "{}.jsonl".format(thread["id"]))


def stamp(thread: Dict) -> None:
    now = time.time()
    thread.setdefault("id", new_id())
    thread.setdefault("created", now)
    thread["updated"] = now


def worth_saving(thread: Dict) -> bool:
    """A thread with nothing said yet is not written (an empty new thread)."""
    return any(m.get("kind") == "user" for m in thread.get("messages", []))


def save(thread: Dict) -> None:
    if not worth_saving(thread):
        return
    thread.setdefault("id", new_id())
    thread.setdefault("created", time.time())
    thread.setdefault("updated", time.time())
    meta = {k: thread.get(k) for k in META_KEYS if thread.get(k) is not None}
    meta["type"] = "thread"
    meta["session_id"] = thread.get("session_id") or thread.get("resume_id")
    lines = [json.dumps(meta, ensure_ascii=False)]
    for m in thread.get("messages", []):
        clean = {k: v for k, v in m.items() if k not in RUNTIME}
        if clean.get("kind") == "permission" and not clean.get("state"):
            clean["state"] = "expired"   # nobody can answer it after a restart
        lines.append(json.dumps(clean, ensure_ascii=False))
    path = file_of(thread)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        os.replace(tmp, path)
    except OSError as e:
        sublime.status_message("ACP: could not save the thread: {}".format(e))


def save_later(thread: Dict, delay: int = 3000) -> None:
    """Save `thread` `delay` ms after its last change (streaming)."""
    tid = thread.setdefault("id", new_id())
    n = _pending.get(tid, 0) + 1
    _pending[tid] = n

    def go() -> None:
        if _pending.get(tid) == n:
            _pending.pop(tid, None)
            save(thread)
    sublime.set_timeout(go, delay)


def touch(thread: Dict) -> None:
    """Something happened in `thread`: newer, and saved now."""
    stamp(thread)
    save(thread)


def delete(thread: Dict) -> None:
    if thread.get("id"):
        try:
            os.remove(file_of(thread))
        except OSError:
            pass


def load(path: str) -> Optional[Dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
    except (OSError, ValueError):
        return None
    if not rows or rows[0].get("type") != "thread":
        return None
    meta = rows[0]
    thread = {k: meta.get(k) for k in META_KEYS if k in meta}
    thread.setdefault("title", "Thread")
    thread.setdefault("provider", "claude")
    thread.setdefault("turn", 0)
    thread.setdefault("draft", "")
    thread["context"] = []
    thread["messages"] = rows[1:]
    # The agent's session is gone with the process: resume it on the next
    # message (session/load) when the agent can.
    thread["resume_id"] = meta.get("session_id")
    thread["session_id"] = None
    return thread


def load_all(cwd: Optional[str], limit: int = 300) -> List[Dict]:
    """This project's threads (the window's first folder), newest first; all
    threads when the window has no folder."""
    out = []
    for name in os.listdir(folder()):
        if not name.endswith(".jsonl"):
            continue
        t = load(os.path.join(folder(), name))
        if t and (not cwd or t.get("cwd") in (cwd, None)):
            out.append(t)
    out.sort(key=lambda t: (not t.get("pinned"), -(t.get("updated") or 0)))
    return out[:limit]


# Times for the thread list ---------------------------------------------------

def when_text(ts: Optional[float]) -> str:
    if not ts:
        return "now"
    d = time.time() - ts
    if d < 60:
        return "now"
    if d < 3600:
        return "{}m ago".format(int(d // 60))
    day = time.localtime(ts)
    today = time.localtime()
    if day.tm_yday == today.tm_yday and day.tm_year == today.tm_year:
        return "{}h ago".format(int(d // 3600))
    if d < 2 * 86400 and (today.tm_yday - day.tm_yday) % 366 == 1:
        return "yesterday"
    return time.strftime("%b %-d", day)


def group_of(thread: Dict) -> str:
    if thread.get("pinned"):
        return "PINNED"
    ts = thread.get("updated")
    if not ts:
        return "TODAY"
    day, today = time.localtime(ts), time.localtime()
    if day.tm_yday == today.tm_yday and day.tm_year == today.tm_year:
        return "TODAY"
    if time.time() - ts < 2 * 86400 and (today.tm_yday - day.tm_yday) % 366 == 1:
        return "YESTERDAY"
    return "EARLIER"
