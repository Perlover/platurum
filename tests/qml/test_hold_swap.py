"""Platurum (BR-170, track swap-wait, plan v1 + edits E1-E9 of its check): a normal swap (on-chain to Lightning) the user
confirmed keeps the payment hold while it is in progress — the server's HTLCs awaited, or the swap funded and its
preimage not yet revealed — with the outgoing reason's bound, budget and Close rule, and its own text
(electrum/gui/qml/qepaymenthold.py: note_swap, swap_pending; electrum/gui/qml/qeswaphelper.py: do_normal_swap).

Kinds of cells:
- behaviour, PaymentHold's reasons and phases with the recording Java stand-in of test_payment_hold (FakeJava) and the
  stand-ins of test_hold_outgoing (_Out: a clock, a wall clock, `busy` and `in_flight` keyed by the wallet's name), plus
  `swap_pending` keyed the same way; tick() is called by the cell. Every expected value is a literal written here from
  plan v1 (the window after leaving, the wait for a payment in flight, the budget of leaves, the texts), the end in ms
  counted from the cell's own wall, never read from the module;
- behaviour of AwayPeers reading a real hold whose swap read is the DEFAULT predicate over a stand-in lnworker;
- behaviour of the real entry QESwapHelper.do_normal_swap on stand-in objects;
- one linter (it reads qepaymenthold.py as text), labelled `linter`.

The predicate's source, LNWallet.pending_client_swaps, on a real SwapManager: tests/test_swap_wait_core.py. What only a
device shows: the process not frozen and the peer kept while the server's HTLCs come (the track's report, DV1-DV6).
"""
import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from electrum.gui.qml import qeswaphelper
from electrum.gui.qml.qepaymenthold import PaymentHold, Phase

from .test_payment_hold import FakeJava
from .test_hold_on_create import Wallet, W
from .test_hold_outgoing import _Out
from .test_away_peers import _Decider

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SWAP = 'Lightning swap in progress'
SWAP_START = ('start', 'Platurum', 'Lightning swap in progress', 'Payment requests', 0, 'Close')


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class _Swap(_Out):

    def setUp(self):
        super().setUp()
        self.pending = set()  # names of the wallets with a swap in progress
        self.pending_raises = set()
        self.hold = PaymentHold(self.java, post=lambda f: f(), start_ticking=self._start_ticking,
                                clock=lambda: self.now, wall=lambda: self.wall,
                                busy=lambda w: getattr(w, 'name', None) in self.busy,
                                get_wallets=lambda: list(self.loaded), in_flight=self._in_flight,
                                swap_pending=self._swap_pending)

    def _swap_pending(self, wallet):
        name = getattr(wallet, 'name', None)
        if name in self.pending_raises:
            raise RuntimeError('a swap read failed')
        return name in self.pending

    def swap(self, wallet):
        return self.hold.note_swap(wallet)


