from __future__ import annotations

import os
import re
import sys
import types
import unittest
from unittest.mock import Mock, call, patch

import test_live_ui as fixtures
from test_live_ui import ROOT, load_module


class DashboardLayoutTests(unittest.TestCase):
	setUp = fixtures.LiveTests.setUp
	make_ui = fixtures.LiveTests.make_ui
	make_strip = fixtures.LiveTests.make_strip

	def test_call_stack_and_breakpoints_keep_the_toolbar_in_the_strip_below_the_panes(self):
		strip_set, view_set = Mock(), Mock()
		self.sublime.PhantomSet = Mock(side_effect=[strip_set, view_set])
		strip = self.make_strip()
		self.view.size.return_value = 6
		ui = self.make_ui(body=True, header_view=strip, layout='debugger')
		ui.render()
		# the strip: one toolbar row, laid out at the strip's width, without the tab row
		toolbar = strip_set.update.call_args.args[0]
		self.assertEqual(len(toolbar), 1)
		point, html, _, layout = toolbar[0]
		self.assertEqual((point, layout), (0, self.sublime.LAYOUT_INLINE))
		self.assertIn('toolbar joined strip', html)
		self.assertIn('class="cfg more selector"', html)
		# the far end is the ⋮ menu alone; breakpoints and tasks are rows of it
		self.assertIn('class="tool" title="More: ', html)
		self.assertNotIn('title="Show breakpoints"', html)
		self.assertNotIn('title="Run a task"', html)
		# scroll to end and clear are always there, after the controls and before the ⋮
		self.assertLess(html.index('title="Debug"'), html.index('title="Scroll to the end'))
		self.assertLess(html.index('title="Scroll to the end'), html.index('title="Clear'))
		self.assertLess(html.index('title="Clear'), html.index('title="More: '))
		self.assertNotIn('class="tabs"', html)
		# the call stack is where the back arrow leads, so its strip carries the brand mark instead
		self.assertNotIn('Back to call stack', html)
		self.assertIn('<span class="brand" title="Debugger"><img class="icon ', html)
		self.assertLess(html.index('class="brand"'), html.index('class="cfg more selector"'))
		self.assertAlmostEqual(ui.header_height, ui.font * 3.8 + 2)
		# the view: tabs at the tab anchor, then the two panes; the toolbar anchors stay empty
		content = view_set.update.call_args.args[0]
		self.assertEqual([item[0] for item in content], [2, 3, 4])
		self.assertIn('class="tabs"', content[0][1])
		self.assertIn('Call stack', content[1][1])
		self.assertIn('Variables', content[2][1])
		self.assertTrue(all(item[3] == self.sublime.LAYOUT_INLINE for item in content))
		# Breakpoints is a page of its own: the strip is the way back and its name, nothing of a
		# session, and there is no tab row over its two panes
		self.sublime.PhantomSet = Mock(side_effect=[Mock(), Mock()])
		ui = self.make_ui(body=True, header_view=strip, layout='breakpoints')
		ui.render()
		strip_html = ui.phantoms.update.call_args.args[0][0][1]
		self.assertIn('title="Back to the debugger"', strip_html)
		self.assertIn('<span class="strip-title">Breakpoints</span>', strip_html)
		for absent in ('title="More: ', 'title="Run without the debugger"', 'title="Scroll to the end', 'class="cfg more selector"', 'Inline values'):
			self.assertNotIn(absent, strip_html)
		self.assertEqual([item[0] for item in ui.view_phantoms.update.call_args.args[0]], [3, 4])
		# back goes to the tab the page was opened from, the call stack when there was none
		self.backend.breakpoints_return = None
		self.click(ui, strip_html, 'Back to the debugger')
		self.backend.callstack.open.assert_called()

	def test_dashboard_renders_toolbar_tabs_then_call_stack_beside_variables(self):
		ui = self.make_ui(body=True)
		ui.render()
		phantoms = ui.phantoms.update.call_args.args[0]
		self.assertEqual([item[0] for item in phantoms], [0, 1, 2, 3, 4])
		self.assertIn('class="toolbar brand-cell"', phantoms[0][1])
		self.assertIn('class="toolbar controls-cell"', phantoms[1][1])
		# the brand cell is the bug icon with the package name as its tooltip, not a text label
		self.assertIn('<span class="brand" title="Debugger"><img class="icon ', phantoms[0][1])
		self.assertNotIn('>Debugger</span>', phantoms[0][1])
		# the tab row contains the session views, with the global Breakpoints control in the toolbar
		tabs = phantoms[2][1]
		self.assertIn('>Call Stack / Variables</a>', tabs)
		# what is watched has no tab: it is above the variables
		self.assertNotIn('>Watch</a>', tabs)
		self.assertNotIn('Breakpoints', tabs)
		self.assertIn('class="breakpoints-control"', phantoms[1][1])
		self.assertIn('class="tab active"', tabs.split('>Call Stack / Variables</a>')[0].rsplit('<a', 1)[1])
		self.assertNotIn('>Console</a>', tabs)
		self.assertNotIn('>Terminal</a>', tabs)
		# two panes: call stack and variables; with nothing watched the variables are all of the second
		self.assertIn('Call stack', phantoms[3][1])
		self.assertIn('pane columns first', phantoms[3][1])
		self.assertIn('Variables', phantoms[4][1])
		self.assertIn('pane columns last', phantoms[4][1])
		body = phantoms[3][1] + phantoms[4][1]
		self.assertNotIn('>Breakpoints (', body)
		self.assertNotIn('>Watch (', body)
		# the call stack takes a fifth of the width, the variables the rest
		style = self.loaded['_live_test.modules.ui.style']
		widths = [int(re.search(r'class="pane columns[^"]*" style="width:(\d+)px', item).group(1)) for item in (phantoms[3][1], phantoms[4][1])]
		stack = max(ui.total * style.STACK_SHARE, style.STACK_MIN)
		self.assertEqual(widths[0], ui.px(stack - 2 * style.PANE_PAD - 0.15))
		self.assertGreater(widths[1], 2 * widths[0])
		# a wide panel: the floor no longer applies and the split is the plain share
		self.view.viewport_extent.return_value = (2400, 400)
		ui.render()
		wide = ui.phantoms.update.call_args.args[0][3][1]
		width = int(re.search(r'class="pane columns[^"]*" style="width:(\d+)px', wide).group(1))
		self.assertEqual(width, ui.px(ui.total * style.STACK_SHARE - 2 * style.PANE_PAD - 0.15))

	def test_breakpoints_tab_is_the_list_beside_the_settings_with_filled_buttons(self):
		style = self.loaded['_live_test.modules.ui.style']
		ui = self.make_ui(body=True, layout='breakpoints')
		ui.render()
		phantoms = ui.phantoms.update.call_args.args[0]
		left, right = phantoms[3][1], phantoms[4][1]
		self.assertGreater(ui.total, 68)
		# the list takes its share of the width, the settings the rest
		self.assertIn('pane columns first', left)
		self.assertIn('pane columns last', right)
		widths = [int(re.search(r'class="pane columns[^"]*" style="width:(\d+)px', item).group(1)) for item in (left, right)]
		self.assertEqual(widths[0], ui.px(ui.total * style.LIST_SHARE - 2 * style.PANE_PAD - 0.15))
		self.assertGreater(widths[1], widths[0])
		self.assertIn('Breakpoints (0)', left)
		self.assertNotIn('Logpoints', left + right)
		# one is made in the file, and while there is none the list says so
		self.assertIn('Click beside a line number', left)
		self.assertNotIn('Add', left)
		# the two that act on every breakpoint are words, and unavailable while there is none
		for label, title in (('Disable&nbsp;all', 'Disable all breakpoints'), ('Remove&nbsp;all', 'Remove all breakpoints')):
			self.assertIn('class="btn small off" title="{} · unavailable">{}</span>'.format(title, label), left)
		# nothing is selected, and the other pane says what it is for
		self.assertIn('Select a breakpoint to give it a condition', right)
		self.assertNotIn('class="field"', right)

	def source_breakpoint(self, line, file='/src/app/main.go', **added):
		item = self.loaded['_live_test.modules.dap'].SourceBreakpoint()
		settings = dict(condition=None, hitCondition=None, logMessage=None)
		settings.update(added)
		item.__dict__.update(file=file, line=line, column=None, enabled=True, tag=str(line), name=os.path.basename(file),
			dap=types.SimpleNamespace(**settings))
		return item

	def breakpoints_tab(self, *items):
		ui = self.make_ui(body=True, layout='breakpoints')
		source = ui.backend.breakpoints.source
		source.extend(items)
		source.updated = Mock()
		ui.backend.breakpoints.set_all_enabled = Mock()
		ui.backend.breakpoints.remove_all = Mock()
		ui.backend._on_navigate_to_source = Mock()
		return ui

	def panes(self, ui):
		ui.render()
		phantoms = ui.phantoms.update.call_args.args[0]
		return phantoms[3][1], phantoms[4][1]

	def click(self, ui, html, title):
		ui.handlers[re.search(r'href="([^"]*)"[^>]*title="{}"'.format(re.escape(title)), html).group(1)]()

	def test_one_list_says_what_was_added_to_each_breakpoint(self):
		ui = self.breakpoints_tab(self.source_breakpoint(10), self.source_breakpoint(20, logMessage='user is {name}'),
			self.source_breakpoint(30, condition='count > 3', hitCondition='>= 2'))
		left, right = self.panes(ui)
		self.assertIn('Breakpoints (3)', left)
		rows = [row.replace('&nbsp;', ' ') for row in re.split(r'<div class="bp(?=[ "])', left)[1:]]
		self.assertEqual(len(rows), 3)
		icons = self.loaded['_live_test.modules.ui.icons']
		mark = lambda name: icons.icon_data_uri(name, ui.tint('danger'), ui.px(icons.ICON_SIZES[name]) * 2, 1.0,
			self.loaded['_live_test.modules.ui.style'].MARK_DROP)
		# a plain one is its name and line and nothing under it
		self.assertIn('main.go:10', rows[0])
		self.assertIn(mark('breakpoint'), rows[0])
		self.assertNotIn('bp-note', rows[0])
		# a click anywhere on a row selects it: the name and the line under it are links that
		# reach the end of the row, and there is nothing else on it to click but the checkbox
		width = len(re.search(r'title="Settings of main.go:10">.*?<span class="">([^<]*)</span></a>', rows[0]).group(1))
		self.assertGreater(width, 40)
		self.assertGreater(len(re.search(r'class="bp-note"><a [^>]*>([^<]*)</a>', rows[1]).group(1)), width)
		self.assertNotIn('Remove main.go', left)
		# a logpoint and a conditional one have their own mark, and what was added in words
		self.assertIn(mark('logpoint'), rows[1])
		self.assertIn('logs user is {name}', rows[1])
		self.assertIn(mark('breakpoint-condition'), rows[2])
		self.assertIn('when count &gt; 3 · hits &gt;= 2', rows[2])
		# the first is selected, and the other pane is about it
		self.assertTrue(rows[0].startswith(' selected"'))
		self.assertIn('app/main.go:10', right)
		# with something to act on the two for all of them are links, and act on all of them
		for title in ('Disable all breakpoints', 'Remove all breakpoints'):
			self.click(ui, left, title)
		self.assertEqual(ui.backend.breakpoints.set_all_enabled.call_args.args, (False,))
		ui.backend.breakpoints.remove_all.assert_called_once_with()

	def test_a_breakpoint_that_stops_can_be_removed_once_hit(self):
		plain, logpoint = self.source_breakpoint(10), self.source_breakpoint(20, logMessage='user is {name}')
		ui = self.breakpoints_tab(plain, logpoint)
		source = ui.backend.breakpoints.source
		source.toggle_remove_once_hit = Mock(side_effect=lambda item: setattr(item, 'remove_once_hit', not getattr(item, 'remove_once_hit', False)))
		left, right = self.panes(ui)
		# an empty box under Enabled, and nothing about it in the list
		self.assertLess(right.index('>Enabled<'), right.index('>Remove once hit<'))
		self.assertIn('title="Remove it the first time the program stops here"', right)
		self.assertNotIn('bp-note', re.split(r'<div class="bp(?=[ "])', left)[1])
		self.click(ui, right, 'Remove it the first time the program stops here')
		source.toggle_remove_once_hit.assert_called_once_with(plain)
		left, right = self.panes(ui)
		# ticked, and the row of the list says so
		self.assertIn('title="Keep it after it is hit"', right)
		self.assertIn('once', re.split(r'<div class="bp(?=[ "])', left)[1].replace('&nbsp;', ' '))
		# a logpoint never stops the program, so there is nothing to tick
		self.click(ui, left, 'Settings of main.go:20')
		left, right = self.panes(ui)
		self.assertNotIn('once hit', right.replace('&nbsp;', ' '))

	def test_selecting_a_breakpoint_shows_its_settings_and_a_field_asks_for_its_text(self):
		plain, logpoint = self.source_breakpoint(10), self.source_breakpoint(20, logMessage='user is {name}')
		ui = self.breakpoints_tab(plain, logpoint)
		left, right = self.panes(ui)
		# every field of the plain one is empty and says what goes in it
		for label, placeholder in (('Condition', 'it stops only when this is true'), ('Hit count', 'such as &gt;= 3'), ('Log message', 'only {expressions} in braces are evaluated')):
			self.assertIn(label, right)
			self.assertIn(placeholder, right)
		self.assertEqual(right.count('class="field"'), 3)

		self.click(ui, left, 'Settings of main.go:20')
		left, right = self.panes(ui)
		self.assertTrue(re.split(r'<div class="bp(?=[ "])', left)[2].startswith(' selected"'))
		self.assertIn('app/main.go:20', right)
		self.assertIn('user is {name}', right)

		# a field is typed into at the top of the window, not in a panel that would take the place
		# of this one; what is typed is stored and sent
		asked = self.loaded['_live_test.modules.ui'].InputText.shown
		self.click(ui, right, 'Add a condition')
		self.assertEqual((asked[-1].placeholder, asked[-1].initial), ('Condition for main.go:20 (leave empty for none)', None))
		self.window.show_input_panel.assert_not_called()
		asked[-1].confirm(' count > 3 ')
		self.assertEqual(logpoint.dap.condition, 'count > 3')
		ui.backend.breakpoints.source.updated.assert_called_once_with(logpoint)
		# nothing typed takes it away again
		left, right = self.panes(ui)
		self.click(ui, right, 'Change the log message')
		self.assertEqual(asked[-1].initial, 'user is {name}')
		asked[-1].confirm('')
		self.assertIsNone(logpoint.dap.logMessage)

	def test_a_long_value_is_cut_short_in_the_list_and_wraps_in_its_field(self):
		condition = ' and '.join('part_{} > {}'.format(number, number) for number in range(14))
		ui = self.breakpoints_tab(self.source_breakpoint(10, condition=condition))
		left, right = self.panes(ui)
		# the list has one line for it, ending in an ellipsis
		note = re.search(r'<a [^>]*>([^<]*)</a>', left.split('class="bp-note">')[1]).group(1).replace('&nbsp;', ' ').strip()
		self.assertTrue(note.startswith('when part_0 &gt; 0 and'))
		self.assertTrue(note.endswith('…'))
		self.assertNotIn('part_13', note)
		# its field grows down to hold all of it, with the label beside the first line
		field = right.split('class="field tall" ')[1].split('</div></div>')[0]
		lines = re.findall(r'<div><a [^>]*title="Change the condition">([^<]*)</a>', field)
		self.assertGreater(len(lines), 1)
		self.assertEqual(' '.join(lines).replace('&nbsp;', ' ').replace('&gt;', '>'), condition)
		self.assertIn('class="field-row tall"', right)
		self.assertEqual(right.split('class="field tall ghost"')[1].count('<div>&nbsp;</div>'), len(lines) - 1)
		# the other fields stay one line
		self.assertEqual(right.count('class="field"'), 2)
		# past the most lines a field grows to, the rest is in the input that a click opens
		ui.backend.breakpoints.source[0].dap.condition = condition * 8
		left, right = self.panes(ui)
		lines = re.findall(r'<div><a [^>]*title="Change the condition">([^<]*)</a>', right)
		self.assertEqual(len(lines), self.loaded['_live_test.modules.ui.breakpoints'].FIELD_LINES)
		self.assertTrue(lines[-1].endswith('…'))

	def test_a_new_breakpoint_is_selected_and_a_removed_one_gives_way_to_its_neighbour(self):
		first, second = self.source_breakpoint(10), self.source_breakpoint(20)
		ui = self.breakpoints_tab(first, second)
		self.panes(ui)
		self.assertIs(ui.breakpoints.selected, first)
		added = self.source_breakpoint(15)
		ui.backend.breakpoints.source.append(added)
		left, right = self.panes(ui)
		self.assertIs(ui.breakpoints.selected, added)
		self.assertIn('app/main.go:15', right)
		ui.backend.breakpoints.source.remove(added)
		self.panes(ui)
		self.assertIs(ui.breakpoints.selected, second)
		del ui.backend.breakpoints.source[:]
		left, right = self.panes(ui)
		self.assertIsNone(ui.breakpoints.selected)
		self.assertIn('Select a breakpoint', right)

	def test_the_bar_turns_inline_values_on_and_off(self):
		icons = self.loaded['_live_test.modules.ui.icons']
		ui = self.make_ui(body=True)
		ui.render()
		bar = ui.phantoms.update.call_args.args[0][1][1]
		# shown: the filled icon, before the way to the breakpoints
		self.assertIn('title="Inline values: shown · click to hide"', bar)
		self.assertLess(bar.index('title="Inline values'), bar.index('title="Show breakpoints"'))
		size = ui.px(icons.ICON_SIZES['inline-values']) * 2
		self.assertIn(icons.icon_data_uri('inline-values', ui.tint('default'), size, 1.0, 0.0), bar)
		# a click changes the setting itself, which is what hides them
		self.click(ui, bar, 'Inline values: shown · click to hide')
		self.assertIs(self.settings.inline_values, False)
		ui.render()
		bar = ui.phantoms.update.call_args.args[0][1][1]
		self.assertIn('title="Inline values: hidden · click to show"', bar)
		self.assertIn(icons.icon_data_uri('inline-values-off', ui.tint('faint'), size, 1.0, 0.0), bar)
		self.click(ui, bar, 'Inline values: hidden · click to show')
		self.assertIs(self.settings.inline_values, True)
		# the fixed strip has it too, just before the ⋮, and the menu does not
		self.sublime.PhantomSet = Mock(side_effect=[Mock(), Mock()])
		ui = self.make_ui(body=True, header_view=self.make_strip(), layout='debugger')
		ui.render()
		strip = ui.phantoms.update.call_args.args[0][0][1]
		self.assertLess(strip.index('title="Inline values: shown'), strip.index('title="More: '))
		values = [item[0] for item in ui.toolbar.more_items()]
		self.assertNotIn('inline-values', values)
		# stop all is the first row, there with nothing running too, but without an action
		self.assertEqual(values[0], 'stop-all')
		stop = ui.toolbar.more_items()[0]
		self.assertEqual((stop[2], stop[4]), ('none running', None))
		# the menu: one line a row with no headings, a rule between groups, the panel's colours
		handlers = {}
		html = ui.toolbar.more_html(ui.toolbar.more_items(), handlers)
		self.assertEqual(html.count('class="menu-row"'), len(handlers))
		self.assertEqual(html.count('class="menu-row off"'), 1)
		self.assertEqual(html.count('class="menu-rule"'), 2)
		self.assertNotIn('var(--background)', html)
		self.assertNotIn('Esc to close', html)

	def test_the_log_format_button_lists_the_formats_and_sets_the_setting(self):
		self.sublime.PhantomSet = Mock(side_effect=[Mock(), Mock()])
		ui = self.make_ui(body=True, header_view=self.make_strip(), layout='debugger')
		self.settings.log_formatting = 'normal'
		ui.render()
		strip = ui.phantoms.update.call_args.args[0][0][1]
		# on the strip, before inline values and the ⋮
		self.assertLess(strip.index('title="Log format: normal · change"'), strip.index('title="Inline values'))
		handlers = {}
		toolbar = ui.toolbar
		html = toolbar.log_formats_html(toolbar.log_mode(), handlers)
		# the five formats, then the four lines there can be between two logs
		self.assertEqual(len(handlers), 9)
		self.assertEqual(html.count('&#10003;'), 2)
		self.assertIn('<b>Dots</b>', html)
		handlers['7']()
		self.assertEqual(self.settings.log_divider, 'line')
		self.assertIn('<b>Normal</b>', html)
		# each format on a tile of its own, the hint on the line under the label
		self.assertEqual(html.count('data:image/png'), 9)
		self.assertIn('<div class="menu-hint">a thin rule</div>', html)
		self.assertIn('<div class="menu-hint">indented json</div>', html)
		handlers['1']()
		self.assertEqual(self.settings.log_formatting, 'compact')
		self.assertEqual(toolbar.log_mode(), 'compact')

	def test_breakpoints_control_is_global_and_marks_the_bottom_control_active(self):
		ui = self.make_ui(body=True, layout='breakpoints')
		ui.render()
		phantoms = ui.phantoms.update.call_args.args[0]
		self.assertEqual([item[0] for item in phantoms], [0, 1, 2, 3, 4])
		self.assertEqual(ui.state.tab, 'breakpoints')
		tabs = phantoms[2][1]
		self.assertNotIn('Breakpoints', tabs)
		self.assertIn('class="breakpoints-control active"', phantoms[1][1])
		pane = phantoms[3][1]
		self.assertIn('Breakpoints (0)', pane)
		self.assertIn('pane columns first', pane)
		self.assertNotIn('Call stack', pane)
		self.assertNotIn('Watch', pane)

	def watch(self, *expressions):
		items = [types.SimpleNamespace(value=value, results=results) for value, results in expressions]
		self.backend.watch.expressions = items
		self.backend.watch.remove = Mock()
		self.backend.watch.edit = Mock()
		return items

	def variables_pane(self, ui):
		ui.render()
		return ui.phantoms.update.call_args.args[0][4][1].replace('&nbsp;', ' ')

	def test_what_is_watched_is_above_the_variables(self):
		# results are kept per session, so the session is a key
		hashable = type('Session', (types.SimpleNamespace,), {'__hash__': object.__hash__})
		session = hashable(**vars(fixtures.LiveTests.session(self)))
		self.backend.sessions, self.backend.session = [session], session
		value = types.SimpleNamespace(session=session, name='config.timeout', value='30', has_children=False, memoryReference=None,
			containerVariablesReference=None, type=None, variablesReference=0, evaluateName='config.timeout', presentationHint=None)
		first, failed, pending = self.watch(('config.timeout', {session: value}), ('resp.status', {session: NameError("name 'resp' is not defined")}), ('later', {}))
		ui = self.make_ui(body=True)
		pane = self.variables_pane(ui)
		# its own section, counted, before the variables and set off from them
		self.assertIn('Watches (3)', pane)
		self.assertLess(pane.index('Watches (3)'), pane.index('class="gap-large"'))
		self.assertLess(pane.index('class="gap-large"'), pane.index('>Variables<') if '>Variables<' in pane else pane.index('Variables'))
		# a value, the reason one cannot be evaluated here in the colour of an error, and one not evaluated yet
		self.assertIn('config.timeout', pane)
		self.assertIn('<span class="errorish">name &#x27;resp&#x27; is not defined</span>', pane)
		self.assertIn('<span class="muted">Not available</span>', pane)
		# every one can be removed, and the plus adds another the way the command does; there is no
		# pencil on a row, though the pane can still change an expression (`edit_watch`)
		self.assertNotIn('title="Edit expression"', pane)
		self.assertTrue(callable(ui.variables.edit_watch))
		self.assertEqual(pane.count('title="Remove expression"'), 3)
		# right after its text, not at the far end of the pane: the slot of the text is as wide as the text
		fitted = int(re.search(r'<span class="slot " style="width:(\d+)px;"><span title="later = Not available">', pane).group(1))
		self.assertEqual(fitted, ui.px((len('later = Not available') + 1) * self.loaded['_live_test.modules.ui.style'].CH))
		# taken away with a minus: a cross is what closes a tab
		icons = self.loaded['_live_test.modules.ui.icons']
		self.assertIn(icons.icon_data_uri('minus', ui.tint('muted'), ui.px(icons.ICON_SIZES['minus']) * 2, 1.0, 0.0), pane)
		ui.window.run_command = Mock()
		self.click(ui, pane, 'Add a watch')
		ui.window.run_command.assert_called_once_with('debugger', {'action': 'add_watch_expression'})
		ui.variables.remove_watch(failed)
		self.backend.watch.remove.assert_called_once_with(failed)
		# folded, the heading is all there is of it
		self.click(ui, pane, 'Expand / collapse Watches')
		pane = self.variables_pane(ui)
		self.assertIn('Watches (3)', pane)
		self.assertNotIn('resp.status', pane)

	def test_a_string_and_a_number_are_in_the_colours_the_scheme_gives_them_in_a_file(self):
		colours = {'string.quoted.double': '#b07d48', 'constant.numeric': '#2f798a'}
		self.view.style_for_scope = lambda scope: {'foreground': colours.get(scope, '#606060')}
		ui = self.make_ui(body=True)
		ui.render()
		document = ui.phantoms.update.call_args.args[0][4][1]
		self.assertIn('.string { color: #b07d48; }', document)
		self.assertIn('.number { color: #2f798a; }', document)
		# a scheme with no colour of its own for one (it is the colour of plain text) keeps the green and the blue
		self.view.style_for_scope = lambda scope: {'foreground': '#606060'}
		ui.render()
		document = ui.phantoms.update.call_args.args[0][4][1]
		self.assertIn('.string { color: color(var(--greenish) min-contrast(var(--background) 4)); }', document)
		self.assertIn('.number { color: var(--bluish); }', document)

	def test_nothing_watched_leaves_the_variables_as_they_were(self):
		self.watch()
		pane = self.variables_pane(self.make_ui(body=True))
		self.assertNotIn('Watches', pane)
		self.assertNotIn('class="gap-large"', pane)
		self.assertIn('Variables', pane)

	def test_tabs_open_the_panel_they_name(self):
		ui = self.make_ui(body=True)
		ui.toolbar.select_tab('breakpoints')
		self.backend.breakpoints_panel.open.assert_called_once_with()
		ui.toolbar.select_tab('debugger')
		self.backend.callstack.open.assert_called_once_with()

	def test_configuration_switch_keeps_the_tab_that_is_open(self):
		first = types.SimpleNamespace(name='First', id_ish='config-1')
		second = types.SimpleNamespace(name='Second', id_ish='config-2')
		self.backend.project.configurations = [first, second]
		# paused or not makes no difference: the tab is the user's choice, not the session's
		self.backend.sessions = [types.SimpleNamespace(configuration=types.SimpleNamespace(name='Second'), is_paused=True)]
		picker_module = self.loaded['_live_test.modules.ui.configuration_picker']
		ui = self.make_ui(body=True)
		ui.toolbar.select_tab = Mock()
		for tab in ('console', 'debugger', 'watch', 'breakpoints', 'terminal'):
			with self.subTest(tab=tab):
				ui.state.tab = tab
				# selecting can open a panel and redraw; the tab asked for is the one open before it
				picker_module.configurations.select = Mock(side_effect=lambda *args: setattr(ui.state, 'tab', 'debugger'))
				ui.toolbar.select_tab.reset_mock()
				ui.toolbar.picker.select('config-2')
				picker_module.configurations.select.assert_called_once_with(self.backend, 'Second')
				ui.toolbar.select_tab.assert_called_once_with(tab)

	def test_a_console_tab_falls_back_to_the_call_stack_when_the_selection_has_no_console(self):
		ui = self.make_ui(body=True)
		self.backend.session_panels = None
		ui.toolbar.select_tab('console')
		self.backend.callstack.open.assert_called_once()

	def test_a_dashboard_with_the_toolbar_in_the_strip_fills_the_viewport(self):
		strip = self.make_strip()
		self.view.size.return_value = 0
		# the other dashboards keep filling the viewport
		self.sublime.PhantomSet = Mock(side_effect=[Mock(), Mock()])
		ui = self.make_ui(body=True, header_view=strip, layout='breakpoints')
		ui.render()
		content = ui.view_phantoms.update.call_args.args[0]
		# no tab row over the Breakpoints page: its panes start at once
		self.assertEqual([item[0] for item in content], [3, 4])
		self.assertGreater(int(re.search(r'height:(\d+)px', content[0][1]).group(1)), 300)

	def test_dashboard_anchors_use_separate_header_and_content_rows(self):
		self.view.size.return_value = 0
		self.make_ui(body=True)
		callback = self.core.edit.call_args.args[1]
		callback(object())
		self.assertEqual(self.view.replace.call_args.args[-1], ' \n\n  \n')

	def test_pane_height_reserves_room_for_header(self):
		ui = self.make_ui(body=True)
		ui.panes = Mock(return_value=[])
		ui.render()
		available = ui.panes.call_args.args[0]
		style = self.loaded['_live_test.modules.ui.style']
		self.assertLessEqual(available, 400 - ui.font * (style.TOOLBAR + style.TABS_HEIGHT))

	def test_narrow_dashboard_keeps_header_above_stacked_panes(self):
		self.view.viewport_extent.return_value = (500, 400)
		ui = self.make_ui(body=True)
		ui.render()
		phantoms = ui.phantoms.update.call_args.args[0]
		self.assertEqual([item[0] for item in phantoms], [0, 1, 2, 3])
		self.assertIn('pane stacked', phantoms[3][1])

	def test_dashboard_uses_output_panel_without_native_input_strip(self):
		tabs = Mock()
		dependencies = dict(self.loaded, sublime_plugin=self.stubs.sublime_plugin)
		dependencies['_live_test.modules.output_panel_tabs'] = types.SimpleNamespace(OutputPanelTabsPhantom=tabs)
		module = load_module('_live_test.modules.output_panel', ROOT / 'modules/output_panel.py', dependencies)
		self.settings.console_minimum_height = 20
		self.backend.window = self.window
		self.backend.add_output_panel = Mock()
		self.window.panels.return_value = []
		self.window.find_output_panel.return_value = None
		self.window.active_panel.return_value = None
		self.window.create_output_panel.return_value = self.view
		self.view.settings.return_value.get.side_effect = lambda key, default=None: 12 if key == 'font_size' else default
		panel = module.OutputPanel.__new__(module.OutputPanel)
		panel.update_settings = Mock()
		with patch.dict(sys.modules, dependencies):
			module.OutputPanel.__init__(panel, self.backend, 'Dashboard', dashboard=True, unlisted=True)
		self.window.create_io_panel.assert_not_called()
		# created twice: the name is tried out with a throwaway panel first (`_clean_output_panel_name`)
		self.assertEqual(self.window.create_output_panel.call_args_list, [call('Dashboard', unlisted=True)] * 2)
		self.window.destroy_output_panel.assert_called_once_with('Dashboard')
		self.assertIsNone(panel.input_view)
		tabs.assert_called_once_with(panel, self.view, body=True, header_view=None, layout='debugger')
		self.window.find_output_panel.side_effect = [self.view, None]
		self.assertEqual(panel._get_free_output_panel_name(self.window, 'Dashboard'), 'Dashboard 1')


if __name__ == '__main__':
	unittest.main()
