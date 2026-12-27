# Symbols for flint

[Symbols](https://github.com/miguelsolorio/vscode-symbols) by Miguel Solorio (MIT), version 0.0.25
(commit a405d32, 2026-11-04), ported to flint: every SVG it uses drawn to a 64 px PNG, and its
`src/symbol-icon-theme.json` turned into `icon-themes/symbols.icons`. VS Code language ids
become `[languages]` lines where they name one of flint's grammars.

One theme for dark and light color themes alike (pick in Settings > File icon theme, or
`[ui] file_icons = shubham076/symbols-icons/symbols`). Symbols has no open-folder icons, so an
open folder shows the folder's icon.

324 icons and about 1650 mappings.

Regenerate (macOS, needs `swiftc`):

    git clone --depth 1 https://github.com/miguelsolorio/vscode-symbols /tmp/vscode-symbols
    python3 tools/port.py /tmp/vscode-symbols

Installed by a symlink: `~/.config/flint/extensions/shubham076/symbols-icons` -> this folder.
