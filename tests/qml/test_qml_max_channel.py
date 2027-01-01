"""Platurum, track max-channel (BR-79): Max in the Open Channel window opens the largest channel the wallet can open —
the lesser of everything (minus the fee and the on-chain reserve LN_UTXO_RESERVE) and the channel size limit
(LIGHTNING_MAX_FUNDING_SAT) — on every path that builds the funding transaction, and the amounts shown are the channel.
Plan v2 of the track + edits E14-E19 of its check.

Behaviour (real objects, no network): a wallet restored from a seed, its real LNWallet, a real QEWallet around it, the
real QEChannelOpener and the real QETxFinalizer it makes; coins come from a made-up incoming transaction (fixed
prevouts, so the coin chooser's random seed is the same every run), some of them mined and SPV-verified. Two shapes:
[P] — "Create recoverable channels" off, so the funding transaction has no OP_RETURN output (edit E18: the plan's
stand-in shape, reached with the real lnworker); [N] — the setting on, as a fresh phone wallet has it (OP_RETURN
present). The expected values are literals: computed by hand or recorded by the plan's experiments
(.apk-build/evidence/max-channel/exp.txt, exp2.txt, exp4.txt, base 1e535e822) and cross-checked by the plan checker by
hand; never read from LIGHTNING_MAX_FUNDING_SAT or LN_UTXO_RESERVE.
- TestMaxEstimate: the amount Max writes into the field (updateMaxAmount -> determine_max) above the limit, below it,
  at the edge, with a custom limit, on the zero-fee fallback without fee estimates, with the OP_RETURN output, below the
  minimum channel size, when every coin is frozen (a second Max on the same opener: the estimate drops, the earlier
  transaction never leaks into it — edit E15); Max before a node is chosen (the estimate's stand-in node; the
  fixer's mutation M-F1); a typed amount keeps its old checks.
- TestConfirmation: openChannel -> the real finalizer: "Channel capacity" (effectiveAmount) is the channel output, the
  channel follows the fee below the limit and stays at the limit above it (fee rate typed by the user, an absolute fee),
  the smaller of the two wins at the edge; the reserve warning; the fee warning reads the channel; the coin shapes where
  a free coin choice at the limit cannot keep the reserve (edit E14's fallback: the inputs of the everything-transaction
  forced); an unconfirmed coin stays out when the confirmed one is enough (edit E14); several change outputs; the open
  receives the channel output as funding_sat; every build of Max (everything, the limit on coins chosen freely, the
  forced inputs, also at a FIXED fee — edit E19) keeps RBF off and the deterministic locktime — the chain height made up so the locktime is live offline
  (review A, F-A1); the funding transaction's OP_RETURN names the chosen peer, not the estimate's stand-in node (review
  B, B1).
- Track max-leftovers: a channel output that would be below the dust limit at the fee (BR-143: the core refuses it, the
  estimate takes the zero-fee figure, the open stays refused); the reserve note after the fee warning when the
  reserve-sized coin is left alone (BR-144).
- TestDefaultsUnchanged: a finalizer with a make_tx of its own and without amount_of still shows every output (Send's
  default builder shows the recipient's output since BR-129: test_qml_send_max); mktx_for_open_channel without the new
  inputs still chooses its coins (edit E16).
- TestLateEstimate (BR-421, track max-channel-421): the estimate held at QEWallet.determine_max and released after the
  window changed: Max turned off and an amount typed (above and below the minimum) or nothing typed — the window's
  amount, valid, warning and the confirmation stay the typed ones; Max still on — it lands as today; Max off and on
  again before the end; Max on again after a dropped end; a failed estimate; the nothing-found note; a dropped end
  judges the window (the warning of an earlier note goes); the thread every end is taken on; an end posted but not yet
  taken when the switch changes (plan check E1); the window closed while the estimate runs.
"""
import contextlib
import os
import threading
import time
import types
from unittest import mock

from PyQt6.QtCore import QCoreApplication, Qt

from electrum import SimpleConfig, bitcoin
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.bitcoin import DummyAddress
from electrum.fee_policy import FeePolicy
from electrum.gui.qml.qechannelopener import QEChannelOpener
from electrum.gui.qml.qetxfinalizer import QETxFinalizer
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qewallet import QEWallet
from electrum.transaction import Transaction
from electrum.util import TxMinedInfo

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from .qt_util import create_qcoreapplication, delete_qobject

SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
PK = bytes.fromhex('02' + '11' * 32)
TARGET = PK.hex() + '@5.9.0.1:9735'
MOD = 'electrum.gui.qml.qechannelopener'
RESERVE_TEXT = 'Warning: Could not spend max: a security reserve of 10000 sat was kept for your Lightning channels.'


def _fake_locktime(network, *, include_random_component=True):
    """electrum.wallet.get_locktime_for_new_transaction with a made-up chain height, so the locktime is live offline
    (without a network both locktimes are zero): one height for the deterministic locktime of a funding transaction,
    another for a build that takes the wallet's own randomised locktime"""
    return 899_993 if include_random_component else 900_000


def _le(n: int, k: int) -> str:
    return n.to_bytes(k, 'little').hex()


