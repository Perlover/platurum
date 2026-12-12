"""Platurum (BR-156): shared tools of the QML cells of the explanation windows.

- record_maps(testcase): the maps of QEWallet.explainMoney RECORDED from the real code over real channels (MockLNWallet
  + create_test_channels, the sample wallets of design-v2 mockups-v2/src/model.py: 0, 1, 3 with one offline, 7, backups
  only, rare states), never written by hand (plan v2, finding 11).
- run_sheet(...): the REAL ExplainMoneySheet.qml (with M3BottomSheet, the app's Material style, the real QEConfig for
  the formatting of amounts in sat / BTC and the text scale, the app's translator over the shipped catalog compiled by
  the shipped compiler) in a subprocess, in a phone-sized window with the phone's status / navigation bars; for every
  language x unit x job it opens the window, lets it slide in, and returns what it shows: the body's visible height and
  the content height (the "screens" of the budget), the texts with their fonts (the glyph coverage is checked in the
  subprocess with QTextLayout, font fallback included), the rows of the "Right now" block and the flags.
  The factory app.explainMoney(topic, replace) of main.qml is cut out of main.qml AS TEXT (a linter part of the scene).
"""
import json
import os
import subprocess
import sys

from electrum.lnchannel import ChannelState, PeerState

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# the phone of the screenshots: 360 x 800 dp, status bar 24, navigation bar 48 (the emulator's values)
PHONE = dict(width=360, height=800, status=24, nav=48)


def mirror_from_main_qml():
    """the window's mirroring of main.qml (BR-138, track rtl-mirror): its two LayoutMirroring lines (linter: cut out of
    the product file as text; the scene's window then mirrors as the app's does, by Config.layoutRightToLeft)"""
    src = open(os.path.join(M3, 'main.qml'), encoding='utf-8').read()
    lines = [ln for ln in src.splitlines() if ln.startswith('    LayoutMirroring.')]
    if len(lines) != 2:
        raise AssertionError(f'main.qml: expected the two LayoutMirroring lines of the window, found {lines!r}')
    return '\n'.join(lines)


def factory_from_main_qml():
    """the explanation-window factory of main.qml (linter: cut out of the product file as text)"""
    src = open(os.path.join(M3, 'main.qml'), encoding='utf-8').read()
    start = src.index('    // Platurum (BR-156, BR-163): the explanation window')
    fn = src.index('    function explainMoney(topic, replace, channelid, invoice) {', start)
    end = src.index('\n    }\n', fn) + len('\n    }\n')
    return src[start:end]


# ---------------------------------------------------------------- the sample wallets (model.py, as real channels)

