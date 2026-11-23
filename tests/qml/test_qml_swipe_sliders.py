"""Platurum, track swipe-guard-2 (BR-80): a vertical swipe that starts on a slider's track scrolls (where the window can
move) and never moves the slider; a tap on the track and a drag along it set the value as today.

Behaviour (real objects; the expected values are literals computed by hand from the brief and the fee tables, never
taken from the code under test): the three slider declarations the app has, through every kind of place they stand in
—
- the REAL `controls/M3FeePicker.qml` (Send confirmation, Bump fee, Cancel, CPFP: 5 places) over a REAL
  `TxFeeSlider` (qetxfinalizer.py) whose config is a REAL SimpleConfig in a directory of the cell, so the fee policy the
  slider's setter SAVES for later sends is read back from the config (`fee_policy.default`) and from the config file;
- the REAL `controls/M3SliderRow.qml` (Settings «Max lightning fees to pay», the multisig wizard's two sliders) with a
  backing value its moved() writes, as the consumers do;
- the REAL `SwapDialog.qml` (its local SwapSlider) over a stand-in swap helper that records what is written to its
  sliderPos.
Offscreen Qt in a subprocess with the app's Material style and Roboto; the gestures are real pointer events: touch
sequences of QtTest's TestCase (the path Qt for Android delivers a finger through).

The defect (measured on the base, see the track report): the window's Flickable takes a swipe away from the slider
under the finger only while it can move that way; at its top a swipe down, at its bottom a swipe up, and any swipe
while the content fits, stayed with the slider, and Qt set the slider to the point where the finger was released and
emitted moved: the fee rate (and the saved fee policy), the Lightning fee limit, the swap amount changed.

- TestFeePickerSwipe: each scale (x1 = 100 % with the phone at 1.0, x3 = 150 % x 2.0: the «Text size» setting is
  stored in the cell's config and every class asserts the theme's m3.textScale), each window kind (the Settings
  tab's: always interactive; the dialogs': interactive while the content is taller) and each position the window can
  stand in (at its top, at its bottom, content that fits): a swipe of +20, -20, +300 and -300 px, the finger put down
  quickly or held first (a long touch), started on the fee slider's track at the place of position 1: the slider stays
  at position 5 (the default policy «eta:2»), the finalizer's sliderPos stays 5, it saved nothing, and the policy in the
  config and in the config file stays «eta:2». Where the window can move that way it moved, where it cannot it stayed
  (the state is produced and asserted for every gesture).
- TestSliderRowSwipe, TestSwapSliderSwipe: the same swipes on M3SliderRow (backing value 2 of 0..10, started at 8) and
  on the swap slider (sliderPos 0 of -1000..1000, started at 0.8 of its track's width): nothing written, the value as
  it was. The swap slider in a tall window (fits) and in one as low as it can be with the slider in view (it scrolls:
  at its top, at its bottom).
- TestTapAndDragStillSet: a tap on the track sets the value at the finger as today (fee: position 1, «eta:144» saved
  once; row: 8), so does a long tap, a tap whose finger moves less than startDragDistance, a drag along the track, and
  a drag that goes along the track first and then up or down. The swap slider (TestSwapSliderSwipe): from the range's
  left end (-1000), a tap at the middle of the track and a drag along it to the middle (also one that goes down after)
  write 0 (the middle of a symmetric range, whatever the handle's size), the tap once.
- TestAfterASwipe: after a vertical swipe (the one the slider keeps, the one the window takes) a keyboard step and a
  tap on the same slider act as without the swipe (the guard's decision is cleared once the release is handled).
- TestDiagonalInOneMove: a first move past startDragDistance on both axes at once: the farther axis decides.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

_SCRIPT = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[4])
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

m3dir, scene, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))

import electrum.util
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetxfinalizer import FeeSlider, TxFeeSlider
from electrum.gui.qml.qeswaphelper import QESwapHelper
from electrum.logging import get_logger


class Dummy(QObject):
    pass


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['phone']
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False


class Fx(QObject):  # what M3Amount reads (fiat off)
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return ''
    @pyqtSlot('QVariant', int, result=str)
    def fiatValueHistoric(self, v, t): return ''
    @pyqtSlot(int, result=bool)
    def isRecent(self, t): return True


class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._fx = Fx()
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx


class Finalizer(TxFeeSlider):
    """the real TxFeeSlider (sliderPos setter, save_config, the FeePolicy) over the cell's config; update() (the
    finalizers' own recompute) only counts"""
    _logger = get_logger(__name__)
    saves = 0

    def save_config(self):
        Finalizer.saves += 1
        super().save_config()

    def update(self):
        pass


qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(FeeSlider, 'org.electrum', 1, 0, 'FeeSlider')
qmlRegisterType(QESwapHelper, 'org.electrum', 1, 0, 'SwapHelper')
sc = SimpleConfig({'electrum_path': args['path']})
sc.set_key('qml_m3_text_scale', args['setting'], save=True)  # the "Text size" setting, stored as the user stores it
config = QEConfig(sc)
finalizer = Finalizer()
finalizer._config = sc
finalizer.read_config()
engine = QQmlEngine()
ctx = engine.rootContext()
objs = [config, AppController(), finalizer, Daemon()]
ctx.setContextProperty('Config', objs[0])
ctx.setContextProperty('AppController', objs[1])
ctx.setContextProperty('txFinalizer', objs[2])
ctx.setContextProperty('Daemon', objs[3])
ctx.setContextProperty('FixedFont', QFont('Roboto'))
ctx.setContextProperty('UI_UNIT_NAME', {'FEERATE_SAT_PER_VB': electrum.util.UI_UNIT_NAME_FEERATE_SAT_PER_VB,
                                        'FIXED_SAT': electrum.util.UI_UNIT_NAME_FIXED_SAT})
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       'import QtTest\nimport org.electrum 1.0\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)
t0 = time.monotonic()
while time.monotonic() - t0 < 0.5:
    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
    time.sleep(0.005)


def on_disk():
    path = os.path.join(args['path'], 'config')
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return json.load(f).get('fee_policy', {}).get('default')  # (the key 'fee_policy.default' is stored nested)


results = []
for g in args['gestures']:
    if g.get('reset'):  # the policy of a new config and the finalizer read from it, before each fee gesture
        sc.FEE_POLICY = 'eta:2'
        finalizer.read_config()
        Finalizer.saves = 0
        app.processEvents()
    r = json.loads(w.gesture(json.dumps(g)))
    r['saves'] = Finalizer.saves
    r['sliderPos'] = finalizer.sliderPos
    r['policy'] = sc.FEE_POLICY
    r['onDisk'] = on_disk()
    results.append(r)
