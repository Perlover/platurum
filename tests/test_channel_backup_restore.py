"""Platurum, track restore-lightning (BR-259 slice 3), plan v2 + edits E1-E5 of its re-check: the core's side of the step
«Get your Lightning funds back» — the tombstones in the package (TLV 3), the reader of a source the person chose, the
merge by channel, the stop of an import whose wallet stopped, the close request from an imported record, and an
imported record that the wallet's history has not reached yet (F1).

Behaviour (real objects: the core's LNWallet in the suite's MockLNWallet over Electrum wallets, records recorded on
earlier revisions — tests/channel_backup_vectors.py). The expected values come from outside the code under test: the
bytes of the tail typed from plan v2 Р4, packages encrypted by hand with the key of BR-258 computed by hand
(K_ELECTRUM_9DK_ALICE), the outcomes of the table of plan v2 §2, the reader of the base revision kept here as its text
(BASE_PARSER, its sha256 checked).

- TestTheTombstones (Ц1, Ц2, Ц3): the bytes; a package without tombstones is the bytes of slice 1; a record's own id is
  never a tombstone; the reader of the base revision reads the new tail; a malformed field; the types a reader does not
  know are handed over as they are; the package hash.
- TestTheSource (Ц4): every kind of read_channel_backup_source; a token wrapped by a mail, a token followed by words
  (edit E3).
- TestTheMerge (Ц5, Ц6, Ц7): every cell of the table of plan v2 §2, the order in one batch, the record version first and
  the owner's node (F2), a db of slices 1-2, the number of the same record raised (V8), the tombstones.
- TestTheStop (Ц8): `alive` false before the first write and between two.
- TestTheCloseRequest (Ц13): an empty address, a wrong address (the map), nothing reaches the node.
- TestBeforeTheHistory (Ц24, core part): an imported record whose funding the history does not hold yet stays OPENING and
  reaches FUNDED when it comes; a seed-found backup keeps upstream's REDEEMED (edit E1).
"""
import asyncio
import base64
import dataclasses
import hashlib
import types
from unittest import mock

import electrum_ecc as ecc

from electrum import crypto, lnworker as lnworker_module
from electrum.lnchannel import ChannelState, ChannelBackup
from electrum.lnutil import (encrypt_channel_backup_package, decrypt_channel_backup_package_with_tail,
                             channel_backup_body, ChannelBackupPackageError, ImportedChannelBackupStorage,
                             OnchainChannelBackupStorage, channel_backup_records_hash, channel_backup_package_hash,
                             CHANNEL_BACKUP_PACKAGE_VERSION)
from electrum.lnworker import (ChannelBackupSourcePackage, ChannelBackupImportStopped, ChannelBackupPeerUnreachable)
from electrum.transaction import BCDataStream
from electrum.util import bfh, TxMinedInfo
from electrum import transaction

from . import ElectrumTestCase
from . import channel_backup_vectors as V
from .channel_backup_helpers import wallet_from_text, ELECTRUM_WORDS
from .lnhelpers import create_test_channels
from .test_channel_backup_format import serialize_v2, legacy

K_ELECTRUM_9DK_ALICE = '27fa132d94ce72ff46fa539611a7edb4b5ed6353b13bbafd63920469a1d9077e'  # BR-258 K19
AAD = b'channel_backup:\x81'
CID = bfh(V.CHANNEL_ID)
RECORD = bfh(V.RECORD)
A_ID = b'\x0a' * 32
B_ID = b'\x0b' * 32


def package_of(*records: bytes, version: int = 1, tail: bytes = b'') -> bytes:
    vds = BCDataStream()
    vds.write_uint16(version)
    vds.write_compact_size(len(records))
    for r in records:
        vds.write_compact_size(len(r))
        vds.write(r)
    return bytes(vds.input) + tail


def tail_of(*, seq=None, node=None, gone=()) -> bytes:
    """the TLV tail, typed from plan v2 Р4 (type || compact_size length || value), not by the code under test"""
    out = b''
    if seq is not None:
        out += bytes([1, 8]) + seq.to_bytes(8, 'big')
    if node is not None:
        out += bytes([2, 33]) + node
    ids = sorted(gone)
    if ids:
        out += bytes([3, 32 * len(ids)]) + b''.join(ids)
    return out


