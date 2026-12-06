from __future__ import annotations

from html import escape
import os
import textwrap
from typing import TYPE_CHECKING

from .. import dap
from .. import ui as widgets
from ..views.breakpoints import BreakpointView
from .style import CH, CONTROL, FIELD_LABEL, FIELD_ROW, LIST_SHARE, MARK_DROP, NOTE, PANE_PAD, TEXT_LINE, ZW

if TYPE_CHECKING:
	from .panel import PanelUI


# the most lines a field grows to for a long value
FIELD_LINES = 6
# What can be added to a breakpoint, as (label, what the empty field says)
CONDITION = ('Condition', 'An expression; it stops only when this is true')
HIT_COUNT = ('Hit count', 'A count, or an expression such as >= 3')
LOG = ('Log message', 'Text to print; only {expressions} in braces are evaluated')


def is_logpoint(item) -> bool:
	'''A breakpoint that prints a message and goes on, instead of stopping there'''
	return bool(getattr(getattr(item, 'dap', None), 'logMessage', None))


def is_filter(item) -> bool:
	return isinstance(item, dap.ExceptionBreakpointsFilter)


class Rows:
	'''Rows of a pane with the height of each, in rem: these rows are not all one height'''

	def __init__(self):
		self.html = []
		self.height = 0.0

	def add(self, html, height):
		self.html.append(html)
		self.height += height

	def gap(self, large=False):
		self.add('<div class="gap-large"></div>' if large else '<div class="gap"></div>', 0.8 if large else 0.4)


