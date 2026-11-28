"""Platurum, track backup-places (BR-259 slice 1), plan v2 + edits E1-E7 of its re-check: the core's side of the ONE
package of a wallet — what it holds, its number and node in the package's tail, reading a place without importing.

Behaviour (real objects: the core's LNWallet in the suite's MockLNWallet over Electrum and BIP39 wallets, channels made
by tests/lnhelpers.create_test_channels, a real payment between the two sides of a channel by tests/test_lnchannel's
pay_alice_to_bob). The expected values come from outside the code under test: records recorded on earlier revisions
(tests/channel_backup_vectors.py), the bytes of the tail typed from plan v2 Р-С, the key of BR-258 computed by hand
(tests/test_channel_backup_format.py K_ELECTRUM_9DK_ALICE), the file name recomputed here with hashlib/hmac.

- TestTheTail (Ц20): the TLV bytes of the number and the node after decryption; a package without a tail has number 0
  and no node; the BR-258 reader reads a package with the tail (as a test build of shift 39 does); a malformed tail.
- TestThePackage (Ц1, the predicted break of the plan check v1): own, incoming and imported records of versions 0 and 3,
  the imported ones as their stored bytes; REDEEMED out; a channel without static_remotekey out; no record → None; a
  live channel whose record cannot be made → ChannelBackupPackageIncomplete (E9).
- TestTheHash (Ц2): a payment and a close keep the hash; a new peer address and REDEEMED change it.
- TestReadingAPlace (Ц3, Ц4): every kind of read_channel_backup_place, nothing imported; a locked wallet raises
  InvalidPassword and returns no legacy string.
- TestTheFileName (Ц19): 12 hex of HMAC-SHA256(K, "file name" || node pubkey).
"""
import base64
import hashlib
import hmac
from unittest import mock

from electrum import crypto
from electrum.lnchannel import ChannelState
from electrum.lnutil import (encrypt_channel_backup_package, decrypt_channel_backup_package_with_tail,
                             parse_channel_backup_package, channel_backup_body, ChannelBackupPackageError,
                             ImportedChannelBackupStorage)
from electrum.lntransport import LNPeerAddr
from electrum.lnworker import ChannelBackupPackageIncomplete
from electrum.transaction import BCDataStream
from electrum.util import InvalidPassword, bfh

from . import ElectrumTestCase
from . import channel_backup_vectors as V
from .channel_backup_helpers import wallet_from_text, wallet_from_bip39, ELECTRUM_WORDS, CHANNEL_SEED
from .lnhelpers import create_test_channels
from .test_lnchannel import pay_alice_to_bob

K_ELECTRUM_9DK_ALICE = '27fa132d94ce72ff46fa539611a7edb4b5ed6353b13bbafd63920469a1d9077e'  # BR-258 K19
AAD = b'channel_backup:\x81'


def package_of(*records: bytes, version: int = 1, tail: bytes = b'') -> bytes:
    vds = BCDataStream()
    vds.write_uint16(version)
    vds.write_compact_size(len(records))
    for r in records:
        vds.write_compact_size(len(r))
        vds.write(r)
    return bytes(vds.input) + tail


def by_hand(key: bytes, package: bytes, nonce: bytes = b'\x05' * 12) -> str:
    return 'channel_backup:' + base64.b64encode(b'\x81' + nonce + crypto.chacha20_poly1305_encrypt(
        key=key, nonce=nonce, associated_data=AAD, data=package)).decode()


def opened_by_hand(key: bytes, s: str) -> bytes:
    body = base64.b64decode(s[len('channel_backup:'):])
    return crypto.chacha20_poly1305_decrypt(key=key, nonce=body[1:13], associated_data=AAD, data=body[13:])