M = 1000  # msat per sat
ALICE = dict(local_msat=640_000 * M, remote_msat=360_000 * M, peer_limit_msat=450_000 * M, reserve_sat=10_000)
BOB = dict(local_msat=236_500_480, remote_msat=163_499_520, reserve_sat=4_000)
CAROL = dict(local_msat=312_000 * M, remote_msat=208_000 * M, peer_state=PeerState.DISCONNECTED, reserve_sat=5_200)
CASES = {
    '0': [],
    '1': [('regtest-alice', ALICE)],
    '3': [('regtest-alice', ALICE), ('regtest-bob', BOB), ('regtest-carol', CAROL)],
    '7': [('regtest-alice', ALICE), ('regtest-bob', BOB),
          ('regtest-dave', dict(local_msat=171_000 * M, remote_msat=129_000 * M, reserve_sat=4_000)),
          ('regtest-erin', dict(local_msat=120_000 * M, remote_msat=120_000 * M, initiator=False, reserve_sat=1_200)),
          ('regtest-frank', dict(local_msat=64_500 * M, remote_msat=135_500 * M, initiator=False, reserve_sat=1_000,
                                 flight=20_000 * M)),
          ('regtest-carol', CAROL),
          ('regtest-grace', dict(local_msat=95_000 * M, remote_msat=105_000 * M, frozen=True))],
    'backups': [],
    # the 3 channels while the core is in its trampoline mode (no map of the network), every peer a trampoline node: the
    # map says trampoline: true; the window shows nothing of it (track trampoline-ui, BR-192: sheet_b's C-render)
    '3tramp': [('regtest-alice', ALICE), ('regtest-bob', BOB), ('regtest-carol', CAROL)],
    'rare': [('regtest-alice', ALICE),
             ('regtest-ivan', dict(local_msat=150_000 * M, remote_msat=50_000 * M, state=ChannelState.OPENING)),
             ('regtest-henry', dict(local_msat=210_000 * M, remote_msat=190_000 * M, state=ChannelState.CLOSING)),
             ('regtest-leo', dict(local_msat=120_000 * M, remote_msat=180_000 * M, state=ChannelState.SHUTDOWN)),
             ('regtest-judy', dict(local_msat=199_000 * M, remote_msat=1_000 * M, initiator=False)),
             ('regtest-kate', dict(local_msat=50_000 * M, remote_msat=150_000 * M, max_htlcs=1, flight=1_000 * M))],
    # every channel out of the calculation (design-v2 5.5, "all out"): one channel, offline — the phone's ordinary
    # state right after start (review B, I2)
    '1off': [('regtest-carol', CAROL)],
    # a channel the user did not open, a payment in flight that took all it could give: its side without the payment
    # is the reserve (hold 'below' with an HTLC in flight; review A, F2)
    'inflight': [('regtest-mia', dict(local_msat=101_000 * M, remote_msat=100_000 * M, initiator=False,
                                      reserve_sat=1_000, flight=100_000 * M))],
    # BR-293 (review A of light-trio, F6): channel rows but no OPEN channel — the user's first channel, still opening;
    # channels that are closing only (one still in Lightning, one already out). Not in record_maps' default cases.
    'opening': [('regtest-ivan', dict(local_msat=150_000 * M, remote_msat=50_000 * M, state=ChannelState.OPENING))],
    'closing': [('regtest-leo', dict(local_msat=120_000 * M, remote_msat=180_000 * M, state=ChannelState.SHUTDOWN)),
                ('regtest-henry', dict(local_msat=210_000 * M, remote_msat=190_000 * M, state=ChannelState.CLOSING))],
    # BR-163: a channel in every status of the channel windows (design-v2 4.4, 5.2): frozen for receiving, connecting,
    # force-closed by the peer while offline / while counted, frozen for sending, opening, closing (in and out of
    # Lightning), closed; our reserve set where the receive side is drawn. Not in record_maps' default cases (part A's
    # S1 walks those).
    'chstates': [('regtest-nina', dict(local_msat=200_000 * M, remote_msat=300_000 * M, frozen_r=True,
                                       recv_reserve_sat=3_000)),
                 ('regtest-omar', dict(local_msat=200_000 * M, remote_msat=200_000 * M,
                                       peer_state=PeerState.REESTABLISHING)),
                 ('regtest-pia', dict(local_msat=200_000 * M, remote_msat=200_000 * M,
                                      peer_state=PeerState.DISCONNECTED, txid='05' * 32)),
                 ('regtest-quin', dict(local_msat=250_000 * M, remote_msat=150_000 * M, txid='06' * 32,
                                       recv_reserve_sat=1_500)),
                 ('regtest-rita', dict(local_msat=200_000 * M, remote_msat=200_000 * M, frozen=True)),
                 ('regtest-ivan', dict(local_msat=150_000 * M, remote_msat=50_000 * M, state=ChannelState.OPENING)),
                 ('regtest-leo', dict(local_msat=120_000 * M, remote_msat=180_000 * M, state=ChannelState.SHUTDOWN)),
                 ('regtest-henry', dict(local_msat=210_000 * M, remote_msat=190_000 * M, state=ChannelState.CLOSING)),
                 ('regtest-sam', dict(local_msat=100_000 * M, remote_msat=100_000 * M, state=ChannelState.CLOSED))],
}


def build_case(testcase, case):
    """the wallet of `case` with real channels; returns (kit, QEWallet)"""
    from electrum.gui.qml.qewallet import QEWallet
    from ..explain_money_helpers import ChannelKit
    from .qt_util import delete_qobject
    spec = CASES[case]
    kit = ChannelKit(testcase, n_peers=max(1, len(spec)))
    aliases = {}
    for i, (name, kw) in enumerate(spec):
        kw = dict(kw)
        flight = kw.pop('flight', 0)
        frozen = kw.pop('frozen', False)
        frozen_r = kw.pop('frozen_r', False)
        txid = kw.pop('txid', None)
        chan = kit.chan(i, **kw)
        aliases[chan.node_id] = name
        if flight:
            kit.htlc_out(chan, flight)
        if frozen:
            chan.storage['frozen_for_sending'] = True
        if frozen_r:
            chan.storage['frozen_for_receiving'] = True
        if txid:
            chan.unconfirmed_closing_txid = txid
    if case == 'backups':
        kit.add_backups(2)
    if case == '3tramp':
        kit.trampoline(trampoline_peers=range(len(spec)))
    kit.me.lnpeermgr.get_node_alias = lambda node_id: aliases.get(node_id)   # the alias the gossip would give
    qw = QEWallet(kit.me.wallet)
    testcase.addCleanup(delete_qobject, qw)
    testcase.addCleanup(qw.unregister_callbacks)
    return kit, qw


