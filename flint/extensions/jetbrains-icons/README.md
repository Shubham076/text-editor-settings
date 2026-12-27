# JetBrains Icons for flint

The [JetBrains Icon Theme](https://github.com/peakoss/vscode-jetbrains-icon-theme) for VS Code
(MIT; its Elixir icons Apache 2.0, see LICENSE.txt), version 2.40.0 (commit f7cc2cf, 2026-04-05): the file icons
of the JetBrains IDEs' new UI. Ported to flint: every SVG drawn to a 64 px PNG, and
`assets/2023/theme-dark.json` and `theme-light.json` turned into `icon-themes/jetbrains.icons`
and `jetbrains-light.icons`.

Themes (pick in Settings > File icon theme, or `[ui] file_icons = shubham076/jetbrains-icons/jetbrains`):
`jetbrains`, `jetbrains-light`. Each names the other as its pair, so a saved choice follows the
color theme between dark and light. The theme has no open-folder icons, so an open folder shows
the folder's icon.

Each theme has 120 icons and about 260 mappings; a file it does not know shows the theme's text
file icon.

Regenerate (macOS, needs `swiftc`):

    git clone --depth 1 https://github.com/peakoss/vscode-jetbrains-icon-theme /tmp/jb-icons
    python3 tools/port.py /tmp/jb-icons

Installed by a symlink: `~/.config/flint/extensions/shubham076/jetbrains-icons` -> this folder.
