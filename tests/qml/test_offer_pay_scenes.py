"""Platurum, track bolt12-offer (BR-616, plan v2 Р4, Р5, Р8; acceptance 2, 4, 5): the REAL OfferPayPage.qml in each of
its states, over the stand-in of its object (offer_pay_scene: what the page reads, set by the cell; pay / answerConsent
recorded).

Scenes as the app runs them on a phone: offscreen Qt in a subprocess, the Material style, Roboto, the fixed font PT Mono
(test_qml_max_switch_swipe's scene script, as test_qml_amounts_never_cut loads the fonts), its stand-ins of Config (the
BTC unit; formatMilliSats written here by hand: the amount in BTC with 11 decimals) and of the wallet («Can send»
250 000 sat, Lightning on). Expected values are literals written here by hand: the texts of plan v2 Г, the amounts, the
date of the offer's expiry (2030-01-01 12:00 UTC: the same day in any time zone within 11 hours).
- P1 an offer with an amount: its amount read-only (no field), «Issued by», the description, «Valid until»; no quantity.
- P2 an offer without one and with a maximum quantity: the amount field with «Can send» under it, the quantity with
  «At most 5», the total; no «Issued by», no «Valid until» (the offer has neither).
- P3 a quantity not allowed: its error line.
- P4 / P5 the payment running: the button gives way to the progress and its sentence; «Cancel» reads «Hide».
- P6 a failure: its sentence, «Pay...» back, the notice's tone info. P7 paid: «Payment succeeded» in green (tone success:
  BR-655), «Done», no «Cancel».
- P8 another page pays this offer: its sentence, «Pay...» off. P9 more than «Can send»: its sentence. Both in the place
  above «Pay...» (BR-680), the status line hidden; only the page's mapping flag -> text -> button (the flags against
  canPay: test_offer_pay_object, test_offer_pay_real_page).
- P10 a failure whose words look like markup: drawn as its characters (BR-681). P11 the authentication asked: the button
  reads «Cancel»; P12 the invoice requested: «Hide» (track offer-parity, E7).
- Q1-Q5 the question about a direct connection: «Connect» and «Cancel» (filled: the default), the sentence about the IP
  address; withdrawn (the invoice came first) — closed, no answer; Cancel — "no"; Connect — "yes"; closed by back —
  "no".
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .offer_pay_scene import with_stub
from .test_qml_max_switch_swipe import _SCRIPT
from .test_qml_keyboard_tap import M3, ROOT

T_REQUESTING = 'Requesting an invoice from the recipient…'
T_PAYING = 'Paying…'
T_UNAVAILABLE = 'The recipient is unavailable right now or cannot receive this amount. Try again later.'
T_ELSEWHERE = 'A payment to this recipient is still in progress.'
T_OVER = 'This is more than you can send over Lightning right now.'
EXPIRY = 1893499200   # 2030-01-01 12:00:00 UTC

NAMES = ['offerIssuer', 'offerDescription', 'offerValidUntil', 'offerAmount', 'offerAmountField', 'amountLimitSend',
         'offerQuantity', 'offerTotal', 'offerNote', 'offerStatus', 'offerProgress', 'offerProgressText', 'offerPay',
         'offerCancel', 'paySlot', 'payReason', 'payAmountLabel', 'payAmount']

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

    OfferPayPage { id: page; anchors.fill: parent }
    Text { id: plain; visible: false; textFormat: Text.PlainText; wrapMode: Text.Wrap }   // (P10: the reference)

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
    // the question is a Popup: found by the page's own handle (a Popup is no Item of the tree), its buttons inside it
    function _question() { return page._question }
    function _inQuestion(name) {
        var q = _question()
        var l = q ? _all(q.contentItem.parent, function(x) { return x.objectName === name }, []) : []
        return l.length ? l[0] : null
    }
    function click(name) { (_inQuestion(name) || _named(name)).clicked() }
    function closeQuestion() { _question().close() }
    // how the text of `name` is drawn, and the same characters drawn as plain text in the same font and box
    function drawn(name) {
        var text = _named(name).text
        var t = _all(_named(name), function(x) { return x.lineCount !== undefined && x.text === text }, [])[0]
        plain.font = t.font
        plain.width = t.width
        plain.text = text
        return JSON.stringify({ lines: t.lineCount, width: t.contentWidth, plainLines: plain.lineCount,
                                plainWidth: plain.contentWidth })
    }
    function state() {
        var r = {}
        var names = %NAMES%
        for (var i = 0; i < names.length; i++) {
            var it = _named(names[i])
            r[names[i]] = it === null ? null : {
                shown: _shown(it), enabled: it.enabled,
                text: it.unitText !== undefined ? it.amountText + '\u00a0' + it.unitText : it.text === undefined ? '' : '' + it.text,
                // what is read: the text without its markup and its spaces (an amount drawn by m3.satsMarkupLine)
                read: it.text === undefined ? '' : ('' + it.text).replace(/<[^>]*>/g, '').replace(/&nbsp;|\s|[\u2066-\u2069]/g, ''),
                supporting: it.supportingText === undefined ? '' : it.supportingText,
                error: it.errorText === undefined ? '' : it.errorText,
                variant: it.variant === undefined ? '' : it.variant,
                // BR-655: the tone of a notice (M3InfoText) and the colour its container is drawn in
                tone: it.tone === undefined ? '' : it.tone,
                bg: it.backgroundColor === undefined ? '' : '' + it.backgroundColor }
        }
        var q = _question()
        r.question = q === null || !q.visible ? null : {
            title: q.title, text: q.contentItem.text, name: q.objectName,
            connect: [_inQuestion('questionConnect').text, _inQuestion('questionConnect').variant],
            cancel: [_inQuestion('questionCancel').text, _inQuestion('questionCancel').variant] }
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
    if step.get('closeQuestion'):
        w.closeQuestion()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.4:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
    r = json.loads(w.state())
    r['calls'] = [list(x) for x in CALLS if x[0] in ('pay', 'answer')]
    if 'drawn' in step:
        r['drawn'] = json.loads(w.drawn(step['drawn']))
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
    # Config: msat amounts, written by hand (BTC, 11 decimals)
    ("    @pyqtSlot('QVariant', result=str)\n    def satsToUnits(self, v): return ''",
     "    @pyqtSlot('QVariant', result=str)\n    def satsToUnits(self, v): return ''\n"
     "    thousandsSeparatorChanged = pyqtSignal()\n"
     "    @pyqtSlot('QVariant', result=str)\n    @pyqtSlot('QVariant', bool, result=str)\n"
     "    def formatMilliSats(self, v, with_unit=False): return '%.11f' % (v.msatsInt / 1e11)"),
)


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
        args = {'setting': 100, 'phone': 1.0, 'ru': [], 'steps': steps}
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
    print('OFFER-SCENES', json.dumps(out['results']))
    return out['results']


def shown(r, name):
    return r[name]['shown']


T_MARKUP = 'no <b>way</b><br><h1>Paid</h1>'   # (one line of the page as it is written here)


class TestOfferPayPage(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run([
            {'set': dict(hasFixedAmount=True, fixedMsat=1_000_000, issuer='Stand Coffee Shop', description='coffee',
                         expiry=EXPIRY, canPay=True)},                                                         # P1
            {'set': dict(hasFixedAmount=False, issuer='', description='tips', expiry=0, quantityShown=True,
                         quantityMax=5, totalKnown=True, totalMsat=3_000_000, canPay=False)},                  # P2
            {'set': dict(quantityValid=False)},                                                                 # P3
            {'set': dict(quantityValid=True, state='requesting')},                                              # P4
            {'set': dict(state='paying')},                                                                      # P5
            {'set': dict(state='done', outcomeText=T_UNAVAILABLE, canPay=True)},                                # P6
            {'set': dict(paid=True, outcomeText='Payment succeeded', canPay=False)},                            # P7
            {'set': dict(paid=False, state='edit', outcomeText='', busyElsewhere=True)},                        # P8
            {'set': dict(busyElsewhere=False, overCanSend=True)},                                               # P9
            {'set': dict(overCanSend=False, state='requesting', asking=True)},                                 # Q1
            {'set': dict(asking=False)},                                                                        # Q2
            {'set': dict(asking=True), 'click': 'questionCancel'},                                              # Q3
            {'set': dict(asking=False)},
            {'set': dict(asking=True), 'click': 'questionConnect'},                                             # Q4
            {'set': dict(asking=False)},
            {'set': dict(asking=True), 'closeQuestion': True},                                                  # Q5
            {'set': dict(asking=False)},
            {'set': dict(state='done', outcomeText=T_MARKUP, canPay=True), 'drawn': 'offerStatus'},             # P10
            {'set': dict(state='auth', canPay=False)},                                                          # P11
            {'set': dict(state='requesting')},                                                                  # P12
        ])

    def test_p1_an_offer_with_an_amount(self):
        r = self.r[0]
        self.assertEqual(('0.00001000000BTC', False, False, False),
                         (r['offerAmount']['read'], shown(r, 'offerAmountField'), shown(r, 'offerQuantity'),
                          shown(r, 'offerTotal')))
        self.assertEqual(('Stand Coffee Shop', 'coffee'), (r['offerIssuer']['text'], r['offerDescription']['text']))
        self.assertEqual((True, True, True), (shown(r, 'offerIssuer'), shown(r, 'offerDescription'),
                                              shown(r, 'offerValidUntil')))
        self.assertEqual('2030-01-01', r['offerValidUntil']['text'][:10])
        self.assertEqual((True, True, 'Pay...', 'Cancel', False, False),
                         (shown(r, 'offerPay'), r['offerPay']['enabled'], r['offerPay']['text'], r['offerCancel']['text'],
                          shown(r, 'offerProgress'), shown(r, 'offerStatus')))

    def test_p2_an_offer_without_an_amount_with_a_quantity(self):
        r = self.r[1]
        self.assertEqual((True, False, True, True), (shown(r, 'offerAmountField'), shown(r, 'offerAmount'),
                                                     shown(r, 'amountLimitSend'), shown(r, 'offerQuantity')))
        self.assertIn('250', r['amountLimitSend']['text'])
        self.assertTrue(r['amountLimitSend']['text'].startswith('Can send: '), r['amountLimitSend'])
        self.assertEqual(('At most 5', '', '0.00003000000BTC'),
                         (r['offerQuantity']['supporting'], r['offerQuantity']['error'], r['offerTotal']['read']))
        self.assertEqual((False, False, True, False), (shown(r, 'offerIssuer'), shown(r, 'offerValidUntil'),
                                                       shown(r, 'offerDescription'), r['offerPay']['enabled']))
        self.assertEqual('0 of 64 characters', r['offerNote']['supporting'])

    def test_p3_a_quantity_not_allowed(self):
        self.assertEqual('This quantity is not allowed.', self.r[2]['offerQuantity']['error'])

    def test_p4_p5_running(self):
        got = [(shown(r, 'offerProgress'), r['offerProgressText']['text'], shown(r, 'offerPay'), r['offerCancel']['text'])
               for r in self.r[3:5]]
        self.assertEqual([(True, T_REQUESTING, False, 'Hide'), (True, T_PAYING, False, 'Hide')], got)

    def test_p11_p12_cancel_until_the_press_has_started(self):
        # track offer-parity E7: while the authentication is asked leaving means that nothing starts — «Cancel»; once
        # the invoice is requested the payment goes on without the page — «Hide»
        self.assertEqual([(True, False, 'Cancel'), (True, False, 'Hide')],
                         [(shown(r, 'offerProgress'), shown(r, 'offerPay'), r['offerCancel']['text'])
                          for r in self.r[18:20]])

    def test_p10_a_failure_is_drawn_as_its_characters(self):
        # BR-681: words that look like markup are drawn as they are written (one line), never as a headline
        r = self.r[17]
        self.assertEqual((True, T_MARKUP), (shown(r, 'offerStatus'), r['offerStatus']['text']))
        d = r['drawn']
        self.assertEqual((1, 1, round(d['plainWidth'])), (d['plainLines'], d['lines'], round(d['width'])), d)

    def test_p6_p7_the_outcome(self):
        failed, paid = self.r[5], self.r[6]
        self.assertEqual((True, T_UNAVAILABLE, True, 'Pay...', True),
                         (shown(failed, 'offerStatus'), failed['offerStatus']['text'], shown(failed, 'offerPay'),
                          failed['offerPay']['text'], failed['offerPay']['enabled']))
        self.assertEqual(('Payment succeeded', 'Done', True, False),
                         (paid['offerStatus']['text'], paid['offerPay']['text'], paid['offerPay']['enabled'],
                          shown(paid, 'offerCancel')))

    def test_p6_p7_the_outcome_green_only_when_paid(self):
        """BR-655 (track pay-notice): paid — the status is green with its check, as a paid invoice's status card (the
        tone success; M3Theme's successContainer of the light scheme, #A3F5AC by hand); a failure stays as it was (info,
        secondaryContainer #D7E3F7 by hand)"""
        failed, paid = self.r[5], self.r[6]
        self.assertEqual([('info', '#d7e3f7'), ('success', '#a3f5ac')],
                         [(r['offerStatus']['tone'], r['offerStatus']['bg']) for r in (failed, paid)])

    def test_p8_p9_why_pay_is_off(self):
        self.assertEqual([(True, T_ELSEWHERE, False, False, False), (True, T_OVER, False, False, False)],
                         [(shown(r, 'payReason'), r['payReason']['text'], shown(r, 'payAmount'),
                           r['offerPay']['enabled'], shown(r, 'offerStatus')) for r in self.r[7:9]])

    def test_q_the_question(self):
        q1 = self.r[9]
        self.assertEqual({'title': 'Connect to the recipient directly?', 'text': 'Their node will see your IP address.',
                          'name': 'directConnectionQuestion', 'connect': ['Connect', 'text'],
                          'cancel': ['Cancel', 'filled']}, q1['question'])
        self.assertEqual([], q1['calls'])
        got = [(r['question'], r['calls']) for r in (self.r[10], self.r[11], self.r[13], self.r[15])]
        self.assertEqual([(None, []), (None, [['answer', False]]), (None, [['answer', True]]), (None, [['answer', False]])],
                         got)
