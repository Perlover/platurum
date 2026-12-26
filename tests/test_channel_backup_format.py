"""Platurum, track backup-format (BR-258), plan v2 + edits E1-E4 of its re-check: a channel backup is encrypted and
authenticated with a key derived from the wallet's SECRET (seed words + passphrase, or the master private key), not
with the xpub; every legacy `channel_backup:` string still imports as before.

Behaviour (real objects: the core's LNWallet in the suite's MockLNWallet, over wallets of each type that holds
channels — Electrum words, BIP39 words at an account path, a master private key — and a watching-only wallet with a
lightning worker, as a file from an older version has; channels made by tests/lnhelpers.create_test_channels).
The expected values are literals from outside the code under test: the key computed by hand in this file (a second
implementation of plan D1, hashlib only), strings and records recorded on the base revision and by this tree
(tests/channel_backup_vectors.py), the refusal texts typed from the plan (D5), the base code's import results.

- TestKeyByHand (cell K19, edit E2): the key of two wallets equals the hand-computed literal.
- TestRecordedKeyed (K20, E2): a string of the new format recorded from this tree imports into a wallet restored
  from the same words; a body written by hand from the plan's envelope (D3) imports too.
- TestPublicMaterial (K1, K1b, acceptance 1): nothing public about a wallet opens its copy.
- TestRestore (K2, acceptance 2): same words + passphrase (+ path) imports; other words, passphrase or path refuse.
- TestTamper (K3, acceptance 3): every changed byte, a cut and an added byte refuse, nothing is written.
- TestLegacyStrings, TestLegacyPlaturum (K4, acceptance 4): the recorded legacy strings import exactly as the base
  code imported them; a wallet of other words refuses as before.
- TestIdempotence (K5, K5b, K18, acceptance 5, edits E1 and E3): twice is a no-op, a live channel is a no-op, an
  older record is refused, a legacy record of the same version replaces as before, the wrapper on a package of two.
- TestPackage (K6, K6b, K17, acceptance 6): several channels in one string, mixed record versions, an unreadable
  record, the package's own branches.
- TestCannotSweep (acceptance 4; reviews A N1, N3 / B F1): a record that cannot be used to request a force close
  warns as the base code did: one record, a package of two (with the count), the same record again.
- TestPassword (K7, acceptance 7): a locked wallet raises InvalidPassword on export and import, never the legacy
  format and never the refusal of other words; a password change keeps the key; a legacy string into a locked
  wallet asks no password (plan D6, review A N2).
- TestOldConsumer (K8, K8b): the legacy decoder refuses the new body by its version byte; a legacy forgery made
  with the xpub imports (the accepted cost of acceptance 4).
- TestNonce (K9), TestKeyless (K10, K10b): the export branch new / legacy, flipped by the keystore.
- TestCommands (K12): the CLI commands, with and without a password; the import command of a legacy string asks
  no password, as the base code (reviews A N5 / B F2).
Linters (read product source as text): TestDesktopLinter (K13), TestNoSecretInLog (K14).
QML (K11, K16, the announcement of K7): tests/qml/test_qml_channel_backup_format.py.
"""
import base64
import dataclasses
import hashlib
import hmac
import inspect
import os
import re

from electrum import crypto, keystore, lnchannel, lnutil, lnworker
from electrum.commands import Commands
from electrum.crypto import (pw_encode_with_version_and_mac, pw_decode_with_version_and_mac,
                             UnexpectedPasswordHashVersion)
from electrum.lnutil import (ImportedChannelBackupStorage, ChannelBackupNotForThisWallet, ChannelBackupPackageError,
                             encrypt_channel_backup_package)
from electrum.mnemonic import Mnemonic
from electrum.transaction import BCDataStream
from electrum.util import InvalidPassword, UserFacingException, bfh
import electrum_ecc as ecc

from . import ElectrumTestCase
from . import channel_backup_vectors as V
from .channel_backup_helpers import (wallet_from_text, wallet_from_bip39, open_channel, ELECTRUM_WORDS, BIP39_WORDS,
                                     BIP39_PATH)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAGIC = 'channel_backup:'

# plan v2 D5, typed from the plan (not taken from the code)
MSG_OTHER_WALLET = ("This channel backup cannot be opened by this wallet: it was made by a wallet with other seed "
                    "words, other custom words or another derivation path, or it was changed after it was made.")
MSG_WATCHING_ONLY = "This is a watching-only wallet."
MSG_NEWER_PRESENT = "You already have a newer version of this backup in your wallet."
# acceptance 4 ("as today"): typed from the base revision 4026af52b, LNWallet.import_channel_backup
MSG_CANNOT_SWEEP = ("The channel backup you imported cannot be used to request a force close. Please generate a new "
                    "backup. If you lost your wallet data, please open an issue on GitHub.")

# edit E2: the key, computed by k_by_hand() below (and once outside the tree, evidence/backup-format/recorded/)
K_ELECTRUM_9DK_ALICE = '27fa132d94ce72ff46fa539611a7edb4b5ed6353b13bbafd63920469a1d9077e'
K_BIP39_ABANDON_84_1_0 = 'eb387fbdf9a32dcb0ec0987a18caaa659269d435ef0f08d283e07f8992986e74'

_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_HARDENED = 0x80000000


