"""Platurum, track explain-money-a (BR-156, plan v2 D2 + re-check E1-E3, E6): ONE snapshot behind the four Lightning
figures of the pages (QEWallet.lightningBalance, lightningBalanceFrozen, lightningCanSend, lightningCanReceive, and the
Total through lightningBalance) and the "Right now" block of the explanation windows (QEWallet.explainMoney).

The REAL QEWallet over a MockLNWallet wallet with real channels (tests/explain_money_helpers.ChannelKit). Expected values
come from the unchanged core (num_sats_can_send / get_balance / num_sats_can_receive) read at the moment of the check, and
from hand arithmetic (the fee setting cell: lnutil.PaymentFeeBudget.reverse_from_total_amount computed by hand below).

- Q1  one compute serves the four figures and both windows; the totals of the maps are the figures' values.
- Q2  each of the five emits of QEWallet moves the snapshot BEFORE balanceChanged: a slot on the signal (same thread, as
      a QML binding re-evaluated at once) reads the new core value.
- Q3  an emit during a compute: the next read computes again.
- Q4  the three figures are computed under one hold of lnworker.lock.
- Q5  trampoline on (no gossip) without an event: the next read regroups; the queued useGossipChanged emits.
- Q6  the address freeze's balanceChanged (qeaddressdetails.py:123, no move of the snapshot): the figures equal the core.
- Q7  the fee settings change without an event: the next read and the window equal the core; the queued signal emits.
- Q8  a miss caused by the window writes the objects the page draws (Total included, E2): no getter called.
- Q9  an error in the label code or in the map code: the figures stay the core's.
- Q10 the generation counter loses no update across two threads.
- Q11 (E1) a binding re-entered during the writes, after a newer event: every object ends at the current snapshot.
- Q12 (review A, N3) the same, when the window's call made the miss: its map comes from the snapshot stored last.
- Q13 (review A, F4) an amount only the window needs (a channel out of the calculation) fails: the figures stay.
- Q14 (review A, F3) the fee floor alone changes, without an event: the next read follows the core.
- F1  (E6) the window's routing allowance follows the fee setting: the item's percent and the made-up example.
"""
import threading
from decimal import Decimal
from types import SimpleNamespace

from PyQt6.QtCore import QCoreApplication

from electrum import SimpleConfig
from electrum.lnchannel import ChannelState, PeerState
from electrum.gui.qml import qewallet as qewallet_module
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qewallet import QEWallet

from .. import ElectrumTestCase
from ..explain_money_helpers import ChannelKit
from .qt_util import create_qcoreapplication, delete_qobject


