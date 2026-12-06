from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from .. import ui as widgets
from ..variable_format import PYTHON_GROUPS, value_summary
from ..views.variable import VariableView, VariableViewState
from .style import ACTION, CONTROL

if TYPE_CHECKING:
	from .panel import PanelUI


class VariablesPane:
	def __init__(self, ui: PanelUI):
		self.ui = ui
		self.actions = {}
		self.limits = {}

	def reset(self):
		self.actions.clear()
		self.limits.clear()

	def watches(self, width):
		"""The watched expressions, above the variables: what they are in the selected frame

		Only while something is watched: with nothing to show the pane is the variables alone. An
		expression is added from the prompt of the debug console (`ConsoleOutputPanel.enter`), from
		the menu of a variable or with the plus here; one that cannot be evaluated in this frame
		stays in the list and says why.
		"""
		ui = self.ui
		expressions = ui.backend.watch.expressions
		if not expressions:
			return []
		add = ui.button('plus', 'Add a watch', self.add_watch)
		rows = [ui.heading('Watches', 'watch', width, actions=add, action_count=1, suffix=' ({})'.format(len(expressions)))]
		if 'watch' not in ui.state.expanded:
			return rows
		for expression in expressions:
			result = expression.results.get(ui.active_session)
			variable = result if result is not None and not isinstance(result, Exception) else None
			if variable and variable.session is ui.active_session and variable.session.is_paused:
				# no pencil on the row: an expression is changed by removing it and typing it again.
				# `edit_watch` and the `on_edit` of a row are still there for a row that wants one
				rows.extend(self.variable_rows(variable, width, on_remove=partial(self.remove_watch, expression), key='watch:' + expression.value))
			else:
				# the empty slot is where an evaluated watch has its chevron, so the expressions line up
				failed = isinstance(result, Exception)
				content = ui.slot('', CONTROL) + ui.expression(expression.value, str(result) if failed else 'Not available', 'errorish' if failed else 'muted', width - CONTROL - ACTION, fit=True)
				content += ui.button('minus', 'Remove expression', partial(self.remove_watch, expression))
				rows.append(ui.row(content))
		return rows

	def add_watch(self):
		self.ui.run_command('add_watch_expression')

	def edit_watch(self, expression):
		# asked for at the top of the window, where the debugger asks for everything else: the input
		# panel at the bottom would take the place of this one
		widgets.InputText(lambda value: self.ui.backend.watch.edit(expression, value.strip()), 'Expression to watch', expression.value).run()

	def remove_watch(self, expression):
		if expression in self.ui.backend.watch.expressions:
			self.ui.backend.watch.remove(expression)

	def render(self, width):
		ui = self.ui
		rows = self.watches(width)
		if rows:
			rows.append('<div class="gap-large"></div>')
		rows.append(ui.heading('Variables', 'variables', width))
		if 'variables' not in ui.state.expanded:
			return rows
		session = ui.active_session
		if not session or not session.is_paused:
			return rows + [ui.row('<span class="muted">Available when paused</span>')]
		for index, variable in enumerate(session.variables):
			rows.extend(self.variable_rows(variable, width, key=self.scope_key(index, variable)))
		return rows

	def scope_key(self, index, scope):
		"""The expansion key of a top-level scope (Locals, Globals, ...): its name, not its object

		Every step delivers new variable objects, so nothing keyed by object survives a step. Rows
		are keyed by their name path instead (`variable_rows`): a scope by its name, a variable by
		the scope and the names down to it, a watch by its expression. What the user opened stays
		open through stepping until they fold it; the paths under a scope are forgotten when the
		last session ends (`PanelUI.forget_expanded_variables`), the scopes' own state is kept. The
		first scope, the frame's locals, opens by itself the first time it is seen.
		"""
		key = 'scope:' + scope.name
		if key not in self.ui.state.scopes_seen:
			self.ui.state.scopes_seen.add(key)
			if index == 0:
				self.ui.state.expanded.add(key)
		return key

	def variable_rows(self, variable, width, depth=0, on_edit=None, on_remove=None, key=None):
		ui = self.ui
		key = key if key is not None else 'var:' + variable.name
		if key not in self.actions:
			actions = VariableView(ui.backend, variable, state=VariableViewState())
			actions.dirty = partial(self.variable_changed, variable)
			self.actions[key] = actions
		actions = self.actions[key]
		expanded = key in ui.state.expanded
		indent = min(depth * CONTROL, max(0, width - 8))
		buttons = int(on_edit is not None) + int(on_remove is not None) + int(bool(variable.memoryReference))
		content = ui.slot('', indent)
		content += ui.button('down' if expanded else 'chevron', 'Expand / collapse ' + variable.name,
			partial(ui.toggle, key), variable.has_children, width=CONTROL)
		label_width = max(1, width - indent - CONTROL - buttons * ACTION)
		if variable.name in PYTHON_GROUPS:
			# one of debugpy's group rows: a name that opens, nothing to inspect or copy
			content += ui.text(variable.name, label_width, 'muted')
		else:
			value = value_summary(variable) or ''
			kind = 'string' if value.startswith(('"', "'")) else 'number' if value.replace('.', '', 1).lstrip('-').isdigit() else 'muted'
			# the buttons of a watched expression are right after its text, not at the far end of a
			# wide pane away from what they act on
			label = ui.expression(variable.name, value, kind, label_width, fit=on_edit is not None or on_remove is not None)
			content += ui.link(label, actions.edit_variable if variable.containerVariablesReference else actions.copy_value, 'Inspect / copy ' + variable.name)
		if variable.memoryReference:
			content += ui.button('over', 'Open memory', actions.clicked_memory)
		if on_edit:
			content += ui.button('edit', 'Edit expression', on_edit)
		if on_remove:
			content += ui.button('minus', 'Remove expression', on_remove)
		rows = [ui.row(content)]
		if not variable.has_children or not expanded:
			return rows
		children = ui.tree.get(variable)
		# a row about the children starts where their names do: one level in, past the chevron slot
		inset = min((depth + 1) * CONTROL, max(0, width - 8)) + CONTROL
		if children is None or isinstance(children, str):
			return rows + [ui.row(ui.slot('', inset) + ui.text(children or 'Loading…', max(1, width - inset), 'muted'))]
		# debugpy sends its group rows first; what the object holds reads better in front of what it is made of
		children = [child for child in children if child.name not in PYTHON_GROUPS] + [child for child in children if child.name in PYTHON_GROUPS]
		# the first page of children; None once the reader has asked for the rest (`show_more`)
		count = self.limits.get(key, 20)
		for child in children[:count]:
			rows.extend(self.variable_rows(child, width, depth + 1, key='{}/{}'.format(key, child.name)))
		if count is not None and len(children) > count:
			rows.append(ui.row(ui.slot('', inset) + ui.link('{} more items…'.format(len(children) - count), partial(self.show_more, key), 'Show all variables', 'muted')))
		return rows

	def variable_changed(self, variable):
		self.ui.tree.cache.pop(id(variable), None)
		self.ui.invalidate()

	def show_more(self, key):
		"""The `N more items…` row was clicked: show every child of that row

		Keyed by the row's name path like everything else here, so the limit is found again on the
		next render and survives until the next step clears `limits`. One click shows all of them
		rather than the next page: a reader who asks for more wants the item they are looking for,
		not another round of scrolling and clicking.
		"""
		self.limits[key] = None
		self.ui.invalidate()
