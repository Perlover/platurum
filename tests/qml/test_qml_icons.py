"""The icons of the Material 3 GUI (BR-82): asked by name, drawn by controls/M3Icon.qml from the current icon set.

Three kinds of cells:

- linters (they read product sources as text, and say so): every icon name the QML asks for is in the catalogue and
  the catalogue has nothing else; the path to the drawings is written in one file; a place whose colour carries a
  meaning or belongs to a coloured container says `mono`; the generated files are what the pipeline writes;
- the masters pipeline (contrib/platurum/make_m3_icons.py), called as a module: the format of a master, the two
  layers, the sets, the removal of what has no master any more; every shipped master is read by Qt's own SVG reader
  and its two layers together cover exactly the master's two colours;
- scenes: the real controls, in a subprocess (offscreen platform, Material style), on a COPY of the Material 3 QML
  and of the icons whose catalogue the pipeline rebuilt from fixture masters (sets of plain rectangles, so every
  expected pixel is known by hand). They prove the two modes of an icon, the switch of the set at runtime with its
  fallback to the default set, that a name without a drawing shows nothing, and the mode each shared control gives
  its icon. Colours expected are literals of the brief and of BR-92: the base is the theme's primary, the amber part
  the icons' amber (on the light theme darker than the mark's, on the dark theme the mark's).

BR-83 (track icons-final): the old one-colour PNG icons, their licence and the third way out of M3Icon (`form` 'png')
are gone. Its cells: no raster icon and no licence is left, and nothing of the catalogue or of M3Icon knows a PNG
(TestNoRasterIcon); every name a place can ask for, read by a second signature (every literal of the Material 3 QML
that is a name of an icon ever shipped), is drawn by both complete sets (TestEveryNameIsDrawnByBothSets); the list of
rasters the mobile interface still shows is closed (TestRastersLeft); the five places that turned an icon round now
show their own drawings, the amber part where the drawing puts it (TestOwnDrawingsInsteadOfTurns, a scene on the
SHIPPED drawings).
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
ICONS = os.path.join(ROOT, 'electrum', 'gui', 'icons', 'm3')
MASTERS = os.path.join(ROOT, 'contrib', 'platurum', 'icon-masters')
M3_DIRS = (M3, os.path.join(ROOT, 'electrum', 'plugins', 'trustedcoin', 'qml_m3'),
           os.path.join(ROOT, 'electrum', 'plugins', 'psbt_nostr', 'qml_m3'))
CATALOGUE = os.path.join(M3, 'M3IconCatalogue.qml')
ICON = os.path.join(M3, 'controls', 'M3Icon.qml')

# the names of the old one-colour PNG icons of icons/m3 as they lay there at ddc7f0b9e (the base of BR-83), written
# out here from the listing of that directory, and the two names whose drawings BR-83 gives a place
OLD_PNG_NAMES = {
    'ac_unit', 'account_balance_wallet', 'account_tree', 'add', 'arrow_back', 'backspace', 'backup', 'bolt',
    'bug_report', 'cancel', 'check', 'check_circle', 'chevron_right', 'close', 'cloud_off', 'content_copy',
    'content_paste', 'delete', 'dns', 'download', 'draw', 'edit', 'error', 'expand_more', 'fingerprint', 'flash_on',
    'folder', 'group', 'help', 'history', 'hub', 'info', 'key', 'link', 'link_off', 'list', 'lock', 'more_vert',
    'north_east', 'open_in_new', 'photo_camera', 'public', 'qr_code', 'qr_code_scanner', 'save', 'schedule', 'search',
    'send', 'settings', 'settings_backup_restore', 'share', 'south_west', 'speed', 'swap_horiz', 'sync',
    'verified_user', 'visibility', 'visibility_off', 'vpn_lock', 'warning'}
NEW_NAMES = {'arrow_forward', 'expand_less'}
# BR-260 (track cloud-place, the brief: «a new `cloud` master in both sets»): the icon of the Google Drive place
CLOUD_PLACE_NAMES = {'cloud'}

# the brief: the base of a two-colour icon is the theme's primary. Its amber part (BR-92, the owner's choice by the
# comparison sheet: "вариант 1"): on the light theme the darker amber #C97B00, on the dark theme the amber of the mark
PRIMARY = {'light': '#36618e', 'dark': '#a0cafd'}
AMBER = {'light': '#c97b00', 'dark': '#ffb938'}
# the amber of the mark itself, as the logo has it: it stays what it was (BR-92), and the icons no longer read it
MARK_AMBER = {'light': '#f2a21b', 'dark': '#ffb938'}


def _pipeline():
    spec = importlib.util.spec_from_file_location(
        'make_m3_icons', os.path.join(ROOT, 'contrib', 'platurum', 'make_m3_icons.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rel(path):
    return os.path.relpath(path, ROOT)


def _qml_files():
    for d in M3_DIRS:
        for root, _dirs, names in os.walk(d):
            for f in sorted(names):
                if f.endswith('.qml'):
                    yield os.path.join(root, f)


def _code(path):
    """The text of a QML file without its // comments (a // inside a string is kept)."""
    out = []
    with open(path, encoding='utf-8') as f:
        for line in f.read().split('\n'):
            quote, i = None, 0
            while i < len(line):
                c = line[i]
                if quote:
                    if c == '\\':
                        i += 1
                    elif c == quote:
                        quote = None
                elif c in '\'"':
                    quote = c
                elif line.startswith('//', i):
                    line = line[:i]
                    break
                i += 1
            out.append(line.rstrip())
    return '\n'.join(out)


# a binding or a declaration of a property that carries an icon name, or a list of them: iconName, leadingIconName,
# _statusIconName, previewIconNames, ... at the start of a statement (not `x.iconName` read inside an expression)
_ICON_BINDING = re.compile(r'(?:^|[{;,(])[ \t]*(?:(?:readonly\s+)?property\s+\w+\s+)?(\w*[iI]conNames?)[ \t]*:', re.M)
_OPENERS = ('?', ':', '+', '(', '||', '&&', ',')
_CONTINUES = ('?', ':', '+', '||', '&&', '.')


def _expression(code, start):
    """The value expression that starts at `start`: to the end of the statement (a ternary may span lines)."""
    depth, quote, i = 0, None, start
    while i < len(code):
        c = code[i]
        if quote:
            if c == '\\':
                i += 1
            elif c == quote:
                quote = None
        elif c in '\'"':
            quote = c
        elif c in '([{':
            depth += 1
        elif c in ')]}':
            if depth == 0:
                break
            depth -= 1
        elif c in ',;' and depth == 0:
            break
        elif c == '\n' and depth == 0:
            before = code[start:i].rstrip()
            after = code[i + 1:].lstrip()
            if not before.endswith(_OPENERS) and not after.startswith(_CONTINUES):
                break
        i += 1
    return code[start:i]


def _names_in(expression):
    """The string literals of an icon expression that are icon names: not '' and not an operand of a comparison."""
    names = []
    for m in re.finditer(r"""(['"])([^'"\\]*)\1""", expression):
        if m.group(2) == '':
            continue
        if re.search(r'[=!]==?\s*$', expression[:m.start()]) or re.match(r'\s*[=!]==?', expression[m.end():]):
            continue
        names.append(m.group(2))
    return names


def used_icon_names():
    """{name: [file:line, ...]} of every icon name the Material 3 QML asks for."""
    used = {}
    for path in _qml_files():
        if path == CATALOGUE:
            continue
        code = _code(path)
        for m in _ICON_BINDING.finditer(code):
            for name in _names_in(_expression(code, m.end())):
                used.setdefault(name, []).append('%s:%d' % (_rel(path), code.count('\n', 0, m.start(1)) + 1))
    return used


def catalogue():
    """(default set, {set: names}) as written in M3IconCatalogue.qml."""
    text = _code(CATALOGUE)
    default = re.search(r"defaultSet: '(\w+)'", text).group(1)
    sets_block = text[text.index('property var sets'):]
    sets = {m.group(1): set(re.findall(r"'(\w+)': true", m.group(2)))
            for m in re.finditer(r"'(\w+)': \{([^}]*)\}", sets_block)}
    return default, sets


def _blocks(code, type_names):
    """(type, line, {own property: expression}) of every `Type { ... }` block of the given types."""
    for m in re.finditer(r'\b(' + '|'.join(type_names) + r')\s*\{', code):
        depth, k = 1, m.end()
        while depth:
            depth += (code[k] == '{') - (code[k] == '}')
            k += 1
        body = code[m.end():k - 1]
        props, d, pos = {}, 0, 0
        for raw in body.split('\n'):
            if d == 0:
                pm = re.match(r'\s*([A-Za-z_][\w.]*)\s*:', raw)
                if pm:
                    props[pm.group(1)] = _expression(body, pos + pm.end())
            d += raw.count('{') - raw.count('}')
            pos += len(raw) + 1
        yield m.group(1), code.count('\n', 0, m.start()) + 1, props


class TestIconNames(unittest.TestCase):
    """linter: the icon names in the QML against the catalogue (texts of product files)."""

    def test_every_name_asked_for_is_in_the_catalogue_and_nothing_else_is(self):
        used = used_icon_names()
        _default, sets = catalogue()
        known = set()
        for names in sets.values():
            known |= names
        self.assertEqual({n: used[n] for n in used if n not in known}, {})
        self.assertEqual(known - set(used), set())

    def test_the_path_to_the_drawings_is_written_in_one_file(self):
        with_path, with_png = set(), set()
        for path in _qml_files():
            code = _code(path)
            if 'icons/m3' in code:
                with_path.add(_rel(path))
            if re.search(r"\.png\b", code):
                with_png.add(_rel(path))
        self.assertEqual(with_path, {_rel(ICON)})
        # '.png' is written only in the path of the TrustedCoin logo (BR-83: M3Icon loads no old drawing); nothing
        # parses a file name any more (the message dialog did)
        self.assertEqual(with_png, {'electrum/plugins/trustedcoin/qml_m3/Disclaimer.qml'})

    def test_no_place_carries_an_icon_as_a_source(self):
        hits = []
        for path in _qml_files():
            code = _code(path)
            for m in re.finditer(r'\b(iconSource|icon\.source|leadingIcon)\b', code):
                hits.append('%s:%d' % (_rel(path), code.count('\n', 0, m.start()) + 1))
            if path != ICON:
                for _type, line, props in _blocks(code, ['M3Icon']):
                    if 'source' in props:
                        hits.append('%s:%d' % (_rel(path), line))
        self.assertEqual(hits, [])


class TestIconModes(unittest.TestCase):
    """linter: which mode a place gives its icon is the visible property `mono` (texts of product files)."""

    # a colour with a meaning (error, success, the amber of Lightning) or the content colour of a coloured container
    MEANING = re.compile(r'\bm3\.(error|success|tertiary|\w+ContainerOn|primaryOn|secondaryOn|tertiaryOn|errorOn|successOn)\b')
    # (type, the property that gives the icon its colour, the property that gives the mode)
    KINDS = (('M3Icon', 'color', 'mono'), ('M3IconButton', 'icon.color', 'mono'), ('M3HelpButton', 'icon.color', 'mono'),
             ('M3Chip', 'iconColor', 'iconMono'))
    # the navigation bar: the brief's decision, all four items in two colours on the pill and beside it
    TWO_COLOUR_ON_A_CONTAINER = {('electrum/gui/qml/components_m3/controls/M3NavigationBar.qml', 'M3Icon')}

    def test_a_colour_with_a_meaning_goes_with_the_one_colour_mode(self):
        missing, seen = [], 0
        for path in _qml_files():
            code = _code(path)
            for type_name, colour, mode in self.KINDS:
                for _type, line, props in _blocks(code, [type_name]):
                    if colour in props and self.MEANING.search(props[colour]):
                        seen += 1
                        if mode not in props and (_rel(path), type_name) not in self.TWO_COLOUR_ON_A_CONTAINER:
                            missing.append('%s:%d %s' % (_rel(path), line, type_name))
        self.assertEqual(missing, [])
        print('places with a colour that carries a meaning or belongs to a container:', seen)
        self.assertGreater(seen, 0)  # (the scan finds its places at all; their number is printed, not asserted)

class TestShippedDrawings(unittest.TestCase):
    """linter: the masters, the layers and the catalogue in the tree (read as text): every master follows the
    format, and the layers and the catalogue are what the pipeline writes from the masters."""

    def test_the_pipeline_has_nothing_to_change(self):
        self.assertEqual([_rel(p) for p in _pipeline().run(check=True)], [])

    def test_the_default_set_draws_the_places_of_the_evidence(self):
        # Addition 1 to the brief: the navigation bar, the three dots of the top bar and a history row are drawn
        # from the default set
        default, sets = catalogue()
        self.assertEqual(default, 'd')
        wanted = {'account_balance_wallet', 'hub', 'history', 'settings', 'more_vert', 'link', 'bolt'}
        self.assertEqual(wanted - sets.get(default, set()), set())

    def test_every_shipped_master_follows_the_format(self):
        mod = _pipeline()
        refused, checked = [], 0
        for s in sorted(os.listdir(MASTERS)):
            for f in sorted(os.listdir(os.path.join(MASTERS, s))):
                checked += 1
                with open(os.path.join(MASTERS, s, f), encoding='utf-8') as fh:
                    try:
                        mod.shapes(fh.read())
                    except mod.FormatError as e:
                        refused.append('%s/%s: %s' % (s, f, e))
        self.assertEqual(refused, [])
        print('masters checked:', checked)
        self.assertGreater(checked, 0)


