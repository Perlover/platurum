"""Platurum, track save-edges (BR-694): what the person meets when the config file was damaged and the settings are back to
their defaults.

- TestReset (R1): the real QEConfig over a real SimpleConfig: Config.settingsWereReset over a fresh install, a damaged copy
  beside a config without accepted terms, and after the terms got accepted.
- TestStart (R2): the start of the app. The body of main.qml's Component.onCompleted is taken from the file as text and RUN
  in a real QML engine over recording stand-ins of what it calls (Config, Daemon, Network, the dialogs, the wizards),
  which the cell answers as a person does. So the order of the steps is measured, the look of the windows is not.
  It is a linter by the rule of this project (it reads a product file as text): start_block() is the one place.
- TestTheWholePage (R2; review B4, B5): the real app in a process of its own - read_config of run_electrum with the phone's
  options over a damaged config and one wallet, the real Daemon, ElectrumGui and main.qml; only the start of the network
  is a recorder. A person goes from the message to the list of wallets; a tap outside the message and the back button of
  the phone leave it open.
- TestServerSettings: the real QENetwork.setServerParameters over a real Network saves the config once (check V10).
Expected values: written by hand.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import electrum.network
from PyQt6.QtCore import QObject, QUrl, QCoreApplication, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtQml import QQmlComponent, QQmlEngine

from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qenetwork import QENetwork
from electrum.simple_config import SimpleConfig

from .. import ElectrumTestCase
from .qt_util import QETestCase, qt_test

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAIN_QML = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'main.qml')
TEXT = ('The settings file was damaged, so all settings are back to their defaults. Your wallets are not affected. Check '
        '“Proxy settings”, “Request authentication for payments” and your other settings.')


class TestReset(QETestCase):

    def setUp(self):
        super().setUp()
        self.folder = tempfile.mkdtemp(prefix='electrum-unittest-base-')
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(setattr, QEConfig, 'instance', QEConfig.instance)

    def were_reset(self) -> bool:
        QEConfig.instance = None
        self.q = QEConfig(SimpleConfig({'electrum_path': self.folder}))
        return self.q.settingsWereReset

    @qt_test
    def test_settings_were_reset(self):  # R1
        self.assertIs(False, self.were_reset())
        with open(os.path.join(self.folder, 'config.damaged.1'), 'w'):
            pass
        self.assertIs(True, self.were_reset())
        self.q.termsOfUseAccepted = True
        self.assertIs(False, self.were_reset())


def start_block() -> str:
    """the body of Component.onCompleted of main.qml that starts the app"""
    with open(MAIN_QML, encoding='utf-8') as f:
        src = f.read()
    m, = re.finditer(r'^    Component\.onCompleted: \{\n(        coverTimer\.start\(\)\n.*?)^    \}$', src, re.M | re.S)
    return m.group(1)


_SCENE = '''
import QtQuick
Item {
    id: app
    property Component messageDialog: Component { QtObject {
        property string title; property string text; property string iconName; property bool allowClose: true
        signal closed
        function open() {
            var what = allowClose ? 'message: ' : 'message, left by its button only: '
            Log.opened(what + title + ': ' + iconName + ': ' + text, this)
        }
        function yes() { closed() }
    } }
    property Component termsOfUseWizard: Component { QtObject {
        signal accepted; signal rejected
        function open() { Log.opened('terms', this) }
        function yes() { accepted() }
        function no() { rejected() }
    } }
    property Component serverConnectWizard: Component { QtObject {
        signal accepted; signal rejected
        function open() { Log.opened('server', this) }
        function yes() { accepted() }
        function no() { rejected() }
    } }
    property Component newWalletWizard: Component { QtObject {
        signal walletCreated
        function open() { Log.opened('new wallet', this) }
    } }
    QtObject { id: coverTimer; function start() { } }
    function quitApp() { Log.did('quit') }
    function run() {
%s
    }
}
'''


class _Log(QObject):
    def __init__(self):
        super().__init__()
        self.steps, self.window = [], None

    @pyqtSlot(str, 'QVariant')
    def opened(self, what, window):
        self.steps.append(what)
        self.window = window

    @pyqtSlot(str)
    def did(self, what):
        self.steps.append(what)


class _Config(QObject):
    changed = pyqtSignal()

    def __init__(self, terms, reset):
        super().__init__()
        self._terms, self._reset = terms, reset

    @pyqtProperty(bool, notify=changed)
    def termsOfUseAccepted(self):
        return self._terms

    @termsOfUseAccepted.setter
    def termsOfUseAccepted(self, value):
        self._terms = value

    @pyqtProperty(bool, constant=True)
    def settingsWereReset(self):
        return self._reset


class _Network(QObject):
    def __init__(self, defined):
        super().__init__()
        self._defined = defined

    @pyqtProperty(bool, constant=True)
    def autoConnectDefined(self):
        return self._defined


class _Wallets(QObject):
    def __init__(self, count):
        super().__init__()
        self._count = count

    @pyqtSlot(result=int)
    def rowCount(self):
        return self._count


class _Daemon(QObject):
    def __init__(self, log, wallets):
        super().__init__()
        self._log, self._wallets = log, _Wallets(wallets)

    @pyqtProperty(QObject, constant=True)
    def availableWallets(self):
        return self._wallets

    @pyqtSlot()
    def startNetwork(self):
        self._log.did('network')

    @pyqtSlot()
    def loadWallet(self):
        self._log.did('load wallet')


class TestStart(QETestCase):

    def steps(self, answers: str, *, terms: bool, defined: bool, reset: bool, wallets: int) -> list:
        """starts the app and answers each window it opens ('y' or 'n'); returns what it did, in its order"""
        log = _Log()
        objects = {'Log': log, 'Config': _Config(terms, reset), 'Network': _Network(defined), 'Daemon': _Daemon(log, wallets)}
        engine = QQmlEngine()
        warnings = []
        engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        for name, obj in objects.items():
            engine.rootContext().setContextProperty(name, obj)
        component = QQmlComponent(engine)
        component.setData((_SCENE % start_block()).encode('utf-8'), QUrl('file:///scene.qml'))
        scene = component.create()
        self.assertIsNotNone(scene, [e.toString() for e in component.errors()])
        try:
            self.call(scene, 'run')
            for answer in answers:
                window, log.window = log.window, None
                self.assertIsNotNone(window, log.steps)
                self.call(window, {'y': 'yes', 'n': 'no'}[answer])
            QCoreApplication.processEvents()
        finally:
            scene.deleteLater()
        self.assertEqual([], warnings)
        return log.steps

    @staticmethod
    def call(obj, name):
        from PyQt6.QtCore import QMetaObject
        QMetaObject.invokeMethod(obj, name)   # raises if there is no such method

    MESSAGE = 'message, left by its button only: Settings: warning: ' + TEXT

    @qt_test
    def test_reset_with_wallets(self):  # R2, check V2: told first; the network of this session starts; the list stays
        self.assertEqual([self.MESSAGE, 'terms', 'server', 'network'],
                         self.steps('yyy', terms=False, defined=False, reset=True, wallets=1))

    @qt_test
    def test_reset_without_wallets(self):
        self.assertEqual([self.MESSAGE, 'terms', 'server', 'network', 'new wallet'],
                         self.steps('yyy', terms=False, defined=False, reset=True, wallets=0))

    @qt_test
    def test_nothing_goes_on_before_the_answers(self):
        for answers, expected in (('', [self.MESSAGE]), ('y', [self.MESSAGE, 'terms']),
                                  ('yn', [self.MESSAGE, 'terms', 'quit']), ('yy', [self.MESSAGE, 'terms', 'server']),
                                  ('yyn', [self.MESSAGE, 'terms', 'server', 'quit'])):
            with self.subTest(answers=answers):
                self.assertEqual(expected, self.steps(answers, terms=False, defined=False, reset=True, wallets=1))

    @qt_test
    def test_the_other_starts_are_as_before(self):
        self.assertEqual(['terms', 'server', 'network', 'new wallet'],
                         self.steps('yy', terms=False, defined=False, reset=False, wallets=0))
        self.assertEqual(['network', 'load wallet'], self.steps('', terms=True, defined=True, reset=False, wallets=1))
        self.assertEqual(['network', 'new wallet'], self.steps('', terms=True, defined=True, reset=False, wallets=0))
        self.assertEqual(['terms', 'network', 'load wallet'],
                         self.steps('y', terms=False, defined=True, reset=False, wallets=1))   # a newer version of the terms


# run as `python3 -c` with the tree's root and the data dir as arguments; prints what is on the screen after each step
_WHOLE_APP = r'''
import importlib.machinery, importlib.util, json, os, sys, time
root, folder = sys.argv[1:3]
sys.path.insert(0, root)
sys.argv = ['run_electrum']
loader = importlib.machinery.SourceFileLoader('platurum_run_electrum_under_test', os.path.join(root, 'run_electrum'))
run_electrum = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(run_electrum)
from PyQt6.QtCore import QEventLoop, QMetaObject, QPoint, Qt
from PyQt6.QtTest import QTest
from electrum import util
from electrum.daemon import Daemon
from electrum.plugin import Plugins
from electrum.simple_config import SimpleConfig
from electrum.gui.qml import ElectrumGui

config = run_electrum.read_config({
    'verbosity': '', 'cmd': 'gui', SimpleConfig.GUI_NAME.key(): 'qml', 'electrum_path': folder,
    SimpleConfig.WALLET_SHOULD_USE_SINGLE_PASSWORD.key(): True})
util.create_and_start_event_loop()
daemon = Daemon(config, listen_jsonrpc=False, start_network=False)
network = []
daemon.start_network = lambda: network.append('started')
gui = ElectrumGui(config=config, daemon=daemon, plugins=Plugins(config, 'qml'))
window = gui.app.engine.rootObjects()[0]
seen = []

def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        gui.app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        time.sleep(0.005)

def windows():
    dialogs = window.property('activeDialogs')
    dialogs = dialogs.toVariant() if hasattr(dialogs, 'toVariant') else dialogs
    return [d for d in dialogs or [] if d is not None]

def names():
    return [d.metaObject().className().split('_QML')[0] for d in windows()]

def note(step, expected=None):
    """waits for the expected window (a hang guard, no measurement); without one: long enough for a window to come"""
    pump(60, lambda: names() == [expected]) if expected else pump(1.5)
    seen.append([step, names(), list(network)])

def items(item):
    yield item
    for child in item.childItems():
        yield from items(child)

def press(window_, text):
    """the button of a window, when a person can press it: a wizard shows it as the last one only once its page has said so
    (a call deferred to the next pass of the event loop), and takes no tap in the first 300 ms"""
    pump(0.5)
    pages, found = window_.property('pages'), []
    def there():
        found[:] = [i for i in items(window_.property('footer')) if i.property('text') == text and i.isVisible()
                    and i.isEnabled() and i.metaObject().indexOfMethod('click()') >= 0]
        return len(found) == 1 and (pages is None or pages.property('lastpage'))
    pump(60, there)
    QMetaObject.invokeMethod(found[0], 'click')

try:
    note('start', 'MessageDialog')
    message, = windows()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(3, 3))
    note('a tap outside')
    window.close()   # what the back button of the phone does
    note('the back button')
    press(message, 'Ok')
    note('its button', 'TermsOfUseWizard')
    press(windows()[0], 'Next')
    note('the terms accepted', 'ServerConnectWizard')
    press(windows()[0], 'Next')
    note('the server and the proxy answered')
    page = window.property('stack').property('currentItem')
    wallets = [i.property('walletName') for i in items(page) if i.property('walletName') and i.isVisible()]
    seen.append(['on the screen', page.objectName(), wallets])
except Exception as e:
    seen.append(['stopped by', repr(e), names()])
print('JSON ' + json.dumps(seen), flush=True)
os._exit(0)
'''


class TestTheWholePage(unittest.TestCase):

    def test_from_the_damaged_file_to_the_list_of_wallets(self):
        folder = tempfile.mkdtemp(prefix='electrum-unittest-base-')
        self.addCleanup(shutil.rmtree, folder)
        os.mkdir(os.path.join(folder, 'wallets'))
        with open(os.path.join(folder, 'wallets', 'wallet_1'), 'w') as f:
            f.write('{"wallet_type": "standard", "seed_version": 59}')
        with open(os.path.join(folder, 'config'), 'wb') as f:
            f.write(b'{"proxy": "socks5:lo')
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _WHOLE_APP, ROOT, folder], cwd=ROOT, capture_output=True, text=True,
                              timeout=400, env=env)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        self.assertTrue(lines, proc.stderr[-3000:])
        self.assertEqual([
            ['start', ['MessageDialog'], []],
            ['a tap outside', ['MessageDialog'], []],
            ['the back button', ['MessageDialog'], []],
            ['its button', ['TermsOfUseWizard'], []],
            ['the terms accepted', ['ServerConnectWizard'], []],
            ['the server and the proxy answered', [], ['started']],
            ['on the screen', 'Wallets', ['wallet_1']],   # and no wizard of a new wallet above it
        ], json.loads(lines[-1][5:]), proc.stderr[-3000:])
        with open(os.path.join(folder, 'config.damaged.1'), 'rb') as f:
            self.assertEqual(b'{"proxy": "socks5:lo', f.read())


class TestServerSettings(ElectrumTestCase):

    async def test_one_save(self):  # check V10
        config = SimpleConfig({'electrum_path': self.electrum_path})
        self.addCleanup(setattr, electrum.network, '_INSTANCE', None)
        network = electrum.network.Network(config)
        stub = SimpleNamespace(network=network, statusChanged=mock.Mock(), autoConnectChanged=mock.Mock())
        saves = []
        real = config.save_user_config

        def save(**kwargs):
            real(**kwargs)
            stored = SimpleConfig({'electrum_path': self.electrum_path})
            saves.append((kwargs, stored.NETWORK_AUTO_CONNECT, stored.NETWORK_SERVER))
        with mock.patch.object(config, 'save_user_config', save):
            await asyncio.to_thread(QENetwork.setServerParameters, stub, 'example.org:50002:s', False, False)
        self.assertEqual([({'sync_folder': True}, False, 'example.org:50002:s')], saves)
        self.assertEqual(1, stub.autoConnectChanged.emit.call_count)
