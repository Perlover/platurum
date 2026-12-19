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
  (electrum/gui/icons/platurum_knot*_{a,b,c}.svg, the path data copied verbatim), which the control colours; and
  what the band of light that travels along the ribbon needs. The band follows the CENTRELINE of the ribbon. No brand
  file holds it: it is the formula of the brand's generator (a trefoil, x = sin t + 2 sin 2t, y = cos t - 2 cos 2t,
  scaled so that a ribbon of the given width is as wide as the knot), and it is checked here against the outlines
  of the strands - it must run in the middle of every strand - before anything is written. The band is drawn by a
  fragment shader, contrib/platurum/shaders/M3BusyIndicatorBand.frag, which follows the same formula: its constants
  (where the ribbon starts, which way it runs, the length of the line) are checked here against the drawings too.
  Written: the block of geometry inside the control (between its two marker lines): for each drawing the centre of
  symmetry and the size of one unit of the formula, and the sha256 of the shader's source and of its baked form;
  and, when a baker is given, the baked shader itself
  (electrum/gui/qml/components_m3/controls/M3BusyIndicatorBand.frag.qsb: Qt loads only baked shaders).
- The animated launch mark (contrib/android/res_platurum/drawable/platurum_launch_mark_anim.xml): the launcher icon's
  foreground, whose amber strand becomes the band of the waiting indicator travelling along the ribbon (the same
  centreline, the same lap and length of the band, read from the control). The app's launch splash
  (electrum/gui/qml/java_classes/org/electrum/launch/LaunchMotion.java) runs it (not Android's starting window: see
  APPTHEME_V31 in contrib/android/p4a_hook.py); at rest it is exactly the foreground.

Run from the root of the tree, the PNG part in a container that has rsvg-convert and no network, e.g.:
    docker run --rm --network none --user "$(id -u):$(id -g)" -v "$PWD":/work -w /work brand-tools:1 \
        python3 contrib/platurum/make_icons.py
`--vectors-only` writes only the VectorDrawables, the SVG copies and the knot (no rsvg-convert needed). The output
is committed; rerun after the brand SVGs change.

The shader is baked only when the environment names Qt's shader baker (QSB=<path of qsb>): the tool of the Qt the APK
is built with (the host Qt of the Android build: .../other_builds/hostqt6/install), run in the builder's image with
no network, e.g.:
    docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp -e LD_LIBRARY_PATH=/qt/lib \
        -e QSB=/qt/bin/qsb -v <hostqt6/install>:/qt:ro -v "$PWD":/work -w /work \
        electrum-android-builder-img-platurum python3 contrib/platurum/make_icons.py --vectors-only
