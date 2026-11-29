"""One clickable tab per terminal, drawn at the foot of a plain panel.

The strip is a block phantom, not a second input field: Tab stays in the terminal.

    [>_ Terminal 1] [>_ Terminal 2] [>_ Terminal 3 x] [+]                 [search] [clear]

A click on a tab shows that terminal, a click on the name of the one showing renames it, the
cross closes it. A tab is called "Terminal 1", "Terminal 2" and so on unless it was given a name.
"""

import base64
import html
import sys
import time

import sublime
import sublime_plugin

from .const import EXEC_PANEL
from .terminal import Terminal


ORDER_KEY = "terminus_view.tab_order"
NAME_KEY = "terminus_view.tab_name"
NUMBER_KEY = "terminus_view.tab_number"

# the longest a name is drawn before it is cut, and the shortest it is cut to when the row is full
NAME_MAX = 28
NAME_MIN = 6
# A block phantom adds two layout pixels above and below its minihtml.
BLOCK_PADDING = 4

_phantoms = {}      # terminal view id -> PhantomSet (a dropped set takes its phantoms with it)
_footers = {}       # view id -> (row html, click handler, height, current spacer)
_signatures = {}    # terminal view id -> what the row was last drawn from
_images = {}
_polling = False
# this module as it was loaded: a reload leaves the old one running its timers, and it has to stop
_module = sys.modules.get(__name__)


# -- panels ------------------------------------------------------------------------------------

def create_panel(window, panel_name, like=None):
    """A new panel for a terminal, with a strip for the tabs under it

    The build panel stays a plain one: it is not a terminal to switch to. `like` is the view
    this one replaces (a reset destroys the panel and makes it again), whose place in the row
    and name carry over.
    """
    view = window.create_output_panel(panel_name)
    if panel_name == EXEC_PANEL or not sublime.load_settings("Terminus.sublime-settings").get("panel_tab_strip", True):
        return view

    # the lowest number no other terminal of the window has: closing "Terminal 2" frees the 2
    taken = {v.settings().get(NUMBER_KEY) for _, v in panels(window)}
    number = next(n for n in range(1, len(taken) + 2) if n not in taken)

    settings = view.settings()
    settings.set(ORDER_KEY, time.time())
    settings.set(NUMBER_KEY, number)
    if like:
        old = like.settings()
        for key in (ORDER_KEY, NAME_KEY, NUMBER_KEY):
            if old.get(key) is not None:
                settings.set(key, old.get(key))
    return view


def order_of(window, panel_name):
    """Where a panel comes in the row; a terminal without a tab comes after those with one"""
    view = window.find_output_panel(panel_name)
    order = view.settings().get(ORDER_KEY) if view else None
    return order if order is not None else float("inf")


def panels(window):
    """The terminals of `window` that have a tab, as (panel name, view), in the order opened"""
    found = []
    for panel in window.panels():
        if not panel.startswith("output."):
            continue
        name = panel[len("output."):]
        view = window.find_output_panel(name)
        if not view or not view.settings().get("terminus_view") or not view.settings().get(ORDER_KEY):
            continue
        found.append((view.settings().get(ORDER_KEY) or 0, name, view))
    found.sort(key=lambda entry: entry[0])
    return [(name, view) for _, name, view in found]


def label(view, panel_name):
    """What a tab says: the name it was given, or else "Terminal" and its number"""
    settings = view.settings()
    name = settings.get(NAME_KEY)
    if name:
        return name
    number = settings.get(NUMBER_KEY)
    return "Terminal {}".format(number) if number else panel_name


# -- drawing -----------------------------------------------------------------------------------

def image(variant, name):
    key = (variant, name)
    if key not in _images:
        package = __package__.split(".")[0]
        try:
            data = sublime.load_binary_resource("Packages/{}/images/tabs/{}/{}.png".format(package, variant, name))
            _images[key] = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
        except Exception:
            _images[key] = ""
    return _images[key]


def is_dark(view):
    background = (view.style() or {}).get("background") or "#000000"
    try:
        red, green, blue = (int(background[i:i + 2], 16) for i in (1, 3, 5))
    except ValueError:
        return True
    return 0.299 * red + 0.587 * green + 0.114 * blue < 128


def cut(text, width):
    return text if len(text) <= width else text[:max(1, width - 1)] + "…"


