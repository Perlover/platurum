"""Platurum, track weekday-switches (BR-72): a vertical swipe that starts on a switch row, a check row or a radio row
of a scrollable window scrolls (where the window can move) and never changes the row; a tap changes it as before.

Behaviour (real objects; the expected values are literals from the brief, never taken from the code): the REAL shared
controls `controls/M3SwitchRow.qml`, `M3CheckRow.qml`, `M3RadioRow.qml` in a StopAtBounds Flickable of the two kinds the
app's screens use — the Settings tab's (always interactive) and the dialogs' and wizard pages' (`interactive: height <
contentHeight`) — and two REAL consumer screens: the wizard pages `WCWelcome.qml` (two switch rows) and `WCWalletType.qml`
(radio rows), whose own backing values are read (`configProxy`, `wizard_data['wallet_type']` written by its apply()).
Offscreen Qt in a subprocess with the app's Material style and Roboto; the gestures are real pointer events: touch
sequences of QtTest's TestCase (the path Qt for Android delivers a finger through) and mouse drags.

The defect (measured on the base, see the track report): the window's Flickable takes a swipe away from the row under
the finger only while it can move that way; at its top a swipe down, at its bottom a swipe up, and any swipe while the
content fits, stayed with the control, and Qt treated the release as a click: a switch toggled wherever the finger was
released, a row when the finger was released still inside it (with large text a row is tall, so an ordinary swipe).

- TestSwipeChangesNothing: each scale (x1 = 100 % with the phone at 1.0, x4 = 200 % x 2.0), each window kind and each
  position the window can stand in (at its top, at its bottom, content that fits), a LONG and a SHORT (ends inside the
  row) swipe up and down, touch and mouse, started on the switch's knob, on the switch row's text, on the check row's
  text and its box, on the radio row's text and its circle: the backing value is unchanged and the control emitted no
  user change, from OFF and from ON (for a radio row: another row of the group selected, or this one); where the window
  can move that way it moved, where it cannot it stayed (the state is produced, asserted for every gesture).
- TestTapStillChanges: a tap (touch) and a click (mouse) on each of those places changes the row as today, and a
  second one changes it back; a sideways drag of the knob toggles the switch as today (to ON from OFF, to OFF from ON);
  a swipe that drifts sideways on the way (more up than sideways) still changes nothing.
- TestDisabledRowsStayInert: a tap and a swipe on a disabled switch row, check row and radio row change nothing.
- TestRealWizardPages: on WCWelcome and WCWalletType, each scale, a phone-high and a low window, at the page's top and
  bottom: a short and a long swipe up and down started on the knob / circle or the text of the row that shows at that
  edge change nothing (`configProxy` / `configServer` stay false, the wallet type stays the other row's); a tap sets the
  row's value as today. Where a row shows at all is asserted as a set per scene (the state is produced, not guarded on).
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


class Dummy(QObject):
    pass


class Config(QObject):
    m3TextScaleChanged = pyqtSignal()
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self): return args['setting']


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['phone']
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
engine = QQmlEngine()
ctx = engine.rootContext()
objs = [Config(), AppController()]
ctx.setContextProperty('Config', objs[0])
ctx.setContextProperty('AppController', objs[1])
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport QtTest\nimport "%s"\nimport "%s"\n'
       'import "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString(),
          QUrl.fromLocalFile(os.path.join(m3dir, 'wizard')).toString())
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
results = [json.loads(w.gesture(json.dumps(g))) for g in args['gestures']]
print('JSON ' + json.dumps({'results': results}), flush=True)
os._exit(0)
'''

# the gesture every scene includes: a press at (x0, y0), 20 moves to (x0 + dx, y0 + dy), a release there
_DRAG = r'''
    TestCase { id: tc; when: false; name: 'gestures' }
    function _drag(kind, x0, y0, dx, dy) {
        var steps = 20
        var target = app.contentItem
        if (kind === 'touch') {
            var s = tc.touchEvent(target)
            s.press(0, target, x0, y0); s.commit()
            for (var i = 1; i <= steps; i++) {
                tc.wait(8)
                s = tc.touchEvent(target); s.move(0, target, x0 + dx * i / steps, y0 + dy * i / steps); s.commit()
            }
            s = tc.touchEvent(target); s.release(0, target, x0 + dx, y0 + dy); s.commit()
        } else if (dx === 0 && dy === 0) {
            tc.mouseClick(target, x0, y0)
        } else {
            tc.mousePress(target, x0, y0)
            for (var j = 1; j <= steps; j++) {
                tc.wait(8)
                tc.mouseMove(target, x0 + dx * j / steps, y0 + dy * j / steps)
            }
            tc.mouseRelease(target, x0 + dx, y0 + dy)
        }
        tc.wait(150)
    }
    function _state(fl, maxY) {
        return !fl.interactive || maxY === 0 ? 'fits' : fl.contentY === 0 ? 'top'
             : Math.abs(fl.contentY - maxY) < 0.5 ? 'bottom' : 'middle'
    }
'''

# the shared controls in a Flickable: %KIND% 'settings' (always interactive, as SettingsTab) or 'dialog' (interactive
# while the content is taller, as the dialogs and wizard pages); %PADTOP% / %PADBOTTOM% put the rows at the window's
# top or bottom end; only the rows of one group are visible at a time (`show`)
_ROWS = r'''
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
            width: parent.width
            spacing: 0
            Item { Layout.fillWidth: true; Layout.preferredHeight: %PADTOP% }
            M3SwitchRow {
                id: sw
                property bool value: false
                property int n: 0
                headline: 'Добавлять разделители тысяч к суммам в биткоинах'
                headlineMaxLines: 2
                checked: value
                onUserToggled: (checked) => { value = checked; n++ }
            }
            M3CheckRow {
                id: ck
                property int n: 0
                text: 'Использовать несколько адресов сдачи'
                onToggled: n++
            }
            ButtonGroup { id: grp }
            // (short texts: at x4 two rows of the wizard's long texts are taller than the window together)
            M3RadioRow { id: ra; ButtonGroup.group: grp; property int n: 0; text: 'Стандартный'; onToggled: n++ }
            M3RadioRow { id: rb; ButtonGroup.group: grp; property int n: 0; text: 'Импорт'; onToggled: n++ }
            M3SwitchRow {
                id: swOff
                property int n: 0
                enabled: false
                checked: true
                headline: 'Биометрическая аутентификация'
                onUserToggled: n++
            }
            M3CheckRow { id: ckOff; property int n: 0; enabled: false; text: 'Округление сдачи'; onToggled: n++ }
            ButtonGroup { id: grpOff }
            M3RadioRow { id: rc; ButtonGroup.group: grpOff; property int n: 0; enabled: false; text: 'Мультиподпись'
                         onToggled: n++ }
            Item { Layout.fillWidth: true; Layout.preferredHeight: %PADBOTTOM% }
        }
    }
%DRAG%
    function _at(it, x) { return it.mapToItem(app.contentItem, x === undefined ? it.width / 2 : x, it.height / 2) }
    // the place a gesture starts on, and the row it belongs to; a radio gesture starts on the row that is NOT selected
    function _where(where, start) {
        var other = start === 'on' ? ra : rb
        switch (where) {
        case 'knob': return [sw.trailingItem.indicator, sw, undefined]
        case 'swtext': return [sw.contentItem, sw, 40]
        case 'check': return [ck.contentItem, ck, 40]
        case 'checkbox': return [ck.indicator, ck, undefined]
        case 'radio': return [other.contentItem, other, 40]
        case 'radiobtn': return [other.indicator, other, undefined]
        case 'offknob': return [swOff.trailingItem.indicator, swOff, undefined]
        case 'offswtext': return [swOff.contentItem, swOff, 40]
        case 'offcheck': return [ckOff.contentItem, ckOff, 40]
        case 'offradio': return [rc.contentItem, rc, 40]
        }
    }
    function values() {
        return { sw: sw.value, swn: sw.n, swShown: sw.trailingItem.checked, ck: ck.checked, ckn: ck.n,
                 ra: ra.checked, rb: rb.checked, radion: ra.n + rb.n, swOff: swOff.trailingItem.checked, swOffn: swOff.n,
                 ckOff: ckOff.checked, ckOffn: ckOff.n, rc: rc.checked, rcn: rc.n }
    }
    // g: { show: sw|ck|rd|off, where, start: off|on, at: top|bottom, kind: touch|mouse, dx, dy (dy 'short': 0.35 of
    // the row's height, signed by dysign) }
    function gesture(json) {
        var g = JSON.parse(json)
        sw.visible = g.show === 'sw'
        ck.visible = g.show === 'ck'
        ra.visible = rb.visible = g.show === 'rd'
        swOff.visible = ckOff.visible = rc.visible = g.show === 'off'
        sw.value = g.start === 'on'
        ck.checked = g.start === 'on'
        if (g.start === 'on') rb.checked = true; else ra.checked = true
        rc.checked = false
        sw.n = ck.n = ra.n = rb.n = swOff.n = ckOff.n = rc.n = 0
        tc.wait(50)
        var maxY = Math.max(0, fl.contentHeight - fl.height)
        fl.contentY = g.at === 'bottom' ? maxY : 0
        tc.wait(50)
        var w = _where(g.where, g.start)
        var row = w[1]
        var p = _at(w[0], w[2])
        var dy = g.dy === 'short' ? g.dysign * Math.round(0.35 * row.height) : g.dy
        var top = row.mapToItem(fl, 0, 0).y
        var before = values()
        var y0 = fl.contentY
        var state = _state(fl, maxY)
        _drag(g.kind, p.x, p.y, g.dx, dy)
        var r = values()
        r.before = before
        r.moved = fl.contentY - y0
        r.state = state
        r.inView = top >= 0 && top + row.height <= fl.height
        r.dy = dy
        r.rowHeight = row.height
        r.drag = Qt.styleHints.startDragDistance
        r.releaseInRow = p.y + dy >= row.mapToItem(app.contentItem, 0, 0).y
                         && p.y + dy <= row.mapToItem(app.contentItem, 0, row.height).y
        return JSON.stringify(r)
    }
}
'''

# a real wizard page in a window of 360 x %HEIGHT%: %PAGE% is WCWelcome or WCWalletType; `wizard` is the stand-in the
# pages' checkIsLast() asks
_WIZARD = r'''
ApplicationWindow {
    id: app
    width: 360
    height: %HEIGHT%
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property QtObject m3: M3Theme {}
    property QtObject wizard: QtObject { property QtObject wiz: QtObject { function isLast(d) { return false } } }
    %PAGE% { id: page; anchors.fill: parent }
%DRAG%
    function _find(item, pred) {
        if (!item)
            return null
        if (pred(item))
            return item
        for (var i = 0; i < item.children.length; i++) {
            var f = _find(item.children[i], pred)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item)
            return _find(item.contentItem, pred)
        return null
    }
    function _row(label) {
        return _find(page, function (it) { return (it.headline === label || it.text === label)
                                                  && it.checkable !== undefined && it.indicator !== undefined })
    }
    function _flick(item) {
        for (var p = item.parent; p; p = p.parent)
            if (p.contentY !== undefined && p.interactive !== undefined && p.flicking !== undefined)
                return p
        return null
    }
    function backing() {
        page.apply()
        var d = page.wizard_data
        return { configProxy: page.configProxy === undefined ? null : page.configProxy,
                 configServer: page.configServer === undefined ? null : page.configServer,
                 walletType: d['wallet_type'] === undefined ? null : d['wallet_type'] }
    }
    // the point a finger can start on: the knob / circle (whole of it inside the window), or the row's text column
    // where the row shows (the middle of its visible part); null where none shows
    function _start(row, fl, part) {
        if (part === 'knob') {
            var ind = row.trailingItem ? row.trailingItem.indicator : row.indicator
            var t = ind.mapToItem(fl, 0, 0).y
            if (t < 0 || t + ind.height > fl.height)
                return null
            return ind.mapToItem(app.contentItem, ind.width / 2, ind.height / 2)
        }
        var top = Math.max(0, row.mapToItem(fl, 0, 0).y)
        var bottom = Math.min(fl.height, row.mapToItem(fl, 0, row.height).y)
        if (bottom - top < 8)
            return null
        var q = fl.mapToItem(app.contentItem, 0, (top + bottom) / 2)
        return Qt.point(row.contentItem.mapToItem(app.contentItem, 40, 0).x, q.y)
    }
    // g: { labels: the page's rows in page order, part: knob|text, at: top|bottom, kind, dx, dy ('short': 0.35 of the
    //      visible part's height, signed by dysign) }. The gesture starts on the first row (from the edge the window
    //      stands at) that shows; before it every switch is off / another row of the group is selected.
    function gesture(json) {
        var g = JSON.parse(json)
        var first = _row(g.labels[0])
        var fl = _flick(first)
        var maxY = Math.max(0, fl.contentHeight - fl.height)
        fl.contentY = g.at === 'bottom' ? maxY : 0
        tc.wait(50)
        var order = g.at === 'bottom' ? g.labels.slice().reverse() : g.labels
        var label = null, p = null
        for (var i = 0; i < order.length && !p; i++) {
            p = _start(_row(order[i]), fl, g.part)
            if (p)
                label = order[i]
        }
        if (!p)
            return JSON.stringify({ label: null, state: _state(fl, maxY) })
        var row = _row(label)
        if (page.configProxy !== undefined) {
            page.configProxy = false
            page.configServer = false
        } else {
            _row(g.labels[label === g.labels[0] ? 1 : 0]).checked = true
        }
        tc.wait(50)
        var visible = Math.min(fl.height, row.mapToItem(fl, 0, row.height).y) - Math.max(0, row.mapToItem(fl, 0, 0).y)
        var dy = g.dy === 'short' ? g.dysign * Math.round(0.35 * visible) : g.dy
        var before = backing()
        var y0 = fl.contentY
        var state = _state(fl, maxY)
        _drag(g.kind, p.x, p.y, g.dx, dy)
        var r = backing()
        r.label = label
        r.before = before
        r.moved = fl.contentY - y0
        r.state = state
        return JSON.stringify(r)
    }
}
'''

SCALES = {'x1': (100, 1.0), 'x4': (200, 2.0)}
PAD = 3000  # room that makes the window scrollable past the rows (px)
LONG = 300  # a long swipe (px)


def run(scene, setting, phone, gestures, **subst):
    text = scene.replace('%DRAG%', _DRAG)
    for k, v in subst.items():
        text = text.replace('%' + k + '%', str(v))
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': setting, 'phone': phone, 'gestures': gestures}
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=600)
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


def run_rows(scale, kind, at, gestures):
    setting, phone = SCALES[scale]
    pads = {'top': (0, PAD), 'bottom': (PAD, 0), 'fits': (0, 0)}[at]
    return run(_ROWS, setting, phone, [dict(g, at=at) for g in gestures], KIND=kind, PADTOP=pads[0], PADBOTTOM=pads[1])


# the value of each group's backing state after a gesture that must change NOTHING, by its start (hand-written)
UNCHANGED = {
    ('sw', 'off'): {'sw': False, 'swn': 0, 'swShown': False},
    ('sw', 'on'): {'sw': True, 'swn': 0, 'swShown': True},
    ('ck', 'off'): {'ck': False, 'ckn': 0},
    ('ck', 'on'): {'ck': True, 'ckn': 0},
    ('rd', 'off'): {'ra': True, 'rb': False, 'radion': 0},
    ('rd', 'on'): {'ra': False, 'rb': True, 'radion': 0},
}
# ... and after a tap that must change it (as today)
CHANGED = {
    ('sw', 'off'): {'sw': True, 'swn': 1, 'swShown': True},
    ('sw', 'on'): {'sw': False, 'swn': 1, 'swShown': False},
    ('ck', 'off'): {'ck': True, 'ckn': 1},
    ('ck', 'on'): {'ck': False, 'ckn': 1},
    ('rd', 'off'): {'ra': False, 'rb': True},  # (the tapped row is selected; a radio row does not unselect itself)
    ('rd', 'on'): {'ra': True, 'rb': False},
}
GROUP = {'knob': 'sw', 'swtext': 'sw', 'check': 'ck', 'checkbox': 'ck', 'radio': 'rd', 'radiobtn': 'rd'}


def _pick(r, keys):
    return {k: r[k] for k in keys}


def _swipe_gestures():
    # touch: a short and a long swipe; mouse: a long one (a short mouse drag is a desktop case, not a scroll)
    gestures = []
    for where, group in GROUP.items():
        for start in ('off', 'on'):
            for sign in (1, -1):
                for length, ptr in (('short', 'touch'), ('long', 'touch'), ('long', 'mouse')):
                    g = {'show': group, 'where': where, 'start': start, 'kind': ptr, 'dx': 0}
                    g.update({'dy': 'short', 'dysign': sign} if length == 'short' else {'dy': sign * LONG})
                    gestures.append(g)
    return gestures


class TestSwipeChangesNothing(unittest.TestCase):
    SCENES = [(scale, kind, at) for scale in SCALES for kind in ('settings', 'dialog') for at in ('top', 'bottom', 'fits')]

    @classmethod
    def setUpClass(cls):
        cls.gestures = _swipe_gestures()
        with ThreadPoolExecutor(max_workers=len(cls.SCENES)) as pool:  # one subprocess per scene, side by side
            futures = {sc: pool.submit(run_rows, *sc, cls.gestures) for sc in cls.SCENES}
        cls.results = {sc: f.result() for sc, f in futures.items()}

    def _swipes(self, scale, kind, at):
        # blocked: the directions the window cannot move in that position; movable: the others
        blocked = {'top': (1,), 'bottom': (-1,), 'fits': (1, -1)}[at]
        gestures = self.gestures
        results = self.results[(scale, kind, at)]
        self.assertEqual(len(results), len(gestures))
        for g, r in zip(gestures, results):
            sign = 1 if (g['dy'] == 'short' and g['dysign'] > 0) or (g['dy'] != 'short' and g['dy'] > 0) else -1
            with self.subTest(scale=scale, kind=kind, at=at, where=g['where'], start=g['start'], dy=r['dy'],
                              kind_=g['kind']):
                self.assertEqual(r['state'], at)  # the position is produced, not assumed
                self.assertTrue(r['inView'], r)
                if g['dy'] == 'short':  # a short swipe ends inside the row (where Qt clicked it)
                    self.assertTrue(r['releaseInRow'], r)
                    self.assertGreater(abs(r['dy']), r['drag'], r)
                expected = UNCHANGED[(GROUP[g['where']], g['start'])]
                self.assertEqual(_pick(r['before'], expected), expected, r)  # the start value is real
                self.assertEqual(_pick(r, expected), expected, r)  # nothing changed, no user change emitted
                if sign in blocked:
                    self.assertEqual(r['moved'], 0, r)  # the window could not move: the gesture stayed with the row
                else:
                    self.assertLess(r['moved'] * sign, 0, r)  # the window scrolled (finger up: contentY grows)

    def test_x1_settings_kind(self):
        for at in ('top', 'bottom', 'fits'):
            self._swipes('x1', 'settings', at)

    def test_x1_dialog_kind(self):
        for at in ('top', 'bottom', 'fits'):
            self._swipes('x1', 'dialog', at)

    def test_x4_settings_kind(self):
        for at in ('top', 'bottom', 'fits'):
            self._swipes('x4', 'settings', at)

    def test_x4_dialog_kind(self):
        for at in ('top', 'bottom', 'fits'):
            self._swipes('x4', 'dialog', at)


class TestTapStillChanges(unittest.TestCase):

    def test_tap_and_click_change_the_row_as_today(self):
        gestures = [{'show': GROUP[where], 'where': where, 'start': start, 'kind': ptr, 'dx': 0, 'dy': 0}
                    for where in GROUP for start in ('off', 'on') for ptr in ('touch', 'mouse')]
        scenes = [(scale, kind, at) for scale in SCALES for at, kind in (('fits', 'dialog'), ('top', 'settings'))]
        with ThreadPoolExecutor(max_workers=len(scenes)) as pool:
            futures = [pool.submit(run_rows, *sc, gestures) for sc in scenes]
        for (scale, kind, at), fut in zip(scenes, futures):
            results = fut.result()
            for g, r in zip(gestures, results):
                with self.subTest(scale=scale, at=at, where=g['where'], start=g['start'], ptr=g['kind']):
                    group = GROUP[g['where']]
                    before = UNCHANGED[(group, g['start'])]
                    self.assertEqual(_pick(r['before'], before), before, r)
                    expected = CHANGED[(group, g['start'])]
                    self.assertEqual(_pick(r, expected), expected, r)
                    if group == 'rd':
                        self.assertEqual(r['radion'], 1, r)  # the tapped row's user change (the other is the group's)

    def test_sideways_knob_drag_toggles_and_a_drifting_swipe_does_not(self):
        for scale in SCALES:
            gestures = [
                {'show': 'sw', 'where': 'knob', 'start': 'off', 'kind': 'touch', 'dx': 60, 'dy': 0},
                {'show': 'sw', 'where': 'knob', 'start': 'on', 'kind': 'touch', 'dx': -60, 'dy': 0},
                {'show': 'sw', 'where': 'knob', 'start': 'off', 'kind': 'mouse', 'dx': 60, 'dy': 0},
                {'show': 'sw', 'where': 'knob', 'start': 'on', 'kind': 'mouse', 'dx': -60, 'dy': 0},
                # more up than sideways, to the side of the other state (Qt's knob drag would toggle it)
                {'show': 'sw', 'where': 'knob', 'start': 'off', 'kind': 'touch', 'dx': 40, 'dy': -LONG},
                {'show': 'sw', 'where': 'knob', 'start': 'on', 'kind': 'touch', 'dx': -40, 'dy': -LONG},
                {'show': 'sw', 'where': 'knob', 'start': 'on', 'kind': 'mouse', 'dx': -40, 'dy': -LONG},
            ]
            results = run_rows(scale, 'dialog', 'fits', gestures)
            expect = [CHANGED[('sw', 'off')], CHANGED[('sw', 'on')], CHANGED[('sw', 'off')], CHANGED[('sw', 'on')],
                      UNCHANGED[('sw', 'off')], UNCHANGED[('sw', 'on')], UNCHANGED[('sw', 'on')]]
            for i, (g, r, e) in enumerate(zip(gestures, results, expect)):
                with self.subTest(scale=scale, gesture=i):
                    self.assertEqual(r['state'], 'fits')
                    self.assertEqual(_pick(r['before'], UNCHANGED[('sw', g['start'])]), UNCHANGED[('sw', g['start'])])
                    self.assertEqual(_pick(r, e), e, r)


class TestDisabledRowsStayInert(unittest.TestCase):

    def test_tap_and_swipe_on_disabled_rows(self):
        for scale in SCALES:
            gestures = [{'show': 'off', 'where': where, 'start': 'off', 'kind': ptr, 'dx': 0, 'dy': dy}
                        for where in ('offknob', 'offswtext', 'offcheck', 'offradio') for ptr in ('touch', 'mouse')
                        for dy in (0, LONG, -LONG)]
            results = run_rows(scale, 'dialog', 'fits', gestures)
            for g, r in zip(gestures, results):
                with self.subTest(scale=scale, where=g['where'], ptr=g['kind'], dy=g['dy']):
                    self.assertEqual(r['state'], 'fits')
                    self.assertEqual(_pick(r, ('swOff', 'swOffn', 'ckOff', 'ckOffn', 'rc', 'rcn')),
                                     {'swOff': True, 'swOffn': 0, 'ckOff': False, 'ckOffn': 0, 'rc': False, 'rcn': 0})


class TestRealWizardPages(unittest.TestCase):
    """the wizard pages WCWelcome (switch rows) and WCWalletType (radio rows), each scale, in a phone-high window
    and a low one (a window that scrolls at x1 too), at the page's top and bottom: the gesture starts on the row that
    shows at that edge (at x4 a row can be taller than the window; at x4 in the phone-high window the page's heading
    fills the top of the window, as on the emulator, so the top edge shows no row there)"""

    def _page(self, page, labels, tapped):
        gestures = []
        for at in ('top', 'bottom'):
            for part in ('knob', 'text'):
                for sign in (1, -1):
                    for dy in ('short', sign * LONG):
                        gestures.append({'labels': labels, 'part': part, 'at': at, 'kind': 'touch', 'dx': 0,
                                         'dy': dy, 'dysign': sign})
            gestures.append({'labels': labels, 'part': 'text', 'at': at, 'kind': 'touch', 'dx': 0, 'dy': 0})  # a tap
        scenes = [(scale, height) for scale in SCALES for height in (740, 300)]
        with ThreadPoolExecutor(max_workers=len(scenes)) as pool:
            futures = [pool.submit(run, _WIZARD, *SCALES[scale], gestures, PAGE=page, HEIGHT=height)
                       for scale, height in scenes]
        measured = {sc: set() for sc in scenes}
        for (scale, height), fut in zip(scenes, futures):
            results = fut.result()
            for g, r in zip(gestures, results):
                with self.subTest(page=page, scale=scale, height=height, at=g['at'], part=g['part'], dy=g['dy']):
                    if r['label'] is None:
                        continue  # nothing of that kind shows at that edge (the sets below say where)
                    measured[(scale, height)].add((g['at'], g['part'], r['state']))
                    before = r['before']
                    if g['dy'] == 0:  # a tap changes the row's value as today
                        key, value = tapped[r['label']]
                        self.assertNotEqual(before[key], value, r)  # (the start value is another one)
                        self.assertEqual(r[key], value, r)
                    else:  # a swipe changes nothing
                        self.assertEqual({k: r[k] for k in before}, before, r)
        return measured

    def test_welcome_switch_rows(self):
        measured = self._page('WCWelcome', ['Configure Proxy', 'Select Server'],
                              {'Configure Proxy': ('configProxy', True), 'Select Server': ('configServer', True)})
        fits = {(at, part, 'fits') for at in ('top', 'bottom') for part in ('knob', 'text')}
        ends = {(at, part, at) for at in ('top', 'bottom') for part in ('knob', 'text')}
        # where the gestures started (the state is produced: these are what the scenes show)
        # x4: the page's heading and its closing text take the window's ends; at 300 no row shows at an end
        self.assertEqual(measured, {('x1', 740): fits, ('x1', 300): fits, ('x4', 740): {('top', 'text', 'top')},
                                    ('x4', 300): set()})

    def test_wallet_type_radio_rows(self):
        labels = ['Standard Wallet', 'Wallet with two-factor authentication', 'Multi-signature wallet',
                  'Import Bitcoin addresses or private keys']
        measured = self._page('WCWalletType', labels, dict(zip(labels, [('walletType', t) for t in
                                                                          ('standard', '2fa', 'multisig', 'imported')])))
        fits = {(at, part, 'fits') for at in ('top', 'bottom') for part in ('knob', 'text')}
        ends = {(at, part, at) for at in ('top', 'bottom') for part in ('knob', 'text')}
        # x4 at 300: a row is taller than the window and its circle is out of view at the bottom
        self.assertEqual(measured, {('x1', 740): fits, ('x1', 300): ends, ('x4', 740): ends,
                                    ('x4', 300): {('bottom', 'text', 'bottom')}})


if __name__ == '__main__':
    unittest.main()
