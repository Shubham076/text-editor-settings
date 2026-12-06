from __future__ import annotations
from typing import Any, Callable

from .session import Session

from .. import core
from .. import ui
from . import api

import sublime
import os

from .breakpoint import Breakpoint


# note: Breakpoint lines are 1 based (sublime lines are 0 based)
class SourceBreakpoint(Breakpoint):
	next_id = 0

	def __init__(self, breakpoints: SourceBreakpoints, file: str, line: int, column: int | None, enabled: bool):
		super().__init__()

		SourceBreakpoint.next_id += 1
		self.id = SourceBreakpoint.next_id
		self.region_name = 'debugger.bp{}'.format(self.id)
		self.phantoms: list[SourceBreakpointGutterPhantom] = []

		self.dap = api.SourceBreakpoint(line, column, None, None, None)
		self._file = file
		self.enabled = enabled
		# gone after the first time the program stops at it: for a place to get to once
		self.remove_once_hit = False
		self.breakpoints = breakpoints

	@property
	def tag(self):
		if self.column:
			return '{}:{}'.format(self.line, self.column)
		return str(self.line)

	@property
	def name(self):
		return os.path.basename(self._file)

	@property
	def file(self):
		return self._file

	@property
	def line(self):
		if self._result and self._result.line:
			return self._result.line
		return self.dap.line

	@property
	def column(self):
		if self._result and self._result.column:
			return self._result.column
		return self.dap.column

	def into_json(self) -> core.JSON:
		return core.JSON(
			{
				'file': self.file,
				'line': self.dap.line,
				'column': self.dap.column,
				'enabled': self.enabled,
				'condition': self.dap.condition,
				'logMessage': self.dap.logMessage,
				'hitCondition': self.dap.hitCondition,
				'removeOnceHit': self.remove_once_hit,
			}
		)

	@staticmethod
	def from_json(breakoints: SourceBreakpoints, json: core.JSON):
		file = json['file']
		line = json['line']
		column = json.get('column')
		enabled = json['enabled']
		breakpoint = SourceBreakpoint(breakoints, file, line, column, enabled)
		breakpoint.dap.condition = json['condition']
		breakpoint.dap.logMessage = json['logMessage']
		breakpoint.dap.hitCondition = json['hitCondition']
		breakpoint.remove_once_hit = bool(json.get('removeOnceHit'))
		return breakpoint

	@property
	def image(self):
		if not self.enabled:
			return ui.Images.shared.dot_disabled
		if not self.verified:
			return ui.Images.shared.dot_emtpy
		if self.dap.logMessage:
			return ui.Images.shared.dot_log
		if self.dap.condition or self.dap.hitCondition:
			return ui.Images.shared.dot_expr
		return ui.Images.shared.dot

	@property
	def kind(self):
		'''What it does when the program gets there: `log` prints and goes on, `condition` stops when its condition or hit count holds, `plain` stops'''
		if self.dap.logMessage:
			return 'log'
		if self.dap.condition or self.dap.hitCondition:
			return 'condition'
		return 'plain'

	@property
	def gutter_icon(self):
		'''The mark in the gutter, the same three as in the breakpoints tab: a dot, a dot with an equals sign, a diamond

		The dot is Sublime's own `circle`; the other two are images of this package drawn to its size
		(`modules/ui/icons.py`). Disabled or not yet verified, a breakpoint keeps its shape: the colour
		of its scope says that it is off.
		'''
		if self.kind == 'log':
			return core.package_path_relative('contributes/Images/gutter/logpoint.png')
		if self.kind == 'condition':
			return core.package_path_relative('contributes/Images/gutter/condition.png')
		return 'circle'

	def scope(self):
		'''The scope the markers take their colour from, in the gutter and inline at a column

		`region.redish.debugger`: colour schemes that colour the debugger's regions do so under that
		name, and the rest inherit it from their `region.redish` rule.
		'''
		return 'region.redish.debugger' if self.enabled else 'comment'

	def update_views(self):
		for phantom in self.phantoms:
			phantom.render()

	def add_to_view(self, view: sublime.View):
		for phantom in self.phantoms:
			if phantom.view.id() == view.id():
				phantom.render()
				return

		def show_edit_menu():
			self.breakpoints.edit(self).run()

		self.phantoms.append(SourceBreakpointGutterPhantom(self, view, show_edit_menu))

	def clear_views(self):
		for phantom in self.phantoms:
			phantom.dispose()
		self.phantoms = []

	def __lt__(self, other: SourceBreakpoint):
		return (self.file, self.line, self.column or 0) < (other.file, other.line, other.column or 0)


