# Bearded Icons for flint

[Bearded Icons](https://github.com/BeardedBear/bearded-icons) by BeardedBear, version 1.22.0
(2025-06-18, the .vsix from Open VSX; the GitHub repository, at commit 260934d, holds only the
generator), ported to flint: every SVG it uses drawn to a 64 px PNG, and its `icons.json` turned
into `icon-themes/bearded-icons.icons` and `bearded-icons-light.icons`. VS Code language ids become
`[languages]` lines where they name one of flint's grammars.

Licence: GPL-3.0 (LICENSE.txt, upstream's own file). The PNGs here are those icons redrawn at
64 px, and the light theme's darker copies are changed versions of them, so all of it stays under
GPL-3.0. Branded icons stay under their owners' terms.

Themes (pick in Settings > File icon theme, or `[ui] file_icons = shubham076/bearded-icons/bearded-icons`):
`bearded-icons` (dark) and `bearded-icons-light` (light), a pair: under a colour theme of the other
kind flint shows the other one.

Each theme has 379 icons and 1249 mappings (files, extensions and languages). Upstream has no
icons for named folders, so every folder shows the one folder icon. Its light variant differs only
in the plain file icon; `tools/light.py` writes darker copies of the 105 icons too pale for a light
ground into `icon-themes/png-light/` and points the light theme at them.

Two of upstream's SVGs use masks that AppKit draws blurred (`bunlock`, `imagegif`); `tools/port.py`
rewrites those before drawing them, see `crisp()`.

Regenerate (macOS, needs `swiftc`, Pillow and numpy): download the .vsix from
https://open-vsx.org/extension/BeardedBear/beardedicons, unzip it, then

    python3 tools/port.py /path/to/unzipped/extension

Installed by a symlink: `~/.flint/extensions/shubham076/bearded-icons` -> this folder.
