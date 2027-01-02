"""Platurum, track one-coin (BR-882): «Cancel», «Bump fee» and CPFP of a payment take its own coins on purpose: nothing that holds
the coins of payments on their way stands in their way.

Behaviour: the harness of test_qml_send_outcome (a real wallet, its QEWallet, real signing, a stand-in network), the objects of the
transaction page and of its dialogs (QETxDetails, QETxCanceller, QETxRbfFeeBumper, QETxCpfpFeeBumper), put together as
TxDetailsPage.qml does it: the offer of the page, the dialog's object for the txid, its new transaction given to the page,
signAndBroadcast. What the server says afterwards is given by hand.
Expected values: literals: a coin of 1 000 000, 50 000 paid with a fee of 200 (below the 2 sat/vB of the setting).
"""
from electrum.gui.qml.qetxdetails import QETxDetails
from electrum.gui.qml.qetxfinalizer import QETxCanceller, QETxCpfpFeeBumper, QETxRbfFeeBumper
from electrum.transaction import tx_from_any

from .qt_util import delete_qobject, receive_incoming_tx
from .test_qml_one_coin import _Waiting, coins_of, place
from .test_qml_send_outcome import Refused

ACTIONS = {'Cancel': (QETxCanceller, 'canCancel'), 'Bump fee': (QETxRbfFeeBumper, 'canBump'),
           'CPFP': (QETxCpfpFeeBumper, 'canCpfp')}


