# Git

rhun's Git tab in Sublime Text: the history, a panel with the
changes, and a Changes tab to stage, unstage and restore files and blocks.

- **Git: Open History**: the history on the left, the panel on the right.
  The panel's Locations tab lists the branches, remotes, tags, stashes,
  submodules and worktrees, each group with its count and folding on a
  click.  A branch or a tag limits the history to it (All branches shows
  everything again), remembered per repository; a stash opens that stash.
  "Uncommitted changes" shows what is staged and what is not; a commit shows
  its files.  Clicking a file opens it in the Changes tab.
- **History | Stashes**, the switch above the history: Stashes lists the
  stashes; one shows its message, branch and base commit, Pop / Apply / Drop
  (Drop asks first) and its files, each opening its diff in the Changes tab.
  **Git: Stashes** opens it; the archive icon on CHANGES (or **Git: Stash
  Changes**) stashes everything, new files too.
- **Git: Changes** / **Git: Staged Changes**: the Changes tab on its own.
  In a line that replaced another, the words that changed are tinted deeper
  than the line; the toolbar's "Ab" icon turns that on and off
  (`"changes_word_diff"` in Git.sublime-settings).
- A file under MERGE CONFLICTS opens the **Merge** tab: 3-way (Current |
  Result | Incoming side by side; → takes the current side, ← the incoming
  one, again to undo) or inline (Accept current / Accept incoming on each
  conflict).  Apply writes the result and stages the file once no conflict
  is left.

- **Inline blame**: after the caret's line of a file, who changed it last,
  when, and the commit's subject (`"inline_blame": false` in
  Git.sublime-settings turns it off).
  It is in the font and the style of the file, in its text color, faded.
  A color scheme gives it a color and a style (`font_style`) with a rule
  for the scope `markup.inline-note.git.blame`, or `markup.inline-note`
  for every note beside the code (the Debugger's inline values too);
  `"inline_note.font_face"` and `"inline_note.font_size"` in the
  preferences give it a font.
  There is none while the Debugger package has a session in the window.
- Right-click > **Git > Show History for Selection** / **Show History for
  File** (also in the command palette): a History tab with the commits that
  changed the selected lines (or the file), newest first, and under them
  what the one clicked changed there.  The lines are the committed file's:
  with changes not committed yet they may be a few lines off.

opt+g (alt+g) opens the history, or closes it when it is open.  The Changes tab closes with it, and opens again with it showing the same changes.  Keys in the history: up/down, j/k, page up/down; tab switches History and Stashes (h, s pick one).  The history reads the repository again when a view of the window comes to the front or is saved, so a commit or a fetch made in a terminal shows; r reads it now.  In the Changes tab: n/p or
]/[ for the next and previous block, enter to open the file at that line, r to
read the repository again.

Linked into Sublime as `Packages/Git`.
