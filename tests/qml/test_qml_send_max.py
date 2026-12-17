"""Platurum, track send-max (BR-129): Max on the Send screen shows what the recipient's output carries — not the
LN_UTXO_RESERVE change the wallet keeps for its anchor channels, nor any other output — in the amount field, on the
confirmation screen and in the fee warning. Plan v1 of the track + edits E1-E6 of its check.

Behaviour (real objects, no network): a wallet restored from a seed, its real LNWallet, a real QEWallet, the real
QEInvoiceParser fed a pasted address or a bitcoin: URI (what the Send screen does), its updateMaxAmount (the Max
switch) and a QETxFinalizer made without arguments, as PaymentFlow.qml makes it. Coins come from made-up incoming
transactions (fixed prevouts). An anchor channel is produced by answering True from the real LNWallet's
has_anchor_channels (the one method both readers of the flag call: the reserve rule and the spendable balance); the real
channel state is reached only by the device run. The recipient is an outside address (not the wallet's).
Expected values are literals computed by hand: input minus vsize x feerate minus the reserve, the vsize of each shape
taken from the recorded shape of test_qml_max_channel (channel output P2WSH) minus the size difference of a P2WPKH
output; never read from LN_UTXO_RESERVE or the code under test.
- TestSendMax: the field (pasted address, bitcoin: URI), the confirmation screen, the fee warning with the reserve note
  after it (edit E1) — with a reserve output and with a reserve-sized coin left alone, a fee change, a coin frozen
  between the two screens, the zero-fee fallback without fee estimates (edit E2), the 2FA billing output (the real
  trustedcoin make_unsigned_transaction) kept out of the field, the confirmation and the fee warning's base, Max
  switched off after the estimate: the invoice page lets it pay and the confirmation sends it (edit E3).
- TestUnchanged (regression traps, green before the change by design): no channels — also with a fee warning, which
  stays alone; an input of exactly the reserve (the note still shown — edit E6), an own address, a typed amount,
  determine_max without amount_of.
- TestChannelNote (track max-leftovers, BR-144): the channel dialog's confirmation, where a fee warning and the reserve
  meet, shows the fee warning and then the reserve note (until BR-144 the fee warning stood alone there).
- TestMaxDust (track max-leftovers, BR-143): a Max whose recipient output would be below the dust limit is refused like
  too small a balance — the field (both attempts of determine_max), the confirmation, a fee raised on it, no channels,
  an own address, the reserve-sized coin left alone, a single coin of exactly the reserve, 2FA (its retry grafted onto a
  standard wallet), the sweep window; the smallest coin that still pays passes.
"""
import threading
import types
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from electrum import SimpleConfig, bitcoin
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.gui.qml.qeinvoice import QEInvoiceParser
from electrum.gui.qml.qetxfinalizer import QETxFinalizer, QETxSweepFinalizer
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qewallet import QEWallet
from electrum.payment_identifier import PaymentIdentifier
from electrum.transaction import PartialTxOutput, Transaction
from electrum.util import TxMinedInfo
from electrum.wallet import sweep_preparations

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from .qt_util import create_qcoreapplication, delete_qobject
from .test_qml_max_channel import _MaxCase, _funding_raw

SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
RESERVE_TEXT = 'Warning: Could not spend max: a security reserve of 10000 sat was kept for your Lightning channels.'
HIGH_FEE = 'Warning: The fee for this transaction seems unusually high. ({}% of amount)'


