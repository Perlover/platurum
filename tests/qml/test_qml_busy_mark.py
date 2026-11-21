"""The waiting indicator of the Material 3 GUI (BR-89): the knot of the mark where Qt's ring stood, drawn by the one
shared control controls/M3BusyIndicator.qml.

Three kinds of cells:

- linters (they read product sources as text, and say so): every place that waits shows the shared control and none
  shows Qt's ring; the box and the waiting condition each place gives it; the pictures of the strands and the block
  of geometry inside the control are what the pipeline writes;
- the pipeline (contrib/platurum/make_icons.py, called as a module): the centreline it computes for the travelling
  band starts at the right crossing and gives each strand its third, and a drawing it cannot follow is refused;
- scenes: the real control in a subprocess (offscreen platform, Material style, Roboto), held still at a phase the
  cell sets (scene cells have no clock to rely on). One unit of the brand's field is one pixel there, so a point of
  the brand's drawing is a pixel of the window: which strand is amber, where the turned knot lies, where the band is
  and that it is not drawn where the ribbon runs under another strand. Whether the animation runs is read from the
  animation itself, never timed.

The points the scenes look at are literals: read off the brand's two drawings of the knot (the middle of the ribbon
at the top of a lobe, the middle of a crossing) and, for places along the ribbon, measured by a calculation kept
outside this tree (the brand's formula of the centreline, written a second time). Colours are the literals of the
brief: the strands in the theme's primary, what is lit in the amber of the mark.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
M3_DIRS = (M3, os.path.join(ROOT, 'electrum', 'plugins', 'trustedcoin', 'qml_m3'),
           os.path.join(ROOT, 'electrum', 'plugins', 'psbt_nostr', 'qml_m3'))
ICONS = os.path.join(ROOT, 'electrum', 'gui', 'icons')
BRAND = os.path.join(ROOT, 'contrib', 'platurum', 'brand')
CONTROL = os.path.join(M3, 'controls', 'M3BusyIndicator.qml')
SVG_NS = '{http://www.w3.org/2000/svg}'

# the brief: the strands in the theme's primary, what is lit in the amber of the mark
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


# ------------------------------------------------------------------------------------------------------- the places
class TestPlaces(unittest.TestCase):
    """linter. Every place of the Material 3 GUI and of the Material 3 pages of the plugins that waits shows the
    shared control, with the box and the waiting condition it had for Qt's ring; the temporary strip on "About"
    shows the three animations."""

    C = 'electrum/gui/qml/components_m3/'
    T = 'electrum/plugins/trustedcoin/qml_m3/'
    # (file, what the place says to the control): the box and when it waits, as the place said them to Qt's ring
    # (read at 9b1d1577f); the place on the coloured status card also says one colour
    PLACES = [
        (C + 'ChannelOpenProgressDialog.qml', ['Layout.alignment: Qt.AlignHCenter', 'Layout.preferredWidth: 48',
                                               'Layout.preferredHeight: 48', 'running: visible',
                                               "visible: s.state == ''"]),
        (C + 'CloseChannelDialog.qml', ['Layout.preferredWidth: 32', 'Layout.preferredHeight: 32',
                                        'running: channeldetails.isClosing']),
        (C + 'InvoicePage.qml', ['Layout.preferredWidth: 24', 'Layout.preferredHeight: 24',
                                 'Layout.alignment: Qt.AlignTop', "visible: root._statusStyle === 'progress'",
                                 'running: visible', 'mono: true', 'color: statusCard.onColor']),
        (C + 'LoadingWalletDialog.qml', ['Layout.alignment: Qt.AlignHCenter', 'Layout.topMargin: m3.space8',
                                         'Layout.bottomMargin: m3.space8', 'running: Daemon.loading']),
        (C + 'OpenChannelDialog.qml', ['id: connectBusy', 'visible: channelopener.connecting', 'running: visible',
                                       'Layout.preferredWidth: 32', 'Layout.preferredHeight: 32']),
        (C + 'OpenChannelDialog.qml', ['anchors.centerIn: parent', 'running: parent.visible', 'width: 32',
                                       'height: 32']),
        (C + 'OpenChannelDialog.qml', ['visible: channelopener.searchBusy', 'running: visible',
                                       'Layout.alignment: Qt.AlignHCenter', 'Layout.preferredWidth: 32',
                                       'Layout.preferredHeight: 32']),
        (C + 'OtpDialog.qml', ['anchors.centerIn: parent', 'width: 40', 'height: 40', 'visible: _waiting',
                               'running: _waiting']),
        (C + 'SendPage.qml', ['Layout.preferredWidth: 24', 'Layout.preferredHeight: 24', 'running: root.busy']),
        (C + 'controls/M3InfoText.qml', ["visible: root._iconName === ''", 'running: visible',
                                         'anchors.fill: parent']),
        (C + 'controls/M3ProxyConfig.qml', ['id: spinner', 'Layout.preferredWidth: 40', 'Layout.preferredHeight: 40',
                                            'running: visible', 'visible: _probing']),
        (C + 'wizard/WCCreateSeed.qml', ['anchors.centerIn: parent', "visible: seedtext.text == ''",
                                         'running: visible']),
        (T + 'ShowConfirmOTP.qml', ['anchors.centerIn: parent', 'visible: plugin ? plugin.busy : false',
                                    'running: visible']),
        (T + 'Terms.qml', ['anchors.centerIn: parent', 'visible: plugin ? plugin.busy : false', 'running: visible']),
    ]
    # the temporary strip: one sample of each size, repeated for the three animations
    STRIP = [
        (C + 'AboutPage.qml', ['Layout.preferredWidth: 48', 'Layout.preferredHeight: 48',
                               'variant: sample.modelData.variant']),
        (C + 'AboutPage.qml', ['Layout.preferredWidth: 24', 'Layout.preferredHeight: 24',
                               'variant: sample.modelData.variant']),
    ]

    def test_every_place_that_waits_shows_the_shared_control(self):
        """linter"""
        found = []
        for path in _qml_files():
            if path != CONTROL:
                found += [(_rel(path), block) for block in _blocks(path)]
        self.assertEqual(sorted(found), sorted(self.PLACES + self.STRIP))
        print('places that wait: %d in %d files; the strip: %d' % (
            len(self.PLACES), len({f for f, _b in self.PLACES}), len(self.STRIP)))

    def test_no_place_shows_the_ring_of_qt(self):
        """linter"""
        # the type of Qt in code, under any spelling that is not the shared control (comments are not code)
        ring = re.compile(r'(?<![\w])BusyIndicator\b')
        hits = [(_rel(path), n) for path in _qml_files() for n, line in enumerate(_code_lines(path), 1)
                if ring.search(line)]
        self.assertEqual(hits, [])

    def test_the_strip_on_about_shows_the_three_animations_under_digits(self):
        """linter"""
        code = [line.strip() for line in _code_lines(os.path.join(M3, 'AboutPage.qml'))]
        self.assertEqual([line for line in code if line.startswith('model: [{ label:')],
                         ["model: [{ label: '1', variant: '1' }, { label: '2', variant: '2a' }, "
                          "{ label: '3', variant: '2b' }]"])
        # the labels are the digits themselves: no text for the catalogue
        strip = code[code.index("objectName: 'busyMarkStrip'"):code.index('M3ListGroup {')]
        self.assertEqual([line for line in strip if 'qsTr' in line], [])
        self.assertEqual([line for line in strip if line.startswith('text:')], ['text: sample.modelData.label'])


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

    def test_the_block_spells_each_line_whole_and_once(self):
        # the numbers of the two lines as the block spells them for the control: every point once, and the three
        # crossings where a strand begins at the start of each third (the master, then the thin drawing)
        block = '\n'.join(self.mod.knot_block())
        spelled = re.findall(r'line: \[(.*?)\]', block, re.S)
        self.assertEqual(len(spelled), 2)
        crossings = (((159.9, 105.1), (120.0, 174.2), (80.1, 105.1)), ((161.8, 104.4), (120.0, 176.7), (78.2, 104.4)))
        for text, expected in zip(spelled, crossings):
            numbers = [float(v) for v in text.split(',') if v.strip()]
            self.assertEqual(len(numbers), 2 * 120)
            for third, crossing in enumerate(expected):
                self.assertLessEqual(_off(numbers[80 * third:80 * third + 2], crossing), 0.15, (third, crossing))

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


# ------------------------------------------------------------------------------------------------------------ scenes
_SCENE_SCRIPT = r'''
import json, os, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSlot, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication, QColor, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtQuick import QQuickWindow

m3dir, scene, theme, steps = sys.argv[1], sys.argv[2], sys.argv[3], json.loads(sys.argv[4])


class Dummy(QObject):
    pass


class Config(QObject):
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return theme
    @pyqtProperty(int, constant=True)
    def m3TextScale(self): return 100


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False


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
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + scene)
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)


def settle(seconds=0.3):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


def look(step):
    """the state the scene tells, the colour of every point asked for (in dp), and every colour of every area asked
    for with the number of its pixels"""
    out = {'state': json.loads(w.state()), 'app': app.applicationState().name}
    if 'points' not in step and 'areas' not in step:
        return out
    img = w.grabWindow()
    k = w.devicePixelRatio()
    out['points'] = {name: QColor(img.pixel(int(x * k), int(y * k))).name()
                     for name, (x, y) in step.get('points', {}).items()}
    out['areas'] = {}
    for name, (x, y, width, height) in step.get('areas', {}).items():
        seen = {}
        for j in range(int(y * k), int((y + height) * k)):
            for i in range(int(x * k), int((x + width) * k)):
                colour = QColor(img.pixel(i, j)).name()
                seen[colour] = seen.get(colour, 0) + 1
        out['areas'][name] = seen
    return out


# before the window is shown to the application the application is not the active one
out = {'density': w.devicePixelRatio(), 'created': {'state': json.loads(w.state()), 'app': app.applicationState().name},
       'steps': {}}
for step in steps:
    for name, value in step.get('set', {}).items():
        w.setProperty(name, value)
    settle()
    out['steps'][step['name']] = look(step)
out['warnings'] = warnings
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''


def run_scene(scene, steps, theme='light', density='1'):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material', QT_SCALE_FACTOR=density)
    scene = scene.replace('%BG%', BG).replace('%INK%', INK)
    proc = subprocess.run([sys.executable, '-c', _SCENE_SCRIPT, M3, scene, theme, json.dumps(steps)],
                          capture_output=True, text=True, env=env, timeout=240)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    return out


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

    property string v: '2a'
    property real ph: 0
    property bool one: false
    property color ink: '%INK%'

    M3BusyIndicator {
        id: knot
        width: 240
        height: 240
        variant: app.v
        phase: app.ph
        paused: true
        mono: app.one
        color: app.ink
    }
    function state() {
        return JSON.stringify({ drawing: knot.drawing, animating: knot.animating, side: knot.side,
                                next: knot._untilNextPicture() })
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
    for name, phase in (('turn_0', 0), ('turn_quarter', 0.25), ('turn_third', 1 / 3)):
        steps.append({'name': name, 'set': {'v': '1', 'ph': phase, 'one': False},
                      'points': dict(_APEXES, quarter=(92, 44), below=(148, 212), inner=(120, 48), outer=(120, 24),
                                     above=(120, 12), hole=(120, 60))})
    for name, phase in (('lit_a', 0.2), ('lit_b', 0.2 + 1 / 3), ('lit_c', 0.2 + 2 / 3)):
        steps.append({'name': name, 'set': {'v': '2a', 'ph': phase, 'one': False}, 'points': _APEXES})
    # early in the third of strand a: it is fading in, c is fading out
    steps.append({'name': 'fading', 'set': {'v': '2a', 'ph': 0.02, 'one': False}})
    for head in BAND:
        steps.append({'name': 'band_%.2f' % head, 'set': {'v': '2b', 'ph': head, 'one': False},
                      'points': _BAND_POINTS})
    steps.append({'name': 'band_across', 'set': {'v': '2b', 'ph': 0.10, 'one': False},
                  'points': dict(_BAND_POINTS, after=AFTER_THE_CROSSING, before=BEFORE_THE_CROSSING,
                                 gap_after=GAP_AFTER, gap_before=GAP_BEFORE)})
    # the head a hair past the fifteenth point of the line (0.1167 of the ribbon, the point (118.3, 36) on the top
    # of a), and a hair before it: on the centreline 5 units behind the head, and 5 and 10 units ahead of it
    for name, hair in (('head_past_a_point', 0.001), ('head_before_a_point', -0.001)):
        steps.append({'name': name, 'set': {'v': '2b', 'ph': (14 + hair) / 120, 'one': False},
                      'points': {'behind': (123, 36), 'ahead_5': (113, 36), 'ahead_10': (108, 38)}})
    for name, variant, phase in (('one_turn', '1', 0), ('one_lit', '2a', 0.2), ('one_band', '2b', 0.15)):
        steps.append({'name': name, 'set': {'v': variant, 'ph': phase, 'one': True}, 'points': _APEXES})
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
        self.assertEqual(self.out['steps']['lit_a']['state'],
                         {'drawing': 'regular', 'animating': False, 'side': 240, 'next': 200})
        self.assertEqual(self.out['warnings'], [])

    def test_a_new_picture_is_asked_for_only_when_the_picture_changes(self):
        # ms until the next picture. A knot in motion: every frame of the control (33 ms). The strands in turn: a
        # round is 1500 ms, a third 500; at 0.2 of the round strand a has been fully lit for a while and nothing
        # changes until the third ends, 0.4 * 500 ms later; at 0.02 of the round a is still fading in
        wait = {step: self.out['steps'][step]['state']['next']
                for step in ('turn_quarter', 'band_0.25', 'fading', 'lit_a', 'lit_b', 'lit_c')}
        self.assertEqual(wait, {'turn_quarter': 33, 'band_0.25': 33, 'fading': 33,
                                'lit_a': 200, 'lit_b': 200, 'lit_c': 200})

    # --- '2a': the strands light in turn, the knot stands still
    def test_the_strands_light_amber_one_after_another(self):
        for step, lit in (('lit_a', 'a'), ('lit_b', 'b'), ('lit_c', 'c')):
            expected = {strand: self.amber if strand == lit else self.primary for strand in 'abc'}
            self.assertEqual(self.points(step), expected, step)

    # --- '1': the knot turns
    def test_the_knot_at_rest_is_coloured_as_the_mark(self):
        p = self.points('turn_0')
        self.assertEqual({s: p[s] for s in 'abc'}, {'a': self.primary, 'b': self.primary, 'c': self.amber})
        self.assertEqual(p['quarter'], self.primary)   # strand a lies there while the knot is upright

    def test_a_quarter_of_the_cycle_is_a_quarter_turn_clockwise(self):
        # the top of the amber lobe (36, 156), turned a quarter clockwise around the centre of symmetry
        # (120, 128.11), comes to (92.11, 44.11); nothing of the knot is left where it was: that place now shows
        # what was at (147.89, 212.11), below the knot
        p = self.points('turn_quarter')
        self.assertEqual(p['quarter'], self.amber)
        self.assertEqual(p['c'], BG)

    def test_a_third_of_the_cycle_lays_the_knot_onto_itself(self):
        # a third of a turn around the centre of symmetry puts the amber strand where strand a was, edge on edge:
        # 4 units inside the inner and the outer edge of the top lobe it is amber, 8 units outside them the ground
        p = self.points('turn_third')
        self.assertEqual({k: p[k] for k in ('a', 'inner', 'outer')}, dict.fromkeys(('a', 'inner', 'outer'), self.amber))
        self.assertEqual({k: p[k] for k in ('above', 'hole')}, {'above': BG, 'hole': BG})
        self.assertEqual({k: p[k] for k in 'bc'}, {'b': self.primary, 'c': self.primary})

    # --- '2b': a band travels along the ribbon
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
        # seen on the device: with the head next to a point of the line the end of the band came out round, a half
        # disc ahead of the cut. Ahead of the head the strand keeps its colour
        for step in ('head_past_a_point', 'head_before_a_point'):
            self.assertEqual(self.points(step), {'behind': self.amber, 'ahead_5': self.primary,
                                                 'ahead_10': self.primary}, step)

    # --- one colour
    # what is not lit is the ink at 0.38 over the ground: 224 + 0.38 * (186 - 224) and 224 + 0.38 * (26 - 224)
    DIMMED = (210, 149, 149)

    def test_one_colour_lights_by_brightness(self):
        p = self.points('one_lit')
        self.assertEqual(p['a'], INK)
        for strand in 'bc':
            self.assertLessEqual(_colour_off(p[strand], self.DIMMED), 2, strand)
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

    def test_one_colour_turning_is_the_whole_knot_in_that_colour(self):
        self.assertEqual(self.points('one_turn'), {'a': INK, 'b': INK, 'c': INK})


class TestKnotLight(_KnotScene, unittest.TestCase):
    theme = 'light'


class TestKnotDark(_KnotScene, unittest.TestCase):
    theme = 'dark'


# Boxes around the width where the drawing changes, on a dense screen (4 pixels to a dp), all showing strand a lit.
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
                                ringBox: [ring.width, ring.height], variant: bare.variant, running: bare.running })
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

    def test_the_default_is_the_strands_in_turn_and_waiting(self):
        self.assertEqual((self.state['variant'], self.state['running']), ('2a', True))
        self.assertEqual(self.out['warnings'], [])


# The animation: five indicators that differ in one thing each.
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
    function state() {
        var out = {}
        var all = { seen: seen, idle: idle, inside: inside, own: own, place: place, held: held }
        for (var name in all)
            out[name] = { animating: all[name].animating, moved: all[name].phase !== (name === 'held' ? 0.5 : 0) }
        return JSON.stringify(out)
    }
}
"""


