"""Platurum, track auth-space (BR-598), cells of plan v2: a login link whose path or query carries a raw space, letters
that are not ASCII, a stray '%' — as sites write the person's name into it — logs in; a link with a hidden character
anywhere in it does not (electrum/lnurl_auth.py parse_login, plan D1 and D2).

- C1 TestTheEncodedLink: parse_login over literal links -> the literal URL that is checked, signed for and sent (the
  path and the query in RFC 3986 percent-encoding: UTF-8 bytes as upper-case %XX, a percent-encoded byte of the link
  kept as written, a stray '%' as %25), or the literal refusal. The ends of the link stripped of C0 controls and space
  (WHATWG's first step); a control, format or surrogate character anywhere else refused. Only those are stripped: at
  either end a format character, DEL, NEL or a byte order mark is refused, a NO-BREAK SPACE kept and sent encoded.
- C2 TestBothFormsLogIn: the two forms of the owner's link (a bech32 `lightning:LNURL1...` and LUD-17's
  `keyauth://...:443/...`) through the REAL PaymentIdentifier and the REAL QELnurlAuth over a REAL wallet, the network
  being the made-up LUD-04 server of tests/test_lnurl_auth_flow.py (it verifies the signature) with a recorder of the
  URL string it is handed: the window is ready for `login.example`, the tap sends ONE GET of the literal URL; the key is
  the second implementation's key of the literal domain, the same as for the link without the name.
- C3 TestTheWire: the REAL transport (aiohttp) to a raw HTTP server on 127.0.0.1 in this process, which records the
  request line it received: the signed URL's path and query (scheme and host swapped for the local server's) arrive as
  plan v2 D4 says — byte for byte for what D2 produces; a link's own lower-case hex and `%7e` as yarl rewrites them.
- C4 TestBR600: TODAY's behaviour pinned — a tab inside a `keyauth://` link is dropped by
  payment_identifier.lud_17_link (urllib's urlsplit) before parse_login sees it, so the link logs in and the tab is
  never sent. Board item BR-600 (refuse it there) turns this cell red: its new expectation is «refused».
Expected values: literals computed by hand (RFC 3986's character classes, UTF-8 tables: н D0 BD, о D0 BE, в D0 B2,
ы D1 8B, й D0 B9, х D1 85, д D0 B4, U+00A0 C2 A0, U+3000 E3 80 80, U+2028 E2 80 A8, U+0663 D9 A3, U+0664 D9 A4), and
the second implementation of LUD-05 in tests/test_lnurl_auth.py for the keys.
"""
import asyncio
import unittest
import urllib.parse
from unittest import mock

from electrum.lnurl_auth import parse_login, sign_login, signed_url, request_login, LoginLinkError
from electrum.network import Network

from .pay_parse_inputs import lnurl_of
from .test_lnurl_auth import K1, SEGWIT, second_key, verify_der
from .test_lnurl_auth_flow import _Flow, Lud04Server, BAD_LINK

H = 'https://login.example'
UID = 'userId=6f1c2d3e-0000-4000-8000-123456789abc'
NAME = 'name=Platurum новый'
NAME_SENT = 'name=Platurum%20%D0%BD%D0%BE%D0%B2%D1%8B%D0%B9'
OWNER_PATH = '/lnurlauth/register-callback'
OWNER_QUERY = f'{UID}&{NAME}&tag=login&k1={K1}'
OWNER_QUERY_SENT = f'{UID}&{NAME_SENT}&tag=login&k1={K1}'
TAIL = f'tag=login&k1={K1}'