def record_maps(testcase, cases=tuple(c for c in CASES if c not in ('3tramp', 'chstates', 'opening', 'closing'))):
    """{case: {'canSend': map, 'lightning': map, 'figures': {...}}} from the real QEWallet.explainMoney"""
    out = {}
    for case in cases:
        kit, qw = build_case(testcase, case)
        out[case] = record_wallet(kit, qw)
    return json.loads(json.dumps(out))   # plain JSON (what QML receives)


def record_wallet(kit, qw):
    """the maps of one wallet: its two (BR-163: three) windows, the windows of each channel (by its alias), and the
    figures the pages show"""
    channels = {}
    for chan in kit.me.channels.values():
        name = kit.me.lnpeermgr.get_node_alias(chan.node_id) or chan.channel_id.hex()[:16]
        channels[name] = dict(qw.explainChannel(chan.channel_id.hex()), cid=chan.channel_id.hex())
    return {'canSend': qw.explainMoney('canSend', []), 'lightning': qw.explainMoney('lightning', []),
            'canReceive': qw.explainMoney('canReceive', []), 'channels': channels,
            'figures': {'lightning': qw.lightningBalance.satsInt, 'canSend': qw.lightningCanSend.satsInt,
                        'frozen': qw.lightningBalanceFrozen.satsInt, 'canReceive': qw.lightningCanReceive.satsInt,
                        # BR-540 (receive-parts-ui): M, the «Can receive» figure of the pages and of the window's link
                        'canReceiveParts': qw.lightningCanReceiveParts.satsInt}}



# ---------------------------------------------------------------- the scene

