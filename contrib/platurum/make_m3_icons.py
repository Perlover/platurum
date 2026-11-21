#!/usr/bin/env python3
"""Lay out the two-colour icon masters of the Material 3 GUI as what the app loads.

A master is one SVG per icon, drawn in the two colours of the mark (the format is checked here, see FORMAT below).
Masters come in SETS: a set is one style of drawing the same icons; the app shows one set at a time (m3.iconSet),
DEFAULT_SET unless told otherwise. A set need not be complete: a name it lacks is drawn from the default set, and a
name the default set lacks keeps its old one-colour PNG.
A set is COMPLETE when it draws every name the default set draws (the default set is, whenever it exists). Which sets
are complete is decided here and written into the catalogue (`completeSets`): the app offers only a complete set as an
icon theme (M3Theme.iconThemes), so that it never shows two styles of drawing at once.

The app does not show a master itself: the theme paints an icon, so each master is split into two one-colour
layers, and controls/M3Icon.qml tints the base layer with `m3.primary` and the accent layer with `m3.markAmber`
(or both with the one colour of the place).

Reads   MASTERS_ROOT/<set>/<name>.svg   (default root: contrib/platurum/icon-masters/; every directory in it is a set)
Writes  electrum/gui/icons/m3/<set>/<name>.base.svg, <name>.accent.svg   (the layers; layers and sets that have no
                                                                          master any more are removed)
        electrum/gui/qml/components_m3/M3IconCatalogue.qml   (the default set, the complete sets, the names each
                                                              set draws, and the names that have an old
                                                              icons/m3/<name>.png)

One command builds every set present. Run from anywhere, no network, nothing but the Python standard library:
    python3 contrib/platurum/make_m3_icons.py [MASTERS_ROOT]
    python3 contrib/platurum/make_m3_icons.py [MASTERS_ROOT] --check    # writes nothing; exit 1 if the output differs
The output is committed; rerun after the masters change.
MASTERS_ROOT is the directory that holds the sets, not the directory of one set. A root that does not exist, or that
has masters lying in it directly, is refused (exit 1, nothing written or removed); an empty root is legal and leaves
every icon its old PNG.

FORMAT of a master (the brand's rule for the icon set):
- the root is <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">, nothing else on it;
- shapes: path, circle, rect, ellipse, line, polyline, polygon; g only as a plain group (no attributes but id);
- exactly two colours, written with six digits: the base #36618E and the amber #F2A21B, and both are used;
- every shape gives its colour itself: a filled shape `fill`, a stroked one `stroke` with fill="none" and its own
  stroke-linecap and stroke-linejoin; one shape, one colour;
- nothing else: no gradients, filters, masks, clipPath, use, style, text, image, transform, opacity, currentColor,
  named colours, links.
"""
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MASTERS = os.path.join(ROOT, 'contrib', 'platurum', 'icon-masters')
ICONS = os.path.join(ROOT, 'electrum', 'gui', 'icons', 'm3')
CATALOGUE = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'M3IconCatalogue.qml')

# the set the app shows unless another is chosen, and the one a name missing in the chosen set is drawn from
DEFAULT_SET = 'd'

SVG_NS = 'http://www.w3.org/2000/svg'
BASE = '#36618E'    # the blue of the mark: the base part
ACCENT = '#F2A21B'  # the amber of the mark: the accent part
MASK = '#000000'    # the colour written into a layer: the app replaces it (only the shape of a layer is used)

# attributes a shape may have besides its colour
GEOMETRY = {
    'path': {'d'},
    'circle': {'cx', 'cy', 'r'},
    'rect': {'x', 'y', 'width', 'height', 'rx', 'ry'},
    'ellipse': {'cx', 'cy', 'rx', 'ry'},
    'line': {'x1', 'y1', 'x2', 'y2'},
    'polyline': {'points'},
    'polygon': {'points'},
}
PAINT = {'fill', 'fill-rule', 'stroke', 'stroke-width', 'stroke-linecap', 'stroke-linejoin', 'stroke-miterlimit'}
NAME = re.compile(r'[a-z][a-z0-9_]*\Z')  # of an icon and of a set
# not the name of a set: the stored "Icon theme" setting is the name of a set or one of these words
# ('daily': a new theme every day, M3Theme.iconThemeDaily)
RESERVED_SETS = ('daily',)


class FormatError(ValueError):
    """A master does not follow FORMAT; str() says what and where."""


class RootError(ValueError):
    """The masters root is not one: str() says why. Nothing is laid out from it (and nothing removed for it)."""


def _local(tag):
    if not tag.startswith('{' + SVG_NS + '}'):
        raise FormatError(f'element {tag!r} is not in the SVG namespace')
    return tag[len(SVG_NS) + 2:]


