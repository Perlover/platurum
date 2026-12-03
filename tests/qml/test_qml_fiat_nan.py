"""Platurum, track fiat-nan (BR-357): a fiat line shows a figure or nothing — never «NaN <CCY>» or «No data <CCY>».

Behaviour (the REAL M3HistoryDelegate.qml — a row of the History list and of the home tab's recent rows — and the REAL
M3Amount.qml — the amount of the transaction page and of the Lightning payment page; offscreen Qt, the Material style,
the REAL QEConfig and the REAL QEFX over an FxThread whose network job is cut: its exchange is the REAL default one
(CoinGecko) and the cell fills that exchange's cache as a download would — the current quote with its time, the rates
of past days — then sends the signal QEFX sends on it (quotesUpdated / historyUpdated). So every figure, every
missing rate and every fall-back to the current rate for a recent date is the core's own: FxThread.history_rate,
fiat_value, value_str, ccy_amount_str, ExchangeBase.get_cached_spot_quote / get_historical_rate.

The rows and the amounts: a transaction older than the provider's history (no rate for its date, ever), one of a date
whose rate comes with the history download, one of a day and a half ago (no rate of its day ever: the core falls back
to the current rate for a date of the last two days, while QEFX.isRecent — one day — is false), one of an hour ago (a
recent date: the current rate stands in for the day's rate), and an unconfirmed one (timestamp 0). The steps, in one
scene, without reopening anything (acceptance 3): no quote (the first seconds of a launch, offline), a quote too old
(after a sleep longer than the quote's life), a fresh quote, then the history downloaded. Historic rates on (the
default) and off.

Expected values: literals computed by hand from MADE-UP rates (not market data) — the amount in sat over the sats of a
bitcoin times the rate, with the currency's two decimals; a History row's figure compact in both of its branches (no
thousands separator, no sign but a minus — the row holds its height, track fiat-show, plan v3), the transaction page's
amount with the thousands separated by a space (one look with the home card, BR-362) — never read from the code under
test. Heights: the list row's default height at the text size of 100 % (m3.listItemTwoLineHeight, the
design's value), as a literal.

TestHistoryRows (acceptance 1, 3, 4), TestTransactionAmount (acceptance 2, 3). No cell reads a product file as text.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

_DRIVER = r'''
import json, os, sys, time
from decimal import Decimal
sys.path.insert(0, sys.argv[1])
args = json.loads(open(sys.argv[2], encoding='utf-8').read())
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, QCoreApplication, QEvent, QAbstractListModel, QModelIndex, Qt,
                          pyqtProperty, pyqtSignal, pyqtSlot, qInstallMessageHandler)
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum import constants
constants.BitcoinRegtest.set_as_network()
from electrum.simple_config import SimpleConfig
from electrum.exchange_rate import FxThread, CoinGecko
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qefx import QEFX
from electrum.gui.qml.qetypes import QEAmount

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
messages = []
qInstallMessageHandler(lambda _t, _c, text: messages.append(text))

class Dummy(QObject):
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')

config = SimpleConfig({'electrum_path': args['tmp']})
config.BTC_AMOUNTS_DECIMAL_POINT = 0
config.GUI_QML_M3_THEME = 'light'
config.FX_USE_EXCHANGE_RATE = True
config.FX_CURRENCY = args['ccy']
config.FX_HISTORY_RATES = args['historic']
qeconfig = QEConfig(config)

class StandFxThread(FxThread):
    """FxThread without its network job and its disk cache: the currency and the switches from the config, the REAL
    default exchange object, whose cache the cell fills; every rate and value method is FxThread's own"""
    def __init__(self, config):
        self.config = config
        self.ccy = self.get_currency()
        self.history_used_spot = False
        self.exchange = CoinGecko(lambda **_k: None, lambda: None)
    def trigger_update(self):
        pass
    def on_quotes(self, *, received_new_data=False):
        pass

fxthread = StandFxThread(config)
qefx = QEFX(fxthread, config, is_android=False)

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

class Page(QObject):  # what the scene's amounts read: one QEAmount per transaction page
    def __init__(self, sats):
        super().__init__()
        self._a = QEAmount(amount_sat=sats, parent=self)
    @pyqtProperty(QEAmount, constant=True)
    def amount(self): return self._a

class Daemon(QObject):
    def __init__(self, fx):
        super().__init__()
        self._fx = fx
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

history = History(args['rows'])
page = Page(args['sats'])
keep = [AppController(), Daemon(qefx), history, page]
engine = QQmlEngine()
ctx = engine.rootContext()
for name, obj in (('Config', qeconfig), ('AppController', keep[0]), ('Daemon', keep[1]), ('historyRows', history),
                  ('page', page)):
    ctx.setContextProperty(name, obj)
