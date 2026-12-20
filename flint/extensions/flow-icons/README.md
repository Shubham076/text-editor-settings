# Flow Icons for rhun

[Flow Icons](https://flow-icons.pages.dev) ported from the Zed extension
[BenjaminHalko/flow-icons-zed](https://github.com/BenjaminHalko/flow-icons-zed) (commit 3609aa9,
2026-10-16), free base set. rhun reads only PNGs and `.icons` files, so every SVG is drawn to a
64 px PNG and each Zed theme becomes `icon-themes/VARIANT.icons`.

Themes (pick in Settings > File icon theme or with **Select File Icon Theme**, or `[ui] file_icons = shubham076/flow-icons/VARIANT`):
`deep`, `deep-light`, `dim`, `dim-light`, `dawn`, `dawn-light`, `you`, `you-light`.

Each theme says whether it is dark or light (`kind`) and names its counterpart (`pair`): rhun lists
only the variants for the current color theme, and a saved choice switches to its counterpart
when the color theme changes between dark and light.

Each theme has 926 icons, above rhun's original cap of 512 per theme; rhun-personal raises
the per-theme caps to 2048 icons, 16384 mappings and 1 MB (`src/app/iconth.s`).

Regenerate (macOS, needs `swiftc`):

    git clone --depth 1 https://github.com/BenjaminHalko/flow-icons-zed /tmp/flow-icons-zed
    python3 tools/port.py /tmp/flow-icons-zed

Installed by a symlink: `~/.config/flint/extensions/shubham076/flow-icons` -> this folder.
