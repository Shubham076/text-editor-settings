# Icons Modern Material for flint

[Icons Modern Material](https://zed.dev/extensions/icons-modern-material), the Zed extension by
JosMiguelMM ([JosMiguelMM/icons-modern-material](https://github.com/JosMiguelMM/icons-modern-material),
MIT), version 1.2.0 (commit a8150fa, 2025-11-25), ported to flint. Most of its icons come from the
[Material Icon Theme](https://github.com/material-extensions/vscode-material-icon-theme) (MIT);
`LICENSE.txt` is upstream's file and carries both notices. flint reads only PNGs and `.icons`
files, so every SVG the theme uses is drawn to a 64 px PNG and the Zed theme becomes
`icon-themes/NAME.icons`.

Themes (pick in Settings > File icon theme or with **Select File Icon Theme**, or
`[ui] file_icons = shubham076/modern-material-icons/NAME`):

- `modern-material`: the theme as Zed shows it, for dark color themes.
- `modern-material-light`: for light color themes. Upstream ships one (dark) Zed theme; this one
  uses upstream's `*_light.svg` icons where there is one (10 of them: bun, circleci, next, openapi,
  pnpm, toml and the intellij and jinja folders), and `tools/light.py` darkens the icons still too
  pale for a light ground (136) into `icon-themes/png-light/`.

Each names the other as its `pair`, so a saved choice follows the color theme between dark and light.

595 icons and 863 mappings per theme. Differences from the Zed theme: the default file icon is
upstream's `document.svg` (the Zed JSON names none); the `less` and `wat` suffixes, which the JSON
points at icons it never defines, get upstream's `less.svg` and `webassembly.svg`; two SVGs that are
not square (`looker`, `gradle-kts-icon2`) are centred in a square instead of stretched.

Regenerate (macOS, needs `swiftc`, Pillow and numpy):

    git clone --depth 1 https://github.com/JosMiguelMM/icons-modern-material /tmp/icons-modern-material
    python3 tools/port.py /tmp/icons-modern-material

Installed by a symlink: `~/.flint/extensions/shubham076/modern-material-icons` -> this folder.
