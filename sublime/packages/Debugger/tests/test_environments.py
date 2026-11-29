from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location('_environments_test', ROOT / 'modules' / 'environments.py')
environments = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = environments
spec.loader.exec_module(environments)


EXAMPLE = {
	'*': {'LOG_LEVEL': 'debug', 'TEST': {'ask': 'Test to run', 'default': 'test_login'}},
	'Local': {'API_URL': 'http://localhost:8080', 'PORT': 8080},
	'Staging': {'API_URL': 'https://staging.shop.test', 'LOG_LEVEL': 'info', 'REGION': {'pick': ['eu', {'label': 'US East', 'value': 'us'}], 'default': 'us'}},
}


class ReadTests(unittest.TestCase):
	'''What `debugger_environments` defines'''

	def test_the_environments_in_order_and_the_shared_values_apart(self):
		found, shared, problems = environments.read(EXAMPLE)
		self.assertEqual([environment.name for environment in found], ['Local', 'Staging'])
		self.assertEqual(list(shared.values), ['LOG_LEVEL', 'TEST'])
		self.assertEqual(problems, [])

	def test_text_is_used_as_it_is_and_a_number_is_the_text_it_was_written_as(self):
		found, _, _ = environments.read(EXAMPLE)
		local = found[0].values
		self.assertEqual((local['API_URL'].kind, local['API_URL'].text), (environments.FIXED, 'http://localhost:8080'))
		self.assertEqual(local['PORT'].text, '8080')
		self.assertEqual(environments.value('VERBOSE', True).text, 'true')

	def test_ask_is_text_with_its_question_and_default(self):
		value = environments.value('TEST', {'ask': 'Test to run', 'default': 'test_login'})
		self.assertEqual((value.kind, value.title, value.text), (environments.ASK, 'Test to run', 'test_login'))
		# with no question of its own, the name is what is asked
		self.assertEqual(environments.value('TEST', {'ask': ''}).title, 'TEST')

	def test_pick_is_a_list_of_text_or_label_and_value(self):
		value = environments.value('REGION', {'pick': ['eu', {'label': 'US East', 'value': 'us'}, 3]})
		self.assertEqual(value.kind, environments.PICK)
		self.assertEqual([(option.label, option.value) for option in value.options], [('eu', 'eu'), ('US East', 'us'), ('3', '3')])

	def test_the_selected_environment_wins_over_the_shared_values(self):
		found, shared, _ = environments.read(EXAMPLE)
		staging = environments.values_of(shared, found[1])
		self.assertEqual(staging['LOG_LEVEL'].text, 'info')
		self.assertEqual(set(staging), {'LOG_LEVEL', 'TEST', 'API_URL', 'REGION'})
		# with none selected, only the shared ones
		self.assertEqual(set(environments.values_of(shared, None)), {'LOG_LEVEL', 'TEST'})

	def test_what_is_wrong_is_said_and_the_rest_is_kept(self):
		found, _, problems = environments.read({
			'Local': {'GOOD': 'x', 'LIST': ['a'], 'BOTH': {'ask': 'a', 'pick': ['b']}, 'EMPTY': {'pick': []}, 'NEITHER': {'default': 'x'}, 'a:b': 'x'},
			'Broken': 'not an object',
		})
		self.assertEqual([environment.name for environment in found], ['Local'])
		self.assertEqual(list(found[0].values), ['GOOD'])
		self.assertEqual(len(problems), 6)
		for text in ('`LIST` is text', '`BOTH` has both', '`EMPTY`: `pick` is the list', '`NEITHER` is text', "'a:b'", '"Broken" is an object'):
			self.assertTrue(any(text in problem for problem in problems), text)

	def test_nothing_defined_is_nothing_to_choose(self):
		self.assertEqual(environments.read(None)[0], [])
		self.assertEqual(environments.read(['a'])[2], ['`debugger_environments` is an object: {"Local": {"API_URL": "http://localhost:8080"}}'])

	def test_a_question_starts_on_the_last_answer_or_else_the_default(self):
		ask = environments.value('TEST', {'ask': 'Test', 'default': 'test_login'})
		self.assertEqual(ask.initial(None), 'test_login')
		self.assertEqual(ask.initial('test_checkout'), 'test_checkout')
		pick = environments.value('REGION', {'pick': ['eu', 'us'], 'default': 'us'})
		self.assertEqual(pick.initial(None), 'us')
		# an answer that is no longer a choice is not offered
		self.assertEqual(pick.initial('ap'), 'us')
		self.assertEqual(environments.value('REGION', {'pick': ['eu', 'us']}).initial(None), 'eu')


