"""Platurum, track bip39-auth (BR-599), plan v2 D6 + edits E5, E6 and R1 of its checks, acceptance 2, 3 and 7: the REAL
login window (components_m3/LnurlAuthDialog.qml) and the REAL words dialog it opens (LnurlAuthWordsDialog.qml) over the
REAL QELnurlAuth and a REAL wallet restored from BIP39 words as 1.2.x restored it (no login node), in a subprocess
(offscreen Qt, the app's Material style).

The scene: a window with the app's `activeDialogs` (kept by the real M3DialogBase), the REAL M3KeyboardZone and
M3KeyboardFollower bound as main.qml binds them with a fake keyboard (the harness of tests/qml/test_qml_keyboard_tap.py,
its `_ZONE` taken as it is), the real PasswordDialog.qml and MessageDialog.qml, and main.qml's own authentication
functions cut from the shipped main.qml by their markers and run as they are (linter, in that part: main.qml is read as
TEXT to cut them out; nothing is asserted on that text — as tests/qml/test_lnurl_auth_window.py does). AppController:
a stand-in with a writable `secureWindow` that records every value it is given (N-R5); `isAndroid()` false, so the seed
field takes typed text (true for the seed keyboard's row: the field read-only, as on the phone); the phone's font scale
1.0 (2.0 for the large text row); the seed field's `Bitcoin` object is the real QEBitcoin. «Payment authentication» is
on and the wallet has a password. The network: Network.async_send_http_on_proxy replaced by a made-up LUD-04 server that
verifies the signature (the plain-Python ECDSA of tests/test_lnurl_auth.py). A «tap» calls the button's onClicked
whether the button is enabled or not: the guards are measured, not only the buttons' looks.
Rows:
- the refusal: the sentence of a wallet without a login key, «Enable login on sites…» shown, off until the window is
  armed (R1), on once armed;
- the words dialog: secure while open in both steps, not after it closed (E5); the passphrase field named as the
  restore named it, «Enter your custom word(s)» (fix round 1, B-N4); wrong words -> «Nothing was saved», the dialog
  still open, no node, both fields kept for a fix (plan D6; fix round 1, B-N3); the right words -> the dialog closed,
  the login window `ready`, no password asked so far (acceptance 3); «Log in» -> the password asked, then ONE request
  whose key is the second implementation's;
- the seed keyboard (fix round 1, B-F2; on the phone the field is read-only, these keys are the only way to type the
  words): its keys, a suggestion chip and backspace pressed by mouse -> the field's text; all the words typed so, then
  «Next», «Enable login» -> the node stored, the login window `ready`;
- closing (E6): the words dialog cancelled (its X), closed by Back, closed by the wallet changing — each followed by a
  tap on its «Enable login» (the right words and passphrase were typed before the close; the close clears the fields,
  so the tap carries empty ones): no enable, no node; R1: the login window cancelled, closed by Back, closed by the
  wallet changing — each followed by a tap on its «Enable login on sites…»: no words dialog;
- the keyboard (acceptance 7, BR-427's rule): with the fake keyboard open over the passphrase field (typed key by key),
  ONE tap on «Enable login» (press, the keyboard closes, a wait, a move of 1 px, the release) = one enable with the
  typed passphrase, the button moved 0 px, the zone held at the press; the same for «Next» with the words field
  focused;
- a large text (fix round 1, B-F1): a 360 dp screen, the phone's font scale 2.0 (an effective x2, the standard of
  tests/qml/test_qml_text_scale.py TestLayoutsAtTwice), the labels of the login window's refusal and of the words
  dialog's two steps set, one language at a time, to English and to every language of the fork's catalog (an entry the
  fork leaves to Electrum's catalog shows English here, as this scene has no Electrum catalog): every visible button
  inside its row, the window's card and the screen, its label inside it (shortened with «…» where too long); the
  widest label of each button is printed, measured; at 1.0 the English buttons as wide as their labels ask, at the end
  of their row, nothing shortened;
- 100 % in every language (review 2, R-1): a 360 dp screen, the phone's font scale 1.0, the same labels, each language in
  a fresh words dialog whose labels are set at its creation (before its first layout): a label of «Back», «Next» or
  «Enable login» shortened with «…» only where its button asks more than its row leaves it.
Expected values: literals by hand (the sentences of plan v2, the moves in px, the counts, labelLarge's 14 px of the
Material 3 type scale) and the second implementation of tests/test_lnurl_auth.py for the key.
"""
import json
import os
import subprocess
import sys
import unittest

from .test_qml_keyboard_tap import _ZONE, WIDTH, HEIGHT, FREE, STATUS, NAV
from ..test_lnurl_auth import second_key_bip39, BIP39

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
WRONG = 'legal winner thank year wave sausage worth useful legal winner thank yellow'
PASSPHRASE = 'pass'
NO_KEY = ('This wallet keeps no seed words, so it cannot log in to sites yet. If it was restored from BIP39 seed words, '
          'enter them once to turn logging in on.')