print('JSON ' + json.dumps({'results': results}), flush=True)
os._exit(0)
'''

# the gesture every scene includes: a press at (x0, y0), a hold of `hold` ms (a long touch), then 20 moves (or `steps`)
# along each of the legs of `path` ([[dx, dy], ...], each leg relative to the end of the one before), a release at the
# end
_DRAG = r'''
    TestCase { id: tc; when: false; name: 'gestures' }
    function _drag(x0, y0, path, hold, steps) {
        var target = app.contentItem
        var s = tc.touchEvent(target)
        s.press(0, target, x0, y0); s.commit()
        if (hold > 0)
            tc.wait(hold)
        var x = x0, y = y0
        for (var leg = 0; leg < path.length; leg++) {
            steps = steps || 20
            var bx = x, by = y
            for (var i = 1; i <= steps; i++) {
                tc.wait(8)
                x = bx + path[leg][0] * i / steps
                y = by + path[leg][1] * i / steps
                s = tc.touchEvent(target); s.move(0, target, x, y); s.commit()
            }
        }
        s = tc.touchEvent(target); s.release(0, target, x, y); s.commit()
        tc.wait(200)
    }
    function _state(fl, maxY) {
        return !fl.interactive || maxY === 0 ? 'fits' : fl.contentY === 0 ? 'top'
             : Math.abs(fl.contentY - maxY) < 0.5 ? 'bottom' : 'middle'
    }
    // the point of the track at `pos` of the slider's range (0..1)
    function _onTrack(slider, pos) {
        return slider.mapToItem(app.contentItem, slider.leftPadding + slider.availableWidth * pos, slider.height / 2)
    }
    function _find(item, pred) {
        if (!item)
            return null
        if (pred(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = _find(kids[i], pred)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item)
            return _find(item.contentItem, pred)
        return null
    }
    function _slider(item) {
        return _find(item, function (it) { return it.snapMode !== undefined && it.stepSize !== undefined
                                                  && it.visualPosition !== undefined })
    }
    // g.after: what the gesture is followed by on the same slider — 'key' (the slider gets the keyboard focus, one
    // Left arrow), 'tap' (a tap at g.tapAt of the track, or where the gesture started); the answer: the value between
    function _after(slider, g) {
        var between = slider.value
        if (g.after === 'key') {
            slider.forceActiveFocus()
            tc.wait(20)
            tc.keyClick(Qt.Key_Left)
            tc.wait(100)
        } else if (g.after === 'tap') {
            var q = _onTrack(slider, g.tapAt !== undefined ? g.tapAt : g.pos)
            _drag(q.x, q.y, [], 0)
        }
        return between
    }
'''

# the fee picker and the slider row in a Flickable: %KIND% 'settings' (always interactive, as SettingsTab) or 'dialog'
# (interactive while the content is taller, as the dialogs and wizard pages); %PADTOP% / %PADBOTTOM% put the slider at
# the window's top or bottom end; one of the two is visible at a time (`show`)
_SLIDERS = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 740
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property QtObject m3: M3Theme {}
    Flickable {
        id: fl
        anchors.fill: parent
        contentHeight: col.implicitHeight
        interactive: '%KIND%' === 'dialog' ? height < contentHeight : true
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        ColumnLayout {
            id: col
            x: 16
            width: parent.width - 32
            spacing: 0
            Item { Layout.fillWidth: true; Layout.preferredHeight: %PADTOP% }
            M3FeePicker { id: fee; Layout.fillWidth: true; finalizer: txFinalizer; showTxInfo: false }
            M3SliderRow {
                id: row
                property int backing: 2
                property int n: 0
                headline: 'Max lightning fees to pay'
                from: 0
                to: 10
                stepSize: 1
                snapMode: Slider.SnapAlways
                value: backing
                onMoved: (v) => { backing = Math.round(v); n++ }
            }
            Item { Layout.fillWidth: true; Layout.preferredHeight: %PADBOTTOM% }
        }
    }
%DRAG%
    // g: { show: fee|row, at: top|bottom|fits, pos (0..1 of the track), path, hold }
    function gesture(json) {
        var g = JSON.parse(json)
        fee.visible = g.show === 'fee'
        row.visible = g.show === 'row'
        row.backing = 2
        row.n = 0
        tc.wait(50)
        var maxY = Math.max(0, fl.contentHeight - fl.height)
        fl.contentY = g.at === 'bottom' ? maxY : 0
        tc.wait(50)
        var slider = _slider(g.show === 'fee' ? fee : row)
        var p = _onTrack(slider, g.pos)
        if (g.leg !== undefined)  // one leg: [a fraction of the track, px up or down]
            g.path = [[g.leg[0] * slider.availableWidth, g.leg[1]]]
        var state = _state(fl, maxY)
        var y0 = fl.contentY
        var before = { value: slider.value, backing: row.backing }
        _drag(p.x, p.y, g.path, g.hold, g.steps)
        var moved = fl.contentY - y0
        var between = _after(slider, g)
        return JSON.stringify({ before: before, value: slider.value, backing: row.backing, n: row.n,
                                state: state, moved: moved, drag: Qt.styleHints.startDragDistance,
                                inView: p.y > 0 && p.y < fl.height, textScale: m3.textScale, between: between,
                                path: g.path })
    }
}
'''

# the real SwapDialog over a stand-in helper; %HEIGHT% makes its content fit (a tall window) or scroll
_SWAP = r'''
ApplicationWindow {
    id: app
    width: 360
    height: %HEIGHT%
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property QtObject m3: M3Theme {}
    QtObject {
        id: helper
        property int state: SwapHelper.ServiceReady
        property real rangeMin: -1000
        property real rangeMax: 1000
        property real leftVoid: 0
        property real rightVoid: 0
        property real sliderPos: 0
        property int writes: 0
        onSliderPosChanged: writes++
        property bool isReverse: false
        property bool valid: true
        property bool canCancel: false
        property string userinfo: 'Swap'
        property int tosend: 1000
        property int toreceive: 900
        property int serverMiningfee: 50
        property string serverfeeperc: '0.5%'
        property int miningfee: 50
        property var availableSwapServers: ({ count: 0 })
        function isNostr() { return false }
        function executeSwap() {}
        function cancelNormalSwap() {}
        function setReadyState() {}
    }
    SwapDialog { id: dialog; swaphelper: helper; Component.onCompleted: open() }
%DRAG%
    function _flick() {
        return _find(dialog.contentItem, function (it) { return it.contentY !== undefined && it.boundsBehavior !== undefined })
    }
    function gesture(json) {
        var g = JSON.parse(json)
        var fl = _flick()
        var slider = _slider(dialog.contentItem)
        helper.sliderPos = g.start !== undefined ? g.start : 0
        slider.value = helper.sliderPos
        helper.writes = 0
        tc.wait(50)
        // a window as low as it can be with the slider still in view at the dialog's top (or bottom), so that the
        // content scrolls: the dialog's list shows the slider and 4 px more
        if (g.at !== 'fits') {
            var y = slider.mapToItem(fl.contentItem, 0, 0).y
            var wanted = g.at === 'top' ? y + slider.height + 4 : fl.contentHeight - y + 4
            app.height = app.height + (wanted - fl.height)
            tc.wait(100)
        }
        var maxY = Math.max(0, fl.contentHeight - fl.height)
        fl.contentY = g.at === 'bottom' ? maxY : 0
        tc.wait(50)
        var p = _onTrack(slider, g.pos)
        if (g.along !== undefined)  // a leg along the track (a fraction of it), then up or down
            g.path = [[g.along * slider.availableWidth, 0]].concat(g.then ? [[0, g.then]] : [])
        var state = _state(fl, maxY)
        var y0 = fl.contentY
        var before = { value: slider.value, sliderPos: helper.sliderPos }
        var flTop = fl.mapToItem(app.contentItem, 0, 0).y
        _drag(p.x, p.y, g.path, g.hold)
        var moved = fl.contentY - y0
        var between = _after(slider, g)
        return JSON.stringify({ before: before, value: slider.value, swapPos: helper.sliderPos, writes: helper.writes,
                                window: app.height,
                                state: state, moved: moved, drag: Qt.styleHints.startDragDistance,
                                inView: p.y > flTop && p.y < flTop + fl.height, textScale: m3.textScale,
                                between: between })
    }
}
'''

SCALES = {'x1': (100, 1.0), 'x3': (150, 2.0)}  # the brief: x1 and x3 (150 % x 2.0, as test_qml_icon_themes)
TEXT_SCALE = {'x1': 1, 'x3': 3}  # m3.textScale of each: the setting times the phone's scale (by hand)
PAD = 3000  # room that makes the window scrollable past the slider (px)
EDGE = 400  # room between the slider and the window's end it stands at: a long swipe ends inside the window (px)
# the swipes of the brief (px, up is negative) and the touch: put down and moved at once, or held first
SWIPES = [(dy, hold) for dy in (20, -20, 300, -300) for hold in (0, 700)]


def run(scene, setting, phone, gestures, **subst):
    text = scene.replace('%DRAG%', _DRAG)
    for k, v in subst.items():
        text = text.replace('%' + k + '%', str(v))
    base = tempfile.mkdtemp(prefix='electrum-unittest-swipe-sliders-')
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': setting, 'phone': phone, 'gestures': gestures, 'path': base}
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=900, cwd=ROOT)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    warnings = [x for x in proc.stderr.splitlines() if 'qml' in x.lower() and ('error' in x.lower() or 'unable' in x.lower()
                                                                               or 'typeerror' in x.lower())]
    if warnings:
        raise AssertionError('QML warnings: ' + '\n'.join(warnings[:10]))
    return out['results']


