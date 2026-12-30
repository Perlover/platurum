"""Platurum, track invoice-retry-amount (BR-389, audit A-01; plan v2 + edits E1-E5 of its check): a Lightning invoice
WITHOUT an amount — after the first attempt the amount the page shows, the amount every check reads and the amount the
wallet pays are one amount: the amount that attempt fixed (the core saved it in the invoice), which the page no longer
lets anyone change.

Behaviour (real objects, no network): the REAL InvoicePage in a 360 x 800 window over a REAL QEInvoiceParser and a REAL
QEWallet (a wallet restored from a seed, its real LNWallet), fed real BOLT-11 invoices of a made-up node. Amounts are
typed into the page's own fields (a click for focus, key clicks), or put by a tap on a «Can send» line; «Pay...» is a
real click. The page's `flow` is a stub whose doPay calls invoice.payLightningInvoice() (PaymentFlow's dispatch for a
Lightning invoice without a fallback address); the confirmation is given by QEWallet.authProceed (or refused by
authCancel). The payment runs the REAL LNWallet.pay_invoice; only its network steps are replaced: _wait_for_chain_tip
returns at once, pay_to_node records the amount it is asked to send (msat) and then fails with NoPathFound (no route),
succeeds (the payment marked paid as htlc_fulfilled marks it), or waits until the driver releases it (in flight). A
refusal before the payment starts is produced by LNWallet._check_bolt11_invoice raising (as on an expired or
incompatible invoice) — after QEWallet.pay_lightning_invoice saved the amount, as the core does.
The parser is a recorder subclass: `ln_max` is the Lightning figure canPay compares, `can_send` the invoice's «Can send»
(the line under the field, «Pay on-chain instead?»). The Fx stub can be on with a made-up rate (one sat = 0.0001 EUR).
Python reads of the invoice's amount refresh the object the page binds (QEInvoice.amount fills it in place): the cells
that measure the page before such a refresh (C4, C4f, C6b, C10) read the QML state only until the step that refreshes.
QML messages: every message of level warning or above, from any file, is recorded over the whole run (BR-409); none is
allowed (C4's binding loop on `_amountTaken` went with the page's null guard, BR-822 fix round 1), except the one the
driver makes the QML engine say after the last job, which shows that the record is not blind; C4 reads its own job's messages that
name InvoicePage.qml.
C9's `press` step clicks «Pay...» as it stands and records what was sent and what a slot raised.
C12's `clock` step (BR-425) moves the invoices' clock — BaseInvoice._get_cur_time, the core's own seam «for unit tests»,
read by has_expired and so by the core's expiry status — by the step's seconds and calls QEInvoice.updateStatusString,
the slot the invoice's real expiry timer calls; the clock is put back after every job.
BR-618 (track amount-btc): bitcoins typed into the sat field — C6* (en), TestBitcoinsTypedOnRu (ru: W1, C6r); fix
round 1: W2 (an on-chain page, «Save» clicked for real — its `clickSave` step; main.qml's page loader is a stand-in
that loads nothing, so the page stays) and C11m (an amount with msat written by the app into the sat field); fix round 2:
Z0 («00015» typed into the sat field — a leading zero before a digit is no amount: «Pay...» off, nothing sent; en, ru).
Expected values: sat / msat literals, statuses (PR_UNPAID 0, PR_EXPIRED 1, PR_PAID 3, PR_INFLIGHT 4, PR_FAILED 5) and
texts typed by hand.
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
NB = ' '   # the field's group separator

_DRIVER = r'''
import asyncio, json, os, sys, time, traceback
sys.path.insert(0, sys.argv[1])
args = json.loads(sys.argv[2])
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QPoint, Qt, QTimer, QRegularExpression
from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtTest import QTest
from electrum import constants
constants.BitcoinTestnet.set_as_network()
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetypes import QEAmount

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qml_messages = []   # every message, the whole run: [level, file:line, text] (QtMsgType: warning, critical, fatal kept)
from PyQt6.QtCore import QtMsgType
_LEVELS = {QtMsgType.QtWarningMsg: 'warning', QtMsgType.QtCriticalMsg: 'critical', QtMsgType.QtFatalMsg: 'fatal'}
def _on_message(kind, ctx, text):
    if kind in _LEVELS:
        qml_messages.append([_LEVELS[kind], '%s:%s' % (ctx.file, ctx.line), text])
qInstallMessageHandler(_on_message)
python_errors = []
def _hook(kind, value, tb):   # a slot's exception is recorded (without a hook PyQt aborts); at the top level: out
    text = ''.join(traceback.format_exception(kind, value, tb))
    if tb is not None and tb.tb_frame.f_code.co_name == '<module>':
        print('JSON ' + json.dumps({'error': text[-3000:]}))
        sys.stdout.flush()
        os._exit(3)
    python_errors.append(text[-800:])
sys.excepthook = _hook

class Dummy(QObject):
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')   # before the types whose properties are Amounts
from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser
qmlRegisterType(QEInvoice, 'org.electrum', 1, 0, 'Invoice')

class Fx(QObject):
    enabledUpdated = pyqtSignal()
    quotesUpdated = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._on = False
    def set(self, on):
        self._on = on
        self.enabledUpdated.emit()
        self.quotesUpdated.emit()
    @pyqtProperty(bool, notify=enabledUpdated)
    def enabled(self): return self._on
    @pyqtProperty(bool, notify=quotesUpdated)
    def rateKnown(self): return self._on
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtProperty('QRegularExpression', constant=True)
    def fiatAmountRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True):   # a made-up rate: one sat = 0.0001 EUR
        if not self._on:
            return ''
        sats = v.satsInt if hasattr(v, 'satsInt') else int(v or 0)
        return '%.2f' % (sats / 10000)
    @pyqtSlot(str, result=str)
    @pyqtSlot(str, bool, result=str)
    def satoshiValue(self, fiat, plain=True):
        try:
            return str(round(float(fiat) * 10000))
        except ValueError:
            return ''
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtSlot('QVariant', result=bool)
    def isRecent(self, timestamp): return True

class Daemon(QObject):
    currentWalletChanged = pyqtSignal()
    def __init__(self, wallet):
        super().__init__()
        self._fx, self._w = Fx(), wallet
    @pyqtProperty(QObject, notify=currentWalletChanged)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx

class Network(QObject):
    @pyqtProperty(str, constant=True)
    def gossipMapNotice(self): return ''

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

class RecParser(QEInvoiceParser):
    """the real parser; `ln_max`: the Lightning figure canPay compares (sat); `can_send`: the invoice's «Can send» (sat),
    0 = the wallet's own"""
    def __init__(self):
        super().__init__()
        self.ln_max = 0
        self.can_send = 0
    def get_max_spendable_lightning(self):
        return self.ln_max
    def _one_channel_msat(self):
        return self.can_send * 1000 if self.can_send else None

tmp = args['tmp']
config = SimpleConfig({'electrum_path': tmp})
config.BTC_AMOUNTS_DECIMAL_POINT = 0
if args.get('language'):  # BR-618: the app's language, read by QEConfig at its start (the decimal sign)
    config.LOCALIZATION_LANGUAGE = args['language']
qeconfig = QEConfig(config)

