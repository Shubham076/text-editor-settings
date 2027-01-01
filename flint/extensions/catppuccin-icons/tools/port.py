#!/usr/bin/env python3
"""Port Catppuccin Icons for Zed (github.com/catppuccin/zed-icons) to a flint icon-theme extension.

flint reads PNGs and its own `.icons` INI (docs/extensions/v1.1.md "File icon themes"), not SVG
or Zed's icon-theme JSON, so every SVG of the four flavors is drawn to a 64 px PNG with AppKit
(tools/svg2png.swift) and each Zed theme becomes icon-themes/FLAVOR.icons:

  icons/FLAVOR/_file.svg      -> file (Zed's JSON names no default file icon)
  Zed file_icons              -> [icons]
  Zed file_stems              -> [files]
  Zed file_suffixes           -> [extensions], and [files] too: Zed also matches a suffix against
                                 the whole name (Dockerfile, Makefile), flint's [extensions] only
                                 after a dot
  Zed named_directory_icons   -> [folders] / [folders_open]
  Zed directory_icons         -> folder / folder_open

The Monochrome themes are left out. Latte is the light theme; the three dark flavors name it as
their pair, and Latte names Mocha.

usage: tools/port.py /path/to/zed-icons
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
PAIR = {'latte': 'mocha', 'frappe': 'latte', 'macchiato': 'latte', 'mocha': 'latte'}


def svg2png_tool():
    exe = os.path.join(HERE, '.svg2png')
    src = os.path.join(HERE, 'svg2png.swift')
    if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
        subprocess.run(['swiftc', '-O', src, '-o', exe], check=True)
    return exe


def stem(path):
    return os.path.splitext(os.path.basename(path))[0]


def dedupe(pairs):
    """[(key, value)] with the first of keys equal ignoring case, sorted for stable diffs."""
    seen = {}
    for k, v in pairs:
        seen.setdefault(k.lower(), (k, v))
    return sorted(seen.values(), key=lambda kv: kv[0].lower())


def main(src):
    data = json.load(open(os.path.join(src, 'icon_themes/catppuccin-icons.json'), encoding='utf-8'))
    themes_dir = os.path.join(ROOT, 'icon-themes')
    shutil.rmtree(themes_dir, ignore_errors=True)
    os.makedirs(themes_dir)

    jobs = {}  # svg path -> png path relative to icon-themes/
    for t in data['themes']:
        variant = os.path.basename(os.path.dirname(t['directory_icons']['collapsed']))
        if variant not in PAIR:
            continue
        icons = {}  # flint icon name -> png

        def icon(svg, name=None):
            name = name or stem(svg)
            rel = 'png/%s/%s.png' % (variant, stem(svg))
            jobs[svg] = rel
            icons.setdefault(name, rel)
            return name

        icon('./icons/%s/_file.svg' % variant, 'file')
        icon(t['directory_icons']['collapsed'], 'folder')
        icon(t['directory_icons']['expanded'], 'folder_open')
        names = {n: icon(v['path'], n) for n, v in t['file_icons'].items()}
        folders = [(k, icon(v['collapsed'])) for k, v in dedupe(t['named_directory_icons'].items())]
        folders_open = [(k, icon(v['expanded'])) for k, v in dedupe(t['named_directory_icons'].items())]
        files = dedupe(list(t['file_stems'].items()) + list(t['file_suffixes'].items()))
        exts = dedupe(t['file_suffixes'].items())

        lines = ['# Catppuccin Icons, ported from catppuccin/zed-icons by tools/port.py; do not edit by hand',
                 'title = ' + t['name'], 'fallback = default',
                 # flint lists a theme only under a color theme of its kind, and uses its pair
                 # in its place under the other kind
                 'kind = ' + t['appearance'], 'pair = ' + PAIR[variant], '[icons]']
        lines += ['%s = %s' % kv for kv in icons.items()]
        lines.append('[files]')
        lines += ['%s = %s' % (k, names[v]) for k, v in files]
        lines.append('[extensions]')
        lines += ['%s = %s' % (k, names[v]) for k, v in exts]
        lines.append('[folders]')
        lines += ['%s = %s' % kv for kv in folders]
        lines.append('[folders_open]')
        lines += ['%s = %s' % kv for kv in folders_open]
        with open(os.path.join(themes_dir, variant + '.icons'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        maps = len(files) + len(exts) + len(folders) + len(folders_open)
        print('%-10s %-22s %4d icons %5d mappings' % (variant, t['name'], len(icons), maps))

    for rel in set(jobs.values()):
        os.makedirs(os.path.join(themes_dir, os.path.dirname(rel)), exist_ok=True)
    feed = ''.join('%s\t%s\n' % (os.path.join(src, svg), os.path.join(themes_dir, rel))
                   for svg, rel in sorted(jobs.items()))
    subprocess.run([svg2png_tool(), str(SIZE)], input=feed, text=True, check=True)
    shutil.copy(os.path.join(src, 'LICENSE'), os.path.join(ROOT, 'LICENSE.txt'))
    print('%d PNGs' % len(jobs))
    light_icons.run(ROOT)   # darker copies of the icons too pale for a light theme (tools/light.py)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
