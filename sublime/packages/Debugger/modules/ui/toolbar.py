from __future__ import annotations

from functools import partial
from html import escape
from typing import TYPE_CHECKING

import sublime

from .. import configurations, core, dap
from ..settings import Settings
from ..views.session_scope import root_of
from .configuration_picker import ConfigurationPicker
from .icons import icon_data_uri, tile_data_uri
from .output_tabs import console_panels, terminal_panels
from .state import session_status
from .style import CH, CHIP_CROSS, CHIP_CROSS_DROP, CHIP_CROSS_GAP, CHIP_DOT_GAP, CHIP_GAP, CHIP_NAME, CHIP_PAD, CHIP_SHORT, DASHBOARDS, PAD, STRIP_END, TAB_NAME, TABS, TOOL, ZW

if TYPE_CHECKING:
	from .panel import PanelUI

# the height of a menu's icons, of their 1rem square
MENU_ICON_FIT = 0.82


def short_names(names):
	"""The names with the words they all start with taken off: `ps-backend`, `ps-agentic` to `backend`, `agentic`

	Configurations of one project tend to share a prefix, which says nothing on a chip beside the
	others and costs the room of a whole chip. Only whole words go (the cut is after a separator),
	and nothing is cut when that would leave a name empty.
	"""
	names = list(names)
	if len(names) < 2:
		return names
	prefix = names[0]
	for name in names[1:]:
		while not name.startswith(prefix):
			prefix = prefix[:-1]
	cut = max(prefix.rfind(separator) for separator in '-_ /.:') + 1
	if not cut or any(len(name) <= cut for name in names):
		return names
	return [name[cut:] for name in names]


# The strip menu that is open, if one is: its view, which menu it is, and a token of this opening
OPEN_POPUP = {}


def close_popup():
	"""Closes the strip's open menu, if there is one"""
	view = OPEN_POPUP.get('view')
	OPEN_POPUP.clear()
	if view is not None and view.is_valid() and view.is_popup_visible():
		view.hide_popup()


