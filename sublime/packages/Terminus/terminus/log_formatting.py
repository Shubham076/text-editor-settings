'''Logs a program prints, made readable: `log_formatting`

	{"level":"info","ts":"2026-11-26T10:32:01.123Z","msg":"request completed","status":200}

reads, in the `compact` mode, as

	10:32:01.123 INFO  request completed  status=200

	normal    as the program printed it
	compact   a line a log: the time, the level, the message, then `key=value`
	fields    the time, level and message, then a line for each field
	pretty    the log as json, indented
	yaml      the log as yaml, `key: value`, the values in a column

Between one log and the next there is a line in every mode but `normal`, so where a log of
several lines ends is seen at a glance: `dots` set apart (the default), `dashes`, a thin `line`,
or `none` (`DIVIDERS`). The fields of the logs are set in one column for the
whole of the output, not one of each log's own.

Every mode but `normal` works on every kind of line that is a log: a json object, a row of a csv
or tsv (the first line of the output being the names), a line of `key=value` pairs, and a line of
text that starts with a time or a level (`2026-11-26 10:32:01,123 INFO [api] started`), of which
the time, the level and the service in front are taken and the rest is the message. Anything else
is passed on as it came.

This file is the same in the Debugger (`modules/log_formatting.py`) and in Terminus
(`terminus/log_formatting.py`): neither package needs the other, so each has a copy, and a test of
the Debugger fails when the two differ. It imports nothing of Sublime's.

A json object is read with a real parser: quotes, braces and escapes inside a value are the
parser's business.

What comes out is coloured with the eight plain ansi colours and nothing else, which both a
terminal and the Debugger's console understand. A value is text of the program, not of the
terminal: a control character in it (an escape that would start a colour, or move the cursor) is
written out as its `\\uXXXX`, never sent.
'''

import csv
from collections import OrderedDict
import json
import re
import time

MODES = ('normal', 'compact', 'fields', 'pretty', 'yaml')
# the modes that format
FORMATS = MODES[1:]
# what the modes were called when only json was formatted (`json_logs`)
FORMER = {'off': 'normal'}

TIME_KEYS = ('ts', 'time', 'timestamp', '@timestamp', 't', 'asctime')
LEVEL_KEYS = ('level', 'lvl', 'severity', 'levelname', 'loglevel', 'log.level')
MESSAGE_KEYS = ('msg', 'message', 'event')

RESET = '\x1b[0m'
DIM = '\x1b[90m'
RED = '\x1b[31m'
GREEN = '\x1b[32m'
YELLOW = '\x1b[33m'
BLUE = '\x1b[34m'
MAGENTA = '\x1b[35m'
CYAN = '\x1b[36m'

# The name of a field is what the eye looks for in a line of them, so it has a colour of its own
# and is not dimmed: grey on the background of a light colour scheme was hard to read. A number
# or a constant is the colour a colour scheme tends to give one. The time is in the colour of the
# text: it is what a log is looked up by. Only the line between two logs and the `=` are dimmed.
KEY = CYAN
CONSTANT = MAGENTA

# The line between two logs, repeated across the output (`Stream.columns`). It is there to be
# found when looked for and not to be read: the dots are three columns apart, since a dot a
# column in the grey of a comment was a darker line than the logs it was between
DIVIDERS = ('dots', 'dashes', 'line', 'none')
RULES = {'dots': '\u00b7  ', 'dashes': '-', 'line': '\u2500'}
COLUMNS = 80
# The names of the fields are padded to this at least, which puts the values under the message
# of a headline that has a time and a level (`10:32:01.123 INFO  message`); the column grows to
# the longest name seen, and a name longer than `WIDEST` has its value after it and moves nothing
FIELD_WIDTH = 13
WIDEST = 28

# what pino and bunyan write for a level
NUMERIC_LEVELS = {10: 'trace', 20: 'debug', 30: 'info', 40: 'warn', 50: 'error', 60: 'fatal'}
LEVEL_NAMES = {'warning': 'warn', 'err': 'error', 'critical': 'fatal', 'crit': 'fatal', 'information': 'info', 'dbg': 'debug'}
LEVEL_COLORS = {
	'trace': DIM, 'debug': BLUE, 'info': GREEN, 'notice': GREEN, 'warn': YELLOW,
	'error': RED, 'fatal': RED, 'panic': RED, 'dpanic': RED, 'alert': RED, 'emergency': RED,
}

