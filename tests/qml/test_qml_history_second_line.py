"""Platurum, track max-and-history (BR-70): the history row's second line on a 360 dp phone shows what matters.

Behaviour (real objects; the expected values are literals from the brief and the track's emulator session, never taken
from the code): the REAL HomeTab of components_m3 — its «Недавние» card of REAL M3HistoryDelegate rows — offscreen Qt in
a subprocess with the app's Material style, Roboto and the fixed font PT Mono, on a 360 dp window, in Russian (a
translator that knows the strings below, written by hand from the fork's catalog), over a stand-in history model whose
rows carry what the core's model gives (the status texts the Russian app showed on the emulator, typed by hand).

At the base (emulator, 100 %, 360 dp) the second line of three rows was cut: «Родительская транза…» (the status lost),
«Не подтверждено […» (the fee rate lost), «Ончейн · 2026-09-…» (the day of an older confirmed row lost).

- TestSecondLineAt100: x1 (100 % with the phone at 1.0). Those three rows show their whole second line, wrapped onto
  more lines (nothing elided, inside the row), and are higher than a one-line row; the rows whose line fits keep one line
  and the height of today (72); every amount is whole, at its full 100 % size (titleMedium, 16 px), drawn at the same
  place as in a card where every row fits; the card is exactly as high as its rows together (nothing clipped), and it
  starts where it starts with rows that fit (it only grows downwards).
- TestRowsThatFitAt100: x1, five rows whose second line fits: all 72 high, the card 5 x 72, one line each (as today).
- TestGrownRowAt200: x2 (200 % x 1.0), Russian: a card with grown rows is as high as its rows together, its last row
  ends inside it, the card starts where a card of fitting rows starts (nothing goes over the balance above it), the
  amounts are whole. Fix round 1 (review B, P-1): a state takes at most three lines; the states that need more at
  x2 (asserted: the three long ones) show a beginning of the state followed by "…", drawn whole on three lines, the
  beginning found by a SECOND implementation in the scene (a linear scan with a separate Text of the state's font
  and width); the others are shown whole.
- TestStateAtMostThreeLinesAt400 (P-1): x4 (200 % x 2.0), Russian: no row taller than three lines of state (the M3 type
  scale times four, a hand literal) and none as tall as a phone's window; the long status ends with a visible "…".
- TestRowChangedAfterLoad (review B, I-1): a row's state changed by the model AFTER the card was laid out (a local row
  becoming the parent-unconfirmed status), then the text size changed to 200 %: after each change the card is exactly
  as high as its rows together, every row created, the last one ending at the card's bottom.
- TestStateRefittedAfterAWidthChange (P-1): x2, the window's width changed after the card was laid out, narrower,
  then wider, while the long states still need more than three lines (asserted): every state is shown again whole or
  as the second implementation's beginning for the new width, drawn whole.
- TestOneLineRowAbove100 (review B, I-2): 200 % on a 600 dp window, where every state of the fitting rows takes one
  line (asserted): each row has exactly the one-line height of the M3 type scale times two (a hand literal).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# (context, source) -> the Russian text (hand-written from the fork's catalog contrib/platurum/locale/po/ru_RU.po)
RU = {
    ('BalanceSummary', 'On-chain'): 'Ончейн',
    ('BalanceSummary', 'Lightning'): 'Лайтнинг',
    ('HistoryItemDelegate', '<no label>'): '<без метки>',
    ('M3HistoryDelegate', '%1 conf.'): '%1 подтв.',
    ('HomeTab', 'Recent'): 'Недавние',
    ('HomeTab', 'All'): 'Все',
}

PARENT = 'Родительская транзакция не подтверждена'  # the core's status, as the Russian app showed it
UNCONFIRMED_FEE = 'Не подтверждено [16.2 sat/vB]'  # an outgoing unconfirmed row with its fee rate
OLDER_DATE = '2026-09-21 14:43'  # the date the core's model formats for an older section

# the rows of the stand-in model: label, sats, date role, confirmations, section, lightning
CUT_ROWS = [
    ('Parent unconfirmed', 777000, PARENT, 0, 'mempool'),
    ('Paid the carpenter', -10002289, UNCONFIRMED_FEE, 0, 'mempool'),
    ('Salary for October', 123456789, OLDER_DATE, 101, 'older'),
    ('Two confirmations', 45000000, '14:44', 2, 'yesterday'),
    ('Rent back', 2100000, 'Thu 12, 14:44', 51, 'lastweek'),
]
FIT_ROWS = [
    ('Coffee with a friend', 150000, 'Локально', 0, 'local'),
    ('Refund', 48000000, 'Локально', 0, 'local'),
    ('Two confirmations', 45000000, '14:44', 2, 'yesterday'),
    ('Rent back', 2100000, 'Thu 12, 14:44', 51, 'lastweek'),
    ('Salary for November', 123456789, 'Локально', 0, 'local'),
]

_SCRIPT = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[4])
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, QTranslator, QAbstractListModel, QModelIndex, Qt, QVariant,
                          pyqtProperty, pyqtSignal, pyqtSlot)
from PyQt6.QtGui import QGuiApplication, QFont, QFontDatabase
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum.gui.qml.qetypes import QEAmount

m3dir, scene, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
RU = {(c, s): t for c, s, t in args['ru']}


class Dummy(QObject):
    pass


class Translator(QTranslator):
    def translate(self, context, source_text, disambiguation, n):
        return RU.get((context, source_text), source_text)


class Config(QObject):
    m3TextScaleChanged = pyqtSignal()
    baseUnitChanged = pyqtSignal()
    thousandsSeparatorChanged = pyqtSignal()
    def __init__(self, scale):
        super().__init__()
        self._scale = scale
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self): return self._scale
    def set_scale(self, scale):  # the text size setting changed in the app
        self._scale = scale
        self.m3TextScaleChanged.emit()
    @pyqtProperty(str, constant=True)
    def baseUnit(self): return 'sat'
    @pyqtProperty(bool, constant=True)
    def useGossip(self): return True
    @pyqtProperty(bool, constant=True)
    def userKnowsPressAndHold(self): return True
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def formatSats(self, v, with_unit=False):
        return str(v.satsInt) if hasattr(v, 'satsInt') else '0'
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def formatMilliSats(self, v, with_unit=False): return '0'


class Fx(QObject):
    enabledUpdated = pyqtSignal()
    quotesUpdated = pyqtSignal()
    historyUpdated = pyqtSignal()
    historicRatesChanged = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return ''
    @pyqtSlot(int, result=bool)
    def isRecent(self, t): return False


class History(QAbstractListModel):  # the stand-in of QETransactionListModel: the roles the delegate reads
    countChanged = pyqtSignal()
    ROLES = ('lightning', 'label', 'value', 'date', 'timestamp', 'confirmations', 'section', 'complete', 'key')
    def __init__(self, rows):
        super().__init__()
        self._rows = [dict(lightning=False, label=label, value=QEAmount(amount_sat=sats, parent=self), date=date,
                           timestamp=0, confirmations=conf, section=section, complete=True, key='k%d' % i)
                      for i, (label, sats, date, conf, section) in enumerate(rows)]
    def roleNames(self):
        return {Qt.ItemDataRole.UserRole + 1 + i: r.encode() for i, r in enumerate(self.ROLES)}
    def rowCount(self, parent=QModelIndex()):
        return len(self._rows)
    def data(self, index, role):
        name = self.ROLES[role - Qt.ItemDataRole.UserRole - 1]
        return self._rows[index.row()][name]
    @pyqtProperty(int, notify=countChanged)
    def count(self): return len(self._rows)
    @pyqtSlot()
    @pyqtSlot(bool)
    def initModel(self, force=False): pass
    def set_state(self, i, date, conf, section):  # as the core's model does it: dataChanged of the row's roles
        self._rows[i].update(date=date, confirmations=conf, section=section)
        ix = self.index(i, 0)
        self.dataChanged.emit(ix, ix, [Qt.ItemDataRole.UserRole + 1 + self.ROLES.index(r)
                                       for r in ('date', 'confirmations', 'section')])


class Wallet(QObject):
    balanceChanged = pyqtSignal()
    def __init__(self, rows):
        super().__init__()
        self._h = History(rows)
        self._zero = QEAmount(amount_sat=123456789, parent=self)
    @pyqtProperty(QObject, constant=True)
    def historyModel(self): return self._h
    @pyqtProperty(QEAmount, constant=True)
    def totalBalance(self): return self._zero
    @pyqtProperty(QEAmount, constant=True)
    def confirmedBalance(self): return self._zero
    @pyqtProperty(QEAmount, constant=True)
    def lightningBalance(self): return self._zero
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return True
    @pyqtProperty(bool, constant=True)
    def synchronizing(self): return False
    @pyqtProperty(str, constant=True)
    def synchronizingProgress(self): return ''
    @pyqtSlot()
    def deleteExpiredRequests(self): pass


class Daemon(QObject):
    walletLoaded = pyqtSignal()
    def __init__(self, rows):
        super().__init__()
        self._w = Wallet(rows)
        self._fx = Fx()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx


class Network(QObject):
    @pyqtProperty(bool, constant=True)
    def isConnected(self): return True
    @pyqtProperty(str, constant=True)
    def serverStatus(self): return ''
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


class AppController(QObject):
    def __init__(self, scale):
        super().__init__()
        self._scale = scale
    @pyqtSlot(result=float)
    def systemFontScale(self): return self._scale
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot()
    @pyqtSlot(str)
    def haptic(self, kind=''): pass


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
for f in ('PTMono-Regular.ttf', 'PTMono-Bold.ttf'):
    QFontDatabase.addApplicationFont(os.path.join(os.path.dirname(os.path.dirname(m3dir)), 'fonts', f))
tr = Translator()
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')  # (as qeapp.py registers it)
engine = QQmlEngine()
ctx = engine.rootContext()
objs = [Config(args['setting']), AppController(args['phone']), Daemon(args['rows']), Network()]
for name, o in zip(('Config', 'AppController', 'Daemon', 'Network'), objs):
    ctx.setContextProperty(name, o)
ctx.setContextProperty('FixedFont', 'PT Mono')
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
app.installTranslator(tr)
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)
w.setWidth(args['width'])


def settle():
    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.8:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


settle()
out = json.loads(w.measure())
out['steps'] = []
for step in args['steps']:  # changes after the card was laid out, each measured after it
    if 'state' in step:
        objs[2]._w._h.set_state(*step['state'])
    if 'setting' in step:
        objs[0].set_scale(step['setting'])
    if 'width' in step:  # the window's width changed (a phone turned, a split screen)
        w.setWidth(step['width'])
    settle()
    out['steps'].append(json.loads(w.measure()))
if args.get('grab'):
    img = w.grabWindow()
    img.save(args['grab'])
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''

_HOME = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 1600
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property var routes: ({})
    function pushPage(a, b) {}
    function pushPageOnRoot(a, b) {}
    HomeTab { id: home; anchors.fill: parent }
    function _find(item, pred) {
        if (!item)
            return null
        if (pred(item))
            return item
        var kids = item.children
        for (var i = 0; i < kids.length; i++) {
            var f = _find(kids[i], pred)
            if (f)
                return f
        }
        return null
    }
    function _texts(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.text !== undefined && item.lineCount !== undefined && item.text !== '')
            acc.push(item)
        for (var i = 0; i < item.children.length; i++)
            _texts(item.children[i], acc)
        return acc
    }
    // the second implementation of a state cut to its lines: the longest beginning (by code points, trailing spaces
    // dropped) whose text with "…" fits `lines` lines of a Text with the state's font and width; a plain linear scan
    Text { id: probe; visible: false; wrapMode: Text.Wrap; textFormat: Text.PlainText }
    function needs(text, font, width) {  // the lines the whole text takes in that width (no line limit)
        probe.font = font
        probe.width = width
        probe.text = text
        return probe.lineCount
    }
    function expected(text, font, width, lines) {
        if (needs(text, font, width) <= lines)
            return text
        var chars = Array.from(text)
        var best = ''
        for (var n = 0; n < chars.length; n++) {
            var t = chars.slice(0, n).join('').replace(/\s+$/, '') + '…'
            probe.text = t
            if (probe.lineCount <= lines)
                best = t
        }
        return best
    }
    function measure() {
        // the recent rows' list: the ListView whose delegates are history rows (they have txKey)
        var list = _find(home, function (it) { return it.model !== undefined && it.itemAtIndex !== undefined
                                                       && it.count !== undefined && it.count > 0 })
        var rows = []
        for (var i = 0; i < Math.min(list.count, 5); i++) {
            var row = list.itemAtIndex(i)
            if (!row) {  // a row the list did not create: it lies outside the card (cut off by its height)
                rows.push({ y: null, height: null, texts: [] })
                continue
            }
            var p = row.mapToItem(list, 0, 0)
            var texts = _texts(row, []).map(function (t) {
                var q = t.mapToItem(app.contentItem, 0, 0)
                var r = t.mapToItem(row, 0, 0)
                return { text: t.text, lines: t.lineCount, truncated: t.truncated, x: q.x, w: t.width,
                         top: r.y, bottom: r.y + t.contentHeight,
                         contentWidth: t.contentWidth, pixelSize: t.fontInfo.pixelSize }
            })
            // the second line of the row (M3ListItem: the row's content, its text column, the line under the headline)
            var st = row.contentItem.children[1].children[1]
            var state = { supporting: row.supporting, text: st.text, lines: st.lineCount, truncated: st.truncated,
                          bottom: st.mapToItem(row, 0, 0).y + st.contentHeight,
                          needs: needs(row.supporting, st.font, st.width),
                          expected: expected(row.supporting, st.font, st.width, 3) }
            rows.push({ y: p.y, height: row.height, texts: texts, state: state })
        }
        var top = list.mapToItem(app.contentItem, 0, 0).y
        return JSON.stringify({ listHeight: list.height, listTop: top, rows: rows })
    }
}
'''


def run(rows, setting, phone, grab=None, width=360, steps=()):
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(_HOME)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': setting, 'phone': phone, 'ru': [[c, s, t] for (c, s), t in RU.items()], 'rows': rows,
                'grab': grab, 'width': width, 'steps': list(steps)}
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=300)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    out['log'] = proc.stderr[-4000:]
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


def _row_texts(row, label):
    """the second line and the amount of a row (by their texts: the state of the stand-in row, the signed amount)"""
    by_text = {t['text']: t for t in row['texts']}
    return by_text, [t for t in row['texts'] if t['text'][:1] in '+-' and t['text'][1:].isdigit()]


def _state(label, sats, date, conf, section):
    """the second line as the brief and the emulator name it (hand-written; the Russian of the catalog)"""
    if section in ('local', 'mempool'):
        return date
    if conf < 6:
        return '%d подтв. · %s' % (conf, date)
    return 'Ончейн · ' + date


AMOUNT_RIGHT = 332  # the right edge of a row's amount at 100 % (measured at 1ceaaa158 with this scene; px)
AMOUNT_SIZE = 16  # titleMedium at 100 % (M3 type scale)
ROW_HEIGHT = 72  # a one-line history row at 100 % (as today)
ELLIPSIS = '\u2026'
MAX_LINES = 3  # fix round 1 (P-1): a state takes at most three lines (what the longest status needs at 100 %)

# a history row's height by the lines of its state, computed by hand from the Material 3 type scale (bodyLarge line 24,
# bodyMedium line 20 at 100 %) times the text scale, and 8 above and below: one line 24k + 20k + 16, more lines
# 24k + lines x 20k + 16
HEIGHT_AT_200 = {1: 104, 2: 144, 3: 184}  # k = 2
HEIGHT_AT_400 = {1: 192, 2: 272, 3: 352}  # k = 4


class TestSecondLineAt100(unittest.TestCase):

    def test_the_cut_states_wrap_and_the_amounts_stay(self):
        out = run(CUT_ROWS, 100, 1.0)
        fit = run(FIT_ROWS, 100, 1.0)
        self.assertEqual(len(out['rows']), 5)
        self.assertEqual([r['height'] is not None for r in out['rows']], [True] * 5)  # (none below the card)
        for spec, row in zip(CUT_ROWS, out['rows']):
            label, sats = spec[0], spec[1]
            with self.subTest(row=label):
                texts, amounts = _row_texts(row, label)
                state = texts[_state(*spec)]  # the whole state is the shown text
                self.assertEqual(state['truncated'], False, state)  # nothing elided
                self.assertLessEqual(state['bottom'], row['height'] - 8, (state, row['height']))  # inside the row
                if label in ('Parent unconfirmed', 'Paid the carpenter', 'Salary for October'):
                    self.assertGreater(state['lines'], 1, state)  # it wrapped (at the base: one line, cut)
                    self.assertGreater(row['height'], ROW_HEIGHT, row)
                else:
                    self.assertEqual(state['lines'], 1, state)
                    self.assertEqual(row['height'], ROW_HEIGHT, row)
                self.assertEqual([a['text'] for a in amounts], [('+' if sats > 0 else '') + str(sats)])
                amount = amounts[0]
                self.assertEqual(amount['truncated'], False, amount)
                self.assertEqual(amount['pixelSize'], AMOUNT_SIZE, amount)  # never made smaller
                self.assertAlmostEqual(amount['x'] + amount['w'], AMOUNT_RIGHT, delta=0.5, msg=amount)
        # the card is as high as its rows (the last one ends at its bottom: nothing clipped), and starts where a card
        # of rows that fit starts (it only grows downwards)
        last = out['rows'][-1]
        self.assertEqual(out['listHeight'], sum(r['height'] for r in out['rows']))
        self.assertEqual(last['y'] + last['height'], out['listHeight'])
        self.assertEqual(out['listTop'], fit['listTop'])


class TestRowsThatFitAt100(unittest.TestCase):

    def test_rows_that_fit_are_as_today(self):
        out = run(FIT_ROWS, 100, 1.0)
        self.assertEqual([r['height'] for r in out['rows']], [ROW_HEIGHT] * 5)
        self.assertEqual(out['listHeight'], 5 * ROW_HEIGHT)
        for spec, row in zip(FIT_ROWS, out['rows']):
            with self.subTest(row=spec[0]):
                texts, amounts = _row_texts(row, spec[0])
                self.assertEqual(texts[_state(*spec)]['lines'], 1)
                self.assertEqual(texts[_state(*spec)]['truncated'], False)
                self.assertEqual(amounts[0]['pixelSize'], AMOUNT_SIZE)
                self.assertAlmostEqual(amounts[0]['x'] + amounts[0]['w'], AMOUNT_RIGHT, delta=0.5, msg=amounts[0])


class TestGrownRowAt200(unittest.TestCase):

    def test_grown_rows_are_inside_the_card_and_below_the_balance(self):
        out = run(CUT_ROWS, 200, 1.0)
        fit = run(FIT_ROWS, 200, 1.0)
        # every row of the card created by its list: none lies below the card's bottom
        self.assertEqual([r['height'] is not None for r in out['rows']], [True] * 5)
        last = out['rows'][-1]
        self.assertEqual(out['listHeight'], sum(r['height'] for r in out['rows']))
        self.assertEqual(last['y'] + last['height'], out['listHeight'])  # nothing clipped at the card's bottom
        self.assertEqual(out['listTop'], fit['listTop'])  # nothing pushed up over the balance
        # the state is produced: the three long states need more than three lines at x2, the others fit in three
        self.assertEqual([r['state']['needs'] > MAX_LINES for r in out['rows']], [True, True, True, False, False])
        for spec, row in zip(CUT_ROWS, out['rows']):
            with self.subTest(row=spec[0]):
                texts, amounts = _row_texts(row, spec[0])
                state = row['state']
                self.assertEqual(state['supporting'], _state(*spec))
                self.assertEqual(state['truncated'], False, state)  # drawn whole: the "…" included
                self.assertLessEqual(state['bottom'], row['height'], (state, row['height']))
                self.assertEqual([a['truncated'] for a in amounts], [False])
                if state['needs'] > MAX_LINES:  # (asserted above for each row)
                    self.assertTrue(state['text'].endswith(ELLIPSIS), state)
                    self.assertTrue(_state(*spec).startswith(state['text'][:-1].rstrip()), state)
                    self.assertEqual(state['text'], state['expected'])  # the second implementation's beginning
                    self.assertEqual(state['lines'], MAX_LINES, state)
                    self.assertEqual(row['height'], HEIGHT_AT_200[MAX_LINES], row)
                else:
                    self.assertEqual(state['text'], _state(*spec), state)  # whole


class TestStateAtMostThreeLinesAt400(unittest.TestCase):

    def test_no_row_taller_than_three_lines_and_the_cut_ends_with_an_ellipsis(self):
        out = run(CUT_ROWS, 200, 2.0)
        rows = out['rows']
        self.assertEqual([r['height'] is not None for r in rows], [True] * 5)
        self.assertEqual(out['listHeight'], sum(r['height'] for r in rows))
        # the long status needs more than three lines at x4 (the state is produced, not guarded on)
        self.assertGreater(rows[0]['state']['needs'], MAX_LINES)
        for spec, row in zip(CUT_ROWS, rows):
            with self.subTest(row=spec[0]):
                state = row['state']
                self.assertEqual(state['supporting'], _state(*spec))
                self.assertEqual(state['truncated'], False, state)
                self.assertEqual(state['lines'], min(MAX_LINES, state['needs']), state)
                self.assertEqual(state['text'], state['expected'])  # whole, or the second implementation's beginning
                self.assertLessEqual(state['bottom'], row['height'], (state, row['height']))
                self.assertEqual(row['height'], HEIGHT_AT_400[state['lines']], row)
                self.assertLessEqual(row['height'], HEIGHT_AT_400[MAX_LINES], row)
                self.assertLess(row['height'], 740, row)  # lower than a 360 x 740 dp phone window
        parent = rows[0]['state']
        self.assertTrue(parent['text'].endswith(ELLIPSIS), parent)
        self.assertTrue(PARENT.startswith(parent['text'][:-1].rstrip()), parent)
        self.assertEqual(rows[0]['height'], HEIGHT_AT_400[3])


class TestRowChangedAfterLoad(unittest.TestCase):

    def test_the_card_follows_a_row_that_grows_after_load_and_a_text_size_change(self):
        out = run(FIT_ROWS, 100, 1.0, steps=[{'state': [0, PARENT, 0, 'mempool']}, {'setting': 200}])
        self.assertEqual(out['listHeight'], 5 * ROW_HEIGHT)  # loaded: five one-line rows
        grown, larger = out['steps']
        for name, m in (('state changed', grown), ('text size 200 %', larger)):
            with self.subTest(step=name):
                self.assertEqual([r['height'] is not None for r in m['rows']], [True] * 5)  # none below the card
                last = m['rows'][-1]
                self.assertEqual(m['listHeight'], sum(r['height'] for r in m['rows']))
                self.assertEqual(last['y'] + last['height'], m['listHeight'])  # nothing clipped at the card's bottom
                self.assertEqual(grown['rows'][0]['state']['supporting'], PARENT)  # the change reached the row
        # the changed row: the whole status on three lines at 100 % (24 + 3 x 20 + 16 = 100, by hand), the card one
        # three-line row and four one-line rows
        self.assertEqual(grown['rows'][0]['state']['text'], PARENT)
        self.assertEqual(grown['rows'][0]['state']['lines'], 3)
        self.assertEqual(grown['rows'][0]['height'], 100)
        self.assertEqual(grown['listHeight'], 100 + 4 * ROW_HEIGHT)
        # at 200 % the status is cut to three lines
        self.assertEqual(larger['rows'][0]['height'], HEIGHT_AT_200[3])


class TestOneLineStateChangedToAnotherOneLine(unittest.TestCase):
    """Track weekday-switches (review B of max-and-history, I-4): a row whose state changes after load from one one-line
    text to another one-line text (the line count, hence supportingMaxLines, stays the same) shows the NEW text — the
    change that the core's dataChanged of a newly verified row makes («Ончейн · <date>» → «3 подтв. · <time>»)."""

    def test_the_row_shows_the_new_state(self):
        out = run(FIT_ROWS, 100, 1.0, steps=[{'state': [3, '14:44', 3, 'today']}, {'state': [3, '14:50', 4, 'today']}])
        loaded = out['rows'][3]['state']
        self.assertEqual(loaded['text'], 'Ончейн · Thu 12, 14:44')  # as loaded: FIT_ROWS[3], one line
        self.assertEqual(loaded['lines'], 1)
        for step, new in zip(out['steps'], ('3 подтв. · 14:44', '4 подтв. · 14:50')):
            with self.subTest(state=new):
                state = step['rows'][3]['state']
                self.assertEqual(state['supporting'], new)  # the change reached the row
                self.assertEqual(state['lines'], 1)  # still one line (the state is produced, not guarded on)
                self.assertEqual(state['text'], new)  # and the row SHOWS it
                self.assertEqual(step['rows'][3]['height'], ROW_HEIGHT)


