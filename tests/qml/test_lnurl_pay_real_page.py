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
Fix round 1 (the buttons are pressed: a real mouse click in the middle of the item, `tap`):
- R1 too: after the payment the fields stay read-only (P5); the REAL NotificationPopup, told of the payment as main.qml
  tells it, stays hidden for this page's payment while the page is on top, shows for another payment, and shows for this
  one once «Done» left the page (P2, BR-656: the outcome once).
- R4 «Can send» falls to 0 while the authentication is open (review A1): the page is back to editing — «Pay...» there
  and off, the reason in the place above it (BR-680; the status line hidden), no progress, no press; «Can send» back:
  «Pay...» on, one press; «Hide» while it runs leaves the page and its press goes on (P3); «Cancel» on a page just
  opened leaves it.
- R5 a service whose numbers are past the page's types (review A6): a maximum of 2^63 sat and a comment limit of −1 —
  the range up to 21 000 000 BTC, no comment field, «Pay...» on; a fixed 2^63 sat and a comment limit of 2^31 —
  21 000 000 BTC and why «Pay...» is off.
- R6 (review P7) the whole path from the keys to the core's send: the REAL QEConfig in sat, the REAL QEWallet of a
  restored testnet wallet (its «Can send» given, 250 000 sat: it has no channels), the app's asyncio thread, the real
  press, the real LNWallet.pay_invoice with only its network steps replaced (pay_to_node records its amount and finds no
  route); the service answers an invoice for the amount it is asked. «7000», «0.00005» (bitcoins typed into the sat
  field, BR-618) and «100000» typed — 7 000 000, 5 000 000 and 100 000 000 msat asked and sent, the core's reason on the
  page each time; «00150» (no amount), 99 and 100001 (out of the range) — «Pay...» off.
- Every scene: no exception of a slot or a property getter (in the app without a hook one ends the process).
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
NAMES = ['lnurlRecipient', 'lnurlProvider', 'lnurlAmount', 'lnurlRange', 'lnurlAmountField', 'lnurlComment',
         'lnurlStatus', 'lnurlProgress', 'lnurlPay', 'lnurlCancel']

REQUESTS = {
    'address': dict(text='pay@coffee.example', first='https://coffee.example/.well-known/lnurlp/pay',
                    callback='https://trusted.example@other.example:8443/cb', lo=100, hi=100_000, comment=10),
    'idn': dict(text=None, first='https://кафе.example/lnurlp/1', callback='https://кафе.example/cb', lo=900, hi=900,
                comment=0),
    # (recipients of their own: the hidden press of R4 still holds 'address')
    'open numbers': dict(text='tea@coffee.example', first='https://coffee.example/.well-known/lnurlp/tea',
                         callback='https://coffee.example/cb', lo=1, hi=9_223_372_036_854_775_808, comment=-1),
    'fixed numbers': dict(text='cake@coffee.example', first='https://coffee.example/.well-known/lnurlp/cake',
                          callback='https://coffee.example/cb', lo=9_223_372_036_854_775_808,
                          hi=9_223_372_036_854_775_808, comment=2_147_483_648),
}
T_OVER = 'This is more than you can send over Lightning right now.'
SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'   # (as test_lnurl_amount.py)

