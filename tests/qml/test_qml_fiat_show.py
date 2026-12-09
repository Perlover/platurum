"""Platurum, track fiat-show (BR-363, BR-362): a fiat figure or nothing in the last five places, one look of a figure.

Behaviour, offscreen Qt in a subprocess, the app's Material style, the REAL QEConfig and the REAL QEFX over an FxThread
whose network job is cut (its exchange is the REAL default one, CoinGecko; the cell fills its cache as a download
would, then sends the signal QEFX sends on it). The places, each the REAL file:
- the invoice / request row (M3InvoiceDelegate), the send confirmation (ConfirmTxDialog over a stand-in finalizer built
  on the real TxFeeSlider, its amount both valid and not), the amount input (M3AmountField) and a History row of a
  payment sent (M3HistoryDelegate): the light driver below;
- the invoice page and the request page (InvoicePage, ReceivePage over a REAL QEInvoice / QERequestDetails and QEWallet
  on a real wallet): the driver of tests/qml/test_lnurl_success_scenes.py with the REAL QEFX in place of its stand-in.

The steps of every place, in one scene, nothing reopened:
- no quote: the signal of a failed fetch, the cache empty;
- stale: a quote older than its life, with the signal;
- quote: a fresh quote, with the signal;
- expiry: a quote a second before its end, with the signal; then NO signal from the cell — QEFX itself tells the
  scene when the quote dies (plan v2 D6); the figure shown before, nothing after, one signal only;
- boundary: a fresh quote; the exchange's clock moves past the quote's life exactly at the read QEFX.fiatValue makes
  for this place's amount — after the place's guard read it as known (plan v2 D1, the post-check);
- toggle: fiat off and on again with a young quote and no quote signal (plan v2 V8).
The amount input also: typing into the fiat field with no quote, with a quote that died without a signal, and a
quote dying while the fiat field has the focus (plan-check E3(c)); typing into the bitcoin field the same way (fix1,
review B1) — typed through a click and key clicks. The invoice row also without an amount and of MAX (fix1, review A2).
QEFX's own timer (plan v2 D6): its firing while the quote is still fresh re-arms it and sends nothing (T3); a quote
signal sent from another thread arms it in QEFX's thread (T5); a quote time far ahead of the clock arms it for no more
than one quote's life (fix1, reviews A1, B2).

Expected values: literals computed by hand from a MADE-UP rate (CZK per bitcoin, below) — the amount in sat over the
sats of a bitcoin times the rate, two decimals; a figure shown read-only has its thousands separated by a space, the
editable field has none; a History row of a payment sent carries the sign of its sat figure. «Nothing else moves»:
the other texts of the place (text, x, y) are the same with no quote and with the quote — a relation between two
measurements, no number from the code. No cell reads a product file as text.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from .test_lnurl_success_scenes import _COMMON, _DRIVER as _WALLET_DRIVER, SEED

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

CCY = 'CZK'
SATS = 150000          # the amount of every place: 0.0015 BTC
QUOTE = '2000000'      # made-up CZK per bitcoin
FIGURE = '3 000.00'    # 150 000 sat at 2 000 000 CZK/BTC, read-only: the thousands separated by a space
PLAIN = '3000.00'      # the same in the editable field
TYPED, TYPED_SATS = '30', 1500   # 30 CZK typed at that rate: 30 / 2 000 000 x 100 000 000 sat
LIFE = 600             # the quote's life (exchange_rate.SPOT_RATE_EXPIRY), as a literal of the core's rule
ROW = '3000.00'        # the same in a History row: compact, no separator (plan v3: the row holds its height)
ROW_HEIGHT = 72        # a History row at the text size of 100 % (m3.listItemTwoLineHeight, the design's value)

# --- the fiat stand-in and the clock, shared by both drivers --------------------------------------------------------

_FX = r'''
from decimal import Decimal
from electrum import exchange_rate
from electrum.exchange_rate import FxThread, CoinGecko
from electrum.gui.qml.qefx import QEFX

class Clock:
    """the exchange's clock (exchange_rate.time): the real one plus an offset. arm(key) moves it past the quote's life
    at the read QEFX.fiatValue makes for that [sats, plain]; once stale, a quote stays stale (the core's rule)"""
    def __init__(self, real):
        self._real, self.offset, self.armed, self.fired = real, 0.0, None, False
    def time(self):
        return self._real.time() + self.offset
    def __getattr__(self, name):
        return getattr(self._real, name)
clock = Clock(exchange_rate.time)
exchange_rate.time = clock

class StandFxThread(FxThread):
    """FxThread without its network job and its disk cache: the currency and the switches from the config, the REAL
    default exchange object whose cache the cell fills; every rate and value method is FxThread's own"""
    def __init__(self, config):
        self.config = config
        self.ccy = self.get_currency()
        self.history_used_spot = False
        self.exchange = CoinGecko(lambda **_k: None, lambda: None)
    def trigger_update(self):
        pass
    def on_quotes(self, *, received_new_data=False):
        pass
    def exchange_rate(self):
        if clock.armed is not None:
            f = sys._getframe(1)
            if f.f_code.co_name == 'fiatValue':
                a = f.f_locals.get('satoshis')
                key = [a.satsInt if hasattr(a, 'satsInt') else a, bool(f.f_locals.get('plain', True))]
                if key == clock.armed:
                    clock.armed, clock.fired = None, True
                    clock.offset += 2 * args['life']
        return FxThread.exchange_rate(self)
    def history_rate(self, d_t):
        # (the History row's historic branch: ['hist', sats] moves the clock at the read QEFX.fiatValueHistoric makes,
        # through historical_value — after the row's guard historicRateKnown read the rate as known)
        if clock.armed is not None and clock.armed[0] == 'hist':
            f = sys._getframe(2)
            if f.f_code.co_name == 'fiatValueHistoric':
                a = f.f_locals.get('satoshis')
                if ['hist', a.satsInt if hasattr(a, 'satsInt') else a] == clock.armed:
                    clock.armed, clock.fired = None, True
                    clock.offset += 2 * args['life']
        return FxThread.history_rate(self, d_t)

def make_fx(config):
    config.GUI_QML_M3_THEME = args.get('theme', 'light')   # (the evidence captures: light and dark; the cells: light)
    config.FX_USE_EXCHANGE_RATE = True
    config.FX_CURRENCY = args['ccy']
    config.FX_HISTORY_RATES = args.get('historic', False)
    return QEFX(StandFxThread(config), config, is_android=False)

emitted = []   # every quotesUpdated of QEFX: the cell's own and QEFX's
def count_signals(qefx):
    qefx.quotesUpdated.connect(lambda: emitted.append(1))

def quote(qefx, age=0.0, signal=True, empty=False, rate=None):
    ex = qefx.fx.exchange
    ex._quotes = {} if empty else {args['ccy']: Decimal(rate or args['quote'])}
    if not empty:
        ex._quotes_timestamp = clock.time() - age
    if signal:
        qefx.quotesUpdated.emit()

def run_steps(qefx, measure, settle, arm_key):
    """the steps of the docblock; measure() -> the place's state (JSON-able)"""
    steps = []
    def step(name, extra=None):
        r = dict(name=name, state=measure())
        if extra:
            r.update(extra)
        steps.append(r)
    quote(qefx, empty=True)                    # no quote: a failed fetch's signal, nothing cached
    settle(0.4); step('no quote')
    quote(qefx, age=args['life'] + 1)          # stale
    settle(0.4); step('stale')
    quote(qefx)                                # fresh
    settle(0.4); step('quote')
    quote(qefx, age=args['life'] - 1)          # a second before its end; then no signal from the cell
    mine = len(emitted)
    settle(0.2); step('expiry before', dict(age=clock.time() - qefx.fx.exchange._quotes_timestamp))
    t0 = time.monotonic()
    while len(emitted) == mine and time.monotonic() - t0 < 20:   # a hang guard, not a measure
        settle(0.1)
    settle(0.4)
    first = len(emitted) - mine
    settle(3.0)                                # T4: no second signal follows
    step('expiry after', dict(signals=first, signalsLater=len(emitted) - mine))
    quote(qefx, signal=False)                  # boundary: fresh, the clock moves at the place's fiatValue read
    clock.armed, clock.fired = arm_key, False
    qefx.quotesUpdated.emit()
    settle(0.3)
    fired = clock.fired
    step('boundary', dict(fired=fired))
    clock.armed, clock.offset = None, 0.0
    qefx.enabled = False                       # toggle: fiat off, a young quote cached without its signal, fiat on
    settle(0.3)
    quote(qefx, age=10, signal=False)
    qefx.enabled = True
    settle(0.4); step('toggle')
    return steps
'''

# --- the light driver: the row, the confirmation, the field, the History row, the timer ------------------------------

_DRIVER = r'''
import json, os, sys, time, threading, traceback
sys.path.insert(0, sys.argv[1])
args = json.loads(open(sys.argv[2], encoding='utf-8').read())
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, QCoreApplication, QEvent, QAbstractListModel, QModelIndex, Qt,
                          QPoint, pyqtProperty, pyqtSignal, pyqtSlot, qInstallMessageHandler)
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtTest import QTest
from electrum import constants
constants.BitcoinRegtest.set_as_network()
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qetxfinalizer import FeeSlider, TxFeeSlider
from electrum.logging import get_logger
''' + _FX + r'''
app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
messages = []
qInstallMessageHandler(lambda _t, _c, text: messages.append(text))
python_errors = []
sys.excepthook = lambda kind, value, tb: python_errors.append(''.join(traceback.format_exception(kind, value, tb))[-800:])

