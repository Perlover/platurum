"""Platurum (BR-707): the log says nothing a person wrote or a payee told: «Share log file» promises that personal data
is replaced, and _LogRedactor (electrum/logging.py) has no rule for free text - so it is not written at all.

Real payments of alice (the peers and channels of tests/test_bolt12_pay.py, her wallet in a file: tests/pay_label_helpers.py)
with every logger of Electrum at debug level. The invoice of an offer comes on its real way too: an onion message through
a relay to the issuer, its answer on the reply path (tests/test_onion_message.py OnionNet), LNWallet.on_bolt12_invoice.

- TestAPaidOffer: the issuer, the description and the note to the payee are in no line; what helps an analysis is.
- TestAnInvoiceThatFails: the answers that cannot be paid - the invoice's check raises an exception that holds the whole
  invoice (INJECTED: nothing in the check raises one today), a text that is not UTF-8, the payee's own invoice_error, one
  that cannot be read -: the line of pay_bolt12_offer says why in our words only; the person is told as before.
(A BOLT11 payment and an LNURL one: tests/test_pay_label.py TestTheLog.)

A text is looked for as it is, and as python shows its bytes, and in hex: `forms`. The expected lines are written by hand.
"""
import dataclasses
import os
from unittest import mock

from electrum import constants
from electrum.bolt12 import BOLT12Invoice, BOLT12Offer
from electrum.crypto import sha256
from electrum.lnonion import OnionFailureCode
from electrum.lnutil import LnFeatures, RecipientUnavailable
from electrum.logging import filter_log_for_sharing, redact_log_text
from electrum.offer_pay import OfferPayment
from electrum.onion_message import Bolt12RequestError, RequestFailure

from . import pay_label_helpers as h
from . import test_bolt12_pay as b12
from . import test_lnwallet
from .test_onion_message import OnionNet

ISSUER = 'Пекарня Agnessa'
DESCRIPTION = 'two rye loaves for Thursday'
NOTE = 'ring at flat twelve'
PAYEE_SAYS = 'no rye flour for Boris'
MSAT = 1_000_000
# a logger is named after the module and the class of its object, by which the log is filtered: the harness's subclasses
# of the wallet's node and of its peers -> the names in the app
PRODUCT_LOGGERS = {'tests.lnhelpers.MockLNWallet': 'lnworker.LNWallet', 'tests.lnhelpers.PeerInTests': 'lnpeer.Peer'}


def forms(text: str) -> set:
    data = text.encode('utf-8')
    return {text, repr(text)[1:-1], ascii(text)[1:-1], repr(data)[2:-1], data.hex()}


