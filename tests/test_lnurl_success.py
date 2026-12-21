"""Platurum, track lnurl-success (BR-193 + BR-194; plan v1/v2 + E18-E26): the reply a Lightning-address / LNURL-pay service
sends with its invoice (LUD-09 / LUD-10 `successAction`), core side.

- P1 parse_success_action: every row of design-v2 §7 «До оплаты» and plan v2 D1' (falsy reply, whitespace base64, lone
  surrogates), the limits on both sides of each; an aes reply stored as the canonical base64 of its bytes (round 1, F-A1).
- P2 is_openable_url (a numeric host in any IPv4 form and an IPv6 literal never: round 1, F-A5), P3 is_own_host,
  P4 clean_service_text: hand tables.
- P5 success_action_view of an aes record: ciphertexts made ONCE outside the code with openssl (the command is below), the
  decrypted text, a wrong key, a non-UTF-8 plaintext, no preimage, an empty plaintext; the description cleaned (round 1,
  F-A7); the host the warning names is a plain host name of the link as shown, or none (round 1, F-A3/F-A4).
- P6 PaymentIdentifier._do_finalize through the REAL callback_lnurl (only Network.async_send_http_on_proxy is replaced):
  each refusal says our exact words, carries no server words, and leaves no invoice to pay (`bolt11` None); a reply the
  caller cannot show (the desktop's default) is refused with the main sentence alone — also through the PUBLIC
  finalize without the flag, as the desktop calls it (round 1, F-A6); a good reply is kept; an LNURL-withdraw callback
  with `successAction` passes.
- P7 the callback's log line: the kind and the field lengths, never the server's words.
- P8 the wallet's records (D4'/D5'): the pending record moves into the dict at save_invoice, a record of a payment made or
  under way is never replaced, the reverse side (unpaid / failed) is; deletion with an unpaid invoice, never with a paid /
  in-flight one, also without lnworker and for an invoice paid only by the wallet's paid cache; clear_invoices the same;
  the record survives closing and reopening the wallet file; the only caller of set_lnurl_pending is the QML parser
  (linter).
- P9 the history label (BR-194): the typed address, the callback's host for a bare LNURL, a written label wins, the
  labels dict and their export stay untouched.
- P12 WalletDB keeps an unknown top-level dict and the record dict through load -> dump (an older build sees the same);
  «Save» of an aes reply padded with whitespace grows the wallet file exactly as the unpadded reply (round 1, F-A1).
(The in-flight record after a restart, round 1 F-A2: tests/test_lnurl_success_inflight.py.)

openssl vectors (made once, in electrum-m3-qml:6.10, no network; K = 00..1f, IV = a0..af):
  printf '<plaintext>' | openssl enc -aes-256-cbc -K 000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f \
      -iv a0a1a2a3a4a5a6a7a8a9aaabacadaeaf -base64
Expected values: literals written by hand (the English texts of design-v2 §8, the hosts, the vectors above).
"""
import asyncio
import json
import os
import re
import tempfile
from unittest import mock

from electrum import lnurl
from electrum.bolt11 import BOLT11Addr, encode_bolt11_invoice
from electrum.bitcoin import COIN
from electrum.crypto import sha256
from electrum.invoices import Invoice, PR_PAID, PR_UNPAID, PR_INFLIGHT, PR_FAILED
from electrum.lnurl import (parse_success_action, LNURLSuccessActionError, is_openable_url, is_own_host,
                            clean_service_text, success_action_view, make_lnurl_pay_record, LNURL6Data)
from electrum.lnutil import LnFeatures, SENT
from electrum.lnworker import PaymentInfo
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType
from electrum.simple_config import SimpleConfig
from electrum.wallet_db import WalletDB
from electrum.wallet import restore_wallet_from_text, Wallet
from electrum.storage import WalletStorage

from . import ElectrumTestCase
from .explain_next_helpers import receive, address, mine, outside_address, spend

from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = bytes(range(32))
IV_B64 = 'oKGio6SlpqeoqaqrrK2urw=='            # a0 a1 ... af
CT_CODE = 'cWJlzlKQTthOBfbP0jSXAA=='           # 'QX7F-22KD-9M4P'
CT_EMPTY = 'YA0Ho7myxOQIIVPW0XB6pg=='          # ''
CT_NOT_UTF8 = '0CmJfk/uq+qp+GxIJCwGrg=='       # b'\xff\xfebad'
CT_BIDI = '8l121KauljIdKh/aok5FzQ=='           # 'a' U+202E 'b' CR LF 'c'
CT_CODE_OTHER_KEY = 'XZgjt4iECPtdpjGc59kYkg=='  # 'QX7F-22KD-9M4P' under the key 1f..00

REFUSAL = ('coffee.example sent a reply that the app cannot show. So that you do not pay for nothing, the payment was not '
           'sent and no money left your wallet. Let the recipient or the service know.')
UNKNOWN = 'The app does not know this kind of reply.'
DAMAGED = 'The reply of the service is damaged.'
CANARY = 'CANARY-lnurl-7c1f'


def b64(n: int) -> str:
    import base64
    return base64.b64encode(bytes(n)).decode()


