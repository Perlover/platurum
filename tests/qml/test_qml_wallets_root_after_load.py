"""Platurum, BR-402 (audit A-14; track light-audit-small): a wallet loaded while another page stands over the root
Wallets page — tapping the current wallet in the list, or typing its exact name in the search, puts the wallet screen
as the root.

Behaviour: the REAL Wallets.qml (components_m3) as the root of an application window as the app's (offscreen Qt, the
app's Material style, the real M3Theme over the real QEConfig); the Daemon a stand-in whose walletLoaded the scene
emits as the real one does once a load ends, its wallet list a stand-in model. The window's stack functions are a
second implementation of main.qml's (getRoot; replaceRoot — clear, then the new root; pushPageOnRoot — in place of the
page above the root; pushPage — on top), and main.qml's answer to walletLoaded is repeated as it is: the step «Get your
Lightning funds back» pushed on top after the event (Qt.callLater(maybeShowRestoreStep)), once per wallet. The wallet
screen is a stand-in page that keeps, at its creation, the payment link the app holds (app.pendingIntent), which the
real PaymentFlow takes at its creation (Component.onCompleted → Qt.callLater(_takeStartupIntent)).
- TestDeadEnd: Network over the root Wallets, a link waiting, a wallet restored from words; the load ends: the step
  is shown over Network, the root stays Wallets (the audit's state). Back twice, then a tap on the current wallet
  (TestDeadEnd) or its exact name in the search (TestDeadEndSearch), or the menu's Wallets page over the root Wallets
  (TestDeadEndMenuWallets): the wallet screen is the only page, created once, with the link still held; the step was
  shown once and is not shown again.
- Controls (green before and after): TestNormalLoad — Wallets root and top at the load: the wallet screen as the root
  at once, created with the link held, the step over it; TestOverTheWalletScreen — the menu's Wallets page over the
  wallet screen: a tap on the current wallet goes back to the same wallet screen (not created again); TestAnotherWallet
  — in the dead end, a tap on another wallet asks the Daemon to load that wallet's path and changes nothing else.
Expected values: written by hand (page names, the link, counts).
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
LINK = 'bitcoin:bcrt1qexample?amount=0.001'

_DRIVER = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
args = json.loads(open(sys.argv[2], encoding='utf-8').read())
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, QCoreApplication, QEvent, QAbstractListModel, QModelIndex, Qt,
                          QByteArray, pyqtProperty, pyqtSignal, pyqtSlot, qInstallMessageHandler)
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig

app = QGuiApplication(sys.argv[:1])
said = []
qInstallMessageHandler(lambda _t, _c, text: said.append(text))

class Dummy(QObject):
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')

class Wallet(QObject):
    def __init__(self, name):
        super().__init__()
        self._name = name
    @pyqtProperty(str, constant=True)
    def name(self): return self._name

class WalletList(QAbstractListModel):
    ROLES = {Qt.ItemDataRole.UserRole + 1: b'name', Qt.ItemDataRole.UserRole + 2: b'path',
             Qt.ItemDataRole.UserRole + 3: b'active'}
    def __init__(self, names):
        super().__init__()
        self.rows = [dict(name=n, path='/wallets/' + n, active=False) for n in names]
    def rowCount(self, parent=QModelIndex()): return len(self.rows)
    def roleNames(self): return {k: QByteArray(v) for k, v in self.ROLES.items()}
    def data(self, index, role):
        name = self.ROLES.get(role)
        return self.rows[index.row()][name.decode()] if name else None
    @pyqtSlot(str, result=str)
    def pathForName(self, name):
        return next((r['path'] for r in self.rows if r['name'] == name), '')
    @pyqtSlot()
    def reload(self): pass
    def activate(self, name):
        for i, r in enumerate(self.rows):
            if r['name'] == name:
                r['active'] = True
                self.dataChanged.emit(self.index(i), self.index(i))

class Daemon(QObject):
    walletLoaded = pyqtSignal()
    currentWalletChanged = pyqtSignal()
    loadingChanged = pyqtSignal()
    def __init__(self, names):
        super().__init__()
        self._w = None
        self._list = WalletList(names)
        self.asked = []
    @pyqtProperty(QObject, notify=currentWalletChanged)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def availableWallets(self): return self._list
    @pyqtProperty(bool, notify=loadingChanged)
    def loading(self): return False
    @pyqtProperty(str, constant=True)
    def singlePassword(self): return ''
    @pyqtSlot(str)
    @pyqtSlot(str, str)
    def loadWallet(self, path, password=None):
        self.asked.append(path)
    def loaded(self, name):
        """as the real Daemon once a load ends: the current wallet, then walletLoaded"""
        self._w = Wallet(name)
        self._list.activate(name)
        self.currentWalletChanged.emit()
        self.walletLoaded.emit()

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(str, str, bool)
    def setSystemBarColors(self, a, b, c): pass
    @pyqtSlot()
    def haptic(self): pass

config = SimpleConfig({'electrum_path': args['tmp']})
config.GUI_QML_M3_THEME = 'light'
qeconfig = QEConfig(config)
daemon = Daemon(['alpha', 'beta'])
controller = AppController()
engine = QQmlEngine()
ctx = engine.rootContext()
for name, obj in (('Config', qeconfig), ('AppController', controller), ('Daemon', daemon)):
    ctx.setContextProperty(name, obj)
ctx.setContextProperty('FixedFont', 'PT Mono')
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

settle(0.4)
out = []
for op, arg in args['steps']:
    if op == 'loaded':
        daemon.loaded(arg)
    elif op == 'state':
        st = json.loads(w.state())
        st['asked'] = list(daemon.asked)
        out.append(st)
    else:
        w.call(op, arg)
    settle(0.6)
print('JSON ' + json.dumps({'out': out, 'said': [x for x in said if 'qml' in x.lower() or 'error' in x.lower()][:20]}))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 720
    visible: true
    color: m3.surface
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: Material.Light
    property var routes: ({})
    property string pendingIntent: ''

    // ---- a second implementation of main.qml's stack functions
    property alias stack: mainStackView
    StackView {
        id: mainStackView
        anchors.fill: parent
        initialItem: Component { Wallets {} }
        function getRoot() { return mainStackView.get(0) }
        function replaceRoot(item_url) {
            mainStackView.clear()
            mainStackView.push(item_url === 'WalletMainView.qml' ? walletScreen : walletsPage, {}, StackView.Immediate)
        }
    }
    function pushPageOnRoot(component) {
        if (mainStackView.depth > 1)
            mainStackView.replace(mainStackView.get(1), component)
        else
            mainStackView.push(component)
    }
    function pushPage(component, props) { mainStackView.push(component, props) }

    // ---- main.qml's answer to walletLoaded: the restore step after the event, once per wallet
    property bool restorePending: false
    property var _restoreStepShown: ({})
    property int restoreStepShows: 0
    function maybeShowRestoreStep() {
        var w = Daemon.currentWallet
        if (!w || !app.restorePending || app._restoreStepShown[w.name])
            return
        app._restoreStepShown[w.name] = true
        app.restoreStepShows++
        app.pushPage(restoreStep, { firstRun: true })
    }
    Connections {
        target: Daemon
        function onWalletLoaded() { Qt.callLater(app.maybeShowRestoreStep) }
    }

    // ---- the pages
    property int walletScreens: 0
    property var linksAtCreation: []
    Component {
        id: walletScreen
        Item {
            objectName: 'WalletMainView'
            readonly property bool m3WalletRoot: true
            Component.onCompleted: {
                app.walletScreens++
                app.linksAtCreation.push(app.pendingIntent)
            }
        }
    }
    Component { id: walletsPage; Wallets {} }
    Component { id: networkPage; Item { objectName: 'NetworkOverview' } }
    Component { id: restoreStep; Item { objectName: 'ChannelBackupRestore'; property bool firstRun } }

    // ---- what the person does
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
    function topWallets() { return mainStackView.currentItem }
    function call(op, arg) {
        if (op === 'link') {
            app.pendingIntent = arg
        } else if (op === 'restorePending') {
            app.restorePending = arg
        } else if (op === 'network') {
            app.pushPageOnRoot(networkPage)
        } else if (op === 'menuWallets') {
            app.pushPageOnRoot(walletsPage)
        } else if (op === 'back') {
            mainStackView.pop()
        } else if (op === 'tap') {
            var row = find(topWallets(), function(x) { return x.walletName === arg && typeof x.clicked === 'function' })
            if (!row)
                throw new Error('no row of ' + arg)
            row.clicked()
        } else if (op === 'search') {
            var field = find(topWallets(), function(x) { return x.label === 'search' && typeof x.accepted === 'function' })
            if (!field)
                throw new Error('no search field')
            field.text = arg
            field.accepted()
        } else {
            throw new Error('no op ' + op)
        }
    }
    function state() {
        var pages = []
        for (var i = 0; i < mainStackView.depth; i++)
            pages.push(mainStackView.get(i).objectName)
        return JSON.stringify({ pages: pages, screens: app.walletScreens, links: app.linksAtCreation,
                                restoreShows: app.restoreStepShows, pending: app.pendingIntent })
    }
}
'''


def _run(steps):
    tmp = tempfile.mkdtemp(prefix='wallets-root-')
    try:
        path = os.path.join(tmp, 'args.json')
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(dict(m3=M3, scene=_SCENE, tmp=tmp, steps=steps), fh)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, path], capture_output=True, text=True, env=env,
                              timeout=300, cwd=ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


# the dead end of the audit: Network over the root Wallets when the load of «alpha» ends
_DEAD_END = [['link', LINK], ['restorePending', True], ['network', None], ['loaded', 'alpha'], ['state', None],
             ['back', None], ['back', None], ['state', None]]
_AT_THE_LOAD = {'pages': ['Wallets', 'NetworkOverview', 'ChannelBackupRestore'], 'screens': 0, 'links': [],
                'restoreShows': 1, 'pending': LINK, 'asked': []}
_BACK_ON_THE_LIST = {'pages': ['Wallets'], 'screens': 0, 'links': [], 'restoreShows': 1, 'pending': LINK, 'asked': []}
_THE_WALLET_SCREEN = {'pages': ['WalletMainView'], 'screens': 1, 'links': [LINK], 'restoreShows': 1, 'pending': LINK,
                      'asked': []}


class _Scene:
    """a mixin, not a TestCase: pytest collects every TestCase, a base without steps included"""
    steps = None

    @classmethod
    def setUpClass(cls):
        cls.out = _run(cls.steps)

    def test_no_qml_error(self):
        self.assertEqual([], self.out['said'])


class TestDeadEnd(_Scene, unittest.TestCase):
    steps = _DEAD_END + [['tap', 'alpha'], ['state', None]]

    def test_the_audits_state(self):
        self.assertEqual([_AT_THE_LOAD, _BACK_ON_THE_LIST], self.out['out'][:2])

    def test_the_tap_puts_the_wallet_screen_as_the_root(self):
        self.assertEqual(_THE_WALLET_SCREEN, self.out['out'][2])


class TestDeadEndSearch(_Scene, unittest.TestCase):
    steps = _DEAD_END + [['search', 'alpha'], ['state', None]]

    def test_the_exact_name_puts_the_wallet_screen_as_the_root(self):
        self.assertEqual([_AT_THE_LOAD, _BACK_ON_THE_LIST, _THE_WALLET_SCREEN], self.out['out'])


class TestDeadEndMenuWallets(_Scene, unittest.TestCase):
    steps = _DEAD_END + [['menuWallets', None], ['state', None], ['tap', 'alpha'], ['state', None]]

    def test_from_the_menus_wallets_page(self):
        self.assertEqual({'pages': ['Wallets', 'Wallets'], 'screens': 0, 'links': [], 'restoreShows': 1,
                          'pending': LINK, 'asked': []}, self.out['out'][2])
        self.assertEqual(_THE_WALLET_SCREEN, self.out['out'][3])


class TestNormalLoad(_Scene, unittest.TestCase):
    steps = [['link', LINK], ['restorePending', True], ['loaded', 'alpha'], ['state', None]]

    def test_the_wallet_screen_at_once_and_the_step_over_it(self):
        self.assertEqual([{'pages': ['WalletMainView', 'ChannelBackupRestore'], 'screens': 1, 'links': [LINK],
                           'restoreShows': 1, 'pending': LINK, 'asked': []}], self.out['out'])


class TestOverTheWalletScreen(_Scene, unittest.TestCase):
    steps = [['loaded', 'alpha'], ['menuWallets', None], ['state', None], ['tap', 'alpha'], ['state', None]]

    def test_back_to_the_same_wallet_screen(self):
        self.assertEqual([{'pages': ['WalletMainView', 'Wallets'], 'screens': 1, 'links': [''], 'restoreShows': 0,
                           'pending': '', 'asked': []},
                          {'pages': ['WalletMainView'], 'screens': 1, 'links': [''], 'restoreShows': 0,
                           'pending': '', 'asked': []}], self.out['out'])


class TestAnotherWallet(_Scene, unittest.TestCase):
    steps = _DEAD_END + [['tap', 'beta'], ['state', None]]

    def test_the_other_wallet_is_asked_for(self):
        self.assertEqual(dict(_BACK_ON_THE_LIST, asked=['/wallets/beta']), self.out['out'][2])
