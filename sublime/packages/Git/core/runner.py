"""
Running git: in the repository of a window (its active file's, else its
first folder's), output as text, errors as GitError.
"""
from __future__ import annotations
import os
import subprocess
from typing import Optional

import sublime


class GitError(Exception):
    pass


def _startupinfo():
    if os.name == "nt":
        info = subprocess.STARTUPINFO()  # type: ignore[attr-defined]
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW  # type: ignore[attr-defined]
        return info
    return None


def toplevel(path: str) -> Optional[str]:
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=folder, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, startupinfo=_startupinfo(), timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.decode("utf-8", "replace").strip() or None


def repo_for_window(window: sublime.Window) -> Optional[str]:
    view = window.active_view()
    candidates = []
    if view:
        repo = view.settings().get("git_tab.repo")
        if repo:
            return repo
        if view.file_name():
            candidates.append(view.file_name())
    candidates += window.folders()
    for c in candidates:
        repo = toplevel(c)
        if repo:
            return repo
    return None


class Git:
    def __init__(self, repo: str) -> None:
        self.repo = repo

    def run(self, *args: str, stdin: Optional[str] = None, check: bool = False) -> str:
        env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
        try:
            out = subprocess.run(["git", *args], cwd=self.repo, input=stdin.encode("utf-8") if stdin is not None else None,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                 startupinfo=_startupinfo(), timeout=120)
        except (OSError, subprocess.SubprocessError) as e:
            if check:
                raise GitError(str(e))
            return ""
        if check and out.returncode != 0:
            raise GitError(out.stderr.decode("utf-8", "replace").strip() or "git {} failed".format(args[0]))
        return out.stdout.decode("utf-8", "replace")
