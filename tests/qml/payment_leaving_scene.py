"""Platurum, track offer-parity (BR-682): what the two payment pages' cells of LEAVING share — the offer page
(test_offer_pay_leaving.py) and the page of a Lightning address (test_lnurl_pay_leaving.py). Each is the REAL page over its
REAL object in a real StackView with the Material transition: the scene and the stand-ins of that page's *_real_page file,
with the ways off the stack added here and a driver of its own (TAIL).

A case is a list of operations on a page opened for it; the case's result holds the general dialogs it opened
(QEWallet.paymentFailed, which PaymentFlow.onPaymentFailed shows), what the page's object holds at the end, and what each
`read` found at its moment. The operations:
  open · pay (the button) · cover (another page over this one) · wait ms · asking (the offer's question opens)
  pop (back, the arrow) · leaveButton («Hide» / «Cancel») · replaceTop · onRoot (replace(get(1)): this page taken from
  under the page above it) · clear
  moving ms: as wait, then the stack must still be in its transition. A stall of the machine can end it first: the whole
  case is then played again on a fresh page, at most ATTEMPTS times, and after that fails by that name (`missed`)
  fail / paid: the press ends through its session (_finish) and the hub, on the Qt thread: delivered at once
  failElsewhere: the same on another thread: emitted now, delivered with the next events (as from the asyncio thread)
  read
"""

QML = r'''
    function back() { stackView.pop() }
    function replaceTop() { stackView.replace(stackView.currentItem, coverPage) }
    function onRoot() { stackView.replace(stackView.get(1), coverPage) }
    function clearAll() { stackView.clear() }
    function busy() { return stackView.busy }
    function toRoot() {
        while (stackView.depth > 1)
            stackView.pop(StackView.Immediate)
        if (stackView.depth === 0)
            stackView.push(coverPage, StackView.Immediate)
    }
'''

# the snackbar of a paid payment, as main.qml shows it (the LNURL page's scene has it already)
SNACKBAR = r'''
    NotificationPopup { id: popup; width: parent.width }
    function paymentSucceeded(key) {
        popup._hide = true
        popup.showPaymentSucceeded('w', key, ({}), 'Payment succeeded')
        return JSON.stringify(!popup._hide)
    }

'''


def scene(base: str) -> str:
    back = "    function back() { stackView.pop() }\n"
    stack = "    StackView {\n        id: stackView\n"
    assert base.count(back) == 1 and base.count(stack) == 1
    base = base.replace(back, QML, 1)
    return base if 'NotificationPopup {' in base else base.replace(stack, SNACKBAR + stack, 1)


TAIL = r'''
import threading
from electrum.lnutil import RecipientUnavailable

ATTEMPTS = 5
KEY = 'ab' * 32
DIALOGS = []
objs[2]._w.paymentFailed.connect(lambda key, text: DIALOGS.append([key, text]))


class Missed(Exception):
    pass


def spin(ms):
    t0 = time.monotonic()
    while True:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 5)
        if (time.monotonic() - t0) * 1000 >= ms:
            return
        time.sleep(0.001)


def held(page):
    """what the page's object holds (None once it is deleted)"""
    try:
        return {'state': page.state, 'outcome': page.outcomeText, 'asking': getattr(page, 'asking', None)}
    except RuntimeError:
        return None


def play(ops, spec):
    del CALLS[:], DIALOGS[:]
    reads = []
    page = session = None
    for op in ops:
        name, *arg = op if isinstance(op, list) else [op]
        if name == 'open':
            opened()
            spin(500)
            page = PAGES[-1]
        elif name == 'pay':
            w.click(spec['pay'])
            spin(50)
            session = page._session
        elif name == 'cover':
            w.cover()
        elif name == 'wait':
            spin(arg[0])
        elif name == 'moving':
            spin(arg[0])
            if not w.busy():
                raise Missed(f'the transition was over {arg[0]} ms after its start')
        elif name == 'asking':
            page._set_asking(True)
            spin(50)
        elif name == 'pop':
            w.back()
        elif name == 'leaveButton':
            w.click(spec['leave'])
        elif name in ('replaceTop', 'onRoot'):
            getattr(w, name)()
        elif name == 'clear':
            w.clearAll()
        elif name == 'fail':
            session._finish(FAILURE)
        elif name == 'paid':
            session._finish(('ok', True))
            session.hashes.append(KEY)   # (listed after: the stand-in wallet has no Lightning worker to read it in)
        elif name == 'failElsewhere':
            t = threading.Thread(target=session._finish, args=(FAILURE,))
            t.start()
            t.join()
        elif name == 'succeeded':
            reads.append({'snackbar': json.loads(w.paymentSucceeded(KEY))})
        elif name == 'read':
            reads.append({'object': held(page), 'busy': bool(w.busy()), 'dialogs': len(DIALOGS)})
        else:
            raise AssertionError(name)
    spin(600)
    page_text = json.loads(w.state()).get(spec['status'])
    return {'reads': reads, 'dialogs': list(DIALOGS), 'object': held(page), 'busy': bool(w.busy()),
            'status': page_text and [page_text['shown'], page_text['text']],
            'calls': [list(c) for c in CALLS if c[0] in ('leave', 'answer')],
            'gone': bool(session is not None and session.hooks.gone)}


results = {}
for name, ops in args['steps']['cases'].items():
    for attempt in range(ATTEMPTS):
        try:
            r = play(ops, args['steps']['spec'])
        except Missed as e:
            r = {'missed': f'{name}: {e}, {attempt + 1} times'}
        # (whatever is left of the case: its press ended, its page off the stack)
        live = PAGES[-1]._session
        if live is not None and not live.returned:
            live._finish(FAILURE)
        w.toRoot()
        spin(100)
        if 'missed' not in r:
            break
    results[name] = r
print('JSON ' + json.dumps({'results': results}), flush=True)
os._exit(0)
'''


