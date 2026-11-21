#!/usr/bin/env python3
"""Make the Platurum images of the Android app from the brand SVGs in contrib/platurum/brand/.

The brand SVGs are copies of the approved logo kit (filled paths and rects only: no strokes, transforms or
opacity). This script never redraws them:

- Android VectorDrawables (contrib/android/res_platurum/drawable/): the path data and fill colours of the SVG,
  copied verbatim; a rect becomes the equivalent closed path. The launcher icon (adaptive background, foreground,
  monochrome) and the small notification icon.
- PNGs (electrum/gui/icons/platurum_*.png): rendered with rsvg-convert (the brand's renderer). Only the pictures
  that must be raster: what the Android build and the notifications take.
- SVGs (electrum/gui/icons/platurum_*.svg): the pictures the Material 3 GUI itself shows (the lockup on "About" and on
  the terms screen, the mark in the centre of a QR code) are the brand SVGs, copied byte for byte: Qt draws them for
  the density of the screen.
- The knot of the waiting indicator (electrum/gui/qml/components_m3/controls/M3BusyIndicator.qml), from the two
  drawings of the knot (knot.svg, and knot-small.svg for narrow knots): every strand as an SVG of its own
  (electrum/gui/icons/platurum_knot*_{a,b,c}.svg, the path data copied verbatim), so that the control colours the
  strands one by one; and the block of geometry inside the control (between its two marker lines): the outlines of the
  strands again, the centre of symmetry, and the CENTRELINE of the ribbon, which the band of light of the control
  travels along. No brand file holds the centreline: it is the formula of the brand's generator (a trefoil,
  x = sin t + 2 sin 2t, y = cos t - 2 cos 2t, scaled so that a ribbon of the given width is as wide as the knot), and
  it is checked here against the outlines of the strands - it must run in the middle of every strand - before
  anything is written.

Run from the root of the tree, the PNG part in a container that has rsvg-convert and no network, e.g.:
    docker run --rm --network none --user "$(id -u):$(id -g)" -v "$PWD":/work -w /work brand-tools:1 \
        python3 contrib/platurum/make_icons.py
`--vectors-only` writes only the VectorDrawables and the SVG copies (no rsvg-convert needed). The output is
committed; rerun after the brand SVGs change.
"""
import math
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BRAND = os.path.join(ROOT, 'contrib', 'platurum', 'brand')
RES = os.path.join(ROOT, 'contrib', 'android', 'res_platurum', 'drawable')
ICONS = os.path.join(ROOT, 'electrum', 'gui', 'icons')
CONTROL = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'controls', 'M3BusyIndicator.qml')
SVG_NS = '{http://www.w3.org/2000/svg}'

# (VectorDrawable name, brand SVG, size in dp)
VECTORS = [
    ('platurum_icon_background', 'background.svg', 108),
    ('platurum_icon_foreground', 'foreground.svg', 108),
    ('platurum_icon_monochrome', 'monochrome.svg', 108),
    ('platurum_notification_icon', 'mark-small-white.svg', 24),
]

# (PNG name in electrum/gui/icons, brand SVG, width in px)
PNGS = [
    ('platurum_icon_legacy.png', 'preview.svg', 192),          # buildozer icon.filename (legacy launcher icon)
    ('platurum_presplash.png', 'foreground.svg', 512),         # buildozer presplash.filename
    ('platurum_notification_large.png', 'preview.svg', 256),   # large icon of notifications
]

# (SVG name in electrum/gui/icons, brand SVG): shown by the Material 3 GUI as they are
SVGS = [
    ('platurum_lockup_light.svg', 'lockup-v-light.svg'),  # About, Terms of Use: light theme
    ('platurum_lockup_dark.svg', 'lockup-v-dark.svg'),    # About, Terms of Use: dark theme
    ('platurum_qr_mark.svg', 'mark-small-light.svg'),     # centre of QR codes (on white)
]

# The knot of the waiting indicator: (name of the drawing in the control, brand SVG, name of its strand files in
# electrum/gui/icons without the strand, width of the ribbon in the units of the 240 field: the brand's figures)
KNOTS = [
    ('regular', 'knot.svg', 'platurum_knot', 32),
    ('small', 'knot-small.svg', 'platurum_knot_small', 24),
]
STRANDS = ('a', 'b', 'c')
KNOT_FIELD = 240
KNOT_LINE_POINTS = 120   # points of the centreline, evenly spaced along it; a multiple of three
KNOT_BLOCK_BEGIN = ('    // --- the geometry of the knot: written by contrib/platurum/make_icons.py from the '
                    "brand's drawings; do not edit")
