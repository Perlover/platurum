"""Platurum (BR-167, track hold-outgoing, plan v2 + edits E3-E10 of its check v2 and the coordinator's E3, E7): a
Lightning payment received to a request of a wallet is announced once, wherever the user is — qeapp.TxNotifier, the
one announcer of received money, hears the event 'request_status' on the asyncio thread.

Kinds of cells:
- behaviour, the notifier made by the product's factory start_tx_notifier (registered through the core's real
  util.register_callback; the event raised by util.trigger_callback), a stand-in wallet whose requests, Lightning status
  and received total the cell sets, the posts and the hand-overs to the app in front recorded; amounts in the app's
  grouped sat format (QEConfig on, as test_qml_bg_notify), the expected texts written by hand;
- behaviour on the REAL producer of the event: a MockLNWallet (tests/lnhelpers.py) with a real Lightning request, its
  real set_request_status, and a real received set read by the real get_payment_mpp_amount_msat (R15b);
- behaviour of the shown-page seam on the REAL PaymentHold (its Java side the recording FakeJava of test_payment_hold),
  read through the product's default PaymentHold.instance().shows (R3 on the real hold, R3b-R3d);
- behaviour through the app's real post, QEAppController._post_tx_notification over test_qml_tx_pair's stand-in app
  and recording shade (R8);
- a linter (it reads qeapp.py as text), labelled `linter`.

What only a device shows: the entry in the shade, the badge, the tap (the track's report, device runs D9-D12).
"""
import asyncio
import gc
import os
import time
import weakref

from PyQt6.QtCore import Qt

from electrum import SimpleConfig, util
from electrum.invoices import PR_PAID, PR_UNPAID
from electrum.gui.qml.qeapp import start_tx_notifier

from .. import ElectrumTestCase
from .qt_util import create_qcoreapplication
from .test_qml_bg_notify import nb

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SUSPENDED = Qt.ApplicationState.ApplicationSuspended
ACTIVE = Qt.ApplicationState.ApplicationActive
INACTIVE = Qt.ApplicationState.ApplicationInactive
KEY = '11' * 32
KEY2 = '22' * 32


def received(grouped):
    return 'Payment received: ' + nb(grouped) + ' sat'


class Req:
    def __init__(self, amount_msat, *, lightning=True):
        self.amount_msat = amount_msat
        self.lightning = lightning

    def is_lightning(self):
        return self.lightning

    def get_amount_msat(self):
        return self.amount_msat


class LNWorker:
    def __init__(self):
        self.status = {}  # payment hash -> RECEIVED status
        self.received = {}  # payment hash -> the received total, msat

    def get_payment_status(self, payment_hash, *, direction):
        return self.status.get(payment_hash, PR_UNPAID)

    def get_payment_mpp_amount_msat(self, payment_hash):
        return self.received.get(payment_hash)


class TheWallet:
    def __init__(self, config):
        self.config = config
        self.requests = {}
        self.lnworker = LNWorker()
        self.raises = False

    def get_request(self, key):
        if self.raises:
            raise RuntimeError('the db is gone')
        return self.requests.get(key)

    def request(self, key, *, asked_msat, received_msat, paid_over_lightning=True):
        self.requests[key] = Req(asked_msat)
        if paid_over_lightning:
            self.lnworker.status[bytes.fromhex(key)] = PR_PAID
        if received_msat is not None:
            self.lnworker.received[bytes.fromhex(key)] = received_msat