def by_hand(key: bytes, package: bytes, nonce: bytes = b'\x05' * 12) -> str:
    return 'channel_backup:' + base64.b64encode(b'\x81' + nonce + crypto.chacha20_poly1305_encrypt(
        key=key, nonce=nonce, associated_data=AAD, data=package)).decode()


def opened_by_hand(key: bytes, s: str) -> bytes:
    body = base64.b64decode(s[len('channel_backup:'):])
    return crypto.chacha20_poly1305_decrypt(key=key, nonce=body[1:13], associated_data=AAD, data=body[13:])


def record_with(**changes) -> bytes:
    return dataclasses.replace(ImportedChannelBackupStorage.from_bytes(RECORD), **changes).to_bytes()


def owner_of(record: bytes) -> bytes:
    return ecc.ECPrivkey(ImportedChannelBackupStorage.from_bytes(record).privkey).get_public_key_bytes(compressed=True)


# the reader of the base revision 67dfb1aab, as its text: `git show 67dfb1aab:electrum/lnutil.py`, lines 753-794 (the two
# functions it needs); sha256 of these lines as git printed them is BASE_PARSER_SHA256 (the report has the command)
BASE_PARSER = '''def _parse_channel_backup_records(vds: BCDataStream) -> List[bytes]:
    version = vds.read_uint16()
    if version != CHANNEL_BACKUP_PACKAGE_VERSION:
        raise ChannelBackupPackageError(f"unknown version for channel backup package: {version}")
    n = vds.read_compact_size()
    records = []
    for _i in range(n):
        records.append(vds.read_bytes(vds.read_compact_size()))
    return records


def parse_channel_backup_package(package: bytes) -> List[bytes]:
    vds = BCDataStream()
    vds.write(package)
    try:
        records = _parse_channel_backup_records(vds)
    except transaction.SerializationError as e:
        raise ChannelBackupPackageError(f"malformed channel backup package: {e}") from e
    return records  # the rest of the package is reserved for later fields


def parse_channel_backup_package_with_tail(package: bytes) -> ChannelBackupPackage:
    vds = BCDataStream()
    vds.write(package)
    seq, node = 0, None
    try:
        records = _parse_channel_backup_records(vds)
        while vds.can_read_more():
            field_type = vds.read_bytes(1)[0]
            value = vds.read_bytes(vds.read_compact_size())
            if field_type == CHANNEL_BACKUP_TLV_SEQ:
                if len(value) != 8:
                    raise ChannelBackupPackageError("malformed channel backup package: the number is not 8 bytes")
                seq = int.from_bytes(value, 'big')
            elif field_type == CHANNEL_BACKUP_TLV_NODE:
                if len(value) != 33:
                    raise ChannelBackupPackageError("malformed channel backup package: the node is not 33 bytes")
                node = bytes(value)
            # another type: a later field, skipped by its length
    except transaction.SerializationError as e:
        raise ChannelBackupPackageError(f"malformed channel backup package: {e}") from e
    return ChannelBackupPackage(records=records, seq=seq, node=node)
'''
BASE_PARSER_SHA256 = '5f232209c45facd5c506ea2e6abdaf0eb921d16b246763da85afb8592902e1d1'


def base_reader():
    from typing import List
    ns = {'BCDataStream': BCDataStream, 'List': List, 'ChannelBackupPackageError': ChannelBackupPackageError,
          'CHANNEL_BACKUP_PACKAGE_VERSION': CHANNEL_BACKUP_PACKAGE_VERSION, 'transaction': transaction,
          'CHANNEL_BACKUP_TLV_SEQ': 1, 'CHANNEL_BACKUP_TLV_NODE': 2,
          'ChannelBackupPackage': lambda records, seq, node: (records, seq, node)}
    exec(compile(BASE_PARSER, 'base-67dfb1aab-lnutil', 'exec'), ns)
    return ns