def run_sliders(scale, kind, at, gestures):
    setting, phone = SCALES[scale]
    pads = {'top': (EDGE, PAD), 'bottom': (PAD, EDGE), 'fits': (EDGE - 100, 0)}[at]
    return run(_SLIDERS, setting, phone, [dict(g, at=at, reset=True) for g in gestures], KIND=kind, PADTOP=pads[0],
               PADBOTTOM=pads[1])


def run_swap(scale, height, gestures):
    setting, phone = SCALES[scale]
    return run(_SWAP, setting, phone, gestures, HEIGHT=height)


def _can_move(kind, at, dy):
    """where the window can move that way: from its top up (the content comes up), from its bottom down"""
    return (at == 'top' and dy < 0) or (at == 'bottom' and dy > 0)


# The fee table (fee_policy.py FEE_ETA_TARGETS, read by hand): positions 0..6 are 1008, 144, 25, 10, 5, 2, 1 blocks.
# A new config's policy is «eta:2» (simple_config.py FEE_POLICY default) = position 5. The track's place of position 1
# is 1/6 of its width.
FEE_START = 1 / 6
FEE_UNCHANGED = {'value': 5, 'sliderPos': 5, 'saves': 0, 'policy': 'eta:2', 'onDisk': 'eta:2'}  # (the reset wrote it)
FEE_TAPPED = {'value': 1, 'sliderPos': 1, 'saves': 1, 'policy': 'eta:144', 'onDisk': 'eta:144'}
ROW_START = 0.8  # of 0..10: 8