class _QEKit(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True
    WITH_QECONFIG = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.kit = ChannelKit(self)
        self.me = self.kit.me
        self.a = self.kit.chan(0, local_msat=640_000_000, remote_msat=360_000_000, peer_limit_msat=450_000_000,
                               reserve_sat=10_000)
        self.b = self.kit.chan(1, local_msat=236_500_480, remote_msat=163_499_520, reserve_sat=4_000)
        self.c = self.kit.chan(2, local_msat=312_000_000, remote_msat=208_000_000, peer_state=PeerState.DISCONNECTED)
        self.qeconfig = None
        if self.WITH_QECONFIG:
            saved = QEConfig.instance
            QEConfig.instance = None
            self.qeconfig = QEConfig(self.me.config)
            self.addCleanup(setattr, QEConfig, 'instance', saved)
            self.addCleanup(delete_qobject, self.qeconfig)
        self.qw = QEWallet(self.me.wallet)
        self.addCleanup(delete_qobject, self.qw)
        self.addCleanup(self.qw.unregister_callbacks)

    def core(self):
        return dict(ln=int(self.me.get_balance()), frozen=int(self.me.get_balance(frozen=True)),
                    send=int(self.me.num_sats_can_send()), recv=int(self.me.num_sats_can_receive()))

    def objects(self):
        """the four amount objects as the page holds them (no getter called)"""
        q = self.qw
        return dict(ln=q._lightningbalance.satsInt, frozen=q._lightningbalancefrozen.satsInt,
                    send=q._lightningcansend.satsInt, recv=q._lightningcanreceive.satsInt)

    def read_all(self):
        q = self.qw
        return dict(ln=q.lightningBalance.satsInt, frozen=q.lightningBalanceFrozen.satsInt,
                    send=q.lightningCanSend.satsInt, recv=q.lightningCanReceive.satsInt)

    def read_or_error(self):
        """read_all(), or the name of the error a getter raised (so that a failing getter is an assertion's value)"""
        try:
            return self.read_all()
        except Exception as e:
            return type(e).__name__


class TestOneSnapshot(_QEKit):

    async def test_q1_one_compute_for_all(self):
        figures = self.read_all()
        send = self.qw.explainMoney('canSend', [])
        ln = self.qw.explainMoney('lightning', [])
        self.assertEqual(1, self.qw._money_computes)
        self.assertEqual(self.core(), figures)
        self.assertEqual((figures['send'], figures['ln']), (send['total'], send['lightning']))
        self.assertEqual((figures['ln'], figures['frozen'], figures['send']), (ln['total'], ln['frozen'], ln['canSend']))
        self.assertEqual(1_188_500, figures['ln'])   # 640 000 + 236 500.480 + 312 000 (the offline one is in Lightning)
        # BR-163 (explain-money-b plan v2 §7 row 1): the "Can receive" window from the same snapshot, its total the
        # page's figure
        recv = self.qw.explainMoney('canReceive', [])
        self.assertEqual(('canReceive', figures['recv']), (recv['kind'], recv['total']))
        self.assertEqual(1, self.qw._money_computes)

    async def test_q2_every_emit_moves_the_snapshot_first(self):
        seen = []
        self.qw.balanceChanged.connect(lambda: seen.append(self.qw.lightningCanSend.satsInt))
        tx = SimpleNamespace(txid=lambda: '00' * 32)
        wallet = self.me.wallet
        sites = (
            ('new_transaction', lambda: QEWallet.on_event_new_transaction.__wrapped__(self.qw, wallet, tx)),
            ('removed_transaction', lambda: QEWallet.on_event_removed_transaction.__wrapped__(self.qw, wallet, tx)),
            ('wallet_updated', lambda: QEWallet.on_event_wallet_updated.__wrapped__(self.qw, wallet)),
            ('channel', lambda: QEWallet.on_event_channel(self.qw, wallet, self.a)),
            ('channels_updated', lambda: QEWallet.on_event_channels_updated(self.qw, wallet)),
        )
        frozen = False
        for name, emit in sites:
            with self.subTest(site=name):
                self.qw.lightningCanSend   # the snapshot is cached
                frozen = not frozen
                self.a.storage['frozen_for_sending'] = frozen   # the core changes, no event yet
                seen.clear()
                emit()
                self.assertEqual([int(self.me.num_sats_can_send())], seen)

    async def test_q3_emit_during_compute(self):
        original = self.me.lightning_breakdown

        def bumping():
            r = original()
            self.qw._balance_changed()   # an event arrives while the snapshot is being computed
            return r
        self.me.lightning_breakdown = bumping
        self.qw.lightningCanSend
        self.me.lightning_breakdown = original
        self.qw.lightningCanSend
        self.assertEqual(2, self.qw._money_computes)

    async def test_q4_one_hold_of_the_lock(self):
        lock = self.me.lock
        depth = {'n': 0}

        class Counting:
            def __enter__(self):
                lock.acquire()
                depth['n'] += 1

            def __exit__(self, *exc):
                depth['n'] -= 1
                lock.release()
        self.me.lock = Counting()
        at_call = []
        for name in ('lightning_breakdown', 'can_send_breakdown', 'can_receive_breakdown', 'explain_cards'):
            fn = getattr(self.me, name)
            setattr(self.me, name, lambda *a, fn=fn, name=name: (at_call.append((name, depth['n'])), fn(*a))[1])
        self.qw.lightningBalance
        # BR-163 (explain-money-b plan v2 §7 row 2): the receive breakdown and the cards in the same hold
        self.assertEqual([('lightning_breakdown', 1), ('can_send_breakdown', 1), ('can_receive_breakdown', 1),
                          ('explain_cards', 1)], at_call)

    async def test_q6_address_freeze_emit(self):
        before = self.read_all()
        self.qw.balanceChanged.emit()      # as qeaddressdetails.py:123 does (on-chain only)
        self.assertEqual(self.core(), self.read_all())
        self.assertEqual(before, self.read_all())

    async def test_q8_a_miss_from_the_window_updates_the_page(self):
        self.read_all()
        total_object = self.qw.totalBalance
        self.me.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 50_000   # a silent input: no event
        m = self.qw.explainMoney('canSend', [])
        self.assertEqual(self.core()['send'], m['total'])
        self.assertEqual(self.core(), self.objects())
        self.assertEqual(self.qw.confirmedBalance.satsInt + self.core()['ln'], total_object.satsInt)
        self.a.storage['frozen_for_sending'] = True
        self.me.network.channel_db = None                                # another silent input
        m = self.qw.explainMoney('lightning', [])
        self.assertEqual(self.core(), self.objects())
        self.assertEqual((self.core()['ln'], self.core()['frozen']), (m['total'], m['frozen']))

    async def test_q9_errors_never_reach_the_figures(self):
        def boom(*a, **kw):
            raise RuntimeError('explain')
        self.me._explain_reason = boom
        self.assertEqual(self.core(), self.read_all())
        self.assertEqual({'other'}, {r['reason'] for r in self.qw.explainMoney('canSend', [])['rows']})
        saved = qewallet_module.explain_can_send
        qewallet_module.explain_can_send = boom
        try:
            # without the block: the general part alone (no kind, no figure of the wallet), computed apart; the
            # example's allowance and total at the default fee by hand (TestFeeSettingInTheWindow)
            general = self.qw.explainMoney('canSend', [])
            self.assertEqual(['example', 'feeCutoff', 'feePercent', 'trampoline'], sorted(general))
            self.assertEqual(('1', '10', False, 4_950, 494_930),
                             (general['feePercent'], general['feeCutoff'], general['trampoline'],
                              general['example']['fee'], general['example']['total']))
        finally:
            qewallet_module.explain_can_send = saved
        saved = qewallet_module.explain_lightning
        qewallet_module.explain_lightning = boom
        try:
            self.assertEqual({}, self.qw.explainMoney('lightning', []))   # its general text has no figure
        finally:
            qewallet_module.explain_lightning = saved
        self.qw._balance_changed()
        self.assertEqual(self.core(), self.read_all())

    async def test_q10_the_counter_loses_nothing(self):
        start = next(self.qw._money_counter)

        def bump():
            for _ in range(10_000):
                self.qw._balance_changed()
        threads = [threading.Thread(target=bump) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(start + 20_001, next(self.qw._money_counter))

    async def test_q11_reentered_during_the_writes(self):
        fired = []

        def reenter():
            if fired:
                return
            fired.append(1)
            self.b.storage['frozen_for_sending'] = True   # a newer event ...
            self.qw._balance_changed()
            self.qw.lightningCanSend                       # ... and a binding re-evaluated in the middle of the writes
        self.qw._lightningbalance.valueChanged.connect(reenter)
        self.addCleanup(delete_qobject, self.qw._lightningbalance)   # (no parent: its signal would hold the cell)
        self.a.storage['frozen_for_sending'] = True
        self.qw._balance_changed()
        self.qw.lightningBalanceFrozen                     # the outer read: its writes started with Lightning
        self.assertEqual([1], fired)
        self.assertEqual(self.core(), self.objects())
        m = self.qw.explainMoney('canSend', [])
        self.assertEqual(self.core()['send'], m['total'])
        self.assertEqual(2, self.qw._money_computes)

    async def test_q12_the_window_reads_the_snapshot_stored_last(self):
        fired = []

        def reenter():
            if fired:
                return
            fired.append(1)
            self.b.storage['frozen_for_sending'] = True   # a newer event ...
            self.qw._balance_changed()
            self.qw.lightningCanSend                       # ... and a binding re-evaluated in the middle of the writes
        self.qw._lightningbalance.valueChanged.connect(reenter)
        self.addCleanup(delete_qobject, self.qw._lightningbalance)   # (no parent: its signal would hold the cell)
        self.a.storage['frozen_for_sending'] = True
        self.qw._balance_changed()
        m = self.qw.explainMoney('canSend', [])            # the window's call makes the miss; its writes start
        self.assertEqual([1], fired)
        self.assertEqual(self.core()['send'], m['total'])
        self.assertEqual(self.objects()['send'], m['total'])

    async def test_q13_an_amount_only_the_window_needs_fails(self):
        def boom(*a, **kw):
            raise RuntimeError('available_to_spend')
        opening = self.kit.chan(3, local_msat=150_000_000, remote_msat=50_000_000, state=ChannelState.OPENING)
        self.c.available_to_spend = boom      # offline: out of the calculation
        opening.available_to_spend = boom
        self.assertEqual(self.core(), self.read_or_error())
        m = self.qw.explainMoney('canSend', [])
        self.assertEqual(self.core()['send'], m.get('total'))
        rows = {r['id']: r for r in m['rows']}
        c, o = rows[self.c.channel_id.hex()], rows[opening.channel_id.hex()]
        # the rows are still drawn, by their side (the scene's inputs), without what they would give
        self.assertEqual(('not_counted', 'offline', 312_000, None), (c['right'], c['reason'], c['L'], c['N']))
        self.assertEqual(('not_counted', 'opening', 150_000, None), (o['right'], o['reason'], o['L'], o['N']))
        self.assertIsNone(m['next'])   # no "once back online": what the offline channel would give is not known

    async def test_q14_the_fee_floor_alone(self):
        self.me.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 0     # the allowance is then the floor alone
        first = self.read_all()
        self.assertEqual(self.core(), first)
        self.me.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = 2_000_000   # 10 sat -> 2 000 sat, no event
        now = self.read_all()
        self.assertEqual(self.core(), now)
        self.assertEqual(first['send'] - 1_990, now['send'])
        self.assertEqual(now['send'], self.qw.explainMoney('canSend', [])['total'])


class TestConfigInputs(_QEKit):
    WITH_QECONFIG = True

    def emitted(self, action):
        seen = []
        self.qw.balanceChanged.connect(lambda: seen.append(1))
        action()
        before = len(seen)
        QCoreApplication.sendPostedEvents()
        return before, len(seen)

    async def test_q5_trampoline_without_an_event(self):
        self.read_all()
        self.me.network.channel_db = None    # no gossip: trampoline; no peer here is a trampoline node
        self.me.is_trampoline_peer = lambda node_id: False
        self.assertEqual(self.core(), self.read_all())
        self.assertEqual(0, self.read_all()['send'])
        self.assertEqual((0, 1), self.emitted(self.qeconfig.useGossipChanged.emit))   # queued: after its handlers

    async def test_q7_fee_settings_without_an_event(self):
        first = self.read_all()
        self.me.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 50_000
        self.assertEqual(self.core(), self.read_all())
        self.assertLess(self.read_all()['send'], first['send'])
        self.assertEqual(self.core()['send'], self.qw.explainMoney('canSend', [])['total'])
        self.me.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 0
        self.me.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = 2_000_000
        self.assertEqual(self.core(), self.read_all())

        def setter():
            self.qeconfig.lightningPaymentFeeMaxMillionths = 20_000
        self.assertEqual((0, 1), self.emitted(setter))
        self.assertEqual(self.core(), self.read_all())


class TestStaleConfigInstance(ElectrumTestCase):
    """E3 (full run 2): a QEConfig.instance whose C++ object was deleted by an earlier test (test_qml_qeconfig.py
    leaves one behind) must not break the construction of a QEWallet (an order-dependent red of test_qml_send_max.py
    in the same shard)."""
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def test_a_deleted_instance(self):
        from PyQt6 import sip
        kit = ChannelKit(self)
        kit.chan(0, local_msat=300_000_000, remote_msat=100_000_000)
        saved = QEConfig.instance
        QEConfig.instance = None
        stale = QEConfig(kit.me.config)
        sip.delete(stale)
        self.addCleanup(setattr, QEConfig, 'instance', saved)
        qw = QEWallet(kit.me.wallet)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        self.assertIsNone(qw._money_config)
        self.assertEqual(int(kit.me.num_sats_can_send()), qw.lightningCanSend.satsInt)


class TestFeeSettingInTheWindow(_QEKit):
    """F1 (E6, the checker's mutation of literals): the item's percent and the made-up example follow the setting.
    The example sums 300 000 + 199 880 = 499 880 sat. reverse_from_total_amount by hand:
    1 %   : 499 880 000 - 499 880 000 * 10^6 // 1 010 000 = 4 949 307 msat -> 4 950 sat, total 494 930;
    0.5 % : 499 880 000 - 499 880 000 * 10^6 // 1 005 000 = 2 486 966 msat -> 2 487 sat, total 497 393."""

    async def test_default_and_half(self):
        m = self.qw.explainMoney('canSend', [])
        self.assertEqual(('1', '10', 4_950, 494_930, 715_700),
                         (m['feePercent'], m['feeCutoff'], m['example']['fee'], m['example']['total'], m['example']['ln']))
        self.me.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 5_000
        m = self.qw.explainMoney('canSend', [])
        self.assertEqual(('0.5', 2_487, 497_393), (m['feePercent'], m['example']['fee'], m['example']['total']))
        self.me.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 900_000   # above the core's clamp (25 %)
        self.assertEqual('25', self.qw.explainMoney('canSend', [])['feePercent'])

    async def test_the_general_part_alone_follows_the_setting(self):
        """fix round 1, own mutation (the error path's general part taken at the default fee: 0 red before this
        cell): when the block cannot be built, the item and the example the window still shows follow the user's
        setting too — at 0.5 % and a floor of 20 sat, the item's '0.5' / '20' and the example by hand above"""
        def boom(*a, **kw):
            raise RuntimeError('explain')
        self.me.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 5_000
        self.me.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = 20_000
        saved = qewallet_module.explain_can_send
        qewallet_module.explain_can_send = boom
        try:
            g = self.qw.explainMoney('canSend', [])
        finally:
            qewallet_module.explain_can_send = saved
        self.assertNotIn('kind', g)
        self.assertEqual(('0.5', '20', 2_487, 497_393),
                         (g['feePercent'], g['feeCutoff'], g['example']['fee'], g['example']['total']))


class TestWindowMaps(_QEKit):
    """the maps of the two windows on the 3-channel wallet (one offline): codes and amounts the window draws"""

    async def test_can_send_map(self):
        m = self.qw.explainMoney('canSend', [])
        rows = m['rows']
        self.assertEqual([self.a.channel_id.hex(), self.b.channel_id.hex(), self.c.channel_id.hex()],
                         [r['id'] for r in rows])
        self.assertEqual(['', '', 'not_counted'], [r['right'] for r in rows])
        self.assertEqual(['peer', 'bal', ''], [r['hold'] for r in rows])
        self.assertEqual('offline', rows[2]['reason'])
        self.assertEqual(sum(r['amount'] for r in rows[:2]) - m['fee'], m['total'])
        self.assertEqual('offline', m['next']['key'])
        self.c.peer_state = PeerState.GOOD
        self.assertEqual(int(self.me.num_sats_can_send()), m['next']['N'])
        self.c.peer_state = PeerState.DISCONNECTED
        self.assertEqual((3, 0, True, False), (m['channels'], m['backups'], m['anyOpen'], m['trampoline']))
        # the order of the opening is kept when the amounts change places
        self.b.storage['frozen_for_sending'] = True
        self.qw._balance_changed()
        again = self.qw.explainMoney('canSend', [r['id'] for r in rows])
        self.assertEqual([r['id'] for r in rows], [r['id'] for r in again['rows']])

    async def test_lightning_map(self):
        self.kit.add_backups(2)
        self.a.storage['frozen_for_sending'] = True
        self.qw._balance_changed()
        m = self.qw.explainMoney('lightning', [])
        self.assertEqual(self.core()['ln'], sum(r['amount'] for r in m['rows'] if r['right'] == ''))
        self.assertEqual(self.core()['frozen'], sum(r['amount'] for r in m['rows'] if r['reason'] == 'frozen'))
        self.assertEqual(640_000, m['frozen'])
        self.assertEqual(2, m['backups'])