class TestTheScanners(unittest.TestCase):
    """The two scanners the linters above use, on QML text written here (no product file is read)."""

    def test_the_extractor_reads_every_form_of_a_binding(self):
        # the forms the QML has: a plain literal, a ternary over lines with a comparison, a declaration, a helper
        # property, a field of an object literal, a reference (no name of its own), a list of names over two lines
        # (the icons the choice of the icon theme shows; a list that is not of icon names is not read)
        code = ("M3Icon {\n    iconName: root._style === 'done'\n        ? 'check_circle'\n        : root.ok ? 'sync' : ''\n"
                "    color: 'red'\n}\n"
                "property string iconName: 'warning'\n"
                "readonly property string _statusIconName: _status == 0 ? 'schedule' : ''\n"
                "var d = make({ title: 'T', iconName: 'cancel', text: 'error' })\n"
                "M3Button { iconName: 'send'; text: 'bolt' }\n"
                "M3Icon { iconName: root.iconName }\n"
                "visible: root.iconName !== 'hub'\n"
                "property var previewIconNames: ['south_west',\n                                'north_east']\n"
                "property var titles: ['history']\n")
        found = []
        for m in _ICON_BINDING.finditer(code):
            found += _names_in(_expression(code, m.end()))
        self.assertEqual(found, ['check_circle', 'sync', 'warning', 'schedule', 'cancel', 'send', 'south_west',
                                 'north_east'])

    def test_the_scan_sees_a_place_without_the_mode(self):
        code = ("Rectangle {\n    M3Icon {\n        iconName: 'bolt'\n        color: ok\n            ? m3.tertiaryContainerOn\n"
                "            : m3.surfaceVariantOn\n    }\n    M3Icon { iconName: 'hub' }\n"
                "    M3Icon {\n        color: m3.error\n        mono: true\n    }\n}\n")
        found = [(line, TestIconModes.MEANING.search(props.get('color', '')) is not None, 'mono' in props)
                 for _type, line, props in _blocks(code, ['M3Icon'])]
        self.assertEqual(found, [(2, True, False), (8, False, False), (9, True, True)])


GOOD = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">\n'
        '<rect fill="#36618E" x="2" y="2" width="8" height="20"/>\n'
        '<g id="pair"><path fill="none" stroke="#f2a21b" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"'
        ' d="M14 4V20"/>\n'
        '<circle fill="#F2A21B" cx="19" cy="12" r="2"/></g>\n'
        '</svg>\n')


def _bad(old, new):
    assert old in GOOD
    return GOOD.replace(old, new)


class TestMasterFormat(unittest.TestCase):
    """The format of a master and its two layers (contrib/platurum/make_m3_icons.py, called as a module)."""

    def test_a_master_is_split_by_colour(self):
        base, accent = _pipeline().layers(GOOD, 'x/good.svg')
        head = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">\n'
                '<!-- Generated by contrib/platurum/make_m3_icons.py from x/good.svg; do not edit. -->\n')
        self.assertEqual(base, head + '<rect fill="#000000" x="2" y="2" width="8" height="20"/>\n</svg>\n')
        self.assertEqual(accent, head
                         + '<path fill="none" stroke="#000000" stroke-width="2" stroke-linecap="round"'
                           ' stroke-linejoin="round" d="M14 4V20"/>\n'
                         + '<circle fill="#000000" cx="19" cy="12" r="2"/>\n</svg>\n')

    def test_what_the_format_refuses(self):
        mod = _pipeline()
        refused = {
            'a third colour': _bad('fill="#36618E"', 'fill="#16283A"'),
            'a named colour': _bad('fill="#36618E"', 'fill="black"'),
            'currentColor': _bad('fill="#36618E"', 'fill="currentColor"'),
            'a short colour': _bad('fill="#36618E"', 'fill="#368"'),
            'no fill': _bad('<rect fill="#36618E" ', '<rect '),
            'opacity': _bad('<rect fill="#36618E"', '<rect opacity="0.5" fill="#36618E"'),
            'a transform': _bad('<rect fill="#36618E"', '<rect transform="rotate(5)" fill="#36618E"'),
            'a style': _bad('<rect fill="#36618E"', '<rect style="fill:#36618E" fill="#36618E"'),
            'a group with a transform': _bad('<g id="pair">', '<g transform="scale(2)">'),
            'a stroke without its line cap': _bad(' stroke-linecap="round"', ''),
            'a stroke without its line join': _bad(' stroke-linejoin="round"', ''),
            'a stroked and filled shape': _bad('<path fill="none"', '<path fill="#F2A21B"'),
            'two colours on one shape': _bad('<path fill="none" stroke="#f2a21b"', '<path fill="#36618E" stroke="#f2a21b"'),
            'only one colour': _bad('#36618E', '#F2A21B'),
            'another view box': _bad('viewBox="0 0 24 24"', 'viewBox="0 0 48 48"'),
            'a size on the root': _bad('viewBox="0 0 24 24"', 'viewBox="0 0 24 24" width="24"'),
            'a gradient': _bad('<rect ', '<linearGradient id="g"/><rect '),
            'a text': _bad('<rect ', '<text x="1" y="1">a</text><rect '),
            'an image': _bad('<rect ', '<image href="a.png"/><rect '),
            'a use': _bad('<rect ', '<use href="#pair"/><rect '),
            'a mask': _bad('<rect ', '<mask id="m"/><rect '),
            'a clip path': _bad('<rect ', '<clipPath id="c"/><rect '),
            'not XML': GOOD.replace('</svg>', ''),
        }
        accepted = []
        for what, text in refused.items():
            try:
                mod.shapes(text)
            except mod.FormatError:
                continue
            accepted.append(what)
        self.assertEqual(accepted, [])
        self.assertEqual(len(mod.shapes(GOOD)), 3)  # and the master they were all made from is accepted

CATALOGUE_OF_TWO_SETS = """\
// Generated by contrib/platurum/make_m3_icons.py; do not edit (rerun it after the drawings change).
// The icons of the Material 3 GUI: every name an icon is asked by (M3Icon.iconName) and the drawings it has.
// A set is one style of drawing the icons; the app shows one set at a time (m3.iconSet). A name is drawn from
// the current set, else from the default set, else not at all (controls/M3Icon.qml).
import QtQuick

QtObject {
    readonly property string defaultSet: 'd'

    // the complete sets: those that draw every name the default set draws. Only a complete set is offered
    // as an icon theme (M3Theme.iconThemes): the app never shows two styles of drawing at once
    readonly property var completeSets: ['d']

    // set -> the names it draws: two-colour masters, laid out as two layers,
    // icons/m3/<set>/<name>.base.svg and <name>.accent.svg
    readonly property var sets: ({
        'd': { 'alpha': true, 'gamma': true },
        'other': { 'alpha': true }
    })
}
"""