def _swipe(path_dy, hold, pos, show=None):
    g = {'pos': pos, 'path': [[0, path_dy]], 'hold': hold, 'dy': path_dy}
    if show:
        g['show'] = show
    return g


class _SliderScenes(unittest.TestCase):
    SCENES = [(scale, kind, at) for scale in SCALES for kind in ('settings', 'dialog') for at in ('top', 'bottom', 'fits')]
    SHOW = ''
    START = 0.0

    @classmethod
    def setUpClass(cls):
        gestures = [_swipe(dy, hold, cls.START, cls.SHOW) for dy, hold in SWIPES]
        with ThreadPoolExecutor(max_workers=len(cls.SCENES)) as pool:  # one subprocess per scene, side by side
            futures = {s: pool.submit(run_sliders, s[0], s[1], s[2], gestures) for s in cls.SCENES}
            cls.results = {s: (gestures, f.result()) for s, f in futures.items()}

    def _each(self):
        return [(scale, kind, at, g, r) for (scale, kind, at), (gestures, results) in self.results.items()
                for g, r in zip(gestures, results)]

    def _window(self, scale, kind, at, g, r):
        # the state is produced: the text at the scale's size, the window stands where the scene put it, the finger
        # starts on the slider in view
        self.assertEqual(r['textScale'], TEXT_SCALE[scale])
        expected_state = 'fits' if at == 'fits' else at
        self.assertEqual(r['state'], expected_state)
        self.assertTrue(r['inView'])
        self.assertGreater(abs(g['dy']), r['drag'])
        if _can_move(kind, at, g['dy']):
            self.assertNotEqual(r['moved'], 0)
        else:
            self.assertEqual(r['moved'], 0)


class TestFeePickerSwipe(_SliderScenes):
    SHOW = 'fee'
    START = FEE_START

    def test_a_vertical_swipe_writes_no_fee(self):
        for scale, kind, at, g, r in self._each():
            with self.subTest(scale=scale, kind=kind, at=at, dy=g['dy'], hold=g['hold']):
                self._window(scale, kind, at, g, r)
                self.assertEqual(r['before']['value'], 5)
                self.assertEqual({k: r[k] for k in FEE_UNCHANGED}, FEE_UNCHANGED)


class TestSliderRowSwipe(_SliderScenes):
    SHOW = 'row'
    START = ROW_START

    def test_a_vertical_swipe_emits_no_moved(self):
        for scale, kind, at, g, r in self._each():
            with self.subTest(scale=scale, kind=kind, at=at, dy=g['dy'], hold=g['hold']):
                self._window(scale, kind, at, g, r)
                self.assertEqual(r['before'], {'value': 2, 'backing': 2})
                self.assertEqual((r['value'], r['backing'], r['n']), (2, 2, 0))


