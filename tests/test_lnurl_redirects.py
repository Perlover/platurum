"""Platurum, track lnurl-safety (BR-589, plan v2 D1/D2a/D2b + check-2 E4, E5, N9, N10, N13): where the wallet connects
when an LNURL server answers with a redirect.

Behaviour over the REAL transport: lnurl / lnurl_auth -> Network.async_send_http_on_proxy -> aiohttp, against raw
HTTP/1.1 servers on 127.0.0.1 in this process (no other network, no proxy: Network.get_instance -> None) that count every
request they receive, per path. The LNURL gate (lnurl._is_url_safe_enough_for_lnurl: https, or a .onion host) is wrapped:
`http://127.0.0.1:<port>` passes (these servers speak no TLS), anything else goes to the REAL gate — so
`http://localhost:<port>` is a real «plain http» target, refused by it, and its server proves that nothing was asked.
A redirect's own body is an answer that WOULD be accepted, so reading it as an answer shows in the result.

- TestTheSharedFunction (R6, R7, reviews A-F1 = B-F1, B-F2): allow_redirects=False refuses every 3xx before
  `on_finish`, on get and both posts, and passes a 400 to `on_finish` as before; the default still follows as before, on
  get and on both posts, and still returns the body of a 3xx it does not follow.
- TestTheRefusalText (review A-F3): the refusal's str() and repr() carry the status, never the Location.
- TestTheFirstStep (R0, R1, R4): the first request follows a redirect hop by hop, each target gated, at most 3 hops;
  a Lightning address's refused redirect is shown with the status of its last answer.
- TestCallbacksAndLogin (R0, R2, R3, R5): never follow.
- TestRedirectTarget (R8): the pure rule, no network.
Expected values: literals by hand (the sentences of electrum/lnurl.py and payment_identifier.py, counts, URLs).
"""
import asyncio
import json
import logging
import urllib.parse
from unittest import mock

import aiohttp

from electrum import lnurl
from electrum.lnurl import (request_lnurl, try_resolve_lnurlpay, request_lnurl_withdraw_callback, LNURLError,
                            LNURLServerError, LNURL6Data, _redirect_target)
from electrum.lnurl_auth import request_login
from electrum.network import Network, HttpRedirectNotFollowed
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType

from . import ElectrumTestCase
from .pay_parse_inputs import lnurl_of
from .test_lnurl_success import ln_invoice

K1 = '5a' * 32
INVALID = 'Invalid response from LNURL server'
LNURL_SERVER_ERROR = 'The LNURL server answered with an error:'
RECIPIENT_ERROR = "The recipient's server answered with an error:"
FOLLOWED = (301, 302, 303, 307, 308)


def pay_request(callback):
    return {'tag': 'payRequest', 'callback': callback, 'minSendable': 1000, 'maxSendable': 10_000_000,
            'metadata': '[["text/plain","coffee"]]'}