class _SendCase(ElectrumTestCase):
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.config.FEE_POLICY = 'feerate:2000'
        # an outside P2WPKH address (hash 0x22.. — no key of the seed)
        self.outside = bitcoin.script_to_address(bytes.fromhex('0014' + '22' * 20))

    def make(self, coins, *, anchor=True):
        """coins: [value]; each coin unconfirmed in its own incoming transaction to its own receiving address"""
        self.wallet = restore_wallet_from_text__for_unittest(
            SEED, path=None, config=self.config, gap_limit=len(coins) + 4, gap_limit_for_change=1)['wallet']
        self.wallet.db.put('stored_height', 1010)
        self.addrs = self.wallet.get_receiving_addresses()
        for i, value in enumerate(coins):
            tx = Transaction(_funding_raw([(value, self.addrs[i])], seed=i + 1))
            self.wallet.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)
        patcher = mock.patch.object(self.wallet.lnworker, 'has_anchor_channels', return_value=anchor)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertIs(anchor, self.wallet.lnworker.has_anchor_channels())
        self.qewallet = QEWallet(self.wallet)
        self.addCleanup(delete_qobject, self.qewallet)
        self.addCleanup(self.qewallet.unregister_callbacks)

    def invoice(self, text):
        """what the Send screen does with a pasted address or a scanned URI"""
        parser = QEInvoiceParser()
        self.addCleanup(delete_qobject, parser)
        parser.wallet = self.qewallet
        parser.fromResolvedPaymentIdentifier(PaymentIdentifier(self.wallet, text))
        self.assertEqual(QEInvoiceParser.Type.OnchainInvoice, parser.invoiceType)
        return parser

    def max_on(self, parser):
        """what the Max switch does (InvoicePage.qml onToggled) and the estimate's thread to its end;
        returns (the field's amount, the messages the page shows under it)"""
        started, messages = [], []
        real_thread = threading.Thread

        class RecordingThread(real_thread):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                started.append(self)
        parser.maxAmountMessage.connect(messages.append)
        parser.amountOverride.isMax = True
        with mock.patch('electrum.gui.qml.qeinvoice.threading.Thread', RecordingThread):
            parser.updateMaxAmount()
        self.assertEqual(1, len(started))
        started[0].join(20)
        self.assertFalse(started[0].is_alive())
        QCoreApplication.processEvents()
        return parser.amountOverride.satsInt, messages

    def confirm(self, parser):
        """PaymentFlow.payOnchain: the confirmation dialog's TxFinalizer (canRbf: true) gets the invoice's address and
        amountOverride; the wallet set last builds the transaction"""
        fin = QETxFinalizer()
        self.addCleanup(delete_qobject, fin)
        fin.canRbf = True
        fin.address = parser.address
        fin.amount = parser.amountOverride
        fin.wallet = self.qewallet
        return fin

    def to(self, tx, address) -> list:
        return sorted(o.value for o in tx.outputs() if o.address == address)

    @staticmethod
    def reserve(tx) -> list:
        return [o.value for o in tx.outputs() if o.is_utxo_reserve]


