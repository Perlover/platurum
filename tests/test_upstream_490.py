"""Platurum, track upstream-490 (BR-639; plan v1 D3, D4, D6, cells C5, C6, C7, C9): what Platurum keeps or adds where
upstream 4.9.0 and Platurum's own rules meet. Expected values are literals written here (never read from the code under
test); the stand-ins are the smallest objects the code under test reads.

- C5 (D3, upstream #11384): the map QML reads of an LNURL-withdraw (QERequestDetails.lnurlData) — exactly domain,
  service_host, min, max, description: neither the callback URL nor k1.
- C6 (D4, #11395/#11396): an LNURL server answering HTTP 503 → "LNURL server returned HTTP status 503", raised from the
  aiohttp error (BR-249 reads its status off __cause__); a body that is not UTF-8 → "Invalid response from LNURL server".
- C7 (D6, #11316): a node that refuses the connection, after the core began delivering the failure itself through
  `Peer.initialized`, still gets the text "The node did not answer." — never the OSError's text with the node's IP and
  port; a failure of another kind keeps "Could not connect: …".
- C9 (linter: reads product source as text): none of the names upstream 4.9.0 removed or renamed is referenced under
  electrum/. Read as Python tokens (names and operators: comments and strings are left out): a removed name,
  `adb.get_transaction`, and the interface's `blockchain` used as an attribute (`.blockchain` not followed by `(` —
  upstream made the field private and added the getter `blockchain()`; a module path, `.blockchain` or
  `electrum.blockchain`, and the SPV verifier's own field `self.blockchain` in verifier.py are not it). A second cell
  gives the same checks a source written here, with each kind of stale use and each exception (fix round 1, cold
  review B's F1).
"""
import asyncio
import json
import os
import re
from types import SimpleNamespace
from unittest import mock

from electrum.lnurl import LNURL3Data, LNURLError, _request_lnurl
from electrum.network import Network

from . import ElectrumTestCase
from .privacy_send_helpers import HttpStatus

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestC5TheWithdrawMap(ElectrumTestCase):

    def test_c5_the_map_has_no_callback_and_no_k1(self):
        from electrum.gui.qml.qerequestdetails import QERequestDetails
        data = LNURL3Data(callback_url='https://pay.example.org:8443/withdraw/cb?k1=SECRET', k1='SECRET',
                          default_description='a voucher', min_withdrawable_sat=1_000, max_withdrawable_sat=2_000)
        fake = SimpleNamespace(_lnurlData=data, _lnurl_link=None)
        got = QERequestDetails.lnurlData.fget(fake)
        self.assertEqual({'domain': 'pay.example.org:8443', 'service_host': 'pay.example.org',
                          'min_withdrawable_sat': 1_000, 'max_withdrawable_sat': 2_000,
                          'default_description': 'a voucher'}, got)
        self.assertNotIn('SECRET', repr(data))


class TestC6TheLnurlErrors(ElectrumTestCase):

    async def test_c6_http_503_names_the_status_and_keeps_the_cause(self):
        with HttpStatus(503, 'Service Unavailable', body='{}'):
            with self.assertRaises(LNURLError) as cm:
                await _request_lnurl('https://lnurl.example/x?k1=SECRET')
        e = cm.exception
        self.assertEqual(('LNURL server returned HTTP status 503', 503),
                         (str(e), getattr(e.__cause__, 'status', None)))

    async def test_c6_a_body_that_is_not_utf8_is_an_invalid_response(self):
        async def send(method, url, **kwargs):
            return b'\xff\xfe{"tag": "payRequest"}'
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=send):
            with self.assertRaises(LNURLError) as cm:
                await _request_lnurl('https://lnurl.example/x')
        self.assertEqual('Invalid response from LNURL server', str(cm.exception))


class TestC7TheConnectText(ElectrumTestCase):

    async def connect_with(self, exc: BaseException):
        from electrum.gui.qml.qechannelopener import QEChannelOpener
        loop = asyncio.get_running_loop()
        initialized = loop.create_future()
        initialized.set_exception(exc)
        peer = SimpleNamespace(is_initialized=lambda: False, initialized=initialized, got_disconnected=asyncio.Event())

        async def add_peer(target):
            return peer
        lnworker = SimpleNamespace(lnpeermgr=SimpleNamespace(add_peer=add_peer))
        me = SimpleNamespace(_msg_no_answer=QEChannelOpener._msg_no_answer,
                             _msg_could_not_connect=QEChannelOpener._msg_could_not_connect,
                             _msg_own_node=QEChannelOpener._msg_own_node)
        return await QEChannelOpener._connect(me, lnworker, '02' + '11' * 32 + '@203.0.113.7:9735')

    async def test_c7_a_refused_connection_is_no_answer(self):
        from electrum.lntransport import HandshakeFailed, LightningPeerConnectionClosed
        got = [await self.connect_with(e) for e in (
            ConnectionRefusedError(111, "Connect call failed ('203.0.113.7', 9735)"),
            asyncio.TimeoutError(), HandshakeFailed('bad act'), LightningPeerConnectionClosed())]
        self.assertEqual([(False, 'The node did not answer.')] * 4, got)

    async def test_c7_another_failure_keeps_its_text(self):
        self.assertEqual((False, 'Could not connect: incompatible'), await self.connect_with(Exception('incompatible')))