# a line longer than this is not looked at: it is data, not a log
MAX_LINE = 256 * 1024

SGR = r'(?:\x1b\[[0-9;]*m)*'
# a line that may be an object, whatever colour the program wrapped it in
CANDIDATE = re.compile(r'^(\s*)' + SGR + r'(\{.*\})' + SGR + r'\s*$', re.DOTALL)
# a piece of a line that may still become one
OPENING = re.compile(r'^\s*' + SGR + r'\{')
# the full screen of an editor or a pager: lines are placed there, not printed
ALTERNATE_SCREEN = re.compile(r'\x1b\[\?(?:1049|1047|47)([hl])')
ISO_TIME = re.compile(r'^(?:\d{4}[-/]\d\d[-/]\d\d[T ]|[A-Z][a-z]{2} [ \d]\d )?(\d\d:\d\d:\d\d)(?:[.,](\d+))?')
# what must not reach a terminal or a view as itself: the control characters, the invisible
# characters (the console's colour markers are zero-width spaces), and the ones that reorder text
UNSAFE = re.compile('[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]')
UNSAFE_INLINE = re.compile('[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]')
SHORT_ESCAPES = {'\n': '\\n', '\r': '\\r', '\t': '\\t'}

# a colour, and nothing else a terminal is told
COLOUR = re.compile(r'\x1b\[[0-9;]*m')
# anything a terminal is told: of a piece that is nothing else, nothing is seen
CONTROL = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')
# what makes a line more than its text: the rest of the escapes, a return in the middle, a backspace
NOT_A_LINE = re.compile('[\x1b\r\x08]')
SPACE = re.compile(r'\s*')
NUMERIC = re.compile(r'^-?\d+(?:\.\d+)?$')
PAIR = re.compile(r'([A-Za-z_@][\w.\-@/]*)=("(?:[^"\\]|\\.)*"|[^\s"]*)(?:\s+|$)')
# the zone may come after a blank, and after a time without a date: `[13:59:45.690 +0530]`, as pino-pretty writes it
ZONE = r'(?: ?(?:Z|[+-]\d\d:?\d\d)(?![\d:]))?'
STAMP = r'(?:\d{4}[-/]\d\d[-/]\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?' + ZONE + r'|\d\d:\d\d:\d\d(?:[.,]\d+)?' + ZONE + r'|[A-Z][a-z]{2} [ \d]\d \d\d:\d\d:\d\d)'
LEVEL_WORDS = ('TRACE', 'DEBUG', 'INFO', 'NOTICE', 'WARNING', 'WARN', 'ERROR', 'ERR', 'FATAL', 'CRITICAL', 'CRIT', 'PANIC')
LEVEL_WORD = '(?:' + '|'.join(LEVEL_WORDS) + ')'
# the start of a line that may yet be a time, or a level
PARTIAL_TIME = re.compile(r'^\[?\d[\d\-/:T., +Z]{0,34}$')
PARTIAL_WORD = re.compile(r'^\[?\s*([A-Za-z]{1,8})$')
TEXT_TIME = re.compile(r'\[?(' + STAMP + r')\]?(?=[\s:|\-]|$)')
TEXT_LEVEL = re.compile(r'(?:\[\s*(' + LEVEL_WORD + r')\s*\]|(' + LEVEL_WORD + r')(?=[\s:|\-]|$))', re.IGNORECASE)
NAME_THEN_LEVEL = re.compile(r'([A-Za-z_][\w.\-/]{0,39})\s+(?:[-|]\s+)?\[?(' + LEVEL_WORD + r')\]?(?=[\s:|\-]|$)')
# `[api]`, or `api:` and `com.example.Api:`; a word with a capital and a colon is how a sentence starts
TEXT_SERVICE = re.compile(r'(?:\[([^\[\]]{1,40})\]|((?:[a-z_][\w\-/]{0,39}|[A-Za-z_][\w\-/]*(?:\.[\w\-/]+)+)):(?=\s|$))')
# `(1234)` or `(api/1234)` after the level: the process, and its name, as pino-pretty writes them
PROCESS = re.compile(r'\((?:([^()\s/]{1,40})/)?(\d{1,10})\)(?=[\s:]|$)')
# what is between the parts in front of a line: blanks, and a ` - `, ` | ` or `:`
BETWEEN = re.compile(r'\s*(?:(?:[-|]+(?=\s)|:)\s*)?')
COLUMN_NAME = re.compile(r'^[A-Za-z_@#][\w.@#\-/()%]*(?: [\w.@#\-/()%]+)*$')