class Toolbar:
	def __init__(self, ui: PanelUI):
		self.ui = ui
		self.picker = ConfigurationPicker(ui)

	def render(self):
		ui = self.ui
		if ui.header_view:
			return self.strip_cells()
		session = ui.active_session
		status = session_status(session)
		controls, start_width = self.start_controls(session)
		for icon, label, method in (('over', 'Step over', 'step_over'), ('into', 'Step into', 'step_in'), ('out', 'Step out', 'step_out')):
			controls += ui.tool(icon, label, partial(self.step, method), bool(session and session.is_paused))
		restart_enabled = bool(ui.backend.project.configuration_or_compound) and (not session or session.is_stoppable)
		controls += ui.separator() + ui.tool('restart', 'Restart', partial(self.transport, 'restart'), restart_enabled)
		controls += ui.tool('stop', 'Stop', partial(self.transport, 'stop'), bool(session and session.is_stoppable), css='stop')
		gear = self.tasks_tool() + ui.tool('settings', 'Debugger settings', self.settings)
		breakpoints, breakpoints_width = self.breakpoints_control()
		environment, environment_width = self.environment_control()
		name = ui.backend.project.name or 'Select configuration'
		return ui.toolbar_layout(name, status, self.picker.show, controls, gear, split=ui.body,
			extra=environment + self.inline_values_tool() + breakpoints, extra_width=environment_width + TOOL + breakpoints_width, tools=6 + round(start_width / TOOL))

	# -- the fixed strip -------------------------------------------------------------------

	def strip(self):
		"""The fixed strip as one piece of html: see `strip_cells`"""
		return ''.join(self.strip_cells())

	def strip_cells(self):
		"""The toolbar in the fixed strip under the output: one row, no brand label or tab row

		Two cells when the strip has a point between them to hang a menu on (`PanelUI.strip_split`):
		the tabs, and from the switcher on. The switcher's list opens at that point, under the
		switcher. Otherwise one cell and an empty one.

		Left to right: a back arrow to the call stack (on the call stack itself the brand mark holds
		that slot, so the chips start at the same place on every tab), a chip for every configuration
		that is running, the controls of the selected one with scroll to end and clear after them,
		and at the far end the ⋮ menu with the rest (`more_items`).

		The chips are what the picker and the status badge were: with several configurations running
		each is one click away, and the dot of a chip is its status. The strip is one line and cannot
		grow, so everything that is not usable right now stays off it: the step buttons while nothing
		is paused, restart and stop while nothing runs.
		"""
		ui = self.ui
		if ui.body and ui.layout == 'breakpoints':
			return self.breakpoints_strip(), ''
		if ui.body and ui.layout == 'debugger':
			lead = ui.slot('<span class="brand" title="Debugger">{}</span>'.format(ui.icon('bug', 'muted')), TOOL, 'center')
		else:
			lead = ui.tool('back', 'Back to call stack', partial(self.select_tab, 'debugger'))
		lead += ui.slot('', 0.4)
		lead_width = TOOL + 0.4
		controls, controls_width = self.strip_controls()
		# The far end is one button, the menu of everything that is not about the program on screen
		# (`more_items`): the room it frees is the chips'. Lit on the breakpoints tab, which it opens
		# Inline values stays out of it, a toggle used while stepping and one click away
		tail, format_width = self.format_control()
		tail += self.inline_values_tool()
		tail += ui.tool('more', 'More: stop all, tasks, environment, breakpoints, settings', self.show_more, primary=ui.state.tab == 'breakpoints')
		# a little over what the tools take: every slot is rounded to a whole pixel
		tail_width = format_width + 2 * TOOL + 0.3
		width = ui.total - PAD - STRIP_END
		cell = 'toolbar joined strip'
		style = 'style="width:{}px;"'.format(ui.px(width))
		room = width - lead_width - 1.5 - controls_width - tail_width
		chips, chips_width = self.chips(room)
		if chips_width <= room and ui.strip_split:
			# The same row in two cells that meet without a seam: the left one has the row's left
			# padding and none on its right (inline, a stylesheet rule of three classes is not to be
			# relied on), the right one the row's right padding
			at, tabs_width = self.selector_at
			left_width = ui.px(lead_width + tabs_width)
			return ('<div class="toolbar brand-cell strip" style="width:{}px;padding-right:0;">{}{}</div>'.format(left_width, lead, chips[:at]),
				'<div class="toolbar controls-cell strip" style="width:{}px;">{}{}{}{}{}</div>'.format(
					max(0, ui.px(width) - left_width), chips[at:], ui.separator(), controls, ui.slot('', room - chips_width), tail))
		if chips_width <= room:
			return '<div class="{}" {}>{}{}{}{}{}{}</div>'.format(
				cell, style, lead, chips, ui.separator(), controls, ui.slot('', room - chips_width), tail), ''
		# too narrow even for the selected chip alone: the chips get a row to themselves
		chips, _ = self.chips(width - lead_width)
		gap = max(0, width - controls_width - tail_width)
		return '<div class="{}" {}>{}{}</div><div class="{} continued" {}>{}{}{}</div>'.format(
			cell, style, lead, chips, cell, style, controls, ui.slot('', gap), tail), ''

	def more_items(self):
		"""(value, label, hint, group, callback, icon) for each row of the ⋮ menu, in its order

		What the strip had at its far end, and stop all: the controls of the program on screen stay on
		the strip, with scroll to end and clear, and these are about the debugger as a whole. A row is
		left out when it has nothing to act on (environment without environments to choose from); stop
		all is always there, without an action while nothing runs. The hint is the short state at the right end of a row.
		"""
		ui = self.ui
		backend = ui.backend
		items = []
		# always the first row, so it is where it was when it is wanted; with nothing running it says so
		roots = self.running_roots()
		items.append(('stop-all', 'Stop all sessions', '{} running'.format(len(roots)) if roots else 'none running', 'Run', self.stop_all if roots else None, 'stop'))
		running = bool(getattr(backend, 'tasks', None) and backend.tasks.get_running())
		items.append(('tasks', 'Run a task…', 'one running' if running else '', 'Run', self.show_tasks, 'tasks'))
		project = backend.project
		names = [environment.name for environment in getattr(project, 'environments', None) or []]
		if names:
			selected = getattr(project, 'environment_name', None)
			items.append(('environment', 'Environment', selected if selected in names else 'none', 'Run', self.show_environments, 'environment'))
		items.append(('breakpoints', 'Breakpoints', '', 'View', partial(self.select_tab, 'breakpoints'), 'breakpoints'))
		items.append(('settings', 'Debugger settings…', '', 'Debugger', self.settings, 'settings'))
		return items

	# the colour of the scheme each row of the ⋮ menu has its icon in, while it has something to do;
	# stop all is in the red of danger
	MORE_HUES = {'tasks': 'greenish', 'environment': 'cyanish', 'breakpoints': 'redish', 'settings': 'purplish'}

	def more_html(self, items, handlers):
		"""The ⋮ menu: one line a row, its icon, its label and its hint, and a rule between groups

		Drawn with the strip's own stylesheet and font, so it is the same bar's menu and not a sheet of
		its own: no title, no group headings and no footer, which made each row three lines tall.
		"""
		ui = self.ui
		label_width = max(len(item[1]) for item in items) * CH + 2.5
		hint_width = max([len(item[2]) for item in items] + [1]) * CH + 0.5
		rows = []
		group = None
		for value, label, hint, item_group, callback, icon in items:
			if group is not None and item_group != group:
				rows.append('<div class="menu-rule"></div>')
			group = item_group
			tone = 'disabled' if callback is None else 'danger' if value == 'stop-all' else 'default'
			hue = None if callback is None else self.MORE_HUES.get(value)
			content = (ui.slot(self.menu_icon(icon, tone, ui.palette.get(hue) if hue else None), 2.2) + ui.slot(escape(label), label_width)
				+ ui.slot('<span class="menu-hint">{}</span>'.format(escape(hint)), hint_width, 'right'))
			if callback is None:
				rows.append('<div class="menu-row off">{}</div>'.format(content))
				continue
			key = str(len(handlers))
			handlers[key] = callback
			rows.append('<div class="menu-row"><a href="{}" title="{}">{}</a></div>'.format(key, escape(label, quote=True), content))
		# A popup's `--background` and `--foreground` are Sublime's popup colours (the yellow of a
		# tooltip), not the panel's: the scheme's own are written in instead. The menu's ground is the
		# strip's grey (`$strip`, the background 7% of the way to the text), so it stands off the panel
		# it opens over as the bar it belongs to does
		return self.menu_document(''.join(rows))

	def menu_document(self, rows):
		"""A popup menu of the strip: its rows in the strip's stylesheet, on the strip's grey"""
		ui = self.ui
		background, foreground = ui.palette['background'], ui.palette['foreground']
		surface = '#' + ''.join('%02x' % round(int(background[i:i + 2], 16) * 0.93 + int(foreground[i:i + 2], 16) * 0.07) for i in (1, 3, 5))
		html = ui.document('<div class="menu">{}</div>'.format(rows))
		return html.replace('var(--background)', surface).replace('var(--foreground)', foreground)

	def menu_icon(self, name, tone, colour=None):
		"""An icon beside a menu label, every one the same height and standing on the text's baseline

		minihtml stands an image on the baseline and moves it for no css, so an icon centred on the
		capitals can be no taller than they are, which reads small. The menu draws its icons a little
		taller (`MENU_ICON_FIT` of a 1rem square) with their foot on the baseline instead: a touch
		above the capitals' middle, the size of the text beside them.
		"""
		ui = self.ui
		size = ui.px(1.0)
		uri = icon_data_uri(name, colour or ui.tint(tone), size * 2, 1.0, fit=MENU_ICON_FIT)
		return '<img class="icon" src="{}" style="width:{}px;height:{}px;">'.format(uri, size, size)

	def show_more(self):
		handlers = {}
		self.popup('more', self.more_html(self.more_items(), handlers), handlers)

	def popup(self, kind, html, handlers, location=None):
		"""Opens one of the strip's menus; a row runs its action and closes it

		A menu opens at a point of the text, and the strip has next to none: its end, which is the
		right end of the bar, where the ⋮ and the log formats are, and `location` 0 for the
		switcher's list while the strip is in two cells (`strip_cells`).

		Pressing the button of the menu that is open closes it, and so does a click anywhere else
		(`close_popup`, from the output panel's listener): Sublime closes a popup on escape or a click
		in its own view only, and the strip it opens over hands its focus straight back to the output.
		"""
		ui = self.ui
		view = ui.header_view or ui.view
		if not view.is_valid():
			return
		if OPEN_POPUP.get('kind') == kind and view.is_popup_visible():
			close_popup()
			return
		token = object()

		def navigate(href):
			close_popup()
			if callback := handlers.get(href):
				callback()

		def hidden():
			if OPEN_POPUP.get('token') is token:
				OPEN_POPUP.clear()

		if location is None:
			location = view.size() if ui.header_view else 0
		view.show_popup(html, location=location, max_width=ui.px(44), max_height=ui.px(44), on_navigate=navigate, on_hide=hidden)
		OPEN_POPUP.clear()
		OPEN_POPUP.update(view=view, kind=kind, token=token)

	def choice_html(self, rows, handlers):
		"""A popup list to pick one from: (label, hint, chosen, callback, icon) rows, a tick on the chosen one

		The tasks, the environments and the log formats, in the ⋮ menu's look: one line a row, its
		icon, its label, the hint and the tick at its right end, and a row without a callback (a rule)
		between groups.
		"""
		ui = self.ui
		label_width = max(len(row[0]) for row in rows if row[3]) * CH + 2.5
		hint_width = max([len(row[1]) for row in rows if row[3]] + [1]) * CH + 0.5
		html = []
		for label, hint, chosen, callback, icon in rows:
			if callback is None:
				html.append('<div class="menu-rule"></div>')
				continue
			key = str(len(handlers))
			handlers[key] = callback
			html.append('<div class="menu-row"><a href="{}" title="{}">{}{}{}{}</a></div>'.format(key, escape(label, quote=True),
				ui.slot(self.menu_icon(icon, 'default' if chosen else 'muted'), 2.2),
				ui.slot('<b>{}</b>'.format(escape(label)) if chosen else escape(label), label_width),
				ui.slot('<span class="menu-hint">{}</span>'.format(escape(hint)), hint_width, 'right'),
				ui.slot('&#10003;' if chosen else '', 2.0, 'right')))
		return self.menu_document(''.join(html))

	def show_choices(self, kind, rows):
		handlers = {}
		self.popup(kind, self.choice_html(rows, handlers), handlers)

	# -- log format ------------------------------------------------------------------------

	LOG_FORMATS = (('normal', 'Normal', 'as printed'), ('compact', 'Compact', 'a line a log'),
		('fields', 'Fields', 'a line a field'), ('pretty', 'Pretty', 'indented json'), ('yaml', 'YAML', 'key: value'))

	def log_mode(self):
		"""The `log_formatting` setting as one of the formats: `off`, its old name, is normal, as is anything unknown"""
		value = getattr(Settings, 'log_formatting', None)
		return value if value in [mode for mode, _, _ in self.LOG_FORMATS] else 'normal'

	# the colour of the scheme each format's tile is drawn in
	LOG_HUES = {'normal': 'bluish', 'compact': 'greenish', 'fields': 'yellowish', 'pretty': 'purplish', 'yaml': 'cyanish'}
	# the tile's side in rem: the two lines of a row, the label and the hint under it
	LOG_TILE = 2.0

	def show_log_formats(self):
		"""The log formats to pick from, the one in use ticked: the `log_formatting` setting"""
		mode = self.log_mode()
		handlers = {}
		self.popup('log-format', self.log_formats_html(mode, handlers), handlers)

	def log_formats_html(self, mode, handlers):
		"""The log formats, a row of two lines each: a tile in the format's colour, the label and the hint under it

		The tile is one picture of the height of the two lines: an image and a block of text both
		stand on the line's bottom in minihtml, so it is beside the two of them without moving. The
		one in use has its label bold and a tick in its colour; no row has a fill.
		"""
		ui = self.ui
		size = ui.px(self.LOG_TILE)
		label_width = max(max(len(label), len(hint)) for _, label, hint in self.LOG_FORMATS + self.LOG_DIVIDERS) * CH + 1.5
		html = []
		for value, label, hint in self.LOG_FORMATS:
			colour = ui.palette.get(self.LOG_HUES[value]) or ui.palette['foreground']
			tile = '<img class="icon" src="{}" style="width:{}px;height:{}px;">'.format(tile_data_uri('log-' + value, colour, size * 2), size, size)
			chosen = value == mode
			text = '<div>{}</div><div class="menu-hint">{}</div>'.format('<b>{}</b>'.format(label) if chosen else label, escape(hint))
			tick = '<div style="color:{};">&#10003;</div><div>&nbsp;</div>'.format(colour) if chosen else ''
			key = str(len(handlers))
			handlers[key] = partial(self.set_log_format, value)
			html.append('<div class="menu-row"><a href="{}" title="{}">{}{}{}</a></div>'.format(key, escape(label, quote=True),
				ui.slot(tile, self.LOG_TILE + 0.9), ui.slot(text, label_width), ui.slot(tick, 2.0, 'right')))
		# Under a rule, the line between two logs, the rows made as the formats' are: a tile with a
		# sketch of the line, the label and the hint under it, a tick on the one in use. The tiles
		# are all in one grey, most of the way from the ground to the text: they are one choice, and not
		# to be taken for more formats
		html.append('<div class="menu-rule"></div>')
		foreground, background = ui.palette['foreground'], ui.palette['background']
		colour = '#' + ''.join('%02x' % round(int(foreground[i:i + 2], 16) * 0.6 + int(background[i:i + 2], 16) * 0.4) for i in (1, 3, 5))
		divider = self.log_divider()
		for value, label, hint in self.LOG_DIVIDERS:
			tile = '<img class="icon" src="{}" style="width:{}px;height:{}px;">'.format(tile_data_uri('divider-' + value, colour, size * 2), size, size)
			chosen = value == divider
			text = '<div>{}</div><div class="menu-hint">{}</div>'.format('<b>{}</b>'.format(label) if chosen else label, escape(hint))
			tick = '<div>&#10003;</div><div>&nbsp;</div>' if chosen else ''
			key = str(len(handlers))
			handlers[key] = partial(self.set_log_divider, value)
			html.append('<div class="menu-row"><a href="{}" title="{}">{}{}{}</a></div>'.format(key, escape('Divider: ' + label.lower(), quote=True),
				ui.slot(tile, self.LOG_TILE + 0.9), ui.slot(text, label_width), ui.slot(tick, 2.0, 'right')))
		return self.menu_document(''.join(html))

	# (value, label, hint) of the lines there can be between two logs: the `log_divider` setting
	LOG_DIVIDERS = (('dots', 'Dots', 'spaced dots'), ('dashes', 'Dashes', 'a row of dashes'), ('line', 'Thin line', 'a thin rule'), ('none', 'No divider', 'nothing between'))

	def log_divider(self):
		value = getattr(Settings, 'log_divider', None)
		return value if value in [divider for divider, _, _ in self.LOG_DIVIDERS] else 'dots'

	def set_log_divider(self, value):
		"""Sets `log_divider`, which the consoles follow from their next log, and Terminus's setting of the same name

		The terminals are Terminus's and read its setting as they print, so the two are kept the
		same: one choice for the line, wherever the logs are shown.
		"""
		Settings.log_divider = value
		try:
			terminus = sublime.load_settings('Terminus.sublime-settings')
			if terminus.get('log_divider') != value:
				terminus.set('log_divider', value)
				sublime.save_settings('Terminus.sublime-settings')
		except Exception:
			pass
		self.ui.invalidate()

	def set_log_format(self, mode):
		"""Sets `log_formatting`, which the consoles follow from their next line, and the terminal on screen too

		A terminal is told its format when it opens, so the one this bar is under is changed in place;
		others keep theirs until they open again. A configuration or task with its own
		`log_formatting` keeps that.
		"""
		Settings.log_formatting = mode
		panel = self.output()
		if panel and not self.console():
			try:
				from Terminus.terminus.terminal import Terminal  # type: ignore
				from Terminus.terminus.log_formatting import mode_of  # type: ignore
			except ImportError:
				return
			terminal = Terminal.from_id(panel.view.id())
			if terminal is not None and getattr(terminal, 'log_formatting', None) is not None:
				terminal.log_formatting.mode = mode_of(mode)
		self.ui.invalidate()

	# -- tasks and environments ------------------------------------------------------------

	@core.run
	async def show_tasks(self):
		"""The tasks of the project and of the adapters, what is running first, to run one

		The rows of the quick panel the tasks button had (`task_list.items`): a running one opens its
		tab, any other is run. Then the way to the file they are defined in.
		"""
		from .. import task_list
		from ..commands.commands_tasks import RunTask
		backend = self.ui.backend
		variables = backend.project.extract_variables()
		tasks = list(backend.project.tasks)
		for adapter in dap.Adapter.registered:
			tasks.extend(await adapter.tasks(variables))
		runner = RunTask()
		items, _ = task_list.items(backend, tasks, lambda task: runner.run_task(backend, task, variables), RunTask.last_run_task_name.get(backend))
		rows = [(item.text, item.annotation or '', False, item.display_or_run, 'tasks') for item in items]
		if not rows:
			rows.append(('No tasks yet', '', False, lambda: backend.project.open_project_configurations_file(), 'tasks'))
		rows += [('', '', False, None, ''), ('Edit configuration file', '', False, lambda: backend.project.open_project_configurations_file(), 'edit')]
		self.show_choices('tasks', rows)

	def show_environments(self):
		"""The environments of `debugger_environments`, the one `${environment:NAME}` is looked up in ticked"""
		project = self.ui.backend.project
		selected = getattr(project, 'environment_name', None)
		rows = [(environment.name, '', environment.name == selected, partial(project.set_environment, environment.name), 'environment')
			for environment in getattr(project, 'environments', None) or []]
		if rows:
			self.show_choices('environment', rows)

	def running_roots(self):
		"""The root of every session that is going, each once"""
		roots = []
		for session in getattr(self.ui.backend, 'sessions', None) or []:
			root = root_of(session)
			if root not in roots:
				roots.append(root)
		return roots

	@core.run
	async def stop_all(self):
		"""Stops every session of the debugger, of every configuration, not only the selected one"""
		backend = self.ui.backend
		try:
			for root in self.running_roots():
				await backend.stop(root)
		except dap.Error as error:
			backend.console.error(str(error))

	def breakpoints_strip(self):
		"""The strip under the Breakpoints page: the way back to the debugger and the page's name

		Nothing of a session is there: the page edits breakpoints, which running sessions pick up as
		they are, and the controls are one click away on the tab the button goes back to.
		"""
		ui = self.ui
		width = ui.total - PAD - STRIP_END
		back = ui.link(ui.icon('back-inline') + ui.slot('', CHIP_DOT_GAP) + 'Debugger', self.leave_breakpoints, 'Back to the debugger', 'cfg more')
		title = '<span class="strip-title">Breakpoints</span>'
		return '<div class="toolbar joined strip" style="width:{}px;">{}{}{}</div>'.format(ui.px(width), back, ui.slot('', 1.2), title)

	def leave_breakpoints(self):
		"""Back to the tab the Breakpoints page was opened from, the call stack when it is not known"""
		self.select_tab(getattr(self.ui.backend, 'breakpoints_return', None) or 'debugger')

	def format_control(self):
		"""The button of the log formats, and its width in rem: ≡, Format and a ▾

		A chip as the environment's is, so it reads as a menu to pick from and not a tool that acts.
		"""
		ui = self.ui
		mode = self.log_mode()
		size = ui.px(1.0)
		uri = icon_data_uri('format', ui.tint('default'), size * 2, 1.0, fit=MENU_ICON_FIT)
		icon = '<img class="icon" src="{}" style="width:{}px;height:{}px;">'.format(uri, size, size)
		content = ZW + icon + ui.slot('', CHIP_DOT_GAP) + 'Format' + ui.slot('', CHIP_DOT_GAP) + ui.icon('caret-down', 'primary')
		html = ui.link(content, self.show_log_formats, 'Log format: {} · change'.format(mode), 'cfg more format') + ui.slot('', CHIP_GAP)
		return html, 2 * CHIP_PAD + 1.0 + CHIP_DOT_GAP + len('Format') * CH + CHIP_DOT_GAP + 0.8 + 0.15 + CHIP_GAP

	def environment_control(self):
		"""The environment `${environment:NAME}` is looked up in, which opens the list of them, and its width in rem

		Only with environments to choose from: a project without `debugger_environments` has
		nothing to show. At the right end of the bar, before the tasks button.
		"""
		ui = self.ui
		project = ui.backend.project
		names = [environment.name for environment in getattr(project, 'environments', None) or []]
		if not names:
			return '', 0.0
		selected = getattr(project, 'environment_name', None)
		label = self.chip_label(selected if selected in names else 'Environment', CHIP_NAME)
		content = ZW + escape(label).replace(' ', '&nbsp;') + ui.slot('', CHIP_DOT_GAP) + ui.icon('down', 'primary')
		html = ui.link(content, self.select_environment, 'Environment: {} · select'.format(label), 'cfg more env') + ui.slot('', CHIP_GAP)
		return html, 2 * CHIP_PAD + 0.8 + len(label) * CH + CHIP_DOT_GAP + 0.15 + CHIP_GAP

	def select_environment(self):
		self.ui.run_command('select_environment')

	def tasks_tool(self):
		"""The button that lists the tasks of the project, to run one

		What the picker is for configurations: the list is Sublime's quick panel, with what is
		running first. Lit while a task is running, which is the one thing about tasks the bar
		says without being asked.
		"""
		running = bool(getattr(self.ui.backend, 'tasks', None) and self.ui.backend.tasks.get_running())
		return self.ui.tool('tasks', 'Run a task' + (' · one is running' if running else ''), self.run_task, css='active' if running else '')

	def run_task(self):
		self.ui.run_command('select_and_run_task')

	def start_controls(self, session):
		"""What starts the selected configuration and, while it is debugged, pauses and continues it, and the width in rem

		Two buttons that are always there: play runs it without the debugger, the bug runs it under the
		debugger. Which of the two it was started with is chosen each time it is started, so the same
		configuration can be run once to see it work and debugged the next time. While it runs the one
		it was started with is green, which is how the bar says whether breakpoints will be hit. The
		other one then starts it again the other way.
		"""
		ui = self.ui
		mode = self.mode(session)
		# its own icon: beside the continue of a paused session, two of the same were two plays
		controls = ui.tool('run', 'Run without the debugger', partial(self.transport, 'run'), css='active' if mode == 'run' else '')
		controls += ui.tool('bug', 'Debug', partial(self.transport, 'start'), css='active' if mode == 'start' else '')
		width = 2 * TOOL
		# only what is being debugged can be paused
		if mode == 'start':
			action = 'pause' if session.is_running else 'continue'
			controls += ui.tool('pause' if action == 'pause' else 'play', action.title(), partial(self.transport, action), session.is_running or session.is_paused)
			width += TOOL
		return controls, width

	@staticmethod
	def mode(session):
		"""How the selected configuration is running: 'run' without the debugger, 'start' under it, None when it is not"""
		if not session:
			return None
		return 'run' if getattr(root_of(session), 'no_debug', False) else 'start'

	def strip_controls(self):
		"""The transport buttons of the selected configuration that can be pressed right now, and their width in rem"""
		ui = self.ui
		session = ui.active_session
		controls, width = self.start_controls(session)
		if session and session.is_paused:
			for icon, label, method in (('over', 'Step over', 'step_over'), ('into', 'Step into', 'step_in'), ('out', 'Step out', 'step_out')):
				controls += ui.tool(icon, label, partial(self.step, method))
			controls += ui.separator()
			width += 3 * TOOL + 1.5
		if session:
			controls += ui.tool('restart', 'Restart', partial(self.transport, 'restart'), session.is_stoppable)
			controls += ui.tool('stop', 'Stop', partial(self.transport, 'stop'), session.is_stoppable, css='stop')
			width += 2 * TOOL
		# After stop, set off from the buttons that act on the program: these act on the output on
		# screen. Always on the strip, in the same place on every tab, and greyed out under a dashboard,
		# which has no output to scroll or empty
		output = bool(self.output())
		controls += ui.separator() + ui.tool('to-end', 'Scroll to the end', self.scroll_to_end, output)
		controls += ui.tool('trash', 'Clear the terminal' if output and not self.console() else 'Clear console', self.clear_output, output)
		width += 2 * TOOL + 1.5
		return controls, width

	def output(self):
		"""The console or the terminal this bar is drawn under: a panel of output that grows, `None` under a dashboard"""
		panel = self.ui.panel
		return panel if self.console() or callable(getattr(panel, 'restore_follow_output', None)) else None

	def scroll_to_end(self):
		"""Shows the last of the output, where what is printed next comes into view as it is printed

		Both panels follow their output only while they are at the end of it, so one that was
		scrolled up to read something stays there: this is the way back.
		"""
		panel = self.output()
		if not panel:
			return
		if self.console():
			panel.scroll_to_end()
		else:
			panel.restore_follow_output()

	def console(self):
		"""The console this bar is drawn under, `None` under any other panel"""
		from ..output_panel_console import ConsoleOutputPanel
		panel = self.ui.panel
		return panel if isinstance(panel, ConsoleOutputPanel) else None

	def clear_output(self):
		"""Empties the console or the terminal on screen; the program goes on as it was

		A terminal is cleared the way Terminus clears one (a soft reset): the text goes and the
		process, its shell and what it prints next stay.
		"""
		if self.console():
			self.clear_console()
		elif panel := self.output():
			panel.view.run_command('terminus_reset', {'soft': True})

	def clear_console(self):
		"""Empties the console that is open, and no other: the program and its session go on as they were"""
		console = self.console()
		if not console:
			return
		# clearing takes the prompt with the output, a console that was being typed into gets it back
		typing = bool(console.input_region())
		console.clear()
		if typing:
			console.enable_input_mode()

	def chip_items(self):
		"""(item, status, selected) for each tab, in the order they were opened

		A configuration gets a tab when it is selected or starts running, after the tabs there are,
		and it stays there (`kept`): started, stopped, selected or not, it is in the same place. A
		tab goes when its cross is pressed (`remove_chip`), and for no other reason: selecting
		something else moves the highlight and nothing else.

		The order is the order of opening and not the project's: a tab that took its place by the
		project file moved in front of the others the moment it was started. A compound has no tab:
		the selector names it, and what it started are tabs of their own.
		"""
		backend = self.ui.backend
		kept = self.kept()
		selection = backend.project.configuration_or_compound
		# `is not None`: a configuration is a dict, and an empty one is still a selection
		selected_id = selection.id_ish if selection is not None else None
		items = {}
		statuses = {}
		for item in backend.project.configurations:
			# of two with one name the first, as everything that goes by name finds it
			if item.name in items:
				continue
			items[item.name] = item
			statuses[item.name] = configurations.status_of(backend, item)
		# the selection first: what was just picked and then started is one tab, opened by the pick
		opened = [name for name, item in items.items() if item.id_ish == selected_id]
		opened += [name for name, status in statuses.items() if status != 'Stopped']
		for name in opened:
			if name not in kept:
				kept.append(name)
		# one the project no longer lists has nothing to select or start
		kept[:] = [name for name in kept if name in items]
		return [(items[name], statuses[name], items[name].id_ish == selected_id) for name in kept]

	def selection(self):
		"""(item, status) of the selected configuration or compound, `None` with nothing selected"""
		backend = self.ui.backend
		selection = backend.project.configuration_or_compound
		if selection is None:
			return None
		return selection, configurations.status_of(backend, selection)

	def kept(self):
		"""The names of the configurations that have a tab, in the order they were opened

		Of the debugger and not of this bar: every panel has a bar, and they show the same tabs.
		"""
		backend = self.ui.backend
		kept = getattr(backend, 'strip_kept', None)
		if kept is None:
			kept = backend.strip_kept = []
		return kept

	def remove_chip(self, item):
		"""The cross of a tab: it goes off the bar, and what it is running is stopped first

		Stopping is asked about first, in Sublime's own dialog: a cross pressed by mistake would
		otherwise end a debug session. The selected tab can go too, and the selection passes to the
		tab after it (or before it, at the end of the row); with no tab left, nothing is selected.
		"""
		backend = self.ui.backend
		if configurations.status_of(backend, item) != 'Stopped':
			if not sublime.ok_cancel_dialog('{} is running.\n\nStop it and remove it from the bar?'.format(item.name), 'Stop and remove'):
				return
		return self.stop_and_remove(item)

	@core.run
	async def stop_and_remove(self, item):
		backend = self.ui.backend
		rows = self.chip_items()
		names = set(item.configurations) if isinstance(item, dap.ConfigurationCompound) else {item.name}
		roots = []
		for session in backend.sessions:
			root = root_of(session)
			if root.configuration.name in names and root not in roots:
				roots.append(root)
		try:
			for root in roots:
				await backend.stop(root)
		except dap.Error as error:
			backend.console.error(str(error))
		# after the stop: a bar drawn while the session was going would have kept it again
		kept = self.kept()
		kept[:] = [name for name in kept if name not in names]
		# the selection is a tab for being selected, so a selected tab that goes is not selected
		selection = backend.project.configuration_or_compound
		if selection is not None and selection.id_ish == item.id_ish:
			others = [row[0] for row in rows if row[0].id_ish != item.id_ish]
			index = next((i for i, row in enumerate(rows) if row[0].id_ish == item.id_ish), len(others))
			after = others[index:] + others[:index][::-1]
			if after:
				self.picker.select(after[0].id_ish)
			else:
				backend.project.load_configuration('')
		# every bar of the debugger, not only the one that was clicked
		updated = getattr(backend, 'on_output_panels_updated', None)
		if updated:
			updated()
		else:
			self.ui.invalidate()

	def chips(self, room):
		"""The tabs that fit in `room` rem and the switcher after them, and the width they take

		The tabs are the configurations that were selected or started (`chip_items`), in the order
		they were opened, under their names without the words they all start with. Pressing one
		selects it, which shows its output; only the selected one has a cross, which takes it off
		the bar (the others are taken off from the switcher's list), so each costs the room of its
		name alone.

		When they do not all fit, the tabs used longest ago go first (`recent`), never the selected
		one, and they are listed by the switcher: one box at the end, right beside the buttons that
		run the selection. It reads `+2 ▾` then, its dot the most pressing state among the hidden
		ones (paused before running), and pressing it opens their list (`show_sessions`). With
		nothing hidden it is the chevron alone and opens the list of every configuration. It names
		the selection when the selection has no tab (a compound) and says `Select configuration`
		with none.
		"""
		ui = self.ui
		rows = self.chip_items()
		short = short_names([item.name for item, _, _ in rows])
		tabs = [(item, status, selected, self.chip_label(name, CHIP_SHORT)) for (item, status, selected), name in zip(rows, short)]
		selection = self.selection()
		selector = (selection[0], selection[1], self.chip_label(selection[0].name, CHIP_NAME)) if selection else None
		nothing = 'Select configuration'
		recent = self.recent()

		def tab_width(entry):
			cross = CHIP_CROSS_GAP + CHIP_CROSS if entry[2] else 0
			return 2 * CHIP_PAD + CH + CHIP_DOT_GAP + len(entry[3]) * CH + cross + 0.15 + CHIP_GAP

		def named():
			# a tab that is highlighted already says what is selected
			return not any(entry[2] for entry in tabs)

		def selector_width(hidden):
			count = (CH + CHIP_DOT_GAP + len('+{}'.format(len(hidden))) * CH + CHIP_DOT_GAP) if hidden else 0
			if not named():
				return 2 * CHIP_PAD + count + 0.8 + 0.15 + CHIP_GAP
			# the dot and the name of the selection, or what it says with none, and the chevron
			text = CH + CHIP_DOT_GAP + len(selector[2]) * CH if selector else len(nothing) * CH
			return 2 * CHIP_PAD + text + CHIP_DOT_GAP + count + 0.8 + 0.15 + CHIP_GAP

		def total(hidden):
			return sum(tab_width(entry) for entry in tabs) + selector_width(hidden)

		hidden = []
		while total(hidden) > room and tabs:
			others = [index for index, entry in enumerate(tabs) if not entry[2]]
			if others:
				# the one used longest ago, of two never used the one further along
				index = min(others, key=lambda i: (recent.index(tabs[i][0].name) if tabs[i][0].name in recent else -1, -i))
			else:
				index = len(tabs) - 1
			hidden.insert(0, tabs.pop(index))
		if selector and total(hidden) > room:
			item, status, label = selector
			keep = max(4, len(label) - int((total(hidden) - room) / CH) - 1)
			selector = (item, status, self.chip_label(label, keep))

		html = ''
		for item, status, selected, label in tabs:
			active = ' active' if selected else ''
			name = ui.link(self.dotted(status, label), partial(self.select_chip, item), '{} · {}'.format(item.name, status), 'cfg-name' + active)
			cross = ''
			if selected:
				# The box is a span holding two links, the name and its cross: a link cannot hold
				# another, and two boxes side by side show a seam where they meet
				cross = ui.slot('', CHIP_CROSS_GAP) + ui.link(ui.slot(ui.icon('chip-close', 'default', drop=CHIP_CROSS_DROP), CHIP_CROSS, 'center'),
					partial(self.remove_chip, item), 'Remove {} from the bar'.format(item.name), 'cfg-cross')
			# the room on the right is a slot and not padding: minihtml leaves the right padding of a
			# span out of the line, so the cross met the border and the next chip met this one
			html += '<span class="cfg boxed{}">{}{}{}</span>'.format(active, name, cross, ui.slot('', CHIP_PAD))
			html += ui.slot('', CHIP_GAP)
		# where the switcher starts in the html and how wide the tabs before it are: `strip_cells`
		self.selector_at = (len(html), sum(tab_width(entry) for entry in tabs))
		chevron = ui.slot('', CHIP_DOT_GAP) + ui.icon('down', 'primary')
		count = ''
		if hidden:
			urgent = next((status for wanted in ('Paused', 'Running') for _, status, _, _ in hidden if status == wanted), 'Stopped')
			count = self.dotted(urgent, '+{}'.format(len(hidden)))
		open_list = partial(self.show_sessions, [entry[:3] for entry in hidden]) if hidden else self.picker.show
		more = '{} more · show them'.format(len(hidden)) if hidden else 'select run configuration'
		if not selector:
			html += ui.link(escape(nothing).replace(' ', '&nbsp;') + (ui.slot('', CHIP_DOT_GAP) + count if count else '') + chevron, open_list, 'Select run configuration', 'cfg more selector')
		else:
			item, status, label = selector
			if named():
				content = self.dotted(status, label) + (ui.slot('', CHIP_DOT_GAP) + count if count else '') + chevron
			else:
				# the zero-width text gives a box holding nothing but the chevron the line box, and so
				# the height, of the ones with a name
				content = (count + chevron) if count else ZW + ui.icon('down', 'primary')
			html += ui.link(content, open_list, '{} · {} · {}'.format(item.name, status, more), 'cfg more selector')
		html += ui.slot('', CHIP_GAP)
		return html, total(hidden)

	def dotted(self, status, label):
		"""A status dot and a label: green running, yellow paused, a ring stopped

		The dot is a glyph coloured by the stylesheet, so it is the very green and yellow the rest of
		the debugger uses: `var(--greenish)` held to a readable contrast by minihtml.
		"""
		kind = {'Paused': 'warnish', 'Running': 'infoish'}.get(status, 'faint')
		dot = '<span class="{}">{}</span>'.format(kind, '&#9679;' if kind != 'faint' else '&#9675;')
		return dot + self.ui.slot('', CHIP_DOT_GAP) + escape(label).replace(' ', '&nbsp;')

	def recent(self):
		"""The names of the tabs in the order they were last pressed, the latest last; of the debugger"""
		backend = self.ui.backend
		recent = getattr(backend, 'strip_recent', None)
		if recent is None:
			recent = backend.strip_recent = []
		return recent

	def select_chip(self, item):
		"""Selects a tab's configuration, which shows its output, and notes it as the one used last"""
		recent = self.recent()
		if item.name in recent:
			recent.remove(item.name)
		recent.append(item.name)
		self.picker.select(item.id_ish)

	def sessions_html(self, hidden, handlers):
		"""The switcher's list: a row for each tab that did not fit, then the way to every configuration

		A row is a tab: its dot, its name and its state, pressing it selects it (and brings its tab
		back onto the bar, as the one used last), and its cross takes it off as a tab's cross does.
		"""
		ui = self.ui

		def key(callback):
			handlers[str(len(handlers))] = callback
			return str(len(handlers) - 1)

		name_width = max([len(item.name) for item, _, _ in hidden] + [len('All configurations…')]) * CH + 2.5
		state_width = max(len(status) for _, status, _ in hidden) * CH + 1.5
		rows = []
		for item, status, _ in hidden:
			label = self.dotted(status, item.name)
			state = '<span class="menu-hint">{}</span>'.format(escape(status))
			cross = ui.icon('chip-close', 'muted', drop=CHIP_CROSS_DROP)
			select = key(partial(self.select_chip, item))
			remove = key(partial(self.remove_chip, item))
			rows.append('<div class="menu-row"><a href="{}" title="{}">{}{}</a><a href="{}" title="{}">{}</a></div>'.format(
				select, escape('{} · {} · select'.format(item.name, status), quote=True), ui.slot(label, name_width), ui.slot(state, state_width, 'right'),
				remove, escape('Remove {} from the bar'.format(item.name), quote=True), ui.slot(cross, 2.2, 'center')))
		rows.append('<div class="menu-rule"></div>')
		rows.append('<div class="menu-row"><a href="{}" title="Select run configuration">{}</a></div>'.format(
			key(self.picker.show), ui.slot(ui.slot('', CH + CHIP_DOT_GAP) + 'All configurations…', name_width)))
		return self.menu_document(''.join(rows))

	def show_sessions(self, hidden):
		handlers = {}
		# under the switcher that was pressed, not at the far end of the bar
		self.popup('sessions', self.sessions_html(hidden, handlers), handlers, location=0 if self.ui.strip_split else None)

	@staticmethod
	def chip_label(name, length):
		return name if len(name) <= length else name[:max(1, length - 1)] + '…'

	def inline_values_tool(self):
		"""Turns the values written at the end of the lines of a file on and off: the `inline_values` setting, one click away

		It is the setting itself that is changed, and saved, so the bar and the settings file never
		say different things; the values of a stopped session come and go at once, as they do when
		the file is edited.
		"""
		shown = bool(Settings.inline_values)

		def toggle():
			Settings.inline_values = not shown

		if shown:
			return self.ui.tool('inline-values', 'Inline values: shown · click to hide', toggle)
		return self.ui.tool('inline-values-off', 'Inline values: hidden · click to show', toggle, tone='faint')

	def breakpoints_control(self):
		"""The global Breakpoints view belongs beside the global settings control, not session tabs."""
		ui = self.ui
		width = len('Breakpoints') * CH + 1.7
		active = ui.state.tab == 'breakpoints'
		button = ui.link('Breakpoints', partial(self.select_tab, 'breakpoints'), 'Show breakpoints',
			'breakpoints-control' + (' active' if active else ''))
		return ui.slot(button, width, 'center'), width

	def panel_tab(self):
		from ..output_panel_console import ConsoleOutputPanel
		from ..output_panel_terminus import TerminusOutputPanel
		panel = self.ui.panel
		if isinstance(panel, ConsoleOutputPanel):
			# the debugger's own console (adapter messages, install output, evaluation in the current
			# session) is its own tab whenever the configurations have consoles of their own
			return 'debugger_console' if self.is_debugger_console(panel) else 'console'
		if isinstance(panel, TerminusOutputPanel):
			return 'terminal'
		for tab, dashboard in self.dashboards().items():
			if panel is dashboard:
				return tab
		return panel.output_panel_name

	def dashboards(self):
		"""Tab key to panel for the dashboards the debugger has built so far, in tab order"""
		backend = self.ui.backend
		return {tab: panel for tab, attribute in DASHBOARDS if (panel := getattr(backend, attribute, None))}

	def terminals(self):
		return terminal_panels(self.ui.backend)

	def is_debugger_console(self, panel):
		backend = self.ui.backend
		return panel is getattr(backend, 'console', None) and panel not in console_panels(backend)

	def select_tab(self, tab):
		ui = self.ui
		if tab == 'breakpoints' and ui.state.tab != 'breakpoints':
			# where the page's back button returns to
			ui.backend.breakpoints_return = ui.state.tab
		group, _, index = tab.partition(':')
		if group in ('console', 'terminal'):
			panels = self.tab_panels(group)
			# `console:1` is the tab of one console among several, `console` the only one there is
			position = int(index) if index.isdigit() else 0
			if position < len(panels):
				panels[position].open()
			elif panels:
				panels[0].open()
			else:
				ui.backend.callstack.open()
		elif dashboard := self.dashboards().get(tab):
			dashboard.open()
		elif tab == 'debugger_console':
			# same as enter on the call stack: the debug console with its input prompt ready
			console = ui.backend.console
			console.open()
			console.enable_input_mode()
			console.scroll_to_end()
		else:
			for panel in ui.backend.output_panels:
				if panel.output_panel_name == tab:
					panel.open()
					break

	def tab_panels(self, tab):
		"""The panels behind the console or the terminal tab, in the order they are gone through"""
		return console_panels(self.ui.backend) if tab == 'console' else self.terminals()

	def tab_name(self, panel, label):
		"""What the tab of one console or terminal among several reads: whose it is

		A console is named after its configuration and a terminal after its task. The terminal a
		program was started in is named `configuration<tab>Terminal`, for the title of its panel.
		"""
		name = ' '.join(str(getattr(panel, 'name', '') or label).split())
		return self.chip_label(name, TAB_NAME)

	def tab_items(self):
		from ..output_panel_console import ConsoleOutputPanel
		from ..output_panel_terminus import TerminusOutputPanel
		ui = self.ui
		# the three dashboards are always there; a still unbuilt one (the debugger is being
		# constructed) is listed too, it is built before anything can be clicked
		available = {tab for tab, _ in DASHBOARDS}
		if console_panels(ui.backend):
			available.add('console')
		if self.terminals():
			available.add('terminal')
		if getattr(ui.backend, 'console', None) and self.is_debugger_console(ui.backend.console):
			available.add('debugger_console')
		items = []
		for key, label, _ in TABS:
			if key not in available:
				continue
			panels = self.tab_panels(key) if key in ('console', 'terminal') else []
			if len(panels) < 2:
				items.append((key, label))
				continue
			# several behind one name: the consoles of a compound, the terminals of two tasks. Each
			# is a tab of its own under the name of what it belongs to, one tab for all of them
			# shows one and leaves the others to be found
			items += [('{}:{}'.format(key, index), self.tab_name(panel, label)) for index, panel in enumerate(panels)]
		dashboards = list(self.dashboards().values())
		items += [(panel.output_panel_name, panel.name) for panel in ui.backend.output_panels
			if not any(panel is dashboard for dashboard in dashboards) and not isinstance(panel, (ConsoleOutputPanel, TerminusOutputPanel))]
		return items

	def tab_panel(self, key):
		"""The panel a console or terminal tab is the tab of, `None` for every other tab

		With one tab for the consoles it is the one that is open, or the first when the row is
		drawn in some other panel.
		"""
		group, _, index = key.partition(':')
		if group not in ('console', 'terminal'):
			return None
		panels = self.tab_panels(group)
		if index.isdigit():
			return panels[int(index)] if int(index) < len(panels) else None
		for panel in panels:
			if panel is self.ui.panel:
				return panel
		return panels[0] if panels else None

	def closable_console(self, target=None):
		"""The console record whose close button a console tab shows, if no session owns it."""
		target = target or self.tab_panel('console')
		if not target:
			return None
		records = [item for item in self.ui.backend.session_panels.panels if item.console is target]
		if records and not any(item.session for item in records):
			return records[0]
		return None

	def tabs(self):
		"""The tab row, the open tab underlined

		The underline is the open tab's own bottom border, so it is exactly as wide as the tab
		whatever the font. It used to be a bar of its own, placed by adding up the widths of the
		tabs before it from an assumed character width; with a font narrower than that assumption
		it drifted to the right, further with every tab, until it sat between two of them. A tab's
		padding reaches down to the bottom of the row (inline padding paints without taking room),
		which puts the border on the spacer that keeps the row the height it had with the bar.
		"""
		ui = self.ui
		row = ZW
		for key, label in self.tab_items():
			group = key.partition(':')[0]
			panel = self.tab_panel(key)
			# one of several consoles is the open tab when it is the panel this row is drawn in
			active = key == ui.state.tab or (group != key and group == ui.state.tab and panel is ui.panel)
			row += ui.link(escape(label), partial(self.select_tab, key), str(getattr(panel, 'name', '') or label) if group != key else label,
				'tab' + (' active' if active else ''))
			if group == 'console' and (record := self.closable_console(panel)):
				row += ui.button('close', 'Close console output', partial(self.close_console, record))
			if group == 'terminal' and (terminal := self.closable_terminal(panel)):
				row += ui.button('close', 'Close finished terminal', terminal.dispose)
		return '<div class="tabs" style="width:{}px;"><div class="tabrow">{}</div><div class="underline"></div></div>'.format(
			ui.px(ui.total - 2 * PAD), row)

	def closable_terminal(self, target=None):
		"""The terminal whose close button a terminal tab shows: its own, once its process has ended

		Like the console tab's close button. There is no bar of terminal chips: the tab is the
		terminal, and a further one is opened from the command palette (`New Terminal`).
		"""
		target = target or self.tab_panel('terminal')
		return target if target and target.is_finished() else None

	def close_console(self, record):
		if self.ui.backend.session_panels.close(record):
			self.ui.backend.callstack.open()

	@core.run
	async def transport(self, action):
		ui = self.ui
		session = ui.active_session
		try:
			if action in ('start', 'run') and not session:
				await ui.backend.start(no_debug=action == 'run')
			elif action in ('start', 'run'):
				# the one it is running as is only a light, the other one is a way to change over
				if action != self.mode(session):
					await configurations.restart(ui.backend, ui.backend.project.name, no_debug=action == 'run')
			elif action == 'restart':
				await configurations.restart(ui.backend, ui.backend.project.name)
			elif action == 'stop' and session and session.is_stoppable:
				selection = ui.backend.project.configuration_or_compound
				roots = ui.scope.sessions if isinstance(selection, dap.ConfigurationCompound) else [root_of(session)]
				for root in roots:
					await ui.backend.stop(root)
			elif action == 'continue' and session and session.is_paused:
				await session.resume()
			elif action == 'pause' and session and session.is_running:
				await session.pause()
		except dap.Error as error:
			ui.backend.console.error(str(error))

	@core.run
	async def step(self, method):
		ui = self.ui
		session = ui.active_session
		if not session or not session.is_paused or method not in ('step_over', 'step_in', 'step_out'):
			return
		try:
			await getattr(session, method)(granularity=ui.backend.stepping_granularity())
		except dap.Error as error:
			ui.backend.console.error(str(error))

	def settings(self):
		"""The gear opens Sublime's quick panel with the debugger's options

		The same list the settings icon in the project file and the command palette entry open
		(`ChangeConfiguration`), so there is one place to look.
		"""
		self.ui.run_command('change_configuration')
