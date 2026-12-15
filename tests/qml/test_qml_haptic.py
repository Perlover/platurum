"""Platurum, track haptic-121 (BR-596): one short touch pulse per activation of a Material 3 button.

The owner (15.12.2026): «touch feedback… on all buttons at all». The decided form: every `clicked` of an M3Button
or an M3IconButton calls AppController.haptic() once (Android's VIRTUAL_KEY, which keeps the system setting for touch
feedback); a press dragged off and released outside, a disabled button — no call; a press-and-hold that a place
handles itself (the Home tab's Receive and Send, which call haptic() there) — no second call; on the computer and in a
scene without a real AppController — nothing and no QML message.

Behaviour (offscreen Qt in a subprocess, the app's Material style; the REAL M3Button, M3IconButton and M3HelpButton,
the real QEConfig for the theme; the gestures are real pointer and key events of QtTest — touch sequences, mouse
presses, the Space key). A stand-in AppController records haptic() into the same list as the places' own handlers, so
the list shows how many pulses an activation gave and in which order with the place's own action. The expected lists
are literals written here by hand from the brief's items.

- TestPulse: a tap (touch, mouse) and the Space key on each button — one pulse, then the place's action; two taps —
  two; a long press on a button whose place has no press-and-hold — a tap, one pulse; a type built on the button with
  its own handler (an inline component, the real M3HelpButton) — one pulse, every handler runs.
- TestSilent: a press dragged off and released outside (touch, mouse) and a tap on a disabled button — no call.
- TestHold: a place that handles press-and-hold and pulses there itself (as HomeTab.qml's Receive and Send) — held
  (touch, mouse), exactly one pulse: Qt emits no clicked after a handled hold.
- TestWithoutAppController: no AppController at all, and a stand-in without haptic() (the many scenes of the suite):
  each tap still runs the place's action, and the scene says nothing (no QML message of any kind).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

_DRIVER = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[4])
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtSlot, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

m3dir, scene, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))

from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig

log = []


class Dummy(QObject):
    pass


qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')  # (M3Theme imports org.electrum)


class Log(QObject):
    @pyqtSlot(str)
    def note(self, what): log.append(what)
    @pyqtSlot()
    def clear(self): del log[:]
    @pyqtSlot(result=str)
    def dump(self): return json.dumps(log)


class RecordingAppController(QObject):
    # the slots M3Theme asks for, and haptic() recorded
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot()
    def haptic(self): log.append('haptic')


class AppControllerWithoutHaptic(QObject):
    # a stand-in as most scenes of the suite write it: no haptic()
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False


said = []
qInstallMessageHandler(lambda _type, _context, text: said.append(text))
sc = SimpleConfig({'electrum_path': args['path']})
config = QEConfig(sc)
engine = QQmlEngine()
ctx = engine.rootContext()
keep = [config, Log()]
extra = {}
ctx.setContextProperty('Config', config)
ctx.setContextProperty('Log', keep[1])
if args['mode'] == 'recording':
    keep.append(RecordingAppController())
    ctx.setContextProperty('AppController', keep[-1])
elif args['mode'] == 'nohaptic':
    keep.append(AppControllerWithoutHaptic())
    ctx.setContextProperty('AppController', keep[-1])
elif args['mode'] == 'real':
    # BR-601: the REAL QEAppController and its slot haptic() as on Android, whose view raises in
    # performHapticFeedback (the stand-in notes 'pulse' in the gesture log first); the records of the controller's
    # logger and every exception that reached sys.excepthook are collected
    import logging, types
    from PyQt6.QtCore import pyqtSignal
    from electrum import platform as electrum_platform
    from electrum.gui.qml import qeapp

    class Daemon(QObject):
        walletLoaded = pyqtSignal()
        currentWallet = None
        daemon = None

    class JavaException(Exception):
        # pyjnius raises jnius.JavaException, a direct subclass of Exception (not of RuntimeError): a catch narrowed
        # to a built-in class lets it out of the slot
        pass

    class RaisingView:
        def performHapticFeedback(self, kind):
            log.append('pulse')
            raise JavaException('the vibrator is gone')

    hooked = []
    sys.excepthook = lambda kind, value, tb: hooked.append('%s: %s' % (kind.__name__, value))
    qeapp.QEDaemon.instance = Daemon()
    keep.append(qeapp.QEAppController(types.SimpleNamespace(), types.SimpleNamespace(plugins={})))
    records = []

    class Collect(logging.Handler):
        def emit(self, record):
            records.append([record.levelname, record.getMessage(),
                            str(record.exc_info[1]) if record.exc_info else None])

    keep[-1].logger.addHandler(Collect())
    # Android from here on (the controller was made as on the computer): the view and the constants the slot uses, and
    # what M3Theme asks (Android 15, edge-to-edge; the font scale through a stand-in activity)
    qeapp.jview = RaisingView()
    qeapp.jHfc = types.SimpleNamespace(VIRTUAL_KEY=1)
    qeapp.systemSdkVersion = 35
    qeapp.jpythonActivity = types.SimpleNamespace(getResources=lambda: types.SimpleNamespace(
        getConfiguration=lambda: types.SimpleNamespace(fontScale=1.0)))
    electrum_platform.is_android = lambda: True
    extra['logged'], extra['hooked'] = records, hooked
    ctx.setContextProperty('AppController', keep[-1])
# 'none': no AppController at all
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       'import QtTest\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)
w.requestActivate()
t0 = time.monotonic()
while time.monotonic() - t0 < 0.8:
    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
    time.sleep(0.005)
results = [json.loads(w.gesture(json.dumps(g))) for g in args['gestures']]
print('JSON ' + json.dumps(dict({'results': results, 'said': said}, **extra)), flush=True)
os._exit(0)
"""

