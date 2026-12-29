"""Platurum, track lnurl-auth (BR-567), cell C2 of plan v2 (+ check E1, E2, E4, E7, N3, N4, N11, N14): the login, from the
link to the answer, through the REAL QELnurlAuth (electrum/gui/qml/qelnurlauth.py) over REAL wallets restored from the
seed words of the existing wallet cells, wrapped in the REAL QEWallet; the link parsed by the REAL PaymentIdentifier.

The network: Network.async_send_http_on_proxy replaced by an in-process LUD-04 server that honours `on_finish` with a
response object (`status`, `content.read` giving the body in pieces as aiohttp's stream does, `text`,
`raise_for_status`), records the URL it was asked for, and VERIFIES `sig` over `k1` with `key` by the plain-Python ECDSA
of tests/test_lnurl_auth.py (itself checked there on LUD-04's published example). The authentication of main.qml is
played by hand: authProceed / authCancel, as main.qml calls them. One class (TestTheRealStream) keeps the real
transport and answers from a raw HTTP server on 127.0.0.1 in this process.

- every form of a login link: nothing is derived and nothing is sent before the tap and the authentication; then ONE
  request, to the RAW host written here by hand, with the link's own query, then `sig` and `key` (33 bytes, strict DER),
  the key being the second implementation's key of that literal domain;
- not armed (E6), cancelled, tapped twice (E2): no request, or one;
- the 7 wallets that cannot log in and the links that cannot be used: refused at load, never asking a password;
- the answers: OK, ERROR with 200 and with 400, HTML with 500, bytes ff fe 00, no JSON status, a timeout, a client
  error (E1, E7); a failure inside the derivation (E2, N14) and the guard (G1);
- fix round 1, P2 (A F1, F6): every answer read to its end whatever its pieces — over the real aiohttp too, with a
  length and chunked —, up to 64 KiB; a longer one is not taken and is read no further than one byte over the cap;
- the log (N3; fix round 1, I3): a live DEBUG capture over valid links, a refused link and a wallet that cannot log in
  holds the module's own lines and none of the secrets, not even the bare domain; the wallet's data unchanged.
Expected values: literals by hand (hosts, URLs, the sentences of plan v2 D7 and of lnurl.LNURLServerError), and the
second implementation of tests/test_lnurl_auth.py for the keys.
"""
import asyncio
import json
import logging
import urllib.parse
from unittest import mock

import aiohttp

from electrum.gui.qml import qelnurlauth
from electrum.gui.qml.qelnurlauth import QELnurlAuth
from electrum.gui.qml.qewallet import QEWallet
from electrum.lnurl_auth import request_login, sign_login
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierType
from electrum.simple_config import SimpleConfig
from electrum.wallet import restore_wallet_from_text

from . import ElectrumTestCase
from .pay_parse_inputs import lnurl_of
from .qml.qt_util import create_qcoreapplication, delete_qobject
from .test_lnurl_auth import second_key, verify_der, STANDARD, SEGWIT, OLD, XPUB, WIF, ADDRESS, K1

ADDR = 'bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4'   # BIP-173's P2WPKH vector
SEND = 'The LNURL server answered with an error:'
NO_ANSWER = 'No answer from {}. The wallet cannot tell whether the login went through.'
UNREADABLE = '{} gave an answer the wallet does not understand.'
# BR-599 (plan bip39-auth v2 D6, check-2 N-R6): the sentence names the kinds that cannot
CANNOT = ('This wallet cannot log in to sites. Hardware, watch-only, multisig and imported-key wallets cannot log in, '
          'nor can some wallets made by old versions of Electrum.')
BAD_LINK = 'This login link is damaged or incomplete, so the wallet cannot use it.'
NOTHING_SENT = 'The wallet could not log in. Nothing was sent to {}.'
MISMATCH = "This wallet's seed words do not match its keys, so it cannot log in to sites."


class _Response:
    """`content.read(n)` as aiohttp's StreamReader: what has arrived so far, at most n bytes — here never more than
    `piece` bytes a call, so every answer comes in pieces as from a real server (fix round 1, P2); b'' at the end;
    read() with no size: the rest. `consumed`: how many bytes of the body were read"""

    def __init__(self, status: int, body: bytes, piece: int = 5):
        self.status = status
        self._body = body
        self._piece = piece
        self.consumed = 0
        self.content = self

    async def read(self, n=-1):
        end = len(self._body) if n is None or n < 0 else min(self.consumed + n, self.consumed + self._piece)
        part = self._body[self.consumed:end]
        self.consumed += len(part)
        return part

    async def text(self):
        return self._body.decode('utf-8')   # aiohttp's strict decoding

    def raise_for_status(self):
        if self.status >= 400:
            raise aiohttp.ClientResponseError(None, (), status=self.status, message='', headers=None)