def ln_invoice(*, amount_msat=1_000_000, preimage=None, fallback=None, description_hash=False) -> str:
    """a real BOLT-11 invoice of a made-up node, with the payment hash of `preimage`; `description_hash`: as an LNURL
    service makes it (LUD-06: the hash of its metadata, no description)"""
    preimage = preimage or os.urandom(32)
    desc = ('h', sha256(b'[["text/plain","coffee"]]')) if description_hash else ('d', 'lnurl-success')
    tags = [desc, ('c', 144), ('x', 3600),
            ('9', LnFeatures.VAR_ONION_REQ | LnFeatures.PAYMENT_SECRET_REQ)]
    if fallback:
        tags.append(('f', fallback))
    lnaddr = BOLT11Addr(paymenthash=sha256(preimage), amount=Decimal(amount_msat) / (COIN * 1000), tags=tags,
                        date=int(__import__('time').time()), payment_secret=os.urandom(32))
    return encode_bolt11_invoice(lnaddr, os.urandom(32))


class TestParse(ElectrumTestCase):
    """P1"""

    def test_nothing_to_show(self):
        for value in (None, {}, '', [], False, 0):
            with self.subTest(value=value):
                self.assertIsNone(parse_success_action(value))
        for value in ({'tag': 'message'}, {'tag': 'message', 'message': ''}, {'tag': 'message', 'message': 7},
                      {'tag': 'url', 'description': 'd'}, {'tag': 'url', 'url': ''}, {'tag': 'url', 'url': ['x']}):
            with self.subTest(value=value):
                self.assertIsNone(parse_success_action(value))

    def test_good_replies(self):
        self.assertEqual({'tag': 'message', 'message': 'Thanks! Order 4217'},
                         parse_success_action({'tag': 'message', 'message': 'Thanks! Order 4217'}))
        self.assertEqual({'tag': 'url', 'description': 'Your receipt', 'url': 'https://coffee.example/o/4217'},
                         parse_success_action({'tag': 'url', 'description': 'Your receipt',
                                               'url': 'https://coffee.example/o/4217'}))
        self.assertEqual({'tag': 'url', 'description': '', 'url': 'https://coffee.example/o'},
                         parse_success_action({'tag': 'url', 'url': 'https://coffee.example/o'}))
        self.assertEqual({'tag': 'url', 'description': '', 'url': 'https://coffee.example/o'},
                         parse_success_action({'tag': 'url', 'description': 5, 'url': 'https://coffee.example/o'}))
        self.assertEqual({'tag': 'aes', 'description': 'Drink code', 'ciphertext': CT_CODE, 'iv': IV_B64},
                         parse_success_action({'tag': 'aes', 'description': 'Drink code', 'ciphertext': CT_CODE,
                                               'iv': IV_B64}))

    def test_unknown(self):
        for value in ('x', [1], True, 1, {'message': 'hi'}, {'tag': 'foo', 'message': 'hi'}, {'tag': 7},
                      {'tag': ['message']}, {'tag': 'MESSAGE', 'message': 'hi'}):
            with self.subTest(value=value):
                with self.assertRaises(LNURLSuccessActionError) as cm:
                    parse_success_action(value)
                self.assertEqual('unknown', cm.exception.reason)

    def test_damaged(self):
        long_ = 'x' * 4097
        rows = [
            {'tag': 'message', 'message': long_},
            {'tag': 'url', 'description': long_, 'url': 'https://coffee.example/'},
            {'tag': 'url', 'description': 'd', 'url': 'https://coffee.example/' + 'a' * 4074},   # 4097 code points
            {'tag': 'aes', 'description': long_, 'ciphertext': CT_CODE, 'iv': IV_B64},
            {'tag': 'aes', 'ciphertext': 'not*base64', 'iv': IV_B64},
            {'tag': 'aes', 'ciphertext': CT_CODE, 'iv': '***'},
            {'tag': 'aes', 'ciphertext': CT_CODE},
            {'tag': 'aes', 'iv': IV_B64},
            {'tag': 'aes', 'ciphertext': 5, 'iv': IV_B64},
            {'tag': 'aes', 'ciphertext': CT_CODE, 'iv': b64(15)},
            {'tag': 'aes', 'ciphertext': CT_CODE, 'iv': b64(17)},
            {'tag': 'aes', 'ciphertext': '', 'iv': IV_B64},
            {'tag': 'aes', 'ciphertext': b64(17), 'iv': IV_B64},
            {'tag': 'aes', 'ciphertext': b64(8208), 'iv': IV_B64},
            {'tag': 'aes', 'ciphertext': 'cWJlzlKQTthOBfbP0jSXAA==é', 'iv': IV_B64},
            {'tag': 'aes', 'ciphertext': '\ud800', 'iv': IV_B64},
        ]
        for value in rows:
            with self.subTest(value=str(value)[:80]):
                with self.assertRaises(LNURLSuccessActionError) as cm:
                    parse_success_action(value)
                self.assertEqual('damaged', cm.exception.reason)

    def test_limits_themselves_pass(self):
        at = 'x' * 4096
        self.assertEqual(at, parse_success_action({'tag': 'message', 'message': at})['message'])
        url = 'https://coffee.example/' + 'a' * 4073   # 4096 code points
        self.assertEqual(url, parse_success_action({'tag': 'url', 'description': at, 'url': url})['url'])
        self.assertEqual('aes', parse_success_action({'tag': 'aes', 'ciphertext': b64(8192), 'iv': b64(16)})['tag'])
        self.assertEqual('aes', parse_success_action({'tag': 'aes', 'ciphertext': b64(32), 'iv': b64(16)})['tag'])

    def test_whitespace_in_base64_stored_canonical(self):
        # round 1, F-A1: what is stored is the canonical base64 of the decoded bytes (the openssl vectors themselves),
        # so the stored size follows the decoded limits, not the whitespace a server pads its reply with
        wrapped = 'cWJlzlKQ\nTthOBfbP\r\n0jSX AA==\t'
        a = parse_success_action({'tag': 'aes', 'ciphertext': wrapped, 'iv': ' oKGio6Sl\npqeoqaqrrK2urw== '})
        self.assertEqual((CT_CODE, IV_B64), (a['ciphertext'], a['iv']))
        view = success_action_view({'domain': 'coffee.example', 'action': a}, KEY)
        self.assertEqual('QX7F-22KD-9M4P', view['text'])

    def test_lone_surrogates_become_fffd(self):
        self.assertEqual({'tag': 'message', 'message': 'a�b'},
                         parse_success_action({'tag': 'message', 'message': 'a\ud800b'}))
        self.assertEqual({'tag': 'url', 'description': '�', 'url': 'https://coffee.example/�'},
                         parse_success_action({'tag': 'url', 'description': '\udfff',
                                               'url': 'https://coffee.example/\ud800'}))
        # a valid pair (JSON "😀") arrives as one character and stays
        self.assertEqual('\U0001F600', parse_success_action(json.loads('{"tag": "message", "message": "\\ud83d\\ude00"}'))['message'])
        # what is stored encodes (the record goes to the wallet file, the text to the QR code)
        a = parse_success_action(json.loads('{"tag": "message", "message": "x\\ud800y"}'))
        self.assertEqual(b'x\xef\xbf\xbdy', a['message'].encode('utf-8'))


