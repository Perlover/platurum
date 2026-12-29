"""Platurum, track withdraw-wait (BR-595; plan v2 + edits E1′, E2′ of its check 2): the LNURL withdraw window waits
visibly after «Receive»; the request to the service leaves the GUI thread; every started withdrawal reaches the person
as exactly one outcome — paid, the service's error, or expired — whatever its window does.

Kinds of cells (all behaviour; none reads a product file as text):
- TestTheRecord: the REAL QERequestDetails.lnurlRequestWithdrawal and the REAL qeapp.LnurlWithdrawals in this
  process (a QCoreApplication), over a stand-in wallet (StandInWallet: requests, statuses, a complete set of parts, a
  clock) and stand-in windows (a QObject with `opened`, as the M3 dialog's Popup); the request to the service is a
  concurrent future the cell completes (asyncio.run_coroutine_threadsafe replaced), the core's event 'request_status'
  is handed to its two listeners as the core hands it; the expiry is the record's own check at a clock the cell moves.
  Cells W2-W14, W17, W18 and E1′ of the plan.
- TestNotBlocking (W1): a subprocess whose MAIN thread plays the GUI thread (the slot is called there, as in the app),
  a QGuiApplication, the asyncio loop in its own thread (util.create_and_start_event_loop), and a raw HTTP server on
  127.0.0.1 in that loop that writes its answer only 2 s after the request arrived (the LNURL gate wrapped: only
  `http://127.0.0.1:<port>` passes besides the real gate). The deciding value is the SERVER's own flag «answered» read
  at the slot's return; Qt's warnings about timers or children made from another thread fail it.
- TestTheWindow (W11, W12, W15, W15b, W15c, W17, W18, E1′ in the real window): the real LnurlWithdrawDialog.qml
  (offscreen, Material, Roboto) over the real QERequestDetails, the real record, the loop thread and the held server
  of W1 (the callback answers only when the cell says so); the stand-in wallet; the shown texts read from the window.
- TestKeyboardTap (W16, E2′ keyboard variant): tests/qml/test_qml_keyboard_tap.py's real zone, fake keyboard and real
  touch gestures, over the real dialog with a recording stand-in of requestDetails.
- TestLateErrorKeepsTheLink (W19, D10; W21, W21b of review round 1, A-F1): the real WalletMainView and PaymentFlow of
  tests/qml/test_qml_whats_new_scenes.py.
- TestTheRecordsOwnTimer (W23, review round 1, A-F3): the real record and slot on the REAL clock — the record's own timer
  delivers the expiry; no cell code calls its check.
Review round 1 also adds: W20, W20b (B-F1: a real click on a window fading out after its attempt ended), W15d (B-F3:
«Receive» again after an error), W22-W22d (A-F2: a payment still arriving at the expiry check), W24 (B-F2: another
request paid).
Review round 2 adds: W25-W25d (A-R1 = B-F6: a real click on a window the PERSON closed, while it fades — its attempt
paid or taken by a new link in the same frame, idle, or showing the service's error), W26 (B-F5: a real click while the
window is still in its ENTER transition starts the attempt), W22e (A-R2: an id whose add the HTLC log dropped does not
end the read of the channel).
Expected values: literals written here by hand (the host `withdraw.example`, the reason `no funds here`, 150 000 sat,
the plan's English strings, the stand-in's amount format «150 000 sat»), never read from the code under test.
"""
import concurrent.futures
import itertools
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from PyQt6 import sip
from PyQt6.QtCore import QObject, QCoreApplication, QEventLoop, pyqtProperty, Qt

from electrum.invoices import PR_PAID, PR_UNPAID, PR_EXPIRED
from electrum.lnutil import REMOTE, RecvMPPResolution
from electrum.lnurl import LNURLError, LNURL3Data
from electrum.payment_identifier import PaymentIdentifierType
from electrum.gui.qml import qerequestdetails
from electrum.gui.qml.qerequestdetails import QERequestDetails
from electrum.gui.qml.qeapp import LnurlWithdrawals

from .qt_util import create_qcoreapplication

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T0 = 1_800_000_000
EXPIRED_MSG = 'The withdrawal of 150 000 sat from withdraw.example has not arrived, and its invoice has expired.'
# the real window asks the amount its field holds: prefilled with the service's maximum, 500 000 sat
EXPIRED_MSG_WINDOW = 'The withdrawal of 500 000 sat from withdraw.example has not arrived, and its invoice has expired.'
FAILED_MSG = 'Withdrawal from withdraw.example failed: no funds here'
WAITING = 'Waiting for payment from withdraw.example…'
SERVER_ERROR = "The LNURL server answered with an error:\n'no funds here'"
# review round 1 (B-F4): a late error with the window closed is said in string 3, the window's site named
FAILED_LATE_WINDOW = "Withdrawal from withdraw.example failed: The LNURL server answered with an error:\n'no funds here'"


class _Req:
    def __init__(self, key, amount_sat, exp):
        self.key, self.amount_sat, self.exp = key, amount_sat, exp
        self.payment_hash = bytes.fromhex(key)

    def get_message(self): return 'voucher'
    def get_expiration_date(self): return self.exp
    def get_time(self): return self.exp - 120
    def is_lightning(self): return True


_REQUEST_KEYS = itertools.count(1)   # request keys unique in the process, whatever wallet makes them (review round 1)


class StandInWallet:
    """what lnurl_withdraw_invoice and the record read of a wallet: requests made with exp_delay at the clock's time,
    a status per request (unpaid until its expiry, then expired, unless the cell set one), a set of keys whose parts
    are complete, the amount format «150 000 sat», a running task group; review round 1 (A-F2): the channels
    (`channels`: none unless the cell puts a StandInChannel) and the resolution of a set of received parts per payment
    hash (`mpp`: none unless the cell sets one)"""

    def __init__(self, clock):
        self.clock = clock
        self.requests = {}
        self.status = {}
        self.created = []
        self.fail_create = None
        self.taskgroup = object()
        self.complete = set()
        self.channels = {}
        self.mpp = {}
        self.config = SimpleNamespace(format_amount_and_units=lambda sat: '{:,} sat'.format(sat).replace(',', ' '))
        self.lnworker = SimpleNamespace(
            get_payment_info=lambda h, direction: None,
            get_bolt11_invoice=lambda payment_info, message, fallback_address: (None, 'lnbcrt1standin'),
            is_complete_mpp=lambda h: h.hex() in self.complete,
            channels=self.channels,
            get_mpp_resolution=lambda h: self.mpp.get(h.hex()))

    def create_request(self, *, amount_sat, message, exp_delay, address):
        if self.fail_create:
            raise OSError(self.fail_create)
        key = '%064x' % next(_REQUEST_KEYS)
        self.requests[key] = _Req(key, amount_sat, self.clock[0] + exp_delay)
        self.created.append(key)
        return key

    def get_request(self, key):
        return self.requests.get(key)

    def get_invoice_status(self, req):
        if req.key in self.status:
            return self.status[req.key]
        return PR_EXPIRED if req.exp < self.clock[0] else PR_UNPAID


class StandInChannel:
    """review round 1 (A-F2): what the record reads of a channel (lnchannel.Channel) — the HTLCs it received and has not
    processed yet (`unfulfilled_htlcs`: id → onion, as Channel.receive_htlc puts them), the adds of its HTLC log by
    owner (`hm.get_htlc_by_id`: only the REMOTE ones are known here), its db lock, and whether it is closed"""

    def __init__(self, htlcs, closed=False, stale=()):  # htlcs: {htlc id: payment hash}
        adds = {i: SimpleNamespace(payment_hash=h) for i, h in htlcs.items()}
        # review round 2 (A-R2): `stale` — ids left in unfulfilled_htlcs whose add the HTLC log no longer has
        # (lnhtlc.HTLCManager.discard_unsigned_remote_updates drops an add the peer never signed, not its id there); they
        # come first in the channel's order, and hm.get_htlc_by_id raises KeyError for them, as the real log does
        self.unfulfilled_htlcs = {i: '00' for i in (*stale, *htlcs)}
        self.db_lock = threading.RLock()
        self.closed = closed

        def get_htlc_by_id(owner, htlc_id):
            if owner != REMOTE:
                raise KeyError(htlc_id)
            return adds[htlc_id]
        self.hm = SimpleNamespace(get_htlc_by_id=get_htlc_by_id)

    def is_closed(self):
        return self.closed


class Win(QObject):
    """a stand-in window: `opened` as the M3 dialog's Popup (false from its close())"""

    def __init__(self):
        super().__init__()
        self._opened = True

    @pyqtProperty(bool)
    def opened(self):
        return self._opened

    def close(self):
        self._opened = False


def lnurl_data(host='withdraw.example', callback='https://withdraw.example/cb'):
    # upstream-490 D3: the object QERequestDetails keeps since upstream #11384 (its host is the callback's)
    return LNURL3Data(callback_url=callback, k1='5a' * 32, default_description='voucher', min_withdrawable_sat=1000,
                      max_withdrawable_sat=500_000)