class TestSendMax(_SendCase):

    async def test_the_field_shows_the_recipients_output(self):  # S1, acceptance 1 (pasted address)
        self.make([5_000_000])
        amount, messages = self.max_on(self.invoice(self.outside))
        self.assertEqual(4_989_718, amount)  # 5 000 000 - 282 fee (141 vB x 2) - 10 000 reserve
        self.assertEqual([], messages)

    async def test_a_uri_without_amount(self):  # S10, acceptance 1 (bitcoin: URI), F4: not a guard of the comparison
        self.make([5_000_000])
        for text in ('bitcoin:' + self.outside, 'bitcoin:' + self.outside.upper()):
            with self.subTest(text=text):
                amount, _messages = self.max_on(self.invoice(text))
                self.assertEqual(4_989_718, amount)

    async def test_the_confirmation_shows_the_recipients_output(self):  # S2, acceptance 1, 2
        self.make([5_000_000])
        parser = self.invoice(self.outside)
        self.max_on(parser)
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        self.assertEqual(4_989_718, fin.effectiveAmount.satsInt)
        self.assertEqual([4_989_718], self.to(fin._tx, self.outside))  # what the broadcast transaction pays
        self.assertEqual([10_000], self.reserve(fin._tx))
        self.assertEqual(282, fin._tx.get_fee())
        self.assertEqual(RESERVE_TEXT, fin.warning)

    async def test_the_fee_warning_reads_the_recipient_and_the_note_follows(self):  # S3, edit E1
        # 282 / 4 718 = 5.98 % (every output: 282 / 14 718 = 1.92 %, no warning before the change)
        self.make([15_000])
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(4_718, amount)  # 15 000 - 282 - 10 000
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        self.assertEqual(4_718, fin.effectiveAmount.satsInt)
        self.assertEqual(HIGH_FEE.format('5.98') + '\n' + RESERVE_TEXT, fin.warning)

    async def test_an_input_of_exactly_the_reserve_with_a_fee_warning(self):  # E1, its second branch (review A2)
        # the reserve-sized coin is left alone (no reserve output); 2 200 / 37 800 = 5.82 %
        self.config.FEE_POLICY = 'feerate:20000'  # 20 sat/vB
        self.make([40_000, 10_000])
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(37_800, amount)  # 40 000 - 2 200 (110 vB x 20)
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        self.assertEqual(37_800, fin.effectiveAmount.satsInt)
        self.assertEqual([40_000], sorted(i.value_sats() for i in fin._tx.inputs()))
        self.assertEqual([37_800], [o.value for o in fin._tx.outputs()])
        self.assertEqual(HIGH_FEE.format('5.82') + '\n' + RESERVE_TEXT, fin.warning)

    async def test_a_fee_change_on_the_confirmation(self):  # S4
        self.make([5_000_000])
        parser = self.invoice(self.outside)
        self.max_on(parser)
        fin = self.confirm(parser)
        fin.userFeerate = '10'
        self.assertIs(True, fin.valid)
        self.assertEqual(4_988_590, fin.effectiveAmount.satsInt)  # 5 000 000 - 1 410 (141 vB x 10) - 10 000
        self.assertEqual([4_988_590], self.to(fin._tx, self.outside))
        self.assertEqual(RESERVE_TEXT, fin.warning)

    async def test_a_coin_frozen_between_the_field_and_the_confirmation(self):  # S11
        self.make([5_000_000, 3_000_000])
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(7_989_582, amount)  # 8 000 000 - 418 (209 vB x 2) - 10 000
        small = [c.prevout.to_str() for c in self.wallet.get_utxos() if c.value_sats() == 3_000_000]
        self.assertEqual(1, len(small))
        self.wallet.set_frozen_state_of_coins(small, True)
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        self.assertEqual(4_989_718, fin.effectiveAmount.satsInt)
        self.assertEqual([4_989_718], self.to(fin._tx, self.outside))

    async def test_without_fee_estimates_the_zero_fee_fallback(self):  # S13, edit E2
        self.config.FEE_POLICY = 'eta:2'  # no network: NoDynamicFeeEstimates -> determine_max's FixedFeePolicy(0)
        self.make([5_000_000])
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(4_990_000, amount)  # 5 000 000 - 0 fee - 10 000
        fin = self.confirm(parser)
        self.assertIs(False, fin.valid)
        self.assertEqual('No dynamic fee estimates available', fin.warning)
        # finalizer.amount keeps the field's number (the invalid MAX confirmation shows no amount: BR-387)
        self.assertEqual(4_990_000, fin.amount.satsInt)

    async def test_the_2fa_billing_output_stays_out(self):  # S9
        from electrum.plugins.trustedcoin.trustedcoin import Wallet_2fa
        self.make([5_000_000], anchor=False)
        billing = bitcoin.script_to_address(bytes.fromhex('0014' + '33' * 20))
        self.wallet.extra_fee = lambda: 1_000
        self.wallet.billing_info = {'billing_address_segwit': billing}
        self.wallet.make_unsigned_transaction = types.MethodType(Wallet_2fa.make_unsigned_transaction, self.wallet)
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(4_998_718, amount)  # 5 000 000 - 1 000 billing - 282 (141 vB x 2)
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        self.assertEqual(4_998_718, fin.effectiveAmount.satsInt)
        self.assertEqual([4_998_718], self.to(fin._tx, self.outside))
        self.assertEqual([1_000], self.to(fin._tx, billing))

    async def test_the_2fa_fee_warning_reads_the_recipient(self):  # S9b (review B2)
        # 282 / 5 000 = 5.64 %; recipient + billing would be 282 / 6 000 = 4.70 %: no warning
        from electrum.plugins.trustedcoin.trustedcoin import Wallet_2fa
        self.make([6_282], anchor=False)
        billing = bitcoin.script_to_address(bytes.fromhex('0014' + '33' * 20))
        self.wallet.extra_fee = lambda: 1_000
        self.wallet.billing_info = {'billing_address_segwit': billing}
        self.wallet.make_unsigned_transaction = types.MethodType(Wallet_2fa.make_unsigned_transaction, self.wallet)
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(5_000, amount)  # 6 282 - 1 000 billing - 282 (141 vB x 2)
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        self.assertEqual(5_000, fin.effectiveAmount.satsInt)
        self.assertEqual([1_000], self.to(fin._tx, billing))
        self.assertEqual(HIGH_FEE.format('5.64'), fin.warning)

    async def test_max_switched_off_keeps_the_estimate_as_an_amount(self):  # E3
        # InvoicePage.qml: switching Max off sets isMax false and leaves the text: the estimate becomes a typed amount
        self.make([5_000_000])
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(4_989_718, amount)
        parser.amountOverride.isMax = False
        self.assertEqual(4_989_718, parser.amountOverride.satsInt)
        # the invoice page's Pay gate (check_can_pay_amount) holds the amount against the spendable balance, which
        # deducts the reserve: 5 000 000 - 10 000 = 4 990 000. Before the change the estimate counted the reserve
        # (4 999 718): Pay stayed off with 'Insufficient balance', the confirmation was never reached
        self.assertIs(True, parser.canPay)
        self.assertEqual('', parser.userinfo)
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        self.assertEqual(4_989_718, fin.effectiveAmount.satsInt)
        self.assertEqual([4_989_718], self.to(fin._tx, self.outside))
        self.assertEqual([10_000], sorted(o.value for o in fin._tx.outputs() if o.address != self.outside))
        self.assertEqual([], self.reserve(fin._tx))  # an ordinary change output, not the reserve
        self.assertEqual('', fin.warning)