class Lud04Server:
    """the made-up login server: answers by `mode`; records (raw host, port, path, query pairs, verified)"""

    def __init__(self, mode='ok'):
        self.mode = mode
        self.calls = []
        self.responses = []
        self.allow_redirects = []   # BR-589 (plan lnurl-safety v2 D2a): what each request asked of the transport

    async def __call__(self, method, url, *, params=None, body=None, json=None, headers=None, on_finish=None,
                       timeout=None, allow_redirects=True, middlewares=()):
        self.allow_redirects.append(allow_redirects)
        u = urllib.parse.urlsplit(url)
        q = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
        d = dict(q)
        try:
            ok = verify_der(d['key'], bytes.fromhex(d['k1']), d['sig'])
        except Exception:
            ok = False
        self.calls.append({'method': method, 'scheme': u.scheme, 'host': u.hostname, 'port': u.port, 'path': u.path,
                           'query': q, 'verified': ok, 'params': params, 'timeout': timeout})
        if self.mode == 'timeout':
            raise asyncio.TimeoutError()
        if self.mode == 'client':
            raise aiohttp.ClientConnectionError('connection refused')
        status, body = {
            'ok': (200, b'{"status": "OK"}'),
            'ok-lower': (200, b'{"status": "ok"}'),
            'error200': (200, b'{"status": "ERROR", "reason": "bad sig"}'),
            'error400': (400, b'{"status": "ERROR", "reason": "bad sig"}'),
            'html500': (500, b'<html>oops</html>'),
            'bytes': (200, b'\xff\xfe\x00'),
            'nostatus': (200, b'{"event": "LOGGEDIN"}'),
            'list': (200, b'[]'),
            # A F6: 65536 bytes (64 KiB) are read; an answer longer than that is not taken
            'ok-at-cap': (200, b'{"status": "OK"}' + b' ' * (65536 - 16)),
            'ok-over-cap': (200, b'{"status": "OK"}' + b' ' * (65537 - 16)),
            'ok-huge': (200, b'{"status": "OK"}' + b' ' * (1048576 - 16)),
        }[self.mode]
        if not ok and self.mode.startswith('ok'):
            status, body = 400, b'{"status": "ERROR", "reason": "signature does not verify"}'
        resp = _Response(status, body, piece=4096 if len(body) > 4096 else 5)
        self.responses.append(resp)
        return await on_finish(resp)


def login_url(host='site.com', path='/l', extra=''):
    return f'https://{host}{path}?tag=login&k1={K1}{extra}'


class _Flow(ElectrumTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})

    def restore(self, words, *, password=None):
        w = restore_wallet_from_text(words, path=None, config=self.config, password=password,
                                     gap_limit=2, gap_limit_for_change=1)['wallet']
        w.unlock(password)
        qw = QEWallet(w)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        return qw

    def window(self, text, qw):
        """the window's object as LnurlAuthDialog.qml makes it: load(pi, wallet) once"""
        pi = PaymentIdentifier(None, text)
        self.assertEqual(PaymentIdentifierType.LNURLAUTH, pi.type)
        auth = QELnurlAuth()
        self.addCleanup(delete_qobject, auth)
        auth.asked = []
        auth.authRequired.connect(lambda method, message: auth.asked.append((method, message)))
        auth.load(pi, qw)
        return auth

    async def settle(self):
        for _ in range(50):
            await asyncio.sleep(0)

    async def tap_and_proceed(self, auth, server, *, spy=None):
        auth.setArmed(True)
        auth.login()
        self.assertEqual(([('payment_auth', '')], []), (auth.asked, server.calls))
        if spy is not None:
            self.assertEqual(0, spy.call_count)
        auth.authProceed()
        await self.settle()


