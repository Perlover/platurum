"""Platurum, track state-carry (BR-299 part 1), plan v2 + edits E1-E3 of its re-check: the core's side of field 5 — the
state records of channels a wallet imported from ANOTHER instance, carried byte for byte in its packages and marked as
carried (design state-lock §5.2-§5.6, §12 Р-1…Р-4).

Behaviour, real objects: the core's LNWallet (the suite's MockLNWallet over an Electrum wallet); A holds a real channel of
tests/lnhelpers.create_test_channels; B and B2 are further wallets of the same words (one node id) that import packages
through import_channel_backup_packages, as the restore page does. The expected values come from outside the code under
test: bytes and TLVs typed by hand from plan v2 D1 (tests/channel_carry_helpers.py), the hash chain of D2 computed by
hand, verdicts typed from the merge rules of design §5.5, the frozen text of the reader of 49f691686.

- TestTheField (F, plan v2 D1 + F5): the value typed by hand ↔ the writer and the parser; the flags; every cause of
  carried_unknown (also cut inside the value), and the flag of an unread field; a TLV past the end.
- TestTheHash (H, D2): k = 0 is the hash of before; k > 0 the chain typed here; the flags are not hashed.
- TestTheOldReader (M-OLD): the reader of 49f691686 puts type 5 into `extra`; what it hands the merge has no carried
  state, so a channel carried only in field 5 has no state at all for it.
- TestWhatTravels (W, D4): proof / gap / no entry → the id only (with `known` for the first two); conflict travels; the
  stored bytes untouched; a live channel never; db.lock holds only the copies.
- TestTheMerge (M, D7, pairs P10-P16 of plan v1 §4): the carried records with an EMPTY provenance through the import, the
  re-read (a source AND a place) and the floor.
"""
import dataclasses
import hashlib
import threading
from unittest import mock

from electrum import lnutil
from electrum.lnutil import (ChannelStateRecord, _parse_channel_carried_field, _channel_carried_field,
                             _channel_backup_package_tail, parse_channel_backup_package_with_tail,
                             channel_backup_package_hash, ChannelBackupPackageError, channel_backup_body,
                             _decrypt_channel_backup_body)
from electrum.lnworker import (ChannelBackupSourcePackage, ChannelBackupSource, SavedStateReading, saved_state_verdict)

from .channel_carry_helpers import cs, f5_by_hand, tlv, tlvs_of, hash_by_hand, v49_reader, V49_PARSER, V49_PARSER_SHA256
from .test_channel_state_backup import record_by_hand, field_by_hand
from .test_channel_backup_restore import package_of, tail_of, by_hand, RECORD
from .test_channel_state_restore import _Restore

CA, CB, CC = b'\xa1' * 32, b'\xb1' * 32, b'\x0c' * 32
NODE = bytes([2]) + b'\x11' * 32
UNKNOWN = (frozenset(), (), False, True)


def r(cid=CA, kind=1, ctn=7, **kw) -> bytes:
    """a state record typed by hand (state-write plan v2 D1): kind 1 clean, 2 stale, 3 final"""
    if kind != 1:
        kw.setdefault('buckets', ((0, b'\x51' * 32, 2 ** 48 - 1 - 3),))
    return record_by_hand(cid=cid, kind=kind, ctn=ctn, **kw)