class SourceBreakpointGutterPhantom:
	def __init__(self, breakpoint: SourceBreakpoint, view: sublime.View, on_click_inline: Callable[[], None]):
		self.breakpoint = breakpoint
		self.view = view
		self.disposed = False
		self.column_phantom: ui.RawPhantom | None = None
		self.on_click_inline = on_click_inline
		self.render()

	@core.run
	async def render(self):
		# Occasionally when opening a view it will not be loaded before this stuff is executed (probably depends on how long the os takes loading the file)
		# If it does happen the breakpoint will not appear until the user activates the view and we refresh breakpoints
		await core.wait_for_view_to_load(self.view)

		if self.disposed:
			return

		self.clear()

		line = self.breakpoint.line
		column = self.breakpoint.column

		line_start_point = self.view.text_point(line - 1, 0)
		self.view.add_regions(self.breakpoint.region_name, [sublime.Region(line_start_point)], scope=self.breakpoint.scope(), icon=self.breakpoint.gutter_icon, flags=sublime.HIDDEN)

		if column and self.breakpoint.dap.column:
			column_point = self.view.text_point(line - 1, column - 1)
			self.column_phantom = ui.RawPhantom(self.view, sublime.Region(column_point), self.column_html(), on_navigate=lambda _: self.on_click_inline())

	# the inline marker of a column breakpoint, per kind: a disc like the gutter's circle, a disc in
	# a ring for a conditional one, a diamond for a logpoint, a ring while unverified
	COLUMN_GLYPHS = {'plain': '●', 'condition': '◉', 'log': '◆', 'unverified': '○'}

	def column_html(self) -> str:
		'''The inline marker of a column breakpoint: the gutter marker's shape, in the gutter marker's colour

		Sublime tints the gutter icon from the breakpoint's scope, whose colour is the scheme's
		`--redish`, and keeps it current when the scheme changes. The marker in the text is minihtml,
		which cannot tint an image, so it is a glyph coloured with that same variable rather than a
		bitmap drawn in a colour read once: it follows the scheme the way the gutter does. A disabled
		breakpoint is dimmed like the gutter's comment-coloured icon. Sized from the line height so
		it sits in the text like the icon sits in the gutter.
		'''
		breakpoint = self.breakpoint
		glyph = self.COLUMN_GLYPHS['unverified' if breakpoint.enabled and not breakpoint.verified else breakpoint.kind]
		colour = 'var(--redish)' if breakpoint.enabled else 'color(var(--foreground) alpha(0.45))'
		size = max(8, int(round(self.view.line_height() * 0.5)))
		return '''
			<body id="debugger">
				<style>a {{ text-decoration: none; color: {}; font-size: {}px; padding-right: 0.25rem; }}</style>
				<a href="">{}</a>
			</body>
		'''.format(colour, size, glyph)

	def clear(self):
		self.view.erase_regions(self.breakpoint.region_name)
		if self.column_phantom:
			self.column_phantom.dispose()
			self.column_phantom = None

	def dispose(self):
		self.clear()
		self.disposed = True


