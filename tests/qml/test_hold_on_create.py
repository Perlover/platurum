"""Platurum (BR-157 + BR-159, track hold-on-create, plan v2 + edits E1-E3 of its check): the payment hold keeps the
wallet reachable for ten minutes from the creation of every Lightning request, wherever the user goes, with one
notification, a countdown and a Close; the battery setting «Restricted» never holds (electrum/gui/qml/qepaymenthold.py,
the Java side org.electrum.hold.PaymentHoldService).

Kinds of cells:
- behaviour, PaymentHold's reasons and phases with the recording Java stand-in of test_payment_hold (FakeJava), a clock
  and a wall clock the cell sets, stand-in wallets whose requests and statuses the cell sets, and `busy` keyed by the
  wallet; tick() is called by the cell (in the app it runs every second on the asyncio thread). Every expected value is
  written here by hand from plan v2 (the ten-minute window, the 150 s wait for a payment in flight, the 2 s move of the
  notification's end), the end in ms counted from the cell's own wall, never read from the module;
- behaviour on the REAL entry points with stand-in objects: QEWallet.createRequest, QERequestDetails.lnurlRequest-
  Withdrawal, QEAppController.on_wallet_loaded, and AwayPeers reading a real hold;
- behaviour of the jnius adapter AndroidHoldService against a recording stand-in of the Java class, and of the hold
  built with its default clock (review round 1);
- linters (they read PaymentHoldService.java or qepaymenthold.py as text), labelled `linter`.

What only a device shows: the notification at once, the countdown, the Close button, the swipe of the notification, the
process not frozen, the Restricted switch in a living process (the track's report, the runs of plan v2 §11).
"""
import os
import re
import sys
import time
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from electrum.invoices import PR_EXPIRED, PR_PAID, PR_UNPAID

from electrum.gui.qml import qepaymenthold
from electrum.gui.qml.qepaymenthold import AndroidHoldService, PaymentHold, Phase, boot_clock
from electrum.gui.qml.qeawaypeers import AwayPeers

from .test_payment_hold import FakeJava
from .test_away_peers import _Decider

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
W = 1_800_000_000.0  # the cells' wall clock at the start, seconds since the epoch


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class Req:
    def __init__(self, key, created, *, lightning=True, status=PR_UNPAID, expiry=0):
        self.key = key
        self.created = created
        self.lightning = lightning
        self.status = status
        self.expiry = expiry

    def is_lightning(self):
        return self.lightning

    def get_id(self):
        return self.key

    def get_time(self):
        return self.created

    def get_expiration_date(self):
        return self.expiry


class Wallet:
    """a wallet as the hold reads it: its requests and their statuses"""

    def __init__(self, name):
        self.name = name
        self.requests = {}

    def get_request(self, key):
        return self.requests.get(key)

    def get_invoice_status(self, req):
        return req.status

    def get_unpaid_requests(self):
        return [r for r in self.requests.values() if r.status != PR_PAID]


class _Fresh(unittest.TestCase):

    def setUp(self):
        self.java = FakeJava()
        self.now = 1000.0
        self.wall = W
        self.busy = set()
        self.ticking = 0
        self.a = Wallet('a')
        self.b = Wallet('b')
        self.loaded = [self.a, self.b]
        self.hold = PaymentHold(self.java, post=lambda f: f(), start_ticking=self._start_ticking,
                                clock=lambda: self.now, wall=lambda: self.wall,
                                busy=lambda w: getattr(w, 'name', None) in self.busy,
                                get_wallets=lambda: list(self.loaded))

    def _start_ticking(self):
        self.ticking += 1

    def create(self, wallet, key, *, expiry=0, lightning=True, ago=0):
        created = int(self.wall - ago)
        wallet.requests[key] = Req(key, created, lightning=lightning, expiry=expiry)
        self.hold.note_created(wallet, key, created, expiry)

    def advance(self, seconds, *, away=True):
        self.now += seconds
        self.wall += seconds
        if away and self.java.away > 0:
            self.java.away += int(seconds * 1000)
        self.hold.tick()

    def leave(self):
        self.java.away = 1

    def start_of(self, n, end_ms):
        word = 'payment' if n == 1 else 'payments'
        return ('start', 'Platurum', f'Waiting for {n} {word}', 'Payment requests', end_ms, 'Close')


