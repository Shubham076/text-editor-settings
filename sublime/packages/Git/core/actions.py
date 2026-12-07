"""
What the buttons do: git in the background, then the Git tab and the Changes
tab read the repository again.  Anything that throws work away asks first.
"""
from __future__ import annotations
import os
from typing import Callable, List, Optional

import sublime

from .runner import Git, GitError


def refresh(window: sublime.Window, repo: str) -> None:
    """Read the repository again for both tabs of `window`."""
    from .data import read_repo
    from . import history, diff
    data = read_repo(window, repo)
    if data is None:
        return

    def apply() -> None:
        c = history.controllers.get(window.id())
        if c and c.history.is_valid():
            c.set_data(data, keep=True)
        diff.refresh_all(window)
    sublime.set_timeout(apply)


def run(window: sublime.Window, repo: str, steps: Callable[[Git], Optional[str]], busy: str = "") -> None:
    """`steps` in the background; what it returns, or its error, goes to the status bar."""
    if busy:
        sublime.status_message(busy)

    def go() -> None:
        git = Git(repo)
        try:
            msg = steps(git)
        except GitError as e:
            msg = str(e).splitlines()[-1] if str(e) else "git failed"
            sublime.set_timeout(lambda: sublime.error_message("Git: " + str(e)))
        if msg:
            sublime.status_message(msg)
        refresh(window, repo)
    sublime.set_timeout_async(go)


def stage(window: sublime.Window, repo: str, paths: List[str]) -> None:
    run(window, repo, lambda g: g.run("add", "-A", "--", *paths, check=True) and None)


def unstage(window: sublime.Window, repo: str, paths: List[str]) -> None:
    def steps(g: Git) -> None:
        if g.run("rev-parse", "--verify", "-q", "HEAD").strip():
            g.run("reset", "-q", "HEAD", "--", *paths, check=True)
        else:
            g.run("rm", "--cached", "-q", "-r", "--", *paths, check=True)
    run(window, repo, steps)


def stage_all(window: sublime.Window, repo: str) -> None:
    run(window, repo, lambda g: g.run("add", "-A", check=True) and None)


def unstage_all(window: sublime.Window, repo: str) -> None:
    def steps(g: Git) -> None:
        if g.run("rev-parse", "--verify", "-q", "HEAD").strip():
            g.run("reset", "-q", check=True)
        else:
            g.run("rm", "--cached", "-q", "-r", ".", check=True)
    run(window, repo, steps)


def discard(window: sublime.Window, repo: str, paths: List[str], untracked: List[str]) -> None:
    """Throw away the changes to `paths` that are not staged; `untracked` are deleted."""
    names = ", ".join((paths + untracked)[:3]) + (" and {} more".format(len(paths) + len(untracked) - 3)
                                                   if len(paths) + len(untracked) > 3 else "")
    what = "Discard the changes to {}?".format(names)
    if untracked:
        what += "\n\nNew files are deleted."
    if not sublime.ok_cancel_dialog(what + "\n\nThis cannot be undone.", "Discard"):
        return

    def steps(g: Git) -> None:
        if paths:
            g.run("checkout", "--", *paths, check=True)
        if untracked:
            g.run("clean", "-f", "-q", "--", *untracked, check=True)
    run(window, repo, steps)


def discard_all(window: sublime.Window, repo: str) -> None:
    if not sublime.ok_cancel_dialog(
            "Discard every change that is not staged?\n\nNew files are deleted. This cannot be undone.", "Discard all"):
        return

    def steps(g: Git) -> None:
        g.run("checkout", "--", ".", check=True)
        g.run("clean", "-f", "-d", "-q", check=True)
    run(window, repo, steps)


def reset_all(window: sublime.Window, repo: str) -> None:
    if not sublime.ok_cancel_dialog(
            "Reset all changes?\n\nEvery tracked file, staged or not, goes back to how HEAD has it. "
            "New files stay. This cannot be undone.", "Reset all"):
        return
    run(window, repo, lambda g: g.run("reset", "--hard", "-q", check=True) and None)