class TestASwapHolds(_Swap):
    """S1-S4, S8, S14: the reason, its end, its bound"""

    def test_s1_a_swap_noted_in_front_starts_the_hold_without_countdown_and_close(self):
        self.swap(self.a)
        self.assertEqual([SWAP_START], self.java.starts())
        self.assertIs(int, type(self.java.starts()[0][4]))
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(1, self.ticking)

    def test_s2_ended_and_not_pending_ends_the_hold(self):
        token = self.swap(self.a)
        self.hold.payment_done(token)
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.assertEqual([], self.java.updates())

    def test_s3_ended_but_funded_holds_until_the_preimage_then_waits_for_the_fulfil(self):
        token = self.swap(self.a)
        self.pending = {'a'}  # funded, the server's claim not yet seen
        self.hold.payment_done(token)  # the coroutine returns at the broadcast
        self.leave()
        for _ in range(300):
            self.advance(1)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual([], self.java.stops())
        self.pending = set()  # the preimage found
        self.busy = {'a'}  # the fulfil not yet signed
        self.advance(1)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(149)
        self.assertEqual([], self.java.stops())
        self.busy = set()
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())

    def test_s4_a_running_swap_holds_to_the_bound_and_two_leaves_spend_its_budget(self):
        self.swap(self.a)
        self.pending = {'a'}
        self.leave()
        self.advance(599.9)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(0.1)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(150)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.back()
        self.assertEqual([SWAP_START, SWAP_START], self.java.starts())
        self.leave()
        self.advance(600)
        self.advance(150)
        self.assertEqual(2, len(self.java.stops()))
        self.back()  # the third return: the budget of two leaves is spent
        self.assertEqual(2, len(self.java.starts()))
        self.advance(1, away=False)
        self.assertEqual(Phase.IDLE, self.hold._phase)

    def test_s8_the_wallet_closed_drops_the_swap(self):
        self.swap(self.a)
        self.pending = {'a'}
        self.loaded = [self.b]
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.assertEqual({}, self.hold._outgoing)

    def test_s14_in_front_a_swap_holds_without_end_and_without_writes(self):
        self.swap(self.a)
        for _ in range(3600):
            self.advance(1, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual([], self.java.stops())
        self.assertEqual([], self.java.updates())


class TestTheTextsAndTheClose(_Swap):
    """S5, S5b, S5c, S6, S13, S16, S20: the text with other reasons, the user's Close. S5, S5b and S5c read the Close's
    own post as the list of updates since the Close (review round 1, B-F1): the same tick's post of the live reasons'
    text comes after it and would hide it in the last update"""

    def test_s5_a_close_dismisses_the_request_and_the_swap_keeps_holding(self):
        self.create(self.a, 'r1')
        self.swap(self.b)
        self.pending = {'b'}
        self.leave()
        posted = len(self.java.updates())
        self.java.closed = True
        self.advance(1)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual([('update', SWAP, 0)], self.java.updates()[posted:])
        self.assertIn((id(self.a), 'r1'), self.hold._dismissed)
        self.advance(598)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1)
        self.assertEqual(Phase.ENDING, self.hold._phase)  # the bound, not the Close

    def test_s5b_a_close_with_a_payment_and_a_swap_names_both(self):  # check of v1, E7
        self.create(self.a, 'r1')
        self.pay(self.b)
        self.swap(self.b)
        self.leave()
        posted = len(self.java.updates())
        self.java.closed = True
        self.advance(1)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual([('update', 'Sending a payment · Lightning swap in progress', 0)],
                         self.java.updates()[posted:])

    def test_s5c_a_swap_past_its_budget_adds_no_text_to_the_close(self):  # check of v1, E7: live reasons only
        self.pending = {'a'}
        token = self.swap(self.a)
        self.hold.payment_done(token)
        for _ in range(2):  # both leaves of its budget
            self.leave()
            self.advance(600)
            self.advance(150)
            self.back()
        self.assertEqual(2, len(self.java.stops()))
        self.create(self.b, 'r1')
        self.pay(self.b)
        self.leave()
        posted = len(self.java.updates())
        self.java.closed = True
        self.advance(1)
        self.assertEqual([('update', 'Sending a payment', 0)], self.java.updates()[posted:])

    def test_s6_the_combined_texts(self):
        self.create(self.a, 'r1')
        self.swap(self.b)
        self.assertEqual(('update', 'Waiting for 1 payment · Lightning swap in progress', 1_800_000_600_000),
                         self.java.updates()[-1])
        token = self.pay(self.b)
        self.assertEqual(('update', 'Waiting for 1 payment · Sending a payment · Lightning swap in progress',
                          1_800_000_600_000), self.java.updates()[-1])
        self.advance(600, away=False)  # r1's window ends
        self.assertEqual(('update', 'Sending a payment · Lightning swap in progress', 0), self.java.updates()[-1])
        self.hold.payment_done(token)
        self.advance(1, away=False)  # the payment dropped: nothing in flight
        self.assertEqual(('update', SWAP, 0), self.java.updates()[-1])

    def test_s6b_the_payment_alone_says_what_it_said(self):
        swap_token = self.swap(self.a)
        self.pay(self.b)
        self.flight = {'b'}
        self.hold.payment_done(swap_token)
        self.advance(1, away=False)  # the swap dropped (ended, not pending)
        self.assertEqual(('update', 'Sending a payment', 0), self.java.updates()[-1])

    def test_s20_a_funded_swap_is_told_as_a_swap(self):
        """review round 1, the fixer's own mutation (the text counted only the swaps whose coroutine runs): the
        coroutine ended at the broadcast and the swap is pending (funded) ⇒ the text names the swap, here beside a
        request created then"""
        self.pending = {'a'}
        token = self.swap(self.a)
        self.hold.payment_done(token)
        self.advance(1, away=False)
        posted = len(self.java.updates())
        self.create(self.b, 'r1')
        self.assertEqual([('update', 'Waiting for 1 payment · Lightning swap in progress', 1_800_000_601_000)],
                         self.java.updates()[posted:])

    def test_s13_the_last_request_paid_while_a_swap_is_live_keeps_holding(self):
        self.create(self.a, 'r1')
        self.swap(self.b)
        self.paid(self.a, 'r1')
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(('update', SWAP, 0), self.java.updates()[-1])

    def test_s16_a_swap_after_a_close_not_yet_read_survives(self):  # check of v1, E6d (O29 with a swap)
        self.create(self.a, 'r1')
        self.java.closed = True
        self.swap(self.b)
        self.assertEqual(SWAP_START, self.java.starts()[-1])
        self.assertEqual(2, len(self.java.starts()))
        self.advance(1, away=False)
        self.assertEqual([], self.java.stops())
        self.assertEqual(Phase.HOLDING, self.hold._phase)


