"""Platurum, track can-receive (BR-275 narrowed, plan v3 D1 + go-ahead edits E17, E18/V7): the route hints of an invoice
name the ACTIVE channels first (as "Can receive" counts them), then today's picks among the channels that are not
active, at most 10 — so for every amount up to the figure the wallet shows, the invoice carries a hint of the channel
that can take it in one part.

Where the expected values come from (never from the code under test): the kit's own literals (the node's side given to
each channel: with reserves 0 and the channels opened by us it is the channel's receive amount — the same rule
test_explain_money_receive_core.py R2 states) and hand arithmetic of the 0.2 cut-off and the cap of 10 written next to
each case. The hints are compared as SETS of channels (the list is shuffled, `lnworker.py` random.shuffle; V7): a hint's
`alias_or_scid` maps back to its channel.

Behaviour cells on REAL channels (tests/lnhelpers.create_test_channels between MockLNWallet wallets).
"""
from decimal import Decimal
from unittest import mock

from electrum.lnchannel import PeerState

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

    def chan(self, peer, node_side_sat, **kw):
        return self.kit.chan(peer, local_msat=300_000 * SAT, remote_msat=node_side_sat * SAT, **kw)

    def hinted(self, amount_msat):
        """the channels named by the invoice's route hints for `amount_msat` (a set; at most 10 hints, asserted)"""
        hints = self.me.calc_routing_hints_for_invoice(amount_msat)
        self.assertLessEqual(len(hints), 10)
        by_scid = {(c.get_remote_scid_alias() or c.short_channel_id): c for c in self.me.channels.values()}
        got = [by_scid[h[1][0][1]] for h in hints]
        self.assertEqual(len(got), len(set(id(c) for c in got)))   # no channel named twice
        return set(id(c) for c in got)

    @staticmethod
    def ids(*chans):
        return set(id(c) for c in chans)


