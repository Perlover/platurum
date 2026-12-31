"""Platurum, track second-link (BR-822, plan v2 + check edits E1-E5): a second payment link while an invoice page, its payment
window or its payment is there. This file: the scene of the track's cells and the cells C1-C10,
C13-C15 (fix round 1), C16 (fix round 2); the same link twice (C12) —
test_qml_second_link_same.py; the lifetime of a page's invoice object (C11) — test_qml_second_link_lifetime.py.

Behaviour (offscreen Qt, one subprocess per story, Material style): the REAL WalletMainView, PaymentFlow, InvoicePage,
InvoicesPage, ConfirmTxDialog, OfferPayPage, LnurlPayPage, MessageDialog, ExplainMoneySheet, NotificationPopup over the
REAL QEPIResolver, QEInvoiceParser, QEInvoice, QETxFinalizer, QEWallet and a real testnet wallet (segwit, unless the
story says p2pkh, a co-signer's or watch-only) with two coins of 300 000 sat; links come through app.pendingIntent, «click», «type», «now», «row» are real mouse clicks and keys; «back»,
«close» (a window), «unfold» and the steps of the lifetime cells call the scene. The window's page
functions (loadPage ... _dropMadePages), its authentication (handleAuthRequired ...), its Back (onClosing, goBack) and
explainMoney are cut out of the shipped main.qml (linter in that part: nothing is asserted on the text).
Stand-ins: the four tabs; the network (records the tx, then the wallet hears of it — or refuses, or answers after 3 s or 8 s, or
mines it first, or takes it and tells the wallet nothing, and has lost it when asked);
lnworker.pay_to_node (records, then paid / no path / paid after 3 s); «Can send» 1 000 000 sat and «there
are channels» in the Lightning stories; the LNURL-pay request (made by hand, handed to the resolver's signal); fiat:
one sat = 0.0001 EUR, a quote comes when the story says so; the clock of invoices, moved 7 s on by every link, so two taps of one link never make one id.
A = 50 000 sat, «coffee», label «beans»; B = 70 000 sat, «book», label «shelf»; lnA / lnB = Lightning invoices of the same
amounts. Expected values: literals written by hand from the brief's acceptance and the plan's table.

A state is written as five values:
- the windows over the page, from below: 'A 50 000 sat 5.00 EUR [beans] Pay...' — the payment window: whom it pays, the
  drawn amount and fiat, the drawn label (or the text under the empty field), its button («sent» before it: the green
  line); any other window by its title, an error with its text;
- the pages from the root ('*': superseded);
- the page on top as drawn: the address it shows, the amount, the message, the status line, its button;
- the stored invoices; the transactions sent (to whom, how much, their text in the history) and Lightning payments.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from .test_invoice_retry_amount import SEED
from .test_qml_keyboard_tap import M3, ROOT
from .test_qml_whats_new_scenes import _STUB_TAB

GUI = os.path.join(ROOT, 'electrum', 'gui')


def _cut(start, end):
    """linter part: the shipped main.qml from the line `start` up to `end`, each there exactly once"""
    with open(os.path.join(M3, 'main.qml'), encoding='utf-8') as f:
        text = f.read()
    assert text.count(start) == 1 and text.count(end) == 1, (start, end)
    return text[text.index(start):text.index(end)]


_SCENE = r'''
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import "controls"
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
    property M3Routes routes: M3Routes {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property QtObject infobanner: QtObject { function hide() {} function show(a, b) {} }
    property string pendingIntent: ''
    property var _pendingBiometricAuth: null
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn
    property Component messageDialog: Component { MessageDialog { onClosed: destroy() } }
    property Component passwordDialog: Component { PasswordDialog { onClosed: destroy() } }
    property Component genericShareDialog: Component { ShareDialog { onClosed: destroy() } }
    function showScreenError() { console.log('SCREEN ERROR') }
    @@SHEET@@
    property alias stack: mainStackView
    @@STACK@@
    @@AUTH@@
    StackView {
        id: mainStackView
        anchors.fill: parent
        function getRoot() { return mainStackView.get(0) }
        onBusyChanged: if (!busy) Qt.callLater(app._dropMadePages)
        onCurrentItemChanged: if (currentItem && currentItem.m3InvoicePage === true) app._invoices.push(currentItem.invoice)
    }
    NotificationPopup { id: notificationPopup; width: parent.width }
    Connections {
        target: Daemon.currentWallet
        function onAuthRequired(method, authMessage) { handleAuthRequired(Daemon.currentWallet, method, authMessage) }
        function onPaymentSucceeded(key) {
            notificationPopup.showPaymentSucceeded(Daemon.currentWallet.name, key,
                Daemon.currentWallet.successActionHeader(key), qsTr('Payment succeeded'))
        }
    }
    Component { id: viewComponent; WalletMainView {} }
    function open() { mainStackView.push(viewComponent, {}, StackView.Immediate); return '1' }
    function link(uri) { app.pendingIntent = uri; return '1' }
    function payState() {
        var p = mainStackView.currentItem
        if (!p || p.m3InvoicePage !== true || p.superseded === true) return JSON.stringify(null)
        var b = _find(p, function(i) { return i.variant === 'filled' && i.clicked !== undefined })
        return JSON.stringify(b ? b.text + (b.enabled ? ' ON' : ' off') : null)
    }
    // the controls of the invoice page on top: the text of the button that leaves it, its label field shown, its busy mark
    function controls() {
        var p = mainStackView.currentItem
        if (!p || p.m3InvoicePage !== true || p.superseded === true) return JSON.stringify(null)
        var leave = _find(p, function(i) { return i.clicked !== undefined && (i.text === 'Hide' || i.text === 'Cancel') })
        var label = _find(p, function(i) { return i.objectName === 'invoiceLabelField' })
        var busy = _find(p, function(i) { return i.animating !== undefined && i.phase !== undefined })
        return JSON.stringify([leave ? leave.text : null, label !== null, busy !== null])
    }
    function firstRow() {
        var d = _find(mainStackView.currentItem, function(i) { return i.getKey !== undefined && i.width > 0 })
        var p = d.mapToItem(null, d.width / 2, d.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    // a window is there (the modal shade is drawn) that app.activeDialogs does not have yet
    function opening() { return JSON.stringify([app.Overlay.overlay.visible, activeDialogs.length]) }
    // the QML side of the invoice object of every page that was on top, those that are still there
    property var _invoices: []
    function shells() {
        return JSON.stringify(_invoices.filter(function(o) { try { return o.fromLink !== undefined } catch (e) { return false } }).length)
    }
    function made() { return JSON.stringify(_invoices.length) }
    // the cursor stands in the amount field of the page on top
    function typing() {
        var f = _find(mainStackView.currentItem, function(i) { return i.btcfield !== undefined })
        return JSON.stringify(f !== null && f.btcfield.activeFocus)
    }
    function bellOnTop() { mainStackView.currentItem.Component.destruction.connect(function() { Bell.ring() }) }
    // a folded section of the uppermost window opened by its heading (no real click: it may lie below the view)
    function unfold(name) { _find(_top(), function(i) { return i.headline === name }).clicked(); return '1' }
    // the payment window's Amount is gone (as a page's property of a destroyed object is)
    function loseAmount() { activeDialogs[activeDialogs.length - 1].satoshis = null; return '1' }
    // the stack refuses an operation asked while it completes a push: an invoice opened from there comes after the event
    Component { id: busyPage; Item { property string key; objectName: 'busy'; Component.onCompleted: app.view().openInvoice(key) } }
    function openWhileBusy(key) { mainStackView.push(busyPage, { key: key }, StackView.Immediate); return '1' }
    function view() { return mainStackView.get(0) }
    // the window's own close request, as Android's back button comes (main.qml, onClosing -> goBack)
    @@BACK@@
    // the root replaced, as main.qml's replaceRoot does (another wallet): clear, then the new root
    function newRoot() { mainStackView.clear(); return open() }
    function closeTop() { activeDialogs[activeDialogs.length - 1].doClose(); return '1' }
    function back() { mainStackView.pop(); return '1' }
    function about() { pushPage(routes.about); return '1' }   // the real «About» over the page on top (BR-847)
    function _kids(item) {
        var kids = []
        var c = item.children || []
        for (var i = 0; i < c.length; i++) kids.push(c[i])
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0) kids.push(item.contentItem)
        return kids
    }
    function _texts(item, out) {
        if (!item || item.visible === false) return out
        if (item.truncated !== undefined && typeof item.text === 'string' && item.text !== '')
            out.push(item.text.replace(/<[^>]*>/g, '').replace(/\u00a0/g, ' '))
        else if (item.displayText !== undefined && item.cursorPosition !== undefined && item.text !== '')
            out.push('[' + item.text + ']')
        _kids(item).forEach(function(k) { _texts(k, out) })
        return out
    }
    function _root(d) { return d.contentItem.parent }
    function _find(item, pred) {
        if (!item || item.visible === false) return null
        if (pred(item)) return item
        var kids = _kids(item)
        for (var i = 0; i < kids.length; i++) { var f = _find(kids[i], pred); if (f) return f }
        return null
    }
    function _top() { return activeDialogs.length ? _root(activeDialogs[activeDialogs.length - 1]) : mainStackView.currentItem }
    // a control of the uppermost window (else of the page on top) by its text or objectName
    function at(name) {
        var it = _find(_top(), function(i) { return i.objectName === name || (i.text === name && i.clicked !== undefined)
            || (name === 'amount' && i.btcfield !== undefined) })
        if (!it) return JSON.stringify(null)
        if (name === 'amount') it = it.btcfield
        var p = it.mapToItem(null, it.width / 2, it.height / 2)
        return JSON.stringify([p.x, p.y, it.enabled])
    }
    function look() {
        var dl = activeDialogs.map(function(d) {
            var r = { title: d.title, texts: _texts(_root(d), []) }
            if (d.finalizer) {
                r.to = d.finalizer.address
                r.state = d.finalizer.sendState
                r.txid = d.finalizer.finalizedTxid
                r.amount = Number(d.finalizer.amount.satsInt)   // what the next build of the transaction would pay
            }
            return r })
        var pages = []
        for (var i = 0; i < mainStackView.depth; i++) {
            var p = mainStackView.get(i)
            pages.push([p.m3InvoicePage === true ? 'InvoicePage' : p.objectName || String(p).split('_QML')[0], p.superseded === undefined ? null : p.superseded])
        }
        return JSON.stringify({ dialogs: dl, pages: pages, top: _texts(mainStackView.currentItem, []),
                                snackbar: _texts(notificationPopup, []) })
    }
}
'''.replace('@@STACK@@', _cut('    function loadPage(url) {', '    property alias stack: mainStackView')) \
   .replace('@@SHEET@@', _cut('    property var _explainSheet: null', '    property alias passwordDialog: _passwordDialog')) \
   .replace('@@AUTH@@', _cut('    function handleAuthRequired(qtobject', '    function startSwap() {')) \
   .replace('@@BACK@@', _cut('    onClosing: (close) => {', '    function quitApp() {'))

_DRIVER = r'''
import asyncio, json, os, sys, time, traceback, types
sys.path.insert(0, sys.argv[1])
args = json.loads(sys.argv[2])
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QPoint, Qt, QTimer, QRegularExpression, QVariant
from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, qInstallMessageHandler, QSortFilterProxyModel
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlApplicationEngine, qmlRegisterType
from PyQt6.QtTest import QTest
from electrum import constants
constants.BitcoinTestnet.set_as_network()
from electrum.simple_config import SimpleConfig
from electrum.gui.qml import qeapp
from electrum.gui.qml.qeconfig import QEConfig
app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
said, errors = [], []
qInstallMessageHandler(lambda k, c, t: said.append(t))
def _hook(k, v, tb):
    t = ''.join(traceback.format_exception(k, v, tb))
    if tb is not None and tb.tb_frame.f_code.co_name == '<module>':
        print(t[-3000:], file=sys.stderr, flush=True)
        os._exit(3)
    errors.append(t[-1500:])
sys.excepthook = _hook

import weakref, gc, threading
from PyQt6 import sip
LAST = {}
ALIVE = []   # the Python half of every invoice object made
class Parser(qeapp.QEInvoiceParser):
    def __init__(self, parent=None):
        super().__init__(parent)
        ALIVE.append(weakref.ref(self))
    def get_max_spendable_lightning(self): return args.get('lnmax', 0)
    def _one_channel_msat(self): return args.get('lnmax', 0) * 1000
    def _has_open_channel(self): return True
class Saved(qeapp.QEInvoice):
    def __init__(self, parent=None):
        super().__init__(parent)
        ALIVE.append(weakref.ref(self))
    def get_max_spendable_lightning(self): return args.get('lnmax', 0)
    def _one_channel_msat(self): return args.get('lnmax', 0) * 1000
class Resolver(qeapp.QEPIResolver):
    def __init__(self, parent=None):
        super().__init__(parent)
        LAST['resolver'] = self
for cls, name in [(qeapp.QEAmount, 'Amount'), (qeapp.QEBytes, 'Bytes'), (qeapp.QENewWalletWizard, 'QNewWalletWizard'),
        (qeapp.QETermsOfUseWizard, 'QTermsOfUseWizard'), (qeapp.QEServerConnectWizard, 'QServerConnectWizard'),
        (qeapp.QEFilterProxyModel, 'FilterProxyModel'), (QSortFilterProxyModel, 'QSortFilterProxyModel'),
        (qeapp.QEWallet, 'Wallet'), (qeapp.QEBitcoin, 'Bitcoin'), (qeapp.QEQRParser, 'QRParser'), (qeapp.QEFX, 'FX'),
        (qeapp.QETxFinalizer, 'TxFinalizer'), (Resolver, 'PIResolver'), (Saved, 'Invoice'), (Parser, 'InvoiceParser'),
        (qeapp.QEAddressDetails, 'AddressDetails'), (qeapp.QETxDetails, 'TxDetails'), (qeapp.QEChannelOpener, 'ChannelOpener'),
        (qeapp.QELnPaymentDetails, 'LnPaymentDetails'), (qeapp.QEChannelDetails, 'ChannelDetails'),
        (qeapp.QESwapHelper, 'SwapHelper'), (qeapp.QERequestDetails, 'RequestDetails'), (qeapp.QELnurlAuth, 'LnurlAuth'),
        (qeapp.QEOfferPay, 'OfferPay'), (qeapp.QELnurlPay, 'LnurlPay'), (qeapp.QETxRbfFeeBumper, 'TxRbfFeeBumper'),
        (qeapp.QETxCpfpFeeBumper, 'TxCpfpFeeBumper'), (qeapp.QETxCanceller, 'TxCanceller'),
        (qeapp.QETxSweepFinalizer, 'SweepFinalizer'), (qeapp.FeeSlider, 'FeeSlider')]:
    qmlRegisterType(cls, 'org.electrum', 1, 0, name)

class Fx(QObject):
    enabledUpdated = pyqtSignal()
    quotesUpdated = pyqtSignal()
    @pyqtProperty(bool, notify=enabledUpdated)
    def enabled(self): return True
    @pyqtProperty(bool, notify=quotesUpdated)
    def rateKnown(self): return True
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtProperty('QRegularExpression', constant=True)
    def fiatAmountRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True):   # one sat = 0.0001 EUR
        return '%.2f' % ((v.satsInt if hasattr(v, 'satsInt') else int(v or 0)) / 10000)
    @pyqtSlot('QVariant', 'QVariant', result=str)
    def fiatValueHistoric(self, v, t): return ''
    @pyqtSlot(str, result=str)
    @pyqtSlot(str, bool, result=str)
    def satoshiValue(self, fiat, plain=True):
        try: return str(round(float(fiat) * 10000))
        except ValueError: return ''
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtSlot('QVariant', result=bool)
    def isRecent(self, t): return True
class Daemon(QObject):
    currentWalletChanged = pyqtSignal()
    walletLoaded = pyqtSignal()
    def __init__(self, w):
        super().__init__()
        self._w, self._fx = w, Fx()
    @pyqtProperty(QObject, notify=currentWalletChanged)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx
class Network(QObject):
    @pyqtProperty(str, constant=True)
    def gossipMapNotice(self): return ''
    @pyqtProperty(bool, constant=True)
    def isConnected(self): return True
class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtProperty(bool, constant=True)
    def wantClose(self): return False
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(str, result=bool)
    def isPluginEnabled(self, n): return False
    @pyqtSlot()
    def haptic(self): pass
    @pyqtSlot()
    def linkShown(self): pass
class Biometrics(QObject):
    @pyqtProperty(bool, constant=True)
    def isAvailable(self): return False
    @pyqtProperty(bool, constant=True)
    def isEnabled(self): return False

config = SimpleConfig({'electrum_path': args['tmp']})
config.BTC_AMOUNTS_DECIMAL_POINT = 0
config.FEE_POLICY = 'feerate:5000'
qeconfig = QEConfig(config)
from tests import restore_wallet_from_text__for_unittest
from tests.explain_next_helpers import receive, mine, bolt11
from electrum.transaction import Transaction
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum import util, keystore, bitcoin
from electrum.wallet import Wallet
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType
from electrum.lnurl import LNURL6Data
from electrum.lnutil import NoPathFound, Direction
from electrum.invoices import PR_PAID
from electrum.interface import TxBroadcastServerReturnedError
loop, stop_loop, loop_thread = util.create_and_start_event_loop()
kind = args.get('wallet', 'alone')
restore = lambda text: restore_wallet_from_text__for_unittest(text, path=None, config=config)['wallet']
if kind == 'alone':
    wallet = restore(args['seed'])
elif kind == 'legacy':   # p2pkh: the txid is known only when the transaction is signed
    wallet = restore('cycle rocket west magnet parrot shuffle foot correct salt library feed song')
elif kind == 'watch':
    wallet = restore(restore(args['seed']).get_master_public_key())
else:
    from tests.test_wallet_vertical import WalletIntegrityHelper
    k1 = keystore.from_seed(args['seed'], passphrase='', for_multisig=True)
    k2 = keystore.from_seed(args['seed'], passphrase='second', for_multisig=True)
    k2 = keystore.from_master_key(k2.get_master_public_key())
    wallet = WalletIntegrityHelper.create_multisig_wallet([k1, k2], '2of2', gap_limit=2, gap_limit_for_change=1, config=config)
wallet.db.put('stored_height', 1010)
for i in range(2):
    receive(wallet, 300_000, wallet.get_receiving_addresses()[i])
sent, broadcast, untold = [], [], []
answers = list(args.get('broadcast', []))
lost, asked = threading.Event(), []
class Net:
    proxy = None
    def is_connected(self): return True
    def blockchain(self): return types.SimpleNamespace(is_tip_stale=lambda: True, height=lambda: 1010)
    def get_server_height(self): return 1010
    def has_fee_mempool(self): return False
    def __getattr__(self, n): return None   # relay_fee, fee_estimates...: not known yet
    async def get_history_for_scripthash(self, sh):   # no answer until the step «denied»; then the transaction is not there
        while not lost.is_set(): await asyncio.sleep(0.02)
        asked.append(sh)
        return []
    async def broadcast_transaction(self, tx, **kw):
        broadcast.append([[o.address, o.value] for o in tx.outputs() if not wallet.is_mine(o.address)] + [tx.txid()])
        a = answers.pop(0) if answers else 'ok'
        if a == 'mined':   # in a block before the server answers
            t = Transaction(tx.serialize())
            wallet.adb.receive_tx_callback(t, tx_height=0)
            wallet.db.put('stored_height', 1011)
            mine(wallet, t.txid(), 1011)
            await asyncio.sleep(2)
            return
        if a.startswith('hold'):
            await asyncio.sleep(8 if a.startswith('holdlong') else 3)
        if a.endswith('no'):
            raise TxBroadcastServerReturnedError('refused by the cell')
        if a != 'untold':   # else the server took it and has not told the wallet yet
            wallet.adb.receive_tx_callback(Transaction(tx.serialize()), tx_height=TX_HEIGHT_UNCONFIRMED)
        else:
            untold.append(Transaction(tx.serialize()))
wallet.network = Net()
if args.get('asks'):   # the wallet asks about what a server accepted (every 0.05 s instead of two minutes)
    wallet.taskgroup, wallet.ACCEPTED_TX_ASK_INTERVAL = util.OldTaskGroup(), 0.05
def synced():   # the methods, not the flag: a sync event queued while the wallet was loaded would write the flag again
    wallet.is_up_to_date = wallet.adb.is_up_to_date = lambda: True
if args.get('synced', True):
    synced()
from electrum.invoices import BaseInvoice
CLOCK = [0]   # every link comes 7 s later than the one before: two on-chain invoices of one URI have two ids
BaseInvoice._get_cur_time = staticmethod(lambda: time.time() + CLOCK[0])
lnworker = wallet.lnworker
if lnworker and args.get('lnmax'):
    class Present(dict):   # the parser's `if lnworker.channels`: channels are there (no figure is read from them)
        def __bool__(self): return True
    from electrum.lnworker import LNWallet
    LNWallet.channels = property(lambda self: Present())
if lnworker:
    async def no_wait(): return None
    async def pay_to_node(**kw):
        sent.append([kw['payment_hash'].hex(), int(kw['amount_to_pay'])])
        if args.get('lnpay') == 'fail':
            raise NoPathFound()
        if args.get('lnpay') == 'hold':
            await asyncio.sleep(3)
        lnworker.set_payment_status(kw['payment_hash'], PR_PAID, direction=Direction.SENT)
        util.trigger_callback('payment_succeeded', wallet, kw['payment_hash'].hex())
    lnworker._wait_for_chain_tip, lnworker.pay_to_node = no_wait, pay_to_node
qw = qeapp.QEWallet(wallet)
keep = [AppController(), Network(), Biometrics(), Daemon(qw), qeapp.QEAmount(is_max=True)]
engine = QQmlApplicationEngine()
ctx = engine.rootContext()
for name, obj in (('Config', qeconfig), ('AppController', keep[0]), ('Network', keep[1]), ('Biometrics', keep[2]),
                  ('Daemon', keep[3]), ('MAX', keep[4]), ('UI_UNIT_NAME', {'FEERATE_SAT_PER_VBYTE': 'sat/vbyte', 'FEERATE_SAT_PER_VB': 'sat/vB', 'FIXED_SAT': 'sat',
                                    'TXSIZE_VBYTES': 'vbytes', 'MEMPOOL_MB': 'MB'}), ('FixedFont', 'PT Mono')):
    ctx.setContextProperty(name, obj)
engine.load(os.path.join(args['m3'], 'main.qml'))
if not engine.rootObjects():
    print('JSON ' + json.dumps({'error': said[-8:]}), flush=True)
    os._exit(0)
w = engine.rootObjects()[0]
def settle(s=0.6):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.003)
def click(name):
    p = json.loads(w.at(name))
    if p is None or not p[2]:
        return 'NO BUTTON' if p is None else 'DISABLED'
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(p[0]), round(p[1])))
    settle()
def typed(name, text):
    r = click(name)
    for ch in text:
        QTest.keyClick(w, Qt.Key(Qt.Key.Key_0.value + int(ch)))
    settle(0.3)
    return r
ADDR = {n: bitcoin.script_to_address(bytes.fromhex('0014' + b * 20)) for n, b in (('A', '22'), ('B', '33'))}
b11 = {'A': bolt11(amount_msat=50_000_000), 'B': bolt11(amount_msat=70_000_000),
       'Afb': bolt11(amount_msat=50_000_000, fallback=ADDR['A']), 'Bfb': bolt11(amount_msat=70_000_000, fallback=ADDR['B']),
       'A0': bolt11(amount_msat=None), 'A0fb': bolt11(amount_msat=None, fallback=ADDR['A'])}
LINKS = {'bad': 'bitcoin:nonsense', 'A': 'bitcoin:%s?amount=0.0005&message=coffee&label=beans' % ADDR['A'],
         'A0': 'bitcoin:%s?message=coffee' % ADDR['A'],
         'A40': 'bitcoin:%s?amount=0.0004&message=tea' % ADDR['A'], 'A60': 'bitcoin:%s?amount=0.0006&message=tea' % ADDR['A'],
         'B30': 'bitcoin:%s?amount=0.0003&message=book&label=shelf' % ADDR['B'],
         'Abig': 'bitcoin:%s?amount=0.009&message=coffee' % ADDR['A'], 'B0': 'bitcoin:%s' % ADDR['B'],
         'B': 'bitcoin:%s?amount=0.0007&message=book&label=shelf' % ADDR['B']}
LINKS['mainnet'] = 'bitcoin:' + bitcoin.script_to_address(bytes.fromhex('0014' + '33' * 20), net=constants.BitcoinMainnet)
# the time in the link: two taps of it make two invoices with ONE id
LINKS['At'] = LINKS['A'] + '&time=%d&exp=86400' % int(time.time())
LINKS.update({'ln' + n: 'lightning:' + t for n, t in b11.items()})
def names(h):
    for n, t in b11.items():
        if PaymentIdentifier(wallet, t).bolt11.rhash == h: return 'ln' + n
    return h
def money():
    inv = []
    for i in wallet.get_invoices():
        a = i.get_address()
        inv.append([names(i.rhash) if i.is_lightning() else {v: k for k, v in ADDR.items()}.get(a, a),
                    i.amount_msat if i.amount_msat in ('!', None) else i.amount_msat // 1000, i.message])
    return {'stored': inv, 'sentLn': [[names(h), a] for h, a in sent],
            'broadcast': [[[{v: k for k, v in ADDR.items()}.get(o[0]), o[1]] for o in b[:-1]]
                          + [wallet.get_label_for_txid(b[-1])] for b in broadcast]}
def look():
    r = json.loads(w.look())
    r['money'] = money()
    r['halves'] = sum(1 for a in ALIVE if a() is not None)
    r['shells'] = json.loads(w.shells())
    r['typing'] = json.loads(w.typing())
    r['made'] = [len(ALIVE), json.loads(w.made())]
    r['pay'] = json.loads(w.payState())
    r['controls'] = json.loads(w.controls())
    # the ids of the on-chain invoices the pages hold (the wallet's id: outputs and the time the link was read)
    r['ids'] = [a()._effectiveInvoice.get_id() for a in ALIVE if a() is not None and a()._effectiveInvoice is not None]
    r['live'] = sum(1 for a in ALIVE if a() is not None and not sip.isdeleted(a()))
    s = json.dumps(r)
    for n, a in ADDR.items(): s = s.replace(a, 'ADDR_' + n)
    return json.loads(s)
w.open(); settle()
out = []
try:
  for step in args['steps']:
      print('step', step, file=sys.stderr, flush=True)
      op, arg = step[0], step[1] if len(step) > 1 else None
      if op == 'now':   # a click, and the next step before the window has opened
          p = json.loads(w.at(arg)); QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(p[0]), round(p[1]))); settle(0.03); r = json.loads(w.opening())
          CLOCK[0] += 7; w.link(LINKS[step[2]]); settle(1.2)
      elif op == 'many':   # arg links in a row, A and B in turn, each page settled
          for i in range(arg):
              CLOCK[0] += 7
              w.link(LINKS['AB'[i % 2]]); settle(0.32)
          r = None
      elif op == 'row':   # the first row of the list on top
          p = json.loads(w.firstRow()); QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(p[0]), round(p[1]))); settle(0.8); r = None
      elif op == 'moment':   # what late events find while the page goes: a held estimate or a Lightning page's events
          gate, seen = threading.Event(), []
          real_make = wallet.make_unsigned_transaction
          own = [a() for a in ALIVE if a() is not None and a()._effectiveInvoice is not None][-1]
          key, ref = own.key, weakref.ref(own)
          if arg == 'max':
              def held(**kw):
                  gate.wait(20)
                  return real_make(**kw)
              wallet.make_unsigned_transaction = held
              click('Max')
          def fire(when):
              o = ref()
              seen.append([when, o is not None, o is not None and not sip.isdeleted(o)])
              for ev, a in (('invoice_status', (wallet, key or 'x', 0)), ('payment_failed', (wallet, key or 'x', 'late')), ('channel', (wallet, None))):
                  util.trigger_callback(ev, *a)
              if o is not None and not sip.isdeleted(o): o.updateStatusString()
          class Bell(QObject):
              @pyqtSlot()
              def ring(self): fire('in the moment')
          bell = Bell(); LAST['bell'] = bell
          ctx.setContextProperty('Bell', bell)
          w.bellOnTop()
          del own
          n = len(errors)
          w.back(); settle(0.8)
          fire('after')
          gate.set(); settle(1.0)
          wallet.make_unsigned_transaction = real_make
          gc.collect(); settle(0.3); gc.collect()
          r = [seen, len(errors) - n]
      elif op == 'gc': gc.collect(); settle(0.3); gc.collect(); r = None
      elif op == 'link':
          if arg == 'lnaddr':
              pi = PaymentIdentifier(wallet, 'pay@coffee.example')
              pi._type = PaymentIdentifierType.LNADDR
              pi.lnurl = 'https://coffee.example/.well-known/lnurlp/pay'
              pi.lnurl_data = LNURL6Data(callback_url='https://pay.coffee.example/cb', max_sendable_sat=100000, min_sendable_sat=1,
                                         metadata_plaintext='book', comment_allowed=0)
              pi.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
              LAST['resolver'].invoiceResolved.emit(pi)
          elif arg == 'offer':
              from electrum.bolt12 import BOLT12Offer
              from electrum_ecc import ECPrivkey
              w.link(BOLT12Offer(offer_issuer_id=ECPrivkey(bytes([5]) * 32).get_public_key_bytes(), offer_amount=70_000_000,
                               offer_chains=[constants.net.rev_genesis_bytes()],
                                 offer_description='book').encode(as_bech32=True))
          else:
              CLOCK[0] += 7
              w.link(LINKS[arg])
          settle(0.9); r = None
      elif op == 'click': r = click(arg)
      elif op == 'type': r = typed(arg, step[2])
      elif op == 'retype':   # the field's text selected and typed over
          click(arg)
          QTest.keyClick(w, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
          for ch in step[2]: QTest.keyClick(w, Qt.Key(Qt.Key.Key_0.value + int(ch)))
          settle(0.3); r = None
      elif op == 'close': w.closeTop(); settle(); r = None
      elif op == 'back': w.back(); settle(); r = None
      elif op == 'about': w.about(); settle(0.8); r = None
      elif op == 'mined':   # every transaction sent so far is in a block now
          wallet.db.put('stored_height', 1012)
          for b in broadcast: mine(wallet, b[-1], 1012)
          util.trigger_callback('wallet_updated', wallet); settle(0.5)
          r = [wallet.get_invoice_status(i) for i in wallet.get_invoices()]
      elif op == 'told':   # the server tells of the first transaction it was silent about
          wallet.adb.receive_tx_callback(untold[0], tx_height=TX_HEIGHT_UNCONFIRMED); settle(0.5); r = None
      elif op == 'denied':   # ... or, asked, does not have it; the number of the questions
          lost.set()
          t0 = time.monotonic()
          while wallet._txs_accepted and time.monotonic() - t0 < 10: settle(0.05)
          settle(0.5); r = len(asked)
      elif op == 'replaced':   # ... or of another one, to B, with the same coin: the first will not come
          from electrum.transaction import PartialTxOutput
          from electrum.fee_policy import FixedFeePolicy
          other = wallet.make_unsigned_transaction(
              coins=[c for c in wallet.get_utxos() if c.prevout == untold[0].inputs()[0].prevout], fee_policy=FixedFeePolicy(5000),
              outputs=[PartialTxOutput.from_address_and_value(ADDR['B'], 10_000)])
          wallet.sign_transaction(other, None)
          wallet.adb.receive_tx_callback(Transaction(other.serialize()), tx_height=TX_HEIGHT_UNCONFIRMED); settle(0.5); r = None
      elif op == 'back at once': w.back(); settle(0.05); r = None   # looked at while the page still comes in
      elif op == 'compose':   # letters the keyboard has not committed yet
          from PyQt6.QtGui import QInputMethodEvent
          app.sendEvent(app.focusObject(), QInputMethodEvent(arg, [])); settle(0.2); r = None
      elif op == 'lose amount': w.loseAmount(); settle(0.3); r = None
      elif op == 'busy': w.openWhileBusy(wallet.get_invoices()[0].get_id()); settle(0.9); r = None
      elif op == 'deferred':   # what QML's destroy() has asked for is done
          from PyQt6.QtCore import QCoreApplication, QEvent
          QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value); settle(0.2); r = None
      elif op == 'quote': keep[3].fx.quotesUpdated.emit(); settle(0.3); r = None   # a fiat quote comes
      elif op == 'now back':   # a click, and the back button before the window has opened
          p = json.loads(w.at(arg)); QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(p[0]), round(p[1]))); settle(0.03); r = json.loads(w.opening())
          w.close(); settle(1.2)
      elif op == 'synced': synced(); util.trigger_callback('wallet_updated', wallet); settle(0.5); r = None
      elif op == 'new root': w.newRoot(); settle(0.8); r = None
      elif op == 'unfold': w.unfold(arg); settle(0.3); r = None
      elif op == 'settle': settle(arg); r = None
      out.append([step, r, look()])
except Exception:
  errors.append('STEP ' + traceback.format_exc()[-2500:])
print('JSON ' + json.dumps({'out': out, 'said': [s for s in said if 'QFont' not in s][-60:], 'errors': errors}), flush=True)
os._exit(0)
'''


def _play(story):
    tmp = tempfile.mkdtemp(prefix='second-link-')
    try:
        m3 = os.path.join(tmp, 'electrum', 'gui', 'qml', 'components_m3')
        shutil.copytree(M3, m3)
        for d in ('icons', 'fonts'):
            shutil.copytree(os.path.join(GUI, d), os.path.join(tmp, 'electrum', 'gui', d))
        for tab in ('HomeTab', 'ChannelsTab', 'HistoryTab', 'SettingsTab'):
            with open(os.path.join(m3, tab + '.qml'), 'w', encoding='utf-8') as f:
                f.write(_STUB_TAB)
        with open(os.path.join(m3, 'main.qml'), 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        if story.get('broken'):   # the invoice page cannot be loaded
            with open(os.path.join(m3, 'InvoicePage.qml'), 'w', encoding='utf-8') as f:
                f.write('import QtQuick\nItem { nonsense }\n')
        data = os.path.join(tmp, 'data')
        os.mkdir(data)
        args = dict(story, m3=m3, tmp=data, seed=SEED)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        p = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, json.dumps(args)], capture_output=True, text=True,
                           env=env, timeout=240, cwd=ROOT)
        lines = [x for x in p.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'story failed (exit {p.returncode}): {p.stdout[-1500:]} {p.stderr[-3500:]}')
        out = json.loads(lines[-1][5:])
        if 'error' in out:
            raise AssertionError('the scene did not load: %r' % out['error'])
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


_PAGE = {'M3WalletMainView': 'Home', 'InvoicePage': 'Invoice', 'InvoicesPage': 'List', 'OfferPayPage': 'Offer',
         'LnurlPayPage': 'Lnurl'}
_STATUS = ('Payment', 'Paid!', 'This invoice', 'Enter the', 'Insufficient', 'Unpaid')


def _window(d):
    t = d['texts']
    if 'to' not in d:
        return d['title'] + (': ' + ' '.join(x for x in t if x not in ('Ok', d['title'])) if d['title'] in ('Error', 'Message')
                             or 'Cannot save' in ' '.join(t) else '')
    typed = [x for x in t if x.startswith('[')]
    label = typed[0] if typed else t[t.index('Label') + 1] if t[t.index('Label') + 1] != 'Fee' else '-'
    button = [x for x in t if x in ('Pay...', 'Finalize...', 'Close')][-1]
    return ' '.join([d['to'].replace('ADDR_', '') or '-'] + t[1:5] + [label]
                    + (['sent'] if 'Transaction sent' in t else []) + [button])


def _screen(k):
    if k['pages'][-1][0] != 'InvoicePage':
        return '-'
    t = k['top']
    if not t:
        return 'nothing'
    amount = t[1] if t[1].startswith('[') else '[]' if t[1] == 'Amount' else ' '.join(t[1:3])
    who = [x[5:] for x in t if x.startswith('ADDR_')]
    return ' | '.join([who[0] if who else '-', amount, ''.join(x for x in t if x in ('coffee', 'book', 'tea')) or '-',
                       ''.join(x for x in t if x.startswith(_STATUS)) or '-', k['pay'] or '-'])


def state(k):
    m = k['money']
    return ([_window(d) for d in k['dialogs']],
            ' > '.join(_PAGE.get(p[0], p[0]) + ('*' if p[1] else '') for p in k['pages']),
            _screen(k),
            [tuple(i) for i in m['stored']],
            [(b[0][0], b[0][1], b[-1]) for b in m['broadcast']] + [tuple(p) for p in m['sentLn']])


class Stories(unittest.TestCase):
    """STORIES: name -> the story (its steps and what its stand-ins do), all played before the cells of the class"""
    STORIES = {}

    @classmethod
    def setUpClass(cls):
        with ThreadPoolExecutor(6) as ex:
            cls.out = dict(zip(cls.STORIES, ex.map(_play, cls.STORIES.values())))
        for name, r in cls.out.items():
            for step, answer, k in r['out']:
                print('SECOND-LINK', json.dumps([name, step, answer, state(k)], ensure_ascii=False))

    def after(self, name, n):
        """the state after step `n` of the story (counted from 0; -1: the last); a click that found no button, or a
        disabled one, fails here"""
        r = self.out[name]
        self.assertEqual([], r['errors'], name)
        self.assertEqual(len(self.STORIES[name]['steps']), len(r['out']), name)
        last = n if n >= 0 else len(r['out']) + n
        for step, answer, _k in r['out'][:last + 1]:
            if step[0] in ('click', 'type'):
                self.assertIsNone(answer, (name, step))
        return state(r['out'][n][2])

    def answer(self, name, n):
        return self.out[name]['out'][n][1]


# --- the pieces of the stories ---
def onchain(*steps, first='A', **kw):
    """the payment window of an on-chain invoice open (steps 0, 1), then the steps"""
    return dict(kw, steps=[['link', first], ['click', 'Pay...'], *steps])


LN = dict(lnmax=1_000_000)
SEND = (['click', 'Pay...'], ['click', 'Yes'], ['settle', 0.6])        # in the payment window: sent
SAVE = (['click', 'Finalize...'], ['click', 'Yes'], ['settle', 0.5])   # a co-signer: signed, saved, the export opens
BROADCASTING = 'Payment in progress... (broadcasting)'
WAITING = 'Payment in progress... (waiting for confirmation)'

WIN_A = 'A 50 000 sat 5.00 EUR [beans] Pay...'
SENT_A = 'A 50 000 sat 5.00 EUR [beans] sent Close'
PAGE_A = 'A | 50 000 sat | coffee | Unpaid | Pay... ON'
PAGE_B = 'B | 70 000 sat | book | Unpaid | Pay... ON'
STORED_A = ('A', 50_000, 'coffee')
STORED_B = ('B', 70_000, 'book')
STORED_LN_A = ('lnA', 50_000, 'explain-next')
PAID_A = ('A', 50_000, 'beans')
PAID_LN_A = ('lnA', 50_000_000)
SHARE = 'Share Transaction'
NOT_ENOUGH = 'Not enough for this invoice'
INSTEAD = 'Insufficient balance to pay over Lightning. Pay on-chain instead?'
SIGN_AND_SEND = 'Sign and send on-chain transaction?'
PAGE_LN_B = '- | 70 000 sat | - | - | Pay... ON'
A_UNDER_B = 'Home > Invoice* > Invoice'


class TestConfirmPayment(Stories):
    """C1, C2, C3 (acceptance 1, 2): «Confirm Payment» of A is open, a link comes: the window shows, pays and stores A;
    the link's page waits under it whole, and B can be paid from it"""
    STORIES = {
        'B': onchain(['link', 'B'], ['unfold', 'Outputs (2)'], *SEND, ['click', 'Close'], ['click', 'Pay...'], *SEND,
                     ['click', 'Close']),
        'lnB': onchain(['link', 'lnB'], *SEND, ['click', 'Close'], **LN),
        'offer': onchain(['link', 'offer'], *SEND, ['click', 'Close'], ['back'], **LN),
        'lnaddr': onchain(['link', 'lnaddr'], *SEND, ['click', 'Close'], ['back'], **LN),
        'bad': onchain(['link', 'bad'], ['click', 'Ok'], *SEND, ['click', 'Close']),
        'in the question': onchain(['click', 'Pay...'], ['link', 'B'], ['click', 'Yes'], ['settle', 0.5], ['click', 'Close']),
        'sending': onchain(['click', 'Pay...'], ['click', 'Yes'], ['link', 'B'], ['settle', 3], ['click', 'Close'],
                           broadcast=['hold']),
        'refused': onchain(['click', 'Pay...'], ['click', 'Yes'], ['click', 'Ok'], ['link', 'B'], ['click', 'Pay...'],
                           ['settle', 0.5], ['click', 'Close'], broadcast=['no']),
        'typed': dict(steps=[['link', 'A0'], ['type', 'amount', '50000'], ['type', 'invoiceLabelField', '7305'],
                             ['click', 'Pay...'], ['link', 'B'], *SEND, ['click', 'Close']]),
        'max': dict(steps=[['link', 'A0'], ['click', 'Max'], ['settle', 1], ['click', 'Pay...'], ['link', 'B'], *SEND,
                           ['click', 'Close']]),
    }

    def test_c1_the_window_stays_a_and_b_is_paid_after_it(self):
        self.assertEqual(([WIN_A], 'Home > Invoice', PAGE_A, [], []), self.after('B', 1))
        self.assertEqual(([WIN_A], A_UNDER_B, PAGE_B, [], []), self.after('B', 2))
        self.assertEqual(([SENT_A], A_UNDER_B, PAGE_B, [STORED_A], [PAID_A]), self.after('B', 5))
        self.assertEqual(([], A_UNDER_B, PAGE_B, [STORED_A], [PAID_A]), self.after('B', 7))
        self.assertEqual((['B 70 000 sat 7.00 EUR [shelf] sent Close'], 'Home', '-', [STORED_A, STORED_B],
                          [PAID_A, ('B', 70_000, 'shelf')]), self.after('B', 11))
        self.assertEqual(([], 'Home', '-', [STORED_A, STORED_B], [PAID_A, ('B', 70_000, 'shelf')]), self.after('B', 12))

    def test_c1_the_window_draws_the_address_of_a(self):
        drawn = self.out['B']['out'][3][2]['dialogs'][0]['texts']
        self.assertEqual((1, 0), (sum('ADDR_A' in x for x in drawn), sum('ADDR_B' in x for x in drawn)), drawn)

    def test_c1_every_other_kind_of_link(self):
        for link, pages, page in (('lnB', A_UNDER_B, PAGE_LN_B), ('offer', 'Home > Invoice > Offer', '-'),
                                  ('lnaddr', 'Home > Invoice > Lnurl', '-')):
            with self.subTest(link=link):
                self.assertEqual(([WIN_A], pages, page, [], []), self.after(link, 2))
                paid = pages.replace('Invoice >', 'Invoice* >')   # the page that paid leaves when it is reached
                self.assertEqual(([SENT_A], paid, page, [STORED_A], [PAID_A]), self.after(link, 5))
                self.assertEqual(([], paid, page, [STORED_A], [PAID_A]), self.after(link, 6))

    def test_c1_the_paid_page_leaves_when_reached(self):
        for link in ('offer', 'lnaddr'):
            with self.subTest(link=link):
                self.assertEqual(([], 'Home', '-', [STORED_A], [PAID_A]), self.after(link, 7))

    def test_c1_an_unreadable_link(self):
        self.assertEqual(([WIN_A, 'Error: Unknown invoice'], 'Home > Invoice', PAGE_A, [], []), self.after('bad', 2))
        self.assertEqual(([WIN_A], 'Home > Invoice', PAGE_A, [], []), self.after('bad', 3))
        self.assertEqual(([], 'Home', '-', [STORED_A], [PAID_A]), self.after('bad', 7))

    def test_c2_in_the_question(self):
        self.assertEqual(([WIN_A, SIGN_AND_SEND], A_UNDER_B, PAGE_B, [STORED_A], []), self.after('in the question', 3))
        self.assertEqual(([], A_UNDER_B, PAGE_B, [STORED_A], [PAID_A]), self.after('in the question', -1))

    def test_c2_while_sending(self):
        self.assertEqual(([WIN_A], A_UNDER_B, PAGE_B, [STORED_A], [PAID_A]), self.after('sending', 4))
        self.assertEqual(([SENT_A], A_UNDER_B, PAGE_B, [STORED_A], [PAID_A]), self.after('sending', 5))
        self.assertEqual(([], A_UNDER_B, PAGE_B, [STORED_A], [PAID_A]), self.after('sending', 6))

    def test_c2_after_a_refusal_the_second_press_sends_a_and_stores_nothing_else(self):
        self.assertEqual(([WIN_A], A_UNDER_B, PAGE_B, [STORED_A], [PAID_A]), self.after('refused', 5))
        self.assertEqual(([SENT_A], A_UNDER_B, PAGE_B, [STORED_A], [PAID_A, PAID_A]), self.after('refused', 7))
        self.assertEqual(([], A_UNDER_B, PAGE_B, [STORED_A], [PAID_A, PAID_A]), self.after('refused', 8))

    def test_c3_an_amount_and_a_label_typed_on_the_page_of_a(self):
        self.assertEqual((['A 50 000 sat 5.00 EUR [7305] Pay...'], A_UNDER_B, PAGE_B, [], []), self.after('typed', 4))
        self.assertEqual(([], A_UNDER_B, PAGE_B, [STORED_A], [('A', 50_000, '7305')]), self.after('typed', -1))

    def test_c3_max_keeps_the_text_of_a(self):
        # 600 000 sat of coins, one output and no change: 178 vbytes at 5 sat/vB = 890 sat of fee
        self.assertEqual((['A 599 110 sat 59.91 EUR coffee Pay...'], A_UNDER_B, PAGE_B, [], []), self.after('max', 4))
        after = self.after('max', -1)
        self.assertEqual(([], A_UNDER_B, [('A', '!', 'coffee')], [('A', 599_110, 'coffee')]),
                         (after[0], after[1], after[3], after[4]))


