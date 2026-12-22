"""Platurum, track pay-label (BR-696), plan v2 + edits N1-N5 of its check: the label of an outgoing Lightning payment holds
the person's words alone; what the recipient said about it is kept apart, in the wallet file's `platurum_payment_notes`.
The core's side; the page, History and the LNURL press: tests/qml/test_pay_label_page.py.

Behaviour, on real payments over a channel in memory, alice's wallet in a file (tests/pay_label_helpers.py). The expected
values are literals of the owner's acceptance table: typed «Thanks!», described «Coffee».

- TestTheRepeat (n2): a label written by hand survives the same payment tried again and a late `payment_failed`.
- TestTheOffer (n3, n4): a real OfferPayment — of two invoices the paid one has the label, the unpaid one leaves nothing;
  a refused one leaves nothing in the wallet and in its file; a label by hand stays; a stopped wallet's file is untouched.
- TestDeleting (n4): deleting or clearing invoices removes what a payment that did not happen left, never what a paid one,
  one in flight, or one marked in flight before its first htlc (N1) has.
- TestTheLoad (n5): a new process removes what a killed one left of a payment that did not happen, and touches no other;
  a damaged record never keeps the wallet from opening (N3); a backup, which has no channels, keeps a paid one's label.
- TestOlderFiles (n7, n8): payments of an older version and incoming ones read as before; the dict passes a WalletDB
  unchanged; the description an older version wrote as the label goes on a repeat.
- TestLabelFiles (n9): labels exported and imported; a description with nothing to see in it is none.
- TestTheLog (n11): the log has neither the person's words nor the recipient's; of the first answer of an LNURL service it
  has the kind, the callback's host and the sums.

INJECTED marks a state put in by the cell instead of being reached through the product.
"""
import asyncio
import json
import os
from unittest import mock

from electrum import util
from electrum.invoices import Invoice, PR_PAID, PR_UNPAID
from electrum.lnutil import SENT
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier
from electrum.storage import WalletStorage
from electrum.wallet_db import WalletDB

from . import pay_label_helpers as h
from . import test_bolt12_pay as b12
from .pay_parse_inputs import LUD01

THANKS, COFFEE, MINE = 'Thanks!', 'Coffee', 'my own words'
BLINDED = b12.OnionFailureCode.INVALID_ONION_BLINDING
REFUSED = b12.OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS
NOTHING = (False, None)  # no record, no label


class TestTheRepeat(h.PayCase):

    async def test_n2_a_label_by_hand_survives_the_repeat_and_a_late_failure(self):
        self._setup()
        invoice = Invoice.from_bech32(self.b11(COFFEE))
        key, w = invoice.rhash, self.wallet
        w.save_invoice(invoice)  # as the LNURL press does: the repeat is made from «Invoices»
        got = []

        async def scenario():
            await self.pay_failing(invoice, message=THANKS)
            got.append(w._labels.get(key))
            w.set_label(key, MINE)
            await self.pay_paid(invoice)  # (without a text: QEWallet.pay_lightning_invoice has none)
            got.append(w._labels.get(key))
            util.trigger_callback('payment_failed', w, key, 'late')
            await asyncio.sleep(0.05)
            got.append(w._labels.get(key))
        await self.play(scenario)
        self.assertEqual([THANKS, MINE, MINE], got)
        self.assertEqual((True, MINE), self.in_file(key))
        self.assertEqual({'description': COFFEE, 'service_text': '', 'message': THANKS}, w.get_payment_note(key))

    async def test_n2b_a_repeat_without_a_text_writes_no_label(self):
        self._setup()
        invoice = Invoice.from_bech32(self.b11(COFFEE))
        self.wallet.save_invoice(invoice)

        async def scenario():
            await self.pay_failing(invoice)
            await self.pay_paid(invoice)
        await self.play(scenario)
        self.assertEqual(((True, None), COFFEE), (self.in_file(invoice.rhash),
                                                  self.wallet.get_label_for_rhash(invoice.rhash)))


