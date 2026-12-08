import sublime
import sublime_plugin

import os

from Terminus.tools.theme_generator import generate_theme_file, ANSI_COLORS, DEFAULT_BACKGROUND
from .utils import set_settings_on_change


class TerminusSelectThemeCommand(sublime_plugin.WindowCommand):
    themefiles = []

    def get_theme_files(self):
        for f in sublime.find_resources("*.json"):
            if f.startswith("Packages/Terminus/themes/"):
                yield f.replace("Packages/Terminus/themes/", "")

    def run(self):
        if not self.themefiles:
            self.themefiles = list(self.get_theme_files())

        settings = sublime.load_settings("Terminus.sublime-settings")

        self.themes = ["default", "adaptive", "user"] + \
            sorted([f.replace(".json", "") for f in self.themefiles])
        self.original_theme = settings.get("theme", "default")
        try:
            selected_index = self.themes.index(self.original_theme)
        except Exception:
            selected_index = 0
        self.window.show_quick_panel(
            self.themes,
            self.on_selection,
            selected_index=selected_index,
            on_highlight=lambda x: sublime.set_timeout_async(
                lambda: self.on_selection(x, generate_theme=False)))

    def set_theme(self, theme):
        if theme not in ["default", "adaptive", "user"]:
            if theme + ".json" not in self.themefiles:
                raise IOError("Theme '{}' not found".format(theme))
        settings = sublime.load_settings("Terminus.sublime-settings")
        settings.set("theme", theme)
        sublime.save_settings("Terminus.sublime-settings")

    def on_selection(self, index, generate_theme=True):
        if index == -1:
            self.set_theme(self.original_theme)
            return
        self.set_theme(self.themes[index])
        if generate_theme:
            self.window.run_command("terminus_generate_theme", {'force': True})


class TerminusGenerateThemeCommand(sublime_plugin.WindowCommand):
    def run(self, theme=None, remove=False, force=False):
        settings = sublime.load_settings("Terminus.sublime-settings")

        if not theme:
            theme = settings.get("theme", "default")

        if sublime.version() < "4096" and theme == "adaptive":
            theme = "default"

        if theme == "user":
            variables = settings.get("user_theme_colors", {})

            if sublime.version() >= "4096":
                current_style = sublime.ui_info()['theme']['style']
                style_variables = settings.get("user_{}_theme_colors".format(current_style), None)

                if isinstance(style_variables, dict):
                    variables = dict(variables, **style_variables)

            for key, value in list(variables.items()):
                if key.isdigit():
                    variables[ANSI_COLORS[int(key)]] = value
                    del variables[key]

        elif theme == "default" or theme == "classic":
            variables = {}
        elif theme == "adaptive":
            ui_info = sublime.ui_info()
            palette = ui_info["color_scheme"]["palette"]
            is_dark_theme = ui_info["theme"]["style"] == "dark"
            selection = "#665C54" if is_dark_theme else "#DBDBDB"
            white = selection
            light_black = "#888888"
            window = sublime.active_window()
            if window:
                _panel = "terminus_color_scheme"
                view = window.create_output_panel(_panel, True)
                selection = view.style().get("selection", selection)
                highlight = view.style().get("line_highlight", selection)
                light_black = view.style_for_scope("comment")["foreground"]
                white = highlight
                window.destroy_output_panel(_panel)
            # bright/bold colors stand out by moving away from the background:
            # lighter on a dark scheme, darker on a light one
            light_color_template = "color({} l(+ 15%))" if is_dark_theme else "color({} l(- 15%))"
            variables = {
                "background": palette["background"],
                "foreground": palette["foreground"],
                "selection_foreground": palette["foreground"],
                "selection": selection,
                "black": palette["foreground"],
                "red": palette["redish"],
                "green": palette["greenish"],
                "brown": palette["yellowish"],
                "blue": palette["bluish"],
                "magenta": palette["pinkish"],
                "cyan": palette["cyanish"],
                "white": white,
                "light_black": light_black,
                "light_red": light_color_template.format(palette["redish"]),
                "light_green": light_color_template.format(palette["greenish"]),
                "light_brown": light_color_template.format(palette["yellowish"]),
                "light_blue": light_color_template.format(palette["bluish"]),
                "light_magenta": light_color_template.format(palette["pinkish"]),
                "light_cyan": light_color_template.format(palette["cyanish"]),
                "light_white": "#ffffff"
            }
        else:
            content = sublime.load_resource("Packages/Terminus/themes/{}.json".format(theme))
            theme_data = sublime.decode_value(content)
            variables = theme_data["theme_colors"]

        path = os.path.join(
            sublime.packages_path(),
            "User",
            "Terminus",
            "Terminus.hidden-color-scheme"
        )

        path256 = os.path.join(
            sublime.packages_path(),
            "User",
            "Terminus.hidden-color-scheme"
        )

        if remove:
            if os.path.isfile(path):
                os.unlink(path)
                print("Theme removed: {}".format(path))
            if os.path.isfile(path256):
                os.unlink(path256)
                print("Theme removed: {}".format(path256))
            sublime.status_message("Theme {} removed".format(theme))
        else:
            if settings.get("256color", False):
                if force or not os.path.isfile(path256):
                    if "background" in variables:
                        background = variables["background"]
                    else:
                        background = DEFAULT_BACKGROUND
                    generate_theme_file(
                        path256, ansi_scopes=True, color256_scopes=True, background=background,
                        pretty=False)
                    print("Theme {} generated: {}".format(theme, path256))
            else:
                if os.path.isfile(path256):
                    os.unlink(path256)

            generate_theme_file(path, variables=variables, ansi_scopes=False, color256_scopes=False)
            print("Theme {} generated: {}".format(theme, path))

            sublime.status_message("Theme generated")


