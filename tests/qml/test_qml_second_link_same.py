"""Platurum, track second-link (BR-822, plan v2 D4, D5 + check edit E2), C12: the SAME link again. While A is being paid, or
was just paid, no page of A offers to pay it once more — whichever page it is paid from and whatever lies between them;
before that, and after a refusal, a second page of A is an honest offer.

Behaviour: the scene and the stand-ins of test_qml_second_link.py (its docstring), there also how a state is written. Every
link moves the clock of the invoices, so the two invoices of one on-chain link have two ids; a link that carries its time
gives one id to both (both asserted). Expected values:
literals by hand from the plan's table.
The second class (BR-847): the same link without an amount, the amount typed on each of its pages. The third (BR-831, BR-832,
track paid-once): the server took the transaction and tells the wallet nothing.
"""
from electrum.invoices import PR_PAID, PR_UNPAID

from .test_qml_second_link import (Stories, onchain, cosigner, watchonly, SEND, SAVE, SAVE_WATCH, LN, BROADCASTING, WAITING,
                                   WIN_A, SENT_A, PAGE_A, PAGE_B, STORED_A, STORED_B, STORED_LN_A, PAID_A, PAID_LN_A, SHARE,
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
        # the wallet has the transaction, mined, before the server answers: the answer leaves no mark (BR-831), and the same
        # link later is a new payment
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


# --- BR-847 ---
LOWER = (['link', 'A0'], ['type', 'amount', '700'], ['about'])                      # steps 0-2: a page of A, 700, «About» over it
UPPER = (['link', 'A0'], ['type', 'amount', '700'], ['click', 'Pay...'])            # steps 3-5: A again, 700, its window
BACK_WHILE_SENDING = (['click', 'Pay...'], ['click', 'Yes'], ['close'], ['back'], ['back'])   # steps 6-10
ANSWERED = ['settle', 8]                                                            # («holdlong»: 8 s from «Yes»)
BARE = 'A | [700] | coffee | Unpaid | Pay... ON'
BARE_BROADCASTING = f'A | [700] | coffee | {BROADCASTING} | Pay... off'
A700 = ('A', 700, 'coffee')
LN700 = ('lnA0fb', 700, 'explain-next')


def bare(*steps, lower=LOWER, upper=UPPER, **kw):
    return dict(kw, steps=[*lower, *upper, *steps])


def typed(amount):
    return (['link', 'A0'], ['type', 'amount', amount])


def ln_typed(link, then):
    return (['link', link], ['type', 'amount', '700'], then)


def instead(*steps, **kw):
    """the same with a Lightning invoice without an amount, paid on-chain from the upper page"""
    return bare(['click', 'Yes'], *steps, lower=ln_typed('lnA0fb', ['about']), upper=ln_typed('lnA0fb', ['click', 'Pay...']), **kw)


class TestTheSameLinkWithoutAnAmount(Stories):
    """BR-847. The amount typed on the lower page is offered no more once the upper one has sent its payment to the same
    address (it leaves when it is reached), is off while that payment is being sent, and is there again after a refusal.
    Nothing else touches a page with a typed amount: no older payment or invoice of the address, no payment made before it
    was opened. (Payments are compared by whom and how much: the wallet's text of a transaction joins the messages of all
    the invoices of its address.)"""
    PAID = (*SEND, ['click', 'Close'], ['back'])   # steps 6-10
    STORIES = {
        # sent
        'sent': bare(*PAID),
        'sent, the server silent': bare(*PAID, broadcast=['untold']),
        'sent, p2pkh': bare(*PAID, wallet='legacy'),
        'less below': bare(*PAID, lower=(*typed('500'), ['about'])),
        'more below': bare(*PAID, lower=(*typed('900'), ['about'])),
        'Max below': bare(*PAID, lower=(['link', 'A0'], ['click', 'Max'], ['settle', 1], ['about'])),
        'Max paid': bare(*PAID, upper=(['link', 'A0'], ['click', 'Max'], ['settle', 1], ['click', 'Pay...'])),
        'an amount in the second link': bare(*PAID, upper=(['link', 'A'], ['click', 'Pay...'])),
        'No, then sent from the second': bare(*PAID, lower=(*typed('900'), ['click', 'Pay...'], ['click', 'Pay...'],
                                                            ['click', 'No'], ['close'], ['about'])),
        'saved without an amount': dict(steps=[['link', 'A0'], ['click', 'Save'], ['row'], ['type', 'amount', '700'], *UPPER,
                                               *SEND, ['click', 'Close']]),
        'two at once': bare(['click', 'Pay...'], ['click', 'Yes'], ['close'], *typed('900'), ['click', 'Pay...'],
                            ['click', 'Pay...'], ['click', 'Yes'], ['click', 'Ok'], ['close'], ANSWERED, ['back'], ['back'],
                            broadcast=['holdlong', 'no']),
        # being sent, refused
        'while sending, sent': bare(*BACK_WHILE_SENDING, ANSWERED, broadcast=['holdlong']),
        'while sending, refused': bare(*BACK_WHILE_SENDING, ANSWERED, ['click', 'Ok'], ['click', 'Pay...'], *SEND,
                                       ['click', 'Close'], broadcast=['holdlongno']),
        'refused': bare(['click', 'Pay...'], ['click', 'Yes'], ['click', 'Ok'], ['close'], ['back'], ['back'], broadcast=['no']),
        'No': bare(['click', 'Pay...'], ['click', 'No'], ['close'], ['back'], ['back']),
        'left before the answer': bare(*BACK_WHILE_SENDING, ['back'], ANSWERED, broadcast=['holdlong']),
        # a new payment, and what must not matter
        'again': bare(*PAID, *typed('700'), ['click', 'Pay...'], *SEND, ['click', 'Close']),
        'again while sending': bare(['click', 'Pay...'], ['click', 'Yes'], ['close'], *typed('700'), ANSWERED,
                                    broadcast=['holdlong']),
        'older ones': dict(steps=[*UPPER, *SEND, ['click', 'Close'], *typed('900'), ['click', 'Save'], ['back'], *LOWER, ['back'],
                                  ['mined'], ['click', 'Pay...'], *SEND, ['click', 'Close']]),
        'another address': bare(*PAID, upper=(['link', 'B'], ['click', 'Pay...'])),
        'nothing typed below': bare(*PAID, lower=(['link', 'A0'], ['about'])),
        'an amount in the first link': bare(*PAID, lower=(['link', 'A'], ['about']), upper=(*typed('50000'), ['click', 'Pay...'])),
        # a wallet that does not send by itself
        'co-signer': bare(*SAVE, ['close'], ['back'], wallet='multi'),
        'watch-only': bare(*SAVE_WATCH, ['close'], ['back'], wallet='watch'),
        'co-signer, again': bare(*SAVE, ['close'], ['back'], *typed('700'), ['click', 'Pay...'], *SAVE, wallet='multi'),
        'co-signer, another address': bare(*SAVE, ['close'], ['back'], upper=(['link', 'B'], ['click', 'Pay...']), wallet='multi'),
        # Lightning without an amount: paid by Lightning; then its fallback address is paid on-chain from another link
        'lnA0': bare(['click', 'Yes'], ['settle', 0.6], ['back'], ['back'], lower=ln_typed('lnA0', ['about']),
                     upper=ln_typed('lnA0', ['click', 'Pay...']), **LN),
        'lnA0fb paid, its address': dict(LN, steps=[*ln_typed('lnA0fb', ['click', 'Pay...']), ['click', 'Yes'], ['settle', 0.6],
                                                    ['about'], *UPPER, *SEND, ['click', 'Close'], ['back']]),
        # ... and paid on-chain through its fallback address: «Pay on-chain instead?» is step 6
        'instead, sent': instead(*PAID),
        'instead, sent, the server silent': instead(*PAID, broadcast=['untold']),
        'instead, while sending': instead(*BACK_WHILE_SENDING, ANSWERED, broadcast=['holdlong']),
        'instead, while sending, refused': instead(*BACK_WHILE_SENDING, ANSWERED, ['click', 'Ok'], broadcast=['holdlongno']),
        'instead, co-signer': instead(*SAVE, ['close'], ['back'], wallet='multi'),
    }

    LEFT = ([], 'Home', '-')
    WHOLE = ([], 'Home > Invoice')
    P700 = [A700]
    TO_A = ('A', 700)

    def paid(self, name, n=-1):
        return [p[:2] for p in self.after(name, n)[4]]

    # --- sent from the upper page ---
    def test_sent_the_lower_page_leaves_when_reached(self):
        # the steps of the defect; the same when the server has told the wallet nothing yet, and without a txid before signing
        for name in ('sent', 'sent, the server silent', 'sent, p2pkh'):
            with self.subTest(name):
                self.assertEqual((*self.LEFT, self.P700), self.after(name, -1)[:4])
                self.assertEqual(([], 'Home > Invoice* > About', '-', self.P700), self.after(name, -2)[:4])
                self.assertEqual([self.TO_A], self.paid(name))

    def test_sent_whatever_amount_either_page_holds(self):
        for name in ('less below', 'more below', 'Max below', 'Max paid', 'an amount in the second link'):
            with self.subTest(name):
                self.assertEqual(self.LEFT, self.after(name, -1)[:3])
                self.assertEqual(1, len(self.after(name, -1)[4]))

    def test_sent_the_lower_page_was_saved(self):
        # its own payment was refused by the person at the question, which saved the invoice; or «Save» with an empty field:
        # the page opened from the list lies directly under the upper one
        self.assertEqual((*self.LEFT, [('A', 900, 'coffee'), A700]), self.after('No, then sent from the second', -1)[:4])
        self.assertEqual(([], 'Home > List', '-', [('A', 0, 'coffee'), A700]), self.after('saved without an amount', -1)[:4])

    def test_two_payments_at_once_the_first_is_sent_the_second_refused(self):
        name = 'two at once'
        self.assertEqual(('Home > Invoice* > About > Invoice* > Invoice', 'A | [900] | coffee | Unpaid | Pay... ON'),
                         self.after(name, -3)[1:3])
        self.assertEqual(self.LEFT, self.after(name, -1)[:3])

    # --- while it is being sent; refused ---
    def test_while_sending_the_lower_page_is_off(self):
        for name in ('while sending, sent', 'while sending, refused'):
            with self.subTest(name):
                self.assertEqual((*self.WHOLE, BARE_BROADCASTING, self.P700), self.after(name, 10)[:4])
                self.assertEqual([self.TO_A], self.paid(name, 10))

    def test_while_sending_then_sent_it_leaves(self):
        self.assertEqual((*self.LEFT, self.P700, self.P700), self.after('while sending, sent', 11))

    def test_while_sending_then_refused_it_is_paid_from(self):
        name = 'while sending, refused'
        self.assertEqual((*self.WHOLE, BARE), self.after(name, 12)[:3])
        self.assertEqual((self.LEFT, [self.TO_A, self.TO_A]), (self.after(name, -1)[:3], self.paid(name)))

    def test_nothing_was_sent_the_lower_page_is_whole(self):
        for name in ('refused', 'No'):
            with self.subTest(name):
                self.assertEqual((*self.WHOLE, BARE), self.after(name, -1)[:3])

    def test_the_lower_page_is_gone_before_the_answer(self):
        name = 'left before the answer'
        self.assertEqual((*self.LEFT, self.P700, self.P700), self.after(name, -1))
        self.assertEqual([], [x for x in self.out[name]['said'] if 'Error' in x and ('Invoice' in x or 'PaymentFlow' in x)])

    # --- a new payment, and what must not matter ---
    def test_the_same_link_after_the_payment_is_a_new_payment(self):
        self.assertEqual(['A', '[]', 'coffee'], self.after('again', 11)[2].split(' | ')[:3])
        self.assertEqual(['A', '[700]', 'Pay... ON'], self.page('again', 12))
        self.assertEqual((*self.LEFT, [A700, A700]), self.after('again', -1)[:4])
        self.assertEqual([self.TO_A, self.TO_A], self.paid('again'))

    def test_the_same_link_while_the_closed_window_still_sends(self):
        # (a page opened after the press is not the one that lay there: as in 1.4.13 it can be paid, before and after)
        name = 'again while sending'
        for n in (10, 11):
            self.assertEqual(['A', '[700]', 'Pay... ON'], self.page(name, n))

    def test_older_payments_and_invoices_of_the_address(self):
        # one paid before, one saved and not paid; the older payment is mined while the person stands on the page
        name = 'older ones'
        self.assertEqual([PR_PAID, PR_UNPAID], self.answer(name, 15))   # the premise: the stored 700 and 900, after the block
        for n in (14, 15):
            self.assertEqual(self.WHOLE, self.after(name, n)[:2])
            self.assertEqual(['A', '[700]', 'Pay... ON'], self.page(name, n))
        self.assertEqual((*self.LEFT, [A700, ('A', 900, 'coffee'), A700]), self.after(name, -1)[:4])
        self.assertEqual([self.TO_A, self.TO_A], self.paid(name))

    def test_a_payment_to_another_address(self):
        self.assertEqual((*self.WHOLE, BARE, [STORED_B], [('B', 70_000, 'shelf')]), self.after('another address', -1))
        self.assertEqual((*self.WHOLE, BARE, [STORED_B], []), self.after('co-signer, another address', -1))

    def test_nothing_typed_below_it_asks_for_its_own(self):
        self.assertEqual((*self.WHOLE, 'A | [] | coffee | Enter the amount you want to send | Pay... off'),
                         self.after('nothing typed below', -1)[:3])

    def test_an_amount_in_the_first_link_follows_the_wallet(self):
        self.assertEqual((*self.WHOLE, A_WAITING), self.after('an amount in the first link', -1)[:3])

    def page(self, name, n):
        """the page on top without its line of the status (the address's own history may be named there)"""
        who, amount, *_, pay = self.after(name, n)[2].split(' | ')
        return [who, amount, pay]

    # --- a wallet that does not send by itself; Lightning without an amount ---
    def test_a_wallet_that_does_not_send(self):
        for name in ('co-signer', 'watch-only'):
            with self.subTest(name):
                self.assertEqual((*self.LEFT, self.P700, []), self.after(name, -1))

    def test_a_wallet_that_does_not_send_a_new_payment(self):
        self.assertEqual(([SHARE], 'Home', '-', [A700, A700], []), self.after('co-signer, again', -1))

    def test_lightning_paid_on_chain_instead(self):
        for name in ('instead, sent', 'instead, sent, the server silent'):
            with self.subTest(name):
                self.assertEqual((*self.LEFT, [LN700]), self.after(name, -1)[:4])
                self.assertEqual([self.TO_A], self.paid(name))
        self.assertEqual((*self.LEFT, [LN700], []), self.after('instead, co-signer', -1))

    def test_lightning_paid_on_chain_instead_while_sending(self):
        for name in ('instead, while sending', 'instead, while sending, refused'):
            with self.subTest(name):
                self.assertEqual((*self.WHOLE, f'- | [700] | - | {BROADCASTING} | Pay... off'), self.after(name, 11)[:3])
        self.assertEqual(self.LEFT, self.after('instead, while sending', 12)[:3])
        self.assertEqual(self.WHOLE, self.after('instead, while sending, refused', 13)[:2])
        self.assertEqual(['-', '[700]', 'Pay... ON'], self.page('instead, while sending, refused', 13))

    def test_lightning_paid_by_lightning_its_page_says_so(self):
        paid = (*self.WHOLE, '- | [700] | - | This invoice was already paid | Done ON')
        self.assertEqual((*paid, [('lnA0', 700, 'explain-next')], [('lnA0', 700_000)]), self.after('lnA0', -1))
        self.assertEqual((*self.WHOLE, '- | [700] | - | Paid! | Done ON'), self.after('lnA0fb paid, its address', -1)[:3])


# --- BR-831, BR-832 (track paid-once) ---
ACCEPTED = 'Payment in progress... (broadcast successfully)'
A_ACCEPTED = f'A | 50 000 sat | coffee | {ACCEPTED} | Pay... off'
CLOSE = ['click', 'Close']
PAGE_LN = '- | 50 000 sat | - | - | Pay... ON'
STORED_FB = ('lnAfb', 50_000, 'explain-next')
FB = dict(lnmax=10_000)                                                       # less than the invoice: «Pay on-chain instead?»
FB_WINDOW = (['link', 'lnAfb'], ['click', 'Pay...'], ['click', 'Yes'])        # steps 0-2


# the stored invoice with the label «Save» kept, opened from the list, and its payment window (steps 0-5)
OWN = (['link', 'A0'], ['type', 'amount', '50000'], ['type', 'invoiceLabelField', '7305'], ['click', 'Save'], ['row'],
       ['click', 'Pay...'])
# the page's controls: the button that leaves it, the label field, the busy mark
CAN_BE_PAID, IN_PROGRESS = ['Cancel', True, False], ['Hide', False, True]


def ln_page(status):
    return f'- | 50 000 sat | - | {status} | Pay... off'


class TestTheServerIsSilent(Stories):
    """BR-831: the server has accepted A and tells the wallet nothing: no page of A offers it, and the page says so; the
    transaction heard, the pages say what they said before; replaced by another one, A can be paid. BR-832: the same for a
    Lightning invoice paid through its fallback address, silent or not; the transaction has the invoice's description."""
    STORIES = {
        'the link again': onchain(*SEND, CLOSE, ['link', 'A'], ['told'], broadcast=['untold']),
        'the link again, replaced': onchain(*SEND, CLOSE, ['link', 'A'], ['replaced'], ['click', 'Pay...'], *SEND, CLOSE,
                                            broadcast=['untold']),
        'two pages': onchain(['link', 'A'], *SEND, CLOSE, ['told'], broadcast=['untold']),
        'two pages, replaced': onchain(['link', 'A'], *SEND, CLOSE, ['replaced'], broadcast=['untold']),
        'A, B, A': onchain(['link', 'B'], ['link', 'A'], *SEND, CLOSE, broadcast=['untold']),
        'another amount': onchain(*SEND, CLOSE, ['link', 'A60'], broadcast=['untold']),
        'from the list': dict(steps=[['link', 'A'], ['click', 'Save'], ['row'], ['click', 'Pay...'], *SEND, CLOSE, ['row']],
                              broadcast=['untold']),
        'from the list while sending, refused': onchain(['click', 'Pay...'], ['click', 'Yes'], ['close'], ['busy'], ['settle', 3.2],
                                                        ['click', 'Ok'], broadcast=['holdno']),
        # the page of a stored invoice, and the list under it
        'its own page, heard': dict(steps=[*OWN, *SEND, CLOSE, ['row'], ['told'], ['back']], broadcast=['untold']),
        'its own page, denied': dict(steps=[*OWN, *SEND, CLOSE, ['row'], ['denied'], ['back']], broadcast=['untold'],
                                     asks=True),
        'its own page, refused': dict(steps=[*OWN, ['click', 'Pay...'], ['click', 'Yes'], ['close'], ['settle', 8],
                                             ['click', 'Ok']], broadcast=['holdlongno']),
        'left while sending': dict(steps=[*OWN, ['click', 'Pay...'], ['click', 'Yes'], ['close'], ['back'], ['settle', 8]],
                                   broadcast=['holdlong']),
        # a Lightning invoice with a fallback address
        'instead': dict(FB, steps=[*FB_WINDOW, *SEND, CLOSE, ['link', 'lnAfb']]),
        'instead, silent': dict(FB, steps=[*FB_WINDOW, *SEND, CLOSE, ['link', 'lnAfb'], ['told']], broadcast=['untold']),
        'instead, while sending': dict(FB, steps=[*FB_WINDOW, ['click', 'Pay...'], ['click', 'Yes'], ['close'], ['link', 'lnAfb'],
                                                  ['settle', 3.2]], broadcast=['hold']),
        'instead, refused': dict(FB, steps=[*FB_WINDOW, ['click', 'Pay...'], ['click', 'Yes'], ['close'], ['link', 'lnAfb'],
                                            ['settle', 3.2], ['click', 'Ok']], broadcast=['holdno']),
        'instead, a page below': dict(FB, steps=[['link', 'lnAfb'], ['about'], *FB_WINDOW, *SEND, CLOSE, ['back'], ['back']],
                                      broadcast=['untold']),
        'instead, no amount': dict(steps=[['link', 'lnA0fb'], ['type', 'amount', '700'], ['click', 'Pay...'], ['click', 'Yes'],
                                          *SEND, CLOSE, ['link', 'lnA0fb'], ['told']], broadcast=['untold']),
    }

    def test_the_same_link_again(self):
        name = 'the link again'
        self.assertEqual(([], 'Home > Invoice', A_ACCEPTED, [STORED_A], [PAID_A]), self.after(name, 6))
        self.assertEqual(([], 'Home > Invoice', A_WAITING, [STORED_A], [PAID_A]), self.after(name, 7))

    def test_a_second_page_already_open(self):
        name = 'two pages'
        self.assertEqual(([SENT_A], TWO, A_ACCEPTED, [STORED_A], [PAID_A]), self.after(name, 5))
        self.assertEqual(([], TWO, A_ACCEPTED, [STORED_A], [PAID_A]), self.after(name, 6))
        self.assertEqual(([], TWO, A_WAITING, [STORED_A], [PAID_A]), self.after(name, 7))

    def test_with_b_between_them(self):
        self.assertEqual(([], THREE, A_ACCEPTED, [STORED_A], [PAID_A]), self.after('A, B, A', -1))

    def test_replaced_it_is_offered_again(self):
        self.assertEqual(([], TWO, A_ACCEPTED), self.after('two pages, replaced', 6)[:3])
        self.assertEqual(([], TWO, PAGE_A), self.after('two pages, replaced', 7)[:3])
        name = 'the link again, replaced'
        self.assertEqual(A_ACCEPTED, self.after(name, 6)[2])
        self.assertEqual(PAGE_A, self.after(name, 7)[2])
        self.assertEqual(([], 'Home', '-'), self.after(name, -1)[:3])
        self.assertEqual([('A', 50_000)] * 2, [p[:2] for p in self.after(name, -1)[4]])

    def test_another_amount_is_another_payment(self):
        self.assertEqual(([], 'Home > Invoice', 'A | 60 000 sat | tea | Unpaid | Pay... ON', [STORED_A], [PAID_A]),
                         self.after('another amount', -1))

    def test_from_the_list(self):
        self.assertEqual(([], 'Home > List > Invoice', A_ACCEPTED, [STORED_A], [('A', 50_000, '')]), self.after('from the list', -1))

    def test_a_page_opened_from_the_list_while_sending(self):
        name, pages = 'from the list while sending, refused', 'Home > Invoice > busy > Invoice'
        self.assertEqual(([], pages, A_BROADCASTING, [STORED_A], [PAID_A]), self.after(name, 5))
        self.assertEqual(([], pages, PAGE_A, [STORED_A], [PAID_A]), self.after(name, 7))

    # --- the page's own controls (BR-885), the row of the list ---
    def controls(self, name, n):
        self.after(name, n)
        return self.out[name]['out'][n][2]['controls']

    def row(self, name, n):
        """the status drawn in the list's only row"""
        self.assertEqual('Home > List', self.after(name, n)[1])
        return [x for x in self.out[name]['out'][n][2]['top']
                if x in ('Unpaid', 'Broadcasting', 'Broadcast successfully', 'Unconfirmed')]

    def test_its_controls_in_the_silence(self):
        for name, then in (('its own page, heard', IN_PROGRESS), ('its own page, denied', CAN_BE_PAID)):
            with self.subTest(name):
                self.assertEqual(CAN_BE_PAID, self.controls(name, 4))
                self.assertEqual(IN_PROGRESS, self.controls(name, 10))
                self.assertEqual(then, self.controls(name, 11))
        self.assertEqual(2, self.answer('its own page, denied', 11))   # two questions
        self.assertEqual((A_ACCEPTED, PAGE_A), tuple(self.after('its own page, denied', n)[2] for n in (10, 11)))

    def test_its_controls_while_sending(self):
        name = 'its own page, refused'
        self.assertEqual((IN_PROGRESS, A_BROADCASTING), (self.controls(name, 8), self.after(name, 8)[2]))
        self.assertEqual((CAN_BE_PAID, PAGE_A), (self.controls(name, 10), self.after(name, 10)[2]))

    def test_the_row_of_the_list(self):
        for name, n, status in (('left while sending', 9, 'Broadcasting'),
                                ('left while sending', 10, 'Unconfirmed'),
                                ('its own page, heard', 9, 'Broadcast successfully'),
                                ('its own page, heard', 12, 'Unconfirmed'),
                                ('its own page, denied', 9, 'Broadcast successfully'),
                                ('its own page, denied', 12, 'Unpaid')):
            with self.subTest(name, step=n):
                self.assertEqual([status], self.row(name, n))

    # --- a Lightning invoice through its fallback address ---
    PAID_FB = [('A', 50_000, 'explain-next')]

    def test_instead_the_link_again(self):
        self.assertEqual(([], 'Home > Invoice', ln_page(WAITING), [STORED_FB], self.PAID_FB), self.after('instead', -1))
        self.assertEqual(([], 'Home > Invoice', ln_page(ACCEPTED), [STORED_FB]), self.after('instead, silent', 7)[:4])
        self.assertEqual(([], 'Home > Invoice', ln_page(WAITING), [STORED_FB], self.PAID_FB), self.after('instead, silent', 8))

    def test_instead_while_sending(self):
        for name in ('instead, while sending', 'instead, refused'):
            with self.subTest(name):
                self.assertEqual(([], TWO, ln_page(BROADCASTING), [STORED_FB]), self.after(name, 6)[:4])
        self.assertEqual(([], TWO, ln_page(WAITING), [STORED_FB], self.PAID_FB), self.after('instead, while sending', 7))
        self.assertEqual(([], TWO, PAGE_LN, [STORED_FB]), self.after('instead, refused', 8)[:4])

    def test_instead_a_page_below(self):
        name = 'instead, a page below'
        self.assertEqual(([], 'Home > Invoice > About'), self.after(name, 8)[:2])
        self.assertEqual(([], 'Home > Invoice', ln_page(ACCEPTED), [STORED_FB]), self.after(name, 9)[:4])

    def test_instead_an_invoice_without_an_amount(self):
        name = 'instead, no amount'
        for n, status in ((8, ACCEPTED), (9, WAITING)):
            page = self.after(name, n)[2].split(' | ')
            self.assertEqual([status, 'Pay... off'], page[-2:])
        self.assertEqual([('A', 700, 'explain-next')], self.after(name, 9)[4])