class TestRunsOnlyWhileSeen(unittest.TestCase):
    """The animation runs only while the place waits, the control is visible and the app is the active one. Read
    from the animation itself (`animating`); `moved` tells whether the phase ever left the value it was made with."""

    BOX = {'seen': (0, 0, 48, 48), 'idle': (60, 0, 48, 48), 'place': (240, 0, 48, 48)}

    @classmethod
    def setUpClass(cls):
        cls.out = run_scene(_RUNS_SCENE, [
            {'name': 'active', 'areas': cls.BOX},
            {'name': 'stopped', 'set': {'wait': False, 'shown': False, 'itself': False}, 'areas': cls.BOX},
            {'name': 'again', 'set': {'wait': True, 'shown': True, 'itself': True}, 'areas': cls.BOX},
        ])

    def animating(self, step):
        state = self.out['created']['state'] if step == 'created' else self.out['steps'][step]['state']
        return {name: s['animating'] for name, s in state.items()}

    def test_nothing_runs_before_the_app_is_the_active_one(self):
        self.assertEqual(self.out['created']['app'], 'ApplicationInactive')   # produced: not active yet
        nothing = dict.fromkeys(('seen', 'idle', 'inside', 'own', 'place', 'held'), False)
        self.assertEqual(self.animating('created'), nothing)
        self.assertEqual({n: s['moved'] for n, s in self.out['created']['state'].items()},
                         dict.fromkeys(('seen', 'idle', 'inside', 'own', 'place', 'held'), False))

    def test_in_the_active_app_it_runs_where_the_place_waits_and_is_seen(self):
        self.assertEqual(self.out['steps']['active']['app'], 'ApplicationActive')
        self.assertEqual(self.animating('active'), {'seen': True, 'idle': False, 'inside': True, 'own': True,
                                                    'place': True, 'held': False})
        # the phase of the ones that run has left its start; the others never moved
        self.assertEqual({n: s['moved'] for n, s in self.out['steps']['active']['state'].items()},
                         {'seen': True, 'idle': False, 'inside': True, 'own': True, 'place': True, 'held': False})

    def test_it_stops_when_the_place_stops_waiting_or_the_control_is_hidden(self):
        self.assertEqual(self.animating('stopped'), {'seen': True, 'idle': False, 'inside': False, 'own': False,
                                                     'place': False, 'held': False})

    def test_it_runs_again_when_the_place_waits_again_and_the_control_is_shown(self):
        self.assertEqual(self.animating('again'), {'seen': True, 'idle': False, 'inside': True, 'own': True,
                                                   'place': True, 'held': False})

    def test_a_place_that_does_not_wait_shows_nothing_in_its_box(self):
        whole = 48 * 48
        self.assertEqual(self.out['steps']['active']['areas']['idle'], {BG: whole})
        self.assertEqual(self.out['steps']['stopped']['areas']['place'], {BG: whole})
        # and the same box shows the knot while the place waits: both colours of the default animation at rest
        # cannot be asked of a running one, so the knot's own colour is: the strands are the theme's primary
        self.assertIn(PRIMARY['light'], self.out['steps']['again']['areas']['place'])
        self.assertIn(PRIMARY['light'], self.out['steps']['active']['areas']['seen'])
        self.assertEqual(self.out['warnings'], [])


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
            return i.visible && i.variant !== undefined && i.animating !== undefined })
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
        cls.out = run_scene(_NOTE_SCENE, [{'name': 'look'}])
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


