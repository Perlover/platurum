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
- TestPageWiring (review round 1: review A finding 1, review B finding 1): the channel page's own rows block — its four
  ChannelAmountRows with their bindings, its `_ws` and `_naText`, cut out of ChannelDetailsPage.qml as text (without
  the capacity bar, which is not a row) — driven by what the REAL QEChannelDetails gives for real channels (the
  `chstates`, `3` and trampoline wallets of explain_money_scene, + a REDEEMED channel and a channel backup): per
  channel and row, the amount drawn iff its side's field code is '' (else the n/a word of that code), the amount
  object the row takes (the snapshot's canSendShown / canReceiveShown where its side has a status, else the direct
  read), the glyph iff its side has a status (Capacity always), and the topic and channel a real tap passes; and the
  Channels card's two rows (cut out of ChannelsTab.qml): the topic each passes, no glyph without Lightning. The rule
  per row is written here by hand from plan v1 D7 / v2 D7 (the n/a words by hand, as TestNaWords).
Track trampoline-ui (BR-192, plan D4): the core's code 'trampoline' (a channel it freezes for sending without the map)
reads «n/a (frozen)» — the app shows no trampoline; the trampoline wallet stays, as the core can still give the code.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from electrum.lnchannel import ChannelState

from .. import ElectrumTestCase
from .test_qml_amounts_never_cut import M3, _MEASURE, _block_from, _component, _enclosing
from .test_explain_money_rows import _ACT_SCRIPT
from .qt_util import create_qcoreapplication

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
                          'frozen': 'n/a (frozen)', 'trampoline': 'n/a (frozen)', 'closing': 'n/a (closing)',
                          'notopen': 'n/a (channel not open)'}, out['na'])


# ---------------------------------------------------------------- the page's wiring (review round 1)

SAT = 1000
NA = {'offline': 'n/a (offline)', 'connecting': 'n/a (connecting)', 'frozen': 'n/a (frozen)',
      'trampoline': 'n/a (frozen)', 'closing': 'n/a (closing)', 'notopen': 'n/a (channel not open)'}
PAGE_TOPICS = {'Capacity': 'channel.capacity', 'Local balance': 'channel.local', 'Can send': 'channel.canSend',
               'Can receive': 'channel.canReceive'}
TAB_TOPICS = {'You can send': 'canSend', 'You can receive': 'canReceive'}
FIGURES = ('capacity', 'localCapacity', 'canSend', 'canReceive', 'canSendShown', 'canReceiveShown')


def _page_rows():
    """linter: the channel page's rows, cut out of ChannelDetailsPage.qml as text — its `_ws` and `_naText` (from the
    `_ws` line to the end of `_naText`) and the M3ListGroup of the four ChannelAmountRows without the capacity bar's
    Item (the bar reads the ChannelDetails enum and is not a row) — and the Channels card's two ChannelsAmountRows, cut
    out of ChannelsTab.qml"""
    src = open(os.path.join(M3, 'ChannelDetailsPage.qml'), encoding='utf-8').read()
    start = src.index('    readonly property var _ws: channeldetails.walletStatus')
    head = src[start:src.index('\n    }\n', src.index('    function _naText(field) {', start)) + len('\n    }\n')]
    group = _enclosing('ChannelDetailsPage.qml', 'M3ListGroup', "label: qsTranslate('ChannelDetails', 'Capacity')")
    item = group.rfind('Item {', 0, group.index('M3ChannelBar {'))
    bar = _block_from(group, group.rfind('\n', 0, item) + 1)
    group = group.replace(bar, '', 1)
    assert group.count('ChannelAmountRow {') == 4 and 'M3ChannelBar' not in group, group
    tab = '\n'.join(_enclosing('ChannelsTab.qml', 'ChannelsAmountRow', "title: qsTranslate('Channels', '%s')" % t)
                    for t in TAB_TOPICS)
    assert tab.count('ChannelsAmountRow {') == 2, tab
    return head, group, tab