def k_by_hand(bip32_seed: bytes, path: list) -> str:
    """plan v2 D1 written again without the product's code: BIP32 from the root seed along an all-hardened path
    (no curve point is needed), the child 9735' of the keystore key, HMAC-SHA256 with the tag of D1"""
    i = hmac.new(b"Bitcoin seed", bip32_seed, hashlib.sha512).digest()
    k, c = int.from_bytes(i[:32], 'big'), i[32:]
    for index in path + [9735]:
        i = hmac.new(c, b'\x00' + k.to_bytes(32, 'big') + (index | _HARDENED).to_bytes(4, 'big'), hashlib.sha512).digest()
        k, c = (int.from_bytes(i[:32], 'big') + k) % _N, i[32:]
    return hmac.new(k.to_bytes(32, 'big'), b"channel_backup_key_v1", hashlib.sha256).hexdigest()


def electrum_bip32_seed(words: str, passphrase: str) -> bytes:
    return hashlib.pbkdf2_hmac('sha512', words.encode(), b'electrum' + passphrase.encode(), 2048)


def bip39_bip32_seed(words: str, passphrase: str = '') -> bytes:
    return hashlib.pbkdf2_hmac('sha512', words.encode(), b'mnemonic' + passphrase.encode(), 2048)


def body_of(s: str) -> bytes:
    assert s.startswith(MAGIC), s[:20]
    return base64.b64decode(s[len(MAGIC):])


def string_of(body: bytes) -> str:
    return MAGIC + base64.b64encode(body).decode()


def by_hand(key: bytes, package: bytes, nonce: bytes = b'\x05' * 12) -> str:
    """a keyed string written from the plan's envelope (D3), not by the product's encoder"""
    aad = b'channel_backup:\x81'
    return string_of(b'\x81' + nonce + crypto.chacha20_poly1305_encrypt(
        key=key, nonce=nonce, associated_data=aad, data=package))


def package_of(*records: bytes, version: int = 1, tail: bytes = b'') -> bytes:
    vds = BCDataStream()
    vds.write_uint16(version)
    vds.write_compact_size(len(records))
    for r in records:
        vds.write_compact_size(len(r))
        vds.write(r)
    return bytes(vds.input) + tail


def outcome(call):
    """what a call did, as a value an assertion compares: ('returned', its value) or ('raised', class, text)"""
    try:
        return ('returned', call())
    except Exception as e:
        return ('raised', type(e).__name__, str(e))


async def async_outcome(awaitable):
    try:
        return ('returned', await awaitable)
    except Exception as e:
        return ('raised', type(e).__name__, str(e))


class DaemonStub:
    """what Commands reads of a daemon (commands.command's wrapper): its config and the wallet it has loaded"""

    def __init__(self, lw):
        self.config, self._wallet = lw.config, lw.wallet

    def get_wallet(self, path):
        return self._wallet


def legacy(record: bytes, xpub: str) -> str:
    return MAGIC + pw_encode_with_version_and_mac(record, xpub)


def serialize_v2(cb: ImportedChannelBackupStorage) -> bytes:
    """a v2 record (as tests/test_lnwallet.py serialize_v2_channel_backup)"""
    vds = BCDataStream()
    vds.write_uint16(2)
    vds.write_boolean(cb.is_initiator)
    vds.write_bytes(cb.privkey, 32)
    vds.write_bytes(cb.channel_seed, 32)
    vds.write_bytes(cb.node_id, 33)
    vds.write_bytes(bfh(cb.funding_txid), 32)
    vds.write_uint16(cb.funding_index)
    vds.write_string(cb.funding_address)
    vds.write_bytes(cb.remote_payment_pubkey, 33)
    vds.write_bytes(cb.remote_revocation_pubkey, 33)
    vds.write_uint16(cb.local_delay)
    vds.write_uint16(cb.remote_delay)
    vds.write_string(cb.host)
    vds.write_uint16(cb.port)
    vds.write_bytes(ecc.ECPrivkey(cb.local_payment_basepoint).get_public_key_bytes(), 33)
    vds.write_bytes(cb.multisig_funding_privkey, 32)
    return bytes(vds.input)


class _Case(ElectrumTestCase):

    def imported(self, lw) -> dict:
        return dict(lw.db.get_dict('imported_channel_backups'))

    def alice(self, **kw):
        return wallet_from_text(self, ELECTRUM_WORDS, passphrase='alice', **kw)

    def bob(self, **kw):
        return wallet_from_text(self, ELECTRUM_WORDS, passphrase='bob', **kw)

    def zprv(self, passphrase='zed') -> str:
        return keystore.from_seed(ELECTRUM_WORDS, passphrase=passphrase).get_master_private_key(None)

    def kinds(self):
        """(name, a fresh wallet maker) for every type that holds channels (plan v2 D1)"""
        zprv = self.zprv()
        return [('electrum', self.alice), ('bip39', lambda: wallet_from_bip39(self)),
                ('xprv', lambda: wallet_from_text(self, zprv))]

    def assertRefused(self, lw, s, message=MSG_OTHER_WALLET):
        before = self.imported(lw)
        with self.assertRaises(UserFacingException) as cm:
            lw.import_channel_backup(s)
        self.assertEqual(message, str(cm.exception))
        self.assertEqual(before, self.imported(lw))


class TestKeyByHand(_Case):

    async def test_the_key_of_electrum_words_and_passphrase(self):  # K19
        expected = k_by_hand(electrum_bip32_seed('9dk', 'alice'), [0])  # Electrum segwit keystore: m/0'
        self.assertEqual(K_ELECTRUM_9DK_ALICE, expected)
        self.assertEqual(K_ELECTRUM_9DK_ALICE, self.alice()._channel_backup_key().hex())

    async def test_the_key_of_bip39_words_at_their_path(self):  # K19
        expected = k_by_hand(bip39_bip32_seed(BIP39_WORDS), [84, 1, 0])
        self.assertEqual(K_BIP39_ABANDON_84_1_0, expected)
        self.assertEqual(K_BIP39_ABANDON_84_1_0, wallet_from_bip39(self)._channel_backup_key().hex())