class TestTheOffer(h.PayCase):

    async def test_n3_of_two_invoices_the_paid_one_has_the_label(self):
        self._setup()
        self._fake_requests()
        first, second = self.b12(COFFEE), self.b12(COFFEE)
        self.invoices = [first, second]
        self._answers(('fail', BLINDED), ('fulfill',))

        async def scenario():
            session = self.press(COFFEE, THANKS)
            await session.run()
            await self.released(session)
            return session
        session = await self.play(scenario)
        self.assertEqual((True, [self.hash_of(first), self.hash_of(second)]), (session.outcome.paid, session.hashes))
        for read in (self.in_memory, self.in_file):
            self.assertEqual([NOTHING, (True, THANKS)], [read(self.hash_of(x)) for x in (first, second)], read)

    async def test_n4_a_refused_offer_leaves_nothing(self):
        self._setup()
        self._fake_requests()
        item = self.b12(COFFEE, hops=1)
        key = self.hash_of(item)
        self.invoices = [item]
        self._answers(('hold',))
        meanwhile = []

        async def scenario():
            session = self.press(COFFEE, THANKS)
            run = asyncio.ensure_future(session.run())
            await self.htlc_at_ip.wait()
            meanwhile.append((self.in_memory(key), self.in_file(key)))  # the premise: both were written
            self.fail_at_ip(self.at_ip[0], REFUSED)
            await run
            await self.released(session)
            return session
        session = await self.play(scenario)
        self.assertIs(False, session.outcome.paid)
        self.assertEqual([((True, THANKS), (True, THANKS))], meanwhile)
        self.assertEqual((NOTHING, NOTHING), (self.in_memory(key), self.in_file(key)))

    async def test_n4_a_label_by_hand_stays_after_a_refused_offer(self):
        self._setup()
        self._fake_requests()
        item = self.b12(COFFEE, hops=1)
        key = self.hash_of(item)
        self.invoices = [item]
        self._answers(('hold',))

        async def scenario():
            session = self.press(COFFEE, THANKS)
            run = asyncio.ensure_future(session.run())
            await self.htlc_at_ip.wait()
            self.wallet.set_label(key, MINE)
            self.fail_at_ip(self.at_ip[0], REFUSED)
            await run
            await self.released(session)
        await self.play(scenario)
        self.assertEqual(((False, MINE), (False, MINE)), (self.in_memory(key), self.in_file(key)))

    async def test_n4_the_file_of_a_stopped_wallet_is_untouched(self):
        self._setup()
        invoice = self.as_invoice(self.b12(COFFEE, hops=1))

        async def scenario():
            return await self.pay_failing(invoice, message=THANKS)
        key = await self.play(scenario)
        with open(self.path, 'rb') as f:
            before = f.read()
        self.assertEqual((True, THANKS), self.in_file(key))
        self.wallet._stopped = True  # INJECTED: stopped with its lnworker still there
        self.wallet.drop_unmade_payment_notes_and_save([key])
        with open(self.path, 'rb') as f:
            self.assertEqual((NOTHING, True), (self.in_memory(key), before == f.read()))

    async def test_n4_a_second_session_released_before_the_first_htlc_removes_nothing(self):
        """N1, the door of an offer: another offer is answered with the invoice being paid; its session ends at once,
        while the first payment is marked in flight and waits for the chain tip, with no htlc yet"""
        self._setup()
        self._fake_requests()
        item = self.b12(COFFEE)
        key = self.hash_of(item)
        self.invoices = [item, item]
        tip = asyncio.Event()
        self.alice._wait_for_chain_tip = tip.wait
        seen = []

        async def scenario():
            first = self.press(COFFEE, THANKS)
            run = asyncio.ensure_future(first.run())
            await self.until(lambda: key in self.alice.inflight_payments, 'marked in flight')
            other = self.press('Tea', 'for the tea')
            await other.run()
            await self.released(other)
            seen.append((len(self.sent), other.hashes, other.outcome.paid, self.in_memory(key), self.in_file(key)))
            tip.set()
            await run
            await self.released(first)
        await self.play(scenario)
        self.assertEqual([(0, [key], False, (True, THANKS), (True, THANKS))], seen)
        self.assertEqual((True, THANKS), self.in_file(key))


