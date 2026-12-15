"""Platurum, track bip39-auth (BR-599), plan v2 + edits R1-R3 of its re-check: LNURL-auth login for a wallet restored from
BIP39 words — the stored m/138' node (`lud05_xprv` of the BIP32 keystore), its writers (the restore's create_storage,
lnurl_auth.enable_login), its reader (sign_login) and its rewrites (update_password, an older app).

Wallets: restored through the REAL NewWalletWizard.create_storage and opened by the REAL Daemon._load_wallet
(`new_restore`), or built as 1.2.x's create_storage built them, without a node (`old_restore`). The keys a site gets
are judged by the second implementation of tests/test_lnurl_auth.py (BIP39 root by PBKDF2, BIP32 and LUD-05 in plain
Python, anchored there on BIP32's vector 1, the CJK BIP39 vector and BIP84's published account key), never by the
product's own functions. Input words: the public BIP39 vectors of 12, 18 and 24 words, `abandon x11 about`, and two
freshly generated of 15 and 21 words (checksums valid).
- TestTheKeysOfARestore (acceptance 1): every length, three passphrases (none, ASCII, non-ASCII): the key == the
  second implementation's, the signature verifies.
- TestTheStoredNode (I1, I4, D2a): the node is the second implementation's m/138' (key and chain code) after a restore
  and after enable; a prefix below m/138' restores without a node; a watch-only copy has none; the field is encrypted
  iff the xprv is, by the same password, in the FILE (the first write and enable's write); a multisig restore whose
  first keystore comes from BIP39 words (a keystore that could keep a node) keeps none (fix round 1, review A-F2).
- TestEnable (I2, D3): a match stores the node and the wallet logs in with the second implementation's key; five
  mismatches (wrong words, wrong passphrase, root fingerprint altered, another account of the same root, the same
  public key with another chain code) and every shape that cannot store nothing; a failed save changes nothing; a
  password that is not the wallet's (none, empty, wrong), for a wallet whose file is encrypted and for one whose keys
  only are, is refused and changes nothing (I4 «by the same password», fix round 1, review A-F1).
- TestTheLogin (I3, D1): a foreign node and the same root's m/0' are refused; Electrum words win over a node; a
  password change (None->pw, pw->pw2, pw->None) keeps the key; a node that does not decode is dropped by a password
  change, which completes and leaves a wallet that opens by its new password.
- TestTheWindow (D6, R2, acceptance 3): through the REAL QELnurlAuth: refused with canEnable and its sentence; enable
  asks no password, then «Log in» asks `payment_auth` once and sends the second implementation's key; the same for a
  wallet WITHOUT a password, whose node is then kept in plain text as its xprv is (fix round 1, review B-N2); two
  windows on one wallet: the second window's enable after the first's is not «done»; a garbage node: nothing sent.
- TestNothingKept (brief 3, E10 + R3): no word, passphrase, node or key in any log line; in the db and the decrypted
  file the phrase, every pair of consecutive words and the passphrases are absent and no single word occurs more often
  than in the same wallet restored as 1.2.x did (words never stored); a login leaves the db unchanged.
- TestTheOldApp (D5, E7): the keystore of v1.2.0, vendored byte for byte (sha256 asserted, a missing file is red),
  opens a keystore that carries the node, signs with the same key, and its rewrite of the keystore drops the node.
- TestTheFieldsReaders — linter (reads product sources as text): the files of `electrum/` that name the field.
Expected values: literals by hand (sentences, paths), the second implementation, and the published vectors.
"""
import importlib.util
import hashlib
import json
import logging
import os
import re
from unittest import mock

from electrum import keystore
from electrum.bip32 import BIP32Node
from electrum.crypto import pw_encode, pw_decode
from electrum.daemon import Daemon
from electrum.gui.qml.qewallet import QEWallet
from electrum.keystore import BIP32_KeyStore
from electrum.lnurl_auth import (sign_login, can_log_in, can_enable_login, enable_login, LoginRefused,
                                 LoginWordsMismatch, LoginNotSaved)
from electrum.logging import get_logger
from electrum.network import Network
from electrum.simple_config import SimpleConfig
from electrum.storage import WalletStorage, StorageEncryptionVersion
from electrum.util import InvalidPassword
from electrum.wallet import Wallet, restore_wallet_from_text
from electrum.wallet_db import WalletDB
from electrum.wizard import AbstractWizard, NewWalletWizard