def _funding_raw(values_and_addrs, seed: int) -> str:
    """a made-up incoming transaction paying the given values; its prevout is fixed by `seed`"""
    h = '02000000' + '01' + bytes([seed % 256]).hex() * 32 + '00000000' + '00' + 'ffffffff'
    h += _le(len(values_and_addrs), 1)
    for v, a in values_and_addrs:
        spk = bitcoin.address_to_script(a)
        h += _le(v, 8) + _le(len(spk), 1) + spk.hex()
    return h + '00000000'


class _MaxCase(ElectrumTestCase):
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.config.LIGHTNING_USE_GOSSIP = True
        self.config.FEE_POLICY = 'feerate:2000'
        self.open_calls = []

    def make(self, coins, *, recoverable=False, same_address=False, gap_limit_for_change=1, node=TARGET):
        """coins: [(value, height)] with height 0 = unconfirmed; each coin in its own incoming transaction;
        node None: the node field left empty"""
        self.config.LIGHTNING_USE_RECOVERABLE_CHANNELS = recoverable
        self.wallet = restore_wallet_from_text__for_unittest(
            SEED, path=None, config=self.config, gap_limit=len(coins) + 2,
            gap_limit_for_change=gap_limit_for_change)['wallet']
        self.assertIs(recoverable, self.wallet.lnworker.has_recoverable_channels())  # the shape, not an incidental
        self.wallet.db.put('stored_height', 1010)
        addrs = self.wallet.get_receiving_addresses()
        for i, (value, height) in enumerate(coins):
            tx = Transaction(_funding_raw([(value, addrs[0] if same_address else addrs[i])], seed=i + 1))
            self.wallet.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)
            if height:
                self.wallet.adb.add_verified_tx(tx.txid(), TxMinedInfo(
                    _height=height, timestamp=1700000001, txpos=7, header_hash='01' * 32))
        self.qewallet = QEWallet(self.wallet)
        self.addCleanup(delete_qobject, self.qewallet)
        self.addCleanup(self.qewallet.unregister_callbacks)
        # track open-gate (plan v2 §5): "Open Channel..." waits for a place of the channel backup: "Share manually"
        from electrum.gui.qml.qechannelbackup import update_store
        update_store(self.wallet.db, lambda st: st.update(manual=True))
        self.opener = QEChannelOpener()
        # the amount has no parent: undeleted, its signal would hold what a cell connects to it, and with it the wallet.
        # After its opener, which writes to it
        self.addCleanup(delete_qobject, self.opener.amount)
        self.addCleanup(delete_qobject, self.opener)
        self.opener.wallet = self.qewallet
        if node is not None:
            self.opener.connectStr = node
        return self.opener

    def settle(self, cond, what):
        """hang guard, not an assertion"""
        deadline = time.monotonic() + 20
        while not cond():
            QCoreApplication.processEvents()
            if time.monotonic() > deadline:
                raise AssertionError('hang guard: ' + what)
            time.sleep(0.002)

    def max_on(self):
        """what the Max switch does (OpenChannelDialog.qml onToggled) and the estimate's thread to its end"""
        started = []
        real_thread = threading.Thread

        class RecordingThread(real_thread):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                started.append(self)
        self.opener.amount.isMax = True
        with mock.patch(MOD + '.threading.Thread', RecordingThread):
            self.opener.updateMaxAmount()
        self.assertEqual(1, len(started))
        started[0].join(20)  # the thread posts its end (BR-421: to the Qt thread) before it exits
        self.assertFalse(started[0].is_alive())
        QCoreApplication.processEvents()  # the end taken: the guard released, the estimate landed, validate()
        return self.opener.amount.satsInt

    def confirm(self):
        """Open Channel... -> the real finalizer (built and first updated by openChannel itself)"""
        self.opener.openChannel()
        fin = self.opener.finalizer
        self.assertIsInstance(fin, QETxFinalizer)
        return fin

    @contextlib.contextmanager
    def builds(self):
        """every wallet.make_unsigned_transaction call while open, as (how many coins it may choose from, the sorted
        values of the inputs it must spend or None); each call goes on to the real wallet"""
        calls = []
        real = self.wallet.make_unsigned_transaction

        def recording(*, coins=None, inputs=None, **kw):
            calls.append((len(coins or []), None if inputs is None else sorted(i.value_sats() for i in inputs)))
            return real(coins=coins, inputs=inputs, **kw)
        with mock.patch.object(self.wallet, 'make_unsigned_transaction', recording):
            yield calls

    @staticmethod
    def channel(tx) -> int:
        return tx.output_value_for_address(DummyAddress.CHANNEL)

    def change(self, tx) -> list:
        """the wallet's own outputs other than the channel, as values"""
        return sorted(o.value for o in tx.outputs()
                      if o.address != DummyAddress.CHANNEL and o.value and self.wallet.is_mine(o.address))

    @staticmethod
    def input_values(tx) -> list:
        return sorted(i.value_sats() for i in tx.inputs())


