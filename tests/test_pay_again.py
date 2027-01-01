"""Platurum, track pay-again-2 (BR-884, BR-889): a Lightning invoice paid on-chain is not offered for payment again, whatever
amount and address the wallet had stored for it.

Behaviour, without a GUI (the pages: tests/qml/test_qml_pay_again.py; the moment of the write:
tests/qml/test_qml_pay_again_signed.py): a real testnet wallet, real BOLT-11 invoices; what a server says is given by hand
(the harness of test_paid_once). `linked`: the invoice as a `bitcoin:` link gives it: the address of the link and the link's
amount, 0 when it has none.
- TestWhatIsAsked: what the invoice asks on-chain, which payments count, and their neighbours that do not.
- TestWhatIsKept: wallet.keep_what_is_paid: what it writes, when it writes nothing, every copy afterwards.
- TestBolt12: the same rules on an invoice of an offer (the vector of test_storage_upgrade_75).
- TestFilesOf1416: stored invoices exactly as 1.4.16 wrote them, the payment made by it; and what 1.4.16 would be given back.
- TestTheFeeIsBumped: the payment replaced: the description and the status.
Expected values: literals, from the brief of the track and its plan.
"""
import json

from electrum.fee_policy import FixedFeePolicy
from electrum.invoices import (Invoice, PR_UNPAID, PR_EXPIRED, PR_INFLIGHT, PR_FAILED, PR_UNCONFIRMED, PR_BROADCASTING,
                               PR_BROADCAST)
from electrum.transaction import PartialTxOutput, Transaction
from electrum.wallet import BumpFeeStrategy, Wallet
from electrum.wallet_db import WalletDB

from .explain_next_helpers import bolt11
from .test_paid_once import _Case
from .test_storage_upgrade_75 import LNI


class _Invoices(_Case):

    def linked(self, text, address=None, link_sat=0):
        inv = Invoice.from_bech32(text)
        if address:
            inv.outputs = [PartialTxOutput.from_address_and_value(address, link_sat)]
        return inv

    def asks(self, inv):
        return [(o.address, o.value) for o in inv.get_outputs()]

    def stored(self, key, wallet=None):
        """what the wallet has stored: the amount (msat), the address and its amount"""
        inv = (wallet or self.w).get_invoice(key)
        return inv.amount_msat, [(o.address, o.value) for o in inv.outputs or []]

    def restarted(self):
        return Wallet(WalletDB(self.w.db.dump(), storage=None, upgrade=True), config=self.config)

    async def through(self, inv, tx):
        """the status while `tx` is being sent, in the silence of the server, once heard, after a restart"""
        seen = []
        self.sending(tx)
        seen.append(await self.status(inv))
        self.accepted(tx)
        seen.append(await self.status(inv))
        self.hear(tx)
        seen.append(await self.status(inv))
        w = self.restarted()
        return seen + [w.get_invoice_status(w.get_invoice(inv.rhash))]


PAID = [PR_BROADCASTING, PR_BROADCAST, PR_UNCONFIRMED, PR_UNCONFIRMED]
NOT_PAID = [PR_UNPAID] * 4