class TestPipeline(unittest.TestCase):
    """One command lays out every set (the pipeline called as a module, on a temporary tree)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='icons-pipeline-')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.masters = os.path.join(self.tmp, 'masters')
        self.icons = os.path.join(self.tmp, 'icons')
        self.catalogue = os.path.join(self.tmp, 'M3IconCatalogue.qml')
        os.makedirs(self.icons)

    def _master(self, set_name, name, text=GOOD):
        os.makedirs(os.path.join(self.masters, set_name), exist_ok=True)
        with open(os.path.join(self.masters, set_name, name + '.svg'), 'w', encoding='utf-8') as f:
            f.write(text)

    def _tree(self):
        return sorted(os.path.relpath(os.path.join(r, f), self.icons) for r, _d, fs in os.walk(self.icons) for f in fs)

    def _run(self, **kw):
        return _pipeline().run(self.masters, self.icons, self.catalogue, **kw)

    def test_every_set_is_laid_out_and_what_lost_its_master_is_removed(self):
        self._master('d', 'alpha')
        self._master('d', 'gamma')
        self._master('other', 'alpha')
        self._run()
        self.assertEqual(self._tree(), ['d/alpha.accent.svg', 'd/alpha.base.svg',
                                        'd/gamma.accent.svg', 'd/gamma.base.svg',
                                        'other/alpha.accent.svg', 'other/alpha.base.svg'])
        with open(self.catalogue, encoding='utf-8') as f:
            text = f.read()
        # the whole catalogue: the default set, the complete sets, the names of each set, and nothing else (BR-83: no
        # map of old drawings)
        self.assertEqual(text, CATALOGUE_OF_TWO_SETS)
        self.assertEqual(self._run(check=True), [])
        # a master and a whole set go away: their layers go too
        os.remove(os.path.join(self.masters, 'd', 'gamma.svg'))
        shutil.rmtree(os.path.join(self.masters, 'other'))
        differing = sorted(os.path.relpath(p, self.tmp) for p in self._run(check=True))
        self.assertEqual(differing, ['M3IconCatalogue.qml', 'icons/d/gamma.accent.svg', 'icons/d/gamma.base.svg',
                                     'icons/other/alpha.accent.svg', 'icons/other/alpha.base.svg'])
        self._run()
        self.assertEqual(self._tree(), ['d/alpha.accent.svg', 'd/alpha.base.svg'])

    def test_a_master_out_of_the_format_stops_the_run_and_names_the_file(self):
        self._master('d', 'alpha')
        self._master('d', 'broken', GOOD.replace('fill="#36618E"', 'fill="#000000"'))
        mod = _pipeline()
        with self.assertRaises(mod.FormatError) as raised:
            mod.run(self.masters, self.icons, self.catalogue)
        self.assertEqual(str(raised.exception), 'd/broken.svg: <rect> fill="#000000" is not #36618E or #F2A21B')
        self.assertEqual(self._tree(), [])  # nothing was written

    def _laid_out(self):
        """Two sets laid out; returns what is there now: the files and the text of the catalogue."""
        self._master('d', 'alpha')
        self._master('other', 'alpha')
        self._run()
        return self._there()

    def _there(self):
        with open(self.catalogue, encoding='utf-8') as f:
            return self._tree(), f.read()

    def _refusal(self, masters_root, **kw):
        """What the pipeline answers to a masters root: None when it ran, else (the kind of the error, its text)."""
        try:
            _pipeline().run(masters_root, self.icons, self.catalogue, **kw)
        except Exception as e:
            return type(e).__name__, str(e)
        return None

    def test_a_masters_root_that_does_not_exist_is_refused_and_nothing_is_removed(self):
        before = self._laid_out()
        self.assertEqual(before[0], ['d/alpha.accent.svg', 'd/alpha.base.svg',
                                     'other/alpha.accent.svg', 'other/alpha.base.svg'])
        missing = os.path.join(self.tmp, 'mastres')  # a mistyped path
        for check in (False, True):
            with self.subTest(check=check):
                self.assertEqual((self._refusal(missing, check=check), self._there()),
                                 (('RootError', missing + ': no such directory (the masters root holds one directory'
                                                          ' per set: <set>/<name>.svg)'), before))

    def test_the_directory_of_a_set_given_as_the_root_is_refused_and_nothing_is_removed(self):
        before = self._laid_out()
        one_set = os.path.join(self.masters, 'd')
        for check in (False, True):
            with self.subTest(check=check):
                self.assertEqual((self._refusal(one_set, check=check), self._there()),
                                 (('RootError', one_set + ': alpha.svg lies in the masters root itself (the masters'
                                                          ' root holds one directory per set: <set>/<name>.svg)'),
                                  before))

    def test_the_command_ends_with_the_refusal(self):
        # (with --check the command writes nothing, whatever it decides; without a root given it would lay out the
        # tree of the test run itself)
        mod = _pipeline()
        missing = os.path.join(self.tmp, 'mastres')
        with self.assertRaises(SystemExit) as raised:
            mod.main([missing, '--check'])
        # a text as the exit code: Python prints it on the error output and exits with status 1
        self.assertEqual(raised.exception.code, 'make_m3_icons: ' + missing + ': no such directory (the masters root'
                                                ' holds one directory per set: <set>/<name>.svg)')

    def test_an_empty_masters_root_is_refused_and_nothing_is_removed(self):
        # BR-83: there is no other drawing of an icon, so a root without a set would blank every icon of the app
        before = self._laid_out()
        empty = os.path.join(self.tmp, 'empty')
        os.makedirs(os.path.join(empty, 'd'))  # a set directory without a master is not a set
        with open(os.path.join(empty, 'README'), 'w', encoding='utf-8') as f:
            f.write('a file that is not a master may lie in the root\n')
        for check in (False, True):
            with self.subTest(check=check):
                self.assertEqual((self._refusal(empty, check=check), self._there()),
                                 (('RootError', empty + ': holds no set with a master (the masters root holds one'
                                                        ' directory per set: <set>/<name>.svg)'), before))


# ------------------------------------------------------------------------------- BR-83: no raster icon is left
RASTER = re.compile(r'\.(?:png|jpe?g|webp|gif|bmp|ico)$', re.I)


def _files_under(*dirs):
    for d in dirs:
        for root, _dirs, names in os.walk(d):
            for f in sorted(names):
                yield os.path.join(root, f)


def _plugin_qml_dirs():
    plugins = os.path.join(ROOT, 'electrum', 'plugins')
    return [os.path.join(plugins, d, 'qml_m3') for d in sorted(os.listdir(plugins))
            if os.path.isdir(os.path.join(plugins, d, 'qml_m3'))]


class TestNoRasterIcon(unittest.TestCase):
    """BR-83, acceptance 1: the icons of the app are the two layers of the drawings of the sets and nothing else — no
    PNG, no licence of Material Symbols (a listing of the tree, no file is read); and neither the catalogue nor M3Icon
    knows an old drawing (linter: their texts)."""

    def test_the_icon_directory_holds_the_layers_of_the_sets_and_nothing_else(self):
        """(a listing of the tree)"""
        top = sorted(os.listdir(ICONS))
        others = [_rel(f) for f in _files_under(ICONS)
                  if not re.fullmatch(r'[cd]/[a-z][a-z0-9_]*\.(?:base|accent)\.svg', os.path.relpath(f, ICONS))]
        self.assertEqual((top, others), (['c', 'd'], []))

    def test_nothing_named_after_material_symbols_lies_in_what_the_app_is_built_from(self):
        """(a listing of the tree: electrum/ is the source of the build, contrib/android its resources)"""
        found = [_rel(f) for f in _files_under(os.path.join(ROOT, 'electrum'), os.path.join(ROOT, 'contrib', 'android'))
                 if re.search(r'material', os.path.basename(f), re.I)]
        self.assertEqual(found, [])

    def test_neither_the_catalogue_nor_the_icon_knows_an_old_drawing(self):
        """linter: the code of M3IconCatalogue.qml and of M3Icon.qml (comments left out) never says png"""
        self.assertEqual({_rel(f): re.findall(r'png', _code(f), re.I) for f in (CATALOGUE, ICON)},
                         {_rel(CATALOGUE): [], _rel(ICON): []})


class TestEveryNameIsDrawnByBothSets(unittest.TestCase):
    """linter: BR-83, acceptance 2, by a second signature beside the scanner of the cells — every string literal of the
    Material 3 QML (comments left out, the catalogue too) that is the name of an icon ever shipped (the old PNG names
    and the two new ones, written out in OLD_PNG_NAMES and NEW_NAMES) is drawn by BOTH complete sets: both layers of
    its drawing lie in icons/m3/c and icons/m3/d."""

    def test_every_literal_that_names_an_icon_is_drawn_by_c_and_d(self):
        named, places = OLD_PNG_NAMES | NEW_NAMES | CLOUD_PLACE_NAMES, {}
        for path in _qml_files():
            if path == CATALOGUE:
                continue
            code = _code(path)
            for m in re.finditer(r"""(['"])([a-z][a-z0-9_]*)\1""", code):
                if m.group(2) in named:
                    places.setdefault(m.group(2), set()).add('%s:%d' % (_rel(path), code.count('\n', 0, m.start()) + 1))
        undrawn = {name: sorted(where) for name, where in places.items()
                   if not all(os.path.isfile(os.path.join(ICONS, s, name + '.' + layer + '.svg'))
                              for s in ('c', 'd') for layer in ('base', 'accent'))}
        self.assertEqual(undrawn, {})
        # the two signatures find the same names: the scanner of the bindings and this one
        self.assertEqual(sorted(places), sorted(used_icon_names()))
        print('names the literals of the QML give:', len(places))


class TestRastersLeft(unittest.TestCase):
    """linter: BR-83, acceptance 4 — the list of the rasters the mobile interface still shows is closed (the texts of
    the Material 3 QML of the app and of the plugins, and of the Python of the mobile GUI, comments left out). What
    is left, each for its reason: the QR code (drawn by the program: the image provider qrgen), the pie chart (a
    Canvas), the large picture of an Android notification (Android wants a bitmap), the TrustedCoin logo of the 2FA
    wizard (another company's mark: it stays, the coordinator's decision of 21.11.2026), and the tick of Qt's own
    check box (CheckDelegate of M3CheckRow; CheckBox of M3CheckOpenRow, BR-375). Anything new of any of these
    kinds — a raster file in the QML trees, a literal path to a raster, an image provider, a Canvas, a raster file named by the Python, a Qt control of the Material style that
    shows a picture of Qt, an element that shows a picture at all — turns the cell red, to be looked at."""

    # the controls of Qt's Material style (Qt 6.10) that show a raster of Qt's own: ComboBox (drop-indicator.png),
    # SearchField (search-magnifier.png, close_circle.png), CheckBox and CheckDelegate (impl/CheckIndicator.qml:
    # check.png), TreeViewDelegate and a MenuItem that opens a sub-menu (arrow-indicator.png), a checkable MenuItem
    # (check.png); read in the image of the cells (electrum-m3-qml:6.10), QtQuick/Controls/Material/*.qml
    QT_PICTURES = ('ComboBox', 'SearchField', 'CheckBox', 'CheckDelegate', 'TreeViewDelegate')

    def register(self):
        dirs = [M3] + _plugin_qml_dirs()
        found = {'raster files in the QML trees': set(), 'literal raster paths': set(), 'image providers asked': set(),
                 'canvases': set(), 'pictures of Qt': set(), 'elements that show a picture': set()}
        for f in _files_under(*dirs):
            if RASTER.search(f):
                found['raster files in the QML trees'].add(_rel(f))
            if not f.endswith('.qml'):
                continue
            code, rel = _code(f), _rel(f)
            for m in re.finditer(r"""(['"])([^'"\n]*)\1""", code):
                if RASTER.search(m.group(2)):
                    found['literal raster paths'].add((rel, m.group(2)))
            for m in re.finditer(r'image://(\w+)/', code):
                found['image providers asked'].add((rel, m.group(1)))
            if re.search(r'\bCanvas\s*\{', code):
                found['canvases'].add(rel)
            for m in re.finditer(r'\b(' + '|'.join(self.QT_PICTURES) + r')\s*\{', code):
                found['pictures of Qt'].add((rel, m.group(1)))
            for _type, line, props in _blocks(code, ['MenuItem', 'M3MenuItem']):
                if 'checkable' in props and props['checkable'].strip() != 'false':
                    found['pictures of Qt'].add((rel, 'a checkable MenuItem'))
            for m in re.finditer(r'\b(?:M3Menu|Menu)\s*\{', code):
                depth, k = 1, m.end()
                while depth and k < len(code):
                    depth += (code[k] == '{') - (code[k] == '}')
                    k += 1
                if re.search(r'\bMenu\s*\{', code[m.end():k - 1]):
                    found['pictures of Qt'].add((rel, 'a sub-menu'))
            for m in re.finditer(r'\b(Image|IconImage|BorderImage|AnimatedImage|AnimatedSprite)\s*\{', code):
                found['elements that show a picture'].add((rel, m.group(1)))
        python = {'raster files named by the Python of the mobile GUI': set(), 'image providers registered': set()}
        qml_py = os.path.join(ROOT, 'electrum', 'gui', 'qml')
        for f in sorted(os.listdir(qml_py)):
            if not f.endswith('.py'):
                continue
            with open(os.path.join(qml_py, f), encoding='utf-8') as fh:
                text = '\n'.join(line for line in fh.read().split('\n') if not line.lstrip().startswith('#'))
            for m in re.finditer(r"""(['"])([^'"\n]*)\1""", text):
                if RASTER.search(m.group(2)):
                    python['raster files named by the Python of the mobile GUI'].add(os.path.basename(m.group(2)))
            for m in re.finditer(r"""addImageProvider\(\s*['"](\w+)['"]""", text):
                python['image providers registered'].add(m.group(1))
        found.update(python)
        return found

    def test_the_rasters_left_are_the_five_of_the_brief(self):
        m3 = 'electrum/gui/qml/components_m3/'
        trustedcoin = 'electrum/plugins/trustedcoin/qml_m3/Disclaimer.qml'
        self.assertEqual(self.register(), {
            'raster files in the QML trees': set(),
            # the TrustedCoin logo (the file lies beside the plugin, outside qml_m3)
            'literal raster paths': {(trustedcoin, '../trustedcoin-wizard.png')},
            # the QR code, drawn by the program
            # (+ 'qrexact': lnurl-success D8″, a service's reply drawn exactly)
            'image providers asked': {(m3 + 'controls/M3QRImage.qml', 'qrgen'), (m3 + 'controls/M3QRImage.qml', 'qrexact')},
            'image providers registered': {'qrgen', 'qrexact'},
            # the pie chart, drawn by the program
            'canvases': {m3 + 'controls/M3Piechart.qml'},
            # the large picture of a notification
            'raster files named by the Python of the mobile GUI': {'platurum_notification_large.png'},
            # the tick of Qt's own check box
            'pictures of Qt': {(m3 + 'controls/M3CheckRow.qml', 'CheckDelegate'),
                               (m3 + 'controls/M3CheckOpenRow.qml', 'CheckBox')},  # BR-375: the box of a backup place
            # what can show a picture: the brand pictures from their SVG masters (M3VectorImage), the QR code, the two
            # layers of an icon, the strands of the busy indicator (SVG), the TrustedCoin logo
            'elements that show a picture': {(m3 + 'controls/M3VectorImage.qml', 'Image'),
                                             (m3 + 'controls/M3QRImage.qml', 'Image'),
                                             (m3 + 'controls/M3Icon.qml', 'IconImage'),
                                             (m3 + 'controls/M3BusyIndicator.qml', 'IconImage'),
                                             (trustedcoin, 'Image')},
        })

    def test_the_register_sees_each_kind_in_text_written_here(self):
        """(the scanners of the register on QML written here: a new raster of each kind is found)"""
        code = ("Item {\n    Image { source: '../x.png' }\n    Image { source: 'image://other/' + a }\n"
                "    Canvas { }\n    ComboBox { }\n    MenuItem { checkable: true }\n"
                "    M3Menu { Menu { title: 'b' } }\n    BorderImage { }\n}\n")
        tmp = tempfile.mkdtemp(prefix='icons-register-')
        self.addCleanup(shutil.rmtree, tmp)
        with open(os.path.join(tmp, 'Probe.qml'), 'w', encoding='utf-8') as f:
            f.write(code)
        global M3
        saved, M3 = M3, tmp
        try:
            found = self.register()
        finally:
            M3 = saved
        rel = _rel(os.path.join(tmp, 'Probe.qml'))
        self.assertEqual({k: {x for x in v if (x[0] if isinstance(x, tuple) else x) == rel}
                          for k, v in found.items() if k not in ('raster files named by the Python of the mobile GUI',
                                                                 'image providers registered')}, {
            'raster files in the QML trees': set(),
            'literal raster paths': {(rel, '../x.png')},
            'image providers asked': {(rel, 'other')},
            'canvases': {rel},
            'pictures of Qt': {(rel, 'ComboBox'), (rel, 'a checkable MenuItem'), (rel, 'a sub-menu')},
            'elements that show a picture': {(rel, 'Image'), (rel, 'BorderImage')},
        })


# ------------------------------------------------------------------------------- every shipped master, read by Qt itself
_READ_SCRIPT = r'''
import json, os, sys
from PyQt6.QtCore import QSize
from PyQt6.QtGui import QGuiApplication, QImage, QImageReader

app = QGuiApplication(sys.argv[:1])
masters, icons = sys.argv[1], sys.argv[2]
SIDE = 96
BASE, ACCENT = (0x36, 0x61, 0x8E), (0xF2, 0xA2, 0x1B)

def read(path):
    r = QImageReader(path)
    fmt = bytes(r.format()).decode()  # the handler Qt chose for the file
    r.setScaledSize(QSize(SIDE, SIDE))
    img = r.read()
    if img.isNull():
        return None, r.errorString(), fmt
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    return img.constBits().asstring(SIDE * SIDE * 4), '', fmt

out = {}
for s in sorted(os.listdir(masters)):
    for f in sorted(os.listdir(os.path.join(masters, s))):
        name = f[:-4]
        m, err_m, fmt = read(os.path.join(masters, s, f))
        b, err_b, _ = read(os.path.join(icons, s, name + '.base.svg'))
        a, err_a, _ = read(os.path.join(icons, s, name + '.accent.svg'))
        if m is None or b is None or a is None:
            out[s + '/' + name] = {'error': err_m or err_b or err_a}
            continue
        pure_base = pure_accent = empty = wrong = 0
        for i in range(0, len(m), 4):
            rgb, alpha = (m[i], m[i + 1], m[i + 2]), m[i + 3]
            if alpha == 255 and rgb == BASE:
                pure_base += 1
                wrong += not (b[i + 3] == 255 and a[i + 3] == 0)
            elif alpha == 255 and rgb == ACCENT:
                pure_accent += 1
                wrong += not (a[i + 3] == 255 and b[i + 3] == 0)
            elif alpha == 0:
                empty += 1
                wrong += not (a[i + 3] == 0 and b[i + 3] == 0)
        out[s + '/' + name] = {'format': fmt, 'base': pure_base, 'accent': pure_accent, 'empty': empty, 'wrong': wrong}
print('JSON ' + json.dumps(out))
'''


def _subprocess(script, args, env=None):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material', **(env or {}))
    proc = subprocess.run([sys.executable, '-c', script] + args, capture_output=True, text=True, env=env, timeout=180)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    return json.loads(lines[-1][5:]), proc.stderr


class TestMastersAreReadByQt(unittest.TestCase):
    """Qt's own SVG reader (not rsvg) draws every shipped master and its two layers: wherever the master is plainly
    the base colour, the base layer is opaque and the accent layer empty, and the other way round; where the master
    is empty, both layers are."""

    @classmethod
    def setUpClass(cls):
        cls.out, _err = _subprocess(_READ_SCRIPT, [MASTERS, ICONS])

    def test_every_master_of_every_set_was_read(self):
        shipped = sorted(s + '/' + f[:-4] for s in os.listdir(MASTERS) for f in os.listdir(os.path.join(MASTERS, s)))
        self.assertEqual(sorted(self.out), shipped)
        self.assertEqual({k: v['error'] for k, v in self.out.items() if 'error' in v}, {})
        self.assertEqual({v['format'] for v in self.out.values()}, {'svg'})

    def test_the_layers_cover_the_colours_of_the_master(self):
        self.assertEqual({k: v['wrong'] for k, v in self.out.items() if v.get('wrong') != 0}, {})
        # the comparison had something to compare: every master shows both colours and an empty ground
        self.assertEqual({k: v for k, v in self.out.items() if not (v['base'] and v['accent'] and v['empty'])}, {})


# ------------------------------------------------------------------------------------------------------------ scenes
# Fixture masters: plain rectangles on the 24 grid, so that a pixel in the middle of a part is that part's colour.
def _rects(base, accent):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">\n'
            '<rect fill="#36618E" x="%d" y="%d" width="%d" height="%d"/>\n'
            '<rect fill="#F2A21B" x="%d" y="%d" width="%d" height="%d"/>\n</svg>\n' % (base + accent))


LEFT_RIGHT = _rects((2, 2, 8, 20), (14, 2, 8, 20))   # base: the left bar, amber: the right bar
TOP_BOTTOM = _rects((2, 2, 20, 8), (2, 14, 20, 8))   # base: the top bar, amber: the bottom bar
CORNERS = _rects((2, 2, 8, 8), (14, 14, 8, 8))       # base: the top left square, amber: the bottom right square
# (besides the fixture names, every real name the shared controls of the scenes show: there is no other drawing of an
# icon than a set's, BR-83)
_DEFAULT_SET = {'fx_two': LEFT_RIGHT, 'fx_default_only': CORNERS, 'info': LEFT_RIGHT, 'warning': LEFT_RIGHT,
                'arrow_back': LEFT_RIGHT, 'more_vert': LEFT_RIGHT, 'backspace': LEFT_RIGHT, 'sync': LEFT_RIGHT,
                'check_circle': LEFT_RIGHT, 'link': LEFT_RIGHT}
FIXTURE_SETS = {
    # the default set
    'd': _DEFAULT_SET,
    # another theme (BR-85): a COMPLETE set, so it can be the current one. It draws every name of the default set,
    # fx_two differently; it also draws fx_alt_only, which has no other drawing at all
    'c': dict(_DEFAULT_SET, fx_two=TOP_BOTTOM, fx_alt_only=LEFT_RIGHT),
    # a set that is not complete: it lacks most names of the default set. It cannot be the current set; an icon
    # can be given it (M3Icon.iconSet)
    'alt': {'fx_two': TOP_BOTTOM, 'fx_alt_only': LEFT_RIGHT},
}
# points of a 24 dp icon, in dp from its corner, and the part of each fixture drawing that lies there
POINTS = {'left': (6, 12), 'right': (18, 12), 'top': (12, 6), 'bottom': (12, 18), 'top_left': (6, 6),
          'bottom_right': (18, 18), 'middle': (12, 12)}

_SCENE_SCRIPT = r'''
import json, os, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication, QColor, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtQuick import QQuickWindow

m3dir, scene, theme = sys.argv[1], sys.argv[2], sys.argv[3]


class Dummy(QObject):
    pass


class Config(QObject):
    m3IconThemeChanged = pyqtSignal()
    _icon_theme = 'd'
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return theme
    @pyqtProperty(int, constant=True)
    def m3TextScale(self): return 100
    @pyqtProperty(str, notify=m3IconThemeChanged)
    def m3IconTheme(self): return self._icon_theme
    @m3IconTheme.setter
    def m3IconTheme(self, value):
        self._icon_theme = value
        self.m3IconThemeChanged.emit()


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
engine = QQmlEngine()
warnings = []  # everything Qt and the QML say: console.warn, binding errors, missing files
qInstallMessageHandler(lambda _type, _context, text: warnings.append(text))
objs = [Config(), AppController()]
for name, o in zip(('Config', 'AppController'), objs):
    engine.rootContext().setContextProperty(name, o)
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.impl\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)


def settle(seconds=0.6):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


def shot():
    """every device pixel of every icon cell: {icon: [rows of '#rrggbb']} is too much; the cells ask for points and
    for whole squares, so the window is kept as an image and read here"""
    return w.grabWindow()


def measure():
    settle()
    img = shot()
    k = w.devicePixelRatio()
    state = json.loads(w.state())
    points = {}
    for icon in state['icons']:
        x0, y0, size = icon['x'], icon['y'], icon['size']
        pts = {}
        for name, (px, py) in json.loads(sys.argv[4]).items():
            x = int((x0 + px * size / 24) * k + k / 2)
            y = int((y0 + py * size / 24) * k + k / 2)
            pts[name] = QColor(img.pixel(x, y)).name()
        icon['points'] = pts
    for ref in state['references']:
        # the box of the item and a pixel around it
        ref['square'] = [[QColor(img.pixel(int(ref['x'] * k) - 1 + i, int(ref['y'] * k) - 1 + j)).name()
                          for i in range(int(ref['w'] * k) + 2)] for j in range(int(ref['h'] * k) + 2)]
    return state


out = {'density': w.devicePixelRatio(), 'default': measure()}
for name in json.loads(sys.argv[5]):
    w.setProperty('wantedSet', name)
    out[name] = measure()
out['warnings'] = warnings
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''

BG = '#e0e0e0'      # the ground of the scene
INK = '#ba1a1a'     # the one colour the scene gives its one-colour icons

_SCENE = r"""
ApplicationWindow {
    id: app
    width: 400
    height: 760
    visible: true
    color: '%BG%'
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn

    // the switch of the icon set, as the Settings row does it: one assignment to the setting
    property string wantedSet: ''
    onWantedSetChanged: Config.m3IconTheme = wantedSet

    // --- the icon itself: every case at a whole number of dp, 40 dp apart
    Item {
        id: icons
        M3Icon { objectName: 'two'; x: 8; y: 8; iconName: 'fx_two'; color: '%INK%' }
        M3Icon { objectName: 'mono'; x: 48; y: 8; iconName: 'fx_two'; color: '%INK%'; mono: true }
        M3Icon { objectName: 'disabled'; x: 88; y: 8; iconName: 'fx_two'; color: '%INK%'; enabled: false }
        M3Icon { objectName: 'small'; x: 128; y: 8; iconName: 'fx_two'; color: '%INK%'; size: 16 }
        M3Icon { objectName: 'eighteen'; x: 168; y: 8; iconName: 'fx_two'; color: '%INK%'; size: 18 }
        M3Icon { objectName: 'large'; x: 208; y: 8; iconName: 'fx_two'; color: '%INK%'; size: 48 }
        M3Icon { objectName: 'default_only'; x: 8; y: 64; iconName: 'fx_default_only'; color: '%INK%' }
        M3Icon { objectName: 'nameless'; x: 88; y: 64; color: '%INK%' }
        M3Icon { objectName: 'unknown'; x: 128; y: 64; iconName: 'fx_nowhere'; color: '%INK%' }
        // an icon the place gives a set that is not complete (the current set never is one)
        M3Icon { objectName: 'given_alt'; x: 248; y: 64; iconName: 'fx_default_only'; iconSet: 'alt'; color: '%INK%' }
    }

    // --- a layer is drawn as Qt draws the file: the icon in black beside its two layer files shown by plain Images
    // (whole numbers of dp that are whole pixels at density 2.625 too)
    Item {
        id: references
        M3Icon { objectName: 'layers'; x: 8; y: 96; size: 18; iconName: 'fx_two'; color: 'black'; mono: true }
        Item {
            objectName: 'layers_by_qt'; x: 48; y: 96; width: 18; height: 18
            readonly property int size: 18
            Image { sourceSize: Qt.size(18, 18); source: Qt.resolvedUrl('../../icons/m3/d/fx_two.base.svg') }
            Image { sourceSize: Qt.size(18, 18); source: Qt.resolvedUrl('../../icons/m3/d/fx_two.accent.svg') }
        }
        // a vector picture in a box (M3VectorImage) beside the same file shown by a plain Image of the size Qt draws it
        // at, placed by hand where the middle of the box falls on whole screen pixels. The picture is a square that
        // fits the height of the box, 36 dp: 36 / 95 / 108 px at density 1 / 2.625 / 3 (94.5 px are drawn as 95).
        // Its place across, in px from the left of the box, is half of what the box has left:
        //   box 52 dp (52 / 136.5 / 156 px) wide: 8 / 20.75 / 24 px, so 8 / 21 / 24 px, which is 8 dp at every density;
        //   box 51 dp (51 / 133.875 / 153 px) wide: 7.5 / 19.4375 / 22.5 px, so 8 / 19 / 23 px;
        //   box 40 x 40 dp (40 / 105 / 120 px) with fill 0.9, the picture again 36 dp: 2 / 5 / 6 px
        M3VectorImage { objectName: 'vector_even'; x: 8; y: 124; width: 52; height: 36
                        source: Qt.resolvedUrl('../../icons/m3/d/fx_two.base.svg') }
        Item {
            objectName: 'vector_even_by_qt'; x: 64; y: 124; width: 52; height: 36
            Image { x: 8; sourceSize: Qt.size(36, 36); source: Qt.resolvedUrl('../../icons/m3/d/fx_two.base.svg') }
        }
        M3VectorImage { objectName: 'vector_odd'; x: 120; y: 124; width: 51; height: 36
                        source: Qt.resolvedUrl('../../icons/m3/d/fx_two.base.svg') }
        Item {
            objectName: 'vector_odd_by_qt'; x: 176; y: 124; width: 51; height: 36
            Image { x: ({ '1': 8, '2.625': 19, '3': 23 })['' + Screen.devicePixelRatio] / Screen.devicePixelRatio
                    sourceSize: Qt.size(36, 36); source: Qt.resolvedUrl('../../icons/m3/d/fx_two.base.svg') }
        }
        M3VectorImage { objectName: 'vector_fill'; x: 232; y: 124; width: 40; height: 40; fill: 0.9
                        source: Qt.resolvedUrl('../../icons/m3/d/fx_two.base.svg') }
        Item {
            objectName: 'vector_fill_by_qt'; x: 280; y: 124; width: 40; height: 40
            Image { x: ({ '1': 2, '2.625': 5, '3': 6 })['' + Screen.devicePixelRatio] / Screen.devicePixelRatio; y: x
                    sourceSize: Qt.size(36, 36); source: Qt.resolvedUrl('../../icons/m3/d/fx_two.base.svg') }
        }
    }

    // --- the label of a button: M3IconLabel beside Qt's own IconLabel with the same icon, text, font and size
    Item {
        id: labels
        y: 900
        Repeater {
            model: [ { w: 112, h: 24, t: 'Receive', left: false }, { w: 113, h: 24, t: 'Receive', left: false },
                     { w: 103, h: 25, t: 'A', left: false }, { w: 104, h: 27, t: 'Send it', left: false },
                     { w: 60, h: 24, t: 'A text too long for it', left: false },
                     { w: 169, h: 25, t: 'Share', left: true }, { w: 90, h: 24, t: 'A text too long for it', left: true },
                     { w: 77, h: 24, t: '', left: false } ]
            Item {
                id: pair
                required property var modelData
                required property int index
                y: index * 40
                M3IconLabel {
                    id: ours
                    width: pair.modelData.w; height: pair.modelData.h; spacing: 8; alignLeft: pair.modelData.left
                    iconName: 'fx_two'; iconSize: 18; text: pair.modelData.t; font.pixelSize: 14; color: 'black'
                }
                IconLabel {
                    id: theirs
                    x: 200
                    width: pair.modelData.w; height: pair.modelData.h; spacing: 8
                    alignment: pair.modelData.left ? Qt.AlignLeft : Qt.AlignCenter
                    icon.source: Qt.resolvedUrl('../../reference_icon.png'); icon.width: 18; icon.height: 18
                    text: pair.modelData.t; font.pixelSize: 14; color: 'black'
                }
                function geometry(label) {
                    var out = { implicitWidth: label.implicitWidth, implicitHeight: label.implicitHeight }
                    for (var i = 0; i < label.children.length; i++) {
                        var c = label.children[i]
                        if (!c.visible)
                            continue
                        if (c.text !== undefined)
                            out.text = [c.x, c.y, c.width, c.height, c.horizontalAlignment, c.verticalAlignment,
                                        c.elide, c.truncated, c.text]
                        else
                            out.icon = [c.x, c.y]
                    }
                    return out
                }
                function both() { return { ours: geometry(ours), theirs: geometry(theirs) } }
            }
        }
    }

    // --- a checkable item of a menu: M3MenuItem beside Qt's own MenuItem with the same icon, text, font and width,
    // and Qt's item without a check mark; as written and mirrored (the check mark stands at the start of the item)
    Item {
        id: menuItems
        y: 1300
        Repeater {
            model: [false, true]
            Item {
                id: trio
                required property bool modelData
                required property int index
                y: index * 60
                LayoutMirroring.enabled: modelData
                LayoutMirroring.childrenInherit: true
                M3MenuItem { id: ourItem; width: 220; checkable: true; text: 'Save'; iconName: 'fx_two' }
                MenuItem { id: theirItem; x: 240; width: 220; checkable: true; text: 'Save'
                           icon.source: Qt.resolvedUrl('../../reference_icon.png') }
                MenuItem { id: plainItem; x: 480; width: 220; text: 'Save'
                           icon.source: Qt.resolvedUrl('../../reference_icon.png') }
                // where the icon and the text of an item stand in it, and the width its label asks for
                function layout(control) {
                    var label = control.contentItem, out = { labelImplicitWidth: label.implicitWidth }
                    for (var i = 0; i < label.children.length; i++) {
                        var c = label.children[i]
                        if (!c.visible)
                            continue
                        if (c.text !== undefined)
                            out.text = [label.x + c.x, label.y + c.y, c.width, c.height]
                        else
                            out.icon = [label.x + c.x, label.y + c.y]
                    }
                    return out
                }
                function all() {
                    return { mirrored: ourItem.mirrored && theirItem.mirrored && plainItem.mirrored,
                             ours: layout(ourItem), theirs: layout(theirItem), plain: layout(plainItem),
                             mark: theirItem.indicator.width, spacing: theirItem.spacing }
                }
            }
        }
    }
    // Qt's own item of a menu, disabled: the colour it gives its icon is the colour a disabled M3MenuItem must give
    MenuItem { id: qtDisabledItem; visible: false; enabled: false; text: 'a' }
    // --- an item that opens a sub-menu (a Menu makes such an item itself, from its delegate): M3MenuItem beside Qt's
    // own, with a title too long for the item, so that the room kept for the arrow at its end decides where the
    // text is cut
    Menu {
        id: theirMenu
        Menu { title: 'A sub-menu with a title too long for it' }
    }
    Menu {
        id: ourMenu
        delegate: M3MenuItem {}
        Menu { title: 'A sub-menu with a title too long for it' }
    }
    // (the items of a menu that is not open are not visible: the text is read whether it is shown or not)
    function subMenuItem(control) {
        var label = control.contentItem
        for (var i = 0; i < label.children.length; i++) {
            var c = label.children[i]
            if (c.text !== undefined)
                return { opens: control.subMenu !== null, width: control.width,
                         paddings: control.leftPadding + control.rightPadding, arrow: control.arrow.width,
                         spacing: control.spacing, labelImplicitWidth: label.implicitWidth,
                         text: [label.x + c.x, label.y + c.y, c.width, c.height], cut: c.truncated }
        }
        return {}
    }

    // --- the shared controls, each with an icon that has a two-colour drawing in the fixture sets
    Column {
        id: controls
        y: 176
        width: parent.width
        M3TopAppBar { objectName: 'top_bar'; width: parent.width; title: 'T'; showBack: true }
        Row {
            M3IconButton { objectName: 'icon_button'; iconName: 'fx_two' }
            M3IconButton { objectName: 'icon_button_mono'; iconName: 'fx_two'; mono: true }
            M3IconButton { objectName: 'icon_button_disabled'; iconName: 'fx_two'; enabled: false }
        }
        Row {
            M3Button { objectName: 'button_filled'; variant: 'filled'; text: 'a'; iconName: 'fx_two' }
            M3Button { objectName: 'button_tonal'; variant: 'tonal'; text: 'a'; iconName: 'fx_two' }
            M3Button { objectName: 'button_outlined'; variant: 'outlined'; text: 'a'; iconName: 'fx_two' }
            M3Button { objectName: 'button_text'; variant: 'text'; text: 'a'; iconName: 'fx_two' }
            M3Button { objectName: 'button_outlined_disabled'; variant: 'outlined'; text: 'a'; iconName: 'fx_two'; enabled: false }
        }
        Row {
            M3Chip { objectName: 'chip'; text: 'a'; iconName: 'fx_two' }
            M3Chip { objectName: 'chip_checked'; text: 'a'; iconName: 'fx_two'; checkable: true; checked: true }
            M3Chip { objectName: 'chip_error'; text: 'a'; iconName: 'fx_two'; tone: 'error' }
            M3Chip { objectName: 'chip_tertiary'; text: 'a'; iconName: 'fx_two'; tone: 'tertiary' }
        }
        M3NavigationBar { objectName: 'navigation_bar'; width: parent.width; currentIndex: 0
                          model: [{ iconName: 'fx_two', text: 'One' }, { iconName: 'fx_two', text: 'Two' }] }
        M3ListItem { objectName: 'list_item'; width: parent.width; headline: 'a'; leadingIconName: 'fx_two' }
        M3ListItem { objectName: 'list_item_disabled'; width: parent.width; headline: 'a'; leadingIconName: 'fx_two'; enabled: false }
        M3RadioRow { objectName: 'radio_row'; width: parent.width; text: 'a'; leadingIconName: 'fx_two' }
        M3CheckRow { objectName: 'check_row'; width: parent.width; text: 'a'; leadingIconName: 'fx_two' }
        M3MenuItem { objectName: 'menu_item'; text: 'a'; iconName: 'fx_two' }
        M3MenuItem { objectName: 'menu_item_disabled'; text: 'a'; iconName: 'fx_two'; enabled: false }
        M3InfoText { objectName: 'info_text'; width: parent.width; text: 'a' }
        M3InfoText { objectName: 'info_text_warn'; width: parent.width; text: 'a'; iconStyle: M3InfoText.IconStyle.Warn }
        M3Banner { objectName: 'banner'; width: parent.width }
        M3SeedKeyboard { objectName: 'seed_keyboard'; width: parent.width }
    }
    M3Dialog { id: plainDialog; objectName: 'dialog'; title: 'T'; iconName: 'fx_two' }
    MessageDialog { id: messageDialog; objectName: 'message_dialog'; text: 'a'; iconName: 'info' }
    MessageDialog { id: warningDialog; objectName: 'message_dialog_warning'; text: 'a'; iconName: 'warning' }

    // every M3Icon under an item, in the order of the tree
    function _iconsOf(item, acc) {
        if (!item)
            return acc
        if (item.twoColour !== undefined && item.drawnSet !== undefined) {
            if (item.iconName !== '')
                    acc.push({ name: item.iconName, two: item.twoColour, mono: item.mono, set: item.drawnSet,
                           form: item.form, colour: '' + item.color })
            return acc
        }
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _iconsOf(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _iconsOf(item.contentItem, acc)
        return acc
    }
    function state() {
        var out = { iconSet: m3.iconSet, primary: '' + m3.primary, markAmber: '' + m3.markAmber,
                    iconAmber: '' + m3.iconAmber, error: '' + m3.error,
                    secondary: '' + m3.secondary, primaryOn: '' + m3.primaryOn,
                    secondaryContainerOn: '' + m3.secondaryContainerOn, errorContainerOn: '' + m3.errorContainerOn,
                    tertiaryContainerOn: '' + m3.tertiaryContainerOn, surfaceOn: '' + m3.surfaceOn,
                    surfaceVariantOn: '' + m3.surfaceVariantOn, qtDisabledMenuItem: '' + qtDisabledItem.icon.color,
                    icons: [], controls: {} }
        for (var i = 0; i < icons.children.length; i++) {
            var it = icons.children[i]
            out.icons.push({ id: it.objectName, x: it.x, y: it.y, size: it.size, set: it.drawnSet, form: it.form,
                             two: it.twoColour, implicitWidth: it.implicitWidth })
        }
        function walk(item) {
            if (item.objectName)
                out.controls[item.objectName] = _iconsOf(item, [])
            var kids = item.children || []
            for (var j = 0; j < kids.length; j++)
                if (kids[j].objectName !== undefined)
                    walk(kids[j])
        }
        walk(controls)
        out.labels = []
        for (var l = 0; l < labels.children.length; l++)
            if (labels.children[l].both !== undefined)
                out.labels.push(labels.children[l].both())
        out.menuItems = []
        for (var mi = 0; mi < menuItems.children.length; mi++)
            if (menuItems.children[mi].all !== undefined)
                out.menuItems.push(menuItems.children[mi].all())
        out.subMenuItems = { ours: subMenuItem(ourMenu.itemAt(0)), theirs: subMenuItem(theirMenu.itemAt(0)) }
        out.references = []
        for (var r = 0; r < references.children.length; r++)
        {
            var ref = references.children[r]
            var entry = { id: ref.objectName, x: ref.x, y: ref.y, w: ref.width, h: ref.height }
            // the picture inside an M3VectorImage (its visible Image): where it stands in the box, in screen pixels
            if (ref.fill !== undefined)
                for (var c = 0; c < ref.children.length; c++)
                    if (ref.children[c].visible)
                        entry.picture = [ref.children[c].x * Screen.devicePixelRatio, ref.children[c].y * Screen.devicePixelRatio,
                                         ref.children[c].width * Screen.devicePixelRatio]
            out.references.push(entry)
        }
        var dialogs = [plainDialog, messageDialog, warningDialog]
        for (var d = 0; d < dialogs.length; d++)
            out.controls[dialogs[d].objectName] = _iconsOf(dialogs[d].header, [])
        return JSON.stringify(out)
    }
}
"""


def _write_reference_png(path):
    """Qt's own icon of the reference items of the label cells (IconLabel, MenuItem): a 72x72 PNG written by Qt, black
    squares on a transparent ground. It lies in the scene's copy, outside the icons of the app (which have no PNG
    since BR-83): an SVG would not do as the reference, because at a density that is not a whole number Qt gives the
    picture of an SVG the size of its whole pixels, a little less than its size in dp, while an M3Icon is as large as
    its `size`."""
    script = ("import sys\nfrom PyQt6.QtGui import QGuiApplication, QImage, QColor\n"
              "app = QGuiApplication(sys.argv[:1])\nimg = QImage(72, 72, QImage.Format.Format_ARGB32)\n"
              "img.fill(QColor(0, 0, 0, 0))\n"
              "for y in range(72):\n    for x in range(72):\n        if (x // 3 + y // 3) % 2 == 0:\n"
              "            img.setPixelColor(x, y, QColor(0, 0, 0, 255))\n"
              "print('JSON ' + ('true' if img.save(sys.argv[1]) else 'false'))\n")
    ok, _err = _subprocess(script, [path])
    assert ok is True


def per_run(test):
    """runs a cell once per (density, theme) of the scene, as sub-tests: test(self, run, theme)"""
    def cell(self):
        for run in sorted(self.runs):
            with self.subTest(density=run[0], theme=run[1]):
                test(self, run, run[1])
    cell.__name__ = test.__name__
    cell.__doc__ = test.__doc__
    return cell


def _fixture_copy(tmp):
    """Under `tmp`: a copy of the Material 3 QML and of the icons, with the catalogue and the layers rebuilt by the
    pipeline from the fixture sets. Returns the directory of the copied QML."""
    m3 = os.path.join(tmp, 'electrum', 'gui', 'qml', 'components_m3')
    icons = os.path.join(tmp, 'electrum', 'gui', 'icons', 'm3')
    shutil.copytree(M3, m3)
    shutil.copytree(ICONS, icons)
    shutil.copytree(os.path.join(ROOT, 'electrum', 'gui', 'fonts'), os.path.join(tmp, 'electrum', 'gui', 'fonts'))
    _write_reference_png(os.path.join(tmp, 'electrum', 'gui', 'reference_icon.png'))
    masters = os.path.join(tmp, 'masters')
    for s, drawings in FIXTURE_SETS.items():
        os.makedirs(os.path.join(masters, s))
        for name, text in drawings.items():
            with open(os.path.join(masters, s, name + '.svg'), 'w', encoding='utf-8') as f:
                f.write(text)
    _pipeline().run(masters, icons, os.path.join(m3, 'M3IconCatalogue.qml'))
    return m3


class _Scenes(unittest.TestCase):
    """A copy of the Material 3 QML and of the icons, with the catalogue and the layers rebuilt by the pipeline from
    the fixture sets; the scene runs on the copy, once per density and theme."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='icons-scene-')
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        m3 = _fixture_copy(cls.tmp)
        scene = os.path.join(cls.tmp, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE.replace('%BG%', BG).replace('%INK%', INK))
        cls.runs = {}
        for density, themes in (('1', ('light', 'dark')), ('3', ('light', 'dark')), ('2.625', ('light',))):
            for theme in themes:
                out, err = _subprocess(_SCENE_SCRIPT, [m3, scene, theme, json.dumps(POINTS), json.dumps(['c', 'nowhere', 'alt', 'd'])],
                                       env={'QT_SCALE_FACTOR': density})
                if 'error' in out:
                    raise AssertionError('scene did not load: ' + out['error'])
                out['stderr'] = err
                cls.runs[(density, theme)] = out

    def icon(self, run, state, name):
        return next(i for i in self.runs[run][state]['icons'] if i['id'] == name)



class TestTwoModesOfAnIcon(_Scenes):

    def test_the_scene_ran_at_both_densities(self):
        self.assertEqual({run: out['density'] for run, out in self.runs.items()},
                         {('1', 'light'): 1.0, ('1', 'dark'): 1.0, ('3', 'light'): 3.0, ('3', 'dark'): 3.0,
                          ('2.625', 'light'): 2.625})

    @per_run
    def test_the_theme_roles(self, run, theme):
        state = self.runs[run]['default']
        self.assertEqual(state['primary'], PRIMARY[theme])
        # two roles (BR-92): the icons' amber, and the amber of the mark, which the icons no longer use
        self.assertEqual(state['iconAmber'], AMBER[theme])
        self.assertEqual(state['markAmber'], MARK_AMBER[theme])

    @per_run
    def test_two_colours_on_neutral_ground(self, run, theme):
        for name in ('two', 'eighteen', 'large'):
            pts = self.icon(run, 'default', name)['points']
            self.assertEqual((name, pts['left'], pts['right'], pts['middle']),
                             (name, PRIMARY[theme], AMBER[theme], BG))

    @per_run
    def test_one_colour_where_the_place_says_so_and_for_a_disabled_or_small_icon(self, run, _theme):
        for name in ('mono', 'disabled', 'small'):
            pts = self.icon(run, 'default', name)['points']
            self.assertEqual((name, pts['left'], pts['right'], pts['middle']), (name, INK, INK, BG))

    @per_run
    def test_an_icon_without_a_drawing_shows_nothing_and_says_so(self, run, _theme):
        for name in ('nameless', 'unknown'):
            icon = self.icon(run, 'default', name)
            self.assertEqual((name, icon['form'], icon['implicitWidth'], set(icon['points'].values())),
                             (name, '', 0, {BG}))
        reported = [w for w in self.runs[run]['warnings'] if 'no icon named' in w]
        self.assertEqual(len(reported), 1, self.runs[run]['warnings'])
        self.assertIn('M3Icon: no icon named "fx_nowhere" in the catalogue', reported[0])


class TestLayersAreDrawnAsQtDrawsThem(_Scenes):
    """A layer of a two-colour drawing is the SVG as Qt draws it for the density of the screen, not rescaled: an
    icon in black equals, pixel for pixel, its two layer files shown by plain Images — also at a density that is
    not a whole number."""

    @per_run
    def test_an_icon_equals_its_layer_files_shown_by_plain_images(self, run, _theme):
        refs = {r['id']: r['square'] for r in self.runs[run]['default']['references']}
        side = len(refs['layers'])
        differing = sum(refs['layers'][j][i] != refs['layers_by_qt'][j][i] for j in range(side) for i in range(side))
        self.assertEqual(len(refs['layers'][0]), side)
        black = sum(row.count('#000000') for row in refs['layers_by_qt'])
        self.assertEqual(differing, 0)
        # the comparison had a drawing to compare. In an 18 dp icon each bar of the fixture runs from 1.5 to 7.5 dp
        # (or 10.5 to 16.5) across and from 1.5 to 16.5 dp down: its edges fall on half pixels at density 1 and 3,
        # so the plainly black pixels are 5 x 14 per bar at density 1 and 17 x 44 at density 3
        expected_black = {'1': 2 * 5 * 14, '3': 2 * 17 * 44}
        if run[0] in expected_black:
            self.assertEqual(black, expected_black[run[0]])
        else:
            self.assertGreater(black, 2 * 5 * 14)


class TestLabelOfAButton(_Scenes):
    """M3IconLabel (the content of M3Button and M3MenuItem) puts its icon and its text where Qt's own IconLabel
    puts them: both are in the scene with the same icon, text, font and size, and their geometry is compared — pairs
    centred and at the start, of odd and even widths and heights, with a text that is cut, and without a text."""

    @per_run
    def test_the_icon_and_the_text_are_where_qt_puts_them(self, run, _theme):
        labels = self.runs[run]['default']['labels']
        self.assertEqual(len(labels), 8)
        for pair in labels:
            self.assertEqual(pair['ours'], pair['theirs'])
        # the pairs do have an icon each, and all but the last a text
        self.assertEqual([('icon' in p['theirs'], 'text' in p['theirs']) for p in labels], [(True, True)] * 7 + [(True, False)])

    @per_run
    def test_a_checkable_item_of_a_menu_keeps_the_room_of_its_check_mark(self, run, _theme):
        """A checkable M3MenuItem has its icon and its text where Qt's own checkable MenuItem has them, beside the
        check mark and not on it: as written and mirrored."""
        trios = self.runs[run]['default']['menuItems']
        self.assertEqual([t['mirrored'] for t in trios], [False, True])
        for trio, side in zip(trios, (1, -1)):
            with self.subTest(mirrored=trio['mirrored']):
                self.assertEqual(trio['ours'], trio['theirs'])
                # the comparison had something to compare: Qt's checkable item has its icon and its text, and they
                # stand further from the start than in Qt's item without a check mark, by the mark and the spacing
                self.assertEqual(sorted(trio['theirs']), ['icon', 'labelImplicitWidth', 'text'])
                self.assertEqual(trio['theirs']['icon'][0] - trio['plain']['icon'][0],
                                 side * (trio['mark'] + trio['spacing']))
                self.assertEqual(trio['theirs']['text'][0] - trio['plain']['text'][0],
                                 side * (trio['mark'] + trio['spacing']))
                # and the label of Qt's checkable item asks for that much more width
                self.assertEqual(trio['theirs']['labelImplicitWidth'] - trio['plain']['labelImplicitWidth'],
                                 trio['mark'] + trio['spacing'])

    @per_run
    def test_an_item_that_opens_a_sub_menu_keeps_the_room_of_its_arrow(self, run, _theme):
        """The item a menu makes for a sub-menu, when it is an M3MenuItem, cuts its title where Qt's own item cuts
        it: before the arrow at the end of the item."""
        items = self.runs[run]['default']['subMenuItems']
        self.assertEqual(items['ours'], items['theirs'])
        # the comparison had something to compare: Qt's item opens a sub-menu, its title is cut, and the text is as
        # wide as the item less its paddings, the arrow and the spacing
        theirs = items['theirs']
        self.assertEqual((theirs['opens'], theirs['cut'], theirs['text'][2]),
                         (True, True, theirs['width'] - theirs['paddings'] - theirs['arrow'] - theirs['spacing']))


class TestVectorPictureIsShownPixelForPixel(_Scenes):
    """M3VectorImage (the logo lockup, the mark of a QR code) shows the drawing Qt made of the SVG for its box as it
    is, on whole screen pixels: it equals a plain Image of that drawing placed by hand — in a box whose middle is on
    a whole pixel, in one whose middle is not, and with `fill`."""

    @per_run
    def test_a_picture_equals_the_drawing_qt_made_placed_on_whole_pixels(self, run, _theme):
        refs = {r['id']: r['square'] for r in self.runs[run]['default']['references']}
        for name in ('vector_even', 'vector_odd', 'vector_fill'):
            ours, theirs = refs[name], refs[name + '_by_qt']
            differing = sum(a != b for row_a, row_b in zip(ours, theirs) for a, b in zip(row_a, row_b))
            self.assertEqual((name, len(ours), len(ours[0]), differing), (name, len(theirs), len(theirs[0]), 0))
        # the comparison had a drawing to compare: the left bar of the fixture, 12 of the 36 dp wide and 30 high, with
        # its edges on whole pixels at density 1 and 3
        black = {name: sum(row.count('#000000') for row in refs[name]) for name in ('vector_even', 'vector_odd', 'vector_fill')}
        expected = {'1': 12 * 30, '3': 36 * 90}
        if run[0] in expected:
            self.assertEqual(black, dict.fromkeys(black, expected[run[0]]))
        else:
            self.assertGreater(min(black.values()), 12 * 30)


    @per_run
    def test_the_picture_stands_on_whole_screen_pixels(self, run, _theme):
        # (the offscreen renderer of the cells draws a picture at a half pixel as if it stood on a whole one, so the
        # pixel comparison above cannot see a picture that is not placed on whole pixels: its place is read)
        # [x, y, width] in px, by hand (the arithmetic is in the scene, beside the items): density 1 / 2.625 / 3
        expected = {
            'vector_even': {'1': [8, 0, 36], '2.625': [21, 0, 95], '3': [24, 0, 108]},
            'vector_odd': {'1': [8, 0, 36], '2.625': [19, 0, 95], '3': [23, 0, 108]},
            'vector_fill': {'1': [2, 2, 36], '2.625': [5, 5, 95], '3': [6, 6, 108]},
        }
        placed = {r['id']: [round(v, 6) + 0 for v in r['picture']]
                  for r in self.runs[run]['default']['references'] if 'picture' in r}
        self.assertEqual(placed, {name: by_density[run[0]] for name, by_density in expected.items()})


class TestIconSets(_Scenes):
    """Addition 1 to the brief: an icon is drawn from the current set; a name it lacks, from the default set; a name
    that lacks there too has no drawing (BR-83; TestTwoModesOfAnIcon); the set changes at runtime. Since BR-85 the
    current set follows from the "Icon theme" setting and is always a complete set: the scene changes the setting."""

    @per_run
    def test_the_default_set_is_the_current_one(self, run, _theme):
        self.assertEqual(self.runs[run]['default']['iconSet'], 'd')
        self.assertEqual([(i['id'], i['set'], i['form']) for i in self.runs[run]['default']['icons']],
                         [('two', 'd', 'duo'), ('mono', 'd', 'duo'), ('disabled', 'd', 'duo'), ('small', 'd', 'duo'),
                          ('eighteen', 'd', 'duo'), ('large', 'd', 'duo'), ('default_only', 'd', 'duo'),
                          ('nameless', '', ''), ('unknown', '', ''), ('given_alt', 'd', 'duo')])

    @per_run
    def test_another_set_redraws_the_icons_on_the_screen(self, run, theme):
        # (the setting becomes `c`, a complete set: BR-85)
        before = self.icon(run, 'default', 'two')['points']
        after = self.icon(run, 'c', 'two')
        self.assertEqual(self.runs[run]['c']['iconSet'], 'c')
        self.assertEqual((after['set'], after['form']), ('c', 'duo'))
        # the default set draws a left and a right bar, the other set a top and a bottom bar
        self.assertEqual((before['left'], before['right'], before['top'], before['bottom']),
                         (PRIMARY[theme], AMBER[theme], BG, BG))
        self.assertEqual((after['points']['left'], after['points']['right'], after['points']['top'],
                          after['points']['bottom']), (BG, BG, PRIMARY[theme], AMBER[theme]))

    @per_run
    def test_a_name_the_set_lacks_is_drawn_from_the_default_set(self, run, theme):
        # (BR-85: the current set is always a complete one, so the set that lacks the name is one an icon is given;
        # whatever the current set is meanwhile)
        for state in ('default', 'c'):
            icon = self.icon(run, state, 'given_alt')
            self.assertEqual((state, icon['set'], icon['form']), (state, 'd', 'duo'))
            pts = icon['points']
            self.assertEqual((pts['top_left'], pts['bottom_right'], pts['middle']), (PRIMARY[theme], AMBER[theme], BG))

    @per_run
    def test_a_set_that_does_not_exist_draws_the_default_set_and_the_way_back_works(self, run, theme):
        # (BR-85: a stored word that names no offered theme — no such set, or a set that is not complete — reads as
        # the default theme: the current set is the default set itself)
        for state in ('nowhere', 'alt', 'd'):
            icon = self.icon(run, state, 'two')
            pts = icon['points']
            self.assertEqual((state, self.runs[run][state]['iconSet'], icon['set'], pts['left'], pts['right'], pts['top']),
                             (state, 'd', 'd', PRIMARY[theme], AMBER[theme], BG))


class TestModeOfTheSharedControls(_Scenes):
    """Which mode each shared control gives its icon (the brief's table): read from the M3Icon inside the control,
    whose `twoColour` is what the pixel cells above measure."""

    def modes(self, run):
        return {name: [(i['name'], i['two']) for i in icons]
                for name, icons in self.runs[run]['default']['controls'].items()}

    @per_run
    def test_two_colours_on_neutral_ground(self, run, _theme):
        modes = self.modes(run)
        self.assertEqual({k: modes[k] for k in (
            'top_bar', 'icon_button', 'button_outlined', 'button_text', 'chip', 'navigation_bar',
            'list_item', 'radio_row', 'check_row', 'menu_item', 'dialog')}, {
            'top_bar': [('arrow_back', True), ('more_vert', True)],
            'icon_button': [('fx_two', True)],
            'button_outlined': [('fx_two', True)],
            'button_text': [('fx_two', True)],
            'chip': [('fx_two', True)],
            'navigation_bar': [('fx_two', True), ('fx_two', True)],  # the selected item and the other one
            'list_item': [('fx_two', True)],
            'radio_row': [('fx_two', True)],
            'check_row': [('fx_two', True)],
            'menu_item': [('fx_two', True)],
            'dialog': [('fx_two', True)],
        })

    @per_run
    def test_one_colour_on_containers_in_meanings_and_when_disabled(self, run, _theme):
        modes = self.modes(run)
        self.assertEqual({k: modes[k] for k in (
            'icon_button_mono', 'icon_button_disabled', 'button_filled', 'button_tonal', 'button_outlined_disabled',
            'chip_checked', 'chip_error', 'chip_tertiary', 'list_item_disabled', 'menu_item_disabled', 'info_text',
            'info_text_warn', 'banner', 'message_dialog', 'message_dialog_warning')}, {
            'icon_button_mono': [('fx_two', False)],
            'icon_button_disabled': [('fx_two', False)],
            'button_filled': [('fx_two', False)],
            'button_tonal': [('fx_two', False)],
            'button_outlined_disabled': [('fx_two', False)],
            'chip_checked': [('fx_two', False)],  # filled with the tonal container of a checked chip
            'chip_error': [('fx_two', False)],
            'chip_tertiary': [('fx_two', False)],
            'list_item_disabled': [('fx_two', False)],
            'menu_item_disabled': [('fx_two', False)],
            'info_text': [('info', False)],
            'info_text_warn': [('warning', False)],
            'banner': [('warning', False)],
            'message_dialog': [('info', False)],
            'message_dialog_warning': [('warning', False)],
        })
        # the two special keys of the seed keyboard (tonal): one colour
        self.assertEqual(modes['seed_keyboard'], [('backspace', False), ('backspace', False)])

    @per_run
    def test_every_icon_of_the_controls_has_a_two_colour_drawing_here(self, run, _theme):
        # the modes above are told apart only for an icon that HAS two colours: the fixture default set draws them all
        forms = {i['form'] for icons in self.runs[run]['default']['controls'].values() for i in icons}
        self.assertEqual(forms, {'duo'})

    @per_run
    def test_the_message_dialog_shows_its_icon_in_the_colour_of_its_meaning(self, run, _theme):
        state = self.runs[run]['default']
        self.assertEqual(state['controls']['message_dialog_warning'][0]['colour'], state['error'])
        self.assertEqual(state['controls']['message_dialog'][0]['colour'], state['secondary'])

    @per_run
    def test_the_one_colour_is_the_colour_the_place_uses(self, run, theme):
        """The colour a control hands its one-colour icon (M3Icon.color, the colour the pixel cells above show a
        one-colour icon is drawn in). The role expected of each control is written here from the brief: the content
        colour of the container on a filled and a tonal button and on a toned chip; the theme's primary on a checked
        chip; the content of a disabled button at the opacity of disabled content, 0.38; on a disabled item of a
        menu, the colour Qt's own disabled item gives its icon. The values of the roles are read from the theme."""
        state = self.runs[run]['default']
        names = ('button_filled', 'button_tonal', 'chip_error', 'chip_tertiary', 'chip_checked',
                 'button_outlined_disabled', 'menu_item_disabled')
        self.assertEqual({name: [i['colour'] for i in state['controls'][name]] for name in names}, {
            'button_filled': [state['primaryOn']],
            'button_tonal': [state['secondaryContainerOn']],
            'chip_error': [state['errorContainerOn']],
            'chip_tertiary': [state['tertiaryContainerOn']],
            'chip_checked': [PRIMARY[theme]],
            # 0.38 of 255 is 96.9: the alpha 0x61 before the colour
            'button_outlined_disabled': ['#61' + state['surfaceOn'][1:]],
            'menu_item_disabled': [state['qtDisabledMenuItem']],
        })
        # none of these is the colour an icon has when its control gives it none (M3Icon's own default)
        self.assertNotIn(state['surfaceVariantOn'],
                         [i['colour'] for name in names for i in state['controls'][name]])

    @per_run
    def test_the_scene_has_no_warning_but_the_unknown_name(self, run, _theme):
        others = [w for w in self.runs[run]['warnings'] if 'no icon named "fx_nowhere"' not in w]
        self.assertEqual(others, [])


# ------------------------------------------------------------------------------- what changes while the app runs
# A second scene: icons whose name, set or ground changes after they were created. The cells make the changes one
# step at a time; after each step the scene is left to settle, and the step keeps what Qt and the QML said during it.
_STEPS_SCRIPT = r'''
import json, os, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication, QColor, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtQuick import QQuickWindow

m3dir, scene, theme = sys.argv[1], sys.argv[2], sys.argv[3]
points, steps = json.loads(sys.argv[4]), json.loads(sys.argv[5])


class Dummy(QObject):
    pass


class Config(QObject):
    m3IconThemeChanged = pyqtSignal()
    _icon_theme = 'd'
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return theme
    @pyqtProperty(int, constant=True)
    def m3TextScale(self): return 100
    @pyqtProperty(str, notify=m3IconThemeChanged)
    def m3IconTheme(self): return self._icon_theme
    @m3IconTheme.setter
    def m3IconTheme(self, value):
        self._icon_theme = value
        self.m3IconThemeChanged.emit()
    @pyqtProperty(str, constant=True)
    def baseUnit(self): return 'BTC'
    @pyqtSlot('QVariant', bool, result=str)
    def formatSats(self, _amount, _with_unit): return '1.5'


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False


class Coin(QObject):  # the roles a coin row reads; a coin without a short id shows its unconfirmed mark
    @pyqtProperty(bool, constant=True)
    def held(self): return False
    @pyqtProperty(str, constant=True)
    def label(self): return ''
    @pyqtProperty(str, constant=True)
    def outpoint(self): return 'ab:0'
    @pyqtProperty(str, constant=True)
    def short_id(self): return ''
    @pyqtProperty('QVariantMap', constant=True)
    def amount(self): return {'satsInt': 1}


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
engine = QQmlEngine()
warnings = []  # everything Qt and the QML say: console.warn, binding errors, missing files
qInstallMessageHandler(lambda _type, _context, text: warnings.append(text))
objs = {'Config': Config(), 'AppController': AppController(), 'model': Coin()}
for name, o in objs.items():
    engine.rootContext().setContextProperty(name, o)
engine.rootContext().setContextProperty('FixedFont', 'Roboto')
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)


