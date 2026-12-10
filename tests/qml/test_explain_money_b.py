"""Platurum, track explain-money-b (BR-163, plan v2 §3, §5 + re-check R5): the "Can receive" figure and the channel
page's rows read the SAME money snapshot as their explanation windows.

The REAL QEWallet and QEChannelDetails over a MockLNWallet wallet with real channels (tests/explain_money_helpers.
ChannelKit). Expected values come from the unchanged core (num_sats_can_receive, the channel's own available_to_spend)
read at the moment of the check, and from literals written from part A's plan v2 D4 (the map keys).

- R1  one compute serves the receive figure and its window; the window's total is the page's figure.
- R2  a miss caused by the receive window writes the object the page draws (no getter called).
- T1  the channel page's "Can send" / "Can receive" figures == their windows' totals, also after a change without an
      event (both keep the old snapshot), and both follow the event.
- T1b (re-check R5) a silent change + a key move by the fee setting: the window sees it at once, the row (as a binding:
      what it read at its last walletStatusChanged) still the old status — the gap exists; after the posted events the
      row and the window say the same.
- T2  walletStatusChanged fires on the channel's channelChanged and on the wallet's balanceChanged.
- X1  the cards fail: the figures stay the core's, the window has no card, the row keeps its amount.
- X2  a QEChannelDetails without a wallet, then with one, then without: no status, no stray signal.
- M1  (plan v2 E6) the default maps of "Can send" and "Lightning" keep part A's keys (and in trampoline mode).
Review round 1:
- BK  (review A finding 3, review B finding 4) a channel backup's map: "Local balance" says 'backup', no send / receive
      status (design-v2 4.4 table, row 1; plan v2 D7).
- EA  (review A finding 4, review B finding 2) the REAL QEWallet.explainAmount (the scenes use a copy in their
      FakeWallet): the msat kept (O1, design-v2 5.4: 236 500.480 sat), one object for every call, an amount above 2^31
      msat whole, and the slot declared with a 64-bit integer (what QML passes it; the 8 000 000 sat channel of review
      B's p8 has 5 000 000 123 msat on its side).
"""
from PyQt6.QtCore import QCoreApplication

from electrum.lnchannel import PeerState
from electrum.lnutil import LOCAL, REMOTE
from electrum.gui.qml import qewallet as qewallet_module
from electrum.gui.qml.qechanneldetails import QEChannelDetails
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qewallet import QEWallet

from .. import ElectrumTestCase
from ..explain_money_helpers import ChannelKit
from .qt_util import create_qcoreapplication, delete_qobject

SAT = 1000


class _Kit(ElectrumTestCase):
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
        self.a = self.kit.chan(0, local_msat=640_000 * SAT, remote_msat=360_000 * SAT, peer_limit_msat=450_000 * SAT,
                               reserve_sat=10_000, recv_reserve_sat=10_000)
        self.b = self.kit.chan(1, local_msat=236_500_480, remote_msat=163_499_520, reserve_sat=4_000,
                               recv_reserve_sat=4_000)
        self.c = self.kit.chan(2, local_msat=312_000 * SAT, remote_msat=208_000 * SAT, peer_state=PeerState.DISCONNECTED)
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

    def details(self, chan):
        ds = QEChannelDetails()
        ds.wallet = self.qw
        ds.channelid = chan.channel_id.hex()
        self.addCleanup(delete_qobject, ds)
        self.addCleanup(ds.unregister_callbacks)
        return ds

    def window(self, chan):
        return self.qw.explainChannel(chan.channel_id.hex())


