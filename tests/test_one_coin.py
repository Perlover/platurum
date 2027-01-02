"""Platurum, track one-coin (BR-882): the wallet offers no payment the coin of another one that was just sent, and takes the
coins back however that one ends.

Behaviour, without a GUI (the windows and pages: tests/qml/test_qml_one_coin.py, test_qml_one_coin_pages.py; a swap:
tests/qml/test_one_coin_swap.py). A real testnet wallet; what a server says is given by hand (set_broadcasting,
adb.receive_tx_callback), its answers to the wallet's question come from a stand-in network (test_paid_once.Answers).
- TestHeldCoins: what is offered, and the figures, from the mark to the end; whoever waits is told of every end.
- TestTheClaim: start_broadcasting, the last question before a payment is sent, on one thread and on two; the batcher.
- TestReplacing: a payment whose fee was bumped; a local transaction sent again.
- TestTheBatcher: a sweep of the batcher that needs a coin of the wallet, while a payment is on its way.
- TestTheReserve: the coins kept for anchor channels while the change of a payment is on its way.
- TestTheClassicWindow: the mark of the classic window goes after an exception it does not know.
Expected values: literals, by hand: a coin of 300 000, 50 000 paid, a fee of 1 000: 249 000 come back.
"""
import sys
import threading
import types
from unittest import mock

from electrum import util
from electrum.fee_policy import FixedFeePolicy
from electrum.transaction import PartialTxOutput, Transaction
from electrum.util import OldTaskGroup
from electrum.wallet import Abstract_Wallet

from . import restore_wallet_from_text__for_unittest
from .explain_next_helpers import mine, receive
from .hard_timeout import HardTimeout
from .test_paid_once import Answers, OTHER_SEED, SEED, _Case
from .test_txbatcher import MockNetwork, OUTGOING_ADDRESS, SWAP_SWEEP_INFO, add_contested_sweep


class _OneCoin(HardTimeout, _Case):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.changes = 0
        util.register_callback(self.on_change, ['txs_on_their_way'])
        self.addCleanup(util.unregister_callback, self.on_change)

    def on_change(self, wallet):
        self.changes += wallet is self.w

    def wallet(self, seed=SEED, coins=(300_000,)):
        w = restore_wallet_from_text__for_unittest(seed, path=None, config=self.config, gap_limit=20)['wallet']
        for i, value in enumerate(coins):
            receive(w, value, w.get_receiving_addresses()[i])
        return w

    def free(self):
        return sorted(coin.value_sats() for coin in self.w.get_spendable_coins())

    def taking(self, tx, sat=60_000, fee=1000):
        """another payment with the coins of `tx`, as a window holds it that was opened before `tx` was sent"""
        return self.pay((self.place(), sat), coins=self.coins_of(tx), fee=fee)

    def sweep(self):
        """300 000 of another wallet, 1 000 of them the fee, to an address of ours"""
        other = _OneCoin.wallet(self, OTHER_SEED)
        return self.pay((self.w.get_receiving_addresses()[7], '!'), wallet=other, coins=other.get_spendable_coins())


