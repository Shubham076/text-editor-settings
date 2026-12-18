from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'modules/log_formatting.py'
# the copy Terminus has, when the two packages sit side by side as they do in the repository
TERMINUS_COPY = ROOT.parent / 'Terminus/terminus/log_formatting.py'

spec = importlib.util.spec_from_file_location('_log_formatting_test', SOURCE)
log_formatting = importlib.util.module_from_spec(spec)
spec.loader.exec_module(log_formatting)

INFO = '{"level":"info","ts":"2026-11-26T10:32:01.123Z","msg":"request completed","method":"GET","status":200,"user":{"id":42,"roles":["admin","dev"]}}'


# the line between two logs, of a stream as wide as `Stream` is when it is not told
RULE = log_formatting.Stream(colors=False).rule()


def plain(line, mode='compact'):
	return log_formatting.format_line(line, mode, colors=False)


class FormatTests(unittest.TestCase):
	def test_compact_is_one_line_with_the_time_level_and_message_first(self):
		self.assertEqual(plain(INFO), '10:32:01.123 INFO  request completed  method=GET status=200 user.id=42 user.roles=[admin, dev]')

	def test_fields_puts_each_field_on_a_line_of_its_own(self):
		self.assertEqual(plain(INFO, 'fields').split('\n'), [
			'10:32:01.123 INFO  request completed',
			'    method         GET',
			'    status         200',
			'    user           {id: 42, roles: [admin, dev]}',
		])

	def test_the_values_of_the_fields_are_under_the_message(self):
		lines = plain(INFO, 'fields').split('\n')
		self.assertEqual(lines[0].index('request'), lines[1].index('GET'))

	def test_a_name_longer_than_the_rest_widens_the_column_and_a_very_long_one_does_not(self):
		lines = plain('{"msg":"m","a":1,"sixteen_letters_":2,"' + 'x' * 40 + '":3}', 'fields').split('\n')
		self.assertEqual(lines[1:], ['    a                 1', '    sixteen_letters_  2', '    ' + 'x' * 40 + '  3'])

	def test_yaml_is_the_log_as_yaml_with_the_values_in_a_column(self):
		self.assertEqual(plain(INFO, 'yaml').split('\n'), [
			'level:  info',
			'ts:     2026-11-26T10:32:01.123Z',
			'msg:    request completed',
			'method: GET',
			'status: 200',
			'user:',
			'  id: 42',
			'  roles:',
			'    - admin',
			'    - dev',
		])

	def test_yaml_quotes_what_would_not_read_as_the_same_string(self):
		line = json.dumps({'a': 'kafkajs: Starting', 'b': '200', 'c': 'true', 'd': '', 'e': '- x', 'f': 'plain text', 'g': 'two\nlines', 'h': [], 'i': {}, 'j': None, 'k: l': 1, 'm': [{'n': 1, 'o': 2}]})
		self.assertEqual(plain(line, 'yaml').split('\n'), [
			'a:      "kafkajs: Starting"',
			'b:      "200"',
			'c:      "true"',
			'd:      ""',
			'e:      "- x"',
			'f:      plain text',
			'g: |',
			'  two',
			'  lines',
			'h:      []',
			'i:      {}',
			'j:      null',
			'"k: l": 1',
			'm:',
			'  - n: 1',
			'    o: 2',
		])

	def test_the_time_is_not_dimmed(self):
		self.assertTrue(log_formatting.format_line(INFO, 'compact').startswith('10:32:01.123 '))

	def test_pretty_is_still_the_same_json(self):
		tricky = json.dumps({'level': 'warn', 'msg': 'a "quoted" \\ value\n\twith lines', 'n': [1, {'k': None}], 'empty': {}, 'unicode': 'héllo ✓'})
		self.assertEqual(json.loads(plain(tricky, 'pretty')), json.loads(tricky))

	def test_what_is_not_a_json_object_is_left_alone(self):
		for line in ('plain text', '{"a":1', '[1,2]', '{}', '"text"', '42', 'prefix {"a":1}', '{"a":1} suffix', '{a:1}', "{'a':1}", ''):
			self.assertIsNone(plain(line), line)

	def test_off_and_unknown_modes_format_nothing(self):
		self.assertIsNone(plain(INFO, 'off'))
		self.assertIsNone(plain(INFO, 'fancy'))

	def test_quotes_braces_and_separators_inside_a_value_are_part_of_the_value(self):
		line = json.dumps({'msg': 'done', 'path': '/users?q="bob"&x={1}', 'note': 'two words', 'eq': 'a=b', 'empty': ''})
		self.assertEqual(plain(line), 'done  path=/users?q="bob"&x={1} note="two words" eq=a=b empty=""')

	def test_a_value_of_several_lines_goes_below_as_the_lines_it_is(self):
		line = json.dumps({'level': 'error', 'msg': 'query failed', 'err': 'syntax error at "}"\n  at db.query (db.js:12)\n\tat handler', 'retry': False})
		self.assertEqual(plain(line).split('\n'), [
			'ERROR query failed  retry=false',
			'    err: syntax error at "}"',
			'        at db.query (db.js:12)',
			'          at handler',
		])

	def test_control_and_invisible_characters_in_a_value_are_written_out_not_sent(self):
		# an escape would start a colour or move the cursor of a terminal; a zero-width space is a
		# colour marker of the console
		line = json.dumps({'msg': 'a\x1b[31mred\x07', 'k': 'x\u200by\u202ez\r', 'block': 'one\n\x1b[2Jtwo'})
		for mode in ('compact', 'fields', 'pretty'):
			text = plain(line, mode)
			for character in '\x1b\x07\u200b\u202e\r':
				self.assertNotIn(character, text, mode)
		self.assertIn('a\\u001b[31mred\\u0007', plain(line))
		# the carriage return is blank, so the value is in quotes
		self.assertIn('k="x\\u200by\\u202ez\\r"', plain(line))

	def test_the_only_escapes_in_the_output_are_the_colours(self):
		line = json.dumps({'level': 'info', 'ts': 1, 'msg': 'm', 'k': '\x1b[2J', 'n': 1})
		for mode in ('compact', 'fields', 'pretty'):
			text = log_formatting.format_line(line, mode)
			known = (log_formatting.RESET, log_formatting.DIM, log_formatting.RED, log_formatting.GREEN, log_formatting.YELLOW, log_formatting.BLUE, log_formatting.MAGENTA, log_formatting.CYAN)
			for piece in text.split('\x1b')[1:]:
				self.assertTrue(any(('\x1b' + piece).startswith(code) for code in known), repr(piece))

	def test_numbers_are_shown_as_they_were_written(self):
		self.assertEqual(plain('{"a":1.50,"b":12345678901234567890,"c":1e3,"d":-0.0}'), 'a=1.50 b=12345678901234567890 c=1e3 d=-0.0')

	def test_levels_by_name_and_by_number(self):
		for value, name, color in (('"warning"', 'WARN', log_formatting.YELLOW), ('50', 'ERROR', log_formatting.RED), ('"DEBUG"', 'DEBUG', log_formatting.BLUE), ('30', 'INFO', log_formatting.GREEN), ('"custom"', 'CUSTOM', None)):
			self.assertEqual(log_formatting.level_text(json.loads(value, parse_int=log_formatting.Number)), (name, color))
		self.assertEqual(plain('{"severity":"warning","message":"slow"}'), 'WARN  slow')

	def test_time_from_a_date_with_or_without_fraction_and_from_an_epoch(self):
		self.assertEqual(log_formatting.time_text('2026-11-26T10:32:01Z'), '10:32:01')
		self.assertEqual(log_formatting.time_text('2026-11-26 10:32:01,5'), '10:32:01.500')
		self.assertEqual(log_formatting.time_text('2026-11-26T10:32:01.123456789+05:30'), '10:32:01.123')
		self.assertEqual(log_formatting.time_text('yesterday'), 'yesterday')
		# the same instant in seconds, milliseconds and nanoseconds reads the same
		seconds = log_formatting.time_text(log_formatting.Number('1795689122'))
		self.assertRegex(seconds, r'^\d\d:\d\d:02\.000$')
		self.assertEqual(log_formatting.time_text(log_formatting.Number('1795689122000')), seconds)
		self.assertEqual(log_formatting.time_text(log_formatting.Number('1795689122000000000')), seconds)

	def test_a_log_with_none_of_the_known_fields_is_its_fields(self):
		self.assertEqual(plain('{"a":1,"b":"x"}'), 'a=1 b=x')
		self.assertEqual(plain('{"msg":""}'), 'msg=""')

	def test_the_blank_a_line_starts_with_is_kept_on_every_line_of_it(self):
		self.assertEqual(plain('  {"msg":"m","e":"a\\nb"}'), '  m\n      e: a\n        b')

	def test_a_line_the_program_coloured_is_still_found(self):
		self.assertEqual(plain('\x1b[32m{"msg":"m"}\x1b[0m'), 'm')

	def test_a_very_long_line_and_a_very_deep_one_are_left_alone(self):
		self.assertIsNone(plain('{"a":"' + 'x' * log_formatting.MAX_LINE + '"}'))
		self.assertIsNone(plain('{"a":' * 100000 + '1' + '}' * 100000))

	def test_mode_of_takes_the_first_that_names_a_mode(self):
		self.assertEqual(log_formatting.mode_of(None, 'pretty', 'compact'), 'pretty')
		self.assertEqual(log_formatting.mode_of('nonsense', None), 'normal')
		self.assertEqual(log_formatting.mode_of(True), 'compact')
		self.assertEqual(log_formatting.mode_of(False, 'compact'), 'normal')
		self.assertEqual(log_formatting.mode_of('off', 'compact'), 'normal')
		self.assertEqual(log_formatting.mode_of('table', 'fields'), 'fields')


