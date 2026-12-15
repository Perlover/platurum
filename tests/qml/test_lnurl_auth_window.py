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
only the button's look. The QELnurlAuth type is the real class with a recorder of its authRequired signal (and of
itself, so the scene reads its `armed` and `state`). The made-up server gives its answer in pieces, as aiohttp's stream
does (`content.read(n)` returns what has arrived, at most n bytes: fix round 1, P2). No row sleeps a fixed time for
the arming: it polls the window's object until armed, within a bound, and records when (fix round 1, I1, I2).

Rows: the window's texts (no title, the question and the domain in the content, no text larger than the domain
and centred (BR-590), the note, the verb); a tap at
once after opening -> nothing; armed only after the window has been on top about a second (not yet at 0.6 s); a second
window over it disarms it and is itself unarmed (E6); the first window, back on top, is armed again after the full
delay; with «Payment authentication» on: the password asked, a wrong one -> «Invalid Password», nothing derived,
nothing sent; the right one -> one request to the first window's host (E3), «Logged in to site.com»; open, armed, Back
-> nothing asked, derived or sent (N5); the setting off -> no password, one request; an ERROR -> the reason under the
title «Error»; while the
request is under way the second button says «Close» (P4); a wallet that cannot log in -> its sentence, the domain, no
button — neither «Log in» nor BR-599's «Enable login on sites…» (fix round 1 of bip39-auth, review B-F3) —, no title
«Error» (BR-590: not an error, an «info» icon); the wallet changed -> the window closes, nothing
sent. Fix round 1: a tap while the window closes (Cancel,
Back, the wallet changed) -> nothing asked or sent (P1); the app away from the screen -> disarmed, and back -> a tap at
once does nothing, armed only after the full delay (F4); the app's largest text size and a long legal host -> the
domain whole and reachable in the content, nothing under the buttons, and a short host as before (P3).
Expected values: literals by hand (the sentences of plan v2 D7, the hosts, the font sizes of Material 3's type scale:
headlineSmall 24, titleMedium 16).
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
CREATED = []   # every LnurlAuth object, in the order the windows made them
_sign = qelnurlauth.sign_login
def _counted_sign(ks, pw, req):
    DERIVED.append(req.domain)
    return _sign(ks, pw, req)
qelnurlauth.sign_login = _counted_sign

class LnurlAuth(QELnurlAuth):
    def __init__(self, parent=None):
        super().__init__(parent)
        CREATED.append(self)
        self.authRequired.connect(lambda m, a: AUTH.append([self.domain, m, a]))
qmlRegisterType(LnurlAuth, 'org.electrum', 1, 0, 'LnurlAuth')

import urllib.parse
class _Resp:
    # `content.read(n)` as aiohttp's StreamReader: what has arrived, at most n bytes — here never more than 5, so the
    # answer always comes in pieces (P2); read() with no size: the rest
    def __init__(self, status, body):
        self.status, self._body, self.content = status, body, self
    async def read(self, n=-1):
        k = len(self._body) if n is None or n < 0 else min(n, 5)
        part, self._body = self._body[:k], self._body[k:]
        return part
ANSWER = [P['answer']]      # the server's next answer: 'ok', 'error', or 'hold' (no answer: the request stays under way)
HOLD = asyncio.Event()      # never set
async def _server(method, url, *, on_finish=None, timeout=None, **kw):
    u = urllib.parse.urlsplit(url)
    d = dict(urllib.parse.parse_qsl(u.query))
    ok = verify_der(d['key'], bytes.fromhex(d['k1']), d['sig'])
    GETS.append([u.hostname, ok])
    if ANSWER[0] == 'hold':
        await HOLD.wait()
    body = {'ok': b'{"status":"OK"}', 'error': b'{"status":"ERROR","reason":"no such account"}'}[ANSWER[0]]
    return await on_finish(_Resp(200 if ANSWER[0] == 'ok' else 400, body))
Network.async_send_http_on_proxy = _server