class _Case(ElectrumTestCase):
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        from electrum.gui.qml.qeconfig import QEConfig
        saved = QEConfig.instance
        self.addCleanup(setattr, QEConfig, 'instance', saved)
        QEConfig.instance = None
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        QEConfig(self.config)  # the grouped amounts of a QML process (BR-31) on, as the app sets them
        self.posts, self.fronts, self.post_times = [], [], []
        self.post_result = True
        self.shown = set()
        self.kept = []
        self.w = TheWallet(self.config)

    def notifier(self, *, android=True, state=SUSPENDED, spacing=0.05):
        """spacing None: the product's POST_SPACING"""
        def post(message):
            self.posts.append(message)
            self.post_times.append(time.monotonic())
            if isinstance(self.post_result, Exception):
                raise self.post_result
            return self.post_result
        n = start_tx_notifier(to_front=lambda wallet, message: self.fronts.append((wallet, message)),
                              post_background=post, is_android=lambda: android)
        n._shows = lambda wallet, key: (wallet, key) in self.shown
        if spacing is not None:
            n.POST_SPACING = spacing
        n.on_application_state(state)
        self.kept.append(n)  # the registry holds the notifier weakly: the cell keeps it
        gc.collect()
        self.addCleanup(util.unregister_callback, n.on_request_status)
        self.addCleanup(util.unregister_callback, n.on_new_transaction)
        return n

    def paid(self, key=KEY, wallet=None):
        util.trigger_callback('request_status', wallet or self.w, key, PR_PAID)

    async def ticks(self, seconds=0.3):
        await asyncio.sleep(seconds)