def pump():
    for _ in range(5):
        QCoreApplication.processEvents()


class TestTheRecord(unittest.TestCase):
    """W2-W14, W17, W18, E1′ on the real slot and the real record (see the docblock)"""

    @classmethod
    def setUpClass(cls):
        create_qcoreapplication(cls)

    def setUp(self):
        self.clock = [T0]
        self.msgs = []
        LnurlWithdrawals.reset_for_tests()
        self.record = LnurlWithdrawals(now=lambda: self.clock[0], notify=lambda w, m: self.msgs.append((w, m)))
        LnurlWithdrawals._instance = self.record
        self.addCleanup(LnurlWithdrawals.reset_for_tests)
        self.w = StandInWallet(self.clock)
        self.details = self.new_details(self.w)

    def new_details(self, wallet):
        d = QERequestDetails()
        d._wallet = SimpleNamespace(wallet=wallet, name='w')
        d._lnurlData = lnurl_data()
        d.errors, d.paid, d.detached = [], [], []
        d.lnurlError.connect(lambda c, m, d=d: d.errors.append((c, m)))
        d.withdrawPaid.connect(lambda w, d=d: d.paid.append(w))
        d.withdrawDetached.connect(lambda w, d=d: d.detached.append(w))
        self.addCleanup(lambda: sip.isdeleted(d) or sip.delete(d))
        return d

    def tap(self, window=None, details=None, schedule=None):
        """the tap: the slot with the service's request replaced by a future the cell completes; returns (key, future)"""
        details = details or self.details
        fut = concurrent.futures.Future()

        def run(coro, loop):
            coro.close()
            if schedule is not None:
                raise schedule
            return fut
        n = len(details._wallet.wallet.created)
        with mock.patch.object(qerequestdetails.asyncio, 'run_coroutine_threadsafe', run), \
                mock.patch.object(qerequestdetails, 'get_asyncio_loop', lambda: None):
            if window is None:
                details.lnurlRequestWithdrawal(150_000)
            else:
                details.lnurlRequestWithdrawal(150_000, window)
        created = details._wallet.wallet.created
        return (created[-1] if len(created) > n else None), fut

    def answer_error(self, fut):
        fut.set_exception(LNURLError('no funds here'))
        pump()

    def paid(self, key, wallet=None):
        """the core's event 'request_status' PR_PAID to its two listeners (the record, the request object)"""
        wallet = wallet or self.w
        wallet.status[key] = PR_PAID
        self.record._hear_paid(wallet, key, PR_PAID)
        if not sip.isdeleted(self.details):
            self.details.on_event_request_status(wallet, key, PR_PAID)
        pump()

    def expire(self, key, seconds=121):
        self.clock[0] = T0 + seconds
        self.record._check(key)
        pump()

    def window_state(self, d=None):
        d = d or self.details
        return d.withdrawState, d.withdrawText, d.busy

    # --- the service's error (W2-W4)

    def test_w2_error_window_open_is_shown_in_it(self):
        win = Win()
        key, fut = self.tap(win)
        self.assertEqual(('waiting', '', True), self.window_state())
        self.answer_error(fut)
        self.assertEqual(('error', 'no funds here', False), self.window_state())
        self.assertEqual(([], [], False), (self.details.errors, self.msgs, key in self.record._entries))

    def test_w3_error_window_closed_is_said_late_once(self):
        win = Win()
        key, fut = self.tap(win)
        win.close()
        self.answer_error(fut)
        self.assertEqual([('lnurl_late', FAILED_MSG)], self.details.errors)
        self.assertEqual([], self.msgs)
        self.expire(key)
        self.assertEqual(([('lnurl_late', FAILED_MSG)], []), (self.details.errors, self.msgs))

    def test_w3b_classic_no_window(self):
        key, fut = self.tap()
        self.assertEqual(('', '', False), self.window_state())   # the classic dialog: nothing attached, not busy
        self.answer_error(fut)
        self.assertEqual([('lnurl_late', FAILED_MSG)], self.details.errors)

    def test_w4_request_object_deleted_app_message(self):
        win = Win()
        key, fut = self.tap(win)
        sip.delete(self.details)
        self.answer_error(fut)
        self.assertEqual([(self.w, FAILED_MSG)], self.msgs)

    def test_w4b_window_deleted_after_its_request_object_raises_nothing(self):
        # the window's parent is the app: it may outlive the request object; its `destroyed` must not raise (PyQt
        # aborts the process on an exception in a slot — the hook records it instead here)
        raised = []
        with mock.patch.object(sys, 'excepthook', lambda *a: raised.append(a[1])):
            win = Win()
            key, fut = self.tap(win)
            sip.delete(self.details)
            sip.delete(win)
        self.assertEqual([], [repr(e) for e in raised])

    # --- paid (W5, W6, W12)

    def test_w5_paid_window_open_closes_it_and_nothing_later(self):
        win = Win()
        key, fut = self.tap(win)
        self.paid(key)
        self.assertEqual([win], self.details.paid)
        self.assertEqual(('', '', False, None), self.window_state() + (self.details.withdrawWindow,))
        self.assertNotIn(key, self.record._entries)
        self.expire(key)
        self.assertEqual([], self.msgs)

    def test_w6_paid_window_closed_no_message(self):
        win = Win()
        key, fut = self.tap(win)
        win.close()
        self.paid(key)
        self.expire(key)
        self.assertEqual(([], [], []), (self.details.paid, self.msgs, self.details.errors))
        self.assertNotIn(key, self.record._entries)

    def test_w12_paid_after_an_error_in_the_window_closes_it(self):
        win = Win()
        key, fut = self.tap(win)
        self.answer_error(fut)
        self.paid(key)
        self.assertEqual(([win], []), (self.details.paid, self.msgs))

    def test_w12b_a_late_error_after_paid_shows_nothing(self):
        win = Win()
        key, fut = self.tap(win)
        self.paid(key)
        self.answer_error(fut)
        self.assertEqual(([], []), (self.details.errors, self.msgs))
        self.assertEqual(('', '', False), self.window_state())

    # --- expired (W7-W9, W11)

    def test_w7_expired_closed_one_message_after_an_early_check(self):
        key, fut = self.tap()
        fut.set_result(None)
        pump()
        self.assertTrue(self.record._entries[key].answered)
        self.assertEqual(121_000, self.record._entries[key].timer.interval())   # at the expiry + 1 s
        self.expire(key, seconds=60)   # the timer early: still unpaid
        self.assertEqual([], self.msgs)
        self.assertEqual(61_000, self.record._entries[key].timer.interval())   # armed again for the expiry
        self.expire(key)
        self.assertEqual([(self.w, EXPIRED_MSG)], self.msgs)
        self.expire(key)
        self.assertEqual(1, len(self.msgs))

    def test_w7b_request_deleted_no_message(self):
        key, fut = self.tap()
        del self.w.requests[key]
        with self.assertLogs(self.record.logger, 'WARNING'):
            self.expire(key)
        self.assertEqual([], self.msgs)
        self.assertNotIn(key, self.record._entries)

    def test_w8_away_waits_and_paid_meanwhile_says_nothing(self):
        key, fut = self.tap()
        self.record.on_application_state(Qt.ApplicationState.ApplicationSuspended)
        self.expire(key)
        self.assertEqual([], self.msgs)
        self.w.status[key] = PR_PAID
        self.record.on_application_state(Qt.ApplicationState.ApplicationActive)
        self.assertEqual([], self.msgs)

    def test_w8b_away_then_back_unpaid_one_message(self):
        key, fut = self.tap()
        self.record.on_application_state(Qt.ApplicationState.ApplicationHidden)
        self.expire(key)
        self.assertEqual([], self.msgs)
        self.record.on_application_state(Qt.ApplicationState.ApplicationActive)
        self.assertEqual([(self.w, EXPIRED_MSG)], self.msgs)
        self.record.on_application_state(Qt.ApplicationState.ApplicationSuspended)
        self.record.on_application_state(Qt.ApplicationState.ApplicationActive)
        self.assertEqual(1, len(self.msgs))

    def test_w8c_inactive_counts_as_seen(self):
        # plan v1 D4: the message waits only while the app is not seen (Suspended, Hidden); Inactive (the shade, a
        # dialog over the app) is seen, as TxNotifier.seen — the message is shown at once (rule 6, mutation M11)
        key, fut = self.tap()
        self.record.on_application_state(Qt.ApplicationState.ApplicationInactive)
        self.expire(key)
        self.assertEqual([(self.w, EXPIRED_MSG)], self.msgs)

    def test_w9_complete_set_at_expiry_waits_then_paid(self):
        key, fut = self.tap()
        self.w.complete.add(key)
        self.expire(key)
        self.assertEqual([], self.msgs)
        self.assertEqual(5_000, self.record._entries[key].timer.interval())
        self.w.status[key] = PR_PAID
        self.expire(key, seconds=126)
        self.assertEqual([], self.msgs)
        self.assertNotIn(key, self.record._entries)

    def test_w9b_complete_set_wallet_stopped_no_more_checks(self):
        key, fut = self.tap()
        self.w.complete.add(key)
        self.w.taskgroup = None
        self.expire(key)
        self.assertEqual([], self.msgs)
        self.assertNotIn(key, self.record._entries)

    def test_w11_expired_window_open_shows_expired(self):
        win = Win()
        key, fut = self.tap(win)
        self.expire(key)
        self.assertEqual(('expired', 'Expired', False), self.window_state())
        self.assertEqual([], self.msgs)

    # --- a second attempt, a new link, a new window (W10, W17, W18, E1′)

    def test_w10_second_attempt_keeps_the_first_ones_outcome(self):
        win1 = Win()
        a, fut_a = self.tap(win1)
        win1.close()
        sip.delete(win1)
        other = StandInWallet(self.clock)
        self.details._wallet = SimpleNamespace(wallet=other, name='other')
        win2 = Win()
        b, fut_b = self.tap(win2)
        self.expire(a)
        self.assertEqual([(self.w, EXPIRED_MSG)], self.msgs)   # A's wallet, A's host
        self.assertEqual(('waiting', '', True), self.window_state())
        self.answer_error(fut_b)
        self.assertEqual(('error', 'no funds here', False), self.window_state())

    def test_w17_after_a_destroyed_window_a_new_link_starts_clean(self):
        win1 = Win()
        a, fut_a = self.tap(win1)
        sip.delete(win1)   # its destroyed: the state is reset at once
        self.assertEqual(('', '', False, None), self.window_state() + (self.details.withdrawWindow,))
        self.expire(a)
        self.assertEqual(1, len(self.msgs))
        self.details.fromResolvedPaymentIdentifier(SimpleNamespace(
            type=PaymentIdentifierType.LNURLW, lnurl='https://withdraw.example/w',
            lnurl_data=LNURL3Data('https://withdraw.example/cb2', '6b' * 32, 'voucher', 1, 500_000)))
        self.assertEqual(('', '', False, None), self.window_state() + (self.details.withdrawWindow,))

    def test_w17b_a_window_that_goes_late_leaves_the_next_ones_attempt(self):
        """BR-755: only the window attached now resets the state. The first window shows its error, a second one is opened
        and asks; the first goes after that. (Reset, the button of the second would be active again: a second invoice for
        the one link)"""
        win1 = Win()
        _, fut = self.tap(win1)
        self.answer_error(fut)
        win2 = Win()
        self.tap(win2)
        sip.delete(win1)
        pump()
        self.assertEqual(('waiting', '', True), self.window_state())
        self.assertIs(win2, self.details.withdrawWindow)

    def test_w18_a_gone_windows_outcome_leaves_the_waiting_one_busy(self):
        win1 = Win()
        a, fut_a = self.tap(win1)
        sip.delete(win1)
        win2 = Win()
        b, fut_b = self.tap(win2)
        self.answer_error(fut_a)
        self.assertEqual(('waiting', '', True), self.window_state())
        self.assertIs(win2, self.details.withdrawWindow)
        self.assertEqual([('lnurl_late', FAILED_MSG)], self.details.errors)

    def test_w18b_a_gone_windows_expiry_leaves_the_waiting_one_busy(self):
        win1 = Win()
        a, fut_a = self.tap(win1)
        sip.delete(win1)
        self.clock[0] = T0 + 60
        win2 = Win()
        b, fut_b = self.tap(win2)
        self.expire(a)
        self.assertEqual(('waiting', '', True), self.window_state())
        self.assertEqual([(self.w, EXPIRED_MSG)], self.msgs)

    def test_e1_a_new_link_over_a_waiting_window_closes_it(self):
        win1 = Win()
        a, fut_a = self.tap(win1)
        self.details.fromResolvedPaymentIdentifier(SimpleNamespace(
            type=PaymentIdentifierType.LNURLW, lnurl='https://withdraw.example/w',
            lnurl_data=LNURL3Data('https://other.example/cb', '6b' * 32, 'voucher', 1, 500_000)))
        self.assertEqual([win1], self.details.detached)
        self.assertEqual(('', '', False), self.window_state())
        win1.close()   # (what the dialog does on that signal)
        self.answer_error(fut_a)
        self.expire(a)
        # A's own site, though the new link is another service's (B-F4)
        self.assertEqual(([('lnurl_late', FAILED_MSG)], []), (self.details.errors, self.msgs))

    def test_e1c_a_tap_from_another_window_closes_the_open_one(self):
        win1 = Win()
        a, fut_a = self.tap(win1)
        self.answer_error(fut_a)   # A ends with an error: win1 free again, still open
        win2 = Win()
        b, fut_b = self.tap(win2)
        self.assertEqual([win1], self.details.detached)
        self.assertIs(win2, self.details.withdrawWindow)

    def test_a_second_tap_while_waiting_makes_nothing(self):
        win = Win()
        a, fut = self.tap(win)
        b, fut2 = self.tap(win)
        self.assertEqual((None, 1), (b, len(self.w.created)))

    # --- nothing started / no loop (W13, W14)

    def test_w13_no_loop_is_an_error_at_once(self):
        win = Win()
        key, fut = self.tap(win, schedule=RuntimeError('no event loop'))
        self.assertEqual(('error', 'no event loop', False), self.window_state())
        self.assertEqual(([], False), (self.details.errors, key in self.record._entries))

    def test_w13b_no_loop_classic_is_the_links_error(self):
        key, fut = self.tap(schedule=RuntimeError('no event loop'))
        self.assertEqual([('lnurl', 'no event loop')], self.details.errors)

    def test_w14_invoice_failure_in_the_window(self):
        self.w.fail_create = 'disk full'
        win = Win()
        key, fut = self.tap(win)
        self.assertEqual(('error', 'Failed to create payment request for withdrawal: disk full', False),
                         self.window_state())
        self.assertEqual(([], {}), (self.details.errors, self.record._entries))

    def test_w14b_invoice_failure_classic(self):
        self.w.fail_create = 'disk full'
        self.tap()
        self.assertEqual([('lnurl', 'Failed to create payment request for withdrawal: disk full')], self.details.errors)

    # --- review round 1: a payment still arriving at the expiry check (A-F2), another request paid (B-F2)

    def armed(self, key):
        entry = self.record._entries.get(key)
        return (entry.timer.isActive(), entry.timer.interval()) if entry is not None else 'ended'

    def test_w22_an_htlc_received_but_in_no_set_at_the_check_waits_then_paid(self):
        # the core keeps a received HTLC in its channel's unfulfilled_htlcs until it is irrevocably committed, and only
        # then puts it in a set (lnpeer's htlc switch): at the check it is in no set, and it may still be settled
        key, fut = self.tap()
        fut.set_result(None)
        pump()
        self.w.channels[b'chan'] = StandInChannel({7: bytes.fromhex(key)})
        self.expire(key)
        self.assertEqual([], self.msgs)
        self.assertEqual((True, 5_000), self.armed(key))   # checked again later
        self.paid(key)
        self.expire(key, seconds=126)
        self.assertEqual(([], 'ended'), (self.msgs, self.armed(key)))

    def test_w22b_another_payments_htlc_holds_nothing(self):
        key, fut = self.tap()
        self.w.channels[b'other'] = StandInChannel({3: bytes(32)})
        self.expire(key)
        self.assertEqual(([(self.w, EXPIRED_MSG)], 'ended'), (self.msgs, self.armed(key)))

    def test_w22d_an_htlc_in_a_closed_channel_holds_nothing(self):
        # a closed channel processes nothing more: its HTLC would hold the message for ever
        key, fut = self.tap()
        self.w.channels[b'closed'] = StandInChannel({4: bytes.fromhex(key)}, closed=True)
        self.expire(key)
        self.assertEqual(([(self.w, EXPIRED_MSG)], 'ended'), (self.msgs, self.armed(key)))

    def test_w22c_a_set_still_waiting_for_its_parts_waits_then_failed_says_expired(self):
        # the core moves an HTLC from unfulfilled_htlcs into a set still WAITING before it finds the set complete (the
        # two steps of its htlc switch): such a set may still be settled; once failed, the attempt has expired
        key, fut = self.tap()
        self.w.mpp[key] = RecvMPPResolution.WAITING
        self.expire(key)
        self.assertEqual(([], (True, 5_000)), (self.msgs, self.armed(key)))
        self.w.mpp[key] = RecvMPPResolution.FAILED
        self.expire(key, seconds=126)
        self.assertEqual(([(self.w, EXPIRED_MSG)], 'ended'), (self.msgs, self.armed(key)))

    def test_w22e_an_id_whose_add_was_dropped_does_not_end_the_read(self):
        # (reviewer A, round 2, R2) an id in unfulfilled_htlcs whose add the HTLC log no longer has is skipped: the read
        # goes on to this payment's HTLC after it in the same channel, which may still be settled
        key, fut = self.tap()
        fut.set_result(None)
        pump()
        chan = StandInChannel({8: bytes.fromhex(key)}, stale=(5,))
        self.w.channels[b'chan'] = chan
        self.assertEqual([5, 8], list(chan.unfulfilled_htlcs))   # the dropped one is read first
        self.expire(key)
        self.assertEqual(([], (True, 5_000)), (self.msgs, self.armed(key)))

    def test_w24_another_request_paid_leaves_the_window_waiting(self):
        # (reviewer B's check, F2) plan D4′: only the attempt's own payment closes its window
        win = Win()
        a, fut = self.tap(win)
        other = self.w.create_request(amount_sat=20_000, message='coffee', exp_delay=3600, address=None)
        self.paid(other)
        self.assertEqual(([], ('waiting', '', True)), (self.details.paid, self.window_state()))
        self.assertIs(win, self.details.withdrawWindow)


