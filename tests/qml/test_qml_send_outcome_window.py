"""BR-665 (track send-outcome, plan v2 D2 + E3 of its first check): the REAL payment window (ConfirmTxDialog.qml) that
shows the outcome of the payment it sends — the owner's variant (б): after «Pay...» the window stays, the button cannot be
pressed again while the payment is being sent, the green line «Transaction sent» and «Close» when it was sent; after a
refusal «Pay...» again (the same signed transaction: the fee and the options stay locked).

Behaviour: the confirmation scene of test_qml_fiat_show (offscreen Qt in a subprocess, Material style, a 360 dp window,
the REAL ConfirmTxDialog over the stand-in finalizer built on the real TxFeeSlider), the stand-in given the finalizer's
outcome API as QETxFinalizer has it (sendState with its signal, outcomeShown, releaseNotice — counted): the cell sets
the state the real finalizer would reach (test_qml_send_outcome measures the real one). The window is opened as
PaymentFlow.payOnchain opens it for a wallet that signs alone (showsOutcome) and, for the contrast, as before (sweep).
Steps are real mouse clicks at the centre of the button (QtTest) and calls of the scene. What a cell reads: the button's
text, icon, enabled and place, the green line (shown, its text, its colour against M3Theme's successContainer), whether
the fee picker, the label field and the options can be used, `sendRequested` / `accepted` / `rejected` counts, the
window open, the finalizer's outcomeShown and releaseNotice count.
Also the REAL MessageDialog of main.qml's payment confirmation, tapped outside (C15: a rejection, so authCancel); and
the REAL two-factor code window (OtpDialog.qml) made and wired as PaymentFlow.onOtpRequested makes it (rejected →
Daemon.currentWallet.cancelOtp()) over a stand-in wallet recording submitOtp / cancelOtp (review 1 B-P3): once the code
is typed (the field sends it at six digits: the dialog waits) nothing closes it — the Back key as main.qml takes it
(its onClosing branch for an open dialog, cut from main.qml: linter in that part, nothing asserted on that text), the
Escape key and a tap outside (the popup's close policy), Cancel (a real tap) —, no rejection, no cancelOtp; the server's
answer closes it as accepted. Before a code is typed the same Back closes it and cancels the signing (the contrast).
Linter (reads product QML files as text): TestPaymentFlowWiringLinter — PaymentFlow.payOnchain's wiring and no «Payment
sent.» in components_m3.
Expected values: literals written here (the English texts «Pay...», «Close», «Transaction sent», the counts, the states).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from .test_qml_fiat_show import _DRIVER, _HEAD, _json, M3, CCY, QUOTE, SATS, LIFE, TYPED, TYPED_SATS, ROOT

_MARK = '    def extraFee(self): return self._extraFee\n'
assert _DRIVER.count(_MARK) == 1, 'the driver of test_qml_fiat_show changed'
_OUTCOME = r'''
    sendStateChanged = pyqtSignal()
    @pyqtProperty(str, notify=sendStateChanged)
    def sendState(self): return getattr(self, '_ss', '')
    @pyqtSlot(str)
    def setSendState(self, s):
        self._ss = s
        self.sendStateChanged.emit()
    outcomeShownChanged = pyqtSignal()
    @pyqtProperty(bool, notify=outcomeShownChanged)
    def outcomeShown(self): return getattr(self, '_os', False)
    @outcomeShown.setter
    def outcomeShown(self, v):
        self._os = v
        self.outcomeShownChanged.emit()
    @pyqtSlot()
    def releaseNotice(self): self._released = getattr(self, '_released', 0) + 1
    @pyqtSlot(result=int)
    def releasedCount(self): return getattr(self, '_released', 0)
'''
DRIVER = _DRIVER.replace(_MARK, _MARK + _OUTCOME)


def _run(scene, script):
    tmp = tempfile.mkdtemp(prefix='send-outcome-')
    try:
        a = dict(m3=M3, scene=scene, tmp=tmp, ccy=CCY, quote=QUOTE, sats=SATS, life=LIFE, place='script', typed=TYPED,
                 typedSats=TYPED_SATS, script=script)
        path = os.path.join(tmp, 'args.json')
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(a, fh)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material', QT_SCALE_FACTOR='1')
        proc = subprocess.run([sys.executable, '-c', DRIVER, ROOT, path], capture_output=True, text=True, env=env,
                              timeout=600, cwd=ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return _json(proc)


_TAIL = r'''
    property int requested: 0
    property int accepts: 0
    property int rejects: 0
    Connections {
        target: target
        ignoreUnknownSignals: true
        function onSendRequested() { app.requested += 1 }
        function onAccepted() { app.accepts += 1 }
        function onRejected() { app.rejects += 1 }
    }
    Component.onCompleted: target.open()
    function find(item, test) {
        if (!item)
            return null
        if (test(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = find(kids[i], test)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return find(item.contentItem, test)
        return null
    }
    function byName(name) { return find(target.contentItem, function(it) { return it.objectName === name }) }
    function button() {
        return find(byName('confirmTxSendBar'), function(it) { return it.variant === 'filled' })
    }
    function feePicker() {
        return find(target.contentItem, function(it) { return it.finalizer !== undefined && it.finalizer === theFinalizer
                                                              && it !== target })
    }
    function options() {
        return find(target.contentItem, function(it) { return it.headline === 'Options' })
    }
    function headerClose() {
        return find(target.header, function(it) { return it.iconName === 'close' && it.clicked !== undefined })
    }
    function pointOf(name) {
        var it = name === 'send' ? button() : name === 'x' ? headerClose() : errorOk
        var p = it.mapToItem(null, it.width / 2, it.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    function setState(s) { theFinalizer.setSendState(s) }
    function closeWindow() { target.close() }
    function noop() { }
    property int errorClicks: 0
    M3Dialog {
        id: errorBox
        title: 'Error'
        text: 'refused by the server'
        buttons: [ M3Button { id: errorOk; text: 'Ok'; onClicked: { app.errorClicks += 1; errorBox.close() } } ]
    }
    function openError() { errorBox.open() }
    function measure() {
        var b = button()
        var line = byName('confirmTxSent')
        var lineText = line ? find(line, function(it) { return it.text === 'Transaction sent' }) : null
        var p = b.mapToItem(null, 0, 0)
        var label = byName('confirmTxLabelField')
        var fee = feePicker()
        var opts = options()
        return JSON.stringify({
            text: b.text, icon: b.iconName, enabled: b.enabled, y: Math.round(p.y),
            sent: !!line && shown(line), sentText: lineText ? lineText.text : null,
            sentGreen: !!line && Qt.colorEqual(line.color, m3.successContainer),
            feeEnabled: fee ? fee.enabled : null, labelEnabled: label ? label.enabled : null,
            optionsEnabled: opts ? opts.enabled : null,
            open: target.opened, requested: app.requested, accepts: app.accepts, rejects: app.rejects,
            outcomeShown: theFinalizer.outcomeShown, released: theFinalizer.releasedCount(),
            errorClicks: app.errorClicks })
    }
}
'''

_SCENE_OUTCOME = _HEAD + r'''
    ConfirmTxDialog { id: target; finalizer: theFinalizer; satoshis: theAmount
                      labelShown: true; labelDefault: 'Order 42'; showsOutcome: true }
''' + _TAIL

_SCENE_BEFORE = _HEAD + r'''
    ConfirmTxDialog { id: target; finalizer: theFinalizer; satoshis: theAmount
                      labelShown: true; labelDefault: 'Order 42' }
''' + _TAIL


def _steps(out):
    return {s['name']: s['state'] for s in out['steps']}


def _pick(state, *keys):
    return tuple(state[k] for k in keys)


class TestTheWindowStays(unittest.TestCase):
    """«Pay...» → sending (no second press) → sent («Close», the green line) → «Close» closes"""

    @classmethod
    def setUpClass(cls):
        cls.out = _run(_SCENE_OUTCOME, [
            ['measure', 'opened'],
            ['click', 'send'], ['measure', 'pressed'],
            ['call', 'setState', 'sending'], ['click', 'send'], ['measure', 'sending'],
            ['call', 'setState', 'sent'], ['measure', 'sent'],
            ['click', 'send'], ['measure', 'closed']])
        cls.s = _steps(cls.out)

    def test_opened_pay_enabled_finalizer_told(self):
        self.assertEqual(('Pay...', 'send', True, False, True, True, True, True),
                         _pick(self.s['opened'], 'text', 'icon', 'enabled', 'sent', 'outcomeShown', 'feeEnabled',
                               'labelEnabled', 'optionsEnabled'))

    def test_the_press_asks_to_send_and_the_window_stays(self):
        self.assertEqual((1, 0, 0, True), _pick(self.s['pressed'], 'requested', 'accepts', 'rejects', 'open'))

    def test_while_sending_no_second_press_and_nothing_editable(self):
        self.assertEqual(('Pay...', False, 1, False, False, False, False, True),
                         _pick(self.s['sending'], 'text', 'enabled', 'requested', 'sent', 'feeEnabled', 'labelEnabled',
                               'optionsEnabled', 'open'))

    def test_sent_close_and_the_green_line(self):
        self.assertEqual(('Close', '', True, True, 'Transaction sent', True, False, False),
                         _pick(self.s['sent'], 'text', 'icon', 'enabled', 'sent', 'sentText', 'sentGreen', 'feeEnabled',
                               'labelEnabled'))

    def test_the_button_does_not_move(self):
        self.assertEqual({self.s['opened']['y']}, {self.s[k]['y'] for k in ('pressed', 'sending', 'sent')})

    def test_close_closes(self):
        self.assertEqual((False, 1, 1, 0, 0), _pick(self.s['closed'], 'open', 'requested', 'rejects', 'accepts',
                                                    'released'))

    def test_the_window_says_nothing(self):
        self.assertEqual([], [m for m in self.out['messages'] if 'ConfirmTxDialog.qml' in m])


class TestAfterARefusal(unittest.TestCase):
    """'failed': «Pay...» again (the same signed tx), the fee, the options and the label locked (E3); the error dialog
    over the window takes the click"""

    @classmethod
    def setUpClass(cls):
        cls.out = _run(_SCENE_OUTCOME, [
            ['click', 'send'], ['call', 'setState', 'sending'], ['call', 'setState', 'failed'],
            ['call', 'openError'], ['click', 'error'], ['measure', 'error'], ['call', 'noop'],
            ['measure', 'failed'], ['click', 'send'], ['measure', 'retried']])
        cls.s = _steps(cls.out)

    def test_the_error_dialog_takes_the_click(self):
        self.assertEqual((1, 1), _pick(self.s['error'], 'errorClicks', 'requested'))

    def test_failed_pay_again_nothing_else(self):
        self.assertEqual(('Pay...', True, False, False, False, False, True),
                         _pick(self.s['failed'], 'text', 'enabled', 'sent', 'feeEnabled', 'labelEnabled',
                               'optionsEnabled', 'open'))

    def test_the_retry_asks_to_send(self):
        self.assertEqual((2, 0), _pick(self.s['retried'], 'requested', 'accepts'))


class TestClosedWhileSending(unittest.TestCase):

    def test_closed_while_sending_releases_the_notice(self):
        out = _run(_SCENE_OUTCOME, [['click', 'send'], ['call', 'setState', 'sending'], ['call', 'closeWindow'],
                                    ['measure', 'closed']])
        self.assertEqual((False, 1, 1), _pick(_steps(out)['closed'], 'open', 'released', 'rejects'))

    def test_the_x_while_sending_releases_the_notice(self):
        out = _run(_SCENE_OUTCOME, [['click', 'send'], ['call', 'setState', 'sending'], ['click', 'x'],
                                    ['measure', 'closed']])
        self.assertEqual((False, 1, 1), _pick(_steps(out)['closed'], 'open', 'released', 'rejects'))

    def test_the_x_when_sent_releases_nothing(self):
        out = _run(_SCENE_OUTCOME, [['click', 'send'], ['call', 'setState', 'sending'], ['call', 'setState', 'sent'],
                                    ['click', 'x'], ['measure', 'closed']])
        self.assertEqual((False, 0, 1), _pick(_steps(out)['closed'], 'open', 'released', 'rejects'))


class TestOtherWindowsAsBefore(unittest.TestCase):
    """without showsOutcome (sweep, channel opening, a payment of a wallet that cannot sign alone): «Pay...» accepts and
    closes, the finalizer is never told to show the outcome"""

    def test_pay_accepts_and_closes(self):
        out = _run(_SCENE_BEFORE, [['measure', 'opened'], ['click', 'send'], ['measure', 'pressed']])
        s = _steps(out)
        self.assertEqual(('Pay...', True, False), _pick(s['opened'], 'text', 'enabled', 'outcomeShown'))
        self.assertEqual((False, 1, 0, False), _pick(s['pressed'], 'open', 'accepts', 'requested', 'outcomeShown'))


class TestPaymentFlowWiringLinter(unittest.TestCase):
    """linter (reads product QML files as text; not behaviour coverage — the device's is S6 s6.outcome / s6.no_modal):
    PaymentFlow.payOnchain opens the window in the outcome mode only for a wallet that signs alone, decided before the
    window is made; the page leaves on the finalizer's success; the factory's onFinished destroys only the other windows;
    a 2FA code window closed early cancels the signing; no «Payment sent.» left in the Material 3 GUI"""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(M3, 'PaymentFlow.qml'), encoding='utf-8') as f:
            cls.flow = f.read()
        body = cls.flow[cls.flow.index('    function payOnchain(invoicedialog, invoice) {'):]
        cls.body = body[:body.index('\n    }\n')]

    def test_the_mode_is_decided_before_the_window(self):
        decided = self.body.index('var canComplete = !Daemon.currentWallet.isWatchOnly '
                                  '&& Daemon.currentWallet.canSignWithoutCosigner')
        self.assertLess(decided, self.body.index('confirmPaymentDialog.createObject('))
        self.assertIn('showsOutcome: canComplete', self.body)

    def test_the_page_leaves_on_success(self):
        handler = self.body[self.body.index('dialog.finalizer.sendSucceeded.connect(function(txid) {'):]
        self.assertIn('invoicedialog.close()', handler[:handler.index('\n        })\n')])

    def test_on_finished_destroys_only_the_other_windows(self):
        factory = self.flow[self.flow.index('id: confirmPaymentDialog'):]
        finished = factory[factory.index('onFinished: (signed, saved, complete) => {'):factory.index('onSignError:')]
        self.assertIn('} else if (!_confirmPaymentDialog.showsOutcome) {\n                        '
                      '_confirmPaymentDialog.destroy()', finished)
        self.assertEqual(2, finished.count('_confirmPaymentDialog.destroy()'))

    def test_a_code_window_closed_early_cancels_the_signing(self):
        handler = self.flow[self.flow.index('function onOtpRequested() {'):]
        handler = handler[:handler.index('\n        }\n')]
        self.assertIn('dialog.rejected.connect(function() {\n                Daemon.currentWallet.cancelOtp()', handler)

    def test_no_payment_sent_dialog_left(self):
        found = []
        for root, _dirs, files in os.walk(M3):
            for name in files:
                if name.endswith('.qml'):
                    with open(os.path.join(root, name), encoding='utf-8') as f:
                        if "'Payment sent.'" in f.read():
                            found.append(name)
        self.assertEqual([], found)


_SCENE_AUTH = _HEAD + r'''
    // main.qml handleAuthConfirmationOnly: the REAL MessageDialog, yesno, rejected → authCancel (counted here)
    property int cancels: 0
    property int proceeds: 0
    MessageDialog {
        id: target
        title: 'Sign and send on-chain transaction?'
        yesno: true
        onAccepted: app.proceeds += 1
        onRejected: app.cancels += 1
    }
    Component.onCompleted: target.open()
    function pointOf(name) { return JSON.stringify([12, app.height - 12]) }   // the scrim, far from the dialog
    function noop() { }
    function measure() { return JSON.stringify({ open: target.opened, cancels: app.cancels, proceeds: app.proceeds }) }
}
'''


class TestTheScrimCancelsTheAuthentication(unittest.TestCase):
    """C15 (plan v2, check v1 «needs a run»): the payment's confirmation «Sign and send on-chain transaction?» (no payment
    authentication set) closed by a tap on the scrim is a rejection — main.qml then calls authCancel, and the payment
    window goes back to «Pay...» (test_qml_send_outcome C11)"""

    def test_a_tap_outside_rejects(self):
        out = _run(_SCENE_AUTH, [['measure', 'opened'], ['click', 'scrim'], ['call', 'noop'], ['measure', 'tapped']])
        s = _steps(out)
        self.assertEqual(({'open': True, 'cancels': 0, 'proceeds': 0}, {'open': False, 'cancels': 1, 'proceeds': 0}),
                         (s['opened'], s['tapped']))


# review 1 B-P3: the stand-in wallet of the code window (what OtpDialog and PaymentFlow call on Daemon.currentWallet:
# submitOtp, cancelOtp; its answers otpSuccess / otpFailed), and the Escape key
_WALLET_MARK = 'class Wallet(QObject):\n'
_RETURN_MARK = "                elif op == 'return':\n"
assert DRIVER.count(_WALLET_MARK) == 1 and DRIVER.count(_RETURN_MARK) == 1, 'the driver of test_qml_fiat_show changed'
OTP_DRIVER = DRIVER.replace(_WALLET_MARK, _WALLET_MARK + r"""    otpSuccess = pyqtSignal()
    otpFailed = pyqtSignal([str, str], arguments=['code', 'message'])
    _submitted, _cancels = [], [0]
    @pyqtSlot(str)
    def submitOtp(self, otp): self._submitted.append(otp)
    @pyqtSlot()
    def cancelOtp(self): self._cancels[0] += 1
    @pyqtSlot()
    def codeAccepted(self): self.otpSuccess.emit()
    @pyqtSlot(result='QVariantList')
    def submitted(self): return list(self._submitted)
    @pyqtSlot(result=int)
    def cancels(self): return self._cancels[0]