class TestWhatIsAsked(_Invoices):

    # the invoice (msat), the amount of the link (None: no link, the address is in the invoice) -> asked, the least that counts
    ROWS = ((50_000_000, 0, 50_000, 50_000),
            (50_000_500, 0, 50_001, 50_000),
            (50_000_001, 0, 50_001, 50_000),
            (50_000_500, 50_001, 50_001, 50_000),
            (50_000_500, 50_000, 50_001, 50_000),
            (50_000_000, 50_001, 50_001, 50_000),
            (50_000_000, 49_999, 50_000, 50_000),
            (50_000_000, None, 50_000, 50_000),
            (50_000_500, None, 50_001, 50_000),
            (500, 0, 1, 1))

    def row(self, msat, link_sat):
        a = self.place()
        if link_sat is None:
            return a, self.linked(bolt11(amount_msat=msat, fallback=a))
        return a, self.linked(bolt11(amount_msat=msat), a, link_sat)

    async def test_asked_and_paid(self):
        for msat, link_sat, asked, least in self.ROWS:
            for paid in sorted({asked, least}):
                with self.subTest(msat=msat, link=link_sat, paid=paid):
                    self.w = self.wallet()
                    a, inv = self.row(msat, link_sat)
                    self.assertEqual([(a, asked)], self.asks(inv))
                    self.w.save_invoice(inv)
                    self.assertEqual(PAID, await self.through(inv, self.pay((a, paid))))

    async def test_one_sat_less_or_another_address_does_not_pay(self):
        for msat, link_sat, _asked, least in self.ROWS[:-1]:
            with self.subTest(msat=msat, link=link_sat):
                self.w = self.wallet()
                a, inv = self.row(msat, link_sat)
                self.w.save_invoice(inv)
                self.assertEqual(NOT_PAID, await self.through(inv, self.pay((a, least - 1))))
                self.assertEqual(NOT_PAID, await self.through(inv, self.pay((self.place(), 50_000))))

    async def test_an_amount_typed_with_a_fraction(self):
        """an attempt over Lightning stored 700.5 sat for an invoice without an amount"""
        for linked in (True, False):
            with self.subTest(linked=linked):
                a = self.place()
                inv = self.linked(bolt11(amount_msat=None), a) if linked else self.linked(bolt11(amount_msat=None, fallback=a))
                inv.set_amount_msat(700_500)
                self.assertEqual([(a, 701)], self.asks(inv))

    async def test_invoices_that_ask_nothing_on_chain(self):
        a = self.place()
        self.assertEqual([], self.asks(self.linked(bolt11(amount_msat=50_000_000))))
        self.assertEqual([], self.asks(self.linked(bolt11(amount_msat=None, fallback=a))))

    async def test_an_on_chain_invoice_and_its_id_are_as_they_were(self):
        """(the id: computed outside, sha256d of «script, amount» and the time)"""
        inv = self.invoice(('tb1qyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zjuhu9x', 50_000))
        self.assertEqual([('0014' + '22' * 20, 50_000)], [(o.scriptpubkey.hex(), o.value) for o in inv.get_outputs()])
        self.assertEqual('54ad190ab5', inv.get_id())
        self.assertEqual(NOT_PAID[:3], (await self.through_onchain(inv, 49_999)))

    async def through_onchain(self, inv, paid):
        tx = self.pay((inv.get_address(), paid))
        seen = []
        for do in (self.sending, self.accepted, self.hear):
            do(tx)
            seen.append(await self.status(inv))
        return seen

    # --- a payment of somebody else's: another invoice of the same address ---
    async def test_another_sum_to_the_same_address(self):
        """40 000 by another invoice; the larger payment closes the smaller invoice once it is heard, as in 1.4.16"""
        for stored in (True, False):
            for other, statuses in ((40_000, NOT_PAID), (60_000, [PR_UNPAID, PR_UNPAID, PR_UNCONFIRMED, PR_UNCONFIRMED])):
                with self.subTest(stored=stored, other=other):
                    self.w = self.wallet()
                    a = self.place()
                    inv = self.linked(bolt11(amount_msat=50_000_000), a)
                    self.w.save_invoice(inv)
                    if stored:
                        self.invoice((a, other), message='tea')
                    self.assertEqual(statuses, await self.through(inv, self.pay((a, other))))

    async def test_no_amount_anywhere_and_not_stored(self):
        """the page of a link without any amount, its address paid before"""
        a = self.place()
        text = bolt11(amount_msat=None)
        self.hear(self.pay((a, 40_000)))
        self.assertEqual(PR_UNPAID, await self.status(self.linked(text, a)))
        # ... and 1.4.16's rule for a stored one: any payment to its address (it left such files after real payments)
        self.w.save_invoice(self.linked(text, a))
        self.assertEqual(PR_UNCONFIRMED, await self.status(self.linked(text, a)))


