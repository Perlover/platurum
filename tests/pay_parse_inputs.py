"""Platurum, track pay-parse (BR-566): the inputs the cells of the track share, and the sentences they expect.

- lnurl_of(url): a bech32 LNURL (LUD-01) made by a SECOND implementation of bech32 — the reference algorithm of BIP-173
  written out here, not electrum.segwit_addr / electrum.lnurl — in upper case, as LUD-01 says a QR code has it. It is
  proven on LUD-01's own example (LUD01, LUD01_URL: both copied from luds/01.md) by tests/test_payment_identifier.py.
- The URLs: invented hosts under .example (none is the owner's), the k1 values 32 bytes of a fixed pattern in hex.
- The sentences: literals written by hand (the plan's strings, plan pay-parse v1 + check E1, E6).
"""

_CHARSET = 'qpzry9x8gf2tvdw0s3jn54khce6mua7l'


def _polymod(values):
    gen = (0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3)
    chk = 1
    for v in values:
        b = chk >> 25
        chk = (chk & 0x1ffffff) << 5 ^ v
        for i in range(5):
            chk ^= gen[i] if ((b >> i) & 1) else 0
    return chk


def _checksum(hrp, data):
    values = [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp] + data
    pm = _polymod(values + [0] * 6) ^ 1
    return [(pm >> 5 * (5 - i)) & 31 for i in range(6)]


def _eight_to_five(data: bytes):
    acc = bits = 0
    out = []
    for value in data:
        acc = (acc << 8) | value
        bits += 8
        while bits >= 5:
            bits -= 5
            out.append((acc >> bits) & 31)
    if bits:
        out.append((acc << (5 - bits)) & 31)
    return out


def lnurl_of(url: str) -> str:
    data = _eight_to_five(url.encode('utf-8'))
    return ('lnurl1' + ''.join(_CHARSET[d] for d in data + _checksum('lnurl', data))).upper()


# luds/01.md: the example LNURL and the URL it encodes
LUD01 = ('LNURL1DP68GURN8GHJ7UM9WFMXJCM99E3K7MF0V9CXJ0M385EKVCENXC6R2C35XVUKXEFCV5MKVV34X5EKZD3EV56NYD3HXQURZEPEXEJXXEPNXSCRV'
         'WFNV9NXZCN9XQ6XYEFHVGCXXCMYXYMNSERXFQ5FNS')
LUD01_URL = 'https://service.com/api?q=3fc3645b439ce8e7f2553a69e5267081d96dcd340693afabe04be7b0ccd178df'

K1 = '5a' * 32
PAY_URL = 'https://pay.coffee.example/lnurlp/7'                       # a LNURL-pay (the server's tag decides)
WITHDRAW_URL = 'https://svc.example/lnurlw/9'                          # a LNURL-withdraw
# LUD-08 fast withdraw: a `tag` that is not `login` (check E10)
FAST_WITHDRAW_URL = ('https://svc.example/w?tag=withdrawRequest&k1=' + K1 + '&minWithdrawable=1000&maxWithdrawable=2000'
                     '&defaultDescription=x&callback=https%3A%2F%2Fsvc.example%2Fcb')
LOGIN_URL = 'https://auth.other.example/l?tag=login&k1=' + K1           # LUD-04
LOGIN_NO_PATH = 'https://site.example?tag=login&k1=' + K1               # LUD-04's own form: no path (check E4)
# an IDN host (decision E1, go-ahead N1): «кафе.example» and its ASCII form, the literal of tests/test_lnurl_success.py
# (the raw punycode codec, not the idna codec under test: 'кафе'.encode('punycode') == b'80akn5b')
LOGIN_IDN_URL = 'https://кафе.example/l?tag=login&k1=' + K1
IDN_ASCII = 'xn--80akn5b.example'

WEB_LINK = 'This is a web link, not a payment link. The app does not open web links.'
WEB_LINK_RU = 'Это веб-ссылка, а не платёжная. Приложение не открывает веб-ссылки.'


def login(host: str) -> str:
    return f'This is a login link (LNURL-auth) for {host}. Logging in to sites is not supported on the desktop yet.'


MISMATCH = 'The service answered with a different kind of request than this link names, so it was not opened.'
DUPLICATE = "Error parsing URI:\nDuplicate Key: 'lightning'"
