"""Platurum, track can-receive (BR-289; plan v3 §0 → v2 D6, Q4): the real LnurlWithdrawDialog.qml over a REAL
QERequestDetails (its `lnurlRequestWithdrawal` slot, `busy`, `lnurlData`), the real QEConfig, and a stand-in wallet shaped
as QEWallet (the notify of `lightningCanReceive` is `balanceChanged`).

- sums above 2^31 sat (21.47483647 BTC): the wallet can receive 3 000 000 000 sat (30 BTC), the service offers up to
  4 000 000 000 — the dialog's limit and its field hold 3 000 000 000 (a QML `int` wrapped to -1 294 967 296), and the
  Withdraw button hands 3 000 000 000 to the slot (a `pyqtSlot(int)` received -1 294 967 296; measured by the plan
  checker in Docker, plan-check v1 F3);
- a new «Can receive» after opening (the wallet's balanceChanged) refreshes the limit; while the request is busy it does
  not (the classic's rule).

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

class Wallet(QObject):  # shaped as QEWallet: lightningCanReceive notifies with balanceChanged
    balanceChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._can = QEAmount(amount_sat=3_000_000_000)
    @pyqtProperty(QObject, notify=balanceChanged)
    def lightningCanReceive(self): return self._can
    @pyqtSlot('qint64')
    def setCanReceive(self, sats):
        self._can = QEAmount(amount_sat=sats)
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
details._lnurlData = {'min_withdrawable_sat': 1000, 'max_withdrawable_sat': 4_000_000_000, 'domain': 'example.org',
                      'default_description': 'test', 'callback_url': 'https://example.org/cb', 'k1': '00'}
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
    function withdraw() {
        var bs = dlg.buttons
        for (var i = 0; i < bs.length; i++)
            if (bs[i].text === 'Withdraw...') { bs[i].clicked(); return true }
        return false
    }
    function state() {
        var f = findField(dlg ? dlg.contentItem : null)
        return JSON.stringify({ can: dlg ? dlg.walletCanReceive : null, max: dlg ? dlg.effectiveMaxWithdrawable : null,
                                sats: f && f.textAsSats ? f.textAsSats.satsInt : null, valid: dlg ? dlg.valid : null,
                                warn: dlg ? dlg.liquidityWarning : null })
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

def state():
    r = QMetaObject.invokeMethod(w, 'state', Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'))
    return json.loads(r.toVariant() if hasattr(r, 'toVariant') else r)

out = {'opened': state()}
daemon.currentWallet.setCanReceive(2_500_000_000)
pump(100)
out['refreshed'] = state()
details._busy = True
details.busyChanged.emit()
daemon.currentWallet.setCanReceive(1_000_000)
pump(100)
out['busy'] = state()
details._busy = False
details.busyChanged.emit()
daemon.currentWallet.setCanReceive(3_000_000_000)
pump(100)
out['again'] = state()
r = QMetaObject.invokeMethod(w, 'withdraw', Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'))
pump(100)
out['pressed'] = r.toVariant() if hasattr(r, 'toVariant') else r
out['asked'] = asked
out['errors'] = errors
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''


def _run():
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _SCRIPT], capture_output=True, text=True, env=env, cwd=ROOT,
                          timeout=300)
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
        cls.out = _run()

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
        self.assertEqual(['lnurl'], self.out['errors'])   # the stand-in's create_request stops the request there