class Dummy(QObject):
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')
qmlRegisterType(FeeSlider, 'org.electrum', 1, 0, 'FeeSlider')

config = SimpleConfig({'electrum_path': args['tmp']})
config.BTC_AMOUNTS_DECIMAL_POINT = 0
config.GUI_QML_M3_THEME = args.get('theme', 'light')
config.GUI_QML_M3_TEXT_SCALE = args.get('setting', 100)
if args.get('language'):  # BR-383: the app's language, read by QEConfig at its start (the decimal sign)
    config.LOCALIZATION_LANGUAGE = args['language']
qeconfig = QEConfig(config)
qefx = make_fx(config)
count_signals(qefx)

class Finalizer(TxFeeSlider):
    """the confirmation's finalizer: the real TxFeeSlider (fee policy, slider) over the cell's config, the amounts
    ConfirmTxDialog reads (as QETxFinalizer: amount, effectiveAmount, extraFee, address); update() does nothing"""
    _logger = get_logger(__name__)
    def __init__(self, valid):
        super().__init__()
        self._address = ''
        # (track amount-fiat-quote, BR-387: a MAX send — no amount, or the estimate a page carried)
        self._amount = (QEAmount(amount_sat=args.get('maxSats', 0), is_max=True) if args.get('max')
                        else QEAmount(amount_sat=args['sats']))
        self._effectiveAmount = QEAmount(amount_sat=args['sats'])
        self._extraFee = QEAmount()
        self._fee = QEAmount(amount_sat=1000)
        self._valid = valid
    def update(self):
        pass
    addressChanged = pyqtSignal()
    @pyqtProperty(str, notify=addressChanged)
    def address(self): return self._address
    @address.setter
    def address(self, a): self._address = a
    amountChanged = pyqtSignal()
    @pyqtProperty(QEAmount, notify=amountChanged)
    def amount(self): return self._amount
    @amount.setter
    def amount(self, a): pass
    effectiveAmountChanged = pyqtSignal()
    @pyqtProperty(QEAmount, notify=effectiveAmountChanged)
    def effectiveAmount(self): return self._effectiveAmount
    extraFeeChanged = pyqtSignal()
    @pyqtProperty(QEAmount, notify=extraFeeChanged)
    def extraFee(self): return self._extraFee

