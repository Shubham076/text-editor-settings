# Catppuccin Icons for flint

[Catppuccin Icons](https://github.com/catppuccin/vscode-icons) (MIT), ported from the Zed extension
[catppuccin/zed-icons](https://github.com/catppuccin/zed-icons) 1.24.0 (commit f695ec0, 2026-09-18). flint reads
only PNGs and `.icons` files, so every SVG is drawn to a 64 px PNG and each Zed theme becomes
`icon-themes/FLAVOR.icons`. The Monochrome themes are left out.

Themes (pick in Settings > File icon theme, or `[ui] file_icons = shubham076/catppuccin-icons/FLAVOR`):
`latte` (light), `frappe`, `macchiato`, `mocha` (dark). Under a light color theme the dark
flavors show Latte; under a dark one Latte shows Mocha.

Each theme has 629 icons and about 4450 mappings.

Regenerate (macOS, needs `swiftc`):

    git clone --depth 1 https://github.com/catppuccin/zed-icons /tmp/zed-icons
    python3 tools/port.py /tmp/zed-icons

Installed by a symlink: `~/.config/flint/extensions/shubham076/catppuccin-icons` -> this folder.