def cosigner(*steps, **kw):
    return onchain(*steps, wallet='multi', **kw)


def watchonly(*steps, **kw):
    return onchain(*steps, wallet='watch', **kw)


SAVE_WATCH = (['click', 'Finalize...'], ['settle', 0.5])


class TestAWalletThatDoesNotSend(Stories):
    """C4 (acceptance 2, plan v2 D5 + edit E1): a co-signer, a watch-only wallet: A is signed or exported and saved; the
    pages of that transaction leave, the page of another link stays"""
    STORIES = {
        'co-signer': cosigner(['link', 'B'], *SAVE),
        'watch-only': watchonly(['link', 'B'], *SAVE_WATCH),
        'co-signer, alone': cosigner(*SAVE),
        'watch-only, alone': watchonly(*SAVE_WATCH),
        'co-signer, B without an amount': cosigner(['link', 'B0'], *SAVE),
        'watch-only, B without an amount': watchonly(['link', 'B0'], *SAVE_WATCH),
        'co-signer, less to the same address': cosigner(['link', 'A40'], *SAVE),
        'co-signer, amount lowered after No': dict(wallet='multi', steps=[
            ['link', 'A0'], ['type', 'amount', '50000'], ['click', 'Pay...'], ['click', 'Finalize...'], ['click', 'No'],
            ['retype', 'amount', '40000'], ['click', 'Pay...'], *SAVE]),
        'co-signer, instead': cosigner(['link', 'B'], ['click', 'Yes'], *SAVE, first='lnAfb'),
        'watch-only, instead': watchonly(['link', 'B'], ['click', 'Yes'], *SAVE_WATCH, first='lnAfb'),
    }

    def test_c4_the_page_of_b_stays(self):
        for name in ('co-signer', 'watch-only'):
            with self.subTest(name):
                self.assertEqual((['A 50 000 sat 5.00 EUR [beans] Finalize...'], A_UNDER_B, PAGE_B, [], []),
                                 self.after(name, 2))
                self.assertEqual(([SHARE], A_UNDER_B, PAGE_B, [STORED_A], []), self.after(name, -1))

    def test_c4_alone_the_page_leaves_as_before(self):
        for name in ('co-signer, alone', 'watch-only, alone'):
            with self.subTest(name):
                self.assertEqual(([SHARE], 'Home', '-', [STORED_A], []), self.after(name, -1))

    def test_c4_b_without_an_amount_stays(self):
        for name in ('co-signer, B without an amount', 'watch-only, B without an amount'):
            with self.subTest(name):
                self.assertEqual(([SHARE], A_UNDER_B, 'B | [] | - | Enter the amount you want to send | Pay... off',
                                  [STORED_A], []), self.after(name, -1))

    def test_c4_a_link_asking_less_at_the_same_address_stays(self):
        after = self.after('co-signer, less to the same address', -1)
        self.assertEqual(([SHARE], A_UNDER_B, ['A', '40 000 sat', 'tea'], [STORED_A]),
                         (after[0], after[1], after[2].split(' | ')[:3], after[3]))

    def test_c4_the_amount_lowered_after_no_the_page_leaves(self):
        name = 'co-signer, amount lowered after No'
        self.assertEqual(['A 40 000 sat 4.00 EUR coffee Finalize...'], self.after(name, 6)[0])
        after = self.after(name, -1)
        self.assertEqual(([SHARE], 'Home', '-'), after[:3])

    def test_c4_pay_on_chain_instead_the_page_that_paid_leaves_b_stays(self):
        for name in ('co-signer, instead', 'watch-only, instead'):
            with self.subTest(name):
                self.assertEqual((['A 50 000 sat 5.00 EUR explain-next Finalize...'], A_UNDER_B, PAGE_B, [], []),
                                 self.after(name, 3))
                self.assertEqual(([SHARE], A_UNDER_B, PAGE_B, [('lnAfb', 50_000, 'explain-next')], []),
                                 self.after(name, -1))


