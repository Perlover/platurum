"""Platurum, track amounts-tile (BR-273; plan v1 + check edits E1-E8): «can send / can receive» where a person decides.

Behaviour (the REAL product files, offscreen Qt, the app's Material style, the real QEConfig formatting in sat / BTC):
- TestTile (C1, C2, E2, N7): the real HomeTab over a stub wallet (the tab reads only its figures) — the Lightning part
  shows «↗ N» and «↙ M» with the figures of lightningCanSend / lightningCanReceiveParts (BR-540; = lightningCanReceive
  here, StubWallet's one channel), refreshed on balanceChanged, on a
  base unit change and on walletLoaded with another wallet; 0 is shown as 0; the on-chain part has no rows; the part's
  button text carries the words and both figures; a tap on a row opens only the "Lightning" window; side by side both
  parts are as tall and the on-chain part's title and amount stay where they are without the rows.
- TestLnurlLine (C5, C7-C10, N4, T1, T2, T4-T6): the real LnurlPayPage (BR-676; the LnurlPayDialog before) over a
  stand-in object reading a stub parser, and a stub wallet — «⚡ Can send: N sat» under the amount, a tap puts min(N,
  max) into the field and, through the page's object, into the parser's amountOverride, read at the tap; disabled at
  N = 0, below the minimum and when max < min; none for a fixed amount (shown as a row, no field); the fiat line only with fiat on AND
  a rate, its tap puts the same sat; a focused field keeps its focus; BTC: the exact sat; a maximum or a «Can send»
  above a QML int's range still tappable and put exactly (review 1, F2).
- TestInvoiceLine (C5, C8, C10, E3, E6, N6, the checker's predicted break): the real InvoicePage over a REAL
  QEInvoiceParser and QEWallet (its «Can send» replaced by a held amount, its balance and «Can receive» by other
  figures — review 1, F3): a Lightning invoice without amount shows the line and hides the old «Can send» row, a tap
  puts N (msat precision: N x 1000 msat) into the field and the invoice's amountOverride; the fiat line only with fiat
  on AND a rate, its tap puts the same sat; in BTC the exact sat (N1); above a QML int's range (F2); an invoice with an
  amount, an ON-CHAIN address without amount and a wallet without Lightning show no line; a payment in flight, a paid
  invoice (N3) and an invoice that expires on the page disable it.
- TestReceiveLines (C6, C13, F3, E4): the real ReceiveRequestDialog over a stub wallet — the two ⚡ lines with the chain
  icon and «∞», not red at amount N and the Lightning button enabled (F3), red at N + 1 and the button disabled, also
  above a QML int's range (review 1, F1); a tap on either line opens «Can receive» once (no substitution) after the
  field gave up its focus; fiat on without a rate: no fiat line (N2); no line without Lightning.
- TestFieldUnchanged (C11, L2): a bare M3AmountField and one whose slots are not shown are laid out alike, and as the
  base measured (the literals: measured on 3f681455a, this file's scene, with fiat on and off).
- TestTheBadgeInTheOwnersWindow (BR-618, fix round 1, review B F3): the real LnurlPayPage (BR-676) at 360 dp, 100 %, fiat
  CZK and EUR — «0,0015» (ru) / «0.0015» (en) typed: the badge inside the field, right of the digits.
- TestReceiveALeadingZero (BR-618, fix round 2, review B N3): «00015» typed into the sat field of Create Invoice is no
  amount — neither button makes a request (one without an amount asks for any amount); an empty field still does.
The scenes draw the app's fixed font, PT Mono, loaded from electrum/gui/fonts (fix round 2, review B N2).
Linter (reads product sources as text): TestTileRowsWhole (C12, E1, E7) — HomeBalancePart and HomeFitAmount cut out of
HomeTab.qml (as test_qml_amounts_never_cut) in a block of their own: every text of the rows inside the PART's inner
edges, whole, wrapped only between groups (R-1), at 360 / 411 / 592 dp and 100 / 120 / 150 / 200 %.
Expected values: literals computed by hand (the figures of the stubs, the LNURL bounds, the topics).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from .test_explain_next_pages import _COMMON
from .test_qml_amounts_never_cut import _MEASURE, _WholeTexts, _Breaks, _component, scene as never_cut_scene

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
NB = '\u00a0'   # the app's group separator (BR-31)

_DRIVER = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
args = json.loads(sys.argv[2])
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, QPoint, Qt, QRegularExpression, QVariant, pyqtProperty, pyqtSignal,
                          pyqtSlot)
from PyQt6.QtGui import QGuiApplication, QFont, QFontDatabase
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtTest import QTest
from electrum import constants
constants.BitcoinTestnet.set_as_network()
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetypes import QEAmount

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
# the app's fixed font (FixedFont), PT Mono, from electrum/gui/fonts as test_qml_amounts_never_cut loads it (track
# amount-btc fix round 2, review B N2: without it the digits — and the text of the badge inside the field, which
# inherits the field's font — were drawn in a proportional stand-in, a digit 10.17 px instead of 9.6)
for _font in ('PTMono-Regular.ttf', 'PTMono-Bold.ttf'):
    if QFontDatabase.addApplicationFont(os.path.join(sys.argv[1], 'electrum', 'gui', 'fonts', _font)) < 0:
        raise SystemExit('PT Mono not loaded: ' + _font)
from PyQt6.QtGui import QFontInfo
if QFontInfo(QFont('PT Mono')).family() != 'PT Mono':
    raise SystemExit('fonts: the fixed font is drawn in %r' % QFontInfo(QFont('PT Mono')).family())
import traceback
from PyQt6.QtCore import qInstallMessageHandler
qml_messages = []
qInstallMessageHandler(lambda _t, _c, text: qml_messages.append(text))
python_errors = []
def _hook(t, v, tb):
    python_errors.append(''.join(traceback.format_exception(t, v, tb))[-600:])
    print('PYTHON ERROR ' + ''.join(traceback.format_exception(t, v, tb))[-3000:], file=sys.stderr, flush=True)
sys.excepthook = _hook

class Dummy(QObject):
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')
# (imported only now: a class whose properties are of type QEAmount, made before QEAmount is registered, gives QML
# `undefined` for them — measured: the invoice page's `invoice.amount`)
from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser
qmlRegisterType(QEInvoice, 'org.electrum', 1, 0, 'Invoice')

class Fx(QObject):
    enabledUpdated = pyqtSignal()
    quotesUpdated = pyqtSignal()
    def __init__(self, enabled, rate):
        super().__init__()
        self._on, self._rate = enabled, rate
    @pyqtProperty(bool, notify=enabledUpdated)
    def enabled(self): return self._on
    @pyqtProperty(bool, notify=quotesUpdated)
    def rateKnown(self): return self._rate
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return args.get('currency', 'EUR')   # (BR-618 fix round 1: the owner's CZK too)
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True):
        # a made-up rate: 1 sat = 0.0001 EUR (673 287 sat -> 67.33); without a rate as the real one
        if not self._rate:
            return 'NaN' if plain else 'No data'
        sats = v.satsInt if hasattr(v, 'satsInt') else int(v or 0)
        return '%.2f' % (sats / 10000)
    @pyqtProperty('QRegularExpression', constant=True)
    def fiatAmountRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtSlot('QVariant', result=bool)
    def isRecent(self, timestamp): return True

class StubWallet(QObject):
    balanceChanged = pyqtSignal()
    synchronizingChanged = pyqtSignal()
    def __init__(self, send, recv, lightning=True, parts=None):
        super().__init__()
        self._c = QEAmount(amount_sat=95_000, parent=self)
        self._l = QEAmount(amount_sat=1_188_500, parent=self)
        self._t = QEAmount(amount_sat=1_283_500, parent=self)
        self._send = QEAmount(amount_sat=send, parent=self)
        self._recv = QEAmount(amount_sat=recv, parent=self)
        # BR-290: M (lightningCanReceiveParts); not given = one channel, M = «Can receive» (the same object)
        self._parts = self._recv if parts is None else QEAmount(amount_sat=parts, parent=self)
        self._min = QEAmount(amount_sat=200_000, parent=self)
        self._ln = lightning
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return self._ln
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
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanSend(self): return self._send
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanReceive(self): return self._recv
    # BR-290 (receive-parts plan v1 D4/D5): M of a wallet with one channel = its «Can receive» (expectations unchanged)
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanReceiveParts(self): return self._parts
    @pyqtProperty(bool, constant=True)
    def canGetZeroconfChannel(self): return False
    @pyqtProperty(QEAmount, constant=True)
    def minChannelFunding(self): return self._min
    @pyqtProperty(QObject, constant=True)
    def historyModel(self): return None

class Parser(QObject):
    """the stub parser: what the LNURL-pay stand-ins read of it (BR-676: the page's object, LnurlPayStub)"""
    amountOverrideChanged = pyqtSignal()
    def __init__(self, data):
        super().__init__()
        self._d = data
        self._a = QEAmount(parent=self)
    @pyqtProperty('QVariantMap', constant=True)
    def lnurlData(self): return self._d
    @pyqtProperty(QVariant, notify=amountOverrideChanged)   # (as QEInvoiceParser's)
    def amountOverride(self): return self._a
    @amountOverride.setter
    def amountOverride(self, v):
        self._a.copyFrom(v)
        self.amountOverrideChanged.emit()
    @pyqtSlot(str)
    def lnurlGetInvoice(self, comment): pass

class LnurlPayStub(QObject):
    """BR-676: what LnurlPayPage reads of its object (QELnurlPay), over the stub parser handed as its pi: the parser's
    data, the dialog's rule of a valid amount, the entered amount written into the parser's amountOverride"""
    changed = pyqtSignal()
    stateChanged = pyqtSignal()
    piChanged = pyqtSignal()
    walletChanged = pyqtSignal()
    authRequired = pyqtSignal(str, str, arguments=['method', 'authMessage'])
    def __init__(self, parent=None):
        super().__init__(parent)
        self._p, self._d = None, {}
        self._a = QEAmount(parent=self)
        self._fixed = QEAmount(parent=self)
        self._no = False
        LNURL_PAYS.append(self)
    @pyqtProperty(QObject, notify=walletChanged)
    def wallet(self): return None
    @wallet.setter
    def wallet(self, w): pass
    @pyqtProperty(QObject, notify=piChanged)
    def pi(self): return self._p
    @pi.setter
    def pi(self, p):
        self._p = p
        self._d = dict(p.lnurlData) if p is not None else {}
        self._fixed.satsInt = int(self._d.get('min_sendable_sat', 0))
        self.piChanged.emit()
        self.changed.emit()
    @pyqtProperty(QVariant, notify=changed)
    def amount(self): return self._a
    @amount.setter
    def amount(self, v):
        self._a.copyFrom(v)
        if self._p is not None:
            self._p.amountOverride = v
        self.changed.emit()
    @pyqtProperty(bool, notify=changed)
    def amountIsNoAmount(self): return self._no
    @amountIsNoAmount.setter
    def amountIsNoAmount(self, v): self._no = bool(v)
    @pyqtProperty(str, notify=changed)
    def comment(self): return ''
    @comment.setter
    def comment(self, t): pass
    def _lo(self): return int(self._d.get('min_sendable_sat', 0))
    def _hi(self): return int(self._d.get('max_sendable_sat', 0))
    @pyqtProperty('qint64', notify=piChanged)
    def minSat(self): return self._lo()
    @pyqtProperty('qint64', notify=piChanged)
    def maxSat(self): return self._hi()
    @pyqtProperty(bool, notify=piChanged)
    def hasFixedAmount(self): return self._lo() == self._hi()
    @pyqtProperty(QEAmount, notify=piChanged)
    def fixedAmount(self): return self._fixed
    @pyqtProperty(int, notify=piChanged)
    def commentAllowed(self): return int(self._d.get('comment_allowed', 0))
    @pyqtProperty(str, notify=piChanged)
    def recipient(self): return ''
    @pyqtProperty(str, notify=piChanged)
    def provider(self): return self._d.get('domain', '')
    @pyqtProperty(str, notify=piChanged)
    def description(self): return self._d.get('metadata_plaintext', '')
    @pyqtProperty(bool, notify=changed)
    def amountValid(self):
        if self._no or self._a.isEmpty:
            return False
        return max(1, self._lo()) <= self._a.satsInt <= self._hi()
    @pyqtProperty(int, notify=changed)
    def commentLength(self): return 0
    @pyqtProperty(bool, notify=changed)
    def commentValid(self): return True
    @pyqtProperty(bool, notify=changed)
    def overCanSend(self): return False
    @pyqtProperty(str, notify=changed)
    def noLightningText(self): return ''
    @pyqtProperty(bool, notify=changed)
    def busyElsewhere(self): return False
    @pyqtProperty(bool, notify=changed)
    def canPay(self): return self.amountValid
    @pyqtProperty(str, notify=stateChanged)
    def state(self): return 'edit'
    @pyqtProperty(bool, notify=stateChanged)
    def paid(self): return False
    @pyqtProperty(str, notify=stateChanged)
    def outcomeText(self): return ''
    @pyqtProperty('QVariantMap', notify=stateChanged)
    def successAction(self): return {}
    @pyqtSlot()
    def pay(self): pass
    @pyqtSlot(str, result=bool)
    def paysKey(self, k): return False
    @pyqtSlot()
    def leave(self): pass

LNURL_PAYS = []
qmlRegisterType(LnurlPayStub, 'org.electrum', 1, 0, 'LnurlPay')

class Daemon(QObject):
    walletLoaded = pyqtSignal()
    currentWalletChanged = pyqtSignal()
    def __init__(self, wallet, fx):
        super().__init__()
        self._fx, self._w = fx, wallet
    @pyqtProperty(QObject, notify=currentWalletChanged)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx
    def swap(self, wallet):
        self._w = wallet
        self.currentWalletChanged.emit()
        self.walletLoaded.emit()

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

tmp = args['tmp']
config = SimpleConfig({'electrum_path': tmp})
config.GUI_QML_M3_TEXT_SCALE = args['setting']
if args.get('language'):  # BR-618 (track amount-btc): the app's language, read by QEConfig at its start
    config.LOCALIZATION_LANGUAGE = args['language']
config.BTC_AMOUNTS_DECIMAL_POINT = 0
qeconfig = QEConfig(config)
fx = Fx(args['fx'][0], args['fx'][1])

def settle(s=0.4):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

out = {}
mode = args['mode']
if mode == 'invoice':
    from tests import restore_wallet_from_text__for_unittest
    from electrum.payment_identifier import PaymentIdentifier
    from electrum.gui.qml.qewallet import QEWallet
    from electrum import util
    from tests.explain_next_helpers import bolt11
    loop, stop_loop, loop_thread = util.create_and_start_event_loop()

    def held_wallet(w):
        """the real QEWallet; its «Can send» is the amount the cell holds (`_held`), not the snapshot's, and its other
        Lightning figures differ from it (a subclass overriding the property breaks QML's reading of every QEAmount:
        measured)"""
        q = QEWallet(w)
        q._held = QEAmount(amount_sat=0, parent=q)
        def held(amount, figure, q=q):
            # only «Can send» is the held figure: the balance and «Can receive» differ from it (review 1, F3/R1), so a
            # page reading another Lightning figure than «Can send» shows and puts another number
            amount.copyFrom(q._held)
            if amount is q._lightningbalance:
                amount.satsInt = q._held.satsInt + 111_111
            elif amount is q._lightningcanreceive:
                amount.satsInt = q._held.satsInt + 222_222
            return amount
        q._money_figure = held
        # invoice-can-send (BR-286): what ONE channel can send, held too (None: not held, the wallet's figure)
        q._one_msat = None
        q.lightning_can_send_one_channel_msat = lambda q=q: q._one_msat
        return q

    wallet = restore_wallet_from_text__for_unittest(args['seed'], path=None, config=config)['wallet']
    wallet.db.put('stored_height', 1010)
    # a wallet without Lightning: the same seed, no lnworker (a Lightning invoice reaches its page with a fallback)
    plain = restore_wallet_from_text__for_unittest(args['seed'], path=None, config=config)['wallet']
    plain.db.put('stored_height', 1010)
    plain.lnworker = None
    wallets = {}
    held = {True: held_wallet(wallet), False: QEWallet(plain)}
    held[False]._held = QEAmount(amount_sat=0, parent=held[False])
    daemon = Daemon(held[True], fx)

    class PageParser(QEInvoiceParser):
        """the real parser"""
    invoice = PageParser()
    invoice.wallet = held[True]
else:
    wallets = {k: StubWallet(*v) for k, v in args['wallets'].items()}
    daemon = Daemon(wallets.get('a') or next(iter(wallets.values())), fx)

engine = QQmlEngine()
ctx = engine.rootContext()
keep = [AppController(), Network()]
for name, obj in (('Config', qeconfig), ('AppController', keep[0]), ('Daemon', daemon), ('Network', keep[1])):
    ctx.setContextProperty(name, obj)
ctx.setContextProperty('FixedFont', 'PT Mono')
if mode == 'invoice':
    ctx.setContextProperty('TheInvoice', invoice)
elif mode == 'lnurl':
    parsers = [Parser(d) for d in args['parsers']]
    for i, p in enumerate(parsers):
        ctx.setContextProperty('Parsers%d' % i, p)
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

def click(p):
    w.clear()
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(p[0]), round(p[1])))
    settle(0.3)
    return json.loads(w.calls())