from tests import restore_wallet_from_text__for_unittest
from tests.explain_next_helpers import receive
from electrum.payment_identifier import PaymentIdentifier
from electrum.gui.qml.qewallet import QEWallet
from electrum.lnutil import NoPathFound, Direction
from electrum.invoices import InvoiceError, PR_PAID, BaseInvoice
from electrum import util
real_cur_time = BaseInvoice.__dict__['_get_cur_time']   # the `clock` step's seam, put back after every job
loop, stop_loop, loop_thread = util.create_and_start_event_loop()
wallet = restore_wallet_from_text__for_unittest(args['seed'], path=None, config=config)['wallet']
wallet.db.put('stored_height', 1010)
for i in range(2):   # on-chain coins (C10's Max)
    receive(wallet, 300_000, wallet.get_receiving_addresses()[i])
lnworker = wallet.lnworker
sent = []   # the amounts pay_to_node was asked to send (msat)
refused = []   # the amounts _check_bolt11_invoice refused (msat)
mode = {'pay': 'fail', 'refuse': False, 'auth': 'proceed', 'held': None}
async def no_wait():
    return None
async def pay_to_node(**kw):
    sent.append(int(kw['amount_to_pay']))
    if mode['pay'] == 'ok':   # as htlc_fulfilled: the payment is paid
        lnworker.set_payment_status(kw['payment_hash'], PR_PAID, direction=Direction.SENT)
        util.trigger_callback('payment_succeeded', wallet, kw['payment_hash'].hex())
        return
    if mode['pay'] == 'hold':
        fut = asyncio.get_running_loop().create_future()
        mode['held'] = fut
        await fut
    raise NoPathFound()
check = lnworker._check_bolt11_invoice
def check_bolt11(bolt11, *, amount_msat=None, **kw):
    if mode['refuse']:
        mode['refuse'] = False
        refused.append(amount_msat)
        raise InvoiceError('refused before the payment starts (cell)')
    return check(bolt11, amount_msat=amount_msat, **kw)
lnworker._wait_for_chain_tip = no_wait
lnworker.pay_to_node = pay_to_node
lnworker._check_bolt11_invoice = check_bolt11
qw = QEWallet(wallet)
def on_auth(method, message):
    QTimer.singleShot(0, qw.authCancel if mode['auth'] == 'cancel' else qw.authProceed)
qw.authRequired.connect(on_auth)
daemon = Daemon(qw)
invoice = RecParser()
invoice.wallet = qw
# BR-618 (track amount-btc, plan R5 as changed 16.12): every write of the invoice's entered amount (msat), the whole run
override_writes = []
invoice.amountOverride.valueChanged.connect(lambda: override_writes.append(invoice.amountOverride.msatsInt))

engine = QQmlEngine()
ctx = engine.rootContext()
keep = [AppController(), Network()]
for name, obj in (('Config', qeconfig), ('AppController', keep[0]), ('Daemon', daemon), ('Network', keep[1])):
    ctx.setContextProperty(name, obj)
ctx.setContextProperty('FixedFont', 'monospace')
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

def wait(pred, timeout=20):
    t0 = time.monotonic()
    while not pred() and time.monotonic() - t0 < timeout:
        settle(0.05)

def point(name):
    p = json.loads(w.pointOf(name))
    return QPoint(round(p[0]), round(p[1]))

def click(name):
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point(name))
    settle(0.3)

KEYS = {'.': Qt.Key.Key_Period, ',': Qt.Key.Key_Comma}
def type_into(name, text):
    click(name)
    QTest.keyClick(w, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(w, Qt.Key.Key_Backspace)
    for ch in text:   # (PyQt6's QTest.keyClicks takes a QWidget only; keyClick takes the window)
        QTest.keyClick(w, KEYS[ch] if ch in KEYS else Qt.Key(Qt.Key.Key_0.value + int(ch)))
    settle(0.5)

def qstate():
    """the page's state read from QML only (no Python read of the invoice's amount: that would refresh it)"""
    return json.loads(w.state())

def state():
    s = qstate()
    s.update(amountMsat=None if invoice.amount.isEmpty else invoice.amount.msatsInt,
             overrideMsat=None if invoice.amountOverride.isEmpty else invoice.amountOverride.msatsInt,
             canPay=invoice.canPay, status=invoice.status, above=invoice.aboveLightningCanSend(),
             userinfo=invoice.userinfo)
    return s

def saved_raw():
    """the amount the invoice object holds, read without the getter (msat, '!' for Max, None)"""
    return invoice._effectiveInvoice.amount_msat

out = {}
for job in args['jobs']:
    invoice.ln_max = job.get('lnmax', 1_000_000)
    invoice.can_send = job.get('canSend', 0)
    daemon.fx.set(job.get('fx', False))
    # BR-618 (track amount-btc, plan v2 E4b): the base unit of a job (sat unless it says BTC)
    qeconfig.baseUnit = job.get('unit', 'sat')
    invoice.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, args['texts'][job['text']]))
    w.showPage()
    settle(0.6)
    m0 = len(qml_messages)
    r = {'start': qstate(), 'steps': []}
    for step in job['steps']:
        print('stage', job['name'], step, file=sys.stderr, flush=True)
        kind = step[0]
        if kind in ('type', 'typeFiat'):
            type_into('field' if kind == 'type' else 'fiat', step[1])
            r['steps'].append([kind, step[1], qstate()])
        elif kind == 'tap':
            click(step[1])
            r['steps'].append([kind, step[1], qstate()])
        elif kind == 'max':
            click('max')
            wait(lambda: not invoice.amountOverride.isEmpty and invoice.amountOverride.satsInt > 0, 20)
            settle(0.5)
            r['steps'].append([kind, qstate()])
        elif kind == 'pay':
            mode['pay'], mode['auth'] = step[1], 'proceed'
            if step[1] == 'refuse':
                mode['refuse'] = True
            if step[1] == 'cancel':
                mode['auth'] = 'cancel'
            n_sent, n_ref = len(sent), len(refused)
            click('pay')
            if step[1] == 'refuse':
                wait(lambda: len(refused) > n_ref)
            elif step[1] != 'cancel':
                wait(lambda: len(sent) > n_sent)
            settle(0.8)
            r['steps'].append([kind, step[1], sent[n_sent:], refused[n_ref:], qstate()])
        elif kind == 'release':   # the held payment fails
            loop.call_soon_threadsafe(mode['held'].set_exception, NoPathFound())
            settle(1.0)
            r['steps'].append([kind, qstate()])
        elif kind == 'save':   # what Save / the on-chain fallback's acceptance call, the page in place
            ok = invoice.saveInvoice()
            settle(0.3)
            r['steps'].append([kind, ok, saved_raw(), qstate()])
            w0 = len(override_writes)
        elif kind == 'clickSave':   # BR-618 (fix round 1, review A F1): a real click on «Save» (its press takes the focus)
            click('save')
            r['steps'].append([kind, saved_raw(), qstate()])
            w0 = len(override_writes)
        elif kind == 'balance':   # the wallet's balanceChanged: the page re-checks the invoice (its refresh path)
            qw.balanceChanged.emit()
            settle(0.6)
            # (BR-618: the writes of the entered amount after a save — the field's own ones must not be among them)
            r['steps'].append([kind, qstate(), override_writes[w0:] if 'w0' in dir() else None])
        elif kind == 'feed':   # the shared parser takes another invoice while this page lives
            invoice.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, args['texts'][step[1]]))
            settle(0.6)
            r['steps'].append([kind, qstate()])
        elif kind == 'repaste':   # the same invoice pasted again: a new page
            w.hidePage()
            settle(0.2)
            from PyQt6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
            invoice.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, args['texts'][job['text']]))
            w.showPage()
            settle(0.6)
            r['steps'].append([kind, qstate(), invoice.status])
        elif kind == 'press':   # «Pay...» clicked as it stands (enabled or not); nothing is waited for
            n_sent, n_err = len(sent), len(python_errors)
            click('pay')
            settle(0.8)
            r['steps'].append([kind, sent[n_sent:], python_errors[n_err:], qstate()])
        elif kind == 'clock':   # the invoices' clock moved by step[1] s, then the slot the expiry timer calls
            BaseInvoice._get_cur_time = staticmethod(lambda off=step[1]: time.time() + off)
            invoice.updateStatusString()
            settle(0.6)
            r['steps'].append([kind, step[1], qstate(), invoice.status])
        elif kind == 'state':
            r['steps'].append([kind, state()])
    BaseInvoice._get_cur_time = real_cur_time
    r['messages'] = [m[2] for m in qml_messages[m0:] if 'InvoicePage.qml' in m[2]]
    out[job['name']] = r
    w.hidePage()
    settle(0.2)
    from PyQt6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    settle(0.1)
