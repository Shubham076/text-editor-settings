from __future__ import annotations


# Menlo advance width relative to the font size; used to clip text to the space a slot has.
CH = 0.602
# Geometry taken from the mockups (values in rem, 1rem = preview font size).
PAD = 1.1            # toolbar / tabs / footer horizontal padding
STRIP_END = 0.3      # the padding at the right end of the fixed strip: its last tool has the room of its own slot around it
PANE_PAD = 1.3       # debugger pane horizontal padding
PANE_CONTENT = 56    # widest a lone pane's rows get, so their action icons stay near the text
STACK_SHARE = 0.2    # the call stack's share of the Debugger tab; the variables take the rest
STACK_MIN = 20       # ...but never narrower than this, so frame names stay readable
ROW = 2.2            # debugger pane row height
LINE = 2.03          # console / terminal transcript row height
CONTROL = 1.7        # chevron / breakpoint marker slot
ACTION = 2.2         # inline action button slot (edit, remove, add)
TOOL = 2.65          # toolbar button slot
# The breakpoints tab: the list's share of the width, the line under a row saying what was added
# to the breakpoint, a row holding a boxed field, and its label
LIST_SHARE = 0.4
NOTE = 1.45
FIELD_ROW = 2.9
FIELD_LABEL = 8.2
# how far the marks of the tab are drawn down their square, to sit on the middle of the text beside them
MARK_DROP = 2.6
TOOLBAR = 3.8
TABS_HEIGHT = 3.4
FOOTER = 2.75
TAB_PAD = 1.0
# A configuration chip in the fixed strip: side padding, the air after its status dot, the
# air between two chips, and the longest name drawn on the selected chip and on the others
CHIP_PAD = 0.7
CHIP_DOT_GAP = 0.4
CHIP_GAP = 0.45
# The cross inside every chip: the gap before it, its box, and how far its icon is drawn down its
# square to sit on the middle of the name (see `icon_data_uri`)
CHIP_CROSS_GAP = 0.7
CHIP_CROSS = 1.0
CHIP_CROSS_DROP = 2.2
CHIP_NAME = 24
# the longest name on the tab of one console or terminal among several, in characters
TAB_NAME = 28
CHIP_SHORT = 14
ZW = '<span>&#8203;</span>'  # zero-width text that keeps a row's line box at the 1rem text height
TEXT_LINE = 1.46     # minihtml's natural line box for 1rem Menlo text (measured)
HEADING_LINE = 1.54  # the same for the 1.15rem section headings
TOOLBAR_PAD = 1.145  # vertical padding around the toolbar's line box (3.8rem bar with 1.2rem icons)
# Tab order. Console and Terminal only appear once a run produces them, and slot in right after
# the call stack so a run's output sits next to its frames. Breakpoints are global rather than
# configuration-owned, so their control lives in the toolbar instead of this tab row.
# What is watched has no tab: it is above the variables, and is added from the debug console's prompt.
TABS = (('debugger', 'Call Stack / Variables', None), ('console', 'Console', None), ('terminal', 'Terminal', None),
	('debugger_console', 'Debug Console', None))
# The tabs drawn by the live ui itself, in tab order, with the debugger attribute holding each panel
DASHBOARDS = (('debugger', 'callstack'), ('breakpoints', 'breakpoints_panel'))


