"""
Render Markdown as an editor-native overlay with mdpopups.
"""

import html
import os
import sys
import threading
import urllib.parse
import webbrowser

import mdpopups
import sublime
import sublime_plugin

prefix = __package__ + "."
for module_name in [
    m for m in sys.modules
    if m.startswith(prefix) and m != __name__
]:
    del sys.modules[module_name]

from .overlay.styles import (
    OVERLAY_CSS,
    ANNOTATION_HTML,
    ANNOTATION_RESERVED_WIDTH,
)
from .overlay.icons import checkbox_data_uri, icon_data_uri
from .overlay.github import (
    MARKDOWN_EXTENSIONS_FRONTMATTER,
    code_box_html,
    frontmatter_html,
    inline_code_style,
    normalize_list_indents,
    page_style,
    split_blockquotes,
    palette,
    style_html,
)
from .overlay.md_render import (
    add_code_copy_links,
    style_inline_code,
    estimate_markdown_scroll_ratio,
    render_markdown_tables_as_html,
    resolve_markdown_image_paths,
)


PHANTOM_KEY = "markdown_preview_overlay"
ANNOTATION_KEY = "markdown_preview_overlay.control"
MODE_SETTING = "markdown_preview_overlay.preview_mode"
ORIGINAL_STATE_SETTING = "markdown_preview_overlay.original_state"
STATUS_KEY = "markdown_preview_overlay"
SETTINGS_NAME = "MarkdownPreviewOverlay.sublime-settings"
SETTINGS_KEY = "markdown_preview_overlay.settings"
PREVIEW_MARGIN = 16


def _debug_log(msg):
    """Output a diagnostic message to the Sublime Text console when verbose_logging setting is enabled."""
    try:
        if sublime.load_settings(SETTINGS_NAME).get("verbose_logging", False):
            print(f"MarkdownPreviewOverlay:: {msg}")
    except Exception:
        pass


def _get_keyboard_scroll_lines():
    """Return the configured number of lines to scroll per arrow key press in preview mode."""
    try:
        settings = sublime.load_settings(SETTINGS_NAME)
        value = settings.get("keyboard_scroll_lines", 3.0)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return float(value)
    except Exception:
        pass
    return 3.0

MARKDOWN_EXTENSIONS = {".md", ".markdown", ".mdown", ".mkd"}
SUPPORTED_EXTENSIONS = MARKDOWN_EXTENSIONS | {".txt", ".text"}
MAX_PREVIEW_BUFFER_SIZE = 1_000_000


def _is_previewable(view):
    """Return whether a view can be previewed as an overlay via commands."""

    if (
        view is None
        or not view.is_valid()
        or view.settings().get("is_widget", False)
    ):
        return False

    return True


def _is_supported_buffer(view):
    """Return whether a view's buffer type can be rendered as Markdown (Markdown or Plain Text)."""

    if not _is_previewable(view):
        return False

    if _is_markdown_view(view):
        return True

    if view.match_selector(0, "text.plain"):
        return True

    file_name = view.file_name()
    if file_name and os.path.splitext(file_name)[1].lower() in SUPPORTED_EXTENSIONS:
        return True

    if not file_name and (view.match_selector(0, "text.plain") or not view.match_selector(0, "source")):
        return True

    return False


def _is_markdown_view(view):
    """Return whether a view contains Markdown and can be rendered as an overlay."""

    if (
        view is None
        or not view.is_valid()
        or view.settings().get("is_widget", False)
    ):
        return False

    if view.match_selector(0, "text.html.markdown"):
        return True

    file_name = view.file_name()
    if file_name and os.path.splitext(file_name)[1].lower() in MARKDOWN_EXTENSIONS:
        return True

    return False


def _can_show_preview_button(view):
    """Return whether a Markdown view should receive an edit-mode preview button.

    Keeps transient views such as TermMate chat panes or unsaved scratch buffers
    clean. A buffer must be associated with a real file on disk and not be a
    scratch buffer before this package exposes the inline preview button.
    """
    if not _is_markdown_view(view):
        return False

    file_name = view.file_name()
    if not file_name or view.is_scratch():
        return False

    return True


def _copy_regions(regions):
    return [sublime.Region(region.a, region.b) for region in regions]


def _capture_view_state(view):
    """Capture the current viewport, selections, folds, and layout settings of a view."""
    return {
        "read_only": view.is_read_only(),
        "gutter": view.settings().get("gutter"),
        "line_numbers": view.settings().get("line_numbers"),
        "highlight_line": view.settings().get("highlight_line"),
        "margin": view.settings().get("margin"),
        "selections": [[s.a, s.b] for s in view.sel()],
        "viewport": list(view.viewport_position()),
        "folds": [[f.a, f.b] for f in view.folded_regions()],
    }


