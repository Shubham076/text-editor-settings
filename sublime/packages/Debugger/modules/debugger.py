from __future__ import annotations
from typing import Any, Iterable

import sublime


from . import core
from . import ui
from . import dap

from .command import Action
from .commands.commands import ChangeConfiguration, SelectConfiguration

from .settings import Settings
from .project import Project
from .watch import Watch

from . import console_mode
from . import env_file
from . import log_formatting
from . import log_file
from .terminal_log import TerminalLog
from . import project_buttons
from . import test_buttons
from .output_panel_console import ConsoleOutputPanel
from .session_panels import SessionPanelsRegistry
from .output_panel_callstack import CallstackOutputPanel, BreakpointsOutputPanel
from .output_panel_terminus import TerminusOutputPanel, terminal_columns, terminus_formats_logs
from .output_panel import OutputPanel

from .memory_view import MemoryView
from .disassemble_view import DisassembleView

from .terminal_external import ExternalTerminal, ExternalTerminalTerminus, ExternalTerminalMacDefault, ExternalTerminalWindowsDefault


from .tasks import Tasks

from .source_navigation import SourceNavigationProvider
from .suggestions import Suggestions
# what other packages ask the debugger: loaded with it, so that they find it in `sys.modules`
from . import api as api


class Debugger(core.Dispose, dap.Debugger):
	debuggers_for_window: dict[int, Debugger | None] = {}

	@staticmethod
	def debuggers() -> Iterable[Debugger]:
		return filter(lambda i: i is not None, Debugger.debuggers_for_window.values())  # type: ignore

	@staticmethod
	def create(window_or_view: sublime.Window | sublime.View) -> Debugger:
		debugger = Debugger.get(window_or_view, create=True)
		assert debugger
		return debugger

	@staticmethod
	def get(window_or_view: sublime.Window | sublime.View, create=False) -> Debugger | None:
		window = window_or_view.window() if isinstance(window_or_view, sublime.View) else window_or_view
		if window is None:
			return None

		id = window.id()

		if id in Debugger.debuggers_for_window:
			instance = Debugger.debuggers_for_window[id]
			if not instance and create:
				raise dap.Error("We shouldn't be creating another debugger instance for this window...")

			if instance and create:
				instance.open()

			return instance

		if not create:
			return None

		Debugger.debuggers_for_window[id] = None
		try:
			instance = Debugger(window)
			Debugger.debuggers_for_window[id] = instance
			return instance

		except Exception:
			core.exception()
			del Debugger.debuggers_for_window[id]

	def __init__(self, window: sublime.Window) -> None:
		self.window = window

		self.on_project_or_settings_updated = core.Event[None]()

		self.on_session_added = core.Event[dap.Session]()
		self.on_session_removed = core.Event[dap.Session]()
		self.on_session_active = core.Event[dap.Session]()
		self.on_session_thread_or_frame_updated = core.Event[dap.Session]()

		self.on_session_modules_updated = core.Event[dap.Session]()
		self.on_session_sources_updated = core.Event[dap.Session]()
		self.on_session_variables_updated = core.Event[dap.Session]()
		self.on_session_threads_updated = core.Event[dap.Session]()
		self.on_session_updated = core.Event[dap.Session]()
		self.on_session_output = core.Event[dap.Session, dap.OutputEvent]()
		self.on_output_panels_updated = core.Event[None]()

		self.on_session_updated.add(self._on_session_updated)
		self.on_session_output.add(self._on_session_output)
		self.on_session_active.add(self._on_session_active)
		self.on_session_added.add(lambda _: project_buttons.refresh_all())
		self.on_session_removed.add(lambda _: project_buttons.refresh_all())
		self.on_session_added.add(lambda _: test_buttons.refresh_all())
		self.on_session_removed.add(lambda _: test_buttons.refresh_all())
		self.on_session_thread_or_frame_updated.add(self._on_thread_or_frame_updated)

		self.session: dap.Session | None = None
		self.sessions: list[dap.Session] = []

		self.run_to_current_line_breakpoint: dap.SourceBreakpoint | None = None

		self.output_panels: list[OutputPanel] = []
		# the sessions already seen at a breakpoint; see `_on_session_updated`
		self.paused_sessions: set[dap.Session] = set()
		# the tab each configuration was last looked at on, by its name: moving back to one, by a
		# breakpoint or its chip, shows that tab again
		self.session_tabs: dict[str, str] = {}
		# the height, in pixels, the debugger's panels are created at; see `OutputPanel.open_at_shared_height`
		self.panel_height: float | None = None

		self.external_terminals: dict[dap.Session, list[ExternalTerminal]] = {}
		self.panel_terminals: dict[dap.Session, list[TerminusOutputPanel]] = {}
		# what `log` of a configuration writes to, by the session it was started as, and what keeps
		# it up to date with a terminal
		self.logs: dict[dap.Session, log_file.LogFile] = {}
		self.terminal_logs: dict[dap.Session, list[TerminalLog]] = {}
		self.memory_views: list[MemoryView] = []
		self.disassembly_view: DisassembleView | None = None

		self.project = Project(window)
		# The icons on the configurations of an open sublime-project file are drawn from the names
		# the project was loaded with. Saving the file draws them at once, but Sublime reads the
		# project again only after that, so a configuration that was just added had no icon until
		# the file was activated again; and a file that was open before the debugger was had none
		# at all. Drawn again whenever the project is read, and once this debugger is there to ask
		# (`ProjectButtons.render` finds it by its window, so not before the constructor is done).
		self.project.on_updated.add(lambda: sublime.set_timeout(project_buttons.refresh_all, 0))
		self.project.on_environment_selected.add(self.save_data)
		self.panel_height = self.load_panel_height()
		self.breakpoints = dap.Breakpoints()
		self.watch = Watch(self)

		self.source_provider = SourceNavigationProvider(self.project, self)
		self.on_session_variables_updated.add(lambda _: self.source_provider.refresh_inline_values())
		self.on_project_or_settings_updated.add(self.source_provider.refresh_inline_values)
		self.dispose_add(Suggestions(self))

		self.tasks = Tasks()

		# read before it is built, the panels render while the debugger is still being constructed
		self.session_panels: SessionPanelsRegistry | None = None

		# what was typed in the consoles, the oldest first (`ConsoleOutputPanel._history`)
		self.console_history: list[str] = []
		self.console: ConsoleOutputPanel = ConsoleOutputPanel(self)
		self.console.on_input.add(self._on_console_input)
		self.console.on_navigate.add(self._on_navigate_to_source)

		# the two tabs the live ui draws itself
		self.callstack = CallstackOutputPanel(self)
		self.breakpoints_panel = BreakpointsOutputPanel(self)

		# a callstack and a console per configuration, built last: every panel builds its tab strip as it
		# is created and the strip lists panels the debugger has not built yet
		self.session_panels = SessionPanelsRegistry(self, self.console)

		self.dispose_add(
			[
				self.project,
				self.breakpoints,
				self.watch,
				self.tasks,
				self.source_provider,
				self.console,
				self.callstack,
				self.breakpoints_panel,
				self.session_panels,
			]
		)

		if not self.project.location:
			self.console.log('warn', 'Debugger not associated with a sublime-project so breakpoints and other data will not be saved')

		self.console.open()
		self.project_or_settings_updated()
		self._refresh_none_debugger_output_panels()
		self.load_data()
		self.open()

	def current_panel(self) -> OutputPanel|None:
		for panel in self.output_panels:
			if panel.is_open():
				return panel

	def dispose(self) -> None:
		self.save_data()

		for view in self.memory_views:
			view.dispose()

		if self.disassembly_view:
			self.disassembly_view.dispose()

		self.dispose_terminals()

		for session in self.sessions:
			session.dispose()

		for session in list(self.logs) + list(self.terminal_logs):
			self.close_log(session)

		super().dispose()

		del Debugger.debuggers_for_window[self.window.id()]

	def run_action(self, action: type[Action]):
		self.window.run_command('debugger', {'action': action.key})

	def _refresh_none_debugger_output_panel(self, panel_name: str):
		name = panel_name.replace('output.', '')
		panel = Settings.integrated_output_panels.get(name)
		if not panel:
			return

		view = self.window.find_output_panel(name)
		if not view:
			return

		# this view was already added
		if view.settings().get('debugger') == id(self):
			return

		output_panel = OutputPanel(self, name, name=panel.get('name'), show_panel=False, show_tabs=True, show_tabs_top=panel.get('position') != 'bottom', create=False)
		self.dispose_add(output_panel)

	def project_or_settings_updated(self):
		self.project.reload(self.console)
		for panel in self.output_panels:
			panel.update_settings()

		self.on_project_or_settings_updated()

	def _refresh_none_debugger_output_panels(self):
		for panel_name in self.window.panels():
			self._refresh_none_debugger_output_panel(panel_name)

	def add_output_panel(self, panel: OutputPanel):
		# force integrated terminals to sit between the console and callstack
		if isinstance(panel, TerminusOutputPanel):
			self.output_panels.insert(1, panel)
		else:
			self.output_panels.append(panel)

		self.on_output_panels_updated()

	def remove_output_panel(self, panel: OutputPanel):
		if panel.is_open() and panel is not getattr(self, 'callstack', None):
			self.open()

		self.output_panels.remove(panel)
		self.on_output_panels_updated()

	async def ensure_adapters_installed(self, configurations: list[dap.Configuration]):
		types: list[str] = []
		for configuration in configurations:
			if not configuration.type in types:
				types.append(configuration.type)

		all_adapters_installed = True

		for type in types:
			adapter = dap.Adapter.get(type)
			if not adapter.installed_version:
				all_adapters_installed = False

				self.console.open()
				if sublime.ok_cancel_dialog(f'Debug adapter with type name "{adapter.type}" is not installed.\n Would you like to install it?', 'Install'):
					await dap.Adapter.install_adapter(self.console, adapter, None)

		return all_adapters_installed

	@core.run
	async def start(self, no_debug: bool = False, args: dict[str, Any] | None = None):
		try:
			# What is started is what the project says now. The configurations are otherwise the ones
			# of the last time the project was read, and Sublime does not always say that a project
			# file was saved: an `env` that was just changed was started with its old value.
			self.project.reload(self.console)

			if args and 'configuration' in args:
				configuration = args['configuration']
				if isinstance(configuration, str):
					previous_configuration_or_compound = self.project.configuration_or_compound
					self.project.load_configuration(configuration)
					if not self.project.configuration_or_compound:
						raise dap.Error(f'Unable to find the configuration with the name `{configuration}`')

					if self.project.configuration_or_compound != previous_configuration_or_compound:
						core.info('Saving data: configuration selection changed')
						self.save_data()

					configurations = self.project.active_configurations()

				else:
					configurations = [dap.Configuration.from_json(args['configuration'], -1)]

			else:
				configurations = self.project.active_configurations()
				if not configurations:
					self.console.error('Add or select a configuration to begin debugging')
					# the ones there are to choose from, or with none the options, where one is added
					self.run_action(SelectConfiguration if self.project.configurations or self.project.compounds else ChangeConfiguration)
					return

			await self.start_with_configurations(configurations, no_debug)

		except Exception as e:
			core.exception()
			core.display(e)

	@core.run
	async def start_with_configurations(self, configurations: list[dap.Configuration], no_debug: bool):
		# grab variables before we open the console because the console will become the focus
		# and then things like $file would point to the console
		variables = self.project.extract_variables()

		self.dispose_terminals(unused_only=True)

		# clear console if there are not any currently active sessions
		if not self.sessions:
			self.console.clear()

			# This just ensures the console flashes briefly before starting the session if the adapter is just going to instantly put the exact same contents as before such as during a startup error
			# Otherwise it can look like nothing happened
			await core.delay(1.0 / 30.0)

		self.callstack.open()

		if not await self.ensure_adapters_installed(configurations):
			return

		for configuration in configurations:

			@core.run
			async def launch(configuration: dap.Configuration):
				try:
					adapter = dap.Adapter.get(configuration.type)
					configuration_expanded = await configuration.Expanded(self.project.tasks, variables)
					self.apply_env_file(configuration_expanded)

					# each is the name of a task or a list of names, run in the order they are written
					for key, tasks in (('pre_debug_task', configuration_expanded.pre_debug_tasks), ('post_debug_task', configuration_expanded.post_debug_tasks)):
						try:
							names = dap.task_names(configuration_expanded.get(key), key)
						except dap.Error as error:
							raise dap.Error(str(error), source=configuration_expanded.source)

						for name in names:
							tasks.append(await self.project.get_task(name).Expanded(variables))

					session = await self.launch(adapter, configuration_expanded, no_debug=no_debug)

					# the console of the configuration that was just started, which with session consoles
					# on is not the debuggers own
					self.open_session_output(session)

				except dap.Error as error:
					self.console.open()

					self.console.indent = ''
					self.console.log(
						'error',
						'Unable to start debug session ',
					)
					self.console.error('\t' + str(error))

					if source := error.source:
						self.console.log(
							'info',
							'\nEdit Configuration? ',
							html=ui.Html('<a href="">[Open]</a>', lambda s, source=source: source.open_file()),
						)


			launch(configuration)

	def configuration_folder(self, configuration: dap.ConfigurationExpanded) -> str | None:
		'''Where a path of a configuration that is not absolute is looked for: its `cwd`, else the project'''
		cwd = configuration.get('cwd')
		folders = self.project.variables()
		return cwd if isinstance(cwd, str) and cwd else folders.get('project_path') or folders.get('folder')

	def open_log(self, configuration: dap.ConfigurationExpanded) -> log_file.LogFile | None:
		'''The file `log` of a configuration names, opened, see `log_file`

		`log` is taken out of the configuration: it is the debuggers, and an adapter that has a
		`log` of its own means something else by it.
		'''
		try:
			options = log_file.options(configuration.pop('log', None), self.configuration_folder(configuration))
			if not options:
				return None

			log = log_file.LogFile(*options)
			log.terminal = console_mode.mode(configuration.get('console')) == console_mode.EXTERNAL
			return log

		except log_file.LogError as error:
			raise dap.Error(f'{configuration.name}: {error}', source=configuration.source)

	def log_of(self, session: dap.Session | None) -> log_file.LogFile | None:
		'''The log a session writes to, which for a child session is its parents'''
		while session and session.parent:
			session = session.parent
		return self.logs.get(session) if session else None

	def close_log(self, session: dap.Session) -> None:
		for terminal_log in self.terminal_logs.pop(session, []):
			terminal_log.close()
		if log := self.logs.pop(session, None):
			log.close()

	def apply_env_file(self, configuration: dap.ConfigurationExpanded):
		'''`envFile` of a configuration becomes part of its `env`, see `env_file`'''
		base = self.configuration_folder(configuration)

		try:
			env_file.apply(configuration, base)
		except env_file.EnvFileError as error:
			raise dap.Error(str(error), source=configuration.source)

	async def launch(self, adapter: dap.Adapter, configuration: dap.ConfigurationExpanded, restart: Any | None = None, no_debug: bool = False, parent: dap.Session | None = None) -> dap.Session:
		for session in self.sessions:
			if session.parent or configuration.id_ish != session.configuration.id_ish:
				continue

			# an adapter asking for a restart means it, anything else running the same configuration a
			# second time is asking for something that is already there. Stopping the first one from
			# underneath the user loses whatever it was in the middle of
			if not restart and not parent:
				raise dap.Error(f'{configuration.name} is already running')

			await self.stop(session)

		if not parent:
			# one of two things in a configuration, and the adapters name for it from here on
			console = configuration.get('console')
			if refused := console_mode.refused(console):
				raise dap.Error(f'{configuration.name}: {refused}')

			configuration['console'] = console_mode.for_adapter(console, Settings.external_terminal)

		# after everything that can refuse the start, so nothing is opened that is then left open,
		# and before the adapter sees a `log` it was not meant to
		log = None if parent else self.open_log(configuration)

		session = dap.Session(
			adapter=adapter,
			configuration=configuration,
			restart=restart,
			no_debug=no_debug,
			debugger=self,
			parent=parent,
		)

		session.on_updated_modules = self.on_session_modules_updated
		session.on_updated_sources = self.on_session_sources_updated
		session.on_updated_threads = self.on_session_threads_updated
		session.on_updated_variables = self.on_session_variables_updated
		session.on_updated = self.on_session_updated
		session.on_output = self.on_session_output
		session.on_updated_thread_or_frame = self.on_session_thread_or_frame_updated

		session.on_finished = lambda session: self.remove_session(session)
		session.on_terminal_request = self.session_terminal_request
		session.on_task_request = self.session_task_request

		self.sessions.append(session)
		# if a session is added select it
		self.session = session

		if log:
			self.logs[session] = log
			session.console.info('Output is {} `{}`'.format('added to' if log.append else 'saved to', log.path))

		self.on_session_added(session)
		self.on_session_active(session)
		self.open_session_output(session)

		# after the session has a console of its own to say it in
		test_buttons.session_started(session)

		await session.launch()
		return session

	@property
	def current_session(self):
		if not self.session:
			raise dap.NoActiveSessionError('No active debug session')
		return self.session

	def _on_thread_or_frame_updated(self, session: dap.Session):
		self.current_session = session

	@current_session.setter
	def current_session(self, session: dap.Session):
		self.session = session
		self.on_session_updated(session)
		self.on_session_active(session)

	async def session_task_request(self, session: dap.Session, task: dap.TaskExpanded):
		return await self.tasks.run(self, task, owner=session)

	async def session_terminal_request(self, session: dap.Session, request: dap.RunInTerminalRequestArguments) -> dap.RunInTerminalResponse:
		response = self._on_session_run_terminal_requested(session, request)
		if not response:
			raise dap.Error('No terminal session response')
		return await response

	def _on_session_updated(self, session: dap.Session):
		'''A stop at a breakpoint and a continue leave the tab that is showing as it is

		Which tab is showing is the user's choice: someone reading the console when a breakpoint is hit,
		or when they continue from it, is still reading it. Only with no panel of the debugger showing
		does a stop open the call stack, and a continue what the session is looked at in.
		'''
		shown = self.shown_panel()
		# `on_session_updated` fires for many things while a session sits at a breakpoint, so the
		# moment it stopped is found by remembering which sessions were already seen paused
		stopped = False
		if session.state == dap.Session.State.PAUSED:
			if session not in self.paused_sessions:
				self.paused_sessions.add(session)
				stopped = not session.stepping
				if stopped:
					self.focus_paused_session(session, shown)
		else:
			self.paused_sessions.discard(session)

		if self.session and self.session != session:
			return

		if stopped and not shown:
			self.callstack.open()

		if session.state.previous == dap.Session.State.PAUSED and session.state == dap.Session.State.RUNNING:
			if not session.stepping and not shown:
				self.open_session_output(session)

	def shown_panel(self):
		'''The panel of the debugger that is showing, if one is'''
		return next((panel for panel in self.output_panels if panel.is_open()), None)

	def tab_of(self, panel) -> str | None:
		'''The tab of the strip `panel` is shown under, by the names the strip gives them'''
		for tab, dashboard in (('debugger', self.callstack), ('breakpoints', self.breakpoints_panel)):
			if panel is dashboard:
				return tab
		if self.session_panels and self.session_panels.panels_for_console(panel):
			return 'console'
		if panel is self.console:
			return 'debugger_console'
		if any(panel is terminal for terminals in self.panel_terminals.values() for terminal in terminals):
			return 'terminal'
		return None

	def open_tab(self, tab: str | None, session: dap.Session, shown=None):
		'''Shows the tab `tab` of `session`: its console or its terminal, or the call stack,
		the breakpoints or the debug console, which are those of whichever session is selected

		A console or terminal tab that `session` has none for leaves `shown` as it is.
		'''
		root = session
		while root.parent:
			root = root.parent
		group = (tab or '').partition(':')[0]
		panel = None
		if group == 'console':
			panel = self.session_panels.visible_console_for(session) if self.session_panels else None
		elif group == 'terminal':
			for owner, terminals in reversed(list(self.panel_terminals.items())):
				while owner.parent:
					owner = owner.parent
				if owner is root:
					panel = next((terminal for terminal in reversed(terminals) if terminal in self.output_panels), None)
					if panel:
						break
		elif group == 'debugger_console':
			panel = self.console
		else:
			panel = {'debugger': self.callstack, 'breakpoints': self.breakpoints_panel}.get(group)
		if panel and panel is not shown:
			panel.open()

	def focus_paused_session(self, session: dap.Session, shown=None):
		'''A session just stopped at a breakpoint: make it the one the debugger is about

		With several configurations running, the one that stops is rarely the one being looked at,
		and finding it meant going through them one by one. Its configuration becomes the selection,
		so the bar, the call stack and the variables are its. It is shown on the tab it was last
		looked at on (`session_tabs`), and one never looked at on the tab that was `shown`.

		Not while another session of the selection is itself paused: that is someone in the middle
		of reading a frame, and taking the panel from under them is worse than a yellow dot on the
		other configuration's chip, which is what they get instead.
		'''
		root = session
		while root.parent:
			root = root.parent

		selection = self.project.configuration_or_compound
		names = selection.configurations if isinstance(selection, dap.ConfigurationCompound) else [self.project.name]

		for other in self.sessions:
			if other is session or not other.is_paused:
				continue
			other_root = other
			while other_root.parent:
				other_root = other_root.parent
			if other_root.configuration.name in names:
				return

		tab = self.tab_of(shown) if shown else None
		if root.configuration.name not in names:
			if tab:
				self.session_tabs[self.project.name] = tab
			self.project.load_configuration(root.configuration.name)
			tab = self.session_tabs.get(root.configuration.name, tab)

		if self.session is not session:
			self.session = session
			self.on_session_active(session)
			if shown:
				self.open_tab(tab, session, shown)

	def open_session_output(self, session: dap.Session):
		if session.is_paused:
			self.callstack.open()
			return
		root = session
		while root.parent:
			root = root.parent

		# What is looked at follows how it was started. Under the debugger that is the call stack, from
		# the start, and after a continue when no panel of the debugger is showing (a tab that is showing
		# stays, see `_on_session_updated`): it is being debugged to be stopped and read, and the output
		# is one tab away. Run without the debugger there is no call stack to come, so it
		# is what the program prints
		if not getattr(root, 'no_debug', False):
			self.callstack.open()
			return

		console = self.session_panels.visible_console_for(session) if self.session_panels else None
		chosen = root.configuration.get('console')
		if console_mode.is_internal_by_choice(chosen):
			(console or self.callstack).open()
			return
		# a terminal in the panel is opened, one outside it is not the debuggers to bring forward
		for owner, terminals in reversed(list(self.panel_terminals.items())):
			while owner.parent:
				owner = owner.parent
			if owner is root:
				for terminal in reversed(terminals):
					if terminal in self.output_panels:
						terminal.open()
						return
		for owner in self.external_terminals:
			while owner.parent:
				owner = owner.parent
			if owner is root:
				return
		if console_mode.mode(chosen) == console_mode.INTERNAL:
			(console or self.callstack).open()

	def stderr_is_output(self, session: dap.Session | None) -> bool:
		'''Whether the stderr of a session is drawn as output rather than as errors'''
		return bool(session) and test_buttons.stderr_is_output(session)

	def console_for(self, session: dap.Session | None) -> ConsoleOutputPanel:
		'''The console panel a sessions output belongs in, the debuggers own when it has no panel'''
		if not self.session_panels:
			return self.console

		return self.session_panels.console_for(session)

	def _on_session_output(self, session: dap.Session, event: dap.OutputEvent):
		# if event.output.startswith('dap: '):
		# 	dap = core.json_decode(event.output[5:].split('\n')[0])
		# 	if dap.type == 'event':
		# 		dap.body.variablesReference = event.variablesReference
		# 		session.on_event(dap.event, dap.body)

		self.console_for(session).program_output(session, event)

		# what the program wrote, not what the adapter said about it. A program in a terminal
		# writes to the terminal, which is where its log is read from (`TerminalLog`)
		if event.category in ('stdout', 'stderr') and (log := self.log_of(session)) and not log.terminal:
			log.write(event.output)

	def remove_session(self, session: dap.Session):
		core.remove_and_dispose(self.memory_views, lambda view: view.session == session)
		session.dispose()

		self.sessions.remove(session)
		self.paused_sessions.discard(session)
		# what was started for it and says when it is ready, a server more often than not
		self.tasks.release(session)
		self.close_log(session)
		self.on_session_removed(session)

		# select a new session if there is one
		if self.session == session:
			self.session = self.sessions[0] if self.sessions else None

			# try to select the first session with threads if there is one
			for s in self.sessions:
				if s.threads:
					self.session = s
					break

			self.on_session_active(session)

		if session.stopped_unexpectedly:
			found_error = False
			for data in self.console.protocol.logs:
				if isinstance(data, dap.TransportOutputLog):
					found_error = True
					self.console.error(data.output)

			# color the end prompt as an error if there were no errors found
			if not found_error:
				self.console.error('Debugging ended unexpectedly')
			else:
				self.console.info('Debugging ended unexpectedly')

		elif not self.sessions:
			self.console.info('Debugging ended')

		# the end of a session leaves the panels where they are: whoever stopped it, or was reading
		# the call stack when the program exited, stays on the tab they were on. The output is a
		# tab away and stays there (`session_panels`)

	def stepping_granularity(self):
		if not self.disassembly_view:
			return None

		view = self.disassembly_view.view
		window = view.window()
		if not window:
			return None

		if window.active_view() != view:
			return None

		return 'instruction'

	@core.run
	async def stop(self, session: dap.Session | None = None) -> None:
		# the stop command stops all sessions in a hierachy
		try:
			if not session:
				root = self.current_session
				while root.parent:
					root = root.parent

				self.stop(root)
				return

			session_stop = session.stop()
			for child in session.children:
				self.stop(child)

			await session_stop

		except dap.NoActiveSessionError:
			...
		except dap.Error as e:
			self.console.error(f'Unable to stop: {e}')

	def is_paused(self):
		return bool(self.session and self.session.is_paused)

	def is_paused_and_reversable(self):
		return self.is_paused() and bool(self.current_session.capabilities.supportsStepBack)

	def is_running(self):
		return bool(self.session and self.session.is_running)

	def is_stoppable(self):
		return bool(self.session and self.session.is_stoppable)

	def run_to_current_line(self) -> None:
		"""Runs until the line of the caret: a breakpoint there that is removed once hit, then resume

		A line that already has a breakpoint needs no other, the program stops at it as it is. The
		one put by an earlier run to a line that was never reached is taken away first, so they do
		not pile up.
		"""
		source = self.breakpoints.source
		previous = self.run_to_current_line_breakpoint
		self.run_to_current_line_breakpoint = None
		if previous and previous in source.breakpoints:
			source.remove(previous)

		file, line, _ = self.project.current_file_line_column()
		if not any(breakpoint.enabled for breakpoint in source.get_breakpoints_on_line(file, line)):
			breakpoint = source.add_breakpoint(file, line)
			if breakpoint:
				source.toggle_remove_once_hit(breakpoint)
				self.run_to_current_line_breakpoint = breakpoint

		if self.session and self.session.is_paused:
			core.run(self.session.resume())

	def refresh_values(self, session: dap.Session | None = None) -> None:
		"""What the panes show is read again: the program was changed without being stepped

		An expression typed in the console or a value set on a variable can change anything, and
		the variables, the watches and the inline values are otherwise only read when the frame
		changes.
		"""
		session = session or self.session
		if not session or not session.is_paused or not session.selected_frame:
			return
		core.run(session.refresh_scopes(session.selected_frame))
		self.watch.evaluate(session, session.selected_frame)

	def load_data(self):
		location = self.project.location
		if not location:
			core.info('Not loading project data, project not associated with a location')
			return

		json = core.json.load_json_from_package_data(location)
		self.project.load_from_json(json.get('project', {}))
		self.breakpoints.load_from_json(json.get('breakpoints', {}))
		self.watch.load_json(json.get('watch', []))
		# filled where it is: the consoles hold this list
		self.console_history[:] = [text for text in json.get('console_history', []) if isinstance(text, str)]

	def load_panel_height(self) -> float | None:
		'''The height the panels were last dragged to, read before the first panel is created'''
		location = self.project.location
		if not location:
			return None
		height = core.json.load_json_from_package_data(location).get('panel_height')
		return float(height) if isinstance(height, (int, float)) and height > 0 else None

	def save_data(self):
		location = self.project.location
		if not location:
			core.info('Not saving project data, project not associated with a location')
			return

		json = {
			'project': self.project.into_json(),
			'breakpoints': self.breakpoints.into_json(),
			'watch': self.watch.into_json(),
			'panel_height': self.panel_height,
			'console_history': self.console_history,
		}
		core.json.save_json_to_package_data(location, json)

	def refresh_phantoms(self) -> None:
		ui.View.render_layouts()

	@core.run
	async def _on_console_input(self, command: str) -> None:
		try:
			session = self.current_session
			result = await session.evaluate_expression(command, context='repl')
			if result.variablesReference or result.result:
				self.console.write_evaluated(session, result)
			else:
				core.debug('discarded evaluated expression empty result')

		except dap.Error as e:
			self.console.error(f'{e}')
			return
		# `x = 5` is an expression too: what it changed is shown without waiting for a step
		self.refresh_values(session)

	def _on_session_active(self, session: dap.Session):
		if not self.session:
			self.source_provider.clear()
			return

		active_session = self.current_session
		thread = active_session.selected_thread
		frame = active_session.selected_frame

		if thread and frame and frame.source:
			self.source_provider.select_source_location(dap.SourceLocation(frame.source, frame.line, frame.column), thread)
		else:
			self.source_provider.clear()

	async def _on_session_run_terminal_requested(self, session: dap.Session, request: dap.RunInTerminalRequestArguments) -> dap.RunInTerminalResponse:
		title = request.title or session.configuration.name
		env = request.env or {}
		cwd = request.cwd
		commands = request.args
		if self.session_panels:
			self.session_panels.on_terminal_request(session)

		# where a terminal opens is the users to say, not the adapters: `external_terminal`
		place = Settings.external_terminal

		if place in (console_mode.PLATFORM, console_mode.TAB):
			if place == console_mode.PLATFORM:
				if core.platform.osx:
					terminal = ExternalTerminalMacDefault(title, cwd, commands, env)
				elif core.platform.windows:
					terminal = ExternalTerminalWindowsDefault(title, cwd, commands, env)
				elif core.platform.linux:
					raise dap.Error('default terminal for linux not implemented')
				else:
					raise dap.Error('unreachable')

			else:
				# logs read in the tab as they do in the console: the configuration's own way, or the setting
				mode = log_formatting.mode_of(session.configuration.get('log_formatting'), Settings.log_formatting) if terminus_formats_logs() else None
				terminal = ExternalTerminalTerminus(title, cwd, commands, env, log_formatting=mode)

			if log := self.log_of(session):
				if isinstance(terminal, ExternalTerminalTerminus):
					tab = terminal
					self.follow_terminal(session, log, tab.view, lambda: (view := tab.view()) and terminal_columns(view) or None)
				else:
					# a window of another program, there is nothing of it here to read
					session.console.log('warn', f'`log` cannot follow the terminal of the system: nothing is written to `{log.path}`. Set `external_terminal` of `console` in the settings to "terminus" or "terminus_panel"')

			self.external_terminals.setdefault(session, []).append(terminal)
			return dap.RunInTerminalResponse(processId=None, shellProcessId=None)

		if place == console_mode.PANEL:
			# named after the configuration rather than after whatever the adapter calls it. debugpy asks
			# for `Python Debug Console`, which says nothing about which configuration is writing to it
			# when several are running, and the tab beside it is the name of one of them
			terminal = TerminusOutputPanel(
				self,
				await dap.Task(
					{
						'name': f'{session.configuration.name}\tTerminal',
						'working_dir': request.cwd,
						'cmd': request.args,
						'env': request.env,
						# the configuration's own way of showing logs, as its console has it
						**({'log_formatting': session.configuration['log_formatting']} if 'log_formatting' in session.configuration else {}),
					}
				).Expanded({}, allow_cmd=True),
				show_panel=False,
			)

			# so the tab strip shows it with the configuration it belongs to and hides it with the rest
			terminal.session = session
			self.panel_terminals.setdefault(session, []).append(terminal)
			if log := self.log_of(session):
				self.follow_terminal(session, log, lambda: terminal.view, terminal.columns)
			self.on_output_panels_updated()
			self.open_session_output(session)
			return dap.RunInTerminalResponse(processId=None, shellProcessId=None)

		raise dap.Error('`external_terminal` of `console` in the settings is "{}", it has to be one of: {}'.format(place, ', '.join(console_mode.PLACES)))

	def follow_terminal(self, session: dap.Session, log: log_file.LogFile, view: Any, columns: Any) -> None:
		'''Keeps `log` up to date with the terminal in `view` until the session is gone'''
		root = session
		while root.parent:
			root = root.parent
		self.terminal_logs.setdefault(root, []).append(TerminalLog(log, view, columns))

	def dispose_terminals(self, unused_only: bool = False):
		if unused_only:
			return
		for collection in (self.panel_terminals, self.external_terminals):
			for terminals in list(collection.values()):
				for terminal in terminals:
					terminal.dispose()
			collection.clear()
		self.tasks.remove_finished()

	def is_open(self):
		for panel in self.output_panels:
			if panel.is_open():
				return True
		return False

	def open(self) -> None:
		self.callstack.open()

	def show_memory(self, session: dap.Session, memory_reference: str):
		core.remove_and_dispose(self.memory_views, lambda view: view.session == session and view.memory_reference == memory_reference)
		self.memory_views.append(MemoryView(self.window, self, session, memory_reference))

	def show_disassembly(self, toggle: bool = False):
		if not self.disassembly_view:
			self.disassembly_view = DisassembleView(self.window, self)
			return

		view = self.disassembly_view.view
		window = view.window()

		# view is currently visible so toggle the view off
		if toggle and window and view.sheet() in window.selected_sheets():
			self.disassembly_view.dispose()
			self.disassembly_view = None
			return

		# recreate the view
		self.disassembly_view.dispose()
		self.disassembly_view = DisassembleView(self.window, self)

	def _on_navigate_to_source(self, source: dap.SourceLocation):
		self.source_provider.show_source_location(source)

	# Configuration Stuff
	def set_configuration(self, configuration: dap.Configuration | dap.ConfigurationCompound):
		self.project.configuration_or_compound = configuration
		self.project.on_updated()
		self.save_data()
