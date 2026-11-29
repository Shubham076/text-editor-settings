from __future__ import annotations

import ast
import asyncio
import copy
from pathlib import Path
import re
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Error(Exception):
	pass


class Literal:
	def __init__(self, value):
		self.value = value

	async def resolve(self):
		return self.value


class Counter:
	'''A variable that is asked for, and counts how often'''

	def __init__(self, *answers):
		self.answers = list(answers)
		self.asked = 0

	async def resolve(self):
		self.asked += 1
		return self.answers.pop(0)


class Namespace:
	'''`${environment:NAME}`: each name looked up in `values`, a value or a `Counter`'''

	def __init__(self, **values):
		self.values = values
		self.looked_up = []

	async def resolve(self):
		raise Error('used on its own')

	async def lookup(self, name):
		self.looked_up.append(name)
		if name not in self.values:
			raise Error(f'{name} is not in environment "Local"')
		value = self.values[name]
		return await value.resolve() if isinstance(value, Counter) else value


def expanders():
	'''`async_expand_variables` and `async_expand_variables_and_platform`, compiled on their own'''
	module = ast.parse((ROOT / 'modules/dap/configuration.py').read_text())
	names = ('async_expand_variables', 'async_expand_variables_and_platform')
	functions = [node for node in module.body if isinstance(node, ast.AsyncFunctionDef) and node.name in names]
	tree = ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0), *functions], type_ignores=[])
	namespace = {
		're': re, 'Error': Error, 'InputLiteral': Literal, 'cast': lambda _, value: value,
		'core': types.SimpleNamespace(platform=types.SimpleNamespace(osx=True, linux=False, windows=False)),
	}
	exec(compile(ast.fix_missing_locations(tree), 'configuration.py', 'exec'), namespace)
	return namespace['async_expand_variables'], namespace['async_expand_variables_and_platform']


expand, expand_configuration = expanders()


def configuration():
	return {
		'name': 'Run one test',
		'program': '${project_path}/main.py',
		'args': ['-k', '${environment:TEST}', '--file', '${file}'],
		'env': {'MODE': '${environment:MODE}', 'NESTED': {'deep': ['${file}']}},
		'osx': {'cwd': '${project_path}/mac'},
	}


class ExpansionTests(unittest.TestCase):
	def test_variables_are_filled_in_at_every_depth(self):
		variables = {'project_path': Literal('/project'), 'file': Literal('/project/a.py'), 'environment:': Namespace(TEST='test_login', MODE='fast')}
		_, expanded = asyncio.run(expand_configuration(configuration(), variables))
		self.assertEqual(expanded['program'], '/project/main.py')
		self.assertEqual(expanded['args'], ['-k', 'test_login', '--file', '/project/a.py'])
		self.assertEqual(expanded['env'], {'MODE': 'fast', 'NESTED': {'deep': ['/project/a.py']}})
		# what the platform sets is laid over the rest, and filled in like the rest
		self.assertEqual(expanded['cwd'], '/project/mac')

	def test_the_configuration_is_left_as_it_was_written(self):
		written = configuration()
		before = copy.deepcopy(written)
		variables = {'project_path': Literal('/project'), 'file': Literal('/project/a.py'), 'environment:': Namespace(TEST='test_login', MODE='fast')}
		_, expanded = asyncio.run(expand_configuration(written, variables))

		self.assertEqual(written, before)
		# and nothing of the result is the configurations own: adding to it does not reach back
		expanded['args'].append('--added')
		expanded['env']['NESTED']['deep'].append('added')
		self.assertEqual(written, before)

	def test_the_second_start_asks_again_and_looks_the_file_up_again(self):
		written = configuration()
		test, mode = Counter('test_login', 'test_logout'), Counter('fast', 'slow')

		def variables(file):
			return {'project_path': Literal('/project'), 'file': Literal(file), 'environment:': Namespace(TEST=test, MODE=mode)}

		_, first = asyncio.run(expand_configuration(written, variables('/project/a.py')))
		_, second = asyncio.run(expand_configuration(written, variables('/project/b.py')))

		self.assertEqual(first['args'], ['-k', 'test_login', '--file', '/project/a.py'])
		self.assertEqual(second['args'], ['-k', 'test_logout', '--file', '/project/b.py'])
		self.assertEqual(second['env']['MODE'], 'slow')
		self.assertEqual((test.asked, mode.asked), (2, 2))

	def test_a_variable_there_is_no_value_for_is_an_error_that_names_it(self):
		with self.assertRaises(Error) as raised:
			asyncio.run(expand({'args': ['${missing}']}, {'file': Literal('a.py'), 'environment:': Namespace()}))
		self.assertIn('${missing}', str(raised.exception))
		self.assertIn('${file}', str(raised.exception))
		# a namespace is listed as what it is written as
		self.assertIn('${environment:NAME}', str(raised.exception))

	def test_a_name_the_namespace_does_not_have_is_its_own_error(self):
		with self.assertRaises(Error) as raised:
			asyncio.run(expand({'args': ['${environment:REGION}']}, {'environment:': Namespace(API_URL='x')}))
		self.assertEqual(str(raised.exception), 'REGION is not in environment "Local"')

	def test_a_variable_of_its_own_wins_over_the_namespace(self):
		namespace = Namespace(API_URL='from the environment')
		value = asyncio.run(expand('${environment:API_URL}', {'environment:API_URL': Literal('own'), 'environment:': namespace}))
		self.assertEqual(value, 'own')
		self.assertEqual(namespace.looked_up, [])

	def test_a_prefix_without_a_namespace_is_an_unknown_variable(self):
		with self.assertRaises(Error) as raised:
			asyncio.run(expand('${other:API_URL}', {'file': Literal('a.py')}))
		self.assertIn('Unable to expand variable ${other:API_URL}', str(raised.exception))

	def test_an_input_says_inputs_were_removed_and_what_to_write_instead(self):
		with self.assertRaises(Error) as raised:
			asyncio.run(expand({'args': ['${input:testName}']}, {'file': Literal('a.py'), 'environment:': Namespace()}))
		message = str(raised.exception)
		self.assertTrue(message.startswith('${input:testName}: debugger inputs were removed'), message)
		self.assertIn('${environment:testName}', message)

	def test_with_no_variables_at_all_nothing_is_looked_up(self):
		# the command of a terminal an adapter asked for: a `${...}` in it is the shells
		written = {'name': 'Terminal', 'cmd': ['sh', '-c', 'echo ${HOME}']}
		_, expanded = asyncio.run(expand_configuration(written, {}))
		self.assertEqual(expanded['cmd'], ['sh', '-c', 'echo ${HOME}'])
		self.assertIsNot(expanded['cmd'], written['cmd'])

	def test_variables_of_the_configuration_itself_are_used_and_taken_out(self):
		written = {'name': 'Example', 'program': '${project_path}/main.py', '$': {'project_path': '/examples/python'}}
		_, expanded = asyncio.run(expand_configuration(written, {'project_path': Literal('/project')}))
		self.assertEqual(expanded, {'name': 'Example', 'program': '/examples/python/main.py'})
		self.assertIn('$', written)
