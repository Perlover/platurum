"""Platurum, track text-size (BR-55): the text of the Material 3 GUI follows the phone's font size, times the "Text size"
setting (100 / 125 / 150 / 175 / 200 %, default 100 % = "As on the phone").

Behaviour (real objects; every expected value is a literal computed by hand from the brief and the Material 3 type
scale at 100 %, never read back from the code under test):
- TestTextScaleConfig: QEConfig.m3TextScale over a real SimpleConfig — 100 for a new config; the five steps read,
  written and saved to disk (a new SimpleConfig over the same directory, as the next start of the app); one change
  signal per change, none for the same value; a stored value that is not one of the five steps (hand-edited config:
  text, a fraction, a number off the steps, a boolean, a list) reads as 100 without an exception; a written value that
  is not a step is refused and the config keeps its value (brief, acceptance 2).
- TestSystemFontScale: QEAppController.systemFontScale, called on a stand-in object — 1.0 off Android; on Android the
  fontScale of the activity's Configuration (jnius replaced by a stand-in), 1.0 when it cannot be read or is not a
  positive finite number (brief, acceptance 1).
- TestThemeTextScale: the real components_m3/M3Theme.qml and the real M3Text in a subprocess (offscreen Qt): the sizes
  of the type scale times (phone font scale x setting), rounded to whole px; a Config stub without m3TextScale and no
  AppController (the stubs of the other test files) give the 100 % sizes; a stored value off the steps reads as 100 %;
  a change of the setting applies to a shown M3Text at once (brief, acceptance 1 and 2); the fixed heights that are
  now minimums (navigation bar, history row) at 100 % and x2 (acceptance 4); the pie chart repaints on a change.
- TestLayoutsAtTwice: real controls (M3HistoryDelegate, M3TopAppBar with a long title and actions, M3NavigationBar
  with 4 labels, M3Chip, M3SegmentedButton, M3Button, M3AddressDelegate, M3PasswordField in a dialog's content
  column) in a 360 dp window at an effective x2 — the setting 200 % with
  the phone at 1.0, and 100 % with the phone at 2.0 — and at 100 %: every text inside its control, no two texts of one
  control overlapping, the lines of a text not overlapping (line height not below the font height), a label too wide
  for its place shrunk or elided inside it, the history row's label and state keeping half the row while an amount is
  never cut, a button's label keeping its margin above and below (acceptance 3, 4).

Linters (they read product sources as text, not behaviour): TestTextScaleLinters — no Material 3 QML file sets a
numeric font.pixelSize, a numeric lineHeight other than the proportional 1.0, or a numeric minimumPixelSize
(StartupError.qml excepted: it runs without the Material 3 set); the theme re-reads the phone's font size when the app
becomes active (Application.state cannot be produced offscreen; the emulator run of the report is the behaviour
evidence); the "Text size" row of Settings right after "Theme", with the five steps bound to Config.m3TextScale.
"""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from electrum import SimpleConfig
from electrum.gui.qml import qeapp
from electrum.gui.qml.qeapp import QEAppController
from electrum.gui.qml.qeconfig import QEConfig

from .qt_util import QETestCase, QEventReceiver, qt_test

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')


