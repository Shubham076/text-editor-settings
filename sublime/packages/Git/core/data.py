"""
The Git tab's data, read from the repository of the window: the history of
every branch, remote branch and tag (newest first), what is staged and what
is not, the branch and its upstream.  A commit's files are read when it is
selected.
"""
from __future__ import annotations
import os
import re
from typing import List, Optional, Tuple

import sublime

from .runner import Git, GitError, repo_for_window
from .history import Commit, Data

LIMIT = 400
SEP, END = "\x1f", "\x1e"


Reader = Git


def read_repo(window: sublime.Window, repo: Optional[str] = None) -> Optional[Data]:
    repo = repo or repo_for_window(window)
    if not repo:
        sublime.status_message("Not in a git repository")
        return None
    r = Git(repo)

    branch = r.run("rev-parse", "--abbrev-ref", "HEAD").strip()
    if branch == "HEAD":
        branch = "detached at " + r.run("rev-parse", "--short", "HEAD").strip()
    upstream = r.run("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}").strip()
    if upstream.startswith("fatal") or "\n" in upstream:
        upstream = ""
    head = r.run("rev-parse", "HEAD").strip()
    if len(head) != 40:
        head = ""

    branches = read_refs(r)
    # The branch the history is limited to (the branch list, per repository).
    want = (window.settings().get("git_tab.filters") or {}).get(repo, "")
    picked = want if any(ref == want for _, ref, _ in branches) else ""
    which = [picked] if picked else ["--branches", "--remotes", "--tags", "HEAD"]
    out = r.run("log", *which, "--date-order", "-n", str(LIMIT), "--date=format:%a, %d %b %Y, %I:%M %p",
                "--format=" + SEP.join(("%H", "%P", "%an", "%ar", "%D", "%T", "%ae", "%ad", "%s", "%b")) + END)
    commits: List[Commit] = []
    for record in out.split(END):
        parts = record.strip("\n").split(SEP)
        if len(parts) < 10:
            continue
        h, parents, author, age, refs, tree, email, date, subject, body = parts[:10]
        # "Sun, 06 Dec 2026, 09:03 AM": the day and the hour without their zero.
        date = date.replace(", 0", ", ")
        names = []
        for ref in refs.split(", "):
            ref = ref.strip()
            if not ref or ref == "HEAD":
                continue
            if ref.startswith("HEAD -> "):
                ref = ref[len("HEAD -> "):]
            if ref.startswith("tag: "):
                ref = ref[len("tag: "):]
            if ref.endswith("/HEAD"):
                continue
            names.append(ref)
        commits.append(Commit(h, subject, author, age, tuple(parents.split()), tuple(names), body.strip(),
                              tree=tree, email=email, date=date, all_parents=tuple(parents.split())))
    # Parents beyond the limit are left out, so their lanes end there.
    known = {c.hash for c in commits}
    commits = [c._replace(parents=tuple(p for p in c.parents if p in known)) for c in commits]

    staged, changes = status(r)

    def load_files(h: str) -> List[Tuple[str, str, int, int]]:
        return files_of(r, h)

    return Data(branch, upstream, staged, changes, commits, head if head in known else "", load_files, repo,
                stashes(r), branches, picked, submodules(r), worktrees(r))


def submodules(r: Reader) -> Tuple[str, ...]:
    """The submodules' paths, as .gitmodules has them."""
    out = r.run("config", "--file", ".gitmodules", "--get-regexp", r"^submodule\..*\.path$")
    return tuple(line.split(" ", 1)[1] for line in out.splitlines() if " " in line)


def worktrees(r: Reader) -> Tuple[Tuple[str, str, bool], ...]:
    """(path, branch or short hash, this one) for each worktree, the main one first."""
    here = os.path.realpath(r.run("rev-parse", "--show-toplevel").strip() or ".")
    found, path, name = [], "", ""
    for line in r.run("worktree", "list", "--porcelain").splitlines() + [""]:
        if line.startswith("worktree "):
            path, name = line[len("worktree "):], ""
        elif line.startswith("branch "):
            name = line[len("branch "):].replace("refs/heads/", "", 1)
        elif line.startswith("HEAD ") and not name:
            name = line[len("HEAD "):][:8]
        elif not line and path:
            found.append((path, name, os.path.realpath(path) == here))
            path = ""
    return tuple(found)