class TestRecordedKeyed(_Case):

    async def test_the_recorded_string_imports_into_the_same_words(self):  # K20
        self.assertEqual(0x81, body_of(V.KEYED_STRING)[0])
        lw = self.bob()
        lw.import_channel_backup(V.KEYED_STRING)
        self.assertEqual({V.CHANNEL_ID: V.RECORD}, self.imported(lw))

    async def test_a_body_written_by_hand_imports(self):  # K20: the envelope of D3, from the plan
        lw = self.alice()
        s = by_hand(bfh(K_ELECTRUM_9DK_ALICE), package_of(bfh(V.RECORD)))
        self.assertEqual([(0, bfh(V.CHANNEL_ID), 'imported')], lw.import_channel_backups(s))
        self.assertEqual({V.CHANNEL_ID: V.RECORD}, self.imported(lw))


class TestPublicMaterial(_Case):

    async def test_nothing_public_opens_a_copy(self):  # K1
        tag = b"channel_backup_key_v1"
        for name, make in self.kinds():
            with self.subTest(name):
                lw = make()
                chan = open_channel(self, lw)
                s = lw.export_channel_backup(chan.channel_id)
                body = body_of(s)
                self.assertEqual(0x81, body[0])
                w = lw.wallet
                public = [w.get_master_public_key(), w.get_fingerprint(), w.keystore.get_root_fingerprint(),
                          w.get_receiving_addresses()[0], w.get_change_addresses()[0], lw.node_keypair.pubkey.hex(),
                          chan.node_id.hex(), chan.get_funding_address()]
                self.assertEqual([], [i for i, p in enumerate(public) if not p])  # every item is there to try
                # (not tried: the legacy decoder, which refuses this body by its version byte with any password, K8)
                for p in public:
                    for key in (hashlib.sha256(p.encode()).digest(), hmac.new(p.encode(), tag, hashlib.sha256).digest()):
                        with self.assertRaises(ChannelBackupNotForThisWallet):
                            lnutil.decrypt_channel_backup_package(body, key)

    async def test_a_watching_only_wallet_of_the_same_xpub_refuses(self):  # K1b
        lw = self.alice()
        chan = open_channel(self, lw)
        s = lw.export_channel_backup(chan.channel_id)
        watcher = wallet_from_text(self, lw.wallet.get_master_public_key())
        self.assertTrue(watcher.wallet.is_watching_only())
        self.assertEqual(lw.wallet.get_fingerprint(), watcher.wallet.get_fingerprint())
        self.assertRefused(watcher, s, MSG_WATCHING_ONLY)


class TestRestore(_Case):

    async def check(self, make_source, make_same, others):
        src = make_source()
        chan = open_channel(self, src)
        self.assertEqual(V.CHANNEL_ID, chan.channel_id.hex())
        record = src.create_channel_backup(chan.channel_id).to_bytes().hex()
        s = src.export_channel_backup(chan.channel_id)
        same = make_same()
        same.import_channel_backup(s)
        self.assertEqual({V.CHANNEL_ID: record}, self.imported(same))
        for name, make in others:
            with self.subTest(name):
                self.assertRefused(make(), s)

    async def test_electrum_words(self):  # K2
        other_words = Mnemonic('en').make_seed(seed_type='segwit')
        await self.check(self.alice, self.alice, [
            ('other passphrase', lambda: wallet_from_text(self, ELECTRUM_WORDS, passphrase='mallory')),
            ('no passphrase', lambda: wallet_from_text(self, ELECTRUM_WORDS)),
            ('other words', lambda: wallet_from_text(self, other_words, passphrase='alice')),
        ])

    async def test_bip39_words(self):  # K2: the path is a part of the key (plan v2 D1)
        await self.check(lambda: wallet_from_bip39(self), lambda: wallet_from_bip39(self), [
            ('other passphrase', lambda: wallet_from_bip39(self, passphrase='x')),
            ('other path', lambda: wallet_from_bip39(self, path="m/84'/1'/1'")),
            ('other words', lambda: wallet_from_bip39(self, ' '.join(['zoo'] * 11 + ['wrong']))),
        ])

    async def test_master_private_key(self):  # K2
        zprv = self.zprv()
        await self.check(lambda: wallet_from_text(self, zprv), lambda: wallet_from_text(self, zprv), [
            ('other key', lambda: wallet_from_text(self, self.zprv('zee'))),
        ])


class TestTamper(_Case):

    async def test_every_changed_byte_refuses(self):  # K3
        lw = self.bob()
        body = body_of(V.KEYED_STRING)
        for pos in range(len(body)):
            changed = bytearray(body)
            changed[pos] ^= 0x01
            with self.subTest(pos=pos):
                if pos == 0:  # 0x80: not the keyed version byte, the legacy path refuses it by its version
                    with self.assertRaises(UnexpectedPasswordHashVersion) as cm:
                        lw.import_channel_backup(string_of(bytes(changed)))
                    self.assertEqual(128, cm.exception.version)
                    self.assertEqual({}, self.imported(lw))
                else:
                    self.assertRefused(lw, string_of(bytes(changed)))
        self.assertRefused(lw, string_of(body[:-1]))
        self.assertRefused(lw, string_of(body + b'\x00'))
        self.assertRefused(lw, string_of(body[:28]))  # shorter than version + nonce + tag
        lw.import_channel_backup(V.KEYED_STRING)  # the untouched one still imports
        self.assertEqual({V.CHANNEL_ID: V.RECORD}, self.imported(lw))


