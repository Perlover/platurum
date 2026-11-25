"""Platurum, light-lane batch swipe-fields (BR-152): a vertical swipe that starts on the node-search field while its pale
completion shows takes nothing, and one that starts on a QR code (M3QRImage) toggles nothing and emits no clicked; a tap
does what it does today.

The places: controls/M3TextField.qml — the tap on the field that takes the pale completion (BR-57: OpenChannelDialog's
node search, completionAccepted → the first node) and the arrow at its right edge; controls/M3QRImage.qml — its one
tap area: the QR ↔ text toggle (ReceivePage, enableToggleText) and clicked() for its other users (the 2FA window's QR,
ShowConfirmOTP, copies the secret on clicked; ShareDialog, ExportTxDialog). Behaviour only (no product file is read as
text); offscreen Qt in a subprocess with the app's Material style; the real M3TextField and M3QRImage (the app's own
QR image provider) inside a Flickable (StopAtBounds) as the dialogs and pages hold them; the gestures are the real
pointer events of test_qml_swipe_open_delegates (QtTest touch sequences and mouse drags). The expected values are
literals written here by hand: the field's typed text and its cursor, what a tap records.

The defect (the base product): the window's Flickable takes a swipe from the item under the finger only while it can
move that way; at its top a swipe down, at its bottom a swipe up, and any swipe while the content fits stay with the
item, and a MouseArea emits clicked when the finger is released inside it.

- TestCompletionField: the field with a completion and the typed text, the window fitting, at its top and at its
  bottom: swipes of +20, -20, +300, -300 px (touch quick and slow, mouse), a slide inside the field up and down, a
  finger that goes out and comes back — started on the typed text and on the arrow — take nothing and leave the field
  as it was (its text, its cursor at the end, its focus, the hint drawn); after each, a tap on the field takes the
  completion once (the field is never left dead). A tap (touch, mouse) on the typed text, on the pale part, on the empty
  part and on the arrow takes it once, and so does a tap whose finger moves 8 px up or down on the way (less than
  Qt's drag distance, asserted); the Search key emits accepted once (BR-57 unchanged).
- TestMovedUnderAStillFinger: the field, its arrow and each QR moved by 15 px under a finger that rests on it (the
  window scrolled), lifted where it is or after a 1 px move: the lift is a tap (takes the completion, toggles, clicks),
  and so is the next tap — the swipe is told by the finger's own movement in the window, not by the control's.
- TestSidewaysFinger: on the field, its arrow and each QR, a finger that moves 20 px sideways, straight or with 14 px
  up or down on the way (farther than the drag distance, less than sideways), is a tap.
- TestQRImage: a toggling QR (enableToggleText, ReceivePage) and a clicking QR (onClicked, the 2FA window): the same
  swipes, slides and out-and-back fingers toggle nothing and emit no clicked; a tap toggles (or clicks) once; after each
  gesture a tap toggles (clicks) once; a tap whose finger moves 8 px on the way toggles (clicks) once. The toggling QR
  is scaled (0.5, ReceivePage's fit): the swipe is told in the window's pixels, so on it too an 8 px move is a tap (the
  QR's own, scaled-down coordinates would make the same move larger than the drag distance).
- TestPlainFieldUnchanged: a plain M3TextField (no completion), a tap places the cursor where it lands, and so does a
  tap after a swipe — the guard acts only while the completion is drawn (no tap area at all otherwise).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from .test_qml_swipe_open_delegates import _GESTURES
from .test_qml_swipe_open_rows import SWIPES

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
from electrum.gui.qml.qeqr import QEQRImageProvider, QEQRImageProviderHelper


class Dummy(QObject):
    pass


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot()
    def haptic(self): pass
    @pyqtSlot(result=bool)
    def isMaxBrightnessOnQrDisplayEnabled(self): return False
    @pyqtSlot()
    def setMaxScreenBrightness(self): pass
    @pyqtSlot()
    def resetScreenBrightness(self): pass


said = []
qInstallMessageHandler(lambda _type, _context, text: said.append(text))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
sc = SimpleConfig({'electrum_path': args['path']})
config = QEConfig(sc)
engine = QQmlEngine()
qr_ip = QEQRImageProvider(240)
engine.addImageProvider('qrgen', qr_ip)
ctx = engine.rootContext()
keep = [config, AppController(), QEQRImageProviderHelper(240)]
for name, o in zip(('Config', 'AppController', 'QRIP'), keep):
    ctx.setContextProperty(name, o)
ctx.setContextProperty('FixedFont', QFont('Roboto'))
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
w.requestActivate()
t0 = time.monotonic()
while time.monotonic() - t0 < 0.8:
    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
    time.sleep(0.005)
results = [json.loads(getattr(w, g['fn'])(json.dumps(g))) for g in args['gestures']]
print('JSON ' + json.dumps({'results': results, 'said': said}), flush=True)
os._exit(0)
"""

