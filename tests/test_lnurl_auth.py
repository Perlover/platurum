"""Platurum, track lnurl-auth (BR-567), cell C1 of plan v2: the key of a site (LUD-05), the login link (LUD-04, plan D3)
and who can log in (plan D2) — electrum/lnurl_auth.py, pure (no network, no Qt).

- LUD-05's own test vector: hashingPrivKey and `site.com` give the four uint32 the standard prints.
- A SECOND implementation of the whole derivation, written here from the standards alone (Electrum's seed words to the
  BIP32 seed by PBKDF2, BIP32's master key and private child derivation over secp256k1 in plain Python, LUD-05's
  path): itself checked first on BIP32's test vector 1, then compared with the key the product signs with, for a
  standard and a segwit seed of the existing wallet cells, two domains, with and without extension words; the
  product's signature verifies against that key.
- One seed restored as two wallets (two files): the same key for a domain; another domain, seed or extension words:
  another key.
- parse_login: every refusal of plan D3 and check E4 / N2 / N13 (a bad k1, userinfo, a host that is not a plain
  domain, an IP, a bad port, a host whose IDNA forms differ) and what passes (upper case, a trailing dot, an IDN, a
  port, fullwidth letters); the action.
- can_log_in over the stored shapes of plan D2: the two that can, each of the others that cannot.
- C5 (plan D6): `run_electrum <login link>` exits 1 with the desktop sentence, not «unknown command».
- BR-599 (plan bip39-auth v2, E8): the second implementation's BIP39 half (PBKDF2 of the NFKD words, salt 'mnemonic' +
  the NFKD passphrase) anchored on outside literals before it judges the product: the CJK vector of Electron-Cash issue
  2740 (as tests/test_mnemonic.py has it), and BIP84's published account key of `abandon x11 about` (decoded here by a
  plain base58check). can_log_in / can_enable_login over the shapes of plan bip39-auth v2 D4 (E9).
Expected values: literals by hand from LUD-04/05 and BIP32, or the second implementation here.
"""
import hashlib
import hmac
import os
import tempfile
import unicodedata
import unittest

from electrum import keystore
from electrum.lnurl_auth import (parse_login, linking_path, sign_login, can_log_in, LoginLinkError, LoginRequest,
                                 LoginRefused, can_enable_login)
from electrum.simple_config import SimpleConfig
from electrum.wallet import restore_wallet_from_text, Imported_Wallet

from . import ElectrumTestCase
from .test_wallet_vertical import WalletIntegrityHelper


# --- the second implementation: secp256k1, BIP32 private derivation, Electrum's seed, LUD-05 -------------------------
_P = 2 ** 256 - 2 ** 32 - 977
_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
      0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)


def _add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    if a[0] == b[0] and (a[1] + b[1]) % _P == 0:
        return None
    if a == b:
        m = 3 * a[0] * a[0] * pow(2 * a[1], -1, _P) % _P
    else:
        m = (b[1] - a[1]) * pow(b[0] - a[0], -1, _P) % _P
    x = (m * m - a[0] - b[0]) % _P
    return x, (m * (a[0] - x) - a[1]) % _P


def _mul(k):
    r, q = None, _G
    while k:
        if k & 1:
            r = _add(r, q)
        q = _add(q, q)
        k >>= 1
    return r


def _pub(k: int) -> bytes:
    x, y = _mul(k)
    return bytes([2 + (y & 1)]) + x.to_bytes(32, 'big')


def _master(seed: bytes):
    i = hmac.new(b'Bitcoin seed', seed, hashlib.sha512).digest()
    return int.from_bytes(i[:32], 'big'), i[32:]


def _ckd(k: int, c: bytes, index: int):
    data = (b'\0' + k.to_bytes(32, 'big') if index >= 2 ** 31 else _pub(k)) + index.to_bytes(4, 'big')
    i = hmac.new(c, data, hashlib.sha512).digest()
    return (int.from_bytes(i[:32], 'big') + k) % _N, i[32:]


def derive_kc(seed: bytes, path):
    """(private key, chain code) at `path` from the BIP32 seed"""
    k, c = _master(seed)
    for index in path:
        k, c = _ckd(k, c, index)
    return k, c


def _derive(seed: bytes, path):
    return derive_kc(seed, path)[0]


