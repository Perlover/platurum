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
  transaction never leaks into it — edit E15); a typed amount keeps its old checks.
- TestConfirmation: openChannel -> the real finalizer: "Channel capacity" (effectiveAmount) is the channel output, the
  channel follows the fee below the limit and stays at the limit above it (fee rate typed by the user, an absolute fee),
  the smaller of the two wins at the edge; the reserve warning; the fee warning reads the channel; the coin shapes where
  a free coin choice at the limit cannot keep the reserve (edit E14's fallback: the inputs of the everything-transaction
  forced); an unconfirmed coin stays out when the confirmed one is enough (edit E14); several change outputs; the open
  receives the channel output as funding_sat.
- TestDefaultsUnchanged: a finalizer without the new amount_of (Send) still shows every output; mktx_for_open_channel
  without the new inputs still chooses its coins (edit E16).
"""
import os
import threading
import time
import types
from unittest import mock

from PyQt6.QtCore import QCoreApplication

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
LIMIT = 16_777_215  # 2^24 - 1, the default channel size limit, by hand
RESERVE_TEXT = 'Warning: Could not spend max: a security reserve of 10000 sat was kept for your Lightning channels.'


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

    def make(self, coins, *, recoverable=False, same_address=False, gap_limit_for_change=1):
        """coins: [(value, height)] with height 0 = unconfirmed; each coin in its own incoming transaction"""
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
        self.opener = QEChannelOpener()
        self.addCleanup(delete_qobject, self.opener)
        self.opener.wallet = self.qewallet
        self.opener.connectStr = TARGET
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
        started[0].join(20)  # the thread ends after its validate() (_updating_max drops before it)
        self.assertFalse(started[0].is_alive())
        QCoreApplication.processEvents()
        return self.opener.amount.satsInt

    def confirm(self):
        """Open Channel... -> the real finalizer (built and first updated by openChannel itself)"""
        self.opener.openChannel()
        fin = self.opener.finalizer
        self.assertIsInstance(fin, QETxFinalizer)
        return fin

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
        self.make([(205_000, 0)])
        self.assertEqual(194_694, self.max_on())
        self.assertIs(False, self.opener.valid)
        self.assertEqual('Minimum required amount: 200000 sat', self.opener.warning)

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
        self.assertEqual('Minimum required amount: 200000 sat\nNot enough funds (20000000 sat are frozen)', self.opener.warning)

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


class TestDefaultsUnchanged(_MaxCase):

    async def test_a_finalizer_without_amount_of_shows_every_output(self):  # К9c (Send)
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