class TestMaxEstimate(_MaxCase):

    async def test_above_the_limit_fills_the_limit(self):  # К1, acceptance 1
        self.make([(20_000_000, 0)])
        self.assertEqual(16_777_215, self.max_on())
        self.assertEqual('', self.opener.warning)
        self.assertIs(True, self.opener.valid)

    async def test_below_the_limit_everything_minus_fee_and_reserve(self):  # К2, acceptance 2
        self.make([(5_000_000, 0)])
        self.assertEqual(4_989_694, self.max_on())  # 5 000 000 - 306 fee - 10 000 reserve
        self.assertIs(True, self.opener.valid)

    async def test_just_below_the_limit_no_above_maximum(self):  # К3 (base: refused with "above maximum")
        self.make([(16_787_021, 0)])
        self.assertEqual(16_776_715, self.max_on())
        self.assertEqual('', self.opener.warning)
        self.assertIs(True, self.opener.valid)

    async def test_a_custom_limit_is_read(self):  # К7
        self.config.LIGHTNING_MAX_FUNDING_SAT = 1_000_000
        self.make([(5_000_000, 0)])
        self.assertEqual(1_000_000, self.max_on())
        self.assertIs(True, self.opener.valid)

    async def test_without_fee_estimates_the_zero_fee_fallback(self):  # К8
        self.config.FEE_POLICY = 'eta:2'  # no network: NoDynamicFeeEstimates -> determine_max's FixedFeePolicy(0)
        self.make([(20_000_000, 0)])
        self.assertEqual(16_777_215, self.max_on())
        self.config.FEE_POLICY = 'eta:2'
        self.make([(5_000_000, 0)])
        self.assertEqual(4_990_000, self.max_on())  # 5 000 000 - 0 fee - 10 000 reserve

    async def test_with_the_op_return_output(self):  # К11 [N]
        self.make([(20_000_000, 0)], recoverable=True)
        self.assertEqual(16_777_215, self.max_on())
        self.make([(5_000_000, 0)], recoverable=True)
        self.assertEqual(4_989_632, self.max_on())  # 5 000 000 - 368 fee - 10 000 reserve

    async def test_the_minimum_reads_the_channel(self):  # К14 (base: 204 694 passed, the core refused later)
        # track min-funding-50k (BR-488, plan v2 «Expected red»): the minimum is 50 000 — a coin above it, a channel
        # below it (55 000 - 10 000 reserve - 306 fee)
        self.make([(55_000, 0)])
        self.assertEqual(44_694, self.max_on())
        self.assertIs(False, self.opener.valid)
        self.assertEqual('Minimum required amount: 50000 sat', self.opener.warning)

    async def test_a_channel_output_below_dust(self):  # C1 (track max-leftovers, BR-143)
        # 2 sat/vB, the reserve kept: at the fee the channel output would be 294 [P] (10 600 - 306) / 532 [N]
        # (10 900 - 368), under the dust limit, so the core refuses it and determine_max takes the zero-fee figure (as it
        # does below "reserve + fee"); the window refuses the open as before
        for coin, recoverable, estimate in ((10_600, False, 600), (10_900, True, 900)):
            with self.subTest(coin=coin, recoverable=recoverable):
                self.make([(coin, 0)], recoverable=recoverable)
                self.assertEqual(estimate, self.max_on())
                self.assertIs(False, self.opener.valid)
                self.assertEqual('Minimum required amount: 50000 sat', self.opener.warning)  # BR-488

    async def test_the_free_choice_failing_shapes_still_give_the_limit(self):  # К15, К16 (estimate), К16neg
        self.make([(16_777_559, 0), (10_000, 0)], same_address=True)
        self.assertEqual(16_777_215, self.max_on())
        self.assertIs(True, self.opener.valid)
        self.make([(16_777_865, 0), (9_990, 0)])
        self.assertEqual(16_777_215, self.max_on())
        self.assertIs(True, self.opener.valid)
        self.make([(16_777_865, 0), (5_000, 0)])
        self.assertEqual(16_772_423, self.max_on())

    async def test_frozen_coins_drop_the_estimate(self):  # К19, edit E15
        self.make([(20_000_000, 0)])
        self.assertEqual(16_777_215, self.max_on())
        self.wallet.set_frozen_state_of_coins(
            [c.prevout.to_str() for c in self.wallet.get_utxos()], True)
        self.assertEqual(0, self.max_on())
        self.assertIs(False, self.opener.valid)
        self.assertEqual('Minimum required amount: 50000 sat\nNot enough funds (20000000 sat are frozen)', self.opener.warning)

    async def test_max_before_a_node_is_chosen(self):  # К11 values [N]; fixer's mutation M-F1
        # the Max switch works while the node field is empty (OpenChannelDialog.qml): the estimate builds with a
        # stand-in node, never the chosen one (there is none yet, and [N] puts a node's backup data into the OP_RETURN)
        for coin, estimate in ((20_000_000, 16_777_215), (5_000_000, 4_989_632)):  # К11
            with self.subTest(coin=coin):
                self.make([(coin, 0)], recoverable=True, node=None)
                self.assertIsNone(self.opener._node_pubkey)  # no node chosen
                self.assertEqual(estimate, self.max_on())
                self.assertIs(False, self.opener.valid)  # Open waits for the node
                self.opener.connectStr = TARGET  # the node chosen after Max
                self.assertIs(True, self.opener.valid)
                self.assertEqual(estimate, self.opener.amount.satsInt)

    async def test_typed_amounts_keep_their_checks(self):  # К10, acceptance 4
        self.make([(20_000_000, 0)])
        self.opener.amount = QEAmount(amount_sat=20_000_000)
        self.assertIs(False, self.opener.valid)
        self.assertEqual('Amount is above maximum channel size: 16777215 sat', self.opener.warning)
        self.opener.amount = QEAmount(amount_sat=300_000)
        self.assertIs(True, self.opener.valid)
        self.assertEqual('', self.opener.warning)