class TestLegacyStrings(_Case):
    TESTNET = True  # the upstream vectors

    async def test_the_upstream_strings_import_as_the_base_code_did(self):  # K4
        vpub = "vpub5UQGRCM7BGYjn1ttbgxRW9yMXAwWvTXD4LSxs3F9EvEZxYdB3AwYsXG3vKtyJyjuRQKFQBaVZ7cMqNVHFZsk2Rm5HoRNcAJnPPNiEhxW8et"
        for name, text, s, cid, rec in [
                ('v0', ELECTRUM_WORDS, V.LEGACY_V0, V.LEGACY_V0_CHANNEL_ID, V.LEGACY_V0_IMPORTED),
                ('v1', ELECTRUM_WORDS, V.LEGACY_V1, V.LEGACY_V1_CHANNEL_ID, V.LEGACY_V1_IMPORTED),
                ('v3', vpub, V.LEGACY_V3, V.LEGACY_V3_CHANNEL_ID, V.LEGACY_V3_IMPORTED)]:
            with self.subTest(name):
                lw = wallet_from_text(self, text)
                lw.import_channel_backup(s)
                self.assertEqual({cid: rec}, self.imported(lw))
                lw.import_channel_backup(s)  # again: as the base code, no error, the same record
                self.assertEqual({cid: rec}, self.imported(lw))
                self.assertEqual([cid], [c.hex() for c in lw.channel_backups])


class TestLegacyPlaturum(_Case):

    async def test_a_string_of_platurum_1_0_0_imports_as_before(self):  # K4
        self.assertEqual(0x01, body_of(V.LEGACY_PLATURUM_1_0_0)[0])
        lw = self.bob()
        self.assertEqual(V.BOB_FINGERPRINT, lw.wallet.get_fingerprint())
        lw.import_channel_backup(V.LEGACY_PLATURUM_1_0_0)
        self.assertEqual({V.CHANNEL_ID: V.RECORD}, self.imported(lw))
        other = wallet_from_text(self, ELECTRUM_WORDS, passphrase='carol')
        with self.assertRaises(InvalidPassword) as cm:  # the base code: "InvalidPassword: Incorrect password"
            other.import_channel_backup(V.LEGACY_PLATURUM_1_0_0)
        self.assertEqual('Incorrect password', str(cm.exception))
        self.assertEqual({}, self.imported(other))


class TestIdempotence(_Case):

    async def check_twice(self, lw, s):
        lw.import_channel_backup(s)
        cid = bfh(V.CHANNEL_ID)
        before = (self.imported(lw), lw._channel_backups[cid], set(lw.lnwatcher.callbacks))
        lw.import_channel_backup(s)
        self.assertEqual(before[0], self.imported(lw))
        self.assertIs(before[1], lw._channel_backups[cid])
        self.assertEqual(before[2], set(lw.lnwatcher.callbacks))
        self.assertEqual([(0, cid, 'already_present')], lw.import_channel_backups(s))

    async def test_a_keyed_copy_twice(self):  # K5
        await self.check_twice(self.bob(), V.KEYED_STRING)

    async def test_a_legacy_copy_twice(self):  # K5
        await self.check_twice(self.bob(), V.LEGACY_PLATURUM_1_0_0)

    async def test_the_own_copy_into_the_wallet_with_the_channel(self):  # K5 (was 'Channel already in wallet')
        lw = self.alice()
        chan = open_channel(self, lw)
        s = lw.export_channel_backup(chan.channel_id)
        lw.import_channel_backup(s)
        self.assertEqual({}, self.imported(lw))
        self.assertIs(chan, lw.channels[chan.channel_id])
        self.assertEqual([(0, chan.channel_id, 'live_channel')], lw.import_channel_backups(s))

    async def test_an_older_record_is_refused(self):  # K5b
        lw = self.bob()
        lw.import_channel_backup(V.KEYED_STRING)
        older = legacy(serialize_v2(ImportedChannelBackupStorage.from_bytes(bfh(V.RECORD))), V.BOB_FINGERPRINT)
        self.assertEqual([(0, bfh(V.CHANNEL_ID), 'older_than_present')], lw.import_channel_backups(older))
        self.assertRefused(lw, older, MSG_NEWER_PRESENT)
        self.assertEqual({V.CHANNEL_ID: V.RECORD}, self.imported(lw))

    async def test_the_wrapper_on_a_package_with_an_unreadable_record(self):  # K5b, edit E3
        lw = self.alice()
        s = by_hand(bfh(K_ELECTRUM_9DK_ALICE), package_of(bfh(V.RECORD), b'\x09\x00' + b'\x00' * 40))
        with self.assertRaises(UserFacingException) as cm:
            lw.import_channel_backup(s)
        self.assertEqual("unknown version for channel backup: 9\n\n1 of 2 channel backups were imported.",
                         str(cm.exception))
        self.assertEqual({V.CHANNEL_ID: V.RECORD}, self.imported(lw))  # written before the exception

    async def test_the_wrapper_on_one_unreadable_record_raises_as_before(self):  # K5b: one record, as the base
        lw = self.alice()
        s = by_hand(bfh(K_ELECTRUM_9DK_ALICE), package_of(b'\x09\x00' + b'\x00' * 40))
        with self.assertRaises(Exception) as cm:
            lw.import_channel_backup(s)
        self.assertEqual("unknown version for channel backup: 9", str(cm.exception))
        self.assertEqual({}, self.imported(lw))

    async def test_a_legacy_record_of_the_same_version_replaces(self):  # K18, edit E1: as before (acceptance 4)
        lw = self.bob()
        lw.import_channel_backup(V.KEYED_STRING)
        moved = dataclasses.replace(ImportedChannelBackupStorage.from_bytes(bfh(V.RECORD)), host='203.0.113.5', port=9735)
        self.assertEqual([(0, bfh(V.CHANNEL_ID), 'replaced')],
                         lw.import_channel_backups(legacy(moved.to_bytes(), V.BOB_FINGERPRINT)))
        self.assertEqual({V.CHANNEL_ID: moved.to_bytes().hex()}, self.imported(lw))
        self.assertEqual('203.0.113.5', lw.channel_backups[bfh(V.CHANNEL_ID)].cb.host)


