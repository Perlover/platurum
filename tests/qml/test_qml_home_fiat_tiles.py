"""Platurum, track fiat-tiles-code (BR-295, design fiat-tiles v2, variant 2 «beside the sats, at the right»): the fiat
value in the parts «On-chain» and «Lightning» of the home balance card.

Behaviour (the REAL HomeTab.qml, offscreen Qt, the app's Material style, Roboto, the device scale of a phone; the REAL
QEConfig (sat formatting) and the REAL QEFX over a stand-in FxThread without network — a fixed MADE-UP rate, so every fiat
string is Python's own, FxThread.value_str). One frame = a width (344 dp: the cover of a folded Fold 5, 360 dp, 690 dp:
the unfolded Fold — both Fold widths CALCULATED by the design, not measured), a text size (x1.0, x1.5: the app's setting
150 %, x3.0: the phone at 2.0 x the setting 150 %), a theme, a currency (EUR or RUB, made-up rates) and the sums of the
design (0 / 21 000 sat / 2 BTC / 21 BTC in EACH part, the total twice that), plus «no rate» and «fiat off» with 2 BTC:
- TestFrames (acceptance 1-5): the fiat strings, the total's «≈», nothing cut, beside or below, the grid, one baseline
  with «sat» (read from the rendered pixels), one right edge, the sats never smaller with the fiat than without it, the
  heights the design measured, no Qt message but the known binding loop of HomeFitAmount.
- TestRateLate: the rate comes after the start (as after every launch) — on a phone the card does not move; on the
  unfolded Fold the measured jump of the card (the design's named risk) is printed.
- TestFramesApprox, TestRateLateApprox, TestRateFlipsApprox (BR-540, track receive-parts-ui fix round 1): the same with
  «↙ ≈ M» — M above X, the stub's `approx` (the frames above: one channel, M = X, no «≈»).
Expected values: literals computed by hand from the made-up rates (below), and the design's own statements and
measurements (design-v2.md §3, its table of heights), never the code under test.
Frames as PNG: set FIAT_TILES_FRAMES=<dir> (the evidence run); the cells do not write files otherwise.
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

_DRIVER = r'''
import json, os, sys, time
from decimal import Decimal
sys.path.insert(0, sys.argv[1])
args = json.loads(open(sys.argv[2], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QRect, QCoreApplication, QEvent, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont, QColor
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum import constants
constants.BitcoinRegtest.set_as_network()
from electrum.simple_config import SimpleConfig
from electrum.exchange_rate import FxThread
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qefx import QEFX
from electrum.gui.qml.qetypes import QEAmount

APPROX = '\u2248\u00a0'
app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
messages = []
from PyQt6.QtCore import qInstallMessageHandler
qInstallMessageHandler(lambda _t, _c, text: messages.append(text))

class Dummy(QObject):
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')

config = SimpleConfig({'electrum_path': args['tmp']})
config.BTC_AMOUNTS_DECIMAL_POINT = 0
config.GUI_QML_M3_THEME = 'light'
config.FX_USE_EXCHANGE_RATE = True
config.FX_CURRENCY = 'EUR'
if args.get('language'):  # BR-383: the app's language, read by QEConfig at its start (the decimal sign)
    config.LOCALIZATION_LANGUAGE = args['language']
qeconfig = QEConfig(config)
RATES = {k: Decimal(v) for k, v in args['rates'].items()}

class StandFxThread(FxThread):
    """FxThread without its network job: the currency and the switch from the config, as the real one; the spot rate a
    fixed made-up figure, or none (NaN: before the first quote of a launch / after a failed fetch)"""
    def __init__(self, config):
        self.config = config
        self.ccy = self.get_currency()
        self.rate_known = True
    def exchange_rate(self):
        if not self.is_enabled() or not self.rate_known:
            return Decimal('NaN')
        return RATES[self.ccy]
    def trigger_update(self):
        pass
    def on_quotes(self, *, received_new_data=False):
        pass

fxthread = StandFxThread(config)
qefx = QEFX(fxthread, config)

class StubWallet(QObject):
    """what the tab reads of a wallet: its figures (QEAmount, as QEWallet's); `away`: synchronizing"""
    balanceChanged = pyqtSignal()
    synchronizingChanged = pyqtSignal()
    away = False
    def __init__(self):
        super().__init__()
        self._a = {k: QEAmount(amount_sat=0, parent=self) for k in ('c', 'l', 't', 's', 'r', 'x', 'u')}
    def set(self, sums, approx=False, pending=0):
        for k, v in zip(('c', 'l', 't', 's', 'r'), sums):
            self._a[k].satsInt = v
        # BR-560 (track home-pending): the coins not confirmed yet (QEWallet.unconfirmedBalance), 0 unless a frame says
        self._a['u'].satsInt = pending
        # BR-540 (receive-parts-ui fix round 1, review B F2): «↙» is M (the sums' «can receive»); X is M as well (one
        # channel), or one sat less in a frame with `approx` (two channels: M above X, the tile draws «≈ M»)
        self._a['x'].satsInt = sums[4] - 1 if approx and sums[4] > 0 else sums[4]
        self.balanceChanged.emit()
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return True
    @pyqtProperty(bool, notify=synchronizingChanged)
    def synchronizing(self): return self.away
    @pyqtProperty(str, notify=synchronizingChanged)
    def synchronizingProgress(self): return 'Synchronizing' if self.away else ''
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def confirmedBalance(self): return self._a['c']
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningBalance(self): return self._a['l']
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def totalBalance(self): return self._a['t']
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanSend(self): return self._a['s']
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanReceive(self): return self._a['x']
    # BR-540 (receive-parts-ui D1): the tile's «↙» is M; X above (= M but in a frame with `approx`)
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanReceiveParts(self): return self._a['r']
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def unconfirmedBalance(self): return self._a['u']
    @pyqtProperty(QObject, constant=True)
    def historyModel(self): return None

class Daemon(QObject):
    walletLoaded = pyqtSignal()
    currentWalletChanged = pyqtSignal()
    def __init__(self, wallet, fx):
        super().__init__()
        self._w, self._fx = wallet, fx
    @pyqtProperty(QObject, notify=currentWalletChanged)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx

class Network(QObject):
    statusChanged = pyqtSignal()
    away = False   # offline
    @pyqtProperty(bool, notify=statusChanged)
    def isConnected(self): return not self.away
    @pyqtProperty(str, notify=statusChanged)
    def serverStatus(self): return 'Disconnected' if self.away else 'Connected'
    @pyqtProperty(int, constant=True)
    def gossipSyncProgress(self): return -1
    @pyqtProperty(int, constant=True)
    def chaintips(self): return 1
    @pyqtProperty('QVariantMap', constant=True)
    def proxy(self): return {'enabled': False}
    @pyqtProperty(str, constant=True)
    def networkName(self): return 'regtest'
    @pyqtProperty(bool, constant=True)
    def isTestNet(self): return False
    @pyqtProperty(bool, constant=True)
    def isLagging(self): return False
    @pyqtProperty(str, constant=True)
    def gossipMapNotice(self): return ''
    @pyqtProperty(bool, constant=True)
    def gossipMapLoading(self): return False

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(str, result=bool)
    def isPluginEnabled(self, _name): return False
    @pyqtSlot()
    def haptic(self): pass

wallet = StubWallet()
daemon = Daemon(wallet, qefx)
engine = QQmlEngine()
ctx = engine.rootContext()
keep = [AppController(), Network()]
for name, obj in (('Config', qeconfig), ('AppController', keep[0]), ('Daemon', daemon), ('Network', keep[1])):
    ctx.setContextProperty(name, obj)
ctx.setContextProperty('FixedFont', 'PT Mono')
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       'import "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + args['scene'])
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)
from PyQt6 import sip
from PyQt6.QtQuick import QQuickWindow
win = sip.cast(w, QQuickWindow)

def settle(s):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

dpr = float(os.environ.get('QT_SCALE_FACTOR', '1'))

def rulers(m, decimals):
    """BR-304 / BR-312: a second measure of the rule (not the tab's probes), a bare text of the fiat value's role per
    line of the card — on-chain, Lightning, «↗», «↙»: its worst-case «≈ <the drawn sats>.<zeros>» and code, and its real
    fiat value «≈ N» drawn now (None: none drawn)"""
    out = {}
    lines = [('on', m['tiles']['on']), ('ln', m['tiles']['ln'])] + sorted(m['tiles']['ln']['rows'].items()) \
        + sorted(m['tiles']['on']['rows'].items())   # BR-560: the on-chain part's «🕒» row, when shown
    for name, line in lines:
        fiat = line['fiatAmount']['text'] if line['fiatAmount'] else None
        # BR-540 (receive-parts-ui fix round 1, review B F2): «↙ ≈ M» — the worst fiat line is «≈ M.00», one «≈»
        sats = line['sats']['text'][len(APPROX):] if line['sats']['text'].startswith(APPROX) else line['sats']['text']
        out[name] = {'worst': [w.ruler(APPROX + sats + '.' + '0' * decimals), w.ruler(m['ccy'])],
                     'fiat': [w.ruler(fiat), w.ruler(m['ccy'])] if fiat else None}
    return out

def ink_bottom(img, r, bg):
    """the lowest row (device px) of the box r (dp) holding a pixel unlike the ground bg: the bottom of the glyphs"""
    x0, x1 = int(r['x'] * dpr), int((r['x'] + r['w']) * dpr)
    y0, y1 = int(r['y'] * dpr), int((r['y'] + r['h']) * dpr)
    for y in range(min(y1, img.height() - 1), max(y0, 0) - 1, -1):
        for x in range(max(x0, 0), min(x1, img.width())):
            p = img.pixelColor(x, y)
            if abs(p.red() - bg.red()) + abs(p.green() - bg.green()) + abs(p.blue() - bg.blue()) > 120:
                return y
    return None