def _restore_view_state(view, saved_state):
    """Restore a view's presentation, selections, viewport, and folds from saved state."""
    if not isinstance(saved_state, dict):
        saved_state = {}

    orig_read_only = saved_state.get("read_only", False)
    orig_gutter = saved_state.get("gutter", True)
    orig_line_numbers = saved_state.get("line_numbers", True)
    orig_highlight_line = saved_state.get("highlight_line")
    orig_margin = saved_state.get("margin")
    orig_selections = [
        sublime.Region(r[0], r[1])
        for r in saved_state.get("selections", [])
        if isinstance(r, (list, tuple)) and len(r) == 2
    ]
    orig_viewport = tuple(saved_state.get("viewport", [0.0, 0.0]))
    orig_folds = [
        sublime.Region(r[0], r[1])
        for r in saved_state.get("folds", [])
        if isinstance(r, (list, tuple)) and len(r) == 2
    ]

    # Temporarily make the view writable so restoration works for editable views
    view.set_read_only(False)
    view.unfold(sublime.Region(0, view.size()))

    for region in orig_folds:
        view.fold(region)

    if orig_gutter is not None:
        view.settings().set("gutter", orig_gutter)
    else:
        view.settings().erase("gutter")

    if orig_line_numbers is not None:
        view.settings().set("line_numbers", orig_line_numbers)
    else:
        view.settings().erase("line_numbers")

    if orig_highlight_line is not None:
        view.settings().set("highlight_line", orig_highlight_line)
    else:
        view.settings().erase("highlight_line")

    if orig_margin is not None:
        view.settings().set("margin", orig_margin)
    else:
        view.settings().erase("margin")

    view.set_read_only(bool(orig_read_only))

    selections = (
        _copy_regions(orig_selections)
        if orig_selections
        else [sublime.Region(0, 0)]
    )
    viewport = (
        orig_viewport
        if len(orig_viewport) == 2
        else (0.0, 0.0)
    )

    def restore_position():
        if not view.is_valid():
            return
        view.sel().clear()
        for selection in selections:
            view.sel().add(selection)
        view.set_viewport_position(viewport, False)

    sublime.set_timeout(restore_position)