class TestC9RemovedNamesLinter(ElectrumTestCase):
    """linter: reads every electrum/**/*.py as text (its tokens: comments and strings left out)"""

    REMOVED = ('retrieve_secret', 'can_be_batched', 'get_secret_and_commitment', 'create_sweeptxs_for_watchtower',
               'find_batch_by_prevout', 'verify_sig_for_txin', 'UneconomicFee', 'WATCHTOWER_CLIENT_URL',
               'download_external_plugin', 'sync_with_remote_watchtower', 'maybe_set_initialized')
    VERIFIER = os.path.join('electrum', 'verifier.py')

    @staticmethod
    def tokens(readline) -> list:
        import tokenize
        return [t for t in tokenize.tokenize(readline) if t.type in (tokenize.NAME, tokenize.OP)]

    def hits_in(self, rel: str, toks: list) -> list:
        import tokenize
        hits = []
        for i, t in enumerate(toks):
            where = f'{rel}:{t.start[0]}'
            before = toks[i - 2].string if i >= 2 else None
            after = toks[i + 1].string if i + 1 < len(toks) else None
            if t.type == tokenize.NAME and t.string in self.REMOVED:
                hits.append(f'{where}: {t.string}')
            # adb.get_transaction( — the method upstream removed (#11367); adb.db.get_transaction stays
            if t.string == 'get_transaction' and i >= 2 and toks[i - 1].string == '.' and before == 'adb':
                hits.append(f'{where}: adb.get_transaction')
            # iface.blockchain as an attribute — upstream made the field private (iface._blockchain) and added the
            # getter iface.blockchain(): a stale attribute use reads a bound method, which compares unequal to every
            # chain and has no height(). Not it: a module path (`from .blockchain`, `from ..blockchain`,
            # `electrum.blockchain`) and the SPV verifier's own field `self.blockchain`
            if (t.type == tokenize.NAME and t.string == 'blockchain' and i >= 1 and toks[i - 1].string == '.'
                    and after != '(' and before not in ('from', '.', 'electrum')
                    and not (rel == self.VERIFIER and before == 'self')):
                hits.append(f'{where}: .blockchain')
        return hits

    def test_c9_no_removed_name_is_referenced(self):
        hits = []
        for dirpath, _dirs, files in os.walk(os.path.join(ROOT, 'electrum')):
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(dirpath, name)
                with open(path, 'rb') as f:
                    hits += self.hits_in(os.path.relpath(path, ROOT), self.tokens(f.readline))
        self.assertEqual([], hits)

    def test_c9_the_checks_see_each_stale_use(self):
        import io
        source = '\n'.join([
            'from .blockchain import Blockchain',                    # 1  a module path
            'from ..blockchain import hash_header',                  # 2  a module path
            'import electrum.blockchain',                            # 3  a module path
            'def f(self, iface, network, adb):',                     # 4
            '    a = iface.blockchain()',                            # 5  the getter
            '    b = iface.blockchain',                              # 6  STALE
            '    c = network.blockchain().height()',                 # 7  the network's method
            '    d = self.blockchain',                               # 8  STALE, except in verifier.py
            '    e = adb.get_transaction(1)',                        # 9  STALE
            '    g = adb.db.get_transaction(1)',                     # 10 stays
            '    h = retrieve_secret',                               # 11 STALE
            "    s = 'iface.blockchain'  # iface.blockchain",        # 12 a string and a comment: not read
            '',
        ]).encode()
        x, v = os.path.join('electrum', 'x.py'), self.VERIFIER
        got = {rel: self.hits_in(rel, self.tokens(io.BytesIO(source).readline)) for rel in (x, v)}
        self.assertEqual({
            x: [f'{x}:6: .blockchain', f'{x}:8: .blockchain', f'{x}:9: adb.get_transaction',
                f'{x}:11: retrieve_secret'],
            v: [f'{v}:6: .blockchain', f'{v}:9: adb.get_transaction', f'{v}:11: retrieve_secret'],
        }, got)