# the engine's own complaint, by the way its binding loops and TypeErrors take
seen = QQmlComponent(engine)
seen.setData(b'import QtQuick\nQtObject { property var x: nothingIsCalledThis }', QUrl('file:///seen.qml'))
seen_object = seen.create()
out['pythonErrors'] = python_errors
out['qmlMessages'] = qml_messages
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''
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
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn
    font.pixelSize: m3.scaled(15)
    property var stack: ({ currentItem: null })
    // (BR-618 fix round 1: main.qml's page loader, which «Save» calls after a saved invoice — none here, the page stays)
    property var routes: ({})
    function loadPage(route) { return null }
    // PaymentFlow.doPay for a Lightning invoice without a fallback address: the invoice pays itself
    QtObject {
        id: flowStub
        function doPay(page, invoice) { invoice.payLightningInvoice() }
    }
    property Item page: null
    Component {
        id: pageComponent
        InvoicePage { }
    }
    function showPage() {
        page = pageComponent.createObject(app.contentItem, { invoice: TheInvoice, flow: flowStub, width: 360, height: 800 })
    }
    function hidePage() {
        page.destroy()
        page = null
    }
    function find(item, pred) {
        if (!item)
            return null
        if (pred(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = find(kids[i], pred)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return find(item.contentItem, pred)
        return null
    }
    function field() { return find(page, function(it) { return it.btcfield !== undefined && it.fiatfield !== undefined }) }
    function payButton() {
        return find(page, function(it) { return it.variant === 'filled' && (it.text === 'Pay...' || it.text === 'Done') })
    }
    function saveButton() { return find(page, function(it) { return it.variant === 'text' && it.text === 'Save' }) }
    function named(name) { return find(page, function(it) { return it.objectName === name }) }
    function shown(text) { return find(page, function(it) { return it.text === text && it.visible === true }) !== null }
    function maxSwitch() { return find(page, function(it) { return it.text === 'Max' && it.checkable !== undefined }) }
    // BR-446: the expiry row, found by either of its two headlines (null: no such row shown)
    function expiryRow() {
        return find(page, function(it) {
            return (it.headline === 'Expires' || it.headline === 'Expired') && it.visible === true })
    }
    function pointOf(name) {
        var it = name === 'field' ? field().btcfield : name === 'fiat' ? field().fiatfield
            : name === 'pay' ? payButton() : name === 'save' ? saveButton() : name === 'max' ? maxSwitch() : named(name)
        var p = it.mapToItem(null, it.width / 2, it.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    function state() {
        var f = field(), b = payButton(), l = named('amountLimitSend'), lf = named('amountLimitSendFiat'), x = expiryRow()
        return JSON.stringify({ taken: page._amountTaken === true, editmode: page._editmode,
                                fieldText: f.text, fieldEnabled: f.btcfield.enabled,
                                // BR-618: a badge «= N sat» shown (in the field or on the line under it)
                                badge: (named('amountBtcBadge') !== null && named('amountBtcBadge').visible)
                                    || (named('amountBtcBadgeBelow') !== null && named('amountBtcBadgeBelow').parent.visible),
                                fiatText: f.fiatfield.text, fiatEnabled: f.fiatfield.enabled,
                                fiatFocus: f.fiatfield.activeFocus,
                                payEnabled: b.enabled, payText: b.text,
                                limitEnabled: l ? l.enabled : null, limitShown: l ? l.visible : null,
                                statusStyle: page._statusStyle,
                                limitFiatShown: lf ? lf.visible : null, limitFiatEnabled: lf ? lf.enabled : null,
                                enterShown: shown('Enter the amount you want to send'),
                                expiryRow: x ? x.headline : null,
                                takenNote: named('amountTakenNote') && named('amountTakenNote').visible
                                    ? named('amountTakenNote').text : null })
    }
}
'''

LOOP = 'Binding loop detected for property "_amountTaken"'
SEEN = 'ReferenceError: nothingIsCalledThis is not defined'
# BR-425 (track texts-batch-3): the line under the locked field (typed by hand from brief item 2)
NOTE = ('The amount is saved with the invoice, so it cannot be changed here and a new try pays the same amount. To pay '
        'another amount, paste the invoice again.')


def _run(jobs, texts, language=None):
    tmp = tempfile.mkdtemp(prefix='invoice-retry-amount-')
    try:
        a = dict(jobs=jobs, texts=texts, m3=M3, scene=_SCENE, tmp=tmp, seed=SEED, language=language)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        try:
            proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, json.dumps(a)], capture_output=True, text=True,
                                  env=env, timeout=int(os.environ.get('RETRY_TIMEOUT', '600')), cwd=ROOT)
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


def _texts():
    from ..explain_next_helpers import bolt11, outside_address
    from electrum import constants
    saved = constants.net
    constants.BitcoinTestnet.set_as_network()
    try:
        t = {'ln%d' % i: bolt11(amount_msat=None) for i in range(16)}
        t['with70k'] = bolt11(amount_msat=70_000_000)
        t['with70k5'] = bolt11(amount_msat=70_000_500)   # BR-618 (fix round 1, review A F7): an amount with msat
        t['lnZero'] = bolt11(amount_msat=None)   # BR-618 (fix round 2, review B N3): «00015» typed, en
        for name in ('exp1h', 'exp1hFail', 'exp1hFail13', 'exp1h14', 'exp1hFail14',   # C12-C14: made now, expiring
                     'exp1hFailOpen14', 'exp1hPaid14', 'exp1hHold14'):                # one hour later
            t[name] = bolt11(amount_msat=None, expiry=3600)
        t['addr'] = outside_address()
        t['addrMax'] = outside_address()
    finally:
        constants.net = saved
    return t


JOBS = [
    # C1: typed smaller, then larger (the audit's scenario)
    dict(name='c1smaller', text='ln0', canSend=50_000,
         steps=[['type', '100000'], ['pay', 'fail'], ['type', '20000'], ['state'], ['pay', 'fail'], ['state']]),
    dict(name='c1larger', text='ln1', steps=[['type', '10000'], ['pay', 'fail'], ['type', '50000'], ['pay', 'fail']]),
    # C1b: a successful attempt
    dict(name='c1b', text='ln2', steps=[['type', '40000'], ['pay', 'ok'], ['type', '5000']]),
    # C2: «Can send» 20 000 tapped after the failure, the sats line and the fiat line (fx on, a known rate)
    dict(name='c2', text='ln3', canSend=20_000, fx=True,
         steps=[['type', '100000'], ['pay', 'fail'], ['tap', 'amountLimitSend'], ['tap', 'amountLimitSendFiat'],
                ['pay', 'fail']]),
    # C3: the fiat field after the failure
    dict(name='c3', text='ln4', fx=True, steps=[['type', '100000'], ['pay', 'fail'], ['typeFiat', '5.00']]),
    # C4: refused before the payment starts; NO Python read until the keystroke
    dict(name='c4', text='ln5',
         steps=[['type', '100000'], ['pay', 'refuse'], ['type', '20000'], ['state'], ['pay', 'fail']]),
    # C4f: the same, the keystroke in the fiat field (fx on)
    dict(name='c4f', text='ln6', fx=True,
         steps=[['type', '100000'], ['pay', 'refuse'], ['typeFiat', '2.00'], ['state'], ['pay', 'fail']]),
    # C5: typing while the payment is in flight
    dict(name='c5', text='ln7',
         steps=[['type', '100000'], ['pay', 'hold'], ['type', '5000'], ['release'], ['type', '20000'],
                ['pay', 'fail']]),
    # C6 (BR-618, plan v2 E4): a fraction typed in sat is bitcoins — 0.001 BTC = 100 000 sat
    dict(name='c6', text='ln8', steps=[['type', '0.001'], ['pay', 'fail'], ['state'], ['pay', 'fail']]),
    # C6b: saveInvoice (whole sat) with the page in place, then the wallet's balanceChanged
    dict(name='c6b', text='ln9', steps=[['type', '0.001'], ['save'], ['balance'], ['state']]),
    # C6m / C6bm (BR-618, plan v2 E4b): an amount with msat — typed in the unit BTC (11 digits after the point there)
    dict(name='c6m', text='ln14', unit='BTC', steps=[['type', '0.00100000123'], ['pay', 'fail'], ['state'],
                                                    ['pay', 'fail']]),
    dict(name='c6bm', text='ln15', unit='BTC', steps=[['type', '0.00100000123'], ['save'], ['balance'], ['state']]),
    # C7: the confirmation cancelled
    dict(name='c7', text='ln10', steps=[['type', '100000'], ['pay', 'cancel'], ['type', '20000'], ['pay', 'fail']]),
    # C8: the first attempt
    dict(name='c8', text='ln11', steps=[['type', '30000'], ['pay', 'fail']]),
    # C9: pasted again after a failure
    # (BR-409: «Pay...» pressed with the field still empty, then 20 000 typed)
    dict(name='c9', text='ln12', steps=[['type', '100000'], ['pay', 'fail'], ['repaste'], ['press'], ['type', '20000'],
                                        ['pay', 'fail']]),
    # C10: on-chain pages that saved in place (an amount, Max)
    dict(name='c10', text='addr', steps=[['type', '50000'], ['save'], ['balance'], ['type', '60000'], ['state']]),
    dict(name='c10max', text='addrMax', steps=[['max'], ['save'], ['balance']]),
    # W2 (BR-618, fix round 1, review A F1): an on-chain page in sat, «0.0015» typed (en) — then a real click on «Save»
    dict(name='w2en', text='addr', steps=[['type', '0.0015'], ['state'], ['clickSave'], ['balance'], ['state']]),
    # Z0 (BR-618, fix round 2, review B N3 — the coordinator's decision): «00015» typed (en), then «Pay...» clicked as it
    # stands
    dict(name='z0en', text='lnZero', steps=[['type', '00015'], ['state'], ['press']]),
    # C11: the shared parser takes an invoice WITH an amount while an edit-mode page lives
    dict(name='c11', text='ln13', steps=[['type', '20000'], ['feed', 'with70k'], ['state'], ['pay', 'fail']]),
    # C12 (BR-425): the amount saved, the invoice still unpaid (refused before the payment starts, as C4; the `state`
    # read lets the page notice), then its clock two hours on and back
    dict(name='c12exp', text='exp1h',
         steps=[['type', '100000'], ['pay', 'refuse'], ['state'], ['clock', 7200], ['clock', 0]]),
    # C12 (BR-425): a failed attempt, then the clock two hours on and back
    dict(name='c12failexp', text='exp1hFail',
         steps=[['type', '100000'], ['pay', 'fail'], ['clock', 7200], ['clock', 0]]),
    # C13 (BR-446): a failed attempt, the clock two hours on (the slot the expiry timer calls): «Pay...» clicked as it
    # stands, the state read; then the same invoice pasted again with the clock still on, and an amount typed there
    dict(name='c13', text='exp1hFail13',
         steps=[['type', '100000'], ['pay', 'fail'], ['state'], ['clock', 7200], ['press'], ['state'], ['repaste'],
                ['type', '20000'], ['press'], ['state']]),
    # C14 (BR-450): a failed attempt (the status card before and after the clock passes the expiry), then the same
    # invoice pasted again with the clock still on: the «Can send» line (20 000) tapped where it stands, the state read
    dict(name='c14', text='exp1hFail14', canSend=20_000,
         steps=[['type', '100000'], ['pay', 'fail'], ['clock', 7200], ['repaste'], ['tap', 'amountLimitSend'],
                ['state']]),
    # C14 (BR-450), the Expired reference: an unpaid invoice, the clock past its expiry, pasted again, the same tap
    dict(name='c14exp', text='exp1h14', canSend=20_000,
         steps=[['clock', 7200], ['repaste'], ['tap', 'amountLimitSend'], ['state']]),
    # C14 (BR-450, review F2): a failed attempt, the same invoice pasted again BEFORE its expiry (a new page, editable),
    # the state read; then the clock past the expiry with that page open, the «Can send» line (20 000) tapped where it
    # stands, the state read
    dict(name='c14open', text='exp1hFailOpen14', canSend=20_000,
         steps=[['type', '100000'], ['pay', 'fail'], ['repaste'], ['state'], ['clock', 7200],
                ['tap', 'amountLimitSend'], ['state']]),
    # C14 (BR-450, review F1): a paid invoice, then a payment held in flight — each with the clock past the expiry, the
    # state read (the held payment released at the end)
    dict(name='c14paid', text='exp1hPaid14', steps=[['type', '40000'], ['pay', 'ok'], ['clock', 7200], ['state']]),
    dict(name='c14hold', text='exp1hHold14',
         steps=[['type', '100000'], ['pay', 'hold'], ['clock', 7200], ['state'], ['release']]),
]


class TestRetryAmount(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = _run(JOBS, _texts())
        print('RETRY', json.dumps(cls.out))

    def step(self, job, i):
        return self.out[job]['steps'][i]

    def messages(self, job):
        return self.out[job]['messages']

    def test_no_python_errors(self):
        self.assertEqual([], self.out['pythonErrors'])

    def _loops(self):
        return [m for m in self.out['qmlMessages'] if LOOP in m[2] and 'InvoicePage.qml' in m[2]]

    def test_no_page_messages(self):
        """no QML message of level warning or above, from any file, over the whole run (the scene's load and the gaps
        between jobs included), but the driver's own (below)"""
        self.assertEqual([], [m for m in self.out['qmlMessages'] if not m[2].endswith(SEEN)])

    def test_whole_run_messages_are_seen(self):
        """the record is not blind: the complaint the driver makes the QML engine say after the last job is in it, last;
        C4's binding loop is not"""
        self.assertEqual([], [m[0] for m in self._loops()])
        self.assertEqual([('warning', SEEN)], [(m[0], m[2][-len(SEEN):]) for m in self.out['qmlMessages'][-1:]])

    def test_c1_typed_smaller(self):
        """C1: after the failed 100 000 the field is locked and shows 100 000; the typing changes nothing; every check
        reads 100 000; the retry sends 100 000"""
        self.assertEqual([100_000_000], self.step('c1smaller', 1)[2])
        t = self.step('c1smaller', 2)[2]
        self.assertEqual((True, False, '100' + NB + '000'), (t['taken'], t['fieldEnabled'], t['fieldText']))
        s = self.step('c1smaller', 3)[1]
        self.assertEqual((100_000_000, 100_000_000, True), (s['amountMsat'], s['overrideMsat'], s['canPay']))
        self.assertTrue(s['above'])   # «Can send» 50 000: above it for 100 000 (it would not be for 20 000)
        self.assertEqual([100_000_000], self.step('c1smaller', 4)[2])

    def test_c1_typed_larger(self):
        """C1: 10 000 failed, 50 000 typed: the field keeps 10 000 and the retry sends 10 000"""
        t = self.step('c1larger', 2)[2]
        self.assertEqual((False, '10' + NB + '000'), (t['fieldEnabled'], t['fieldText']))
        self.assertEqual([10_000_000], self.step('c1larger', 3)[2])

    def test_c1b_paid_page(self):
        """C1b: a paid page shows the paid amount, locked"""
        self.assertEqual([40_000_000], self.step('c1b', 1)[2])
        t = self.step('c1b', 2)[2]
        self.assertEqual((True, False, '40' + NB + '000', 'Done'),
                         (t['taken'], t['fieldEnabled'], t['fieldText'], t['payText']))

    def test_c2_can_send_lines(self):
        """C2: after the failure both «Can send» lines are disabled and a tap puts nothing; the retry sends 100 000"""
        after = self.step('c2', 1)[4]
        self.assertEqual((False, True, False), (after['limitEnabled'], after['limitFiatShown'], after['limitFiatEnabled']))
        for i in (2, 3):
            self.assertEqual('100' + NB + '000', self.step('c2', i)[2]['fieldText'])
        self.assertEqual([100_000_000], self.step('c2', 4)[2])

    def test_c3_fiat_field(self):
        """C3: the fiat field is disabled after the failure; typing in it changes nothing"""
        t = self.step('c3', 2)[2]
        self.assertEqual((False, '100' + NB + '000', '10.00'), (t['fiatEnabled'], t['fieldText'], t['fiatText']))

    def test_c4_refused_before_the_payment(self):
        """C4: refused before INFLIGHT (the amount saved): the page has not noticed (QML only); the first keystroke locks
        it, the field shows the saved 100 000, every check reads it, the retry sends it; no binding loop"""
        p = self.step('c4', 1)
        self.assertEqual(([], [100_000_000]), (p[2], p[3]))
        self.assertEqual((False, True), (p[4]['taken'], p[4]['fieldEnabled']))   # the stale precondition
        t = self.step('c4', 2)[2]
        self.assertEqual((True, False, '100' + NB + '000'), (t['taken'], t['fieldEnabled'], t['fieldText']))
        s = self.step('c4', 3)[1]
        self.assertEqual((100_000_000, 100_000_000), (s['amountMsat'], s['overrideMsat']))
        self.assertEqual([100_000_000], self.step('c4', 4)[2])
        self.assertEqual([], self.messages('c4'))

    def test_c4f_refused_then_the_fiat_field(self):
        """C4f: the same, the keystroke in the fiat field: locked, sats field 100 000, fiat field its fiat, unfocused"""
        p = self.step('c4f', 1)
        self.assertEqual((False, True, True), (p[4]['taken'], p[4]['fieldEnabled'], p[4]['fiatEnabled']))
        t = self.step('c4f', 2)[2]
        self.assertEqual((True, False, False, False, '100' + NB + '000', '10.00'),
                         (t['taken'], t['fieldEnabled'], t['fiatEnabled'], t['fiatFocus'], t['fieldText'],
                          t['fiatText']))
        s = self.step('c4f', 3)[1]
        self.assertEqual((100_000_000, 100_000_000), (s['amountMsat'], s['overrideMsat']))
        self.assertEqual([100_000_000], self.step('c4f', 4)[2])

    def test_c5_in_flight(self):
        """C5: in flight the field is locked; after the flight fails the retry sends the first amount"""
        self.assertEqual([100_000_000], self.step('c5', 1)[2])
        t = self.step('c5', 2)[2]
        self.assertEqual((False, '100' + NB + '000'), (t['fieldEnabled'], t['fieldText']))
        self.assertEqual('100' + NB + '000', self.step('c5', 4)[2]['fieldText'])
        self.assertEqual([100_000_000], self.step('c5', 5)[2])

    def test_c6_a_fraction_typed_in_sat_is_bitcoins(self):
        """C6 (BR-618, plan v2 E4): 0.001 typed in sat on a Lightning invoice without an amount = 100 000 sat:
        shown, checked and sent as 100 000 000 msat"""
        self.assertEqual([100_000_000], self.step('c6', 1)[2])
        s = self.step('c6', 2)[1]
        self.assertEqual(('100' + NB + '000', 100_000_000, 100_000_000),
                         (s['fieldText'], s['amountMsat'], s['overrideMsat']))
        self.assertEqual([100_000_000], self.step('c6', 3)[2])

    def test_c6b_save_truncates(self):
        """C6b: saveInvoice of the bitcoins typed in sat (the driver calls it, the field keeps the focus and the typed
        text), then on balanceChanged the field shows the saved 100 000 and every check reads it"""
        sv = self.step('c6b', 1)
        self.assertEqual((True, 100_000_000), (sv[1], sv[2]))
        self.assertEqual((False, True, '0.001'), (sv[3]['taken'], sv[3]['fieldEnabled'], sv[3]['fieldText']))
        b = self.step('c6b', 2)
        self.assertEqual((True, False, '100' + NB + '000', False), (b[1]['taken'], b[1]['fieldEnabled'],
                                                                     b[1]['fieldText'], b[1]['badge']))
        # BR-618 (R5 as changed 16.12): the field, turned off with the amount taken, writes no OTHER amount into the
        # invoice (fix round 1, review A F5: its look, after another parse deleted textAsSats, or a quote may write the
        # same amount again — only another one is counted here)
        self.assertEqual([], [x for x in b[2] if x != 100_000_000])
        s = self.step('c6b', 3)[1]
        self.assertEqual((100_000_000, 100_000_000), (s['amountMsat'], s['overrideMsat']))

    def test_c6m_msat(self):
        """C6m (the msat of C6 before BR-618, typed in BTC): 0.00100000123 BTC = 100 000 123 msat: checked and sent
        to the msat, the attempt again too"""
        self.assertEqual([100_000_123], self.step('c6m', 1)[2])
        s = self.step('c6m', 2)[1]
        self.assertEqual((100_000_123, 100_000_123), (s['amountMsat'], s['overrideMsat']))
        self.assertEqual([100_000_123], self.step('c6m', 3)[2])

    def test_c6bm_save_truncates(self):
        """C6bm: saveInvoice keeps whole sat — 100 000 sat of 100 000 123 msat"""
        sv = self.step('c6bm', 1)
        self.assertEqual((True, 100_000_000), (sv[1], sv[2]))
        s = self.step('c6bm', 3)[1]
        self.assertEqual((100_000_000, 100_000_000), (s['amountMsat'], s['overrideMsat']))

    def test_c7_confirmation_cancelled(self):
        """C7: nothing saved when the confirmation is cancelled: the field stays editable, the next amount is paid"""
        p = self.step('c7', 1)
        self.assertEqual(([], False, True), (p[2], p[4]['taken'], p[4]['fieldEnabled']))
        self.assertEqual('20000', self.step('c7', 2)[2]['fieldText'])
        self.assertEqual([20_000_000], self.step('c7', 3)[2])

    def test_c8_first_attempt(self):
        """C8: the first attempt sends the typed amount"""
        self.assertEqual([30_000_000], self.step('c8', 1)[2])

    def test_c9_first_paste(self):
        """C9 (first paste, status Unpaid): the empty page asks for the amount and «Pay...» is off"""
        st = self.out['c9']['start']
        self.assertEqual((False, '', True, True), (st['payEnabled'], st['fieldText'], st['fieldEnabled'], st['enterShown']))

    def test_c9_pasted_again(self):
        """C9 (BR-409): the invoice pasted again after a failure is a new page in status Failed (PR_FAILED, 5) with an
        empty, editable field: it asks for the amount like a first paste and «Pay...» is off"""
        rp = self.step('c9', 2)
        self.assertEqual((5, False, '', True, False, True),
                         (rp[2], rp[1]['payEnabled'], rp[1]['fieldText'], rp[1]['fieldEnabled'], rp[1]['taken'],
                          rp[1]['enterShown']))

    def test_c9_pasted_again_pressed_empty(self):
        """C9 (BR-409): «Pay...» clicked with the field still empty sends nothing and raises nothing"""
        pr = self.step('c9', 3)
        self.assertEqual(([], [], False), (pr[1], pr[2], pr[3]['payEnabled']))

    def test_c9_pasted_again_typed(self):
        """C9 (BR-409): after 20 000 typed «Pay...» is on"""
        ty = self.step('c9', 4)[2]
        self.assertEqual((True, '20000'), (ty['payEnabled'], ty['fieldText']))

    def test_c9_pasted_again_pays_the_typed_amount(self):
        """C9: the pasted-again page takes another amount and pays it (20 000 sat)"""
        self.assertEqual([20_000_000], self.step('c9', 5)[2])

    def test_c10_onchain_saved_in_place(self):
        """C10: an on-chain page whose invoice was saved in place stays editable (D1 is Lightning only), and the amount
        typed after the save is the one the invoice object holds (BR-392: the saved invoice's key changed, the page still
        hands its amount over)"""
        sv = self.step('c10', 1)
        self.assertEqual((True, 50_000_000), (sv[1], sv[2]))   # the precondition: the amount is saved
        self.assertEqual((False, True), (sv[3]['taken'], sv[3]['fieldEnabled']))
        b = self.step('c10', 2)[1]
        self.assertEqual((False, True, '50000'), (b['taken'], b['fieldEnabled'], b['fieldText']))
        self.assertEqual('60000', self.step('c10', 3)[2]['fieldText'])
        s = self.step('c10', 4)[1]
        self.assertEqual((60_000_000, '60000'), (s['overrideMsat'], s['fieldText']))

    def test_c10_onchain_max_saved_in_place(self):
        """C10 (Max): saved as Max, the page stays as it was (not locked, its text not rewritten)"""
        m = self.step('c10max', 0)[1]
        sv = self.step('c10max', 1)
        self.assertEqual((True, '!'), (sv[1], sv[2]))   # the precondition: saved as Max
        self.assertFalse(sv[3]['taken'])
        b = self.step('c10max', 2)[1]
        self.assertEqual((False, m['fieldText']), (b['taken'], b['fieldText']))

    def test_c11_shared_object_takes_an_invoice_with_an_amount(self):
        """C11: while an edit-mode page lives, the shared parser takes an invoice of 70 000: the page shows 70 000,
        every check reads 70 000, and it pays 70 000"""
        f = self.step('c11', 1)[1]
        self.assertEqual((True, '70' + NB + '000'), (f['taken'], f['fieldText']))
        s = self.step('c11', 2)[1]
        self.assertEqual((70_000_000, 70_000_000), (s['amountMsat'], s['overrideMsat']))
        self.assertEqual([70_000_000], self.step('c11', 3)[2])

    def test_c12_locked_note_fresh_and_after_a_failure(self):
        """C12 (BR-425): a fresh invoice without an amount shows no line under the field; after the failed attempt the
        line says why the amount does not change and how to pay another one, the field stays locked on 100 000 (also
        after a keystroke) and the retry sends 100 000"""
        st = self.out['c1smaller']['start']
        after = self.step('c1smaller', 1)[4]
        typed = self.step('c1smaller', 2)[2]
        self.assertEqual(((None, True), (NOTE, True, False, '100' + NB + '000'), (NOTE, False, '100' + NB + '000'),
                          [100_000_000]),
                         ((st['takenNote'], st['fieldEnabled']),
                          (after['takenNote'], after['taken'], after['fieldEnabled'], after['fieldText']),
                          (typed['takenNote'], typed['fieldEnabled'], typed['fieldText']),
                          self.step('c1smaller', 4)[2]))

    def test_c12_locked_note_only_while_locked_and_payable(self):
        """C12 (BR-425): no line where the field is not locked by the rule or the invoice cannot be paid again — paid
        (C1b, the field locked), in flight (C5, the field locked), the confirmation cancelled (C7, nothing saved), the
        invoice pasted again after a failure (C9, a new page), an on-chain page saved in place (C10); after the flight
        failed (C5) the line is there"""
        paid, flight = self.step('c1b', 2)[2], self.step('c5', 2)[2]
        self.assertEqual(((None, True), (None, False), NOTE, None, None, None),
                         ((paid['takenNote'], paid['taken']), (flight['takenNote'], flight['fieldEnabled']),
                          self.step('c5', 3)[1]['takenNote'], self.step('c7', 1)[4]['takenNote'],
                          self.step('c9', 2)[1]['takenNote'], self.step('c10', 2)[1]['takenNote']))

    def test_c12_locked_note_hidden_once_expired(self):
        """C12 (BR-425): an unpaid invoice whose amount is saved (the field locked), its clock past the expiry: the core
        calls it expired (PR_EXPIRED) — the field stays locked and the line is gone (a new try cannot pay it); the clock
        back before the expiry (PR_UNPAID): the line is there again"""
        ex, back = self.step('c12exp', 3), self.step('c12exp', 4)
        self.assertEqual(((1, True, False, None), (0, True, False, NOTE)),
                         ((ex[3], ex[2]['taken'], ex[2]['fieldEnabled'], ex[2]['takenNote']),
                          (back[3], back[2]['taken'], back[2]['fieldEnabled'], back[2]['takenNote'])))

    def test_c12_locked_note_hidden_once_failed_and_past_expiry(self):
        """C12 (BR-425): after a failed attempt (PR_FAILED, the field locked, the line there) the clock past the expiry:
        the core keeps PR_FAILED (it turns only an unpaid invoice into PR_EXPIRED), yet a Lightning try of it is refused
        as expired, on this page or pasted again — the line is gone, the field stays locked; the clock back: the line"""
        pay, ex, back = self.step('c12failexp', 1), self.step('c12failexp', 2), self.step('c12failexp', 3)
        self.assertEqual(([100_000_000], NOTE, (5, True, False, None), (5, True, False, NOTE)),
                         (pay[2], pay[4]['takenNote'],
                          (ex[3], ex[2]['taken'], ex[2]['fieldEnabled'], ex[2]['takenNote']),
                          (back[3], back[2]['taken'], back[2]['fieldEnabled'], back[2]['takenNote'])))

    # --- BR-446 (track light-batch-4): a failed invoice past its expiry time is shown as expired ---
    EXPIRED_LINE = 'This invoice has expired'   # typed by hand: the core's refusal of such a try, and the Expired line

    def test_c13_failed_before_expiry_as_today(self):
        """C13 (BR-446): after the failed attempt, before the expiry: status Failed (5), «Pay...» on (the amount checks
        pass), the row reads «Expires»"""
        pay, st = self.step('c13', 1), self.step('c13', 2)[1]
        self.assertEqual(([100_000_000], 5, True, True, 'Expires'),
                         (pay[2], st['status'], st['canPay'], st['payEnabled'], st['expiryRow']))

    def test_c13_failed_past_expiry_is_shown_expired(self):
        """C13 (BR-446): the clock past the expiry (the expiry timer's slot): the stored status stays Failed (5), «Pay...»
        is off, the row reads «Expired», the line says the invoice has expired, the field stays locked with the note
        gone (BR-389, BR-425)"""
        ck, st = self.step('c13', 3), self.step('c13', 5)[1]
        self.assertEqual(((5, False, 'Expired', True, False, None), (5, False, self.EXPIRED_LINE, False)),
                         ((ck[3], ck[2]['payEnabled'], ck[2]['expiryRow'], ck[2]['taken'], ck[2]['fieldEnabled'],
                           ck[2]['takenNote']),
                          (st['status'], st['canPay'], st['userinfo'], st['payEnabled'])))

    def test_c13_failed_past_expiry_press_sends_nothing(self):
        """C13 (BR-446): «Pay...» clicked there sends nothing and raises nothing"""
        pr = self.step('c13', 4)
        self.assertEqual(([], [], False), (pr[1], pr[2], pr[3]['payEnabled']))

    def test_c13_failed_past_expiry_pasted_again(self):
        """C13 (BR-446): the same invoice pasted again past its expiry (a new page, status Failed 5): «Pay...» off, the
        row «Expired», the expired line instead of «Enter the amount»; an amount typed where the field stands goes
        nowhere (BR-450, review F3: the page opens without the editor) — the field stays empty and no amount is entered —
        «Pay...» stays off, a click sends nothing"""
        rp, ty, pr, st = self.step('c13', 6), self.step('c13', 7)[2], self.step('c13', 8), self.step('c13', 9)[1]
        self.assertEqual(((5, False, 'Expired', False), (False, 'Expired', ''), ([], []),
                          (False, self.EXPIRED_LINE, None)),
                         ((rp[2], rp[1]['payEnabled'], rp[1]['expiryRow'], rp[1]['enterShown']),
                          (ty['payEnabled'], ty['expiryRow'], ty['fieldText']), (pr[1], pr[2]),
                          (st['canPay'], st['userinfo'], st['overrideMsat'])))

    def test_c13_unpaid_past_expiry_as_today(self):
        """C13 (BR-446): an unpaid invoice past its expiry (C12's, the core's status Expired 1): «Pay...» off, the row
        «Expired»; the clock back (Unpaid 0): the row «Expires»"""
        ex, back = self.step('c12exp', 3), self.step('c12exp', 4)
        self.assertEqual(((1, False, 'Expired'), (0, 'Expires')),
                         ((ex[3], ex[2]['payEnabled'], ex[2]['expiryRow']), (back[3], back[2]['expiryRow'])))

    def test_c13_failed_row_follows_the_clock(self):
        """C13 (BR-446): C12's failed invoice — the row «Expires» after the failure, «Expired» with the clock past the
        expiry, «Expires» with the clock back"""
        pay, ex, back = self.step('c12failexp', 1), self.step('c12failexp', 2), self.step('c12failexp', 3)
        self.assertEqual(('Expires', 'Expired', 'Expires'),
                         (pay[4]['expiryRow'], ex[2]['expiryRow'], back[2]['expiryRow']))


    # --- BR-450 (track light-batch-5): shown as expired by one rule — the status card, the editor, «Can send» ---
    def test_c14_status_card_error_as_expired(self):
        """C14 (BR-450): the status card of a failed invoice — 'warn' after the failure (before its expiry), 'error' with
        the clock past the expiry (as an Expired invoice's: C12's unpaid one past its expiry, status 1)"""
        pay, ck, ex = self.step('c14', 1), self.step('c14', 2), self.step('c12exp', 3)
        self.assertEqual(([100_000_000], 'warn', (5, 'error'), (1, 'error')),
                         (pay[2], pay[4]['statusStyle'], (ck[3], ck[2]['statusStyle']), (ex[3], ex[2]['statusStyle'])))

    def test_c14_pasted_again_not_editable(self):
        """C14 (BR-450): pasted again past its expiry (status Failed 5) the page opens as an Expired one (status 1): no
        editor (not in edit mode, the field disabled), no «Can send» line under it, the status card 'error'; a tap where
        that line would be puts no amount (none entered, the field empty)"""
        expect = (False, False, False, 'error', None, '')
        for job, status in (('c14', 5), ('c14exp', 1)):
            with self.subTest(job=job):
                rp = self.step(job, len(self.out[job]['steps']) - 3)
                st = self.step(job, len(self.out[job]['steps']) - 1)[1]
                self.assertEqual((status,) + expect,
                                 (rp[2], rp[1]['editmode'], rp[1]['fieldEnabled'], rp[1]['limitShown'],
                                  rp[1]['statusStyle'], st['overrideMsat'], st['fieldText']))

    def test_c14_open_page_crosses_expiry_not_editable(self):
        """C14 (BR-450, review F2): a failed invoice pasted again BEFORE its expiry opens editable (status Failed 5: in
        edit mode, the field and the «Can send» line enabled); the expiry passing while that page is open turns it into
        an expired page — the field and the «Can send» line disabled, the status card 'error' — and a tap on that line
        puts no amount (the field empty, none entered)"""
        b, ck, st = self.step('c14open', 3)[1], self.step('c14open', 4), self.step('c14open', 6)[1]
        self.assertEqual(((5, True, True, True), (5, False, False, 'error'), ('', None)),
                         ((b['status'], b['editmode'], b['fieldEnabled'], b['limitEnabled']),
                          (ck[3], ck[2]['fieldEnabled'], ck[2]['limitEnabled'], ck[2]['statusStyle']),
                          (st['fieldText'], st['overrideMsat'])))

    def test_c14_paid_and_in_flight_past_expiry_not_shown_expired(self):
        """C14 (BR-450, review F1): shown as expired is the status Expired or a FAILED invoice past its expiry — never a
        paid invoice nor a payment in flight. Each with the clock past the expiry: the paid one (status Paid 3) keeps its
        card 'done', «Done», no expiry row and the line «Paid!»; the one in flight (In flight 4) keeps its card
        'progress', the row «Expires» and the line «Payment in progress...»"""
        pk, ps = self.step('c14paid', 2), self.step('c14paid', 3)[1]
        hk, hs = self.step('c14hold', 2), self.step('c14hold', 3)[1]
        self.assertEqual(((3, 'done', 'Done', None), 'Paid!', (4, 'progress', 'Expires'), 'Payment in progress...'),
                         ((pk[3], pk[2]['statusStyle'], pk[2]['payText'], pk[2]['expiryRow']), ps['userinfo'],
                          (hk[3], hk[2]['statusStyle'], hk[2]['expiryRow']), hs['userinfo']))

    def test_w2_onchain_typed_in_bitcoins(self):
        """W2 (BR-618, fix round 1, review A F1): an on-chain page in sat, «0.0015» typed (en) — in focus the badge and
        the entered amount 0.0015 BTC = 150 000 000 msat (by hand); a real click on «Save»: saved 150 000 sat, the field
        «150 000» without the badge"""
        _check_w2(self, self.out['w2en']['steps'], '0.0015')

    def test_z0_a_leading_zero_pays_nothing(self):
        _check_z0(self, self.out['z0en']['steps'])


def _check_z0(case, steps):
    """Z0's expectations (BR-618, fix round 2, review B N3 — the coordinator's decision), for en and ru: «00015» typed
    into the sat field of a Lightning invoice without an amount stays in the field and is no amount — no badge, no
    entered amount, «Pay...» off; clicked as it stands it sends nothing (never 15 sat)"""
    typing, st, press = steps
    case.assertEqual(('00015', False, False), (typing[2]['fieldText'], typing[2]['badge'], typing[2]['payEnabled']),
                     typing)
    case.assertEqual(('00015', None, False), (st[1]['fieldText'], st[1]['overrideMsat'], st[1]['canPay']), st)
    case.assertEqual(([], [], False), (press[1], press[2], press[3]['payEnabled']), press)


def _check_w2(case, steps, typed):
    """W2's expectations (by hand: 0.0015 BTC = 150 000 sat = 150 000 000 msat), for en and ru"""
    typing, focused, save, bal, st = steps
    case.assertEqual((typed, True), (typing[2]['fieldText'], typing[2]['badge']), typing)
    case.assertEqual((typed, True, 150_000_000), (focused[1]['fieldText'], focused[1]['badge'],
                                                  focused[1]['overrideMsat']), focused)
    case.assertEqual((150_000_000, '150' + NB + '000', False), (save[1], save[2]['fieldText'], save[2]['badge']), save)
    case.assertEqual(('150' + NB + '000', False, False), (bal[1]['fieldText'], bal[1]['badge'], bal[1]['taken']), bal)
    case.assertEqual(150_000_000, st[1]['overrideMsat'], st)


class TestBitcoinsTypedOnRu(unittest.TestCase):
    """BR-618 (track amount-btc, plan v2 W1, N6): on ru (the decimal comma) «0,0015» typed into the sat field of a
    Lightning invoice without an amount is paid as 0,0015 BTC — 150 000 000 msat by hand — never 15 sat or 1 msat.
    Fix round 1: W2 (review A F1) — the same on an on-chain page, «Save» clicked; C11m (review A F7, the contract of
    BR-389 / BR-310) — an amount with msat written by the APP into the sat field (the shared parser takes an invoice of
    70 000 500 msat while the page waits for an amount) is shown «70 000,5» without a badge, checked and paid to the msat
    (by hand)"""

    @classmethod
    def setUpClass(cls):
        jobs = [dict(name='w1ru', text='ln0', steps=[['type', '0,0015'], ['pay', 'fail'], ['state']]),
                # c6r (R5 as changed 16.12, the coordinator's condition 2): typed, then saved — the amount taken, the
                # field turned off while it still has the focus (no tap on the badge, no Next)
                dict(name='c6r', text='ln1', steps=[['type', '0,0015'], ['save'], ['balance'], ['state']]),
                dict(name='w2ru', text='addr', steps=[['type', '0,0015'], ['state'], ['clickSave'], ['balance'],
                                                      ['state']]),
                dict(name='c11m', text='ln2', steps=[['type', '20000'], ['feed', 'with70k5'], ['state'], ['pay', 'fail']]),
                # Z0 (fix round 2, review B N3): «00015» typed on ru, «Pay...» clicked as it stands
                dict(name='z0ru', text='ln3', steps=[['type', '00015'], ['state'], ['press']])]
        cls.out = _run(jobs, _texts(), language='ru_RU')

    def test_w2_onchain_typed_in_bitcoins(self):
        _check_w2(self, self.out['w2ru']['steps'], '0,0015')

    def test_z0_a_leading_zero_pays_nothing(self):
        _check_z0(self, self.out['z0ru']['steps'])

    def test_c11m_an_msat_amount_of_the_app_in_sat(self):
        steps = self.out['c11m']['steps']
        feed, st, pay = steps[1], steps[2], steps[3]
        self.assertEqual((True, False, '70' + NB + '000,5', False),
                         (feed[1]['taken'], feed[1]['fieldEnabled'], feed[1]['fieldText'], feed[1]['badge']), feed)
        self.assertEqual((70_000_500, 70_000_500), (st[1]['amountMsat'], st[1]['overrideMsat']), st)
        self.assertEqual([70_000_500], pay[2], pay)

    def test_w1_paid_as_bitcoins(self):
        steps = self.out['w1ru']['steps']
        self.assertEqual([150_000_000], steps[1][2])
        s = steps[2][1]
        self.assertEqual(('150' + NB + '000', 150_000_000, 150_000_000),
                         (s['fieldText'], s['amountMsat'], s['overrideMsat']))

    def test_c6r_taken_while_typed_in_bitcoins(self):
        steps = self.out['c6r']['steps']
        save, bal, st = steps[1], steps[2], steps[3]
        self.assertEqual((True, 150_000_000), (save[1], save[2]))   # saved exactly 0,0015 BTC (msat)
        self.assertEqual((True, False, '150' + NB + '000', False),
                         (bal[1]['taken'], bal[1]['fieldEnabled'], bal[1]['fieldText'], bal[1]['badge']))
        # (no OTHER amount written after the save — the same one may be written again: review A F5)
        self.assertEqual([], [x for x in bal[2] if x != 150_000_000])
        self.assertEqual((150_000_000, 150_000_000), (st[1]['amountMsat'], st[1]['overrideMsat']))
        self.assertEqual([], self.out['pythonErrors'])


if __name__ == '__main__':
    unittest.main()