class Row(QObject):   # the roles of one invoice / request (the delegate's context property `model`)
    def __init__(self):
        super().__init__()
        # (fix1, review A2: also a request without an amount, 'empty', and an invoice of the whole balance, 'max')
        kind = args.get('rowAmount')
        self._a = (QEAmount() if kind == 'empty' else QEAmount(is_max=True) if kind == 'max'
                   else QEAmount(amount_sat=args['sats']))
        self._type = args.get('rowType', 'request')
    amount = pyqtProperty(QEAmount, lambda self: self._a, constant=True)
    address = pyqtProperty(str, lambda self: 'bcrt1qw508d6qejxtdg4y5r3zarvary0c5xw7kygt080', constant=True)
    is_lightning = pyqtProperty(bool, lambda self: False, constant=True)
    key = pyqtProperty(str, lambda self: 'k1', constant=True)
    message = pyqtProperty(str, lambda self: 'Coffee with a friend', constant=True)
    onchain_fallback = pyqtProperty(bool, lambda self: False, constant=True)
    status = pyqtProperty(int, lambda self: 0, constant=True)
    status_str = pyqtProperty(str, lambda self: 'Unpaid', constant=True)
    type = pyqtProperty(str, lambda self: self._type, constant=True)

class History(QAbstractListModel):  # the stand-in of QETransactionListModel: the roles the delegate reads
    ROLES = ('lightning', 'label', 'value', 'date', 'timestamp', 'confirmations', 'section', 'complete', 'key')
    def __init__(self, rows):
        super().__init__()
        self._rows = [dict(lightning=False, label=r['label'], value=QEAmount(amount_sat=r['sats'], parent=self),
                           date=r['date'], timestamp=r['ts'], confirmations=r['conf'], section=r['section'],
                           complete=True, key='k%d' % i) for i, r in enumerate(rows)]
    def roleNames(self):
        return {Qt.ItemDataRole.UserRole + 1 + i: r.encode() for i, r in enumerate(self.ROLES)}
    def rowCount(self, parent=QModelIndex()):
        return len(self._rows)
    def data(self, index, role):
        return self._rows[index.row()][self.ROLES[role - Qt.ItemDataRole.UserRole - 1]]

class Wallet(QObject):
    @pyqtProperty(bool, constant=True)
    def isWatchOnly(self): return False
    @pyqtProperty(bool, constant=True)
    def canSignWithoutCosigner(self): return True
    @pyqtProperty(bool, constant=True)
    def multipleChange(self): return False
    @pyqtProperty(QObject, constant=True)
    def invoiceModel(self): return None

class Daemon(QObject):
    def __init__(self, fx):
        super().__init__()
        self._fx, self._w = fx, Wallet()
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args.get('system', 1.0)   # (the evidence captures at x3; the cells at 1.0)
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot()
    def haptic(self): pass

def settle(s):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