from . import ElectrumTestCase
from .pay_parse_inputs import lnurl_of
from .qml.qt_util import delete_qobject
from .test_lnurl_auth_flow import _Flow, Lud04Server, login_url
from .test_lnurl_auth import (second_key_bip39, second_key, bip39_seed, derive_kc, verify_der, _pub, _request, BIP39,
                              SEGWIT, OLD, XPUB, WIF, K1, b58check_decode)
from .test_wallet_vertical import UNICODE_HORROR, WalletIntegrityHelper

WORDS = {
    12: 'legal winner thank year wave sausage worth useful legal winner thank yellow',
    15: 'soda suit length genuine liberty visual caught gaze drop core warfare sad wife much lab',
    18: 'legal winner thank year wave sausage worth useful legal winner thank year wave sausage worth useful legal will',
    21: 'badge crunch cool core trust surround language orbit cave tenant mystery what answer scatter rack soft rigid game '
        'reject kingdom faith',
    24: 'legal winner thank year wave sausage worth useful legal winner thank year wave sausage worth useful legal winner '
        'thank year wave sausage worth title',
}
PASSPHRASES = ('', 'Zq9-correct-horse-passphrase', UNICODE_HORROR)
P138 = 138 + 2 ** 31
H = 2 ** 31
# the second cosigner of the multisig row: the Zpub of tests/test_wizard.py's 2-of-2 and 3-of-6 cells (the "9dk" seed)
ZPUB_9DK = ('Zpub6y4evsU8HJw2d7ZH8QNyC6UKWHyxinAuQKkD6btsEZMbamy96UnefnM4sZp2K38rdiUssEhNq9TBpJ8Bh1GZCGTFpnYz8jM9pAdS'
            '6vk5VQs')
FIXTURE = os.path.join(os.path.dirname(__file__), 'test_lnurl_auth_bip39', 'keystore_v1_2_0.py.txt')
FIXTURE_SHA256 = '87d1d89aaff20e16fb24315f89a9d3e99d7ee24d4c744b7c261f075ec1e3bc8d'   # git show v1.2.0:electrum/keystore.py
NO_KEY = ('This wallet keeps no seed words, so it cannot log in to sites yet. If it was restored from BIP39 seed words, '
          'enter them once to turn logging in on.')
NOT_MATCHING = "These words and passphrase do not make this wallet's keys. Nothing was saved."
NOT_SAVED = 'The wallet could not save the login key. Nothing was changed.'
NOTHING_SENT = 'The wallet could not log in. Nothing was sent to site.com.'
MISMATCH = "This wallet's seed words do not match its keys, so it cannot log in to sites."


class _Wizard(NewWalletWizard):
    def __init__(self):
        self._logger = get_logger('test')
        AbstractWizard.__init__(self)


def new_restore(config, directory, words, *, passphrase='', password=None, name='w', derivation="m/84'/0'/0'",
                script='p2wpkh', encrypt=None):
    """a wallet restored from BIP39 words by the real create_storage (the new restore), opened by the real
    Daemon._load_wallet and unlocked as the app unlocks it: (path, wallet)"""
    path = os.path.join(directory, name)
    data = {'wallet_type': 'standard', 'keystore_type': 'haveseed', 'seed': words, 'seed_type': 'bip39',
            'seed_variant': 'bip39', 'seed_extend': bool(passphrase), 'seed_extra_words': passphrase,
            'derivation_path': derivation, 'script_type': script, 'password': password,
            'encrypt': bool(password) if encrypt is None else encrypt}
    _Wizard().create_storage(path, data)
    w = Daemon._load_wallet(path, password, config=config, force_check_password=True)
    w.unlock(password)
    return path, w


def old_restore(config, words, *, passphrase='', password=None, path=None, derivation="m/84'/0'/0'", encrypt=True):
    """a wallet restored from BIP39 words as 1.2.x's create_storage made it: no login node (from_bip43_rootseed, the
    password, the keystore in the db), written once, unlocked"""
    storage = None
    if path is not None:
        storage = WalletStorage(path)
        if password and encrypt:
            storage.set_password(password, StorageEncryptionVersion.USER_PASSWORD)
    db = WalletDB('', storage=storage, upgrade=True)
    db.set_keystore_encryption(bool(password))
    k = keystore.from_bip43_rootseed(keystore.bip39_to_seed(words, passphrase=passphrase), derivation=derivation,
                                     xtype='p2wpkh')
    if password:
        k.update_password(None, password)
    db.put('keystore', k.dump())
    db.put('wallet_type', 'standard')
    db.put('gap_limit', 2)
    w = Wallet(db, config=config)
    w.save_db()
    w.unlock(password)
    return w


