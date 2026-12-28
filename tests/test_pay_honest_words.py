"""BR-734, BR-786: the words a failed Lightning payment is told in. The connection to our partner was down for the time of the
search: that is the reason, not «nodes on the way». The recipient does not take the payment: a sentence, not the name of a code.
A part that brought the preimage: the invoice will be paid, so the page does not say that the payment failed.

The real pay loop with the harness of test_pay_persist.py: dave holds what he gets, the connection between alice and bob is
really replaced, the age of the payment is set by moving its start (`_age`), which adds to the wait that is going on. The
sentences are typed here as the coordinator approved them; the others as the catalogue has them."""
import asyncio
from types import SimpleNamespace

from electrum.gui.qml.qeinvoice import QEInvoice
from electrum.invoices import PR_INFLIGHT, PR_PAID
from electrum.lnonion import OnionFailureCode, OnionRoutingFailure
from electrum.lnutil import FeeBudgetExceeded, HtlcLog, NoPathFound, PaymentFailure

from . import test_lnpeer, test_pay_persist
from .test_pay_own_refusal import Done
from .test_pay_persist import A, B

WEAK = 'The connection was weak, so the payment did not go through in time. Try again when the connection is better.'
REFUSED = ('The recipient did not accept the payment: this invoice may already be paid, cancelled or expired. The money returns '
           'to your wallet.')
ON_THE_WAY = 'Nodes on the way could not pass the payment on (a temporary failure). Try again later.'
NO_ROUTE_PART = 'No route was found for part of the amount.'

# the harness without its cells
_Harness = type('_Harness', (test_lnpeer.TestPeer,), {
    k: v for k, v in vars(test_pay_persist.TestPayPersist).items() if k.startswith('_') and not k.startswith('__')})


class TestTheConnection(_Harness):

    async def _told(self, *answers, then=None, partner_away=False):
        """alice pays B, all of it through bob, who answers each part with a temporary failure. answers: for each part, (is the
        connection replaced while alice waits, the payment's age when the answer comes). then: what the search after the last
        answer raises; partner_away: bob is not connected then. Returns the reasons told"""
        self._setup()
        self.first_split = [(self.chan_ab, [B])]
        self.chan_ac.set_frozen_for_sending(True)
        got, go = [], [asyncio.Event() for _ in answers]

        async def fwd(*, incoming_chan, htlc, processed_onion):
            got.append(htlc)
            await go[len(got) - 1].wait()
            raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=bytes(2))
        self.graph.workers['bob']._maybe_forward_htlc = fwd
        orig_routes, bob_id = self.alice.create_routes_for_payment, self.graph.workers['bob'].node_keypair.pubkey

        async def no_routes():
            raise then
            yield

        def routes(**kwargs):
            if then is None or len(self.rounds) < len(answers):
                return orig_routes(**kwargs)
            if partner_away:
                self.alice.lnpeermgr._peers.pop(bob_id)
            return no_routes()
        self.alice.create_routes_for_payment = routes

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=B, include_routing_hints=True)
            pay = asyncio.ensure_future(self._pay(invoice))
            for i, (breaks, age) in enumerate(answers):
                self.assertTrue(await self._until(lambda: len(got) == i + 1, f'part {i} at bob'))
                if breaks:
                    await self._reconnect_alice_and_bob()
                self._age(age)
                go[i].set()
            self.assertIs(False, (await pay)[0])
            self.assertTrue(await self._until(lambda: self.reasons, 'a reason told'))
            self.assertEqual(len(answers), len(got))
            raise Done()
        await self._run(scenario)
        return self.reasons

    async def test_down_until_the_last_bound(self):
        self.assertEqual([WEAK], await self._told((True, 301)))

    async def test_some_search_then_down_until_the_last_bound(self):
        """100 s over a live connection, 201 s over a broken one: less than the 120 s of a search were left"""
        self.assertEqual([WEAK], await self._told((False, 100), (True, 301)))

    async def test_down_and_then_a_whole_search(self):
        """100 s of the 221 were a break, the other 121 s were a search: it had its time"""
        self.assertEqual([ON_THE_WAY], await self._told((True, 100), (False, 221)))

    async def test_a_live_connection(self):
        self.assertEqual([ON_THE_WAY], await self._told((False, 125)))

    async def test_no_way_for_the_rest_as_the_partner_is_away(self):
        self.assertEqual([WEAK], await self._told((True, 60), then=NoPathFound(), partner_away=True))

    async def test_no_way_for_the_rest_with_the_partner_back(self):
        self.assertEqual([str(NoPathFound())], await self._told((True, 60), then=NoPathFound()))

    async def test_no_way_for_the_rest_after_a_short_break(self):
        """60 s of search, 30 s of a break"""
        self.assertEqual([str(NoPathFound())],
                         await self._told((False, 60), (True, 90), then=NoPathFound(), partner_away=True))

    async def test_the_fee_budget_stays_the_reason(self):
        self.assertEqual([str(FeeBudgetExceeded())],
                         await self._told((True, 60), then=FeeBudgetExceeded(), partner_away=True))


