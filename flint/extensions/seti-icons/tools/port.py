#!/usr/bin/env python3
"""Port Seti (github.com/jesseweed/seti-ui, as VS Code ships it) to a flint icon-theme extension.

Seti's file icons are a glyph font plus a colour per icon. flint reads PNGs and its own `.icons`
INI (docs/extensions/v1.1.md "File icon themes"), not fonts or VS Code icon-theme JSON, so every
icon definition the theme uses (a glyph and a colour) is drawn to a 64 px PNG with Pillow, straight
from the font VS Code draws them with, and the JSON becomes icon-themes/seti.icons and
seti-light.icons:

  iconDefinitions         -> [icons] (fontCharacter drawn in fontColor; `file` from the JSON's file)
  fileNames               -> [files]
  fileExtensions          -> [extensions]   (both take the longest suffix)
  languageIds             -> [languages]    (only ids naming one of flint's grammars)
  "light" overrides       -> the light theme: Seti's own darker colour for each icon

Seti has no folder icons, so the themes name none and flint draws its own folders.
Both VS Code and flint match names ignoring case. Names with a folder in them (a/b.txt) are left out.

usage: tools/port.py SRC   (needs Pillow and numpy)
SRC holds three files: vs-seti-icon-theme.json and seti.woff from VS Code's
extensions/theme-seti/icons/, and seti-ui's LICENSE.md (README.md has the commands).
"""
import json
import os
import shutil
import sys

from PIL import Image, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import light as light_icons  # noqa: E402

NAME = 'Seti'
JSON = 'vs-seti-icon-theme.json'
FONT = 'seti.woff'
LICENSE = 'LICENSE.md'
# (theme file, title, take the JSON's light overrides, kind, pair)
THEMES = (('seti', 'Seti', False, 'dark', 'seti-light'),
          ('seti-light', 'Seti (Light)', True, 'light', 'seti'))

SIZE = 64
# The font's em is 1000 units and a typical glyph fills about 0.6 of it (VS Code draws the font at
# 150% of the text size for the same reason). An em of EM px makes that glyph about 0.75 of the PNG.
EM = 78
MARGIN = 1     # px kept clear around the widest glyphs, which are shrunk to fit
OVER = 4       # drawn this many times larger, then reduced
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SECTIONS = ('fileExtensions', 'fileNames', 'languageIds')
RESERVED = ('file', 'folder', 'folder_open')

# flint's built-in grammars (docs/guide.md "Languages"), for VS Code language ids that name one
FLINT_LANGS = '''Ada Apache AppleScript AsciiDoc Assembly Astro AWK Batch BibTeX Blade C C# C++ Clojure CMake
COBOL Crontab Crystal CSS CUDA CUE D Dart Dhall Diff Dockerfile dotenv EJS Elixir Elm ERB Erlang F# Fish
Fortran Gleam GLSL Go GraphQL Graphviz Groovy HAML Handlebars Haskell Haxe HCL HTML HTTP Idris Ignore INI
Janet Java JavaScript Jinja JSON Jsonnet Julia Just KDL Kotlin LaTeX Lean Liquid Lua Makefile Markdown
MATLAB Mermaid Meson Mojo Nginx Nim Ninja Nix Objective-C OCaml Odin Org Pascal Perl PHP Pkl PlantUML
PowerShell Prisma Prolog Properties Pug Puppet PureScript Python R Raku Razor Rego RON Ruby Rust Scala
Shell Slim Solidity SQL Starlark Swift Tcl Thrift TOML Twig TypeScript Typst V Vala Verilog VHDL
Zig XML YAML'''.split()
LANG_ALIASES = {
    'shellscript': 'Shell', 'csharp': 'C#', 'cpp': 'C++', 'fsharp': 'F#', 'bat': 'Batch',
    'objective-c': 'Objective-C', 'git-commit': 'Git Commit', 'cuda-cpp': 'CUDA', 'jade': 'Pug',
    'dockercompose': None,
}


def flint_lang(vscode_id):
    if vscode_id in LANG_ALIASES:
        return LANG_ALIASES[vscode_id]
    for name in FLINT_LANGS:
        if name.lower() == vscode_id.lower():
            return name
    return None


def plain(key):
    return key and '/' not in key and '=' not in key and key[0] not in '#;[' and key == key.strip()


def dedupe(pairs):
    """[(key, value)] with the first of keys equal ignoring case, sorted for stable diffs."""
    seen = {}
    for k, v in pairs:
        if plain(k):
            seen.setdefault(k.lower(), (k, v))
    return sorted(seen.values(), key=lambda kv: kv[0].lower())


def theme(data, light):
    over = data.get('light', {}) if light else {}
    t = {s: dict(data.get(s, {})) for s in SECTIONS}
    for s in SECTIONS:
        t[s].update(over.get(s, {}))
    t['file'] = over.get('file') or data.get('file')
    return t


