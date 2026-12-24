"""Platurum, track notice-place (BR-715, point 4): a transaction that enters the wallet twice in a row is told once.

The opening of a channel adds its funding transaction to the wallet twice: unsigned, then signed in its place
(LNWallet._open_channel_coroutine with the gate of the phone's opening window). Both events reached the notifier in one
batch, and the app's queue showed the two equal messages 20 s apart.

Behaviour: the REAL _open_channel_coroutine over a stand-in peer and gate, a real testnet wallet with one real coin (its
real signing, its real adb: two real 'new_transaction' events, counted here), the REAL TxNotifier and the app's queue as
test_qml_tx_pair.py drives them.
Expected values: by hand; the amounts computed here a second time (the coin minus what came back).
"""
import logging
import types

from electrum import bitcoin, util
from electrum.fee_policy import FeePolicy
from electrum.lnworker import LNWallet
from electrum.transaction import PartialTxOutput

from .test_qml_tx_pair import _Case, NB, received

COIN = 1_000_000


class TestTheOpeningOfAChannel(_Case):

    async def opening(self):
        """(the wallet with its coin told already, open(): the opening up to the gate's hold)"""
        w = await self.wallet()
        self.back()
        self.receive(w, '61', COIN)
        await self.run_loop(qt=True)
        self.assertEqual([received('1 000 000')], self.app.snackbars)
        self.app.snackbars.clear()
        self.clock[0] += 60
        await self.run_loop(qt=True)
        self.events = []
        self.count = lambda wallet, tx: self.events.append((tx.txid(), tx.is_complete()))   # kept: the registry is weak
        util.register_callback(self.count, ['new_transaction'])
        self.addCleanup(util.unregister_callback, self.count)
        outside = bitcoin.hash_to_segwit_addr(b'\x42' * 20, witver=0)
        tx = w.make_unsigned_transaction(
            coins=w.get_spendable_coins(None), outputs=[PartialTxOutput.from_address_and_value(outside, 400_000)],
            fee_policy=FeePolicy('feerate:2000'))
        chan = object()

        async def channel_establishment_flow(**kwargs):
            return chan, tx

        async def hold(c, funding_tx):
            pass
        core = types.SimpleNamespace(
            logger=logging.getLogger('electrum.cell'), config=types.SimpleNamespace(LIGHTNING_MAX_FUNDING_SAT=16_777_215),
            wallet=w, is_truly_recoverable=lambda c: False)

        async def open_channel():
            await LNWallet._open_channel_coroutine(
                core, peer=types.SimpleNamespace(channel_establishment_flow=channel_establishment_flow), funding_tx=tx,
                funding_sat=400_000, push_sat=0, public=False, password=None,
                gate=types.SimpleNamespace(begin=lambda c: None, end=lambda c: None, hold=hold))
            self.assertEqual([(tx.txid(), False), (tx.txid(), True)], self.events)   # the two events of one opening
            back = sum(o.value for o in tx.outputs() if w.is_mine(o.address))
            return 'New transaction: sent ' + '{:,}'.format(COIN - back).replace(',', NB) + ' sat'
        return w, open_channel

    async def watch(self, seconds):
        for _ in range(seconds // 5):
            self.clock[0] += 5
            await self.run_loop(qt=True, n=3)

    async def test_told_once(self):
        w, open_channel = await self.opening()
        sent = await open_channel()
        await self.run_loop(qt=True)
        self.assertEqual([sent], self.app.snackbars)
        await self.watch(60)
        self.assertEqual([sent], self.app.snackbars)

    async def test_with_a_payment_received_meanwhile(self):
        # with one more transaction the two events made a batch of three: «3 new transactions», the sum sent twice
        w, open_channel = await self.opening()
        sent = await open_channel()
        self.receive(w, '22', 20_000, 1)
        await self.run_loop(qt=True)
        await self.watch(60)
        self.assertEqual([sent, received('20 000')], self.app.snackbars)

    async def test_equal_words_of_two_transactions_are_two_messages(self):
        w, open_channel = await self.opening()
        first = await open_channel()
        self.receive(w, '62', 70_000, 2)
        await self.run_loop(qt=True)
        await self.watch(60)
        self.receive(w, '63', 70_000, 3)   # the same words: another transaction
        await self.watch(60)
        self.assertEqual([first, received('70 000'), received('70 000')], self.app.snackbars)