(the shared builder image; a track that builds its own names it in PLATURUM_BUILDER_TAG, contrib/android/build.sh)
Without a baker the shader is left as it is, and the run is refused if the baked file in the tree was not baked from
the source in the tree (the two sha256 written at the last baking must be those of the two files).
"""
import hashlib
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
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
KNOT_BLOCK_BEGIN = ('            // --- the geometry of the knot: written by contrib/platurum/make_icons.py from '
                    "the brand's drawings; do not edit")
KNOT_BLOCK_END = '            // --- end of the geometry of the knot'

# The shader that draws the band of the waiting indicator: its source, its baked form (what Qt loads), and the kinds
# of GLSL it is baked for. The kinds are those Qt's own shaders of ShaderEffect are baked for: the fragment shader
# is linked with Qt's vertex shader, and the two must be of one kind (a "300 es" fragment shader does not link on
# Android).
SHADER = os.path.join(ROOT, 'contrib', 'platurum', 'shaders', 'M3BusyIndicatorBand.frag')
SHADER_BAKED = os.path.join(os.path.dirname(CONTROL), 'M3BusyIndicatorBand.frag.qsb')
SHADER_GLSL = '100 es,120,150'
SHADER_SERIES = 4        # terms of the Fourier series of the length the shader carries

# The animated launch mark (launch_mark_anim_xml): its file, the time the amber strand takes to become the band, the
# segments of the line of one third, and how much wider than the ribbon (units of the 240 field) the stroked band is,
# so that the outline of the strand, not the stroke, gives the band its edges
LAUNCH_ANIM = 'platurum_launch_mark_anim'
LAUNCH_INTRO_MS = 500
LAUNCH_SEGMENTS = 96
LAUNCH_STROKE_EXTRA = 2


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
    """The geometry of a drawing of the knot: the outlines (path data, a, b, c), the centre of symmetry, the width of
    the ribbon, how large one unit of the formula of the centreline is (`unit`), the t where the line starts
    (`start`) and which way it runs in t (`direction`, 1 or -1), and the centreline itself: KNOT_LINE_POINTS points
    evenly spaced along the closed ribbon. The line starts where strand a comes out from under another strand and
    runs a -> b -> c, so strand a owns its first third, b the second and c the last (each from the crossing it comes
    out of to the crossing it dives under)."""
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
    return {'centre': (cx, cy), 'ribbon': ribbon, 'strands': strands, 'line': line,
            'unit': scale, 'start': start % (2 * math.pi), 'direction': direction}


# ----------------------------------------------------------------------------------- the shader of the band
def trefoil_length(terms=SHADER_SERIES):
    """The length of the trefoil x = sin t + 2 sin 2t, y = cos t - 2 cos 2t from t = 0, as the shader computes it:
    mean * t + sum of series[n - 1] * sin(3 n t). The speed along the line is sqrt(17 + 8 cos 3t); the series is the
    integral of its Fourier series. Returns (mean, series, the length of one lap)."""
    steps = 20000
    speed = [math.sqrt(17 + 8 * math.cos(2 * math.pi * (i + 0.5) / steps)) for i in range(steps)]
    mean = sum(speed) / steps
    series = []
    for n in range(1, terms + 1):
        a = 2 * sum(v * math.cos(n * 2 * math.pi * (i + 0.5) / steps) for i, v in enumerate(speed)) / steps
        series.append(a / (3 * n))
    return mean, series, 2 * math.pi * mean


def shader_constants(source):
    """{name: value} of the lines `const float NAME = value;` of the shader's source."""
    return {name: float(value)
            for name, value in re.findall(r'^const float ([A-Z0-9]+) = ([-+0-9.eE]+);', source, re.M)}


def check_shader(source):
    """Refuses a shader whose constants are not what the brand's drawings and the formula give: where the ribbon
    starts (the crossing where strand a comes out from under strand b) and that it runs a -> b -> c DOWN in t, in
    both drawings; the series of the length of the line, and that the series is long enough. And a shader that
    takes an angle by the two-argument arc tangent: where its first argument is nought - an item that is not
    turned - the software GPU of Android's emulator answers half a turn (seen: the band half a lap from its
    place), and no cell of the tree is drawn by that GPU."""
    code = re.sub(r'//[^\n]*', '', source)
    if re.search(r'\batan\s*\([^()]*,', code):
        raise ValueError('the shader takes an angle by the two-argument atan: not to be trusted where the sine is '
                         'nought; use the one-argument atan on the side where it is steady')
    found = shader_constants(source)
    mean, series, lap = trefoil_length()
    expected = {'THIRD': 2 * math.pi / 3, 'TURN': 2 * math.pi, 'MEAN': mean, 'LAP': lap}
    expected.update(('B%d' % (n + 1), b) for n, b in enumerate(series))
    for _name, svg, _stem, ribbon in KNOTS:
        g = knot_geometry(svg, ribbon)
        if g['direction'] != -1:
            raise ValueError(f'{svg}: the ribbon runs a -> b -> c UP in t, the shader follows it down')
        if abs(expected.setdefault('START', g['start']) - g['start']) > 1e-9:
            raise ValueError(f'{svg}: the ribbon does not start where the ribbon of the other drawing starts')
    if sorted(found) != sorted(expected):
        raise ValueError(f'the shader must define the constants {sorted(expected)}, it defines {sorted(found)}')
    for name, value in expected.items():
        if abs(found[name] - value) > 1e-9:
            raise ValueError(f'the shader says {name} = {found[name]!r}, the drawings and the formula give {value!r}')
    # the series against the length measured along the line itself: within a ten-thousandth of a lap everywhere
    walked, fine = 0.0, 7200
    for i in range(fine):
        t = 2 * math.pi * (i + 0.5) / fine
        walked += math.sqrt(17 + 8 * math.cos(3 * t)) * 2 * math.pi / fine
        t = 2 * math.pi * (i + 1) / fine
        by_series = mean * t + sum(b * math.sin(3 * (n + 1) * t) for n, b in enumerate(series))
        if abs(by_series - walked) > lap * 1e-4:
            raise ValueError(f'the series of the length is too short: off by {by_series - walked:.2e} at t = {t:.3f}')


