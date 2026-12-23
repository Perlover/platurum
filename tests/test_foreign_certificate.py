"""Platurum, track notice-place (BR-718): the app refuses a server whose certificate it has no reason to trust — for a Lightning
address or an LNURL, a person on the way could otherwise swap the invoice.

Behaviour: the app's REAL session (util.make_aiohttp_session, as the first LNURL request and the request of the invoice use
it: PaymentIdentifier._do_resolve / _do_finalize -> lnurl.py -> Network.async_send_http_on_proxy) against a TLS server on
127.0.0.1 named `localhost`, straight and through a SOCKS5 proxy (a second server here that passes the bytes on, with the
proxy setting on).
- a certificate signed by itself; one of a CA that is not in the list of trusted ones; one of a trusted CA for another name:
  refused, and the server has not read a single request (the amount, the comment never leave);
- control: a certificate of the trusted CA for `localhost`: answered.
The list of trusted ones is a file with the CA of the test added to the app's own (util.ca_path points to it); the app's own
list otherwise.
The certificates and keys are made for each run by `openssl` in a temporary folder: nothing expires in the tree, and no
private key is stored in it.
Expected values: by hand.
"""
import asyncio
import os
import shutil
import ssl
import subprocess
import tempfile
from types import SimpleNamespace
from unittest import mock

from electrum import util
from electrum.lnurl import LNURL6Data
from electrum.network import Network, ProxySettings
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType

from . import ElectrumTestCase
from .pay_parse_inputs import lnurl_of
from .test_lnurl_redirects import Site, pay_request
from .test_lnurl_success import ln_invoice

NOT_SENT = 'The request for an invoice could not be sent to the recipient.'
NOT_CONNECTED = 'Could not connect: localhost'


def make_certificates(folder):
    """ca.pem; self.pem, trusted.pem, other.pem and their .key: signed by itself; by the CA for localhost; by the CA for
    other.example"""
    def openssl(*args):
        subprocess.run(['openssl', *args], cwd=folder, check=True, capture_output=True, timeout=60)
    ec = ('-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes')
    openssl('req', '-x509', *ec, '-keyout', 'ca.key', '-out', 'ca.pem', '-days', '2', '-subj', '/CN=cell CA',
            '-addext', 'keyUsage=critical,keyCertSign')
    openssl('req', '-x509', *ec, '-keyout', 'self.key', '-out', 'self.pem', '-days', '2', '-subj', '/CN=localhost',
            '-addext', 'subjectAltName=DNS:localhost')
    for name, host in (('trusted', 'localhost'), ('other', 'other.example')):
        with open(os.path.join(folder, f'{name}.ext'), 'w') as f:
            f.write(f'subjectAltName=DNS:{host}\n')
        openssl('req', *ec, '-keyout', f'{name}.key', '-out', f'{name}.csr', '-subj', f'/CN={host}')
        openssl('x509', '-req', '-in', f'{name}.csr', '-CA', 'ca.pem', '-CAkey', 'ca.key', '-CAcreateserial',
                '-days', '2', '-extfile', f'{name}.ext', '-out', f'{name}.pem')


class TlsSite(Site):
    def __init__(self, context):
        super().__init__()
        self.context = context

    async def start(self):
        self.server = await asyncio.start_server(self._handle, '127.0.0.1', 0, ssl=self.context)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    def url(self, path):
        return f'https://localhost:{self.port}{path}'


class Socks5:
    """a SOCKS5 proxy without a login: every connection goes to 127.0.0.1 at the asked port; `asked` — the hosts named"""

    def __init__(self):
        self.asked = []

    async def start(self):
        self.server = await asyncio.start_server(self._handle, '127.0.0.1', 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def _handle(self, reader, writer):
        try:
            _version, n = await reader.readexactly(2)
            await reader.readexactly(n)
            writer.write(b'\x05\x00')
            _version, _connect, _zero, kind = await reader.readexactly(4)
            assert kind == 3, kind   # a name: it is not resolved here (rdns)
            host = await reader.readexactly((await reader.readexactly(1))[0])
            port = int.from_bytes(await reader.readexactly(2), 'big')
            self.asked.append(host.decode())
            to_reader, to_writer = await asyncio.open_connection('127.0.0.1', port)
            writer.write(b'\x05\x00\x00\x01\x7f\x00\x00\x01' + port.to_bytes(2, 'big'))
            await asyncio.gather(self._pass(reader, to_writer), self._pass(to_reader, writer))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    @staticmethod
    async def _pass(reader, writer):
        try:
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()


class TestForeignCertificate(ElectrumTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.folder = tempfile.mkdtemp(prefix='cell-certificates-')
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        make_certificates(cls.folder)
        with open(util.ca_path) as own, open(os.path.join(cls.folder, 'ca.pem')) as ca, \
                open(os.path.join(cls.folder, 'list.pem'), 'w') as f:
            f.write(own.read() + '\n' + ca.read())

    async def play(self, certificate, *, trusted, proxy):
        """both requests of a payment to a server with `certificate`: what the person reads and what the server saw"""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(os.path.join(self.folder, f'{certificate}.pem'), os.path.join(self.folder, f'{certificate}.key'))
        site = await TlsSite(context).start()
        socks = await Socks5().start()
        site.routes['/p'] = (200, {}, pay_request(site.url('/cb')))
        site.routes['/cb'] = (200, {}, {'pr': ln_invoice(amount_msat=5_000_000)})
        settings = ProxySettings()
        if proxy:
            settings.enabled, settings.mode, settings.host, settings.port = True, 'socks5', '127.0.0.1', str(socks.port)
        lists = os.path.join(self.folder, 'list.pem') if trusted else util.ca_path
        try:
            with mock.patch.object(Network, 'get_instance', return_value=SimpleNamespace(proxy=settings)), \
                    mock.patch.object(util, 'ca_path', lists):
                first = PaymentIdentifier(None, lnurl_of(site.url('/p')))
                await first._do_resolve()
                second = PaymentIdentifier(None, 'pay@localhost.example')
                second._type = PaymentIdentifierType.LNADDR
                second.lnurl_data = LNURL6Data(callback_url=site.url('/cb'), max_sendable_sat=10_000, min_sendable_sat=1,
                                               metadata_plaintext='', comment_allowed=0)
                second.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
                await second._do_finalize(amount_sat=5000)
        finally:
            for server in (site.server, socks.server):
                server.close()
        self.assertEqual(['localhost'] * 2 if proxy else [], socks.asked)   # the way was the one meant
        return (first.state, first.error, second.state, second.error, second.bolt11 is not None, site.methods)

    REFUSED = (PaymentIdentifierState.ERROR, NOT_CONNECTED, PaymentIdentifierState.ERROR, NOT_SENT, False, [])
    ANSWERED = (PaymentIdentifierState.LNURLP_FINALIZE, None, PaymentIdentifierState.AVAILABLE, None, True,
                [('GET', '/p'), ('GET', '/cb')])

    async def check(self, certificate, expected, *, trusted):
        for proxy in (False, True):
            with self.subTest(proxy=proxy):
                self.assertEqual(expected, await self.play(certificate, trusted=trusted, proxy=proxy))

    async def test_signed_by_itself(self):
        await self.check('self', self.REFUSED, trusted=True)

    async def test_of_a_ca_that_is_not_in_the_list(self):
        await self.check('trusted', self.REFUSED, trusted=False)

    async def test_of_a_trusted_ca_for_another_name(self):
        await self.check('other', self.REFUSED, trusted=True)

    async def test_control_of_a_trusted_ca(self):
        await self.check('trusted', self.ANSWERED, trusted=True)
