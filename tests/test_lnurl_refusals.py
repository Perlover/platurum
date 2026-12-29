"""Platurum, track notice-place (BR-716): when a payment to a Lightning address or an LNURL comes to nothing, the person
reads it in their language, in sentences the catalog already has; the cause stays in the log for a developer.

Behaviour over the REAL transport (the servers and the gate of test_lnurl_redirects.py: raw HTTP on 127.0.0.1), but for what
a server cannot be made to do quickly: the timeout and the proxy's failure are raised by a stand-in of
Network.async_send_http_on_proxy, as aiohttp and util.make_aiohttp_session raise them.
- TestTheInvoice: the second request (PaymentIdentifier._do_finalize): an invoice for another amount, one that cannot be
  read, an HTTP error, a page instead of JSON, a closed port, a dropped connection, a timeout, the proxy's failure. The text
  in English and in Russian (the shipped catalog); no invoice to pay is left; the log names the cause, and for another amount
  it is the very line the emulator's S29 looks for (scenarios/s29.py, WRONG_AMOUNT_LOG). Every payment has a comment and a
  token in the address of its service: neither is in any line of the log, of any level.
- TestTheFirstRequest: the same of the first request of a bare LNURL (_do_resolve); a redirect to a host that is not there
  names that host; a `callback` that is no address.
  BR-720: a link or a `callback` without https, a damaged link, an answer that is too long.
- TestTheProxy (BR-720): the real refusal of a proxy, for a link, an invoice and a lightning address; TestTheLogin (BR-797): the
  same for a login to a site, where «nothing was sent» must be known, not guessed.
- In both: a proxy that hangs up in the middle of its greeting (a real one here), a host name that is too long.
Expected values: literals by hand (the sentences and their translations as the catalog had them before the track; those of
BR-720 as the coordinator approved them).
"""
import asyncio
import logging
import re
from types import SimpleNamespace
from unittest import mock

import aiohttp
from aiohttp_socks import ProxyConnectionError

from electrum import i18n
from electrum.lnurl import LNURL6Data
from electrum.lnurl_auth import request_login
from electrum.network import Network, ProxySettings
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType

from .i18n_fixtures import LoaderStateMixin
from .pay_parse_inputs import K1, lnurl_of, login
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
COULD_NOT_CONNECT = ('Could not connect: {}', 'Не удалось подключиться: {}')
PROXY = ('The proxy from the network settings does not answer, so the wallet could not connect. If you use Tor, check that '
         'it is running.',
         'Прокси из настроек сети не отвечает, поэтому кошелёк не смог подключиться. Если вы пользуетесь Tor, проверьте, что '
         'он запущен.')
NOT_SECURE = ('The connection to {} would not be secure (no https), so the wallet did not connect.',
              'Соединение с {} было бы незащищённым (без https), поэтому кошелёк не стал подключаться.')
DAMAGED = ('The address inside this link is damaged.', 'Адрес внутри этой ссылки повреждён.')
SILENT = ('127.0.0.1 did not answer. Try again later.', '127.0.0.1 не ответил. Попробуйте позже.')
GENERAL = ('The payment could not be made.', 'Не удалось выполнить платёж.')
COMMENT, TOKEN = 'coffee for Anna', 'k7Zq'
# contrib/platurum/emulator/scenarios/s29.py:69, copied by hand
S29_LOG = r"_do_finalize\(\) got error: Exception\('lnurl returned invoice with wrong amount'\)$"