class Number(str):
	'''A number as the program wrote it: `1.50` stays `1.50`, and a long integer keeps its digits'''


def parse(line):
	'''The object a line is, or `None`; the second value is the blank the line started with'''
	if len(line) > MAX_LINE:
		return None, ''
	match = CANDIDATE.match(line)
	if not match:
		return None, ''
	try:
		value = json.loads(match.group(2), parse_float=Number, parse_int=Number, parse_constant=Number)
	except (ValueError, RecursionError):
		return None, ''
	if not isinstance(value, dict) or not value:
		return None, ''
	return value, match.group(1)


def escape(text, inline=True):
	'''`text` with nothing in it that a terminal or a view would act on; a block keeps its newlines and tabs'''
	def replacement(match):
		character = match.group()
		return SHORT_ESCAPES.get(character) or '\\u{:04x}'.format(ord(character))
	return (UNSAFE_INLINE if inline else UNSAFE).sub(replacement, text)


def paint(text, color, colors):
	return color + text + RESET if colors and color and text else text


def take(record, keys):
	'''Takes the first of `keys` the record has a plain value for out of it'''
	for key in keys:
		value = record.get(key)
		if isinstance(value, str) and not isinstance(value, Number) and value.strip() or isinstance(value, Number):
			del record[key]
			return value
	return None


def time_text(value):
	'''The time of day of a timestamp: of an iso date its own, of an epoch the local one'''
	if value is None:
		return ''
	if isinstance(value, Number):
		try:
			seconds = float(value)
		except ValueError:
			return escape(value)
		# seconds, milliseconds, microseconds or nanoseconds since 1970, told apart by their size
		for scale in (1, 1e3, 1e6, 1e9):
			if abs(seconds) / scale < 1e11:
				seconds /= scale
				break
		try:
			local = time.localtime(seconds)
		except (OverflowError, OSError, ValueError):
			return escape(value)
		return '{}.{:03d}'.format(time.strftime('%H:%M:%S', local), int(seconds * 1000) % 1000)
	match = ISO_TIME.match(value)
	if not match:
		return escape(value.strip())
	return match.group(1) + ('.' + (match.group(2) + '00')[:3] if match.group(2) else '')


def level_text(value):
	'''(name, colour) of a level: `INFO` in green; `('', None)` when there is none'''
	if value is None:
		return '', None
	name = str(value).strip().lower()
	if isinstance(value, Number):
		try:
			name = NUMERIC_LEVELS.get(int(float(value)), name)
		except (ValueError, OverflowError):
			pass
	name = LEVEL_NAMES.get(name, name)
	return escape(name.upper()), LEVEL_COLORS.get(name)


def headline(record, colors):
	'''`10:32:01.123 INFO  request completed`, from the fields it takes out of the record'''
	when = time_text(take(record, TIME_KEYS))
	level, color = level_text(take(record, LEVEL_KEYS))
	message = take(record, MESSAGE_KEYS)
	parts = []
	if when:
		parts.append(when)
	if level:
		parts.append(paint(level.ljust(5), color, colors))
	if message is not None:
		# a message of several lines is one line here, the headline is what a log is found by
		parts.append(escape(str(message)))
	return ' '.join(parts)


def scalar(value, colors):
	'''A value that is not a string, an object or a list: a number, `true`, `false`, `null`'''
	if value is None:
		text = 'null'
	elif value is True:
		text = 'true'
	elif value is False:
		text = 'false'
	else:
		text = escape(str(value))
	return paint(text, CONSTANT, colors)


