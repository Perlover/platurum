"""Platurum, track unlock-again (BR-778, plan v2 + F1-F5 of its check): the fingerprint prompt of a wallet load that was
closed because the app was left is started once more when the person is back; closed by the person, it is the password dialog,
which has a button back to the fingerprint.

The scene is that of test_biometric_requests.py (main.qml's own authentication code cut out by markers and run, the real
OpenWalletDialog, the real QEBiometrics over a stand-in Android; the cutting is its linter part), with more of the phone:
PHONE holds what the Java side would say — how many times the app has left the screen (AwayClock.leaves), the window's focus,
the device awake — and which of those calls fails. `active` is the scene's own hand on main.qml's `_appActive` (offscreen Qt
is always active). `look()` calls the look by hand with the timer stopped, so its numbers are counted, not timed.
main.qml's onClosing is cut in too: win.close() is Android's back button.
What Android really answers was measured on the emulator (Android 14 and 15), not here: Java is not run.

Expected values: by hand. A prompt is a row of STARTS; `now()` = [prompts started, dialogs made, a request waits].
The layout (TestTheLayout): the window of a 360 dp phone with the keyboard open (the emulator's zone, 498 dp) at the text size
150 %, in the languages the test image has a font for; the texts are typed in, taken from the fork's catalogue and Electrum's
of the APK build; the height the dialog may have is the zone less twice 8 dp (PasswordDialog's margins).
The tap (TestOneTap): the gestures and the real keyboard zone of test_qml_keyboard_tap.py.
"""
import json
import os
import subprocess
import sys
import textwrap
import unittest

from ..test_lnurl_auth import K1, SEGWIT
from . import test_qml_keyboard_tap as keyboard
from .test_biometric_requests import _SCRIPT, DECRYPT, GONE, LOAD, ROOT, SWITCHED_OFF, TOLD


def _put(text, old, new):
    assert text.count(old) == 1, (text.count(old), old)
    return text.replace(old, new)


_SCENE = _put(_SCRIPT, "qebiometrics.jBiometricActivity = object()\n", r'''qebiometrics.jBiometricActivity = object()
PHONE = {'leaves': 0, 'focus': True, 'awake': True, 'available': True, 'fails': (), 'looks': 0}
def _java(name, value):
    if name in PHONE['fails']:
        raise RuntimeError(name)
    return value
def _error_of(intent):
    return _java('error', 0 if intent is NO_INTENT else intent.extras['error'])
def _is_on_screen():
    PHONE['looks'] += 1
    return _java('on screen', PHONE['focus'] and PHONE['awake'])
qebiometrics.jAwayClock = SimpleNamespace(leaves=lambda: _java('leaves', PHONE['leaves']))
''')
_SCENE = _put(_SCENE, "qebiometrics.jBiometricHelper = SimpleNamespace(isAvailable=lambda context: True)\n", r'''
qebiometrics.jBiometricHelper = SimpleNamespace(
    isAvailable=lambda context: PHONE['available'], isAwake=lambda context: _java('awake', PHONE['awake']),
    isOnScreen=lambda context: _is_on_screen(), errorOf=lambda intent: _error_of(intent))
''')
_SCENE = _put(_SCENE, "qmlRegisterType(Wallets, ",
              "SHIPPED += cut('    onClosing: (close) => {', '    function quitApp()')\nqmlRegisterType(Wallets, ")
_SCENE = _put(_SCENE, "    def singlePasswordEnabled(self): return True\n",
              "    def singlePasswordEnabled(self): return WALLETS['one password']\n")