class TestHeldCoins(_OneCoin):

    def figures(self):
        bd = self.w.onchain_breakdown()
        return self.free(), self.w.get_spendable_balance_sat(), bd['total'], bd['held'], self.w.get_held_balance_sat(), bd['c'] + bd['u']

    async def test_from_the_mark_to_the_history(self):
        tx = self.pay((self.place(), 50_000))
        seen = [self.figures()]
        for do in (self.sending, self.accepted, self.hear):
            do(tx)
            seen.append(self.figures())
        whole, held = ([300_000], 300_000, 300_000, 0, 0, 300_000), ([], 0, 0, 300_000, 300_000, 300_000)
        self.assertEqual([whole, held, held, ([249_000], 249_000, 249_000, 0, 0, 249_000)], seen)

    async def test_another_coin_stays_on_offer(self):
        self.w = self.wallet(coins=(300_000, 200_000))
        tx = self.pay((self.place(), 50_000), coins=[c for c in self.w.get_utxos() if c.value_sats() == 300_000])
        self.sending(tx)
        self.assertEqual([200_000], self.free())
        second = self.pay((self.place(), 50_000))
        self.assertEqual(set(), {i.prevout for i in tx.inputs()} & {i.prevout for i in second.inputs()})

    async def test_every_end_gives_the_coins_back_and_is_told(self):
        for end, free in (('refused', [300_000]), ('replaced', [235_000]), ('denied twice', [300_000])):
            with self.subTest(end):
                self.w = self.wallet()
                tx = self.pay((self.place(), 50_000))
                other = self.taking(tx, fee=5000)   # 300 000 - 60 000 - 5 000
                self.sending(tx)
                if end != 'refused':
                    self.accepted(tx)
                await self.turns()
                self.assertEqual([], self.free())
                self.changes = 0
                if end == 'refused':
                    self.ended(tx)
                elif end == 'replaced':
                    self.hear(other)
                else:
                    await self.denied_twice(tx)
                await self.turns()
                self.assertEqual((free, 1), (self.free(), self.changes))

    async def denied_twice(self, tx):
        self.w.network, self.w.taskgroup = Answers(tx.txid(), [False, False]), OldTaskGroup()
        with mock.patch.object(Abstract_Wallet, 'ACCEPTED_TX_ASK_INTERVAL', 0.01):
            self.w._start_following_accepted_tx(tx.txid(), self.w._txs_accepted[tx.txid()])
            await self.until(lambda: not self.w._txs_accepted, 'the second denial')
            await self.turns()
        self.assertTrue(await self.end_group(self.w.taskgroup))
        self.w.network = self.w.taskgroup = None

    async def test_heard_is_told(self):
        tx = self.pay((self.place(), 50_000))
        self.accepted(tx)
        await self.turns()
        self.changes = 0
        self.hear(tx)
        await self.turns()
        self.assertEqual(1, self.changes)
        self.hear(self.pay((self.place(), 10_000)))   # nothing was on its way: nobody waits for that
        await self.turns()
        self.assertEqual(1, self.changes)

    async def test_heard_between_the_two_readings(self):
        """the coins are read, and the wallet hears of the transaction before the reader looks further: its coin is not offered"""
        tx = self.pay((self.place(), 50_000))
        self.accepted(tx)
        real = self.w.get_utxos

        def then_heard(*a, **kw):
            coins = real(*a, **kw)
            self.hear(tx)
            return coins
        with mock.patch.object(self.w, 'get_utxos', then_heard):
            self.assertEqual([], self.free())
        self.assertEqual([249_000], self.free())

    async def test_what_will_be_there_once_it_is_heard(self):
        tx = self.pay((self.place(), 50_000))
        self.accepted(tx)
        self.assertEqual((0, 249_000), (self.w.get_spendable_balance_sat(), self.w.get_spendable_balance_once_heard_sat()))
        self.config.WALLET_SPEND_CONFIRMED_ONLY = True   # the change will not be confirmed then
        self.assertEqual(0, self.w.get_spendable_balance_once_heard_sat())

    async def test_a_sweep_is_no_payment(self):
        self.accepted(self.sweep())
        self.assertEqual((1, [300_000], False, 300_000),
                         (len(self.w._txs_accepted), self.free(), self.w.is_payment_on_its_way(),
                          self.w.get_spendable_balance_once_heard_sat()))
        self.sending(self.pay((self.place(), 50_000)))
        self.assertTrue(self.w.is_payment_on_its_way())


