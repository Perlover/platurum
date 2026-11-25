"""Platurum, track explain-money-b (BR-163, brief acceptance 1 and 4; plan v1 D7-D8, v2 E11): the rows with «ⓘ» of this
track — the Balance page's "Can receive" row, the Channels card's "You can receive" (ChannelsAmountRow with
explainTopic) and the channel page's ChannelAmountRow (18 dp glyph, the Freeze button keeps its own target) — and the
channel page's n/a words by the status code of its window.

linter: the scene cuts the components and the "Can receive" GridLayout out of BalanceDetailsPage.qml, ChannelsTab.qml
and ChannelDetailsPage.qml AS TEXT (the pages need the whole app), and the page's function _naText; the controls they use
are the real files (M3InfoLabel, M3SwipeGuard, M3Icon, M3Amount, M3Button). The runner and the stubs are
test_qml_amounts_never_cut's, the finger actions test_explain_money_rows' (QTest).
- TestRows: the glyph (20 x 20 at the wallet's rows, 18 x 18 at the channel's) 4 dp after its label's first line,
  centred on it; a tap on a row calls app.explainMoney(topic, false[, channelid]) once; a tap on the Freeze button
  calls only the Freeze action; the row's tap target ends before the Freeze button; a row without explainShown has no
  glyph and no button; a swipe that starts on a row calls nothing.
- TestLargeText: at x1, x2, x2.6, x4, English and Russian labels: the label whole, inside its row with the glyph.
- TestNaWords (F2): the n/a word of every field code (plan v1 D7), English, written here by hand.
Expected values: the design's numbers (20 / 18 dp, 4 dp, design-v2 3, 4.1), the window (360), the labels written here.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .test_qml_amounts_never_cut import M3, _MEASURE, _component, _enclosing
from .test_explain_money_rows import _ACT_SCRIPT

LABELS = {'en': ('Can receive', 'You can receive', 'Capacity', 'Can send'),
          'ru': ('Можно получить', 'Можно получить', 'Ёмкость', 'Можно отправить')}


def _na_function():
    """the page's function _naText (linter: cut out of ChannelDetailsPage.qml as text)"""
    src = open(os.path.join(M3, 'ChannelDetailsPage.qml'), encoding='utf-8').read()
    start = src.index('    function _naText(field) {')
    end = src.index('\n    }\n', start) + len('\n    }\n')
    return src[start:end]


