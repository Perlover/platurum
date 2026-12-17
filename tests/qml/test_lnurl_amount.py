"""Platurum, track lnurl-amount (BR-392, audit A-04): an LNURL-pay window opened OVER an invoice page that waits for an
amount pays the amount of its own window — the service is asked for the amount the window shows, the invoice it returns
for that amount is accepted and goes to payment.

Behaviour (real objects, no network): the REAL InvoicePage in a 360 x 800 window over a REAL QEInvoiceParser and a REAL
QEWallet (a wallet restored from a seed, its real LNWallet) — the kit of tests/qml/test_invoice_retry_amount.py. A
Lightning invoice without an amount (or an on-chain address: jobs o*) is opened as from paste
(fromResolvedPaymentIdentifier, the page created on it); an amount is typed into the page's field (a click for focus, key
clicks). Then an LNURL-pay request (a made-up Lightning
address, its range set by the job) reaches the SAME parser through fromResolvedPaymentIdentifier, as PaymentFlow's
resolver hands it; the scene's onLnurlRetrieved creates the REAL LnurlPayDialog over the page and opens it, as
PaymentFlow.onLnurlRetrieved does (the page stays where it is). The window's amount is left as it is or typed; «Pay...»
is a real click. The service is a stub of Network.async_send_http_on_proxy: it records the amount it is asked for (msat)
and answers with a real BOLT-11 invoice FOR THAT AMOUNT — at once (the answer reaches the Qt thread while the window's
exit runs) or when the driver releases it (after the exit). On validationSuccess the scene opens a second InvoicePage
with payImmediately, as PaymentFlow._openParsedInvoice does; its doPay is PaymentFlow.doPay's Lightning branch (with a
payable fallback address and an amount above the invoice's «Can send»: «Pay on-chain instead?», recorded, not paid; else
payLightningInvoice) and records what it sees first (the entered amount, canPay, aboveLightningCanSend); the REAL
LNWallet.pay_invoice runs with only its network steps replaced: pay_to_node records the amount (msat) and fails with
NoPathFound. The parser records every on_lnurl_invoice call (the amount it checks against, the invoice's amount, the
exception raised: «Unexpected amount» is logged and goes no further in the product) and every lnurlError.
Jobs: the page's focus kept or not, the window's amount left or typed, the answer before or after the window's end
(l*); the Lightning figure canPay compares between the shown and the typed amounts, an amount typed below the shown one
(x*); the service's invoice with a fallback address and its «Can send» between the two (f*); an on-chain page (o*);
the window alone (u1); a page alone on a Lightning, an on-chain and a saved invoice (u2-u4); the saved-invoice object
holding an amount typed on another invoice's page, that page gone (u5); an on-chain page saved in place, then another
amount typed (u6); a SAVED Lightning invoice's page under the window (p*).
Every job: the QML messages that name InvoicePage.qml or LnurlPayDialog.qml are recorded.
What this cell bypasses of D3 (the answer carries the asked amount), measured by its neighbours: the cell's RecParser
overrides `_on_lnurl_finished` undecorated, so the product's `@pyqtSlot(object, object)` wiring of the queued signal is
measured by `test_explain_next_threads.py` E21 (the end reaches the Qt thread and pays); the stub service always answers
the asked amount, so a service answering ANOTHER amount (the check still refuses it) is measured there by E24.
Expected values: sat / msat literals typed by hand.
BR-416 (track max-lnurl-416): the Max switch of a pasted address's page is tapped (a real click on its knob), and its
estimate — the REAL updateMaxAmount and its thread — is held at QEWallet.determine_max (replaced: it waits for the
driver, then answers the job's figure; how the maximum is computed is measured by the BR-129 cells) and ends at a point
the job names: while the window stands, before «Pay...» (m1, m2); while the request waits (m3); after the answer was
paid (m4); before the request arrives (mb, mb2: the note F3, the hidden page's switch staying on). The page alone (mx,
mn, moff, monon, mexc) and two addresses in a row — pasted (mre), or saved and opened on the one saved-invoice object
(msaved), the second one's estimate ending before the first one's and carrying no note while the first one's carries
one — keep the switch's own behaviour; minv: an identifier the parser refuses arrives while the estimate runs (the
parser keeps the old address, no longer showing it). Every estimate's thread is joined before the state is read; the
estimates started per job and every note sent (maxAmountMessage) are recorded. Every change of the parser's entered amount is recorded with the thread it was made on.
BR-626: a request whose minSendable is below 1 sat (0 or 500 msat; the range given in msat and parsed by the REAL
lnurl._parse_lnurl6_response, which floors it to 0 sat), the window alone: its field emptied, «00015» typed (no amount,
BR-618), a lone «.» typed, nothing typed (the window's own «0») or an amount typed, «Pay...» clicked (a click on a
disabled button asks nothing); fixed-amount requests beside, one of them whose both ends floor to 0 sat.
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
qml_messages = []
qInstallMessageHandler(lambda _t, _c, text: qml_messages.append(text))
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
    @pyqtProperty(bool, notify=enabledUpdated)
    def enabled(self): return False
    @pyqtProperty(bool, notify=quotesUpdated)
    def rateKnown(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtProperty('QRegularExpression', constant=True)
    def fiatAmountRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return ''
    @pyqtSlot(str, result=str)
    @pyqtSlot(str, bool, result=str)
    def satoshiValue(self, fiat, plain=True): return ''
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

events = []   # the order of the window's end and the service's answer on the Qt thread
checks = []   # every on_lnurl_invoice: [the amount it checks against (sat), the invoice's (msat), the exception or None]

paid_at = []   # what the paying page's doPay sees (override sat or None, canPay, above, the on-chain amount)

class Rec(QObject):
    @pyqtSlot(str)
    def mark(self, what):
        events.append(what)
    @pyqtSlot(str)
    def doPay(self, what):
        paid_at.append(json.loads(what))

class RecParser(QEInvoiceParser):
    """the real parser; `ln_max`: the Lightning figure canPay compares (sat); `can_send`: the invoice's «Can send»
    (sat) aboveLightningCanSend compares, 0 = the wallet's own; the LNURL end and its check recorded (the end's
    arguments handed on as they come: the base passes the identifier, the fix the identifier and the asked amount)"""
    def __init__(self):
        super().__init__()
        self.ln_max = 1_000_000
        self.can_send = 0
    def get_max_spendable_lightning(self):
        return self.ln_max
    def _one_channel_msat(self):
        return self.can_send * 1000 if self.can_send else None
    def _on_lnurl_finished(self, pi, *asked):
        events.append('answer')
        super()._on_lnurl_finished(pi, *asked)
    def on_lnurl_invoice(self, orig_amount, invoice):
        try:
            super().on_lnurl_invoice(orig_amount, invoice)
        except Exception as e:
            checks.append([orig_amount, invoice.amount_msat, str(e)])
            raise
        checks.append([orig_amount, invoice.amount_msat, None])

tmp = args['tmp']
config = SimpleConfig({'electrum_path': tmp})
config.BTC_AMOUNTS_DECIMAL_POINT = 0
qeconfig = QEConfig(config)

from tests import restore_wallet_from_text__for_unittest
from tests.explain_next_helpers import bolt11
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType
from electrum.lnurl import LNURL6Data
from electrum.network import Network as CoreNetwork
from electrum.gui.qml.qewallet import QEWallet
from electrum.lnutil import NoPathFound
from electrum import util
loop, stop_loop, loop_thread = util.create_and_start_event_loop()
wallet = restore_wallet_from_text__for_unittest(args['seed'], path=None, config=config)['wallet']
wallet.db.put('stored_height', 1010)
lnworker = wallet.lnworker
sent = []   # the amounts pay_to_node was asked to send (msat)
lnurl_errors = []
asked = []   # the amounts the LNURL service was asked for (msat)
service = {'hold': False, 'gate': None, 'fallback': None}
async def no_wait():
    return None
async def pay_to_node(**kw):
    sent.append(int(kw['amount_to_pay']))
    raise NoPathFound()
lnworker._wait_for_chain_tip = no_wait
lnworker.pay_to_node = pay_to_node

class Service:
    """the LNURL service's callback: records the amount asked, answers with an invoice for THAT amount (with a
    fallback address when the job says so)"""
    async def __call__(self, method, url, **kwargs):
        amount_msat = int(kwargs['params']['amount'])
        asked.append(amount_msat)
        if service['hold']:
            gate = asyncio.get_running_loop().create_future()
            service['gate'] = gate
            await gate
        return json.dumps({'pr': bolt11(amount_msat=amount_msat, fallback=service['fallback'])})
CoreNetwork.async_send_http_on_proxy = Service()

qw = QEWallet(wallet)
qw.authRequired.connect(lambda method, message: QTimer.singleShot(0, qw.authProceed))
import threading
# BR-416: every Max estimate (updateMaxAmount's thread) is held at QEWallet.determine_max until the driver releases
# it, then answers the job's (amount, message) — how the maximum is computed is not this cell's (BR-129 cells)
held = {'calls': []}   # one per estimate started: its gate, its answer, whether it has returned
def held_determine_max(*, mktx, amount_of=None):
    call = {'gate': threading.Event(), 'result': None, 'returned': False, 'thread': threading.current_thread()}
    held['calls'].append(call)
    call['gate'].wait(30)
    try:
        if call['result'] == 'raise':   # the estimate fails (an exception on its thread)
            raise ValueError('cell BR-416: the estimate failed')
        return call['result']
    finally:
        call['returned'] = True
qw.determine_max = held_determine_max
daemon = Daemon(qw)
invoice = RecParser()
invoice.wallet = qw
invoice.lnurlError.connect(lambda code, message: lnurl_errors.append([code, message]))
rec = Rec()
foreign_writes = []   # BR-416: every change of the parser's entered amount made on a thread other than the Qt (main) one
max_notes = []   # BR-416: every note an estimate sent (maxAmountMessage) — of the parser and of the saved-invoice object
invoice.maxAmountMessage.connect(max_notes.append)
invoice.amountOverride.valueChanged.connect(
    lambda: foreign_writes.append(1) if threading.current_thread() is not threading.main_thread() else None,
    type=Qt.ConnectionType.DirectConnection)

def max_on():
    """the Max switch tapped on its knob (a real click); the estimate it starts is held at determine_max — returned,
    or None when the tap started none"""
    n = len(held['calls'])
    click('max', 0.3)
    wait(lambda: len(held['calls']) > n, 10)
    return held['calls'][n] if len(held['calls']) > n else None

def release_max(result, call=None, obj=None):
    """the held estimates (every one still held, or the one given) answer `result` (sat, message); their ends are
    awaited (the Qt events run meanwhile) — on the parser, or the invoice object given"""
    obj = invoice if obj is None else obj
    calls = [call] if call is not None else [c for c in held['calls'] if not c['gate'].is_set()]
    for c in calls:
        c['result'] = result if result == 'raise' else tuple(result)
        c['gate'].set()
    wait(lambda: all(c['returned'] for c in calls), 10)
    for c in calls:   # the end is sent from the estimate's thread as it finishes: posted once the thread is gone
        c['thread'].join(10)
    wait(lambda: not obj._updating_max, 10)
    settle(0.4)

engine = QQmlEngine()
ctx = engine.rootContext()
keep = [AppController(), Network()]
for name, obj in (('Config', qeconfig), ('AppController', keep[0]), ('Daemon', daemon), ('Network', keep[1]),
                  ('Rec', rec)):
    ctx.setContextProperty(name, obj)
ctx.setContextProperty('FixedFont', 'monospace')
ctx.setContextProperty('TheInvoice', invoice)
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       'import org.electrum 1.0\nimport "%s"\nimport "%s"\n'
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

def click(name, s=0.3):
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point(name))
    settle(s)

def type_into(name, text):
    click(name)
    QTest.keyClick(w, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(w, Qt.Key.Key_Backspace)
    for ch in text:   # (PyQt6's QTest.keyClicks takes a QWidget only; keyClick takes the window)
        # (BR-618: the decimal signs too)
        QTest.keyClick(w, Qt.Key.Key_Period if ch == '.' else Qt.Key.Key_Comma if ch == ',' else
                       Qt.Key(Qt.Key.Key_0.value + int(ch)))
    settle(0.5)

def lnurl_pi(lo, hi):
    """a resolved LNURL-pay request of a made-up Lightning address, waiting for its amount (as the resolver hands it)"""
    pi = PaymentIdentifier(wallet, 'pay@coffee.example')
    pi._type = PaymentIdentifierType.LNADDR
    pi.lnurl = 'https://coffee.example/.well-known/lnurlp/pay'
    pi.lnurl_data = LNURL6Data(callback_url='https://pay.coffee.example/cb', max_sendable_sat=hi,
                               min_sendable_sat=lo, metadata_plaintext='coffee', comment_allowed=0)
    pi.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
    return pi

def lnurl_pi_msat(lo_msat, hi_msat):
    """BR-626: the same request, its range given by the service in msat and parsed by the REAL
    lnurl._parse_lnurl6_response (its rounding to sat included)"""
    from electrum.lnurl import _parse_lnurl6_response
    pi = lnurl_pi(0, 0)
    pi.lnurl_data = _parse_lnurl6_response({'callback': 'https://pay.coffee.example/cb', 'minSendable': lo_msat,
                                            'maxSendable': hi_msat,
                                            'metadata': json.dumps([['text/plain', 'coffee']])})
    return pi

def override():
    return None if invoice.amountOverride.isEmpty else invoice.amountOverride.satsInt

from electrum.invoices import Invoice as CoreInvoice
from electrum.transaction import PartialTxOutput
from electrum.bitcoin import address_to_script
saved = QEInvoice()
saved.wallet = qw
saved.maxAmountMessage.connect(max_notes.append)

out = {}
for job in args['jobs']:
    print('job', job['name'], file=sys.stderr, flush=True)
    del events[:], checks[:], asked[:], sent[:], paid_at[:], lnurl_errors[:], foreign_writes[:], max_notes[:]
    n0 = len(held['calls'])   # BR-416: the estimates started before this job
    invoice.ln_max = job.get('lnmax', 1_000_000)
    invoice.can_send = job.get('canSend', 0)
    service['fallback'] = args['texts']['addr'] if job.get('fallback') else None
    if job.get('alone') == 'leftover':   # the saved-invoice object keeps another invoice's amount; a page opens on it
        m0 = len(qml_messages)
        a = CoreInvoice.from_bech32(args['texts'][job['text']])
        wallet.save_invoice(a)
        saved.key = a.get_id()
        w.showPageOn(saved)
        settle(0.6)
        type_into('field', job['typed'])
        first = w.property('page')
        w.cleanup()
        from PyQt6 import sip
        from PyQt6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        settle(0.3)
        gone = sip.isdeleted(first)
        left = None if saved.amountOverride.isEmpty else saved.amountOverride.msatsInt
        b = CoreInvoice.from_bech32(args['texts'][job['then']])
        wallet.save_invoice(b)
        saved.key = b.get_id()
        before = None if saved.amountOverride.isEmpty else saved.amountOverride.msatsInt
        w.showPageOn(saved)
        settle(0.6)
        out[job['name']] = {'firstGone': gone, 'left': left, 'beforePage': before,
                            'override': None if saved.amountOverride.isEmpty else saved.amountOverride.msatsInt,
                            'messages': [m for m in qml_messages[m0:] if 'InvoicePage.qml' in m]}
        w.cleanup()
        settle(0.2)
        from PyQt6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        settle(0.1)
        continue
    if job.get('alone') == 'maxsaved':   # BR-416: the saved-invoice object reused for another saved invoice (as
        # PaymentFlow.openInvoice sets its key): a saved address without amount, its page, Max on (held); another one
        # opened on the same object, its page over the first, Max on; its estimate ends first, the first one's after
        m0 = len(qml_messages)
        def saved_address(text):
            inv = wallet.create_invoice(outputs=[PartialTxOutput(scriptpubkey=address_to_script(args['texts'][text]),
                                                                 value=0)], message='', URI=None)
            wallet.save_invoice(inv)
            return inv.get_id()
        saved.key = saved_address(job['text'])
        w.showPageOn(saved)
        settle(0.6)
        first = max_on()
        saved.key = saved_address(job['then'])
        w.showNextPageOn(saved)
        settle(0.6)
        second = max_on()
        out[job['name'] + '_secondStarted'] = second is not None
        if second is not None:
            release_max(job['thenMax'], second, saved)
        release_max(job['max'], first, saved)
        out[job['name']] = {'state': json.loads(w.maxState(job['max'][1] or '')), 'isMax': saved.amountOverride.isMax,
                            'override': None if saved.amountOverride.isEmpty else saved.amountOverride.satsInt,
                            'started': len(held['calls']) - n0, 'notes': list(max_notes),
                            'messages': [m for m in qml_messages[m0:] if 'InvoicePage.qml' in m]}
        w.cleanup()
        settle(0.2)
        from PyQt6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        settle(0.1)
        continue
    if job.get('alone') == 'max':   # BR-416, acceptance 3: a pasted address's page alone, Max on, the estimate ends
        m0 = len(qml_messages)
        invoice.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, args['texts'][job['text']]))
        w.showPage()
        settle(0.6)
        first = max_on()
        if job.get('offBefore'):   # the switch tapped off again before the estimate ends
            click('max', 0.3)
        if job.get('onAgain'):   # ... and on again: the estimate already running serves it
            click('max', 0.3)
        if job.get('refuse'):   # an identifier the parser refuses (as the resolver hands it on) while the estimate runs
            invoice.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, job['refuse']))
            settle(0.4)
        if job.get('then'):   # another address pasted while the estimate runs: its page over the first one, Max on;
            # the second address's estimate ends first, the first address's after it
            invoice.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, args['texts'][job['then']]))
            w.showNextPage()
            settle(0.6)
            second = max_on()
            out[job['name'] + '_secondStarted'] = second is not None
            if second is not None:
                release_max(job['thenMax'], second)
            release_max(job['max'], first)
        else:
            release_max(job['max'])
        if job.get('onAfter'):   # reviewer B: the switch tapped on again after the dropped estimate ended
            out[job['name'] + '_second'] = max_on() is not None
            release_max(job['onAfter'])
            job = dict(job, max=job['onAfter'])
        if job.get('retry'):   # the estimate failed: the state now, then the switch tapped off and on, a new estimate
            out[job['name'] + '_failed'] = {'state': json.loads(w.maxState('')), 'isMax': invoice.amountOverride.isMax,
                                            'override': override()}
            click('max', 0.3)
            max_on()
            release_max(job['retry'])
            job = dict(job, max=job['retry'])
        out[job['name']] = {'state': json.loads(w.maxState(job['max'][1] or '')),
                            'isMax': invoice.amountOverride.isMax, 'override': override(),
                            'foreignWrites': len(foreign_writes),
                            'started': len(held['calls']) - n0, 'notes': list(max_notes),
                            'messages': [m for m in qml_messages[m0:] if 'InvoicePage.qml' in m]}
        w.cleanup()
        settle(0.2)
        from PyQt6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        settle(0.1)
        continue
    if job.get('alone'):   # a page alone (no LNURL): the amount typed reaches the page's own invoice object
        m0 = len(qml_messages)
        if job['alone'] == 'saved':   # a saved invoice opened from the list (Invoice by key), not the parser
            inv = CoreInvoice.from_bech32(args['texts'][job['text']])
            wallet.save_invoice(inv)
            saved.key = inv.get_id()
            obj = saved
        else:
            invoice.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, args['texts'][job['text']]))
            obj = invoice
        w.showPageOn(obj)
        settle(0.6)
        type_into('field', job['typed'])
        if job.get('saveThen'):   # saved in place (as payOnchain's confirmation saves it), then another amount typed
            k0 = obj.key
            saved_ok = obj.saveInvoice()
            settle(0.3)
            type_into('field', job['saveThen'])
            out[job['name'] + '_save'] = {'ok': saved_ok, 'keyChanged': obj.key != k0}
        out[job['name']] = {'type': int(obj.invoiceType),
                            'override': None if obj.amountOverride.isEmpty else obj.amountOverride.msatsInt,
                            'messages': [m for m in qml_messages[m0:] if 'InvoicePage.qml' in m]}
        w.cleanup()
        settle(0.2)
        from PyQt6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        settle(0.1)
        continue
    service['hold'], service['gate'] = job['reply'] == 'late', None
    r = {}
    m0 = len(qml_messages)
    if job.get('page', True):
        if job.get('savedPage'):   # a saved invoice's page (the saved-invoice object, not the parser)
            sinv = CoreInvoice.from_bech32(args['texts'][job['text']])
            wallet.save_invoice(sinv)
            saved.key = sinv.get_id()
            w.showPageOn(saved)
        else:
            invoice.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, args['texts'][job['text']]))
            w.showPage()
        settle(0.6)
        if job.get('max'):   # BR-416: Max on (its estimate held); released now when the job says «before»
            max_on()
            if job['release'] == 'before':
                release_max(job['max'])
            r['maxPage'] = json.loads(w.maxState(''))
            r['maxIsMax'] = invoice.amountOverride.isMax
        else:
            type_into('field', job['typed'])
            if not job['focus']:
                w.unfocus()
                settle(0.3)
            r['page'] = json.loads(w.pageState())
        r['overrideBefore'] = override()
    invoice.fromResolvedPaymentIdentifier(lnurl_pi_msat(*job['rangeMsat']) if job.get('rangeMsat')
                                          else lnurl_pi(*job['range']))
    settle(0.8)   # the window's enter
    r['dialogOpened'] = json.loads(w.dialogState())
    r['overrideOpened'] = override()
    if job.get('dialogCleared'):   # (BR-626) the window's field emptied
        type_into('dfield', '')
    if job.get('dialogTyped'):
        type_into('dfield', job['dialogTyped'])
    if job.get('max') and job['release'] == 'window':   # the estimate ends while the window stands, before «Pay...»
        release_max(job['max'])
    r['dialogBeforePay'] = json.loads(w.dialogState())
    r['overrideBeforePay'] = override()
    click('dpay', 1.0)   # the window's exit runs in this second
    if service['hold']:
        wait(lambda: service['gate'] is not None or lnurl_errors, 10)   # (refused before asking: no gate)
        settle(0.5)
        r['eventsBeforeAnswer'] = list(events)
        if job.get('between'):   # a writer between the request and the answer (as updateMaxAmount's thread writes)
            invoice._amountOverride.satsInt = job['between']
            settle(0.2)
        if job.get('max') and job['release'] == 'pending':   # the estimate ends while the request waits
            release_max(job['max'])
        if job.get('page', True):
            r['pageBetween'] = json.loads(w.pageState())
        if service['gate'] is not None:
            loop.call_soon_threadsafe(service['gate'].set_result, None)
    # (shortWait, BR-626: a job whose «Pay...» should ask nothing — the answer, if one comes, is waited for 3 s)
    wait(lambda: 'answer' in events or lnurl_errors, 3 if job.get('shortWait') else 20)
    wait(lambda: len(sent) > 0, 1 if job.get('shortWait') else 5)
    settle(0.8)
    if job.get('max') and job['release'] == 'after':   # the estimate ends after the answer was paid
        release_max(job['max'])
    r['foreignWrites'] = len(foreign_writes)
    r['events'] = list(events)
    r['asked'] = list(asked)
    r['checks'] = list(checks)
    r['sent'] = list(sent)
    r['opened'] = w.openedCount()
    r['overrideEnd'] = override()
    r['paidAt'] = list(paid_at)
    r['lnurlErrors'] = list(lnurl_errors)
    r['messages'] = [m for m in qml_messages[m0:] if 'InvoicePage.qml' in m or 'LnurlPayDialog.qml' in m]
    out[job['name']] = r
    w.cleanup()
    settle(0.2)
    from PyQt6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    settle(0.1)
out['pythonErrors'] = python_errors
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
    property var stack: ({ currentItem: page })
    // PaymentFlow.doPay's Lightning branch: with a payable fallback address and an amount above the invoice's «Can
    // send» it offers «Pay on-chain instead?» (recorded with the amount payOnchain would take: the entered one, else the
    // invoice's), else the invoice pays itself; what doPay sees is recorded first
    QtObject {
        id: flowStub
        function doPay(page, invoice) {
            var above = invoice.invoiceType == Invoice.LightningInvoice && invoice.payableAddress !== ''
                && invoice.aboveLightningCanSend()
            Rec.doPay(JSON.stringify({ override: invoice.amountOverride.isEmpty ? null : invoice.amountOverride.satsInt,
                                       canPay: invoice.canPay, above: above,
                                       onchainSat: above ? (invoice.amountOverride.isEmpty ? invoice.amount.satsInt
                                                                                           : invoice.amountOverride.satsInt)
                                                         : null }))
            if (!above)
                invoice.payLightningInvoice()
        }
    }
    property Item page: null
    property Item page2: null
    property var dlg: null
    property int _opened: 0
    Component {
        id: pageComponent
        InvoicePage { }
    }
    Component {
        id: dialogComponent
        LnurlPayDialog { }
    }
    // PaymentFlow.onLnurlRetrieved: the window is created over whatever stands, and opened
    Connections {
        target: TheInvoice
        function onLnurlRetrieved() {
            if (TheInvoice.invoiceType !== Invoice.Type.LNURLPayRequest)
                return
            dlg = dialogComponent.createObject(app, { invoiceParser: TheInvoice })
            dlg.closed.connect(function() { Rec.mark('closed') })
            dlg.open()
        }
        // PaymentFlow._openParsedInvoice on the answer: a new page, paying at once
        function onValidationSuccess() {
            if (page2 !== null || !TheInvoice.isLnurlPay)
                return
            _opened++
            page2 = pageComponent.createObject(app.contentItem, { invoice: TheInvoice, flow: flowStub, width: 360,
                                                                  height: 800, payImmediately: TheInvoice.isLnurlPay })
        }
    }
    function openedCount() { return _opened }
    function showPage() { showPageOn(TheInvoice) }
    property Item page0: null
    function showNextPage() { showNextPageOn(TheInvoice) }
    function showNextPageOn(obj) { page0 = page; showPageOn(obj) }   // the first page stays (as in the stack), under the new one
    function showPageOn(obj) {
        page = pageComponent.createObject(app.contentItem, { invoice: obj, flow: flowStub, width: 360, height: 800 })
    }
    function unfocus() { app.contentItem.forceActiveFocus() }
    function cleanup() {
        if (dlg) { dlg.close(); dlg = null }
        if (page) page.destroy()
        if (page2) page2.destroy()
        if (page0) page0.destroy()
        page0 = null
        page = null
        page2 = null
        _opened = 0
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
    function fieldOf(root) { return find(root, function(it) { return it.btcfield !== undefined && it.fiatfield !== undefined }) }
    function dialogPay() {
        return find(dlg.footer, function(it) { return it.variant === 'filled' && it.text === 'Pay...' })
            || find(dlg.contentItem.parent, function(it) { return it.variant === 'filled' && it.text === 'Pay...' })
    }
    function maxSwitch() {
        return find(page, function(it) { return it.text === 'Max' && it.indicator !== undefined && it.checkable !== undefined })
    }
    // BR-416: the page's Max switch, its field and the note under it (the message given; '' = none expected)
    function maxState(message) {
        var f = fieldOf(page), s = maxSwitch()
        var note = message !== '' ? find(page, function(it) { return it.text === message && it.wrapMode !== undefined }) : null
        return JSON.stringify({ checked: s.checked, fieldText: f.text, noteShown: note ? note.visible : false })
    }
    function pointOf(name) {
        if (name === 'max') {
            var k = maxSwitch().indicator
            var q = k.mapToItem(null, k.width / 2, k.height / 2)
            return JSON.stringify([q.x, q.y])
        }
        var it = name === 'field' ? fieldOf(page).btcfield : name === 'dfield' ? fieldOf(dlg.contentItem).btcfield
            : dialogPay()
        var p = it.mapToItem(null, it.width / 2, it.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    function pageState() {
        var f = fieldOf(page)
        var b = find(page, function(it) { return it.variant === 'filled' && (it.text === 'Pay...' || it.text === 'Done') })
        return JSON.stringify({ fieldText: f.text, focus: f.btcfield.activeFocus,
                                sats: f.textAsSats ? f.textAsSats.satsInt : null, payEnabled: b.enabled })
    }
    function dialogState() {
        var f = fieldOf(dlg.contentItem), pf = page ? fieldOf(page) : null
        return JSON.stringify({ fieldText: f.text, sats: f.textAsSats ? f.textAsSats.satsInt : null,
                                valid: dlg.valid, payEnabled: dialogPay().enabled, readOnly: f.readOnly,
                                pageFocus: pf ? pf.btcfield.activeFocus : null,
                                pageSats: pf ? (pf.textAsSats ? pf.textAsSats.satsInt : null) : null })
    }
}
'''


def _run(jobs, texts):
    tmp = tempfile.mkdtemp(prefix='lnurl-amount-')
    try:
        a = dict(jobs=jobs, texts=texts, m3=M3, scene=_SCENE, tmp=tmp, seed=SEED)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        try:
            proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, json.dumps(a)], capture_output=True, text=True,
                                  env=env, timeout=int(os.environ.get('LNURL_AMOUNT_TIMEOUT', '600')), cwd=ROOT)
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
        t = {'ln%d' % i: bolt11(amount_msat=None) for i in range(19)}
        t['with70k'] = bolt11(amount_msat=70_000_000)
        t['addr'] = outside_address()
        t['addrO1'] = outside_address()
        t['addrO3'] = outside_address()
        t['addrU6'] = outside_address()
        for i in range(17):   # BR-416: the pasted addresses of the Max jobs
            t['addrM%d' % i] = outside_address()
    finally:
        constants.net = saved
    return t


# the page: a Lightning invoice without amount, 50 000 typed; the window: 100…100 000 sat (it shows 100)
R = [100, 100_000]
JOBS = [
    # L1: the field keeps the focus, the window's 100 left, the answer at once (within the window's exit)
    dict(name='l1', text='ln0', typed='50000', focus=True, range=R, reply='now'),
    # L2: the same, 7 000 typed into the window
    dict(name='l2', text='ln1', typed='50000', focus=True, range=R, dialogTyped='7000', reply='now'),
    # L3: the field keeps the focus, 100 left, the answer after the window's exit
    dict(name='l3', text='ln2', typed='50000', focus=True, range=R, reply='late'),
    # L4: the same, 7 000 typed, the answer after the exit
    dict(name='l4', text='ln3', typed='50000', focus=True, range=R, dialogTyped='7000', reply='late'),
    # L5: the field without the focus, 100 left, the answer at once
    dict(name='l5', text='ln4', typed='50000', focus=False, range=R, reply='now'),
    # L6: the field without the focus, 7 000 typed, the answer after the exit
    dict(name='l6', text='ln5', typed='50000', focus=False, range=R, dialogTyped='7000', reply='late'),
    # L7: no focus, 7 000 typed; between the request and the answer the parser's amount is written (50 000)
    dict(name='l7', text='ln6', typed='50000', focus=False, range=R, dialogTyped='7000', reply='late', between=50_000),
    # X1-X7 (the plan check's shapes): the Lightning figure canPay compares (10 000) lies between the shown and the
    # typed amounts; X7: the amount typed on the page (50) below the shown one
    dict(name='x1', text='ln9', typed='50000', focus=True, range=R, reply='now', lnmax=10_000),
    dict(name='x2', text='ln10', typed='50000', focus=True, range=R, dialogTyped='7000', reply='now', lnmax=10_000),
    dict(name='x4', text='ln11', typed='50000', focus=True, range=R, dialogTyped='7000', reply='late', lnmax=10_000),
    dict(name='x6', text='ln12', typed='50000', focus=False, range=R, dialogTyped='7000', reply='late', lnmax=10_000),
    dict(name='x7', text='ln13', typed='50', focus=False, range=R, dialogTyped='7000', reply='late'),
    # F1, F2: the service's invoice carries a fallback address; its «Can send» (20 000) lies between the shown and the
    # typed amounts: «Pay on-chain instead?» must not be offered, the invoice is paid over Lightning
    dict(name='f1', text='ln14', typed='50000', focus=True, range=R, dialogTyped='7000', reply='now', fallback=True,
         canSend=20_000),
    dict(name='f2', text='ln15', typed='50000', focus=True, range=R, dialogTyped='7000', reply='late', fallback=True,
         canSend=20_000),
    # U1: no page under the window (the window alone), 7 000 typed
    dict(name='u1', page=False, range=R, dialogTyped='7000', reply='now'),
    # W3 (BR-618, track amount-btc): the window alone, 0.0015 typed into its sat field = 0.0015 BTC = 150 000 sat
    dict(name='w3', page=False, range=[100, 1_000_000], dialogTyped='0.0015', reply='now'),
    # U2-U4: a page alone, an amount typed — it reaches the page's own invoice object (msat)
    dict(name='u2', alone='parser', text='ln7', typed='40000'),
    dict(name='u3', alone='parser', text='addr', typed='30000'),
    dict(name='u4', alone='saved', text='ln8', typed='20000'),
    # U6: a pasted address, 50 000 typed, the invoice saved in place (its key changes), 60 000 typed: the object holds
    # the 60 000 (the on-chain branch of D1: an on-chain page is judged by the type only)
    dict(name='u6', alone='parser', text='addrU6', typed='50000', saveThen='60000'),
    # U5 (audit's «Risk of the fix»): the saved-invoice object holds 20 000 typed on another invoice's page, that page
    # gone; a saved invoice WITH an amount (70 000) opened on it: once its page stands the object holds no entered
    # amount (the page's creation reset)
    dict(name='u5', alone='leftover', text='ln16', typed='20000', then='with70k'),
    # O1, O3 (row a' of the plan for an on-chain page): a pasted address, 50 000 typed, the focus kept, the window's 100
    # left; the answer before / after the window's end
    dict(name='o1', text='addrO1', typed='50000', focus=True, range=R, reply='now'),
    dict(name='o3', text='addrO3', typed='50000', focus=True, range=R, reply='late'),
    # P1, P2: a SAVED Lightning invoice's page under the window (its own object; the window writes the parser): 50 000
    # typed, focus kept; the window's 100 left, the answer at once / 7 000 typed, the answer after the window's end
    dict(name='p1', savedPage=True, text='ln17', typed='50000', focus=True, range=R, reply='now'),
    dict(name='p2', savedPage=True, text='ln18', typed='50000', focus=True, range=R, dialogTyped='7000', reply='late'),
    # BR-416: a pasted address's page, Max tapped on; its estimate (50 000 sat) is held and ends: while the window
    # stands, before «Pay...» (m1: 1 234 typed into the window, m2: its 100 left); while the request waits (m3); after
    # the answer was paid (m4); before the request arrives (mb, mb2: the note F3 — the hidden page's switch stays on)
    dict(name='m1', text='addrM1', max=(50_000, None), release='window', range=R, dialogTyped='1234', reply='now'),
    dict(name='m2', text='addrM2', max=(50_000, None), release='window', range=R, reply='late'),
    dict(name='m3', text='addrM3', max=(50_000, None), release='pending', range=R, dialogTyped='1234', reply='late'),
    dict(name='m4', text='addrM4', max=(50_000, None), release='after', range=R, dialogTyped='1234', reply='now'),
    dict(name='mb', text='addrM5', max=(50_000, None), release='before', range=R, dialogTyped='1234', reply='now'),
    dict(name='mb2', text='addrM6', max=(50_000, None), release='before', range=R, reply='late'),
    # BR-416, acceptance 3: the page alone, Max on, the estimate ends: 50 000 found (mx); nothing found, the wallet's
    # note (mn); the switch tapped off again before the estimate ends (moff)
    dict(name='mx', alone='max', text='addrM7', max=(50_000, None)),
    dict(name='mn', alone='max', text='addrM8', max=(None, 'Not enough funds (cell BR-416)')),
    dict(name='moff', alone='max', text='addrM0', max=(50_000, None), offBefore=True),
    # another address pasted while the first one's estimate (50 000) runs, Max on for it; its own estimate (40 000)
    # ends first, the first address's after it
    dict(name='mre', alone='max', text='addrM9', max=(50_000, 'First address note (cell BR-416)'), then='addrM10',
         thenMax=(40_000, None)),
    # the switch tapped on, off and on again before the estimate ends (monon); the estimate fails, then the switch is
    # tapped off and on and a new estimate finds 50 000 (mexc)
    dict(name='monon', alone='max', text='addrM11', max=(50_000, None), offBefore=True, onAgain=True),
    dict(name='mexc', alone='max', text='addrM12', max='raise', retry=(50_000, None)),
    # the saved-invoice object reused for another saved address while the first one's estimate (50 000) runs; Max on
    # for the second, its own estimate (40 000) ends first, the first one's after it
    dict(name='msaved', alone='maxsaved', text='addrM13', max=(50_000, 'First saved note (cell BR-416)'),
         then='addrM14', thenMax=(40_000, None)),
    # check E1: an identifier the parser refuses arrives while the estimate (50 000 and a note) runs; the parser keeps
    # the old address but no longer shows it
    dict(name='minv', alone='max', text='addrM15', max=(50_000, 'Refused note (cell BR-416)'),
         refuse='not a payment identifier'),
    dict(name='moffon', alone='max', text='addrM16', max=(50_000, None), offBefore=True, onAfter=(45_000, None)),
]
# BR-626: a request whose minSendable is below 1 sat — 0 msat (z0*) and 500 msat (z5*), maxSendable 100 000 000 msat,
# parsed by the real lnurl._parse_lnurl6_response — the window alone: its field emptied (z*e), «00015» typed (z*z), «1000»
# typed (z*k), a lone «.» typed (z0d), nothing typed (z0o); a fixed-amount request, 900 000 msat both ends (zf), its
# amount left; a fixed-amount request below 1 sat, 500 msat both ends (zf0), its amount left
Z_MAX = 100_000_000
SUBSAT_JOBS = [
    dict(name='z0e', page=False, rangeMsat=[0, Z_MAX], dialogCleared=True, reply='now', shortWait=True),
    dict(name='z0z', page=False, rangeMsat=[0, Z_MAX], dialogTyped='00015', reply='now', shortWait=True),
    dict(name='z0k', page=False, rangeMsat=[0, Z_MAX], dialogTyped='1000', reply='now'),
    dict(name='z5e', page=False, rangeMsat=[500, Z_MAX], dialogCleared=True, reply='now', shortWait=True),
    dict(name='z5z', page=False, rangeMsat=[500, Z_MAX], dialogTyped='00015', reply='now', shortWait=True),
    dict(name='z5k', page=False, rangeMsat=[500, Z_MAX], dialogTyped='1000', reply='now'),
    dict(name='zf', page=False, rangeMsat=[900_000, 900_000], reply='now'),
    dict(name='z0d', page=False, rangeMsat=[0, Z_MAX], dialogTyped='.', reply='now', shortWait=True),
    dict(name='z0o', page=False, rangeMsat=[0, Z_MAX], reply='now', shortWait=True),
    dict(name='zf0', page=False, rangeMsat=[500, 500], reply='now', shortWait=True),
]
MAX_JOBS = ['m1', 'm2', 'm3', 'm4', 'mb', 'mb2']
ALONE = {'u2': (1, 40_000_000), 'u3': (0, 30_000_000), 'u4': (1, 20_000_000), 'u6': (0, 60_000_000)}   # (invoiceType, amountOverride msat)

# the amount the window shows when «Pay...» is tapped, by job (sat)
SHOWN = {'l1': 100, 'l2': 7_000, 'l3': 100, 'l4': 7_000, 'l5': 100, 'l6': 7_000, 'l7': 7_000, 'u1': 7_000,
         'x1': 100, 'x2': 7_000, 'x4': 7_000, 'x6': 7_000, 'x7': 7_000, 'f1': 7_000, 'f2': 7_000,
         'o1': 100, 'o3': 100, 'p1': 100, 'p2': 7_000,
         'm1': 1_234, 'm2': 100, 'm3': 1_234, 'm4': 1_234, 'mb': 1_234, 'mb2': 100}
LNURL_JOBS = [j for j in JOBS if not j.get('alone')]
TYPED_SHOWN = {'50000': '50\u00a0000', '50': '50'}   # the page's text once its field has no focus


class TestLnurlAmount(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = _run(JOBS + SUBSAT_JOBS, _texts())
        if os.environ.get('LNURL_AMOUNT_DUMP'):
            with open(os.environ['LNURL_AMOUNT_DUMP'], 'w') as f:
                json.dump(cls.out, f, indent=1)
        print('LNURL_AMOUNT', json.dumps(cls.out))

    def test_no_python_errors(self):
        self.assertEqual([], self.out['pythonErrors'])

    def test_window_shows_its_amount(self):
        """the scene's premise: when «Pay...» is tapped the window shows its amount and «Pay...» is enabled"""
        for name, sats in SHOWN.items():
            with self.subTest(job=name):
                d = self.out[name]['dialogBeforePay']
                self.assertEqual((str(sats), True), (d['fieldText'], d['payEnabled']))

    def test_page_premise(self):
        """the scene's premise: the page's field holds 50 000 typed, with the focus when the job says so"""
        for j in LNURL_JOBS:
            if j.get('page', True) and not j.get('max'):
                with self.subTest(job=j['name']):
                    p = self.out[j['name']]['page']
                    self.assertEqual((j['typed'] if j['focus'] else TYPED_SHOWN[j['typed']], j['focus'],
                                      int(j['typed'])), (p['fieldText'], p['focus'], p['sats']))

    def test_service_asked_for_the_shown_amount(self):
        """acceptance 1/2: the service is asked for exactly the amount the window shows (msat)"""
        for name, sats in SHOWN.items():
            with self.subTest(job=name):
                self.assertEqual([sats * 1000], self.out[name]['asked'])

    def test_answer_accepted(self):
        """acceptance 1/2: the invoice the service returns for that amount passes the check (no «Unexpected amount»)"""
        for name, sats in SHOWN.items():
            with self.subTest(job=name):
                self.assertEqual([[sats, sats * 1000, None]], self.out[name]['checks'])

    def test_w3_bitcoins_typed_are_asked_and_paid(self):
        """BR-618 (plan v2 W3): «0.0015» typed into the window's sat field — the badge before «Pay...», the service
        asked for 150 000 sat = 150 000 000 msat (by hand), that invoice checked and paid"""
        r = self.out['w3']
        self.assertEqual(('0.0015', True), (r['dialogBeforePay']['fieldText'], r['dialogBeforePay']['payEnabled']))
        self.assertEqual([150_000_000], r['asked'])
        self.assertEqual([[150_000, 150_000_000, None]], r['checks'])
        self.assertEqual([150_000_000], r['sent'])

    def test_answer_goes_to_payment(self):
        """acceptance 2: one page is opened on the answer and pays the shown amount (msat)"""
        for name, sats in SHOWN.items():
            with self.subTest(job=name):
                self.assertEqual((1, [sats * 1000]), (self.out[name]['opened'], self.out[name]['sent']))

    def test_answer_timing(self):
        """the scene's premise: «now» answers reach the Qt thread before the window's end, «late» after it"""
        for j in LNURL_JOBS:
            with self.subTest(job=j['name']):
                ev = self.out[j['name']]['events']
                self.assertEqual(['answer', 'closed'] if j['reply'] == 'now' else ['closed', 'answer'], ev)

    def test_page_alone_keeps_its_amount(self):
        """acceptance 3: a page with no LNURL request — a Lightning or on-chain invoice of the parser, a saved invoice —
        hands the typed amount to its own invoice object"""
        for name, (typ, msat) in ALONE.items():
            with self.subTest(job=name):
                r = self.out[name]
                self.assertEqual((typ, msat, []), (r['type'], r['override'], r['messages']))

    def test_u6_premise_saved_in_place(self):
        """u6's premise: the save succeeded and changed the invoice's key"""
        self.assertEqual({'ok': True, 'keyChanged': True}, self.out['u6_save'])

    def test_do_pay_sees_no_other_amount(self):
        """E2: the paying page's doPay sees no entered amount (the answer's invoice carries its own), can pay, and
        offers no on-chain payment"""
        for name in SHOWN:
            with self.subTest(job=name):
                self.assertEqual([{'override': None, 'canPay': True, 'above': False, 'onchainSat': None}],
                                 self.out[name]['paidAt'])

    def test_no_lnurl_error(self):
        """E1: the service is asked, never refused by the range check for an amount the window does not show"""
        for name in SHOWN:
            with self.subTest(job=name):
                self.assertEqual([], self.out[name]['lnurlErrors'])

    def test_page_pay_disabled_while_waiting(self):
        """W3: between the window's end and the answer the page under it cannot pay (the parser holds the request)"""
        for j in LNURL_JOBS:
            if j['reply'] == 'late' and j.get('page', True) and not j.get('savedPage'):
                with self.subTest(job=j['name']):
                    self.assertFalse(self.out[j['name']]['pageBetween']['payEnabled'])

    def test_saved_object_leftover_cleared(self):
        """the audit's «Risk of the fix»: the first page gone, the leftover 20 000 is on the object before the page;
        once the page of the invoice of 70 000 stands, the object holds no entered amount"""
        r = self.out['u5']
        self.assertEqual((True, 20_000_000, 20_000_000, None, []),
                         (r['firstGone'], r['left'], r['beforePage'], r['override'], r['messages']))

    # --- BR-416: the Max estimate's thread and the LNURL request on the same parser ---

    def test_max_premise(self):
        """the scene's premise: before the request the page's Max is on (the entered amount «max»); its field shows 0
        while the estimate is held, and the 50 000 found when it ended before the request (mb, mb2)"""
        for name in MAX_JOBS:
            with self.subTest(job=name):
                r = self.out[name]
                text = '50\u00a0000' if name in ('mb', 'mb2') else '0'
                self.assertEqual(({'checked': True, 'fieldText': text, 'noteShown': False}, True),
                                 (r['maxPage'], r['maxIsMax']))

    def test_max_estimate_lands_nowhere_later(self):
        """acceptance 2: once the request came, the estimate made for the address never becomes the parser's entered
        amount — not after the answer was paid either (m4: a retry would read it). At the end the parser holds the
        window's amount, as in every job with a page under the window (the window's own last write, after the payment
        page's doPay: the l*, x*, f*, o* jobs end so on the base 3716b1469 too)"""
        for name in MAX_JOBS:
            with self.subTest(job=name):
                self.assertEqual(SHOWN[name], self.out[name]['overrideEnd'])

    def test_max_estimate_written_on_the_qt_thread(self):
        """plan: the estimate's result reaches the parser on the Qt thread — no change of the entered amount is made
        on the estimate's own thread"""
        for name in MAX_JOBS + ['mx', 'mn', 'moff', 'mre', 'monon', 'mexc', 'minv']:
            with self.subTest(job=name):
                self.assertEqual(0, self.out[name]['foreignWrites'])

    def test_max_page_alone(self):
        """acceptance 3: with nothing replacing the address, Max fills the field with the 50 000 found (the entered
        amount stays «max»); when nothing is found the wallet's note shows under the field and «max» is dropped"""
        mx, mn = self.out['mx'], self.out['mn']
        with self.subTest(job='mx'):
            self.assertEqual(({'checked': True, 'fieldText': '50\u00a0000', 'noteShown': False}, True, 50_000, []),
                             (mx['state'], mx['isMax'], mx['override'], mx['messages']))
        with self.subTest(job='mn'):
            self.assertEqual(({'checked': True, 'fieldText': '0', 'noteShown': True}, False, None, []),
                             (mn['state'], mn['isMax'], mn['override'], mn['messages']))

    def test_max_switched_off_before_the_estimate(self):
        """Max tapped off before its estimate ends: the field keeps the 0 Max put there and no amount is entered"""
        r = self.out['moff']
        self.assertEqual(({'checked': False, 'fieldText': '0', 'noteShown': False}, False, None),
                         (r['state'], r['isMax'], r['override']))

    def test_max_for_the_next_address(self):
        """acceptance 2: another address pasted while the first one's estimate runs, Max tapped on its page: the second
        page's field shows ITS estimate (40 000), never the first address's (50 000, ending later); «max» kept"""
        r = self.out['mre']
        self.assertEqual(({'checked': True, 'fieldText': '40\u00a0000', 'noteShown': False}, True, 40_000, []),
                         (r['state'], r['isMax'], r['override'], r['notes']))

    def test_max_on_off_on_before_the_estimate(self):
        """Max tapped on, off and on again before its estimate ends: the field shows the 50 000 found, «max» kept"""
        r = self.out['monon']
        self.assertEqual(({'checked': True, 'fieldText': '50\u00a0000', 'noteShown': False}, True, 50_000),
                         (r['state'], r['isMax'], r['override']))

    def test_max_after_a_failed_estimate(self):
        """the estimate fails: nothing is written (the field keeps the 0 Max put there, «max» kept); the switch tapped
        off and on runs a new estimate, whose 50 000 the field shows"""
        f, r = self.out['mexc_failed'], self.out['mexc']
        self.assertEqual(({'checked': True, 'fieldText': '0', 'noteShown': False}, True, 0),
                         (f['state'], f['isMax'], f['override']))
        self.assertEqual(({'checked': True, 'fieldText': '50\u00a0000', 'noteShown': False}, True, 50_000),
                         (r['state'], r['isMax'], r['override']))

    def test_max_for_the_next_saved_invoice(self):
        """acceptance 2 on the saved-invoice object (PaymentFlow.openInvoice reuses it, setting its key): another saved
        address opened while the first one's estimate runs, Max tapped on its page — the field shows ITS estimate
        (40 000), never the first one's (50 000, ending later); «max» kept"""
        r = self.out['msaved']
        self.assertEqual(({'checked': True, 'fieldText': '40\u00a0000', 'noteShown': False}, True, 40_000, [], []),
                         (r['state'], r['isMax'], r['override'], r['notes'], r['messages']))

    def test_max_estimates_started(self):
        """check E2: Max tapped on, off and on again on one address starts ONE estimate (the running one serves it);
        two addresses in a row, pasted or saved, start two; a failed estimate and the switch tapped off and on, two"""
        for name, n in (('monon', 1), ('mre', 2), ('msaved', 2), ('mexc', 2)):
            with self.subTest(job=name):
                self.assertEqual(n, self.out[name]['started'])

    def test_max_dropped_after_a_refused_identifier(self):
        """check E1: an identifier the parser refuses arrives while the estimate runs — the parser keeps the old address
        but no longer shows it: no entered amount, no «max», no note (sent or shown); the field keeps the 0 Max put there"""
        r = self.out['minv']
        self.assertEqual(({'checked': True, 'fieldText': '0', 'noteShown': False}, False, None, []),
                         (r['state'], r['isMax'], r['override'], r['notes']))

    def test_max_on_again_after_a_dropped_estimate(self):
        """on, off before the end (the end dropped by D2), on again on the same address -> a new estimate starts and its 45 000 fills the field (review B1)"""
        r = self.out['moffon']
        self.assertEqual((True, {'checked': True, 'fieldText': '45\u00a0000', 'noteShown': False}, True, 45_000, 2),
                         (self.out['moffon_second'], r['state'], r['isMax'], r['override'], r['started']))

    # --- BR-626: a request whose minimum is below 1 sat (lnurl.py floors it to 0 sat) ---

    def test_subsat_premise(self):
        """the scene's premise: 0 msat and 500 msat both reach the window as a minimum of 0 sat — it opens showing «0»,
        editable, with «Pay...» disabled (0 sat is never asked for)"""
        for name in ('z0e', 'z0z', 'z0d', 'z0o', 'z0k', 'z5e', 'z5z', 'z5k'):
            with self.subTest(job=name):
                d = self.out[name]['dialogOpened']
                self.assertEqual(('0', False, False), (d['fieldText'], d['readOnly'], d['payEnabled']))

    def test_subsat_no_amount_pay_disabled(self):
        """acceptance: the field emptied, holding «00015» (no amount, BR-618) or a lone «.» (no digit) — «Pay...» is
        disabled, a click on it asks the service nothing and the window stays"""
        for name, text in (('z0e', ''), ('z0z', '00015'), ('z0d', '.'), ('z5e', ''), ('z5z', '00015')):
            with self.subTest(job=name):
                r = self.out[name]
                d = r['dialogBeforePay']
                self.assertEqual(((text, False, False), [], [], [], []),
                                 ((d['fieldText'], d['valid'], d['payEnabled']), r['asked'], r['events'], r['checks'],
                                  r['sent']))

    def test_subsat_amount_asked(self):
        """acceptance: «1000» typed — «Pay...» enabled, the service asked for exactly 1 000 000 msat (1000 sat, by
        hand), that invoice checked and paid"""
        for name in ('z0k', 'z5k'):
            with self.subTest(job=name):
                r = self.out[name]
                d = r['dialogBeforePay']
                self.assertEqual((('1000', True), [1_000_000], [[1000, 1_000_000, None]], [1_000_000], []),
                                 ((d['fieldText'], d['payEnabled']), r['asked'], r['checks'], r['sent'],
                                  r['lnurlErrors']))

    def test_subsat_zero_never_asked(self):
        """the service is never asked for 0 sat: the window opened with a minimum of 0 msat and nothing typed (its own
        «0», editable), and a fixed-amount request whose both ends are 500 msat (its «0» read-only) — «Pay...» is
        disabled, a click on it asks the service nothing and the window stays"""
        for name, read_only in (('z0o', False), ('zf0', True)):
            with self.subTest(job=name):
                r = self.out[name]
                d = r['dialogBeforePay']
                self.assertEqual((('0', read_only, False, False), [], [], [], []),
                                 ((d['fieldText'], d['readOnly'], d['valid'], d['payEnabled']), r['asked'],
                                  r['events'], r['checks'], r['sent']))

    def test_fixed_amount_as_before(self):
        """acceptance: a fixed-amount request (900 000 msat both ends) behaves as before — the window shows «900»
        read-only, «Pay...» enabled, the service asked for 900 000 msat, that invoice checked and paid"""
        r = self.out['zf']
        o, d = r['dialogOpened'], r['dialogBeforePay']
        self.assertEqual((('900', True), ('900', True, True), [900_000], [[900, 900_000, None]], [900_000]),
                         ((o['fieldText'], o['readOnly']), (d['fieldText'], d['readOnly'], d['payEnabled']),
                          r['asked'], r['checks'], r['sent']))