class TestSwapSliderSwipe(unittest.TestCase):
    """the real SwapDialog: a tall window (its content fits) and a low one (it scrolls: at its top and its bottom; the
    scene makes it as low as it can be with the slider in view)"""
    SWAP_START = 0.8  # of the track's width, from its left end (far from the handle at the zero, the track's middle)
    # a tap and a drag along the track as today: the handle starts at the range's left end (-1000) and the finger
    # ends at the middle of the track, which is the zero of the symmetric range whatever the handle's size: 0 written
    TAPS = [{'name': 'tap', 'start': -1000, 'pos': 0.5, 'path': [], 'hold': 0},
            {'name': 'drag along', 'start': -1000, 'pos': 0.1, 'along': 0.4, 'then': 0, 'path': [], 'hold': 0},
            {'name': 'along, then down', 'start': -1000, 'pos': 0.1, 'along': 0.4, 'then': 120, 'path': [], 'hold': 0}]

    @classmethod
    def setUpClass(cls):
        fits = [dict(_swipe(dy, hold, cls.SWAP_START), at='fits') for dy, hold in SWIPES]
        scrolls = [dict(_swipe(dy, hold, cls.SWAP_START), at=at) for at in ('top', 'bottom') for dy, hold in SWIPES]
        taps = [dict(t, at='fits') for t in cls.TAPS]
        scenes = [(scale, height, gestures) for scale in SCALES
                  for height, gestures in ((2400, fits), (800, scrolls), (2400, taps))]
        with ThreadPoolExecutor(max_workers=len(scenes)) as pool:
            futures = [(s, pool.submit(run_swap, *s)) for s in scenes]
            cls.results = [(s, f.result()) for s, f in futures]

    def test_a_tap_and_a_drag_along_write_as_today(self):
        for (scale, height, gestures), results in self.results:
            for g, r in zip(gestures, results):
                if 'name' not in g:
                    continue  # (the swipes: the test below)
                with self.subTest(scale=scale, gesture=g['name']):
                    self.assertEqual((r['textScale'], r['state']), (TEXT_SCALE[scale], 'fits'))
                    self.assertEqual(r['before'], {'value': -1000, 'sliderPos': -1000})
                    self.assertEqual((r['value'], r['swapPos']), (0, 0))
                    if g['name'] == 'tap':
                        self.assertEqual(r['writes'], 1)

    def test_a_vertical_swipe_writes_no_swap_amount(self):
        for (scale, height, gestures), results in self.results:
            for g, r in zip(gestures, results):
                if 'name' in g:
                    continue  # (the taps and drags along: the test above)
                with self.subTest(scale=scale, height=height, at=g['at'], dy=g['dy'], hold=g['hold']):
                    self.assertEqual((r['textScale'], r['state']), (TEXT_SCALE[scale], g['at']))
                    self.assertTrue(r['inView'])
                    self.assertGreater(abs(g['dy']), r['drag'])
                    self.assertEqual(r['moved'] != 0, _can_move('dialog', g['at'], g['dy']))
                    self.assertEqual(r['before'], {'value': 0, 'sliderPos': 0})
                    self.assertEqual((r['value'], r['swapPos'], r['writes']), (0, 0, 0))


