"""Platurum (BR-141, track away-peers, plans v2-v4 + edits E1-E2 of the plan check v4): the decider that pauses the
Lightning peers of the loaded wallets while the app is away (electrum/gui/qml/qeawaypeers.py), its wiring in
QEAppController, the incoming-channel notifier's guard (qeapp.IncomingChannelNotifier, plan v4 D8''), and the Java side
(org.electrum.launch.AwayClock, its registration in LaunchMotion).

Kinds of cells:
- D, behaviour: AwayPeers with a recording stand-in for every wallet's Lightning worker, an away clock, the hold and
  `busy` the cell sets; tick() is called by the cell. The grace and the reasons are written here by hand from plan v1 D3
  and v2/v3 D1, never read from the module. One class (D15) runs the real tick scheduler of start_for_android_app on a
  real asyncio loop; one (D16) runs the real wiring of QEAppController under a stand-in QGuiApplication.
- K8, behaviour: the real notifier, registered through the core's real register_callback, fed by the wallet's real
  channel backup (BR-259), over a real channel and a real Peer of a real mock Lightning wallet, the core's real pause
  (LNWallet.pause_peers), with its controls: the 'channel' events are counted, the same close with the wallet not paused
  posts nothing either (no new channel), a NEW channel posts, also one of the kept Connect peer while paused.
- Review round 1: the real decider over a real mock Lightning wallet while its real pay_invoice waits for the chain tip
  (A1); the decider with a REAL PaymentHold in each of its phases, produced by the hold's own transitions (B-F1); the
  wiring's own list of the loaded wallets, read through a stand-in daemon (B-F2); the real scheduler with the real tick
  and grace, on a virtual clock that the scheduler's own sleeps advance (B-F3).
- L, linters (rule 3: they read product source as text): L1 AwayClock.java, L2 its registration in LaunchMotion.java,
  L3 the decider started on Android only.

What only a device shows: that Android stops our activities as AwayClock expects (the biometric prompt, the screen
off, a lock screen), the freeze, the payer's failure, the return (the track's report, runs DR1-DR7, DR6b).
"""
import asyncio
import gc
import os
import re
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import Qt

from electrum import util
from electrum.invoices import PR_PAID
from electrum.lnchannel import PeerState
from electrum.util import register_callback, unregister_callback

from electrum.gui.qml import qeapp, qeawaypeers
from electrum.gui.qml.qeapp import QEAppController, start_incoming_channel_notifier
from electrum.gui.qml.qeawaypeers import AndroidAwayClock, AwayPeers
from electrum.gui.qml.qepaymenthold import PaymentHold, Phase

from .. import ElectrumTestCase
from ..lnhelpers import PeerInTests, PutIntoOthersQueueTransport, prepare_chans_and_peers_in_graph, prepare_invoice
from .qt_util import create_qcoreapplication
from .test_payment_hold import FakeJava
from .test_qml_platurum_name import _GuiAppStandIn
from .test_qml_qechannellistmodel import _Case as _ChannelCase

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class FakeClock:
    def __init__(self):
        self.away = 0
        self.raises = None
        self.reads = 0

    def away_ms(self):
        self.reads += 1
        if self.raises is not None:
            raise self.raises
        return self.away


class FakeLNWorker:
    """a wallet's Lightning worker as AwayPeers sees it; records pause/resume into a shared log"""

    def __init__(self, name, log):
        self.name = name
        self.log = log
        self.lnpeermgr = SimpleNamespace(paused=False, stopping_soon=False)
        self.reason = None
        self.raises = set()
        self.channels = {}  # read by the real channels_busy (the scheduler's cell keeps the default `busy`)

    def why_peers_are_needed(self):
        return self.reason

    def pending_client_swaps(self):
        # read by a real hold's default swap read (qepaymenthold.swap_pending, track swap-wait, review round 1, A-F1):
        # no swap, as a real wallet without one; a missing method would be a failing read, which holds within a leave
        return 0, 0

    def pause_peers(self):
        if 'pause' in self.raises:
            raise RuntimeError('pause failed')
        self.log.append(('pause', self.name))
        self.lnpeermgr.paused = True
        return 1

    def resume_peers(self):
        if 'resume' in self.raises:
            raise RuntimeError('resume failed')
        self.log.append(('resume', self.name))
        self.lnpeermgr.paused = False