""").replace(_RETURN_MARK, "                elif op == 'escape':\n"
                           "                    QTest.keyClick(w, Qt.Key.Key_Escape); settle(0.4)\n" + _RETURN_MARK)


def _back_from_main_qml():
    """linter part: main.qml's onClosing, its branch for an open dialog, as text (the Back key's rule: the dialog on top
    closes by doClose() only when it allows it)"""
    with open(os.path.join(M3, 'main.qml'), encoding='utf-8') as f:
        main = f.read()
    start = main.index('        if (activeDialogs.length > 0) {', main.index('    onClosing: (close) => {'))
    return main[start:main.index('\n        }\n', start) + 10]


_SCENE_OTP = _HEAD + r"""
    // PaymentFlow's code window: its Component (OtpDialog { onClosed: destroy() }) and onOtpRequested's wiring
    Component { id: otpDialog; OtpDialog { onClosed: destroy() } }
    property var dlg: null
    property int accepts: 0
    property int rejects: 0
    function openOtp() {
        var dialog = otpDialog.createObject(app)
        dialog.rejected.connect(function() {
            Daemon.currentWallet.cancelOtp()
        })
        dialog.accepted.connect(function() { app.accepts += 1 })
        dialog.rejected.connect(function() { app.rejects += 1 })
        dlg = dialog
        dialog.open()
    }
    // the Back key: main.qml's onClosing for an open dialog
    function back() {
        var close = { accepted: true }
%BACK%
    }
    function codeAccepted() { Daemon.currentWallet.codeAccepted() }
    function find(item, test) {
        if (!item)
            return null
        if (test(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = find(kids[i], test)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return find(item.contentItem, test)
        return null
    }
    function pointOf(name) {
        if (name === 'scrim' || !dlg)   // far from the dialog (or the dialog already gone: a tap on nothing)
            return JSON.stringify([12, app.height - 12])
        var it = name === 'field'
            ? find(dlg.contentItem, function(x) { return x.echoMode === TextInput.Password && x.maximumLength === 6 })
            : find(dlg.footer, function(x) { return x.text === 'Cancel' && x.clicked !== undefined })
        var p = it.mapToItem(null, it.width / 2, it.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    function measure() {
        var w = Daemon.currentWallet
        return JSON.stringify({ open: dlg ? dlg.opened : false, waiting: dlg ? dlg._waiting : null,
                                accepts: app.accepts, rejects: app.rejects, submitted: w.submitted(),
                                cancelOtp: w.cancels(), dialogs: app.activeDialogs.length })
    }
}
"""


def _run_otp(script):
    scene = _SCENE_OTP.replace('%BACK%', _back_from_main_qml())
    tmp = tempfile.mkdtemp(prefix='send-outcome-otp-')
    try:
        a = dict(m3=M3, scene=scene, tmp=tmp, ccy=CCY, quote=QUOTE, sats=SATS, life=LIFE, place='script', typed=TYPED,
                 typedSats=TYPED_SATS, script=script)
        path = os.path.join(tmp, 'args.json')
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(a, fh)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material', QT_SCALE_FACTOR='1')
        proc = subprocess.run([sys.executable, '-c', OTP_DRIVER, ROOT, path], capture_output=True, text=True, env=env,
                              timeout=600, cwd=ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return _json(proc)


class TestTheCodeWindowWhileSending(unittest.TestCase):
    """review 1 B-P3 (plan v2 E5 path 12): the code typed — the payment goes on (the server co-signs, the wallet
    broadcasts) and its window waits for the outcome: the code window cannot be closed, so it never tells PaymentFlow
    «cancelled» for a payment still being made"""

    @classmethod
    def setUpClass(cls):
        cls.out = _run_otp([
            ['call', 'openOtp'], ['measure', 'opened'],
            ['click', 'field'], ['type', '123456'], ['measure', 'waiting'],
            ['call', 'back'], ['measure', 'back'],
            ['escape'], ['measure', 'escape'],
            ['click', 'scrim'], ['measure', 'outside'],
            ['click', 'cancel'], ['measure', 'cancel'],
            ['call', 'codeAccepted'], ['measure', 'accepted']])
        cls.s = _steps(cls.out)

    def test_the_code_sent_the_dialog_waits(self):
        self.assertEqual((True, True, ['123456'], 1), _pick(self.s['waiting'], 'open', 'waiting', 'submitted', 'dialogs'))

    def test_nothing_closes_it_nothing_cancelled(self):
        self.assertEqual({k: (True, True, 0, 0) for k in ('back', 'escape', 'outside', 'cancel')},
                         {k: _pick(self.s[k], 'open', 'waiting', 'rejects', 'cancelOtp')
                          for k in ('back', 'escape', 'outside', 'cancel')})

    def test_the_answer_closes_it_as_accepted(self):
        self.assertEqual((False, 1, 0, 0, ['123456']),
                         _pick(self.s['accepted'], 'open', 'accepts', 'rejects', 'cancelOtp', 'submitted'))

    def test_before_the_code_back_closes_it_and_cancels(self):
        s = _steps(_run_otp([['call', 'openOtp'], ['measure', 'opened'], ['call', 'back'], ['measure', 'back']]))
        self.assertEqual(((True, False, 1), (False, 1, 1, [])),
                         (_pick(s['opened'], 'open', 'waiting', 'dialogs'),
                          _pick(s['back'], 'open', 'rejects', 'cancelOtp', 'submitted')))
