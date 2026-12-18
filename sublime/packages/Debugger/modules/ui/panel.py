from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

import sublime

from .. import core
from ..settings import Settings
from ..views.session_scope import SessionScope
from .breakpoints import BreakpointsPane
from .callstack import CallstackPane
from .renderer import Renderer
from .state import TreeData, ViewState
from .style import PANE_PAD, STACK_MIN, STACK_SHARE, TABS_HEIGHT, TOOLBAR
from .toolbar import Toolbar
from .variables import VariablesPane
from .view_settings import ViewSettings

if TYPE_CHECKING:
	from ..output_panel import OutputPanel


ABOVE_LINE = 3

# The buffer a dashboard draws its phantoms into, one anchor point per phantom: the toolbar's two
# cells at 0 and 1 (one line), the tab row at 2, the panes at 3 and 4 (one line, side by side)
ANCHORS = ' \n\n  \n'


class PanelUI(Renderer):
	def __init__(self, panel: OutputPanel, view: sublime.View, body=False, header_view: sublime.View | None = None, layout='debugger'):
		self.panel = panel
		self.backend = panel.debugger
		self.window = panel.window
		self.view = view
		self.body = body
		# Which dashboard a body panel draws, and the tab it answers to: `debugger` (call stack
		# beside variables) or `breakpoints`. Ignored for output panels.
		self.layout = layout
		# When set, the header is drawn into this fixed strip (an io panel's input view) below the
		# output instead of above the output's first line, so it stays put while the output scrolls.
		self.header_view = header_view
		self.anchor_text = ANCHORS
		self.tabs_anchor, self.panes_anchor = 2, 3
		self.header_height = 0
		self.closed = False
		self.handlers = {}
		self.generation = 0
		self.signature = None
		self.queued = False
		self.state = ViewState(tab=layout if body else 'console')
		self.scope = SessionScope(self.backend, active_only=Settings.session_panels)
		self.tree = TreeData(self)
		self.toolbar = Toolbar(self)
		self.breakpoints = BreakpointsPane(self)
		self.callstack = CallstackPane(self)
		self.variables = VariablesPane(self)
		self.handles = []
		settings = {
			'font_size': 2, 'margin': 0, 'gutter': False, 'line_numbers': False,
			'word_wrap': False, 'draw_white_space': 'none', 'draw_unicode_white_space': 'none',
			'draw_indent_guides': False, 'highlight_line': False, 'scroll_past_end': False,
			'line_padding_top': 0, 'line_padding_bottom': 0, 'auto_complete': False,
		} if body else {}
		self.view_settings = ViewSettings(view, settings)
		if body:
			view.set_read_only(False)
			core.edit(view, lambda edit: view.replace(edit, sublime.Region(0, view.size()), self.anchor_text))
			view.set_read_only(True)
			view.sel().clear()
		self.phantoms = sublime.PhantomSet(header_view or view, 'debugger.live_ui')
		# With the toolbar in the strip below, what goes on the view itself, the tab row above the
		# output or a dashboard's tab row and panes, has a phantom set of its own
		self.view_phantoms = sublime.PhantomSet(view, 'debugger.live_ui.view') if header_view else None
		data_events = (self.backend.on_session_added, self.backend.on_session_removed,
			self.backend.on_session_updated, self.backend.on_session_active,
			self.backend.on_session_threads_updated, self.backend.on_session_variables_updated,
			self.backend.on_session_thread_or_frame_updated, self.backend.project.on_updated)
		for event in data_events:
			self.handles.append(event.add(self.reset_data if body else self.invalidate))
		if body:
			self.handles.append(self.backend.on_session_removed.add(self.forget_expanded_variables))
		for event in (self.backend.on_output_panels_updated, self.backend.on_project_or_settings_updated, self.backend.watch.on_updated,
			self.backend.breakpoints.source.on_updated, self.backend.breakpoints.filters.on_updated,
			self.backend.breakpoints.function.on_updated, self.backend.breakpoints.data.on_updated):
			self.handles.append(event.add(self.invalidate))
		# the tasks button of the bar is lit while a task runs, and one that has no tab of its own
		# starts and ends without any panel changing
		tasks = getattr(self.backend, 'tasks', None)
		for event in (tasks.added, tasks.updated, tasks.removed) if tasks else ():
			self.handles.append(event.add(self.invalidate))
		self.invalidate()
		sublime.set_timeout(self.poll, 250)

	@property
	def active_session(self):
		return self.scope.current

	def reset_data(self, *args):
		"""A step or a frame change: fetched children and per-object state go, what the user opened stays (by name path)"""
		self.tree.reset()
		self.variables.reset()
		self.callstack.collapsed_threads.clear()
		self.state.expanded = {key for key in self.state.expanded if isinstance(key, str)}
		self.invalidate()

	def forget_expanded_variables(self, *args):
		"""When the last session ends, the variable rows opened during it are forgotten

		The sections and the scopes keep their state: level one is the user's standing preference,
		the paths beneath it were about one run's values.
		"""
		if self.backend.sessions:
			return
		self.state.expanded = {key for key in self.state.expanded
			if not isinstance(key, str) or not ('/' in key or key.startswith(('var:', 'watch:')))}
		self.invalidate()

	def invalidate(self, *args):
		if self.closed:
			return
		self.generation += 1
		self.handlers.clear()
		if not self.queued:
			self.queued = True
			sublime.set_timeout(self.render)

	def poll(self):
		if self.closed:
			return
		if not self.view.is_valid() or not self.window.is_valid():
			self.dispose()
			return
		if self.panel.is_open():
			# a drag of the panel's edge sets the height the next panels are created at
			if track := getattr(self.panel, 'track_height', None):
				track()
			preferences = sublime.load_settings('Preferences.sublime-settings')
			signature = (self.panel.view.viewport_extent(), str(self.view.style()), Settings.font_size, Settings.font_face, Settings.line_padding,
				preferences.get('font_size'), preferences.get('font_face'),
				self.header_view.viewport_extent()[0] if self.header_view else None,
				None if self.body or self.header_view else self.view.change_count())
			if signature != self.signature:
				self.signature = signature
				self.invalidate()
			elif self.header_view:
				self.fit_header()
		sublime.set_timeout(self.poll, 250)

	def dispose(self):
		if self.closed:
			return
		self.closed = True
		for handle in self.handles:
			handle.dispose()
		self.handles.clear()
		self.handlers.clear()
		self.tree.reset()
		self.variables.reset()
		if (self.header_view or self.view).is_valid():
			self.phantoms.update([])
		if self.view_phantoms and self.view.is_valid():
			self.view_phantoms.update([])
		self.view_settings.dispose()

	def fit_header(self):
		"""Sizes the fixed strip to the header.

		An io panel's input view is one text line tall and grows with nothing but its font size, so
		the font size is scaled by the ratio of wanted to current height. Each pass gets closer; the
		poll keeps calling until the strip is within two pixels.
		"""
		view = self.header_view
		if self.closed or not view or not view.is_valid() or not self.header_height:
			return
		current = view.viewport_extent()[1]
		if current <= 0 or abs(current - self.header_height) <= 2:
			return
		settings = view.settings()
		size = settings.get('font_size') or 12
		settings.set('font_size', max(6, min(200, round(size * self.header_height / current, 1))))

	def keep_header_visible(self):
		if self.closed or self.body or self.header_view or not self.view.is_valid():
			return
		if self.view.layout_extent()[1] <= self.view.viewport_extent()[1]:
			x, y = self.view.viewport_position()
			if y:
				self.view.set_viewport_position((x, 0), False)
				if self.view.settings().get('terminus_view'):
					self.view.settings().set('terminus_view.viewport_y', 0)

	def run_command(self, action):
		self.window.run_command('debugger', {'action': action})

	def show(self):
		self.panel.open()
		self.invalidate()

	def render(self):
		self.queued = False
		if self.closed or not self.view.is_valid():
			return
		self.scope.active_only = Settings.session_panels
		self.generation += 1
		self.handlers = {}
		style = self.view.style()
		# The colours that mean something (the red of stop, the blue of a link) are those of the
		# editor's scheme, whatever panel the bar is drawn on: a terminal's view has the Terminus
		# scheme, whose red is the pure red of the terminal and not the red of the theme. Foreground
		# and background stay this view's, which the icons are blended against.
		reference = getattr(getattr(self.backend, 'callstack', None), 'view', None)
		meaning = reference.style() if reference is not None and reference is not self.view and reference.is_valid() else style
		self.palette = {key: style.get(key) or default for key, default in (('foreground', '#606060'), ('background', '#ffffff'))}
		self.palette.update({key: meaning.get(key) or default for key, default in (('bluish', '#343e5e'), ('redish', '#9b362b'))})
		self.palette['accent'] = meaning.get('accent') or self.palette['bluish']
		# The scheme's green, yellow, purple and cyan, which the log formats' tiles and the ⋮ menu's
		# icons are drawn in, the text colour where a scheme has none
		self.palette.update({key: meaning.get(key) or self.palette['foreground'] for key in ('greenish', 'yellowish', 'purplish', 'cyanish')})
		self.palette['selection'] = style.get('selection') or style.get('line_highlight') or 'color(var(--foreground) alpha(0.1))'
		# The value of a variable or of a watch is in the colours the scheme gives a string and a
		# number in a file, which are the ones the console writes a result in: a value reads the
		# same wherever it is. From the editor's scheme like the colours above, and the scheme's
		# green and blue where it has no colour for one
		source = reference if reference is not None and reference.is_valid() else self.view
		for key, scope in (('string', 'string.quoted.double'), ('number', 'constant.numeric')):
			colour = source.style_for_scope(scope).get('foreground')
			self.palette[key] = colour if isinstance(colour, str) and colour != self.palette['foreground'] else None
		preferences = sublime.load_settings('Preferences.sublime-settings')
		editor_font = preferences.get('font_size', 12) or 12
		self.font = max(10, round(Settings.font_size or editor_font * 0.875))
		self.font_face = Settings.font_face or preferences.get('font_face') or None
		self.line_padding = max(0, int(Settings.line_padding or 0))
		width, height = self.panel.view.viewport_extent()
		margin = 0 if self.body else self.view.settings().get('margin', 0) or 0
		# the strip's own width, less what a view keeps to the left of its first character: the bar
		# is drawn from there, and one any wider than the rest could be scrolled sideways (measured:
		# a bar of the whole width lays out 10px wider than the viewport). The history arrow Sublime
		# draws at the right end is outside the viewport, and needs no room kept for it
		strip_width = max(320, int(self.header_view.viewport_extent()[0] - 12)) if self.header_view else 0
		self.width = strip_width if self.header_view and not self.body else max(320, int(width - 2 * margin - 20))
		self.total = (self.width - 2) / self.font
		self.space = (self.view.em_width() or 1) / self.font if self.body else 0
		navigate = partial(self.navigate, self.generation)
		self.state.tab = self.layout if self.body else self.toolbar.panel_tab()
		if self.body and self.header_view:
			# the toolbar in the strip, laid out at the strip's width; the tab row and the panes on
			# the view, at its own
			self.total = (strip_width - 2) / self.font
			phantoms = self.strip_phantoms(navigate)
			self.total = (self.width - 2) / self.font
			# Breakpoints is a page of its own, reached from the ⋮ menu: no tab row over it, and the
			# strip holds the way back (`Toolbar.breakpoints_strip`). The panes fill the viewport under
			# the tab row, or all of it
			page = self.layout == 'breakpoints'
			content = [] if page else [(self.tabs_anchor, self.toolbar.tabs(), sublime.LAYOUT_INLINE)]
			fill = max(0, height - (0 if page else self.font * TABS_HEIGHT) - 6)
			content.extend((self.panes_anchor + index, pane, sublime.LAYOUT_INLINE) for index, pane in enumerate(self.panes(fill)))
			self.view_phantoms.update([sublime.Phantom(sublime.Region(at), self.document(html), layout, navigate) for at, html, layout in content])
		elif self.body:
			brand, rest = self.toolbar.render()
			content = [(0, brand), (1, rest), (2, self.toolbar.tabs())]
			header_height = self.font * (TOOLBAR * (2 if 'continued' in rest else 1) + TABS_HEIGHT) + 6
			content.extend((3 + index, pane) for index, pane in enumerate(self.panes(max(0, height - header_height))))
			phantoms = [sublime.Phantom(sublime.Region(at), self.document(html), sublime.LAYOUT_INLINE, navigate) for at, html in content]
		elif self.header_view:
			# the toolbar in the strip; the tab row above the output's first line, as on the other
			# panels. It rides on that line, so `on_modified` re-anchors it after edits
			phantoms = self.strip_phantoms(navigate)
			tabs = self.toolbar.tabs() + '<div class="gap-large"></div>'
			self.view_phantoms.update([sublime.Phantom(sublime.Region(0), self.document(tabs), ABOVE_LINE, navigate)])
		else:
			# a little air between the tab underline and the first line of output beneath it
			brand, rest = self.toolbar.render()
			header = brand + rest + self.toolbar.tabs() + '<div class="gap-large"></div>'
			phantoms = [sublime.Phantom(sublime.Region(0), self.document(header), ABOVE_LINE, navigate)]
		self.phantoms.update(phantoms)
		if self.header_view:
			sublime.set_timeout(self.fit_header)
		elif not self.body:
			sublime.set_timeout(self.keep_header_visible)

	@property
	def strip_split(self):
		"""Whether the fixed strip has a point in the middle of the bar: `OutputPanel.configure_bar_view`

		The strip's text is one character that takes no room. What is drawn before it ends at
		point 0 and the rest at point 1, so a menu shown at 0 opens in the middle of the bar. A
		strip without it has one point, the end of the bar.
		"""
		view = self.header_view
		return bool(view) and view.size() == 1

	def strip_phantoms(self, navigate):
		"""The toolbar row (see Toolbar.render) inline in the fixed strip, in one piece or in two (`strip_split`)

		The strip is then sized to `header_height` (`fit_header`); a toolbar wrapped onto a second
		row doubles it.
		"""
		brand, rest = self.toolbar.render()
		self.header_height = self.font * TOOLBAR * (2 if 'continued' in brand + rest else 1) + 2
		return [sublime.Phantom(sublime.Region(at), self.document(html), sublime.LAYOUT_INLINE, navigate)
			for at, html in enumerate((brand, rest)) if html]

	def panes(self, viewport_height):
		"""The panes of this dashboard's `layout`, filling the viewport below the header

		Breakpoints is the list beside the settings of the one selected in it
		(`BreakpointsPane.panes`). The Debugger tab puts the call stack in a narrow column
		(`STACK_SHARE` of the width) beside the variables, which get the rest and start with what
		is watched, or stacks them when the panel is too narrow for two columns.
		"""
		fill = viewport_height / self.font - 1.8
		if self.layout == 'breakpoints':
			return self.breakpoints.panes(fill)
		if self.total < 68:
			width = self.total - 2 * PANE_PAD
			stack, _ = self.callstack.render(width)
			rows = stack + ['<div class="gap-large"></div>'] + self.variables.render(width)
			return ['<div class="pane stacked first last" style="width:{}px;padding-bottom:0.8rem;">{}</div>'.format(self.px(width), ''.join(rows))]
		outer = [max(self.total * STACK_SHARE, STACK_MIN)]
		outer.append(self.total - outer[0])
		inner = [width - (self.space if index else 0) - 2 * PANE_PAD - 0.15 for index, width in enumerate(outer)]
		variables = self.variables.render(inner[1])
		_, stack_height = self.callstack.render(inner[0])
		height = max(self.rows_height(variables), stack_height, fill)
		stack, _ = self.callstack.render(inner[0], height)
		return ['<div class="pane columns{}" style="width:{}px;height:{}px;">{}</div>'.format(
			' first' if index == 0 else ' last', self.px(width), self.px(height), ''.join(rows))
			for index, (width, rows) in enumerate(zip(inner, (stack, variables)))]