class _Case(h.PayCase):

    def _setup(self, graph_definition=None):
        super()._setup(graph_definition)
        mgr = self.alice.onion_message_manager
        mgr.RELAY_WAIT, mgr.REQUEST_DEADLINE, mgr.SEND_GAP = 0.2, 2, 0.01
        self.net = OnionNet(self.alice, lambda payload: mgr.on_onion_message(payload, reply_only=True))
        relay = self.net.add_peer(0x52)
        self.issuer = self.net.add_node(b12.ISSUER_PRIV[0])
        mgr._relays_step1 = lambda: [relay]   # (ip relays no onion messages here)
        self.answers = []   # what the issuer answers to each request, in order: a function of the request's payload
        self.net.answer = lambda node_id, payload: self.answers.pop(0)(payload)

    def an_offer(self) -> BOLT12Offer:
        return BOLT12Offer(offer_description=DESCRIPTION, offer_issuer=ISSUER,
                           offer_chains=[constants.net.rev_genesis_bytes()], offer_issuer_id=self.issuer)

    def good(self, payload) -> dict:
        """the issuer's invoice for this request, to be paid over a blinded path that starts at ip"""
        made = BOLT12Invoice.decode(test_lnwallet._invoice_for(b12.ISSUER_PRIV, payload)['invoice']['invoice'])
        self.assertEqual((ISSUER, DESCRIPTION, NOTE),
                         (made.offer_issuer, made.offer_description, made.invreq_payer_note))
        path = b12.blinded_path(self.ip, b12.payinfo())
        preimage = os.urandom(32)
        self.preimages[sha256(preimage)] = preimage
        made = dataclasses.replace(made, invoice_paths=(path.path,), invoice_blindedpay=(path.payinfo,),
                                   invoice_payment_hash=sha256(preimage), invoice_features=LnFeatures.BASIC_MPP_OPT)
        return {'invoice': {'invoice': made.encode(signing_key=b12.ISSUER_PRIV)}}

    async def pay_logged(self, scenario) -> tuple:
        """(what the scenario returned or raised, the log, the log as it is shared)"""
        with h.logged() as lines:
            result = await self._pay(scenario)
        log = '\n'.join(lines) + '\n'
        for in_tests, in_the_app in PRODUCT_LOGGERS.items():
            log = log.replace(f' | {in_tests}.', f' | {in_the_app}.')
        return result, log, redact_log_text(filter_log_for_sharing(log), key=bytes(32))

    def no_text_in(self, log: str, shared: str, *texts: str):
        found = []
        for name, where in (('the log', log), ('the shared log', shared)):
            self.assertIn(' | lnworker.LNWallet.', where)   # it logs
            found += [(name, line[29:100], text) for line in where.splitlines() for text in texts
                      if any(form in line for form in forms(text))]
        self.assertEqual([], found)

    @staticmethod
    def lines_with(log: str, start: str) -> list:
        messages = [line.split(' | ', 3)[3] for line in log.splitlines() if line.count(' | ') >= 3]
        return [m for m in messages if m.startswith(start)]


class TestAPaidOffer(_Case):

    async def test_the_three_texts_are_nowhere(self):
        self._setup()
        self.answers = [self.good]
        result, log, shared = await self.pay_logged(lambda: self.alice.pay_bolt12_offer(
            self.an_offer(), amount_msat=MSAT, payer_note=NOTE))
        self.assertEqual(True, result[0])
        self.assertEqual([], self.answers)
        self.assertEqual(1, len(self.at_ip))
        self.no_text_in(log, shared, ISSUER, DESCRIPTION, NOTE)
        # what helps an analysis stays, in the shared log too: the amount, the expiry, the paths, the features
        lines = self.lines_with(shared, 'received bolt 12 invoice: ')
        self.assertEqual(1, len(lines))
        for part in ('amount_msat=1000000', 'relative_expiry=7200', 'paths=1', "features=['BASIC_MPP_OPT']"):
            self.assertIn(part, lines[0])