class TestActiveFirst(_Kit):

    async def _crowded(self):
        """ten offline channels whose node side is 1 000 000 (peer 0) and one active channel of 300 000 (peer 1)"""
        offline = [self.chan(0, 1_000_000, peer_state=DISC) for _ in range(10)]
        active = self.chan(1, 300_000)
        return offline, active

    async def test_h1_ten_offline_channels_do_not_crowd_out_the_figure(self):
        """H1 (Codex's case): the figure is the active channel's 300 000 (unchanged core); the old list was the ten
        offline channels (each can take 300 000 in one part, so the cut-off keeps all of them and the cap of 10 drops
        the 11th, the active one); now the active channel is named, beside nine of the offline ones."""
        offline, active = await self._crowded()
        self.assertEqual(Decimal(300_000), self.me.num_sats_can_receive())
        got = self.hinted(300_000 * SAT)
        self.assertIn(id(active), got)
        self.assertEqual(10, len(got))
        self.assertEqual(9, len(got & self.ids(*offline)))

    async def test_h1_an_invoice_without_an_amount(self):
        """H1 with amount_msat=None (go-ahead E17; the M3 Receive screen makes one when the amount field is empty and
        the figure is > 0): None is an infinite amount, so no channel can take it in one part and the cut-off decides.
        The old list: six offline channels (the 7th is cut: 1 000 000 < 0.2 x 6 000 000), the active one never reached.
        Now: the active one (the first of its own list), then those six — 7 hints."""
        offline, active = await self._crowded()
        got = self.hinted(None)
        self.assertIn(id(active), got)
        self.assertEqual(7, len(got))
        self.assertEqual(6, len(got & self.ids(*offline)))

    async def test_h1_every_amount_up_to_the_figure(self):
        """H1/H3's sweep: every amount up to the figure, in 10 000 sat steps, names the active channel"""
        offline, active = await self._crowded()
        for amount_sat in range(10_000, 300_001, 10_000):
            self.assertIn(id(active), self.hinted(amount_sat * SAT), amount_sat)

    async def test_h2_all_active_above_x_m_set_up_to_x_the_cut(self):
        """H2: 400 000 / 300 000 / 200 000 / 30 000, all active. At 500 000, above X = 400 000, every channel M counts
        is named — all four (BR-290; the old rule's 0.2 cut-off left out the 30 000: it cannot take 500 000 and 30 000
        < 0.2 x 900 000); at 20 000, up to X, the old rule's set by hand: all four (30 000 can take it in one part)"""
        a, b, c, d = self.chan(0, 400_000), self.chan(1, 300_000), self.chan(2, 200_000), self.chan(3, 30_000)
        # BR-290 (receive-parts plan v1 D2): 500 000 is above X = 400 000, so every active channel taking >= 10 000 is
        # named (M = max(400 000, 78 x 930 000 // 100 = 725 400)); was {a, b, c} by the 0.2 cut-off
        self.assertEqual(self.ids(a, b, c, d), self.hinted(500_000 * SAT))
        self.assertEqual(self.ids(a, b, c, d), self.hinted(20_000 * SAT))

    async def test_h3_active_first_then_the_offline_picks_of_today(self):
        """H3: active 400 000, 300 000; offline 1 000 000, 1 000 000, 50 000. At 600 000 the old list (all channels
        sorted by amount) was 1M, 1M (each can take it), 400 000 (400 000 < 0.2 x 2 000 000 is false), then 300 000
        < 0.2 x 2 400 000 = 480 000 cut it: {1M, 1M, 400k}. Now: the active ones by their own cut-off (300 000 >= 0.2 x
        400 000) — 400k, 300k — then the offline picks of the old list: 1M, 1M (the 50 000 was not among them)"""
        a, b = self.chan(0, 400_000), self.chan(1, 300_000)
        x, y = self.chan(2, 1_000_000, peer_state=DISC), self.chan(2, 1_000_000, peer_state=DISC)
        self.chan(3, 50_000, peer_state=DISC)
        self.assertEqual(self.ids(a, b, x, y), self.hinted(600_000 * SAT))
        for amount_sat in range(10_000, 400_001, 10_000):
            self.assertIn(id(a), self.hinted(amount_sat * SAT), amount_sat)

    async def test_h4_the_cap_of_ten(self):
        """H4: 12 active channels of 100 000 ... 210 000 (10 000 apart): 10 hints, the 10 largest (at 1 sat every one can
        take it in one part, so only the cap decides — as today)"""
        chans = [self.chan(i % 4, 100_000 + 10_000 * i) for i in range(12)]
        self.assertEqual(self.ids(*chans[2:]), self.hinted(1 * SAT))

    async def test_h5_a_channel_flipping_between_the_two_reads(self):
        """H5: a channel the first read (active only) sees active and the second read sees offline is named once"""
        a, b = self.chan(0, 400_000), self.chan(1, 300_000)
        x = self.chan(2, 1_000_000, peer_state=DISC)
        real = type(self.me).get_channels_for_receiving
        calls = []

        def flip(me, *, amount_msat=None, include_disconnected=False):
            calls.append(include_disconnected)
            if include_disconnected:
                b.peer_state = DISC
            return real(me, amount_msat=amount_msat, include_disconnected=include_disconnected)
        with mock.patch.object(type(self.me), 'get_channels_for_receiving', flip):
            got = self.hinted(100_000 * SAT)
        self.assertEqual([False, True], calls)
        self.assertEqual(self.ids(a, b, x), got)

    async def test_h7_a_channel_coming_back_between_the_two_reads(self):
        """H7 (review A N2, fix round 1): a channel the first read (active only) sees offline and the second read sees
        active again (its peer came back in between; lnpeer writes peer_state outside lnworker.lock) stays in the
        hints. At 100 000 every channel can take it in one part, so the old list is x 1 000 000, a 400 000, b 300 000;
        the active picks were a alone (b offline then), so b and x come from the old list: {a, b, x}"""
        a = self.chan(0, 400_000)
        b = self.chan(1, 300_000, peer_state=DISC)
        x = self.chan(2, 1_000_000, peer_state=DISC)
        real = type(self.me).get_channels_for_receiving
        calls = []

        def back(me, *, amount_msat=None, include_disconnected=False):
            calls.append(include_disconnected)
            if include_disconnected:
                b.peer_state = PeerState.GOOD
            return real(me, amount_msat=amount_msat, include_disconnected=include_disconnected)
        with mock.patch.object(type(self.me), 'get_channels_for_receiving', back):
            got = self.hinted(100_000 * SAT)
        self.assertEqual([False, True], calls)
        self.assertIn(id(b), got, 'the channel whose peer came back between the two reads is not in the hints')
        self.assertEqual(self.ids(a, b, x), got)

    async def test_h8_no_channel_active_the_set_of_today(self):
        """H8 (review A N6, fix round 1; the docstring's «or none»): every channel offline — 1 000 000, 1 000 000,
        500 000, 300 000, 50 000 — the figure is 0 and the hints are the old list, by hand (sorted by amount; a channel
        that cannot take the amount in one part and is below 0.2 x the running sum ends the list):
        - 600 000: 1M, 1M (each can take it), 500 000 (not below 0.2 x 2 000 000 = 400 000), then 300 000 < 0.2 x
          2 500 000 = 500 000 ends it: {1M, 1M, 500k};
        - None (an infinite amount): the same three, by the same sums;
        - 60 000: 1M, 1M, 500k, 300k (each can take it), then 50 000 < 0.2 x 2 800 000 ends it: four;
        - 40 000: all five (50 000 can take it in one part)."""
        x, y = self.chan(0, 1_000_000, peer_state=DISC), self.chan(1, 1_000_000, peer_state=DISC)
        c = self.chan(2, 500_000, peer_state=DISC)
        d = self.chan(3, 300_000, peer_state=DISC)
        e = self.chan(0, 50_000, peer_state=DISC)
        self.assertEqual(Decimal(0), self.me.num_sats_can_receive())
        self.assertEqual(self.ids(x, y, c), self.hinted(600_000 * SAT))
        self.assertEqual(self.ids(x, y, c), self.hinted(None))
        self.assertEqual(self.ids(x, y, c, d), self.hinted(60_000 * SAT))
        self.assertEqual(self.ids(x, y, c, d, e), self.hinted(40_000 * SAT))

    async def test_h6_explicit_channels_and_the_jit_branch(self):
        """H6: `channels=[c]` (rebalance passes its channel) names exactly c, offline crowd or not; the JIT branch (a
        zeroconf provider set, an amount above the figure) gives the one LSP hint, as before"""
        offline, active = await self._crowded()
        hints = self.me.calc_routing_hints_for_invoice(300_000 * SAT, channels=[offline[3]])
        self.assertEqual([offline[3].get_remote_scid_alias() or offline[3].short_channel_id],
                         [h[1][0][1] for h in hints])
        lsp = self.kit.peers[2].node_keypair.pubkey
        self.me.config.ZEROCONF_TRUSTED_NODE = lsp.hex() + '@127.0.0.1:9735'
        with mock.patch.object(type(self.me), 'receive_requires_jit_channel', lambda me, amount_msat: True), \
                mock.patch.object(type(self.me), 'get_static_jit_scid_alias', lambda me: b'\x01' * 8):
            hints = self.me.calc_routing_hints_for_invoice(400_000 * SAT)
        self.assertEqual([(lsp, b'\x01' * 8, 0, 0, 144)], [h[1][0] for h in hints])