NOT_MATCHING = "These words and passphrase do not make this wallet's keys. Nothing was saved."
ENABLE = 'Enable login on sites…'

_SCRIPT = r'''
import asyncio, json, os, sys, tempfile, time
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QMetaObject, Qt, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtCore import Q_ARG, Q_RETURN_ARG
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
P = json.loads(sys.argv[1])
M3 = os.path.join(os.getcwd(), 'electrum', 'gui', 'qml', 'components_m3')

from electrum import util
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qewallet import QEWallet
from electrum.gui.qml.qebitcoin import QEBitcoin
from electrum.gui.qml.qelnurlauth import QELnurlAuth
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier
from tests.test_lnurl_auth import verify_der
from tests.test_lnurl_auth_bip39 import old_restore

loop, stopping, loop_thread = util.create_and_start_event_loop()

AUTH = []      # (method, message) of every authRequired
ENABLES = []   # (passphrase, answer) of every enable that reached the object
GETS = []      # (raw host, verified, key) of every request
CREATED = []

class LnurlAuth(QELnurlAuth):
    def __init__(self, parent=None):
        super().__init__(parent)
        CREATED.append(self)
        self.authRequired.connect(lambda m, a: AUTH.append([m, a]))
    @pyqtSlot(str, str, result=str)
    def enable(self, words, passphrase):
        answer = super().enable(words, passphrase)
        ENABLES.append([passphrase, answer])
        return answer
qmlRegisterType(LnurlAuth, 'org.electrum', 1, 0, 'LnurlAuth')
qmlRegisterType(QEBitcoin, 'org.electrum', 1, 0, 'Bitcoin')

import urllib.parse
class _Resp:
    def __init__(self, status, body):
        self.status, self._body, self.content = status, body, self
    async def read(self, n=-1):
        k = len(self._body) if n is None or n < 0 else min(n, 5)
        part, self._body = self._body[:k], self._body[k:]
        return part
async def _server(method, url, *, on_finish=None, timeout=None, **kw):
    u = urllib.parse.urlsplit(url)
    d = dict(urllib.parse.parse_qsl(u.query))
    GETS.append([u.hostname, verify_der(d['key'], bytes.fromhex(d['k1']), d['sig']), d['key']])
    return await on_finish(_Resp(200, b'{"status":"OK"}'))
Network.async_send_http_on_proxy = _server

class AppController(QObject):
    secureWindowChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._secure = False
        self.history = []
    @pyqtProperty(bool, notify=secureWindowChanged)
    def secureWindow(self): return self._secure
    @secureWindow.setter
    def secureWindow(self, value):
        self._secure = bool(value)
        self.history.append(self._secure)
        self.secureWindowChanged.emit()
    @pyqtSlot(result=float)
    def systemFontScale(self): return float(P.get('fontScale', 1.0))
    @pyqtSlot(result=bool)
    def isAndroid(self): return bool(P.get('android'))
    @pyqtSlot(str, str, bool)
    def setSystemBarColors(self, status, navigation, light): pass
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(result=str)
    def clipboardToText(self): return ''

class Biometrics(QObject):
    @pyqtProperty(bool, constant=True)
    def isAvailable(self): return False
    @pyqtProperty(bool, constant=True)
    def isEnabled(self): return False

config = SimpleConfig({'electrum_path': tempfile.mkdtemp(prefix='electrum-unittest-lnurl-auth-words-')})
config.GUI_QML_PAYMENT_AUTHENTICATION = True
QEConfig.instance = None
q = QEConfig(config)
w = old_restore(config, P['words'], passphrase=P['passphrase'], password='secret')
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
controller, biometrics = AppController(), Biometrics()
ctx.setContextProperty('AppController', controller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('Biometrics', biometrics)
ctx.setContextProperty('FixedFont', 'PT Mono')
qml = ('import "%s"\nimport "%s"\n' % (QUrl.fromLocalFile(M3).toString(),
                                        QUrl.fromLocalFile(os.path.join(M3, 'controls')).toString())
       + P['qml'].replace('%AUTH_FUNCTIONS%', AUTH_FUNCTIONS))
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(M3, 'scene.qml')))
win = c.create()
if win is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)
pump(200)

def call(name, *args):
    r = QMetaObject.invokeMethod(win, name, Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'),
                                 *[Q_ARG('QVariant', a) for a in args])
    return r.toVariant() if hasattr(r, 'toVariant') else r

def poll(until, seconds):
    t0 = time.monotonic()
    while not until() and time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.003)

def state():
    try:
        return CREATED[-1].state if CREATED else None
    except RuntimeError:
        return None

out = []
for step in P['steps']:
    kind = step[0]
    if kind == 'open':
        if not call('openLogin', PaymentIdentifier(None, step[1])):
            print('JSON ' + json.dumps({'error': 'the login window did not load'}))
            sys.stdout.flush()
            os._exit(0)
    elif kind == 'armed':      # polled, bounded (a hang guard): the login window's object armed
        poll(lambda: CREATED and CREATED[-1].armed, 3.0)
    elif kind == 'answered':
        poll(lambda: state() not in ('authorizing', 'sending'), 5.0)
    elif kind == 'wait':
        pump(step[1])
    elif kind == 'walletLoaded':
        daemon.walletLoaded.emit('', '')
    elif kind == 'js':          # a function of the scene with its arguments; its answer recorded when asked
        r = call(step[1], *step[2:])
        if step[1] in ('gesture', 'measure', 'fresh', 'keys', 'chip', 'backspace', 'field'):
            out.append({step[1]: json.loads(r)})
    elif kind == 'look':
        pump(50)
        look = json.loads(call('look'))
        look.update(enables=list(ENABLES), auth=list(AUTH), gets=list(GETS), node=bool(w.keystore.lud05_xprv),
                    stored='lud05_xprv' in w.db.get('keystore'), secureHistory=list(controller.history),
                    state=state())
        out.append(look)
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_QML = r'''
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtTest
ApplicationWindow {
    id: app
    width: %WIDTH%
    height: %HEIGHT%
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: %NAV%
    property var activeDialogs: []
    property var _pendingBiometricAuth: null
    property Item keyboardFreeZone: _keyboardFreeZone
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    property Component passwordDialog: Component { PasswordDialog { onClosed: destroy() } }
    property Component messageDialog: Component { MessageDialog { onClosed: destroy() } }
    property var login: null
    property var captured: null
''' + _ZONE + r'''
%AUTH_FUNCTIONS%
    TestCase { id: tc; when: false; name: 'gestures' }
    function openLogin(pi) {
        var c = Qt.createComponent(Qt.resolvedUrl('LnurlAuthDialog.qml'))
        if (c.status !== Component.Ready) { console.log('LOGIN ' + c.errorString()); return false }
        login = c.createObject(app, { pi: pi })
        login.open()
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
    function loginButton(name) {
        if (!login || !login.buttons) return null
        for (var i = 0; i < login.buttons.length; i++) if (login.buttons[i].objectName === name) return login.buttons[i]
        return null
    }
    function wordsDialogs() {
        var l = []
        for (var i = 0; i < activeDialogs.length; i++) if (activeDialogs[i].step !== undefined) l.push(activeDialogs[i])
        return l
    }
    function words() { var l = wordsDialogs(); return l.length ? l[l.length - 1] : null }
    function part(name) { var d = words(); return d ? find(d.contentItem, name) : null }
    function tapLoginEnable() { var b = loginButton('loginEnable'); if (b) b.clicked(); return true }
    function setWords(text) { part('wordsField').text = text; return true }
    function setPassphrase(text) { part('passphraseField').text = text; return true }
    function tapWords(name) { part(name).clicked(); return true }
    function captureWordsEnable() { captured = part('wordsEnable'); return true }
    function captureLoginEnable() { captured = loginButton('loginEnable'); return true }
    function tapCaptured() { try { captured.clicked() } catch (e) { console.log('tap: ' + e) } return true }
    function cancelWords() { words().doReject(); return true }
    function cancelLogin() { loginButton('loginCancel').clicked(); return true }
    function back() { var d = activeDialogs[activeDialogs.length - 1]; if (d && d.allowClose) d.doClose(); return true }
    function tapLogin() { var b = loginButton('loginButton'); if (b) b.clicked(); return true }
    function password(text) { activeDialogs[activeDialogs.length - 1].passwordEntered(text); return true }
    function look() {
        var top = activeDialogs[activeDialogs.length - 1]
        var d = words()
        var e = loginButton('loginEnable')
        var msg = login ? find(login.contentItem, 'loginMessage') : null
        var outcome = d ? find(d.contentItem, 'wordsOutcome') : null
        return JSON.stringify({
            login: login && login.opened !== undefined ? { message: msg && msg.visible ? msg.text : null,
                     enable: e && e.visible ? e.text : null, enableEnabled: e ? e.enabled : null,
                     title: login.title, icon: login.iconName } : null,
            words: d ? { step: d.step, outcome: outcome && outcome.visible ? outcome.text : null,
                         title: d.title, fields: [find(d.contentItem, 'wordsField').text,
                                                  find(d.contentItem, 'passphraseField').text],
                         passphraseLabel: find(d.contentItem, 'passphraseField').label } : null,
            wordsCount: wordsDialogs().length,
            top: !top ? 'none' : top.step !== undefined ? 'words' : top.passwordEntered !== undefined ? 'password'
                 : top === login ? 'login' : 'other',
            secure: AppController.secureWindow })
    }
    // every item under `item` for which `pred` holds, each once: a Flickable's or a control's contentItem is one of its
    // children already, a popup's (no children) is walked by itself
    function _findAll(item, pred, acc) {
        if (!item) return acc
        if (pred(item) && acc.indexOf(item) < 0) acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) _findAll(kids[i], pred, acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _findAll(item.contentItem, pred, acc)
        return acc
    }
    // fix round 1, B-F2: the words dialog's seed keyboard pressed as a finger presses it — a mouse click on the middle
    // of a visible key (`keys`: the keys of `text` one by one), of the suggestion chip `word`, of backspace
    function _press(item) { tc.mouseClick(item); tc.wait(20) }
    function _keysOf(pred) {
        return _findAll(words().contentItem, function(x) {
            return x.widthInKeys !== undefined && x.key !== undefined && x.visible && pred(x) }, [])
    }
    function keys(text) {
        for (var i = 0; i < text.length; i++) {
            var c = text[i]
            var k = _keysOf(function(x) { return x.key === c })
            if (k.length !== 1) return JSON.stringify('keys for ' + c + ': ' + k.length)
            _press(k[0])
        }
        return JSON.stringify('ok')
    }
    function chip(word) {
        var c = _findAll(words().contentItem, function(x) {
            return x.swipeGuarded !== undefined && x.text === word && x.visible }, [])
        if (c.length !== 1) return JSON.stringify('chips ' + word + ': ' + c.length)
        _press(c[0])
        return JSON.stringify('ok')
    }
    function backspace() {
        var k = _keysOf(function(x) { return x.key === '<' })
        if (k.length !== 1) return JSON.stringify('backspace keys: ' + k.length)
        _press(k[0])
        return JSON.stringify('ok')
    }
    function field() {
        var f = part('wordsField')
        return JSON.stringify({ text: f.text, readOnly: f.textArea.readOnly })
    }
    // fix round 1, B-F1: for each set of `labels` (objectName -> text), the buttons of the login window (`where`
    // 'login') or of the words dialog given those labels, then, once laid out, each of them measured in px of the
    // screen: the button, its row (its parent: the window's Flow or RowLayout), the window's card (its background), its
    // label (the Text of M3IconLabel), the screen
    function _box(item) {
        var p = item.mapToItem(app.contentItem, 0, 0)
        return [Math.round(p.x * 10) / 10, Math.round((p.x + item.width) * 10) / 10]
    }
    function measure(json) {
        var g = JSON.parse(json)
        var rows = []
        var button = function(name) { return g.where === 'login' ? loginButton(name) : part(name) }
        for (var i = 0; i < g.sets.length; i++) {
            var s = g.sets[i], names = Object.keys(s.labels), j
            for (j = 0; j < names.length; j++)
                button(names[j]).text = s.labels[names[j]]
            var positioner = button(names[0]).parent
            if (typeof positioner.forceLayout === 'function')
                positioner.forceLayout()
            tc.wait(100)
            var card = _box(g.where === 'login' ? login.background : words().background)
            for (j = 0; j < names.length; j++) {
                var b = button(names[j])
                var label = _findAll(b.contentItem, function(x) {
                    return x.elide !== undefined && x.truncated !== undefined }, [])[0]
                rows.push({ lang: s.lang, name: names[j], text: b.text, visible: b.visible, button: _box(b),
                            row: _box(b.parent), card: card, label: _box(label), screen: [0, app.width],
                            width: Math.round(b.width * 10) / 10, implicitWidth: Math.round(b.implicitWidth * 10) / 10,
                            truncated: label.truncated, pixelSize: label.font.pixelSize })
            }
        }
        return JSON.stringify(rows)
    }
    // review 2, R-1: each visible button of the words dialog `d`'s row: what it asks (implicitWidth), what it is given,
    // whether its label is shortened, and what its row leaves it (`available`: the row's width less the widths of the
    // other visible buttons and the spacings between the visible items; the spacer, which yields all its width, counts 0)
    function _room(d, lang) {
        var rows = []
        var names = ['wordsBack', 'wordsNext', 'wordsEnable']
        for (var i = 0; i < names.length; i++) {
            var b = find(d.contentItem, names[i])
            if (!b.visible)
                continue
            var row = b.parent, kids = row.children, taken = 0, shown = 0
            for (var j = 0; j < kids.length; j++) {
                if (!kids[j].visible)
                    continue
                shown++
                if (kids[j] !== b && kids[j].text !== undefined)
                    taken += kids[j].width
            }
            var label = _findAll(b.contentItem, function(x) {
                return x.elide !== undefined && x.truncated !== undefined }, [])[0]
            rows.push({ lang: lang, step: d.step, name: names[i], text: b.text, implicitWidth: b.implicitWidth,
                        width: b.width, available: row.width - taken - row.spacing * (shown - 1),
                        truncated: label.truncated, pixelSize: label.font.pixelSize })
        }
        return rows
    }
    // for each set of `labels` (objectName -> text) a FRESH words dialog (the component and the parent of the login
    // window's _openWords), its labels set at its creation, before it opens and is first laid out, as a language sets
    // them in the app: its row measured at «words», then at «passphrase» (`words` typed, «Next» tapped); then closed
    function fresh(json) {
        var g = JSON.parse(json), rows = []
        var c = Qt.createComponent(Qt.resolvedUrl('LnurlAuthWordsDialog.qml'))
        if (c.status !== Component.Ready)
            return JSON.stringify('LnurlAuthWordsDialog: ' + c.errorString())
        for (var i = 0; i < g.sets.length; i++) {
            var s = g.sets[i], names = Object.keys(s.labels)
            var d = c.createObject(app, { auth: null })
            for (var j = 0; j < names.length; j++)
                find(d.contentItem, names[j]).text = s.labels[names[j]]
            d.open()
            tc.wait(400)
            rows = rows.concat(_room(d, s.lang))
            find(d.contentItem, 'wordsField').text = g.words
            find(d.contentItem, 'wordsNext').clicked()
            tc.wait(200)
            rows = rows.concat(_room(d, s.lang))
            d.close()
            tc.wait(300)
        }
        return JSON.stringify(rows)
    }
    // acceptance 7 (BR-427's rule, the gesture of tests/qml/test_qml_keyboard_tap.py): `field` focused, the fake
    // keyboard opened, `typed` typed key by key into it (or set: `set`), then ONE tap on the button `button`: the press,
    // the keyboard closes (the focus leaves the field), a wait, a move of 1 px, the release
    function _touch(phase, x, y) {
        var s = tc.touchEvent(app.contentItem)
        if (phase === 'press') s.press(0, app.contentItem, x, y)
        else if (phase === 'move') s.move(0, app.contentItem, x, y)
        else s.release(0, app.contentItem, x, y)
        s.commit()
    }
    function _mid(item) { return item.mapToItem(app.contentItem, item.width / 2, item.height / 2) }
    function gesture(json) {
        var g = JSON.parse(json)
        var f = part(g.field)
        var input = f.field !== undefined ? f.field : f.textArea
        if (g.set !== undefined) f.text = g.set
        input.forceActiveFocus()
        tc.wait(50)
        app.kbOpen = true
        tc.wait(400)
        for (var i = 0; i < (g.typed || '').length; i++)
            tc.keyClick(g.typed[i])
        tc.wait(100)
        var b = part(g.button)
        var clicks = 0
        var count = function() { clicks++ }
        b.clicked.connect(count)
        var p = _mid(b)
        var r = { typed: input.text, kbOpenAtPress: app.kbOpen }
        _touch('press', p.x, p.y)
        r.held = _keyboardFreeZone.held === true
        tc.wait(300)
        r.movedBy = Math.round(_mid(b).y - p.y)
        r.kbOpenAtWait = app.kbOpen
        _touch('move', p.x, p.y + 1)
        _touch('release', p.x, p.y + 1)
        tc.wait(400)
        try { b.clicked.disconnect(count) } catch (e) { }
        r.clicks = clicks
        r.step = words() ? words().step : null
        return JSON.stringify(r)
    }
}
'''


def _qml():
    return (_QML.replace('%WIDTH%', str(WIDTH)).replace('%HEIGHT%', str(HEIGHT)).replace('%FREE%', str(FREE))
            .replace('%NAV%', str(NAV)).replace('%STATUS%', str(STATUS)))


_STDERR = ['']


def _run(steps, *, passphrase=PASSPHRASE, **scene):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    params = dict(scene, words=BIP39, passphrase=passphrase, steps=steps, qml=_qml())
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


A = 'keyauth://site.com/l?tag=login&k1=e2af6254a8df433264fa23f67eb8188635d15ce883e8fc020989d5f82ae6f11e'


class _Rows(unittest.TestCase):
    maxDiff = None

    def assertEqual(self, first, second, msg=None):
        super().assertEqual(first, second, msg or ('scene stderr: ' + _STDERR[0]))


class TestEnableThenLogIn(_Rows):

    @classmethod
    def setUpClass(cls):
        cls.r = _run([
            ['open', A], ['look'],                                                      # 0: not armed yet
            ['armed'], ['look'],                                                        # 1: armed
            ['js', 'tapLoginEnable'], ['wait', 400], ['look'],                          # 2: the words dialog
            ['js', 'setWords', WRONG], ['js', 'tapWords', 'wordsNext'], ['look'],       # 3: the passphrase step
            ['js', 'setPassphrase', PASSPHRASE], ['js', 'tapWords', 'wordsEnable'], ['look'],    # 4: no match
            ['js', 'tapWords', 'wordsBack'], ['js', 'setWords', BIP39], ['js', 'tapWords', 'wordsNext'],
            ['js', 'setPassphrase', PASSPHRASE], ['js', 'tapWords', 'wordsEnable'], ['wait', 400], ['look'],  # 5
            ['armed'], ['js', 'tapLogin'], ['wait', 300], ['look'],                     # 6: the password asked
            ['js', 'password', 'secret'], ['answered'], ['wait', 200], ['look'],        # 7: logged in
        ])

    def test_the_refusal_and_its_button(self):
        r0, r1 = self.r[0], self.r[1]
        self.assertEqual(({'message': NO_KEY, 'enable': ENABLE, 'enableEnabled': False, 'title': '', 'icon': 'info'},
                          'refused'), (r0['login'], r0['state']))
        self.assertEqual((ENABLE, True), (r1['login']['enable'], r1['login']['enableEnabled']))

    def test_the_words_dialog_is_secure_in_both_steps(self):
        self.assertEqual([('words', True, 'words'), ('passphrase', True, 'words'), ('passphrase', True, 'words')],
                         [(x['words']['step'], x['secure'], x['top']) for x in self.r[2:5]])
        self.assertEqual((None, False, 0), (self.r[5]['words'], self.r[5]['secure'], self.r[5]['wordsCount']))
        self.assertEqual([True, False], self.r[5]['secureHistory'])

    def test_no_match_saves_nothing(self):
        r = self.r[4]
        self.assertEqual((NOT_MATCHING, [[PASSPHRASE, NOT_MATCHING]], False, False, 'refused'),
                         (r['words']['outcome'], r['enables'], r['node'], r['stored'], r['state']))
        # plan D6, fix round 1 (B-N3): both fields kept for a fix
        self.assertEqual([WRONG, PASSPHRASE], r['words']['fields'])

    def test_the_passphrase_is_named_as_the_restore_named_it(self):
        # fix round 1 (B-N4): the label of the restore's field (WCEnterExt), where the person typed it
        self.assertEqual(('passphrase', 'Enter your custom word(s)'),
                         (self.r[3]['words']['step'], self.r[3]['words']['passphraseLabel']))

    def test_the_match_then_the_login(self):
        r5, r6, r7 = self.r[5], self.r[6], self.r[7]
        self.assertEqual(('ready', True, True, [], 'login', 2), (r5['state'], r5['node'], r5['stored'], r5['auth'],
                                                                r5['top'], len(r5['enables'])))
        self.assertEqual([PASSPHRASE, ''], r5['enables'][1])
        self.assertEqual(([['payment_auth', '']], 'password', []), (r6['auth'], r6['top'], r6['gets']))
        self.assertEqual(('done', [['site.com', True, second_key_bip39(BIP39, PASSPHRASE, 'site.com')]]),
                         (r7['state'], r7['gets']))


def _words_open_at_the_passphrase():
    return [['open', A], ['armed'], ['js', 'tapLoginEnable'], ['wait', 400], ['js', 'setWords', BIP39],
            ['js', 'tapWords', 'wordsNext'], ['js', 'setPassphrase', PASSPHRASE], ['js', 'captureWordsEnable']]


class TestAClosingWordsDialogTakesNoTap(_Rows):
    """E6: the words dialog closing (its X, Back, the wallet changed), then a tap on its «Enable login»: no enable, no
    node. The right words and passphrase were typed before the close; the close clears the fields, so the tap carries
    empty ones — the rows measure the guard by the absence of any enable"""

    def row(self, close):
        r = _run(_words_open_at_the_passphrase() + close + [['js', 'tapCaptured'], ['wait', 500], ['look']])
        self.assertEqual(([], False, False, 0), (r[0]['enables'], r[0]['node'], r[0]['stored'], r[0]['wordsCount']))
        return r[0]

    def test_cancel(self):
        self.assertEqual('refused', self.row([['js', 'cancelWords']])['state'])

    def test_back(self):
        self.assertEqual('refused', self.row([['js', 'back']])['state'])

    def test_the_wallet_changed(self):
        r = self.row([['walletLoaded']])
        self.assertEqual(('none', None), (r['top'], r['login']))


class TestAClosingLoginWindowOpensNoWords(_Rows):
    """R1: the login window closing (Cancel, Back, the wallet changed), then a tap on its «Enable login on sites…»: no
    words dialog"""

    def row(self, close):
        r = _run([['open', A], ['armed'], ['js', 'captureLoginEnable']] + close
                 + [['js', 'tapCaptured'], ['wait', 600], ['look']])
        self.assertEqual((0, 'none', [], False), (r[0]['wordsCount'], r[0]['top'], r[0]['enables'], r[0]['node']))

    def test_cancel(self):
        self.row([['js', 'cancelLogin']])

    def test_back(self):
        self.row([['js', 'back']])

    def test_the_wallet_changed(self):
        self.row([['walletLoaded']])


class TestOneTapWithTheKeyboard(_Rows):
    """acceptance 7: one tap with the keyboard open = the action, the button not moved"""

    @classmethod
    def setUpClass(cls):
        cls.r = _run([
            ['open', A], ['armed'], ['js', 'tapLoginEnable'], ['wait', 400],
            ['js', 'gesture', json.dumps({'field': 'wordsField', 'set': BIP39, 'button': 'wordsNext'})],
            ['js', 'gesture', json.dumps({'field': 'passphraseField', 'typed': PASSPHRASE, 'button': 'wordsEnable'})],
            ['wait', 300], ['look']])

    def test_next(self):
        g = self.r[0]['gesture']
        self.assertEqual((True, True, False, 0, 1, 'passphrase'),
                         (g['kbOpenAtPress'], g['held'], g['kbOpenAtWait'], g['movedBy'], g['clicks'], g['step']), g)

    def test_enable_login(self):
        g = self.r[1]['gesture']
        self.assertEqual((PASSPHRASE, True, True, False, 0, 1, None),
                         (g['typed'], g['kbOpenAtPress'], g['held'], g['kbOpenAtWait'], g['movedBy'], g['clicks'],
                          g['step']), g)
        r = self.r[2]
        self.assertEqual(([[PASSPHRASE, '']], True, 'ready'), (r['enables'], r['node'], r['state']))


class TestTheSeedKeyboard(_Rows):
    """fix round 1, B-F2: the words typed with the dialog's own seed keyboard, the field read-only as on the phone"""

    @classmethod
    def setUpClass(cls):
        steps = [['open', A], ['armed'], ['js', 'tapLoginEnable'], ['wait', 400],
                 ['js', 'keys', 'aban'], ['js', 'field'], ['js', 'chip', 'abandon'], ['js', 'field'],
                 ['js', 'backspace'], ['js', 'field'], ['js', 'keys', ' ']]
        for _ in range(10):
            steps += [['js', 'keys', 'aba'], ['js', 'chip', 'abandon']]
        steps += [['js', 'keys', 'about'], ['js', 'field'], ['js', 'tapWords', 'wordsNext'],
                  ['js', 'setPassphrase', PASSPHRASE], ['js', 'tapWords', 'wordsEnable'], ['wait', 400], ['look']]
        cls.r = _run(steps, android=True)

    def test_keys_a_chip_and_backspace(self):
        field = lambda text: {'field': {'text': text, 'readOnly': True}}
        self.assertEqual([{'keys': 'ok'}, field('aban'), {'chip': 'ok'}, field('abandon '), {'backspace': 'ok'},
                          field('abandon'), {'keys': 'ok'}] + [{'keys': 'ok'}, {'chip': 'ok'}] * 10
                         + [{'keys': 'ok'}, field(BIP39)], self.r[:-1])

    def test_the_typed_words_enable_the_login(self):
        r = self.r[-1]
        self.assertEqual(([[PASSPHRASE, '']], True, 'ready', 0), (r['enables'], r['node'], r['state'], r['wordsCount']))


def _label_sets():
    """English and every language of the fork's catalog (contrib/platurum/locale/po, read by the catalog's own parser
    as the INPUT labels of the scene, nothing asserted on them; an entry the fork leaves empty or fuzzy shows English in
    the scene): {'lang', 'login', 'words', 'passphrase'}, each the labels (objectName -> text) of one row of buttons"""
    import glob
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'platurum_i18n_tool', os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'i18n_tool.py'))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    keys = {'loginEnable': ('LnurlAuthDialog|', ENABLE), 'loginCancel': ('HelpDialog|', 'Close'),
            'wordsNext': ('Wizard|', 'Next'), 'wordsBack': ('Wizard|', 'Back'),
            'wordsEnable': ('LnurlAuthWordsDialog|', 'Enable login')}

    def one(lang, text):
        return {'lang': lang, 'login': {n: text(n) for n in ('loginEnable', 'loginCancel')},
                'words': {'wordsNext': text('wordsNext')},
                'passphrase': {n: text(n) for n in ('wordsBack', 'wordsEnable')}}
    sets = [one('en', lambda n: keys[n][1])]
    for po in sorted(glob.glob(os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po', '*.po'))):
        shown = {e.key: e.strs.get(0, '') for e in tool.parse_po(po)[1]
                 if not e.obsolete and 'fuzzy' not in e.flags}
        sets.append(one(os.path.basename(po)[:-3], lambda n: shown.get(keys[n]) or keys[n][1]))
    return sets


def _inside(inner, outer):
    return inner[0] >= outer[0] - 0.5 and inner[1] <= outer[1] + 0.5


class TestTheButtonsAtALargeText(_Rows):
    """fix round 1, B-F1: the new buttons never leave their row, the window and the screen; a label too long ends with
    «…» inside its button"""

    @staticmethod
    def scene(sets, font_scale):
        def rows(where, step):
            return ['js', 'measure', json.dumps({'where': where, 'sets': [{'lang': s['lang'], 'labels': s[step]}
                                                                           for s in sets]})]
        r = _run([['open', A], ['armed'], rows('login', 'login'), ['js', 'tapLoginEnable'], ['wait', 400],
                  rows('words', 'words'), ['js', 'setWords', BIP39], ['js', 'tapWords', 'wordsNext'], ['wait', 200],
                  rows('words', 'passphrase')], fontScale=font_scale)
        return [x for m in r for x in m['measure']]

    @classmethod
    def setUpClass(cls):
        cls.sets = _label_sets()
        cls.twice = cls.scene(cls.sets, 2.0)
        cls.once = cls.scene(cls.sets, 1.0)

    def assertInside(self, rows):
        self.assertEqual(5 * len(self.sets), len(rows))
        self.assertEqual([], [r for r in rows if not (r['visible'] and _inside(r['button'], r['row'])
                                                      and _inside(r['button'], r['card'])
                                                      and _inside(r['button'], r['screen'])
                                                      and _inside(r['label'], r['button']))])

    def test_at_twice_every_button_inside(self):
        self.assertEqual({28}, {r['pixelSize'] for r in self.twice})   # labelLarge 14 px x 2
        for name in ('loginEnable', 'wordsEnable'):
            widest = max((r for r in self.twice if r['name'] == name), key=lambda r: r['implicitWidth'])
            print(f"x2: the widest label of {name}: {widest['lang']} {widest['text']!r}, {widest['implicitWidth']} px "
                  f"asked, {widest['width']} px given")
        self.assertInside(self.twice)

    def test_at_once_inside_and_as_before(self):
        self.assertEqual({14}, {r['pixelSize'] for r in self.once})
        self.assertInside(self.once)
        # English at 100 %: each button as wide as its label asks, nothing shortened; the filled one at the end of its
        # row (the Flow of the login window is right to left), «Back» at the start of its row («Close»: where the Flow
        # puts it)
        end = {'loginEnable': 1, 'wordsNext': 1, 'wordsEnable': 1, 'wordsBack': 0}
        english = [(r['name'], abs(r['width'] - r['implicitWidth']) < 1, r['truncated'],
                    abs(r['button'][end[r['name']]] - r['row'][end[r['name']]]) < 1 if r['name'] in end else None)
                   for r in self.once if r['lang'] == 'en']
        self.assertEqual([('loginEnable', True, False, True), ('loginCancel', True, False, None),
                          ('wordsNext', True, False, True), ('wordsBack', True, False, True),
                          ('wordsEnable', True, False, True)], english)


class TestTheLabelsAtOnce(_Rows):
    """review 2, R-1: at 100 % (the phone's font scale 1.0) on a 360 dp screen, in English and in every language of the
    fork's catalog (the labels of TestTheButtonsAtALargeText), each language in a fresh words dialog whose labels are set
    at its creation: a label of «Back», «Next» or «Enable login» ends with «…» ONLY when its button asks more than its
    row leaves it — a label that fits is never cut"""

    @classmethod
    def setUpClass(cls):
        cls.sets = _label_sets()
        r = _run([['js', 'fresh', json.dumps({'words': BIP39, 'sets': [
            {'lang': s['lang'], 'labels': dict(s['words'], **s['passphrase'])} for s in cls.sets]})]], fontScale=1.0)
        cls.rows = r[0]['fresh']

    def test_a_label_is_cut_only_when_its_button_asks_more_than_its_row_leaves(self):
        # every language measured at both steps: «Next» at «words», «Back» and «Enable login» at «passphrase»
        self.assertEqual([(s['lang'], step, name) for s in self.sets
                          for step, name in (('words', 'wordsNext'), ('passphrase', 'wordsBack'),
                                             ('passphrase', 'wordsEnable'))],
                         [(r['lang'], r['step'], r['name']) for r in self.rows])
        self.assertEqual({14}, {r['pixelSize'] for r in self.rows})   # labelLarge 14 px at 100 %

        def shown(r):
            return {'lang': r['lang'], 'name': r['name'], 'text': r['text'], 'asks': round(r['implicitWidth'], 3),
                    'given': round(r['width'], 3), 'leaves': round(r['available'], 3)}
        for r in self.rows:
            if r['implicitWidth'] > r['available']:
                print(f"100 %: asks more than its row leaves, shortened={r['truncated']}: {shown(r)}")
        self.assertEqual([], [shown(r) for r in self.rows if r['truncated'] and r['implicitWidth'] <= r['available']])