class TestTheField(_Restore):

    def test_f1_a_value_typed_by_hand(self):
        a1, a2, b1 = r(CA, 1, 7), r(CA, 2, 7), r(CB, 1, 3)
        value = f5_by_hand([CB, CA], [b1, a2, a1], flags=1)
        self.assertEqual((frozenset({CA, CB}), tuple(sorted([a1, a2, b1])), True, False), _parse_channel_carried_field(value))
        self.assertEqual(value, _channel_carried_field([CA, CB], [a1, a2, b1], 1))  # the writer's bytes = the table's
        plain = package_of(RECORD) + tail_of(seq=5, node=NODE) + tlv(4, field_by_hand()) + tlv(5, value)
        pkg = parse_channel_backup_package_with_tail(plain)
        self.assertEqual(([RECORD], 5, NODE, frozenset({CA, CB}), tuple(sorted([a1, a2, b1])), True, True, False, {}),
                         (pkg.records, pkg.seq, pkg.node, pkg.carried_ids, pkg.carried, pkg.carried_field,
                          pkg.carried_lock_aware, pkg.carried_unknown, dict(pkg.extra)))
        self.assertEqual(tail_of(seq=5, node=NODE) + tlv(4, field_by_hand()) + tlv(5, value),
                         _channel_backup_package_tail(5, NODE, None, [], False, [CA, CB], [a1, a2, b1], 1))

    def test_f2_the_flags(self):
        rows = []
        for flags in (0x00, 0x01, 0xFE, 0xFF):
            ids, recs, lock, unknown = _parse_channel_carried_field(f5_by_hand([CA], [r()], flags=flags))
            rows.append((flags, lock, unknown, len(recs)))
        self.assertEqual([(0x00, False, False, 1), (0x01, True, False, 1), (0xFE, False, False, 1), (0xFF, True, False, 1)],
                         rows)

    def test_f3_no_field_and_an_empty_one(self):
        pkg = parse_channel_backup_package_with_tail(package_of(RECORD) + tail_of(seq=5, node=NODE))
        self.assertEqual((frozenset(), (), False, False, False),
                         (pkg.carried_ids, pkg.carried, pkg.carried_field, pkg.carried_lock_aware, pkg.carried_unknown))
        empty = bytes([1, 1, 0, 0])  # k = 0, flags LOCK_AWARE: what the build of the lock writes with nothing to carry
        self.assertEqual(empty, f5_by_hand([], [], flags=1))
        pkg = parse_channel_backup_package_with_tail(package_of(RECORD) + tail_of(seq=5) + tlv(5, empty))
        self.assertEqual((frozenset(), (), True, True, False),
                         (pkg.carried_ids, pkg.carried, pkg.carried_field, pkg.carried_lock_aware, pkg.carried_unknown))

    def test_f4_every_cause_of_unknown(self):
        a1, a2 = r(CA, 1, 7), r(CA, 2, 7)
        good = f5_by_hand([CA], [a1])
        rows = {
            'version 2 (flag 1 set)': f5_by_hand([CA], [a1], version=2, flags=1),
            'one byte': bytes([1]),
            'cut after version and flags': bytes([1, 1]),
            'cut inside an id': bytes([1, 1, 1]) + CA[:16],
            'cut inside a record': bytes([1, 0, 1]) + CA + bytes([1]) + cs(len(a1)) + a1[:100],
            'ids not ascending': f5_by_hand([CB, CA], [], sort=False),
            'an id twice': f5_by_hand([CA, CA], [], sort=False),
            'records not ascending': f5_by_hand([CA], sorted([a1, a2], reverse=True), sort=False),
            'a record twice': f5_by_hand([CA], [a1, a1], sort=False),
            'a record of version 2': f5_by_hand([CA], [record_by_hand(cid=CA, version=2)]),
            'a record of a channel not listed': f5_by_hand([CB], [a1]),
            'k = 0, n = 1': f5_by_hand([], [a1]),
            'bytes after the last record': good + b'\x00',
        }
        self.assertEqual({name: UNKNOWN for name in rows}, {name: _parse_channel_carried_field(v) for name, v in rows.items()})
        self.assertEqual((frozenset({CA}), (a1,), False, False), _parse_channel_carried_field(good))  # the contrast

    def test_f5_a_second_field_and_a_field_past_the_end(self):
        value = f5_by_hand([CA], [r()], flags=1)
        pkg = parse_channel_backup_package_with_tail(package_of(RECORD) + tail_of(seq=5) + tlv(5, value) + tlv(5, value))
        self.assertEqual((frozenset(), (), True, False, True),
                         (pkg.carried_ids, pkg.carried, pkg.carried_field, pkg.carried_lock_aware, pkg.carried_unknown))
        with self.assertRaises(ChannelBackupPackageError):  # a TLV length running past the package: as for every type
            parse_channel_backup_package_with_tail(package_of(RECORD) + tail_of(seq=5) + bytes([5, 200]) + value)
        # the other fields stay readable next to an unknown field 5 (the records, the number, field 4)
        pkg = parse_channel_backup_package_with_tail(package_of(RECORD) + tail_of(seq=5) + tlv(4, field_by_hand(r(CB)))
                                                     + tlv(5, bytes([2, 1])))
        self.assertEqual(([RECORD], 5, (r(CB),), False, True),
                         (pkg.records, pkg.seq, pkg.states, pkg.carried_lock_aware, pkg.carried_unknown))

    def test_f6_the_writer_refuses_what_a_reader_would_refuse(self):
        a1 = r(CA)
        for name, call in (('a record of a channel not listed', lambda: _channel_carried_field([CB], [a1], 0)),
                           ('a record twice', lambda: _channel_carried_field([CA], [a1, a1], 0)),
                           ('a short id', lambda: _channel_carried_field([CA[:31]], [], 0)),
                           ('records without ids', lambda: _channel_backup_package_tail(1, None, None, [], False, None, [a1]))):
            with self.subTest(name), self.assertRaises(ValueError):
                call()