def settle(seconds=0.6):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


def measure():
    settle()
    img = w.grabWindow()
    k = w.devicePixelRatio()
    state = json.loads(w.state())
    for icons in state['icons'].values():
        for icon in icons:
            icon['points'] = {
                name: QColor(img.pixel(int((icon['x'] + px * icon['size'] / 24) * k + k / 2),
                                       int((icon['y'] + py * icon['size'] / 24) * k + k / 2))).name()
                for name, (px, py) in points.items()}
    return state


out = {'density': w.devicePixelRatio(), 'steps': {}}
for label, assignments in [['start', []]] + steps:
    said_before = len(warnings)
    for prop, value in assignments:  # all in one go: the event loop does not run between them
        if not w.setProperty(prop, value):
            raise SystemExit('the scene has no property ' + prop)
    out['steps'][label] = measure()
    out['steps'][label]['warnings'] = warnings[said_before:]
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''

_LIVE_SCENE = r"""
ApplicationWindow {
    id: app
    width: 400
    height: 320
    visible: true
    color: '%BG%'
    property int statusBarHeight: 24
    property QtObject m3: M3Theme {}
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn

    // what the steps of the cells change: one assignment each, as a page (or, for the set, the Settings row) makes it
    property string wantedSet: ''
    onWantedSetChanged: Config.m3IconTheme = wantedSet
    property string live: ''
    property string second: ''
    property bool used: false
    property bool done: false
    property bool selected: false

    Item {
        id: places
        anchors.fill: parent
        M3Icon { objectName: 'live'; x: 8; y: 8; iconName: app.live; color: '%INK%' }
        M3Icon { objectName: 'second'; x: 48; y: 8; iconName: app.second; color: '%INK%' }
        // the filter chip of the address list, written as that page writes it («Show Used»)
        M3Chip { objectName: 'chip'; x: 8; y: 48; checkable: true; checked: app.used; text: 'a'
                 iconName: checked ? 'fx_two' : '' }
        // a note that waits (the spinner) and then is done
        M3InfoText { objectName: 'note'; x: 8; y: 96; width: 240; text: 'a'
                     iconStyle: app.done ? M3InfoText.IconStyle.Done : M3InfoText.IconStyle.Spinner }
        // a coin of the address list that has no short id yet (it shows the unconfirmed mark), selected or not
        M3CoinDelegate { objectName: 'coin'; y: 176; width: parent.width; highlighted: app.selected }
    }

    // every M3Icon under an item, in the order of the tree, with its place in the window
    function _iconsOf(item, acc) {
        if (item.twoColour !== undefined && item.drawnSet !== undefined) {
            var at = item.mapToItem(null, 0, 0)
            acc.push({ name: item.iconName, x: at.x, y: at.y, size: item.size, set: item.drawnSet, form: item.form,
                       two: item.twoColour, colour: '' + item.color, shown: item.visible })
            return acc
        }
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _iconsOf(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _iconsOf(item.contentItem, acc)
        return acc
    }
    function state() {
        var out = { iconSet: m3.iconSet, surfaceVariantOn: '' + m3.surfaceVariantOn, icons: {} }
        for (var i = 0; i < places.children.length; i++)
            out.icons[places.children[i].objectName] = _iconsOf(places.children[i], [])
        return JSON.stringify(out)
    }
}
"""

