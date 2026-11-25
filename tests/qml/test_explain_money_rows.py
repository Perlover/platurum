"""Platurum, track explain-money-a (BR-156, brief acceptance 1, plan v2 D9 + finding 7): the rows with «ⓘ» — the
Balance page's "Lightning" (BalanceRow with explainTopic) and "Can send" rows, the Channels card's "You can send"
(ChannelsAmountRow with explainTopic) — and the rows without it beside them.

linter: the scene cuts BalanceRow and ChannelsAmountRow (components) and the "Can send" GridLayout out of
BalanceDetailsPage.qml / ChannelsTab.qml AS TEXT (the pages need the whole app); the controls they use are the real
files (M3InfoLabel, M3SwipeGuard, M3Icon, M3Amount). The runner and the stubs are test_qml_amounts_never_cut's (the
Material style, Roboto, the amounts its Config stub formats), with finger actions added (QTest).
- TestInfoRows: the glyph 20 x 20 dp stands 4 dp after its label's text, centred on its first line; the rows without
  an explainTopic have no glyph and no button; a tap anywhere on a row — on its amount, on the Channels row's margin
  inside the card — calls app.explainMoney(topic, false) once; a swipe up that starts on a row calls nothing, nor
  does a swipe down at the top of the page (review B, I1: the page cannot take that swipe, the row keeps it); the
  row's button carries the label as its text (no Accessible: the app's Qt for Android has none).
- TestInfoRowsLargeText (finding 7): at an effective x1, x2, x2.6, x4, English and Russian labels: the label is whole
  (not elided), the label and its glyph inside the row, the amount's texts whole inside the window.
Expected values: the design's numbers (20 dp, 4 dp, design-v2 4.1), the window (360), the labels written here.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .test_qml_amounts_never_cut import M3, _SCRIPT, _MEASURE, _component, _enclosing

TITLES = {'en': ('Lightning', 'Can send', 'You can send'), 'ru': ('Lightning', 'Можно отправить', 'Можно отправить')}

_ACT_SCRIPT = _SCRIPT.replace("out = json.loads(w.measure())", r'''
from PyQt6.QtTest import QTest
from PyQt6.QtCore import QPoint, Qt as _Qt
acts = []
for a in args.get('actions', []):
    w.clearCalls()
    p = json.loads(w.pointOf(a['target'], a.get('dx', 0.5), a.get('dy', 0.5)))
    x, y = int(p['x']), int(p['y'])
    if a['do'] == 'tap':
        QTest.mouseClick(w, _Qt.MouseButton.LeftButton, _Qt.KeyboardModifier.NoModifier, QPoint(x, y))
    elif a['do'] == 'swipeDown':
        # down, from the row's upper part, released inside the row, while the page is at its top: the page cannot
        # move that way, so the row keeps the finger (BR-72) and only the swipe guard tells it from a tap
        QTest.mousePress(w, _Qt.MouseButton.LeftButton, _Qt.KeyboardModifier.NoModifier, QPoint(x, y))
        for k in range(1, 7):
            QTest.mouseMove(w, QPoint(x, y + 5 * k), 16)
        QTest.mouseRelease(w, _Qt.MouseButton.LeftButton, _Qt.KeyboardModifier.NoModifier, QPoint(x, y + 30), 16)
    elif a['do'] == 'swipe':
        QTest.mousePress(w, _Qt.MouseButton.LeftButton, _Qt.KeyboardModifier.NoModifier, QPoint(x, y))
        for k in range(1, 13):
            QTest.mouseMove(w, QPoint(x, y - 15 * k), 16)
        QTest.mouseRelease(w, _Qt.MouseButton.LeftButton, _Qt.KeyboardModifier.NoModifier, QPoint(x, y - 180), 16)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.3:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
    acts.append(json.loads(w.callsJson()))
    w.resetFlick()
out = json.loads(w.measure())
out['acts'] = acts
# where the label's glyphs start (the first row with ink inside the label's box), from the drawn window: a label with
# the glyph must sit as a label without it (seen on the phone: a layout handler moved the labels 16 px down)
from PyQt6.QtGui import QColor as _QColor
img = w.grabWindow()
out['ink'] = {}
for name, info in out['info'].items():
    lab = info['label']
    top = None
    for yy in range(int(lab['y']), int(lab['y'] + lab['h'])):
        if any(_QColor(img.pixel(xx, yy)).lightness() < 140 for xx in range(int(lab['x']), int(lab['x'] + lab['cw']))):
            top = yy - lab['y']
            break
    out['ink'][name] = top
''')


def _scene(lang):
    t = TITLES[lang]
    send_row = _enclosing('BalanceDetailsPage.qml', 'GridLayout', 'id: sendRow')
    send_row = send_row.replace("qsTranslate('BalanceDetails', 'Can send')", "'%s'" % t[1])
    return r'''
ApplicationWindow {
    id: app
    width: 360
    height: 1400
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    readonly property var amt: ({ satsInt: 150000000, msatsInt: 0, isEmpty: false, isMax: false })
    property var calls: []
    function explainMoney(topic, replace) { calls.push([topic, replace]) }
    function clearCalls() { calls = [] }
    function callsJson() { return JSON.stringify(calls) }
''' + _component('BalanceDetailsPage.qml', 'BalanceRow') + _component('ChannelsTab.qml', 'ChannelsAmountRow') + r'''
    Flickable {
        id: flick
        anchors.fill: parent
        contentHeight: 3000
        boundsBehavior: Flickable.StopAtBounds
        Column {
            width: 360
            ColumnLayout {
                width: 360
                spacing: 0
                BalanceRow { id: lnRow; label: '%(ln)s'; amount: app.amt; swatch: 'red'; explainTopic: 'lightning' }
                BalanceRow { id: plainRow; label: '%(ln)s'; amount: app.amt; swatch: 'blue' }
            }
            Item {
                id: canSend
                width: 360
                height: 120
''' % {'ln': t[0]} + send_row + r'''
            }
            ColumnLayout {
                x: 16
                width: 328
                M3ListGroup {
                    Layout.fillWidth: true
                    ChannelsAmountRow { id: chSend; title: '%(ch)s'; amount: app.amt; explainTopic: 'canSend' }
                    ChannelsAmountRow { id: chRecv; title: '%(ch)s'; amount: app.amt }
                }
            }
        }
    }
    function resetFlick() { flick.contentY = 0 }
    TextMetrics { id: firstProbe }
    function items() { return { lnRow: lnRow, plainRow: plainRow, canSend: canSend, chSend: chSend, chRecv: chRecv } }
    function pointOf(name, fx, fy) {
        if (name === 'chSendMargin') {   // on the row's left margin inside the card, 8 left of the row's text
            var m = chSend.mapToItem(app.contentItem, -8, chSend.height / 2)
            return JSON.stringify({ x: m.x, y: m.y })
        }
        var it = items()[name]
        var p = it.mapToItem(app.contentItem, it.width * fx, it.height * fy)
        return JSON.stringify({ x: p.x, y: p.y })
    }
    function infoOf(row) {
        // the M3InfoLabel under `row`: its label, its glyph and the button it puts on the row
        function find(item) {
            if (!item) return null
            if (item.iconSpace !== undefined && item.label !== undefined) return item
            for (var i = 0; i < item.children.length; i++) { var f = find(item.children[i]); if (f) return f }
            return null
        }
        var info = find(row)
        var l = info.label
        var lp = l.mapToItem(app.contentItem, 0, 0)
        var icon = null
        for (var i = 0; i < info.children.length; i++)
            if (info.children[i].iconName !== undefined) icon = info.children[i]
        var ip = icon.mapToItem(app.contentItem, 0, 0)
        var b = info.button
        var bp = b.mapToItem(app.contentItem, 0, 0)
        var rp = row.mapToItem(app.contentItem, 0, 0)
        // the first line of the label as laid out, measured apart (a TextEdit probe of the same font and width, then
        // the advance of that line's text without its trailing space)
        var first = splitOf(l)[0].replace(/\s+$/, '')
        firstProbe.font = l.font
        firstProbe.text = first
        return { label: { x: lp.x, y: lp.y, w: l.width, h: l.height, cw: l.contentWidth, ch: l.contentHeight,
                          lines: l.lineCount, truncated: l.truncated, line: l._style.line, text: l.text,
                          first: first, firstW: firstProbe.advanceWidth },
                 icon: { visible: icon.visible, x: ip.x, y: ip.y, w: icon.width, h: icon.height, size: icon.size },
                 button: { visible: b.visible, x: bp.x, y: bp.y, w: b.width, h: b.height, name: b.text },
                 row: { x: rp.x, y: rp.y, w: row.width, h: row.height } }
    }
''' + _MEASURE.replace('function texts(item, acc)', 'function texts(item, acc)') + r'''
    function measure() {
        return JSON.stringify({ textScale: m3.textScale,
            info: { lnRow: infoOf(lnRow), plainRow: infoOf(plainRow), canSend: infoOf(canSend), chSend: infoOf(chSend),
                    chRecv: infoOf(chRecv) },
            boxes: { lnRow: boxes(lnRow), canSend: boxes(canSend), chSend: boxes(chSend) } })
    }
}
''' % {'ch': t[2]}


def _run(lang, setting, system, actions=()):
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(_scene(lang))
        scene.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': setting, 'system': system, 'amount': '1 500 000', 'unit': 'sat', 'fiat': '', 'ccy': 'EUR',
                'ink': False, 'actions': list(actions)}
        proc = subprocess.run([sys.executable, '-c', _ACT_SCRIPT, M3, json.dumps(args), scene.name],
                              capture_output=True, text=True, env=env, timeout=300)
    finally:
        os.unlink(scene.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


class TestInfoRows(unittest.TestCase):
    """linter (the scene is cut out of the pages as text); the taps and swipes are real finger events"""

    def test_glyph_tap_swipe_and_name(self):
        """linter"""
        out = _run('en', 100, 1.0, actions=[
            {'do': 'tap', 'target': 'lnRow', 'dx': 0.9}, {'do': 'tap', 'target': 'canSend', 'dx': 0.95},
            {'do': 'tap', 'target': 'chSend', 'dx': 0.9}, {'do': 'tap', 'target': 'chSendMargin'},
            {'do': 'tap', 'target': 'plainRow', 'dx': 0.5}, {'do': 'tap', 'target': 'chRecv', 'dx': 0.5},
            {'do': 'swipe', 'target': 'lnRow'}, {'do': 'swipe', 'target': 'chSend'}])
        self.assertEqual([[['lightning', False]], [['canSend', False]], [['canSend', False]], [['canSend', False]],
                          [], [], [], []], out['acts'])
        for name in ('lnRow', 'canSend', 'chSend'):
            i = out['info'][name]
            with self.subTest(row=name):
                self.assertTrue(i['icon']['visible'])
                self.assertEqual((20, 20, 20), (i['icon']['w'], i['icon']['h'], i['icon']['size']))
                self.assertEqual(1, i['label']['lines'])
                # 4 dp after the label's text (one line: the label is as wide as its text), centred on its first line
                self.assertAlmostEqual(i['label']['x'] + i['label']['cw'] + 4, i['icon']['x'], delta=0.5)
                first = i['label']['y'] + (i['label']['h'] - i['label']['ch']) / 2
                self.assertAlmostEqual(first + (i['label']['line'] - 20) / 2, i['icon']['y'], delta=1.0)
                self.assertTrue(i['button']['visible'])
                self.assertEqual(i['label']['text'], i['button']['name'])
        ch = out['info']['chSend']
        # the button covers the row and its margins inside the card (16 to the sides, 12 above and below)
        self.assertEqual((ch['row']['x'] - 16, ch['row']['w'] + 32, ch['row']['h'] + 24),
                         (ch['button']['x'], ch['button']['w'], ch['button']['h']))
        for name in ('plainRow', 'chRecv'):
            self.assertFalse(out['info'][name]['icon']['visible'])
            self.assertFalse(out['info'][name]['button']['visible'])

    def test_swipe_down_at_the_top_of_the_page(self):
        """linter (the scene is cut out of the pages as text); review B, I1: the page is at its top, a swipe down
        that starts on an «ⓘ» row and ends inside it explains nothing; a tap on the same spot does (the control)"""
        out = _run('en', 100, 1.0, actions=[
            {'do': 'tap', 'target': 'lnRow', 'dx': 0.5, 'dy': 0.15},
            {'do': 'swipeDown', 'target': 'lnRow', 'dx': 0.5, 'dy': 0.15},
            {'do': 'swipeDown', 'target': 'canSend', 'dx': 0.5, 'dy': 0.15},
            {'do': 'swipeDown', 'target': 'chSend', 'dx': 0.5, 'dy': 0.15}])
        self.assertEqual([[['lightning', False]], [], [], []], out['acts'])


class TestInfoRowsLargeText(unittest.TestCase):
    """linter (the scene is cut out of the pages as text)"""

    def test_whole_at_every_size(self):
        """linter"""
        for lang in ('en', 'ru'):
            for setting, system in ((100, 1.0), (200, 1.0), (200, 1.3), (200, 2.0)):
                out = _run(lang, setting, system)
                # the labels with the glyph start their ink where the same labels without it do (the rows without
                # the glyph carry the same text: the ink depends on the letters)
                with self.subTest(lang=lang, scale=(setting, system), ink=True):
                    self.assertIsNotNone(out['ink']['plainRow'])
                    self.assertAlmostEqual(out['ink']['plainRow'], out['ink']['lnRow'], delta=1)
                    self.assertAlmostEqual(out['ink']['chRecv'], out['ink']['chSend'], delta=1)
                for name in ('lnRow', 'canSend', 'chSend'):
                    i = out['info'][name]
                    with self.subTest(lang=lang, scale=(setting, system), row=name):
                        self.assertFalse(i['label']['truncated'], i)
                        right = i['row']['x'] + i['row']['w'] + 0.5
                        self.assertLessEqual(i['label']['x'] + i['label']['w'], right, i)
                        self.assertLessEqual(i['icon']['x'] + i['icon']['w'], right, i)
                        self.assertGreaterEqual(i['label']['x'], i['row']['x'] - 0.5, i)
                        # the glyph 4 dp after the label's FIRST line, also when the label wraps (the phone, 150 %)
                        self.assertAlmostEqual(i['label']['x'] + i['label']['firstW'] + 4, i['icon']['x'], delta=1.5)
                        for b in out['boxes'][name]:
                            self.assertFalse(b['truncated'], b)
                            self.assertGreaterEqual(b['x'], -0.5, b)
                            self.assertLessEqual(b['x'] + b['w'], 360.5, b)
