"""Platurum, track state-write (BR-267), plan v2 + edits R1-R8 of its re-check: the core's side of the channel STATE in the
backup package — the record (field 4 of the package's tail), calm and the kinds, the record equal to the core's own
force-close, the readers of other builds, the hash.

Behaviour (real objects: the core's LNWallet in the suite's MockLNWallet over an Electrum wallet, real channels of
tests/lnhelpers.create_test_channels driven by the core's own commitment steps). The expected values come from outside
the code under test: the bytes typed by hand from plan v2 D1's table, SHA-256 computed here per D3, the kind table of D2,
the core's force_close_tx (an independent second implementation of the signed commitment), the other node's own
per_commitment_secret, ctn counted from the transitions the cell makes, frozen copies of the readers of other builds.

- TestTheBytes (C1, C2, C5): a record and field 4 typed by hand; the hash.
- TestTheReaders (C3, C4): every oddity of field 4 → states_unknown, never an exception, the static records intact; the
  readers of 67dfb1aab, of d4a4f883a and of BR-258 on a package with field 4.
- TestCalm (C6, C7, C9, C10, C12 and E7): every calm clause the only false one in a real state; the kinds; read-only.
- TestTheEquality (C8): the clean record signed with the static record's multisig key == chan.force_close_tx();
  TestTheEqualityNoAnchors (fix round 1, review A N5): the same on a static-remotekey channel without anchors.
"""
import dataclasses
import hashlib
from unittest import mock

import electrum_ecc as ecc

from electrum import transaction, util
from electrum.crypto import sha256
from electrum.lnchannel import ChannelState
from electrum.lnutil import (ChannelStateRecord, ChannelStateRecordUnknown, channel_backup_package_hash,
                             channel_backup_records_hash, decrypt_channel_backup_package_with_tail, channel_backup_body,
                             encrypt_channel_backup_package, ChannelBackupPackageError, _channel_backup_package_tail,
                             parse_channel_backup_package, RevocationStore, ShachainElement, LOCAL, REMOTE,
                             UpdateAddHtlc, extract_ctn_from_tx_and_chan, make_funding_input, ChannelBackupPackage,
                             CHANNEL_BACKUP_PACKAGE_VERSION)
from electrum.lnworker import ChannelBackupPackageIncomplete
from electrum.transaction import BCDataStream, Transaction, PartialTransaction, PartialTxOutput, Sighash
from electrum.util import bfh

from . import ElectrumTestCase
from .channel_backup_helpers import wallet_from_text, ELECTRUM_WORDS
from .lnhelpers import create_test_channels
from .test_lnchannel import force_state_transition, pay_alice_to_bob
from .test_channel_backup_restore import (package_of, tail_of, by_hand, base_reader, BASE_PARSER, BASE_PARSER_SHA256,
                                          K_ELECTRUM_9DK_ALICE, RECORD)

CID = b'\xc1' * 32
REMOTE_MS = bytes([2]) + b'\x31' * 32
REMOTE_DB = bytes([3]) + b'\x32' * 32


def record_by_hand(*, version=1, cid=CID, kind=1, ctn=7, saved_at=1_700_000_000, index=2 ** 48 - 1 - 3,
                   buckets=((0, b'\x51' * 32, 2 ** 48 - 1 - 3), (2, b'\x52' * 32, 2 ** 48 - 1 - 1)),
                   commitment=b'\xaa' * 125, sig=b'\x77' * 64, m=None, tail=b'') -> bytes:
    """plan v2 D1's table, typed here (not the code under test)"""
    out = bytes([version]) + cid + bytes([kind]) + ctn.to_bytes(8, 'big') + saved_at.to_bytes(8, 'big')
    out += REMOTE_MS + REMOTE_DB + index.to_bytes(8, 'big') + bytes([len(buckets) if m is None else m])
    for b, s, i in buckets:
        out += bytes([b]) + s + i.to_bytes(8, 'big')
    if kind == 1:
        out += bytes([len(commitment)]) + commitment + sig
    return out + tail


def cs(n: int) -> bytes:
    """Bitcoin's compact_size, typed here (n < 2**16)"""
    return bytes([n]) if n < 253 else bytes([253]) + n.to_bytes(2, 'little')


def field_by_hand(*records: bytes, version=1, flags=0, n=None, tail=b'') -> bytes:
    out = bytes([version, flags, len(records) if n is None else n])
    for r in sorted(records):
        out += cs(len(r)) + r
    return out + tail


def tlv4(value: bytes) -> bytes:
    return bytes([4]) + cs(len(value)) + value


