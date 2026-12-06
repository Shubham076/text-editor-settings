from __future__ import annotations

import ast
import asyncio
from pathlib import Path
import textwrap
import types
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]


def definitions(path: str, *names: str, **scope):
	'''The functions and classes `names` of `path`, run with `scope` as their globals'''
	tree = ast.parse((ROOT / path).read_text())
	found = {node.name: node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
	scope = dict(scope)
	for name in names:
		node = found[name]
		node.decorator_list = []
		exec('from __future__ import annotations\n' + textwrap.dedent(ast.unparse(node)), scope)
	return scope


class ProcessListTests(unittest.TestCase):
	def test_a_line_of_ps_is_a_pid_a_user_and_the_whole_command_line(self):
		parse = definitions('modules/inputs.py', 'parse_processes')['parse_processes']
		listing = '    1 root             /sbin/launchd\n 4242 me               /usr/bin/python3 server.py --port 8000\n\nnot a process\n'
		self.assertEqual(parse(listing), [(1, 'root', '/sbin/launchd'), (4242, 'me', '/usr/bin/python3 server.py --port 8000')])

	def test_a_line_of_tasklist_is_a_name_and_a_pid(self):
		parse = definitions('modules/inputs.py', 'parse_processes')['parse_processes']
		self.assertEqual(parse('"python.exe","4242","Console","1","12,345 K"\n', windows=True), [(4242, '', 'python.exe')])

	def test_the_picked_process_is_its_pid(self):
		class Error(Exception):
			pass

		class InputList:
			def __init__(self, placeholder):
				pass

			def __getitem__(self, items):
				self.items = items
				return self

			def __await__(self):
				# the reader picks the second row
				self.items[1].run()
				return iter(())

		ui = types.SimpleNamespace(InputList=InputList, InputListItem=lambda run, text, details='', annotation='': types.SimpleNamespace(run=run, text=text, details=details))
		scope = definitions('modules/inputs.py', 'SelectProcess', Input=object, ui=ui, dap=types.SimpleNamespace(Error=Error),
			core=types.SimpleNamespace(CancelledError=Error), list_processes=lambda: [(7, 'me', '/bin/zsh -l'), (4242, 'me', '/usr/bin/python3 server.py')])
		self.assertEqual(asyncio.run(scope['SelectProcess']().resolve()), '4242')
		self.assertTrue(scope['SelectProcess'].number)

	def test_the_variable_is_known_by_the_name_the_example_uses(self):
		source = (ROOT / 'modules' / 'project.py').read_text()
		self.assertIn("'command_pick_process'", source)
		self.assertIn('${command_pick_process}', (ROOT / 'examples' / 'cpp' / 'cpp.sublime-project').read_text())


class ExpansionTests(unittest.TestCase):
	def expand(self, json, variables):
		scope = definitions('modules/dap/configuration.py', 'async_expand_variables', re=__import__('re'), Any=object,
			ConfigurationVariables=dict, Error=Exception)
		return asyncio.run(scope['async_expand_variables'](json, variables))

	def variable(self, value, number):
		async def resolve():
			return value
		return types.SimpleNamespace(resolve=resolve, number=number)

	def test_a_pid_that_is_the_whole_value_is_a_number(self):
		self.assertEqual(self.expand({'pid': '${command_pick_process}'}, {'command_pick_process': self.variable('4242', True)}), {'pid': 4242})

	def test_inside_other_text_it_stays_text(self):
		self.assertEqual(self.expand('--pid=${command_pick_process}', {'command_pick_process': self.variable('4242', True)}), '--pid=4242')

	def test_another_variable_is_text_whatever_it_holds(self):
		self.assertEqual(self.expand('${port}', {'port': self.variable('8000', False)}), '8000')


if __name__ == '__main__':
	unittest.main()