class TestPackage(_Case):

    async def test_two_channels_in_one_string(self):  # K6
        src = self.alice()
        a = open_channel(self, src, seed=b'\x07' * 32)
        b = open_channel(self, src, seed=b'\x08' * 32)
        s = src.export_channel_backups([a.channel_id, b.channel_id])
        self.assertEqual(0x81, body_of(s)[0])
        dst = self.alice()
        self.assertEqual([(0, a.channel_id, 'imported'), (1, b.channel_id, 'imported')], dst.import_channel_backups(s))
        self.assertEqual({a.channel_id.hex(): src.create_channel_backup(a.channel_id).to_bytes().hex(),
                          b.channel_id.hex(): src.create_channel_backup(b.channel_id).to_bytes().hex()},
                         self.imported(dst))

    async def test_records_of_two_versions(self):  # K6: records are carried as they are
        src = self.alice()
        a = open_channel(self, src, seed=b'\x07' * 32)
        b = open_channel(self, src, seed=b'\x08' * 32)
        v2 = serialize_v2(src.create_channel_backup(a.channel_id))
        v3 = src.create_channel_backup(b.channel_id).to_bytes()
        s = encrypt_channel_backup_package([v2, v3], src._channel_backup_key())
        dst = self.alice()
        dst.import_channel_backup(s)
        self.assertEqual({a.channel_id.hex(): v2.hex(), b.channel_id.hex(): v3.hex()}, self.imported(dst))
        self.assertEqual([2, 3], [dst.channel_backups[c].cb.backup_version for c in (a.channel_id, b.channel_id)])

    async def test_an_unreadable_record_among_readable_ones(self):  # K6b, edit E4 of v1
        src = self.alice()
        a = open_channel(self, src, seed=b'\x07' * 32)
        b = open_channel(self, src, seed=b'\x08' * 32)
        ra, rb = (src.create_channel_backup(c.channel_id).to_bytes() for c in (a, b))
        s = by_hand(bfh(K_ELECTRUM_9DK_ALICE), package_of(ra, b'\x09\x00' + b'\x00' * 40, rb))
        dst = self.alice()
        self.assertEqual([(0, a.channel_id, 'imported'), (1, None, 'unreadable'), (2, b.channel_id, 'imported')],
                         dst.import_channel_backups(s))
        self.assertEqual({a.channel_id.hex(), b.channel_id.hex()}, set(self.imported(dst)))

    async def test_the_branches_of_the_package(self):  # K17
        key = bfh(K_ELECTRUM_9DK_ALICE)
        record = bfh(V.RECORD)
        lw = self.alice()
        with self.assertRaises(ChannelBackupPackageError) as cm:
            lw.import_channel_backups(by_hand(key, package_of(record, version=2)))
        self.assertEqual('unknown version for channel backup package: 2', str(cm.exception))
        self.assertEqual([], lw.import_channel_backups(by_hand(key, package_of())))  # n = 0
        past_end = b'\x01\x00' + b'\x01' + b'\xfd\xff\x00' + record[:16]  # one record of 255 bytes, 16 there
        with self.assertRaises(ChannelBackupPackageError) as cm:
            lw.import_channel_backups(by_hand(key, past_end))
        self.assertTrue(str(cm.exception).startswith('malformed channel backup package'), str(cm.exception))
        self.assertEqual({}, self.imported(lw))
        # track restore-lightning (plan v2 F3, coordinator's decision 7): the import reads the tail as TLV fields — bytes
        # that are not a field are a package this version cannot parse; a well-formed later field is skipped
        with self.assertRaises(ChannelBackupPackageError) as cm:
            lw.import_channel_backups(by_hand(key, package_of(record, tail=b'a later field')))
        self.assertTrue(str(cm.exception).startswith('malformed channel backup package'), str(cm.exception))
        self.assertEqual({}, self.imported(lw))
        self.assertEqual([(0, bfh(V.CHANNEL_ID), 'imported')],
                         lw.import_channel_backups(by_hand(key, package_of(record, tail=bytes.fromhex('0903') + b'abc'))))
        self.assertEqual({V.CHANNEL_ID: V.RECORD}, self.imported(lw))
        with self.assertRaises(ValueError):
            encrypt_channel_backup_package([], key)