# the reader of d4a4f883a (v42), as its text: `git show d4a4f883a:electrum/lnutil.py | sed -n 799,845p`; sha256 of these
# lines as git printed them is V42_PARSER_SHA256 (the report has the command)
V42_PARSER = '''def _parse_channel_backup_records(vds: BCDataStream) -> List[bytes]:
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
    seq, node, gone, extra = 0, None, frozenset(), {}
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
            elif field_type == CHANNEL_BACKUP_TLV_GONE:
                if len(value) % _CB_ID_LEN:
                    raise ChannelBackupPackageError("malformed channel backup package: the finished ids are not 32 bytes")
                gone = frozenset(bytes(value[i:i + _CB_ID_LEN]) for i in range(0, len(value), _CB_ID_LEN))
            else:  # another type: a later field, skipped by its length (kept as is for a later reader, BR-270)
                extra[field_type] = bytes(value)
    except transaction.SerializationError as e:
        raise ChannelBackupPackageError(f"malformed channel backup package: {e}") from e
    return ChannelBackupPackage(records=records, seq=seq, node=node, gone=gone, extra=extra)
'''
V42_PARSER_SHA256 = '00637cfc1dfde312f4d45ef2017d4ae91a2c27f5b35099af5468c4a8898b7949'


def v42_reader():
    from typing import List
    ns = {'BCDataStream': BCDataStream, 'List': List, 'ChannelBackupPackageError': ChannelBackupPackageError,
          'CHANNEL_BACKUP_PACKAGE_VERSION': CHANNEL_BACKUP_PACKAGE_VERSION, 'transaction': transaction,
          'CHANNEL_BACKUP_TLV_SEQ': 1, 'CHANNEL_BACKUP_TLV_NODE': 2, 'CHANNEL_BACKUP_TLV_GONE': 3, '_CB_ID_LEN': 32,
          'ChannelBackupPackage': lambda records, seq, node, gone, extra: (records, seq, node, gone, extra)}
    exec(compile(V42_PARSER, 'v42-d4a4f883a-lnutil', 'exec'), ns)
    return ns


class _Case(ElectrumTestCase):

    def alice(self, **kw):
        return wallet_from_text(self, ELECTRUM_WORDS, passphrase='alice', **kw)

    def key(self):
        return bfh(K_ELECTRUM_9DK_ALICE)

    def pair(self, lw, *, seed: bytes = b'\x61' * 32):
        peer = self.create_mock_lnwallet(name='peer')
        peer.config.TEST_LN_OPEN_SRK_CHANNELS = lw.config.TEST_LN_OPEN_SRK_CHANNELS
        mine, theirs = create_test_channels(alice_lnwallet=lw, bob_lnwallet=peer, random_seed=seed)
        lw._add_channel(mine)
        return mine, theirs

    @staticmethod
    def stamp(*_a):
        return 1_700_000_123


