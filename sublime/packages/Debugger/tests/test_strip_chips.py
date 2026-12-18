from __future__ import annotations

import types
import unittest
from unittest.mock import AsyncMock, Mock

import test_live_ui as fixtures


# the class of the selector: the one box that opens the list of configurations
SELECTOR = 'cfg more selector'


class StripChipsTests(unittest.TestCase):
	"""The fixed strip: a chip for each running configuration, and only the controls that can be pressed"""

	setUp = fixtures.LiveTests.setUp
	make_ui = fixtures.LiveTests.make_ui
	make_strip = fixtures.LiveTests.make_strip
	session = fixtures.LiveTests.session

	def configure(self, names, selected, running=(), paused=()):
		items = [types.SimpleNamespace(name=name, id_ish=name) for name in names]
		self.backend.project.configurations = items
		self.backend.project.name = selected
		self.backend.project.configuration_or_compound = next(item for item in items if item.name == selected)
		self.backend.sessions = [self.session(name, paused=name in paused) for name in (*running, *paused)]
		self.backend.session = next((session for session in self.backend.sessions if session.configuration.name == selected), None)
		return items

	def strip_html(self, width=1000):
		strip = self.make_strip()
		strip.viewport_extent.return_value = (width, 22)
		self.sublime.PhantomSet = Mock(side_effect=[Mock(), Mock()])
		self.ui = self.make_ui(header_view=strip)
		self.ui.render()
		return self.ui.phantoms.update.call_args.args[0][0][1]

	def test_a_strip_with_a_point_in_it_is_two_cells_and_the_switchers_list_opens_between_them(self):
		names = ['ps-service-number-{}'.format(index) for index in range(8)]
		self.configure(names, names[7], running=names)
		whole = self.strip_html(width=860)
		strip = self.make_strip()
		strip.viewport_extent.return_value = (860, 22)
		strip.size.return_value = 1
		self.sublime.PhantomSet = Mock(side_effect=[Mock(), Mock()])
		self.ui = self.make_ui(header_view=strip)
		self.ui.render()
		cells = [phantom[1] for phantom in self.ui.phantoms.update.call_args.args[0]]
		self.assertEqual(len(cells), 2)
		left, right = (cell.split('<body', 1)[1] for cell in cells)
		# the tabs in the first cell, and the second starts with the switcher; nothing is drawn twice or lost
		self.assertEqual(self.chips(left) + self.chips(right), self.chips(whole))
		self.assertTrue(all(css.startswith('cfg') and 'more' not in css for css, _ in self.chips(left)))
		self.assertIn('more selector', self.chips(right)[0][0])
		self.assertIn('padding-right:0;', left)
		# the two cells are as wide as the one was
		width = lambda html: int(html.split('strip" style="width:', 1)[1].split('px', 1)[0])
		self.assertEqual(width(left) + width(right), width(whole.split('<body', 1)[1]))
		hidden = [entry for entry in self.ui.toolbar.chip_items() if not entry[2]][:2]
		self.ui.toolbar.show_sessions(hidden)
		self.assertEqual(strip.show_popup.call_args.kwargs['location'], 0)
		# the other menus stay at the end of the bar, where their buttons are
		self.ui.toolbar.show_more()
		self.assertEqual(strip.show_popup.call_args.kwargs['location'], 1)

	def chips(self, html):
		"""(css class, title) of every chip, in the order drawn"""
		chips = []
		for part in html.split('<a href="')[1:]:
			head = part.split('>', 1)[0]
			css = head.split('class="', 1)[1].split('"', 1)[0]
			if css.startswith('cfg') and css != 'cfg-cross' and 'format' not in css.split():
				css = css.replace('cfg-name', 'cfg')
				# the selector says what pressing it does after what it is about
				chips.append((css, head.split('title="', 1)[1].split('"', 1)[0].replace(' · select run configuration', '')))
		return chips

	def test_nothing_running_shows_the_selection_and_only_the_start_button(self):
		self.configure(['ps-api-gateway', 'ps-backend'], 'ps-api-gateway')
		html = self.strip_html()
		# the selection is a tab, highlighted, and the selector after it is the chevron of the list
		self.assertEqual(self.chips(html), [('cfg active', 'ps-api-gateway · Stopped'), (SELECTOR, 'ps-api-gateway · Stopped')])
		self.assertEqual(html.count('from the bar'), 1)
		# nothing running: one button runs it, one debugs it, in that order
		self.assertLess(html.index('title="Run without the debugger"'), html.index('title="Debug"'))
		for title in ('Step over', 'Step into', 'Step out', 'Restart', 'Stop'):
			self.assertNotIn('title="{}'.format(title), html)
		# the status badge is gone: the tab carries the status
		self.assertNotIn('class="state', html)
		self.assertNotIn('class="picker"', html)

	def test_the_selection_and_every_running_configuration_are_tabs_and_the_rest_are_not(self):
		self.configure(['ps-api-gateway', 'ps-backend', 'ps-agentic', 'ps-scheduler'], 'ps-agentic',
			running=('ps-agentic', 'ps-api-gateway'), paused=('ps-backend',))
		html = self.strip_html()
		# found together, the selection is first and the others as the project lists them
		self.assertEqual(self.chips(html), [
			('cfg active', 'ps-agentic · Running'), ('cfg', 'ps-api-gateway · Running'), ('cfg', 'ps-backend · Paused'),
			(SELECTOR, 'ps-agentic · Running')])
		# the tabs lose the words they share, and the selector is the chevron alone: its name is the
		# highlighted tab
		for text in ('>api-gateway</a>', '>backend</a>', '>agentic</a>'):
			self.assertIn(text, html)
		selector = html.split('class="{}"'.format(SELECTOR), 1)[1].split('</a>', 1)[0]
		self.assertNotIn('agentic', selector.split('>', 1)[1])
		self.assertNotIn('ps-scheduler', html)
		# running: pause, restart and stop, no stepping
		for title in ('Pause', 'Restart', 'Stop'):
			self.assertIn('title="{}"'.format(title), html)
		self.assertNotIn('title="Step over', html)
		self.assertNotIn('strip continued', html)

	def test_the_button_it_was_started_with_is_green_while_it_runs(self):
		self.configure(['ps-api-gateway'], 'ps-api-gateway')
		html = self.strip_html()
		# nothing running: neither is lit, and play has no background of its own
		self.assertIn('class="tool" title="Run without the debugger"', html)
		self.assertIn('class="tool" title="Debug"', html)

		self.configure(['ps-api-gateway'], 'ps-api-gateway', running=('ps-api-gateway',))
		html = self.strip_html()
		self.assertIn('class="tool" title="Run without the debugger"', html)
		self.assertIn('class="tool active" title="Debug"', html)
		self.assertIn('title="Pause"', html)

		# run without the debugger: play is the lit one, and there is nothing to pause
		self.backend.session.no_debug = True
		html = self.strip_html()
		self.assertIn('class="tool active" title="Run without the debugger"', html)
		self.assertIn('class="tool" title="Debug"', html)
		self.assertNotIn('title="Pause"', html)

	def test_step_buttons_appear_while_the_selection_is_paused(self):
		self.configure(['ps-api-gateway', 'ps-backend'], 'ps-backend', running=('ps-api-gateway',), paused=('ps-backend',))
		html = self.strip_html()
		titles = ['Continue', 'Step over', 'Step into', 'Step out', 'Restart', 'Stop']
		positions = [html.index('title="{}"'.format(title)) for title in titles]
		self.assertEqual(positions, sorted(positions))

	def test_a_tab_selects_its_configuration_and_only_the_selector_opens_the_list(self):
		self.configure(['ps-api-gateway', 'ps-backend'], 'ps-backend', running=('ps-api-gateway', 'ps-backend'))
		html = self.strip_html()
		picker = self.ui.toolbar.picker
		picker.select, picker.show = Mock(), Mock()
		html = self.ui.toolbar.strip()
		keys = {}
		for part in html.split('<a href="')[1:]:
			key, rest = part.split('"', 1)
			keys[rest.split('title="', 1)[1].split('"', 1)[0]] = key
		self.ui.handlers[keys['ps-api-gateway · Running']]()
		picker.select.assert_called_once_with('ps-api-gateway')
		picker.show.assert_not_called()
		self.ui.handlers[keys['ps-backend · Running · select run configuration']]()
		picker.show.assert_called_once_with()

	def test_tabs_that_do_not_fit_go_into_the_switcher_least_recently_used_first(self):
		names = ['ps-service-number-{}'.format(index) for index in range(8)]
		items = self.configure(names, names[7], running=names)
		self.strip_html(width=860)
		# the second one was pressed last before the selection: it stays on the bar
		self.ui.toolbar.picker.select = Mock()
		self.ui.toolbar.select_chip(items[1])
		self.ui.toolbar.select_chip(items[7])
		html = self.strip_html(width=860)
		chips = self.chips(html)
		tabs = chips[:-1]
		hidden = 8 - len(tabs)
		self.assertGreater(hidden, 0)
		# one box at the end: the count of what did not fit and the chevron, which lists them
		self.assertEqual(chips[-1], (SELECTOR, '{} · Running · {} more · show them'.format(names[7], hidden)))
		self.assertIn('+{}'.format(hidden), html)
		self.assertNotIn('strip continued', html)
		self.assertIn(('cfg', names[1] + ' · Running'), tabs)
		self.assertIn(('cfg active', names[7] + ' · Running'), tabs)
		# the list: a row for each, which selects it, a cross that takes it off, and every configuration
		handlers = {}
		shown = [item.name for item in items if (('cfg', item.name + ' · Running') in tabs or item.name == names[7])]
		missing = [(item, 'Running', False) for item in items if item.name not in shown]
		menu = self.ui.toolbar.sessions_html(missing, handlers)
		self.assertEqual(menu.count('from the bar'), hidden)
		self.assertIn('All configurations…', menu)
		self.assertNotIn('var(--background)', menu)

	def test_a_compound_is_named_by_the_selector_and_has_no_tab(self):
		self.configure(['api', 'web'], 'api', running=('api', 'web'))
		compound = self.dap.ConfigurationCompound()
		compound.name, compound.id_ish, compound.configurations = 'everything', 'everything', ['api', 'web']
		self.backend.project.compounds = [compound]
		self.assertEqual(self.chips(self.strip_html()),
			[('cfg active', 'api · Running'), ('cfg', 'web · Running'), (SELECTOR, 'api · Running')])
		self.backend.project.configuration_or_compound = compound
		self.backend.project.name = 'everything'
		# what it started are the tabs, none of them the selection
		self.assertEqual(self.chips(self.strip_html()),
			[('cfg', 'api · Running'), ('cfg', 'web · Running'), (SELECTOR, 'everything · Running')])

	def test_status_dots_take_their_colour_from_the_stylesheet(self):
		self.configure(['a', 'b', 'c'], 'c', running=('a',), paused=('b',))
		html = self.strip_html()
		# green while running and yellow while paused, the classes the rest of the ui uses; a ring when stopped
		self.assertIn('<span class="infoish">&#9679;</span>', html)
		self.assertIn('<span class="warnish">&#9679;</span>', html)
		self.assertIn('<span class="faint">&#9675;</span>', html)
		document = self.ui.document('')
		self.assertIn('#debugger-live-ui .infoish { color: color(var(--greenish) min-contrast(var(--background) 4)); }', document)

	def test_short_names_only_drop_whole_shared_words(self):
		short_names = self.loaded['_live_test.modules.ui.toolbar'].short_names
		self.assertEqual(short_names(['ps-backend', 'ps-agentic']), ['backend', 'agentic'])
		self.assertEqual(short_names(['backend', 'backup']), ['backend', 'backup'])
		self.assertEqual(short_names(['api', 'api-worker']), ['api', 'api-worker'])
		self.assertEqual(short_names(['only-one']), ['only-one'])
		self.assertEqual(short_names([]), [])

	def press(self, html, title):
		"""Presses the link titled `title` and runs what it starts"""
		key = html.split('title="{}"'.format(title))[0].rsplit('<a href="', 1)[1].split('"', 1)[0]
		result = self.ui.handlers[key]()
		if result is not None:
			self.asyncio.run(result)

	def remove_tab(self, name):
		"""Takes a tab off the bar as its cross does, the one in the switcher's list for a tab that has none"""
		item = next(item for item in self.backend.project.configurations if item.name == name)
		result = self.ui.toolbar.remove_chip(item)
		if result is not None:
			self.asyncio.run(result)

	def stoppable(self):
		async def stop(session):
			self.backend.sessions.remove(session)
		self.backend.stop = AsyncMock(side_effect=stop)

	def test_only_the_selected_tab_has_a_cross_and_the_selector_has_none(self):
		self.configure(['ps-api-gateway', 'ps-backend'], 'ps-backend', running=('ps-api-gateway', 'ps-backend'))
		html = self.strip_html()
		# the others are taken off from the switcher's list, so a tab costs the room of its name
		self.assertEqual(html.count('from the bar'), 1)
		chip = html.split('<span class="cfg boxed active">', 1)[1].split('"></span></span>', 1)[0]
		self.assertIn('title="ps-backend · ', chip)
		self.assertIn('title="Remove ps-backend from the bar"', chip)
		other = html.split('<span class="cfg boxed">', 1)[1].split('</span></span>', 1)[0]
		self.assertNotIn('from the bar', other)
		selector = html.split('class="{}"'.format(SELECTOR), 1)[1].split('</a>', 1)[0]
		self.assertIn('title="ps-backend · Running · select run configuration"', selector)
		self.assertNotIn('from the bar', selector)

	def test_one_that_stops_keeps_its_tab_until_its_cross_is_pressed(self):
		names = ['ps-api-gateway', 'ps-backend', 'ps-agentic']
		self.configure(names, 'ps-agentic', running=('ps-api-gateway', 'ps-backend'))
		self.strip_html()

		# ps-backend is stopped: still a tab, where it was
		self.configure(names, 'ps-agentic', running=('ps-api-gateway',))
		html = self.strip_html()
		self.assertEqual(self.chips(html)[:-1], [
			('cfg active', 'ps-agentic · Stopped'), ('cfg', 'ps-api-gateway · Running'), ('cfg', 'ps-backend · Stopped')])

		# its cross takes it off without asking: nothing of it is running
		self.sublime.ok_cancel_dialog = Mock(return_value=False)
		self.remove_tab('ps-backend')
		self.sublime.ok_cancel_dialog.assert_not_called()
		html = self.strip_html()
		self.assertEqual(self.chips(html)[:-1], [('cfg active', 'ps-agentic · Stopped'), ('cfg', 'ps-api-gateway · Running')])

		# and running it again opens it again, after the others
		self.configure(names, 'ps-agentic', running=('ps-api-gateway', 'ps-backend'))
		self.assertEqual(self.chips(self.strip_html())[-2], ('cfg', 'ps-backend · Running'))

	def test_the_cross_of_a_running_chip_asks_and_cancel_leaves_it_running(self):
		self.configure(['ps-api-gateway', 'ps-backend'], 'ps-backend', running=('ps-api-gateway', 'ps-backend'))
		self.stoppable()
		html = self.strip_html()
		self.sublime.ok_cancel_dialog = Mock(return_value=False)
		self.remove_tab('ps-api-gateway')
		self.sublime.ok_cancel_dialog.assert_called_once()
		self.assertIn('ps-api-gateway is running', self.sublime.ok_cancel_dialog.call_args.args[0])
		self.backend.stop.assert_not_awaited()
		self.assertIn(('cfg', 'ps-api-gateway · Running'), self.chips(self.strip_html()))

	def test_the_cross_of_a_running_tab_stops_it_and_takes_it_off_once_confirmed(self):
		self.configure(['ps-api-gateway', 'ps-backend'], 'ps-backend', running=('ps-api-gateway', 'ps-backend'))
		self.stoppable()
		html = self.strip_html()
		self.sublime.ok_cancel_dialog = Mock(return_value=True)
		self.remove_tab('ps-api-gateway')
		self.assertEqual(self.backend.stop.await_count, 1)
		self.assertEqual([session.configuration.name for session in self.backend.sessions], ['ps-backend'])
		self.assertEqual(self.chips(self.strip_html()), [('cfg active', 'ps-backend · Running'), (SELECTOR, 'ps-backend · Running')])

	def test_removing_another_tab_leaves_the_selection_as_it_is(self):
		names = ['ps-api-gateway', 'ps-backend', 'ps-agentic']
		self.configure(names, 'ps-backend', running=('ps-api-gateway', 'ps-backend', 'ps-agentic'))
		self.stoppable()
		self.sublime.ok_cancel_dialog = Mock(return_value=True)
		self.backend.project.load_configuration = Mock()
		self.strip_html()
		self.remove_tab('ps-agentic')
		self.backend.project.load_configuration.assert_not_called()
		self.assertEqual(self.chips(self.strip_html())[:-1], [('cfg active', 'ps-backend · Running'), ('cfg', 'ps-api-gateway · Running')])

	def test_removing_the_selected_tab_selects_the_next_one_or_nothing(self):
		names = ['ps-api-gateway', 'ps-backend', 'ps-agentic']
		items = self.configure(names, 'ps-backend', running=('ps-api-gateway', 'ps-backend', 'ps-agentic'))
		self.stoppable()
		self.sublime.ok_cancel_dialog = Mock(return_value=True)
		self.backend.open_session_output = Mock()
		self.panel.enable_input_mode = self.panel.scroll_to_end = Mock()
		loaded = []

		def load_configuration(name, id_ish=''):
			loaded.append(name)
			self.backend.project.configuration_or_compound = next((item for item in items if item.name == name), None)
			self.backend.project.name = name
		self.backend.project.load_configuration = load_configuration

		# opened as: ps-backend (the selection), ps-api-gateway, ps-agentic. The one after it
		self.press(self.strip_html(), 'Remove ps-backend from the bar')
		self.assertEqual(loaded, ['ps-api-gateway'])
		self.press(self.strip_html(), 'Remove ps-api-gateway from the bar')
		self.assertEqual(loaded, ['ps-api-gateway', 'ps-agentic'])
		# the last one: nothing selected, and the selector says so
		self.strip_html()
		self.remove_tab('ps-agentic')
		self.assertEqual(loaded, ['ps-api-gateway', 'ps-agentic', ''])
		self.assertEqual(self.backend.sessions, [])
		self.assertEqual(self.chips(self.strip_html()), [(SELECTOR, 'Select run configuration')])

	def test_picking_a_configuration_shows_it_on_the_tab_it_was_last_looked_at_on(self):
		items = self.configure(['ps-api-gateway', 'ps-backend'], 'ps-api-gateway')

		def load_configuration(name, id_ish=''):
			self.backend.project.configuration_or_compound = next(item for item in items if item.name == name)
			self.backend.project.name = name
		self.backend.project.load_configuration = load_configuration
		self.strip_html()
		self.ui.toolbar.select_tab = Mock()

		# never looked at: the tab that is open stays
		self.ui.state.tab = 'watch'
		self.ui.toolbar.picker.select('ps-backend')
		self.ui.toolbar.select_tab.assert_called_once_with('watch')
		# backend is left on its console, and gateway comes back on the watch
		self.ui.state.tab = 'console'
		self.ui.toolbar.picker.select('ps-api-gateway')
		self.assertEqual(self.ui.toolbar.select_tab.call_args.args, ('watch',))
		self.ui.state.tab = 'debugger'
		self.ui.toolbar.picker.select('ps-backend')
		self.assertEqual(self.ui.toolbar.select_tab.call_args.args, ('console',))

	def test_the_red_of_stop_is_the_theme_s_on_a_terminal_too(self):
		# a terminal's view has the Terminus scheme, whose red is the terminal's pure red
		self.view.style.return_value = dict(self.view.style.return_value, redish='#cd0000', bluish='#0000ee')
		reference = Mock()
		reference.is_valid.return_value = True
		reference.style.return_value = {'background': '#2d353b', 'foreground': '#d3c6aa', 'redish': '#e67e80', 'bluish': '#7fbbb3'}
		self.backend.callstack.view = reference
		self.configure(['ps-api-gateway'], 'ps-api-gateway', running=('ps-api-gateway',))
		self.strip_html()
		self.assertEqual(self.ui.palette['redish'], '#e67e80')
		self.assertEqual(self.ui.palette['bluish'], '#7fbbb3')
		# what the icons are blended against stays the view's own
		self.assertEqual(self.ui.palette['background'], '#fafafa')


	def test_a_console_and_a_terminal_have_the_way_to_the_end_of_their_output(self):
		self.configure(['ps-backend'], 'ps-backend', running=('ps-backend',))
		# on a console, before the button that empties it; a press shows the last of the output
		self.panel.scroll_to_end = Mock()
		html = self.strip_html()
		self.assertLess(html.index('title="Stop"'), html.index('title="Scroll to the end"'))
		self.assertLess(html.index('title="Scroll to the end"'), html.index('title="Clear console"'))
		self.press(html, 'Scroll to the end')
		self.panel.scroll_to_end.assert_called_once_with()
		# a terminal has nothing to empty, and goes to its end the way it follows its output
		self.panel.__class__ = self.terminal_class
		self.panel.restore_follow_output = Mock()
		self.panel.is_finished = lambda: False
		html = self.strip_html()
		self.assertNotIn('title="Clear console"', html)
		self.press(html, 'Scroll to the end')
		self.panel.restore_follow_output.assert_called_once_with()
		self.panel.scroll_to_end.assert_called_once_with()

	def test_the_environment_is_a_row_of_the_more_menu_only_when_there_are_environments(self):
		self.configure(['ps-api-gateway'], 'ps-api-gateway')
		self.strip_html()

		def environment():
			return next((item for item in self.ui.toolbar.more_items() if item[0] == 'environment'), None)

		self.assertIsNone(environment())

		self.backend.project.environments = [types.SimpleNamespace(name='Local'), types.SimpleNamespace(name='Staging')]
		self.backend.project.environment_name = None
		self.assertEqual(environment()[1:3], ('Environment', 'none'))

		self.backend.project.environment_name = 'Staging'
		html = self.strip_html()
		# off the strip: it is in the ⋮ menu, after the tasks
		self.assertNotIn('title="Environment:', html)
		self.assertEqual(environment()[2], 'Staging')
		values = [item[0] for item in self.ui.toolbar.more_items()]
		self.assertLess(values.index('tasks'), values.index('environment'))

		# a selection that is no longer one of them is not shown as if it were
		self.backend.project.environment_name = 'Removed'
		self.assertEqual(environment()[2], 'none')

	def test_the_selector_is_always_last_and_always_there(self):
		self.configure(['ps-api-gateway', 'ps-backend', 'ps-agentic'], 'ps-api-gateway', running=('ps-backend', 'ps-agentic'))
		html = self.strip_html()
		self.assertEqual(self.chips(html), [
			('cfg active', 'ps-api-gateway · Stopped'), ('cfg', 'ps-backend · Running'), ('cfg', 'ps-agentic · Running'),
			(SELECTOR, 'ps-api-gateway · Stopped')])
		self.assertLess(html.index('class="{}"'.format(SELECTOR)), html.index('title="Run without the debugger"'))
		# the selected tab has the only cross
		self.assertEqual(html.count('from the bar'), 1)

		# with nothing selected it is still there, and says so
		self.backend.project.configuration_or_compound = None
		self.backend.project.name = ''
		self.assertEqual(self.chips(self.strip_html())[-1], (SELECTOR, 'Select run configuration'))

	def test_pressing_tabs_moves_the_highlight_and_no_tab_moves_comes_or_goes(self):
		names = ['ps-api-gateway', 'ps-backend', 'ps-agentic']
		items = self.configure(names, 'ps-agentic', running=('ps-api-gateway', 'ps-backend'))

		def select(name):
			self.backend.project.configuration_or_compound = next(item for item in items if item.name == name)
			self.backend.project.name = name
			return self.chips(self.strip_html())

		before = self.chips(self.strip_html())
		tabs = [title for _, title in before[:-1]]
		self.assertEqual(tabs, ['ps-agentic · Stopped', 'ps-api-gateway · Running', 'ps-backend · Running'])

		# back and forth: the same tabs in the same places every time, the one that never ran too
		for name in ('ps-api-gateway', 'ps-backend', 'ps-api-gateway', 'ps-agentic', 'ps-backend'):
			chips = select(name)
			self.assertEqual([title for _, title in chips[:-1]], tabs)
			self.assertEqual([title.split(' · ')[0] for css, title in chips[:-1] if css == 'cfg active'], [name])
			self.assertEqual(chips[-1][0], SELECTOR)

	def test_a_tab_is_opened_after_the_others_and_starting_it_does_not_move_it(self):
		# the project lists the installer first; the typecheck is what was run first
		names = ['Run installer', 'Pyright typecheck']
		items = self.configure(names, 'Pyright typecheck', running=('Pyright typecheck',))
		self.strip_html()
		self.configure(names, 'Pyright typecheck')

		def tabs():
			return self.chips(self.strip_html())[:-1]

		self.assertEqual(tabs(), [('cfg active', 'Pyright typecheck · Stopped')])

		# picked from the list, not started: a tab of its own, after the one that is there
		self.configure(names, 'Run installer')
		self.assertEqual(tabs(), [('cfg', 'Pyright typecheck · Stopped'), ('cfg active', 'Run installer · Stopped')])

		# started: where it was
		self.configure(names, 'Run installer', running=('Run installer',))
		self.assertEqual(tabs(), [('cfg', 'Pyright typecheck · Stopped'), ('cfg active', 'Run installer · Running')])

		# and going back to the typecheck without ever starting it leaves its tab too
		self.backend.strip_kept[:] = ['Pyright typecheck']
		self.configure(names, 'Run installer')
		self.assertEqual(tabs(), [('cfg', 'Pyright typecheck · Stopped'), ('cfg active', 'Run installer · Stopped')])
		self.configure(names, 'Pyright typecheck')
		self.assertEqual(tabs(), [('cfg active', 'Pyright typecheck · Stopped'), ('cfg', 'Run installer · Stopped')])

	def test_the_selector_names_the_selection_only_when_no_tab_does(self):
		names = ['ps-api-gateway', 'ps-backend']
		self.configure(names, 'ps-backend', running=('ps-api-gateway', 'ps-backend'))

		def selector(html):
			return html.split('class="{}"'.format(SELECTOR), 1)[1].split('</a>', 1)[0]

		# selected, so a tab: highlighted, and the selector does not say it again
		html = self.strip_html()
		self.assertNotIn('backend', selector(html).split('>', 1)[1])
		self.assertIn('title="ps-backend · Running · select run configuration"', selector(html))

		# a compound has no tab: the selector says its whole name
		compound = self.dap.ConfigurationCompound()
		compound.name, compound.id_ish, compound.configurations = 'everything', 'everything', names
		self.backend.project.compounds = [compound]
		self.backend.project.configuration_or_compound = compound
		self.backend.project.name = 'everything'
		self.assertIn('everything', selector(self.strip_html()).split('>', 1)[1])

		# nothing selected
		self.backend.project.configuration_or_compound = None
		self.assertIn('Select&nbsp;configuration', selector(self.strip_html()))


if __name__ == '__main__':
	unittest.main()
