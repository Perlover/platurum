"""Platurum, track receive-parts (BR-290, plan v1 D1-D3, D7 + check E1, E2, E9): a Lightning request above one channel.

- K1: M, «in parts up to ≈ M» — max(X, 78/100 of the sum of what the channels taking at least 10 000 sat take, the 10
  largest; the share is the owner's word of 09.12 ~18:55, track max-078), whole sat, rounded down; one channel: M = X;
  two channels whose 78/100 of the sum is below the larger one: M = X (the brief's example, track max-078); a channel of
  9 999 is not summed, one of exactly 10 000 is; an offline channel and a channel frozen for receiving are not summed
  (the frozen one even when it is the largest); on balances with a fraction of a sat each channel is floored to whole
  sat BEFORE the sum (plan v1 D1), and the two copies of the arithmetic — can_receive_in_parts_sat() and
  can_receive_breakdown().parts_sat — give the same M (review round 1); the regtest MPP stand's own copy of the share
  (contrib/platurum/regtest-mpp/mpp.py M_SHARE) is the same 78/100 (track max-078).
- K2: the route hints of an invoice above X name every active channel M counts (instead of today's 0.2 cut-off), then
  the offline picks of today; at X and without amount the hints are today's.
- K3: the rule of the hints of an invoice in (X, M] — M's set, all of it, FIRST; then today's picks not named yet (the
  offline channels, and an active channel M does not count that the 0.2 walk keeps): the first hints are exactly the
  channels M sums, and all the hints exactly those plus the picks written by hand (check E1 b: nothing else, a frozen
  channel never), at X + 1 sat and at M, on every shape here (with a frozen channel, a 9 999 / 10 000 pair, 12 channels,
  a 9 999 channel the walk keeps — review round 1).
- K4: the bolt11 another wallet parses: `basic_mpp` set and one `r` hint per channel of M's set, on a shape where today's
  cut-off would name one channel (check E9); an invoice without amount keeps the bit.
- K5: a zero-conf provider set: an amount up to M is a parts invoice (bit kept, channel hints), M + 1 sat is a
  just-in-time one (bit stripped, the provider's hint).

Where the expected values come from (never from the code under test): the kit's literals and hand arithmetic written
next to each case. ChannelKit with reserves 0 and channels opened by us: a channel takes exactly the node's side given
(the rule test_explain_money_receive_core.py R2 states). The hints are compared as SETS of channels (shuffled).
Behaviour cells on REAL channels (tests/lnhelpers.create_test_channels between MockLNWallet wallets).
"""
from unittest import mock

from electrum.bolt11 import decode_bolt11_invoice
from electrum.lnchannel import PeerState
from electrum.lnutil import LnFeatures, RECEIVED
from electrum.lnworker import can_receive_in_parts

from . import ElectrumTestCase
from .explain_money_helpers import ChannelKit

SAT = 1000
DISC = PeerState.DISCONNECTED


