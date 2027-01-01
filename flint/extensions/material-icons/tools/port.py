#!/usr/bin/env python3
"""Port the Material Icon Theme for VS Code (github.com/material-extensions/vscode-material-icon-theme)
to a rhun icon-theme extension.

rhun reads PNGs and its own `.icons` INI (docs/extensions/v1.1.md "File icon themes"), not SVG or
VS Code icon-theme JSON, so every SVG the theme uses is drawn to a 64 px PNG with AppKit
(tools/svg2png.swift), and dist/material-icons.json becomes two themes:

  material        the theme as VS Code shows it on a dark color theme
  material-light  with the JSON's "light" overrides (the *_light icons)

  iconDefinitions                 -> [icons] (file, folder, folder_open from file/folder/folderExpanded)
  fileNames                       -> [files]
  fileExtensions                  -> [extensions]   (both take the longest suffix)
  languageIds                     -> [languages]    (only ids naming one of rhun's grammars)
  folderNames / folderNamesExpanded -> [folders] / [folders_open]

Both VS Code and rhun match names ignoring case.

usage: tools/port.py /path/to/unpacked-vsix/extension
  (the .vsix from open-vsx.org/extension/PKief/material-icon-theme, unzipped; the GitHub
  repository holds only the generator, not the built JSON)
"""
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import light as light_icons  # noqa: E402

SIZE = 64
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# rhun's built-in grammars (docs/guide.md "Languages"), for VS Code language ids that name one
RHUN_LANGS = '''Ada Apache AppleScript AsciiDoc Assembly Astro AWK Batch BibTeX Blade C C# C++ Clojure CMake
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
    'vb': 'Visual Basic', 'capnb': "Cap'n Proto", 'dockercompose': None, 'ignore': 'Ignore',
    'git': None, 'gitattributes': 'Git attributes', 'jade': None, 'latex': 'LaTeX',
    'properties': 'Properties', 'ini': 'INI', 'makefile': 'Makefile', 'dockerfile': 'Dockerfile',
}


def svg2png_tool():
    exe = os.path.join(HERE, '.svg2png')
    src = os.path.join(HERE, 'svg2png.swift')
    if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
        subprocess.run(['swiftc', '-O', src, '-o', exe], check=True)
    return exe


def rhun_lang(vscode_id):
    if vscode_id in LANG_ALIASES:
        return LANG_ALIASES[vscode_id]
    for name in RHUN_LANGS:
        if name.lower() == vscode_id.lower():
            return name
    return None


def dedupe(pairs):
    """[(key, value)] with the first of keys equal ignoring case, sorted for stable diffs."""
    seen = {}
    for k, v in pairs:
        seen.setdefault(k.lower(), (k, v))
    return sorted(seen.values(), key=lambda kv: kv[0].lower())


def theme(data, light):
    sections = ('fileExtensions', 'fileNames', 'languageIds', 'folderNames', 'folderNamesExpanded')
    merged = {s: dict(data.get(s, {})) for s in sections}
    if light:
        for s in sections:
            merged[s].update(data.get('light', {}).get(s, {}))
    for k in ('file', 'folder', 'folderExpanded'):
        merged[k] = data['light'].get(k, data[k]) if light else data[k]
    return merged


def main(src):
    data = json.load(open(os.path.join(src, 'dist/material-icons.json'), encoding='utf-8'))
    defs = data['iconDefinitions']
    themes_dir = os.path.join(ROOT, 'icon-themes')
    shutil.rmtree(themes_dir, ignore_errors=True)
    os.makedirs(os.path.join(themes_dir, 'png'))

    jobs = {}  # svg path -> png path relative to icon-themes/
    for variant, title, light in (('material', 'Material', False), ('material-light', 'Material (Light)', True)):
        t = theme(data, light)
        used = {}  # rhun icon name -> png

        def icon(defname, name=None):
            svg = os.path.normpath(os.path.join(src, 'dist', defs[defname]['iconPath']))
            rel = 'png/' + os.path.splitext(os.path.basename(svg))[0] + '.png'
            jobs[svg] = rel
            used.setdefault(name or defname, rel)
            return name or defname

        icon(t['file'], 'file')
        icon(t['folder'], 'folder')
        icon(t['folderExpanded'], 'folder_open')
        files = [(k, icon(v)) for k, v in dedupe(t['fileNames'].items())]
        exts = [(k, icon(v)) for k, v in dedupe(t['fileExtensions'].items())]
        langs = [(rhun_lang(k), icon(v)) for k, v in sorted(t['languageIds'].items()) if rhun_lang(k)]
        langs = dedupe(langs)
        folders = [(k, icon(v)) for k, v in dedupe(t['folderNames'].items())]
        folders_open = [(k, icon(v)) for k, v in dedupe(t['folderNamesExpanded'].items())]

        lines = ['# Material Icon Theme, ported by tools/port.py; do not edit by hand',
                 'title = ' + title, 'fallback = default',
                 # rhun lists a theme only under a color theme of its kind, and uses its pair
                 # in its place under the other kind
                 'kind = ' + ('light' if light else 'dark'),
                 'pair = ' + ('material' if light else 'material-light'),
                 '[icons]']
        lines += ['%s = %s' % kv for kv in used.items()]
        for name, rows in (('files', files), ('extensions', exts), ('languages', langs),
                           ('folders', folders), ('folders_open', folders_open)):
            lines.append('[%s]' % name)
            lines += ['%s = %s' % kv for kv in rows]
        with open(os.path.join(themes_dir, variant + '.icons'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        maps = len(files) + len(exts) + len(langs) + len(folders) + len(folders_open)
        print('%-15s %4d icons %5d mappings %4d KB' % (variant, len(used), maps,
              os.path.getsize(os.path.join(themes_dir, variant + '.icons')) // 1024))

    feed = ''.join('%s\t%s\n' % (svg, os.path.join(themes_dir, rel)) for svg, rel in sorted(jobs.items()))
    subprocess.run([svg2png_tool(), str(SIZE)], input=feed, text=True, check=True)
    shutil.copy(os.path.join(src, 'LICENSE.txt'), os.path.join(ROOT, 'LICENSE.txt'))
    print('%d PNGs' % len(jobs))
    light_icons.run(ROOT)   # darker copies of the icons too pale for a light theme (tools/light.py)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
