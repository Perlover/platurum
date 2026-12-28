"""Platurum, track lnurl-error (BR-271): an LNURL server that answers with an error shows ITS reason, marked as its
words — never «Invalid bech32 checksum».

- E1 the error status of both steps in any letter case: the first request (request_lnurl) and the callback
  (callback_lnurl), both driven for real with only Network.async_send_http_on_proxy replaced; the other statuses pass.
- E2 PaymentIdentifier._do_finalize through the real callback_lnurl: the recorded answer of the owner's server (here
  under the made-up address pay@coffee.example) shows the server's reason after our sentence and leaves no invoice to
  pay; the reason goes through Electrum's filter of untrusted text (ASCII only, quoted, truncated); a run of whitespace
  in it (spaces, newlines, tabs) is shown as one space, so the server cannot start a line of its own in the dialog.
- E3 an answer without an error status whose `pr` is empty, missing or not text: our sentence, or the server's reason
  when it gave one; never a bech32 message. A good invoice is still kept (the control).
- E4 the first step of a bare LNURL (PaymentIdentifier._do_resolve through the real request_lnurl): the server's
  reason after our sentence.
- E5 the Russian sentences, from the shipped catalog (contrib/platurum/locale/po/ru_RU.po, compiled by the shipped
  compiler).
- E6 LNURL-withdraw shares the callback: request_lnurl_withdraw_callback (through the real callback_lnurl) refuses an
  error status in any letter case with an LNURLError — what the withdrawal screens catch (qerequestdetails.py,
  qt/send_tab.py) — carrying the server's reason after our sentence.
- E7 an answer that is valid JSON but not an object (a list, a string, null, a number): an LNURLError «Invalid response
  from LNURL server» in both steps, as for a text that is not JSON — in the first step of a bare
  LNURL too; in the pay step the person reads that the server sent no invoice (BR-716) — never Python's «'list' object
  has no attribute 'get'».
- F2 (track privacy-send, below): the FIRST request of a Lightning address where OpenAlias is not looked up.
(The mobile dialog's text, QEInvoiceParser.lnurlError: tests/qml/test_lnurl_error_qe.py; of the first step,
QEPIResolver.resolveError: tests/qml/test_qml_privacy_send.py.)
Expected values: literals written by hand (the sentences of the track in English and Russian, the quotes and escapes
Python's repr puts around the server's text, worked out by hand).
"""
import json
from unittest import mock

from electrum import lnurl
from electrum.lnurl import LNURL6Data, LNURLError, LNURLServerError
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType

from . import ElectrumTestCase
from .i18n_fixtures import LoaderStateMixin
from .test_lnurl_success import _Http, ln_invoice

# the second step of the owner's server as his log recorded it (the address made up)
RECORDED = {"status": "Error", "reason": "Couldn't create invoice.", "routes": None, "pr": "", "comment": "",
            "paid": False}
PAY_ERROR = "The recipient's server answered with an error:"
LNURL_ERROR = 'The LNURL server answered with an error:'
NO_INVOICE = "The recipient's server sent no invoice."
RECORDED_SHOWN = '"Couldn\'t create invoice."'   # repr() picks double quotes for a text with an apostrophe
PAY_RU = 'Сервер получателя ответил ошибкой:'
LNURL_RU = 'Сервер LNURL ответил ошибкой:'
NO_INVOICE_RU = 'Сервер получателя не прислал счёт.'
INVALID = 'Invalid response from LNURL server'

FIRST_STEP_URL = 'https://coffee.example/.well-known/lnurlp/pay'
CALLBACK_URL = 'https://pay.cb.example/cb'
PAY_REQUEST = {'tag': 'payRequest', 'callback': CALLBACK_URL, 'minSendable': 1000, 'maxSendable': 1000000000,
               'metadata': '[["text/plain","coffee"]]', 'commentAllowed': 2000}