def quoted(text):
	'''A string in quotes, for where it would not be told from what is around it'''
	return '"' + escape(text.replace('\\', '\\\\').replace('"', '\\"')) + '"'


def inline(value, colors, top=True):
	'''A value on one line: `GET`, `"two words"`, `200`, `[admin, dev]`, `{id: 42}`'''
	if isinstance(value, str) and not isinstance(value, Number):
		bare = value and not re.search(r'\s', value) and (top or not re.search(r'[,:\[\]{}"]', value))
		return escape(value) if bare else quoted(value)
	if isinstance(value, list):
		return '[' + ', '.join(inline(item, colors, False) for item in value) + ']'
	if isinstance(value, dict):
		return '{' + ', '.join('{}: {}'.format(paint(key_text(key), KEY, colors), inline(item, colors, False)) for key, item in value.items()) + '}'
	return scalar(value, colors)


def key_text(key):
	return escape(key) if key and not re.search(r'[\s=:"]', key) else quoted(key)


def is_block(value):
	'''A string of several lines: a stack trace, a query. It is shown as the lines it is'''
	return isinstance(value, str) and not isinstance(value, Number) and '\n' in value.strip('\r\n')


def block(value, indent, newline):
	lines = value.strip('\r\n').replace('\r\n', '\n').split('\n')
	return (newline + indent).join(escape(line.rstrip('\r'), inline=False).expandtabs(4) for line in lines)


def flatten(record, prefix=''):
	'''(key, value) of every field, an object inside as `user.id`, `user.name`'''
	for key, value in record.items():
		name = prefix + key_text(key)
		if isinstance(value, dict) and value:
			for pair in flatten(value, name + '.'):
				yield pair
		else:
			yield name, value


def compact(record, colors, newline):
	'''One line a log: the headline, then `key=value` of the rest; a value of several lines goes below'''
	line = headline(record, colors)
	fields, blocks = [], []
	for key, value in flatten(record):
		if is_block(value):
			blocks.append('    ' + paint(key + ':', KEY, colors) + ' ' + block(value, '      ', newline))
		else:
			fields.append(paint(key, KEY, colors) + paint('=', DIM, colors) + inline(value, colors))
	if fields:
		line += ('  ' if line else '') + ' '.join(fields)
	return newline.join([line] + blocks if line else blocks)


def column(names, widths, mode, least=0):
	'''How wide the names of the fields are set: the longest of them, and never less than a log before had

	`widths` is the `Stream`'s, the width each mode has come to, so the values of every log of
	the output are in one column. A name longer than `WIDEST` is left out of it.
	'''
	width = max([least] + [len(name) for name in names if len(name) <= WIDEST])
	if widths is not None:
		width = widths[mode] = max(width, widths.get(mode, 0))
	return width


def fields_mode(record, colors, newline, widths=None):
	'''The headline, and under it a line a field, the values in a column'''
	lines = [headline(record, colors)]
	names = [key_text(key) for key in record]
	width = column(names, widths, 'fields', FIELD_WIDTH)
	for name, value in zip(names, record.values()):
		text = block(value, ' ' * (width + 6), newline) if is_block(value) else inline(value, colors)
		lines.append('    ' + paint(name.ljust(width), KEY, colors) + '  ' + text)
	return newline.join(line for line in lines if line)


def pretty(value, colors, newline, depth=0, key=None):
	'''The json itself, indented. It stays json: a string keeps its quotes and its escapes'''
	indent = '  ' * (depth + 1)
	if isinstance(value, dict) and value:
		items = ['{}{}: {}'.format(indent, paint(dumps(name), KEY, colors), pretty(item, colors, newline, depth + 1, name)) for name, item in value.items()]
		return '{' + newline + (',' + newline).join(items) + newline + '  ' * depth + '}'
	if isinstance(value, list) and value:
		items = [indent + pretty(item, colors, newline, depth + 1) for item in value]
		return '[' + newline + (',' + newline).join(items) + newline + '  ' * depth + ']'
	# a level is in its colour, as a name or as the number pino writes
	level = level_text(value)[1] if depth == 0 and key in LEVEL_KEYS else None
	if isinstance(value, Number):
		return paint(escape(value), level or CONSTANT, colors)
	if isinstance(value, str):
		return paint(dumps(value), level, colors)
	if isinstance(value, (dict, list)):
		return '{}' if isinstance(value, dict) else '[]'
	return scalar(value, colors)


