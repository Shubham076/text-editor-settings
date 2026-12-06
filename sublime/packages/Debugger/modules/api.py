'''What other packages may ask the debugger

Another package reads this module from `sys.modules`, where it is whenever the debugger is
loaded, so that it works without the debugger as well:

	api = sys.modules.get('Debugger.modules.api')
	debugging = bool(api and api.active_session_count(window))
'''

from __future__ import annotations

import sublime


def active_session_count(window: sublime.Window | None = None) -> int:
	'''How many debug sessions there are, in `window` or in every window

	A session is counted from when it is started until it has ended, running or stopped. The
	sessions of a compound, and the children an adapter starts, are one each.
	'''
	from .debugger import Debugger

	if window is not None:
		debugger = Debugger.get(window)
		return len(debugger.sessions) if debugger else 0
	return sum(len(debugger.sessions) for debugger in Debugger.debuggers())