class TestWhatIsKept(_Invoices):

    def keep(self, inv, address, amount_sat):
        return self.w.keep_what_is_paid(inv.rhash, address=address, amount_sat=amount_sat)

    async def test_the_amount_and_the_address(self):
        """what was stored -> what is paid; every copy of the invoice gives one answer, the description comes along"""
        for name, own_msat, where, typed, paid, amount_msat in (
                ('empty, address in the invoice', None, 'invoice', None, 900, 900_000),
                ('empty, address in the link', None, 'link', None, 900, 900_000),
                ('700, paid 500', None, 'invoice', 700, 500, 500_000),
                ('700, paid 900', None, 'invoice', 700, 900, 900_000),
                ('900, paid 500, address in the link', None, 'link', 900, 500, 500_000),
                ('empty, no address', None, None, None, 900, 900_000),
                ('700, no address', None, None, 700, 900, 900_000),
                ('its own amount, no address', 50_000_000, None, None, 50_000, 50_000_000),
                ('its own amount with a fraction, no address', 50_000_500, None, None, 50_001, 50_000_500)):
            with self.subTest(name):
                self.w = self.wallet()
                a = self.place()
                text = bolt11(amount_msat=own_msat, fallback=a if where == 'invoice' else None)
                first = self.linked(text, a if where == 'link' else None)
                if typed:
                    first.set_amount_msat(typed * 1000)
                self.w.save_invoice(first)
                before = self.linked(text, a if where == 'link' else None)
                if typed:
                    before.set_amount_msat(typed * 1000)
                self.assertTrue(self.keep(first, a, paid))
                self.assertEqual((amount_msat, [(a, paid)]), self.stored(first.rhash))
                # the object a page may hold is not touched
                self.assertEqual(typed * 1000 if typed else own_msat, first.amount_msat)
                # the page opened before, the invoice alone, the link with the address
                copies = [before, self.linked(text), self.linked(text, a)]
                tx = self.pay((a, paid))
                for do, status in ((self.sending, PR_BROADCASTING), (self.accepted, PR_BROADCAST), (self.hear, PR_UNCONFIRMED)):
                    do(tx)
                    self.assertEqual([status] * 3, [await self.status(c) for c in copies])
                self.assertEqual('explain-next', self.w.get_label_for_txid(tx.txid()))
                w = self.restarted()
                self.assertEqual(((amount_msat, [(a, paid)]), [PR_UNCONFIRMED] * 3, 'explain-next'),
                                 (self.stored(first.rhash, w), [w.get_invoice_status(c) for c in copies],
                                  w.get_label_for_txid(tx.txid())))

    async def test_paid_to_the_address_of_another_link(self):
        """one invoice by two links with two addresses, the amount the same: stored with A, paid to B"""
        for own_msat, typed, sat in ((50_000_000, None, 50_000), (50_000_500, None, 50_001), (None, 900, 900)):
            with self.subTest(own_msat=own_msat):
                self.w = self.wallet()
                a, b = self.place(), self.place()
                text = bolt11(amount_msat=own_msat)
                first = self.linked(text, a)
                if typed:
                    first.set_amount_msat(typed * 1000)
                self.w.save_invoice(first)
                self.keep(first, b, sat)
                # the link with A, the link with B, the invoice alone
                copies = [self.linked(text, a), self.linked(text, b), self.linked(text)]
                tx = self.pay((b, sat))
                for do, status in ((self.sending, PR_BROADCASTING), (self.accepted, PR_BROADCAST), (self.hear, PR_UNCONFIRMED)):
                    do(tx)
                    self.assertEqual([status] * 3, [await self.status(c) for c in copies])
                self.assertEqual([(b, sat)], self.stored(first.rhash)[1])
                self.assertEqual('explain-next', self.w.get_label_for_txid(tx.txid()))

    async def test_refused_every_copy_can_be_paid(self):
        a = self.place()
        text = bolt11(amount_msat=None, fallback=a)
        self.w.save_invoice(self.linked(text))
        copy = self.linked(text)
        copy.set_amount_msat(700_000)
        self.assertTrue(self.keep(copy, a, 900))
        tx = self.pay((a, 900))
        self.sending(tx)
        self.ended(tx)
        self.assertEqual([PR_UNPAID] * 2, [await self.status(c) for c in (copy, self.linked(text))])
        self.assertTrue(self.keep(copy, a, 800))
        self.assertEqual((800_000, [(a, 800)]), self.stored(copy.rhash))

    async def test_another_invoice_is_not_touched(self):
        """the neighbour of the rule above: the same address, its own hash"""
        a = self.place()
        mine, other = (self.linked(bolt11(amount_msat=None, fallback=a)) for _ in range(2))
        other.set_amount_msat(1_000_000)
        for inv in (mine, other):
            self.w.save_invoice(inv)
        self.keep(mine, a, 900)
        self.assertEqual([PR_UNPAID] * 4, await self.through(other, self.pay((a, 900))))
        self.assertEqual(PR_UNCONFIRMED, await self.status(mine))
        self.assertEqual((1_000_000, []), self.stored(other.rhash))

    async def test_nothing_to_write(self):
        a = self.place()
        linked = self.linked(bolt11(amount_msat=50_000_000), a)
        self.w.save_invoice(linked)
        self.assertFalse(self.keep(linked, a, 50_000))
        self.assertEqual((50_000_000, [(a, 0)]), self.stored(linked.rhash))
        absent = self.linked(bolt11(amount_msat=None, fallback=a))
        self.assertFalse(self.keep(absent, a, 900))
        self.assertIsNone(self.w.get_invoice(absent.rhash))
        onchain = self.invoice((a, 50_000))
        self.assertFalse(self.w.keep_what_is_paid(onchain.get_id(), address=a, amount_sat=900))
        self.assertEqual([(a, 50_000)], self.asks(self.w.get_invoice(onchain.get_id())))

    async def test_an_invoice_that_is_being_paid_is_left_alone(self):
        """a second window holds 900, the first has sent 700"""
        for state in ('sending', 'accepted', 'heard', 'in flight over Lightning'):
            with self.subTest(state):
                self.w = self.wallet()
                a = self.place()
                text = bolt11(amount_msat=None, fallback=a)
                inv = self.linked(text)
                inv.set_amount_msat(700_000)
                self.w.save_invoice(inv)
                tx = self.pay((a, 700))
                status = {'sending': PR_BROADCASTING, 'accepted': PR_BROADCAST, 'heard': PR_UNCONFIRMED}.get(state, PR_INFLIGHT)
                if state == 'in flight over Lightning':
                    self.w.lnworker.inflight_payments.add(inv.rhash)
                else:
                    {'sending': self.sending, 'accepted': self.accepted, 'heard': self.hear}[state](tx)
                self.assertFalse(self.keep(inv, a, 900))
                self.assertEqual((700_000, []), self.stored(inv.rhash))
                self.assertEqual(status, await self.status(self.linked(text)))

    async def test_an_invoice_that_can_be_paid_is_written(self):
        """... and the statuses in which it is"""
        for status in (PR_UNPAID, PR_FAILED, PR_EXPIRED):
            with self.subTest(status=status):
                a = self.place()
                inv = self.linked(bolt11(amount_msat=None, fallback=a, date=1700000000 if status == PR_EXPIRED else None))
                inv.set_amount_msat(700_000)
                self.w.save_invoice(inv)
                if status == PR_FAILED:
                    self.w.lnworker.logs[inv.rhash] = []
                self.assertEqual(status, await self.status(inv))
                self.assertTrue(self.keep(inv, a, 900))
                self.assertEqual((900_000, [(a, 900)]), self.stored(inv.rhash))


