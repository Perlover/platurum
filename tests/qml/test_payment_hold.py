"""Platurum (BR-134, track invoice-hold, plan v3 + edits E1-E5): while an unpaid Lightning request is the shown page,
the app keeps its peer connection when the user switches to another app (electrum/gui/qml/qepaymenthold.py, the
Java side org.electrum.hold.PaymentHoldService).

Kinds of cells:
- C1, behaviour: PaymentHold's state machine with a recording stand-in for the Java side, a clock and a wall clock the
  cell sets, and `busy` the cell sets; tick() is called by the cell (in the app it runs every second on the asyncio
  thread). Every expected number is written here by hand from plan v3 D3 (600 s away, 150 s of waiting for a payment
  in flight, 800 s of the Java backstop) and track hold-outgoing plan v2 (settling waits within the same 150 s), never
  read from the module. One row (review round 1, A4)
  runs the real tick scheduler of start_for_android_app on a real asyncio loop instead.
- C2a, behaviour: wants_hold, table-driven; and the wiring of QERequestDetails (hold on the transition, release when it
  stops wanting, release on destroy), on its real methods with a stand-in object; and (review round 1: A1, A3, B-F1) on
  a real QERequestDetails, through its setters, its status timer's slot and its destroy, with the real PaymentHold.
- busy on REAL channels (plan check v2, G5): a pair of test channels, an HTLC added, signed, revoked, fulfilled; the
  receiver's wallet is busy until both sides revoked the commitments that still held it, and a closed channel is not.
- C2b, a cut-out (linter, rule 3: it reads ReceivePage.qml as text): the shipped line `holdWhileShown: ...` evaluated
  in a real StackView, in a subprocess (offscreen), with a recording stand-in for RequestDetails.
- C3, linters: the one writer of holdWhileShown; the end in leave_android_screen after the stop's wait; the Java
  backstop against Python's constants; START_NOT_STICKY; the permissions; no peer is driven (G1); the away count
  starts from CloseExit's on the main thread (review round 1, A2).

What only a device shows: that the service keeps the process from being frozen, the notification, the wake lock, the
Java generation rule under fast start/stop, Android's own ends (the track's report, runs DR1-DR19).
"""
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from PyQt6 import sip

from electrum import bitcoin
from electrum.invoices import PR_EXPIRED, PR_INFLIGHT, PR_PAID, PR_UNCONFIRMED, PR_UNPAID, PR_UNKNOWN, LN_EXPIRY_NEVER
from electrum.lnchannel import ChannelState
from electrum.lnutil import UpdateAddHtlc

from electrum.gui.qml import qepaymenthold
from electrum.gui.qml.qepaymenthold import AndroidHoldService, PaymentHold, Phase, channels_busy, wants_hold

from .. import ElectrumTestCase
from ..lnhelpers import create_test_channels
from .qt_util import create_qcoreapplication, delete_qobject

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class FakeJava:
    """the Java side as PaymentHold sees it: start makes it run (unless refused), stop makes it stop; update records the
    notification's text and end; the battery setting «Restricted» and the user's Close are set by the cell (track
    hold-on-create: the Close is read once)"""

    def __init__(self):
        self.calls = []
        self.running = False
        self.away = 0  # ms
        self.refuse = False
        self.restricted = False
        self.closed = False

    def set_app_running(self, running):
        self.calls.append(('set_app_running', running))

    def start(self, title, text, channel_name, end_ms, close_label):
        self.calls.append(('start', title, text, channel_name, end_ms, close_label))
        if self.refuse:
            return 'refused: ForegroundServiceStartNotAllowedException'
        self.running = True
        return 'started'

    def update(self, text, end_ms):
        self.calls.append(('update', text, end_ms))

    def is_background_restricted(self):
        return self.restricted

    def take_closed(self):
        was, self.closed = self.closed, False
        return was

    def updates(self):
        return [c for c in self.calls if c[0] == 'update']

    def stop(self, reason):
        self.calls.append(('stop', reason))
        self.running = False
        return 'stopping'

    def is_running(self):
        return self.running

    def away_ms(self):
        return self.away

    def set_closing(self, closing):
        self.calls.append(('set_closing', closing))

    def starts(self):
        return [c for c in self.calls if c[0] == 'start']

    def stops(self):
        return [c for c in self.calls if c[0] == 'stop']


WALLET = object()
OTHER_WALLET = object()


class _Hold(unittest.TestCase):

    def setUp(self):
        self.java = FakeJava()
        self.now = 1000.0
        self.wall = 1_800_000_000.0
        self.busy = False
        self.ticking = 0
        self.hold = PaymentHold(self.java, post=lambda f: f(), start_ticking=self._start_ticking,
                                clock=lambda: self.now, wall=lambda: self.wall, busy=lambda w: self.busy)

    def _start_ticking(self):
        self.ticking += 1

    def advance(self, seconds, *, away=True):
        """time passes; while away, the Java side reports the app away since the hold's leave"""
        self.now += seconds
        self.wall += seconds
        if away:
            self.java.away += int(seconds * 1000)
        self.hold.tick()

    def leave(self):
        self.java.away = 1


