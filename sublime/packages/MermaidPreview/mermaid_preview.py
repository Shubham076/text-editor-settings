"""
Mermaid diagrams drawn over their own source, the way MarkdownPreviewOverlay
shows Markdown: an eye on the first line of a .mmd file folds the buffer and
draws the diagram below it in a phantom; the toolbar's code icon goes back.

The picture is a PNG from mmdr or mmdc (lib/render.py, the `renderer` setting) in the colour scheme's colours,
sized to fit the view and drawn at twice that for a retina screen. Zooming
renders again at the new size rather than stretching the image.
"""

import base64
import html
import json
import os
import sys
import threading
from collections import OrderedDict

import sublime
import sublime_plugin

prefix = __package__ + "."
for module_name in [m for m in sys.modules if m.startswith(prefix) and m != __name__]:
    del sys.modules[module_name]

from .lib.icons import icon_data_uri
from .lib.render import (
    MAX_SIDE,
    RENDERERS,
    MissingRenderer,
    RenderError,
    is_dark,
    mix,
    renderer,
    theme_variables,
)

SETTINGS_NAME = "MermaidPreview.sublime-settings"
PHANTOM_KEY = "mermaid_preview"
ANNOTATION_KEY = "mermaid_preview.control"
MODE_SETTING = "mermaid_preview.mode"
FULLSCREEN_SETTING = "mermaid_preview.fullscreen"
SOURCE_SETTING = "mermaid_preview.source_view"
SOURCE_TEXT_SETTING = "mermaid_preview.source_text"
ORIGINAL_STATE_SETTING = "mermaid_preview.original_state"
STATUS_KEY = "mermaid_preview"
EXTENSIONS = {".mmd", ".mermaid"}
PREVIEW_MARGIN = 16
ZOOM_STEP = 1.25
MIN_ZOOM, MAX_ZOOM = 0.1, 8.0
RETINA = 2.0

INSTALL = {
    "mmdr": {
        "what": "mmdr, a small native renderer (no browser)",
        "commands": [
            ("Cargo", "cargo install mermaid-rs-renderer"),
            ("Homebrew", "brew tap 1jehuang/mmdr && brew trust 1jehuang/mmdr && brew install mmdr"),
        ],
    },
    "mmdc": {
        "what": "mmdc, the official Mermaid CLI (mermaid.js in headless Chrome)",
        "commands": [
            ("npm", "npm install -g @mermaid-js/mermaid-cli"),
        ],
    },
}


def _settings():
    return sublime.load_settings(SETTINGS_NAME)


def _setting(name, default):
    value = _settings().get(name)
    return default if value is None else value


def is_mermaid_view(view):
    if view is None or not view.is_valid() or view.settings().get("is_widget", False):
        return False
    if view.match_selector(0, "source.mermaid"):
        return True
    name = view.file_name()
    return bool(name) and os.path.splitext(name)[1].lower() in EXTENSIONS


def draw_png(backend, source, config, wanted=0.0):
    """The diagram as (data uri, natural width, natural height, pixels per CSS pixel).

    Drawn at RETINA x max_fit_zoom (more if `wanted` asks), so a fit or a resize up to that
    zoom is only a new CSS size. Runs off the main thread.
    """
    if backend is None:
        raise MissingRenderer()
    if not source.strip():
        raise RenderError("The file is empty: write a diagram, such as  flowchart LR; A --> B")
    width, height = renderer.natural_size(backend, source, config)
    scale = max(RETINA * _setting("max_fit_zoom", 2.0), wanted)
    scale = min(scale, MAX_SIDE / max(1.0, width, height))
    data = renderer.png(backend, source, config, width * scale, height * scale)
    return ("data:image/png;base64," + base64.b64encode(data).decode("ascii"), width, height, scale)


def render_config(view, background=None):
    """The renderer's config: the scheme's colours (on `background`, if given) and the gaps
    between a flowchart's boxes."""
    variables = theme_variables(
        view.style(), _setting("font_family", "Helvetica Neue, Helvetica, Arial, sans-serif"),
        _setting("font_size", 14))
    if background:
        variables["background"] = background
        variables["edgeLabelBackground"] = background
    return {
        "themeVariables": variables,
        # wider than mmdr's 50/50: it routes edges around tight boxes in loops and stacks labels
        "flowchart": {
            "nodeSpacing": _setting("node_spacing", 70),
            "rankSpacing": _setting("rank_spacing", 90),
        },
    }


def _renderer_name():
    name = _setting("renderer", "mmdc")
    return name if name in RENDERERS else "mmdc"


