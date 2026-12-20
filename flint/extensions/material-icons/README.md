# Material Icons for rhun

The [Material Icon Theme](https://github.com/material-extensions/vscode-material-icon-theme) for
VS Code (MIT), version 5.41.0, ported to rhun: every SVG it uses drawn to a 64 px PNG, and its
`dist/material-icons.json` turned into `icon-themes/material.icons` and `material-light.icons`
(the JSON's light overrides). VS Code language ids become `[languages]` lines where they name one
of rhun's grammars.

Themes (pick in Settings > File icon theme, or `[ui] file_icons = shubham076/material-icons/material`):
`material`, `material-light`.

Each theme says whether it is dark or light (`kind`) and names its counterpart (`pair`): rhun lists
only the variants for the current color theme, and a saved choice switches to its counterpart
when the color theme changes between dark and light.

Each theme has about 1140 icons and 13000 mappings; rhun-personal raises the per-theme caps to
2048 icons, 16384 mappings and 1 MB (`src/app/iconth.s`).

Regenerate (macOS, needs `swiftc`): download the .vsix from
https://open-vsx.org/extension/PKief/material-icon-theme, unzip it, then

    python3 tools/port.py /path/to/unzipped/extension

Installed by a symlink: `~/.config/flint/extensions/shubham076/material-icons` -> this folder.