class TestAway(_Case):

    async def test_r1_away_one_post_with_the_amount(self):
        self.notifier()
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.paid()
        await self.ticks()
        self.assertEqual(([received('120')], []), (self.posts, self.fronts))

    async def test_r1b_the_apps_grouped_format(self):  # check v2, E5
        self.notifier()
        self.w.request(KEY, asked_msat=1_234_567_000, received_msat=1_234_567_000)
        self.paid()
        await self.ticks()
        self.assertEqual([received('1 234 567')], self.posts)

    async def test_r2_the_same_event_twice_one_post(self):
        self.notifier()
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.paid()
        self.paid()
        await self.ticks()
        self.assertEqual([received('120')], self.posts)

    async def test_r4_paid_on_chain_is_not_announced_here(self):
        self.notifier()
        self.w.request(KEY, asked_msat=120_000, received_msat=None, paid_over_lightning=False)
        self.paid()
        await self.ticks()
        self.assertEqual(([], []), (self.posts, self.fronts))

    async def test_r4_an_unknown_or_on_chain_request_or_another_status(self):
        self.notifier()
        self.paid()  # no such request
        self.w.requests[KEY2] = Req(120_000, lightning=False)
        self.w.lnworker.status[bytes.fromhex(KEY2)] = PR_PAID
        self.paid(KEY2)
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        util.trigger_callback('request_status', self.w, KEY, PR_UNPAID)
        await self.ticks()
        self.assertEqual(([], []), (self.posts, self.fronts))

    async def _r5(self, result):
        self.post_result = result
        self.notifier()
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.paid()
        await self.ticks()
        self.assertEqual([received('120')], self.posts)
        self.assertEqual([(self.w, received('120'))], self.fronts)

    async def test_r5_a_post_not_shown_goes_to_the_app_once(self):
        await self._r5(False)

    async def test_r5_a_failing_post_goes_to_the_app_once(self):
        await self._r5(RuntimeError('jnius'))

    async def test_r6_two_payments_at_once_two_posts_spaced(self):  # check v2, E6
        self.notifier(spacing=0.1)
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.w.request(KEY2, asked_msat=133_000, received_msat=133_000)
        self.paid(KEY)
        self.paid(KEY2)
        await self.ticks(0.6)
        self.assertEqual([received('120'), received('133')], self.posts)
        self.assertGreaterEqual(self.post_times[1] - self.post_times[0], 0.1)
        self.assertLess(self.post_times[1] - self.post_times[0], 5)  # within the ≤ 5 s of the addendum

    async def test_r6b_the_products_spacing_of_one_second(self):  # check v2, E6: 1 s; review B, N-4 (MB2)
        self.notifier(spacing=None)  # the product's POST_SPACING, not overridden
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.w.request(KEY2, asked_msat=133_000, received_msat=133_000)
        self.paid(KEY)
        self.paid(KEY2)
        await self.ticks(0.5)
        self.assertEqual([received('120')], self.posts)  # the second waits for its second
        await self.ticks(1.0)
        self.assertEqual([received('120'), received('133')], self.posts)
        self.assertGreaterEqual(self.post_times[1] - self.post_times[0], 1.0)

    async def test_r13b_a_lightning_post_after_a_transaction_post_keeps_the_spacing(self):  # E6; review A, F2
        n = self.notifier(spacing=0.4)
        n.take_back([(self.w, 'New transaction: received 1 sat')], 0)  # a transaction's message for the background
        await self.ticks(0.05)
        self.assertEqual(['New transaction: received 1 sat'], self.posts)
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.paid()
        await self.ticks(0.05)
        self.assertEqual(['New transaction: received 1 sat'], self.posts)  # not yet: 0.4 s after the transaction's
        await self.ticks(0.6)
        self.assertEqual(['New transaction: received 1 sat', received('120')], self.posts)
        self.assertGreaterEqual(self.post_times[1] - self.post_times[0], 0.4)

    async def test_r13_a_transaction_after_a_lightning_post_keeps_the_spacing(self):  # check v2, E6
        n = self.notifier(spacing=0.2)
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.paid()
        await self.ticks(0.05)
        self.assertEqual(1, len(self.posts))
        n.take_back([(self.w, 'New transaction: received 1 sat')], 0)  # a transaction's message for the background
        await self.ticks(0.1)
        self.assertEqual(1, len(self.posts))  # not yet: 0.2 s after the Lightning post
        await self.ticks(0.6)
        self.assertEqual([received('120'), 'New transaction: received 1 sat'], self.posts)
        self.assertGreaterEqual(self.post_times[1] - self.post_times[0], 0.2)

    async def test_r16_back_in_front_before_its_post_as_an_event_seen_in_front(self):
        for shown, fronts in ((True, []), (False, [received('133')])):
            with self.subTest(shown=shown):
                self.posts, self.fronts, self.shown = [], [], set()
                self.w = TheWallet(self.config)
                n = self.notifier(spacing=0.3)
                self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
                self.w.request(KEY2, asked_msat=133_000, received_msat=133_000)
                self.paid(KEY)
                self.paid(KEY2)
                await self.ticks(0.1)
                self.assertEqual([received('120')], self.posts)  # the second waits for its spacing
                n.on_application_state(ACTIVE)  # the user is back before it
                if shown:
                    self.shown.add((self.w, KEY2))
                await self.ticks(0.5)
                self.assertEqual([received('120')], self.posts)
                self.assertEqual(fronts, [message for _w, message in self.fronts])
                util.unregister_callback(n.on_request_status)

    async def test_r10_an_amountless_request_shows_what_was_received(self):  # check v2, E4 (M3)
        self.notifier()
        self.w.request(KEY, asked_msat=None, received_msat=125_000)
        self.paid()
        await self.ticks()
        self.assertEqual([received('125')], self.posts)

    async def test_r11_more_received_than_asked_shows_the_received(self):  # check v2, E4
        self.notifier()
        self.w.request(KEY, asked_msat=120_000, received_msat=125_000)
        self.paid()
        await self.ticks()
        self.assertEqual([received('125')], self.posts)

    async def test_r9_nothing_escapes_into_the_emitter(self):
        n = self.notifier()
        self.w.raises = True
        with self.assertLogs(level='WARNING') as logs:
            n.on_request_status(self.w, KEY, PR_PAID)  # no exception
            n.on_request_status(self.w, KEY, PR_PAID)
        self.assertEqual(1, sum('could not announce a received payment' in line for line in logs.output))

    async def test_r7_not_android_announces_nothing(self):
        self.notifier(android=False)
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.paid()
        await self.ticks()
        self.assertEqual(([], []), (self.posts, self.fronts))