class TestReceiveFigure(_Kit):

    async def test_r1_one_snapshot(self):
        figure = self.qw.lightningCanReceive.satsInt
        m = self.qw.explainMoney('canReceive', [])
        self.assertEqual(1, self.qw._money_computes)
        self.assertEqual(int(self.me.num_sats_can_receive()), figure)
        self.assertEqual(350_000, figure)    # by hand: alice's node side 360 000 less our reserve 10 000
        self.assertEqual(('canReceive', figure), (m['kind'], m['total']))
        largest = [r for r in m['rows'] if r['largest']]
        self.assertEqual([(self.a.channel_id.hex(), figure)], [(r['id'], r['amount']) for r in largest])

    async def test_r1_the_lightning_window_link_one_snapshot(self):
        # BR-273 (amounts-tile plan v1 D4, S6): the "Lightning" window's map carries the «Can receive» figure of its link
        # from the SAME snapshot as the "Can receive" window's total and the page's figure
        ln = self.qw.explainMoney('lightning', [])
        recv = self.qw.explainMoney('canReceive', [])
        self.assertEqual(1, self.qw._money_computes)
        # BR-540 (receive-parts-ui D1): the link shows M, `canReceiveOne` is X — by hand: alice 360 000 less our reserve
        # 10 000 = 350 000 (X, as test_r1); bob 163 499 520 msat less 4 000 = 159 499 sat; carol offline, not counted;
        # M = max(350 000, 78 x 509 499 // 100) = 397 409
        self.assertEqual((397_409, 350_000), (ln['canReceive'], ln['canReceiveOne']))
        # both of the page's figures from the same snapshot
        self.assertEqual((ln['canReceive'], ln['canReceiveOne']),
                         (self.qw.lightningCanReceiveParts.satsInt, recv['total']))
        self.assertEqual(recv['total'], self.qw.lightningCanReceive.satsInt)

    async def test_r2_a_miss_from_the_window_writes_the_page(self):
        held = self.qw.lightningCanReceive
        self.assertEqual(350_000, held.satsInt)
        self.a.storage['frozen_for_receiving'] = True                   # silent: no event ...
        self.me.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 50_000    # ... and the key moves without one
        m = self.qw.explainMoney('canReceive', [])
        self.assertEqual(int(self.me.num_sats_can_receive()), m['total'])
        self.assertEqual(159_499, m['total'])   # bob now: 163 499.520 - 4 000
        self.assertEqual(m['total'], self.qw._lightningcanreceive.satsInt)
        self.assertIs(held, self.qw._lightningcanreceive)


class TestChannelPage(_Kit):

    async def test_t1_the_row_and_its_window_one_snapshot(self):
        ds = self.details(self.a)
        for side, shown, subject in (('send', lambda: ds.canSendShown, LOCAL), ('recv', lambda: ds.canReceiveShown,
                                                                                 REMOTE)):
            w = self.window(self.a)[side]
            with self.subTest(side=side):
                self.assertEqual(self.a.available_to_spend(subject), shown().msatsInt)
                self.assertEqual((w['gives'], w['card']['gives']), (shown().msatsInt, shown().msatsInt))
        before = ds.canSendShown.msatsInt
        self.assertEqual(450_000 * SAT, before)
        self.kit.htlc_out(self.a, 100_000 * SAT)    # no event: the snapshot stays; the core moved
        self.assertEqual(350_000 * SAT, self.a.available_to_spend(LOCAL))
        self.assertEqual((before, before), (ds.canSendShown.msatsInt, self.window(self.a)['send']['gives']))
        self.qw._balance_changed()                  # the channel event
        self.assertEqual((350_000 * SAT, 350_000 * SAT),
                         (ds.canSendShown.msatsInt, self.window(self.a)['send']['card']['gives']))

    async def test_t2_the_sources_of_the_status_signal(self):
        ds = self.details(self.b)
        seen = []
        ds.walletStatusChanged.connect(lambda: seen.append(1))
        ds.channelChanged.emit()
        self.assertEqual(1, len(seen))
        self.qw._balance_changed()
        self.assertEqual(2, len(seen))
        self.assertEqual(('ok', '', 'ok', ''), (ds.walletStatus['send']['reason'], ds.walletStatus['send']['field'],
                                                ds.walletStatus['recv']['reason'], ds.walletStatus['recv']['field']))

    async def test_x1_failing_cards(self):
        def boom(*a, **kw):
            raise RuntimeError('cards')
        self.me.explain_cards = boom
        self.assertEqual(int(self.me.num_sats_can_receive()), self.qw.lightningCanReceive.satsInt)
        self.assertEqual(int(self.me.num_sats_can_send()), self.qw.lightningCanSend.satsInt)
        ds = self.details(self.b)
        w = self.window(self.b)
        self.assertEqual((None, None), (w['send']['card'], w['recv']['card']))
        self.assertEqual(self.b.available_to_spend(LOCAL), ds.canSendShown.msatsInt)

    async def test_x2_without_a_wallet(self):
        ds = self.details(self.c)
        ds.wallet = None                  # no wallet: nothing to read
        self.assertEqual({}, ds.walletStatus)
        ds.wallet = self.qw
        ds.channelid = self.c.channel_id.hex()
        self.assertEqual(('open', 'offline', 'offline'), (ds.walletStatus['local']['status'],
                                                          ds.walletStatus['send']['field'],
                                                          ds.walletStatus['recv']['field']))
        ds.wallet = None
        seen = []
        ds.walletStatusChanged.connect(lambda: seen.append(1))
        self.qw._balance_changed()
        self.assertEqual(([], {}), (seen, ds.walletStatus))

    async def test_bk_a_backup_has_only_its_local_status(self):
        self.kit.add_backups(1)
        cid = next(iter(self.me._channel_backups)).hex()
        self.assertEqual(dict(kind='channel', id=cid, local=dict(status='backup', L=0), send=None, recv=None),
                         self.qw.explainChannel(cid))

    async def test_ea_the_real_explain_amount(self):
        a = self.qw.explainAmount(236_500_480)
        self.assertEqual((236_500, 236_500_480), (a.satsInt, a.msatsInt))
        b = self.qw.explainAmount(5_000_000_123)
        self.assertIs(a, b)
        self.assertEqual((5_000_000, 5_000_000_123), (b.satsInt, b.msatsInt))
        mo = self.qw.metaObject()
        slots = [bytes(mo.method(i).methodSignature()).decode() for i in range(mo.methodCount())
                 if bytes(mo.method(i).name()).decode() == 'explainAmount']
        self.assertEqual(['explainAmount(qlonglong)'], slots)