class TestPaymentHold(_Hold):
    """C1: plan v3 D3 + edits E2, E4"""

    def test_the_java_side_knows_the_app_runs(self):
        self.assertEqual([('set_app_running', True)], self.java.calls)

    def test_hold_starts_the_service_with_the_notification_texts(self):  # S1
        self.hold.hold(WALLET, 'k1', 0)
        self.assertEqual([('start', 'Platurum', 'Waiting for 1 payment', 'Payment requests', 1_800_000_600_000, 'Close')],
                         self.java.starts())
        self.assertIs(int, type(self.java.starts()[0][4]))
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(1, self.ticking)

    def test_release_of_the_held_key_stops_at_once(self):  # E3, E4
        self.hold.hold(WALLET, 'k1', 0)
        self.hold.release('k1')
        self.assertEqual(1, len(self.java.stops()))
        self.assertEqual(Phase.IDLE, self.hold._phase)
        self.assertIsNone(self.hold._wanted)

    def test_a_late_release_of_an_old_page_does_not_stop_a_newer_hold(self):  # E12
        self.hold.hold(WALLET, 'k1', 0)
        self.hold.hold(WALLET, 'k2', 0)
        self.hold.release('k1')
        self.assertEqual([], self.java.stops())
        self.assertEqual(1, len(self.java.starts()))  # the second hold found the service running
        self.hold.release('k2')
        self.assertEqual(1, len(self.java.stops()))

    def test_ten_minutes_away_and_not_busy_ends_the_hold(self):  # E5
        self.hold.hold(WALLET, 'k1', 0)
        self.leave()
        self.advance(599.0)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(0.9)
        self.assertEqual(Phase.HOLDING, self.hold._phase)  # 599.9 s + the 1 ms of the leave
        self.advance(0.1)
        self.assertEqual(Phase.ENDING, self.hold._phase)  # 600 s
        self.assertEqual([], self.java.stops())
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.assertEqual(Phase.IDLE, self.hold._phase)
        self.assertEqual('k1', self.hold._wanted.key)  # wanted kept: a return starts it again

    def test_the_bound_waits_for_a_payment_in_flight_at_most_150_s(self):  # E14
        self.hold.hold(WALLET, 'k1', 0)
        self.leave()
        self.busy = True
        self.advance(600)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(149)
        self.assertEqual([], self.java.stops())
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends after waiting for a payment in flight')], self.java.stops())

    def test_the_bound_ends_once_the_channels_are_free(self):  # E14
        self.hold.hold(WALLET, 'k1', 0)
        self.leave()
        self.busy = True
        self.advance(600)
        self.advance(40)
        self.assertEqual([], self.java.stops())
        self.busy = False
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())

    def test_a_return_during_the_ending_wait_holds_again(self):  # E20 (G2), the checker's predicted mutation
        self.hold.hold(WALLET, 'k1', 0)
        self.leave()
        self.busy = True
        self.advance(600)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.java.away = 0  # the user came back
        self.advance(10, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.busy = False
        self.advance(10, away=False)
        self.assertEqual([], self.java.stops())
        self.assertEqual(Phase.HOLDING, self.hold._phase)

    def test_a_release_during_the_ending_wait_stops_at_once(self):  # E22
        self.hold.hold(WALLET, 'k1', 0)
        self.leave()
        self.busy = True
        self.advance(600)
        self.hold.release('k1')
        self.assertEqual(1, len(self.java.stops()))
        self.assertEqual(Phase.IDLE, self.hold._phase)

    def test_an_expiry_while_away_ends_the_hold(self):  # E6
        self.hold.hold(WALLET, 'k1', int(self.wall) + 240)
        self.leave()
        self.advance(239)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())

    def test_expiry_zero_is_no_expiry(self):  # E6, F2
        self.hold.hold(WALLET, 'k1', 0)
        self.leave()
        self.advance(599)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual([], self.java.stops())

    def test_a_never_expiring_request_holds_the_whole_600_s(self):  # E6, F2: LN_EXPIRY_NEVER is 100 years ahead
        self.hold.hold(WALLET, 'k1', int(self.wall) + LN_EXPIRY_NEVER)
        self.leave()
        self.advance(599)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.advance(1)
        self.assertEqual(Phase.ENDING, self.hold._phase)

    def test_an_expiry_in_front_is_left_to_the_page(self):  # E21 (G2)
        self.hold.hold(WALLET, 'k1', int(self.wall) + 5)
        self.advance(60, away=False)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual([], self.java.stops())

    def test_paid_settles_until_the_channels_are_free(self):  # E1
        self.hold.hold(WALLET, 'k1', 0)
        self.leave()
        self.busy = True
        self.hold.on_request_status(WALLET, 'k1', PR_PAID)
        self.assertEqual(Phase.SETTLING, self.hold._phase)
        self.advance(5)
        self.assertEqual([], self.java.stops())
        self.busy = False
        self.advance(1)
        self.assertEqual([('stop', 'the payment has settled')], self.java.stops())

    def test_settling_stops_after_150_s_at_most(self):  # E1; track hold-outgoing plan v2 §1 (BR-166): 30 → 150 s
        self.hold.hold(WALLET, 'k1', 0)
        self.leave()
        self.busy = True
        self.hold.on_request_status(WALLET, 'k1', PR_PAID)
        self.advance(149)
        self.assertEqual([], self.java.stops())
        self.advance(1)
        self.assertEqual([('stop', 'the payment settles too long')], self.java.stops())

    def test_paid_in_front_the_page_release_is_ignored(self):  # E2
        self.hold.hold(WALLET, 'k1', 0)
        self.busy = True
        self.hold.on_request_status(WALLET, 'k1', PR_PAID)
        self.hold.release('k1')
        self.assertEqual([], self.java.stops())
        self.assertEqual(Phase.SETTLING, self.hold._phase)

    def test_paid_during_the_ending_wait_settles(self):  # E14 + E1
        self.hold.hold(WALLET, 'k1', 0)
        self.leave()
        self.busy = True
        self.advance(600)
        self.hold.on_request_status(WALLET, 'k1', PR_PAID)
        self.assertEqual(Phase.SETTLING, self.hold._phase)

    def test_a_new_hold_during_settling_is_not_ended_by_it(self):  # E15 (F3)
        self.hold.hold(WALLET, 'k1', 0)
        self.busy = True
        self.hold.on_request_status(WALLET, 'k1', PR_PAID)
        self.hold.hold(WALLET, 'k2', 0)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.busy = False
        self.advance(31, away=False)
        self.assertEqual([], self.java.stops())
        self.hold.release('k2')
        self.assertEqual(1, len(self.java.stops()))

    def test_another_request_or_wallet_paid_changes_nothing(self):
        self.hold.hold(WALLET, 'k1', 0)
        self.hold.on_request_status(WALLET, 'k2', PR_PAID)
        self.hold.on_request_status(OTHER_WALLET, 'k1', PR_PAID)
        self.hold.on_request_status(WALLET, 'k1', PR_UNCONFIRMED)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual('k1', self.hold._wanted.key)

    def test_the_service_gone_leaves_the_hold_wanted_and_a_return_starts_it(self):  # E23 (G7, E2)
        self.hold.hold(WALLET, 'k1', 0)
        self.java.running = False  # the cap, the OS, or a refused start
        self.advance(1)
        self.assertEqual(Phase.IDLE, self.hold._phase)
        self.hold.on_app_active()
        self.assertEqual(2, len(self.java.starts()))
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual(2, self.ticking)  # the return ticks the new hold again (review round 1, B-F2)

    def test_after_the_service_gone_and_a_return_the_end_waits_for_a_busy_wallet(self):
        # E23 continued (track hold-on-create, review round 1, A-F1): the hold started again by the return waits at its
        # end for the page's wallet while a payment is in flight there, as before the service went
        self.hold.hold(WALLET, 'k1', 0)
        self.java.running = False  # the cap, the OS, or a refused start
        self.advance(1)
        self.assertEqual(Phase.IDLE, self.hold._phase)
        self.java.away = 0  # the user came back
        self.hold.on_app_active()
        self.assertEqual(2, len(self.java.starts()))
        self.leave()
        self.busy = True
        self.advance(600)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1)
        self.assertEqual([], self.java.stops())
        self.busy = False
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())

    def test_a_return_after_the_end_of_the_hold_waits_again_for_a_busy_wallet(self):
        # track hold-on-create, review round 1, A-F1: the end of the hold keeps the page (a return starts it again);
        # the hold started by that return waits at its own end for the page's wallet while a payment is in flight
        self.hold.hold(WALLET, 'k1', 0)
        self.leave()
        self.advance(600)
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.java.away = 0  # the user came back
        self.hold.on_app_active()
        self.assertEqual(2, len(self.java.starts()))
        self.leave()
        self.busy = True
        self.advance(600)
        self.assertEqual(Phase.ENDING, self.hold._phase)
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')], self.java.stops())
        self.busy = False
        self.advance(1)
        self.assertEqual([('stop', 'the hold ends')] * 2, self.java.stops())

    def test_a_return_while_holding_starts_nothing(self):
        self.hold.hold(WALLET, 'k1', 0)
        self.hold.on_app_active()
        self.assertEqual(1, len(self.java.starts()))

    def test_release_while_idle_but_wanted_stops_and_forgets(self):  # edit E2 (H2)
        self.hold.hold(WALLET, 'k1', 0)
        self.java.running = False
        self.advance(1)
        self.assertEqual(Phase.IDLE, self.hold._phase)
        self.hold.release('k1')
        self.assertEqual(1, len(self.java.stops()))
        self.assertIsNone(self.hold._wanted)
        self.hold.on_app_active()
        self.assertEqual(1, len(self.java.starts()))

    def test_paid_while_idle_forgets_the_request(self):  # edit E4 (H4)
        self.hold.hold(WALLET, 'k1', 0)
        self.java.running = False
        self.advance(1)
        self.hold.on_request_status(WALLET, 'k1', PR_PAID)
        self.assertIsNone(self.hold._wanted)
        self.hold.on_app_active()
        self.assertEqual(1, len(self.java.starts()))

    def test_a_return_with_an_expired_request_starts_nothing(self):  # edit E4 (H4)
        self.hold.hold(WALLET, 'k1', int(self.wall) + 60)
        self.java.running = False
        self.advance(61)
        self.hold.on_app_active()
        self.assertEqual(1, len(self.java.starts()))
        self.assertIsNone(self.hold._wanted)

    def test_a_refused_start_raises_nothing_and_holds_nothing(self):  # S7
        self.java.refuse = True
        self.hold.hold(WALLET, 'k1', 0)
        self.assertEqual(Phase.IDLE, self.hold._phase)
        self.assertEqual(0, self.ticking)
        self.assertEqual('k1', self.hold._wanted.key)

    def test_end_with_a_hold_stops(self):  # E7
        self.hold.hold(WALLET, 'k1', 0)
        self.hold.end('the app closes')
        self.assertEqual([('stop', 'the app closes')], self.java.stops())
        self.hold.on_request_status(WALLET, 'k1', PR_PAID)
        self.advance(31)
        self.assertEqual(1, len(self.java.stops()))

    def test_end_without_a_hold_is_silent(self):  # edit E4 (G4): no call into Java, no log line
        with self.assertNoLogs(level='DEBUG'):
            self.hold.end('the app closes')
        self.assertEqual([('set_app_running', True)], self.java.calls)

    def test_end_when_the_loop_is_gone_raises_nothing(self):  # G4
        def post(f):
            raise RuntimeError('Event loop is closed')
        hold = PaymentHold(FakeJava(), post=post, start_ticking=lambda: None)
        hold.end('the app closes')  # no exception

    def test_the_close_tells_the_java_side(self):  # E7 W2: aboutToQuit → no self-kill during the close
        self.hold.on_closing()
        self.assertEqual([('set_app_running', True), ('set_closing', True)], self.java.calls)

    def test_a_failing_java_side_does_not_break_the_close(self):  # E7 W2
        def fail(closing):
            raise RuntimeError('jnius')
        self.java.set_closing = fail
        self.hold.on_closing()  # no exception

    def test_end_payment_hold_without_an_instance_is_a_no_op(self):  # G4
        with mock.patch.object(PaymentHold, '_instance', None):
            qepaymenthold.end_payment_hold('the app closes')