def read_refs(r: Reader) -> Tuple[Tuple[str, str, bool], ...]:
    """Local branches, remote branches and tags, each newest first; the one
    checked out marked."""
    out = r.run("for-each-ref", "--sort=-committerdate", "--format=%(refname)\t%(HEAD)",
                "refs/heads", "refs/remotes", "refs/tags")
    found = {"local": [], "remote": [], "tag": []}
    for line in out.splitlines():
        ref, _, head = line.partition("\t")
        if ref.startswith("refs/heads/"):
            found["local"].append(("local", ref, head.strip() == "*"))
        elif ref.startswith("refs/remotes/") and not ref.endswith("/HEAD"):
            found["remote"].append(("remote", ref, False))
        elif ref.startswith("refs/tags/"):
            found["tag"].append(("tag", ref, False))
    found["local"].sort(key=lambda b: not b[2])     # the one checked out first
    return tuple(found["local"] + found["remote"] + found["tag"])


STASH_SUBJECT = re.compile(r"^(?:WIP on|On) ([^:]+): (.*)$", re.S)


def stashes(r: Reader) -> List[Commit]:
    """The stashes, newest first, as commits: the subject its message, the
    author the branch it was made on, refs its name (stash@{n}), parents the
    commit it was made from."""
    out = r.run("stash", "list", "--format=%H" + SEP + "%gd" + SEP + "%gs" + SEP + "%ar" + SEP + "%P" + END)
    found: List[Commit] = []
    for record in out.split(END):
        parts = record.strip("\n").split(SEP)
        if len(parts) < 5 or len(parts[0]) != 40:
            continue
        h, name, subject, age, parents = parts[:5]
        m = STASH_SUBJECT.match(subject)
        branch, message = (m.group(1), m.group(2)) if m else ("", subject)
        if subject.startswith("WIP on ") and " " in message:
            # git's own message, "<short hash> <subject>": the subject, marked WIP.
            message = "WIP: " + message.split(" ", 1)[1]
        found.append(Commit(h, message.strip(), branch, age, tuple(parents.split()[:1]), (name,)))
    return found


def status(r: Reader) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    out = r.run("status", "--porcelain=v1", "-z", "--untracked-files=all")
    staged: List[Tuple[str, str]] = []
    changes: List[Tuple[str, str]] = []
    items = out.split("\0")
    i = 0
    while i < len(items):
        item = items[i]
        i += 1
        if len(item) < 4:
            continue
        x, y, path = item[0], item[1], item[3:]
        if x in "RC":
            i += 1  # the name it had
        if x == "?":
            changes.append(("U", path))
            continue
        # every unmerged pair: both deleted, both added, and one side added,
        # deleted or changed against the other
        if x + y in ("DD", "AU", "UD", "UA", "DU", "AA", "UU"):
            changes.append(("C", path))
            continue
        if x != " ":
            staged.append(({"A": "A", "D": "D", "R": "R"}.get(x, "M"), path))
        if y != " ":
            changes.append(({"D": "D"}.get(y, "M"), path))
    return staged, changes


def files_of(r: Reader, h: str) -> List[Tuple[str, str, int, int]]:
    names = r.run("show", "--format=", "--name-status", "--first-parent", "-m", "--no-renames", h)
    stats = r.run("show", "--format=", "--numstat", "--first-parent", "-m", "--no-renames", h)
    letters = {}
    for line in names.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            letters[parts[-1]] = parts[0][:1]
    out = []
    for line in stats.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            a, d, path = parts
            out.append((letters.get(path, "M"), path, int(a) if a.isdigit() else 0, int(d) if d.isdigit() else 0))
    return out
