#!/usr/bin/env python3
"""Port Bearded Icons (github.com/BeardedBear/bearded-icons) to a flint icon-theme extension.

flint reads PNGs and its own `.icons` INI (docs/extensions/v1.1.md "File icon themes"), not SVG or
VS Code icon-theme JSON, so every SVG the theme uses is drawn to a 64 px PNG with AppKit
(tools/svg2png.swift), and each VS Code theme becomes icon-themes/NAME.icons:

  iconDefinitions                   -> [icons] (file, folder, folder_open from file/folder/folderExpanded;
                                       a theme without folderExpanded shows folder for both)
  fileNames                         -> [files]
  fileExtensions                    -> [extensions]   (both take the longest suffix)
  languageIds                       -> [languages]    (only ids naming one of flint's grammars)
  folderNames / folderNamesExpanded -> [folders] / [folders_open]
  "light" overrides                 -> the light theme, where the JSON has them

Both VS Code and flint match names ignoring case. Names with a folder in them (a/b.txt) are left out.

usage: tools/port.py /path/to/unpacked-vsix/extension
  (the .vsix from open-vsx.org/extension/BeardedBear/beardedicons, unzipped; the GitHub
  repository holds only the generator, not the built JSON)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import light as light_icons  # noqa: E402

NAME = 'Bearded Icons'
LICENSE = 'LICENSE.txt'
J = 'icons.json'
# (theme file, title, VS Code JSON, take the JSON's light overrides, kind, pair)
# the JSON's light overrides change only the plain file icon; tools/light.py darkens the rest
THEMES = (('bearded-icons', 'Bearded Icons', J, False, 'dark', 'bearded-icons-light'),
          ('bearded-icons-light', 'Bearded Icons (Light)', J, True, 'light', 'bearded-icons'))

SIZE = 64
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SECTIONS = ('fileExtensions', 'fileNames', 'languageIds', 'folderNames', 'folderNamesExpanded')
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
    'objective-c': 'Objective-C', 'git-commit': 'Git Commit', 'ssh_config': 'SSH config',
    'proto': 'Protocol Buffers', 'restructuredtext': 'reStructuredText', 'viml': 'Vim script',
    'vb': 'Visual Basic', 'dockercompose': None, 'git': None, 'jade': None,
    'gitattributes': 'Git attributes',
}


def svg2png_tool():
    exe = os.path.join(HERE, '.svg2png')
    src = os.path.join(HERE, 'svg2png.swift')
    if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
        subprocess.run(['swiftc', '-O', src, '-o', exe], check=True)
    return exe


MASK = re.compile(r'<mask id="([^"]+)" fill="#fff">(.*?)</mask>', re.S)


def crisp(svg, tmp):
    """AppKit draws a mask at the SVG's own 16 px, which leaves a blurred halo at 64 px. A mask
    that is only white shapes is a clip, so it is rewritten as a clipPath in a copy of the SVG.
    AppKit's clipPath ignores the even-odd rule, so where the mask needs it (imagegif, whose
    masked path is an inside stroke in the colour of the fill under it) the masked path is
    left out instead."""
    text = open(svg, encoding='utf-8').read()
    if not MASK.search(text):
        return svg

    def clip(m):
        nonlocal text_drop
        if 'evenodd' in m.group(2):
            text_drop.append(m.group(1))
            return ''
        return '<clipPath id="%s">%s</clipPath>' % (m.group(1), m.group(2))

    text_drop = []
    text = MASK.sub(clip, text)
    for name in text_drop:
        text = re.sub(r'<path[^>]* mask="url\(#%s\)"/>' % re.escape(name), '', text)
    text = text.replace(' mask="url(', ' clip-path="url(')
    out = os.path.join(tmp, os.path.basename(svg))
    with open(out, 'w', encoding='utf-8') as f:
        f.write(text)
    return out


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
    for k in ('file', 'folder', 'folderExpanded'):
        t[k] = over.get(k) or data.get(k)
    return t


def main(src):
    themes_dir = os.path.join(ROOT, 'icon-themes')
    shutil.rmtree(themes_dir, ignore_errors=True)
    os.makedirs(os.path.join(themes_dir, 'png'))

    jobs = {}    # svg path -> png path relative to icon-themes/
    taken = {}   # png path -> svg path
    for variant, title, json_path, light, kind, pair in THEMES:
        json_path = os.path.join(src, json_path)
        data = json.load(open(json_path, encoding='utf-8'))
        defs = data['iconDefinitions']
        t = theme(data, light)
        used = {}  # flint icon name -> png

        def svg_of(defname):
            path = defs.get(defname, {}).get('iconPath')
            if not path and '_light' in defname:   # a light definition left empty: the dark icon
                path = defs.get(defname.replace('_light', '', 1), {}).get('iconPath')
            if not path:
                return None
            path = os.path.normpath(os.path.join(os.path.dirname(json_path), path))
            return path if os.path.exists(path) else None

        def icon(defname, name=None):
            svg = svg_of(defname)
            if svg is None:
                return None
            if svg not in jobs:
                rel = 'png/' + os.path.splitext(os.path.basename(svg))[0] + '.png'
                if taken.get(rel, svg) != svg:   # two folders with a file of this name
                    rel = 'png/%s-%s' % (os.path.basename(os.path.dirname(svg)), os.path.basename(rel))
                taken[rel] = svg
                jobs[svg] = rel
            if name is None:
                name = defname + '_' if defname in RESERVED else defname
            used.setdefault(name, jobs[svg])
            return name

        def rows(section, key=lambda k: k):
            out = [(key(k), icon(v)) for k, v in sorted(t[section].items())]
            return dedupe((k, v) for k, v in out if k and v)

        icon(t['file'], 'file')
        icon(t['folder'], 'folder')
        icon(t['folderExpanded'] or t['folder'], 'folder_open')
        files = rows('fileNames')
        exts = rows('fileExtensions')
        langs = rows('languageIds', flint_lang)
        folders = rows('folderNames')
        if not t['folderNamesExpanded']:
            t['folderNamesExpanded'] = t['folderNames']
        folders_open = rows('folderNamesExpanded')

        lines = ['# %s, ported by tools/port.py; do not edit by hand' % NAME,
                 'title = ' + title, 'fallback = default']
        if kind:
            # flint lists a theme only under a color theme of its kind, and uses its pair
            # in its place under the other kind
            lines += ['kind = ' + kind, 'pair = ' + pair]
        lines.append('[icons]')
        lines += ['%s = %s' % kv for kv in used.items()]
        for name, section in (('files', files), ('extensions', exts), ('languages', langs),
                              ('folders', folders), ('folders_open', folders_open)):
            lines.append('[%s]' % name)
            lines += ['%s = %s' % kv for kv in section]
        out = os.path.join(themes_dir, variant + '.icons')
        with open(out, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        maps = len(files) + len(exts) + len(langs) + len(folders) + len(folders_open)
        print('%-16s %4d icons %5d mappings %4d KB' % (variant, len(used), maps,
                                                       os.path.getsize(out) // 1024))

    with tempfile.TemporaryDirectory() as tmp:
        feed = ''.join('%s\t%s\n' % (crisp(svg, tmp), os.path.join(themes_dir, rel))
                       for svg, rel in sorted(jobs.items()))
        subprocess.run([svg2png_tool(), str(SIZE)], input=feed, text=True, check=True)
    shutil.copy(os.path.join(src, LICENSE), os.path.join(ROOT, 'LICENSE.txt'))
    print('%d PNGs' % len(jobs))
    light_icons.run(ROOT)   # darker copies of the icons too pale for a light theme (tools/light.py)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