# ------------------------------------------------------------------------------------------ the launch mark
def _outline_frame(paths):
    """(x, y of the centre, width) of the outlines of the three strands: the mean of their points and their
    horizontal extent, as knot_geometry measures a drawing of the knot."""
    points = [p for d in paths for p in _polygon(d)]
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points),
            max(p[0] for p in points) - min(p[0] for p in points))


def _band_trims(tail, head, third, shift=None):
    """(trimPathStart, trimPathEnd, shift) of the path of one third of the line (0, 1 or 2) while the band runs from
    `tail` to `head` (laps, head - tail at most a third; `shift` whole laps added to both), or None when no part of
    the band is on that third. With `shift` given: the trims of the band moved by those laps, clamped to the third."""
    lo, hi = third / 3, (third + 1) / 3
    for s in (-2, -1, 0, 1, 2) if shift is None else (shift,):
        a, b = max(tail + s, lo), min(head + s, hi)
        if shift is not None:
            a, b = min(a, hi), max(b, lo)
            return 3 * (min(a, b) - lo), 3 * (b - lo), s
        if a < b - 1e-12:
            return 3 * (a - lo), 3 * (b - lo), s
    return None


def _band_keyframes(tail, head, third):
    """The keyframes [(fraction, trimPathStart, trimPathEnd)] of the path of one third while the tail and the head of
    the band move linearly from tail[0] to tail[1] and from head[0] to head[1] over the fractions 0..1. Both trims are
    linear between two places where the tail or the head crosses an end of a third, so a keyframe at each such place
    is exact. Where no part of the band is on the third the path is empty (start = end): from where the band left it
    (1, 1) to where the band enters it again (0, 0)."""
    cuts = {0.0, 1.0}
    for x0, x1 in (tail, head):
        if x1 != x0:
            for n in range(-9, 10):
                f = (n / 3 - x0) / (x1 - x0)
                if 0 < f < 1:
                    cuts.add(f)
    cuts = sorted(cuts)

    def at(f, shift=None):
        return _band_trims(tail[0] + (tail[1] - tail[0]) * f, head[0] + (head[1] - head[0]) * f, third, shift)
    pieces = []
    for f0, f1 in zip(cuts, cuts[1:]):
        middle = at((f0 + f1) / 2)
        if middle is None:
            pieces.append([f0, f1, None, None])
        else:   # the ends of a lit piece from the same lap as its middle, so that the piece is one straight line
            pieces.append([f0, f1, at(f0, middle[2])[:2], at(f1, middle[2])[:2]])
    for i, piece in enumerate(pieces):
        if piece[2] is None:
            before = pieces[i - 1][3] if i > 0 and pieces[i - 1][3] is not None else None
            after = pieces[i + 1][2] if i + 1 < len(pieces) and pieces[i + 1][2] is not None else None
            left = (before[1], before[1]) if before else ((after[0], after[0]) if after else (0.0, 0.0))
            piece[2], piece[3] = left, ((after[0], after[0]) if after else left)
    out = []
    for f0, f1, v0, v1 in pieces:
        for f, v in ((f0, v0), (f1, v1)):
            if not out or abs(out[-1][0] - f) > 1e-12:
                out.append((f, round(v[0], 6), round(v[1], 6)))
    return out


