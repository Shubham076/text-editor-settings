from __future__ import annotations

import ast
from pathlib import Path
import textwrap
import types
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]


def method(path: str, owner: str, name: str, **names):
	'''The function `name` of the class `owner` in `path`, on its own: decorators dropped, `names` its globals'''
	source = (ROOT / path).read_text()
	cls = next(node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.ClassDef) and node.name == owner)
	node = next(node for node in cls.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name)
	node.decorator_list = []
	scope = dict(names)
	exec('from __future__ import annotations\n' + textwrap.dedent(ast.unparse(node)), scope)
	return scope[name]


def drive(coroutine):
	try:
		coroutine.send(None)
	except StopIteration:
		return
	raise AssertionError('the coroutine waited on something that was not ready')


async def ready(value=None):
	return value


class RunToLineTests(unittest.TestCase):
	def debugger(self, on_line=(), paused=True):
		added = types.SimpleNamespace(enabled=True)
		source = types.SimpleNamespace(breakpoints=[], remove=Mock(), toggle_remove_once_hit=Mock(),
			get_breakpoints_on_line=Mock(return_value=list(on_line)), add_breakpoint=Mock(return_value=added))
		session = types.SimpleNamespace(is_paused=paused, resume=Mock(return_value='resumed'))
		debugger = types.SimpleNamespace(run_to_current_line_breakpoint=None, session=session,
			breakpoints=types.SimpleNamespace(source=source),
			project=types.SimpleNamespace(current_file_line_column=lambda: ('/a.py', 12, 7)))
		return debugger, source, session, added

	def run_to_line(self, debugger):
		core = types.SimpleNamespace(run=Mock())
		method('modules/debugger.py', 'Debugger', 'run_to_current_line', core=core)(debugger)
		return core

	def test_a_breakpoint_that_goes_once_hit_is_put_on_the_line_and_the_program_resumes(self):
		debugger, source, session, added = self.debugger()
		core = self.run_to_line(debugger)
		# on the line, not on the column of the caret
		source.add_breakpoint.assert_called_once_with('/a.py', 12)
		source.toggle_remove_once_hit.assert_called_once_with(added)
		self.assertIs(debugger.run_to_current_line_breakpoint, added)
		core.run.assert_called_once_with('resumed')

	def test_a_line_that_has_a_breakpoint_gets_no_other(self):
		debugger, source, session, _ = self.debugger(on_line=[types.SimpleNamespace(enabled=True)])
		core = self.run_to_line(debugger)
		source.add_breakpoint.assert_not_called()
		core.run.assert_called_once_with('resumed')

	def test_the_one_of_an_earlier_run_that_was_never_reached_is_taken_away(self):
		debugger, source, session, added = self.debugger()
		earlier = types.SimpleNamespace(enabled=True)
		source.breakpoints.append(earlier)
		debugger.run_to_current_line_breakpoint = earlier
		self.run_to_line(debugger)
		source.remove.assert_called_once_with(earlier)
		self.assertIs(debugger.run_to_current_line_breakpoint, added)

	def test_one_that_was_hit_and_is_gone_is_not_removed_again(self):
		debugger, source, session, _ = self.debugger()
		debugger.run_to_current_line_breakpoint = types.SimpleNamespace(enabled=True)
		self.run_to_line(debugger)
		source.remove.assert_not_called()


