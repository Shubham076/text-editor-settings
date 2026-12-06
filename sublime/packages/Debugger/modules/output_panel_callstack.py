from __future__ import annotations
from typing import TYPE_CHECKING


from . import core, dap
from .output_panel import OutputPanel
from .settings import Settings

if TYPE_CHECKING:
	from .debugger import Debugger


class DashboardOutputPanel(OutputPanel):
	'''A panel drawn entirely by the live ui: the Call Stack / Variables and Breakpoints tabs

	`layout` picks what the panes hold (see `PanelUI.panes`). With `console_bar_position` at
	`bottom` every dashboard is an io panel whose one input strip holds the toolbar, below the
	panes, as the consoles do (`bottom_bar`).
	'''

	def __init__(self, debugger: Debugger, layout: str, panel_name: str, name: str, bottom_bar: bool = False) -> None:
		self.body = None
		# a dashboard has nothing to select, so the selection is cleared as it changes
		super().__init__(debugger, panel_name, name, show_tabs_top=True, lock_selection=True, unlisted=True, dashboard=True,
			bottom_bar=bottom_bar, layout=layout)
		self.layout = layout
		self.on_input = core.Event[str]()
		self.on_navigate = core.Event[dap.SourceLocation]()
		self.body = self.tabs_phantom.live
		self.update_settings()

	def update_settings(self):
		super().update_settings()
		if self.body:
			# the anchors of the phantoms are text, so they are made as small as text gets
			for key, value in {'margin': 0, 'line_padding_top': 0, 'line_padding_bottom': 0, 'font_size': 2}.items():
				self.view.settings().set(key, value)
			self.body.invalidate()


def toolbar_in_strip() -> bool:
	return Settings.console_bar_position == 'bottom'


class CallstackOutputPanel(DashboardOutputPanel):
	'''The Call Stack / Variables tab: the call stack beside the variables of the selected frame'''

	def __init__(self, debugger: Debugger) -> None:
		super().__init__(debugger, 'debugger', 'Debugger Callstack', 'Debugger', bottom_bar=toolbar_in_strip())


class BreakpointsOutputPanel(DashboardOutputPanel):
	def __init__(self, debugger: Debugger) -> None:
		super().__init__(debugger, 'breakpoints', 'Debugger Breakpoints', 'Breakpoints', bottom_bar=toolbar_in_strip())
