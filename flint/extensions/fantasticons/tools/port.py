#!/usr/bin/env python3
"""Port FantastIcons for Zed (github.com/caiolandgraf/fantasticons-zed) to a flint icon-theme extension.

flint reads PNGs and its own `.icons` INI (docs/extensions/v1.1.md "File icon themes"), not SVG
or Zed's icon-theme JSON, so every SVG the theme uses is drawn to a 64 px PNG with AppKit
(tools/svg2png.swift) and the Zed theme becomes icon-themes/NAME.icons:

  Zed file_icons             -> [icons] (default -> file)
  Zed file_stems (full name) -> [files]
  Zed file_suffixes          -> [extensions]   (flint picks the longest suffix, as Zed does)
  Zed named_directory_icons  -> [folders] / [folders_open]
  Zed directory_icons        -> folder / folder_open

flint matches names ignoring case, so Zed's case variants (src, Src, SRC) collapse to one line.
Upstream names a few icons whose SVG it does not ship, and maps a few names to icons it does not
define; those lines are left out (the file then shows the default icon, as it does in Zed).

FantastIcons has one set of icons, so it is written twice: fantasticons (kind = dark) and
fantasticons-light (kind = light), the second with its pale icons darkened by tools/light.py.

usage: tools/port.py /path/to/fantasticons-zed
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

JSON = 'icon_themes/fantasticons-icon-theme.json'
LICENSE = 'LICENSE'
# (theme file, title, kind, pair)
THEMES = (('fantasticons', 'FantastIcons', 'dark', 'fantasticons-light'),
          ('fantasticons-light', 'FantastIcons (Light)', 'light', 'fantasticons'))

SIZE = 64
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RESERVED = ('file', 'folder', 'folder_open')

# SVGs AppKit draws differently from a browser, rewritten (in a temporary copy) before drawing:
# (pattern, replacement) pairs for re.sub
FIXUPS = {
    # the root's fill-opacity .05 is overridden by the group's fill-opacity 1; AppKit multiplies them
    'bithound.svg': [(r'<svg\s+fill-opacity="\.05"', '<svg')],
    # a rect clipped to the whale already drawn by the path before it (in the open folder the
    # clipPath's <use> names an id the file lacks, so a browser clips it away entirely); AppKit
    # gets the clip wrong and fills past the whale, or the whole icon
    'folder_docker.svg': [(r'<rect id="SVGID_3_"[^>]*/>', '')],
    'folder_docker_open.svg': [(r'<rect id="SVGID_3_"[^>]*/>', '')],
}


def svg2png_tool():
    exe = os.path.join(HERE, '.svg2png')
    src = os.path.join(HERE, 'svg2png.swift')
    if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
        subprocess.run(['swiftc', '-O', src, '-o', exe], check=True)
    return exe


def stem(path):
    return os.path.splitext(os.path.basename(path))[0]


def plain(key):
    return key and '/' not in key and '=' not in key and key[0] not in '#;[' and key == key.strip()


def dedupe(pairs):
    """[(key, value)] with the first of keys equal ignoring case, sorted for stable diffs."""
    seen = {}
    for k, v in pairs:
        if plain(k) and v:
            seen.setdefault(k.lower(), (k, v))
    return sorted(seen.values(), key=lambda kv: kv[0].lower())


def main(src):
    data = json.load(open(os.path.join(src, JSON), encoding='utf-8'))
    t = data['themes'][0]
    themes_dir = os.path.join(ROOT, 'icon-themes')
    shutil.rmtree(themes_dir, ignore_errors=True)
    os.makedirs(os.path.join(themes_dir, 'png'))

    jobs = {}    # svg path (relative to src) -> png path relative to icon-themes/
    icons = {}   # flint icon name -> png
    skipped = set()

    def icon(svg, name=None):
        svg = os.path.normpath(svg)
        if not os.path.isfile(os.path.join(src, svg)):
            skipped.add(svg)
            return None
        if name is None:
            name = stem(svg)
            if name in RESERVED:   # folder.svg / folder_open.svg named by a mapping
                name += '_'
        jobs[svg] = 'png/%s.png' % stem(svg)
        icons.setdefault(name, jobs[svg])
        return name

    file_names = {n: icon(v['path'], 'file' if n == 'default' else n)
                  for n, v in t['file_icons'].items()}
    icon(t['directory_icons']['collapsed'], 'folder')
    icon(t['directory_icons']['expanded'], 'folder_open')
    named = t['named_directory_icons']
    folders = dedupe((k, icon(v['collapsed'])) for k, v in sorted(named.items()))
    folders_open = dedupe((k, icon(v['expanded'])) for k, v in sorted(named.items()))
    files = dedupe((k, file_names.get(v)) for k, v in t['file_stems'].items())
    exts = dedupe((k, file_names.get(v)) for k, v in t['file_suffixes'].items())
    maps = len(files) + len(exts) + len(folders) + len(folders_open)

    for variant, title, kind, pair in THEMES:
        lines = ['# FantastIcons, ported from fantasticons-zed by tools/port.py; do not edit by hand',
                 'title = ' + title, 'fallback = default',
                 # flint lists a theme only under a color theme of its kind, and uses its pair
                 # in its place under the other kind
                 'kind = ' + kind, 'pair = ' + pair, '[icons]']
        lines += ['%s = %s' % kv for kv in icons.items()]
        for name, section in (('files', files), ('extensions', exts),
                              ('folders', folders), ('folders_open', folders_open)):
            lines.append('[%s]' % name)
            lines += ['%s = %s' % kv for kv in section]
        out = os.path.join(themes_dir, variant + '.icons')
        with open(out, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        print('%-20s %4d icons %5d mappings %4d KB' % (variant, len(icons), maps,
                                                       os.path.getsize(out) // 1024))

    with tempfile.TemporaryDirectory() as tmp:
        def source(svg):
            fixes = FIXUPS.get(os.path.basename(svg))
            if not fixes:
                return os.path.join(src, svg)
            text = open(os.path.join(src, svg), encoding='utf-8').read()
            for pattern, repl in fixes:
                text, n = re.subn(pattern, repl, text)
                if n != 1:
                    sys.exit('%s: fixup %r matched %d times; upstream changed' % (svg, pattern, n))
            fixed = os.path.join(tmp, os.path.basename(svg))
            with open(fixed, 'w', encoding='utf-8') as f:
                f.write(text)
            return fixed

        feed = ''.join('%s\t%s\n' % (source(svg), os.path.join(themes_dir, rel))
                       for svg, rel in sorted(jobs.items()))
        subprocess.run([svg2png_tool(), str(SIZE)], input=feed, text=True, check=True)
    shutil.copy(os.path.join(src, LICENSE), os.path.join(ROOT, 'LICENSE.txt'))
    print('%d PNGs; %d icons upstream names but does not ship: %s'
          % (len(set(jobs.values())), len(skipped), ' '.join(sorted(stem(s) for s in skipped))))
    light_icons.run(ROOT)   # darker copies of the icons too pale for a light theme (tools/light.py)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