TYPED = 'ACI'  # the typed text of the field; its completion is drawn after it
COMPLETION = 'NQ'
QRDATA = 'bitcoin:bcrt1qswipefields0000000000000000000000000000?amount=0.001'

# the scene: a Flickable (StopAtBounds) over a column — %BEFORE% px, the target, %AFTER% px; `target` is one of the
# field (completion on), the plain field, the toggling QR (scaled 0.5), the clicking QR
_WINDOW = r"""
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
    property var opened: []  // what the targets' handlers record
    Flickable {
        id: fl
        anchors.fill: parent
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        contentHeight: column.height
        Column {
            id: column
            width: fl.width
            Item { width: 1; height: %BEFORE% }
            M3TextField {
                id: search
                visible: '%TARGET%' === 'field'
                x: 30
                width: 300
                label: 'Search'
                completion: '%COMPLETION%'
                completionAcceptable: true
                completionActionName: 'Take the name'
                searchKeyAccepts: true
                onCompletionAccepted: app.opened.push('taken')
                onAccepted: app.opened.push('accepted')
            }
            M3TextField {
                id: plain
                visible: '%TARGET%' === 'plain'
                x: 30
                width: 300
                label: 'Plain'
            }
            Item {
                visible: '%TARGET%' === 'qrToggle'
                x: 30
                width: Math.floor(qrToggle.width * 0.5)
                height: Math.floor(qrToggle.height * 0.5)
                M3QRImage {
                    id: qrToggle
                    transformOrigin: Item.TopLeft
                    scale: 0.5
                    qrdata: '%QRDATA%'
                    enableToggleText: true
                    onClicked: app.opened.push('clicked')
                    onIsTextStateChanged: app.opened.push(isTextState ? 'text' : 'qr')
                }
            }
            M3QRImage {
                id: qrClick
                visible: '%TARGET%' === 'qrClick'
                x: 30
                qrdata: '%QRDATA%'
                onClicked: app.opened.push('clicked')
                onIsTextStateChanged: app.opened.push(isTextState ? 'text' : 'qr')
            }
            Item { width: 1; height: %AFTER% }
        }
    }
""" + _GESTURES + r"""
    function _target(g) {
        if (g.on === 'arrow')
            return _arrow()
        return { field: search.field, plain: plain.field, qrToggle: qrToggle.parent, qrClick: qrClick }['%TARGET%']
    }
    function _arrow() {
        for (var i = 0; i < search.field.children.length; i++)
            if (search.field.children[i].objectName === 'completionButton')
                return search.field.children[i]
        return null
    }
    function _hint() {
        for (var i = 0; i < search.field.children.length; i++)
            if (search.field.children[i].objectName === 'completionHint')
                return search.field.children[i]
        return null
    }
    // the window where g wants it (its top, its bottom; content that fits stands at both); the field typed into, its
    // cursor at the end, the focus in it; the QR in its QR state
    function _placed(g) {
        fl.contentY = g.edge === 'bottom' ? Math.max(0, fl.contentHeight - fl.height) : 0
        app.requestActivate()
        if ('%TARGET%' === 'field') {
            search.text = '%TYPED%'
            search.field.forceActiveFocus()
            search.field.cursorPosition = search.field.length
        }
        if ('%TARGET%' === 'plain') {
            plain.text = '%TYPED%'
            plain.field.forceActiveFocus()
            plain.field.cursorPosition = 0
        }
        qrToggle.isTextState = false
        tc.wait(80)
        return _target(g)
    }
    // where on the target the gesture starts: the middle, or (g.at) the typed text / the pale part / the empty part of
    // the field (in the window)
    function _point(item, g) {
        var p = _middleIn(item, fl)
        if (g.at === 'typed')
            p.x = search.field.mapToItem(app.contentItem, search.field.leftPadding + 4, 0).x
        else if (g.at === 'pale') {
            var h = _hint()
            p.x = h.mapToItem(app.contentItem, 3, 0).x
        } else if (g.at === 'empty') {
            var h2 = _hint()
            p.x = h2.mapToItem(app.contentItem, h2.contentWidth + 20, 0).x
        }
        return p
    }
    function _fieldState() {
        if ('%TARGET%' === 'field') {
            var h = _hint()
            return { text: search.text, cursor: search.field.cursorPosition, focus: search.field.activeFocus,
                     hint: h !== null && h.visible, arrow: _arrow().visible }
        }
        if ('%TARGET%' === 'plain')
            return { text: plain.text, cursor: plain.field.cursorPosition, focus: plain.field.activeFocus }
        return { text: qrToggle.isTextState ? 'text' : 'qr' }
    }
    // g: { edge, on (field|arrow), at, kind, shape, dy, pace }: the gesture, then a tap on the same target
    function gesture(json) {
        var g = JSON.parse(json)
        var item = _placed(g)
        if (!item)
            return JSON.stringify({ found: false })
        var out = { found: true, state: _state(fl), before: _fieldState(), drag: Qt.styleHints.startDragDistance }
        var y0 = fl.contentY
        var p = _point(item, g)
        out.shown = p.shown
        opened = []
        _shape(g, p)
        out.moved = fl.contentY - y0
        out.opened = opened.slice()
        out.after = _fieldState()
        // then a tap on the middle of the field (the QR), the window put back where it was
        item = _placed(g)
        var q = _point(_target({ on: 'field' }), {})
        opened = []
        _path(g.kind, q.x, q.y, [], 20, 0)
        out.tapAfter = opened.slice()
        out.tapAfterState = _fieldState()
        return JSON.stringify(out)
    }
    // g: { on, kind, by, jitter }: the target (the field, its arrow, a QR) moves by `by` px under a finger that rests
    // on it (the window scrolled; at its top), then the finger moves `jitter` px down (0: not at all) and is lifted
    // where it is; then a tap on the target, moved the same way
    function shift(json) {
        var g = JSON.parse(json)
        var item = _placed({ edge: 'top', on: g.on })
        var y0 = item.mapToItem(app.contentItem, 0, 0).y
        var p = _middleIn(item, fl)
        var out = { state: _state(fl), drag: Qt.styleHints.startDragDistance }
        opened = []
        _ev(g.kind, 'press', p.x, p.y)
        tc.wait(50)
        fl.contentY += g.by
        tc.wait(100)
        out.shifted = item.mapToItem(app.contentItem, 0, 0).y - y0
        if (g.jitter) {
            _ev(g.kind, 'move', p.x, p.y + g.jitter)
            tc.wait(20)
        }
        out.inside = item.contains(item.mapFromItem(app.contentItem, p.x, p.y + g.jitter))
        _ev(g.kind, 'release', p.x, p.y + g.jitter)
        tc.wait(400)
        out.onRelease = opened.slice()
        out.after = _fieldState()
        item = _placed({ edge: 'top', on: g.on })
        fl.contentY += g.by
        tc.wait(80)
        var q = _middleIn(item, fl)
        opened = []
        _path(g.kind, q.x, q.y, [], 20, 0)
        out.tap = opened.slice()
        return JSON.stringify(out)
    }
    // g: { on, kind, dx, dy }: the window fitting; a finger pressed on the middle of the target moves dx px sideways
    // and dy px up or down on a straight line (20 steps) and is lifted there
    function sideways(json) {
        var g = JSON.parse(json)
        var item = _placed({ edge: 'fits', on: g.on })
        var p = _middleIn(item, fl)
        var out = { state: _state(fl), drag: Qt.styleHints.startDragDistance, before: _fieldState() }
        var x0 = fl.contentX, y0 = fl.contentY
        opened = []
        _ev(g.kind, 'press', p.x, p.y)
        for (var i = 1; i <= 20; i++) {
            tc.wait(8)
            _ev(g.kind, 'move', p.x + g.dx * i / 20, p.y + g.dy * i / 20)
        }
        out.inside = item.contains(item.mapFromItem(app.contentItem, p.x + g.dx, p.y + g.dy))
        _ev(g.kind, 'release', p.x + g.dx, p.y + g.dy)
        tc.wait(400)
        out.moved = [fl.contentX - x0, fl.contentY - y0]
        out.opened = opened.slice()
        out.after = _fieldState()
        return JSON.stringify(out)
    }
    // the Search key on the field: accepted once, the completion not taken (BR-57's rule)
    function searchKey(json) {
        _placed({ edge: 'top' })
        opened = []
        tc.keyClick(Qt.Key_Search)
        tc.wait(80)
        return JSON.stringify({ opened: opened.slice(), state: _fieldState() })
    }
}
"""