class _Case(ElectrumTestCase):

    def alice(self, **kw):
        return wallet_from_text(self, ELECTRUM_WORDS, passphrase='alice', **kw)

    def key(self):
        return bfh(K_ELECTRUM_9DK_ALICE)

    def imported(self, lw):
        return dict(lw.db.get_dict('imported_channel_backups'))

    def meta(self, lw, cid=CID):
        m = lw.db.get_dict('imported_channel_backup_meta').get(cid.hex())
        return None if m is None else (m['imported_seq'], m['imported_node'])

    def pkg(self, *records, seq=0, node=None, gone=()):
        return ChannelBackupSourcePackage(records=tuple(records), seq=seq, node=node, gone=frozenset(gone))

    def pair(self, lw, *, seed: bytes):
        peer = self.create_mock_lnwallet(name='peer')
        peer.config.TEST_LN_OPEN_SRK_CHANNELS = lw.config.TEST_LN_OPEN_SRK_CHANNELS
        mine, theirs = create_test_channels(alice_lnwallet=lw, bob_lnwallet=peer, random_seed=seed)
        lw._add_channel(mine)
        return mine


class TestTheTombstones(_Case):

    async def test_the_bytes(self):  # Ц1
        key, node = self.key(), bytes([2]) + b'\x11' * 32
        s = encrypt_channel_backup_package([RECORD], key, seq=5, node=node, gone={B_ID, A_ID})
        self.assertEqual(package_of(RECORD, tail=bytes.fromhex('0108' '0000000000000005') + bytes.fromhex('0221') + node
                                    + bytes.fromhex('0340') + A_ID + B_ID), opened_by_hand(key, s))
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(s), key)
        self.assertEqual(([RECORD], 5, node, frozenset({A_ID, B_ID})), (pkg.records, pkg.seq, pkg.node, pkg.gone))
        # no tombstone: the bytes of slice 1
        s1 = encrypt_channel_backup_package([RECORD], key, seq=5, node=node)
        self.assertEqual(package_of(RECORD, tail=tail_of(seq=5, node=node)), opened_by_hand(key, s1))

    async def test_a_record_is_never_its_own_tombstone(self):  # Ц1, F1 (в)
        lw = self.alice()
        s = lw.export_channel_backup_records([RECORD], seq=2, node=lw.node_keypair.pubkey, gone=[CID, A_ID])
        self.assertEqual(package_of(RECORD, tail=tail_of(seq=2, node=lw.node_keypair.pubkey, gone=[A_ID])),
                         opened_by_hand(self.key(), s))

    async def test_the_reader_of_the_base_revision(self):  # Ц2
        self.assertEqual(BASE_PARSER_SHA256, hashlib.sha256(BASE_PARSER.encode()).hexdigest())
        ns = base_reader()
        node = bytes([3]) + b'\x22' * 32
        package = package_of(RECORD, tail=tail_of(seq=9, node=node, gone=[A_ID, B_ID]))
        self.assertEqual(([RECORD], 9, node), ns['parse_channel_backup_package_with_tail'](package))
        self.assertEqual([RECORD], ns['parse_channel_backup_package'](package))

    async def test_a_malformed_field(self):  # Ц3
        key = self.key()
        bad = by_hand(key, package_of(RECORD, tail=bytes.fromhex('0321') + b'\x00' * 33))
        with self.assertRaises(ChannelBackupPackageError):
            decrypt_channel_backup_package_with_tail(channel_backup_body(bad), key)
        lw = self.alice()
        self.assertEqual('newer', lw.read_channel_backup_source(bad, legacy=True).kind)
        self.assertEqual('newer_package', lw.read_channel_backup_place(bad).kind)

    async def test_an_unknown_field_is_handed_over(self):  # the neighbour's request (BR-270): a later TLV as is
        # track state-write (plan v2 §6 expected red 1): type 4 is the channel states now (BR-267), so the later field
        # of this cell is type 9; a type 4 this version cannot read is not handed over and never raises (plan v2 D1)
        key = self.key()
        s = by_hand(key, package_of(RECORD, tail=bytes.fromhex('0903') + b'xyz' + tail_of(seq=4)))
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(s), key)
        self.assertEqual(({9: b'xyz'}, 4), (dict(pkg.extra), pkg.seq))
        src = self.alice().read_channel_backup_source(s, legacy=True)
        self.assertEqual({9: b'xyz'}, dict(src.packages[0].extra))
        s4 = by_hand(key, package_of(RECORD, tail=bytes.fromhex('0403') + b'xyz' + tail_of(seq=4)))
        pkg4 = decrypt_channel_backup_package_with_tail(channel_backup_body(s4), key)
        self.assertEqual(({}, 4, [RECORD], True, (), True), (dict(pkg4.extra), pkg4.seq, pkg4.records,
                                                             pkg4.states_unknown, pkg4.states, pkg4.states_field))

    async def test_the_package_hash(self):  # Р4
        self.assertEqual(channel_backup_records_hash([RECORD]), channel_backup_package_hash([RECORD], []))
        with_b = hashlib.sha256(channel_backup_records_hash([RECORD]) + A_ID + B_ID).digest()
        self.assertEqual(with_b, channel_backup_package_hash([RECORD], [B_ID, A_ID]))
        lw = self.alice()
        s = by_hand(self.key(), package_of(RECORD, tail=tail_of(seq=1, gone=[A_ID])))
        self.assertEqual(hashlib.sha256(channel_backup_records_hash([RECORD]) + A_ID).digest(),
                         lw.read_channel_backup_place(s).hash)