def _scene(lang):
    t = LABELS[lang]
    recv_row = _enclosing('BalanceDetailsPage.qml', 'GridLayout', 'id: receiveRow')
    recv_row = recv_row.replace("qsTranslate('BalanceDetails', 'Can receive')", "'%s'" % t[0])
    scene = r'''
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
    function explainMoney(topic, replace, channelid) {
        calls.push(channelid === undefined ? [topic, replace] : [topic, replace, channelid])
    }
    function clearCalls() { calls = [] }
    function callsJson() { return JSON.stringify(calls) }
''' + _na_function() + _component('ChannelsTab.qml', 'ChannelsAmountRow') \
        + _component('ChannelDetailsPage.qml', 'ChannelAmountRow') + r'''
    Flickable {
        id: flick
        anchors.fill: parent
        contentHeight: 3000
        boundsBehavior: Flickable.StopAtBounds
        Column {
            width: 360
            Item {
                id: canRecv
                width: 360
                height: 120
''' + recv_row + r'''
            }
            ColumnLayout {
                x: 16
                width: 328
                M3ListGroup {
                    Layout.fillWidth: true
                    ChannelsAmountRow { id: chRecv; title: '%(ch)s'; amount: app.amt; explainTopic: 'canReceive' }
                }
            }
            ColumnLayout {
                x: 16
                width: 328
                M3ListGroup {
                    Layout.fillWidth: true
                    ChannelAmountRow { id: capRow; label: '%(cap)s'; amount: app.amt; explainShown: true
                        onExplainClicked: app.explainMoney('channel.capacity', false, 'cid1') }
                    ChannelAmountRow { id: sendRow; label: '%(send)s'; amount: app.amt; explainShown: true
                        showFreeze: true
                        onExplainClicked: app.explainMoney('channel.canSend', false, 'cid1')
                        onFreezeClicked: app.calls.push(['freeze']) }
                    ChannelAmountRow { id: plainRow; label: '%(send)s'; amount: app.amt; showFreeze: true
                        onExplainClicked: app.explainMoney('channel.canSend', false, 'cid1')
                        onFreezeClicked: app.calls.push(['freeze']) }
                }
            }
        }
    }
    function resetFlick() { flick.contentY = 0 }
    TextMetrics { id: firstProbe }
    function items() { return { canRecv: canRecv, chRecv: chRecv, capRow: capRow, sendRow: sendRow, plainRow: plainRow } }
    function freezeOf(row) {
        function byText(item) {
            if (!item) return null
            if (item.text === 'Freeze' && item.clicked !== undefined) return item
            for (var i = 0; i < item.children.length; i++) { var f = byText(item.children[i]); if (f) return f }
            return null
        }
        return byText(row)
    }
    function pointOf(name, fx, fy) {
        if (name === 'sendFreeze' || name === 'plainFreeze') {
            var b = freezeOf(name === 'sendFreeze' ? sendRow : plainRow)
            var q = b.mapToItem(app.contentItem, b.width / 2, b.height / 2)
            return JSON.stringify({ x: q.x, y: q.y })
        }
        var it = items()[name]
        var p = it.mapToItem(app.contentItem, it.width * fx, it.height * fy)
        return JSON.stringify({ x: p.x, y: p.y })
    }
    function infoOf(row) {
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
        var first = splitOf(l)[0].replace(/\s+$/, '')
        firstProbe.font = l.font
        firstProbe.text = first
        var fz = freezeOf(row)
        var fp = fz ? fz.mapToItem(app.contentItem, 0, 0) : null
        return { label: { x: lp.x, y: lp.y, w: l.width, h: l.height, cw: l.contentWidth, ch: l.contentHeight,
                          lines: l.lineCount, truncated: l.truncated, line: l._style.line, text: l.text,
                          firstW: firstProbe.advanceWidth },
                 icon: { visible: icon.visible, x: ip.x, y: ip.y, w: icon.width, h: icon.height, size: icon.size },
                 button: { visible: b.visible, x: bp.x, y: bp.y, w: b.width, h: b.height, name: b.text },
                 row: { x: rp.x, y: rp.y, w: row.width, h: row.height },
                 freeze: fz ? { x: fp.x, w: fz.width, visible: fz.visible } : null }
    }
''' + _MEASURE + r'''
    function measure() {
        var na = {}
        var codes = ['', 'offline', 'connecting', 'frozen', 'trampoline', 'closing', 'notopen']
        for (var i = 0; i < codes.length; i++)
            na[codes[i]] = app._naText(codes[i])
        return JSON.stringify({ textScale: m3.textScale, na: na,
            info: { canRecv: infoOf(canRecv), chRecv: infoOf(chRecv), capRow: infoOf(capRow), sendRow: infoOf(sendRow),
                    plainRow: infoOf(plainRow) },
            boxes: { canRecv: boxes(canRecv), chRecv: boxes(chRecv), capRow: boxes(capRow), sendRow: boxes(sendRow) } })
    }
}
'''
    for key, text in (('%(ch)s', t[1]), ('%(cap)s', t[2]), ('%(send)s', t[3])):
        scene = scene.replace(key, text)
    return scene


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