out = []
settle(0.3)
for f in args['frames']:
    seen = len(messages)
    qefx.fiatCurrency = f['ccy']
    fxthread.ccy = f['ccy']
    qefx.enabled = f['fx'] != 'off'
    fxthread.rate_known = f['fx'] == 'on'
    qeconfig.m3Theme = f['theme']
    qeconfig.m3TextScale = f['setting']
    w.setProperty('width', f['width'])
    w.setSystemScale(f['system'])
    wallet.set(f['sums'], f.get('approx', False), f.get('pending', 0))
    qefx.quotesUpdated.emit()
    settle(args['settle'])
    m = json.loads(w.measure())
    m['ccy'] = f['ccy']
    if f.get('probes'):   # BR-383: the texts of the tab's hidden «≈» probes (its worst-case lines and real fiat lines)
        m['probes'] = json.loads(w.hiddenApprox())
    if f.get('seq'):   # BR-304: the rate's states one after another, the same frame: m['steps'][0] is the start
        m = {'steps': [m]}
        for st in f['seq']:
            qefx.enabled = st != 'off'
            fxthread.rate_known = st == 'on'
            qefx.quotesUpdated.emit()
            settle(args['settle'])
            m['steps'].append(json.loads(w.measure()))
            m['steps'][-1]['ccy'] = f['ccy']
        # a second measure of the rule (not the tab's probes): a bare text of the role the fiat value is drawn in;
        # the worst case from the last step (fiat off: the same sats), the real fiat of the step with the rate
        m['ruler'] = rulers(m['steps'][-1], f.get('decimals', 2))
        m['rulerRate'] = rulers(m['steps'][1], f.get('decimals', 2))
    elif f.get('late'):   # the rate comes now (as a few seconds after a launch): the same frame again
        fxthread.rate_known = True
        qefx.quotesUpdated.emit()
        settle(args['settle'])
        m = {'before': m, 'after': json.loads(w.measure())}
        m['after']['ccy'] = f['ccy']
        m['ruler'] = rulers(m['after'], f.get('decimals', 2))   # (BR-540 fix round 1: TestRateLateApprox)
    elif f.get('away'):   # offline / synchronizing, then back: only that flips, nothing else is set or emitted; the
        seen = len(messages)   # frame's messages: those of the round trip
        obj = keep[1] if f['away'] == 'offline' else wallet
        m = {'before': m}
        for k in ('away', 'after'):
            obj.away = k == 'away'
            (obj.statusChanged if obj is keep[1] else obj.synchronizingChanged).emit()
            settle(args['settle'])
            m[k] = json.loads(w.measure())
    else:
        m['ruler'] = rulers(m, f.get('decimals', 2))
        img = win.grabWindow()
        bg = QColor(m['tileColor'])
        for line in ([m['tiles']['on'], m['tiles']['ln']] + list(m['tiles']['ln']['rows'].values())
                     + list(m['tiles']['on']['rows'].values())):
            for k in ('satUnit', 'fiatUnit'):
                r = line[k]
                line[k + 'Ink'] = ink_bottom(img, r, bg) if r else None
        if args.get('frames_dir'):
            cr = m['card']
            top = max(0, cr['y'] - 16)
            wpx = int(f['width'] * dpr)
            wpx = wpx if wpx == f['width'] * dpr else wpx - 2   # (a fractional device width: the last columns unpainted)
            crop = img.copy(QRect(0, round(top * dpr), wpx, round((cr['height'] + 32) * dpr)))
            crop.save(os.path.join(args['frames_dir'], f['name'] + '.png'))
    if f.get('tap'):   # BR-560: a tap on the middle of a named item of the card; what the window was asked to open
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest
        w.clear()
        p = json.loads(w.pointOf(f['tap']))
        QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(p[0]), round(p[1])))
        settle(args['settle'])
        m['tap'] = json.loads(w.calls())
    m['name'] = f['name']
    m['messages'] = sorted(set(x for x in messages[seen:] if 'pipewire' not in x))
    out.append(m)
print('JSON ' + json.dumps({'frames': out}))
sys.stdout.flush()
os._exit(0)
'''

# the scene: the home tab in an application window as the app's; measure(): the card, both parts, every text drawn in
# the card (where Qt draws it), the problems found (a text cut, wider than its box, outside its part or the card, two
# texts of a part over each other), and per part the sats, their unit «sat», the fiat value (its amount and code)
_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 1800
    visible: true
    color: m3.surface
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn
    Material.accent: m3.primary
    font.pixelSize: m3.scaled(15)
    property var routes: ({ balanceDetails: 'balanceDetails', receiveRequests: 'r', invoices: 'i', networkOverview: 'n' })
    property var stack: ({ getRoot: function() { return null } })
    function pushPage(page, props) { }
    function pushPageOnRoot(page, props) { }
    // BR-560: what a tap asked the window to open (read by a frame's `tap`)
    property var log: []
    function explainMoney(topic, replace, channelid, invoice) { log.push(['explainMoney', topic, replace]) }
    function clear() { log = [] }
    function calls() { return JSON.stringify(log) }
    function pointOf(name) {
        var it = find(tab, name)
        if (!it || !shown(it))
            return 'null'
        var p = it.mapToItem(null, it.width / 2, it.height / 2)
        return JSON.stringify([p.x, p.y])
    }

    HomeTab { id: tab; anchors.fill: parent }
    // BR-304 (TestRateFlips): a bare text in the role the parts draw their fiat value in, to measure a string with
    M3Text { id: rulerText; visible: false; role: 'bodySmall' }
    function ruler(text) { rulerText.text = text; return rulerText.implicitWidth }

    function setSystemScale(s) { m3.systemFontScale = s }
    function find(item, name) {
        if (!item)
            return null
        if (item.objectName === name)
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = find(kids[i], name)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return find(item.contentItem, name)
        return null
    }
    // BR-383: the texts of the hidden texts that start with «≈ » (HomeTab's probes of the «≈» lines), sorted
    function hiddenApprox() {
        var found = all(app.contentItem, function(x) {
            return x.visible === false && typeof x.text === 'string' && x.text.indexOf('\u2248\u00a0') === 0 }, [])
        return JSON.stringify(found.map(function(x) { return x.text }).sort())
    }
    function all(item, pred, acc) {
        if (!item)
            return acc
        if (pred(item))
            acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            all(kids[i], pred, acc)
        return acc
    }
    function shown(item) {
        for (var p = item; p; p = p.parent)
            if (!p.visible || p.opacity === 0)
                return false
        return true
    }
    function rect(item) {
        var p = item.mapToItem(null, 0, 0)
        return { x: p.x, y: p.y, width: item.width, height: item.height }
    }
    function plain(t) {
        return ('' + t).replace(/<[^>]*>/g, '').replace(/&nbsp;/g, '\u00a0').replace(/&amp;/g, '&')
    }
    // a text as drawn: its content placed in its box by its alignment and padding
    function drawn(t) {
        var r = rect(t)
        var cw = t.contentWidth, ch = t.contentHeight
        var dx = t.horizontalAlignment === Text.AlignRight ? r.x + r.width - cw
            : t.horizontalAlignment === Text.AlignHCenter ? r.x + (r.width - cw) / 2 : r.x
        var inner = r.height - (t.topPadding || 0) - (t.bottomPadding || 0)
        var dy = r.y + (t.topPadding || 0) + (t.verticalAlignment === Text.AlignBottom ? inner - ch
            : t.verticalAlignment === Text.AlignVCenter ? (inner - ch) / 2 : 0)
        return { text: plain(t.text), x: dx, y: dy, w: cw, h: ch, lines: t.lineCount, px: t.fontInfo.pixelSize,
                 truncated: t.truncated, boxW: r.width, wraps: t.wrapMode !== Text.NoWrap }
    }
    function texts(item, acc, tile) {
        if (!item || !item.visible)
            return acc
        if (item.objectName && item.objectName.indexOf('homePart') === 0 && item.radius !== undefined)
            tile = item
        if (item.text !== undefined && item.font !== undefined && item.contentWidth !== undefined
                && item.lineCount !== undefined && ('' + item.text) !== '' && shown(item))
            acc.push({ item: item, tile: tile })
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            texts(kids[i], acc, tile)
        return acc
    }
    function card() {
        var c = find(tab, 'homeCardTap').parent
        while (c && c.clickable === undefined)
            c = c.parent
        return c
    }
    // BR-549: the side of its first digits on which a text's «≈» is drawn ('left' / 'right'; '' without «≈» before a
    // figure): a twin TextEdit (the text's plain characters, font and effective alignment, not mirrored itself) gives the
    // x of the «≈» and of the middle of the digits after it (as explain_money_scene.approxSides)
    TextEdit { id: approxTwin; visible: false; readOnly: true; textFormat: TextEdit.PlainText
               LayoutMirroring.enabled: false }
    function approxSide(t) {
        var p = plain(t.text)
        var m = /\u2248[ \u00a0\u2066\u2067\u2068\u2069]*([0-9](?:[0-9 \u00a0]*[0-9])?)/.exec(p)
        if (!m)
            return ''
        approxTwin.font = t.font
        approxTwin.width = Math.max(t.width, t.implicitWidth)
        approxTwin.horizontalAlignment = t.effectiveHorizontalAlignment
        approxTwin.text = p
        var a = approxTwin.positionToRectangle(m.index + 1).x   // right after «≈»: one direction on both sides
        var first = m.index + m[0].length - m[1].length
        var xs = []
        for (var i = first + 1; i < first + m[1].length; i++)   // strictly inside the digits
            xs.push(approxTwin.positionToRectangle(i).x)
        if (!xs.length)
            xs = [approxTwin.positionToRectangle(first).x, approxTwin.positionToRectangle(first + 1).x]
        return a < (Math.min.apply(null, xs) + Math.max.apply(null, xs)) / 2 ? 'left' : 'right'
    }
    // a line of a part: its sats (fit: the HomeFitAmount), and its fiat value (one of the two items by name)
    function lineOf(fit, names, scope) {
        var fiats = [find(scope, names[0]), find(scope, names[1])]
        var fiat = null, where = ''
        for (var i = 0; i < 2; i++)
            if (fiats[i] && shown(fiats[i])) {
                fiat = fiats[i]
                where = i === 0 ? 'beside' : 'below'
            }
        return { sats: drawn(fit.children[0]), satUnit: drawn(fit.children[1]), approx: approxSide(fit.children[0]),
                 fiatWhere: where, fiatsShown: fiats.filter(function(x) { return x && shown(x) }).length,
                 fiatAmount: fiat ? drawn(fiat.amountItem) : null, fiatUnit: fiat ? drawn(fiat.unitItem) : null,
                 fiatBox: fiat ? rect(fiat) : null }
    }
    function tileOf(part) {
        var fit = all(part, function(x) { return x.amountRole === 'titleMedium' }, [])[0]
        var t = lineOf(fit, ['homeFiatRight', 'homeFiatBelow'], part)
        t.rect = rect(part)
        // BR-560: the part's button text (its name for a screen reader: M3InfoLabel's button)
        t.button = all(part, function(x) { return x.labelImplicitWidth !== undefined }, [])[0].button.text
        // BR-312: the «↗ / ↙» rows (the Lightning part), each a line of its own: its icon, sats, unit, fiat value;
        // BR-560: the «🕒» row (the on-chain part)
        t.rows = {}
        var rows = [['send', 'homePartSend', 'homeFiatSend'], ['receive', 'homePartReceive', 'homeFiatReceive'],
                    ['pending', 'homePartPending', 'homeFiatPending']]
        for (var r = 0; r < rows.length; r++) {
            var row = find(part, rows[r][1])
            if (!row || !shown(row))
                continue
            var rowFit = all(row, function(x) { return x.amountRole === 'bodyMedium' }, [])[0]
            var icon = all(row, function(x) { return x.iconName !== undefined && x.size === 16 }, [])[0]
            var l = lineOf(rowFit, [rows[r][2] + 'Right', rows[r][2] + 'Below'], row)
            l.icon = rect(icon)
            l.iconName = icon.iconName
            l.iconMono = icon.mono
            l.rect = rect(row)
            t.rows[rows[r][0]] = l
        }
        return t
    }
    function measure() {
        var c = card()
        var cr = rect(c)
        var on = find(tab, 'homePartOnchain'), ln = find(tab, 'homePartLightning')
        var list = texts(c, [], null)
        var out = [], problems = []
        for (var i = 0; i < list.length; i++) {
            var d = drawn(list[i].item)
            d.tile = list[i].tile ? list[i].tile.objectName : ''
            out.push(d)
            var why = []
            if (d.truncated)
                why.push('cut')
            if (d.text.indexOf('\u2026') >= 0)
                why.push('ellipsis')
            if (d.w > d.boxW + 0.5 && d.wraps)
                why.push('wider than its box')
            var box = list[i].tile ? rect(list[i].tile) : cr
            var inset = list[i].tile ? 12 : 0
            if (d.x < box.x + inset - 0.5 || d.x + d.w > box.x + box.width - inset + 0.5)
                why.push('outside ' + (list[i].tile ? 'its part' : 'the card'))
            if (d.y + d.h > box.y + box.height + 0.5)
                why.push('below ' + (list[i].tile ? 'its part' : 'the card'))
            if (why.length)
                problems.push({ text: d.text, why: why })
        }
        for (var a = 0; a < out.length; a++)
            for (var b = a + 1; b < out.length; b++) {
                var p = out[a], q = out[b]
                if (p.tile !== q.tile)
                    continue
                var ox = Math.min(p.x + p.w, q.x + q.w) - Math.max(p.x, q.x)
                var oy = Math.min(p.y + p.h, q.y + q.h) - Math.max(p.y, q.y)
                if (ox > 1.5 && oy > 1.5)
                    problems.push({ text: p.text + ' / ' + q.text, why: ['overlap'] })
            }
        var total = all(c, function(x) { return x.role === 'bodyLarge' && x.text !== undefined && shown(x) }, [])
        return JSON.stringify({ card: cr, texts: out, problems: problems, tileColor: '' + on.color,
                                total: total.length ? plain(total[0].text) : null,
                                totalLines: total.length ? total[0].lineCount : 0,
                                totalHeight: total.length ? total[0].contentHeight : 0,
                                sideBySide: ln.mapToItem(null, 0, 0).x > on.mapToItem(null, 0, 0).x + 1,
                                satsFull: m3.textStyle('titleMedium').size, rowFull: m3.textStyle('bodyMedium').size,
                                tiles: { on: tileOf(on), ln: tileOf(ln) } })
    }
}
'''