class TestRestrictedFailingAndTheEnd(_Swap):
    """S7, S9, S9b, S9c, S15"""

    def test_s7_restricted_at_the_note_starts_nothing(self):
        self.java.restricted = True
        self.swap(self.a)
        self.assertEqual([], self.java.starts())
        self.assertEqual(Phase.IDLE, self.hold._phase)

    def test_s9_a_raising_read_holds_within_the_leave_only(self):
        """injected failure — the default read never fails, see swap_pending (review round 1, A-F2)"""
        token = self.swap(self.a)
        self.pending_raises = {'a'}
        self.hold.payment_done(token)
        self.leave()
        with mock.patch.object(self.hold.logger, 'warning') as warning:
            for _ in range(5):
                self.advance(1)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(1, len([c for c in warning.call_args_list if 'swap in progress' in c.args[0]]))
        self.advance(594)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(150)
        self.assertEqual(1, len(self.java.stops()))
        self.back()  # the read still fails: in front a failing read holds nothing
        self.assertEqual(1, len(self.java.starts()))

    def test_s9b_the_swap_read_keeps_its_own_streak_beside_a_payment(self):  # check of v1, E3
        """injected failure — the default read never fails, see swap_pending (review round 1, A-F2)"""
        token = self.swap(self.a)
        self.pending_raises = {'a'}
        self.hold.payment_done(token)
        self.flight = {'b'}  # read successfully every tick, next to the failing swap read
        with mock.patch.object(self.hold.logger, 'warning') as warning:
            self.pay(self.b)
            self.leave()
            for _ in range(5):
                self.advance(1)
        self.assertEqual(1, len([c for c in warning.call_args_list if 'swap in progress' in c.args[0]]))
        self.assertEqual(0, len([c for c in warning.call_args_list if 'payment in flight' in c.args[0]]))

    def test_s9c_a_read_that_recovers_ends_its_streak(self):  # my own mutation (rule 6): the reset was unmeasured
        """injected failure — the default read never fails, see swap_pending (review round 1, A-F2)"""
        token = self.swap(self.a)
        self.hold.payment_done(token)
        self.pending = {'a'}
        self.leave()
        with mock.patch.object(self.hold.logger, 'warning') as warning:
            self.pending_raises = {'a'}
            for _ in range(3):
                self.advance(1)
            self.pending_raises = set()
            self.advance(1)  # one good read
            self.pending_raises = {'a'}
            for _ in range(3):
                self.advance(1)
        self.assertEqual(2, len([c for c in warning.call_args_list if 'swap in progress' in c.args[0]]))

    def test_s15_the_end_of_the_app_clears_the_swap(self):
        self.swap(self.a)
        self.pending = {'a'}
        self.hold.end('the app closes')
        self.assertEqual([('stop', 'the app closes')], self.java.stops())
        self.back()
        self.assertEqual(1, len(self.java.starts()))