class TestTheWindowOfARequest(_Fresh):
    """N1, N2, N3, N5, N11, N12, N14: the window of ten minutes from the creation"""

    def test_n1_a_request_starts_the_hold_at_once_with_one_payment_and_the_end(self):
        self.create(self.a, 'r1')
        self.assertEqual([self.start_of(1, 1_800_000_600_000)], self.java.starts())
        self.assertIs(int, type(self.java.starts()[0][4]))
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(1, self.ticking)

    def test_n2_held_to_the_end_of_the_window_in_front(self):
        self.create(self.a, 'r1')
        self.advance(599, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.assertEqual([('update', 'Waiting for 1 payment', 0)], self.java.updates())  # no countdown, no Close
        self.assertEqual([], self.java.stops())
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.assertEqual(Phase.IDLE, self.hold._phase)

    def test_n2_held_to_the_end_of_the_window_away(self):
        self.create(self.a, 'r1')
        self.advance(30, away=False)
        self.leave()
        self.advance(569)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())

    def test_n3_two_requests_five_minutes_apart_one_notification_to_the_second_plus_ten(self):
        self.create(self.a, 'r1')
        self.advance(300, away=False)
        self.create(self.a, 'r2')
        self.assertEqual(1, len(self.java.starts()))
        self.assertEqual([('update', 'Waiting for 2 payments', 1_800_000_900_000)], self.java.updates())
        self.assertIs(int, type(self.java.updates()[0][2]))
        self.advance(300, away=False)  # the first window ends
        self.assertEqual(('update', 'Waiting for 1 payment', 1_800_000_900_000), self.java.updates()[-1])
        self.advance(299, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)

    def test_n5_a_deleted_request_drops_out(self):
        self.create(self.a, 'r1')
        del self.a.requests['r1']
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())

    def test_n5_an_expiry_before_the_window_ends_it(self):
        self.create(self.a, 'r1', expiry=int(W) + 240)
        self.assertEqual([self.start_of(1, 1_800_000_240_000)], self.java.starts())
        self.advance(239, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)

    def test_n5_an_expired_status_drops_out(self):
        self.create(self.a, 'r1')
        self.a.requests['r1'].status = PR_EXPIRED
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)

    def test_n5_an_on_chain_request_holds_nothing(self):
        self.create(self.a, 'r1', lightning=False)
        self.assertEqual([], self.java.starts())
        self.assertEqual(Phase.IDLE, self.hold._phase)

    def test_n11_a_wall_clock_jump_after_noting_moves_nothing(self):
        self.create(self.a, 'r1')
        self.wall -= 3600
        self.advance(599, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)

    def test_n11_the_boot_clock_counts_while_no_service_holds(self):
        self.create(self.a, 'r1')
        self.java.restricted = True
        self.advance(1)
        self.assertEqual([('stop', 'the battery is restricted')], self.java.stops())
        self.now += 1200  # asleep for 20 minutes; the boot clock goes on
        self.wall += 1200
        self.java.restricted = False
        self.hold.on_app_active()
        self.assertEqual(1, len(self.java.starts()))

    def test_n11_noting_a_known_request_again_keeps_its_deadline(self):
        self.create(self.a, 'r1')
        self.advance(300, away=False)
        self.hold.note_wallet(self.a, [('r1', int(self.wall), 0)], True)  # as if created now
        self.advance(300, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)

    def test_m1_a_request_made_ahead_of_the_wall_clock_holds_ten_minutes_at_most(self):
        # the own mutation of the implementer (M1): the clock moved back after the request was made; its window
        # still ends ten minutes after it was noted, not when the wall reaches its creation + ten minutes
        self.a.requests['r1'] = Req('r1', int(W) + 300)
        self.hold.note_wallet(self.a, [('r1', int(W) + 300, 0)], True)
        self.assertEqual([self.start_of(1, 1_800_000_600_000)], self.java.starts())
        self.advance(599, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)

    def test_the_boot_clock_is_a_clock(self):
        self.assertIsInstance(boot_clock(), float)
        self.assertLessEqual(boot_clock(), boot_clock())

    def test_n12_nothing_changing_writes_nothing(self):
        self.create(self.a, 'r1')
        for _ in range(30):
            self.advance(1, away=False)
        self.assertEqual([], self.java.updates())

    def test_n12_a_page_in_front_writes_nothing(self):
        self.hold.hold(self.a, 'k1', 0)
        for _ in range(30):
            self.advance(1, away=False)
        self.assertEqual([], self.java.updates())
        self.assertEqual(Phase.HOLDING, self.hold._phase)

    def test_n14_a_wallet_closed_drops_its_requests(self):
        self.create(self.a, 'r1')
        self.loaded = [self.b]
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())

    def test_a_new_request_during_the_ending_wait_holds_again(self):
        self.create(self.a, 'r1')
        self.busy = {'a'}
        self.advance(600, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.create(self.a, 'r2')
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(1, len(self.java.starts()))
        self.assertEqual(('update', 'Waiting for 1 payment', 1_800_001_200_000), self.java.updates()[-1])

    def test_the_end_of_the_app_clears_the_requests(self):
        self.create(self.a, 'r1')
        self.hold.end('the app closes')
        self.assertEqual([('stop', 'the app closes')], self.java.stops())
        self.hold.on_app_active()
        self.assertEqual(1, len(self.java.starts()))


class TestPaid(_Fresh):
    """N4: paid requests drop out; the last paid settles"""

    def test_n4_one_of_two_paid_then_the_last(self):
        self.create(self.a, 'r1')
        self.create(self.a, 'r2')
        self.assertEqual([('update', 'Waiting for 2 payments', 1_800_000_600_000)], self.java.updates())
        self.a.requests['r1'].status = PR_PAID
        self.hold.on_request_status(self.a, 'r1', PR_PAID)
        self.assertEqual(('update', 'Waiting for 1 payment', 1_800_000_600_000), self.java.updates()[-1])
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.busy = {'a'}
        self.a.requests['r2'].status = PR_PAID
        self.hold.on_request_status(self.a, 'r2', PR_PAID)
        self.assertEqual(Phase.SETTLING, self.hold._phase)
        updates = len(self.java.updates())
        self.advance(1, away=False)
        self.assertEqual(updates, len(self.java.updates()))  # nothing posted while settling
        self.busy = set()
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the payment has settled')], self.java.stops())

    def test_n4_paid_with_the_event_missing_is_read_at_the_tick(self):
        self.create(self.a, 'r1')
        self.busy = {'a'}
        self.a.requests['r1'].status = PR_PAID
        self.advance(1, away=False)
        self.assertEqual(Phase.SETTLING, self.hold._phase)
        self.busy = set()
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the payment has settled')], self.java.stops())

    def test_a_new_request_while_settling_holds(self):
        self.create(self.a, 'r1')
        self.busy = {'a'}
        self.hold.on_request_status(self.a, 'r1', PR_PAID)
        self.assertEqual(Phase.SETTLING, self.hold._phase)
        self.create(self.a, 'r2')
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.busy = set()
        self.advance(31, away=False)
        self.assertEqual([], self.java.stops())


class TestClose(_Fresh):
    """N6a-N6e and check v2 E1, E3: the user's Close ends the hold through the wait for a payment in flight"""

    def test_n6a_close_not_busy_stops_at_the_next_tick(self):
        self.create(self.a, 'r1')
        self.java.closed = True
        self.advance(1)
        self.assertEqual([('stop', 'closed by the user')], self.java.stops())
        self.hold.on_app_active()
        self.assertEqual(1, len(self.java.starts()))

    def test_n6b_close_waits_for_a_busy_wallet_at_most_150_s(self):
        self.create(self.a, 'r1')
        self.busy = {'a'}
        self.java.closed = True
        self.advance(1)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(149)
        self.assertEqual([], self.java.stops())
        self.advance(1)
        self.assertEqual([('stop', 'closed by the user')], self.java.stops())

    def test_n6b_close_stops_once_the_wallet_is_free(self):
        self.create(self.a, 'r1')
        self.busy = {'a'}
        self.java.closed = True
        self.advance(1)
        self.advance(40)
        self.assertEqual([], self.java.stops())
        self.busy = set()
        self.advance(1)
        self.assertEqual([('stop', 'closed by the user')], self.java.stops())

    def test_n6c_a_return_before_the_tick_starts_nothing(self):
        self.create(self.a, 'r1')
        self.java.running = False  # as if the service had gone too
        self.java.closed = True
        self.hold.on_app_active()
        self.assertEqual(1, len(self.java.starts()))

    def test_n6d_the_wallet_noted_again_starts_nothing(self):
        self.create(self.a, 'r1')
        self.java.closed = True
        self.hold.note_wallet(self.a, [('r1', int(W), 0)], True)
        self.assertEqual(1, len(self.java.starts()))

    def test_n6e_a_new_request_after_a_close_starts_the_service_again(self):  # check v2, E1
        self.create(self.a, 'r1')
        self.busy = {'a'}
        self.java.closed = True
        self.advance(1)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.create(self.a, 'r2')
        self.assertEqual(self.start_of(1, 1_800_000_601_000), self.java.starts()[-1])
        self.assertEqual(2, len(self.java.starts()))
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.busy = set()
        self.advance(1)  # the Close was read once: nothing dismisses the new request
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual([], self.java.stops())

    def test_e3_the_page_of_a_closed_request_holds_nothing(self):  # check v2, E3
        self.hold.hold(self.a, 'k1', 0)
        self.java.closed = True
        self.advance(1, away=False)
        self.assertEqual([('stop', 'closed by the user')], self.java.stops())
        self.hold.release('k1')
        with self.assertLogs(level='INFO') as logs:
            self.hold.hold(self.a, 'k1', 0)
        self.assertEqual(1, len(self.java.starts()))
        self.assertEqual(1, len([x for x in logs.output if 'closed by the user: no hold' in x]))


class TestRestricted(_Fresh):
    """N7: the battery setting «Restricted» never holds"""

    def test_n7_restricted_at_the_creation_and_at_a_wallet_load(self):
        self.java.restricted = True
        self.create(self.a, 'r1')
        self.hold.note_wallet(self.a, [('r1', int(W), 0)], True)
        self.assertEqual([], self.java.starts())
        self.assertEqual(Phase.IDLE, self.hold._phase)

    def test_n7_restricted_while_holding_stops_at_the_next_tick(self):
        self.create(self.a, 'r1')
        self.leave()
        self.advance(10)
        self.java.restricted = True
        self.advance(1)
        self.assertEqual([('stop', 'the battery is restricted')], self.java.stops())
        self.assertFalse(self.hold.is_active())

    def test_n7_restricted_while_ending(self):
        self.create(self.a, 'r1')
        self.busy = {'a'}
        self.advance(600)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.java.restricted = True
        self.advance(1)
        self.assertEqual([('stop', 'the battery is restricted')], self.java.stops())

    def test_n7_restricted_while_settling(self):
        self.create(self.a, 'r1')
        self.busy = {'a'}
        self.hold.on_request_status(self.a, 'r1', PR_PAID)
        self.assertEqual(Phase.SETTLING, self.hold._phase)
        self.java.restricted = True
        self.advance(1)
        self.assertEqual([('stop', 'the battery is restricted')], self.java.stops())

    def test_n7_unrestricted_and_back_resumes_the_rest_of_the_window(self):
        self.create(self.a, 'r1')
        self.java.restricted = True
        self.advance(100)
        self.java.restricted = False
        self.hold.on_app_active()
        self.assertEqual([self.start_of(1, 1_800_000_600_000)] * 2, self.java.starts())

    def test_n7_a_failing_read_is_not_restricted_and_logs_once(self):
        def fail():
            raise RuntimeError('jnius')
        self.java.is_background_restricted = fail
        with self.assertLogs(level='WARNING') as logs:
            self.create(self.a, 'r1')
            self.advance(1, away=False)
            self.advance(1, away=False)
        self.assertEqual(1, len(self.java.starts()))
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(1, len([x for x in logs.output if 'could not read the battery setting' in x]))


class TestAWalletLoaded(_Fresh):
    """N8: a wallet loaded with fresh requests (a new process) resumes the rest of their windows"""

    def test_n8_the_rest_of_the_window(self):
        self.a.requests['r1'] = Req('r1', int(W) - 180)
        self.hold.note_wallet(self.a, [('r1', int(W) - 180, 0)], True)
        self.assertEqual([self.start_of(1, 1_800_000_420_000)], self.java.starts())
        self.advance(419, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)

    def test_n8_an_old_request_holds_nothing(self):
        self.a.requests['r1'] = Req('r1', int(W) - 601)
        self.hold.note_wallet(self.a, [('r1', int(W) - 601, 0)], True)
        self.assertEqual([], self.java.starts())

    def test_n8_in_the_background_no_start_and_a_return_starts(self):
        self.a.requests['r1'] = Req('r1', int(W) - 60)
        self.hold.note_wallet(self.a, [('r1', int(W) - 60, 0)], False)
        self.assertEqual([], self.java.starts())
        self.hold.on_app_active()
        self.assertEqual([self.start_of(1, 1_800_000_540_000)], self.java.starts())


class TestThePageAndTheRequests(_Fresh):
    """N9, N16: the page reason of BR-134 beside the requests' windows"""

    def test_n9_back_from_the_page_of_a_fresh_request_keeps_the_hold(self):
        self.create(self.a, 'r1')
        self.hold.hold(self.a, 'r1', 0)
        self.assertEqual(1, len(self.java.starts()))
        self.assertEqual([], self.java.updates())  # the same request: one payment, the end moved by nothing
        self.hold.release('r1')
        self.assertEqual([], self.java.stops())
        self.assertEqual(Phase.HOLDING, self.hold._phase)

    def test_n9_an_old_request_page_left_holds_600_s_from_the_leave(self):
        self.create(self.a, 'r2')
        self.hold.hold(self.a, 'old', 0)
        self.advance(100, away=False)
        self.leave()
        self.advance(499)  # the page's end is now counted from the leave
        self.assertEqual(('update', 'Waiting for 2 payments', 1_800_000_699_999), self.java.updates()[-1])
        self.advance(1)  # the window of r2 ends: one payment left, the page's
        self.assertEqual(('update', 'Waiting for 1 payment', 1_800_000_699_999), self.java.updates()[-1])
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(99)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1)
        self.assertEqual(Phase.ENDING, self.hold._phase)

    def test_n16_the_page_end_moves_once_at_the_leave(self):
        self.hold.hold(self.a, 'k1', 0)
        self.assertEqual([self.start_of(1, 1_800_000_600_000)], self.java.starts())
        self.advance(120, away=False)
        self.assertEqual([], self.java.updates())
        self.leave()
        self.advance(1)
        self.advance(1)
        self.assertEqual([('update', 'Waiting for 1 payment', 1_800_000_719_999)], self.java.updates())
        self.assertIs(int, type(self.java.updates()[0][2]))

    def test_the_countdown_of_a_page_in_front_never_runs_out(self):
        # review round 1 (A-F2, B-5; the coordinator's rule): while the page is shown in front, its end is set again to
        # ten minutes ahead when it comes within a minute of the wall clock, so Android's countdown never goes below
        # zero; one post each time, none per tick (N12)
        def posted_end():
            last = [c for c in self.java.calls if c[0] in ('start', 'update')][-1]
            return last[4] if last[0] == 'start' else last[2]
        self.hold.hold(self.a, 'k1', 0)
        for _ in range(700):
            self.advance(1, away=False)
            self.assertEqual(Phase.HOLDING, self.hold._phase)
            self.assertGreater(posted_end(), self.wall * 1000)
        self.assertEqual([('update', 'Waiting for 1 payment', 1_800_001_141_000)], self.java.updates())
        self.assertIs(int, type(self.java.updates()[0][2]))