_SCRIPT = r'''
import faulthandler, importlib.util, json, os, sys, tempfile, time
faulthandler.dump_traceback_later(int(os.environ.get('EXPLAIN_SCENE_WATCHDOG', '840')), exit=True)
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QPointF, Qt, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont, QFontDatabase, QTextLayout
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtTest import QTest
from electrum import i18n
from electrum.simple_config import SimpleConfig
from electrum.gui.common_qt.i18n import ElectrumTranslator
from electrum.gui.qml.qeconfig import QEConfig

spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
tmp = tempfile.mkdtemp(prefix='explain-')
fork, empty = os.path.join(tmp, 'fork'), os.path.join(tmp, 'empty')
os.makedirs(empty)
for name in sorted(os.listdir(os.path.join('contrib', 'platurum', 'locale', 'po'))):
    lang = name[:-3]
    if name.endswith('.po') and (lang in args['langs']):
        tool.compile_po(os.path.join('contrib', 'platurum', 'locale', 'po', name),
                        os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty

class Dummy(QObject):
    pass

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['system']
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

from electrum.gui.qml.qetypes import QEAmount

class FakeWallet(QObject):
    balanceChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self.maps = {}
        self.calls = []
        self._amount = QEAmount(parent=self)
    @pyqtSlot(str, 'QVariantList', result='QVariantMap')
    def explainMoney(self, topic, order):
        self.calls.append([topic, list(order)])
        return self.maps.get(topic, {})
    @pyqtSlot('qint64', result=QEAmount)
    def explainAmount(self, msat):
        # as QEWallet.explainAmount: one amount object, set to msat
        self._amount.satsInt = int(msat) // 1000
        self._amount.msatsInt = int(msat)
        return self._amount
    @pyqtSlot(str, result='QVariantMap')
    def explainChannel(self, channelid):
        # BR-163: the map of a channel's windows (the job's maps['channel'], recorded from QEWallet.explainChannel)
        self.calls.append(['channel', channelid])
        return self.maps.get('channel', {})

class Daemon(QObject):
    currentWalletChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._w = FakeWallet()
    @pyqtProperty(QObject, notify=currentWalletChanged)
    def currentWallet(self): return self._w

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
loaded = []
for d in args.get('fonts') or []:
    for f in sorted(os.listdir(d)):
        if f.lower().endswith(('.ttf', '.otf', '.ttc')):
            if QFontDatabase.addApplicationFont(os.path.join(d, f)) >= 0:
                loaded.append(f)
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')

config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
config.GUI_QML_M3_TEXT_SCALE = args['setting']
config.GUI_QML_M3_THEME = args.get('theme', 'light')
config.BTC_AMOUNTS_DECIMAL_POINT = 0
if args.get('rtl'):
    # BR-138 (track rtl-mirror): the app as it starts in a right-to-left language — QEConfig mirrors it and isolates
    # the amounts, and the translations get the right-to-left mark (the switch run_electrum turns on; this process only)
    config.LOCALIZATION_LANGUAGE = args['rtl']
    i18n.set_rtl_paragraph_marks(True)
qeconfig = QEConfig(config)
engine = QQmlEngine()
ctx = engine.rootContext()
appcontroller, daemon = AppController(), Daemon()
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('Daemon', daemon)
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(args['scene'], encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)
# the app's translator, installed after the scene is compiled (installed before, the QML type loader thread calls the
# Python translator while the main thread holds the GIL in setData: a deadlock), then every text re-translated
translator = ElectrumTranslator()
app.installTranslator(translator)
engine.retranslate()

from PyQt6.QtCore import QCoreApplication, QEvent

def settle(s=0.45):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)   # destroy() of closed windows
        time.sleep(0.005)

def missing_glyphs(text, family, pixel, weight):
    f = QFont(family)
    f.setPixelSize(max(1, int(pixel)))
    f.setWeight(QFont.Weight(int(weight)) if weight else QFont.Weight.Normal)
    lay = QTextLayout(text, f)
    lay.beginLayout()
    line = lay.createLine()
    line.setLineWidth(10 ** 6)
    lay.endLayout()
    bad = 0
    for run in lay.glyphRuns():
        bad += sum(1 for g in run.glyphIndexes() if g == 0)
    return bad

out = {'loadedFonts': len(loaded), 'runs': []}
for lang in args['langs']:
    i18n.set_language(lang)
    engine.retranslate()
    for unit in args['units']:
        config.BTC_AMOUNTS_DECIMAL_POINT = 8 if unit == 'BTC' else 0
        qeconfig.baseUnitChanged.emit()
        for job in args['jobs']:
            daemon._w.maps = job['maps']
            daemon._w.calls = []
            w.openSheet(job['topic'], job.get('channelid', ''))
            settle()
            r = json.loads(w.measure())
            r.update(lang=lang, unit=unit, job=job['name'], topic=job['topic'], calls=list(daemon._w.calls))
            if args.get('coverage'):
                r['missing'] = sorted({t['text'] for t in r['texts']
                                       if missing_glyphs(t['text'], t['family'], t['pixel'], t['weight'])})
            for act in job.get('actions', []):
                if act['do'] == 'drag':
                    # a finger (mouse) drag in window coordinates, in steps, then the sheet's state
                    from PyQt6.QtCore import QPoint
                    (x0, y0), (x1, y1) = act['from'], act['to']
                    QTest.mousePress(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x0, y0))
                    for k in range(1, 11):
                        QTest.mouseMove(w, QPoint(int(x0 + (x1 - x0) * k / 10), int(y0 + (y1 - y0) * k / 10)), 16)
                    QTest.mouseRelease(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x1, y1), 16)
                    settle(act.get('settle', 0.45))
                    r.setdefault('after', []).append(json.loads(w.act(json.dumps({'do': 'state'}))))
                    continue
                if act['do'] in ('tap', 'tapClose'):
                    from PyQt6.QtCore import QPoint
                    at = act.get('at') or [round(v) for v in json.loads(w.closePoint())]
                    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(*at))
                    settle(act.get('settle', 0.45))
                    r.setdefault('after', []).append(json.loads(w.act(json.dumps({'do': 'state'}))))
                    continue
                if act['do'] == 'reopenTap':
                    # a real tap while the reopened sheet slides in (no event loop run in between), then its state
                    from PyQt6.QtCore import QPoint
                    first = json.loads(w.act(json.dumps({'do': 'reopen', 'topic': act['topic']})))
                    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(*act['at']))
                    settle(act.get('settle', 0.45))
                    r.setdefault('after', []).append(dict(json.loads(w.act(json.dumps({'do': 'state'}))),
                                                          enteringAtTap=first['entering']))
                    continue
                r.setdefault('after', []).append(json.loads(w.act(json.dumps(act))))
                settle(act.get('settle', 0.45))
                if act.get('measure'):
                    r.setdefault('afterMeasure', []).append(json.loads(w.measure()))
            r['callsAfter'] = list(daemon._w.calls)
            if args.get('shots'):
                base = os.path.join(args['shots'], '%s-%s-%s-%s' % (job['name'], job['topic'], lang, unit))
                w.grabWindow().save(base + '-1.png')
                w.act(json.dumps({'do': 'jump'}))
                settle(0.2)
                w.grabWindow().save(base + '-now.png')
            if args.get('keepTexts'):
                r['textsKept'] = [{'text': t['text'], 'lines': t['lines'], 'h': t['h']} for t in r['texts']]
            del r['texts']
            out['runs'].append(r)
            w.closeSheet()
            settle(0.1)
print('JSON ' + json.dumps(out, ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''
ApplicationWindow {
    id: app
    width: %(width)d
    height: %(height)d
    visible: true
    color: m3.surface
    property int statusBarHeight: %(status)d
    property int navigationBarHeight: %(nav)d
    property var activeDialogs: []
    property Item keyboardFreeZone: Item { anchors.fill: parent }
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
%(mirror)s

%(factory)s

    property var sheet: null
    function openSheet(topic, channelid) {
        app.explainMoney(topic, false, channelid)
        app.sheet = app._explainSheet
    }
    function closeSheet() {
        if (app._explainSheet)
            app._explainSheet.closeNow()
        app.sheet = null
    }
    function plainOf(t) {
        if (t.textFormat !== Text.StyledText)
            return t.text
        return t.text.replace(/<br>/g, '\n').replace(/<[^>]*>/g, '').replace(/&nbsp;/g, ' ').replace(/&lt;/g, '<')
            .replace(/&gt;/g, '>').replace(/&amp;/g, '&')
    }
    function texts(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.text !== undefined && item.font !== undefined && item.contentWidth !== undefined && item.text !== ''
                && item.lineCount !== undefined)
            acc.push(item)
        var kids = item.children
        for (var i = 0; i < kids.length; i++)
            texts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            texts(item.contentItem, acc)
        return acc
    }
    function find(item, name, acc) {
        if (!item)
            return acc
        if (item.objectName === name)
            acc.push(item)
        var kids = item.children
        for (var i = 0; i < kids.length; i++)
            find(kids[i], name, acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            find(item.contentItem, name, acc)
        return acc
    }
    function rowOf(r) {
        var ts = texts(r, [])
        // (track rtl-mirror: also each text's markup and its drawn left and right edges in the window)
        return { visible: r.visible, texts: ts.map(function(t) { return plainOf(t) }),
                 markup: ts.map(function(t) { return t.text }),
                 edges: ts.map(function(t) { return inkEdges(t) }) }
    }
    // the drawn left and right edges of a text's lines in window coordinates: its own left edge, its padding and the
    // offset its effective alignment gives its widest line
    function inkEdges(t) {
        var p = t.mapToItem(null, 0, 0)
        var inner = t.width - t.leftPadding - t.rightPadding
        var cw = Math.min(t.contentWidth, inner)
        var a = t.effectiveHorizontalAlignment
        var x = p.x + t.leftPadding + (a === Text.AlignRight ? inner - cw : a === Text.AlignHCenter ? (inner - cw) / 2 : 0)
        return [x, x + cw]
    }
    // (track rtl-mirror, fix round 1) where a figure and its unit are drawn inside a text: for the first «digits sat» of
    // its plain text, the x of the cursor positions inside the digits and inside «sat» (their middles) and their lines,
    // measured by a twin TextEdit (the same plain text, font, width, wrapping and effective alignment, not mirrored
    // itself) with positionToRectangle; null for a text without such a figure
    TextEdit { id: orderTwin; visible: false; readOnly: true; textFormat: TextEdit.PlainText
               LayoutMirroring.enabled: false }
    function unitOrder(t) {
        var plain = ('' + t.text).replace(/<br>/g, '\n').replace(/<[^>]*>/g, '').replace(/&nbsp;/g, '\u00a0')
            .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')
        var m = /([0-9]+)[\u00a0 ]sat/.exec(plain)
        if (!m)
            return null
        orderTwin.font = t.font
        orderTwin.width = t.width - t.leftPadding - t.rightPadding
        orderTwin.wrapMode = TextEdit.Wrap
        orderTwin.horizontalAlignment = t.effectiveHorizontalAlignment
        orderTwin.text = plain
        var middle = function(first, last) {   // the cursor positions strictly inside [first, last): their mean x, line
            var xs = [], y = null
            for (var i = first + 1; i < last; i++) {
                var r = orderTwin.positionToRectangle(i)
                xs.push(r.x)
                y = r.y
            }
            return xs.length ? [xs.reduce(function(a, b) { return a + b }, 0) / xs.length, y] : null
        }
        var unit = m.index + m[0].length - 3
        return { text: plain, figure: m[0], digits: middle(m.index, m.index + m[1].length), unit: middle(unit, unit + 3) }
    }
    // BR-549: on which side of its figure each «≈» of a text is drawn — 'left' or 'right' of the middle of the figure's
    // digits (the digits and their group spaces after the «≈» in the text's order, isolate marks and spaces between
    // them skipped), by the same twin TextEdit as unitOrder; null for a text without «≈» before a figure. sameLine
    // (fix round 1): for each «≈», whether it is laid out on the line of its figure's first digit (a side read across
    // a line break says nothing)
    function approxSides(t) {
        var plain = ('' + t.text).replace(/<br>/g, '\n').replace(/<[^>]*>/g, '').replace(/&nbsp;/g, '\u00a0')
            .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')
        var re = /\u2248[ \u00a0\u2066\u2067\u2068\u2069]*([0-9](?:[0-9 \u00a0]*[0-9])?)/g
        var out = [], same = [], m
        orderTwin.font = t.font
        orderTwin.width = t.width - t.leftPadding - t.rightPadding
        orderTwin.wrapMode = TextEdit.Wrap
        orderTwin.horizontalAlignment = t.effectiveHorizontalAlignment
        orderTwin.text = plain
        while ((m = re.exec(plain)) !== null) {
            same.push(orderTwin.positionToRectangle(m.index + 1).y
                      === orderTwin.positionToRectangle(m.index + m[0].length - m[1].length + 1).y)
            // the cursor right after «≈» (between it and the space after it: one direction on both sides, never a
            // boundary of runs) and the cursors strictly inside the figure's digits
            var a = orderTwin.positionToRectangle(m.index + 1).x
            var first = m.index + m[0].length - m[1].length
            var xs = []
            for (var i = first + 1; i < first + m[1].length; i++)
                xs.push(orderTwin.positionToRectangle(i).x)
            if (!xs.length)
                xs = [orderTwin.positionToRectangle(first).x, orderTwin.positionToRectangle(first + 1).x]
            var d = (Math.min.apply(null, xs) + Math.max.apply(null, xs)) / 2
            out.push(a < d ? 'left' : 'right')
        }
        return out.length ? { text: plain, sides: out, sameLine: same } : null
    }
    // BR-540 (receive-parts-ui fix round 1, reviews A 3 / B N1): the lines of a text's «≈» and of the first digit after
    // it — the y of the cursor right after «≈» and right after that digit, by the same twin TextEdit as unitOrder (its
    // own line count beside the text's, to show the twin lays the text out as drawn); null without «≈» and a digit
    function approxLines(t) {
        if (!t)
            return null
        // review B R1 (round 1): in StyledText a bare U+00A0 breaks like a space; only &nbsp; holds - read it so
        var plain = ('' + t.text).replace(/<br>/g, '\n').replace(/<[^>]*>/g, '').replace(/\u00a0/g, ' ')
            .replace(/&nbsp;/g, '\u00a0').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')
        var m = /\u2248[ \u00a0]*[0-9]/.exec(plain)
        if (!m)
            return null
        orderTwin.font = t.font
        orderTwin.width = t.width - t.leftPadding - t.rightPadding
        orderTwin.wrapMode = TextEdit.Wrap
        orderTwin.horizontalAlignment = t.effectiveHorizontalAlignment
        orderTwin.text = plain
        var laid = [], y = null
        for (var i = 0; i < plain.length; i++) {   // the twin's lines, each its text (a character on its cursor's line)
            var cy = orderTwin.positionToRectangle(i).y
            if (y === null || cy !== y)
                laid.push('')
            y = cy
            laid[laid.length - 1] += plain.charAt(i)
        }
        return { text: plain, approx: orderTwin.positionToRectangle(m.index + 1).y,
                 digit: orderTwin.positionToRectangle(m.index + m[0].length).y,
                 twinLines: orderTwin.lineCount, lines: t.lineCount, laid: laid }
    }
    function one(name) {
        var l = find(app.sheet.contentItem, name, [])
        return l.length ? { visible: l[0].visible, text: l[0].text !== undefined ? plainOf(l[0]) : '' } : null
    }
    function measure() {
        var s = app.sheet
        var f = s.contentItem
        var ts = texts(f.contentItem, []).concat(texts(s.header, []))
        var over = []
        for (var i = 0; i < ts.length; i++) {
            var t = ts[i]
            var p = t.mapToItem(f, 0, 0)
            if (t.truncated || p.x < -0.5 || p.x + Math.min(t.width, t.contentWidth) > f.width + 0.5)
                over.push(plainOf(t))
        }
        return JSON.stringify({
            textScale: m3.textScale, sheetHeight: s.height, sheetY: s.y, sheetWidth: s.width, windowHeight: app.height,
            flickHeight: f.height, contentHeight: f.contentHeight, contentY: f.contentY, opened: s.opened,
            entering: s.entering, closePolicy: s.closePolicy, activeDialogs: app.activeDialogs.length,
            title: s.title, lead: one('explainLead'),
            rows: find(f.contentItem, 'explainRow', []).map(rowOf), fee: one('explainFee') ? rowOf(find(f.contentItem, 'explainFee', [])[0]) : null,
            total: rowOf(find(f.contentItem, 'explainTotal', [])[0]),
            // BR-290 (receive-parts plan v1 D5): «In parts — up to ≈ M» under the «Can receive» total
            parts: find(f.contentItem, 'explainParts', []).length ? rowOf(find(f.contentItem, 'explainParts', [])[0]) : null,
            next: one('explainNext'), none: one('explainNone'), allOut: one('explainAllOut'), link: one('explainLink'),
            // BR-273 (amounts-tile D4): the «Can receive» link of the "Lightning" window, the button and its text
            receiveLink: one('explainReceiveLink'), receiveLinkText: one('explainReceiveLinkText'),
            receiveLinkH: find(f.contentItem, 'explainReceiveLink', []).length ? find(f.contentItem, 'explainReceiveLink', [])[0].height : -1,
            // BR-540 (receive-parts-ui fix round 1): where the link's «≈» and its figure are laid out
            receiveLinkBreak: approxLines(find(f.contentItem, 'explainReceiveLinkText', [])[0]),
            nowSpacing: find(f.contentItem, 'explainReceiveLink', []).length ? find(f.contentItem, 'explainReceiveLink', [])[0].parent.spacing : -1,
            jump: one('explainJump'), now: one('explainNow'),
            foot: one('explainFrozenFoot'), backups: rowOf(find(f.contentItem, 'explainBackups', [])[0]), nowY: find(f.contentItem, 'explainNow', [])[0].y,
            // BR-163: the parts per topic and a channel's window
            head: one('explainHead') ? { visible: find(f.contentItem, 'explainHead', [])[0].visible } : null,
            items: rowOf(find(f.contentItem, 'explainItems', [])[0]),
            example: rowOf(find(f.contentItem, 'explainExample', [])[0]),
            lnParts: ['explainLnP1', 'explainLnH2', 'explainLnP2'].map(function(n) { return find(f.contentItem, n, [])[0].visible }),
            chips: find(f.contentItem, 'explainChip', []).filter(function(c) { return c.visible }).length,
            card: rowOf(find(f.contentItem, 'explainCard', [])[0]),
            cardRows: ['explainCardSide', 'explainCardFlight', 'explainCardReserve', 'explainCardFees', 'explainCardByBalance',
                       'explainCardLimit', 'explainCardTotal'].map(function(n) { var r = find(f.contentItem, n, [])[0]; return r.visible ? rowOf(r).texts : null }),
            cardHead: one('explainCardHead'), chanIn: one('explainChanIn'), chanNote: one('explainChanNote'),
            overflow: over,
            // (track rtl-mirror, fix round 1) m3.isolated of a literal; the figures inside the general items
            isolatedProbe: m3.isolated('381 188 sat'),
            itemOrders: texts(find(f.contentItem, 'explainItems', [])[0], []).map(unitOrder)
                .filter(function(o) { return o !== null }),
            // BR-549: every «≈» of the window and its side
            approx: ts.map(approxSides).filter(function(o) { return o !== null }),
            texts: ts.map(function(t) { return { text: plainOf(t), family: t.font.family, pixel: t.font.pixelSize,
                                                  weight: t.font.weight, lines: t.lineCount, h: t.height } })
        })
    }
    // the centre of the sheet's close button (its header's M3IconButton 'close') in window coordinates
    function closePoint() {
        function byIcon(item) {
            if (!item) return null
            if (item.iconName === 'close') return item
            for (var i = 0; i < item.children.length; i++) { var f = byIcon(item.children[i]); if (f) return f }
            return null
        }
        var b = byIcon(app.sheet.header)
        var p = b.mapToItem(null, b.width / 2, b.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    // actions of the cells: tap/drag in window coordinates, a field of the sheet, the link, the jump
    function act(json) {
        var a = JSON.parse(json)
        var s = app.sheet
        if (a.do === 'jump') {
            s.scrollToNow()
            return JSON.stringify({ contentY: s.contentItem.contentY })
        }
        if (a.do === 'link') {
            var l = find(s.contentItem, 'explainLink', [])[0]
            l.clicked()
            return JSON.stringify({ replaced: app._explainSheet !== s, topic: app._explainSheet ? app._explainSheet.topic : '' })
        }
        if (a.do === 'receiveLink') {   // BR-273: the «Can receive» link of the "Lightning" window
            var rl = find(s.contentItem, 'explainReceiveLink', [])[0]
            rl.clicked()
            return JSON.stringify({ replaced: app._explainSheet !== s, topic: app._explainSheet ? app._explainSheet.topic : '' })
        }
        if (a.do === 'again') {
            app.explainMoney(a.topic, false)
            return JSON.stringify({ same: app._explainSheet === s })
        }
        if (a.do === 'wallet') {
            s.wallet = null
            return JSON.stringify({ visible: s.visible })
        }
        if (a.do === 'state') {
            // and the windows open now: how many (app.activeDialogs), the topic of the top one, whether it is the
            // factory's current sheet
            var n = app.activeDialogs.length
            var top = n ? app.activeDialogs[n - 1] : null
            var open = { n: n, top: top ? top.topic : '', topIsCurrent: top !== null && top === app._explainSheet }
            if (!s)
                return JSON.stringify(Object.assign({ opened: false, visible: false, alive: false }, open))
            return JSON.stringify(Object.assign({ opened: s.opened, visible: s.visible, alive: app._explainSheet === s,
                                    y: s.y, height: s.height, closePolicy: s.closePolicy, entering: s.entering }, open))
        }
        if (a.do === 'reopen') {
            // closed and opened again: its state at once, while it slides in
            app.closeSheet()
            app.openSheet(a.topic)
            s = app.sheet
            return JSON.stringify({ entering: s.entering, closePolicy: s.closePolicy })
        }
        if (a.do === 'back') {
            app.activeDialogs[app.activeDialogs.length - 1].doClose()
            return JSON.stringify({ n: app.activeDialogs.length })
        }
        if (a.do === 'balance') {
            Daemon.currentWallet.balanceChanged()
            return JSON.stringify({})
        }
        return JSON.stringify({})
    }
}
'''


