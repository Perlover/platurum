"""Platurum, track one-coin (BR-882): the funding of a swap and a payment never fight for a coin.

Behaviour: the scene of test_swap_refused (a real wallet with one coin of 100 000 000 sat, the toy chain server, an honest
stand-in swap server, the window's real QESwapHelper); the payment is made by hand and claimed as QEWallet.broadcast does.
Expected values: literals; «Success!» and the states are those of test_swap_refused; the heights are blocks before the locktime.
"""

from PyQt6 import sip

from electrum.fee_policy import FixedFeePolicy
from electrum.invoices import PR_BROADCAST
from electrum.transaction import PartialTxOutput, Transaction

from ..hard_timeout import HardTimeout
from ..test_submarine_swaps import random_address
from .test_swap_refused import RefusedFundingCase, STARTED, SUCCESS, T

WHOLE = 100_000_000


class TestASwapAndAPayment(HardTimeout, RefusedFundingCase):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.assertEqual(WHOLE, self.coins)
        self.payment_tx = self.payment_of(self.wallet.get_spendable_coins())
        self.answer = self.accept

    def payment_of(self, coins):
        tx = self.wallet.make_unsigned_transaction(
            coins=coins, outputs=[PartialTxOutput.from_address_and_value(random_address(), 50_000)], fee_policy=FixedFeePolicy(5000))
        self.wallet.sign_transaction(tx, None)
        return Transaction(tx.serialize())

    def marks(self):
        return len(self.wallet._txs_being_sent), len(self.wallet._txs_accepted)

    async def a_payment_while_the_htlcs_are_awaited(self):
        async def claim():
            self.claimed = self.wallet.start_broadcasting(self.payment_tx)
        self.before_the_payment = claim
        self.start()
        await self.until(lambda: self.helper.userinfo == T)
        self.assertEqual((True, [], [STARTED], T), (self.claimed, self.sent, self.states, self.helper.userinfo))
        await self.looked()
        self.assertEqual([], self.sent)

    async def test_the_payment_is_refused_the_funding_goes(self):
        await self.a_payment_while_the_htlcs_are_awaited()
        self.wallet.set_broadcasting(self.payment_tx, broadcasting_status=None)
        await self.assert_success()
        self.assertEqual([70], self.heights())   # at the same height

    async def test_the_payment_is_heard_the_funding_does_not_go(self):
        await self.a_payment_while_the_htlcs_are_awaited()
        self.wallet.set_broadcasting(self.payment_tx, broadcasting_status=PR_BROADCAST)
        await self.looked()
        self.assertEqual(([], [STARTED]), (self.sent, self.states))   # it may still be dropped
        self.assertTrue(self.wallet.adb.add_transaction(self.payment_tx))
        await self.assert_unknown()
        self.assertEqual([], self.sent)

    # --- nothing tells what becomes of the payment: the swap that waits for it still ends, as any other ---

    async def nothing_goes_any_more(self):
        """the payment is refused after all, and a block comes"""
        self.wallet.set_broadcasting(self.payment_tx, broadcasting_status=None)
        await self.mine_blocks(1)
        self.assertEqual([], self.sent)

    async def test_a_waiting_swap_ends_before_its_locktime(self):
        await self.a_payment_while_the_htlcs_are_awaited()
        await self.mine_blocks(29)   # 41 are left
        await self.looked()
        self.assertEqual(([STARTED], T), (self.states, self.helper.userinfo))
        await self.mine_blocks(1)
        await self.assert_unknown()
        await self.nothing_goes_any_more()

    async def test_a_waiting_swap_ends_with_its_window(self):
        await self.a_payment_while_the_htlcs_are_awaited()
        task = self.helper._fut_htlc_wait
        sip.delete(self.helper)
        await self.until(task.done)
        self.assertTrue(task.done() and not task.result())
        await self.nothing_goes_any_more()

    async def test_a_waiting_swap_ends_with_its_wallet(self):
        await self.a_payment_while_the_htlcs_are_awaited()
        await self.sm.stop()
        await self.assert_unknown()
        await self.nothing_goes_any_more()

    async def test_the_funding_is_first(self):
        gate = self.held(self.accept)
        self.start()
        await self.until(lambda: len(self.sent) == 1)
        self.assertEqual((0, (1, 0), False), (self.spendable(), self.marks(), self.wallet.start_broadcasting(self.payment_tx)))
        gate.set()
        await self.until(lambda: self.states == [STARTED, SUCCESS])
        self.assertEqual([STARTED, SUCCESS], self.states)
        await self.until(lambda: self.marks() == (0, 0))   # heard: the change is offered
        self.assertEqual(((0, 0), False), (self.marks(), self.wallet.start_broadcasting(self.payment_tx)))
        self.assertEqual(WHOLE - 100_000 - self.fee_of_the_funding(), self.spendable())

    def fee_of_the_funding(self):
        """from the raw transaction the chain server got"""
        return WHOLE - sum(o.value for o in Transaction(self.sent[0][2]).outputs())

    async def test_refused_the_coin_is_back_and_the_resend_claims_it_again(self):
        self.answer = self.refuse
        await self.start_and_be_refused()
        self.assertEqual(((0, 0), WHOLE), (self.marks(), self.spendable()))
        gate = self.held(self.accept)
        await self.mine_blocks(1)
        await self.until(lambda: len(self.sent) == 2)
        self.assertEqual(((1, 0), 0, False), (self.marks(), self.spendable(), self.wallet.start_broadcasting(self.payment_tx)))
        gate.set()
        await self.assert_success()
        self.assertEqual([70, 69], self.heights())

    async def test_a_payment_between_two_sends(self):
        """the funding was refused, a payment takes its coin and is refused too: the funding goes at the next block"""
        self.answer = self.refuse
        await self.start_and_be_refused()
        self.assertTrue(self.wallet.start_broadcasting(self.payment_tx))
        self.answer = self.accept
        await self.mine_blocks(1)
        await self.looked()
        self.assertEqual(([70], [STARTED], T), (self.heights(), self.states, self.helper.userinfo))
        self.wallet.set_broadcasting(self.payment_tx, broadcasting_status=None)
        await self.assert_success()
        self.assertEqual([70, 69], self.heights())