_REAL = r'''
import types
from electrum.gui.qml import qelnurlpay
from electrum.gui.qml.qelnurlpay import QELnurlPay
from electrum.lnurl import LNURL6Data
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType

PAGES, PRESSES, SESSIONS = [], [], []
PY_ERRORS = []   # an exception a slot or a property getter raised (without a hook PyQt ends the process)


def _python_error(kind, value, tb):
    PY_ERRORS.append(kind.__name__ + ': ' + str(value)[:200])
    sys.__excepthook__(kind, value, tb)


sys.excepthook = _python_error
AT_AUTH = []   # what happens while the authentication is open (called once, before authProceed)
ASKED, SENT = [], []   # R6: the amounts (msat) the service was asked for and the core was told to send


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
if not args.get('whole'):
    qelnurlpay.asyncio = types.SimpleNamespace(run_coroutine_threadsafe=scheduled)
    qelnurlpay.get_asyncio_loop = lambda: None


def whole_wallet():
    """R6: the QEWallet of a restored wallet, its asyncio loop on its own thread as in the app"""
    import tempfile
    from electrum import constants, util
    from electrum.lnutil import NoPathFound
    from electrum.network import Network as CoreNetwork
    from electrum.simple_config import SimpleConfig
    from electrum.gui.qml.qewallet import QEWallet
    from tests import restore_wallet_from_text__for_unittest
    from tests.explain_next_helpers import bolt11
    constants.BitcoinTestnet.set_as_network()
    util.create_and_start_event_loop()
    config = SimpleConfig({'electrum_path': tempfile.mkdtemp()})
    config.BTC_AMOUNTS_DECIMAL_POINT = 0   # sat
    core = restore_wallet_from_text__for_unittest(args['seed'], path=None, config=config)['wallet']
    core.db.put('stored_height', 1010)

    async def no_wait():
        return None

    async def pay_to_node(**kw):
        SENT.append(int(kw['amount_to_pay']))
        raise NoPathFound()

    async def service(method, url, **kw):
        msat = int(kw['params']['amount'])
        ASKED.append(msat)
        return json.dumps({'pr': bolt11(amount_msat=msat)})
    core.lnworker._wait_for_chain_tip = no_wait
    core.lnworker.pay_to_node = pay_to_node
    CoreNetwork.async_send_http_on_proxy = staticmethod(service)
    QEWallet.lightning_can_send_msat = lambda self: 250_000_000   # (a wallet without channels sends nothing)
    return QEWallet(core)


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

    @pyqtSlot()
    def authAnswered(self):   # the person has typed the password: what happened meanwhile, then authProceed
        while AT_AUTH:
            AT_AUTH.pop()()


'''

_WALLET = (
    '    def lightningCanSend(self): return QEAmount(amount_sat=250000, parent=self)',
    '    def lightningCanSend(self): return QEAmount(amount_sat=self.canSendSat, parent=self)\n'
    '    canSendSat = 250000\n'
    '    def setCanSend(self, sat):   # a peer went offline or came back: the wallet tells it (balanceChanged)\n'
    '        self.canSendSat = sat\n'
    '        self.balanceChanged.emit()\n'
    '    wallet = types.SimpleNamespace(lnworker=None)   # what a session keys on\n'
    '    def lightning_can_send_msat(self): return self.canSendSat * 1000\n'
    '    paymentFailed = pyqtSignal(str, str)   # the general error dialog (PaymentFlow.onPaymentFailed)')

_UNITS = (
    "        return QEAmount(amount_sat=int(round(float(t) * 1e8)) if t not in ('', '.') else 0, parent=self)",
    "        sat = int(round(float(t) * 1e8)) if t not in ('', '.') else 0\n"
    "        return QEAmount(amount_sat=sat, amount_msat=sat * 1000, parent=self)")

# R6: the app's own Config (in sat) and wallet in the place of the stand-ins
_WHOLE = (
    ("objs = [Config(args['setting']), AppController(args['phone']), Daemon(), Network()]",
     "from electrum.gui.qml.qeconfig import QEConfig\n"
     "WALLET = whole_wallet()\n"
     "objs = [QEConfig(WALLET.wallet.config), AppController(args['phone']), Daemon(), Network()]"),
    ("        self._w = Wallet()", "        self._w = WALLET"),
)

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
    function handleAuthRequired(obj, method, message) {
        Qt.callLater(function() { standInParser.authAnswered(); obj.authProceed() })
    }
    // main.qml's snackbar, and its call on the core's payment_succeeded; was it shown?
    NotificationPopup { id: popup; width: parent.width }
    function paymentSucceeded(key) {
        popup._hide = true
        popup.showPaymentSucceeded('w', key, ({}), 'Payment succeeded')
        return JSON.stringify(!popup._hide)
    }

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
    function tap(name) { tc.mouseClick(_named(name)) }   // the press of a person: where the button is drawn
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
}
'''

_TAIL = r'''
def obj():
    if not PAGES:
        return None
    op = PAGES[-1]
    try:
        return {'amountSat': op.amount.satsInt, 'comment': op.comment, 'canPay': op.canPay, 'state': op.state,
                'outcome': op.outcomeText}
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
    if 'canSendAtAuth' in step:
        AT_AUTH.append(lambda sat=step['canSendAtAuth']: objs[2]._w.setCanSend(sat))
    if 'canSend' in step:
        objs[2]._w.setCanSend(step['canSend'])
    if 'tap' in step:
        w.tap(step['tap'])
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
    while 'until' in step and time.monotonic() - t0 < 30:   # R6: the press runs on the asyncio thread
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
        if (obj() or {}).get('state') == step['until']:
            break
    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.6:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
    r = json.loads(w.state())
    if 'paysKey' in step:
        r['paysKey'] = [json.loads(w.paysKey(k)) for k in step['paysKey']]
    if 'succeeded' in step:
        r['snackbar'] = [json.loads(w.paymentSucceeded(k)) for k in step['succeeded']]
    if step.get('geometry'):
        r['geometry'] = json.loads(w.outcomeGeometry())
    r['dialogs'] = list(DIALOGS)
    r['calls'] = [list(x) for x in CALLS]
    r['presses'] = [list(x) for x in PRESSES]
    r['gone'] = [bool(s.hooks.gone) for s in SESSIONS]
    r['object'] = obj()
    r['asked'], r['sent'], r['pyErrors'] = list(ASKED), list(SENT), list(PY_ERRORS)
    results.append(r)
