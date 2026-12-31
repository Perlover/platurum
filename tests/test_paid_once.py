"""Platurum, track paid-once (BR-831, BR-832): an invoice paid on-chain is not offered for payment again while the wallet has
not heard of the transaction, and is offered again once the transaction is known not to come.

Behaviour, without a GUI (the pages: tests/qml/test_qml_second_link_same.py, TestTheServerIsSilent):
- TestWhatWasSent: a real testnet wallet with two coins of 300 000 sat; what a server says is given by hand (set_broadcasting,
  adb.receive_tx_callback); its answers to the wallet's question come from a stand-in network, one by one.
- TestLightningInvoicePaidOnChain: the same wallet, real BOLT-11 invoices with a fallback address.
- TestWithAServer: the wallet's own synchronizer against the toy server, which can be made silent, or answer from an index
  that is behind its node.
- TestThreads: the server's answer, the arrival of the transaction and a reader, each on a thread of its own.
Every payment goes to a fresh address from outside: the wallet sums all it ever paid to one address.
Expected values: literals.
"""
import asyncio
import threading
import time
from unittest import mock

from electrum import bitcoin, util
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED, TX_HEIGHT_UNCONF_PARENT, TX_HEIGHT_LOCAL
from electrum.bitcoin import COIN
from electrum.fee_policy import FixedFeePolicy
from electrum.interface import Interface, PaddedRSTransport, ServerAddr
from electrum.invoices import (Invoice, Request, PR_UNPAID, PR_PAID, PR_INFLIGHT, PR_FAILED, PR_UNCONFIRMED, PR_BROADCASTING,
                               PR_BROADCAST)
from electrum.lnutil import Direction
from electrum.simple_config import SimpleConfig
from electrum.transaction import PartialTxOutput, Transaction, TxOutput
from electrum.util import OldTaskGroup
from electrum.wallet import Abstract_Wallet, Wallet
from electrum.wallet_db import WalletDB

from . import ElectrumTestCase, restore_wallet_from_text__for_unittest
from .explain_next_helpers import bolt11, receive
from .toyserver.toynetwork import ToyNetwork
from .toyserver.toyserver import ToyServer, ToyServerSession

SEED = 'cross end slow expose giraffe fuel track awake turtle capital ranch pulp'
OTHER_SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
TWO_KEYS = ('p2wpkh:cN9spWsvaxA8taS7DFMxnk1yJD2gaF2PX1npuTpy3vuZFJdwavaw '
            'p2wpkh:cVDXzzQg6RoCTfiKpe8MBvmm5d5cJc6JLuFApsFDKwWa6F5TVHpD')


class Answers:
    """the network as the wallet asks it: a server's answers about the history of an address, one per question; after the last
    one every question waits, until `let_go`: then it is a denial"""
    def __init__(self, txid, answers):
        self.txid, self.answers = txid, list(answers)
        self.asked = []
        self.waits, self.let_go = asyncio.Event(), asyncio.Event()

    async def get_history_for_scripthash(self, sh):
        self.asked.append(sh)
        if not self.answers:
            self.waits.set()
            await self.let_go.wait()
        answer = self.answers.pop(0) if self.answers else False
        if isinstance(answer, Exception):
            raise answer
        other = {'tx_hash': '77' * 32, 'height': 5}
        return [other, {'tx_hash': self.txid, 'height': 0}] if answer else [other]