def busy_indicator_timing(control_text):
    """(the time of one lap of the band in ms, the length of the band in laps) of the waiting indicator: the launch
    mark moves as the indicator does."""
    period = re.search(r'^\s*readonly property int period: (\d+)$', control_text, re.M)
    span = re.search(r'^\s*property real span: ([0-9.]+)$', control_text, re.M)
    if not period or not span:
        raise ValueError('the waiting indicator does not say its `period` and its `span`')
    return int(period.group(1)), float(span.group(1))


def launch_mark_anim_xml(lap_ms, span):
    """The animated launch mark (an AnimatedVectorDrawable, the animations inline): the knot of the launcher icon's
    foreground, whose amber strand c turns into a band that travels along the ribbon as the waiting indicator's band
    does, one lap in `lap_ms`, `span` laps long, a -> b -> c, forever.

    Its resting picture is exactly the foreground (platurum_icon_foreground): the three strands verbatim, and over each
    strand, clipped by that strand's outline, a stroked path along that strand's third of the centreline, trimmed to
    nothing. Clipped by the outline, the band has the strand's own edges and slanted ends, and is not drawn where the
    ribbon runs under another strand. When the animation starts, the band covers all of strand c, and strand c turns
    white under it; its head runs on at the speed of the loop while its tail catches up, and after LAUNCH_INTRO_MS the
    band is `span` long and the loop goes on from there. The centreline is the formula of knot_geometry for knot.svg,
    placed onto the foreground by the centre and the width of the outlines of the two drawings, and checked against the
    foreground's own outlines before anything is written."""
    _name, svg, _stem, ribbon = KNOTS[0]
    g = knot_geometry(svg, ribbon)
    (w, h), items = shapes(os.path.join(BRAND, 'foreground.svg'))
    root = ET.parse(os.path.join(BRAND, 'foreground.svg')).getroot()
    if tuple(el.get('id') for el in root.iter(SVG_NS + 'path')) != STRANDS:
        raise ValueError('foreground.svg: the strands must be the paths a, b, c, in this order')
    fills = [fill.upper() for fill, _d in items]
    fore = [d for _fill, d in items]
    kx, ky, kw = _outline_frame(g['strands'])
    fx, fy, fw = _outline_frame(fore)
    scale = fw / kw

    def place(x, y):
        return fx + scale * (x - kx), fy + scale * (y - ky)
    # the foreground is the knot of knot.svg placed so: every point of every outline within 0.05 of the field of 108
    for d_knot, d_fore in zip(g['strands'], fore):
        a, b = _polygon(d_knot), _polygon(d_fore)
        if len(a) != len(b) or max(math.hypot(*(u - v for u, v in zip(place(*p), q))) for p, q in zip(a, b)) > 0.05:
            raise ValueError('foreground.svg: its knot is not the knot of knot.svg, scaled and moved')

    def line(u):
        t = g['start'] + g['direction'] * 2 * math.pi * u
        return place(g['centre'][0] + g['unit'] * (math.sin(t) + 2 * math.sin(2 * t)),
                     g['centre'][1] + g['unit'] * (math.cos(t) - 2 * math.cos(2 * t)))
    polys = [_polygon(d) for d in fore]
    thirds = []
    for k in range(3):
        points = [line(k / 3 + j / (3 * LAUNCH_SEGMENTS)) for j in range(LAUNCH_SEGMENTS + 1)]
        # the line runs in the middle of strand k of the foreground (away from the crossings), as knot_geometry checks
        for j in range(1, LAUNCH_SEGMENTS):
            if not LAUNCH_SEGMENTS * 0.2 <= j <= LAUNCH_SEGMENTS * 0.8:
                continue
            (x0, y0), (x, y), (x1, y1) = points[j - 1], points[j], points[j + 1]
            along = math.hypot(x1 - x0, y1 - y0)
            nx, ny = (y1 - y0) / along, (x0 - x1) / along
            for side in (1, -1):
                inner, outer = side * scale * (ribbon / 2 - 1), side * scale * (ribbon / 2 + 1)
                if not _inside(polys[k], x + inner * nx, y + inner * ny) \
                        or _inside(polys[k], x + outer * nx, y + outer * ny):
                    raise ValueError(f'the centreline is not in the middle of strand {STRANDS[k]} of foreground.svg')
        thirds.append('M' + ' L'.join(f'{x:.3f},{y:.3f}' for x, y in points))

    intro_head = 1 + LAUNCH_INTRO_MS / lap_ms        # the head at the end of the intro, laps
    intro = [_band_keyframes((2 / 3, intro_head - span), (1.0, intro_head), k) for k in range(3)]
    loop = [_band_keyframes((intro_head - span, intro_head - span + 1), (intro_head, intro_head + 1), k)
            for k in range(3)]

    def animator(prop, index, frames, duration, offset, forever):
        lines = [f'                <objectAnimator android:duration="{duration}"'
                 + (f' android:startOffset="{offset}"' if offset else '')
                 + (' android:repeatCount="-1"' if forever else ''),
                 '                    android:interpolator="@android:anim/linear_interpolator">',
                 f'                    <propertyValuesHolder android:propertyName="{prop}">']
        lines += [f'                        <keyframe android:fraction="{f:.6f}" android:value="{num(v[index])}" '
                  'android:valueType="floatType"/>' for f, *v in frames]
        return lines + ['                    </propertyValuesHolder>', '                </objectAnimator>']

    out = ['<?xml version="1.0" encoding="utf-8"?>',
           '<!-- Generated by contrib/platurum/make_icons.py from contrib/platurum/brand/foreground.svg and '
           'knot.svg; do not edit. -->',
           '<animated-vector xmlns:android="http://schemas.android.com/apk/res/android"',
           '    xmlns:aapt="http://schemas.android.com/aapt">',
           '    <aapt:attr name="android:drawable">',
           f'        <vector android:width="108dp" android:height="{num(108 * h / w)}dp"',
           f'            android:viewportWidth="{num(w)}" android:viewportHeight="{num(h)}">']
    for strand, fill, d in zip(STRANDS, fills, fore):
        out.append(f'            <path android:name="strand_{strand}" android:fillColor="{fill}" android:pathData="{d}"/>')
    for strand, d, third in zip(STRANDS, fore, thirds):
        out += ['            <group>',
                f'                <clip-path android:pathData="{d}"/>',
                f'                <path android:name="band_{strand}" android:strokeColor="{fills[2]}" '
                f'android:strokeWidth="{num(round(scale * (ribbon + LAUNCH_STROKE_EXTRA), 4))}"',
                f'                    android:trimPathStart="0" android:trimPathEnd="0" android:pathData="{third}"/>',
                '            </group>']
    out += ['        </vector>', '    </aapt:attr>']
    for strand, i, l in zip(STRANDS, intro, loop):
        out += [f'    <target android:name="band_{strand}">', '        <aapt:attr name="android:animation">',
                '            <set>']
        out += animator('trimPathStart', 0, i, LAUNCH_INTRO_MS, 0, False)
        out += animator('trimPathEnd', 1, i, LAUNCH_INTRO_MS, 0, False)
        out += animator('trimPathStart', 0, l, lap_ms, LAUNCH_INTRO_MS, True)
        out += animator('trimPathEnd', 1, l, lap_ms, LAUNCH_INTRO_MS, True)
        out += ['            </set>', '        </aapt:attr>', '    </target>']
    white = '#FF' + fills[0][1:]
    out += ['    <target android:name="strand_c">', '        <aapt:attr name="android:animation">',
            f'            <objectAnimator android:propertyName="fillColor" android:valueType="colorType" '
            f'android:duration="{LAUNCH_INTRO_MS}"',
            f'                android:valueFrom="{white}" android:valueTo="{white}"/>',
            '        </aapt:attr>', '    </target>', '</animated-vector>']
    return '\n'.join(out) + '\n'