def finalize_pi():
    pi = PaymentIdentifier(None, 'pay@coffee.example')
    pi._type = PaymentIdentifierType.LNADDR
    pi.lnurl = FIRST_STEP_URL
    pi.lnurl_data = LNURL6Data(callback_url=CALLBACK_URL, max_sendable_sat=10_000, min_sendable_sat=1,
                               metadata_plaintext='', comment_allowed=0)
    pi.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
    return pi


class _Finalize(ElectrumTestCase):

    async def finalize(self, reply):
        http = _Http(reply)
        pi = finalize_pi()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
            await pi._do_finalize(amount_sat=1000, can_show_success_action=True)
        self.assertEqual(1, len(http.calls))  # the real callback_lnurl went out once
        return pi

    def assertRefused(self, pi, text):
        self.assertEqual((PaymentIdentifierState.ERROR, text, None, None),
                         (pi.state, pi.error, pi.bolt11, pi.lnurl_success_action))
        self.assertNotIn('bech32', pi.error.lower())


class TestErrorStatus(ElectrumTestCase):
    """E1"""
    ERROR_STATUSES = ('ERROR', 'Error', 'error', 'eRrOr', ' Error\n')
    PASSING_STATUSES = ('OK', 'ok', 'ERRORS', 'NO ERROR', '', None, 7, ['ERROR'])

    async def test_the_callback_in_any_letter_case(self):
        for status in self.ERROR_STATUSES:
            with self.subTest(status=status):
                http = _Http({'status': status, 'reason': 'x', 'pr': ''})
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
                    with self.assertRaises(LNURLServerError) as cm:
                        await lnurl.callback_lnurl(CALLBACK_URL, params={'amount': 1000})
                self.assertEqual(("'x'", LNURL_ERROR + "\n'x'", 1),
                                 (cm.exception.reason, str(cm.exception), len(http.calls)))

    async def test_the_first_step_in_any_letter_case(self):
        for status in self.ERROR_STATUSES:
            with self.subTest(status=status):
                http = _Http(dict(PAY_REQUEST, status=status, reason='x'))
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
                    with self.assertRaises(LNURLServerError) as cm:
                        await lnurl.request_lnurl(FIRST_STEP_URL)
                self.assertEqual(("'x'", LNURL_ERROR + "\n'x'", 1),
                                 (cm.exception.reason, str(cm.exception), len(http.calls)))

    async def test_other_statuses_pass_both_steps(self):
        for status in self.PASSING_STATUSES:
            with self.subTest(status=status):
                reply = {'status': status, 'pr': 'lnbc1'}
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=_Http(reply)):
                    self.assertEqual(reply, await lnurl.callback_lnurl(CALLBACK_URL, params={}))
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=_Http(dict(PAY_REQUEST,
                                                                                          status=status))):
                    data = await lnurl.request_lnurl(FIRST_STEP_URL)
                self.assertEqual(LNURL6Data(callback_url=CALLBACK_URL, max_sendable_sat=1000000, min_sendable_sat=1,
                                            metadata_plaintext='coffee', comment_allowed=2000), data)

    async def test_a_missing_or_empty_reason(self):
        for reply in ({'status': 'Error'}, {'status': 'Error', 'reason': ''}, {'status': 'Error', 'reason': ' \n'},
                      {'status': 'Error', 'reason': None}, {'status': 'Error', 'reason': 7},
                      {'status': 'Error', 'reason': ['x']}):
            with self.subTest(reply=reply):
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=_Http(reply)):
                    with self.assertRaises(LNURLServerError) as cm:
                        await lnurl.callback_lnurl(CALLBACK_URL, params={})
                self.assertEqual((None, LNURL_ERROR + '\n<missing reason>'), (cm.exception.reason, str(cm.exception)))

    def test_the_reason_is_filtered_as_electrum_filters_untrusted_text(self):
        # control characters and non-ASCII letters become visible escapes, the text is quoted, a long one cut
        self.assertEqual(r"'Bad\x08\x08ok'", lnurl.safe_server_reason('Bad\x08\x08ok'))
        self.assertEqual(r"'\\u0421\\u0447\\u0451\\u0442'", lnurl.safe_server_reason('Счёт'))
        self.assertEqual("'" + 'a' * 499 + '... (truncated. orig_len=602)', lnurl.safe_server_reason('a' * 600))
        self.assertEqual(RECORDED_SHOWN, lnurl.safe_server_reason("Couldn't create invoice."))


