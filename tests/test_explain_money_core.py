"""Platurum, track explain-money-a (BR-156, plan v2): the core breakdowns behind the "Lightning" and "Can send" windows,
and the rounding of the "Right now" block.

Where the expected values come from (never from the code under test):
- E: the unchanged core functions num_sats_can_send(deltas) / get_balance() / get_balance(frozen=True) — a second
  implementation of the same figures (the breakdowns copy their loop; these cells tie the copies together);
- C: the reason codes written by hand from design-v2 table 5.2 (its "Lightning" and "Can send" columns), and the row
  amounts from the channel's own available_to_spend(LOCAL) / balance(LOCAL);
- R: the sample wallets of design-v2 mockups-v2/src/model.py (the design's second implementation of O2-O4), copied as
  literals, and hand arithmetic written next to each case;
- N: the next-step rule of design-v2 4.4 / plan v2 D7, with N taken from the core after the offline peer is made good;
- L2 (linter: reads product source as text through inspect.getsource): the six core functions the track must not
  change, by the sha256 of their source at the base a28ee1c67.

Behaviour cells run on REAL channels (tests/lnhelpers.create_test_channels between MockLNWallet wallets); the rounding
cells on breakdown objects built from the model.py samples.
"""
import hashlib
import inspect
import random
from decimal import Decimal

from electrum.lnchannel import ChannelState, PeerState
from electrum.lnutil import LOCAL, REMOTE
from electrum.lnworker import LNWallet, CanSendBreakdown, ExplainChannelRow, LightningBreakdown
from electrum.gui.qml.qewallet import (explain_apportion, explain_can_send, explain_lightning, _explain_order)

from . import ElectrumTestCase
from .explain_money_helpers import ChannelKit

SAT = 1000
GOOD, DISC, REEST, BAD = PeerState.GOOD, PeerState.DISCONNECTED, PeerState.REESTABLISHING, PeerState.BAD


