"""Platurum, track text-size (BR-55): the text of the Material 3 GUI follows the phone's font size, times the "Text size"
setting (100 / 125 / 150 %, default 100 % = "As on the phone"; BR-74 dropped the steps 175 and 200 of v12: a stored 175
or 200 reads as 150 and is kept as stored until the user picks a step).

Behaviour (real objects; every expected value is a literal computed by hand from the brief and the Material 3 type
scale at 100 %, never read back from the code under test):
- TestTextScaleConfig: QEConfig.m3TextScale over a real SimpleConfig — 100 for a new config; the three steps read,
  written and saved to disk (a new SimpleConfig over the same directory, as the next start of the app); one change
  signal per change, none for the same value; a stored value that is not one of the three steps (hand-edited config:
  text, a fraction, a number off the steps, a boolean, a list) reads as 100 without an exception; a written value that
  is not a step (175 and 200 included) is refused and the config keeps its value (brief, acceptance 2; BR-74).
- TestDroppedSteps (BR-74): a stored 175 or 200 (v12) reads as 150 and stays stored as it was; picking a step then
  writes it: 150 (no change signal: the value read stays 150), 125 or 100 (one change signal); a value next to the
  dropped steps, or a dropped step as a float or a text, still reads as 100; a pick over a hand-edited value that is
  not the int step (the same step as a float, a text, a list) writes the int step without an exception (review C-1, C-3).
- TestTextSizeSelectRow (review C-3): the real M3SelectRow and M3OptionsDialog over the real QEConfig with a stored
  200 — the row shows "150 %", the dialog has "150 %" checked, opening it writes nothing.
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

The scenes run as the app does on a phone: the Material style (electrum/gui/qml/__init__.py sets it), the application
font Roboto (Qt's default font on Android), the fixed font PT Mono, the labels of the app (fix round 1, review B-2).
- TestFixRound1Layouts (fix round 1): the index avatar of an address keeps 40 at 100 % for any index; a phone font size
  below 1.0 keeps the heights of 100 %; the navigation labels fit at x2.6 and x4; a segment label too long even at its
  100 % size ends with "…" inside its own segment; an AppController without the slot reads the phone as 1.0.
- TestDialogHeaderAndSeedKeyboard (fix round 1): the header of a full-screen dialog holds its title; the text of a key
  of the seed keyboard stays in its key; its strip of suggestions holds the chips.
- TestFeePicker (fix round 1): the rows of the fee picker keep their texts apart and inside a 360 dp card.
- TestPhoneFontReread (fix round 1, reviewer B's cells): the theme re-reads the phone's font size when the app becomes
  active (produced offscreen: the platform moves the app from Inactive to Active when the window is shown); a change
  of the real QEConfig.m3TextScale reaches a shown text; a stored 175 or 200 of v12 is shown at 150 % times the phone's
  font size, and a pick over it applies at once (BR-74).

Linters (they read product sources as text, not behaviour): TestTextScaleLinters — no Material 3 QML file sets a
numeric font.pixelSize, a numeric lineHeight other than the proportional 1.0, or a numeric minimumPixelSize
(StartupError.qml excepted: it runs without the Material 3 set); the theme re-reads the phone's font size when the app
becomes active (its behaviour: TestPhoneFontReread); the "Text size" row of Settings right after "Theme", with the three steps (no 175, no 200) bound to
Config.m3TextScale.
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
    def test_the_three_steps_are_written_read_and_saved(self):
        self._make_q()
        # (no subTest here: a subTest failure inside the Qt thread of qt_test hangs the run)
        for step in (125, 150, 100):
            self.q.m3TextScale = step
            self.assertEqual(self.q.m3TextScale, step, f'step {step}')
            again = SimpleConfig({'electrum_path': self._path})
            self.assertEqual(again.get('qml_m3_text_scale'), step, f'step {step} on disk')

    @qt_test
    def test_a_change_signals_once_the_same_value_not_at_all(self):
        self._make_q()
        self.q.m3TextScale = 125
        receiver = QEventReceiver(self.q.m3TextScaleChanged)
        self.q.m3TextScale = 150
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3TextScaleChanged)), 1)
        self.q.m3TextScale = 150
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
        self.q.m3TextScale = 150
        receiver = QEventReceiver(self.q.m3TextScaleChanged)
        for value in (120, 0, 250, 175, 200):
            self.q.m3TextScale = value
            self.assertEqual(self._config.get('qml_m3_text_scale'), 150, f'written {value!r}')
            self.assertEqual(self.q.m3TextScale, 150, f'written {value!r}')
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3TextScaleChanged)), 0)


class TestTextScaleSetter(QETestCase):
    """Fix round 1 (review B-8): the setter of QEConfig.m3TextScale over a real SimpleConfig — the first choice of
    100 (the key not set yet) is stored without a change signal; a float or a boolean from Python is refused, no
    exception, the config unchanged."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._base = tempfile.mkdtemp(prefix="electrum-unittest-base-")
        cls._path = os.path.join(cls._base, "electrum")
        cls._config = SimpleConfig({'electrum_path': cls._path})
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

    @qt_test
    def test_the_first_choice_of_100_is_stored_without_a_signal(self):
        QEConfig.instance = None
        self.q = QEConfig(self._config)
        self._config.set_key('qml_m3_text_scale', None)
        receiver = QEventReceiver(self.q.m3TextScaleChanged)
        self.q.m3TextScale = 100
        self.assertEqual(SimpleConfig({'electrum_path': self._path}).get('qml_m3_text_scale'), 100)
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3TextScaleChanged)), 0)

    @qt_test
    def test_a_float_or_a_boolean_is_refused(self):
        QEConfig.instance = None
        self.q = QEConfig(self._config)
        self._config.set_key('qml_m3_text_scale', 150)
        receiver = QEventReceiver(self.q.m3TextScaleChanged)
        for value in (125.0, True):
            self.q.m3TextScale = value
            self.assertEqual(self._config.get('qml_m3_text_scale'), 150, f'written {value!r}')
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3TextScaleChanged)), 0)


