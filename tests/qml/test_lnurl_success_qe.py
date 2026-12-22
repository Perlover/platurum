"""Platurum, track lnurl-success (BR-193 + BR-194; plan v2 P8b/c/e/i, P10, P11, P7 display, Q13 + E20, E13): the Python
objects of the mobile GUI over a real wallet with real channels (tests/explain_money_helpers.ChannelKit, the kit of
explain-next's cells).

- the LNURL end (QEInvoiceParser._on_lnurl_finished, called as the queued signal calls it) of a REAL PaymentIdentifier
  finalized through the real callback_lnurl (only the network call replaced): the record (typed address, domains, the
  reply) waits in the wallet when validationSuccess fires (the page opens on it); «Save» (saveInvoice) and the pay door
  (QEWallet.pay_lightning_invoice, its lnworker.pay_invoice replaced) both store it with its fields; a record that
  cannot be built ends the flow: no validationSuccess, no pending record, the type stays LNURLPayRequest. «Get invoice»
  (lnurlGetInvoice) calls the public finalize saying it shows the reply, and a message reply is then paid (round 1, F-A9).
- QEInvoice.successAction: {} unpaid, {} failed, the decrypted reply when paid; QELnPaymentDetails.successAction (its
  history item given); QEWallet.successActionHeader: {kind, domain}, {} for no record and for a reply with nothing to
  show; their forced-exception branches return {} and log no word of the reply.
- D10 (+E20): an invoice whose service sent an aes reply is never paid to its fallback address: Lightning short, on-chain
  enough → the page's «Insufficient balance» (+ «Why?»), canPay false, payableAddress '', the sheet `short.ln` without
  the row «no address», hasAddress False; a `message` reply in the same setup → payable on-chain (path chain); a wallet
  without Lightning: the page refuses, the sheet `short.ln` lead `none`; the fallback address is still shown.
Expected values: literals (the texts of design-v2 §8, the record fields by hand, the vectors of tests/test_lnurl_success).
"""
import asyncio
import json
from unittest import mock

from electrum.invoices import Invoice, PR_PAID, PR_UNPAID
from electrum.lnurl import LNURL6Data
from electrum.lnutil import LnFeatures, SENT
from electrum.lnworker import PaymentDirection, PaymentInfo
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType
from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser
from electrum.gui.qml.qelnpaymentdetails import QELnPaymentDetails
from electrum.gui.qml.qetypes import QEAmount

from .qt_util import delete_qobject
from . import test_explain_next_pay as _pay
from .test_explain_next_pay import _PayKit, REFUSED, ANCHOR_RESERVE, M
from ..explain_next_helpers import outside_address, bolt11
from ..test_lnurl_success import ln_invoice, KEY, IV_B64, CT_CODE, CT_EMPTY, CANARY

AES = {'tag': 'aes', 'description': 'Drink code', 'ciphertext': CT_CODE, 'iv': IV_B64}


def record(action, address='pay@coffee.example'):
    return {'v': 1, 'address': address, 'domain': 'coffee.example', 'callback_host': 'pay.cb.example', 'action': action}


class _Http:
    def __init__(self, reply):
        self.reply = reply

    async def __call__(self, method, url, **kwargs):
        return json.dumps(self.reply)