ctx.setContextProperty('FixedFont', 'PT Mono')
ctx.setContextProperty('stamps', args['stamps'])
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

def settle(s):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

ex = fxthread.exchange
out = []
settle(0.4)
start = sorted(set(x for x in messages if 'pipewire' not in x))   # the messages of the scene's load
for step in args['steps']:
    seen = len(messages)
    if 'quote' in step:   # the quote of a download: the cache and its time, then the signal (FxThread.on_quotes)
        ex._quotes = {args['ccy']: Decimal(step['quote'])}
        ex._quotes_timestamp = time.time() - step.get('age', 0)
        qefx.quotesUpdated.emit()
    if 'history' in step:  # the history of a download (ExchangeBase.get_historical_rates_safe), then the signal
        ex._history = {args['ccy']: dict(step['history'])}
        qefx.historyUpdated.emit()
    settle(0.3)
    m = json.loads(w.measure())
    m['name'] = step['name']
    m['messages'] = sorted(set(x for x in messages[seen:] if 'pipewire' not in x))
    out.append(m)
print('JSON ' + json.dumps({'steps': out, 'start_messages': start}))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 1600
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    Column {
        width: parent.width
        Repeater {
            id: rows
            model: historyRows
            delegate: M3HistoryDelegate { width: app.width }
        }
        Repeater {
            id: amounts
            model: stamps
            delegate: ColumnLayout {
                width: app.width
                M3Amount { amount: page.amount; timestamp: modelData; role: 'headlineMedium'; Layout.alignment: Qt.AlignHCenter }
            }
        }
    }
    // the texts a person sees under an item: every visible text that is not empty
    function texts(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.text !== undefined && item.font !== undefined && item.contentWidth !== undefined && item.text !== '')
            acc.push(item.textFormat === Text.StyledText ? item.text.replace(/<[^>]*>/g, '') : item.text)
        var kids = item.children
        for (var i = 0; i < kids.length; i++)
            texts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            texts(item.contentItem, acc)
        return acc
    }
    function measure() {
        var r = { rows: [], amounts: [] }
        for (var i = 0; i < rows.count; i++) {
            var row = rows.itemAt(i)
            r.rows.push({ texts: texts(row, []), fiat: row._fiatText, h: row.height })
        }
        for (var j = 0; j < amounts.count; j++)
            r.amounts.push({ texts: texts(amounts.itemAt(j), []) })
        return JSON.stringify(r)
    }
}
'''

CCY = 'CZK'
SATS = 150000                      # each row and each amount: 0.0015 BTC
QUOTE = '2000000'                  # made-up CZK per bitcoin: 150 000 sat -> 3000.00 CZK (row), 3 000.00 CZK
DAY_RATE = '1800000'               # made-up CZK per bitcoin of the dated row's day: -> 2700.00 / 2 700.00 CZK
ROW_HEIGHT = 72                    # a History row at the text size of 100 % (m3.listItemTwoLineHeight)

# the hand figures (track fiat-show, plan v3): a History row's figure compact in both branches (no separator, no «+»);
# the amount of the transaction page (M3Amount) with its thousands separated by a space
AT_QUOTE, AT_DAY = '3 000.00 CZK', '2 700.00 CZK'
ROW_QUOTE, ROW_DAY = '3000.00 CZK', '2700.00 CZK'


def _ts(y, mo, d, h=12):
    return int(datetime(y, mo, d, h).timestamp())   # local time, as qefx makes the date of a timestamp


OLD = _ts(2024, 6, 15)     # older than the provider's history (the cell never gives a rate for its day)
DATED = _ts(2025, 3, 10)   # its day's rate comes with the history download
DATED_DAY = '2025-03-10'


def _rows(day_half, recent):
    return [dict(label='Old', sats=SATS, ts=OLD, date='2024-06-15 12:00', conf=1000, section='older'),
            dict(label='Dated', sats=SATS, ts=DATED, date='2025-03-10 12:00', conf=500, section='older'),
            dict(label='Day and a half', sats=SATS, ts=day_half,
                 date=datetime.fromtimestamp(day_half).strftime('%Y-%m-%d %H:%M'), conf=200, section='older'),
            dict(label='Recent', sats=SATS, ts=recent, date='today', conf=6, section='today'),
            dict(label='Unconfirmed', sats=SATS, ts=0, date='', conf=0, section='mempool')]


STEPS = [dict(name='no quote'),
         dict(name='stale quote', quote=QUOTE, age=601),     # older than the quote's life of 600 s: no rate
         dict(name='quote', quote=QUOTE),
         dict(name='history', history={DATED_DAY: DAY_RATE})]


def _run(historic):
    now = int(time.time())
    day_half, recent = now - 36 * 3600, now - 3600   # a date of the last two days but not of the last 24 hours; an hour
    tmp = tempfile.mkdtemp(prefix='fiat-nan-')
    try:
        a = dict(m3=M3, scene=_SCENE, tmp=tmp, ccy=CCY, historic=historic, sats=SATS, rows=_rows(day_half, recent),
                 stamps=[OLD, DATED, day_half, recent, 0], steps=STEPS)
        path = os.path.join(tmp, 'args.json')
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(a, fh)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material', QT_SCALE_FACTOR='1')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, path], capture_output=True, text=True, env=env,
                              timeout=600, cwd=ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        err = '\n'.join(x for x in proc.stderr.splitlines() if ' | D | ' not in x and ' | I | ' not in x)
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {err[-6000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


def _fiat_texts(texts):
    """the fiat lines among the texts a person sees: a figure with the currency code, or a placeholder"""
    return [t for t in texts if CCY in t or 'NaN' in t or 'No data' in t]


_RUNS = {}


def _steps(historic):
    if historic not in _RUNS:
        _RUNS[historic] = _run(historic)
    return {s['name']: s for s in _RUNS[historic]['steps']}


# per step, the fiat line of each row / amount: old, dated, a day and a half, recent, unconfirmed ([] = no line).
# The day and a half on: no rate of its day, the core falls back to the quote for a date of the last two days.
# The day and a half off: no line at any step — older than one day, so not recent (QEFX.isRecent), no current-rate line
NONE5 = [[], [], [], [], []]
ROWS_ON = {'no quote': NONE5, 'stale quote': NONE5,
           'quote': [[], [], [ROW_QUOTE], [ROW_QUOTE], [ROW_QUOTE]],
           'history': [[], [ROW_DAY], [ROW_QUOTE], [ROW_QUOTE], [ROW_QUOTE]]}
ROWS_OFF = {'no quote': NONE5, 'stale quote': NONE5,
            'quote': [[], [], [], [ROW_QUOTE], [ROW_QUOTE]],
            'history': [[], [], [], [ROW_QUOTE], [ROW_QUOTE]]}
AMOUNTS_ON = {'no quote': NONE5, 'stale quote': NONE5,
              'quote': [[], [], [AT_QUOTE], [AT_QUOTE], [AT_QUOTE]],
              'history': [[], [AT_DAY], [AT_QUOTE], [AT_QUOTE], [AT_QUOTE]]}
AMOUNTS_OFF = {'no quote': NONE5, 'stale quote': NONE5,
               'quote': [[], [], [], [AT_QUOTE], [AT_QUOTE]],
               'history': [[], [], [], [AT_QUOTE], [AT_QUOTE]]}


class TestHistoryRows(unittest.TestCase):
    """acceptance 1, 3, 4: a History row shows its figure or no fiat line; the figure comes with the quote / the
    history in the same list; the row keeps its default height"""

    def _check(self, historic, expected):
        steps = _steps(historic)
        self.assertEqual(list(steps), [s['name'] for s in STEPS])
        self.assertEqual(_RUNS[historic]['start_messages'], [])
        for name, want in expected.items():
            with self.subTest(historic=historic, step=name):
                got = [_fiat_texts(r['texts']) for r in steps[name]['rows']]
                self.assertEqual(got, want)
                self.assertEqual([r['h'] for r in steps[name]['rows']], [ROW_HEIGHT] * 5)
                self.assertEqual(steps[name]['messages'], [])

    def test_historic_on(self):
        self._check(True, ROWS_ON)

    def test_historic_off(self):
        self._check(False, ROWS_OFF)


class TestTransactionAmount(unittest.TestCase):
    """acceptance 2, 3: the amount of the transaction page (a timestamp, and 0 for an unconfirmed transaction) shows its
    figure or no fiat line; the figure comes with the quote / the history on the open page"""

    def _check(self, historic, expected):
        steps = _steps(historic)
        self.assertEqual(_RUNS[historic]['start_messages'], [])
        for name, want in expected.items():
            with self.subTest(historic=historic, step=name):
                self.assertEqual([_fiat_texts(a['texts']) for a in steps[name]['amounts']], want)
                self.assertEqual(steps[name]['messages'], [])

    def test_historic_on(self):
        self._check(True, AMOUNTS_ON)

    def test_historic_off(self):
        self._check(False, AMOUNTS_OFF)


if __name__ == '__main__':
    unittest.main()