def tap(name):
    p = json.loads(w.pointOf(name))
    if p is None:
        return None
    return click(p)

def st():
    return json.loads(w.state())

settle(0.6)
if mode == 'home':
    out['first'] = st()
    out['tapSend'] = tap('homePartSend')
    out['tapReceive'] = tap('homePartReceive')
    wallets['a']._send.satsInt = 1_000
    wallets['a']._recv.satsInt = 0
    out['silent'] = st()                    # (no event yet: the texts are the previous ones)
    wallets['a'].balanceChanged.emit()
    settle(0.3)
    out['changed'] = st()
    qeconfig.baseUnit = 'BTC'
    settle(0.3)
    out['btc'] = st()
    qeconfig.baseUnit = 'sat'
    daemon.swap(wallets['b'])
    settle(0.4)
    out['other'] = st()
elif mode == 'lnurl':
    out['jobs'] = []
    for i, job in enumerate(args['jobs']):
        if job.get('unit'):
            qeconfig.baseUnit = job['unit']
        wallets['a']._send.satsInt = job['N']
        wallets['a'].balanceChanged.emit()
        fx._on, fx._rate = job.get('fx', (False, False))
        fx.enabledUpdated.emit()
        w.openLnurl(i)
        settle(0.5)
        r = {'before': st()}
        if job.get('emit') is not None:   # a new figure WITH the wallet's balanceChanged: the line follows it
            wallets['a']._send.satsInt = job['emit']
            wallets['a'].balanceChanged.emit()
            settle(0.3)
            r['emitted'] = st()
        if job.get('focus'):
            w.focusField()
            settle(0.1)
        if job.get('silent') is not None:   # the figure changes, no event: the line still says the old one
            wallets['a']._send.satsInt = job['silent']
            r['silentState'] = st()
        if job.get('typed') is not None:   # BR-618 (fix round 1, review B F3): typed into the focused field, the badge
            w.focusField()
            settle(0.2)
            w.typeChars(job['typed'])
            settle(0.5)
            r['badge'] = json.loads(w.badgeIn())
            if job.get('shot'):   # (a temporary cell's picture of the window: a PNG, base64)
                from PyQt6.QtCore import QBuffer, QIODevice
                import base64
                buf = QBuffer()
                buf.open(QIODevice.OpenModeFlag.WriteOnly)
                w.grabWindow().save(buf, 'PNG')
                r['shot'] = base64.b64encode(bytes(buf.data())).decode()
            w.closeDialog()
            settle(0.4)
            out['jobs'].append(r)
            continue
        if job.get('geometry'):   # BR-619 (track amount-btc, B1): the two fields' places, no tap
            r['geometry'] = json.loads(w.widths())
            w.closeDialog()
            settle(0.4)
            out['jobs'].append(r)
            continue
        r['tap'] = tap(job.get('tap', 'amountLimitSend'))
        r['after'] = st()
        r['after']['valid'] = LNURL_PAYS[-1].amountValid   # BR-676: the page's object (the dialog's `valid` before)
        r['override'] = [parsers[i].amountOverride.satsInt, parsers[i].amountOverride.msatsInt]
        w.closeDialog()
        settle(0.4)
        qeconfig.baseUnit = 'sat'
        out['jobs'].append(r)