class _Case(ElectrumTestCase):

    def alice(self, **kw):
        return wallet_from_text(self, ELECTRUM_WORDS, passphrase='alice', **kw)

    def pair(self, lw, *, own: bool, seed: bytes = CHANNEL_SEED):
        """(lw's side, the peer's side) of a channel stored in lw; own: lw opened it"""
        peer = self.create_mock_lnwallet(name='peer')
        peer.config.TEST_LN_OPEN_SRK_CHANNELS = lw.config.TEST_LN_OPEN_SRK_CHANNELS
        if own:
            mine, theirs = create_test_channels(alice_lnwallet=lw, bob_lnwallet=peer, random_seed=seed)
        else:
            theirs, mine = create_test_channels(alice_lnwallet=peer, bob_lnwallet=lw, random_seed=seed)
        lw._add_channel(mine)
        return mine, theirs

    def import_raw(self, lw, cid_hex: str, record_hex: str):
        lw.db.get_dict('imported_channel_backups')[cid_hex] = record_hex


class TestTheTail(_Case):

    async def test_the_bytes_of_the_number_and_the_node(self):  # Ц20, plan v2 Р-С
        key = bfh(K_ELECTRUM_9DK_ALICE)
        node = bytes([2]) + b'\x11' * 32
        record = bfh(V.RECORD)
        s = encrypt_channel_backup_package([record], key, seq=5, node=node)
        expected_tail = bytes.fromhex('01' '08' '0000000000000005') + bytes.fromhex('02' '21') + node
        self.assertEqual(package_of(record) + expected_tail, opened_by_hand(key, s))
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(s), key)
        self.assertEqual(([record], 5, node), (pkg.records, pkg.seq, pkg.node))

    async def test_without_a_tail_number_zero_and_no_node(self):  # Ц20: a package of BR-258 / test builds of 39
        key = bfh(K_ELECTRUM_9DK_ALICE)
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(by_hand(key, package_of(bfh(V.RECORD)))), key)
        self.assertEqual(([bfh(V.RECORD)], 0, None), (pkg.records, pkg.seq, pkg.node))
        # and the encoder without seq / node writes no tail at all (the BR-258 bytes)
        self.assertEqual(package_of(bfh(V.RECORD)),
                         opened_by_hand(key, encrypt_channel_backup_package([bfh(V.RECORD)], key)))

    async def test_the_reader_of_br258_reads_a_package_with_the_tail(self):  # Ц20: compatibility with shift 39
        key = bfh(K_ELECTRUM_9DK_ALICE)
        s = encrypt_channel_backup_package([bfh(V.RECORD)], key, seq=9, node=bytes([3]) + b'\x22' * 32)
        self.assertEqual([bfh(V.RECORD)], parse_channel_backup_package(opened_by_hand(key, s)))
        lw = self.alice()
        self.assertEqual([(0, bfh(V.CHANNEL_ID), 'imported')], lw.import_channel_backups(s))

    async def test_a_malformed_or_a_later_field(self):  # Ц20
        key = bfh(K_ELECTRUM_9DK_ALICE)
        record = bfh(V.RECORD)
        seven = by_hand(key, package_of(record, tail=bytes.fromhex('01' '07') + b'\x00' * 7))
        with self.assertRaises(ChannelBackupPackageError):
            decrypt_channel_backup_package_with_tail(channel_backup_body(seven), key)
        past_end = by_hand(key, package_of(record, tail=bytes.fromhex('02' '21') + b'\x00' * 5))
        with self.assertRaises(ChannelBackupPackageError):
            decrypt_channel_backup_package_with_tail(channel_backup_body(past_end), key)
        later = by_hand(key, package_of(record, tail=bytes.fromhex('09' '03') + b'abc' + bytes.fromhex('01' '08')
                                        + (7).to_bytes(8, 'big')))
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(later), key)
        self.assertEqual(([record], 7, None), (pkg.records, pkg.seq, pkg.node))