class TestSeen(_Case):

    async def test_r3_in_front_off_the_page_once_through_the_app_then_never_again(self):  # the coordinator's E3
        n = self.notifier(state=ACTIVE)
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.paid()
        await self.ticks()
        self.assertEqual(([], [(self.w, received('120'))]), (self.posts, self.fronts))
        n.on_application_state(SUSPENDED)
        self.paid()
        await self.ticks()
        self.assertEqual(([], [(self.w, received('120'))]), (self.posts, self.fronts))

    async def test_r12_on_the_shown_page_nothing_more(self):  # the coordinator's E3
        self.notifier(state=ACTIVE)
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.shown.add((self.w, KEY))
        self.paid()
        await self.ticks()
        self.assertEqual(([], []), (self.posts, self.fronts))

    async def test_r14_inactive_counts_as_seen(self):  # the coordinator's E7
        self.notifier(state=INACTIVE)
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.paid()
        await self.ticks()
        self.assertEqual(([], [(self.w, received('120'))]), (self.posts, self.fronts))

    async def test_r14_the_transactions_front_rule_is_unchanged(self):
        n = self.notifier(state=INACTIVE)
        self.assertFalse(n.in_front)
        self.assertTrue(n.seen)

    async def test_r3_the_page_shown_by_the_real_hold(self):  # the seam: PaymentHold.shows
        from unittest import mock
        from electrum.gui.qml.qepaymenthold import PaymentHold
        from .test_payment_hold import FakeJava
        n = self.notifier(state=ACTIVE)
        n._shows = None  # the product's default: the hold of the app
        hold = PaymentHold(FakeJava(), post=lambda f: f(), start_ticking=lambda: None)
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.w.request(KEY2, asked_msat=133_000, received_msat=133_000)
        with mock.patch.object(PaymentHold, '_instance', hold):
            hold.hold(self.w, KEY, 0)  # the page of KEY shown
            self.paid(KEY)
            self.paid(KEY2)
            await self.ticks()
        self.assertEqual(([], [(self.w, received('133'))]), (self.posts, self.fronts))

    def real_hold(self, n):
        """the app's hold, real (the Java side the recording FakeJava of test_payment_hold), read by the notifier
        through the product's default seam (PaymentHold.instance().shows)"""
        from unittest import mock
        from electrum.gui.qml.qepaymenthold import PaymentHold
        from .test_payment_hold import FakeJava
        n._shows = None  # the product's default: the hold of the app
        java = FakeJava()
        hold = PaymentHold(java, post=lambda f: f(), start_ticking=lambda: None)
        patcher = mock.patch.object(PaymentHold, '_instance', hold)
        patcher.start()
        self.addCleanup(patcher.stop)
        return hold, java

    async def test_r3b_the_page_left_then_paid_in_front_once_to_the_app(self):  # review A, F1; review B, N-5 (MB1)
        hold, _java = self.real_hold(self.notifier(state=ACTIVE))
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        hold.hold(self.w, KEY, 0)  # the page of KEY shown
        hold.release(KEY)  # the page left: the user is on another screen of the app
        self.paid()
        await self.ticks()
        self.assertEqual(([], [(self.w, received('120'))]), (self.posts, self.fronts))

    async def test_r3c_the_end_of_the_hold_forgets_the_page(self):  # review A, F1 (the clear in _end)
        hold, java = self.real_hold(self.notifier(state=ACTIVE))
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        hold.hold(self.w, KEY, 0)
        hold.end('the app closes')
        self.assertEqual([('stop', 'the app closes')], java.stops())
        self.paid()
        await self.ticks()
        self.assertEqual(([], [(self.w, received('120'))]), (self.posts, self.fronts))

    async def test_r3d_a_request_closed_by_the_user_its_page_shown_again_nothing_more(self):  # review A, F1 (:610)
        hold, java = self.real_hold(self.notifier(state=ACTIVE))
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        hold.hold(self.w, KEY, 0)  # the page of KEY shown: the hold starts
        java.closed = True  # the user's Close in the notification
        hold.release(KEY)  # the page left; the Close is read first: KEY is closed by the user
        hold.hold(self.w, KEY, 0)  # the page of KEY shown again: no hold for it, but it is the page shown
        self.assertEqual(1, len(java.starts()))
        self.paid()
        await self.ticks()
        self.assertEqual(([], []), (self.posts, self.fronts))  # the page shows Paid