def node_of(seed: bytes, path) -> tuple:
    """(private key, chain code) of the second implementation at `path` from the BIP32 seed, as bytes"""
    k, c = derive_kc(seed, path)
    return k.to_bytes(32, 'big'), c


def as_tuple(node: BIP32Node) -> tuple:
    return node.eckey.get_secret_bytes(), node.chaincode


def file_text(path, password=None) -> str:
    """the wallet FILE read back (decrypted when it is encrypted), as the db's JSON text"""
    storage = WalletStorage(path)
    if storage.is_encrypted():
        storage.decrypt(password)
    return WalletDB(storage.read(), storage=None, upgrade=False).dump()


def file_dict(path, password=None) -> dict:
    return json.loads(file_text(path, password))


class _Base(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.n = 0

    def name(self):
        self.n += 1
        return f'w{self.n}'

    def new(self, words=BIP39, **kw):
        return new_restore(self.config, self.electrum_path, words, name=self.name(), **kw)

    def old(self, words=BIP39, *, path=False, **kw):
        return old_restore(self.config, words, path=os.path.join(self.electrum_path, self.name()) if path else None,
                           **kw)

    def key(self, wallet, password=None, domain='site.com'):
        sig, key = sign_login(wallet.keystore, password, _request(domain))
        self.assertTrue(verify_der(key, bytes.fromhex(K1), sig))
        return key


class TestTheKeysOfARestore(_Base):

    async def test_every_length_and_passphrase(self):
        for n, words in WORDS.items():
            for passphrase in PASSPHRASES:
                password = 'secret' if passphrase else None
                with self.subTest(words=n, passphrase=passphrase[:6]):
                    _, w = self.new(words, passphrase=passphrase, password=password)
                    self.assertEqual((True, False), (can_log_in(w), can_enable_login(w)))
                    for domain in ('site.com', 'login.example'):
                        self.assertEqual(second_key_bip39(words, passphrase, domain), self.key(w, password, domain))


class TestTheStoredNode(_Base):

    async def test_the_node(self):
        # I1: the stored node is m/138' of the BIP39 root (key and chain code), after a restore and after enable
        expected = node_of(bip39_seed(BIP39, 'pass'), [P138])
        _, restored = self.new(passphrase='pass', password='a')
        self.assertEqual(expected, as_tuple(restored.keystore.get_login_node('a')))
        enabled = self.old(passphrase='pass', password='a')
        enable_login(enabled, BIP39, 'pass', 'a')
        self.assertEqual(expected, as_tuple(enabled.keystore.get_login_node('a')))
        self.assertEqual((1, P138.to_bytes(4, 'big')), (restored.keystore.get_login_node('a').depth,
                                                        restored.keystore.get_login_node('a').child_number))

    async def test_prefix_138(self):
        # I1 + E2: an account below m/138' (both spellings): the restore succeeds, the file opens, no node, the xpub
        # of the unchanged from_bip43_rootseed; such a wallet can neither log in nor enable
        for derivation in ("m/138'/0'/0'", 'm/138h/0h/0h'):
            with self.subTest(derivation=derivation):
                path, w = self.new(derivation=derivation, password='a')
                self.assertTrue(os.path.exists(path))
                self.assertIsNone(w.keystore.lud05_xprv)
                self.assertNotIn('lud05_xprv', file_dict(path, 'a')['keystore'])
                self.assertEqual(keystore.from_bip43_rootseed(keystore.bip39_to_seed(BIP39, passphrase=''),
                                                              derivation="m/138'/0'/0'", xtype='p2wpkh').xpub,
                                 w.keystore.xpub)
                self.assertEqual((False, False), (can_log_in(w), can_enable_login(w)))
        _, m84 = self.new()
        self.assertTrue(m84.keystore.lud05_xprv)

    async def test_watch_only(self):
        _, w = self.new()
        self.assertIn('lud05_xprv', w.keystore.dump())
        self.assertNotIn('lud05_xprv', w.keystore.watching_only_keystore().dump())

    async def test_encryption(self):
        # I4 + N10: in the FILE, encrypted iff the xprv is, by the same password — the first write of create_storage
        # (storage encrypted, and keystore-only encryption) and enable's write; no password: plain xprv text
        expected = node_of(bip39_seed(BIP39, ''), [P138])
        path_s, _ = self.new(password='pw')
        path_k, _ = self.new(password='pw', encrypt=False)
        enabled = self.old(password='pw', path=True)
        enable_login(enabled, BIP39, '', 'pw')
        for path in (path_s, path_k, enabled.storage.path):
            with self.subTest(path=os.path.basename(path)):
                ks = file_dict(path, 'pw')['keystore']
                for field in ('lud05_xprv', 'xprv'):   # ciphertext: not an xkey as it is
                    with self.assertRaises(Exception):
                        BIP32Node.from_xkey(ks[field])
                self.assertEqual(expected, as_tuple(BIP32Node.from_xkey(pw_decode(ks['lud05_xprv'], 'pw', version=1))))
                with self.assertRaises(Exception):
                    BIP32Node.from_xkey(pw_decode(ks['lud05_xprv'], 'other', version=1))
        path_n, _ = self.new()
        ks = file_dict(path_n)['keystore']
        self.assertEqual(expected, as_tuple(BIP32Node.from_xkey(ks['lud05_xprv'])))
        self.assertTrue(BIP32Node.from_xkey(ks['xprv']).is_private())

    async def test_multisig(self):
        # D2a (fix round 1, review A-F2): a 2-of-2 restored by the real create_storage whose FIRST keystore comes from
        # BIP39 words. That keystore is the words' own account (the second implementation's m/48'/0'/0'/2': public
        # key and chain code) and could keep a node (its own xprv, a root fingerprint, a prefix not below m/138'), so
        # only the wallet's type keeps the node out of x1: none in the FILE, the wallet opens, and it cannot log in
        path = os.path.join(self.electrum_path, 'multisig')
        _Wizard().create_storage(path, {
            'wallet_type': 'multisig', 'multisig_participants': 2, 'multisig_signatures': 2,
            'keystore_type': 'haveseed', 'seed': BIP39, 'seed_type': 'bip39', 'seed_variant': 'bip39',
            'seed_extend': False, 'seed_extra_words': '', 'derivation_path': "m/48'/0'/0'/2'", 'script_type': 'p2wsh',
            'multisig_cosigner_data': {'2': {'keystore_type': 'masterkey', 'master_key': ZPUB_9DK}},
            'password': None, 'encrypt': False})
        x1 = file_dict(path)['x1']
        key, chaincode = derive_kc(bip39_seed(BIP39, ''), [48 + H, H, H, 2 + H])
        xpub = b58check_decode(x1['xpub'])
        self.assertEqual((_pub(key), chaincode), (xpub[45:], xpub[13:45]))
        self.assertNotIn('lud05_xprv', x1)
        self.assertTrue(BIP32_KeyStore(x1).can_store_login_node())
        w = Daemon._load_wallet(path, None, config=self.config)
        self.assertEqual(('2of2', False, False), (w.wallet_type, can_log_in(w), can_enable_login(w)))


class TestEnable(_Base):

    async def test_match(self):
        w = self.old(passphrase=UNICODE_HORROR, password='a', path=True)
        self.assertEqual((False, True), (can_log_in(w), can_enable_login(w)))
        enable_login(w, BIP39, UNICODE_HORROR, 'a')
        self.assertEqual((True, False), (can_log_in(w), can_enable_login(w)))
        self.assertEqual(second_key_bip39(BIP39, UNICODE_HORROR, 'site.com'), self.key(w, 'a'))
        again = Daemon._load_wallet(w.storage.path, 'a', config=self.config, force_check_password=True)
        self.assertEqual(second_key_bip39(BIP39, UNICODE_HORROR, 'site.com'), self.key(again, 'a'))

    def _snapshot(self, w):
        return w.db.dump(), json.dumps(w.keystore.dump(), sort_keys=True)

    async def test_mismatch(self):
        # I2 + E3: each refused, nothing stored: the db and the keystore as they were
        # the account key (xprv AND xpub, the xprv encrypted by the wallet's password, so the password still checks)
        # replaced; the root fingerprint and the prefix untouched
        def set_account(w, node):
            w.keystore.xprv = pw_encode(node.to_xprv(), 'a', version=1)
            w.keystore.xpub = node.to_xpub()
            w.keystore._xpub_bip32_node = None

        def other_account(w):
            k = keystore.from_bip43_rootseed(keystore.bip39_to_seed(BIP39, passphrase=''), derivation="m/84'/0'/1'",
                                             xtype='p2wpkh')
            set_account(w, BIP32Node.from_xkey(k.xprv))

        def other_chaincode(w):
            own = BIP32Node.from_xkey(w.keystore.get_master_private_key('a'))
            set_account(w, own._replace(chaincode=bytes(32)))

        def other_fingerprint(w):
            w.keystore._root_fingerprint = '00000000'

        rows = {
            'wrong words': (WORDS[12], '', None),
            'wrong passphrase': (BIP39, 'not it', None),
            'root fingerprint altered': (BIP39, '', other_fingerprint),
            "another account of the same root (m/84'/0'/1')": (BIP39, '', other_account),
            'the same public key, another chain code': (BIP39, '', other_chaincode),
        }
        for row, (words, passphrase, alter) in rows.items():
            with self.subTest(row=row):
                w = self.old(password='a', path=True)
                if alter:
                    alter(w)
                before = self._snapshot(w)
                file_before = file_text(w.storage.path, 'a')
                with self.assertRaises(LoginWordsMismatch):
                    enable_login(w, words, passphrase, 'a')
                self.assertEqual(before, self._snapshot(w))
                self.assertIsNone(w.keystore.lud05_xprv)
                self.assertEqual(file_before, file_text(w.storage.path, 'a'))

    async def test_shapes(self):
        # I2: every shape that cannot enable is refused before anything; nothing changes
        class _Device(keystore.Hardware_KeyStore):
            hw_type = 'device'
            sign_message = sign_transaction = decrypt_message = None
        hardware = restore_wallet_from_text(XPUB, path=None, config=self.config, gap_limit=2)['wallet']
        hardware.keystore = _Device({'xpub': XPUB, 'derivation': 'm', 'root_fingerprint': '3442193e'})
        shapes = {
            'Electrum words': restore_wallet_from_text(SEGWIT, path=None, config=self.config, gap_limit=2)['wallet'],
            'xpub': restore_wallet_from_text(XPUB, path=None, config=self.config, gap_limit=2)['wallet'],
            'old seed': restore_wallet_from_text(OLD, path=None, config=self.config, gap_limit=2)['wallet'],
            'imported keys': restore_wallet_from_text(WIF, path=None, config=self.config)['wallet'],
            'hardware': hardware,
            'multisig': WalletIntegrityHelper.create_multisig_wallet(
                [keystore.from_bip43_rootseed(keystore.bip39_to_seed(BIP39, passphrase=''), derivation="m/48'/0'/0'/2'",
                                              xtype='p2wsh'),
                 keystore.from_seed(SEGWIT, passphrase=None, for_multisig=True)], '2of2', config=self.config),
            'a node already': self.new()[1],
        }
        for name, w in shapes.items():
            with self.subTest(shape=name):
                before = w.db.dump()
                with self.assertRaises(LoginRefused):
                    enable_login(w, BIP39, '', None)
                self.assertEqual(before, w.db.dump())

    async def test_not_saved(self):
        # I2: the write fails -> LoginNotSaved, the memory and the db as they were, nothing in the file
        w = self.old(password='a', path=True)
        before = self._snapshot(w)
        with mock.patch.object(w, 'save_db', side_effect=OSError('disk full')):
            with self.assertRaises(LoginNotSaved):
                enable_login(w, BIP39, '', 'a')
        self.assertEqual(before[1], self._snapshot(w)[1])
        self.assertEqual(json.loads(before[0]), json.loads(w.db.dump()))
        self.assertIsNone(w.keystore.lud05_xprv)
        self.assertNotIn('lud05_xprv', file_dict(w.storage.path, 'a')['keystore'])

    async def test_a_password_that_is_not_the_wallets(self):
        # I4 «by the same password» (fix round 1, review A-F1): the right words, but a password that is not the
        # wallet's: none, empty, wrong -> InvalidPassword before anything; no node in memory, the db, the keystore and
        # the file as they were — for a wallet whose file is encrypted, and for one whose keys only are (the file
        # readable: a node written there in plain text, or under a password the person does not have, would show)
        for kind, encrypt in (('file encrypted', True), ('keys only', False)):
            for password in (None, '', 'wrong'):
                with self.subTest(wallet=kind, password=password):
                    w = self.old(password='a', path=True, encrypt=encrypt)
                    self.assertEqual((encrypt, True), (w.has_storage_encryption(), w.has_keystore_encryption()))
                    before = self._snapshot(w)
                    file_before = file_text(w.storage.path, 'a')
                    with self.assertRaises(InvalidPassword):
                        enable_login(w, BIP39, '', password)
                    self.assertIsNone(w.keystore.lud05_xprv)
                    self.assertEqual(before, self._snapshot(w))
                    self.assertEqual(file_before, file_text(w.storage.path, 'a'))


class TestTheLogin(_Base):

    def _put_node(self, w, xprv: str, password):
        w.keystore.lud05_xprv = pw_encode(xprv, password, version=1)
        w.save_keystore()
        w.save_db()

    async def test_foreign_node(self):
        # I3: another root's m/138', encrypted by the right password: refused
        _, w = self.new(password='a')
        other = BIP32Node.from_rootseed(bip39_seed(WORDS[12], ''), xtype='standard').subkey_at_private_derivation([P138])
        self._put_node(w, other.to_xprv(), 'a')
        with self.assertRaises(LoginRefused):
            sign_login(w.keystore, 'a', _request('site.com'))

    async def test_same_root_other_child(self):
        # I3 + E4: the same root's m/0' (its parent fingerprint is the root's): refused by the child number alone
        _, w = self.new(password='a')
        root = BIP32Node.from_rootseed(bip39_seed(BIP39, ''), xtype='standard')
        self._put_node(w, root.subkey_at_private_derivation([2 ** 31]).to_xprv(), 'a')
        with self.assertRaises(LoginRefused):
            sign_login(w.keystore, 'a', _request('site.com'))

    async def test_words_win(self):
        # I3: Electrum words AND a node: the words' key
        w = restore_wallet_from_text(SEGWIT, path=None, config=self.config, gap_limit=2)['wallet']
        node = BIP32Node.from_rootseed(bip39_seed(BIP39, ''), xtype='standard').subkey_at_private_derivation([P138])
        w.keystore.lud05_xprv = node.to_xprv()
        self.assertEqual(second_key(SEGWIT, '', 'site.com'), self.key(w))

    async def test_password_change(self):
        # I3 + N7: None -> pw, pw -> pw2, pw2 -> None; the key stays the BIP39 root's; the file opens after each
        path, w = self.new()
        expected = second_key_bip39(BIP39, '', 'site.com')
        for old, new in ((None, 'a'), ('a', 'b'), ('b', None)):
            with self.subTest(old=old, new=new):
                w.update_password(old, new, encrypt_storage=True)
                w.unlock(new)
                self.assertEqual(expected, self.key(w, new))
                again = Daemon._load_wallet(path, new, config=self.config, force_check_password=True)
                self.assertEqual(expected, self.key(again, new))

    async def test_update_password_drops_a_bad_node(self):
        # E1: a node that does not decode (garbage; a node under another password): the password change completes,
        # the file opens by the new password, the xprv decodes by it, the node is gone and the wallet can enable again
        node = BIP32Node.from_rootseed(bip39_seed(BIP39, ''), xtype='standard').subkey_at_private_derivation([P138])
        for row, bad in (('garbage', 'not-a-node'), ('another password', pw_encode(node.to_xprv(), 'z', version=1)),
                         ('an xpub', pw_encode(node.to_xpub(), 'a', version=1))):
            with self.subTest(row=row):
                path, w = self.new(password='a')
                w.keystore.lud05_xprv = bad
                w.save_keystore()
                w.save_db()
                w.update_password('a', 'b', encrypt_storage=True)
                again = Daemon._load_wallet(path, 'b', config=self.config, force_check_password=True)
                self.assertIsNone(again.keystore.lud05_xprv)
                self.assertNotIn('lud05_xprv', file_dict(path, 'b')['keystore'])
                self.assertTrue(BIP32Node.from_xkey(again.keystore.get_master_private_key('b')).is_private())
                self.assertEqual((False, True), (can_log_in(again), can_enable_login(again)))


class TestTheWindow(_Flow):
    """D6 + R2 + acceptance 3, through the REAL QELnurlAuth over a REAL QEWallet, the link parsed by the REAL
    PaymentIdentifier, the network replaced by the LUD-04 server of tests/test_lnurl_auth_flow.py (it verifies `sig`)"""

    def qwallet(self, wallet, password):
        wallet.unlock(password)
        qw = QEWallet(wallet)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        return qw

    def old_wallet(self, password=None):
        return self.qwallet(old_restore(self.config, BIP39, password=password,
                                        path=os.path.join(self.electrum_path, f'old-{len(os.listdir(self.electrum_path))}')),
                            password)

    async def test_enable_then_log_in(self):
        qw = self.old_wallet('secret')
        server = Lud04Server()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            auth = self.window(lnurl_of(login_url()), qw)
            self.assertEqual(('refused', NO_KEY, True), (auth.state, auth.message, auth.canEnable))
            self.assertEqual(NOT_MATCHING, auth.enable(WORDS[12], ''))
            self.assertEqual(('refused', True, []), (auth.state, auth.canEnable, auth.asked))
            self.assertEqual('', auth.enable(BIP39, ''))
            self.assertEqual(('ready', False, [], []), (auth.state, auth.canEnable, auth.asked, server.calls))
            await self.tap_and_proceed(auth, server)
        self.assertEqual('done', auth.state)
        self.assertEqual(1, len(server.calls))
        self.assertTrue(server.calls[0]['verified'])
        self.assertEqual(second_key_bip39(BIP39, '', 'site.com'), dict(server.calls[0]['query'])['key'])

    async def test_enable_without_a_password(self):
        # fix round 1, review B-N2: a wallet without a password (its QEWallet's password is None): enable stores the
        # node — in the FILE in plain text, as the wallet's xprv is, the second implementation's m/138' — the window is
        # ready, nothing asked; «Log in» sends the second implementation's key
        qw = self.old_wallet()
        self.assertEqual((False, None), (qw.wallet.has_password(), qw.password))
        server = Lud04Server()
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
            auth = self.window(lnurl_of(login_url()), qw)
            self.assertEqual(('refused', NO_KEY, True), (auth.state, auth.message, auth.canEnable))
            self.assertEqual('', auth.enable(BIP39, ''))
            self.assertEqual(('ready', False, [], []), (auth.state, auth.canEnable, auth.asked, server.calls))
            stored = file_dict(qw.wallet.storage.path)['keystore']['lud05_xprv']
            self.assertEqual(node_of(bip39_seed(BIP39, ''), [P138]), as_tuple(BIP32Node.from_xkey(stored)))
            await self.tap_and_proceed(auth, server)
        self.assertEqual(('done', 1, True), (auth.state, len(server.calls), server.calls[0]['verified']))
        self.assertEqual(second_key_bip39(BIP39, '', 'site.com'), dict(server.calls[0]['query'])['key'])

    async def test_two_windows_on_one_wallet(self):
        # R2: B's enable after A's is not «done»: B stays refused, says nothing changed; the node stays A's
        qw = self.old_wallet('secret')
        a = self.window(lnurl_of(login_url()), qw)
        b = self.window(lnurl_of(login_url('login.example')), qw)
        self.assertEqual('', a.enable(BIP39, ''))
        stored = qw.wallet.db.get('keystore')['lud05_xprv']
        self.assertEqual(NOT_SAVED, b.enable(BIP39, ''))
        self.assertEqual(('ready', 'refused'), (a.state, b.state))
        self.assertEqual(stored, qw.wallet.db.get('keystore')['lud05_xprv'])
        self.assertEqual(stored, qw.wallet.keystore.lud05_xprv)

    async def test_wordsMessage(self):
        auth = self.window(lnurl_of(login_url()), self.old_wallet())
        self.assertEqual(('', 'BIP39 checksum failed', 'Unknown BIP39 wordlist', ''),
                         (auth.wordsMessage(BIP39), auth.wordsMessage('abandon ' * 12),
                          auth.wordsMessage('abandon notaword'), auth.wordsMessage('  ')))

    async def test_a_foreign_and_a_garbage_node(self):
        # I3 at the window: a foreign node -> the mismatch sentence; a garbage node -> nothing sent; no request
        for row, put, message in (('foreign', 'foreign', MISMATCH), ('garbage', 'garbage', NOTHING_SENT)):
            with self.subTest(row=row):
                _, w = new_restore(self.config, self.electrum_path, BIP39, name=f'n-{row}')
                if put == 'foreign':
                    w.keystore.lud05_xprv = BIP32Node.from_rootseed(bip39_seed(WORDS[12], ''), xtype='standard') \
                        .subkey_at_private_derivation([P138]).to_xprv()
                else:
                    w.keystore.lud05_xprv = 'garbage'
                server = Lud04Server()
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=server):
                    auth = self.window(lnurl_of(login_url()), self.qwallet(w, None))
                    await self.tap_and_proceed(auth, server)
                self.assertEqual(('failed', message, []), (auth.state, auth.message, server.calls))