def _colour(el, tag):
    """BASE or ACCENT: the one colour of a shape (FORMAT)."""
    fill, stroke = el.get('fill'), el.get('stroke')
    if fill is None:
        raise FormatError(f'<{tag}> has no fill (a stroked shape says fill="none")')
    paints = []
    for attr, value in (('fill', fill), ('stroke', stroke)):
        if value is None or value == 'none':
            continue
        if value.upper() not in (BASE, ACCENT):
            raise FormatError(f'<{tag}> {attr}="{value}" is not {BASE} or {ACCENT}')
        paints.append(value.upper())
    if not paints:
        raise FormatError(f'<{tag}> has no colour')
    if len(set(paints)) > 1:
        raise FormatError(f'<{tag}> has two colours: one shape, one colour')
    if stroke is not None and stroke != 'none':
        if fill != 'none':
            raise FormatError(f'<{tag}> is stroked and filled: a stroked shape says fill="none"')
        for attr in ('stroke-linecap', 'stroke-linejoin'):
            if el.get(attr) is None:
                raise FormatError(f'<{tag}> is stroked without {attr}')
    return paints[0]


def shapes(svg_text):
    """The shapes of a master in document order, as (colour, tag, attributes); raises FormatError (FORMAT)."""
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as e:
        raise FormatError(f'not XML: {e}') from None
    if _local(root.tag) != 'svg':
        raise FormatError('the root is not <svg>')
    if dict(root.attrib) != {'viewBox': '0 0 24 24'}:
        raise FormatError('the root must have viewBox="0 0 24 24" and no other attribute')
    out = []

    def walk(parent):
        for el in parent:
            tag = _local(el.tag)
            if (el.text or '').strip() or (el.tail or '').strip():
                raise FormatError(f'text in or after <{tag}>')
            if tag == 'g':
                if set(el.attrib) - {'id'}:
                    raise FormatError(f'<g> has attributes {sorted(set(el.attrib) - {"id"})}: a plain group only')
                walk(el)
                continue
            if tag not in GEOMETRY:
                raise FormatError(f'element <{tag}> is not allowed')
            extra = set(el.attrib) - GEOMETRY[tag] - PAINT - {'id'}
            if extra:
                raise FormatError(f'<{tag}> has attributes that are not allowed: {sorted(extra)}')
            if len(el):
                raise FormatError(f'<{tag}> has children')
            out.append((_colour(el, tag), tag, dict(el.attrib)))

    walk(root)
    colours = {c for c, _tag, _attrib in out}
    for colour, what in ((BASE, 'base'), (ACCENT, 'amber')):
        if colour not in colours:
            raise FormatError(f'no {what} part ({colour})')
    return out


def _layer(items, colour, source):
    lines = [f'<svg xmlns="{SVG_NS}" viewBox="0 0 24 24">',
             f'<!-- Generated by contrib/platurum/make_m3_icons.py from {source}; do not edit. -->']
    for c, tag, attrib in items:
        if c != colour:
            continue
        attrs = []
        for k, v in attrib.items():
            if k == 'id':
                continue
            if k in ('fill', 'stroke') and v != 'none':
                v = MASK
            attrs.append(f'{k}="{v}"')
        lines.append(f'<{tag} {" ".join(attrs)}/>')
    lines.append('</svg>')
    return '\n'.join(lines) + '\n'


def layers(svg_text, source='a master'):
    """(base layer, accent layer) of a master: two SVG texts, each with the shapes of one colour; raises FormatError."""
    items = shapes(svg_text)
    return _layer(items, BASE, source), _layer(items, ACCENT, source)


def _names(names):
    return ', '.join(f"'{n}': true" for n in sorted(names))


def complete_sets(sets, default_set=DEFAULT_SET):
    """The complete sets, sorted: those that draw every name the default set draws. None of them when the default
    set has no drawing at all (there is nothing to be complete against)."""
    wanted = sets.get(default_set)
    if not wanted:
        return []
    return sorted(s for s, names in sets.items() if wanted <= set(names))


def catalogue_qml(sets, png, default_set=DEFAULT_SET):
    """The text of M3IconCatalogue.qml. sets: {set: names with a master}; png: names with an old PNG."""
    lines = [
        '// Generated by contrib/platurum/make_m3_icons.py; do not edit (rerun it after the drawings change).',
        '// The icons of the Material 3 GUI: every name an icon is asked by (M3Icon.iconName) and the drawings it has.',
        '// A set is one style of drawing the icons; the app shows one set at a time (m3.iconSet). A name is drawn from',
        '// the current set, else from the default set, else as its old one-colour PNG (controls/M3Icon.qml).',
        'import QtQuick',
        '',
        'QtObject {',
        f"    readonly property string defaultSet: '{default_set}'",
        '',
        '    // the complete sets: those that draw every name the default set draws. Only a complete set is offered',
        '    // as an icon theme (M3Theme.iconThemes): the app never shows two styles of drawing at once',
        '    readonly property var completeSets: ['
        + ', '.join(f"'{s}'" for s in complete_sets(sets, default_set)) + ']',
        '',
        '    // set -> the names it draws: two-colour masters, laid out as two layers,',
        '    // icons/m3/<set>/<name>.base.svg and <name>.accent.svg',
        '    readonly property var sets: ({',
    ]
    ordered = sorted(sets)
    for i, s in enumerate(ordered):
        lines.append(f"        '{s}': {{ {_names(sets[s])} }}" + (',' if i < len(ordered) - 1 else ''))
    lines += [
        '    })',
        '',
        '    // the names that have an old one-colour drawing: icons/m3/<name>.png',
        '    readonly property var png: ({',
    ]
    ordered = sorted(png)
    for i, n in enumerate(ordered):
        lines.append(f"        '{n}': true" + (',' if i < len(ordered) - 1 else ''))
    lines += ['    })', '}']
    return '\n'.join(lines) + '\n'