class Glyphs:
    """Draws one character of the font in one colour, as a SIZE px RGBA image."""

    def __init__(self, path):
        self.font = ImageFont.truetype(path, EM * OVER)
        self.masks = {}

    def mask(self, char):
        if char not in self.masks:
            big = SIZE * OVER
            ink = self.font.getmask(char, mode='L')
            box = ink.getbbox()
            if box is None:
                raise SystemExit('the font has no glyph for U+%04X' % ord(char))
            glyph = Image.frombytes('L', ink.size, bytes(ink)).crop(box)
            # where the font puts the ink, about the middle of the glyph's em box
            left, top = self.font.getbbox(char)[:2]
            cx = left + box[0] + glyph.width / 2 - self.font.getlength(char) / 2
            cy = top + box[1] + glyph.height / 2 - EM * OVER / 2
            room = big - 2 * MARGIN * OVER
            fit = min(1.0, room / glyph.width, room / glyph.height)
            if fit < 1.0:    # a glyph wider than the picture
                glyph = glyph.resize((max(1, round(glyph.width * fit)), max(1, round(glyph.height * fit))),
                                     Image.LANCZOS)
                cx, cy = cx * fit, cy * fit
            x = round(big / 2 + cx - glyph.width / 2)
            y = round(big / 2 + cy - glyph.height / 2)
            x = min(max(x, MARGIN * OVER), big - MARGIN * OVER - glyph.width)
            y = min(max(y, MARGIN * OVER), big - MARGIN * OVER - glyph.height)
            sheet = Image.new('L', (big, big), 0)
            sheet.paste(glyph, (x, y))
            self.masks[char] = sheet.resize((SIZE, SIZE), Image.LANCZOS)
        return self.masks[char]

    def draw(self, char, color, out):
        rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
        img = Image.new('RGBA', (SIZE, SIZE), rgb + (0,))
        img.putalpha(self.mask(char))
        img.save(out, optimize=True)


def main(src):
    themes_dir = os.path.join(ROOT, 'icon-themes')
    shutil.rmtree(themes_dir, ignore_errors=True)
    os.makedirs(os.path.join(themes_dir, 'png'))
    data = json.load(open(os.path.join(src, JSON), encoding='utf-8'))
    defs = data['iconDefinitions']
    glyphs = Glyphs(os.path.join(src, FONT))

    drawn = {}   # definition -> png path relative to icon-themes/
    for variant, title, light, kind, pair in THEMES:
        t = theme(data, light)
        # a definition without a colour is drawn in the text colour by VS Code: the file icon's here
        plain_color = defs[t['file']]['fontColor']
        used = {}  # flint icon name -> png

        def icon(defname, name=None):
            d = defs.get(defname)
            if d is None:
                return None
            color = d.get('fontColor')
            key = defname if color else defname + ('_light' if light else '')
            if key not in drawn:
                drawn[key] = 'png/%s.png' % key.lstrip('_')
                char = chr(int(d['fontCharacter'].lstrip('\\'), 16))
                glyphs.draw(char, color or plain_color, os.path.join(themes_dir, drawn[key]))
            if name is None:
                # the same names in both themes: json, not json_light
                name = defname.lstrip('_')
                if light and name.endswith('_light'):
                    name = name[:-len('_light')]
                if name in RESERVED:
                    name += '_'
            used.setdefault(name, drawn[key])
            return name

        def rows(section, key=lambda k: k):
            out = [(key(k), icon(v)) for k, v in sorted(t[section].items())]
            return dedupe((k, v) for k, v in out if k and v)

        icon(t['file'], 'file')
        files = rows('fileNames')
        exts = rows('fileExtensions')
        langs = rows('languageIds', flint_lang)

        lines = ['# %s, ported by tools/port.py; do not edit by hand' % NAME,
                 'title = ' + title, 'fallback = default',
                 # flint lists a theme only under a color theme of its kind, and uses its pair
                 # in its place under the other kind
                 'kind = ' + kind, 'pair = ' + pair, '[icons]']
        lines += ['%s = %s' % kv for kv in used.items()]
        for name, section in (('files', files), ('extensions', exts), ('languages', langs)):
            lines.append('[%s]' % name)
            lines += ['%s = %s' % kv for kv in section]
        out = os.path.join(themes_dir, variant + '.icons')
        with open(out, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        maps = len(files) + len(exts) + len(langs)
        print('%-16s %4d icons %5d mappings %4d KB' % (variant, len(used), maps,
                                                       os.path.getsize(out) // 1024))

    shutil.copy(os.path.join(src, LICENSE), os.path.join(ROOT, 'LICENSE.txt'))
    os.chmod(os.path.join(ROOT, 'LICENSE.txt'), 0o644)
    print('%d PNGs' % len(drawn))
    light_icons.run(ROOT)   # darker copies of the icons too pale for a light theme (tools/light.py)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