class TestCannotSweep(_Case):
    """a v2 record of an anchor channel (Electrum 4.6-4.8.1) imported into a wallet of another lightning key (bob's
    channel, alice imports), as after a restore from BIP39 words, whose lightning key is random"""

    def cannot_sweep_v2(self):
        src = self.bob()
        chan = open_channel(self, src)
        # a multisig key not derived from the channel seed: from_bytes takes the v2 record for an anchor channel
        cb = dataclasses.replace(src.create_channel_backup(chan.channel_id), multisig_funding_privkey=b'\x11' * 32)
        return chan.channel_id, serialize_v2(cb)

    def strings_of_one(self, record):
        """a string of each format carrying the one record, for alice"""
        return [('legacy', legacy(record, self.alice().wallet.get_fingerprint())),
                ('keyed', by_hand(bfh(K_ELECTRUM_9DK_ALICE), package_of(record)))]

    def assertCannotSweep(self, lw, cid):
        cb = lw.channel_backups[cid]
        self.assertEqual((2, True, False), (cb.cb.backup_version, cb.has_anchors(), cb.can_sweep_their_ctx_to_remote()))

    async def test_one_record_warns_as_before(self):  # acceptance 4; A N1 / B F1
        cid, v2 = self.cannot_sweep_v2()
        for name, s in self.strings_of_one(v2):
            with self.subTest(name):
                dst = self.alice()
                with self.assertRaises(UserFacingException) as cm:
                    dst.import_channel_backup(s)
                self.assertEqual(MSG_CANNOT_SWEEP, str(cm.exception))
                self.assertEqual({cid.hex(): v2.hex()}, self.imported(dst))  # written, as the base code wrote it
                self.assertCannotSweep(dst, cid)

    async def test_a_package_of_two_warns_with_the_count(self):  # A N1 / B F1, edit E3: all written, then raised
        cid, v2 = self.cannot_sweep_v2()
        src = self.alice()
        other = open_channel(self, src, seed=b'\x08' * 32)
        v3 = src.create_channel_backup(other.channel_id).to_bytes()
        dst = self.alice()
        s = by_hand(bfh(K_ELECTRUM_9DK_ALICE), package_of(v2, v3))
        with self.assertRaises(UserFacingException) as cm:
            dst.import_channel_backup(s)
        self.assertEqual(MSG_CANNOT_SWEEP + "\n\n2 of 2 channel backups were imported.", str(cm.exception))
        self.assertEqual({cid.hex(): v2.hex(), other.channel_id.hex(): v3.hex()}, self.imported(dst))
        self.assertCannotSweep(dst, cid)
        # a package again: quiet, as plan D4 (a repeat of a package, with its count wording, goes to BR-259)
        self.assertEqual(('returned', None), outcome(lambda: dst.import_channel_backup(s)))

    async def test_the_same_record_again_warns_again(self):  # A N3: the base code warned at every import
        cid, v2 = self.cannot_sweep_v2()
        for name, s in self.strings_of_one(v2):
            with self.subTest(name):
                dst = self.alice()
                with self.assertRaises(UserFacingException):
                    dst.import_channel_backup(s)
                before = (self.imported(dst), dst._channel_backups[cid], set(dst.lnwatcher.callbacks))
                with self.assertRaises(UserFacingException) as cm:
                    dst.import_channel_backup(s)
                self.assertEqual(MSG_CANNOT_SWEEP, str(cm.exception))
                self.assertEqual(before[0], self.imported(dst))  # nothing touched (acceptance 5)
                self.assertIs(before[1], dst._channel_backups[cid])
                self.assertEqual(before[2], set(dst.lnwatcher.callbacks))
                self.assertEqual([(0, cid, 'already_present')], dst.import_channel_backups(s))


class TestPassword(_Case):

    async def test_a_locked_wallet(self):  # K7
        lw = self.alice(password='pw')
        chan = open_channel(self, lw)
        s = lw.export_channel_backup(chan.channel_id)  # unlocked, as every wallet the QML GUI loads
        self.assertEqual(0x81, body_of(s)[0])
        lw.wallet.lock_wallet()
        with self.assertRaises(InvalidPassword) as cm:
            lw.export_channel_backup(chan.channel_id)
        self.assertIs(InvalidPassword, type(cm.exception))
        with self.assertRaises(InvalidPassword) as cm:
            lw.export_channel_backups([chan.channel_id])
        self.assertIs(InvalidPassword, type(cm.exception))
        with self.assertRaises(InvalidPassword) as cm:
            lw.decrypt_channel_backups(s)
        self.assertIs(InvalidPassword, type(cm.exception))
        with self.assertRaises(InvalidPassword):
            lw.export_channel_backup(chan.channel_id, password='nope')
        self.assertEqual(0x81, body_of(lw.export_channel_backup(chan.channel_id, password='pw'))[0])

    async def test_import_into_a_locked_wallet_of_the_same_words(self):  # K7: never the refusal of other words
        src = self.alice()
        chan = open_channel(self, src)
        s = src.export_channel_backup(chan.channel_id)
        dst = self.alice(password='pw')
        dst.wallet.lock_wallet()
        with self.assertRaises(InvalidPassword) as cm:
            dst.import_channel_backup(s)
        self.assertIs(InvalidPassword, type(cm.exception))
        self.assertEqual({}, self.imported(dst))
        dst.import_channel_backup(s, password='pw')
        self.assertEqual([V.CHANNEL_ID], list(self.imported(dst)))

    async def test_a_legacy_string_into_a_locked_wallet(self):  # plan D6, A N2: no password, as before
        lw = self.bob(password='pw')
        lw.wallet.lock_wallet()  # as a desktop wallet with a password is
        self.assertEqual(('returned', None), outcome(lambda: lw.import_channel_backup(V.LEGACY_PLATURUM_1_0_0)))
        self.assertEqual({V.CHANNEL_ID: V.RECORD}, self.imported(lw))

    async def test_a_password_change_keeps_the_key(self):  # K7
        lw = self.alice(password='pw')
        chan = open_channel(self, lw)
        s = lw.export_channel_backup(chan.channel_id)
        lw.wallet.update_password('pw', 'pw2')
        lw.wallet.unlock('pw2')
        self.assertEqual(K_ELECTRUM_9DK_ALICE, lw._channel_backup_key().hex())
        self.assertEqual([lw.create_channel_backup(chan.channel_id).to_bytes()], lw.decrypt_channel_backups(s))

    async def test_a_wallet_without_password(self):  # K7: None is the password of a wallet that has none
        lw = self.alice()
        self.assertFalse(lw.wallet.has_password())
        self.assertEqual(K_ELECTRUM_9DK_ALICE, lw._channel_backup_key().hex())
        # a password given for a plaintext keystore (as the CLI passes --password for an encrypted file) is not
        # used to decrypt the keystore
        self.assertEqual(K_ELECTRUM_9DK_ALICE, lw._channel_backup_key('a file password').hex())