def _mmdr():
    """The chosen renderer (setting `renderer`), or None when it isn't installed."""
    name = _renderer_name()
    if name == "mmdc":
        return RENDERERS["mmdc"].find(_setting("mmdc_path", "") or None, _setting("chrome_path", "") or None)
    return RENDERERS["mmdr"].find(_setting("mmdr_path", "") or None)


# --- view state while previewing --------------------------------------------

_KEPT_SETTINGS = ("gutter", "line_numbers", "highlight_line", "margin", "word_wrap",
                  "draw_indent_guides", "fold_buttons")


def _capture(view):
    return {
        "read_only": view.is_read_only(),
        "settings": {k: view.settings().get(k) for k in _KEPT_SETTINGS},
        "selections": [[s.a, s.b] for s in view.sel()],
        "viewport": list(view.viewport_position()),
        "folds": [[f.a, f.b] for f in view.folded_regions()],
    }


def _restore(view, state):
    state = state if isinstance(state, dict) else {}
    view.set_read_only(False)
    view.unfold(sublime.Region(0, view.size()))
    for a, b in state.get("folds", []):
        view.fold(sublime.Region(a, b))
    for key in _KEPT_SETTINGS:
        value = state.get("settings", {}).get(key)
        if value is None:
            view.settings().erase(key)
        else:
            view.settings().set(key, value)
    view.set_read_only(bool(state.get("read_only", False)))
    selections = [sublime.Region(a, b) for a, b in state.get("selections", [])] or [sublime.Region(0)]
    viewport = tuple(state.get("viewport", (0.0, 0.0)))

    def put_back():
        if view.is_valid():
            view.sel().clear()
            view.sel().add_all(selections)
            view.set_viewport_position(viewport, False)
    sublime.set_timeout(put_back)


# --- one view's preview ------------------------------------------------------

