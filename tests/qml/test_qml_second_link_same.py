"""Platurum, track second-link (BR-822, plan v2 D4, D5 + check edit E2), C12: the SAME link again. While A is being paid, or
was just paid, no page of A offers to pay it once more — whichever page it is paid from and whatever lies between them;
before that, and after a refusal, a second page of A is an honest offer.

Behaviour: the scene and the stand-ins of test_qml_second_link.py (its docstring), there also how a state is written. Every
link moves the clock of the invoices, so the two invoices of one on-chain link have two ids; a link that carries its time
gives one id to both (both asserted). Expected values:
literals by hand from the plan's table; the row of a transaction the wallet has not heard of yet is BR-831, not here.
"""
from .test_qml_second_link import (Stories, onchain, cosigner, watchonly, SEND, SAVE, SAVE_WATCH, LN, BROADCASTING, WAITING,
                                   WIN_A, SENT_A, PAGE_A, PAGE_B, STORED_A, STORED_LN_A, PAID_A, PAID_LN_A, SHARE,
                                   A_UNDER_B)

TWO = A_UNDER_B                                  # the page of A, superseded, and the page of the same link over it
THREE = 'Home > Invoice* > Invoice* > Invoice'   # A, B, A
A_BROADCASTING = f'A | 50 000 sat | coffee | {BROADCASTING} | Pay... off'
A_WAITING = f'A | 50 000 sat | coffee | {WAITING} | Pay... off'
# «Pay...» and «Yes», the window closed while the server is asked, then the server's answer (3 s)
CLOSED_WHILE_SENDING = (['click', 'Pay...'], ['click', 'Yes'], ['close'], ['settle', 3.2])