out = {}
try:
    if args['place'] == 'timer':
        # T3: the timer's firing while the quote is still fresh: nothing sent, the timer armed again
        quote(qefx, age=10, signal=False)
        before = len(emitted)
        error = ''
        try:
            qefx._on_quote_expiry()
        except Exception as e:
            error = repr(e)
        settle(0.2)
        timer = getattr(qefx, '_expiry_timer', None)
        out['early'] = dict(error=error, signals=len(emitted) - before, active=bool(timer and timer.isActive()),
                            remaining=(timer.remainingTime() if timer else None))
        # T5: a quote signal from another thread (as on_event_on_quotes sends it, on the asyncio thread)
        if timer:
            timer.stop()
        quote(qefx, age=20, signal=False)
        seen = len(messages)
        th = threading.Thread(target=qefx.quotesUpdated.emit)
        th.start(); th.join()
        settle(0.4)
        out['thread'] = dict(active=bool(timer and timer.isActive()), remaining=(timer.remainingTime() if timer else None),
                             messages=sorted(set(m for m in messages[seen:] if 'pipewire' not in m)))
    elif args['place'] == 'ahead':
        # fix1 (reviews A1, B2): a quote time 30 days ahead of the clock (the clock set back after the fetch) — the
        # quote signal arms the timer, then its firing arms it again; an error of the slot Qt calls is collected by the
        # excepthook above, one of the direct call here by its try
        timer = qefx._expiry_timer
        quote(qefx, age=-30 * 86400, signal=False)
        qefx.quotesUpdated.emit()
        settle(0.2)
        armed = dict(active=timer.isActive(), remaining=timer.remainingTime(), pythonErrors=list(python_errors))
        before = len(emitted)
        error = ''
        try:
            qefx._on_quote_expiry()
        except Exception as e:
            error = repr(e)
        settle(0.2)
        out['ahead'] = dict(signal=armed, firing=dict(error=error, signals=len(emitted) - before,
                                                      active=timer.isActive(), remaining=timer.remainingTime()))
    else:
        ctx_objs = [AppController(), Daemon(qefx)]
        engine = QQmlEngine()
        ctx = engine.rootContext()
        ctx.setContextProperty('Config', qeconfig)
        ctx.setContextProperty('AppController', ctx_objs[0])
        ctx.setContextProperty('Daemon', ctx_objs[1])
        ctx.setContextProperty('FixedFont', 'PT Mono')
        ctx.setContextProperty('UI_UNIT_NAME', {'FEERATE_SAT_PER_VBYTE': 'sat/vbyte', 'FEERATE_SAT_PER_VB': 'sat/vB',
                                                'FIXED_SAT': 'sat'})
        row = Row()
        ctx.setContextProperty('model', row)
        history = History(args.get('rows', []))
        ctx.setContextProperty('historyRows', history)
        finalizer = Finalizer(args.get('valid', True))
        finalizer._config = config
        finalizer.read_config()
        ctx.setContextProperty('theFinalizer', finalizer)
        ctx.setContextProperty('theAmount', QEAmount(amount_sat=args['sats']))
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
        settle(0.6)
        start = sorted(set(m for m in messages if 'pipewire' not in m))
        def measure():
            if args.get('shots'):
                w.grabWindow().save(os.path.join(args['shots'], '%s-%d.png' % (args['shotName'], len(shots))))
                shots.append(1)
            return json.loads(w.measure())
        shots = []
        def point(name):
            p = json.loads(w.pointOf(name))
            return QPoint(round(p[0]), round(p[1]))
        def click(name):
            QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point(name))
            settle(0.2)
        def type_in(text, select_all=True):
            if select_all:
                QTest.keyClick(w, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
            for ch in text:   # (QTest.keyClicks takes no window in PyQt6: the keys one by one)
                QTest.keyClick(w, Qt.Key.Key_Period if ch == '.' else Qt.Key.Key_Comma if ch == ',' else
                               Qt.Key(Qt.Key.Key_0.value + int(ch)))
            settle(0.3)
        if args['place'] == 'field':
            w.setSats(str(args['sats']))
            settle(0.3)
        if args['place'] == 'btc':
            # fix1 (review B1): typing in the BITCOIN field — the writer of the fiat text in M3AmountField._update
            steps = []
            quote(qefx, empty=True)                # no quote (a failed fetch's signal): the amount typed in bitcoin
            settle(0.3)
            click('btc'); type_in(str(args['sats']))
            steps.append(dict(name='no quote', state=measure()))
            quote(qefx)                            # a quote, then it dies WITHOUT a signal; the amount typed again
            settle(0.4)
            qefx.fx.exchange._quotes_timestamp = clock.time() - args['life'] - 1
            click('btc'); type_in(str(args['typedSats']))
            steps.append(dict(name='died, no signal', state=measure()))
            quote(qefx)                            # a quote (its signal writes the figure of the amount typed before),
            settle(0.4)                            # then another amount typed: the field converts it as before
            click('btc'); type_in(str(args['sats']))
            steps.append(dict(name='quote', state=measure()))
        elif args['place'] == 'typing':
            w.setSats(str(args['sats']))
            settle(0.3)
            steps = []
            quote(qefx, empty=True)                # no quote: the field cannot take the focus, typing changes nothing
            settle(0.3)
            click('fiat'); type_in('1')
            steps.append(dict(name='no quote', state=measure()))
            quote(qefx)                            # a quote, then it dies WITHOUT a signal; typing into the field
            settle(0.4)
            qefx.fx.exchange._quotes_timestamp = clock.time() - args['life'] - 1
            click('fiat'); type_in('1')
            steps.append(dict(name='died, no signal', state=measure()))
            quote(qefx)                            # a quote: typed; then it dies with the signal while the field has focus
            settle(0.4)
            click('fiat'); type_in(args['typed'])
            steps.append(dict(name='typed', state=measure()))
            quote(qefx, age=args['life'] + 1)
            settle(0.4)
            steps.append(dict(name='died with focus', state=measure()))
        elif args['place'] == 'script':
            # track amount-fiat-quote: the steps of a cell, in order — a quote at a rate (with its signal), the quote's
            # death (with its signal), fiat off and on (a young quote cached, no signal), a click, keys typed, Return,
            # a call of the scene, the finalizer's validity and effective amount, a measure
            steps = []
            for st in args['script']:
                op = st[0]
                if op == 'quote':
                    quote(qefx, rate=st[1]); settle(0.4)
                elif op == 'dies':
                    quote(qefx, age=args['life'] + 1, rate=st[1]); settle(0.4)
                elif op == 'toggle':
                    qefx.enabled = False; settle(0.3)
                    quote(qefx, age=10, signal=False, rate=st[1])
                    qefx.enabled = True; settle(0.4)
                elif op == 'click':
                    click(st[1])
                elif op == 'type':
                    type_in(st[1])
                elif op == 'return':
                    QTest.keyClick(w, Qt.Key.Key_Return); settle(0.3)
                elif op == 'call':
                    getattr(w, st[1])(*st[2:]); settle(0.4)
                elif op == 'valid':
                    finalizer._effectiveAmount = QEAmount(amount_sat=st[2])
                    finalizer.effectiveAmountChanged.emit()
                    finalizer._valid = st[1]
                    finalizer.validChanged.emit(); settle(0.4)
                elif op == 'measure':
                    steps.append(dict(name=st[1], state=measure()))
        else:
            steps = run_steps(qefx, measure, settle, args['arm'])
        out = dict(steps=steps, start=start, messages=sorted(set(m for m in messages if 'pipewire' not in m)))
except Exception:   # a failure of the driver itself (sys.excepthook only collects Qt's)
    print('JSON ' + json.dumps({'error': traceback.format_exc()[-4000:]}))
    sys.stdout.flush()
    os._exit(0)
out['pythonErrors'] = python_errors
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_HEAD = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 900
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
    function shown(item) {
        for (var it = item; it; it = it.parent)
            if (!it.visible) return false
        return true
    }
    // the texts a person sees under an item: [text, x, y] of every visible, non-empty text (styled text as drawn)
    function texts(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.text !== undefined && item.font !== undefined && item.contentWidth !== undefined && item.text !== ''
                && item.echoMode === undefined) {
            var t = item.textFormat === Text.StyledText
                ? item.text.replace(/<br>/g, '\n').replace(/<[^>]*>/g, '').replace(/&nbsp;/g, ' ') : item.text
            var p = item.mapToItem(null, 0, 0)
            acc.push([t, Math.round(p.x), Math.round(p.y)])
        }
        var kids = item.children
        for (var i = 0; i < kids.length; i++)
            texts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            texts(item.contentItem, acc)
        return acc
    }