class TestLinkAndText(ElectrumTestCase):
    """P2, P3, P4"""

    def test_openable(self):
        rows = [
            ('https://coffee.example/x', True), ('HTTPS://Coffee.Example/x?a=1&b=%2F#f', True),
            ('https://coffee.example:8443/x', True), ('https://xn--80aqu.example/', True),
            ('http://abc.onion/x', True), ('https://1.2.3.4/', False),
            # round 1, F-A5: a numeric host — every form a browser reads as an IPv4 address (the last label all digits,
            # or 0x + hex digits) and an IPv6 literal — is not openable; a host that only begins with digits or 0x is
            ('https://0x7f000001/', False), ('https://2130706433/', False), ('https://0177.0.0.1/', False),
            ('https://a.0x/', False), ('https://[2001:db8::1]/', False), ('https://1.2.3.4.example/', True),
            ('https://0xcafe.example/', True), ('https://shop.xn--p1ai/', True), ('https://4217.example/x', True),
            ('http://coffee.example', False), ('intent://x.onion/#Intent;end', False), ('javascript:alert(1)', False),
            ('file:///etc/hosts', False), ('tel:123', False), ('https://a@b.example/', False),
            ('https://coffee.example/a b', False), ('https://coffee.example/‮', False),
            ('https://coffee.example/​', False), ('https://coffee.example/\x07', False), ('https:///p', False),
            ('https://coffee.example\\@other.example/', False), ('https://good.example\\evil.example/', False),
            ('https://кафе.example/', False), ('https://coffee.example:99999/', False), ('https://[::1]/', False),
            ('https://coffee.example/�', True), ('https://coffee.example/\ud800', False), ('', False),
        ]
        for url, expected in rows:
            with self.subTest(url=url):
                self.assertIs(expected, is_openable_url(url))

    def test_own_host(self):
        own = ('coffee.example', 'pay.cb.example')
        rows = [('coffee.example', True), ('pay.coffee.example', True), ('COFFEE.EXAMPLE', True),
                ('sub.pay.cb.example', True), ('pay.cb.example', True), ('evilcoffee.example', False),
                ('cb.example', False), ('other.example', False), ('coffee.example.evil', False), ('', False)]
        for host, expected in rows:
            with self.subTest(host=host):
                self.assertIs(expected, is_own_host(host, own))

    def test_clean(self):
        rows = [('‮abc⁦', 'abc'), ('a\r\nb\rc\nd', 'a\nb\nc\nd'), ('a\x00b\x07c\x1b', 'abc'),
                ('a\tb', 'ab'), ('‎‏x‪‫‬‭⁧⁨⁩', 'x'),
                ('Спасибо!\nЗаказ №4217', 'Спасибо!\nЗаказ №4217'), ('x\ud800', 'x�')]
        for raw, expected in rows:
            with self.subTest(raw=raw):
                self.assertEqual(expected, clean_service_text(raw))


def _record(action, *, domain='coffee.example', callback_host='pay.cb.example'):
    return {'v': 1, 'address': 'pay@coffee.example', 'domain': domain, 'callback_host': callback_host, 'action': action}