class TerminusColorSchemeSavedListener(sublime_plugin.EventListener):
    """Rebuild the adaptive theme when the colour scheme it mirrors is saved."""

    def on_post_save_async(self, view):
        file_name = view.file_name() or ""
        if not file_name.endswith((".sublime-color-scheme", ".tmTheme")):
            return

        settings = sublime.load_settings("Terminus.sublime-settings")
        if settings.get("theme", "default") != "adaptive":
            return

        current = sublime.load_settings("Preferences.sublime-settings").get("color_scheme", "")
        # `color_scheme` is either a bare file name or a Packages/ resource path; match on the name
        if os.path.basename(current) != os.path.basename(file_name):
            return

        window = view.window() or sublime.active_window()
        # give Sublime a moment to reload the scheme before reading its palette
        sublime.set_timeout(lambda: window.run_command("terminus_generate_theme"), 200)


def plugin_loaded():
    # this is a hack to remove the deprecated sublime-color-scheme files
    deprecated_paths = [
        os.path.join(sublime.packages_path(), "User", "Console.sublime-color-scheme"),
        os.path.join(sublime.packages_path(), "User", "SublimelyTerminal.sublime-color-scheme"),
        os.path.join(sublime.packages_path(), "User", "Terminus.sublime-color-scheme"),
        os.path.join(sublime.packages_path(), "User", "Terminus", "Terminus.sublime-color-scheme")
    ]
    for deprecated_path in deprecated_paths:
        if os.path.isfile(deprecated_path):
            os.unlink(deprecated_path)

    settings = sublime.load_settings("Terminus.sublime-settings")
    preferences = sublime.load_settings("Preferences.sublime-settings")

    path = os.path.join(
        sublime.packages_path(),
        "User",
        "Terminus",
        "Terminus.hidden-color-scheme"
    )

    path256 = os.path.join(
        sublime.packages_path(),
        "User",
        "Terminus.hidden-color-scheme"
    )

    # The adaptive theme is a snapshot of the colour scheme's palette, so it goes stale whenever
    # the scheme file is edited in place (the `color_scheme` preference never changes then).
    # Regenerating it at startup is cheap (the 256 colour file is only rebuilt when missing).
    if (not os.path.isfile(path) or
            settings.get("theme", "default") == "adaptive" or
            (settings.get("256color", False) and not os.path.isfile(path256))):
        sublime.set_timeout(
            lambda: sublime.active_window().run_command("terminus_generate_theme"),
            100)

    set_settings_on_change(
        settings,
        ["256color", "user_theme_colors",
         "user_light_theme_colors", "user_dark_theme_colors", "theme"],
        lambda _: sublime.active_window().run_command("terminus_generate_theme"))

    def check_update_theme(value):
        if settings.get("theme", "adaptive") == "adaptive":
            sublime.active_window().run_command("terminus_generate_theme")

    set_settings_on_change(preferences, "color_scheme", check_update_theme)


def plugin_unloaded():
    settings = sublime.load_settings("Terminus.sublime-settings")
    preferences = sublime.load_settings("Preferences.sublime-settings")
    set_settings_on_change(
        settings,
        ["256color", "user_theme_colors",
         "user_light_theme_colors", "user_dark_theme_colors", "theme"], None)
    set_settings_on_change(preferences, "color_scheme", None)
