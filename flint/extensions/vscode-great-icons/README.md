# VSCode Great Icons for flint

[VSCode Great Icons](https://github.com/EmmanuelBeziat/vscode-great-icons) by Emmanuel Béziat (MIT),
version 2.1.125 (commit 7c456f5, 2026-12-09), ported to flint: every SVG and PNG it uses drawn to a
64 px PNG (icons that are not square keep their shape), and its `icons.json` turned into
`icon-themes/vscode-great-icons.icons` and `vscode-great-icons-light.icons`. VS Code language ids
become `[languages]` lines where they name one of flint's grammars.

Upstream has one set of icons and no light overrides, so both themes are that set. The light theme
uses darker copies (`png-light/`, made by `tools/light.py`) of the icons too pale for a light
ground; the dark theme uses pale grey copies (`png-dark/`) of the three icons upstream draws in
plain black (Vercel, Jinja, Solidity). About fifty of upstream's icons are 24 px PNGs, which are
soft at 64 px.

Themes (pick in Settings > File icon theme, or
`[ui] file_icons = shubham076/vscode-great-icons/vscode-great-icons`): `vscode-great-icons` (dark),
`vscode-great-icons-light` (light); each is the other's pair.

Each theme has 292 icons and 1105 mappings.

Regenerate (macOS, needs `swiftc`, Pillow and numpy):

    git clone --depth 1 https://github.com/EmmanuelBeziat/vscode-great-icons /tmp/vscode-great-icons
    python3 tools/port.py /tmp/vscode-great-icons

Installed by a symlink: `~/.flint/extensions/shubham076/vscode-great-icons` -> this folder.