class TestView(ElectrumTestCase):
    """P5 and the display map"""

    def aes(self, ct, description='Drink code'):
        return _record({'tag': 'aes', 'description': description, 'ciphertext': ct, 'iv': IV_B64})

    def test_aes_decrypted(self):
        v = success_action_view(self.aes(CT_CODE), KEY)
        self.assertEqual(('aes', 'coffee.example', 'Drink code', 'QX7F-22KD-9M4P', True, False, ''),
                         (v['kind'], v['domain'], v['description'], v['text'], v['qr'], v['failed'], v['preimage']))

    def test_aes_cleaned(self):
        self.assertEqual('ab\nc', success_action_view(self.aes(CT_BIDI), KEY)['text'])

    def test_aes_failures(self):
        other = bytes(range(31, -1, -1))
        for name, ct, key, expected_preimage in (
                ('wrong key', CT_CODE, other, other.hex()),
                ('other key data', CT_CODE_OTHER_KEY, KEY, KEY.hex()),
                ('not utf-8', CT_NOT_UTF8, KEY, KEY.hex()),
                ('no preimage', CT_CODE, None, '')):
            with self.subTest(name):
                v = success_action_view(self.aes(ct), key)
                self.assertEqual(('aes', True, '', expected_preimage), (v['kind'], v['failed'], v['text'], v['preimage']))

    def test_empty_shows_nothing(self):
        self.assertEqual({}, success_action_view(self.aes(CT_EMPTY), KEY))
        self.assertEqual({}, success_action_view(_record({'tag': 'message', 'message': '‮\x07 \n'}), None))
        self.assertEqual({}, success_action_view(_record(None), None))
        self.assertEqual({}, success_action_view(None, None))
        self.assertEqual({}, success_action_view(_record({'tag': 'other', 'message': 'x'}), None))

    def test_message(self):
        v = success_action_view(_record({'tag': 'message', 'message': 'Thanks!‮\r\nOrder 4217'}), None)
        self.assertEqual(('message', 'Thanks!\nOrder 4217', True), (v['kind'], v['text'], v['qr']))

    def test_qr_limit_in_utf8_bytes(self):
        self.assertIs(True, success_action_view(_record({'tag': 'message', 'message': 'я' * 300}), None)['qr'])
        self.assertIs(False, success_action_view(_record({'tag': 'message', 'message': 'я' * 300 + 'x'}), None)['qr'])
        self.assertIs(True, success_action_view(_record({'tag': 'message', 'message': 'x' * 600}), None)['qr'])
        self.assertIs(False, success_action_view(_record({'tag': 'message', 'message': 'x' * 601}), None)['qr'])

    def test_links(self):
        rows = [
            # url, openable, foreign host
            ('https://coffee.example/order/4217?t=a%2Fb', True, ''),
            ('https://shop.pay.cb.example/r', True, ''),
            ('https://other.example/r', True, 'other.example'),
            ('https://evilcoffee.example/r', True, 'evilcoffee.example'),
            ('http://coffee.example/r', False, ''),
            ('intent://x.onion/#Intent;end', False, 'x.onion'),
            ('javascript:alert(1)', False, ''),
            ('https://кафе.example/', False, 'xn--80akn5b.example'),   # 'кафе'.encode('punycode') == b'80akn5b'
        ]
        for url, openable, foreign in rows:
            with self.subTest(url=url):
                v = success_action_view(_record({'tag': 'url', 'description': 'Receipt', 'url': url}), None)
                self.assertEqual(('url', url, openable, url if openable else '', foreign),
                                 (v['kind'], v['text'], v['openable'], v['url'], v['foreignHost']))

    def test_the_warning_names_a_plain_host(self):
        # round 1, F-A3/F-A4 (= B-8): the host the warning sentence names (QML `.arg`) is the host of the link AS SHOWN
        # (its invisible marks removed, as in the text) and only a plain ASCII host name - letters, digits, '-', '.';
        # a host that is not one even then gets no warning sentence (such a link is never openable: no «Open»)
        rows = [
            # url, the text shown, foreign host
            ('https://%2/x', 'https://%2/x', ''),
            ('https://%1/x', 'https://%1/x', ''),
            ('https://a%1b%2c.example/x', 'https://a%1b%2c.example/x', ''),
            ('https://evil\u202e.example/x', 'https://evil.example/x', 'evil.example'),
            ('https://ev\x07il\u2066.example/x', 'https://evil.example/x', 'evil.example'),
            ('https://coffee\u202e.example/x', 'https://coffee.example/x', ''),     # the service's own host once shown
            ('https://evil_shop.example/x', 'https://evil_shop.example/x', ''),
            ('https://1.2.3.4/x', 'https://1.2.3.4/x', '1.2.3.4'),
            ('https://0x7f000001/x', 'https://0x7f000001/x', '0x7f000001'),
        ]
        for url, text, foreign in rows:
            with self.subTest(url=url):
                v = success_action_view(_record({'tag': 'url', 'description': 'Receipt', 'url': url}), None)
                self.assertEqual((text, False, foreign), (v['text'], v['openable'], v['foreignHost']))

    def test_description_cleaned(self):
        # round 1, F-A7: the service's description is cleaned as its other words (marks of direction and control
        # characters removed, CR LF -> LF), for a link and for a code
        url = success_action_view(_record({'tag': 'url', 'description': 'Your\u202e receipt\x07\r\nno. 7',
                                           'url': 'https://coffee.example/r'}), None)
        aes = success_action_view(self.aes(CT_CODE, description='Drink\u2066 code\u200e'), KEY)
        self.assertEqual(('Your receipt\nno. 7', 'Drink code'), (url['description'], aes['description']))