def proxy_refusal() -> aiohttp.ClientError:
    """as util.make_aiohttp_session raises it when nothing listens at the proxy (TestTheProxy has the real one)"""
    e = aiohttp.ClientError("proxy error: ProxyConnectionError(111, 'refused')")
    e.__cause__ = ProxyConnectionError(111, 'refused')
    return e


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
            'proxy': (self.a.url('/x'), proxy_refusal()),
        }

    async def read(self, ask, expected: dict, cause: dict):
        for column, lang in enumerate((None, 'ru_RU')):
            if lang:
                self.install_shipped_fork(lang)
            for name, (url, raises) in self.cases().items():
                with self.subTest(case=name, lang=lang):
                    pi = await ask(url)
                    with self.assertLogs('electrum', 'DEBUG') as logs:
                        if raises is None:
                            await self.go(pi)
                        else:
                            with mock.patch.object(Network, 'async_send_http_on_proxy', side_effect=raises):
                                await self.go(pi)
                    self.assertEqual((PaymentIdentifierState.ERROR, expected[name][column], None),
                                     (pi.state, pi.error, pi.bolt11))
                    self.assertEqual(1, sum(cause[name] in r.getMessage() for r in logs.records
                                            if r.levelno >= logging.INFO), logs.output)
                    self.no_secret(logs)

    def no_secret(self, logs):
        said = '\n'.join(logs.output)
        self.assertEqual([], [x for x in (COMMENT, COMMENT.replace(' ', '+'), 'Anna', TOKEN) if x in said], said)

    async def hung_up(self, pi):
        """through a proxy that hangs up after the first bytes of its greeting"""
        async def handle(reader, writer):
            await reader.readexactly(3)
            writer.write(b'\x05\x00')
            await writer.drain()
            await reader.read(100)
            writer.close()
        server = await asyncio.start_server(handle, '127.0.0.1', 0)
        settings = ProxySettings()
        settings.enabled, settings.mode, settings.host = True, 'socks5', '127.0.0.1'
        settings.port = str(server.sockets[0].getsockname()[1])
        try:
            with mock.patch.object(Network, 'get_instance', return_value=SimpleNamespace(proxy=settings)):
                await self.go(pi)
        finally:
            server.close()


def pay_pi(callback) -> PaymentIdentifier:
    pi = PaymentIdentifier(None, 'pay@coffee.example')
    pi._type = PaymentIdentifierType.LNADDR
    pi.lnurl = 'https://coffee.example/.well-known/lnurlp/pay'
    pi.lnurl_data = LNURL6Data(callback_url=callback + '?token=' + TOKEN, max_sendable_sat=10_000, min_sendable_sat=1,
                               metadata_plaintext='', comment_allowed=100)
    pi.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
    return pi