class TestDroppedSteps(QETestCase):
    """BR-74: the steps 175 and 200 of v12 are dropped; such a stored value reads as 150 and is not rewritten until the
    user picks a step (QEConfig over a real SimpleConfig; the disk read back by a new SimpleConfig, as the next start).
    Fix round 1 (review C-1, C-3): a pick over a hand-edited value that is not the int step (the same step as a float,
    a text, a list) writes the int step, without an exception."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._base = tempfile.mkdtemp(prefix="electrum-unittest-base-")
        cls._path = os.path.join(cls._base, "electrum")
        cls._config = SimpleConfig({'electrum_path': cls._path})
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

    def _q_over_stored(self, stored) -> QEConfig:
        self._config.set_key('qml_m3_text_scale', stored, save=True)
        QEConfig.instance = None
        self.q = QEConfig(self._config)
        return self.q

    def _on_disk(self):
        return SimpleConfig({'electrum_path': self._path}).get('qml_m3_text_scale')

    @qt_test
    def test_a_stored_175_or_200_reads_as_150_and_stays_stored(self):
        for stored in (175, 200):
            self._q_over_stored(stored)
            self.assertEqual(self.q.m3TextScale, 150, f'stored {stored}')
            self.assertEqual(self.q.m3TextScale, 150, f'stored {stored}, read again')
            self.assertEqual(self._config.get('qml_m3_text_scale'), stored, f'stored {stored}, in memory')
            self.assertEqual(self._on_disk(), stored, f'stored {stored}, on disk')

    @qt_test
    def test_picking_150_over_a_stored_200_writes_150_without_a_signal(self):
        self._q_over_stored(200)
        receiver = QEventReceiver(self.q.m3TextScaleChanged)
        self.q.m3TextScale = 150
        self.assertEqual(self._on_disk(), 150)
        self.assertEqual(self.q.m3TextScale, 150)
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3TextScaleChanged)), 0)

    @qt_test
    def test_picking_125_or_100_over_a_stored_175_or_200_writes_it_with_one_signal(self):
        for stored, picked in ((200, 125), (175, 100)):
            self._q_over_stored(stored)
            receiver = QEventReceiver(self.q.m3TextScaleChanged)
            self.q.m3TextScale = picked
            self.assertEqual(self._on_disk(), picked, f'{stored} -> {picked}')
            self.assertEqual(self.q.m3TextScale, picked, f'{stored} -> {picked}')
            self.assertEqual(len(receiver.receivedForSignal(self.q.m3TextScaleChanged)), 1, f'{stored} -> {picked}')

    @qt_test
    def test_other_values_off_the_steps_still_read_100(self):
        for stored in (174, 176, 199, 201, 250, 175.0, 200.0, '200', '175'):
            self._q_over_stored(stored)
            self.assertEqual(self.q.m3TextScale, 100, f'stored {stored!r}')

    @qt_test
    def test_picking_a_step_over_the_same_step_stored_as_a_float_writes_the_int(self):
        # review C-3: a stored 150.0 equals 150 in Python but is not the step (it reads as 100); the pick is written as
        # the int, read back as the step, and the change of the value read is signalled once
        for stored, picked, on_disk in ((150.0, 150, '150'), (125.0, 125, '125')):
            self._q_over_stored(stored)
            receiver = QEventReceiver(self.q.m3TextScaleChanged)
            self.q.m3TextScale = picked
            self.assertEqual(repr(self._on_disk()), on_disk, f'{stored!r} -> {picked}')   # repr: 150.0 == 150
            self.assertEqual(self.q.m3TextScale, picked, f'{stored!r} -> {picked}')
            self.assertEqual(len(receiver.receivedForSignal(self.q.m3TextScaleChanged)), 1, f'{stored!r} -> {picked}')

    @qt_test
    def test_a_pick_over_a_stored_text_or_list_replaces_it(self):
        # review C-1: a hand-edited text or list reads as 100; a pick replaces it with the int step, no exception (the
        # ConfigVar's getter, whose int() raises on such a value, must not run on the write); a signal only when the
        # value read changes (100 -> 100: none)
        for stored, picked, on_disk, signals in (('abc', 100, '100', 0), ('abc', 125, '125', 1), ([150], 150, '150', 1)):
            self._q_over_stored(stored)
            receiver = QEventReceiver(self.q.m3TextScaleChanged)
            self.q.m3TextScale = picked
            self.assertEqual(repr(self._on_disk()), on_disk, f'{stored!r} -> {picked}')
            self.assertEqual(self.q.m3TextScale, picked, f'{stored!r} -> {picked}')
            self.assertEqual(len(receiver.receivedForSignal(self.q.m3TextScaleChanged)), signals,
                             f'{stored!r} -> {picked}')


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
from PyQt6.QtGui import QGuiApplication, QFont, QFontDatabase
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

args = json.loads(sys.argv[2])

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

class NoSlotController(QObject):  # the AppController stub of other test files: no systemFontScale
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
    def addridx(self): return args.get('addridx', 1)
    @pyqtProperty(str, constant=True)
    def address(self): return 'bcrt1qw508d6qejxtdg4y5r3zarvary0c5xw7kygt080'

AMOUNT = args.get('amount') or '0.00150000'
app = QGuiApplication(sys.argv[:1])
# as on Android: the application font is Roboto (Qt's default font there; the Material style draws its labels in it,
# and a FontMetrics without a family measures in it), the fixed font PT Mono (loaded by the app, qeapp.py)
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
m3dir = sys.argv[1]
for f in ('PTMono-Regular.ttf', 'PTMono-Bold.ttf'):
    QFontDatabase.addApplicationFont(os.path.join(os.path.dirname(os.path.dirname(m3dir)), 'fonts', f))
engine = QQmlEngine()
config = Config() if args['setting'] is None else ScaledConfig(args['setting'])
ctx = engine.rootContext()
ctx.setContextProperty('Config', config)
if args['system'] == 'noslot':
    appcontroller = NoSlotController()
    ctx.setContextProperty('AppController', appcontroller)
elif args['system'] is not None:
    appcontroller = AppController(args['system'])
    ctx.setContextProperty('AppController', appcontroller)
daemon = Daemon()
row = Row(args.get('label', 'Coffee with a friend'))
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('model', row)
ctx.setContextProperty('FixedFont', 'PT Mono')
ctx.setContextProperty('UI_UNIT_NAME', {'FEERATE_SAT_PER_VBYTE': 'sat/vbyte', 'FEERATE_SAT_PER_VB': 'sat/vB'})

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
        // the history row as it was before the text size (b7a433f1f): the amount a label right-aligned in its column,
        // as wide as its text — the reference at 100 %
        M3ListItem {
            id: refHistory
            width: parent.width
            implicitHeight: 72
            height: 72
            supportingMaxLines: 1
            headline: 'Coffee with a friend'
            supporting: 'On-chain \u00B7 2026-11-20 12:34'
            leading: Component { Rectangle { implicitWidth: 40; implicitHeight: 40; radius: 20 } }
            trailing: Component {
                ColumnLayout {
                    spacing: 0
                    // (track sats-display, BR-31: the digits at weight 400 whatever the role's weight)
                    M3Text { Layout.alignment: Qt.AlignRight; role: 'titleMedium'; font.weight: Font.Normal
                             text: '+' + Config.formatSats(0) }
                }
            }
        }

        M3TopAppBar {
            id: topBar
            width: parent.width
            title: 'Lightning payment details of a long title'
            actions: [
                M3IconButton { iconName: '' },
                M3IconButton { iconName: '' }
            ]
        }

        M3NavigationBar {
            id: navBar
            width: parent.width
            // the labels of the app (WalletMainView.qml), in its order
            model: [{ iconName: '', text: 'Wallet' }, { iconName: '', text: 'Channels' },
                    { iconName: '', text: 'History' }, { iconName: '', text: 'Settings' }]
        }

        // the navigation labels as they were placed before the text size (b7a433f1f): a label as wide as its text,
        // centered under the 64 wide indicator, in a column centered in its item — the reference at 100 %
        Row {
            id: refNav
            width: parent.width
            Repeater {
                model: ['Wallet', 'Channels', 'History', 'Settings']
                Item {
                    required property string modelData
                    required property int index
                    width: refNav.width / 4
                    height: 80
                    Column {
                        anchors.centerIn: parent
                        spacing: 4
                        Item { anchors.horizontalCenter: parent.horizontalCenter; width: 64; height: 32 }
                        M3Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            role: 'labelMedium'
                            text: modelData
                            font.weight: index === 0 ? Font.Bold : Font.Medium
                        }
                    }
                }
            }
        }

        M3Chip { id: chip; text: 'Testnet'; tone: 'tertiary' }

        M3SegmentedButton {
            id: segmented
            width: 328
            model: [{ text: 'Lightning', value: 'l' }, { text: 'On-chain', value: 'o' }, { text: 'Imported', value: 'i' }]
            currentValue: 'l'
        }

        // long labels (Russian, 3 segments in 328) and a 2-segment 200 wide button: a label too wide even at its
        // 100 % size ends with "…" inside its own segment
        M3SegmentedButton {
            id: segLong
            width: 328
            model: [{ text: 'Молниеносный', value: 'l' }, { text: 'Ончейн', value: 'o' }, { text: 'Импортированные', value: 'i' }]
            currentValue: 'l'
        }
        M3SegmentedButton {
            id: segTwo
            width: 200
            model: [{ text: 'Receive', value: 'r' }, { text: 'Send', value: 's' }]
            currentValue: 's'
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
            // the ink of the text: from the highest glyph above the baseline to the lowest below it
            var ink = fm.tightBoundingRect(t.text)
            r.push({ text: t.text, x: x, y: y, w: cw, h: ch, itemX: p.x, itemW: t.width,
                     contentW: t.contentWidth, lineCount: t.lineCount,
                     lineHeight: t.lineHeightMode === Text.FixedHeight ? t.lineHeight : -1,
                     fontHeight: fm.height, inkHeight: ink.height, pixelSize: t.font.pixelSize,
                     truncated: t.truncated })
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
                segLong: { w: segLong.width, h: segLong.height, segments: 3, boxes: boxes(segLong) },
                segTwo: { w: segTwo.width, h: segTwo.height, segments: 2, boxes: boxes(segTwo) },
                button: { w: button.width, h: button.height - button.topInset - button.bottomInset,
                          y0: button.topInset, boxes: boxes(button) },
                address: { w: address.width, h: address.height, boxes: boxes(address) }
            },
            refNav: boxes(refNav),
            refHistory: boxes(refHistory),
            avatar: { w: address.contentItem.children[0].width, h: address.contentItem.children[0].height },
            password: { w: password.width, fieldRight: password.mapToItem(password.parent, password.width, 0).x }
        })
    }
}
'''


def run_scene(setting, system, change=None, amount=None, qml=None, **extra):
    """setting: Config.m3TextScale (None: a Config stub without it); system: AppController.systemFontScale (None: no
    AppController; 'noslot': a stub without systemFontScale); change: a new setting applied after the first measure;
    amount: the formatted amount of the history row (Config.formatSats); qml: another scene; extra: more arguments of
    the script (addridx: the index of the address row)."""
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(qml or _SCENE)
        scene.close()
        # the style the app sets (electrum/gui/qml/__init__.py)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run(
            [sys.executable, '-c', _SCRIPT, M3,
             json.dumps(dict(extra, setting=setting, system=system, change=change, amount=amount)), scene.name],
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


def scene(setting, system, change=None, amount=None, qml=None, **extra):
    key = (setting, system, change, amount, qml, tuple(sorted(extra.items())))
    if key not in _RUNS:
        _RUNS[key] = run_scene(setting, system, change, amount, qml, **extra)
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
                # (the row's minimum: its state «On-chain · date» does not fit one line here and wraps, BR-70)
                self.assertGreaterEqual(out['controls']['history']['h'], row)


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
        # 7 controls x 3 scales, each with at least one text (asserted above)
        self.assertGreaterEqual(seen, 7 * 3)

    def test_no_two_texts_of_a_control_overlap(self):
        for where, c in self._each():
            boxes = c['boxes']
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    with self.subTest(where=where, a=boxes[i]['text'], b=boxes[j]['text']):
                        self.assertFalse(_overlap(boxes[i], boxes[j]), (boxes[i], boxes[j]))

    def test_lines_of_a_text_do_not_overlap(self):
        # a fixed line height below the ink of the text draws a line over the next (the compact two-line title with
        # the line height of 100 % at x2); the ink is the text's glyphs from the highest above the baseline to the
        # lowest below (the font's ascent + descent also hold room for stacked accents: with Roboto they exceed the
        # 20 px line of the 100 % design, which acceptance 1 keeps). The state is produced: the scene's top bar
        # title takes two lines at every scale, so 3 texts are checked
        checked = []
        for where, c in self._each():
            for b in c['boxes']:
                if b['lineHeight'] > 0 and b['lineCount'] > 1:
                    checked.append(where)
                    with self.subTest(where=where, text=b['text']):
                        self.assertGreaterEqual(b['lineHeight'], b['inkHeight'] - 0.5)
        self.assertEqual(checked, [(200, 1.0, 'topBar'), (100, 2.0, 'topBar'), (100, 1.0, 'topBar')])

    def test_the_compact_title_takes_two_lines_and_the_bar_grows(self):
        # 360 dp, two actions: the long title is compact (titleMedium) in two lines of 20 px x scale; the bar is
        # max(64, the title's block + 8 above and below): 64 at 100 %; at x2 the block holds two lines of 40 (at least
        # 80: Qt gives the last line the font's own height) and the bar is that block + 16
        for (setting, phone), line in (((100, 1.0), 20), ((200, 1.0), 40), ((100, 2.0), 40)):
            with self.subTest(setting=setting, phone=phone):
                c = scene(setting, phone)['controls']['topBar']
                title = c['boxes'][0]
                self.assertEqual(title['lineCount'], 2)
                self.assertEqual(title['lineHeight'], line)
                if line == 20:
                    self.assertEqual(c['barHeight'], 64)
                else:
                    self.assertGreaterEqual(title['h'], 2 * 40)
                    self.assertEqual(c['barHeight'], title['h'] + 16)

    def test_navigation_labels_fit_their_item(self):
        for setting, phone in self.CASES:
            c = scene(setting, phone)['controls']['navBar']
            item = c['w'] / 4
            labels = [b for b in c['boxes'] if b['text'] in ('Wallet', 'Channels', 'History', 'Settings')]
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
                out = scene(setting, phone, amount='12 345.67890123')
                c = out['controls']['history']
                amount = [b for b in c['boxes'] if b['text'] == '+12 345.67890123'][0]
                self.assertFalse(amount['truncated'])
                self.assertGreater(amount['itemW'], 130)
                self.assertLessEqual(amount['contentW'], amount['itemW'] + 0.5)
                self.assertLessEqual(amount['x'] + amount['w'], c['w'] + 0.5)

    def test_heights_at_100_are_unchanged(self):
        # at 100 % and the phone at 1.0 the app looks as before: chip 32, segmented 40, button 40 (+ insets 4/4),
        # navigation bar 80, top bar 64; the history row of this scene 88: its state «On-chain · 2026-11-20 12:34» does
        # not fit beside the amount at 100 % and wraps onto two lines (BR-70; 88: the three-line list item of M3)
        c = scene(100, 1.0)['controls']
        self.assertEqual(c['chip']['h'], 32)
        self.assertEqual(c['segmented']['h'], 40)
        self.assertEqual(c['button']['h'], 40)
        self.assertEqual(c['history']['h'], 88)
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


class TestFixRound1Layouts(unittest.TestCase):
    """Fix round 1 (reviews A and B): the cases the first cells did not produce."""

    def test_the_address_avatar_keeps_40_at_100_for_any_index(self):
        # at 100 % the index avatar is 40 and the row 72 for any index, as before the text size (#999, #1000 and
        # #12345 alike, review A-3); above 100 % the avatar grows when the index needs it (4 on each side)
        for idx in (999, 1000, 12345):
            with self.subTest(index=idx):
                out = scene(100, 1.0, addridx=idx)
                self.assertEqual(out['avatar']['w'], 40)
                self.assertEqual(out['controls']['address']['h'], 72)
        out = scene(200, 1.0, addridx=12345)
        index = [b for b in out['controls']['address']['boxes'] if b['text'] == '#12345'][0]
        self.assertLessEqual(index['w'] + 8, out['avatar']['w'] + 0.5)
        self.assertEqual(out['avatar']['w'], out['avatar']['h'])

    def test_a_phone_font_below_one_keeps_the_heights_of_100(self):
        # the phone's font size 0.85 (Android "Small", review A-5 / B-5): the heights of 100 % stay the minimums —
        # navigation bar 80 (12 + 32 + 4 + the 14 px line + 16 would be 78), chip 32, segmented 40, button 40, history
        # row 72, top bar 64
        out = scene(100, 0.85)
        c = out['controls']
        self.assertEqual(out['navigationBarHeight'], 80)
        self.assertEqual(c['navBar']['h'], 80)
        self.assertEqual(c['chip']['h'], 32)
        self.assertEqual(c['segmented']['h'], 40)
        self.assertEqual(c['button']['h'], 40)
        self.assertEqual(c['history']['h'], 72)
        self.assertEqual(c['topBar']['barHeight'], 64)

    def test_navigation_labels_fit_at_the_largest_sizes(self):
        # x2.6 (200 % with the phone at 1.3) and x4: the 4 labels of the app keep one size, not below 12 (100 %), none
        # elided (review B-1: the size of the fit must leave room for the letter spacing, which does not shrink)
        for setting, phone in ((200, 1.3), (200, 2.0)):
            c = scene(setting, phone)['controls']['navBar']
            labels = [b for b in c['boxes'] if b['text'] in ('Wallet', 'Channels', 'History', 'Settings')]
            self.assertEqual(len(labels), 4)
            for b in labels:
                with self.subTest(setting=setting, phone=phone, text=b['text']):
                    self.assertFalse(b['truncated'])
                    self.assertLessEqual(b['contentW'], c['w'] / 4 - 8 + 0.5)
            sizes = set(b['pixelSize'] for b in labels)
            self.assertEqual(len(sizes), 1, (setting, phone, sizes))
            self.assertGreaterEqual(sizes.pop(), 12)

    def test_a_label_too_long_is_elided_inside_its_segment(self):
        # review A-7: the long Russian labels in 3 segments of a 328 wide button do not fit a segment even at their
        # 100 % size (14 px): 'Молниеносный' (about 99 px) and 'Импортированные' (about 120 px) end with "…", 'Ончейн'
        # (about 49 px) does not; every label and the ✓ stay inside their own segment (8 on each side). The 2-segment
        # 200 wide button: 'Receive' and 'Send' fit (fitted at x2), none elided. Segment k of a button w wide with n
        # segments spans 1 + k (w - 2) / n .. 1 + (k + 1) (w - 2) / n
        expected = {'segLong': ['✓', 'Молниеносный', 'Ончейн', 'Импортированные'], 'segTwo': ['Receive', '✓', 'Send']}
        truncated = {'segLong': [False, True, False, True], 'segTwo': [False, False, False]}
        for setting, phone in ((100, 1.0), (200, 1.0)):
            for name in ('segLong', 'segTwo'):
                c = scene(setting, phone)['controls'][name]
                seg = (c['w'] - 2) / c['segments']
                with self.subTest(setting=setting, phone=phone, button=name):
                    self.assertEqual([b['text'] for b in c['boxes']], expected[name])
                    self.assertEqual([b['truncated'] for b in c['boxes']], truncated[name])
                for b in c['boxes']:
                    with self.subTest(setting=setting, phone=phone, button=name, text=b['text']):
                        k = int((b['x'] + b['w'] / 2 - 1) // seg)
                        self.assertGreaterEqual(b['x'], 1 + k * seg + 8 - 0.5)
                        self.assertLessEqual(b['x'] + b['w'], 1 + (k + 1) * seg - 8 + 0.5)

    def test_navigation_labels_at_100_sit_as_before(self):
        # at 100 % (and with a smaller phone font) each label is placed as before the text size: as wide as its text,
        # centered in its item — the same item x and width as the reference of the scene (b7a433f1f's label); the
        # first round gave every label the item's width and centered the text inside it, which rasterizes the labels
        # up to 1 px aside on the phone (emulator, fix round 1)
        for setting, phone in ((100, 1.0), (100, 0.85)):
            with self.subTest(setting=setting, phone=phone):
                out = scene(setting, phone)
                labels = ('Wallet', 'Channels', 'History', 'Settings')
                nav = [b for b in out['controls']['navBar']['boxes'] if b['text'] in labels]
                self.assertEqual([(b['text'], round(b['itemX'], 2), round(b['itemW'], 2), b['pixelSize']) for b in nav],
                                 [(b['text'], round(b['itemX'], 2), round(b['itemW'], 2), b['pixelSize'])
                                  for b in out['refNav']])

    def test_the_history_amount_at_100_sits_as_before(self):
        # at 100 % the amount of a history row is drawn where it was before the text size (the reference row of the
        # scene, b7a433f1f's structure): an amount whose text is not a whole number of px wide ('777777' in Roboto)
        # keeps its whole-px width and is drawn from its left edge; the first round drew it 1 px further right
        # (emulator, fix round 1)
        for amount in ('777777', '2500', '0.00150000'):
            with self.subTest(amount=amount):
                out = scene(100, 1.0, amount=amount)
                text = '+' + amount
                got = [b for b in out['controls']['history']['boxes'] if b['text'] == text]
                ref = [b for b in out['refHistory'] if b['text'] == text]
                self.assertEqual([(round(b['x'], 2), round(b['itemX'], 2), round(b['itemW'], 2)) for b in got],
                                 [(round(b['x'], 2), round(b['itemX'], 2), round(b['itemW'], 2)) for b in ref])

    def test_a_controller_without_the_slot_gives_the_phone_1(self):
        # review B-6: the AppController stub of another test file has no systemFontScale: the theme reads the phone as
        # 1.0 (sizes of the setting alone), never 0 or a broken size
        self.assertEqual(scene(100, 'noslot')['bodyText'], [14, 20])
        self.assertEqual(scene(200, 'noslot')['bodyText'], [28, 40])


# a full-screen dialog (its header) and the keyboard of the seed words on a 360 dp window
_DIALOG_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 1800
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property alias keyboardFreeZone: freeZone
    property QtObject m3: M3Theme {}
    Item { id: freeZone; anchors.fill: parent }

    M3FullScreenDialog { id: dialog; title: 'Transaction Fee' }

    // what the keyboard needs of its field: the text and the suggestions for the last word
    Item { id: field; property string text: 'ab'; property var suggestions: ['abandon', 'ability', 'able', 'about'] }
    M3SeedKeyboard { id: keyboard; y: 900; width: parent.width; target: field }

    Component.onCompleted: dialog.open()

    function texts(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.text !== undefined && item.font !== undefined && item.contentWidth !== undefined && item.text !== '')
            acc.push(item)
        for (var i = 0; i < item.children.length; i++)
            texts(item.children[i], acc)
        if (item.contentItem && item.contentItem !== item && item.children.indexOf(item.contentItem) < 0)
            texts(item.contentItem, acc)
        return acc
    }
    function find(item, test, acc) {
        if (!item)
            return acc
        if (test(item))
            acc.push(item)
        for (var i = 0; i < item.children.length; i++)
            find(item.children[i], test, acc)
        if (item.contentItem && item.contentItem !== item && item.children.indexOf(item.contentItem) < 0)
            find(item.contentItem, test, acc)
        return acc
    }
    // the painted boxes of the texts of `item` in the coordinates of `frame`
    function boxesIn(item, frame) {
        var list = texts(item, [])
        var r = []
        for (var i = 0; i < list.length; i++) {
            var t = list[i]
            var p = t.mapToItem(frame, 0, 0)
            var cw = t.contentWidth, ch = t.contentHeight
            r.push({ text: t.text, x: p.x + (t.horizontalAlignment === Text.AlignHCenter ? (t.width - cw) / 2
                                            : t.horizontalAlignment === Text.AlignRight ? t.width - cw : 0),
                     y: p.y + (t.verticalAlignment === Text.AlignVCenter ? (t.height - ch) / 2 : 0),
                     w: cw, h: ch, truncated: t.truncated })
        }
        return r
    }
    function measure() {
        var row = dialog.header.children[1]
        var keys = find(keyboard, function(i) { return i.widthInKeys !== undefined }, [])
        var keyBoxes = []
        for (var k = 0; k < keys.length; k++)
            keyBoxes.push({ w: keys[k].width, h: keys[k].height, boxes: boxesIn(keys[k], keys[k]) })
        var strip = find(keyboard, function(i) { return i.flickableDirection !== undefined }, [])[0]
        var chips = find(strip, function(i) { return i.tone !== undefined }, [])
        var chipBoxes = []
        for (var c = 0; c < chips.length; c++) {
            var p = chips[c].mapToItem(strip, 0, 0)
            chipBoxes.push({ text: chips[c].text, y: p.y, h: chips[c].height })
        }
        return JSON.stringify({ textScale: m3.textScale, opened: dialog.opened || dialog.visible,
                                header: { h: row.height, boxes: boxesIn(row, row) },
                                keys: keyBoxes, strip: { h: strip.height, chips: chipBoxes } })
    }
}
"""