def run_scene(target, before, after, gestures):
    """the window of _WINDOW holding `target` between `before` and `after` px; returns the answers to `gestures`"""
    text = (_WINDOW.replace('%TARGET%', target).replace('%BEFORE%', str(before)).replace('%AFTER%', str(after))
            .replace('%TYPED%', TYPED).replace('%COMPLETION%', COMPLETION).replace('%QRDATA%', QRDATA))
    base = tempfile.mkdtemp(prefix='electrum-unittest-swipe-fields-')
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = dict(gestures=gestures, path=base)
        proc = subprocess.run([sys.executable, '-c', _DRIVER, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=900, cwd=ROOT)
    finally:
        os.unlink(f.name)
        shutil.rmtree(base, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    bad = [x for x in out['said'] if any(w in x for w in ('Error', 'Unable', 'not defined', 'undefined'))]
    if bad:
        raise AssertionError('QML said: ' + '\n'.join(bad[:10]))
    return out['results']


# the window's three states: (edge, px before the target, px after it); the window is 800 high: the target stands
# 300 px from the window's top or bottom edge, so a swipe of 300 px stays inside the window
EDGES = [('fits', 300, 100), ('top', 300, 2000), ('bottom', 2000, 300)]


def _swipes(edge, **where):
    """the gestures that must take nothing: swipes, slides, a finger that goes out and back"""
    out = [dict(shape='swipe', kind=kind, dy=dy, pace='quick') for kind in ('touch', 'mouse') for dy in SWIPES]
    out += [dict(shape='swipe', kind='touch', dy=dy, pace='slow') for dy in (20, -20)]
    out += [dict(shape='slide', kind='touch', dy=1), dict(shape='slide', kind='touch', dy=-1),
            dict(shape='slide', kind='mouse', dy=1)]
    # out and back: toward the edge the window cannot move past (where it can move, it takes the finger)
    out += [dict(shape='back', kind='touch', dy=d) for d in {'fits': (40, -40), 'top': (40,), 'bottom': (-40,)}[edge]]
    return [dict(g, fn='gesture', edge=edge, **where) for g in out]


# a finger that moves less than Qt.styleHints.startDragDistance is a tap (the cells read the drag distance and assert it)
JITTER = (8, -8)


def _jitters(edge, **where):
    """taps whose finger moves less than the drag distance on the way, up and down (touch, mouse)"""
    return [dict(fn='gesture', edge=edge, shape='swipe', kind=kind, dy=dy, pace='quick', jitter=True, **where)
            for kind in ('touch', 'mouse') for dy in JITTER]


def _moves(edge, g, moved):
    """the window moved only where it can: at its top for a finger going up, at its bottom for one going down"""
    can = (edge == 'top' and g['dy'] < 0) or (edge == 'bottom' and g['dy'] > 0)
    if g['shape'] in ('tap', 'back') or g.get('jitter') or edge == 'fits' or not can:
        return moved == 0
    if g['kind'] == 'mouse':
        return moved * (1 if edge == 'top' else -1) >= 0
    return moved != 0


# the field as it was before every gesture: the typed text, the cursor at its end, the focus, the hint and the arrow
FIELD = {'text': 'ACI', 'cursor': 3, 'focus': True, 'hint': True, 'arrow': True}


class TestCompletionField(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        runs = []
        for edge, before, after in EDGES:
            gestures = _swipes(edge, on='field', at='typed') + _swipes(edge, on='arrow')
            gestures += [dict(fn='gesture', edge=edge, on='field', at=at, shape='tap', kind=kind, dy=0)
                         for at in ('typed', 'pale', 'empty') for kind in ('touch', 'mouse')]
            gestures += [dict(fn='gesture', edge=edge, on='arrow', shape='tap', kind=kind, dy=0)
                         for kind in ('touch', 'mouse')]
            gestures += _jitters(edge, on='field', at='typed') + _jitters(edge, on='arrow')
            runs.append((edge, gestures, before, after))
        runs.append(('keys', [dict(fn='searchKey')], 300, 100))
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [(r, pool.submit(run_scene, 'field', r[2], r[3], r[1])) for r in runs]
            cls.results = {r[0]: (r[1], f.result()) for r, f in futures}

    def test_a_swipe_takes_nothing_and_leaves_the_field_as_it_was(self):  # brief item 1
        for edge, _before, _after in EDGES:
            gestures, results = self.results[edge]
            for g, r in zip(gestures, results):
                if g['shape'] == 'tap' or g.get('jitter'):
                    continue
                with self.subTest(edge=edge, on=g['on'], shape=g['shape'], kind=g['kind'], dy=g['dy'],
                                  pace=g.get('pace')):
                    self.assertTrue(r['found'])
                    self.assertEqual(r['state'], edge)
                    self.assertGreater(r['shown'], 0)
                    self.assertEqual(r['before'], FIELD)  # the state is produced: the hint drawn, the focus in
                    if g['shape'] == 'swipe':
                        self.assertGreater(abs(g['dy']), r['drag'])
                    self.assertTrue(_moves(edge, g, r['moved']), r['moved'])
                    self.assertEqual(r['opened'], [])
                    self.assertEqual(r['after'], FIELD)
                    # the field is never left dead: a tap after every gesture takes the completion once
                    self.assertEqual(r['tapAfter'], ['taken'])

    def test_a_tap_on_any_part_and_on_the_arrow_takes_it(self):  # brief item 1: BR-57 unchanged
        for edge, _before, _after in EDGES:
            gestures, results = self.results[edge]
            taps = [(g, r) for g, r in zip(gestures, results) if g['shape'] == 'tap']
            self.assertEqual(len(taps), 8)
            for g, r in taps:
                with self.subTest(edge=edge, on=g['on'], at=g.get('at'), kind=g['kind']):
                    self.assertEqual(r['before'], FIELD)
                    self.assertEqual((r['opened'], r['moved']), (['taken'], 0))
                    self.assertEqual(r['after']['cursor'], 3)  # no cursor placed by the tap

    def test_a_finger_that_moves_less_than_the_drag_distance_is_a_tap(self):  # brief item 1: a tap still takes it
        for edge, _before, _after in EDGES:
            gestures, results = self.results[edge]
            jitters = [(g, r) for g, r in zip(gestures, results) if g.get('jitter')]
            self.assertEqual(len(jitters), 8)
            for g, r in jitters:
                with self.subTest(edge=edge, on=g['on'], kind=g['kind'], dy=g['dy']):
                    self.assertLess(abs(g['dy']), r['drag'])
                    self.assertEqual(r['before'], FIELD)
                    self.assertEqual((r['opened'], r['moved']), (['taken'], 0))

    def test_the_search_key_accepts(self):  # brief item 1: the keyboard's action key picks the first node
        _gestures, results = self.results['keys']
        self.assertEqual(results[0]['opened'], ['accepted'])


# what a tap on each target records, and the target's state after it: the field (and its arrow) takes the completion
# and stays as it was, the toggling QR goes to its text state, the clicking QR emits clicked and keeps its QR state
TAPS = {'field': (['taken'], FIELD), 'qrToggle': (['text'], {'text': 'text'}), 'qrClick': (['clicked'], {'text': 'qr'})}


def _run_targets(fn, cases, before, after):
    """`fn` with every case of `cases` on the field and its arrow (one scene) and on each QR; [(target, g, result)]"""
    runs = [('field', [dict(c, fn=fn, on=on) for on in ('field', 'arrow') for c in cases])]
    runs += [(t, [dict(c, fn=fn, on='qr') for c in cases]) for t in ('qrToggle', 'qrClick')]
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [(t, gs, pool.submit(run_scene, t, before, after, gs)) for t, gs in runs]
        return [(t, g, r) for t, gs, f in futures for g, r in zip(gs, f.result())]


class TestMovedUnderAStillFinger(unittest.TestCase):
    """the target moved by 15 px under a finger that rests on it (the window scrolled; at its top) — the field, its
    arrow, the toggling QR, the clicking QR — then lifted where it is, or after a 1 px move (a real finger is never
    quite still, and a move makes the control measure the finger again; the arrow measures it on the lift as well):
    the lift is a tap, the finger still on the target (asserted), and so is the next tap. The swipe is told by the
    finger's own movement in the window; in the control's own coordinates the press point has moved by the shift, more
    than the drag distance (asserted)"""
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cases = [dict(kind=kind, by=15, jitter=jitter) for kind in ('touch', 'mouse') for jitter in (0, 1)]
        cls.results = _run_targets('shift', cases, 300, 2000)

    def test_a_target_moved_under_a_still_finger_is_tapped(self):  # BR-152 review round 1, F1 and F2
        self.assertEqual(len(self.results), 16)
        for target, g, r in self.results:
            tap, state = TAPS[target]
            with self.subTest(target=target, on=g['on'], kind=g['kind'], jitter=g['jitter']):
                self.assertEqual((r['state'], r['shifted'], r['inside']), ('top', -15, True))
                self.assertGreater(abs(r['shifted']), r['drag'])
                self.assertEqual((r['onRelease'], r['after']), (tap, state))
                self.assertEqual(r['tap'], tap)


# a finger that moves farther sideways than up or down: straight sideways, and on diagonals that move farther up or
# down than the drag distance (asserted) but less than sideways
SIDEWAYS = [dict(dx=dx, dy=dy) for dx in (20, -20) for dy in (0, 14, -14)]


class TestSidewaysFinger(unittest.TestCase):
    """the window fitting: a finger that moves 20 px sideways, straight or with 14 px up or down on the way, and is
    lifted on the target (asserted) is a tap — the field and its arrow take the completion once, the toggling QR
    toggles once, the clicking QR clicks once; the window does not move. The rule's other half: a swipe has moved
    farther up or down than the drag distance AND than sideways (BR-152 review round 1, F4)"""
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cases = [dict(kind=kind, **s) for kind in ('touch', 'mouse') for s in SIDEWAYS]
        cls.results = _run_targets('sideways', cases, 300, 100)

    def test_a_finger_moving_more_sideways_than_up_or_down_is_a_tap(self):
        self.assertEqual(len(self.results), 48)
        for target, g, r in self.results:
            tap, state = TAPS[target]
            with self.subTest(target=target, on=g['on'], kind=g['kind'], dx=g['dx'], dy=g['dy']):
                self.assertEqual((r['state'], r['before'], r['inside']),
                                 ('fits', FIELD if target == 'field' else {'text': 'qr'}, True))
                self.assertGreater(abs(g['dx']), abs(g['dy']))
                if g['dy']:  # a diagonal: farther up or down than the drag distance, yet a tap
                    self.assertGreater(abs(g['dy']), r['drag'])
                self.assertEqual((r['opened'], r['after'], r['moved']), (tap, state, [0, 0]))


class TestQRImage(unittest.TestCase):
    maxDiff = None
    # what a tap records: the toggling QR goes to its text state (its handler of isTextState), the clicking one emits
    # clicked and keeps its QR state
    TAP = {'qrToggle': (['text'], {'text': 'text'}), 'qrClick': (['clicked'], {'text': 'qr'})}

    @classmethod
    def setUpClass(cls):
        runs = []
        for target in ('qrToggle', 'qrClick'):
            for edge, before, after in EDGES:
                gestures = _swipes(edge, on='qr') + [dict(fn='gesture', edge=edge, on='qr', shape='tap', kind=kind,
                                                          dy=0) for kind in ('touch', 'mouse')]
                gestures += _jitters(edge, on='qr')
                runs.append((target, edge, gestures, before, after))
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [(r, pool.submit(run_scene, r[0], r[3], r[4], r[2])) for r in runs]
            cls.results = [(r, f.result()) for r, f in futures]

    def test_a_swipe_toggles_nothing_and_clicks_nothing_a_tap_does_as_today(self):  # brief item 2
        for (target, edge, gestures, _b, _a), results in self.results:
            tap, tapped = self.TAP[target]
            for g, r in zip(gestures, results):
                with self.subTest(target=target, edge=edge, shape=g['shape'], kind=g['kind'], dy=g['dy'],
                                  pace=g.get('pace')):
                    self.assertTrue(r['found'])
                    self.assertEqual(r['state'], edge)
                    self.assertGreater(r['shown'], 0)
                    self.assertEqual(r['before'], {'text': 'qr'})
                    self.assertTrue(_moves(edge, g, r['moved']), r['moved'])
                    # the QR is never left dead: a tap after every gesture toggles (clicks) once
                    self.assertEqual((r['tapAfter'], r['tapAfterState']), (tap, tapped))
                    if g['shape'] == 'tap' or g.get('jitter'):
                        if g.get('jitter'):  # a finger that moves less than the drag distance is a tap
                            self.assertLess(abs(g['dy']), r['drag'])
                        self.assertEqual((r['opened'], r['after']), (tap, tapped))
                        continue
                    if g['shape'] == 'swipe':
                        self.assertGreater(abs(g['dy']), r['drag'])
                    self.assertEqual((r['opened'], r['after']), ([], {'text': 'qr'}))


class TestPlainFieldUnchanged(unittest.TestCase):
    """a field with no completion (every other text field): a mouse click in its middle, past its text, places the
    cursor at the text's end (not at 0, where the scene put it), alone and after a swipe on it; nothing is recorded"""

    @classmethod
    def setUpClass(cls):
        gestures = [dict(fn='gesture', edge='fits', on='field', shape='tap', kind='mouse', dy=0),
                    dict(fn='gesture', edge='fits', on='field', shape='swipe', kind='mouse', dy=20, pace='quick')]
        cls.results = run_scene('plain', 300, 100, gestures)

    def test_a_tap_places_the_cursor(self):
        for r in self.results:
            self.assertEqual(r['before'], {'text': 'ACI', 'cursor': 0, 'focus': True})
            self.assertEqual(r['opened'], [])
            self.assertEqual(r['tapAfterState'], {'text': 'ACI', 'cursor': 3, 'focus': True})
        self.assertEqual(self.results[0]['after'], {'text': 'ACI', 'cursor': 3, 'focus': True})


if __name__ == '__main__':
    unittest.main()