class TestPayOnChainInstead(Stories):
    """C5 (acceptance 3): «Pay on-chain instead?» of A, a link comes, «Yes»: A's payment — never B's, never an empty one"""
    STORIES = {
        'B': onchain(['link', 'B'], ['click', 'Yes'], *SEND, ['click', 'Close'], first='lnAfb'),
        'lnaddr': onchain(['link', 'lnaddr'], ['click', 'Yes'], *SEND, ['click', 'Close'], first='lnAfb'),
    }

    def test_c5_yes_pays_a(self):
        for link, pages, page in (('B', A_UNDER_B, PAGE_B), ('lnaddr', 'Home > Invoice > Lnurl', '-')):
            with self.subTest(link=link):
                self.assertEqual(([INSTEAD], pages, page, [], []), self.after(link, 2))
                self.assertEqual((['A 50 000 sat 5.00 EUR explain-next Pay...'], pages, page, [], []), self.after(link, 3))
                after = self.after(link, -1)
                paid = pages.replace('Invoice >', 'Invoice* >')
                self.assertEqual(([], paid, page, [('lnAfb', 50_000, 'explain-next')]), after[:4])
                self.assertEqual([('A', 50_000)], [p[:2] for p in after[4]])
                self.assertEqual(['explain-next'], [p[2] for p in after[4]])   # the invoice's description (BR-832)