class PreviewState(object):
    """Own the preview and restoration data for a single View."""

    def __init__(self, view):
        self.view = view
        self.phantom_set = mdpopups.PhantomSet(view, PHANTOM_KEY)
        self.previewing = False
        self.fold_region = None
        self.original_folds = []
        self.original_selections = []
        self.original_viewport = (0.0, 0.0)
        self.original_read_only = False
        self.original_gutter = True
        self.original_line_numbers = True
        self.original_highlight_line = None
        self.original_margin = None
        self.rendered_change_count = view.change_count()
        self.rendered_mtime = self._get_file_mtime()
        self.refresh_generation = 0
        self.control_generation = 0
        self.edit_control_mode = None
        self.code_blocks = []
        self.copied_block = None
        self.copy_generation = 0
        self.diagrams = {}          # block number -> its ```mermaid source
        self.diagram_generation = 0
        self.refresh_lock = threading.Lock()

    def _get_file_mtime(self):
        """Return the modification time of the underlying file, or None."""
        file_name = self.view.file_name()
        if file_name:
            try:
                return os.path.getmtime(file_name)
            except OSError:
                pass
        return None

    def _load_original_state(self, state):
        """Load original presentation and layout attributes into instance state."""
        if not isinstance(state, dict):
            state = {}
        self.original_read_only = state.get("read_only", False)
        self.original_gutter = (
            state.get("gutter") if state.get("gutter") is not None else True
        )
        self.original_line_numbers = (
            state.get("line_numbers")
            if state.get("line_numbers") is not None
            else True
        )
        self.original_highlight_line = state.get("highlight_line")
        self.original_margin = state.get("margin")
        self.original_selections = [
            sublime.Region(r[0], r[1])
            for r in state.get("selections", [])
            if isinstance(r, (list, tuple)) and len(r) == 2
        ]
        self.original_viewport = tuple(state.get("viewport", [0.0, 0.0]))
        self.original_folds = [
            sublime.Region(r[0], r[1])
            for r in state.get("folds", [])
            if isinstance(r, (list, tuple)) and len(r) == 2
        ]

    def _dump_original_state(self):
        """Serialize current in-memory restoration data to a dictionary."""
        return {
            "read_only": self.original_read_only,
            "gutter": self.original_gutter,
            "line_numbers": self.original_line_numbers,
            "highlight_line": self.original_highlight_line,
            "margin": self.original_margin,
            "selections": [[s.a, s.b] for s in self.original_selections],
            "viewport": list(self.original_viewport),
            "folds": [[f.a, f.b] for f in self.original_folds],
        }

    def _should_hide_line_numbers(self):
        try:
            settings = sublime.load_settings(SETTINGS_NAME)
            value = settings.get("hide_line_numbers")
            if value is None:
                return True
            return bool(value)
        except Exception:
            return True

    def _should_show_button(self):
        if not _can_show_preview_button(self.view):
            return False
        try:
            settings = sublime.load_settings(SETTINGS_NAME)
            value = settings.get("show_preview_button")
            if value is None:
                value = settings.get("show_button", True)
            return bool(value)
        except Exception:
            return True

    def _should_show_status_indicator(self):
        try:
            settings = sublime.load_settings(SETTINGS_NAME)
            value = settings.get("show_status_indicator")
            if value is None:
                value = settings.get("show_status", True)
            return bool(value)
        except Exception:
            return True

    def _should_resolve_image_paths(self):
        try:
            settings = sublime.load_settings(SETTINGS_NAME)
            return bool(settings.get("resolve_image_paths", True))
        except Exception:
            return True

    def _should_sync_preview_position(self):
        try:
            settings = sublime.load_settings(SETTINGS_NAME)
            return bool(settings.get("sync_preview_position", True))
        except Exception:
            return True

    def _get_source_position_ratio(self):
        """Calculate the normalized scroll ratio (0.0 - 1.0) of the source view's top visible line."""
        try:
            top_row = self.view.rowcol(self.view.visible_region().begin())[0]
            if top_row <= 0:
                return 0.0
            text = self.view.substr(sublime.Region(0, self.view.size()))
            wrap_w = self._get_table_max_width()
            return estimate_markdown_scroll_ratio(text, top_row, wrap_width=wrap_w)
        except Exception:
            return 0.0

    def _apply_preview_position(self, ratio):
        """Scroll the preview overlay so the source view's top content appears at the top of the screen."""
        def apply_scroll():
            if not self.view.is_valid() or not self.previewing:
                return
            if ratio <= 0.0:
                self.view.set_viewport_position((0.0, 0.0), False)
                return
            _, layout_h = self.view.layout_extent()
            if layout_h <= 0:
                return
            toolbar_offset = 42.0
            target_y = toolbar_offset + ratio * max(0.0, layout_h - toolbar_offset)
            self.view.set_viewport_position((0.0, target_y), False)

        sublime.set_timeout(apply_scroll)

    def _get_table_max_width(self):
        try:
            settings = sublime.load_settings(SETTINGS_NAME)
            value = settings.get("table_max_width")
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                return value

            wrap_width = self.view.settings().get("wrap_width", 0)
            if (isinstance(wrap_width, int)
                    and not isinstance(wrap_width, bool)
                    and wrap_width > 0):
                return max(20, wrap_width - 8)

            viewport_width, _ = self.view.viewport_extent()
            character_width = self.view.em_width()
            if viewport_width > 0 and character_width > 0:
                return max(
                    20,
                    int(viewport_width / character_width) - 8,
                )
        except Exception:
            pass
        return 100

    def _get_image_max_width(self):
        """Calculate maximum display width for images, bounded by viewport width and settings."""
        try:
            viewport_width, _ = self.view.viewport_extent()
            available = (
                max(100, min(int(viewport_width * 0.96), int(viewport_width - 36)))
                if viewport_width > 0
                else None
            )

            settings = sublime.load_settings(SETTINGS_NAME)
            configured = settings.get("image_max_width")
            if isinstance(configured, int) and not isinstance(configured, bool) and configured > 0:
                return min(configured, available) if available else configured

            return available
        except Exception:
            pass
        return None

    def _render_button(self):
        """Render the edit-mode button as an annotation or compact inline icon."""
        if not self.view.is_valid():
            return

        self.view.erase_regions(ANNOTATION_KEY)

        if not self._should_show_button():
            self.phantom_set.update([])
            self.edit_control_mode = None
            self.rendered_change_count = self.view.change_count()
            return

        if self._should_use_annotation():
            self.phantom_set.update([])
            self._render_annotation()
            self.edit_control_mode = "annotation"
            self.rendered_change_count = self.view.change_count()
            return

        toolbar = (
            '<a class="markdown-preview-overlay-preview-icon" '
            'href="overlay:preview" title="Preview Markdown">{}</a>'
        ).format(self._eye_img_html())
        phantom = mdpopups.Phantom(
            sublime.Region(0),
            toolbar,
            sublime.LAYOUT_INLINE,
            md=False,
            css=OVERLAY_CSS,
            on_navigate=self.on_navigate,
            wrapper_class="markdown-preview-overlay"
        )
        self.phantom_set.update([phantom])
        self.edit_control_mode = "inline"
        self.rendered_change_count = self.view.change_count()

    def _palette(self):
        """The GitHub-style colours and sizes, from the colour scheme and the view's width."""

        style = self.view.style()
        font_px = self.view.settings().get("font_size", 16)
        if not isinstance(font_px, (int, float)) or font_px <= 0:
            font_px = 16
        pal = palette(style.get("background"), style.get("foreground"), font_px,
                      blue=style.get("bluish"))
        viewport_width = self.view.viewport_extent()[0]
        # phantoms keep ~9px clear of the scrollbar; the page pads 1.6rem a side
        pal["content_px"] = max(240.0, viewport_width - 10 - 2 * 1.6 * font_px)
        return pal

    def _table_columns(self, pal):
        configured = sublime.load_settings(SETTINGS_NAME).get("table_max_width")
        if isinstance(configured, int) and not isinstance(configured, bool) and configured > 0:
            return configured
        # in average characters of the table's font, less the cells' padding
        return max(20, int(pal["content_px"] * 0.82 / (pal["font_px"] * 0.9 * 0.56)))

    def _checkbox_uri(self, pal):
        def uri(checked):
            # drawn at twice the shown size so it stays sharp on retina screens
            size = int(round(pal["font_px"] * 0.95 * 2))
            return checkbox_data_uri(checked, pal["muted"],
                                     pal["link"], pal["bg"] if pal["dark"] else "#ffffff", size)
        return uri

    def _alert_icon_uri(self, pal):
        def uri(kind):
            return icon_data_uri(kind, pal[kind], int(round(pal["font_px"] * 2)))
        return uri

    def _render_preview_overlay(self):
        """Render the preview toolbar and document markdown phantoms below the folded document."""
        if not self.view.is_valid():
            return

        self.view.erase_regions(ANNOTATION_KEY)

        pal = self._palette()
        anchor = self.view.size()
        toolbar = (
            '<div style="background-color: {subtle}; border: 1px solid {border}; border-radius: 6px; '
            'padding: 0.3rem 0.8rem; margin: 0.4rem 1.6rem 0.2rem 1.6rem; font-size: 0.85rem; '
            'font-family: system;"><a href="overlay:edit" title="Edit source" '
            'style="color: {muted}; text-decoration: none;">◀&nbsp;&nbsp;Edit source</a></div>'
        ).format(**pal)
        phantoms = [
            mdpopups.Phantom(
                sublime.Region(anchor),
                toolbar,
                sublime.LAYOUT_BLOCK,
                md=False,
                css=OVERLAY_CSS,
                on_navigate=self.on_navigate,
                wrapper_class="markdown-preview-overlay"
            )
        ]

        markdown = self.view.substr(sublime.Region(0, self.view.size()))
        meta = {}
        if markdown.startswith("---"):
            try:
                meta, markdown = mdpopups.frontmatter.get_frontmatter(markdown)
            except Exception:
                meta = {}
        markdown = split_blockquotes(normalize_list_indents(markdown))
        self.diagrams = {}
        markdown, self.code_blocks = add_code_copy_links(
            markdown, self._copy_link_html, self._code_html,
            box_html=lambda language, link, code: code_box_html(pal, language, link, code),
            diagram_html=lambda code, number, box: self._diagram_html(pal, code, number, box),
        )
        file_name = self.view.file_name()
        if file_name and self._should_resolve_image_paths():
            max_img_width = self._get_image_max_width()
            markdown = resolve_markdown_image_paths(markdown, file_name, max_width=max_img_width)
        markdown = render_markdown_tables_as_html(markdown, self._table_columns(pal), pal)

        # Converted here rather than by the phantom, so every element can be
        # given its GitHub style inline before Sublime sees the HTML.
        try:
            content = mdpopups.md2html(self.view, MARKDOWN_EXTENSIONS_FRONTMATTER + markdown)
            content = style_inline_code(content, inline_code_style(pal))
            content = style_html(content, pal, self._checkbox_uri(pal), self._alert_icon_uri(pal),
                                 first=not meta)
            content = '<div style="{}">{}{}</div>'.format(
                page_style(pal), frontmatter_html(meta, pal), content)
            is_markdown = False
        except Exception as error:
            _debug_log("rendering failed: {!r}".format(error))
            content, is_markdown = markdown, True

        phantoms.append(
            mdpopups.Phantom(
                sublime.Region(anchor),
                content,
                sublime.LAYOUT_BLOCK,
                md=is_markdown,
                css=OVERLAY_CSS,
                on_navigate=self.on_navigate,
                wrapper_class="markdown-preview-overlay-document"
            )
        )

        self.phantom_set.update(phantoms)
        self.rendered_change_count = self.view.change_count()
        self.rendered_mtime = self._get_file_mtime()

    def render(self):
        """Render the mode button in edit mode, or toolbar and document in preview mode."""
        if not self.view.is_valid():
            return
        if self.previewing:
            self._render_preview_overlay()
        else:
            self._render_button()

    def show(self, preserve_saved_state=False):
        """Enter preview mode without changing the buffer contents."""

        if self.previewing or not _is_previewable(self.view):
            return

        if not _is_supported_buffer(self.view):
            sublime.status_message(
                "Markdown Overlay: only Markdown and Plain Text buffers are supported"
            )
            return

        if self.view.size() > MAX_PREVIEW_BUFFER_SIZE:
            sublime.status_message(
                "Markdown Overlay: file is too large to preview safely"
            )
            return

        position_ratio = 0.0
        if not preserve_saved_state and self._should_sync_preview_position():
            position_ratio = self._get_source_position_ratio()

        if not preserve_saved_state or not self.view.settings().has(ORIGINAL_STATE_SETTING):
            original_state = _capture_view_state(self.view)
            self.view.settings().set(ORIGINAL_STATE_SETTING, original_state)
            self._load_original_state(original_state)
        else:
            saved_state = self.view.settings().get(ORIGINAL_STATE_SETTING)
            self._load_original_state(saved_state)

        # Remove nested folds before creating our single source fold. They are
        # recreated when preview mode ends.
        for region in _copy_regions(self.view.folded_regions()):
            self.view.unfold(region)

        self.fold_region = sublime.Region(
            0, self.view.size()
        )
        if not self.fold_region.empty():
            self.view.fold(self.fold_region)

        self.previewing = True
        self.view.settings().set(MODE_SETTING, True)
        if self._should_show_status_indicator():
            self.view.set_status(STATUS_KEY, "MarkdownOverlay")
        else:
            self.view.erase_status(STATUS_KEY)
        self.view.settings().set("highlight_line", False)
        if self._should_hide_line_numbers():
            self.view.settings().set("line_numbers", False)
            self.view.settings().set("gutter", False)
            self.view.settings().set("margin", PREVIEW_MARGIN)
        self.view.set_read_only(True)
        self._render_preview_overlay()
        self.rendered_change_count = self.view.change_count()
        self.rendered_mtime = self._get_file_mtime()
        if not preserve_saved_state:
            self._apply_preview_position(position_ratio)

    def hide(self):
        """Leave preview mode and restore the prior View presentation."""

        if not self.previewing and not self.view.settings().get(MODE_SETTING, False):
            self._render_button()
            return

        saved_state = self.view.settings().get(ORIGINAL_STATE_SETTING)
        if not isinstance(saved_state, dict):
            saved_state = self._dump_original_state()

        _restore_view_state(self.view, saved_state)

        self.previewing = False
        self.fold_region = None
        self.view.settings().erase(MODE_SETTING)
        self.view.settings().erase(ORIGINAL_STATE_SETTING)
        self.view.erase_status(STATUS_KEY)
        self._render_button()
        if not _can_show_preview_button(self.view):
            _states.pop(self.view.id(), None)

    def refresh(self):
        """Re-read the buffer, update its fold, and rebuild the preview."""

        if not self.previewing or not self.view.is_valid():
            return

        self.view.set_read_only(False)
        for fold in _copy_regions(self.view.folded_regions()):
            self.view.unfold(fold)

        self.fold_region = sublime.Region(
            0, self.view.size()
        )
        if not self.fold_region.empty():
            self.view.fold(self.fold_region)

        self.view.set_read_only(True)
        self._render_preview_overlay()

    def _needs_refresh(self):
        """Return whether preview presentation or source content is out of date."""
        if not self.previewing or not self.view.is_valid():
            return False

        if self.view.change_count() != self.rendered_change_count:
            return True

        if self.view.size() > 0 and not self.view.folded_regions():
            return True

        current_mtime = self._get_file_mtime()
        if current_mtime != self.rendered_mtime:
            _debug_log(f"refresh (external change): view {self.view.id()}, mtime={current_mtime}")
            return True

        return False

    def schedule_refresh(self):
        """Debounce refreshes caused by reloads or saves."""

        with self.refresh_lock:
            self.refresh_generation += 1
            generation = self.refresh_generation

        def refresh_if_current():
            with self.refresh_lock:
                if generation != self.refresh_generation:
                    return
            if self.previewing and self.view.is_valid():
                if self.view.is_loading():
                    sublime.set_timeout(refresh_if_current, 50)
                    return
                self.refresh()

        sublime.set_timeout(refresh_if_current, 100)

    def schedule_control_render(self):
        """Debounce edit-mode placement after the first line changes."""

        with self.refresh_lock:
            self.control_generation += 1
            generation = self.control_generation

        def render_if_current():
            with self.refresh_lock:
                if generation != self.control_generation:
                    return
            if not self.previewing and self.view.is_valid():
                self.update_control_placement()

        sublime.set_timeout(render_if_current, 100)

    def dispose(self, restore=True):
        """Remove all UI owned by this state."""

        if restore and self.view.is_valid() and self.previewing:
            self.hide()
        if self.view.is_valid():
            self.view.erase_regions(ANNOTATION_KEY)
        self.phantom_set.update([])

    def on_navigate(self, href):
        """Handle toolbar actions and links in rendered Markdown."""

        if href == "overlay:preview":
            self.view.run_command("markdown_preview_overlay_show")
        elif href == "overlay:edit":
            self.view.run_command("markdown_preview_overlay_hide")
        elif href == "overlay:refresh":
            self.view.run_command("markdown_preview_overlay_refresh")
        elif href.startswith("overlay:copy:"):
            self._copy_code_block(href[len("overlay:copy:"):])
        elif href.startswith("overlay:mermaid-full:"):
            api = _mermaid_api()
            code = self.diagrams.get(int(href.rsplit(":", 1)[1]))
            if api is not None and code is not None:
                name = os.path.basename(self.view.file_name() or "Markdown")
                api.open_fullscreen(self.view, source_text=code, title="{} — diagram".format(name))
        elif href == "overlay:mermaid-install":
            api = _mermaid_api()
            if api is not None:
                api.show_missing_popup(self.view)
        else:
            _open_link(self.view, href)

    def _diagram_html(self, pal, code, number, box):
        """A ```mermaid block drawn by the MermaidPreview package, with a full-screen button.

        Before drawing, both have to be there: without the package the block stays code;
        without its renderer (mmdc or mmdr) it stays code under a line that says so.
        """
        api = _mermaid_api()
        if api is None:
            return box
        available, missing = api.availability()
        if not available:
            return self._diagram_note(pal, "{} isn't installed: showing the diagram's source".format(
                missing), "overlay:mermaid-install") + box
        self.diagrams[number] = code
        room = max(120.0, pal.get("content_px", 600) - 2 - 2 * 16)
        result = api.render_block(self.view, code, room, background=pal["subtle"],
                                  on_done=self._diagram_landed)
        if result is not None and "missing" in result:
            return self._diagram_note(pal, "{} isn't installed: showing the diagram's source".format(
                result["missing"]), "overlay:mermaid-install") + box
        if result is not None and "error" in result:
            first = result["error"].splitlines()[0] if result["error"] else "Diagram error"
            return self._diagram_note(pal, "Diagram error: " + first, None) + box
        style = self.view.style()
        color = (style.get("purplish") or pal["muted"])[:7]
        full = ('<a href="overlay:mermaid-full:{}" title="Full screen" style="text-decoration: none;">'
                '<img style="width: 0.95rem; height: 0.95rem;" src="{}"></a>').format(
            number, api.fullscreen_icon_uri(color, 36))
        if result is None:
            inner = ('<div style="color: {}; text-align: center; padding: 1.2rem 0; font-family: system;">'
                     'Drawing diagram…</div>').format(pal["muted"])
        else:
            inner = ('<div style="text-align: center;"><img style="width: {:.0f}px; height: {:.0f}px;" '
                     'src="{}"></div>').format(result["width"], result["height"], result["uri"])
        return code_box_html(pal, "mermaid", full, inner)

    def _diagram_note(self, pal, text, href):
        text = html.escape(text)
        if href:
            text = '<a href="{}" style="color: {}; text-decoration: none;">{}</a>'.format(href, pal["link"], text)
        return ('<div style="color: {}; font-size: 0.85em; margin: 0 0 0.3rem 0; font-family: system;">{}</div>'
                ).format(pal["muted"], text)

    def _diagram_landed(self):
        """A diagram finished drawing: show it (once for diagrams that land together)."""
        self.diagram_generation += 1
        generation = self.diagram_generation

        def redraw():
            if generation == self.diagram_generation and self.previewing and self.view.is_valid():
                self._render_preview_overlay()
        sublime.set_timeout(redraw, 30)

    def _copy_code_block(self, number):
        """Put the code of the numbered fenced block on the clipboard."""

        try:
            code = self.code_blocks[int(number)]
        except (ValueError, IndexError):
            return
        sublime.set_clipboard(code)
        lines = code.count("\n") + 1 if code else 0
        sublime.status_message(
            "Markdown Overlay: copied {} line{}".format(lines, "" if lines == 1 else "s")
        )

        # show a check on the block's button for a moment
        self.copied_block = int(number)
        self.copy_generation += 1
        generation = self.copy_generation
        self._render_preview_overlay()

        def reset():
            if generation == self.copy_generation and self.previewing and self.view.is_valid():
                self.copied_block = None
                self._render_preview_overlay()

        sublime.set_timeout(reset, 1500)

    def _code_html(self, code, language):
        """The code of a fenced block, highlighted as mdpopups highlights a fence."""

        # allow_code_wrap leaves a breakable space between words: minihtml
        # cannot scroll a box, so a long line has to wrap to stay inside it.
        try:
            return mdpopups.syntax_highlight(self.view, code, language, allow_code_wrap=True)
        except Exception:
            return mdpopups.syntax_highlight(self.view, code, None, allow_code_wrap=True)

    def _copy_link_html(self, number):
        """The copy button of fenced block `number`: a copy icon, or a check once copied."""

        style = self.view.style()
        if number == self.copied_block:
            name, color, alpha = "check", style.get("greenish", style.get("foreground")), 1.0
        else:
            name, color, alpha = "copy", style.get("foreground"), 0.55
        color = (color or "#808080")[:7]
        # drawn at twice the shown size so it stays sharp on retina screens
        uri = icon_data_uri(name, color, 36, alpha)
        title = "Copied" if name == "check" else "Copy to clipboard"
        return (
            '<a href="overlay:copy:{}" title="{}">'
            '<img style="width: 0.95rem; height: 0.95rem;" src="{}"></a>'
        ).format(number, title, uri)

    def update_control_placement(self):
        """Move the edit control only when its desired mode has changed."""

        if self.previewing or not self.view.is_valid():
            return
        if not self._should_show_button():
            if self.edit_control_mode is not None:
                self._render_button()
            return
        desired = "annotation" if self._should_use_annotation() else "inline"
        if desired != self.edit_control_mode:
            self._render_button()

    def _eye_img_parts(self):
        """The preview button's eye, in the scheme's cyan, drawn at twice its size for retina."""

        style = self.view.style()
        color = (style.get("cyanish") or style.get("foreground") or "#808080")[:7]
        font_px = self.view.settings().get("font_size", 16)
        if not isinstance(font_px, (int, float)) or font_px <= 0:
            font_px = 16
        px = int(round(font_px * 1.15))
        return {"size": "{}px".format(px), "src": icon_data_uri("eye", color, px * 2)}

    def _eye_img_html(self):
        return '<img style="width: {size}; height: {size};" src="{src}">'.format(
            **self._eye_img_parts())

    def _render_annotation(self):
        """Draw a Preview action at the right edge of the first line."""

        self.view.add_regions(
            ANNOTATION_KEY,
            [sublime.Region(0)],
            annotations=[ANNOTATION_HTML.format(**self._eye_img_parts())],
            annotation_color="#aaa0",
            on_navigate=self.on_navigate
        )

    def _should_use_annotation(self):
        """Use annotation unless the first line competes for its space."""

        first_line = self.view.line(0)
        first_line_text = self.view.substr(first_line)

        # A blank first line is an ideal annotation row: the button stays at
        # the top-right without shifting any Markdown content.
        if not first_line_text.strip():
            return True

        viewport_width = self.view.viewport_extent()[0]
        if viewport_width <= 0:
            return False

        start_xy = self.view.text_to_layout(first_line.begin())
        end_xy = self.view.text_to_layout(first_line.end())

        # A visually wrapped first line already consumes multiple rows and is
        # not a good host for a right-edge annotation.
        if end_xy[1] > start_xy[1]:
            return False

        return end_xy[0] <= viewport_width - ANNOTATION_RESERVED_WIDTH