class TestPayStep(_Finalize):
    """E2"""

    async def test_the_recorded_answer_shows_the_servers_reason(self):
        pi = await self.finalize(RECORDED)
        self.assertRefused(pi, PAY_ERROR + '\n' + RECORDED_SHOWN)

    async def test_the_upper_case_status(self):
        pi = await self.finalize({"status": "ERROR", "reason": "x"})
        self.assertRefused(pi, PAY_ERROR + "\n'x'")

    async def test_an_error_without_a_reason(self):
        for reply in ({'status': 'error'}, {'status': 'Error', 'reason': '', 'pr': ''}):
            with self.subTest(reply=reply):
                self.assertRefused(await self.finalize(reply), NO_INVOICE)

    async def test_a_tricking_reason_stays_quoted_and_escaped(self):
        pi = await self.finalize({'status': 'Error', 'reason': 'Update at evil.example‮', 'pr': ''})
        self.assertRefused(pi, PAY_ERROR + "\n'Update at evil.example\\\\u202e'")

    async def test_a_run_of_whitespace_is_one_space(self):
        reason = "Couldn't create invoice.\n\n\n" + ' ' * 80 + "Platurum:\t\tupdate   at\r\nevil.example  "
        pi = await self.finalize({'status': 'Error', 'reason': reason, 'pr': ''})
        self.assertRefused(pi, PAY_ERROR + '\n' + '"Couldn\'t create invoice. Platurum: update at evil.example"')


class TestNoInvoice(_Finalize):
    """E3"""

    async def test_an_empty_missing_or_non_text_pr(self):
        for reply in ({"pr": ""}, {}, {'status': 'OK'}, {'pr': None}, {'pr': 5}, {'pr': ['lnbc1']}, {'pr': {}},
                      {'pr': ' \n'}, {'status': 'OK', 'pr': '', 'reason': ''}):
            with self.subTest(reply=reply):
                self.assertRefused(await self.finalize(reply), NO_INVOICE)

    async def test_no_invoice_with_a_reason_shows_the_reason(self):
        for reply in ({'pr': '', 'reason': "Couldn't create invoice."},
                      {'status': 'OK', 'reason': "Couldn't create invoice."}):
            with self.subTest(reply=reply):
                self.assertRefused(await self.finalize(reply), PAY_ERROR + '\n' + RECORDED_SHOWN)

    async def test_a_good_invoice_is_kept(self):
        pr = ln_invoice(amount_msat=1_000_000)
        pi = await self.finalize({'status': 'OK', 'pr': pr, 'reason': 'ignored'})
        self.assertEqual((PaymentIdentifierState.AVAILABLE, None, pr),
                         (pi.state, pi.error, pi.bolt11.lightning_invoice))


class TestFirstStepOfABareLnurl(ElectrumTestCase):
    """E4"""

    async def test_the_servers_reason(self):
        pi = PaymentIdentifier(None, 'lnurlp://coffee.example/l')
        self.assertEqual((PaymentIdentifierType.LNURL, PaymentIdentifierState.NEED_RESOLVE, 'https://coffee.example/l'),
                         (pi.type, pi.state, pi.lnurl))
        http = _Http({"status": "Error", "reason": "Couldn't create invoice."})
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
            await pi._do_resolve()
        self.assertEqual((PaymentIdentifierState.ERROR, LNURL_ERROR + '\n' + RECORDED_SHOWN, 1),
                         (pi.state, pi.error, len(http.calls)))


