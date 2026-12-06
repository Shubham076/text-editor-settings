from __future__ import annotations

import unittest
from unittest.mock import Mock

from test_live_ui import ROOT, load_module, sublime_stubs


class SearchMarksTests(unittest.TestCase):
	"""The marks of a search in a panel go when something is typed, not when the program prints"""

	def setUp(self):
		stubs = sublime_stubs()
		stubs.sublime_plugin.TextInputHandler = type('TextInputHandler', (), {})
		self.search = load_module('_search_test', ROOT / 'modules/search.py', {'sublime': stubs.sublime, 'sublime_plugin': stubs.sublime_plugin})
		self.view = Mock()
		self.view.id.return_value = 7
		self.search._searches[7] = {'query': 'error', 'index': 3, 'shown': True}
		self.addCleanup(self.search._searches.clear)
		self.listener = self.search.DebuggerSearchListener()

	def modified_by(self, command):
		self.view.command_history.return_value = (command, {}, 1)
		self.listener.on_modified(self.view)

	def test_what_the_program_prints_leaves_the_marks_and_the_place(self):
		self.modified_by('debugger_edit')
		self.view.erase_regions.assert_not_called()
		self.assertEqual(self.search._searches[7], {'query': 'error', 'index': 3, 'shown': True})

	def test_typing_takes_the_marks_and_keeps_the_search(self):
		self.modified_by('insert')
		self.assertEqual(self.view.erase_regions.call_count, 2)
		self.assertEqual(self.search._searches[7], {'query': 'error', 'index': 3, 'shown': False})


class SearchSelectionTests(unittest.TestCase):
	"""What is selected in a panel is the text the search box opens on"""

	def setUp(self):
		stubs = sublime_stubs()
		stubs.sublime_plugin.TextInputHandler = type('TextInputHandler', (), {})
		self.search = load_module('_search_selection_test', ROOT / 'modules/search.py', {'sublime': stubs.sublime, 'sublime_plugin': stubs.sublime_plugin})
		self.addCleanup(self.search._searches.clear)
		self.addCleanup(self.search._taken.clear)
		self.view = Mock()
		self.view.id.return_value = 7
		self.search.matches = lambda view, query: [self.region(10, 24), self.region(40, 54)]

	def region(self, a, b):
		region = Mock()
		region.begin.return_value = a
		region.end.return_value = b
		region.empty.return_value = a == b
		return region

	def select(self, a, b, text):
		self.view.sel.return_value = [self.region(a, b)]
		self.view.substr.return_value = text

	def test_the_selection_is_the_search_and_its_match_the_one_stepped_to(self):
		self.search._searches[7] = {'query': 'error', 'index': 3, 'shown': True}
		self.select(40, 54, 'AssertionError')
		self.assertTrue(self.search.take_selection(self.view))
		self.assertEqual(self.search._searches[7], {'query': 'AssertionError', 'index': 1, 'shown': False})

	def test_a_selection_is_taken_once(self):
		self.select(40, 54, 'AssertionError')
		self.search.take_selection(self.view)
		self.search._searches[7] = {'query': 'typed after', 'index': 0, 'shown': True}
		self.assertFalse(self.search.take_selection(self.view))
		self.assertEqual(self.search._searches[7]['query'], 'typed after')

	def test_nothing_selected_or_more_than_a_line_is_not_taken(self):
		self.select(5, 5, '')
		self.assertFalse(self.search.take_selection(self.view))
		self.select(5, 30, 'one\ntwo')
		self.assertFalse(self.search.take_selection(self.view))
		self.assertNotIn(7, self.search._searches)


if __name__ == '__main__':
	unittest.main()