class TestTheBytes(_Case):

    async def test_a_record_typed_by_hand(self):  # C1
        clean = record_by_hand()
        r = ChannelStateRecord.from_bytes(clean)
        self.assertEqual((CID, 'clean', 7, 1_700_000_000, REMOTE_MS, REMOTE_DB, 2 ** 48 - 4, 2, b'\xaa' * 125, b'\x77' * 64),
                         (r.channel_id, r.kind, r.ctn, r.saved_at, r.remote_multisig, r.remote_delayed_basepoint,
                          r.revocation_index, len(r.revocation_buckets), r.commitment, r.remote_sig))
        self.assertEqual(clean, r.to_bytes())
        self.assertEqual(125 + 41 * 2 + 1 + 125 + 64, len(clean))  # the size of plan v2 D1: 315 + 41·m for an SRK commitment
        stale = record_by_hand(kind=2)
        self.assertEqual((stale, 125 + 41 * 2, 'stale', None),
                         (ChannelStateRecord.from_bytes(stale).to_bytes(), len(stale),
                          ChannelStateRecord.from_bytes(stale).kind, ChannelStateRecord.from_bytes(stale).commitment))
        final = record_by_hand(kind=3, buckets=())
        self.assertEqual((final, 125, 'final'), (ChannelStateRecord.from_bytes(final).to_bytes(), len(final),
                                                  ChannelStateRecord.from_bytes(final).kind))

    async def test_field_4_typed_by_hand(self):  # C2
        a, b = record_by_hand(cid=b'\xc2' * 32, kind=2), record_by_hand(cid=b'\xc1' * 32)
        self.assertEqual(tlv4(field_by_hand(a, b)), _channel_backup_package_tail(None, None, None, states=[a, b]))
        self.assertEqual(bytes.fromhex('0403' '010000'), _channel_backup_package_tail(None, None, None, states=[]))
        self.assertEqual(bytes.fromhex('0403' '010100'), _channel_backup_package_tail(None, None, None, states_omitted=True))
        self.assertEqual(b'', _channel_backup_package_tail(None, None, None))  # a writer of before: no field
        # the order of the fields: 1, 2, 3, 4
        node = bytes([2]) + b'\x11' * 32
        self.assertEqual(tail_of(seq=5, node=node, gone=[b'\x0a' * 32]) + tlv4(field_by_hand(b)),
                         _channel_backup_package_tail(5, node, [b'\x0a' * 32], states=[b]))
        with self.assertRaises(ValueError):
            _channel_backup_package_tail(None, None, None, states=[b], states_omitted=True)

    async def test_the_hash(self):  # C5 (plan v2 D3, typed here)
        a, b = record_by_hand(cid=b'\xc2' * 32, kind=2), record_by_hand(cid=b'\xc1' * 32)
        base = channel_backup_records_hash([RECORD])
        self.assertEqual(base, channel_backup_package_hash([RECORD], [], []))
        by_hand_hash = sha256(base + b"\x04" + b"\x02" + cs(len(b)) + b + cs(len(a)) + a)
        self.assertEqual(by_hand_hash, channel_backup_package_hash([RECORD], [], [a, b]))
        self.assertEqual(by_hand_hash, channel_backup_package_hash([RECORD], [], [b, a]))
        with_gone = sha256(base + b'\x0a' * 32)
        self.assertEqual(sha256(with_gone + b"\x04" + b"\x01" + cs(len(b)) + b),
                         channel_backup_package_hash([RECORD], [b'\x0a' * 32], [b]))
        one_byte = bytearray(b)
        one_byte[45] ^= 1  # a byte of saved_at
        self.assertNotEqual(channel_backup_package_hash([RECORD], [], [bytes(one_byte)]),
                            channel_backup_package_hash([RECORD], [], [b]))


class TestTheReaders(_Case):

    def opened(self, tail: bytes):
        s = by_hand(self.key(), package_of(RECORD, tail=tail_of(seq=6) + tail))
        return s, decrypt_channel_backup_package_with_tail(channel_backup_body(s), self.key())

    async def test_every_oddity_is_unknown_never_an_exception(self):  # C3 (§11 М8, plan v2 D1)
        good = record_by_hand()
        oddities = {
            'field version 2': tlv4(field_by_hand(good, version=2)),
            'flag bit 1': tlv4(field_by_hand(good, flags=2)),
            'bit 0 with a record': tlv4(field_by_hand(good, flags=1)),
            'record version 2': tlv4(field_by_hand(record_by_hand(version=2))),
            'kind 4': tlv4(field_by_hand(record_by_hand(kind=4))),
            '49 buckets': tlv4(field_by_hand(record_by_hand(buckets=[(i, b'\x01' * 32, 5) for i in range(48)]
                                                            + [(48, b'\x01' * 32, 5)]))),
            'bucket number 48': tlv4(field_by_hand(record_by_hand(buckets=[(48, b'\x01' * 32, 5)]))),
            'buckets not ascending': tlv4(field_by_hand(record_by_hand(buckets=[(2, b'\x01' * 32, 5), (1, b'\x01' * 32, 5)]))),
            'a clean record cut': tlv4(field_by_hand(good[:-1])),
            'a byte after a record': tlv4(field_by_hand(record_by_hand(kind=2, tail=b'\x00'))),
            'a byte after the field': tlv4(field_by_hand(good, tail=b'\x00')),
            'two records of one channel': tlv4(field_by_hand(good, record_by_hand(kind=2))),
            'n says 2, one record': tlv4(field_by_hand(good, n=2)),
            'a second field 4': tlv4(field_by_hand(good)) + tlv4(field_by_hand()),
        }
        lw = self.alice()
        for name, tail in oddities.items():
            with self.subTest(name):
                s, pkg = self.opened(tail)
                self.assertEqual(([RECORD], 6, True, (), True), (pkg.records, pkg.seq, pkg.states_unknown, pkg.states,
                                                                 pkg.states_field))
                reading = lw.read_channel_backup_place(s)
                self.assertEqual(('records', True, {}), (reading.kind, reading.states_unknown, dict(reading.states)))
                self.assertEqual('records', lw.read_channel_backup_source(s, legacy=True).kind)
        # the TLV framing raises as for every type: a field 4 whose length runs past the end
        bad = by_hand(self.key(), package_of(RECORD, tail=tail_of(seq=6) + bytes.fromhex('0405' '0100')))
        with self.assertRaises(ChannelBackupPackageError):
            decrypt_channel_backup_package_with_tail(channel_backup_body(bad), self.key())
        self.assertEqual('newer_package', lw.read_channel_backup_place(bad).kind)
        # and a good field is read
        _s, pkg = self.opened(tlv4(field_by_hand(good)))
        self.assertEqual(((good,), False, False), (pkg.states, pkg.states_unknown, pkg.states_omitted))

    async def test_the_readers_of_other_builds(self):  # C4 (acceptance 3)
        self.assertEqual(BASE_PARSER_SHA256, hashlib.sha256(BASE_PARSER.encode()).hexdigest())
        self.assertEqual(V42_PARSER_SHA256, hashlib.sha256(V42_PARSER.encode()).hexdigest())
        node = bytes([3]) + b'\x22' * 32
        field = field_by_hand(record_by_hand())
        key = self.key()
        s = encrypt_channel_backup_package([RECORD], key, seq=9, node=node, states=[record_by_hand()])
        package = bytes(BCDataStream_open(key, s))
        self.assertEqual(package_of(RECORD, tail=tail_of(seq=9, node=node) + tlv4(field)), package)
        base = base_reader()
        self.assertEqual(([RECORD], 9, node), base['parse_channel_backup_package_with_tail'](package))
        self.assertEqual([RECORD], base['parse_channel_backup_package'](package))
        v42 = v42_reader()
        self.assertEqual(([RECORD], 9, node, frozenset(), {4: field}), v42['parse_channel_backup_package_with_tail'](package))
        self.assertEqual([RECORD], parse_channel_backup_package(package))  # BR-258's reader
        # «Share»: field 4 with flag bit 0 and no record, read the same way
        s_share = encrypt_channel_backup_package([RECORD], key, seq=10, node=node, states_omitted=True)
        self.assertEqual(([RECORD], 10, node, frozenset(), {4: bytes.fromhex('010100')}),
                         v42['parse_channel_backup_package_with_tail'](bytes(BCDataStream_open(key, s_share))))


