# Git

rhun's Git tab in Sublime Text: the history with its graph, a panel with the
changes, and a Changes tab to stage, unstage and restore files and blocks.

- **Git: Open History**: the history on the left, the panel on the right.
  "Uncommitted changes" shows what is staged and what is not; a commit shows
  its files.  Clicking a file opens it in the Changes tab.
- **Git: Changes** / **Git: Staged Changes**: the Changes tab on its own.
- A file under MERGE CONFLICTS opens the **Merge** tab: 3-way (Current |
  Result | Incoming side by side; → takes the current side, ← the incoming
  one, again to undo) or inline (Accept current / Accept incoming on each
  conflict).  Apply writes the result and stages the file once no conflict
  is left.

opt+g (alt+g) opens the history, or closes it when it is open.  Keys in the history: up/down, j/k, page up/down.  In the Changes tab: n/p or
]/[ for the next and previous block, enter to open the file at that line, r to
read the repository again.

Linked into Sublime as `Packages/Git`.