class TestConfirmation(_MaxCase):

    async def test_above_the_limit(self):  # К1, К9 [P]
        self.make([(20_000_000, 0)])
        self.max_on()
        fin = self.confirm()
        self.assertIs(True, fin.valid)
        self.assertEqual(16_777_215, fin.effectiveAmount.satsInt)
        self.assertEqual(16_777_215, self.channel(fin._tx))
        self.assertEqual([3_222_479], self.change(fin._tx))
        self.assertEqual(306, fin._tx.get_fee())
        self.assertEqual('', fin.warning)

    async def test_below_the_limit(self):  # К2, К9 [P]; F8: the reserve warning
        self.make([(5_000_000, 0)])
        self.max_on()
        fin = self.confirm()
        self.assertIs(True, fin.valid)
        self.assertEqual(4_989_694, fin.effectiveAmount.satsInt)
        self.assertEqual([10_000], self.change(fin._tx))
        self.assertEqual(RESERVE_TEXT, fin.warning)

    async def test_the_real_phone_shape(self):  # К9 [N]
        self.make([(20_000_000, 0)], recoverable=True)
        self.max_on()
        fin = self.confirm()
        self.assertEqual(16_777_215, fin.effectiveAmount.satsInt)
        self.assertEqual([3_222_417], self.change(fin._tx))
        self.make([(5_000_000, 0)], recoverable=True)
        self.max_on()
        fin = self.confirm()
        self.assertEqual(4_989_632, fin.effectiveAmount.satsInt)

    async def test_above_the_limit_a_higher_fee_goes_to_the_change(self):  # К4, acceptance 3
        self.make([(20_000_000, 0)])
        self.max_on()
        fin = self.confirm()
        fin.userFeerate = '50'
        self.assertIs(True, fin.valid)
        self.assertEqual(16_777_215, fin.effectiveAmount.satsInt)
        self.assertEqual(16_777_215, self.channel(fin._tx))
        self.assertEqual([3_215_135], self.change(fin._tx))  # 20 000 000 - L - 7 650 (153 vB x 50)

    async def test_at_the_edge_the_smaller_wins(self):  # К5, acceptance 3
        self.make([(16_787_621, 0)])
        self.max_on()
        fin = self.confirm()
        for rate, channel, change in (('1', 16_777_215, [10_253]),
                                      ('2', 16_777_215, [10_100]),
                                      ('10', 16_776_091, [10_000])):  # at 10: everything-minus-fee is below the limit
            with self.subTest(rate=rate):
                fin.userFeerate = rate
                self.assertIs(True, fin.valid)
                self.assertEqual(channel, fin.effectiveAmount.satsInt)
                self.assertEqual(channel, self.channel(fin._tx))
                self.assertEqual(change, self.change(fin._tx))

    async def test_an_absolute_fee(self):  # К17 (F7)
        self.make([(20_000_000, 0)])
        self.max_on()
        fin = self.confirm()
        fin.userFee = '1000'
        self.assertIs(True, fin.valid)
        self.assertEqual(16_777_215, self.channel(fin._tx))
        self.assertEqual([3_221_785], self.change(fin._tx))

    async def test_a_custom_limit(self):  # К7
        self.config.LIGHTNING_MAX_FUNDING_SAT = 1_000_000
        self.make([(5_000_000, 0)])
        self.max_on()
        fin = self.confirm()
        self.assertEqual(1_000_000, fin.effectiveAmount.satsInt)
        self.assertEqual([3_999_600], self.change(fin._tx))  # change rounded to hundreds: fee 400
        self.assertEqual(400, fin._tx.get_fee())

    async def test_a_reserve_coin_left_alone(self):  # К6, F8
        self.make([(16_777_559, 0), (10_000, 0)])
        self.max_on()
        fin = self.confirm()
        self.assertIs(True, fin.valid)
        self.assertEqual(16_777_215, fin.effectiveAmount.satsInt)
        self.assertEqual([16_777_559], self.input_values(fin._tx))
        self.assertEqual(344, fin._tx.get_fee())
        self.assertEqual(RESERVE_TEXT, fin.warning)

    async def test_the_reserve_coin_on_the_same_address(self):  # К15 (F1 shape i: the free choice fails)
        self.make([(16_777_559, 0), (10_000, 0)], same_address=True)
        self.max_on()
        fin = self.confirm()
        self.assertIs(True, fin.valid)
        self.assertEqual(16_777_215, fin.effectiveAmount.satsInt)
        self.assertEqual([16_777_559], self.input_values(fin._tx))
        self.assertEqual(344, fin._tx.get_fee())
        self.assertEqual([], self.change(fin._tx))

    async def test_a_coin_just_under_the_reserve(self):  # К16 (F1 shape ii: the free choice fails)
        self.make([(16_777_865, 0), (9_990, 0)])
        self.max_on()
        fin = self.confirm()
        self.assertIs(True, fin.valid)
        self.assertEqual(16_777_215, fin.effectiveAmount.satsInt)
        self.assertEqual([9_990, 16_777_865], self.input_values(fin._tx))
        self.assertEqual([10_198], self.change(fin._tx))
        self.assertEqual(442, fin._tx.get_fee())

    async def test_an_unconfirmed_coin_stays_out(self):  # К20, edit E14
        self.make([(17_000_000, 1001), (20_000_000, 0)])
        self.max_on()
        fin = self.confirm()
        self.assertIs(True, fin.valid)
        self.assertEqual(16_777_215, fin.effectiveAmount.satsInt)
        self.assertEqual([17_000_000], self.input_values(fin._tx))
        self.assertEqual([1001], [i.block_height for i in fin._tx.inputs()])
        self.assertEqual([222_479], self.change(fin._tx))
        self.assertEqual(306, fin._tx.get_fee())

    async def test_several_change_outputs(self):  # К13, edit E17
        self.make([(50_000_000, 0)], gap_limit_for_change=4)
        self.wallet.multiple_change = True
        self.max_on()
        fin = self.confirm()
        self.assertIs(True, fin.valid)
        self.assertEqual(16_777_215, self.channel(fin._tx))
        change = self.change(fin._tx)
        self.assertEqual(2, len(change))
        self.assertEqual(33_222_417, sum(change))  # 50 000 000 - L - 368 (184 vB x 2), by hand
        self.assertEqual(368, fin._tx.get_fee())

    async def test_the_fee_warning_reads_the_channel(self):  # К9b [N], F13
        self.config.FEE_POLICY = 'feerate:69000'
        self.make([(230_000, 0)], recoverable=True)
        self.max_on()
        fin = self.confirm()
        self.assertEqual(207_304, fin.effectiveAmount.satsInt)
        self.assertIn('(6.12% of amount)', fin.warning)  # 12 696 / 207 304; with every output it would be 5.84%

    async def test_a_reserve_coin_left_alone_with_a_fee_warning(self):  # C2 (track max-leftovers, BR-144) [N]
        # the reserve-sized coin stays out (no reserve output): 153 vB x 80 = 12 240; 230 000 - 12 240 = 217 760;
        # 12 240 / 217 760 = 5.62 %. Before BR-144 the fee warning stood alone
        self.config.FEE_POLICY = 'feerate:80000'
        self.make([(230_000, 0), (10_000, 0)], recoverable=True)
        self.max_on()
        fin = self.confirm()
        self.assertIs(True, fin.valid)
        self.assertEqual(217_760, fin.effectiveAmount.satsInt)
        self.assertEqual([230_000], self.input_values(fin._tx))
        self.assertEqual([], [o.value for o in fin._tx.outputs() if o.is_utxo_reserve])
        self.assertEqual('Warning: The fee for this transaction seems unusually high. (5.62% of amount)\n'
                         + RESERVE_TEXT, fin.warning)

    async def test_the_open_gets_the_channel_output(self):  # К12 [N], acceptance 1
        self.make([(20_000_000, 0)], recoverable=True)
        self.max_on()
        fin = self.confirm()
        released = threading.Event()

        def open_channel(**kw):
            self.open_calls.append(kw)
            released.wait(10)
            raise Exception('peer gone')
        with mock.patch.object(self.wallet.lnworker, 'open_channel', open_channel):
            fin.signAndSend()
            self.opener.authProceed()
            self.settle(lambda: len(self.open_calls) == 1, 'open_channel to be called')
            released.set()
            self.settle(lambda: not self.opener.opening, 'the opening to end')
        self.assertEqual(16_777_215, self.open_calls[0]['funding_sat'])
        self.assertIs(fin._tx, self.open_calls[0]['funding_tx'])

    async def test_every_build_keeps_rbf_off_and_the_deterministic_locktime(self):  # К15, К16 forced; review A F-A1
        for shape, coins, same_address, policy, builds, channel, fee in (
                ('everything', [(5_000_000, 0)], False, 'feerate:2000', [(1, None)], 4_989_694, 306),
                ('the limit, coins chosen freely', [(20_000_000, 0)], False, 'feerate:2000',
                 [(1, None), (1, None)], 16_777_215, 306),
                ('К15: forced', [(16_777_559, 0), (10_000, 0)], True, 'feerate:2000',
                 [(2, None), (2, None), (0, [16_777_559])], 16_777_215, 344),
                ('К16: forced', [(16_777_865, 0), (9_990, 0)], False, 'feerate:2000',
                 [(2, None), (2, None), (0, [9_990, 16_777_865])], 16_777_215, 442),
                # E19 with a FIXED fee: '!' 16 787 855 - 500 - 10 000 reserve = 16 777 355 > L; the limit on every coin
                # fails (NotEnoughFunds); forced: change 16 787 855 - L - 500 = 10 140, the reserve kept
                ('К16 coins, a FIXED fee: forced', [(16_777_865, 0), (9_990, 0)], False, 'fixed:500',
                 [(2, None), (2, None), (0, [9_990, 16_777_865])], 16_777_215, 500)):
            with self.subTest(shape=shape):
                self.config.FEE_POLICY = policy
                self.make(coins, same_address=same_address)
                self.max_on()
                with mock.patch('electrum.wallet.get_locktime_for_new_transaction', _fake_locktime), \
                        self.builds() as made:
                    fin = self.confirm()
                self.assertEqual(builds, made)  # the path: '!' [, the limit on every coin [, the inputs of '!' forced]]
                self.assertIs(True, fin.valid)
                self.assertEqual(channel, self.channel(fin._tx))
                self.assertEqual(fee, fin._tx.get_fee())
                self.assertEqual(900_000, fin._tx.locktime)  # the deterministic one: the funding key's entropy (lnpeer)
                # no RBF (lnpeer sets it once more before signing; this is the transaction the screen shows)
                self.assertEqual([0xfffffffe] * len(fin._tx.inputs()), [i.nsequence for i in fin._tx.inputs()])

    async def test_the_op_return_names_the_chosen_peer(self):  # [N]; review B B1
        # by hand: OP_RETURN 6a, a push of 0x14 bytes: CB_MAGIC_BYTES 00000000 (version 0) + the first 16 bytes of PK;
        # the estimate builds with a stand-in node, the confirmation must build with the chosen one (lnpeer refuses
        # "op_return output not found in funding tx" otherwise)
        opret = '6a' + '14' + '00000000' + '02' + '11' * 15
        for coin in (20_000_000, 5_000_000):  # the limit (coins chosen freely), and everything
            with self.subTest(coin=coin):
                self.make([(coin, 0)], recoverable=True)
                self.max_on()
                fin = self.confirm()
                self.assertIs(True, fin.valid)
                self.assertEqual([opret], [o.scriptpubkey.hex() for o in fin._tx.outputs() if o.value == 0])