def BCDataStream_open(key: bytes, s: str) -> bytes:
    from .test_channel_backup_restore import opened_by_hand
    return opened_by_hand(key, s)


class TestCalm(_Case):

    def htlc(self, preimage=b'\x01' * 32, amount_msat=50_000_000):
        return UpdateAddHtlc(payment_hash=sha256(preimage), amount_msat=amount_msat, cltv_abs=5, timestamp=0)

    def clauses(self, chan):
        """each calm clause on its own (design v2 §2.1), for the isolation of R3"""
        return {
            'state': chan.get_state() in chan.CALM_STATES,
            'revack LOCAL': not chan.hm.is_revack_pending(LOCAL),
            'revack REMOTE': not chan.hm.is_revack_pending(REMOTE),
            'pending LOCAL': not chan.has_pending_changes(LOCAL),
            'pending REMOTE': not chan.has_pending_changes(REMOTE),
            'unsettled': not chan.has_unsettled_htlcs(),
            'signature present': bool(chan.config[LOCAL].current_commitment_signature),
            'signature fits': chan.signature_fits(chan.get_latest_commitment(LOCAL)),
        }

    def assert_only_false(self, chan, *names):
        c = self.clauses(chan)
        self.assertEqual(sorted(names), sorted(k for k, v in c.items() if not v), c)
        self.assertEqual((False, False), (chan.is_calm(), chan.is_calm(signature=False)))

    async def test_each_clause_the_only_false_one_in_a_real_state(self):  # C6 (R3)
        lw = self.alice()
        mine, theirs = self.pair(lw)
        self.assertEqual((True, True), (mine.is_calm(), mine.is_calm(signature=False)))
        # 1) lnpeer :212 — our update signed, commitment_signed not yet answered: revack pending REMOTE alone. The update
        #    is an update_fee (upstream-490: since upstream #11371 an HTLC not yet irrevocably committed counts as
        #    unsettled too, so an HTLC here would make two clauses false)
        mine.update_fee(7777, True)
        theirs.update_fee(7777, False)
        theirs.receive_new_commitment(*mine.sign_next_commitment())
        self.assert_only_false(mine, 'revack REMOTE')
        mine.receive_revocation(theirs.revoke_current_commitment())
        mine.receive_new_commitment(*theirs.sign_next_commitment())
        theirs.receive_revocation(mine.revoke_current_commitment())
        self.assertEqual((True, True), (mine.is_calm(), mine.is_calm(signature=False)))
        mine.add_htlc(self.htlc())
        theirs.receive_htlc(self.htlc())
        theirs.receive_new_commitment(*mine.sign_next_commitment())
        rev = theirs.revoke_current_commitment()
        mine.receive_revocation(rev)
        mine.receive_new_commitment(*theirs.sign_next_commitment())
        theirs.receive_revocation(mine.revoke_current_commitment())
        # 2) pay_alice_to_bob's end state: the HTLC in both commitments, unsettled — the only false clause
        self.assert_only_false(mine, 'unsettled')
        # 3) an update_fee cycle: the initiator holds the counter-signed commitment and has not revoked yet
        lw2 = self.alice()
        a, b = self.pair(lw2, seed=b'\x62' * 32)
        a.update_fee(7777, True)
        b.update_fee(7777, False)
        b.receive_new_commitment(*a.sign_next_commitment())
        a.receive_revocation(b.revoke_current_commitment())
        a.receive_new_commitment(*b.sign_next_commitment())
        self.assert_only_false(a, 'revack LOCAL')
        b.receive_revocation(a.revoke_current_commitment())
        self.assertEqual((True, True), (a.is_calm(), a.is_calm(signature=False)))

    async def test_the_clauses_no_real_state_isolates_and_the_rest(self):  # C6
        lw = self.alice()
        mine, _theirs = self.pair(lw)
        self.assertTrue(mine.is_calm())
        # patched predicates (signature=False: a patched revack moves ctn_latest, R3)
        for name, target, attr in (('revack REMOTE', mine.hm, 'is_revack_pending'),
                                   ('pending', mine, 'has_pending_changes'),
                                   ('unsettled', mine, 'has_unsettled_htlcs'),
                                   ('static_remotekey', mine, 'is_static_remotekey_enabled')):
            with self.subTest(name):
                value = (lambda *a: True) if attr != 'is_static_remotekey_enabled' else (lambda *a: False)
                with mock.patch.object(target, attr, value):
                    self.assertFalse(mine.is_calm(signature=False))
                self.assertTrue(mine.is_calm(signature=False))
        # a state outside the calm ones
        for state in (ChannelState.WE_ARE_TOXIC, ChannelState.CLOSED, ChannelState.OPENING, ChannelState.REDEEMED):
            with self.subTest(state.name), mock.patch.object(mine, '_state', state):
                self.assertEqual((False, False), (mine.is_calm(), mine.is_calm(signature=False)))
        # no signature: not calm, no exception (design v2 §2.1, Н11); a signature that does not fit: not calm
        sig = mine.config[LOCAL].current_commitment_signature
        mine.config[LOCAL].current_commitment_signature = None
        self.assertEqual((False, False), (mine.is_calm(), mine.is_calm(signature=False)))
        mine.config[LOCAL].current_commitment_signature = bytes(64)
        self.assertEqual((False, True), (mine.is_calm(), mine.is_calm(signature=False)))
        mine.config[LOCAL].current_commitment_signature = sig
        # an added, unsigned HTLC: pending changes
        mine.add_htlc(self.htlc())
        self.assertFalse(mine.is_calm(signature=False))
        # any exception: not calm
        with mock.patch.object(mine, 'get_state', side_effect=RuntimeError('x')):
            self.assertFalse(mine.is_calm())

    async def test_the_kinds(self):  # C7 (plan v2 D2's table)
        lw = self.alice()
        mine, _theirs = self.pair(lw)
        expected = {
            ChannelState.PREOPENING: None, ChannelState.OPENING: None,
            ChannelState.FUNDED: 'clean', ChannelState.OPEN: 'clean', ChannelState.SHUTDOWN: 'clean',
            ChannelState.CLOSING: 'clean', ChannelState.FORCE_CLOSING: 'clean', ChannelState.REQUESTED_FCLOSE: 'clean',
            ChannelState.WE_ARE_TOXIC: 'final', ChannelState.CLOSED: 'final', ChannelState.REDEEMED: None,
        }
        self.assertEqual(set(ChannelState), set(expected))
        for state, kind in expected.items():
            with self.subTest(state.name), mock.patch.object(mine, '_state', state):
                r = mine.state_backup_record(self.stamp)
                self.assertEqual(kind, r.kind if r else None)
                if r is not None:
                    self.assertEqual(r.kind == 'clean', r.commitment is not None)
        # not calm → stale, in each calm state
        with mock.patch.object(mine, 'has_unsettled_htlcs', lambda: True):
            for state in (ChannelState.OPEN, ChannelState.SHUTDOWN, ChannelState.FORCE_CLOSING):
                with mock.patch.object(mine, '_state', state):
                    self.assertEqual('stale', mine.state_backup_record(self.stamp).kind)
        # the calm check raising: stale, not an exception
        with mock.patch.object(mine, 'signature_fits', side_effect=RuntimeError('x')):
            self.assertEqual('stale', mine.state_backup_record(self.stamp).kind)

    async def test_read_only(self):  # E7 (lens 9: the claim of plan v2 D2, measured)
        lw = self.alice()
        mine, theirs = self.pair(lw)
        pay_alice_to_bob(mine, theirs, b'\x02' * 32)
        events = []

        def on_channel(*a):
            events.append(a)
        util.register_callback(on_channel, ['channel'])
        self.addCleanup(util.unregister_callback, on_channel)
        for chan_state in (ChannelState.OPEN, ChannelState.WE_ARE_TOXIC):
            mine._state = chan_state
            before = (lw.db.dump(), mine.get_state(), mine.hm.log[LOCAL]['ctn'], dict(mine.revocation_store.storage))
            mine.is_calm()
            mine.is_calm(signature=False)
            mine.state_backup_record(self.stamp)
            lw.wallet_channel_state_records([mine.channel_id], self.stamp)
            self.assertEqual(before, (lw.db.dump(), mine.get_state(), mine.hm.log[LOCAL]['ctn'],
                                      dict(mine.revocation_store.storage)))
        await self.wait_for_callbacks()
        self.assertEqual([], events)

    async def wait_for_callbacks(self):
        import asyncio
        for _i in range(5):
            await asyncio.sleep(0.01)

    async def test_ctn_and_the_revocation_store(self):  # C9, C10
        lw = self.alice()
        mine, theirs = self.pair(lw)
        preimage = b'\x03' * 32
        a_id, b_id = pay_alice_to_bob(mine, theirs, preimage)  # transition 1
        r = mine.state_backup_record(self.stamp)
        self.assertEqual(('stale', 1, None), (r.kind, r.ctn, r.commitment))
        theirs.settle_htlc(preimage, b_id)
        mine.receive_htlc_settle(preimage, a_id)
        force_state_transition(theirs, mine)  # transition 2
        r = mine.state_backup_record(self.stamp)
        self.assertEqual(('clean', 2), (r.kind, r.ctn))
        self.assertEqual(2, extract_ctn_from_tx_and_chan(Transaction(r.commitment.hex()), mine))
        # the other node's revoked commitments 0 and 1: their secrets from the record == its own per_commitment_secret
        store = RevocationStore({'index': r.revocation_index,
                                 'buckets': {b: ShachainElement(secret=s, index=i) for b, s, i in r.revocation_buckets}})
        revoked = theirs.get_oldest_unrevoked_ctn(LOCAL)
        self.assertEqual(2, revoked)
        for ctn in range(revoked):
            with self.subTest(ctn=ctn):
                self.assertEqual(theirs.keys.per_commitment_secret(ctn),
                                 store.get_secret(ctn))

    async def test_a_record_that_cannot_be_built(self):  # C12
        lw = self.alice()
        mine, _theirs = self.pair(lw)
        with mock.patch.object(ChannelStateRecord, 'revocation_store_items', side_effect=RuntimeError('x')):
            with self.assertRaises(ChannelBackupPackageIncomplete) as ctx:
                lw.wallet_channel_state_records([mine.channel_id], self.stamp)
        self.assertEqual(mine.channel_id, ctx.exception.channel_id)
        # an imported record (no live channel) and an id not in the wallet: no state, no error
        self.assertEqual([], lw.wallet_channel_state_records([b'\x09' * 32], self.stamp))


