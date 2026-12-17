"""Platurum, track can-receive (BR-289; plan v3 §0 → v2 D6, Q4): the real LnurlWithdrawDialog.qml over a REAL
QERequestDetails (its `lnurlRequestWithdrawal` slot, `busy`, `lnurlData`), the real QEConfig, and a stand-in wallet shaped
as QEWallet (the notify of `lightningCanReceive` is `balanceChanged`).

- sums above 2^31 sat (21.47483647 BTC): the wallet can receive 3 000 000 000 sat (30 BTC), the service offers up to
  4 000 000 000 — the dialog's limit and its field hold 3 000 000 000 (a QML `int` wrapped to -1 294 967 296), and the
  Withdraw button hands 3 000 000 000 to the slot (a `pyqtSlot(int)` received -1 294 967 296; measured by the plan
  checker in Docker, plan-check v1 F3);
- a new «Can receive» after opening (the wallet's balanceChanged) refreshes the limit; while the request is busy it does
  not (the classic's rule);
- the provider's minimum above 2^31 (review A P1, fix round 1; a second run of the same scene): a fixed voucher of
  2 500 000 000 sat (min = max) stays fixed and its minimum is the one «Too little incoming liquidity» compares.

The expected values are the literals the cell gives the stand-ins (never read back from the code under test).
"""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_SCRIPT = r'''
import json, os, sys, tempfile, time
from types import SimpleNamespace
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QRegularExpression, QMetaObject, Qt, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtCore import Q_ARG, Q_RETURN_ARG
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
from electrum import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qerequestdetails import QERequestDetails

M3 = os.path.join(os.getcwd(), 'electrum', 'gui', 'qml', 'components_m3')
P = json.loads(sys.argv[1])   # the run: the provider's min / max, the wallet's can-receive on opening, the steps

class Dummy(QObject):
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

class Fx(QObject):
    quotesUpdated = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(bool, constant=True)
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
    def satoshiValue(self, t, plain=True): return ''

class Wallet(QObject):  # shaped as QEWallet: lightningCanReceive(+Parts) notify with balanceChanged
    balanceChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._can = QEAmount(amount_sat=P['can'])
        # BR-541 (receive-parts-ui): M, the dialog's limit; not given = one channel, M = X
        self._parts = QEAmount(amount_sat=P.get('parts', P['can']))
    @pyqtProperty(QObject, notify=balanceChanged)
    def lightningCanReceive(self): return self._can
    @pyqtProperty(QObject, notify=balanceChanged)
    def lightningCanReceiveParts(self): return self._parts
    def setFigures(self, x, m):
        self._can = QEAmount(amount_sat=x)
        self._parts = QEAmount(amount_sat=m)
        self.balanceChanged.emit()

class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._fx = Fx()
        self._wallet = Wallet()
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._wallet

def pump(ms=60):
    t0 = time.monotonic()
    while time.monotonic() - t0 < ms / 1000:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.003)

config = SimpleConfig({'electrum_path': tempfile.mkdtemp(prefix='electrum-unittest-can-receive-lnurl-')})
config.BTC_AMOUNTS_DECIMAL_POINT = 0
QEConfig.instance = None
q = QEConfig(config)

asked = []
class Stop(Exception):
    pass
def create_request(*, amount_sat, message, exp_delay, address):
    asked.append(amount_sat)
    raise Stop('the cell stops here')
details = QERequestDetails()
from electrum.lnurl import LNURL3Data
# upstream-490 D3: the object itself (upstream #11384), as on_pi_resolved keeps it
details._lnurlData = LNURL3Data(callback_url='https://example.org/cb', k1='00', default_description='test',
                                min_withdrawable_sat=P['min'], max_withdrawable_sat=P['max'])
details._wallet = SimpleNamespace(wallet=SimpleNamespace(create_request=create_request), name='w')
errors = []
details.lnurlError.connect(lambda code, msg: errors.append(code))

engine = QQmlEngine()
ctx = engine.rootContext()
daemon = Daemon()
ctx.setContextProperty('Config', q)
ctx.setContextProperty('AppController', AppController())
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('FixedFont', 'PT Mono')
ctx.setContextProperty('RealDetails', details)
qml = ('import "%s"\nimport "%s"\n' % (QUrl.fromLocalFile(M3).toString(),
                                        QUrl.fromLocalFile(os.path.join(M3, 'controls')).toString()) + r"""
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
ApplicationWindow {
    id: app
    width: 360
    height: 1600
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    property var dlg: null
    Component.onCompleted: {
        var c = Qt.createComponent(Qt.resolvedUrl('LnurlWithdrawDialog.qml'))
        if (c.status !== Component.Ready) { console.log('LNURL ' + c.errorString()); return }
        dlg = c.createObject(app, { requestDetails: RealDetails })
        dlg.open()
    }
    function findField(item) {
        if (!item) return null
        if (item.btcfield !== undefined && item.textAsSats !== undefined) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var r = findField(kids[i]); if (r) return r }
        if (item.contentItem && item.contentItem !== item) return findField(item.contentItem)
        return null
    }
    function findNotice(item, prefix) {
        if (!item) return null
        if (item.iconStyle !== undefined && item.compact !== undefined && typeof item.text === 'string'
                && item.text.indexOf(prefix) === 0) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var r = findNotice(kids[i], prefix); if (r) return r }
        if (item.contentItem && item.contentItem !== item) return findNotice(item.contentItem, prefix)
        return null
    }
    function withdrawButton() {
        var bs = dlg ? dlg.buttons : []
        for (var i = 0; i < bs.length; i++)
            if (bs[i].text === 'Receive') return bs[i]
        return null
    }
    function withdraw() {
        var b = withdrawButton()
        if (!b) return false
        b.clicked()
        return true
    }
    // BR-595 (track withdraw-wait): the text of the window's line under the amount (null: not shown)
    function lineText() {
        var t = findNamedLine(dlg ? dlg.contentItem : null)
        return JSON.stringify(t && t.parent.visible ? t.text : null)
    }
    function findNamedLine(item) {
        if (!item) return null
        if (item.objectName === 'withdrawLineText') return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var r = findNamedLine(kids[i]); if (r) return r }
        if (item.contentItem && item.contentItem !== item) return findNamedLine(item.contentItem)
        return null
    }
    function limits() {
        var f = findField(dlg ? dlg.contentItem : null)
        var n = findNotice(dlg ? dlg.contentItem : null, 'Amount must be between')
        var b = withdrawButton()
        return JSON.stringify({ pmin: dlg ? dlg.providerMinWithdrawable : null,
                                pmax: dlg ? dlg.providerMaxWithdrawable : null,
                                emin: dlg ? dlg.effectiveMinWithdrawable : null,
                                emax: dlg ? dlg.effectiveMaxWithdrawable : null,
                                insufficient: dlg ? dlg.insufficientLiquidity : null,
                                readOnly: f ? f.btcfield.readOnly : null, between: n ? n.visible : null,
                                enabled: b ? b.enabled : null })
    }
    function noticeText(prefix) {
        var n = findNotice(dlg ? dlg.contentItem : null, prefix)
        return n && n.visible ? n.text : null
    }
    function state() {
        var f = findField(dlg ? dlg.contentItem : null)
        return JSON.stringify({ can: dlg ? dlg.walletCanReceive : null, max: dlg ? dlg.effectiveMaxWithdrawable : null,
                                sats: f && f.textAsSats ? f.textAsSats.satsInt : null, valid: dlg ? dlg.valid : null,
                                warn: dlg ? dlg.liquidityWarning : null })
    }
    // BR-541 (receive-parts-ui, fix round 1): the person types an amount into the editable field (as the step 'set' of
    // test_qml_amount_units.py: the field's text; the field parses it and hands out textAsSats)
    function typeAmount(t) {
        var f = findField(dlg ? dlg.contentItem : null)
        if (!f) return false
        f.text = t
        return true
    }
    // BR-541 (receive-parts-ui): the texts of the three notices (null: not shown)
    function notices() {
        return JSON.stringify({ tooLittle: noticeText('Too little incoming liquidity'),
                                between: noticeText('Amount must be between'),
                                larger: noticeText('The maximum withdrawable amount') })
    }
}
""")
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(M3, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)
pump(300)

def call(name):
    r = QMetaObject.invokeMethod(w, name, Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'))
    return json.loads(r.toVariant() if hasattr(r, 'toVariant') else r)

out = {'opened': call('state'), 'limits': {'opened': call('limits')}, 'notices': {'opened': call('notices')}}
for step in P['steps']:
    name = step[0]
    if step[1] == 'type':   # BR-541 (fix round 1): [name, 'type', text] — an amount typed into the field
        r = QMetaObject.invokeMethod(w, 'typeAmount', Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'),
                                     Q_ARG('QVariant', step[2]))
        if not (r.toVariant() if hasattr(r, 'toVariant') else r):
            print('JSON ' + json.dumps({'error': 'no amount field to type into'}))
            sys.stdout.flush()
            os._exit(0)
    else:                   # [name, X, busy, M]: the wallet's balanceChanged with these figures (M not given: M = X)
        can, busy = step[1], step[2]
        if details._busy != busy:
            details._busy = busy
            details.busyChanged.emit()
        daemon.currentWallet.setFigures(can, step[3] if len(step) > 3 else can)
    pump(100)
    out[name] = call('state')
    out['limits'][name] = call('limits')
    out['notices'][name] = call('notices')
r = QMetaObject.invokeMethod(w, 'withdraw', Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'))
pump(100)
out['pressed'] = r.toVariant() if hasattr(r, 'toVariant') else r
out['asked'] = asked
out['errors'] = errors
out['line'] = call('lineText')
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''


def _run(params):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _SCRIPT, json.dumps(params)], capture_output=True, text=True, env=env,
                          cwd=ROOT, timeout=300)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if proc.returncode != 0 or not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-3000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    return out


class TestLnurlWithdrawAbove21Btc(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # opened at 3 000 000 000; then 2 500 000 000; busy: 1 000 000 (not taken); not busy: 3 000 000 000; Withdraw
        cls.out = _run({'min': 1000, 'max': 4_000_000_000, 'can': 3_000_000_000,
                        'steps': [['refreshed', 2_500_000_000, False], ['busy', 1_000_000, True],
                                  ['again', 3_000_000_000, False]]})

    def test_30_btc_held_as_the_limit_and_in_the_field(self):
        # the wallet can receive 3 000 000 000, the service offers 4 000 000 000: the limit is the wallet's
        self.assertEqual({'can': 3_000_000_000, 'max': 3_000_000_000, 'sats': 3_000_000_000, 'valid': True, 'warn': True},
                         self.out['opened'])

    def test_a_new_can_receive_refreshes_the_limit(self):
        self.assertEqual((2_500_000_000, 2_500_000_000, 2_500_000_000),
                         tuple(self.out['refreshed'][k] for k in ('can', 'max', 'sats')))

    def test_not_while_busy(self):
        self.assertEqual((2_500_000_000, 2_500_000_000), tuple(self.out['busy'][k] for k in ('can', 'max')))
        self.assertEqual((3_000_000_000, 3_000_000_000), tuple(self.out['again'][k] for k in ('can', 'max')))

    def test_withdraw_hands_the_slot_30_btc(self):
        self.assertEqual(True, self.out['pressed'])
        self.assertEqual([3_000_000_000], self.out['asked'])
        # BR-595 (track withdraw-wait, plan v1 D6): the stand-in's create_request stops the request there; the window
        # stays and says why in its line (no message dialog)
        self.assertEqual([], self.out['errors'])
        self.assertEqual('Failed to create payment request for withdrawal: the cell stops here', self.out['line'])


class TestLnurlFixedVoucherAbove21Btc(unittest.TestCase):
    """review A P1 (fix round 1): the provider's MINIMUM above 2^31 — a fixed voucher of 25 BTC (min = max =
    2 500 000 000 sat; a QML `int` wraps it to 2 500 000 000 - 4 294 967 296 = -1 794 967 296, and the minimum becomes 1).
    By hand: the effective minimum is max(2 500 000 000, 1) = 2 500 000 000; with can-receive 3 000 000 000 the limit is
    min(2 500 000 000, 3 000 000 000) = 2 500 000 000, it fits (2 500 000 000 > 3 000 000 000 is false), the amount is
    fixed (min = max: the field read-only, no «between» notice); with can-receive 2 200 000 000 the limit is 2 200 000 000
    and the minimum does not fit (2 500 000 000 > 2 200 000 000): «Too little incoming liquidity», Withdraw disabled."""

    @classmethod
    def setUpClass(cls):
        # opened at 3 000 000 000; then 2 200 000 000 (too little); then 3 000 000 000 again; Withdraw
        cls.out = _run({'min': 2_500_000_000, 'max': 2_500_000_000, 'can': 3_000_000_000,
                        'steps': [['short', 2_200_000_000, False], ['back', 3_000_000_000, False]]})

    FITS = {'pmin': 2_500_000_000, 'pmax': 2_500_000_000, 'emin': 2_500_000_000, 'emax': 2_500_000_000,
            'insufficient': False, 'readOnly': True, 'between': False, 'enabled': True}

    def test_25_btc_minimum_held_the_amount_fixed(self):
        self.assertEqual(self.FITS, self.out['limits']['opened'])
        self.assertEqual(2_500_000_000, self.out['opened']['sats'])
        self.assertEqual(self.FITS, self.out['limits']['back'])

    def test_too_little_liquidity_for_the_25_btc_minimum(self):
        self.assertEqual({'pmin': 2_500_000_000, 'pmax': 2_500_000_000, 'emin': 2_500_000_000, 'emax': 2_200_000_000,
                          'insufficient': True, 'readOnly': True, 'between': False, 'enabled': False},
                         self.out['limits']['short'])

    def test_withdraw_hands_the_slot_25_btc(self):
        self.assertEqual(True, self.out['pressed'])
        self.assertEqual([2_500_000_000], self.out['asked'])
        self.assertEqual([], self.out['errors'])   # BR-595 (withdraw-wait, plan v1 D6): in the window's line instead
        self.assertEqual('Failed to create payment request for withdrawal: the cell stops here', self.out['line'])


def _plain(text):
    return (text or '').replace('\u00a0', ' ').replace('\u2066', '').replace('\u2069', '')


class TestLnurlWithdrawUpToM(unittest.TestCase):
    """BR-541 (plan receive-parts-ui v1 D4 + check E3, E6): the dialog's limit is M (lightningCanReceiveParts), the brief's
    wallet: X = 236 000, M = max(236 000, 78/100 of 336 000) = 262 080 (literals of the brief). The service offers 1 ..
    300 000: the limit and the field 262 080 (exact: the «between» note says 262 080 without «≈»), «≈ 262 080 sat» in the
    warning; balanceChanged to (236 000, 250 000): 250 000; busy and balanceChanged to (236 000, 240 000): still 250 000;
    back to (236 000, 262 080): 262 080, Withdraw asks the slot 262 080. A fixed voucher of 262 081 (one sat above M):
    «Too little incoming liquidity», «Can receive: ≈ 262 080 sat», Withdraw disabled. One channel (X = M = 236 000): the
    limit 236 000, no «≈»."""

    @classmethod
    def setUpClass(cls):
        cls.out = _run({'min': 1, 'max': 300_000, 'can': 236_000, 'parts': 262_080,
                        'steps': [['moved', 236_000, False, 250_000], ['busy', 236_000, True, 240_000],
                                  ['back', 236_000, False, 262_080]]})
        cls.voucher = _run({'min': 262_081, 'max': 262_081, 'can': 236_000, 'parts': 262_080, 'steps': []})
        cls.one = _run({'min': 1, 'max': 300_000, 'can': 236_000, 'parts': 236_000, 'steps': []})

    def test_the_limit_is_m(self):
        o = self.out['opened']
        self.assertEqual((262_080, 262_080, 262_080, True, True),
                         (o['can'], o['max'], o['sats'], o['valid'], o['warn']))

    def test_e6_the_limit_that_decides_is_exact_the_texts_say_about(self):
        o = self.out['opened']
        self.assertEqual('Amount must be between 1 and 262 080 sat', _plain(self.out['notices']['opened']['between']))
        self.assertEqual('The maximum withdrawable amount (300 000 sat) is larger than what your channels can receive '
                         '(≈ 262 080 sat). You may need to do a submarine swap to increase your incoming liquidity.',
                         _plain(self.out['notices']['opened']['larger']))

    def test_e3_balance_changed_moves_the_limit_not_while_busy(self):
        self.assertEqual((250_000, 250_000, 250_000), tuple(self.out['moved'][k] for k in ('can', 'max', 'sats')))
        self.assertEqual((250_000, 250_000), tuple(self.out['busy'][k] for k in ('can', 'max')))
        self.assertIn('(≈ 250 000 sat)', _plain(self.out['notices']['moved']['larger']))
        self.assertEqual((262_080, 262_080, 262_080), tuple(self.out['back'][k] for k in ('can', 'max', 'sats')))

    def test_withdraw_asks_m(self):
        self.assertEqual(True, self.out['pressed'])
        self.assertEqual([262_080], self.out['asked'])

    def test_above_m_cannot(self):
        v, lim = self.voucher['notices']['opened'], self.voucher['limits']['opened']
        self.assertEqual((True, False), (lim['insufficient'], lim['enabled']))
        self.assertIn('Can receive: ≈ 262 080 sat', _plain(v['tooLittle']))
        self.assertIn('Minimum withdrawal amount: 262 081 sat', _plain(v['tooLittle']))

    def test_one_channel_the_limit_is_x_without_sign(self):
        o = self.one['opened']
        self.assertEqual((236_000, 236_000, 236_000), (o['can'], o['max'], o['sats']))
        larger = self.one['notices']['opened']['larger']
        self.assertIn('(236 000 sat)', _plain(larger))
        self.assertNotIn('\u2248', larger)


class TestLnurlWithdrawLimitsAroundM(unittest.TestCase):
    """BR-541, brief acceptance 4 «up to min(the service's limit, M); above M — not» (fix round 1: review A №1, №2,
    review B F1). The brief's wallet: X = 236 000, M = 262 080 (the brief's literals). By hand:
    - typed: the service offers 1 .. 300 000 (an editable amount); the person types 262 081 (one sat above M) and
      270 000 — neither is valid (262 081 > 262 080), Withdraw disabled; then 262 080 — valid, Withdraw enabled, and it
      asks the slot 262 080;
    - voucher: a fixed amount of 250 000 (min = max) between X and M — enough (250 000 > 262 080 is false): no «Too
      little incoming liquidity», Withdraw enabled, the slot is asked 250 000;
    - range: the service offers 1 .. 250 000 (its maximum between X and M) — the limit and the field 250 000, no
      «larger than what your channels can receive» warning (250 000 > 262 080 is false);
    - X moves: the service offers 1 .. 500 000; opened at X 236 000, M 262 080 — the warning says «(≈ 262 080 sat)»;
      balanceChanged to X = M = 400 000 (one channel now takes it all) — «(400 000 sat)», no «≈», the limit 400 000;
      back to X 236 000, M 262 080 — «(≈ 262 080 sat)» again."""

    @classmethod
    def setUpClass(cls):
        cls.typed = _run({'min': 1, 'max': 300_000, 'can': 236_000, 'parts': 262_080,
                          'steps': [['above', 'type', '262081'], ['far', 'type', '270000'], ['at', 'type', '262080']]})
        cls.voucher = _run({'min': 250_000, 'max': 250_000, 'can': 236_000, 'parts': 262_080, 'steps': []})
        cls.range = _run({'min': 1, 'max': 250_000, 'can': 236_000, 'parts': 262_080, 'steps': []})
        cls.moves = _run({'min': 1, 'max': 500_000, 'can': 236_000, 'parts': 262_080,
                          'steps': [['one', 400_000, False, 400_000], ['two', 236_000, False, 262_080]]})

    def test_a_typed_amount_above_m_is_refused(self):
        t = self.typed
        # (the field holds what was typed: the state is produced, not assumed)
        self.assertEqual((262_081, False, False),
                         (t['above']['sats'], t['above']['valid'], t['limits']['above']['enabled']))
        self.assertEqual((270_000, False, False), (t['far']['sats'], t['far']['valid'], t['limits']['far']['enabled']))

    def test_a_typed_m_is_withdrawn(self):
        t = self.typed
        self.assertEqual((262_080, True, True), (t['at']['sats'], t['at']['valid'], t['limits']['at']['enabled']))
        self.assertEqual([262_080], t['asked'])

    def test_a_voucher_between_x_and_m_is_withdrawn(self):
        lim = self.voucher['limits']['opened']
        self.assertEqual((False, True), (lim['insufficient'], lim['enabled']))
        self.assertIsNone(self.voucher['notices']['opened']['tooLittle'])
        self.assertEqual([250_000], self.voucher['asked'])

    def test_a_service_max_between_x_and_m_gets_no_warning(self):
        o = self.range['opened']
        self.assertEqual((250_000, 250_000, False), (o['max'], o['sats'], o['warn']))
        self.assertIsNone(self.range['notices']['opened']['larger'])

    def test_x_read_again_on_balance_changed(self):
        n = self.moves['notices']
        self.assertIn('(≈ 262 080 sat)', _plain(n['opened']['larger']))
        self.assertEqual((400_000, 400_000), tuple(self.moves['one'][k] for k in ('can', 'max')))
        self.assertIn('(400 000 sat)', _plain(n['one']['larger']))
        self.assertNotIn('\u2248', n['one']['larger'])
        self.assertIn('(≈ 262 080 sat)', _plain(n['two']['larger']))
