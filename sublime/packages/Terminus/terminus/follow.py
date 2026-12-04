"""A terminal in a panel follows the folder of its window

A panel belongs to the window and not to the project, so Quick Switch Project (or opening
another folder in the window) left every terminal open with its shell still in the folder of
the project that was switched away from. Nothing tells a plugin that the folders of a window
changed, so the poll of the tab strip (`tabs.poll`) asks here twice a second.

Each terminal remembers the folder it is in step with. When the first folder of the window
is no longer that one, a shell that sits at its prompt is sent a `cd` to the new folder. A
terminal that has a program running is left alone, and follows once the program is done and
the shell has its prompt back. The `follow_project_folder` setting turns this off.
"""

import os
import shlex

import sublime

from .const import EXEC_PANEL
from .terminal import Terminal


# on the terminal view: the folder of the window the terminal was last in step with
FOLDER_KEY = "terminus_view.followed_folder"

SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ksh", "mksh", "tcsh", "csh", "nu", "xonsh", "elvish"}


def enabled():
    return sublime.load_settings("Terminus.sublime-settings").get("follow_project_folder", True)


def folder_of(window):
    folders = window.folders()
    return folders[0] if folders else None


def at_prompt(terminal):
    """
    Whether the terminal runs a shell that is waiting at its prompt: the shell leads the
    foreground process group of its tty only while nothing it started is running there
    """
    process = terminal.process
    try:
        if not process.isalive():
            return False
        argv = getattr(process, "argv", None) or [""]
        if os.path.basename(argv[0]).lstrip("-") not in SHELLS:
            return False
        return os.tcgetpgrp(process.fd) == process.pid
    except Exception:
        # no process groups on Windows, and a pty that just closed
        return False


def change_directory(terminal, view, folder):
    # ^U drops what was typed at the prompt and not sent; the space keeps the line out of
    # the history of a shell that is set up to leave such lines out
    terminal.send_string("\x15 cd {}\n".format(shlex.quote(folder)))
    settings = view.settings()
    settings.set("result_base_dir", folder)
    args = settings.get("terminus_view.args")
    if isinstance(args, dict) and "cwd" in args:
        # a terminal that is started again after a restart opens in the folder it was last in
        args["cwd"] = folder
        settings.set("terminus_view.args", args)


def check(window, items):
    """Sends the terminals of `window`, as (panel name, view), after the folder of the window"""
    if not enabled():
        return
    folder = folder_of(window)
    if not folder or not os.path.isdir(folder):
        return
    for name, view in items:
        if name == EXEC_PANEL:
            continue
        settings = view.settings()
        followed = settings.get(FOLDER_KEY)
        if followed == folder:
            continue
        if followed is None:
            # first seen: it was opened where it was asked to be opened
            settings.set(FOLDER_KEY, folder)
            continue
        terminal = Terminal.from_id(view.id())
        if not terminal or not at_prompt(terminal):
            continue
        change_directory(terminal, view, folder)
        settings.set(FOLDER_KEY, folder)