class TestTapAndDragStillSet(unittest.TestCase):
    """the window where the defect lives (content that fits, the dialogs' kind) and the Settings kind at its top"""

    @classmethod
    def setUpClass(cls):
        def gestures(show, start):
            back = 5 / 6 if show == 'fee' else 0.2  # where a drag along the track starts (fee 5, row 2)
            return [
                {'show': show, 'pos': start, 'path': [], 'hold': 0, 'name': 'tap'},
                {'show': show, 'pos': start, 'path': [], 'hold': 700, 'name': 'long tap'},
                {'show': show, 'pos': start, 'path': [[3, 6]], 'hold': 0, 'name': 'tap that moves a little'},
                # along the track from the current value to the start's place, then up or down
                {'show': show, 'pos': back, 'path': 'along', 'hold': 0, 'name': 'drag along'},
                {'show': show, 'pos': back, 'path': 'along+down', 'hold': 0, 'name': 'along, then down'},
                {'show': show, 'pos': back, 'path': 'along+up', 'hold': 0, 'name': 'along, then up'},
            ]
        cls.scenes = [(scale, kind, at, show) for scale in SCALES for kind, at in (('dialog', 'fits'), ('settings', 'top'))
                      for show in ('fee', 'row')]
        cls.planned = {}
        for scale, kind, at, show in cls.scenes:
            start = FEE_START if show == 'fee' else ROW_START
            cls.planned[(scale, kind, at, show)] = gestures(show, start)
        with ThreadPoolExecutor(max_workers=len(cls.scenes)) as pool:
            futures = {s: pool.submit(cls._play, s, cls.planned[s]) for s in cls.scenes}
            cls.results = {s: f.result() for s, f in futures.items()}

    @staticmethod
    def _play(scene, gestures):
        scale, kind, at, show = scene
        setting, phone = SCALES[scale]
        resolved = []
        for g in gestures:
            g = dict(g)
            if isinstance(g['path'], str):
                start = FEE_START if show == 'fee' else ROW_START
                # the leg along the track is given as a fraction of the track and resolved in the scene's px below
                g['along'] = start - g['pos']
                g['then'] = {'along': 0, 'along+down': 120, 'along+up': -120}[g['path']]
            resolved.append(g)
        return run(_SLIDERS.replace('var p = _onTrack(slider, g.pos)',
                                    'var p = _onTrack(slider, g.pos)\n'
                                    '        if (g.along !== undefined) g.path = [[g.along * slider.availableWidth, 0]]'
                                    '.concat(g.then ? [[0, g.then]] : [])'),
                   setting, phone, [dict(g, at=at, reset=True) for g in resolved], KIND=kind,
                   PADTOP={'top': EDGE, 'fits': EDGE - 100}[at], PADBOTTOM={'top': PAD, 'fits': 0}[at])

    def test_taps_and_drags_along_set_the_value(self):
        for scene, results in self.results.items():
            scale, kind, at, show = scene
            for g, r in zip(self.planned[scene], results):
                with self.subTest(scale=scale, kind=kind, at=at, show=show, gesture=g['name']):
                    self.assertEqual(r['textScale'], TEXT_SCALE[scale])
                    tap = 'tap' in g['name']
                    if show == 'fee':
                        self.assertEqual(r['before']['value'], 5)
                        # (a drag writes each position it passes: the saves are counted for the taps only)
                        keys = FEE_TAPPED if tap else [k for k in FEE_TAPPED if k != 'saves']
                        self.assertEqual({k: r[k] for k in keys}, {k: FEE_TAPPED[k] for k in keys})
                    else:
                        self.assertEqual(r['before'], {'value': 2, 'backing': 2})
                        self.assertEqual((r['value'], r['backing']), (8, 8))
                        if tap:
                            self.assertEqual(r['n'], 1)


# a keyboard step from the start values: Qt's Slider takes the Left arrow as decrease(), one stepSize down (0.1 where
# the slider sets no stepSize, as the swap slider): fee position 5 -> 4 = 5 blocks («eta:5», saved once), row 2 -> 1
# (moved once), swap 0 -> -0.1 (written once)
FEE_KEY = {'value': 4, 'sliderPos': 4, 'saves': 1, 'policy': 'eta:5', 'onDisk': 'eta:5'}