class _Decider(unittest.TestCase):

    def setUp(self):
        self.log = []
        self.clock = FakeClock()
        self.a = SimpleNamespace(lnworker=FakeLNWorker('a', self.log))
        self.b = SimpleNamespace(lnworker=FakeLNWorker('b', self.log))
        self.wallets = [self.a, self.b, SimpleNamespace(lnworker=None)]  # a wallet without Lightning too
        self.busy = set()
        self.hold = None
        self.ticking = []
        self.peers = AwayPeers(self.clock, get_wallets=lambda: list(self.wallets), post=lambda f: f(),
                               start_ticking=lambda: self.ticking.append(1), in_front=False,
                               busy=lambda w: w.lnworker.name in self.busy, hold=lambda: self.hold)

    def pauses(self):
        return [name for what, name in self.log if what == 'pause']

    def tick(self):
        try:
            self.peers.tick()
        except Exception as e:
            self.fail(f'the tick raised {e!r}')

    def back(self):
        try:
            self.peers.on_app_state(True)
        except Exception as e:
            self.fail(f'the return raised {e!r}')

    def resumes(self):
        return [name for what, name in self.log if what == 'resume']


class TestTheDecider(_Decider):

    def test_d1_below_the_grace_nothing_at_the_grace_every_wallet(self):
        self.clock.away = 1999
        self.peers.tick()
        self.assertEqual([], self.log)
        self.clock.away = 2000
        self.peers.tick()
        self.assertEqual([('pause', 'a'), ('pause', 'b')], self.log)

    def test_d2_a_held_request_pauses_nothing_its_end_pauses_on_the_next_tick(self):
        self.hold = SimpleNamespace(is_active=lambda: True)
        self.clock.away = 600_000
        self.peers.tick()
        self.assertEqual([], self.log)
        self.hold = SimpleNamespace(is_active=lambda: False)
        self.peers.tick()
        self.assertEqual(['a', 'b'], self.pauses())

    def test_d11_no_hold_instance(self):
        self.hold = None
        self.clock.away = 5000
        self.peers.tick()
        self.assertEqual(['a', 'b'], self.pauses())

    def test_d3_each_reason_keeps_the_wallet_until_cleared(self):
        self.clock.away = 5000
        for reason in ('a sent HTLC is unresolved', 'a payment is being sent', 'a channel is being opened', 'busy'):
            with self.subTest(reason=reason):
                self.log.clear()
                for w in (self.a, self.b):
                    w.lnworker.lnpeermgr.paused = False
                    if reason == 'busy':
                        self.busy.add(w.lnworker.name)
                    else:
                        w.lnworker.reason = reason
                self.peers.tick()
                self.assertEqual([], self.log)
                self.busy.clear()
                for w in (self.a, self.b):
                    w.lnworker.reason = None
                self.peers.tick()
                self.assertEqual(['a', 'b'], self.pauses())

    def test_d3b_each_wallet_on_its_own(self):
        self.clock.away = 5000
        self.a.lnworker.reason = 'a payment is being sent'
        self.peers.tick()
        self.assertEqual(['b'], self.pauses())
        self.a.lnworker.reason = None
        self.peers.tick()
        self.assertEqual(['b', 'a', 'b'], self.pauses())  # a now; b's repeat

    def test_d4_qt_active_alone_resumes_every_wallet(self):
        self.clock.away = 5000
        self.peers.tick()
        self.log.clear()
        self.peers.on_app_state(True)  # the Java clock still says away
        self.assertEqual(['a', 'b'], self.resumes())
        self.assertFalse(self.peers.wants_ticking())

    def test_d4_a_tick_under_way_at_the_return_pauses_nothing(self):
        # found by D15: the tick loop wakes after its sleep and ticks once more after the return; with the Java clock
        # still reading away (S1) that tick paused again, with no ticking left to resume
        self.clock.away = 5000
        self.peers.on_app_state(True)
        self.log.clear()
        self.peers.tick()
        self.assertEqual([], self.log)

    def test_d4_the_clock_alone_resumes_every_wallet(self):
        self.clock.away = 5000
        self.peers.tick()
        self.log.clear()
        self.clock.away = 0  # an activity of ours started; no Qt event yet
        self.peers.tick()
        self.assertEqual(['a', 'b'], self.resumes())

    def test_d5_a_wallet_loaded_while_away_is_paused_on_the_next_tick(self):
        self.clock.away = 5000
        self.peers.tick()
        c = SimpleNamespace(lnworker=FakeLNWorker('c', self.log))
        self.wallets.append(c)
        self.log.clear()
        self.peers.tick()
        self.assertEqual(['a', 'b', 'c'], self.pauses())
        self.assertTrue(c.lnworker.lnpeermgr.paused)

    def test_d6_the_clock_fails_or_does_not_know(self):
        for value in (RuntimeError('jnius'), -1):
            with self.subTest(value=value):
                if isinstance(value, Exception):
                    self.clock.raises = value
                else:
                    self.clock.raises, self.clock.away = None, value
                self.tick()
                self.assertEqual([], self.log)

    def test_d12_one_wallet_failing_does_not_keep_the_other(self):
        self.clock.away = 5000
        self.a.lnworker.raises = {'pause', 'resume'}
        self.tick()
        self.assertEqual(['b'], self.pauses())
        self.back()
        self.assertEqual(['b'], self.resumes())

    def test_d12_a_stopping_wallet_is_not_paused(self):
        self.clock.away = 5000
        self.a.lnworker.lnpeermgr.stopping_soon = True
        self.peers.tick()
        self.assertEqual(['b'], self.pauses())

    def test_d14_nothing_once_qt_quits(self):
        self.peers.on_closing()
        self.clock.away = 5000
        self.peers.tick()
        self.assertEqual([], self.log)
        self.assertFalse(self.peers.wants_ticking())

    def test_d9_a_job_thawing_the_app_away_does_not_resume(self):
        self.clock.away = 5000
        for _ in range(300):
            self.clock.away += 1000
            self.peers.tick()
        self.assertEqual([], self.resumes())
        self.assertEqual(300, self.pauses().count('a'))  # the first pause, then a repeat every tick

    def test_d10_not_in_front_at_construction_ticks_without_any_event(self):
        posted = []
        loop = SimpleNamespace(call_soon_threadsafe=lambda f: posted.append(f), create_task=mock.Mock())
        with mock.patch.object(AndroidAwayClock, 'for_android_app', classmethod(lambda cls: self.clock)), \
                mock.patch.object(AwayPeers, '_instance', None):
            AwayPeers.start_for_android_app(loop, get_wallets=lambda: [], in_front=False)
            self.assertEqual(1, len(posted))
            posted[0]()  # the posted start of the ticking
            self.assertEqual(1, loop.create_task.call_count)
            loop.create_task.reset_mock()
            posted.clear()
            AwayPeers.start_for_android_app(loop, get_wallets=lambda: [], in_front=True)
            self.assertEqual([], posted)

    def test_d13_the_java_class_looked_up_once_at_the_start(self):
        lookups = []

        def lookup(cls):
            lookups.append(1)
            return self.clock
        loop = SimpleNamespace(call_soon_threadsafe=lambda f: f(), create_task=mock.Mock())
        with mock.patch.object(AndroidAwayClock, 'for_android_app', classmethod(lookup)), \
                mock.patch.object(AwayPeers, '_instance', None):
            peers = AwayPeers.start_for_android_app(loop, get_wallets=lambda: [], in_front=False)
            for _ in range(5):
                peers.tick()
        self.assertEqual([1], lookups)
        self.assertEqual(5, self.clock.reads)


