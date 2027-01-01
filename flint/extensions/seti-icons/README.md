# Seti Icons for flint

The file icons of [Seti UI](https://github.com/jesseweed/seti-ui) by Jesse Weed (MIT), as VS Code
ships them in its built-in Seti icon theme, ported to flint. Seti's icons are a glyph font plus a
colour per icon; flint reads PNGs, so every icon is drawn to a 64 px PNG from that font, in the
theme's colour for it.

Source: `extensions/theme-seti/icons/` of [microsoft/vscode](https://github.com/microsoft/vscode)
(`vs-seti-icon-theme.json` and `seti.woff`, last changed in commit 8801c3f, 2026-02-20), which is
generated from seti-ui commit 2d6c5e6 (2025-10-28). VS Code's copy is used rather than seti-ui's
own font because it is the newer build: it has the Vite icon, which seti-ui's checked-in font lacks.

Themes (pick in Settings > File icon theme, or `[ui] file_icons = shubham076/seti-icons/seti`):
`seti` for dark color themes and `seti-light` for light ones, paired, so flint swaps them with the
color theme. `seti-light` takes the JSON's light overrides, Seti's own darker colour for each icon;
the few still too pale for a light ground (the near-white and yellow ones) get a darker copy in
`icon-themes/png-light/` (tools/light.py).

Each theme has 192 icons and 392 mappings. VS Code language ids become `[languages]` lines where
they name one of flint's grammars. Seti has no folder icons, so folders keep flint's own.

Regenerate (needs Pillow and numpy):

    mkdir /tmp/seti && cd /tmp/seti
    V=https://raw.githubusercontent.com/microsoft/vscode/main/extensions/theme-seti/icons
    curl -sSLO $V/vs-seti-icon-theme.json -O $V/seti.woff
    curl -sSLO https://raw.githubusercontent.com/jesseweed/seti-ui/master/LICENSE.md
    python3 tools/port.py /tmp/seti

Installed by a symlink: `~/.flint/extensions/shubham076/seti-icons` -> this folder.