class TestEveryFormOneSignedRequest(_Flow):

    async def test_forms(self):
        qw = self.restore(SEGWIT, password='secret')
        # (text, the raw host, port, path, the link's own query pairs)
        own = [('tag', 'login'), ('k1', K1)]
        forms = [
            (f'keyauth://site.com/l?tag=login&k1={K1}', 'site.com', None, '/l', own),
            (f'keyauth://site.com?tag=login&k1={K1}', 'site.com', None, '', own),
            (f'keyauth://site.com/l?k1={K1}', 'site.com', None, '/l', [('k1', K1)]),
            (lnurl_of(login_url()), 'site.com', None, '/l', own),
            ('lightning:' + lnurl_of(login_url()).lower(), 'site.com', None, '/l', own),
            (f'https://shop.example/r?lightning={lnurl_of(login_url("login.example"))}', 'login.example', None, '/l',
             own),
            (f'bitcoin:{ADDR}?lightning={lnurl_of(login_url("login.example"))}', 'login.example', None, '/l', own),
            (f'lnurlw://site.com/l?tag=login&k1={K1}', 'site.com', None, '/l', own),
            (f'lnurlp://site.com/l?tag=login&k1={K1}', 'site.com', None, '/l', own),
            (lnurl_of(login_url('SITE.COM')), 'site.com', None, '/l', own),
            (lnurl_of(login_url('site.com.')), 'site.com', None, '/l', own),
            (lnurl_of(login_url('кафе.example')), 'xn--80akn5b.example', None, '/l', own),
            (lnurl_of(login_url('site.com:8443')), 'site.com', 8443, '/l', own),
            (lnurl_of(login_url(extra='&action=register')), 'site.com', None, '/l', own + [('action', 'register')]),
        ]
        for text, host, port, path, query in forms:
            with self.subTest(text=text):
                server = Lud04Server()
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=server), \
                        mock.patch.object(qelnurlauth, 'sign_login', wraps=sign_login) as spy:
                    auth = self.window(text, qw)
                    self.assertEqual(('ready', host, []), (auth.state, auth.domain, server.calls))
                    await self.tap_and_proceed(auth, server, spy=spy)
                self.assertEqual(1, spy.call_count)
                self.assertEqual(1, len(server.calls))
                call = server.calls[0]
                key = dict(call['query'])['key']
                sig = dict(call['query'])['sig']
                self.assertEqual(('get', 'https', host, port, path), (call['method'], call['scheme'], call['host'],
                                                                      call['port'], call['path']))
                self.assertEqual(query + [('sig', sig), ('key', key)], call['query'])
                self.assertEqual(second_key(SEGWIT, '', host), key)
                self.assertEqual(66, len(key))
                self.assertTrue(call['verified'])
                self.assertEqual((None, 45), (call['params'], call['timeout']))
                self.assertEqual('done', auth.state)

    async def test_two_windows_each_signs_its_own(self):
        # check E3: two links, two objects; tapping A signs A even after B was loaded
        qw = self.restore(STANDARD)
        server = Lud04Server()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            a = self.window(lnurl_of(login_url('a.example')), qw)
            b = self.window(lnurl_of(login_url('b.example')), qw)
            a.load(PaymentIdentifier(None, lnurl_of(login_url('c.example'))), qw)   # a second load: ignored
            await self.tap_and_proceed(a, server)
            self.assertEqual(['a.example'], [c['host'] for c in server.calls])
            b.setArmed(True)
            b.login()
            b.authProceed()
            await self.settle()
        self.assertEqual(['a.example', 'b.example'], [c['host'] for c in server.calls])
        self.assertEqual([second_key(STANDARD, '', 'a.example'), second_key(STANDARD, '', 'b.example')],
                         [dict(c['query'])['key'] for c in server.calls])


class TestNothingWithoutTheTap(_Flow):

    async def test_not_armed(self):
        qw = self.restore(SEGWIT)
        server = Lud04Server()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            auth = self.window(lnurl_of(login_url()), qw)
            auth.login()
            self.assertEqual(('ready', [], []), (auth.state, auth.asked, server.calls))
            auth.setArmed(True)
            auth.setArmed(False)
            auth.login()
            self.assertEqual(('ready', [], []), (auth.state, auth.asked, server.calls))

    async def test_cancelled_then_tapped_again(self):
        qw = self.restore(SEGWIT)
        server = Lud04Server()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server), \
                mock.patch.object(qelnurlauth, 'sign_login', wraps=sign_login) as spy:
            auth = self.window(lnurl_of(login_url()), qw)
            auth.setArmed(True)
            auth.login()
            self.assertEqual('authorizing', auth.state)
            auth.authCancel()
            await self.settle()
            self.assertEqual(('ready', 0, []), (auth.state, spy.call_count, server.calls))
            auth.login()
            auth.authProceed()
            await self.settle()
        self.assertEqual(('done', 1, 1), (auth.state, spy.call_count, len(server.calls)))

    async def test_a_second_tap_while_asking(self):
        # check E2: the button is off from the tap; a second tap does nothing and raises nothing
        qw = self.restore(SEGWIT)
        server = Lud04Server()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            auth = self.window(lnurl_of(login_url()), qw)
            auth.setArmed(True)
            auth.login()
            auth.login()
            self.assertEqual([('payment_auth', '')], auth.asked)
            auth.authProceed()
            await self.settle()
            auth.login()
        self.assertEqual(('done', 1, 1), (auth.state, len(auth.asked), len(server.calls)))

    async def test_wallets_and_links_that_cannot(self):
        server = Lud04Server()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            for words in (XPUB, OLD, WIF, ADDRESS):
                with self.subTest(words=words[:12]):
                    auth = self.window(lnurl_of(login_url()), self.restore(words))
                    auth.setArmed(True)
                    auth.login()
                    self.assertEqual(('refused', CANNOT, []), (auth.state, auth.message, auth.asked))
            qw = self.restore(SEGWIT)
            for url in (f'https://site.com/l?tag=login&k1={K1[:-2]}', f'https://a@site.com/l?tag=login&k1={K1}',
                        f'http://site.com/l?tag=login&k1={K1}', f'https://10.0.2.2/l?tag=login&k1={K1}',
                        f'https://straße.de/l?tag=login&k1={K1}'):
                with self.subTest(url=url):
                    auth = self.window(lnurl_of(url), qw)
                    auth.setArmed(True)
                    auth.login()
                    self.assertEqual(('refused', BAD_LINK, []), (auth.state, auth.message, auth.asked))
        self.assertEqual([], server.calls)


