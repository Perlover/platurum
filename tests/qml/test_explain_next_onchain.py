"""Platurum, track explain-next (BR-164; plan v1 D1/O1, v2 D1' + E4): what get_spendable_balance_sat() is made of —
Abstract_Wallet.onchain_breakdown() and the map of the "On-chain" window (QEWallet.explainMoney('onchain')).

Real wallets (the MockLNWallet of ChannelKit, with one real anchor channel or none; a watching wallet without
Lightning) and real coins added through the address synchronizer (tests/explain_next_helpers.py). Expected values:
- every row: a literal computed by hand from the coins the set made (written next to it);
- the total: the unchanged get_spendable_balance_sat() (a second implementation of the same figure), and the home
  figure: QEWallet.confirmedBalance (the home screen's «On-chain»);
- the identity Σ rows == total is asserted on the map's own rows.
"""
from unittest import mock

from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qewallet import QEWallet

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from ..explain_money_helpers import ChannelKit
from ..explain_next_helpers import receive, coinbase, spend, future, address
from .qt_util import create_qcoreapplication, delete_qobject

M = 1000
H = 600_000          # MockBlockchain's height (tests/lnhelpers.py)
R = 10_000           # LN_UTXO_RESERVE's default
SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
ROWS = ('home', 'unconf', 'frozenUser', 'frozenAuto', 'immature', 'unconfOff', 'reserveHeld', 'total')