class TestDeleting(h.PayCase):

    async def _four(self):
        """saved invoices: failed with a text, failed without one, paid, in flight; their hashes"""
        invoices = [Invoice.from_bech32(self.b11(COFFEE)) for _ in range(4)]
        for invoice in invoices:
            self.wallet.save_invoice(invoice)
        failed, silent, paid, flying = invoices
        await self.pay_failing(failed, message=THANKS)
        await self.pay_failing(silent)
        await self.pay_paid(paid, message=THANKS)
        self.ip_script = lambda entry: ('hold',)
        self.htlc_at_ip.clear()
        self._flying = asyncio.ensure_future(self.alice.pay_invoice(flying, message=THANKS))
        await self.htlc_at_ip.wait()
        self.assertEqual([(True, THANKS), (True, None), (True, THANKS), (True, THANKS)],
                         [self.in_file(i.rhash) for i in invoices])
        return [i.rhash for i in invoices]

    async def _deleted(self, delete):
        self._setup()

        async def scenario():
            keys = await self._four()
            delete(keys)
            got = [(self.in_memory(k), self.in_file(k)) for k in keys]
            self._flying.cancel()
            return got
        self.assertEqual([(x, x) for x in (NOTHING, NOTHING, (True, THANKS), (True, THANKS))],
                         await self.play(scenario))

    async def test_n4_delete_invoice(self):
        await self._deleted(lambda keys: [self.wallet.delete_invoice(k) for k in keys])

    async def test_n4_clear_invoices(self):
        await self._deleted(lambda keys: self.wallet.clear_invoices())

    async def test_n4_deleting_a_payment_marked_in_flight_before_its_first_htlc(self):
        """N1, the door of «Invoices»: the row deleted while the payment waits for the chain tip"""
        self._setup()
        invoice = Invoice.from_bech32(self.b11(COFFEE))
        key = invoice.rhash
        self.wallet.save_invoice(invoice)
        tip = asyncio.Event()
        self.alice._wait_for_chain_tip = tip.wait
        seen = []

        async def scenario():
            pay = asyncio.ensure_future(self.alice.pay_invoice(invoice, message=THANKS))
            await self.until(lambda: key in self.alice.inflight_payments, 'marked in flight')
            self.wallet.delete_invoice(key)
            seen.append((len(self.sent), self.in_memory(key), self.in_file(key)))
            tip.set()
            await pay
            await self.settled(key)
        await self.play(scenario)
        self.assertEqual([(0, (True, THANKS), (True, THANKS))], seen)
        self.assertEqual((True, THANKS), self.in_file(key))

    async def test_n4_a_text_with_a_line_break(self):
        self._setup()
        invoice = Invoice.from_bech32(self.b11(COFFEE))
        self.wallet.save_invoice(invoice)

        async def scenario():
            await self.pay_failing(invoice, message='two\nlines')  # INJECTED: no field of the app takes a line break
        await self.play(scenario)
        self.assertEqual((True, 'two lines'), self.in_file(invoice.rhash))
        self.wallet.delete_invoice(invoice.rhash)
        self.assertEqual(NOTHING, self.in_file(invoice.rhash))