class Preview(object):

    def __init__(self, view, source_view=None, fullscreen=False, source_text=None):
        self.view = view
        # a block of a Markdown file shown full screen: its text, fixed, not the file's
        self.source_text = source_text
        # the view whose text is drawn: itself, or for a full-screen window the file's view
        self.source_view = source_view or view
        self.fullscreen = fullscreen
        self.phantoms = sublime.PhantomSet(view, PHANTOM_KEY)
        self.previewing = False
        self.zoom = None             # None: fit the view
        self.shown_zoom = 1.0        # the zoom of the image on screen
        self.image = None            # (data uri, css width, css height)
        self.error = None
        self.busy = False
        self.sharpening = False
        self.generation = 0
        self.rendered_change = -1
        self.viewport = None
        self.lock = threading.Lock()

    # colours and sizes from the scheme and the view

    def _palette(self):
        style = self.view.style()
        bg = (style.get("background") or "#ffffff")[:7]
        fg = (style.get("foreground") or "#000000")[:7]
        return {
            "bg": bg, "fg": fg,
            "muted": mix(fg, bg, 0.4),
            "subtle": mix(bg, fg, 0.05 if is_dark(bg) else 0.035),
            "border": mix(bg, fg, 0.14),
            "error": (style.get("redish") or "#e06c75")[:7],
            "error_bg": mix(bg, style.get("redish") or "#e06c75", 0.12),
            "font_px": self.view.settings().get("font_size", 14) or 14,
        }

    def _variables(self):
        return render_config(self.view)

    def _available(self):
        """The room for the picture, in CSS pixels: the view less its margins and the toolbar."""
        width, height = self.view.viewport_extent()
        return max(160.0, width - 2 * PREVIEW_MARGIN - 24), max(120.0, height - 3.6 * self._palette()["font_px"] - 24)

    # the edit-mode eye

    def render_button(self):
        self.view.erase_regions(ANNOTATION_KEY)
        if self.previewing or not _setting("show_preview_button", True):
            return
        if not self.view.file_name() or self.view.is_scratch():
            return
        pal = self._palette()
        eye = icon_data_uri("eye", pal["fg"], 36, 0.75)
        content = (
            '<body id="mermaid-preview-control"><style>html, body {{ margin: 0; padding: 0; }}</style>'
            '<a href="mermaid:preview" title="Preview diagram" style="text-decoration: none;">'
            '<img style="width: 1.05rem; height: 1.05rem;" src="{}"></a></body>'
        ).format(eye)
        self.view.add_regions(ANNOTATION_KEY, [sublime.Region(0)], annotations=[content],
                              annotation_color="#00000000", on_navigate=self.on_navigate,
                              flags=sublime.DRAW_NO_FILL | sublime.DRAW_NO_OUTLINE | sublime.NO_UNDO)

    # entering and leaving

    def show(self, keep_saved=False):
        if self.previewing or not is_mermaid_view(self.view):
            return
        mmdr = _mmdr()
        if not mmdr:
            show_missing_popup(self.view)
            return
        if keep_saved and self.view.settings().has(ORIGINAL_STATE_SETTING):
            pass
        else:
            self.view.settings().set(ORIGINAL_STATE_SETTING, _capture(self.view))
        for region in list(self.view.folded_regions()):
            self.view.unfold(region)
        self._fold()
        self.previewing = True
        self.view.settings().set(MODE_SETTING, True)
        self.view.set_status(STATUS_KEY, "Mermaid preview")
        settings = self.view.settings()
        settings.set("highlight_line", False)
        settings.set("line_numbers", False)
        settings.set("gutter", False)
        settings.set("fold_buttons", False)
        settings.set("draw_indent_guides", False)
        settings.set("margin", PREVIEW_MARGIN)
        settings.set("word_wrap", False)
        self.view.set_read_only(True)
        self.view.erase_regions(ANNOTATION_KEY)
        self.image, self.error = None, None
        self.view.set_viewport_position((0.0, 0.0), False)
        self.draw()
        self.request_render()
        self._watch_viewport()

    def hide(self):
        if not self.previewing and not self.view.settings().get(MODE_SETTING, False):
            return
        self.previewing = False
        self.generation += 1
        self.phantoms.update([])
        _restore(self.view, self.view.settings().get(ORIGINAL_STATE_SETTING))
        self.view.settings().erase(MODE_SETTING)
        self.view.settings().erase(ORIGINAL_STATE_SETTING)
        self.view.erase_status(STATUS_KEY)
        self.render_button()

    def toggle(self):
        if self.previewing:
            self.hide()
        else:
            self.show()

    def _source(self):
        if self.source_text is not None:
            return self.source_text
        return self.source_view.substr(sublime.Region(0, self.source_view.size()))

    def _fold(self):
        was = self.view.is_read_only()
        self.view.set_read_only(False)
        for region in list(self.view.folded_regions()):
            self.view.unfold(region)
        if self.view.size():
            self.view.fold(sublime.Region(0, self.view.size()))
        self.view.set_read_only(was)

    def source_changed(self):
        """The buffer changed under the preview (another view of it, a reload): fold and draw again."""
        if not self.previewing or not self.source_view.is_valid() or self.source_text is not None \
                or self.source_view.change_count() == self.rendered_change:
            return
        if not self.fullscreen:
            self._fold()
        self.request_render()

    # full screen: the diagram alone in a window of its own

    def open_fullscreen(self):
        if self.fullscreen or not self.source_view.is_valid():
            return
        current = self.image is not None and not self.busy and self.error is None \
            and self.rendered_change == self.source_view.change_count()
        open_fullscreen(self.source_view, image=self.image if current else None)

    def show_fullscreen(self):
        settings = self.view.settings()
        for key, value in (("gutter", False), ("line_numbers", False), ("highlight_line", False),
                           ("fold_buttons", False), ("draw_indent_guides", False),
                           ("margin", PREVIEW_MARGIN), ("word_wrap", False), ("draw_centered", False),
                           ("scroll_past_end", False), ("caret_style", "solid"),
                           ("draw_white_space", "none"), (MODE_SETTING, True)):
            settings.set(key, value)
        self.view.set_read_only(True)
        self.previewing = True
        self.zoom = None
        if self.image is None and self.error is None:
            self.request_render()
        else:
            self.rendered_change = self.source_view.change_count()
        self.draw()
        self._watch_viewport()

    def close_fullscreen(self):
        if not self.fullscreen:
            return
        window = self.view.window()
        source_view = self.source_view
        self.dispose(restore=False)
        _previews.pop(self.view.id(), None)
        if window is not None:
            window.run_command("close_window")
        if source_view.is_valid() and source_view.window():
            source_view.window().focus_view(source_view)

    # zoom

    def set_zoom(self, how):
        if not self.previewing or self.source_text is not None:
            return
        current = self.zoom if self.zoom is not None else self.shown_zoom
        if self.image:
            current = self._shown(self.image[1:3])
        if how == "in":
            self.zoom = min(MAX_ZOOM, current * ZOOM_STEP)
        elif how == "out":
            self.zoom = max(MIN_ZOOM, current / ZOOM_STEP)
        elif how == "actual":
            self.zoom = 1.0
        else:
            self.zoom = None
        self.draw()

    def _watch_viewport(self):
        """Fit again when the view is resized; Sublime has no resize event, so look now and then."""
        if not self.previewing or not self.view.is_valid():
            return
        extent = self.view.viewport_extent()
        if self.viewport is not None and self.zoom is None and \
                (abs(extent[0] - self.viewport[0]) > 2 or abs(extent[1] - self.viewport[1]) > 2):
            self.draw()
        self.viewport = extent
        sublime.set_timeout(self._watch_viewport, 120)

    # rendering

    # rendering: one PNG at a resolution good for any fit up to max_fit_zoom on a retina
    # screen; fitting, resizing and full screen only change its CSS size (no new render)

    def _fit(self, natural):
        room_w, room_h = self._available()
        shown = min(room_w / max(1.0, natural[0]), room_h / max(1.0, natural[1]), _setting("max_fit_zoom", 2.0))
        return max(MIN_ZOOM, shown)

    def _shown(self, natural):
        return self.zoom if self.zoom is not None else self._fit(natural)

    def request_render(self, scale=None):
        with self.lock:
            self.generation += 1
            generation = self.generation
        source = self._source()
        change = self.source_view.change_count()
        variables = self._variables()
        mmdr = _mmdr()
        self.busy = True
        sublime.set_timeout(lambda: self.busy and generation == self.generation and self.draw(), 150)
        wanted = max(scale or 0.0, RETINA * (self.zoom or 0.0))

        def work():
            image, error = None, None
            try:
                image = draw_png(mmdr, source, variables, wanted)
            except MissingRenderer:
                sublime.set_timeout(lambda: (self.hide(), show_missing_popup(self.source_view)))
                return
            except RenderError as e:
                error = str(e)
            except Exception as e:  # the renderer's output was not what we expect
                error = "Could not render: {!r}".format(e)

            def apply():
                if generation != self.generation or not self.previewing or not self.view.is_valid():
                    return
                self.busy = False
                self.error = error
                if image is not None:
                    self.image = image
                self.rendered_change = change
                self.draw()
            sublime.set_timeout(apply)

        threading.Thread(target=work, daemon=True).start()

    def _button(self, href, title, pal, icon=None, label=None, color=None, active=False):
        """A toolbar button: an icon level with the text beside it, an optional label."""
        tint = color or (pal["fg"] if active else pal["muted"])
        parts = []
        if icon:
            # drawn smaller and low in its square, so its foot is the text's baseline
            parts.append('<img style="width: 1.05em; height: 1.05em;" src="{}">'.format(
                icon_data_uri(icon, tint, 40, 1.0, 0.8, 2.6)))
        if label:
            parts.append(label)
        return ('<a href="{}" title="{}" style="color: {}; text-decoration: none;">{}</a>').format(
            href, title, tint, "&nbsp;".join(parts))

    def draw(self):
        if not self.previewing or not self.view.is_valid():
            return
        pal = self._palette()
        if self.image:
            self.shown_zoom = self._shown(self.image[1:3])
        percent = int(round((self.zoom if self.zoom is not None else self.shown_zoom) * 100))
        gap = "&nbsp;&nbsp;&nbsp;"
        sep = '{0}<span style="color: {1};">│</span>{0}'.format("&nbsp;&nbsp;&nbsp;", pal["border"])

        if self.fullscreen:
            lead = self._button("mermaid:back", "Back to the file  (Esc)", pal, "back", "Back")
        else:
            lead = self._button("mermaid:edit", "Edit source  (Esc)", pal, "code", "Edit")
        zoom = gap.join([
            self._button("mermaid:zoom-out", "Zoom out  (-)", pal, "minus"),
            '<span style="color: {};">{}%</span>'.format(pal["fg"], percent),
            self._button("mermaid:zoom-in", "Zoom in  (+)", pal, "plus"),
            self._button("mermaid:fit", "Fit to view  (0)", pal, label="Fit", active=self.zoom is None),
        ])
        export = gap.join(([] if self.source_text is not None else [
            self._button("mermaid:export-png", "Save as PNG next to the file", pal, "download", "PNG")]) + [
            self._button("mermaid:copy-svg", "Copy as SVG", pal, "copy", "SVG"),
        ])
        # a Markdown block full screen is only the picture, fitted, and the way back
        left = lead if self.source_text is not None else lead + sep + zoom + sep + export
        if self.busy:
            left += '{}<span style="color: {};">Rendering…</span>'.format(sep, pal["muted"])
        right = ""
        if not self.fullscreen:
            right = self._button("mermaid:fullscreen", "Full screen", pal, "fullscreen",
                                 color=(self.view.style().get("purplish") or pal["fg"])[:7])

        # two cells: the controls, and full screen at the far right
        # rem is the view's font size; leave slack, or the right cell wraps under the left
        font_px = pal["font_px"]
        inner = max(200.0, self._available()[0] + 24 - 2 - 2 * 0.7 * font_px - 28)
        right_w = 2.0 * font_px
        toolbar = (
            '<div style="background-color: {subtle}; border: 1px solid {border}; border-radius: 6px; '
            'padding: 0.4rem 0.7rem; margin: 0.4rem 0 0.8rem 0; font-size: 0.85rem; font-family: system;">'
            '<span style="display: inline-block; width: {lw:.0f}px;">{left}</span>'
            '<span style="display: inline-block; width: {rw:.0f}px; text-align: right;">{right}</span>'
            '</div>'
        ).format(lw=inner - right_w, rw=right_w, left=left, right=right, **pal)

        body = ""
        if self.error:
            body += (
                '<div style="background-color: {}; border: 1px solid {}; border-radius: 6px; '
                'padding: 0.5rem 0.8rem; margin-bottom: 0.6rem; color: {}; text-align: left; font-family: system;">'
                '<b>Diagram error</b><br>{}</div>'
            ).format(pal["error_bg"], pal["error"], pal["fg"],
                     html.escape(self.error).replace("\n", "<br>"))
        css_w = 0
        if self.image:
            uri, nat_w, nat_h, raster = self.image
            shown = self._shown((nat_w, nat_h))
            css_w, css_h = nat_w * shown, nat_h * shown
            body += '<img style="width: {:.0f}px; height: {:.0f}px;" src="{}">'.format(css_w, css_h, uri)
            # zoomed past what the PNG holds: draw it again, sharper (this one stays meanwhile)
            if shown * RETINA > raster * 1.05 and raster < MAX_SIDE / max(nat_w, nat_h) * 0.99 \
                    and not self.busy and not self.sharpening:
                # one render however many zoom steps come before it starts
                self.sharpening = True

                def sharpen():
                    self.sharpening = False
                    if self.previewing and self.view.is_valid() and self.image:
                        self.request_render(self._shown(self.image[1:3]) * RETINA)
                sublime.set_timeout(sharpen, 80)
        elif not self.error:
            body += '<div style="color: {}; padding: 1rem 0;">Rendering…</div>'.format(pal["muted"])

        # as wide as the view (or the picture, when zoomed past it), the picture centred in it
        page = max(self._available()[0] + 24, css_w)
        content = (
            '<body id="mermaid-preview"><style>html, body {{ margin: 0; padding: 0; }}</style>'
            '{}<div style="width: {:.0f}px; text-align: center;">{}</div></body>'
        ).format(toolbar, page, body)
        self.phantoms.update([sublime.Phantom(sublime.Region(self.view.size()), content,
                                              sublime.LAYOUT_BLOCK, self.on_navigate)])

    # actions

    def on_navigate(self, href):
        if href == "mermaid:preview":
            self.show()
        elif href == "mermaid:edit":
            self.hide()
        elif href == "mermaid:zoom-in":
            self.set_zoom("in")
        elif href == "mermaid:zoom-out":
            self.set_zoom("out")
        elif href == "mermaid:fit":
            self.set_zoom("fit")
        elif href == "mermaid:export-png":
            self.export_png()
        elif href == "mermaid:copy-svg":
            self.copy_svg()
        elif href == "mermaid:fullscreen":
            self.open_fullscreen()
        elif href == "mermaid:back":
            self.close_fullscreen()

    def export_png(self):
        name = self.source_view.file_name()
        mmdr = _mmdr()
        if not name or not mmdr:
            return
        source = self._source()
        variables = self._variables()
        out = os.path.splitext(name)[0] + ".png"
        scale = _setting("export_scale", 2.0)

        def work():
            try:
                width, height = renderer.natural_size(mmdr, source, variables)
                data = renderer.png(mmdr, source, variables, width * scale, height * scale)
                with open(out, "wb") as f:
                    f.write(data)
                sublime.set_timeout(lambda: sublime.status_message("Mermaid: saved " + out))
            except Exception as e:
                sublime.set_timeout(lambda: sublime.status_message("Mermaid: could not save PNG: {}".format(e)))
        threading.Thread(target=work, daemon=True).start()

    def copy_svg(self):
        mmdr = _mmdr()
        if not mmdr:
            return
        source = self._source()
        variables = self._variables()

        def work():
            try:
                svg = renderer.svg(mmdr, source, variables).decode("utf-8")
                sublime.set_timeout(lambda: (sublime.set_clipboard(svg),
                                             sublime.status_message("Mermaid: copied the diagram as SVG")))
            except Exception as e:
                sublime.set_timeout(lambda: sublime.status_message("Mermaid: could not copy SVG: {}".format(e)))
        threading.Thread(target=work, daemon=True).start()

    def dispose(self, restore=True):
        if restore and self.previewing and self.view.is_valid():
            self.hide()
        self.previewing = False
        self.generation += 1
        if self.view.is_valid():
            self.view.erase_regions(ANNOTATION_KEY)
        self.phantoms.update([])