class TestWantsHold(unittest.TestCase):
    """C2a: the page asks for the hold only while shown, with a Lightning invoice, unpaid"""

    def test_the_table(self):
        statuses = [PR_UNPAID, PR_EXPIRED, PR_UNKNOWN, PR_PAID, PR_INFLIGHT, PR_UNCONFIRMED]
        got = {(shown, bool(bolt11), status): wants_hold(shown, bolt11, status)
               for shown in (False, True) for bolt11 in ('', 'LNBCRT1...') for status in statuses}
        expected = {k: False for k in got}
        expected[(True, True, PR_UNPAID)] = True
        self.assertEqual(expected, got)


class TestRequestDetailsWiring(unittest.TestCase):
    """C2a: QERequestDetails._update_hold / _release_hold (the real methods) on a stand-in object"""

    def setUp(self):
        from electrum.gui.qml.qerequestdetails import QERequestDetails
        self.cls = QERequestDetails
        self.calls = []
        fake_hold = SimpleNamespace(hold=lambda w, k, e: self.calls.append(('hold', w, k, e)),
                                    release=lambda k: self.calls.append(('release', k)))
        patcher = mock.patch.object(PaymentHold, '_instance', fake_hold)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.req = SimpleNamespace(get_expiration_date=lambda: 1_800_000_600)
        self.obj = SimpleNamespace(_req=self.req, _wallet=SimpleNamespace(wallet=WALLET), _key='k1',
                                   _hold_while_shown=False, _shows_lightning=True, status=PR_UNPAID,
                                   _holding_key=None, _logger=mock.Mock())
        self.obj._release_hold = lambda: self.cls._release_hold(self.obj)

    def update(self):
        self.cls._update_hold(self.obj)

    def test_shown_asks_once_then_releases_when_paid(self):  # S1, E2
        self.update()
        self.assertEqual([], self.calls)
        self.obj._hold_while_shown = True
        self.update()
        self.update()
        self.assertEqual([('hold', WALLET, 'k1', 1_800_000_600)], self.calls)
        self.obj.status = PR_PAID
        self.update()
        self.assertEqual(('release', 'k1'), self.calls[-1])
        self.assertEqual(2, len(self.calls))

    def test_an_on_chain_page_asks_nothing(self):  # S5
        self.obj._hold_while_shown = True
        self.obj._shows_lightning = False
        self.update()
        self.assertEqual([], self.calls)

    def test_covered_releases(self):  # E4
        self.obj._hold_while_shown = True
        self.update()
        self.obj._hold_while_shown = False
        self.update()
        self.assertEqual([('hold', WALLET, 'k1', 1_800_000_600), ('release', 'k1')], self.calls)

    def test_expired_in_front_releases(self):  # E21
        self.obj._hold_while_shown = True
        self.update()
        self.obj.status = PR_EXPIRED
        self.update()
        self.assertEqual(('release', 'k1'), self.calls[-1])

    def test_destroy_releases(self):  # E3, E9
        self.obj._hold_while_shown = True
        self.update()
        self.cls._release_hold(self.obj)
        self.cls._release_hold(self.obj)
        self.assertEqual([('hold', WALLET, 'k1', 1_800_000_600), ('release', 'k1')], self.calls)