class TestAfterASwipe(unittest.TestCase):
    """The guard's decision belongs to the gesture it saw (review findings A-F2, B-F1, B-F3). After a vertical swipe on
    a slider — one the slider keeps (content that fits, a swipe down) and one the window takes (Settings at its top, a
    swipe up) — the next keyboard step on the same slider moves it and is passed on as without the swipe (the fee
    saved, the row's moved, the swap's position written), and the next tap sets the value at the finger."""
    SCENES = [('dialog', 'fits', 20), ('settings', 'top', -20)]

    @classmethod
    def setUpClass(cls):
        cls.planned = {}
        for scale in SCALES:
            for kind, at, dy in cls.SCENES:
                cls.planned[(scale, kind, at)] = [dict(_swipe(dy, 0, start, show), after=after)
                                                  for show, start in (('fee', FEE_START), ('row', ROW_START))
                                                  for after in ('key', 'tap')]
        # the swap slider in a window where its content fits: from 0 a keyboard step; from the range's left end a
        # tap at the middle of the track (the zero of the symmetric range, as TestSwapSliderSwipe's tap)
        swipe = _swipe(20, 0, TestSwapSliderSwipe.SWAP_START)
        cls.swap_planned = [dict(swipe, at='fits', start=0, after='key'),
                            dict(swipe, at='fits', start=-1000, after='tap', tapAt=0.5)]
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = {s: pool.submit(run_sliders, s[0], s[1], s[2], g) for s, g in cls.planned.items()}
            swaps = {scale: pool.submit(run_swap, scale, 2400, cls.swap_planned) for scale in SCALES}
            cls.results = {s: f.result() for s, f in futures.items()}
            cls.swap = {scale: f.result() for scale, f in swaps.items()}

    def test_a_keyboard_step_and_a_tap_after_a_swipe_act_as_without_it(self):
        for (scale, kind, at), results in self.results.items():
            for g, r in zip(self.planned[(scale, kind, at)], results):
                with self.subTest(scale=scale, kind=kind, at=at, show=g['show'], after=g['after']):
                    self.assertEqual((r['textScale'], r['state'], r['inView']), (TEXT_SCALE[scale], at, True))
                    self.assertGreater(abs(g['dy']), r['drag'])
                    self.assertEqual(r['moved'] != 0, _can_move(kind, at, g['dy']), r['moved'])
                    if g['show'] == 'fee':
                        self.assertEqual(r['between'], 5)  # (the swipe changed nothing)
                        want = FEE_KEY if g['after'] == 'key' else FEE_TAPPED
                        self.assertEqual({k: r[k] for k in want}, want)
                    else:
                        self.assertEqual(r['between'], 2)
                        self.assertEqual((r['value'], r['backing'], r['n']),
                                         (1, 1, 1) if g['after'] == 'key' else (8, 8, 1))
        for scale, results in self.swap.items():
            for g, r in zip(self.swap_planned, results):
                with self.subTest(scale=scale, show='swap', after=g['after']):
                    self.assertEqual((r['textScale'], r['state'], r['inView'], r['moved']),
                                     (TEXT_SCALE[scale], 'fits', True, 0))
                    self.assertEqual(r['between'], g['start'])
                    self.assertEqual((r['value'], r['swapPos'], r['writes']),
                                     (-0.1, -0.1, 1) if g['after'] == 'key' else (0, 0, 1))


class TestDiagonalInOneMove(unittest.TestCase):
    """The axis rule's «on the same move the farther one» (review finding B-F4): the finger's first move passes
    startDragDistance on BOTH axes at once (one move of the touch, content that fits). Farther up or down than
    sideways (16 px sideways, 60 px down): vertical, the slider keeps its value. Farther sideways (along the track
    from the current value to the start's place, 16 px down): a drag along the track, the value set at the finger."""

    @classmethod
    def setUpClass(cls):
        cls.planned = []
        for show, start, back in (('fee', FEE_START, 5 / 6), ('row', ROW_START, 0.2)):
            cls.planned += [{'show': show, 'pos': start, 'path': [[16, 60]], 'steps': 1, 'hold': 0, 'name': 'steeper'},
                            {'show': show, 'pos': back, 'leg': [start - back, 16], 'path': [], 'steps': 1, 'hold': 0,
                             'name': 'flatter'}]
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {scale: pool.submit(run_sliders, scale, 'dialog', 'fits', cls.planned) for scale in SCALES}
            cls.results = {scale: f.result() for scale, f in futures.items()}

    def test_the_farther_axis_of_the_first_move_wins(self):
        for scale, results in self.results.items():
            for g, r in zip(self.planned, results):
                with self.subTest(scale=scale, show=g['show'], gesture=g['name']):
                    self.assertEqual((r['textScale'], r['state'], r['inView'], r['moved']),
                                     (TEXT_SCALE[scale], 'fits', True, 0))
                    [(dx, dy)] = r['path']  # the one move, in px
                    self.assertGreater(min(abs(dx), abs(dy)), r['drag'])
                    self.assertEqual(abs(dy) > abs(dx), g['name'] == 'steeper', (dx, dy))
                    if g['show'] == 'fee' and g['name'] == 'steeper':
                        self.assertEqual({k: r[k] for k in FEE_UNCHANGED}, FEE_UNCHANGED)
                    elif g['show'] == 'fee':
                        # (a drag writes each position it passes: the saves are counted for the taps only)
                        want = {k: FEE_TAPPED[k] for k in FEE_TAPPED if k != 'saves'}
                        self.assertEqual({k: r[k] for k in want}, want)
                    elif g['name'] == 'steeper':
                        self.assertEqual((r['value'], r['backing'], r['n']), (2, 2, 0))
                    else:
                        self.assertEqual((r['value'], r['backing']), (8, 8))


if __name__ == '__main__':
    unittest.main()