class RealClockWallet(StandInWallet):
    """the stand-in wallet whose statuses follow the real clock (time.time), for the record's own timer"""

    def get_invoice_status(self, req):
        if req.key in self.status:
            return self.status[req.key]
        return PR_EXPIRED if req.exp < time.time() else PR_UNPAID


class TestTheRecordsOwnTimer(unittest.TestCase):
    """W23 (review round 1, A-F3): the record's OWN timer delivers the expiry — the real record and slot on the real
    clock, a request whose invoice expires a moment after the tap (exp_delay of the request, the clock set back); no
    cell code calls the record's check"""
    new_details = TestTheRecord.new_details
    tap = TestTheRecord.tap

    @classmethod
    def setUpClass(cls):
        create_qcoreapplication(cls)

    def setUp(self):
        self.msgs = []
        LnurlWithdrawals.reset_for_tests()
        self.addCleanup(LnurlWithdrawals.reset_for_tests)
        self.record = LnurlWithdrawals(now=time.time, notify=lambda w, m: self.msgs.append((w, m)))
        LnurlWithdrawals._instance = self.record
        self.clock = [time.time() - 119.7]   # the request made at the tap (exp_delay 120) expires 0.3 s later
        self.w = RealClockWallet(self.clock)
        self.details = self.new_details(self.w)

    def test_w23_the_records_own_timer_says_expired_once(self):
        key, fut = self.tap()   # the classic call: no window, the closed-window route
        fut.set_result(None)    # the service accepted; it never pays
        t0 = time.monotonic()
        while time.monotonic() - t0 < 4:   # a hang guard only: the expiry and its margin are due well before
            QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
            time.sleep(0.02)
        self.assertEqual(([(self.w, EXPIRED_MSG)], False), (self.msgs, key in self.record._entries))