class TestTheLoad(h.PayCase):

    async def test_n5_a_killed_process_left_a_dead_offer(self):
        """an offer is not saved; the process ended before its session did (here: no session at all)"""
        self._setup()
        dead, by_hand = [self.as_invoice(self.b12(COFFEE, hops=1)) for _ in range(2)]

        async def scenario():
            for invoice in (dead, by_hand):
                await self.pay_failing(invoice, message=THANKS)
            self.wallet.set_label(by_hand.rhash, MINE)
        await self.play(scenario)
        self.assertEqual([(True, THANKS), (True, MINE)], [self.in_file(i.rhash) for i in (dead, by_hand)])
        again = self.reopen(writable=True)
        self.assertEqual([NOTHING, (False, MINE)], [self.in_memory(i.rhash, again) for i in (dead, by_hand)])
        again.save_db()  # the next write, whatever its cause
        self.assertEqual([NOTHING, (False, MINE)], [self.in_file(i.rhash) for i in (dead, by_hand)])

    async def test_n5_in_flight_then_failed(self):
        self._setup()
        invoice = self.as_invoice(self.b12(COFFEE, hops=1))
        key = invoice.rhash
        self._answers(('hold',))

        async def scenario():
            pay = asyncio.ensure_future(self.alice.pay_invoice(invoice, message=THANKS))
            await self.htlc_at_ip.wait()
            in_flight = self.reopen()
            seen = (key in in_flight.lnworker.inflight_payments,
                    in_flight.lnworker.has_unresolved_sent_htlcs(bytes.fromhex(key)), self.in_memory(key, in_flight))
            in_flight.lnworker.inflight_payments.clear()  # INJECTED: the unresolved htlc alone, without the mark
            seen += (in_flight.drop_unmade_payment_notes(), self.in_memory(key, in_flight))
            self.fail_at_ip(self.at_ip[0], REFUSED)
            await pay
            await self.resolved(key)
            return seen
        # (the mark is not in the file: LNWallet makes it anew at load, from the unresolved htlc)
        self.assertEqual((True, True, (True, THANKS), 0, (True, THANKS)), await self.play(scenario))
        await self.until(lambda: not self.reopen().lnworker.has_unresolved_sent_htlcs(bytes.fromhex(key)), 'in the file')
        self.assertEqual(NOTHING, self.in_memory(key, self.reopen()))

    async def test_n5_what_the_load_leaves_alone(self):
        self._setup()
        paid = self.as_invoice(self.b12(COFFEE))
        silent = self.as_invoice(self.b12(COFFEE, hops=1))
        saved = Invoice.from_bech32(self.b11(COFFEE))
        self.wallet.save_invoice(saved)

        async def scenario():
            await self.pay_paid(paid, message=THANKS)
            await self.pay_failing(silent)
            await self.pay_failing(saved, message=THANKS)
        await self.play(scenario)
        expected = {paid.rhash: (True, THANKS), silent.rhash: (True, None), saved.rhash: (True, THANKS)}

        def paid_status_lost(db):  # INJECTED: the htlc settled, the status never became PAID
            payments = db.get_dict('lightning_payments')
            names = [k for k in payments if k.startswith(paid.rhash)]
            self.assertEqual(1, len(names))
            row = list(payments[names[0]])
            self.assertEqual(1, row.count(PR_PAID))
            row[row.index(PR_PAID)] = PR_UNPAID
            payments[names[0]] = row
        for name, change in (('as left', None), ('settled, not PAID', paid_status_lost)):
            with self.subTest(name):
                again = self.reopen(change=change)
                self.assertEqual(PR_PAID if change is None else PR_UNPAID,
                                 again.lnworker.get_payment_status(bytes.fromhex(paid.rhash), direction=SENT))
                self.assertEqual(expected, {k: self.in_memory(k, again) for k in expected})

    async def test_n5_without_lnworker_nothing_goes(self):
        self._setup()
        invoice = self.as_invoice(self.b12(COFFEE, hops=1))

        async def scenario():
            await self.pay_failing(invoice, message=THANKS)
        await self.play(scenario)
        again = self.reopen()  # (removed at this load)
        again._payment_notes[invoice.rhash] = {'description': COFFEE, 'service_text': '', 'message': THANKS}
        again._labels[invoice.rhash] = THANKS
        with mock.patch.object(again, 'lnworker', None):  # INJECTED
            self.assertEqual(0, again.drop_unmade_payment_notes())
        self.assertEqual((True, THANKS), self.in_memory(invoice.rhash, again))

    async def test_n5_a_damaged_record_never_keeps_the_wallet_closed(self):
        self._setup()
        dead = self.as_invoice(self.b12(COFFEE, hops=1))

        async def scenario():
            await self.pay_failing(dead, message=THANKS)
        await self.play(scenario)

        def damage(db):  # INJECTED
            notes = db.get_dict(h.NOTES)
            notes['not hex'] = {'description': COFFEE, 'service_text': '', 'message': THANKS}
            notes['aa' * 32] = 'a text'
            notes['bb' * 32] = {'description': 7, 'message': ['x']}
            notes['cc' * 32] = {}
        again = self.reopen(change=damage)
        self.assertEqual(NOTHING, self.in_memory(dead.rhash, again))  # the others do not stop the clean-up
        self.assertEqual({'not hex', 'aa' * 32, 'bb' * 32, 'cc' * 32}, set(again._payment_notes))
        self.assertEqual(['', '', ''], [again.get_label_for_rhash(k * 32) for k in ('aa', 'bb', 'cc')])

    async def test_n5_a_backup_keeps_the_label_of_a_paid_offer(self):
        """the file of «Save backup» has no channel whose htlc tells that the payment was made: its status PAID does"""
        self._setup()
        self._fake_requests()
        item = self.b12(COFFEE)
        self.invoices = [item]

        async def scenario():
            session = self.press(COFFEE, THANKS)
            await session.run()
            await self.released(session)
            await self.settled(self.hash_of(item))
        await self.play(scenario)
        folder = os.path.join(self.unittest_base_path, 'backups')
        os.mkdir(folder)
        db = WalletDB(WalletStorage(self.wallet.save_backup(folder)).read(), storage=None, upgrade=True)
        backup = h._finish(self, h.AnyKeystoreFactory(db, config=self.wallet_config), self.wallet_config, None).wallet
        self.assertEqual(0, len(backup.lnworker.channels))  # the premise
        self.assertEqual((True, THANKS), self.in_memory(self.hash_of(item), backup))