KNOT_BLOCK_END = '    // --- end of the geometry of the knot'


def shapes(svg_path):
    """viewBox (w, h) and the list of (fill, path data) of the SVG, in document order."""
    root = ET.parse(svg_path).getroot()
    _x, _y, w, h = (float(v) for v in root.get('viewBox').split())
    out = []
    for el in root.iter():
        tag = el.tag.replace(SVG_NS, '')
        if tag == 'path':
            out.append((el.get('fill'), el.get('d')))
        elif tag == 'rect':
            x = el.get('x', '0')
            y = el.get('y', '0')
            out.append((el.get('fill'), f"M{x},{y}h{el.get('width')}v{el.get('height')}h-{el.get('width')}z"))
        elif tag not in ('svg',):
            raise ValueError(f'{svg_path}: unsupported element <{tag}>')
        for attr in ('transform', 'stroke', 'opacity', 'fill-opacity', 'fill-rule', 'style'):
            if el.get(attr) is not None:
                raise ValueError(f'{svg_path}: unsupported attribute {attr} on <{tag}>')
    return (w, h), out


def num(v):
    return ('%g' % v)


def vector_xml(svg_name, size_dp):
    (w, h), items = shapes(os.path.join(BRAND, svg_name))
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        f'<!-- Generated by contrib/platurum/make_icons.py from contrib/platurum/brand/{svg_name}; do not edit. -->',
        '<vector xmlns:android="http://schemas.android.com/apk/res/android"',
        f'    android:width="{size_dp}dp"',
        f'    android:height="{num(size_dp * h / w)}dp"',
        f'    android:viewportWidth="{num(w)}"',
        f'    android:viewportHeight="{num(h)}">',
    ]
    for fill, d in items:
        if not re.fullmatch(r'#[0-9A-Fa-f]{6}', fill or ''):
            raise ValueError(f'{svg_name}: fill {fill!r} is not #RRGGBB')
        lines.append(f'    <path android:fillColor="{fill.upper()}" android:pathData="{d}"/>')
    lines.append('</vector>')
    return '\n'.join(lines) + '\n'


# ------------------------------------------------------------------------------------------------- the knot
def knot_strands(svg_name):
    """The path data of the three strands of a drawing of the knot, in the order a, b, c."""
    (w, h), items = shapes(os.path.join(BRAND, svg_name))
    if (w, h) != (KNOT_FIELD, KNOT_FIELD) or len(items) != len(STRANDS):
        raise ValueError(f'{svg_name}: not a knot (three strands on a field of {KNOT_FIELD})')
    root = ET.parse(os.path.join(BRAND, svg_name)).getroot()
    if tuple(el.get('id') for el in root.iter(SVG_NS + 'path')) != STRANDS:
        raise ValueError(f'{svg_name}: the strands must be the paths a, b, c, in this order')
    return [d for _fill, d in items]