class TestTheSource(_Case):

    async def test_every_kind(self):  # Ц4
        lw = self.alice()
        ours = by_hand(self.key(), package_of(RECORD, tail=tail_of(seq=3, gone=[A_ID])))
        foreign = by_hand(b'\x01' * 32, package_of(RECORD))
        newer = by_hand(self.key(), package_of(RECORD, version=2))
        own_legacy = legacy(RECORD, lw.wallet.get_fingerprint())
        other_legacy = legacy(RECORD, V.BOB_FINGERPRINT)
        kind = lambda data, legacy=True: lw.read_channel_backup_source(data, legacy=legacy).kind
        for data in ('', b'', b'\xff\xfe', 'lnbc1notabackup', 'channel_backup:', b'x' * (1024 * 1024 + 1)):
            with self.subTest(data=data[:20]):
                self.assertEqual('notbackup', kind(data))
        self.assertEqual(('foreign', 'foreign', 'newer', 'legacy', 'records'),
                         (kind(foreign), kind(other_legacy), kind(newer), kind(own_legacy), kind(ours)))
        self.assertEqual('foreign', kind(own_legacy, legacy=False))  # a place the wallet reads itself
        src = lw.read_channel_backup_source(ours, legacy=True)
        self.assertEqual(((RECORD,), 3, None, frozenset([A_ID]), False),
                         (src.packages[0].records, src.packages[0].seq, src.packages[0].node, src.packages[0].gone,
                          src.packages[0].legacy))
        # a file of three lines: ours, another wallet's, our legacy string → two packages
        three = lw.read_channel_backup_source('\n'.join([ours, foreign, own_legacy]), legacy=True)
        self.assertEqual(('records', 2, [False, True]), (three.kind, len(three.packages),
                                                         [p.legacy for p in three.packages]))
        with mock.patch.object(lw, '_channel_backup_key', side_effect=lnworker_module.util.InvalidPassword()):
            self.assertEqual('locked', kind(ours))

    async def test_a_wrapped_token_and_words_after_it(self):  # Ц4, edit E3
        lw = self.alice()
        ours = by_hand(self.key(), package_of(RECORD, tail=tail_of(seq=3)))
        body = ours[len('channel_backup:'):]
        wrapped = 'channel_backup:' + '\n'.join(body[i:i + 40] for i in range(0, len(body), 40))
        signature = '\n\nSent from my phone\n'
        for name, data in (('wrapped', wrapped), ('followed by words', ours + signature),
                           ('wrapped and followed by words', wrapped + signature),
                           ('words before', 'Here is my backup: ' + ours + ' thanks')):
            with self.subTest(name):
                src = lw.read_channel_backup_source(data, legacy=True)
                self.assertEqual(('records', (RECORD,)), (src.kind, src.packages[0].records))