class TestTheInvoice(_Refusals):

    @staticmethod
    async def go(pi):
        await pi._do_finalize(amount_sat=1000, comment=COMMENT, can_show_success_action=True)

    async def test_the_request_fails(self):
        async def ask(url):
            return pay_pi(url)
        await self.read(ask, {'http 500': HTTP_500, 'a page': NO_INVOICE, 'closed port': NOT_SENT, 'dropped': NO_ANSWER,
                              'timeout': NO_ANSWER, 'proxy': PROXY},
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
                    with self.assertLogs('electrum', 'DEBUG') as logs:
                        await self.go(pi)
                    self.no_secret(logs)
                    errors = [r for r in logs.records if r.levelno >= logging.ERROR]
                    self.assertEqual((PaymentIdentifierState.ERROR, REFUSED[column], None),
                                     (pi.state, pi.error, pi.bolt11))
                    self.assertEqual(1, len(errors), logs.output)   # S29 counts one ERROR line of a refusal
                    self.assertEqual(path == '/other', bool(re.search(S29_LOG, errors[0].getMessage())), logs.output)

    async def test_the_request_cannot_be_made(self):
        for column, lang in enumerate((None, 'ru_RU')):
            if lang:
                self.install_shipped_fork(lang)
            for name, url, go in (('proxy', self.a.url('/x'), self.hung_up),
                                  ('name', 'https://' + 'a' * 70 + '.example/x', self.go)):
                with self.subTest(case=name, lang=lang):
                    pi = pay_pi(url)
                    with self.assertLogs('electrum', 'DEBUG') as logs:
                        await go(pi)
                    self.assertEqual((PaymentIdentifierState.ERROR, GENERAL[column], None), (pi.state, pi.error, pi.bolt11))
                    self.no_secret(logs)


class TestTheFirstRequest(_Refusals):

    @staticmethod
    async def go(pi):
        await pi._do_resolve()

    async def test_the_request_fails(self):
        async def ask(url):
            return PaymentIdentifier(None, lnurl_of(url))
        await self.read(ask, {'http 500': LNURL_500, 'a page': NOT_UNDERSTOOD, 'closed port': NOT_CONNECTED,
                              'dropped': SILENT, 'timeout': SILENT, 'proxy': PROXY},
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

    async def test_a_callback_that_is_no_address(self):
        for column, lang in enumerate((None, 'ru_RU')):
            if lang:
                self.install_shipped_fork(lang)
            for i, callback in enumerate((None, 5, 'https://[bad')):
                with self.subTest(callback=callback, lang=lang):
                    self.a.routes[f'/c{i}'] = (200, {}, pay_request(callback))
                    pi = PaymentIdentifier(None, lnurl_of(self.a.url(f'/c{i}')))
                    with self.assertLogs('electrum', 'ERROR') as logs:
                        await self.go(pi)
                    self.assertEqual((PaymentIdentifierState.ERROR, NOT_UNDERSTOOD[column]), (pi.state, pi.error))
                    # the cause is only here: what Python says of the value
                    cause = ('TypeError(', 'AttributeError(', "ValueError('Invalid IPv6 URL')")[i]
                    self.assertEqual([True], [r.getMessage().startswith('_do_resolve() got error: ' + cause)
                                              for r in logs.records], logs.output)

    async def test_a_failure_of_our_own_is_not_the_services(self):
        for raises, said in ((OSError(24, 'Too many open files'), '[Errno 24] Too many open files'),
                             (RuntimeError('no loop'), 'no loop')):
            with self.subTest(raises=raises):
                pi = PaymentIdentifier(None, lnurl_of(self.a.url('/x')))
                with mock.patch.object(Network, 'async_send_http_on_proxy', side_effect=raises):
                    await self.go(pi)
                self.assertEqual((PaymentIdentifierState.ERROR, said), (pi.state, pi.error))

    async def test_nobody_was_asked(self):
        long = 'a' * 70 + '.example'
        for name, url, go, host in (('proxy', self.a.url('/x'), self.hung_up, '127.0.0.1'),
                                    ('name', f'https://{long}/x', self.go, long)):
            with self.subTest(case=name):
                pi = PaymentIdentifier(None, lnurl_of(url))
                await go(pi)
                self.assertEqual((PaymentIdentifierState.ERROR, f'Could not connect: {host}'), (pi.state, pi.error))

    async def test_a_redirect_to_a_host_that_is_not_there(self):
        self.a.routes['/r'] = (302, {'Location': f'https://localhost:{self.closed_port}/x'}, b'{}')
        pi = PaymentIdentifier(None, lnurl_of(self.a.url('/r')))   # the link's host is 127.0.0.1, and it did answer
        await self.go(pi)
        self.assertEqual((PaymentIdentifierState.ERROR, 'Could not connect: localhost', 1),
                         (pi.state, pi.error, self.a.count('/r')))

    async def test_a_redirect_to_what_is_no_web_address(self):
        """BR-797: the link is whole and its site answered; what it sent us on to is not: as any redirect that is not followed"""
        self.a.routes['/ftp'] = (302, {'Location': 'ftp://' + 'a' * 56 + '.onion/x'}, b'{}')
        await self.said(lambda: PaymentIdentifier(None, lnurl_of(self.a.url('/ftp'))), tuple(s.replace('500', '302') for s in LNURL_500),
                        cause='Invalid response from LNURL server')

    async def said(self, make_pi, expected, *, cause: str, raises=None):
        """the sentence in English and in Russian; the log keeps the cause, in one line"""
        for column, lang in enumerate(('en_UK', 'ru_RU')):
            self.install_shipped_fork(lang) if column else i18n.set_language(lang)
            with self.subTest(expected=expected[0], lang=lang):
                pi = make_pi()
                with self.assertLogs('electrum', 'INFO') as logs:
                    if raises is None:
                        await self.go(pi)
                    else:
                        with mock.patch.object(Network, 'async_send_http_on_proxy', side_effect=raises):
                            await self.go(pi)
                self.assertEqual((PaymentIdentifierState.ERROR, expected[column]), (pi.state, pi.error))
                self.assertEqual(1, sum(cause in r.getMessage() for r in logs.records), logs.output)

    @staticmethod
    def filled(sentence, host):
        return tuple(s.format(host) for s in sentence)

    async def test_a_link_that_is_not_https_asks_nobody(self):
        self.b.routes['/p'] = (200, {}, pay_request('https://pay.cb.example/cb'))
        await self.said(lambda: PaymentIdentifier(None, lnurl_of(self.b.local_url('/p'))), self.filled(NOT_SECURE, 'localhost'),
                        cause='This lnurl looks unsafe')
        self.assertEqual(0, self.b.count('/p'))

    async def test_an_address_of_the_service_that_is_not_https(self):
        for i, (callback, expected) in enumerate((
                ('http://pay.cb.example/cb', self.filled(NOT_SECURE, 'pay.cb.example')),   # its host, not the link's
                ('ftp://PAY.cb.example/cb', self.filled(NOT_SECURE, 'pay.cb.example')),
                ('http://xn--e1afmkfd.example/cb', self.filled(NOT_SECURE, 'xn--e1afmkfd.example')),
                ('http://пример.example/cb', self.filled(NOT_SECURE, 'xn--e1afmkfd.example')),
                ('http://pay_1.cb.example/cb', self.filled(NOT_SECURE, 'pay_1.cb.example')),
                ('http://[2001:db8::1]/cb', self.filled(NOT_SECURE, '2001:db8::1')),
                ('pay', NOT_UNDERSTOOD), ('http://', NOT_UNDERSTOOD),
                # no host name: words of whoever runs the service
                ('http://your wallet is out of date. write to help.example now', NOT_UNDERSTOOD),
                ('http://ваш кошелёк устарел. пишите на help.example/cb', NOT_UNDERSTOOD),
                ('http://pay\u202e.example/cb', NOT_UNDERSTOOD),
                ('http://[fe80::1%your wallet is out of date]/cb', NOT_UNDERSTOOD),
                (f'http://{"a" * 300}.example/cb', NOT_UNDERSTOOD))):
            self.a.routes[f'/cb{i}'] = (200, {}, pay_request(callback))
            await self.said(lambda: PaymentIdentifier(None, lnurl_of(self.a.url(f'/cb{i}'))), expected,
                            cause='This lnurl callback_url looks unsafe')

    async def test_a_damaged_address_in_the_link(self):
        for url in ('pay', 'https:///x'):
            with mock.patch.object(Network, 'async_send_http_on_proxy', side_effect=aiohttp.InvalidURL(url)):
                await self.said(lambda: PaymentIdentifier(None, lnurl_of(url)), DAMAGED, cause='LNURLError(')
        await self.said(lambda: PaymentIdentifier(None, lnurl_of('https://pay.example/x')), DAMAGED,
                        cause='Invalid LNURL url', raises=aiohttp.InvalidURL('x'))

    async def test_an_onion_link_that_is_no_web_address(self):
        """BR-797: the gate lets any scheme of a .onion host pass; the real aiohttp refuses it, nobody is asked"""
        await self.said(lambda: PaymentIdentifier(None, lnurl_of('ftp://' + 'a' * 56 + '.onion/x')), DAMAGED,
                        cause='Invalid LNURL url')

    async def test_free_text_for_a_host_in_the_link(self):
        """the words come from the QR code. Whatever became of the request, they are not in our sentence"""
        words = 'your wallet is out of date. write to help.example now'
        for url, raises, cause in (
                (f'http://{words}/x', None, 'This lnurl looks unsafe'),
                (f'https://{words}/x', aiohttp.ClientError('x'), 'LNURLError('),
                (f'https://{words}/x', asyncio.TimeoutError(), 'LNURLError('),
                (f'https://{words}/x', UnicodeError('x'), "UnicodeError('x')")):
            with self.subTest(url=url[:8], raises=raises):
                await self.said(lambda: PaymentIdentifier(None, lnurl_of(url)), DAMAGED, cause=cause, raises=raises)

    def test_free_text_for_a_host_in_a_login_link(self):
        """nobody is asked for a login link: the sentence is there at once"""
        said = [PaymentIdentifier(None, lnurl_of(f'https://{host}/x?tag=login&k1={K1}')) for host in (
            'your wallet is out of date. write to help.example now', 'site.example')]
        self.assertEqual([PaymentIdentifierType.LNURLAUTH] * 2, [pi.type for pi in said])
        self.assertEqual([DAMAGED[0], login('site.example')], [pi.get_error() for pi in said])

    async def test_a_host_that_can_be_named_when_nobody_is_there(self):
        onion = 'a' * 56 + '.onion'
        for url, host in ((f'http://{onion}/x', onion), ('https://пример.example/x', 'xn--e1afmkfd.example')):
            await self.said(lambda: PaymentIdentifier(None, lnurl_of(url)), self.filled(COULD_NOT_CONNECT, host),
                            cause='LNURLError(', raises=aiohttp.ClientError('x'))
        # the service sends the wallet on to an address that is no host name: the link's own is named
        elsewhere = aiohttp.ClientConnectorError(
            SimpleNamespace(host='your wallet is out of date', port=443, ssl=True, is_ssl=True), OSError(111, 'refused'))
        await self.said(lambda: PaymentIdentifier(None, lnurl_of(self.a.url('/x'))), NOT_CONNECTED, cause='LNURLError(',
                        raises=elsewhere)

    async def test_an_answer_that_is_too_long(self):
        """the real reader of the answer: it was there, so not «did not answer»"""
        self.a.routes['/long'] = (200, {}, b'[' + b' ' * 1_000_000 + b']')
        self.a.routes['/fits'] = (200, {}, b'[' + b' ' * 999_998 + b']')
        await self.said(lambda: PaymentIdentifier(None, lnurl_of(self.a.url('/long'))), NOT_UNDERSTOOD,
                        cause='HTTP response body exceeds 1000000 bytes')
        await self.said(lambda: PaymentIdentifier(None, lnurl_of(self.a.url('/fits'))), NOT_UNDERSTOOD,
                        cause='Invalid response from LNURL server')
        i18n.set_language('en_UK')
        pi = pay_pi(self.a.url('/long'))
        await pi._do_finalize(amount_sat=1000)
        self.assertEqual((PaymentIdentifierState.ERROR, NO_INVOICE[0]), (pi.state, pi.error))


class TestTheProxy(_Refusals):
    """the real transport through a proxy: nothing listens at its port (Tor is not running), or it answers that the host cannot
    be reached"""

    async def through(self, port, act):
        settings = ProxySettings()
        settings.enabled, settings.mode, settings.host, settings.port = True, 'socks5', '127.0.0.1', str(port)
        with mock.patch.object(Network, 'get_instance', return_value=SimpleNamespace(proxy=settings)):
            await act

    async def test_nothing_listens(self):
        for column, lang in enumerate((None, 'ru_RU')):
            if lang:
                self.install_shipped_fork(lang)
            link = PaymentIdentifier(None, lnurl_of('https://coffee.example/x'))
            await self.through(self.closed_port, link._do_resolve())
            invoice = pay_pi('https://coffee.example/cb')
            await self.through(self.closed_port, invoice._do_finalize(amount_sat=1000))
            address = PaymentIdentifier(None, 'pay@coffee.example', openalias=False)
            await self.through(self.closed_port, address._do_resolve())
            with self.subTest(lang=lang):
                self.assertEqual([(PaymentIdentifierState.ERROR, PROXY[column])] * 3,
                                 [(pi.state, pi.error) for pi in (link, invoice, address)])
                self.assertEqual(PROXY[column], address.server_error)   # what the page shows for an address

    async def test_a_proxy_that_answers(self):
        async def refuse(reader, writer):
            await reader.readexactly(3)
            writer.write(b'\x05\x00')
            await reader.read(100)
            writer.write(b'\x05\x04\x00\x01\x00\x00\x00\x00\x00\x00')   # host unreachable
            await writer.drain()
            writer.close()
        server = await asyncio.start_server(refuse, '127.0.0.1', 0)
        port = server.sockets[0].getsockname()[1]
        try:
            link = PaymentIdentifier(None, lnurl_of('https://coffee.example/x'))
            await self.through(port, link._do_resolve())
            address = PaymentIdentifier(None, 'pay@coffee.example', openalias=False)
            await self.through(port, address._do_resolve())
        finally:
            server.close()
        self.assertEqual((PaymentIdentifierState.ERROR, 'Could not connect: coffee.example'), (link.state, link.error))
        self.assertEqual((PaymentIdentifierState.NOT_FOUND, None), (address.state, address.server_error))


class TestTheLogin(TestTheProxy):
    """BR-797: «nothing was sent» only when that is known. The sentence is what the login window shows"""
    test_nothing_listens = test_a_proxy_that_answers = None   # (cells of the base class)
    URL = 'https://site.example/login?tag=login&k1=' + K1 + '&sig=00&key=02'
    NOTHING_SENT = ('The wallet could not log in. Nothing was sent to site.example.',
                    'Кошелёк не смог войти. На сайт site.example ничего не отправлено.')
    NO_ANSWER = ('No answer from site.example. The wallet cannot tell whether the login went through.',
                 'Сайт site.example не ответил. Кошелёк не может узнать, выполнен ли вход.')

    async def window(self, port, url=URL):
        """the text of the window after the real request through the proxy at `port`"""
        from electrum.gui.qml.qelnurlauth import QELnurlAuth
        answer = []
        window = SimpleNamespace(DONE='done', FAILED='failed', _domain='site.example', _set_state=lambda *a: answer.append(a))

        async def ask():
            kind, text = await request_login(url)
            QELnurlAuth._on_answered(window, kind, text or '')
        await self.through(port, ask())
        return answer

    async def test_nothing_was_sent(self):
        for column, lang in enumerate((None, 'ru_RU')):
            if lang:
                self.install_shipped_fork(lang)
            with self.subTest(lang=lang):
                self.assertEqual([('failed', self.NOTHING_SENT[column])], await self.window(self.closed_port))

    async def proxy(self, reply):
        """a proxy at a port of its own; `reply(reader, writer)` after its greeting"""
        async def handle(reader, writer):
            try:
                await reader.readexactly(3)
                writer.write(b'\x05\x00')
                await reply(reader, writer)
            finally:
                writer.close()
        server = await asyncio.start_server(handle, '127.0.0.1', 0)
        self.addCleanup(server.close)
        return server, server.sockets[0].getsockname()[1]

    async def test_a_proxy_that_cannot_reach_the_site(self):
        async def reply(reader, writer):
            await reader.read(100)
            writer.write(b'\x05\x04\x00\x01\x00\x00\x00\x00\x00\x00')
            await writer.drain()
        _server, port = await self.proxy(reply)
        self.assertEqual([('failed', self.NO_ANSWER[0])], await self.window(port))

    async def test_tor_goes_away_after_the_request(self):
        """the login reached the site, the connection is dropped, and nothing listens any more when aiohttp asks again"""
        got = []

        async def reply(reader, writer):
            await reader.read(100)
            writer.write(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
            got.append(await reader.readuntil(b'\r\n\r\n'))
            server.close()
        server, port = await self.proxy(reply)
        said = await self.window(port, url=self.URL.replace('https://', 'http://'))
        self.assertEqual([1, True], [len(got), b'sig=00' in got[0]])
        self.assertEqual([('failed', self.NO_ANSWER[0])], said)
