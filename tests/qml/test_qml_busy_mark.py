"""The waiting indicator of the Material 3 GUI (BR-89): the knot of the mark where Qt's ring stood, drawn by the one
shared control controls/M3BusyIndicator.qml, with an amber band travelling along its ribbon.

Three kinds of cells:

- linters (they read product files, and say so): every place that waits shows the shared control and none shows
  Qt's ring; the box and the waiting condition each place gives it; the pictures of the strands and the block of
  geometry inside the control are what the pipeline writes; the baked shader of the band is the one baked from the
  source in the tree, carries the kinds of GLSL the device needs, and is packed into the APK;
- the pipeline (contrib/platurum/make_icons.py, called as a module): the centreline it computes starts at the right
  crossing and gives each strand its third; a drawing it cannot follow and a shader that does not follow the
  drawings are refused;
- scenes: the real control in a subprocess, drawn by Qt's OpenGL scene graph (the xcb platform on an X server
  without a screen, Xvfb, with Mesa's software OpenGL; Material style, Roboto). The band is drawn by a shader, and
  Qt's software renderer - the one the offscreen platform gives - draws no shaders. One unit of the brand's field
  is one pixel there, so a point of the brand's drawing is a pixel of the window: where the band is and that it is
  not drawn where the ribbon runs under another strand. Held still at a phase the cell sets, or running: then the
  band is looked at several times, and where it has got to is compared with the time that passed.
  Whether the animation runs is read from the animation itself.
  One scene stops the app's main thread: the thread that serves Qt only sleeps and reads the X server's screen
  (Qt's threaded render loop goes on drawing), and the band must still be travelling on that screen.

What only a device can show: that the band keeps travelling while the main thread is busy ON ANDROID, with its
OpenGL ES and its render loop (recordings in the track's report); what a real GPU makes of the shader.

The points the scenes look at are literals: read off the brand's two drawings of the knot (the middle of the ribbon
at the top of a lobe, the middle of a crossing) and, for places along the ribbon, measured by a calculation kept
outside this tree (the brand's formula of the centreline, written a second time). Colours are the literals of the
brief: the strands in the theme's primary, the band in the amber of the mark.
"""
import glob
import hashlib
import importlib.util
import json
import os
import re
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
# the Material 3 pages of the plugins: every plugin that has them, not a list kept by hand
PLUGIN_DIRS = sorted(glob.glob(os.path.join(ROOT, 'electrum', 'plugins', '*', 'qml_m3')))
M3_DIRS = (M3, *PLUGIN_DIRS)
ICONS = os.path.join(ROOT, 'electrum', 'gui', 'icons')
BRAND = os.path.join(ROOT, 'contrib', 'platurum', 'brand')
CONTROL = os.path.join(M3, 'controls', 'M3BusyIndicator.qml')
SHADER = os.path.join(ROOT, 'contrib', 'platurum', 'shaders', 'M3BusyIndicatorBand.frag')
SHADER_BAKED = os.path.join(M3, 'controls', 'M3BusyIndicatorBand.frag.qsb')
SVG_NS = '{http://www.w3.org/2000/svg}'

# the brief: the strands in the theme's primary, the band in the amber of the mark
PRIMARY = {'light': '#36618e', 'dark': '#a0cafd'}
AMBER = {'light': '#f2a21b', 'dark': '#ffb938'}
BG = '#e0e0e0'      # the ground of the scenes
INK = '#ba1a1a'     # the one colour a scene gives a one-colour knot
OTHER_INK = '#1a1aba'   # the colour a scene changes it to

# --- points of the brand's drawings, in the units of their field (one side of the field is 240)
# The middle of the ribbon at the top of each lobe, read off the path data of the master (knot.svg): the outer and
# the inner edge of the ribbon there are 20 and 52 from the edge of the field (a), 220 and 188 (b), 20 and 52 (c).
APEX = {'a': (120, 36), 'b': (204, 159), 'c': (36, 156)}
# the same of the thin drawing (knot-small.svg): edges at 20 and 44 (a), 220 and 196 (b), 20 and 44 (c)
APEX_SMALL = {'a': (120, 32), 'b': (208, 161), 'c': (32, 160)}
# The middle of each crossing of the master, named by the strand that passes OVER there (the two others meet under
# it): measured, as the places along the ribbon below.
OVER = {'b': (160, 105), 'c': (120, 174), 'a': (80, 105)}
# Places along the ribbon of the master, as the fraction of its length from the crossing where strand a comes out
# from under strand b, going a -> b -> c (measured outside the tree on the master, sha256 e39ed89e...):
#   the lobe tops: a 0.1145, b 0.4681, c 0.7572;
#   strand b passes over its crossing at 0.5623, c at 0.8958, a at 0.2289; the ribbon runs UNDER them at 0 (and 1),
#   at one third and at two thirds;
#   0.07 is the point (149, 52) on strand a, 0.93 the point (138, 155) on strand c; between them the ribbon runs
#   through the gap at (160, 81), under strand b, and through the gap at (154, 127).
AFTER_THE_CROSSING, BEFORE_THE_CROSSING = (149, 52), (138, 155)
GAP_AFTER, GAP_BEFORE = (160, 81), (154, 127)
# Sixty places evenly spaced along the ribbon of the master (place k is k sixtieths of its length from the same
# crossing, in the same direction), measured outside the tree on the same master: (k, x, y) of every place where the
# ribbon is to be SEEN - the point and the four points 6 units around it lie inside the strand that owns that third.
# The fifteen places left out are the three stretches where the ribbon runs under another strand (58 to 2, 18 to
# 22, 38 to 42).
PLACES_ALONG = 60
SEEN = [
    (3, 156, 66), (4, 151, 55), (5, 142, 45), (6, 131, 38), (7, 118, 36), (8, 106, 39), (9, 95, 47), (10, 88, 58),
    (11, 83, 70), (12, 80, 82), (13, 79, 95), (14, 81, 108), (15, 84, 121), (16, 88, 133), (17, 94, 145),
    (23, 155, 190), (24, 168, 191), (25, 181, 189), (26, 192, 183), (27, 201, 173), (28, 204, 160), (29, 202, 147),
    (30, 197, 135), (31, 189, 125), (32, 180, 116), (33, 169, 109), (34, 157, 104), (35, 144, 100), (36, 131, 98),
    (37, 118, 97), (43, 48, 127), (44, 41, 138), (45, 37, 151), (46, 36, 163), (47, 41, 176), (48, 50, 185),
    (49, 62, 190), (50, 75, 191), (51, 88, 190), (52, 100, 186), (53, 112, 180), (54, 123, 172), (55, 132, 163),
    (56, 140, 153), (57, 147, 142),
]
# the brief: the band is a fifth of the ribbon long and goes round once in about two seconds
BAND_LENGTH = 0.2
LAP_SECONDS = 2.0