class TestTheEquality(_Case):

    async def test_the_clean_record_is_the_force_close(self):  # C8 (acceptance 2)
        lw = self.alice()
        mine, theirs = self.pair(lw)
        self.assertEqual((True, self.TEST_ANCHOR_CHANNELS), (mine.is_static_remotekey_enabled(), mine.has_anchors()))
        preimage = b'\x04' * 32
        a_id, b_id = pay_alice_to_bob(mine, theirs, preimage)
        theirs.settle_htlc(preimage, b_id)
        mine.receive_htlc_settle(preimage, a_id)
        force_state_transition(theirs, mine)
        before = (lw.db.dump(), mine.get_state())
        r = mine.state_backup_record(self.stamp)
        self.assertEqual(('clean', before), (r.kind, (lw.db.dump(), mine.get_state())))
        static = lw.create_channel_backup(mine.channel_id)
        our_pub = ecc.ECPrivkey(static.multisig_funding_privkey).get_public_key_bytes(compressed=True)
        unsigned = Transaction(r.commitment.hex())
        unsigned.deserialize()
        txin = make_funding_input(our_pub, r.remote_multisig, static.funding_index, static.funding_txid,
                                  mine.constraints.capacity)
        txin.nsequence = unsigned.inputs()[0].nsequence
        tx = PartialTransaction.from_io([txin], [PartialTxOutput.from_txout(o) for o in unsigned.outputs()],
                                        locktime=unsigned.locktime, version=unsigned.version, BIP69_sort=False)
        tx.sign({our_pub: static.multisig_funding_privkey})
        tx.add_signature_to_txin(txin_idx=0, signing_pubkey=r.remote_multisig,
                                 sig=ecc.ecdsa_der_sig_from_ecdsa_sig64(r.remote_sig) + Sighash.to_sigbytes(Sighash.ALL))
        self.assertTrue(tx.is_complete())
        self.assertEqual(mine.force_close_tx().serialize(), tx.serialize())