# (the step, the assignments it makes in one go)
LIVE_STEPS = [
    ['a name appears', [['live', 'fx_two']]],
    ['another name', [['live', 'fx_default_only']]],
    ['the name goes', [['live', '']]],
    ['the other set', [['wantedSet', 'c']]],
    ['the default set again', [['wantedSet', 'd']]],
    ['a name the place does not keep', [['live', 'fx_nowhere'], ['live', 'fx_two']]],
    ['two names without a drawing', [['live', 'fx_nowhere'], ['second', 'fx_nowhere_too']]],
    ['the other set, the names still without a drawing', [['wantedSet', 'c']]],
    ['a name only the other set draws', [['live', 'fx_alt_only'], ['second', '']]],
    ['the default set, which lacks that name', [['wantedSet', 'd']]],
    ['names with a drawing again', [['live', 'fx_two']]],
    ['the name without a drawing comes back', [['live', 'fx_alt_only']]],
    ['and gives way to a name with a drawing', [['live', 'fx_two']]],
    ['the chip is checked', [['used', True]]],
    ['the chip is unchecked', [['used', False]]],
    ['the note is done', [['done', True]]],
    ['the coin is selected', [['selected', True]]],
]
# the points of the scenes above and one more, inside the left bar of the fixture, off the middle
LIVE_POINTS = dict(POINTS, odd=(7, 12))
LOOK = ('left', 'right', 'top', 'bottom', 'top_left', 'bottom_right', 'odd')