class _Case(ElectrumTestCase):
    TESTNET = True

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self._places = 0
        self.told = []

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.w = self.wallet()
        util.register_callback(self.on_invoice_status, ['invoice_status'])
        self.addCleanup(util.unregister_callback, self.on_invoice_status)

    def on_invoice_status(self, wallet, key, status):
        self.told.append((key, status))

    def wallet(self, seed=SEED):
        w = restore_wallet_from_text__for_unittest(seed, path=None, config=self.config, gap_limit=20)['wallet']
        for i in range(2):
            receive(w, 300_000, w.get_receiving_addresses()[i])
        return w

    def place(self):
        """a fresh address from outside"""
        self._places += 1
        return bitcoin.script_to_address(bytes.fromhex('0014' + '%040x' % (0xabc000 + self._places)))

    def invoice(self, *outputs, save=True, message='coffee'):
        """on-chain, [(address, amount), ...]"""
        amounts = [v for _a, v in outputs]
        inv = Invoice(amount_msat='!' if '!' in amounts else sum(amounts) * 1000, message=message, time=1700000000, exp=0,
                      height=0, lightning_invoice=None,
                      outputs=[PartialTxOutput.from_address_and_value(a, v) for a, v in outputs])
        if save:
            self.w.save_invoice(inv)
        return inv

    def pay(self, *outputs, wallet=None, coins=None, fee=1000):
        w = wallet or self.w
        tx = w.make_unsigned_transaction(outputs=[PartialTxOutput.from_address_and_value(a, v) for a, v in outputs],
                                         coins=coins, fee_policy=FixedFeePolicy(fee))
        w.sign_transaction(tx, password=None)
        self.assertTrue(tx.is_complete())
        return Transaction(tx.serialize())

    def coins_of(self, tx):
        spent = [i.prevout for i in tx.inputs()]
        return [c for c in self.w.get_utxos() if c.prevout in spent]

    def hear(self, tx, height=TX_HEIGHT_UNCONFIRMED):
        self.w.adb.receive_tx_callback(tx, tx_height=height)

    def sending(self, tx):
        self.w.set_broadcasting(tx, broadcasting_status=PR_BROADCASTING)

    def accepted(self, tx):
        self.w.set_broadcasting(tx, broadcasting_status=PR_BROADCAST)

    def ended(self, tx):
        self.w.set_broadcasting(tx, broadcasting_status=None)

    async def turns(self, n=5):
        """what was scheduled on the loop has run"""
        for _ in range(n):
            await asyncio.sleep(0)

    async def status(self, inv, wallet=None):
        await self.turns()
        return (wallet or self.w).get_invoice_status(inv)

    async def end_group(self, group):
        """the wallet's task group is cancelled, as Abstract_Wallet.stop does it; False: a task outlived its cancellation (it is
        ended by force then, or it would hold up the end of the cell)"""
        ending = asyncio.ensure_future(group.cancel_remaining())
        await asyncio.wait([ending], timeout=2)
        ended = ending.done()
        while not ending.done():
            for task in asyncio.all_tasks():
                if '_follow_accepted_tx' in repr(task):
                    task.cancel()
            await asyncio.wait([ending], timeout=0.05)
        return ended

    async def until(self, cond, what, s=10):
        for _ in range(int(s / 0.01)):
            if cond():
                return
            await asyncio.sleep(0.01)
        self.fail(f'did not happen: {what}')