class TestTheWalletsOfTheWait(_Fresh):
    """N17 (the checker's break of plan v1): the wait for a payment in flight reads every wallet that had a reason"""

    def test_n17_two_wallets_the_busy_one_is_waited_for(self):
        self.create(self.a, 'r1')
        self.create(self.b, 'r2')
        self.busy = {'a'}
        self.advance(600, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(100, away=False)
        self.assertEqual([], self.java.stops())
        self.busy = set()
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())

    def test_n17_at_most_150_s(self):
        self.create(self.a, 'r1')
        self.create(self.b, 'r2')
        self.busy = {'b'}
        self.advance(600, away=False)
        self.advance(149, away=False)
        self.assertEqual([], self.java.stops())
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends after waiting for a payment in flight')], self.java.stops())

    def test_n17_none_busy_stops_at_the_next_tick(self):
        self.create(self.a, 'r1')
        self.create(self.b, 'r2')
        self.advance(600, away=False)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())


class TestAHoldResumedAfterAStop(_Fresh):
    """review round 1, A-F1: a hold started again after a stop or the service's end that kept the reasons (a later start
    in front resumes the rest, plan v2 §2 tick (2) and (3)) waits at its end for every wallet of a reason, as the first
    hold did (plan v2 §2 (4): the wallets of every reason noted or held since the last stop)"""

    def test_a_hold_resumed_after_restricted_waits_for_a_busy_wallet_at_its_end(self):
        self.create(self.a, 'r1')
        self.java.restricted = True
        self.advance(1)
        self.assertEqual([('stop', 'the battery is restricted')], self.java.stops())
        self.java.restricted = False
        self.hold.on_app_active()  # back in front, «Optimized» again: the rest of the window
        self.assertEqual(2, len(self.java.starts()))
        self.leave()
        self.busy = {'a'}  # a payment in flight as the window ends
        self.advance(599)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1)
        self.assertEqual([('stop', 'the battery is restricted')], self.java.stops())
        self.busy = set()
        self.advance(1)
        self.assertEqual([('stop', 'the battery is restricted'), ('stop', 'the hold ends')], self.java.stops())

    def test_a_hold_resumed_after_the_service_went_waits_for_a_wallet_whose_request_ended_before(self):
        # the end of the service is no stop of the hold: the wallet of a request whose window ended before it stays
        # among the wallets the resumed hold waits for
        self.create(self.a, 'r1')
        self.advance(300, away=False)
        self.create(self.b, 'r2')
        self.leave()
        self.busy = {'a'}  # a payment to r1 in flight as its window ends
        self.advance(300)
        self.assertEqual(('update', 'Waiting for 1 payment', 1_800_000_900_000), self.java.updates()[-1])
        self.java.running = False  # the system ended the service
        self.advance(1)
        self.assertEqual(Phase.IDLE, self.hold._phase)
        self.java.away = 0  # the user came back
        self.hold.on_app_active()
        self.assertEqual(self.start_of(1, 1_800_000_900_000), self.java.starts()[-1])
        self.assertEqual(2, len(self.java.starts()))
        self.leave()
        self.advance(299)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1)
        self.assertEqual([], self.java.stops())
        self.busy = set()
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())


