"""Platurum, track lnurl-auth (BR-567), cell C3 of plan v2 (+ check E2, E3, N5; check-2 E6): the REAL login window
(components_m3/LnurlAuthDialog.qml) over the REAL QELnurlAuth and a REAL wallet, in a subprocess (offscreen Qt, the
app's Material style).

The scene: a window with the app's `activeDialogs` (kept by the real M3DialogBase), the real PasswordDialog.qml and
MessageDialog.qml as main.qml declares them, and main.qml's own authentication functions (handleAuthRequired,
handleManualAuth, handleAuthConfirmationOnly) taken from the shipped main.qml by their markers and run as they are
(linter, in that part: main.qml is read as TEXT to cut those functions out; nothing is asserted on that text) —
so the window's object goes through the authentication of every signing of the app. The wallet: restored from the seed
words of the existing wallet cells, wrapped in the real QEWallet (its verifyPassword decides the password); Config:
the real QEConfig («Payment authentication» per run); Daemon: a stand-in holding that QEWallet. The network:
Network.async_send_http_on_proxy replaced by a made-up LUD-04 server that verifies the signature (the plain-Python
ECDSA of tests/test_lnurl_auth.py), on the app's own asyncio loop in its own thread. A login link is parsed by the real
PaymentIdentifier and handed to the window as PaymentFlow.openLnurlAuth does (`createObject(app, {pi: pi})`).
A «tap» calls the button's onClicked whether the button is enabled or not: the guard of the object is measured, not
only the button's look. The QELnurlAuth type is the real class with a recorder of its authRequired signal.

Rows: the window's texts (title, the domain large, the note, the verb); a tap at once after opening -> nothing; armed
after the delay; a second window over it disarms it and is itself unarmed (E6); the first window, back on top, is
armed again; with «Payment authentication» on: the password asked, a wrong one -> «Invalid Password», nothing derived,
nothing sent; the right one -> one request to the first window's host (E3), «Logged in to site.com»; open, wait, Back
-> nothing asked, derived or sent (N5); the setting off -> no password, one request; an ERROR -> the reason; a wallet
that cannot log in -> its sentence, no button; the wallet changed -> the window closes, nothing sent.
Expected values: literals by hand (the sentences of plan v2 D7, the hosts).
"""
import json
import os
import subprocess
import sys
import unittest

from ..test_lnurl_auth import K1, SEGWIT, XPUB

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))