YAML_WORDS = ('true', 'false', 'null', 'yes', 'no', 'on', 'off', '~')
# what a string of yaml may not start with, or have in it, without quotes
YAML_QUOTED = re.compile(r'''^[\s\-?:,\[\]{}#&*!|>'"%@`]|:\s|\s#|[:\s]$''')


def yaml_string(text):
	'''A string as yaml has it: as it is where that reads as the same string, in quotes where it does not'''
	if not text or YAML_QUOTED.search(text) or NUMERIC.match(text) or text.lower() in YAML_WORDS or UNSAFE_INLINE.search(text):
		return dumps(text)
	return text


def yaml_value(value, colors, key=None, top=False):
	# a level is in its colour, as a name or as the number pino writes
	level = level_text(value)[1] if top and key in LEVEL_KEYS else None
	if isinstance(value, Number):
		return paint(escape(value), level or CONSTANT, colors)
	if isinstance(value, str):
		return paint(yaml_string(value), level, colors)
	if isinstance(value, (dict, list)):
		return '{}' if isinstance(value, dict) else '[]'
	return scalar(value, colors)


def yaml_text(value):
	'''The lines of a string of several, under the `|` that says so'''
	return ['  ' + escape(line.rstrip('\r'), inline=False).expandtabs(4) for line in value.strip('\r\n').replace('\r\n', '\n').split('\n')]


def yaml_items(value, colors):
	'''The lines of a list: `- item`, what is inside an item set in under it'''
	lines = []
	for item in value:
		if isinstance(item, (dict, list)) and item:
			inner = yaml_lines(item, colors) if isinstance(item, dict) else yaml_items(item, colors)
			lines.append('- ' + inner[0])
			lines.extend('  ' + line for line in inner[1:])
		elif is_block(item):
			lines.append('- |')
			lines.extend(yaml_text(item))
		else:
			lines.append('- ' + yaml_value(item, colors))
	return lines


def yaml_lines(record, colors, widths=None):
	'''The lines of an object: `key: value`, the values of the ones that are next to each other in a column'''
	names = [yaml_string(key) for key in record]
	top = widths is not None
	plain = [name for name, value in zip(names, record.values()) if not (isinstance(value, (dict, list)) and value or is_block(value))]
	width = column(plain, widths, 'yaml')
	lines = []
	for name, (key, value) in zip(names, record.items()):
		head = paint(name, KEY, colors) + ':'
		if isinstance(value, dict) and value:
			lines.append(head)
			lines.extend('  ' + line for line in yaml_lines(value, colors))
		elif isinstance(value, list) and value:
			lines.append(head)
			lines.extend('  ' + line for line in yaml_items(value, colors))
		elif is_block(value):
			lines.append(head + ' |')
			lines.extend(yaml_text(value))
		else:
			lines.append(head + ' ' * max(1, width - len(name) + 1) + yaml_value(value, colors, key, top))
	return lines


def yaml_mode(record, colors, newline, widths=None):
	'''The log as yaml: every field it has, in the order it has them'''
	return newline.join(yaml_lines(record, colors, {} if widths is None else widths))


def dumps(text):
	# json escapes the control characters; the invisible ones it leaves are escaped the same way
	return escape(json.dumps(text, ensure_ascii=False))


class Record:
	'''A line that is a log: its fields in the order it has them, and the line itself

	`kind` is `json`, `delimited` (a row of a csv or tsv), `pairs` (`key=value`) or `text`.
	'''
	__slots__ = ('kind', 'fields', 'lead', 'raw')

	def __init__(self, kind, fields, raw, lead=''):
		self.kind = kind
		self.fields = fields
		self.raw = raw
		self.lead = lead


def plain_of(line):
	'''`line` without the colours a program gave it; `None` when it does more than colour (it moves the cursor, it rewrites itself)'''
	text = COLOUR.sub('', line)
	return None if NOT_A_LINE.search(text) else text


