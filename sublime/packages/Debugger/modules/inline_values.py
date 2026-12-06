'''Which values are written at the end of which lines while stopped in a frame

The variables of the frame are matched against the names written in the function, from its first
line down to the line that is stopped on: what is below has not run, and a value beside it would
be one it does not have yet.

Imports no sublime, so it can be exercised from a terminal (`tests/test_inline_values.py`).
'''

from __future__ import annotations

import re
from typing import Callable, Iterable

# `$` for php and javascript, where it is part of a name
IDENTIFIER = re.compile(r'[A-Za-z_$][A-Za-z0-9_$]*')

MAX_VALUE = 60
MAX_LINE = 150

# how far above the stopped line is read when nothing says where the function starts, and the most
# that is read when something does
LINES_WITHOUT_SYMBOL = 40
MAX_LINES = 300

# scopes that are not about the frame. An adapter is meant to mark these `expensive`, not all do
SKIPPED_SCOPES = ('global', 'globals', 'register', 'registers', 'static', 'statics', 'module', 'script', 'builtins')

DEFAULT_OPACITY = 0.75
DEFAULT_FONT_SIZE = '0.9em'

# The scopes a colour scheme styles the notes written beside the code with. A rule for `NOTE_SCOPE`
# is every note at once, one for a scope under it is that note alone:
#
#	{"scope": "markup.inline-note", "foreground": "#808080"},
#	{"scope": "markup.inline-note.debugger.value", "foreground": "#8a6d3b", "font_style": "italic"},
NOTE_SCOPE = 'markup.inline-note'
VALUE_SCOPE = 'markup.inline-note.debugger.value'
STOPPED_SCOPE = 'markup.inline-note.debugger.stopped'

# the preferences of sublime every package that writes such notes reads for their font (the Git
# package's inline blame does too). Their colour and style are the colour scheme's alone
FONT_FACE_PREFERENCE = 'inline_note.font_face'
FONT_SIZE_PREFERENCE = 'inline_note.font_size'

# what a colour or a font name is made of. Anything else would end the declaration it is written
# into and start another
_COLOR = re.compile(r'^[A-Za-z0-9#(),.%\s-]+$')
_FONT_FACE = re.compile(r'^[A-Za-z0-9 _.-]+$')


def font_size(value: object) -> float | None:
	'''A font size of the preferences, or None for one that is not a size'''
	if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
		return float(value)
	return None


def scheme_style(style: object) -> dict | None:
	'''What the colour scheme says about a note, from `view.style_for_scope` of its scope, or None

	Sublime answers for a scope no rule is about as well, with the colour of the text. What tells
	them apart is the line of the scheme the colour was read from, which only a rule has.
	'''
	if not isinstance(style, dict):
		return None
	themed: dict = {}
	source_line = style.get('source_line')
	color = style.get('foreground')
	if isinstance(source_line, int) and not isinstance(source_line, bool) and source_line >= 0:
		if isinstance(color, str) and _COLOR.match(color.strip()):
			themed['color'] = color.strip()
	words = [word for word in ('bold', 'italic') if style.get(word) is True]
	if words:
		themed['font_style'] = ' '.join(words)
	return themed or None


def style_css(
	scheme: dict | None = None,
	font_face: object = None,
	font_size_px: object = None,
	default_opacity: float = DEFAULT_OPACITY,
	default_font_size: str = DEFAULT_FONT_SIZE,
) -> str:
	'''The declarations a note beside the code is drawn with

	Its colour and its style (bold, italic) are the colour scheme's (`scheme`, see `scheme_style`),
	its font the `inline_note.font_face` and `inline_note.font_size` of the preferences. What none
	of them says is the file's: its font, its style, and its text colour, faded so that a note is
	not read as code.

	A value that makes no sense is passed over for what it would have been without it: a typo in a
	preference should not take the notes off the screen.
	'''
	scheme = scheme or {}

	color = scheme.get('color')
	if isinstance(color, str) and _COLOR.match(color.strip()):
		# the colour of a scheme is drawn as the scheme has it
		color_css = color.strip()
	else:
		color_css = f'color(var(--foreground) alpha({min(1.0, max(0.1, default_opacity)):g}))'

	style = scheme.get('font_style')
	words = style.lower().split() if isinstance(style, str) else []
	declarations = [
		f'color: {color_css}',
		f'font-style: {"italic" if "italic" in words else "normal"}',
		f'font-weight: {"bold" if "bold" in words else "normal"}',
	]

	size = font_size(font_size_px)
	declarations.append(f'font-size: {size:g}px' if size is not None else f'font-size: {default_font_size}')

	# last: a quoted face drops the declarations after it
	if isinstance(font_face, str) and _FONT_FACE.match(font_face.strip()):
		declarations.append(f'font-family: "{font_face.strip()}"')

	return '; '.join(declarations) + ';'