elif mode == 'receive':
    out['jobs'] = []
    for i, job in enumerate(args['jobs']):
        daemon.swap(wallets[job['wallet']])
        fx._on, fx._rate = job.get('fx', (False, False))
        fx.enabledUpdated.emit()
        print('stage open', job, file=sys.stderr, flush=True)
        w.openReceive()
        settle(0.5)
        print('stage opened', file=sys.stderr, flush=True)
        r = {'empty': st()}
        if job.get('emit') is not None:
            daemon.currentWallet._recv.satsInt = job['emit']
            daemon.currentWallet.balanceChanged.emit()
            settle(0.3)
            r['emitted'] = st()
        for amount in job.get('amounts', []):
            w.setAmount(amount)
            settle(0.2)
            r[amount] = st()
        # BR-618 (plan v2 W5, W5b): keys typed into the focused field (or a paste), then what the request is made of —
        # the dialog's `amount`, parsed as PaymentFlow.createRequest parses it (Config.unitsToSats), read while the
        # field still has the focus — and the dialog's amount for its lines and buttons (_amountSat)
        if job.get('typed') is not None or job.get('pasted') is not None:
            w.focusField()
            settle(0.1)
            if job.get('pasted') is not None:
                QGuiApplication.clipboard().setText(job['pasted'])
                w.pasteField()
            else:
                w.typeChars(job['typed'])
            settle(0.3)
            # (read before the parse below: every Config.unitsToSats deletes the object the field handed out)
            seen = dict(st(), requestText=w.requestAmount(), amountSat=w.amountSat())
            asked = qeconfig.unitsToSats(seen['requestText'])
            r['typed'] = dict(seen, request=[asked.satsInt, asked.msatsInt])
        for line in job.get('taps', []):
            w.focusField()
            settle(0.1)
            r['tap ' + line] = tap(line)
            r['after ' + line] = st()
        w.closeDialog()
        settle(0.4)
        out['jobs'].append(r)
elif mode == 'invoice':
    out['jobs'] = []
    from electrum.invoices import PR_INFLIGHT, PR_PAID
    from PyQt6.QtCore import QCoreApplication, QEvent
    for job in args['jobs']:
        qw = held[job.get('lightning', True)]
        qw._held.satsInt = job['N']
        qw._one_msat = job['one'] * 1000 if 'one' in job else None   # invoice-can-send (BR-286)
        daemon.swap(qw)
        invoice.wallet = qw
        fx._on, fx._rate = job.get('fx', (False, False))   # (review 1, F3/R2: the fiat line of the page)
        fx.enabledUpdated.emit()
        qeconfig.baseUnit = job.get('unit', 'sat')         # (review 1, N1: the page in BTC)
        if job.get('inflight'):
            qw.wallet.get_invoice_status = lambda inv: PR_INFLIGHT   # a payment of it is in flight
        elif job.get('paid'):
            qw.wallet.get_invoice_status = lambda inv: PR_PAID       # (review 1, N3) it is paid
        else:
            qw.wallet.__dict__.pop('get_invoice_status', None)
        # BR-562: an invoice that must expire ON the page is encoded here, right before it is shown (its date = now), so
        # its expiry runs from the show, not from whenever the scene reached this job
        text = job['text'] if 'text' in job else bolt11(amount_msat=None, expiry=job['make']['expiry'])
        invoice.fromResolvedPaymentIdentifier(PaymentIdentifier(qw.wallet, text))
        try:
            out.setdefault('stages', []).append('page %s %s %r' % (invoice.invoiceType, invoice.status, invoice.amount))
        except Exception as e:
            out.setdefault('stages', []).append('page error %r %s' % (e, traceback.format_exc()[-1500:]))
        w.showPage()
        settle(0.5)
        r = {'before': st()}
        if job.get('emit') is not None:
            qw._held.satsInt = job['emit']
            qw.balanceChanged.emit()
            settle(0.3)
            r['emitted'] = st()
        if job.get('wait'):   # the invoice expires on the page (its own status timer): waited for, at most `wait` s
            t0 = time.monotonic()
            # (the page learns it from the invoice's status timer, later than the status itself turns: waited for the
            # page's OTHER reader of that signal, its details row «Expires» turning «Expired» — never for the line under test)
            while w.statusStyle() != 'Expired' and time.monotonic() - t0 < job['wait']:
                settle(0.5)
            settle(0.3)
            r['waited'] = st()
        r['tap'] = tap(job.get('tap', 'amountLimitSend'))
        r['after'] = st()
        r['override'] = [invoice.amountOverride.satsInt, invoice.amountOverride.msatsInt]
        w.hidePage()
        settle(0.2)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        settle(0.1)
        out['jobs'].append(r)
elif mode == 'field':
    out['field'] = json.loads(w.measure())
out['pythonErrors'] = python_errors
out['qmlMessages'] = [m for m in qml_messages if 'pipewire' not in m][:40]
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

# QML helpers of every scene: the line of a name (its button, its text), the amount field of a dialog or a page
_HELPERS = r'''
    function plain(t) {
        return ('' + t).replace(/<[^>]*>/g, '').replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&')
    }
    function all(item, pred, acc) {
        if (!item)
            return acc
        if (pred(item))
            acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            all(kids[i], pred, acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            all(item.contentItem, pred, acc)
        return acc
    }
    function lineOf(root, name) {
        var b = find(root, name)
        if (!b)
            return null
        var t = find(b.contentItem, 'amountLimitText')
        var oc = find(b.contentItem, 'amountLimitOnchain')
        var ocText = oc ? all(oc, function(x) { return x.text !== undefined && x.font !== undefined }, []) : []
        return { shown: b.visible, enabled: b.enabled, text: plain(b.text), color: '' + t.color,
                 warn: Qt.colorEqual(t.color, m3.error), height: b.height,
                 onchain: oc ? oc.visible : false, onchainText: ocText.length ? ocText[0].text : '',
                 onchainIcon: oc && oc.children.length ? oc.children[0].iconName : '' }
    }
    function fieldOf(root) {
        var l = all(root, function(x) { return x.btcfield !== undefined && x.textAsSats !== undefined }, [])
        return l.length ? l[0] : null
    }
    function fieldState(f) {
        return { text: f.text, sats: f.textAsSats ? f.textAsSats.satsInt : null,
                 msats: f.textAsSats ? f.textAsSats.msatsInt : null, focus: f.btcfield.activeFocus }
    }
    function pointIn(root, name) {
        var b = find(root, name)
        if (!b || !b.visible)
            return 'null'
        return mid(b)
    }
'''


def _home_scene(width):
    return r'''
ApplicationWindow {
    id: app
    width: %d
    height: 800
    visible: true
    color: m3.surface
    readonly property var theInvoiceOrNull: null
''' % width + _COMMON + _HELPERS + r'''
    HomeTab { id: tab; anchors.fill: parent }
    function fitText(part, name) {
        var r = find(part, name)
        if (!r || !r.visible)
            return null
        var f = all(r, function(x) { return x.amountText !== undefined && x.amountRole !== undefined }, [])
        return f.length ? f[0].amountText : null
    }
    function partGeo(part) {
        var label = all(part, function(x) { return x.labelImplicitWidth !== undefined }, [])[0]
        var titleRow = label.parent
        var amount = all(part, function(x) { return x.amountRole === 'titleMedium' }, [])[0]
        return { titleY: titleRow.mapToItem(part, 0, 0).y, titleBottom: titleRow.mapToItem(part, 0, titleRow.height).y,
                 amountY: amount.mapToItem(part, 0, 0).y, x: part.mapToItem(null, 0, 0).x,
                 y: part.mapToItem(null, 0, 0).y, height: part.height, button: label.button.text }
    }
    function state() {
        var on = find(tab, 'homePartOnchain'), ln = find(tab, 'homePartLightning')
        return JSON.stringify({ send: fitText(ln, 'homePartSend'), receive: fitText(ln, 'homePartReceive'),
                                onSend: fitText(on, 'homePartSend'), onReceive: fitText(on, 'homePartReceive'),
                                icons: all(ln, function(x) { return x.iconName === 'north_east' || x.iconName === 'south_west' }, [])
                                    .map(function(x) { return [x.iconName, x.size, x.mono, Qt.colorEqual(x.color, m3.surfaceVariantOn)] }),
                                on: partGeo(on), ln: partGeo(ln), sideBySide: ln.x > on.x + on.width - 1 })
    }
    function pointOf(name) { return pointIn(find(tab, 'homePartLightning'), name) }
}
'''