class TestRecordFields(ElectrumTestCase):
    """the record's own fields from literals (E12)"""

    def test_address_record(self):
        r = make_lnurl_pay_record(address='Pay@Coffee.Example', lnurl_url='https://coffee.example/.well-known/lnurlp/pay',
                                  callback_url='https://u@Pay.CB.example:8443/cb?x=1', action=None)
        self.assertEqual({'v': 1, 'address': 'pay@coffee.example', 'domain': 'coffee.example',
                          'callback_host': 'pay.cb.example', 'action': None}, r)

    def test_bare_lnurl_record(self):
        r = make_lnurl_pay_record(address=None, lnurl_url='https://u@shop.example:8443/l',
                                  callback_url='https://cb.shop.example/cb', action={'tag': 'message', 'message': 'm'})
        self.assertEqual({'v': 1, 'address': '', 'domain': 'shop.example', 'callback_host': 'cb.shop.example',
                          'action': {'tag': 'message', 'message': 'm'}}, r)

    def test_idn_host(self):
        r = make_lnurl_pay_record(address=None, lnurl_url='https://кафе.example/l', callback_url='https://кафе.example/c',
                                  action=None)
        # the raw punycode codec (not the idna codec under test): 'кафе'.encode('punycode') == b'80akn5b'
        self.assertEqual(('xn--80akn5b.example', 'xn--80akn5b.example'), (r['domain'], r['callback_host']))


class _Http:
    """the network call of lnurl.callback_lnurl, replaced: returns `reply` (an object -> JSON) and records the call"""
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    async def __call__(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs.get('params')))
        return json.dumps(self.reply)