class Metrics:
    """The sizes the row is drawn at, all in pixels, worked out from the font of the editor

    minihtml has no way to push something to the right edge, so the gap before the buttons
    on the right is a spacer of a width worked out here. That needs the width of the text, and
    so a monospaced font: the strip is given the font of the terminal above it.
    """

    def __init__(self, view):
        preferences = sublime.load_settings("Preferences.sublime-settings")
        settings = view.settings()
        editor_font = preferences.get("font_size", 12) or 12
        self.font = max(10, round(editor_font * 0.875))
        view_font = settings.get("font_size") or editor_font
        ratio = (view.em_width() or 0) / view_font if view_font else 0
        # a font that has not been laid out yet has no width: most monospaced fonts are about this
        self.char = self.font * (ratio if 0.3 < ratio < 1 else 0.6)
        self.font_face = settings.get("font_face") or preferences.get("font_face") or None
        self.height = round(self.font * 2.5)
        self.icon = round(self.font * 1.15)
        self.gap = self.char                    # every gap along the row is one space
        self.width = max(0, int(view.viewport_extent()[0] - 2 * view.em_width()))

    def tab(self, name, active):
        # a space, the icon, a space, the name and two spaces; or one and the cross and one
        width = self.icon + (len(name) + 4) * self.char
        if active:
            width += self.icon
        return width

    def button(self):
        return self.icon + 2 * self.gap + 1


def row(view, panel_name, items, metrics):
    """The html of the row drawn in the strip of `panel_name`"""
    m = metrics
    dark = is_dark(view)
    variant = "dark" if dark else "light"
    names = [label(v, name) for name, v in items]

    # the names give way before the buttons do: they are cut, longest first, until the row fits
    fixed = 3 * m.button() + 6
    limit = NAME_MAX
    shown = [cut(name, limit) for name in names]
    while limit > NAME_MIN and fixed + sum(m.tab(n, p == panel_name) for n, (p, _) in zip(shown, items)) > m.width:
        limit -= 1
        shown = [cut(name, limit) for name in names]
    used = fixed + sum(m.tab(n, p == panel_name) for n, (p, _) in zip(shown, items))
    spacer = max(0, int(m.width - used))

    def img(name, cls="icon"):
        return '<img class="{}" src="{}">'.format(cls, image(variant, name))

    # Every gap along the row is a space of the font, and no box has padding at its sides:
    # minihtml paints a box that has some wider than it lays it out. The tab that is showing
    # is two boxes side by side, its name and its cross, and their fills would overlap.
    gap = "&nbsp;"
    parts = []
    for text, (name, _) in zip(shown, items):
        href = html.escape(name, quote=True)
        text = html.escape(text)
        if name == panel_name:
            parts.append(
                '<a class="on name" href="rename:{href}">{gap}{icon}{gap}{text}{gap}</a>'
                '<a class="on cross" href="close:{href}">{cross}{gap}</a>'.format(
                    href=href, text=text, icon=img("prompt-active"), cross=img("close"), gap=gap))
        else:
            parts.append(
                '<a class="tab" href="switch:{href}">{gap}{icon}{gap}{text}{gap}</a>'.format(
                    href=href, text=text, icon=img("prompt"), gap=gap))
    # a space between one tab and the next, outside the fill of the one showing
    parts = [part + gap for part in parts]
    parts.append('<a class="button" href="new">{gap}{}{gap}</a>'.format(img("plus"), gap=gap))
    parts.append('<img style="width:{}px;height:1px">'.format(spacer))
    parts.append('<a class="button first" href="search:{}">{gap}{}{gap}</a>'.format(
        html.escape(panel_name, quote=True), img("search"), gap=gap))
    parts.append('<a class="button" href="clear:{}">{gap}{}{gap}</a>'.format(
        html.escape(panel_name, quote=True), img("trash"), gap=gap))

    line = "color(var(--foreground) alpha(0.14))"
    top = max(0, round((m.height - m.font * 1.35) / 2) - 1)
    css = """
        html, body {{ margin: 0; padding: 0; }}
        body {{ font-size: {font}px; {face} }}
        .row {{ width: {width}px; height: {height}px; border-top: 1px solid {line}; }}
        a {{ text-decoration: none; color: color(var(--foreground) alpha(0.55)); }}
        .tab {{ display: inline-block; padding: {top}px 0 {top}px 0; }}
        .on {{ display: inline-block; background-color: color(var(--foreground) alpha({on})); color: var(--foreground); }}
        .name {{ padding: {top}px 0 {top}px 0; border-radius: 5px 0 0 5px; }}
        .cross {{ padding: {top}px 0 {top}px 0; border-radius: 0 5px 5px 0; }}
        .button {{ display: inline-block; padding: {top}px 0 {top}px 0; }}
        .first {{ border-left: 1px solid {line}; }}
        .icon {{ width: {icon}px; height: {icon}px; }}
    """.format(
        font=m.font, face='font-family: "{}";'.format(m.font_face) if m.font_face else "",
        width=m.width, height=m.height - 1, top=top, icon=m.icon,
        line=line, on=0.22 if dark else 0.17)
    return '<body id="terminus-tabs"><style>{}</style><div class="row">{}</div></body>'.format(css, "".join(parts))


