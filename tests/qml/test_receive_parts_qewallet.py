"""Platurum, track receive-parts (BR-290, plan v1 D1, D4 + the checker's suggestion; K1's Qt part and K6).

On REAL channels (tests/explain_money_helpers.ChannelKit, the owner's shape 600 000 / 508 000 / 235 174: X 600 000,
M 78 x 1 343 174 // 100 = 1 047 675 (the owner's share 0.78, 09.12 ~18:55); reserves 0, opened by us, so a channel
takes exactly the node's side given):
- K1-Q: QEWallet.lightningCanReceiveParts and the «Can receive» window's `parts` are M of ONE snapshot with
  lightningCanReceive and the window's total (one compute); the amount OBJECT the page holds is written with the others
  (read without its getter, as test_explain_money.py's objects() does: leaving it out of _write_money_objects is red);
  a channel event moves it.
- N2a (track receive-parts-ui, BR-540): the «Lightning» window's map: its link figure `canReceive` is M, `canReceiveOne`
  X, one snapshot.
- K6: the REAL QERequestDetails.bolt11 gate over the real lnworker: a request for M gets its invoice, M + 1 sat none;
  600 001 (above X) gets one too.
Expected values: the literals above, by hand.
"""
from types import SimpleNamespace

from electrum.gui.qml.qewallet import QEWallet

from .. import ElectrumTestCase
from ..explain_money_helpers import ChannelKit
from .qt_util import create_qcoreapplication, delete_qobject

SAT = 1000


class _Kit(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.kit = ChannelKit(self)
        self.me = self.kit.me
        self.a = self.kit.chan(0, local_msat=300_000 * SAT, remote_msat=600_000 * SAT)
        self.b = self.kit.chan(1, local_msat=300_000 * SAT, remote_msat=508_000 * SAT)
        self.c = self.kit.chan(2, local_msat=300_000 * SAT, remote_msat=235_174 * SAT)
        self.qw = QEWallet(self.me.wallet)
        self.addCleanup(delete_qobject, self.qw)
        self.addCleanup(self.qw.unregister_callbacks)


class TestOneSnapshot(_Kit):

    async def test_k1_figure_object_and_window_one_snapshot(self):
        held = self.qw._lightningcanreceiveparts           # the object the page holds
        self.assertEqual((600_000, 1_047_675), (self.qw.lightningCanReceive.satsInt,
                                                self.qw.lightningCanReceiveParts.satsInt))
        m = self.qw.explainMoney('canReceive', [])
        self.assertEqual(1, self.qw._money_computes)
        self.assertEqual((600_000, 1_047_675), (m['total'], m['parts']))
        self.assertIs(held, self.qw._lightningcanreceiveparts)

    async def test_k1_the_held_object_is_written_by_a_snapshot_another_getter_made(self):
        # the page holds the object; a snapshot computed for ANOTHER figure writes it too (no getter of its own called)
        held = self.qw._lightningcanreceiveparts
        self.c.storage['frozen_for_receiving'] = True      # silent; the key moves with the next event
        self.qw._balance_changed()
        self.qw.lightningCanSend                           # another figure's getter computes the snapshot
        # 600 000 + 508 000 = 1 108 000; 78 x 1 108 000 // 100 = 864 240
        self.assertEqual(864_240, held.satsInt)


class TestLightningWindowLink(_Kit):

    async def test_n2a_the_link_is_m_and_its_x_for_the_sign(self):
        """BR-540 (track receive-parts-ui, plan v1 D1, N2a): the «Lightning» window's link figure is M of the same
        snapshot (the pages' «Can receive»), `canReceiveOne` is X — literals of the kit, by hand"""
        m = self.qw.explainMoney('lightning', [])
        self.assertEqual((1_047_675, 600_000), (m['canReceive'], m['canReceiveOne']))
        self.assertEqual(1, self.qw._money_computes)


class TestPageGate(_Kit):

    def bolt11(self, amount_sat):
        from electrum.gui.qml.qerequestdetails import QERequestDetails
        obj = QERequestDetails()
        self.addCleanup(delete_qobject, obj)
        obj._wallet = SimpleNamespace(wallet=SimpleNamespace(lnworker=self.me, get_bolt11_invoice=lambda req: 'lnbcrt1k6'),
                                      name='w')
        obj._req = SimpleNamespace(get_amount_sat=lambda: amount_sat)
        return obj.bolt11

    async def test_k6_up_to_m_an_invoice_above_none(self):
        self.assertEqual(['LNBCRT1K6', 'LNBCRT1K6', 'LNBCRT1K6', ''],
                         [self.bolt11(a) for a in (600_000, 600_001, 1_047_675, 1_047_676)])
