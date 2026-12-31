"""Platurum (BR-150 + BR-166 + BR-168, track hold-outgoing, plan v2 + edits V1, V2, E1-E10 of its check v2): an outgoing
Lightning payment the user confirmed keeps the payment hold while it is in flight, bounded by the window after leaving
and a budget of leaves; SETTLING waits for every wallet of the hold within one deadline; the hold's text follows the
payment at once (electrum/gui/qml/qepaymenthold.py, the Java side org.electrum.hold.PaymentHoldService).

Kinds of cells:
- behaviour, PaymentHold's reasons and phases with the recording Java stand-in of test_payment_hold (FakeJava), the stand-in
  wallets of test_hold_on_create, a clock and a wall clock the cell sets, `busy` and `in_flight` keyed by the wallet's
  name; tick() is called by the cell. Every expected value is a literal written here from plan v2 (the window after
  leaving, the wait for a payment in flight, the late-paid settling, the budget of leaves, the texts), the end in ms
  counted from the cell's own wall, never read from the module;
- behaviour of the predicate payment_in_flight, and of a hold built with it by default, on REAL test channels
  (tests/lnhelpers.py create_test_channels);
- behaviour of the real entries on stand-in objects: QEWallet.pay_lightning_invoice (under its real auth_protect wrapper,
  and through QEInvoice.payLightningInvoice), QESwapHelper.do_reverse_swap, and AwayPeers reading a real hold;
- linters (they read PaymentHoldService.java, qepaymenthold.py or qeapp.py as text), labelled `linter`.

What only a device shows: the process not frozen with a held HTLC, Android's deferral of the notification, the shade
(the track's report, device runs D1-D12).
"""
import asyncio
import os
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from electrum import bitcoin
from electrum.invoices import PR_PAID
from electrum.lnchannel import ChannelState
from electrum.lnutil import UpdateAddHtlc

from electrum.gui.qml import qepaymenthold, qewallet, qeswaphelper
from electrum.gui.qml.qepaymenthold import PaymentHold, Phase, payment_in_flight
from electrum.gui.qml.qeawaypeers import AwayPeers

from .. import ElectrumTestCase
from ..lnhelpers import create_test_channels
from .test_payment_hold import FakeJava, _force_state_transition
from .test_hold_on_create import Req, Wallet, W
from .test_away_peers import _Decider

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SENDING = ('start', 'Platurum', 'Sending a payment', 'Payment requests', 0, 'Close')


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class _Out(unittest.TestCase):

    def setUp(self):
        self.java = FakeJava()
        self.now = 1000.0
        self.wall = W
        self.busy = set()
        self.flight = set()  # names of the wallets with a payment in flight
        self.flight_raises = set()
        self.ticking = 0
        self.a = Wallet('a')
        self.b = Wallet('b')
        self.loaded = [self.a, self.b]
        self.hold = PaymentHold(self.java, post=lambda f: f(), start_ticking=self._start_ticking,
                                clock=lambda: self.now, wall=lambda: self.wall,
                                busy=lambda w: getattr(w, 'name', None) in self.busy,
                                get_wallets=lambda: list(self.loaded), in_flight=self._in_flight)

    def _in_flight(self, wallet):
        name = getattr(wallet, 'name', None)
        if name in self.flight_raises:
            raise RuntimeError('a channel read failed')
        return name in self.flight

    def _start_ticking(self):
        self.ticking += 1

    def pay(self, wallet):
        return self.hold.note_payment(wallet)

    def create(self, wallet, key, *, expiry=0):
        created = int(self.wall)
        wallet.requests[key] = Req(key, created, expiry=expiry)
        self.hold.note_created(wallet, key, created, expiry)

    def paid(self, wallet, key):
        wallet.requests[key].status = PR_PAID
        self.hold.on_request_status(wallet, key, PR_PAID)

    def advance(self, seconds, *, away=True):
        self.now += seconds
        self.wall += seconds
        if away and self.java.away > 0:
            self.java.away += int(seconds * 1000)
        self.hold.tick()

    def leave(self):
        self.java.away = 1

    def back(self):
        self.java.away = 0
        self.hold.on_app_active()