class TestLnurlEnd(_PayKit):
    """P8b, P8c, P8e, P8i"""

    async def finished_pi(self, success_action, *, text='Pay@Coffee.Example', amount_sat=2_100):
        pi = PaymentIdentifier(self.wallet, text)
        pi._type = PaymentIdentifierType.LNADDR
        pi.lnurl = 'https://coffee.example/.well-known/lnurlp/pay'
        pi.lnurl_data = LNURL6Data(callback_url='https://u@Pay.CB.example:8443/cb', max_sendable_sat=10_000,
                                   min_sendable_sat=1, metadata_plaintext='', comment_allowed=0)
        pi.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
        self.pr = ln_invoice(amount_msat=amount_sat * 1000, preimage=KEY)
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=_Http({'pr': self.pr,
                                                                              'successAction': success_action})):
            await pi._do_finalize(amount_sat=amount_sat, can_show_success_action=True)
        self.assertEqual(PaymentIdentifierState.AVAILABLE, pi.state)
        return pi

    def parser_at_lnurl(self, amount_sat=2_100):
        p = QEInvoiceParser()
        self.addCleanup(delete_qobject, p)
        self.addCleanup(p.unregister_callbacks)
        p.wallet = self.qw
        p._lnurlData = dict(domain='coffee.example', callback_url='https://pay.cb.example/cb', min_sendable_sat=1,
                            max_sendable_sat=10_000, metadata_plaintext='', comment_allowed=0)
        p.setValidLNURLPayRequest()
        p.amountOverride = QEAmount(amount_sat=amount_sat, amount_msat=amount_sat * 1000)
        return p

    async def test_the_mobile_finalizes_as_a_caller_that_shows(self):
        # round 1, F-A9: «Get invoice» of the mobile (lnurlGetInvoice) calls the PUBLIC finalize of a real
        # PaymentIdentifier saying it shows the reply after paying; recorded on the way through, and seen in its effect:
        # a reply with a message is paid (the desktop's default would refuse it)
        self.wallet_of('3')
        pi = PaymentIdentifier(self.wallet, 'pay@coffee.example')
        pi._type = PaymentIdentifierType.LNADDR
        pi.lnurl = 'https://coffee.example/.well-known/lnurlp/pay'
        pi.lnurl_data = LNURL6Data(callback_url='https://pay.cb.example/cb', max_sendable_sat=10_000,
                                   min_sendable_sat=1, metadata_plaintext='', comment_allowed=0)
        pi.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
        p = self.parser_at_lnurl()
        p._pi = pi
        asked = []
        real_finalize = PaymentIdentifier.finalize

        def recording_finalize(self_, **kwargs):
            asked.append(kwargs.get('can_show_success_action', 'not given'))
            return real_finalize(self_, **kwargs)
        reply = {'pr': ln_invoice(amount_msat=2_100_000), 'successAction': {'tag': 'message', 'message': CANARY}}
        with mock.patch.object(PaymentIdentifier, 'finalize', new=recording_finalize), \
                mock.patch.object(Network, 'async_send_http_on_proxy', new=_Http(reply)):
            p.lnurlGetInvoice()
            for _ in range(200):                     # the end comes on the loop (PaymentIdentifier.finalize)
                if pi.state != PaymentIdentifierState.LNURLP_FINALIZE:
                    break
                await asyncio.sleep(0.01)
        self.assertEqual(([True], PaymentIdentifierState.AVAILABLE, {'tag': 'message', 'message': CANARY}),
                         (asked, pi.state, pi.lnurl_success_action))

    def expected(self):
        return {'v': 1, 'address': 'pay@coffee.example', 'domain': 'coffee.example', 'callback_host': 'pay.cb.example',
                'action': {'tag': 'aes', 'description': 'Drink code', 'ciphertext': CT_CODE, 'iv': IV_B64}}

    async def test_pending_at_validation_then_save(self):
        self.wallet_of('3')
        pi = await self.finished_pi(AES)
        p = self.parser_at_lnurl()
        key = Invoice.from_bech32(self.pr).get_id()
        seen = []
        p.validationSuccess.connect(lambda: seen.append(json.loads(json.dumps(self.wallet.get_lnurl_record(key)))))
        p._on_lnurl_finished(pi, 2_100)          # the amount its request asked (BR-392 D3)
        self.assertEqual(([self.expected()], 1, key), (seen, int(p.invoiceType), p.key))
        self.assertEqual({}, dict(self.wallet.db.get_dict('platurum_lnurl_pay_records')))
        self.assertTrue(p.saveInvoice())                                    # «Save»
        self.assertEqual({key: self.expected()},
                         json.loads(json.dumps(self.wallet.db.get_dict('platurum_lnurl_pay_records'))))

    async def test_pay_door_stores_it(self):
        self.wallet_of('3')
        pi = await self.finished_pi(AES)
        p = self.parser_at_lnurl()
        p._on_lnurl_finished(pi, 2_100)          # the amount its request asked (BR-392 D3)
        key = p.key
        paid = []

        async def pay_invoice(invoice, *, amount_msat=None):
            paid.append(invoice.get_id())
        with mock.patch.object(self.me, 'pay_invoice', new=pay_invoice):
            self.qw.pay_lightning_invoice(p._effectiveInvoice)   # asks for the confirmation (auth_protect) first
            self.assertEqual({}, dict(self.wallet.db.get_dict('platurum_lnurl_pay_records')))
            self.qw.authProceed()                                # confirmed: saves the invoice, starts the payment
            self.assertEqual({key: self.expected()},
                             json.loads(json.dumps(self.wallet.db.get_dict('platurum_lnurl_pay_records'))))

    async def test_a_record_that_cannot_be_built_stops_the_flow(self):
        self.wallet_of('3')
        pi = await self.finished_pi(AES)
        del pi.lnurl_data            # the builder reads pi.lnurl_data.callback_url
        p = self.parser_at_lnurl()
        seen = []
        p.validationSuccess.connect(lambda: seen.append(1))
        p._on_lnurl_finished(pi, 2_100)          # the amount its request asked (BR-392 D3)
        self.assertEqual(([], 2, {}), (seen, int(p.invoiceType), self.wallet._lnurl_pending))