class TestTheRecipient(_Harness):

    async def _answers(self, code):
        self._setup()
        self.first_split = [(self.chan_ab, [B])]
        self.chan_ac.set_frozen_for_sending(True)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=B, include_routing_hints=True)
            pay = asyncio.ensure_future(self._pay(invoice))
            self.assertTrue(await self._until(lambda: self.at_dave, 'the part at dave'))
            with self.assertLogs('electrum', 'INFO') as logs:
                self._give_back(self.at_dave[0], code=code)
                self.assertIs(False, (await pay)[0])
                self.assertTrue(await self._until(lambda: self.reasons, 'a reason told'))
            self.logged = [r.getMessage() for r in logs.records]
            raise Done()
        await self._run(scenario)
        return self.reasons

    async def _does_not_take(self, code: int, name: str):
        self.assertEqual([REFUSED], await self._answers(OnionFailureCode(code)))
        self.assertEqual(1, sum('payment failure: ' in line and name in line for line in self.logged), self.logged)

    async def test_it_does_not_take_the_payment(self):
        await self._does_not_take(0x4000 | 15, 'INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS')

    async def test_an_older_node_names_the_amount(self):
        await self._does_not_take(0x4000 | 16, '_LEGACY_INCORRECT_PAYMENT_AMOUNT')

    async def test_an_older_node_names_the_expiry(self):
        await self._does_not_take(17, 'FINAL_EXPIRY_TOO_SOON')

    async def test_another_answer_keeps_its_name(self):
        self.assertEqual(['payment destination reported error: FINAL_INCORRECT_HTLC_AMOUNT'],
                         await self._answers(OnionFailureCode.FINAL_INCORRECT_HTLC_AMOUNT))

    async def test_its_answer_comes_before_our_connection(self):
        """both at once need one partner back and away again and an answer over another; so the choice alone is asked here"""
        self._setup()

        def told(sender_idx):
            log = HtlcLog(
                success=False, route=[None, None], amount_msat=B, sender_idx=sender_idx,
                failure_msg=OnionRoutingFailure(code=OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS, data=b''))
            return self.alice._payment_end_reason(
                SimpleNamespace(unsent_cause=None), PaymentFailure('x'), ending_htlc=log, gave_up=False, weak_connection=True)
        self.assertEqual(REFUSED, told(1))   # the last node of the route
        self.assertEqual(WEAK, told(0))


class TestThePage(_Harness):

    async def test_a_part_brought_the_preimage(self):
        """A over carol came back and has no other way: the session ended while dave holds B. He takes B; bob passes the preimage
        on and does not sign yet"""
        self._setup()
        self.first_split = [(self.chan_ac, [A]), (self.chan_ab, [B])]
        self._nobody_passes_on(A, asyncio.Event())
        orig_routes = self.alice.create_routes_for_payment

        async def no_routes():
            raise NoPathFound()
            yield
        self.alice.create_routes_for_payment = lambda **kwargs: no_routes() if self.rounds else orig_routes(**kwargs)

        def line(invoice):
            """what the invoice page adds to «Payment in progress...», None: nothing"""
            page = SimpleNamespace(
                invoiceType=QEInvoice.Type.LightningInvoice, _effectiveInvoice=invoice,
                _wallet=SimpleNamespace(wallet=SimpleNamespace(lnworker=self.alice, network=self.alice.network)))
            return self.alice.get_invoice_status(invoice), QEInvoice._inflight_note(page)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=A + B, include_routing_hints=True)
            self.assertIs(False, (await self._pay(invoice))[0])
            self.assertEqual([B], self._unresolved(lnaddr.paymenthash))
            held = line(invoice)
            bob = self.graph.peers[('bob', 'alice')]
            orig, bob.maybe_send_commitment = bob.maybe_send_commitment, lambda chan: False
            self._claim(self._of(B))
            self.assertTrue(await self._until(
                lambda: self.alice.get_preimage(lnaddr.paymenthash) is not None, 'the preimage at alice'))
            taken = line(invoice)
            bob.maybe_send_commitment = orig
            bob.maybe_send_commitment(self.graph.channels[('bob', 'alice')][0])
            self.assertTrue(await self._until(lambda: self.alice.get_invoice_status(invoice) == PR_PAID, 'paid'))
            self.assertEqual((PR_INFLIGHT, f'Payment failed: {NO_ROUTE_PART}\nPart of the amount is still on the way; this '
                                           f'invoice can be paid again once it is released.'), held)
            self.assertEqual((PR_INFLIGHT, None), taken)
            self.assertEqual([], self.reasons)   # nothing was ever told as failed
            raise Done()
        await self._run(scenario)