class TestTheHash(_Restore):

    def test_h1_k_zero_is_the_hash_of_before(self):
        s4 = r(CB)
        before = hash_by_hand([RECORD], [s4])
        self.assertEqual(before, channel_backup_package_hash([RECORD], (), [s4]))
        self.assertEqual(before, channel_backup_package_hash([RECORD], (), [s4], (), ()))
        self.assertEqual(hash_by_hand([RECORD]), channel_backup_package_hash([RECORD], (), (), (), ()))

    def test_h2_k_above_zero_is_the_chain(self):
        s4, a1, a2 = r(CB), r(CA, 1, 7), r(CA, 2, 7)
        self.assertEqual(hash_by_hand([RECORD], [s4], [CA, CC], [a1, a2]),
                         channel_backup_package_hash([RECORD], (), [s4], [CC, CA], [a2, a1]))
        self.assertEqual(hash_by_hand([RECORD], [], [CA], [a1]), channel_backup_package_hash([RECORD], (), (), [CA], [a1]))
        # an id-only change moves the hash (the lock reads the ids)
        self.assertNotEqual(channel_backup_package_hash([RECORD], (), (), [CA], ()),
                            channel_backup_package_hash([RECORD], (), (), [CA, CC], ()))

    async def test_h3_the_flags_are_not_hashed(self):
        a, mine, _t = self.old_phone()
        static = a.create_channel_backup(mine.channel_id).to_bytes()
        rec = mine.state_backup_record(self.stamp).to_bytes()
        hashes, locks = [], []
        for flags in (0, 1):
            text = a.export_channel_backup_records([static], seq=3, node=a.node_keypair.pubkey, states=[],
                                                   carried_ids=[mine.channel_id], carried=[rec], carried_flags=flags)
            reading = a.read_channel_backup_place(text)
            hashes.append(reading.hash)
            locks.append(reading.carried_lock_aware)
        self.assertEqual(([False, True], hash_by_hand([static], [], [mine.channel_id], [rec])), (locks, hashes[0]))
        self.assertEqual(hashes[0], hashes[1])