# the made-up rates (NOT market data, design v2 §2.8): 1 BTC = 87 654.32 EUR; 1 BTC = 8 123 456.78 RUB
RATES = {'EUR': '87654.32', 'RUB': '8123456.78', 'USD': '91234.56',
         # BR-304 fix1 (made-up too): codes shown with 3 / 4 / 8 decimals, and one whose unit is worth less than a sat
         'BHD': '33012.345', 'XAU': '33.4521', 'BTC': '1', 'IDR': '1650000000'}
# the sums of a frame (design v2 §2.8): on-chain, Lightning, the total (twice), «can send» (1 % less), «can receive»
SUMS = {
    '0': (0, 0, 0, 0, 0),
    '21k': (21_000, 21_000, 42_000, 20_790, 21_000),
    '2btc': (200_000_000, 200_000_000, 400_000_000, 198_000_000, 200_000_000),
    '21btc': (2_100_000_000, 2_100_000_000, 4_200_000_000, 2_079_000_000, 2_100_000_000),
}
# by hand (sat / 10^8 x the rate, 2 decimals, thousands by a space — FxThread's format): a part, the total
FIAT = {
    ('21k', 'EUR'): ('18.41', '36.81'),                       # 0.00021 x 87 654.32 = 18.407 ; x2 = 36.815
    ('2btc', 'EUR'): ('175 308.64', '350 617.28'),
    ('21btc', 'EUR'): ('1 840 740.72', '3 681 481.44'),
    ('21k', 'RUB'): ('1 705.93', '3 411.85'),                 # 0.00021 x 8 123 456.78 = 1 705.926 ; x2 = 3 411.852
    ('2btc', 'RUB'): ('16 246 913.56', '32 493 827.12'),
    ('21btc', 'RUB'): ('170 592 592.38', '341 185 184.76'),
}
SCALES = {'x1.0': (100, 1.0), 'x1.5': (150, 1.0), 'x3.0': (150, 2.0)}
APPROX = '\u2248\u00a0'


def _frames():
    frames = []
    for theme in ('light', 'dark'):
        for ccy in ('EUR', 'RUB'):
            for scale in SCALES:
                for width in (344, 360, 690):
                    for s in ('0', '21k', '2btc', '21btc', 'norate', 'fiatoff'):
                        fx = {'norate': 'norate', 'fiatoff': 'off'}.get(s, 'on')
                        sums = SUMS['2btc' if fx != 'on' else s]
                        frames.append(dict(name='%s-%s-%d-%s-%s' % (s, ccy, width, scale, theme), sum=s, ccy=ccy,
                                           width=width, scale=scale, theme=theme, fx=fx, sums=sums,
                                           setting=SCALES[scale][0], system=SCALES[scale][1]))
    return frames