class TestTheDeciderWithARealHold(_Decider):
    """B-F1 (review round 1): the hold is a REAL PaymentHold with a recording stand-in for its Java side
    (test_payment_hold.FakeJava); the decider reads it through its default argument, PaymentHold.instance(). Each phase is
    produced by the hold's own transitions: a request page shown (holding), away for the hold's bound with a payment in
    flight (ending), the request paid (settling), the payment settled (idle)."""

    def test_bf1_each_phase_of_a_running_hold_pauses_nothing(self):
        java = FakeJava()
        now = [1000.0]
        in_flight = [True]  # the hold's own `busy`: a payment in flight, then settling
        hold = PaymentHold(java, post=lambda f: f(), start_ticking=lambda: None, clock=lambda: now[0],
                           wall=lambda: 1_800_000_000.0, busy=lambda w: in_flight[0])
        wallet = object()
        self.clock.away = 5000
        with mock.patch.object(PaymentHold, '_instance', hold):
            peers = AwayPeers(self.clock, get_wallets=lambda: list(self.wallets), post=lambda f: f(),
                              start_ticking=lambda: None, in_front=False, busy=lambda w: False)

            def pauses_in(phase):
                self.assertEqual(phase, hold._phase)
                self.log.clear()
                for w in (self.a, self.b):
                    w.lnworker.lnpeermgr.paused = False
                peers.tick()
                return self.pauses()
            hold.hold(wallet, 'k1', 0)
            with self.subTest(phase='holding'):
                self.assertEqual([], pauses_in(Phase.HOLDING))
            java.away = 600_000  # ten minutes away
            now[0] += 600
            hold.tick()
            with self.subTest(phase='ending'):
                self.assertEqual([], pauses_in(Phase.ENDING))
            hold.on_request_status(wallet, 'k1', PR_PAID)
            with self.subTest(phase='settling'):
                self.assertEqual([], pauses_in(Phase.SETTLING))
            in_flight[0] = False
            now[0] += 1
            hold.tick()
            with self.subTest(phase='idle'):
                self.assertEqual(['a', 'b'], pauses_in(Phase.IDLE))