class Project:
	'''What `EnvironmentValues` needs of the project'''

	def __init__(self, json, selected=None):
		self.environments, self.shared_environment, _ = environments.read(json)
		self.environment_name = selected
		self.environment_answers = {}
		self.selections = []

	@property
	def selected_environment(self):
		return next((environment for environment in self.environments if environment.name == self.environment_name), None)

	def set_environment(self, name):
		self.environment_name = name
		self.selections.append(name)


class EnvironmentValuesTests(unittest.TestCase):
	'''`inputs.EnvironmentValues` with a command palette that answers what the test says'''

	def setUp(self):
		loop = asyncio.new_event_loop()
		asyncio.set_event_loop(loop)
		self.addCleanup(loop.close)
		self.loop = loop
		self.asked = []
		# what the next question is answered with, `None` for escape
		self.replies = []
		test = self

		class InputText:
			def __init__(self, run, placeholder=None, initial=None):
				self.run, self.placeholder, self.initial = run, placeholder, initial

			def __await__(self):
				return self.answer().__await__()

			async def answer(self):
				test.asked.append(('text', self.placeholder, self.initial))
				await asyncio.sleep(0)
				reply = test.replies.pop(0)
				if reply is not None:
					self.run(reply)

		class InputListItem:
			def __init__(self, run, text):
				self.run, self.text = run, text

		class InputList:
			def __init__(self, placeholder='', index=0):
				self.placeholder, self.index, self.values = placeholder, index, []

			def __getitem__(self, values):
				self.values = values
				return self

			def __await__(self):
				return self.answer().__await__()

			async def answer(self):
				test.asked.append(('list', self.placeholder, [item.text for item in self.values], self.index))
				await asyncio.sleep(0)
				reply = test.replies.pop(0)
				if reply is not None:
					self.values[reply].run()

		class Input:
			pass

		class InputNamespace(Input):
			pass

		core = types.ModuleType('_ev.core')
		core.Future = lambda: loop.create_future()
		core.CancelledError = asyncio.CancelledError
		core.run = lambda coroutine: loop.create_task(coroutine)
		ui = types.ModuleType('_ev.ui')
		ui.InputText, ui.InputList, ui.InputListItem = InputText, InputList, InputListItem
		dap = types.ModuleType('_ev.dap')
		dap.Error = RuntimeError
		dap.__path__ = []
		package = types.ModuleType('_ev')
		package.__path__ = []
		modules = {
			'_ev': package, '_ev.core': core, '_ev.ui': ui, '_ev.dap': dap,
			'_ev.dap.configuration': types.SimpleNamespace(Input=Input, InputNamespace=InputNamespace), '_ev.environments': environments,
		}
		patcher = patch.dict(sys.modules, modules)
		patcher.start()
		self.addCleanup(patcher.stop)

		module_spec = importlib.util.spec_from_file_location('_ev.inputs', ROOT / 'modules' / 'inputs.py')
		module = importlib.util.module_from_spec(module_spec)
		module_spec.loader.exec_module(module)
		self.EnvironmentValues = module.EnvironmentValues

	def run_all(self, *coroutines):
		async def gather():
			return await asyncio.gather(*coroutines, return_exceptions=True)
		return self.loop.run_until_complete(gather())

	def test_a_fixed_value_of_the_selected_environment_is_not_asked_for(self):
		project = Project(EXAMPLE, 'Staging')
		values = self.EnvironmentValues(project)
		self.assertEqual(self.run_all(values.lookup('API_URL'), values.lookup('LOG_LEVEL')), ['https://staging.shop.test', 'info'])
		self.assertEqual(self.asked, [])

	def test_a_shared_value_is_there_in_every_environment(self):
		values = self.EnvironmentValues(Project(EXAMPLE, 'Local'))
		self.assertEqual(self.run_all(values.lookup('LOG_LEVEL')), ['debug'])

	def test_a_name_the_environment_does_not_have_is_an_error_that_names_both(self):
		values = self.EnvironmentValues(Project(EXAMPLE, 'Local'))
		error, = self.run_all(values.lookup('REGION'))
		self.assertIsInstance(error, RuntimeError)
		self.assertEqual(str(error), '${environment:REGION}: REGION is not in environment "Local"')

	def test_with_none_selected_the_environments_are_offered_first_and_the_choice_is_kept(self):
		project = Project(EXAMPLE)
		self.replies = [1]
		values = self.EnvironmentValues(project)
		# two values at once: one question, and both are of the chosen environment
		self.assertEqual(self.run_all(values.lookup('API_URL'), values.lookup('LOG_LEVEL')), ['https://staging.shop.test', 'info'])
		self.assertEqual(self.asked, [('list', 'Environment', ['Local', 'Staging'], 0)])
		self.assertEqual(project.selections, ['Staging'])
		# the next start does not ask again
		self.assertEqual(self.run_all(self.EnvironmentValues(project).lookup('API_URL')), ['https://staging.shop.test'])
		self.assertEqual(len(self.asked), 1)

	def test_escape_on_the_environments_cancels_the_start_and_selects_nothing(self):
		project = Project(EXAMPLE)
		self.replies = [None]
		error, = self.run_all(self.EnvironmentValues(project).lookup('API_URL'))
		self.assertIsInstance(error, asyncio.CancelledError)
		self.assertEqual(project.selections, [])

	def test_a_selection_that_is_no_longer_an_environment_is_asked_again(self):
		project = Project(EXAMPLE, 'Removed')
		self.replies = [0]
		self.assertEqual(self.run_all(self.EnvironmentValues(project).lookup('API_URL')), ['http://localhost:8080'])
		self.assertEqual(project.selections, ['Local'])

	def test_only_shared_values_need_no_selection(self):
		project = Project({'*': {'LOG_LEVEL': 'debug'}})
		self.assertEqual(self.run_all(self.EnvironmentValues(project).lookup('LOG_LEVEL')), ['debug'])
		self.assertEqual(self.asked, [])
		error, = self.run_all(self.EnvironmentValues(project).lookup('API_URL'))
		self.assertEqual(str(error), '${environment:API_URL}: API_URL is not in `debugger_environments`')

	def test_ask_is_asked_once_however_often_it_is_used_and_offered_the_last_answer_next_time(self):
		project = Project(EXAMPLE, 'Local')
		self.replies = ['test_checkout', 'test_refund']
		values = self.EnvironmentValues(project)
		self.assertEqual(self.run_all(values.lookup('TEST'), values.lookup('TEST')), ['test_checkout', 'test_checkout'])
		self.assertEqual(self.run_all(self.EnvironmentValues(project).lookup('TEST')), ['test_refund'])
		self.assertEqual(self.asked, [('text', 'Test to run', 'test_login'), ('text', 'Test to run', 'test_checkout')])

	def test_pick_offers_the_labels_and_is_the_value(self):
		project = Project(EXAMPLE, 'Staging')
		self.replies = [0, 0]
		self.assertEqual(self.run_all(self.EnvironmentValues(project).lookup('REGION')), ['eu'])
		self.assertEqual(self.asked[0], ('list', 'REGION', ['eu', 'US East'], 1))
		# the next start starts on the last choice
		self.run_all(self.EnvironmentValues(project).lookup('REGION'))
		self.assertEqual(self.asked[1][3], 0)

	def test_two_questions_at_once_are_asked_one_after_the_other(self):
		project = Project(EXAMPLE, 'Staging')
		self.replies = ['test_checkout', 1]
		values = self.EnvironmentValues(project)
		self.assertEqual(self.run_all(values.lookup('TEST'), values.lookup('REGION')), ['test_checkout', 'us'])
		self.assertEqual([asked[0] for asked in self.asked], ['text', 'list'])

	def test_escape_is_not_an_answer_and_the_next_question_is_still_asked(self):
		project = Project(EXAMPLE, 'Staging')
		self.replies = [None, 0]
		values = self.EnvironmentValues(project)
		first, second = self.run_all(values.lookup('TEST'), values.lookup('REGION'))
		self.assertIsInstance(first, asyncio.CancelledError)
		self.assertEqual(second, 'eu')
		self.assertEqual(project.environment_answers, {'REGION': 'eu'})


if __name__ == '__main__':
	unittest.main()