class TestTheMerge(_Case):

    def add(self, lw, *packages, tombstones=frozenset()):
        return [o for _i, _c, o in lw.import_channel_backup_packages(list(packages), tombstones=tombstones)]

    async def test_the_table(self):  # Ц5: plan v2 §2, every row × the column «imported»
        a, b = record_with(host='203.0.113.1'), record_with(host='203.0.113.2')
        node = owner_of(RECORD)
        rows = [  # (stored (record, seq), incoming (record, seq), outcome, the record kept, its number)
            ((a, 5), (b, 7), 'replaced', b, 7),
            ((a, 5), (b, 5), 'replaced', b, 5),
            ((a, 7), (b, 5), 'older_than_present', a, 7),
            ((a, 5), (a, 7), 'already_present', a, 7),
            ((a, 7), (a, 5), 'already_present', a, 7),
        ]
        for (stored, s_seq), (new, n_seq), outcome, kept, number in rows:
            with self.subTest(stored=s_seq, new=n_seq, same=stored == new):
                lw = self.alice()
                self.assertEqual(['imported'], self.add(lw, self.pkg(stored, seq=s_seq, node=node)))
                self.assertEqual([outcome], self.add(lw, self.pkg(new, seq=n_seq, node=node)))
                self.assertEqual(({CID.hex(): kept.hex()}, (number, node.hex())), (self.imported(lw), self.meta(lw)))

    async def test_the_number_of_the_same_record_goes_up(self):  # Ц6, V8
        lw = self.alice()
        node = owner_of(RECORD)
        a, b = record_with(host='203.0.113.1'), record_with(host='203.0.113.2')
        self.add(lw, self.pkg(a, seq=5, node=node))
        self.assertEqual(['already_present'], self.add(lw, self.pkg(a, seq=7, node=node)))
        self.assertEqual((7, node.hex()), self.meta(lw))
        self.assertEqual(['older_than_present'], self.add(lw, self.pkg(b, seq=6, node=node)))
        self.assertEqual({CID.hex(): a.hex()}, self.imported(lw))

    async def test_one_batch_either_order(self):  # Ц5: the winner of one source
        node = owner_of(RECORD)
        a, b = record_with(host='203.0.113.1'), record_with(host='203.0.113.2')
        for order in ((a, 5, b, 7), (b, 7, a, 5)):
            with self.subTest(first=order[1]):
                lw = self.alice()
                res = lw.import_channel_backup_packages([self.pkg(order[0], seq=order[1], node=node),
                                                         self.pkg(order[2], seq=order[3], node=node)])
                self.assertEqual(1, len(res))
                self.assertEqual(({CID.hex(): b.hex()}, (7, node.hex()), 'imported'),
                                 (self.imported(lw), self.meta(lw), res[0][2]))

    async def test_the_version_first_and_the_owner(self):  # Ц5, F2
        owner = owner_of(RECORD)
        other_node = bytes([3]) + b'\x44' * 32
        third_node = bytes([2]) + b'\x55' * 32
        v3, v2 = record_with(host='203.0.113.1'), serialize_v2(ImportedChannelBackupStorage.from_bytes(RECORD))
        a, b = record_with(host='203.0.113.1'), record_with(host='203.0.113.2')
        cases = [  # (first package, second package, outcome of the second, kept)
            (self.pkg(v3, seq=5, node=owner), self.pkg(v2, seq=9, node=owner), 'older_than_present', v3),
            (self.pkg(v2, seq=9, node=owner), self.pkg(v3, seq=1, node=owner), 'replaced', v3),
            (self.pkg(a, seq=5, node=owner), self.pkg(b, seq=9, node=other_node), 'older_than_present', a),
            (self.pkg(a, seq=9, node=other_node), self.pkg(b, seq=1, node=owner), 'replaced', b),
            (self.pkg(a, seq=9, node=other_node), self.pkg(b, seq=1, node=third_node), 'replaced', b),
            (self.pkg(a, seq=3), self.pkg(b, seq=0), 'older_than_present', a),  # no node: the numbers
        ]
        for first, second, outcome, kept in cases:
            with self.subTest(first=(first.seq, first.node and first.node[:1]), second=(second.seq, second.node and second.node[:1])):
                lw = self.alice()
                self.add(lw, first)
                self.assertEqual([outcome], self.add(lw, second))
                self.assertEqual({CID.hex(): kept.hex()}, self.imported(lw))

    async def test_a_db_of_slices_1_and_2(self):  # Ц5: no number stored → 0
        lw = self.alice()
        lw.import_channel_backup(by_hand(self.key(), package_of(RECORD)))
        self.assertEqual((0, None), self.meta(lw))
        lw.db.get_dict('imported_channel_backup_meta').pop(CID.hex())  # as slices 1-2 stored it: no meta at all
        b = record_with(host='203.0.113.2')
        self.assertEqual(['replaced'], self.add(lw, self.pkg(b, seq=1, node=owner_of(RECORD))))
        self.assertEqual({CID.hex(): b.hex()}, self.imported(lw))

    async def test_live_and_seed_found_and_removed(self):  # Ц5: the columns «live», «seed-found»; remove drops the number
        lw = self.alice()
        chan = self.pair(lw, seed=b'\x07' * 32)
        rec = lw.create_channel_backup(chan.channel_id).to_bytes()
        self.assertEqual(['live_channel'], self.add(lw, self.pkg(rec, seq=1), tombstones=frozenset([chan.channel_id])))
        lw2 = self.alice()
        cb = ImportedChannelBackupStorage.from_bytes(RECORD)
        onchain = OnchainChannelBackupStorage(node_id_prefix=cb.node_id[:4], funding_txid=cb.funding_txid,
                                              funding_index=cb.funding_index, funding_address=cb.funding_address,
                                              is_initiator=True)
        lw2._channel_backups[CID] = ChannelBackup(onchain, lnworker=lw2)
        self.assertEqual(['imported'], self.add(lw2, self.pkg(RECORD, seq=2)))
        self.assertTrue(lw2.channel_backups[CID].is_imported)
        lw2.remove_channel_backup(CID)
        self.assertEqual((None, {}), (self.meta(lw2), self.imported(lw2)))

    async def test_the_tombstones(self):  # Ц5, Ц7: «in T» never creates a record; a held record is not touched
        lw = self.alice()
        self.assertEqual(['redeemed'], self.add(lw, self.pkg(RECORD, seq=2), tombstones=frozenset([CID])))
        self.assertEqual(({}, False), (self.imported(lw), CID in lw.channel_backups))
        self.assertEqual(['imported'], self.add(lw, self.pkg(RECORD, seq=2)))
        b = record_with(host='203.0.113.2')
        self.assertEqual(['replaced'], self.add(lw, self.pkg(b, seq=3), tombstones=frozenset([CID])))
        self.assertEqual({CID.hex(): b.hex()}, self.imported(lw))

    async def test_the_wrappers_ignore_tombstones(self):  # F14: T = ∅ for the desktop / the CLI
        lw = self.alice()
        s = by_hand(self.key(), package_of(RECORD, tail=tail_of(seq=2, gone=[CID])))
        self.assertEqual([(0, CID, 'imported')], lw.import_channel_backups(s))