class TestTheOldReader(_Restore):

    def test_the_frozen_text_is_the_one_measured(self):
        """linter — a PIN, not a proof (fix round 1, review B N-3): it compares the frozen text V49_PARSER with a sha of the
        same helper file, so it fails only when that text is edited without its sha; it never shows the text is the
        reader of 49f691686. That fidelity is measured outside the cells — the free tier runs on a `git archive` copy
        with no repository, so a cell cannot `git show` — by the command written above V49_PARSER in
        tests/channel_carry_helpers.py, diffed against V49_PARSER (empty diff: review B and fix round 1 of state-carry)."""
        self.assertEqual(V49_PARSER_SHA256, hashlib.sha256(V49_PARSER.encode()).hexdigest())

    async def test_m_old_type_5_is_extra_and_nothing_is_carried(self):
        a, mine, _t = self.old_phone()
        static = a.create_channel_backup(mine.channel_id).to_bytes()
        rec = mine.state_backup_record(self.stamp).to_bytes()
        own = r(CB)  # B's own channel state in field 4
        text = a.export_channel_backup_records([static], seq=20, node=a.node_keypair.pubkey, states=[own],
                                               carried_ids=[mine.channel_id], carried=[rec])
        plain = _decrypt_channel_backup_body(channel_backup_body(text), a._channel_backup_key())
        records, seq, node, gone, extra, states, field, omitted, unknown = \
            v49_reader()['parse_channel_backup_package_with_tail'](plain)
        self.assertEqual(([static], 20, (own,), True, False, {5: f5_by_hand([mine.channel_id], [rec])}),
                         (records, seq, states, field, unknown, extra))
        # what that build hands its merge: the package without anything of field 5 — the channel gets no state
        old_pkg = ChannelBackupSourcePackage(records=tuple(records), seq=seq, node=node, gone=gone, extra=dict(extra),
                                             states=tuple(states), states_field=field, states_omitted=omitted,
                                             states_unknown=unknown)
        b2 = self.wallet()
        b2.import_channel_backup_packages([old_pkg])
        self.assertEqual(([], 'none'), (b2._ss_entry(mine.channel_id.hex())['records'],
                                        saved_state_verdict(b2._ss_entry(mine.channel_id.hex())['records'], {}).verdict))