class TestAPaymentHolds(_Out):
    """O1-O7, O25, O30: the reason, its end, its bound"""

    def test_o1_a_payment_noted_in_front_starts_the_hold_without_countdown_and_close(self):
        self.pay(self.a)
        self.assertEqual([SENDING], self.java.starts())
        self.assertIs(int, type(self.java.starts()[0][4]))
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(1, self.ticking)

    def test_o1b_a_refused_start_keeps_the_reason_and_a_return_starts_it(self):
        self.java.refuse = True
        self.pay(self.a)
        self.assertEqual(Phase.IDLE, self.hold._phase)
        self.assertEqual(0, self.ticking)
        self.java.refuse = False
        self.back()
        self.assertEqual([SENDING, SENDING], self.java.starts())
        self.assertEqual(Phase.HOLDING, self.hold._phase)

    def test_o2_done_with_nothing_in_flight_ends_the_hold(self):
        token = self.pay(self.a)
        self.hold.payment_done(token)
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.assertEqual([], self.java.updates())

    def test_o3_done_but_still_in_flight_holds_until_it_settles(self):
        token = self.pay(self.a)
        self.flight = {'a'}
        self.hold.payment_done(token)
        self.leave()
        for _ in range(300):
            self.advance(1)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual([], self.java.stops())
        self.flight = set()
        self.advance(1)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())

    def test_o4_a_coroutine_still_running_holds_to_the_bound_then_waits_150_s(self):
        self.pay(self.a)
        self.leave()
        self.busy = {'a'}
        self.advance(599.9)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(0.1)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(149)
        self.assertEqual([], self.java.stops())
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends after waiting for a payment in flight')], self.java.stops())

    def test_o4b_done_and_in_flight_holds_to_the_bound_then_waits_150_s(self):  # check v1, finding 8 (M1)
        token = self.pay(self.a)
        self.flight = {'a'}
        self.hold.payment_done(token)
        self.leave()
        self.advance(599.9)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(0.1)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(149)
        self.assertEqual([], self.java.stops())
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends after waiting for a payment in flight')], self.java.stops())

    def test_o5_in_front_a_payment_holds_without_end_and_without_writes(self):
        self.pay(self.a)
        for _ in range(3600):
            self.advance(1, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual([], self.java.stops())
        self.assertEqual([], self.java.updates())

    def test_o6_a_return_after_the_bound_holds_again_while_in_flight(self):
        token = self.pay(self.a)
        self.flight = {'a'}
        self.hold.payment_done(token)
        self.leave()
        self.advance(600)
        self.advance(150)
        self.assertEqual([('stop', 'the hold ends after waiting for a payment in flight')], self.java.stops())
        self.back()
        self.assertEqual([SENDING, SENDING], self.java.starts())
        # O6b (check v1, finding 4, A-F1): the hold started again waits at its end for the payer's wallet
        self.leave()
        self.advance(600)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(149)
        self.assertEqual(1, len(self.java.stops()))
        self.advance(1)
        self.assertEqual(2, len(self.java.stops()))

    def test_o6_a_return_after_the_bound_with_nothing_in_flight_starts_nothing(self):
        token = self.pay(self.a)
        self.flight = {'a'}
        self.hold.payment_done(token)
        self.leave()
        self.advance(600)
        self.flight = set()
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.back()
        self.assertEqual([SENDING], self.java.starts())

    def test_o7_a_tick_between_the_note_and_the_task_keeps_the_reason(self):
        self.pay(self.a)  # not done, nothing in flight yet: pay_invoice has not run its first step
        self.advance(1, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(1, len(self.hold._outgoing))

    def test_o25_the_wallet_closed_drops_the_reason(self):  # check v1, finding 3
        self.pay(self.a)
        self.loaded = [self.b]
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.assertEqual({}, self.hold._outgoing)

    def test_o30_the_wait_reads_a_payment_being_sent(self):  # check v1, finding 11
        self.pay(self.a)
        self.flight = {'a'}  # between two attempts: no HTLC in a commitment, pay_invoice runs
        self.leave()
        self.advance(600)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1)
        self.assertEqual([], self.java.stops())
        self.flight = set()
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())


class TestWithOtherReasons(_Out):
    """O8-O11, O20, O26: the text, and other reasons' ends while a payment is live"""

    def test_o8_a_request_and_a_payment_share_the_notification(self):
        self.create(self.a, 'r1')
        token = self.pay(self.b)
        self.flight = {'b'}
        self.assertEqual([('update', 'Waiting for 1 payment · Sending a payment', 1_800_000_600_000)],
                         self.java.updates())
        self.advance(600, away=False)  # r1's window ends, the payment goes on
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(('update', 'Sending a payment', 0), self.java.updates()[-1])
        self.hold.payment_done(token)
        self.advance(1, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.flight = set()
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())

    def test_o9_a_payment_while_a_request_holds_starts_nothing_new(self):
        self.create(self.a, 'r1')
        self.pay(self.a)
        self.assertEqual(1, len(self.java.starts()))
        self.assertEqual(('update', 'Waiting for 1 payment · Sending a payment', 1_800_000_600_000),
                         self.java.updates()[-1])

    def test_o10_the_page_released_while_a_payment_is_live_stops_nothing(self):
        self.hold.hold(self.a, 'k1', 0)
        token = self.pay(self.b)
        self.flight = {'b'}
        self.hold.release('k1')
        self.assertEqual([], self.java.stops())
        self.assertEqual(('update', 'Sending a payment', 0), self.java.updates()[-1])
        self.hold.payment_done(token)
        self.flight = set()
        self.advance(1, away=False)
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())

    def test_o11_the_last_request_paid_while_a_payment_is_live_keeps_holding(self):
        self.create(self.a, 'r1')
        self.pay(self.b)
        self.paid(self.a, 'r1')
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(('update', 'Sending a payment', 0), self.java.updates()[-1])

    def test_o20_a_payment_noted_while_settling_holds(self):
        self.create(self.a, 'r1')
        self.busy = {'a'}
        self.paid(self.a, 'r1')
        self.assertEqual(Phase.SETTLING, self.hold._phase)
        self.pay(self.b)
        self.assertEqual(Phase.HOLDING, self.hold._phase)

    def test_o26_br168_the_text_follows_the_payment_at_once(self):
        self.create(self.a, 'r1')
        self.create(self.a, 'r2')
        self.paid(self.a, 'r1')
        self.assertEqual(('update', 'Waiting for 1 payment', 1_800_000_600_000), self.java.updates()[-1])
        self.busy = {'a'}
        self.paid(self.a, 'r2')
        self.assertEqual(Phase.SETTLING, self.hold._phase)
        self.assertEqual(('update', 'Finishing the payment', 0), self.java.updates()[-1])
        posted = len(self.java.updates())
        self.advance(1, away=False)
        self.assertEqual(posted, len(self.java.updates()))