class TestTheEncodedLink(unittest.TestCase):
    """C1"""
    maxDiff = None

    def test_what_logs_in_and_the_url_sent(self):
        cases = {
            # the owner's shape (brief item 2)
            f'{H}{OWNER_PATH}?{OWNER_QUERY}': f'{H}{OWNER_PATH}?{OWNER_QUERY_SENT}',
            f'{H}:443{OWNER_PATH}?{OWNER_QUERY}': f'{H}:443{OWNER_PATH}?{OWNER_QUERY_SENT}',
            # other spaces
            f'{H}/l?{TAIL}&n=a\N{NO-BREAK SPACE}b': f'{H}/l?{TAIL}&n=a%C2%A0b',
            f'{H}/l?{TAIL}&n=a\N{IDEOGRAPHIC SPACE}b': f'{H}/l?{TAIL}&n=a%E3%80%80b',
            f'{H}/l?{TAIL}&n=a\N{LINE SEPARATOR}b': f'{H}/l?{TAIL}&n=a%E2%80%A8b',
            # ASCII a query may not carry
            f'{H}/l?{TAIL}&n="<>\\^`{{|}}[]': f'{H}/l?{TAIL}&n=%22%3C%3E%5C%5E%60%7B%7C%7D%5B%5D',
            # percent-encoded bytes of the link kept as written, lower case too
            f'{H}/l?{TAIL}&n=%2f%D0%BD%26%25': f'{H}/l?{TAIL}&n=%2f%D0%BD%26%25',
            # a '%' that starts no encoded byte (two ASCII hex digits): %25
            f'{H}/l?{TAIL}&n=%zz': f'{H}/l?{TAIL}&n=%25zz',
            f'{H}/l?{TAIL}&n=a%': f'{H}/l?{TAIL}&n=a%25',
            f'{H}/l?{TAIL}&n=100% me': f'{H}/l?{TAIL}&n=100%25%20me',
            f'{H}/l?{TAIL}&n=100% done': f'{H}/l?{TAIL}&n=100%25%20done',
            f'{H}/l?{TAIL}&n=%\N{ARABIC-INDIC DIGIT THREE}\N{ARABIC-INDIC DIGIT FOUR}':
                f'{H}/l?{TAIL}&n=%25%D9%A3%D9%A4',
            f'{H}/l?{TAIL}&n=%+d': f'{H}/l?{TAIL}&n=%25+d',
            # sub-delims kept
            f'{H}/l?{TAIL}&n=a+b;c=d': f'{H}/l?{TAIL}&n=a+b;c=d',
            # the path
            f'{H}/вход в/l?{TAIL}': f'{H}/%D0%B2%D1%85%D0%BE%D0%B4%20%D0%B2/l?{TAIL}',
            f'{H}/a%2Fb/%d0%bd/100% x/+;=?{TAIL}': f'{H}/a%2Fb/%d0%bd/100%25%20x/+;=?{TAIL}',
            # the ends of the link (WHATWG: C0 controls and space)
            f'{H}/l?{TAIL}\r\n': f'{H}/l?{TAIL}',
            f'\n{H}/l?{TAIL}': f'{H}/l?{TAIL}',
            f'\x00{H}/l?{TAIL}': f'{H}/l?{TAIL}',
            f'{H}/l?{TAIL} ': f'{H}/l?{TAIL}',
            f'{H}/l?{TAIL}\x00': f'{H}/l?{TAIL}',
            # a space that is not ASCII is not one of them: at the end too it is kept, sent encoded
            f'{H}/l?{TAIL}&n=x\N{NO-BREAK SPACE}': f'{H}/l?{TAIL}&n=x%C2%A0',
            # a raw '#' starts the fragment, dropped as before; what precedes it is sent
            f'{H}/l?{TAIL}&n=P #1': f'{H}/l?{TAIL}&n=P%20',
        }
        got = {}
        for link in cases:
            try:
                req = parse_login(link)
                got[link] = req.url
                self.assertEqual(('login.example', bytes.fromhex(K1)), (req.domain, req.k1), link)
            except LoginLinkError as e:
                got[link] = f'refused: {e}'
        self.assertEqual(cases, got)

    def test_what_is_refused(self):
        cases = {
            # hidden characters in the query (Cf, Cc, Cs)
            f'{H}/l?{TAIL}&n=a\N{ZERO WIDTH SPACE}b': 'hidden character',
            f'{H}/l?{TAIL}&n=a\N{RIGHT-TO-LEFT OVERRIDE}b': 'hidden character',
            f'{H}/l?{TAIL}&n=a\N{ZERO WIDTH NO-BREAK SPACE}b': 'hidden character',
            f'{H}/l?{TAIL}&n=a\N{SOFT HYPHEN}b': 'hidden character',
            f'{H}/l?{TAIL}&n=a\tb': 'hidden character',
            f'{H}/l?{TAIL}&n=a\nb': 'hidden character',
            f'{H}/l?{TAIL}&n=a\x7fb': 'hidden character',
            f'{H}/l?{TAIL}&n=a\x85b': 'hidden character',
            f'{H}/l?{TAIL}&n=a' + chr(0xD800) + 'b': 'hidden character',
            # in the path, the host, the fragment
            f'{H}/l\N{ZERO WIDTH SPACE}/x?{TAIL}': 'hidden character',
            f'https://login.ex\tample/l?{TAIL}': 'hidden character',
            f'https://lo\N{SOFT HYPHEN}gin.example/l?{TAIL}': 'hidden character',
            f'https://lo\N{ZERO WIDTH SPACE}gin.example/l?{TAIL}': 'hidden character',
            f'{H}/l?{TAIL}#a\N{ZERO WIDTH SPACE}b': 'hidden character',
            f'{H}/l?{TAIL}#a\x07b': 'hidden character',
            # at either end of the link: not a C0 control or space, so not stripped (D1) — refused, never dropped
            f'{H}/l?{TAIL}&n=a\N{RIGHT-TO-LEFT OVERRIDE}': 'hidden character',
            f'{H}/l?{TAIL}&n=a\N{RIGHT-TO-LEFT OVERRIDE}\r\n': 'hidden character',
            f'{H}/l?{TAIL}\N{ZERO WIDTH SPACE}': 'hidden character',
            f'{H}/l?{TAIL}&n=a\x7f': 'hidden character',
            f'{H}/l?{TAIL}&n=a\x85': 'hidden character',
            f'\N{ZERO WIDTH NO-BREAK SPACE}{H}/l?{TAIL}': 'hidden character',
            f'\N{RIGHT-TO-LEFT OVERRIDE}{H}/l?{TAIL}': 'hidden character',
            # the host rules as before
            f'https://login\N{NO-BREAK SPACE}.example/l?{TAIL}': 'IDNA forms differ',
            f'https://login.example evil.example/l?{TAIL}': 'not an openable https/onion URL',
            # k1 after a raw '#' (the fragment), or twice
            f'{H}/l?n=P #1&{TAIL}': 'k1 missing or repeated',
            f'{H}/l?{NAME}&{TAIL}&k1={K1}': 'k1 missing or repeated',
        }
        got = {}
        for link in cases:
            try:
                got[link] = parse_login(link).url
            except LoginLinkError as e:
                got[link] = str(e)
            except Exception as e:   # any other failure is a row of the table too, so every row is compared
                got[link] = f'{type(e).__name__}: {e}'
        self.assertEqual(cases, got)