def apply_patch(window: sublime.Window, repo: str, patch: str, how: str) -> None:
    """A hunk: "stage" it, "unstage" it, or "restore" it (throw it away, without asking)."""
    args = {"stage": ["--cached"], "unstage": ["--cached", "-R"], "restore": ["-R"]}[how]
    run(window, repo, lambda g: g.run("apply", *args, "--recount", "--whitespace=nowarn", "-", stdin=patch,
                                      check=True) and None)


def commit(window: sublime.Window, repo: str) -> None:
    git = Git(repo)
    staged = git.run("diff", "--cached", "--name-only").strip()
    changed = git.run("status", "--porcelain").strip()
    if not changed:
        sublime.status_message("Nothing to commit")
        return
    everything = not staged
    if everything and not sublime.ok_cancel_dialog("Nothing is staged.\n\nCommit all changes?", "Commit all"):
        return

    def done(message: str) -> None:
        if not message.strip():
            return

        def steps(g: Git) -> str:
            if everything:
                g.run("add", "-A", check=True)
            g.run("commit", "-q", "-F", "-", stdin=message.strip() + "\n", check=True)
            return "Committed"
        run(window, repo, steps)
    window.show_input_panel("Commit message:", "", done, None, None)


def stash_push(window: sublime.Window, repo: str) -> None:
    """Every change, new files too, put away under a message."""
    if not Git(repo).run("status", "--porcelain").strip():
        sublime.status_message("Nothing to stash")
        return

    def done(message: str) -> None:
        def steps(g: Git) -> str:
            args = ["stash", "push", "--include-untracked"]
            if message.strip():
                args += ["-m", message.strip()]
            g.run(*args, check=True)
            return "Stashed"
        run(window, repo, steps)
    window.show_input_panel("Stash message:", "", done, None, None)


def stash_paths(window: sublime.Window, repo: str, paths: List[str]) -> None:
    """The changes to `paths` only (new files among them too) put away under a message."""
    def done(message: str) -> None:
        def steps(g: Git) -> str:
            args = ["stash", "push", "--include-untracked"]
            if message.strip():
                args += ["-m", message.strip()]
            g.run(*args, "--", *paths, check=True)
            return "Stashed {} file{}".format(len(paths), "" if len(paths) == 1 else "s")
        run(window, repo, steps)
    window.show_input_panel("Stash message:", "", done, None, None)


def stash(window: sublime.Window, repo: str, what: str, name: str, message: str = "") -> None:
    """Pop, apply or drop the stash `name` (stash@{n}); drop asks first."""
    if what == "drop" and not sublime.ok_cancel_dialog(
            "Drop {}?\n\n{}\n\nIts changes are gone for good.".format(name, message), "Drop"):
        return

    def steps(g: Git) -> str:
        g.run("stash", what, "-q", name, check=True)
        return {"pop": "Popped ", "apply": "Applied ", "drop": "Dropped "}[what] + name
    run(window, repo, steps)


def remote(window: sublime.Window, repo: str, what: str) -> None:
    def steps(g: Git) -> str:
        if what == "push":
            branch = g.run("rev-parse", "--abbrev-ref", "HEAD").strip()
            upstream = g.run("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}").strip()
            if upstream and not upstream.startswith("fatal"):
                g.run("push", check=True)
            else:
                g.run("push", "-u", "origin", branch, check=True)
            return "Pushed"
        if what == "pull":
            g.run("pull", "--ff-only", check=True)
            return "Pulled"
        g.run("fetch", "--all", "--prune", check=True)
        return "Fetched"
    run(window, repo, steps, busy={"push": "Pushing…", "pull": "Pulling…", "fetch": "Fetching…"}[what])


def open_file(window: sublime.Window, repo: str, path: str, line: int = 0) -> None:
    full = os.path.join(repo, path)
    window.open_file("{}:{}".format(full, line) if line else full, sublime.ENCODED_POSITION if line else 0)
