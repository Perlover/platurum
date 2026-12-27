"""Platurum, track biometric-answer (BR-670, plan v1 + edits E1-E6 of its check): every request for authentication ends in
exactly one answer, also while another one waits for the biometric prompt.

The scene (one subprocess per row, offscreen Qt): main.qml's own authentication code — the pending request, the handlers of
Biometrics, Daemon, the current wallet and Config, showOpenWalletDialog, handleAuthRequired and what it calls — cut out of
the shipped file by markers and run as it is (linter, in that part: main.qml is read as TEXT to cut it out; nothing is
asserted on that text), with the real PasswordDialog, MessageDialog and OpenWalletDialog. Behind it: the real QEBiometrics
over a stand-in Android (an activity that starts, fails to start or returns a result, a list of listeners, a «key store»
that is base64 and the number of the key that made it, replaced by every ENCRYPT), the real QEConfig, a real wallet with the password `secret` in a real QEWallet. The Daemon is a stand-in:
it loads a wallet when the password is `secret`, else it asks for the password again, as QEDaemon does.

The requests come from real auth_protect methods of small objects (`Asker`); an answer is a line in LOG, written by the
protected method (`proceed`) or by its reject (`cancel`), so the whole LOG compared is «one answer, its own». Not seen there:
a cancel after the answer — AuthMixin.authCancel does nothing when no call is pending (a second proceed raises: `raised`).
Track biometric-stale-key (BR-685, plan v1 + E1-E4): the stored password that cannot be opened any more
(TestTheStoredPasswordCannotBeOpened and the classes after it). Java is not run here: the stand-in ends a DECRYPT of data
of a replaced key as BiometricActivity.java is written to; that file is only read as text (TestTheJavaSide, linter).

A row is a piece of Python run inside the scene; what it puts into `out` comes back as JSON. Expected values: by hand.
"""
import json
import os
import re
import subprocess
import sys
import textwrap
import unittest

from ..test_lnurl_auth import K1, SEGWIT

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))