class TestActiveFirstBeyondTheFirst(_Kit):
    """Review B cells (can-receive round 2, 29.11.2026; red under the breaks review B ran: the shuffle moved before the cap, active computed with no amount, active[:9]): plan v3 D1 / order 1(b) «active channels rank before offline
ones» beyond the first active channel, in the crowded shape where the cap of 10 binds. Hand values (ChannelKit, reserves
0, node side = receive amount):
- P1: ten offline 1 000 000 + active 300 000 + active 20 000, amount 10 000. Active-only list at 10 000: 300 000, then
  20 000 (it can take 10 000 in one part, so the cut-off does not apply) -> both active named, then 8 offline = 10.
  (At an INFINITE amount the 20 000 is cut: 20 000 < 0.2 x 300 000 = 60 000; the old mixed list at 10 000 is the ten
  offline ones, cap reached before either active one.)
- P2: ten active 100 000 ... 190 000 (10 000 apart) + ten offline 1 000 000, amount 1 000: all ten active named (each can
  take 1 000 in one part), 0 offline (the cap)."""


    async def test_p1_every_active_channel_that_can_take_the_amount_before_the_crowd(self):
        offline = [self.chan(0, 1_000_000, peer_state=DISC) for _ in range(10)]
        big, small = self.chan(1, 300_000), self.chan(2, 20_000)
        got = self.hinted(10_000 * SAT)
        self.assertEqual(10, len(got))
        self.assertEqual(self.ids(big, small), got - self.ids(*offline))

    async def test_p3_h1_with_an_adversarial_shuffle(self):
        """H1 with random.shuffle replaced by a reversal: the set the cell sees does not depend on the shuffle when the
        shuffle comes after the cap (as shipped); a shuffle placed BEFORE the cap reverses [active] + 10 offline and
        the cap drops the active channel every time"""
        from unittest import mock
        offline = [self.chan(0, 1_000_000, peer_state=DISC) for _ in range(10)]
        active = self.chan(1, 300_000)
        with mock.patch('electrum.lnworker.random.shuffle', lambda seq: seq.reverse()):
            got = self.hinted(300_000 * SAT)
        self.assertIn(id(active), got)
        self.assertEqual(9, len(got & self.ids(*offline)))

    async def test_p2_ten_active_fill_the_cap_before_the_crowd(self):
        active = [self.chan(i % 4, 100_000 + 10_000 * i) for i in range(10)]
        for _ in range(10):
            self.chan(0, 1_000_000, peer_state=DISC)
        self.assertEqual(self.ids(*active), self.hinted(1 * SAT))