# --- W1: the GUI thread is free while the service answers late --------------------------------------------------------

_LOOP_AND_SERVER = r'''
import asyncio, json, os, sys, time
from types import SimpleNamespace
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import qInstallMessageHandler, QEventLoop
from PyQt6.QtGui import QGuiApplication, QFont
app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
said = []
qInstallMessageHandler(lambda kind, ctx, text: said.append(text))
from electrum import util, lnurl
from electrum.invoices import PR_PAID
from electrum.gui.qml.qerequestdetails import QERequestDetails
from electrum.gui.qml.qeapp import LnurlWithdrawals
from tests.qml.test_withdraw_wait import StandInWallet, lnurl_data, T0

loop, stopping, loop_thread = util.create_and_start_event_loop()
SERVER = {'asked': 0, 'answered': 0}
PENDING = []   # futures of the requests waiting for their answer (the held mode)
HOLD = [False]

async def _handle(reader, writer):
    await reader.readuntil(b'\r\n\r\n')
    SERVER['asked'] += 1
    if HOLD[0]:
        fut = loop.create_future()
        PENDING.append(fut)
        body = await fut
    else:
        await asyncio.sleep(2)   # the service answers 2 s after the request (W1)
        body = b'{"status":"OK"}'
    SERVER['answered'] += 1
    writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: %d\r\n\r\n'
                 % len(body) + body)
    await writer.drain()
    writer.close()

server = asyncio.run_coroutine_threadsafe(asyncio.start_server(_handle, '127.0.0.1', 0), loop).result()
PORT = server.sockets[0].getsockname()[1]
_real_gate = lnurl._is_url_safe_enough_for_lnurl
lnurl._is_url_safe_enough_for_lnurl = lambda url: url.startswith(('http://withdraw.example:%d/' % PORT, 'http://127.0.0.1:%d/' % PORT)) or _real_gate(url)
# upstream-490: the service's host is the callback's (QERequestDetails keeps the LNURL3Data itself, upstream #11384), so the
# callback names withdraw.example; the scene's stand-in of DNS sends its one request to the scene's server
CALLBACK = 'http://withdraw.example:%d/cb' % PORT
from electrum.gui.qml import qerequestdetails as _qrd
_real_callback = _qrd.request_lnurl_withdraw_callback
def _via_the_scene_server(*, callback_url, **kwargs):
    return _real_callback(callback_url=callback_url.replace('//withdraw.example:', '//127.0.0.1:', 1), **kwargs)
_qrd.request_lnurl_withdraw_callback = _via_the_scene_server

def answer(kind):
    body = {'ok': b'{"status":"OK"}', 'error': b'{"status":"ERROR","reason":"no funds here"}'}[kind]
    loop.call_soon_threadsafe(lambda: PENDING.pop(0).set_result(body))

def pump(ms=60):
    t0 = time.monotonic()
    while time.monotonic() - t0 < ms / 1000:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.003)

CLOCK = [T0]
MSGS = []
record = LnurlWithdrawals(now=lambda: CLOCK[0], notify=lambda w, m: MSGS.append(m))
LnurlWithdrawals._instance = record
WALLET = StandInWallet(CLOCK)
details = QERequestDetails()
details._wallet = SimpleNamespace(wallet=WALLET, name='w')
details._lnurlData = lnurl_data(callback=CALLBACK)
ERRORS = []
details.lnurlError.connect(lambda c, m: ERRORS.append([c, m]))
THREAD_WARNINGS = ('Timers cannot', 'Cannot create children', 'Timers can only be used with threads started with QThread')
def thread_warnings():
    return [x for x in said if any(w in x for w in THREAD_WARNINGS)]
'''

_W1 = _LOOP_AND_SERVER + r'''
from PyQt6.QtCore import QObject, pyqtProperty
class Win(QObject):
    @pyqtProperty(bool)
    def opened(self): return True
win = Win()
details.lnurlRequestWithdrawal(150000, win)   # on this (the GUI) thread
key = WALLET.created[-1]
at_return = {'answered': SERVER['answered'], 'busy': details.busy, 'state': details.withdrawState,
             'recorded': key in record._entries}
t0 = time.monotonic()
while SERVER['answered'] == 0 and time.monotonic() - t0 < 20:
    pump(50)
pump(300)
after = {'asked': SERVER['asked'], 'answered': SERVER['answered'], 'busy': details.busy, 'state': details.withdrawState,
         'accepted': key in record._entries and record._entries[key].answered}
print('JSON ' + json.dumps({'atReturn': at_return, 'after': after, 'errors': ERRORS, 'threadWarnings': thread_warnings()}),
      flush=True)
os._exit(0)
'''


def _subprocess(script, params=None, timeout=300):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', script, json.dumps(params or {})], capture_output=True, text=True,
                          env=env, cwd=ROOT, timeout=timeout)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-3000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    return out


class TestNotBlocking(unittest.TestCase):
    """W1 (brief item 2): the slot returns before the service answered — the server's own flag at the return"""

    @classmethod
    def setUpClass(cls):
        cls.out = _subprocess(_W1)
        print('W1', json.dumps(cls.out))

    def test_w1_the_slot_returned_before_the_answer(self):
        self.assertEqual({'answered': 0, 'busy': True, 'state': 'waiting', 'recorded': True}, self.out['atReturn'])

    def test_w1_the_answer_came_later_and_the_window_still_waits_for_the_payment(self):
        self.assertEqual({'asked': 1, 'answered': 1, 'busy': True, 'state': 'waiting', 'accepted': True},
                         self.out['after'])
        self.assertEqual([], self.out['errors'])

    def test_w1_no_qt_thread_warning(self):
        self.assertEqual([], self.out['threadWarnings'])


# --- the real window ---------------------------------------------------------------------------------------------------