class TestFinalize(ElectrumTestCase):
    """P6, P7"""

    def pi(self, text='pay@coffee.example'):
        pi = PaymentIdentifier(None, text)
        if pi.emaillike:
            pi.lnurl = 'https://coffee.example/.well-known/lnurlp/pay'
            pi._type = PaymentIdentifierType.LNADDR
        else:
            pi._type = PaymentIdentifierType.LNURLP
        pi.lnurl_data = LNURL6Data(callback_url='https://pay.cb.example/cb', max_sendable_sat=10_000,
                                   min_sendable_sat=1, metadata_plaintext='', comment_allowed=0)
        pi.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
        return pi

    async def finalize(self, success_action, *, can_show=True, text='pay@coffee.example', omit=False):
        reply = {'pr': ln_invoice(amount_msat=1_000_000)}
        if not omit:
            reply['successAction'] = success_action
        http = _Http(reply)
        pi = self.pi(text)
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
            await pi._do_finalize(amount_sat=1000, can_show_success_action=can_show)
        self.assertEqual(1, len(http.calls))  # the real callback_lnurl went out once
        return pi

    async def test_paid_normally(self):
        for value, omit in ((None, True), (None, False), ({}, False), ('', False), ([], False), (False, False)):
            with self.subTest(value=value, omit=omit):
                pi = await self.finalize(value, omit=omit, can_show=False)
                self.assertEqual((PaymentIdentifierState.AVAILABLE, None, None),
                                 (pi.state, pi.error, pi.lnurl_success_action))
                self.assertIsNotNone(pi.bolt11)

    async def test_good_reply_is_kept(self):
        pi = await self.finalize({'tag': 'message', 'message': CANARY})
        self.assertEqual((PaymentIdentifierState.AVAILABLE, {'tag': 'message', 'message': CANARY}),
                         (pi.state, pi.lnurl_success_action))

    async def test_refusals(self):
        rows = [
            ({'tag': 'foo', 'message': CANARY}, UNKNOWN), ([CANARY], UNKNOWN), ({'message': CANARY}, UNKNOWN),
            (CANARY, UNKNOWN),
            ({'tag': 'aes', 'description': CANARY, 'ciphertext': CANARY, 'iv': IV_B64}, DAMAGED),
            ({'tag': 'aes', 'ciphertext': CT_CODE, 'iv': b64(15)}, DAMAGED),
            ({'tag': 'aes', 'ciphertext': b64(17), 'iv': IV_B64}, DAMAGED),
            ({'tag': 'message', 'message': CANARY + 'x' * 4096}, DAMAGED),
        ]
        for value, reason in rows:
            with self.subTest(value=str(value)[:60]):
                pi = await self.finalize(value)
                self.assertEqual((PaymentIdentifierState.ERROR, REFUSAL + '\n\n' + reason, None, None),
                                 (pi.state, pi.error, pi.bolt11, pi.lnurl_success_action))
                self.assertNotIn(CANARY, pi.error)
                self.assertNotIn('LNURL request encountered error', pi.error)

    async def test_a_caller_that_cannot_show_refuses(self):
        for value in ({'tag': 'message', 'message': 'm'}, {'tag': 'url', 'url': 'https://coffee.example/'},
                      {'tag': 'aes', 'ciphertext': CT_CODE, 'iv': IV_B64}):
            with self.subTest(tag=value['tag']):
                pi = await self.finalize(value, can_show=False)
                self.assertEqual((PaymentIdentifierState.ERROR, REFUSAL, None), (pi.state, pi.error, pi.bolt11))

    async def test_the_desktop_door_refuses(self):
        # round 1, F-A6 (Reviewer A's closing cell): the desktop calls the PUBLIC finalize without the flag
        # (gui/qt/send_tab.py: pi.finalize(amount_sat=…, comment=…, on_finished=…)), so finalize's own default decides;
        # a reply without successAction through the same door is the control (the door itself pays)
        for name, reply_action in (('message', {'tag': 'message', 'message': 'm'}),
                                   ('aes', {'tag': 'aes', 'ciphertext': CT_CODE, 'iv': IV_B64}), ('none', None)):
            with self.subTest(name):
                preimage = os.urandom(32)
                reply = {'pr': ln_invoice(amount_msat=1_000_000, preimage=preimage)}
                if reply_action is not None:
                    reply['successAction'] = reply_action
                http = _Http(reply)
                pi = self.pi()
                done = asyncio.get_running_loop().create_future()
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
                    pi.finalize(amount_sat=1000, comment=None, on_finished=done.set_result)
                    await asyncio.wait_for(done, 10)
                expected = ((PaymentIdentifierState.AVAILABLE, None, sha256(preimage).hex()) if name == 'none'
                            else (PaymentIdentifierState.ERROR, REFUSAL, None))
                self.assertEqual(expected, (pi.state, pi.error, pi.bolt11.get_id() if pi.bolt11 else None))

    async def test_refusal_names_the_bare_lnurl_host(self):
        pi = self.pi('lnurlp://shop.example/l')
        pi.lnurl = 'https://u@Shop.Example:8443/l'
        http = _Http({'pr': ln_invoice(amount_msat=1_000_000), 'successAction': {'tag': 'x'}})
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
            await pi._do_finalize(amount_sat=1000, can_show_success_action=True)
        self.assertEqual(REFUSAL.replace('coffee.example', 'shop.example') + '\n\n' + UNKNOWN, pi.error)

    async def test_withdraw_callback_passes(self):
        http = _Http({'status': 'OK', 'successAction': {'tag': 'message', 'message': CANARY}})
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
            await lnurl.request_lnurl_withdraw_callback('https://pay.cb.example/w', 'k1', ln_invoice())
        self.assertEqual(1, len(http.calls))

    async def test_the_log_line(self):
        http = _Http({'pr': 'lnbc1', 'successAction': {'tag': 'url', 'description': CANARY, 'url': CANARY + 'u'}})
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
            with self.assertLogs('electrum.lnurl', level='DEBUG') as logs:
                await lnurl.callback_lnurl('https://pay.cb.example/cb', params={})
        line = [x for x in logs.output if 'lnurl response' in x]
        self.assertEqual(1, len(line), logs.output)
        self.assertNotIn(CANARY, line[0])
        self.assertIn("successAction=tag=url lengths={'description': 17, 'url': 18}", line[0])
        http.reply = {'pr': 'lnbc1', 'successAction': {'tag': CANARY}}
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=http):
            with self.assertLogs('electrum.lnurl', level='DEBUG') as logs:
                await lnurl.callback_lnurl('https://pay.cb.example/cb', params={})
        self.assertNotIn(CANARY, '\n'.join(logs.output))
        self.assertIn('successAction=tag=other lengths={}', '\n'.join(logs.output))


class _WalletKit(ElectrumTestCase):
    TESTNET = True

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.me = self.create_mock_lnwallet(name='me')
        self.wallet = self.me.wallet

    def invoice(self, **kw):
        return Invoice.from_bech32(ln_invoice(**kw))

    def records(self):
        return self.wallet.db.get_dict('platurum_lnurl_pay_records')

    def sent_info(self, inv, status):
        self.me.save_payment_info(PaymentInfo(payment_hash=bytes.fromhex(inv.get_id()), amount_msat=1_000_000,
                                              direction=SENT, status=PR_UNPAID, min_final_cltv_delta=144,
                                              expiry_delay=3600, invoice_features=LnFeatures(0)))
        if status != PR_UNPAID:
            self.me.set_invoice_status(inv.get_id(), status)

    def failed(self, inv):
        self.me.logs[inv.get_id()] = []   # an LN attempt that failed (lnworker.get_invoice_status: PR_FAILED)


A = _record({'tag': 'message', 'message': 'first'})
B = _record({'tag': 'message', 'message': 'second'})