_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    // what M3HelpButton opens: a stand-in window that notes its opening
    property Component helpDialog: Component {
        QtObject {
            property string heading
            property string text
            function open() { Log.note('help.open') }
        }
    }

    // a type built on the button with its own handler (as HomeTab.qml's HomeActionButton)
    component Sub: M3Button { onClicked: Log.note('sub') }

    Column {
        x: 20
        y: 20
        spacing: 24
        M3Button { id: b1; text: 'One'; onClicked: Log.note('b1') }
        M3IconButton { id: i1; iconName: 'help'; tooltip: 'Help'; onClicked: Log.note('i1') }
        M3Button { id: bOff; text: 'Off'; enabled: false; onClicked: Log.note('bOff') }
        M3IconButton { id: iOff; iconName: 'help'; enabled: false; onClicked: Log.note('iOff') }
        M3Button {
            id: bHold
            text: 'Hold'
            onClicked: Log.note('bHold')
            onPressAndHold: {
                Log.note('bHold.hold')
                AppController.haptic()
            }
        }
        Sub { id: sub; text: 'Sub'; onClicked: Log.note('inst') }
        M3HelpButton { id: help; heading: 'Heading'; helptext: 'Text' }
    }

    TestCase { id: tc; when: false; name: 'gestures' }
    function _ev(kind, phase, x, y) {
        var target = app.contentItem
        if (kind === 'mouse') {
            if (phase === 'press') tc.mousePress(target, x, y)
            else if (phase === 'move') tc.mouseMove(target, x, y)
            else tc.mouseRelease(target, x, y)
            return
        }
        var s = tc.touchEvent(target)
        if (phase === 'press') s.press(0, target, x, y)
        else if (phase === 'move') s.move(0, target, x, y)
        else s.release(0, target, x, y)
        s.commit()
    }
    // a pointer down in the middle of the button, `rest` ms there; with `away`, moved in 20 steps to an empty place
    // of the window right of the column and released there
    function _press(kind, item, rest, away) {
        var p = item.mapToItem(app.contentItem, item.width / 2, item.height / 2)
        _ev(kind, 'press', p.x, p.y)
        tc.wait(rest)
        var x = p.x, y = p.y
        if (away) {
            for (var i = 1; i <= 20; i++) {
                x = p.x + (330 - p.x) * i / 20
                y = p.y + (760 - p.y) * i / 20
                _ev(kind, 'move', x, y)
                tc.wait(8)
            }
        }
        _ev(kind, 'release', x, y)
    }
    // g: { on, shape: tap | double | hold | off | key, kind: touch | mouse }; what the log holds after it
    function gesture(json) {
        var g = JSON.parse(json)
        var item = { b1: b1, i1: i1, bOff: bOff, iOff: iOff, bHold: bHold, sub: sub, help: help }[g.on]
        tc.wait(300)  // (apart from the gesture before: no double click of the previous one)
        Log.clear()
        if (g.shape === 'tap')
            _press(g.kind, item, 20, false)
        else if (g.shape === 'double') {
            _press(g.kind, item, 20, false)
            tc.wait(300)
            _press(g.kind, item, 20, false)
        } else if (g.shape === 'hold')
            _press(g.kind, item, 1200, false)
        else if (g.shape === 'off')
            _press(g.kind, item, 20, true)
        else if (g.shape === 'key') {
            item.forceActiveFocus()
            tc.keyClick(Qt.Key_Space)
        }
        tc.wait(300)
        return Log.dump()
    }
}
"""

KINDS = ('touch', 'mouse')
_cache = {}


def _run(mode, gestures):
    """the scene under `mode` (recording | nohaptic | none | real); {'results': [log per gesture], 'said': [messages]};
    under 'real' also 'logged' (the controller's log records: level, message, exception) and 'hooked' (sys.excepthook)"""
    key = (mode, json.dumps(gestures))
    if key in _cache:
        return _cache[key]
    base = tempfile.mkdtemp(prefix='haptic-')
    try:
        scene = os.path.join(base, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = dict(gestures=gestures, path=base, mode=mode)
        proc = subprocess.run([sys.executable, '-c', _DRIVER, M3, scene, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=600, cwd=ROOT)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError('no result: rc=%s\n%s\n%s' % (proc.returncode, proc.stdout[-3000:], proc.stderr[-3000:]))
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    _cache[key] = out
    return out


def _logs(mode, gestures):
    out = _run(mode, gestures)
    return [(g['on'], g['shape'], g.get('kind')) for g in gestures], out['results'], out['said']


class TestPulse(unittest.TestCase):
    """an activation: one pulse, then the place's own action"""

    def test_a_tap_and_the_space_key(self):
        gestures = ([dict(on=on, shape='tap', kind=k) for on in ('b1', 'i1') for k in KINDS]
                    + [dict(on=on, shape='key') for on in ('b1', 'i1')])
        names, got, _said = _logs('recording', gestures)
        expected = [['haptic', 'b1'], ['haptic', 'b1'], ['haptic', 'i1'], ['haptic', 'i1'],
                    ['haptic', 'b1'], ['haptic', 'i1']]
        self.assertEqual(list(zip(names, got)), list(zip(names, expected)))

    def test_two_taps_two_pulses(self):
        gestures = [dict(on=on, shape='double', kind=k) for on in ('b1', 'i1') for k in KINDS]
        names, got, _said = _logs('recording', gestures)
        expected = [['haptic', 'b1', 'haptic', 'b1']] * 2 + [['haptic', 'i1', 'haptic', 'i1']] * 2
        self.assertEqual(list(zip(names, got)), list(zip(names, expected)))

    def test_a_long_press_without_a_hold_of_its_own_is_a_tap(self):
        gestures = [dict(on=on, shape='hold', kind=k) for on in ('b1', 'i1') for k in KINDS]
        names, got, _said = _logs('recording', gestures)
        expected = [['haptic', 'b1']] * 2 + [['haptic', 'i1']] * 2
        self.assertEqual(list(zip(names, got)), list(zip(names, expected)))

    def test_types_built_on_the_button(self):
        gestures = [dict(on=on, shape='tap', kind=k) for on in ('sub', 'help') for k in KINDS]
        names, got, _said = _logs('recording', gestures)
        # every level's handler runs: the button's pulse, the type's own, the place's
        expected = [['haptic', 'sub', 'inst']] * 2 + [['haptic', 'help.open']] * 2
        self.assertEqual(list(zip(names, got)), list(zip(names, expected)))


class TestSilent(unittest.TestCase):
    """no activation, no pulse"""

    def test_a_press_dragged_off(self):
        gestures = [dict(on=on, shape='off', kind=k) for on in ('b1', 'i1') for k in KINDS]
        names, got, _said = _logs('recording', gestures)
        self.assertEqual(list(zip(names, got)), list(zip(names, [[]] * 4)))

    def test_a_disabled_button(self):
        gestures = ([dict(on=on, shape='tap', kind=k) for on in ('bOff', 'iOff') for k in KINDS]
                    + [dict(on=on, shape='hold', kind='touch') for on in ('bOff', 'iOff')])
        names, got, _said = _logs('recording', gestures)
        self.assertEqual(list(zip(names, got)), list(zip(names, [[]] * 6)))


class TestHold(unittest.TestCase):
    """a place that handles press-and-hold and pulses there (HomeTab.qml's Receive and Send): one pulse, not two"""

    def test_a_handled_hold_gives_one_pulse(self):
        gestures = [dict(on='bHold', shape='hold', kind=k) for k in KINDS] + [
            dict(on='bHold', shape='tap', kind=k) for k in KINDS]
        names, got, _said = _logs('recording', gestures)
        expected = [['bHold.hold', 'haptic']] * 2 + [['haptic', 'bHold']] * 2
        self.assertEqual(list(zip(names, got)), list(zip(names, expected)))


class TestWithoutAppController(unittest.TestCase):
    """the scenes of the suite: no AppController, or one without haptic() — the place's action, and no message"""

    GESTURES = [dict(on=on, shape='tap', kind=k) for on in ('b1', 'i1', 'sub', 'help') for k in KINDS] + [
        dict(on=on, shape='key') for on in ('b1', 'i1')]
    EXPECTED = [['b1']] * 2 + [['i1']] * 2 + [['sub', 'inst']] * 2 + [['help.open']] * 2 + [['b1'], ['i1']]

    def test_the_action_runs(self):
        for mode in ('none', 'nohaptic'):
            with self.subTest(mode=mode):
                names, got, _said = _logs(mode, self.GESTURES)
                self.assertEqual(list(zip(names, got)), list(zip(names, self.EXPECTED)))

    def test_no_message(self):
        for mode in ('none', 'nohaptic', 'recording'):
            with self.subTest(mode=mode):
                _names, _got, said = _logs(mode, self.GESTURES)
                self.assertEqual(said, [])


class TestTheRealSlot(unittest.TestCase):
    """BR-601: the REAL AppController.haptic() as on Android, its view raising in performHapticFeedback (the stand-in
    notes 'pulse' in the gesture log, then raises): every tap still runs the place's action, nothing leaves the slot
    (sys.excepthook gets nothing), and the failure is logged once for the whole run, not once per tap"""

    GESTURES = [dict(on=on, shape='tap', kind=k) for on in ('b1', 'i1') for k in KINDS] + [
        dict(on=on, shape='key') for on in ('b1', 'i1')]

    def test_a_raising_view_does_not_stop_the_tap(self):
        names, got, _said = _logs('real', self.GESTURES)
        expected = [['pulse', 'b1'], ['pulse', 'b1'], ['pulse', 'i1'], ['pulse', 'i1'], ['pulse', 'b1'], ['pulse', 'i1']]
        self.assertEqual(list(zip(names, got)), list(zip(names, expected)))

    def test_nothing_leaves_the_slot_and_one_log_record(self):
        out = _run('real', self.GESTURES)
        self.assertEqual(out['hooked'], [])
        # six failing pulses above, one record: the stand-in's own exception, logged by the slot
        self.assertEqual(out['logged'], [['ERROR', 'haptic: the touch pulse failed (logged once per run)',
                                          'the vibrator is gone']])

    def test_no_message(self):
        _names, _got, said = _logs('real', self.GESTURES)
        self.assertEqual(said, [])


class TestTheSlotExists(unittest.TestCase):
    """BR-601: the buttons' guard (typeof AppController.haptic === 'function') stays silent when the slot is gone, so
    this cell names it: QEAppController's meta-object has the slot haptic(), no arguments, no result"""

    def test_the_controller_exposes_haptic(self):
        from PyQt6.QtCore import QMetaMethod
        from electrum.gui.qml.qeapp import QEAppController
        mo = QEAppController.staticMetaObject
        i = mo.indexOfMethod(b'haptic()')
        self.assertGreaterEqual(i, 0, 'QEAppController has no slot haptic()')
        m = mo.method(i)
        self.assertEqual((bytes(m.methodSignature()), m.methodType(), m.typeName()),
                         (b'haptic()', QMetaMethod.MethodType.Slot, 'void'))


if __name__ == '__main__':
    unittest.main()