class TestTheStop(_Case):

    async def test_before_and_between(self):  # Ц8
        lw = self.alice()
        with self.assertRaises(ChannelBackupImportStopped):
            lw.import_channel_backup_packages([self.pkg(RECORD, seq=1)], alive=lambda: False)
        self.assertEqual(({}, None), (self.imported(lw), self.meta(lw)))
        src = self.alice()
        other = self.pair(src, seed=b'\x08' * 32)
        second = src.create_channel_backup(other.channel_id).to_bytes()
        answers = iter([True, False])
        with self.assertRaises(ChannelBackupImportStopped):
            lw.import_channel_backup_packages([self.pkg(RECORD, second, seq=4)], alive=lambda: next(answers))
        self.assertEqual(({CID.hex(): V.RECORD}, (4, None)), (self.imported(lw), self.meta(lw)))
        self.assertNotIn(other.channel_id.hex(), self.imported(lw))


class _Transport:
    def __init__(self, privkey, peer_addr, e_proxy=None):
        self.peer_addr = peer_addr
        self.writer = types.SimpleNamespace(wait_closed=self._closed)

    async def _closed(self):
        return None

    def close(self):
        pass


class TestTheCloseRequest(_Case):

    def setup_record(self, lw, record):
        lw.import_channel_backup_packages([self.pkg(record, seq=1)])

    def patched(self, lw, *, reachable, gossip):
        tried = []

        class _Peer:
            _sent_init = False  # as upstream's Peer before its handshake (lnpeer.py:118); state-restore D6 reads it

            def __init__(self, lnworker, node_id, transport, is_channel_backup):
                self.transport = transport
                tried.append((transport.peer_addr.host, node_id))

            async def _message_loop(self):
                if self.transport.peer_addr.host not in reachable:
                    raise ConnectionRefusedError()
                await asyncio.sleep(10)

            async def request_force_close(self, cid):
                return None

        asked = []

        class _Db:
            def get_node_addresses(self, node_id):
                asked.append(node_id)
                return gossip

            def get_node_by_prefix(self, prefix):
                raise AssertionError('an imported record has the whole node id')

        patches = [mock.patch.object(lw.network, 'channel_db', _Db()),
                   mock.patch.object(lnworker_module, 'Peer', _Peer),
                   mock.patch.object(lnworker_module, 'LNTransport', _Transport),
                   mock.patch.object(lnworker_module.ESocksProxy, 'from_network_settings', lambda network: None),
                   mock.patch.object(lw, 'uses_trampoline', lambda: False)]
        return patches, tried, asked

    async def run_request(self, lw, patches):
        for p in patches:
            p.start()
        try:
            await lw._request_force_close_from_backup(CID)
        finally:
            for p in reversed(patches):
                p.stop()

    async def test_an_empty_address_goes_to_the_map(self):  # Ц13
        lw = self.alice()
        self.setup_record(lw, record_with(host='', port=0))
        node_id = ImportedChannelBackupStorage.from_bytes(RECORD).node_id
        patches, tried, asked = self.patched(lw, reachable={'198.51.100.7'}, gossip=[('198.51.100.7', 9735, 0)])
        await self.run_request(lw, patches)
        self.assertEqual(([node_id], [('198.51.100.7', node_id)]), (asked, tried))

    async def test_a_wrong_address_then_the_map(self):  # Ц13, R13
        lw = self.alice()
        self.setup_record(lw, record_with(host='203.0.113.9', port=9735))
        node_id = ImportedChannelBackupStorage.from_bytes(RECORD).node_id
        patches, tried, asked = self.patched(lw, reachable={'198.51.100.7'}, gossip=[('198.51.100.7', 9735, 0)])
        await self.run_request(lw, patches)
        self.assertEqual([('203.0.113.9', node_id), ('198.51.100.7', node_id)], tried)

    async def test_nothing_reaches_the_node(self):  # Ц13: one typed outcome for every way
        node_id = ImportedChannelBackupStorage.from_bytes(RECORD).node_id
        for name, gossip in (('the map knows no address', []), ('no address answers', [('198.51.100.7', 9735, 0)])):
            with self.subTest(name):
                lw = self.alice()
                self.setup_record(lw, record_with(host='203.0.113.9', port=9735))
                patches, _tried, _asked = self.patched(lw, reachable=set(), gossip=gossip)
                with self.assertRaises(ChannelBackupPeerUnreachable) as cm:
                    await self.run_request(lw, patches)
                self.assertEqual(node_id, cm.exception.node_id)