def value_of(text):
	'''A value read from text: a number is one, as it is in json'''
	return Number(text) if NUMERIC.match(text) else text


def parse_pairs(text):
	'''The fields of a line that is nothing but `key=value` pairs (logfmt), two of them at least'''
	body = text.strip()
	fields = OrderedDict()
	at = 0
	while at < len(body):
		match = PAIR.match(body, at)
		if not match:
			return None
		value = match.group(2)
		if value.startswith('"'):
			try:
				value = json.loads(value)
			except ValueError:
				value = value[1:-1]
			if not isinstance(value, str):
				return None
		else:
			value = value_of(value)
		fields[match.group(1)] = value
		at = match.end()
	return fields if len(fields) >= 2 else None


def parse_text(text):
	'''The fields of a line of text that starts as a log does: `time`, `level`, `service`, `msg`

	The time and the level may come either way round, in brackets or not, with ` - ` or ` | `
	between; a service is a name in brackets or a name with a colon after the two. A line with
	neither a time nor a level in front is not a log. What is left is the message, whatever is
	in it: nothing of a line is dropped.
	'''
	found = {}
	at = SPACE.match(text).end()
	for _ in range(2):
		match = 'time' not in found and TEXT_TIME.match(text, at)
		if match:
			found['time'] = match.group(1)
			at = BETWEEN.match(text, match.end()).end()
			continue
		match = 'level' not in found and TEXT_LEVEL.match(text, at)
		if match:
			# `Error` at the start of a sentence is a word; a level is in capitals, in brackets,
			# has a colon after it, or comes after the time
			bare = match.group(2)
			if bare and not (bare.isupper() or 'time' in found or text[match.end():match.end() + 1] == ':'):
				break
			found['level'] = match.group(1) or bare
			at = BETWEEN.match(text, match.end()).end()
			continue
		break
	if not found:
		return None
	if 'level' not in found:
		# `2026-11-26 10:32:01 - api - INFO - started`, the name before the level
		match = NAME_THEN_LEVEL.match(text, at)
		if match:
			found['service'], found['level'] = match.group(1), match.group(2)
			at = BETWEEN.match(text, match.end()).end()
	if 'level' in found:
		# `INFO (1234): started`, `INFO (api/1234): started`
		match = PROCESS.match(text, at)
		if match:
			if match.group(1) and 'service' not in found:
				found['service'] = match.group(1)
			found['pid'] = Number(match.group(2))
			at = BETWEEN.match(text, match.end()).end()
	if 'service' not in found:
		match = TEXT_SERVICE.match(text, at)
		if match:
			found['service'] = (match.group(1) or match.group(2)).strip()
			at = BETWEEN.match(text, match.end()).end()
	fields = OrderedDict((name, found[name]) for name in ('time', 'level', 'service', 'pid') if found.get(name))
	message = text[at:].strip()
	if message:
		fields['msg'] = message
	return fields


def split(text, delimiter):
	'''The values of a row of a csv or a tsv, a quoted one as what it says'''
	try:
		return next(csv.reader([text], delimiter=delimiter))
	except (csv.Error, StopIteration):
		return None


def header_of(text):
	'''(delimiter, names) when `text` is the first line of a csv or a tsv: the names of its columns

	Names, and not a sentence with commas in it: each a short one that starts with a letter, none
	twice, nothing blank around or between them. Two columns with a tab between are enough, a
	comma is in too much else for less than three.
	'''
	for delimiter, least in (('\t', 2), (',', 3)):
		if delimiter not in text:
			continue
		names = split(text, delimiter)
		if names and len(names) >= least and len(set(names)) == len(names) and all(COLUMN_NAME.match(name) for name in names):
			return delimiter, names
	return None