def _run(frames, *, settle=0.3, timeout=900, language=None, mirrored=False):
    scene = _SCENE
    if mirrored:  # (track rtl-mirror) the window's mirroring: its two LayoutMirroring lines cut out of main.qml (linter)
        from .explain_money_scene import mirror_from_main_qml
        assert scene.count('    visible: true\n') == 1
        scene = scene.replace('    visible: true\n', '    visible: true\n' + mirror_from_main_qml() + '\n')
    tmp = tempfile.mkdtemp(prefix='fiat-tiles-')
    try:
        a = dict(frames=frames, rates=RATES, m3=M3, scene=scene, tmp=tmp, settle=settle,
                 frames_dir=os.environ.get('FIAT_TILES_FRAMES', ''), language=language)
        path = os.path.join(tmp, 'args.json')
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(a, fh)
        # a phone's device scale (the design's frames: 2.625, a Pixel 7 class phone)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material', QT_SCALE_FACTOR='2.625')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, path], capture_output=True, text=True, env=env,
                              timeout=timeout, cwd=ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        err = '\n'.join(x for x in proc.stderr.splitlines() if ' | D | ' not in x and ' | I | ' not in x)
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {err[-6000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out['frames']


def _fiat_text(t):
    """a part's fiat value as drawn: its amount and its code"""
    return None if t['fiatAmount'] is None else (t['fiatAmount']['text'], t['fiatUnit']['text'])


# the decisions the design stated (design-v2.md §3, variant 2), as literals:
def _designed(f):
    """a frame the design rendered: x1.0 on every width, x1.5 and x3 on 344 / 360 dp (not on 690)"""
    return f['scale'] == 'x1.0' or f['width'] in (344, 360)


def _beside_expected(f):
    """«fiat on the line: every x1.0 frame but 21 BTC in roubles on 344/360 (on 690 it too); at x1.5 only 21 000; at x3
    never» — said of the frames the design rendered (_designed)"""
    if f['scale'] == 'x1.0':
        return not (f['sum'] == '21btc' and f['ccy'] == 'RUB' and f['width'] in (344, 360))
    return f['scale'] == 'x1.5' and f['sum'] == '21k'


def _lines(m):
    """BR-312: the card's lines as Qt drew them — (name, line, is a row): both balances and the Lightning part's «↗ / ↙»"""
    out = [('on', m['tiles']['on'], False), ('ln', m['tiles']['ln'], False)]
    rows = m['tiles']['ln']['rows']
    pending = m['tiles']['on']['rows']   # BR-560: the «🕒» row of the on-chain part, when shown
    return out + [(k, rows[k], True) for k in sorted(rows)] + [(k, pending[k], True) for k in sorted(pending)]


def _sats_line(m, line, row):
    """a line's «sats + 4 + sat» as drawn (a row: after its 16 dp icon and 4 dp); None when its sats are not drawn at
    their full size"""
    if line['sats']['px'] != round(m['rowFull'] if row else m['satsFull']):
        return None
    return (16 + 4 if row else 0) + line['sats']['w'] + 4 + line['satUnit']['w']


def _rooms(m):
    """the inner width of a part side by side (a half of the grid) and one under the other (the grid)"""
    w = m['tiles']['on']['rect']['width']
    grid = 2 * w + 8 if m['sideBySide'] else w
    return (grid - 8) / 2 - 24, grid - 24


def _line_need(m, ruler):
    """a second measure of the rule, from what Qt DREW (not from the code's hidden probes): the widest line of the card
    (BR-312: both balances and the rows «↗ / ↙») «sats + 4 + sat + 12 + fiat on one line» — the fiat value measured as a
    bare text of its role and its code (the driver's `ruler`, 'fiat'; a line without one: its sats alone); and the inner
    width of a part side by side and one under the other. Needs every line's sats at full size (else it raises: the frame
    cannot be judged)"""
    need = 0
    for name, line, row in _lines(m):
        base = _sats_line(m, line, row)
        if base is None:
            raise AssertionError('not at full size: %s %r' % (name, line))
        fiat = ruler[name]['fiat']
        need = max(need, base + (12 + math.ceil(fiat[0]) + 4 + math.ceil(fiat[1]) if fiat else 0))
    half, one = _rooms(m)
    return need, half, one


def _beside_measured(m, ruler):
    """plan v3 D2 (F11): the fiat beside the sats exactly when every line is drawn at its full size and the widest line
    (_line_need) needs at most the room less 4 dp; judged only 3 dp or more away from that edge (else it raises)"""
    if any(_sats_line(m, line, row) is None for _n, line, row in _lines(m)):
        return False   # a line whose sats alone do not fit its box at full size: no room beside it either
    need, half, one = _line_need(m, ruler)
    edge = (half if m['sideBySide'] else one) - 4
    if abs(need - edge) < 3:
        raise AssertionError('too close to judge: need %r, room less 4 dp %r' % (need, edge))
    return need < edge


def _worst_need(m, ruler):
    """BR-304, a second measure of the rule (not the tab's probes): the widest worst-case line of the card (BR-312: the
    rows too) «the drawn sats + 4 + sat + 12 + «≈ <the drawn sats>.00» + 4 + CODE» (the last two measured as bare texts
    of the fiat value's role, the driver's `ruler`, 'worst'), and a half of the grid's inner width. Needs every line's
    sats at their full size (else it raises)"""
    need = 0
    for name, line, row in _lines(m):
        base = _sats_line(m, line, row)
        if base is None:
            raise AssertionError('the sats are not at their full size: %s %r' % (name, line))
        amount, code = ruler[name]['worst']
        need = max(need, base + 12 + math.ceil(amount) + 4 + math.ceil(code))
    return need, _rooms(m)[0]


# side by side (True) / one under the other (False) — design §3 table (`|` = one under the other) and its words: at
# 344 dp always one under the other (as now, the narrow layout); at 360 x1.0 with fiat due always one under the other,
# nothing due as now (side by side); at x1.5 on 344/360 all one under the other; 690 x1.0: 21 000 beside, 2 BTC in
# roubles one under the other, 2 BTC in euro beside, 21 BTC one under the other, no rate one under the other, 0 beside.
# BR-304: the grid is decided without the rate, by the worst-case «≈» line — 2 BTC in euro on 690 one under the other too
_GRID = {}
for _ccy in ('EUR', 'RUB'):
    for _s in ('0', '21k', '2btc', '21btc', 'norate', 'fiatoff'):
        _GRID[(_s, _ccy, 344, 'x1.0')] = False
        _GRID[(_s, _ccy, 344, 'x1.5')] = False
        _GRID[(_s, _ccy, 360, 'x1.5')] = False
        _GRID[(_s, _ccy, 360, 'x1.0')] = _s in ('0', 'fiatoff')
    _GRID[('0', _ccy, 690, 'x1.0')] = True
    _GRID[('21k', _ccy, 690, 'x1.0')] = True
    _GRID[('2btc', _ccy, 690, 'x1.0')] = False
    _GRID[('21btc', _ccy, 690, 'x1.0')] = False
    _GRID[('norate', _ccy, 690, 'x1.0')] = False

# the card's height, dp, variant 2, light — design §3 table (RUB) and the differences it names for the euro frames
_HEIGHTS = {}
for (_w, _sc), _row in {(360, 'x1.0'): (283, 357, 357, 387, 357, 292), (344, 'x1.0'): (341, 341, 341, 371, 341, 313),
                        (360, 'x1.5'): (462, 462, 483, 542, 435, 395), (344, 'x1.5'): (446, 446, 467, 526, 419, 379),
                        (690, 'x1.0'): (283, 283, 357, 357, 357, None)}.items():
    for _s, _h in zip(('0', '21k', '2btc', '21btc', 'norate', 'fiatoff'), _row):
        if _h is not None:
            _HEIGHTS[(_s, 'RUB', _w, _sc)] = _h
            _HEIGHTS[(_s, 'EUR', _w, _sc)] = _h
_HEIGHTS[('21btc', 'EUR', 360, 'x1.0')] = 355
_HEIGHTS[('21btc', 'EUR', 344, 'x1.0')] = 339


def _key(f):
    return (f['sum'], f['ccy'], f['width'], f['scale'])


def _due(f):
    """fiat on, a rate and money: a fiat value due on every line of the frame (SUMS: no line at 0 then)"""
    return f['fx'] == 'on' and f['sum'] != '0'


# BR-312, by hand: the «↗ can send» figure of a frame (1 % less than the part) — sat / 10^8 x the rate, 2 decimals
FIAT_SEND = {
    ('21k', 'EUR'): '18.22',              # 0.0002079 x 87 654.32 = 18.2233
    ('2btc', 'EUR'): '173 555.55',        # 1.98 x 87 654.32 = 173 555.5536
    ('21btc', 'EUR'): '1 822 333.31',     # 20.79 x 87 654.32 = 1 822 333.3128
    ('21k', 'RUB'): '1 688.87',           # 0.0002079 x 8 123 456.78 = 1 688.8667
    ('2btc', 'RUB'): '16 084 444.42',     # 1.98 x 8 123 456.78 = 16 084 444.4244
    ('21btc', 'RUB'): '168 886 666.46',   # 20.79 x 8 123 456.78 = 168 886 666.4562
}
# BR-312: one fiat line under the sats (bodySmall, Material 3 type scale: a 16 dp line at 100 %), dp, per text size
_FIAT_LINE = {'x1.0': 16, 'x1.5': 24}


class TestFrames(unittest.TestCase):
    """acceptance 1-5 over the frame matrix (light and dark, EUR and RUB: four drivers in parallel)"""

    @classmethod
    def setUpClass(cls):
        frames = _frames()
        groups = {}
        for f in frames:
            groups.setdefault((f['theme'], f['ccy']), []).append(f)
        with ThreadPoolExecutor(len(groups)) as pool:
            results = list(pool.map(_run, groups.values()))
        measured = {m['name']: m for r in results for m in r}
        cls.frames = [(f, measured[f['name']]) for f in frames]
        cls.by_name = {f['name']: m for f, m in cls.frames}
        print('FIAT-TILES frames:', len(cls.frames))
        # plan v3 D2 (the stop checkpoint): per fiat-due frame, the widest line's need and the room less 4 dp (None: a
        # line not at its full size — below), and where the fiat is drawn
        table = {}
        for f, m in cls.frames:
            if _due(f) and f['theme'] == 'light':
                try:
                    need, half, one = _line_need(m, m['ruler'])
                    table[f['name']] = [round(need, 1), round((half if m['sideBySide'] else one) - 4, 1),
                                        m['tiles']['ln']['fiatWhere']]
                except AssertionError:
                    table[f['name']] = [None, None, m['tiles']['ln']['fiatWhere']]
        print('FIAT-TILES beside (need, room less 4, where)', json.dumps(table))

    def each(self, pred=lambda f: True):
        n = 0
        for f, m in self.frames:
            if pred(f):
                n += 1
                yield f, m
        self.assertGreater(n, 0)

    def test_a1_the_fiat_strings_and_the_total(self):
        """acceptance 1, 3, 4: «≈ N CODE» in both parts with fiat on, a rate and money, and (BR-312) on the Lightning
        part's «↗ / ↙» rows — «↗» its own figure by hand (FIAT_SEND), «↙» the part's (SUMS: «can receive» = the Lightning
        balance); nothing on any line at 0, without a rate, with fiat off; one fiat value per line; the total's «≈» only
        with a rate and money"""
        for f, m in self.each():
            with self.subTest(frame=f['name']):
                tiles = m['tiles']
                rows = tiles['ln']['rows']
                self.assertEqual(['receive', 'send'], sorted(rows))   # a Lightning wallet: both rows, always
                if _due(f):
                    part, total = FIAT[(f['sum'], f['ccy'])]
                    for t in ('on', 'ln'):
                        self.assertEqual(((APPROX + part, f['ccy']), 1), (_fiat_text(tiles[t]), tiles[t]['fiatsShown']))
                    self.assertEqual(((APPROX + FIAT_SEND[(f['sum'], f['ccy'])], f['ccy']), 1),
                                     (_fiat_text(rows['send']), rows['send']['fiatsShown']))
                    self.assertEqual(((APPROX + part, f['ccy']), 1),
                                     (_fiat_text(rows['receive']), rows['receive']['fiatsShown']))
                    self.assertEqual(APPROX + total + ' ' + f['ccy'], m['total'])
                else:
                    for _n, line, _row in _lines(m):
                        self.assertEqual((None, 0), (_fiat_text(line), line['fiatsShown']))
                    # 0 (fiat on, a rate): «0.00 CODE», no «≈»; no rate: «No data CODE»; fiat off: no line
                    self.assertEqual({'on': '0.00 ' + f['ccy'], 'norate': 'No data ' + f['ccy'], 'off': None}[f['fx']],
                                     m['total'])
                # nothing of the fiat in a part but the lines' values: no «≈», no code, no «No data» elsewhere
                fiats = set()
                for _n, line, _row in _lines(m):
                    fiats.update(_fiat_text(line) or ())
                for d in m['texts']:
                    if d['tile'] and d['text'] not in fiats:
                        self.assertNotIn(APPROX[0], d['text'])
                        self.assertNotIn(f['ccy'], d['text'])
                        self.assertNotIn('No data', d['text'])

    def test_a5_nothing_cut(self):
        """acceptance 5: no text cut, elided, wider than its box, outside its part or the card, or over another"""
        for f, m in self.each():
            with self.subTest(frame=f['name']):
                self.assertEqual([], m['problems'])

    def test_a1_beside_or_below(self):
        """acceptance 1 (BR-312: ONE decision for the card over its four lines; plan v3 D2: 4 dp to spare): every line's
        fiat beside its sats exactly where the second measure says (_beside_measured: what Qt drew, the fiat a bare text
        of its role), else below; beside: the sats at their full size, 12 dp or more left of the fiat, which ends at the
        part's right inner edge; below: under the sats, at the right edge"""
        for f, m in self.each(_due):
            with self.subTest(frame=f['name']):
                where = 'beside' if _beside_measured(m, m['ruler']) else 'below'
                for name, line, row in _lines(m):
                    tile = m['tiles']['on' if name == 'on' else 'ln']
                    self.assertEqual(where, line['fiatWhere'], name)
                    # (a label's box is whole px, its text a fraction narrower: within 1 dp of the edge)
                    right = tile['rect']['x'] + tile['rect']['width'] - 12
                    self.assertAlmostEqual(right, line['fiatUnit']['x'] + line['fiatUnit']['w'], delta=1, msg=name)
                    if where == 'beside':
                        self.assertEqual(round(m['rowFull'] if row else m['satsFull']), line['sats']['px'], name)
                        self.assertEqual(1, line['sats']['lines'], name)
                        # (fix1, review B1: the 12 dp gap and the 4 dp of plan v3 D2 to spare)
                        self.assertLessEqual(line['satUnit']['x'] + line['satUnit']['w'] + 12 + 4,
                                             line['fiatAmount']['x'] + 0.5, name)
                    else:
                        low = max(line['sats']['y'] + line['sats']['h'], line['satUnit']['y'] + line['satUnit']['h'])
                        self.assertGreaterEqual(line['fiatAmount']['y'] + 0.5, low, name)

    def test_a2_the_grid(self):
        """acceptance 2: side by side / one under the other as the design's table says (every frame it gives); BR-312:
        the rows only widen the worst-case line, so the table's «one under the other» stands, and its «side by side» of
        a fiat-due frame is judged anew by the four-line worst case (_worst_need, 3 dp or more away)"""
        n = 0
        for f, m in self.each():
            if _key(f) in _GRID:
                n += 1
                with self.subTest(frame=f['name']):
                    want = _GRID[_key(f)]
                    if want and f['fx'] != 'off' and f['sum'] != '0':
                        need, half = _worst_need(m, m['ruler'])
                        self.assertGreaterEqual(abs(need - half), 3, (need, half))
                        want = need < half
                    self.assertEqual(want, m['sideBySide'])
        self.assertEqual(2 * 2 * (4 * 6 + 5), n)

    def test_a2_the_grid_where_the_design_did_not_look(self):
        """acceptance 2 on 690 dp at x1.5 / x3 (not rendered by the design): fiat due with a rate — side by side
        exactly when the worst-case «≈» line fits a half (BR-304, _worst_need over the four lines, 3 dp or more away);
        no rate with money — the grid of the same frame with the rate (its sums: 2 BTC); nothing due — as with fiat off"""
        for f, m in self.each(lambda f: not _designed(f)):
            with self.subTest(frame=f['name']):
                if _due(f):
                    need, half = _worst_need(m, m['ruler'])
                    self.assertGreaterEqual(abs(need - half), 3, (need, half))
                    self.assertEqual(need < half, m['sideBySide'])
                elif f['fx'] == 'norate':
                    with_rate = self.by_name['2btc-' + f['name'].split('-', 1)[1]]
                    self.assertEqual(with_rate['sideBySide'], m['sideBySide'])
                else:
                    off = self.by_name['fiatoff-' + f['name'].split('-', 1)[1]]
                    self.assertEqual(off['sideBySide'], m['sideBySide'])

    def test_a2_nothing_due_as_before(self):
        """acceptance 2: fiat off, or both parts at 0 — the card as with fiat off and no money is laid out now: the
        same frame's parts at the same places as the «fiat off» frame of the same sums (fiat off: the code's old path)"""
        for f, m in self.each(lambda f: f['sum'] == '0' and f['fx'] == 'on'):
            with self.subTest(frame=f['name']):
                off = self.by_name[f['name'].replace('0-', 'fiatoff-', 1)]
                self.assertEqual(off['sideBySide'], m['sideBySide'])

    def test_a1_one_baseline_with_sat(self):
        """acceptance 1: beside, every line's fiat code stands on the baseline of its «sat» — the lowest row of their
        glyphs (no descender in «sat», «EUR», «RUB») in the rendered frame, within one device pixel"""
        n = 0
        for f, m in self.each(_due):
            if not _beside_measured(m, m['ruler']):
                continue
            with self.subTest(frame=f['name']):
                for name, line, _row in _lines(m):
                    n += 1
                    self.assertIsNotNone(line['satUnitInk'], name)
                    self.assertIsNotNone(line['fiatUnitInk'], name)
                    self.assertLessEqual(abs(line['satUnitInk'] - line['fiatUnitInk']), 1, (name, line))
        self.assertGreater(n, 0)

    def test_a1_one_right_edge(self):
        """acceptance 1: the fiat values of every line end on one right edge (one under the other: the same x), each at
        its part's inner right edge (side by side: the same edge of each part)"""
        for f, m in self.each(_due):
            with self.subTest(frame=f['name']):
                ends = {name: line['fiatUnit']['x'] + line['fiatUnit']['w'] for name, line, _row in _lines(m)}
                if not m['sideBySide']:
                    self.assertLessEqual(max(ends.values()) - min(ends.values()), 0.5, ends)
                # (a label's box is whole px, its text a fraction narrower: within 1 dp)
                for name, end in ends.items():
                    tile = m['tiles']['on' if name == 'on' else 'ln']
                    self.assertAlmostEqual(tile['rect']['x'] + tile['rect']['width'] - 12, end, delta=1, msg=name)

    def test_a1_sats_never_smaller_for_the_fiat(self):
        """acceptance 1: the sats of every line are never drawn smaller with the fiat than in the same frame with fiat
        off (BR-312: the rows too)"""
        for f, m in self.each(lambda f: f['fx'] == 'on' and f['sum'] == '2btc'):
            with self.subTest(frame=f['name']):
                off = self.by_name[f['name'].replace('2btc-', 'fiatoff-', 1)]
                off_lines = {name: line for name, line, _row in _lines(off)}
                for name, line, _row in _lines(m):
                    self.assertGreaterEqual(line['sats']['px'], off_lines[name]['sats']['px'], name)

    def _fiat_block(self, line, one_line, name):
        """the height a fiat value below the sats adds (its item as drawn); on one line (the code beside the figure) it
        is exactly one bodySmall line"""
        a, u = line['fiatAmount'], line['fiatUnit']
        height = line['fiatBox']['height']
        if a['lines'] == 1 and abs(a['y'] + a['h'] / 2 - u['y'] - u['h'] / 2) <= 1:
            self.assertAlmostEqual(one_line, height, delta=0.5, msg=name)
        return height

    def test_a5_heights_as_the_design_measured(self):
        """acceptance 5: the card's height (dp, light) where the design's table gives it; BR-312 (plan v3 §5.5): with
        the rows' fiat — + 0 where the lines stay beside; where they are below, + the fiat blocks newly put under the
        sats: the rows' (the design had the balances' below already), and where the lines go from beside to below also
        the balances' (side by side the Lightning part's only: it is the taller); a block drawn on one line is one
        bodySmall line, _FIAT_LINE (asserted), a wrapped one counts its drawn height (_fiat_block)"""
        n = 0
        for f, m in self.each(lambda f: f['theme'] == 'light'):
            if _key(f) in _HEIGHTS:
                n += 1
                with self.subTest(frame=f['name']):
                    want = _HEIGHTS[_key(f)]
                    # BR-313 (acc. 5): the ▼ after the total's fiat value narrows its line by 28 dp; a value that no
                    # longer fits one line wraps (the design's frames: one line) — the card grows by those lines.
                    # fix1 (review B6): that wrap is expected of 21 BTC in roubles at 344 / 360 dp x1.5 ONLY (measured
                    # against the base tree, the track's report); every other frame of the table keeps one line
                    wraps = (f['sum'], f['ccy'], f['scale']) == ('21btc', 'RUB', 'x1.5') and f['width'] in (344, 360)
                    self.assertEqual(0 if f['fx'] == 'off' else 2 if wraps else 1, m['totalLines'])   # (off: no line)
                    if wraps:
                        want += m['totalHeight'] / 2
                    if _due(f):
                        was, now = _beside_expected(f), _beside_measured(m, m['ruler'])
                        self.assertFalse(now and not was, 'beside now where the design had the fiat below')
                        if not now:
                            added = {name: self._fiat_block(line, _FIAT_LINE[f['scale']], name)
                                     for name, line, _row in _lines(m)}
                            want += added['send'] + added['receive']
                            if was:   # the balances' fiat goes below too: the Lightning part's (side by side the
                                # taller one), and one under the other the on-chain part's as well
                                want += added['ln'] + (0 if m['sideBySide'] else added['on'])
                    self.assertAlmostEqual(want, m['card']['height'], delta=1)
        self.assertEqual(2 * (4 * 6 + 5), n)

    def test_a5_no_qml_message_but_the_known_loop(self):
        """no Qt message (a TypeError, a ReferenceError, an anchor warning...) but the binding loop of the parts'
        HomeFitAmount at x1.5 / x3 the design found before any change (design §7)"""
        for f, m in self.each():
            with self.subTest(frame=f['name']):
                other = [x for x in m['messages'] if not ('HomeTab.qml' in x and 'Binding loop detected for property'
                                                          in x and '"width"' in x)]
                self.assertEqual([], other)


class TestRateLate(unittest.TestCase):
    """the rate comes after the start (the quotes live only in memory: anew after every launch, design v2 §0.1)"""

    @classmethod
    def setUpClass(cls):
        frames = []
        for width in (344, 360, 690):
            frames.append(dict(name='late-%d' % width, sum='2btc', ccy='EUR', width=width, scale='x1.0',
                               theme='light', fx='norate', sums=SUMS['2btc'], setting=100, system=1.0, late=True))
        # dust: a few sat in each part (design v2 §3 risks: «the line in euro may fit a half of 360 dp — a jump at the
        # start there too», a calculation the design did not shoot) — measured and printed here, not asserted
        frames.append(dict(name='late-dust', sum='dust', ccy='EUR', width=360, scale='x1.0', theme='light', fx='norate',
                           sums=(5, 5, 10, 5, 5), setting=100, system=1.0, late=True))
        out = _run(frames)
        cls.runs = {f['width']: m for f, m in zip(frames[:3], out[:3])}
        cls.dust = out[3]
        print('FIAT-TILES late (height before, after the rate; side by side before, after)', json.dumps(
            {k: (r['before']['card']['height'], r['after']['card']['height'], r['before']['sideBySide'],
                 r['after']['sideBySide']) for k, r in list(cls.runs.items()) + [('360-dust', cls.dust)]}))

    def test_the_fiat_comes_with_the_quotes(self):
        for width, r in self.runs.items():
            with self.subTest(width=width):
                self.assertEqual((None, None), tuple(_fiat_text(r['before']['tiles'][t]) for t in ('on', 'ln')))
                self.assertEqual('No data EUR', r['before']['total'])
                self.assertEqual(((APPROX + '175 308.64', 'EUR'),) * 2,
                                 tuple(_fiat_text(r['after']['tiles'][t]) for t in ('on', 'ln')))
                self.assertEqual(APPROX + '350 617.28 EUR', r['after']['total'])
        # dust: 5 sat x 87 654.32 / 10^8 = 0.0044 EUR — «≈ 0.00» (money, not an exact 0: the «≈» says it)
        self.assertEqual(((APPROX + '0.00', 'EUR'),) * 2, tuple(_fiat_text(self.dust['after']['tiles'][t])
                                                                for t in ('on', 'ln')))

    def test_no_jump_on_a_phone(self):
        """344 / 360 dp: the card neither moves nor changes its height when the rate comes (one under the other
        before and after); the unfolded Fold neither (BR-304; before it, it jumped: design v2 §3 risks)"""
        for width in (344, 360):
            with self.subTest(width=width):
                r = self.runs[width]
                self.assertEqual((False, False), (r['before']['sideBySide'], r['after']['sideBySide']))
                self.assertAlmostEqual(r['before']['card']['height'], r['after']['card']['height'], delta=0.5)
        # BR-304: the unfolded Fold no longer jumps either (the grid is decided without the rate)
        r = self.runs[690]
        self.assertEqual(r['before']['sideBySide'], r['after']['sideBySide'])
        self.assertAlmostEqual(r['before']['card']['height'], r['after']['card']['height'], delta=0.5)


def _run_by(frames, key):
    """the frames in one driver per value of key, in parallel: [(frame, its measure)]"""
    groups = {}
    for f in frames:
        groups.setdefault(f[key], []).append(f)
    with ThreadPoolExecutor(len(groups)) as pool:
        measured = {m['name']: m for r in pool.map(_run, groups.values()) for m in r}
    return [(f, measured[f['name']]) for f in frames]


def _frame(name, sums, ccy, width, scale, **kw):
    return dict(name=name, ccy=ccy, width=width, scale=scale, theme='light', fx='on', sums=sums,
                setting=SCALES[scale][0], system=SCALES[scale][1], **kw)


# DIFFERENT sums in the two parts (the frames above put one sum in both): (on-chain, Lightning) -> the stand's figures
# (on-chain, Lightning, the total, «can send», «can receive»); a part's fiat by hand is FIAT's, a part at 0 has none
ASYM = {('2btc', '0'): (200_000_000, 0, 200_000_000, 0, 1_000_000),
        ('0', '21k'): (0, 21_000, 21_000, 20_790, 21_000),
        ('21k', '21btc'): (21_000, 2_100_000_000, 2_100_021_000, 2_079_000_000, 2_100_000_000),
        ('21btc', '21k'): (2_100_000_000, 21_000, 2_100_021_000, 20_790, 21_000)}
# the total of 21 000 sat + 21 BTC = 21.00021 BTC, by hand: 1 840 740.72 + 18.4074 = 1 840 759.1274 EUR;
# 170 592 592.38 + 1 705.9259 = 170 594 298.3059 RUB. One part at 0: the total is the other part's value
ASYM_TOTAL = {'EUR': '1 840 759.13', 'RUB': '170 594 298.31'}
# BR-312: «↙ can receive» 1 000 000 sat of the Lightning part at 0 (2 BTC / 0), by hand: 0.01 x 87 654.32 = 876.5432 EUR;
# 0.01 x 8 123 456.78 = 81 234.5678 RUB
ASYM_RECEIVE = {'EUR': '876.54', 'RUB': '81 234.57'}


class TestDifferentSums(unittest.TestCase):
    """acceptance 1, 3, 4 part by part, with different sums in the parts (2 BTC / 0, 0 / 21 000 sat, 21 000 sat / 21 BTC
    and the reverse; 344 / 360 / 690 dp, x1.0 / x3, EUR / RUB): each part shows ITS OWN fiat value, a part at 0 none
    beside a part with money, the total that of both; each fiat at its part's right inner edge, both at one place (design
    v2 §3: the line does not fit in one part — the fiat of both below); nothing cut"""

    @classmethod
    def setUpClass(cls):
        cls.frames = _run_by([_frame('asym-%s-%s-%s-%d-%s' % (on, ln, ccy, width, scale), sums, ccy, width, scale,
                                     on=on, ln=ln)
                              for ccy in ('EUR', 'RUB') for width in (344, 360, 690) for scale in ('x1.0', 'x3.0')
                              for (on, ln), sums in ASYM.items()], 'ccy')

    def test_each_part_its_own_fiat(self):
        for f, m in self.frames:
            with self.subTest(frame=f['name']):
                for t, s, part in (('on', f['on'], 'homePartOnchain'), ('ln', f['ln'], 'homePartLightning')):
                    tile = m['tiles'][t]
                    want = None if s == '0' else (APPROX + FIAT[(s, f['ccy'])][0], f['ccy'])
                    self.assertEqual((want, int(s != '0')), (_fiat_text(tile), tile['fiatsShown']), t)
                    if s == '0':   # no «≈», no currency code in any text of the part at 0 but its «↙» (BR-312: an
                        # exact 0 has no fiat, per line — «↗ 0» none, «↙ 1 000 000» its own)
                        allowed = set()
                        if t == 'ln':   # (the on-chain part has no rows: nothing more to look at there)
                            rows = m['tiles']['ln']['rows']
                            self.assertEqual(['receive', 'send'], sorted(rows), t)
                            self.assertEqual((None, 0), (_fiat_text(rows['send']), rows['send']['fiatsShown']), t)
                            self.assertEqual(((APPROX + ASYM_RECEIVE[f['ccy']], f['ccy']), 1),
                                             (_fiat_text(rows['receive']), rows['receive']['fiatsShown']), t)
                            allowed = set(_fiat_text(rows['receive']))
                        self.assertEqual([], [d['text'] for d in m['texts'] if d['tile'] == part
                                              and d['text'] not in allowed
                                              and ('≈' in d['text'] or f['ccy'] in d['text'])], t)
                    else:
                        right = tile['rect']['x'] + tile['rect']['width'] - 12
                        self.assertAlmostEqual(right, tile['fiatUnit']['x'] + tile['fiatUnit']['w'], delta=1, msg=t)
                funded = [s for s in (f['on'], f['ln']) if s != '0']
                total = FIAT[(funded[0], f['ccy'])][0] if len(funded) == 1 else ASYM_TOTAL[f['ccy']]
                self.assertEqual(APPROX + total + ' ' + f['ccy'], m['total'])
                if len(funded) == 2:
                    self.assertEqual(m['tiles']['on']['fiatWhere'], m['tiles']['ln']['fiatWhere'])
                self.assertEqual([], m['problems'])


class TestAwayAndBack(unittest.TestCase):
    """online -> offline (or synchronizing: the figures hidden, the state shown instead) -> back, only that flipping:
    while away no text of a part and no fiat line; back, the card exactly as before — the parts, where the fiat sits,
    the sats, every text drawn and where; the fiat by hand; no Qt message on the way (HomeFitAmount in a hidden parent)"""

    @classmethod
    def setUpClass(cls):
        cls.runs = _run_by([_frame('%s-%s-%d-%s' % (away, s, width, scale), SUMS[s], 'EUR', width, scale, away=away,
                                   sum=s)
                            for away in ('offline', 'sync') for s in ('21k', '2btc') for width in (344, 360, 690)
                            for scale in ('x1.0', 'x3.0')], 'away')

    def test_the_card_comes_back(self):
        keys = ('card', 'sideBySide', 'tiles', 'texts', 'total', 'problems')
        for f, r in self.runs:
            with self.subTest(frame=f['name']):
                away = r['away']
                self.assertEqual(([], None), ([d['text'] for d in away['texts'] if d['tile']], away['total']))
                self.assertIn({'offline': 'Disconnected', 'sync': 'Synchronizing'}[f['away']],
                              [d['text'] for d in away['texts']])
                self.assertEqual({k: r['before'][k] for k in keys}, {k: r['after'][k] for k in keys})
                self.assertEqual(((APPROX + FIAT[(f['sum'], 'EUR')][0], 'EUR'),) * 2,
                                 tuple(_fiat_text(r['after']['tiles'][t]) for t in ('on', 'ln')))
                self.assertEqual([], r['messages'])



# BR-304: the sums of the matrix (on-chain, Lightning, the total, «can send», «can receive»); «dust»: a few sat a part
FLIP_SUMS = {'dust': (5, 5, 10, 5, 5), '21k': SUMS['21k'], '2btc': SUMS['2btc'], '21btc': SUMS['21btc'],
             # BR-312 (probe §2a): both balances at 0, only the capacity of an incoming channel — a fiat value is due
             # on «↙» alone, and the grid must count it
             'inbound': (0, 0, 0, 0, 1_000_000)}
# the rate's states after the start without a rate (exchange_rate.py get_cached_spot_quote: NaN once the rate is older
# than SPOT_RATE_EXPIRY; a failed fetch calls on_quotes() with the old quotes — no rate if they are stale too):
# the rate comes, a fetch fails while it is fresh, it goes stale (or a fetch fails then), it comes back; last, fiat off
FLIP_SEQ = ('on', 'on', 'none', 'on', 'off')


class TestRateFlips(unittest.TestCase):
    """BR-304: with fiat on, the parts' grid (side by side or one under the other) is the same at the start without a
    rate, with the rate, after a failed fetch, with a stale rate and with the rate back — the Fold cover, a phone, the
    unfolded Fold; the sums of FLIP_SUMS; EUR, RUB, USD; x1.0 and x1.5. The expected grid is measured apart from the
    tab's probes: fiat off, the same frame (titles, the narrow layout), and the brief's rule on a bare text of the fiat
    value's role — «≈ <the drawn sats>.00 CODE» after the drawn sats and their unit, against a half of the grid.
    The matrix (before / with the rate) is printed."""

    @classmethod
    def setUpClass(cls):
        frames = [_frame('flip-%s-%s-%d-%s' % (s, ccy, width, scale), FLIP_SUMS[s], ccy, width, scale, sum=s,
                         seq=FLIP_SEQ)
                  for ccy in ('EUR', 'RUB', 'USD') for scale in ('x1.0', 'x1.5') for width in (344, 360, 690)
                  for s in FLIP_SUMS]
        # fix1 (review B4): an inbound-only wallet where a half holds the «↙» worst case — its columns must not follow
        # the real fiat once the rate is known
        frames.append(_frame('flip-inbound-EUR-580-x1.0', FLIP_SUMS['inbound'], 'EUR', 580, 'x1.0', sum='inbound',
                             seq=FLIP_SEQ))
        for f in frames:
            f['fx'] = 'norate'    # the start: fiat on, no rate yet
        cls.runs = _run_by(frames, 'ccy')
        print('FIAT-TILES flips (sideBySide: start, rate, failed fetch, stale, back; fiat off)', json.dumps(
            {f['name']: [x['sideBySide'] for x in r['steps']] for f, r in cls.runs}))
        # the worst-case line and a half, dp, where fiat off puts the parts side by side at full size (the price of
        # the rule: where the line of the rate itself would fit but the worst case does not)
        table = {}
        for f, r in cls.runs:
            off = r['steps'][-1]
            if off['sideBySide'] and all(_sats_line(off, line, row) is not None for _n, line, row in _lines(off)):
                try:   # and the line the rate itself draws (fiat on one line at full size; else not printed)
                    drawn = round(_line_need(r['steps'][1], r['rulerRate'])[0], 1)
                except AssertionError:
                    drawn = None
                table[f['name']] = [round(x, 1) for x in _worst_need(off, r['ruler'])] + [drawn]
        print('FIAT-TILES flips (worst-case need, half, the drawn line with the rate)', json.dumps(table))

    @staticmethod
    def expected(f, r):
        """side by side with fiat due: where fiat off puts the parts side by side, its sats at their full size, AND the
        widest part's worst-case line fits a half of the grid (_worst_need; 3 dp or more away, else it raises)"""
        off = r['steps'][-1]
        if not off['sideBySide']:
            return False
        # (BR-540 fix round 1, review B F2: the rows «↗ / ↙» too — «↙ ≈ M» may be fitted smaller where its digits alone
        # would not be)
        if any(_sats_line(off, line, row) is None for _n, line, row in _lines(off)):
            return False    # fiat off, the sats alone are fitted smaller in a half: no fiat line fits there
        need, half = _worst_need(off, r['ruler'])
        if abs(need - half) < 3:
            raise AssertionError('too close to judge: %r %r' % (need, half))
        return need < half

    def test_the_grid_does_not_move_with_the_rate(self):
        for f, r in self.runs:
            with self.subTest(frame=f['name']):
                want = self.expected(f, r)
                self.assertEqual([want] * 5, [x['sideBySide'] for x in r['steps'][:-1]])

    def test_nothing_cut_at_any_step(self):
        for f, r in self.runs:
            with self.subTest(frame=f['name']):
                self.assertEqual([[]] * 6, [x['problems'] for x in r['steps']])
                # (but the known binding loop of the parts' HomeFitAmount, as test_a5_no_qml_message_but_the_known_loop)
                self.assertEqual([], [x for x in r['messages'] if not ('HomeTab.qml' in x and '"width"' in x
                                                                        and 'Binding loop detected for property' in x)])


# BR-304 fix1 (review A, F1 a / F3): the decimals these codes are shown with — ISO 4217 and the coins' own, by hand
PRECISION = {'BHD': 3, 'XAU': 4, 'BTC': 8}


class TestMarginBand(unittest.TestCase):
    """fix1 (review B1): the 4 dp of plan v3 D2 — a few sat in each part, EUR / USD / RUB with the rate, x1.0, the widths
    where a part's line comes within a few dp of a half (side by side): wherever a line's fiat stands beside its sats, the
    gap after «sat» is 12 dp and the 4 dp to spare (the band where the margin decides beside or below)"""

    @classmethod
    def setUpClass(cls):
        cls.runs = _run_by([_frame('band-%s-%d' % (ccy, width), FLIP_SUMS['dust'], ccy, width, 'x1.0', sum='dust')
                            for ccy in ('EUR', 'USD', 'RUB') for width in range(388, 405, 2)], 'ccy')
        print('FIAT-TILES margin band (sideBySide, where)', json.dumps(
            {f['name']: [m['sideBySide'], m['tiles']['ln']['fiatWhere']] for f, m in cls.runs}))

    def test_the_gap_beside(self):
        beside = 0
        for f, m in self.runs:
            with self.subTest(frame=f['name']):
                for name, line, _row in _lines(m):
                    if line['fiatWhere'] == 'beside':
                        beside += 1
                        self.assertLessEqual(line['satUnit']['x'] + line['satUnit']['w'] + 12 + 4,
                                             line['fiatAmount']['x'] + 0.5, name)
                    else:
                        self.assertEqual('below', line['fiatWhere'], name)
        self.assertGreater(beside, 0)


class TestPrecision(unittest.TestCase):
    """BR-304 fix1 (review A, F1 a, F3): a currency shown with more decimals than two (BHD, XAU, BTC — PRECISION), a
    phone at x1.0, a few sat in each part (FLIP_SUMS «dust»): over the five rate steps of FLIP_SEQ the parts' columns
    AND the card's height stay the same; and the real fiat line drawn with the rate is never wider than the worst-case
    line measured apart from the tab (_worst_need: a bare text of the fiat value's role, one zero per decimal)"""

    @classmethod
    def setUpClass(cls):
        frames = [_frame('prec-%s' % ccy, FLIP_SUMS['dust'], ccy, 360, 'x1.0', sum='dust', seq=FLIP_SEQ, decimals=d)
                  for ccy, d in PRECISION.items()]
        for f in frames:
            f['fx'] = 'norate'
        cls.runs = list(zip(frames, _run(frames)))
        print('FIAT-TILES precision (sideBySide, card height per step; worst-case need, half; drawn line)', json.dumps(
            {f['name']: [[x['sideBySide'] for x in r['steps']], [x['card']['height'] for x in r['steps']],
                         _worst_need(r['steps'][-1], r['ruler']), _line_need(r['steps'][1], r['rulerRate'])[0]]
             for f, r in cls.runs}))

    def test_columns_hold(self):
        for f, r in self.runs:
            with self.subTest(frame=f['name']):
                want = TestRateFlips.expected(f, r)
                self.assertEqual([want] * 5, [x['sideBySide'] for x in r['steps'][:-1]])

    def test_height_holds(self):
        for f, r in self.runs:
            with self.subTest(frame=f['name']):
                heights = [x['card']['height'] for x in r['steps'][:-1]]
                self.assertEqual([heights[0]] * 5, heights)

    def test_the_worst_line_bounds_the_drawn_one(self):
        """the premise of the rule (F3), against what Qt drew with the rate, not against a copy of the rule (a label's
        box is whole px, its text a fraction narrower: within half a dp)"""
        for f, r in self.runs:
            with self.subTest(frame=f['name']):
                need, _half = _worst_need(r['steps'][-1], r['ruler'])
                self.assertLessEqual(_line_need(r['steps'][1], r['rulerRate'])[0], need + 0.5)


# BR-304 fix1 (re-review A-1, N2): the currencies the person picks one after another in Settings, the sums staying — a
# 2-decimal code, a 4-decimal one, the 2-decimal one again, an 8-decimal one — and each one's fiat value of 5 sat, by
# hand: 5 x 87 654.32 / 10^8 = 0.0044 EUR -> «0.00»; 5 x 33.4521 / 10^8 = 0.0000017 XAU -> «0.0000»;
# 5 x 1 / 10^8 = 0.00000005 BTC -> «0.00000005». (BR-312, plan v3 E2: XAU, not BHD — with the rows counted the worst
# lines of EUR and BHD are too close for EUR to stand side by side with its 4 + 3 dp while BHD is judged stacked)
CCY_CHANGE = (('EUR', '0.00'), ('XAU', '0.0000'), ('EUR', '0.00'), ('BTC', '0.00000005'))
# BR-312 (plan v3 E2): the width of the frame — EUR's worst line within a half less 4 + 3 dp (its fiat then beside, the
# 4 dp of D2), XAU's and BTC's 3 dp or more beyond it (one under the other); measured in the report (probe probeW)
CCY_WIDTH = 410


class TestCurrencyChange(unittest.TestCase):
    """BR-304 fix1 decision 1 («the grid re-decides when the person changes the fiat currency»), re-review A-1 N2: a
    width between a phone and the unfolded Fold (CCY_WIDTH) at x1.0, the rate known, the SAME few sat in each part
    (FLIP_SUMS «dust») at every step of one driver, and
    ONLY the currency changing (CCY_CHANGE) — no sum's text changes, so only the currency's own signal can re-decide the
    grid. At each step: the parts' columns those the worst-case line measured apart from the tab gives (_worst_need: a
    bare text of the fiat value's role with the hand table's decimals — EUR 2, PRECISION — never QEFX's), which puts
    EUR side by side — with 4 + 3 dp to spare (plan v3 E2) — and XAU / BTC one under the other (the frame's premise,
    asserted first: else the cell tests no change); the fiat of every line beside the sats; and the card's height the
    design's table gives for that grid with nothing under the sats (_HEIGHTS at x1.0, the same at 360 and 690 dp: side by
    side, its «0» row; one under the other with the fiat beside, its «21 000» row)"""

    @classmethod
    def setUpClass(cls):
        decimals = dict(EUR=2, **PRECISION)
        frames = [_frame('ccy-%d-%s' % (i, ccy), FLIP_SUMS['dust'], ccy, CCY_WIDTH, 'x1.0', decimals=decimals[ccy])
                  for i, (ccy, _fiat) in enumerate(CCY_CHANGE)]
        cls.runs = list(zip(frames, _run(frames)))
        print('FIAT-TILES currency change (sideBySide, the fiat place, card height; worst-case need, half)', json.dumps(
            {f['name']: [m['sideBySide'], [m['tiles'][t]['fiatWhere'] for t in ('on', 'ln')], m['card']['height'],
                         _worst_need(m, m['ruler'])] for f, m in cls.runs}))

    def setUp(self):
        # the steps are what the cell says: the same sats drawn in both parts, the new currency's fiat value by hand
        self.assertEqual([(('5', '5'), ((APPROX + fiat, ccy),) * 2) for ccy, fiat in CCY_CHANGE],
                         [(tuple(m['tiles'][t]['sats']['text'] for t in ('on', 'ln')),
                           tuple(_fiat_text(m['tiles'][t]) for t in ('on', 'ln'))) for _f, m in self.runs])
        # the columns measured apart from the tab: a half holds the worst-case line (3 dp or more away, else no verdict)
        self.want = []
        for _f, m in self.runs:
            need, half = _worst_need(m, m['ruler'])
            if abs(need - half) < 3:
                raise AssertionError('too close to judge: %r %r' % (need, half))
            if need < half:   # E2: side by side with its fiat beside — the 4 dp of D2 and 3 dp of verdict to spare
                self.assertLessEqual(need, half - 4 - 3, 'the premise of the frame: %r %r' % (need, half))
            self.want.append(need < half)
        self.assertEqual([True, False, True, False], self.want, 'the premise of the frame')

    def test_the_columns_follow_the_currency(self):
        self.assertEqual([(w, ['beside'] * 4) for w in self.want],
                         [(m['sideBySide'], [line['fiatWhere'] for _n, line, _r in _lines(m)]) for _f, m in self.runs])

    def test_the_height_follows_the_currency(self):
        side, stacked = _HEIGHTS[('0', 'EUR', 360, 'x1.0')], _HEIGHTS[('21k', 'EUR', 360, 'x1.0')]
        self.assertEqual([side if w else stacked for w in self.want],
                         [round(m['card']['height']) for _f, m in self.runs])


class TestCheapUnit(unittest.TestCase):
    """RECORDED, not a goal: a currency whose unit is worth less than a sat (IDR: more whole digits than the sats) is NOT
    bounded by the worst-case line — accepted 30.11 by the coordinator, BR-304 fix1 decision 2. In its band of sums
    and widths (this frame: a width between a phone and the unfolded Fold, x1.0, a thousand sat in each part — its
    worst-case need, half and drawn line are printed) the parts stay side by side at every rate step, the real fiat
    line goes below the sats once the rate is known, and the card is taller then. A cure turns this red on purpose:
    rewrite it then"""

    @classmethod
    def setUpClass(cls):
        # (BR-312: re-recorded inside this sum's band with the rows counted — the band measured in the track's report,
        # probe probeW; the width of the base frame now puts the parts one under the other)
        f = _frame('cheap-IDR', (1_000, 1_000, 2_000, 1_000, 1_000), 'IDR', 500, 'x1.0', seq=FLIP_SEQ)
        f['fx'] = 'norate'
        cls.r = _run([f])[0]
        print('FIAT-TILES cheap unit (sideBySide, card height per step; worst-case need, half; drawn line)', json.dumps(
            [[x['sideBySide'] for x in cls.r['steps']], [x['card']['height'] for x in cls.r['steps']],
             _worst_need(cls.r['steps'][-1], cls.r['ruler']), _line_need(cls.r['steps'][1], cls.r['rulerRate'])[0]]))

    def test_the_accepted_height_change(self):
        steps = self.r['steps'][:-1]   # start, rate, failed fetch (fresh), stale, back
        self.assertEqual([True] * 5, [x['sideBySide'] for x in steps])
        self.assertEqual(['', 'below', 'below', '', 'below'], [x['tiles']['on']['fiatWhere'] for x in steps])
        self.assertEqual([False, True, True, False, True],
                         [x['card']['height'] > steps[0]['card']['height'] + 0.5 for x in steps])


# BR-304 fix1 (review A, F2): DIFFERENT sums in the parts — (on-chain, Lightning) -> the stand's figures (on-chain,
# Lightning, the total, «can send», «can receive»)
FLIP_ASYM = {('0', '21k'): (0, 21_000, 21_000, 20_790, 21_000),
             ('21k', '0'): (21_000, 0, 21_000, 0, 1_000_000),
             ('21k', '21btc'): ASYM[('21k', '21btc')],
             ('21btc', '21k'): ASYM[('21btc', '21k')],
             ('dust', '2btc'): (5, 200_000_000, 200_000_005, 198_000_000, 200_000_000),
             ('2btc', 'dust'): (200_000_000, 5, 200_000_005, 5, 5),
             ('0', '2btc'): (0, 200_000_000, 200_000_000, 198_000_000, 200_000_000),
             ('2btc', '0'): ASYM[('2btc', '0')]}


class TestRateFlipsDifferentSums(TestRateFlips):
    """BR-304 fix1 (review A, F2): the grid is decided by the WIDER part's worst-case line — TestRateFlips' two cells
    over frames whose parts hold different sums (FLIP_ASYM, both orders), a phone at x1.0 and the unfolded Fold at x1.0
    and x1.5, EUR and RUB; _worst_need takes the widest part"""

    @classmethod
    def setUpClass(cls):
        frames = [_frame('asym-%s-%s-%s-%d-%s' % (on, ln, ccy, width, scale), sums, ccy, width, scale, seq=FLIP_SEQ)
                  for ccy in ('EUR', 'RUB') for width, scale in ((360, 'x1.0'), (690, 'x1.0'), (690, 'x1.5'))
                  for (on, ln), sums in FLIP_ASYM.items()]
        for f in frames:
            f['fx'] = 'norate'
        cls.runs = _run_by(frames, 'ccy')
        print('FIAT-TILES asym flips (sideBySide: start, rate, failed fetch, stale, back; fiat off)', json.dumps(
            {f['name']: [x['sideBySide'] for x in r['steps']] for f, r in cls.runs}))

# --- BR-540 (track receive-parts-ui, fix round 1, review B F2): «↙ ≈ M» — the tile's «can receive» is M with «≈» while
# it is above X (two channels). The frames above have one channel (M = X, no «≈»); the frames below the same sums with
# M above X (the stub: X = M - 1, `approx`), so the «↙» row draws «≈ M» — wider by «≈» and its no-break space


def _approx_premise(test, m, f):
    """the frame is what the cell says: «↙» drawn with «≈» exactly when its sum is not 0"""
    receive = m['tiles']['ln']['rows']['receive']['sats']['text']
    test.assertEqual(f['sums'][4] > 0, receive.startswith(APPROX), receive)


class TestFramesApprox(unittest.TestCase):
    """acceptance 5 with «↙ ≈ M»: the frame matrix of TestFrames (light; EUR and RUB; every width, text size and sum)
    with M above X — no text cut, elided, wider than its box, outside its part or the card, or over another; no Qt
    message but the known loop"""

    @classmethod
    def setUpClass(cls):
        frames = [dict(f, name='approx-' + f['name'], approx=True) for f in _frames() if f['theme'] == 'light']
        cls.frames = _run_by(frames, 'ccy')
        print('FIAT-TILES approx frames:', len(cls.frames))

    def test_the_frames_draw_the_sign(self):
        for f, m in self.frames:
            with self.subTest(frame=f['name']):
                _approx_premise(self, m, f)

    def test_a5_nothing_cut(self):
        for f, m in self.frames:
            with self.subTest(frame=f['name']):
                self.assertEqual([], m['problems'])

    def test_a5_no_qml_message_but_the_known_loop(self):
        for f, m in self.frames:
            with self.subTest(frame=f['name']):
                self.assertEqual([], [x for x in m['messages'] if not ('HomeTab.qml' in x and '"width"' in x
                                                                       and 'Binding loop detected for property' in x)])


class TestRateLateApprox(unittest.TestCase):
    """the rate comes after the start (as TestRateLate) with «↙ ≈ M»: EUR, x1.0, 344 / 360 / 690 dp — 21 000 sat and
    2 BTC in each part (SUMS). The columns never move with the rate (BR-304), nothing is cut before or after it; where
    every line holds its fiat beside its sats the card neither moves nor changes its height (21 000 sat on the phones,
    2 BTC on the unfolded Fold).
    RECORDED, not a goal (the owner's word is asked, fix round 1 of receive-parts-ui): 2 BTC on the phones (344 / 360
    dp) — the «↙ ≈ M» line with its fiat needs more than the room less 4 dp (the second measure, _line_need), so the
    fiat of every line goes under the sats when the rate comes and the card grows by those four fiat lines (one
    bodySmall line each, _FIAT_LINE) — as 21 BTC in roubles and 2 BTC at x1.5 already do without «≈» (_HEIGHTS). A
    cure turns this red on purpose: rewrite it then"""

    @classmethod
    def setUpClass(cls):
        frames = [dict(name='late-approx-%s-%d' % (s, width), sum=s, ccy='EUR', width=width, scale='x1.0',
                       theme='light', fx='norate', sums=SUMS[s], setting=100, system=1.0, late=True, approx=True)
                  for s, widths in (('21k', (344, 360)), ('2btc', (344, 360, 690))) for width in widths]
        cls.runs = {(f['sum'], f['width']): (f, m) for f, m in zip(frames, _run(frames))}
        table = {}
        for k, (f, m) in cls.runs.items():
            try:   # the widest line with the rate and the room less 4 dp (None: a line not at its full size)
                need, half, one = _line_need(m['after'], m['ruler'])
                edge = [round(need, 2), round((half if m['after']['sideBySide'] else one) - 4, 2)]
            except AssertionError:
                edge = [None, None]
            table['%s-%d' % k] = [m['before']['card']['height'], m['after']['card']['height'],
                                  m['before']['sideBySide'], m['after']['sideBySide']] + edge
        print('FIAT-TILES late approx (height before, after; side by side before, after; need, room less 4)',
              json.dumps(table))

    def test_the_frames_draw_the_sign(self):
        for k, (f, m) in self.runs.items():
            with self.subTest(frame=k):
                _approx_premise(self, m['before'], f)
                _approx_premise(self, m['after'], f)

    def test_the_columns_never_move_nothing_cut(self):
        for k, (f, m) in self.runs.items():
            with self.subTest(frame=k):
                self.assertEqual(m['before']['sideBySide'], m['after']['sideBySide'])
                self.assertEqual(([], []), (m['before']['problems'], m['after']['problems']))

    def test_no_jump_where_the_fiat_stands_beside(self):
        for k in (('21k', 344), ('21k', 360), ('2btc', 690)):
            with self.subTest(frame=k):
                f, m = self.runs[k]
                self.assertEqual(['beside'] * 4, [line['fiatWhere'] for _n, line, _r in _lines(m['after'])])
                self.assertAlmostEqual(m['before']['card']['height'], m['after']['card']['height'], delta=0.5)

    def test_recorded_2btc_on_a_phone_the_fiat_goes_below(self):
        for k in (('2btc', 344), ('2btc', 360)):
            with self.subTest(frame=k):
                f, m = self.runs[k]
                a = m['after']
                need, half, one = _line_need(a, m['ruler'])
                self.assertGreater(need, (half if a['sideBySide'] else one) - 4)
                self.assertEqual(['below'] * 4, [line['fiatWhere'] for _n, line, _r in _lines(a)])
                blocks = [line['fiatBox']['height'] for _n, line, _r in _lines(a)]
                for b in blocks:
                    self.assertAlmostEqual(_FIAT_LINE['x1.0'], b, delta=0.5)
                self.assertAlmostEqual(m['before']['card']['height'] + sum(blocks), a['card']['height'], delta=1)


# the sums of TestRateFlipsApprox: FLIP_SUMS, but the inbound-only wallet's «↙» at 100 000 sat — with «≈» its worst-case
# line of 1 000 000 sat lands within 3 dp of a half on the unfolded Fold at x1.0, where the second measure gives no
# verdict (fix round 1 run); the frame at 580 dp keeps 1 000 000
APPROX_FLIP_SUMS = dict(FLIP_SUMS, inbound=(0, 0, 0, 0, 100_000))


class TestRateFlipsApprox(TestRateFlips):
    """BR-304 with «↙ ≈ M»: TestRateFlips' two cells (the columns the same at every rate step, nothing cut) over its
    frames in EUR and RUB with M above X (APPROX_FLIP_SUMS) — the second measure takes the row's «≈» in its drawn line
    and not in its worst-case fiat line (as the tab, check E2)"""

    @classmethod
    def setUpClass(cls):
        frames = [_frame('flipx-%s-%s-%d-%s' % (s, ccy, width, scale), APPROX_FLIP_SUMS[s], ccy, width, scale, sum=s,
                         seq=FLIP_SEQ, approx=True)
                  for ccy in ('EUR', 'RUB') for scale in ('x1.0', 'x1.5') for width in (344, 360, 690)
                  for s in APPROX_FLIP_SUMS]
        frames.append(_frame('flipx-inbound-EUR-580-x1.0', FLIP_SUMS['inbound'], 'EUR', 580, 'x1.0', sum='inbound',
                             seq=FLIP_SEQ, approx=True))
        for f in frames:
            f['fx'] = 'norate'
        cls.runs = _run_by(frames, 'ccy')
        print('FIAT-TILES approx flips (sideBySide: start, rate, failed fetch, stale, back; fiat off)', json.dumps(
            {f['name']: [x['sideBySide'] for x in r['steps']] for f, r in cls.runs}))

    def test_the_frames_draw_the_sign(self):
        for f, r in self.runs:
            with self.subTest(frame=f['name']):
                for step in r['steps']:
                    _approx_premise(self, step, f)


if __name__ == '__main__':
    unittest.main()