class TestTheCloseReadFirst(_Fresh):
    """review round 1 (B-1, review B's cells of its mutation MB1; A-F3): every entry reads the user's Close before
    anything else (plan v2 §2: before any start), so a Close not yet read by a tick neither dismisses a reason noted
    after it nor lets a post bring the countdown and the Close action back over it"""

    def test_a_request_created_after_a_close_survives_the_next_tick(self):
        self.create(self.a, 'r1')
        self.java.closed = True  # the user's Close in the shade; no tick has read it yet
        self.now += 1
        self.wall += 1
        self.create(self.a, 'r2')  # a new request, one second later, still before the tick
        self.assertEqual(self.start_of(1, 1_800_000_601_000), self.java.starts()[-1])  # check v2 E1: a Java start
        self.assertEqual(2, len(self.java.starts()))
        self.advance(1)  # the tick: the Close was read once, by the entry; nothing dismisses r2
        self.assertEqual([], self.java.stops())
        self.assertEqual(Phase.HOLDING, self.hold._phase)

    def test_the_wallet_noted_again_after_a_close_starts_nothing_with_the_service_gone(self):
        self.create(self.a, 'r1')
        self.java.running = False  # the service went too (as N6c); no tick between
        self.java.closed = True
        self.hold.note_wallet(self.a, [('r1', int(W), 0)], True)  # the same request, known
        self.assertEqual(1, len(self.java.starts()))

    def test_a_page_shown_after_a_close_survives_the_next_tick(self):
        self.create(self.a, 'r1')
        self.java.closed = True
        self.now += 1
        self.wall += 1
        self.hold.hold(self.a, 'k2', 0)  # another request's page, shown after the Close, before the tick
        self.assertEqual(self.start_of(1, 1_800_000_601_000), self.java.starts()[-1])
        self.assertEqual(2, len(self.java.starts()))
        self.advance(1, away=False)
        self.assertEqual([], self.java.stops())
        self.assertEqual(Phase.HOLDING, self.hold._phase)

    def test_a_payment_after_a_close_not_yet_read_brings_no_countdown_back(self):
        self.create(self.a, 'r1')
        self.create(self.a, 'r2')
        self.java.closed = True  # Java posted the notification again without the countdown and the Close
        posted = len(self.java.updates())
        self.a.requests['r1'].status = PR_PAID
        self.hold.on_request_status(self.a, 'r1', PR_PAID)
        self.assertEqual([], self.java.updates()[posted:])
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1)
        self.assertEqual([('stop', 'closed by the user')], self.java.stops())

    def test_back_from_the_page_after_a_close_not_yet_read_brings_no_countdown_back(self):
        self.create(self.a, 'r1')
        self.hold.hold(self.a, 'k1', 0)
        self.assertEqual([('update', 'Waiting for 2 payments', 1_800_000_600_000)], self.java.updates())
        self.java.closed = True
        self.hold.release('k1')
        self.assertEqual([('update', 'Waiting for 2 payments', 1_800_000_600_000)], self.java.updates())
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1, away=False)
        self.assertEqual([('stop', 'closed by the user')], self.java.stops())