class _Kit(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.kit = ChannelKit(self, n_peers=4)
        self.me = self.kit.me

    def chan(self, peer, node_side_sat, frozen=False, **kw):
        c = self.kit.chan(peer, local_msat=300_000 * SAT, remote_msat=node_side_sat * SAT, **kw)
        if frozen:
            c.storage['frozen_for_receiving'] = True
        return c

    def hinted(self, amount_msat):
        hints = self.me.calc_routing_hints_for_invoice(amount_msat)
        self.assertLessEqual(len(hints), 10)
        by_scid = {(c.get_remote_scid_alias() or c.short_channel_id): c for c in self.me.channels.values()}
        got = [by_scid[h[1][0][1]] for h in hints]
        self.assertEqual(len(got), len(set(id(c) for c in got)))
        return set(id(c) for c in got)

    @staticmethod
    def ids(*chans):
        return set(id(c) for c in chans)

    def figures(self):
        """(X, M) as the core gives them, and M of the breakdown (the window's snapshot)"""
        return (int(self.me.num_sats_can_receive()), self.me.can_receive_in_parts_sat(),
                self.me.can_receive_breakdown().parts_sat)

    def owner(self):
        """the owner's shape (BR-290, 08.12 ~11:25): 600 000 + 508 000 + 235 174 = 1 343 174"""
        return self.chan(0, 600_000), self.chan(1, 508_000), self.chan(2, 235_174)


class TestM(_Kit):

    async def test_k1_the_owner_shape(self):
        # 78 x 1 343 174 = 104 767 572, // 100 = 1 047 675 (rounded down; the owner's 0.78, 09.12 ~18:55)
        self.owner()
        self.assertEqual((600_000, 1_047_675, 1_047_675), self.figures())

    async def test_k1_one_channel_is_x(self):
        self.chan(0, 600_000)
        self.assertEqual((600_000, 600_000, 600_000), self.figures())

    async def test_k1_two_channels_x_wins(self):
        # the brief's example (track max-078): 500 000 + 100 000 = 600 000, 78 x 600 000 // 100 = 468 000 < 500 000,
        # so M = X = 500 000 (9/10 of the sum, the rule before, gave 540 000)
        self.chan(0, 500_000), self.chan(1, 100_000)
        self.assertEqual((500_000, 500_000, 500_000), self.figures())

    async def test_k1_threshold_9999_out_10000_in(self):
        # 600 000 + 250 000 + 10 000 = 860 000 (9 999 left out), 78 x 860 000 // 100 = 670 800 (with the 9 999 summed:
        # 678 599; without the 10 000: 663 000)
        self.chan(0, 600_000), self.chan(1, 250_000), self.chan(2, 10_000), self.chan(3, 9_999)
        self.assertEqual((600_000, 670_800, 670_800), self.figures())

    async def test_k1_offline_and_frozen_are_not_summed(self):
        # the owner's shape + an offline 400 000 + a frozen-for-receiving 700 000 (larger than every other one):
        # X stays 600 000 and M 1 047 675
        self.owner()
        self.chan(3, 400_000, peer_state=DISC)
        self.chan(3, 700_000, frozen=True)
        self.assertEqual((600_000, 1_047_675, 1_047_675), self.figures())

    async def test_k1_twelve_channels_the_ten_largest(self):
        # 100 000 … 210 000, 10 000 apart: the 10 largest 120 000 … 210 000 sum to (120 000 + 210 000) x 10 / 2 =
        # 1 650 000; 78 x 1 650 000 // 100 = 1 287 000
        for i in range(12):
            self.chan(i % 4, 100_000 + 10_000 * i)
        self.assertEqual((210_000, 1_287_000, 1_287_000), self.figures())

    async def test_k1_fractions_of_a_sat_floored_per_channel(self):
        # review round 1: node sides 600 000.500 / 508 000.700 / 235 174.900 sat (msat not divisible by 1000; the
        # funding stays whole). Each floored first (plan v1 D1: r = floor(msat / 1000)): 600 000 + 508 000 + 235 174 =
        # 1 343 174, 78 x 1 343 174 // 100 = 1 047 675; X = 600 000. Summing the msat first would give 1 343 176 ->
        # 1 047 677: both copies of the arithmetic must floor the same way
        for peer, node_side_msat in ((0, 600_000_500), (1, 508_000_700), (2, 235_174_900)):
            self.kit.chan(peer, local_msat=300_000_000 - node_side_msat % 1000, remote_msat=node_side_msat)
        self.assertEqual((600_000, 1_047_675, 1_047_675), self.figures())

    async def test_k1_the_formula_rounds_down(self):
        # second implementation of the rule against the shared function: 78 x 11 // 100 = 8 (8.58 down), 78 x 21 // 100
        # = 16 (16.38 down; the sum floored, not each part: 7 + 8 = 15), X wins (31 < 50), none; 78 x 100 // 100 = 78
        # and 78 x 99 // 100 = 77 (77.22 down) pin the share itself (80/100 also gives 8 and 16); one channel taking
        # less than 10 000 sat: no part channels, the sum 0, M = X = 9 999 (the owner, 09.12 ~18:55: one channel — all
        # of it)
        self.assertEqual([8, 16, 50, 0, 78, 77, 9_999],
                         [can_receive_in_parts(5, [11]), can_receive_in_parts(5, [10, 11]),
                          can_receive_in_parts(50, [20, 20]), can_receive_in_parts(0, []),
                          can_receive_in_parts(0, [100]), can_receive_in_parts(0, [99]),
                          can_receive_in_parts(9_999, [])])

    def test_k1_the_stand_uses_the_same_share(self):
        """the regtest MPP stand's share, contrib/platurum/regtest-mpp/mpp.py M_SHARE: the module is imported (not
        read as text) and the CONSTANT is compared with literals by hand — the share (78/100) and the M that share gives
        for the owner's shape (1 047 675, as in test_k1_the_owner_shape). The stand's own formula (mpp.py inbound()) is
        not called here: the heavy stand compares it with the product's M on every row it measures (exit 3 on a
        mismatch)"""
        import importlib.util
        import os
        path = os.path.join(os.path.dirname(__file__), '..', 'contrib', 'platurum', 'regtest-mpp', 'mpp.py')
        spec = importlib.util.spec_from_file_location('platurum_regtest_mpp', path)
        mpp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mpp)
        self.assertEqual((78, 1_047_675), (int(mpp.M_SHARE * 100), int(mpp.M_SHARE * (600_000 + 508_000 + 235_174))))


