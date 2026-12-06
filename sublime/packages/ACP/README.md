# ACP

A chat panel for agents that speak the [Agent Client Protocol](https://agentclientprotocol.com),
built to the mock "ACP chat window for Sublime".

Agents, picked per thread when you start one: **Claude**, **Codex**, **Copilot**,
**OpenCode**, **Antigravity**, **Grok**, **Gemini CLI**, **Cursor**, **Kimi**, **Augment**,
**Kiro**, **Mistral Vibe**, **OpenHands**, **Junie**, and **Local** (any server with the
OpenAI API). The model picker
lists the thread's agent's models.

| Keys | Command | What it does |
| :--- | :--- | :--- |
| `ctrl+\` | `acp_toggle_panel` | The panel open in a column on the right, or closed (the layout comes back) |
| `ctrl+shift+\` | `acp_add_selection` | Each selection of the file in front (or the whole file) as a chip over the composer |
| `super+shift+k` (your keymap) | `acp_add_selection` | The same, when the panel is open in the window (context `acp.panel_open`); Terminus otherwise |
| `alt+t` | `acp_toggle_threads` | The panel's thread list, or back to the chat |
| `enter` / `shift+enter` | `acp_send` / newline | In the panel |
| `super+.` | `acp_stop` | Stop the reply that is streaming |
| `super+q` | `acp_quit` | With a panel open: close it, then quit Sublime |
| `↑` `↓` `enter` `⌘⌫` `esc` | `acp_threads_key` | In the thread list: move, open, delete, back (each row also has a trash icon) |

## Agents and the protocol

| Agent | Started with (`ACP.sublime-settings` → `providers`) |
| :--- | :--- |
| Claude | `npx -y @agentclientprotocol/claude-agent-acp` |
| Codex | `npx -y @agentclientprotocol/codex-acp` |
| Copilot | `copilot --acp --stdio` |
| OpenCode | `opencode acp` |
| Antigravity | `agy acp` (Google's Antigravity CLI; sign in once with `agy acp --login`) |
| Grok | `grok agent stdio` (xAI Grok Build) |
| Gemini CLI | `gemini --acp` |
| Cursor | `cursor-agent acp` |
| Kimi | `kimi acp` |
| Augment | `auggie --acp` |
| Kiro | `kiro-cli acp` |
| Mistral Vibe | `vibe-acp` |
| OpenHands | `openhands acp` |
| Junie | `junie --acp true` |
| Local | no process: the OpenAI API at `base_url` (`/chat/completions`, streamed); chat only, no tools |

`core/acp.py` runs each agent as one process (shared by all its threads, one ACP session a
thread), JSON-RPC 2.0 one message a line over stdio: `initialize` (protocol 1, the client
offers `fs.readTextFile` and `fs.writeTextFile`, no terminal), `session/new`,
`session/prompt`, `session/cancel` (`super+.`), `session/set_mode`, `session/set_model` or
`session/set_config_option` for the model, `authenticate` when the agent asks for a sign-in.
Agents get your login shell's environment (so `npx` from nvm is found).

`core/session.py` turns `session/update` into the thread: text and thinking stream in,
tool calls become cards that update in place (a diff shows its lines, "open diff" opens a
unified diff), plans become a checklist, the agent's `/commands` fill the `/` completions,
its modes, models and reasoning effort fill the chips. ACP session config options win:
category `model`, `mode` and `thought_level` (the **effort** chip, shown only when the agent
offers one), each set with `session/set_config_option`, whose reply (every option's current
value) refreshes the chips. It answers the agent's requests:
`session/request_permission` becomes a card with the agent's own options, and
`fs/read_text_file` reads an open buffer before the disk (unsaved edits included);
`fs/write_text_file` writes the file and reloads it if it is open and unmodified.
Context chips go out as embedded resources (a selection) or resource links (a file).

While the panel waits (an agent starting, a reply not yet streaming, a tool running) the
line under the box is a spinner saying what it waits for; only that small phantom redraws,
ten times a second. A permission card waiting on you stops it.

## Sublime's tools, and your MCP servers

Each session gets an MCP server named `sublime` (`core/tools.py`), running inside Sublime on
127.0.0.1 with a random port and token. Agents start it as a stdio server,
`bin/mcp_bridge.py`, which forwards each line to Sublime: stdio is the MCP transport every
ACP agent must support. Its tools read Sublime's state on the main thread:

| Tool | What it gives the agent |
| :--- | :--- |
| `find_symbol` / `find_references` | Definitions and uses from Sublime's symbol index, instantly |
| `file_symbols` | An open file's outline with line numbers |
| `open_files` | The open files, which are unsaved, which is in front |
| `selection` | Your selections and cursor line in the file in front |
| `buffer_text` | A file as it is in its buffer, unsaved edits included |
| `project_folders` | The window's folders and project file |
| `open_file` | Opens a file at a line, to show you something |

**View MCP Servers** in the thread list's header opens the MCP servers page: Sublime's built-in tools, then
yours, each with a toggle switch (click it to turn the server on or off), Edit and Delete
(‹ goes back). The switch is a picture the panel draws (`core/drawn.py`: a rounded track,
a knob with a soft shadow, in the scheme's blue and grey), since minihtml's CSS has no
shadows; it is drawn about text height because minihtml stands pictures on the baseline. Your servers live in one file, `ACP-mcp.json`, next to your user `ACP.sublime-settings`
(in this repo: `sublime/settings/ACP-mcp.json`), in the `{"mcpServers": {name: {...}}}` shape
other tools use. **Edit** opens it with the cursor on that server, **+ Add** adds a new
server (off until edited; into the open tab if the file is open), and saving the file
redraws the page. While the file has unsaved changes the page won't write it (the switch
and delete say so), so neither overwrites the other. `↑↓` move, `⏎` turns the selected
server on or off, `⌘⌫` deletes it (after asking), `esc` goes back. Rows have Edit and Delete buttons; the thread list uses a trash icon.

A server is stdio `{"command", "args", "env"}` or `{"type": "http" | "sse", "url", "headers"}`;
HTTP and SSE go only to agents that support them. A project can add more in its settings as
`"acp_mcp_servers"` (a list, each with a `"name"`). `"sublime_tools": false` leaves Sublime's tools out. Local gets no MCP servers.

Every message to and from the agents is in `ACP.log` in Sublime's cache folder
(`~/Library/Caches/Sublime Text/Cache/ACP.log`), with each agent's stderr; `"log": false` stops it.
What is written leaves out credentials (`env`, `headers`, keys, tokens) and cuts long text
(a file, a reply) to its start; `"log_full": true` writes all of it, to find a fault in the
protocol. The file is readable by you alone.

Agents read and write files through the editor, so they see unsaved edits. That reaches the
window's folders only (and, for reading, the files open in the window); a path outside them is
refused with an error the agent sees. `"fs_outside_project": true` lifts the limit.

The panel draws the thread as a picture, so its text cannot be selected. Each message has
**copy** (its Markdown), each code block **copy** and **insert at cursor** (over the selections
of the file in front), and "ACP: Open Thread as Text" opens the whole thread in a tab where it
can be selected and searched.

Over the box, on the right: how full the context is (`ctx 5% · 46k / 1M`) and the session's
cost, when the agent reports them. The agent's own title for a thread names it until you
rename it.

A thread whose agent waits on a permission card says so in the status bar of whatever file is
in front (`ACP ⚠ “title” needs you`) until it is answered, and in the thread list, where a
thread at work says `working…`.

## The thread list

`alt+t` (or `‹` in the row over the input box, next to `+` for a new thread) turns the
panel into its thread list: a phantom with the threads grouped Pinned, Today, Yesterday, Earlier, the
selected one on a grey band. The lists have no input box (the buffer is one empty line, no
cursor); `↑↓` move and `enter` opens the selected thread. **+ New** asks which agent the thread is for.
"ACP: Threads (Quick Panel)" is the same list in Sublime's quick panel.

## How the panel is built

One buffer per window:

- **Line 1** is empty: the top padding, and the anchor of one `LAYOUT_BLOCK` phantom that
  draws the header, the thread, and the chips just above the input box.
- **Line 2 to the end** is the input box: an empty line, the composer, an empty line. The
  syntax scopes it `meta.acp.composer` through each newline, and a copy of your color
  scheme (`Packages/User/ACP/Generated`, never your scheme itself) gives that scope a grey
  fill, which runs to the view's edge. The box is drawn by that fill alone: phantoms stop
  ~9px short of the scrollbar, so phantom pieces would not line up with it.
- The composer is plain text, so cursors, undo, vim keys and completions all work. `@`
  completes files (and "browse files…"), `/` at a line start completes the agent's
  commands. The empty lines around it are guarded.
- A second phantom after the box holds the key hints.

Every picker is Sublime's own: the model and mode chips open a quick panel, threads too.

Every button is grey. Colors come from the color scheme (`core/colors.py`: each mock color as a mix of the
scheme's text, or one of its accents, into its background). The panel redraws when the
scheme, theme, font or width changes (a Preferences listener plus a 500 ms check).
Sizes are the mock's px at 13px scaled to the editor's font size; the column is centred
up to the mock's 760px, by setting the view's `margin`.

Quitting and starting (each step is logged in `ACP.log` as `[life]`): Sublime saves its
windows before any close event reaches a package, so `cmd+Q` with a panel open runs
`acp_quit`: it closes the panel, then quits, and the saved window has no ACP tab. Nothing
is closed at startup. If a tab does come back (a quit from the menu or the Dock, or saving
`acp.py`, which reloads the package), it is picked up as a working panel again, in place.
On Quick Switch Project and when a window closes, the panel is closed first, so it is not
saved with that workspace. Closing an ACP tab never closes its window: when it is the
window's last tab, `close_windows_when_empty` is switched off (in memory) for that moment.
`ctrl+\` opens and closes the panel.

## Threads are kept

Each thread is a JSONL file in `Packages/User/ACP/threads/` (this machine only, not in a
settings repo): line one is the thread (name, agent, model, mode, project folder, times, the
agent's session id), each next line a message. It is written after you send, when a reply
ends, on rename and on model, mode or permission changes, and a few seconds after streamed
updates; deleting a thread deletes its file; an empty new thread is never written. The
thread list shows the window's project's threads (by its first folder), newest first, its
times and day groups from the files. Sending in an old thread resumes the agent's own
session with ACP's `session/load` when the agent supports it (the history it replays is
not shown twice); otherwise a new session starts, and the panel says the agent does not
have the earlier messages. Local is handed the thread's messages itself.