class TestTheCloseRequestLog(_Case):
    """track emu-restore (coord82's decision of 13.12): the request from a backup to a node that does not answer is an
    outcome its callers handle — one INFO line, no ERROR, the exception raised on; any other exception is logged as
    before (ERROR `Exception in _request_force_close_from_backup: …` with its traceback) and raised on"""

    setup_record = TestTheCloseRequest.setup_record
    patched = TestTheCloseRequest.patched
    run_request = TestTheCloseRequest.run_request

    async def logged(self, lw, patches):
        with self.assertLogs(lw.logger, level='DEBUG') as cm:
            lw.logger.debug('the capture began')        # assertLogs needs one record at least
            try:
                await self.run_request(lw, patches)
                raised = None
            except Exception as e:
                raised = type(e).__name__
        rows = [(r.levelname, r.getMessage().split(':')[0], bool(r.exc_info)) for r in cm.records
                if r.levelname in ('INFO', 'ERROR') and ('could not be reached' in r.getMessage()
                                                         or r.getMessage().startswith('Exception in'))]
        return raised, rows

    async def test_the_silence_is_info_the_rest_as_before(self):
        lw = self.alice()
        self.setup_record(lw, record_with(host='203.0.113.9', port=9735))
        patches, _tried, _asked = self.patched(lw, reachable=set(), gossip=[])
        silent = await self.logged(lw, patches)
        other = self.alice()                          # no backup imported: «channel backup not found»
        patches, _tried, _asked = self.patched(other, reachable=set(), gossip=[])
        missing = await self.logged(other, patches)
        self.assertEqual({'a silent node': ('ChannelBackupPeerUnreachable', [('INFO', 'requesting channel force close', False)]),
                          'no backup': ('Exception', [('ERROR', 'Exception in _request_force_close_from_backup', True)])},
                         {'a silent node': silent, 'no backup': missing})