class TestTheDeciderAndAPaymentStarting(ElectrumTestCase):
    """A1 (review round 1): the real decider ticks while the real pay_invoice of a real mock Lightning wallet waits for the
    chain tip, before its pay session exists (real graph, the peers' message loops and HTLC switches run; the server's
    height is two blocks ahead until the cell lets the headers arrive). The `busy` of the decider is its default, the real
    channels_busy."""

    async def test_a1_a_payment_waiting_for_the_chain_tip_is_not_cut(self):
        graph = prepare_chans_and_peers_in_graph(self)
        alice, bob = graph.workers['alice'], graph.workers['bob']
        bob_id = bob.node_keypair.pubkey

        async def quiet(coro):
            try:
                await coro
            except Exception:
                pass
        loops = [asyncio.ensure_future(quiet(c)) for p in graph.peers.values() for c in (p._message_loop(), p.htlc_switch())]
        height = alice.network.get_local_height()
        alice.network.get_server_height = lambda: height + 2
        clock = FakeClock()
        clock.away = 5000
        peers = AwayPeers(clock, get_wallets=lambda: [SimpleNamespace(lnworker=alice)], post=lambda f: f(),
                          start_ticking=lambda: None, in_front=False, hold=lambda: None)
        try:
            _lnaddr, invoice = prepare_invoice(bob)
            task = asyncio.ensure_future(alice.pay_invoice(invoice))
            for _ in range(500):  # a hang guard
                if alice.inflight_payments:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual({invoice.rhash}, alice.inflight_payments)
            self.assertEqual({}, alice._paysessions)  # the window: no pay session yet
            peers.tick()
            self.assertFalse(alice.lnpeermgr.paused)
            self.assertIn(bob_id, alice.lnpeermgr.peers)
            alice.network.blockchain()._height += 2  # the headers arrive
            success, _log = await asyncio.wait_for(task, 10)  # a hang guard
            self.assertTrue(success)
            for _ in range(500):  # a hang guard: the last revocations
                if not alice.get_payments_with_unresolved_sent_htlcs():
                    break
                await asyncio.sleep(0.01)
            peers.tick()
            self.assertTrue(alice.lnpeermgr.paused)  # nothing needs the peers any more
        finally:
            for t in loops:
                t.cancel()