class TestShown(_PayKit):
    """P11, P10, successActionHeader, P7 (display path)"""

    def saved(self, action, *, address='pay@coffee.example'):
        inv = Invoice.from_bech32(ln_invoice(amount_msat=21_000_000, preimage=KEY))
        key = inv.get_id()
        self.wallet.set_lnurl_pending(key, record(action, address))
        self.wallet.save_invoice(inv)
        self.me.save_payment_info(PaymentInfo(payment_hash=bytes.fromhex(key), amount_msat=21_000_000, direction=SENT,
                                              status=PR_UNPAID, min_final_cltv_delta=144, expiry_delay=3600,
                                              invoice_features=LnFeatures(0)))
        return key

    def pay(self, key):
        self.me.save_preimage(bytes.fromhex(key), KEY)
        self.me.set_invoice_status(key, PR_PAID)

    def invoice_obj(self, key):
        q = QEInvoice()
        self.addCleanup(delete_qobject, q)
        self.addCleanup(q.unregister_callbacks)
        q.wallet = self.qw
        q.key = key
        return q

    async def test_invoice_success_action(self):
        self.wallet_of('3')
        key = self.saved(AES)
        q = self.invoice_obj(key)
        self.assertEqual({}, q.successAction)                      # unpaid
        self.me.logs[key] = []                                     # an LN attempt failed
        self.assertEqual({}, q.successAction)
        del self.me.logs[key]
        self.pay(key)
        self.assertEqual(dict(kind='aes', domain='coffee.example', description='Drink code', text='QX7F-22KD-9M4P',
                              qr=True, openable=False, url='', foreignHost='', failed=False, preimage=''),
                         q.successAction)

    async def test_header_for_the_snackbar(self):
        self.wallet_of('3')
        key = self.saved(AES)
        self.pay(key)
        self.assertEqual({'kind': 'aes', 'domain': 'coffee.example'}, self.qw.successActionHeader(key))
        self.assertEqual({}, self.qw.successActionHeader('00' * 32))

    async def test_header_with_nothing_to_show(self):
        self.wallet_of('3')
        key = self.saved({'tag': 'aes', 'description': '', 'ciphertext': CT_EMPTY, 'iv': IV_B64})
        self.pay(key)
        self.assertEqual({}, self.qw.successActionHeader(key))   # an empty decryption: no block, so no «Show»

    async def test_payment_page(self):
        self.wallet_of('3')
        key = self.saved({'tag': 'message', 'message': 'Thanks!'})
        self.pay(key)
        from types import SimpleNamespace
        item = SimpleNamespace(fee_msat=0, amount_msat=-21_000_000, label='pay@coffee.example', timestamp=1,
                               payment_hash=key, preimage=KEY.hex(), direction=PaymentDirection.SENT)
        d = QELnPaymentDetails()
        self.addCleanup(delete_qobject, d)
        d.wallet = self.qw
        with mock.patch.object(self.me, 'get_lightning_history', new=lambda: {key: item}):
            d.key = key
        self.assertEqual(('message', 'Thanks!'), (d.successAction['kind'], d.successAction['text']))

    async def test_forced_exceptions_say_nothing_of_the_reply(self):
        self.wallet_of('3')
        key = self.saved({'tag': 'message', 'message': CANARY})
        self.pay(key)
        q = self.invoice_obj(key)

        def boom(*a):
            raise ValueError(CANARY)
        with mock.patch('electrum.gui.qml.qeinvoice.success_action_view', new=boom), \
                mock.patch('electrum.gui.qml.qewallet.success_action_view', new=boom), \
                mock.patch('electrum.gui.qml.qelnpaymentdetails.success_action_view', new=boom):
            with self.assertLogs('electrum', level='DEBUG') as logs:
                self.assertEqual(({}, {}), (q.successAction, self.qw.successActionHeader(key)))
                d = QELnPaymentDetails()
                self.addCleanup(delete_qobject, d)
                d.wallet = self.qw
                d._key = key
                d._update_success_action()
                self.assertEqual({}, d.successAction)
        text = '\n'.join(logs.output)
        self.assertNotIn(CANARY, text)
        self.assertEqual(3, text.count('ValueError'))