# --- mmdr is missing ---------------------------------------------------------

def show_missing_popup(view):
    if view is None or not view.is_valid():
        return
    style = view.style()
    bg = (style.get("background") or "#ffffff")[:7]
    fg = (style.get("foreground") or "#000000")[:7]
    muted = mix(fg, bg, 0.4)
    code_bg = mix(bg, fg, 0.07)
    link = (style.get("bluish") or fg)[:7]
    name = _renderer_name()
    commands = INSTALL[name]["commands"]
    rows = "".join(
        '<div style="margin-top: 0.5rem;"><span style="color: {muted};">{label}</span>&nbsp;&nbsp;'
        '<a href="copy:{i}" style="color: {link}; text-decoration: none;">copy</a><br>'
        '<div style="background-color: {code_bg}; padding: 0.3rem 0.5rem; border-radius: 4px; '
        'font-family: monospace; margin-top: 0.2rem;">{cmd}</div></div>'.format(
            muted=muted, label=label, i=i, link=link, code_bg=code_bg, cmd=html.escape(cmd))
        for i, (label, cmd) in enumerate(commands))
    content = (
        '<body id="mermaid-missing" style="padding: 0.6rem 0.8rem; color: {fg}; font-family: system;">'
        '<b>{name} isn\'t installed</b><br>'
        '<span style="color: {muted};">The <i>renderer</i> setting asks for {what}. Install it, '
        'then click the eye again.</span>'
        '{rows}'
        '<div style="margin-top: 0.7rem;"><span style="color: {muted};">Installed somewhere else, '
        'or want the other renderer? </span>'
        '<a href="settings" style="color: {link}; text-decoration: none;">Settings</a></div>'
        '</body>'
    ).format(fg=fg, muted=muted, rows=rows, link=link, name=name, what=INSTALL[name]["what"])

    def navigate(href):
        if href.startswith("copy:"):
            sublime.set_clipboard(commands[int(href[5:])][1])
            sublime.status_message("Mermaid: install command copied")
        elif href == "settings" and view.window():
            view.window().run_command("edit_settings", {
                "base_file": "${packages}/MermaidPreview/MermaidPreview.sublime-settings",
                "default": "{\n\t$0\n}\n"})
        view.hide_popup()

    view.show_popup(content, sublime.HIDE_ON_MOUSE_MOVE_AWAY, location=0,
                    max_width=640, max_height=480, on_navigate=navigate)


