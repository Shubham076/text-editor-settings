from __future__ import annotations
from typing import TYPE_CHECKING, Any
from os import name

from .dap.configuration import Input, InputNamespace

from . import core
from . import ui
from . import dap
from . import environments

if TYPE_CHECKING:
	from .project import Project


class SelectProcess(Input):
	async def resolve(self):
		try:
			import psutil
		except ImportError:
			raise dap.Error('Unable to select a process, `psutil` is not available')

		items: list[ui.InputListItem] = []
		selected_proc: Any = None

		def select(proc: Any):
			nonlocal selected_proc
			selected_proc = proc

		for proc in psutil.process_iter(['pid', 'name', 'username']):
			items.append(ui.InputListItem(lambda proc=proc: select(proc), proc.name() + f'\t{proc.pid}' + f'\t{proc.username()}'))

		await ui.InputList('Select a process to start debugging')[items]

		if selected_proc:
			return f'{selected_proc["pid"]}'

		raise core.CancelledError()


class EnvironmentValues(InputNamespace):
	'''`${environment:NAME}`: the value of NAME in the selected environment, made for each start

	With environments to choose from and none selected, the first value that is used asks which,
	and the choice is the selection from then on. A value that is not in the selected environment
	(or in `"*"`) is an error that says so: nothing is guessed.

	A value that is asked for (`ask`, `pick`) is asked once however many times it is used: a
	configuration that has `${environment:PORT}` in two places, or two configurations of a compound
	that both have it, are one question. The answer is what the next start is offered first, so
	starting the same thing again is one press of enter.
	'''

	# the command palette is one place: a second question waits for the first to be answered
	asking: core.Future | None = None

	def __init__(self, project: Project):
		self.project = project
		self.selected: core.Future | None = None
		self.values: dict[str, core.Future] = {}

	async def resolve(self) -> str:
		raise dap.Error('`${environment:}` needs the name of a value: `${environment:API_URL}`')

	async def lookup(self, name: str) -> str:
		if name not in self.values:
			self.values[name] = core.run(self.value_of(name))
		return await self.values[name]

	async def value_of(self, name: str) -> str:
		if not self.selected:
			self.selected = core.run(self.selection())
		environment = await self.selected

		value = environments.values_of(self.project.shared_environment, environment).get(name)
		if not value:
			where = f'environment "{environment.name}"' if environment else '`debugger_environments`'
			raise dap.Error(f'${{environment:{name}}}: {name} is not in {where}')

		if value.kind == environments.FIXED:
			return value.text

		return await self.ask(value)

	async def selection(self) -> environments.Environment | None:
		'''The selected environment, asked for when there are environments and none is selected'''
		project = self.project
		if not project.environments or project.selected_environment:
			return project.selected_environment

		chosen: list[environments.Environment] = []
		items = [ui.InputListItem(lambda environment=environment: chosen.append(environment), environment.name) for environment in project.environments]
		await self.turn(ui.InputList('Environment')[items])
		if not chosen:
			raise core.CancelledError()

		project.set_environment(chosen[0].name)
		return chosen[0]

	async def ask(self, value: environments.Value) -> str:
		answers = self.project.environment_answers
		answered: list[str] = []

		if value.kind == environments.PICK:
			start = value.initial(answers.get(value.name))
			items = [ui.InputListItem(lambda option=option: answered.append(option.value), option.label) for option in value.options]
			index = next((index for index, option in enumerate(value.options) if option.value == start), 0)
			await self.turn(ui.InputList(value.title, index)[items])
		else:
			await self.turn(ui.InputText(answered.append, value.title, value.initial(answers.get(value.name))))

		if not answered:
			# escape is not an answer, and a configuration with a hole in it is not started
			raise core.CancelledError()

		answers[value.name] = answered[0]
		return answered[0]

	async def turn(self, question: Any):
		'''Asks `question` when nothing else is being asked'''
		while EnvironmentValues.asking:
			await EnvironmentValues.asking

		EnvironmentValues.asking = turn = core.Future()
		try:
			await question
		finally:
			EnvironmentValues.asking = None
			turn.set_result(None)