class TestOldConsumer(_Case):

    async def test_the_legacy_decoder_refuses_the_new_body(self):  # K8: what Platurum 1.0.0 and Electrum run
        with self.assertRaises(UnexpectedPasswordHashVersion) as cm:
            pw_decode_with_version_and_mac(V.KEYED_STRING[len(MAGIC):], V.BOB_FINGERPRINT)
        self.assertEqual(129, cm.exception.version)

    async def test_a_legacy_forgery_made_with_the_xpub_imports(self):  # K8b: the accepted cost of acceptance 4
        victim = self.bob()
        forged = dataclasses.replace(ImportedChannelBackupStorage.from_bytes(bfh(V.RECORD)), host='198.51.100.7')
        victim.import_channel_backup(legacy(forged.to_bytes(), victim.wallet.get_fingerprint()))
        self.assertEqual('198.51.100.7', victim.channel_backups[bfh(V.CHANNEL_ID)].cb.host)


class TestNonce(_Case):

    async def test_two_exports_differ_and_both_open(self):  # K9
        lw = self.alice()
        chan = open_channel(self, lw)
        s1, s2 = lw.export_channel_backup(chan.channel_id), lw.export_channel_backup(chan.channel_id)
        self.assertNotEqual(body_of(s1)[1:13], body_of(s2)[1:13])
        self.assertEqual(lw.decrypt_channel_backups(s1), lw.decrypt_channel_backups(s2))


class TestKeyless(_Case):

    async def test_the_export_branch_of_each_type(self):  # K10
        for name, make in self.kinds():
            with self.subTest(name):
                lw = make()
                chan = open_channel(self, lw)
                self.assertTrue(lw.channel_backups_are_private())
                self.assertEqual(0x81, body_of(lw.export_channel_backup(chan.channel_id))[0])
        watcher = wallet_from_text(self, self.alice().wallet.get_master_public_key())
        chan = open_channel(self, watcher)
        self.assertFalse(watcher.channel_backups_are_private())
        s = watcher.export_channel_backup(chan.channel_id)
        self.assertEqual(0x01, body_of(s)[0])
        self.assertEqual(watcher.create_channel_backup(chan.channel_id).to_bytes(),
                         pw_decode_with_version_and_mac(s[len(MAGIC):], watcher.wallet.get_fingerprint()))
        with self.assertRaises(UserFacingException) as cm:
            watcher.export_channel_backups([chan.channel_id])
        self.assertEqual(MSG_WATCHING_ONLY, str(cm.exception))

    async def test_a_keystore_made_watching_only(self):  # K10: the writer under disable_keystore
        lw = self.alice()
        lw.wallet._update_keystore(lw.wallet.keystore.watching_only_keystore())
        chan = open_channel(self, lw)
        self.assertFalse(lw.channel_backups_are_private())
        self.assertEqual(0x01, body_of(lw.export_channel_backup(chan.channel_id))[0])

    async def test_a_keystore_enabled(self):  # K10b: the writer under enable_keystore (needs a storage to run)
        watcher = wallet_from_text(self, self.alice().wallet.get_master_public_key())
        watcher.wallet._update_keystore(keystore.from_seed(ELECTRUM_WORDS, passphrase='alice'))
        self.assertTrue(watcher.channel_backups_are_private())
        chan = open_channel(self, watcher)
        s = watcher.export_channel_backup(chan.channel_id)
        self.assertEqual(0x81, body_of(s)[0])
        same = self.alice()
        same.import_channel_backup(s)
        self.assertEqual([V.CHANNEL_ID], list(self.imported(same)))


class TestCommands(_Case):

    async def test_export_and_import_commands(self):  # K12
        cmds = Commands(config=self.alice().config)
        src = self.alice(password='pw')
        chan = open_channel(self, src)
        point = f"{chan.funding_outpoint.txid}:{chan.funding_outpoint.output_index}"
        src.wallet.lock_wallet()
        s = await cmds.export_channel_backup(point, password='pw', wallet=src.wallet)
        self.assertEqual(0x81, body_of(s)[0])
        locked = self.alice(password='pw')
        locked.wallet.lock_wallet()
        with self.assertRaises(InvalidPassword) as cm:  # without a daemon: the password is an argument (plan D2)
            await cmds.import_channel_backup(s, wallet=locked.wallet)
        self.assertIs(InvalidPassword, type(cm.exception))
        self.assertEqual({}, self.imported(locked))
        self.assertIsNone(await cmds.import_channel_backup(s, password='pw', wallet=locked.wallet))
        self.assertEqual([V.CHANNEL_ID], list(self.imported(locked)))
        open_wallet = self.alice()  # no password at all
        self.assertIsNone(await cmds.import_channel_backup(s, wallet=open_wallet.wallet))
        self.assertEqual([V.CHANNEL_ID], list(self.imported(open_wallet)))

    async def test_the_import_command_as_before(self):  # A N5 / B F2: as the base code, a legacy string asks nothing
        cmds = Commands(config=self.alice().config)
        locked = self.bob(password='pw')
        locked.wallet.lock_wallet()  # no daemon (an offline command), no --password
        self.assertEqual(('returned', None),
                         await async_outcome(cmds.import_channel_backup(V.LEGACY_PLATURUM_1_0_0, wallet=locked.wallet)))
        self.assertEqual({V.CHANNEL_ID: V.RECORD}, self.imported(locked))
        # a keyed string, through a daemon whose wallet the `unlock` command unlocked, no --password
        src = self.alice()
        chan = open_channel(self, src)
        s = src.export_channel_backup(chan.channel_id)
        dst = self.alice(password='pw')
        dst.wallet.lock_wallet()
        daemon_cmds = Commands(config=dst.config, daemon=DaemonStub(dst))
        await daemon_cmds.unlock(password='pw')
        self.assertEqual(('returned', None), await async_outcome(daemon_cmds.import_channel_backup(s)))
        self.assertEqual([V.CHANNEL_ID], list(self.imported(dst)))