class TestTheDefaultClock(unittest.TestCase):
    """review round 1 (B-2, A-F4; review B's cell of its mutation MB2): the hold's deadlines are on the boot clock BY
    DEFAULT (plan v2 P4) — a suspend while no service holds counts against a request's window. The cell builds the hold
    with the default clock and gives the hold's module a time whose boot clock advances while every other clock stands
    still (the monotonic clock of a suspended device)"""

    def test_a_suspend_with_no_service_counts_against_the_window(self):
        clocks = {'boot': 5000.0, 'other': 5000.0}
        wall = [W]
        fake_time = SimpleNamespace(
            CLOCK_BOOTTIME=time.CLOCK_BOOTTIME, CLOCK_MONOTONIC=time.CLOCK_MONOTONIC,
            clock_gettime=lambda which: clocks['boot'] if which == time.CLOCK_BOOTTIME else clocks['other'],
            monotonic=lambda: clocks['other'], time=lambda: wall[0])
        java = FakeJava()
        wallet = Wallet('a')
        with mock.patch.object(qepaymenthold, 'time', fake_time):
            hold = PaymentHold(java, post=lambda f: f(), start_ticking=lambda: None, wall=lambda: wall[0],
                               busy=lambda w: False, get_wallets=lambda: [wallet])
            wallet.requests['r1'] = Req('r1', int(W))
            hold.note_created(wallet, 'r1', int(W), 0)
            self.assertEqual(1, len(java.starts()))
            java.restricted = True
            hold.tick()  # «Restricted»: the hold stops, the request stays a reason
            self.assertEqual([('stop', 'the battery is restricted')], java.stops())
            clocks['boot'] += 1200  # a suspend: the boot clock counts it, the monotonic one does not
            wall[0] += 1200
            java.restricted = False
            hold.on_app_active()  # back in front, unrestricted: the window is long over
        self.assertEqual(1, len(java.starts()))
        self.assertEqual(Phase.IDLE, hold._phase)


# org.electrum.hold.PaymentHoldService: its public static methods that AndroidHoldService calls, with their parameter
# types as the Java class declares them (review round 1, B-3)
JAVA_STATICS = {
    'setAppRunning': ('boolean',),
    'setClosing': ('boolean',),
    'start': ('Context', 'String', 'String', 'String', 'long', 'String'),
    'update': ('String', 'long'),
    'stop': ('String',),
    'isRunning': (),
    'awayMillis': (),
    'isBackgroundRestricted': ('Context',),
    'takeClosed': (),
}


class RecordingJavaClass:
    """the Java class as jnius shows it to Python: any static method called is recorded with its arguments (a name the
    class does not have is recorded too, under that name); it returns the value the cell gave for that name"""

    def __init__(self, returns):
        self.calls = []
        self._returns = returns

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)

        def static(*args):
            self.calls.append((name,) + args)
            return self._returns.get(name)
        return static