_SCENE = _put(_SCENE, "    def loading(self): return False\n", "    def loading(self): return self.busy\n    busy = False\n")
_SCENE = _put(_SCENE, "LOADS = []   # [path, password] of every Daemon.loadWallet\n", r'''LOADS = []   # [path, password] of every Daemon.loadWallet
WALLETS = {'one password': True, 'broken': None, 'held': None}   # held: the end of the load that runs, a list while loads are held
''')
_SCENE = _put(_SCENE, "        LOADS.append([path, password])\n        (self.walletLoaded if password == 'secret' else "
              "self.walletRequiresPassword).emit(path[1:], path)\n", r'''        if self.busy:
            return                       # as QEDaemon: a load while another runs is dropped without a word
        LOADS.append([path, password])
        def end():
            self.busy = False
            self.loadingChanged.emit()
            if path == WALLETS['broken']:
                self.walletOpenError.emit('Could not read/write file')
            else:
                (self.walletLoaded if password == 'secret' else self.walletRequiresPassword).emit(path[1:], path)
        if WALLETS['held'] is None:
            end()
        else:
            self.busy = True
            self.loadingChanged.emit()
            WALLETS['held'].append(end)
''')
_SCENE = _put(_SCENE, "    function showStartupWarnings() {}\n", r'''    function showStartupWarnings() {}
    property QtObject stack: QtObject { property int depth: 1; property var currentItem: null }
    function active(on) { app._appActive = on; return true }
    function look() { app._lookAtBiometricAuth(); return true }
    function find(item, name) {
        if (item.objectName === name)
            return item
        for (var i = 0; i < item.children.length; i++) {
            var found = find(item.children[i], name)
            if (found)
                return found
        }
        return null
    }
    function windowIsThere() { return !!app._opendialog }
    function fingerButton() { return find(app._opendialog.contentItem, 'openWalletBiometrics') }
    function button() { var b = fingerButton(); return JSON.stringify({ shown: b.visible, enabled: b.enabled, text: b.text }) }
    function pressButton() { fingerButton().clicked(); return true }
    function type(text) { app._opendialog.passwordField.text = text; return true }
    function typed() { return app._opendialog.passwordField.text }
    function notice() { return find(app._opendialog.contentItem, 'openWalletNotice').text }
    property Component loadingWalletDialog: Component {
        MessageDialog {
            id: loadingWallet
            onClosed: destroy()
            Connections { target: Daemon; function onLoadingChanged() { if (!Daemon.loading) loadingWallet.close() } }
        }
    }
    // --- the layout
    // bound as main.qml binds it
    M3KeyboardFollower {
        keyboardVisible: app.keyboardFreeZone.state === 'visible'
        zone: app.keyboardFreeZone
        focusItem: app.activeFocusItem
        marginAbove: m3.space16
        marginBelow: m3.space32
    }
    function inView() {   // the notice and the field against the view of the window, the button
        var d = app._opendialog, f = d.contentItem, n = find(f, 'openWalletNotice'), t = d.passwordField.field, p = d.passwordField
        return JSON.stringify({ height: n.height, notice: n.mapToItem(f, 0, 0).y, field: [t.mapToItem(f, 0, 0).y, t.mapToItem(f, 0, t.height).y],
            error: p.errorText === '' ? null : p.mapToItem(f, 0, p.height).y, view: f.height, focus: app.activeFocusItem === t,
            button: fingerButton().visible })
    }
    function scrollDown() { var f = app._opendialog.contentItem; f.contentY = f.contentHeight - f.height; return f.contentY }
    function openZone(height) {   // the keyboard is open: `height` dp are free above it
        var z = app.keyboardFreeZone
        z.anchors.fill = undefined
        z.width = app.width; z.height = height; z.state = 'visible'
        return true
    }
    function words(json) {
        var w = JSON.parse(json), d = app._opendialog
        fingerButton().text = w[0]; d.title = w[1]; find(d.contentItem, 'openWalletNotice').text = w[2]
        d.passwordField.label = w[3]; d.passwordField.errorText = ''
        d.buttons[0].text = w[5]; d.buttons[1].text = w[6]
        d.contentItem.contentY = 0
        return true
    }
    function refuse(text) { app._opendialog.passwordField.errorText = text; return true }
    function layout() {
        var d = app._opendialog, f = d.contentItem, b = fingerButton(), l = find(f, 'openWalletBiometricsLabel')
        f.contentY = 0
        var p = d.passwordField, r = { height: d.height, full: d.implicitHeight, field: [p.mapToItem(f, 0, 0).y, p.mapToItem(f, 0, p.height).y],
            view: f.height, widths: [b.width, p.width], label: [l.text, l.truncated, l.contentWidth <= l.width, l.contentHeight <= l.height],
            foot: d.footer.mapToItem(app.keyboardFreeZone, 0, d.footer.height).y }
        f.contentY = Math.max(0, f.contentHeight - f.height)      // scrolled to its end, as far as a finger can
        r.button = [b.mapToItem(f, 0, 0).y, b.mapToItem(f, 0, b.height).y]
        r.scrolls = f.interactive
        f.contentY = 0
        return JSON.stringify(r)
    }
''')
_SCENE = _put(_SCENE, "out = {}\ntry:\n", r'''out = {}
def tapped(name): daemon.walletRequiresPassword.emit(name, '/' + name)
def now(): return [len(STARTS), made(), call('waiting')]
def ended(code, error):
    """the activity ends itself: the result carries the error of BiometricPrompt"""
    answer = Intent(); answer.putExtra('error', error)
    for listener in list(LISTENERS): listener(24553, code, answer)
def button(): return json.loads(call('button'))
def asked_again(): return len(STARTS) == 2
def back(): win.close()
def close_window():
    """«Cancel» of the password dialog, to the end of its animation (until then a tap on a wallet shows nothing)"""
    call('press', False); until(lambda: not call('windowIsThere'))
def window_open():
    """wallet A's password dialog after the person's cancel"""
    tapped('A'); finger(POPUP_CANCELLED); until(dialogs)
try:
''')