class TestTheRealProducer(_Case):
    """check v2, E10: a real MockLNWallet with a real Lightning request; the real set_request_status raises the event
    only on a change and only for an existing request"""

    async def test_r15_set_request_status_twice_one_post(self):
        self.notifier()
        lnworker = self.create_mock_lnwallet(name='carol')
        wallet = lnworker.wallet
        key = wallet.create_request(120, 'r15', 3600, None)
        self.assertTrue(wallet.get_request(key).is_lightning())
        lnworker.set_request_status(bytes.fromhex(key), PR_PAID)
        lnworker.set_request_status(bytes.fromhex(key), PR_PAID)
        await self.ticks()
        self.assertEqual([received('120')], self.posts)

    async def test_r15b_the_received_total_of_the_real_set(self):  # review B, N-2: the main source of the amount
        """the real lnworker's received set, filed as the HTLC switch files a final HTLC: under the payment hash and the
        payment secret the payer took from the invoice"""
        from electrum.bolt11 import decode_bolt11_invoice
        from electrum.lnutil import UpdateAddHtlc
        self.notifier()
        lnworker = self.create_mock_lnwallet(name='dave')
        wallet = lnworker.wallet
        key = wallet.create_request(120, 'r15b', 3600, None)  # 120 sat asked
        payment_hash = bytes.fromhex(key)
        secret = decode_bolt11_invoice(wallet.get_bolt11_invoice(wallet.get_request(key))).payment_secret
        for htlc_id, part_msat in enumerate((60_000, 65_000)):  # two parts, 5 sat more than asked
            lnworker.update_or_create_mpp_with_received_htlc(
                payment_key=(payment_hash + secret).hex(), channel_id=bytes(32),
                htlc=UpdateAddHtlc(amount_msat=part_msat, payment_hash=payment_hash, cltv_abs=500, htlc_id=htlc_id),
                unprocessed_onion_packet='00')
        lnworker.set_request_status(payment_hash, PR_PAID)
        await self.ticks()
        self.assertEqual([received('125')], self.posts)


class TestThePostOfTheApp(_Case):
    """R8 (plan v2 §10): the announcement goes through the app's real post (QEAppController._post_tx_notification over
    the stand-in app of test_qml_tx_pair), an entry of its own in the circle of the transactions' ids; the Android side
    is that file's recording shade"""

    async def test_r8_two_payments_away_two_entries_and_nothing_at_the_return(self):
        from .test_qml_tx_pair import App, Shade
        shade = Shade([1000.0])
        for p in shade.patches():
            p.start()
            self.addCleanup(p.stop)
        app = App()
        n = start_tx_notifier(to_front=lambda w, m: app.in_flight.append((w, m)),
                              post_background=app._post_tx_notification, is_android=lambda: True)
        app._tx_notifier = n
        n.POST_SPACING = 0.05
        self.kept.append(n)
        gc.collect()
        self.addCleanup(util.unregister_callback, n.on_request_status)
        self.addCleanup(util.unregister_callback, n.on_new_transaction)
        n.on_application_state(SUSPENDED)
        app._on_state_for_tx_notifications(SUSPENDED)
        self.w.request(KEY, asked_msat=120_000, received_msat=120_000)
        self.w.request(KEY2, asked_msat=133_000, received_msat=133_000)
        self.paid(KEY)
        self.paid(KEY2)
        await self.ticks()
        self.assertEqual([(100, received('120')), (101, received('133'))], shade.notify_calls)
        self.assertEqual({100: received('120'), 101: received('133')}, shade.entries)
        n.on_application_state(ACTIVE)  # the return: nothing more
        app._on_state_for_tx_notifications(ACTIVE)
        app.qt()
        await self.ticks()
        app.qt()
        self.assertEqual(([], []), (app.snackbars, app.waiting()))
        self.assertEqual(2, len(shade.notify_calls))


class TestLinter(ElectrumTestCase):

    def test_l_r1_the_factory_registers_the_event_once(self):
        """linter"""
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'qeapp.py'), encoding='utf-8') as f:
            src = f.read()
        factory = src[src.index('def start_tx_notifier('):]
        factory = factory[:factory.index('\n    return notifier\n')]
        self.assertEqual(1, factory.count("register_callback(notifier.on_request_status, ['request_status'])"))
        self.assertEqual(1, src.count('on_request_status, ['))