class TestTheRealTickPeriod(ElectrumTestCase):
    """B-F3 (review round 1): the REAL scheduler of start_for_android_app with the real TICK_S and GRACE_MS. Time is
    virtual: each sleep the scheduler asks for advances it by its delay, and the away clock reads it (the app left at
    virtual zero). The expected moment comes from plan v1 D3: a grace of two seconds, a tick every second."""

    async def test_bf3_the_pause_lands_on_the_first_tick_past_the_grace(self):
        real_sleep = asyncio.sleep
        virtual = [0.0]
        delays = []

        async def sleep(delay, *args, **kwargs):
            delays.append(delay)
            virtual[0] += delay
            await real_sleep(0)

        class Clock:
            @staticmethod
            def away_ms():
                return int(virtual[0] * 1000)
        log = []
        wallet = SimpleNamespace(lnworker=FakeLNWorker('a', log))
        paused_at = []
        real_pause = wallet.lnworker.pause_peers

        def pause():
            paused_at.append(virtual[0])
            return real_pause()
        wallet.lnworker.pause_peers = pause
        loop = asyncio.get_running_loop()
        with mock.patch.object(AndroidAwayClock, 'for_android_app', classmethod(lambda cls: Clock())), \
                mock.patch.object(AwayPeers, '_instance', None), mock.patch.object(PaymentHold, '_instance', None):
            peers = AwayPeers.start_for_android_app(loop, get_wallets=lambda: [wallet], in_front=True)
            with mock.patch.object(qeawaypeers.asyncio, 'sleep', sleep):
                peers.on_app_state(False)
                for _ in range(2000):  # a hang guard (real time does not matter here)
                    if paused_at:
                        break
                    await real_sleep(0)
                peers.on_app_state(True)
                for _ in range(2000):
                    if not TestTheRealTickScheduler.tick_loops():
                        break
                    await real_sleep(0)
        self.assertEqual(2.0, paused_at[0])  # leave at 0; ticks at 1 (1000 ms, under the grace) and 2 (2000 ms)
        self.assertEqual([1, 1], delays[:2])


class TestTheRealTickScheduler(ElectrumTestCase):
    """D15: the REAL scheduler of start_for_android_app on a real asyncio loop. The waits are hang guards."""

    @staticmethod
    def tick_loops():
        return [t for t in asyncio.all_tasks() if getattr(t.get_coro(), '__qualname__', '') == 'AwayPeers._tick_loop']

    async def wait_for(self, condition):
        for _ in range(500):
            if condition():
                return
            await asyncio.sleep(0.01)

    async def test_d15_ticks_while_away_survives_a_failing_tick_and_ends_in_front(self):
        clock = FakeClock()
        clock.away = 5000
        failing = {'on': True}

        def is_active():
            if failing['on']:
                raise RuntimeError('the hold failed')  # the first ticks raise
            return False
        log = []
        wallet = SimpleNamespace(lnworker=FakeLNWorker('a', log))
        loop = asyncio.get_running_loop()
        with mock.patch.object(AndroidAwayClock, 'for_android_app', classmethod(lambda cls: clock)), \
                mock.patch.object(AwayPeers, 'TICK_S', 0.01), mock.patch.object(AwayPeers, '_instance', None), \
                mock.patch.object(qeawaypeers.PaymentHold, '_instance', SimpleNamespace(is_active=is_active)):
            peers = AwayPeers.start_for_android_app(loop, get_wallets=lambda: [wallet], in_front=True)
            await asyncio.sleep(0.05)
            self.assertEqual([], self.tick_loops())  # in front: no ticking
            peers.on_app_state(False)
            await self.wait_for(lambda: clock.reads >= 3)
            self.assertGreaterEqual(clock.reads, 3)
            self.assertEqual([], log)
            self.assertEqual(1, len(self.tick_loops()))  # the raising ticks did not end it
            failing['on'] = False
            await self.wait_for(lambda: wallet.lnworker.lnpeermgr.paused)
            self.assertEqual(('pause', 'a'), log[0])
            peers.on_app_state(True)
            await self.wait_for(lambda: not self.tick_loops())
            self.assertEqual([], self.tick_loops())
            self.assertIn(('resume', 'a'), log)
            self.assertFalse(wallet.lnworker.lnpeermgr.paused)