class TestWhatTravels(_Restore):

    def b_with(self, a, mine, *packages):
        b = self.wallet()
        b.import_channel_backup_packages(list(packages))
        ids = frozenset(cid for cid, _r in b.wallet_channel_backup_records())
        self.assertEqual(frozenset({mine.channel_id}), ids)
        return b, ids

    async def test_w1_the_merge_top_travels_byte_for_byte(self):
        a, mine, _t = self.old_phone()
        k = r(mine.channel_id, 1, 9, saved_at=1_700_000_555)
        b, ids = self.b_with(a, mine, self.pkg(a, mine, k, seq=7))
        # carry-harden plan v1 D2: `known` covers every channel with merge records
        self.assertEqual((frozenset({mine.channel_id}), (k,), {mine.channel_id: (k,)}), b.wallet_carried_state_records(ids))

    async def test_w2_a_proof_the_id_only_with_known(self):
        a, mine, _t = self.old_phone()
        k = r(mine.channel_id, 1, 9)
        b, ids = self.b_with(a, mine, self.pkg(a, mine, k, seq=7))
        with b.db.lock:
            b.db.get_dict('imported_channel_proofs')[mine.channel_id.hex()] = {'ts': 1, 'nrn': 11, 'ctn': 9}
        self.assertEqual((frozenset({mine.channel_id}), (), {mine.channel_id: (k,)}), b.wallet_carried_state_records(ids))

    async def test_w3_a_gap_the_id_only_with_known(self):
        a, mine, _t = self.old_phone()
        k = r(mine.channel_id, 1, 9)
        b, ids = self.b_with(a, mine, self.pkg(a, mine, k, seq=7), self.pkg(a, mine, seq=8, states_field=False))
        self.assertEqual('gap', saved_state_verdict(b._ss_entry(mine.channel_id.hex())['records'],
                                                    b._ss_entry(mine.channel_id.hex())['nostate']).verdict)
        self.assertEqual((frozenset({mine.channel_id}), (), {mine.channel_id: (k,)}), b.wallet_carried_state_records(ids))

    async def test_w4_no_entry_the_id_only_without_known(self):
        a, mine, _t = self.old_phone()
        b, ids = self.b_with(a, mine, self.pkg(a, mine, seq=7))
        self.assertNotIn(mine.channel_id.hex(), b.db.get_dict('imported_channel_states'))
        self.assertEqual((frozenset({mine.channel_id}), (), {}), b.wallet_carried_state_records(ids))

    async def test_w5_a_conflict_travels_as_it_is(self):
        a, mine, _t = self.old_phone()
        k1, k2 = r(mine.channel_id, 1, 9), r(mine.channel_id, 1, 9, commitment=b'\xab' * 125)
        b, ids = self.b_with(a, mine, self.pkg(a, mine, k1, seq=7), self.pkg(a, mine, k2, seq=8))
        self.assertEqual('conflict', saved_state_verdict(b._ss_entry(mine.channel_id.hex())['records'], {}).verdict)
        self.assertEqual((frozenset({mine.channel_id}), tuple(sorted([k1, k2])), {mine.channel_id: tuple(sorted([k1, k2]))}),
                         b.wallet_carried_state_records(ids))  # carry-harden plan v1 D2

    async def test_w6_a_live_channel_never(self):
        a, mine, _t = self.old_phone()
        self.assertEqual((frozenset(), (), {}), a.wallet_carried_state_records({mine.channel_id}))

    async def test_w7_under_db_lock_only_the_copies(self):
        """the falsifier: a version that reads lnworker.channel_backups (lnworker.lock) or takes wallet.lock while it holds
        db.lock — the order R8 forbids (the history sync takes wallet.lock → db.lock)"""
        a, mine, _t = self.old_phone()
        b, ids = self.b_with(a, mine, self.pkg(a, mine, r(mine.channel_id), seq=7))
        db_lock = b.db.lock
        seen = []

        class Recorded:
            def __init__(self, name, inner):
                self.name, self.inner = name, inner

            def __enter__(self):
                seen.append((self.name, db_lock._is_owned()))
                return self.inner.__enter__()

            def __exit__(self, *e):
                return self.inner.__exit__(*e)

            def acquire(self, *a, **k):
                seen.append((self.name, db_lock._is_owned()))
                return self.inner.acquire(*a, **k)

            def release(self):
                return self.inner.release()
        real_states = b._ss_states

        def states():
            seen.append(('imported_channel_states', db_lock._is_owned()))
            return real_states()
        with mock.patch.object(b, 'lock', Recorded('lnworker.lock', b.lock)), \
                mock.patch.object(b.wallet, 'lock', Recorded('wallet.lock', b.wallet.lock)), \
                mock.patch.object(b, '_ss_states', states):
            b.wallet_carried_state_records(ids)
        self.assertEqual([('imported_channel_states', True)], seen)