class TestAnInvoiceThatFails(_Case):

    T_UNAVAILABLE = 'The recipient is unavailable right now or cannot receive this amount. Try again later.'

    def not_utf8(self, payload) -> dict:
        """the invoice whose issuer is not a UTF-8 text: its last byte is 0xff"""
        tlv = self.good(payload)['invoice']['invoice']
        issuer = ISSUER.encode()
        self.assertEqual(1, tlv.count(issuer))
        return {'invoice': {'invoice': tlv.replace(issuer, issuer[:-1] + b'\xff')}}

    @staticmethod
    def error(msg: bytes):
        """the payee's invoice_error with this msg (type 5, made here byte by byte)"""
        return lambda payload: {'invoice_error': {'invoice_error': bytes([5, len(msg)]) + msg}}

    async def fails(self, answer) -> tuple:
        """the first invoice is used up, the issuer answers the second request with `answer`"""
        self._setup()
        self.ip_script = lambda entry: ('fail', OnionFailureCode.INVALID_ONION_BLINDING)
        self.answers = [self.good, answer]
        result, log, shared = await self.pay_logged(lambda: self.alice.pay_bolt12_offer(
            self.an_offer(), amount_msat=MSAT, payer_note=NOTE))
        self.assertEqual([], self.answers)
        self.assertIsInstance(result, RecipientUnavailable)
        self.assertEqual(self.T_UNAVAILABLE, str(result))
        return log, shared

    def said(self, shared: str) -> list:
        return self.lines_with(shared, 'pay_bolt12_offer: the new request failed: ')

    async def test_a_check_whose_exception_holds_the_invoice(self):
        held = []
        extract = 'electrum.lnworker.extract_shared_fields'

        def raises(invoice, _target):
            held.append(invoice)
            assert False, invoice

        def answer(payload):
            patcher = mock.patch(extract, raises)   # from the second answer on
            patcher.start()
            self.addCleanup(patcher.stop)
            return self.good(payload)
        log, shared = await self.fails(answer)
        self.assertEqual([DESCRIPTION], [invoice.offer_description for invoice in held])
        self.no_text_in(log, shared, ISSUER, DESCRIPTION, NOTE)
        self.assertEqual(["pay_bolt12_offer: the new request failed: Bolt12RequestError('the invoice failed check: "
                          "the invoice could not be checked: AssertionError')"], self.said(shared))

    async def test_an_invoice_with_a_text_that_is_not_utf8(self):
        log, shared = await self.fails(self.not_utf8)
        self.no_text_in(log, shared, ISSUER, DESCRIPTION, NOTE, ISSUER[:-1])
        self.assertEqual(["pay_bolt12_offer: the new request failed: Bolt12RequestError('the invoice failed check: "
                          "invalid invoice: MalformedMsg')"], self.said(shared))

    async def test_an_invoice_our_reader_refuses_says_why(self):
        def another_amount(payload):
            with mock.patch.object(BOLT12Invoice, '__post_init__', lambda self: None):   # a payee that breaks the rule
                return test_lnwallet._invoice_for(b12.ISSUER_PRIV, payload, amount=MSAT + 1)
        log, shared = await self.fails(another_amount)
        self.no_text_in(log, shared, ISSUER, DESCRIPTION, NOTE)
        self.assertEqual(["pay_bolt12_offer: the new request failed: Bolt12RequestError('the invoice failed check: "
                          "invalid invoice: invoice_amount != invreq_amount')"], self.said(shared))

    async def test_the_payees_own_words(self):
        log, shared = await self.fails(self.error(PAYEE_SAYS.encode()))
        self.no_text_in(log, shared, ISSUER, DESCRIPTION, NOTE, PAYEE_SAYS)
        self.assertEqual(["pay_bolt12_offer: the new request failed: Bolt12RequestError('the recipient answered with "
                          "an error')"], self.said(shared))

    async def test_the_payees_words_that_cannot_be_read(self):
        said = b'no rye'   # short: the redactor labels hex of 20 bytes and more only
        log, shared = await self.fails(self.error(said + b'\xff'))
        self.no_text_in(log, shared, ISSUER, DESCRIPTION, NOTE, said.decode())
        self.assertEqual(['unreadable invoice_error: MalformedMsg'], self.lines_with(shared, 'unreadable invoice_error'))

    async def press_fails(self, answer, *, kind, detail, text):
        """a press of «Pay» whose first request already fails: the sentence of the offer's page, no word of the payee; the
        payee's words stay with the exception for a caller that wants them"""
        self._setup()
        self.answers = [answer]
        session = OfferPayment(self.wallet, self.an_offer(), amount_msat=MSAT, quantity=None, payer_note=NOTE)
        self.assertTrue(session.try_start())
        _result, log, shared = await self.pay_logged(session.run)
        self.assertEqual((False, text), (session.outcome.paid, session.outcome.text))
        error = session.result[1]
        self.assertIsInstance(error, Bolt12RequestError)
        self.assertEqual((kind, detail), (error.kind, error.detail))
        self.no_text_in(log, shared, ISSUER, DESCRIPTION, NOTE, PAYEE_SAYS)

    async def test_the_person_is_told_of_the_payees_error(self):
        await self.press_fails(self.error(PAYEE_SAYS.encode()), kind=RequestFailure.RECIPIENT_ERROR, detail=PAYEE_SAYS,
                               text='The recipient refused to issue an invoice.')

    async def test_the_person_is_told_of_an_invoice_that_fails(self):
        await self.press_fails(self.not_utf8, kind=RequestFailure.INVOICE_INVALID, detail='invalid invoice: MalformedMsg',
                               text="The recipient's invoice did not pass the checks, so nothing was paid.")