class TestTheKindsDoNotAdoptEachOther(_Swap):
    """S17-S19 (review round 1, A-F1; reviewer A's RA1-RA3): each kind of outgoing reason reads its own «in flight» —
    a payment reason whether a payment of its wallet is in flight, a swap reason whether a swap of its wallet is
    pending — and is never kept by the other kind's read («nothing else changes» for a payment)"""

    def test_s17_a_payment_reason_is_not_kept_by_a_pending_swap_of_its_wallet(self):
        """a swap of the payment's wallet is pending; the payment ended with nothing in flight ⇒ its reason drops"""
        self.pending = {'b'}
        token = self.pay(self.b)
        self.hold.payment_done(token)
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)

    def test_s18_a_swap_reason_is_not_kept_by_a_payment_in_flight_of_its_wallet(self):
        """a payment of the swap's wallet is in flight, with no reason of its own; the swap ended, not pending ⇒ its
        reason drops"""
        self.flight = {'a'}
        token = self.swap(self.a)
        self.hold.payment_done(token)
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)

    def test_s19_a_payment_beside_a_pending_swap_of_its_wallet_leaves_the_swap_text(self):
        """a swap (running) and a payment of the same wallet; the payment ended with nothing in flight ⇒ the tick posts
        the swap's text alone, once"""
        self.pending = {'b'}
        self.swap(self.b)
        token = self.pay(self.b)
        self.hold.payment_done(token)
        posted = len(self.java.updates())
        self.advance(1, away=False)
        self.assertEqual([('update', SWAP, 0)], self.java.updates()[posted:])


class TestAwayPeersWithASwap(_Decider):
    """S11: AwayPeers reads a REAL hold whose swap read is the DEFAULT predicate over the stand-in lnworker"""

    def test_s11_a_swap_pauses_nothing_and_its_end_pauses_both(self):
        java = FakeJava()
        java.away = 5000
        now = [1000.0]
        self.a.lnworker.pending_client_swaps = lambda: (0, 1)  # funded, the preimage not yet seen
        hold = PaymentHold(java, post=lambda f: f(), start_ticking=lambda: None, clock=lambda: now[0],
                           wall=lambda: W, busy=lambda w: False, get_wallets=lambda: list(self.wallets))
        self.hold = hold
        self.clock.away = 5000
        token = hold.note_swap(self.a)
        self.assertEqual(Phase.HOLDING, hold._phase)
        self.tick()
        self.assertEqual([], self.pauses())
        hold.payment_done(token)
        now[0] += 1
        hold.tick()
        self.tick()
        self.assertEqual([], self.pauses())  # still funded
        self.a.lnworker.pending_client_swaps = lambda: (0, 0)  # the preimage found
        for _ in range(2):
            now[0] += 1
            hold.tick()
        self.assertEqual(Phase.IDLE, hold._phase)
        self.tick()
        self.assertEqual(['a', 'b'], self.pauses())


class _Recorder:
    """the hold as the swap entry sees it"""

    def __init__(self, log, *, raises=False):
        self.log = log
        self.raises = raises

    def note_swap(self, wallet):
        if self.raises:
            raise RuntimeError('the hold failed')
        self.log.append(('note_swap', wallet))
        return 'token'

    def payment_done(self, token):
        self.log.append(('done', token))


