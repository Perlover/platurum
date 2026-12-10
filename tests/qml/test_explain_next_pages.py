"""Platurum, track explain-next (BR-164; plan v1 S2, S3, v2 + E7, E14): the REAL HomeTab.qml and InvoicePage.qml.

- S2 (home): the real HomeTab in a 360 x 800 window over a wallet object with the home figures (a stub: the tab only
  reads its balances) — a tap on a part opens only that part's window (app.explainMoney(topic, false)), a tap on the
  total, on the card's padding or between the parts opens only «Wallet balance» (app.pushPage(balanceDetails)); a
  vertical swipe from a part, the total or the padding opens nothing; a press on a part does not light the card
  (neither cardTap.down nor the pressed layer the card's background draws, review B3), a press on the total does; at
  100 % and 115 % the parts stand side by side, at 130 % and 150 % in one column (design 4.1, §8), the titles never cut.
  115 % and 130 % are the phone's font scale 1.15 / 1.3 over the app's setting 100 % (the app's own steps are 100 / 125
  / 150). The same taps, swipes and titles at the widths S2 had not run (review B6, its probe): 320 dp (below 360 the
  card is compact and its parts one column — the base's rule, e417c96a5) and 411 dp (the emulator of the device run:
  side by side at 150 % too, as the device showed, device/NOTES.md). The card's button is D8'' (the plan change agreed
  by the coordinator): under the column inside the card's one content item. The taps are real mouse events (QTest).
- «Wallet balance» (review B2): the REAL BalanceDetailsPage over a wallet object with the page's figures (a stub), the
  REAL factory app.explainMoney (cut out of main.qml AS TEXT: linter) and the REAL ExplainMoneySheet — a tap on the row
  «On-chain» opens the window 'onchain' (design 9), one window; a tap on «Total» (no explanation) opens none.
- S3 (invoice page): the real InvoicePage over a REAL QEInvoiceParser and QEWallet (a wallet with no coin and no
  channel: every invoice is refused): «Why? ›» only with the refusal «Insufficient balance», in the three colours of
  the status card (an invoice with an expiry: errorContainer; an address: secondaryContainer; a failed payment:
  tertiaryContainer), a tap anywhere on the card → app.explainMoney('pay', false, '', invoice), a vertical swipe → no
  call; nothing for «Max». The page's wiring: the wallet's balanceChanged reaches invoice.recheckOnBalance() (a
  recorder subclass of the parser counts the calls) — also on a PAYABLE Lightning page (BR-287, review B F1: the
  recorder holds the figure the gate compares for that one job), which then shows the refusal at once.
Expected values: literals (the topics, the route, the column counts of design §8, the M3 colour roles by name).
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
SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'

_DRIVER = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
args = json.loads(sys.argv[2])
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QPoint, Qt, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType, qmlRegisterUncreatableType
from PyQt6.QtTest import QTest
from electrum import constants
constants.BitcoinTestnet.set_as_network()
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetypes import QEAmount

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
import traceback
from PyQt6.QtCore import qInstallMessageHandler
qml_messages = []
qInstallMessageHandler(lambda _t, _c, text: qml_messages.append(text))
python_errors = []   # an exception in a slot (without a hook PyQt aborts): recorded, the run goes on
sys.excepthook = lambda kind, value, tb: python_errors.append(''.join(traceback.format_exception(kind, value, tb))[-600:])

class Dummy(QObject):
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
# BR-288 (invoice-can-send, plan v2 D6): Amount is registered BEFORE a type whose properties are Amounts — registered
# the other way round, QML reads every QEAmount property of QEInvoice as `undefined` (measured: the page's
# invoice.amount; the run is in the track's report); qeinvoice is imported after it, as test_amounts_tile does
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')
from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser
qmlRegisterType(QEInvoice, 'org.electrum', 1, 0, 'Invoice')

class Fx(QObject):
    enabledUpdated = pyqtSignal()
    quotesUpdated = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return ''
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtSlot('QVariant', result=bool)
    def isRecent(self, timestamp): return True

class HomeWallet(QObject):
    balanceChanged = pyqtSignal()
    synchronizingChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._c = QEAmount(amount_sat=95_000, parent=self)
        self._l = QEAmount(amount_sat=1_188_500, parent=self)
        self._t = QEAmount(amount_sat=1_283_500, parent=self)
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return True
    @pyqtProperty(bool, notify=synchronizingChanged)
    def synchronizing(self): return False
    @pyqtProperty(str, constant=True)
    def synchronizingProgress(self): return ''
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def confirmedBalance(self): return self._c
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningBalance(self): return self._l
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def totalBalance(self): return self._t
    @pyqtProperty(QObject, constant=True)
    def historyModel(self): return None

class BalanceWallet(HomeWallet):
    """the figures «Wallet balance» reads (HomeWallet's, the rest empty) and the sheet's call of explainMoney"""
    def __init__(self):
        super().__init__()
        self._empty = QEAmount(parent=self)
        self._send = QEAmount(amount_sat=673_287, parent=self)
        self._recv = QEAmount(amount_sat=500_000, parent=self)
        # BR-540 (receive-parts-ui fix round 1, review B N2): M of two channels, one sat above X — the page's «Can
        # receive» draws «≈ 500 001»
        self._parts = QEAmount(amount_sat=500_001, parent=self)
        self.asked = []
    @pyqtProperty(QEAmount, constant=True)
    def lightningBalanceFrozen(self): return self._empty
    @pyqtProperty(QEAmount, constant=True)
    def frozenBalance(self): return self._empty
    @pyqtProperty(QEAmount, constant=True)
    def unconfirmedBalance(self): return self._empty
    @pyqtProperty(QEAmount, constant=True)
    def lightningCanSend(self): return self._send
    @pyqtProperty(QEAmount, constant=True)
    def lightningCanReceive(self): return self._recv
    # BR-540 (receive-parts-ui D1): the page's «Can receive» is M (fix round 1: above X, two channels)
    @pyqtProperty(QEAmount, constant=True)
    def lightningCanReceiveParts(self): return self._parts
    @pyqtProperty(str, constant=True)
    def channelFundingNote(self): return ''
    @pyqtSlot(result='QVariantMap')
    def getBalancesForPiechart(self):
        return dict(total=1_283_500, lightning=1_188_500, confirmed=95_000, frozen=0, unconfirmed=0, unmatured=0,
                    f_lightning=0)
    @pyqtSlot(str, 'QVariantList', result='QVariantMap')
    def explainMoney(self, topic, order):
        self.asked.append(topic)
        return {}

class Daemon(QObject):
    walletLoaded = pyqtSignal()
    currentWalletChanged = pyqtSignal()
    def __init__(self, wallet):
        super().__init__()
        self._fx, self._w = Fx(), wallet
    @pyqtProperty(QObject, notify=currentWalletChanged)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx

class Network(QObject):
    statusChanged = pyqtSignal()
    @pyqtProperty(bool, notify=statusChanged)
    def isConnected(self): return True
    @pyqtProperty(str, notify=statusChanged)
    def serverStatus(self): return 'Connected'
    @pyqtProperty(int, constant=True)
    def gossipSyncProgress(self): return -1
    @pyqtProperty(int, constant=True)
    def chaintips(self): return 1
    @pyqtProperty('QVariantMap', constant=True)
    def proxy(self): return {'enabled': False}
    @pyqtProperty(str, constant=True)
    def networkName(self): return 'regtest'
    @pyqtProperty(bool, constant=True)
    def isTestNet(self): return True
    @pyqtProperty(bool, constant=True)
    def isLagging(self): return False
    @pyqtProperty(str, constant=True)
    def gossipMapNotice(self): return ''
    @pyqtProperty(bool, constant=True)
    def gossipMapLoading(self): return False

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args.get('system', 1.0)
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(str, result=bool)
    def isPluginEnabled(self, _name): return False
    @pyqtSlot()
    def haptic(self): pass

class RecParser(QEInvoiceParser):
    """the real parser; counts the page's calls of recheckOnBalance. `ln_max` (review B, F1): the Lightning figure the
    gate compares, held by a job (the scene's wallet has no channel); None: the real one"""
    def __init__(self):
        super().__init__()
        self.rechecks = 0
        self.ln_max = None
    def get_max_spendable_lightning(self):
        return self.ln_max if self.ln_max is not None else super().get_max_spendable_lightning()
    @pyqtSlot()
    def recheckOnBalance(self):
        self.rechecks += 1
        super().recheckOnBalance()

tmp = args['tmp']
config = SimpleConfig({'electrum_path': tmp})
config.GUI_QML_M3_TEXT_SCALE = args['setting']
config.BTC_AMOUNTS_DECIMAL_POINT = 0
qeconfig = QEConfig(config)

out = {}
if args['mode'] == 'invoice':
    from tests import restore_wallet_from_text__for_unittest
    from electrum.payment_identifier import PaymentIdentifier
    from electrum.gui.qml.qewallet import QEWallet
    from electrum import util
    loop, stop_loop, loop_thread = util.create_and_start_event_loop()   # the app's loop, in its own thread
    wallet =restore_wallet_from_text__for_unittest(args['seed'], path=None, config=config)['wallet']
    wallet.db.put('stored_height', 1010)
    qw = QEWallet(wallet)
    daemon = Daemon(qw)
    invoice = RecParser()
    invoice.wallet = qw
elif args['mode'] == 'balance':
    daemon = Daemon(BalanceWallet())
else:
    daemon = Daemon(HomeWallet())

engine = QQmlEngine()
ctx = engine.rootContext()
keep = [AppController(), Network()]   # (a context property does not own its object)
for name, obj in (('Config', qeconfig), ('AppController', keep[0]), ('Daemon', daemon), ('Network', keep[1])):
    ctx.setContextProperty(name, obj)
if args['mode'] == 'invoice':
    ctx.setContextProperty('TheInvoice', invoice)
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

def settle(s=0.4):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

def point(name):
    p = json.loads(w.pointOf(name))
    return QPoint(round(p[0]), round(p[1]))

def tap(name):
    w.clear()
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point(name))
    settle(0.3)
    return json.loads(w.calls())

def press_state(name):
    p = point(name)
    QTest.mousePress(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    settle(0.15)
    st = json.loads(w.pressed())
    QTest.mouseRelease(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    settle(0.3)
    return st

def swipe(name, dy):
    w.clear()
    p = point(name)
    QTest.mousePress(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    for k in range(1, 11):
        QTest.mouseMove(w, QPoint(p.x(), p.y() + round(dy * k / 10)), 20)
    QTest.mouseRelease(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(p.x(), p.y() + dy), 20)
    settle(0.3)
    return json.loads(w.calls())

settle(0.6)
if args['mode'] == 'home':
    out['layout'] = json.loads(w.layout())
    out['taps'] = {n: tap(n) for n in ('onchain', 'lightning', 'total', 'padding', 'gap')}
    out['swipes'] = {n: swipe(n, 60) for n in ('onchain', 'lightning', 'total', 'padding')}
    out['swipesUp'] = {n: swipe(n, -60) for n in ('onchain', 'total', 'padding')}
    out['pressed'] = {n: press_state(n) for n in ('onchain', 'total')}
elif args['mode'] == 'balance':
    from PyQt6.QtCore import QCoreApplication, QEvent
    out['rows'] = {}
    out['amounts'] = {n: json.loads(w.rowAmounts(n)) for n in ('Can send', 'Can receive')}   # BR-540 fix round 1
    for name in ('On-chain', 'Total'):
        daemon.currentWallet.asked.clear()
        QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point(name))
        settle(0.8)
        out['rows'][name] = dict(json.loads(w.sheetState()), asked=list(daemon.currentWallet.asked))
        w.closeSheet()
        settle(0.5)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)   # destroy() of the closed window
        settle(0.1)
else:
    for job in args['jobs']:
        if job.get('failed'):
            from electrum.invoices import PR_FAILED
            wallet.get_invoice_status = lambda inv: PR_FAILED   # a payment of it failed before
        else:
            wallet.__dict__.pop('get_invoice_status', None)
        invoice.ln_max = job.get('lnmax')
        print('stage resolve', job['name'], file=sys.stderr, flush=True)
        invoice.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, job['text']))
        w.showPage(json.dumps({}))
        settle(0.5)
        if job.get('override'):   # (after the page: its amount field hands its own text out when it is made)
            invoice.amountOverride = QEAmount(amount_sat=job['override'], amount_msat=job['override'] * 1000,
                                              is_max=job.get('max', False))
            settle(0.3)
        print('stage shown', job['name'], file=sys.stderr, flush=True)
        r = dict(json.loads(w.card()), userinfo=invoice.userinfo, insufficient=invoice.insufficient)
        if job.get('fall') is not None:   # BR-287 (review B, F1): a payable Lightning page, then its figure falls
            r['payBefore'] = dict(canPay=invoice.canPay, userinfo=invoice.userinfo, insufficient=invoice.insufficient)
            invoice.ln_max = job['fall']
            before = invoice.rechecks
            qw.balanceChanged.emit()
            settle(0.3)
            r['fallen'] = dict(json.loads(w.card()), canPay=invoice.canPay, userinfo=invoice.userinfo,
                               insufficient=invoice.insufficient, rechecks=invoice.rechecks - before)
        if job.get('state'):   # BR-288: what the page reads of the invoice's amount, and the BR-273 line under it
            r['state'] = json.loads(w.amountState())
        if job.get('taps'):
            r['tap'] = tap('card')
            r['tapWhy'] = tap('why') if r['why'] else None
            r['swipe'] = swipe('card', 80)
            before = invoice.rechecks
            qw.balanceChanged.emit()
            settle(0.3)
            r['rechecks'] = invoice.rechecks - before
        w.hidePage()
        settle(0.2)
        from PyQt6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)   # the page is gone before the next
        settle(0.1)
        out.setdefault('jobs', []).append(r)