class StreamTests(unittest.TestCase):
	def test_a_line_that_arrives_in_pieces_is_formatted_once_it_has_ended(self):
		stream = log_formatting.Stream('compact', colors=False)
		self.assertEqual(stream.feed('before\n{"msg":"he'), [('before\n', False)])
		self.assertTrue(stream.pending)
		self.assertEqual(stream.feed('llo","k":1}\nafter'), [(RULE + '\nhello  k=1\n', True), ('after', False)])
		self.assertFalse(stream.pending)

	def test_what_cannot_start_an_object_is_never_held(self):
		stream = log_formatting.Stream('compact', colors=False)
		self.assertEqual(stream.feed('$ '), [('$ ', False)])
		self.assertEqual(stream.feed('Password: '), [('Password: ', False)])
		self.assertFalse(stream.pending)

	def test_a_held_start_is_given_up_as_it_is(self):
		stream = log_formatting.Stream('compact', colors=False)
		self.assertEqual(stream.feed('{ waiting'), [])
		self.assertEqual(stream.flush(), [('{ waiting', False)])
		self.assertEqual(stream.flush(), [])

	def test_terminal_lines_keep_their_line_endings(self):
		stream = log_formatting.Stream('compact', colors=False, terminal=True)
		self.assertEqual(stream.feed_text('{"msg":"m","e":"a\\nb"}\r\nplain\r\n'), 'm\r\n    e: a\r\n      b\r\nplain\r\n')

	def test_nothing_is_touched_on_the_alternate_screen(self):
		stream = log_formatting.Stream('compact', colors=False, terminal=True)
		inside = '\x1b[?1049h{"msg":"in an editor"}\r\n'
		self.assertEqual(stream.feed_text(inside), inside)
		self.assertEqual(stream.feed_text('{"msg":"still"}\r\n'), '{"msg":"still"}\r\n')
		self.assertEqual(stream.feed_text('\x1b[?1049l{"msg":"out"}\r\n'), '\x1b[?1049lout\r\n')

	def test_off_passes_everything_through(self):
		stream = log_formatting.Stream('off')
		self.assertEqual(stream.feed('{"msg":"m"}\n{'), [('{"msg":"m"}\n{', False)])
		self.assertFalse(stream.pending)

	def test_no_output_is_lost_or_reordered_whatever_the_pieces(self):
		text = 'a\n{"msg":"m"}\r\n{not json}\n  {"k":[1,2]}\nlast {'
		whole = log_formatting.Stream('compact', colors=False)
		expected = whole.feed_text(text) + ''.join(piece for piece, _ in whole.flush())
		for size in (1, 2, 3, 7):
			stream = log_formatting.Stream('compact', colors=False)
			out = ''.join(stream.feed_text(text[at:at + size]) for at in range(0, len(text), size))
			out += ''.join(piece for piece, _ in stream.flush())
			self.assertEqual(out, expected, size)