# Every dimension is in rem so the preview scales with the preview font size. `line-height`
# on its own is not honoured by minihtml, so rows use an explicit height plus line-height,
# while bars holding padded inline controls (toolbar, filters, footer) use vertical padding.
CSS = '''
html { font-size: $fontpx; }
body { margin: 0; padding: 0; font-family: $fontfamily; font-size: 1rem; color: var(--foreground); background-color: var(--background); }
a { color: var(--foreground); text-decoration: none; }
.slot { display: inline-block; white-space: nowrap; }
.center { text-align: center; }
.right { text-align: right; }
.icon { margin: 0; padding: 0; }
.muted { color: color(var(--foreground) alpha(0.72)); }
.faint { color: color(var(--foreground) alpha(0.5)); }
.small { font-size: 0.9rem; }
.infoish { color: color(var(--greenish) min-contrast(var(--background) 4)); }
.link-color { color: var(--bluish); }
.string { color: $string; }
.number { color: $number; }
.warnish { color: color(var(--yellowish) min-contrast(var(--background) 4)); }
.errorish { color: var(--redish); }
.toolbar { padding-top: $toolpadrem; padding-bottom: $toolpadrem; background-color: var(--background); white-space: nowrap; }
.toolbar.brand-cell { padding-left: $padrem; border-left: 1px solid $line; border-radius: 0.4rem 0 0 0; }
.toolbar.controls-cell { padding-right: $padrem; border-right: 1px solid $line; border-radius: 0 0.4rem 0 0; }
.toolbar.joined { padding-left: $padrem; padding-right: $padrem; border-left: 1px solid $line; border-right: 1px solid $line; }
.toolbar.continued { border-radius: 0; }
.toolbar.strip { padding-right: 0.3rem; border-left: none; border-right: none; border-top: none; border-bottom: none; border-radius: 0; background-color: $strip; }
.strip .cfg { background-color: var(--background); }
.strip .cfg.active { background-color: color(var(--foreground) alpha(0.14)); }
.strip .tool.primary { background-color: color(var(--foreground) alpha(0.12)); }
.strip-title { font-weight: bold; }
.menu { padding-top: 0.4rem; padding-bottom: 0.4rem; white-space: nowrap; }
.menu-row { padding: 0.55rem 0.9rem; white-space: nowrap; }
.menu-row a { color: var(--foreground); }
.menu-hint { color: color(var(--foreground) alpha(0.6)); }
.menu-row.off { color: color(var(--foreground) alpha(0.45)); }
.menu-rule { height: 0; margin-top: 0.35rem; margin-bottom: 0.35rem; border-top: 1px solid $line; }
.brand { color: color(var(--foreground) alpha(0.72)); }
.picker { padding: 0.43rem 0.95rem; border: 1px solid color(var(--foreground) alpha(0.16)); border-radius: 0.4rem; background-color: color(var(--foreground) alpha(0.08)); font-weight: bold; }
.cfg { padding: 0.43rem $chippadrem; border: 1px solid color(var(--foreground) alpha(0.16)); border-radius: 0.4rem; color: color(var(--foreground) alpha(0.72)); }
.cfg.more { border: 1px solid color(var(--foreground) alpha(0.3)); color: var(--foreground); }
.cfg.active { border: 1px solid color(var(--foreground) alpha(0.3)); background-color: color(var(--foreground) alpha(0.08)); color: var(--foreground); font-weight: bold; }
.cfg.boxed { padding-right: 0; }
.cfg-name { color: color(var(--foreground) alpha(0.72)); }
.cfg-name.active { color: var(--foreground); font-weight: bold; }
.state { padding: 0.27rem 0.5rem; border-radius: 1rem; font-weight: bold; }
.paused { color: color(var(--yellowish) min-contrast(var(--background) 4)); background-color: color(var(--yellowish) alpha(0.15)); }
.running { color: color(var(--greenish) min-contrast(var(--background) 4)); background-color: color(var(--greenish) alpha(0.15)); }
.stopped { padding: 0.43rem 0.8rem; color: var(--foreground); background-color: $selection; }
.breakpoints-control { padding: 0.43rem 0.85rem; border-radius: 1rem; color: var(--foreground); background-color: $selection; }
.breakpoints-control.active { font-weight: bold; }
.separator { color: color(var(--foreground) alpha(0.25)); }
.tool { padding-top: 0.77rem; padding-bottom: 0.23rem; padding-left: 0.6rem; padding-right: 0.6rem; border-radius: 0.4rem; }
.tool.primary { background-color: $selection; }
.tool.active { background-color: color(var(--greenish) alpha(0.3)); }
.icon-button { padding: 0.2rem 0.3rem; border-radius: 0.3rem; }
.tabs { padding-left: $padrem; padding-right: $padrem; border-top: 1px solid $line; border-left: 1px solid $line; border-right: 1px solid $line; border-bottom: 1px solid $line; white-space: nowrap; }
.tabrow { padding-top: $tabpadrem; padding-bottom: $tabpadrem; white-space: nowrap; }
.tab { padding-left: $tabsiderem; padding-right: $tabsiderem; padding-bottom: $tabpadrem; border-bottom: 2px solid var(--background); color: color(var(--foreground) alpha(0.72)); }
.tab.active { color: var(--foreground); font-weight: bold; border-bottom: 2px solid var(--foreground); }
.underline { height: 2px; }
.bar { padding-top: 1.17rem; padding-bottom: 1.17rem; padding-left: 1.25rem; padding-right: 1.25rem; border-left: 1px solid $line; border-right: 1px solid $line; border-bottom: 1px solid $line; white-space: nowrap; }
.bar.tall { padding-top: 1.08rem; padding-bottom: 1.08rem; }
.chip { padding: 0.27rem 0.85rem; border: 1px solid color(var(--foreground) alpha(0.18)); border-radius: 1rem; color: color(var(--foreground) alpha(0.85)); background-color: $field; }
.chip.active { background-color: var(--foreground); color: var(--background); border: 1px solid var(--foreground); }
.transcript { padding: 1rem 1.25rem; border-left: 1px solid $line; border-right: 1px solid $line; }
.line { padding-top: $linepadrem; padding-bottom: $linepadrem; white-space: nowrap; }
.input { padding-top: 0.82rem; padding-bottom: 0.82rem; padding-left: 1.35rem; padding-right: 1.35rem; border-left: 1px solid $line; border-right: 1px solid $line; border-top: 1px solid $line; white-space: nowrap; }
.caret { color: var(--foreground); }
.footer { padding-top: 0.55rem; padding-bottom: 0.55rem; padding-left: $padrem; padding-right: $padrem; border: 1px solid $line; border-radius: 0 0 0.4rem 0.4rem; background-color: $raised; color: color(var(--foreground) alpha(0.72)); white-space: nowrap; }
.footer b { color: var(--foreground); }
.pane { padding-top: 0.8rem; padding-left: $panepadrem; padding-right: $panepadrem; white-space: nowrap; }
.pane.columns { border-right: 1px solid $line; }
.pane.first { border-left: 1px solid $line; }
.pane.last { border-right: 1px solid $line; }
.section-title { padding-top: $headpadrem; padding-bottom: $headpadrem; font-weight: bold; font-size: 1.15rem; white-space: nowrap; }
.row { padding-top: $rowpadrem; padding-bottom: $rowpadrem; white-space: nowrap; }
.gap { height: 0.4rem; }
.gap-large { height: 0.8rem; }
.group { font-size: 0.8rem; font-weight: bold; color: color(var(--foreground) alpha(0.7)); }
.thread { padding-top: 0.47rem; padding-bottom: 0.47rem; padding-left: 0.9rem; padding-right: 0.9rem; border-radius: 0.3rem; background-color: color(var(--foreground) alpha(0.05)); font-weight: bold; white-space: nowrap; }
.frame { padding-top: 0.57rem; padding-bottom: 0.57rem; margin-top: 0.1rem; margin-bottom: 0.1rem; padding-left: 0.9rem; padding-right: 0.9rem; border-radius: 0.3rem; white-space: nowrap; }
.frame.selected { background-color: $selection; }
.selected a, .selected .muted { color: var(--foreground); }
.btn { font-weight: normal; padding: 0.32rem 0.7rem; border-radius: 0.35rem; background-color: color(var(--foreground) alpha(0.14)); color: var(--foreground); }
.btn.off { background-color: color(var(--foreground) alpha(0.06)); color: color(var(--foreground) alpha(0.4)); }
.bp { padding-top: $rowpadrem; padding-bottom: $rowpadrem; padding-left: 0.4rem; padding-right: 0.4rem; border-radius: 0.35rem; white-space: nowrap; }
.bp.selected { background-color: $selection; }
.bp-note { padding-top: 0.15rem; padding-left: 0.17rem; font-size: 0.9rem; color: color(var(--foreground) alpha(0.72)); white-space: nowrap; }
.bp-note a { color: color(var(--foreground) alpha(0.72)); }
.field-row { padding-top: $fieldpadrem; padding-bottom: $fieldpadrem; white-space: nowrap; }
.field { padding-top: 0.45rem; padding-bottom: 0.45rem; padding-left: 0; padding-right: 0; border: 1px solid color(var(--foreground) alpha(0.2)); border-radius: 0.35rem; background-color: $field; }
.field.tall { display: inline-block; padding-left: 0.8rem; padding-right: 0.8rem; }
.field.tall.ghost { padding-left: 0; padding-right: 0; border: 1px solid var(--background); background-color: var(--background); }
.field-row.tall { padding-top: $fieldtoprem; padding-bottom: $fieldbottomrem; }
.pane-status { padding-top: 0.6rem; padding-bottom: 0.6rem; border-top: 1px solid $line; color: color(var(--foreground) alpha(0.78)); }
'''
COLORS = {
	'$line': 'color(var(--foreground) alpha(0.2))',
	'$raised': 'color(var(--background) lightness(+ 2%))',
	'$field': 'color(var(--background) lightness(+ 4%))',
	# the fixed strip under the output: the background a shade towards the text, so the bar reads
	# as a bar of its own and its chips, at the background colour, stand out of it
	'$strip': 'color(var(--background) blend(var(--foreground) 93%))',
}