class _Recorder(Lud04Server):
    """Lud04Server, and the URL string it is handed"""

    def __init__(self):
        super().__init__('ok')
        self.urls = []

    async def __call__(self, method, url, **kw):
        self.urls.append(url)
        return await super().__call__(method, url, **kw)


class TestBothFormsLogIn(_Flow):
    """C2"""
    maxDiff = None

    async def login(self, text, qw):
        server = _Recorder()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            auth = self.window(text, qw)
            self.assertEqual(('ready', 'login.example', []), (auth.state, auth.domain, server.calls))
            await self.tap_and_proceed(auth, server)
        self.assertEqual(('done', 1), (auth.state, len(server.urls)))
        return server

    async def test_the_forms(self):
        qw = self.restore(SEGWIT, password='secret')
        key = second_key(SEGWIT, '', 'login.example')
        forms = {
            'lightning:' + lnurl_of(f'{H}{OWNER_PATH}?{OWNER_QUERY}'): f'{H}{OWNER_PATH}?{OWNER_QUERY_SENT}',
            f'keyauth://login.example:443{OWNER_PATH}?{OWNER_QUERY}': f'{H}:443{OWNER_PATH}?{OWNER_QUERY_SENT}',
            lnurl_of(f'{H}{OWNER_PATH}?{OWNER_QUERY}\r\n'): f'{H}{OWNER_PATH}?{OWNER_QUERY_SENT}',
            lnurl_of(f'{H}/вход в/l?{NAME}&{TAIL}'): f'{H}/%D0%B2%D1%85%D0%BE%D0%B4%20%D0%B2/l?{NAME_SENT}&{TAIL}',
            # the same site without the name (brief item 3: one key per site)
            f'keyauth://login.example/l?{TAIL}': f'{H}/l?{TAIL}',
        }
        for text, url in forms.items():
            with self.subTest(text=text):
                server = await self.login(text, qw)
                sent = server.urls[0]
                sig = dict(server.calls[0]['query'])['sig']
                self.assertEqual(f'{url}&sig={sig}&key={key}', sent)
                self.assertEqual(('get', True), (server.calls[0]['method'], server.calls[0]['verified']))

    async def test_hidden_characters_in_a_bech32_link(self):
        qw = self.restore(SEGWIT)
        server = Lud04Server()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            for url in (f'{H}{OWNER_PATH}?{OWNER_QUERY}&n=a\tb',
                        f'{H}{OWNER_PATH}?{OWNER_QUERY}&n=a\N{RIGHT-TO-LEFT OVERRIDE}b',
                        f'https://lo\N{SOFT HYPHEN}gin.example/l?{TAIL}'):
                with self.subTest(url=url):
                    auth = self.window(lnurl_of(url), qw)
                    auth.setArmed(True)
                    auth.login()
                    self.assertEqual(('refused', BAD_LINK, []), (auth.state, auth.message, auth.asked))
        self.assertEqual([], server.calls)