def draw(window, view, panel_name, items):
    metrics = Metrics(view)
    if not metrics.width:
        # not laid out yet: the poll draws it once it has a width
        return
    content = row(view, panel_name, items, metrics)
    phantoms = _phantoms.get(view.id())
    if not phantoms:
        # whatever a copy of this module from before a reload drew is still there
        view.erase_phantoms("terminus_tabs")
        phantoms = _phantoms[view.id()] = sublime.PhantomSet(view, "terminus_tabs")
    old = _footers.get(view.id())
    height = metrics.height + BLOCK_PADDING
    _footers[view.id()] = (content, lambda href: navigate(window, href), height, old[3] if old else 0)
    _signatures[view.id()] = signature(view)
    view.settings().set("terminus_view.tab_strip_height", height)
    place_footer(view, redraw=True)


def footer_band(view):
    """The strip's anchor and occupied vertical interval in document coordinates."""
    phantoms = _phantoms.get(view.id())
    if phantoms and phantoms.phantoms:
        locations = view.query_phantoms([phantoms.phantoms[0].id])
        if locations and locations[0].a >= 0:
            anchor = view.line(locations[0].a).end()
            start = view.text_to_layout(anchor)[1] + view.line_height()
            if anchor < view.size():
                end = view.text_to_layout(anchor + 1)[1]
            else:
                _, _, height, spacer = _footers[view.id()]
                end = start + height + spacer
            return anchor, start, end
    return -1, float("inf"), float("inf")


def without_footer(y, start, end):
    return y - max(0, min(y, end) - start)


def place_footer(view, top=None, redraw=False):
    """Lay out a block under the last visible terminal row, not under the prompt."""
    footer = _footers.get(view.id())
    if not footer:
        return
    content, navigate_link, height, old_spacer = footer
    anchor, start, end = footer_band(view)
    x, scroll_y = view.viewport_position()
    if top is None:
        top = without_footer(scroll_y, start, end)
    target = top + view.viewport_extent()[1] - height
    probe = max(0, target - view.line_height())
    if probe >= start:
        probe += end - start
    point = view.line(view.layout_to_text((0, probe))).end()
    line_y = without_footer(view.text_to_layout(point)[1], start, end)
    spacer = max(0, int(target - line_y - view.line_height()))
    if redraw or point != anchor or spacer != old_spacer:
        # Blank space is layout only: it never becomes selectable terminal text.
        padding = '<div style="height:{}px"></div>'.format(spacer)
        html = content.replace('<div class="row">', padding + '<div class="row">', 1)
        _phantoms[view.id()].update([sublime.Phantom(
            sublime.Region(point), html, sublime.LAYOUT_BLOCK, navigate_link)])
        _footers[view.id()] = (content, navigate_link, height, spacer)
    if view.viewport_position()[1] != top:
        view.set_viewport_position((x, top), False)


def signature(view):
    preferences = sublime.load_settings("Preferences.sublime-settings")
    return (view.viewport_extent()[0], str(view.style()),
            preferences.get("font_size"), preferences.get("font_face"), view.settings().get("font_face"))


