"""Platurum, track min-funding-50k (BR-488, BR-489), plan v2 + edits E11–E13 of its check: the Open Channel window
refuses below 50 000 and accepts from 50 000; while it stays open, money that arrives updates the funds, the Max
estimate, the minimum warning and «Open Channel...» within its 250 ms window, with no leaving and no refresh.

Behaviour (real objects: a wallet restored from a seed, its real LNWallet, a real QEWallet around it and the real
QEChannelOpener — the harness of tests/qml/test_qml_max_channel.py, shape [P]: no OP_RETURN output; coins arrive through
the real adb.receive_tx_callback, so the real 'new_transaction' / 'wallet_updated' events reach QEWallet, whose
balanceChanged reaches the window; the wallet is started without a server and brought «up to date» by the address
synchronizer's answer, as tests/qml/test_qml_bg_notify.py does). The expected values are literals: fees by hand at
2 sat/vB — one input 153 vB = 306 sat, two inputs 221 vB = 442 sat; LN_UTXO_RESERVE 10 000 is kept.
- TestTheWindowsMinimum (K3): typed 49 999 is refused with the warning naming 50 000; 50 000 is accepted.
- TestArrivingMoney (BR-489): Q1 a coin arriving with Max on moves the estimate, the warning and the validity — with
  «Spend unconfirmed» on at once, off only once the coins confirm (E8); Q2 a burst while an estimate runs makes exactly
  one more; Q2b (E13) emits 100 ms apart do not postpone the refresh past the burst; Q3 a typed amount is never
  written, and «Open Channel...» (canFund) is notified when the coin lets it be pressed; Q4 the Channels page's note
  follows; Q5 a window closed or switched before the window's timer fires; Q6 balanceChanged from another thread;
  Q7 the confirmation already open keeps its own amount.
- TestTheRefusalReachesTheWindow (K6, guard): the window shows the opening's error text as it is.
"""
import asyncio
import sys
import threading
import time
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from electrum import util
from electrum.gui.qml.qetypes import QEAmount
from electrum.interface import GracefulDisconnect
from electrum.util import TxMinedInfo

from .qt_util import delete_qobject, receive_incoming_tx
from .test_qml_max_channel import _MaxCase
from .test_qml_open_result_note import _NoteCase, NODE

ONCE_CONFIRMED = ('A channel is funded from regular (on-chain) bitcoin. Your incoming bitcoin can be used once it is '
                  'confirmed.')
RECEIVE_FIRST = 'A channel is funded from regular (on-chain) bitcoin: receive some first.'


class TestTheWindowsMinimum(_MaxCase):

    async def test_49_999_refused_50_000_accepted(self):  # K3
        self.make([(5_000_000, 0)])
        got = []
        for sat in (49_999, 50_000):
            self.opener.amount = QEAmount(amount_sat=sat)
            got.append((self.opener.valid, self.opener.warning))
        self.assertEqual([(False, 'Minimum required amount: 50000 sat'), (True, '')], got)