class TestLightning(Stories):
    """C6 (acceptance 4): «Pay lightning invoice?» of A, a link comes, «Yes»: A is paid, for A's amount; its outcome is
    told, and never on B's page; with no link the page of A shows it itself"""
    STORIES = {'alone': onchain(['click', 'Yes'], ['settle', 0.6], first='lnA', **LN),
               'alone, failed': onchain(['click', 'Yes'], ['click', 'Ok'], first='lnA', lnpay='fail', **LN),
               'typed': dict(LN, steps=[['link', 'lnA0'], ['type', 'amount', '50000'], ['click', 'Pay...'], ['link', 'lnB'],
                                        ['click', 'Yes'], ['settle', 0.6]])}
    for _link in ('B', 'lnB', 'offer', 'lnaddr'):
        STORIES[_link] = onchain(['link', _link], ['click', 'Yes'], ['settle', 0.6], ['back'], first='lnA', **LN)
        STORIES[_link + ', failed'] = onchain(['link', _link], ['click', 'Yes'], ['click', 'Ok'], ['back'], first='lnA',
                                              lnpay='fail', **LN)
    UNDER = (('B', A_UNDER_B, PAGE_B), ('lnB', A_UNDER_B, PAGE_LN_B), ('offer', 'Home > Invoice > Offer', '-'),
             ('lnaddr', 'Home > Invoice > Lnurl', '-'))

    def snackbar(self, name, n):
        return self.out[name]['out'][n][2]['snackbar']

    def test_c6_no_link_the_page_shows_the_outcome(self):
        self.assertEqual(([], 'Home > Invoice', '- | 50 000 sat | - | Paid! | Done ON', [STORED_LN_A], [PAID_LN_A]),
                         self.after('alone', -1))
        self.assertEqual([], self.snackbar('alone', -1))   # BR-656: its own page tells it
        self.assertEqual((['Error: No path found'], 'Home > Invoice',
                          '- | 50 000 sat | - | Payment failed: No path found | Pay... ON'),
                         self.after('alone, failed', 2)[:3])

    def test_c6_paid_under_a_link(self):
        for link, pages, page in self.UNDER:
            with self.subTest(link=link):
                self.assertEqual((['Pay lightning invoice?'], pages, page, [], []), self.after(link, 2))
                self.assertEqual(([], pages, page, [STORED_LN_A], [PAID_LN_A]), self.after(link, 4))
                self.assertEqual(['Payment succeeded'], self.snackbar(link, 4))

    def test_c6_failed_under_a_link(self):
        for link, pages, page in self.UNDER:
            with self.subTest(link=link):
                name = link + ', failed'
                self.assertEqual((['Error: No path found'], pages, page, [STORED_LN_A], [PAID_LN_A]), self.after(name, 3))
                self.assertEqual(([], pages, page, [STORED_LN_A], [PAID_LN_A]), self.after(name, 4))

    def test_c6_back_to_the_page_of_a_under_an_offer(self):
        for link in ('offer', 'lnaddr'):
            with self.subTest(link=link):
                self.assertEqual(('Home > Invoice', '- | 50 000 sat | - | Paid! | Done ON'), self.after(link, -1)[1:3])
                self.assertEqual(('Home > Invoice', '- | 50 000 sat | - | Payment failed: No path found | Pay... ON'),
                                 self.after(link + ', failed', -1)[1:3])

    def test_c6_an_amount_typed_for_a(self):
        self.assertEqual(([], A_UNDER_B, PAGE_LN_B, [('lnA0', 50_000, 'explain-next')], [('lnA0', 50_000_000)]),
                         self.after('typed', -1))