class TestTheJavaBridge(unittest.TestCase):
    """review round 1, B-3: the jnius adapter AndroidHoldService drives the Java class with its names and arities
    (JAVA_STATICS, checked against the Java source by the linter test_the_java_statics_have_the_signatures_python_calls)
    and converts what comes back"""

    def test_the_adapter_calls_the_java_statics_with_their_names_and_arities(self):
        context = object()
        java = RecordingJavaClass({'start': 'started 7', 'stop': 'stopping 7', 'isRunning': True, 'awayMillis': 1234,
                                   'isBackgroundRestricted': True, 'takeClosed': True})
        classes = {'org.electrum.hold.PaymentHoldService': java,
                   'org.kivy.android.PythonActivity': SimpleNamespace(mActivity=context)}
        jnius = types.ModuleType('jnius')
        jnius.autoclass = lambda name: classes[name]
        with mock.patch.dict(sys.modules, {'jnius': jnius}):
            service = AndroidHoldService.for_android_app()
        results = [service.set_app_running(True),
                   service.start('Platurum', 'Waiting for 1 payment', 'Payment requests', 1.8e12, 'Close'),
                   service.update('Waiting for 2 payments', 0.0),
                   service.stop('the hold ends'),
                   service.is_running(),
                   service.away_ms(),
                   service.is_background_restricted(),
                   service.take_closed(),
                   service.set_closing(True)]
        self.assertEqual([None, 'started 7', None, 'stopping 7', True, 1234, True, True, None], results)
        self.assertEqual([('setAppRunning', True),
                          ('start', context, 'Platurum', 'Waiting for 1 payment', 'Payment requests', 1_800_000_000_000,
                           'Close'),
                          ('update', 'Waiting for 2 payments', 0),
                          ('stop', 'the hold ends'),
                          ('isRunning',),
                          ('awayMillis',),
                          ('isBackgroundRestricted', context),
                          ('takeClosed',),
                          ('setClosing', True)], java.calls)
        self.assertEqual([(c[0], len(JAVA_STATICS[c[0]])) for c in java.calls],
                         [(c[0], len(c) - 1) for c in java.calls])
        self.assertEqual([int, int], [type(java.calls[1][5]), type(java.calls[2][2])])  # a Java long