def _lud05_key(seed: bytes, domain: str) -> str:
    hashing = _derive(seed, [138 + 2 ** 31, 0])
    h = hmac.new(hashing.to_bytes(32, 'big'), domain.encode(), hashlib.sha256).digest()
    path = [int.from_bytes(h[i:i + 4], 'big') for i in range(0, 16, 4)]
    return _pub(_derive(seed, [138 + 2 ** 31] + path)).hex()


def second_key(words: str, extension: str, domain: str) -> str:
    """LUD-05's linkingKey (compressed, hex) of Electrum seed words (ASCII words, ASCII extension) for `domain`"""
    return _lud05_key(hashlib.pbkdf2_hmac('sha512', words.encode(), b'electrum' + extension.encode(), 2048), domain)


def bip39_seed(words: str, passphrase: str) -> bytes:
    """BIP39: PBKDF2-HMAC-SHA512 of the NFKD words (single spaces) with the salt 'mnemonic' + the NFKD passphrase"""
    nfkd = unicodedata.normalize
    return hashlib.pbkdf2_hmac('sha512', nfkd('NFKD', ' '.join(words.split())).encode('utf-8'),
                               b'mnemonic' + nfkd('NFKD', passphrase).encode('utf-8'), 2048)


def second_key_bip39(words: str, passphrase: str, domain: str) -> str:
    """BR-599: LUD-05's linkingKey (compressed, hex) of BIP39 words and passphrase for `domain`, from the BIP39 root"""
    return _lud05_key(bip39_seed(words, passphrase), domain)


_B58 = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'


def b58check_decode(s: str) -> bytes:
    n = 0
    for ch in s:
        n = n * 58 + _B58.index(ch)
    raw = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    raw = b'\0' * (len(s) - len(s.lstrip('1'))) + raw
    body, check = raw[:-4], raw[-4:]
    assert hashlib.sha256(hashlib.sha256(body).digest()).digest()[:4] == check, 'bad base58 checksum'
    return body