def record_of(line, header=None):
	'''The log a line (without its line ending) is, or `None`; `header` is the (delimiter, names) of a csv'''
	if len(line) > MAX_LINE:
		return None
	if '{' in line:
		value, lead = parse(line)
		if value is not None:
			return Record('json', value, COLOUR.sub('', line).strip(), lead)
	text = plain_of(line)
	if text is None or not text.strip():
		return None
	if header:
		values = split(text, header[0])
		if values and len(values) == len(header[1]):
			return Record('delimited', OrderedDict(zip(header[1], [value_of(value) for value in values])), text)
	lead = SPACE.match(text).group()
	found = parse_pairs(text)
	if found is not None:
		return Record('pairs', found, text.strip(), lead)
	found = parse_text(text)
	if found is not None:
		return Record('text', found, text.strip(), lead)
	return None


def shown(fields, mode, colors, newline, widths=None):
	'''The fields of a log in one of the modes; `widths` is how wide the names of the logs before were set'''
	if mode == 'pretty':
		return pretty(fields, colors, newline)
	if mode == 'yaml':
		return yaml_mode(fields, colors, newline, widths)
	if mode == 'fields':
		return fields_mode(dict(fields), colors, newline, widths)
	return compact(dict(fields), colors, newline)


def format_line(line, mode='compact', colors=True, newline='\n'):
	'''`line` (without its line ending) formatted, or `None` when it is not a log or `mode` does not format

	A line on its own: a row of a csv needs the names the output started with, which are a
	`Stream`'s to keep.
	'''
	if mode not in FORMATS:
		return None
	record = record_of(line)
	if record is None:
		return None
	try:
		text = shown(record.fields, mode, colors, newline)
	except RecursionError:
		return None
	if not text:
		return None
	return record.lead + text.replace(newline, newline + record.lead) if record.lead else text


def divider_of(*values):
	'''The first of `values` that names a line between logs, `dots` when none does'''
	for value in values:
		if isinstance(value, str) and value in DIVIDERS:
			return value
	return DIVIDERS[0]


def mode_of(*values):
	'''The first of `values` that names a mode, `normal` when none does: a task's own, then the setting'''
	for value in values:
		if value is True:
			return 'compact'
		if value is False:
			return 'normal'
		if isinstance(value, str) and value in FORMER:
			return FORMER[value]
		if isinstance(value, str) and value in MODES:
			return value
	return 'normal'


