"""Platurum, track bolt12-offer, fix round 1 (review B F5, with A3, A5, A8 at the page; acceptance 2, 4, 5): the REAL
OfferPayPage.qml over its REAL object (QEOfferPay, qeofferpay.py), opened by a plain push of the page with its pi (NOT
PaymentFlow.openOfferPage's own path, which the release smoke covers, BR-632) — the parser's signal carries the
PaymentIdentifier, the page is pushed onto the app's stack with it — and used as a person
uses it: keys typed into the fields, the buttons clicked, back = the stack popped (as main.qml's onClosing pops it).

The wallet is test_qml_max_switch_swipe's stand-in with Lightning on and «Can send» 250 000 sat (test_offer_pay_scenes'
stand-ins); its request_offer_payment — what QEWallet does once the authentication passed — asks the real object for
the session of the press (make_session) and records what that session would request: the amount in msat, the
quantity, the note. Nothing is paid. The running and the outcome are put on the real object as its hub puts them
(_set_state, _show_outcome, _set_asking). What the page asks of the object (leave, answerConsent) is recorded, then
done by the object. Offscreen Qt in a subprocess, the Material style, Roboto and PT Mono, a window 360 dp wide; Config
writes BTC with 11 decimals (by hand). Expected values are literals written here by hand.

- R1 an offer with an amount (1 000 sat), a maximum quantity (5), an issuer, a description and an expiry, at 360 dp:
  every text whole (not elided, inside the window and its clipping parents, not wider than its item), no row over
  another; «Price per item» above the amount once the quantity is shown (A8); «3» typed into the quantity — the total
  3 000 000 msat on the page and in the object; a note typed — its counter, the object's note; «Pay...» — the session
  requests 3 000 000 msat, quantity 3, the note; while the press runs the quantity and the note are read-only (keys
  change nothing); «Hide» leaves the page (leave, the press's link gone).
- R2 an offer without an amount, its quantity unbounded: «Can send» clicked — the field shows 250 000 sat, the object
  holds 250 000 000 msat (the page's write of the amount reaches the object: fix round 1, found by this scene);
  quantity 2 — more than can be sent: its sentence, «Pay...» off; 0.001 BTC typed for one item and «Pay...» — the
  session requests 200 000 000 msat, quantity 2, no note; paid — the amount, the quantity and the note read-only,
  «Can send» off and its click changes nothing; «Done» leaves the page.
- R3 the question open while a press runs, then back: the question closes and nothing is answered by the page (A3);
  the page left. R4 «Cancel» while editing leaves the page. R5 an offer of 1 000 sat without a quantity: «Amount to
  send» (A8), no quantity; its press requests 1 000 000 msat without a quantity; a failure shown, «Cancel»: the page
  left, the link gone.
- R6 a note with a space before and after it: the counter counts what is sent (A5).

Track pay-notice, fix round 1 (review F1, F4): the same page and object in a window as tall as a phone's page
(HEIGHT_SHORT), where the outcome — the last item of the content — lies below the part of the Flickable in view when it
arrives.
- S1 (F4) the page's own paysKey — what NotificationPopup asks to stay silent (BR-656) — answers true for a hash the
  press's session attempted and false for another, before and after the outcome.
- S2 (F1) a paid outcome of an offer with every row (issuer, description, expiry, quantity) and of an offer without an
  amount: its box whole inside the part of the Flickable in view.
- S3 a failure arriving while the keyboard zone holds a press (BR-427): nothing scrolls under the finger (the content
  where it was, the outcome still below the view); once the press ends the outcome is brought into view, the button
  below the content where it was.
Fix round 2 (review N1, N2): the outcome is brought into view ONCE, never later under the person's typing.
- S4 (N1) a failure arriving while another page covers the offer page: on the page's return the outcome is in view;
  then a quantity typed that grows the content (its error line) leaves the content where it was.
- S5 (N2) a failure brought into view, the content scrolled back to its top by the person, then the same typed
  quantity: the content stays at its top.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from electrum.bolt12 import BOLT12Offer
from electrum_ecc import ECPrivkey

from .test_offer_pay_scenes import _STAND_INS, EXPIRY, T_UNAVAILABLE, T_OVER
from .test_qml_max_switch_swipe import _SCRIPT
from .test_qml_keyboard_tap import M3, ROOT

WIDTH = 360
ISSUER = 'The Old Town Coffee Roastery, Bakery and Breakfast Room by the River'   # two lines at 360 dp
# «Can send» 250 000 sat as the field shows it once put in: its shown form with msatPrecision (Config.formatMilliSats,
# the stand-in's 11 decimals)
T_LIMIT = '0.00250000000'

NAMES = ['offerIssuer', 'offerDescription', 'offerValidUntil', 'offerAmount', 'offerAmountField', 'amountLimitSend',
         'offerQuantity', 'offerTotal', 'offerNote', 'offerStatus', 'offerProgress', 'offerPay', 'offerCancel']


def _offer(**fields) -> str:
    return BOLT12Offer(offer_issuer_id=ECPrivkey(bytes([5]) * 32).get_public_key_bytes(), **fields).encode(as_bech32=True)


OFFERS = {
    'fixed': _offer(offer_amount=1_000_000, offer_quantity_max=5, offer_issuer=ISSUER, offer_description='coffee',
                    offer_absolute_expiry=EXPIRY),
    'free': _offer(offer_quantity_max=0, offer_description='tips'),
    'single': _offer(offer_amount=1_000_000, offer_description='tea'),
}

# the real object, the parser's signal, the stand-in wallet's part of the press
_REAL = r'''
import types
from electrum.gui.qml.qeofferpay import QEOfferPay
from electrum.payment_identifier import PaymentIdentifier

PAGES, PRESSES, LINKS = [], [], []


class RecordedOfferPay(QEOfferPay):  # the REAL object of the page; what the page asks of it recorded, then done
    def __init__(self, parent=None):
        super().__init__(parent)
        PAGES.append(self)

    @pyqtSlot()
    def leave(self):
        CALLS.append(('leave',))
        super().leave()

    @pyqtSlot(bool)
    def answerConsent(self, connect):
        CALLS.append(('answer', connect))
        super().answerConsent(connect)


class Parser(QObject):  # QEInvoiceParser's signal PaymentFlow opens the page on
    offerResolved = pyqtSignal([object], arguments=['pi'])


'''

_WALLET = (
    '    def lightningCanSend(self): return QEAmount(amount_sat=250000, parent=self)',
    '    def lightningCanSend(self): return QEAmount(amount_sat=250000, parent=self)\n'
    '    wallet = types.SimpleNamespace(lnworker=None)   # what a session keys on\n'
    '    paymentFailed = pyqtSignal(str, str)   # the general error dialog (PaymentFlow.onPaymentFailed)\n'
    '    def lightning_can_send_msat(self): return 250000000\n'
    '    def request_offer_payment(self, view):   # QEWallet after the authentication: the session of the press\n'
    '        session = view.make_session()\n'
    '        PRESSES.append(None if session is None else [session.amount_msat, session.quantity, session.payer_note])\n'
    '        LINKS.append(view._link)\n'
    '        return True')

# the stand-in Config's msat amounts take a QEAmount, as the real QEConfig.formatMilliSats declares it (the real object
# hands its own QEAmount objects)
_MSAT = (
    "    @pyqtSlot('QVariant', result=str)\n    @pyqtSlot('QVariant', bool, result=str)\n"
    "    def formatMilliSats(self, v, with_unit=False)",
    "    @pyqtSlot(QEAmount, result=str)\n    @pyqtSlot(QEAmount, bool, result=str)\n"
    "    def formatMilliSats(self, v, with_unit=False)")

# the stand-in Config's amount of a text in BTC, with its msat (the real QEConfig.unitsToSats gives both)
_UNITS = (
    "        return QEAmount(amount_sat=int(round(float(t) * 1e8)) if t not in ('', '.') else 0, parent=self)",
    "        sat = int(round(float(t) * 1e8)) if t not in ('', '.') else 0\n"
    "        return QEAmount(amount_sat=sat, amount_msat=sat * 1000, parent=self)")

_SCENE = r'''
ApplicationWindow {
    id: app
    width: %WIDTH%
    height: %HEIGHT%
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: zone
    property alias stack: stackView
    Item { id: zone; anchors.fill: parent; property string state: ''; property bool held: false }
    TestCase { id: tc; when: false; name: 'offer' }

    StackView {
        id: stackView
        anchors.fill: parent
        initialItem: Item {}
    }
    // a plain push standing in for PaymentFlow.openOfferPage: the offer the parser resolved opens its page, its pi given
    Connections {
        target: standInParser
        function onOfferResolved(pi) { stackView.push(Qt.resolvedUrl('OfferPayPage.qml'), { pi: pi }) }
    }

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
    function _page() { return stackView.depth > 1 ? stackView.currentItem : null }
    function _named(name) {
        var l = _all(_page(), function(x) { return x.objectName === name }, [])
        return l.length ? l[0] : null
    }
    function _shown(item) {
        for (var p = item; p; p = p.parent)
            if (!p.visible)
                return false
        return true
    }
    function _read(t) { return ('' + t).replace(/<[^>]*>/g, '').replace(/&nbsp;|\s|[\u2066-\u2069]/g, '') }
    function click(name) { _named(name).clicked() }
    function back() { stackView.pop() }
    // keys typed into a field as a person types them (the field focused, its text selected first)
    function typeInto(name, text) {
        var it = _named(name)
        var f = it.field !== undefined ? it.field : it.btcfield
        f.forceActiveFocus()
        f.selectAll()
        for (var i = 0; i < text.length; i++)
            tc.keyClick(text[i])
        tc.wait(50)
    }
    function state() {
        var r = { depth: stackView.depth }
        var names = %NAMES%.concat(['paySlot', 'payReason', 'payAmountLabel', 'payAmount'])   // BR-680: above «Pay...»
        for (var i = 0; i < names.length; i++) {
            var it = _named(names[i])
            r[names[i]] = it === null ? null : {
                shown: _shown(it), text: it.text === undefined ? '' : '' + it.text, enabled: it.enabled,
                read: it.unitText !== undefined ? _read(it.amountText + it.unitText)
                    : it.text === undefined ? '' : _read(it.text), label: it.label === undefined ? '' : '' + it.label,
                readOnly: it.readOnly === undefined ? null : it.readOnly,
                supporting: it.supportingText === undefined ? '' : it.supportingText }
        }
        return JSON.stringify(r)
    }
    // every shown text of the page: its painted box in the window, the window cut by its clipping parents, elided or
    // not; every shown row of the page: its box
    function layout() {
        var page = _page()
        var texts = _all(page, function(x) { return x.text !== undefined && x.font !== undefined
                                                    && x.contentWidth !== undefined && x.truncated !== undefined
                                                    && x.text !== '' && _shown(x) }, [])
        var t = []
        for (var i = 0; i < texts.length; i++) {
            var it = texts[i]
            var p = it.mapToItem(app.contentItem, 0, 0)
            var inner = it.width - it.leftPadding - it.rightPadding
            var cw = it.contentWidth
            var x = p.x + it.leftPadding + (it.horizontalAlignment === Text.AlignHCenter ? (inner - cw) / 2
                    : it.horizontalAlignment === Text.AlignRight ? inner - cw : 0)
            var v = [0, app.width]
            for (var q = it.parent; q && q !== app.contentItem; q = q.parent) {
                if (q.clip) {
                    var a = q.mapToItem(app.contentItem, 0, 0)
                    v = [Math.max(v[0], a.x), Math.min(v[1], a.x + q.width)]
                }
            }
            t.push({ read: _read(it.text), x: x, w: cw, inner: inner, clip: v, truncated: it.truncated })
        }
        var rows = []
        var names = %NAMES%
        for (var k = 0; k < names.length; k++) {
            var row = _named(names[k])
            if (row !== null && _shown(row) && row.height > 0) {
                var b = row.mapToItem(app.contentItem, 0, 0)
                rows.push({ name: names[k], y: b.y, h: row.height })
            }
        }
        return JSON.stringify({ texts: t, rows: rows })
    }
    // (pay-notice fix round 1, review F1) the outcome's box and the part of the page's Flickable in view, in the window;
    // its Flickable found by walking up from it; the «Pay...» / «Done» button's top
    function _flickOf(item) {
        var f = item.parent
        while (f && !(f.contentY !== undefined && f.contentHeight !== undefined && f.originY !== undefined))
            f = f.parent
        return f
    }
    function outcomeGeometry() {
        var st = _named('offerStatus')
        var f = _flickOf(st)
        var s = st.mapToItem(app.contentItem, 0, 0)
        var v = f.mapToItem(app.contentItem, 0, 0)
        return JSON.stringify({ shown: _shown(st), top: s.y, bottom: s.y + st.height, viewTop: v.y,
                                viewBottom: v.y + f.height, contentY: f.contentY, contentHeight: f.contentHeight,
                                pay: _named('offerPay').mapToItem(app.contentItem, 0, 0).y })
    }
    // (review F4) the page's own answer — OfferPayPage.paysKey, what NotificationPopup asks — for each key
    function paysKeys(keys) {
        var page = _page()
        return JSON.stringify(JSON.parse(keys).map(function(k) { return page.paysKey(k) }))
    }
    // a press the keyboard zone holds (M3KeyboardZone.held, BR-427), set and released by hand
    function setHeld(v) { zone.held = v }
    // (fix round 2, review N1) another page pushed over the offer page (the stack hides the page under it); back pops it
    Component { id: coverPage; Item {} }
    function cover() { stackView.push(coverPage) }
    // (review N2) the person scrolls the page's content back to its top
    function toTop() { _flickOf(_named('offerStatus')).contentY = 0 }
}
'''

_TAIL = r'''
def obj():
    """what the newest real object holds (None once its page and it are gone)"""
    if not PAGES:
        return None
    op = PAGES[-1]
    try:
        return {'quantityText': op.quantityText, 'note': op.note, 'amountMsat': op.amount.msatsInt,
                'totalKnown': op.totalKnown, 'totalMsat': op.total.msatsInt, 'canPay': op.canPay, 'state': op.state,
                'asking': op.asking}
    except RuntimeError:
        return None


def questions():
    return [d.objectName() for d in w.findChildren(QObject, 'directConnectionQuestion') if d.property('visible')]


results = []
for step in args['steps']:
    del CALLS[:]
    if 'open' in step:
        PARSER.offerResolved.emit(PaymentIdentifier(None, args['offers'][step['open']]))
    if 'held' in step:
        w.setHeld(step['held'])
    for _ in range(30):
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
    if 'type' in step:
        w.typeInto(step['type'][0], step['type'][1])
    if 'click' in step:
        w.click(step['click'])
    if 'state' in step:
        PAGES[-1]._set_state(step['state'])
    if 'asking' in step:
        PAGES[-1]._set_asking(step['asking'])
    if step.get('cover'):
        w.cover()
    if step.get('toTop'):
        w.toTop()
    if 'hash' in step:   # an invoice of the press: the session lists its hash before paying it (OfferPayment._on_invoice)
        PAGES[-1]._session.hashes.append(step['hash'])
    if 'outcome' in step:
        PAGES[-1]._show_outcome(*step['outcome'])
    if step.get('back'):
        w.back()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.6:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
    r = json.loads(w.state())
    if step.get('layout'):
        r['layout'] = json.loads(w.layout())
    if step.get('geometry'):
        r['geometry'] = json.loads(w.outcomeGeometry())
    if 'paysKey' in step:
        r['paysKey'] = json.loads(w.paysKeys(json.dumps(step['paysKey'])))
    r['calls'] = [list(x) for x in CALLS]
    r['presses'] = [list(x) if x else x for x in PRESSES]
    r['gone'] = [bool(link and link.gone) for link in LINKS]
    r['object'] = obj()
    r['questions'] = questions()
    results.append(r)
print('JSON ' + json.dumps({'results': results}), flush=True)
os._exit(0)
'''


def run(steps, height=860, scene=_SCENE, tail=_TAIL):
    script = _SCRIPT
    for old, new in _STAND_INS + (_WALLET, _UNITS, _MSAT):
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    anchor_class = 'class Wallet(QObject):'
    # registered after QEAmount, as qeapp.py registers OfferPay (a type registered before it reads its amounts as
    # undefined: QEAmount* is then no QML type)
    anchor_reg = "qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')  # (as qeapp.py registers it)\n"
    anchor_ctx = "ctx.setContextProperty('FixedFont', 'PT Mono')\n"
    for anchor in (anchor_class, anchor_reg, anchor_ctx):
        assert script.count(anchor) == 1, anchor
    script = script.replace(anchor_class, _REAL + anchor_class, 1)
    script = script.replace(anchor_reg, anchor_reg + "qmlRegisterType(RecordedOfferPay, 'org.electrum', 1, 0, 'OfferPay')\n", 1)
    script = script.replace(anchor_ctx, anchor_ctx + "PARSER = Parser()\nctx.setContextProperty('standInParser', PARSER)\n", 1)
    script = script[:script.index('results = []')] + tail
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(scene.replace('%NAMES%', json.dumps(NAMES)).replace('%WIDTH%', str(WIDTH))
                .replace('%HEIGHT%', str(height)))
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': 100, 'phone': 1.0, 'ru': [], 'steps': steps, 'offers': OFFERS}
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
    print('OFFER-REAL-PAGE', json.dumps(out['results']))
    return out['results']


STEPS = [
    # R1 (0-7)
    {'open': 'fixed', 'layout': True},                                                  # 0
    {'type': ['offerQuantity', '3'], 'layout': True},                                   # 1
    {'type': ['offerNote', 'thanks']},                                                  # 2
    {'click': 'offerPay'},                                                              # 3
    {'type': ['offerQuantity', '5']},                                                   # 4
    {'type': ['offerNote', 'x']},                                                       # 5
    {'state': 'requesting'},                                                            # 6
    {'click': 'offerCancel'},                                                           # 7
    # R2 (8-15)
    {'open': 'free'},                                                                   # 8
    {'click': 'amountLimitSend'},                                                       # 9
    {'type': ['offerQuantity', '2']},                                                   # 10
    {'type': ['offerAmountField', '0.001']},                                            # 11
    {'click': 'offerPay'},                                                              # 12
    {'outcome': [True, 'Payment succeeded']},                                           # 13
    {'click': 'amountLimitSend'},                                                       # 14
    {'click': 'offerPay'},                                                              # 15
    # R3 (16-18)
    {'open': 'fixed'},                                                                  # 16
    {'click': 'offerPay', 'state': 'requesting', 'asking': True},                       # 17
    {'back': True},                                                                     # 18
    # R4 (19-20)
    {'open': 'free'},                                                                   # 19
    {'click': 'offerCancel'},                                                           # 20
    # R5 (21-23)
    {'open': 'single'},                                                                 # 21
    {'click': 'offerPay', 'outcome': [False, T_UNAVAILABLE]},                           # 22
    {'click': 'offerCancel'},                                                           # 23
    # R6 (24-25)
    {'open': 'fixed'},                                                                  # 24
    {'type': ['offerNote', ' thanks ']},                                                # 25
]


def shown(r, name):
    return r[name] is not None and r[name]['shown']


class TestOfferPayPageWithItsObject(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run(STEPS)

    # -- R1 --
    def test_r1_every_text_whole_at_360(self):
        for i in (0, 1):
            texts = self.r[i]['layout']['texts']
            self.assertTrue({ISSUER.replace(' ', ''), 'coffee', 'Issuedby', 'Validuntil', '0.00001000000BTC'}
                            <= {t['read'] for t in texts}, (i, texts))
            for t in texts:
                self.assertEqual((False, True, True, True),
                                 (t['truncated'], t['x'] >= max(0, t['clip'][0]) - 0.5,
                                  t['x'] + t['w'] <= min(WIDTH, t['clip'][1]) + 0.5, t['w'] <= t['inner'] + 0.5),
                                 (i, t))
        self.assertIn('0.00003000000BTC', {t['read'] for t in self.r[1]['layout']['texts']})

    def test_r1_no_row_over_another(self):
        for i in (0, 1):
            rows = sorted(self.r[i]['layout']['rows'], key=lambda b: b['y'])
            self.assertEqual(['offerIssuer', 'offerDescription', 'offerValidUntil', 'offerAmount', 'offerQuantity',
                              'offerTotal', 'offerNote', 'offerPay', 'offerCancel'], [b['name'] for b in rows], i)
            for above, below in zip(rows, rows[1:]):
                self.assertLessEqual(above['y'] + above['h'], below['y'] + 0.5, (i, above, below))

    def test_r1_price_per_item(self):
        # A8: with the quantity shown, the offer's amount is the price of one item; the total is what is sent
        r = self.r[0]
        self.assertEqual(('Price per item', '0.00001000000BTC', 'Total', 'At most 5'),
                         (r['offerAmount']['label'], r['offerAmount']['read'], r['offerTotal']['label'],
                          r['offerQuantity']['supporting']))

    def test_r1_the_typed_quantity(self):
        r = self.r[1]
        self.assertEqual(('0.00003000000BTC', '3', 3_000_000, True),
                         (r['offerTotal']['read'], r['object']['quantityText'], r['object']['totalMsat'],
                          r['object']['canPay']))

    def test_r1_the_typed_note(self):
        r = self.r[2]
        self.assertEqual(('thanks', '6 of 64 characters'), (r['object']['note'], r['offerNote']['supporting']))

    def test_r1_the_press_requests_what_the_page_shows(self):
        r = self.r[3]
        self.assertEqual(([[3_000_000, 3, 'thanks']], 'requesting', True, False),
                         (r['presses'], r['object']['state'], shown(r, 'offerProgress'), shown(r, 'offerPay')))

    def test_r1_read_only_while_the_press_runs(self):
        got = [(r['offerQuantity']['readOnly'], r['offerNote']['readOnly'], r['offerQuantity']['text'],
                r['offerNote']['text'], r['object']['quantityText'], r['object']['note']) for r in self.r[4:6]]
        self.assertEqual([(True, True, '3', 'thanks', '3', 'thanks')] * 2, got)

    def test_r1_hide_leaves_the_page(self):
        running, left = self.r[6], self.r[7]
        self.assertEqual('Hide', running['offerCancel']['text'])
        self.assertEqual((1, [['leave']], [True]), (left['depth'], left['calls'][:1], left['gone']))

    # -- R2 --
    def test_r2_can_send(self):
        opened, put = self.r[8], self.r[9]
        self.assertEqual((True, True), (shown(opened, 'amountLimitSend'), opened['amountLimitSend']['text']
                                        .startswith('Can send: ')))
        self.assertEqual((T_LIMIT, 250_000_000, 250_000_000, True),
                         (put['offerAmountField']['text'], put['object']['amountMsat'], put['object']['totalMsat'],
                          put['object']['canPay']))

    def test_r2_more_than_can_be_sent(self):
        over, typed = self.r[10], self.r[11]
        # BR-680: the reason in the place above «Pay...», the status line hidden; then the amount in its place
        self.assertEqual((True, T_OVER, False, False, False, 500_000_000),
                         (shown(over, 'payReason'), over['payReason']['text'], shown(over, 'payAmount'),
                          shown(over, 'offerStatus'), over['offerPay']['enabled'], over['object']['totalMsat']))
        self.assertEqual((False, False, True, 100_000_000, 200_000_000),
                         (shown(typed, 'offerStatus'), shown(typed, 'payReason'), typed['offerPay']['enabled'],
                          typed['object']['amountMsat'], typed['object']['totalMsat']))

    def test_r2_the_press_of_the_amount_typed(self):
        self.assertEqual([[3_000_000, 3, 'thanks'], [200_000_000, 2, None]], self.r[12]['presses'])

    def test_r2_read_only_once_paid(self):
        paid, again = self.r[13], self.r[14]
        self.assertEqual((True, True, True, 'Done', False, False),
                         (paid['offerAmountField']['readOnly'], paid['offerQuantity']['readOnly'],
                          paid['offerNote']['readOnly'], paid['offerPay']['text'], shown(paid, 'offerCancel'),
                          paid['amountLimitSend']['enabled']))
        # «Can send» clicked once paid: the field, the quantity and the object as they were
        self.assertEqual((paid['offerAmountField']['text'], '2', 100_000_000),
                         (again['offerAmountField']['text'], again['offerQuantity']['text'],
                          again['object']['amountMsat']))

    def test_r2_done_leaves_the_page(self):
        r = self.r[15]
        self.assertEqual((1, [['leave']], [True, True]), (r['depth'], r['calls'][:1], r['gone']))

    # -- R3-R5 --
    def test_r3_back_closes_the_question(self):
        # A3: the question is open while the press runs; back — the page leaves, the question closes, the page
        # answers nothing (the core got its "no" from leave)
        asked, left = self.r[17], self.r[18]
        self.assertEqual((['directConnectionQuestion'], True), (asked['questions'], asked['object']['asking']))
        self.assertEqual((1, [], [['leave']], True),
                         (left['depth'], left['questions'], [c for c in left['calls'] if c[0] in ('leave', 'answer')][:1],
                          left['gone'][-1]))
        self.assertNotIn('answer', [c[0] for c in left['calls']])

    def test_r4_cancel_leaves_the_page(self):
        r = self.r[20]
        self.assertEqual((1, [['leave']]), (r['depth'], r['calls'][:1]))

    def test_r5_amount_to_send_without_a_quantity(self):
        opened = self.r[21]
        self.assertEqual(('Amount to send', '0.00001000000BTC', False, False),
                         (opened['offerAmount']['label'], opened['offerAmount']['read'], shown(opened, 'offerQuantity'),
                          shown(opened, 'offerTotal')))

    def test_r5_the_press_without_a_quantity(self):
        self.assertEqual([1_000_000, None, None], self.r[22]['presses'][-1])

    def test_r5_cancel_after_a_failure(self):
        failed, left = self.r[22], self.r[23]
        self.assertEqual((T_UNAVAILABLE, 'Cancel', True), (failed['offerStatus']['text'], failed['offerCancel']['text'],
                                                           failed['offerPay']['enabled']))
        self.assertEqual((1, [['leave']], True), (left['depth'], left['calls'][:1], left['gone'][-1]))

    # -- R6 --
    def test_r6_the_counter_counts_what_is_sent(self):
        # A5: ' thanks ' is sent as 'thanks' — six characters
        r = self.r[25]
        self.assertEqual((' thanks ', '6 of 64 characters'), (r['object']['note'], r['offerNote']['supporting']))


# (pay-notice fix round 1) the window as tall as a phone's page; two payment hashes written by hand
HEIGHT_SHORT = 640
H1, H2 = '11' * 32, '22' * 32

STEPS_SHORT = [
    # S1, S2 — an offer with every row (0-4)
    {'open': 'fixed'},                                                                  # 0
    {'click': 'offerPay'},                                                              # 1
    {'hash': H1, 'paysKey': [H1, H2]},                                                  # 2
    {'outcome': [True, 'Payment succeeded'], 'geometry': True, 'paysKey': [H1, H2]},    # 3
    {'click': 'offerPay'},                                                              # 4 «Done»
    # S2 — an offer without an amount (5-8)
    {'open': 'free', 'click': 'amountLimitSend'},                                       # 5
    {'click': 'offerPay'},                                                              # 6
    {'outcome': [True, 'Payment succeeded'], 'geometry': True},                         # 7
    {'click': 'offerPay'},                                                              # 8 «Done»
    # S3 (9-11)
    {'open': 'fixed', 'click': 'offerPay'},                                             # 9
    {'held': True, 'outcome': [False, T_UNAVAILABLE], 'geometry': True},                # 10
    {'held': False, 'geometry': True},                                                  # 11
    {'click': 'offerCancel'},                                                           # 12
    # S4 (13-18)
    {'open': 'free', 'click': 'amountLimitSend'},                                       # 13
    {'click': 'offerPay'},                                                              # 14
    {'cover': True},                                                                    # 15
    {'outcome': [False, T_UNAVAILABLE]},                                                # 16 (covered)
    {'back': True, 'geometry': True},                                                   # 17 the page back
    {'type': ['offerQuantity', '0'], 'geometry': True},                                 # 18
    {'click': 'offerCancel'},                                                           # 19
    # S5 (20-24)
    {'open': 'free', 'click': 'amountLimitSend'},                                       # 20
    {'click': 'offerPay'},                                                              # 21
    {'outcome': [False, T_UNAVAILABLE], 'geometry': True},                              # 22
    {'toTop': True, 'geometry': True},                                                  # 23
    {'type': ['offerQuantity', '0'], 'geometry': True},                                 # 24
]


def in_view(g):
    """the outcome shown, its top and its bottom inside the part of the Flickable in view"""
    return g['shown'], g['top'] >= g['viewTop'] - 0.5, g['bottom'] <= g['viewBottom'] + 0.5


class TestTheOutcomeInView(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run(STEPS_SHORT, height=HEIGHT_SHORT)

    def test_s1_the_page_answers_for_the_hashes_of_its_press(self):
        # F4: OfferPayPage.paysKey -> QEOfferPay.paysKey, while the press runs and once its outcome is shown
        self.assertEqual(([True, False], [True, False]), (self.r[2]['paysKey'], self.r[3]['paysKey']))

    def test_s2_a_paid_outcome_is_brought_into_view(self):
        got = [(self.r[i]['offerStatus']['text'],) + in_view(self.r[i]['geometry']) for i in (3, 7)]
        self.assertEqual([('Payment succeeded', True, True, True)] * 2, got,
                         [self.r[i]['geometry'] for i in (3, 7)])

    def test_s3_not_under_a_held_press(self):
        held, released = self.r[10]['geometry'], self.r[11]['geometry']
        self.assertEqual((0, True, True), (held['contentY'], held['shown'], held['bottom'] > held['viewBottom'] + 0.5),
                         held)
        self.assertEqual((True, True, True, held['pay']), in_view(released) + (released['pay'],), released)

    def test_s4_a_covered_page_brings_its_outcome_in_on_its_return(self):
        # N1: on the return the outcome is in view; a later growth of the content (the quantity's error line) does not
        # move the content under the person's typing
        back, typed = self.r[17]['geometry'], self.r[18]['geometry']
        self.assertEqual((True, True, True, True, back['contentY']),
                         in_view(back) + (typed['contentHeight'] > back['contentHeight'], typed['contentY']),
                         (back, typed))

    def test_s5_once_only(self):
        # N2: brought into view once; the person's scroll to the top stays when the content grows later
        shown, top, typed = self.r[22]['geometry'], self.r[23]['geometry'], self.r[24]['geometry']
        self.assertEqual((True, True, True, 0, True, 0),
                         in_view(shown) + (top['contentY'], typed['contentHeight'] > top['contentHeight'],
                                           typed['contentY']),
                         (shown, top, typed))
