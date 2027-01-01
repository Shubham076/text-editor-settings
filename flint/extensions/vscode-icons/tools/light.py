#!/usr/bin/env python3
"""Make a light icon theme's pale icons readable on a light ground.

Icon packs are drawn for dark editors: bright yellow, pale green and cyan, and white glyphs fade into
a light sidebar. For every icon a light theme (kind = light) uses, this measures the contrast of the
icon's ink against a light ground. An icon that is too faint gets a darker copy in
icon-themes/png-light/ (same path as under png/), and the theme's [icons] entry is pointed at it.
The dark themes and png/ are left alone.

The copy is the same picture with every colour's light scaled down by one factor (in linear light),
so hues and the differences between the icon's own colours stay: yellow becomes ochre, white becomes
grey. An icon whose outline is already dark (a white page with a dark border) is left as it is.

tools/port.py runs this last. It also runs alone on what is already ported, and again over its own
output: usage: tools/light.py   (needs Pillow and numpy)
"""
import glob
import os
import shutil

import numpy as np
from PIL import Image

GROUND = (0xf5, 0xf5, 0xf5)   # a light sidebar
WEAK = 2.3                    # an icon under this contrast is darkened ...
TARGET = 2.8                  # ... to this
FLOOR = 0.25                  # never darker than this share of the light

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def linear(c):
    c = c / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def srgb(v):
    v = np.clip(v, 0, 1)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * v ** (1 / 2.4) - 0.055) * 255.0


def luminance(lin):
    return 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]


GROUND_LIN = linear(np.array(GROUND, dtype=float))
GROUND_LUM = float(luminance(GROUND_LIN))


def contrast(lum):
    return (np.maximum(lum, GROUND_LUM) + 0.05) / (np.minimum(lum, GROUND_LUM) + 0.05)


def shown(lin, alpha):
    """The luminance of each pixel as drawn over the ground."""
    return luminance(lin * alpha[..., None] + GROUND_LIN * (1 - alpha[..., None]))


def edge(ink):
    """The ink pixels within two pixels of the icon's outside."""
    out = ~ink
    near = np.zeros_like(ink)
    pad = np.pad(out, 2, constant_values=True)
    h, w = ink.shape
    for dy in range(5):
        for dx in range(5):
            near |= pad[dy:dy + h, dx:dx + w]
    return ink & near


def darker(path):
    """The icon at `path` darkened for a light ground, or None when it reads well as it is."""
    im = np.asarray(Image.open(path).convert('RGBA'), dtype=float)
    alpha = im[..., 3] / 255.0
    ink = alpha > 0.25
    if ink.sum() < 8:
        return None
    lin = linear(im[..., :3])
    lum = shown(lin, alpha)
    if np.percentile(contrast(lum[ink]), 75) >= WEAK:
        return None                      # a quarter of the ink or more is strong
    rim = edge(ink)
    if rim.sum() >= 8 and np.median(contrast(lum[rim])) >= WEAK:
        return None                      # a dark outline carries the shape
    # the factor that brings the strongest quarter of the ink to TARGET, found by halving
    lo, hi = FLOOR, 1.0
    for _ in range(12):
        mid = (lo + hi) / 2
        if np.percentile(contrast(shown(lin * mid, alpha)[ink]), 75) >= TARGET:
            lo = mid
        else:
            hi = mid
    out = im.copy()
    out[..., :3] = srgb(lin * lo)
    return Image.fromarray(np.rint(out).astype(np.uint8), 'RGBA')


def is_light(lines):
    for line in lines:
        if line.startswith('['):
            return False
        if line.replace(' ', '') == 'kind=light':
            return True
    return False


def run(root=ROOT):
    themes = os.path.join(root, 'icon-themes')
    shutil.rmtree(os.path.join(themes, 'png-light'), ignore_errors=True)
    done = {}   # png/REL -> png-light/REL, or the same path when the icon is left alone
    for path in sorted(glob.glob(os.path.join(themes, '*.icons'))):
        lines = open(path, encoding='utf-8').read().split('\n')
        if not is_light(lines):
            continue
        section = changed = 0
        for i, line in enumerate(lines):
            if line.startswith('['):
                section = line
                continue
            if section != '[icons]' or ' = ' not in line:
                continue
            name, rel = line.split(' = ', 1)
            if rel.startswith('png-light/'):      # an earlier run's output: start from the original
                rel = 'png/' + rel[len('png-light/'):]
            if rel not in done:
                done[rel] = rel
                img = darker(os.path.join(themes, rel)) if rel.startswith('png/') else None
                if img is not None:
                    done[rel] = 'png-light/' + rel[len('png/'):]
                    os.makedirs(os.path.dirname(os.path.join(themes, done[rel])), exist_ok=True)
                    img.save(os.path.join(themes, done[rel]), optimize=True)
            changed += done[rel] != rel
            lines[i] = '%s = %s' % (name, done[rel])
        with open(path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
        print('%-20s %4d icons darkened for light grounds' % (os.path.basename(path)[:-6], changed))


if __name__ == '__main__':
    run()