class RefreshValuesTests(unittest.TestCase):
	def refresh(self, session):
		core = types.SimpleNamespace(run=Mock())
		debugger = types.SimpleNamespace(session=session, watch=types.SimpleNamespace(evaluate=Mock()))
		method('modules/debugger.py', 'Debugger', 'refresh_values', core=core, dap=types.SimpleNamespace())(debugger, session)
		return core, debugger

	def test_the_scopes_and_the_watches_of_the_selected_frame_are_read_again(self):
		session = types.SimpleNamespace(is_paused=True, selected_frame='frame', refresh_scopes=Mock(return_value='scopes'))
		core, debugger = self.refresh(session)
		session.refresh_scopes.assert_called_once_with('frame')
		core.run.assert_called_once_with('scopes')
		debugger.watch.evaluate.assert_called_once_with(session, 'frame')

	def test_nothing_is_read_while_the_program_runs(self):
		session = types.SimpleNamespace(is_paused=False, selected_frame='frame', refresh_scopes=Mock())
		core, debugger = self.refresh(session)
		session.refresh_scopes.assert_not_called()
		debugger.watch.evaluate.assert_not_called()

	def test_an_expression_typed_in_the_console_is_followed_by_a_refresh(self):
		session = types.SimpleNamespace(evaluate_expression=lambda command, context: ready(types.SimpleNamespace(variablesReference=0, result='5')))
		debugger = types.SimpleNamespace(current_session=session, console=Mock(), refresh_values=Mock())
		dap = types.SimpleNamespace(Error=type('Error', (Exception,), {}))
		drive(method('modules/debugger.py', 'Debugger', '_on_console_input', core=Mock(), dap=dap)(debugger, 'x = 5'))
		debugger.console.write_evaluated.assert_called_once()
		debugger.refresh_values.assert_called_once_with(session)

	def test_a_value_set_on_a_variable_is_followed_by_a_refresh(self):
		session = types.SimpleNamespace(set_variable=lambda reference, name, value: ready(types.SimpleNamespace(value='6', variablesReference=0)))
		variable = types.SimpleNamespace(containerVariablesReference=3, session=session, name='x', value='5', variablesReference=0, fetched=1)
		view = types.SimpleNamespace(variable=variable, dirty=Mock(), debugger=types.SimpleNamespace(refresh_values=Mock()))
		dap = types.SimpleNamespace(Error=type('Error', (Exception,), {}))
		drive(method('modules/views/variable.py', 'VariableView', 'on_edit_variable', core=Mock(), dap=dap)(view, '6'))
		self.assertEqual(variable.value, '6')
		view.debugger.refresh_values.assert_called_once_with(session)


class VariableExpressionTests(unittest.TestCase):
	def view(self, name, evaluate_name):
		view = types.SimpleNamespace(variable=types.SimpleNamespace(name=name, evaluateName=evaluate_name),
			debugger=types.SimpleNamespace(watch=types.SimpleNamespace(add=Mock())))
		view.expression = lambda: method('modules/views/variable.py', 'VariableView', 'expression')(view)
		return view

	def test_a_nested_variable_is_watched_by_what_evaluates_to_it(self):
		view = self.view('city', 'user.address.city')
		method('modules/views/variable.py', 'VariableView', 'add_watch')(view)
		view.debugger.watch.add.assert_called_once_with('user.address.city')

	def test_it_is_copied_as_that_expression_too(self):
		view = self.view('city', 'user.address.city')
		sublime = types.SimpleNamespace(set_clipboard=Mock())
		method('modules/views/variable.py', 'VariableView', 'copy_expr', sublime=sublime)(view)
		sublime.set_clipboard.assert_called_once_with('user.address.city')

	def test_a_variable_the_adapter_gives_no_expression_for_keeps_its_name(self):
		view = self.view('x', None)
		method('modules/views/variable.py', 'VariableView', 'add_watch')(view)
		view.debugger.watch.add.assert_called_once_with('x')


class InvalidatedTests(unittest.TestCase):
	def invalidate(self, areas, frame='frame'):
		core = types.SimpleNamespace(run=Mock())
		session = types.SimpleNamespace(selected_frame=frame, refresh_threads=Mock(), refresh_scopes=Mock(return_value='scopes'))
		method('modules/dap/session.py', 'Session', 'on_invalidated_event', core=core, api=types.SimpleNamespace())(session, types.SimpleNamespace(areas=areas))
		return session

	def test_variables_reads_the_variables_and_not_the_threads(self):
		session = self.invalidate(['variables'])
		session.refresh_scopes.assert_called_once_with('frame')
		session.refresh_threads.assert_not_called()

	def test_threads_and_stacks_read_the_threads_and_not_the_variables(self):
		for area in ('threads', 'stacks'):
			session = self.invalidate([area])
			session.refresh_threads.assert_called_once()
			session.refresh_scopes.assert_not_called()

	def test_no_areas_all_or_an_unknown_one_reads_everything(self):
		for areas in (None, [], ['all'], ['locations']):
			session = self.invalidate(areas)
			session.refresh_threads.assert_called_once()
			session.refresh_scopes.assert_called_once_with('frame')

	def test_without_a_selected_frame_there_are_no_variables_to_read(self):
		session = self.invalidate(['variables'], frame=None)
		session.refresh_scopes.assert_not_called()


if __name__ == '__main__':
	unittest.main()