class TestRecords(_WalletKit):
    """P8"""

    async def test_pending_moves_at_save(self):
        inv = self.invoice()
        key = inv.get_id()
        self.wallet.set_lnurl_pending(key, A)
        self.assertEqual(({}, A), (dict(self.records()), self.wallet.get_lnurl_record(key)))
        self.wallet.save_invoice(inv)
        self.assertEqual(({key: A}, {}), (json.loads(json.dumps(self.records())), self.wallet._lnurl_pending))
        self.wallet.save_invoice(inv)   # the pay door after «Save»: nothing pending, the record stays
        self.assertEqual({key: A}, json.loads(json.dumps(self.records())))

    async def test_not_saved_leaves_nothing_stored(self):
        inv = self.invoice()
        self.wallet.set_lnurl_pending(inv.get_id(), A)
        self.assertEqual({}, dict(self.records()))
        other = self.invoice()
        self.wallet.save_invoice(other)
        self.assertEqual({}, dict(self.records()))

    async def test_never_overwritten_when_paid_or_under_way(self):
        for status in (PR_PAID, PR_INFLIGHT):
            with self.subTest(status=status):
                inv = self.invoice()
                key = inv.get_id()
                self.wallet.set_lnurl_pending(key, A)
                self.wallet.save_invoice(inv)
                self.sent_info(inv, status)
                self.wallet.set_lnurl_pending(key, B)
                self.wallet.save_invoice(inv)
                self.assertEqual(A, json.loads(json.dumps(self.records()[key])))

    async def test_replaced_when_unpaid_or_failed(self):
        for failed in (False, True):
            with self.subTest(failed=failed):
                inv = self.invoice()
                key = inv.get_id()
                self.wallet.set_lnurl_pending(key, A)
                self.wallet.save_invoice(inv)
                if failed:
                    self.failed(inv)
                self.wallet.set_lnurl_pending(key, B)
                self.wallet.save_invoice(inv)
                self.assertEqual(B, json.loads(json.dumps(self.records()[key])))

    def saved(self, **kw):
        inv = self.invoice(**kw)
        self.wallet.set_lnurl_pending(inv.get_id(), A)
        self.wallet.save_invoice(inv)
        return inv

    async def test_delete(self):
        unpaid, failed, paid, inflight = self.saved(), self.saved(), self.saved(), self.saved()
        self.failed(failed)
        self.sent_info(paid, PR_PAID)
        self.sent_info(inflight, PR_INFLIGHT)
        pending_only = self.invoice()
        self.wallet.save_invoice(pending_only)
        self.wallet.set_lnurl_pending(pending_only.get_id(), B)   # a newer reply waiting for the same invoice
        for inv in (unpaid, failed, paid, inflight, pending_only):
            self.wallet.delete_invoice(inv.get_id())
        self.assertEqual(sorted([paid.get_id(), inflight.get_id()]), sorted(self.records().keys()))
        self.assertEqual({}, self.wallet._lnurl_pending)

    async def test_delete_without_lnworker(self):
        inv = self.saved()
        lnworker, self.wallet.lnworker = self.wallet.lnworker, None
        try:
            self.wallet.delete_invoice(inv.get_id())
        finally:
            self.wallet.lnworker = lnworker
        self.assertEqual({}, dict(self.records()))

    async def test_paid_only_by_the_cache_keeps_the_record(self):
        # an LN invoice paid by its fallback address on-chain (mined), its PAID in the wallet's paid cache only: the LN
        # attempt is marked failed afterwards (lnworker says FAILED); D5' computes the status before the cache entry
        # is dropped (E22)
        for door in ('delete_invoice', 'clear_invoices'):
            with self.subTest(door=door):
                coin = receive(self.wallet, 200_000, address(self.wallet, 0), height=599_000)
                inv = self.saved(amount_msat=50_000_000, fallback=outside_address())
                tx = spend(self.wallet, coin, out_value=50_000, fee=1_000)
                mine(self.wallet, tx.txid(), 600_000)
                self.wallet._update_onchain_invoice_paid_detection([inv.get_id()])
                self.failed(inv)
                self.assertEqual(PR_PAID, self.wallet.get_invoice_status(inv))
                self.assertEqual(PR_FAILED, self.me.get_invoice_status(inv))
                if door == 'delete_invoice':
                    self.wallet.delete_invoice(inv.get_id())
                else:
                    self.wallet.clear_invoices()
                self.assertIn(inv.get_id(), self.records())
                self.records().clear()

    async def test_clear_invoices(self):
        unpaid, paid, inflight = self.saved(), self.saved(), self.saved()
        self.sent_info(paid, PR_PAID)
        self.sent_info(inflight, PR_INFLIGHT)
        self.wallet.clear_invoices()
        self.assertEqual(sorted([paid.get_id(), inflight.get_id()]), sorted(self.records().keys()))

    async def test_label(self):
        """P9 (BR-194)"""
        inv = self.invoice()
        key = inv.get_id()
        self.assertEqual('', self.wallet.get_label_for_rhash(key))
        self.wallet.set_lnurl_pending(key, _record(None))
        self.assertEqual('', self.wallet.get_label_for_rhash(key))   # not before the invoice is saved
        self.wallet.save_invoice(inv)
        self.assertEqual('pay@coffee.example', self.wallet.get_label_for_rhash(key))
        bare = self.invoice()
        self.wallet.set_lnurl_pending(bare.get_id(), dict(_record(None), address=''))
        self.wallet.save_invoice(bare)
        self.assertEqual('pay.cb.example', self.wallet.get_label_for_rhash(bare.get_id()))
        self.wallet.set_label(key, 'Coffee for the team')
        self.assertEqual('Coffee for the team', self.wallet.get_label_for_rhash(key))
        self.assertEqual({key: 'Coffee for the team'}, {k: v for k, v in self.wallet.get_all_labels().items()
                                                        if k in (key, bare.get_id())})
        path = os.path.join(tempfile.mkdtemp(dir=self.unittest_base_path), 'labels.json')
        self.wallet.export_labels(path)
        exported = json.load(open(path))
        self.assertEqual(('Coffee for the team', False), (exported.get(key), bare.get_id() in exported))

    def test_set_lnurl_pending_has_one_caller(self):
        """linter (P8f): only the mobile GUI makes a pending record — its parser (the classic screens) and, since BR-676,
        the LNURL-pay page's press (qelnurlpay.py, plan lnurl-pay-page v2 D3); the desktop and the other doors never do"""
        callers = []
        for base, _dirs, files in os.walk(os.path.join(ROOT, 'electrum')):
            for f in files:
                if f.endswith('.py'):
                    p = os.path.join(base, f)
                    for i, line in enumerate(open(p, encoding='utf-8'), 1):
                        if 'set_lnurl_pending(' in line and 'def set_lnurl_pending' not in line:
                            callers.append(os.path.relpath(p, ROOT))
        self.assertEqual(['electrum/gui/qml/qeinvoice.py', 'electrum/gui/qml/qelnurlpay.py'], sorted(callers))