class TestThePackage(_Case):

    async def test_own_incoming_and_imported_records(self):  # Ц1 + the predicted break of the plan check v1
        lw = self.alice()
        own, _p1 = self.pair(lw, own=True, seed=b'\x07' * 32)
        inc, _p2 = self.pair(lw, own=False, seed=b'\x08' * 32)
        self.import_raw(lw, V.LEGACY_V0_CHANNEL_ID, V.LEGACY_V0_IMPORTED)
        self.import_raw(lw, V.LEGACY_V3_CHANNEL_ID, V.LEGACY_V3_IMPORTED)
        records = dict(lw.wallet_channel_backup_records())
        self.assertEqual({own.channel_id: lw.create_channel_backup(own.channel_id).to_bytes(),
                          inc.channel_id: lw.create_channel_backup(inc.channel_id).to_bytes(),
                          bfh(V.LEGACY_V0_CHANNEL_ID): bfh(V.LEGACY_V0_IMPORTED),
                          bfh(V.LEGACY_V3_CHANNEL_ID): bfh(V.LEGACY_V3_IMPORTED)}, records)
        # the package of the wallet carries the stored bytes of the old record as they are
        s = lw.export_wallet_channel_backups(seq=1, node=lw.node_keypair.pubkey)
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(s), lw._channel_backup_key())
        self.assertIn(bfh(V.LEGACY_V0_IMPORTED), pkg.records)
        self.assertEqual(0, ImportedChannelBackupStorage.from_bytes(bfh(V.LEGACY_V0_IMPORTED)).backup_version)
        self.assertEqual((4, 1, lw.node_keypair.pubkey), (len(pkg.records), pkg.seq, pkg.node))

    async def test_redeemed_and_old_channels_are_out(self):  # Ц1
        lw = self.alice()
        a, _pa = self.pair(lw, own=True, seed=b'\x07' * 32)
        b, _pb = self.pair(lw, own=True, seed=b'\x08' * 32)
        a._state = ChannelState.REDEEMED
        with mock.patch.object(b, 'is_static_remotekey_enabled', return_value=False):
            self.assertEqual([], lw.wallet_channel_backup_records())
            self.assertIsNone(lw.export_wallet_channel_backups(seq=1, node=lw.node_keypair.pubkey))

    async def test_a_record_that_cannot_be_made_stops_the_package(self):  # Ц24 / E9 of the plan check v1
        lw = self.alice()
        a, _pa = self.pair(lw, own=True)
        with mock.patch.object(type(a), 'get_peer_addresses', side_effect=RuntimeError('broken')):
            with self.assertRaises(ChannelBackupPackageIncomplete) as cm:
                lw.wallet_channel_backup_records()
        self.assertEqual(a.channel_id, cm.exception.channel_id)


class TestTheHash(_Case):

    def hash_of(self, lw):
        from electrum.lnutil import channel_backup_records_hash
        return channel_backup_records_hash([r for _cid, r in lw.wallet_channel_backup_records()])

    async def test_a_payment_and_a_close_keep_it(self):  # Ц2 (R7)
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        before = self.hash_of(lw)
        pay_alice_to_bob(mine, theirs, b'\x01' * 32)  # a real HTLC committed on both sides
        self.assertEqual(before, self.hash_of(lw))
        mine._state = ChannelState.CLOSING
        self.assertEqual(before, self.hash_of(lw))
        mine._state = ChannelState.FORCE_CLOSING
        self.assertEqual(before, self.hash_of(lw))

    async def test_an_address_and_redeemed_change_it(self):  # Ц2
        lw = self.alice()
        mine, _theirs = self.pair(lw, own=True)
        before = self.hash_of(lw)
        mine.add_or_update_peer_addr(LNPeerAddr(host='10.1.2.3', port=9735, pubkey=mine.node_id))
        moved = self.hash_of(lw)
        self.assertNotEqual(before, moved)
        self.assertEqual('10.1.2.3', ImportedChannelBackupStorage.from_bytes(
            dict(lw.wallet_channel_backup_records())[mine.channel_id]).host)
        _other, _p = self.pair(lw, own=True, seed=b'\x09' * 32)
        with_two = self.hash_of(lw)
        _other._state = ChannelState.REDEEMED
        self.assertEqual(moved, self.hash_of(lw))
        self.assertNotEqual(with_two, moved)