class TestTheEntryPoints(unittest.TestCase):
    """N10, N10b, N8b, N15: the real methods that note a request, on stand-in objects"""

    def recording_hold(self, record):
        return SimpleNamespace(
            HOLD_AFTER_CREATING_S=600,
            note_created=lambda w, k, c, e: record.append(('note', w, k, c, e)),
            note_wallet=lambda w, reqs, front: record.append(('wallet', w, reqs, front)))

    def qewallet(self, record, wallet):
        return SimpleNamespace(
            deleteExpiredRequests=lambda: None, wallet=wallet, _logger=mock.Mock(),
            addressCoinModel=SimpleNamespace(setDirty=lambda: None),
            requestModel=SimpleNamespace(add_invoice=lambda req: None),
            requestCreateSuccess=SimpleNamespace(emit=lambda key: record.append(('success', key))),
            requestCreateError=SimpleNamespace(emit=lambda e: record.append(('error', e))))

    def make_wallet(self, lightning):
        wallet = Wallet('a')

        def create_request(amount, message, expiration, addr):
            wallet.requests['r1'] = Req('r1', 1_800_000_000, lightning=lightning, expiry=1_800_003_600)
            return 'r1'
        wallet.create_request = create_request
        wallet.get_unused_address = lambda: 'bcrt1q-address'
        return wallet

    def create(self, record, lightning):
        from electrum.gui.qml.qewallet import QEWallet
        wallet = self.make_wallet(lightning)
        QEWallet.createRequest(self.qewallet(record, wallet), SimpleNamespace(satsInt=10_000), 'm', 3600, lightning)
        return wallet

    def test_n10_the_request_is_noted_before_the_page_opens(self):
        record = []
        with mock.patch.object(PaymentHold, '_instance', self.recording_hold(record)):
            wallet = self.create(record, True)
        self.assertEqual([('note', wallet, 'r1', 1_800_000_000, 1_800_003_600), ('success', 'r1')], record)

    def test_n10_an_on_chain_request_is_not_noted(self):
        record = []
        with mock.patch.object(PaymentHold, '_instance', self.recording_hold(record)):
            self.create(record, False)
        self.assertEqual([('success', 'r1')], record)

    def test_n10b_a_failing_hold_never_stops_the_request(self):
        record = []

        def post(f):
            raise RuntimeError('Event loop is closed')
        from electrum.gui.qml.qewallet import QEWallet
        hold = PaymentHold(FakeJava(), post=post, start_ticking=lambda: None)
        stand_in = self.qewallet(record, self.make_wallet(True))
        with mock.patch.object(PaymentHold, '_instance', hold):
            QEWallet.createRequest(stand_in, SimpleNamespace(satsInt=10_000), 'm', 3600, True)
        self.assertEqual([('success', 'r1')], record)
        self.assertEqual([mock.call('payment hold: RuntimeError: Event loop is closed')],
                         stand_in._logger.warning.call_args_list)

    def test_n8b_the_loaded_wallet_is_noted_with_its_fresh_lightning_requests(self):
        import time
        from electrum.gui.qml import qeapp
        from electrum.gui.qml.qeapp import QEAppController
        record = []
        now = int(time.time())
        wallet = Wallet('a')
        wallet.requests = {'fresh': Req('fresh', now - 100, expiry=now + 3500),
                           'old': Req('old', now - 700),
                           'onchain': Req('onchain', now - 100, lightning=False),
                           'paid': Req('paid', now - 100, status=PR_PAID)}
        app = SimpleNamespace(_payment_hold=self.recording_hold(record), logger=mock.Mock())
        app._note_wallet_for_payment_hold = lambda w: QEAppController._note_wallet_for_payment_hold(app, w)
        daemon = SimpleNamespace(currentWallet=SimpleNamespace(wallet=wallet))

        class Gui:  # the application in front
            @staticmethod
            def instance():
                return gui

            @staticmethod
            def applicationState():
                return qeapp.Qt.ApplicationState.ApplicationActive
        gui = Gui()
        with mock.patch.object(qeapp.QEDaemon, 'instance', daemon), \
                mock.patch.object(qeapp.Exception_Hook, 'maybe_setup'), mock.patch.object(qeapp, 'QGuiApplication', Gui):
            QEAppController.on_wallet_loaded(app)
        self.assertEqual([('wallet', wallet, [('fresh', now - 100, now + 3500)], True)], record)

    def test_n8b_a_wallet_loaded_in_the_background_starts_nothing_and_a_return_starts(self):
        # review round 1, B-4: the real call site computes «in front» from Qt's application state; a load while the app
        # is not active notes the request and asks Android for no start (Android 12+ refuses a start from the
        # background); the return in front starts the rest of its window
        from electrum.gui.qml import qeapp
        from electrum.gui.qml.qeapp import QEAppController
        now = int(time.time())
        wallet = Wallet('a')
        wallet.requests = {'fresh': Req('fresh', now - 100, expiry=now + 3500)}
        java = FakeJava()
        hold = PaymentHold(java, post=lambda f: f(), start_ticking=lambda: None, clock=lambda: 1000.0,
                           wall=lambda: float(now), busy=lambda w: False, get_wallets=lambda: [wallet])
        app = SimpleNamespace(_payment_hold=hold, logger=mock.Mock())
        app._note_wallet_for_payment_hold = lambda w: QEAppController._note_wallet_for_payment_hold(app, w)
        daemon = SimpleNamespace(currentWallet=SimpleNamespace(wallet=wallet))

        class Gui:  # the application in the background
            @staticmethod
            def instance():
                return gui

            @staticmethod
            def applicationState():
                return qeapp.Qt.ApplicationState.ApplicationSuspended
        gui = Gui()
        with mock.patch.object(qeapp.QEDaemon, 'instance', daemon), \
                mock.patch.object(qeapp.Exception_Hook, 'maybe_setup'), \
                mock.patch.object(qeapp, 'QGuiApplication', Gui):
            QEAppController.on_wallet_loaded(app)
        self.assertEqual([], java.starts())
        self.assertEqual([], app.logger.warning.call_args_list)
        hold.on_app_active()
        self.assertEqual([('start', 'Platurum', 'Waiting for 1 payment', 'Payment requests', (now + 500) * 1000,
                           'Close')], java.starts())

    def test_n15_the_lnurl_request_is_noted(self):
        from electrum.gui.qml import qerequestdetails
        from electrum.gui.qml.qerequestdetails import QERequestDetails
        record = []
        wallet = self.make_wallet(True)
        wallet.lnworker = SimpleNamespace(get_payment_info=lambda h, direction: None,
                                          get_bolt11_invoice=lambda payment_info, message, fallback_address: (None, 'lnbcrt1'))
        from electrum.lnurl import LNURL3Data  # upstream-490 D3: the object itself (upstream #11384)
        obj = SimpleNamespace(_lnurlData=LNURL3Data(callback_url='http://x', k1='k', default_description='d',
                                                    min_withdrawable_sat=0, max_withdrawable_sat=0),
                              _lnurl_link=None, _wallet=SimpleNamespace(wallet=wallet), _logger=mock.Mock(), _busy=False,
                              busyChanged=SimpleNamespace(emit=lambda: None),
                              lnurlError=SimpleNamespace(emit=lambda *a: record.append(('lnurl error',) + a)))
        orig = wallet.create_request

        def create_request(**kw):
            key = orig(kw['amount_sat'], kw['message'], kw['exp_delay'], kw['address'])
            wallet.requests[key].payment_hash = b'\x00' * 32
            wallet.requests[key].get_message = lambda: 'd'
            return key
        wallet.create_request = create_request
        # BR-595 (withdraw-wait, plan v2 D1/D3): the request is scheduled on the loop (closed here, never sent) and the
        # attempt goes to the app's record (a stand-in that takes it)
        from electrum.gui.qml.qeapp import LnurlWithdrawals
        took = SimpleNamespace(start=lambda *a: None, watch=lambda *a: None, fail_now=lambda *a: None)
        with mock.patch.object(PaymentHold, '_instance', self.recording_hold(record)), \
                mock.patch.object(LnurlWithdrawals, '_instance', took), \
                mock.patch.object(qerequestdetails, 'get_asyncio_loop', lambda: None), \
                mock.patch.object(qerequestdetails.asyncio, 'run_coroutine_threadsafe',
                                  lambda coro, loop: coro.close() or SimpleNamespace(add_done_callback=lambda f: None)):
            QERequestDetails.lnurlRequestWithdrawal(obj, 10_000)
        self.assertEqual([('note', wallet, 'r1', 1_800_000_000, 1_800_003_600)], record)


class TestAwayPeersWithARealHold(_Decider):
    """N13: the pause of BR-141 reads a real hold: a fresh request keeps every peer; «Restricted» lets the pause come"""

    def test_n13_held_then_restricted(self):
        java = FakeJava()
        now = [1000.0]
        wallet = Wallet('r')
        hold = PaymentHold(java, post=lambda f: f(), start_ticking=lambda: None, clock=lambda: now[0],
                           wall=lambda: W, busy=lambda w: False, get_wallets=lambda: [wallet])
        self.clock.away = 5000
        with mock.patch.object(PaymentHold, '_instance', hold):
            peers = AwayPeers(self.clock, get_wallets=lambda: list(self.wallets), post=lambda f: f(),
                              start_ticking=lambda: None, in_front=False, busy=lambda w: False)
            wallet.requests['r1'] = Req('r1', int(W))
            hold.note_created(wallet, 'r1', int(W), 0)
            peers.tick()
            self.assertEqual([], self.pauses())
            java.restricted = True
            now[0] += 1
            hold.tick()
            self.assertEqual(Phase.IDLE, hold._phase)
            peers.tick()
            self.assertEqual(['a', 'b'], self.pauses())