class TestTheSameLink(Stories):
    STORIES = {
        'cancelled': onchain(['link', 'A'], ['close']),
        'closed while sending': onchain(['link', 'A'], *CLOSED_WHILE_SENDING, broadcast=['hold']),
        'closed while sending, not up to date': onchain(['link', 'A'], *CLOSED_WHILE_SENDING, broadcast=['hold'],
                                                        synced=False),
        'closed while sending, refused': onchain(['link', 'A'], *CLOSED_WHILE_SENDING, ['click', 'Ok'],
                                                 broadcast=['holdno']),
        'sent': onchain(['link', 'A'], *SEND, ['click', 'Close']),
        'sent, not up to date': onchain(['link', 'A'], *SEND, ['click', 'Close'], synced=False),
        'A, B, A': onchain(['link', 'B'], ['link', 'A'], *CLOSED_WHILE_SENDING, broadcast=['hold']),
        'co-signer': cosigner(['link', 'A'], *SAVE),
        'co-signer, not up to date': cosigner(['link', 'A'], *SAVE, synced=False),
        'co-signer, A, B, A': cosigner(['link', 'B'], ['link', 'A'], *SAVE),
        'watch-only': watchonly(['link', 'A'], *SAVE_WATCH),
        'after all closed': onchain(*SEND, ['click', 'Close'], ['link', 'A']),
        'a link while sending': onchain(['click', 'Pay...'], ['click', 'Yes'], ['close'], ['link', 'A'], ['settle', 3.2],
                                        broadcast=['hold']),
        'another amount while sending': onchain(['click', 'Pay...'], ['click', 'Yes'], ['close'], ['link', 'A60'],
                                                ['settle', 3.2], broadcast=['hold']),
        'mined before the answer': onchain(['click', 'Pay...'], ['click', 'Yes'], ['close'], ['settle', 2.6], ['link', 'A'],
                                           broadcast=['mined']),
        'from the list': dict(steps=[['link', 'A'], ['click', 'Save'], ['row'], ['click', 'Pay...'], ['link', 'A'],
                                     *CLOSED_WHILE_SENDING], broadcast=['hold']),
        'one id': onchain(['link', 'At'], *CLOSED_WHILE_SENDING, first='At', broadcast=['hold']),
        'typed': dict(steps=[['link', 'A0'], ['type', 'amount', '50000'], ['click', 'Pay...'], ['link', 'A0'], *SEND,
                             ['click', 'Close']]),
        'lightning': onchain(['link', 'lnA'], ['click', 'Yes'], ['settle', 3.2], first='lnA', lnpay='hold', **LN),
        'lightning, in flight': onchain(['click', 'Yes'], ['link', 'lnA'], ['settle', 3.2], first='lnA', lnpay='hold', **LN),
        'lightning, A, B, A': onchain(['link', 'B'], ['link', 'lnA'], ['click', 'Yes'], ['settle', 3.2], first='lnA',
                                      lnpay='hold', **LN),
    }

    def test_the_two_invoices_of_one_link_have_two_ids(self):
        ids = self.out['a link while sending']['out'][5][2]['ids']
        self.assertEqual((2, 2), (len(ids), len(set(ids))), ids)

    def test_two_invoices_with_one_id(self):
        # the link carries its time: the page under the window and the one over it hold two invoices, one id
        ids = self.out['one id']['out'][2][2]['ids']
        self.assertEqual((2, 1), (len(ids), len(set(ids))), ids)
        self.assertEqual(([], TWO, A_BROADCASTING, [STORED_A], [PAID_A]), self.after('one id', 5))
        self.assertEqual(([], TWO, A_WAITING, [STORED_A], [PAID_A]), self.after('one id', 6))

    def test_not_paid_yet_it_is_offered(self):
        self.assertEqual(([WIN_A], TWO, PAGE_A, [], []), self.after('cancelled', 2))
        self.assertEqual(([], TWO, PAGE_A, [], []), self.after('cancelled', 3))

    def test_the_window_closed_while_sending(self):
        for name in ('closed while sending', 'closed while sending, not up to date'):
            with self.subTest(name):
                self.assertEqual(([WIN_A], TWO, A_BROADCASTING, [STORED_A], [PAID_A]), self.after(name, 4))
                self.assertEqual(([], TWO, A_BROADCASTING, [STORED_A], [PAID_A]), self.after(name, 5))
                self.assertEqual(([], TWO, A_WAITING, [STORED_A], [PAID_A]), self.after(name, 6))

    def test_refused_it_is_offered_again(self):
        name = 'closed while sending, refused'
        self.assertEqual(A_BROADCASTING, self.after(name, 5)[2])
        self.assertEqual(([], TWO, PAGE_A, [STORED_A], [PAID_A]), self.after(name, 7))

    def test_sent_and_closed(self):
        for name in ('sent', 'sent, not up to date'):
            with self.subTest(name):
                self.assertEqual(([SENT_A], TWO, A_WAITING, [STORED_A], [PAID_A]), self.after(name, 5))
                self.assertEqual(([], TWO, A_WAITING, [STORED_A], [PAID_A]), self.after(name, 6))

    def test_a_page_of_b_between_them(self):
        name = 'A, B, A'
        self.assertEqual(([WIN_A], THREE, PAGE_A, [], []), self.after(name, 3))
        self.assertEqual(([], THREE, A_BROADCASTING, [STORED_A], [PAID_A]), self.after(name, 6))
        self.assertEqual(([], THREE, A_WAITING, [STORED_A], [PAID_A]), self.after(name, 7))

    def test_a_wallet_that_does_not_send_all_the_pages_leave(self):
        for name in ('co-signer', 'co-signer, not up to date', 'co-signer, A, B, A', 'watch-only'):
            with self.subTest(name):
                self.assertEqual(([SHARE], 'Home', '-', [STORED_A], []), self.after(name, -1))

    def test_a_link_after_everything_was_closed(self):
        self.assertEqual(([], 'Home > Invoice', A_WAITING, [STORED_A], [PAID_A]), self.after('after all closed', -1))

    def test_a_link_while_the_closed_window_still_sends(self):
        name = 'a link while sending'
        self.assertEqual(([], TWO, A_BROADCASTING, [STORED_A], [PAID_A]), self.after(name, 5))
        self.assertEqual(([], TWO, A_WAITING, [STORED_A], [PAID_A]), self.after(name, 6))

    def test_another_amount_to_the_same_address_is_another_payment(self):
        self.assertEqual(([], TWO, 'A | 60 000 sat | tea | Unpaid | Pay... ON', [STORED_A], [PAID_A]),
                         self.after('another amount while sending', 5))

    def test_a_mark_of_a_broadcast_that_stayed_blocks_nothing(self):
        # E2: the wallet leaves the mark on an invoice mined before the server answered; the same link later is a new payment
        after = self.after('mined before the answer', -1)
        self.assertEqual((PAGE_A, [STORED_A]), (after[2], after[3]))

    def test_from_the_list(self):
        pages = 'Home > List > Invoice > Invoice'
        # (no label typed: the text of the transaction is the invoice's, once the wallet has the transaction)
        self.assertEqual(([], pages, A_BROADCASTING, [STORED_A], [('A', 50_000, '')]), self.after('from the list', 7))
        self.assertEqual(([], 'Home > List > Invoice* > Invoice', A_WAITING, [STORED_A], [('A', 50_000, 'coffee')]),
                         self.after('from the list', 8))

    def test_an_amount_typed_the_second_page_asks_for_its_own(self):
        self.assertEqual(([], TWO, 'A | [] | coffee | Enter the amount you want to send | Pay... off', [STORED_A],
                          [('A', 50_000, 'coffee')]), self.after('typed', -1))

    def test_lightning(self):
        for name, n, pages in (('lightning', 3, TWO), ('lightning, in flight', 3, TWO), ('lightning, A, B, A', 4, THREE)):
            with self.subTest(name):
                self.assertEqual(([], pages, '- | 50 000 sat | - | Payment in progress... | Pay... off', [STORED_LN_A],
                                  [PAID_LN_A]), self.after(name, n))
                self.assertEqual(([], pages, '- | 50 000 sat | - | This invoice was already paid | Done ON', [STORED_LN_A],
                                  [PAID_LN_A]), self.after(name, n + 1))