out['pythonErrors'] = python_errors
out['qmlMessages'] = [m for m in qml_messages if 'pipewire' not in m][:40]
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_COMMON = r'''
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn
    font.pixelSize: m3.scaled(15)
    property var routes: ({ balanceDetails: 'balanceDetails' })
    property var log: []
    function pushPage(page, props) { log.push(['pushPage', '' + page]) }
    function pushPageOnRoot(page, props) { log.push(['pushPage', '' + page]) }
    function explainMoney(topic, replace, channelid, invoice) {
        log.push(['explainMoney', topic, replace, channelid === undefined ? null : channelid,
                  invoice === undefined ? null : (invoice === theInvoiceOrNull ? 'the invoice' : 'other')])
    }
    function clear() { log = [] }
    function calls() { return JSON.stringify(log) }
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
    function mid(item, dx, dy) {
        var p = item.mapToItem(null, dx === undefined ? item.width / 2 : dx, dy === undefined ? item.height / 2 : dy)
        return JSON.stringify([p.x, p.y])
    }
'''

_HOME_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    readonly property var theInvoiceOrNull: null
''' + _COMMON + r'''
    HomeTab { id: tab; anchors.fill: parent }
    function card() {   // the M3Card that holds the card's button
        var c = find(tab, 'homeCardTap').parent
        while (c && c.clickable === undefined) c = c.parent
        return c
    }
    function pointOf(name) {
        var on = find(tab, 'homePartOnchain'), ln = find(tab, 'homePartLightning')
        if (name === 'onchain') return mid(on)
        if (name === 'lightning') return mid(ln)
        if (name === 'total') {   // the total amount: the card's content, under «Balance»
            var c = card()
            return mid(c, c.width / 2, c.topPadding + 40)
        }
        if (name === 'padding') return mid(card(), 6, card().height / 2)
        // between the parts (side by side: the column gap; one above the other: the row gap)
        var sideBySide = Math.abs(on.y - ln.y) < 1
        if (sideBySide)
            return JSON.stringify([on.mapToItem(null, on.width + 4, on.height / 2).x, on.mapToItem(null, 0, on.height / 2).y])
        return JSON.stringify([on.mapToItem(null, on.width / 2, 0).x, on.mapToItem(null, 0, on.height + 4).y])
    }
    function pressed() {
        // the button's state and the pressed layer the card's background draws (HomeTab: the background's one child,
        // `visible: cardTap.down`; review B3)
        var bg = card().background
        return JSON.stringify({ card: find(tab, 'homeCardTap').down, layers: bg.children.length,
                                layer: bg.children[0].visible })
    }
    function titleOf(part) {
        // the part's title (the M3InfoLabel's text) as laid out
        var stack = [part], t = null
        while (stack.length) {
            var it = stack.pop()
            if (it.text === (part === find(tab, 'homePartOnchain') ? 'On-chain' : 'Lightning') && it.truncated !== undefined
                    && it.visible) { t = it; break }
            for (var i = 0; i < it.children.length; i++) stack.push(it.children[i])
        }
        // the info glyph after it (the M3InfoLabel's M3Icon 'info', a sibling of the text)
        var icon = null
        var kids = t ? t.parent.children : []
        for (var i = 0; i < kids.length; i++)
            if (kids[i].iconName === 'info') icon = kids[i]
        return t ? { truncated: t.truncated, contentWidth: t.contentWidth, width: t.width,
                     right: t.mapToItem(part, t.contentWidth, 0).x, partWidth: part.width,
                     glyphRight: icon ? icon.mapToItem(part, icon.width, 0).x : -1 } : null
    }
    function layout() {
        var on = find(tab, 'homePartOnchain'), ln = find(tab, 'homePartLightning')
        var grid = on.parent
        // side by side: the second part starts to the right of the first (their y differ when one amount wraps)
        return JSON.stringify({ textScale: m3.textScale, sideBySide: ln.x > on.x + on.width - 1,
                                on: titleOf(on), ln: titleOf(ln), needOn: on.needWidth, needLn: ln.needWidth,
                                half: (grid.width - grid.columnSpacing) / 2 })
    }
}
'''

_INVOICE_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    readonly property var theInvoiceOrNull: TheInvoice
    property var stack: ({ currentItem: null })
''' + _COMMON + r'''
    property Item page: null
    Component {
        id: pageComponent
        InvoicePage { }
    }
    function showPage(json) {
        page = pageComponent.createObject(app.contentItem, { invoice: TheInvoice, width: 360, height: 800 })
        return 'null'
    }
    function hidePage() {
        page.destroy()
        page = null
        return 'null'
    }
    function statusCard() {
        // the status card: the M3Card that holds the line «Why?» (objectName invoiceWhy)
        var why = find(page, 'invoiceWhy')
        var p = why.parent
        while (p && p.clickable === undefined) p = p.parent
        return p
    }
    function pointOf(name) {
        if (name === 'why') return mid(find(page, 'invoiceWhy'))
        var c = statusCard()
        return mid(c, 8, c.height / 2)   // the card's left padding, away from the line «Why?»
    }
    function role(color) {
        var names = ['errorContainer', 'secondaryContainer', 'tertiaryContainer', 'successContainer']
        for (var i = 0; i < names.length; i++)
            if (Qt.colorEqual(color, m3[names[i]])) return names[i]
        return '' + color
    }
    function amountState() {
        // (an amount property QML cannot read is `undefined`: reading its field would throw)
        var a = page.invoice.amount
        var l = find(page, 'amountLimitSend')
        return JSON.stringify({ amountType: (a === undefined || a === null) ? 'no amount object' : typeof a.isEmpty,
                                editmode: page._editmode,
                                line: l ? { visible: l.visible, text: l.text, enabled: l.enabled } : null })
    }
    function card() {
        var c = statusCard()
        var why = find(page, 'invoiceWhy')
        var t = why.children[0], ic = why.children[1]
        var tx = t.mapToItem(c, 0, 0).x, ix = ic.mapToItem(c, 0, 0).x
        return JSON.stringify({ visible: c.visible, clickable: c.clickable, color: role(c.color), why: why.visible,
                                whyText: why.visible ? why.children[0].text : '',
                                // where «Why? ›» stands: the word's left and right edge, the chevron's edges, the
                                // card's content right edge and width (design 4.2: under the text, at the right edge)
                                geo: { textLeft: tx, textRight: tx + t.contentWidth, iconLeft: ix, iconRight: ix + ic.width,
                                       contentRight: c.width - c.rightPadding, width: c.width } })
    }
}
'''