def _make_icons():
    spec = importlib.util.spec_from_file_location(
        'make_icons', os.path.join(ROOT, 'contrib', 'platurum', 'make_icons.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, '/')


def _off(point, expected):
    """how far a point is from the expected one, along the axis where it is further"""
    return max(abs(point[0] - expected[0]), abs(point[1] - expected[1]))


def _colour_off(colour, expected):
    """how far a colour ('#rrggbb') is from the expected (r, g, b), in the channel where it is furthest"""
    return max(abs(int(colour[i:i + 2], 16) - e) for i, e in zip((1, 3, 5), expected))


def _code_lines(path):
    """the lines of a QML file without their comments"""
    with open(path, encoding='utf-8') as f:
        for line in f:
            quote, i, out = None, 0, line.rstrip('\n')
            while i < len(out):
                ch = out[i]
                if quote:
                    if ch == '\\':
                        i += 1
                    elif ch == quote:
                        quote = None
                elif ch in '\'"':
                    quote = ch
                elif out.startswith('//', i):
                    out = out[:i]
                    break
                i += 1
            yield out.rstrip()


def _qml_files():
    for d in M3_DIRS:
        for dirpath, _dirs, names in os.walk(d):
            for name in sorted(names):
                if name.endswith('.qml'):
                    yield os.path.join(dirpath, name)


def _blocks(path):
    """every use of the shared control in a file: the lines between its opening line and its closing brace"""
    lines = list(_code_lines(path))
    out = []
    for i, line in enumerate(lines):
        if line.strip() == 'M3BusyIndicator {':
            indent = line[:len(line) - len(line.lstrip())]
            end = next(j for j in range(i + 1, len(lines)) if lines[j] == indent + '}')
            out.append([x.strip() for x in lines[i + 1:end] if x.strip()])
    return out


def _sha256(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


# ------------------------------------------------------------------------------------------------------- the places
class TestPlaces(unittest.TestCase):
    """linter. Every place of the Material 3 GUI and of the Material 3 pages of the plugins that waits shows the
    shared control, with the box and the waiting condition it had for Qt's ring, and nothing else shows it."""

    C = 'electrum/gui/qml/components_m3/'
    T = 'electrum/plugins/trustedcoin/qml_m3/'
    # (file, what the place says to the control): the box and when it waits, as the place said them to Qt's ring
    # (read at 9b1d1577f); the place on the coloured status card also says one colour
    PLACES = [
        (C + 'ChannelOpenProgressDialog.qml', ['Layout.alignment: Qt.AlignHCenter', 'Layout.preferredWidth: 48',
                                               'Layout.preferredHeight: 48', 'running: visible',
                                               "visible: s.state == '' || s.state == 'saving'"]),
        # track restore-lightning: the restore page waits for a file read and for the answers of the close requests
        (C + 'ChannelBackupRestorePage.qml', ['Layout.alignment: Qt.AlignHCenter', 'visible: restore.busy',
                                              'running: visible']),
        (C + 'CloseChannelDialog.qml', ['Layout.preferredWidth: 32', 'Layout.preferredHeight: 32',
                                        'running: channeldetails.isClosing']),
        (C + 'InvoicePage.qml', ['Layout.preferredWidth: 24', 'Layout.preferredHeight: 24',
                                 'Layout.alignment: Qt.AlignTop', "visible: root._statusStyle === 'progress'",
                                 'running: visible', 'mono: true', 'color: statusCard.onColor']),
        # BR-567: the login window while its one request is under way
        (C + 'LnurlAuthDialog.qml', ['Layout.alignment: Qt.AlignHCenter', 'Layout.preferredWidth: 48',
                                     'Layout.preferredHeight: 48', "visible: dialog._state === 'sending'",
                                     'running: visible']),
        # BR-595 (track withdraw-wait): the withdrawal window's line while its attempt waits for the payment
        (C + 'LnurlWithdrawDialog.qml', ["objectName: 'withdrawBusy'", 'Layout.preferredWidth: 24',
                                         'Layout.preferredHeight: 24', 'Layout.alignment: Qt.AlignTop',
                                         'visible: dialog._waiting', 'running: visible']),
        # BR-583: Home's Scan QR code shows the knot in place of its content while the payment flow resolves
        (C + 'HomeTab.qml', ["objectName: action.objectName + 'Busy'", 'anchors.centerIn: parent', 'width: 32',
                             'height: 32', 'visible: action.busy', 'running: action.busy']),
        (C + 'LoadingWalletDialog.qml', ['Layout.alignment: Qt.AlignHCenter', 'Layout.topMargin: m3.space8',
                                         'Layout.bottomMargin: m3.space8', 'running: Daemon.loading']),
        (C + 'OpenChannelDialog.qml', ['id: connectBusy', 'visible: channelopener.connecting', 'running: visible',
                                       'Layout.preferredWidth: 32', 'Layout.preferredHeight: 32']),
        (C + 'OpenChannelDialog.qml', ['anchors.centerIn: parent', 'running: parent.visible', 'width: 32',
                                       'height: 32']),
        (C + 'OpenChannelDialog.qml', ['visible: channelopener.searchBusy', 'running: visible',
                                       'Layout.alignment: Qt.AlignHCenter', 'Layout.preferredWidth: 32',
                                       'Layout.preferredHeight: 32']),
        # BR-616: the offer page's line in place of «Pay» while its payment runs (the line's own `visible`)
        # BR-676: the LNURL-pay page's line, as the offer page's
        (C + 'LnurlPayPage.qml', ['Layout.preferredWidth: 24', 'Layout.preferredHeight: 24', 'running: parent.visible']),
        (C + 'OfferPayPage.qml', ['Layout.preferredWidth: 24', 'Layout.preferredHeight: 24', 'running: parent.visible']),
        (C + 'OtpDialog.qml', ['anchors.centerIn: parent', 'width: 40', 'height: 40', 'visible: _waiting',
                               'running: _waiting']),
        (C + 'SendPage.qml', ['Layout.preferredWidth: 24', 'Layout.preferredHeight: 24', 'running: root.busy']),
        (C + 'ShareLogDialog.qml', ['id: mark', "objectName: 'collectingMark'", 'width: 24', 'height: 24',
                                    'anchors.verticalCenter: parent.verticalCenter',
                                    'readonly property real _x: (parent.width - label.contentWidth - parent.markRoom) / 2',
                                    'x: button.mirrored ? parent.width - _x - width : _x', 'visible: button.collecting',
                                    'running: button.collecting && button.parent !== null']),
        (C + 'controls/M3InfoText.qml', ["visible: root._iconName === ''", 'running: visible',
                                         'anchors.fill: parent']),
        (C + 'controls/M3ProxyConfig.qml', ['id: spinner', 'Layout.preferredWidth: 40', 'Layout.preferredHeight: 40',
                                            'running: visible', 'visible: _probing']),
        # the scanner of a computer, until the camera gives its first picture
        (C + 'controls/M3ScanDesk.qml', ["objectName: 'waiting'", 'anchors.centerIn: parent',
                                         'visible: camera.item !== null && camera.item.active && !camera.item.picture',
                                         'running: visible']),
        (C + 'wizard/WCCreateSeed.qml', ['anchors.centerIn: parent', "visible: seedtext.text == ''",
                                         'running: visible']),
        (T + 'ShowConfirmOTP.qml', ['anchors.centerIn: parent', 'visible: plugin ? plugin.busy : false',
                                    'running: visible']),
        (T + 'Terms.qml', ['anchors.centerIn: parent', 'visible: plugin ? plugin.busy : false', 'running: visible']),
    ]

    def test_every_place_that_waits_shows_the_shared_control(self):
        """linter"""
        found = []
        for path in _qml_files():
            if path != CONTROL:
                found += [(_rel(path), block) for block in _blocks(path)]
        self.assertEqual(sorted(found), sorted(self.PLACES))
        print('places that wait: %d in %d files; directories walked: %s' % (
            len(self.PLACES), len({f for f, _b in self.PLACES}), [_rel(d) for d in M3_DIRS]))

    def test_no_place_shows_the_ring_of_qt(self):
        """linter"""
        # the type of Qt in code, under any spelling that is not the shared control (comments are not code)
        ring = re.compile(r'(?<![\w])BusyIndicator\b')
        hits = [(_rel(path), n) for path in _qml_files() for n, line in enumerate(_code_lines(path), 1)
                if ring.search(line)]
        self.assertEqual(hits, [])

    def test_the_pages_of_every_plugin_are_walked(self):
        """linter"""
        # the two plugins that have Material 3 pages today; a third one is walked without being named here: the
        # walk goes by the pattern, and this cell then says so
        self.assertEqual([_rel(d) for d in PLUGIN_DIRS],
                         ['electrum/plugins/psbt_nostr/qml_m3', 'electrum/plugins/trustedcoin/qml_m3'])

    def test_the_control_has_one_animation(self):
        """linter"""
        # no choice of an animation is left: neither a property to choose by nor a word of the two that went
        code = '\n'.join(_code_lines(CONTROL))
        self.assertEqual(re.findall(r'\bvariant\b', code), [])
        self.assertEqual(re.findall(r'\b(?:Timer|Canvas|Rotation|UniformAnimator|OpacityAnimator)\b', code), [])
        # the one animation of Qt in it: the animator that turns the item of the band, round for ever
        # (Animation.Infinite). Not a UniformAnimator: it reaches into the item from the thread that draws, and
        # a place that goes away while it runs can crash the app
        self.assertEqual(re.findall(r'\b\w*Animat\w*\b', code), ['RotationAnimator', 'Animation'])


# ----------------------------------------------------------------------------------------------------- the pipeline
class TestKnotPipeline(unittest.TestCase):
    """The knot as contrib/platurum/make_icons.py lays it out for the control: one picture per strand, and the
    geometry the travelling band needs."""

    NAMES = ['platurum_knot_a.svg', 'platurum_knot_b.svg', 'platurum_knot_c.svg',
             'platurum_knot_small_a.svg', 'platurum_knot_small_b.svg', 'platurum_knot_small_c.svg']

    @classmethod
    def setUpClass(cls):
        cls.mod = _make_icons()

    def test_the_pictures_of_the_strands_are_what_the_pipeline_writes(self):
        """linter"""
        files = self.mod.knot_files()
        self.assertEqual(sorted(files), self.NAMES)
        self.assertEqual(sorted(f for f in os.listdir(ICONS) if f.startswith('platurum_knot')), self.NAMES)
        for name, content in files.items():
            with open(os.path.join(ICONS, name), encoding='utf-8') as f:
                self.assertEqual(f.read(), content, name)

    def test_a_picture_holds_one_strand_of_the_brand_drawing_and_nothing_else(self):
        """linter"""
        for drawing, stem in (('knot.svg', 'platurum_knot'), ('knot-small.svg', 'platurum_knot_small')):
            master = {p.get('id'): p.get('d') for p in ET.parse(os.path.join(BRAND, drawing)).getroot()}
            self.assertEqual(sorted(master), ['a', 'b', 'c'])
            for strand in 'abc':
                root = ET.parse(os.path.join(ICONS, '%s_%s.svg' % (stem, strand))).getroot()
                self.assertEqual(root.get('viewBox'), '0 0 240 240')
                self.assertEqual([(el.tag, el.get('d')) for el in root], [(SVG_NS + 'path', master[strand])])

    def test_the_geometry_in_the_control_is_what_the_pipeline_writes(self):
        """linter"""
        with open(CONTROL, encoding='utf-8') as f:
            text = f.read()
        self.assertEqual(self.mod.control_with_block(text), text)
        self.assertEqual(text.count("'regular': {"), 1)
        self.assertEqual(text.count("'small': {"), 1)

    def test_the_line_of_the_master_starts_where_a_comes_out_and_gives_each_strand_a_third(self):
        g = self.mod.knot_geometry('knot.svg', 32)
        self.assertLessEqual(_off(g['centre'], (120, 128.11)), 0.01)      # the brand's notes: the centre of symmetry
        self.assertEqual(g['ribbon'], 32)
        line = g['line']
        self.assertEqual(len(line), 120)
        # the three crossings where a strand ends: a begins at the first, b at the second, c at the third
        self.assertLessEqual(_off(line[0], (159.9, 105.1)), 0.15)
        self.assertLessEqual(_off(line[40], (120.0, 174.2)), 0.15)
        self.assertLessEqual(_off(line[80], (80.1, 105.1)), 0.15)
        # the top of each lobe lies on the third of its own strand
        for third, strand in enumerate('abc'):
            x, y = APEX[strand]
            nearest = min(range(len(line)), key=lambda i: (line[i][0] - x) ** 2 + (line[i][1] - y) ** 2)
            self.assertEqual(nearest // 40, third, strand)
            self.assertLessEqual(_off(line[nearest], (x, y)), 3.5)        # the points are under 7 units apart

    def test_the_line_of_the_thin_drawing(self):
        g = self.mod.knot_geometry('knot-small.svg', 24)
        self.assertLessEqual(_off(g['centre'], (120, 128.5)), 0.01)       # the brand's figures for the thin drawing
        line = g['line']
        self.assertLessEqual(_off(line[0], (161.8, 104.4)), 0.15)
        self.assertLessEqual(_off(line[40], (120.0, 176.7)), 0.15)
        self.assertLessEqual(_off(line[80], (78.2, 104.4)), 0.15)
        for third, strand in enumerate('abc'):
            x, y = APEX_SMALL[strand]
            nearest = min(range(len(line)), key=lambda i: (line[i][0] - x) ** 2 + (line[i][1] - y) ** 2)
            self.assertEqual(nearest // 40, third, strand)

    def test_where_the_ribbon_starts_which_way_it_runs_and_how_large_the_formula_is(self):
        # What the shader is told about each drawing. One unit of the formula: the knot is 200 wide, the trefoil
        # x = sin t + 2 sin 2t is 5.4718 wide (twice 2.7359, its largest x, at t = 0.9359), and the ribbon reaches
        # half its width beyond the line on both sides: (200 - 32) / 5.4718 and (200 - 24) / 5.4718. The start: the
        # crossing where a comes out from under b, at cos t = -1/4 and a third of a turn on:
        # 1.823477 + 2.094395; from there the line runs a -> b -> c down in t.
        for drawing, ribbon, unit in (('knot.svg', 32, 30.703), ('knot-small.svg', 24, 32.165)):
            g = self.mod.knot_geometry(drawing, ribbon)
            self.assertLessEqual(abs(g['unit'] - unit), 0.002, drawing)
            self.assertLessEqual(abs(g['start'] - 3.917872), 0.000001, drawing)
            self.assertEqual(g['direction'], -1, drawing)

    def test_a_ribbon_of_another_width_is_refused(self):
        # the line of a ribbon that is not the drawing's own does not run in the middle of the strands
        for drawing, width in (('knot.svg', 24), ('knot-small.svg', 32), ('knot.svg', 30)):
            with self.assertRaises(ValueError) as caught:
                self.mod.knot_geometry(drawing, width)
            self.assertIn('centreline', str(caught.exception))

    def test_a_drawing_that_is_not_the_knot_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            self.mod.knot_strands('foreground.svg')             # the launcher's picture: another field
        self.assertIn('not a knot', str(caught.exception))

    def test_a_control_without_its_marker_lines_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            self.mod.control_with_block('Item {\n}\n')
        self.assertIn('marker', str(caught.exception))
        twice = '\n'.join([self.mod.KNOT_BLOCK_BEGIN, self.mod.KNOT_BLOCK_END] * 2)
        with self.assertRaises(ValueError):
            self.mod.control_with_block(twice)


class TestShaderOfTheBand(unittest.TestCase):
    """The shader that draws the band: the pipeline refuses a source that does not follow the brand's drawings, and
    the baked file in the tree is the one baked from the source in the tree."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _make_icons()
        with open(SHADER, encoding='utf-8') as f:
            cls.source = f.read()

    def test_the_length_of_the_line_as_the_shader_computes_it(self):
        # The speed along x = sin t + 2 sin 2t, y = cos t - 2 cos 2t is sqrt(17 + 8 cos 3t): between 3 and 5.
        # Walked in six steps of a sixth of a third of a turn by Simpson's rule (speeds 5, 4.891, 4.583, 4.123,
        # 3.606, 3.162, 3 over half a period of the speed, twice): one lap is 25.527 long; the mean speed is that
        # over a whole turn, 4.0627. The four terms of the series as a calculation kept outside this tree gives
        # them (the same integral in two hundred thousand steps): each a small part of the one before, the
        # fifth would be a seventh of the fourth
        mean, series, lap = self.mod.trefoil_length()
        self.assertLessEqual(abs(lap - 25.527), 0.001)
        self.assertLessEqual(abs(mean - 4.0627), 0.0001)
        self.assertEqual([round(b, 6) for b in series], [0.330708, -0.010252, 0.000851, -0.000099])

    def test_the_source_in_the_tree_follows_the_drawings(self):
        """linter"""
        self.assertIsNone(self.mod.check_shader(self.source))
        found = self.mod.shader_constants(self.source)
        self.assertEqual(sorted(found), ['B1', 'B2', 'B3', 'B4', 'LAP', 'MEAN', 'START', 'THIRD', 'TURN'])
        # where the ribbon starts, a third of a turn and a whole turn, by hand (see the cell of the start above)
        self.assertLessEqual(abs(found['START'] - 3.917872), 0.000001)
        self.assertLessEqual(abs(found['THIRD'] - 2.094395), 0.000001)
        self.assertLessEqual(abs(found['TURN'] - 6.283185), 0.000001)

    def test_a_shader_that_starts_elsewhere_or_measures_the_line_otherwise_is_refused(self):
        # every constant in turn, moved by a thousandth: the ribbon would start beside the crossing, or the band
        # would not go round in one lap
        for name in ('START', 'THIRD', 'TURN', 'MEAN', 'LAP', 'B1'):
            old = re.search(r'^const float %s = ([-0-9.e]+);' % name, self.source, re.M)
            moved = self.source.replace(old.group(0), 'const float %s = %r;' % (name, float(old.group(1)) + 0.001))
            with self.assertRaises(ValueError) as caught:
                self.mod.check_shader(moved)
            self.assertIn(name, str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            self.mod.check_shader(self.source.replace('const float B4', 'const float B9'))
        self.assertIn('must define the constants', str(caught.exception))

    def test_a_shader_that_takes_an_angle_by_the_two_argument_arc_tangent_is_refused(self):
        # Seen on the device and by no cell: for an item that is not turned at all the emulator's software GPU
        # answers atan(-0.0, 1.0) with half a turn, and a held band stood half a lap from its place. The shader
        # as it is takes the angle by the one-argument arc tangent; the form it had is refused
        self.assertEqual(self.source.count('turned = atan(si / co)'), 1)
        with self.assertRaises(ValueError) as caught:
            self.mod.check_shader(self.source.replace('turned = atan(si / co)', 'turned = atan(si, co)'))
        self.assertIn('two-argument atan', str(caught.exception))

    def test_the_baked_shader_is_the_one_baked_from_the_source_in_the_tree(self):
        """linter"""
        # The pipeline writes, at each baking, the sha256 of the source it baked and of what came out into the
        # control. No cell can bake (the baker is a tool of the Qt the APK is built with, not of this image): a
        # source changed without baking, or a baked file replaced, is seen by its sha256; that the baked file
        # behaves as the source says is what the scenes measure.
        with open(CONTROL, encoding='utf-8') as f:
            source_sha, baked_sha = self.mod.recorded_shader(f.read())
        self.assertEqual(_sha256(SHADER), source_sha)
        self.assertEqual(_sha256(SHADER_BAKED), baked_sha)

    def test_a_source_changed_without_baking_is_refused(self):
        with open(CONTROL, encoding='utf-8') as f:
            text = f.read()
        recorded = self.mod.recorded_shader(text)[0]
        stale = text.replace(recorded, '0' * 64)
        with self.assertRaises(ValueError) as caught:
            self.mod.control_with_block(stale)
        self.assertIn('was not baked from the source', str(caught.exception))

    def test_the_baked_shader_carries_the_kinds_of_glsl_qt_links_it_with(self):
        """linter"""
        # A baked shader is a packed list of the same shader in several languages. Qt links the fragment shader
        # with its own vertex shader of ShaderEffect, which is baked for GLSL "100 es" (Android), 120 and 150: a
        # fragment shader of another kind ("300 es") is chosen first on Android and does not link there.
        with open(SHADER_BAKED, 'rb') as f:
            raw = f.read()
        unpacked = zlib.decompress(raw[4:])
        self.assertEqual(struct.unpack('>I', raw[:4])[0], len(unpacked))
        self.assertEqual(re.findall(rb'#version [0-9a-z ]+', unpacked),
                         [b'#version 100', b'#version 120', b'#version 150'])
        self.assertEqual(self.mod.SHADER_GLSL, '100 es,120,150')
        # the inputs the control gives it, by the names the control gives them
        names = set(re.findall(rb'\b(?:phase|span|ink|shape|strandA|strandB|strandC)\b', unpacked))
        self.assertEqual(sorted(names), [b'ink', b'phase', b'shape', b'span', b'strandA', b'strandB', b'strandC'])
        lines = list(_code_lines(CONTROL))
        start = next(i for i, line in enumerate(lines) if line.strip() == 'ShaderEffect {')
        indent = lines[start][:len(lines[start]) - len(lines[start].lstrip())]
        effect = '\n'.join(lines[start:lines.index(indent + '}', start)])
        self.assertEqual(sorted(re.findall(r'property \w+ (\w+):', effect)),
                         ['ink', 'phase', 'shape', 'span', 'strandA', 'strandB', 'strandC'])
        # the turn of the item is read from how its coordinates change from pixel to pixel: on Android's GLSL
        # that needs an extension, which the baker must have asked for
        self.assertEqual(unpacked.count(b'#extension GL_OES_standard_derivatives : require'), 1)

    def test_the_apk_packs_every_kind_of_file_the_material_3_gui_is_made_of(self):
        """linter"""
        # the Android build takes only files whose extension its list names: a baked shader left out would be a
        # knot without its band on every phone and nothing red anywhere
        with open(os.path.join(ROOT, 'contrib', 'android', 'buildozer_qml.spec'), encoding='utf-8') as f:
            lists = re.findall(r'^source\.include_exts = (.*)$', f.read(), re.M)
        self.assertEqual(len(lists), 1)
        packed = lists[0].split(',')
        self.assertIn('qsb', packed)
        kinds = {os.path.splitext(name)[1].lstrip('.') for d in M3_DIRS for _p, _d, names in os.walk(d)
                 for name in names}
        self.assertEqual(sorted(kinds), ['qml', 'qsb'])
        self.assertEqual(sorted(kinds - set(packed)), [])
        self.assertEqual(os.path.basename(SHADER_BAKED), re.search(r"fragmentShader: '([^']+)'",
                                                                   '\n'.join(_code_lines(CONTROL))).group(1))


# ------------------------------------------------------------------------------------------------------------ scenes
_SCENE_SCRIPT = r'''
import json, os, struct, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication, QColor, QFont, QImage
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtQuick import QQuickWindow

m3dir, scene, theme = sys.argv[1:4]
steps, imports = json.loads(sys.argv[4]), json.loads(sys.argv[5])


class Dummy(QObject):
    pass


class Config(QObject):
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return theme
    @pyqtProperty(int, constant=True)
    def m3TextScale(self): return 100


class Plugin(QObject):
    """the trustedcoin plugin as its two pages use it, busy for ever"""
    termsAndConditionsRetrieved = pyqtSignal(str)
    termsAndConditionsError = pyqtSignal(str)
    otpError = pyqtSignal(str)
    otpSuccess = pyqtSignal()
    remoteKeyError = pyqtSignal(str)
    calls = []
    @pyqtProperty(bool, constant=True)
    def busy(self): return True
    @pyqtProperty(str, constant=True)
    def remoteKeyState(self): return ''
    @pyqtProperty(str, constant=True)
    def otpSecret(self): return ''
    @pyqtProperty(str, constant=True)
    def shortId(self): return ''
    @pyqtSlot()
    def fetchTermsAndConditions(self): self.calls.append('fetchTermsAndConditions')
    @pyqtSlot()
    def createKeystore(self): self.calls.append('createKeystore')


class AppController(QObject):
    plugins = {}
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(str, result=QObject)
    def plugin(self, name): return self.plugins.setdefault(name, Plugin())


class Build(QObject):
    @pyqtProperty(str, constant=True)
    def electrum_version(self): return '0'
    @pyqtProperty(str, constant=True)
    def protocol_version(self): return '0'
    @pyqtProperty(str, constant=True)
    def qt_version(self): return '0'
    @pyqtProperty(str, constant=True)
    def pyqt_version(self): return '0'


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
engine = QQmlEngine()
warnings = []  # everything Qt and the QML say: console.warn, binding errors, missing files
qInstallMessageHandler(lambda _type, _context, text: warnings.append(text))
objs = [Config(), AppController(), Build()]
for name, o in zip(('Config', 'AppController', 'BUILD'), objs):
    engine.rootContext().setContextProperty(name, o)
engine.rootContext().setContextProperty('FixedFont', 'Roboto')
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       + ''.join('import "%s"\n' % QUrl.fromLocalFile(d).toString() for d in [m3dir] + imports) + scene)
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)


def settle(seconds):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


def colours(img, step, k):
    """the colour of every point asked for (in dp), and every colour of every area asked for with the number of its
    pixels"""
    out = {'points': {name: QColor(img.pixel(int(x * k), int(y * k))).name()
                      for name, (x, y) in step.get('points', {}).items()}, 'areas': {}}
    for name, (x, y, width, height) in step.get('areas', {}).items():
        seen = {}
        for j in range(int(y * k), int((y + height) * k)):
            for i in range(int(x * k), int((x + width) * k)):
                colour = QColor(img.pixel(i, j)).name()
                seen[colour] = seen.get(colour, 0) + 1
        out['areas'][name] = seen
    return out


def look(step):
    """the state the scene tells, when it was looked at, and the colours asked for, of the window as Qt draws it"""
    out = {'state': json.loads(w.state()), 'app': app.applicationState().name}
    # when the picture is taken: as its taking begins - the picture shows the animation as it is then, however
    # long the drawing of it takes (the first one is long: the shader is compiled for it)
    out['at'] = time.monotonic()
    if 'points' in step or 'areas' in step:
        out.update(colours(w.grabWindow(), step, w.devicePixelRatio()))
    return out


def screen():
    """what the X server shows (Xvfb keeps its screen in a file, in the XWD format): the only way to look while this
    thread does not serve Qt"""
    with open(os.path.join(os.environ['BUSY_SCREEN'], 'Xvfb_screen0'), 'rb') as f:
        raw = f.read()
    head = struct.unpack('>25I', raw[:100])
    size, width, height, line, entries = head[0], head[4], head[5], head[12], head[19]
    start = size + 12 * entries
    return QImage(raw[start:start + line * height], width, height, line, QImage.Format.Format_RGB32).copy()


def stall(step):
    """This thread stops serving Qt: it only sleeps and reads the X server's screen, `samples` times, `gap` seconds
    apart. Per sample: the colours asked for, and in every area the number of pixels that differ from the sample
    before (from the screen at the start of the stall, for the first)."""
    out, before = [], screen()
    for _ in range(step['stall']['samples']):
        time.sleep(step['stall']['gap'])
        # when the screen was read: as the reading begins (what is made of the picture afterwards takes time that
        # is not the picture's). The picture itself may be older: the X server shows what it was last given
        at = time.monotonic()
        img = screen()
        sample = colours(img, {'points': step.get('points', {})}, 1)
        sample['changed'] = {}
        for name, (x, y, width, height) in step.get('areas', {}).items():
            sample['changed'][name] = sum(1 for j in range(y, y + height) for i in range(x, x + width)
                                          if img.pixel(i, j) != before.pixel(i, j))
        sample['at'] = at
        out.append(sample)
        before = img
    return {'samples': out}


# before the window is made the active one the application is not active
out = {'density': w.devicePixelRatio(), 'created': {'state': json.loads(w.state()), 'app': app.applicationState().name},
       'steps': {}}
for step in steps:
    if step.get('activate'):
        w.requestActivate()
        settle(0.3)
    for name, value in step.get('set', {}).items():
        w.setProperty(name, value)
    changed_at = time.monotonic()
    if 'stall' in step:
        out['steps'][step['name']] = stall(step)    # nothing is served between the change above and the stall
        continue
    settle(step.get('settle', 0.3))
    out['steps'][step['name']] = dict(look(step), changed_at=changed_at)
out['warnings'] = warnings
out['plugin_calls'] = Plugin.calls
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''


def run_scene(scene, steps, theme='light', density='1', opengl=True, loop='basic', imports=None):
    """Runs a scene in a subprocess and returns what it tells. `opengl`: drawn by Qt's OpenGL scene graph, on the xcb
    platform of an X server without a screen (Xvfb) started for this scene alone; otherwise by Qt's software
    renderer on the offscreen platform, which draws no shaders. `loop`: Qt's render loop, 'basic' (everything on the
    one thread) or 'threaded' (a thread of its own draws, as on Android)."""
    scene = scene.replace('%BG%', BG).replace('%INK%', INK)
    # QSG_USE_SIMPLE_ANIMATION_DRIVER: Qt's render thread counts a sixtieth of a second for every picture it draws,
    # trusting the screen to pace it; an X server without a screen paces nothing, so it is told to go by the clock
    env = dict(os.environ, QT_QUICK_CONTROLS_STYLE='Material', QT_SCALE_FACTOR=density, QSG_RENDER_LOOP=loop,
               QSG_USE_SIMPLE_ANIMATION_DRIVER='1')
    args = [sys.executable, '-c', _SCENE_SCRIPT, M3, scene, theme, json.dumps(steps),
            json.dumps([os.path.join(M3, 'controls')] if imports is None else imports)]
    if not opengl:
        return _told(subprocess.run(args, capture_output=True, text=True, timeout=240,
                                    env=dict(env, QT_QPA_PLATFORM='offscreen')))
    with tempfile.TemporaryDirectory(prefix='electrum-unittest-busy-mark-') as tmp:
        # the X server chooses a free display itself and writes its number
        read_end, write_end = os.pipe()
        try:
            server = subprocess.Popen(['Xvfb', '-displayfd', str(write_end), '-screen', '0', '1600x1200x24',
                                       '-nolisten', 'tcp', '-fbdir', tmp], pass_fds=(write_end,),
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            raise AssertionError('the scenes of the band are drawn with OpenGL on an X server without a screen: '
                                 'Xvfb is not installed here')
        finally:
            os.close(write_end)
        try:
            if not select.select([read_end], [], [], 30)[0]:
                raise AssertionError('Xvfb did not start')
            display = os.read(read_end, 16).decode().strip()
            if not display.isdigit():
                raise AssertionError('Xvfb did not tell its display: %r' % display)
            return _told(subprocess.run(args, capture_output=True, text=True, timeout=240,
                                        env=dict(env, QT_QPA_PLATFORM='xcb', DISPLAY=':' + display, BUSY_SCREEN=tmp)))
        finally:
            os.close(read_end)
            server.terminate()
            server.wait(timeout=30)


def _told(proc):
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    return out


# what a scene can tell about the shader of a knot: the effect's status as Qt names it (0 compiled, 1 not yet, 2 an
# error)
_FIND = r"""
    function find(item, test) {
        if (test(item))
            return item
        for (var i = 0; i < item.children.length; i++) {
            var found = find(item.children[i], test)
            if (found)
                return found
        }
        return null
    }
    function shaderOf(knot) {
        var effect = find(knot, function(i) { return i.fragmentShader !== undefined })
        return effect === null ? 'none' : effect.status
    }
"""

# One knot, one unit of the brand's field to a pixel, held at the phase the cell sets.
_KNOT_SCENE = r"""
ApplicationWindow {
    id: app
    width: 260
    height: 260
    visible: true
    color: '%BG%'
    property QtObject m3: M3Theme {}
    Material.theme: m3.dark ? Material.Dark : Material.Light

    property real ph: 0
    property bool one: false
    property color ink: '%INK%'

    M3BusyIndicator {
        id: knot
        width: 240
        height: 240
        phase: app.ph
        paused: true
        mono: app.one
        color: app.ink
    }
""" + _FIND + r"""
    function state() {
        return JSON.stringify({ drawing: knot.drawing, animating: knot.animating, side: knot.side,
                                shader: shaderOf(knot), api: knot.GraphicsInfo.api })
    }
}
"""

_APEXES = {'a': APEX['a'], 'b': APEX['b'], 'c': APEX['c']}
_BAND_POINTS = dict(_APEXES, over_b=OVER['b'], over_c=OVER['c'], over_a=OVER['a'])
# the heads of the band the cells look at, and the points that are under the band at each (see the places along the
# ribbon above: the band is a fifth of the ribbon long behind its head)
BAND = {
    0.05: {'over_c'},
    0.15: {'a'},
    0.25: {'a', 'over_a'},
    0.35: {'over_a'},
    0.45: set(),
    0.55: {'b'},
    0.65: {'b', 'over_b'},
    0.75: {'over_b'},
    0.85: {'c'},
    0.95: {'c', 'over_c'},
}


def _knot_steps():
    steps = []
    for head in BAND:
        steps.append({'name': 'band_%.2f' % head, 'set': {'ph': head, 'one': False}, 'points': _BAND_POINTS})
    steps.append({'name': 'band_across', 'set': {'ph': 0.10, 'one': False},
                  'points': dict(_BAND_POINTS, after=AFTER_THE_CROSSING, before=BEFORE_THE_CROSSING,
                                 gap_after=GAP_AFTER, gap_before=GAP_BEFORE)})
    # the head a hair past the fifteenth point of the pipeline's line (0.1167 of the ribbon, the point (118.3, 36)
    # on the top of a), and a hair before it: on the centreline 5 units behind the head, and 5 and 10 units ahead
    for name, hair in (('head_past_a_point', 0.001), ('head_before_a_point', -0.001)):
        steps.append({'name': name, 'set': {'ph': (14 + hair) / 120, 'one': False},
                      'points': {'behind': (123, 36), 'ahead_5': (113, 36), 'ahead_10': (108, 38)}})
    steps.append({'name': 'one_band', 'set': {'ph': 0.15, 'one': True}, 'points': _APEXES})
    # the place changes its colour while the band is held where it is (the last step: the ink stays changed)
    steps.append({'name': 'one_band_other_ink', 'set': {'ink': OTHER_INK}, 'points': _APEXES})
    return steps


class _KnotScene:
    """the cells of one knot, for the theme the subclass names"""
    theme = None

    @classmethod
    def setUpClass(cls):
        cls.out = run_scene(_KNOT_SCENE, _knot_steps(), cls.theme)
        cls.primary, cls.amber = PRIMARY[cls.theme], AMBER[cls.theme]

    def points(self, step):
        return self.out['steps'][step]['points']

    def test_the_scene_is_the_master_at_one_unit_to_a_pixel_and_says_nothing(self):
        self.assertEqual(self.out['density'], 1)
        # the shader is compiled, by OpenGL (3 in Qt's list of what draws a window)
        self.assertEqual(self.out['steps']['band_0.05']['state'],
                         {'drawing': 'regular', 'animating': False, 'side': 240, 'shader': 0, 'api': 3})
        self.assertEqual(self.out['warnings'], [])

    def test_the_band_is_where_the_phase_puts_it_and_never_on_the_strand_it_runs_under(self):
        for head, lit in BAND.items():
            expected = {name: self.amber if name in lit else self.primary for name in _BAND_POINTS}
            self.assertEqual(self.points('band_%.2f' % head), expected, 'head at %.2f' % head)

    def test_the_band_dives_under_a_strand_and_comes_out_on_the_other_side(self):
        # the head a tenth of the ribbon past the crossing where a comes out from under b: the band lies on the end
        # of c and on the start of a, and neither on b between them nor in the two gaps beside b
        p = self.points('band_across')
        self.assertEqual({k: p[k] for k in ('before', 'after')}, {'before': self.amber, 'after': self.amber})
        self.assertEqual(p['over_b'], self.primary)
        self.assertEqual({k: p[k] for k in ('gap_before', 'gap_after')}, {'gap_before': BG, 'gap_after': BG})

    def test_the_head_of_the_band_is_a_straight_cut_also_at_a_point_of_the_line(self):
        # seen on the device with the first form of the band: with the head next to a point of the line the end of
        # the band came out round, a half disc ahead of the cut. Ahead of the head the strand keeps its colour
        for step in ('head_past_a_point', 'head_before_a_point'):
            self.assertEqual(self.points(step), {'behind': self.amber, 'ahead_5': self.primary,
                                                 'ahead_10': self.primary}, step)

    # --- one colour
    # the strands are the ink at 0.38 over the ground: 224 + 0.38 * (186 - 224) and 224 + 0.38 * (26 - 224)
    DIMMED = (210, 149, 149)

    def test_one_colour_lights_by_brightness(self):
        p = self.points('one_band')
        self.assertEqual(p['a'], INK)                      # the band lies on the top of a (head at 0.15)
        for strand in 'bc':
            self.assertLessEqual(_colour_off(p[strand], self.DIMMED), 2, strand)

    def test_a_held_band_follows_a_change_of_the_colour_of_its_place(self):
        # the same band, not moving, after the place changed its colour: drawn anew in the new colour, and the
        # strands dimmed towards it: 224 + 0.38 * (26 - 224) and 224 + 0.38 * (186 - 224)
        p = self.points('one_band_other_ink')
        self.assertEqual(p['a'], OTHER_INK)
        for strand in 'bc':
            self.assertLessEqual(_colour_off(p[strand], (149, 149, 210)), 2, strand)


class TestKnotLight(_KnotScene, unittest.TestCase):
    theme = 'light'


class TestKnotDark(_KnotScene, unittest.TestCase):
    theme = 'dark'


# Boxes around the width where the drawing changes, on a dense screen (4 pixels to a dp), all with the band on the
# top of strand a.
_SIZES_SCENE = r"""
ApplicationWindow {
    id: app
    width: 260
    height: 80
    visible: true
    color: '%BG%'
    property QtObject m3: M3Theme {}
    Material.theme: m3.dark ? Material.Dark : Material.Light

    M3BusyIndicator { id: thin; x: 0; width: 38; height: 38; paused: true; phase: 0.2 }
    M3BusyIndicator { id: full; x: 60; width: 39; height: 39; paused: true; phase: 0.2 }
    M3BusyIndicator { id: wide; x: 120; width: 60; height: 24; paused: true; phase: 0.2 }
    M3BusyIndicator { id: bare; x: 190; paused: true; phase: 0.2 }
    BusyIndicator { id: ring; x: 190; y: 100; running: false }
    function state() {
        return JSON.stringify({ thin: thin.drawing, full: full.drawing, wide: wide.drawing, bare: bare.drawing,
                                bareBox: [bare.width, bare.height, bare.implicitWidth, bare.implicitHeight],
                                ringBox: [ring.width, ring.height], choice: bare.variant !== undefined,
                                running: bare.running })
    }
}
"""


class TestDrawingAndBox(unittest.TestCase):
    """The knot is the largest square in the box; a knot narrower than 32 (five sixths of the square) is the thin
    drawing of the brand, a wider one the master; a place that gives no box gets the box of Qt's ring."""

    @classmethod
    def setUpClass(cls):
        # a point of the brand's field in a square of `side` at (x0, 0)
        def at(x0, side, x, y):
            return (x0 + x * side / 240, y * side / 240)
        cls.out = run_scene(_SIZES_SCENE, [{'name': 'look', 'points': {
            # 120, 32: in the ribbon of both drawings; 120, 48: in the ribbon of the master only (its inner edge is
            # at 52, the thin drawing's at 44)
            'thin_ribbon': at(0, 38, 120, 32), 'thin_48': at(0, 38, 120, 48),
            'full_ribbon': at(60, 39, 120, 32), 'full_48': at(60, 39, 120, 48),
            # a box 60 wide and 24 high: the square is 24, in the middle (from 138 to 162)
            'wide_ribbon': at(138, 24, 120, 32), 'wide_left': (125, 12), 'wide_right': (175, 12),
        }}], density='4')
        cls.state = cls.out['steps']['look']['state']
        cls.points = cls.out['steps']['look']['points']

    def test_a_knot_narrower_than_32_is_the_thin_drawing(self):
        self.assertEqual(self.out['density'], 4)
        self.assertEqual(self.state['thin'], 'small')          # 38 * 5 / 6 = 31.67
        self.assertEqual((self.points['thin_ribbon'], self.points['thin_48']), (AMBER['light'], BG))

    def test_a_knot_of_32_and_wider_is_the_master(self):
        self.assertEqual(self.state['full'], 'regular')        # 39 * 5 / 6 = 32.5
        self.assertEqual((self.points['full_ribbon'], self.points['full_48']), (AMBER['light'], AMBER['light']))

    def test_the_knot_is_the_largest_square_in_the_middle_of_the_box(self):
        self.assertEqual(self.state['wide'], 'small')
        self.assertEqual(self.points['wide_ribbon'], AMBER['light'])
        self.assertEqual((self.points['wide_left'], self.points['wide_right']), (BG, BG))

    def test_a_place_that_gives_no_box_gets_the_box_of_the_ring(self):
        self.assertEqual(self.state['ringBox'], [60, 60])      # Qt's ring in the Material style
        self.assertEqual(self.state['bareBox'], [60, 60, 60, 60])
        self.assertEqual(self.state['bare'], 'regular')

    def test_a_control_waits_unless_told_and_has_one_animation(self):
        # `choice`: whether the control has anything to choose an animation by
        self.assertEqual((self.state['choice'], self.state['running']), (False, True))
        self.assertEqual(self.out['warnings'], [])


# The animation: seven indicators that differ in one thing each.
_RUNS_SCENE = r"""
ApplicationWindow {
    id: app
    width: 400
    height: 80
    visible: true
    color: '%BG%'
    property QtObject m3: M3Theme {}
    Material.theme: m3.dark ? Material.Dark : Material.Light

    property bool wait: true
    property bool shown: true
    property bool itself: true
    property bool there: true

    M3BusyIndicator { id: seen; x: 0; width: 48; height: 48 }
    M3BusyIndicator { id: idle; x: 60; width: 48; height: 48; running: false }
    Item {
        x: 120
        visible: app.shown
        M3BusyIndicator { id: inside; width: 48; height: 48 }
    }
    M3BusyIndicator { id: own; x: 180; width: 48; height: 48; visible: app.itself }
    M3BusyIndicator { id: place; x: 240; width: 48; height: 48; running: app.wait }
    M3BusyIndicator { id: held; x: 300; width: 48; height: 48; paused: true; phase: 0.5 }
    // a place that is taken away at the very moment it stops waiting
    Loader {
        id: gone
        x: 350
        active: app.there
        sourceComponent: M3BusyIndicator { width: 48; height: 48; running: app.wait }
    }
    // whether a control holds its knot: the item its loader has made
    function holds(control) {
        for (var i = 0; i < control.children.length; i++)
            if (control.children[i].sourceComponent !== undefined)
                return control.children[i].item !== null
        return 'no loader'
    }
    function state() {
        var out = { knots: [] }
        var all = { seen: seen, idle: idle, inside: inside, own: own, place: place, held: held }
        for (var name in all) {
            out[name] = all[name].animating
            if (holds(all[name]))
                out.knots.push(name)
        }
        out.gone = gone.item === null ? 'no control' : gone.item.animating
        return JSON.stringify(out)
    }
}
"""


class TestRunsOnlyWhileSeen(unittest.TestCase):
    """The animation runs only while the place waits, the control is visible and the app is the active one. Read
    from the animation itself (`animating`: whether the control's animator runs); that a running band really
    travels is the business of the cells that look at it. And a control holds a knot (pictures, the shader's
    item, the animator) only while its place waits - `knots`: the controls that hold one."""

    BOX = {'seen': (0, 0, 48, 48), 'idle': (60, 0, 48, 48), 'place': (240, 0, 48, 48), 'gone': (350, 0, 48, 48)}

    @classmethod
    def setUpClass(cls):
        cls.out = run_scene(_RUNS_SCENE, [
            {'name': 'inactive'},
            {'name': 'active', 'activate': True, 'areas': cls.BOX},
            {'name': 'stopped', 'set': {'wait': False, 'shown': False, 'itself': False, 'there': False},
             'areas': cls.BOX},
            {'name': 'again', 'set': {'wait': True, 'shown': True, 'itself': True}, 'areas': cls.BOX},
        ])

    def test_nothing_runs_before_the_app_is_the_active_one(self):
        nothing = dict.fromkeys(('seen', 'idle', 'inside', 'own', 'place', 'held', 'gone'), False)
        # nothing animates; and from the moment they are made - before anything else has happened - the controls
        # whose places wait hold their knots, and the one whose place does not wait holds none
        nothing['knots'] = ['seen', 'inside', 'own', 'place', 'held']
        self.assertEqual(self.out['created']['app'], 'ApplicationInactive')   # produced: not active yet
        self.assertEqual(self.out['created']['state'], nothing)
        # and it stays so, with the window shown and time passing, until the app is made the active one
        self.assertEqual(self.out['steps']['inactive']['app'], 'ApplicationInactive')
        self.assertEqual(self.out['steps']['inactive']['state'], nothing)

    def test_in_the_active_app_it_runs_where_the_place_waits_and_is_seen(self):
        self.assertEqual(self.out['steps']['active']['app'], 'ApplicationActive')
        self.assertEqual(self.out['steps']['active']['state'],
                         {'seen': True, 'idle': False, 'inside': True, 'own': True, 'place': True, 'held': False,
                          'gone': True, 'knots': ['seen', 'inside', 'own', 'place', 'held']})

    def test_it_stops_when_the_place_stops_waiting_or_the_control_is_hidden(self):
        # a hidden control whose place still waits keeps its knot; the place that stopped waiting has dropped it
        self.assertEqual(self.out['steps']['stopped']['state'],
                         {'seen': True, 'idle': False, 'inside': False, 'own': False, 'place': False, 'held': False,
                          'gone': 'no control', 'knots': ['seen', 'inside', 'own', 'held']})

    def test_it_runs_again_when_the_place_waits_again_and_the_control_is_shown(self):
        self.assertEqual(self.out['steps']['again']['state'],
                         {'seen': True, 'idle': False, 'inside': True, 'own': True, 'place': True, 'held': False,
                          'gone': 'no control', 'knots': ['seen', 'inside', 'own', 'place', 'held']})

    def test_a_place_that_does_not_wait_shows_nothing_in_its_box(self):
        whole = 48 * 48
        self.assertEqual(self.out['steps']['active']['areas']['idle'], {BG: whole})
        self.assertEqual(self.out['steps']['stopped']['areas']['place'], {BG: whole})
        # a place taken away as it stops waiting leaves nothing behind either (and its control, which had asked to
        # drop its knot a moment later, says nothing when that moment comes: no warning, below)
        self.assertIn(AMBER['light'], self.out['steps']['active']['areas']['gone'])
        self.assertEqual(self.out['steps']['stopped']['areas']['gone'], {BG: whole})
        # and the same box shows the knot while the place waits: the strands are the theme's primary, the band
        # the amber of the mark
        for step, box in (('again', 'place'), ('active', 'seen')):
            colours = self.out['steps'][step]['areas'][box]
            self.assertIn(PRIMARY['light'], colours, step)
            self.assertIn(AMBER['light'], colours, step)
        self.assertEqual(self.out['warnings'], [])


# ------------------------------------------------------------------------------------------- the band that travels
def _band(points, amber):
    """Where the band is on a knot looked at, by the places along the ribbon that are to be seen: (where the head of
    the band is, as a fraction of the ribbon; the number of places under the band). The places under the band are
    one run along the ribbon. If the place after the last of them is to be seen (and is not under the band), the
    head lies between the two. Otherwise the head is where the ribbon runs under a strand, and the tail is not: the
    tail lies between the first place under the band and the place before it, and the head a band's length on.
    Either way the head is told to half a place."""
    order = [k for k, _x, _y in SEEN]
    lit = [points['r%d' % k] == amber for k in order]
    ends = [i for i in range(len(order)) if lit[i] and not lit[(i + 1) % len(order)]]
    starts = [i for i in range(len(order)) if lit[i] and not lit[i - 1]]
    under = [k for k, on in zip(order, lit) if on]
    if len(ends) != 1 or len(starts) != 1:
        raise AssertionError('the band is not one stretch of the ribbon: places %s' % under)
    last, first = order[ends[0]], order[starts[0]]
    if (last + 1) % PLACES_ALONG in order:
        head = last + 0.5
    elif (first - 1) % PLACES_ALONG in order:
        head = first - 0.5 + BAND_LENGTH * PLACES_ALONG
    else:
        raise AssertionError('neither end of the band is to be seen: places %s' % under)
    return head % PLACES_ALONG / PLACES_ALONG, sum(lit)


def _between(a, b):
    """how far round the ribbon it is from a to b, going forward: -0.5 .. 0.5 of a lap"""
    return (b - a + 0.5) % 1 - 0.5


def _off_the_clock(first, second, amber):
    """Two looks at a running band: (how far the head got between them, how far a lap in two seconds takes it in the
    time between them, the difference of the two), in laps."""
    moved = _between(_band(first['points'], amber)[0], _band(second['points'], amber)[0])
    expected = (second['at'] - first['at']) / LAP_SECONDS
    return moved, expected, abs(_between(expected % 1, moved % 1))


# How far a look may be off the clock, in laps: each of two looks tells the head to half a place, the end of the band
# may shade one place more, and a look falls on a picture drawn a moment before (a fifteenth of a second is allowed)
OFF_THE_CLOCK = 2 / PLACES_ALONG + 1 / 30


_RIBBON_POINTS = {'r%d' % k: (x, y) for k, x, y in SEEN}

# One running knot at one unit of the brand's field to a pixel.
_TRAVEL_SCENE = r"""
ApplicationWindow {
    id: app
    width: 260
    height: 260
    visible: true
    color: '%BG%'
    property QtObject m3: M3Theme {}
    Material.theme: m3.dark ? Material.Dark : Material.Light

    property bool hold: false
    property real ph: 0

    M3BusyIndicator { id: knot; width: 240; height: 240; paused: app.hold; phase: app.ph }
    function state() { return JSON.stringify({ animating: knot.animating }) }
}
"""


class TestTheBandTravels(unittest.TestCase):
    """A band that runs is looked at four times, about a third of a second apart: where it is each time, and
    whether it has got as far as the time that passed says - forward along the ribbon, one lap in two seconds.
    Then it is held, and let go again. (Qt's basic render loop: its animations go by the clock.)"""

    @classmethod
    def setUpClass(cls):
        steps = [{'name': 'look_%d' % i, 'activate': i == 0, 'settle': 0.35, 'points': _RIBBON_POINTS}
                 for i in range(4)]
        steps += [{'name': 'held', 'set': {'hold': True, 'ph': 0.55}, 'points': _BAND_POINTS},
                  {'name': 'held_further_on', 'set': {'ph': 0.85}, 'points': _BAND_POINTS},
                  {'name': 'let_go', 'set': {'ph': 0.4, 'hold': False}, 'settle': 0.4, 'points': _RIBBON_POINTS}]
        cls.out = run_scene(_TRAVEL_SCENE, steps)
        cls.looks = [cls.out['steps']['look_%d' % i] for i in range(4)]

    def test_a_running_band_is_a_fifth_of_the_ribbon(self):
        for i, look in enumerate(self.looks):
            self.assertEqual(look['state'], {'animating': True}, i)
            # twelve of the sixty places are a fifth; up to five of them are where the ribbon runs under a strand
            # and are not looked at, and an end of the band may fall between two places
            self.assertIn(_band(look['points'], AMBER['light'])[1], range(6, 14), i)

    def test_it_travels_forward_one_lap_in_two_seconds(self):
        telling = 0
        for i, (first, second) in enumerate(zip(self.looks, self.looks[1:])):
            moved, expected, off = _off_the_clock(first, second, AMBER['light'])
            self.assertLessEqual(off, OFF_THE_CLOCK, 'looks %d and %d: %.3f s apart, the head moved %.3f of a lap'
                                 % (i, i + 1, second['at'] - first['at'], moved))
            # only a pair of looks well under half a lap apart tells forward from backward
            telling += 0.1 < expected < 0.4
        self.assertGreaterEqual(telling, 2, 'the looks came too far apart to tell which way the band runs: %s'
                                % [round(b['at'] - a['at'], 3) for a, b in zip(self.looks, self.looks[1:])])
        self.assertEqual(self.out['warnings'], [])

    def test_a_band_that_has_run_is_held_where_the_phase_says(self):
        # held after it has travelled, the band is where the phase puts a band that never ran (the same places as
        # in the cells of the held knot), and follows the phase from there
        for step, head in (('held', 0.55), ('held_further_on', 0.85)):
            self.assertEqual(self.out['steps'][step]['state'], {'animating': False}, step)
            expected = {name: AMBER['light'] if name in BAND[head] else PRIMARY['light'] for name in _BAND_POINTS}
            self.assertEqual(self.out['steps'][step]['points'], expected, step)

    def test_a_band_let_go_starts_from_the_phase(self):
        # Put at 0.4 of the ribbon and let go, the band goes on from there: a little later its head is past 0.4 and
        # not further past it than the time since says. (How much less far is not asked: the animator starts with
        # the next picture drawn, whenever that is.) A band that started where the ribbon is counted from, or
        # half a lap on, would be between half a lap and a whole lap past 0.4.
        look = self.out['steps']['let_go']
        self.assertEqual(look['state'], {'animating': True})
        since = (look['at'] - look['changed_at']) / LAP_SECONDS
        self.assertEqual(0.1 < since < 0.4, True, since)
        past = _between(0.4, _band(look['points'], AMBER['light'])[0])
        self.assertEqual(-OFF_THE_CLOCK <= past <= since + OFF_THE_CLOCK, True, (past, since))


# A waiting knot beside Qt's ring, in a window without a frame in the corner of the X server's screen: a pixel of
# the window is the same pixel of that screen.
_STALL_SCENE = r"""
ApplicationWindow {
    id: app
    x: 0
    y: 0
    width: 420
    height: 260
    visible: true
    flags: Qt.FramelessWindowHint
    color: '%BG%'
    property QtObject m3: M3Theme {}
    Material.theme: m3.dark ? Material.Dark : Material.Light

    property bool wait: true

    M3BusyIndicator { id: knot; width: 240; height: 240; running: app.wait }
    BusyIndicator { id: ring; x: 270; y: 20; width: 120; height: 120; running: true }
    function state() { return JSON.stringify({ animating: knot.animating, waits: knot.running }) }
}
"""


class TestTheBandTravelsWhileTheMainThreadIsBusy(unittest.TestCase):
    """The promise of the control: the band keeps travelling whatever the app's main thread does. The scene is
    drawn by Qt's threaded render loop; twice the main thread stops serving Qt for more than a second (it sleeps,
    and reads what the X server shows): once while the place waits, and once from the very moment the place stops
    waiting - how the longest wait of the app ends: "Loading wallet" says it no longer waits and the main thread
    then finishes the wallet without coming round. Each time the band is looked at four times: at every look it
    must be further on than at the look before, and over the whole stall it must have made the way the time that
    passed says. Qt's ring beside the knot is the control: it is what kept turning there before the knot."""

    KNOT, RING = (0, 0, 240, 240), (270, 20, 120, 120)

    @classmethod
    def setUpClass(cls):
        stall = {'stall': {'samples': 4, 'gap': 0.3}, 'points': dict(_RIBBON_POINTS, ground=(250, 5)),
                 'areas': {'ring': cls.RING}}
        cls.out = run_scene(_STALL_SCENE, [
            {'name': 'running', 'activate': True, 'settle': 0.8},
            dict(stall, name='busy_while_waiting'),
            {'name': 'between', 'settle': 0.4},
            dict(stall, name='busy_from_the_end_of_the_wait', set={'wait': False}),
            {'name': 'afterwards', 'settle': 0.5, 'areas': {'knot': cls.KNOT}},
        ], loop='threaded')

    # How far the way made over a whole stall may be off the clock, in laps: the head is read to half a place at
    # the first look and at the last and an end of the band may shade one place more (2 places of 60), and the two
    # pictures may be older than their stamps - the X server shows what it was last given - by a fifth of a second
    # between them (a tenth of a lap)
    OFF_OVER_A_STALL = 2 / PLACES_ALONG + 0.1

    def travelled(self, step):
        """A stall, looked at four times: (how far the head got between each two looks, the way it made over the
        whole stall, the way a lap in two seconds makes in the time from the first look to the last), in laps."""
        samples = self.out['steps'][step]['samples']
        # the X server's screen shows the window where the scene put it: its ground beside the knot
        self.assertEqual([s['points']['ground'] for s in samples], [BG] * 4, step)
        # every look shows a band a fifth of the ribbon long
        self.assertEqual([_band(s['points'], AMBER['light'])[1] in range(6, 14) for s in samples], [True] * 4, step)
        pairs = [_off_the_clock(a, b, AMBER['light']) for a, b in zip(samples, samples[1:])]
        # the looks came less than half a lap apart: only then does a look tell forward from backward
        self.assertEqual([expected < 0.45 for _moved, expected, _off in pairs], [True] * 3, (step, pairs))
        moves = [moved for moved, _expected, _off in pairs]
        return moves, sum(moves), (samples[-1]['at'] - samples[0]['at']) / LAP_SECONDS

    def test_the_band_travels_while_the_place_waits_and_the_thread_is_busy(self):
        self.assertEqual(self.out['steps']['running']['state'], {'animating': True, 'waits': True})
        moves, way, by_the_clock = self.travelled('busy_while_waiting')
        # at every look the band is further on than at the look before; a band that stands, or runs backwards, is not
        self.assertEqual([0.05 < moved < 0.45 for moved in moves], [True] * 3, moves)
        # and over the whole stall it has made the way a lap in two seconds makes
        self.assertLessEqual(abs(way - by_the_clock), self.OFF_OVER_A_STALL, (moves, by_the_clock))

    def test_the_ring_of_qt_turns_through_the_same_stalls(self):
        for step in ('busy_while_waiting', 'busy_from_the_end_of_the_wait'):
            changed = [s['changed']['ring'] for s in self.out['steps'][step]['samples']]
            self.assertEqual([n > 0 for n in changed], [True] * 4, (step, changed))

    def test_the_band_travels_on_when_the_wait_ends_into_a_busy_thread(self):
        self.assertEqual(self.out['steps']['between']['state'], {'animating': True, 'waits': True})
        moves, way, by_the_clock = self.travelled('busy_from_the_end_of_the_wait')
        self.assertEqual([0.05 < moved < 0.45 for moved in moves], [True] * 3, moves)
        self.assertLessEqual(abs(way - by_the_clock), self.OFF_OVER_A_STALL, (moves, by_the_clock))

    def test_the_knot_is_gone_once_the_thread_comes_round(self):
        after = self.out['steps']['afterwards']
        self.assertEqual(after['state'], {'animating': False, 'waits': False})
        self.assertEqual(after['areas']['knot'], {BG: 240 * 240})
        self.assertEqual(self.out['warnings'], [])


# One knot held with its band at the start of the ribbon; the scene turns the item the shader draws, as the control's
# animator does.
_TURN_SCENE = r"""
ApplicationWindow {
    id: app
    width: 260
    height: 260
    visible: true
    color: '%BG%'
    property QtObject m3: M3Theme {}
    Material.theme: m3.dark ? Material.Dark : Material.Light

    // how far the item of the band is turned, in whole turns
    property real turn: 0
    onTurnChanged: find(knot, function(i) { return i.fragmentShader !== undefined }).rotation = 360 * turn

    M3BusyIndicator { id: knot; width: 240; height: 240; phase: 0; paused: true }
""" + _FIND + r"""
    function state() {
        var effect = find(knot, function(i) { return i.fragmentShader !== undefined })
        return JSON.stringify({ turned: effect.rotation, animating: knot.animating })
    }
}
"""


class TestATurnOfTheItemIsALapOfTheBand(unittest.TestCase):
    """What moves the band is a turn of the item its shader draws: the shader reads how far the item is turned and
    puts the head of the band that part of a lap on, and draws the knot where it stands. Here the scene turns the
    item by hand, to ten places round the circle: at each the band is where the same part of a lap puts a held band
    (the points and the table of the cells of the held knot), and nothing of the knot has moved."""

    @classmethod
    def setUpClass(cls):
        cls.out = run_scene(_TURN_SCENE, [
            {'name': 'turn_%.2f' % head, 'set': {'turn': head},
             'points': dict(_BAND_POINTS, hole=(120, 120), corner=(8, 8), left=(8, 120), right=(232, 120))}
            for head in BAND])

    def test_the_band_is_as_far_round_the_ribbon_as_the_item_is_turned(self):
        for head, lit in BAND.items():
            step = self.out['steps']['turn_%.2f' % head]
            self.assertEqual(step['state'], {'turned': 360 * head, 'animating': False}, head)
            expected = {name: AMBER['light'] if name in lit else PRIMARY['light'] for name in _BAND_POINTS}
            self.assertEqual({name: step['points'][name] for name in _BAND_POINTS}, expected, 'turned %.2f' % head)

    def test_nothing_is_drawn_beside_the_knot_however_the_item_is_turned(self):
        # the middle of the knot, a corner of its square and the middles of two of its sides: the ground, also
        # where a corner of the turned item sweeps past
        for head in BAND:
            points = self.out['steps']['turn_%.2f' % head]['points']
            self.assertEqual({name: points[name] for name in ('hole', 'corner', 'left', 'right')},
                             dict.fromkeys(('hole', 'corner', 'left', 'right'), BG), 'turned %.2f' % head)
        self.assertEqual(self.out['warnings'], [])


# ------------------------------------------------------------------------------------------- without the shader
_PLAIN_SCENE = r"""
ApplicationWindow {
    id: app
    width: 260
    height: 260
    visible: true
    color: '%BG%'
    property QtObject m3: M3Theme {}
    Material.theme: m3.dark ? Material.Dark : Material.Light

    M3BusyIndicator { id: knot; width: 240; height: 240; phase: 0.15 }
""" + _FIND + r"""
    function state() {
        return JSON.stringify({ animating: knot.animating, shader: shaderOf(knot), api: knot.GraphicsInfo.api })
    }
}
"""


class TestWithoutTheShader(unittest.TestCase):
    """Where the shader of the band cannot be used the place still shows the knot, standing, never an empty box:
    the three strands are pictures of their own, the shader only adds the band."""

    POINTS = dict(_APEXES, hole=(120, 120), corner=(5, 5))
    KNOT_ONLY = dict(dict.fromkeys('abc', PRIMARY['light']), hole=BG, corner=BG)

    def test_a_control_whose_baked_shader_is_missing_shows_the_knot(self):
        # the control and its pictures as the app has them, in a directory of their own, without the baked shader:
        # what a build that left the file out would run with
        with tempfile.TemporaryDirectory(prefix='electrum-unittest-busy-mark-') as tmp:
            controls = os.path.join(tmp, 'gui', 'qml', 'components_m3', 'controls')
            os.makedirs(controls)
            shutil.copy(CONTROL, controls)
            os.makedirs(os.path.join(tmp, 'gui', 'icons'))
            for name in TestKnotPipeline.NAMES:
                shutil.copy(os.path.join(ICONS, name), os.path.join(tmp, 'gui', 'icons'))
            out = run_scene(_PLAIN_SCENE, [{'name': 'look', 'activate': True, 'points': self.POINTS}],
                            imports=[controls])
        look = out['steps']['look']
        # 2: the effect says it has an error; the app goes on animating a head nothing draws
        self.assertEqual(look['state'], {'animating': True, 'shader': 2, 'api': 3})
        self.assertEqual(look['points'], self.KNOT_ONLY)
        # Qt says what is wrong, and names the file
        self.assertEqual(sorted({w.split('"')[0].split(' for ')[0].split(' from ')[0] for w in out['warnings']}),
                         ['Failed to find shader ', 'ShaderEffect: Failed to deserialize QShader',
                          'ShaderEffect: shader preparation failed'])
        self.assertEqual([w for w in out['warnings'] if 'M3BusyIndicatorBand.frag.qsb' not in w], [])

    def test_the_software_renderer_shows_the_knot_and_says_nothing(self):
        # the renderer every other scene of this suite is drawn by (the offscreen platform has no OpenGL): it draws
        # no shader at all, and must not complain of the one it is given. 1: the effect never got to compile
        # (and 1 in Qt's list of what draws a window is the software renderer)
        out = run_scene(_PLAIN_SCENE, [{'name': 'look', 'activate': True, 'points': self.POINTS}], opengl=False)
        look = out['steps']['look']
        self.assertEqual(look['state'], {'animating': True, 'shader': 1, 'api': 1})
        self.assertEqual(look['points'], self.KNOT_ONLY)
        self.assertEqual(out['warnings'], [])

    def test_with_the_shader_the_same_scene_shows_the_band(self):
        # the contrast: the same scene with the control as it is, held, has the band on the top of a
        scene = _PLAIN_SCENE.replace('phase: 0.15', 'phase: 0.15; paused: true')
        out = run_scene(scene, [{'name': 'look', 'points': self.POINTS}])
        self.assertEqual(out['steps']['look']['state'], {'animating': False, 'shader': 0, 'api': 3})
        self.assertEqual(out['steps']['look']['points'], dict(self.KNOT_ONLY, a=AMBER['light']))
        self.assertEqual(out['warnings'], [])


# The note with a spinner (controls/M3InfoText.qml) beside the same note with an icon.
_NOTE_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 200
    visible: true
    color: '%BG%'
    property QtObject m3: M3Theme {}
    Material.theme: m3.dark ? Material.Dark : Material.Light

    M3InfoText { id: spinner; width: 300; iconStyle: M3InfoText.IconStyle.Spinner; text: 'Waiting' }
    M3InfoText { id: icon; y: 100; width: 300; iconStyle: M3InfoText.IconStyle.Progress; text: 'Waiting' }

    function find(item, test) {
        if (test(item))
            return item
        for (var i = 0; i < item.children.length; i++) {
            var found = find(item.children[i], test)
            if (found)
                return found
        }
        return null
    }
    function box(item) {
        var p = item.mapToItem(null, 0, 0)
        return [p.x, p.y, item.width, item.height]
    }
    function state() {
        var knot = find(spinner, function(i) {
            return i.visible && i.drawing !== undefined && i.animating !== undefined })
        var glyph = find(icon, function(i) { return i.visible && i.iconName !== undefined && i.iconName !== '' })
        var texts = [find(spinner, function(i) { return i.text === 'Waiting' && i.role !== undefined }),
                     find(icon, function(i) { return i.text === 'Waiting' && i.role !== undefined })]
        return JSON.stringify({ knot: box(knot), glyph: box(glyph), drawing: knot.drawing, animating: knot.animating,
                                heights: [spinner.height, icon.height], textX: [box(texts[0])[0], box(texts[1])[0]] })
    }
}
"""


class TestNoteWithASpinner(unittest.TestCase):
    """The spinner of a note sits in the box of the note's icon: the knot takes the place and the size the icon of
    the same note has, and the note keeps its layout."""

    @classmethod
    def setUpClass(cls):
        cls.out = run_scene(_NOTE_SCENE, [{'name': 'look', 'activate': True}])
        cls.state = cls.out['steps']['look']['state']

    def test_the_knot_fills_the_box_of_the_icon(self):
        # the padding of a note is 16, the box of its icon 20
        self.assertEqual(self.state['knot'], [16, 16, 20, 20])
        self.assertEqual(self.state['glyph'], [16, 116, 20, 20])
        self.assertEqual((self.state['drawing'], self.state['animating']), ('small', True))

    def test_the_note_keeps_its_layout(self):
        self.assertEqual(self.state['heights'][0], self.state['heights'][1])
        self.assertEqual(self.state['textX'], [48, 48])        # 16 + 20 + the spacing of 12
        self.assertEqual(self.out['warnings'], [])


# The two pages of the trustedcoin plugin that wait, made as the wizard makes them, with a plugin that is busy.
_PLUGIN_PAGES_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: '%BG%'
    property QtObject m3: M3Theme {}
    Material.theme: m3.dark ? Material.Dark : Material.Light
    // what a page asks of the wizard it is in
    property var wizard: ({ wiz: { isLast: function(data) { return false } } })

    Terms { id: terms; width: 360; height: 400 }
    ShowConfirmOTP { id: otp; y: 400; width: 360; height: 400; wizard_data: ({ wallet_name: 'w' }) }

    function find(item, test, out) {
        if (test(item))
            out.push(item)
        for (var i = 0; i < item.children.length; i++)
            find(item.children[i], test, out)
        return out
    }
    function knots(page) {
        return find(page, function(i) { return i.drawing !== undefined && i.animating !== undefined }, [])
            .map(function(k) { return [k.width, k.height, k.drawing, k.running, k.animating] })
    }
    function state() { return JSON.stringify({ terms: knots(terms), otp: knots(otp) }) }
}
"""


class TestPagesOfThePlugin(unittest.TestCase):
    """The two Material 3 pages of the trustedcoin plugin that wait are made - not only read as text - with a
    plugin that is busy: each shows one knot in the box Qt's ring had there, running."""

    def test_the_two_pages_show_a_running_knot_in_the_box_of_the_ring(self):
        plugin_dir = os.path.join(ROOT, 'electrum', 'plugins', 'trustedcoin', 'qml_m3')
        out = run_scene(_PLUGIN_PAGES_SCENE, [{'name': 'look', 'activate': True}],
                        imports=[os.path.join(M3, 'controls'), plugin_dir])
        # the place of the page itself; the second page also has two notes (an error, a warning), and a note holds
        # a control of its own that waits only when the note is told to show a spinner
        knot, note = [60, 60, 'regular', True, True], [20, 20, 'small', False, False]
        self.assertEqual(out['steps']['look']['state'], {'terms': [knot], 'otp': [note, note, knot]})
        # the pages asked the plugin for what they wait for
        self.assertEqual(sorted(out['plugin_calls']), ['createKeystore', 'fetchTermsAndConditions'])
        # The QR picture of the second page asks the app for what makes QR codes; this scene has none of it, and
        # the picture says so. Nothing else speaks: not the pages, not the knot
        self.assertEqual([w for w in out['warnings'] if 'controls/M3QRImage.qml' not in w], [])


if __name__ == '__main__':
    unittest.main()