# "About" with the temporary strip.
_ABOUT_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 760
    visible: true
    color: '%BG%'
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    Material.theme: m3.dark ? Material.Dark : Material.Light

    AboutPage { id: about; anchors.fill: parent }

    function find(item, test, out) {
        if (test(item))
            out.push(item)
        for (var i = 0; i < item.children.length; i++)
            find(item.children[i], test, out)
        return out
    }
    function state() {
        var strip = find(about, function(i) { return i.objectName === 'busyMarkStrip' }, [])[0]
        var knots = find(strip, function(i) { return i.variant !== undefined && i.animating !== undefined }, [])
        var labels = find(strip, function(i) { return i.text !== undefined && i.role !== undefined }, [])
        var p = strip.mapToItem(null, 0, 0)
        return JSON.stringify({
            knots: knots.map(function(k) { return [k.variant, k.width, k.height, k.running, k.animating] }),
            labels: labels.map(function(l) { return l.text }),
            strip: [p.x >= 16, p.x + strip.width <= 360 - 16] })
    }
}
"""


class TestStripOnAbout(unittest.TestCase):
    """The owner compares the three animations on "About": side by side, running, under the digits 1, 2, 3."""

    def test_the_three_animations_run_side_by_side_under_digits(self):
        out = run_scene(_ABOUT_SCENE, [{'name': 'look'}])
        state = out['steps']['look']['state']
        self.assertEqual(state['knots'], [['1', 48, 48, True, True], ['1', 24, 24, True, True],
                                          ['2a', 48, 48, True, True], ['2a', 24, 24, True, True],
                                          ['2b', 48, 48, True, True], ['2b', 24, 24, True, True]])
        self.assertEqual(state['labels'], ['1', '2', '3'])
        self.assertEqual(state['strip'], [True, True])         # inside the margins of a phone 360 wide
        self.assertEqual(out['warnings'], [])


if __name__ == '__main__':
    unittest.main()
