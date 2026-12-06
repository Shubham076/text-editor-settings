"""
The Git package: rhun's Git tab in Sublime Text.

    Git: Open History      the history, its graph, and the panel with the changes
    Git: Changes           what is changed and not staged, file by file
    Git: Staged Changes    what is staged

The code is in core/: history.py (the tab), diff.py (the Changes tab),
data.py (reading the repository), actions.py (what the buttons do),
merge.py (the Merge tab), blame.py (the inline blame and a file's history),
drawn.py (icons and the graph), runner.py (running git).
"""
import sys

import sublime

# Sublime reloads this file when it is saved, not the modules under core/:
# drop them so the imports below read them again.
for _name in [m for m in sys.modules if m.startswith(__package__ + ".core")]:
    del sys.modules[_name]

from .core.history import *  # noqa: F401, F403, E402
from .core.diff import *  # noqa: F401, F403, E402
from .core.merge import *  # noqa: F401, F403, E402
from .core.blame import *  # noqa: F401, F403, E402


def plugin_loaded() -> None:
    from .core import scheme, history
    scheme.watch()
    # Git tabs a restored session brought back, with nothing behind them.
    sublime.set_timeout(history.close_leftovers, 300)


def plugin_unloaded() -> None:
    from .core import scheme
    scheme.unwatch()
