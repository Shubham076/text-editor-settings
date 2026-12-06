from __future__ import annotations

import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parent.parent


def bindings():
	text = (ROOT / 'contributes/Commands/Default.sublime-keymap').read_text()
	text = re.sub(r'^\s*//.*$', '', text, flags=re.MULTILINE)
	text = re.sub(r',(\s*[\]}])', r'\1', text)
	return json.loads(text)


class KeymapTests(unittest.TestCase):
	def test_enter_in_a_panel_is_not_taken_from_a_list_that_is_open_over_it(self):
		'''The configurations and the settings are lists over the panel, and enter chooses their row'''
		enters = [binding for binding in bindings() if binding['keys'] == ['enter']]
		self.assertEqual(len(enters), 3)
		for binding in enters:
			self.assertIn({'key': 'overlay_visible', 'operator': 'equal', 'operand': False}, binding['context'])

	def test_the_other_enter_adds_a_watch_from_the_tabs_that_open_the_prompt(self):
		watches = [binding for binding in bindings() if binding['keys'] == ['primary+shift+enter']]
		self.assertEqual([binding['args'] for binding in watches], [{'action': 'console_add_watch'}] * 3)
		self.assertEqual([binding['context'][0]['key'] for binding in watches], ['debugger.output.console', 'debugger.output.debugger', 'debugger.output.breakpoints'])
		for binding in watches:
			self.assertIn({'key': 'overlay_visible', 'operator': 'equal', 'operand': False}, binding['context'])
		self.assertFalse([binding for binding in bindings() if binding.get('args', {}).get('action') == 'watch_enter'])


if __name__ == '__main__':
	unittest.main()