def _sha256(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def bake_shader(qsb):
    """The shader's source baked by Qt's shader baker `qsb` (a path): the bytes of the baked form."""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, 'baked.qsb')
        subprocess.run([qsb, '--silent', '--glsl', SHADER_GLSL, '-o', out, SHADER], check=True)
        with open(out, 'rb') as f:
            return f.read()


def recorded_shader(control_text):
    """(sha256 of the shader's source, sha256 of its baked form) as written into the control at the last baking."""
    found = re.search(r'// the shader of the band: baked ([0-9a-f]{64}),\n\s*// from the source ([0-9a-f]{64})',
                      control_text)
    if not found:
        raise ValueError('the control does not say what its shader was baked from')
    return found.group(2), found.group(1)


def knot_files():
    """{file name in electrum/gui/icons: content}: every strand of every drawing of the knot."""
    out = {}
    for _name, svg, stem, _ribbon in KNOTS:
        for strand, d in zip(STRANDS, knot_strands(svg)):
            out[f'{stem}_{strand}.svg'] = strand_svg(d)
    return out


def knot_block(source_sha, baked_sha):
    """The lines of the control between its two markers (the markers included): the shader the band is drawn by
    (the sha256 of its baked form and of the source it was baked from), and for each drawing the centre of the knot
    and the size of one unit of the formula."""
    with open(SHADER, encoding='utf-8') as f:
        check_shader(f.read())
    pad = ' ' * 12
    lines = [KNOT_BLOCK_BEGIN,
             f'{pad}// the shader of the band: baked {baked_sha},',
             f'{pad}// from the source {source_sha}',
             f'{pad}readonly property var _knots: ({{']
    for name, svg, _stem, ribbon in KNOTS:
        g = knot_geometry(svg, ribbon)
        lines.append(f"{pad}    '{name}': {{ centre: [{num(round(g['centre'][0], 2))}, "
                     f"{num(round(g['centre'][1], 2))}], unit: {num(round(g['unit'], 4))} }},")
    lines += [f'{pad}}})', KNOT_BLOCK_END]
    return lines