class TestCloseAndRestricted(_Out):
    """O12, O12c, O13, O15, O27, O29"""

    def test_o12_a_close_dismisses_the_requests_and_a_payment_keeps_holding(self):  # check v1, finding 1, rule (a)
        self.create(self.a, 'r1')
        self.pay(self.b)
        self.flight = {'b'}
        self.leave()
        self.java.closed = True
        self.advance(1)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(('update', 'Sending a payment', 0), self.java.updates()[-1])
        self.assertIn((id(self.a), 'r1'), self.hold._dismissed)
        self.advance(598)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1)
        self.assertEqual(Phase.ENDING, self.hold._phase)  # the bound, not the Close
        self.advance(150)
        self.assertEqual([('stop', 'the hold ends after waiting for a payment in flight')], self.java.stops())

    def test_o12c_a_close_read_when_the_text_says_sending_already_is_posted_again(self):
        # the fixer's own mutation (rule 6): the post of rule (a) is what disarms Java's backstop of the Close, so it is
        # made even when the notification already says «Sending a payment» (the Close pressed while the tick that ended
        # the request's window ran, read at the next tick); without force it was skipped, and nothing saw it (0 red)
        self.create(self.a, 'r1')
        self.advance(300, away=False)
        self.pay(self.b)
        self.flight = {'b'}
        self.leave()
        self.advance(300)  # r1's window ends, the payment goes on
        self.assertEqual(('update', 'Sending a payment', 0), self.java.updates()[-1])
        posted = len(self.java.updates())
        self.java.closed = True
        self.advance(1)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(posted + 1, len(self.java.updates()))
        self.assertEqual(('update', 'Sending a payment', 0), self.java.updates()[-1])

    def test_o12b_a_close_with_requests_only_ends_as_before(self):
        self.create(self.a, 'r1')
        self.java.closed = True
        self.advance(1, away=False)  # the tick reads the Close, then ends its wait: nothing is busy
        self.assertEqual([('stop', 'closed by the user')], self.java.stops())

    def test_o13_restricted_at_the_note_while_holding_and_back(self):
        self.java.restricted = True
        self.pay(self.a)
        self.assertEqual([], self.java.starts())
        self.java.restricted = False
        self.back()
        self.assertEqual([SENDING], self.java.starts())
        self.java.restricted = True
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the battery is restricted')], self.java.stops())
        self.java.restricted = False
        self.back()
        self.assertEqual([SENDING, SENDING], self.java.starts())
        # O13b (check v1, finding 4): the hold started again waits at its end for the payer's wallet
        self.leave()
        self.busy = {'a'}
        self.advance(600)
        self.advance(149)
        self.assertEqual(1, len(self.java.stops()))
        self.advance(1)
        self.assertEqual(('stop', 'the hold ends after waiting for a payment in flight'), self.java.stops()[-1])

    def test_o15_the_end_of_the_app_clears_the_payment(self):
        self.pay(self.a)
        self.hold.end('the app closes')
        self.assertEqual([('stop', 'the app closes')], self.java.stops())
        self.back()
        self.assertEqual(1, len(self.java.starts()))

    def test_o27_a_close_read_while_settling_keeps_the_deadline(self):  # check v1, finding 2
        self.create(self.a, 'r1')
        self.leave()
        self.busy = {'a'}
        self.paid(self.a, 'r1')
        self.advance(149)
        self.assertEqual([], self.java.stops())
        self.java.closed = True
        self.advance(1)
        self.assertEqual([('stop', 'closed by the user')], self.java.stops())

    def test_o29_a_payment_after_a_close_not_yet_read_survives(self):  # check v1, finding 9
        self.create(self.a, 'r1')
        self.java.closed = True
        self.pay(self.b)
        self.assertEqual(SENDING, self.java.starts()[-1])  # a Java start (the Close's backstop disarmed)
        self.assertEqual(2, len(self.java.starts()))
        self.advance(1, away=False)
        self.assertEqual([], self.java.stops())
        self.assertEqual(Phase.HOLDING, self.hold._phase)