def strand_svg(d):
    """One strand as a picture of its own (the control gives it its colour)."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {KNOT_FIELD} {KNOT_FIELD}">\n'
            f'<path fill="#111111" d="{d}"/>\n</svg>\n')


def _polygon(d, steps=16):
    """The outline of a strand (M, then cubic segments, then Z, absolute: what the brand writes) as a polygon."""
    if not re.fullmatch(r'M[-0-9.,]+(C[-0-9., ]+)+Z', d):
        raise ValueError('a strand must be one closed outline of absolute cubic segments')
    head, *segments = d[1:-1].split('C')
    cur = tuple(float(v) for v in head.split(','))
    out = []
    for segment in segments:
        c1, c2, end = (tuple(float(v) for v in p.split(',')) for p in segment.split())
        for i in range(steps):
            t = i / steps
            k0, k1, k2, k3 = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
            out.append((k0 * cur[0] + k1 * c1[0] + k2 * c2[0] + k3 * end[0],
                        k0 * cur[1] + k1 * c1[1] + k2 * c2[1] + k3 * end[1]))
        cur = end
    return out


def _inside(poly, x, y):
    odd = False
    for i, (x1, y1) in enumerate(poly):
        x2, y2 = poly[i - 1]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            odd = not odd
    return odd


def _distance(poly, x, y):
    best = float('inf')
    for i, (x1, y1) in enumerate(poly):
        x2, y2 = poly[i - 1]
        dx, dy = x2 - x1, y2 - y1
        length2 = dx * dx + dy * dy
        t = 0 if length2 == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length2))
        best = min(best, math.hypot(x - x1 - t * dx, y - y1 - t * dy))
    return best


def knot_geometry(svg_name, ribbon):
    """What the control needs besides the pictures of the strands: the outlines (path data, a, b, c), the centre of
    symmetry, the width of the ribbon, and the centreline: KNOT_LINE_POINTS points evenly spaced along the closed
    ribbon. The line starts where strand a comes out from under another strand and runs a -> b -> c, so strand a
    owns its first third, b the second and c the last (each from the crossing it comes out of to the crossing it
    dives under)."""
    strands = knot_strands(svg_name)
    polys = [_polygon(d) for d in strands]
    points = [p for poly in polys for p in poly]
    # b and c are a turned by 120 and 240 degrees, so the mean of the three outlines is the centre they turn around
    cx = sum(p[0] for p in points) / len(points)
    cy = sum(p[1] for p in points) / len(points)
    width = max(p[0] for p in points) - min(p[0] for p in points)

    def unit(t):
        return math.sin(t) + 2 * math.sin(2 * t), math.cos(t) - 2 * math.cos(2 * t)
    fine = 3600
    xs = [unit(2 * math.pi * i / fine)[0] for i in range(fine)]
    ys = [unit(2 * math.pi * i / fine)[1] for i in range(fine)]
    scale = (width - ribbon) / max(max(xs) - min(xs), max(ys) - min(ys))

    def at(t):
        x, y = unit(t)
        return cx + scale * x, cy + scale * y

    def owner(t):
        found = [i for i, poly in enumerate(polys) if _inside(poly, *at(t))]
        if len(found) != 1:
            raise ValueError(f'{svg_name}: the centreline does not run inside one strand at t = {t:.3f}')
        return found[0]

    # The curve crosses itself where sin t + 2 sin 2t = 0 off the axis: cos t = -1/4, and the turns of that by 120
    # degrees. At a crossing the ribbon either stays one strand (it passes over) or one strand ends and the next
    # begins (it passes under): asked a little before and a little after the crossing.
    crossing, third, near = math.acos(-0.25), 2 * math.pi / 3, math.radians(15)
    unders = {}  # (the strand that ends, the strand that begins), going up in t -> t of the crossing
    for t in [sign * crossing + i * third for sign in (1, -1) for i in range(3)]:
        before, after = owner(t - near), owner(t + near)
        if before != after:
            unders[(before, after)] = t
    if len(unders) != 3:
        raise ValueError(f'{svg_name}: three crossings where a strand dives under another were expected')
    # the direction along the line in which a is followed by b
    if (0, 1) in unders:
        start, direction = unders[(2, 0)], 1
    else:
        start, direction = unders[(0, 2)], -1
    dense = [at(start + direction * 2 * math.pi * i / fine) for i in range(fine + 1)]
    run = [0.0]
    for p, q in zip(dense, dense[1:]):
        run.append(run[-1] + math.hypot(q[0] - p[0], q[1] - p[1]))
    line, j = [], 0
    for i in range(KNOT_LINE_POINTS):
        target = run[-1] * i / KNOT_LINE_POINTS
        while run[j + 1] < target:
            j += 1
        k = (target - run[j]) / (run[j + 1] - run[j])
        line.append((dense[j][0] + k * (dense[j + 1][0] - dense[j][0]),
                     dense[j][1] + k * (dense[j + 1][1] - dense[j][1])))

    # The check against the drawing: away from the crossings every point of a strand's third lies in the middle of
    # that strand - across the line, the strand reaches half a ribbon to either side and no further (asked one unit
    # inside and one unit outside each edge).
    per_strand = KNOT_LINE_POINTS // 3
    for i, (x, y) in enumerate(line):
        strand, place = divmod(i, per_strand)
        if not per_strand * 0.2 <= place <= per_strand * 0.8:
            continue
        (x0, y0), (x1, y1) = line[i - 1], line[(i + 1) % len(line)]
        along = math.hypot(x1 - x0, y1 - y0)
        nx, ny = (y1 - y0) / along, (x0 - x1) / along
        for side in (1, -1):
            inner, outer = side * (ribbon / 2 - 1), side * (ribbon / 2 + 1)
            if not _inside(polys[strand], x + inner * nx, y + inner * ny) \
                    or _inside(polys[strand], x + outer * nx, y + outer * ny):
                raise ValueError(f'{svg_name}: the centreline is not in the middle of strand {STRANDS[strand]}, '
                                 f'or the ribbon is not {ribbon} wide, at point {i} ({x:.1f}, {y:.1f})')
    return {'centre': (cx, cy), 'ribbon': ribbon, 'strands': strands, 'line': line}


def knot_files():
    """{file name in electrum/gui/icons: content}: every strand of every drawing of the knot."""
    out = {}
    for _name, svg, stem, _ribbon in KNOTS:
        for strand, d in zip(STRANDS, knot_strands(svg)):
            out[f'{stem}_{strand}.svg'] = strand_svg(d)
    return out


def knot_block():
    """The lines of the control between its two markers (the markers included)."""
    lines = [KNOT_BLOCK_BEGIN, '    readonly property var _knots: ({']
    for name, svg, _stem, ribbon in KNOTS:
        g = knot_geometry(svg, ribbon)
        lines.append(f"        '{name}': {{")
        lines.append(f"            centre: [{num(round(g['centre'][0], 2))}, {num(round(g['centre'][1], 2))}],")
        lines.append(f"            ribbon: {num(ribbon)},")
        lines.append('            strands: [')
        for d in g['strands']:
            lines.append(f"                '{d}',")
        lines.append('            ],')
        lines.append('            line: [')
        flat = [num(round(v, 1)) for p in g['line'] for v in p]
        for i in range(0, len(flat), 14):   # fourteen numbers to a row
            lines.append('                ' + ', '.join(flat[i:i + 14]) + ',')
        lines.append('            ]')
        lines.append('        },')
    lines += ['    })', KNOT_BLOCK_END]
    return lines


def control_with_block(text):
    """The text of the control with the block of geometry replaced by the current one."""
    lines = text.split('\n')
    if lines.count(KNOT_BLOCK_BEGIN) != 1 or lines.count(KNOT_BLOCK_END) != 1:
        raise ValueError('the control must hold the two marker lines of the geometry of the knot, once each')
    begin, end = lines.index(KNOT_BLOCK_BEGIN), lines.index(KNOT_BLOCK_END)
    if end < begin:
        raise ValueError('the marker lines of the geometry of the knot are in the wrong order')
    return '\n'.join(lines[:begin] + knot_block() + lines[end + 1:])


def main():
    vectors_only = '--vectors-only' in sys.argv[1:]
    os.makedirs(RES, exist_ok=True)
    for name, svg, size in VECTORS:
        path = os.path.join(RES, name + '.xml')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(vector_xml(svg, size))
        print('wrote', os.path.relpath(path, ROOT))
    for name, content in knot_files().items():
        out = os.path.join(ICONS, name)
        with open(out, 'w', encoding='utf-8') as f:
            f.write(content)
        print('wrote', os.path.relpath(out, ROOT))
    with open(CONTROL, encoding='utf-8') as f:
        text = f.read()
    with open(CONTROL, 'w', encoding='utf-8') as f:
        f.write(control_with_block(text))
    print('wrote the geometry of the knot in', os.path.relpath(CONTROL, ROOT))
    for name, svg in SVGS:
        out = os.path.join(ICONS, name)
        shutil.copyfile(os.path.join(BRAND, svg), out)
        print('wrote', os.path.relpath(out, ROOT))
    if vectors_only:
        return
    rsvg = os.environ.get('RSVG', 'rsvg-convert')
    for name, svg, width in PNGS:
        out = os.path.join(ICONS, name)
        subprocess.run([rsvg, '-w', str(width), os.path.join(BRAND, svg), '-o', out], check=True)
        print('wrote', os.path.relpath(out, ROOT))


if __name__ == '__main__':
    main()