class TestRussian(LoaderStateMixin, _Finalize):
    """E5"""

    def setUp(self):
        super().setUp()
        self.install_shipped_fork('ru_RU')

    async def test_the_pay_step(self):
        self.assertRefused(await self.finalize(RECORDED), PAY_RU + '\n' + RECORDED_SHOWN)
        self.assertRefused(await self.finalize({'pr': ''}), NO_INVOICE_RU)

    async def test_the_lnurl_server(self):
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=_Http({'status': 'error', 'reason': 'x'})):
            with self.assertRaises(LNURLServerError) as cm:
                await lnurl.request_lnurl(FIRST_STEP_URL)
        self.assertEqual(LNURL_RU + "\n'x'", str(cm.exception))


class TestWithdrawStep(ElectrumTestCase):
    """E6"""

    async def test_an_error_status_is_an_lnurl_error(self):
        for status in ('ERROR', 'Error', 'error'):
            with self.subTest(status=status):
                http = _Http({'status': status, 'reason': "Couldn't create invoice."})
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
                    with self.assertRaises(Exception) as cm:
                        await lnurl.request_lnurl_withdraw_callback('https://pay.cb.example/w', 'k1', ln_invoice())
                # what the withdrawal screens catch: an LNURLError (a subclass of it included)
                self.assertEqual((True, LNURL_ERROR + '\n' + RECORDED_SHOWN, 1),
                                 (isinstance(cm.exception, LNURLError), str(cm.exception), len(http.calls)))


class TestNotAnObject(_Finalize):
    """E7"""
    REPLIES = (['x'], 'Error', None, 7)

    async def test_both_steps_raise_an_lnurl_error(self):
        for reply in self.REPLIES:
            for step, call in (('callback', lambda: lnurl.callback_lnurl(CALLBACK_URL, params={})),
                               ('first step', lambda: lnurl.request_lnurl(FIRST_STEP_URL))):
                with self.subTest(reply=reply, step=step):
                    with mock.patch.object(Network, 'async_send_http_on_proxy', new=_Http(reply)):
                        with self.assertRaises(Exception) as cm:
                            await call()
                    # the exact class: the withdrawal screens catch LNURLError only
                    self.assertEqual((LNURLError, INVALID), (type(cm.exception), str(cm.exception)))

    async def test_the_pay_step(self):
        for reply in self.REPLIES:
            with self.subTest(reply=reply):
                self.assertRefused(await self.finalize(reply), NO_INVOICE)

    async def test_the_first_step_of_a_bare_lnurl(self):
        for reply in self.REPLIES:
            with self.subTest(reply=reply):
                pi = PaymentIdentifier(None, 'lnurlp://coffee.example/l')
                http = _Http(reply)
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
                    await pi._do_resolve()
                self.assertEqual((PaymentIdentifierState.ERROR, 'coffee.example gave an answer the wallet does not understand.', 1),
                                 (pi.state, pi.error, len(http.calls)))


# Platurum, track privacy-send (board item BR-249, F2 of the review of lnurl-error): the FIRST request of a Lightning
# address, where OpenAlias is not looked up (the Android app: PaymentIdentifier(..., openalias=False)). A server that
# answers it with an error shows its reason after the sentence of the second step, through the same filter; a server
# that gives no reason, our sentence that ends there; an HTTP error status, «HTTP <code>» as its reason. Where
# OpenAlias is looked up (the default, the desktop) nothing changes: the address is not found, without words.
# Stand-ins: Network.async_send_http_on_proxy (tests/test_lnurl_success.py _Http) for an answer; for an HTTP status,
# the session under the real async_send_http_on_proxy, aiohttp's own raise_for_status deciding
# (privacy_send_helpers.HttpStatus). Expected values: literals by hand (the sentences in English and Russian, the
# quotes Python's repr puts around the server's text).
NO_REASON = "The recipient's server answered with an error."
NO_REASON_RU = 'Сервер получателя ответил ошибкой.'