_WINDOW = _LOOP_AND_SERVER + r'''
HOLD[0] = True
import tempfile
from PyQt6.QtCore import QObject, QUrl, QMetaObject, Qt, pyqtProperty, pyqtSignal, pyqtSlot, Q_ARG, Q_RETURN_ARG
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum import SimpleConfig
from electrum.lnurl import LNURL3Data
from electrum.payment_identifier import PaymentIdentifierType
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetypes import QEAmount

M3 = os.path.join(os.getcwd(), 'electrum', 'gui', 'qml', 'components_m3')
P = json.loads(sys.argv[1])

class Dummy(QObject):   # the module org.electrum, which the window's controls import
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

class Fx(QObject):
    quotesUpdated = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(bool, constant=True)
    def rateKnown(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return ''
    @pyqtSlot(str, result=str)
    @pyqtSlot(str, bool, result=str)
    def satoshiValue(self, t, plain=True): return ''

class Wallet(QObject):   # what the window reads of Daemon.currentWallet (shaped as QEWallet)
    balanceChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._can = QEAmount(amount_sat=P['can'])
    @pyqtProperty(QObject, notify=balanceChanged)
    def lightningCanReceive(self): return self._can
    @pyqtProperty(QObject, notify=balanceChanged)
    def lightningCanReceiveParts(self): return self._can
    def setFigures(self, x):
        self._can = QEAmount(amount_sat=x)
        self.balanceChanged.emit()

class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._fx, self._wallet = Fx(), Wallet()
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._wallet

config = SimpleConfig({'electrum_path': tempfile.mkdtemp(prefix='electrum-unittest-withdraw-wait-')})
config.BTC_AMOUNTS_DECIMAL_POINT = 0
QEConfig.instance = None
q = QEConfig(config)
details._lnurlData = lnurl_data(callback=CALLBACK)._replace(min_withdrawable_sat=P['min'], max_withdrawable_sat=P['max'])

engine = QQmlEngine()
ctx = engine.rootContext()
daemon = Daemon()
ctx.setContextProperty('Config', q)
ctx.setContextProperty('AppController', AppController())
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('FixedFont', 'PT Mono')
ctx.setContextProperty('RealDetails', details)
qml = ('import "%s"\nimport "%s"\n' % (QUrl.fromLocalFile(M3).toString(),
                                        QUrl.fromLocalFile(os.path.join(M3, 'controls')).toString()) + r"""
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
ApplicationWindow {
    id: app
    width: 360
    height: %HEIGHT%
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    property var wins: []
    function openWindow() {
        var c = Qt.createComponent(Qt.resolvedUrl('LnurlWithdrawDialog.qml'))
        if (c.status !== Component.Ready) { console.log('LNURL ' + c.errorString()); return -1 }
        var d = c.createObject(app, { requestDetails: RealDetails })
        d.open()
        wins = wins.concat([d])
        return wins.length - 1
    }
    function _all(item, pred, acc) {
        if (!item) return acc
        if (pred(item)) acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) _all(kids[i], pred, acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _all(item.contentItem, pred, acc)
        return acc
    }
    function _named(d, name) { return _all(d.contentItem, function(x) { return x.objectName === name }, [])[0] || null }
    function _field(d) {
        return _all(d.contentItem, function(x) { return x.btcfield !== undefined && x.textAsSats !== undefined }, [])[0]
    }
    function _receive(d) { return d.buttons[0] }
    function _close(d) {
        for (var i = 0; i < d.buttons.length; i++) if (d.buttons[i].objectName === 'withdrawClose') return d.buttons[i]
        return null
    }
    function read(i) {
        try { return _read(i) } catch (e) { return JSON.stringify({ exists: false, gone: '' + e }) }
    }
    function _read(i) {
        var d = wins[i]
        if (!d || !d.contentItem) return JSON.stringify({ exists: false })
        var line = _named(d, 'withdrawLine'), text = _named(d, 'withdrawLineText'), busy = _named(d, 'withdrawBusy')
        var f = _field(d), fl = d.contentItem
        var lt = line ? line.mapToItem(fl, 0, 0).y : null
        return JSON.stringify({ exists: true, opened: d.opened, visible: d.visible, receiveText: _receive(d).text,
            receive: _receive(d).enabled, close: _close(d) ? _close(d).enabled : null,
            closeText: _close(d) ? _close(d).text : null, busy: busy ? busy.visible : null,
            readOnly: f.btcfield.readOnly, sats: f.textAsSats.satsInt, line: line ? line.visible : null,
            lineText: text && line.visible ? text.text : null,
            overflow: fl.contentHeight > fl.height + 0.5,
            lineInView: line && line.visible ? (lt >= -0.5 && lt + line.height <= fl.height + 0.5) : null })
    }
    // review round 1 (B-F1, B-F3): where a real click on «Receive» lands, and the window's state at that moment
    function receiveCenter(i) {
        try {
            var d = wins[i]
            if (!d || !d.contentItem) return JSON.stringify({ exists: false })
            var b = _receive(d), p = b.mapToItem(null, b.width / 2, b.height / 2)
            return JSON.stringify({ exists: true, x: p.x, y: p.y, enabled: b.enabled, dialogOpened: d.opened,
                                    dialogVisible: d.visible })
        } catch (e) { return JSON.stringify({ exists: false, gone: '' + e }) }
    }
    function tap(i) { _receive(wins[i]).clicked(); return read(i) }   // read in the SAME call: no event in between
    function clickClose(i) { _close(wins[i]).clicked(); return read(i) }
}
""".replace('%HEIGHT%', str(P.get('height', 1600))))
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(M3, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)
pump(300)

def call(name, *args):
    qargs = [Q_ARG('QVariant', a) for a in args]
    r = QMetaObject.invokeMethod(w, name, Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'), *qargs)
    r = r.toVariant() if hasattr(r, 'toVariant') else r
    return json.loads(r) if isinstance(r, str) else r

def key_of(n):
    return WALLET.created[n]

def real_click(i):
    # a real press and release (QTest) at the centre of window i's «Receive»: what a finger does — it goes through the
    # button's `enabled`, unlike clicked()
    from PyQt6.QtTest import QTest
    from PyQt6.QtCore import QPoint
    c = call('receiveCenter', i)
    if c.get('exists'):
        QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(round(c['x']), round(c['y'])))
    return c

def _steps():
    out = []
    for step in P['steps']:
        op, arg = step[0], (step[1] if len(step) > 1 else None)
        if op == 'open':
            out.append(call('openWindow'))
            pump(400)
        elif op == 'read':
            out.append(call('read', arg))
        elif op == 'tap':
            out.append(call('tap', arg))
        elif op == 'close':
            out.append(call('clickClose', arg))
        elif op == 'pump':
            pump(arg)
            out.append(None)
        elif op == 'requests':   # until the server holds `arg` requests in all
            t0 = time.monotonic()
            while SERVER['asked'] < arg and time.monotonic() - t0 < 20:
                pump(50)
            out.append(SERVER['asked'])
        elif op == 'answer':
            answer(arg)
            t0 = time.monotonic()
            n = SERVER['answered']
            while SERVER['answered'] == n and time.monotonic() - t0 < 20:
                pump(50)
            pump(300)
            out.append(None)
        elif op == 'deleted':   # until window `arg` is gone (its deferred delete ran)
            t0 = time.monotonic()
            while (call('read', arg) or {}).get('exists') and time.monotonic() - t0 < 5:
                pump(50)
            out.append(call('read', arg))
        elif op == 'expire':
            CLOCK[0] = T0 + arg
            for k in list(record._entries):
                record._check(k)
            pump(400)
            out.append(None)
        elif op == 'paid':
            k = key_of(arg)
            WALLET.status[k] = PR_PAID
            record._hear_paid(WALLET, k, PR_PAID)
            details.on_event_request_status(WALLET, k, PR_PAID)
            pump(600)
            out.append(None)
        elif op == 'click':   # a real click on window `arg`'s «Receive»
            n0 = len(WALLET.created)
            c = real_click(arg)
            pump(30)
            out.append({'center': c, 'createdBefore': n0, 'createdAfter': len(WALLET.created), 'read': call('read', arg)})
        elif op == 'fade':   # window 0's attempt ends ('paid', or 'link': a new link over it, as PaymentFlow resolves it)
            # and the window closes; it is read in the same frame and 40 ms into its exit transition, then a real click on
            # its «Receive» and the slot as its button calls it (clicked()), both while it is still drawn
            if arg == 'paid':
                k = key_of(0)
                WALLET.status[k] = PR_PAID
                record._hear_paid(WALLET, k, PR_PAID)
                details.on_event_request_status(WALLET, k, PR_PAID)
            else:
                details.fromResolvedPaymentIdentifier(SimpleNamespace(type=PaymentIdentifierType.LNURLW, lnurl='https://withdraw.example/w',
                                                                      lnurl_data=LNURL3Data(
                    'https://other.example/cb', '6b' * 32, 'voucher', P['min'], P['max'])))
            same_frame = call('read', 0)
            pump(40)
            fading = call('read', 0)
            c = real_click(0)
            after_click = len(WALLET.created)
            call('tap', 0)
            after_call = len(WALLET.created)
            pump(700)
            out.append({'sameFrame': same_frame, 'fading': fading, 'center': c, 'createdAfterClick': after_click,
                        'createdAfterCall': after_call, 'final': call('read', 0)})
        elif op == 'ownfade':   # review round 2 (A-R1 = B-F6): the PERSON closes window 0 («Close»); in the same frame its
            # attempt ends ('paid', or 'link': a new link over it, as PaymentFlow resolves it) or nothing happens ('none');
            # it is read 40 ms into its exit transition, then a real click on its «Receive» and the slot as its button calls
            # it (clicked()), both while it is still drawn
            n0 = len(WALLET.created)
            closing = call('clickClose', 0)
            if arg == 'paid':
                k = key_of(0)
                WALLET.status[k] = PR_PAID
                record._hear_paid(WALLET, k, PR_PAID)
                details.on_event_request_status(WALLET, k, PR_PAID)
            elif arg == 'link':
                details.fromResolvedPaymentIdentifier(SimpleNamespace(type=PaymentIdentifierType.LNURLW, lnurl='https://withdraw.example/w',
                                                                      lnurl_data=LNURL3Data(
                    'https://other.example/cb', '6b' * 32, 'voucher', P['min'], P['max'])))
            pump(40)
            fading = call('read', 0)
            c = real_click(0)
            pump(30)
            after_click = len(WALLET.created)
            call('tap', 0)
            after_call = len(WALLET.created)
            pump(700)
            out.append({'closing': closing, 'fading': fading, 'center': c, 'createdBefore': n0,
                        'createdAfterClick': after_click, 'createdAfterCall': after_call, 'final': call('read', 0)})
        elif op == 'openclick':   # review round 2 (B-F5): a new window, a real click on its «Receive» `arg` ms after its
            # open() — while its enter transition runs
            i = call('openWindow')
            pump(arg)
            c = real_click(i)
            pump(30)
            out.append({'center': c, 'created': len(WALLET.created), 'read': call('read', i)})
        elif op == 'balance':
            daemon.currentWallet.setFigures(arg)
            pump(200)
            out.append(None)
        elif op == 'resolve':   # a new withdraw link (another service), then the scene's server again for its tap
            details.fromResolvedPaymentIdentifier(SimpleNamespace(type=PaymentIdentifierType.LNURLW, lnurl='https://withdraw.example/w',
                                                                      lnurl_data=LNURL3Data(
                'https://other.example/cb', '6b' * 32, 'voucher', P['min'], P['max'])))
            pump(600)
            details._lnurlData = lnurl_data(callback=CALLBACK)._replace(min_withdrawable_sat=P['min'],
                                                                        max_withdrawable_sat=P['max'])
            out.append(None)
    return out

try:
    out = _steps()
except Exception as e:   # (the loop thread would keep the process alive: say it and leave)
    import traceback
    print('JSON ' + json.dumps({'error': 'scene step failed: ' + traceback.format_exc()[-1500:]}), flush=True)
    os._exit(0)
errors_py = [x for x in said if 'Traceback' in x or 'TypeError' in x or 'ReferenceError' in x]
print('JSON ' + json.dumps({'steps': out, 'errors': ERRORS, 'msgs': MSGS, 'created': len(WALLET.created),
                            'entries': len(record._entries), 'busy': details.busy, 'qmlErrors': errors_py,
                            'threadWarnings': thread_warnings()}), flush=True)
os._exit(0)
'''


