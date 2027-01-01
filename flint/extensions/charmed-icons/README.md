# Charmed Icons for flint

[Charmed Icons](https://github.com/littensy/charmed-icons) by littensy and jmesrje, version 0.10.0
(the VS Code extension `littensy.charmed-icons` as published on open-vsx.org), ported to flint: every
SVG of its four flavours drawn to a 64 px PNG, and each flavour's `dist/themes/FLAVOUR/theme.json`
turned into `icon-themes/NAME.icons`. VS Code language ids become `[languages]` lines where they name
one of flint's grammars. The set was made for Roblox codebases, so it has Luau, Wally, Rojo and
Roblox icons beside the usual ones; all of what the theme maps is kept.

Licence: MIT, Copyright 2024 Littensy (LICENSE.txt). Branded icons stay under their owners' terms.

Themes (pick in Settings > File icon theme, or `[ui] file_icons = shubham076/charmed-icons/charmed`):

| theme | upstream | kind | pair |
| --- | --- | --- | --- |
| `charmed` | Charmed | dark | `charmed-light` |
| `charmed-soft` | Charmed Soft | dark | `charmed-light` |
| `charmed-warm` | Charmed Warm | dark | `charmed-light` |
| `charmed-light` | Charmed Light | light | `charmed` |

Each theme has 244 icons and 1943 mappings. Open folders show the outlined folder, upstream's default
(`outlineFolders = when-expanded`). Upstream's root-folder icon has no flint counterpart and is left
out. `tools/light.py` darkens the few icons of Charmed Light that are still pale on a light sidebar
(into `icon-themes/png-light/`).

Regenerate (macOS, needs `swiftc`, Pillow and numpy): download the .vsix from
https://open-vsx.org/extension/littensy/charmed-icons, unzip it, then

    python3 tools/port.py /path/to/unzipped/extension

The port only reads the built JSON and SVGs; nothing of upstream is run.

Installed by a symlink: `~/.flint/extensions/shubham076/charmed-icons` -> this folder.