class TestDefaultsUnchanged(_MaxCase):

    async def test_a_finalizer_without_amount_of_shows_every_output(self):  # К9c (own make_tx; Send: send_max)
        self.make([(5_000_000, 0)])
        lnworker = self.wallet.lnworker
        fin = QETxFinalizer(make_tx=lambda amt, fp: lnworker.mktx_for_open_channel(
            coins=self.wallet.get_spendable_coins(None, nonlocal_only=True), funding_sat=amt, node_id=PK,
            fee_policy=fp))
        self.addCleanup(delete_qobject, fin)
        fin.amount = QEAmount(is_max=True)
        fin.wallet = self.qewallet
        self.assertIs(True, fin.valid)
        self.assertEqual(4_999_694, fin.effectiveAmount.satsInt)  # channel 4 989 694 + reserve 10 000

    async def test_mktx_without_inputs_chooses_its_coins(self):  # К18, edit E16
        self.make([(9_000_000, 0), (9_000_000, 0), (3_000_000, 0)])
        tx = self.wallet.lnworker.mktx_for_open_channel(
            coins=self.wallet.get_spendable_coins(None, nonlocal_only=True), funding_sat=16_777_215, node_id=PK,
            fee_policy=FeePolicy('feerate:2000'))
        self.assertEqual([9_000_000, 9_000_000], self.input_values(tx))
        self.assertEqual([1_222_343], self.change(tx))
        self.assertEqual(442, tx.get_fee())