_states = {}


def _mermaid_api():
    """The MermaidPreview package's module, when Sublime has it loaded (None otherwise)."""
    module = sys.modules.get("MermaidPreview.mermaid_preview")
    if module is None or not hasattr(module, "render_block"):
        return None
    return module


def _state_for(view):
    state = _states.get(view.id())
    if state is None:
        state = PreviewState(view)
        _states[view.id()] = state
    return state


def _update_button(view):
    """Render or update the preview button for an edit-mode view."""

    if not view.is_valid():
        return

    if not _can_show_preview_button(view):
        state = _states.pop(view.id(), None)
        if state is not None and not state.previewing:
            state.dispose(restore=True)
        return

    state = _state_for(view)
    if not state.previewing and not view.settings().get(MODE_SETTING, False):
        if state.edit_control_mode is None:
            state._render_button()
        else:
            state.update_control_placement()


def _sync_preview_overlay(view):
    """Synchronize the preview overlay and folded markdown state for a view."""

    if not view.is_valid() or view.is_loading():
        return

    is_preview_mode = bool(view.settings().get(MODE_SETTING, False))

    if not is_preview_mode and not _is_supported_buffer(view):
        state = _states.pop(view.id(), None)
        if state is not None:
            state.dispose(restore=True)
        return

    state = _state_for(view)

    if is_preview_mode:
        if not state.previewing:
            state.show(preserve_saved_state=True)
        elif state._needs_refresh():
            state.schedule_refresh()
    else:
        if state.previewing:
            state.hide()