def verify_der(pubkey_hex: str, msg32: bytes, sig_hex: str) -> bool:
    """ECDSA verification of a strict DER signature over a raw 32-byte message, in plain Python (low S required)"""
    sig = bytes.fromhex(sig_hex)
    if len(sig) < 8 or sig[0] != 0x30 or sig[1] != len(sig) - 2 or sig[2] != 0x02:
        return False
    rl = sig[3]
    r = int.from_bytes(sig[4:4 + rl], 'big')
    if sig[4 + rl] != 0x02:
        return False
    sl = sig[5 + rl]
    s = int.from_bytes(sig[6 + rl:6 + rl + sl], 'big')
    if 6 + rl + sl != len(sig) or not (0 < r < _N and 0 < s <= _N // 2):
        return False
    pub = bytes.fromhex(pubkey_hex)
    x = int.from_bytes(pub[1:], 'big')
    y = pow((x ** 3 + 7) % _P, (_P + 1) // 4, _P)
    if (y & 1) != (pub[0] & 1):
        y = _P - y
    z = int.from_bytes(msg32, 'big')
    w = pow(s, -1, _N)
    pt = _add(_mul(z * w % _N), _mul_point((x, y), r * w % _N))
    return pt is not None and pt[0] % _N == r


def _mul_point(p, k):
    r, q = None, p
    while k:
        if k & 1:
            r = _add(r, q)
        q = _add(q, q)
        k >>= 1
    return r


# --- the wallets of the existing cells (tests/test_wallet_vertical.py) -------------------------------------------------
STANDARD = 'cycle rocket west magnet parrot shuffle foot correct salt library feed song'
SEGWIT = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
OLD = 'powerful random nobody notice nothing important anyway look away hidden message over'
K1 = 'e2af6254a8df433264fa23f67eb8188635d15ce883e8fc020989d5f82ae6f11e'   # LUD-04's example k1
BIP39 = 'abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about'
XPUB = ('xpub661MyMwAqRbcFtXgS5sYJABqqG9YLmC4Q1Rdap9gSE8NqtwybGhePY2gZ29ESFjqJoCu1Rupje8YtGqsefD265TMg7usUDFdp6W1EGM'
        'cet8')
WIF = 'p2wpkh:KwDiBf89QgGbjEhKnhXJuH7LrciVrZi3qYjgd9M7rFU73sVHnoWn'   # the private key 1
ADDRESS = 'bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4'   # BIP-173's P2WPKH vector


class TestSecondImplementation(unittest.TestCase):

    def test_bip32_test_vector_1(self):
        # BIP32, test vector 1, chain m/0H/1/2H: the private key and the chain code
        k, c = _master(bytes.fromhex('000102030405060708090a0b0c0d0e0f'))
        for index in (2 ** 31, 1, 2 ** 31 + 2):
            k, c = _ckd(k, c, index)
        self.assertEqual('cbce0d719ecf7431d88e6a89fa1483e02e35092af60c042b1df2ff59fa424dca', k.to_bytes(32, 'big').hex())
        self.assertEqual('04466b9cc8e161e966409ca52986c584f07e9dc81f735db683c3ff6ec7b1503f', c.hex())

    def test_the_bip39_seed_on_the_cjk_vector(self):
        # BR-599, E8 (a): Electron-Cash issue 2740's words, without and with themselves as a (non-ASCII) passphrase:
        # the seeds as tests/test_mnemonic.py:155-170 (at bda94288c) has them
        words = bytes.fromhex(
            'e381a8e3818ae3818fe38080e3818be38293e381a1e38080e3819de38186e38193e38299e38080e381bee38293e3818be38299e38080'
            'e3818de3818be3818fe38080e381bbe38184e3818fe38080e3818fe38186e381b5e3818fe38080e381a6e381b5e3819fe38299e38080'
            'e38191e3828fe38197e38184e38080e3819fe381a1e381afe38299e381aae38080e381b2e381a4e38288e38186e38080e381bbe38182'
            'e38293').decode('utf-8')
        self.assertEqual('2c53f34b1bcd338681783e671386ccaa12f5f1b08a2eee679a43f8acf956130d9246ddc98aaf50e9bdceb9b2cb4096a9'
                         '4fe0beec816b2a233eda29a376d17912', bip39_seed(words, '').hex())
        self.assertEqual('885df1b4e9906fb0ef187f4414cced1092c85cbf0b30676865f80f294d745a3a7ddfd37d8a512e644684bdfa8ced2da9'
                         '70f0d742423c72d3300f622c3a42f609', bip39_seed(words, words).hex())

    def test_bip84s_account_key(self):
        # BR-599, E8 (b): BIP84's account 0 of `abandon x11 about` (its published zpub, as tests/test_wizard.py:432 at
        # bda94288c): the public key and the chain code of m/84'/0'/0' from the BIP39 root
        raw = b58check_decode('zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868RvUUkgDKf31m'
                              'GDtKsAYz2oz2AGutZYs')
        k, c = derive_kc(bip39_seed(BIP39, ''), [84 + 2 ** 31, 2 ** 31, 2 ** 31])
        self.assertEqual((raw[13:45], raw[45:78]), (c, _pub(k)))

    def test_the_verifier_on_lud04s_example(self):
        # LUD-04, «Signature check examples»: the published k1, key and sig; one byte of the sig changed -> refused
        key = '02c3b844b8104f0c1b15c507774c9ba7fc609f58f343b9b149122e944dd20c9362'
        sig = ('304402203767faf494f110b139293d9bab3c50e07b3bf33c463d4aa767256cd09132dc5102205821f8efacdb5c595b92ada25587'
               '6d9201e126e2f31a140d44561cc1f7e9e43d')
        self.assertTrue(verify_der(key, bytes.fromhex(K1), sig))
        self.assertFalse(verify_der(key, bytes.fromhex(K1), sig[:-2] + '3e'))


class TestLud05(unittest.TestCase):

    def test_the_vector_of_lud05(self):
        # LUD-05 «Test Vector»
        hashing = bytes.fromhex('7d417a6a5e9a6a4a879aeaba11a11838764c8fa2b959c242d43dea682b3e409b')
        self.assertEqual((1588488367, 2659270754, 38110259, 4136336762), linking_path(hashing, 'site.com'))


def _request(domain: str) -> LoginRequest:
    return parse_login(f'https://{domain}/l?tag=login&k1={K1}')


class TestTheKeyOfASite(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})

    def restore(self, words, *, extension='', password=None, path=None):
        return restore_wallet_from_text(words, path=path, config=self.config, passphrase=extension or None,
                                        password=password, gap_limit=2, gap_limit_for_change=1)['wallet']

    def sign(self, wallet, domain, password=None):
        return sign_login(wallet.keystore, password, _request(domain))

    async def test_the_product_signs_with_the_key_of_the_second_implementation(self):
        for words in (STANDARD, SEGWIT):
            for extension in ('', 'my extension words'):
                w = self.restore(words, extension=extension, password='secret')
                for domain in ('site.com', 'login.example'):
                    with self.subTest(words=words[:6], extension=extension, domain=domain):
                        sig, key = self.sign(w, domain, 'secret')
                        self.assertEqual(second_key(words, extension, domain), key)
                        self.assertTrue(verify_der(key, bytes.fromhex(K1), sig))

    async def test_one_seed_two_installs_one_key(self):
        tmp = self.electrum_path
        a = self.restore(SEGWIT, path=os.path.join(tmp, 'a'))
        b = self.restore(SEGWIT, path=os.path.join(tmp, 'b'))
        self.assertEqual(self.sign(a, 'site.com')[1], self.sign(b, 'site.com')[1])
        self.assertNotEqual(self.sign(a, 'site.com')[1], self.sign(a, 'login.example')[1])
        self.assertNotEqual(self.sign(a, 'site.com')[1], self.sign(self.restore(STANDARD), 'site.com')[1])
        self.assertNotEqual(self.sign(a, 'site.com')[1],
                            self.sign(self.restore(SEGWIT, extension='x'), 'site.com')[1])

    async def test_a_seed_that_is_not_the_wallets_root_is_refused(self):
        # plan v2 D1 guard (G1): the keystore's xpub replaced by another seed's -> refused, nothing signed
        w = self.restore(SEGWIT)
        w.keystore.xpub = keystore.from_seed(SEGWIT, passphrase='x').xpub
        w.keystore._xpub_bip32_node = None
        with self.assertRaises(LoginRefused):
            self.sign(w, 'site.com')

    async def test_who_can_log_in(self):
        # plan v2 D2: the stored shapes (wallet class x keystore class x words kept x seed type); BR-599 (plan bip39-auth
        # v2 D4, E9): a BIP39 restore of 1.3.0 keeps a login node and can; the shape without a node can enable
        from .test_lnurl_auth_bip39 import new_restore, old_restore
        _, restored = new_restore(self.config, self.electrum_path, BIP39, name='bip39-new')
        can = [self.restore(STANDARD), self.restore(SEGWIT), restored]
        bip39 = keystore.from_bip43_rootseed(keystore.bip39_to_seed(BIP39, passphrase=''), derivation="m/84'/0'/0'")
        root = keystore.BIP32Node.from_rootseed(keystore.bip39_to_seed(BIP39, passphrase=''), xtype='standard')
        enable = {
            'BIP39 restored before 1.3.0 (no node)': old_restore(self.config, BIP39),
            'xprv import of a root': self.restore(root.to_xprv()),
            "xprv import of a depth-1 node (m/0')": self.restore(root.subkey_at_private_derivation("m/0'").to_xprv()),
        }
        node_without_xprv = old_restore(self.config, BIP39)
        node_without_xprv.keystore.lud05_xprv = restored.keystore.lud05_xprv
        node_without_xprv.keystore.xprv = None
        hardware = self.restore(XPUB)

        class _Device(keystore.Hardware_KeyStore):   # a hardware keystore of some device (the plugin's methods unused)
            hw_type = 'device'
            sign_message = sign_transaction = decrypt_message = None
        hardware.keystore = _Device({'xpub': XPUB, 'derivation': 'm', 'root_fingerprint': '3442193e'})
        cannot = {
            'xprv import of depth 3 (no root fingerprint)': self.restore(bip39.xprv),
            'a login node but no xprv': node_without_xprv,
            'xpub watch-only': self.restore(XPUB),
            'old seed': self.restore(OLD),
            'old mpk': self.restore(keystore.from_seed(OLD, passphrase=None).mpk),
            'hardware': hardware,
            'imported keys': self.restore(WIF),
            'imported addresses': self.restore(ADDRESS),
            'multisig': WalletIntegrityHelper.create_multisig_wallet(
                [keystore.from_seed(SEGWIT, passphrase=None, for_multisig=True),
                 keystore.from_seed(SEGWIT, passphrase='cosigner', for_multisig=True)], '2of2', config=self.config),
        }
        self.assertEqual([(True, False)] * 3, [(can_log_in(w), can_enable_login(w)) for w in can])
        self.assertEqual({k: (False, True) for k in enable},
                         {k: (can_log_in(w), can_enable_login(w)) for k, w in enable.items()})
        self.assertEqual({k: (False, False) for k in cannot},
                         {k: (can_log_in(w), can_enable_login(w)) for k, w in cannot.items()})
        self.assertIsInstance(cannot['imported keys'], Imported_Wallet)


class TestTheLink(unittest.TestCase):

    def refused(self, url):
        with self.assertRaises(LoginLinkError, msg=url):
            parse_login(url)

    def test_k1(self):
        for k1 in (K1[:-1], K1 + '0', K1[:-1] + 'g', ''):
            self.refused(f'https://site.com/l?tag=login&k1={k1}')
        self.refused('https://site.com/l?tag=login')
        self.refused(f'https://site.com/l?tag=login&k1={K1}&k1={K1}')
        self.assertEqual(bytes.fromhex(K1), parse_login(f'https://site.com/l?tag=login&k1={K1.upper()}').k1)

    def test_hosts_that_are_refused(self):
        # plan v2 D3, check E4 (every probe), N2
        for url in (f'https://trusted.example@evil.example/l?k1={K1}',
                    f'http://site.com/l?k1={K1}',
                    f'ftp://site.com/l?k1={K1}',
                    f'https:///l?k1={K1}',
                    f'https://bank.com evil.com/l?k1={K1}',
                    f'https://site.com%2eevil.com/l?k1={K1}',
                    f'https://.site.com/l?k1={K1}',
                    f'https://site_com/l?k1={K1}',
                    f'https://[::1]:8443/l?k1={K1}',
                    f'https://site.com:99999/l?k1={K1}',
                    f'https://10.0.2.2/l?k1={K1}', f'https://2130706433/l?k1={K1}', f'https://0x7f000001/l?k1={K1}',
                    f'https://straße.de/l?k1={K1}', f'https://faß.de/l?k1={K1}'):
            self.refused(url)

    def test_what_passes_and_its_one_domain(self):
        cases = {
            f'https://Site.COM/l?tag=login&k1={K1}': ('site.com', f'https://site.com/l?tag=login&k1={K1}'),
            f'https://site.com./l?tag=login&k1={K1}': ('site.com', f'https://site.com/l?tag=login&k1={K1}'),
            f'https://site.com:8443/l?tag=login&k1={K1}#x': ('site.com', f'https://site.com:8443/l?tag=login&k1={K1}'),
            f'https://кафе.example/l?k1={K1}': ('xn--80akn5b.example', f'https://xn--80akn5b.example/l?k1={K1}'),
            f'https://ｓｉｔｅ.com/l?k1={K1}': ('site.com', f'https://site.com/l?k1={K1}'),
            f'https://site.com?tag=login&k1={K1}': ('site.com', f'https://site.com?tag=login&k1={K1}'),
            f'http://abc.onion/l?k1={K1}': ('abc.onion', f'http://abc.onion/l?k1={K1}'),
        }
        for url, (domain, rebuilt) in cases.items():
            with self.subTest(url=url):
                req = parse_login(url)
                self.assertEqual((domain, rebuilt), (req.domain, req.url))

    def test_the_action(self):
        for action, expected in (('register', 'register'), ('login', 'login'), ('link', 'link'), ('auth', 'auth'),
                                 ('', 'login'), ('LOGIN', 'login'), ('pay', 'login')):
            self.assertEqual(expected, parse_login(f'https://site.com/l?k1={K1}&action={action}').action)
        self.assertEqual('login', parse_login(f'https://site.com/l?k1={K1}').action)


class TestTheDesktop(unittest.TestCase):
    """C5 (plan v2 D6): the desktop has no login window; `run_electrum <login link>` says so and exits 1, where it said
    «unknown command» before; another link it cannot use still gets «unknown command»"""

    def run_electrum(self, uri):
        import subprocess
        import sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        tmp = tempfile.mkdtemp(prefix='electrum-unittest-desktop-login-')
        self.addCleanup(__import__('shutil').rmtree, tmp, True)
        env = dict(os.environ, HOME=tmp)
        return subprocess.run([sys.executable, os.path.join(root, 'run_electrum'), '--offline', '-D', tmp, uri],
                              capture_output=True, text=True, env=env, cwd=tmp, timeout=120)

    def test_a_login_link(self):
        p = self.run_electrum(f'keyauth://site.example/l?tag=login&k1={K1}')
        self.assertEqual(1, p.returncode, p.stderr[-2000:])
        self.assertIn('This is a login link (LNURL-auth) for site.example. Logging in to sites is not supported on '
                      'the desktop yet.', p.stderr)
        self.assertNotIn('unknown command', p.stderr)

    def test_another_link(self):
        p = self.run_electrum('https://shop.example/landing')
        self.assertEqual(1, p.returncode, p.stderr[-2000:])
        self.assertIn('unknown command: https://shop.example/landing', p.stderr)