class TestWalletFile(ElectrumTestCase):
    """P8d (Save -> the wallet file closed and opened again -> the pay door) and P12"""
    TESTNET = True

    async def test_record_survives_reopening(self):
        path = os.path.join(tempfile.mkdtemp(dir=self.unittest_base_path), 'w')
        config = SimpleConfig({'electrum_path': os.path.dirname(path)})
        wallet = restore_wallet_from_text('9dk', path=path, config=config, gap_limit=2)['wallet']
        inv = Invoice.from_bech32(ln_invoice())
        key = inv.get_id()
        wallet.set_lnurl_pending(key, A)
        wallet.save_invoice(inv)          # «Save»
        await wallet.stop()
        storage = WalletStorage(path)
        db = WalletDB(storage.read(), storage=storage, upgrade=True)
        again = Wallet(db, config=config)
        self.assertEqual(A, json.loads(json.dumps(again.get_lnurl_record(key))))
        again.save_invoice(again.get_invoice(key))   # the pay door, after the restart (nothing pending)
        self.assertEqual(A, json.loads(json.dumps(again.get_lnurl_record(key))))
        self.assertEqual('pay@coffee.example', again.get_label_for_rhash(key))

    async def test_a_padded_reply_stores_what_an_unpadded_one_does(self):
        # round 1, F-A1 (Reviewer A's probe): an aes reply whose base64 a server pads with whitespace (accepted, D1'(b))
        # is stored as the canonical base64 of its bytes: «Save» of it grows the wallet file exactly as «Save» of the
        # same reply without the padding (the control, measured in this cell), and the record read back from the
        # reopened file holds the openssl vectors themselves
        grown, stored = [], []
        for pad in (0, 2_000_000):
            path = os.path.join(tempfile.mkdtemp(dir=self.unittest_base_path), 'w')
            config = SimpleConfig({'electrum_path': os.path.dirname(path)})
            wallet = restore_wallet_from_text('9dk', path=path, config=config, gap_limit=2)['wallet']
            wallet.save_db()
            before = os.path.getsize(path)
            action = parse_success_action({'tag': 'aes', 'description': 'd', 'ciphertext': CT_CODE + ' ' * pad,
                                           'iv': IV_B64 + '\n' * pad})
            inv = Invoice.from_bech32(ln_invoice(preimage=KEY))
            wallet.set_lnurl_pending(inv.get_id(), make_lnurl_pay_record(
                address='pay@coffee.example', lnurl_url='https://coffee.example/.well-known/lnurlp/pay',
                callback_url='https://coffee.example/cb', action=action))
            wallet.save_invoice(inv)          # «Save» (the pay door stores it the same way)
            await wallet.stop()
            grown.append(os.path.getsize(path) - before)
            storage = WalletStorage(path)
            again = Wallet(WalletDB(storage.read(), storage=storage, upgrade=True), config=config)
            stored.append(json.loads(json.dumps(again.get_lnurl_record(inv.get_id())['action'])))
        aes = {'tag': 'aes', 'description': 'd', 'ciphertext': CT_CODE, 'iv': IV_B64}
        self.assertEqual(([aes, aes], grown[0]), (stored, grown[1]))

    def test_unknown_top_level_dict_is_kept(self):
        data = {'seed_version': 75, 'platurum_lnurl_pay_records': {'ab' * 32: A},  # upstream-490: FINAL is 75
                'some_future_dict': {'k': {'nested': [1, 'x/y']}}}
        db = WalletDB(json.dumps(data), storage=None, upgrade=False)
        out = json.loads(db.dump())
        self.assertEqual(({'ab' * 32: A}, {'k': {'nested': [1, 'x/y']}}),
                         (out['platurum_lnurl_pay_records'], out['some_future_dict']))