class TestChannelPageConfig(_Kit):
    WITH_QECONFIG = True

    async def test_t1b_the_gap_then_one_status(self):
        ds = self.details(self.b)
        row = [ds.walletStatus['send']['reason']]          # what the row's binding holds
        ds.walletStatusChanged.connect(lambda: row.append(ds.walletStatus['send']['reason']))
        self.assertEqual(['ok'], row)
        self.b.storage['frozen_for_sending'] = True        # silent: no event
        self.qeconfig.lightningPaymentFeeMaxMillionths = 20_000   # the key moves; its emit is queued
        self.assertEqual('frozen', self.window(self.b)['send']['reason'])   # the window: the new snapshot at once
        self.assertEqual(['ok'], row)                      # the row: still the old status (the gap)
        QCoreApplication.sendPostedEvents()
        self.assertEqual('frozen', row[-1])                # one status again
        self.assertEqual(row[-1], self.window(self.b)['send']['reason'])
        self.assertEqual('frozen', ds.walletStatus['send']['field'])


# part A's maps (its plan v2 D4 + the code of its fix round 1): the keys of the default windows, written out
# BR-300: + less, «%2 less than the Lightning balance» counted by Python (lightning − total, sat)
CAN_SEND_KEYS = {'kind', 'total', 'lightning', 'less', 'fee', 'rows', 'backups', 'channels', 'counted', 'anyOpen',
                 'next', 'trampoline', 'feePercent', 'feeCutoff', 'example', 'gen'}
# BR-273 (amounts-tile plan v1 D4): + canReceive, the "Can receive" figure of the same snapshot (the window's last link)
# BR-540 (receive-parts-ui D1): canReceive is M now, + canReceiveOne (X) for its «≈»
LIGHTNING_KEYS = {'kind', 'total', 'frozen', 'canSend', 'canReceive', 'canReceiveOne', 'rows', 'backups', 'channels',
                  'gen'}
ROW_KEYS = {'id', 'name', 'amount', 'right', 'reason', 'hold', 'closingNote', 'frozenMark', 'L', 'P', 'R', 'F', 'N'}
EXAMPLE_KEYS = {'aL', 'a', 'bL', 'bR', 'bF', 'b', 'ln', 'fee', 'total'}
GENERAL_KEYS = {'trampoline', 'feePercent', 'feeCutoff', 'example'}


class TestDefaultMaps(_Kit):

    async def test_m1_part_a_keys(self):
        for tramp in (False, True):
            if tramp:
                self.kit.trampoline(trampoline_peers=(0, 1, 2))
                self.qw._balance_changed()
            send = self.qw.explainMoney('canSend', [])
            ln = self.qw.explainMoney('lightning', [])
            with self.subTest(trampoline=tramp):
                self.assertEqual(tramp, send['trampoline'])
                self.assertEqual(CAN_SEND_KEYS, set(send))
                self.assertEqual(LIGHTNING_KEYS, set(ln))
                self.assertEqual(EXAMPLE_KEYS, set(send['example']))
                for r in send['rows'] + ln['rows']:
                    self.assertEqual(ROW_KEYS, set(r))

    async def test_m1_the_general_part(self):
        saved = qewallet_module.explain_can_send

        def boom(*a, **kw):
            raise RuntimeError('explain')
        qewallet_module.explain_can_send = boom
        try:
            self.assertEqual(GENERAL_KEYS, set(self.qw.explainMoney('canSend', [])))
        finally:
            qewallet_module.explain_can_send = saved