class TestTheEqualityNoAnchors(TestTheEquality):  # fix round 1, review A N5: C8 on the other channel type a wallet
    assert TestTheEquality.TEST_ANCHOR_CHANNELS is True  # opens (TEST_LN_OPEN_SRK_CHANNELS, as test_lnchannel does)
    TEST_ANCHOR_CHANNELS = False


# --- BR-334 (track behind-stale, plan v1 D1 + edits E2, E7): a channel a place proved behind is never written clean ---

BEHIND = 'platurum_behind'  # the mark of BR-328, typed here (not Channel.BEHIND_KEY)
STAMPS = {'clean': 111, 'stale': 222, 'final': 333}  # E7: a stamp that tells the kinds apart (Б2: the time of the pair)


def kind_stamp(_cid, _ctn, kind):
    return STAMPS[kind]


def settle_once(mine, theirs, preimage):
    """one payment of ours, settled: two commitment transitions (as C9 drives them)"""
    a_id, b_id = pay_alice_to_bob(mine, theirs, preimage)
    theirs.settle_htlc(preimage, b_id)
    mine.receive_htlc_settle(preimage, a_id)
    force_state_transition(theirs, mine)


class TestTheBehindRecord(_Case):
    """BR-334: Channel.state_backup_record of a channel whose mark says a place holds a newer state (`ctn < mark.ctn`) or
    a final at our ctn (F2) — stale (no commitment, our own ctn, the stale pair's stamp) in every calm state; final / None
    states unchanged; the mark gone inert (our ctn passed it) → clean again; a mark that cannot be read → stale, never an
    exception. Expected kinds and ctns typed here: ctn counted from the transitions each cell makes."""

    def paid_once(self, lw):
        mine, theirs = self.pair(lw)
        settle_once(mine, theirs, b'\x04' * 32)  # transitions 1, 2: our ctn 2
        return mine, theirs

    @staticmethod
    def row(mine):
        r = mine.state_backup_record(kind_stamp)
        return None if r is None else (r.kind, r.commitment is None, r.remote_sig is None, r.ctn, r.saved_at)

    async def test_b1_the_matrix(self):
        lw = self.alice()
        mine, _theirs = self.paid_once(lw)
        clean, stale = ('clean', False, False, 2, 111), ('stale', True, True, 2, 222)
        marks = [
            ('no mark', None, clean),
            ('a place one ahead', {'ctn': 3, 'final': False}, stale),
            ('a place far ahead', {'ctn': 9, 'final': False}, stale),
            ('F2: a final at our ctn', {'ctn': 2, 'final': True}, stale),
            ('equal ctn, not final: not behind', {'ctn': 2, 'final': False}, clean),
            ('inert: below ours', {'ctn': 1, 'final': False}, clean),
            ('inert: a final below ours', {'ctn': 1, 'final': True}, clean),
        ]
        calm_states = (ChannelState.FUNDED, ChannelState.OPEN, ChannelState.SHUTDOWN, ChannelState.CLOSING,
                       ChannelState.FORCE_CLOSING, ChannelState.REQUESTED_FCLOSE)
        others = ((ChannelState.WE_ARE_TOXIC, ('final', True, True, 2, 333)),
                  (ChannelState.CLOSED, ('final', True, True, 2, 333)),
                  (ChannelState.PREOPENING, None), (ChannelState.OPENING, None), (ChannelState.REDEEMED, None))
        self.assertEqual(set(ChannelState), set(calm_states) | {s for s, _e in others})
        for name, mark, expected in marks:
            if mark is None:
                mine.storage.pop(BEHIND, None)
            else:
                mine.storage[BEHIND] = mark
            for state in calm_states:
                with self.subTest(name, state=state.name), mock.patch.object(mine, '_state', state):
                    self.assertEqual(expected, self.row(mine))
            for state, other in others:  # FINAL and None states: unchanged by any mark
                with self.subTest(name, state=state.name), mock.patch.object(mine, '_state', state):
                    self.assertEqual(other, self.row(mine))

    async def test_b2_the_mark_goes_inert_by_real_transitions(self):
        """acceptance 3 (contrast): the node accepts our state — our ctn passes the mark — and the record is clean again,
        its commitment the one of our new ctn"""
        lw = self.alice()
        mine, theirs = self.pair(lw)  # ctn 0
        got = []
        mine.storage[BEHIND] = {'ctn': 2, 'final': False}
        got.append(('ctn 0, mark 2', self.row(mine)))
        settle_once(mine, theirs, b'\x05' * 32)  # ctn 2: not below the mark any more
        got.append(('ctn 2, mark 2', self.row(mine)))
        mine.storage[BEHIND] = {'ctn': 2, 'final': True}  # F2 at our ctn
        got.append(('ctn 2, final mark 2', self.row(mine)))
        settle_once(mine, theirs, b'\x06' * 32)  # ctn 4
        got.append(('ctn 4, final mark 2', self.row(mine)))
        self.assertEqual([
            ('ctn 0, mark 2', ('stale', True, True, 0, 222)),
            ('ctn 2, mark 2', ('clean', False, False, 2, 111)),
            ('ctn 2, final mark 2', ('stale', True, True, 2, 222)),
            ('ctn 4, final mark 2', ('clean', False, False, 4, 111)),
        ], got)
        r = mine.state_backup_record(kind_stamp)
        self.assertEqual(4, extract_ctn_from_tx_and_chan(Transaction(r.commitment.hex()), mine))

    async def test_b3_a_mark_that_cannot_be_read(self):
        """E2: an empty mark is no mark (clean, as is_behind and get_close_options read it); a mark without its ctn, a ctn
        that is no number, or the read raising → stale, never an exception (an exception here would leave every place
        without a package: ChannelBackupPackageIncomplete)"""
        lw = self.alice()
        mine, _theirs = self.paid_once(lw)

        def kinds():
            return [r.kind for _c, r in lw.wallet_channel_state_records([mine.channel_id], kind_stamp)]
        got = []
        for name, mark in (('empty', {}), ('no ctn', {'final': True}), ('ctn not a number', {'ctn': 'x', 'final': False})):
            mine.storage[BEHIND] = mark
            got.append((name, self.row(mine), kinds()))
        mine.storage.pop(BEHIND, None)
        with mock.patch.object(type(mine), 'is_behind', side_effect=RuntimeError('x')):
            got.append(('the read raising', self.row(mine), kinds()))
        self.assertEqual([
            ('empty', ('clean', False, False, 2, 111), ['clean']),
            ('no ctn', ('stale', True, True, 2, 222), ['stale']),
            ('ctn not a number', ('stale', True, True, 2, 222), ['stale']),
            ('the read raising', ('stale', True, True, 2, 222), ['stale']),
        ], got)

    async def test_b4_read_only_with_a_mark(self):
        """E7 of state-write measured again with a mark: the record of a behind channel changes nothing — the db, the
        state, the ctn, the revocation store, the mark itself — and sends no channel event"""
        import asyncio
        lw = self.alice()
        mine, _theirs = self.paid_once(lw)
        events = []

        def on_channel(*a):
            events.append(a)
        util.register_callback(on_channel, ['channel'])
        self.addCleanup(util.unregister_callback, on_channel)
        for mark in ({'ctn': 3, 'final': False}, {'ctn': 'x', 'final': False}):
            mine.storage[BEHIND] = mark
            before = (lw.db.dump(), mine.get_state(), mine.hm.log[LOCAL]['ctn'], dict(mine.revocation_store.storage))
            self.assertEqual('stale', mine.state_backup_record(kind_stamp).kind)
            lw.wallet_channel_state_records([mine.channel_id], kind_stamp)
            self.assertEqual(before, (lw.db.dump(), mine.get_state(), mine.hm.log[LOCAL]['ctn'],
                                      dict(mine.revocation_store.storage)))
        for _i in range(5):
            await asyncio.sleep(0.01)
        self.assertEqual([], events)