class TestRows(unittest.TestCase):
    """linter (the scene is cut out of the pages as text); the taps and swipes are real finger events"""

    def test_glyph_taps_freeze_and_swipe(self):
        """linter"""
        out = _run('en', 100, 1.0, actions=[
            {'do': 'tap', 'target': 'canRecv', 'dx': 0.9}, {'do': 'tap', 'target': 'chRecv', 'dx': 0.9},
            {'do': 'tap', 'target': 'capRow', 'dx': 0.5}, {'do': 'tap', 'target': 'sendRow', 'dx': 0.3},
            {'do': 'tap', 'target': 'sendFreeze'}, {'do': 'tap', 'target': 'plainRow', 'dx': 0.3},
            {'do': 'tap', 'target': 'plainFreeze'},
            {'do': 'swipe', 'target': 'canRecv'}, {'do': 'swipe', 'target': 'sendRow', 'dx': 0.3}])
        self.assertEqual([[['canReceive', False]], [['canReceive', False]], [['channel.capacity', False, 'cid1']],
                          [['channel.canSend', False, 'cid1']], [['freeze']], [], [['freeze']], [], []], out['acts'])
        for name, size in (('canRecv', 20), ('chRecv', 20), ('capRow', 18), ('sendRow', 18)):
            i = out['info'][name]
            with self.subTest(row=name):
                self.assertTrue(i['icon']['visible'])
                self.assertEqual((size, size, size), (i['icon']['w'], i['icon']['h'], i['icon']['size']))
                self.assertEqual(1, i['label']['lines'])
                self.assertAlmostEqual(i['label']['x'] + i['label']['cw'] + 4, i['icon']['x'], delta=0.5)
                first = i['label']['y'] + (i['label']['h'] - i['label']['ch']) / 2
                self.assertAlmostEqual(first + (i['label']['line'] - size) / 2, i['icon']['y'], delta=1.0)
                self.assertTrue(i['button']['visible'])
                self.assertEqual(i['label']['text'], i['button']['name'])
        s = out['info']['sendRow']
        # the row's target ends 8 dp before the Freeze button (its spacing): the button keeps its own 48 dp target
        self.assertEqual(s['freeze']['x'] - 8, s['button']['x'] + s['button']['w'])
        self.assertEqual((s['row']['x'], s['row']['h']), (s['button']['x'], s['button']['h']))
        p = out['info']['plainRow']
        self.assertEqual((False, False), (p['icon']['visible'], p['button']['visible']))


class TestLargeText(unittest.TestCase):
    """linter (the scene is cut out of the pages as text)"""

    def test_whole_at_every_size(self):
        """linter"""
        for lang in ('en', 'ru'):
            for setting, system in ((100, 1.0), (200, 1.0), (200, 1.3), (200, 2.0)):
                out = _run(lang, setting, system)
                for name in ('canRecv', 'chRecv', 'capRow', 'sendRow'):
                    i = out['info'][name]
                    with self.subTest(lang=lang, scale=(setting, system), row=name):
                        self.assertFalse(i['label']['truncated'], i)
                        right = i['row']['x'] + i['row']['w'] + 0.5
                        if i['freeze'] and i['freeze']['visible']:
                            right = i['freeze']['x'] + 0.5
                        self.assertLessEqual(i['label']['x'] + i['label']['w'], right, i)
                        self.assertLessEqual(i['icon']['x'] + i['icon']['w'], right, i)
                        self.assertAlmostEqual(i['label']['x'] + i['label']['firstW'] + 4, i['icon']['x'], delta=1.5)
                        for b in out['boxes'][name]:
                            self.assertFalse(b['truncated'], b)
                            self.assertGreaterEqual(b['x'], -0.5, b)
                            self.assertLessEqual(b['x'] + b['w'], 360.5, b)


class TestNaWords(unittest.TestCase):
    """F2, linter (the page's _naText is cut out of ChannelDetailsPage.qml as text)"""

    def test_every_code(self):
        """linter"""
        out = _run('en', 100, 1.0)
        self.assertEqual({'': 'n/a (channel not open)', 'offline': 'n/a (offline)', 'connecting': 'n/a (connecting)',
                          'frozen': 'n/a (frozen)', 'trampoline': 'n/a (trampoline)', 'closing': 'n/a (closing)',
                          'notopen': 'n/a (channel not open)'}, out['na'])