class TestTheNormalSwapEntry(unittest.TestCase):
    """S12 (+ E6a-c): the real QESwapHelper.do_normal_swap on a stand-in"""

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

    def helper(self, *, outcome='txid', destroyed=False):
        log = self.log
        gone = [False]  # the helper is destroyed while the swap waits for the server's HTLCs

        async def request_normal_swap(**kwargs):
            log.append(('request', kwargs['lightning_amount_sat']))
            if outcome == 'raise':
                raise RuntimeError('server gone')
            return 'swap', 'invoice'

        async def wait_for_htlcs_and_broadcast(**kwargs):
            gone[0] = destroyed
            if outcome == 'cancel':
                raise asyncio.CancelledError()
            return 'txid' if outcome == 'txid' else None

        def cancel_normal_swap(swap):
            log.append(('cancel', swap))
            return True
        swap_manager = SimpleNamespace(request_normal_swap=request_normal_swap,
                                       create_funding_tx=lambda swap, tx, password: 'tx',
                                       wait_for_htlcs_and_broadcast=wait_for_htlcs_and_broadcast,
                                       cancel_normal_swap=cancel_normal_swap,
                                       is_funding_accepted=lambda swap: True)
        self.abstract_wallet = SimpleNamespace(lnworker=SimpleNamespace(swap_manager=swap_manager))

        class Helper:
            _logger = qeswaphelper.get_logger('t')
            swap_transport = object()
            _tx = 'dummy'

            def _create_tx(self, onchain_amount):
                return SimpleNamespace(get_fee=lambda: 0)

            def __setattr__(self, name, value):
                if gone[0] and name in ('state', 'userinfo', 'canCancel'):  # Qt properties of a deleted object
                    raise RuntimeError('wrapped C/C++ object has been deleted')
                object.__setattr__(self, name, value)
        helper = Helper()
        object.__setattr__(helper, '_wallet', SimpleNamespace(wallet=self.abstract_wallet, password=None))
        return helper

    def run_it(self, helper, *, lightning=50_000, onchain=60_000, raises=False):
        with mock.patch.object(PaymentHold, '_instance', _Recorder(self.log, raises=raises)):
            qeswaphelper.QESwapHelper.do_normal_swap(helper, lightning, onchain)
            for coro in self.coros:
                asyncio.run(coro)

    def test_s12_note_before_the_schedule_done_after_the_swap(self):
        helper = self.helper()
        self.run_it(helper)
        self.assertEqual([('note_swap', self.abstract_wallet), ('schedule',), ('request', 50_000), ('done', 'token')],
                         self.log)
        self.assertEqual(6, helper.state)  # Success (BR-836: not by way of an exception)

    def test_s12_done_after_a_failing_swap(self):
        self.run_it(self.helper(outcome='raise'))
        self.assertEqual([('note_swap', self.abstract_wallet), ('schedule',), ('request', 50_000), ('done', 'token')],
                         self.log)

    def test_s12_done_after_htlcs_that_never_came(self):
        self.run_it(self.helper(outcome='none'))
        self.assertEqual([('note_swap', self.abstract_wallet), ('schedule',), ('request', 50_000), ('done', 'token')],
                         self.log)

    def test_s12_done_after_a_cancel(self):
        self.run_it(self.helper(outcome='cancel'))
        self.assertEqual([('note_swap', self.abstract_wallet), ('schedule',), ('request', 50_000), ('cancel', 'swap'),
                          ('done', 'token')], self.log)

    def test_s12_done_when_a_destroyed_helper_raises_out_of_the_cancel(self):  # check of v1, E6c
        with self.assertRaises(RuntimeError):  # the Cancel branch's setter is the one not guarded
            self.run_it(self.helper(outcome='cancel', destroyed=True))
        self.assertEqual([('note_swap', self.abstract_wallet), ('schedule',), ('request', 50_000), ('cancel', 'swap'),
                          ('done', 'token')], self.log)

    def test_s12_a_failing_schedule_ends_the_reason_at_once(self):
        self.schedule_raises = True
        with self.assertRaises(RuntimeError):
            self.run_it(self.helper())
        self.assertEqual([('note_swap', self.abstract_wallet), ('done', 'token')], self.log)

    def test_s12_no_amount_notes_nothing(self):  # check of v1, E6a
        self.run_it(self.helper(), lightning=None)
        self.assertEqual([], self.log)

    def test_s12_a_failing_hold_still_schedules_the_swap(self):  # check of v1, E6b
        helper = self.helper()
        self.run_it(helper, raises=True)
        self.assertEqual([('schedule',), ('request', 50_000)], self.log)
        self.assertEqual(6, helper.state)  # Success (BR-836: not by way of an exception)

    def test_s12_no_transport_notes_nothing(self):  # BR-873: before Started, and before the token
        helper = self.helper()
        helper.swap_transport = None
        with self.assertRaises(AssertionError):
            self.run_it(helper)
        self.assertEqual([], self.log)


class TestLinters(unittest.TestCase):
    """linter: qepaymenthold.py read as text"""

    def test_l_s2_the_new_text(self):
        """linter — one msgid"""
        hold = _read('electrum', 'gui', 'qml', 'qepaymenthold.py')
        self.assertEqual(1, hold.count("_('Lightning swap in progress')"))


if __name__ == '__main__':
    unittest.main()
