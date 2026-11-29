'''`debugger_environments`: named sets of values a configuration or a task uses as `${environment:NAME}`

	"debugger_environments": {
		"*":       {"LOG_LEVEL": "debug", "TEST": {"ask": "Test to run", "default": "test_login"}},
		"Local":   {"API_URL": "http://localhost:8080"},
		"Staging": {"API_URL": "https://staging.shop.test", "REGION": {"pick": ["eu", "us"]}}
	}

One environment is selected at a time, on the bar or with `Debugger: Select Environment`, and is
remembered with the project. `"*"` is laid under every environment: the selected one wins.

A value is text, and is used as it is. `{"ask": "Test to run"}` is asked for as text and
`{"pick": [...]}` offers a list, each time something that is started uses it, offering the last
answer first.

What is defined is read here; asking is the editors (`inputs.EnvironmentValues`). Imports no
sublime, so it can be exercised from a terminal (`tests/test_environments.py`).
'''

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# the environment laid under every other
SHARED = '*'

# the prefix of a value as it is written in a configuration: `${environment:NAME}`
PREFIX = 'environment:'

FIXED = 'fixed'
ASK = 'ask'
PICK = 'pick'


class DefinitionError(Exception):
	pass


@dataclass
class Option:
	'''One choice of a `pick`: what is shown and what it stands for'''

	label: str
	value: str


@dataclass
class Value:
	name: str
	kind: str
	# the value of a fixed one, the default of one that is asked for
	text: str = ''
	# what is asked: the `ask` text, or the name
	title: str = ''
	options: list[Option] = field(default_factory=list)

	def initial(self, last: str | None) -> str:
		'''What a question starts on: the answer of the last time, or else the default

		For a list that is the choice the cursor starts on, and an answer that is no longer one
		of the choices is not offered.
		'''
		candidates = [last, self.text]
		if self.kind == PICK:
			values = [option.value for option in self.options]
			return next((value for value in candidates if value in values), values[0] if values else '')

		return next((value for value in candidates if value), '')


@dataclass
class Environment:
	name: str
	values: dict[str, Value] = field(default_factory=dict)


def _text(value: Any) -> str | None:
	# 8080 or true is what was meant, and what is put into a configuration is text
	if isinstance(value, bool):
		return 'true' if value else 'false'
	if isinstance(value, (int, float)):
		return f'{value:g}'
	if isinstance(value, str):
		return value
	return None


def value(name: str, json: Any) -> Value:
	'''One value of an environment, or an `DefinitionError` that says what is wrong with it'''
	text = _text(json)
	if text is not None:
		return Value(name, FIXED, text)

	if not isinstance(json, dict):
		raise DefinitionError(f'`{name}` is text, {{"ask": "what is asked"}} or {{"pick": ["a", "b"]}}')

	if ASK in json and PICK in json:
		raise DefinitionError(f'`{name}` has both `ask` and `pick`: it is one or the other')

	default = _text(json.get('default')) or ''

	if ASK in json:
		ask = json[ASK]
		title = ask if isinstance(ask, str) and ask.strip() else name
		return Value(name, ASK, default, title)

	if PICK in json:
		listed = json[PICK]
		if not isinstance(listed, list) or not listed:
			raise DefinitionError(f'`{name}`: `pick` is the list to choose from')

		options: list[Option] = []
		for item in listed:
			if isinstance(item, dict):
				option_value = _text(item.get('value')) or ''
				label = _text(item.get('label')) or option_value
			else:
				option_value = label = _text(item) or ''
			if not label:
				raise DefinitionError(f'`{name}`: a choice is text, or {{"label": "shown", "value": "used"}}')
			options.append(Option(label, option_value))

		return Value(name, PICK, default, name, options)

	raise DefinitionError(f'`{name}` is text, {{"ask": "what is asked"}} or {{"pick": ["a", "b"]}}')


def read(json: Any) -> tuple[list[Environment], Environment, list[str]]:
	'''The environments that can be selected, the shared values (`"*"`), and what is wrong with the rest

	A value that is wrong is left out and said, the rest of its environment is still there.
	'''
	environments: list[Environment] = []
	shared = Environment(SHARED)
	problems: list[str] = []

	if json is None:
		return environments, shared, problems

	if not isinstance(json, dict):
		problems.append('`debugger_environments` is an object: {"Local": {"API_URL": "http://localhost:8080"}}')
		return environments, shared, problems

	for name, values in json.items():
		if not isinstance(values, dict):
			problems.append(f'environment "{name}" is an object of values: {{"API_URL": "http://localhost:8080"}}')
			continue

		environment = shared if name == SHARED else Environment(name)
		for key, entry in values.items():
			if not key or '}' in key or ':' in key:
				problems.append(f'environment "{name}": a name cannot be empty or have `}}` or `:` in it: {key!r}')
				continue
			try:
				environment.values[key] = value(key, entry)
			except DefinitionError as error:
				problems.append(f'environment "{name}": {error}')

		if environment is not shared:
			environments.append(environment)

	return environments, shared, problems


def values_of(shared: Environment, environment: Environment | None) -> dict[str, Value]:
	'''What `${environment:NAME}` can be with `environment` selected: the shared values under its own'''
	values = dict(shared.values)
	if environment:
		values.update(environment.values)
	return values