_STUB = r'''    function explainMoney(topic, replace, channelid, invoice) {
        log.push(['explainMoney', topic, replace, channelid === undefined ? null : channelid,
                  invoice === undefined ? null : (invoice === theInvoiceOrNull ? 'the invoice' : 'other')])
    }
'''


def _balance_scene():
    """«Wallet balance» with the app's own factory (linter: cut out of main.qml as text) instead of the stub"""
    from .explain_money_scene import factory_from_main_qml
    assert _STUB in _COMMON
    return r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    readonly property var theInvoiceOrNull: null
''' + _COMMON.replace(_STUB, '') + factory_from_main_qml() + r'''
    BalanceDetailsPage { id: page; anchors.fill: parent }
    function pointOf(name) {
        // the label of the row `name` (its M3InfoLabel): the row's button lies under it
        var stack = [page], label = null
        while (stack.length) {
            var it = stack.pop()
            if (it.labelImplicitWidth !== undefined && it.text === name && it.visible) { label = it; break }
            var kids = it.children || []
            for (var i = 0; i < kids.length; i++) stack.push(kids[i])
            if (it.contentItem && it.contentItem !== it && kids.indexOf(it.contentItem) < 0) stack.push(it.contentItem)
        }
        return mid(label)
    }
    // BR-540 (receive-parts-ui fix round 1, review B N2): the amounts the row `name` draws (in its label's target: the
    // row), as their M3AmountText is given them
    function rowAmounts(name) {
        var stack = [page], label = null
        while (stack.length) {
            var it = stack.pop()
            if (it.labelImplicitWidth !== undefined && it.text === name && it.visible) { label = it; break }
            var kids = it.children || []
            for (var i = 0; i < kids.length; i++) stack.push(kids[i])
            if (it.contentItem && it.contentItem !== it && kids.indexOf(it.contentItem) < 0) stack.push(it.contentItem)
        }
        var acc = [], todo = label ? [label.target] : []
        while (todo.length) {
            var x = todo.pop()
            if (!x || x.visible === false)
                continue
            if (x.amountText !== undefined && x.sats === true)
                acc.push(x.amountText)
            var ks = x.children || []
            for (var k = 0; k < ks.length; k++) todo.push(ks[k])
        }
        return JSON.stringify(label ? acc : null)
    }
    function sheetState() {
        var s = app._explainSheet
        return JSON.stringify({ n: app.activeDialogs.length, topic: s ? s.topic : '', title: s ? s.title : '',
                                opened: s ? s.opened : false })
    }
    function closeSheet() {
        if (app._explainSheet)
            app._explainSheet.closeNow()
    }
}
'''


def _run(mode, *, setting=100, system=1.0, jobs=None, width=360):
    tmp = tempfile.mkdtemp(prefix='explain-next-pages-')
    try:
        scene = (_HOME_SCENE if mode == 'home' else _balance_scene() if mode == 'balance' else _INVOICE_SCENE)
        if width != 360:   # the window's width (review B6: the home card at the widths S2 had not run)
            assert mode == 'home' and '    width: 360\n' in scene
            scene = scene.replace('    width: 360\n', '    width: %d\n' % width, 1)
        a = dict(mode=mode, setting=setting, system=system, jobs=jobs or [], m3=M3, scene=scene, tmp=tmp, seed=SEED)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        try:
            proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, json.dumps(a)], capture_output=True, text=True,
                                  env=env, timeout=int(os.environ.get('PAGES_TIMEOUT', '600')), cwd=ROOT)
        except subprocess.TimeoutExpired as e:
            err = e.stderr.decode(errors='replace') if isinstance(e.stderr, bytes) else (e.stderr or '')
            raise AssertionError('driver timed out: ' + err[-4000:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'] + '\n' + proc.stderr[-3000:])
    return out


PAGE = ['pushPage', 'balanceDetails']


class TestHomeTaps(unittest.TestCase):
    # (width dp, text size %) → the run's arguments: the text scale of design §8 at 360 dp — 100 % and 150 % (the app's
    # setting), 115 % and 130 % (the phone's font size 1.15 / 1.3 over the setting 100 %: the app's own steps are 100,
    # 125, 150); 320 and 411 dp at 100 % and 150 % (review B6)
    RUNS = {(360, 100): dict(setting=100), (360, 115): dict(setting=100, system=1.15),
            (360, 130): dict(setting=100, system=1.3), (360, 150): dict(setting=150),
            (320, 100): dict(setting=100), (320, 150): dict(setting=150),
            (411, 100): dict(setting=100), (411, 150): dict(setting=150)}

    @classmethod
    def setUpClass(cls):
        cls.runs = {k: _run('home', width=k[0], **kw) for k, kw in cls.RUNS.items()}
        print('S2', json.dumps({'%d/%d' % k: v for k, v in cls.runs.items()}))

    def test_s2_a_part_opens_its_window_the_rest_the_page(self):
        for setting, r in self.runs.items():
            with self.subTest(setting=setting):
                self.assertEqual([['explainMoney', 'onchain', False, None, None]], r['taps']['onchain'])
                self.assertEqual([['explainMoney', 'lightning', False, None, None]], r['taps']['lightning'])
                self.assertEqual([PAGE], r['taps']['total'])
                self.assertEqual([PAGE], r['taps']['padding'])
                self.assertEqual([PAGE], r['taps']['gap'])

    def test_s2_a_swipe_opens_nothing(self):
        for setting, r in self.runs.items():
            with self.subTest(setting=setting):
                self.assertEqual(dict(onchain=[], lightning=[], total=[], padding=[]), r['swipes'])
                self.assertEqual(dict(onchain=[], total=[], padding=[]), r['swipesUp'])

    def test_s2_a_press_on_a_part_does_not_light_the_card(self):
        for setting, r in self.runs.items():
            with self.subTest(setting=setting):
                self.assertEqual(dict(onchain=dict(card=False, layers=1, layer=False),
                                      total=dict(card=True, layers=1, layer=True)), r['pressed'])

    def test_s2_columns_and_whole_titles(self):
        # design §8 at 360 dp; 320 dp: one column (the base's compact card below 360 dp, e417c96a5); 411 dp: side by
        # side at 150 % too (the device run, device/NOTES.md: the fit rule of design 4.1 decides by width)
        expected = {(360, 100): (1.0, True), (360, 115): (1.15, True), (360, 130): (1.3, False), (360, 150): (1.5, False),
                    (320, 100): (1.0, False), (320, 150): (1.5, False), (411, 100): (1.0, True), (411, 150): (1.5, True)}
        self.assertEqual(set(expected), set(self.runs))
        for setting, r in self.runs.items():
            with self.subTest(setting=setting):
                L = r['layout']
                self.assertEqual(expected[setting], (round(L['textScale'], 2), L['sideBySide']))
                for part in ('on', 'ln'):
                    self.assertFalse(L[part]['truncated'])
                    self.assertLessEqual(L[part]['right'], L[part]['partWidth'])
                    # «icon + title + ⓘ» inside the part, within its 12 dp margin (design 4.1: never cut)
                    self.assertGreater(L[part]['glyphRight'], L[part]['right'])
                    self.assertLessEqual(L[part]['glyphRight'], L[part]['partWidth'] - 12)


class TestBalancePage(unittest.TestCase):
    """linter (the scene cuts the factory app.explainMoney out of main.qml as text, explain_money_scene); the page, its
    rows, the window and the taps are the real ones"""

    @classmethod
    def setUpClass(cls):
        cls.out = _run('balance')
        print('S4', json.dumps(cls.out))

    def test_s4_on_chain_opens_its_window(self):
        """linter (the factory cut out of main.qml as text); the page, the window and the tap are the real ones"""
        # design 9: «On-chain» of «Wallet balance» opens the "On-chain" window (the same as the home part's)
        self.assertEqual(dict(n=1, topic='onchain', title='On-chain', opened=True, asked=['onchain']),
                         self.out['rows']['On-chain'])

    def test_s4_a_row_without_an_explanation_opens_none(self):
        """linter (the factory cut out of main.qml as text); the page and the tap are the real ones"""
        self.assertEqual(dict(n=0, topic='', title='', opened=False, asked=[]), self.out['rows']['Total'])

    def test_br540_can_receive_is_m_with_its_sign(self):
        """linter (the factory cut out of main.qml as text); the page is the real one — BR-540 (receive-parts-ui fix
        round 1, review B N2): over a wallet whose M (500 001) is above X (500 000) «Can receive» draws «≈ 500 001»;
        «Can send» its own figure, 673 287, without «≈» (the stub's literals)"""
        self.assertEqual({'Can send': ['673\u00a0287'], 'Can receive': ['\u2248\u00a0500\u00a0001']},
                         self.out['amounts'])


class TestInvoiceCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ..explain_next_helpers import bolt11, outside_address
        from electrum import constants
        saved = constants.net
        constants.BitcoinTestnet.set_as_network()
        try:
            ln = bolt11(amount_msat=800_000_000)
            ln2 = bolt11(amount_msat=500_000_000)
            ln0 = bolt11(amount_msat=None)
            addr = outside_address()
        finally:
            constants.net = saved
        jobs = [dict(name='ln', text=ln, taps=True),                       # an expiry: errorContainer
                dict(name='addr', text='bitcoin:%s?amount=0.0009' % addr, taps=True),   # secondaryContainer
                dict(name='failed', text=ln2, failed=True, taps=True),     # tertiaryContainer
                dict(name='max', text=addr, override=1_000, max=True),     # «Max»: the transient refusal
                dict(name='noamount', text=ln0, state=True),                # BR-288: an invoice without an amount
                dict(name='payfall', text=ln, lnmax=900_000, fall=700_000)]   # BR-287: payable, then the figure falls
        out = _run('invoice', jobs=jobs)
        cls.jobs = {j['name']: r for j, r in zip(jobs, out['jobs'])}
        cls.errors = out['pythonErrors']
        print('S3', json.dumps(cls.jobs))
        print('S3 python errors in slots (recorded, not ours: see the report)', cls.errors, out['qmlMessages'])

    def test_s3_why_in_the_three_colours(self):
        for name, colour in (('ln', 'errorContainer'), ('addr', 'secondaryContainer'), ('failed', 'tertiaryContainer')):
            with self.subTest(name=name):
                r = self.jobs[name]
                self.assertEqual(('Insufficient balance', True), (r['userinfo'], r['insufficient']))
                self.assertEqual((True, True, colour, True, 'Why?'),
                                 (r['visible'], r['clickable'], r['color'], r['why'], r['whyText']))

    def test_s3_why_at_the_right_edge(self):
        # design 4.2: «Why? ›» under the text at the right edge — the chevron ends at the content's right edge, the
        # word right before it (2 dp apart), in the right half of the card (on the emulator the word stood at the left)
        for name in ('ln', 'addr', 'failed'):
            with self.subTest(name=name):
                g = self.jobs[name]['geo']
                self.assertAlmostEqual(g['contentRight'], g['iconRight'], delta=1)
                self.assertAlmostEqual(g['iconLeft'] - 2, g['textRight'], delta=1)
                self.assertGreater(g['textLeft'], g['width'] / 2)

    def test_s3_a_tap_anywhere_opens_the_sheet_a_swipe_nothing(self):
        call = ['explainMoney', 'pay', False, '', 'the invoice']
        for name in ('ln', 'addr', 'failed'):
            with self.subTest(name=name):
                r = self.jobs[name]
                self.assertEqual([call], r['tap'])
                self.assertEqual([call], r['tapWhy'])
                self.assertEqual([], r['swipe'])

    def test_s3_the_page_rechecks_on_the_balance(self):
        for name in ('ln', 'addr', 'failed'):
            with self.subTest(name=name):
                self.assertEqual(1, self.jobs[name]['rechecks'])

    def test_br288_the_page_reads_the_amount_and_shows_the_line(self):
        """BR-288 (plan v2 D6): the invoice's QEAmount property is defined in this scene (the driver registers Amount
        before it imports and registers Invoice), so the page enters its edit mode for an invoice without an amount and
        shows the BR-273 line under the field — the scene's wallet has no channel: «Can send: 0 sat», not tappable"""
        st = self.jobs['noamount']['state']
        line = st['line']
        # (one subTest per assertion: each is shown red on its own when its expectation is flipped)
        with self.subTest('amount'):
            self.assertEqual(('boolean', True), (st['amountType'], st['editmode']))
        with self.subTest('line shown, not tappable'):
            self.assertEqual((True, False), (line['visible'], line['enabled']))
        with self.subTest('line text'):
            self.assertEqual('Can send: 0 sat', line['text'].replace('&nbsp;', ' ').replace('\u00a0', ' '))

    def test_br287_a_payable_lightning_page_rechecks_on_the_balance(self):
        """BR-287 (plan v2 D4; review B, F1): the REAL page over a payable Lightning invoice (800 000 sat, the figure
        the gate compares held at 900 000); the figure falls to 700 000 and the wallet emits balanceChanged — the
        page's own wiring re-checks it once: «Insufficient balance» at once, with «Why? ›» on the red card, «Pay» off"""
        r = self.jobs['payfall']
        self.assertEqual(dict(canPay=True, userinfo='', insufficient=False), r['payBefore'])
        f = r['fallen']
        self.assertEqual((1, False, 'Insufficient balance', True, True, True, 'errorContainer'),
                         (f['rechecks'], f['canPay'], f['userinfo'], f['insufficient'], f['visible'], f['why'],
                          f['color']))

    def test_s3_no_why_with_max(self):
        r = self.jobs['max']
        self.assertEqual(('Insufficient balance', False), (r['userinfo'], r['insufficient']))
        self.assertEqual((False, False), (r['clickable'], r['why']))