class TestReplacingOnPurpose(_Waiting):

    async def payment(self):
        """a payment the wallet has heard of"""
        w, qw, net = await self.funded()
        tx = self.pay(w, place(0x42), 50_000, fee=200)
        self.hear(w, tx)
        w.network = net
        await self.settle()
        self.assertEqual(949_800, w.get_spendable_balance_sat())
        return w, qw, net, tx

    def page(self, qw, txid):
        details = QETxDetails()
        self.addCleanup(delete_qobject, details)
        self.addCleanup(details.unregister_callbacks)
        details.wallet = qw
        details.txid = txid
        return details

    def dialog(self, action, qw, txid):
        made = ACTIONS[action][0]()
        self.addCleanup(delete_qobject, made)
        self.addCleanup(made.unregister_callbacks)
        made.wallet = qw
        made.txid = txid
        return made

    async def press(self, action, qw, tx):
        """offered, the dialog opened and accepted, the question answered; what was made"""
        details = self.page(qw, tx.txid())
        self.assertTrue(getattr(details, ACTIONS[action][1]), f'{action} is offered')
        dialog = self.dialog(action, qw, tx.txid())
        self.assertEqual((True, ''), (dialog.valid, dialog.warning))
        details.rawtx = dialog.getNewTx()
        details.signAndBroadcast()
        qw.authProceed()
        made = tx_from_any(details._tx.serialize())
        self.assertTrue(made.is_complete())
        await self.settle()
        return made

    def to_others(self, w, tx):
        return [(o.address, o.value) for o in tx.outputs() if not w.is_mine(o.address)]

    async def test_cancel(self):
        w, qw, net, first = await self.payment()
        made = await self.press('Cancel', qw, first)
        self.assertEqual((coins_of(first), [], [made.txid()], []), (coins_of(made), self.to_others(w, made), net.calls, self.failed))
        self.hear(w, made)
        await self.settle()
        self.assertEqual((None, True), (w.db.get_transaction(first.txid()), w.db.get_transaction(made.txid()) is not None))
        fee = 1_000_000 - w.get_spendable_balance_sat()   # all of it is ours again, but the fee
        self.assertEqual((fee, {}, {}), (1_000_000 - made.output_value(), w._txs_being_sent, w._txs_accepted))
        self.assertTrue(200 < fee < 1000, fee)

    async def test_bump_fee(self):
        w, qw, net, first = await self.payment()
        made = await self.press('Bump fee', qw, first)
        self.assertEqual((coins_of(first), [(place(0x42), 50_000)], [made.txid()], []),
                         (coins_of(made), self.to_others(w, made), net.calls, self.failed))
        self.hear(w, made)
        await self.settle()
        self.assertEqual((None, True), (w.db.get_transaction(first.txid()), w.db.get_transaction(made.txid()) is not None))
        fee = 950_000 - w.get_spendable_balance_sat()
        self.assertEqual((fee, {}, {}), (1_000_000 - made.output_value(), w._txs_being_sent, w._txs_accepted))
        self.assertTrue(200 < fee < 1000, fee)

    async def test_cpfp(self):
        w, qw, net, first = await self.payment()
        made = await self.press('CPFP', qw, first)
        self.assertEqual(([first.txid()], [], [made.txid()], []),
                         ([p.txid.hex() for p in coins_of(made)], self.to_others(w, made), net.calls, self.failed))
        self.hear(w, made)
        await self.settle()
        self.assertEqual((True, True), tuple(w.db.get_transaction(t.txid()) is not None for t in (first, made)))

    async def test_while_another_payment_is_on_its_way(self):
        """from a coin of its own; being sent, and accepted"""
        for action in ACTIONS:
            for accepted in (False, True):
                with self.subTest(action, accepted=accepted):
                    w, qw, net, first = await self.payment()
                    receive_incoming_tx(w, '62', [(w.get_receiving_addresses()[1], 400_000)])
                    w.network = None
                    other = self.pay(w, place(0x43), 10_000, coins=[c for c in w.get_utxos() if c.value_sats() == 400_000])
                    w.network = net
                    self.assertTrue(w.start_broadcasting(other))
                    if accepted:
                        self.accepted(w, other)
                    made = await self.press(action, qw, first)
                    self.assertEqual(([made.txid()], [], set()), (net.calls, self.failed, coins_of(made) & coins_of(other)))
                    self.hear(w, made)
                    self.hear(w, other)
                    await self.settle()
                    self.assertEqual((True, True, action == 'CPFP'),
                                     tuple(w.db.get_transaction(t.txid()) is not None for t in (made, other, first)))

    async def test_everything_sent_cancelled_and_at_once_the_right_payment(self):
        """everything went to a wrong place: «Cancel», and the right payment while the cancellation is not heard of. The
        history has the coins as spent by the first payment: there is no figure of what is held, and «0 sat» is not said"""
        w, qw, net = await self.funded()
        first = self.pay(w, place(0x42), '!', fee=200)
        self.hear(w, first)
        w.network = net
        await self.settle()
        made = await self.press('Cancel', qw, first)
        self.assertEqual(([made.txid()], [made.txid()]), (net.calls, list(w._txs_accepted)))
        waiting = {}
        for sat in (100_000, '!'):
            page = super().page(qw, self.on_chain(place(0x45), sat))
            if sat == '!':
                page.amountOverride.isMax = True
                page.updateMaxAmount()
                await self.until(lambda: not page._updating_max, 'the estimate of Max')
            waiting[sat] = page, self.window(qw, sat=sat)
        says = 'Held for a pending transaction'
        self.assertEqual({sat: (False, says, False, says) for sat in waiting},
                         {sat: (p.canPay, p.userinfo, f.valid, f.warning) for sat, (p, f) in waiting.items()})
        self.hear(w, made)
        await self.settle(20)
        self.assertEqual({sat: (True, '', True, '') for sat in waiting},
                         {sat: (p.canPay, p.userinfo, f.valid, f.warning) for sat, (p, f) in waiting.items()})

    async def test_refused_and_pressed_again(self):
        for action in ('Cancel', 'Bump fee'):
            with self.subTest(action):
                w, qw, net, first = await self.payment()
                net.answers = [Refused('no')]
                made = await self.press(action, qw, first)
                self.assertEqual(([made.txid()], [(made.txid(), 'refused by the server')]), (net.calls, self.failed))
                # the first payment stands as before, its change is offered
                self.assertEqual((True, None, 949_800, {}),
                                 (w.db.get_transaction(first.txid()) is not None, w.db.get_transaction(made.txid()),
                                  w.get_spendable_balance_sat(), w._txs_being_sent))
                again = await self.press(action, qw, first)
                self.assertEqual((2, 1), (len(net.calls), len(self.failed)))
                self.hear(w, again)
                await self.settle()
                self.assertIsNone(w.db.get_transaction(first.txid()))