class TestRequestDetailsForReal(unittest.TestCase):
    """C2a on a REAL QERequestDetails (review round 1: A1, A3, B-F1): its key setter (initRequest, as ReceivePage sets
    the key), holdWhileShown written through Qt's property system (as the page's binding writes it), its status timer's
    slot and its destroy; the real PaymentHold over the recording Java stand-in; a stand-in wallet whose Lightning
    liquidity (what num_sats_can_receive answers) the cell sets, and the REAL bolt11 getter reading it"""

    @classmethod
    def setUpClass(cls):
        create_qcoreapplication(cls)

    def setUp(self):
        from electrum.gui.qml.qerequestdetails import QERequestDetails
        self.java = FakeJava()
        self.busy = False
        self.hold = PaymentHold(self.java, post=lambda f: f(), start_ticking=lambda: None, busy=lambda w: self.busy,
                                wall=lambda: 1_800_000_000.0)
        patcher = mock.patch.object(PaymentHold, '_instance', self.hold)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.can_receive = 150_000  # sat; the request asks 100 000 sat
        # a Lightning request (it has a payment hash) whatever the channels can receive: is_lightning() stays true
        self.req = SimpleNamespace(get_amount_sat=lambda: 100_000, get_amount_msat=lambda: 100_000_000,
                                   get_expiration_date=lambda: 0, is_lightning=lambda: True)
        # BR-290 (receive-parts plan v1 D4, check E3 a): the gate reads M; one channel's liquidity, M = what it takes
        lnworker = SimpleNamespace(num_sats_can_receive=lambda: Decimal(self.can_receive),
                                   can_receive_in_parts_sat=lambda: int(self.can_receive),
                                   receive_requires_jit_channel=lambda amount_msat: False)
        self.wallet = SimpleNamespace(lnworker=lnworker, get_request=lambda key: self.req if key == 'k1' else None,
                                      get_bolt11_invoice=lambda req: 'lnbcrt1k1', get_invoice_status=lambda req: PR_UNPAID)
        self.obj = QERequestDetails()
        self.addCleanup(self._delete)
        self.obj._wallet = SimpleNamespace(wallet=self.wallet, name='w')  # the wallet setter takes only a QEWallet
        self.obj.key = 'k1'

    def _delete(self):
        if not sip.isdeleted(self.obj):
            delete_qobject(self.obj)

    def show(self, shown: bool):
        self.assertTrue(self.obj.setProperty('holdWhileShown', shown))

    def test_the_page_binding_reaches_the_hold_through_the_setter(self):  # B-F1
        # the key was set first: not shown yet, nothing asked
        self.assertEqual([], self.java.starts())
        self.show(True)
        self.assertEqual([('start', 'Platurum', 'Waiting for 1 payment', 'Payment requests', 1_800_000_600_000, 'Close')],
                         self.java.starts())
        self.assertIs(int, type(self.java.starts()[0][4]))
        self.assertEqual(('k1', 0), (self.hold._wanted.key, self.hold._wanted.expiry))
        self.assertIs(self.wallet, self.hold._wanted.wallet)
        self.show(False)
        self.assertEqual([('stop', 'the request page is closed')], self.java.stops())

    def test_a_payment_arriving_keeps_the_hold_of_the_shown_page(self):  # A1
        self.show(True)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        # the first parts of a payment are held in the channel, and what it can still receive falls below the amount:
        # the live getter reads no invoice now, while the page keeps the one it read with the details
        self.busy = True
        self.can_receive = 50_000
        self.assertEqual('', self.obj.bolt11)
        self.obj.updateStatusString()  # the page's status timer
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual([], self.java.stops())
        # the peer not connected for a moment (after a return): nothing can be received at all
        self.can_receive = 0
        self.obj.updateStatusString()
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        self.assertEqual([], self.java.stops())
        # the page closed: released at once
        self.show(False)
        self.assertEqual([('stop', 'the request page is closed')], self.java.stops())

    def test_a_page_that_loaded_without_an_invoice_holds_nothing(self):  # A1, S5: as the page shows it
        self.can_receive = 0
        self.obj.initRequest()  # the details again: the page now shows the on-chain request
        self.show(True)
        self.can_receive = 150_000
        self.assertEqual('LNBCRT1K1', self.obj.bolt11)
        self.obj.updateStatusString()
        self.assertEqual([], self.java.starts())

    def test_an_uncovered_page_holds_again_while_a_payment_lowers_the_liquidity(self):  # review A round 1, R-1
        # the flag is decided with the details, never later: a page covered and uncovered while the parts of an arriving
        # payment lower what can be received still shows its invoice, and holds again
        self.show(True)
        self.show(False)  # covered (a page pushed over it): released in front
        self.assertEqual([('stop', 'the request page is closed')], self.java.stops())
        self.busy = True
        self.can_receive = 50_000
        self.show(True)  # uncovered
        self.assertEqual(2, len(self.java.starts()))
        self.assertEqual(Phase.HOLDING, self.hold._phase)

    def test_deleting_the_object_releases_its_hold(self):  # A3 (E3, E9: the page popped, the object destroyed)
        self.show(True)
        self.assertEqual(Phase.HOLDING, self.hold._phase)
        delete_qobject(self.obj)
        self.assertEqual([('stop', 'the request page is closed')], self.java.stops())
        self.assertIsNone(self.hold._wanted)


