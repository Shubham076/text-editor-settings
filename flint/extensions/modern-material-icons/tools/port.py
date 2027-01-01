#!/usr/bin/env python3
"""Port Icons Modern Material for Zed (github.com/JosMiguelMM/icons-modern-material) to a flint
icon-theme extension.

flint reads PNGs and its own `.icons` INI (docs/extensions/v1.1.md "File icon themes"), not SVG
or Zed's icon-theme JSON, so every SVG the theme uses is drawn to a 64 px PNG with AppKit
(tools/svg2png.swift) and the one Zed theme becomes two:

  modern-material        the theme as Zed shows it
  modern-material-light  the same, with icons/X_light.svg in place of icons/X.svg where upstream
                         has one (the Material Icon Theme's icons for light grounds, which the
                         Zed JSON never names), and the icons still too pale darkened by
                         tools/light.py

  icons/document.svg          -> file (Zed's JSON names no default file icon)
  Zed file_icons              -> [icons]
  Zed file_stems              -> [files]
  Zed file_suffixes           -> [extensions], and [files] too: Zed also matches a suffix against
                                 the whole name (Dockerfile, Makefile), flint's [extensions] only
                                 after a dot
  Zed named_directory_icons   -> [folders] / [folders_open]
  Zed directory_icons         -> folder / folder_open

flint matches names ignoring case, so Zed's case variants collapse to one line. Two suffixes name
icons the JSON never defines (less, wasm); MISSING gives them the SVGs upstream ships for them.

usage: tools/port.py /path/to/icons-modern-material
"""
import json
import os
import shutil
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import light as light_icons  # noqa: E402

SIZE = 64
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
JSON = 'icon_themes/vscode-icons-theme.json'
DEFAULT_FILE = './icons/document.svg'
MISSING = {'less': './icons/less.svg', 'wasm': './icons/webassembly.svg'}
# (theme file, title, kind, pair, use the _light SVGs)
THEMES = (('modern-material', 'Icons Modern Material', 'dark', 'modern-material-light', False),
          ('modern-material-light', 'Icons Modern Material (Light)', 'light', 'modern-material', True))


def svg2png_tool():
    exe = os.path.join(HERE, '.svg2png')
    src = os.path.join(HERE, 'svg2png.swift')
    if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
        subprocess.run(['swiftc', '-O', src, '-o', exe], check=True)
    return exe


def squared(svg, tmp):
    """The SVG to draw: itself, or a copy in tmp with a square viewBox around the picture.

    tools/svg2png.swift stretches every SVG to a square and AppKit cannot size one given in em, so
    a picture that is not square (gradle-kts-icon2 is 800x600) or is sized in em (looker) gets a
    copy whose root has a centred square viewBox and no width or height."""
    text = open(svg, encoding='utf-8').read()
    m = re.search(r'<svg\b[^>]*>', text)
    root = m.group(0)
    attr = {k: v for k, v in re.findall(r'\s(width|height|viewBox)="([^"]*)"', root)}
    try:
        if 'viewBox' in attr:
            x, y, w, h = (float(v) for v in attr['viewBox'].replace(',', ' ').split())
        else:
            x, y, w, h = 0.0, 0.0, float(attr['width']), float(attr['height'])
    except (KeyError, ValueError):
        return svg
    em = any(attr.get(k, '').endswith('em') for k in ('width', 'height'))
    if abs(w - h) < 0.01 * max(w, h) and not em:
        return svg
    side = max(w, h)
    new = re.sub(r'\s(width|height|viewBox)="[^"]*"', '', root)
    new = new[:4] + ' viewBox="%g %g %g %g"' % (x - (side - w) / 2, y - (side - h) / 2, side, side) + new[4:]
    out = os.path.join(tmp, os.path.basename(svg))
    with open(out, 'w', encoding='utf-8') as f:
        f.write(text[:m.start()] + new + text[m.end():])
    print('squared %s (%gx%g)' % (os.path.basename(svg), w, h))
    return out