def window(steps, **p):
    params = dict({'min': 1000, 'max': 500_000, 'can': 1_000_000}, **p, steps=steps)
    out = _subprocess(_WINDOW, params)
    print('WINDOW', json.dumps(out))
    return out


class TestTheWindow(unittest.TestCase):
    """the real window (see the docblock)"""

    def assertClean(self, out):
        self.assertEqual(([], []), (out['qmlErrors'], out['threadWarnings']))

    def test_w15_same_frame_close_and_the_attempt_goes_on(self):
        out = window([['open'], ['read', 0], ['tap', 0], ['click', 0], ['requests', 1], ['close', 0], ['deleted', 0]])
        before, at_tap, second = out['steps'][1], out['steps'][2], out['steps'][3]
        self.assertEqual((True, True, False, False, None), (before['receive'], before['close'], before['readOnly'],
                                                            before['line'], before['lineText']))
        self.assertEqual({'receive': False, 'busy': True, 'readOnly': True, 'line': True, 'lineText': WAITING,
                          'close': True, 'sats': 500_000},
                         {k: at_tap[k] for k in ('receive', 'busy', 'readOnly', 'line', 'lineText', 'close', 'sats')})
        # the second tap, a real click on the shown button (B-F3): it is disabled, no second invoice
        self.assertEqual((True, True, False, 1, 1), (second['center']['exists'], second['center']['dialogOpened'],
                                                     second['read']['receive'], second['createdAfter'], out['created']))
        self.assertEqual(1, out['steps'][4])
        self.assertEqual(False, out['steps'][5]['opened'])                 # «Close» closes it
        self.assertEqual({'exists': False}, out['steps'][6])
        self.assertEqual((1, False, [], []), (out['entries'], out['busy'], out['errors'], out['msgs']))
        self.assertClean(out)

    def test_w15b_outcomes_after_the_window_is_deleted_exactly_once(self):
        out = window([['open'], ['tap', 0], ['requests', 1], ['close', 0], ['deleted', 0], ['answer', 'error'],
                      ['open'], ['tap', 1], ['requests', 2], ['close', 1], ['deleted', 1], ['expire', 121],
                      ['expire', 200]])
        self.assertEqual([['lnurl_late', FAILED_LATE_WINDOW]], out['errors'])
        self.assertEqual([EXPIRED_MSG_WINDOW], out['msgs'])
        self.assertEqual((0, False), (out['entries'], out['busy']))
        self.assertClean(out)

    def test_w11_expired_in_the_window_keeps_the_amount(self):
        out = window([['open'], ['tap', 0], ['requests', 1], ['answer', 'ok'], ['expire', 121], ['read', 0],
                      ['balance', 300_000], ['read', 0]])
        expired, after = out['steps'][5], out['steps'][7]
        self.assertEqual({'receive': False, 'busy': False, 'readOnly': True, 'lineText': 'Expired', 'sats': 500_000},
                         {k: expired[k] for k in ('receive', 'busy', 'readOnly', 'lineText', 'sats')})
        self.assertEqual((500_000, 'Expired', True), (after['sats'], after['lineText'], after['opened']))
        self.assertEqual([], out['msgs'])
        self.assertClean(out)

    def test_w12_error_in_the_window_then_paid_closes_it(self):
        out = window([['open'], ['tap', 0], ['requests', 1], ['answer', 'error'], ['read', 0], ['paid', 0], ['read', 0]])
        err, after = out['steps'][4], out['steps'][6]
        self.assertEqual({'receive': True, 'busy': False, 'readOnly': False, 'lineText': SERVER_ERROR},
                         {k: err[k] for k in ('receive', 'busy', 'readOnly', 'lineText')})
        self.assertTrue(after == {'exists': False} or after['opened'] is False, after)   # closed by itself
        self.assertEqual(([], []), (out['errors'], out['msgs']))
        self.assertClean(out)

    def test_e1_a_new_link_over_a_waiting_window_closes_it(self):
        out = window([['open'], ['tap', 0], ['requests', 1], ['resolve'], ['read', 0], ['answer', 'error'],
                      ['expire', 200]])
        a = out['steps'][4]
        self.assertTrue(a == {'exists': False} or a['opened'] is False, a)
        self.assertEqual([['lnurl_late', FAILED_LATE_WINDOW]], out['errors'])
        self.assertEqual([], out['msgs'])
        self.assertClean(out)

    def test_w17_a_new_link_after_an_expired_attempt_opens_enabled(self):
        out = window([['open'], ['tap', 0], ['requests', 1], ['close', 0], ['deleted', 0], ['expire', 121],
                      ['resolve'], ['open'], ['read', 1]])
        b = out['steps'][8]
        self.assertEqual({'receive': True, 'line': False, 'readOnly': False, 'busy': False},
                         {k: b[k] for k in ('receive', 'line', 'readOnly', 'busy')})
        self.assertEqual([EXPIRED_MSG_WINDOW], out['msgs'])
        self.assertClean(out)

    def test_w18_a_gone_windows_error_leaves_the_waiting_one_busy(self):
        out = window([['open'], ['tap', 0], ['requests', 1], ['close', 0], ['deleted', 0], ['open'], ['tap', 1],
                      ['requests', 2], ['answer', 'error'], ['read', 1]])
        b = out['steps'][9]
        self.assertEqual({'receive': False, 'busy': True, 'lineText': WAITING, 'readOnly': True},
                         {k: b[k] for k in ('receive', 'busy', 'lineText', 'readOnly')})
        self.assertEqual([['lnurl_late', FAILED_LATE_WINDOW]], out['errors'])
        self.assertClean(out)

    def test_w15c_the_line_is_brought_into_view(self):
        # 360 x 480, the «between» and «larger than your channels» notices shown: the content overflows the view
        out = window([['open'], ['read', 0], ['tap', 0], ['pump', 600], ['read', 0]],
                     height=480, can=200_000)
        before, after = out['steps'][1], out['steps'][4]
        self.assertEqual(True, before['overflow'])
        self.assertEqual((True, True), (after['line'], after['lineInView']))
        self.assertClean(out)

    # --- review round 1: the window fading out after its attempt ended (B-F1); «Receive» again after an error (B-F3)

    FADING = ('receive', 'busy', 'line', 'lineText', 'readOnly', 'sats')

    def assertFadingKeepsTheAttempt(self, f, out):
        # the state is produced: the window is in its exit transition (closed, still drawn) when read and clicked
        self.assertEqual((False, True, True, False, True), (f['fading']['opened'], f['fading']['visible'],
                                                            f['center']['exists'], f['center']['dialogOpened'],
                                                            f['center']['dialogVisible']))
        # one invoice in all (the tap's): neither the real click nor the slot as the button calls it makes another;
        # «Receive» disabled, and the line, the indicator and the amount as they were while it waited
        self.assertEqual({'createdAfterClick': 1, 'createdAfterCall': 1, 'receive': False, 'busy': True, 'line': True,
                          'lineText': WAITING, 'readOnly': True, 'sats': 500_000},
                         dict({k: f['fading'][k] for k in self.FADING},
                              createdAfterClick=f['createdAfterClick'], createdAfterCall=f['createdAfterCall']))
        self.assertEqual(({k: f['fading'][k] for k in self.FADING}, 1), ({k: f['sameFrame'][k] for k in self.FADING},
                                                                         out['created']))
        self.assertEqual({'exists': False}, f['final'])

    def test_w20_paid_a_real_click_while_the_window_fades_makes_no_second_invoice(self):
        out = window([['open'], ['tap', 0], ['requests', 1], ['fade', 'paid']])
        self.assertFadingKeepsTheAttempt(out['steps'][3], out)
        self.assertEqual(([], [], 0), (out['errors'], out['msgs'], out['entries']))
        self.assertClean(out)

    def test_w20b_a_new_link_a_real_click_on_the_fading_window_makes_no_invoice(self):
        # the line keeps the window's own site, withdraw.example, though the new link is other.example's
        out = window([['open'], ['tap', 0], ['requests', 1], ['fade', 'link']])
        self.assertFadingKeepsTheAttempt(out['steps'][3], out)
        self.assertEqual(([], [], 1), (out['errors'], out['msgs'], out['entries']))   # its attempt goes on
        self.assertClean(out)

    def test_w15d_receive_again_after_an_error_is_a_new_attempt(self):
        out = window([['open'], ['click', 0], ['requests', 1], ['answer', 'error'], ['read', 0], ['click', 0],
                      ['requests', 2]])
        first, err, again = out['steps'][1], out['steps'][4], out['steps'][5]
        self.assertEqual((0, 1), (first['createdBefore'], first['createdAfter']))   # a real click makes the invoice
        self.assertEqual({'receive': True, 'busy': False, 'lineText': SERVER_ERROR},
                         {k: err[k] for k in ('receive', 'busy', 'lineText')})
        self.assertEqual({'createdBefore': 1, 'createdAfter': 2, 'receive': False, 'busy': True, 'lineText': WAITING},
                         dict({k: again['read'][k] for k in ('receive', 'busy', 'lineText')},
                              createdBefore=again['createdBefore'], createdAfter=again['createdAfter']))
        self.assertEqual((2, 2, 1, [], []), (out['steps'][6], out['created'], out['entries'], out['errors'], out['msgs']))
        self.assertClean(out)

    # --- review round 2: a window the PERSON closed, fading (A-R1 = B-F6); a click in the enter transition (B-F5)

    def assertFadesAfterThePersonsClose(self, f):
        # the state is produced: «Close» closed it, and it is in its exit transition (closed, still drawn) when read and
        # clicked; it is gone once the transition ended
        self.assertEqual((False, False, True, True, False, True, {'exists': False}),
                         (f['closing']['opened'], f['fading']['opened'], f['fading']['visible'], f['center']['exists'],
                          f['center']['dialogOpened'], f['center']['dialogVisible'], f['final']))

    def fadingAfterTheClick(self, f, keys):
        return dict({k: f['fading'][k] for k in keys}, createdBefore=f['createdBefore'],
                    createdAfterClick=f['createdAfterClick'], createdAfterCall=f['createdAfterCall'])

    def test_w25_paid_in_the_frame_of_the_persons_close_no_second_invoice(self):
        # (reviewer A's probe, round 2) the person taps «Close» while the attempt waits, and its payment arrives in the
        # same frame: neither a real click nor the slot as the button calls it makes a second invoice on the used k1;
        # the window keeps what it showed while it waited
        out = window([['open'], ['tap', 0], ['requests', 1], ['ownfade', 'paid']])
        f = out['steps'][3]
        self.assertFadesAfterThePersonsClose(f)
        self.assertEqual({'createdBefore': 1, 'createdAfterClick': 1, 'createdAfterCall': 1, 'receive': False,
                          'busy': True, 'line': True, 'lineText': WAITING, 'readOnly': True, 'sats': 500_000},
                         self.fadingAfterTheClick(f, self.FADING))
        self.assertEqual((1, 0, [], []), (out['created'], out['entries'], out['errors'], out['msgs']))
        self.assertClean(out)

    def test_w25b_a_new_link_in_the_frame_of_the_persons_close_asks_nothing_for_the_old_window(self):
        # (reviewer A's probe, round 2) the same with a new link resolved in that frame: no request to the new service
        # for the old window's amount; the window's own attempt goes on
        out = window([['open'], ['tap', 0], ['requests', 1], ['ownfade', 'link']])
        f = out['steps'][3]
        self.assertFadesAfterThePersonsClose(f)
        self.assertEqual({'createdBefore': 1, 'createdAfterClick': 1, 'createdAfterCall': 1, 'receive': False,
                          'busy': True, 'line': True, 'lineText': WAITING, 'readOnly': True, 'sats': 500_000},
                         self.fadingAfterTheClick(f, self.FADING))
        self.assertEqual((1, 1, [], []), (out['created'], out['entries'], out['errors'], out['msgs']))
        self.assertClean(out)

    def test_w25c_an_idle_window_closed_by_the_person_starts_nothing(self):
        # (reviewer B's probe, round 2, F6) never tapped, «Close», then a click while it fades: no invoice
        out = window([['open'], ['ownfade', 'none']])
        f = out['steps'][1]
        self.assertFadesAfterThePersonsClose(f)
        self.assertEqual({'createdBefore': 0, 'createdAfterClick': 0, 'createdAfterCall': 0, 'receive': False,
                          'busy': False, 'line': False, 'readOnly': False, 'sats': 500_000},
                         self.fadingAfterTheClick(f, ('receive', 'busy', 'line', 'readOnly', 'sats')))
        self.assertEqual((0, 0, [], []), (out['created'], out['entries'], out['errors'], out['msgs']))
        self.assertClean(out)

    def test_w25d_a_window_showing_the_error_closed_by_the_person_starts_no_second_attempt(self):
        # (reviewer B's probe, round 2, F6) the service's error shown, «Close», then a click while it fades: no second
        # invoice; the line keeps the error
        out = window([['open'], ['click', 0], ['requests', 1], ['answer', 'error'], ['ownfade', 'none']])
        f = out['steps'][4]
        self.assertFadesAfterThePersonsClose(f)
        self.assertEqual({'createdBefore': 1, 'createdAfterClick': 1, 'createdAfterCall': 1, 'receive': False,
                          'busy': False, 'line': True, 'lineText': SERVER_ERROR},
                         self.fadingAfterTheClick(f, ('receive', 'busy', 'line', 'lineText')))
        self.assertEqual((1, 0, [], []), (out['created'], out['entries'], out['errors'], out['msgs']))
        self.assertClean(out)

    def check_click_while_opening(self, ms):
        # (reviewer B's check, round 2, F5) the slot refuses a CLOSING window only: a window still opening takes the click
        out = window([['openclick', ms]])
        s = out['steps'][0]
        # the state is produced: the window is drawn but not yet fully open when the click lands
        self.assertEqual((True, False, True), (s['center']['exists'], s['center']['dialogOpened'],
                                               s['center']['dialogVisible']), s)
        # the click is the action: one invoice, the window waits
        self.assertEqual((1, True, WAITING), (s['created'], s['read']['busy'], s['read']['lineText']), s)
        self.assertClean(out)

    def test_w26_a_real_click_early_in_the_enter_transition_starts_the_attempt(self):
        self.check_click_while_opening(40)

    def test_w26b_a_real_click_late_in_the_enter_transition_starts_the_attempt(self):
        self.check_click_while_opening(100)


