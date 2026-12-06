from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
import struct
import sys
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch


class BreakpointMarkerTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		package = types.ModuleType('_breakpoint_marker_test')
		package.__path__ = []
		dap = types.ModuleType('_breakpoint_marker_test.dap')
		dap.__path__ = []
		session = types.ModuleType('_breakpoint_marker_test.dap.session')
		session.Session = type('Session', (), {})
		api = types.ModuleType('_breakpoint_marker_test.dap.api')
		api.SourceBreakpoint = lambda line, column, condition, hit, log: types.SimpleNamespace(
			line=line, column=column, condition=condition, hitCondition=hit, logMessage=log)
		core = types.ModuleType('_breakpoint_marker_test.core')
		core.run = lambda function: function
		core.wait_for_view_to_load = AsyncMock()
		core.JSON = dict

		class Event:
			def __init__(self):
				self.handlers = []

			def add(self, handler):
				self.handlers.append(handler)

			def __call__(self, *arguments):
				for handler in self.handlers:
					handler(*arguments)

			def __class_getitem__(cls, item):
				return cls

		core.Event = Event
		core.package_path_relative = lambda component: 'Packages/Debugger/' + component
		ui = types.ModuleType('_breakpoint_marker_test.ui')
		cls.images = types.SimpleNamespace(**{
			name: types.SimpleNamespace(file=name + '.png')
			for name in ('dot', 'dot_disabled', 'dot_emtpy', 'dot_expr', 'dot_log')
		})
		ui.Images = types.SimpleNamespace(shared=cls.images)
		sublime = types.ModuleType('sublime')
		sublime.Region = lambda point: point
		sublime.HIDDEN = 1
		cls.modules = patch.dict(sys.modules, {
			'_breakpoint_marker_test': package,
			'_breakpoint_marker_test.dap': dap,
			'_breakpoint_marker_test.dap.session': session,
			'_breakpoint_marker_test.dap.api': api,
			'_breakpoint_marker_test.core': core,
			'_breakpoint_marker_test.ui': ui,
			'sublime': sublime,
		})
		cls.modules.start()
		root = Path(__file__).resolve().parents[1] / 'modules' / 'dap'
		for name in ('breakpoint', 'breakpoint_source'):
			spec = importlib.util.spec_from_file_location('_breakpoint_marker_test.dap.' + name, root / (name + '.py'))
			module = importlib.util.module_from_spec(spec)
			sys.modules[spec.name] = module
			spec.loader.exec_module(module)
		cls.source = module

	@classmethod
	def tearDownClass(cls):
		cls.modules.stop()

	def setUp(self):
		self.breakpoint = self.source.SourceBreakpoint(Mock(), 'sample.py', 5, None, True)

	def test_normal_breakpoint_uses_native_circle(self):
		self.assertEqual(self.breakpoint.gutter_icon, 'circle')
		self.assertEqual(self.breakpoint.scope(), 'region.redish.debugger')

	def test_disabled_breakpoint_is_circle_and_muted(self):
		self.breakpoint.enabled = False
		self.assertEqual(self.breakpoint.gutter_icon, 'circle')
		self.assertEqual(self.breakpoint.scope(), 'comment')

	def test_unverified_breakpoint_matches_enabled_size(self):
		enabled_icon = self.breakpoint.gutter_icon
		self.breakpoint._result = types.SimpleNamespace(verified=False, line=None, column=None)
		self.assertEqual(self.breakpoint.gutter_icon, enabled_icon)
		self.assertEqual(self.breakpoint.gutter_icon, 'circle')
		self.assertEqual(self.breakpoint.scope(), 'region.redish.debugger')

	def test_conditional_and_log_points_have_the_marks_of_the_breakpoints_tab(self):
		gutter = 'Packages/Debugger/contributes/Images/gutter/'
		for attribute, icon in (('condition', 'condition.png'), ('hitCondition', 'condition.png'), ('logMessage', 'logpoint.png')):
			with self.subTest(attribute=attribute):
				setattr(self.breakpoint.dap, attribute, 'value')
				self.assertEqual(self.breakpoint.gutter_icon, gutter + icon)
				self.assertEqual(self.breakpoint.scope(), 'region.redish.debugger')
				# off, it keeps its shape and takes the muted colour
				self.breakpoint.enabled = False
				self.assertEqual(self.breakpoint.gutter_icon, gutter + icon)
				self.assertEqual(self.breakpoint.scope(), 'comment')
				self.breakpoint.enabled = True
				setattr(self.breakpoint.dap, attribute, None)
		# one that both prints and has a condition is a logpoint: it does not stop
		self.breakpoint.dap.condition, self.breakpoint.dap.logMessage = 'x > 1', 'x is {x}'
		self.assertEqual(self.breakpoint.gutter_icon, gutter + 'logpoint.png')

	def collection(self, *lines):
		collection = self.source.SourceBreakpoints()
		collection.add_breakpoints_to_current_view = Mock()
		return collection, [collection.add_breakpoint('/src/sample.py', line) for line in lines]

	def test_one_to_remove_once_hit_goes_when_the_adapter_says_it_was_hit(self):
		collection, (first, second, third) = self.collection(5, 9, 12)
		session, sent = object(), []
		collection.on_send.add(sent.append)
		for index, breakpoint in enumerate((first, second, third)):
			breakpoint.set_breakpoint_result(session, types.SimpleNamespace(id=index + 1, verified=True, line=None, column=None, message=None))
		collection.toggle_remove_once_hit(first)
		collection.toggle_remove_once_hit(second)
		# ticking it is not sent: the adapter has no part in it
		self.assertEqual(sent, [])
		# only the ones the stop names, and of them only the ones that were ticked
		self.assertEqual(collection.remove_hit(session, [2, 3], None, None), [second])
		self.assertEqual(collection.breakpoints, [first, third])
		self.assertEqual(sent, [second])
		# another session gave them other ids
		self.assertEqual(collection.remove_hit(object(), [1], None, None), [])

	def test_without_ids_the_ones_on_the_line_it_stopped_on_are_the_ones_hit(self):
		collection, (first, second) = self.collection(5, 9)
		for breakpoint in (first, second):
			collection.toggle_remove_once_hit(breakpoint)
		self.assertEqual(collection.remove_hit(object(), None, '/src/other.py', 5), [])
		self.assertEqual(collection.remove_hit(object(), None, '/src/sample.py', 9), [second])
		# off, or printing instead of stopping, it was not what stopped the program
		first.enabled = False
		self.assertEqual(collection.remove_hit(object(), None, '/src/sample.py', 5), [])
		first.enabled, first.dap.logMessage = True, 'x is {x}'
		self.assertEqual(collection.remove_hit(object(), None, '/src/sample.py', 5), [])
		self.assertEqual(collection.breakpoints, [first])

	def test_remove_once_hit_is_kept_with_the_breakpoint(self):
		self.assertIs(self.breakpoint.into_json()['removeOnceHit'], False)
		self.breakpoint.remove_once_hit = True
		saved = self.breakpoint.into_json()
		self.assertIs(self.source.SourceBreakpoint.from_json(Mock(), saved).remove_once_hit, True)
		# one saved before there was such a thing
		del saved['removeOnceHit']
		self.assertIs(self.source.SourceBreakpoint.from_json(Mock(), saved).remove_once_hit, False)

	def test_the_gutter_images_are_in_the_package_at_the_sizes_of_the_native_circle(self):
		folder = Path(__file__).resolve().parents[1] / 'contributes' / 'Images' / 'gutter'
		for name in ('condition', 'logpoint'):
			for suffix, size in (('', 16), ('@2x', 32), ('@3x', 48)):
				data = (folder / (name + suffix + '.png')).read_bytes()
				self.assertEqual(struct.unpack('>II', data[16:24]), (size, size))

	def test_render_uses_native_icon_without_loading_png(self):
		view = Mock()
		view.text_point.return_value = 42
		marker = object.__new__(self.source.SourceBreakpointGutterPhantom)
		marker.breakpoint = self.breakpoint
		marker.view = view
		marker.disposed = False
		marker.column_phantom = None
		asyncio.run(marker.render())
		view.text_point.assert_called_once_with(4, 0)
		view.add_regions.assert_called_once_with(
			self.breakpoint.region_name, [42], scope='region.redish.debugger', icon='circle', flags=1)
		view.erase_regions.assert_called_once_with(self.breakpoint.region_name)

	def test_column_marker_is_the_gutter_shape_in_the_schemes_live_colour(self):
		self.source.ui.RawPhantom = Mock()
		view = Mock()
		view.text_point.side_effect = lambda row, column: row * 100 + column
		view.line_height.return_value = 30
		breakpoint = self.source.SourceBreakpoint(Mock(), 'sample.py', 5, 9, True)
		marker = object.__new__(self.source.SourceBreakpointGutterPhantom)
		marker.breakpoint, marker.view, marker.disposed, marker.column_phantom = breakpoint, view, False, None
		marker.on_click_inline = Mock()
		asyncio.run(marker.render())
		# the gutter marker as before, and the inline marker at the column
		view.add_regions.assert_called_once_with(breakpoint.region_name, [400], scope='region.redish.debugger', icon='circle', flags=1)
		phantom_view, region, html = self.source.ui.RawPhantom.call_args.args
		self.assertEqual((phantom_view, region), (view, 408))
		# a disc in the scheme's own variable, so it recolours with the scheme like the gutter icon;
		# no colour is read and baked in at draw time
		self.assertIn('color: var(--redish);', html)
		self.assertIn('>●</a>', html)
		self.assertIn('font-size: 15px;', html)
		view.style_for_scope.assert_not_called()
		# a conditional point takes a disc in a ring, a logpoint a diamond, an unverified one a ring,
		# a disabled one the disc dimmed like the gutter's comment-coloured icon
		breakpoint.dap.condition = 'x > 1'
		self.assertIn('>◉</a>', marker.column_html())
		breakpoint.dap.logMessage = 'x is {x}'
		self.assertIn('>◆</a>', marker.column_html())
		breakpoint.dap.condition = breakpoint.dap.logMessage = None
		breakpoint._result = types.SimpleNamespace(verified=False, line=None, column=None)
		self.assertIn('>○</a>', marker.column_html())
		breakpoint._result = None
		breakpoint.enabled = False
		html = marker.column_html()
		self.assertIn('>●</a>', html)
		self.assertIn('color: color(var(--foreground) alpha(0.45));', html)
		self.assertNotIn('--redish', html)

	def test_image_models_are_unchanged(self):
		self.assertIs(self.breakpoint.image, self.images.dot)
		self.breakpoint.dap.logMessage = 'value'
		self.assertIs(self.breakpoint.image, self.images.dot_log)
		self.breakpoint.enabled = False
		self.assertIs(self.breakpoint.image, self.images.dot_disabled)


if __name__ == '__main__':
	unittest.main()