def run(row, script=_SCENE, **params):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    params = {'words': SEGWIT, 'k1': K1, 'row': textwrap.dedent(row), **params}
    proc = subprocess.run([sys.executable, '-c', script, json.dumps(params)], capture_output=True, text=True, env=env,
                          cwd=ROOT, timeout=120)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if proc.returncode != 0 or not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-3000:]} {proc.stderr[-6000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    qml = [x for x in proc.stderr.splitlines() if 'Error:' in x or 'Binding loop' in x]
    if qml:
        raise AssertionError(qml)
    return out


class _Rows(unittest.TestCase):
    maxDiff = None

    def check(self, row, **expected):
        expected.setdefault('raised', [])
        self.assertEqual(expected, run(row))


ASKED_AGAIN = [2, [], True]         # now(): a second prompt, no dialog
WAITS = [1, [], True]               # the first one ended, nothing else yet
PASSWORD_WINDOW = [1, ['wallet /A'], False]


class TestLeft(_Rows):
    """C1, C2: the app was left under the prompt: one more prompt, only when the person sees the app"""

    def test_the_result_comes_with_the_return(self):
        # Home by the key, 45 s frozen: the result, the count grown, the focus, all at once; whatever the code
        for code in ('CANCELED', 'POPUP_CANCELLED', '7'):
            with self.subTest(code):
                self.check(f'''
                    tapped('A')
                    call('active', False); PHONE['leaves'] = 1; finger({code}); pump(300)
                    out['away'] = [now(), PHONE['looks']]
                    call('active', True); until(asked_again)
                    out['back'] = [now(), STARTS[1:], len(LISTENERS)]
                    finger(OK); pump()
                    out['end'] = [LOADS, now()]
                    ''', away=[WAITS, 0], back=[ASKED_AGAIN, [LOAD], 1], end=[[['/A', 'secret']], [2, [], False]])

    def test_the_result_comes_while_the_person_leaves(self):
        # a swipe Home: the app is «resumed» under the launcher for a while, then stopped
        self.check('''
            tapped('A'); PHONE['focus'] = False; finger(POPUP_CANCELLED); pump(700)
            out['leaving'] = now()
            call('active', False); PHONE['leaves'] = 1; pump(100)
            looks = PHONE['looks']; pump(400)
            out['away'] = [now(), PHONE['looks'] - looks]
            call('active', True); pump(300)
            out['no focus yet'] = now()
            PHONE['focus'] = True; until(asked_again)
            out['back'] = now()
            ''', leaving=WAITS, away=[WAITS, 0], back=ASKED_AGAIN, **{'no focus yet': WAITS})

    def test_recents(self):
        # the app stays «resumed», the count does not grow: 15 looks in a row without the focus
        self.check('''
            tapped('A'); call('active', False); PHONE['focus'] = False; finger(POPUP_CANCELLED)
            for i in range(14): call('look')
            PHONE['focus'] = True; call('look')
            out['the 15th has it'] = now()
            ''', **{'the 15th has it': PASSWORD_WINDOW})
        self.check('''
            tapped('A'); call('active', False); PHONE['focus'] = False; finger(POPUP_CANCELLED)
            for i in range(15): call('look')
            out['15'] = now()                   # left, but the person does not see the app: nothing yet
            PHONE['focus'] = True; call('look')
            out['back'] = now()
            ''', **{'15': WAITS, 'back': ASKED_AGAIN})

    def test_the_screen_goes_off(self):
        # the app has the focus for a moment, the device goes to sleep already
        self.check('''
            tapped('A'); PHONE['awake'] = False; finger(POPUP_CANCELLED); pump(300)
            out['off'] = now()
            call('active', False); PHONE.update(leaves=1, awake=True, focus=False); pump(100)
            call('active', True); pump(300)
            out['the lock screen'] = now()
            PHONE['focus'] = True; until(asked_again)
            out['unlocked'] = now()
            ''', off=WAITS, unlocked=ASKED_AGAIN, **{'the lock screen': WAITS})

    def test_asleep_without_a_leave_counted(self):
        # the device is awake again before the app was stopped: left all the same, and at the first look with the focus
        self.check('''
            tapped('A'); call('active', False); PHONE['awake'] = False; finger(POPUP_CANCELLED); call('look')
            out['asleep'] = now()
            PHONE['awake'] = True; call('look')
            out['awake'] = now()
            ''', asleep=WAITS, awake=ASKED_AGAIN)

    def test_the_result_comes_from_the_thread_of_android(self):
        # C9; and the new listener is not taken away by the old prompt's unbind
        self.check('''
            tapped('A'); PHONE['leaves'] = 1
            t = threading.Thread(target=finger, args=(POPUP_CANCELLED,)); t.start(); t.join()
            until(asked_again); pump()
            out['listeners'] = len(LISTENERS)
            t = threading.Thread(target=finger, args=(OK,)); t.start(); t.join(); pump()
            out['end'] = [LOADS, now()]
            ''', listeners=1, end=[[['/A', 'secret']], [2, [], False]])


class TestClosedByAndroid(_Rows):
    """the result 0 without an error: the icon of the launcher closed our activity over the prompt, the app
    never left the screen and has the focus: asked again at the first look, once"""

    def test_asked_again_once(self):
        self.check('''
            tapped('A'); call('active', False); finger(CANCELED); call('look')
            out['first'] = [now(), STARTS[1:]]
            finger(CANCELED)
            out['second'] = now()
            ''', first=[ASKED_AGAIN, [LOAD]], second=[2, ['wallet /A'], False])

    def test_only_when_the_person_sees_the_app(self):
        # Android's own window may still be there for a moment
        self.check('''
            tapped('A'); call('active', False); PHONE['focus'] = False; finger(CANCELED); call('look')
            out['no focus'] = now()
            PHONE['focus'] = True; call('look')
            out['focus'] = now()
            ''', **{'no focus': WAITS, 'focus': ASKED_AGAIN})

    def test_the_next_prompt_is_judged_by_its_own_result(self):
        self.check('''
            tapped('A'); finger(CANCELED); until(asked_again); finger(OK); pump()
            STARTS.clear(); tapped('B'); ended(POPUP_CANCELLED, 10); until(lambda: dialogs() or asked_again())
            out['end'] = now()
            ''', end=[1, ['wallet /B'], False])


class TestClosedByThePerson(_Rows):
    """C4: the app stayed on the screen: the password dialog, no second prompt"""

    def test_the_sixth_look(self):
        # by hand: five looks decide nothing, the sixth does; a cancel (102), a sensor that is locked (0 with its error, 7), and
        # an answer whose error cannot be read
        for name, end in (('a cancel', 'ended(POPUP_CANCELLED, 10)'), ('a lockout', 'ended(CANCELED, 7)'),
                          ('not read', "PHONE['fails'] = ('error',); finger(CANCELED)")):
            with self.subTest(name):
                self.check(f'''
                    tapped('A'); call('active', False); {end}
                    for i in range(5): call('look')
                    out['5'] = now()
                    call('look')
                    out['6'] = now()
                    ''', **{'5': WAITS, '6': PASSWORD_WINDOW})

    def test_by_the_timer(self):
        self.check('''
            tapped('A'); finger(POPUP_CANCELLED); until(dialogs); pump()
            out['end'] = [now(), dialogs(), STARTS]
            ''', end=[PASSWORD_WINDOW, [['wallet', '/A', '']], [LOAD]])

    def test_the_focus_comes_back_late(self):
        self.check('''
            tapped('A'); call('active', False); PHONE['focus'] = False; finger(POPUP_CANCELLED)
            for i in range(9): call('look')
            out['no focus'] = now()
            PHONE['focus'] = True; call('look')
            out['focus'] = now()
            ''', **{'no focus': WAITS, 'focus': PASSWORD_WINDOW})

    def test_the_interface_stalls_after_the_cancel(self):
        # F1: looks are counted, not the clock: the first look after a stall longer than 15 looks decides nothing
        self.check('''
            tapped('A'); finger(POPUP_CANCELLED); time.sleep(1.8); until(lambda: dialogs() or asked_again())
            out['end'] = now()
            ''', end=PASSWORD_WINDOW)

    def test_after_an_earlier_leave(self):
        # F3: the count is that of THIS prompt's start: each cancel after a leave is still the person's
        self.check('''
            tapped('A'); PHONE['leaves'] = 1; finger(POPUP_CANCELLED); until(asked_again); finger(OK); pump()
            out['loaded'] = LOADS[:]
            STARTS.clear(); tapped('B'); finger(POPUP_CANCELLED); until(lambda: dialogs() or asked_again())
            out['end'] = now()
            ''', loaded=[['/A', 'secret']], end=[1, ['wallet /B'], False])

    def test_back_while_it_is_not_decided(self):
        # F2: Back means the person is here: the password dialog at once, not «Close Platurum?»
        self.check('''
            tapped('A'); call('active', False); finger(POPUP_CANCELLED); call('look'); back()
            out['at once'] = [now(), win.isVisible()]
            until(dialogs)
            back(); pump()                       # the next one closes that dialog, as today
            out['next'] = [dialogs(), made()]
            ''', **{'at once': [PASSWORD_WINDOW, True], 'next': [[], ['wallet /A']]})

    def test_back_when_the_app_was_left(self):
        # decided already: Back is Back
        self.check('''
            tapped('A'); call('active', False); PHONE.update(leaves=1, focus=False); finger(POPUP_CANCELLED); call('look'); back()
            out['back'] = now()
            ''', back=[1, ['message'], True])


class TestTheStepOfTheLook(_Rows):

    def test_it_is_a_tenth_of_a_second(self):
        # six looks are the half second the person waits for the password dialog after a cancel
        self.check("out['ms'] = win.findChild(QObject, 'biometricLook').property('interval')", ms=100)


class TestOnce(_Rows):
    """C3: one repeat a request, whoever closes the second prompt"""

    def test_left_twice(self):
        self.check('''
            tapped('A'); PHONE['leaves'] = 1; finger(POPUP_CANCELLED); until(asked_again)
            PHONE.update(leaves=2, focus=False); finger(CANCELED)
            out['at once'] = now()
            PHONE['focus'] = True; until(dialogs); pump(1000)
            out['later'] = now()
            close_window()
            STARTS.clear(); tapped('A'); PHONE['leaves'] = 3; finger(POPUP_CANCELLED); until(asked_again)   # a new request
            out['new'] = [len(STARTS), call('waiting')]
            ''', **{'at once': [2, ['wallet /A'], False], 'later': [2, ['wallet /A'], False], 'new': [2, True]})

    def test_the_second_is_cancelled(self):
        self.check('''
            tapped('A'); PHONE['leaves'] = 1; finger(POPUP_CANCELLED); until(asked_again)
            finger(POPUP_CANCELLED)
            out['at once'] = now()
            ''', **{'at once': [2, ['wallet /A'], False]})

    def test_the_second_finds_the_key_spoiled(self):
        self.check('''
            tapped('A'); PHONE['leaves'] = 1; finger(POPUP_CANCELLED); until(asked_again)
            finger(DECRYPT_FAILED); pump()
            out['end'] = [now(), dialogs(), texts(), stored()]
            ''', end=[[2, ['wallet /A', 'message'], False], [['wallet', '/A', ''], TOLD], ['', SWITCHED_OFF], GONE])


class TestACallIntoJavaFails(_Rows):
    """C5: not known = as today, the password dialog; never a crash report, never a request without its answer"""

    def fails(self, before, after, end):
        self.check(f'''
            {before}
            tapped('A')
            {after}
            finger(POPUP_CANCELLED); until(lambda: dialogs() or asked_again()); pump()
            out['end'] = [now(), REPORTS]
            ''', end=[end, []])

    def test_the_count(self):
        self.fails('', "PHONE.update(fails=('leaves',), leaves=1)", PASSWORD_WINDOW)

    def test_the_count_at_the_start_of_the_prompt_only(self):   # F3
        self.fails("PHONE.update(fails=('leaves',), leaves=3)", "PHONE['fails'] = ()", PASSWORD_WINDOW)

    def test_awake(self):
        self.fails('', "PHONE['fails'] = ('awake',)", PASSWORD_WINDOW)

    def test_on_the_screen(self):
        self.fails('', "PHONE['fails'] = ('on screen',)", PASSWORD_WINDOW)

    def test_on_the_screen_when_the_app_was_left(self):
        self.fails('', "PHONE.update(fails=('on screen',), leaves=1)", ASKED_AGAIN)

    def test_the_error_for_the_log(self):
        # E4, F5: read apart from the answer; the icon of the launcher closes our activity without any intent (NO_INTENT)
        self.check('''
            lines = []
            qebiometrics._logger = SimpleNamespace(info=lines.append, debug=lambda m: None, error=lambda m: None)
            a.ask(); ended(POPUP_CANCELLED, 10); pump(50)
            b.ask(); finger(CANCELED); pump(50)
            PHONE['fails'] = ('error',); a.ask(); ended(CANCELED, 7); pump(50)
            out['log'], out['lines'], out['reports'] = LOG, lines, REPORTS
            ''', log=['a cancel', 'b cancel', 'a cancel'], reports=[],
                   lines=['biometric prompt ended, error 10', 'biometric prompt ended, error 0',
                          'biometric prompt ended, error None'])


class TestMeanwhile(_Rows):
    """C6: while the request is looked at, or waits for the person"""

    def left(self, change, end):
        self.check(f'''
            tapped('A'); call('active', False); PHONE.update(leaves=1, focus=False); finger(POPUP_CANCELLED); call('look')
            {change}
            PHONE['focus'] = True; call('look')
            out['end'] = now()
            ''', end=end)

    def test_biometrics_are_switched_off(self):
        self.left('bio.disable()', PASSWORD_WINDOW)

    def test_biometrics_are_not_available_any_more(self):
        self.left("PHONE['available'] = False", PASSWORD_WINDOW)

    def test_the_second_prompt_does_not_start(self):
        self.left("FAIL['at'] = 'start'", PASSWORD_WINDOW)

    def test_other_requests(self):
        self.check('''
            tapped('A'); call('active', False); PHONE.update(leaves=1, focus=False); finger(POPUP_CANCELLED); call('look')
            a.ask()
            out['a confirmation'] = LOG[:]       # refused inside its own call, as while the prompt is up
            tapped('A')
            out['the same wallet'] = now()
            tapped('B'); until(dialogs)
            out['another wallet'] = now()
            PHONE['focus'] = True; call('look')
            out['back'] = now()
            finger(OK); pump()
            out['end'] = [LOADS, dialogs(), LOG]
            ''', back=[2, ['wallet /B'], True], end=[[['/A', 'secret']], [], ['a cancel']],
                   **{'a confirmation': ['a cancel'], 'the same wallet': WAITS, 'another wallet': [1, ['wallet /B'], True]})


class TestConfirmationsAndEnabling(_Rows):
    """C7 (acceptance 6): never asked again, never confirmed by itself; and the prompt that switches biometrics on"""

    def test_a_confirmation(self):
        for code in ('CANCELED', 'POPUP_CANCELLED', '7'):
            with self.subTest(code):
                self.check(f'''
                    a.pay(); PHONE.update(leaves=1, focus=False); finger({code})
                    out['at once'] = [LOG[:], now()]
                    PHONE['focus'] = True; pump(1000)
                    out['later'] = [LOG, now(), PHONE['looks'], STARTS]
                    ''', **{'at once': [['a cancel'], [1, [], False]],
                            'later': [['a cancel'], [1, [], False], 0, [['DECRYPT', 'Pay?']]]})

    def test_enabling(self):
        self.check('''
            errors = []
            bio.enablingFailed.connect(errors.append)
            for code in (POPUP_CANCELLED, CANCELED):
                bio.enable('secret'); PHONE['leaves'] += 1; finger(code); pump(50)
            pump(300)
            out['end'] = [errors, now(), PHONE['looks'], stored()]
            ''', end=[['CANCELLED', 'resultCode=0'], [2, [], False], 0, GONE])


READY = {'shown': True, 'enabled': True, 'text': 'Biometric authentication'}
BUSY = dict(READY, enabled=False)


class TestTheButton(_Rows):
    """C8 (acceptance 4)"""

    def test_it_opens_the_wallet(self):
        self.check('''
            window_open(); call('type', 'half')
            out['before'] = button()
            call('pressButton'); call('pressButton')
            out['prompt'] = [button(), STARTS[1:], call('waiting')]
            finger(OK); pump()
            out['end'] = [LOADS, dialogs(), call('waiting')]
            ''', before=READY, prompt=[BUSY, [LOAD], True], end=[[['/A', 'secret']], [], False])

    def test_the_prompt_ends_without_the_finger(self):
        # cancelled, or closed because the app was left: the same window with what was typed, no prompt by itself
        for code in ('POPUP_CANCELLED', 'CANCELED'):
            with self.subTest(code):
                self.check(f'''
                    window_open(); call('type', 'half'); call('pressButton'); looks = PHONE['looks']
                    PHONE['leaves'] += 1; finger({code}); pump(1000)
                    out['end'] = [now(), dialogs(), call('typed'), button(), PHONE['looks'] - looks]
                    call('pressButton')
                    out['again'] = len(STARTS)
                    ''', end=[[2, ['wallet /A'], False], [['wallet', '/A', '']], 'half', READY, 0], again=3)

    def test_the_prompt_does_not_start(self):
        self.check('''
            window_open(); FAIL['at'] = 'start'; call('pressButton'); pump()
            out['end'] = [now(), dialogs(), button(), REPORTS]
            ''', end=[PASSWORD_WINDOW, [['wallet', '/A', '']], READY, ['RuntimeError']])

    REFUSED = dict(READY, shown=False)
    NEEDS = 'Wallet <b>A</b> requires password to unlock'

    def test_the_stored_password_is_refused(self):
        # the typed text was not tried: it stays, without «Invalid Password»; typed passwords work as before
        self.check('''
            bio.enable('another'); finger(OK); pump(50); STARTS.clear()
            window_open(); call('type', 'half')
            out['before'] = call('notice')
            call('pressButton'); finger(OK); pump()
            out['refused'] = [LOADS[:], dialogs(), button(), call('typed'), call('notice')]
            call('typePassword', 'wrong'); pump()
            out['wrong'] = [dialogs(), button()]
            call('typePassword', 'secret'); pump()
            out['end'] = dialogs()
            ''', before='Please enter password',
                   refused=[[['/A', 'another']], [['wallet', '/A', '']], self.REFUSED, 'half', self.NEEDS],
                   wrong=[[['wallet', '/A', 'Invalid Password']], self.REFUSED], end=[])

    def test_after_an_invalid_typed_password(self):
        # the error line speaks of the typed text: the refusal of the stored password does not bring it back
        self.check('''
            bio.enable('another'); finger(OK); pump(50); STARTS.clear()
            window_open(); call('typePassword', 'wrong'); pump()
            out['wrong'] = dialogs()
            call('type', 'half'); call('pressButton'); finger(OK); pump()
            out['refused'] = [dialogs(), button()['shown']]
            ''', wrong=[['wallet', '/A', 'Invalid Password']], refused=[[['wallet', '/A', '']], False])

    def test_the_window_opens_after_a_refusal(self):
        self.check('''
            bio.enable('another'); finger(OK); pump(50); STARTS.clear()
            tapped('A'); finger(OK); until(dialogs)
            out['A'] = [button(), call('notice')]
            close_window()
            tapped('B'); finger(POPUP_CANCELLED); until(dialogs)     # another wallet: not refused yet
            out['B'] = [button(), call('notice')]
            ''', A=[self.REFUSED, self.NEEDS], B=[READY, 'Please enter password'])

    def test_the_key_is_spoiled(self):
        self.check('''
            window_open(); call('type', 'half'); call('pressButton'); finger(DECRYPT_FAILED); pump()
            out['end'] = [dialogs(), texts(), call('typed'), button(), stored(), made()]
            ''', end=[[['wallet', '/A', ''], TOLD], ['', SWITCHED_OFF], 'half', self.REFUSED, GONE, ['wallet /A', 'message']])

    def test_the_window_is_gone(self):
        # E9: the finger is accepted for a window that was closed: no wallet opens by itself, the next request works
        self.check('''
            window_open(); call('pressButton'); close_window(); pump()
            finger(OK); pump()
            out['end'] = [LOADS, dialogs(), call('waiting')]
            a.ask(); finger(OK); pump()
            out['next'] = LOG
            ''', end=[[], [], False], next=['a proceed'])

    def test_the_window_is_gone_and_the_same_wallet_is_tapped(self):
        # U3: the tap has its own answer, a password dialog; the finger for the closed window opens nothing
        self.check('''
            window_open(); call('pressButton'); close_window(); pump()
            tapped('A'); until(dialogs)
            out['tapped'] = [dialogs(), len(STARTS)]
            finger(OK); pump()
            out['finger'] = [LOADS[:], dialogs(), button()]
            call('pressButton'); finger(OK); pump()
            out['end'] = [LOADS, dialogs(), call('waiting')]
            ''', tapped=[[['wallet', '/A', '']], 2], finger=[[], [['wallet', '/A', '']], READY],
                   end=[[['/A', 'secret']], [], False])

    def test_the_finger_while_the_typed_password_is_tried(self):
        # U4: the stored password is not tried then, and not taken for refused
        self.check('''
            window_open(); call('pressButton'); WALLETS['held'] = []
            call('typePassword', 'wrong'); finger(OK); pump()
            out['during'] = [LOADS[:], button()]
            WALLETS['held'].pop()(); WALLETS['held'] = None; pump()
            out['refused'] = [dialogs(), button()]
            call('pressButton'); finger(OK); pump()
            out['end'] = [LOADS[1:], dialogs()]
            ''', during=[[['/A', 'wrong']], BUSY], refused=[[['wallet', '/A', 'Invalid Password']], READY],
                   end=[[['/A', 'secret']], []])

    def test_the_file_does_not_open(self):
        # U5, U6: nothing was refused: the next tap, on this wallet or another, asks for the fingerprint again
        self.check('''
            WALLETS['broken'] = '/A'
            tapped('A'); finger(OK); until(dialogs)
            out['broken'] = [LOADS[:], [d[0] for d in dialogs()]]
            call('press', True); until(lambda: not dialogs()); pump(); STARTS.clear()
            tapped('A')
            out['the same'] = [len(STARTS), call('waiting')]
            finger(POPUP_CANCELLED); until(dialogs)
            out['its window'] = button()
            ''', broken=[[['/A', 'secret']], ['message']], **{'the same': [1, True], 'its window': READY})

    def test_a_refusal_is_of_one_wallet(self):
        # U6: a window made while the stored password is tried on another wallet has its button. (By hand: QEDaemon drops a tap
        # while a load runs; what is measured is that the mark goes by the wallet)
        self.check('''
            WALLETS['held'] = []; tapped('A'); finger(OK)
            tapped('B'); until(lambda: call('windowIsThere'))
            out['B'] = [LOADS, button()['shown'], call('notice')]
            ''', B=[[['/A', 'secret']], True, 'Please enter password'])

    def test_the_file_does_not_open_from_the_window(self):
        # U5, U6: the window stays with its context: a wrong typed password is told as such and starts no prompt over it
        self.check('''
            window_open(); WALLETS['broken'] = '/A'; call('pressButton'); finger(OK); pump()
            call('press', True); pump()
            out['broken'] = [LOADS[:], dialogs(), button()]
            WALLETS['broken'] = None
            call('typePassword', 'wrong'); pump()
            out['typed'] = [dialogs(), button(), len(STARTS)]
            ''', broken=[[['/A', 'secret']], [['wallet', '/A', '']], READY],
                   typed=[[['wallet', '/A', 'Invalid Password']], READY, 2])

    def test_biometrics_are_off(self):
        self.check('''
            bio.disable(); tapped('A'); until(dialogs)
            out['end'] = [button()['shown'], now()]
            ''', end=[False, [0, ['wallet /A'], False]])

    def test_biometrics_are_on_but_not_available(self):
        # E8: the lock screen of the device was removed
        self.check('''
            PHONE['available'] = False
            tapped('A'); until(dialogs)
            out['end'] = [bio.isEnabled, button()['shown'], now()]
            ''', end=[True, False, [0, ['wallet /A'], False]])

    def test_its_words_are_the_catalogues(self):
        # no new string: the contexts and the texts that every language of the catalogue has
        self.check('''
            from PyQt6.QtCore import QTranslator
            class Marked(QTranslator):
                def isEmpty(self): return False
                def translate(self, context, text, disambiguation=None, n=-1): return context + ':' + text
            translator = Marked()
            app.installTranslator(translator)
            bio.enable('another'); finger(OK); pump(50); STARTS.clear()
            window_open()
            out['button'] = button()['text']
            call('pressButton'); finger(OK); pump()
            out['notice'] = call('notice')
            ''', button='Preferences:Biometric authentication',
                   notice='OpenWalletDialog:Wallet <b>A</b> requires password to unlock')


# the button, the title, the notice, the field, «Invalid Password», «Unlock», «Cancel»
WORDS = {
    'en': ('Biometric authentication', 'Open Wallet', 'Please enter password', 'Password', 'Invalid Password', 'Unlock', 'Cancel'),
    'ar_SA': ('المصادقة البيومترية', 'فتح محفظة', 'يُرجى إدخال كلمة المرور', 'كلمة المرور', 'كلمة مرور غير صالحة', 'فتح القفل', 'إلغاء'),
    'bg_BG': ('Биометрично удостоверяване', 'Отваряне на портфейл', 'Моля, въведете парола', 'Парола', 'Невалидна парола', 'Отключи', 'Отказ'),
    'cs_CZ': ('Biometrické ověřování', 'Otevřít peněženku', 'Zadejte prosím heslo', 'Heslo', 'Neplatné heslo', 'Odemknout', 'Zrušit'),
    'da_DK': ('Biometrisk godkendelse', 'Åbn tegnebog', 'Indtast venligst adgangskode', 'Adgangskode', 'Ugyldig adgangskode', 'Lås op', 'Annullér'),
    'de_DE': ('Biometrische Authentifizierung', 'Geldbörse öffnen', 'Bitte Passwort eingeben', 'Passwort', 'Ungültiges Passwort', 'Entsperren', 'Abbrechen'),
    'el_GR': ('Βιομετρικός έλεγχος ταυτότητας', 'Άνοιγμα πορτοφολιού', 'Παρακαλώ εισάγετε κωδικό πρόσβασης', 'Κωδικός Πρόσβασης', 'Μη έγκυρος κωδικός πρόσβασης', 'Ξεκλείδωμα', 'Ακύρωση'),
    'eo_UY': ('Biometria aŭtentigo', 'Malfermi monujon', 'Bonvolu enigi la pasvorton', 'Pasvorto', 'Nevalida pasvorto', 'Malŝlosi', 'Nuligi'),
    'es_ES': ('Autenticación biométrica', 'Abrir Billetera', 'Por favor introduzca contraseña', 'Contraseña', 'Password Inválido', 'Desbloquear', 'Cancelar'),
    'fa_IR': ('احراز هویت بیومتریک', 'باز کردن کیف پول', 'لطفاً گذرواژه را وارد کنید', 'گذرواژه', 'گذرواژهٔ نامعتبر', 'باز کردن قفل', 'لغو'),
    'fr_FR': ('Authentification biométrique', 'Ouvrir un portefeuille', 'Veuillez saisir le mot de passe', 'Mot de passe', 'Mot de passe invalide', 'Déverrouiller', 'Annuler'),
    'hu_HU': ('Biometrikus hitelesítés', 'Tárca megnyitása', 'Írd be a jelszót', 'Jelszó', 'Érvénytelen jelszó', 'Feloldás', 'Mégsem'),
    'hy_AM': ('Կենսաչափական նույնականացում', 'Դրամապանակի բացում', 'Խնդրում ենք մուտքագրել գաղտնաբառը', 'Գաղտնաբառ', 'Անվավեր գաղտնաբառ', 'Ապակողպել', 'Մերժում'),
    'id_ID': ('Autentikasi biometrik', 'Buka dompet', 'Harap masukkan kata sandi', 'Kata Sandi', 'Kata sandi tidak valid', 'Buka kunci', 'Batal'),
    'it_IT': ('Autenticazione biometrica', 'Apri Portafoglio', 'Inserisci la password', 'Password', 'Password non valida', 'Sblocca', 'Annulla'),
    'ky_KG': ('Биометрикалык аутентификация', 'Капчыкты ачуу', 'Сырсөздү киргизиңиз', 'Сырсөзү', 'Сырсөз туура эмес', 'Кулпусун ачуу', 'Жокко чыгаруу'),
    'lv_LV': ('Biometriskā autentifikācija', 'Atvērt maciņu', 'Lūdzu, ievadiet paroli', 'Parole', 'Nederīga parole', 'Atbloķēt', 'Atcelt'),
    'nb_NO': ('Biometrisk autentisering', 'Åpne lommebok', 'Skriv inn passord', 'Passord', 'Ugyldig passord', 'Lås opp', 'Avbryt'),
    'nl_NL': ('Biometrische authenticatie', 'Open portemonnee', 'Voer je wachtwoord in', 'Wachtwoord', 'Ongeldig Wachtwoord', 'Ontgrendel', 'Annuleren'),
    'pl_PL': ('Uwierzytelnianie biometryczne', 'Otwórz portfel', 'Wpisz hasło', 'Hasło', 'Nieprawidłowe hasło', 'Odblokuj', 'Anuluj'),
    'pt_BR': ('Autenticação biométrica', 'Abrir Carteira', 'Por favor, digite a senha', 'Senha', 'senha inválida', 'Desbloquear', 'Cancelar'),
    'pt_PT': ('Autenticação biométrica', 'Abrir carteira', 'Por favor, introduza a palavra-passe', 'Palavra-passe', 'Palavra-passe inválida', 'Desbloquear', 'Cancelar'),
    'ro_RO': ('Autentificare biometrică', 'Deschide portofelul', 'Te rugăm să introduci parola', 'Parolă', 'Parolă nevalidă', 'Deblochează', 'Anulează'),
    'ru_RU': ('Биометрическая аутентификация', 'Открыть кошелёк', 'Введите пароль', 'Пароль', 'Неверный пароль', 'Разблокировать', 'Отмена'),
    'sk_SK': ('Biometrické overenie', 'Otvoriť peňaženku', 'Zadajte heslo', 'Heslo', 'Nesprávne heslo', 'Odomknúť', 'Zrušiť'),
    'sl_SI': ('Biometrična avtentikacija', 'Odpri denarnico', 'Prosim vnesite geslo', 'Geslo', 'Neveljavno geslo', 'Odkleni', 'Prekliči'),
    'sv_SE': ('Biometrisk autentisering', 'Öppna plånbok', 'Ange lösenord', 'Lösenord', 'Ogiltigt lösenord', 'Lås upp', 'Avbryt'),
    'tr_TR': ('Biyometrik kimlik doğrulama', 'Cüzdanı Aç', 'Lütfen şifrenizi girin', 'Şifre', 'Geçersiz Şifre', 'Kilidini Aç', 'İptal'),
    'uk_UA': ('Біометрична автентифікація', 'Відкриття гаманця', 'Будь ласка, введіть пароль', 'Пароль', 'Неправильний пароль', 'Розблокувати', 'Скасувати'),
    'vi_VN': ('Xác thực sinh trắc học', 'Mở ví', 'Vui lòng nhập mật khẩu', 'Mật khẩu.', 'Mật khẩu không đúng', 'Mở khoá', 'Huỷ bỏ'),
}


class TestTheLayout(unittest.TestCase):
    """C10 (acceptance 4: 360 dp, 150 %, every language)"""

    ROW = '''
        q.m3TextScale = %d
        window_open(); call('openZone', 498); out['got'] = {}
        for lang, words in P['languages'].items():
            call('words', json.dumps(words)); pump(60); plain = json.loads(call('layout'))
            call('refuse', words[4]); pump(60)
            out['got'][lang] = [plain, json.loads(call('layout'))]
        '''
    SCRIPT = _put(_SCENE, '    height: 800\n', '    height: 733\n')
    LIMIT = 482   # the zone, 498, less 8 above and 8 below

    def measure(self, scale, languages):
        got = run(self.ROW % scale, script=self.SCRIPT, languages=languages)['got']
        self.assertEqual(sorted(languages), sorted(got))
        return got

    def test_at_150_percent(self):
        scrolled = set()
        for lang, rows in self.measure(150, WORDS).items():
            for row, name in zip(rows, ('plain', 'with the error line')):
                with self.subTest(lang, row=name):
                    self.assertLessEqual(row['height'], self.LIMIT)
                    self.assertLessEqual(row['foot'], 498 - 8)       # «Unlock» and «Cancel» above the keyboard
                    self.assertEqual([WORDS[lang][0], False, True, True], row['label'])   # whole, inside its box
                    self.assertEqual(row['widths'][1], row['widths'][0])
                    self.assertGreaterEqual(row['button'][0], 0)     # whole in the view once scrolled to the end
                    self.assertLessEqual(row['button'][1], row['view'] + 0.5)
                    self.assertGreaterEqual(row['field'][0], 0)      # the field needs no scroll
                    self.assertLessEqual(row['field'][1], row['view'] + 0.5)
                    self.assertEqual(row['full'] > self.LIMIT, row['scrolls'])
                    if row['scrolls']:
                        scrolled.add(lang)
        self.assertIn('hy_AM', scrolled)   # the scroll is needed: the longest of the check's measurement

    def test_at_100_percent_nothing_scrolls(self):
        for lang, rows in self.measure(100, {k: WORDS[k] for k in ('en', 'el_GR', 'hy_AM')}).items():
            for row in rows:
                self.assertEqual((False, row['full']), (row['scrolls'], row['height']), lang)


class TestTheNoticeStays(unittest.TestCase):
    """U2: the keyboard opens over the window, with the real M3KeyboardFollower: what fits is not scrolled away (the notice names
    the wallet), and in a low zone the field is whole"""

    KEYBOARD = '''
        win.requestActivate(); q.m3TextScale = %d; WALLETS['one password'] = False; win.setProperty('_opendialog_startup', False)
        %s
        until(dialogs); pump(300); call('openZone', %d); pump(900)
        %s
        out['got'] = json.loads(call('inView'))
        '''
    OFF = "bio.disable(); tapped('wallet_1')"
    REFUSED = "bio.enable('another'); finger(OK); pump(50); tapped('default_wallet'); finger(OK)"
    BUTTON = "tapped('wallet_1'); finger(POPUP_CANCELLED)"

    def got(self, scale, opened, zone, then=''):
        got = run(self.KEYBOARD % (scale, opened, zone, then))['got']
        self.assertTrue(got['focus'], got)
        return got

    def test_the_wallets_name_is_seen(self):
        for name, opened in (('biometrics are off', self.OFF), ('the stored password was refused', self.REFUSED)):
            with self.subTest(name):
                got = self.got(100, opened, 498)
                self.assertGreater(got['height'], 30, got)      # two lines (a Text of rich text counts one)
                self.assertEqual((0, False), (got['notice'], got['button']), got)
                self.assertLessEqual(got['field'][1], got['view'], got)

    def test_the_field_is_whole_in_a_low_zone(self):
        for name, opened in (('without the button', self.OFF), ('with the button', self.BUTTON)):
            with self.subTest(name):
                got = self.got(150, opened, 300)
                self.assertLess(got['notice'], 0, got)          # it does not all fit: scrolled
                self.assertGreaterEqual(got['field'][0], 0, got)
                self.assertLessEqual(got['field'][1], got['view'] + 0.5, got)

    def test_the_error_line_is_seen(self):
        got = self.got(150, self.OFF, 300, "call('typePassword', 'wrong'); pump(900)")
        self.assertLess(got['notice'], 0, got)
        self.assertGreaterEqual(got['field'][0], 0, got)
        self.assertLessEqual(got['error'], got['view'] + 0.5, got)

    def test_the_field_comes_back_from_above(self):
        # the person scrolled down to the button; then the typed password is refused
        got = run(self.KEYBOARD % (150, self.BUTTON, 300, '''
        call('scrollDown'); pump(300); out['down'] = json.loads(call('inView'))
        call('typePassword', 'wrong'); pump(900)'''))
        self.assertLess(got['down']['field'][0], 0, got)        # the field is cut above
        self.assertIsNone(got['down']['error'], got)
        got = got['got']
        self.assertGreaterEqual(got['field'][0], 0, got)
        self.assertGreater(got['error'], got['field'][1], got)
        self.assertLessEqual(got['error'], got['view'] + 0.5, got)


class TestOneTap(unittest.TestCase):
    """C11: with the keyboard open one tap on the button is one prompt, and the button does not move under the finger"""

    SCREEN = r'''
    property var _pendingBiometricAuth: null
    function unlockDialogWithBiometrics(d) { app.log = app.log.concat([['finger', d === dialog, d.passwordField.text]]) }
    OpenWalletDialog { id: dialog; name: 'A'; path: '/A'; isStartup: true; Component.onCompleted: open() }
    function _screenRoot() { return dialog.contentItem }
    function _field() { return dialog.passwordField }
    function _reopen() { }
'''

    @staticmethod
    def stub(script):
        script = _put(script, "    @pyqtProperty(QObject, constant=True)\n    def fx(self): return self._fx\n", '''
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx
    walletRequiresPassword = pyqtSignal(str, str)
    walletLoaded = pyqtSignal(str, str)
    loadingChanged = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def singlePasswordEnabled(self): return True
    @pyqtProperty(bool, notify=loadingChanged)
    def loading(self): return False
''')
        return _put(script, "ctx.setContextProperty('FixedFont', 'PT Mono')", '''
class Biometrics(QObject):
    @pyqtProperty(bool, constant=True)
    def isAvailable(self): return True
    @pyqtProperty(bool, constant=True)
    def isEnabled(self): return True
biometrics = Biometrics()
ctx.setContextProperty('Biometrics', biometrics)
ctx.setContextProperty('FixedFont', 'PT Mono')''')

    @classmethod
    def setUpClass(cls):
        text = 'Biometric authentication'
        cls.rows = keyboard.run(cls.SCREEN, [
            keyboard.tap(text, 'abc', focus='pw1'), keyboard.tap(text, 'abc', focus='pw1', wait=900),
            keyboard.tap(text, 'abc', focus='pw1', pause=100), keyboard.tap(text, 'abc', focus='pw1', keyboard=False)],
            stub=cls.stub)

    def test_one_prompt_and_nothing_moves(self):
        got = [(r['log'], r['movedBy'], r['atPress']['held']) for r in self.rows]
        self.assertEqual([([['finger', True, 'abc']], 0, True)] * 3 + [([['finger', True, 'abc']], 0, False)], got, self.rows)
        self.assertEqual((False, keyboard.HEIGHT), (self.rows[0]['kbOpenAfter'], self.rows[0]['zoneAfter']))


if __name__ == '__main__':
    unittest.main()