# --- W16 / E2′: the keyboard rule ---------------------------------------------------------------------------------------

_KB_SCREEN = r'''
    QtObject {
        id: standInWallet
        signal balanceChanged()
        property QtObject lightningCanReceive: QtObject { property real satsInt: %CAN% }
        property QtObject lightningCanReceiveParts: QtObject { property real satsInt: %CAN% }
    }
    // a recording stand-in of QERequestDetails: the tap is logged with the amount it hands; it attaches the window and
    // waits, as the real slot does (so the window's line appears and is placed)
    QtObject {
        id: standInDetails
        property var lnurlData: ({ 'min_withdrawable_sat': 1000, 'max_withdrawable_sat': 500000,
                                   'domain': 'withdraw.example', 'service_host': 'withdraw.example',
                                   'default_description': 'voucher' })
        property bool busy: false
        property var withdrawWindow: null
        property string withdrawState: ''
        property string withdrawText: ''
        signal withdrawChanged()
        signal withdrawPaid(var window)
        signal withdrawDetached(var window)
        function lnurlRequestWithdrawal(sats, window) {
            app.log = app.log.concat([['withdraw', sats]])
            withdrawWindow = window
            withdrawState = 'waiting'
            busy = true
            withdrawChanged()
        }
    }
    LnurlWithdrawDialog { id: dialog; wallet: standInWallet; requestDetails: standInDetails; Component.onCompleted: open() }
    function _screenRoot() { return dialog.contentItem }
    function _field() {
        return _all(dialog.contentItem, function(x) { return x.btcfield !== undefined && x.textAsSats !== undefined }, [])[0]
    }
    function _reopen() {
        standInDetails.busy = false
        standInDetails.withdrawState = ''
        standInDetails.withdrawWindow = null
        dialog.contentItem.contentY = 0
    }
    function _ownY() { return dialog.contentItem.contentY }
    function _lineRead() {
        var fl = dialog.contentItem
        var line = _all(fl, function(x) { return x.objectName === 'withdrawLine' }, [])[0]
        var vb = Math.min(fl.height, _keyboardFreeZone.mapToItem(fl, 0, _keyboardFreeZone.height).y)
        var t = line.mapToItem(fl, 0, 0).y
        return { visible: line.visible, inView: t >= -0.5 && t + line.height <= vb + 0.5,
                 overflow: fl.contentHeight > fl.height + 0.5 }
    }
'''


