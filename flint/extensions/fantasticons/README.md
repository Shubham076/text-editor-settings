# FantastIcons for flint

[FantastIcons](https://github.com/caiolandgraf/fantasticons-zed) by Caio Landgraf (MIT), the Zed
extension `fantasticons-icons-theme` version 1.0.0 (commit 34e6b68, 2025-11-21), ported to flint:
every SVG it uses drawn to a 64 px PNG, and its `icon_themes/fantasticons-icon-theme.json` turned
into flint `.icons` files.

Upstream has one set of icons, so it is offered twice (pick in Settings > File icon theme, or
`[ui] file_icons = shubham076/fantasticons/fantasticons`):

- `fantasticons`: FantastIcons, for dark color themes
- `fantasticons-light`: FantastIcons (Light), for light color themes; the same set with the 126
  icons too pale for a light ground redrawn darker (`tools/light.py`, into `icon-themes/png-light/`)

The two are paired, so naming either one shows the right one under a color theme of the other kind.

726 icons and 2615 mappings per theme (777 file names, 678 extensions, 580 folders, each with an
open icon).

Differences from upstream:

- Six icons the theme JSON names have no SVG in the repository (`avi`, `bsconfig`, `composer`,
  `error`, `txt`, `windi`), and a few names map to icons the JSON never defines; those lines are
  left out, and such files show the default icon, as they do in Zed.
- Three SVGs are corrected before drawing, because AppKit draws them differently from a browser
  (`FIXUPS` in `tools/port.py`): `bithound`, `folder_docker`, `folder_docker_open`.
- The folders are upstream's dark grey (`#45403d`), which is quiet on a very dark ground.

Regenerate (macOS, needs `swiftc`, and Pillow + numpy for `tools/light.py`):

    git clone --depth 1 https://github.com/caiolandgraf/fantasticons-zed /tmp/fantasticons-zed
    python3 tools/port.py /tmp/fantasticons-zed

Installed by a symlink: `~/.flint/extensions/shubham076/fantasticons` -> this folder.
