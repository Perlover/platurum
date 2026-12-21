"""Platurum, track lnurl-pay-page (BR-676, plan v2 D1-D4, D9, D13; acceptance 1-5): the REAL LnurlPayPage.qml over its REAL
object (QELnurlPay, qelnurlpay.py), opened by a plain push of the page with its pi (standing in for
PaymentFlow.openLnurlPayPage, whose route test_lnurl_pay_routing measures), and used as a person uses it: keys typed into
the fields, the buttons clicked, back = the stack popped.

The pi is a resolved LNURL-pay request (a PaymentIdentifier with its LNURL6Data, as the resolver hands it); the wallet is
test_qml_max_switch_swipe's stand-in with Lightning on and «Can send» 250 000 sat; the authentication is answered at once
(the scene's handleAuthRequired calls authProceed, as main.qml does after a «Yes»). The press is the REAL _pay_authed:
its session is made and registered; only the scheduling of its run is replaced — the session's amount and comment are
recorded (what the service would be asked) and the run is not started. The session's end is then given by hand, as its
run would end it (LnurlPayment._finish: a refusal, a failure, a payment), and its outcome travels the real hub to the
page. Offscreen Qt in a subprocess, the Material style, Roboto and PT Mono, a window 360 dp wide; Config writes BTC (by
hand). Expected values are literals written here by hand.

- R1 a Lightning address with a range (100…100 000 sat) and a comment allowed (10), its callback with userinfo and a port:
  «Recipient» the address, «Provider» the callback's host only (BR-585: never the raw netloc); 0.00007 BTC typed — 7 000
  sat in the object; «  tip  » typed — the counter counts what is sent («7 characters remaining»); «Pay...» — one press of
  7 000 sat with the comment «tip»; while it runs the field and the comment are read-only, «Hide» instead of «Cancel», the
  progress instead of «Pay...»; the service refuses — its sentence on the page, «Pay...» on again with the same amount
  and comment; «Pay...» again — a second press of the same 7 000 sat and «tip»; paid — «Payment succeeded», «Done», no
  «Cancel», the page's paysKey; «Done» leaves the page.
- R2 an LNURL with an IDN callback (кафе.example): «Provider» in ASCII, no «Recipient»; a fixed amount (900 sat) read-only;
  «Pay...» — a press of 900 sat without a comment; back while it runs: the page leaves, its press goes on (the link gone).
- R3 a window so short that the outcome lies below the view: a refusal is brought into view; a refusal that comes while
  another page covers this one opens no general dialog, and is in view when the page is back on top.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .test_lnurl_pay_page import _STAND_INS
from .test_qml_max_switch_swipe import _SCRIPT
from .test_qml_keyboard_tap import M3, ROOT

WIDTH = 360
T_REFUSED = "The recipient's server answered with an error:\nnope (cell)"
NAMES = ['lnurlRecipient', 'lnurlProvider', 'lnurlAmount', 'lnurlAmountField', 'lnurlComment', 'lnurlStatus',
         'lnurlProgress', 'lnurlPay', 'lnurlCancel']

REQUESTS = {
    'address': dict(text='pay@coffee.example', first='https://coffee.example/.well-known/lnurlp/pay',
                    callback='https://trusted.example@other.example:8443/cb', lo=100, hi=100_000, comment=10),
    'idn': dict(text=None, first='https://кафе.example/lnurlp/1', callback='https://кафе.example/cb', lo=900, hi=900,
                comment=0),
}

_REAL = r'''
import types
from electrum.gui.qml import qelnurlpay
from electrum.gui.qml.qelnurlpay import QELnurlPay
from electrum.lnurl import LNURL6Data
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType

PAGES, PRESSES, SESSIONS = [], [], []


class RecordedLnurlPay(QELnurlPay):  # the REAL object of the page; what the page asks of it recorded, then done
    def __init__(self, parent=None):
        super().__init__(parent)
        PAGES.append(self)

    @pyqtSlot()
    def leave(self):
        CALLS.append(('leave',))
        super().leave()


def scheduled(coro, loop):   # the run of the press: not started (its session is recorded when it is made)
    coro.close()
    return None


_real_init = qelnurlpay.LnurlPayment.__init__
def _init(self, *a, **kw):
    _real_init(self, *a, **kw)
    SESSIONS.append(self)
    PRESSES.append([self.amount_sat, self.comment])
qelnurlpay.LnurlPayment.__init__ = _init
qelnurlpay.asyncio = types.SimpleNamespace(run_coroutine_threadsafe=scheduled)
qelnurlpay.get_asyncio_loop = lambda: None


def request(spec):
    pi = PaymentIdentifier(None, spec['text'] or 'x')
    pi._type = PaymentIdentifierType.LNADDR if spec['text'] else PaymentIdentifierType.LNURLP
    pi.emaillike = spec['text']
    pi.lnurl = spec['first']
    pi.lnurl_data = LNURL6Data(callback_url=spec['callback'], max_sendable_sat=spec['hi'], min_sendable_sat=spec['lo'],
                               metadata_plaintext='coffee', comment_allowed=spec['comment'])
    pi.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
    return pi


class Parser(QObject):  # QEInvoiceParser's signal PaymentFlow opens the page on
    lnurlPayResolved = pyqtSignal([object], arguments=['pi'])


'''

_WALLET = (
    '    def lightningCanSend(self): return QEAmount(amount_sat=250000, parent=self)',
    '    def lightningCanSend(self): return QEAmount(amount_sat=250000, parent=self)\n'
    '    wallet = types.SimpleNamespace(lnworker=None)   # what a session keys on\n'
    '    def lightning_can_send_msat(self): return 250000000\n'
    '    paymentFailed = pyqtSignal(str, str)   # the general error dialog (PaymentFlow.onPaymentFailed)')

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
    TestCase { id: tc; when: false; name: 'lnurlpay' }
    // main.qml after the person's «Yes»
    function handleAuthRequired(obj, method, message) { Qt.callLater(function() { obj.authProceed() }) }

    StackView {
        id: stackView
        anchors.fill: parent
        initialItem: Item {}
    }
    Connections {
        target: standInParser
        function onLnurlPayResolved(pi) { stackView.push(Qt.resolvedUrl('LnurlPayPage.qml'), { pi: pi }) }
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
    function typeInto(name, text) {
        var it = _named(name)
        var f = it.btcfield !== undefined ? it.btcfield : (it.field !== undefined ? it.field : it)
        f.forceActiveFocus()
        f.selectAll()
        for (var i = 0; i < text.length; i++)
            tc.keyClick(text[i])
        tc.wait(50)
    }
    // another page over the payment's (the stack hides the page under it); back pops it
    Component { id: coverPage; Item {} }
    function cover() { stackView.push(coverPage) }
    // the outcome's box and the part of the page's Flickable in view, in the window
    function outcomeGeometry() {
        var st = _named('lnurlStatus')
        var f = st.parent
        while (f && !(f.contentY !== undefined && f.contentHeight !== undefined && f.originY !== undefined))
            f = f.parent
        var y = st.mapToItem(app.contentItem, 0, 0).y, v = f.mapToItem(app.contentItem, 0, 0).y
        return JSON.stringify({ shown: _shown(st), bottom: y + st.height, viewTop: v, viewBottom: v + f.height,
                                overflows: f.contentHeight > f.height, contentY: f.contentY })
    }
    function paysKey(k) { var p = _page(); return JSON.stringify(p ? p.paysKey(k) : null) }
    function state() {
        var r = { depth: stackView.depth }
        var names = %NAMES%
        for (var i = 0; i < names.length; i++) {
            var it = _named(names[i])
            r[names[i]] = it === null ? null : {
                shown: _shown(it), text: it.text === undefined ? '' : '' + it.text, enabled: it.enabled,
                read: it.text === undefined ? '' : _read(it.text), label: it.label === undefined ? '' : '' + it.label,
                readOnly: it.readOnly === undefined ? null : it.readOnly,
                supporting: it.supportingText === undefined ? '' : it.supportingText }
        }
        return JSON.stringify(r)
    }
}
'''

_TAIL = r'''
def obj():
    if not PAGES:
        return None
    op = PAGES[-1]
    try:
        return {'amountSat': op.amount.satsInt, 'comment': op.comment, 'canPay': op.canPay, 'state': op.state}
    except RuntimeError:
        return None


results = []
DIALOGS = []
objs[2]._w.paymentFailed.connect(lambda key, text: DIALOGS.append([key, text]))
for step in args['steps']:
    del CALLS[:]
    if 'open' in step:
        PARSER.lnurlPayResolved.emit(request(args['requests'][step['open']]))
    for _ in range(30):
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
    if 'type' in step:
        w.typeInto(step['type'][0], step['type'][1])
    if 'click' in step:
        w.click(step['click'])
    if step.get('cover'):
        w.cover()
    # the press's run ends as LnurlPayment.run ends it: ('refused', text) or ('ok', paid); a paid press's hash is listed
    # after it (paysKey reads the list; the stand-in wallet has no Lightning worker to read a hash's status)
    if 'finish' in step:
        kind, value = step['finish']
        SESSIONS[-1]._finish((kind, value))
    if 'hash' in step:
        SESSIONS[-1].hashes.append(step['hash'])
    if step.get('back'):
        w.back()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.6:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
    r = json.loads(w.state())
    if 'paysKey' in step:
        r['paysKey'] = [json.loads(w.paysKey(k)) for k in step['paysKey']]
    if step.get('geometry'):
        r['geometry'] = json.loads(w.outcomeGeometry())
    r['dialogs'] = list(DIALOGS)
    r['calls'] = [list(x) for x in CALLS]
    r['presses'] = [list(x) for x in PRESSES]
    r['gone'] = [bool(s.hooks.gone) for s in SESSIONS]
    r['object'] = obj()
    results.append(r)
print('JSON ' + json.dumps({'results': results}), flush=True)
os._exit(0)
'''


# the scene's translator knows no plural forms: it is given English's form of many, as the app's catalog has it
PLURAL = ['LnurlPayRequestDialog', '%1 character remaining', '%1 characters remaining']


def run(steps, height=860):
    script = _SCRIPT
    for old, new in _STAND_INS + (_WALLET, _UNITS):
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    anchor_class = 'class Wallet(QObject):'
    anchor_reg = "qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')  # (as qeapp.py registers it)\n"
    anchor_ctx = "ctx.setContextProperty('FixedFont', 'PT Mono')\n"
    for anchor in (anchor_class, anchor_reg, anchor_ctx):
        assert script.count(anchor) == 1, anchor
    script = script.replace(anchor_class, _REAL + anchor_class, 1)
    script = script.replace(anchor_reg, anchor_reg + "qmlRegisterType(RecordedLnurlPay, 'org.electrum', 1, 0, 'LnurlPay')\n", 1)
    script = script.replace(anchor_ctx, anchor_ctx + "PARSER = Parser()\nctx.setContextProperty('standInParser', PARSER)\n", 1)
    script = script[:script.index('results = []')] + _TAIL
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(_SCENE.replace('%NAMES%', json.dumps(NAMES)).replace('%WIDTH%', str(WIDTH))
                .replace('%HEIGHT%', str(height)))
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': 100, 'phone': 1.0, 'ru': [PLURAL], 'steps': steps, 'requests': REQUESTS}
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
    print('LNURL-PAY-REAL-PAGE', json.dumps(out['results']))
    return out['results']


KEY = 'ab' * 32
STEPS = [
    # R1 (0-9)
    {'open': 'address'},                                                                # 0
    {'type': ['lnurlAmountField', '0.00007']},                                          # 1
    {'type': ['lnurlComment', '  tip  ']},                                              # 2
    {'click': 'lnurlPay'},                                                              # 3
    {'finish': ['refused', T_REFUSED]},                                                 # 4
    {'click': 'lnurlPay'},                                                              # 5
    {'hash': KEY, 'finish': ['ok', True], 'paysKey': [KEY, 'cd' * 32]},                 # 6
    {'click': 'lnurlPay'},                                                              # 7  («Done»)
    # R2 (8-10)
    {'open': 'idn'},                                                                    # 8
    {'click': 'lnurlPay'},                                                              # 9
    {'back': True},                                                                     # 10
]


# R3 in a window as short as a phone's page above a keyboard: the outcome, the last item of the content, lies below the view
HEIGHT_SHORT = 420
STEPS_SHORT = [
    {'open': 'address', 'geometry': True},                                              # 0
    {'type': ['lnurlAmountField', '0.00007']},                                          # 1
    {'click': 'lnurlPay'},                                                              # 2
    {'finish': ['refused', T_REFUSED], 'geometry': True},                               # 3
    {'click': 'lnurlPay'},                                                              # 4
    {'cover': True},                                                                    # 5
    {'finish': ['refused', T_REFUSED]},                                                 # 6  (while covered)
    {'back': True, 'geometry': True},                                                   # 7
]


def shown(r, name):
    return r[name] is not None and r[name]['shown']


class TestLnurlPayPageWithItsObject(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run(STEPS)

    def test_r1_rows(self):
        r = self.r[0]
        self.assertEqual((('Recipient', 'pay@coffee.example'), ('Provider', 'other.example')),
                         ((r['lnurlRecipient']['label'], r['lnurlRecipient']['text']),
                          (r['lnurlProvider']['label'], r['lnurlProvider']['text'])))

    def test_r1_the_typed_amount_and_comment(self):
        r = self.r[2]
        self.assertEqual((7_000, '  tip  ', '7 characters remaining', True),
                         (r['object']['amountSat'], r['object']['comment'], r['lnurlComment']['supporting'],
                          r['lnurlPay']['enabled']))

    def test_r1_the_press(self):
        r = self.r[3]
        self.assertEqual([[7_000, 'tip']], r['presses'])
        self.assertEqual((True, True, True, False, 'Hide', 'requesting'),
                         (r['lnurlAmountField']['readOnly'], r['lnurlComment']['readOnly'], shown(r, 'lnurlProgress'),
                          shown(r, 'lnurlPay'), r['lnurlCancel']['text'], r['object']['state']))

    def test_r1_a_refusal_then_pay_again(self):
        refused, again = self.r[4], self.r[5]
        self.assertEqual((T_REFUSED, True, 'Pay...', False, 7_000, '  tip  '),
                         (refused['lnurlStatus']['text'], refused['lnurlPay']['enabled'], refused['lnurlPay']['text'],
                          refused['lnurlAmountField']['readOnly'], refused['object']['amountSat'],
                          refused['object']['comment']))
        self.assertEqual([[7_000, 'tip'], [7_000, 'tip']], again['presses'])

    def test_r1_paid(self):
        r = self.r[6]
        self.assertEqual(('Payment succeeded', 'Done', True, False, [True, False], 1),
                         (r['lnurlStatus']['text'], r['lnurlPay']['text'], r['lnurlPay']['enabled'],
                          shown(r, 'lnurlCancel'), r['paysKey'], r['depth'] - 1))
        self.assertEqual(1, self.r[7]['depth'])   # «Done» left the page

    def test_r2_idn_and_fixed(self):
        r = self.r[8]
        self.assertEqual((False, 'xn--80akn5b.example', 'Amount to send', '0.00000900BTC', False),
                         (shown(r, 'lnurlRecipient'), r['lnurlProvider']['text'], r['lnurlAmount']['label'],
                          r['lnurlAmount']['read'], shown(r, 'lnurlAmountField')))

    def test_r2_the_press_and_back(self):
        pressed, left = self.r[9], self.r[10]
        self.assertEqual([900, None], pressed['presses'][-1])
        self.assertEqual(([['leave']], 1, True), (left['calls'][:1], left['depth'], left['gone'][-1]))


class TestTheOutcomeInViewAndUnderAnotherPage(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run(STEPS_SHORT, height=HEIGHT_SHORT)

    def assert_in_view(self, g):
        self.assertEqual((True, True), (g['shown'], g['overflows']), g)   # (the premise: the content is longer than the view)
        self.assertEqual((True, True), (g['bottom'] <= g['viewBottom'] + 0.5, g['bottom'] > g['viewTop']), g)

    def test_r3_a_failure_is_brought_into_view(self):
        self.assertEqual(T_REFUSED, self.r[3]['lnurlStatus']['text'])
        self.assert_in_view(self.r[3]['geometry'])

    def test_r3_a_failure_under_another_page(self):
        # V17: the page is covered, not gone — no general dialog; back on top it shows its outcome, in view
        self.assertEqual(([], 3), (self.r[6]['dialogs'], self.r[6]['depth']))
        r = self.r[7]
        self.assertEqual(([], 2, T_REFUSED, True), (r['dialogs'], r['depth'], r['lnurlStatus']['text'],
                                                    r['lnurlPay']['enabled']))
        self.assert_in_view(r['geometry'])