def _sync_view_mode(view):
    """Synchronize both the preview overlay and the edit-mode button for a view."""

    if not view.is_valid() or view.is_loading():
        return

    is_preview_mode = bool(view.settings().get(MODE_SETTING, False))

    if not is_preview_mode and not _is_supported_buffer(view):
        state = _states.pop(view.id(), None)
        if state is not None:
            state.dispose(restore=True)
        return

    if is_preview_mode:
        _sync_preview_overlay(view)
    else:
        _update_button(view)


def _open_link(view, href):
    """Open web links externally and local Markdown links in Sublime."""

    parsed = urllib.parse.urlparse(href)
    if parsed.scheme in {"http", "https", "mailto"}:
        webbrowser.open_new_tab(href)
        return

    if href.startswith("#"):
        sublime.status_message(
            "Markdown Overlay: heading links are not supported"
        )
        return

    if parsed.scheme and parsed.scheme != "file":
        return

    path = urllib.parse.unquote(parsed.path)
    if not os.path.isabs(path):
        file_name = view.file_name()
        if not file_name:
            return
        path = os.path.join(os.path.dirname(file_name), path)

    path = os.path.normpath(path)
    if os.path.isfile(path) and view.window() is not None:
        view.window().open_file(path)


class MarkdownPreviewOverlayToggleCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        state = _state_for(self.view)
        if state.previewing or self.view.settings().get(MODE_SETTING, False):
            state.hide()
        else:
            state.show()

    def is_enabled(self):
        return _is_previewable(self.view)


class MarkdownPreviewOverlayShowCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        _state_for(self.view).show()

    def is_enabled(self):
        state = _states.get(self.view.id())
        is_preview = (
            (state is not None and state.previewing)
            or bool(self.view.settings().get(MODE_SETTING, False))
        )
        return _is_previewable(self.view) and not is_preview


class MarkdownPreviewOverlayHideCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        _state_for(self.view).hide()

    def is_enabled(self):
        state = _states.get(self.view.id())
        is_preview = (
            (state is not None and state.previewing)
            or bool(self.view.settings().get(MODE_SETTING, False))
        )
        return _is_previewable(self.view) and bool(is_preview)


class MarkdownPreviewOverlayRefreshCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        _state_for(self.view).refresh()

    def is_enabled(self):
        state = _states.get(self.view.id())
        is_preview = (
            (state is not None and state.previewing)
            or bool(self.view.settings().get(MODE_SETTING, False))
        )
        return _is_previewable(self.view) and bool(is_preview)


class MarkdownPreviewOverlayScrollToCommand(sublime_plugin.TextCommand):
    def run(self, edit, to="bof"):
        if not self.view.is_valid():
            return
        if to == "bof":
            self.view.set_viewport_position((0.0, 0.0), False)
        elif to == "eof":
            _, layout_h = self.view.layout_extent()
            _, viewport_h = self.view.viewport_extent()
            max_y = max(0.0, layout_h - viewport_h)
            self.view.set_viewport_position((0.0, max_y), False)

    def is_enabled(self):
        return bool(self.view.settings().get(MODE_SETTING, False))


class MarkdownPreviewOverlayNoopCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        pass

    def is_enabled(self):
        return bool(self.view.settings().get(MODE_SETTING, False))


class MarkdownPreviewOverlayViewListener(sublime_plugin.ViewEventListener):
    @classmethod
    def is_applicable(cls, settings):
        return True

    def on_reload_async(self):
        state = _states.get(self.view.id())
        if state is not None and state.previewing:
            _debug_log(f"refresh (reload): view {self.view.id()}")
            state.schedule_refresh()

    def on_revert_async(self):
        state = _states.get(self.view.id())
        if state is not None and state.previewing:
            _debug_log(f"refresh (revert): view {self.view.id()}")
            state.schedule_refresh()

    def on_activated_async(self):
        state = _states.get(self.view.id())
        if state is not None and state.previewing and state._needs_refresh():
            state.schedule_refresh()


class MarkdownPreviewOverlayListener(sublime_plugin.EventListener):
    """
    The focus and interaction listeners force the edit view to refresh
    preview phantom to detect external file changes
    """
    def on_load_async(self, view):
        _sync_view_mode(view)

    def on_activated_async(self, view):
        _sync_view_mode(view)

    def on_post_save_async(self, view):
        _sync_view_mode(view)
        state = _states.get(view.id())
        if state is not None and state.previewing:
            state.schedule_refresh()

    def on_modified_async(self, view):
        state = _states.get(view.id())
        if state is not None:
            if state.previewing:
                state.schedule_refresh()
            else:
                state.schedule_control_render()

    def on_selection_modified_async(self, view):
        state = _states.get(view.id())
        if state is not None:
            if state.previewing:
                if state._needs_refresh():
                    state.schedule_refresh()
            else:
                sublime.set_timeout(state.update_control_placement)

    def on_hover(self, view, point, hover_zone):
        state = _states.get(view.id())
        if state is not None and state.previewing and state._needs_refresh():
            state.schedule_refresh()

    def on_text_command(self, view, command_name, args):
        if not view.is_valid() or not view.settings().get(MODE_SETTING, False):
            return None

        if command_name == "move":
            args = args or {}
            by = args.get("by")
            forward = args.get("forward", True)

            if by == "lines":
                lines = _get_keyboard_scroll_lines()
                amount = -lines if forward else lines
                return ("scroll_lines", {"amount": amount})

            if by == "pages":
                viewport_h = view.viewport_extent()[1]
                line_h = view.line_height()
                page_lines = max(1.0, (viewport_h / line_h) - 2.0) if line_h > 0 else 18.0
                amount = -page_lines if forward else page_lines
                return ("scroll_lines", {"amount": amount})

            if by == "stops":
                amount = -8.0 if forward else 8.0
                return ("scroll_lines", {"amount": amount})

            if by in ("characters", "words", "word_ends", "subwords", "subword_ends"):
                return ("markdown_preview_overlay_noop", {})

        elif command_name == "move_to":
            args = args or {}
            to = args.get("to")
            if to in ("bof", "eof"):
                return ("markdown_preview_overlay_scroll_to", {"to": to})
            if to in ("bol", "eol"):
                return ("markdown_preview_overlay_noop", {})

        return None

    def on_post_text_command(self, view, command_name, args):
        state = _states.get(view.id())
        if state is not None and state.previewing and state._needs_refresh():
            state.schedule_refresh()

    def on_close(self, view):
        state = _states.pop(view.id(), None)
        if state is not None:
            state.dispose(restore=True)