class _Kit(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.kit = ChannelKit(self)
        self.me = self.kit.me

    def chan(self, *a, **kw):
        return self.kit.chan(*a, **kw)

    def assert_core_equal(self, deltas=None):
        cs = self.me.can_send_breakdown(deltas)
        self.assertEqual(self.me.num_sats_can_send(deltas), cs.total)
        ln = self.me.lightning_breakdown()
        self.assertEqual(self.me.get_balance(), ln.total)
        self.assertEqual(self.me.get_balance(frozen=True), ln.frozen_total)
        return cs, ln


class TestBreakdownEqualsCore(_Kit):
    """E1-E3: the breakdown totals == the unchanged core functions on the same channels, with and without deltas."""

    async def test_no_channels(self):
        cs, ln = self.assert_core_equal()
        self.assertEqual((Decimal(0), Decimal(0), ()), (cs.total, ln.total, cs.rows))

    async def test_one_three_and_one_offline(self):
        self.chan(0, local_msat=640_000_000, remote_msat=360_000_000, peer_limit_msat=450_000_000, reserve_sat=10_000)
        self.assert_core_equal()
        self.chan(1, local_msat=236_500_480, remote_msat=163_499_520, reserve_sat=4_000)
        self.chan(2, local_msat=312_000_000, remote_msat=208_000_000, peer_state=DISC)
        cs, ln = self.assert_core_equal()
        self.assertEqual(3, len(cs.rows))
        self.assertGreater(cs.total, 0)

    async def test_frozen_states_and_htlcs(self):
        a = self.chan(0, local_msat=500_000_000, remote_msat=500_000_000)
        b = self.chan(1, local_msat=300_000_000, remote_msat=100_000_000, initiator=False, reserve_sat=3_000)
        c = self.chan(2, local_msat=200_000_000, remote_msat=200_000_000, max_htlcs=1)
        self.kit.htlc_out(a, 40_000_000)
        self.kit.htlc_out(c, 1_000_000)   # the only slot taken
        b.set_frozen_for_receiving(True)
        self.assert_core_equal()
        a.set_frozen_for_sending(True)
        self.assert_core_equal()
        for st in (ChannelState.SHUTDOWN, ChannelState.CLOSING, ChannelState.FORCE_CLOSING,
                   ChannelState.REQUESTED_FCLOSE, ChannelState.WE_ARE_TOXIC, ChannelState.CLOSED,
                   ChannelState.REDEEMED, ChannelState.OPENING, ChannelState.FUNDED):
            with self.subTest(state=st.name):
                b._state = st
                self.assert_core_equal()
        b._state = ChannelState.OPEN
        b.unconfirmed_closing_txid = 'ab' * 32
        self.assert_core_equal()

    async def test_trampoline_groups(self):
        # peer 0: two channels (the larger group by sum), peer 1: one bigger channel, peer 2: not trampoline;
        # the channel of peer 1 comes first, so the group taken is NOT the first in iteration order
        self.chan(1, local_msat=400_000_000, remote_msat=100_000_000)
        self.chan(0, local_msat=300_000_000, remote_msat=100_000_000)
        self.chan(0, local_msat=250_000_000, remote_msat=100_000_000)
        self.chan(2, local_msat=900_000_000, remote_msat=100_000_000)
        self.kit.trampoline(trampoline_peers=(0, 1))
        cs, _ln = self.assert_core_equal()
        self.assertEqual(self.kit.peers[0].node_keypair.pubkey, cs.taken_group)
        # a tie: the total does not depend on which group is taken
        self.chan(3, local_msat=1_000_000, remote_msat=199_000_000)
        self.assert_core_equal()

    async def test_trampoline_tie(self):
        self.chan(0, local_msat=300_000_000, remote_msat=100_000_000)
        self.chan(1, local_msat=300_000_000, remote_msat=100_000_000)
        self.kit.trampoline(trampoline_peers=(0, 1))
        cs, _ln = self.assert_core_equal()
        self.assertEqual(1, sum(1 for r in cs.rows if r.counted))
        self.assertEqual(1, sum(1 for r in cs.rows if r.reason == 'tramp_other'))

    async def test_deltas(self):
        a = self.chan(0, local_msat=500_000_000, remote_msat=20_000_000)
        b = self.chan(1, local_msat=100_000_000, remote_msat=400_000_000)
        off = self.chan(2, local_msat=100_000_000, remote_msat=400_000_000, peer_state=DISC)
        self.assert_core_equal({a: 100_000})          # a delta larger than available_to_spend(REMOTE): zeroed
        self.assert_core_equal({b: 50_000})           # an ordinary delta
        self.assert_core_equal({off: 50_000, b: 1})   # a delta on a channel that does not send
        self.assert_core_equal({})

    async def test_below_the_fee_budget_and_msat_fractions(self):
        # what the channel can send is a few sat: below the 10 sat routing allowance, the total is 0
        c = self.chan(0, local_msat=10_000_000, remote_msat=190_000_000, initiator=False, reserve_sat=9_995)
        cs, _ln = self.assert_core_equal()
        self.assertEqual(Decimal(0), cs.total)
        self.assertEqual(5_000, cs.rows[0].gives_msat)
        c._state = ChannelState.CLOSED
        self.chan(1, local_msat=123_456_789, remote_msat=76_543_211, initiator=False)
        self.chan(2, local_msat=98_765_432, remote_msat=101_234_568, initiator=False)
        self.assert_core_equal()


class TestReasons(_Kit):
    """C1, C2: each row of table 5.2 on a real channel, through BOTH breakdowns; the amount of a row is always the
    channel's own available_to_spend(LOCAL) (can send) / balance(LOCAL) (Lightning)."""

    def reasons(self):
        cs = {r.channel_id: r for r in self.me.can_send_breakdown().rows}
        ln = self.me.lightning_breakdown()
        lr = {r.channel_id: r for r in ln.rows}
        lo = {r.channel_id: r for r in ln.out_rows}
        return cs, lr, lo

    async def test_every_row_of_the_table(self):
        mk = lambda **kw: self.chan(len(made) % 4, local_msat=200_000_000, remote_msat=200_000_000, **kw)
        made = {}
        # (name: channel, expected can-send reason, counted, expected place in Lightning: 'in' / 'out' / None)
        for name, kw in (('ok', {}), ('closed', dict(state=ChannelState.CLOSED)),
                         ('closing_out', dict(state=ChannelState.CLOSING)),
                         ('force', dict(state=ChannelState.FORCE_CLOSING)),
                         ('requested', dict(state=ChannelState.REQUESTED_FCLOSE)),
                         ('toxic', dict(state=ChannelState.WE_ARE_TOXIC)),
                         ('shutdown', dict(state=ChannelState.SHUTDOWN)),
                         ('opening', dict(state=ChannelState.OPENING)), ('funded', dict(state=ChannelState.FUNDED)),
                         ('preopening', dict(state=ChannelState.PREOPENING)),
                         ('connecting', dict(peer_state=REEST)), ('offline', dict(peer_state=DISC)),
                         ('bad', dict(peer_state=BAD)), ('frozen', {}), ('frozen_recv', {}),
                         ('fclose_by_peer', dict(peer_state=DISC)), ('fclose_counted', {}),
                         ('redeemed', dict(state=ChannelState.REDEEMED))):
            made[name] = mk(**kw)
        made['frozen'].set_frozen_for_sending(True)
        made['frozen_recv'].set_frozen_for_receiving(True)
        made['fclose_by_peer'].unconfirmed_closing_txid = '01' * 32
        made['fclose_counted'].unconfirmed_closing_txid = '02' * 32
        expected = {  # table 5.2: reason, "Can send" counted, "Lightning" in / out
            'ok': ('ok', True, 'in'), 'closed': ('closed', False, 'out'),
            'closing_out': ('closing_out', False, 'out'), 'force': ('closing_out', False, 'out'),
            'requested': ('closing_out', False, 'out'), 'toxic': ('closing_out', False, 'out'),
            'shutdown': ('closing_in', False, 'in'), 'opening': ('opening', False, 'in'),
            'funded': ('opening', False, 'in'), 'preopening': ('opening', False, 'in'),
            'connecting': ('connecting', False, 'in'), 'offline': ('offline', False, 'in'),
            'bad': ('offline', False, 'in'), 'frozen': ('frozen', False, 'in'),
            'frozen_recv': ('frozen_recv', True, 'in'), 'fclose_by_peer': ('closing_in', False, 'in'),
            'fclose_counted': ('ok', True, 'in'),
        }
        cs, lr, lo = self.reasons()
        self.assertNotIn(made['redeemed'].channel_id, cs)
        self.assertNotIn(made['redeemed'].channel_id, lr)
        self.assertNotIn(made['redeemed'].channel_id, lo)
        for name, (reason, counted, place) in expected.items():
            ch = made[name]
            with self.subTest(channel=name):
                r = cs[ch.channel_id]
                self.assertEqual((reason, counted), (r.reason, r.counted))
                self.assertEqual(ch.available_to_spend(LOCAL), r.gives_msat)
                self.assertEqual(name == 'fclose_counted', r.closing_note)
                row = (lr if place == 'in' else lo)[ch.channel_id]
                self.assertEqual(reason, row.reason)
                self.assertEqual(ch.balance(LOCAL), row.local_msat)
                self.assertEqual(name in ('ok', 'frozen_recv', 'fclose_counted'), row.sending)

    async def test_trampoline_reasons(self):
        a = self.chan(0, local_msat=300_000_000, remote_msat=100_000_000)
        b = self.chan(1, local_msat=100_000_000, remote_msat=100_000_000)
        c = self.chan(2, local_msat=500_000_000, remote_msat=100_000_000)   # not a trampoline peer
        self.kit.trampoline(trampoline_peers=(0, 1))
        cs, lr, _lo = self.reasons()
        self.assertEqual(('ok', True), (cs[a.channel_id].reason, cs[a.channel_id].counted))
        self.assertEqual(('tramp_other', False), (cs[b.channel_id].reason, cs[b.channel_id].counted))
        self.assertEqual(('tramp', False), (cs[c.channel_id].reason, cs[c.channel_id].counted))
        self.assertEqual(('tramp', 'tramp', True), (lr[c.channel_id].reason, lr[c.channel_id].frozen_mark,
                                                    lr[c.channel_id].frozen))

    async def test_marks_on_top_of_the_first_reason(self):
        """C2 (the checker's mutation: "sending" by is_active()): a frozen channel and a trampoline-blocked one keep
        their reason and mark in the Lightning window, also when another reason comes first (offline)."""
        fr = self.chan(0, local_msat=300_000_000, remote_msat=100_000_000)
        fr_off = self.chan(1, local_msat=200_000_000, remote_msat=100_000_000, peer_state=DISC)
        fr.set_frozen_for_sending(True)
        fr_off.set_frozen_for_sending(True)
        _cs, lr, _lo = self.reasons()
        self.assertEqual(('frozen', 'frozen', False), (lr[fr.channel_id].reason, lr[fr.channel_id].frozen_mark,
                                                       lr[fr.channel_id].sending))
        self.assertEqual(('offline', 'frozen'), (lr[fr_off.channel_id].reason, lr[fr_off.channel_id].frozen_mark))
        m = explain_lightning(self.me.lightning_breakdown(), can_send_sat=0, names={}, order=[])
        rows = {r['id']: r for r in m['rows']}
        self.assertEqual(('frozen', ''), (rows[fr.channel_id.hex()]['reason'], rows[fr.channel_id.hex()]['frozenMark']))
        self.assertEqual(('offline', 'frozen'), (rows[fr_off.channel_id.hex()]['reason'],
                                                 rows[fr_off.channel_id.hex()]['frozenMark']))

    async def test_a_failing_label_leaves_the_amounts(self):
        """finding 5: an error in the label code gives the row reason 'other' and no hold; the totals stay the core's"""
        self.chan(0, local_msat=300_000_000, remote_msat=100_000_000)
        self.chan(1, local_msat=200_000_000, remote_msat=100_000_000, peer_state=DISC)

        def boom(*a, **kw):
            raise RuntimeError('label')
        self.me._explain_reason = boom
        cs, ln = self.assert_core_equal()
        self.assertEqual({'other'}, {r.reason for r in cs.rows} | {r.reason for r in ln.rows})
        self.assertEqual({''}, {r.hold for r in cs.rows})


class TestHold(_Kit):
    """5.3 on real channels and the sub-line arithmetic O4 (R3): P >= 0, F >= 0, a hidden term exactly 0."""

    def can_send_map(self):
        return explain_can_send(self.me.can_send_breakdown(), lightning_sat=int(self.me.get_balance()), names={},
                                order=[], channel_db=True, fee_millionths=10_000, fee_cutoff_msat=10_000,
                                example_fee_sat=4950)

    async def test_codes_and_terms(self):
        peer = self.chan(0, local_msat=640_000_000, remote_msat=360_000_000, peer_limit_msat=450_000_000,
                         reserve_sat=10_000)
        mine = self.chan(1, local_msat=236_500_480, remote_msat=163_499_520, reserve_sat=4_000)
        theirs = self.chan(2, local_msat=120_000_000, remote_msat=120_000_000, initiator=False, reserve_sat=1_200)
        flight = self.chan(3, local_msat=64_500_000, remote_msat=135_500_000, initiator=False, reserve_sat=1_000)
        self.kit.htlc_out(flight, 20_000_000)
        below = self.chan(1, local_msat=3_000_000, remote_msat=397_000_000, initiator=False, reserve_sat=4_000)
        slots = self.chan(2, local_msat=50_000_000, remote_msat=150_000_000, max_htlcs=1)
        self.kit.htlc_out(slots, 1_000_000)
        rows = {r.channel_id: r for r in self.me.can_send_breakdown().rows}
        self.assertEqual('peer', rows[peer.channel_id].hold)
        self.assertEqual(450_000_000, rows[peer.channel_id].gives_msat)
        self.assertEqual('bal', rows[mine.channel_id].hold)
        self.assertEqual('bal', rows[theirs.channel_id].hold)
        self.assertEqual('bal', rows[flight.channel_id].hold)
        self.assertEqual('below', rows[below.channel_id].hold)
        self.assertEqual('slots', rows[slots.channel_id].hold)
        m = {r['id']: r for r in self.can_send_map()['rows']}
        p = m[peer.channel_id.hex()]
        self.assertEqual((640_000, 450_000, 450_000), (p['L'], p['N'], p['amount']))
        for ch, initiator in ((mine, True), (theirs, False), (flight, False)):
            r = m[ch.channel_id.hex()]
            with self.subTest(channel=ch.get_id_for_log()):
                self.assertGreaterEqual(r['P'], 0)
                self.assertGreaterEqual(r['F'], 0)
                self.assertEqual(r['amount'], r['L'] - r['P'] - r['R'] - r['F'])
                if not initiator:   # the user did not open it: no "channel fees" on the user's side, exactly 0
                    self.assertEqual(0, r['F'])
                else:               # opened by the user (anchors 2 x 330 sat at least): fees are printed
                    self.assertGreaterEqual(r['F'], 660)
        f = m[flight.channel_id.hex()]
        self.assertEqual((64_500, 20_000, 1_000, 0, 43_500), (f['L'], f['P'], f['R'], f['F'], f['amount']))
        t = m[theirs.channel_id.hex()]
        self.assertEqual((120_000, 0, 1_200, 0, 118_800), (t['L'], t['P'], t['R'], t['F'], t['amount']))
        self.assertEqual((3_000, 4_000, 0), (m[below.channel_id.hex()]['L'], m[below.channel_id.hex()]['R'],
                                             m[below.channel_id.hex()]['amount']))
        self.assertEqual(0, m[slots.channel_id.hex()]['amount'])

    async def test_below_with_a_payment_in_flight(self):
        """review A, F2: a channel the user did not open, a payment in flight that took all it could give: its side
        WITHOUT the payment is the reserve ('below'), its side with it is far more. The terms say "you have L − in flight
        P, no more than the reserve R" and do not contradict: L − P <= R. By hand from the inputs: L is the side, P the
        payment (what the channel could give before it: the side less the reserve), the row 0."""
        ch = self.chan(0, local_msat=101_000_000, remote_msat=100_000_000, initiator=False, reserve_sat=1_000)
        self.assertEqual(100_000_000, ch.available_to_spend(LOCAL))
        self.kit.htlc_out(ch, 100_000_000)
        r = {x['id']: x for x in self.can_send_map()['rows']}[ch.channel_id.hex()]
        self.assertEqual(('below', 101_000, 100_000, 1_000, 0), (r['hold'], r['L'], r['P'], r['R'], r['amount']))
        self.assertLessEqual(r['L'] - r['P'], r['R'])


def _row(cid, gives, *, committed=None, free=None, reserve=0, hold='bal', counted=True, local=None, frozen=False,
         reason='ok', sending=True, initiator=True, mark=''):
    committed = gives if committed is None else committed
    return ExplainChannelRow(channel_id=bytes([cid]) * 32, node_id=bytes([cid]) * 33, state=ChannelState.OPEN,
                             local_msat=committed if local is None else local, gives_msat=gives, counted=counted,
                             sending=sending, frozen=frozen, group=0, reason=reason, hold=hold,
                             committed_msat=committed, free_msat=committed if free is None else free,
                             reserve_sat=reserve, limit_msat=gives if hold == 'peer' else 10 ** 12,
                             initiator=initiator, frozen_mark=mark)


def _cs(rows, total, *, if_online=None, online=()):
    return CanSendBreakdown(rows=tuple(rows), uses_trampoline=False, taken_group=0, sum_msat=0, fee_reserve_sat=0,
                            total=Decimal(total), total_if_online=Decimal(if_online if if_online is not None else total),
                            online_only=frozenset(online), backups=0)


def _send(bd, lightning_sat, **kw):
    return explain_can_send(bd, lightning_sat=lightning_sat, names={}, order=kw.pop('order', []), channel_db=True,
                            fee_millionths=10_000, fee_cutoff_msat=10_000, example_fee_sat=4950)


class TestRounding(ElectrumTestCase):
    """R1-R4 on the model.py sample wallets (literals) and hand-made edge cases."""

    def test_model_three_channels(self):
        # model.py W3: alice (peer limit 450 000), bob 236 500.480 with reserve 4 000 and fees 2 480, carol offline
        alice = _row(1, 450_000_000, committed=640_000_000, reserve=10_000, hold='peer')
        bob = _row(2, 234_020_480 - 4_000_000, committed=236_500_480, reserve=4_000)
        carol = _row(3, 304_070_000, committed=312_000_000, counted=False, sending=False, reason='offline')
        m = _send(_cs([bob, carol, alice], Decimal('673287.48'), if_online=Decimal('974346.2'), online={carol.channel_id}),
                  1_188_500)
        self.assertEqual([450_000, 230_020, None], [r['amount'] for r in m['rows']])
        self.assertEqual((6_733, 673_287), (m['fee'], m['total']))
        b = m['rows'][1]
        self.assertEqual((236_500, 0, 4_000, 2_480), (b['L'], b['P'], b['R'], b['F']))
        self.assertEqual('not_counted', m['rows'][2]['right'])
        self.assertEqual(312_000, m['rows'][2]['L'])
        self.assertEqual({'key': 'offline', 'name': '', 'n': 1, 'N': 974_346}, m['next'])

    def test_model_lightning_two_pools(self):
        # W3's Lightning block: 640 000 + 236 500.480 + 312 000 = 1 188 500 (the .480 rounds away)
        rows = [_row(1, 0, committed=640_000_000), _row(2, 0, committed=236_500_480),
                _row(3, 0, committed=312_000_000, sending=False, reason='offline')]
        bd = LightningBreakdown(rows=tuple(rows), out_rows=(), total=Decimal('1188500.48'), frozen_total=Decimal(0),
                                backups=0)
        m = explain_lightning(bd, can_send_sat=673_287, names={}, order=[])
        self.assertEqual([640_000, 236_500, 312_000], [r['amount'] for r in m['rows']])
        self.assertEqual(['ok', 'ok', 'offline'], [r['reason'] for r in m['rows']])
        # R4: frozen 0.6 + 0.6 sat and the rest 0.8 sat: frozen pool -> 1 (the page's "Frozen"), rest -> 2 - 1 = 1
        rows = [_row(1, 0, committed=600, frozen=True, sending=False, reason='frozen', mark='frozen'),
                _row(2, 0, committed=600, frozen=True, sending=False, reason='tramp', mark='tramp'),
                _row(3, 0, committed=800)]
        bd = LightningBreakdown(rows=tuple(rows), out_rows=(), total=Decimal('2.0'), frozen_total=Decimal('1.2'),
                                backups=0)
        m = explain_lightning(bd, can_send_sat=0, names={}, order=[])
        by = {r['id'][:2]: r['amount'] for r in m['rows']}
        self.assertEqual(1, by['01'] + by['02'])
        self.assertEqual(1, by['03'])
        self.assertEqual((2, 1), (m['total'], m['frozen']))

    def test_apportion_random(self):
        rnd = random.Random(156)
        for _ in range(300):
            msats = [rnd.randrange(0, 10 ** 9) for _ in range(rnd.randrange(1, 15))]
            shown = explain_apportion(msats, sum(msats) // 1000)
            self.assertEqual(sum(msats) // 1000, sum(shown))
            for m, s in zip(msats, shown):
                self.assertLess(abs(s * 1000 - m), 1000)

    def test_deficit_raises_a_row_with_all_its_terms(self):
        # 12 channels x 50.999 sat (not opened by the user, reserve 0): rows 12 x 50 = 600, the core's total 601
        # (611.988 - 10 sat allowance): the allowance would be -1 -> 0, one row shows 51, its "you have" rounded up
        rows = [_row(i + 1, 50_999, committed=50_999, initiator=False) for i in range(12)]
        m = _send(_cs(rows, Decimal('601.988')), 700)
        amounts = [r['amount'] for r in m['rows']]
        self.assertEqual((0, 601), (m['fee'], m['total']))
        self.assertEqual(601, sum(amounts))
        self.assertEqual([51] + [50] * 11, sorted(amounts, reverse=True))
        for r in m['rows']:
            self.assertEqual((r['amount'], 0, 0), (r['L'], r['P'], r['F']))   # ceil(50.999) = 51 for the raised one

    def test_total_clipped_to_zero(self):
        # 5.5 sat available, the 10 sat allowance: total 0, the allowance shown = the row (5): rows - fee == total
        m = _send(_cs([_row(1, 5_500)], Decimal(0)), 6)
        self.assertEqual((5, 5, 0), (m['rows'][0]['amount'], m['fee'], m['total']))

    def test_fee_never_negative_many_rows(self):
        rnd = random.Random(12)
        for _ in range(200):
            rows = [_row(i + 1, rnd.randrange(1_000, 60_000)) for i in range(rnd.randrange(12, 30))]
            s = Decimal(sum(r.gives_msat for r in rows)) / 1000
            total = max(s - 10, 0)   # the 10 sat floor of the allowance dominates below 1 000 sat
            m = _send(_cs(rows, total), 10 ** 6)
            self.assertGreaterEqual(m['fee'], 0)
            self.assertEqual(int(total), sum(r['amount'] for r in m['rows']) - m['fee'])
            for r, row in zip(sorted(rows, key=lambda r: -r.gives_msat), m['rows']):
                self.assertLess(abs(row['amount'] * 1000 - r.gives_msat), 1000)


class TestNextStep(_Kit):
    """N1: the line under the total by the reason codes (design-v2 4.4, plan v2 D7)."""

    def next_of(self):
        bd = self.me.can_send_breakdown()
        return explain_can_send(bd, lightning_sat=int(self.me.get_balance()), names={r.channel_id: f'c{i}' for i, r in
                                enumerate(self.me.can_send_breakdown().rows)}, order=[], channel_db=True,
                                fee_millionths=10_000, fee_cutoff_msat=10_000, example_fee_sat=4950)['next']

    def if_online(self, *offline):
        for c in offline:
            c.peer_state = GOOD
        n = int(self.me.num_sats_can_send())
        for c in offline:
            c.peer_state = DISC
        return n

    async def test_one_offline(self):
        self.chan(0, local_msat=640_000_000, remote_msat=360_000_000, peer_limit_msat=450_000_000)
        off = self.chan(1, local_msat=312_000_000, remote_msat=208_000_000, peer_state=DISC)
        n = self.next_of()
        self.assertEqual(('offline', 1, self.if_online(off)), (n['key'], n['n'], n['N']))
        self.assertEqual('c1', n['name'])

    async def test_two_offline(self):
        self.chan(0, local_msat=200_000_000, remote_msat=200_000_000)
        a = self.chan(1, local_msat=100_000_000, remote_msat=100_000_000, peer_state=DISC)
        b = self.chan(2, local_msat=150_000_000, remote_msat=100_000_000, peer_state=REEST)
        n = self.next_of()
        self.assertEqual(('offline.n', 2), (n['key'], n['n']))
        b.peer_state = GOOD
        a.peer_state = GOOD
        self.assertEqual(int(self.me.num_sats_can_send()), n['N'])

    async def test_force_closed_by_the_peer_is_not_offline(self):
        self.chan(0, local_msat=640_000_000, remote_msat=360_000_000, peer_limit_msat=450_000_000)
        off = self.chan(1, local_msat=312_000_000, remote_msat=208_000_000, peer_state=DISC)
        off.unconfirmed_closing_txid = 'cd' * 32
        self.assertEqual('peer', self.next_of()['key'])

    async def test_trampoline_offline_peer_gives_no_line(self):
        self.chan(0, local_msat=640_000_000, remote_msat=360_000_000, peer_limit_msat=450_000_000)
        self.chan(1, local_msat=312_000_000, remote_msat=208_000_000, peer_state=DISC)
        self.kit.trampoline(trampoline_peers=(0,))   # peer 1 is not a trampoline peer while it is not connected
        self.assertEqual('peer', self.next_of()['key'])

    async def test_peer_peer_n_bal_and_mixed(self):
        a = self.chan(0, local_msat=640_000_000, remote_msat=360_000_000, peer_limit_msat=450_000_000)
        self.assertEqual(('peer', 1), (self.next_of()['key'], self.next_of()['n']))
        self.chan(1, local_msat=640_000_000, remote_msat=360_000_000, peer_limit_msat=300_000_000)
        self.assertEqual(('peer.n', 2), (self.next_of()['key'], self.next_of()['n']))
        self.chan(2, local_msat=100_000_000, remote_msat=100_000_000, reserve_sat=1_000)
        self.assertIsNone(self.next_of())                  # mixed: peer and bal
        a.set_frozen_for_sending(True)
        self.me._channels.pop(self.me.can_send_breakdown().rows[1].channel_id)
        self.assertEqual('bal', self.next_of()['key'])

    async def test_no_line(self):
        self.assertIsNone(self.next_of())                  # no channels
        c = self.chan(1, local_msat=100_000_000, remote_msat=100_000_000)
        c.set_frozen_for_sending(True)
        self.assertIsNone(self.next_of())                  # nothing counted gives anything, nothing offline


class TestOrder(ElectrumTestCase):
    """O1: the rows keep the places of the window's opening; new rows at the end, vanished ones gone (4.5)."""

    def test_order(self):
        items = [('b', 'B'), ('a', 'A'), ('c', 'C')]
        self.assertEqual(['B', 'A', 'C'], _explain_order(items, []))
        self.assertEqual(['A', 'C', 'B'], _explain_order(items, ['a', 'c', 'b']))
        self.assertEqual(['C', 'B', 'A'], _explain_order([('a', 'A'), ('b', 'B'), ('c', 'C')], ['c', 'x', 'b']))


# sha256 of the source text of the six core functions at the base a28ee1c67 (their def line to their last line,
# taken from `git show a28ee1c67:electrum/lnworker.py`; the tool: evidence explain-money-a/tools/basehash.py)
BASE_SOURCES = {
    'get_balance': '06703c457b9f7cc9279ed75922d598ad9ccb19c37a32a4c7642255370dc4e06d',
    'get_channels_for_sending': '7adeb3c3fefdf94c8265cf0b2ba9bcbb07f4ef388a32b1096b52b4f4f8432779',
    'estimate_fee_reserve_for_total_amount': '54ee723966f3c06005f1041defe727693249066da5f393f9299228e4421bfc96',
    'num_sats_can_send': '0105717753be9fe199d794bd698e84ce0daca04872fa2f143624645505fc70fc',
    'get_channels_for_receiving': '83119a877b9ea9ca1f612702f07741635eee75df9aee0da15629783cd792a356',
    'num_sats_can_receive': '0c5b26a2a64751a35dc4260874379fd3abc7c2f94014fb5fb4be4ec7924e7cd6',
}


class TestCoreUntouched(ElectrumTestCase):
    """L2 (linter: reads the product's source as text through inspect.getsource): the six core functions the track
    must not change are byte-identical to the base."""

    def test_sources(self):
        """linter"""
        now = {name: hashlib.sha256(inspect.getsource(getattr(LNWallet, name)).encode()).hexdigest()
               for name in BASE_SOURCES}
        print('L2', now)
        self.assertEqual(BASE_SOURCES, now)