class TestNothingKept(_Base):

    PASSPHRASES = ('Zq9-correct-horse-passphrase', 'пароль-фраза-Жёлудь')

    def assertNoWords(self, text, baseline, words, passphrase, where):
        phrase = ' '.join(words.split())
        self.assertNotIn(phrase, text, where)
        ws = words.split()
        for a, b in zip(ws, ws[1:]):
            self.assertNotIn(f'{a} {b}', text, where)
        self.assertNotIn(passphrase, text, where)
        for word in set(ws):
            count = len(re.findall(rf'\b{re.escape(word)}\b', text))
            allowed = len(re.findall(rf'\b{re.escape(word)}\b', baseline))
            self.assertLessEqual(count, allowed, f'{where}: {word}')

    async def test_the_files_the_db_and_the_log(self):
        records = []

        class _Capture(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())
        handler = _Capture(level=logging.DEBUG)
        root = logging.getLogger('electrum')
        old_level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.removeHandler, handler)
        self.addCleanup(root.setLevel, old_level)
        secrets = []
        for passphrase in self.PASSPHRASES:
            words = WORDS[24]
            baseline = self.old(words, passphrase=passphrase, password='pw', path=True)
            base = file_text(baseline.storage.path, 'pw')
            path, restored = self.new(words, passphrase=passphrase, password='pw')
            enabled = self.old(words, passphrase=passphrase, password='pw', path=True)
            with self.assertRaises(LoginWordsMismatch):
                enable_login(enabled, words, passphrase + 'x', 'pw')
            self.assertNoWords(file_text(enabled.storage.path, 'pw'), base, words, passphrase, 'after a mismatch')
            enable_login(enabled, words, passphrase, 'pw')
            for where, text in (('restore: db', restored.db.dump()), ('restore: file', file_text(path, 'pw')),
                                ('enable: db', enabled.db.dump()),
                                ('enable: file', file_text(enabled.storage.path, 'pw'))):
                self.assertNoWords(text, base, words, passphrase, where)
            before = restored.db.dump()
            sig, key = sign_login(restored.keystore, 'pw', _request('site.com'))
            self.assertEqual(before, restored.db.dump())
            node = restored.keystore.get_login_node('pw')
            secrets += [passphrase, node.to_xprv(), node.eckey.get_secret_bytes().hex(), key, sig,
                        pw_decode(restored.keystore.xprv, 'pw', version=1)]
        text = '\n'.join(records)
        self.assertIn('login: words do not match', text)
        self.assertIn('login: enabled', text)
        phrase = WORDS[24]
        self.assertNotIn(phrase, text)
        for a, b in zip(phrase.split(), phrase.split()[1:]):
            self.assertNotIn(f'{a} {b}', text)
        for secret in secrets:
            self.assertNotIn(secret, text)