def control_with_block(text, baked=None):
    """The text of the control with the block of geometry replaced by the current one. `baked`: the bytes of the
    shader baked just now; without it the control keeps the two sha256 of the last baking, and they must be those of
    the shader's source and of the baked file in the tree."""
    lines = text.split('\n')
    if lines.count(KNOT_BLOCK_BEGIN) != 1 or lines.count(KNOT_BLOCK_END) != 1:
        raise ValueError('the control must hold the two marker lines of the geometry of the knot, once each')
    begin, end = lines.index(KNOT_BLOCK_BEGIN), lines.index(KNOT_BLOCK_END)
    if end < begin:
        raise ValueError('the marker lines of the geometry of the knot are in the wrong order')
    if baked is not None:
        source_sha, baked_sha = _sha256(SHADER), hashlib.sha256(baked).hexdigest()
    else:
        source_sha, baked_sha = recorded_shader(text)
        if source_sha != _sha256(SHADER) or not os.path.exists(SHADER_BAKED) or baked_sha != _sha256(SHADER_BAKED):
            raise ValueError('the baked shader in the tree was not baked from the source in the tree: '
                             'run again with QSB=<path of the shader baker of Qt>')
    return '\n'.join(lines[:begin] + knot_block(source_sha, baked_sha) + lines[end + 1:])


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
    path = os.path.join(RES, LAUNCH_ANIM + '.xml')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(launch_mark_anim_xml(*busy_indicator_timing(text)))
    print('wrote', os.path.relpath(path, ROOT))
    qsb = os.environ.get('QSB')
    baked = bake_shader(qsb) if qsb else None
    text = control_with_block(text, baked)      # refuses a shader that does not follow the drawings
    if baked is not None:
        with open(SHADER_BAKED, 'wb') as f:
            f.write(baked)
        print('baked', os.path.relpath(SHADER_BAKED, ROOT), 'for GLSL', SHADER_GLSL)
    with open(CONTROL, 'w', encoding='utf-8') as f:
        f.write(text)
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