class TestWhatWasSent(_Case):

    async def one(self):
        a = self.place()
        inv = self.invoice((a, 50_000))
        return a, inv, self.pay((a, 50_000))

    async def test_accepted_until_heard(self):
        _a, inv, tx = await self.one()
        self.assertEqual(PR_UNPAID, await self.status(inv))
        self.sending(tx)
        self.assertEqual(PR_BROADCASTING, await self.status(inv))
        self.accepted(tx)
        self.assertEqual(PR_BROADCAST, await self.status(inv))
        self.hear(tx)
        self.assertEqual(PR_UNCONFIRMED, await self.status(inv))
        self.assertEqual([PR_BROADCASTING, PR_BROADCAST, PR_UNCONFIRMED], [s for k, s in self.told if k == inv.get_id()])
        # nothing is left of it: the wallet's transaction goes, the invoice can be paid
        self.w.adb.remove_transaction(tx.txid())
        self.assertEqual(PR_UNPAID, await self.status(inv))

    async def test_heard_before_the_answer(self):
        _a, inv, tx = await self.one()
        self.sending(tx)
        self.hear(tx)
        await self.turns()
        self.accepted(tx)
        self.assertEqual(PR_UNCONFIRMED, await self.status(inv))
        self.w.adb.remove_transaction(tx.txid())
        self.assertEqual(PR_UNPAID, await self.status(inv))

    async def test_heard_while_nobody_ends_the_sending(self):
        # (the classic window leaves it so after an exception it does not know)
        _a, inv, tx = await self.one()
        self.sending(tx)
        self.hear(tx)
        self.assertEqual(PR_UNCONFIRMED, await self.status(inv))
        self.w.adb.remove_transaction(tx.txid())
        self.assertEqual(PR_UNPAID, await self.status(inv))

    async def test_every_copy_and_every_id_gets_one_answer(self):
        a, inv, tx = await self.one()
        again = Invoice(amount_msat=50_000_000, message='coffee', time=1700000007, exp=0, height=0, lightning_invoice=None,
                        outputs=[PartialTxOutput.from_address_and_value(a, 50_000)])   # the link tapped again, not saved
        self.assertNotEqual(inv.get_id(), again.get_id())
        for do, expected in ((self.sending, PR_BROADCASTING), (self.accepted, PR_BROADCAST)):
            do(tx)
            self.assertEqual([expected, expected], [await self.status(inv), await self.status(again)])

    async def test_refused(self):
        _a, inv, tx = await self.one()
        self.sending(tx)
        self.ended(tx)
        self.assertEqual(PR_UNPAID, await self.status(inv))
        self.assertEqual([PR_BROADCASTING, PR_UNPAID], [s for k, s in self.told if k == inv.get_id()])
        # sent again and accepted
        self.sending(tx)
        self.accepted(tx)
        self.assertEqual(PR_BROADCAST, await self.status(inv))

    async def test_a_second_sending_refused_does_not_end_the_acceptance(self):
        _a, inv, tx = await self.one()
        self.accepted(tx)
        self.sending(tx)
        self.assertEqual(PR_BROADCAST, await self.status(inv))
        self.ended(tx)
        self.assertEqual(PR_BROADCAST, await self.status(inv))

    async def test_a_transaction_the_wallet_will_not_hear_of(self):
        a, inv, _tx = await self.one()
        foreign = self.pay((a, 50_000), wallet=self.wallet(OTHER_SEED))
        self.sending(foreign)
        self.assertEqual(PR_BROADCASTING, await self.status(inv))
        self.accepted(foreign)
        self.assertEqual(PR_UNPAID, await self.status(inv))

    # --- the end «replaced» ---
    async def test_a_local_transaction_with_the_same_coin_ends_nothing(self):
        # e.g. a channel opened, a transaction saved, while the wallet still takes the coin for free
        _a, inv, tx = await self.one()
        self.accepted(tx)
        local = self.pay((self.place(), 60_000), coins=self.coins_of(tx))
        self.assertEqual(tx.inputs()[0].prevout, local.inputs()[0].prevout)
        self.assertTrue(self.w.adb.add_transaction(local))
        self.assertEqual(PR_BROADCAST, await self.status(inv))
        self.assertEqual(TX_HEIGHT_LOCAL, self.w.adb.get_tx_height(local.txid()).height())

    async def test_a_transaction_from_the_server_with_the_same_coin(self):
        for height in (TX_HEIGHT_UNCONFIRMED, TX_HEIGHT_UNCONF_PARENT):
            with self.subTest(height=height):
                self.w = self.wallet()
                _a, inv, tx = await self.one()
                self.accepted(tx)
                self.told.clear()
                self.hear(self.pay((self.place(), 60_000), coins=self.coins_of(tx)), height)
                self.assertEqual(PR_UNPAID, await self.status(inv))
                self.assertEqual([(inv.get_id(), PR_UNPAID)], self.told)

    async def test_a_transaction_from_the_server_with_one_of_its_two_coins(self):
        for spent in (0, 1):
            with self.subTest(spent=spent):
                self.w = self.wallet()
                a = self.place()
                inv = self.invoice((a, 400_000))
                tx = self.pay((a, 400_000))
                self.assertEqual(2, len(tx.inputs()))
                self.accepted(tx)
                self.assertEqual(PR_BROADCAST, await self.status(inv))
                coin = tx.inputs()[spent].prevout
                other = self.pay((self.place(), 60_000), coins=[c for c in self.w.get_utxos() if c.prevout == coin])
                self.assertEqual([coin], [i.prevout for i in other.inputs()])
                self.hear(other)
                self.assertEqual(PR_UNPAID, await self.status(inv))

    async def test_a_transaction_from_the_server_with_another_coin_ends_nothing(self):
        _a, inv, tx = await self.one()
        self.accepted(tx)
        spent = tx.inputs()[0].prevout
        other = self.pay((self.place(), 60_000), coins=[c for c in self.w.get_utxos() if c.prevout != spent])
        self.assertNotIn(spent, [i.prevout for i in other.inputs()])
        self.hear(other)
        self.assertEqual(PR_BROADCAST, await self.status(inv))

    # --- which invoices a transaction pays ---
    async def test_which_invoices_it_pays(self):
        a, b = self.place(), self.place()
        for name, asked, paid, expected in (
                ('another amount', [(a, 40_000)], [(a, 50_000)], PR_UNPAID),
                ('Max', [(a, '!')], [(a, 50_000)], PR_BROADCAST),
                ('Max to another', [(b, '!')], [(a, 50_000)], PR_UNPAID),
                ('both outputs', [(a, 50_000), (b, 20_000)], [(b, 20_000), (a, 50_000)], PR_BROADCAST),
                ('one of two outputs', [(a, 50_000), (b, 20_000)], [(a, 50_000)], PR_UNPAID),
                ('two equal outputs, both', [(a, 50_000), (a, 50_000)], [(a, 50_000), (a, 50_000)], PR_BROADCAST),
                ('two equal outputs, one', [(a, 50_000), (a, 50_000)], [(a, 50_000)], PR_UNPAID),
                ('an amount and Max, one output', [(a, 50_000), (a, '!')], [(a, 50_000)], PR_UNPAID),
                ('no amount', [(a, 0)], [(a, 50_000)], PR_UNPAID),
                ('no outputs', [], [(a, 50_000)], PR_UNPAID)):
            with self.subTest(name):
                self.w = self.wallet()
                inv = self.invoice(*asked, save=False)
                self.accepted(self.pay(*paid))
                self.assertEqual(expected, await self.status(inv))

    async def test_two_invoices_in_one_transaction(self):
        a, b = self.place(), self.place()
        one, two, three = self.invoice((a, 50_000)), self.invoice((a, 20_000)), self.invoice((b, 20_000))
        self.accepted(self.pay((a, 50_000), (a, 20_000)))
        self.assertEqual([PR_BROADCAST, PR_BROADCAST, PR_UNPAID], [await self.status(i) for i in (one, two, three)])

    async def test_a_request_of_ours_is_not_touched(self):
        address = self.w.get_receiving_addresses()[5]
        request = Request(amount_msat=50_000_000, message='', time=1700000000, exp=0, height=0, payment_hash=None,
                          outputs=[PartialTxOutput.from_address_and_value(address, 50_000)])
        inv = self.invoice((address, 50_000))
        self.accepted(self.pay((address, 50_000)))
        self.assertEqual([PR_UNPAID, PR_BROADCAST], [await self.status(request), await self.status(inv)])

    # --- the end «the server does not have it» ---
    async def ask(self, *answers):
        """accepted, and the server's answers to the wallet's questions; the invoice's status after all of them"""
        self.w = self.wallet()
        _a, inv, tx = await self.one()
        self.net = self.w.network = Answers(tx.txid(), answers)
        self.w.taskgroup = OldTaskGroup()
        self.told.clear()
        with mock.patch.object(Abstract_Wallet, 'ACCEPTED_TX_ASK_INTERVAL', 0.01):
            self.accepted(tx)
            await self.until(lambda: not self.net.answers and (self.net.waits.is_set() or not self.w._txs_accepted), 'answers')
            status = await self.status(inv)
        self.group = self.w.taskgroup
        self.sent = tx
        self.assertTrue(await self.end_group(self.group))
        self.w.network = self.w.taskgroup = None
        return status

    async def test_the_answers_of_the_server(self):
        no, has, silent = False, True, RuntimeError('no connection')
        for name, answers, expected, told in (
                ('one denial', [no], PR_BROADCAST, [PR_BROADCAST]),
                ('two in a row', [no, no], PR_UNPAID, [PR_BROADCAST, PR_UNPAID]),
                ('a denial, has it, a denial', [no, has, no], PR_BROADCAST, [PR_BROADCAST]),
                ('has it, then dropped', [has, no, no], PR_UNPAID, [PR_BROADCAST, PR_UNPAID]),
                ('no answers at all', [silent, silent, silent], PR_BROADCAST, [PR_BROADCAST]),
                ('no answer between two denials', [no, silent, no], PR_UNPAID, [PR_BROADCAST, PR_UNPAID])):
            with self.subTest(name):
                self.assertEqual(expected, await self.ask(*answers))
                self.assertEqual(told, [s for _k, s in self.told])

    async def test_the_question(self):
        # the history of the address the coin was on: the wallet's first or second one
        await self.ask(False)
        ours = [bitcoin.address_to_scripthash(a) for a in self.w.get_receiving_addresses()[:2]]
        self.assertEqual(1, len(set(self.net.asked)))
        self.assertIn(self.net.asked[0], ours)

    async def test_the_first_question_comes_after_two_minutes(self):
        self.assertEqual(120, Abstract_Wallet.ACCEPTED_TX_ASK_INTERVAL)
        slept = []

        async def sleep(seconds):
            slept.append((seconds, len(self.net.asked)))
            await asyncio.Event().wait()
        _a, _inv, tx = await self.one()
        self.net = self.w.network = Answers(tx.txid(), [])
        self.w.taskgroup = OldTaskGroup()
        fake = mock.Mock(wraps=asyncio, sleep=sleep)
        with mock.patch('electrum.wallet.asyncio', fake):
            self.accepted(tx)
            await self.until(lambda: slept, 'the wait')
        self.assertEqual([(120, 0)], slept)
        self.assertTrue(await self.end_group(self.w.taskgroup))

    async def waits(self, inv, tx, answers, at_most, meanwhile=lambda: None):
        """accepted, then `meanwhile`. The wallet's waits pass at once, each noted: (seconds, the questions asked before it,
        the invoice's status). Until the mark ends, or for `at_most` waits"""
        waits = []

        async def sleep(seconds):
            waits.append((seconds, len(self.net.asked), self.w.get_invoice_status(inv)))
            if len(waits) >= at_most:
                await asyncio.Event().wait()
        self.net = self.w.network = Answers(tx.txid(), answers)
        self.w.taskgroup = OldTaskGroup()
        with mock.patch('electrum.wallet.asyncio', mock.Mock(wraps=asyncio, sleep=sleep)):
            self.accepted(tx)
            meanwhile()
            await self.until(lambda: not self.w._txs_accepted or len(waits) >= at_most, 'the end')
        self.assertTrue(await self.end_group(self.w.taskgroup))
        return waits

    async def test_two_minutes_before_every_question(self):
        _a, inv, tx = await self.one()
        waits = await self.waits(inv, tx, [False, True, False, False], at_most=6)
        self.assertEqual([(120, asked, PR_BROADCAST) for asked in (0, 1, 2, 3)], waits)
        self.assertEqual((4, PR_UNPAID), (len(self.net.asked), await self.status(inv)))

    async def test_no_address_of_ours_is_left_to_ask_about(self):
        # imported keys: the address the coin was on is deleted during the silence, and there was no change
        self.w = restore_wallet_from_text__for_unittest(TWO_KEYS, path=None, config=self.config)['wallet']
        coin = self.w.get_receiving_addresses()[0]
        receive(self.w, 300_000, coin)
        a = self.place()
        inv = self.invoice((a, '!'))
        tx = self.pay((a, '!'))
        self.assertEqual([a], [o.address for o in tx.outputs()])
        waits = await self.waits(inv, tx, [], at_most=6, meanwhile=lambda: self.w.delete_address(coin))
        self.assertEqual([(120, 0, PR_BROADCAST), (120, 0, PR_BROADCAST)], waits)
        self.assertEqual((0, PR_UNPAID), (len(self.net.asked), await self.status(inv)))

    async def test_accepted_again_the_count_starts_again(self):
        _a, inv, tx = await self.one()
        old, new = Answers(tx.txid(), [False]), Answers(tx.txid(), [False])
        self.w.network = old
        self.w.taskgroup = OldTaskGroup()
        with mock.patch.object(Abstract_Wallet, 'ACCEPTED_TX_ASK_INTERVAL', 0.01):
            self.accepted(tx)
            await self.until(old.waits.is_set, 'the second question')
            self.w.network = new
            self.accepted(tx)
            old.let_go.set()   # the second denial of the first acceptance comes now
            await self.until(new.waits.is_set, 'the second question about the second acceptance')
            self.assertEqual((2, 2), (len(old.asked), len(new.asked)))
            self.assertEqual(PR_BROADCAST, await self.status(inv))
        self.assertTrue(await self.end_group(self.w.taskgroup))

    async def test_the_wallet_is_stopped(self):
        """while it waits, and while it asks: the task goes with the wallet's group, and so does its cancellation"""
        for answers in ([], None):
            with self.subTest(asking=answers is not None):
                self.w = self.wallet()
                _a, _inv, tx = await self.one()
                self.w.network = Answers(tx.txid(), [])
                group = self.w.taskgroup = OldTaskGroup()
                with mock.patch.object(Abstract_Wallet, 'ACCEPTED_TX_ASK_INTERVAL', 0.01 if answers is not None else 1000):
                    self.accepted(tx)
                    if answers is not None:
                        await self.until(self.w.network.waits.is_set, 'the question')
                    else:
                        await self.until(lambda: [t for t in asyncio.all_tasks() if '_follow_accepted_tx' in repr(t)], 'the task')
                    following = [t for t in asyncio.all_tasks() if '_follow_accepted_tx' in repr(t)]
                    self.assertEqual(1, len(following))
                    ended = await self.end_group(group)
                self.assertEqual((True, [True]), (ended, [t.cancelled() for t in following]))

    # --- a restart ---
    async def test_nothing_of_it_is_in_the_file(self):
        _a, inv, tx = await self.one()
        self.accepted(tx)
        self.assertEqual(PR_BROADCAST, await self.status(inv))
        text = self.w.db.dump()
        self.assertNotIn(tx.txid(), text)
        self.w = Wallet(WalletDB(text, storage=None, upgrade=True), config=self.config)
        inv = self.w.get_invoice(inv.get_id())
        self.assertEqual(PR_UNPAID, await self.status(inv))
        self.hear(tx)   # the first synchronization
        self.assertEqual(PR_UNCONFIRMED, await self.status(inv))