class BreakpointsPane:
	'''The Breakpoints tab: every breakpoint on the left, the settings of the selected one on the right

	A breakpoint is made plain, by a click in the gutter, and is turned into a conditional
	one, a counted one or a logpoint here, by filling in a field. There is one list: what a row is
	shows in its mark (dot, dot with an equals sign, diamond) and in the line under its name, which
	says what was added to it.
	'''

	def __init__(self, ui: PanelUI):
		self.ui = ui
		self.selected = None
		# where the selected one was in the list, so removing it selects its neighbour
		self.index = 0
		# the breakpoints of the last render: one that was not among them is new, and gets selected
		self.known = None

	# -- what is listed --------------------------------------------------------------------

	def groups(self):
		breakpoints = self.ui.backend.breakpoints
		source = sorted(breakpoints.source, key=lambda item: (item.file, item.line))
		return (('', source), ('FUNCTIONS', list(breakpoints.function)), ('DATA', list(breakpoints.data)), ('EXCEPTIONS', list(breakpoints.filters)))

	def current(self, items):
		'''The selected breakpoint among `items`, or None

		A breakpoint that was just made is selected, so its settings are there to fill in. When the
		selected one is gone its neighbour is. The exception filters are only selected by a click:
		they are settings of the debugger, and a new set of them comes with every adapter.
		'''
		places = [item for item in items if not is_filter(item)]
		if self.known is not None:
			new = [item for item in places if not any(item is known for known in self.known)]
			if new:
				self.selected = new[-1]
		self.known = list(items)
		if not any(self.selected is item for item in items):
			self.selected = places[min(self.index, len(places) - 1)] if places else None
		if self.selected is not None:
			self.index = next((index for index, item in enumerate(places) if item is self.selected), self.index)
		return self.selected

	def select(self, item):
		self.selected = item
		self.ui.invalidate()

	def mark(self, item):
		'''The icon that says what a breakpoint does when the program gets to it'''
		if is_logpoint(item):
			return 'logpoint'
		if any(read() for _, read, _ in self.fields(item)):
			return 'breakpoint-condition'
		return 'breakpoint'

	def label(self, item):
		if isinstance(item, dap.SourceBreakpoint):
			return '{}:{}'.format(os.path.basename(item.file), item.tag or item.line)
		return str(item.name)

	def path(self, item):
		'''The file of a breakpoint from the folder of the project it is in, and its line'''
		file = item.file
		for folder in self.ui.window.folders() or ():
			if isinstance(folder, str) and file.startswith(folder.rstrip(os.sep) + os.sep):
				file = file[len(folder.rstrip(os.sep)) + 1:]
				break
		return '{}:{}'.format(file, item.tag or item.line)

	def fields(self, item):
		'''What can be added to `item`: ((label, placeholder), read, write) for each field

		`write` takes the typed text, stores it (nothing typed clears the field) and tells the
		collection, which redraws the gutter and this tab and sends the change to a running session.
		'''
		breakpoints = self.ui.backend.breakpoints

		def attribute(name, done):
			def write(value):
				setattr(item.dap, name, value or None)
				done()
			return (lambda: getattr(item.dap, name, None)), write

		if isinstance(item, dap.SourceBreakpoint):
			done = lambda: breakpoints.source.updated(item)
			return [(CONDITION, *attribute('condition', done)), (HIT_COUNT, *attribute('hitCondition', done)), (LOG, *attribute('logMessage', done))]
		if is_filter(item):
			if not getattr(item.dap, 'supportsCondition', False):
				return []
			text = (CONDITION[0], getattr(item.dap, 'conditionDescription', None) or CONDITION[1])
			return [(text, lambda: item.condition, lambda value: breakpoints.filters.set_condition(item, value or None))]
		done = breakpoints.data.updated if isinstance(item, dap.DataBreakpoint) else breakpoints.function.updated
		return [(CONDITION, *attribute('condition', done)), (HIT_COUNT, *attribute('hitCondition', done))]

	def note(self, item):
		'''What was added to a breakpoint, in words, for the line under its name'''
		words = {CONDITION[0]: 'when', HIT_COUNT[0]: 'hits', LOG[0]: 'logs'}
		notes = ['{} {}'.format(words[text[0]], read()) for text, read, _ in self.fields(item) if read()]
		if self.removes_once_hit(item):
			notes.append('once')
		return ' · '.join(notes)

	@staticmethod
	def can_remove_once_hit(item) -> bool:
		'''A breakpoint at a line that stops the program: a logpoint never does, so it is never hit'''
		return isinstance(item, dap.SourceBreakpoint) and not is_logpoint(item)

	def removes_once_hit(self, item) -> bool:
		return self.can_remove_once_hit(item) and bool(getattr(item, 'remove_once_hit', False))

	# -- actions ---------------------------------------------------------------------------

	def edit(self, item, text, read, write):
		'''Asks for the text of a field in the input at the top of the window, where the debugger asks for everything else

		The input panel at the bottom takes the place of this panel while it is open, so what is
		being edited goes out of sight; the one at the top leaves the tab where it is.
		'''
		caption = '{} for {} (leave empty for none)'.format(text[0], self.label(item))
		widgets.InputText(lambda value: write(value.strip()), caption, read() or None).run()

	def filled(self, label, title, callback, enabled=True):
		'''A button with a grey fill that says what it does, and the width it takes in rem'''
		ui = self.ui
		width = len(label) * CH * 0.9 + 1.4 + 0.5
		text = escape(label).replace(' ', '&nbsp;')
		if enabled:
			inner = ui.link(text, callback, title, 'btn small')
		else:
			inner = '<span class="btn small off" title="{}">{}</span>'.format(escape(title + ' · unavailable', quote=True), text)
		return ui.slot(inner, width, 'right'), width

	def filled_out(self, value, width, scale=1.0):
		'''`value` as html, cut to `width` rem with an ellipsis or filled out to it with spaces that do not break'''
		chars = max(1, int(width / (CH * scale)))
		return escape(self.ui.clip(value, width, scale).ljust(chars)).replace(' ', '&nbsp;')

	def title(self, text, width, buttons, navigate=None):
		'''A heading with filled buttons at its right end, which go under it when there is no room beside it'''
		ui = self.ui
		buttons_width = sum(size for _, size in buttons)
		joined = ''.join(html for html, _ in buttons)
		needed = len(text) * CH * 1.15
		beside = needed + buttons_width <= width
		label = ui.text(text, width - buttons_width if beside else width, '', 1.15)
		if navigate:
			label = ui.link(label, navigate, 'Go to ' + text)
		rows = Rows()
		rows.add('<div class="section-title">{}{}{}</div>'.format(ZW, label, joined if beside else ''), ui.row_height())
		if not beside:
			rows.add(ui.row(joined), ui.row_height())
		return rows

	# -- the list --------------------------------------------------------------------------

	def list(self, width):
		ui = self.ui
		breakpoints = ui.backend.breakpoints
		groups = self.groups()
		items = [item for _, group in groups for item in group]
		selected = self.current(items)
		places = [item for item in items if not is_filter(item)]

		# all of them at once: off and back on without losing them, and gone.
		# With none to act on, the first reads as what it will be once there is one
		any_enabled = any(item.enabled for item in places) or not places
		rows = self.title('Breakpoints ({})'.format(len(places)), width, [
			self.filled('Disable all' if any_enabled else 'Enable all', 'Disable all breakpoints' if any_enabled else 'Enable all breakpoints',
				lambda: breakpoints.set_all_enabled(not any_enabled), bool(places)),
			self.filled('Remove all', 'Remove all breakpoints', lambda: breakpoints.remove_all(), bool(places)),
		])
		rows.gap()
		if not places:
			rows.add(ui.row(ui.text('None yet. Click beside a line number in a file to add one', width, 'faint')), ui.row_height())

		inner = width - 0.8
		for name, group in groups:
			if group and name:
				rows.gap()
				rows.add(ui.row('<span class="group">{}</span>'.format(name)), ui.row_height())
			for item in group:
				actions = BreakpointView(breakpoints, item, ui.backend._on_navigate_to_source)
				check = ui.button('checked' if item.enabled else 'box', 'Disable' if item.enabled else 'Enable', actions._on_toggle,
					width=CONTROL, tone='accent' if item.enabled else 'faint', drop=MARK_DROP)
				mark = ui.slot(ui.icon(self.mark(item), 'danger' if item.enabled else 'faint', drop=MARK_DROP), CONTROL, 'center')
				label = self.label(item)
				select = lambda item=item: self.select(item)
				# Anywhere on the row selects it, not only its words: a link is clicked on its text and
				# not on the empty part of a slot, so the text is filled out to the end of the row
				name = '<span class="{}">{}</span>'.format('' if item.enabled else 'muted', self.filled_out(label, inner - 2 * CONTROL - 0.4))
				content = ZW + check + ui.link(mark + ui.slot('', 0.4) + name, select, 'Settings of ' + label)
				height = ui.row_height()
				note = self.note(item)
				if note:
					# under the name, which it reaches by the spaces it starts with: they are part of the link
					indent = round((2 * CONTROL + 0.4) / (CH * 0.9))
					content += '<div class="bp-note">{}</div>'.format(ui.link(self.filled_out(' ' * indent + note, inner, 0.9), select, note))
					height += NOTE
				rows.add('<div class="bp{}">{}</div>'.format(' selected' if item is selected else '', content), height)
		return rows, selected

	# -- the settings of the selected one --------------------------------------------------

	def settings(self, item, width):
		ui = self.ui
		breakpoints = ui.backend.breakpoints
		rows = Rows()
		if item is None:
			rows.add('<div class="section-title">{}{}</div>'.format(ZW, ui.text('Settings', width, 'muted', 1.15)), ui.row_height())
			rows.gap()
			rows.add(ui.row(ui.text('Select a breakpoint to give it a condition, a hit count or a log message', width, 'faint')), ui.row_height())
			return rows

		actions = BreakpointView(breakpoints, item, ui.backend._on_navigate_to_source)
		is_source = isinstance(item, dap.SourceBreakpoint)
		buttons = []
		if is_source:
			buttons.append(self.filled('Go to line', 'Open the file at this line', actions._on_navigate))
		if actions.is_removeable():
			buttons.append(self.filled('Remove', 'Remove this breakpoint', actions.remove))
		rows = self.title(self.path(item) if is_source else self.label(item), width, buttons, actions._on_navigate if is_source else None)
		rows.gap()

		check = ui.button('checked' if item.enabled else 'box', 'Disable' if item.enabled else 'Enable', actions._on_toggle,
			width=CONTROL, tone='accent' if item.enabled else 'faint', drop=MARK_DROP)
		rows.add(ui.row(check + ui.slot('', 0.4) + ui.link('Enabled', actions._on_toggle, 'Disable' if item.enabled else 'Enable')), ui.row_height())
		if self.can_remove_once_hit(item):
			# for a place to get to once: the first stop there takes the breakpoint away
			once = self.removes_once_hit(item)
			toggle = lambda: breakpoints.source.toggle_remove_once_hit(item)
			title = 'Keep it after it is hit' if once else 'Remove it the first time the program stops here'
			check = ui.button('checked' if once else 'box', title, toggle, width=CONTROL, tone='accent' if once else 'faint', drop=MARK_DROP)
			rows.add(ui.row(check + ui.slot('', 0.4) + ui.link('Remove once hit', toggle, title)), ui.row_height())

		# the box: a slot either side of the text for its padding, which minihtml paints but leaves
		# out of the line when it is padding
		box = width - FIELD_LABEL - 1.6 - 0.2
		for text, read, write in self.fields(item):
			value = read()
			edit = lambda text=text, read=read, write=write: self.edit(item, text, read, write)
			title = 'Change the {}'.format(text[0].lower()) if value else 'Add a {}'.format(text[0].lower())
			lines = self.wrap(value, box) if value else []
			if len(lines) > 1:
				# too long for one line: the box grows down, a line of it for each line of the text.
				# This one is a block with a width, where padding is padding. The pixels taken off it
				# and off its label bring its edges onto those of the one-line boxes (measured)
				inner = ''.join('<div>{}</div>'.format(ui.link(escape(line).replace(' ', '&nbsp;'), edit, title)) for line in lines)
				field = '<div class="field tall" style="width:{}px;">{}</div>'.format(ui.px(box) - 1, inner)
			else:
				shown = ui.text(value, box) if value else ui.text(text[1], box, 'faint')
				field = ui.link(ui.slot('', 0.8) + shown + ui.slot('', 0.8), edit, title, 'field')
			label = ui.text(text[0], FIELD_LABEL, 'muted')
			if len(lines) > 1:
				# minihtml stands a block in a line on its last line, so the label would sit beside the
				# last line of the box: it is a block of as many lines, with its text on the first
				label = '<div class="field tall ghost" style="width:{}px;"><div>{}</div>{}</div>'.format(
					ui.px(FIELD_LABEL) - 3, ui.text(text[0], FIELD_LABEL - 3 / ui.font, 'muted'), '<div>&nbsp;</div>' * (len(lines) - 1))
			rows.add('<div class="field-row{}">{}{}{}</div>'.format(' tall' if len(lines) > 1 else '', ZW, label, field),
				FIELD_ROW + (max(len(lines), 1) - 1) * TEXT_LINE)
		return rows

	def wrap(self, value, width):
		'''The lines a long value takes in a box `width` rem wide, broken at spaces where there are any

		No more than `FIELD_LINES` of them, the last then ending in an ellipsis: the whole of it is
		in the input that opens on a click.
		'''
		lines = textwrap.wrap(str(value), max(8, int(width / CH)), break_on_hyphens=False) or ['']
		if len(lines) > FIELD_LINES:
			lines = lines[:FIELD_LINES]
			lines[-1] = lines[-1][:-1] + '…'
		return lines

	# -- the tab ---------------------------------------------------------------------------

	def panes(self, fill):
		'''The list beside the settings, or over them when the panel is too narrow for two columns'''
		ui = self.ui
		if ui.total < 68:
			width = ui.total - 2 * PANE_PAD
			rows, selected = self.list(width)
			html = rows.html + ['<div class="gap-large"></div>'] + self.settings(selected, width).html
			return ['<div class="pane stacked first last" style="width:{}px;padding-bottom:0.8rem;">{}</div>'.format(ui.px(width), ''.join(html))]
		outer = [ui.total * LIST_SHARE]
		outer.append(ui.total - outer[0])
		inner = [width - (ui.space if index else 0) - 2 * PANE_PAD - 0.15 for index, width in enumerate(outer)]
		left, selected = self.list(inner[0])
		right = self.settings(selected, inner[1])
		height = max(fill, left.height, right.height)
		return ['<div class="pane columns{}" style="width:{}px;height:{}px;">{}</div>'.format(
			' first' if index == 0 else ' last', ui.px(width), ui.px(height), ''.join(rows.html))
			for index, (width, rows) in enumerate(zip(inner, (left, right)))]