# --- registry and commands ---------------------------------------------------

_previews = {}


def preview_for(view):
    preview = _previews.get(view.id())
    if preview is None:
        preview = _previews[view.id()] = Preview(view)
    return preview


def open_fullscreen(source_view, source_text=None, title=None, image=None):
    """The diagram alone in a full-screen window of its own; Back (or Escape) closes it.
    `source_text` is a fixed diagram (a Markdown block); without it, the file in `source_view`."""
    if source_view is None or not source_view.is_valid():
        return
    backend = _mmdr()
    if not backend:
        show_missing_popup(source_view)
        return
    if image is not None:
        _open_fullscreen_window(source_view, source_text, title, image, None)
        return
    if source_view.id() in _opening:
        return
    # draw the picture first, so the window opens with it: no empty window, no "Rendering…",
    # and no second render once the window has grown (fitting is only a new CSS size)
    source = source_text if source_text is not None else \
        source_view.substr(sublime.Region(0, source_view.size()))
    config = render_config(source_view)
    _opening.add(source_view.id())
    sublime.status_message("Mermaid: opening full screen…")

    def work():
        try:
            image, error = draw_png(backend, source, config), None
        except (RenderError, MissingRenderer) as e:
            image, error = None, str(e) or "the renderer is missing"
        except Exception as e:
            image, error = None, "Could not render: {!r}".format(e)

        def opened():
            _opening.discard(source_view.id())
            if source_view.is_valid():
                _open_fullscreen_window(source_view, source_text, title, image, error)
        sublime.set_timeout(opened)

    threading.Thread(target=work, daemon=True).start()