def _page_scene(chans):
    head, group, tab = _page_rows()
    return r'''
ApplicationWindow {
    id: app
    width: 360
    height: 1400
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    property var calls: []
    function explainMoney(topic, replace, channelid) {
        calls.push(channelid === undefined ? [topic, replace] : [topic, replace, channelid])
    }
    function clearCalls() { calls = [] }
    function callsJson() { return JSON.stringify(calls) }
    readonly property var chans: ''' + json.dumps(chans) + r'''
''' + _component('ChannelsTab.qml', 'ChannelsAmountRow') + _component('ChannelDetailsPage.qml', 'ChannelAmountRow') + r'''
    Flickable {
        id: flick
        anchors.fill: parent
        contentHeight: col.implicitHeight + 400
        boundsBehavior: Flickable.StopAtBounds
        Column {
            id: col
            width: 360
            // one channel page's rows per recorded channel: `root` and `channeldetails` as on the page (the stub serves
            // what the real QEChannelDetails gave for that channel)
            Repeater {
                id: pages
                model: app.chans
                delegate: ColumnLayout {
                    id: root
                    x: 16
                    width: 328
                    property var ch: modelData
                    property string channelid: ch.cid
''' + head + r'''
                    QtObject {
                        id: channeldetails
                        readonly property var walletStatus: root.ch.ws
                        readonly property bool isOpen: root.ch.isOpen
                        readonly property bool frozenForSending: root.ch.frozenForSending
                        readonly property bool frozenForReceiving: root.ch.frozenForReceiving
                        readonly property var capacity: root.ch.figures.capacity
                        readonly property var localCapacity: root.ch.figures.localCapacity
                        readonly property var canSend: root.ch.figures.canSend
                        readonly property var canReceive: root.ch.figures.canReceive
                        readonly property var canSendShown: root.ch.figures.canSendShown
                        readonly property var canReceiveShown: root.ch.figures.canReceiveShown
                    }
''' + group + r'''
                }
            }
            // the Channels card's rows, with Lightning and without
            Repeater {
                id: tabs
                model: [true, false]
                delegate: ColumnLayout {
                    id: root
                    x: 16
                    width: 328
                    readonly property bool _lightning: modelData
                    M3ListGroup {
                        Layout.fillWidth: true
''' + tab + r'''
                    }
                }
            }
        }
    }
    function resetFlick() { flick.contentY = 0 }
    function findAll(item, pred, acc) {
        if (!item)
            return acc
        if (pred(item))
            acc.push(item)
        for (var i = 0; i < item.children.length; i++)
            findAll(item.children[i], pred, acc)
        return acc
    }
    function pageRows(i) {
        return findAll(pages.itemAt(i), function(x) {
            return x.naText !== undefined && x.showFreeze !== undefined && x.explainShown !== undefined }, [])
    }
    function tabRows(i) {
        return findAll(tabs.itemAt(i), function(x) { return x.explainTopic !== undefined && x.title !== undefined }, [])
    }
    function labelOf(row) { return row.title !== undefined ? row.title : row.label }
    // 'p<i>:<label>' (a page's row) or 't<i>:<title>' (a Channels card's row)
    function rowByName(name) {
        var at = name.indexOf(':')
        var i = parseInt(name.slice(1, at))
        var rows = name[0] === 'p' ? pageRows(i) : tabRows(i)
        for (var k = 0; k < rows.length; k++)
            if (labelOf(rows[k]) === name.slice(at + 1))
                return rows[k]
        return null
    }
    // the point of a row in window coordinates, the page scrolled so that the row is in the window
    function pointOf(name, fx, fy) {
        var row = rowByName(name)
        var y = row.mapToItem(flick.contentItem, 0, 0).y
        flick.contentY = Math.max(0, Math.min(y - 300, flick.contentHeight - flick.height))
        var q = row.mapToItem(app.contentItem, row.width * fx, row.height * fy)
        return JSON.stringify({ x: q.x, y: q.y })
    }
    // what a row draws: its glyph and button, the amount (its Loader) or the n/a text, the amount object it took
    function stateOf(row) {
        var info = findAll(row, function(x) { return x.iconSpace !== undefined && x.label !== undefined }, [])[0]
        var glyph = null
        for (var i = 0; i < info.children.length; i++)
            if (info.children[i].iconName !== undefined)
                glyph = info.children[i]
        var drawn = findAll(row, function(x) {
            return x.text !== undefined && x.lineCount !== undefined && x.visible && x.text !== '' }, [])
            .map(function(t) { return t.text })
        var loader = findAll(row, function(x) { return x.sourceComponent !== undefined && x.active !== undefined }, [])[0]
        return { label: labelOf(row), glyph: glyph.visible, button: info.button.visible,
                 amountTag: row.amount ? (row.amount.tag !== undefined ? row.amount.tag : '') : null,
                 amountDrawn: loader.visible && loader.item !== null,
                 naText: row.naText !== undefined ? row.naText : null,
                 naDrawn: row.naText !== undefined ? drawn.indexOf(row.naText) >= 0 : null }
    }
    function measure() {
        var out = { info: {}, pages: [], tabs: [] }
        for (var i = 0; i < pages.count; i++)
            out.pages.push(pageRows(i).map(stateOf))
        for (var j = 0; j < tabs.count; j++)
            out.tabs.push(tabRows(j).map(stateOf))
        return JSON.stringify(out)
    }
}
'''


