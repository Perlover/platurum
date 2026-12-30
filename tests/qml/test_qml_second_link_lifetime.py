"""Platurum, track second-link (BR-822, plan v2 D1, D3, D11, D12), C11: the invoice object of an invoice page goes with the
page. An object made by QML of a class written in Python has two halves — Python's (the invoice, its timer, its place among the
listeners of the wallet's events) and QML's (what the page's bindings hold): both are counted.

Behaviour: the scene and the stand-ins of test_qml_second_link.py (its docstring). `halves`: the Python objects of the
classes QEInvoice / QEInvoiceParser that exist, by weak references taken when each was made; `live`: those whose Qt side is
not deleted; `shells`: the QML objects of the invoice pages that were on top and are still there. The flow's own parser is
always one half and never a shell of a page.
- 200 links in a row, A and B in turn, each page on top and then replaced; «back» to Home; counted before any collection.
- The end of a page while things run: `moment` pops the page and, inside the page's destruction (its Component.destruction)
  and again after it, fires the wallet's events invoice_status, payment_failed and channel through the core's callbacks
  and calls the slot of the expiry timer; with 'max' also an estimate of «Max» is held on its thread until the page is
  gone. A race of that thread with the destruction itself cannot be forced by a cell: what holds it is that the thread
  has no reference to the object.
- After «sent» the page is gone, the payment window stays and goes on drawing its amount; a window whose Amount is gone
  keeps the amount it has and pays it.
- No page stands (InvoicePage.qml broken in the copy): the object made for it is destroyed. The stack refuses the page and
  takes it after the event (app.stackPage): the page has its object, whole.
"""
from .test_qml_second_link import Stories, onchain, SEND, LN, WIN_A, SENT_A, PAGE_A, STORED_A, PAID_A


class TestTheObjectGoesWithItsPage(Stories):
    STORIES = {
        'many': dict(steps=[['link', 'A'], ['many', 200], ['back']]),
        'estimate': dict(steps=[['link', 'A0'], ['moment', 'max']]),
        'lightning': dict(LN, steps=[['link', 'lnA'], ['moment', 'ln']]),
        'sending': onchain(['click', 'Pay...'], ['click', 'Yes'], ['back'], ['settle', 3.2], broadcast=['hold']),
        'sent': onchain(*SEND, ['gc'], ['click', 'Close']),
        'amount gone': onchain(['lose amount'], *SEND, ['click', 'Close']),
        'no page': dict(broken=True, steps=[['link', 'A'], ['deferred']]),
        'busy': dict(steps=[['link', 'A'], ['click', 'Save'], ['busy'], ['deferred']]),
        'covered': onchain(['link', 'B'], ['close'], ['back']),
    }

    def counts(self, name, n):
        k = self.out[name]['out'][n][2]
        return {c: k[c] for c in ('halves', 'live', 'shells')}

    ONE = {'halves': 2, 'live': 2, 'shells': 1}    # the parser and the page's object
    NONE = {'halves': 1, 'live': 1, 'shells': 0}   # the parser

    def test_two_hundred_pages(self):
        self.after('many', -1)
        # [invoice objects made, pages that were on top]: the parser, the first page, then one of each per link
        self.assertEqual([[2, 1], [202, 201]], [self.out['many']['out'][n][2]['made'] for n in (0, 1)])
        self.assertEqual([self.ONE, self.ONE, self.NONE], [self.counts('many', n) for n in (0, 1, 2)])

    def test_a_covered_page_keeps_its_own(self):
        self.assertEqual([{'halves': 3, 'live': 3, 'shells': 2}, self.NONE],
                         [self.counts('covered', n) for n in (2, 4)])

    def test_late_events(self):
        for name in ('estimate', 'lightning'):
            with self.subTest(name):
                self.after(name, -1)
                seen, python_errors = self.answer(name, 1)
                # [when, the Python half exists, its Qt side is not deleted]: a whole object, then none
                self.assertEqual([['in the moment', True, True], ['after', False, False]], seen)
                self.assertEqual(0, python_errors)
                self.assertEqual(self.NONE, self.counts(name, 1))
                self.assertEqual([], [m for m in self.out[name]['said'] if 'TypeError' in m or 'ReferenceError' in m])

    def test_the_window_outlives_the_page(self):
        for n in (4, 5):
            with self.subTest(step=n):
                self.assertEqual(([SENT_A], 'Home', '-', [STORED_A], [PAID_A]), self.after('sent', n))
                self.assertEqual(self.NONE, self.counts('sent', n))
        self.assertEqual([], [m for m in self.out['sent']['said'] if 'TypeError' in m or 'ReferenceError' in m])

    def test_a_window_on_its_way_outlives_the_page(self):
        self.assertEqual(([WIN_A], 'Home', '-', [STORED_A]), self.after('sending', 4)[:4])
        self.assertEqual(([SENT_A], 'Home', '-', [STORED_A], [PAID_A]), self.after('sending', 5))

    def test_a_window_whose_amount_is_gone(self):
        self.assertEqual(([WIN_A], 'Home > Invoice', PAGE_A, [], []), self.after('amount gone', 2))
        self.assertEqual([50_000], [d['amount'] for d in self.out['amount gone']['out'][2][2]['dialogs']])
        self.assertEqual(([], 'Home', '-', [STORED_A], [PAID_A]), self.after('amount gone', -1))

    def test_no_page_no_object(self):
        self.assertEqual(([], 'Home', '-', [], []), self.after('no page', 1))
        self.assertEqual(1, self.out['no page']['said'].count('SCREEN ERROR'))
        self.assertEqual(self.NONE, self.counts('no page', 1))

    def test_a_page_the_stack_took_at_the_second_asking(self):
        self.assertEqual(1, sum('the stack is busy' in m for m in self.out['busy']['said']))   # the premise
        self.assertEqual(([], 'Home > List > busy > Invoice', PAGE_A, [STORED_A], []),
                         self.after('busy', 3))
        self.assertEqual(self.ONE, self.counts('busy', 3))