_opening = set()


def _open_fullscreen_window(source_view, source_text, title, image, error):
    sublime.run_command("new_window")
    window = sublime.active_window()
    window.set_sidebar_visible(False)
    window.set_tabs_visible(False)
    window.set_minimap_visible(False)
    window.set_status_bar_visible(False)
    window.set_menu_visible(False)
    view = window.new_file()
    view.set_scratch(True)
    view.set_name(title or os.path.basename(source_view.file_name() or "diagram"))
    if source_view.settings().get("color_scheme"):
        view.settings().set("color_scheme", source_view.settings().get("color_scheme"))
    view.settings().set(FULLSCREEN_SETTING, True)
    view.settings().set(SOURCE_SETTING, source_view.id())
    if source_text is not None:
        view.settings().set(SOURCE_TEXT_SETTING, source_text)
    preview = Preview(view, source_view=source_view, fullscreen=True, source_text=source_text)
    preview.image, preview.error = image, error
    _previews[view.id()] = preview
    preview.show_fullscreen()
    window.run_command("toggle_full_screen")


# --- for other packages: MarkdownPreviewOverlay draws ```mermaid blocks with these ---

_blocks = OrderedDict()   # (renderer, source, config, width) -> result
_pending = set()


def availability():
    """(True, None) when diagrams can be drawn, else (False, the renderer that is missing)."""
    if _mmdr() is None:
        return False, _renderer_name()
    return True, None