class TestHints(_Kit):

    async def test_k2_above_x_every_channel_m_counts(self):
        # 600 000 / 110 000 / 100 000: today's walk at 631 800 names 600 000 and stops (110 000 < 0.2 x 600 000);
        # M = max(600 000, 78 x 810 000 // 100 = 631 800)
        a, b, c = self.chan(0, 600_000), self.chan(1, 110_000), self.chan(2, 100_000)
        self.assertEqual((600_000, 631_800, 631_800), self.figures())
        self.assertEqual(self.ids(a, b, c), self.hinted(631_800 * SAT))
        self.assertEqual(self.ids(a, b, c), self.hinted(600_000 * SAT + 1))
        # at X and without amount: today's set (600 000 takes it; then 110 000 < 120 000 ends the walk)
        self.assertEqual(self.ids(a), self.hinted(600_000 * SAT))
        self.assertEqual(self.ids(a), self.hinted(None))

    async def test_k2_offline_picks_after_the_active_ones(self):
        # + an offline 1 000 000: today's list with offline channels at 631 800 is 1M (takes it), 600 000 (not below
        # 0.2 x 1M), then 110 000 < 0.2 x 1.6M ends it — the one offline pick not named yet is the 1M
        a, b, c = self.chan(0, 600_000), self.chan(1, 110_000), self.chan(2, 100_000)
        x = self.chan(3, 1_000_000, peer_state=DISC)
        self.assertEqual(self.ids(a, b, c, x), self.hinted(631_800 * SAT))

    async def test_k2_frozen_channel_never_named(self):
        # check E1 c: a channel frozen for receiving of 700 000 is neither summed nor named, at X + 1 and at M
        a, b, c = self.owner()
        self.chan(3, 700_000, frozen=True)
        self.assertEqual(self.ids(a, b, c), self.hinted(600_000 * SAT + 1))
        self.assertEqual(self.ids(a, b, c), self.hinted(1_047_675 * SAT))


class TestInvariant(_Kit):
    """K3: M's set, all of it, first; then today's picks not named yet — at X + 1 sat and at M (the sets written by
    hand). The order is read before the shuffle (_hint_channels_for_invoice), the set from the invoice's hints."""

    def check(self, x_sat, m_sat, m_set, then=()):
        self.assertEqual((x_sat, m_sat), self.figures()[:2])
        for amount_msat in (x_sat * SAT + 1, m_sat * SAT):
            ordered = self.me._hint_channels_for_invoice(amount_msat)
            self.assertEqual(self.ids(*m_set), self.ids(*ordered[:len(m_set)]), amount_msat)
            self.assertEqual(self.ids(*then), self.ids(*ordered[len(m_set):]), amount_msat)
            self.assertEqual(self.ids(*m_set, *then), self.hinted(amount_msat), amount_msat)

    async def test_k3_owner_with_frozen_and_offline(self):
        # today's walk with the offline channels at 600 001 and at 1 047 675: 600 000, 508 000 (not below 0.2 x
        # 600 000), the offline 400 000 (not below 0.2 x 1 108 000), then 235 174 < 0.2 x 1 508 000 ends it — the one
        # pick not named yet is the offline 400 000
        a, b, c = self.owner()
        x = self.chan(3, 400_000, peer_state=DISC)
        self.chan(3, 700_000, frozen=True)
        self.check(600_000, 1_047_675, (a, b, c), then=(x,))

    async def test_k3_a_small_active_channel_the_walk_keeps(self):
        # review round 1: 20 000 / 20 000 / 9 999, all active. X = 20 000; M sums the two of 20 000 (9 999 < 10 000):
        # max(20 000, 78 x 40 000 // 100 = 31 200) = 31 200. Today's walk at 20 001 and at 31 200: 20 000, 20 000 (not
        # below 0.2 x 20 000), 9 999 (not below 0.2 x 40 000 = 8 000) — so after M's two the 9 999 is named too
        a, b, c = self.chan(0, 20_000), self.chan(1, 20_000), self.chan(2, 9_999)
        self.check(20_000, 31_200, (a, b), then=(c,))

    async def test_k3_threshold_pair(self):
        # K1's shape: M = 670 800 over 600 000 / 250 000 / 10 000 (9 999 left out); today's walk: 600 000, 250 000 (not
        # below 0.2 x 600 000), then 10 000 < 0.2 x 850 000 ends it — nothing after M's set
        a, b, c = self.chan(0, 600_000), self.chan(1, 250_000), self.chan(2, 10_000)
        self.chan(3, 9_999)
        self.check(600_000, 670_800, (a, b, c))

    async def test_k3_twelve_channels(self):
        chans = [self.chan(i % 4, 100_000 + 10_000 * i) for i in range(12)]
        self.check(210_000, 1_287_000, chans[2:])