class TestNoFallbackForAes(_PayKit):
    """D10, E20"""
    _plain_wallet = _pay.TestConvergence._plain_wallet   # a wallet without Lightning (explain-next's own helper)

    def parser_with(self, action, text):
        key = Invoice.from_bech32(text).get_id()
        if action is not None:
            self.wallet.set_lnurl_pending(key, record(action))
        return self.parser(text)

    async def test_aes_refused_on_chain(self):
        self.wallet_of('3', coins=[(900_000 + ANCHOR_RESERVE, 10)])
        p = self.parser_with(AES, bolt11(amount_msat=800_000 * M, fallback=outside_address()))
        page, m = self.both(p)
        self.assertEqual((REFUSED, '', outside_address()), (page, p.payableAddress, p.address))
        self.assertEqual(('short.ln', '', False), (m['code'], m['chainRow'], m['hasAddress']))

    async def test_aes_refused_on_chain_from_the_stored_record(self):
        # the implementer's own mutation (the record looked up among the pending ones only) survived every other cell:
        # an invoice saved with its aes reply and opened later from «Invoices» (QEInvoice by key, nothing pending) is
        # refused on-chain too
        self.wallet_of('3', coins=[(900_000 + ANCHOR_RESERVE, 10)])
        inv = Invoice.from_bech32(bolt11(amount_msat=800_000 * M, fallback=outside_address()))
        self.wallet.set_lnurl_pending(inv.get_id(), record(AES))
        self.wallet.save_invoice(inv)
        self.assertEqual({}, self.wallet._lnurl_pending)
        q = QEInvoice()
        self.addCleanup(delete_qobject, q)
        self.addCleanup(q.unregister_callbacks)
        q.wallet = self.qw
        q.key = inv.get_id()
        page, m = self.both(q)
        self.assertEqual((REFUSED, '', 'short.ln'), (page, q.payableAddress, m['code']))

    async def test_message_still_paid_on_chain(self):
        self.wallet_of('3', coins=[(900_000 + ANCHOR_RESERVE, 10)])
        p = self.parser_with({'tag': 'message', 'message': 'm'}, bolt11(amount_msat=800_000 * M, fallback=outside_address()))
        page, m = self.both(p)
        self.assertEqual(((True, page[1], '', False), outside_address()), (page, p.payableAddress))
        self.assertEqual(('ok', 'chain', True), (m['code'], m['path'], m['hasAddress']))

    async def test_aes_short_on_chain_too(self):
        # S < A: «also less» stays true without the address
        self.wallet_of('3', coins=[(50_000, 10)])
        p = self.parser_with(AES, bolt11(amount_msat=800_000 * M, fallback=outside_address()))
        page, m = self.both(p)
        self.assertEqual((REFUSED, 'short.ln', 'alsoless'), (page, m['code'], m['chainRow']))

    async def test_without_lightning(self):
        self._plain_wallet(coins=[(900_000, 10)])
        p = self.parser_with(AES, bolt11(amount_msat=800_000 * M, fallback=outside_address()))
        page, m = self.both(p)
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', 'none', False), (m['code'], m['lead'], m['hasAddress']))

    def test_payment_flow_reads_the_payable_address(self):
        """linter: PaymentFlow.doPay offers «Pay on-chain instead?» on invoice.payableAddress, not invoice.address"""
        import os
        path = os.path.join(os.path.dirname(__file__), '..', '..', 'electrum', 'gui', 'qml', 'components_m3',
                            'PaymentFlow.qml')
        text = open(path, encoding='utf-8').read()
        body = text[text.index('function doPay(invoicedialog, invoice)'):text.index('function showExport')]
        self.assertIn('invoice.invoiceType == Invoice.LightningInvoice && invoice.payableAddress', body)
        self.assertNotIn('&& invoice.address', body)