print('JSON ' + json.dumps({'results': results}), flush=True)
os._exit(0)
'''


# the scene's translator knows no plural forms: it is given English's form of many, as the app's catalog has it
PLURAL = ['LnurlPayRequestDialog', '%1 character remaining', '%1 characters remaining']


def run(steps, height=860, whole=False, scene=_SCENE, tail=_TAIL):
    script = _SCRIPT
    for old, new in _STAND_INS + (_WALLET, _UNITS) + (_WHOLE if whole else ()):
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
    script = script[:script.index('results = []')] + tail
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(scene.replace('%NAMES%', json.dumps(NAMES)).replace('%WIDTH%', str(WIDTH))
                .replace('%HEIGHT%', str(height)))
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': 100, 'phone': 1.0, 'ru': [PLURAL], 'steps': steps, 'requests': REQUESTS, 'whole': whole,
                'seed': SEED}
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
    {'hash': KEY, 'finish': ['ok', True], 'paysKey': [KEY, 'cd' * 32], 'succeeded': [KEY, 'cd' * 32]},   # 6
    {'click': 'lnurlPay', 'succeeded': [KEY]},                                          # 7  («Done»)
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


# R4 (0-7), R5 (8-9)
STEPS_FIX = [
    {'open': 'address'},                                                                # 0
    {'type': ['lnurlAmountField', '0.00007']},                                          # 1
    {'tap': 'lnurlPay', 'canSendAtAuth': 0},                                            # 2
    {'canSend': 250_000},                                                               # 3
    {'tap': 'lnurlPay'},                                                                # 4
    {'tap': 'lnurlCancel'},                                                             # 5  («Hide»)
    {'open': 'idn'},                                                                    # 6
    {'tap': 'lnurlCancel'},                                                             # 7  («Cancel»)
    {'open': 'open numbers'},                                                           # 8
    {'open': 'fixed numbers'},                                                          # 9
]


# R6, in sat
STEPS_WHOLE = [
    {'open': 'address'},                                                                # 0
    {'type': ['lnurlAmountField', '7000']},                                             # 1
    {'tap': 'lnurlPay', 'until': 'done'},                                               # 2
    {'type': ['lnurlAmountField', '0.00005']},                                          # 3
    {'tap': 'lnurlPay', 'until': 'done'},                                               # 4
    {'type': ['lnurlAmountField', '00150']},                                            # 5
    {'type': ['lnurlAmountField', '99']},                                               # 6
    {'type': ['lnurlAmountField', '100001']},                                           # 7
    {'type': ['lnurlAmountField', '100000']},                                           # 8
    {'tap': 'lnurlPay', 'until': 'done'},                                               # 9
]


def shown(r, name):
    return r[name] is not None and r[name]['shown']


class _NoPythonError:

    def test_no_python_error(self):
        self.assertEqual([], self.r[-1]['pyErrors'])


class TestLnurlPayPageWithItsObject(_NoPythonError, unittest.TestCase):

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

    def test_r1_read_only_once_paid(self):
        r = self.r[6]
        self.assertEqual(('done', True, True), (r['object']['state'], r['lnurlAmountField']['readOnly'],
                                                r['lnurlComment']['readOnly']))

    def test_r1_the_snackbar_knows_the_page_that_paid(self):
        self.assertEqual(([False, True], [True]), (self.r[6]['snackbar'], self.r[7]['snackbar']))

    def test_r2_idn_and_fixed(self):
        r = self.r[8]
        self.assertEqual((False, 'xn--80akn5b.example', 'Amount to send', '0.00000900BTC', False),
                         (shown(r, 'lnurlRecipient'), r['lnurlProvider']['text'], r['lnurlAmount']['label'],
                          r['lnurlAmount']['read'], shown(r, 'lnurlAmountField')))

    def test_r2_the_press_and_back(self):
        pressed, left = self.r[9], self.r[10]
        self.assertEqual([900, None], pressed['presses'][-1])
        self.assertEqual(([['leave']], 1, True), (left['calls'][:1], left['depth'], left['gone'][-1]))


class TestTheOutcomeInViewAndUnderAnotherPage(_NoPythonError, unittest.TestCase):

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


class TestCanSendFallsAndTheWaysOut(_NoPythonError, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run(STEPS_FIX)

    def test_r4_can_send_falls_during_the_authentication(self):
        r = self.r[2]
        self.assertEqual(('edit', True, 'Pay...', False, T_OVER, False, False, 'Cancel', []),
                         (r['object']['state'], shown(r, 'lnurlPay'), r['lnurlPay']['text'], r['lnurlPay']['enabled'],
                          r['payReason']['text'], shown(r, 'lnurlProgress'), r['lnurlAmountField']['readOnly'],
                          r['lnurlCancel']['text'], r['presses']))
        self.assertEqual((True, False, False), (shown(r, 'payReason'), shown(r, 'payAmount'), shown(r, 'lnurlStatus')))

    def test_r4_can_send_is_back(self):
        back, pressed = self.r[3], self.r[4]
        self.assertEqual((True, False, 7_000), (back['lnurlPay']['enabled'], shown(back, 'lnurlStatus'),
                                                back['object']['amountSat']))
        self.assertEqual(([[7_000, None]], 'requesting'), (pressed['presses'], pressed['object']['state']))

    def test_r4_hide_and_cancel_leave(self):
        running, hidden, opened, cancelled = self.r[4:8]
        self.assertEqual((('Hide', 2, [False]), (1, [True])),
                         ((running['lnurlCancel']['text'], running['depth'], running['gone']),
                          (hidden['depth'], hidden['gone'])))
        self.assertEqual((('Cancel', 2), (1, [[7_000, None]])),
                         ((opened['lnurlCancel']['text'], opened['depth']), (cancelled['depth'], cancelled['presses'])))

    def test_r5_numbers_past_the_pages_types(self):
        free, fixed = self.r[8], self.r[9]
        self.assertEqual(('Amountmustbebetween0.00000001and21000000.00000000BTC', False, True),
                         (free['lnurlRange']['read'], shown(free, 'lnurlComment'), free['lnurlPay']['enabled']))
        self.assertEqual(('21000000.00000000BTC', '2147483647 characters remaining', False, T_OVER),
                         (fixed['lnurlAmount']['read'], fixed['lnurlComment']['supporting'],
                          fixed['lnurlPay']['enabled'], fixed['payReason']['text']))
        self.assertEqual((True, False), (shown(fixed, 'payReason'), shown(fixed, 'lnurlStatus')))


class TestTypedToTheCoresSend(_NoPythonError, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run(STEPS_WHOLE, whole=True)

    def test_r6_the_typed_amount_is_asked_and_sent(self):
        self.assertEqual([7_000, 5_000, 100_000], [self.r[i]['object']['amountSat'] for i in (1, 3, 8)])
        expected = [7_000_000, 5_000_000, 100_000_000]   # msat
        self.assertEqual([(expected[:n], expected[:n]) for n in (1, 2, 3)],
                         [(self.r[i]['asked'], self.r[i]['sent']) for i in (2, 4, 9)])
        self.assertEqual([('done', 'No path found', True)] * 3,
                         [(self.r[i]['object']['state'], self.r[i]['lnurlStatus']['text'],
                           self.r[i]['lnurlPay']['enabled']) for i in (2, 4, 9)])
        self.assertEqual([], self.r[9]['dialogs'])

    def test_r6_what_is_no_amount_of_this_request(self):
        self.assertEqual([False, False, False, True], [self.r[i]['lnurlPay']['enabled'] for i in (5, 6, 7, 8)])