class TestLightningInvoicePaidOnChain(_Case):
    """BR-832: through the fallback address of the invoice"""

    def lightning(self, address, amount_sat=50_000):
        """the stored invoice, and the same one read again (a second page)"""
        text = bolt11(amount_msat=amount_sat and amount_sat * 1000, fallback=address)
        first, second = Invoice.from_bech32(text), Invoice.from_bech32(text)
        return first, second

    async def both(self, first, second):
        return [await self.status(first), await self.status(second)]

    async def test_the_second_page_and_the_description(self):
        a = self.place()
        first, second = self.lightning(a)
        self.w.save_invoice(first)
        tx = self.pay((a, 50_000))
        self.sending(tx)
        self.assertEqual([PR_BROADCASTING] * 2, await self.both(first, second))
        self.accepted(tx)
        self.assertEqual([PR_BROADCAST] * 2, await self.both(first, second))
        self.hear(tx)
        self.assertEqual([PR_UNCONFIRMED] * 2, await self.both(first, second))
        self.assertEqual([(first.rhash, s) for s in (PR_BROADCASTING, PR_BROADCAST, PR_UNCONFIRMED)], self.told)
        self.assertEqual('explain-next', self.w.get_label_for_txid(tx.txid()))
        # and after a restart
        w = Wallet(WalletDB(self.w.db.dump(), storage=None, upgrade=True), config=self.config)
        self.assertEqual(('explain-next', PR_UNCONFIRMED),
                         (w.get_label_for_txid(tx.txid()), w.get_invoice_status(w.get_invoice(first.rhash))))

    async def test_the_fee_of_the_payment_can_be_bumped(self):
        """what «Bump fee» offers, and the index of what it recommends: to keep the payment, unless «Max» was paid"""
        def strategies(w):
            try:
                found, recommended = w.get_bumpfee_strategies_for_tx(tx=tx)
            except Exception as e:
                return repr(e)
            return [s.name for s in found], recommended
        for name, amount, recommended in (('lightning', 50_000, 0), ('on-chain', 50_000, 0), ('on-chain, Max', '!', 1)):
            self.w = self.wallet()
            a = self.place()
            inv = self.lightning(a)[0] if name == 'lightning' else self.invoice((a, amount))
            self.w.save_invoice(inv)
            tx = self.pay((a, amount))
            self.accepted(tx)
            self.hear(tx)
            self.assertEqual(PR_UNCONFIRMED, await self.status(inv))
            restarted = Wallet(WalletDB(self.w.db.dump(), storage=None, upgrade=True), config=self.config)
            for w in (self.w, restarted):
                with self.subTest(name, restarted=w is restarted):
                    self.assertEqual([inv.get_id()], [i.get_id() for i in w.get_relevant_invoices_for_tx(tx.txid())])
                    self.assertEqual((['PRESERVE_PAYMENT', 'DECREASE_PAYMENT'], recommended), strategies(w))

    async def test_a_lightning_attempt_had_failed(self):
        a = self.place()
        first, second = self.lightning(a)
        self.w.save_invoice(first)
        self.w.lnworker.logs[first.rhash] = []
        self.assertEqual([PR_FAILED] * 2, await self.both(first, second))
        tx = self.pay((a, 50_000))
        self.sending(tx)
        self.assertEqual([PR_BROADCASTING] * 2, await self.both(first, second))
        self.ended(tx)   # refused: failed as before
        self.assertEqual([PR_FAILED] * 2, await self.both(first, second))
        self.accepted(tx)
        self.assertEqual([PR_BROADCAST] * 2, await self.both(first, second))
        self.hear(tx)
        self.assertEqual([PR_UNCONFIRMED] * 2, await self.both(first, second))

    async def test_what_lightning_says_first(self):
        a = self.place()
        first, second = self.lightning(a)
        self.w.save_invoice(first)
        self.w.lnworker.inflight_payments.add(first.rhash)
        self.accepted(self.pay((a, 50_000)))
        self.assertEqual([PR_INFLIGHT] * 2, await self.both(first, second))
        self.w.lnworker.inflight_payments.discard(first.rhash)
        self.assertEqual([PR_BROADCAST] * 2, await self.both(first, second))
        with mock.patch.object(self.w.lnworker, 'get_payment_status', lambda payment_hash, *, direction: {
                Direction.SENT: PR_PAID, Direction.RECEIVED: PR_UNPAID}[direction]):
            self.assertEqual([PR_PAID] * 2, await self.both(first, second))

    async def test_an_invoice_without_an_amount(self):
        a = self.place()
        first, second = self.lightning(a, None)
        self.assertEqual((None, None), (first.get_amount_msat(), second.get_amount_msat()))
        first.set_amount_msat(700_000)   # typed on its page
        self.w.save_invoice(first)
        tx = self.pay((a, 700))
        self.sending(tx)
        self.assertEqual([PR_BROADCASTING] * 2, await self.both(first, second))
        self.accepted(tx)
        self.assertEqual([PR_BROADCAST] * 2, await self.both(first, second))
        self.hear(tx)
        self.assertEqual([PR_UNCONFIRMED] * 2, await self.both(first, second))
        self.assertEqual('explain-next', self.w.get_label_for_txid(tx.txid()))

    async def test_invoices_no_transaction_can_pay(self):
        a = self.place()
        without_address, _ = self.lightning(None)
        without_amount, _ = self.lightning(a, None)
        self.w.save_invoice(without_address)
        for do in (self.sending, self.accepted):
            do(self.pay((a, 50_000)))
            self.assertEqual([PR_UNPAID] * 2, await self.both(without_address, without_amount))

    async def test_two_invoices_of_one_address(self):
        """the wallet knows a payment by its address and amount only: the second invoice reads as paid too"""
        a = self.place()
        (first, _), (other, _) = self.lightning(a), self.lightning(a)
        self.w.save_invoice(first)
        self.w.save_invoice(other)
        self.w.lnworker.logs[other.rhash] = []
        self.hear(self.pay((a, 50_000)))
        self.assertEqual([PR_UNCONFIRMED] * 2, await self.both(first, other))