class TestFromTheList(Stories):
    """C7 (acceptance 5): A saved by «Save», opened by a tap on its row of the list, then link B over its payment; and the
    message of a save that is refused (check edit E3)"""
    STORIES = {
        'on-chain': dict(steps=[['link', 'A'], ['click', 'Save'], ['row'], ['click', 'Pay...'], ['link', 'B'], *SEND,
                                ['click', 'Close'], ['back']]),
        'lightning': dict(LN, steps=[['link', 'lnA'], ['click', 'Save'], ['row'], ['click', 'Pay...'], ['link', 'lnB'],
                                     ['click', 'Yes'], ['settle', 0.6], ['back']]),
        'a link over the page': dict(steps=[['link', 'A'], ['click', 'Save'], ['row'], ['link', 'B'], ['back']]),
        'too much to save': dict(steps=[['link', 'A0'], ['type', 'amount', '3000000000000000'], ['click', 'Save']]),
    }
    PAGES = 'Home > List > Invoice > Invoice'

    def test_c7_on_chain(self):
        name = 'on-chain'
        self.assertEqual(([], 'Home > List', '-', [STORED_A], []), self.after(name, 1))
        self.assertEqual((['A 50 000 sat 5.00 EUR coffee Pay...'], self.PAGES, PAGE_B, [STORED_A], []), self.after(name, 4))
        paid = ('A', 50_000, 'coffee')
        self.assertEqual(([], 'Home > List > Invoice* > Invoice', PAGE_B, [STORED_A], [paid]), self.after(name, 8))
        self.assertEqual(([], 'Home > List', '-', [STORED_A], [paid]), self.after(name, 9))

    def test_c7_lightning(self):
        name = 'lightning'
        self.assertEqual((['Pay lightning invoice?'], self.PAGES, PAGE_LN_B, [STORED_LN_A], []), self.after(name, 4))
        self.assertEqual(([], self.PAGES, PAGE_LN_B, [STORED_LN_A], [PAID_LN_A]), self.after(name, 6))
        self.assertEqual(([], 'Home > List > Invoice', '- | 50 000 sat | - | Paid! | Done ON', [STORED_LN_A],
                          [PAID_LN_A]), self.after(name, 7))

    def test_c7_no_window_the_page_from_the_list_is_covered_not_replaced(self):
        name = 'a link over the page'
        self.assertEqual(([], self.PAGES, PAGE_B, [STORED_A], []), self.after(name, 3))
        self.assertEqual(([], 'Home > List > Invoice', PAGE_A, [STORED_A], []), self.after(name, 4))

    def test_c7_a_refused_save_is_told(self):
        after = self.after('too much to save', 2)
        self.assertEqual((['Message: Cannot save invoice: amount is out-of-bounds: 3000000000000000000 msat'],
                          'Home > Invoice', []), (after[0], after[1], after[3]))


