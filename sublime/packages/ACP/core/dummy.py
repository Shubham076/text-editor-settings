"""
Dummy data for building the UI before any agent is wired in: the threads, the
models and modes a quick panel offers, the agent's /commands, and the
replies a fake agent streams back.
"""
from __future__ import annotations
import copy
from typing import Dict, List

AGENT = "claude-code"

# The agents the panel supports: (key, name, what it runs, models).
# Model names other than Claude's are placeholders until each agent reports
# its own list over ACP.
PROVIDERS = [
    ("claude", "Claude", "Claude Code over ACP", [
        ("sonnet-5.5", "Sonnet 5.5", "fast · good default for edits"),
        ("opus-5.5", "Opus 5.5", "deepest reasoning · slower"),
        ("haiku-5.5", "Haiku 5.5", "quickest · light tasks"),
    ]),
    ("codex", "Codex", "OpenAI Codex CLI over ACP", [
        ("codex-default", "Default", "the agent's own default model"),
    ]),
    ("copilot", "Copilot", "GitHub Copilot over ACP", [
        ("copilot-default", "Default", "the agent's own default model"),
    ]),
    ("opencode", "OpenCode", "opencode over ACP", [
        ("opencode-default", "Default", "the agent's own default model"),
    ]),
    ("antigravity", "Antigravity", "Google Antigravity CLI over ACP (agy acp)", [
        ("antigravity-default", "Default", "the agent's own default model"),
    ]),
    ("grok", "Grok", "xAI Grok Build CLI over ACP (grok agent stdio)", [
        ("grok-default", "Default", "the agent's own default model"),
    ]),
    ("gemini", "Gemini CLI", "Google Gemini CLI over ACP (gemini --acp)", [
        ("gemini-default", "Default", "the agent's own default model"),
    ]),
    ("cursor", "Cursor", "Cursor Agent CLI over ACP (cursor-agent acp)", [
        ("cursor-default", "Default", "the agent's own default model"),
    ]),
    ("kimi", "Kimi", "Moonshot Kimi CLI over ACP (kimi acp)", [
        ("kimi-default", "Default", "the agent's own default model"),
    ]),
    ("augment", "Augment", "Augment Code's Auggie CLI over ACP (auggie --acp)", [
        ("augment-default", "Default", "the agent's own default model"),
    ]),
    ("kiro", "Kiro", "Kiro CLI over ACP (kiro-cli acp)", [
        ("kiro-default", "Default", "the agent's own default model"),
    ]),
    ("vibe", "Mistral Vibe", "Mistral Vibe over ACP (vibe-acp)", [
        ("vibe-default", "Default", "the agent's own default model"),
    ]),
    ("openhands", "OpenHands", "OpenHands CLI over ACP (openhands acp)", [
        ("openhands-default", "Default", "the agent's own default model"),
    ]),
    ("junie", "Junie", "JetBrains Junie CLI over ACP (junie --acp true)", [
        ("junie-default", "Default", "the agent's own default model"),
    ]),
    ("local", "Local", "any server with the OpenAI API (base URL in settings)", [
        ("local-default", "Default", "whatever the server serves"),
    ]),
]


def provider(key: str):
    return next((p for p in PROVIDERS if p[0] == key), PROVIDERS[0])


def models_for(key: str):
    return provider(key)[3]


MODELS = models_for("claude")

MODES = [
    ("ask", "confirm every tool call"),
    ("auto-edit", "edits free, commands ask"),
    ("plan", "read-only, write a plan"),
]

# What the agent announces with available_commands_update.
COMMANDS = [
    ("/plan", "make a plan, no edits"),
    ("/review", "review current diff"),
    ("/compact", "summarize context"),
    ("/clear", "new session"),
    ("/model", "→ quick panel"),
]

HOVER_DIFF = [
    (" ", "211", "    def on_hover(self, point):"),
    ("-", "212", "        self.phantoms.update([])"),
    ("+", "212", "        row = self.row_at(point)"),
    ("+", "213", "        if row != self.hovered:"),
    ("+", "214", "            self.redraw_rows(self.hovered, row)"),
]

