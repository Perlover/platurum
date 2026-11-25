"""Platurum, track explain-money-b (BR-163, plan v2 + re-check R1-R7): the core behind the "Can receive" window and the
windows of a channel's fields — can_receive_breakdown(), the receive classifier and hold, the channel cards
(explain_cards), the map of a channel's windows (explain_channel) and the rounding of the receive block.

Where the expected values come from (never from the code under test):
- E-r: the unchanged core num_sats_can_receive(deltas) — a second implementation of the same figure;
- C-r / F1: the reason codes and the statuses written by hand from design-v2 table 5.2 (its receive column) and §4.4
  (the "Local balance" table), plan v2 D7 / re-check R1;
- H-r / K1: the fixture's own literals (the side given to the kit, the HTLC the cell added, the reserve knob) and the
  channel's own available_to_spend read by the cell;
- K2: a TWIN channel (same balances, no limit) — its available_to_spend is the "by balance" of the limited one;
- K4c (review round 1, review A finding 2): the fixture's literals (the limit 120 000, the HTLC the cell added);
- R-r: the sample wallet of design-v2 mockups-v2/src/model.py (W3: alice 360 000 − 10 000, bob 163 499.520 − 4 000)
  and hand arithmetic next to each case;
- L3 (linter: reads product source as text through inspect.getsource): the functions the cards lean on, by the
  sha256 of their source at the base 27e4633160dd487a83e5333ea721b83275f48aef.

Behaviour cells run on REAL channels (tests/lnhelpers.create_test_channels between MockLNWallet wallets).
"""
import hashlib
import inspect
from decimal import Decimal

from electrum.lnchannel import Channel, ChannelState, PeerState
from electrum.lnutil import LOCAL, REMOTE
from electrum.lnworker import LNWallet, CanReceiveBreakdown, ExplainRecvRow
from electrum.gui.qml.qewallet import MoneySnapshot, explain_can_receive, explain_channel, channel_field_code

from . import ElectrumTestCase
from .explain_money_helpers import ChannelKit

SAT = 1000
GOOD, DISC, REEST, BAD = PeerState.GOOD, PeerState.DISCONNECTED, PeerState.REESTABLISHING, PeerState.BAD


