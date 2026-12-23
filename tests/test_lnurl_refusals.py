"""Platurum, track notice-place (BR-716): when a payment to a Lightning address or an LNURL comes to nothing, the person
reads it in their language, in sentences the catalog already has; the cause stays in the log for a developer.

Behaviour over the REAL transport (the servers and the gate of test_lnurl_redirects.py: raw HTTP on 127.0.0.1), but for what
a server cannot be made to do quickly: the timeout and the proxy's failure are raised by a stand-in of
Network.async_send_http_on_proxy, as aiohttp and util.make_aiohttp_session raise them.
- TestTheInvoice: the second request (PaymentIdentifier._do_finalize): an invoice for another amount, one that cannot be
  read, an HTTP error, a page instead of JSON, a closed port, a dropped connection, a timeout, the proxy's failure. The text
  in English and in Russian (the shipped catalog); no invoice to pay is left; the log names the cause, and for another amount
  it is the very line the emulator's S29 looks for (scenarios/s29.py, WRONG_AMOUNT_LOG).
- TestTheFirstRequest: the same of the first request of a bare LNURL (_do_resolve).
Expected values: literals by hand (the sentences and their translations as the catalog had them before the track).
"""
import asyncio
import re
from unittest import mock

import aiohttp

from electrum.lnurl import LNURL6Data
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType

from .i18n_fixtures import LoaderStateMixin
from .pay_parse_inputs import lnurl_of
from .test_lnurl_redirects import _Sites, pay_request
from .test_lnurl_success import ln_invoice

REFUSED = ("The recipient's invoice did not pass the checks, so nothing was paid.",
           'Счёт получателя не прошёл проверку, поэтому ничего не оплачено.')
NO_INVOICE = ("The recipient's server sent no invoice.", 'Сервер получателя не прислал счёт.')
HTTP_500 = ("The recipient's server answered with an error:\nHTTP 500", 'Сервер получателя ответил ошибкой:\nHTTP 500')
NOT_SENT = ('The request for an invoice could not be sent to the recipient.',
            'Не удалось отправить получателю запрос счёта.')
NO_ANSWER = ('The recipient did not answer the request for an invoice. Try again later.',
             'Получатель не ответил на запрос счёта. Попробуйте позже.')
LNURL_500 = ('The LNURL server answered with an error:\nHTTP 500', 'Сервер LNURL ответил ошибкой:\nHTTP 500')
NOT_UNDERSTOOD = ('127.0.0.1 gave an answer the wallet does not understand.',
                  'Сайт 127.0.0.1 прислал ответ, который кошелёк не понимает.')
NOT_CONNECTED = ('Could not connect: 127.0.0.1', 'Не удалось подключиться: 127.0.0.1')
SILENT = ('127.0.0.1 did not answer. Try again later.', '127.0.0.1 не ответил. Попробуйте позже.')
# contrib/platurum/emulator/scenarios/s29.py:69, copied by hand
S29_LOG = r"_do_finalize\(\) got error: Exception\('lnurl returned invoice with wrong amount'\)$"


class _Refusals(LoaderStateMixin, _Sites):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.dropping = await asyncio.start_server(lambda r, w: w.close(), '127.0.0.1', 0)
        closed = await asyncio.start_server(lambda r, w: w.close(), '127.0.0.1', 0)
        self.closed_port = closed.sockets[0].getsockname()[1]
        closed.close()
        await closed.wait_closed()

    async def asyncTearDown(self):
        self.dropping.close()
        await self.dropping.wait_closed()
        await super().asyncTearDown()

    def cases(self):
        """name -> (the URL asked, the exception of the stand-in or None)"""
        self.a.routes['/500'] = (500, {}, {'pr': ln_invoice()})
        self.a.routes['/page'] = (200, {}, b'<html>hello</html>')
        port = self.dropping.sockets[0].getsockname()[1]
        return {
            'http 500': (self.a.url('/500'), None), 'a page': (self.a.url('/page'), None),
            'closed port': (f'http://127.0.0.1:{self.closed_port}/x', None),
            'dropped': (f'http://127.0.0.1:{port}/x', None),
            'timeout': (self.a.url('/x'), asyncio.TimeoutError()),
            'proxy': (self.a.url('/x'), aiohttp.ClientError("proxy error: ProxyConnectionError(111, 'refused')")),
        }

    async def read(self, ask, expected: dict, cause: dict):
        for column, lang in enumerate((None, 'ru_RU')):
            if lang:
                self.install_shipped_fork(lang)
            for name, (url, raises) in self.cases().items():
                with self.subTest(case=name, lang=lang):
                    pi = await ask(url)
                    with self.assertLogs('electrum', 'INFO') as logs:
                        if raises is None:
                            await self.go(pi)
                        else:
                            with mock.patch.object(Network, 'async_send_http_on_proxy', side_effect=raises):
                                await self.go(pi)
                    self.assertEqual((PaymentIdentifierState.ERROR, expected[name][column], None),
                                     (pi.state, pi.error, pi.bolt11))
                    self.assertEqual(1, sum(cause[name] in r.getMessage() for r in logs.records), logs.output)