class TestStateRefittedAfterAWidthChange(unittest.TestCase):

    def test_a_cut_state_is_shortened_again_for_a_new_width(self):
        out = run(CUT_ROWS, 200, 1.0, steps=[{'width': 330}, {'width': 400}])
        for width, m in zip((330, 400), out['steps']):
            # the state is produced: the long status needs more than three lines at both widths
            self.assertGreater(m['rows'][0]['state']['needs'], MAX_LINES, (width, m['rows'][0]['state']))
            for spec, row in zip(CUT_ROWS, m['rows']):
                with self.subTest(width=width, row=spec[0]):
                    state = row['state']
                    self.assertEqual(state['text'], state['expected'])  # whole, or the beginning for this width
                    self.assertEqual(state['truncated'], False, state)  # drawn whole: the "…" included


class TestOneLineRowAbove100(unittest.TestCase):

    def test_a_row_whose_state_fits_has_the_one_line_height_at_200(self):
        out = run(FIT_ROWS, 200, 1.0, width=600)
        for spec, row in zip(FIT_ROWS, out['rows']):
            with self.subTest(row=spec[0]):
                self.assertEqual(row['state']['text'], _state(*spec))
                self.assertEqual(row['state']['lines'], 1, row['state'])  # the state fits one line (produced)
                self.assertEqual(row['state']['truncated'], False, row['state'])
                self.assertEqual(row['height'], HEIGHT_AT_200[1], row)  # (asserted 104 at x2 before BR-70)
        self.assertEqual(out['listHeight'], 5 * HEIGHT_AT_200[1])


if __name__ == '__main__':
    unittest.main()