class TestArrivingMoney(_MaxCase):

    def setUp(self):
        super().setUp()
        self.slot_errors = []
        p = mock.patch('sys.excepthook', lambda *a: self.slot_errors.append(a[1]))
        p.start()
        self.addCleanup(p.stop)

    async def started(self, coins, *, synced=True):
        """the window open on a wallet with `coins`, its estimates counted; the wallet started and up to date"""
        self.make(coins)
        self.estimates = []
        real = self.qewallet.determine_max

        def counted(*, mktx, amount_of=None):
            self.estimates.append(time.monotonic())
            return real(mktx=mktx, amount_of=amount_of)
        self.qewallet.determine_max = counted
        if synced:
            self.wallet.start_network(None)  # started without a server (its task group exists, not joined)
            self.addAsyncCleanup(self.wallet.stop)
            await self.synced(True)

    async def synced(self, value):
        """the address synchronizer's answer stands in for a server; the wallet's own listener sets its state"""
        self.wallet.adb.is_up_to_date = lambda: value
        util.trigger_callback('adb_set_up_to_date', self.wallet.adb)
        await self.pump(lambda: self.wallet.is_up_to_date() is value, 2)
        self.assertIs(value, self.wallet.is_up_to_date())

    async def pump(self, cond, seconds) -> bool:
        """the loop's callbacks and Qt's events run until cond() or `seconds` (not an assertion: the cell asserts after)"""
        deadline = time.monotonic() + seconds
        while True:
            QCoreApplication.processEvents()
            if cond():
                return True
            if time.monotonic() > deadline:
                return False
            await asyncio.sleep(0.01)

    async def max_on(self):
        self.opener.amount.isMax = True  # OpenChannelDialog.qml onToggled
        self.opener.updateMaxAmount()
        await self.pump(lambda: not self.opener._updating_max and len(self.estimates) >= 1, 5)

    def arrive(self, byte, value, i=1):
        return receive_incoming_tx(self.wallet, byte, [(self.wallet.get_receiving_addresses()[i], value)])

    def state(self):
        return self.opener.amount.satsInt, self.opener.valid, self.opener.warning

    async def test_q1_spend_unconfirmed_on(self):
        await self.started([(40_000, 0)])
        await self.max_on()
        self.assertEqual((29_694, False), self.state()[:2])
        self.arrive('c2', 60_000)
        await self.pump(lambda: self.opener.amount.satsInt != 29_694, 3)
        await self.pump(lambda: False, 0.4)  # nothing more lands after it
        self.assertEqual((89_558, True, ''), self.state())

    async def test_q1_spend_unconfirmed_off(self):  # E8: both coins unconfirmed, so the note is reachable
        self.config.WALLET_SPEND_CONFIRMED_ONLY = True
        await self.started([(40_000, 0)])
        await self.max_on()
        self.assertEqual((0, False, ONCE_CONFIRMED), self.state()[:2] + (self.opener.fundingNote,))
        txid2 = self.arrive('c3', 60_000)
        await self.pump(lambda: False, 0.6)
        self.assertEqual((0, False, ONCE_CONFIRMED), self.state()[:2] + (self.opener.fundingNote,))
        for txid in {u.prevout.txid.hex() for u in self.wallet.get_utxos()} | {txid2}:
            self.wallet.adb.add_verified_tx(txid, TxMinedInfo(_height=1000, timestamp=1700000001, txpos=1,
                                                              header_hash='01' * 32))
        util.trigger_callback('adb_set_up_to_date', self.wallet.adb)  # the synchronizer's answer after the block
        await self.pump(lambda: self.opener.amount.satsInt == 89_558, 3)
        await self.pump(lambda: False, 0.4)
        self.assertEqual((89_558, True, '', ''), self.state() + (self.opener.fundingNote,))

    async def test_q2_a_burst_while_an_estimate_runs_makes_exactly_one_more(self):
        await self.started([(40_000, 0)])
        gates, real = [], self.qewallet.determine_max

        def held(*, mktx, amount_of=None):
            gate = threading.Event()
            gates.append(gate)
            gate.wait(20)
            return real(mktx=mktx, amount_of=amount_of)
        self.qewallet.determine_max = held
        self.opener.amount.isMax = True
        self.opener.updateMaxAmount()  # estimate 1, held
        await self.pump(lambda: len(gates) == 1, 5)
        self.arrive('c4', 60_000)
        for _ in range(3):
            self.qewallet.balanceChanged.emit()
        await self.pump(lambda: False, 0.5)  # the window's 250 ms passed while estimate 1 runs
        gates[0].set()
        await self.pump(lambda: len(gates) == 2, 2)
        if len(gates) == 2:
            gates[1].set()
        await self.pump(lambda: False, 0.6)
        self.assertEqual((2, 89_558, True), (len(gates), self.opener.amount.satsInt, self.opener.valid))

    async def test_q2b_emits_100_ms_apart_do_not_postpone_the_refresh(self):  # E13
        await self.started([(40_000, 0)])
        await self.max_on()
        at_emit = []
        for _ in range(10):
            at_emit.append(len(self.estimates))
            self.qewallet.balanceChanged.emit()
            await self.pump(lambda: False, 0.1)
        self.assertGreater(at_emit[-1], at_emit[0])  # an estimate started before the last emit

    async def test_q3_a_typed_amount_is_never_written(self):  # guard (typed above both minimums: 250 000)
        # round 1, B4 (plan v2 Q3 «canFund notified»): the first coin is not above the reserve 10 000, so «Open
        # Channel...» waits (canFund False); the coin that arrives lets it be pressed, and the window says so
        await self.started([(5_000, 0)])
        self.opener.amount = QEAmount(amount_sat=250_000)
        can_fund_before = self.opener.canFund
        notified = []  # canFund as the window's binding reads it at each fundsChanged (its notify signal)
        self.opener.fundsChanged.connect(lambda: notified.append(self.opener.canFund))
        self.arrive('c5', 60_000)
        await self.pump(lambda: False, 0.8)
        self.assertEqual((250_000, False, True, 0, False, True),
                         (self.opener.amount.satsInt, self.opener.amount.isMax, self.opener.valid,
                          len(self.estimates), can_fund_before, notified[-1] if notified else 'never notified'))

    async def test_q4_the_channels_pages_note_follows(self):  # guard
        await self.started([])
        before = self.qewallet.channelFundingNote
        self.arrive('c6', 60_000, i=0)
        await self.pump(lambda: self.qewallet.channelFundingNote == '', 3)
        self.assertEqual((RECEIVE_FIRST, ''), (before, self.qewallet.channelFundingNote))

    async def test_q5_the_window_closed_before_its_timer(self):  # guard
        await self.started([(40_000, 0)])
        # a second window of its own (the harness deletes its own one at the cleanup), Max on
        from electrum.gui.qml.qechannelopener import QEChannelOpener
        op = QEChannelOpener()
        op.wallet = self.qewallet
        op.amount.isMax = True
        op.updateMaxAmount()
        await self.pump(lambda: not op._updating_max and len(self.estimates) >= 1, 5)
        n = len(self.estimates)
        self.arrive('c7', 60_000)
        await self.pump(lambda: False, 0.05)  # balanceChanged taken, the window's timer (if any) not yet fired
        delete_qobject(op)
        await self.pump(lambda: False, 0.6)
        self.assertEqual((n, []), (len(self.estimates), self.slot_errors))

    async def test_q5_the_wallet_switched_before_its_timer(self):  # guard
        await self.started([(40_000, 0)])
        await self.max_on()
        n = len(self.estimates)
        self.arrive('c8', 60_000)
        await self.pump(lambda: False, 0.05)
        self.opener.wallet = None
        await self.pump(lambda: False, 0.6)
        self.assertEqual((n, []), (len(self.estimates), self.slot_errors))

    async def test_q6_balance_changed_from_another_thread(self):
        await self.started([(40_000, 0)], synced=False)  # not up to date: the coin's own event emits nothing
        await self.max_on()
        self.arrive('c9', 60_000)
        await self.pump(lambda: False, 0.5)
        self.assertEqual(29_694, self.opener.amount.satsInt)  # the precondition: nothing refreshed it
        t = threading.Thread(target=self.qewallet.balanceChanged.emit)  # as @event_listener does on the asyncio thread
        t.start()
        t.join(5)
        await self.pump(lambda: self.opener.amount.satsInt == 89_558, 3)
        self.assertEqual((89_558, True), (self.opener.amount.satsInt, self.opener.valid))

    async def test_q7_the_open_confirmation_keeps_its_amount(self):  # a window valid in both worlds: 250 000 - 10 306
        await self.started([(250_000, 0)])
        await self.max_on()
        self.opener.openChannel()
        fin = self.opener.finalizer
        self.assertIsNotNone(fin)
        before = (fin.amount.satsInt, fin.amount.isMax)
        self.arrive('ca', 60_000)
        await self.pump(lambda: self.opener.amount.satsInt == 299_558, 3)  # 310 000 - 10 000 - 442
        self.assertEqual((299_558, (239_694, True)),
                         (self.opener.amount.satsInt, (fin.amount.satsInt, fin.amount.isMax)))


class TestTheRefusalReachesTheWindow(_NoteCase):

    def test_k6_the_window_shows_the_text_as_it_is(self):  # guard
        text = ('The node refused to open the channel: it accepts only larger channels. Try a larger amount or another '
                'node.\n\nThe node\'s reply: “chan size of 0.0005 BTC is below min chan size of 0.001 BTC”')

        class Refused(GracefulDisconnect):
            def __str__(self):
                return text
        shown = []
        self.opener.channelOpenError.connect(shown.append)
        failed = self.open_with(raises=Refused())
        QCoreApplication.processEvents()
        self.assertEqual(([text], {NODE}), (shown, failed))