class TestUnchanged(_SendCase):

    async def test_without_channels(self):  # S5
        self.make([5_000_000], anchor=False)
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(4_999_780, amount)  # 5 000 000 - 220 (110 vB x 2)
        fin = self.confirm(parser)
        self.assertEqual(4_999_780, fin.effectiveAmount.satsInt)
        self.assertEqual('', fin.warning)

    async def test_a_fee_warning_without_channels(self):  # review B3
        """Max on Send, no anchor channel, a coin small against the fee rate, so the fee warning fires: since edit E1
        the note block is entered on Send whatever other warning stands, and with no reserve kept the warning stays the
        fee warning alone — no reserve note, no line break. A regression trap: green before the change too."""
        # (a coin under the unconfirmed-coin freeze threshold would be frozen, hence the fee rate, not a smaller coin)
        self.config.FEE_POLICY = 'feerate:20000'  # 20 sat/vB
        self.make([42_200], anchor=False)
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(40_000, amount)  # 42 200 - 2 200 (110 vB x 20)
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        self.assertEqual(40_000, fin.effectiveAmount.satsInt)
        self.assertEqual(HIGH_FEE.format('5.50'), fin.warning)  # 2 200 / 40 000 = 5.50 %

    async def test_an_input_of_exactly_the_reserve(self):  # S6, edit E6: the note still shown
        self.make([5_000_000, 10_000])
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(4_999_780, amount)  # the 10 000 coin left alone: 5 000 000 - 220
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        self.assertEqual(4_999_780, fin.effectiveAmount.satsInt)
        self.assertEqual([5_000_000], sorted(i.value_sats() for i in fin._tx.inputs()))
        self.assertEqual([4_999_780], [o.value for o in fin._tx.outputs()])
        self.assertEqual(RESERVE_TEXT, fin.warning)

    async def test_an_own_address(self):  # S7: the own output stays in the wallet, so no reserve is needed
        self.make([5_000_000])
        own = self.addrs[-1]
        self.assertTrue(self.wallet.is_mine(own))
        parser = self.invoice(own)
        amount, _messages = self.max_on(parser)
        self.assertEqual(4_999_780, amount)  # 5 000 000 - 220
        fin = self.confirm(parser)
        self.assertEqual(4_999_780, fin.effectiveAmount.satsInt)
        self.assertEqual([], self.reserve(fin._tx))
        self.assertEqual('', fin.warning)

    async def test_a_typed_amount(self):  # S8
        self.make([5_000_000])
        parser = self.invoice(self.outside)
        parser.amountOverride = QEAmount(amount_sat=1_000_000)
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        self.assertEqual(1_000_000, fin.effectiveAmount.satsInt)
        self.assertEqual([1_000_000], self.to(fin._tx, self.outside))
        self.assertEqual('', fin.warning)

    async def test_determine_max_without_amount_of_counts_every_output(self):  # S12 (the channel dialog's reading)
        self.make([5_000_000])
        outputs = [PartialTxOutput.from_address_and_value(self.outside, '!')]
        amount, message = self.qewallet.determine_max(mktx=lambda fee_policy: self.wallet.make_unsigned_transaction(
            coins=self.wallet.get_spendable_coins(None), outputs=outputs, fee_policy=fee_policy))
        self.assertEqual(4_999_718, amount)  # recipient 4 989 718 + reserve 10 000
        self.assertIsNone(message)