KB_HEIGHT = 560   # dp: a short window (the zone above the keyboard is test_qml_keyboard_tap's FREE)


def _kb_run(gestures, can, height):
    from . import test_qml_keyboard_tap as kt
    import tempfile
    mark = '        r.log = app.log\n        return JSON.stringify(r)\n    }\n'
    scene = kt._SCENE
    assert scene.count(mark) >= 1, 'the gesture of test_qml_keyboard_tap changed'
    i = scene.rindex(mark)   # the tap gesture's own end (the last one in the scene)
    scene = scene[:i] + '        r.lineAfter = app._lineRead ? app._lineRead() : null\n' + scene[i:]
    # the window's own content position at the press and just before the lift (the gesture's `contentY` is the
    # button's Flickable: none, the buttons are in the dialog's footer)
    for old, new in (
            ('        if (g.focusOnPress)', '        r.ownYAtPress = app._ownY ? app._ownY() : null\n        if (g.focusOnPress)'),
            ('        r.contentYBeforeLift = fl ? fl.contentY : null\n',
             '        r.contentYBeforeLift = fl ? fl.contentY : null\n'
             '        r.ownYBeforeLift = app._ownY ? app._ownY() : null\n')):
        assert scene.count(old) == 1, old
        scene = scene.replace(old, new)
    text = (scene.replace('%SCREEN%', _KB_SCREEN.replace('%CAN%', str(can)))
            .replace('%WIDTH%', str(kt.WIDTH)).replace('%HEIGHT%', str(height)).replace('%FREE%', str(kt.FREE))
            .replace('%NAV%', str(kt.NAV)).replace('%STATUS%', str(kt.STATUS)))
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': 100, 'phone': 1.0, 'ru': [], 'gestures': gestures, 'max_sats': 0}
        proc = subprocess.run([sys.executable, '-c', kt._swipe_script(), kt.M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=600, cwd=ROOT)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    print('WITHDRAW-KEYBOARD', json.dumps(out['results']))
    return out['results']


class TestKeyboardTap(unittest.TestCase):
    """W16: with the keyboard open ONE tap on «Receive» is the action with the typed amount (0.0015 BTC = 150 000 sat),
    the button not moved; E2′: in a window whose content overflows (360 x KB_HEIGHT, the «between» and «larger» notices
    shown), nothing moves while the press is held, and the line is in view at the end"""

    @classmethod
    def setUpClass(cls):
        from . import test_qml_keyboard_tap as kt
        cls.r = _kb_run([kt.tap('Receive', '0.0015'), kt.tap('Receive', '0.0015', keyboard=False)],
                        can=200_000, height=KB_HEIGHT)

    def test_w16_one_tap_with_the_keyboard_open(self):
        r = self.r[0]
        self.assertEqual(([['withdraw', 150000]], 0, True), (r['log'], r['movedBy'], r['atPress']['held']), r)

    def test_w16_without_the_keyboard(self):
        r = self.r[1]
        self.assertEqual(([['withdraw', 150000]], 0, False), (r['log'], r['movedBy'], r['atPress']['held']), r)

    def test_e2_nothing_moves_while_held_and_the_line_ends_in_view(self):
        r = self.r[0]
        self.assertEqual((True, 0), (r['atPress']['held'], r['ownYBeforeLift'] - r['ownYAtPress']), r)   # still
        self.assertEqual({'visible': True, 'inView': True, 'overflow': True}, r['lineAfter'], r)
        self.assertEqual(KB_HEIGHT, r['zoneAfter'], r)   # the keyboard closed, the zone back at the window


# --- W19 / D10: a late error does not end the link in progress ----------------------------------------------------------

from . import test_qml_whats_new_scenes as _wn  # noqa: E402

assert _wn._WALLET.endswith('}\n')
_WALLET_LATE = _wn._WALLET[:-2] + r'''
    function withdrawError(code) { view.paymentFlow.requestDetails.lnurlError(code, 'no funds here'); return state() }
    // review round 1 (A-F1): the first withdrawal window, kept; closed as its onWithdrawDetached closes it
    property var firstDialog: null
    function keepFirst() { firstDialog = app.lastDialog; return state() }
    function closeFirst() { firstDialog.close(); return state() }
    function dialogs() {
        return JSON.stringify({ aOpened: firstDialog ? firstDialog.opened : null,
                                aVisible: firstDialog ? firstDialog.visible : null,
                                bOpened: app.lastDialog ? app.lastDialog.opened : null,
                                same: firstDialog === app.lastDialog })
    }
}
'''


class TestLateErrorKeepsTheLink(_wn._Scenes):
    """W19 (D10): the real PaymentFlow — an LNURL-pay link in progress; a withdrawal's late error ('lnurl_late') shows
    its message and leaves that link in progress; the link's own error ('lnurl') ends it. W21 (review round 1, A-F1): a
    withdrawal window that a new withdraw link closes (check-2 E1′) does not end the new link, whose window is open;
    W21b: nor does an earlier link's window closed while the new link still resolves"""

    def test_w21_a_window_closed_by_a_new_link_leaves_that_link_in_progress(self):
        r = self.play(_WALLET_LATE, [['q', ['open']], ['q', ['link', 'lightning:LNURL1WITHDRAWA']], ['q', ['withdraw']],
                                     ['settle', 0.3], ['q', ['keepFirst']],
                                     ['q', ['link', 'lightning:LNURL1WITHDRAWB']],   # B taken from outside
                                     ['q', ['closeFirst']],                          # B resolved: A closes itself
                                     ['q', ['withdraw']],                            # B's window opens
                                     ['settle', 0.6], ['q', ['state']], ['q', ['dialogs']]],
                      copy='wallet', keys=_wn.UPDATE)
        # A's close is over (its `closed` sent), B's window is open
        self.assertEqual({'aOpened': False, 'aVisible': False, 'bOpened': True, 'same': False}, r[10])
        # BR-256: B's link is in progress while its window is open — no red dot meanwhile
        self.assertEqual((True, False, 0), (r[9]['flag'], r[9]['badge'], r[9]['dotsDrawn']))

    def test_w21b_a_window_of_an_earlier_link_closed_while_a_new_link_resolves_leaves_it_in_progress(self):
        r = self.play(_WALLET_LATE, [['q', ['open']], ['q', ['link', 'lightning:LNURL1WITHDRAWA']], ['q', ['withdraw']],
                                     ['settle', 0.3], ['q', ['keepFirst']],
                                     ['q', ['link', 'lightning:LNURL1WITHDRAWB']],   # B taken, still resolving
                                     ['q', ['closeFirst']], ['settle', 0.6],         # A closed and its close over
                                     ['q', ['state']], ['q', ['dialogs']]],
                      copy='wallet', keys=_wn.UPDATE)
        self.assertEqual({'aOpened': False, 'aVisible': False, 'bOpened': False, 'same': True}, r[9])   # no B window
        self.assertEqual((True, False, 0), (r[8]['flag'], r[8]['badge'], r[8]['dotsDrawn']))

    def test_w19_late_error_keeps_the_link(self):
        # BR-676: the link in progress is one resolved and not yet opened (an LNURL-pay link would end when its page
        # stands, as an offer's)
        r = self.play(_WALLET_LATE, [['q', ['open']], ['q', ['link', 'lightning:LNURL1EXAMPLE']], ['resolved', None],
                                     ['q', ['state']], ['settle', 0.3], ['q', ['withdrawError', 'lnurl_late']],
                                     ['q', ['withdrawError', 'lnurl']]], copy='wallet', keys=_wn.UPDATE)
        self.assertEqual(True, r[3]['flag'])
        self.assertEqual((True, False), (r[5]['flag'], r[5]['badge']))   # still in progress after the late error
        self.assertEqual((False, True), (r[6]['flag'], r[6]['badge']))   # ended by its own error
