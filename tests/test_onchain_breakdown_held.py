"""Platurum, track upstream-490 (BR-639; plan v1 D5, check edit E7): the coins upstream 4.9.0's tx batcher holds back
from spending (#11377, `TxBatcher.get_held_coins`) are a group of their own in Abstract_Wallet.onchain_breakdown() and
in the "On-chain" window's map (explain_onchain) — before this group, such a coin matched no group and the breakdown was
None (no figure in the window) for as long as the coin was held.

Two kinds of held coins, each PRODUCED by the real batcher (upstream's own harness of tests/test_txbatcher.py):
- C4a the input of a batch tx while it waits for the password: the wallet's one coin, 50 000 sat by hand (a made-up
  funding tx of that one output, mined);
- C4b every output of an unmined tx of a contested batch: the figure is the sum of that tx's outputs paying the
  wallet, read off the tx the mock network received (a second source: the batcher made it, the breakdown never saw
  it).
In both the identity of the window, home + unconf - frozen - immature - unconfOff - held - reserveHeld == total, is
asserted on the map's own rows, and total against get_spendable_balance_sat() (a second implementation).
"""
from unittest import mock

from electrum import wallet as wallet_module
from electrum.transaction import PartialTxOutput
from electrum.gui.qml.qewallet import explain_onchain

from electrum import SimpleConfig

from . import ElectrumTestCase
from . import test_txbatcher as tb  # (a module import: its TestTxBatcher is not collected here a second time)
from .test_txbatcher import OUTGOING_ADDRESS, mine_tx, add_contested_sweep
from .test_address_synchronizer import fund


class TestHeldCoinsInTheBreakdown(ElectrumTestCase):
    TESTNET = True

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.config.FEE_POLICY = 'feerate:5000'

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.network = tb.MockNetwork(self.config)

    # upstream's harness of tests/test_txbatcher.py, borrowed (not inherited: its cells would run twice)
    create_standard_wallet_from_seed = tb.TestTxBatcher.create_standard_wallet_from_seed
    _create_wallet = tb.TestTxBatcher._create_wallet
    _fund_wallet = tb.TestTxBatcher._fund_wallet

    def map_of(self, wallet) -> dict:
        bd = wallet.onchain_breakdown()
        self.assertIsNotNone(bd)
        m = explain_onchain(bd)
        drawn = (m['home'] + m['unconf'] - m['frozenUser'] - m['frozenAuto'] - m['immature'] - m['unconfOff']
                 - m['held'] - m['reserveHeld'])
        self.assertEqual(m['total'], drawn)
        self.assertEqual(wallet.get_spendable_balance_sat(), m['total'])
        return m

    @mock.patch.object(wallet_module.Abstract_Wallet, 'save_db')
    async def test_c4a_the_input_of_a_tx_waiting_for_the_password(self, mock_save_db):
        wallet = self._create_wallet()
        wallet.txbatcher.SLEEP_INTERVAL = 100  # the batch is driven by hand
        mine_tx(wallet, fund(wallet.get_receiving_address(), 50_000, coinbase=False))
        wallet.txbatcher.add_payment_output('default', PartialTxOutput.from_address_and_value(OUTGOING_ADDRESS, 10_000))
        batch = wallet.txbatcher.tx_batches['default']
        seen = []

        async def sign_transaction(tx):
            seen.append(self.map_of(wallet))
            return None  # the password is not entered
        with mock.patch.object(batch, 'sign_transaction', sign_transaction):
            await batch.run_iteration()
        rows = ('home', 'unconf', 'frozen', 'immature', 'unconfOff', 'held', 'reserveHeld', 'total')
        self.assertEqual([{'home': 50_000, 'unconf': 0, 'frozen': 0, 'immature': 0, 'unconfOff': 0, 'held': 50_000,
                           'reserveHeld': 0, 'total': 0}],
                         [{k: m[k] for k in rows} for m in seen])
        # released once the attempt ends: spendable again
        self.assertEqual((0, 50_000), (self.map_of(wallet)['held'], self.map_of(wallet)['total']))

    @mock.patch.object(wallet_module.Abstract_Wallet, 'save_db')
    async def test_c4b_the_outputs_of_an_unmined_contested_batch_tx(self, mock_save_db):
        wallet = self._create_wallet()
        wallet.txbatcher.SLEEP_INTERVAL = 100  # the batch is driven by hand
        await self._fund_wallet(wallet)
        before = self.map_of(wallet)
        self.assertEqual(0, before['held'])
        sweep = add_contested_sweep(wallet, their_cltv_abs=0)  # the other party can spend it at any time
        wallet.txbatcher.add_sweep_input('default', sweep)
        key = sweep.txin.prevout.to_str()
        await wallet.txbatcher.tx_batches[key].run_iteration()
        tx1 = await self.network.next_tx()
        ours = sum(o.value for o in tx1.outputs() if wallet.is_mine(o.address))
        self.assertGreater(ours, 0)
        after = self.map_of(wallet)
        self.assertEqual((ours, ours), (after['held'], after['unconf'] - before['unconf']))