class TestNoWindow(Stories):
    """C8 (acceptance 6, plan v2 D8, D9): no payment window: a link takes the place of the invoice page; a link without an
    invoice page leaves it whole"""
    STORIES = {
        'B': dict(steps=[['link', 'A'], ['link', 'B'], ['back']]),
        'bad': dict(steps=[['link', 'A'], ['link', 'bad'], ['click', 'Ok']]),
        'offer': dict(LN, steps=[['link', 'A'], ['link', 'offer'], ['back']]),
        'lnaddr': dict(LN, steps=[['link', 'A'], ['link', 'lnaddr'], ['back']]),
        'typed': dict(steps=[['link', 'A0'], ['type', 'amount', '50000'], ['link', 'A0']]),
        'superseded': onchain(['link', 'B'], ['close'], ['back']),
        'superseded, coming in': onchain(['link', 'B'], ['close'], ['back at once'], ['settle', 0.8]),
        'co-signer, window closed': onchain(['close'], ['link', 'B'], wallet='multi'),
        'co-signer, No': onchain(['click', 'Finalize...'], ['click', 'No'], ['link', 'B'], wallet='multi'),
    }

    def test_c8_the_superseded_page_draws_nothing_as_it_comes_in(self):
        k = self.out['superseded, coming in']['out'][4][2]
        self.assertEqual([['InvoicePage', True]], k['pages'][1:])   # the premise: it is the page on top
        self.assertEqual([], [x for x in k['top'] if 'ADDR' in x or x in ('50 000', 'coffee', 'Unpaid', 'Pay...', 'Save')])
        self.assertEqual(([], 'Home', '-', [], []), self.after('superseded, coming in', 5))

    def test_c8_a_closed_window_holds_the_page_no_longer(self):
        # (the window of a wallet that does not send by itself is closed, not destroyed)
        self.assertEqual(([], 'Home > Invoice', PAGE_B, [], []), self.after('co-signer, window closed', 3))
        self.assertEqual(([], 'Home > Invoice', PAGE_B, [STORED_A], []), self.after('co-signer, No', 4))

    def test_c8_the_page_of_b_takes_the_place(self):
        self.assertEqual(([], 'Home > Invoice', PAGE_B, [], []), self.after('B', 1))
        self.assertEqual(([], 'Home', '-', [], []), self.after('B', 2))

    def test_c8_a_link_without_an_invoice_page_leaves_a_whole(self):
        for link in ('bad', 'offer', 'lnaddr'):
            with self.subTest(link=link):
                self.assertEqual(([], 'Home > Invoice', PAGE_A, [], []), self.after(link, 2))

    def test_c8_an_amount_typed_goes_with_the_replaced_page(self):
        self.assertEqual('A | [50000] | coffee | Unpaid | Pay... ON', self.after('typed', 1)[2])
        self.assertEqual(([], 'Home > Invoice', 'A | [] | coffee | Enter the amount you want to send | Pay... off', [], []),
                         self.after('typed', 2))

    def test_c8_the_superseded_page_leaves_when_reached(self):
        self.assertEqual(([], A_UNDER_B, PAGE_B, [], []), self.after('superseded', 3))
        self.assertEqual(([], 'Home', '-', [], []), self.after('superseded', 4))