class TestTheRealTickScheduler(ElectrumTestCase):
    """C1 with the REAL tick scheduler of start_for_android_app on a real asyncio loop (review round 1, A4); every other
    row calls tick() itself. The waits are hang guards; the cells assert the state."""

    @staticmethod
    def tick_loops():
        return [t for t in asyncio.all_tasks() if getattr(t.get_coro(), '__qualname__', '') == 'PaymentHold._tick_loop']

    async def wait_for(self, condition):
        for _ in range(500):
            if condition():
                return
            await asyncio.sleep(0.01)

    async def test_a_second_hold_after_the_first_ended_ticks_and_ends_by_itself(self):
        java = FakeJava()
        loop = asyncio.get_running_loop()
        with mock.patch.object(AndroidHoldService, 'for_android_app', classmethod(lambda cls: java)), \
                mock.patch.object(qepaymenthold, 'register_callback'), \
                mock.patch.object(PaymentHold, 'TICK_S', 0.01), \
                mock.patch.object(PaymentHold, '_instance', None):
            hold = PaymentHold.start_for_android_app(loop)
            self.assertIs(hold, PaymentHold.instance())
            hold.hold(WALLET, 'k1', 0)
            await self.wait_for(lambda: len(self.tick_loops()) == 1)
            self.assertEqual(1, len(self.tick_loops()))
            hold.release('k1')
            await self.wait_for(lambda: not self.tick_loops())
            self.assertEqual([], self.tick_loops())  # the first tick loop saw IDLE and ended
            hold.hold(WALLET, 'k2', 0)
            await self.wait_for(lambda: hold._phase == Phase.HOLDING)
            java.away = 600_000  # ten minutes away; WALLET has no Lightning, so nothing is busy
            await self.wait_for(lambda: hold._phase == Phase.IDLE)
        self.assertEqual(Phase.IDLE, hold._phase)
        self.assertEqual([('stop', 'the request page is closed'), ('stop', 'the hold ends')], java.stops())


