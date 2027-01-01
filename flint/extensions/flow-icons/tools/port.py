#!/usr/bin/env python3
"""Port Flow Icons for Zed (github.com/BenjaminHalko/flow-icons-zed) to a rhun icon-theme extension.

rhun reads PNGs and its own `.icons` INI (docs/extensions/v1.1.md "File icon themes"), not SVG
or Zed's icon-theme JSON, so every SVG of every variant is drawn to a 64 px PNG with AppKit
(tools/svg2png.swift) and each Zed theme becomes icon-themes/VARIANT.icons:

  Zed file_icons             -> [icons] (default -> file)
  Zed file_stems (full name) -> [files]
  Zed file_suffixes          -> [extensions]   (rhun picks the longest suffix, as Zed does)
  Zed named_directory_icons  -> [folders] / [folders_open]
  Zed directory_icons        -> folder / folder_open

rhun matches names ignoring case, so Zed's case variants (src, Src, SRC) collapse to one line.

usage: tools/port.py /path/to/flow-icons-zed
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


def svg2png_tool():
    exe = os.path.join(HERE, '.svg2png')
    src = os.path.join(HERE, 'svg2png.swift')
    if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
        subprocess.run(['swiftc', '-O', src, '-o', exe], check=True)
    return exe


def variant_of(path):
    return os.path.basename(os.path.dirname(path))  # ./icons/deep-light/x.svg -> deep-light


def stem(path):
    return os.path.splitext(os.path.basename(path))[0]


def dedupe(pairs):
    """[(key, value)] with the first of keys equal ignoring case, sorted for stable diffs."""
    seen = {}
    for k, v in pairs:
        seen.setdefault(k.lower(), (k, v))
    return sorted(seen.values(), key=lambda kv: kv[0].lower())


def main(src):
    data = json.load(open(os.path.join(src, 'icon_themes/flow-icons.json'), encoding='utf-8'))
    themes_dir = os.path.join(ROOT, 'icon-themes')
    png_dir = os.path.join(themes_dir, 'png')
    shutil.rmtree(themes_dir, ignore_errors=True)
    os.makedirs(png_dir)

    jobs = {}  # svg path -> png path relative to icon-themes/
    for t in data['themes']:
        file_icons = {name: v['path'] for name, v in t['file_icons'].items()}
        variant = variant_of(file_icons['default'])
        icons = {}  # rhun icon name -> png

        def icon(svg, name=None):
            name = name or stem(svg)
            rel = 'png/%s/%s.png' % (variant, stem(svg))
            jobs[svg] = rel
            icons.setdefault(name, rel)
            return name

        lines = ['# Flow Icons, ported from flow-icons-zed by tools/port.py; do not edit by hand',
                 'title = ' + t['name'], 'fallback = default',
                 # rhun lists a theme only under a color theme of its kind, and uses its pair
                 # in its place under the other kind
                 'kind = ' + t['appearance'],
                 'pair = ' + (variant[:-6] if variant.endswith('-light') else variant + '-light'),
                 '[icons]']
        file_names = {n: icon(p, 'file' if n == 'default' else n) for n, p in file_icons.items()}
        icon(t['directory_icons']['collapsed'], 'folder')
        icon(t['directory_icons']['expanded'], 'folder_open')
        folders = dedupe((k, v['collapsed']) for k, v in t['named_directory_icons'].items())
        folders_open = dedupe((k, v['expanded']) for k, v in t['named_directory_icons'].items())
        folders = [(k, icon(v)) for k, v in folders]
        folders_open = [(k, icon(v)) for k, v in folders_open]
        lines += ['%s = %s' % kv for kv in icons.items()]
        lines.append('[files]')
        lines += ['%s = %s' % (k, file_names[v]) for k, v in dedupe(t['file_stems'].items())]
        lines.append('[extensions]')
        lines += ['%s = %s' % (k, file_names[v]) for k, v in dedupe(t['file_suffixes'].items())]
        lines.append('[folders]')
        lines += ['%s = %s' % kv for kv in folders]
        lines.append('[folders_open]')
        lines += ['%s = %s' % kv for kv in folders_open]
        with open(os.path.join(themes_dir, variant + '.icons'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        maps = len(lines) - 4 - len(icons) - 4
        print('%-12s %-20s %4d icons %5d mappings' % (variant, t['name'], len(icons), maps))

    for rel in set(jobs.values()):
        os.makedirs(os.path.join(themes_dir, os.path.dirname(rel)), exist_ok=True)
    feed = ''.join('%s\t%s\n' % (os.path.join(src, svg), os.path.join(themes_dir, rel))
                   for svg, rel in sorted(jobs.items()))
    subprocess.run([svg2png_tool(), str(SIZE)], input=feed, text=True, check=True)
    shutil.copy(os.path.join(src, 'LICENSE.txt'), os.path.join(ROOT, 'LICENSE.txt'))
    print('%d PNGs' % len(jobs))
    light_icons.run(ROOT)   # darker copies of the icons too pale for a light theme (tools/light.py)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