class TestChannelNote(_MaxCase):
    """BR-144 (track max-leftovers): the channel dialog's confirmation, where a fee warning and a kept reserve meet,
    shows the fee warning and then the reserve note, as Send does since BR-129 (the shape of test_qml_max_channel's
    fee-warning cell). Before BR-144 the fee warning stood alone."""

    async def test_the_channel_confirmation_shows_the_fee_warning_then_the_note(self):
        self.config.FEE_POLICY = 'feerate:69000'
        self.make([(230_000, 0)], recoverable=True)
        self.max_on()
        fin = self.confirm()
        self.assertEqual(207_304, fin.effectiveAmount.satsInt)
        self.assertEqual([10_000], [o.value for o in fin._tx.outputs() if o.is_utxo_reserve])
        self.assertEqual(HIGH_FEE.format('6.12') + '\n' + RESERVE_TEXT, fin.warning)


NOT_ENOUGH = 'Not enough funds'


class TestMaxDust(_SendCase):
    """BR-143 (track max-leftovers): Max never offers a transaction whose recipient output is below the dust limit
    (the wallet's own dust_threshold): such a Max is refused like too small a balance — on the field, on the confirmation,
    after a fee change, without channels, to an own address, with the reserve-sized coin left alone, with a single coin
    of exactly the reserve, with 2FA's retry, in the sweep window. When
    only the estimated fee makes the output dust, the field takes the zero-fee figure (determine_max's fallback, as
    below "reserve + fee") and the confirmation at the fee refuses."""

    def refused(self, fin):
        self.assertIs(False, fin.valid)
        self.assertEqual(NOT_ENOUGH, fin.warning)

    async def test_a_coin_just_above_reserve_and_fee(self):  # D1, acceptance 1
        # 2 sat/vB, 141 vB, reserve kept: the recipient would get 0 / 18 sat, and 282 / 300 even at a zero fee
        for coin in (10_282, 10_300):
            with self.subTest(coin=coin):
                self.make([coin])
                parser = self.invoice(self.outside)
                amount, messages = self.max_on(parser)
                self.assertEqual([NOT_ENOUGH], messages)
                self.assertEqual(0, amount)  # the field is not filled
                self.assertIs(False, parser.amountOverride.isMax)
                self.assertIs(False, parser.canPay)  # no confirmation offered

    async def test_the_smallest_coin_that_still_pays(self):  # D2: exactly the dust limit passes
        self.make([10_828])
        parser = self.invoice(self.outside)
        amount, messages = self.max_on(parser)
        self.assertEqual(546, amount)  # 10 828 - 282 - 10 000
        self.assertEqual([], messages)
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        self.assertEqual([546, 10_000], sorted(o.value for o in fin._tx.outputs()))
        self.assertEqual(HIGH_FEE.format('51.65') + '\n' + RESERVE_TEXT, fin.warning)  # 282 / 546

    async def test_dust_at_the_fee_takes_the_zero_fee_figure(self):  # D3
        # at 2 sat/vB the recipient would get 545 sat; at a zero fee 827
        self.make([10_827])
        parser = self.invoice(self.outside)
        amount, messages = self.max_on(parser)
        self.assertEqual(827, amount)
        self.assertEqual([], messages)
        self.assertIs(True, parser.canPay)
        fin = self.confirm(parser)
        self.refused(fin)

    async def test_a_fee_raised_on_the_confirmation(self):  # D4
        self.make([10_900])
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(618, amount)  # 10 900 - 282 - 10 000
        fin = self.confirm(parser)
        self.assertIs(True, fin.valid)
        fin.userFeerate = '3'  # 423 sat: the recipient would get 477
        self.refused(fin)

    async def test_without_channels(self):  # D5: an outside and an own address
        self.config.FEE_POLICY = 'feerate:52000'  # 110 vB x 52 = 5 720: the recipient would get 280 of 6 000
        self.make([6_000], anchor=False)
        for dest in ('outside', 'own'):
            with self.subTest(dest=dest):
                parser = self.invoice(self.outside if dest == 'outside' else self.addrs[-1])
                amount, messages = self.max_on(parser)
                self.assertEqual(6_000, amount)  # the zero-fee figure
                self.assertEqual([], messages)
                self.refused(self.confirm(parser))

    async def test_the_reserve_sized_coin_left_alone(self):  # D7: the branch that drops the reserve-sized input
        self.config.FEE_POLICY = 'feerate:52000'  # the 6 000 coin alone would leave 280
        self.make([6_000, 10_000])
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(6_000, amount)
        self.refused(self.confirm(parser))

    async def test_2fa(self):  # D6: with the billing output, then without it (trustedcoin retries, then raises)
        """Not a real 2FA wallet: a standard wallet (with its Lightning worker) with the real trustedcoin
        make_unsigned_transaction grafted on, which measures the retry without the billing output. A real 2FA wallet is
        a multisig one with no Lightning worker; the rule without a Lightning worker is measured in the core
        (test_wallet_vertical: W2 with lnworker None, W3 an imported watch-only wallet; review A, A1)."""
        from electrum.plugins.trustedcoin.trustedcoin import Wallet_2fa
        self.config.FEE_POLICY = 'feerate:32000'  # 141 vB x 32 = 4 512: 6 000 - 1 000 - 4 512 = 488
        self.make([6_000], anchor=False)
        billing = bitcoin.script_to_address(bytes.fromhex('0014' + '33' * 20))
        self.wallet.extra_fee = lambda: 1_000
        self.wallet.billing_info = {'billing_address_segwit': billing}
        self.wallet.make_unsigned_transaction = types.MethodType(Wallet_2fa.make_unsigned_transaction, self.wallet)
        parser = self.invoice(self.outside)
        amount, _messages = self.max_on(parser)
        self.assertEqual(5_000, amount)  # the zero-fee figure: 6 000 - 1 000
        self.refused(self.confirm(parser))

    async def test_a_single_coin_of_exactly_the_reserve(self):  # D8 (review A, A4)
        # the only coin is the reserve itself, so it is left alone and nothing is left to send even at a zero fee
        # (before BR-143 the zero-fee fallback built a transaction with no inputs and a recipient output of 0 —
        # review A's probe on the base; the field then stayed at 0 with no message)
        self.make([10_000])
        parser = self.invoice(self.outside)
        amount, messages = self.max_on(parser)
        self.assertEqual([NOT_ENOUGH], messages)
        self.assertEqual(0, amount)
        self.assertIs(False, parser.amountOverride.isMax)

    async def test_the_sweep_window(self):  # D9 (review B, B2): QETxSweepFinalizer, as PaymentFlow.qml makes it
        # one P2WPKH input, one P2WPKH output to the wallet: 110 vB x 2 = 220 fee
        wif = 'p2wpkh:cVcwSp488C8Riguq55Tuktgi6TpzuyLdDwUxkBDBz3yzV7FW4af2'  # a test key of test_wallet_vertical
        swept = bitcoin.address_from_private_key(wif)
        self.make([], anchor=False)

        async def sweep(coin, seed):
            raw = _funding_raw([(coin, swept)], seed=seed)

            class OneCoin:  # sweep_preparations' two questions, answered from the made-up transaction (no network)
                async def listunspent_for_scripthash(self, scripthash):
                    return [{'tx_hash': Transaction(raw).txid(), 'tx_pos': 0, 'height': 0}]

                async def get_transaction(self, txid):
                    return raw
            fin = QETxSweepFinalizer()
            self.addCleanup(delete_qobject, fin)
            fin.wallet = self.qewallet
            fin.canRbf = True
            # what the privateKeys setter and its fetch thread do, without the network: the keys, then the coins and
            # the key pairs, then the signal that runs update()
            fin._private_keys = wif
            fin._txins_and_keys = await sweep_preparations([wif], OneCoin())  # upstream #11178's name
            fin.txinsRetrieved.emit()
            return fin
        self.refused(await sweep(765, seed=1))  # 765 - 220 = 545
        fin = await sweep(100_000, seed=2)
        self.assertIs(True, fin.valid)
        self.assertEqual(99_780, fin.effectiveAmount.satsInt)  # 100 000 - 220
        self.assertEqual([99_780], [o.value for o in fin._tx.outputs()])
        self.assertEqual('', fin.warning)