class _Kit(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.kit = ChannelKit(self, n_peers=4)
        self.me = self.kit.me

    def chan(self, *a, **kw):
        return self.kit.chan(*a, **kw)

    def recv_rows(self, deltas=None):
        bd = self.me.can_receive_breakdown(deltas)
        self.assertEqual(self.me.num_sats_can_receive(deltas), bd.total)
        return bd, {r.channel_id: r for r in bd.rows}

    def snapshot(self):
        lightning = self.me.lightning_breakdown()
        can_send = self.me.can_send_breakdown()
        can_receive = self.me.can_receive_breakdown()
        return MoneySnapshot(lightning=lightning, can_send=can_send, can_receive=can_receive,
                             cards=self.me.explain_cards(can_send, can_receive))


class TestReceiveEqualsCore(_Kit):
    """E-r: the breakdown's total == num_sats_can_receive(deltas) on the same channels (recv_rows asserts it)."""

    async def test_no_channels(self):
        bd, _rows = self.recv_rows()
        self.assertEqual((Decimal(0), None, ()), (bd.total, bd.largest, bd.rows))

    async def test_the_falsifiers_wallet_and_deltas(self):
        alice = self.chan(0, local_msat=640_000 * SAT, remote_msat=360_000 * SAT, recv_reserve_sat=10_000)
        bob = self.chan(1, local_msat=236_500_480, remote_msat=163_499_520, recv_reserve_sat=4_000)
        carol = self.chan(2, local_msat=312_000 * SAT, remote_msat=208_000 * SAT, peer_state=DISC)
        bd, rows = self.recv_rows()
        # by hand: the node's side less the reserve we require (the user opened them: no fees on the node's side)
        self.assertEqual(Decimal(350_000), bd.total)
        self.assertEqual(alice.channel_id, bd.largest)
        self.assertEqual(159_499_520, rows[bob.channel_id].gives_msat)
        self.assertEqual((True, True, True), (rows[alice.channel_id].counted, rows[alice.channel_id].selected,
                                              rows[alice.channel_id].largest))
        self.assertEqual((False, False, False), (rows[carol.channel_id].counted, rows[carol.channel_id].selected,
                                                 rows[carol.channel_id].largest))
        # deltas (as the swaps pass them): added when <= available_to_spend(LOCAL), zeroed above it; on a channel the
        # code does not select they do nothing
        self.recv_rows({bob: 10 ** 9})       # above bob's available_to_spend(LOCAL): zeroed
        self.recv_rows({carol: 100_000})
        # 200 000 is below what bob can send (236 500.480 less its fees), so it is added: 159 499.520 + 200 000 makes
        # bob the largest
        self.assertGreater(bob.available_to_spend(LOCAL), 200_000 * SAT)
        bd, rows = self.recv_rows({bob: 200_000})
        self.assertEqual(bob.channel_id, bd.largest)
        self.assertEqual(159_499_520 + 200_000 * SAT, rows[bob.channel_id].gives_msat)
        bd, rows = self.recv_rows({bob: 10 ** 9})
        self.assertEqual((alice.channel_id, 159_499_520), (bd.largest, rows[bob.channel_id].gives_msat))

    async def test_msat_fractions(self):
        self.chan(0, local_msat=100_000_123, remote_msat=99_999_877)
        bd, _rows = self.recv_rows()
        self.assertEqual(Decimal('99999.877'), bd.total)

    async def test_a_candidate_the_cutoff_drops(self):
        """R2: the 0.2 cut-off of get_channels_for_receiving (lnworker.py:4799-4803) drops the 3rd of 400 000 / 100 000
        / 50 000 sat (50 000 < 0.2 x 500 000): counted (a candidate, design 5.2), not selected, not the largest; the
        total is the core's. (The cut-off keeps the k-th channel only while v_k >= 0.2 x (the sum before it) >= 0.2 x
        (k - 1) x v_k, so while every channel can take something (v_k > 0) at most 6 are selected; channels that can
        take nothing pass the cut-off and the cap of 10 binds: test_the_cap_of_ten — review A, finding 5.)"""
        big = self.chan(0, local_msat=100_000 * SAT, remote_msat=400_000 * SAT)
        mid = self.chan(1, local_msat=100_000 * SAT, remote_msat=100_000 * SAT)
        small = self.chan(2, local_msat=150_000 * SAT, remote_msat=50_000 * SAT)   # (a channel >= 200 000 sat)
        bd, rows = self.recv_rows()
        self.assertEqual(Decimal(400_000), bd.total)
        self.assertEqual((True, True, True), (rows[big.channel_id].counted, rows[big.channel_id].selected,
                                              rows[big.channel_id].largest))
        self.assertEqual((True, True, False), (rows[mid.channel_id].counted, rows[mid.channel_id].selected,
                                               rows[mid.channel_id].largest))
        self.assertEqual((True, False, False), (rows[small.channel_id].counted, rows[small.channel_id].selected,
                                                rows[small.channel_id].largest))
        self.assertEqual(50_000 * SAT, rows[small.channel_id].gives_msat)
        # with a delta on the dropped one the core still ignores it (not selected): the totals agree
        self.recv_rows({small: 40_000})

    async def test_the_cap_of_ten(self):
        """R2's cap of 10 (lnworker.py get_channels_for_receiving: `channels[:10]`; review A, finding 5): 11 open
        channels whose node side is 0 all pass the 0.2 cut-off (0 >= 0.2 x 0), 10 are selected; the 11th is counted
        (a candidate, design 5.2) and not selected; the total is the core's 0"""
        for i in range(11):
            self.chan(i % 4, local_msat=250_000 * SAT, remote_msat=0)
        self.assertEqual(10, len(self.me.get_channels_for_receiving()))
        bd, _rows = self.recv_rows()
        self.assertEqual(Decimal(0), bd.total)
        self.assertEqual((11, 10), (sum(r.counted for r in bd.rows), sum(r.selected for r in bd.rows)))


class TestReceiveReasons(_Kit):
    """C-r: each row of table 5.2's receive column on a real channel; the amount is the channel's own
    available_to_spend(REMOTE)."""

    async def test_every_row_of_the_column(self):
        made = {}
        mk = lambda **kw: self.chan(len(made) % 4, local_msat=200_000 * SAT, remote_msat=200_000 * SAT, **kw)
        for name, kw in (('ok', {}), ('closed', dict(state=ChannelState.CLOSED)),
                         ('closing_out', dict(state=ChannelState.CLOSING)),
                         ('force', dict(state=ChannelState.FORCE_CLOSING)),
                         ('shutdown', dict(state=ChannelState.SHUTDOWN)),
                         ('opening', dict(state=ChannelState.OPENING)),
                         ('connecting', dict(peer_state=REEST)), ('offline', dict(peer_state=DISC)),
                         ('bad', dict(peer_state=BAD)), ('frozen_r', {}), ('frozen_s', {}),
                         ('fclose_offline', dict(peer_state=DISC)), ('fclose_counted', {}),
                         ('redeemed', dict(state=ChannelState.REDEEMED))):
            made[name] = mk(**kw)
        made['frozen_r'].set_frozen_for_receiving(True)
        made['frozen_s'].set_frozen_for_sending(True)
        made['fclose_offline'].unconfirmed_closing_txid = '01' * 32
        made['fclose_counted'].unconfirmed_closing_txid = '02' * 32
        expected = {   # design 5.2, receive column: (reason, counted)
            'ok': ('ok', True), 'closed': ('closed', False), 'closing_out': ('closing_out', False),
            'force': ('closing_out', False), 'shutdown': ('closing_in', False), 'opening': ('opening', False),
            'connecting': ('connecting', False), 'offline': ('offline', False), 'bad': ('offline', False),
            'frozen_r': ('frozen_r', False), 'frozen_s': ('ok', True),     # row 8: "by its own flag"
            'fclose_offline': ('closing_in', False), 'fclose_counted': ('ok', True),
        }
        _bd, rows = self.recv_rows()
        self.assertNotIn(made['redeemed'].channel_id, rows)
        for name, (reason, counted) in expected.items():
            ch = made[name]
            with self.subTest(channel=name):
                r = rows[ch.channel_id]
                self.assertEqual((reason, counted), (r.reason, r.counted))
                self.assertEqual(ch.available_to_spend(REMOTE), r.gives_msat)
                self.assertEqual(name == 'fclose_counted', r.closing_note)

    async def test_trampoline_does_not_matter(self):
        a = self.chan(0, local_msat=100_000 * SAT, remote_msat=300_000 * SAT)
        c = self.chan(2, local_msat=100_000 * SAT, remote_msat=200_000 * SAT)   # not a trampoline peer
        self.kit.trampoline(trampoline_peers=(0,))
        _bd, rows = self.recv_rows()
        self.assertEqual([('ok', True), ('ok', True)], [(rows[x.channel_id].reason, rows[x.channel_id].counted)
                                                         for x in (a, c)])

    async def test_a_failing_label_leaves_the_amounts(self):
        self.chan(0, local_msat=100_000 * SAT, remote_msat=300_000 * SAT)
        self.chan(1, local_msat=100_000 * SAT, remote_msat=200_000 * SAT, peer_state=DISC)

        def boom(*a, **kw):
            raise RuntimeError('label')
        self.me._explain_recv_reason = boom
        self.me._explain_recv_hold = boom
        bd, rows = self.recv_rows()
        self.assertEqual(Decimal(300_000), bd.total)
        self.assertEqual({('other', '')}, {(r.reason, r.hold) for r in bd.rows})


class TestReceiveHold(_Kit):
    """H-r: 5.3 mirrored for receiving on real channels; the sub-line terms of the receive window by hand."""

    def recv_map(self):
        return {r['id']: r for r in explain_can_receive(self.me.can_receive_breakdown(), names={}, order=[])['rows']}

    async def test_codes_and_terms(self):
        # the node's side 300 000, an incoming payment of 20 000 in flight, our reserve 3 000 (the node's 1 000)
        flight = self.chan(0, local_msat=100_000 * SAT, remote_msat=300_000 * SAT, reserve_sat=1_000,
                           recv_reserve_sat=3_000)
        self.kit.htlc_in(flight, 20_000 * SAT)
        # the node opened it: it pays the channel's fees from its side ("fees" > 0)
        theirs = self.chan(1, local_msat=100_000 * SAT, remote_msat=300_000 * SAT, initiator=False,
                           recv_reserve_sat=3_000)
        # our own limit per payment 90 000 (the smaller of the two limits holds receiving)
        limit = self.chan(2, local_msat=100_000 * SAT, remote_msat=300_000 * SAT, our_limit_msat=90_000 * SAT)
        below = self.chan(3, local_msat=300_000 * SAT, remote_msat=2_000 * SAT, recv_reserve_sat=3_000)
        slots = self.chan(0, local_msat=100_000 * SAT, remote_msat=300_000 * SAT, max_htlcs=1)
        self.kit.htlc_in(slots, 1_000 * SAT)
        # we opened it and kept almost nothing: we cannot pay the fee of one more HTLC output (the dust path)
        short = self.chan(1, local_msat=1_000 * SAT, remote_msat=399_000 * SAT)
        _bd, rows = self.recv_rows()
        holds = {name: rows[ch.channel_id].hold for name, ch in (('flight', flight), ('theirs', theirs),
                                                                  ('limit', limit), ('below', below),
                                                                  ('slots', slots), ('short', short))}
        self.assertEqual(dict(flight='bal', theirs='bal', limit='peer', below='below', slots='slots', short='short'),
                         holds)
        m = self.recv_map()
        f = m[flight.channel_id.hex()]
        # 300 000 - 20 000 - 3 000 = 277 000, no fees (the user opened it)
        self.assertEqual(('bal', 300_000, 20_000, 3_000, 0, 277_000), (f['hold'], f['R'], f['P'], f['r'], f['f'],
                                                                       f['amount']))
        self.assertEqual(flight.available_to_spend(REMOTE) // SAT, f['amount'])
        t = m[theirs.channel_id.hex()]
        self.assertEqual((300_000, 0, 3_000), (t['R'], t['P'], t['r']))
        self.assertGreaterEqual(t['f'], 660)    # the node opened it: anchors 2 x 330 sat at least
        self.assertEqual(t['amount'], t['R'] - t['P'] - t['r'] - t['f'])
        self.assertEqual((300_000, 90_000, 90_000), (m[limit.channel_id.hex()]['R'], m[limit.channel_id.hex()]['N'],
                                                     m[limit.channel_id.hex()]['amount']))
        self.assertEqual(0, m[slots.channel_id.hex()]['amount'])
        self.assertEqual((2_000, 3_000, 0), (m[below.channel_id.hex()]['R'], m[below.channel_id.hex()]['r'],
                                             m[below.channel_id.hex()]['amount']))


class TestCards(_Kit):
    """K1-K4c, H-s, R7: the card of a channel's window — its terms against the fixture, the guard against a torn
    read, the accepted residual, one hold function per side."""

    async def test_k1_terms_against_the_fixture(self):
        # the node opened it (no fees on our side), our side 300 000, an outgoing payment 50 000 in flight, the
        # reserve the node requires 2 000, the node's limit 200 000: by balance 300 000 - 50 000 - 2 000 = 248 000;
        # the limit left 200 000 - 50 000 = 150 000: the smaller holds
        ch = self.chan(0, local_msat=300_000 * SAT, remote_msat=100_000 * SAT, initiator=False, reserve_sat=2_000,
                       peer_limit_msat=200_000 * SAT)
        self.kit.htlc_out(ch, 50_000 * SAT)
        bal = self.chan(1, local_msat=300_000 * SAT, remote_msat=100_000 * SAT, initiator=False, reserve_sat=2_000)
        self.kit.htlc_out(bal, 50_000 * SAT)
        # receive: we opened it (no fees on the node's side), the node's side 250 000, an incoming 30 000, our reserve
        # 4 000: 250 000 - 30 000 - 4 000 = 216 000
        rcv = self.chan(2, local_msat=150_000 * SAT, remote_msat=250_000 * SAT, recv_reserve_sat=4_000)
        self.kit.htlc_in(rcv, 30_000 * SAT)
        cards = self.snapshot().cards
        c = cards[ch.channel_id].send
        self.assertEqual(('peer', 300_000 * SAT, 50_000 * SAT, 2_000 * SAT, 248_000 * SAT, 0, 150_000 * SAT,
                          150_000 * SAT),
                         (c.hold, c.committed_msat, c.in_flight_msat, c.reserve_msat, c.by_balance_msat, c.fees_msat,
                          c.limit_msat, c.gives_msat))
        self.assertEqual(ch.available_to_spend(LOCAL), c.gives_msat)
        b = cards[bal.channel_id].send
        self.assertEqual(('bal', 300_000 * SAT, 50_000 * SAT, 2_000 * SAT, 248_000 * SAT, 0, 248_000 * SAT),
                         (b.hold, b.committed_msat, b.in_flight_msat, b.reserve_msat, b.by_balance_msat, b.fees_msat,
                          b.gives_msat))
        self.assertEqual(bal.available_to_spend(LOCAL), b.gives_msat)
        r = cards[rcv.channel_id].recv
        self.assertEqual(('bal', 250_000 * SAT, 30_000 * SAT, 4_000 * SAT, 216_000 * SAT, 0, 216_000 * SAT),
                         (r.hold, r.committed_msat, r.in_flight_msat, r.reserve_msat, r.by_balance_msat, r.fees_msat,
                          r.gives_msat))
        self.assertEqual(rcv.available_to_spend(REMOTE), r.gives_msat)
        # the user opened it: the fees are on the sender's side (ours) when sending, F > 0 and the sum exact
        own = self.chan(3, local_msat=300_000 * SAT, remote_msat=100_000 * SAT, reserve_sat=2_000)
        o = self.snapshot().cards[own.channel_id].send
        self.assertGreaterEqual(o.fees_msat, 660 * SAT)
        self.assertEqual(own.available_to_spend(LOCAL), o.gives_msat)
        self.assertEqual(o.by_balance_msat,
                         o.committed_msat - o.in_flight_msat - o.reserve_msat - o.fees_msat)

    async def test_k2_by_balance_is_the_twin_without_the_limit(self):
        """K2 + R7: B of a channel held by the node's limit == available_to_spend of an identical channel without the
        limit — counted and NOT counted (offline), opened by us and by the node, sending and receiving."""
        for initiator in (True, False):
            for peer_state in (GOOD, DISC):
                kw = dict(local_msat=400_000 * SAT, remote_msat=300_000 * SAT, initiator=initiator, reserve_sat=3_000,
                          recv_reserve_sat=2_000, peer_state=peer_state)
                limited = self.chan(0, peer_limit_msat=120_000 * SAT, our_limit_msat=110_000 * SAT, **kw)
                twin = self.chan(1, add=False, **kw)
                cards = self.snapshot().cards
                s, r = cards[limited.channel_id].send, cards[limited.channel_id].recv
                with self.subTest(initiator=initiator, peer_state=peer_state):
                    self.assertEqual(('peer', 'peer'), (s.hold, r.hold))
                    self.assertEqual(twin.available_to_spend(LOCAL), s.by_balance_msat)
                    self.assertEqual(twin.available_to_spend(REMOTE), r.by_balance_msat)
                    self.assertEqual((120_000 * SAT, 110_000 * SAT), (s.gives_msat, r.gives_msat))
                    if not initiator:   # the node opened it: nothing deducted on our side for sending
                        self.assertEqual(0, s.fees_msat)
                        self.assertEqual(400_000 * SAT - 3_000 * SAT, s.by_balance_msat)
                    else:               # we opened it: nothing deducted on the node's side for receiving
                        self.assertEqual(0, r.fees_msat)
                        self.assertEqual(300_000 * SAT - 2_000 * SAT, r.by_balance_msat)
                self.me._channels.pop(limited.channel_id)

    async def test_k3_the_view_leaves_the_channel_untouched(self):
        ch = self.chan(0, local_msat=400_000 * SAT, remote_msat=300_000 * SAT, peer_limit_msat=120_000 * SAT)
        before = (ch.available_to_spend(LOCAL), ch.remaining_max_inflight(REMOTE, strict=True), ch.htlc_slots_left(LOCAL))
        self.assertEqual('peer', self.snapshot().cards[ch.channel_id].send.hold)
        self.assertNotIn('remaining_max_inflight', vars(ch))
        self.assertNotIn('htlc_slots_left', vars(ch))
        self.assertEqual(before, (ch.available_to_spend(LOCAL), ch.remaining_max_inflight(REMOTE, strict=True),
                                  ch.htlc_slots_left(LOCAL)))

    async def test_k4_a_torn_read_shows_no_arithmetic(self):
        """K4 (plan v2 E7, D11): an HTLC added between the amount (read once, in the breakdown) and the parts (read
        after it): the free side the parts see is lower, F would be negative — the card shows no arithmetic"""
        ch = self.chan(0, local_msat=300_000 * SAT, remote_msat=100_000 * SAT, initiator=False, reserve_sat=2_000,
                       peer_state=DISC)   # not sending: its parts are read by explain_cards itself
        can_send, can_receive = self.me.can_send_breakdown(), self.me.can_receive_breakdown()
        true = ch.balance_minus_outgoing_htlcs
        ch.balance_minus_outgoing_htlcs = lambda whose, **kw: true(whose, **kw) - (50_000 * SAT if whose == LOCAL else 0)
        c = self.me.explain_cards(can_send, can_receive)[ch.channel_id].send
        self.assertEqual((None, None), (c.by_balance_msat, c.fees_msat))
        self.assertEqual(298_000 * SAT, c.gives_msat)
        self.assertLess(c.committed_msat - c.in_flight_msat - c.reserve_msat - c.gives_msat, 0)  # what it would show

    async def test_k4c_a_tear_in_the_limit(self):
        """K4c (plan v2 D11, V24; review A, finding 2): the guard's other face — an outgoing HTLC of 50 000 lands
        between the amount (the breakdown: the node's limit 120 000 holds it) and the parts (read after it): the
        limit the parts see is 70 000, the free side is still above the amount, so P >= 0 and F >= 0 — only "the
        smaller of the two" (min(B, N) != gives) sees the tear; the card shows no arithmetic"""
        ch = self.chan(0, local_msat=400_000 * SAT, remote_msat=300_000 * SAT, reserve_sat=3_000,
                       peer_limit_msat=120_000 * SAT)
        ch.set_frozen_for_sending(True)   # not sending: its parts are read by explain_cards itself
        can_send, can_receive = self.me.can_send_breakdown(), self.me.can_receive_breakdown()
        self.assertEqual(120_000 * SAT, {r.channel_id: r for r in can_send.rows}[ch.channel_id].gives_msat)
        self.kit.htlc_out(ch, 50_000 * SAT)
        self.assertEqual(70_000 * SAT, ch.available_to_spend(LOCAL))   # the tear is real
        c = self.me.explain_cards(can_send, can_receive)[ch.channel_id].send
        self.assertEqual(('bal', 120_000 * SAT, 50_000 * SAT, 70_000 * SAT),
                         (c.hold, c.gives_msat, c.in_flight_msat, c.limit_msat))
        # the other two terms pass: 400 000 - 50 000 - 3 000 - 120 000 >= 0
        self.assertGreaterEqual(c.committed_msat - c.in_flight_msat - c.reserve_msat - c.gives_msat, 0)
        self.assertEqual((None, None), (c.by_balance_msat, c.fees_msat))

    async def test_k4b_the_accepted_residual(self):
        """K4b (re-check R6, the coordinator's option (a)): an HTLC that FAILS between the reads raises the free side
        the parts see — the residual plan v2 V24 accepts (transient: the HTLC's failure raises a channel event, the
        next snapshot is whole). Measured, both faces: a channel the user opened shows its "channel fees" larger by
        exactly that HTLC (the sum still adds up, the guard passes); one the node opened shows the hold 'short' (a
        wrong word, no arithmetic). If this cell turns red, the residual changed: re-decide it, do not paste numbers."""
        for initiator, hold in ((True, 'bal'), (False, 'short')):
            ch = self.chan(0, local_msat=300_000 * SAT, remote_msat=100_000 * SAT, initiator=initiator,
                           reserve_sat=2_000)
            self.kit.htlc_out(ch, 50_000 * SAT)
            ch.set_frozen_for_sending(True)   # not sending: its parts are read by explain_cards itself
            can_send, can_receive = self.me.can_send_breakdown(), self.me.can_receive_breakdown()
            whole = self.me.explain_cards(can_send, can_receive)[ch.channel_id].send
            true = ch.balance_minus_outgoing_htlcs
            ch.balance_minus_outgoing_htlcs = \
                lambda whose, true=true, **kw: true(whose, **kw) + (50_000 * SAT if whose == LOCAL else 0)
            torn = self.me.explain_cards(can_send, can_receive)[ch.channel_id].send
            with self.subTest(initiator=initiator):
                self.assertEqual(('bal', 50_000 * SAT), (whole.hold, whole.in_flight_msat))
                self.assertEqual((hold, 0, whole.gives_msat), (torn.hold, torn.in_flight_msat, torn.gives_msat))
                if initiator:
                    self.assertEqual(whole.fees_msat + 50_000 * SAT, torn.fees_msat)
                    self.assertEqual(torn.by_balance_msat,
                                     torn.committed_msat - torn.in_flight_msat - torn.reserve_msat - torn.fees_msat)
                else:
                    self.assertEqual(0, whole.fees_msat)
                    self.assertEqual((None, None), (torn.by_balance_msat, torn.fees_msat))
            self.me._channels.pop(ch.channel_id)

    async def test_hs_one_send_hold_function(self):
        """H-s (plan v2 E14): the send card of a SENDING channel carries exactly its can_send row's hold and parts"""
        self.chan(0, local_msat=640_000 * SAT, remote_msat=360_000 * SAT, peer_limit_msat=450_000 * SAT,
                  reserve_sat=10_000)
        self.chan(1, local_msat=236_500_480, remote_msat=163_499_520, reserve_sat=4_000)
        f = self.chan(2, local_msat=64_500 * SAT, remote_msat=135_500 * SAT, initiator=False, reserve_sat=1_000)
        self.kit.htlc_out(f, 20_000 * SAT)
        snap = self.snapshot()
        sending = [r for r in snap.can_send.rows if r.sending]
        self.assertEqual(3, len(sending))
        for r in sending:
            c = snap.cards[r.channel_id].send
            with self.subTest(channel=r.channel_id.hex()[:8]):
                self.assertEqual((r.hold, r.committed_msat, r.committed_msat - r.free_msat, r.reserve_sat * SAT,
                                  r.limit_msat, r.gives_msat),
                                 (c.hold, c.committed_msat, c.in_flight_msat, c.reserve_msat, c.limit_msat,
                                  c.gives_msat))

    async def test_a_failing_card_is_none(self):
        ch = self.chan(0, local_msat=300_000 * SAT, remote_msat=100_000 * SAT, peer_state=DISC)

        def boom(*a, **kw):
            raise RuntimeError('card')
        self.me._explain_hold = boom
        can_send, can_receive = self.me.can_send_breakdown(), self.me.can_receive_breakdown()
        cards = self.me.explain_cards(can_send, can_receive)
        self.assertIsNone(cards[ch.channel_id].send)
        self.assertIsNotNone(cards[ch.channel_id].recv)


class TestChannelStatus(_Kit):
    """F1: the map of a channel's windows and fields (explain_channel) — the Local status, the reasons, the field
    codes — per state, written by hand from design 4.4 / 5.2, plan v2 D7 and re-check R1."""

    async def test_every_state(self):
        made = {}
        mk = lambda **kw: self.chan(len(made) % 4, local_msat=200_000 * SAT, remote_msat=200_000 * SAT, **kw)
        for name, kw in (('ok', {}), ('closed', dict(state=ChannelState.CLOSED)),
                         ('closing_out', dict(state=ChannelState.CLOSING)),
                         ('shutdown', dict(state=ChannelState.SHUTDOWN)),
                         ('opening', dict(state=ChannelState.OPENING)),
                         ('connecting', dict(peer_state=REEST)), ('offline', dict(peer_state=DISC)),
                         ('frozen_s', {}), ('frozen_r', {}),
                         ('fclose_offline', dict(peer_state=DISC)), ('fclose_frozen', {}), ('fclose_counted', {}),
                         ('redeemed', dict(state=ChannelState.REDEEMED))):
            made[name] = mk(**kw)
        made['frozen_s'].set_frozen_for_sending(True)
        made['frozen_r'].set_frozen_for_receiving(True)
        made['fclose_frozen'].set_frozen_for_sending(True)
        for name in ('fclose_offline', 'fclose_frozen', 'fclose_counted'):
            made[name].unconfirmed_closing_txid = '03' * 32
        # (Local status, send reason, send field, recv reason, recv field)
        expected = {
            'ok': ('open', 'ok', '', 'ok', ''),
            'closed': ('closed', 'closed', 'notopen', 'closed', 'notopen'),
            'closing_out': ('closing_out', 'closing_out', 'notopen', 'closing_out', 'notopen'),
            'shutdown': ('closing_in', 'closing_in', 'closing', 'closing_in', 'closing'),
            'opening': ('opening', 'opening', 'notopen', 'opening', 'notopen'),
            'connecting': ('open', 'connecting', 'connecting', 'connecting', 'connecting'),
            'offline': ('open', 'offline', 'offline', 'offline', 'offline'),
            'frozen_s': ('open', 'frozen', 'frozen', 'ok', ''),
            'frozen_r': ('open', 'frozen_recv', '', 'frozen_r', 'frozen'),
            # R1: OPEN + the peer's closing tx, not sending (offline / frozen): Local "closing", the fields "closing"
            'fclose_offline': ('closing_in', 'closing_in', 'closing', 'closing_in', 'closing'),
            'fclose_frozen': ('closing_in', 'closing_in', 'closing', 'ok', ''),
            'fclose_counted': ('closing_in', 'ok', '', 'ok', ''),
        }
        snap = self.snapshot()
        self.assertEqual({}, explain_channel(snap, made['redeemed'].channel_id))
        for name, (local, s_reason, s_field, r_reason, r_field) in expected.items():
            m = explain_channel(snap, made[name].channel_id)
            with self.subTest(channel=name):
                self.assertEqual((local, s_reason, s_field, r_reason, r_field),
                                 (m['local']['status'], m['send']['reason'], m['send']['field'],
                                  m['recv']['reason'], m['recv']['field']))
                self.assertEqual(made[name].available_to_spend(LOCAL), m['send']['gives'])
                self.assertEqual(made[name].available_to_spend(REMOTE), m['recv']['gives'])
        self.assertTrue(explain_channel(snap, made['fclose_counted'].channel_id)['send']['closingNote'])
        self.assertTrue(explain_channel(snap, made['fclose_frozen'].channel_id)['recv']['closingNote'])

    async def test_a_label_error_never_moves_a_channel_into_lightning(self):
        """E11 + R1: with every label failing (reason 'other'), the Local status comes from where the amount pass put
        the channel and its state: CLOSED / CLOSING stay out of Lightning, an opening channel stays 'opening'"""
        closed = self.chan(0, local_msat=200_000 * SAT, remote_msat=200_000 * SAT, state=ChannelState.CLOSED)
        closing = self.chan(1, local_msat=200_000 * SAT, remote_msat=200_000 * SAT, state=ChannelState.CLOSING)
        opening = self.chan(2, local_msat=200_000 * SAT, remote_msat=200_000 * SAT, state=ChannelState.OPENING)
        fclose = self.chan(3, local_msat=200_000 * SAT, remote_msat=200_000 * SAT, peer_state=DISC)
        fclose.unconfirmed_closing_txid = '04' * 32

        def boom(*a, **kw):
            raise RuntimeError('label')
        self.me._explain_reason = boom
        self.me._explain_recv_reason = boom
        snap = self.snapshot()
        got = {n: explain_channel(snap, c.channel_id)['local']['status']
               for n, c in (('closed', closed), ('closing', closing), ('opening', opening), ('fclose', fclose))}
        # the peer's force-close is a word of a label: lost, and 'open' is still true (the money IS in Lightning)
        self.assertEqual(dict(closed='closed', closing='closing_out', opening='opening', fclose='open'), got)

    def test_field_codes(self):
        """the field code of every reason, by hand (plan v1 D7)"""
        send = {r: channel_field_code('send', r) for r in ('ok', 'frozen_recv', 'tramp_other', 'other', 'offline',
                                                             'connecting', 'frozen', 'tramp', 'closing_in', 'opening',
                                                             'closing_out', 'closed')}
        self.assertEqual(dict(ok='', frozen_recv='', tramp_other='', other='', offline='offline',
                              connecting='connecting', frozen='frozen', tramp='trampoline', closing_in='closing',
                              opening='notopen', closing_out='notopen', closed='notopen'), send)
        recv = {r: channel_field_code('recv', r) for r in ('ok', 'other', 'frozen_r', 'offline', 'connecting',
                                                             'closing_in', 'opening', 'closing_out', 'closed')}
        self.assertEqual(dict(ok='', other='', frozen_r='frozen', offline='offline', connecting='connecting',
                              closing_in='closing', opening='notopen', closing_out='notopen', closed='notopen'), recv)


def _rrow(cid, gives, *, committed=None, free=None, reserve=0, hold='bal', counted=True, largest=False,
          reason='ok', remote=None):
    committed = gives + reserve * SAT if committed is None else committed
    return ExplainRecvRow(channel_id=bytes([cid]) * 32, node_id=bytes([cid]) * 33, state=ChannelState.OPEN,
                          gives_msat=gives, local_msat=0, remote_msat=committed if remote is None else remote,
                          counted=counted, selected=counted, largest=largest, reason=reason, hold=hold,
                          committed_msat=committed, free_msat=committed if free is None else free, reserve_sat=reserve,
                          limit_msat=gives if hold == 'peer' else 10 ** 12)


class TestReceiveRounding(ElectrumTestCase):
    """R-r (O3 for receiving): rows down to the sat, the total = the largest row = the page figure, the mark on one."""

    def test_model_three_channels(self):
        # model.py W3: alice 360 000 000 - 10 000 000 = 350 000 000 msat; bob 163 499 520 - 4 000 000 = 159 499 520
        rows = [_rrow(1, 350_000_000, committed=360_000_000, reserve=10_000, largest=True),
                _rrow(2, 159_499_520, committed=163_499_520, reserve=4_000),
                _rrow(3, 0, counted=False, reason='offline', remote=208_000_000, hold='')]
        bd = CanReceiveBreakdown(rows=tuple(rows), total=Decimal(350_000), largest=bytes([1]) * 32, backups=0)
        m = explain_can_receive(bd, names={}, order=[])
        got = [(r['amount'], r['right'], r['largest'], r.get('R'), r.get('r'), r.get('f')) for r in m['rows']]
        self.assertEqual([(350_000, '', True, 360_000, 10_000, 0), (159_499, '', False, 163_499, 4_000, 0),
                          (None, 'not_counted', False, 208_000, 0, 0)], got)
        self.assertEqual((350_000, 2, 3), (m['total'], m['counted'], m['channels']))

    def test_fractions_and_the_largest_of_equals(self):
        # two rows of 100 000.999 sat: both shown 100 000, the total 100 000 (floor of the max); the mark on the one
        # the core marks (the first selected of equals)
        rows = [_rrow(1, 100_000_999), _rrow(2, 100_000_999, largest=True)]
        bd = CanReceiveBreakdown(rows=tuple(rows), total=Decimal('100000.999'), largest=bytes([2]) * 32, backups=0)
        m = explain_can_receive(bd, names={}, order=[])
        self.assertEqual([(100_000, False), (100_000, True)], [(r['amount'], r['largest']) for r in m['rows']])
        self.assertEqual(100_000, m['total'])
        for r in m['rows']:
            self.assertEqual(r['amount'], r['R'] - r['P'] - r['r'] - r['f'])
            self.assertGreaterEqual(r['f'], 0)

    def test_nothing_to_receive_marks_nothing(self):
        bd = CanReceiveBreakdown(rows=(_rrow(1, 0, largest=True),), total=Decimal(0), largest=bytes([1]) * 32,
                                 backups=0)
        m = explain_can_receive(bd, names={}, order=[])
        self.assertEqual((0, False), (m['total'], m['rows'][0]['largest']))

    def test_order_kept(self):
        """O-r (design 4.5): the rows keep the places they had when the window opened"""
        rows = [_rrow(1, 100_000_000), _rrow(2, 300_000_000, largest=True)]
        bd = CanReceiveBreakdown(rows=tuple(rows), total=Decimal(300_000), largest=bytes([2]) * 32, backups=0)
        first = [r['id'] for r in explain_can_receive(bd, names={}, order=[])['rows']]
        self.assertEqual([bytes([2]).hex() * 32, bytes([1]).hex() * 32], first)
        rows2 = [_rrow(1, 400_000_000, largest=True), _rrow(2, 300_000_000)]
        bd2 = CanReceiveBreakdown(rows=tuple(rows2), total=Decimal(400_000), largest=bytes([1]) * 32, backups=0)
        self.assertEqual(first, [r['id'] for r in explain_can_receive(bd2, names={}, order=first)['rows']])


# sha256 of the source text of the functions the cards lean on, at the base 27e4633160dd487a83e5333ea721b83275f48aef
# (their def line to their last line, inspect.getsource)
BASE_SOURCES = {
    (Channel, 'available_to_spend'): '56d2fec5cf4d7c3a4ad66ad873eea724197466bc45b310430f96eca00c8da355',
    (Channel, 'remaining_max_inflight'): '51cb20bfcabc68ee23af16c339aaecfab353469b72d9ce0af6002c513c7a239e',
    (Channel, 'htlc_slots_left'): '452037dd3b9894998965851fafebacc7cabeb885e1e9bb1b3c62e6a8721b7f25',
    (LNWallet, 'can_send_breakdown'): '0bec2accf71724763a717d2c985130eb5992ea401029cda49a539ccf423a74d7',
    (LNWallet, 'lightning_breakdown'): '48f10e428365024e0f4b90da4de79d619fb2334a319be3adea5e346e3d2b903f',
    (LNWallet, '_explain_hold'): '662a21ca0a49c6801563118129c6e0730be4e2fe39b63cffdd25d02cb1cb7b54',
    (LNWallet, '_explain_reason'): '3cceb278b1538b4c259cb3a8eb8679bfc99a0558224b8f98ca39712951370b4e',
    (LNWallet, '_explain_label'): '24b8cefc47c05849a5de4c3b56e71a530db694616bec94d7edda9d2f99ef80c4',
}


class TestCardsLeanOn(ElectrumTestCase):
    """L3 (linter: reads the product's source as text through inspect.getsource): the channel's formula the lifted
    view runs (it must still read the limit and the slots through `self`), and part A's functions the cards reuse,
    byte-identical to the base — a change there re-opens plan v2 D1 / E14."""

    def test_sources(self):
        """linter"""
        now = {(cls.__name__, name): hashlib.sha256(inspect.getsource(getattr(cls, name)).encode()).hexdigest()
               for cls, name in BASE_SOURCES}
        print('L3', now)
        self.assertEqual({(c.__name__, n): h for (c, n), h in BASE_SOURCES.items()}, now)
        src = inspect.getsource(Channel.available_to_spend)
        self.assertIn('self.remaining_max_inflight(receiver, strict=True)', src)
        self.assertIn('self.htlc_slots_left(sender)', src)