def _force_state_transition(chan_a, chan_b):
    """the commitment exchange of tests/test_lnchannel.py force_state_transition: A signs first"""
    chan_b.receive_new_commitment(*chan_a.sign_next_commitment())
    rev = chan_b.revoke_current_commitment()
    bob_sig, bob_htlc_sigs = chan_b.sign_next_commitment()
    chan_a.receive_revocation(rev)
    chan_a.receive_new_commitment(bob_sig, bob_htlc_sigs)
    chan_b.receive_revocation(chan_a.revoke_current_commitment())


class TestBusyOnRealChannels(ElectrumTestCase):
    """plan check v2, G5: channels_busy on a pair of real test channels; bob receives, as the app does"""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        alice_lnwallet = self.create_mock_lnwallet(name='alice')
        bob_lnwallet = self.create_mock_lnwallet(name='bob')
        self.alice, self.bob = create_test_channels(alice_lnwallet=alice_lnwallet, bob_lnwallet=bob_lnwallet)
        self.wallet = SimpleNamespace(lnworker=SimpleNamespace(channels={self.bob.channel_id: self.bob}))
        self.preimage = b'\x01' * 32
        self.htlc = UpdateAddHtlc(payment_hash=bitcoin.sha256(self.preimage), amount_msat=100_000_000, cltv_abs=5,
                                  timestamp=0)

    async def test_a_received_htlc_keeps_the_wallet_busy_until_its_removal_is_revoked_on_both_sides(self):
        self.assertFalse(channels_busy(self.wallet))
        htlc_id = self.alice.add_htlc(self.htlc).htlc_id
        self.bob.receive_htlc(self.htlc)
        self.assertTrue(channels_busy(self.wallet))  # an add proposed, not yet signed
        # lnpeer receives the commitment and revokes in one synchronous handler (on_commitment_signed), on the loop the
        # tick runs on: the state between the two is never seen by the tick, so the cell takes both steps at once
        self.bob.receive_new_commitment(*self.alice.sign_next_commitment())
        rev = self.bob.revoke_current_commitment()
        self.assertTrue(channels_busy(self.wallet))  # an add in our commitment, the remote's not yet signed by us
        self.alice.receive_revocation(rev)
        self.alice.receive_new_commitment(*self.bob.sign_next_commitment())
        self.assertTrue(channels_busy(self.wallet))  # an add signed by us in the remote's commitment, not yet revoked
        self.bob.receive_revocation(self.alice.revoke_current_commitment())
        self.assertTrue(channels_busy(self.wallet))  # in both commitments: waiting (for its other parts, or settling)
        self.bob.settle_htlc(self.preimage, htlc_id)
        self.alice.receive_htlc_settle(self.preimage, htlc_id)
        self.assertTrue(channels_busy(self.wallet))  # fulfilled, not yet removed
        self.alice.receive_new_commitment(*self.bob.sign_next_commitment())
        rev = self.alice.revoke_current_commitment()
        self.assertTrue(channels_busy(self.wallet))  # removed from the remote's commitment, not yet revoked by it
        self.bob.receive_revocation(rev)
        self.assertTrue(channels_busy(self.wallet))  # still in our commitment
        self.bob.receive_new_commitment(*self.alice.sign_next_commitment())
        self.alice.receive_revocation(self.bob.revoke_current_commitment())
        self.assertFalse(channels_busy(self.wallet))  # removed from both commitments, both revoked

    async def test_a_closed_channel_with_an_htlc_is_not_busy(self):  # E25
        self.alice.add_htlc(self.htlc)
        self.bob.receive_htlc(self.htlc)
        _force_state_transition(self.alice, self.bob)
        self.assertTrue(channels_busy(self.wallet))
        for state, busy in ((ChannelState.SHUTDOWN, True), (ChannelState.CLOSED, False),
                            (ChannelState.FORCE_CLOSING, False), (ChannelState.REDEEMED, False)):
            with mock.patch.object(self.bob, 'get_state', return_value=state):
                self.assertEqual(busy, channels_busy(self.wallet), state)

    async def test_an_outgoing_add_not_yet_signed_is_busy(self):
        # the app's own update, proposed and not yet signed: seen only as a pending change of the remote's commitment
        # (the implementer's mutation «busy without has_pending_changes(REMOTE)» survived every other row; its count is
        # in the track's report)
        self.bob.add_htlc(self.htlc)
        self.alice.receive_htlc(self.htlc)
        self.assertTrue(channels_busy(self.wallet))

    async def test_a_wallet_without_lightning_is_not_busy(self):
        self.assertFalse(channels_busy(SimpleNamespace(lnworker=None)))