def render_block(view, source, max_width, background=None, on_done=None):
    """A Markdown block's diagram, at most `max_width` CSS pixels wide (never enlarged).

    Returns at once what is known: {"uri", "width", "height"}, {"error"}, or {"missing"}
    when the renderer isn't installed. None means it is being drawn: `on_done` is called on
    the main thread when it is, and the next call returns it.
    """
    backend = _mmdr()
    if backend is None:
        return {"missing": _renderer_name()}
    config = render_config(view, background)
    full_config = render_config(view)
    key = (backend.name, backend.path, source, json.dumps(config, sort_keys=True), int(max_width))
    if key in _blocks:
        _blocks.move_to_end(key)
        return _blocks[key]
    if key in _pending:
        return None
    _pending.add(key)

    def work():
        try:
            width, height = renderer.natural_size(backend, source, config)
            zoom = min(1.0, max_width / max(1.0, width))
            css_w, css_h = width * zoom, height * zoom
            scale = min(RETINA, MAX_SIDE / max(1.0, css_w, css_h))
            data = renderer.png(backend, source, config, css_w * scale, css_h * scale)
            result = {"uri": "data:image/png;base64," + base64.b64encode(data).decode("ascii"),
                      "width": css_w, "height": css_h}

        except MissingRenderer:
            result = {"missing": _renderer_name()}
        except RenderError as e:
            result = {"error": str(e)}
        except Exception as e:
            result = {"error": "Could not render: {!r}".format(e)}

        def land():
            _blocks[key] = result
            while len(_blocks) > 48:
                _blocks.popitem(last=False)
            _pending.discard(key)
            if on_done is not None:
                on_done()
        sublime.set_timeout(land)

        # then its full-screen picture, on the page's colours, so full screen opens at once
        if "uri" in result:
            try:
                draw_png(backend, source, full_config)
            except Exception:
                pass

    threading.Thread(target=work, daemon=True).start()
    return None


def fullscreen_icon_uri(color, size=32):
    return icon_data_uri("fullscreen", color, size, 1.0, 0.8, 2.6)


def _reattach_fullscreen(view):
    """A full-screen window outlives a reload of this package: pick it up again, or close it."""
    if view.id() in _previews:
        return
    source_id = view.settings().get(SOURCE_SETTING)
    source = next((v for w in sublime.windows() for v in w.views() if v.id() == source_id), None)
    if source is None:
        window = view.window()
        if window is not None:
            window.run_command("close_window")
        return
    preview = _previews[view.id()] = Preview(view, source_view=source, fullscreen=True,
                                             source_text=view.settings().get(SOURCE_TEXT_SETTING))
    preview.show_fullscreen()