class TestDialogHeaderAndSeedKeyboard(unittest.TestCase):
    """Review A-4 (the header of a full-screen dialog) and A-2 (the keyboard of the seed words of the wallet wizard)."""

    CASES = ((100, 1.0), (200, 1.0), (200, 1.3), (200, 2.0))

    def test_the_header_holds_its_title(self):
        # 64 at 100 %; with a large text size at least the title's line + 8 above and below, the title inside it
        for setting, phone in self.CASES:
            with self.subTest(setting=setting, phone=phone):
                out = scene(setting, phone, qml=_DIALOG_SCENE)
                self.assertTrue(out['opened'])
                header = out['header']
                title = [b for b in header['boxes'] if b['text'] == 'Transaction Fee'][0]
                if (setting, phone) == (100, 1.0):
                    self.assertEqual(header['h'], 64)
                self.assertGreaterEqual(header['h'], 64)
                self.assertGreaterEqual(title['y'], 8 - 0.5)
                self.assertLessEqual(title['y'] + title['h'], header['h'] - 8 + 0.5)

    def test_the_text_of_a_key_stays_in_its_key(self):
        # every key's text (the letters, "word" beside the icon of the delete-word key) inside its key, 4 on each side;
        # 26 letters + "word" are measured at each scale
        for setting, phone in self.CASES:
            out = scene(setting, phone, qml=_DIALOG_SCENE)
            texts = []
            for key in out['keys']:
                for b in key['boxes']:
                    texts.append(b['text'])
                    with self.subTest(setting=setting, phone=phone, text=b['text']):
                        self.assertGreaterEqual(b['x'], 4 - 0.5)
                        self.assertLessEqual(b['x'] + b['w'], key['w'] - 4 + 0.5)
                        self.assertFalse(b['truncated'])
            self.assertEqual(sorted(texts), sorted(list('qwertyuiopasdfghjklzxcvbnm') + ['word']))

    def test_the_strip_of_suggestions_holds_its_chips(self):
        # 48 at 100 % (a 32 chip with 8 above and below); with a large text size a chip grows with its text and the
        # strip with it (8 above and below the chip); the 4 suggestions are shown
        for setting, phone in self.CASES:
            with self.subTest(setting=setting, phone=phone):
                strip = scene(setting, phone, qml=_DIALOG_SCENE)['strip']
                self.assertEqual([c['text'] for c in strip['chips']], ['abandon', 'ability', 'able', 'about'])
                if (setting, phone) == (100, 1.0):
                    self.assertEqual(strip['h'], 48)
                for c in strip['chips']:
                    self.assertGreaterEqual(c['y'], 8 - 0.5)
                    self.assertLessEqual(c['y'] + c['h'], strip['h'] - 8 + 0.5)