_THREADS: List[Dict] = [
    {
        "title": "Git tab hover flicker", "provider": "claude",
        "when": "now",
        "pinned": True,
        "model": "sonnet-5.5",
        "mode": "ask",
        "ctx_pct": 38,
        "turn": 3,
        "tokens": "18.2k",
        "context": [
            {"label": "git_tab.py", "path": "sublime/packages/Git/git_tab.py"},
            {"label": "selection L211–230", "path": "sublime/packages/Git/core/history.py", "lines": [211, 230]},
        ],
        "draft": "also add a test that hovering row 3 → 4 redraws\nonly those two rows",
        "messages": [
            {"kind": "user", "text": "hover redraw in the Git tab flickers when I move fast over rows — can you look at `git_tab.py`?"},
            {"kind": "agent", "text": "The flicker comes from `on_hover` erasing the whole PhantomSet before drawing the new row. I'll redraw only the row that changed."},
            {"kind": "tool", "verb": "Read", "path": "sublime/packages/Git/git_tab.py", "result": "✓ 412 lines", "open": False},
            {"kind": "edit", "path": "git_tab.py", "add": 12, "del": 3, "lines": HOVER_DIFF, "open": True},
            {"kind": "permission", "title": "Permission — run in terminal?", "command": "pytest tests/test_git_tab.py -q", "state": None},
            {"kind": "status", "text": "running tests…"},
        ],
    },
    {
        "title": "ACP handshake notes", "provider": "claude",
        "when": "2h ago",
        "model": "opus-5.5",
        "mode": "plan",
        "ctx_pct": 12,
        "turn": 1,
        "tokens": "3.1k",
        "context": [],
        "draft": "",
        "messages": [
            {"kind": "user", "text": "what does a client have to send before `session/prompt`?"},
            {"kind": "agent", "text": "Three things: `initialize` with the client's capabilities (fs, terminal), then `session/new` with the cwd and any MCP servers, and only then `session/prompt` with the session id it got back."},
        ],
    },
    {
        "title": "Terminus tab icons", "provider": "codex",
        "when": "yesterday",
        "model": "codex-default",
        "mode": "auto-edit",
        "ctx_pct": 21,
        "turn": 2,
        "tokens": "6.4k",
        "context": [{"label": "close.png", "path": "sublime/packages/Terminus/images/tabs/dark/close.png"}],
        "draft": "",
        "messages": [
            {"kind": "user", "text": "the close icon sits too high on the tab"},
            {"kind": "tool", "verb": "Read", "path": "sublime/packages/Terminus/terminus/render.py", "result": "✓ 288 lines", "open": False},
            {"kind": "agent", "text": "minihtml stands an image on the baseline, so padding won't move it. I shifted the glyph 7px down inside `close.png` instead."},
        ],
    },
]


_THREADS += [
    {
        "title": "Phantom redraw cost", "provider": "copilot", "when": "4h ago", "model": "copilot-default", "mode": "ask",
        "ctx_pct": 9, "turn": 1, "tokens": "2.2k", "context": [], "draft": "",
        "messages": [
            {"kind": "user", "text": "does streaming rebuild the whole thread phantom?"},
            {"kind": "agent", "text": "Yes: one HTML string per redraw. Splitting the history and the live reply into two phantoms keeps each chunk cheap."},
        ],
    },
    {
        "title": "LSP hover providers", "provider": "opencode", "when": "Nov 28", "model": "opencode-default", "mode": "ask",
        "ctx_pct": 17, "turn": 1, "tokens": "4.0k", "context": [], "draft": "",
        "messages": [
            {"kind": "user", "text": "can other packages add content to the hover popup?"},
            {"kind": "agent", "text": "With the provider API on `feat/hover-content-providers`, yes: register a provider and return HTML."},
        ],
    },
]

GROUPS = ("PINNED", "TODAY", "YESTERDAY", "EARLIER")


def group_of(t: Dict) -> str:
    if t.get("pinned"):
        return "PINNED"
    when = t.get("when", "")
    if when == "now" or when.endswith(("m ago", "h ago")):
        return "TODAY"
    if when == "yesterday":
        return "YESTERDAY"
    return "EARLIER"


def snippet(t: Dict) -> str:
    """The last thing said, as a thread list row's second line."""
    for m in reversed(t["messages"]):
        if m["kind"] in ("user", "agent"):
            who = "you" if m["kind"] == "user" else provider(t.get("provider", "claude"))[1].lower()
            first = next((l for l in m["text"].splitlines() if l.strip()), "")
            return "{}: {}".format(who, first.replace("`", "").replace("**", "").lstrip("#>-* ").strip())
    return "empty"


def threads() -> List[Dict]:
    """Fresh copies: each window gets its own threads to change."""
    return copy.deepcopy(_THREADS)


def new_thread(provider_key: str = "claude", title: str = "") -> Dict:
    return {"title": title or "New thread", "provider": provider_key, "model": models_for(provider_key)[0][0], "when": "now", "mode": "",
            "ctx_pct": 0, "turn": 0, "tokens": "0", "context": [], "draft": "", "messages": []}


def reply_for(text: str) -> str:
    low = text.lower()
    if "test" in low:
        return ("Got it — I'll add `test_hover_redraws_two_rows` to `tests/test_git_tab.py`. "
                "It hovers row 3, then row 4, and checks that only those two phantoms were replaced.")
    if low.startswith("/plan"):
        return "Plan: read the hover handler, keep the hovered row in `self.hovered`, redraw the old and new row only, then add a test."
    return ("This is the dummy agent: nothing is connected yet. Your message and its context "
            "would go out as one `session/prompt`, and my reply would stream back here, chunk by chunk.")