class TestOlderFiles(h.PayCase):

    async def test_n7_old_and_incoming_payments(self):
        self._setup()
        old = Invoice.from_bech32(self.b11(COFFEE))

        async def scenario():
            await self.pay_paid(old)
        await self.play(scenario)

        def as_1_4_4_left_it(db):  # INJECTED: the description is the label, no record
            db.get_dict(h.NOTES).pop(old.rhash)
            db.get_dict('labels')[old.rhash] = COFFEE
        again = self.reopen(change=as_1_4_4_left_it)
        self.assertEqual((COFFEE, COFFEE, {old.rhash: COFFEE}),
                         (again.lnworker.get_lightning_history()[old.rhash].label, again.get_label_for_rhash(old.rhash),
                          {k: v for k, v in again.get_all_labels().items() if k == old.rhash}))
        request = again.create_request(1000, 'for the rent', 3600, None)
        again._payment_notes[request] = {'description': COFFEE, 'service_text': '', 'message': ''}  # INJECTED
        self.assertEqual('for the rent', again.get_label_for_rhash(request))

    async def test_n8_the_dict_passes_a_wallet_db(self):
        self._setup()
        texts = dict(description='Coffee\nand cake\u2028 «ё» \U0001f600', service_text='of the\r\nservice')
        self.wallet.note_outgoing_payment('ab' * 32, **texts, message='a\nb')
        expected = {'ab' * 32: dict(texts, message='a b')}
        self.wallet.save_db()
        db = self.db_of_file()
        self.assertEqual(expected, json.loads(json.dumps(db.get_dict(h.NOTES))))
        db = WalletDB(db.dump(), storage=None, upgrade=True)
        self.assertEqual(expected, json.loads(json.dumps(db.get_dict(h.NOTES))))

    async def test_n8_the_label_an_older_version_wrote(self):
        """INJECTED: the label with no record is what a failed attempt of an older version leaves"""
        self._setup()
        w, long = self.wallet, 'Coffee\n' * 1000
        rows = [  # (the description, the label before, a record before, the label after a repeat without a text)
            (COFFEE, COFFEE, False, None),
            (long, long.replace('\n', ' '), False, None),  # longer than what the record keeps
            (COFFEE, MINE, False, MINE),
            (COFFEE, COFFEE, True, COFFEE),                # typed by the person, over a record of this version
            ('', MINE, False, MINE),
        ]
        got = []
        for i, (description, label, record, _expected) in enumerate(rows):
            key = bytes([i] * 32).hex()
            if record:
                w.note_outgoing_payment(key, description=description)
            w.set_label(key, label)
            w.note_outgoing_payment(key, description=description)
            got.append(w._labels.get(key))
        self.assertEqual([r[3] for r in rows], got)
        self.assertEqual(long[:4096] + '…', w.get_payment_note(bytes([1] * 32).hex())['description'])


class TestLabelFiles(h.PayCase):

    async def test_n9_labels_exported_and_imported(self):
        self._setup()
        labelled, described, silent = [Invoice.from_bech32(self.b11(d)) for d in (COFFEE, COFFEE + '\nand cake', None)]

        async def scenario():
            await self.pay_paid(labelled, message=THANKS)
            await self.pay_paid(described)
            await self.pay_paid(silent, service_text='of the service')
        await self.play(scenario)
        w, keys = self.wallet, [i.rhash for i in (labelled, described, silent)]
        history = w.lnworker.get_lightning_history()
        self.assertEqual([THANKS, 'Coffee and cake', ''], [history[k].label for k in keys])
        path = os.path.join(self.unittest_base_path, 'labels.json')
        w.export_labels(path)
        with open(path, encoding='utf-8') as f:
            exported = json.load(f)
        self.assertEqual({labelled.rhash: THANKS, described.rhash: 'Coffee and cake'},
                         {k: v for k, v in exported.items() if k in keys})
        self.assertEqual({labelled.rhash: THANKS}, {k: v for k, v in w.get_all_labels().items() if k in keys})

        def imported(values):
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(values, f)
            w.import_labels(path)
            return [w._labels.get(k) for k in keys]
        self.assertEqual([THANKS, None, None], imported(exported))
        w.set_label(described.rhash, MINE)  # N5: labelled since the export; the exported description does not win
        self.assertEqual([THANKS, MINE, None], imported(exported))
        self.assertEqual([THANKS, 'cake', 'tea'], imported({described.rhash: 'cake', silent.rhash: 'tea'}))

    async def test_n9_a_description_with_nothing_to_see_is_none(self):
        self._setup()
        invoices = [Invoice.from_bech32(self.b11(d)) for d in (' \n', '\u200b\t\u200e', COFFEE)]
        w, keys = self.wallet, [i.rhash for i in invoices]

        async def scenario():
            for invoice in invoices:
                await self.pay_paid(invoice)
        await self.play(scenario)
        history = w.lnworker.get_lightning_history()
        self.assertEqual(['', '', COFFEE], [history[k].label for k in keys])
        path = os.path.join(self.unittest_base_path, 'labels.json')
        w.export_labels(path)
        with open(path, encoding='utf-8') as f:
            self.assertEqual({keys[2]: COFFEE}, {k: v for k, v in json.load(f).items() if k in keys})
        w.import_labels(path)
        self.assertEqual([None, None, None], [w._labels.get(k) for k in keys])
        self.assertEqual(' \n', w._payment_notes[keys[0]]['description'])  # the record itself: as it came