def _on_settings_change():
    for window in sublime.windows():
        for view in window.views():
            is_preview = bool(view.settings().get(MODE_SETTING, False))
            if _is_supported_buffer(view) or is_preview:
                state = _states.get(view.id())
                if state is None:
                    if _can_show_preview_button(view):
                        state = _state_for(view)
                        state.render()
                else:
                    if not state.previewing:
                        state.render()
                    else:
                        if state._should_hide_line_numbers():
                            view.settings().set("line_numbers", False)
                            view.settings().set("gutter", False)
                            view.settings().set("margin", PREVIEW_MARGIN)
                        else:
                            view.settings().set("line_numbers", state.original_line_numbers)
                            view.settings().set("gutter", state.original_gutter)
                            if state.original_margin is not None:
                                view.settings().set("margin", state.original_margin)
                            else:
                                view.settings().erase("margin")


def plugin_loaded():
    settings = sublime.load_settings(SETTINGS_NAME)
    settings.add_on_change(SETTINGS_KEY, _on_settings_change)

    for window in sublime.windows():
        for view in window.views():
            _sync_view_mode(view)


def plugin_unloaded():
    settings = sublime.load_settings(SETTINGS_NAME)
    settings.clear_on_change(SETTINGS_KEY)

    for state in list(_states.values()):
        state.dispose(restore=False)
    _states.clear()