# the fee picker of the transaction dialogs in a 328 wide card (a 360 dp screen), with a stand-in finalizer
_FEE_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 1200
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    readonly property var amt: ({ satsInt: 31389, msatsInt: 0, isEmpty: false, isMax: false })
    QtObject {
        id: finalizer
        property bool valid: true
        property var fee: app.amt
        property string feeRate: '150.2'
        property string feeRateText: '150.2'  // what the picker shows (BR-102)
        property string target: 'Within 2 blocks'
        property int method: 1
        property int sliderSteps: 10
        property int sliderPos: 5
    }
    Item {
        x: 16
        width: 328
        height: picker.implicitHeight
        M3FeePicker { id: picker; width: parent.width; finalizer: finalizer }
    }
    FontMetrics { id: fm }
    function texts(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.text !== undefined && item.font !== undefined && item.contentWidth !== undefined && item.text !== '')
            acc.push(item)
        for (var i = 0; i < item.children.length; i++)
            texts(item.children[i], acc)
        return acc
    }
    function measure() {
        var list = texts(picker, []), r = []
        for (var i = 0; i < list.length; i++) {
            var t = list[i], p = t.mapToItem(picker, 0, 0)
            var inner = t.width - t.leftPadding - t.rightPadding, cw = t.contentWidth
            r.push({ text: t.text, x: p.x + t.leftPadding + (t.horizontalAlignment === Text.AlignHCenter ? (inner - cw) / 2
                                       : t.horizontalAlignment === Text.AlignRight ? inner - cw : 0),
                     y: p.y, w: cw, h: t.height, truncated: t.truncated })
        }
        // the widest row of the picker's column (a row wider than the picker widens the column and its other rows)
        var column = picker.children[0], widest = 0
        for (var k = 0; k < column.children.length; k++)
            if (column.children[k].visible)
                widest = Math.max(widest, column.children[k].x + column.children[k].width)
        return JSON.stringify({ textScale: m3.textScale, w: picker.width, widest: widest, boxes: r })
    }
}
"""


class TestFeePicker(unittest.TestCase):
    """Fix round 1 (the emulator at x2.6): the rows of the fee picker — the fee, the fee rate, the target — keep their
    texts apart and inside the card: a value wider than half the row goes below its label."""

    def test_the_rows_keep_their_texts_apart_and_inside(self):
        expected = ['Mining fee', '0.00031389', 'BTC', 'Fee rate', '150.2', 'sat/vB', 'Target', 'Within 2 blocks']
        for setting, phone in ((100, 1.0), (200, 1.0), (200, 1.3)):
            out = scene(setting, phone, amount='0.00031389', qml=_FEE_SCENE)
            boxes = out['boxes']
            with self.subTest(setting=setting, phone=phone):
                self.assertEqual([b['text'] for b in boxes], expected)
                self.assertLessEqual(out['widest'], 328 + 0.5)
            for b in boxes:
                with self.subTest(setting=setting, phone=phone, text=b['text']):
                    self.assertGreaterEqual(b['x'], -0.5)
                    self.assertLessEqual(b['x'] + b['w'], 328 + 0.5)
                    self.assertFalse(b['truncated'])
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    with self.subTest(setting=setting, phone=phone, a=boxes[i]['text'], b=boxes[j]['text']):
                        self.assertFalse(_overlap(boxes[i], boxes[j]), (boxes[i], boxes[j]))


# Reviewer B's cells (fix round 1, B-3 and B-4), taken over: the re-read of the phone's font size when the app becomes
# active, and a change of the REAL QEConfig.m3TextScale reaching a shown text.
_REREAD_SCRIPT = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[3])
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
class Dummy(QObject): pass
class AppController(QObject):
    def __init__(self, s): super().__init__(); self._s = s
    @pyqtSlot(result=float)
    def systemFontScale(self): return self._s
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
args = json.loads(sys.argv[2]); m3dir = sys.argv[1]
app = QGuiApplication(sys.argv[:1])
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
sc = SimpleConfig({'electrum_path': args['path']})
if args.get('stored') is not None:
    sc.set_key('qml_m3_text_scale', args['stored'], save=True)   # left by an earlier version of the app
config = QEConfig(sc)
engine = QQmlEngine(); ctx = engine.rootContext()
ac = AppController(args['phone'])
ctx.setContextProperty('Config', config); ctx.setContextProperty('AppController', ac)
qml = ('import QtQuick\nimport QtQuick.Controls\nimport "%s"\nimport "%s"\n' % (QUrl.fromLocalFile(m3dir).toString(),
       QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())) + '''
ApplicationWindow { width: 200; height: 100; visible: true
  property QtObject m3: M3Theme {}
  M3Text { id: body; role: 'bodyMedium'; text: 'Body' }
  function bodySize() { return body.font.pixelSize }
}'''
def spin(ms):
    t0 = time.monotonic()
    while (time.monotonic() - t0) * 1000 < ms:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10); time.sleep(0.005)
c = QQmlComponent(engine); c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'reread.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()})); sys.exit(0)
out = {'state0': str(app.applicationState())}
if args.get('phone_after') is not None:
    ac._s = args['phone_after']          # the phone's font size changed while the app was not active
spin(300)
out['state1'] = str(app.applicationState())
out['size'] = w.bodySize()
if args.get('setting') is not None:
    config.m3TextScale = args['setting']  # the Settings row writes the real QEConfig
    spin(200)
    out['sizeAfterSetting'] = w.bodySize()
print('JSON ' + json.dumps(out))
"""