class TestTheLog(h.PayCase):

    async def test_n11_no_text_in_the_log(self):
        self._setup()
        self._fake_requests()
        words = ('Zebrathanks', 'Zebracoffee', 'Zebraservice')
        thanks, coffee, service = words
        refused = self.b12(coffee, hops=1)
        self.invoices = [refused]
        paid, killed = Invoice.from_bech32(self.b11(coffee)), Invoice.from_bech32(self.b11(coffee))
        self.wallet.save_invoice(paid)
        with h.logged() as lines:
            async def scenario():
                await self.pay_paid(paid, message=thanks, service_text=service)
                await self.pay_failing(killed, message=thanks, service_text=service)
                self.ip_script = lambda entry: ('fail', REFUSED)
                session = self.press(coffee, thanks)
                await session.run()
                await self.released(session)
            await self.play(scenario)
            again = self.reopen(change=lambda db: db.get_dict(h.NOTES).update({'not hex': {'message': thanks}}))
        log = '\n'.join(lines)
        self.assertEqual((NOTHING, NOTHING), (self.in_memory(self.hash_of(refused)), self.in_memory(killed.rhash, again)))
        # the contrast: the log was caught, the clean-up at load and the damaged record are in it
        self.assertIn('payment notes: dropped 1 of payments that did not happen', log)
        self.assertIn('a payment note left alone: ValueError', log)
        self.assertEqual([], [line for line in lines if any(word in line for word in words)])

    async def test_n11_the_first_answer_of_an_lnurl_service(self):
        """the real resolve of a link to pay, of a link to withdraw, whole and without its `k1`, and of a Lightning address
        whose server answers with a withdrawal; the service's answer given in place of the network"""
        pay = dict(tag='payRequest', callback='https://u@Pay.CB.example:8443/Zebrapath?k=Zebrakey', minSendable=1_000,
                   maxSendable=2_000_000, metadata=json.dumps([['text/plain', 'Zebratext']]))
        withdraw = dict(tag='withdrawRequest', callback='https://u@Pay.CB.example:8443/Zebrapath', k1='Zebrakey',
                        minWithdrawable=1_000, maxWithdrawable=2_000_000, defaultDescription='Zebratext')
        without_k1 = dict({k: v for k, v in withdraw.items() if k != 'k1'}, callback=pay['callback'])
        withdrawal = 'LNURL3Data(pay.cb.example, min_withdrawable_sat=1, max_withdrawable_sat=2000)'
        for text, answer, state, said in (
                (LUD01, pay, 'LNURLP_FINALIZE',
                 'LNURL data: LNURL6Data(pay.cb.example, min_sendable_sat=1, max_sendable_sat=2000)'),
                (LUD01, withdraw, 'LNURLW_FINALIZE', 'LNURL data: ' + withdrawal),
                (LUD01, without_k1, 'ERROR', 'Missing k1 value in LNURL3 response'),
                ('pay@coffee.example', withdraw, 'NOT_FOUND', 'result=' + withdrawal)):
            with self.subTest(text=text[:20], answer=answer['tag']):
                async def service(method, url, **kwargs):
                    return json.dumps(answer)
                pi = PaymentIdentifier(None, text, openalias=False)
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=service), h.logged() as lines:
                    await pi._do_resolve()
                self.assertEqual((state, []), (pi.state.name, [line for line in lines if 'zebra' in line.lower()]))
                self.assertEqual(1, len([line for line in lines if said in line]), lines)
