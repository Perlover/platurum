"""Platurum, track lnurl-pay-page (BR-676, plan v2 D1, D9, D13; acceptance 1-4): the REAL LnurlPayPage.qml in each of its
states, over the stand-in of its object (lnurl_pay_scene: what the page reads, set by the cell; pay recorded).

Scenes as the app runs them on a phone: offscreen Qt in a subprocess, the Material style, Roboto, the fixed font PT Mono
(test_qml_max_switch_swipe's scene script, as test_offer_pay_scenes runs the offer page), its stand-ins of Config (the BTC
unit, the app's look of an amount written by hand: whole bitcoins, the point, 8 digits 2-3-3) and of the wallet («Can
send» 250 000 sat, Lightning on). Expected values are literals written here by hand: the words of the offer page and of
the former LNURL window (their translation contexts), the amounts.
- L1 a Lightning address with a range: «Recipient», «Provider», «Description»; the range line; the amount field (the
  minimum in it) with «Can send» under it; no comment field (none allowed); «Pay...» and «Cancel»; no status line.
- L2 a fixed amount: «Amount to send» read-only; no field, no range, no «Can send».
- L3, L4 a comment allowed (10): the field «Message» with the characters left; over the limit: the count in red.
- L5, L6 the payment running: the progress and its sentence instead of «Pay...»; «Cancel» reads «Hide».
- L7 a failure on the page: its sentence (tone info), «Pay...» back and on; no reply block.
- L8 paid: «Payment succeeded» in green (tone success), «Done», no «Cancel», the service's reply under it.
- L9-L11 why «Pay» is off: another page pays this recipient; more than «Can send»; a wallet without Lightning.
- L12 a tap on «Pay...»: one pay with the amount the field holds.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .lnurl_pay_scene import with_stub
from .test_qml_max_switch_swipe import _SCRIPT
from .test_qml_keyboard_tap import M3, ROOT

T_REQUESTING = 'Requesting an invoice from the recipient…'
T_PAYING = 'Paying…'
T_ELSEWHERE = 'A payment to this recipient is still in progress.'
T_OVER = 'This is more than you can send over Lightning right now.'
T_NOLN = 'Lightning is not available for this wallet.'
T_FAILED = 'Route refused (cell)'

NAMES = ['lnurlRecipient', 'lnurlProvider', 'lnurlDescription', 'lnurlAmount', 'lnurlRange', 'lnurlAmountField',
         'amountLimitSend', 'lnurlComment', 'lnurlStatus', 'lnurlReply', 'lnurlProgress', 'lnurlProgressText',
         'lnurlPay', 'lnurlCancel']

_SCENE = r'''
ApplicationWindow {
    id: app
    width: 412
    height: 860
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: zone
    Item { id: zone; anchors.fill: parent; property string state: ''; property bool held: false }
    function handleAuthRequired(obj, method, message) { }

    LnurlPayPage { id: page; anchors.fill: parent }

    function _all(item, pred, acc) {
        if (!item)
            return acc
        if (pred(item))
            acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _all(kids[i], pred, acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _all(item.contentItem, pred, acc)
        return acc
    }
    function _named(name) {
        var l = _all(app.contentItem.parent, function(x) { return x.objectName === name }, [])
        return l.length ? l[0] : null
    }
    function _shown(item) {
        for (var p = item; p; p = p.parent)
            if (!p.visible)
                return false
        return true
    }
    function click(name) { _named(name).clicked() }
    function state() {
        var r = {}
        var names = %NAMES%
        for (var i = 0; i < names.length; i++) {
            var it = _named(names[i])
            r[names[i]] = it === null ? null : {
                shown: _shown(it), text: it.text === undefined ? '' : '' + it.text, enabled: it.enabled,
                read: it.text === undefined ? '' : ('' + it.text).replace(/<[^>]*>/g, '').replace(/&nbsp;|\s|[\u2066-\u2069]/g, ''),
                label: it.label === undefined ? '' : '' + it.label,
                supporting: it.supportingText === undefined ? '' : it.supportingText,
                error: it.errorText === undefined ? '' : it.errorText,
                tone: it.tone === undefined ? '' : it.tone }
        }
        return JSON.stringify(r)
    }
}
'''

_TAIL = r'''
stub = STUBS[0]
results = []
for step in args['steps']:
    del CALLS[:]
    if 'set' in step:
        stub.set(step['set'])
    for _ in range(30):
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
    if 'click' in step:
        w.click(step['click'])
    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.4:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
    r = json.loads(w.state())
    r['calls'] = [list(x) for x in CALLS if x[0] == 'pay']
    results.append(r)
print('JSON ' + json.dumps({'results': results}), flush=True)
os._exit(0)
'''

_STAND_INS = (
    # the wallet: Lightning on, «Can send» 250 000 sat, the signal the page listens to
    ('    @pyqtProperty(QEAmount, constant=True)\n    def lightningCanSend(self): return QEAmount(parent=self)',
     '    balanceChanged = pyqtSignal()\n'
     '    @pyqtProperty(bool, constant=True)\n    def isLightning(self): return True\n'
     '    @pyqtProperty(QEAmount, constant=True)\n'
     '    def lightningCanSend(self): return QEAmount(amount_sat=250000, parent=self)'),
    ("    @pyqtSlot('QVariant', result=str)\n    def satsToUnits(self, v): return ''",
     "    @pyqtSlot('QVariant', result=str)\n    def satsToUnits(self, v): return ''\n"
     "    thousandsSeparatorChanged = pyqtSignal()"),
    # the fiat object: the two signals the page listens to (no rate: no fiat line)
    ('class Fx(QObject):\n',
     'class Fx(QObject):\n    enabledUpdated = pyqtSignal()\n    quotesUpdated = pyqtSignal()\n'),
)


# the scene's translator knows no plural forms: it is given English's form of many, as the app's catalog has it
PLURAL = ['LnurlPayRequestDialog', '%1 character remaining', '%1 characters remaining']


def run(steps):
    script = _SCRIPT
    for old, new in _STAND_INS:
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    script = with_stub(script[:script.index('results = []')]) + _TAIL
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(_SCENE.replace('%NAMES%', json.dumps(NAMES)))
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': 100, 'phone': 1.0, 'ru': [PLURAL], 'steps': steps}
        proc = subprocess.run([sys.executable, '-c', script, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=600, cwd=ROOT)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    print('LNURL-PAY-SCENES', json.dumps(out['results']))
    return out['results'], proc.stderr


def shown(r, name):
    return r[name]['shown']


REPLY = {'kind': 'message', 'domain': 'coffee.example', 'text': 'Thanks (cell)', 'description': '', 'qr': True}


class TestLnurlPayPage(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r, cls.stderr = run([
            {'set': dict(canPay=True)},                                                                         # L1
            {'set': dict(hasFixedAmount=True, fixedSat=900, minSat=900, maxSat=900)},                           # L2
            {'set': dict(hasFixedAmount=False, minSat=1, maxSat=100000, commentAllowed=10, commentLength=3)},   # L3
            {'set': dict(commentLength=12, commentValid=False, canPay=False)},                                  # L4
            {'set': dict(commentLength=0, commentValid=True, commentAllowed=0, state='requesting')},            # L5
            {'set': dict(state='paying')},                                                                      # L6
            {'set': dict(state='done', outcomeText=T_FAILED, canPay=True)},                                     # L7
            {'set': dict(paid=True, outcomeText='Payment succeeded', canPay=False, successAction=REPLY)},       # L8
            {'set': dict(paid=False, state='edit', outcomeText='', successAction={}, busyElsewhere=True)},      # L9
            {'set': dict(busyElsewhere=False, overCanSend=True)},                                               # L10
            {'set': dict(overCanSend=False, noLightningText=T_NOLN)},                                           # L11
            {'set': dict(noLightningText='', canPay=True), 'click': 'lnurlPay'},                                # L12
        ])

    def test_l1_an_address_with_a_range(self):
        r = self.r[0]
        self.assertEqual([('Recipient', 'pay@coffee.example'), ('Provider', 'pay.cb.example'), ('Description', 'coffee')],
                         [(r[n]['label'], r[n]['text']) for n in ('lnurlRecipient', 'lnurlProvider', 'lnurlDescription')])
        self.assertEqual('Amountmustbebetween0.00000001and0.00100000BTC', r['lnurlRange']['read'])
        # (read: without the field's groups of digits)
        self.assertEqual(('0.00000001', True, True, False), (r['lnurlAmountField']['read'], shown(r, 'lnurlAmountField'),
                                                              shown(r, 'amountLimitSend'), shown(r, 'lnurlAmount')))
        self.assertTrue(r['amountLimitSend']['text'].startswith('Can send: '), r['amountLimitSend'])
        self.assertEqual((False, False, False, False), (shown(r, 'lnurlComment'), shown(r, 'lnurlStatus'),
                                                        shown(r, 'lnurlProgress'), shown(r, 'lnurlReply')))
        self.assertEqual((True, True, 'Pay...', 'Cancel'), (shown(r, 'lnurlPay'), r['lnurlPay']['enabled'],
                                                            r['lnurlPay']['text'], r['lnurlCancel']['text']))

    def test_l2_a_fixed_amount(self):
        r = self.r[1]
        self.assertEqual(('Amount to send', '0.00000900BTC'), (r['lnurlAmount']['label'], r['lnurlAmount']['read']))
        self.assertEqual((True, False, False, False), (shown(r, 'lnurlAmount'), shown(r, 'lnurlAmountField'),
                                                       shown(r, 'lnurlRange'), shown(r, 'amountLimitSend')))

    def test_l3_l4_the_comment(self):
        ok, over = self.r[2], self.r[3]
        self.assertEqual((True, 'Message', '7 characters remaining', ''),
                         (shown(ok, 'lnurlComment'), ok['lnurlComment']['label'], ok['lnurlComment']['supporting'],
                          ok['lnurlComment']['error']))
        self.assertEqual(('', '0 characters remaining', False), (over['lnurlComment']['supporting'],
                                                                 over['lnurlComment']['error'], over['lnurlPay']['enabled']))

    def test_l5_l6_running(self):
        got = [(shown(r, 'lnurlProgress'), r['lnurlProgressText']['text'], shown(r, 'lnurlPay'), r['lnurlCancel']['text'])
               for r in self.r[4:6]]
        self.assertEqual([(True, T_REQUESTING, False, 'Hide'), (True, T_PAYING, False, 'Hide')], got)

    def test_l7_a_failure_on_the_page(self):
        r = self.r[6]
        self.assertEqual((True, T_FAILED, 'info', True, 'Pay...', True, False),
                         (shown(r, 'lnurlStatus'), r['lnurlStatus']['text'], r['lnurlStatus']['tone'], shown(r, 'lnurlPay'),
                          r['lnurlPay']['text'], r['lnurlPay']['enabled'], shown(r, 'lnurlReply')))

    def test_l8_paid_with_the_reply(self):
        r = self.r[7]
        self.assertEqual(('Payment succeeded', 'success', 'Done', True, False, True),
                         (r['lnurlStatus']['text'], r['lnurlStatus']['tone'], r['lnurlPay']['text'],
                          r['lnurlPay']['enabled'], shown(r, 'lnurlCancel'), shown(r, 'lnurlReply')))

    def test_l9_l11_why_pay_is_off(self):
        self.assertEqual([(T_ELSEWHERE, False), (T_OVER, False), (T_NOLN, False)],
                         [(r['lnurlStatus']['text'], r['lnurlPay']['enabled']) for r in self.r[8:11]])

    def test_l12_a_tap_pays_once(self):
        self.assertEqual([['pay', 1]], self.r[11]['calls'])

    def test_no_qml_message_of_the_page(self):
        # BR-592's rule for the page: nothing of its own in the QML log while its field and object work
        self.assertEqual([], [x for x in self.stderr.splitlines() if 'LnurlPayPage.qml' in x])