def _run_qml(qml, actions, setting=100, system=1.0, timeout=600):
    """rows_b's runner (_run) for a given scene text"""
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(qml)
        scene.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': setting, 'system': system, 'amount': '1 500 000', 'unit': 'sat', 'fiat': '', 'ccy': 'EUR',
                'ink': False, 'actions': list(actions)}
        proc = subprocess.run([sys.executable, '-c', _ACT_SCRIPT, M3, json.dumps(args), scene.name],
                              capture_output=True, text=True, env=env, timeout=timeout)
    finally:
        os.unlink(scene.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


class TestPageWiring(ElectrumTestCase):
    """linter (the page's rows block and the Channels card's rows are cut out of the product files as text); the
    channels, their maps and the page object's figures are recorded from the real code, the taps are real finger
    events"""
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def record(self):
        """per channel: what the page reads of its REAL QEChannelDetails — walletStatus (= QEWallet.explainChannel),
        isOpen, the freeze flags, and its figures (each tagged with its name: the row's amount object is told apart)"""
        from electrum.gui.qml.qechanneldetails import QEChannelDetails
        from .explain_money_scene import build_case
        from .qt_util import delete_qobject

        def tagged(name, msat):
            return dict(tag=name, satsInt=msat // 1000, msatsInt=msat, isEmpty=False, isMax=False)
        chans = []
        for case in ('chstates', '3', 'tramp'):
            kit, qw = build_case(self, '3' if case == 'tramp' else case)
            if case == 'tramp':   # bob 'tramp' (the field 'trampoline'), carol offline: sheet_b's tramp1
                kit.trampoline(trampoline_peers=(0,))
            if case == '3':
                # a REDEEMED channel (no row in the snapshot: its map is {}) and a channel backup (Local only)
                kit.chan(0, local_msat=200_000 * SAT, remote_msat=200_000 * SAT, state=ChannelState.REDEEMED)
                kit.add_backups(1)
            qw._balance_changed()
            for chan in kit.me.channels.values():
                ds = QEChannelDetails()
                ds.wallet = qw
                ds.channelid = chan.channel_id.hex()
                self.addCleanup(delete_qobject, ds)
                self.addCleanup(ds.unregister_callbacks)
                name = 'redeemed' if chan.get_state() == ChannelState.REDEEMED \
                    else kit.me.lnpeermgr.get_node_alias(chan.node_id)
                chans.append(dict(name=case + '/' + name, cid=chan.channel_id.hex(), ws=ds.walletStatus,
                                  isOpen=ds.isOpen, frozenForSending=ds.frozenForSending,
                                  frozenForReceiving=ds.frozenForReceiving,
                                  figures={f: tagged(f, getattr(ds, f).msatsInt) for f in FIGURES}))
            for cid in kit.me._channel_backups:
                # (a QEChannelDetails needs a real backup object: the page's own reads of a backup set by hand — not
                # open, nothing frozen; its map is the wallet's)
                chans.append(dict(name=case + '/backup', cid=cid.hex(), ws=qw.explainChannel(cid.hex()), isOpen=False,
                                  frozenForSending=False, frozenForReceiving=False,
                                  figures={f: tagged(f, 0) for f in FIGURES}))
        return json.loads(json.dumps(chans))

    async def test_rows_by_the_snapshot(self):
        """linter"""
        chans = self.record()
        by_name = {c['name']: c for c in chans}
        # the states the rule below needs were produced: every field code, a side without a status
        fields = {c['ws'][side]['field'] for c in chans for side in ('send', 'recv') if c['ws'].get(side)}
        self.assertEqual({''} | set(NA), fields)
        self.assertEqual({}, by_name['3/redeemed']['ws'])
        self.assertEqual(('backup', None, None), (by_name['3/backup']['ws']['local']['status'],
                                                  by_name['3/backup']['ws']['send'], by_name['3/backup']['ws']['recv']))
        acts = [dict(do='tap', target='p%d:%s' % (i, label), dx=0.3) for i in range(len(chans)) for label in PAGE_TOPICS]
        acts += [dict(do='tap', target='t%d:%s' % (i, title), dx=0.3) for i in (0, 1) for title in TAB_TOPICS]
        out = _run_qml(_page_scene(chans), acts)
        taps = dict(zip([a['target'] for a in acts], out['acts']))
        self.assertEqual(len(chans), len(out['pages']))
        for i, (c, rows) in enumerate(zip(chans, out['pages'])):
            ws = c['ws']
            got = {r['label']: r for r in rows}
            self.assertEqual(set(PAGE_TOPICS), set(got))
            for label, topic in PAGE_TOPICS.items():
                r = got[label]
                # the rule of the row, by hand (plan v1 D7, v2 D7): (glyph, amount object, amount drawn, n/a word)
                if label == 'Capacity':
                    has, tag, shown, na = True, 'capacity', True, None
                elif label == 'Local balance':
                    has, tag, shown, na = bool(ws.get('local')), 'localCapacity', c['isOpen'], NA['notopen']
                else:
                    key, figure = ('send', 'canSend') if label == 'Can send' else ('recv', 'canReceive')
                    side = ws.get(key)
                    if side:   # the status of its window: the snapshot's figure, the n/a word of its field code
                        has, tag, shown = True, figure + 'Shown', side['field'] == ''
                        na = NA[side['field']] if side['field'] else None
                    else:      # no status in the snapshot: the page's former rule, no glyph
                        frozen = c['frozenForSending'] if key == 'send' else c['frozenForReceiving']
                        has, tag, shown = False, figure, c['isOpen'] and not frozen
                        na = NA['frozen'] if c['isOpen'] else NA['notopen']
                with self.subTest(channel=c['name'], row=label):
                    self.assertEqual(tag, r['amountTag'])
                    self.assertEqual((shown, not shown), (r['amountDrawn'], r['naDrawn']))
                    if not shown:
                        self.assertEqual(na, r['naText'])
                    self.assertEqual((has, has), (r['glyph'], r['button']))
                    self.assertEqual([[topic, False, c['cid']]] if has else [], taps['p%d:%s' % (i, label)])
        self.assertEqual(2, len(out['tabs']))
        for i, (lightning, rows) in enumerate(zip((True, False), out['tabs'])):
            got = {r['label']: r for r in rows}
            for title, topic in TAB_TOPICS.items():
                with self.subTest(card=lightning, row=title):
                    self.assertEqual((lightning, lightning), (got[title]['glyph'], got[title]['button']))
                    self.assertEqual([[topic, False]] if lightning else [], taps['t%d:%s' % (i, title)])