class TestWithAServer(_Case):
    TESTNET = False
    REGTEST = True

    async def asyncSetUp(self):
        await ElectrumTestCase.asyncSetUp(self)
        patcher = mock.patch.object(PaddedRSTransport, 'WAIT_FOR_BUFFER_GROWTH_SECONDS', 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.config.NETWORK_SKIPMERKLECHECK = True
        self.server = ToyServer()
        await self.server.start()
        self.net = ToyNetwork(config=self.config)
        for _ in range(10):
            await self.server.mine_block()
        await self.server.set_up_faucet(config=self.config)
        await self.net.connect(self.server, client_name='alice')
        self.w = restore_wallet_from_text__for_unittest('9dk', path=None, config=self.config)['wallet']
        self.w.start_network(self.net)
        for i in range(2):
            await self.server.ask_faucet([TxOutput.from_address_and_value(self.w.get_receiving_addresses()[i], COIN)])
        await self.until(lambda: len(self.w.db.list_transactions()) == 2 and self.w.is_up_to_date(), 'the coins')
        # the server can be silent (no notifications); its index can be behind its node (`stale`: answers to come from it)
        self.silent, self.stale, self.asked = False, 0, []
        notify, history = ToyServerSession.server_send_notifications, ToyServerSession._handle_scripthash_get_history

        async def server_send_notifications(session, **kwargs):
            if not self.silent:
                await notify(session, **kwargs)

        async def get_history(session, sh):
            found = await history(session, sh)
            if self.silent:
                if self.stale:
                    self.stale -= 1
                    found = [item for item in found if item['tx_hash'] != self.tx.txid()]
                self.asked.append(self.tx.txid() in [item['tx_hash'] for item in found])
            return found
        for name, func in (('server_send_notifications', server_send_notifications),
                           ('_handle_scripthash_get_history', get_history)):
            patcher = mock.patch.object(ToyServerSession, name, func)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def asyncTearDown(self):
        await asyncio.wait_for(self.w.stop(), 20)
        await self.net.stop()
        await self.server.stop()
        await super().asyncTearDown()

    async def paid_and_silent(self):
        a = self.place()
        inv = self.invoice((a, 50_000))
        self.tx = self.pay((a, 50_000))
        self.silent = True
        self.sending(self.tx)
        await self.net.broadcast_transaction(self.tx)
        self.accepted(self.tx)
        self.assertEqual(PR_BROADCAST, await self.status(inv))
        return inv

    def knows(self, tx):
        return self.w.db.get_transaction(tx.txid()) is not None

    async def test_dropped(self):
        with mock.patch.object(Abstract_Wallet, 'ACCEPTED_TX_ASK_INTERVAL', 0.05):
            inv = await self.paid_and_silent()
            await self.until(lambda: len(self.asked) >= 2, 'questions')
            self.assertEqual({True}, set(self.asked))
            self.assertEqual(PR_BROADCAST, await self.status(inv))   # the wallet says it is up to date, and does not know it
            self.assertEqual((True, False), (self.w.is_up_to_date(), self.knows(self.tx)))
            await self.server.mempool_rm_tx(self.tx)
            await self.until(lambda: not self.w._txs_accepted, 'the end')
        self.assertEqual(PR_UNPAID, await self.status(inv))
        self.assertEqual([False, False], self.asked[self.asked.index(False):])
        # paid again; and the wallet still synchronizes
        self.silent = False
        await self.net.broadcast_transaction(self.tx)
        await self.until(lambda: self.knows(self.tx), 'the payment heard')
        self.assertEqual(PR_UNCONFIRMED, await self.status(inv))

    async def test_a_listener_that_raises(self):
        """told of the end, a listener raises: the wallet goes on synchronizing"""
        told = []

        def listener(_wallet, _key, status):
            if status == PR_UNPAID:
                told.append(status)
                raise RuntimeError('a listener')
        with mock.patch.object(Abstract_Wallet, 'ACCEPTED_TX_ASK_INTERVAL', 0.05):
            inv = await self.paid_and_silent()
            util.register_callback(listener, ['invoice_status'])
            self.addCleanup(util.unregister_callback, listener)
            await self.server.mempool_rm_tx(self.tx)
            await self.until(lambda: told, 'the end')
        self.assertEqual(PR_UNPAID, await self.status(inv))
        self.silent = False
        await self.net.broadcast_transaction(self.tx)
        await self.until(lambda: self.knows(self.tx), 'the payment heard')
        self.assertEqual(([PR_UNPAID], False), (told, self.w.taskgroup.joined))
        await self.until(self.w.is_up_to_date, 'up to date again')

    async def test_an_index_behind_its_node(self):
        self.stale = 1
        with mock.patch.object(Abstract_Wallet, 'ACCEPTED_TX_ASK_INTERVAL', 0.05):
            inv = await self.paid_and_silent()
            await self.until(lambda: len(self.asked) >= 3, 'questions')
            self.assertEqual([False, True, True], self.asked[:3])
            self.assertEqual(PR_BROADCAST, await self.status(inv))

    async def test_no_connection_then_a_new_one(self):
        with mock.patch.object(Abstract_Wallet, 'ACCEPTED_TX_ASK_INTERVAL', 0.05):
            inv = await self.paid_and_silent()
            await self.net.interface.close()
            questions = []
            real = self.net.get_history_for_scripthash

            async def get_history(sh):
                questions.append(sh)
                return await asyncio.wait_for(real(sh), 0.3)
            self.net.get_history_for_scripthash = get_history
            await self.until(lambda: len(questions) >= 3, 'questions without an answer')
            self.assertEqual(PR_BROADCAST, await self.status(inv))
        self.net.interface = Interface(network=self.net, server=ServerAddr(host='127.0.0.1', port=self.server.server_port,
                                                                           protocol='t'))
        await asyncio.wait_for(asyncio.shield(self.net.interface.ready), 5)
        util.trigger_callback('default_server_changed')
        await self.until(lambda: self.knows(self.tx), 'the transaction told by the new connection')
        self.assertEqual(PR_UNCONFIRMED, await self.status(inv))
        self.assertEqual({}, self.w._txs_accepted)


class TestThreads(_Case):

    async def test_the_answer_the_arrival_and_a_reader(self):
        """the two orders of «accepted» and «heard» in turn, and whatever the threads make of them"""
        a = self.place()
        inv = self.invoice((a, 50_000))
        tx = self.pay((a, 50_000))
        seen, errors = set(), []

        def run(*jobs):
            try:
                for job in jobs:
                    job()
            except Exception as e:
                errors.append(repr(e))
        for i in range(200):
            self.sending(tx)
            start, stop = threading.Barrier(3), threading.Event()

            def read():
                start.wait(10)
                while not stop.is_set():
                    seen.add(self.w.get_invoice_status(inv))
            threads = [threading.Thread(target=run, args=(lambda: start.wait(10), lambda: self.accepted(tx)), daemon=True),
                       threading.Thread(target=run, args=(lambda: start.wait(10), lambda: self.hear(tx)), daemon=True)]
            reader = threading.Thread(target=run, args=(read,), daemon=True)
            for thread in (threads if i % 2 else threads[::-1]) + [reader]:
                thread.start()
            deadline = time.monotonic() + 20
            while any(thread.is_alive() for thread in threads):
                if time.monotonic() > deadline:
                    stop.set()
                    self.fail('a thread does not end')
                await asyncio.sleep(0)   # (the events of both run on this loop)
            await self.turns()
            stop.set()
            reader.join(10)
            self.assertEqual(({}, {}), (self.w._txs_accepted, self.w._txs_being_sent))
            self.assertEqual(PR_UNCONFIRMED, self.w.get_invoice_status(inv))
            self.w.adb.remove_transaction(tx.txid())
            self.assertEqual(PR_UNPAID, await self.status(inv))
        self.assertEqual([], errors)
        self.assertIn(PR_UNCONFIRMED, seen)
        self.assertEqual(set(), seen - {PR_BROADCASTING, PR_BROADCAST, PR_UNCONFIRMED})

    async def test_the_transaction_arrives_inside_the_reading(self):
        """the moment the threads rarely meet, made by hand: between the two questions of get_invoice_status"""
        a = self.place()
        inv = self.invoice((a, 50_000))
        tx = self.pay((a, 50_000))
        self.accepted(tx)
        found = []
        real_paid, real_sent = self.w.is_onchain_invoice_paid, self.w._get_sent_status

        def arrives():
            if not found:
                found.append(1)
                self.hear(tx)
                self.w._end_sent_txs_on_added_tx(tx.txid(), tx)

        def paid(invoice):
            answer = real_paid(invoice)
            arrives()
            return answer

        def sent(invoice):
            answer = real_sent(invoice)
            arrives()
            return answer
        with mock.patch.object(self.w, 'is_onchain_invoice_paid', paid), mock.patch.object(self.w, '_get_sent_status', sent):
            status = self.w.get_invoice_status(inv)
        self.assertEqual([1], found)
        self.assertEqual(PR_UNCONFIRMED, status)
