from __future__ import annotations
from typing import TYPE_CHECKING, Callable
import sublime
import sublime_plugin

import re

from . import core
from . import dap
from . import ui
from . import log_formatting

from .output_panel import OutputPanel

if TYPE_CHECKING:
	from .debugger import Debugger


def terminus_formats_logs() -> bool:
	'''Whether the Terminus that is installed takes `log_formatting`; one that does not would refuse to open with it'''
	try:
		import inspect
		from Terminus.terminus.commands import TerminusOpenCommand

		return 'log_formatting' in inspect.signature(TerminusOpenCommand.run_async).parameters
	except Exception:
		return False


def terminal_columns(view: sublime.View) -> int | None:
	'''How many characters wide the terminal Terminus runs in `view` is, `None` when there is no telling'''
	try:
		from Terminus.terminus.terminal import Terminal

		terminal = Terminal.from_id(view.id())
		columns = terminal.screen.columns if terminal else None
		return columns if isinstance(columns, int) and columns > 0 else None
	except Exception:
		# a Terminus that keeps this somewhere else: rows are then taken as they are
		return None


class TerminusOutputPanel(OutputPanel):
	# called as the terminal is written to, by a task that reads what it prints (`task_runtime_ready`)
	on_text_changed: Callable[[], None] | None = None

	def __init__(self, debugger: Debugger, task: dap.TaskExpanded, is_terminal: bool = False, show_panel=True):
		self.closed = False
		self._follow_scroll_scheduled = False
		# An io panel like the consoles, so the toolbar sits in the strip below the terminal. Terminus
		# renders into whatever output panel of that name exists (`terminus_open` looks it up first),
		# so it takes the io panel's output view; the tab row goes above its first line as everywhere.
		from .settings import Settings
		super().__init__(debugger, task.name, show_tabs=True, show_panel=show_panel, bottom_bar=Settings.console_bar_position == 'bottom')
		# title: str, cwd: str, commands: list[str], env: dict[str, str|None]|None
		self.future: core.Future[None] = core.Future()
		self.view.settings().add_on_change('debugger', self._on_settings_changed)

		# A terminal task generally never ends since it doesn't have a shell command
		self.is_terminal = is_terminal

		# title = task.name
		# cwd = task.get('working_dir')
		# commands = task.
		# is there a better way to do this? This could mean the user customized the settings but not have terminus installed?
		try:
			settings = sublime.load_settings('Terminus.sublime-settings')
			if not settings:
				raise dap.Error('Terminus must be installed for a configuration with `"console": "external"` to open a terminal in it. Either install it from Package Control, set `external_terminal` of `console` in the settings to "platform", or change the configuration to `"console": "internal"`.')

			self.task = task
			core.edit(self.view, lambda edit: self.view.insert(edit, 0, ''))

			arguments = task.copy()

			# if we don't remove these additional arguments Default.exec.ExecCommand will be unhappy
			for key in ['name', 'background', 'start_file_regex', 'end_file_regex', 'depends_on', 'depends_on_order', 'ready_regex', 'ready_timeout']:
				if key in arguments:
					del arguments[key]

			try:
				self.verify_arguments(**arguments)
			except TypeError as e:
				if 'depends_on_sequence' in arguments:
					raise dap.Error('depends_on_sequence was removed use "depends_on_order": "sequence" instead.')

				message: str = e.args[0]
				if message.startswith('verify_arguments() got an unexpected keyword argument '):
					message = message.replace('verify_arguments() got an unexpected keyword argument ', '')
					raise dap.Error('Terminus: unknown key in task ' + message)

				core.error('Unable to start Terminus', e)
				raise dap.Error(str(e))

			# How a log reads in this terminal: Terminus formats it, as the console does, and is
			# told which way here. The task's own `log_formatting` comes first, then the debugger's setting,
			# so a session reads the same in its console and in its terminal. Left out, Terminus
			# would go by its own setting.
			mode = log_formatting.mode_of(arguments.pop('log_formatting', None), Settings.log_formatting)
			if terminus_formats_logs():
				arguments['log_formatting'] = mode

			arguments['tag'] = self.output_panel_name
			arguments['panel_name'] = self.panel_name
			arguments['auto_close'] = False
			if not show_panel:
				arguments['focus'] = False
			arguments['post_view_hooks'] = [
				['debugger_terminus_post_view_hooks', {}],
			]

			debugger.window.run_command('terminus_open', arguments)

			# if self.task.start_file_regex or self.task.end_file_regex:
			# 	self.attach(self.view.buffer())

			self.set_status(ui.Images.shared.loading)

		except dap.Error as error:
			self.throw(error)

	@core.run
	async def throw(self, error: dap.Error):
		# just in case an error happens instantly there will be a flash when retrying
		await core.delay(0.05)

		text = str(error)
		core.edit(self.view, lambda e: self.view.insert(e, 0, text))
		self.set_status(ui.Images.shared.clear)
		self.future.set_exception(error)

	def verify_arguments(
		self,
		config_name=None,
		cmd=None,
		shell_cmd=None,
		cwd=None,
		working_dir=None,
		env={},
		title=None,
		show_in_panel=None,
		panel_name=None,
		focus=True,
		tag=None,
		file_regex=None,
		line_regex=None,
		pre_window_hooks=[],
		post_window_hooks=[],
		post_view_hooks=[],
		view_settings={},
		auto_close=True,
		cancellable=False,
		reactivable=True,
		timeit=False,
		paths=[],
		log_formatting=None,
	): ...

	def _check_status_code(self):
		if self.future.done():
			return

		line = self.view.substr(self.view.full_line(self.view.size()))
		if match := re.match(r'process is terminated with return code (.*)\.', line):
			if match[1] == '0':
				self.future.set_result(None)
				self.set_status(ui.Images.shared.check_mark)
			else:
				self.future.set_exception(dap.Error(line))
				self.set_status(ui.Images.shared.clear)

		elif match := re.match(r'\[Finished in (.*)s\]', line):
			self.future.set_result(None)
			self.set_status(ui.Images.shared.check_mark)

		elif match := re.match(r'\[Finished in (.*)s with exit code (.*)\]', line):
			self.future.set_exception(dap.Error(line))
			self.set_status(ui.Images.shared.clear)

		elif line.strip() == '[Cancelled]':
			self.future.set_exception(core.CancelledError)
			self.set_status(ui.Images.shared.clear)

		else:
			# Terminus ended without one of its status lines so the exit code is unknown. Say so
			# rather than reporting a cancel nobody asked for, and show what was found instead.
			self.future.set_exception(dap.Error(f'unable to determine the exit status of the task, the terminal ended with {line.strip()!r} instead of a Terminus status line'))
			self.set_status(ui.Images.shared.clear)

	def _on_settings_changed(self):
		if self.future.done() or not self.is_finished():
			return

		# terminus marks the terminal as finished before adding the status line
		sublime.set_timeout(self._check_status_code, 0)

	async def wait(self):
		await self.future

	def is_finished(self):
		return self.view.settings().get('terminus_view.finished') or self.future.done()

	def text(self) -> str:
		'''Everything the terminal shows, as it reads'''
		return self.view.substr(sublime.Region(0, self.view.size()))

	def columns(self) -> int | None:
		'''How many characters wide the terminal is, which is where it wraps a line onto the next row'''
		return terminal_columns(self.view)

	def on_modified(self):
		if self.on_text_changed:
			self.on_text_changed()

		# This runs for every buffer paint Terminus completes. The listener queues the debugger header
		# reflow first, then this scroll, so the final viewport uses the completed layout.
		if self.is_open():
			self.schedule_follow_output()

	def schedule_follow_output(self):
		if self._follow_scroll_scheduled:
			return
		self._follow_scroll_scheduled = True
		sublime.set_timeout(self.restore_follow_output)

	def on_show_panel(self):
		super().on_show_panel()
		self.schedule_follow_output()

	def restore_follow_output(self):
		self._follow_scroll_scheduled = False
		if self.closed or not self.is_open() or not self.view.is_valid():
			return

		# Directly use the same bottom positioning as the internal console. Asking Terminus to show its
		# cursor is not sufficient in an output panel with an above-line header phantom: its cached
		# viewport can already be stale, causing that command to leave the view where it is.
		view = self.view
		view.set_viewport_position((0, view.layout_extent()[1]), False)
		# Terminus uses this value to decide whether later renders should keep following. Record the
		# clamped position Sublime actually accepted rather than the deliberately oversized request.
		view.settings().set('terminus_view.viewport_y', view.viewport_position()[1])

	def cancel(self): ...

	def replace_cancelled(self, note: str) -> bool:
		'''Says why the terminal ended in place of the `[Cancelled]` Terminus leaves when it is told to end one

		`[Cancelled]` reads as something having gone wrong, and it is also what is there when the
		debugger ended a task that was simply no longer needed. Only once the terminal has been
		read for how it ended (`_check_status_code`), which goes by that line.
		'''
		view = self.view
		if not view.is_valid():
			return False

		line = view.line(view.size())
		if view.substr(line).strip() != '[Cancelled]':
			return False

		def replace(edit: sublime.Edit):
			read_only = view.is_read_only()
			view.set_read_only(False)
			view.replace(edit, line, note)
			view.set_read_only(read_only)

		core.edit(view, replace)
		return True

	def kill_process(self):
		self.view.run_command('terminus_cleanup', {"by_user": True})

	def dispose(self):
		if self.closed:
			return
		self.closed = True
		if self.view.is_valid():
			self.view.settings().clear_on_change('debugger')
		super().dispose()
		self.view.run_command('terminus_close')


class DebuggerTerminusPostViewHooks(sublime_plugin.TextCommand):
	def run(self, edit: sublime.Edit): #type: ignore
		settings = self.view.settings()
		settings.set('scroll_past_end', False)
		settings.set('scroll_past_end', False)
		settings.set('word_wrap', True)
		settings.set('draw_unicode_white_space', 'none')