class TestTheAnswer(_Flow):

    async def answer(self, mode, words=SEGWIT, **patches):
        qw = self.restore(words)
        server = Lud04Server(mode)
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            auth = self.window(lnurl_of(login_url()), qw)
            await self.tap_and_proceed(auth, server)
        return auth.state, auth.message, len(server.calls)

    async def test_answers(self):
        cases = {
            'ok': ('done', '', 1),
            'ok-lower': ('done', '', 1),
            'error200': ('failed', SEND + "\n'bad sig'", 1),
            'error400': ('failed', SEND + "\n'bad sig'", 1),       # E1: the body counts, not the status
            'html500': ('failed', UNREADABLE.format('site.com'), 1),
            'bytes': ('failed', UNREADABLE.format('site.com'), 1),  # E7
            'nostatus': ('failed', UNREADABLE.format('site.com'), 1),
            'list': ('failed', UNREADABLE.format('site.com'), 1),
            'timeout': ('failed', NO_ANSWER.format('site.com'), 1),
            'client': ('failed', NO_ANSWER.format('site.com'), 1),
        }
        for mode, expected in cases.items():
            with self.subTest(mode=mode):
                self.assertEqual(expected, await self.answer(mode))

    async def test_no_redirect_is_followed(self):
        # BR-589 (plan lnurl-safety v2 D2a): the signed GET asks the transport not to follow a redirect (a 3xx itself:
        # tests/test_lnurl_redirects.py R5, over the real transport)
        qw = self.restore(SEGWIT)
        server = Lud04Server('ok')
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            auth = self.window(lnurl_of(login_url()), qw)
            await self.tap_and_proceed(auth, server)
        self.assertEqual(('done', [False]), (auth.state, server.allow_redirects))

    async def test_a_long_answer_is_read_up_to_the_cap(self):
        # P2, A F6: the answer is read to its end in pieces, up to 64 KiB; of a longer one no more than one byte
        # over the cap is read (enough to tell it is too long), and it is an answer the wallet does not understand
        got = {}
        for mode in ('ok-at-cap', 'ok-over-cap', 'ok-huge'):
            qw = self.restore(SEGWIT)
            server = Lud04Server(mode)
            with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
                auth = self.window(lnurl_of(login_url()), qw)
                await self.tap_and_proceed(auth, server)
            got[mode] = (auth.state, auth.message, [r.consumed for r in server.responses])
        self.assertEqual({'ok-at-cap': ('done', '', [65536]),
                          'ok-over-cap': ('failed', UNREADABLE.format('site.com'), [65537]),
                          'ok-huge': ('failed', UNREADABLE.format('site.com'), [65537])}, got)

    async def test_a_failure_before_sending(self):
        # E2, N14: the derivation raises -> «nothing was sent», no request, nothing escapes
        qw = self.restore(SEGWIT)
        server = Lud04Server()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server), \
                mock.patch.object(qelnurlauth, 'sign_login', side_effect=RuntimeError('boom')):
            auth = self.window(lnurl_of(login_url()), qw)
            await self.tap_and_proceed(auth, server)
        self.assertEqual(('failed', NOTHING_SENT.format('site.com'), []), (auth.state, auth.message, server.calls))

    async def test_the_guard(self):
        # plan v2 D1 (G1): the keystore's xpub is not the seed's -> refused after authentication, no request
        from electrum import keystore
        qw = self.restore(SEGWIT)
        qw.wallet.keystore.xpub = keystore.from_seed(SEGWIT, passphrase='x').xpub
        qw.wallet.keystore._xpub_bip32_node = None
        server = Lud04Server()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            auth = self.window(lnurl_of(login_url()), qw)
            await self.tap_and_proceed(auth, server)
        self.assertEqual(('failed', MISMATCH, []), (auth.state, auth.message, server.calls))