class TestWhy(Stories):
    """C9 (plan v2 D10): the sheet «Why?» of A (900 000 sat, more than the coins) goes when A's page is covered; it stays
    when the page stays"""
    STORIES = {link: dict(LN, steps=[['link', 'Abig'], ['click', 'invoiceWhy'], ['link', link]])
               for link in ('B', 'offer', 'lnaddr')}
    STORIES['bad'] = dict(steps=[['link', 'Abig'], ['click', 'invoiceWhy'], ['link', 'bad'], ['click', 'Ok']])

    def test_c9_the_sheet_goes_with_the_cover(self):
        for link, pages in (('B', A_UNDER_B), ('offer', 'Home > Invoice > Offer'), ('lnaddr', 'Home > Invoice > Lnurl')):
            with self.subTest(link=link):
                self.assertEqual(([NOT_ENOUGH], 'Home > Invoice'), self.after(link, 1)[:2])
                self.assertEqual(([], pages), self.after(link, 2)[:2])

    def test_c9_an_unreadable_link_changes_nothing(self):
        self.assertEqual([NOT_ENOUGH, 'Error: Unknown invoice'], self.after('bad', 2)[0])
        self.assertEqual(([NOT_ENOUGH], 'Home > Invoice', 'A | 900 000 sat | coffee | Insufficient balance | Pay... off'),
                         self.after('bad', 3)[:3])


class TestWhileTheWindowOpens(Stories):
    """C10 (plan v2 D6): the link comes between the press of «Pay...» and the end of the window's opening animation, when
    app.activeDialogs does not have the window yet"""
    STORIES = {
        'confirm': dict(steps=[['link', 'A'], ['now', 'Pay...', 'B'], *SEND, ['click', 'Close']]),
        'instead': dict(steps=[['link', 'lnAfb'], ['now', 'Pay...', 'B'], ['click', 'Yes'], *SEND, ['click', 'Close']]),
        'confirm, back': dict(steps=[['link', 'A'], ['now back', 'Pay...']]),
        'instead, back': dict(steps=[['link', 'lnAfb'], ['now back', 'Pay...']]),
        'co-signer, back': dict(wallet='multi', steps=[['link', 'A'], ['now back', 'Pay...']]),
        'new root': onchain(['link', 'B'], ['new root']),
    }

    def test_c10_back_takes_the_window_with_the_page(self):
        for name in ('confirm, back', 'instead, back', 'co-signer, back'):
            with self.subTest(name):
                self.assertEqual([True, 0], self.answer(name, 1))   # the premise
                self.assertEqual(([], 'Home', '-', [], []), self.after(name, 1))

    def test_c10_a_new_root_takes_the_window_with_a_covered_page(self):
        self.assertEqual(([], 'Home', '-', [], []), self.after('new root', 3))

    def test_c10_the_premise(self):
        for name in ('confirm', 'instead'):
            with self.subTest(name):
                self.assertEqual([True, 0], self.answer(name, 1))   # a window's shade is there, no active dialog yet

    def test_c10_the_window_keeps_its_page(self):
        self.assertEqual(([WIN_A], A_UNDER_B, PAGE_B, [], []), self.after('confirm', 1))
        self.assertEqual(([], A_UNDER_B, PAGE_B, [STORED_A], [PAID_A]), self.after('confirm', -1))

    def test_c10_the_question_keeps_its_page(self):
        self.assertEqual(([INSTEAD], A_UNDER_B, PAGE_B, [], []), self.after('instead', 1))
        after = self.after('instead', -1)
        self.assertEqual(([], A_UNDER_B, PAGE_B, [('lnAfb', 50_000, 'explain-next')]), after[:4])
        self.assertEqual([('A', 50_000)], [p[:2] for p in after[4]])



UNDER = (('offer', 'Offer'), ('lnaddr', 'Lnurl'))
STORED_LN_AFB = ('lnAfb', 50_000, 'explain-next')


class TestThePagePaidFromIsReachedAgain(Stories):
    """C13 (fix round 1, items 1, 2): A paid from its window under a page without an invoice, then «back»: the page that
    paid leaves, whatever the wallet knows; one that did not pay stays whole; another page of a Lightning invoice paid
    on-chain follows the wallet"""
    STORIES = {
        'A, lnaddr, A': dict(steps=[['link', 'lnAfb'], ['link', 'lnaddr'], ['link', 'lnAfb'], ['click', 'Pay...'],
                                    ['click', 'Yes'], *SEND, ['click', 'Close'], ['back']]),
        'A, lnaddr, A, syncing': dict(synced=False, steps=[
            ['link', 'lnAfb'], ['link', 'lnaddr'], ['link', 'lnAfb'], ['click', 'Pay...'], ['click', 'Yes'], *SEND,
            ['click', 'Close'], ['back'], ['synced']]),
        'co-signer': cosigner(['link', 'lnaddr'], ['click', 'Yes'], *SAVE, ['close'], ['back'], first='lnAfb'),
        'watch-only': watchonly(['link', 'lnaddr'], ['click', 'Yes'], *SAVE_WATCH, ['close'], ['back'], first='lnAfb'),
    }
    for _link, _page in UNDER:
        STORIES['instead, ' + _link] = onchain(['link', _link], ['click', 'Yes'], *SEND, ['click', 'Close'], ['back'],
                                               first='lnAfb')
        STORIES['untold, ' + _link] = onchain(['link', _link], *SEND, ['click', 'Close'], ['back'], broadcast=['untold'], **LN)
        STORIES['closed, ' + _link] = onchain(['link', _link], ['close'], ['back'], **LN)
        STORIES['No, ' + _link] = onchain(['link', _link], ['click', 'Pay...'], ['click', 'No'], ['close'], ['back'], **LN)
        STORIES['refused, ' + _link] = onchain(['link', _link], ['click', 'Pay...'], ['click', 'Yes'], ['click', 'Ok'],
                                               ['close'], ['back'], broadcast=['no'], **LN)

    def test_c13_a_lightning_invoice_paid_on_chain(self):
        for link, _page in UNDER:
            with self.subTest(link=link):
                after = self.after('instead, ' + link, -1)
                self.assertEqual(([], 'Home', '-', [STORED_LN_AFB]), after[:4])
                self.assertEqual([('A', 50_000)], [p[:2] for p in after[4]])

    def test_c13_a_wallet_that_does_not_send(self):
        for name in ('co-signer', 'watch-only'):
            with self.subTest(name):
                self.assertEqual(([], 'Home', '-', [STORED_LN_AFB], []), self.after(name, -1))

    def test_c13_the_wallet_was_not_told_yet(self):
        for link, _page in UNDER:
            with self.subTest(link=link):
                self.assertEqual(([], 'Home', '-', [STORED_A]), self.after('untold, ' + link, -1)[:4])

    def test_c13_the_first_page_of_a_paid_from_the_second(self):
        # (while the wallet synchronizes nothing tells its balance: the page follows once that has ended)
        for name in ('A, lnaddr, A', 'A, lnaddr, A, syncing'):
            with self.subTest(name):
                after = self.after(name, -1)
                self.assertEqual(([], 'Home > Invoice', f'- | 50 000 sat | - | {WAITING} | Pay... off', [STORED_LN_AFB]),
                                 after[:4])
                self.assertEqual([('A', 50_000)], [p[:2] for p in after[4]])

    def test_c13_a_page_that_did_not_pay_stays_whole(self):
        for link, _page in UNDER:
            for name, stored, sent in (('closed, ', [], []), ('No, ', [STORED_A], []), ('refused, ', [STORED_A], [PAID_A])):
                with self.subTest(name + link):
                    self.assertEqual(([], 'Home > Invoice', PAGE_A, stored, sent), self.after(name + link, -1))


def typed(*steps, first='A0', **kw):
    """an invoice without an amount, 50 000 typed, the window open (steps 0-2), then the steps"""
    return dict(kw, steps=[['link', first], ['type', 'amount', '50000'], ['click', 'Pay...'], *steps])


LABEL = ['type', 'invoiceLabelField', '7305']


class TestTheTypedAmountIsThePagesOwn(Stories):
    """C14 (fix round 1, item 3): an amount typed on A's page while another page's field parses its own — the fiat quote
    makes A's field hold a fresh amount again, which that parse deletes (Config.unitsToSats)"""
    STORIES = {
        'quote, B': typed(['quote'], ['link', 'B'], *SEND, ['click', 'Close']),
        'B, quote': typed(['link', 'B'], ['quote'], *SEND, ['click', 'Close']),
        'co-signer': typed(['quote'], ['link', 'B'], *SAVE, wallet='multi'),
        'instead': typed(['quote'], ['link', 'B'], ['click', 'Yes'], *SEND, ['click', 'Close'], first='lnA0fb'),
        'offer, back': dict(LN, steps=[['link', 'A0'], ['type', 'amount', '50000'], LABEL, ['link', 'offer'], ['back']]),
        'lnaddr, back': dict(LN, steps=[['link', 'A0'], ['type', 'amount', '50000'], LABEL, ['link', 'lnaddr'], ['back']]),
        'from the list, B, back': dict(steps=[['link', 'A0'], ['click', 'Save'], ['row'], ['type', 'amount', '50000'], LABEL,
                                              ['link', 'B'], ['back']]),
        'paid under an offer': typed(['quote'], ['link', 'offer'], *SEND, ['click', 'Close'], ['back'], **LN),
    }
    WHOLE = 'A | [50\u00a0000] | coffee | Unpaid | Pay... ON'

    def test_c14_what_is_stored_and_sent(self):
        for name in ('quote, B', 'B, quote'):
            with self.subTest(name):
                self.assertEqual((['A 50 000 sat 5.00 EUR coffee Pay...'], A_UNDER_B, PAGE_B, [], []), self.after(name, 4))
                self.assertEqual(([], A_UNDER_B, PAGE_B, [STORED_A], [('A', 50_000, 'coffee')]), self.after(name, -1))

    def test_c14_a_co_signer(self):
        self.assertEqual(([SHARE], A_UNDER_B, PAGE_B, [STORED_A], []), self.after('co-signer', -1))

    def test_c14_pay_on_chain_instead(self):
        self.assertEqual((['A 50 000 sat 5.00 EUR explain-next Pay...'], A_UNDER_B, PAGE_B, [], []), self.after('instead', 5))
        after = self.after('instead', -1)
        self.assertEqual(([], A_UNDER_B, PAGE_B, [('lnA0fb', 50_000, 'explain-next')]), after[:4])
        self.assertEqual([('A', 50_000)], [p[:2] for p in after[4]])

    def test_c14_back_to_the_page_the_amount_is_there(self):
        for name in ('offer, back', 'lnaddr, back'):
            with self.subTest(name):
                self.assertEqual(([], 'Home > Invoice', self.WHOLE, [], []), self.after(name, -1))
        self.assertEqual(([], 'Home > List > Invoice', self.WHOLE), self.after('from the list, B, back', -1)[:3])

    def test_c14_paid_it_is_not_offered_again(self):
        self.assertEqual(([], 'Home', '-', [STORED_A], [('A', 50_000, 'coffee')]), self.after('paid under an offer', -1))