def plan(masters_root, icons_dir):
    """What the output must be: ({path relative to icons_dir: text}, {set: names}, png names); raises FormatError,
    and RootError for a masters root that is not one.

    A root without any set is legal (every icon then keeps its old PNG, and the layers there are go). A root that
    does not exist, or that is the directory of one set (masters lie in it directly), is a mistake in the command:
    read as "no set", it would remove every layer of the app."""
    layout = 'the masters root holds one directory per set: <set>/<name>.svg'
    if not os.path.isdir(masters_root):
        raise RootError(f'{masters_root}: no such directory ({layout})')
    stray = sorted(f for f in os.listdir(masters_root)
                   if f.endswith('.svg') and not os.path.isdir(os.path.join(masters_root, f)))
    if stray:
        raise RootError(f'{masters_root}: {stray[0]} lies in the masters root itself ({layout})')
    files, sets = {}, {}
    png = {f[:-4] for f in os.listdir(icons_dir) if f.endswith('.png')}
    set_dirs = sorted(d for d in os.listdir(masters_root) if os.path.isdir(os.path.join(masters_root, d)))
    for s in set_dirs:
        if not NAME.match(s):
            raise FormatError(f'{s}/: the name of a set is lower-case letters, digits and "_"')
        if s in RESERVED_SETS:
            raise FormatError(f'{s}/: "{s}" is a word of the "Icon theme" setting, not the name of a set')
        names = set()
        for f in sorted(os.listdir(os.path.join(masters_root, s))):
            if not f.endswith('.svg'):
                continue
            name = f[:-4]
            if not NAME.match(name):
                raise FormatError(f'{s}/{f}: an icon name is lower-case letters, digits and "_"')
            with open(os.path.join(masters_root, s, f), encoding='utf-8') as fh:
                text = fh.read()
            try:
                base, accent = layers(text, f'{s}/{f}')
            except FormatError as e:
                raise FormatError(f'{s}/{f}: {e}') from None
            files[os.path.join(s, name + '.base.svg')] = base
            files[os.path.join(s, name + '.accent.svg')] = accent
            names.add(name)
        if names:
            sets[s] = names
    return files, sets, png


def _read(path):
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except FileNotFoundError:
        return None


def run(masters_root=MASTERS, icons_dir=ICONS, catalogue=CATALOGUE, check=False, default_set=DEFAULT_SET):
    """Write the output (or, with check, only compare); returns the paths that differ(ed), stale ones included."""
    files, sets, png = plan(masters_root, icons_dir)
    want = {os.path.join(icons_dir, f): text for f, text in files.items()}
    want[catalogue] = catalogue_qml(sets, png, default_set)
    # what is there but must not be: layers without a master, and whole set directories without one
    stale = []
    for d in sorted(os.listdir(icons_dir)):
        sub = os.path.join(icons_dir, d)
        if not os.path.isdir(sub):
            continue
        for f in sorted(os.listdir(sub)):
            if os.path.join(sub, f) not in want:
                stale.append(os.path.join(sub, f))
    changed = [p for p, text in want.items() if _read(p) != text] + stale
    if not check:
        for p in changed:
            if p in want:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, 'w', encoding='utf-8') as f:
                    f.write(want[p])
            else:
                os.remove(p)
        for d in sorted(os.listdir(icons_dir)):
            sub = os.path.join(icons_dir, d)
            if os.path.isdir(sub) and not os.listdir(sub):
                shutil.rmtree(sub)
    return changed


def main(argv):
    args = [a for a in argv if a != '--check']
    check = len(args) != len(argv)
    if len(args) > 1 or any(a.startswith('-') for a in args):
        sys.exit(__doc__)
    masters_root = os.path.abspath(args[0]) if args else MASTERS
    try:
        changed = run(masters_root, check=check)
    except (FormatError, RootError) as e:
        sys.exit(f'make_m3_icons: {e}')
    for p in changed:
        print(('differs: ' if check else 'wrote/removed: ') + os.path.relpath(p, ROOT))
    if check and changed:
        sys.exit(1)
    if not changed:
        print('make_m3_icons: up to date')


if __name__ == '__main__':
    main(sys.argv[1:])