def run(text, mode, **options):
	stream = log_formatting.Stream(mode, colors=False, **options)
	return stream, stream.feed_text(text) + ''.join(piece for piece, _ in stream.flush())


class KindsOfLogTests(unittest.TestCase):
	def test_a_line_of_text_that_starts_with_a_time_or_a_level_is_a_log(self):
		for line, expected in (
			('2026-11-30 10:17:01,000 ERROR [auth-gateway] upstream timed out', {'time': '2026-11-30 10:17:01,000', 'level': 'ERROR', 'service': 'auth-gateway', 'msg': 'upstream timed out'}),
			('2026-11-30T10:17:02Z - billing.worker - INFO - charged invoice 42', {'time': '2026-11-30T10:17:02Z', 'level': 'INFO', 'service': 'billing.worker', 'msg': 'charged invoice 42'}),
			('[INFO] 10:17:03 started', {'time': '10:17:03', 'level': 'INFO', 'msg': 'started'}),
			('INFO:     127.0.0.1:5312 - "GET / HTTP/1.1" 200 OK', {'level': 'INFO', 'msg': '127.0.0.1:5312 - "GET / HTTP/1.1" 200 OK'}),
			('2026/11/30 10:17:04 listening on :8080', {'time': '2026/11/30 10:17:04', 'msg': 'listening on :8080'}),
			('WARN api: slow query', {'level': 'WARN', 'service': 'api', 'msg': 'slow query'}),
			('error: no such file', {'level': 'error', 'msg': 'no such file'}),
		):
			record = log_formatting.record_of(line)
			self.assertIsNotNone(record, line)
			self.assertEqual((record.kind, dict(record.fields)), ('text', expected), line)

	def test_a_zone_after_the_time_and_a_process_after_the_level_are_not_the_message(self):
		for line, expected in (
			('[13:59:45.690 +0530] INFO: [connectToRedis] Attempting to connect to Redis...', {'time': '13:59:45.690 +0530', 'level': 'INFO', 'service': 'connectToRedis', 'msg': 'Attempting to connect to Redis...'}),
			('[2026-12-18 13:59:46.224 +05:30] WARN (4821): slow', {'time': '2026-12-18 13:59:46.224 +05:30', 'level': 'WARN', 'pid': '4821', 'msg': 'slow'}),
			('[13:59:46.224] INFO (api/4821): started', {'time': '13:59:46.224', 'level': 'INFO', 'service': 'api', 'pid': '4821', 'msg': 'started'}),
			('13:59:46 - 5 retries left', {'time': '13:59:46', 'msg': '5 retries left'}),
		):
			record = log_formatting.record_of(line)
			self.assertEqual((record.kind, dict(record.fields)), ('text', expected), line)
		self.assertEqual(plain('[13:59:45.690 +0530] INFO: [connectToRedis] Attempting'), '13:59:45.690 INFO  Attempting  service=connectToRedis')

	def test_a_line_of_dots_is_between_two_logs_and_what_a_log_has_under_it_stays_with_it(self):
		text = 'starting\n{"msg":"a"}\n    at main.js:3\n\n  {"msg":"b"}\n'
		self.assertEqual(run(text, 'compact')[1], 'starting\n' + RULE + '\na\n    at main.js:3\n\n' + RULE + '\n  b\n')
		self.assertEqual(RULE, ('\u00b7  ' * 27)[:79].rstrip())
		two = '{"msg":"a"}\n{"msg":"b"}\n'
		self.assertEqual(run(two, 'compact', columns=12)[1], 'a\n\u00b7  \u00b7  \u00b7  \u00b7\nb\n')
		self.assertEqual(run(two, 'compact', columns=12, divider='dashes')[1], 'a\n' + '-' * 11 + '\nb\n')
		self.assertEqual(run(two, 'compact', columns=12, divider='line')[1], 'a\n' + '\u2500' * 11 + '\nb\n')
		self.assertEqual(run(two, 'compact', divider='none')[1], 'a\nb\n')
		self.assertEqual(run(two, 'compact', divider='wavy')[1], 'a\n' + RULE + '\nb\n')
		self.assertEqual(log_formatting.divider_of(None, 'line', 'dashes'), 'line')
		self.assertEqual(run('{"msg":"a"}\n{"msg":"b"}\n', 'normal')[1], '{"msg":"a"}\n{"msg":"b"}\n')

	def test_the_fields_of_every_log_of_a_stream_are_in_one_column(self):
		_, out = run('{"msg":"a","a_rather_long_name":1}\n{"msg":"b","k":2}\n', 'fields')
		self.assertEqual(out.split('\n')[4], '    k                   2')
		_, out = run('{"a_rather_long_name":1}\n{"k":2}\n', 'yaml')
		self.assertEqual(out.split('\n')[2], 'k:                  2')

	def test_text_that_does_not_start_as_a_log_is_left_alone(self):
		for line in ('Starting the server', 'Traceback (most recent call last):', '  File "x.py", line 3', 'ValueError: bad', 'Error in the config', 'Listening: 8080', '', '   ', '100% done'):
			self.assertIsNone(log_formatting.record_of(line), line)
			self.assertIsNone(plain(line), line)

	def test_nothing_of_a_line_of_text_is_dropped(self):
		record = log_formatting.record_of('10:17:01 INFO [api] a b=c {"d":1} | e')
		self.assertEqual(record.fields['msg'], 'a b=c {"d":1} | e')

	def test_a_line_of_pairs_is_its_pairs(self):
		record = log_formatting.record_of('level=info ts=2026-11-30T10:17:03Z msg="cache \\"warmed\\"" keys=120 empty=')
		self.assertEqual((record.kind, dict(record.fields)), ('pairs', {'level': 'info', 'ts': '2026-11-30T10:17:03Z', 'msg': 'cache "warmed"', 'keys': '120', 'empty': ''}))
		self.assertIsNone(log_formatting.record_of('a=1'))
		self.assertIsNone(log_formatting.record_of('a=1 and b=2'))

	def test_the_first_line_of_a_csv_or_a_tsv_is_the_names_of_the_rest(self):
		_, out = run('time,level,msg,code\n2026-11-30T10:16:58.219Z,debug,"hello, world",200\nnot a row\n', 'compact')
		self.assertEqual(out, 'time,level,msg,code\n' + RULE + '\n10:16:58.219 DEBUG hello, world  code=200\nnot a row\n')
		_, out = run('id\tname\n42\tAsha\n', 'compact')
		self.assertEqual(out, 'id\tname\n' + RULE + '\nid=42 name=Asha\n')

	def test_a_sentence_with_commas_and_a_line_that_is_not_the_first_are_not_names(self):
		self.assertIsNone(log_formatting.header_of('one, two, three'))
		self.assertIsNone(log_formatting.header_of('a,b'))
		self.assertIsNone(log_formatting.header_of('a,a,b'))
		_, out = run('hello\na,b,c\n1,2,3\n', 'compact')
		self.assertEqual(out, 'hello\na,b,c\n1,2,3\n')

	def test_a_line_that_moves_the_cursor_or_rewrites_itself_is_not_looked_at(self):
		for line in ('10:17:01 INFO \x1b[2Kdone', '10:17:01 INFO 10%\r10:17:01 INFO 20%'):
			self.assertIsNone(log_formatting.record_of(line), repr(line))
		self.assertEqual(plain('\x1b[32m10:17:01 INFO\x1b[0m done'), '10:17:01 INFO  done')

	def test_every_mode_but_normal_shows_every_kind(self):
		text = '{"level":"info","msg":"a"}\n10:17:01 INFO b\nlevel=info msg=c\n'
		self.assertEqual(run(text, 'normal')[1], text)
		self.assertEqual(run(text, 'compact')[1], 'INFO  a\n' + RULE + '\n10:17:01 INFO  b\n' + RULE + '\nINFO  c\n')
		self.assertEqual(run(text, 'fields')[1], 'INFO  a\n' + RULE + '\n10:17:01 INFO  b\n' + RULE + '\nINFO  c\n')
		self.assertEqual(run(text, 'yaml')[1], 'level: info\nmsg:   a\n' + RULE + '\ntime:  10:17:01\nlevel: INFO\nmsg:   b\n' + RULE + '\nlevel: info\nmsg:   c\n')
		self.assertEqual([json.loads(piece) for piece in run(text, 'pretty')[1].split(RULE + '\n')],
			[{'level': 'info', 'msg': 'a'}, {'time': '10:17:01', 'level': 'INFO', 'msg': 'b'}, {'level': 'info', 'msg': 'c'}])


class CopyTests(unittest.TestCase):
	@unittest.skipUnless(TERMINUS_COPY.exists(), 'Terminus is not beside the Debugger here')
	def test_terminus_has_the_same_file(self):
		self.assertEqual(TERMINUS_COPY.read_bytes(), SOURCE.read_bytes(),
			'modules/log_formatting.py and Terminus/terminus/log_formatting.py differ: copy the one that was changed over the other')


if __name__ == '__main__':
	unittest.main()