_LNURL_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    readonly property var theInvoiceOrNull: null
''' + _COMMON + _HELPERS + r'''
    // BR-676: the LNURL-pay page (its object a stand-in over the stub parser, LnurlPayStub) in place of the window
    property var dlg: null
    Component { id: pageComponent; LnurlPayPage { } }
    function openLnurl(i) {
        dlg = pageComponent.createObject(app.contentItem, { pi: parsersList[i], width: app.width, height: app.height })
    }
    function closeDialog() { dlg.destroy(); dlg = null }
    function focusField() { fieldOf(dlg).btcfield.forceActiveFocus() }
    // BR-618 (fix round 1, review B F3): keys into the focused field (each through its validator), and the badge shown:
    // inside the field (its x and width in the field, the field's paddings and width, the typed length and font size)
    // or on the line under it
    function typeChars(t) {
        var b = fieldOf(dlg).btcfield
        b.remove(0, b.length)   // (the window fills its field with the minimum: emptied first, as a person would)
        for (var i = 0; i < t.length; i++) b.insert(b.cursorPosition, t[i])
    }
    function badgeIn() {
        var f = fieldOf(dlg), t = f.btcfield
        var a = find(f, 'amountBtcBadge'), b = find(f, 'amountBtcBadgeBelow')
        var where = a && a.visible ? 'in' : b && b.visible && b.parent.visible ? 'below' : null
        var it = where === 'in' ? a : b
        return JSON.stringify({ where: where, text: it ? it.text : null, x: a ? a.x : null, w: a ? a.width : null,
                                typed: t.text, len: t.length, px: t.font.pixelSize, lp: t.leftPadding,
                                rp: t.rightPadding, fieldW: t.width, code: Daemon.fx.fiatCurrency })
    }
    function state() {
        var f = fieldOf(dlg)
        return JSON.stringify({ send: lineOf(dlg, 'amountLimitSend'),
                                fiat: lineOf(dlg, 'amountLimitSendFiat'),
                                fiatRow: f.fiatVisible, field: fieldState(f), fieldShown: f.visible })
    }
    function pointOf(name) { return pointIn(dlg, name) }
    // BR-619 (track amount-btc, B1): both fields (window coordinates), their text areas and font, and whether each unit
    // stands below its field
    function widths() {
        var c = fieldOf(dlg)
        function box(fld) {
            var p = fld.mapToItem(null, 0, 0)
            var unit = null
            for (var i = 0; i < fld.parent.children.length; i++) {
                var k = fld.parent.children[i]
                if (k !== fld && k.text !== undefined && k.lineCount !== undefined) unit = k
            }
            var u = unit.mapToItem(null, 0, 0)
            return { x: p.x, y: p.y, w: fld.width, h: fld.height, inner: fld.width - fld.leftPadding - fld.rightPadding,
                     px: fld.font.pixelSize, unitBelow: u.y >= p.y + fld.height - 0.5, unitX: u.x, unitW: unit.width }
        }
        return JSON.stringify({ sat: box(c.btcfield), fiat: box(c.fiatfield), textScale: m3.textScale,
                                mirrored: c.LayoutMirroring.enabled === true })
    }
}
'''


_RECEIVE_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    readonly property var theInvoiceOrNull: null
''' + _COMMON + _HELPERS + r'''
    property var dlg: null
    Component { id: dialogComponent; ReceiveRequestDialog { } }
    function openReceive() {
        dlg = dialogComponent.createObject(app, { })
        dlg.open()
    }
    function closeDialog() { dlg.close(); dlg = null }
    function focusField() { fieldOf(dlg.contentItem).btcfield.forceActiveFocus() }
    function setAmount(t) { fieldOf(dlg.contentItem).text = t }
    // BR-618: keys into the focused field, a paste, the request's text (PaymentFlow reads `amount` on acceptance)
    function typeChars(t) {
        var b = fieldOf(dlg.contentItem).btcfield
        for (var i = 0; i < t.length; i++) b.insert(b.cursorPosition, t[i])
    }
    function pasteField() { fieldOf(dlg.contentItem).btcfield.paste() }
    function requestAmount() { return dlg.amount }
    function amountSat() { return dlg._amountSat }
    function state() {
        var f = fieldOf(dlg.contentItem)
        var ln = dlg.buttons[0]
        // (BR-618 fix round 2: «Onchain» too — the request a text that is no amount must not make)
        return JSON.stringify({ onchainButton: [dlg.buttons[1].text, dlg.buttons[1].enabled],
                                sat: lineOf(dlg.contentItem, 'amountLimitReceive'),
                                fiat: lineOf(dlg.contentItem, 'amountLimitReceiveFiat'), fiatRow: f.fiatVisible,
                                field: fieldState(f), lightningButton: [ln.text, ln.enabled] })
    }
    function pointOf(name) { return pointIn(dlg.contentItem, name) }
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
''' + _COMMON + _HELPERS + r'''
    property Item page: null
    Component { id: pageComponent; InvoicePage { } }
    function showPage() { page = pageComponent.createObject(app.contentItem, { invoice: TheInvoice, width: 360, height: 800 }) }
    function hidePage() { page.destroy(); page = null }
    function state() {
        var f = fieldOf(page)
        var old = all(page, function(x) { return x.headline === 'Can send' }, [])
        return JSON.stringify({ send: lineOf(page, 'amountLimitSend'), fiat: lineOf(page, 'amountLimitSendFiat'),
                                fiatRow: f ? f.fiatVisible : null,
                                field: f ? fieldState(f) : null, editor: f ? f.parent.visible && f.parent.enabled : false,
                                oldRow: old.length ? old[0].visible : null, status: TheInvoice.status,
                                oldText: old.length ? plain(old[0].supporting) : null,
                                style: statusStyle() })
    }
    function pointOf(name) { return pointIn(page, name) }
    function statusStyle() {   // the headline of the details row of the expiry: 'Expires' / 'Expired'
        var l = all(page, function(x) { return x.headline === 'Expires' || x.headline === 'Expired' }, [])
        return l.length ? l[0].headline : ''
    }
}
'''


_FIELD_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 1200
    visible: true
    color: m3.surface
    readonly property var theInvoiceOrNull: null