class SourceBreakpoints:
	def __init__(self):
		self.breakpoints: list[SourceBreakpoint] = []
		self.on_updated = core.Event[SourceBreakpoint]()
		self.on_send = core.Event[SourceBreakpoint]()

		self.sync_dirty_scheduled = False
		self.dirty_views: dict[int, sublime.View] = {}

	def __iter__(self):
		return iter(self.breakpoints)

	def into_json(self) -> list[Any]:
		return list(map(lambda b: b.into_json(), self.breakpoints))

	def load_json(self, json: list[Any]):
		self.breakpoints = list(map(lambda j: SourceBreakpoint.from_json(self, j), json))
		self.breakpoints.sort()
		self.add_breakpoints_to_current_view()

	def clear_breakpoint_result(self, session: Session):
		for breakpoint in self.breakpoints:
			if breakpoint.clear_breakpoint_result(session):
				self.updated(breakpoint, send=False)

	def set_breakpoint_result(self, breakpoint: SourceBreakpoint, session: Session, result: api.Breakpoint):
		breakpoint.set_breakpoint_result(session, result)
		self.updated(breakpoint, send=False)

	def updated(self, breakpoint: SourceBreakpoint, send: bool = True):
		breakpoint.update_views()
		self.on_updated(breakpoint)
		if send:
			self.on_send(breakpoint)

	def dispose(self):
		for bp in self.breakpoints:
			bp.clear_views()

	def edit(self, breakpoint: SourceBreakpoint, index=4):
		def set_log(value: str):
			breakpoint.dap.logMessage = value or None
			self.updated(breakpoint)
			self.edit(breakpoint, index=0).run()

		def set_condition(value: str):
			breakpoint.dap.condition = value or None
			self.updated(breakpoint)
			self.edit(breakpoint, index=1).run()

		def set_hit_condition(value: str):
			breakpoint.dap.hitCondition = value or None
			self.updated(breakpoint)
			self.edit(breakpoint, index=2).run()

		def toggle_enabled():
			self.toggle_enabled(breakpoint)
			self.edit(breakpoint, index=3).run()

		def remove():
			self.remove(breakpoint)

		return ui.InputList('Edit Breakpoint in {} @ {}'.format(breakpoint.name, breakpoint.tag), index=index)[
			ui.InputListItemCheckedText(
				set_log,
				'Log',
				'Message to log, expressions within {} are interpolated',
				breakpoint.dap.logMessage,
			),
			ui.InputListItemCheckedText(
				set_condition,
				'Condition',
				'Breaks when expression is true',
				breakpoint.dap.condition,
			),
			ui.InputListItemCheckedText(
				set_hit_condition,
				'Count',
				'Breaks when hit count condition is met',
				breakpoint.dap.hitCondition,
			),
			ui.InputListItemChecked(
				toggle_enabled,
				breakpoint.enabled,
				'Enabled',
				'Enabled',
			),
			ui.InputListItem(remove, 'Remove'),
		]

	def set_logpoint(self, file: str, line: int, message: str) -> SourceBreakpoint | None:
		'''Makes the line a logpoint that prints `message`, a breakpoint that is already there becomes one'''
		if not message:
			return None

		if not self.get_breakpoints_on_line(file, line):
			self.add_breakpoint(file, line)

		breakpoint = self.get_breakpoints_on_line(file, line)[0]
		breakpoint.dap.logMessage = message
		self.updated(breakpoint)
		return breakpoint

	def add_logpoint(self, file: str, line: int):
		'''Asks for what to print at a line and makes the line a logpoint

		A logpoint could only be made by editing a breakpoint and filling in its `Log`, which nothing
		on screen says. This is the same thing by its own name. The line gets nothing until there is
		a message: giving up on the question leaves the file as it was.
		'''
		existing = self.get_breakpoints_on_line(file, line)
		initial = existing[0].dap.logMessage if existing else None

		return ui.InputText(
			lambda message: self.set_logpoint(file, line, message.strip()),
			'Message to log, expressions within {} are interpolated: user is {name}',
			initial,
		).run()

	def toggle_file_line(self, file: str, line: int):
		bps = self.get_breakpoints_on_line(file, line)
		if bps:
			for bp in bps:
				self.remove(bp)
		else:
			self.add_breakpoint(file, line)

	def edit_breakpoints(self, source_breakpoints: list[SourceBreakpoint]):
		if not source_breakpoints:
			return

		if len(source_breakpoints) == 1:
			self.edit(source_breakpoints[0]).run()
			return

		items: list[ui.InputListItem] = []
		for breakpoint in source_breakpoints:
			items.append(
				ui.InputListItem(
					self.edit(breakpoint),
					'Breakpoint @ {}'.format(breakpoint.tag),
				)
			)

		ui.InputList('Edit breakpoint')[items].run()

	# todo: fix... this is going to trigger a ton of breakpoint requests if the debugger is active
	def remove_all(self):
		while self.breakpoints:
			self.remove(self.breakpoints[0])

	def remove(self, breakpoint: SourceBreakpoint):
		breakpoint.clear_views()
		self.breakpoints.remove(breakpoint)
		self.updated(breakpoint)

	def toggle_enabled(self, breakpoint: SourceBreakpoint):
		breakpoint.enabled = not breakpoint.enabled
		self.updated(breakpoint)

	def toggle_remove_once_hit(self, breakpoint: SourceBreakpoint):
		# nothing to send: the adapter is not told, the debugger removes it when it is hit
		breakpoint.remove_once_hit = not breakpoint.remove_once_hit
		self.updated(breakpoint, send=False)

	def remove_hit(self, session: Session, ids: list[int] | None, file: str | None, line: int | None) -> list[SourceBreakpoint]:
		'''Removes the breakpoints marked `remove_once_hit` that `session` stopped at, and returns them

		Which were hit is what the adapter said (`ids`, the ids it gave them when they were set).
		An adapter that does not say is taken to have stopped at the ones on the line of its top frame.
		'''
		def hit(breakpoint: SourceBreakpoint):
			if not breakpoint.remove_once_hit or not breakpoint.enabled or breakpoint.dap.logMessage:
				return False
			if ids:
				result = breakpoint._results.get(session)
				return bool(result) and result.id is not None and result.id in ids
			return bool(file) and line is not None and breakpoint.line == line and os.path.normcase(os.path.realpath(breakpoint.file)) == os.path.normcase(os.path.realpath(file))

		removed = [breakpoint for breakpoint in self.breakpoints if hit(breakpoint)]
		for breakpoint in removed:
			self.remove(breakpoint)
		return removed

	def toggle(self, file: str, line: int, column: int | None = None):
		breakpoint = self.get_breakpoint(file, line, column)
		if breakpoint:
			self.remove(breakpoint)
		else:
			self.add_breakpoint(file, line, column)

	def breakpoints_for_file(self, file: str) -> list[SourceBreakpoint]:
		r = list(filter(lambda b: b.file == file, self.breakpoints))
		return r

	def breakpoints_per_file(self) -> dict[str, list[SourceBreakpoint]]:
		bps: dict[str, list[SourceBreakpoint]] = {}
		for breakpoint in self.breakpoints:
			if breakpoint.file in bps:
				bps[breakpoint.file].append(breakpoint)
			else:
				bps[breakpoint.file] = [breakpoint]
		return bps

	def get_breakpoint(self, file: str, line: int, column: int | None = None):
		for b in self.breakpoints:
			if b.file == file and b.line == line and b.column == column:
				return b
		return None

	def get_breakpoints_on_line(self, file: str, line: int) -> list[SourceBreakpoint]:
		r = list(filter(lambda b: b.file == file and b.line == line, self.breakpoints))
		return r

	def add_breakpoint(self, file: str, line: int, column: int | None = None):
		# ensure we don't add a breakpoint that is at the same location
		# note: compare to the uderlying dap module since breakpoint.line/column reflect the actual location of the breakpoint
		# after it has been verified
		for breakpoint in self.breakpoints:
			if breakpoint.file == file and breakpoint.dap.line == line and breakpoint.dap.column == column:
				return

		breakpoint = SourceBreakpoint(self, file, line, column, True)
		self.breakpoints.append(breakpoint)
		self.breakpoints.sort()
		self.updated(breakpoint)
		self.add_breakpoints_to_current_view()
		return breakpoint

	def add_breakpoints_to_current_view(self):
		view = sublime.active_window().active_view()
		if view:
			self.sync_from_breakpoints(view)

	def invalidate(self, view: sublime.View):
		if view.file_name() is None:
			return

		if not self.sync_dirty_scheduled:
			core.timer(self.sync_invalidated_views, 1, False)
			self.sync_dirty_scheduled = True

		self.dirty_views[view.id()] = view

	def sync_invalidated_views(self):
		self.sync_dirty_scheduled = False
		for view in self.dirty_views.values():
			self.sync_from_view(view)

	# changes the data model to match up with the view regions
	# adds any breakpoints found in the data model that are not found on the view
	def sync_from_view(self, view: sublime.View):
		file = view.file_name()
		if not file:
			return

		for b in self.breakpoints:
			if b.file != file:
				continue
			identifier = b.region_name
			regions = view.get_regions(identifier)
			if len(regions) == 0:
				b.add_to_view(view)
			else:
				line = view.rowcol(regions[0].a)[0] + 1
				if line != b.line:
					b.dap.line = line
					self.updated(b, send=False)

	# moves the view regions to match up with the data model
	def sync_from_breakpoints(self, view: sublime.View):
		file = view.file_name()
		for breakpoint in self.breakpoints:
			if breakpoint.file != file:
				continue
			breakpoint.add_to_view(view)
