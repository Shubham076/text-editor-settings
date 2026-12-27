# VSCode Icons for flint

[vscode-icons](https://github.com/vscode-icons/vscode-icons) 13.0.0, ported to flint: every SVG it
uses drawn to a 64 px PNG, and its `dist/src/vsicons-icon-theme.json` turned into
`icon-themes/vscode-icons.icons` and `vscode-icons-light.icons` (the JSON's light overrides).
VS Code language ids become `[languages]` lines where they name one of flint's grammars.

Licence: the code is MIT (LICENSE.txt); the icons are CC BY-SA 4.0, and branded icons stay under
their owners' terms. The PNGs here are those icons redrawn at 64 px, so they carry CC BY-SA 4.0.

Themes (pick in Settings > File icon theme, or `[ui] file_icons = shubham076/vscode-icons/vscode-icons`):
`vscode-icons`, `vscode-icons-light`.

Each theme has 1322 icons and about 3630 mappings.

Regenerate (macOS, needs `swiftc`): download the .vsix from
https://open-vsx.org/extension/vscode-icons-team/vscode-icons, unzip it, then

    python3 tools/port.py /path/to/unzipped/extension

Installed by a symlink: `~/.config/flint/extensions/shubham076/vscode-icons` -> this folder.