class TestTheClaim(_OneCoin):

    async def test_one_coin_one_payment(self):
        one = self.pay((self.place(), 50_000))
        two = self.taking(one, fee=9000)   # (a higher fee would replace the first one)
        claim = self.w.start_broadcasting
        self.assertEqual([True, False, True], [claim(one), claim(two), claim(one)])   # (the same one is sent again)
        self.assertEqual([one.txid()], list(self.w._txs_being_sent))
        self.accepted(one)
        self.assertEqual([False, True], [claim(two), claim(one)])
        self.ended(one)
        self.hear(one)
        self.assertEqual([False, True], [claim(two), claim(one)])
        self.ended(one)
        self.w.adb.remove_transaction(one.txid())
        self.assertTrue(claim(two))

    async def test_refused_the_coin_is_free_for_the_other(self):
        one = self.pay((self.place(), 50_000))
        two = self.taking(one)
        self.assertTrue(self.w.start_broadcasting(one))
        self.ended(one)
        self.assertEqual([True, False], [self.w.start_broadcasting(two), self.w.start_broadcasting(one)])

    async def test_a_coin_the_batcher_is_about_to_send(self):
        tx = self.pay((self.place(), 50_000))
        held = {tx.inputs()[0].prevout}
        with mock.patch.object(self.w.txbatcher, 'get_held_coins', lambda: set(held)):
            self.assertFalse(self.w.start_broadcasting(tx))
            self.assertEqual({}, self.w._txs_being_sent)
            self.assertEqual(300_000, self.w.get_held_balance_sat())
        self.assertTrue(self.w.start_broadcasting(tx))

    async def test_the_question_and_the_mark_are_one_step(self):
        """another thread claims the coin after the question was answered and before the mark is set: it has to wait"""
        one = self.pay((self.place(), 50_000))
        two = self.taking(one)
        real, won, done = self.w.is_coin_taken_by_another_tx, [], threading.Event()

        def claim_two():
            won.append(self.w.start_broadcasting(two))
            done.set()
        other = threading.Thread(target=claim_two, daemon=True)

        def then_the_other(tx):
            taken = real(tx)
            if tx is one:
                other.start()
                done.wait(0.5)   # (it cannot be done while it waits for the lock)
            return taken
        with mock.patch.object(self.w, 'is_coin_taken_by_another_tx', then_the_other):
            won.append(self.w.start_broadcasting(one))
            other.join(10)
        self.assertEqual(([True, False], [one.txid()]), (won, list(self.w._txs_being_sent)))

    async def test_two_threads(self):
        """the GUI thread and the one of a 2FA code, each with a payment from the one coin"""
        one = self.pay((self.place(), 50_000))
        two = self.taking(one)
        pauses = sys.getswitchinterval()
        self.addCleanup(sys.setswitchinterval, pauses)
        sys.setswitchinterval(1e-6)
        winners = []
        for _ in range(100):
            together, won = threading.Barrier(2), []

            def claim(tx):
                together.wait(10)
                if self.w.start_broadcasting(tx):
                    won.append(tx.txid())
            threads = [threading.Thread(target=claim, args=(tx,), daemon=True) for tx in (one, two)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(10)
            self.assertEqual([False, False], [t.is_alive() for t in threads])
            self.assertEqual(won, list(self.w._txs_being_sent))
            winners.append(len(won))
            self.ended(one)
            self.ended(two)
        self.assertEqual([1] * 100, winners)


class TestReplacing(_OneCoin):

    async def test_a_bumped_payment_takes_its_old_change_with_it(self):
        self.w = self.wallet(coins=(300_000, 200_000))
        first = self.pay((self.place(), 50_000), coins=[c for c in self.w.get_utxos() if c.value_sats() == 300_000])
        bumped = self.taking(first, fee=9000)
        self.hear(first)
        self.assertEqual([200_000, 249_000], self.free())
        child = self.pay((self.w.get_receiving_addresses()[9], 100_000), coins=[c for c in self.w.get_utxos() if c.value_sats() == 249_000])
        self.hear(child)   # a payment to ourselves from the change: 100 000 and 148 000
        self.assertEqual([100_000, 148_000, 200_000], self.free())
        late = self.pay((self.place(), 50_000), coins=[c for c in self.w.get_utxos() if c.value_sats() == 148_000])
        self.sending(bumped)
        self.assertEqual([200_000], self.free())
        self.assertFalse(self.w.start_broadcasting(late))   # made before the bump was sent: it would go with its coin
        self.ended(bumped)
        self.assertEqual([100_000, 148_000, 200_000], self.free())

    async def test_a_local_transaction_sent_again_keeps_its_change(self):
        tx = self.pay((self.place(), 50_000))
        self.assertTrue(self.w.adb.add_transaction(tx))
        self.assertEqual([249_000], self.free())
        self.sending(tx)
        self.assertEqual(([249_000], 249_000), (self.free(), self.w.get_spendable_balance_once_heard_sat()))


class TestTheBatcher(_OneCoin):
    """the sweep gives all its value away (an HTLC transaction signed by both sides does): only a confirmed coin of the
    wallet can pay its fee. It is urgent: it waits for that coin, and for no block more"""

    def setUp(self):
        super().setUp()
        self.config.FEE_POLICY = 'feerate:5000'

    def scene(self, *coins):
        """confirmed coins; a payment of 50 000 from the first one, not sent; the batch of the sweep"""
        self.w = self.wallet(coins=coins)
        self.w.db.put('stored_height', 1010)
        for coin in self.w.get_utxos():
            mine(self.w, coin.prevout.txid.hex(), 1000)
        self.w.network = MockNetwork(self.config)
        self.addCleanup(setattr, self.w, 'network', None)
        payment = self.pay((self.place(), 50_000), coins=[c for c in self.w.get_utxos() if c.value_sats() == coins[0]])
        value = SWAP_SWEEP_INFO.txin.value_sats()
        self.swept = add_contested_sweep(self.w, txout=PartialTxOutput.from_address_and_value(OUTGOING_ADDRESS, value))
        self.w.txbatcher.add_sweep_input('default', self.swept)
        batch, = self.w.txbatcher.tx_batches.values()
        return payment, batch

    async def look(self, batch):
        """the batcher looks once; for each transaction it sent: the coins that are not the swept one"""
        await batch.run_iteration()
        sent = []
        while not self.w.network._tx_queue.empty():
            spent = [txin.prevout for txin in self.w.network._tx_queue.get_nowait().inputs()]
            self.assertIn(self.swept.txin.prevout, spent)
            sent.append([prevout for prevout in spent if prevout != self.swept.txin.prevout])
        return sent

    async def test_it_waits_and_builds_as_soon_as_the_coin_is_free(self):
        """no block comes here: a batch that was put off to the next one would send nothing at the end"""
        for end in ('refused', 'mined'):
            with self.subTest(end):
                payment, batch = self.scene(300_000)
                self.assertTrue(self.w.start_broadcasting(payment))
                seen = [await self.look(batch)]
                if end == 'refused':
                    self.ended(payment)
                    coin = payment.inputs()[0].prevout
                else:
                    self.accepted(payment)
                    seen.append(await self.look(batch))
                    self.hear(payment)
                    seen.append(await self.look(batch))   # its change is not confirmed: as with no payment on its way
                    mine(self.w, payment.txid(), 1010)
                    coin, = [c.prevout for c in self.w.get_utxos() if c.prevout.txid.hex() == payment.txid()]
                self.assertEqual([[]] * len(seen), seen)
                self.assertEqual([[coin]], await self.look(batch))

    async def test_it_takes_another_coin_at_once(self):
        payment, batch = self.scene(300_000, 200_000)
        other, = [c.prevout for c in self.w.get_utxos() if c.value_sats() == 200_000]
        self.assertTrue(self.w.start_broadcasting(payment))
        self.assertEqual([[other]], await self.look(batch))


class TestTheReserve(_OneCoin):
    """10 000 sat are kept for the anchor channels (LN_UTXO_RESERVE's default)"""

    def wallet(self, seed=SEED, coins=(300_000,)):
        w = super().wallet(seed, coins)
        w.lnworker = types.SimpleNamespace(has_anchor_channels=lambda: True)
        self.addCleanup(setattr, w, 'lnworker', None)
        return w

    async def test_the_change_coming_back_is_ours(self):
        self.assertFalse(self.w.is_low_reserve())
        tx = self.pay((self.place(), 50_000))
        for do in (self.sending, self.accepted, self.hear):
            do(tx)
            self.assertFalse(self.w.is_low_reserve(), do.__name__)

    async def test_too_little_comes_back(self):
        """a payment that leaves 5 000 touches the reserve: said at once"""
        self.w.lnworker = None   # (the wallet itself would not make it)
        tx = self.pay((self.place(), 294_000))
        self.w.lnworker = types.SimpleNamespace(has_anchor_channels=lambda: True)
        self.sending(tx)
        self.assertTrue(self.w.is_low_reserve())

    async def test_a_sweep_may_never_come(self):
        self.w = self.wallet(coins=(5_000,))
        self.assertTrue(self.w.is_low_reserve())
        self.accepted(self.sweep())
        self.assertTrue(self.w.is_low_reserve())


class TestTheClassicWindow(_OneCoin):

    async def test_an_exception_it_does_not_know(self):
        from electrum.gui.qt import send_tab
        tx, made = self.pay((self.place(), 50_000)), []
        tab = types.SimpleNamespace(wallet=self.w, network=None, window=mock.Mock())
        with mock.patch.object(send_tab, 'WaitingDialog', lambda *a: made.append(a)):
            send_tab.SendTab.broadcast_transaction(tab, tx)
        self.assertEqual([], self.free())
        on_error, error = made[0][4], (ValueError, ValueError('boom'), None)
        on_error(error)
        self.assertEqual([300_000], self.free())
        tab.window.on_error.assert_called_once_with(error)