class TestBolt12(_Invoices):
    TESTNET = False   # the chain of the invoice

    async def test_a_bolt12_invoice(self):
        """it always has its own amount; paid by a link's address it keeps it, also after a restart"""
        a = self.place()
        inv = self.linked(LNI, a)
        own_msat = inv.amount_msat
        self.assertEqual([(a, -(-own_msat // 1000))], self.asks(inv))
        bare = self.linked(LNI)
        self.w.save_invoice(bare)
        status = await self.status(bare)   # (an old one: it may have expired)
        self.assertIn(status, (PR_UNPAID, PR_EXPIRED))
        self.assertTrue(self.w.keep_what_is_paid(bare.rhash, address=a, amount_sat=77))
        self.assertEqual((own_msat, a), (self.stored(bare.rhash)[0], self.w.get_invoice(bare.rhash).get_address()))
        w = self.restarted()
        self.assertEqual(status, w.get_invoice_status(w.get_invoice(bare.rhash)))


class TestFilesOf1416(_Invoices):

    def put(self, *, own_msat, where, address, link_sat=0, amount_msat):
        """the invoice in the file of a wallet, in the form 1.4.16 wrote it (the keys by hand); the wallet reads it"""
        text = bolt11(amount_msat=own_msat, fallback=address if where == 'invoice' else None)
        inv = Invoice.from_bech32(text)
        data = json.loads(self.w.db.dump())
        data.setdefault('invoices', {})[inv.rhash] = {
            'amount_msat': amount_msat, 'message': 'explain-next', 'time': inv.time, 'exp': inv.exp,
            'outputs': [[0, address, link_sat]] if where == 'link' else None, 'height': 0, 'bip70': None,
            'lightning_invoice': text}
        self.w = Wallet(WalletDB(json.dumps(data), storage=None, upgrade=True), config=self.config)
        return text, inv.rhash

    # name, the invoice's own amount, where the address is, the link's amount, the stored amount, what 1.4.16 paid, the status
    ROWS = (
        ('0 sat, its own amount', 50_000_000, 'link', 0, 50_000_000, 50_000, PR_UNCONFIRMED),
        ('0 sat, a fraction', 50_000_500, 'link', 0, 50_000_500, 50_000, PR_UNCONFIRMED),
        ('0 sat, no amount', None, 'link', 0, None, 900, PR_UNCONFIRMED),
        ('the link one sat above the payment', 50_000_500, 'link', 50_001, 50_000_500, 50_000, PR_UNCONFIRMED),
        ('a fraction, the address inside', 50_000_500, 'invoice', 0, 50_000_500, 50_000, PR_UNCONFIRMED),
        ('700, paid 900', None, 'invoice', 0, 700_000, 900, PR_UNCONFIRMED),
        # not cured (the plan's table): nothing in the file ties the payment to the invoice
        ('700, paid 500', None, 'invoice', 0, 700_000, 500, PR_UNPAID),
        ('no amount, the address inside', None, 'invoice', 0, None, 900, PR_UNPAID))

    async def test_paid_by_1416(self):
        for name, own_msat, where, link_sat, amount_msat, paid, status in self.ROWS:
            with self.subTest(name):
                self.w = self.wallet()
                a = self.place()
                text, key = self.put(own_msat=own_msat, where=where, address=a, link_sat=link_sat, amount_msat=amount_msat)
                self.assertEqual(PR_UNPAID, self.w.get_invoice_status(self.w.get_invoice(key)))
                self.hear(self.pay((a, paid)))
                w = self.restarted()
                link = self.linked(text, a if where == 'link' else None, link_sat)
                self.assertEqual([status] * 2, [w.get_invoice_status(i) for i in (w.get_invoice(key), link)])

    async def test_what_is_written_has_the_form_1416_reads(self):
        """a field it does not know would keep it from opening the wallet: the keys and the types, by hand"""
        a = self.place()
        text, key = self.put(own_msat=None, where='invoice', address=a, amount_msat=None)
        self.assertTrue(self.w.keep_what_is_paid(key, address=a, amount_sat=900))
        stored = json.loads(self.w.db.dump())['invoices'][key]
        self.assertEqual({'amount_msat': 900_000, 'message': 'explain-next', 'outputs': [[0, a, 900]], 'height': 0, 'bip70': None,
                          'lightning_invoice': text}, {k: v for k, v in stored.items() if k not in ('time', 'exp')})
        self.assertEqual({'amount_msat', 'message', 'outputs', 'height', 'bip70', 'lightning_invoice', 'time', 'exp'}, set(stored))

    async def test_deleted_in_the_silence(self):
        """as in 1.4.16: the amount typed goes with the invoice; the link, which has none, is offered"""
        a = self.place()
        text, key = self.put(own_msat=None, where='invoice', address=a, amount_msat=None)
        self.w.keep_what_is_paid(key, address=a, amount_sat=900)
        self.accepted(self.pay((a, 900)))
        self.assertEqual(PR_BROADCAST, await self.status(self.linked(text)))
        self.w.delete_invoice(key)
        self.assertEqual(PR_UNPAID, await self.status(self.linked(text)))


class TestTheFeeIsBumped(_Invoices):

    async def test_the_payment_kept_or_lowered(self):
        for strategy, label, status in ((BumpFeeStrategy.PRESERVE_PAYMENT, '', PR_UNCONFIRMED),
                                        (BumpFeeStrategy.DECREASE_PAYMENT, 'explain-next', PR_UNPAID)):
            with self.subTest(strategy.name):
                self.w = self.wallet()
                a = self.place()
                inv = self.linked(bolt11(amount_msat=50_000_500))
                self.w.save_invoice(inv)
                self.assertTrue(self.w.keep_what_is_paid(inv.rhash, address=a, amount_sat=50_001))
                tx = self.w.make_unsigned_transaction(outputs=[PartialTxOutput.from_address_and_value(a, 50_001)],
                                                      fee_policy=FixedFeePolicy(200), rbf=True)
                self.w.sign_transaction(tx, None)
                self.hear(Transaction(tx.serialize()))
                self.assertEqual(PR_UNCONFIRMED, await self.status(inv))
                bumped = self.w.bump_fee(tx=Transaction(tx.serialize()), new_fee_rate=20, strategy=strategy)
                self.w.sign_transaction(bumped, None)
                bumped = Transaction(bumped.serialize())
                self.hear(bumped)
                # (the explicit label of the replacement: written only when it no longer pays the invoice)
                self.assertEqual((status, label, 'explain-next'),
                                 (await self.status(inv), self.w._labels.get(bumped.txid()) or '',
                                  self.w.get_label_for_txid(bumped.txid())))