class TestTheWiring(unittest.TestCase):
    """D16: QEAppController._start_away_peers under a stand-in QGuiApplication: the state at the start, the signal
    applicationStateChanged followed, aboutToQuit connected"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def test_d16(self):
        started = []
        made = SimpleNamespace(states=[], closing=[])
        made.on_app_state = made.states.append
        made.on_closing = lambda: made.closing.append(True)

        def start(loop, *, get_wallets, in_front):
            started.append(in_front)
            return made
        stand_in = _GuiAppStandIn()
        stand_in.aboutToQuit = mock.Mock()
        class Controller:  # PyQt connects a bound method of an object it can reference weakly
            logger = mock.Mock()
        controller = Controller()
        controller._on_state_for_away_peers = types.MethodType(QEAppController._on_state_for_away_peers, controller)
        with mock.patch.object(qeapp, 'QGuiApplication', _GuiAppStandIn), \
                mock.patch.object(_GuiAppStandIn, 'the', stand_in), \
                mock.patch.object(_GuiAppStandIn, 'state', Qt.ApplicationState.ApplicationSuspended), \
                mock.patch.object(qeapp, 'get_asyncio_loop', return_value=SimpleNamespace()), \
                mock.patch.object(AwayPeers, 'start_for_android_app', side_effect=start):
            QEAppController._start_away_peers(controller)
        controller.logger.warning.assert_not_called()
        self.assertEqual([False], started)  # read from the application at the start
        self.addCleanup(setattr, _GuiAppStandIn, 'state', Qt.ApplicationState.ApplicationActive)
        _GuiAppStandIn.state = Qt.ApplicationState.ApplicationActive  # as Qt: stored before its signal (BR-160)
        stand_in.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)
        _GuiAppStandIn.state = Qt.ApplicationState.ApplicationInactive
        stand_in.applicationStateChanged.emit(Qt.ApplicationState.ApplicationInactive)
        self.assertEqual([True, False], made.states)
        stand_in.aboutToQuit.connect.assert_called_once_with(made.on_closing)

    def test_bf2_the_wirings_wallet_list_reaches_the_decider(self):
        """review round 1, B-F2: the REAL start_for_android_app (only the Java clock and the asyncio loop are stand-ins)
        gets the wiring's own list of the loaded wallets, read from a stand-in daemon; a tick away pauses the wallet the
        daemon has loaded"""
        log = []
        wallet = SimpleNamespace(lnworker=FakeLNWorker('loaded', log))
        daemon = SimpleNamespace(get_wallets=lambda: {'/wallets/loaded': wallet})
        clock = FakeClock()
        clock.away = 5000
        loop = SimpleNamespace(call_soon_threadsafe=lambda f: None, create_task=mock.Mock())
        stand_in = _GuiAppStandIn()
        stand_in.aboutToQuit = mock.Mock()

        class Controller:
            logger = mock.Mock()
            _away_peers = None
        controller = Controller()
        controller._on_state_for_away_peers = types.MethodType(QEAppController._on_state_for_away_peers, controller)
        with mock.patch.object(qeapp, 'QGuiApplication', _GuiAppStandIn), \
                mock.patch.object(_GuiAppStandIn, 'the', stand_in), \
                mock.patch.object(_GuiAppStandIn, 'state', Qt.ApplicationState.ApplicationSuspended), \
                mock.patch.object(qeapp, 'get_asyncio_loop', return_value=loop), \
                mock.patch.object(AndroidAwayClock, 'for_android_app', classmethod(lambda cls: clock)), \
                mock.patch.object(AwayPeers, '_instance', None), mock.patch.object(PaymentHold, '_instance', None), \
                mock.patch.object(qeapp.QEDaemon, 'instance', SimpleNamespace(daemon=daemon)):
            QEAppController._start_away_peers(controller)
            controller.logger.warning.assert_not_called()
            controller._away_peers.tick()
        self.assertEqual([('pause', 'loaded')], log)


class TestTheNotifierIsSilentForThePause(_ChannelCase):
    """K8 (plan v4 D8'', edit E1); BR-259 plan v2 Р-О: bob's wallet has a channel alice opened to it and a real Peer for
    alice; the app is away. The notifier now hears the wallet's real channel backup (QEChannelBackup over bob's wallet,
    places none), which tells it only about a NEW incoming channel (absent from the round before; the first round after
    the load is the baseline, edit E5 of the re-check): the pause's 'channel' events bring no new id, hence no post."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.inc = self.incoming()
        self.alice_id = self.alice_lw.node_keypair.pubkey
        self.peer = PeerInTests(self.bob_lw, self.alice_id,
                                PutIntoOthersQueueTransport(self.bob_lw.node_keypair, 'bob->alice'))
        self.peer.initialized.set_result(True)  # a live connection (pause_peers leaves one still connecting, A2)
        self.bob_lw.lnpeermgr._peers[self.alice_id] = self.peer
        self.inc.peer_state = PeerState.GOOD
        self.posts = []
        self.notifier = start_incoming_channel_notifier(lambda text: self.posts.append(text) or True)
        gc.collect()
        self.notifier.on_application_state(Qt.ApplicationState.ApplicationSuspended)
        self.events = []
        register_callback(self.count, ['channel'])
        from electrum.gui.qml.qechannelbackup import QEChannelBackup
        from electrum.gui.qml.qesaf import PlainDocuments
        self.backup = QEChannelBackup(self.wallet, documents=PlainDocuments(None), daemon_lookup=lambda: None,
                                      start=False)
        self.backup.debounce = 0.02
        self.backup.start()
        await self.rounds(1)  # the baseline: the existing incoming channel is not "new"

    def count(self, wallet, chan):
        self.events.append(chan.peer_state)

    async def asyncTearDown(self):
        self.backup.stop(join=3)
        unregister_callback(self.count)
        await super().asyncTearDown()

    async def rounds(self, n, timeout=10.0):
        """a hang guard: until the backup ran n rounds (and its last one ended)"""
        end = asyncio.get_event_loop().time() + timeout
        while self.backup.rounds_run < n and asyncio.get_event_loop().time() < end:
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.2)

    async def test_k8_the_pause_posts_nothing(self):
        before = self.backup.rounds_run
        self.bob_lw.pause_peers()
        await self.rounds(before + 1)
        self.assertGreaterEqual(len(self.events), 1)  # the close did send the event
        self.assertEqual({PeerState.DISCONNECTED}, set(self.events))
        self.assertGreater(self.backup.rounds_run, before)  # the backup did look
        self.assertEqual([], self.posts)

    async def test_k8_contrast_the_same_close_not_paused_posts_nothing_a_new_channel_does(self):
        self.assertFalse(self.bob_lw.lnpeermgr.paused)
        before = self.backup.rounds_run
        self.peer.close_and_cleanup()  # the same DISCONNECTED close, the wallet not paused (edit E1)
        await self.rounds(before + 1)
        self.assertEqual({PeerState.DISCONNECTED}, set(self.events))
        self.assertEqual(0, len(self.posts))  # no new channel: nothing to tell
        new = self.incoming()
        before = self.backup.rounds_run
        util.trigger_callback('channel', self.wallet, new)
        await self.rounds(before + 1)
        self.assertEqual(1, len(self.posts))

    async def test_k8_a_new_channel_of_the_kept_peer_posts_while_paused(self):
        self.bob_lw.incoming_channel_allowances.set(self.alice_id, True)  # Connect: alice is kept
        self.bob_lw.pause_peers()
        await asyncio.sleep(0.2)
        self.assertIn(self.alice_id, self.bob_lw.lnpeermgr.peers)
        self.assertTrue(self.bob_lw.lnpeermgr.paused)
        new = self.incoming()
        new.peer_state = PeerState.GOOD
        before = self.backup.rounds_run
        util.trigger_callback('channel', self.wallet, new)  # its channel, over the live connection
        await self.rounds(before + 1)
        self.assertEqual([PeerState.GOOD], self.events)
        self.assertEqual(1, len(self.posts))