DELAYS = (0, 50, 100, 150)   # ms after the way out began, the exit animation running
T_FAILED = 'nope (cell)'

RUN = ['open', 'pay']
CASES = {f'fail {d} ms after back': RUN + ['pop', ['moving', d], 'read', 'fail', 'read'] for d in DELAYS}
CASES |= {
    'fail 600 ms after back': RUN + ['pop', ['wait', 600], 'read', 'fail', 'read'],
    'fail during the exit: button': RUN + ['leaveButton', ['moving', 50], 'fail', 'read'],
    'fail during the exit: replaced on top': RUN + ['replaceTop', ['moving', 50], 'fail', 'read'],
    'emitted before back, delivered after': RUN + ['failElsewhere', 'read', 'pop', 'read', ['moving', 20], 'read'],
    'on the page, then back': RUN + ['fail', 'read', 'pop'],
    'covered, back': RUN + ['cover', ['wait', 600], 'fail', 'read', 'pop'],
    'being covered, back': RUN + ['cover', ['moving', 50], 'fail', 'read', ['wait', 600], 'pop'],
    'taken from under another page': RUN + ['cover', ['wait', 600], 'onRoot', 'fail', 'read'],
    'cleared': RUN + ['clear', 'fail', 'read'],
    'paid during the exit': RUN + ['pop', ['moving', 50], 'paid', 'read', 'succeeded'],
}


class LeavingCells:
    """the cells of both pages; a subclass gives `r` (the cases played), `failure` (the text of its press's failure)"""
    r = None
    failure = None

    def case(self, name):
        r = self.r[name]
        self.assertNotIn('missed', r)
        return r

    def assert_only_the_dialog(self, r):
        """told by the general dialog, once; the page, still sliding or gone, was told nothing (E3)"""
        self.assertEqual([['', self.failure]], r['dialogs'])
        delivered = r['reads'][-1]
        self.assertEqual(1, delivered['dialogs'])
        self.assertIn((delivered['object'] or {'state': None})['state'], ('requesting', None))
        self.assertEqual('', (delivered['object'] or {'outcome': ''})['outcome'])

    def assert_only_the_page(self, r):
        self.assertEqual(([], [True, self.failure], 'done'), (r['dialogs'], r['status'], r['object']['state']))

    def test_a_failure_during_the_exit_animation(self):
        for d in DELAYS:
            with self.subTest(ms=d):
                r = self.case(f'fail {d} ms after back')
                self.assertEqual((True, True), (r['reads'][0]['busy'], r['reads'][1]['busy']))
                # (the page's object is there, sliding out: it was not told)
                self.assertEqual(('requesting', ''), (r['reads'][1]['object']['state'], r['reads'][1]['object']['outcome']))
                self.assert_only_the_dialog(r)

    def test_a_failure_after_the_exit(self):
        r = self.case('fail 600 ms after back')
        self.assertFalse(r['reads'][0]['busy'])
        self.assert_only_the_dialog(r)

    def test_each_way_out(self):
        for way in ('button', 'replaced on top'):
            with self.subTest(way=way):
                r = self.case(f'fail during the exit: {way}')
                self.assertEqual((True, 'requesting'), (r['reads'][0]['busy'], r['reads'][0]['object']['state']))
                self.assert_only_the_dialog(r)

    def test_emitted_before_the_exit_delivered_after(self):
        r = self.case('emitted before back, delivered after')
        # (the premise: neither before the way out nor in its call had anybody been told)
        self.assertEqual([0, 0], [x['dialogs'] for x in r['reads'][:2]])
        self.assertEqual(['requesting', 'requesting'], [x['object']['state'] for x in r['reads'][:2]])
        self.assert_only_the_dialog(r)

    def test_told_on_the_page_then_left(self):
        r = self.case('on the page, then back')
        self.assertEqual(('done', self.failure, 0),
                         (r['reads'][0]['object']['state'], r['reads'][0]['object']['outcome'], r['reads'][0]['dialogs']))
        self.assertEqual(([], True), (r['dialogs'], r['gone']))

    def test_a_covered_page_keeps_its_outcome(self):
        for name in ('covered, back', 'being covered, back'):
            with self.subTest(name):
                r = self.case(name)
                self.assertEqual(('done', 0), (r['reads'][0]['object']['state'], r['reads'][0]['dialogs']))
                self.assert_only_the_page(r)
                self.assertEqual(([], False), (r['calls'], r['gone']))

    def test_taken_from_under_another_page_or_cleared(self):
        # no exit animation, no `deactivating` when it is taken off: `removed` alone tells the page (plan D1, check N2)
        for name in ('taken from under another page', 'cleared'):
            with self.subTest(name):
                self.assert_only_the_dialog(self.case(name))

    def test_paid_during_the_exit(self):
        r = self.case('paid during the exit')
        self.assertEqual(([], '', {'snackbar': True}),
                         (r['dialogs'], r['reads'][0]['object']['outcome'], r['reads'][1]))