class TestDesktopLinter(ElectrumTestCase):
    """linter: reads gui/qt sources as text (the suite has no harness of the Qt widgets). The falsifier: an export
    or a keyed import of the desktop GUI without the password of a protected call."""

    def read(self, rel):
        with open(os.path.join(ROOT, rel)) as f:
            return f.read()

    def test_every_desktop_export_and_keyed_import_has_a_password(self):  # K13
        mw = self.read('electrum/gui/qt/main_window.py')
        cl = self.read('electrum/gui/qt/channels_list.py')
        self.assertNotIn('lnworker.export_channel_backup', cl)
        self.assertIn('self.main_window.show_channel_backup(channel_id)', cl)
        calls = re.findall(r'lnworker\.export_channel_backup\(([^)]*)\)', mw)
        self.assertEqual(['chan.channel_id, password=password', 'channel_id, password=password'], calls)
        self.assertIn('    @protected\n    def show_channel_backup(self, channel_id: bytes, password):', mw)
        self.assertIn('    @protected\n    def _import_keyed_channel_backup(self, encrypted: str, password):', mw)
        self.assertIn('import_channel_backup(encrypted, password=password)', mw)
        self.assertIn('lambda args: self.on_open_channel_success(args, password=password)', mw)


class TestNoSecretInLog(ElectrumTestCase):
    """linter: reads the source of the new functions as text. The falsifier: a log line added there that carries
    the key, the string or the body."""

    def test_the_only_log_lines(self):  # K14
        # track state-carry, fix round 1 (review B N-5): the judge's side holds the same record bytes (field 4 and field 5
        # of a place, the carry of the package) — imported here, where it is read: the QML module needs PyQt6
        from electrum.gui.qml import qechannelbackup
        lines = []
        for f in (lnworker.LNWallet.export_channel_backup, lnworker.LNWallet._channel_backup_key,
                  lnworker.LNWallet.export_channel_backups, lnworker.LNWallet.decrypt_channel_backups,
                  lnworker.LNWallet.import_channel_backup, lnworker.LNWallet._import_channel_backups,
                  lnworker.LNWallet._import_channel_backup_record, lnutil.channel_backup_key_from_xprv,
                  lnutil.encrypt_channel_backup_package, lnutil.decrypt_channel_backup_package,
                  lnutil.parse_channel_backup_package, lnutil.channel_backup_body,
                  # track restore-lightning (plan v2 F6): the reader of a source and the merge see the key and the body
                  lnworker.LNWallet.read_channel_backup_source, lnworker.LNWallet._open_channel_backup_token,
                  lnworker.LNWallet.import_channel_backup_packages, lnworker.LNWallet._import_packages,
                  lnworker.LNWallet._decrypt_channel_backup_package, lnutil.channel_backup_package_hash,
                  lnutil.channel_backup_tombstones, lnutil.parse_channel_backup_package_with_tail,
                  # track state-write (plan v2 F15): the state record carries the other node's revocation secrets and
                  # its signature
                  lnutil.ChannelStateRecord.to_bytes, lnutil.ChannelStateRecord.from_bytes,
                  lnutil.ChannelStateRecord.revocation_store_items, lnutil._parse_channel_states_field,
                  lnutil._channel_states_field, lnchannel.Channel.state_backup_record,
                  lnworker.LNWallet.wallet_channel_state_records, lnworker.LNWallet.export_channel_backup_records,
                  # track state-carry (BR-299): field 5 carries the same records, imported from another instance
                  lnutil._channel_carried_field, lnutil._parse_channel_carried_field,
                  lnworker.LNWallet.wallet_carried_state_records, lnworker._ss_carried_records,
                  # fix round 1 (review B N-5): the readers that hand those bytes on and the judge that compares them
                  lnworker.LNWallet.read_channel_backup_place, lnworker.LNWallet._ss_import_evidence,
                  lnworker.LNWallet._ss_reread, qechannelbackup._carried_summary, qechannelbackup._carried_ahead,
                  qechannelbackup._behind_of, qechannelbackup.judge, qechannelbackup.QEChannelBackup._package_facts,
                  qechannelbackup.QEChannelBackup._package_of, qechannelbackup.QEChannelBackup._text_for,
                  # track closed-judge (BR-773): a place's record of a closed channel, kept in the wallet
                  qechannelbackup.closed_channel_record, qechannelbackup.adds_to, qechannelbackup.kept_closed_states,
                  qechannelbackup.QEChannelBackup._keep_closed_states, qechannelbackup._PlaceWriter._execute,
                  qechannelbackup._PlaceWriter._ask_again):
            lines += [ln.strip() for ln in inspect.getsource(f).split('\n') if 'logger' in ln or re.search(r'\bprint\(', ln)]
        self.assertEqual([
            "self.logger.warning('this wallet has no private keys: its channel backup is encrypted with its xpub')",
            "self.logger.info(f'importing channel backup: {channel_id.hex()}')",
            "_logger.info(f'channel backup: place {self.place_id}: it knows more of a closed channel: kept, a new round')",
            "_logger.info(f'channel backup: place {self.place_id}: io at mismatch (read back {len(back)} bytes, '",
        ], lines)