'''

_SCENE_ROW = _HEAD + r'''
    M3InvoiceDelegate { id: target; width: parent.width }
    function measure() { return JSON.stringify({ texts: texts(target, []), rateKnown: Daemon.fx.rateKnown }) }
}
'''

_SCENE_CONFIRM = _HEAD + r'''
    ConfirmTxDialog { id: target; finalizer: theFinalizer; satoshis: theAmount }
    Component.onCompleted: target.open()
    function find(item, test) {
        if (!item)
            return null
        if (test(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = find(kids[i], test)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return find(item.contentItem, test)
        return null
    }
    // the place: the amount block (its label 'Amount to send', the amount, the fiat line); the whole dialog apart
    function measure() {
        var label = find(target.contentItem, function(it) { return it.text === 'Amount to send' })
        var fee = find(target.contentItem, function(it) { return it.text === 'Fee' && it.font !== undefined })
        var p = fee ? fee.mapToItem(null, 0, 0) : null
        return JSON.stringify({ texts: label ? texts(label.parent, []) : [], all: texts(target.contentItem, []),
                                fee: p ? [Math.round(p.x), Math.round(p.y)] : null })
    }
}
'''

_SCENE_FIELD = _HEAD + r'''
    M3AmountField { id: target; x: 16; width: parent.width - 32 }
    function setSats(s) { target.text = s }
    function pointOf(name) {
        var f = name === 'fiat' ? target.fiatfield : target.btcfield
        var p = f.mapToItem(null, f.width / 2, f.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    function measure() {
        var a = target.textAsSats
        return JSON.stringify({ texts: texts(target, []), fiat: target.fiatfield.text,
            fiatFocus: target.fiatfield.activeFocus, fiatEnabled: target.fiatfield.enabled,
            fiatShown: shown(target.fiatfield), fiatOpacity: target.fiatfield.opacity, sats: a ? a.satsInt : null })
    }
}
'''

_SCENE_HISTORY = _HEAD + r'''
    Column {
        id: target
        width: parent.width
        Repeater { id: rows; model: historyRows; delegate: M3HistoryDelegate { width: app.width } }
    }
    function measure() {
        var r = [], h = []
        for (var i = 0; i < rows.count; i++) {
            r.push(texts(rows.itemAt(i), []))
            h.push(rows.itemAt(i).height)
        }
        return JSON.stringify({ rows: r, heights: h })
    }
}
'''


def _run_light(place, scene=None, **extra):
    tmp = tempfile.mkdtemp(prefix='fiat-show-')
    try:
        a = dict(m3=M3, scene=scene, tmp=tmp, ccy=CCY, quote=QUOTE, sats=SATS, life=LIFE, place=place, typed=TYPED,
                 typedSats=TYPED_SATS)
        a.update(extra)
        path = os.path.join(tmp, 'args.json')
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(a, fh)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material', QT_SCALE_FACTOR='1')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, path], capture_output=True, text=True, env=env,
                              timeout=600, cwd=ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return _json(proc)


def _json(proc):
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        err = '\n'.join(x for x in proc.stderr.splitlines() if ' | D | ' not in x and ' | I | ' not in x)
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {err[-6000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'] + '\n' + proc.stderr[-3000:])
    return out


# --- the wallet driver: the invoice page and the request page ---------------------------------------------------------

_MARK_FX = '        self._fx = Fx()\n'
_MARK_CFG = 'qeconfig = QEConfig(config)\n'
_MARK_END = 'out = {}\nsettle(0.5)\n'
_MARK_SCALE = '    def systemFontScale(self): return 1.0\n'
for _m in (_MARK_FX, _MARK_CFG, _MARK_END, _MARK_SCALE):
    assert _WALLET_DRIVER.count(_m) == 1, 'the driver of test_lnurl_success_scenes changed: %r' % _m

_WALLET_TAIL = r'''
from PyQt6.QtCore import QCoreApplication, QEvent
from electrum.bolt11 import BOLT11Addr, encode_bolt11_invoice
from electrum.bitcoin import COIN
from electrum.crypto import sha256
from electrum.invoices import Invoice, PR_UNPAID
from electrum.lnutil import LnFeatures, SENT
from electrum.lnworker import PaymentInfo
from electrum.gui.qml.qerequestdetails import QERequestDetails
qmlRegisterType(QERequestDetails, 'org.electrum', 1, 0, 'RequestDetails')
lnworker = wallet.lnworker
qefx = daemon.fx
count_signals(qefx)
quote(qefx, empty=True)
if args['page'] == 'invoice':
    preimage = os.urandom(32)
    tags = [('d', 'fiat show'), ('c', 144), ('x', 300000000),
            ('9', LnFeatures.VAR_ONION_REQ | LnFeatures.PAYMENT_SECRET_REQ)]
    lnaddr = BOLT11Addr(paymenthash=sha256(preimage), amount=Decimal(args['sats'] * 1000) / (COIN * 1000), tags=tags,
                        date=int(time.time()), payment_secret=os.urandom(32))
    inv = Invoice.from_bech32(encode_bolt11_invoice(lnaddr, os.urandom(32)))
    key = inv.get_id()
    wallet.save_invoice(inv)
    lnworker.save_payment_info(PaymentInfo(payment_hash=bytes.fromhex(key), amount_msat=inv.get_amount_msat(),
                                           direction=SENT, status=PR_UNPAID, min_final_cltv_delta=144,
                                           expiry_delay=300000000, invoice_features=LnFeatures(0)))
    the_invoice.key = key
    err = w.showInvoice()
else:
    key = wallet.create_request(args['sats'], 'fiat show', 300000000, None)
    err = w.showRequest(key)
settle(0.8)
start = sorted(set(m for m in qml_messages if 'pipewire' not in m))
shots = []
def measure():
    if args.get('shots'):
        w.grabWindow().save(os.path.join(args['shots'], '%s-%d.png' % (args['shotName'], len(shots))))
        shots.append(1)
    return json.loads(w.measure())
out = dict(err=err, start=start, steps=run_steps(qefx, measure, settle, args['arm']))
loop.call_soon_threadsafe(stop_loop.set_result, 1)
out['pythonErrors'] = python_errors
out['qmlMessages'] = sorted(set(m for m in qml_messages if 'pipewire' not in m))[:40]
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

WALLET_DRIVER = (_WALLET_DRIVER[:_WALLET_DRIVER.index(_MARK_END)]
                 .replace(_MARK_FX, '        self._fx = make_fx(config)\n')
                 .replace(_MARK_SCALE, "    def systemFontScale(self): return args.get('system', 1.0)\n")
                 .replace(_MARK_CFG, _MARK_CFG + _FX)
                 + _WALLET_TAIL)

_SCENE_PAGE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 900
    visible: true
    color: m3.surface
''' + _COMMON + r'''
    property var stack: ({ currentItem: null })
    property Item page: null
    function show(file, props) {
        var c = Qt.createComponent(file)
        if (c.status !== Component.Ready)
            return c.errorString()
        page = c.createObject(app.contentItem, props)
        return page ? '' : 'no page'
    }
    function showInvoice() { return show('InvoicePage.qml', { invoice: TheInvoice, width: 360, height: 876 }) }
    function showRequest(key) { return show('ReceivePage.qml', { key: key, width: 360, height: 876 }) }
    function texts(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.text !== undefined && item.font !== undefined && item.contentWidth !== undefined && item.text !== ''
                && item.echoMode === undefined) {
            var t = item.textFormat === Text.StyledText
                ? item.text.replace(/<br>/g, '\n').replace(/<[^>]*>/g, '').replace(/&nbsp;/g, ' ') : item.text
            var p = item.mapToItem(null, 0, 0)
            acc.push([t, Math.round(p.x), Math.round(p.y)])
        }
        var kids = item.children
        for (var i = 0; i < kids.length; i++)
            texts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            texts(item.contentItem, acc)
        return acc
    }
    function measure() { return JSON.stringify({ texts: texts(page, []) }) }
}
'''


def _run_page(page, **extra):
    tmp = tempfile.mkdtemp(prefix='fiat-show-page-')
    try:
        a = dict(mode='invoice', page=page, m3=M3, scene=_SCENE_PAGE, tmp=tmp, seed=SEED, setting=100, ccy=CCY,
                 quote=QUOTE, sats=SATS, life=LIFE, arm=[SATS, False])
        a.update(extra)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', WALLET_DRIVER, ROOT, json.dumps(a)], capture_output=True,
                              text=True, env=env, timeout=600, cwd=ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return _json(proc)


# --- what a person sees of the fiat ----------------------------------------------------------------------------------

_FIG = re.compile(r'[+-]?[0-9][0-9 ]*\.[0-9]{2}')
_PAREN = re.compile(r'\(([^()]*)\)')


def _is_fiat(t):
    return CCY in t or 'NaN' in t or 'No data' in t or bool(_FIG.fullmatch(t))


def fiat(texts):
    """the fiat a person sees among [text, x, y]: a figure, the currency code, or a placeholder; a fiat value in
    brackets after an amount (the request page) as the text in the brackets"""
    got = []
    for t, _x, _y in texts:
        m = _PAREN.search(t)
        if m and _is_fiat(m.group(1)):
            got.append(m.group(1))
        elif _is_fiat(t):
            got.append(t)
    return got


def others(texts):
    """every other text of the place, where it is drawn (a line that carries a fiat value in brackets: without it)"""
    got = []
    for t, x, y in texts:
        m = _PAREN.search(t)
        if m and _is_fiat(m.group(1)):
            got.append([(t[:m.start()] + t[m.end():]).strip(), x, y])
        elif not _is_fiat(t):
            got.append([t, x, y])
    return got


SHOWN = [FIGURE, CCY]            # a figure and its currency code as two texts (the row, the confirmation)
STEPS = ['no quote', 'stale', 'quote', 'expiry before', 'expiry after', 'boundary', 'toggle']


class _Place:
    """the steps of one place (a mixin): the fiat seen at each step, the place's other texts unmoved, one signal of
    QEFX at the quote's end, the boundary read reached, no QML message"""
    want = {}          # step -> the fiat seen
    out = None

    def _steps(self):
        return {s['name']: s for s in self.out['steps']}

    def test_the_fiat_seen_at_each_step(self):
        steps = self._steps()
        self.assertEqual(list(steps), STEPS)
        self.assertEqual({n: fiat(steps[n]['state']['texts']) for n in STEPS}, self.want)

    def test_nothing_else_moves_or_disappears(self):
        steps = self._steps()
        self.assertEqual(others(steps['no quote']['state']['texts']), others(steps['quote']['state']['texts']))

    def test_the_quote_dies_with_one_signal(self):
        s = self._steps()
        self.assertEqual((s['expiry before']['age'] < LIFE, s['expiry after']['signals'],
                          s['expiry after']['signalsLater']), (True, 1, 1))

    def test_no_placeholder_anywhere_in_the_place(self):
        # the whole place (the dialog's every text, not only its amount block): no «NaN», no «No data» at any step
        got = {s['name']: [t for t, _x, _y in s['state'].get('all', s['state']['texts']) if 'NaN' in t or 'No data' in t]
               for s in self.out['steps']}
        self.assertEqual(got, {n: [] for n in STEPS})

    def test_the_boundary_read_was_reached(self):
        self.assertTrue(self._steps()['boundary']['fired'])

    def test_no_errors(self):
        self.assertEqual((self.out.get('pythonErrors'), self.out.get('messages', self.out.get('qmlMessages'))),
                         ([], []))


class TestInvoiceRow(_Place, unittest.TestCase):
    """acceptance 1, 2, 4: the row of the invoice and request lists; fix1 (review A2): a request without an amount and
    an invoice of MAX have no figure to show — no fiat line at any step, with a quote too (no zero figure, no bare
    currency code)"""
    want = {'no quote': [], 'stale': [], 'quote': SHOWN, 'expiry before': SHOWN, 'expiry after': [], 'boundary': [],
            'toggle': SHOWN}   # (toggle: the row's figure is a binding of the switch and the rate — it comes at once)

    @classmethod
    def setUpClass(cls):
        cls.out = _run_light('row', _SCENE_ROW, arm=[SATS, False])
        cls.no_figure = {kind: _run_light('row', _SCENE_ROW, arm=None, rowAmount=kind, rowType=row_type)
                         for kind, row_type in (('empty', 'request'), ('max', 'invoice'))}

    def test_no_fiat_line_without_an_amount_or_for_max(self):
        got, quoted = {}, {}
        for kind, out in self.no_figure.items():
            steps = {s['name']: s['state'] for s in out['steps']}
            got[kind] = {n: fiat(steps[n]['texts']) for n in STEPS}
            # the state is produced: the rate is known at the steps of a live quote
            quoted[kind] = [n for n in STEPS if steps[n]['rateKnown']]
            self.assertEqual((out['pythonErrors'], out['messages']), ([], []))
        live = ['quote', 'expiry before', 'boundary', 'toggle']
        self.assertEqual((got, quoted), ({k: {n: [] for n in STEPS} for k in ('empty', 'max')},
                                         {'empty': live, 'max': live}))


class TestConfirmValid(_Place, unittest.TestCase):
    """acceptance 1, 2, 4: the send confirmation, its effective amount (a valid transaction)"""
    want = {'no quote': [], 'stale': [], 'quote': SHOWN, 'expiry before': SHOWN, 'expiry after': [], 'boundary': [],
            'toggle': []}      # (toggle: the line is written on the quote signal, none was sent)

    @classmethod
    def setUpClass(cls):
        cls.out = _run_light('confirm', _SCENE_CONFIRM, arm=[SATS, False], valid=True)

    def test_the_fee_header_below_does_not_move(self):
        s = {x['name']: x['state'] for x in self.out['steps']}
        self.assertIsNotNone(s['no quote']['fee'])   # review B5: the header is found, not None == None
        self.assertEqual(s['no quote']['fee'], s['quote']['fee'])


class TestConfirmInvalid(TestConfirmValid):
    """acceptance 1, 2, 4: the send confirmation, the amount asked (no valid transaction yet)"""

    @classmethod
    def setUpClass(cls):
        cls.out = _run_light('confirm', _SCENE_CONFIRM, arm=[SATS, False], valid=False)


class TestInvoicePage(_Place, unittest.TestCase):
    """acceptance 1, 2, 4: the invoice page, the fiat line under the amount"""
    want = {'no quote': [], 'stale': [], 'quote': [FIGURE + ' ' + CCY], 'expiry before': [FIGURE + ' ' + CCY],
            'expiry after': [], 'boundary': [], 'toggle': []}

    @classmethod
    def setUpClass(cls):
        cls.out = _run_page('invoice')

    def test_no_errors(self):
        self.assertEqual((self.out['pythonErrors'], self.out['qmlMessages'], self.out['err']), ([], [], ''))


class TestRequestPage(TestInvoicePage):
    """acceptance 1, 2, 4: the request page, the fiat value in brackets after the amount"""

    @classmethod
    def setUpClass(cls):
        cls.out = _run_page('request')


class TestAmountField(unittest.TestCase):
    """acceptance 1, 2, 3: the amount input's fiat field — empty and disabled with no rate, the plain figure with one;
    fix1: typing in the bitcoin field fills it the same way (review B1); disabled, it looks disabled — the Material 3
    disabled content opacity, a literal of the design (review B3)"""

    @classmethod
    def setUpClass(cls):
        cls.out = _run_light('field', _SCENE_FIELD, arm=[SATS, True])
        cls.typing = _run_light('typing', _SCENE_FIELD)
        cls.btc = _run_light('btc', _SCENE_FIELD)

    def test_the_boundary_read_was_reached(self):
        # review B4: the clock moved at the field's own fiatValue read (not before the guard, not never)
        self.assertEqual({s['name']: s for s in self.out['steps']}['boundary']['fired'], True)

    def test_typing_in_bitcoin(self):
        # review B1: no quote, and a quote dead without its signal — no figure, the amount as typed; with a quote the
        # figure of the amount typed (not of the one before it, which the quote's signal wrote)
        got = {s['name']: (s['state']['fiat'], s['state']['sats']) for s in self.btc['steps']}
        self.assertEqual(got, {'no quote': ('', SATS), 'died, no signal': ('', TYPED_SATS), 'quote': (PLAIN, SATS)})

    def test_the_disabled_field_looks_disabled(self):
        # review B3: disabled with no rate (empty) — content and outline at the disabled opacity; enabled, empty
        # (toggle) or with a figure (quote) — opaque
        steps = {s['name']: s['state'] for s in self.out['steps']}
        got = {n: (steps[n]['fiatEnabled'], steps[n]['fiat'], round(steps[n]['fiatOpacity'], 2))
               for n in ('no quote', 'quote', 'expiry after', 'toggle')}
        self.assertEqual(got, {'no quote': (False, '', 0.38), 'quote': (True, PLAIN, 1.0),
                               'expiry after': (False, '', 0.38), 'toggle': (True, '', 1.0)})

    def test_the_field_at_each_step(self):
        steps = {s['name']: s['state'] for s in self.out['steps']}
        self.assertEqual(list(steps), STEPS)
        got = {n: (steps[n]['fiat'], steps[n]['fiatEnabled'], steps[n]['fiatShown'], steps[n]['sats']) for n in STEPS}
        # boundary: the field's `enabled` may be read before or after the clock moves on the same signal (a binding and
        # a handler of one signal, in no order the cell relies on) — its text and the amount only
        got['boundary'] = (got['boundary'][0], '-', got['boundary'][2], got['boundary'][3])
        off = ('', False, True, SATS)
        self.assertEqual(got, {'no quote': off, 'stale': off, 'quote': (PLAIN, True, True, SATS),
                               'expiry before': (PLAIN, True, True, SATS), 'expiry after': off,
                               'boundary': ('', '-', True, SATS), 'toggle': ('', True, True, SATS)})

    def test_typing(self):
        steps = {s['name']: s['state'] for s in self.typing['steps']}
        got = {n: (s['fiat'], s['fiatFocus'], s['fiatEnabled'], s['sats']) for n, s in steps.items()}
        self.assertEqual(got, {'no quote': ('', False, False, SATS),
                               'died, no signal': ('', True, True, SATS),
                               'typed': (TYPED, True, True, TYPED_SATS),
                               'died with focus': ('', False, False, TYPED_SATS)})

    def test_no_errors(self):
        for out in (self.out, self.typing, self.btc):
            self.assertEqual((out['pythonErrors'], out['messages']), ([], []))


class TestHistorySent(unittest.TestCase):
    """acceptance 4 as narrowed by plan v3: a History row's figure is compact in both branches — no thousands separator,
    the minus of its sat figure, no «+» — and a sent row with a full date (the «older» section's date and time) keeps
    the row's height at 100 %. Historic rates on: an hour-old payment (the historic branch, the core's fall-back to the
    quote) shown with a short and with a full date, and an unconfirmed one (the current-rate branch). Only the SENT row's
    height tells the separator (its minus widens the figure); an incoming row's height does not (plan-check v3 G1)"""

    @classmethod
    def setUpClass(cls):
        import time
        now = int(time.time())
        rows = [dict(label='Sent an hour ago', sats=-SATS, ts=now - 3600, date='today', conf=6, section='today'),
                dict(label='Sent, unconfirmed', sats=-SATS, ts=0, date='', conf=0, section='mempool'),
                dict(label='Sent', sats=-SATS, ts=now - 3600, date='2025-03-10 12:00', conf=6, section='older')]
        # the boundary step aimed at the unconfirmed row (the current-rate branch), and in a second run at the first
        # row (the historic branch): each row's post-check (plan-check v3 G3)
        cls.out = _run_light('history', _SCENE_HISTORY, arm=[-SATS, True], rows=rows, historic=True)
        cls.hist = _run_light('history', _SCENE_HISTORY, arm=['hist', -SATS], rows=rows, historic=True)

    def test_the_boundary_gives_no_line(self):
        cur = {s['name']: s for s in self.out['steps']}['boundary']
        hist = {s['name']: s for s in self.hist['steps']}['boundary']
        self.assertEqual((cur['fired'], fiat(cur['state']['rows'][1]), hist['fired'], fiat(hist['state']['rows'][0])),
                         (True, [], True, []))

    def test_the_figure(self):
        steps = {s['name']: s['state'] for s in self.out['steps']}
        self.assertEqual([fiat(r) for r in steps['quote']['rows']], [['-' + ROW + ' ' + CCY]] * 3)
        self.assertEqual([fiat(r) for r in steps['no quote']['rows']], [[], [], []])

    def test_the_row_holds_its_height(self):
        steps = {s['name']: s['state'] for s in self.out['steps']}
        self.assertEqual(steps['quote']['heights'], [ROW_HEIGHT] * 3)

    def test_no_errors(self):
        for out in (self.out, self.hist):
            self.assertEqual((out['pythonErrors'], out['messages']), ([], []))


class TestExpiryTimer(unittest.TestCase):
    """plan v2 D6: QEFX's timer of the quote's end — T3 (a firing while the quote is fresh sends nothing and arms again)
    and T5 (a quote signal from another thread arms it in QEFX's own thread); fix1 (reviews A1, B2): a quote time
    further ahead of the clock than a Qt timer counts arms it for one quote's life + 1 s, on the signal and on a
    firing"""

    @classmethod
    def setUpClass(cls):
        cls.out = _run_light('timer')
        cls.ahead = _run_light('ahead')

    def test_a_quote_time_far_ahead_arms_it_for_one_life(self):
        sig, fir = self.ahead['ahead']['signal'], self.ahead['ahead']['firing']
        def for_one_life(ms):   # the quote's life + 1 s, within a second of it
            return (LIFE + 1 - 1) * 1000 <= ms <= (LIFE + 1) * 1000
        got = (sig['pythonErrors'], sig['active'], for_one_life(sig['remaining']),
               fir['error'], fir['signals'], fir['active'], for_one_life(fir['remaining']), self.ahead['pythonErrors'])
        self.assertEqual(got, ([], True, True, '', 0, True, True, []), self.ahead['ahead'])

    def test_an_early_firing_sends_nothing(self):
        e = self.out['early']
        # the quote is 10 s old: the timer is armed again for the rest of its life (+1 s), within a second of it
        armed_for = None if e['remaining'] is None else e['remaining'] / 1000
        self.assertEqual((e['error'], e['signals'], e['active'],
                          armed_for is not None and LIFE + 1 - 10 - 1 <= armed_for <= LIFE + 1 - 10),
                         ('', 0, True, True))

    def test_a_signal_from_another_thread_arms_it(self):
        t = self.out['thread']
        armed_for = None if t['remaining'] is None else t['remaining'] / 1000
        self.assertEqual((t['active'], armed_for is not None and LIFE + 1 - 20 - 1 <= armed_for <= LIFE + 1 - 20,
                          t['messages']), (True, True, []))
        self.assertEqual(self.out['pythonErrors'], [])


if __name__ == '__main__':
    unittest.main()