def pay_pi(callback) -> PaymentIdentifier:
    pi = PaymentIdentifier(None, 'pay@coffee.example')
    pi._type = PaymentIdentifierType.LNADDR
    pi.lnurl = 'https://coffee.example/.well-known/lnurlp/pay'
    pi.lnurl_data = LNURL6Data(callback_url=callback, max_sendable_sat=10_000, min_sendable_sat=1,
                               metadata_plaintext='', comment_allowed=0)
    pi.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
    return pi


class TestTheInvoice(_Refusals):

    @staticmethod
    async def go(pi):
        await pi._do_finalize(amount_sat=1000, can_show_success_action=True)

    async def test_the_request_fails(self):
        async def ask(url):
            return pay_pi(url)
        await self.read(ask, {'http 500': HTTP_500, 'a page': NO_INVOICE, 'closed port': NOT_SENT, 'dropped': NO_ANSWER,
                              'timeout': NO_ANSWER, 'proxy': NOT_SENT},
                        {'http 500': 'HTTP status 500', 'a page': 'Invalid response from LNURL server',
                         'closed port': 'Cannot connect to host', 'dropped': 'Server disconnected',
                         'timeout': 'did not reply in time', 'proxy': 'proxy error'})

    async def test_the_invoice_is_refused(self):
        self.a.routes['/other'] = (200, {}, {'pr': ln_invoice(amount_msat=15_000_000)})
        self.a.routes['/garbage'] = (200, {}, {'pr': 'lnbc1garbage'})
        for column, lang in enumerate((None, 'ru_RU')):
            if lang:
                self.install_shipped_fork(lang)
            for path in ('/other', '/garbage'):
                with self.subTest(path=path, lang=lang):
                    pi = pay_pi(self.a.url(path))
                    with self.assertLogs('electrum', 'ERROR') as logs:
                        await self.go(pi)
                    self.assertEqual((PaymentIdentifierState.ERROR, REFUSED[column], None),
                                     (pi.state, pi.error, pi.bolt11))
                    self.assertEqual(1, len(logs.records), logs.output)   # S29 counts one ERROR line of a refusal
                    self.assertEqual(path == '/other', bool(re.search(S29_LOG, logs.records[0].getMessage())), logs.output)


class TestTheFirstRequest(_Refusals):

    @staticmethod
    async def go(pi):
        await pi._do_resolve()

    async def test_the_request_fails(self):
        async def ask(url):
            return PaymentIdentifier(None, lnurl_of(url))
        await self.read(ask, {'http 500': LNURL_500, 'a page': NOT_UNDERSTOOD, 'closed port': NOT_CONNECTED,
                              'dropped': SILENT, 'timeout': SILENT, 'proxy': NOT_CONNECTED},
                        {'http 500': 'HTTP status 500', 'a page': 'Invalid response from LNURL server',
                         'closed port': 'Cannot connect to host', 'dropped': 'Server disconnected',
                         'timeout': 'did not reply in time', 'proxy': 'proxy error'})

    async def test_an_answer_that_is_no_request(self):
        for path, answer in (('/tag', {'tag': 'hostedChannelRequest'}), ('/no-metadata', {'tag': 'payRequest'}),
                             ('/no-amounts', dict(pay_request('https://pay.cb.example/cb'), minSendable='x'))):
            with self.subTest(path=path):
                self.a.routes[path] = (200, {}, answer)
                pi = PaymentIdentifier(None, lnurl_of(self.a.url(path)))
                await self.go(pi)
                self.assertEqual((PaymentIdentifierState.ERROR, NOT_UNDERSTOOD[0]), (pi.state, pi.error))

    async def test_a_link_that_is_not_https_asks_nobody(self):
        # no translated sentence says it yet: as before the track
        self.b.routes['/p'] = (200, {}, pay_request('https://pay.cb.example/cb'))
        pi = PaymentIdentifier(None, lnurl_of(self.b.local_url('/p')))
        await self.go(pi)
        self.assertEqual((PaymentIdentifierState.ERROR, 0, "This lnurl looks unsafe. It must use 'https://' or '.onion' "
                                                           "(found: http://loc...)"),
                         (pi.state, self.b.count('/p'), pi.error))