_SCRIPT = r'''
import base64, json, os, sys, tempfile, threading, time
from types import SimpleNamespace
sys.path.insert(0, os.getcwd())
from PyQt6 import sip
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
from electrum.gui.qml import qebiometrics
from electrum.gui.qml.auth import AuthMixin, auth_protect
from electrum.gui.qml.qebiometrics import QEBiometrics
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qewallet import QEWallet
from electrum.wallet import restore_wallet_from_text

RAISED = []    # exceptions that reached the hook (a slot called from QML that raised)
sys.excepthook = lambda t, e, tb: RAISED.append(t.__name__)
loop, stopping, loop_thread = util.create_and_start_event_loop()

# --- the stand-in Android ---
STARTS = []        # [action, the prompt's message] of every activity that started
LISTENERS = []     # android.activity's on_activity_result listeners
REPORTS = []       # what went to the crash reporter
FAIL = {'at': None}  # where the next start fails: None, 'bind' or 'start'

class Intent:
    def __init__(self, *args): self.extras = {}
    def putExtra(self, key, value): self.extras[key] = value
    def getStringExtra(self, key): return self.extras.get(key)

class NoIntent:
    """Android's null as pyjnius hands it to a listener: not None, and a call on it ends the process (measured, BR-778)"""
    def __getattr__(self, name):
        sys.stderr.write(f'a call on the null intent: {name}\n')
        sys.stderr.flush()
        os._exit(134)
NO_INTENT = NoIntent()

KEY = {'number': 0}   # the key in the key store: starting an ENCRYPT replaces it, before the person confirms
class PythonActivity:
    intent = None
    def startActivityForResult(self, intent, code):
        if FAIL['at'] == 'start':
            raise RuntimeError('no such activity')
        STARTS.append([intent.extras['action'], intent.extras['auth_message']])
        if intent.extras['action'] == 'ENCRYPT':
            KEY['number'] += 1
        self.intent = intent
python_activity = PythonActivity()

def _bind(on_activity_result):
    if FAIL['at'] == 'bind':
        raise RuntimeError('cannot listen')
    LISTENERS.append(on_activity_result)
def _unbind(on_activity_result):
    LISTENERS[:] = [x for x in LISTENERS if x != on_activity_result]

qebiometrics.platform = SimpleNamespace(is_android=lambda: True)
qebiometrics.jBiometricHelper = SimpleNamespace(isAvailable=lambda context: True)
qebiometrics.jBiometricActivity = object()
qebiometrics.jPythonActivity = python_activity
qebiometrics.jIntent = Intent
qebiometrics.jString = str
qebiometrics.activity = SimpleNamespace(bind=_bind, unbind=_unbind)
qebiometrics.send_exception_to_crash_reporter = lambda e: REPORTS.append(type(e).__name__)

# Activity.RESULT_*, BiometricActivity.RESULT_*
OK, CANCELED, SETUP_FAILED, POPUP_CANCELLED, DECRYPT_FAILED = -1, 0, 101, 102, 103
def finger(code, **data):
    """the activity on the screen ends with `code`: its result goes to every listener, as p4a delivers it.
    OK: the finger is accepted; data of a replaced key does not open then. data=...: another decrypted text"""
    asked, answer = python_activity.intent.extras, Intent()
    if code == OK and asked['action'] == 'ENCRYPT':
        answer.putExtra('iv', 'aXY=')
        answer.putExtra('data', base64.b64encode(f"{KEY['number']}:{asked['data']}".encode()).decode())
    elif code == OK:
        number, wrap_key = base64.b64decode(asked['data']).decode().split(':')
        if int(number) != KEY['number']:
            code = DECRYPT_FAILED
        else:
            answer.putExtra('data', data.get('data', wrap_key))
    for listener in list(LISTENERS):
        listener(24553, code, answer if code == OK else NO_INTENT)   # setResult(code) without data: no intent

# --- the app ---
config = SimpleConfig({'electrum_path': tempfile.mkdtemp(prefix='electrum-unittest-biometric-requests-')})
config.GUI_QML_PAYMENT_AUTHENTICATION = True
config.FEE_POLICY = 'feerate:2000'
QEConfig.instance = None
q = QEConfig(config)
w = restore_wallet_from_text(P['words'], path=None, config=config, password='secret', gap_limit=2,
                             gap_limit_for_change=1)['wallet']
w.unlock('secret')
qw = QEWallet.getOrCreateInstanceFor(w)
bio = QEBiometrics(config=config)

def stored():
    return [config.WALLET_ANDROID_USE_BIOMETRIC_AUTHENTICATION, config.WALLET_ANDROID_BIOMETRIC_AUTH_ENCRYPTED_WRAP_KEY,
            config.WALLET_ANDROID_BIOMETRIC_AUTH_WRAPPED_WALLET_PASSWORD]
def wipe():   # as QEDaemon does when a wallet with another password is loaded (qedaemon.py, load_wallet_task)
    config.WALLET_ANDROID_USE_BIOMETRIC_AUTHENTICATION = False
    config.WALLET_ANDROID_BIOMETRIC_AUTH_WRAPPED_WALLET_PASSWORD = ''
    config.WALLET_ANDROID_BIOMETRIC_AUTH_ENCRYPTED_WRAP_KEY = ''
def full_disk(): raise OSError(28, 'No space left on device')
class CrashWindow(QObject):
    """the way of a report: a signal, so it is shown from the event loop when the report comes from another thread"""
    report = pyqtSignal()
    def __init__(self):
        super().__init__()
        self.over = []   # the dialogs made before each crash window
        self.report.connect(self.show)
    @pyqtSlot()
    def show(self): self.over.append(made())
def watch_crash_windows():
    window = CrashWindow()
    def send(e):
        REPORTS.append(type(e).__name__)
        window.report.emit()
    qebiometrics.send_exception_to_crash_reporter = send
    return window
def change_password_and_die(start=True):
    """biometrics hold an old password; the app dies while enable() waits for the prompt of the new one («secret»), or
    that prompt does not start. `bio` is the app after its restart: the same config, no prompt, no listener"""
    bio.enable('the old one'); finger(OK); pump(50)
    dead = QEBiometrics(config=config)
    FAIL['at'] = None if start else 'start'
    try:
        dead.enable('secret')
    except RuntimeError:
        pass
    FAIL['at'] = None
    LISTENERS.clear(); STARTS.clear()
    return dead

LOADS = []   # [path, password] of every Daemon.loadWallet
class Wallets(QObject):
    @pyqtSlot(result=int)
    def rowCount(self): return 1
class Daemon(QObject):
    walletLoaded = pyqtSignal([str, str], arguments=['name', 'path'])
    walletRequiresPassword = pyqtSignal([str, str], arguments=['name', 'path'])
    walletOpenError = pyqtSignal([str], arguments=['error'])
    authRequired = pyqtSignal([str, str], arguments=['method', 'authMessage'])
    loadingChanged = pyqtSignal()
    current = qw
    wallets = Wallets()
    @pyqtProperty(QObject, notify=walletLoaded)
    def currentWallet(self): return self.current
    @pyqtProperty(QObject, constant=True)
    def availableWallets(self): return self.wallets
    @pyqtProperty(bool, notify=loadingChanged)
    def loading(self): return False
    @pyqtProperty(bool, constant=True)
    def singlePasswordEnabled(self): return True
    @pyqtSlot(str, str)
    def loadWallet(self, path, password):
        LOADS.append([path, password])
        (self.walletLoaded if password == 'secret' else self.walletRequiresPassword).emit(path[1:], path)
daemon = Daemon()

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

def pump(ms=500):   # longer than a dialog's enter or exit animation
    t0 = time.monotonic()
    while time.monotonic() - t0 < ms / 1000:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.003)

def until(condition, seconds=20):   # a wait for a state, for what the scene does by its own timer (BR-778)
    t0 = time.monotonic()
    while not condition():
        if time.monotonic() - t0 > seconds:
            raise AssertionError('the awaited state did not come')
        pump(20)

main = open(os.path.join(M3, 'main.qml'), encoding='utf-8').read()
def cut(first, after):
    start = main.index(first)
    return main[start:main.index(after, start)]
SHIPPED = (cut('    property var _pendingBiometricAuth: null', '    // Platurum (BR-26)')
           + cut('    Connections {\n        target: Daemon\n        function onWalletRequiresPassword(',
                 '    Connections {\n        target: AppController')
           + cut('    Connections {\n        target: Daemon.currentWallet\n        function onAuthRequired(',
                 '    function startSwap()'))

qmlRegisterType(Wallets, 'org.electrum', 1, 0, 'SceneWallets')   # the dialogs import the app's module: it must exist
engine = QQmlEngine()
ctx = engine.rootContext()
controller = AppController()
for name, obj in (('Config', q), ('AppController', controller), ('Daemon', daemon), ('Biometrics', bio)):
    ctx.setContextProperty(name, obj)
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
    property var created: []   // every dialog made, from its creation (activeDialogs: only once it is fully open)
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    property Component passwordDialog: Component {
        PasswordDialog { Component.onCompleted: app.created.push('password'); onClosed: destroy() }
    }
    property Component messageDialog: Component {
        MessageDialog { Component.onCompleted: app.created.push('message'); onClosed: destroy() }
    }
    property Component openWalletDialog: Component {
        OpenWalletDialog { Component.onCompleted: app.created.push('wallet ' + path); onClosed: destroy() }
    }
    function showStartupWarnings() {}
""" + SHIPPED + r"""
    function ask(obj, method, message) { handleAuthRequired(obj, method, message); return true }
    function waiting() { return !!app._pendingBiometricAuth }
    function dialogsMade() { return JSON.stringify(created) }
    function top() { return activeDialogs[activeDialogs.length - 1] }
    // the dialogs on the screen, the top one last: its kind and its error text
    function dialogs() {
        return JSON.stringify(activeDialogs.map(function(d) {
            if (d.passwordEntered !== undefined) return ['password', d.title, d.errorMessage]
            if (d.isStartup !== undefined) return ['wallet', d.path, d.passwordField.errorText]
            return ['message', d.title, '']
        }))
    }
    // the text a dialog on the screen tells, the top one last
    function texts() {
        return JSON.stringify(activeDialogs.map(function(d) {
            return d.passwordEntered !== undefined ? d.infotext : d.isStartup !== undefined ? '' : d.text
        }))
    }
    function typePassword(text) {
        var d = top()
        if (d.passwordEntered !== undefined) {
            d.passwordEntered(text)
        } else {
            d.passwordField.text = text
            d.unlock()
        }
        return true
    }
    function press(yes) { if (yes) top().doAccept(); else top().doReject(); return true }
    function setPaymentAuthentication(on) { Config.paymentAuthentication = on; return true }
}
""")
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(M3, 'scene.qml')))
win = c.create()
if win is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)

def call(name, *args):
    r = QMetaObject.invokeMethod(win, name, Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'),
                                 *[Q_ARG('QVariant', a) for a in args])
    return r.toVariant() if hasattr(r, 'toVariant') else r
def dialogs(): return json.loads(call('dialogs'))
def made(): return json.loads(call('dialogsMade'))
def texts(): return json.loads(call('texts'))

LOG = []
class Asker(AuthMixin, QObject):
    """an object with protected methods, wired as a page wires its own"""
    def __init__(self, name):
        super().__init__()
        self.name = name
        QQmlEngine.setObjectOwnership(self, QQmlEngine.ObjectOwnership.CppOwnership)
        self.authRequired.connect(lambda method, message: call('ask', self, method, message))
    def rejected(self): LOG.append(self.name + ' cancel')
    @auth_protect(method='wallet', message='Sure?', reject='rejected')
    def ask(self): LOG.append(self.name + ' proceed')
    @auth_protect(method='wallet_password_only', reject='rejected')
    def ask_password_only(self): LOG.append(self.name + ' proceed')
    @auth_protect(method='payment_auth', message='Pay?', reject='rejected')
    def pay(self): LOG.append(self.name + ' proceed')
a, b = Asker('a'), Asker('b')

# biometrics switched on as Settings does it: enable(), the ENCRYPT prompt, its result
bio.enable('secret')
finger(OK)
pump(50)
if not (bio.isEnabled and STARTS == [['ENCRYPT', 'Confirm your identity']] and not LISTENERS):
    print('JSON ' + json.dumps({'error': f'biometrics not enabled: {STARTS} {LISTENERS} {REPORTS}'}))
    sys.stdout.flush()
    os._exit(0)
STARTS.clear()
out = {}
try:
    exec(compile(P['row'], 'row', 'exec'))
    out['raised'] = RAISED
except BaseException:   # the asyncio thread would keep the process alive
    import traceback
    out = {'error': traceback.format_exc()}
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

DECRYPT = ['DECRYPT', 'Sure?']               # the prompt of Asker.ask
LOAD = ['DECRYPT', 'Confirm your identity']  # the prompt of a wallet load
PASSWORD = ['password', 'Sure?', '']         # its password dialog
SWITCHED_OFF = 'Biometric authentication disabled. You can enable it again in the settings.'
TOLD = ['message', 'Biometric Authentication', '']   # the message of a wallet load that tells it
GONE = [False, '', '']                       # stored(): biometrics off, the key and the password deleted


def _run(row):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    params = {'words': SEGWIT, 'k1': K1, 'row': textwrap.dedent(row)}
    proc = subprocess.run([sys.executable, '-c', _SCRIPT, json.dumps(params)],
                          capture_output=True, text=True, env=env, cwd=ROOT, timeout=300)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if proc.returncode != 0 or not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-3000:]} {proc.stderr[-6000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    return out


class _Rows(unittest.TestCase):
    maxDiff = None

    def check(self, row, **expected):
        """the row's whole `out` against the expectation; no slot raised, unless the row expects it"""
        expected.setdefault('raised', [])
        self.assertEqual(expected, _run(row))


class TestASecondRequestWhileOneWaits(_Rows):
    """C1 (D1): refused at once, inside its own call; the first request keeps its prompt and its own answer"""

    def test_the_first_succeeds(self):
        self.check('''
            a.ask(); b.ask()
            out['at once'] = list(LOG)
            finger(OK); pump()
            out['after'], out['starts'], out['dialogs'] = LOG, STARTS, made()
            ''', **{'at once': ['b cancel'], 'after': ['b cancel', 'a proceed'], 'starts': [DECRYPT], 'dialogs': []})

    def test_the_first_is_cancelled(self):
        self.check('''
            a.ask(); b.ask()
            finger(POPUP_CANCELLED); pump()
            out['log'] = list(LOG)
            b.ask(); finger(OK); pump()   # the refused one asks again: its own prompt, its own answer
            out['again'], out['starts'], out['dialogs'] = LOG[2:], STARTS, made()
            ''', log=['b cancel', 'a cancel'], again=['b proceed'], starts=[DECRYPT, DECRYPT], dialogs=[])

    def test_a_request_for_the_password_only_is_not_refused(self):
        # E3: startChangePassword, disableProtected
        self.check('''
            a.ask(); b.ask_password_only(); pump()
            out['log'], out['dialogs'] = list(LOG), dialogs()
            finger(OK); pump()
            out['first'] = list(LOG)
            call('typePassword', 'secret'); pump()
            out['second'], out['starts'] = LOG, STARTS
            ''', log=[], dialogs=[['password', 'Enter Password', '']], first=['a proceed'],
                   second=['a proceed', 'b proceed'], starts=[DECRYPT])

    def test_a_yes_no_confirmation_is_not_refused(self):
        # E3: a payment with «Request authentication for payments» off
        self.check('''
            config.GUI_QML_PAYMENT_AUTHENTICATION = False
            a.ask(); b.pay(); pump()
            out['log'], out['dialogs'] = list(LOG), dialogs()
            call('press', True); pump()
            out['second'] = list(LOG)
            finger(POPUP_CANCELLED); pump()
            out['first'], out['starts'] = LOG, STARTS
            ''', log=[], dialogs=[['message', 'Pay?', '']], second=['b proceed'], first=['b proceed', 'a cancel'],
                   starts=[DECRYPT])


class TestTheObjectIsGone(_Rows):
    """C2 (D5): the page was left while its request waited; nobody waits for that answer, the next request works"""

    ROW = '''
        a.ask()
        sip.delete(a)
        out['deleted'] = sip.isdeleted(a)
        finger(%s); pump()
        out['log'], out['waiting'] = list(LOG), call('waiting')
        b.ask(); finger(OK); pump()
        out['next'], out['starts'] = LOG, STARTS
        '''
    EXPECTED = dict(deleted=True, log=[], waiting=False, next=['b proceed'], starts=[DECRYPT, DECRYPT])

    def test_success(self):
        self.check(self.ROW % 'OK', **self.EXPECTED)

    def test_error(self):
        self.check(self.ROW % 'POPUP_CANCELLED', **self.EXPECTED)


class TestThePromptDoesNotStart(_Rows):
    """C3, C4 (D3, D4, E4, E6): the password dialog instead, at once; the next request gets a prompt again"""

    # `at once`: what is there when the request returns, before any event: the dialog, no crash report (E4)
    ROW = '''
        %s
        a.ask()
        out['at once'] = [made(), list(REPORTS), len(LISTENERS), call('waiting')]
        pump()
        out['reports'], out['dialogs'], out['log'] = list(REPORTS), dialogs(), list(LOG)
        out['texts'] = texts()   # biometrics stay on: the dialog must not say that they are off
        call('typePassword', 'secret'); pump()
        out['answer'] = list(LOG)
        %s
        b.ask()
        out['next'] = [list(STARTS), len(LISTENERS)]
        finger(OK); pump()
        out['end'], out['enabled'] = LOG, bio.isEnabled
        '''

    def row(self, break_it, mend_it, report):
        self.check(self.ROW % (break_it, mend_it),
                   **{'at once': [['password'], [], 0, False], 'reports': [report], 'dialogs': [PASSWORD], 'log': [],
                      'texts': [''], 'answer': ['a proceed'], 'next': [[DECRYPT], 1], 'end': ['a proceed', 'b proceed'],
                      'enabled': True})

    KEY = 'config.WALLET_ANDROID_BIOMETRIC_AUTH_ENCRYPTED_WRAP_KEY'

    def test_no_stored_key(self):
        self.row(f"key = {self.KEY}; {self.KEY} = ''", f'{self.KEY} = key', 'AssertionError')

    def test_a_malformed_stored_key(self):
        self.row(f"key = {self.KEY}; {self.KEY} = 'nocolon'", f'{self.KEY} = key', 'AssertionError')

    def test_the_listener_is_not_bound(self):
        self.row("FAIL['at'] = 'bind'", "FAIL['at'] = None", 'RuntimeError')

    def test_the_activity_does_not_start(self):
        self.row("FAIL['at'] = 'start'", "FAIL['at'] = None", 'RuntimeError')

    def test_the_password_dialog_is_cancelled(self):
        self.check('''
            FAIL['at'] = 'start'
            a.ask(); pump()
            call('press', False); pump()
            out['log'] = LOG
            ''', log=['a cancel'])

    def test_enabling_did_not_start(self):
        # E6: the undo is of every start, not only of unlock's. BR-685: the key opens then, but not the new password
        self.check('''
            FAIL['at'] = 'start'
            try:
                bio.enable('secret')
            except RuntimeError as e:
                out['enable'] = str(e)
            FAIL['at'] = None
            out['listeners'] = len(LISTENERS)
            a.ask()
            out['next'] = [list(STARTS), len(LISTENERS), made()]
            finger(OK); pump()
            out['finger'] = [dialogs(), texts(), list(LOG), stored()]
            call('typePassword', 'secret'); pump()
            out['end'] = LOG
            ''', enable='no such activity', listeners=0, next=[[DECRYPT], 1, []],
                   finger=[[PASSWORD], [SWITCHED_OFF], [], GONE], end=['a proceed'])

    def test_the_prompt_of_enabling_is_on_the_screen(self):
        # C4: a password change enables biometrics again; its prompt keeps its own result
        self.check('''
            config.WALLET_ANDROID_BIOMETRIC_AUTH_ENCRYPTED_WRAP_KEY = 'old:old'
            bio.enable('secret')
            a.ask(); pump()
            out['dialogs'], out['reports'], out['listeners'] = dialogs(), REPORTS, len(LISTENERS)
            finger(OK); pump()
            out['key'] = config.WALLET_ANDROID_BIOMETRIC_AUTH_ENCRYPTED_WRAP_KEY.split(':')[0]
            out['enabled'], out['log'] = bio.isEnabled, list(LOG)
            call('typePassword', 'secret'); pump()
            b.ask(); finger(OK); pump()
            out['end'] = LOG
            ''', dialogs=[PASSWORD], reports=[], listeners=1, key='aXY=', enabled=True, log=[],
                   end=['a proceed', 'b proceed'])


class TestOneRequest(_Rows):
    """C5 (acceptance 3): the answers of a single request, as before the track; and E1"""

    def test_success(self):
        self.check('''
            a.ask()
            out['waits'] = list(LOG)
            finger(OK); pump()
            out['log'], out['dialogs'], out['waiting'] = LOG, made(), call('waiting')
            ''', waits=[], log=['a proceed'], dialogs=[], waiting=False)

    def test_cancelled_and_failed_prompts(self):
        self.check('''
            a.ask(); finger(POPUP_CANCELLED); pump()
            b.ask(); finger(CANCELED); pump()
            out['log'], out['dialogs'], out['enabled'] = LOG, made(), bio.isEnabled
            ''', log=['a cancel', 'b cancel'], dialogs=[], enabled=True)

    INVALIDATED = '''
        window = watch_crash_windows()
        if %r: config.save_user_config = full_disk
        a.ask(); finger(SETUP_FAILED); pump()
        out['at once'] = [dialogs(), texts(), list(LOG), bio.isEnabled]
        out['reports'] = [REPORTS, window.over]
        call('typePassword', 'secret'); pump()
        out['answer'] = list(LOG)
        b.ask(); pump()
        out['next'], out['starts'] = [dialogs(), texts()], STARTS
        call('typePassword', 'secret'); pump()
        out['end'] = LOG
        '''
    ASKED = {'at once': [[PASSWORD], [SWITCHED_OFF], [], False], 'answer': ['a proceed'], 'next': [[PASSWORD], ['']],
             'starts': [DECRYPT], 'end': ['a proceed', 'b proceed']}

    def test_an_invalidated_key(self):
        self.check(self.INVALIDATED % False, reports=[[], []], **self.ASKED)

    def test_an_invalidated_key_and_a_config_that_cannot_be_written(self):
        # E1: the answer does not depend on the write; BR-685 (D6): the crash window comes over the password dialog
        self.check(self.INVALIDATED % True, reports=[['OSError'], [['password']]], **self.ASKED)

    def test_the_stored_password_is_wrong(self):
        self.check('''
            bio.enable('another'); finger(OK); pump(50); STARTS.clear()
            a.ask(); finger(OK); pump()
            out['log'], out['dialogs'], out['enabled'] = list(LOG), dialogs(), bio.isEnabled
            out['texts'] = texts()
            call('typePassword', 'wrong'); pump()
            out['wrong'] = [list(LOG), dialogs()]
            call('typePassword', 'secret'); pump()
            out['end'] = LOG
            ''', log=[], dialogs=[PASSWORD], enabled=False, texts=[SWITCHED_OFF],
                   wrong=[[], [['password', 'Sure?', 'Invalid Password']]],
                   end=['a proceed'])

    def test_switching_biometrics_off(self):
        # the request of Biometrics itself (disableProtected, through its own handler): the password, never the prompt
        self.check('''
            bio.disableProtected(); pump()
            out['asks'] = [dialogs(), texts(), bio.isEnabled]
            call('typePassword', 'secret'); pump()
            out['end'] = [dialogs(), bio.isEnabled, STARTS]
            ''', asks=[[['password', 'Enter Password', '']], [''], True], end=[[], False, []])

    def test_the_result_comes_from_another_thread(self):
        # C9: Android's UI thread
        self.check('''
            a.ask(); b.ask()
            t = threading.Thread(target=finger, args=(OK,)); t.start(); t.join()
            out['queued'] = list(LOG)
            pump()
            out['log'], out['listeners'] = LOG, len(LISTENERS)
            ''', queued=['b cancel'], log=['b cancel', 'a proceed'], listeners=0)

    def test_no_wallet_is_open(self):
        # C7 (D6): refused, when it asks and when its prompt ends
        self.check('''
            daemon.current = None
            a.ask()
            out['asks'] = [list(LOG), list(STARTS)]
            daemon.current = qw
            b.ask()
            daemon.current = None
            finger(OK); pump()
            out['ends'] = [LOG, STARTS, made()]
            ''', asks=[['a cancel'], []], ends=[['a cancel', 'b cancel'], [DECRYPT], []])


class TestTheStoredPasswordCannotBeOpened(_Rows):
    """BR-685, acceptance 1: this request gets the password dialog at once, the stored data is deleted, the next request
    asks for the password; one answer each"""

    ROW = '''
        %s
        a.ask()
        %s
        pump()
        out['at once'] = [dialogs(), texts(), list(LOG), stored(), call('waiting')]
        call('typePassword', 'wrong'); pump()
        out['wrong'] = [dialogs(), list(LOG)]
        call('typePassword', 'secret'); pump()
        out['answer'] = list(LOG)
        b.ask(); pump()
        out['next'] = [dialogs(), texts(), STARTS]
        call('typePassword', 'secret'); pump()
        out['end'], out['reports'] = LOG, REPORTS
        '''
    EXPECTED = {'at once': [[PASSWORD], [SWITCHED_OFF], [], GONE, False],
                'wrong': [[['password', 'Sure?', 'Invalid Password']], []], 'answer': ['a proceed'],
                'next': [[PASSWORD], [''], [DECRYPT]], 'end': ['a proceed', 'b proceed'], 'reports': []}
    WRAPPED = 'config.WALLET_ANDROID_BIOMETRIC_AUTH_WRAPPED_WALLET_PASSWORD'

    def row(self, before, result):
        self.check(self.ROW % (before, result), **self.EXPECTED)

    # K1
    def test_the_key_is_invalidated(self):
        self.row('', 'finger(SETUP_FAILED)')

    def test_the_key_does_not_fit_the_data(self):
        self.row('', 'finger(DECRYPT_FAILED)')

    def test_the_password_does_not_decrypt(self):
        self.row('', "finger(OK, data='00' * 32)")

    # K3: the other shapes of «does not decrypt»
    def test_the_decrypted_key_is_garbage(self):
        self.row('', "finger(OK, data='\\ufffd\\x07z')")

    def test_the_result_has_no_data(self):
        self.row('', 'finger(OK, data=None)')

    def test_the_decrypted_password_is_not_text(self):
        self.row(f'''
        from electrum.crypto import aes_encrypt_with_iv
        blob = aes_encrypt_with_iv(key=b'k' * 32, iv=b'i' * 16, data=b'\\xff\\xfe')
        {self.WRAPPED} = (b'i' * 16).hex() + ':' + blob.hex()''', "finger(OK, data=(b'k' * 32).hex())")

    def test_a_malformed_stored_password(self):
        self.row(f"{self.WRAPPED} = 'nocolon'", 'finger(OK)')

    def test_no_stored_password(self):
        self.row(f"{self.WRAPPED} = ''", 'finger(OK)')

    def test_a_wallet_with_another_password_was_loaded_meanwhile(self):
        # E1: the password of the wallet that is open now must not confirm the request of the other one
        self.check('''
            other = QEWallet.getOrCreateInstanceFor(restore_wallet_from_text(
                P['words'], path=None, config=config, password='another', gap_limit=2, gap_limit_for_change=1)['wallet'])
            a.ask()
            wipe()
            daemon.current = other
            finger(OK); pump()
            out['log'], out['made'], out['waiting'] = LOG, made(), call('waiting')
            ''', log=['a cancel'], made=[], waiting=False)

    def test_another_wallet_is_opened_under_the_password_dialog(self):
        # the same when the wallet changes after the dialog has opened, for either password; and with no wallet at all
        self.check('''
            other = QEWallet.getOrCreateInstanceFor(restore_wallet_from_text(
                P['words'], path=None, config=config, password='another', gap_limit=2, gap_limit_for_change=1)['wallet'])
            out['log'] = []
            for now, password in ((other, 'another'), (other, 'secret'), (None, 'secret')):
                daemon.current = qw
                a.ask()
                if bio.isEnabled:
                    finger(DECRYPT_FAILED)
                pump()
                daemon.current = now
                daemon.walletLoaded.emit('', '')
                call('typePassword', password); pump()
                out['log'].append([list(LOG), dialogs()]); LOG.clear()
            ''', log=[[['a cancel'], []]] * 3)

    # K7
    def test_no_wallet_is_open(self):
        self.check('''
            a.ask()
            daemon.current = None
            finger(DECRYPT_FAILED); pump()
            out['log'], out['made'] = LOG, made()
            ''', log=['a cancel'], made=[])

    def test_the_object_is_gone(self):
        self.check('''
            a.ask()
            sip.delete(a)
            finger(DECRYPT_FAILED); pump()
            out['gone'] = [sip.isdeleted(a), made(), call('waiting'), stored()]
            b.ask(); pump()
            call('typePassword', 'secret'); pump()
            out['next'], out['made'], out['starts'] = LOG, made(), STARTS
            ''', gone=[True, [], False, GONE], next=['b proceed'], made=['password'], starts=[DECRYPT])

    # K6, K8
    def test_the_result_comes_from_another_thread_and_the_config_cannot_be_written(self):
        # Android's UI thread has no event loop of Qt: the report has to come from there all the same, and after the answer
        self.check('''
            window = watch_crash_windows()
            config.save_user_config = full_disk
            a.ask()
            t = threading.Thread(target=finger, args=(DECRYPT_FAILED,)); t.start(); t.join()
            out['queued'] = made()
            pump()
            out['dialogs'], out['texts'], out['reports'] = dialogs(), texts(), [REPORTS, window.over]
            call('typePassword', 'secret'); pump()
            out['log'], out['listeners'] = LOG, len(LISTENERS)
            ''', queued=[], dialogs=[PASSWORD], texts=[SWITCHED_OFF], reports=[['OSError'], [['password']]],
                   log=['a proceed'], listeners=0)


class TestTheStoredPasswordStays(_Rows):
    """BR-685, acceptance 3 (K4): a cancel, a lockout, an unavailable sensor: the request is cancelled, nothing is deleted"""

    ROW = '''
        before = stored()
        a.ask(); finger(%s); pump()
        out['log'], out['made'], out['kept'] = list(LOG), made(), stored() == before and all(before)
        b.ask(); finger(OK); pump()
        out['next'], out['starts'], out['reports'] = LOG, STARTS, REPORTS
        '''
    EXPECTED = dict(log=['a cancel'], made=[], kept=True, next=['a cancel', 'b proceed'], starts=[DECRYPT, DECRYPT],
                    reports=[])

    def test_the_person_cancels(self):
        self.check(self.ROW % 'POPUP_CANCELLED', **self.EXPECTED)

    def test_the_sensor_is_locked_or_unavailable(self):
        self.check(self.ROW % 'CANCELED', **self.EXPECTED)

    def test_an_unknown_code(self):
        self.check(self.ROW % '7', **self.EXPECTED)

    def test_the_listener_cannot_be_removed(self):
        # N2: an error that says nothing about the stored data: reported and cancelled, as before the track
        self.check('''
            before = stored()
            def broken(): raise RuntimeError('cannot unbind')
            bio.unbind = broken
            a.ask(); finger(OK); pump()
            out['log'], out['made'], out['kept'], out['reports'] = LOG, made(), stored() == before, REPORTS
            ''', log=['a cancel'], made=[], kept=True, reports=['RuntimeError'])

    def test_a_cancel_after_biometrics_were_switched_off_meanwhile(self):
        # E2: a cancel stays a cancel; the answer goes by the result, not by isEnabled
        self.check('''
            a.ask()
            wipe()
            finger(POPUP_CANCELLED); pump()
            out['log'], out['made'], out['enabled'] = LOG, made(), bio.isEnabled
            ''', log=['a cancel'], made=[], enabled=False)


class TestAnInterruptedPasswordChange(_Rows):
    """BR-685, acceptance 2 (K5): the app was killed under the prompt of enable(), or that prompt did not start"""

    REQUEST = '''
        dead = change_password_and_die(start=%r)
        a.ask(); finger(OK); pump()
        out['at once'] = [dialogs(), texts(), list(LOG), stored()]
        call('typePassword', 'secret'); pump()
        b.ask(); pump()
        out['next'], out['starts'], out['log'] = dialogs(), STARTS, LOG
        '''
    REQUEST_EXPECTED = {'at once': [[PASSWORD], [SWITCHED_OFF], [], GONE], 'next': [PASSWORD], 'starts': [DECRYPT],
                        'log': ['a proceed']}
    A_LOAD = '''
        dead = change_password_and_die(start=%r)
        daemon.walletRequiresPassword.emit('A', '/A'); finger(OK); pump()
        out['at once'] = [dialogs(), stored()]
        call('press', True); pump()
        call('typePassword', 'secret'); pump()
        out['loads'], out['starts'], out['dialogs'] = LOADS, STARTS, dialogs()
        '''
    A_LOAD_EXPECTED = {'at once': [[['wallet', '/A', ''], TOLD], GONE], 'loads': [['/A', 'secret']], 'starts': [LOAD],
                     'dialogs': []}

    def test_killed_and_a_request(self):
        self.check(self.REQUEST % True, **self.REQUEST_EXPECTED)

    def test_killed_and_a_load(self):
        self.check(self.A_LOAD % True, **self.A_LOAD_EXPECTED)

    def test_not_started_and_a_request(self):
        self.check(self.REQUEST % False, **self.REQUEST_EXPECTED)

    def test_not_started_and_a_load(self):
        self.check(self.A_LOAD % False, **self.A_LOAD_EXPECTED)

    def test_the_change_itself_fails_after_the_finger(self):
        # K9: as before the track, with the new code: off, and told by enablingFailed once
        self.check('''
            errors = []
            bio.enablingFailed.connect(errors.append)
            bio.enable('secret'); finger(DECRYPT_FAILED); pump()
            out['errors'], out['stored'] = errors, stored()
            ''', errors=['resultCode=103'], stored=GONE)


class TestTheJavaSide(unittest.TestCase):
    """linter (K10, E4): BiometricActivity.java and qebiometrics.py are read as TEXT, nothing is run"""

    def test_the_codes_and_the_place_of_the_new_one(self):
        def read(*path):
            with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', *path), encoding='utf-8') as f:
                return f.read()
        java = read('java_classes', 'org', 'electrum', 'biometry', 'BiometricActivity.java')
        self.assertEqual({'SETUP_FAILED': '101', 'POPUP_CANCELLED': '102', 'DECRYPT_FAILED': '103'},
                         dict(re.findall(r'int RESULT_(\w+) = (\d+);', java)))
        self.assertEqual({'SETUP_FAILED': '101', 'POPUP_CANCELLED': '102', 'DECRYPT_FAILED': '103'},
                         dict(re.findall(r'^    RESULT_CODE_(\w+) = (\d+)', read('qebiometrics.py'), re.M)))
        def method(first, after):
            start = java.index(first)
            return java[start:java.index(after, start)]
        self.assertEqual(1, java.count('setResult(RESULT_DECRYPT_FAILED)'))
        self.assertIn('setResult(RESULT_DECRYPT_FAILED)',
                      method('private void handleAuthenticationSuccess(', 'private SecretKey getSecretKey('))
        # both codes delete the stored data: a lockout or a missing sensor has neither
        self.assertEqual(['RESULT_POPUP_CANCELLED', 'RESULT_CANCELED'],
                         re.findall(r'setResult\((\w+)', method('public void onAuthenticationError(',
                                                               'public void onAuthenticationSucceeded(')))
        # BR-778: a prompt left without its answer goes with the activity, an answered one is not touched; a prompt cancelled so
        # does not finish the activity made anew
        self.assertIn('if (!answered && cancellationSignal != null)\n            cancellationSignal.cancel();',
                      method('protected void onDestroy()', 'private void handleIntent()'))
        # BR-778: back after a leave, no answer and no prompt (it would have the focus): closed, not a black window
        self.assertIn('restarted = true;', method('protected void onRestart()', 'public void onWindowFocusChanged('))
        focus = method('public void onWindowFocusChanged(', 'protected void onDestroy()')
        self.assertIn('if (!hasFocus || !restarted || answered)\n            return;', focus)
        self.assertIn('if (!answered && hasWindowFocus() && !isFinishing() && !isDestroyed())\n                finish();', focus)
        for first, after in (('public void onAuthenticationError(', 'public void onAuthenticationSucceeded('),
                             ('public void onAuthenticationSucceeded(', 'public void onAuthenticationFailed(')):
            self.assertTrue(method(first, after).split('{', 1)[1].lstrip().startswith('answered = true;'), first)
        error = method('public void onAuthenticationError(', 'public void onAuthenticationSucceeded(')
        self.assertLess(error.index('if (isDestroyed())'), error.index('setResult('))
        # BR-778: Android's own error goes with both, under the name qebiometrics.py reads (for the log)
        self.assertEqual(2, method('public void onAuthenticationError(', 'public void onAuthenticationSucceeded(')
                         .count(', new Intent().putExtra("error", errorCode));'))
        self.assertIn('jBiometricHelper.errorOf(intent)', read('qebiometrics.py'))
        self.assertIn('return result == null ? 0 : result.getIntExtra("error", 0);',
                      read('java_classes', 'org', 'electrum', 'biometry', 'BiometricHelper.java'))


class TestAWalletNeedsItsPassword(_Rows):
    """C6 (D2, D3 + E2): onWalletRequiresPassword"""

    HEAD = '''
        def tapped(name): daemon.walletRequiresPassword.emit(name, '/' + name)
        '''

    def load(self, row, **expected):
        self.check(textwrap.dedent(self.HEAD) + textwrap.dedent(row), **expected)

    def test_one_load(self):
        self.load('''
            tapped('A'); finger(OK); pump()
            out['loads'], out['starts'], out['made'] = LOADS, STARTS, made()
            ''', loads=[['/A', 'secret']], starts=[LOAD], made=[])

    def test_one_load_cancelled(self):
        self.load('''
            tapped('A'); finger(POPUP_CANCELLED); until(dialogs)
            out['loads'], out['dialogs'] = list(LOADS), dialogs()
            call('typePassword', 'wrong'); pump()
            out['wrong'] = [dialogs(), len(STARTS)]
            call('typePassword', 'secret'); pump()
            out['end'] = [LOADS[1:], dialogs()]
            tapped('B')                              # the context is gone with the dialog: a prompt again
            out['next'] = [STARTS, made()]
            ''', loads=[], dialogs=[['wallet', '/A', '']], wrong=[[['wallet', '/A', 'Invalid Password']], 1],
                  end=[[['/A', 'secret']], []], next=[[LOAD, LOAD], ['wallet /A']])

    def test_the_stored_password_is_not_this_wallets(self):
        # its password dialog, not another prompt (review A, F1)
        self.load('''
            bio.enable('another'); finger(OK); pump(50); STARTS.clear()
            before = stored()
            tapped('A'); finger(OK); pump()
            out['loads'], out['starts'], out['dialogs'], out['waiting'] = LOADS, STARTS, dialogs(), call('waiting')
            out['kept'] = stored() == before and all(before)   # no proof of damage: it is good for the other wallets
            ''', loads=[['/A', 'another']], starts=[LOAD], dialogs=[['wallet', '/A', '']], waiting=False, kept=True)

    # BR-685 (K2): the stored password cannot be opened: its password dialog, and a message over it that tells why
    UNOPENED = '''
        tapped('A'); %s; pump()
        out['at once'] = [dialogs(), texts(), stored(), list(LOADS)]
        call('press', True); pump()
        call('typePassword', 'wrong'); pump()
        out['wrong'] = [dialogs(), len(STARTS)]
        call('typePassword', 'secret'); pump()
        out['end'] = [LOADS[1:], dialogs()]
        tapped('B'); pump()
        out['next'] = [dialogs(), STARTS, REPORTS]
        '''
    UNOPENED_EXPECTED = {'at once': [[['wallet', '/A', ''], TOLD], ['', SWITCHED_OFF], GONE, []],
                         'wrong': [[['wallet', '/A', 'Invalid Password']], 1], 'end': [[['/A', 'secret']], []],
                         'next': [[['wallet', '/B', '']], [LOAD], []]}

    def test_the_key_is_invalidated(self):
        self.load(self.UNOPENED % 'finger(SETUP_FAILED)', **self.UNOPENED_EXPECTED)

    def test_the_key_does_not_fit_the_data(self):
        self.load(self.UNOPENED % 'finger(DECRYPT_FAILED)', **self.UNOPENED_EXPECTED)

    def test_the_password_does_not_decrypt(self):
        self.load(self.UNOPENED % "finger(OK, data='00' * 32)", **self.UNOPENED_EXPECTED)

    def test_the_same_wallet_twice(self):
        self.load('''
            tapped('A'); tapped('A'); pump()
            out['waits'] = [list(STARTS), made()]
            finger(OK); pump()
            out['loads'], out['made'] = list(LOADS), made()
            tapped('A'); tapped('A'); finger(POPUP_CANCELLED); until(dialogs)
            out['cancelled'] = [len(LOADS), dialogs()]
            ''', waits=[[LOAD], []], loads=[['/A', 'secret']], made=[], cancelled=[1, [['wallet', '/A', '']]])

    def test_another_wallet_and_the_first_loads(self):
        self.load('''
            tapped('A'); tapped('B')
            out['at once'] = made()
            pump()
            out['waits'] = [STARTS, dialogs()]
            finger(OK); pump()
            out['end'] = [LOADS, dialogs()]
            ''', **{'at once': ['wallet /B'], 'waits': [[LOAD], [['wallet', '/B', '']]], 'end': [[['/A', 'secret']], []]})

    def test_another_wallet_and_the_first_is_cancelled(self):
        self.load('''
            tapped('A'); tapped('B'); pump()
            finger(POPUP_CANCELLED); until(lambda: not call('waiting')); pump()
            out['dialogs'], out['waiting'] = dialogs(), call('waiting')
            call('typePassword', 'wrong'); pump()
            out['wrong'] = [dialogs(), len(STARTS)]
            call('typePassword', 'secret'); pump()
            out['end'] = [LOADS[1:], dialogs(), made()]
            ''', dialogs=[['wallet', '/B', '']], waiting=False,
                  wrong=[[['wallet', '/B', 'Invalid Password']], 1], end=[[['/B', 'secret']], [], ['wallet /B']])

    def test_a_load_while_an_authentication_waits(self):
        # the wrong password: no prompt over the dialog, the first request's prompt having ended
        self.load('''
            a.ask(); tapped('B'); pump()
            out['waits'] = [list(LOG), dialogs()]
            finger(OK); pump()
            out['first'] = [LOG, list(LOADS)]
            call('typePassword', 'wrong'); pump()
            out['wrong'] = [dialogs(), STARTS]
            ''', waits=[[], [['wallet', '/B', '']]], first=[['a proceed'], []],
                  wrong=[[['wallet', '/B', 'Invalid Password']], [DECRYPT]])

    def test_an_authentication_while_a_load_waits(self):
        self.load('''
            tapped('A'); a.ask()
            out['at once'] = list(LOG)
            finger(OK); pump()
            out['end'] = [LOG, LOADS, STARTS]
            ''', **{'at once': ['a cancel'], 'end': [['a cancel'], [['/A', 'secret']], [LOAD]]})

    def test_the_prompt_of_a_load_does_not_start(self):
        # E2: a wrong password starts no prompt over the dialog, though prompts work again
        self.load('''
            FAIL['at'] = 'start'
            tapped('A')
            out['at once'] = [made(), list(REPORTS), call('waiting')]
            pump()
            FAIL['at'] = None
            out['reports'] = REPORTS
            call('typePassword', 'wrong'); pump()
            out['wrong'] = [dialogs(), list(STARTS)]
            call('typePassword', 'secret'); pump()
            out['end'] = [LOADS[1:], dialogs()]
            tapped('B')
            out['next'] = STARTS
            ''', **{'at once': [['wallet /A'], [], False], 'reports': ['RuntimeError'],
                    'wrong': [[['wallet', '/A', 'Invalid Password']], []], 'end': [[['/A', 'secret']], []],
                    'next': [LOAD]})


class TestARefusedCallerIsNotLeftBusy(_Rows):
    """C8 (acceptance 4): the refusal comes INSIDE the caller's request. The callers here are the real objects; another
    request waits all the while"""

    def test_the_confirm_window_of_an_onchain_payment(self):
        # its real tx: a coin of 1 000 000 sat, 50 000 sat to an outside address
        self.check('''
            from electrum import bitcoin
            from electrum.gui.qml.qetypes import QEAmount
            from electrum.gui.qml.qetxfinalizer import QETxFinalizer
            from tests.qml.qt_util import receive_incoming_tx
            receive_incoming_tx(w, '61', [(w.get_receiving_addresses()[0], 1_000_000)])
            fin = QETxFinalizer()
            fin.address = bitcoin.hash_to_segwit_addr(b'\\x42' * 20, witver=0)
            fin.amount = QEAmount(amount_sat=50_000)
            fin.wallet = qw
            out['valid'] = fin.valid
            states, errors = [], []
            fin.sendStateChanged.connect(lambda: states.append(fin.sendState))
            fin.signError.connect(errors.append)
            a.ask()
            fin.signAndSend()
            out['refused'] = [list(states), errors]
            finger(OK); pump()
            out['log'] = LOG
            fin.signAndSend()                        # «Pay...» works again: its own prompt
            out['again'] = [states[2:], STARTS[1:]]
            finger(POPUP_CANCELLED); pump()
            out['end'] = states[3:]
            ''', valid=True, refused=[['sending', ''], []], log=['a proceed'],
                   again=[['sending'], [['DECRYPT', 'Sign and send on-chain transaction?']]], end=[''])

    def test_the_login_window(self):
        self.check('''
            from electrum.gui.qml.qelnurlauth import QELnurlAuth
            from electrum.payment_identifier import PaymentIdentifier
            auth = QELnurlAuth()
            auth.authRequired.connect(lambda method, message: call('ask', auth, method, message))
            auth.load(PaymentIdentifier(None, 'keyauth://site.com/l?tag=login&k1=' + P['k1']), qw)
            auth.setArmed(True)
            states = [auth.state]
            auth.stateChanged.connect(lambda: states.append(auth.state))
            a.ask()
            auth.login()
            finger(OK); pump()
            out['states'], out['log'], out['starts'] = states, LOG, STARTS
            ''', states=['ready', 'authorizing', 'ready'], log=['a proceed'], starts=[DECRYPT])

    # the press on a payment page's own object, whatever the page: `page` made by the row, its «Can send» by hand
    PRESS = '''
            states = []
            page.stateChanged.connect(lambda: states.append(page.state))
            a.ask()
            page.pay()
            out['refused'] = [list(states), page.canPay]
            finger(OK); pump()
            page.pay()                               # «Pay...» works again: its own prompt
            out['again'] = [states[2:], STARTS[1:], LOG]
            finger(POPUP_CANCELLED); pump()
            out['end'] = [states[3:], page.canPay]
            '''
    PRESSED = dict(refused=[['auth', 'edit'], True], end=[['edit'], True],
                   again=[['auth'], [['DECRYPT', 'Pay lightning invoice?']], ['a proceed']])

    def test_the_offer_page(self):
        # the request is the wallet's (QEWallet.request_offer_payment), its refusal is handed to the page's object
        self.check('''
            from electrum import constants
            from electrum.bolt12 import BOLT12Offer
            from electrum.gui.qml.qeofferpay import QEOfferPay
            from electrum.payment_identifier import PaymentIdentifier
            from electrum_ecc import ECPrivkey
            QEWallet.lightning_can_send_msat = lambda self: 10 ** 9
            page = QEOfferPay()
            page.wallet = qw
            page.pi = PaymentIdentifier(w, BOLT12Offer(
                offer_issuer_id=ECPrivkey(bytes([9]) * 32).get_public_key_bytes(), offer_description='coffee',
                offer_chains=[constants.net.rev_genesis_bytes()], offer_amount=1_500).encode(as_bech32=True))
            ''' + self.PRESS, **self.PRESSED)

    def test_the_lnurl_pay_page(self):
        self.check('''
            from electrum.gui.qml.qelnurlpay import QELnurlPay
            from electrum.lnurl import LNURL6Data
            from electrum.payment_identifier import PaymentIdentifier
            QEWallet.lightning_can_send_msat = lambda self: 10 ** 9
            pi = PaymentIdentifier(w, 'pay@coffee.example')
            pi.lnurl_data = LNURL6Data(callback_url='https://coffee.example/cb', max_sendable_sat=900,
                                       min_sendable_sat=900, metadata_plaintext='coffee', comment_allowed=0)
            page = QELnurlPay()
            page.authRequired.connect(lambda method, message: call('ask', page, method, message))
            page.wallet = qw
            page.pi = pi
            ''' + self.PRESS, **self.PRESSED)

    def test_the_settings_toggle(self):
        # «Request authentication for payments» stays on and says so, for the switch's binding
        self.check('''
            told = []
            q.paymentAuthenticationChanged.connect(lambda: told.append(q.paymentAuthentication))
            a.ask()
            call('setPaymentAuthentication', False)
            out['refused'] = list(told)
            finger(OK); pump()
            call('setPaymentAuthentication', False)  # and works again
            finger(OK); pump()
            out['again'], out['log'] = told[1:], LOG
            ''', refused=[True], again=[False], log=['a proceed'])


if __name__ == '__main__':
    unittest.main()