class Site:
    """a made-up HTTP/1.1 server on 127.0.0.1: `routes` maps a path (without the query) to (status, headers, body);
    a path without a route answers 404. `hits` counts the requests per path; `methods` records (method, path)"""

    def __init__(self):
        self.routes = {}
        self.hits = {}
        self.methods = []
        self.server = None
        self.port = None

    async def start(self):
        self.server = await asyncio.start_server(self._handle, '127.0.0.1', 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    def url(self, path):
        return f'http://127.0.0.1:{self.port}{path}'

    def local_url(self, path):
        """the same server named `localhost` over plain http: a target the REAL gate refuses"""
        return f'http://localhost:{self.port}{path}'

    def count(self, path):
        return self.hits.get(path, 0)

    async def _handle(self, reader, writer):
        try:
            head = await reader.readuntil(b'\r\n\r\n')
            lines = head.decode('latin-1').split('\r\n')
            method, target, _version = lines[0].split(' ', 2)
            length = 0
            for line in lines[1:]:
                if line.lower().startswith('content-length:'):
                    length = int(line.split(':', 1)[1])
            if length:
                await reader.readexactly(length)
            path = urllib.parse.urlsplit(target).path
            self.hits[path] = self.hits.get(path, 0) + 1
            self.methods.append((method, path))
            status, headers, body = self.routes.get(path, (404, {}, b'{}'))
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            out = f'HTTP/1.1 {status} X\r\nContent-Type: application/json\r\nConnection: close\r\n'
            for k, v in headers.items():
                out += f'{k}: {v}\r\n'
            out += f'Content-Length: {len(body)}\r\n\r\n'
            writer.write(out.encode('latin-1') + body)
            await writer.drain()
        finally:
            writer.close()


_REAL_GATE = lnurl._is_url_safe_enough_for_lnurl


def _gate(url):
    """http://127.0.0.1:<port> passes (the servers here have no TLS); everything else: the real gate"""
    if urllib.parse.urlsplit(url).hostname == '127.0.0.1':
        return True
    return _REAL_GATE(url)


class _Sites(ElectrumTestCase):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.a, self.b, self.c = Site(), Site(), Site()
        for s in (self.a, self.b, self.c):
            await s.start()
        for p in (mock.patch.object(Network, 'get_instance', return_value=None),
                  mock.patch.object(lnurl, '_is_url_safe_enough_for_lnurl', new=_gate)):
            p.start()
            self.addCleanup(p.stop)

    async def asyncTearDown(self):
        for s in (self.a, self.b, self.c):
            await s.stop()
        await super().asyncTearDown()

    def counts(self, *pairs):
        return tuple(site.count(path) for site, path in pairs)


class TestTheSharedFunction(_Sites):
    """R6, R7, check N4: the opt-out and the default of Network.async_send_http_on_proxy"""

    async def test_false_refuses_every_3xx_before_on_finish(self):
        # R6 + N4: get, post with a body, post with json; the target is never asked, on_finish never called
        self.b.routes['/t'] = (200, {}, b'"target"')
        seen = []

        async def on_finish(resp):
            seen.append(resp.status)
            return await resp.text()
        results = {}
        for status in (300, 301, 302, 303, 304, 305, 306, 307, 308, 399):
            # (a 304 carries no body by HTTP; aiohttp refuses one)
            self.a.routes[f'/r{status}'] = (status, {'Location': self.b.url('/t')},
                                            b'' if status == 304 else b'"body of a"')
            for form, kwargs in (('get', dict(method='get')), ('post-body', dict(method='post', body=b'x=1')),
                                 ('post-json', dict(method='post', json={'x': 1}))):
                method = kwargs.pop('method')
                try:
                    await Network.async_send_http_on_proxy(method, self.a.url(f'/r{status}'), on_finish=on_finish,
                                                           allow_redirects=False, **kwargs)
                    results[(status, form)] = 'returned'
                except HttpRedirectNotFollowed as e:
                    results[(status, form)] = (e.status, e.location)
        expected = {(status, form): (status, self.b.url('/t'))
                    for status in (300, 301, 302, 303, 304, 305, 306, 307, 308, 399)
                    for form in ('get', 'post-body', 'post-json')}
        self.assertEqual((expected, [], 0, [('GET', '/r302'), ('POST', '/r302'), ('POST', '/r302')]),
                         (results, seen, self.b.count('/t'), [m for m in self.a.methods if m[1] == '/r302']))

    async def test_false_takes_a_200_as_before(self):
        self.a.routes['/ok'] = (200, {}, b'"fine"')
        got = await Network.async_send_http_on_proxy('get', self.a.url('/ok'), allow_redirects=False)
        self.assertEqual((b'"fine"', 1), (got, self.a.count('/ok')))  # upstream #11396: bytes

    async def test_false_passes_a_400_to_on_finish(self):
        # review B-F2, the range's upper bound: a 400 is not a redirect, even with a Location; on get and both posts it
        # reaches `on_finish` as before — an own `on_finish` gets it and its value is returned, the default one raises
        # aiohttp's ClientResponseError (raise_for_status), which _request_lnurl and callback_lnurl read as today
        self.b.routes['/t'] = (200, {}, b'"target"')
        self.a.routes['/400'] = (400, {'Location': self.b.url('/t')}, b'"body of 400"')
        seen = []

        async def own_on_finish(resp):
            seen.append(resp.status)
            return await resp.text()

        async def ask(method, on_finish, **kwargs):
            try:
                return 'returned', await Network.async_send_http_on_proxy(
                    method, self.a.url('/400'), on_finish=on_finish, allow_redirects=False, **kwargs)
            except (aiohttp.ClientResponseError, HttpRedirectNotFollowed) as e:
                return type(e), e.status
        got = {}
        for form, method, kwargs in (('get', 'get', {}), ('post-body', 'post', dict(body=b'x=1')),
                                     ('post-json', 'post', dict(json={'x': 1}))):
            got[(form, 'own')] = await ask(method, own_on_finish, **kwargs)
            got[(form, 'default')] = await ask(method, None, **kwargs)
        own, default = ('returned', '"body of 400"'), (aiohttp.ClientResponseError, 400)
        self.assertEqual(({('get', 'own'): own, ('get', 'default'): default, ('post-body', 'own'): own,
                           ('post-body', 'default'): default, ('post-json', 'own'): own,
                           ('post-json', 'default'): default}, [400, 400, 400], 6, 0),
                         (got, seen, self.a.count('/400'), self.b.count('/t')))

    async def test_the_default_as_today(self):
        # R7 + check E2: a 302 is followed (A 1, B 1); a 300 with a Location and a 302 without one are not followed by
        # aiohttp, and their body is returned as before — no exception
        self.b.routes['/t'] = (200, {}, b'"target"')
        self.a.routes['/302'] = (302, {'Location': self.b.url('/t')}, b'"body of a"')
        self.a.routes['/300'] = (300, {'Location': self.b.url('/t')}, b'"body of 300"')
        self.a.routes['/302-bare'] = (302, {}, b'"body of a bare 302"')
        got = {
            '302': await Network.async_send_http_on_proxy('get', self.a.url('/302')),
            '300': await Network.async_send_http_on_proxy('get', self.a.url('/300')),
            '302-bare': await Network.async_send_http_on_proxy('get', self.a.url('/302-bare')),
        }
        # upstream #11396: the default reader returns the (capped) body as bytes
        self.assertEqual(({'302': b'"target"', '300': b'"body of 300"', '302-bare': b'"body of a bare 302"'}, (1, 1, 1, 1)),
                         (got, self.counts((self.a, '/302'), (self.a, '/300'), (self.a, '/302-bare'), (self.b, '/t'))))

    async def test_the_default_as_today_on_post(self):
        # review A-F1 = B-F1 (brief item 1, plan v2 I3): the default callers that post — swaps and jade with json,
        # digitalbitbox with a body — are followed on both post branches by aiohttp's own rule (ClientSession._request):
        # a 301, 302 or 303 is asked again as a GET, a 307 or 308 keeps the POST; the target's body is returned
        self.b.routes['/t'] = (200, {}, b'"target"')
        got = {}
        for status in FOLLOWED:
            self.a.routes[f'/s{status}'] = (status, {'Location': self.b.url('/t')}, b'"body of a"')
            for form, kwargs in (('json', dict(json={'x': 1})), ('body', dict(body=b'x=1'))):
                before = len(self.b.methods)
                answer = await Network.async_send_http_on_proxy('post', self.a.url(f'/s{status}'), **kwargs)
                got[(status, form)] = (answer, self.b.methods[before:])
        as_get, as_post = (b'"target"', [('GET', '/t')]), (b'"target"', [('POST', '/t')])  # upstream #11396: bytes
        self.assertEqual({(301, 'json'): as_get, (301, 'body'): as_get, (302, 'json'): as_get, (302, 'body'): as_get,
                          (303, 'json'): as_get, (303, 'body'): as_get, (307, 'json'): as_post, (307, 'body'): as_post,
                          (308, 'json'): as_post, (308, 'body'): as_post}, got)


class TestTheRefusalText(ElectrumTestCase):
    """review A-F3: HttpRedirectNotFollowed keeps the Location for its caller, but neither its str() nor its repr()
    carries it (it may hold a secret path or k1) — only the status"""

    def test_str_and_repr_carry_the_status_only(self):
        location = 'https://secret.example/w?k1=abc'
        e = HttpRedirectNotFollowed(302, location)
        got = {name: ('secret.example' in text, 'k1' in text, '302' in text)
               for name, text in (('str', str(e)), ('repr', repr(e)))}
        self.assertEqual(({'str': (False, False, True), 'repr': (False, False, True)}, location), (got, e.location))


class TestTheFirstStep(_Sites):
    """R0, R1, R4: _request_lnurl follows a redirect hop by hop, each target gated, at most 3 hops"""

    async def resolve(self, url):
        """the real resolve of a bech32 LNURL of `url`: (type, state, error)"""
        pi = PaymentIdentifier(None, lnurl_of(url))
        await pi._do_resolve()
        return pi.type, pi.state, pi.error

    async def test_r0_a_200_resolves_with_one_request(self):
        self.a.routes['/p'] = (200, {}, pay_request(self.a.url('/cb')))
        got = await self.resolve(self.a.url('/p'))
        self.assertEqual(((PaymentIdentifierType.LNURLP, PaymentIdentifierState.LNURLP_FINALIZE, None), 1),
                         (got, self.a.count('/p')))

    async def test_r1a_a_gated_hop_is_followed(self):
        for status in FOLLOWED:
            with self.subTest(status=status):
                self.a.routes[f'/p{status}'] = (status, {'Location': self.b.url(f'/q{status}')}, b'{}')
                self.b.routes[f'/q{status}'] = (200, {}, pay_request(self.b.url('/cb')))
                got = await self.resolve(self.a.url(f'/p{status}'))
                self.assertEqual(((PaymentIdentifierType.LNURLP, PaymentIdentifierState.LNURLP_FINALIZE, None), (1, 1),
                                  [('GET', f'/q{status}')]),
                                 (got, self.counts((self.a, f'/p{status}'), (self.b, f'/q{status}')),
                                  [m for m in self.b.methods if m[1] == f'/q{status}']))

    async def test_r1b_https_to_plain_http_is_refused_before_asking(self):
        # the redirect's own body is a pay request that would be accepted
        self.a.routes['/p'] = (301, {'Location': self.b.local_url('/q')}, pay_request(self.a.url('/cb')))
        self.b.routes['/q'] = (200, {}, pay_request(self.b.url('/cb')))
        got = await self.resolve(self.a.url('/p'))
        self.assertEqual(((PaymentIdentifierType.LNURL, PaymentIdentifierState.ERROR,
                           LNURL_SERVER_ERROR + '\nHTTP 301'), (1, 0)),
                         (got, self.counts((self.a, '/p'), (self.b, '/q'))))

    async def test_r1c_three_hops_resolve(self):
        # relative Locations, resolved against the URL of each hop
        self.a.routes['/r0'] = (302, {'Location': '/r1'}, b'{}')
        self.a.routes['/r1'] = (307, {'Location': 'r2'}, b'{}')
        self.a.routes['/r2'] = (308, {'Location': self.a.url('/r3')}, b'{}')
        self.a.routes['/r3'] = (200, {}, pay_request(self.a.url('/cb')))
        got = await self.resolve(self.a.url('/r0'))
        self.assertEqual(((PaymentIdentifierType.LNURLP, PaymentIdentifierState.LNURLP_FINALIZE, None), (1, 1, 1, 1)),
                         (got, self.counts(*((self.a, f'/r{i}') for i in range(4)))))

    async def test_r1d_a_fourth_hop_is_refused_before_asking(self):
        for i in range(4):
            self.a.routes[f'/r{i}'] = (302, {'Location': f'/r{i + 1}'}, pay_request(self.a.url('/cb')))
        self.a.routes['/r4'] = (200, {}, pay_request(self.a.url('/cb')))
        got = await self.resolve(self.a.url('/r0'))
        self.assertEqual(((PaymentIdentifierType.LNURL, PaymentIdentifierState.ERROR,
                           LNURL_SERVER_ERROR + '\nHTTP 302'), (1, 1, 1, 1, 0)),
                         (got, self.counts(*((self.a, f'/r{i}') for i in range(5)))))

    async def test_r1e_a_3xx_that_is_not_a_redirect_is_not_an_answer(self):
        # a status aiohttp itself would not follow, and a redirect without a Location: refused, the target not asked
        self.b.routes['/q'] = (200, {}, pay_request(self.b.url('/cb')))
        cases = {'/300': (300, {'Location': self.b.url('/q')}), '/304': (304, {'Location': self.b.url('/q')}),
                 '/305': (305, {'Location': self.b.url('/q')}), '/306': (306, {'Location': self.b.url('/q')}),
                 '/302-bare': (302, {})}
        got = {}
        for path, (status, headers) in cases.items():
            body = b'' if status == 304 else pay_request(self.a.url('/cb'))
            self.a.routes[path] = (status, headers, body)
            got[path] = await self.resolve(self.a.url(path))
        refused = {path: (PaymentIdentifierType.LNURL, PaymentIdentifierState.ERROR, f'{LNURL_SERVER_ERROR}\nHTTP {path[1:4]}')
                   for path in cases}
        self.assertEqual((refused, 0), (got, self.b.count('/q')))

    async def test_r1f_every_hop_is_gated_and_resolved_against_itself(self):
        # check-2 E4: A -> B (absolute) -> B/c (relative: on B, not on A) -> plain http (refused at hop 3)
        self.a.routes['/a'] = (302, {'Location': self.b.url('/b')}, b'{}')
        self.b.routes['/b'] = (302, {'Location': '/c'}, b'{}')
        self.b.routes['/c'] = (302, {'Location': self.c.local_url('/d')}, pay_request(self.b.url('/cb')))
        self.a.routes['/c'] = (200, {}, pay_request(self.a.url('/cb')))
        self.c.routes['/d'] = (200, {}, pay_request(self.c.url('/cb')))
        got = await self.resolve(self.a.url('/a'))
        self.assertEqual(((PaymentIdentifierType.LNURL, PaymentIdentifierState.ERROR,
                           LNURL_SERVER_ERROR + '\nHTTP 302'), (1, 1, 1, 0, 0)),
                         (got, self.counts((self.a, '/a'), (self.b, '/b'), (self.b, '/c'), (self.a, '/c'),
                                           (self.c, '/d'))))

    async def test_r1_the_log_names_no_url(self):
        # check-2 N11: the loop logs the status and the hop, never a URL
        self.a.routes['/secret-path'] = (302, {'Location': '/other-secret'}, b'{}')
        self.a.routes['/other-secret'] = (301, {'Location': self.b.local_url('/third-secret')}, b'{}')
        records = []

        class _Capture(logging.Handler):
            def emit(self, record):
                records.append((record.name, record.getMessage()))
        handler = _Capture(level=logging.DEBUG)
        logger = logging.getLogger(lnurl._logger.name)
        old_level = logger.level
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        try:
            with self.assertRaises(LNURLError):
                await request_lnurl(self.a.url('/secret-path'))
        finally:
            logger.removeHandler(handler)
            logger.setLevel(old_level)
        self.assertEqual([(lnurl._logger.name, 'redirect 302 at hop 0: followed'),
                          (lnurl._logger.name, 'redirect 301 at hop 1: refused')], records)

    async def test_r4a_a_lightning_address_hop_is_followed(self):
        # check-2 N13: A 1, B 1
        self.a.routes['/.well-known/lnurlp/pay'] = (301, {'Location': self.b.url('/lnurlp/pay')}, b'{}')
        self.b.routes['/lnurlp/pay'] = (200, {}, pay_request('https://pay.cb.example/cb'))
        got = await try_resolve_lnurlpay(self.a.url('/.well-known/lnurlp/pay'), server_errors=True)
        self.assertEqual((LNURL6Data(callback_url='https://pay.cb.example/cb', max_sendable_sat=10_000, min_sendable_sat=1,
                                     metadata_plaintext='coffee', comment_allowed=0), (1, 1)),
                         (got, self.counts((self.a, '/.well-known/lnurlp/pay'), (self.b, '/lnurlp/pay'))))

    async def test_r4b_a_refused_hop_shows_the_status_of_the_last_answer(self):
        # one hop refused (301), and two hops: 302 followed, then 301 refused -> 'HTTP 301' (check-2 N10)
        self.a.routes['/one'] = (301, {'Location': self.b.local_url('/q')}, pay_request(self.a.url('/cb')))
        self.a.routes['/two'] = (302, {'Location': self.b.url('/hop')}, b'{}')
        self.b.routes['/hop'] = (301, {'Location': self.c.local_url('/q')}, b'{}')
        self.b.routes['/q'] = (200, {}, pay_request(self.b.url('/cb')))
        self.c.routes['/q'] = (200, {}, pay_request(self.c.url('/cb')))
        shown = {}
        for path in ('/one', '/two'):
            try:
                await try_resolve_lnurlpay(self.a.url(path), server_errors=True)
                shown[path] = 'resolved'
            except LNURLServerError as e:
                shown[path] = PaymentIdentifier._first_step_error(e.reason)
        self.assertEqual(({'/one': RECIPIENT_ERROR + "\n'HTTP 301'", '/two': RECIPIENT_ERROR + "\n'HTTP 301'"}, (0, 0, 1)),
                         (shown, self.counts((self.b, '/q'), (self.c, '/q'), (self.b, '/hop'))))

    async def test_r4d_without_server_errors_a_refused_hop_is_none(self):
        # check-2 N10: the desktop path (OpenAlias looked up next) gets None, never an error
        self.a.routes['/p'] = (302, {'Location': self.b.local_url('/q')}, pay_request(self.a.url('/cb')))
        got = await try_resolve_lnurlpay(self.a.url('/p'), server_errors=False)
        self.assertEqual((None, 0), (got, self.b.count('/q')))

    async def test_r4c_the_session_is_asked_not_to_follow(self):
        # check E1: through the REAL shared function, the session of a Lightning address's first request
        from .privacy_send_helpers import HttpStatus
        with HttpStatus(200, 'OK', body=json.dumps(pay_request('https://pay.cb.example/cb'))) as http:
            got = await try_resolve_lnurlpay('https://coffee.example/.well-known/lnurlp/pay', server_errors=True)
        self.assertEqual(('https://pay.cb.example/cb', [False]), (got.callback_url, http.allow_redirects))


class TestCallbacksAndLogin(_Sites):
    """R0, R2, R3, R5 (plan v2 D2a): the callbacks and the login never follow a redirect, even to a gated target"""

    async def pay_pi(self, callback):
        self.a.routes['/p'] = (200, {}, pay_request(callback))
        pi = PaymentIdentifier(None, lnurl_of(self.a.url('/p')))
        await pi._do_resolve()
        assert pi.state == PaymentIdentifierState.LNURLP_FINALIZE, pi.error
        return pi

    async def test_r0_the_callbacks_and_the_login_on_a_200(self):
        invoice = ln_invoice(amount_msat=5_000_000)
        self.a.routes['/cb'] = (200, {}, {'pr': invoice})
        pi = await self.pay_pi(self.a.url('/cb'))
        await pi._do_finalize(amount_sat=5000)
        self.a.routes['/wcb'] = (200, {}, {'status': 'OK'})
        withdrawn = await request_lnurl_withdraw_callback(self.a.url('/wcb'), K1, 'lnbc1x')
        self.a.routes['/l'] = (200, {}, {'status': 'OK'})
        login = await request_login(self.a.url(f'/l?tag=login&k1={K1}'))
        self.assertEqual((PaymentIdentifierState.AVAILABLE, None, None, ('ok', None), 1, 1, 1),
                         (pi.state, pi.error, withdrawn, login, self.a.count('/cb'), self.a.count('/wcb'),
                          self.a.count('/l')))

    async def test_r2_the_pay_callback(self):
        invoice = ln_invoice(amount_msat=5_000_000)
        self.b.routes['/t'] = (200, {}, {'pr': invoice})
        got = {}
        for status in FOLLOWED + (300,):
            self.a.routes[f'/cb{status}'] = (status, {'Location': self.b.url('/t')}, {'pr': invoice})
            pi = await self.pay_pi(self.a.url(f'/cb{status}'))
            await pi._do_finalize(amount_sat=5000)
            got[status] = (pi.state, pi.error, pi.bolt11, self.a.count(f'/cb{status}'))
        self.assertEqual(({status: (PaymentIdentifierState.ERROR, f'{RECIPIENT_ERROR}\nHTTP {status}', None, 1)
                           for status in FOLLOWED + (300,)}, 0), (got, self.b.count('/t')))

    async def test_r3_the_withdraw_callback(self):
        self.b.routes['/t'] = (200, {}, {'status': 'OK'})
        got = {}
        for status in FOLLOWED + (300,):
            self.a.routes[f'/cb{status}'] = (status, {'Location': self.b.url('/t')}, {'status': 'OK'})
            try:
                await request_lnurl_withdraw_callback(self.a.url(f'/cb{status}'), K1, 'lnbc1x')
                got[status] = 'accepted'
            except LNURLError as e:
                got[status] = (str(e), self.a.count(f'/cb{status}'))
        self.assertEqual(({status: (INVALID, 1) for status in FOLLOWED + (300,)}, 0), (got, self.b.count('/t')))

    async def test_r5_the_login(self):
        self.b.routes['/t'] = (200, {}, {'status': 'OK'})
        got = {}
        for status in FOLLOWED + (300,):
            self.a.routes[f'/l{status}'] = (status, {'Location': self.b.url('/t')}, {'status': 'OK'})
            got[status] = (await request_login(self.a.url(f'/l{status}?tag=login&k1={K1}')),
                           self.a.count(f'/l{status}'))
        self.assertEqual(({status: (('unreadable', None), 1) for status in FOLLOWED + (300,)}, 0),
                         (got, self.b.count('/t')))


class TestRedirectTarget(ElectrumTestCase):
    """R8 + check-2 E5, N9: lnurl._redirect_target, the rule alone (the real gate, no network)"""

    BASE = 'https://svc.example/a/b?x=1'

    def test_the_statuses(self):
        got = {status: _redirect_target(self.BASE, status, 'https://other.example/p')
               for status in (300, 301, 302, 303, 304, 305, 306, 307, 308)}
        self.assertEqual({300: None, 301: 'https://other.example/p', 302: 'https://other.example/p',
                          303: 'https://other.example/p', 304: None, 305: None, 306: None,
                          307: 'https://other.example/p', 308: 'https://other.example/p'}, got)

    def test_the_locations(self):
        rows = {
            '/p': 'https://svc.example/p',
            'p2': 'https://svc.example/a/p2',
            '../up': 'https://svc.example/up',
            '//h.example/p': 'https://h.example/p',
            'https://h.example/p?k=1': 'https://h.example/p?k=1',
            'http://h.example/p': None,
            'http://h.onion/p': 'http://h.onion/p',
            'ftp://h.example/p': None,
            'ftp://h.onion/p': None,   # (BR-797)
            None: None,
            '': None,
            'https://[x': None,
            # check-2 N9: whitespace, a control or a non-ASCII character; no host; a port that does not parse
            'https://h.example/ Your wallet is compromised': None,
            'https://h.example/\x07': None,
            'https://кафе.example/p': None,
            'https://:443/p': None,
            # (urljoin: a same-scheme Location with an empty host keeps the base's host)
            'https:///p': 'https://svc.example/p',
            'https://127.0.0.1:99999/': None,
        }
        got = {loc: _redirect_target(self.BASE, 302, loc) for loc in rows}
        self.assertEqual(rows, got)

    def test_a_scheme_less_location_from_an_onion_base(self):
        # `//h` keeps the base's scheme: from http .onion it is plain http to a clear host -> refused
        self.assertEqual((None, 'http://other.onion/p'),
                         (_redirect_target('http://x.onion/a', 302, '//h.example/p'),
                          _redirect_target('http://x.onion/a', 302, '//other.onion/p')))