class TestTextScaleConfig(QETestCase):
    """QEConfig.m3TextScale over a real SimpleConfig."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._base = tempfile.mkdtemp(prefix="electrum-unittest-base-")
        cls._path = os.path.join(cls._base, "electrum")
        cls._config = SimpleConfig({'electrum_path': cls._path})
        # QEConfig is a singleton: the one another test module may have made is put aside and given back afterwards
        cls._saved_instance = QEConfig.instance

    @classmethod
    def tearDownClass(cls) -> None:
        QEConfig.instance = cls._saved_instance
        shutil.rmtree(cls._base)
        super().tearDownClass()

    def tearDown(self):
        self.q = None
        QEConfig.instance = None
        super().tearDown()

    def _make_q(self) -> QEConfig:
        QEConfig.instance = None
        self.q = QEConfig(self._config)
        self._config.set_key('qml_m3_text_scale', None)
        return self.q

    @qt_test
    def test_a_new_config_reads_100(self):
        self._make_q()
        self.assertEqual(self.q.m3TextScale, 100)

    @qt_test
    def test_the_five_steps_are_written_read_and_saved(self):
        self._make_q()
        # (no subTest here: a subTest failure inside the Qt thread of qt_test hangs the run)
        for step in (125, 150, 175, 200, 100):
            self.q.m3TextScale = step
            self.assertEqual(self.q.m3TextScale, step, f'step {step}')
            again = SimpleConfig({'electrum_path': self._path})
            self.assertEqual(again.get('qml_m3_text_scale'), step, f'step {step} on disk')

    @qt_test
    def test_a_change_signals_once_the_same_value_not_at_all(self):
        self._make_q()
        self.q.m3TextScale = 150
        receiver = QEventReceiver(self.q.m3TextScaleChanged)
        self.q.m3TextScale = 200
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3TextScaleChanged)), 1)
        self.q.m3TextScale = 200
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3TextScaleChanged)), 1)

    @qt_test
    def test_a_stored_value_off_the_steps_reads_100(self):
        self._make_q()
        for stored in ('abc', '150', 150.5, 125.0, 120, 0, -100, 300, True, [150], {'a': 1}):
            self._config.set_key('qml_m3_text_scale', stored)
            self.assertEqual(self.q.m3TextScale, 100, f'stored {stored!r}')

    @qt_test
    def test_a_written_value_off_the_steps_is_refused(self):
        self._make_q()
        self.q.m3TextScale = 175
        receiver = QEventReceiver(self.q.m3TextScaleChanged)
        for value in (120, 0, 250):
            self.q.m3TextScale = value
            self.assertEqual(self._config.get('qml_m3_text_scale'), 175, f'written {value!r}')
            self.assertEqual(self.q.m3TextScale, 175, f'written {value!r}')
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3TextScaleChanged)), 0)


class TestSystemFontScale(unittest.TestCase):
    """QEAppController.systemFontScale on a stand-in object (the controller itself needs the whole app)."""

    @staticmethod
    def _activity(font_scale=None, error=None):
        def get_configuration():
            if error:
                raise error
            return SimpleNamespace(fontScale=font_scale)
        return SimpleNamespace(getResources=lambda: SimpleNamespace(getConfiguration=get_configuration))

    def _call(self, android, activity=None):
        me = SimpleNamespace(isAndroid=lambda: android, logger=mock.Mock())
        with mock.patch.object(qeapp, 'jpythonActivity', activity, create=True):
            return QEAppController.systemFontScale(me)

    def test_off_android_it_is_one(self):
        self.assertEqual(self._call(False, self._activity(1.3)), 1.0)

    def test_on_android_the_configuration_font_scale(self):
        for scale in (0.85, 1.0, 1.3, 2.0):
            with self.subTest(scale=scale):
                self.assertEqual(self._call(True, self._activity(scale)), scale)

    def test_unreadable_or_not_positive_is_one(self):
        self.assertEqual(self._call(True, self._activity(error=RuntimeError('jnius'))), 1.0)
        for bad in (0.0, -1.0, float('nan'), float('inf')):
            with self.subTest(bad=bad):
                self.assertEqual(self._call(True, self._activity(bad)), 1.0)


# ---------------------------------------------------------------------------------------------------------- QML part

_SCRIPT = r'''
import json, os, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

class Dummy(QObject):  # M3Theme imports org.electrum
    pass

class Config(QObject):  # the stub of the other test files when text_scale is None: no m3TextScale at all
    baseUnitChanged = pyqtSignal()
    thousandsSeparatorChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
    @pyqtProperty(str, constant=True)
    def m3Theme(self):
        return 'light'
    @pyqtProperty(str, constant=True)
    def baseUnit(self):
        return 'BTC'
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def formatSats(self, v, with_unit=True):
        return AMOUNT

class ScaledConfig(Config):
    m3TextScaleChanged = pyqtSignal()
    def __init__(self, scale):
        super().__init__()
        self._scale = scale
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self):
        return self._scale
    @m3TextScale.setter
    def m3TextScale(self, v):
        self._scale = v
        self.m3TextScaleChanged.emit()

class AppController(QObject):
    def __init__(self, scale):
        super().__init__()
        self._scale = scale
    @pyqtSlot(result=float)
    def systemFontScale(self):
        return self._scale
    @pyqtSlot(result=bool)
    def isAndroid(self):
        return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self):
        return False

class Fx(QObject):
    @pyqtProperty(bool, constant=True)
    def enabled(self):
        return False

class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._fx = Fx()
    @pyqtProperty(QObject, constant=True)
    def fx(self):
        return self._fx

class Row(QObject):  # the roles of one history row (the `model` of the delegate)
    def __init__(self, label):
        super().__init__()
        self._label = label
    @pyqtProperty(bool, constant=True)
    def lightning(self): return False
    @pyqtProperty(str, constant=True)
    def label(self): return self._label
    @pyqtProperty('QVariantMap', constant=True)
    def value(self): return {'satsInt': 150000}
    @pyqtProperty(str, constant=True)
    def date(self): return '2026-11-20 12:34'
    @pyqtProperty(int, constant=True)
    def timestamp(self): return 0
    @pyqtProperty(int, constant=True)
    def confirmations(self): return 10
    @pyqtProperty(str, constant=True)
    def section(self): return 'older'
    @pyqtProperty(bool, constant=True)
    def complete(self): return True
    @pyqtProperty(str, constant=True)
    def key(self): return 'ab' * 32
    # the roles of one address row (M3AddressDelegate)
    @pyqtProperty(bool, constant=True)
    def held(self): return False
    @pyqtProperty(int, constant=True)
    def numtx(self): return 1
    @pyqtProperty('QVariantMap', constant=True)
    def balance(self): return {'satsInt': 123456789}
    @pyqtProperty(str, constant=True)
    def type(self): return 'receive'
    @pyqtProperty(int, constant=True)
    def addridx(self): return 1
    @pyqtProperty(str, constant=True)
    def address(self): return 'bcrt1qw508d6qejxtdg4y5r3zarvary0c5xw7kygt080'

args = json.loads(sys.argv[2])
AMOUNT = args.get('amount') or '0.00150000'
app = QGuiApplication(sys.argv[:1])
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
m3dir = sys.argv[1]
engine = QQmlEngine()
config = Config() if args['setting'] is None else ScaledConfig(args['setting'])
ctx = engine.rootContext()
ctx.setContextProperty('Config', config)
if args['system'] is not None:
    appcontroller = AppController(args['system'])
    ctx.setContextProperty('AppController', appcontroller)
daemon = Daemon()
row = Row(args.get('label', 'Coffee with a friend'))
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('model', row)
ctx.setContextProperty('FixedFont', 'monospace')

def spin(ms):
    t0 = time.monotonic()
    while (time.monotonic() - t0) * 1000 < ms:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(sys.argv[3], encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)
spin(300)
out = json.loads(w.measure())
if args.get('change') is not None:
    paints = w.property('paints')
    config.m3TextScale = args['change']
    spin(300)
    out['after'] = json.loads(w.measure())
    out['paintsBefore'] = paints
    out['paintsAfter'] = w.property('paints')
print('JSON ' + json.dumps(out))
'''

# the scene: a 360 dp window with the controls; measure() returns, per control, the rectangles of its texts in the
# control's coordinates and the numbers the cells read
_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 1400
    visible: true
    property int statusBarHeight: 0
    property int paints: 0
    property QtObject m3: M3Theme {}

    Column {
        width: parent.width
        spacing: 8

        M3Text { id: body; role: 'bodyMedium'; text: 'Body' }

        M3HistoryDelegate { id: history; width: parent.width }

        M3TopAppBar {
            id: topBar
            width: parent.width
            title: 'Lightning payment details of a long title'
            actions: [
                M3IconButton { icon.source: '' },
                M3IconButton { icon.source: '' }
            ]
        }

        M3NavigationBar {
            id: navBar
            width: parent.width
            model: [{ icon: '', text: 'Wallet' }, { icon: '', text: 'History' },
                    { icon: '', text: 'Channels' }, { icon: '', text: 'Настройки' }]
        }

        M3Chip { id: chip; text: 'Testnet'; tone: 'tertiary' }

        M3SegmentedButton {
            id: segmented
            width: 328
            model: [{ text: 'Lightning', value: 'l' }, { text: 'On-chain', value: 'o' }, { text: 'Imported', value: 'i' }]
            currentValue: 'l'
        }

        M3Button { id: button; text: 'Open channel' }

        M3AddressDelegate { id: address; width: parent.width }

        // the content column of a dialog on a 360 dp screen: 360 - 2 * 24 (margins) - 2 * 24 (padding) = 264
        Item {
            width: 264
            height: passwordColumn.implicitHeight
            ColumnLayout {
                id: passwordColumn
                width: parent.width
                M3PasswordField { id: password; Layout.fillWidth: true; label: 'Password' }
            }
        }

        M3Piechart {
            id: pie
            width: 300
            height: 200
            slices: [{ v: 0.6, color: 'blue', text: 'On-chain' }, { v: 0.4, color: 'orange', text: 'Lightning' }]
            onPaint: app.paints++
        }
    }

    FontMetrics { id: fm }

    function texts(item, acc) {
        if (item.visible === false)
            return acc
        if (item.text !== undefined && item.font !== undefined && item.contentWidth !== undefined && item.text !== '')
            acc.push(item)
        var kids = item.children
        for (var i = 0; i < kids.length; i++)
            texts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            texts(item.contentItem, acc)
        return acc
    }
    function boxes(control) {
        var r = []
        var list = texts(control, [])
        for (var i = 0; i < list.length; i++) {
            var t = list[i]
            fm.font = t.font
            var p = t.mapToItem(control, 0, 0)
            // the painted text: contentWidth x contentHeight placed by the alignment inside the item
            var cw = Math.min(t.contentWidth, t.width)
            var ch = t.contentHeight
            var x = p.x + (t.horizontalAlignment === Text.AlignHCenter ? (t.width - cw) / 2
                           : t.horizontalAlignment === Text.AlignRight ? t.width - cw : 0)
            var y = p.y + (t.verticalAlignment === Text.AlignVCenter ? (t.height - ch) / 2
                           : t.verticalAlignment === Text.AlignBottom ? t.height - ch : 0)
            r.push({ text: t.text, x: x, y: y, w: cw, h: ch, itemW: t.width,
                     contentW: t.contentWidth, lineCount: t.lineCount,
                     lineHeight: t.lineHeightMode === Text.FixedHeight ? t.lineHeight : -1,
                     fontHeight: fm.height, pixelSize: t.font.pixelSize, truncated: t.truncated })
        }
        return r
    }
    function measure() {
        var s = m3.textStyle('bodyMedium')
        var l = m3.textStyle('bodyLarge')
        var h = m3.textStyle('headlineSmall')
        var lm = m3.textStyle('labelMedium')
        return JSON.stringify({
            textScale: m3.textScale,
            bodyMedium: [s.size, s.line, s.tracking], bodyLarge: [l.size, l.line, l.tracking],
            headlineSmall: [h.size, h.line], labelMedium: [lm.size, lm.line],
            bodyText: [body.font.pixelSize, body.lineHeight],
            navigationBarHeight: m3.navigationBarHeight, listItemTwoLineHeight: m3.listItemTwoLineHeight,
            legendPixelSize: pie.legendPixelSize,
            controls: {
                history: { w: history.width, h: history.height, boxes: boxes(history) },
                topBar: { w: topBar.width, h: topBar.height, barHeight: topBar.barHeight, top: topBar.topPadding,
                          boxes: boxes(topBar) },
                navBar: { w: navBar.width, h: navBar.height, boxes: boxes(navBar) },
                chip: { w: chip.width, h: chip.height, boxes: boxes(chip) },
                segmented: { w: segmented.width, h: segmented.height, segments: 3, boxes: boxes(segmented) },
                button: { w: button.width, h: button.height - button.topInset - button.bottomInset,
                          y0: button.topInset, boxes: boxes(button) },
                address: { w: address.width, h: address.height, boxes: boxes(address) }
            },
            avatar: { w: address.contentItem.children[0].width, h: address.contentItem.children[0].height },
            password: { w: password.width, fieldRight: password.mapToItem(password.parent, password.width, 0).x }
        })
    }
}
'''


def run_scene(setting, system, change=None, amount=None):
    """setting: Config.m3TextScale (None: a Config stub without it); system: AppController.systemFontScale (None: no
    AppController); change: a new setting applied after the first measure; amount: the formatted amount of the
    history row (Config.formatSats)."""
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(_SCENE)
        scene.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        proc = subprocess.run(
            [sys.executable, '-c', _SCRIPT, M3, json.dumps({'setting': setting, 'system': system, 'change': change, 'amount': amount}),
             scene.name],
            capture_output=True, text=True, env=env, timeout=180)
    finally:
        os.unlink(scene.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if proc.returncode != 0 or not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


_RUNS = {}


def scene(setting, system, change=None, amount=None):
    key = (setting, system, change, amount)
    if key not in _RUNS:
        _RUNS[key] = run_scene(setting, system, change, amount)
    return _RUNS[key]


class TestThemeTextScale(unittest.TestCase):

    def test_sizes_are_the_type_scale_times_phone_times_setting(self):
        # (setting, phone) -> bodyMedium [size, line, tracking], bodyLarge [size, line, tracking], headlineSmall;
        # 100 % sizes: bodyMedium 14/20/0.25, bodyLarge 16/24/0.5, headlineSmall 24/32 (Material 3 type scale)
        cases = {
            (100, 1.0): ([14, 20, 0.25], [16, 24, 0.5], [24, 32]),
            (200, 1.0): ([28, 40, 0.5], [32, 48, 1.0], [48, 64]),
            (150, 1.0): ([21, 30, 0.375], [24, 36, 0.75], [36, 48]),
            (100, 1.3): ([18, 26, 0.325], [21, 31, 0.65], [31, 42]),     # 14*1.3=18.2, 16*1.3=20.8, 24*1.3=31.2
            (150, 1.3): ([27, 39, 0.4875], [31, 47, 0.975], [47, 62]),   # x1.95: 27.3, 31.2/46.8, 46.8/62.4
            (100, 2.0): ([28, 40, 0.5], [32, 48, 1.0], [48, 64]),
            (200, 2.0): ([56, 80, 1.0], [64, 96, 2.0], [96, 128]),
        }
        for (setting, phone), (body_m, body_l, headline) in cases.items():
            with self.subTest(setting=setting, phone=phone):
                out = scene(setting, phone)
                self.assertEqual([out['bodyMedium'][0], out['bodyMedium'][1]], body_m[:2])
                self.assertAlmostEqual(out['bodyMedium'][2], body_m[2], places=6)
                self.assertEqual([out['bodyLarge'][0], out['bodyLarge'][1]], body_l[:2])
                self.assertAlmostEqual(out['bodyLarge'][2], body_l[2], places=6)
                self.assertEqual(out['headlineSmall'], headline)
                # a shown M3Text takes them
                self.assertEqual(out['bodyText'], body_m[:2])

    def test_stubs_without_the_setting_or_the_controller_give_100(self):
        # the Config stubs of the other test files have no m3TextScale; most scenes have no AppController
        for setting, phone in ((None, None), (None, 1.0), (200, None)):
            with self.subTest(setting=setting, phone=phone):
                out = scene(setting, phone)
                expected = [28, 40] if setting == 200 else [14, 20]
                self.assertEqual(out['bodyText'], expected)

    def test_a_setting_off_the_steps_reads_100(self):
        for setting in (120, 0, 300, -100):
            with self.subTest(setting=setting):
                self.assertEqual(scene(setting, 1.0)['bodyText'], [14, 20])

    def test_a_change_applies_at_once_and_the_pie_chart_repaints(self):
        out = scene(100, 1.0, change=200)
        self.assertEqual(out['bodyText'], [14, 20])
        self.assertEqual(out['after']['bodyText'], [28, 40])
        self.assertEqual(out['legendPixelSize'], 12)
        self.assertEqual(out['after']['legendPixelSize'], 24)
        self.assertGreaterEqual(out['paintsBefore'], 1)
        self.assertGreater(out['paintsAfter'], out['paintsBefore'])

    def test_the_fixed_heights_are_minimums_that_grow_with_text(self):
        # navigation bar: 12 + 32 + 4 + labelMedium line + 16; history row: max(72, bodyLarge + bodyMedium lines + 16)
        expected = {(100, 1.0): (80, 72), (200, 1.0): (96, 104), (100, 2.0): (96, 104), (200, 2.0): (128, 192)}
        for (setting, phone), (nav, row) in expected.items():
            with self.subTest(setting=setting, phone=phone):
                out = scene(setting, phone)
                self.assertEqual(out['navigationBarHeight'], nav)
                self.assertEqual(out['listItemTwoLineHeight'], row)
                self.assertEqual(out['controls']['navBar']['h'], nav)
                self.assertEqual(out['controls']['history']['h'], row)


def _overlap(a, b):
    return a['x'] < b['x'] + b['w'] - 0.5 and b['x'] < a['x'] + a['w'] - 0.5 \
        and a['y'] < b['y'] + b['h'] - 0.5 and b['y'] < a['y'] + a['h'] - 0.5


class TestLayoutsAtTwice(unittest.TestCase):
    """360 dp, effective x2 both ways, and 100 % (the same geometry rules hold at every scale)."""

    CASES = ((200, 1.0), (100, 2.0), (100, 1.0))

    def _each(self):
        for setting, phone in self.CASES:
            out = scene(setting, phone)
            for name, control in out['controls'].items():
                yield (setting, phone, name), control

    def test_every_text_is_inside_its_control(self):
        seen = 0
        for where, c in self._each():
            self.assertTrue(c['boxes'], f'{where}: no text measured')
            for b in c['boxes']:
                with self.subTest(where=where, text=b['text']):
                    seen += 1
                    self.assertGreaterEqual(b['x'], -0.5)
                    self.assertLessEqual(b['x'] + b['w'], c['w'] + 0.5)
                    top = c.get('y0', 0)
                    self.assertGreaterEqual(b['y'], top - 0.5)
                    self.assertLessEqual(b['y'] + b['h'], top + c['h'] + 0.5)
        # 6 controls x 3 scales; the history row has 4 texts, the top bar 1, the navigation bar 4, the segmented 3 + ✓
        self.assertGreaterEqual(seen, 6 * 3)

    def test_no_two_texts_of_a_control_overlap(self):
        for where, c in self._each():
            boxes = c['boxes']
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    with self.subTest(where=where, a=boxes[i]['text'], b=boxes[j]['text']):
                        self.assertFalse(_overlap(boxes[i], boxes[j]), (boxes[i], boxes[j]))

    def test_lines_of_a_text_do_not_overlap(self):
        # a fixed line height below the font height draws a line over the next (the compact two-line title);
        # the state is produced: the scene's top bar title takes two lines at every scale, so 3 texts are checked
        checked = []
        for where, c in self._each():
            for b in c['boxes']:
                if b['lineHeight'] > 0 and b['lineCount'] > 1:
                    checked.append(where)
                    with self.subTest(where=where, text=b['text']):
                        self.assertGreaterEqual(b['lineHeight'], b['fontHeight'] - 0.5)
        self.assertEqual(checked, [(200, 1.0, 'topBar'), (100, 2.0, 'topBar'), (100, 1.0, 'topBar')])

    def test_the_compact_title_takes_two_lines_and_the_bar_grows(self):
        # 360 dp, two actions: the long title is compact (titleMedium) in two lines of 20 px x scale;
        # bar = max(64, 2 lines + 16): 100 % -> 64, x2 -> 2*40+16 = 96
        for (setting, phone), bar, line in (((100, 1.0), 64, 20), ((200, 1.0), 96, 40), ((100, 2.0), 96, 40)):
            with self.subTest(setting=setting, phone=phone):
                c = scene(setting, phone)['controls']['topBar']
                title = c['boxes'][0]
                self.assertEqual(title['lineCount'], 2)
                self.assertEqual(title['lineHeight'], line)
                self.assertEqual(c['barHeight'], bar)

    def test_navigation_labels_fit_their_item(self):
        for setting, phone in self.CASES:
            c = scene(setting, phone)['controls']['navBar']
            item = c['w'] / 4
            labels = [b for b in c['boxes'] if b['text'] in ('Wallet', 'History', 'Channels', 'Настройки')]
            self.assertEqual(len(labels), 4)
            for b in labels:
                with self.subTest(setting=setting, phone=phone, text=b['text']):
                    self.assertLessEqual(b['w'], item - 8 + 0.5)
                    # 4 labels on 360 dp fit by shrinking (down to the 100 % size), none is elided
                    self.assertFalse(b['truncated'])
            # one size for the 4 labels: at x2 the scaled 24 px does not fit «Channels» / «Настройки» in bold, so all
            # go down together, not below the 100 % size 12; at 100 % all are 12
            sizes = set(b['pixelSize'] for b in labels)
            self.assertEqual(len(sizes), 1, (setting, phone, sizes))
            size = sizes.pop()
            if (setting, phone) == (100, 1.0):
                self.assertEqual(size, 12)
            else:
                self.assertLess(size, 24)
                self.assertGreaterEqual(size, 12)

    def test_segment_labels_are_elided_inside_their_segment(self):
        for setting, phone in self.CASES:
            c = scene(setting, phone)['controls']['segmented']
            seg = (c['w'] - 2) / 3
            for b in c['boxes']:
                with self.subTest(setting=setting, phone=phone, text=b['text']):
                    k = int((b['x'] - 1) // seg)
                    self.assertGreaterEqual(b['x'], 1 + k * seg + 8 - 0.5)
                    self.assertLessEqual(b['x'] + b['w'], 1 + (k + 1) * seg - 8 + 0.5)
        # one size for the three labels (and the ✓): at x2 the scaled 28 px does not fit a segment, so all go down
        # together, not below the 100 % size 14; none of these three is elided; at 100 % all are 14
        for (setting, phone), below_full in (((200, 1.0), True), ((100, 2.0), True), ((100, 1.0), False)):
            with self.subTest(setting=setting, phone=phone, common=True):
                boxes = scene(setting, phone)['controls']['segmented']['boxes']
                self.assertEqual([b['text'] for b in boxes], ['✓', 'Lightning', 'On-chain', 'Imported'])
                sizes = set(b['pixelSize'] for b in boxes)
                self.assertEqual(len(sizes), 1)
                size = sizes.pop()
                if below_full:
                    self.assertLess(size, 28)
                    self.assertGreaterEqual(size, 14)
                else:
                    self.assertEqual(size, 14)
                self.assertEqual([b['truncated'] for b in boxes], [False] * 4)

    def test_the_history_label_keeps_half_the_row(self):
        # 360 dp: the row's text width is 360 - 16 - 12 = 332; beside the avatar 40 and the two gaps of 16 the
        # amounts may take (332 - 72) / 2 = 130 px, so the label and the state keep 130 px at x2. The amount shrinks
        # to fit (never below its 100 % size 16) and is never elided or cut
        for setting, phone in ((200, 1.0), (100, 2.0)):
            with self.subTest(setting=setting, phone=phone):
                boxes = scene(setting, phone)['controls']['history']['boxes']
                label, state, amount = boxes[0], boxes[1], boxes[2]
                self.assertEqual(label['text'], 'Coffee with a friend')
                self.assertEqual(state['text'], 'On-chain \u00B7 2026-11-20 12:34')
                self.assertEqual(amount['text'], '+0.00150000')
                self.assertEqual(label['itemW'], 130)
                self.assertEqual(state['itemW'], 130)
                self.assertEqual(amount['itemW'], 130)
                self.assertFalse(amount['truncated'])
                self.assertLessEqual(amount['contentW'], amount['itemW'] + 0.5)

    def test_a_long_amount_is_never_cut(self):
        # an amount wider than 130 px even at its 100 % size keeps that width (at least), not elided
        for setting, phone in ((200, 1.0), (100, 1.0)):
            with self.subTest(setting=setting, phone=phone):
                out = scene(setting, phone, amount='1 234.56789012')
                c = out['controls']['history']
                amount = [b for b in c['boxes'] if b['text'] == '+1 234.56789012'][0]
                self.assertFalse(amount['truncated'])
                self.assertGreater(amount['itemW'], 130)
                self.assertLessEqual(amount['contentW'], amount['itemW'] + 0.5)
                self.assertLessEqual(amount['x'] + amount['w'], c['w'] + 0.5)

    def test_heights_at_100_are_unchanged(self):
        # at 100 % and the phone at 1.0 the app looks as before: chip 32, segmented 40, button 40 (+ insets 4/4),
        # history row 72, navigation bar 80, top bar 64
        c = scene(100, 1.0)['controls']
        self.assertEqual(c['chip']['h'], 32)
        self.assertEqual(c['segmented']['h'], 40)
        self.assertEqual(c['button']['h'], 40)
        self.assertEqual(c['history']['h'], 72)
        self.assertEqual(c['navBar']['h'], 80)
        self.assertEqual(c['topBar']['barHeight'], 64)

    def test_the_button_label_keeps_its_margins(self):
        # the label of a button keeps at least 8 above and below inside the container at every scale (at x2 a 28 px
        # label in the fixed 40 of before kept about 3)
        for setting, phone in self.CASES + ((200, 2.0),):
            with self.subTest(setting=setting, phone=phone):
                c = scene(setting, phone)['controls']['button']
                label = c['boxes'][0]
                self.assertEqual(label['text'], 'Open channel')
                self.assertGreaterEqual(label['y'] - c['y0'], 8 - 0.5)
                self.assertGreaterEqual(c['y0'] + c['h'] - (label['y'] + label['h']), 8 - 0.5)

    def test_the_address_row_keeps_its_texts_apart(self):
        # the index stays inside its avatar (40 at 100 %, 4 on each side of the index); with a text size above 100 %
        # the balance and the count go below the label when they would take more than half the row (and the count
        # below the balance when the two do not fit one line), so the label keeps the whole width of its line and no
        # text is drawn over another or out of the row (the generic cells above check that)
        for setting, phone in self.CASES + ((200, 2.0),):
            with self.subTest(setting=setting, phone=phone):
                out = scene(setting, phone)
                boxes = out['controls']['address']['boxes']
                index = [b for b in boxes if b['text'] == '#01'][0]
                self.assertLessEqual(index['w'] + 8, out['avatar']['w'] + 0.5)
                self.assertEqual(out['avatar']['w'], out['avatar']['h'])
                label = [b for b in boxes if b['text'] == 'Coffee with a friend'][0]
                amount = [b for b in boxes if b['text'] == '0.00150000 BTC'][0]
                if (setting, phone) == (100, 1.0):
                    self.assertEqual(out['avatar']['w'], 40)
                    # on the label's line, to its right (as before this track)
                    self.assertLess(amount['y'], label['y'] + label['h'])
                    self.assertGreaterEqual(amount['x'], label['x'] + label['w'] - 0.5)
                else:
                    self.assertGreaterEqual(amount['y'], label['y'] + label['h'] - 0.5)  # below the label

    def test_the_password_field_fits_a_dialog(self):
        # the dialog content of a 360 dp screen is 264 wide; the field's minimum (16 characters) is taken at the 100 %
        # size, so the field never gets wider than that column
        for setting, phone in self.CASES + ((200, 2.0),):
            with self.subTest(setting=setting, phone=phone):
                p = scene(setting, phone)['password']
                self.assertEqual(p['w'], 264)
                self.assertLessEqual(p['fieldRight'], 264 + 0.5)

    def test_chip_and_segmented_grow_at_twice(self):
        # chip: labelLarge line 40 + 12; segmented: 40 + 20
        for setting, phone in ((200, 1.0), (100, 2.0)):
            with self.subTest(setting=setting, phone=phone):
                c = scene(setting, phone)['controls']
                self.assertEqual(c['chip']['h'], 52)
                self.assertEqual(c['segmented']['h'], 60)


class TestTextScaleLinters(unittest.TestCase):
    """linter: these cells read product QML as text; they are not behaviour coverage."""

    @staticmethod
    def _qml_files():
        roots = [M3] + [os.path.join(ROOT, 'electrum', 'plugins', p, 'qml_m3')
                        for p in sorted(os.listdir(os.path.join(ROOT, 'electrum', 'plugins')))]
        for root in roots:
            if not os.path.isdir(root):
                continue
            for d, _, files in os.walk(root):
                for f in sorted(files):
                    if f.endswith('.qml'):
                        yield os.path.join(d, f)

    def test_no_numeric_text_size_outside_the_theme(self):
        """linter"""
        numeric = re.compile(r'\b(font\.pixelSize|pixelSize|minimumPixelSize|lineHeight)\s*:\s*-?[0-9.]+\s*($|//|;)')
        found, files = [], 0
        for path in self._qml_files():
            rel = os.path.relpath(path, ROOT)
            if rel.endswith('components_m3/StartupError.qml'):
                continue
            files += 1
            with open(path, encoding='utf-8') as f:
                for n, line in enumerate(f, 1):
                    m = numeric.search(line)
                    if m and not (m.group(1) == 'lineHeight' and re.search(r':\s*1\.0\b', line)):
                        found.append(f'{rel}:{n}: {line.strip()}')
        print(f'\n{files} QML files read')
        self.assertGreater(files, 0)
        self.assertEqual(found, [])

    def test_the_theme_rereads_the_phone_font_size_when_the_app_becomes_active(self):
        """linter"""
        with open(os.path.join(M3, 'M3Theme.qml'), encoding='utf-8') as f:
            src = f.read()
        block = src[src.index('property Connections _appStateWatch'):]
        block = block[:block.index('\n    }\n') + 6]
        self.assertIn('Application.state === Qt.ApplicationActive', block)
        self.assertIn('theme.systemFontScale = theme._readSystemFontScale()', block)

    def test_the_settings_row_after_theme(self):
        """linter"""
        with open(os.path.join(M3, 'SettingsTab.qml'), encoding='utf-8') as f:
            src = f.read()
        theme = src.index("headline: qsTr('Theme')")
        size = src.index("headline: qsTr('Text size')")
        language = src.index("headline: qsTranslate('Preferences', 'Language')")
        self.assertLess(theme, size)
        self.assertLess(size, language)
        row = src[size:language]
        self.assertIn("{ text: qsTr('As on the phone'), value: 100 }", row)
        for step in (125, 150, 175, 200):
            self.assertIn("{ text: qsTr('%1 %').arg(" + str(step) + "), value: " + str(step) + " }", row)
        self.assertIn('currentValue: Config.m3TextScale', row)
        self.assertIn('onSelected: (value) => { Config.m3TextScale = value }', row)


if __name__ == '__main__':
    unittest.main()