class Stream:
	'''Formats the logs in output that arrives in pieces

	`feed` takes a piece and returns what can be shown of it by now, as (text, formatted) pairs.
	A line is only known for a log when it has ended, so a piece that starts as one does (with a
	`{`, with a time) and has no newline yet is held back; `flush` gives it up as it is, for when
	the rest does not come (a program that prints `{` and waits). Anything else is passed on at
	once, so a prompt, a progress bar or what is typed is never held, and the rest of a line
	whose start was passed on is passed on as well.

	The first line of the output may be the names of a csv or a tsv: it is shown as it came, and
	the lines after it that have as many values are its rows.

	Before a log, when anything was shown before it, comes a line `columns` wide: what a
	program prints under a log (a stack trace, the fields pino-pretty sets in under its line)
	stays with the log above the line. Whoever shows the output sets `columns` to its width
	and `divider` to what the line is drawn with (`DIVIDERS`).

	With `terminal` the lines end in `\\r\\n` as they came, and nothing is touched while a full
	screen program (an editor, a pager) has the alternate screen.
	'''

	def __init__(self, mode='compact', colors=True, terminal=False, columns=COLUMNS, divider=DIVIDERS[0]):
		self.mode = mode_of(mode)
		self.colors = colors
		self.terminal = terminal
		self.columns = columns
		self.divider = divider
		# something has been shown: the next log has the line of dots above it
		self.ruled = False
		# how wide the names of the fields have been set so far, a mode: `column`
		self.widths = {}
		self.held = ''
		self.alternate = False
		# the start of the line that is arriving was passed on: its rest is not a line to look at
		self.midline = False
		# a line with something on it has been seen: only the first may be the names of a csv
		self.started = False
		self.header = None

	@property
	def pending(self):
		return bool(self.held)

	def feed_text(self, text):
		return ''.join(piece for piece, _ in self.feed(text))

	def feed(self, text):
		if self.mode == 'normal' or not text:
			return [(text, False)] if text else []
		out = []
		if self.terminal:
			at = 0
			for match in ALTERNATE_SCREEN.finditer(text):
				self.lines(text[at:match.end()], out)
				self.alternate = match.group(1) == 'h'
				# the screen changed: where the line that was arriving is at is not known any more
				self.midline = False
				at = match.end()
			self.lines(text[at:], out)
		else:
			self.lines(text, out)
		return self.merged(out)

	def flush(self):
		held, self.held = self.held, ''
		# blanks are not yet the start of a line: what comes after them may still be a log
		if held.strip():
			self.ruled = self.ruled or bool(CONTROL.sub('', held).strip())
			if not held.endswith('\n'):
				self.midline = True
		return [(held, False)] if held else []

	def lines(self, text, out):
		if self.alternate:
			held, self.held = self.held, ''
			if held + text:
				out.append((held + text, False))
			return
		text = self.held + text
		self.held = ''
		start = 0
		while True:
			end = text.find('\n', start)
			if end < 0:
				break
			line = text[start:end]
			ending = '\n'
			if line.endswith('\r'):
				line, ending = line[:-1], '\r\n'
			if self.midline:
				self.midline = False
				self.ruled = self.ruled or bool(CONTROL.sub('', line).strip())
				out.append((line + ending, False))
			else:
				self.line(line, ending, out)
			start = end + 1
		rest = text[start:]
		if not rest:
			return
		# The blanks a line starts with are held too: the line may be a log, and the line of dots
		# above it starts at the margin, not after them
		if not self.midline and len(rest) <= MAX_LINE and (not rest.strip() or self.may_be_a_log(rest)):
			self.held = rest
		else:
			out.append((rest, False))
			self.midline = True
			self.ruled = self.ruled or bool(CONTROL.sub('', rest).strip())

	def may_be_a_log(self, rest):
		'''Whether the start of a line is worth holding until its end

		It opens an object, it has a time or a level in front, or a csv is being read. Output that
		is not a terminal's is also held while it is still the start of a time or of a level, for
		the line that arrives a few characters at a time; in a terminal that would hold back what
		is typed.
		'''
		if OPENING.match(rest):
			return True
		plain = COLOUR.sub('', rest)
		if NOT_A_LINE.search(plain):
			return False
		if self.header:
			return True
		plain = plain.lstrip()
		if TEXT_TIME.match(plain) or TEXT_LEVEL.match(plain):
			return True
		if self.terminal:
			return False
		if PARTIAL_TIME.match(plain):
			return True
		word = PARTIAL_WORD.match(plain)
		return bool(word) and any(level.startswith(word.group(1).upper()) for level in LEVEL_WORDS)

	def line(self, line, ending, out):
		'''A whole line: formatted when it is a log, as it came when it is not'''
		if self.started or not line.strip():
			record = record_of(line, self.header)
		else:
			self.started = True
			record = record_of(line)
			text = plain_of(line) if record is None else None
			self.header = header_of(text) if text else None
		formatted = self.formatted(record, ending) if record else None
		if formatted is None:
			out.append((line + ending, False))
		else:
			rule = self.rule() if self.ruled else ''
			out.append(((rule + ending if rule else '') + formatted + ending, True))
		self.ruled = self.ruled or bool(CONTROL.sub('', line).strip())

	def rule(self):
		'''The line between two logs, one column short of the output's width so a terminal does not wrap it; nothing for `none`'''
		pattern = RULES.get(divider_of(self.divider))
		if not pattern:
			return ''
		try:
			columns = int(self.columns)
		except (TypeError, ValueError):
			columns = COLUMNS
		width = max(8, min(columns, 400) - 1)
		return paint((pattern * width)[:width].rstrip(), DIM, self.colors)

	def formatted(self, record, newline):
		try:
			text = shown(record.fields, self.mode, self.colors, newline, self.widths)
		except RecursionError:
			return None
		if not text:
			return None
		return record.lead + text.replace(newline, newline + record.lead) if record.lead else text

	@staticmethod
	def merged(pieces):
		out = []
		for text, formatted in pieces:
			if out and out[-1][1] == formatted:
				out[-1] = (out[-1][0] + text, formatted)
			else:
				out.append((text, formatted))
		return out