def _look(theme, drawing):
    """What stands at the points LOOK of an icon, by hand from the fixture drawings: the two bars, the two corner
    squares, or nothing."""
    p, a = PRIMARY[theme], AMBER[theme]
    return {'left and right bar': (p, a, BG, BG, p, a, p),
            'two corners': (BG, BG, BG, BG, p, a, BG),
            'top and bottom bar': (BG, BG, p, a, p, a, BG),
            'nothing': (BG, BG, BG, BG, BG, BG, BG)}[drawing]


class TestIconsThatChangeWhileTheAppRuns(unittest.TestCase):
    """The icon of a place can change after the place was created: its name appears, changes or goes (a chip that is
    checked, a note that stops waiting), the current set changes, the ground under it becomes a tonal one. After each
    such change the right drawing is on the screen, and neither the icon nor Qt has said anything: no report of a
    name that does have a drawing, no file asked for that does not exist. Only a name that has no drawing is
    reported, once."""

    maxDiff = None  # (a failure shows everything that was said)

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='icons-live-')
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        m3 = _fixture_copy(cls.tmp)
        scene = os.path.join(cls.tmp, 'live.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_LIVE_SCENE.replace('%BG%', BG).replace('%INK%', INK))
        cls.runs = {}
        for density, theme in (('1', 'light'), ('3', 'light'), ('3', 'dark')):
            out, _err = _subprocess(_STEPS_SCRIPT, [m3, scene, theme, json.dumps(LIVE_POINTS), json.dumps(LIVE_STEPS)],
                                    env={'QT_SCALE_FACTOR': density})
            if 'error' in out:
                raise AssertionError('scene did not load: ' + out['error'])
            cls.runs[(density, theme)] = out

    def icons(self, run, step, place):
        return self.runs[run]['steps'][step]['icons'][place]

    def look(self, run, step, place):
        (icon,) = self.icons(run, step, place)
        return tuple(icon['points'][p] for p in LOOK)

    def said(self, run, step):
        return self.runs[run]['steps'][step]['warnings']

    def test_the_scene_ran_at_two_densities(self):
        self.assertEqual({run: out['density'] for run, out in self.runs.items()},
                         {('1', 'light'): 1.0, ('3', 'light'): 3.0, ('3', 'dark'): 3.0})

    @per_run
    def test_a_name_that_appears_changes_and_goes_is_drawn_and_nothing_is_said(self, run, theme):
        for step, drawing in (('start', 'nothing'), ('a name appears', 'left and right bar'),
                              ('another name', 'two corners'), ('the name goes', 'nothing'),
                              # the place passes through a name without a drawing and does not keep it
                              ('a name the place does not keep', 'left and right bar')):
            self.assertEqual((step, self.look(run, step, 'live'), self.said(run, step)),
                             (step, _look(theme, drawing), []))

    @per_run
    def test_a_name_without_a_drawing_is_reported_once(self, run, theme):
        report = 'M3Icon: no icon named "%s" in the catalogue'
        # two icons get such a name in the same moment: each name is reported, once, and nothing is drawn
        step = 'two names without a drawing'
        self.assertEqual((sorted(self.said(run, step)), self.look(run, step, 'live'), self.look(run, step, 'second')),
                         ([report % 'fx_nowhere', report % 'fx_nowhere_too'], _look(theme, 'nothing'),
                          _look(theme, 'nothing')))
        # a switch of the set does not report them again
        self.assertEqual(self.said(run, 'the other set, the names still without a drawing'), [])
        # a name only the current set draws: there is nothing to report while that set draws it; it is reported when
        # the set changes and nothing draws the name any more
        step = 'a name only the other set draws'
        self.assertEqual((self.look(run, step, 'live'), self.said(run, step)), (_look(theme, 'left and right bar'), []))
        step = 'the default set, which lacks that name'
        self.assertEqual((self.look(run, step, 'live'), self.said(run, step)),
                         (_look(theme, 'nothing'), [report % 'fx_alt_only']))
        self.assertEqual(self.said(run, 'names with a drawing again'), [])
        # the icon gets the name it has reported once more: nothing is drawn, and it is not reported a second time
        step = 'the name without a drawing comes back'
        self.assertEqual((self.look(run, step, 'live'), self.said(run, step)), (_look(theme, 'nothing'), []))
        step = 'and gives way to a name with a drawing'
        self.assertEqual((self.look(run, step, 'live'), self.said(run, step)), (_look(theme, 'left and right bar'), []))

    @per_run
    def test_a_chip_that_is_checked_and_a_note_that_is_done_say_nothing(self, run, theme):
        # the chip shows its icon only while it is checked; the base part of the drawing is the theme's primary
        (icon,) = self.icons(run, 'start', 'chip')
        self.assertEqual((icon['name'], icon['shown']), ('', False))
        (icon,) = self.icons(run, 'the chip is checked', 'chip')
        self.assertEqual((icon['name'], icon['form'], icon['shown'], icon['points']['left'],
                          self.said(run, 'the chip is checked')), ('fx_two', 'duo', True, PRIMARY[theme], []))
        (icon,) = self.icons(run, 'the chip is unchecked', 'chip')
        self.assertEqual((icon['name'], icon['shown'], self.said(run, 'the chip is unchecked')), ('', False, []))
        # the note shows a spinner while it waits (no icon), then the icon of its tone
        (icon,) = self.icons(run, 'start', 'note')
        self.assertEqual((icon['name'], icon['shown']), ('', False))
        (icon,) = self.icons(run, 'the note is done', 'note')
        self.assertEqual((icon['name'], icon['form'], icon['shown'], self.said(run, 'the note is done')),
                         ('check_circle', 'duo', True, []))

    @per_run
    def test_a_checked_chip_shows_its_icon_in_one_colour(self, run, theme):
        # a checked chip is filled with a tonal container: its icon is one colour, the theme's primary (the colour
        # of that icon before the icons had two colours)
        (icon,) = self.icons(run, 'the chip is checked', 'chip')
        pts = icon['points']
        self.assertEqual((icon['two'], pts['left'], pts['right'], pts['top_left'], pts['bottom_right']),
                         (False, PRIMARY[theme], PRIMARY[theme], PRIMARY[theme], PRIMARY[theme]))

    @per_run
    def test_the_mark_of_a_selected_coin_is_one_colour(self, run, theme):
        # the unconfirmed mark of a coin row: two colours on the plain row; on the tonal fill of a selected row one
        # colour, the theme's surfaceVariantOn (the colour of that mark before the icons had two colours)
        def mark(step):
            (icon,) = [i for i in self.icons(run, step, 'coin') if i['name'] == 'sync']
            pts = icon['points']
            return icon['shown'], icon['two'], pts['left'], pts['right'], pts['top_left'], pts['bottom_right']
        ink = self.runs[run]['steps']['start']['surfaceVariantOn']
        self.assertEqual(mark('the note is done'), (True, True, PRIMARY[theme], AMBER[theme], PRIMARY[theme], AMBER[theme]))
        self.assertEqual(mark('the coin is selected'), (True, False, ink, ink, ink, ink))
        self.assertEqual(self.said(run, 'the coin is selected'), [])


# ------------------------------------------------------------------------- BR-83: own drawings instead of turns
# The five places that showed an icon turned round by 180 degrees (a chevron that opens and closes a part of a page, the
# arrow that takes the completion of a field) now show the drawing of that direction. A scene on the SHIPPED icons
# and catalogue (not the fixture): the real TxIoSection and M3TextField, and the toggle rows of ConfirmTxDialog,
# BumpFeeDialog and InvoicePage cut out of the product files as text (the pages need the whole app). The cells tap
# each toggle, as a user does, and read the icon of the place in both of its states, in both icon themes and both
# colour themes: its name, that nothing turns it, its set, its mode, and the colour of the screen at a point of its
# base part and at a point of its amber part.
#
# The points, in units of the 24 grid of a master, from the masters themselves (contrib/platurum/icon-masters, read
# by hand: each point lies inside its part at least 0.9 units from every edge of the drawing, measured on the masters
# of ddc7f0b9e). A drawing turned round
# puts its amber part at (24 - x, 24 - y) of where the drawing has it: there the colour is another one.
OWN_POINTS = {
    ('c', 'expand_more'): {'base': (12, 14.25), 'amber': (16.5, 9.75)},
    ('c', 'expand_less'): {'base': (16.5, 14.25), 'amber': (9.25, 12.5)},
    ('c', 'arrow_forward'): {'base': (15, 12), 'amber': (9, 12)},
    ('d', 'expand_more'): {'base': (11.5, 14), 'amber': (17.5, 9)},
    ('d', 'expand_less'): {'base': (16, 13.5), 'amber': (8.5, 13)},
    ('d', 'arrow_forward'): {'base': (18.5, 12), 'amber': (12, 12)},
}


def _cut(file_name, marker, kind='M3ListItem'):
    """linter: the `kind { ... }` block of a product file that holds `marker` (comments left out)"""
    code = _code(os.path.join(M3, file_name))
    i = code.index(marker)
    start = code.rindex(kind + ' {', 0, i)
    depth, k = 0, start
    while True:
        depth += (code[k] == '{') - (code[k] == '}')
        k += 1
        if code[k - 1] == '}' and depth == 0:
            return code[start:k]


_TURNS_SCENE = r"""
ApplicationWindow {
    id: app
    width: 420
    height: 900
    visible: true
    color: '%BG%'
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn

    property string wantedSet: ''
    onWantedSetChanged: Config.m3IconTheme = wantedSet

    // each page's toggle row in a scope of its own (the pages give their rows the same id); InvoicePage shows its
    // row for a Lightning invoice
    component ConfirmPlace: Item {
        implicitWidth: 400; implicitHeight: childrenRect.height
        %CONFIRM%
    }
    component BumpPlace: Item {
        implicitWidth: 400; implicitHeight: childrenRect.height
        %BUMP%
    }
    component InvoicePlace: Item {
        id: root
        property bool _isLightning: true
        implicitWidth: 400; implicitHeight: childrenRect.height
        %INVOICE%
    }

    Column {
        id: places
        width: 400
        spacing: 8
        ConfirmPlace { objectName: 'ConfirmTxDialog' }
        BumpPlace { objectName: 'BumpFeeDialog' }
        InvoicePlace { objectName: 'InvoicePage' }
        TxIoSection { objectName: 'TxIoSection'; width: 400 }
        M3TextField { objectName: 'M3TextField'; width: 300; label: 'Node'; completion: 'NQ'
                      completionAcceptable: true; completionActionName: 'Take' }
    }

    // every M3Icon under an item that is shown, with its place in the window and every turn on the way up
    function _iconsOf(item, acc) {
        if (!item || !item.visible)
            return acc
        if (item.twoColour !== undefined && item.drawnSet !== undefined) {
            var at = item.mapToItem(null, 0, 0), turns = [], up = item
            while (up) {
                if (up.rotation !== 0)
                    turns.push(up.rotation)
                up = up.parent
            }
            acc.push({ name: item.iconName, set: item.drawnSet, form: item.form, two: item.twoColour,
                       x: at.x, y: at.y, size: item.size, turns: turns })
            return acc
        }
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _iconsOf(kids[i], acc)
        return acc
    }
    function state() {
        var out = { iconSet: m3.iconSet, primary: '' + m3.primary, iconAmber: '' + m3.iconAmber, places: {} }
        for (var i = 0; i < places.children.length; i++)
            if (places.children[i].objectName)
                out.places[places.children[i].objectName] = _iconsOf(places.children[i], [])
        return JSON.stringify(out)
    }
    // the middle of every toggle row (the rows a tap opens and closes), in the window
    function toggles() {
        var out = {}
        for (var i = 0; i < places.children.length; i++) {
            var place = places.children[i], rows = [], stack = [place]
            while (stack.length) {
                var it = stack.shift()
                if (it.trailing !== undefined && it.clicked !== undefined) {
                    var c = it.mapToItem(null, it.width / 2, it.height / 2)
                    rows.push([c.x, c.y])
                    continue
                }
                var kids = it.children || []
                for (var k = 0; k < kids.length; k++)
                    stack.push(kids[k])
            }
            if (place.objectName)
                out[place.objectName] = rows
        }
        return JSON.stringify(out)
    }
    function focusField() {
        for (var i = 0; i < places.children.length; i++)
            if (places.children[i].objectName === 'M3TextField')
                places.children[i].field.forceActiveFocus()
        return 'null'
    }
}
"""

_TURNS_SCRIPT = r"""
import json, os, sys, time
from PyQt6.QtCore import QObject, QPoint, QUrl, QEventLoop, Qt, pyqtProperty, pyqtSignal, pyqtSlot, qInstallMessageHandler
from PyQt6.QtCore import QMetaObject, Q_RETURN_ARG
from PyQt6.QtGui import QGuiApplication, QColor, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtQuick import QQuickWindow
from PyQt6.QtTest import QTest

m3dir, scene, theme, points = sys.argv[1], sys.argv[2], sys.argv[3], json.loads(sys.argv[4])


class Dummy(QObject):
    pass


class Config(QObject):
    m3IconThemeChanged = pyqtSignal()
    _icon_theme = 'd'
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return theme
    @pyqtProperty(int, constant=True)
    def m3TextScale(self): return 100
    @pyqtProperty(str, notify=m3IconThemeChanged)
    def m3IconTheme(self): return self._icon_theme
    @m3IconTheme.setter
    def m3IconTheme(self, value):
        self._icon_theme = value
        self.m3IconThemeChanged.emit()


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
engine = QQmlEngine()
warnings = []
qInstallMessageHandler(lambda _type, _context, text: warnings.append(text))
objs = [Config(), AppController()]
for name, o in zip(('Config', 'AppController'), objs):
    engine.rootContext().setContextProperty(name, o)
engine.rootContext().setContextProperty('FixedFont', 'Roboto')
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'turns-scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)
w.requestActivate()


def settle(seconds=0.5):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


def call(name):
    return json.loads(QMetaObject.invokeMethod(w, name, Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant')))


def measure():
    settle()
    img = w.grabWindow()
    k = w.devicePixelRatio()
    state = call('state')
    for icons in state['places'].values():
        for icon in icons:
            pts = points.get(state['iconSet'] + '/' + icon['name'], {})
            icon['at'] = {part: QColor(img.pixel(int((icon['x'] + px * icon['size'] / 24) * k),
                                                 int((icon['y'] + py * icon['size'] / 24) * k))).name()
                          for part, (px, py) in pts.items()}
    return state


def tap_toggles():
    # the first toggle row of each place (TxIoSection has two: "Inputs", tapped, and "Outputs", left closed)
    for place, rows in call('toggles').items():
        if rows:
            x, y = rows[0]
            QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(x), round(y)))
            settle(0.1)


settle()
call('focusField')
out = {'density': w.devicePixelRatio()}
for wanted in ('d', 'c'):
    w.setProperty('wantedSet', wanted)
    out[wanted + '/first'] = measure()
    tap_toggles()
    out[wanted + '/tapped'] = measure()
    tap_toggles()
    out[wanted + '/tapped again'] = measure()
out['warnings'] = warnings
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
"""


class _TurnScenes(unittest.TestCase):
    """The scene of the five places, once per (density, colour theme); see the comment above OWN_POINTS. The scene
    itself is built from three blocks cut out of product files as text: linter for those three places."""

    runs = None

    @classmethod
    def setUpClass(cls):
        if _TurnScenes.runs is not None:
            return
        tmp = tempfile.mkdtemp(prefix='icons-turns-')
        cls.addClassCleanup(shutil.rmtree, tmp)
        scene = os.path.join(tmp, 'turns.qml')
        text = (_TURNS_SCENE.replace('%BG%', BG)
                .replace('%CONFIRM%', _cut('ConfirmTxDialog.qml', 'id: optionstoggle'))
                .replace('%BUMP%', _cut('BumpFeeDialog.qml', 'id: optionstoggle'))
                .replace('%INVOICE%', _cut('InvoicePage.qml', 'id: techToggle')))
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(text)
        points = {s + '/' + n: {part: list(xy) for part, xy in parts.items()} for (s, n), parts in OWN_POINTS.items()}
        runs = {}
        for density, theme in (('3', 'light'), ('3', 'dark')):
            out, _err = _subprocess(_TURNS_SCRIPT, [M3, scene, theme, json.dumps(points)], env={'QT_SCALE_FACTOR': density})
            if 'error' in out:
                raise AssertionError('scene did not load: ' + out['error'])
            runs[(density, theme)] = out
        _TurnScenes.runs = runs

    def icons(self, run, step):
        """{place: [(name, set, form, two-colour, turns)]} of a step"""
        return {place: [(i['name'], i['set'], i['form'], i['two'], i['turns']) for i in icons]
                for place, icons in self.runs[run][step]['places'].items()}

    def colours(self, run, step):
        return {place: [i['at'] for i in icons] for place, icons in self.runs[run][step]['places'].items()}


def _expected_icons(icon_set, tapped):
    """What each place shows (the brief, acceptance 3): the toggles a chevron down while closed and a chevron up while
    open, the field the arrow forward; every icon drawn from the current set, in two colours (the modes of the places
    stay what they were: the base had them in two colours as well), and nothing turned."""
    chevron = 'expand_less' if tapped else 'expand_more'
    row = (chevron, icon_set, 'duo', True, [])
    closed = ('expand_more', icon_set, 'duo', True, [])
    return {'ConfirmTxDialog': [row], 'BumpFeeDialog': [row], 'InvoicePage': [row],
            # "Inputs" is tapped, "Outputs" stays closed
            'TxIoSection': [row, closed],
            'M3TextField': [('arrow_forward', icon_set, 'duo', True, [])]}


class TestOwnDrawingsInsteadOfTurns(_TurnScenes):
    """BR-83, acceptance 3, behaviour for TxIoSection and M3TextField (the real files), linter for the toggle rows of
    ConfirmTxDialog, BumpFeeDialog and InvoicePage (cut out of the product files as text)."""

    def test_the_scene_ran_at_density_3_in_both_colour_themes(self):
        self.assertEqual({run: out['density'] for run, out in self.runs.items()},
                         {('3', 'light'): 3.0, ('3', 'dark'): 3.0})

    def test_each_place_shows_the_drawing_of_its_direction_and_turns_nothing(self):
        for run in sorted(self.runs):
            for icon_set in ('d', 'c'):
                for step, tapped in (('first', False), ('tapped', True), ('tapped again', False)):
                    with self.subTest(run=run, set=icon_set, step=step):
                        self.assertEqual(self.icons(run, icon_set + '/' + step), _expected_icons(icon_set, tapped))

    def test_the_amber_part_is_where_the_drawing_puts_it(self):
        for run in sorted(self.runs):
            theme = run[1]
            two = {'base': PRIMARY[theme], 'amber': AMBER[theme]}
            for icon_set in ('d', 'c'):
                for step in ('first', 'tapped', 'tapped again'):
                    with self.subTest(run=run, set=icon_set, step=step):
                        state = self.runs[run][icon_set + '/' + step]
                        self.assertEqual((state['primary'], state['iconAmber']), (PRIMARY[theme], AMBER[theme]))
                        got = self.colours(run, icon_set + '/' + step)
                        self.assertEqual(got, {place: [two] * len(icons) for place, icons in got.items()})
                        # the comparison had its icons: every place shows the ones the cell above names
                        self.assertEqual({place: len(icons) for place, icons in got.items()},
                                         {'ConfirmTxDialog': 1, 'BumpFeeDialog': 1, 'InvoicePage': 1, 'TxIoSection': 2,
                                          'M3TextField': 1})

    def test_the_scene_says_nothing(self):
        for run in sorted(self.runs):
            with self.subTest(run=run):
                self.assertEqual(self.runs[run]['warnings'], [])


if __name__ == '__main__':
    unittest.main()