class TestTheBudgetAndALoadedWallet(_Out):
    """O14, O14b, O14c, O16, O28, O28b: F3 and the budget of leaves"""

    def test_o14_a_wallet_loaded_with_a_payment_in_flight_holds(self):
        self.flight = {'a'}
        self.hold.note_wallet(self.a, [], True)
        self.assertEqual([SENDING], self.java.starts())

    def test_o14_loaded_in_the_background_starts_nothing_until_a_return(self):
        self.flight = {'a'}
        self.hold.note_wallet(self.a, [], False)
        self.assertEqual([], self.java.starts())
        self.back()
        self.assertEqual([SENDING], self.java.starts())

    def test_o14d_the_reason_of_a_loaded_wallet_ends_when_its_payment_settles(self):
        # the implementer's own mutation (rule 6): F3's reason made with its coroutine «running» survived every cell
        # (0 red); a loaded wallet has no coroutine of ours, so its reason ends with the payment, in front as away
        self.flight = {'a'}
        self.hold.note_wallet(self.a, [], True)
        self.advance(1, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.flight = set()
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.assertEqual({}, self.hold._outgoing)

    def test_o14_loaded_with_nothing_in_flight_starts_nothing(self):
        self.hold.note_wallet(self.a, [], True)
        self.assertEqual([], self.java.starts())
        self.assertEqual({}, self.hold._outgoing)

    def test_o14b_a_failing_read_at_a_load_creates_nothing(self):  # check v1, finding 6
        self.flight_raises = {'a'}
        with self.assertLogs(level='WARNING') as logs:
            self.hold.note_wallet(self.a, [], True)
        self.assertEqual([], self.java.starts())
        self.assertEqual({}, self.hold._outgoing)
        self.assertEqual(1, sum('could not read a payment in flight' in line for line in logs.output))

    def test_o14b_the_default_predicate_on_a_wallet_without_lightning_creates_nothing(self):
        hold = PaymentHold(self.java, post=lambda f: f(), start_ticking=lambda: None, clock=lambda: self.now,
                           wall=lambda: self.wall)
        hold.note_wallet(self.a, [], True)  # the stand-in wallet has no lnworker
        self.assertEqual([], self.java.starts())

    def test_o14c_a_wallet_loaded_again_gets_no_new_budget(self):  # check v2, V2
        self.flight = {'a'}
        self.hold.note_wallet(self.a, [], True)
        for leave in range(2):
            self.leave()
            self.advance(600)
            self.advance(150)
            self.back()
        self.assertEqual(2, len(self.java.starts()))  # the load, then one return: the budget is spent
        self.hold.note_wallet(self.a, [], True)  # the same wallet selected again
        self.assertEqual(2, len(self.java.starts()))

    def test_o16_a_failing_read_holds_only_within_the_present_leave(self):  # check v1, 13a
        token = self.pay(self.a)
        self.hold.payment_done(token)
        self.flight_raises = {'a'}
        self.leave()
        with self.assertLogs(level='WARNING') as logs:
            for _ in range(5):
                self.advance(1)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(1, sum('could not read a payment in flight' in line for line in logs.output))
        self.advance(595)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.back()
        self.assertEqual(1, len(self.java.starts()))

    def test_o28_a_payment_stuck_for_days_holds_over_two_leaves_only(self):  # check v1, finding 7
        self.pay(self.a)
        self.flight = {'a'}
        for _ in range(2):
            self.leave()
            self.advance(600)
            self.advance(150)
            self.back()
        self.assertEqual([SENDING, SENDING], self.java.starts())
        self.assertEqual(2, len(self.java.stops()))
        self.assertEqual(Phase.IDLE, self.hold._phase)  # in front too: no hold

    def test_o28b_a_coroutine_that_never_ends_spends_its_budget_too(self):  # check v2, V1
        self.pay(self.a)  # never done, nothing in flight (a swap waiting for its server, say)
        for _ in range(2):
            self.leave()
            self.advance(600)
            self.advance(1)
            self.back()
        self.assertEqual([SENDING, SENDING], self.java.starts())
        self.assertEqual(Phase.IDLE, self.hold._phase)


class TestSettlingWaitsForEveryWallet(_Out):
    """O17-O19c: BR-166"""

    def test_o17_the_board_cell(self):
        self.create(self.a, 'r1')
        self.advance(300, away=False)
        self.create(self.b, 'r2')
        self.leave()
        self.busy = {'a'}
        self.advance(300)
        self.b.requests['r2'].status = PR_PAID
        self.hold.on_request_status(self.b, 'r2', PR_PAID)
        self.advance(1)
        self.assertEqual([], self.java.stops())
        self.busy = set()
        self.advance(1)
        self.assertEqual([('stop', 'the payment has settled')], self.java.stops())

    def test_o18_the_paid_wallet_busy_waits_up_to_150_s(self):
        self.create(self.a, 'r1')
        self.leave()
        self.busy = {'a'}
        self.paid(self.a, 'r1')
        self.advance(31)
        self.assertEqual([], self.java.stops())
        self.advance(118)
        self.assertEqual([], self.java.stops())
        self.advance(1)
        self.assertEqual([('stop', 'the payment settles too long')], self.java.stops())

    def test_o19_paid_during_the_ending_wait_keeps_its_deadline(self):
        self.hold.hold(self.a, 'k1', 0)
        self.leave()
        self.busy = {'a'}
        self.advance(600)
        self.assertEqual(Phase.ENDING, self.hold._phase)  # T
        self.advance(100)
        self.hold.on_request_status(self.a, 'k1', PR_PAID)  # T + 100
        self.assertEqual(Phase.SETTLING, self.hold._phase)
        # BR-168 from the ENDING wait too (review B, N-7): the text follows the payment at once
        self.assertEqual(('update', 'Finishing the payment', 0), self.java.updates()[-1])
        self.advance(49)
        self.assertEqual([], self.java.stops())
        self.advance(1)  # T + 150
        self.assertEqual([('stop', 'the payment settles too long')], self.java.stops())

    def test_o19c_a_close_read_in_the_ending_wait_keeps_its_deadline(self):  # check v1, finding 2; review A, F4
        self.hold.hold(self.a, 'k1', 0)
        self.leave()
        self.busy = {'a'}
        self.advance(600)
        self.assertEqual(Phase.ENDING, self.hold._phase)  # T
        self.advance(99)
        self.java.closed = True
        self.advance(1)  # T + 100: the tick reads the Close
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.assertEqual([], self.java.stops())
        self.advance(49)
        self.assertEqual([], self.java.stops())
        self.advance(1)  # T + 150
        self.assertEqual([('stop', 'closed by the user')], self.java.stops())

    def test_o19b_paid_late_in_the_ending_wait_settles_30_s_more(self):  # check v1, finding 12
        self.hold.hold(self.a, 'k1', 0)
        self.leave()
        self.busy = {'a'}
        self.advance(600)  # T
        self.advance(145)
        self.hold.on_request_status(self.a, 'k1', PR_PAID)  # T + 145
        self.advance(29)
        self.assertEqual([], self.java.stops())
        self.advance(1)  # T + 175
        self.assertEqual([('stop', 'the payment settles too long')], self.java.stops())


class TestTheShieldOfThePaidEvent(_Out):
    """O31 (check v2, E9): the event runs inline in the HTLC switch, before the fulfil"""

    def test_o31_a_raising_post_leaves_the_event_whole(self):
        self.create(self.a, 'r1')

        def raising(*args):
            raise RuntimeError('jnius')
        self.java.update = raising
        self.busy = {'a'}
        self.paid(self.a, 'r1')  # no exception
        self.assertEqual(Phase.SETTLING, self.hold._phase)

    def test_o31_anything_else_raising_never_escapes(self):
        self.create(self.a, 'r1')
        with mock.patch.object(self.hold, '_live', side_effect=RuntimeError('boom')):
            with self.assertLogs(level='WARNING') as logs:
                self.paid(self.a, 'r1')
                self.paid(self.a, 'r1')
        self.assertEqual(1, sum('the paid event failed' in line for line in logs.output))


class TestOnRealChannels(ElectrumTestCase):
    """O23, O5d (check v1, finding 5): payment_in_flight, and a hold built with it by default, on a pair of real test
    channels; bob is the app, the payer"""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        alice_lnwallet = self.create_mock_lnwallet(name='alice')
        bob_lnwallet = self.create_mock_lnwallet(name='bob')
        self.alice, self.bob = create_test_channels(alice_lnwallet=alice_lnwallet, bob_lnwallet=bob_lnwallet)
        self.wallet = SimpleNamespace(lnworker=SimpleNamespace(channels={self.bob.channel_id: self.bob}, _paying=set()))
        self.preimage = b'\x02' * 32
        self.htlc = UpdateAddHtlc(payment_hash=bitcoin.sha256(self.preimage), amount_msat=100_000_000, cltv_abs=5,
                                  timestamp=0)

    def send_and_settle(self, check):
        """our HTLC through its life; check(expected) after each step"""
        check(False)
        htlc_id = self.bob.add_htlc(self.htlc).htlc_id
        self.alice.receive_htlc(self.htlc)
        check(True)  # proposed, not yet signed
        _force_state_transition(self.bob, self.alice)
        check(True)  # in both commitments: the receiver holds it
        self.alice.settle_htlc(self.preimage, htlc_id)
        self.bob.receive_htlc_settle(self.preimage, htlc_id)
        check(True)  # fulfilled, not yet removed
        _force_state_transition(self.alice, self.bob)
        check(False)  # removed from both commitments, both revoked

    async def test_o23_our_htlc_is_in_flight_until_it_is_irrevocably_removed(self):
        self.send_and_settle(lambda expected: self.assertEqual(expected, payment_in_flight(self.wallet)))

    async def test_o23_pay_invoice_running_is_in_flight(self):
        self.wallet.lnworker._paying.add(b'\x03' * 32)
        self.assertTrue(payment_in_flight(self.wallet))

    async def test_o23_a_channel_that_left_open_and_shutdown_waits_for_the_chain(self):
        self.bob.add_htlc(self.htlc)
        self.alice.receive_htlc(self.htlc)
        _force_state_transition(self.bob, self.alice)
        for state, flight in ((ChannelState.SHUTDOWN, True), (ChannelState.FORCE_CLOSING, False),
                              (ChannelState.CLOSED, False)):
            with mock.patch.object(self.bob, 'get_state', return_value=state):
                self.assertEqual(flight, payment_in_flight(self.wallet), state)

    async def test_o23_a_wallet_without_lightning(self):
        self.assertFalse(payment_in_flight(SimpleNamespace(lnworker=None)))
        self.assertFalse(payment_in_flight(object()))

    async def test_o5d_the_default_predicate_holds_while_our_htlc_lives(self):
        java = FakeJava()
        now = [1000.0]
        hold = PaymentHold(java, post=lambda f: f(), start_ticking=lambda: None, clock=lambda: now[0],
                           wall=lambda: W, busy=lambda w: False)
        htlc_id = self.bob.add_htlc(self.htlc).htlc_id
        self.alice.receive_htlc(self.htlc)
        token = hold.note_payment(self.wallet)
        hold.payment_done(token)

        def tick():
            now[0] += 1
            hold.tick()
        _force_state_transition(self.bob, self.alice)
        tick()
        self.assertEqual(Phase.HOLDING, hold._phase)
        self.alice.settle_htlc(self.preimage, htlc_id)
        self.bob.receive_htlc_settle(self.preimage, htlc_id)
        tick()
        self.assertEqual(Phase.HOLDING, hold._phase)
        _force_state_transition(self.alice, self.bob)
        tick()
        self.assertEqual(Phase.ENDING, hold._phase)
        tick()
        self.assertEqual([('stop', 'the hold ends')], java.stops())


class TestAwayPeersWithAPayment(_Decider):
    """O24: AwayPeers reads a REAL hold built with the default predicate, the payer's lnworker read as it is"""

    def test_o24_a_payment_pauses_nothing_and_its_end_pauses_both(self):
        java = FakeJava()
        java.away = 5000
        now = [1000.0]
        self.a.lnworker._paying = {b'\x04' * 32}
        hold = PaymentHold(java, post=lambda f: f(), start_ticking=lambda: None, clock=lambda: now[0],
                           wall=lambda: W, busy=lambda w: False, get_wallets=lambda: list(self.wallets))
        self.hold = hold
        self.clock.away = 5000
        token = hold.note_payment(self.a)
        self.assertEqual(Phase.HOLDING, hold._phase)
        self.tick()
        self.assertEqual([], self.pauses())
        hold.payment_done(token)
        now[0] += 1
        hold.tick()
        self.tick()
        self.assertEqual([], self.pauses())  # pay_invoice still runs
        self.a.lnworker._paying = set()
        for _ in range(2):
            now[0] += 1
            hold.tick()
        self.assertEqual(Phase.IDLE, hold._phase)
        self.tick()
        self.assertEqual(['a', 'b'], self.pauses())


class _Recorder:
    """the hold as the payment entries see it"""

    def __init__(self, log, *, raises=False):
        self.log = log
        self.raises = raises

    def note_payment(self, wallet):
        if self.raises:
            raise RuntimeError('the hold failed')
        self.log.append(('note', wallet))
        return 'token'

    def payment_done(self, token):
        self.log.append(('done', token))


class TestThePaymentEntry(unittest.TestCase):
    """O21, O21b: the real QEWallet.pay_lightning_invoice (the body under auth_protect, and the wrapper itself, reached
    through QEInvoice.payLightningInvoice) on stand-in objects"""

    def setUp(self):
        self.log = []
        log = self.log

        class LNWorker:
            raises = False

            async def pay_invoice(self, invoice, amount_msat=None):
                log.append(('pay', amount_msat))
                if self.raises:
                    raise RuntimeError('no route')
                return True, []

        self.lnworker = LNWorker()
        self.abstract_wallet = SimpleNamespace(save_invoice=lambda inv: log.append(('save',)), lnworker=self.lnworker)
        self.invoice = SimpleNamespace(get_amount_msat=lambda: 20_000_000, get_id=lambda: 'i1',
                                       set_amount_msat=lambda m: None)
        self.coros = []
        self.addCleanup(lambda: [coro.close() for coro in self.coros])  # one scheduled and never run is closed
        self.schedule_raises = False

        def schedule(coro, loop):
            if self.schedule_raises:
                coro.close()
                raise RuntimeError('Event loop is closed')
            log.append(('schedule',))
            self.coros.append(coro)
        for target, value in ((qewallet.asyncio, 'run_coroutine_threadsafe'),):
            patcher = mock.patch.object(target, value, side_effect=schedule)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(qewallet, 'get_asyncio_loop', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def qewallet_stand_in(self):
        log = self.log
        obj = types.SimpleNamespace(wallet=self.abstract_wallet, _invoiceModel=None, _logger=qewallet.get_logger('t'),
                                    paymentFailed=SimpleNamespace(emit=lambda *a: log.append(('failed',) + a)))
        return obj

    def run_coros(self):
        for coro in self.coros:
            asyncio.run(coro)

    def body(self, obj):
        return qewallet.QEWallet.pay_lightning_invoice.__wrapped__(obj, self.invoice)

    def test_o21_note_then_schedule_then_done_after_the_payment(self):
        with mock.patch.object(PaymentHold, '_instance', _Recorder(self.log)):
            self.body(self.qewallet_stand_in())
            self.run_coros()
        self.assertEqual([('save',), ('note', self.abstract_wallet), ('schedule',), ('pay', 20_000_000),
                          ('done', 'token')], self.log)

    def test_o21_done_after_a_failing_payment(self):
        self.lnworker.raises = True
        with mock.patch.object(PaymentHold, '_instance', _Recorder(self.log)):
            self.body(self.qewallet_stand_in())
            self.run_coros()
        self.assertEqual([('save',), ('note', self.abstract_wallet), ('schedule',), ('pay', 20_000_000),
                          ('failed', 'i1', 'no route'), ('done', 'token')], self.log)

    def test_o21_a_failing_hold_never_stops_the_payment(self):
        with mock.patch.object(PaymentHold, '_instance', _Recorder(self.log, raises=True)):
            self.body(self.qewallet_stand_in())
            self.run_coros()
        self.assertEqual([('save',), ('schedule',), ('pay', 20_000_000)], self.log)

    def test_o21_a_failing_schedule_ends_the_reason_at_once(self):  # check v1, 13d
        self.schedule_raises = True
        with mock.patch.object(PaymentHold, '_instance', _Recorder(self.log)):
            with self.assertRaises(RuntimeError):
                self.body(self.qewallet_stand_in())
        self.assertEqual([('save',), ('note', self.abstract_wallet), ('done', 'token')], self.log)

    def test_o21b_the_confirmation_boundary(self):  # check v1, finding 10 (M2)
        from electrum.gui.qml.auth import AuthMixin
        from electrum.gui.qml.qeinvoice import QEInvoice
        log = self.log
        stand_in = self.qewallet_stand_in()

        class TheWallet:  # the QEWallet as QEInvoice and auth_protect see it
            pay_lightning_invoice = qewallet.QEWallet.pay_lightning_invoice
            _auth_logger = qewallet.get_logger('t')
            authRequired = SimpleNamespace(emit=lambda method, message: log.append(('auth', message)))

            def ln_auth_rejected(self):
                log.append(('rejected',))
        the_wallet = TheWallet()
        the_wallet.__dict__.update(vars(stand_in))
        invoice = SimpleNamespace(canPay=True, invoiceType=QEInvoice.Type.LightningInvoice,
                                  amount=SimpleNamespace(isEmpty=False), _effectiveInvoice=self.invoice,
                                  _wallet=the_wallet, _paid_in_this_session=False)
        with mock.patch.object(PaymentHold, '_instance', _Recorder(log)):
            QEInvoice.payLightningInvoice(invoice)
            self.assertEqual([('auth', 'Pay lightning invoice?')], log)
            AuthMixin.authCancel(the_wallet)  # «No»
            self.assertEqual([('auth', 'Pay lightning invoice?'), ('rejected',)], log)
            QEInvoice.payLightningInvoice(invoice)
            AuthMixin.authProceed(the_wallet)  # «Yes»
        self.assertEqual([('auth', 'Pay lightning invoice?'), ('rejected',), ('auth', 'Pay lightning invoice?'),
                          ('save',), ('note', self.abstract_wallet), ('schedule',)], log)


class TestTheReverseSwapEntry(unittest.TestCase):
    """O22 (F2): the real QESwapHelper.do_reverse_swap on a stand-in"""

    def setUp(self):
        self.log = []
        log = self.log
        self.coros = []
        self.schedule_raises = False

        def schedule(coro, loop):
            if self.schedule_raises:
                coro.close()
                raise RuntimeError('Event loop is closed')
            log.append(('schedule',))
            self.coros.append(coro)
        for target, name, kw in ((qeswaphelper.asyncio, 'run_coroutine_threadsafe', {'side_effect': schedule}),
                                 (qeswaphelper, 'get_asyncio_loop', {'return_value': None})):
            patcher = mock.patch.object(target, name, **kw)
            patcher.start()
            self.addCleanup(patcher.stop)

    def helper(self, *, swap_raises=False, destroyed=False):
        log = self.log
        coros = self.coros  # the helper is destroyed right after the schedule

        async def wait():
            return True

        async def reverse_swap(**kwargs):
            log.append(('swap', kwargs['lightning_amount_sat']))
            if swap_raises:
                raise RuntimeError('server gone')
            return 'txid'
        swap_manager = SimpleNamespace(is_initialized=SimpleNamespace(wait=wait), reverse_swap=reverse_swap,
                                       get_fee_for_txbatcher=lambda: 0)
        self.abstract_wallet = SimpleNamespace(lnworker=SimpleNamespace(swap_manager=swap_manager))

        class Helper:
            _logger = qeswaphelper.get_logger('t')
            swap_transport = object()
            serverMiningfee = SimpleNamespace(satsInt=100)
            miningfee = SimpleNamespace(satsInt=0)

            def __setattr__(self, name, value):
                if destroyed and coros and name in ('state', 'userinfo'):
                    raise RuntimeError('wrapped C/C++ object has been deleted')
                object.__setattr__(self, name, value)
        helper = Helper()
        object.__setattr__(helper, '_wallet', SimpleNamespace(wallet=self.abstract_wallet))
        return helper

    def run_it(self, helper):
        with mock.patch.object(PaymentHold, '_instance', _Recorder(self.log)):
            qeswaphelper.QESwapHelper.do_reverse_swap(helper, 50_000, 40_000)
            for coro in self.coros:
                asyncio.run(coro)

    def test_o22_note_before_the_schedule_done_after_the_swap(self):
        self.run_it(self.helper())
        self.assertEqual([('note', self.abstract_wallet), ('schedule',), ('swap', 50_000), ('done', 'token')], self.log)

    def test_o22_done_after_a_failing_swap(self):
        self.run_it(self.helper(swap_raises=True))
        self.assertEqual([('note', self.abstract_wallet), ('schedule',), ('swap', 50_000), ('done', 'token')], self.log)

    def test_o22_done_when_the_helper_is_destroyed(self):
        self.run_it(self.helper(destroyed=True))  # «Performing swap...» raises before the swap, inside its guard
        self.assertEqual([('note', self.abstract_wallet), ('schedule',), ('done', 'token')], self.log)

    def test_o22_a_failing_schedule_ends_the_reason_at_once(self):  # as O21's (check v1, 13d); review A, F7
        self.schedule_raises = True
        with self.assertRaises(RuntimeError):
            self.run_it(self.helper())
        self.assertEqual([('note', self.abstract_wallet), ('done', 'token')], self.log)

    def test_o22_no_transport_notes_nothing(self):  # BR-873: before Started, and before the token
        helper = self.helper()
        helper.swap_transport = None
        with self.assertRaises(AssertionError):
            self.run_it(helper)
        self.assertEqual([], self.log)


class TestLinters(unittest.TestCase):
    """linter: PaymentHoldService.java, qepaymenthold.py and qeapp.py read as text"""

    def test_l_j1_an_update_disarms_the_close_backstop_only_while_holding(self):
        """linter — check v1, finding 1, rule (a)"""
        java = _read('electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'hold', 'PaymentHoldService.java')
        update = java[java.index('public static void update(String text, long endMs) {'):]
        update = update[:update.index('\n    }\n')]
        guard = update.index('if (!holding)\n                    return;')
        disarm = update.index('mainHandler.removeCallbacks(service.closeBackstop);')
        self.assertLess(guard, disarm)
        self.assertLess(disarm, update.index('nm.notify('))
        self.assertEqual(1, update.count('removeCallbacks('))

    def test_l_s_the_new_texts(self):
        """linter — one msgid each"""
        hold = _read('electrum', 'gui', 'qml', 'qepaymenthold.py')
        self.assertEqual(1, hold.count("_('Sending a payment')"))
        self.assertEqual(1, hold.count("_('Finishing the payment')"))
        self.assertNotIn("_('Payment received')", hold)
        app = _read('electrum', 'gui', 'qml', 'qeapp.py')
        self.assertEqual(1, app.count("_('Payment received: {}')"))


if __name__ == '__main__':
    unittest.main()