''' + _COMMON + r'''
    Column {
        x: 16
        width: 328
        spacing: 24
        ColumnLayout { width: parent.width
            M3AmountField { id: bare; Layout.fillWidth: true; text: '1500000' } }
        ColumnLayout { width: parent.width
            M3AmountField { id: slotted; Layout.fillWidth: true; text: '1500000'
                SLOTS } }
    }
    function measure() {
        return JSON.stringify({ bare: bare.implicitHeight, slotted: slotted.implicitHeight, fiat: Daemon.fx.enabled })
    }
}
'''
# the slots given but not shown (this tree); on the base the second field is built without them (no such property)
_SLOTS = ('below: [ Rectangle { implicitHeight: 48; Layout.fillWidth: true } ]\n'
          '                fiatBelow: [ Rectangle { implicitHeight: 48; Layout.fillWidth: true } ]')


def _run(mode, scene, *, setting=100, system=1.0, fx=(False, False), wallets=None, jobs=None, parsers=None,
         timeout=900, language=None, currency='EUR'):
    tmp = tempfile.mkdtemp(prefix='amounts-tile-')
    try:
        if mode == 'lnurl':   # (the parsers are context objects of the driver, named in the scene by a list)
            scene = scene.replace('parsersList[i]', '[%s][i]' % ', '.join('Parsers%d' % i for i in range(len(parsers))))
        a = dict(mode=mode, setting=setting, system=system, fx=list(fx), wallets=wallets or {'a': [0, 0, True]},
                 jobs=jobs or [], parsers=parsers or [], m3=M3, scene=scene, tmp=tmp, seed=SEED, language=language,
                 currency=currency)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        try:
            proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, json.dumps(a)], capture_output=True,
                                  text=True, env=env, timeout=timeout, cwd=ROOT)
        except subprocess.TimeoutExpired as e:
            err = e.stderr.decode(errors='replace') if isinstance(e.stderr, bytes) else (e.stderr or '')
            err = '\n'.join(x for x in err.splitlines() if ' | D | ' not in x and ' | I | ' not in x)
            raise AssertionError('driver timed out: ' + err[-6000:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        err = '\n'.join(x for x in proc.stderr.splitlines() if ' | D | ' not in x and ' | I | ' not in x)
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {err[-6000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'] + '\n' + proc.stderr[-3000:])
    return out


def digits(text):
    return re.sub(r'\D', '', text or '')


LIGHTNING = ['explainMoney', 'lightning', False, None, None]
CAN_RECEIVE = ['explainMoney', 'canReceive', False, None, None]


class TestTile(unittest.TestCase):
    """C1, C2, E2, N7 — the real HomeTab, 360 dp at 100 % (side by side) and 150 % (one column), 411 dp at 150 %"""

    @classmethod
    def setUpClass(cls):
        wallets = {'a': [673_287, 350_000, True], 'b': [12_345, 0, True]}
        cls.runs = {k: _run('home', _home_scene(k[0]), setting=k[1], wallets=wallets)
                    for k in ((360, 100), (360, 150), (411, 150))}
        print('TILE', json.dumps({str(k): v for k, v in cls.runs.items()}))

    def test_c1_the_two_figures_and_their_refresh(self):
        for k, r in self.runs.items():
            with self.subTest(run=k):
                self.assertEqual([], r['pythonErrors'])
                f = r['first']
                self.assertEqual(('673287', '350000'), (digits(f['send']), digits(f['receive'])))
                self.assertEqual((None, None), (f['onSend'], f['onReceive']))   # the on-chain part: no rows
                # no event: as before; balanceChanged: the new figures, 0 shown as 0
                self.assertEqual(('673287', '350000'), (digits(r['silent']['send']), digits(r['silent']['receive'])))
                self.assertEqual(('1000', '0'), (digits(r['changed']['send']), digits(r['changed']['receive'])))
                # BTC: 1 000 sat = 0.00 001 000 BTC
                self.assertEqual(('000001000', '0'), (digits(r['btc']['send']), digits(r['btc']['receive'])))
                # walletLoaded with another wallet: its figures
                self.assertEqual(('12345', '0'), (digits(r['other']['send']), digits(r['other']['receive'])))

    def test_c1_icons_one_colour(self):
        for k, r in self.runs.items():
            with self.subTest(run=k):
                self.assertEqual([['north_east', 16, True, True], ['south_west', 16, True, True]], r['first']['icons'])

    def test_c1_one_tap_target(self):
        for k, r in self.runs.items():
            with self.subTest(run=k):
                self.assertEqual([LIGHTNING], r['tapSend'])
                self.assertEqual([LIGHTNING], r['tapReceive'])

    def test_n7_the_words_in_the_button_text(self):
        r = self.runs[(360, 100)]
        self.assertEqual('Lightning, Can send: 673 287 sat, Can receive: 350 000 sat',
                         r['first']['ln']['button'].replace(' ', ' '))
        self.assertEqual('On-chain', r['first']['on']['button'])

    def test_e2_equal_heights_content_at_the_top(self):
        r = self.runs[(360, 100)]['first']
        self.assertTrue(r['sideBySide'])
        self.assertAlmostEqual(r['on']['height'], r['ln']['height'], delta=0.5)
        for name in ('on', 'ln'):
            with self.subTest(part=name):
                g = r[name]
                self.assertAlmostEqual(12, g['titleY'], delta=1)            # the part's margin
                self.assertAlmostEqual(g['titleBottom'], g['amountY'], delta=1)   # the amount right under its title
        # one column: each its own height (the on-chain part shorter: no rows)
        r150 = self.runs[(360, 150)]['first']
        self.assertFalse(r150['sideBySide'])
        self.assertLess(r150['on']['height'], r150['ln']['height'])
        self.assertTrue(self.runs[(411, 150)]['first']['sideBySide'])


class TestLnurlLine(unittest.TestCase):
    """C5, C7-C10, N4, T1, T2, T4-T6 — the real LnurlPayPage (BR-676); its object, the parser and the wallet stubs
    (literals by hand)"""

    JOBS = [
        # name, lnurl (min, max), job
        ('ok', (1_000, 2_000_000), dict(N=673_287)),
        ('clamp', (1_000, 500_000), dict(N=900_000)),
        ('zero', (1_000, 2_000_000), dict(N=0)),
        ('belowMin', (1_000_000, 2_000_000), dict(N=673_287)),
        ('maxBelowMin', (5_000, 1_000), dict(N=673_287)),
        ('fixed', (21_000, 21_000), dict(N=673_287)),
        ('fiat', (1_000, 2_000_000), dict(N=673_287, fx=(True, True), tap='amountLimitSendFiat')),
        ('noRate', (1_000, 2_000_000), dict(N=673_287, fx=(True, False))),
        ('focused', (1_000, 2_000_000), dict(N=673_287, focus=True)),
        ('silent', (1_000, 2_000_000), dict(N=673_287, silent=400_000)),
        ('btc', (1_000, 2_000_000), dict(N=673_287, unit='BTC')),
        ('refresh', (1_000, 2_000_000), dict(N=673_287, emit=1_000, fx=(True, True))),
        # (review 1, F2: a maximum / a «Can send» above a QML int's range)
        ('maxAbove', (1_000, 3_000_000_000), dict(N=673_287)),
        ('maxHuge', (1_000, 2_100_000_000_000_000), dict(N=673_287)),
        ('nAbove', (1_000, 4_000_000_000), dict(N=3_000_000_000)),
    ]

    @classmethod
    def setUpClass(cls):
        parsers = [dict(min_sendable_sat=lo, max_sendable_sat=hi, comment_allowed=0, domain='coffee.example',
                        metadata_plaintext='Coffee', callback_url='https://coffee.example/cb')
                   for _n, (lo, hi), _j in cls.JOBS]
        out = _run('lnurl', _LNURL_SCENE, wallets={'a': [0, 0, True]}, jobs=[j for _n, _l, j in cls.JOBS],
                   parsers=parsers)
        cls.errors = out['pythonErrors']
        cls.jobs = {n: r for (n, _l, _j), r in zip(cls.JOBS, out['jobs'])}
        print('LNURL', json.dumps(out))

    def test_no_python_errors(self):
        self.assertEqual([], self.errors)

    def test_c5_the_line(self):
        r = self.jobs['ok']['before']
        self.assertEqual((True, True, 'Can send: 673 287 sat'), (r['send']['shown'], r['send']['enabled'], r['send']['text']))
        self.assertGreaterEqual(r['send']['height'], 48)
        self.assertEqual((False, False), (r['send']['warn'], r['send']['onchain']))
        self.assertEqual((False, False), (r['fiatRow'], r['fiat']['shown']))   # fiat off: no fiat line

    def test_c8_a_tap_puts_n(self):
        r = self.jobs['ok']
        self.assertEqual('1000', digits(r['before']['field']['text']))   # the dialog's prefill: the minimum
        self.assertEqual([], r['tap'])                                   # (nothing else is called)
        self.assertEqual((673_287, 673_287_000), (r['after']['field']['sats'], r['after']['field']['msats']))
        self.assertEqual([673_287, 673_287_000], r['override'])
        self.assertTrue(r['after']['valid'])

    def test_t2_clamped_to_the_maximum(self):
        r = self.jobs['clamp']
        self.assertEqual('Can send: 900 000 sat', r['before']['send']['text'])
        self.assertEqual(500_000, r['after']['field']['sats'])
        self.assertEqual([500_000, 500_000_000], r['override'])

    def test_t3_not_tappable(self):
        for name, shown_text in (('zero', 'Can send: 0 sat'), ('belowMin', 'Can send: 673 287 sat'),
                                 ('maxBelowMin', 'Can send: 673 287 sat')):
            with self.subTest(job=name):
                r = self.jobs[name]
                self.assertEqual((True, False, shown_text),
                                 (r['before']['send']['shown'], r['before']['send']['enabled'], r['before']['send']['text']))
                self.assertEqual(r['before']['field']['sats'], r['after']['field']['sats'])   # the prefill kept

    def test_t3_fixed_amount_no_line(self):
        # BR-676: the page shows a fixed amount as its read-only row «Amount to send», not in the field
        r = self.jobs['fixed']
        self.assertFalse(r['before']['send']['shown'])
        self.assertIsNone(r['tap'])
        self.assertFalse(r['after']['fieldShown'])

    def test_c7_t6_fiat_line_and_its_tap(self):
        r = self.jobs['fiat']
        self.assertEqual((True, True, '≈ 67.33 EUR'),
                         (r['before']['fiat']['shown'], r['before']['fiat']['enabled'], r['before']['fiat']['text']))
        self.assertEqual(673_287, r['after']['field']['sats'])   # the same sat, not a fiat-derived amount
        n = self.jobs['noRate']['before']
        self.assertEqual((True, False), (n['fiatRow'], n['fiat']['shown']))   # fiat on, no rate: no fiat line

    def test_t5_a_focused_field_keeps_its_focus(self):
        r = self.jobs['focused']
        self.assertEqual((673_287, True), (r['after']['field']['sats'], r['after']['field']['focus']))

    def test_t1_read_at_the_tap(self):
        r = self.jobs['silent']
        self.assertEqual('Can send: 673 287 sat', r['silentState']['send']['text'])   # not refreshed yet
        self.assertEqual(400_000, r['after']['field']['sats'])                          # the wallet's figure now

    def test_s8_follows_balance_changed(self):
        r = self.jobs['refresh']
        self.assertEqual(('Can send: 673 287 sat', '\u2248 67.33 EUR'), (r['before']['send']['text'], r['before']['fiat']['text']))
        self.assertEqual(('Can send: 1 000 sat', '\u2248 0.10 EUR'), (r['emitted']['send']['text'], r['emitted']['fiat']['text']))

    def test_t4_btc_exact(self):
        r = self.jobs['btc']
        self.assertEqual('Can send: 0.00 673 287 BTC', r['before']['send']['text'])
        self.assertEqual((673_287, 673_287_000), (r['after']['field']['sats'], r['after']['field']['msats']))

    def test_f2_above_the_int_range(self):
        # review 1 (F2): a maximum of 30 BTC, of 21 000 000 BTC, and N = 30 BTC under a maximum of 40 BTC; by hand
        # v = min(N, max) = 673 287, 673 287, 3 000 000 000 sat, each >= the minimum 1 000: tappable, the tap puts v
        for name, v in (('maxAbove', 673_287), ('maxHuge', 673_287), ('nAbove', 3_000_000_000)):
            with self.subTest(job=name):
                r = self.jobs[name]
                self.assertEqual((True, True), (r['before']['send']['shown'], r['before']['send']['enabled']))
                self.assertEqual((v, v * 1000), (r['after']['field']['sats'], r['after']['field']['msats']))
                self.assertEqual([v, v * 1000], r['override'])
                self.assertTrue(r['after']['valid'])


class TestInvoiceLine(unittest.TestCase):
    """C5, C8, C10, E3, E6, N6 and the checker's predicted break — the real InvoicePage over a real QEInvoiceParser and
    QEWallet (its «Can send» held by the cell, its balance and «Can receive» held at other figures: a page reading
    another figure shows and puts another number — review 1, F3); the fiat line with and without a rate (F3), the page
    in BTC (N1), «Can send» above a QML int's range (F2), a paid invoice (N3)"""

    @classmethod
    def setUpClass(cls):
        from ..explain_next_helpers import bolt11, outside_address
        from electrum import constants
        saved = constants.net
        constants.BitcoinTestnet.set_as_network()
        try:
            no_amount = bolt11(amount_msat=None)
            with_amount = bolt11(amount_msat=500_000_000)
            addr = outside_address()
            with_fallback = bolt11(amount_msat=None, fallback=addr)   # reaches the page of a wallet without Lightning
            # invoice-can-send (BR-286): invoices without the MPP bit
            no_amount_one = bolt11(amount_msat=None, mpp=False)
            with_amount_one = bolt11(amount_msat=50_000_000, mpp=False)
        finally:
            constants.net = saved
        cls.JOBS = [('ln', dict(text=no_amount, N=673_287)),
                    ('fixed', dict(text=with_amount, N=673_287)),
                    ('onchain', dict(text=addr, N=673_287)),            # the predicted break: no Lightning line here
                    ('noLightning', dict(text=with_fallback, N=673_287, lightning=False)),
                    ('zero', dict(text=no_amount, N=0)),
                    ('inflight', dict(text=no_amount, N=673_287, inflight=True)),
                    ('expiring', dict(make=dict(expiry=25), N=673_287, wait=40)),   # BR-562: encoded at the show
                    ('refresh', dict(text=no_amount, N=673_287, emit=2_000)),
                    # review 1: the fiat line (F3), the page in BTC (N1), above a QML int's range (F2), paid (N3)
                    ('fiat', dict(text=no_amount, N=673_287, fx=(True, True), tap='amountLimitSendFiat')),
                    ('noRate', dict(text=no_amount, N=673_287, fx=(True, False))),
                    ('btc', dict(text=no_amount, N=673_287, unit='BTC')),
                    ('btcAbove', dict(text=no_amount, N=3_000_000_000, unit='BTC')),
                    ('paid', dict(text=no_amount, N=673_287, paid=True)),
                    # invoice-can-send (BR-286, plan v2 D3, Q1): the wallet can send 110 000, one channel 60 000
                    ('lnOne', dict(text=no_amount_one, N=110_000, one=60_000)),
                    ('fixedOne', dict(text=with_amount_one, N=110_000, one=60_000)),
                    ('lnSplit', dict(text=no_amount, N=110_000, one=60_000))]
        out = _run('invoice', _INVOICE_SCENE, jobs=[j for _n, j in cls.JOBS], timeout=int(os.environ.get('TILE_TIMEOUT', '600')))
        cls.errors = out['pythonErrors']
        cls.jobs = {n: r for (n, _j), r in zip(cls.JOBS, out['jobs'])}
        print('INVOICE', json.dumps(out))

    def test_c5_c8_the_line_its_tap_and_the_old_row(self):
        r = self.jobs['ln']
        self.assertEqual((True, True, 'Can send: 673 287 sat'),
                         (r['before']['send']['shown'], r['before']['send']['enabled'], r['before']['send']['text']))
        self.assertFalse(r['before']['oldRow'])      # hidden while the line says it
        self.assertEqual([], r['tap'])
        self.assertEqual((673_287, 673_287_000), (r['after']['field']['sats'], r['after']['field']['msats']))
        self.assertEqual([673_287, 673_287_000], r['override'])

    def test_e3_no_line_with_an_amount_on_chain_or_without_lightning(self):
        r = self.jobs['fixed']['before']
        self.assertEqual((False, True), (r['send']['shown'], r['oldRow']))   # an amount: no line, the old row shown
        for name in ('onchain', 'noLightning'):
            with self.subTest(job=name):
                j = self.jobs[name]
                self.assertFalse(j['before']['send']['shown'])
                self.assertIsNone(j['tap'])
                self.assertEqual(j['before']['field']['text'], j['after']['field']['text'])   # the field unchanged

    def test_n6_t3_disabled(self):
        for name in ('zero', 'inflight'):
            with self.subTest(job=name):
                r = self.jobs[name]
                self.assertEqual((True, False), (r['before']['send']['shown'], r['before']['send']['enabled']))
                self.assertEqual(r['before']['field']['text'], r['after']['field']['text'])

    def test_s8_follows_balance_changed(self):
        r = self.jobs['refresh']
        self.assertEqual(('Can send: 673 287 sat', 'Can send: 2 000 sat'),
                         (r['before']['send']['text'], r['emitted']['send']['text']))

    def test_no_python_errors(self):
        self.assertEqual([], self.errors)

    def test_c7_t6_fiat_line_and_its_tap(self):
        # review 1 (F3/R2): «≈ N EUR» under the fiat amount with fiat on and a rate (the stub: 1 sat = 0.0001 EUR, by
        # hand), its tap puts N sat; fiat on without a rate: the fiat row, no fiat line
        r = self.jobs['fiat']
        self.assertEqual((True, True, '≈ 67.33 EUR'),
                         (r['before']['fiat']['shown'], r['before']['fiat']['enabled'], r['before']['fiat']['text']))
        self.assertEqual([], r['tap'])
        self.assertEqual((673_287, 673_287_000), (r['after']['field']['sats'], r['after']['field']['msats']))
        self.assertEqual([673_287, 673_287_000], r['override'])
        n = self.jobs['noRate']['before']
        self.assertEqual((True, True, False), (n['send']['shown'], n['fiatRow'], n['fiat']['shown']))

    def test_n1_btc_exact(self):
        # review 1 (N1): the page in BTC, msat precision (a Lightning invoice): 673 287 sat = 0.00 673 287 BTC by hand
        r = self.jobs['btc']
        self.assertEqual('Can send: 0.00 673 287 BTC', r['before']['send']['text'])
        self.assertEqual((673_287, 673_287_000), (r['after']['field']['sats'], r['after']['field']['msats']))
        self.assertEqual([673_287, 673_287_000], r['override'])

    def test_f2_above_the_int_range(self):
        # review 1 (F2): «Can send» = 30 BTC (3 000 000 000 sat, above a QML int's range), in BTC: tappable, the tap
        # puts it exactly
        r = self.jobs['btcAbove']
        self.assertEqual((True, True), (r['before']['send']['shown'], r['before']['send']['enabled']))
        self.assertEqual((3_000_000_000, 3_000_000_000_000),
                         (r['after']['field']['sats'], r['after']['field']['msats']))
        self.assertEqual([3_000_000_000, 3_000_000_000_000], r['override'])

    def test_n3_paid_disabled(self):
        # review 1 (N3): a paid invoice without amount (PR_PAID = 3, electrum/invoices.py): the line stays, disabled;
        # a tap changes nothing
        r = self.jobs['paid']
        self.assertEqual(3, r['before']['status'])
        self.assertEqual((True, False, 'Can send: 673 287 sat'),
                         (r['before']['send']['shown'], r['before']['send']['enabled'], r['before']['send']['text']))
        self.assertEqual(r['before']['field']['text'], r['after']['field']['text'])

    def test_t3_expired_on_the_page(self):
        r = self.jobs['expiring']
        # PR_UNPAID = 0, PR_EXPIRED = 1 (electrum/invoices.py): unpaid when shown, expired on the page
        self.assertEqual((0, 1), (r['before']['status'], r['waited']['status']))
        self.assertEqual(('Expires', 'Expired'), (r['before']['style'], r['waited']['style']))   # the page knows it
        self.assertEqual((True, True), (r['before']['send']['shown'], r['before']['send']['enabled']))
        self.assertEqual((True, False), (r['waited']['send']['shown'], r['waited']['send']['enabled']))
        self.assertEqual(r['waited']['field']['text'], r['after']['field']['text'])


    def test_br286_one_channel_for_an_invoice_that_cannot_be_split(self):
        """invoice-can-send (BR-286, plan v2 D3, Q1): an invoice without the MPP bit — the line, its tap and the
        fixed-amount row take what one channel can send; an MPP invoice keeps the wallet's figure"""
        # (one subTest per assertion: each is shown red on its own when its expectation is flipped)
        r = self.jobs['lnOne']
        with self.subTest('line'):
            self.assertEqual((True, True, 'Can send: 60 000 sat'),
                             (r['before']['send']['shown'], r['before']['send']['enabled'], r['before']['send']['text']))
        with self.subTest('tap'):
            self.assertEqual([60_000, 60_000_000], r['override'])
        f = self.jobs['fixedOne']['before']
        with self.subTest('row'):
            self.assertEqual((False, True, '60 000 sat'),
                             (f['send']['shown'], f['oldRow'], f['oldText'].replace('\u00a0', ' ')))
        r = self.jobs['lnSplit']
        with self.subTest('mpp line'):
            self.assertEqual('Can send: 110 000 sat', r['before']['send']['text'])
        with self.subTest('mpp tap'):
            self.assertEqual([110_000, 110_000_000], r['override'])
        f = self.jobs['fixed']['before']
        with self.subTest('mpp row'):
            self.assertEqual('673 287 sat', f['oldText'].replace('\u00a0', ' '))


class TestReceiveTakesBitcoins(unittest.TestCase):
    """BR-618 (track amount-btc, plan v2 W5, W5b, N6): the real ReceiveRequestDialog, ru and en — bitcoins typed or
    pasted into the sat field: the request is made of 150 000 sat (by hand: 0,0015 BTC), read while the field still has
    the focus; the dialog's own amount (its lines, «Lightning», the just-in-time branch) is the same"""

    @classmethod
    def setUpClass(cls):
        wallets = {'ln': [0, 350_000, True]}
        cls.runs = {}
        for lang, jobs in (('ru_RU', [dict(wallet='ln', typed='0,0015'), dict(wallet='ln', pasted='0,0015\n'),
                                      dict(wallet='ln', typed='1,500')]),
                           ('en_UK', [dict(wallet='ln', typed='0.0015'), dict(wallet='ln', pasted='0.0015\n')])):
            cls.runs[lang] = _run('receive', _RECEIVE_SCENE, wallets=wallets, jobs=jobs, language=lang)['jobs']

    def test_w5_the_request_is_the_bitcoins(self):
        for lang, i, text in (('ru_RU', 0, 'typed'), ('ru_RU', 1, 'pasted'), ('en_UK', 0, 'typed'),
                              ('en_UK', 1, 'pasted')):
            with self.subTest(language=lang, how=text):
                t = self.runs[lang][i]['typed']
                self.assertEqual(('150000', [150_000, 150_000_000], 150_000),
                                 (t['requestText'], t['request'], t['amountSat']))

    def test_w5b_the_lines_read_the_same_amount(self):
        t = self.runs['ru_RU'][0]['typed']
        self.assertEqual(['Lightning', True], t['lightningButton'])   # 150 000 <= «Can receive» 350 000
        # N6: «1,500» on ru is 1,5 BTC — above «Can receive»: the line warns, Lightning off
        big = self.runs['ru_RU'][2]['typed']
        self.assertEqual(('150000000', 150_000_000, True, ['Lightning', False]),
                         (big['requestText'], big['amountSat'], big['sat']['warn'], big['lightningButton']))


class TestReceiveALeadingZero(unittest.TestCase):
    """BR-618 (fix round 2, review B N3 — the coordinator's decision): the real ReceiveRequestDialog, ru and en —
    «00015» typed into the sat field (a leading zero before another digit) stays in the field and is no amount: the
    request's text parses to no amount and neither «Lightning» nor «Onchain» makes a request (a request without an
    amount is a request for ANY amount); the field left empty makes one, as before"""

    @classmethod
    def setUpClass(cls):
        wallets = {'ln': [0, 350_000, True]}
        cls.runs = {lang: _run('receive', _RECEIVE_SCENE, wallets=wallets, language=lang,
                               jobs=[dict(wallet='ln', typed='00015'), dict(wallet='ln', typed='')])['jobs']
                    for lang in ('ru_RU', 'en_UK')}

    def test_no_request_of_a_text_that_is_no_amount(self):
        for lang, runs in self.runs.items():
            t = runs[0]['typed']
            with self.subTest(language=lang):
                self.assertEqual(('00015', '00015', [0, 0], 0, ['Lightning', False], ['Onchain', False]),
                                 (t['field']['text'], t['requestText'], t['request'], t['amountSat'],
                                  t['lightningButton'], t['onchainButton']), t)

    def test_an_empty_field_still_asks_for_any_amount(self):
        for lang, runs in self.runs.items():
            t = runs[1]['typed']
            with self.subTest(language=lang):
                self.assertEqual(('', '', [0, 0], ['Lightning', True], ['Onchain', True]),
                                 (t['field']['text'], t['requestText'], t['request'], t['lightningButton'],
                                  t['onchainButton']), t)


class TestReceiveLines(unittest.TestCase):
    """C6, C13, F3, E4 — the real ReceiveRequestDialog over a stub wallet (literals by hand)"""

    @classmethod
    def setUpClass(cls):
        wallets = {'ln': [0, 350_000, True], 'zero': [0, 0, True], 'onchain': [0, 0, False],
                   'refresh': [0, 350_000, True], 'oneBtc': [0, 100_000_000, True],
                   'fiftyBtc': [0, 5_000_000_000, True]}
        cls.JOBS = [('ln', dict(wallet='ln', amounts=['350000', '350001'])),
                    ('fiat', dict(wallet='ln', fx=(True, True), taps=['amountLimitReceive', 'amountLimitReceiveFiat'])),
                    ('zero', dict(wallet='zero')),
                    ('onchain', dict(wallet='onchain')),
                    ('refresh', dict(wallet='refresh', emit=120_000, amounts=['200000'])),
                    # review 1: fiat on without a rate (N2); amounts above a QML int's range (F1)
                    ('noRate', dict(wallet='ln', fx=(True, False))),
                    ('oneBtc', dict(wallet='oneBtc', amounts=['150000000', '3000000000', '4300000000'])),
                    ('fiftyBtc', dict(wallet='fiftyBtc', amounts=['5000000000', '5000000001']))]
        out = _run('receive', _RECEIVE_SCENE, wallets=wallets, jobs=[j for _n, j in cls.JOBS])
        cls.errors = out['pythonErrors']
        cls.jobs = {n: r for (n, _j), r in zip(cls.JOBS, out['jobs'])}
        print('RECEIVE', json.dumps(out))

    def test_c6_the_lines(self):
        r = self.jobs['fiat']['empty']
        self.assertEqual((True, 'Can receive: 350 000 sat', True, 'link', '∞'),
                         (r['sat']['shown'], r['sat']['text'], r['sat']['onchain'], r['sat']['onchainIcon'],
                          r['sat']['onchainText']))
        self.assertEqual((True, '≈ 35.00 EUR', True, '∞'),
                         (r['fiat']['shown'], r['fiat']['text'], r['fiat']['onchain'], r['fiat']['onchainText']))
        self.assertFalse(self.jobs['ln']['empty']['fiat']['shown'])   # fiat off: no fiat line

    def test_f3_red_above_n_and_the_lightning_button(self):
        r = self.jobs['ln']
        self.assertEqual((False, ['Lightning', True]), (r['350000']['sat']['warn'], r['350000']['lightningButton']))
        self.assertEqual((True, ['Lightning', False]), (r['350001']['sat']['warn'], r['350001']['lightningButton']))
        # N = 0 and no amount: Lightning off as before (F3 keeps N > 0)
        self.assertEqual(['Lightning', False], self.jobs['zero']['empty']['lightningButton'])

    def test_c13_a_tap_opens_can_receive_once(self):
        r = self.jobs['fiat']
        for line in ('amountLimitReceive', 'amountLimitReceiveFiat'):
            with self.subTest(line=line):
                self.assertEqual([CAN_RECEIVE], r['tap ' + line])
                self.assertEqual(r['empty']['field']['text'], r['after ' + line]['field']['text'])   # no substitution
                self.assertFalse(r['after ' + line]['field']['focus'])   # E4: the field gave up its focus first

    def test_s9_follows_balance_changed(self):
        r = self.jobs['refresh']
        self.assertEqual(('Can receive: 350 000 sat', 'Can receive: 120 000 sat'),
                         (r['empty']['sat']['text'], r['emitted']['sat']['text']))
        # 200 000 above the new 120 000: red, the Lightning button off
        self.assertEqual((True, ['Lightning', False]), (r['200000']['sat']['warn'], r['200000']['lightningButton']))

    def test_no_line_without_lightning(self):
        r = self.jobs['onchain']['empty']
        self.assertEqual((False, False), (r['sat']['shown'], r['fiat']['shown']))

    def test_n2_fiat_on_no_rate(self):
        # review 1 (N2): fiat on, no rate — the sat line and the fiat row, no fiat line
        r = self.jobs['noRate']['empty']
        self.assertEqual((True, 'Can receive: 350 000 sat', True, False),
                         (r['sat']['shown'], r['sat']['text'], r['fiatRow'], r['fiat']['shown']))

    def test_f1_above_the_int_range(self):
        # review 1 (F1): amounts above a QML int's range. The core's rule by hand (wallet.py: on the channels iff N > 0
        # and amount <= N; the stub gets no just-in-time channel): N = 1 BTC takes none of 1.5 / 30 / 43 BTC; N = 50 BTC
        # takes 50 BTC, not 50 BTC + 1 sat. Taken: grey and the Lightning button on; not taken: red and the button off
        for job, amount, taken in (('oneBtc', '150000000', False), ('oneBtc', '3000000000', False),
                                   ('oneBtc', '4300000000', False), ('fiftyBtc', '5000000000', True),
                                   ('fiftyBtc', '5000000001', False)):
            with self.subTest(job=job, amount=amount):
                s = self.jobs[job][amount]
                self.assertEqual(int(amount), s['field']['sats'])   # the field holds the amount typed
                self.assertEqual((not taken, ['Lightning', taken]), (s['sat']['warn'], s['lightningButton']))

    def test_no_python_errors(self):
        self.assertEqual([], self.errors)


class TestFieldUnchanged(unittest.TestCase):
    """C11, L2 — a bare M3AmountField and one with slots not shown, at 100 % and 150 %, fiat on and off: as tall as
    each other and as the bare field on the base (the literals: this scene measured on 3f681455a)"""

    # (setting, fiat) -> the bare field's implicitHeight, this scene without slots measured on 67dfb1aab (code 3f681455a)
    BASE = {(100, False): 56, (100, True): 120, (150, False): 56, (150, True): 120}

    def test_c11(self):
        for (setting, fiat), base in sorted(self.BASE.items()):
            with self.subTest(setting=setting, fiat=fiat):
                m = _run('field', _FIELD_SCENE.replace('SLOTS', _SLOTS), setting=setting, fx=(fiat, fiat))['field']
                self.assertEqual((base, base), (m['bare'], m['slotted']))


class TestTileRowsWhole(_WholeTexts, _Breaks):
    """linter (HomeBalancePart and HomeFitAmount cut out of HomeTab.qml as text, as test_qml_amounts_never_cut): C12, E1,
    E7 — the rows of the Lightning part in a block of their own; every text of the part inside the PART's inner edges
    (its 12 dp margin), whole, wrapped only between groups (R-1)"""

    RUNS = ((360, 100, 1.0), (360, 100, 1.2), (360, 150, 1.0), (411, 150, 1.0), (592, 150, 1.0), (360, 200, 1.0))
    AMOUNTS = (('99 999 999', 'sat'), ('0.99 999 999', 'BTC'))

    def test_c12(self):
        """linter"""
        blocks = _component('HomeTab.qml', 'HomeFitAmount') + '\n' + _component('HomeTab.qml', 'HomeBalancePart')
        two = 0
        for width, setting, phone in self.RUNS:
            grid = width - 2 * 16 - 2 * 24   # the card's content: the page margin, the card's padding
            qml = _TILE_SCENE % dict(width=width, grid=grid, blocks=blocks)
            for amount, unit in self.AMOUNTS:
                out = never_cut_scene('amounts-tile-rows-%d' % width, qml, setting, phone, amount, unit)
                with self.subTest(width=width, setting=setting, phone=phone, unit=unit):
                    parts = out['parts']
                    two += parts['columns'] == 2
                    for name in ('on', 'ln'):
                        p = parts[name]
                        for b in p['boxes']:
                            self.assertFalse(b['truncated'], (name, b))
                            self.assertGreaterEqual(b['x'], p['x'] + 12 - 0.5, (name, b))
                            self.assertLessEqual(b['x'] + b['w'], p['x'] + p['w'] - 12 + 0.5, (name, b))
                    texts = [b['text'] for b in parts['ln']['boxes']]
                    # the rows are there: the figure (or its digits and the unit apart) twice more than the balance
                    self.assertGreaterEqual(sum(1 for t in texts if digits(t)), 3, texts)
                    self.assert_breaks_between_groups((width, setting, phone), parts['ln']['boxes'],
                                                      {amount, unit, amount + ' ' + unit})
        self.assertGreaterEqual(two, 4)   # side by side above 100 % too (411 / 592 dp at 150 %)


_TILE_SCENE = r'''
ApplicationWindow {
    id: app
    width: %(width)d
    height: 1600
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    readonly property var amt: ({ satsInt: 150000000, msatsInt: 0, isEmpty: false, isMax: false })
%(blocks)s
    GridLayout {
        id: homeRows
        x: 40
        width: %(grid)d
        readonly property bool partsFit: Math.max(onPart.needWidth, lnPart.needWidth) <= (width - columnSpacing) / 2
        columns: partsFit ? 2 : 1
        rowSpacing: m3.space8
        columnSpacing: m3.space8
        HomeBalancePart { id: onPart; Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.fillHeight: true
            title: 'On-chain'; amountText: Config.formatSats(app.amt) }
        HomeBalancePart { id: lnPart; Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.fillHeight: true
            title: 'Lightning'; amountText: Config.formatSats(app.amt)
            sendText: Config.formatSats(app.amt); receiveText: Config.formatSats(app.amt) }
    }
''' + _MEASURE.replace('%', '%%') + r'''
    function part(p) {
        var o = p.mapToItem(app.contentItem, 0, 0)
        return { x: o.x, w: p.width, boxes: boxes(p) }
    }
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, controls: {},
                                parts: { columns: homeRows.columns, on: part(onPart), ln: part(lnPart) } })
    }
}
'''


class TestTheBadgeInTheOwnersWindow(unittest.TestCase):
    """BR-618 (fix round 1, review B F3 — the coordinator's decision): the owner's own window — the REAL LnurlPayPage
    (BR-676; the LnurlPayDialog before) on a 360 dp phone (the page's column, 328), 100 %, fiat on with CZK and with EUR: «0,0015» typed on ru and «0.0015»
    on en stand INSIDE the field, right of the digits (the owner's words: right of the digits being typed), the badge
    «= 150 000 sat» (by hand: 0,0015 BTC) at least 4 px clear of the digits (PT Mono: 0.6 em a glyph, by hand) and
    inside the field's text area. Fix round 2 (review B N2): the scene draws PT Mono itself — the digits, and the text of
    the badge inside the field, which inherits the field's font — as the phone does"""

    CASES = (('ru_RU', '0,0015', 'CZK'), ('ru_RU', '0,0015', 'EUR'), ('en_UK', '0.0015', 'CZK'),
             ('en_UK', '0.0015', 'EUR'))

    @classmethod
    def setUpClass(cls):
        parser = dict(min_sendable_sat=100, max_sendable_sat=1_000_000, comment_allowed=0, domain='coffee.example',
                      metadata_plaintext='Coffee', callback_url='https://coffee.example/cb')
        cls.badges = {}
        for lang, typed, code in cls.CASES:
            out = _run('lnurl', _LNURL_SCENE, fx=(True, True), wallets={'a': [0, 0, True]}, parsers=[parser],
                       jobs=[dict(N=0, fx=(True, True), typed=typed)], language=lang, currency=code)
            cls.badges[(lang, code)] = out['jobs'][0]['badge']
        print('OWNERS-WINDOW', json.dumps({repr(k): v for k, v in cls.badges.items()}))

    def test_the_badge_is_right_of_the_digits(self):
        for lang, typed, code in self.CASES:
            b = self.badges[(lang, code)]
            with self.subTest(language=lang, currency=code):
                self.assertEqual((typed, code, 'in', '= 150' + NB + '000 sat'), (b['typed'], b['code'], b['where'],
                                                                                b['text']), b)
                self.assertGreaterEqual(b['x'], b['lp'] + 0.6 * b['px'] * b['len'] + 4, b)
                self.assertLessEqual(b['x'] + b['w'], b['fieldW'] - b['rp'] + 0.5, b)


class TestLnurlFieldsAsWide(unittest.TestCase):
    """BR-619 (track amount-btc, plan v2 B1): the REAL LnurlPayPage (BR-676) on a 360 dp phone (the page's column), fiat
    on, en / ru / ar (mirrored: the window's mirroring cut out of main.qml as text, linter part), at the text sizes
    of the grid: the sat field is as wide as the fiat field; its text area holds 10 glyphs of its font (8 digits with
    their groups, `00 000 000`: PT Mono 0.6 em each, by hand) — or both units stand below their fields"""

    GRID = ((100, 1.0), (100, 1.15), (100, 1.3), (125, 1.0), (125, 1.3), (150, 1.0), (150, 1.3))

    @classmethod
    def setUpClass(cls):
        from .explain_money_scene import mirror_from_main_qml
        parser = dict(min_sendable_sat=100, max_sendable_sat=1_000_000, comment_allowed=0, domain='coffee.example',
                      metadata_plaintext='Coffee', callback_url='https://coffee.example/cb')
        cls.runs = {}
        for lang in ('en_UK', 'ru_RU', 'ar_SA'):
            scene = _LNURL_SCENE
            if lang == 'ar_SA':
                scene = scene.replace('    visible: true\n', '    visible: true\n' + mirror_from_main_qml() + '\n', 1)
            for setting, phone in cls.GRID:
                out = _run('lnurl', scene, setting=setting, system=phone, fx=(True, True), wallets={'a': [0, 0, True]},
                           jobs=[dict(N=0, fx=(True, True), geometry=True)], parsers=[parser], language=lang)
                cls.runs[(lang, setting, phone)] = out['jobs'][0]['geometry']
        print('LNURL-WIDTHS', json.dumps({repr(k): v for k, v in cls.runs.items()}))

    def test_b1_as_wide_and_eight_digits(self):
        for (lang, setting, phone), g in self.runs.items():
            sat, fiat = g['sat'], g['fiat']
            with self.subTest(language=lang, setting=setting, phone=phone):
                self.assertEqual(lang == 'ar_SA', g['mirrored'])
                self.assertAlmostEqual(sat['w'], fiat['w'], delta=0.5, msg=g)
                self.assertEqual(sat['unitBelow'], fiat['unitBelow'], g)
                if not sat['unitBelow']:
                    self.assertGreaterEqual(sat['inner'], 10 * 0.6 * sat['px'] - 0.5, g)