class TestTheWire(_Flow):
    """C3"""
    maxDiff = None

    async def received(self, link):
        """the request line a raw HTTP server on 127.0.0.1 receives for the signed URL of `link`, the signature
        verified by the second implementation against `key` and `k1` of the request it received"""
        lines = []

        async def handle(reader, writer):
            lines.append((await reader.readuntil(b'\r\n\r\n')).split(b'\r\n', 1)[0])
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 15\r\n'
                         b'Connection: close\r\n\r\n{"status":"OK"}')
            await writer.drain()
            writer.close()
        qw = self.restore(SEGWIT)
        try:
            req = parse_login(link)
        except LoginLinkError as e:
            self.fail(f'refused: {e}')
        sig, key = sign_login(qw.wallet.keystore, None, req)
        u = urllib.parse.urlsplit(signed_url(req, sig, key))
        server = await asyncio.start_server(handle, '127.0.0.1', 0)
        port = server.sockets[0].getsockname()[1]
        try:
            with mock.patch.object(Network, 'get_instance', return_value=None):   # no proxy
                answer = await request_login(urllib.parse.urlunsplit(('http', f'127.0.0.1:{port}', u.path, u.query,
                                                                      '')))
        finally:
            server.close()
            await server.wait_closed()
        self.assertEqual(('ok', None), answer)
        self.assertEqual(1, len(lines))
        target = lines[0].decode('ascii').split(' ')[1]
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(target).query))
        self.assertEqual((key, sig, True), (q['key'], q['sig'], verify_der(q['key'], bytes.fromhex(q['k1']), q['sig'])))
        return lines[0].decode('ascii'), sig, key

    async def test_what_d2_produces_arrives_byte_for_byte(self):
        line, sig, key = await self.received(f'{H}/a%2Fb/вход в?{UID}&{NAME}&n=%26%3D%2B%25&tag=login&k1={K1}')
        self.assertEqual(f'GET /a%2Fb/%D0%B2%D1%85%D0%BE%D0%B4%20%D0%B2?{UID}&{NAME_SENT}&n=%26%3D%2B%25&tag=login'
                         f'&k1={K1}&sig={sig}&key={key} HTTP/1.1', line)

    async def test_a_links_own_lower_case_hex_as_yarl_sends_it(self):
        # plan v2 D4 / table W: measured, today's behaviour of the transport for every request — not this track's
        line, sig, key = await self.received(f'{H}/l?n=%d0%bd%7e&{TAIL}')
        self.assertEqual(f'GET /l?n=%D0%BD~&{TAIL}&sig={sig}&key={key} HTTP/1.1', line)


class TestBR600(_Flow):
    """C4 (plan v2 R1): today's behaviour, pinned — see the module's docblock; BR-600 turns it red"""

    async def test_a_tab_in_a_keyauth_link_is_dropped_before_the_login(self):
        qw = self.restore(SEGWIT)
        server = _Recorder()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            auth = self.window(f'keyauth://login.example/l?{TAIL}&n=a\tb', qw)
            self.assertEqual(('ready', 'login.example'), (auth.state, auth.domain))
            await self.tap_and_proceed(auth, server)
        sig = dict(server.calls[0]['query'])['sig']
        key = second_key(SEGWIT, '', 'login.example')
        self.assertEqual([f'{H}/l?{TAIL}&n=ab&sig={sig}&key={key}'], server.urls)


if __name__ == '__main__':
    unittest.main()