# --- C2b: the shipped binding in a real StackView ---------------------------------------------------------------

def _shipped_binding() -> str:
    with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'ReceivePage.qml'), encoding='utf-8') as f:
        text = f.read()
    block = re.search(r'\n    RequestDetails \{\n(.*?)\n    \}\n', text, re.S).group(1)
    lines = re.findall(r'^ +holdWhileShown: (.+)$', block, re.M)
    assert len(lines) == 1, lines
    return lines[0]


SCENE = r'''
import json, sys
from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, QUrl, QMetaObject, QEvent, QCoreApplication
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

log = []

class Probe(QObject):
    changed = pyqtSignal()
    def __init__(self, parent=None):
        super().__init__(parent)
        self._v = False
        self.destroyed.connect(lambda: log.append('destroyed'))
    @pyqtProperty(bool, notify=changed)
    def holdWhileShown(self):
        return self._v
    @holdWhileShown.setter
    def holdWhileShown(self, v):
        if v != self._v:
            self._v = v
            log.append(v)
            self.changed.emit()

app = QGuiApplication(sys.argv[:1])
qmlRegisterType(Probe, 'Probe', 1, 0, 'Probe')
binding = sys.argv[1]
qml = """
import QtQuick
import QtQuick.Controls
import Probe 1.0
StackView {
    id: stack
    width: 400; height: 400
    Component { id: pageC; Item { id: root; property bool _ready: true; Probe { holdWhileShown: %s } } }
    Component { id: coverC; Item {} }
    Component { id: baseC; Item {} }
    function pushBase() { stack.push(baseC, {}, StackView.Immediate) }
    function pushPage() { stack.push(pageC, {}, StackView.Immediate) }
    function pushCover() { stack.push(coverC, {}, StackView.Immediate) }
    function popOne() { stack.pop(StackView.Immediate) }
}
""" % binding
engine = QQmlEngine()
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl())
stack = c.create()
if stack is None:
    print(json.dumps({'error': [e.toString() for e in c.errors()]}))
    sys.exit(0)
steps = {}
for step in ('pushBase', 'pushPage', 'pushCover', 'popOne', 'popOne'):
    QMetaObject.invokeMethod(stack, step)
    for _ in range(20):
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    steps.setdefault(step, []).append(list(log))
print(json.dumps({'after': steps}))
'''