def run_reread(**args):
    d = tempfile.mkdtemp(prefix='electrum-unittest-base-')
    try:
        args['path'] = os.path.join(d, 'electrum')
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        p = subprocess.run([sys.executable, '-c', _REREAD_SCRIPT, M3, json.dumps(args), ROOT], capture_output=True,
                           text=True, env=env, timeout=120)
    finally:
        shutil.rmtree(d)
    lines = [x for x in p.stdout.splitlines() if x.startswith('JSON ')]
    if p.returncode != 0 or not lines:
        raise AssertionError(f'exit {p.returncode}: {p.stdout[-1500:]} {p.stderr[-2500:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    return out


class TestPhoneFontReread(unittest.TestCase):
    """The offscreen platform moves the application from Inactive to Active when the window is shown: a stub
    AppController whose answer changes after the component is created (before the window is activated) is seen only
    through the theme's re-read on activation (brief acceptance 1: back in the app, without a restart)."""

    def test_the_phone_font_size_is_reread_when_the_app_becomes_active(self):
        out = run_reread(phone=1.0, phone_after=2.0)
        self.assertEqual(out['state0'], 'ApplicationState.ApplicationInactive')   # produced: Inactive -> Active
        self.assertEqual(out['state1'], 'ApplicationState.ApplicationActive')
        self.assertEqual(out['size'], 28)   # bodyMedium 14 x 2.0, seen only through the re-read

    def test_the_initial_read_without_a_change(self):
        self.assertEqual(run_reread(phone=1.3)['size'], 18)   # 14 x 1.3 = 18.2

    def test_a_change_of_the_real_qeconfig_reaches_a_shown_text(self):
        out = run_reread(phone=1.0, setting=150)
        self.assertEqual(out['size'], 14)
        self.assertEqual(out['sizeAfterSetting'], 21)   # 14 x 1.5

    def test_a_stored_175_or_200_of_v12_is_shown_at_150_percent(self):
        # BR-74: bodyMedium 14 x 1.5 = 21 at the phone's 1.0, 14 x 1.5 x 2.0 = 42 at 2.0 (not 28 / 56 of 200 %)
        self.assertEqual(run_reread(phone=1.0, stored=200)['size'], 21)
        self.assertEqual(run_reread(phone=2.0, stored=200)['size'], 42)
        self.assertEqual(run_reread(phone=1.0, stored=175)['size'], 21)

    def test_picking_125_over_a_stored_200_applies_at_once(self):
        out = run_reread(phone=1.0, stored=200, setting=125)
        self.assertEqual(out['size'], 21)
        self.assertEqual(out['sizeAfterSetting'], 18)   # 14 x 1.25 = 17.5, rounded to 18


_SELECT_ROW_SCRIPT = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[3])
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtSlot
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
class Dummy(QObject): pass
class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
args = json.loads(sys.argv[2]); m3dir = sys.argv[1]
app = QGuiApplication(sys.argv[:1])
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
sc = SimpleConfig({'electrum_path': args['path']})
sc.set_key('qml_m3_text_scale', args['stored'], save=True)   # left by an earlier version of the app
config = QEConfig(sc)
engine = QQmlEngine(); ctx = engine.rootContext()
ac = AppController()
ctx.setContextProperty('Config', config); ctx.setContextProperty('AppController', ac)
qml = ('import QtQuick\nimport QtQuick.Controls\nimport "%s"\nimport "%s"\n' % (QUrl.fromLocalFile(m3dir).toString(),
       QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())) + '''
ApplicationWindow {
  id: app
  width: 360; height: 800; visible: true
  property int statusBarHeight: 0
  property int navigationBarHeight: 0
  property var activeDialogs: []
  property alias keyboardFreeZone: freeZone
  property QtObject m3: M3Theme {}
  Item { id: freeZone; anchors.fill: parent }
  Column {
    width: 360
    M3SelectRow {
      id: row
      width: 360
      headline: qsTr('Text size')
      model: [
        { text: qsTr('As on the phone'), value: 100 },
        { text: qsTr('%1 %').arg(125), value: 125 },
        { text: qsTr('%1 %').arg(150), value: 150 }
      ]
      currentValue: Config.m3TextScale
      onSelected: (value) => { Config.m3TextScale = value }
    }
  }
  function supporting() { return row.supporting }
  function openDialog() { row.clicked() }
  function radios() {
    var d = activeDialogs.length ? activeDialogs[activeDialogs.length - 1] : null
    if (!d || !d.contentItem || !d.contentItem.contentItem) return '[]'
    var kids = d.contentItem.contentItem.children, r = []
    for (var k = 0; k < kids.length; k++) if (String(kids[k]).indexOf('RadioDelegate') >= 0) r.push(kids[k])
    r.sort(function(a, b) { return a.y - b.y })
    var out = []
    for (var k = 0; k < r.length; k++) out.push([r[k].text, r[k].checked])
    return JSON.stringify(out)
  }
}'''
def spin(ms):
    t0 = time.monotonic()
    while (time.monotonic() - t0) * 1000 < ms:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10); time.sleep(0.005)