class TestTheCapArgument(unittest.TestCase):
    """L3 of plan v2: the windows against the Java backstops"""

    def test_l3_the_window_after_creating_is_not_above_the_one_after_leaving(self):
        """the cap argument on the constants (no text read): the Java hard cap counts from the leave, so every reason must
        end within HOLD_AFTER_LEAVING_S of it; the Close backstop must come after the wait for a payment in flight"""
        self.assertEqual((600, 600), (PaymentHold.HOLD_AFTER_CREATING_S, PaymentHold.HOLD_AFTER_LEAVING_S))
        self.assertLessEqual(PaymentHold.HOLD_AFTER_CREATING_S, PaymentHold.HOLD_AFTER_LEAVING_S)
        self.assertGreaterEqual(160, PaymentHold.BUSY_WAIT_MAX_S + 2 * PaymentHold.TICK_S)


class TestLinters(unittest.TestCase):
    """linter: PaymentHoldService.java and qepaymenthold.py read as text"""

    def java(self):
        return _read('electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'hold', 'PaymentHoldService.java')

    def build(self):
        java = self.java()
        body = java[java.index('private Notification buildNotification() {'):]
        return body[:body.index('\n    }\n')]

    def test_l1_immediate_and_the_countdown_and_close_only_with_an_end(self):
        """linter"""
        body = self.build()
        self.assertRegex(body, r'if \(Build\.VERSION\.SDK_INT >= 31\)[^\n]*\n\s*builder\.setForegroundServiceBehavior\('
                               r'Notification\.FOREGROUND_SERVICE_IMMEDIATE\);')
        with_end = body[body.index('if (end > 0) {'):body.index('} else {', body.index('if (end > 0) {'))]
        # track hold-outgoing (plan v2 §1, check v1 13h): IMMEDIATE only with a countdown (an outgoing payment alone
        # keeps Android's deferral)
        self.assertRegex(with_end, r'if \(Build\.VERSION\.SDK_INT >= 31\)\n\s*builder\.setForegroundServiceBehavior\('
                                   r'Notification\.FOREGROUND_SERVICE_IMMEDIATE\);')
        self.assertEqual(1, body.count('FOREGROUND_SERVICE_IMMEDIATE'))
        for call in ('setWhen(end)', 'setShowWhen(true)', 'setUsesChronometer(true)', 'setChronometerCountDown(true)',
                     'addAction('):
            self.assertEqual(1, with_end.count(call), call)
            self.assertEqual(1, body.count(call), call)

    def test_l2_the_close_command_stops_nothing_while_holding_and_every_start_disarms_its_backstop(self):
        """linter — check v2, E1"""
        java = self.java()
        self.assertIn('public static final long CLOSE_BACKSTOP_S = 160;', java)
        command = java[java.index('public int onStartCommand(Intent intent, int flags, int startId) {'):]
        command = command[:command.index('\n    }\n')]
        close = command[command.index('if (intent != null && ACTION_CLOSE.equals(intent.getAction())) {'):
                        command.index('long gen = intent != null')]
        self.assertLess(command.index('ACTION_CLOSE.equals'), command.index('startForeground('))
        self.assertEqual(1, close.count('stopSelfResult(startId);'))
        self.assertRegex(close, r'if \(!holding\) \{\n\s*stopSelfResult\(startId\);\n\s*\} else \{')
        self.assertIn('holding = currentGen != 0 && activeGen != 0;', close)
        self.assertNotIn('activeGen = 0', close)
        self.assertNotIn('stoppedGen', close)
        start_path = command[command.index('currentGen = gen;'):]
        self.assertIn('mainHandler.removeCallbacks(closeBackstop);', start_path[:200])
        destroy = java[java.index('public void onDestroy() {'):]
        destroy = destroy[:destroy.index('\n    }\n')]
        self.assertIn('mainHandler.removeCallbacks(closeBackstop);', destroy)

    def test_l4_the_update_is_checked_on_the_main_thread_and_the_notification_reads_no_extra(self):
        """linter — check v1, P13"""
        java = self.java()
        update = java[java.index('public static void update(String text, long endMs) {'):]
        update = update[:update.index('\n    }\n')]
        post = update[update.index('mainHandler.post(() -> {'):]
        self.assertLess(post.index('holding = service != null && activeGen != 0;'), post.index('nm.notify('))
        self.assertRegex(post, r'if \(!holding\)\n\s*return;')
        self.assertNotIn('getStringExtra', self.build())
        self.assertNotIn('getLongExtra', self.build())

    def test_the_java_statics_have_the_signatures_python_calls(self):
        """linter — review round 1, B-3: every static method that AndroidHoldService calls is declared public static in
        PaymentHoldService.java with the parameter types of JAVA_STATICS (the table the adapter's cell checks the calls
        against): a rename or a changed parameter list on the Java side turns this red"""
        declared = {}
        for name, params in re.findall(r'public static \w+ (\w+)\(([^)]*)\)', self.java()):
            declared[name] = tuple(p.split()[-2] for p in params.split(',') if p.strip())
        self.assertEqual(JAVA_STATICS, {name: declared.get(name) for name in JAVA_STATICS})

    def test_the_text_has_plural_forms(self):
        """linter — one ngettext entry for the notification's count"""
        source = _read('electrum', 'gui', 'qml', 'qepaymenthold.py')
        self.assertEqual(1, source.count("ngettext('Waiting for {} payment', 'Waiting for {} payments', n)"))
        self.assertNotIn('Waiting for payment', source)


if __name__ == '__main__':
    unittest.main()