class TestLateEstimate(_MaxCase):
    """BR-421 (track max-channel-421): the Max estimate ends LATE — the window was changed while it ran. The real
    updateMaxAmount and its real thread; only QEWallet.determine_max is held (an instance attribute: it waits until the
    cell releases it, then runs the REAL one, or raises when the job says so). One coin of 5 000 000 sat: the estimate
    is the К2 figure (everything minus the fee minus the reserve, by hand in TestMaxEstimate). The window's steps are
    what OpenChannelDialog.qml does: the Max switch writes amount.isMax and, when on, calls updateMaxAmount
    (onToggled); a typed amount is handed over only while Max is off (onTextAsSatsChanged); the field's text is
    rewritten from the amount only on satsIntChanged while Max is on, so with Max off it shows what was typed — the
    window's amount must stay that. Recorded: every change of the amount (valueChanged) after the typed one; every
    change of the amount, valid and warning made on a thread other than the Qt (main) one; every exception that ends
    a thread; every estimate thread started."""

    EST = 4_989_694  # К2: 5 000 000 - 306 fee - 10 000 reserve

    def setUp(self):
        super().setUp()
        self.held = []      # one per determine_max call: its gate, whether it raises
        self.started = []   # one per estimate thread started (updateMaxAmount's calc_max)
        self.foreign = []   # the signal's name, when emitted on a thread other than the main one
        self.thread_errors = []
        self.changes = None
        real_thread = threading.Thread
        started = self.started

        class RecordingThread(real_thread):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                if getattr(kw.get('target'), '__name__', '') == 'calc_max':
                    started.append(self)
        for target, new in ((MOD + '.threading.Thread', RecordingThread),
                            ('threading.excepthook', lambda a: self.thread_errors.append(repr(a.exc_value)))):
            patcher = mock.patch(target, new)
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_held(self, opener=None):
        """a wallet with one coin of 5 000 000 sat, its determine_max held; the recorders on the opener"""
        if opener is None:
            self.make([(5_000_000, 0)])
            opener = self.opener
        real = self.qewallet.determine_max
        held = self.held

        def held_determine_max(*, mktx, amount_of=None):
            call = {'gate': threading.Event(), 'raise': False}
            held.append(call)
            call['gate'].wait(20)
            if call['raise']:
                raise ValueError('cell BR-421: the estimate failed')
            return real(mktx=mktx, amount_of=amount_of)
        self.qewallet.determine_max = held_determine_max
        self.changes = None
        for name, sig in (('amount', opener.amount.valueChanged), ('valid', opener.validChanged),
                          ('warning', opener.warningChanged)):
            sig.connect(lambda n=name: self.foreign.append(n)
                        if threading.current_thread() is not threading.main_thread() else None,
                        type=Qt.ConnectionType.DirectConnection)
        opener.amount.valueChanged.connect(
            lambda: self.changes.append(opener.amount.satsInt) if self.changes is not None else None,
            type=Qt.ConnectionType.DirectConnection)

    def tap_max(self, on: bool, opener=None):
        """OpenChannelDialog.qml onToggled"""
        opener = opener or self.opener
        opener.amount.isMax = on
        if on:
            opener.updateMaxAmount()

    def type_amount(self, sat: int):
        """onTextAsSatsChanged with Max off (Config.unitsToSats hands a new QEAmount); changes recorded after it"""
        self.opener.amount = QEAmount(amount_sat=sat)
        self.changes = []

    def release(self, i: int, *, fail=False, take=True):
        """the i-th estimate thread ends (it answers the REAL determine_max, or raises); its end is taken — or, with
        take=False, left posted and not yet taken (the thread has exited, no Qt event has run since)"""
        self.settle(lambda: len(self.held) > i, 'the estimate to reach determine_max')  # hang guard
        self.held[i]['raise'] = fail
        self.held[i]['gate'].set()
        self.started[i].join(20)
        self.assertFalse(self.started[i].is_alive())
        if take:
            self.take()

    @staticmethod
    def take():
        for _ in range(5):  # the end is posted from the thread before it exits
            QCoreApplication.processEvents()

    def state(self):
        return self.opener.amount.satsInt, self.opener.amount.isMax, self.opener.valid, self.opener.warning

    def open_now(self):
        """Open Channel... — the channel the confirmation is built on (effectiveAmount, the channel output), or None
        when the window refuses to open"""
        self.opener.openChannel()
        fin = self.opener.finalizer
        if fin is None:
            return None
        return fin.effectiveAmount.satsInt, self.channel(fin._tx)

    async def test_typed_after_max_off_is_the_channel(self):  # acceptance 1, 2
        self.make_held()
        self.tap_max(True)
        self.tap_max(False)
        self.type_amount(300_000)
        self.release(0)
        # (the amount, Max, valid, warning, its changes after the typed one, the confirmation's channel)
        self.assertEqual((300_000, False, True, '', [], (300_000, 300_000)),
                         self.state() + (self.changes, self.open_now()))

    async def test_typed_below_the_minimum_stays_refused(self):  # acceptance 1, 2 (the brief's 150 000; BR-488: 40 000)
        self.make_held()
        self.tap_max(True)
        self.tap_max(False)
        self.type_amount(40_000)
        self.release(0)
        self.assertEqual((40_000, False, False, 'Minimum required amount: 50000 sat', [], None),
                         self.state() + (self.changes, self.open_now()))

    async def test_max_off_nothing_typed_nothing_lands(self):  # the field stays empty: so does the amount
        self.make_held()
        self.tap_max(True)
        self.tap_max(False)
        self.changes = []
        self.release(0)
        self.assertEqual((0, False, False, '', [], None), self.state() + (self.changes, self.open_now()))

    async def test_max_on_lands(self):  # acceptance 3
        self.make_held()
        self.tap_max(True)
        self.changes = []
        self.release(0)
        self.assertEqual((self.EST, True, True, '', [self.EST], (self.EST, self.EST)),
                         self.state() + (self.changes, self.open_now()))

    async def test_on_off_on_before_the_end(self):  # acceptance 4: the second «on» gets the first estimate
        for typed in (None, 300_000):
            with self.subTest(typed=typed):
                del self.held[:], self.started[:]
                self.make_held()
                self.tap_max(True)
                self.tap_max(False)
                if typed:
                    self.type_amount(typed)
                self.tap_max(True)
                self.assertEqual(1, len(self.started))  # the second «on» starts none while the first runs
                self.release(0)
                self.assertEqual((self.EST, True, True, ''), self.state())
                self.assertEqual((self.EST, self.EST), self.open_now())
                self.tap_max(False)
                self.tap_max(True)
                self.assertEqual(2, len(self.started))  # once ended, «on» starts a fresh one
                self.release(1)
                self.assertEqual((self.EST, True, True, ''), self.state())

    async def test_max_on_again_after_a_dropped_end(self):  # the guard is released on the dropping path too
        self.make_held()
        self.tap_max(True)
        self.tap_max(False)
        self.release(0)
        self.tap_max(True)
        self.assertEqual(2, len(self.started))
        self.release(1)
        self.assertEqual((self.EST, True, True, ''), self.state())

    async def test_a_failed_estimate(self):  # nothing written, the guard released, the error stays on its thread
        self.make_held()
        self.tap_max(True)
        self.release(0, fail=True)
        self.assertEqual((0, True, False, 'Minimum required amount: 50000 sat'), self.state())
        self.assertEqual(["ValueError('cell BR-421: the estimate failed')"], self.thread_errors)
        self.tap_max(False)
        self.tap_max(True)
        self.assertEqual(2, len(self.started))
        self.release(1)
        self.assertEqual((self.EST, True, True, ''), self.state())

    async def test_nothing_found_note(self):  # every coin frozen: the note lands with Max on, never from a dropped end
        for job in ('lands', 'dropped'):
            with self.subTest(job=job):
                del self.held[:], self.started[:]
                self.make_held()
                self.wallet.set_frozen_state_of_coins([c.prevout.to_str() for c in self.wallet.get_utxos()], True)
                self.tap_max(True)
                if job == 'lands':
                    self.release(0)
                    self.assertEqual((0, True, False, 'Minimum required amount: 50000 sat\n'
                                                      'Not enough funds (5000000 sat are frozen)'), self.state())
                    continue
                self.tap_max(False)
                self.type_amount(40_000)  # BR-488: below the minimum of 50 000
                self.release(0)  # its note is not the window's
                self.tap_max(True)
                self.release(1, fail=True)  # the next estimate fails: the window is judged on what it holds
                self.assertEqual((40_000, True, False, 'Minimum required amount: 50000 sat'), self.state())

    async def test_a_dropped_end_judges_the_window(self):  # D4 on the dropping path (my mutation of cell rule 6)
        # every coin frozen: the first estimate lands with its note; Max off writes isMax without validate(), so the
        # note's warning is still shown; a second estimate, dropped because Max went off again, judges the window
        self.make_held()
        self.wallet.set_frozen_state_of_coins([c.prevout.to_str() for c in self.wallet.get_utxos()], True)
        self.tap_max(True)
        self.release(0)
        self.tap_max(False)
        self.tap_max(True)
        self.tap_max(False)
        self.release(1)
        self.assertEqual((2, 0, False, False, ''), (len(self.started),) + self.state())

    async def test_every_end_is_taken_on_the_qt_thread(self):
        for job in ('lands', 'dropped'):
            with self.subTest(job=job):
                del self.held[:], self.started[:], self.foreign[:]
                self.make_held()
                self.tap_max(True)
                if job == 'dropped':
                    self.tap_max(False)
                    self.type_amount(300_000)
                self.release(0)
                self.assertEqual([], self.foreign)

    async def test_an_end_posted_then_the_switch_changes(self):  # plan check E1 (order A): D1's split
        """The estimate's thread has posted its end and exited, the Qt thread has not taken it yet, and then the switch
        changes: «Max still on» must be judged where the end is TAKEN (the Qt thread), not where it is posted. This
        measures D1's split, not the reproduction: the base writes on its own thread before the switch changes, so its
        «typed» job happens to end on the typed amount too (and its «on again» job starts a second estimate)"""
        for job in ('typed', 'on again'):
            with self.subTest(job=job):
                del self.held[:], self.started[:]
                self.make_held()
                self.tap_max(True)
                self.release(0, take=False)
                self.tap_max(False)
                if job == 'typed':
                    self.type_amount(300_000)
                    self.take()
                    self.assertEqual((300_000, False, True, '', [], (300_000, 300_000)),
                                     self.state() + (self.changes, self.open_now()))
                    continue
                self.tap_max(True)  # the end not taken yet: the guard still holds
                self.take()
                self.assertEqual((1, self.EST, True, True, ''), (len(self.started),) + self.state())

    async def test_an_end_posted_with_max_off_taken_with_max_on(self):  # review A F1 / review B F-B1 (order A')
        """The mirror of order A: Max is OFF when the thread posts its end and ON again when the Qt thread takes it. The
        end must land (the window is on Max, the guard dropped no second estimate): «Max still on» is judged where the end
        is TAKEN, never where it is posted (reviewer A's predicted break M-A′ — the check at the emit — turned no other
        cell red)"""
        self.make_held()
        self.tap_max(True)
        self.tap_max(False)
        self.release(0, take=False)  # the end posted with Max off; no Qt event since
        self.tap_max(True)  # not taken yet: the guard holds, no second estimate
        self.take()
        self.assertEqual((1, self.EST, True, True, ''), (len(self.started),) + self.state())

    async def test_a_closed_window(self):  # the window closed (its opener deleted) while the estimate runs
        self.make([(5_000_000, 0)])
        opener = QEChannelOpener()  # an opener of its own: deleted here, not by the cleanup of make()
        self.addCleanup(delete_qobject, opener.amount)
        opener.wallet = self.qewallet
        self.make_held(opener)
        self.tap_max(True, opener)
        self.settle(lambda: len(self.held) == 1, 'the estimate to reach determine_max')  # hang guard
        delete_qobject(opener)
        self.release(0)
        self.assertEqual([], self.thread_errors)
