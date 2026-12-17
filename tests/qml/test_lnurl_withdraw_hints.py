"""Platurum, track receive-parts-ui (BR-541; plan v1 D5 + check E4): the invoice Platurum hands an LNURL-withdraw service
for an amount above X carries the route hints of EVERY channel M counts — as the invoice of a request of the same
amount (BR-290) — not the 0.2 cut-off of one-part receiving.

On REAL channels (tests/explain_money_helpers.ChannelKit; reserves 0, opened by us: a channel takes exactly the node's
side given) of the check's shape: 600 000 / 508 000 / 20 000 — X = 600 000, M = max(600 000, 78 x 1 128 000 // 100 =
879 840) = 879 840; the amount 700 000 (between X and M). The 0.2 cut-off of get_channels_for_receiving drops the
20 000 channel for that amount (20 000 < 0.2 x 600 000); M counts it (20 000 sat >= MIN_PART_SIZE_MSAT's 10 000).
- the REAL QERequestDetails.lnurlRequestWithdrawal over the wallet of the kit (its real create_request, payment info and
  invoice; only the service's HTTP callback is replaced by a recorder): the invoice's amount is 700 000 sat and its hints
  name the three channels a, b, c;
- the invoice of a request of the same amount (Abstract_Wallet.get_bolt11_invoice, the request page's path): the same
  three.
Expected values: the kit's channels and the literals above, by hand (never _receive_parts_channels()). The hints are
compared as SETS (lnworker shuffles them). basic_mpp is not asserted (MockLNWallet turns BASIC_MPP_OPT off).
"""
from types import SimpleNamespace
from unittest import mock

from electrum.bolt11 import decode_bolt11_invoice
from electrum.gui.qml import qerequestdetails

from .. import ElectrumTestCase
from ..explain_money_helpers import ChannelKit
from .qt_util import create_qcoreapplication, delete_qobject

SAT = 1000


class TestLnurlWithdrawHints(ElectrumTestCase):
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
        self.c = self.kit.chan(2, local_msat=300_000 * SAT, remote_msat=20_000 * SAT)

    def hinted(self, invoice):
        """the kit's channels named by the invoice's route hints (a set of names), and its amount in sat"""
        by_scid = {(ch.get_remote_scid_alias() or ch.short_channel_id): name
                   for name, ch in (('a', self.a), ('b', self.b), ('c', self.c))}
        addr = decode_bolt11_invoice(invoice)
        return {by_scid[path[0][1]] for path in addr.get_routing_info()}, addr.get_amount_sat()

    def lnurl_invoice(self, amount_sat):
        """the invoice the REAL slot hands the service (the HTTP callback recorded, never sent)"""
        obj = qerequestdetails.QERequestDetails()
        self.addCleanup(delete_qobject, obj)
        obj._wallet = SimpleNamespace(wallet=self.me.wallet, name='w')
        from electrum.lnurl import LNURL3Data  # upstream-490 D3: the object itself (upstream #11384)
        obj._lnurlData = LNURL3Data(callback_url='https://pay.example/cb', k1='00', default_description='test',
                                    min_withdrawable_sat=1, max_withdrawable_sat=1_000_000)
        handed = []

        def callback(*, callback_url, k1, bolt_11):
            handed.append(bolt_11)
            return None
        with mock.patch.object(qerequestdetails, 'request_lnurl_withdraw_callback', callback), \
                mock.patch.object(qerequestdetails.Network, 'run_from_another_thread', lambda coro: None):
            obj.lnurlRequestWithdrawal(amount_sat)
        self.assertEqual(1, len(handed))
        return handed[0]

    def request_invoice(self, amount_sat):
        wallet = self.me.wallet
        key = wallet.create_request(amount_sat=amount_sat, message='test', exp_delay=120, address=None)
        return wallet.get_bolt11_invoice(wallet.get_request(key))

    async def test_the_figures_of_the_kit(self):
        self.assertEqual((600_000, 879_840), (int(self.me.num_sats_can_receive()), self.me.can_receive_in_parts_sat()))

    async def test_lnurl_invoice_names_every_channel_m_counts(self):
        self.assertEqual(({'a', 'b', 'c'}, 700_000), self.hinted(self.lnurl_invoice(700_000)))

    async def test_the_request_of_the_same_amount_names_the_same(self):
        self.assertEqual(({'a', 'b', 'c'}, 700_000), self.hinted(self.request_invoice(700_000)))