def left_typing(first, amount, link, *steps, **kw):
    """an amount typed on the page of X, the cursor still in its field, no window; then the link of Y"""
    return dict(kw, steps=[['link', first], ['type', 'amount', amount], ['link', link], *steps])


class TestTheAmountTypedForXIsNotOfferedForY(Stories):
    """C15 (fix round 1, item 8; seen on the released 1.4.13): no window open, the page of X (no amount) leaves for the page
    of Y with the cursor in its field: Y is asked for, drawn and paid with its own amount, X is stored nowhere"""
    STORIES = {
        'less': left_typing('A0', '7000', 'B30', ['click', 'Pay...'], *SEND, ['click', 'Close']),
        'more': left_typing('A0', '500000', 'B30', ['click', 'Pay...'], *SEND, ['click', 'Close']),
        'X is Lightning': left_typing('lnA0', '7000', 'B30', ['click', 'Pay...'], *SEND, ['click', 'Close'], **LN),
        'Y without an amount': left_typing('A0', '7000', 'B0'),
        # letters the keyboard still composes in X's field when the link comes: 7 typed, 000 not committed
        'composing': dict(steps=[['link', 'A0'], ['type', 'amount', '7'], ['compose', '000'], ['link', 'B30'],
                                 ['click', 'Pay...'], *SEND, ['click', 'Close']]),
        'composing, Y without an amount': dict(steps=[['link', 'A0'], ['type', 'amount', '7'], ['compose', '000'],
                                                      ['link', 'B0']]),
        'garbage': left_typing('A0', '7000', 'bad', ['click', 'Ok'], ['retype', 'amount', '9000'], ['click', 'Pay...'],
                               *SEND, ['click', 'Close']),
        'another network': left_typing('A0', '7000', 'mainnet', ['click', 'Ok'], ['retype', 'amount', '9000'],
                                       ['click', 'Pay...'], *SEND, ['click', 'Close']),
    }

    def test_c15_a_refused_link_leaves_the_typed_amount(self):
        for name in ('garbage', 'another network'):
            with self.subTest(name):
                self.assertEqual(['Error: Unknown invoice'], self.after(name, 2)[0])
                windows, pages, page, stored, sent = self.after(name, 3)
                who, amount, *rest = page.split(' | ')
                self.assertEqual(([], 'Home > Invoice', 'A', '7000', ['coffee', 'Unpaid', 'Pay... ON'], [], []),
                                 (windows, pages, who, ''.join(c for c in amount if c.isdigit()), rest, stored, sent))
                self.assertEqual(['A 9 000 sat 0.90 EUR coffee Pay...'], self.after(name, 5)[0])
                self.assertEqual(([], 'Home', '-', [('A', 9_000, 'coffee')], [('A', 9_000, 'coffee')]), self.after(name, -1))

    def test_c15_an_amount_still_composing(self):
        page = 'B | 30 000 sat | book | Unpaid | Pay... ON'
        self.assertEqual((['B 30 000 sat 3.00 EUR [shelf] Pay...'], 'Home > Invoice', page, [], []),
                         self.after('composing', 4))
        self.assertEqual(([], 'Home', '-', [('B', 30_000, 'book')], [('B', 30_000, 'shelf')]), self.after('composing', -1))
        self.assertEqual(([], 'Home > Invoice', 'B | [] | - | Enter the amount you want to send | Pay... off', [], []),
                         self.after('composing, Y without an amount', 3))

    def test_c15_the_premise(self):
        for name, amount in (('less', '7000'), ('more', '500000'), ('X is Lightning', '7000'),
                             ('Y without an amount', '7000')):
            with self.subTest(name):
                self.assertEqual(f'[{amount}]', self.after(name, 1)[2].split(' | ')[1])
                self.assertIs(True, self.out[name]['out'][1][2]['typing'])

    def test_c15_y_has_its_own_amount(self):
        page = 'B | 30 000 sat | book | Unpaid | Pay... ON'
        for name in ('less', 'more', 'X is Lightning'):
            with self.subTest(name):
                self.assertEqual(([], 'Home > Invoice', page, [], []), self.after(name, 2))
                self.assertEqual((['B 30 000 sat 3.00 EUR [shelf] Pay...'], 'Home > Invoice', page, [], []),
                                 self.after(name, 3))
                self.assertEqual(([], 'Home', '-', [('B', 30_000, 'book')], [('B', 30_000, 'shelf')]), self.after(name, -1))

    def test_c15_y_without_an_amount_asks_for_it(self):
        self.assertEqual(([], 'Home > Invoice', 'B | [] | - | Enter the amount you want to send | Pay... off', [], []),
                         self.after('Y without an amount', 2))



ASK = ['click', 'Pay...']   # in the payment window: the question «Sign and send?»


class TestTheWindowTellsTheOutcome(Stories):
    """C16 (fix round 2, items 1, 2): the payment window goes with its page only while nothing is being sent, whatever is
    known of the txid: a p2pkh wallet has none before signing. No second link in the first four."""
    STORIES = {
        'sent': onchain(*SEND, ['click', 'Close'], wallet='legacy'),
        'slow': onchain(ASK, ['click', 'Yes'], ['settle', 3.2], ['click', 'Close'], wallet='legacy', broadcast=['hold']),
        'refused, sent': onchain(ASK, ['click', 'Yes'], ['click', 'Ok'], ASK, ['settle', 0.6], ['click', 'Close'],
                                 wallet='legacy', broadcast=['no']),
        'closed while sending': onchain(ASK, ['click', 'Yes'], ['close'], ['settle', 3.2], wallet='legacy',
                                        broadcast=['hold']),
        'closed while sending, B': onchain(ASK, ['click', 'Yes'], ['close'], ['link', 'B'], ['settle', 3.2],
                                           wallet='legacy', broadcast=['hold']),
        'segwit, closed while sending, B': onchain(ASK, ['click', 'Yes'], ['close'], ['link', 'B'], ['settle', 3.2],
                                                   broadcast=['hold']),
        'segwit, No, closed, B': onchain(ASK, ['click', 'No'], ['close'], ['link', 'B'], ['back']),
    }
    for _kind, _wallet in (('p2pkh', 'legacy'), ('segwit', 'alone')):
        STORIES[_kind + ', question, new root'] = onchain(ASK, ['new root'], ['click', 'Yes'], ['settle', 0.6], wallet=_wallet)
        STORIES[_kind + ', No, new root'] = onchain(ASK, ['click', 'No'], ['new root'], wallet=_wallet)
        STORIES[_kind + ', refused, new root'] = onchain(ASK, ['click', 'Yes'], ['click', 'Ok'], ['new root'], wallet=_wallet,
                                                         broadcast=['no'])

    def test_c16_the_premise(self):
        self.after('sent', 1)
        self.assertEqual('', self.out['sent']['out'][1][2]['dialogs'][0]['txid'])

    def test_c16_sent(self):
        for name, n in (('sent', 4), ('slow', 4)):
            with self.subTest(name):
                self.assertEqual(([SENT_A], 'Home', '-', [STORED_A], [PAID_A]), self.after(name, n))
                self.assertEqual(([], 'Home', '-', [STORED_A], [PAID_A]), self.after(name, n + 1))

    def test_c16_refused_then_sent(self):
        self.assertEqual(([WIN_A], 'Home > Invoice', PAGE_A, [STORED_A], [PAID_A]), self.after('refused, sent', 4))
        self.assertEqual(([SENT_A], 'Home', '-', [STORED_A], [PAID_A, PAID_A]), self.after('refused, sent', 6))
        self.assertEqual(([], 'Home', '-', [STORED_A], [PAID_A, PAID_A]), self.after('refused, sent', 7))

    def test_c16_closed_while_sending(self):
        self.assertEqual(([], 'Home', '-', [STORED_A], [PAID_A]), self.after('closed while sending', -1))

    def test_c16_a_link_after_the_sending_window_was_closed(self):
        # (the page of the p2pkh wallet, without a txid, is replaced; the other one is covered: A is sent either way)
        for name, pages in (('closed while sending, B', 'Home > Invoice'), ('segwit, closed while sending, B', A_UNDER_B)):
            with self.subTest(name):
                self.assertEqual(([], pages, PAGE_B, [STORED_A], [PAID_A]), self.after(name, -1))

    def test_c16_after_no_and_a_closed_window_a_link(self):
        self.assertEqual(([], A_UNDER_B, PAGE_B, [STORED_A], []), self.after('segwit, No, closed, B', 5))
        self.assertEqual(([], 'Home', '-', [STORED_A], []), self.after('segwit, No, closed, B', 6))

    def test_c16_a_new_root(self):
        for kind in ('p2pkh', 'segwit'):
            with self.subTest(kind):
                self.assertEqual(([SENT_A], 'Home', '-', [STORED_A], [PAID_A]),
                                 self.after(kind + ', question, new root', -1))
                self.assertEqual(([], 'Home', '-', [STORED_A], []), self.after(kind + ', No, new root', -1))
                self.assertEqual(([WIN_A], 'Home', '-', [STORED_A], [PAID_A]), self.after(kind + ', refused, new root', -1))


if __name__ == '__main__':
    unittest.main()