class _Onchain(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def make(self, *, channel=True):
        kit = ChannelKit(self, n_peers=1)
        if channel:
            kit.chan(0, local_msat=200_000 * M, remote_msat=100_000 * M)
        self.wallet = kit.me.wallet
        self.addrs = [address(self.wallet, i) for i in range(4)]
        self.qw = QEWallet(self.wallet)
        self.addCleanup(delete_qobject, self.qw)
        self.addCleanup(self.qw.unregister_callbacks)
        return self.wallet

    def m(self):
        return self.qw.explainMoney('onchain', [])

    def check(self, expected: dict):
        """the rows by hand, the identity, the two outside figures"""
        m = self.m()
        self.assertEqual('onchain', m.get('kind'), m)
        self.assertEqual(expected, {k: m[k] for k in expected})
        drawn = m['home'] + m['unconf'] - m['frozenUser'] - m['frozenAuto'] - m['immature'] - m['unconfOff'] \
            - m['held'] - m['reserveHeld']  # upstream-490 E7: the coins the tx batcher holds
        self.assertEqual(m['total'], drawn)
        # BR-303: the «Frozen» row's figure is summed in Python; the window only shows it and compares it with 0
        self.assertEqual(m['frozenUser'] + m['frozenAuto'], m['frozen'])
        self.assertEqual(self.wallet.get_spendable_balance_sat(), m['total'])
        self.assertEqual(self.qw.confirmedBalance.satsInt, m['home'])
        return m


class TestBreakdown(_Onchain):
    """O1: the sets of design §7.1 p.1"""

    async def test_confirmed_only(self):
        self.make()
        receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        receive(self.wallet, 30_000, self.addrs[1], height=H - 5)
        m = self.check(dict(home=80_000, unconf=0, frozenUser=0, frozenAuto=0, frozen=0, immature=0, unconfOff=0,
                            reserveHeld=R, total=70_000))
        self.assertEqual((R, True, False), (m['reserveRule'], m['anchors'], m['confirmedOnly']))

    async def test_incoming_unconfirmed_spends_above_home(self):
        self.make()
        receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        receive(self.wallet, 20_000, self.addrs[1])                      # incoming, unconfirmed
        self.check(dict(home=50_000, unconf=20_000, reserveHeld=R, total=60_000))   # 50 000 + 20 000 - 10 000

    async def test_change_of_own_spend(self):
        self.make()
        coin = receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        receive(self.wallet, 30_000, self.addrs[1], height=H - 10)
        spend(self.wallet, coin, out_value=30_000, fee=1_000)   # change 50 000 - 30 000 - 1 000 = 19 000
        # the change of a spend with a confirmed input counts in c: 30 000 + 19 000; spendable 49 000 - 10 000
        self.check(dict(home=49_000, unconf=0, frozenUser=0, reserveHeld=R, total=39_000))

    async def test_frozen_address(self):
        self.make()
        receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        receive(self.wallet, 30_000, self.addrs[1], height=H - 10)
        self.wallet.set_frozen_state_of_addresses([self.addrs[1]], True)
        self.check(dict(home=80_000, frozenUser=30_000, frozenAuto=0, frozen=30_000, reserveHeld=R, total=40_000))

    async def test_frozen_coin(self):
        self.make()
        coin = receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        receive(self.wallet, 30_000, self.addrs[1], height=H - 10)
        self.wallet.set_frozen_state_of_coins([coin.txid() + ':0'], True)
        self.check(dict(home=80_000, frozenUser=50_000, frozenAuto=0, frozen=50_000, reserveHeld=R, total=20_000))

    async def test_small_unconfirmed_frozen_by_the_wallet_and_a_mix(self):
        self.make()
        receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        receive(self.wallet, 30_000, self.addrs[1], height=H - 10)
        receive(self.wallet, 3_000, self.addrs[2])        # below WALLET_UNCONF_UTXO_FREEZE_THRESHOLD_SAT (5 000)
        self.check(dict(home=80_000, unconf=3_000, frozenUser=0, frozenAuto=3_000, frozen=3_000, reserveHeld=R,
                        total=70_000))
        self.wallet.set_frozen_state_of_addresses([self.addrs[1]], True)
        self.check(dict(home=80_000, unconf=3_000, frozenUser=30_000, frozenAuto=3_000, frozen=33_000,
                        reserveHeld=R, total=40_000))   # both kinds: 30 000 by you + 3 000 by the wallet

    async def test_immature(self):
        self.make()
        receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        coinbase(self.wallet, 25_000, self.addrs[1], height=H - 50)
        self.check(dict(home=75_000, immature=25_000, reserveHeld=R, total=40_000))

    async def test_spend_only_confirmed(self):
        self.make()
        self.wallet.config.WALLET_SPEND_CONFIRMED_ONLY = True
        receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        receive(self.wallet, 20_000, self.addrs[1])
        m = self.check(dict(home=50_000, unconf=20_000, unconfOff=20_000, reserveHeld=R, total=40_000))
        self.assertTrue(m['confirmedOnly'])

    async def test_no_channel_no_reserve(self):
        self.make(channel=False)
        receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        m = self.check(dict(home=50_000, reserveHeld=0, total=50_000))
        self.assertEqual((0, False), (m['reserveRule'], m['anchors']))

    async def test_the_reserve_eats_the_rest(self):
        self.make()
        receive(self.wallet, 8_000, self.addrs[0], height=H - 10)
        receive(self.wallet, 1_500, self.addrs[1], height=H - 10)
        self.wallet.set_frozen_state_of_addresses([self.addrs[1]], True)
        # 9 500 - 1 500 frozen - 8 000 of the reserve (it holds what is there) = 0
        m = self.check(dict(home=9_500, frozenUser=1_500, frozen=1_500, reserveHeld=8_000, total=0))
        self.assertEqual(R, m['reserveRule'])

    async def test_without_lightning(self):
        config = SimpleConfig({'electrum_path': self.electrum_path})
        seeded = restore_wallet_from_text__for_unittest(SEED, path=None, config=config)['wallet']
        addr = seeded.get_receiving_addresses()[0]
        self.wallet = restore_wallet_from_text__for_unittest(addr, path=None, config=config)['wallet']
        self.assertIsNone(self.wallet.lnworker)
        self.wallet.db.put('stored_height', 1010)
        receive(self.wallet, 40_000, addr, height=1000)
        self.qw = QEWallet(self.wallet)
        self.addCleanup(delete_qobject, self.qw)
        self.addCleanup(self.qw.unregister_callbacks)
        m = self.check(dict(home=40_000, reserveHeld=0, total=40_000))
        self.assertEqual({}, self.qw.explainMoney('lightning', []))   # (the Lightning windows: nothing, as before)
        self.assertFalse(m['anchors'])

    async def test_a_lightning_fault_keeps_the_onchain_figures(self):
        # E15: the on-chain branch runs before the Lightning snapshot
        self.make()
        receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        with mock.patch.object(QEWallet, '_money_snapshot', side_effect=RuntimeError('ln')):
            self.check(dict(home=50_000, total=40_000))


class TestOneHeight(_Onchain):
    """O1 race (E4): every part reads ONE local height. A coinbase at the maturity edge and a future-locked
    transaction change their group from one block to the next; the network's height grows by one on every read."""

    def edge_coins(self):
        receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        # mature at H + 1: H - 98 + 100 > H + 1 (not mature), H - 98 + 100 > H + 2 is false (mature)
        coinbase(self.wallet, 25_000, self.addrs[1], height=H - 98)
        # «future» while wanted_height > the local height: frozen by the wallet at H, a local coin at H + 1
        future(self.wallet, 7_000, self.addrs[2], wanted_height=H + 1)

    def growing(self):
        reads = [0]

        def height():
            reads[0] += 1
            return H + reads[0] - 1
        return height, reads

    async def test_rows_at_the_first_read_height(self):
        self.make()
        self.edge_coins()
        held = dict(home=75_000, unconf=7_000, frozenAuto=7_000, frozen=7_000, immature=25_000, reserveHeld=R,
                    total=40_000)
        self.check(held)   # the height held at H: the hand literals, = get_spendable_balance_sat()
        height, reads = self.growing()
        with mock.patch.object(self.wallet.network, 'get_local_height', height):
            m = self.m()
        self.assertGreaterEqual(reads[0], 1)
        self.assertEqual(held, {k: m[k] for k in held})

    async def test_a_coin_no_group_explains(self):
        # D1': a left-out coin that matches no group -> no breakdown -> a map without `kind` (no figure shown)
        self.make()
        receive(self.wallet, 50_000, self.addrs[0], height=H - 10)
        receive(self.wallet, 30_000, self.addrs[1], height=H - 10)
        real = type(self.wallet).get_spendable_coins

        def drop_one(wallet, *a, **kw):
            return [c for c in real(wallet, *a, **kw) if c.value_sats() != 30_000]
        with mock.patch.object(type(self.wallet), 'get_spendable_coins', drop_one):
            self.assertIsNone(self.wallet.onchain_breakdown())
            self.assertEqual({}, self.m())