def _sync(view):
    if not view.is_valid() or view.is_loading():
        return
    if view.settings().get(FULLSCREEN_SETTING, False):
        _reattach_fullscreen(view)
        return
    if not is_mermaid_view(view):
        preview = _previews.pop(view.id(), None)
        if preview:
            preview.dispose()
        return
    preview = preview_for(view)
    if view.settings().get(MODE_SETTING, False):
        if not preview.previewing:
            preview.show(keep_saved=True)
    elif not preview.previewing:
        preview.render_button()


class MermaidPreviewToggleCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        preview_for(self.view).toggle()

    def is_enabled(self):
        return is_mermaid_view(self.view)


class MermaidPreviewZoomCommand(sublime_plugin.TextCommand):
    def run(self, edit, how="in"):
        preview_for(self.view).set_zoom(how)

    def is_enabled(self):
        return bool(self.view.settings().get(MODE_SETTING, False))


class MermaidPreviewBackCommand(sublime_plugin.TextCommand):
    """Leave the full-screen window, or the preview of a file."""
    def run(self, edit):
        preview = _previews.get(self.view.id())
        if preview is None:
            return
        if preview.fullscreen:
            preview.close_fullscreen()
        else:
            preview.hide()

    def is_enabled(self):
        return bool(self.view.settings().get(MODE_SETTING, False))


class MermaidPreviewFullscreenCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        preview = preview_for(self.view)
        if not _mmdr():
            show_missing_popup(self.view)
            return
        preview.open_fullscreen()

    def is_enabled(self):
        return is_mermaid_view(self.view)


class MermaidPreviewExportPngCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        if not _mmdr():
            show_missing_popup(self.view)
            return
        preview_for(self.view).export_png()

    def is_enabled(self):
        return is_mermaid_view(self.view) and bool(self.view.file_name())


class MermaidPreviewCopySvgCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        if not _mmdr():
            show_missing_popup(self.view)
            return
        preview_for(self.view).copy_svg()

    def is_enabled(self):
        return is_mermaid_view(self.view)


class MermaidPreviewNoopCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        pass


class MermaidPreviewListener(sublime_plugin.EventListener):

    def on_load_async(self, view):
        _sync(view)

    def on_activated_async(self, view):
        _sync(view)
        preview = _previews.get(view.id())
        if preview and preview.previewing:
            preview.source_changed()

    def on_post_save_async(self, view):
        _sync(view)

    def on_modified_async(self, view):
        for other in list(_previews.values()):
            if other.fullscreen and other.source_text is None and other.source_view.id() == view.id():
                sublime.set_timeout(other.source_changed, 250)
        preview = _previews.get(view.id())
        if preview is None:
            return
        if preview.previewing:
            sublime.set_timeout(preview.source_changed, 250)
        else:
            sublime.set_timeout(preview.render_button, 100)

    def on_reload_async(self, view):
        preview = _previews.get(view.id())
        if preview and preview.previewing:
            sublime.set_timeout(preview.source_changed, 100)

    def on_text_command(self, view, command_name, args):
        if not view.settings().get(MODE_SETTING, False):
            return None
        args = args or {}
        if command_name == "move":
            by, forward = args.get("by"), args.get("forward", True)
            if by == "lines":
                return ("scroll_lines", {"amount": -3.0 if forward else 3.0})
            if by == "pages":
                lines = max(1.0, view.viewport_extent()[1] / max(1.0, view.line_height()) - 2.0)
                return ("scroll_lines", {"amount": -lines if forward else lines})
            if by in ("characters", "words", "word_ends", "subwords", "subword_ends"):
                return ("mermaid_preview_noop", {})
        return None

    def on_close(self, view):
        preview = _previews.pop(view.id(), None)
        if preview:
            preview.dispose(restore=False)
        # a file closed under its full-screen window takes the window with it
        for other in list(_previews.values()):
            if other.fullscreen and other.source_view.id() == view.id():
                sublime.set_timeout(other.close_fullscreen)


def _settings_changed():
    for preview in list(_previews.values()):
        if preview.previewing and preview.view.is_valid():
            preview.request_render()
        elif preview.view.is_valid():
            preview.render_button()


def plugin_loaded():
    _settings().add_on_change(SETTINGS_NAME, _settings_changed)
    for window in sublime.windows():
        for view in window.views():
            _sync(view)


def plugin_unloaded():
    _settings().clear_on_change(SETTINGS_NAME)
    for preview in list(_previews.values()):
        preview.dispose(restore=False)
    _previews.clear()