c = QQmlComponent(engine); c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'selectrow.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()})); sys.exit(0)
spin(200)
out = {'supporting': w.supporting()}
w.openDialog()
t0 = time.monotonic()
while len(json.loads(w.radios())) < 3 and time.monotonic() - t0 < 10:
    spin(50)
spin(200)
out['radios'] = json.loads(w.radios())
out['diskAfterOpen'] = SimpleConfig({'electrum_path': args['path']}).get('qml_m3_text_scale')
print('JSON ' + json.dumps(out))
"""


class TestTextSizeSelectRow(unittest.TestCase):
    """Fix round 1 (review C-3, BR-74 acceptance 2): the real M3SelectRow and its real M3OptionsDialog over the real
    QEConfig with a stored 200 of v12 (subprocess, offscreen Qt). The row's model and bindings are a copy of the
    "Text size" row of SettingsTab.qml (that text is pinned by the linter test_the_settings_row_after_theme); measured
    here: the int the real QEConfig gives is matched by the row and the dialog to the step 150."""

    def test_a_stored_200_shows_150_percent_in_the_row_and_checked_in_the_dialog(self):
        d = tempfile.mkdtemp(prefix='electrum-unittest-base-')
        try:
            args = {'path': os.path.join(d, 'electrum'), 'stored': 200}
            env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
            p = subprocess.run([sys.executable, '-c', _SELECT_ROW_SCRIPT, M3, json.dumps(args), ROOT],
                               capture_output=True, text=True, env=env, timeout=120)
        finally:
            shutil.rmtree(d)
        lines = [x for x in p.stdout.splitlines() if x.startswith('JSON ')]
        if p.returncode != 0 or not lines:
            raise AssertionError(f'exit {p.returncode}: {p.stdout[-1500:]} {p.stderr[-2500:]}')
        out = json.loads(lines[-1][5:])
        if 'error' in out:
            raise AssertionError(out['error'])
        self.assertEqual(out['supporting'], '150 %')
        self.assertEqual(out['radios'], [['As on the phone', False], ['125 %', False], ['150 %', True]])
        self.assertEqual(out['diskAfterOpen'], 200)   # opening the row's dialog writes nothing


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
        for step in (125, 150):
            self.assertIn("{ text: qsTr('%1 %').arg(" + str(step) + "), value: " + str(step) + " }", row)
        # BR-74: exactly three choices, no 175 and no 200
        self.assertEqual(re.findall(r'value: (\d+) \}', row), ['100', '125', '150'])
        self.assertNotIn('175', row)
        self.assertNotIn('200', row)
        self.assertIn('currentValue: Config.m3TextScale', row)
        self.assertIn('onSelected: (value) => { Config.m3TextScale = value }', row)


if __name__ == '__main__':
    unittest.main()