class TestTheOldApp(_Base):
    """D5: the keystore of 1.2.0 over a keystore that carries the node"""

    def old_module(self):
        with open(FIXTURE, 'rb') as f:   # a missing fixture is an error here: red, never a skip
            src = f.read()
        self.assertEqual(FIXTURE_SHA256, hashlib.sha256(src).hexdigest())
        spec = importlib.util.spec_from_loader('electrum._keystore_v1_2_0', loader=None)
        mod = importlib.util.module_from_spec(spec)
        mod.__package__ = 'electrum'
        exec(compile(src, 'keystore_v1_2_0.py', 'exec'), mod.__dict__)
        return mod

    async def test_it_opens_signs_and_drops_the_node_on_its_rewrite(self):
        old = self.old_module()
        path, w = self.new(password='a', encrypt=False)
        db = Daemon._load_wallet(path, None, config=self.config).db
        old_ks = old.load_keystore(db, 'keystore')
        self.assertIs(type(old_ks), old.BIP32_KeyStore)
        old_ks.check_password('a')
        self.assertEqual(w.keystore.get_private_key((0, 0), 'a'), old_ks.get_private_key((0, 0), 'a'))
        self.assertEqual(w.keystore.xpub, old_ks.xpub)
        self.assertIn('lud05_xprv', db.get('keystore'))
        self.assertNotIn('lud05_xprv', old_ks.dump())
        # 1.2.x's password change: update_password, then save_keystore (db.put of its dump), then the write
        old_ks.update_password('a', 'b')
        db.put('keystore', old_ks.dump())
        db.write()
        self.assertNotIn('lud05_xprv', file_dict(path)['keystore'])
        again = Daemon._load_wallet(path, None, config=self.config)
        again.check_password('b')
        self.assertIsNone(again.keystore.lud05_xprv)
        self.assertEqual((False, True), (can_log_in(again), can_enable_login(again)))


class TestTheFieldsReaders(ElectrumTestCase):
    """linter (reads product sources as text, E11): the files under electrum/ that name the field `lud05_xprv` are
    exactly the keystore and lnurl_auth; a new reader turns this red and must be weighed (the disclosure boundary)"""

    def test_the_readers(self):
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'electrum')
        found = set()
        for d, _, files in os.walk(root):
            for f in files:
                if f.endswith(('.py', '.qml')):
                    p = os.path.join(d, f)
                    with open(p, 'rb') as fh:
                        if b'lud05_xprv' in fh.read():
                            found.add(os.path.relpath(p, os.path.dirname(root)))
        print(f'files naming lud05_xprv: {len(found)}')
        self.assertEqual({'electrum/keystore.py', 'electrum/lnurl_auth.py'}, found)