def run_sheet(jobs, *, langs=('en_UK',), units=('sat',), setting=100, system=1.0, phone=PHONE, coverage=False,
              fonts=None, shots=None, theme='light', timeout=900, keep_texts=False, rtl=None):
    """jobs: [{'name', 'topic', 'maps': {'canSend': map, 'lightning': map}, 'actions': [...]}]"""
    import tempfile
    d = tempfile.mkdtemp(prefix='explain-scene-')
    scene = os.path.join(d, 'scene.qml')
    with open(scene, 'w', encoding='utf-8') as f:
        f.write(_SCENE % dict(phone, factory=factory_from_main_qml(), mirror=mirror_from_main_qml()))
    a = dict(m3=M3, scene=scene, jobs=jobs, langs=list(langs), units=list(units), setting=setting, system=system,
             coverage=coverage, fonts=fonts, shots=shots, theme=theme, keepTexts=keep_texts, rtl=rtl)
    argf = os.path.join(d, 'args.json')
    with open(argf, 'w', encoding='utf-8') as f:
        json.dump(a, f)
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material',
               EXPLAIN_SCENE_WATCHDOG=str(max(30, timeout - 30)))
    proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], cwd=ROOT, env=env, capture_output=True, text=True,
                          timeout=timeout)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-3000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'] + '\n' + proc.stderr[-3000:])
    out['stderr'] = proc.stderr
    return out


def digits(text):
    """the integer an amount text shows (sat: '673 287 sat' -> 673287; BTC: '0.00 673 287 BTC' -> 673287 sat)"""
    t = text.replace(' ', ' ').replace('−', '-').strip()
    btc = 'BTC' in t
    num = ''.join(ch for ch in t if ch.isdigit() or ch == '.')
    if btc:
        whole, _, frac = num.partition('.')
        return int(whole or 0) * 100_000_000 + int((frac + '00000000')[:8])
    return int(num.replace('.', '') or 0)