class TestTheMerge(_Restore):
    """design §5.5 row by row; Z = B's package (field 4 of B's own, field 5 the carry), X = A's package"""

    def z(self, a, mine, *carried, seq, ids=None, unknown=False, omitted=False):
        static = a.create_channel_backup(mine.channel_id).to_bytes()
        return ChannelBackupSourcePackage(records=(static,), seq=seq, node=a.node_keypair.pubkey, states=(),
                                          states_field=True, states_omitted=omitted,
                                          carried_ids=frozenset({mine.channel_id} if ids is None else ids),
                                          carried=tuple(sorted(carried)), carried_field=True,
                                          carried_unknown=unknown)

    def entry(self, b, mine):
        return b._ss_entry(mine.channel_id.hex())

    def v(self, b, mine):
        e = self.entry(b, mine)
        return saved_state_verdict(e['records'], e['nostate'])

    async def test_p10_z_only(self):  # the verdict by the carried record, A's date
        a, mine, _t = self.old_phone()
        k = r(mine.channel_id, 1, 9, saved_at=1_700_000_777)
        b2 = self.wallet()
        b2.import_channel_backup_packages([self.z(a, mine, k, seq=20)])
        v = self.v(b2, mine)
        self.assertEqual(('clean', 9, 1_700_000_777, {}, [{'r': k.hex(), 'seen': {}}]),
                         (v.verdict, v.ctn, v.record.saved_at, dict(v.seen), self.entry(b2, mine)['records']))

    async def test_p11_z_and_a_newer_x(self):
        a, mine, _t = self.old_phone()
        k, k3 = r(mine.channel_id, 1, 9), r(mine.channel_id, 1, 12, saved_at=1_700_000_900)
        for order in ('Z first', 'X first'):
            with self.subTest(order):
                b2 = self.wallet()
                pkgs = [self.z(a, mine, k, seq=20), self.pkg(a, mine, k3, seq=15)]
                for p in (pkgs if order == 'Z first' else pkgs[::-1]):
                    b2.import_channel_backup_packages([p])
                v = self.v(b2, mine)
                self.assertEqual(('clean', 12, k3), (v.verdict, v.ctn, v.record.to_bytes()))

    async def test_p12_an_echo_never_outranks_a_live_stale(self):  # ЗМ2
        a, mine, _t = self.old_phone()
        clean_k, stale_k = r(mine.channel_id, 1, 9), r(mine.channel_id, 2, 9)
        b2 = self.wallet()
        b2.import_channel_backup_packages([self.z(a, mine, clean_k, seq=20), self.pkg(a, mine, stale_k, seq=15)])
        self.assertEqual('conflict', self.v(b2, mine).verdict)

    async def test_p12_through_the_reread_a_source_and_a_place(self):
        a, mine, _t = self.old_phone()
        clean_k, stale_k = r(mine.channel_id, 1, 9), r(mine.channel_id, 2, 9)
        x = self.pkg(a, mine, stale_k, seq=15)
        b2, cb = self.new_phone(a, mine, x)
        self.assertEqual('stale', self.v(b2, mine).verdict)
        self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource('records', (x,)), False),
                           SavedStateReading('file://z', True, ChannelBackupSource('records', (self.z(a, mine, clean_k, seq=20),)), True)]
        await b2._ss_reread(mine.channel_id)
        self.assertEqual(('conflict', [{'r': clean_k.hex(), 'seen': {}},
                                       {'r': stale_k.hex(), 'seen': {a.node_keypair.pubkey.hex(): 15}}]),
                         (self.v(b2, mine).verdict, sorted(self.entry(b2, mine)['records'], key=lambda e: e['r'])))

    async def test_p12_through_the_floor(self):
        a, mine, _t = self.old_phone()
        clean_k, stale_k = r(mine.channel_id, 1, 9), r(mine.channel_id, 2, 9)
        b2, cb = self.new_phone(a, mine, self.z(a, mine, clean_k, seq=20))
        b2.remove_channel_backup(mine.channel_id)
        self.assertEqual([{'r': clean_k.hex(), 'seen': {}}],
                         b2.db.get_dict('imported_channel_floor')[mine.channel_id.hex()]['records'])
        b2.import_channel_backup_packages([self.pkg(a, mine, stale_k, seq=15)])
        self.assertEqual('conflict', self.v(b2, mine).verdict)

    async def test_p13_equal_bytes_one_record_a_provenance(self):
        a, mine, _t = self.old_phone()
        k = r(mine.channel_id, 1, 9)
        b2 = self.wallet()
        b2.import_channel_backup_packages([self.z(a, mine, k, seq=20), self.pkg(a, mine, k, seq=15)])
        self.assertEqual(([{'r': k.hex(), 'seen': {a.node_keypair.pubkey.hex(): 15}}], 'clean'),
                         (self.entry(b2, mine)['records'], self.v(b2, mine).verdict))

    async def test_p14_a_prime_x_newer_than_z(self):
        a, mine, _t = self.old_phone()
        k, k3 = r(mine.channel_id, 1, 9), r(mine.channel_id, 1, 12)
        a2 = self.wallet()  # A′: the second restore from A's files, which also finds B's older Z
        a2.import_channel_backup_packages([self.pkg(a, mine, k3, seq=15)])
        a2.import_channel_backup_packages([self.z(a, mine, k, seq=30)])
        self.assertEqual(('clean', 12), (self.v(a2, mine).verdict, self.v(a2, mine).ctn))

    async def test_p15_two_carried_cleans(self):
        a, mine, _t = self.old_phone()
        k1, k2 = r(mine.channel_id, 1, 9), r(mine.channel_id, 1, 9, commitment=b'\xab' * 125)
        b2 = self.wallet()
        b2.import_channel_backup_packages([self.z(a, mine, k1, k2, seq=20)])
        self.assertEqual('conflict', self.v(b2, mine).verdict)

    async def test_p16_an_id_only_carry(self):
        a, mine, _t = self.old_phone()
        b2 = self.wallet()
        b2.import_channel_backup_packages([self.z(a, mine, seq=20)])
        self.assertEqual(([], {}, 'none'), (self.entry(b2, mine)['records'], self.entry(b2, mine)['nostate'],
                                            self.v(b2, mine).verdict))

    async def test_an_unknown_field_5_takes_no_part(self):
        a, mine, _t = self.old_phone()
        k, k14 = r(mine.channel_id, 1, 9), r(mine.channel_id, 1, 14)
        static = a.create_channel_backup(mine.channel_id).to_bytes()
        # the bytes of a future writer (field 5 of version 2), typed here and sealed with the wallet's key
        plain = (package_of(static) + tail_of(seq=20, node=a.node_keypair.pubkey) + tlv(4, field_by_hand())
                 + tlv(5, f5_by_hand([mine.channel_id], [k14], version=2, flags=1)))
        src = a.read_channel_backup_source(by_hand(a._channel_backup_key(), plain), legacy=False)
        z = src.packages[0]
        self.assertEqual((True, False, ()), (z.carried_unknown, z.carried_lock_aware, z.carried))
        b2 = self.wallet()
        b2.import_channel_backup_packages([self.pkg(a, mine, k, seq=15), z])
        self.assertEqual(('clean', 9, {}), (self.v(b2, mine).verdict, self.v(b2, mine).ctn, self.entry(b2, mine)['nostate']))
        # and the merge ignores field 5 of a package marked unknown whatever it holds (the reader never hands one over)
        b3 = self.wallet()
        b3.import_channel_backup_packages([self.pkg(a, mine, k, seq=15), self.z(a, mine, k14, seq=20, unknown=True)])
        self.assertEqual(('clean', 9), (self.v(b3, mine).verdict, self.v(b3, mine).ctn))

    async def test_a_share_package_carries_nothing_to_the_merge(self):
        a, mine, _t = self.old_phone()
        k = r(mine.channel_id, 1, 9)
        b2 = self.wallet()
        b2.import_channel_backup_packages([self.pkg(a, mine, k, seq=15),
                                           self.z(a, mine, r(mine.channel_id, 1, 14), seq=20, omitted=True)])
        self.assertEqual(('clean', 9), (self.v(b2, mine).verdict, self.v(b2, mine).ctn))

    async def test_carried_only_and_a_stored_nostate_is_a_gap(self):  # plan v2 D7, the reverse side written down
        a, mine, _t = self.old_phone()
        b2 = self.wallet()
        b2.import_channel_backup_packages([self.z(a, mine, r(mine.channel_id, 1, 9), seq=20),
                                           self.pkg(a, mine, seq=3, states_field=False)])
        self.assertEqual(({a.node_keypair.pubkey.hex(): 3}, 'gap'), (self.entry(b2, mine)['nostate'], self.v(b2, mine).verdict))