def set_application_state(name):
    # the app leaves or comes back to the screen as Android's platform plugin tells Qt: QWindowSystemInterface's
    # handleApplicationStateChanged (exported by QtGui; synchronous delivery), so Qt.application.state changes and
    # its stateChanged reaches QML as on the phone
    import ctypes, PyQt6
    lib = ctypes.CDLL(os.path.join(os.path.dirname(PyQt6.__file__), 'Qt6', 'lib', 'libQt6Gui.so.6'))
    f = getattr(lib, '_ZN22QWindowSystemInterface29handleApplicationStateChangedINS_19SynchronousDeliveryEEEvN2Qt'
                     '16ApplicationStateEb')
    f.argtypes, f.restype = [ctypes.c_int, ctypes.c_bool], None
    state = {'active': Qt.ApplicationState.ApplicationActive, 'inactive': Qt.ApplicationState.ApplicationInactive,
             'suspended': Qt.ApplicationState.ApplicationSuspended}[name]
    f(state.value, False)
    if QGuiApplication.applicationState() != state:
        raise RuntimeError(f'the application state did not change to {name}')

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
config.GUI_QML_M3_TEXT_SCALE = P.get('textScale', 100)   # the app's «Text size» setting, in percent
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
    property var openedAt: ({})   // Date.now() when each window became fully open (Popup.opened)
""" + AUTH_FUNCTIONS + r"""
    function openLogin(name, pi) {
        var c = Qt.createComponent(Qt.resolvedUrl('LnurlAuthDialog.qml'))
        if (c.status !== Component.Ready) { console.log('LOGIN ' + c.errorString()); return false }
        var d = c.createObject(app, { pi: pi })
        wins[name] = d
        d.openedChanged.connect(function() { if (d.opened && openedAt[name] === undefined) openedAt[name] = Date.now() })
        d.open()
        return true
    }
    function now() { return Date.now() }
    function openedAtOf(name) { return openedAt[name] === undefined ? -1 : openedAt[name] }
    function cancel(name) {
        var d = wins[name], bs = d && d.buttons ? d.buttons : []
        for (var i = 0; i < bs.length; i++) if (bs[i].objectName === 'loginCancel') bs[i].clicked()
        return true
    }
    function back() {   // the Back key as main.qml's onClosing takes it: the top window, if it allows, doClose()
        var d = activeDialogs[activeDialogs.length - 1]
        if (d && d.allowClose) d.doClose()
        return true
    }
    function layout(name) {   // in the window's coordinates; a part's top and bottom in the content's own coordinates
        var d = wins[name]
        if (!d || !d.contentItem) return { open: false }
        var flick = d.contentItem
        function y(item, at) { return item.mapToItem(null, 0, at).y }
        function part(objectName) {
            var it = find(flick, objectName)
            if (!it || !it.visible) return null
            var top = it.mapToItem(flick.contentItem, 0, 0).y
            return { text: it.text, truncated: it.truncated, top: top, bottom: top + it.height, height: it.height,
                     implicitHeight: it.implicitHeight,
                     line: it.lineHeightMode === Text.FixedHeight ? it.lineHeight : it.font.pixelSize }
        }
        return { open: true, title: d.title, windowHeight: app.height,
                 dialogTop: y(d.background, 0), dialogBottom: y(d.background, d.background.height),
                 headerBottom: y(d.header, d.header.height), contentTop: y(flick, 0), contentBottom: y(flick, flick.height),
                 viewHeight: flick.height, contentHeight: flick.contentHeight, scrolls: flick.interactive,
                 footerTop: y(d.footer, 0),
                 question: part('loginQuestion'), domain: part('loginDomain'), message: part('loginMessage') }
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
        var b = button(d), c = null, e = null
        for (var i = 0; i < d.buttons.length; i++) {
            if (d.buttons[i].objectName === 'loginCancel') c = d.buttons[i]
            if (d.buttons[i].objectName === 'loginEnable') e = d.buttons[i]
        }
        var dom = find(d.contentItem, 'loginDomain'), note = find(d.contentItem, 'loginNote')
        var msg = find(d.contentItem, 'loginMessage'), q = find(d.contentItem, 'loginQuestion')
        return { open: true, opened: d.opened, title: d.title, icon: d.iconName,
                 question: q && q.visible ? q.text : null, questionSize: q && q.visible ? q.font.pixelSize : 0,
                 domain: dom && dom.visible ? dom.text : null, domainAlign: dom ? dom.horizontalAlignment : -1,
                 domainSize: dom ? dom.font.pixelSize : 0, domainFormat: dom ? dom.textFormat : -1,
                 largestOther: largestOther(d, dom),
                 note: note && note.visible ? note.text : null, message: msg && msg.visible ? msg.text : null,
                 button: b && b.visible ? b.text : null, enabled: b ? b.enabled : null, cancel: c ? c.text : null,
                 enable: e ? (e.visible ? e.text : null) : 'no such button',
                 top: activeDialogs.length > 0 && activeDialogs[activeDialogs.length - 1] === d }
    }
    // the largest font of every other visible text of the window (its header, content, buttons), with that text:
    // what the domain must be larger than (BR-590)
    function largestOther(d, dom) {
        var best = { size: 0, text: null }
        function walk(item) {
            if (!item || !item.visible) return
            if (item !== dom && typeof item.text === 'string' && item.text !== '' && item.font !== undefined
                    && item.font.pixelSize > best.size)
                best = { size: item.font.pixelSize, text: item.text }
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) walk(kids[i])
            if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
                walk(item.contentItem)
        }
        walk(d.background.parent)   // the popup's own item: the header, the content and the buttons are inside it
        return best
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