class _FirstStep(ElectrumTestCase):

    def lightning_address(self, *, openalias=False):
        pi = PaymentIdentifier(None, 'pay@coffee.example', openalias=openalias)
        self.assertEqual((PaymentIdentifierType.EMAILLIKE, PaymentIdentifierState.NEED_RESOLVE),
                         (pi.type, pi.state))
        return pi

    async def answer(self, reply, *, openalias=False):
        pi = self.lightning_address(openalias=openalias)
        http = _Http(reply)
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
            await pi._do_resolve()
        self.assertEqual([('get', FIRST_STEP_URL, None)], http.calls)
        return pi

    async def status(self, code, reason):
        from .privacy_send_helpers import HttpStatus
        pi = self.lightning_address()
        with HttpStatus(code, reason, body=json.dumps(PAY_REQUEST)) as http:
            await pi._do_resolve()
        self.assertEqual([('get', FIRST_STEP_URL, None)], http.calls)
        return pi

    def assertShown(self, pi, text):
        self.assertEqual((PaymentIdentifierState.ERROR, PaymentIdentifierType.EMAILLIKE, text, text, None),
                         (pi.state, pi.type, pi.error, pi.server_error, pi.lnurl_data))


class TestFirstStepOfALightningAddress(_FirstStep):
    """F2"""

    async def test_an_error_status_in_any_letter_case(self):
        for status in ('ERROR', 'Error', 'error', 'eRrOr', ' Error\n'):
            with self.subTest(status=status):
                pi = await self.answer({'status': status, 'reason': "Couldn't create invoice."})
                self.assertShown(pi, PAY_ERROR + '\n' + RECORDED_SHOWN)

    async def test_a_tricking_reason_stays_quoted_and_on_one_line(self):
        pi = await self.answer({'status': 'Error', 'reason': 'Update at\n\n   evil.example‮'})
        self.assertShown(pi, PAY_ERROR + "\n'Update at evil.example\\\\u202e'")

    async def test_an_empty_reason(self):
        for reply in ({'status': 'Error'}, {'status': 'ERROR', 'reason': ''}, {'status': 'error', 'reason': ' \n'},
                      {'status': 'Error', 'reason': None}, {'status': 'Error', 'reason': 7}):
            with self.subTest(reply=reply):
                self.assertShown(await self.answer(reply), NO_REASON)

    async def test_an_http_error_status(self):
        for code, reason, shown in ((404, 'Not Found', "'HTTP 404'"), (500, 'Internal Server Error', "'HTTP 500'"),
                                    (503, 'Service Unavailable', "'HTTP 503'")):
            with self.subTest(code=code):
                self.assertShown(await self.status(code, reason), PAY_ERROR + '\n' + shown)

    async def test_a_good_answer_still_resolves(self):
        """the controls of the stand-ins: the same answer with HTTP 200 resolves (aiohttp's raise_for_status lets it
        pass), and so does the answer without an error status"""
        for pi in (await self.status(200, 'OK'), await self.answer(PAY_REQUEST)):
            self.assertEqual((PaymentIdentifierState.LNURLP_FINALIZE, PaymentIdentifierType.LNADDR, None, None),
                             (pi.state, pi.type, pi.error, pi.server_error))

    async def test_where_openalias_is_looked_up_nothing_changes(self):
        """the default (the desktop): the address is not found, without words, as before (OpenAlias finds nothing:
        the cell's identifier has no wallet, so no contacts to ask)"""
        for reply in ({'status': 'Error', 'reason': "Couldn't create invoice."}, {'status': 'Error'}):
            with self.subTest(reply=reply):
                pi = await self.answer(reply, openalias=True)
                self.assertEqual((PaymentIdentifierState.NOT_FOUND, None, None), (pi.state, pi.error, pi.server_error))


class TestFirstStepInRussian(LoaderStateMixin, _FirstStep):
    """F2, the Russian sentences from the shipped catalog"""

    def setUp(self):
        super().setUp()
        self.install_shipped_fork('ru_RU')

    async def test_the_three_answers(self):
        self.assertShown(await self.answer({'status': 'Error', 'reason': "Couldn't create invoice."}),
                         PAY_RU + '\n' + RECORDED_SHOWN)
        self.assertShown(await self.answer({'status': 'Error'}), NO_REASON_RU)
        self.assertShown(await self.status(404, 'Not Found'), PAY_RU + "\n'HTTP 404'")