class TestBeforeTheHistory(_Case):
    """F1 (the check's predicted break): the new phone imports the old phone's file while its history is still syncing"""

    async def check(self, lw, cb):
        await lw.lnwatcher.check_onchain_situation(cb.get_funding_address(), cb.funding_outpoint.to_str())

    async def test_an_imported_record_waits_for_its_funding(self):  # Ц24, core part
        # the record of an OWN channel of the old phone (is_initiator: the branch of update_unfunded_state F1 is about)
        src = self.alice()
        own = self.pair(src, seed=b'\x61' * 32)
        record = src.create_channel_backup(own.channel_id).to_bytes()
        self.assertTrue(ImportedChannelBackupStorage.from_bytes(record).is_initiator)
        lw = self.alice()
        lw.import_channel_backup_packages([self.pkg(record, seq=1)])
        cid = own.channel_id
        cb = lw.channel_backups[cid]
        self.assertTrue(lw.wallet.adb.is_mine(cb.get_funding_address()))
        self.assertIsNone(lw.wallet.adb.db.get_transaction(cb.funding_outpoint.txid))  # the history holds no funding tx
        await self.check(lw, cb)
        self.assertEqual(ChannelState.OPENING, cb.get_state())
        self.assertIn(cid, dict(lw.wallet_channel_backup_records()))  # it stays in the wallet's package
        mined = TxMinedInfo(_height=100, conf=6, timestamp=1, txpos=0, header_hash='00' * 32)
        real = lw.wallet.adb.get_tx_height
        with mock.patch.object(lw.wallet.adb, 'get_tx_height',
                               lambda txid: mined if txid == cb.funding_outpoint.txid else real(txid)):
            await self.check(lw, cb)
        self.assertEqual(ChannelState.FUNDED, cb.get_state())

    async def test_a_seed_found_backup_keeps_upstream(self):  # Ц24, edit E1
        lw = self.alice()
        cb_storage = ImportedChannelBackupStorage.from_bytes(RECORD)
        onchain = OnchainChannelBackupStorage(node_id_prefix=cb_storage.node_id[:4], funding_txid=cb_storage.funding_txid,
                                              funding_index=cb_storage.funding_index,
                                              funding_address=cb_storage.funding_address, is_initiator=True)
        cb = ChannelBackup(onchain, lnworker=lw)
        lw._channel_backups[CID] = cb
        cb.update_unfunded_state()
        self.assertEqual(ChannelState.REDEEMED, cb.get_state())