class TestReadingAPlace(_Case):

    async def test_every_kind(self):  # Ц3
        lw = self.alice()
        mine, _t = self.pair(lw, own=True)
        key = lw._channel_backup_key()
        node = lw.node_keypair.pubkey
        written = lw.export_wallet_channel_backups(seq=3, node=node) + '\n'  # the exact text a place gets
        imported_before = dict(lw.db.get_dict('imported_channel_backups'))
        r = lw.read_channel_backup_place(written.encode())
        self.assertEqual(('records', frozenset([mine.channel_id]), 3, node, 0),
                         (r.kind, r.ids, r.seq, r.node, r.unreadable_records))
        self.assertEqual('empty', lw.read_channel_backup_place(b' \n\t').kind)
        self.assertEqual('unreadable', lw.read_channel_backup_place(b'hello').kind)
        self.assertEqual('unreadable', lw.read_channel_backup_place(b'\xff\xfe').kind)
        self.assertEqual('unreadable', lw.read_channel_backup_place(V.LEGACY_V1.encode()).kind)  # legacy=False
        other = wallet_from_text(self, ELECTRUM_WORDS, passphrase='bob')
        self.assertEqual('unreadable', other.read_channel_backup_place(written.encode()).kind)
        newer = by_hand(key, package_of(bfh(V.RECORD), version=2))
        self.assertEqual('newer_package', lw.read_channel_backup_place(newer).kind)
        odd = by_hand(key, package_of(bfh(V.RECORD), b'\x09\x00' + b'\x00' * 40))
        r2 = lw.read_channel_backup_place(odd)
        self.assertEqual(('records', frozenset([bfh(V.CHANNEL_ID)]), 1), (r2.kind, r2.ids, r2.unreadable_records))
        cut = written[:len(written) // 2]
        self.assertEqual('unreadable', lw.read_channel_backup_place(cut).kind)
        self.assertEqual(imported_before, dict(lw.db.get_dict('imported_channel_backups')))

    async def test_a_locked_wallet(self):  # Ц4 (R11)
        lw = self.alice(password='secret')
        self.pair(lw, own=True)
        node = lw.node_keypair.pubkey
        lw.wallet.lock_wallet()
        with self.assertRaises(InvalidPassword):
            lw.export_wallet_channel_backups(seq=1, node=node)
        with self.assertRaises(InvalidPassword):
            lw.read_channel_backup_place(by_hand(bfh(K_ELECTRUM_9DK_ALICE), package_of(bfh(V.RECORD))))


class TestTheFileName(_Case):

    async def test_twelve_hex(self):  # Ц19
        from electrum.gui.qml.qechannelbackup import backup_file_stem
        lw = self.alice()
        node = lw.node_keypair.pubkey
        by_hand_name = 'platurum-channels-' + hmac.new(bfh(K_ELECTRUM_9DK_ALICE), b'file name' + node,
                                                       hashlib.sha256).hexdigest()[:12]
        self.assertEqual(by_hand_name, backup_file_stem(lw._channel_backup_key(), node))
        self.assertEqual(len('platurum-channels-') + 12, len(by_hand_name))
        other = wallet_from_text(self, ELECTRUM_WORDS, passphrase='bob')
        self.assertNotEqual(by_hand_name, backup_file_stem(other._channel_backup_key(), other.node_keypair.pubkey))
        # BIP39 words: the node key is random per device — two devices, two names, the same K
        b1, b2 = wallet_from_bip39(self), wallet_from_bip39(self)
        self.assertEqual(b1._channel_backup_key(), b2._channel_backup_key())
        self.assertNotEqual(backup_file_stem(b1._channel_backup_key(), b1.node_keypair.pubkey),
                            backup_file_stem(b2._channel_backup_key(), b2.node_keypair.pubkey))