OBJS = {}     # window name -> its LnurlAuth object
MARKS = {}    # a name -> Date.now() at a step
ARMING = {}   # window name -> the last `armed` poll: {'armed', 'first', 'lastUnarmed'} (ms from its reference)

def obj_look(name):
    o = OBJS.get(name)
    try:
        return {'armed': o.armed, 'state': o.state} if o is not None else None
    except RuntimeError:   # destroyed with its window
        return None

def obj_state(name):
    o = OBJS.get(name)
    try:
        return o.state if o is not None else None
    except RuntimeError:
        return None

def poll(until, seconds):
    t0 = time.monotonic()
    while not until() and time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.003)

out = []
for step in P['steps']:
    kind = step[0]
    if kind == 'open':
        n = len(CREATED)
        ok = call('openLogin', step[1], PaymentIdentifier(None, step[2]))
        if not ok or len(CREATED) != n + 1:
            print('JSON ' + json.dumps({'error': 'the login window did not load'}))
            sys.stdout.flush()
            os._exit(0)
        OBJS[step[1]] = CREATED[-1]
    elif kind == 'wait':
        pump(step[1])
    elif kind == 'armed':
        # I1: poll (bounded: a hang guard, not an assertion) until the window's object is armed; each poll's time in
        # ms from the reference — the window's opening ('opened') or a mark. `armed` and the clock are read with no
        # event processed between them, so `lastUnarmed` is a moment it was unarmed and `first` one it was armed
        name, ref = step[1], step[2]
        rec = {'armed': False, 'first': None, 'lastUnarmed': None}
        t0 = time.monotonic()
        while time.monotonic() - t0 < 3.0:
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
            armed = bool(OBJS[name].armed)
            base = call('openedAtOf', name) if ref == 'opened' else MARKS[ref]
            ms = call('now') - base if base >= 0 else None
            if armed:
                rec.update(armed=True, first=ms)
                break
            if ms is not None:
                rec['lastUnarmed'] = ms
            time.sleep(0.003)
        ARMING[name] = rec
    elif kind == 'answered':   # the request answered (or the window gone): polled, bounded
        poll(lambda: obj_state(step[1]) not in ('authorizing', 'sending'), 5.0)
    elif kind == 'sent':       # the server got that many requests: polled, bounded
        poll(lambda: len(GETS) >= step[1], 5.0)
    elif kind == 'mark':
        MARKS[step[1]] = call('now')
    elif kind == 'tap':
        call('tap', step[1])
    elif kind == 'cancel':
        call('cancel', step[1])
    elif kind == 'back':
        call('back')
    elif kind == 'password':
        call('password', step[1])
    elif kind == 'close':
        call('close', step[1])
    elif kind == 'walletLoaded':
        daemon.walletLoaded.emit('', '')
    elif kind == 'appState':
        set_application_state(step[1])
    elif kind == 'answerWith':
        ANSWER[0] = step[1]
    elif kind == 'layout':
        pump(50)
        out.append({'layout': call('layout', step[1])})
    elif kind == 'look':
        pump(50)
        wins = {}
        for n in step[1]:
            wins[n] = call('look', n)
            if wins[n]['open']:   # (a closed window's object lingers here: no event loop runs its deferred delete)
                wins[n]['obj'] = obj_look(n)
        out.append({'wins': wins, 'top': json.loads(call('topDialog')), 'arming': json.loads(json.dumps(ARMING)),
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
C = f'keyauth://third.example/l?tag=login&k1={K1}'
# a legal host whose end is far from its start: labels of 63 characters, the longest a DNS label may be (review B's P3)
LONG = 'accounts.site.com.' + 'b' * 63 + '.' + 'c' * 63 + '.' + 'd' * 52 + '.evil.example'
LONG_LINK = f'keyauth://{LONG}/l?tag=login&k1={K1}'
NOTE = "The site will know you by a key made from this wallet's seed words for this site only. Nothing is paid."
# BR-599 (plan bip39-auth v2 D6, check-2 N-R6): the sentence names the kinds that cannot
CANNOT = ('This wallet cannot log in to sites. Hardware, watch-only, multisig and imported-key wallets cannot log in, '
          'nor can some wallets made by old versions of Electrum.')
REASON = "The LNURL server answered with an error:\n'no such account'"


class _Looks(unittest.TestCase):
    maxDiff = None

    def assertEqual(self, first, second, msg=None):   # a red row shows the scene's looks
        super().assertEqual(first, second, msg or (json.dumps(getattr(self, 'r', None), ensure_ascii=False)
                                                   + '\nscene stderr: ' + getattr(self, 'err', '')))

    def assertNotBeforeTheDelay(self, arming):
        # I2 (E6: «Log in» works once the window has been on top for about a second): armed at last, never at a poll
        # before 0.9 s from the reference (0.1 s of slack for the poll's step), and seen unarmed at 0.6 s or later
        self.assertEqual(True, arming['armed'])
        self.assertGreaterEqual(arming['first'], 900, json.dumps(arming))
        self.assertGreaterEqual(arming['lastUnarmed'], 600, json.dumps(arming))


class TestTheTapThePasswordTheTwoWindows(_Looks):
    """«Payment authentication» on, a wallet with a password"""

    @classmethod
    def setUpClass(cls):
        cls.r = _run({'setting': True, 'password': 'secret', 'words': SEGWIT, 'answer': 'ok', 'steps': [
            ['open', 'a', A], ['tap', 'a'], ['look', ['a']],                                   # 0: at once
            ['armed', 'a', 'opened'], ['look', ['a']],                                         # 1: armed
            ['open', 'b', B], ['look', ['a', 'b']],                                            # 2: B over A
            ['tap', 'b'], ['tap', 'a'], ['wait', 300], ['look', ['a', 'b']],                   # 3: both unarmed
            ['mark', 'b closed'], ['close', 'b'], ['wait', 300], ['look', ['a']],              # 4: A back, not yet armed
            ['armed', 'a', 'b closed'], ['look', ['a']],                                       # 5: A armed again
            ['tap', 'a'], ['wait', 300], ['look', ['a']],                                      # 6: the password asked
            ['password', 'wrong'], ['wait', 300], ['look', ['a']],                             # 7: wrong
            ['password', 'secret'], ['answered', 'a'], ['look', ['a']],                        # 8: right -> done
        ]})
        cls.err = _STDERR[0]

    def test_the_texts(self):
        a = self.r[0]['wins']['a']
        self.assertEqual(('', 'Log in to site.com?', 'site.com', NOTE, 'Log in'),
                         (a['title'], a['question'], a['domain'], a['note'], a['button']))
        self.assertEqual(0, a['domainFormat'])   # Text.PlainText
        # BR-590: the domain is the window's largest text and centred: 24 px (headlineSmall), the question 16 px
        # (titleMedium), every other text smaller than the domain; Text.AlignHCenter is 4; the header's icon «link»
        self.assertEqual((24, 16, 4, 'link'), (a['domainSize'], a['questionSize'], a['domainAlign'], a['icon']))
        self.assertLess(a['largestOther']['size'], a['domainSize'], json.dumps(a['largestOther']))
        b = self.r[2]['wins']['b']
        self.assertEqual(('', 'Create an account at login.example?', 'login.example', 'Create account'),
                         (b['title'], b['question'], b['domain'], b['button']))

    def test_a_tap_at_once_does_nothing(self):
        self.assertEqual((False, [], [], []), (self.r[0]['wins']['a']['enabled'], self.r[0]['auth'],
                                               self.r[0]['derived'], self.r[0]['gets']))

    def test_armed_after_the_delay(self):
        self.assertEqual((True, True), (self.r[1]['wins']['a']['enabled'], self.r[1]['wins']['a']['top']))
        self.assertNotBeforeTheDelay(self.r[1]['arming']['a'])   # from the window's opening

    def test_a_window_over_it_disarms_and_is_unarmed(self):
        # check-2 E6
        self.assertEqual((False, False), (self.r[2]['wins']['a']['enabled'], self.r[2]['wins']['b']['enabled']))
        self.assertEqual((False, False, [], []), (self.r[3]['wins']['a']['enabled'], self.r[3]['wins']['b']['enabled'],
                                                  self.r[3]['auth'], self.r[3]['gets']))

    def test_back_on_top_it_is_armed_again_after_the_delay(self):
        self.assertEqual((True, False), (self.r[4]['wins']['a']['top'], self.r[4]['wins']['a']['enabled']))
        self.assertEqual(True, self.r[5]['wins']['a']['enabled'])
        self.assertNotBeforeTheDelay(self.r[5]['arming']['a'])   # from B's close: the full delay again

    def test_the_password_wrong_then_right(self):
        self.assertEqual([['site.com', 'payment_auth', '']], self.r[6]['auth'])
        self.assertEqual({'count': 2, 'password': True, 'error': ''}, self.r[6]['top'])
        self.assertEqual(False, self.r[6]['wins']['a']['enabled'])      # off from the tap (E2)
        self.assertEqual(({'count': 2, 'password': True, 'error': 'Invalid Password'}, [], []),
                         (self.r[7]['top'], self.r[7]['derived'], self.r[7]['gets']))
        a = self.r[8]['wins']['a']
        self.assertEqual((['site.com'], [['site.com', True]]), (self.r[8]['derived'], self.r[8]['gets']))
        self.assertEqual(('', 'Logged in to site.com', None), (a['title'], a['question'], a['button']))


class TestBackWithoutATap(unittest.TestCase):
    # N5: open, armed, Back (as main.qml takes it) -> nothing asked, derived or sent

    def test_back(self):
        r = _run({'setting': True, 'password': 'secret', 'words': SEGWIT, 'answer': 'ok', 'steps': [
            ['open', 'a', A], ['armed', 'a', 'opened'], ['back'], ['wait', 300], ['look', ['a']]]})
        self.assertEqual((True, {'open': False}, [], [], []), (r[0]['arming']['a']['armed'], r[0]['wins']['a'],
                                                              r[0]['auth'], r[0]['derived'], r[0]['gets']))


class TestTheSettingOffAndTheAnswers(unittest.TestCase):

    def test_no_password_one_request_the_reason(self):
        r = _run({'setting': False, 'password': 'secret', 'words': SEGWIT, 'answer': 'error', 'steps': [
            ['open', 'a', A], ['armed', 'a', 'opened'], ['tap', 'a'], ['answered', 'a'], ['look', ['a']]]})
        a = r[0]['wins']['a']
        self.assertEqual(([['site.com', 'payment_auth', '']], [['site.com', True]]), (r[0]['auth'], r[0]['gets']))
        self.assertEqual(('Error', REASON, None), (a['title'], a['message'], a['button']))
        self.assertEqual('warning', a['icon'])   # BR-590: the site said no — still an error
        self.assertEqual((24, 4), (a['domainSize'], a['domainAlign']))   # BR-590: the domain keeps its size, centred

    def test_while_sending_the_window_only_closes(self):
        # P4: the one request under way — the second button no longer says «Cancel»: closing does not stop the login
        r = _run({'setting': False, 'password': None, 'words': SEGWIT, 'answer': 'hold', 'steps': [
            ['open', 'a', A], ['armed', 'a', 'opened'], ['look', ['a']], ['tap', 'a'], ['sent', 1],
            ['look', ['a']]]})
        self.assertEqual(('ready', 'Cancel'), (r[0]['wins']['a']['obj']['state'], r[0]['wins']['a']['cancel']))
        self.assertEqual(('sending', 'Close', [['site.com', True]]),
                         (r[1]['wins']['a']['obj']['state'], r[1]['wins']['a']['cancel'], r[1]['gets']))

    def test_a_wallet_that_cannot(self):
        r = _run({'setting': True, 'password': None, 'words': XPUB, 'answer': 'ok', 'steps': [
            ['open', 'a', A], ['armed', 'a', 'opened'], ['tap', 'a'], ['wait', 300], ['look', ['a']]]})
        a = r[0]['wins']['a']
        # BR-590: a wallet that cannot log in is not an error — no title «Error», an «info» icon; BR-599 (fix round 1,
        # review B-F3): nor does it offer «Enable login on sites…» (acceptance 4: as before)
        self.assertEqual(('', CANNOT, None, None, 'site.com', 'info'),
                         (a['title'], a['message'], a['button'], a['enable'], a['domain'], a['icon']))
        self.assertEqual((24, 4), (a['domainSize'], a['domainAlign']))   # BR-590: the domain keeps its size, centred
        self.assertEqual((True, [], []), (r[0]['arming']['a']['armed'], r[0]['auth'], r[0]['gets']))

    def test_the_wallet_changes(self):
        r = _run({'setting': False, 'password': None, 'words': SEGWIT, 'answer': 'ok', 'steps': [
            ['open', 'a', A], ['armed', 'a', 'opened'], ['walletLoaded'], ['wait', 300], ['tap', 'a'], ['wait', 300],
            ['look', ['a']]]})
        self.assertEqual(({'open': False}, []), (r[0]['wins']['a'], r[0]['gets']))


class TestAClosingWindowTakesNoTap(_Looks):
    """P1 (review B; A F3): «Log in» tapped while its window is closing — the close animation still shows the button —
    by Cancel, by Back, by the wallet changing: nothing asked, nothing sent. «Payment authentication» off and no
    password, so a tap that got through would send at once. The tap follows the close with no event in between."""

    @classmethod
    def setUpClass(cls):
        cls.r = _run({'setting': False, 'password': None, 'words': SEGWIT, 'answer': 'ok', 'steps': [
            ['open', 'a', A], ['armed', 'a', 'opened'], ['cancel', 'a'], ['tap', 'a'], ['wait', 300],
            ['look', ['a']],                                                                        # 0: Cancel
            ['open', 'b', B], ['armed', 'b', 'opened'], ['back'], ['tap', 'b'], ['wait', 300],
            ['look', ['b']],                                                                        # 1: Back
            ['open', 'c', C], ['armed', 'c', 'opened'], ['walletLoaded'], ['tap', 'c'], ['wait', 300],
            ['look', ['c']],                                                                        # 2: the wallet
        ]})
        cls.err = _STDERR[0]

    def test_cancel(self):
        self.assertEqual((True, {'open': False}, [], []), (self.r[0]['arming']['a']['armed'], self.r[0]['wins']['a'],
                                                           self.r[0]['auth'], self.r[0]['gets']))

    def test_back(self):
        self.assertEqual((True, {'open': False}, [], []), (self.r[1]['arming']['b']['armed'], self.r[1]['wins']['b'],
                                                           self.r[1]['auth'], self.r[1]['gets']))

    def test_the_wallet_changed(self):
        self.assertEqual((True, {'open': False}, [], []), (self.r[2]['arming']['c']['armed'], self.r[2]['wins']['c'],
                                                           self.r[2]['auth'], self.r[2]['gets']))


class TestTheAppAwayAndBack(_Looks):
    """F4 (review A): the app leaves the screen (another app, the lock screen, the notification shade) with an armed
    login window on top, and comes back. First away and back with no event processed in between (as when the phone
    runs no timer while the app is away): a tap at once does nothing, armed only after the full delay. Then away for a
    while: disarmed, a tap does nothing; back: a tap at once does nothing, armed only after the full delay again,
    counted from the return; then a tap logs in. The app's state changes as on the phone (set_application_state)."""

    @classmethod
    def setUpClass(cls):
        cls.r = _run({'setting': False, 'password': None, 'words': SEGWIT, 'answer': 'ok', 'steps': [
            ['open', 'a', A], ['armed', 'a', 'opened'], ['look', ['a']],                             # 0: armed
            ['appState', 'inactive'], ['appState', 'suspended'], ['appState', 'active'], ['mark', 'back 1'],
            ['tap', 'a'], ['look', ['a']],                                                           # 1: no tick away
            ['armed', 'a', 'back 1'], ['look', ['a']],                                               # 2: armed again
            ['appState', 'inactive'], ['appState', 'suspended'], ['wait', 300], ['look', ['a']],      # 3: away
            ['tap', 'a'], ['wait', 300], ['look', ['a']],                                            # 4: a tap away
            ['appState', 'active'], ['mark', 'back 2'], ['tap', 'a'], ['look', ['a']],               # 5: back, a tap
            ['armed', 'a', 'back 2'], ['look', ['a']],                                               # 6: armed again
            ['tap', 'a'], ['answered', 'a'], ['look', ['a']],                                        # 7: logged in
        ]})
        cls.err = _STDERR[0]

    def test_away_and_back_at_once(self):
        self.assertEqual(({'armed': True, 'state': 'ready'}, True), (self.r[0]['wins']['a']['obj'],
                                                                    self.r[0]['wins']['a']['enabled']))
        self.assertEqual(({'armed': False, 'state': 'ready'}, [], []), (self.r[1]['wins']['a']['obj'],
                                                                       self.r[1]['auth'], self.r[1]['gets']))
        self.assertEqual(True, self.r[2]['wins']['a']['enabled'])
        self.assertNotBeforeTheDelay(self.r[2]['arming']['a'])   # from the return

    def test_away_it_is_disarmed(self):
        self.assertEqual(({'armed': False, 'state': 'ready'}, False), (self.r[3]['wins']['a']['obj'],
                                                                      self.r[3]['wins']['a']['enabled']))
        self.assertEqual(([], []), (self.r[4]['auth'], self.r[4]['gets']))

    def test_back_a_tap_at_once_does_nothing(self):
        self.assertEqual(({'armed': False, 'state': 'ready'}, [], []), (self.r[5]['wins']['a']['obj'],
                                                                       self.r[5]['auth'], self.r[5]['gets']))

    def test_back_armed_only_after_the_full_delay(self):
        self.assertEqual(True, self.r[6]['wins']['a']['enabled'])
        self.assertNotBeforeTheDelay(self.r[6]['arming']['a'])   # from the return

    def test_then_the_tap_logs_in(self):
        self.assertEqual(([['site.com', 'payment_auth', '']], [['site.com', True]], 'Logged in to site.com'),
                         (self.r[7]['auth'], self.r[7]['gets'], self.r[7]['wins']['a']['question']))


class TestALongDomainAtTheLargestText(_Looks):
    """P3 (review B): the app's largest «Text size» (150 %) and a long legal host whose end is far from its start.
    Nothing of the domain in the window's fixed header (it does not scroll): the question and the domain lie in the
    content, which sits between the header and the buttons, on the screen, at least a line of the domain high, and
    scrolls when taller than its view — so every character of the domain can be brought into view; nothing elided.
    The same once the site answered (OK: the answer names the domain; ERROR: the domain stays shown, B n1). And a
    short host at 100 %: all of it in view without scrolling, as before. BR-590: the domain still the window's largest
    text at 150 %."""

    @classmethod
    def setUpClass(cls):
        cls.r = _run({'setting': False, 'password': None, 'words': SEGWIT, 'answer': 'ok', 'textScale': 150,
                      'steps': [
            ['open', 'a', LONG_LINK], ['armed', 'a', 'opened'], ['layout', 'a'],                     # 0: asking
            ['tap', 'a'], ['answered', 'a'], ['layout', 'a'],                                        # 1: done
            ['answerWith', 'error'], ['open', 'b', LONG_LINK], ['armed', 'b', 'opened'], ['tap', 'b'],
            ['answered', 'b'], ['layout', 'b'],                                                      # 2: failed
            ['look', ['a', 'b']],                                                                    # 3
        ]})
        cls.short = _run({'setting': False, 'password': None, 'words': SEGWIT, 'answer': 'ok', 'steps': [
            ['open', 'a', A], ['armed', 'a', 'opened'], ['layout', 'a']]})
        cls.err = _STDERR[0]

    def assertInTheContent(self, lay, part, text):
        msg = json.dumps(lay)
        self.assertEqual((True, text, False), (lay['open'], (lay[part] or {}).get('text'),
                                               (lay[part] or {}).get('truncated')), msg)
        # the content's view: below the header, above the buttons, a line of the domain high at least
        self.assertLessEqual(lay['headerBottom'], lay['footerTop'], msg)
        self.assertLessEqual(lay['headerBottom'], lay['contentTop'], msg)
        self.assertLessEqual(lay['contentBottom'], lay['footerTop'], msg)
        self.assertGreaterEqual(lay['viewHeight'], lay['domain']['line'], msg)
        # the window on the screen
        self.assertGreaterEqual(lay['dialogTop'], 0, msg)
        self.assertLessEqual(lay['dialogBottom'], lay['windowHeight'], msg)
        # the part whole inside the content, which scrolls when it is taller than its view
        self.assertGreaterEqual(lay[part]['top'], 0, msg)
        self.assertLessEqual(lay[part]['bottom'], lay['contentHeight'], msg)
        self.assertGreaterEqual(lay[part]['height'], lay[part]['implicitHeight'], msg)
        self.assertEqual(lay['contentHeight'] > lay['viewHeight'], lay['scrolls'], msg)

    def test_asking(self):
        lay = self.r[0]['layout']
        self.assertInTheContent(lay, 'domain', LONG)
        self.assertInTheContent(lay, 'question', f'Log in to {LONG}?')
        self.assertEqual('', lay['title'])

    def test_done(self):
        lay = self.r[1]['layout']
        self.assertInTheContent(lay, 'domain', LONG)
        self.assertInTheContent(lay, 'question', f'Logged in to {LONG}')
        self.assertEqual('', lay['title'])

    def test_failed(self):
        lay = self.r[2]['layout']
        self.assertEqual('Error', lay['title'])
        self.assertInTheContent(lay, 'domain', LONG)
        self.assertInTheContent(lay, 'message', REASON)

    def test_the_domain_is_the_largest_text(self):
        # BR-590 at 150 %: the domain 36 px (headlineSmall 24 x 1.5), centred (Text.AlignHCenter is 4), every other
        # text of the window smaller — the answer «Logged in to …» included
        a = self.r[3]['wins']['a']
        self.assertEqual((36, 4), (a['domainSize'], a['domainAlign']), json.dumps(a))
        self.assertLess(a['largestOther']['size'], a['domainSize'], json.dumps(a['largestOther']))

    def test_a_short_host_at_100_percent(self):
        lay = self.short[0]['layout']
        self.assertInTheContent(lay, 'domain', 'site.com')
        self.assertInTheContent(lay, 'question', 'Log in to site.com?')
        self.assertEqual(False, lay['scrolls'], json.dumps(lay))


class TestInRussian(unittest.TestCase):
    """the shipped contrib/platurum/locale/po/ru_RU.po compiled by the shipped compiler, Electrum's catalog absent"""

    def test_the_texts(self):
        r = _run({'setting': False, 'password': None, 'words': SEGWIT, 'answer': 'ok', 'lang': 'ru_RU', 'steps': [
            ['open', 'a', A], ['open', 'b', B], ['look', ['a', 'b']], ['armed', 'b', 'opened'], ['tap', 'b'],
            ['answered', 'b'], ['look', ['b']]]})
        a, b = r[0]['wins']['a'], r[0]['wins']['b']
        self.assertEqual(('', 'Войти на site.com?', 'site.com', 'Сайт будет узнавать вас по ключу, который создаётся '
                          'из сид-фразы этого кошелька только для этого сайта. Ничего не оплачивается.', 'Войти'),
                         (a['title'], a['question'], a['domain'], a['note'], a['button']))
        self.assertEqual(('', 'Создать аккаунт на login.example?', 'Создать аккаунт'),
                         (b['title'], b['question'], b['button']))
        self.assertEqual('Сайт login.example принял ключ этого кошелька', r[1]['wins']['b']['question'])


class TestALinkWithASpaceInItsQuery(unittest.TestCase):
    """BR-598 (plan auth-space v2, brief item 1), Q1: the shape of the link a site showed the owner — LUD-17's
    `keyauth://` with an explicit port and the person's name typed in its query with a space and Cyrillic letters —
    opens the window that asks to log in to the site (not «This login link is damaged…»); the tap sends one request to
    that host, and its signature verifies. Expected values: literals by hand"""
    maxDiff = None

    def test_it_opens_and_logs_in(self):
        link = ('keyauth://login.example:443/lnurlauth/register-callback?userId=6f1c2d3e-0000-4000-8000-123456789abc'
                f'&name=Platurum новый&tag=login&k1={K1}')
        r = _run({'setting': False, 'password': None, 'words': SEGWIT, 'answer': 'ok', 'steps': [
            ['open', 'a', link], ['armed', 'a', 'opened'], ['look', ['a']], ['tap', 'a'], ['answered', 'a'],
            ['look', ['a']]]})
        a = r[0]['wins']['a']
        self.assertEqual(('', 'Log in to login.example?', 'login.example', 'Log in'),
                         (a['title'], a['question'], a['domain'], a['button']))
        self.assertEqual(([['login.example', True]], 'Logged in to login.example'),
                         (r[1]['gets'], r[1]['wins']['a']['question']))


if __name__ == '__main__':
    unittest.main()