def stem(path):
    return os.path.splitext(os.path.basename(path))[0]


def dedupe(pairs):
    """[(key, value)] with the first of keys equal ignoring case, sorted for stable diffs."""
    seen = {}
    for k, v in pairs:
        seen.setdefault(k.lower(), (k, v))
    return sorted(seen.values(), key=lambda kv: kv[0].lower())


def main(src):
    t = json.load(open(os.path.join(src, JSON), encoding='utf-8'))['themes'][0]
    themes_dir = os.path.join(ROOT, 'icon-themes')
    shutil.rmtree(themes_dir, ignore_errors=True)
    os.makedirs(os.path.join(themes_dir, 'png'))

    file_icons = {n: v['path'] for n, v in t['file_icons'].items()}
    used = set(t['file_stems'].values()) | set(t['file_suffixes'].values())
    for n in sorted(used - set(file_icons)):
        file_icons[n] = MISSING[n]      # a KeyError here is a new dangling name upstream

    jobs = {}  # svg path -> png path relative to icon-themes/
    for name, title, kind, pair, light in THEMES:
        icons = {}  # flint icon name -> png

        def icon(svg, name=None):
            if light and os.path.exists(os.path.join(src, svg[:-4] + '_light.svg')):
                svg = svg[:-4] + '_light.svg'
            rel = 'png/%s.png' % stem(svg)
            jobs[svg] = rel
            name = name or stem(svg).replace('_light', '')
            if icons.setdefault(name, rel) != rel:
                sys.exit('two icons named %s: %s and %s' % (name, icons[name], rel))
            return name

        icon(DEFAULT_FILE, 'file')
        icon(t['directory_icons']['collapsed'], 'folder')
        icon(t['directory_icons']['expanded'], 'folder_open')
        names = {n: icon(p, n) for n, p in file_icons.items()}
        folders = [(k, icon(v['collapsed'])) for k, v in dedupe(t['named_directory_icons'].items())]
        folders_open = [(k, icon(v['expanded'])) for k, v in dedupe(t['named_directory_icons'].items())]
        files = dedupe(list(t['file_stems'].items()) + list(t['file_suffixes'].items()))
        exts = dedupe(t['file_suffixes'].items())

        lines = ['# Icons Modern Material, ported from JosMiguelMM/icons-modern-material by tools/port.py; do not edit by hand',
                 'title = ' + title, 'fallback = default',
                 # flint lists a theme only under a color theme of its kind, and uses its pair
                 # in its place under the other kind
                 'kind = ' + kind, 'pair = ' + pair, '[icons]']
        lines += ['%s = %s' % kv for kv in icons.items()]
        lines.append('[files]')
        lines += ['%s = %s' % (k, names[v]) for k, v in files]
        lines.append('[extensions]')
        lines += ['%s = %s' % (k, names[v]) for k, v in exts]
        lines.append('[folders]')
        lines += ['%s = %s' % kv for kv in folders]
        lines.append('[folders_open]')
        lines += ['%s = %s' % kv for kv in folders_open]
        with open(os.path.join(themes_dir, name + '.icons'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        maps = len(files) + len(exts) + len(folders) + len(folders_open)
        print('%-22s %-30s %4d icons %5d mappings' % (name, title, len(icons), maps))

    with tempfile.TemporaryDirectory() as tmp:
        feed = ''.join('%s\t%s\n' % (squared(os.path.join(src, svg), tmp), os.path.join(themes_dir, rel))
                       for svg, rel in sorted(jobs.items()))
        subprocess.run([svg2png_tool(), str(SIZE)], input=feed, text=True, check=True)
    shutil.copy(os.path.join(src, 'LICENSE'), os.path.join(ROOT, 'LICENSE.txt'))
    print('%d PNGs' % len(jobs))
    light_icons.run(ROOT)   # darker copies of the icons too pale for a light theme (tools/light.py)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