class TestLinters(unittest.TestCase):
    JAVA = ('electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'launch')

    @staticmethod
    def block(code, start):
        i = code.index('{', start)
        depth = 0
        for j in range(i, len(code)):
            depth += {'{': 1, '}': -1}.get(code[j], 0)
            if depth == 0:
                return code[start:j + 1]
        raise AssertionError('unbalanced')

    def test_l1_away_clock(self):
        """linter: AwayClock.java — every entry catches Throwable, no activity class is filtered out, the counts are
        written under its lock, the screen is read where the count reaches zero and where the mark is read"""
        code = _read(*self.JAVA, 'AwayClock.java')
        self.assertNotIn('instanceof', code)
        for entry in ('public static long awayMillis() {', 'public void onActivityStarted(Activity activity) {',
                      'public void onActivityStopped(Activity activity) {'):
            body = self.block(code, code.index(entry))
            self.assertTrue(body.split('{', 1)[1].lstrip().startswith('try {'), entry)
            self.assertIn('catch (Throwable e)', body, entry)
        spans = [(m.start(), m.start() + len(self.block(code, m.start())))
                 for m in re.finditer(r'synchronized \(LOCK\) \{', code)]
        writes = list(re.finditer(r'(?<!static boolean )(?<!static long )'
                                  r'\b(started(\+\+|--)|leaves\+\+|everStarted = |asleepOnTop = |awaySince = )', code))
        self.assertEqual(sorted(['started++', 'everStarted = ', 'asleepOnTop = ',  # a start
                                 'started--', 'leaves++', 'awaySince = ', 'asleepOnTop = ',  # a stop
                                 'asleepOnTop = ', 'awaySince = ']),  # the mark cleared in awayMillis
                         sorted(m.group(0) for m in writes))
        for m in writes:
            self.assertTrue(any(a <= m.start() < b for a, b in spans), m.group(0))
        stopped = self.block(code, code.index('public void onActivityStopped(Activity activity) {'))
        zero = self.block(stopped, stopped.index('if (started == 0) {'))
        self.assertIn('asleepOnTop = !screenOn();', zero)
        # BR-778: QEBiometrics asks whether the app was left under its prompt; an activity made anew for a rotation is no leave
        self.assertRegex(zero, r'if \(!activity\.isChangingConfigurations\(\)\)[^\n]*\n\s+leaves\+\+;')
        self.assertIn('return leaves;', self.block(code, code.index('public static int leaves() {')))
        away = self.block(code, code.index('public static long awayMillis() {'))
        mark = self.block(away, away.index('if (asleepOnTop) {'))
        self.assertIn('if (!screenOn())', mark)
        self.assertIn('asleepOnTop = false;', mark)
        self.assertIn('awaySince = SystemClock.elapsedRealtime();', mark)
        self.assertIn('return pm == null || pm.isInteractive();', code)

    def test_l2_launch_motion_registers_the_clock_in_its_own_try(self):
        """linter: LaunchMotion.java onCreate"""
        code = _read(*self.JAVA, 'LaunchMotion.java')
        on_create = self.block(code, code.index('public boolean onCreate() {'))
        reg = 'registerActivityLifecycleCallbacks(\n                    new AwayClock(getContext()));'
        self.assertEqual(1, on_create.count(reg))
        tries = [self.block(on_create, m.start()) for m in re.finditer(r'try \{', on_create)]
        own = [t for t in tries if 'new AwayClock(' in t]
        self.assertEqual(1, len(own))
        self.assertEqual(1, own[0].count('registerActivityLifecycleCallbacks('))
        tail = on_create[on_create.index(own[0]) + len(own[0]):]
        self.assertTrue(tail.lstrip().startswith('catch (Throwable e)'))

    def test_l3_started_on_android_only(self):
        """linter: qeapp.py QEAppController.__init__"""
        code = _read('electrum', 'gui', 'qml', 'qeapp.py')
        self.assertEqual(1, code.count('self._start_away_peers()'))
        self.assertIn('        self._away_peers = None\n        if self.isAndroid():\n            self._start_away_peers()\n',
                      code)