_SCRIPT = r'''
import asyncio, json, os, sys, tempfile, time
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QMetaObject, Qt, pyqtProperty, pyqtSignal, pyqtSlot, QVariant
from PyQt6.QtCore import Q_ARG, Q_RETURN_ARG
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
P = json.loads(sys.argv[1])
M3 = os.path.join(os.getcwd(), 'electrum', 'gui', 'qml', 'components_m3')

from electrum import util, i18n
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qewallet import QEWallet
from electrum.gui.qml import qelnurlauth
from electrum.gui.qml.qelnurlauth import QELnurlAuth
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier
from electrum.wallet import restore_wallet_from_text
from tests.test_lnurl_auth import verify_der

if P.get('lang'):
    import importlib.util
    _spec = importlib.util.spec_from_file_location(
        'platurum_i18n_tool', os.path.join(os.getcwd(), 'contrib', 'platurum', 'locale', 'i18n_tool.py'))
    TOOL = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(TOOL)
    fork, empty = tempfile.mkdtemp(), tempfile.mkdtemp()
    TOOL.compile_po(os.path.join(os.getcwd(), 'contrib', 'platurum', 'locale', 'po', P['lang'] + '.po'),
                    os.path.join(fork, P['lang'], 'LC_MESSAGES', 'platurum.mo'))
    i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty
    i18n.set_language(P['lang'])
    from electrum.gui.common_qt.i18n import ElectrumTranslator
    translator = ElectrumTranslator()   # installed after the window is made, as the other scenes do (below)

loop, stopping, loop_thread = util.create_and_start_event_loop()

AUTH = []      # (window's domain, method, message) of every authRequired
DERIVED = []   # the domains a key was derived for
GETS = []      # (raw host, verified) of every request
_sign = qelnurlauth.sign_login
def _counted_sign(ks, pw, req):
    DERIVED.append(req.domain)
    return _sign(ks, pw, req)
qelnurlauth.sign_login = _counted_sign

class LnurlAuth(QELnurlAuth):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.authRequired.connect(lambda m, a: AUTH.append([self.domain, m, a]))
qmlRegisterType(LnurlAuth, 'org.electrum', 1, 0, 'LnurlAuth')

import urllib.parse
class _Resp:
    def __init__(self, status, body):
        self.status, self._body, self.content = status, body, self
    async def read(self, n=-1):
        return self._body
async def _server(method, url, *, on_finish=None, timeout=None, **kw):
    u = urllib.parse.urlsplit(url)
    d = dict(urllib.parse.parse_qsl(u.query))
    ok = verify_der(d['key'], bytes.fromhex(d['k1']), d['sig'])
    GETS.append([u.hostname, ok])
    body = {'ok': b'{"status":"OK"}', 'error': b'{"status":"ERROR","reason":"no such account"}'}[P['answer']]
    return await on_finish(_Resp(200 if P['answer'] == 'ok' else 400, body))
Network.async_send_http_on_proxy = _server

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

class Biometrics(QObject):
    @pyqtProperty(bool, constant=True)
    def isAvailable(self): return False
    @pyqtProperty(bool, constant=True)
    def isEnabled(self): return False

config = SimpleConfig({'electrum_path': tempfile.mkdtemp(prefix='electrum-unittest-lnurl-auth-window-')})
config.GUI_QML_PAYMENT_AUTHENTICATION = P['setting']
QEConfig.instance = None
q = QEConfig(config)
w = restore_wallet_from_text(P['words'], path=None, config=config, password=P['password'], gap_limit=2,
                             gap_limit_for_change=1)['wallet']
w.unlock(P['password'])
qw = QEWallet(w)

class Daemon(QObject):
    walletLoaded = pyqtSignal([str, str], arguments=['name', 'path'])
    @pyqtProperty(QObject, notify=walletLoaded)
    def currentWallet(self): return qw
daemon = Daemon()

def pump(ms):
    t0 = time.monotonic()
    while time.monotonic() - t0 < ms / 1000:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.003)

main = open(os.path.join(M3, 'main.qml'), encoding='utf-8').read()
AUTH_FUNCTIONS = main[main.index('    function handleAuthRequired('):main.index('    function startSwap()')]

engine = QQmlEngine()
ctx = engine.rootContext()
ctx.setContextProperty('Config', q)
controller, biometrics = AppController(), Biometrics()   # held here: a context property does not keep them alive
ctx.setContextProperty('AppController', controller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('Biometrics', biometrics)
ctx.setContextProperty('FixedFont', 'PT Mono')
qml = ('import "%s"\nimport "%s"\n' % (QUrl.fromLocalFile(M3).toString(),
                                        QUrl.fromLocalFile(os.path.join(M3, 'controls')).toString()) + r"""
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property var _pendingBiometricAuth: null
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    property Component passwordDialog: Component { PasswordDialog { onClosed: destroy() } }
    property Component messageDialog: Component { MessageDialog { onClosed: destroy() } }
    property var wins: ({})
""" + AUTH_FUNCTIONS + r"""
    function openLogin(name, pi) {
        var c = Qt.createComponent(Qt.resolvedUrl('LnurlAuthDialog.qml'))
        if (c.status !== Component.Ready) { console.log('LOGIN ' + c.errorString()); return false }
        var d = c.createObject(app, { pi: pi })
        wins[name] = d
        d.open()
        return true
    }
    function find(item, name) {
        if (!item) return null
        if (item.objectName === name) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var r = find(kids[i], name); if (r) return r }
        if (item.contentItem && item.contentItem !== item) return find(item.contentItem, name)
        return null
    }
    function button(d) {
        var bs = d.buttons
        for (var i = 0; i < bs.length; i++) if (bs[i].objectName === 'loginButton') return bs[i]
        return null
    }
    function tap(name) {
        var d = wins[name]
        if (!d || !d.buttons) return false
        var b = button(d)
        if (b) b.clicked()
        return true
    }
    function close(name) { if (wins[name]) wins[name].close(); return true }
    function password(text) {
        var d = activeDialogs[activeDialogs.length - 1]
        d.passwordEntered(text)
        return true
    }
    function look(name) {
        var d = wins[name]
        if (!d || !d.buttons) return { open: false }
        var b = button(d)
        var dom = find(d.contentItem, 'loginDomain'), note = find(d.contentItem, 'loginNote')
        var msg = find(d.contentItem, 'loginMessage')
        return { open: true, opened: d.opened, title: d.title, domain: dom && dom.visible ? dom.text : null,
                 domainSize: dom ? dom.font.pixelSize : 0, domainFormat: dom ? dom.textFormat : -1,
                 note: note && note.visible ? note.text : null, message: msg && msg.visible ? msg.text : null,
                 button: b && b.visible ? b.text : null, enabled: b ? b.enabled : null,
                 top: activeDialogs.length > 0 && activeDialogs[activeDialogs.length - 1] === d }
    }
    function topDialog() {
        var d = activeDialogs[activeDialogs.length - 1]
        return JSON.stringify({ count: activeDialogs.length, password: d && d.passwordEntered !== undefined,
                                error: d && d.errorMessage !== undefined ? d.errorMessage : null })
    }
}
""")
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(M3, 'scene.qml')))
win = c.create()
if win is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)
if P.get('lang'):
    app.installTranslator(translator)
    engine.retranslate()
pump(200)

def call(name, *args):
    r = QMetaObject.invokeMethod(win, name, Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'),
                                 *[Q_ARG('QVariant', a) for a in args])
    return r.toVariant() if hasattr(r, 'toVariant') else r

out = []
for step in P['steps']:
    kind = step[0]
    if kind == 'open':
        ok = call('openLogin', step[1], PaymentIdentifier(None, step[2]))
        if not ok:
            print('JSON ' + json.dumps({'error': 'the login window did not load'}))
            sys.stdout.flush()
            os._exit(0)
    elif kind == 'wait':
        pump(step[1])
    elif kind == 'tap':
        call('tap', step[1])
    elif kind == 'password':
        call('password', step[1])
    elif kind == 'close':
        call('close', step[1])
    elif kind == 'walletLoaded':
        daemon.walletLoaded.emit('', '')
    elif kind == 'look':
        pump(50)
        out.append({'wins': {n: call('look', n) for n in step[1]}, 'top': json.loads(call('topDialog')),
                    'auth': list(AUTH), 'derived': list(DERIVED), 'gets': list(GETS)})
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''


_STDERR = ['']   # the last scene's stderr, for a red row's message


def _run(params):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _SCRIPT, json.dumps(params)], capture_output=True, text=True,
                          env=env, cwd=ROOT, timeout=300)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if proc.returncode != 0 or not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-3000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    _STDERR[0] = proc.stderr[-4000:]
    if isinstance(out, dict) and 'error' in out:
        raise AssertionError(out['error'])
    return out


A = f'keyauth://site.com/l?tag=login&k1={K1}'
B = f'keyauth://login.example/l?tag=login&k1={K1}&action=register'
NOTE = "The site will know you by a key made from this wallet's seed words for this site only. Nothing is paid."
CANNOT = ('This wallet cannot log in to sites: logging in needs a single-signature wallet made from Electrum seed words '
          '(Electrum 2.0 or later).')


class _Looks(unittest.TestCase):
    maxDiff = None

    def assertEqual(self, first, second, msg=None):   # a red row shows the scene's looks
        super().assertEqual(first, second, msg or (json.dumps(getattr(self, 'r', None), ensure_ascii=False)
                                                   + '\nscene stderr: ' + getattr(self, 'err', '')))


class TestTheTapThePasswordTheTwoWindows(_Looks):
    """«Payment authentication» on, a wallet with a password"""

    @classmethod
    def setUpClass(cls):
        cls.r = _run({'setting': True, 'password': 'secret', 'words': SEGWIT, 'answer': 'ok', 'steps': [
            ['open', 'a', A], ['tap', 'a'], ['look', ['a']],                                   # 0: at once
            ['wait', 1300], ['look', ['a']],                                                   # 1: armed
            ['open', 'b', B], ['look', ['a', 'b']],                                            # 2: B over A
            ['tap', 'b'], ['tap', 'a'], ['wait', 300], ['look', ['a', 'b']],                   # 3: both unarmed
            ['close', 'b'], ['wait', 300], ['look', ['a']],                                    # 4: A back, not yet armed
            ['wait', 1100], ['look', ['a']],                                                   # 5: A armed again
            ['tap', 'a'], ['wait', 300], ['look', ['a']],                                      # 6: the password asked
            ['password', 'wrong'], ['wait', 300], ['look', ['a']],                             # 7: wrong
            ['password', 'secret'], ['wait', 1500], ['look', ['a']],                           # 8: right -> done
        ]})
        cls.err = _STDERR[0]

    def test_the_texts(self):
        a = self.r[0]['wins']['a']
        self.assertEqual(('Log in to site.com?', 'site.com', NOTE, 'Log in'),
                         (a['title'], a['domain'], a['note'], a['button']))
        self.assertEqual(0, a['domainFormat'])   # Text.PlainText
        self.assertGreater(a['domainSize'], 15)  # larger than the body text (15 px)
        b = self.r[2]['wins']['b']
        self.assertEqual(('Create an account at login.example?', 'login.example', 'Create account'),
                         (b['title'], b['domain'], b['button']))

    def test_a_tap_at_once_does_nothing(self):
        self.assertEqual((False, [], [], []), (self.r[0]['wins']['a']['enabled'], self.r[0]['auth'],
                                               self.r[0]['derived'], self.r[0]['gets']))

    def test_armed_after_the_delay(self):
        self.assertEqual((True, True), (self.r[1]['wins']['a']['enabled'], self.r[1]['wins']['a']['top']))

    def test_a_window_over_it_disarms_and_is_unarmed(self):
        # check-2 E6
        self.assertEqual((False, False), (self.r[2]['wins']['a']['enabled'], self.r[2]['wins']['b']['enabled']))
        self.assertEqual((False, False, [], []), (self.r[3]['wins']['a']['enabled'], self.r[3]['wins']['b']['enabled'],
                                                  self.r[3]['auth'], self.r[3]['gets']))

    def test_back_on_top_it_is_armed_again_after_the_delay(self):
        self.assertEqual((True, False), (self.r[4]['wins']['a']['top'], self.r[4]['wins']['a']['enabled']))
        self.assertEqual(True, self.r[5]['wins']['a']['enabled'])

    def test_the_password_wrong_then_right(self):
        self.assertEqual([['site.com', 'payment_auth', '']], self.r[6]['auth'])
        self.assertEqual({'count': 2, 'password': True, 'error': ''}, self.r[6]['top'])
        self.assertEqual(False, self.r[6]['wins']['a']['enabled'])      # off from the tap (E2)
        self.assertEqual(({'count': 2, 'password': True, 'error': 'Invalid Password'}, [], []),
                         (self.r[7]['top'], self.r[7]['derived'], self.r[7]['gets']))
        a = self.r[8]['wins']['a']
        self.assertEqual((['site.com'], [['site.com', True]]), (self.r[8]['derived'], self.r[8]['gets']))
        self.assertEqual(('Logged in to site.com', None), (a['title'], a['button']))


class TestBackWithoutATap(unittest.TestCase):
    # N5: open, wait, Back -> nothing asked, derived or sent

    def test_back(self):
        r = _run({'setting': True, 'password': 'secret', 'words': SEGWIT, 'answer': 'ok', 'steps': [
            ['open', 'a', A], ['wait', 2000], ['close', 'a'], ['wait', 300], ['look', ['a']]]})
        self.assertEqual(({'open': False}, [], [], []), (r[0]['wins']['a'], r[0]['auth'], r[0]['derived'],
                                                        r[0]['gets']))


class TestTheSettingOffAndTheAnswers(unittest.TestCase):

    def test_no_password_one_request_the_reason(self):
        r = _run({'setting': False, 'password': 'secret', 'words': SEGWIT, 'answer': 'error', 'steps': [
            ['open', 'a', A], ['wait', 1300], ['tap', 'a'], ['wait', 1500], ['look', ['a']]]})
        a = r[0]['wins']['a']
        self.assertEqual(([['site.com', 'payment_auth', '']], [['site.com', True]]), (r[0]['auth'], r[0]['gets']))
        self.assertEqual(('Error', "The LNURL server answered with an error:\n'no such account'", None),
                         (a['title'], a['message'], a['button']))

    def test_a_wallet_that_cannot(self):
        r = _run({'setting': True, 'password': None, 'words': XPUB, 'answer': 'ok', 'steps': [
            ['open', 'a', A], ['wait', 1300], ['tap', 'a'], ['wait', 300], ['look', ['a']]]})
        a = r[0]['wins']['a']
        self.assertEqual(('Error', CANNOT, None, None), (a['title'], a['message'], a['button'], a['domain']))
        self.assertEqual(([], []), (r[0]['auth'], r[0]['gets']))

    def test_the_wallet_changes(self):
        r = _run({'setting': False, 'password': None, 'words': SEGWIT, 'answer': 'ok', 'steps': [
            ['open', 'a', A], ['wait', 1300], ['walletLoaded'], ['wait', 300], ['tap', 'a'], ['wait', 300],
            ['look', ['a']]]})
        self.assertEqual(({'open': False}, []), (r[0]['wins']['a'], r[0]['gets']))


class TestInRussian(unittest.TestCase):
    """the shipped contrib/platurum/locale/po/ru_RU.po compiled by the shipped compiler, Electrum's catalog absent"""

    def test_the_texts(self):
        r = _run({'setting': False, 'password': None, 'words': SEGWIT, 'answer': 'ok', 'lang': 'ru_RU', 'steps': [
            ['open', 'a', A], ['open', 'b', B], ['look', ['a', 'b']], ['wait', 1300], ['tap', 'b'], ['wait', 1500],
            ['look', ['b']]]})
        a, b = r[0]['wins']['a'], r[0]['wins']['b']
        self.assertEqual(('Войти на site.com?', 'site.com', 'Сайт будет узнавать вас по ключу, который создаётся из '
                          'сид-фразы этого кошелька только для этого сайта. Ничего не оплачивается.', 'Войти'),
                         (a['title'], a['domain'], a['note'], a['button']))
        self.assertEqual(('Создать аккаунт на login.example?', 'Создать аккаунт'), (b['title'], b['button']))
        self.assertEqual('Сайт login.example принял ключ этого кошелька', r[1]['wins']['b']['title'])


if __name__ == '__main__':
    unittest.main()
