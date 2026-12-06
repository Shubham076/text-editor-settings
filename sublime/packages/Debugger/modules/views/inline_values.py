from __future__ import annotations
from typing import TYPE_CHECKING

import sublime

from .. import ui
from .. import dap
from .. import inline_values
from ..variable_format import value_summary

if TYPE_CHECKING:
	from .selected_line import SelectedLine

# the scopes of a frame that are asked for their variables. Locals and arguments come first with
# every adapter, and what is past the first few is a closure of a closure
MAX_SCOPES = 3

HTML = """
	<body id="debugger-inline-values">
		<style>
			div.values {{
				/* beside the code and not part of it: faded and a little smaller, in the font of the
				   file, unless the colour scheme or the preferences say otherwise (`style`) */
				{}
				padding-left: 2rem;
			}}
		</style>
		<div class="values">{}</div>
	</body>
"""


# the regions that are on the lines with inline values at their end. The stopped line is the
# region `debugger.selection`
NOTES_KEY = 'debugger.inline_values'


def notes_changed(view: sublime.View):
	'''The lines the debugger writes at the end of are not the ones they were

	The Git package's inline blame keeps off them, and is told here to look again. Nothing
	happens without that package: a command nobody has is not run.
	'''
	view.run_command('git_inline_blame_refresh')


def note_css(view: sublime.View, scope: str, **defaults) -> str:
	'''The css of a note beside the code of `view`: `scope` is what the colour scheme styles it by'''
	settings = view.settings()
	return inline_values.style_css(
		inline_values.scheme_style(view.style_for_scope(scope)),
		settings.get(inline_values.FONT_FACE_PREFERENCE),
		settings.get(inline_values.FONT_SIZE_PREFERENCE),
		**defaults,
	)


def style(view: sublime.View) -> str:
	'''The css of an inline value'''
	return note_css(view, inline_values.VALUE_SCOPE)


def stopped_style(view: sublime.View) -> str:
	'''The css of the note at the end of the stopped line that says why it stopped

	It sits on the highlight of the stopped line, where the text colour is the one that reads in a
	light scheme and a dark one, so it is barely faded unless the scheme has a colour for it.
	'''
	return note_css(view, inline_values.STOPPED_SCOPE, default_opacity=0.85, default_font_size='0.85em')


async def frame_values(scopes: list[dap.Variable]) -> tuple[dict[str, str], list[tuple[str, str]]]:
	'''The variables of a frame by name, as they are written beside a line, and what was just returned to it

	`scopes` are the scopes of the frame, innermost first. A name an inner scope has hides the same
	name further out, which is what the program sees as well. What a call returned is listed by
	the adapter among the locals, under a name no line of source has (`inline_values.returned_by`).
	'''
	values: dict[str, str] = {}
	returned: list[tuple[str, str]] = []
	asked = 0

	for scope in scopes:
		if not inline_values.is_frame_scope(scope.name, scope.expensive, scope.presentationHint):
			continue

		if asked == MAX_SCOPES:
			break
		asked += 1

		for variable in await scope.children():
			if variable.name in values or variable.value is None:
				continue

			# something with children is its type or its length, the contents are a hover away
			text = value_summary(variable) if variable.has_children else variable.value
			if not text:
				continue

			function = inline_values.returned_by(variable.name)
			if function is None:
				values[variable.name] = text
			else:
				returned.append((function, text))

	return values, returned


class InlineValues:
	'''The values of the variables of a frame, at the end of the lines of its function that mention them

	From the first line of the function to the line that is stopped on. The stopped line already
	has a phantom at its end, so its values are handed to that one (`SelectedLine.set_values`).
	'''

	def __init__(self, selected: SelectedLine, values: dict[str, str], returned: list[tuple[str, str]] = []):
		self.selected = selected
		self.phantoms: list[ui.RawPhantom] = []

		view = selected.view
		stopped = selected.line - 1

		symbol_lines = [view.rowcol(region.begin())[0] for region, _ in view.symbols()]
		first = inline_values.first_line(stopped, symbol_lines)

		def line_region(line: int) -> sublime.Region:
			return view.line(view.text_point(line, 0))

		def is_code(line: int, column: int) -> bool:
			return not view.match_selector(view.text_point(line, column), 'comment, string')

		lines = ((line, view.substr(line_region(line))) for line in range(first, stopped + 1))

		css = style(view)

		# a font size set larger than the text of the file takes more of the stopped line than the
		# width of its characters says
		size = inline_values.font_size(view.settings().get(inline_values.FONT_SIZE_PREFERENCE))
		view_size = view.settings().get('font_size')
		scale = size / view_size if size and isinstance(view_size, (int, float)) and view_size > 0 else 1.0

		by_line = inline_values.values_by_line(lines, values, is_code)

		# what the call that was just stepped out of, or over, came back with: first on the line
		# that is stopped on, which is the line it came back to
		if returned:
			text = inline_values.returned_text(returned)
			by_line[stopped] = f'{text}, {by_line[stopped]}' if stopped in by_line else text

		ends: list[sublime.Region] = []
		for line, text in by_line.items():
			if line == stopped:
				selected.set_values(text, css, scale)
				continue

			end = line_region(line).b
			ends.append(sublime.Region(end, end))
			self.phantoms.append(ui.RawPhantom(view, sublime.Region(end, end), HTML.format(css, ui.html_escape(text)), layout=sublime.LAYOUT_INLINE))

		# drawn as nothing: these say which lines have a note of the debugger at their end, to
		# whoever else would write one there (`notes_changed`)
		view.add_regions(NOTES_KEY, ends, flags=sublime.HIDDEN)
		notes_changed(view)

	def dispose(self):
		for phantom in self.phantoms:
			phantom.dispose()
		self.phantoms.clear()
		self.selected.view.erase_regions(NOTES_KEY)
		notes_changed(self.selected.view)
		self.selected.set_values('')