def refresh(window):
    """Draws the row again in every strip of `window`, and the count in the status bar"""
    if not window or not window.is_valid():
        return
    items = panels(window)
    for name, view in items:
        draw(window, view, name, items)
    live = {view.id() for _, view in items}
    if not any(panels(other) for other in sublime.windows() if other.id() != window.id()):
        for strip_id in [strip_id for strip_id in _phantoms if strip_id not in live]:
            _phantoms.pop(strip_id, None)
            _footers.pop(strip_id, None)
            _signatures.pop(strip_id, None)

    from .render import refresh_terminus_status
    refresh_terminus_status(window)
    start_polling()


def refresh_later(window, delay=100):
    sublime.set_timeout(lambda: refresh(window), delay)


def start_polling():
    global _polling
    if not _polling:
        _polling = True
        sublime.set_timeout(poll, 500)


def poll():
    """Redraws the strip that is showing when its width, colours or font change

    Nothing tells a plugin that a panel was resized or a colour scheme switched.
    """
    global _polling
    if sys.modules.get(__name__) is not _module:
        return
    visible = False
    for window in sublime.windows():
        active = window.active_panel() or ""
        if not active.startswith("output."):
            continue
        view = window.find_output_panel(active[len("output."):])
        if view and view.settings().get(ORDER_KEY):
            visible = True
            if _signatures.get(view.id()) != signature(view):
                refresh(window)
            else:
                place_footer(view)
    if visible:
        sublime.set_timeout(poll, 100)
    elif any(panels(window) for window in sublime.windows()):
        sublime.set_timeout(poll, 500)
    else:
        _polling = False


# -- clicks ------------------------------------------------------------------------------------

def navigate(window, href):
    action, _, panel_name = href.partition(":")
    panel_name = html.unescape(panel_name)
    view = window.find_output_panel(panel_name) if panel_name else None

    if action == "new":
        window.run_command("terminus_open", {"show_in_panel": True})
    elif action == "switch" and view:
        window.run_command("show_panel", {"panel": "output." + panel_name})
        window.focus_view(view)
        refresh(window)
    elif action == "rename" and view:
        # the palette has to be opened once with nothing typed, or it does not find the command
        window.run_command("show_overlay", {"overlay": "command_palette", "text": ""})
        window.run_command("hide_overlay")
        window.run_command("show_overlay", {
            "overlay": "command_palette", "command": "terminus_rename_tab", "args": {"panel_name": panel_name}})
    elif action == "close" and view:
        view.run_command("terminus_close")
    elif action == "search" and view:
        from . import search
        window.focus_view(view)
        search.ask(window, panel_name)
    elif action == "clear" and view:
        # what is on the screen and above it goes, then the shell is asked to draw its prompt again
        from . import search
        search.clear(view)
        view.run_command("terminus_reset", {"soft": True})
        terminal = Terminal.from_id(view.id())
        if terminal:
            terminal.send_key("l", ctrl=True)
        window.focus_view(view)


class TerminusRenameTabCommand(sublime_plugin.WindowCommand):
    """Gives the tab of a terminal a name; an empty one puts it back to "Terminal" and its number"""

    def run(self, name, panel_name=None):
        view = self.target(panel_name)
        if not view:
            return
        name = (name or "").strip()
        if name:
            view.settings().set(NAME_KEY, name)
        else:
            view.settings().erase(NAME_KEY)
        refresh(self.window)
        self.window.focus_view(view)

    def target(self, panel_name=None):
        window = self.window
        if not panel_name:
            active = window.active_panel() or ""
            panel_name = active[len("output."):] if active.startswith("output.") else None
        names = [name for name, _ in panels(window)]
        if panel_name not in names:
            return None
        return window.find_output_panel(panel_name)

    def is_enabled(self, **kwargs):
        return bool(self.target(kwargs.get("panel_name")))

    def input(self, args):
        if "name" in args:
            return None
        panel_name = args.get("panel_name")
        view = self.target(panel_name)
        if not view:
            return None
        return TerminusTabNameInputHandler(label(view, panel_name or ""))

    def input_description(self):
        return "Terminus"


class TerminusTabNameInputHandler(sublime_plugin.TextInputHandler):
    def __init__(self, initial):
        super().__init__()
        self.initial = initial

    def name(self):
        return "name"

    def initial_text(self):
        return self.initial

    def placeholder(self):
        return "name of the terminal (empty for its number)"


class TerminusTabsListener(sublime_plugin.EventListener):
    def on_activated(self, view):
        if view.settings().get(ORDER_KEY):
            refresh(view.window())