class _MppKit(_Kit):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        # the product's node advertises basic_mpp (LNWALLET_FEATURES, lnworker.py:227); MockLNWallet turns it off by
        # default (tests/lnhelpers.py:265) — back on, as shipped
        self.me.features |= LnFeatures.BASIC_MPP_OPT


class TestBolt11(_MppKit):

    def invoice(self, amount_sat):
        h = self.me.create_payment_info(amount_msat=amount_sat * SAT if amount_sat else None)
        info = self.me.get_payment_info(h, direction=RECEIVED)
        _, inv = self.me.get_bolt11_invoice(payment_info=info, message='k4', fallback_address=None)
        return decode_bolt11_invoice(inv)

    async def test_k4_parts_invoice_on_the_cut_shape(self):
        # check E9: 600 000 / 110 000 / 100 000, an invoice for M = 631 800: three r hints = the three channels
        chans = self.chan(0, 600_000), self.chan(1, 110_000), self.chan(2, 100_000)
        a = self.invoice(631_800)
        self.assertEqual(631_800 * SAT, a.get_amount_msat())
        self.assertTrue(a.get_features().supports(LnFeatures.BASIC_MPP_OPT))
        scids = sorted(path[0][1] for path in a.get_routing_info())
        self.assertEqual(sorted(c.get_remote_scid_alias() or c.short_channel_id for c in chans), scids)

    async def test_k4_owner_shape_m_and_no_amount(self):
        chans = self.owner()
        a = self.invoice(1_047_675)
        self.assertTrue(a.get_features().supports(LnFeatures.BASIC_MPP_OPT))
        self.assertEqual(3, len(a.get_routing_info()))
        self.assertEqual(sorted(c.get_remote_scid_alias() or c.short_channel_id for c in chans),
                         sorted(path[0][1] for path in a.get_routing_info()))
        b = self.invoice(None)
        self.assertIsNone(b.get_amount_msat())
        self.assertTrue(b.get_features().supports(LnFeatures.BASIC_MPP_OPT))


class TestJit(_MppKit):

    async def test_k5_provider_set_parts_up_to_m_jit_above(self):
        chans = self.owner()
        lsp = self.kit.peers[3].node_keypair.pubkey
        self.me.config.ZEROCONF_TRUSTED_NODE = lsp.hex() + '@127.0.0.1:9735'
        base = self.me.features.for_bolt11_invoice()
        with mock.patch.object(type(self.me), 'can_get_zeroconf_channel', lambda me: True), \
                mock.patch.object(type(self.me), 'get_static_jit_scid_alias', lambda me: b'\x01' * 8):
            # M = 1 047 675: in parts over the channels
            self.assertFalse(self.me.receive_requires_jit_channel(1_047_675 * SAT))
            self.assertTrue(self.me._prepare_invoice_features(base, amount_msat=1_047_675 * SAT)
                            .supports(LnFeatures.BASIC_MPP_OPT))
            self.assertEqual(self.ids(*chans), self.hinted(1_047_675 * SAT))
            # 600 001 (above X, below M): in parts too (before this track: a just-in-time invoice)
            self.assertFalse(self.me.receive_requires_jit_channel(600_001 * SAT))
            # M + 1: just in time — the bit stripped, the provider's one hint
            self.assertTrue(self.me.receive_requires_jit_channel(1_047_676 * SAT))
            self.assertFalse(self.me._prepare_invoice_features(base, amount_msat=1_047_676 * SAT)
                             .supports(LnFeatures.BASIC_MPP_OPT))
            hints = self.me.calc_routing_hints_for_invoice(1_047_676 * SAT)
        self.assertEqual([(lsp, b'\x01' * 8, 0, 0, 144)], [h[1][0] for h in hints])