def run_scene(binding: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'scene.py')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(SCENE)
        p = subprocess.run([sys.executable, path, binding], capture_output=True, text=True, timeout=120,
                           env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Basic'))
    lines = [x for x in p.stdout.splitlines() if x.startswith('{')]
    assert lines, p.stdout + p.stderr
    return json.loads(lines[-1])


class TestShippedBindingInAStackView(unittest.TestCase):
    """linter (a cut-out, rule 3: the line is read out of ReceivePage.qml as text) — evaluated in a real StackView:
    the page pushed → true; covered by another page → false; the cover popped → true; the page popped → false, then
    the object is destroyed (QERequestDetails.on_destroy releases)"""

    def test_the_binding_follows_the_page_on_the_stack(self):
        binding = _shipped_binding()
        self.assertIn('root.StackView.status', binding)  # F5: the page's attached StackView, not RequestDetails'
        got = run_scene(binding)
        self.assertNotIn('error', got)
        after = got['after']
        self.assertEqual([[]], after['pushBase'])
        self.assertEqual([[True]], after['pushPage'])
        self.assertEqual([[True, False]], after['pushCover'])
        self.assertEqual([[True, False, True], [True, False, True, False, 'destroyed']], after['popOne'])


# --- C3: linters ---------------------------------------------------------------------------------------------------

def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class TestLinters(unittest.TestCase):
    """linter: product files read as text"""

    def test_only_the_request_page_writes_hold_while_shown(self):
        """linter"""
        writers = []
        base = os.path.join(ROOT, 'electrum', 'gui', 'qml')
        for dirpath, _dirs, files in os.walk(base):
            for name in files:
                if name.endswith('.qml'):
                    with open(os.path.join(dirpath, name), encoding='utf-8') as f:
                        for line in f:
                            if re.match(r'\s*holdWhileShown\s*:', line):
                                writers.append(os.path.relpath(os.path.join(dirpath, name), base))
        self.assertEqual(['components_m3/ReceivePage.qml'], writers)

    def test_the_close_ends_the_hold_after_the_stop_wait_and_before_the_leave(self):
        """linter"""
        source = _read('electrum', 'gui', 'qml', '__init__.py')
        body = source[source.index('def leave_android_screen('):source.index('def quiet_android_screen(')]
        wait = body.index('daemon._stopped_event.wait(STOP_WAIT_S)')
        end = body.index("end_payment_hold('the app closes')")
        leave = body.index('close_exit.leave()')
        self.assertLess(wait, end)
        self.assertLess(end, leave)
        # in its own try: the line before the import is a bare try
        self.assertRegex(body[wait:end], r'\n        try:\n            from \.qepaymenthold import end_payment_hold\n')

    def test_the_java_backstop_comes_after_every_end_of_python(self):
        """linter"""
        java = _read('electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'hold', 'PaymentHoldService.java')
        cap, = re.findall(r'public static final long HARD_CAP_AFTER_LEAVING_S = (\d+);', java)
        self.assertEqual('800', cap)
        # Python's ends (track hold-outgoing, plan v2 §4): away, ONE wait for a payment in flight or settling, the
        # settling of a request paid late in that wait, three ticks (the one that ends HOLDING; the one of ENDING
        # before which that late paid event may still come; the one that ends SETTLING: review round 1, A-F5); the
        # cap is not earlier
        self.assertGreaterEqual(int(cap), PaymentHold.HOLD_AFTER_LEAVING_S + PaymentHold.BUSY_WAIT_MAX_S
                                + PaymentHold.SETTLE_AFTER_LATE_PAID_S + 3 * PaymentHold.TICK_S)
        self.assertEqual((600, 150, 30, 1), (PaymentHold.HOLD_AFTER_LEAVING_S, PaymentHold.BUSY_WAIT_MAX_S,
                                             PaymentHold.SETTLE_AFTER_LATE_PAID_S, PaymentHold.TICK_S))
        self.assertFalse(hasattr(PaymentHold, 'PAID_SETTLE_MAX_S'))
        self.assertEqual(4, java.count('return START_NOT_STICKY;'))
        self.assertNotIn('START_STICKY;', java.replace('START_NOT_STICKY;', ''))
        self.assertIn('public static final int NOTIFICATION_ID = 2;', java)

    def test_the_permissions_are_declared(self):
        """linter"""
        spec = _read('contrib', 'android', 'buildozer_qml.spec')
        line, = [x for x in spec.split('\n') if x.startswith('android.permissions = ')]
        permissions = [p.strip() for p in line.split('=', 1)[1].split(',')]
        for p in ('FOREGROUND_SERVICE', 'FOREGROUND_SERVICE_DATA_SYNC', 'WAKE_LOCK', 'POST_NOTIFICATIONS'):
            self.assertIn(p, permissions)

    def test_the_self_kill_is_for_a_finishing_python_activity_and_not_during_the_close(self):
        """linter — edit E7 (W3): the filter, the close guard before the kill, the close told from aboutToQuit"""
        java = _read('electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'hold', 'PaymentHoldService.java')
        body = java[java.index('public void onActivityDestroyed(Activity activity) {'):]
        body = body[:body.index('\n        }\n')]
        lines = [x.strip() for x in body.split('\n')]
        self.assertEqual('if (!(activity instanceof PythonActivity) || !activity.isFinishing() || '
                         'activity.isChangingConfigurations())', lines[1])
        self.assertEqual('return;', lines[2])
        self.assertEqual('if (closing) {', lines[3])
        self.assertLess(body.index('if (closing) {'), body.index('Process.killProcess(Process.myPid());'))
        self.assertEqual(1, java.count('Process.killProcess('))
        qeapp = _read('electrum', 'gui', 'qml', 'qeapp.py')
        self.assertEqual(1, qeapp.count('app.aboutToQuit.connect(self._payment_hold.on_closing)'))

    def test_the_notification_never_clears_the_task(self):
        """linter — edit E7 (W5): tapping the notification must not finish the activity"""
        java = _read('electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'hold', 'PaymentHoldService.java')
        self.assertEqual(1, java.count('FLAG_ACTIVITY_CLEAR_TASK'))
        self.assertIn('launch.removeFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK);', java)

    def test_no_peer_is_driven(self):
        """linter — plan check v2, G1: the hold reads the channels and never touches the peers"""
        source = _read('electrum', 'gui', 'qml', 'qepaymenthold.py')
        for word in ('paused', 'close_and_cleanup', 'lnpeermgr', 'add_peer'):
            self.assertNotIn(word, source)

    def test_the_away_count_starts_from_close_exit_on_the_main_thread(self):
        """linter — review round 1, A2: the count of started activities starts from CloseExit's (kept since the process
        started), read and registered in one runnable on the main thread, where no activity callback can come between;
        it counts what CloseExit counts (PythonActivity); no importance read"""
        java = _read('electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'hold', 'PaymentHoldService.java')
        self.assertEqual(0, java.count('getMyMemoryState'))
        self.assertEqual(0, java.count('IMPORTANCE_FOREGROUND'))
        register = java[java.index('private static void register(Context context) {'):]
        register = register[:register.index('\n    }\n')]
        self.assertEqual(1, register.count('mainHandler.post(() -> {'))
        post = register[register.index('mainHandler.post(() -> {'):]
        steps = ['app.registerActivityLifecycleCallbacks(COUNTING);', 'int shown = CloseExit.startedActivities();',
                 'started = shown;']
        self.assertEqual([1, 1, 1], [post.count(step) for step in steps])
        at = [post.index(step) for step in steps]
        self.assertEqual(sorted(at), at)  # registered, then read, then counted: all in the one runnable
        self.assertEqual(1, java.count('registerActivityLifecycleCallbacks('))
        counting = java[java.index('public void onActivityStarted(Activity activity) {'):
                        java.index('public void onActivityCreated(Activity activity, Bundle savedInstanceState) {')]
        self.assertEqual(2, counting.count('if (!(activity instanceof PythonActivity))'))
        close_exit = _read('electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'launch', 'CloseExit.java')
        getter = close_exit[close_exit.index('public static int startedActivities() {'):]
        getter = getter[:getter.index('\n    }\n')]
        self.assertEqual('public static int startedActivities() { synchronized (LOCK) { return started; }',
                         ' '.join(getter.split()))


if __name__ == '__main__':
    unittest.main()