def is_frame_scope(name: str, expensive: bool = False, presentation_hint: str | None = None) -> bool:
	if expensive or presentation_hint == 'registers':
		return False
	return name.strip().lower() not in SKIPPED_SCOPES


def short_value(value: str, limit: int = MAX_VALUE) -> str:
	'''A value on one line and no longer than `limit`'''
	value = ' '.join(value.split())
	if len(value) > limit:
		value = value[: limit - 1].rstrip() + '…'
	return value


def first_line(stopped_line: int, symbol_lines: Iterable[int]) -> int:
	'''The line to read from, given the lines the symbols of the file are on (all 0 based)

	The last symbol at or above the stopped line is the function it is in, or something inside
	that function, and either way nothing above it belongs to the frame.
	'''
	above = [line for line in symbol_lines if line <= stopped_line]
	start = max(above) if above else stopped_line - LINES_WITHOUT_SYMBOL
	return max(0, start, stopped_line - MAX_LINES)


def returned_by(name: str) -> str | None:
	"""What a variable is the return value of, `None` when it is not one

	After stepping out of a function, or over a call, an adapter lists what came back among the
	locals of the frame, under a name that is not a name of the language: debugpy `(return) parse`,
	vscode-js-debug `Return value`, delve `~r0` for a result that has no name. `''` is a return
	value that does not say of what.
	"""
	name = name.strip()
	lowered = name.lower()

	if lowered.startswith('(return)'):
		function = name[len('(return)'):].strip()
		return f'{function}()' if function else ''
	if lowered in ('return value', 'return', '(return value)'):
		return ''
	if re.match(r'^~r\d+$', name):
		return ''
	return None


def returned_text(returned: list[tuple[str, str]], limit: int = MAX_LINE) -> str:
	"""`parse() returned 8080`, for what was just returned to the line that is stopped on"""
	parts = []
	for function, value in returned:
		value = short_value(value)
		parts.append(f'{function} returned {value}' if function else f'returned {value}')
	return short_value(', '.join(parts), limit)


def names_on_line(text: str, names: Iterable[str], is_code: Callable[[int], bool] | None = None) -> list[str]:
	'''The variables a line of source mentions, in the order it mentions them, each once

	A name after a `.`, `->` or `::` is a member of something else that happens to be called the
	same. `is_code` is asked about the column a name starts at, so one in a string or a comment
	can be left out.
	'''
	known = set(names)
	found: list[str] = []

	for match in IDENTIFIER.finditer(text):
		name = match.group(0)
		if name not in known or name in found:
			continue

		before = text[: match.start()].rstrip()
		if before.endswith('.') and not before.endswith('..'):
			continue
		if before.endswith('->') or before.endswith('::'):
			continue

		if is_code and not is_code(match.start()):
			continue

		found.append(name)

	return found


def line_text(pairs: list[tuple[str, str]], limit: int = MAX_LINE) -> str:
	'''`a = 1, b = "x"`, cut to whole variables that fit in `limit`'''
	text = ''
	for name, value in pairs:
		part = f'{name} = {short_value(value)}'
		candidate = f'{text}, {part}' if text else part
		if len(candidate) > limit:
			if not text:
				return short_value(part, limit)
			return text + ', …'
		text = candidate
	return text


def values_by_line(
	lines: Iterable[tuple[int, str]],
	values: dict[str, str],
	is_code: Callable[[int, int], bool] | None = None,
) -> dict[int, str]:
	'''What is written at the end of each line, for the lines that mention a variable

	`lines` are `(line, text)` and `is_code` is asked about `(line, column)`.
	'''
	result: dict[int, str] = {}

	for line, text in lines:
		check = (lambda column, line=line: is_code(line, column)) if is_code else None
		found = names_on_line(text, values, check)
		if found:
			result[line] = line_text([(name, values[name]) for name in found])

	return result