class TestNothingKept(_Flow):

    async def test_the_log_and_the_wallet(self):
        # N3: a live DEBUG capture of every logger; E1: the 400 path too; fix round 1, I3 (A F5): a refused link and a
        # wallet that cannot log in under the same capture, and not even the bare domain in any line
        records = []

        class _Capture(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())
        handler = _Capture(level=logging.DEBUG)
        root = logging.getLogger('electrum')   # every logger of the app is its child (electrum/logging.py get_logger)
        old_level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.removeHandler, handler)
        self.addCleanup(root.setLevel, old_level)
        qw = self.restore(SEGWIT, password='secret')
        before = qw.wallet.db.dump()
        seen = []
        for mode in ('ok', 'error400', 'timeout'):
            server = Lud04Server(mode)
            with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
                auth = self.window(f'keyauth://site.com/l?tag=login&k1={K1}', qw)
                await self.tap_and_proceed(auth, server)
            seen += [dict(c['query'])['sig'] for c in server.calls] + [dict(c['query'])['key'] for c in server.calls]
        server = Lud04Server()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            refused = self.window(f'keyauth://site.com/l?tag=login&k1={K1[:-2]}', qw)     # k1 of 31 bytes
            cannot = self.window(f'keyauth://site.com/l?tag=login&k1={K1}', self.restore(XPUB))
            for auth in (refused, cannot):
                auth.setArmed(True)
                auth.login()
        self.assertEqual(('refused', 'refused', [], [], []),
                         (refused.state, cannot.state, refused.asked, cannot.asked, server.calls))
        text = '\n'.join(records)
        self.assertIn('login: answer ok', text)
        self.assertIn('login: answer error', text)
        self.assertIn('login: no answer (TimeoutError)', text)
        self.assertIn('login link refused: k1 is not 32 bytes in hex', text)
        for secret in [K1, K1[:-2], 'sig=', 'keyauth://', 'site.com', 'secret'] + SEGWIT.split() + seen:
            self.assertNotIn(secret, text)
        self.assertEqual(before, qw.wallet.db.dump())


class TestTheRealStream(ElectrumTestCase):
    """P2 over the REAL transport: request_login -> Network.async_send_http_on_proxy -> aiohttp, against a raw HTTP/1.1
    server on 127.0.0.1 in this process (no other network, no proxy) that writes its answer in two pieces with a pause
    between them, as a server or a proxy on the way may: the answer is read to its end, with a length or chunked"""

    async def answer(self, status: bytes, pieces, *, chunked: bool):
        async def handle(reader, writer):
            await reader.readuntil(b'\r\n\r\n')
            body = b''.join(pieces)
            head = b'HTTP/1.1 ' + status + b'\r\nContent-Type: application/json\r\nConnection: close\r\n'
            head += b'Transfer-Encoding: chunked\r\n\r\n' if chunked else b'Content-Length: %d\r\n\r\n' % len(body)
            writer.write(head)
            for piece in pieces:
                writer.write(b'%x\r\n%s\r\n' % (len(piece), piece) if chunked else piece)
                await writer.drain()
                await asyncio.sleep(0.05)
            if chunked:
                writer.write(b'0\r\n\r\n')
            await writer.drain()
            writer.close()
        server = await asyncio.start_server(handle, '127.0.0.1', 0)
        port = server.sockets[0].getsockname()[1]
        try:
            with mock.patch.object(Network, 'get_instance', return_value=None):   # no proxy
                return await request_login(f'http://127.0.0.1:{port}/l?tag=login&k1={K1}')
        finally:
            server.close()
            await server.wait_closed()

    async def test_an_answer_in_two_pieces(self):
        ok, error = [b'{"status": ', b'"OK"}'], [b'{"status": "ERROR", ', b'"reason": "bad sig"}']
        self.assertEqual({'ok, a length': ('ok', None), 'ok, chunked': ('ok', None),
                          'error 400, a length': ('error', SEND + "\n'bad sig'")},
                         {'ok, a length': await self.answer(b'200 OK', ok, chunked=False),
                          'ok, chunked': await self.answer(b'200 OK', ok, chunked=True),
                          'error 400, a length': await self.answer(b'400 Bad Request', error, chunked=False)})
