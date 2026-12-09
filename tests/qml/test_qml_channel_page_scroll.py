"""Platurum, batch ui-batch-105a (BR-482): the channel page shows that it scrolls — its Flickable has a vertical
scroll indicator, as the other scrolled screens of the Material 3 GUI.

Behaviour (real objects; the expected values are literals written here by hand): the REAL ChannelDetailsPage.qml in a
360 x 400 dp window (shorter than the page's content, so the page scrolls), offscreen Qt in a subprocess with the app's
Material style, over a stand-in of the org.electrum type ChannelDetails (every property the page reads, an open
channel's values written here; the amounts real QEAmount objects) and stand-ins of Config, Daemon and the window's
`app`. The scene finds the page's scrolled Flickable (the one that holds the page's content), reads its attached
vertical ScrollIndicator, flicks the page and reads the indicator while the content moves.
- The indicator is there: one ScrollIndicator on the page, the page's Flickable's vertical one, vertical; the page
  scrolls (interactive) in this window; while the content is flicked the indicator is active.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

_DRIVER = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[2])
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, QVariant
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum.gui.qml.qetypes import QEAmount

m3dir = sys.argv[1]


class Dummy(QObject):
    pass


class Config(QObject):
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'
    @pyqtProperty(int, constant=True)
    def m3TextScale(self): return 100
    @pyqtProperty(str, constant=True)
    def baseUnit(self): return 'sat'
    @pyqtProperty(bool, constant=True)
    def useGossip(self): return True
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def formatSats(self, v, with_unit=False):
        return str(v.satsInt if hasattr(v, 'satsInt') else int(v))
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def formatMilliSats(self, v, with_unit=False):
        return str(v.satsInt if hasattr(v, 'satsInt') else int(v))


class Fx(QObject):
    quotesUpdated = pyqtSignal()
    historyUpdated = pyqtSignal()
    @pyqtSlot(int, result=bool)
    def isRecent(self, t): return True
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtProperty(bool, constant=True)
    def rateKnown(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return ''
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return ''


class Wallet(QObject):
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return True
    @pyqtProperty(QObject, constant=True)
    def channelBackup(self): return None


class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._w, self._fx = Wallet(), Fx()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False


# an open channel, as QEChannelDetails gives it (qechanneldetails.py); amounts in sat
AMOUNTS = {'capacity': 2000000, 'localCapacity': 1200000, 'remoteCapacity': 800000, 'canSend': 1180000,
           'canReceive': 780000, 'canSendShown': 1180000, 'canReceiveShown': 780000, 'fromStateAmount': 0}
VALUES = {'channelid': 'ab' * 32, 'name': 'Kestrel', 'pubkey': '03' + 'cd' * 32, 'shortCid': '800000x1x0',
          'state': 'OPEN', 'stateText': 'Open', 'stateCode': 3, 'isOpen': True, 'initiator': 'Local',
          'channelType': 'Anchors', 'currentFeerate': '1 sat/vB', 'localScidAlias': '', 'remoteScidAlias': '',
          'fundingOutpoint': {'txid': 'ef' * 32, 'index': 0}, 'walletStatus': {}, 'toSelfDelay': 144}


KINDS = {
    'str': ['backupOfflineText', 'backupRequestState', 'backupType', 'channelType', 'closingTxid', 'currentFeerate',
            'fromStateBroadcastNote', 'fromStateBusyText', 'fromStateDeadline', 'fromStateDelay', 'fromStateDoneText',
            'fromStateF', 'fromStateLowFee', 'fromStateNumber', 'fromStateOpenOften', 'fromStateProgress',
            'fromStateProgressText', 'fromStateReason', 'fromStateRow', 'fromStateSaved', 'fromStateWarning',
            'initiator', 'localScidAlias', 'messageForceCloseBackup', 'messageForceClose', 'name', 'pubkey',
            'remoteScidAlias', 'shortCid', 'state', 'stateText'],
    'bool': ['canClose', 'canCloseFromState', 'canCoopClose', 'canDelete', 'canLocalForceClose', 'canRequestForceClose',
             'closeShown', 'fromStateFacts', 'fromStateLive', 'fromStateShown', 'fromStateWaiting', 'frozenForReceiving',
             'frozenForSending', 'isBackup', 'isClosing', 'isOpen'],
    'int': ['stateCode', 'toSelfDelay'],
    'map': ['fundingOutpoint', 'walletStatus'],
    'amount': list(AMOUNTS),
}


def _class():
    # the stand-in of QEChannelDetails: its properties made with the class (PyQt registers them at its creation)
    changed = pyqtSignal()
    ns = {'changed': changed, 'channelCloseSuccess': pyqtSignal(),
          'channelCloseFailed': pyqtSignal([str], arguments=['message']),
          'trampolineFrozenInGossipMode': pyqtSignal(),
          'savedStateOffered': pyqtSignal(str, float, arguments=['cid', 'since']),
          'authRequired': pyqtSignal(str, str, arguments=['method', 'authMessage'])}
    for name in ('channelChanged', 'walletStatusChanged', 'isClosingChanged', 'fromStateChanged', 'walletChanged',
                 'channelidChanged', 'backupRequestChanged'):
        ns[name] = pyqtSignal()

    def init(self, parent=None):
        QObject.__init__(self, parent)
        self._amounts = {k: QEAmount(amount_sat=v, parent=self) for k, v in AMOUNTS.items()}
    ns['__init__'] = init
    for kind, names in KINDS.items():
        for n in names:
            if kind == 'amount':
                ns[n] = pyqtProperty(QEAmount, (lambda n: lambda self: self._amounts[n])(n), notify=changed)
            else:
                default = VALUES.get(n, {'str': '', 'bool': False, 'int': 0, 'map': {}}[kind])
                typ = {'str': str, 'bool': bool, 'int': int, 'map': 'QVariantMap'}[kind]
                ns[n] = pyqtProperty(typ, (lambda d: lambda self: d)(default), notify=changed)
    ns['wallet'] = pyqtProperty(QVariant, lambda self: None, lambda self, w: None, notify=changed)
    ns['channelid'] = pyqtProperty(str, lambda self: VALUES['channelid'], lambda self, c: None, notify=changed)
    for slot in ('refreshDeadline', 'refreshFromState', 'cancelSavedStateChoice', 'freezeForSending',
                 'freezeForReceiving'):
        ns[slot] = pyqtSlot()(lambda self: None)
    ns['deleteChannel'] = pyqtSlot(result=bool, name='deleteChannel')(lambda self: False)  # BR-333: True when deleted (never asked here)
    return type('ChannelDetails', (QObject,), ns)


ChannelDetails = _class()


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')
qmlRegisterType(ChannelDetails, 'org.electrum', 1, 0, 'ChannelDetails')
engine = QQmlEngine()
ctx = engine.rootContext()
objs = {'Config': Config(), 'Daemon': Daemon(), 'AppController': AppController()}
for k, o in objs.items():
    ctx.setContextProperty(k, o)
ctx.setContextProperty('FixedFont', 'PT Mono')
said = []
from PyQt6.QtCore import qInstallMessageHandler
qInstallMessageHandler(lambda kind, context, text: said.append(text))

qml = ('import QtQuick\nimport QtQuick.Controls\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString()) + r"""
ApplicationWindow {
    id: app
    width: 360
    height: 400
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { property string state: '' }
    property var routes: ({ txDetails: '', channelBackup: '', channelDetails: '' })
    function explainMoney(a, b, c) {}
    function pushPage(url, props) {}
    ChannelDetailsPage { id: page; anchors.fill: parent; channelid: 'ab' }
    function _all(item, pred, acc) {
        if (!item)
            return acc
        if (pred(item))
            acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _all(kids[i], pred, acc)
        return acc
    }
    // the page's scrolled Flickable: of its Flickables, the one with the tallest content (the page's rows)
    function _flick() {
        var flicks = _all(page, function(x) { return x.contentY !== undefined && x.flicking !== undefined }, [])
        flicks.sort(function(a, b) { return b.contentHeight - a.contentHeight })
        return flicks[0]
    }
    function measure() {
        var indicators = _all(page, function(x) { return ('' + x).indexOf('ScrollIndicator') === 0 }, [])
        var fl = _flick()
        var ind = fl ? fl.ScrollIndicator.vertical : null
        var out = { indicators: indicators.length, taller: fl.contentHeight > fl.height,
                    attached: !!ind && indicators.indexOf(ind) >= 0,
                    name: ind ? ind.objectName : null,
                    orientation: ind ? ind.orientation : null,
                    interactive: fl ? fl.interactive : null, activeBefore: ind ? ind.active : null }
        fl.flick(0, -3000)
        return JSON.stringify(out)
    }
    function during() {
        var fl = _flick()
        var ind = fl.ScrollIndicator.vertical
        return JSON.stringify({ moving: fl.moving, active: ind ? ind.active : null, movedDown: fl.contentY > 0 })
    }
}
""")
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)


def spin(ms):
    t0 = time.monotonic()
    while (time.monotonic() - t0) * 1000 < ms:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


spin(500)
m = w.measure()
if m is None:   # a script error of the scene: what Qt said
    print('JSON ' + json.dumps({'error': said[-20:]}), flush=True)
    os._exit(0)
first = json.loads(m)
spin(60)
second = json.loads(w.during())
print('JSON ' + json.dumps({'first': first, 'during': second, 'said': said[-20:]}), flush=True)
os._exit(0)
'''


def run():
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _DRIVER, M3, ROOT], capture_output=True, text=True, env=env,
                          timeout=300, cwd=ROOT)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: %r' % (out['error'],))
    print('CHANNEL-PAGE-SCROLL', json.dumps(out))
    return out


class TestTheChannelPageShowsItScrolls(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = run()

    def test_the_page_has_the_vertical_indicator(self):
        f = self.out['first']
        self.assertEqual({'indicators': 1, 'taller': True, 'attached': True, 'name': 'channelDetailsScrollIndicator',
                          'orientation': 2, 'interactive': True, 'activeBefore': False}, f, self.out)

    def test_it_shows_while_the_page_moves(self):
        self.assertEqual({'moving': True, 'active': True, 'movedDown': True}, self.out['during'], self.out)


if __name__ == '__main__':
    unittest.main()
