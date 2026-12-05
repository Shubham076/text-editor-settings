"""
ACP: a chat panel for agents that speak the Agent Client Protocol.

    ctrl+\\          toggle the ACP panel
    ctrl+shift+\\    add the selection (or the file) to the context
    alt+t           pick a thread, or start a new one

For now the panel runs on dummy data (core/dummy.py): the UI comes first.
The code is in core/: chat.py (the panel, its commands and listener),
render.py (the phantom's HTML), colors.py (colors from the color scheme),
dummy.py (threads, models, a fake agent).
"""
import sys

# Sublime reloads this file when it is saved, not the modules under core/:
# drop them so the imports below read them again.
for _name in [m for m in sys.modules if m.startswith(__package__ + ".core")]:
    del sys.modules[_name]

from .core.chat import *  # noqa: F401, F403, E402


def plugin_loaded() -> None:
    from .core import chat
    chat.watch_theme()


def plugin_unloaded() -> None:
    from .core import chat
    chat.unwatch_theme()
