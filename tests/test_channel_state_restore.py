"""Platurum, track state-restore (BR-270 part 1), plan v4 + coord-edits-v4-final: the core of «close it yourself from the
saved state» — the merge of the state records (design §3.1.1 corrected), the floor kept across a removal, the one core
function that signs and broadcasts a record's commitment with every guard, the reach of the node, the proof, the deadline
driver.

Behaviour, real objects: the core's LNWallet (the suite's MockLNWallet over an Electrum wallet); the old phone A holds a
real channel of tests/lnhelpers.create_test_channels, its static record and its state record are made by the code of
before (create_channel_backup, state_backup_record); the new phone B is a second wallet of the same words (the same node
id) that imports them through import_channel_backup_packages, as the restore page does. Expected values come from outside
the code under test: verdicts typed by hand from the plan's rules, A's own force_close_tx() (a second implementation of
the signed commitment), ctns counted from the transitions a cell makes, call counters.

What is replaced, and only that: the funding output in B's history (_ss_funding: B has no history in a cell), the request
to the node (_request_force_close_from_backup — the node «off» raises ChannelBackupPeerUnreachable, «on» counts a reach as
LNPeerManager.on_peer_successfully_established does), network.is_connected, the broadcast (a recorder).
"""
import asyncio
import contextlib
import dataclasses
import os
import threading
import time
from unittest import mock

from electrum import util
from electrum.lnchannel import ChannelState
from electrum.lnutil import ChannelStateRecord, RevocationStore, ImportedChannelBackupStorage
from electrum.address_synchronizer import TX_HEIGHT_LOCAL
from electrum.lntransport import LightningPeerConnectionClosed
from electrum.lnworker import (ChannelBackupSourcePackage, ChannelBackupSource, ChannelBackupPeerUnreachable,
                               SavedStateReading, saved_state_top, saved_state_verdict, LNWallet)
from electrum.transaction import Transaction

from .channel_backup_helpers import wallet_from_text, ELECTRUM_WORDS
from .lnhelpers import create_test_channels
from .test_lnchannel import force_state_transition, pay_alice_to_bob
from .test_channel_state_backup import record_by_hand
from . import ElectrumTestCase

N1 = (bytes([2]) + b'\x11' * 32).hex()
N2 = (bytes([3]) + b'\x22' * 32).hex()
CID = b'\xc1' * 32


def rec(ctn, kind='clean', *, index=2 ** 48 - 1 - 3, saved_at=1_700_000_000, commitment=b'\xaa' * 125,
        buckets=((0, b'\x51' * 32, 2 ** 48 - 1 - 3),)) -> bytes:
    """a record typed by hand (plan v2 D1 of state-write), kinds 1 clean / 2 stale / 3 final"""
    k = {'clean': 1, 'stale': 2, 'final': 3}[kind]
    return record_by_hand(kind=k, ctn=ctn, index=index, saved_at=saved_at, commitment=commitment, buckets=buckets)


def verdict(*cands, nostate=None):
    """cands: (record bytes, {node: seq})"""
    v = saved_state_verdict(saved_state_top(cands), nostate or {})
    return v.verdict


class TestTheMergeRule(ElectrumTestCase):
    """plan v4 D1 — every branch, by hand"""

    def test_m1_one_candidate(self):
        self.assertEqual('clean', verdict((rec(7), {N1: 5})))
        self.assertEqual('stale', verdict((rec(7, 'stale'), {N1: 5})))
        self.assertEqual('final', verdict((rec(7, 'final'), {N1: 5})))
        self.assertEqual('none', verdict())

    def test_m2_m3_the_same_identity(self):
        # the same bytes twice, and the same identity with another saved_at (Б2): one candidate, never a conflict
        self.assertEqual('clean', verdict((rec(7), {N1: 5}), (rec(7), {N1: 6})))
        self.assertEqual('clean', verdict((rec(7, saved_at=1), {N1: 5}), (rec(7, saved_at=2), {N1: 6})))
        self.assertEqual(2, len(saved_state_top([(rec(7, saved_at=1), {}), (rec(7, saved_at=2), {})])))
        # the larger ctn wins, the lower is dropped from the candidates
        top = saved_state_top([(rec(6, 'stale'), {N1: 9}), (rec(7), {N1: 5})])
        self.assertEqual([rec(7).hex()], [e['r'] for e in top])

    def test_m4_stale_by_the_smallest_index(self):
        older = rec(7, 'stale', index=10, buckets=((1, b'\x51' * 32, 10),))
        newer = rec(7, 'stale', index=7, buckets=((0, b'\x51' * 32, 7), (1, b'\x51' * 32, 10)))
        v = saved_state_verdict(saved_state_top([(older, {N1: 5}), (newer, {N1: 5})]), {})
        self.assertEqual(('stale', 7), (v.verdict, v.record.revocation_index))
        # the same index with other buckets: cannot happen honestly
        odd = rec(7, 'stale', index=7, buckets=((0, b'\x59' * 32, 7),))
        self.assertEqual('conflict', verdict((newer, {N1: 5}), (odd, {N1: 5})))

    def test_m5_m6_mixed_kinds_by_one_node(self):
        self.assertEqual('stale', verdict((rec(7), {N1: 5}), (rec(7, 'stale'), {N1: 6})))
        self.assertEqual('clean', verdict((rec(7), {N1: 7}), (rec(7, 'stale'), {N1: 6})))
        self.assertEqual('conflict', verdict((rec(7), {N1: 6}), (rec(7, 'stale'), {N1: 6})))  # equal seq

    def test_m7_m8_conflicts(self):
        self.assertEqual('conflict', verdict((rec(7), {N1: 5}), (rec(7, commitment=b'\xab' * 125), {N1: 6})))
        self.assertEqual('conflict', verdict((rec(7, 'stale'), {N1: 6}), (rec(7), {N2: 9})))  # no common node

    def test_m13_never_the_seq_of_another_node(self):
        self.assertEqual('stale', verdict((rec(7), {N1: 5, N2: 9}), (rec(7, 'stale'), {N1: 6})))

    def test_m_no_provenance_at_mixed_kinds(self):
        self.assertEqual('conflict', verdict((rec(7), {}), (rec(7, 'stale'), {N1: 6})))

    def test_m10_m11_m19_gap(self):
        self.assertEqual('gap', verdict((rec(7), {N1: 5}), nostate={N1: 6}))
        self.assertEqual('clean', verdict((rec(7), {N1: 6}), nostate={N1: 6}))
        self.assertEqual('clean', verdict((rec(7), {N1: 7}), nostate={N1: 6}))
        self.assertEqual('gap', verdict((rec(7), {N1: 7}), nostate={N2: 1}))  # rule 6: no provenance of that node


class _Restore(ElectrumTestCase):
    """A — the old phone with a real channel; B — a new wallet of the same words"""
    TEST_ANCHOR_CHANNELS = True

    def wallet(self):
        return wallet_from_text(self, ELECTRUM_WORDS, passphrase='alice')

    @staticmethod
    def stamp(*_a):
        return 1_700_000_123

    def old_phone(self, payments=1):
        a = self.wallet()
        peer = self.create_mock_lnwallet(name='peer')
        peer.config.TEST_LN_OPEN_SRK_CHANNELS = a.config.TEST_LN_OPEN_SRK_CHANNELS
        mine, theirs = create_test_channels(alice_lnwallet=a, bob_lnwallet=peer, random_seed=b'\x61' * 32)
        a._add_channel(mine)
        for i in range(payments):
            self.pay(mine, theirs, i)
        return a, mine, theirs

    @staticmethod
    def pay(mine, theirs, i):
        preimage = bytes([i + 4]) * 32
        a_id, b_id = pay_alice_to_bob(mine, theirs, preimage)
        theirs.settle_htlc(preimage, b_id)
        mine.receive_htlc_settle(preimage, a_id)
        force_state_transition(theirs, mine)

    def pkg(self, a, mine, *records, seq, states_field=True, node=None, legacy=False):
        static = a.create_channel_backup(mine.channel_id).to_bytes()
        return ChannelBackupSourcePackage(records=(static,), seq=seq, node=a.node_keypair.pubkey if node is None else node,
                                          states=tuple(records), states_field=states_field, legacy=legacy)

    def new_phone(self, a, mine, *packages, node_on=False):
        b = self.wallet()
        self.assertEqual(a.node_keypair.pubkey, b.node_keypair.pubkey)  # Electrum words: one node id
        b.import_channel_backup_packages(list(packages))
        cid = mine.channel_id
        cb = b.channel_backups[cid]
        capacity = mine.constraints.capacity
        b._ss_funding = lambda cb_: (capacity, cb_.cb.funding_address, 6)
        b.network.is_connected = lambda: True
        self.broadcast = []

        async def broadcast(tx):
            self.broadcast.append(tx.txid())
        b.network.broadcast_transaction = broadcast
        self.requests = []
        self.node_on = node_on

        async def request(channel_id):
            self.requests.append(channel_id)
            if self.node_on:
                b._ss_note_reach(bytes(cb.node_id))
                return
            raise ChannelBackupPeerUnreachable(bytes(cb.node_id))
        b._request_force_close_from_backup = request
        self.sources = [SavedStateReading('file://a', True, ChannelBackupSource('records', tuple(packages)), False)]
        b.set_saved_state_reread(lambda: list(self.sources))
        b.note_saved_state_source('file://a', 'a.txt')
        return b, cb

    def clean_record(self, mine):
        r = mine.state_backup_record(self.stamp)
        self.assertEqual('clean', r.kind)
        return r


class TestTheImport(_Restore):

    async def test_the_source_package_carries_field_4(self):  # D14: the reader hands states (it dropped them at the base)
        a, mine, _t = self.old_phone()
        r = self.clean_record(mine)
        text = a.export_channel_backup_records([a.create_channel_backup(mine.channel_id).to_bytes()], seq=4,
                                               node=a.node_keypair.pubkey, states=[r.to_bytes()])
        src = a.read_channel_backup_source(text, legacy=False)
        p = src.packages[0]
        self.assertEqual(((r.to_bytes(),), True, False, False), (p.states, p.states_field, p.states_omitted, p.states_unknown))

    async def test_the_import_stores_the_merge(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        e = b._ss_entry(mine.channel_id.hex())
        self.assertEqual(([{'r': r.to_bytes().hex(), 'seen': {a.node_keypair.pubkey.hex(): 7}}], {}),
                         (e['records'], e['nostate']))
        self.assertEqual('clean', saved_state_verdict(e['records'], e['nostate']).verdict)

    async def test_m9_share_is_not_evidence(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        share = ChannelBackupSourcePackage(records=(a.create_channel_backup(mine.channel_id).to_bytes(),), seq=9,
                                           node=a.node_keypair.pubkey, states_field=True, states_omitted=True)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7), share)
        e = b._ss_entry(mine.channel_id.hex())
        self.assertEqual(('clean', {}), (saved_state_verdict(e['records'], e['nostate']).verdict, e['nostate']))

    async def test_m10_m22_gap_only_from_ordered_packages(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        node = a.node_keypair.pubkey.hex()
        no_field = self.pkg(a, mine, seq=9, states_field=False)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7), no_field)
        e = b._ss_entry(mine.channel_id.hex())
        self.assertEqual(({node: 9}, 'gap'), (e['nostate'], saved_state_verdict(e['records'], e['nostate']).verdict))
        # S2: a legacy string and a package without the tail fields give no gap
        legacy = ChannelBackupSourcePackage(records=(a.create_channel_backup(mine.channel_id).to_bytes(),), legacy=True)
        bare = ChannelBackupSourcePackage(records=(a.create_channel_backup(mine.channel_id).to_bytes(),))
        b2, _cb2 = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7), legacy, bare)
        e2 = b2._ss_entry(mine.channel_id.hex())
        self.assertEqual(({}, 'clean'), (e2['nostate'], saved_state_verdict(e2['records'], e2['nostate']).verdict))
        # a package with field 4 that lacks the channel is no gap
        b3, _cb3 = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7), self.pkg(a, mine, seq=9))
        self.assertEqual({}, b3._ss_entry(mine.channel_id.hex())['nostate'])

    async def test_m17_m18_m21_the_rollback_in_every_add_order(self):
        # A: clean K at seq 12 (after a rollback), stale K at seq 11, clean K at seq 10 (an older file) — one device
        a, mine, theirs = self.old_phone()
        clean = self.clean_record(mine)
        stale = ChannelStateRecord.from_bytes(clean.to_bytes())
        stale = ChannelStateRecord(channel_id=stale.channel_id, kind='stale', ctn=stale.ctn, saved_at=stale.saved_at + 5,
                                   remote_multisig=stale.remote_multisig,
                                   remote_delayed_basepoint=stale.remote_delayed_basepoint,
                                   revocation_index=stale.revocation_index, revocation_buckets=stale.revocation_buckets)
        clean2 = ChannelStateRecord(**{**clean.__dict__, 'saved_at': clean.saved_at + 9})
        p10, p11, p12 = (self.pkg(a, mine, clean.to_bytes(), seq=10), self.pkg(a, mine, stale.to_bytes(), seq=11),
                         self.pkg(a, mine, clean2.to_bytes(), seq=12))
        for name, order in (('P1 first', [p12, p11]), ('P2 first', [p11, p12]), ('three files, late', [p10, p11, p12])):
            with self.subTest(name):
                b = self.wallet()
                for p in order:  # one import per file, as the person adds them
                    b.import_channel_backup_packages([p])
                e = b._ss_entry(mine.channel_id.hex())
                self.assertEqual('clean', saved_state_verdict(e['records'], e['nostate']).verdict)

    async def test_m14_b_carries_no_imported_record(self):  # U3: Р9 is out (E3 → BR-299)
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        self.assertEqual('clean', b.check_close_from_saved_state(mine.channel_id).verdict)
        self.assertEqual([], b.wallet_channel_state_records([mine.channel_id], self.stamp))


class TestTheFloor(_Restore):
    """E4′: a removal keeps what the merge had seen; a later import starts from it"""

    def records(self, a, mine):
        clean = self.clean_record(mine)
        stale = ChannelStateRecord(**{**clean.__dict__, 'kind': 'stale', 'commitment': None, 'remote_sig': None})
        return clean, stale

    def remove(self, b, cid):
        b.remove_channel_backup(cid)
        self.assertNotIn(cid.hex(), b.db.get_dict('imported_channel_states'))

    async def test_1_stale_survives_a_delete(self):
        a, mine, _t = self.old_phone()
        clean, stale = self.records(a, mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=10), self.pkg(a, mine, stale.to_bytes(), seq=11))
        self.assertEqual('stale', b.check_close_from_saved_state(mine.channel_id).verdict)
        self.remove(b, mine.channel_id)
        b.import_channel_backup_packages([self.pkg(a, mine, clean.to_bytes(), seq=10)])  # a lagging copy
        self.assertEqual('stale', b.check_close_from_saved_state(mine.channel_id).verdict)

    async def test_2_the_rollback_survives_a_delete(self):
        a, mine, _t = self.old_phone()
        clean, stale = self.records(a, mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=12), self.pkg(a, mine, stale.to_bytes(), seq=11))
        self.assertEqual('clean', b.check_close_from_saved_state(mine.channel_id).verdict)
        self.remove(b, mine.channel_id)
        b.import_channel_backup_packages([self.pkg(a, mine, stale.to_bytes(), seq=11)])
        self.assertEqual('clean', b.check_close_from_saved_state(mine.channel_id).verdict)

    async def test_3_a_gap_and_a_newer_package(self):
        a, mine, _t = self.old_phone()
        clean, _stale = self.records(a, mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=10), self.pkg(a, mine, seq=11, states_field=False))
        self.assertEqual('gap', b.check_close_from_saved_state(mine.channel_id).verdict)
        self.remove(b, mine.channel_id)
        b.import_channel_backup_packages([self.pkg(a, mine, clean.to_bytes(), seq=12)])
        self.assertEqual('clean', b.check_close_from_saved_state(mine.channel_id).verdict)

    async def test_4_a_second_removal_keeps_the_floor(self):
        a, mine, _t = self.old_phone()
        clean, stale = self.records(a, mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=10), self.pkg(a, mine, stale.to_bytes(), seq=11))
        self.remove(b, mine.channel_id)
        floor = dict(b.db.get_dict('imported_channel_floor')[mine.channel_id.hex()])
        b.import_channel_backup_packages([self.pkg(a, mine, clean.to_bytes(), seq=10)])
        self.remove(b, mine.channel_id)
        self.assertEqual(floor, dict(b.db.get_dict('imported_channel_floor')[mine.channel_id.hex()]))

    # --- BR-306 (track state-justice, plan v1 D5): the floor's signed list ---

    def floor(self, b, cid):
        return _plain_db(b.db.get_dict('imported_channel_floor')).get(cid.hex())

    async def test_5_a_signed_list_alone_is_written(self):
        """F-5: an entry with no records and no nostate but a published commitment: the pop writes the floor (the
        change check counts `signed`)"""
        a, mine, _t = self.old_phone()
        b = self.wallet()
        h = mine.channel_id.hex()
        with b.db.lock:
            b.db.get_dict('imported_channel_states')[h] = {
                'records': [], 'nostate': {}, 'published': {'txid': 'ef' * 32, 'state': 'withdrawn', 'reason': 'stale'}}
            b._ss_floor_and_pop_locked(h, b'\x02' * 33)
        self.assertEqual({'records': [], 'nostate': {},
                          'signed': [{'txid': 'ef' * 32, 'reason': 'stale', 'node': '02' * 33}]}, self.floor(b, mine.channel_id))

    async def test_6_an_old_floor_and_junk_items(self):
        """F-6: a floor written by an older build (no `signed`) keeps its records and gains the list; junk items of the
        list are skipped by the reader and dropped by the next write; a non-dict floor reads as nothing"""
        a, mine, _t = self.old_phone()
        clean, stale = self.records(a, mine)
        b = self.wallet()
        h = mine.channel_id.hex()
        old_records = [{'r': clean.to_bytes().hex(), 'seen': {'03' * 33: 4}}]
        with b.db.lock:
            b.db.get_dict('imported_channel_floor')[h] = {'records': old_records, 'nostate': {}}
            b.db.get_dict('imported_channel_states')[h] = {
                'records': [], 'nostate': {}, 'published': {'txid': 'ab' * 32, 'state': 'withdrawn', 'reason': 'final'}}
            b._ss_floor_and_pop_locked(h, b'\x02' * 33)
        got = self.floor(b, mine.channel_id)
        with b.db.lock:
            b.db.get_dict('imported_channel_floor')['cc' * 32] = {'signed': ['x', {'txid': 5}, {'reason': 'stale'}]}
            b.db.get_dict('imported_channel_floor')['dd' * 32] = 'not a floor'
        self.assertEqual(({'records': old_records, 'nostate': {},
                           'signed': [{'txid': 'ab' * 32, 'reason': 'final', 'node': '02' * 33}]},
                          {'cid': h, 'reason': 'final', 'node': '02' * 33}, None),
                         (got, b.saved_state_signed('ab' * 32), b.saved_state_signed('5')))
        with b.db.lock:
            b._ss_note_signed_locked('cc' * 32, {'txid': '11' * 32, 'state': 'sent'}, None)
        self.assertEqual({'signed': [{'txid': '11' * 32, 'reason': None, 'node': None}]},
                         self.floor(b, bytes.fromhex('cc' * 32)))

    async def test_7_a_leftover_publish_goes_to_the_floor(self):
        """C-T6 (W2): a fresh import over an entry an older build left with a published commitment — its txid is kept
        in the floor (with the channel's node) before the publish is dropped"""
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b = self.wallet()
        h = mine.channel_id.hex()
        with b.db.lock:
            b.db.get_dict('imported_channel_states')[h] = {
                'records': [{'r': r.to_bytes().hex(), 'seen': {}}], 'nostate': {}, 'choice': None,
                'published': {'txid': 'cd' * 32, 'raw': '00', 'state': 'withdrawn', 'reason': 'reachable'}}
        b.import_channel_backup_packages([self.pkg(a, mine, r.to_bytes(), seq=7)])
        node = bytes(b.channel_backups[mine.channel_id].node_id).hex()
        self.assertEqual((None, [{'txid': 'cd' * 32, 'reason': 'reachable', 'node': node}]),
                         (b._ss_entry(h)['published'], self.floor(b, mine.channel_id)['signed']))

    async def test_8_a_reason_fills_a_none_and_nothing_is_removed(self):
        """the merge by txid: a later item with a reason fills a None; a later item without one keeps the reason; an
        item of another txid is added, never one removed"""
        merged = LNWallet._ss_signed_merged(
            [{'txid': 'bb' * 32, 'reason': None, 'node': None}, {'txid': 'aa' * 32, 'reason': 'stale', 'node': '02'}],
            {'txid': 'bb' * 32, 'reason': 'closed', 'node': '03'})
        again = LNWallet._ss_signed_merged(merged, {'txid': 'aa' * 32, 'reason': None, 'node': None})
        self.assertEqual([{'txid': 'aa' * 32, 'reason': 'stale', 'node': '02'},
                          {'txid': 'bb' * 32, 'reason': 'closed', 'node': '03'}], again)

    async def test_m23_proof_survives_a_delete(self):  # V24 (F5)
        a, mine, _t = self.old_phone()
        clean, _stale = self.records(a, mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=10))
        b.db.get_dict('imported_channel_proofs')[mine.channel_id.hex()] = {'ts': 1, 'nrn': 9, 'ctn': clean.ctn}
        self.remove(b, mine.channel_id)
        b.import_channel_backup_packages([self.pkg(a, mine, clean.to_bytes(), seq=10)])
        self.assertEqual('proven', b.check_close_from_saved_state(mine.channel_id).refusal)


class TestTheCommitment(_Restore):

    async def test_e1_the_built_tx_is_the_old_phones_force_close(self):
        a, mine, _t = self.old_phone(payments=2)
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        tx, to_local = b._ss_build(cb, r)
        signed = b._ss_sign(cb, r, tx)
        expected = mine.force_close_tx()
        self.assertEqual(expected.serialize(), signed.serialize())
        # to_local: the output of A's own commitment that pays A after the delay — counted from A's balance
        self.assertIn(to_local, [o.value for o in expected.outputs()])

    async def test_o9_breaks(self):
        a, mine, _t = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        sig = bytearray(r.remote_sig)
        sig[5] ^= 1
        breaks = {
            'a signature byte': ChannelStateRecord(**{**r.__dict__, 'remote_sig': bytes(sig)}),
            'the remote multisig': ChannelStateRecord(**{**r.__dict__, 'remote_multisig': bytes([2]) + b'\x44' * 32}),
            'another channel': ChannelStateRecord(**{**r.__dict__, 'channel_id': b'\x09' * 32}),
            'the ctn field': ChannelStateRecord(**{**r.__dict__, 'ctn': r.ctn + 1}),
        }
        for name, bad in breaks.items():
            with self.subTest(name):
                with self.assertRaises(Exception) as ctx:
                    b._ss_build(cb, bad)
                self.assertEqual('broken', getattr(ctx.exception, 'refusal', None))
        with self.subTest('the funding address'):
            b._ss_funding = lambda cb_: (mine.constraints.capacity, 'bcrt1qxyz', 6)
            with self.assertRaises(Exception) as ctx:
                b._ss_build(cb, r)
            self.assertEqual('broken', getattr(ctx.exception, 'refusal', None))


class TestTheOneFunction(_Restore):

    async def ready(self, **kw):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7), **kw)
        return a, mine, b, cb

    async def test_s1_the_node_off_now(self):  # acceptance 1 in a cell
        a, mine, b, cb = await self.ready()
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual((True, 'sent', None), (out.published, out.state, out.refusal))
        self.assertEqual([mine.force_close_tx().txid()], self.broadcast)
        self.assertEqual(1, len(self.requests))  # the fresh attempt
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('sent', out.txid, 1), (pub['state'], pub['txid'], pub['tries']))
        self.assertFalse(cb.can_be_deleted())  # M7 (V25)
        again = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')  # О14 (Д19)
        self.assertEqual(('published', 1), (again.refusal, len(self.broadcast)))

    async def test_s2_the_node_on(self):  # acceptance 2 in a cell: never while reachable
        a, mine, b, cb = await self.ready(node_on=True)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('reachable', [], None), (out.refusal, self.broadcast, b.wallet.adb.db.get_transaction(mine.force_close_tx().txid())))

    async def test_v3_a_live_peer(self):
        a, mine, b, cb = await self.ready()
        peer = mock.Mock()
        peer.is_initialized.return_value = True
        with mock.patch.object(b.lnpeermgr, 'get_peer_by_pubkey', lambda node: peer if node == cb.node_id else None):
            out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('reachable', []), (out.refusal, self.broadcast))

    async def test_v18b_v28_a_reach_by_another_path(self):
        a, mine, b, cb = await self.ready()
        node = bytes(cb.node_id)

        async def request(channel_id):  # another path reaches the node while this attempt fails before the handshake
            self.requests.append(channel_id)
            b._ss_note_reach(node)
            raise ChannelBackupPeerUnreachable(node)
        b._request_force_close_from_backup = request
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('reachable', [], None), (out.refusal, self.broadcast, b._ss_entry(mine.channel_id.hex())['published']))
        # R7: a reach just before the run, the attempt then refused at TCP
        b2_a, b2_mine, b2, cb2 = await self.ready()
        b2._ss_note_reach(bytes(cb2.node_id))
        out2 = await b2.close_channel_from_saved_state(b2_mine.channel_id, trigger='person')
        self.assertEqual(('reachable', []), (out2.refusal, self.broadcast))
        # across a restart: the stored last_ok_ts; one in the future is clamped to now (S4)
        b3_a, b3_mine, b3, cb3 = await self.ready()
        h = b3_mine.channel_id.hex()
        b3._ss_update(h, lambda e: e.__setitem__('last_ok_ts', int(time.time()) + 365 * 86400))
        out3 = await b3.close_channel_from_saved_state(b3_mine.channel_id, trigger='person')
        self.assertEqual('reachable', out3.refusal)
        self.assertLessEqual(b3._ss_entry(h)['last_ok_ts'], int(time.time()))
        b3._ss_update(h, lambda e: e.__setitem__('last_ok_ts', int(time.time()) - b3.SAVED_STATE_REACH_WINDOW - 1))
        self.assertFalse(b3._ss_reached_recently(bytes(cb3.node_id)))

    async def test_v5_our_network(self):
        cases = {
            'no server': lambda b: setattr(b.network, 'is_connected', lambda: False),
            'a stale tip': lambda b: setattr(b.network.blockchain(), 'is_tip_stale', lambda: True),
            'the history not up to date': lambda b: setattr(b.wallet, 'is_up_to_date', lambda: False),
            'the app away': lambda b: setattr(b.lnpeermgr, 'paused', True),
        }
        for name, cut in cases.items():
            with self.subTest(name):
                a, mine, b, cb = await self.ready()
                cut(b)
                out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
                self.assertEqual(('our_network', [], []), (out.refusal, self.broadcast, self.requests))
        with self.subTest('dropped DURING the attempt'):  # V5b (F14)
            a, mine, b, cb = await self.ready()

            async def request(channel_id):
                self.requests.append(channel_id)
                b.network.is_connected = lambda: False
                raise ChannelBackupPeerUnreachable(bytes(cb.node_id))
            b._request_force_close_from_backup = request
            out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
            e = b._ss_entry(mine.channel_id.hex())
            self.assertEqual(('our_network', [], None, None), (out.refusal, self.broadcast, e['last_fail_ts'], e['published']))

    async def test_verdicts_refuse(self):  # О5-О8, О11, О15, О12
        a, mine, theirs = self.old_phone()
        clean = self.clean_record(mine)
        stale = ChannelStateRecord(**{**clean.__dict__, 'kind': 'stale', 'commitment': None, 'remote_sig': None})
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=7), self.pkg(a, mine, stale.to_bytes(), seq=8))
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('stale', []), (out.refusal, self.broadcast))
        for name, sources, expected in (('no source', None, 'no_source'),
                                        ('a source that does not read', [SavedStateReading('file://a', False)], 'unread'),
                                        ('only places', [SavedStateReading('file://p', True, ChannelBackupSource('records', ()), True)], 'no_source')):
            with self.subTest(name):
                a2, mine2, b2, cb2 = await self.ready()
                if sources is None:
                    b2.set_saved_state_reread(None)
                else:
                    self.sources[:] = sources
                out = await b2.close_channel_from_saved_state(mine2.channel_id, trigger='person')
                self.assertEqual((expected, []), (out.refusal, self.broadcast))
        with self.subTest('a place that carries the channel (V11, fix1 row A F6)'):  # the wallet's own places never satisfy О15
            a2, mine2, b2, cb2 = await self.ready()
            place = ChannelBackupSource('records', (self.pkg(a2, mine2, self.clean_record(mine2).to_bytes(), seq=7),))
            self.sources[:] = [SavedStateReading('file://p', True, place, True)]
            out = await b2.close_channel_from_saved_state(mine2.channel_id, trigger='person')
            self.assertEqual(('no_source', []), (out.refusal, self.broadcast))
        with self.subTest('a good source without the channel (F10)'):
            a2, mine2, b2, cb2 = await self.ready()
            other = ChannelBackupSourcePackage(records=(), seq=3, node=a2.node_keypair.pubkey)
            self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource('records', (other,)), False)]
            out = await b2.close_channel_from_saved_state(mine2.channel_id, trigger='person')
            self.assertEqual(('no_source', []), (out.refusal, self.broadcast))
        with self.subTest('proven'):
            a2, mine2, b2, cb2 = await self.ready()
            b2.db.get_dict('imported_channel_proofs')[mine2.channel_id.hex()] = {'ts': 1, 'nrn': 3, 'ctn': 1}
            out = await b2.close_channel_from_saved_state(mine2.channel_id, trigger='person')
            self.assertEqual(('proven', []), (out.refusal, self.broadcast))

    async def test_v8_a_newer_record_at_the_reread(self):
        a, mine, theirs = self.old_phone()
        old = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, old.to_bytes(), seq=7))
        self.pay(mine, theirs, 5)
        newer = self.clean_record(mine)
        self.assertEqual(old.ctn + 2, newer.ctn)  # one payment: two commitment steps (counted, not computed)
        self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource('records', (self.pkg(a, mine, newer.to_bytes(), seq=8),)), False)]
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(([mine.force_close_tx().txid()], 'sent'), (self.broadcast, out.state))  # the person: the newest

    async def test_v16_the_nodes_own_close(self):
        a, mine, b, cb = await self.ready()
        real = b.wallet.adb.get_spender

        async def request(channel_id):  # the node closes while we attempt
            self.requests.append(channel_id)
            b.wallet.adb.get_spender = lambda outpoint: 'ab' * 32
            raise ChannelBackupPeerUnreachable(bytes(cb.node_id))
        b._request_force_close_from_backup = request
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('closed', [], None), (out.refusal, self.broadcast, b._ss_entry(mine.channel_id.hex())['published']))
        b.wallet.adb.get_spender = real

    async def test_v16b_between_sign_and_broadcast(self):
        a, mine, b, cb = await self.ready()
        real = b._ss_broadcast

        async def late_close(cb_, tx, count0, end):
            b.wallet.adb.get_spender = lambda outpoint: 'ab' * 32
            return await real(cb_, tx, count0, end)
        b._ss_broadcast = late_close
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('closed', 'withdrawn', []), (out.refusal, pub['state'], self.broadcast))
        self.assertIsNone(b.wallet.adb.db.get_transaction(pub['txid']))
        self.assertTrue(cb.can_be_deleted())

    async def test_v6b_a_freeze_between_sign_and_broadcast(self):
        a, mine, b, cb = await self.ready()
        real = b._ss_broadcast

        async def frozen(cb_, tx, count0, end):
            return await real(cb_, tx, count0, end - b.SAVED_STATE_ATTEMPT_FRESH - 1)
        b._ss_broadcast = frozen
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('attempt_old', 'signed', []), (out.refusal, out.state, self.broadcast))
        b._ss_broadcast = real
        retry = await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')  # with a fresh attempt
        self.assertEqual(('sent', [mine.force_close_tx().txid()], 2), (retry.state, self.broadcast, len(self.requests)))

    async def test_upstream490_c8_a_commitment_the_interpreter_cannot_verify_is_sent_without_a_local_copy(self):
        """upstream-490 D5 (C8): upstream 4.9.0's script interpreter (#11115) may refuse to store the commitment (step
        11 of the close from the saved state): it is broadcast as an unrelated one is, no local copy kept. Expected by
        hand: state 'sent', the commitment's txid broadcast once, nothing stored"""
        from electrum.util import UnverifiableTxSignature
        a, mine, b, cb = await self.ready()

        def refuse(tx, **kw):
            raise UnverifiableTxSignature()
        b.wallet.adb.add_transaction = refuse
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        txid = mine.force_close_tx().txid()
        self.assertEqual(('sent', None, [txid], None),
                         (out.state, out.refusal, self.broadcast, b.wallet.adb.db.get_transaction(txid)))

    async def test_v14_v13_not_accepted_then_the_node_answers(self):  # Б1
        a, mine, b, cb = await self.ready()
        adb = b.wallet.adb
        real_add = adb.add_transaction
        adb.add_transaction = lambda tx, **kw: real_add(tx, allow_unrelated=True)  # B has no history in a cell
        seen = []

        async def refuse(tx):
            seen.append(adb.db.get_transaction(tx.txid()) is not None)  # added right before the broadcast
            raise RuntimeError('the server said no')
        b.network.broadcast_transaction = refuse
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        txid = mine.force_close_tx().txid()
        self.assertEqual(('not_accepted', txid, [True]), (out.state, out.txid, seen))
        self.assertIsNone(b.wallet.adb.db.get_transaction(txid))  # V14: no local commitment between tries
        self.node_on = True
        retry = await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')
        self.assertEqual(('reachable', 'withdrawn'), (retry.refusal, b._ss_entry(mine.channel_id.hex())['published']['state']))
        self.assertIsNone(b.wallet.adb.db.get_transaction(txid))

    async def test_v17_a_kill_after_signing(self):
        a, mine, b, cb = await self.ready()
        real = b._ss_broadcast

        async def killed(*a_):
            raise asyncio.CancelledError()
        b._ss_broadcast = killed
        with self.assertRaises(asyncio.CancelledError):
            await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('signed', mine.force_close_tx().txid()), (pub['state'], pub['txid']))
        b._ss_broadcast = real
        signs = []
        b._ss_sign = lambda *a_: signs.append(1)
        await b.restore_tick(reason='load')
        self.assertEqual(([mine.force_close_tx().txid()], []), (self.broadcast, signs))  # no second signature


class TestTheDeadline(_Restore):

    async def ready(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        return a, mine, b, cb

    async def test_due_not_due_clock_back(self):
        a, mine, b, cb = await self.ready()
        t0 = 1_800_000_000
        self.assertIsNone(b.set_saved_state_choice(mine.channel_id, '1d', now=t0))
        for name, now, expected in (('not due', t0 + 86399, 'not_due'), ('the clock before the choice', t0 - 1, 'not_due')):
            with self.subTest(name):
                out = await b.close_channel_from_saved_state(mine.channel_id, trigger='deadline', now=now)
                self.assertEqual((expected, []), (out.refusal, self.broadcast))
        self.assertEqual('earlier', b.set_saved_state_choice(mine.channel_id, '1d', now=t0 - 10))
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='deadline', now=t0 + 86400)
        self.assertEqual(('sent', [mine.force_close_tx().txid()]), (out.state, self.broadcast))
        self.assertIsNone(b._ss_entry(mine.channel_id.hex())['choice'])  # consumed

    async def test_cancel(self):
        a, mine, b, cb = await self.ready()
        b.set_saved_state_choice(mine.channel_id, '7d', now=1_800_000_000)
        b.cancel_saved_state_choice(mine.channel_id)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='deadline', now=1_900_000_000)
        self.assertEqual(('no_choice', []), (out.refusal, self.broadcast))

    async def test_the_node_back_before_the_deadline(self):  # acceptance 3, variant
        a, mine, b, cb = await self.ready()
        b.set_saved_state_choice(mine.channel_id, '1d', now=time.time())
        self.node_on = True
        await b.restore_tick(reason='load')
        e = b._ss_entry(mine.channel_id.hex())
        self.assertEqual((None, None, False, []), (e['choice'], e['published'], e['request_pending'], self.broadcast))
        self.assertGreaterEqual(len(self.requests), 1)

    async def test_s4_stale_at_the_deadline_stays_due(self):  # acceptance 4
        a, mine, theirs = self.old_phone()
        clean = self.clean_record(mine)
        stale = ChannelStateRecord(**{**clean.__dict__, 'kind': 'stale', 'commitment': None, 'remote_sig': None})
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=7))
        self.assertIsNone(b.set_saved_state_choice(mine.channel_id, '1d', now=1_800_000_000))
        self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource('records', (self.pkg(a, mine, stale.to_bytes(), seq=8),)), False)]
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='deadline', now=1_800_100_000)
        self.assertEqual(('stale', []), (out.refusal, self.broadcast))
        self.assertIsNotNone(b._ss_entry(mine.channel_id.hex())['choice'])  # still due

    async def test_v27_a_reach_through_another_channel_queues_its_request(self):  # R2
        a, mine, b, cb = await self.ready()
        b.set_saved_state_choice(mine.channel_id, '1d', now=time.time())
        b._ss_note_reach(bytes(cb.node_id))  # another channel's request reached the node
        e = b._ss_entry(mine.channel_id.hex())
        self.assertEqual((None, True), (e['choice'], e['request_pending']))
        self.node_on = True
        await b.restore_tick(reason='timer', bypass=True)
        e = b._ss_entry(mine.channel_id.hex())
        self.assertEqual((False, [mine.channel_id]), (e['request_pending'], self.requests[-1:]))
        self.assertIsNotNone(e['requested_ts'])

    async def test_inert_without_a_choice(self):  # acceptance 10
        a, mine, b, cb = await self.ready()
        await b._ss_load_tick()
        await b.restore_tick(reason='load')
        await b.restore_resume()
        self.assertEqual(([], []), (self.requests, self.broadcast))


class TestTheRequestStamps(_Restore):  # Б5 (D12)

    async def test_the_backup_branch_and_the_cli_branch(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        with self.assertRaises(ChannelBackupPeerUnreachable):
            await b.request_force_close(mine.channel_id)
        self.assertIsNotNone(b._ss_entry(mine.channel_id.hex())['requested_ts'])
        b2, cb2 = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        peer = mock.Mock()

        async def rfc(cid):
            return None
        peer.request_force_close = rfc

        async def add_peer(connect_str):
            return peer
        with mock.patch.object(b2.lnpeermgr, 'add_peer', add_peer):
            await b2.request_force_close(mine.channel_id, connect_str='02' + '11' * 32 + '@127.0.0.1:9735')
        e = b2._ss_entry(mine.channel_id.hex())
        self.assertEqual((True, []), (e['requested_ts'] is not None, self.requests))  # the CLI branch skips the backup fn


class TestTheRecorder(_Restore):  # V26: a REAL Peer in backup mode, fed encoded messages

    async def test_channel_reestablish_is_recorded_and_the_rest_dropped(self):
        from electrum.lnpeer import Peer
        from electrum.lnmsg import encode_msg
        from .lnhelpers import PutIntoOthersQueueTransport
        b = self.wallet()
        node = bytes([2]) + b'\x33' * 32
        peer = Peer(b, node, PutIntoOthersQueueTransport(b.node_keypair, 't'), is_channel_backup=True)
        got = []
        b.note_backup_reestablish = lambda *args: got.append(args)
        with mock.patch.object(Peer, 'on_ping', side_effect=AssertionError('ping processed')):
            await peer._process_message(encode_msg('ping', num_pong_bytes=4, byteslen=0, ignored=b''))
        await peer._process_message(encode_msg(
            'channel_reestablish', channel_id=CID, next_commitment_number=12, next_revocation_number=11,
            your_last_per_commitment_secret=b'\x5a' * 32, my_current_per_commitment_point=bytes([2]) + b'\x01' * 32))
        self.assertEqual([(node, CID, 11, b'\x5a' * 32)], got)

    async def test_v15_the_proof(self):
        a, mine, theirs = self.old_phone(payments=2)
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        node, cid = bytes(cb.node_id), mine.channel_id
        for name, nrn, secret in (('nrn 0', 0, b'\x00' * 32), ('not past the copy', r.ctn, mine.keys.per_commitment_secret(r.ctn - 1)),
                                  ('a wrong secret', r.ctn + 1, b'\x5a' * 32)):
            with self.subTest(name):
                b.note_backup_reestablish(node, cid, nrn, secret)
                b._ss_check_proof(node, cid)
                self.assertNotIn(cid.hex(), b.db.get_dict('imported_channel_proofs'))
        b.note_backup_reestablish(node, cid, r.ctn + 1, mine.keys.per_commitment_secret(r.ctn))  # our real secret
        b._ss_check_proof(node, cid)
        self.assertEqual(r.ctn + 1, b.db.get_dict('imported_channel_proofs')[cid.hex()]['nrn'])
        out = await b.close_channel_from_saved_state(cid, trigger='person')
        self.assertEqual(('proven', []), (out.refusal, self.broadcast))


class TestTheHandshake(_Restore):  # V19, V19b

    async def test_a_handshake_then_a_close_is_a_reach(self):
        from electrum import lnworker as lnworker_module
        from .test_channel_backup_restore import _Transport
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b = self.wallet()
        b.import_channel_backup_packages([self.pkg(a, mine, r.to_bytes(), seq=7)])
        cb = b.channel_backups[mine.channel_id]

        class _Db:  # the map knows one address of the node; the static record of a cell has none
            def get_node_addresses(self, node_id):
                return [('198.51.100.7', 9735, 0)]

        class _Peer:
            _sent_init = False

            def __init__(self, lnworker, node_id, transport, is_channel_backup):
                self.transport = transport

            async def _message_loop(self):
                self._sent_init = True
                raise ConnectionResetError('the node closed the duplicate')

            async def request_force_close(self, cid):
                await asyncio.sleep(10)
        with mock.patch.object(lnworker_module, 'Peer', _Peer), mock.patch.object(lnworker_module, 'LNTransport', _Transport), \
                mock.patch.object(lnworker_module.ESocksProxy, 'from_network_settings', lambda network: None), \
                mock.patch.object(b, 'uses_trampoline', lambda: False), \
                mock.patch.object(b.network, 'channel_db', _Db()):
            with self.assertRaises(ChannelBackupPeerUnreachable) as ctx:
                await b._request_force_close_from_backup(mine.channel_id)
        self.assertTrue(ctx.exception.handshake)
        self.assertEqual(1, b._ss_reach_count(bytes(cb.node_id)))


class TestTheDriverAndTheMap(_Restore):

    async def ready(self, **kw):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7), **kw)
        return a, mine, theirs, b, cb

    async def test_v20_the_map_not_loaded(self):  # F4
        a, mine, theirs, b, cb = await self.ready()
        b.SAVED_STATE_MAP_WAIT = 0.2
        b.uses_trampoline = lambda: False
        b.network.channel_db.data_loaded.clear()
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('map_not_loaded', [], []), (out.refusal, self.requests, self.broadcast))

    async def test_v21_the_resume_waits_for_the_peers(self):  # F7, R5
        a, mine, theirs, b, cb = await self.ready()
        b.set_saved_state_choice(mine.channel_id, '1d', now=time.time() - 2 * 86400)  # due
        b.lnpeermgr.paused = True

        async def unpause():
            await asyncio.sleep(1.0)
            b.lnpeermgr.paused = False
        await asyncio.gather(b.restore_resume(), unpause())
        self.assertEqual([mine.force_close_tx().txid()], self.broadcast)

    async def test_v22_every_field_survives_a_reload(self):  # F11
        a, mine, theirs, b, cb = await self.ready()
        b.set_saved_state_choice(mine.channel_id, '7d', now=1_800_000_000)
        with b.db.lock:
            b.db.get_dict('imported_channel_proofs')['ab' * 32] = {'ts': 1, 'nrn': 2, 'ctn': 1}
        b._ss_update(mine.channel_id.hex(), lambda e: e.__setitem__('last_ok_ts', 1_700_000_001))
        from electrum.wallet_db import WalletDB
        fresh = WalletDB(b.db.dump(), storage=None, upgrade=True)
        for key in ('imported_channel_states', 'imported_channel_proofs', 'imported_channel_sources'):
            with self.subTest(key):
                self.assertEqual(_plain_db(b.db.get_dict(key)), _plain_db(fresh.get_dict(key)))
        e = _plain_db(fresh.get_dict('imported_channel_states'))[mine.channel_id.hex()]
        self.assertEqual(('7d', 1_800_000_000 + 7 * 86400, 1_700_000_001),
                         (e['choice']['kind'], e['choice']['deadline_ts'], e['last_ok_ts']))

    async def test_v25b_a_channel_event_per_published_transition(self):  # R10
        a, mine, theirs, b, cb = await self.ready()
        events = []

        def on_channel(wallet, chan):
            if chan is cb:
                events.append((b._ss_entry(mine.channel_id.hex())['published'] or {}).get('state'))
        util.register_callback(on_channel, ['channel'])
        self.addCleanup(util.unregister_callback, on_channel)
        await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        await asyncio.sleep(0.1)
        self.assertEqual(2, len(events))  # signed, then sent: one event each (read after both, so both say «sent»)

    async def test_v29_the_cli_add_peer_is_not_a_reach(self):  # R3
        a, mine, theirs, b, cb = await self.ready()
        b.set_saved_state_choice(mine.channel_id, '1d', now=time.time())
        peer = mock.Mock()

        async def never(cid):
            raise asyncio.TimeoutError()
        peer.request_force_close = never

        async def add_peer(connect_str):
            return peer  # returned before any handshake
        with mock.patch.object(b.lnpeermgr, 'add_peer', add_peer):
            with self.assertRaises(asyncio.TimeoutError):
                await b.request_force_close(mine.channel_id, connect_str='02' + '11' * 32 + '@127.0.0.1:9735')
        self.assertEqual((0, '1d'), (b._ss_reach_count(bytes(cb.node_id)), b._ss_entry(mine.channel_id.hex())['choice']['kind']))

    async def test_v31_init_on_any_peer_is_a_reach(self):  # S6: the hook before the transport branch, gossip included
        from electrum.lnworker import LNPeerManager
        a, mine, theirs, b, cb = await self.ready()
        node = bytes(cb.node_id)
        responder = mock.Mock(pubkey=node, transport=object(), channels={})  # not an LNTransport (an incoming peer)
        for name, mgr in (('this wallet', b.lnpeermgr), ('a gossip manager', mock.Mock(logger=b.logger))):
            with self.subTest(name):
                before = b._ss_reach_count(node)
                LNPeerManager.on_peer_successfully_established(mgr, responder)
                await asyncio.sleep(0.05)
                self.assertEqual(before + 1, b._ss_reach_count(node))

    async def test_v30_no_request_loop(self):  # S5
        a, mine, theirs, b, cb = await self.ready()
        b.set_saved_state_choice(mine.channel_id, '1d', now=time.time())
        node = bytes(cb.node_id)

        async def handshake_only(channel_id):  # every request: a handshake, then nothing
            self.requests.append(channel_id)
            b._ss_note_reach(node)
            raise ChannelBackupPeerUnreachable(node, handshake=True)
        b._request_force_close_from_backup = handshake_only

        async def no_sleep(_s):
            return None
        b._ss_sleep = no_sleep
        b._ss_note_reach(node)  # clears the choice: one bypass tick
        for _i in range(10):
            await asyncio.sleep(0.05)
            await b.restore_tick(reason='timer', bypass=True)
        await asyncio.sleep(0.1)
        self.assertEqual(3, len(self.requests))  # plan v4 S5: at most 3 (d) tries, then the ordinary gap

    async def test_v33_a_silent_node_is_bounded(self):  # S9
        from electrum import lnworker as lnworker_module
        from .test_channel_backup_restore import _Transport
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b = self.wallet()
        b.import_channel_backup_packages([self.pkg(a, mine, r.to_bytes(), seq=7)])
        b._ss_attempt_bound = lambda: 0.3

        class _Db:
            def get_node_addresses(self, node_id):
                return [('198.51.100.7', 9735, 0)]

        class _Peer:
            _sent_init = False

            def __init__(self, lnworker, node_id, transport, is_channel_backup):
                self.transport = transport

            async def _message_loop(self):
                self._sent_init = True
                await asyncio.sleep(3600)

            async def request_force_close(self, cid):
                await asyncio.sleep(3600)  # init never comes
        with mock.patch.object(lnworker_module, 'Peer', _Peer), mock.patch.object(lnworker_module, 'LNTransport', _Transport), \
                mock.patch.object(lnworker_module.ESocksProxy, 'from_network_settings', lambda network: None), \
                mock.patch.object(b, 'uses_trampoline', lambda: False), mock.patch.object(b.network, 'channel_db', _Db()):
            with self.assertRaises(ChannelBackupPeerUnreachable) as ctx:
                await util.wait_for2(b._request_force_close_from_backup(mine.channel_id), 5)
        self.assertEqual(True, ctx.exception.handshake)

    async def test_d5_the_deadline_takes_a_newer_clean_from_before_the_choice(self):
        a, mine, theirs = self.old_phone()
        old = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, old.to_bytes(), seq=7))
        self.pay(mine, theirs, 5)
        newer = self.clean_record(mine)  # saved_at = 1_700_000_123 (the stamp): before the choice below
        b.set_saved_state_choice(mine.channel_id, '1d', now=1_800_000_000)
        self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource('records', (self.pkg(a, mine, newer.to_bytes(), seq=8),)), False)]
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='deadline', now=1_800_086_400)
        self.assertEqual(('sent', [mine.force_close_tx().txid()]), (out.state, self.broadcast))
        # written AFTER the choice → О13, the choice stays due
        b2, cb2 = self.new_phone(a, mine, self.pkg(a, mine, old.to_bytes(), seq=7))
        b2.set_saved_state_choice(mine.channel_id, '1d', now=1_600_000_000)
        self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource('records', (self.pkg(a, mine, newer.to_bytes(), seq=8),)), False)]
        out2 = await b2.close_channel_from_saved_state(mine.channel_id, trigger='deadline', now=1_600_086_400)
        self.assertEqual(('newer', []), (out2.refusal, self.broadcast))
        self.assertIsNotNone(b2._ss_entry(mine.channel_id.hex())['choice'])

    async def test_in_progress_on_one_node(self):
        a, mine, theirs, b, cb = await self.ready()
        gate = asyncio.Event()

        async def slow(channel_id):
            self.requests.append(channel_id)
            await gate.wait()
            raise ChannelBackupPeerUnreachable(bytes(cb.node_id))
        b._request_force_close_from_backup = slow
        first = asyncio.ensure_future(b.close_channel_from_saved_state(mine.channel_id, trigger='person'))
        await asyncio.sleep(0.1)
        second = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        gate.set()
        await first
        self.assertEqual(('in_progress', 1), (second.refusal, len(self.broadcast)))

    async def test_v12b_an_import_from_another_thread_during_the_reread(self):  # F13
        a, mine, theirs = self.old_phone()
        old = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, old.to_bytes(), seq=7))
        self.pay(mine, theirs, 5)
        newer = self.clean_record(mine)
        read, go = threading.Event(), threading.Event()

        def provider():  # the re-read has read its files; an import lands from another thread before it writes
            readings = list(self.sources)
            read.set()
            go.wait(5)
            return readings
        b.set_saved_state_reread(provider)

        def importer():
            read.wait(5)
            b.import_channel_backup_packages([self.pkg(a, mine, newer.to_bytes(), seq=9)])
            go.set()
        t = threading.Thread(target=importer)
        t.start()
        await b._ss_reread(mine.channel_id)
        t.join(5)
        top = b._ss_entry(mine.channel_id.hex())['records']
        self.assertEqual([newer.ctn], [ChannelStateRecord.from_bytes(bytes.fromhex(e['r'])).ctn for e in top])


def _plain_db(d):
    from electrum.lnworker import _plain
    return _plain(d)


class TestTheLoadTick(_Restore):  # edit E6

    async def due(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        b.set_saved_state_choice(mine.channel_id, '1d', now=time.time() - 2 * 86400)
        provider = b._ss_provider
        b.set_saved_state_reread(None)
        return mine, b, provider

    async def test_e6_1_the_provider_after_the_load(self):  # acceptance 3: published at the first start
        mine, b, provider = await self.due()
        tick = asyncio.ensure_future(b._ss_load_tick())
        await asyncio.sleep(0.7)
        self.assertEqual([], self.broadcast)
        b.set_saved_state_reread(provider)  # the GUI's on_wallet_loaded, after load_wallet returned
        await util.wait_for2(tick, 10)
        self.assertEqual([mine.force_close_tx().txid()], self.broadcast)

    async def test_e6_2_no_provider_ever(self):
        mine, b, provider = await self.due()
        b.SAVED_STATE_PROVIDER_WAIT = 0.5
        await util.wait_for2(b._ss_load_tick(), 10)
        e = b._ss_entry(mine.channel_id.hex())
        self.assertEqual(([], 'no_source', None, False), (self.broadcast, e['auto']['refusal'], e['published'],
                                                          mine.channel_id in b._ss_last_tick))
        self.assertEqual([], self.requests)  # decided before any attempt to the node

    async def test_e6_3_a_resume_after_a_no_source_tick(self):
        mine, b, provider = await self.due()
        b.SAVED_STATE_PROVIDER_WAIT = 0.5
        await util.wait_for2(b._ss_load_tick(), 10)
        b.set_saved_state_reread(provider)
        await b.restore_resume()  # within the 240 s gap
        self.assertEqual([mine.force_close_tx().txid()], self.broadcast)



# --- fix round 1 (.track/fix1.md, 30.11.2026): the cells the two reviews asked for, each class named by its fix1 row ---

class _Map:
    """the gossip map of a cell: it knows the node's addresses (a cell's static record has none) and is loaded"""

    def __init__(self, *addresses):
        self.addresses = list(addresses) or [('198.51.100.7', 9735, 0)]
        self.data_loaded = asyncio.Event()
        self.data_loaded.set()

    def get_node_addresses(self, node_id):
        return list(self.addresses)


def _hanging_up_node(log, *, answer=None, hang_up_after=0.2):
    """the node as the stand recorded it (stand-4/Dp/peer-daemon-Dp.log, lens 1.9): `init`, it takes our close request,
    force-closes («we are ahead of remote! trying to force-close») and drops the connection — our read then raises
    LightningPeerConnectionClosed (lntransport.py). `answer`: (next_revocation_number, secret) it sends first as its own
    channel_reestablish, as a node that proves our copy revoked does (D11)"""
    class _Peer:
        _sent_init = False

        def __init__(self, lnworker, node_id, transport, is_channel_backup):
            self.lnworker, self.node_id, self.transport = lnworker, node_id, transport
            self.delivered = asyncio.Event()

        async def _message_loop(self):
            self._sent_init = True
            await self.delivered.wait()
            if answer is not None:
                await asyncio.sleep(0.1)
                self.lnworker.note_backup_reestablish(self.node_id, log[-1], *answer)
            await asyncio.sleep(hang_up_after)
            raise LightningPeerConnectionClosed()

        async def request_force_close(self, cid):
            log.append(cid)
            self.delivered.set()  # both messages written: the request is delivered
    return _Peer


class _RealRequest(_Restore):
    """the real backup request (_request_force_close_from_backup) instead of the harness's stub, over a mock transport
    and a scripted node"""

    def real_request(self, b, peer_class, db=None):
        from electrum import lnworker as lnworker_module
        from .test_channel_backup_restore import _Transport
        if '_request_force_close_from_backup' in vars(b):
            del b._request_force_close_from_backup  # the harness's stub goes: the code of the product runs
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(lnworker_module, 'Peer', peer_class))
        stack.enter_context(mock.patch.object(lnworker_module, 'LNTransport', _Transport))
        stack.enter_context(mock.patch.object(lnworker_module.ESocksProxy, 'from_network_settings', lambda network: None))
        stack.enter_context(mock.patch.object(b, 'uses_trampoline', lambda: False))
        stack.enter_context(mock.patch.object(b.network, 'channel_db', db or _Map()))
        return stack


class TestFix1TheDeliveredRequest(_RealRequest):
    """fix1 row A F1 = B F-B1 (+ A F6 V23): a request the node took is never reported «could not be reached» — also when
    the channel carries a stored state record (the proof wait), and when the node hangs up as it force-closes"""

    async def _p1(self, with_record):  # review B's probe P1, kept as a cell
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, *((r.to_bytes(),) if with_record else ()), seq=7))
        log = []
        err = None
        with self.real_request(b, _hanging_up_node(log)):
            try:
                await util.wait_for2(b.request_force_close(mine.channel_id), 20)
            except ChannelBackupPeerUnreachable as e:
                err = ('unreachable', e.handshake)
        return log, err

    async def test_p1_without_a_state_record(self):
        log, err = await self._p1(False)
        self.assertEqual((1, None), (len(log), err))

    async def test_p1_with_a_state_record(self):
        log, err = await self._p1(True)
        self.assertEqual((1, None), (len(log), err))  # delivered once: never «offline»

    async def test_the_recorded_node_clears_the_queued_request(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        h = mine.channel_id.hex()
        b._ss_update(h, lambda e: e.__setitem__('request_pending', True))  # a reach through another channel queued it
        log, err = [], None
        with self.real_request(b, _hanging_up_node(log)):
            try:
                await util.wait_for2(b.request_force_close(mine.channel_id), 20)
            except ChannelBackupPeerUnreachable as e:
                err = ('unreachable', e.handshake)
        self.assertEqual((1, None, False), (len(log), err, b._ss_entry(h)['request_pending']))
        # the money side through the same node: «Close now» while it takes the request → `reachable`, nothing built
        b2, cb2 = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        with self.real_request(b2, _hanging_up_node([])):
            out = await util.wait_for2(b2.close_channel_from_saved_state(mine.channel_id, trigger='person'), 30)
        self.assertEqual(('reachable', [], None), (out.refusal, self.broadcast, b2._ss_entry(h)['published']))

    async def test_v23_the_proof_through_the_request(self):  # plan v4 §5 N11 V23: the wait inside _request_fclose
        a, mine, theirs = self.old_phone(payments=2)
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        cid = mine.channel_id
        answer = (r.ctn + 1, mine.keys.per_commitment_secret(r.ctn))  # A's own secret: only the channel's holder has it
        with self.real_request(b, _hanging_up_node([], answer=answer)):
            await util.wait_for2(b.request_force_close(cid), 20)
        self.assertEqual(r.ctn + 1, (b.db.get_dict('imported_channel_proofs').get(cid.hex()) or {}).get('nrn'))
        out = await b.close_channel_from_saved_state(cid, trigger='person')
        self.assertEqual(('proven', []), (out.refusal, self.broadcast))


class TestFix1TheFreshChoice(_Restore):
    """fix1 row B F-B2: the deadline publishes only under the choice as it stands after the attempt"""

    async def _due(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        self.assertIsNone(b.set_saved_state_choice(mine.channel_id, '1d', now=int(time.time()) - 86400 - 5))
        return mine, b, bytes(cb.node_id)

    async def test_p2_moved_later_during_the_attempt(self):  # review B's probe P2
        mine, b, node = await self._due()

        async def request(channel_id):  # the person picks «wait 7 days» while the run attempts
            self.requests.append(channel_id)
            self.assertIsNone(b.set_saved_state_choice(mine.channel_id, '7d', now=time.time()))
            raise ChannelBackupPeerUnreachable(node)
        b._request_force_close_from_backup = request
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='deadline')
        e = b._ss_entry(mine.channel_id.hex())
        self.assertEqual(('not_due', [], None, '7d'), (out.refusal, self.broadcast, e['published'], (e['choice'] or {}).get('kind')))

    async def test_cancelled_during_the_attempt(self):  # review B's contrast probe: its mutation of the re-check was 0 red
        mine, b, node = await self._due()

        async def request(channel_id):
            self.requests.append(channel_id)
            b.cancel_saved_state_choice(mine.channel_id)
            raise ChannelBackupPeerUnreachable(node)
        b._request_force_close_from_backup = request
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='deadline')
        self.assertEqual(('no_choice', [], None), (out.refusal, self.broadcast, b._ss_entry(mine.channel_id.hex())['published']))


class TestFix1TheStop(_Restore):
    """fix1 row A F3 = B F-B3: after LNWallet.stop() nothing is signed or broadcast that could not be recorded, and the
    wallet's own deadline tasks end"""

    async def ready(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        return mine, b, cb

    async def test_p3_stop_during_the_attempt(self):  # review B's probe P3, made strict
        mine, b, cb = await self.ready()

        async def request(channel_id):  # LNWallet.stop() runs meanwhile: its first line
            self.requests.append(channel_id)
            b._ss_stopping = True
            raise ChannelBackupPeerUnreachable(bytes(cb.node_id))
        b._request_force_close_from_backup = request
        signs, real_sign = [], b._ss_sign

        def sign(*args):
            signs.append(1)
            return real_sign(*args)
        b._ss_sign = sign
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('stopping', [], None, []),
                         (out.refusal, self.broadcast, b._ss_entry(mine.channel_id.hex())['published'], signs))

    async def test_stop_between_sign_and_broadcast(self):
        mine, b, cb = await self.ready()
        real = b._ss_broadcast

        async def stopping(cb_, tx, count0, end):
            b._ss_stopping = True
            return await real(cb_, tx, count0, end)
        b._ss_broadcast = stopping
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        txid = mine.force_close_tx().txid()
        self.assertEqual(('stopping', 'signed', [], 'signed', None),
                         (out.refusal, out.state, self.broadcast, pub['state'], b.wallet.adb.db.get_transaction(txid)))

    async def test_stop_ends_the_resume_and_the_reach_ticks(self):
        mine, b, cb = await self.ready()
        b.set_saved_state_choice(mine.channel_id, '1d', now=time.time() - 2 * 86400)  # due
        gate = asyncio.Event()

        async def request(channel_id):
            self.requests.append(channel_id)
            await gate.wait()
            raise ChannelBackupPeerUnreachable(bytes(cb.node_id))
        b._request_force_close_from_backup = request
        b.lnpeermgr.paused = True  # the app away: the resume waits for the peers
        resume = asyncio.ensure_future(b.restore_resume())
        b._ss_spawn(b._ss_request(mine.channel_id))  # a task the wallet spawned itself, held in its request
        await asyncio.sleep(0.2)
        spawned = list(b._ss_tasks)
        self._lnworkers_created.remove(b)  # stopped here, not again at the tear-down
        await util.wait_for2(b.stop(), 30)
        await asyncio.sleep(0.1)
        gate.set()
        await asyncio.sleep(0.1)
        self.assertEqual((True, 2, [True, True], []),
                         (resume.cancelled(), len(spawned), [t.cancelled() for t in spawned], self.broadcast))


class TestFix1TheRereadEvidence(_Restore):
    """fix1 row A F2 (acceptance 4 «unreadable … at the re-read → refused»): a restore source re-read just now that
    holds C's static record in a newer package whose field 4 this version cannot read (or has none) refuses `gap`; a file
    with a token of this wallet's key this version cannot open refuses `unread`"""

    def other(self, a, mine, *, seq, **kw):
        return ChannelBackupSourcePackage(records=(a.create_channel_backup(mine.channel_id).to_bytes(),), seq=seq,
                                          node=a.node_keypair.pubkey, **kw)

    async def run_reread(self, readings):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        self.sources[:] = readings(a, mine, r)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        return out, b._ss_entry(mine.channel_id.hex())['nostate']

    async def test_a_newer_package_without_a_readable_field_4(self):
        for name, kw in (('an unreadable field 4', {'states_field': True, 'states_unknown': True}),
                         ('no field 4', {'states_field': False})):
            with self.subTest(name):
                out, nostate = await self.run_reread(lambda a, mine, r: [SavedStateReading(
                    'file://a', True, ChannelBackupSource('records', (self.other(a, mine, seq=8, **kw),)), False)])
                self.assertEqual(('gap', [], {}), (out.refusal, self.broadcast, nostate))  # refused, nothing stored (D8)

    async def test_a_newer_package_in_a_place(self):  # coordinator's answer to Q2: a newer build of A writing a shared file
        for name, kw in (('an unreadable field 4', {'states_field': True, 'states_unknown': True}),
                         ('no field 4', {'states_field': False})):
            with self.subTest(name):
                out, nostate = await self.run_reread(lambda a, mine, r: [
                    SavedStateReading('file://a', True, ChannelBackupSource('records', (self.pkg(a, mine, r.to_bytes(), seq=7),)), False),
                    SavedStateReading('file://place', True, ChannelBackupSource('records', (self.other(a, mine, seq=8, **kw),)), True)])
                self.assertEqual(('gap', [], {}), (out.refusal, self.broadcast, nostate))  # refused, nothing stored (D8)

    async def test_what_is_no_gap(self):
        cases = (
            ('the same seq as the winner', lambda a, mine, r: [SavedStateReading('file://a', True, ChannelBackupSource(
                'records', (self.pkg(a, mine, r.to_bytes(), seq=7), self.other(a, mine, seq=7, states_field=False))), False)]),
            ('a place without field 4 at the seq of the winner', lambda a, mine, r: [
                SavedStateReading('file://a', True, ChannelBackupSource('records', (self.pkg(a, mine, r.to_bytes(), seq=7),)), False),
                SavedStateReading('file://place', True, ChannelBackupSource('records', (self.other(a, mine, seq=7, states_field=False),)), True)]),
        )
        for name, readings in cases:
            with self.subTest(name):
                out, _nostate = await self.run_reread(readings)
                self.assertEqual(('sent', None), (out.state, out.refusal))

    async def test_a_newer_token_next_to_a_readable_one(self):
        from .test_channel_backup_restore import by_hand, package_of
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        static = a.create_channel_backup(mine.channel_id).to_bytes()
        readable = a.export_channel_backup_records([static], seq=7, node=a.node_keypair.pubkey, states=[r.to_bytes()])
        newer = by_hand(b._channel_backup_key(None), package_of(static, version=2))  # a later writer's package version
        src = b.read_channel_backup_source(readable + '\n' + newer + '\n', legacy=True)
        self.assertEqual(('records', 1, True), (src.kind, len(src.packages), src.newer))
        self.sources[:] = [SavedStateReading('file://a', True, src, False)]
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('unread', []), (out.refusal, self.broadcast))


class TestFix1TheRetry(_RealRequest):
    """fix1 row A F4 (Б1) and A F6 V32: once the node answered after our commitment was signed, the retries stop — also
    after a restart, past the reach window"""

    async def test_v32_node_reached_since(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        node = bytes(cb.node_id)

        class _Peer:  # the first address handshakes and then the node drops it; the second refuses at TCP
            _sent_init = False

            def __init__(self, lnworker, node_id, transport, is_channel_backup):
                self.transport = transport

            async def _message_loop(self):
                if self.transport.peer_addr.host == '198.51.100.7':
                    self._sent_init = True
                    raise ConnectionResetError('the node dropped it')
                raise ConnectionRefusedError()

            async def request_force_close(self, cid):
                await asyncio.sleep(10)
        before = time.time() - 1
        with self.real_request(b, _Peer, _Map(('198.51.100.7', 9735, 0), ('198.51.100.8', 9735, 0))):
            with self.assertRaises(ChannelBackupPeerUnreachable) as ctx:
                await b._request_force_close_from_backup(mine.channel_id)
        after = time.time() + 1
        self.assertEqual((True, True, False), (ctx.exception.handshake, b.node_reached_since(node, before),
                                               b.node_reached_since(node, after)))

    async def test_a_retry_after_the_node_answered_long_ago(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        real = b.network.broadcast_transaction

        async def refuse(tx):
            raise RuntimeError('the server said no')
        b.network.broadcast_transaction = refuse
        first = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual('not_accepted', first.state)
        b.network.broadcast_transaction = real
        # the next day, after a restart: signed yesterday; the node answered an ordinary request an hour ago (and did not
        # close); the in-process marks are gone with the old process
        now = int(time.time())

        def yesterday(e):
            e['published']['ts'] = now - 86400
            e['last_ok_ts'] = now - 3600
        b._ss_update(mine.channel_id.hex(), yesterday)
        b._ss_reach.clear()
        b._ss_reach_wall.clear()
        retry = await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('reachable', 'withdrawn', [], []), (retry.refusal, pub['state'], self.broadcast, self.requests[1:]))


class TestFix1TheSurface(_RealRequest):
    """fix1 row A F6 / B sweep: plan v4 §5 elements that had no cell — review B's probes P4-P6 kept as cells, and V33's
    «the next channel of the tick runs»"""

    def stale_of(self, clean):
        return ChannelStateRecord(**{**clean.__dict__, 'kind': 'stale', 'commitment': None, 'remote_sig': None})

    async def test_v9_a_newer_stale_in_a_file_place(self):  # N3 (S9), probe P4
        a, mine, theirs = self.old_phone()
        clean = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=7))
        place = ChannelBackupSource('records', (self.pkg(a, mine, self.stale_of(clean).to_bytes(), seq=8),))
        self.sources.append(SavedStateReading('file://place', True, place, True))
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('stale', []), (out.refusal, self.broadcast))

    async def test_v12_an_import_during_the_attempt(self):  # N8 (§2 step 7), probe P5
        a, mine, theirs = self.old_phone()
        clean = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=7))
        node = bytes(cb.node_id)

        async def request(channel_id):  # the person adds another file while the run attempts
            self.requests.append(channel_id)
            b.import_channel_backup_packages([self.pkg(a, mine, self.stale_of(clean).to_bytes(), seq=8)])
            raise ChannelBackupPeerUnreachable(node)
        b._request_force_close_from_backup = request
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('stale', []), (out.refusal, self.broadcast))

    async def test_v13_a_retry_after_a_newer_clean_appeared(self):  # N10, probe P6: never the now-revoked published tx
        a, mine, theirs = self.old_phone()
        old = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, old.to_bytes(), seq=7))
        old_txid = mine.force_close_tx().txid()
        real = b.network.broadcast_transaction

        async def refuse(tx):
            raise RuntimeError('the server said no')
        b.network.broadcast_transaction = refuse
        first = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('not_accepted', old_txid), (first.state, first.txid))
        b.network.broadcast_transaction = real
        self.pay(mine, theirs, 5)  # A moved on: the published commitment is revoked
        newer = self.clean_record(mine)
        self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource(
            'records', (self.pkg(a, mine, newer.to_bytes(), seq=8),)), False)]
        retry = await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('newer', 'withdrawn', []), (retry.refusal, pub['state'], self.broadcast))

    async def test_o1_closed_before_the_attempt(self):  # §2 step 4 F10 (a): a closed channel never asks the node
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        b.wallet.adb.get_spender = lambda outpoint: 'ab' * 32  # the node's own close, already seen
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('closed', [], []), (out.refusal, self.requests, self.broadcast))

    async def test_o11_proven_before_anything(self):  # §2 step 1: a proof refuses before the re-read and the attempt
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        reads = []
        provider = b._ss_provider
        b.set_saved_state_reread(lambda: reads.append(1) or provider())
        with b.db.lock:
            b.db.get_dict('imported_channel_proofs')[mine.channel_id.hex()] = {'ts': 1, 'nrn': r.ctn + 1, 'ctn': r.ctn}
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('proven', [], [], []), (out.refusal, reads, self.requests, self.broadcast))

    async def test_v16b_add_transaction_refuses(self):  # O1 (F12): a conflicting tx in the mempool or the chain
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        b.wallet.adb.add_transaction = lambda tx, **kw: False  # what adb answers for a conflict (address_synchronizer)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('closed', 'withdrawn', 'withdrawn', []), (out.refusal, out.state, pub['state'], self.broadcast))

    async def test_v33b_the_next_channel_of_the_tick_runs(self):  # S9: a silent node holds the tick only for the bound
        a, mine, theirs = self.old_phone()
        peer2 = self.create_mock_lnwallet(name='peer2')
        peer2.config.TEST_LN_OPEN_SRK_CHANNELS = a.config.TEST_LN_OPEN_SRK_CHANNELS
        mine2, theirs2 = create_test_channels(alice_lnwallet=a, bob_lnwallet=peer2, random_seed=b'\x62' * 32)
        a._add_channel(mine2)
        self.pay(mine2, theirs2, 0)
        r1, r2 = self.clean_record(mine), self.clean_record(mine2)
        pkg = ChannelBackupSourcePackage(
            records=tuple(a.create_channel_backup(c.channel_id).to_bytes() for c in (mine, mine2)), seq=7,
            node=a.node_keypair.pubkey, states=(r1.to_bytes(), r2.to_bytes()), states_field=True)
        b = self.wallet()
        b.import_channel_backup_packages([pkg])
        capacity = {c.channel_id: c.constraints.capacity for c in (mine, mine2)}
        b._ss_funding = lambda cb_: (capacity[cb_.channel_id], cb_.cb.funding_address, 6)  # B has no history in a cell
        for c in (mine, mine2):
            self.assertIsNone(b.set_saved_state_choice(c.channel_id, '7d', now=time.time()))  # not due: (c) a request
        b._ss_attempt_bound = lambda: 0.3

        async def no_sleep(_s):
            return None
        b._ss_sleep = no_sleep
        log = []

        class _Peer:  # the node handshakes, then never sends init
            _sent_init = False

            def __init__(self, lnworker, node_id, transport, is_channel_backup):
                self.transport = transport

            async def _message_loop(self):
                self._sent_init = True
                await asyncio.sleep(3600)

            async def request_force_close(self, cid):
                log.append(cid)
                await asyncio.sleep(3600)
        with self.real_request(b, _Peer):
            tick = asyncio.ensure_future(b.restore_tick(reason='timer'))
            await asyncio.sleep(2.0)  # a hang guard only: the order below is the assertion
            first_two = sorted(log[:2])
            tick.cancel()
        self.assertEqual(sorted([mine.channel_id, mine2.channel_id]), first_two)


class TestFix1TheNits(_Restore):
    """fix1 rows A N1, N2, N4, N5"""

    async def test_n1_a_withdrawn_publish_drops_the_signed_commitment(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))

        async def refuse(tx):
            raise RuntimeError('the server said no')
        b.network.broadcast_transaction = refuse
        await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.node_on = True
        await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('withdrawn', None, mine.force_close_tx().txid()), (pub['state'], pub['raw'], pub['txid']))

    async def test_n2_a_winner_at_ctn_0(self):
        # the rule's arithmetic (D5) on a stored choice edited by hand: the person chose on another record of ctn 0 —
        # not reachable through the API today (A's N2 «harmless»), kept as a trap
        a, mine, theirs = self.old_phone(payments=0)
        r = self.clean_record(mine)
        self.assertEqual(0, r.ctn)  # no payment: the channel's first commitment
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        t0 = 1_800_000_000
        self.assertIsNone(b.set_saved_state_choice(mine.channel_id, '1d', now=t0))

        def other_winner(e):
            e['choice']['winner_digest'] = 'ff' * 32
        b._ss_update(mine.channel_id.hex(), other_winner)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='deadline', now=t0 + 86400)
        self.assertEqual(('newer', []), (out.refusal, self.broadcast))  # ctn 0 is not «bigger» than ctn 0

    async def test_n4_a_fresh_import_drops_a_choice_and_a_publish_left_behind(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b = self.wallet()
        h, node = mine.channel_id.hex(), a.node_keypair.pubkey.hex()
        leftover = {  # an older build removed the backup and kept this entry (it does not know the key)
            'records': [{'r': r.to_bytes().hex(), 'seen': {node: 7}}], 'nostate': {}, 'requested_ts': 1, 'last_try_ts': 1,
            'last_ok_ts': None, 'last_fail_ts': None, 'request_pending': False,
            'choice': {'kind': '1d', 'ts': 1, 'deadline_ts': 2, 'winner_digest': 'ab' * 32, 'winner_ctn': r.ctn,
                       'winner_saved_at': 1},
            'published': {'txid': 'cd' * 32, 'raw': '00', 'ts': 1, 'trigger': 'deadline', 'state': 'not_accepted',
                          'reason': 'x', 'tries': 1, 'last_ts': 1},
            'auto': None}
        with b.db.lock:
            b.db.get_dict('imported_channel_states')[h] = leftover
        b.import_channel_backup_packages([self.pkg(a, mine, r.to_bytes(), seq=7)])
        e = b._ss_entry(h)
        self.assertEqual((None, None, [r.to_bytes().hex()], True),
                         (e['choice'], e['published'], [x['r'] for x in e['records']],
                          b.channel_backups[mine.channel_id].can_be_deleted()))

    async def test_n5_a_file_rewritten_during_the_attempt(self):
        a, mine, theirs = self.old_phone()
        clean = self.clean_record(mine)
        stale = ChannelStateRecord(**{**clean.__dict__, 'kind': 'stale', 'commitment': None, 'remote_sig': None})
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=7))
        calls = []

        def provider():  # A writes a newer stale state into the shared file while our attempt lasts
            calls.append(1)
            pkgs = (self.pkg(a, mine, clean.to_bytes(), seq=7),) + (
                (self.pkg(a, mine, stale.to_bytes(), seq=8),) if len(calls) > 1 else ())
            return [SavedStateReading('file://a', True, ChannelBackupSource('records', pkgs), False)]
        b.set_saved_state_reread(provider)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('stale', [], 2), (out.refusal, self.broadcast, len(calls)))


class TestFix1TheMinors(_RealRequest):
    """fix1 row «B minors»"""

    async def test_no_choice_while_a_local_guard_refuses(self):
        cases = {
            'closed': lambda b, mine: setattr(b.wallet.adb, 'get_spender', lambda outpoint: 'ab' * 32),
            'sync': lambda b, mine: setattr(b, '_ss_funding', lambda cb_: None),
            'broken': lambda b, mine: setattr(b, '_ss_funding', lambda cb_: (mine.constraints.capacity, 'bcrt1qxyz', 6)),
        }
        for name, cut in cases.items():
            with self.subTest(name):
                a, mine, theirs = self.old_phone()
                r = self.clean_record(mine)
                b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
                cut(b, mine)
                refusal = b.set_saved_state_choice(mine.channel_id, '1d', now=1_800_000_000)
                self.assertEqual((name, None), (refusal, b._ss_entry(mine.channel_id.hex())['choice']))

    async def test_two_requests_of_one_channel_keep_their_own_wait(self):
        a, mine, theirs = self.old_phone(payments=2)
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        cid = mine.channel_id
        answer = (r.ctn + 1, mine.keys.per_commitment_secret(r.ctn))
        made = []

        class _Peer:
            _sent_init = False

            def __init__(self, lnworker, node_id, transport, is_channel_backup):
                self.lnworker, self.node_id, self.transport = lnworker, node_id, transport
                self.n = len(made)
                made.append(self)
                self.up = asyncio.Event()

            async def _message_loop(self):
                self._sent_init = True
                if self.n == 0:  # the first connection: init, the request taken, the node hangs up
                    self.up.set()
                    await asyncio.sleep(0.1)
                    raise LightningPeerConnectionClosed()
                await asyncio.sleep(0.3)  # the second: init late, and the node's channel_reestablish later still
                self.up.set()
                await asyncio.sleep(0.3)
                self.lnworker.note_backup_reestablish(self.node_id, cid, *answer)
                await asyncio.sleep(1.0)
                raise LightningPeerConnectionClosed()

            async def request_force_close(self, c):
                await self.up.wait()
        with self.real_request(b, _Peer):
            first = asyncio.ensure_future(b.request_force_close(cid))
            await asyncio.sleep(0.05)
            second = asyncio.ensure_future(b.request_force_close(cid))
            await util.wait_for2(asyncio.gather(first, second, return_exceptions=True), 20)
        self.assertEqual(r.ctn + 1, (b.db.get_dict('imported_channel_proofs').get(cid.hex()) or {}).get('nrn'))

    async def test_r10_a_cli_request_clears_the_queued_request(self):  # plan v4 D6 for the connect_str branch
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        h = mine.channel_id.hex()
        b._ss_update(h, lambda e: e.__setitem__('request_pending', True))  # a reach through another channel queued it
        peer = mock.Mock()

        async def rfc(cid):
            return None
        peer.request_force_close = rfc

        async def add_peer(connect_str):
            return peer
        with mock.patch.object(b.lnpeermgr, 'add_peer', add_peer):
            await b.request_force_close(mine.channel_id, connect_str='02' + '11' * 32 + '@127.0.0.1:9735')
        self.assertEqual((False, []), (b._ss_entry(h)['request_pending'], self.requests))

    async def test_the_load_tick_never_raises(self):  # it runs in the LN taskgroup
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        with b.db.lock:
            b.db.get_dict('imported_channel_states')['ee' * 32] = 'not an entry'  # what a broken writer left
        raised = None
        try:
            await util.wait_for2(b._ss_load_tick(), 10)
        except Exception as e:
            raised = type(e).__name__
        self.assertIsNone(raised)

    async def test_a_load_tick_that_meets_a_running_tick_keeps_its_bypass(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        self.assertIsNone(b.set_saved_state_choice(mine.channel_id, '7d', now=time.time()))  # not due: (c) a request
        gate = asyncio.Event()

        async def request(channel_id):
            self.requests.append(channel_id)
            await gate.wait()
            raise ChannelBackupPeerUnreachable(bytes(cb.node_id))
        b._request_force_close_from_backup = request
        running = asyncio.ensure_future(b.restore_tick(reason='timer'))
        await asyncio.sleep(0.1)
        await b.restore_tick(reason='load')  # meets the running tick: returns at once, the tick runs once more
        gate.set()
        await util.wait_for2(running, 10)
        self.assertEqual(2, len(self.requests))  # the load run handled the channel although its gap had not passed


# --- fix round 2 (.track/fix2.md, 30.11.2026): review B2's ready cells (pasted verbatim from
# .track/review-B2-probes/test_review_b2_probes.py) and the cells of re-review A's G1, G2, G3, G6 ---

class TestB2ChoiceChangedDuringTheSecondReread(_Restore):
    """fix1 F-B2: the choice is read AFTER the round's own new await (the 6b re-read), not before it"""

    async def _run(self, act):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        self.assertIsNone(b.set_saved_state_choice(mine.channel_id, '1d', now=int(time.time()) - 86400 - 5))
        loop = asyncio.get_running_loop()
        calls = []

        def provider():  # the 2nd call is the 6b re-read: the person acts on the GUI while it reads
            calls.append(1)
            if len(calls) == 2:
                loop.call_soon_threadsafe(act, b, mine)
            return list(self.sources)
        b.set_saved_state_reread(provider)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='deadline')
        e = b._ss_entry(mine.channel_id.hex())
        return out, e, len(calls)

    async def test_cancelled_during_the_second_reread(self):
        out, e, n = await self._run(lambda b, mine: b.cancel_saved_state_choice(mine.channel_id))
        self.assertEqual(('no_choice', [], None, 2), (out.refusal, self.broadcast, e['published'], n))

    async def test_moved_later_during_the_second_reread(self):
        out, e, n = await self._run(lambda b, mine: b.set_saved_state_choice(mine.channel_id, '7d', now=time.time()))
        self.assertEqual(('not_due', [], None, '7d', 2),
                         (out.refusal, self.broadcast, e['published'], (e['choice'] or {}).get('kind'), n))


class TestB2ReplacedImportKeepsTheEntry(_Restore):
    """fix1 N4's mirror: only a FRESH import drops a left-over choice / publish; a replaced import (a newer static record of
    the same channel) keeps the live publish (M7, Б1 retries) and the choice"""

    def newer_static_pkg(self, a, mine, seq):
        static = a.create_channel_backup(mine.channel_id).to_bytes()
        changed = dataclasses.replace(ImportedChannelBackupStorage.from_bytes(static), host='203.0.113.5', port=9736).to_bytes()
        self.assertNotEqual(static, changed)
        return ChannelBackupSourcePackage(records=(changed,), seq=seq, node=a.node_keypair.pubkey, states=(),
                                          states_field=True)

    async def test_a_live_publish_survives_a_replaced_import(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))

        async def refuse(tx):
            raise RuntimeError('the server said no')
        b.network.broadcast_transaction = refuse
        first = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual('not_accepted', first.state)
        res = b.import_channel_backup_packages([self.newer_static_pkg(a, mine, 9)])
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('not_accepted', first.txid, False),
                         ((pub or {}).get('state'), (pub or {}).get('txid'), b.channel_backups[mine.channel_id].can_be_deleted()))

    async def test_a_choice_survives_a_replaced_import(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        self.assertIsNone(b.set_saved_state_choice(mine.channel_id, '7d', now=time.time()))
        b.import_channel_backup_packages([self.newer_static_pkg(a, mine, 9)])
        self.assertEqual('7d', (b._ss_entry(mine.channel_id.hex())['choice'] or {}).get('kind'))


class TestB2GapEvidenceKeepsTheLargestSeq(_Restore):
    """fix1 F2: of two packages of one node without a readable field 4, the LARGER seq is the evidence, whatever the
    provider's order"""

    def other(self, a, mine, *, seq, **kw):
        return ChannelBackupSourcePackage(records=(a.create_channel_backup(mine.channel_id).to_bytes(),), seq=seq,
                                          node=a.node_keypair.pubkey, **kw)

    async def test_a_newer_place_then_an_older_source(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        self.sources[:] = [
            SavedStateReading('file://place', True, ChannelBackupSource('records', (self.other(
                a, mine, seq=8, states_field=True, states_unknown=True),)), True),  # a newer build of A wrote it
            SavedStateReading('file://a', True, ChannelBackupSource('records', (
                self.pkg(a, mine, r.to_bytes(), seq=7), self.other(a, mine, seq=5, states_field=False))), False)]
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(('gap', []), (out.refusal, self.broadcast))


class TestFix2TheLateNoSource(_Restore):
    """fix2 row A G1 (edit E6): a `no_source` decided AFTER the fresh attempt (the second re-read, step 6b) keeps the
    tick's gap stamp; only a refusal before any attempt drops it (TestTheLoadTick's E6 cells)"""

    async def test_a_late_no_source_keeps_the_gap(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        self.assertIsNone(b.set_saved_state_choice(mine.channel_id, '1d', now=int(time.time()) - 86400 - 5))  # due
        without = ChannelBackupSourcePackage(records=(), seq=8, node=a.node_keypair.pubkey)  # the file lost the channel
        calls = []

        def provider():  # the first read carries the channel; the second (after the attempt) does not
            calls.append(1)
            if len(calls) == 1:
                return list(self.sources)
            return [SavedStateReading('file://a', True, ChannelBackupSource('records', (without,)), False)]
        b.set_saved_state_reread(provider)
        await b.restore_tick(reason='timer')
        e = b._ss_entry(mine.channel_id.hex())
        self.assertEqual(('no_source', 1, 2, True),
                         (e['auto']['refusal'], len(self.requests), len(calls), mine.channel_id in b._ss_last_tick))


class TestFix2TheRetryCleansUp(_Restore):
    """fix2 row A G2: a retry first takes a dropped broadcast's LOCAL copy out of the history; refused on positive evidence
    of a newer state it withdraws, refused for a passing reason it stays due — never a local commitment left between tries"""

    async def sent_and_local(self):
        a, mine, theirs = self.old_phone()
        clean = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=7))
        adb = b.wallet.adb
        real_add = adb.add_transaction
        adb.add_transaction = lambda tx, **kw: real_add(tx, allow_unrelated=True)  # B has no history in a cell
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        txid = mine.force_close_tx().txid()
        # the mempool dropped it: no server ever saw it mined or pending, adb keeps it as a LOCAL tx with «Broadcast»
        self.assertEqual(('sent', TX_HEIGHT_LOCAL), (out.state, adb.get_tx_height(txid).height()))
        return a, mine, b, clean, txid

    async def test_a_newer_stale_withdraws_and_removes_the_local_copy(self):
        a, mine, b, clean, txid = await self.sent_and_local()
        stale = ChannelStateRecord(**{**clean.__dict__, 'kind': 'stale', 'commitment': None, 'remote_sig': None})
        self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource(
            'records', (self.pkg(a, mine, stale.to_bytes(), seq=8),)), False)]  # A moved on: found at the re-read
        retry = await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('stale', 'withdrawn', None, 1),
                         (retry.refusal, pub['state'], b.wallet.adb.db.get_transaction(txid), len(self.broadcast)))

    async def test_a_passing_refusal_keeps_it_due_without_a_local_copy(self):
        a, mine, b, clean, txid = await self.sent_and_local()
        self.sources[:] = [SavedStateReading('file://a', False)]  # the file does not read just now
        retry = await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('unread', 'sent', None), (retry.refusal, pub['state'], b.wallet.adb.db.get_transaction(txid)))


class TestFix2TheEntryThroughTheFile(_Restore):
    """fix2 row A G3 (F11, plan v4 N9): what the core wrote survives a reload from the wallet FILE itself — the full
    write, or the JSON patches the storage appends — not only from db.dump() (V22 reads memory)"""

    def file_wallet(self, path, *, partial):
        from .channel_backup_helpers import AnyKeystoreFactory, _config, _finish
        from . import restore_wallet_from_text__for_unittest
        config = _config(self, self.TEST_ANCHOR_CHANNELS)
        config.WALLET_PARTIAL_WRITES = partial
        wallet = restore_wallet_from_text__for_unittest(
            ELECTRUM_WORDS, path=path, passphrase='alice', password=None, config=config,
            wallet_factory=AnyKeystoreFactory, encrypt_file=False)['wallet']
        return _finish(self, wallet, config, None)

    async def test_a_publish_reloaded_from_the_wallet_file(self):
        from electrum.storage import WalletStorage
        from electrum.wallet_db import WalletDB
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        for name, partial in (('full writes (the default)', False), ('partial writes', True)):
            with self.subTest(name):
                path = os.path.join(self.electrum_path, f'wallet-b-{int(partial)}')
                self.wallet = lambda: self.file_wallet(path, partial=partial)
                b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
                self.assertIsNotNone(b.wallet.db.storage)  # the wallet writes a file
                out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
                fresh = WalletDB(WalletStorage(path).read(), storage=None, upgrade=True)
                pub = _plain_db(fresh.get_dict('imported_channel_states'))[mine.channel_id.hex()]['published']
                self.assertEqual(('sent', 1, mine.force_close_tx().txid()), (pub['state'], pub['tries'], pub['txid']))
                for key in ('imported_channel_states', 'imported_channel_sources', 'imported_channel_proofs'):
                    self.assertEqual(_plain_db(b.db.get_dict(key)), _plain_db(fresh.get_dict(key)))
        del self.wallet

    async def test_the_floor_reloaded_from_the_wallet_file(self):
        """check F8 (BR-306): withdraw → remove the backup (W1) → the wallet file read afresh holds the floor's signed
        list, in both write modes"""
        from electrum.storage import WalletStorage
        from electrum.wallet_db import WalletDB
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        for name, partial in (('full writes (the default)', False), ('partial writes', True)):
            with self.subTest(name):
                path = os.path.join(self.electrum_path, f'wallet-f-{int(partial)}')
                self.wallet = lambda: self.file_wallet(path, partial=partial)
                b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
                await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
                b._ss_withdraw(cb, 'reachable')
                b.remove_channel_backup(mine.channel_id)
                fresh = WalletDB(WalletStorage(path).read(), storage=None, upgrade=True)
                floor = _plain_db(fresh.get_dict('imported_channel_floor'))[mine.channel_id.hex()]
                self.assertEqual([{'txid': mine.force_close_tx().txid(), 'reason': 'reachable',
                                   'node': bytes(cb.node_id).hex()}], floor['signed'])
                self.assertEqual(_plain_db(b.db.get_dict('imported_channel_floor')),
                                 _plain_db(fresh.get_dict('imported_channel_floor')))
        del self.wallet

    async def test_the_txid_through_every_update_of_the_publish(self):
        """check F9: the writers that keep `published.txid` — a broadcast the network refused (not_accepted), its
        accepted retry (sent), a withdraw — keep the signed txid"""
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        txid = mine.force_close_tx().txid()

        async def refuse(tx):
            raise Exception('min relay fee not met')
        real = b.network.broadcast_transaction
        b.network.broadcast_transaction = refuse
        await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        refused = b._ss_entry(mine.channel_id.hex())['published']
        b.network.broadcast_transaction = real
        await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')
        sent = b._ss_entry(mine.channel_id.hex())['published']
        b._ss_withdraw(cb, 'reachable')
        withdrawn = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual([('not_accepted', txid), ('sent', txid), ('withdrawn', txid)],
                         [(p['state'], p['txid']) for p in (refused, sent, withdrawn)])


class TestFix2TheGapNeedsTheChannel(_Restore):
    """fix2 row A G6 (F2, the over-refusal side): a newer package with no readable field 4 that does NOT carry this
    channel's static record is no evidence for it"""

    async def test_a_newer_package_of_another_channel_is_no_gap(self):
        for name, is_place in (('in a source', False), ('in a place', True)):
            with self.subTest(name):
                a, mine, theirs = self.old_phone()
                r = self.clean_record(mine)
                b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
                static = ImportedChannelBackupStorage.from_bytes(a.create_channel_backup(mine.channel_id).to_bytes())
                other = dataclasses.replace(static, funding_txid='ab' * 32)  # another channel of the same node
                self.assertNotEqual(mine.channel_id, other.channel_id())
                pkg = ChannelBackupSourcePackage(records=(other.to_bytes(),), seq=8, node=a.node_keypair.pubkey,
                                                 states_field=False)
                self.sources[:] = [
                    SavedStateReading('file://a', True, ChannelBackupSource('records', (self.pkg(a, mine, r.to_bytes(), seq=7),)), False),
                    SavedStateReading('file://other', True, ChannelBackupSource('records', (pkg,)), is_place)]
                out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
                self.assertEqual(('sent', None), (out.state, out.refusal))


class TestK1ProofOverAPublishedCommitment(_Restore):
    """BR-296 K1 (re-review A-2, plan v2 D1′): a proof recorded while our commitment is published and UNSEEN (the mempool
    dropped it: a LOCAL tx with «Broadcast», or never accepted) — the next run of any trigger withdraws it: refusal
    `proven`, state `withdrawn`, no tx in adb, `raw` None, no new request or broadcast, the backup deletable again (M7
    lifts). A commitment the network HAS seen stays published (our to_local is still due)"""

    async def sent_and_local(self):
        return await TestFix2TheRetryCleansUp.sent_and_local(self)

    def old_phone(self, payments=1):
        a, mine, theirs = _Restore.old_phone(self, payments)
        self._theirs_close = theirs.force_close_tx()  # the node's own commitment (fix1 F-A3)
        return a, mine, theirs

    def prove(self, b, mine, clean):
        b.db.get_dict('imported_channel_proofs')[mine.channel_id.hex()] = {'ts': 1, 'nrn': clean.ctn + 1, 'ctn': clean.ctn}

    async def test_k1_a_retry_meets_a_proof(self):
        a, mine, b, clean, txid = await self.sent_and_local()
        self.prove(b, mine, clean)
        requests0 = len(self.requests)
        retry = await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('proven', 'withdrawn', 'proven', None, None, 1, requests0, True),
                         (retry.refusal, pub['state'], pub['reason'], pub['raw'], b.wallet.adb.db.get_transaction(txid),
                          len(self.broadcast), len(self.requests), b.channel_backups[mine.channel_id].can_be_deleted()))

    async def test_k1b_every_trigger_and_a_commitment_never_accepted(self):
        for trigger in ('person', 'deadline', 'retry'):
            for dropped in ('local', 'not_accepted'):
                with self.subTest(trigger=trigger, dropped=dropped):
                    a, mine, b, clean, txid = await self.sent_and_local()
                    h = mine.channel_id.hex()
                    if dropped == 'not_accepted':
                        b._ss_remove_local(txid)
                        b._ss_update(h, lambda e: e.__setitem__('published', {**e['published'], 'state': 'not_accepted'}))
                    if trigger == 'deadline':
                        b._ss_update(h, lambda e: e.__setitem__('choice', {'kind': '1d', 'ts': 1, 'deadline_ts': 2,
                                                                           'winner_digest': None, 'winner_ctn': None,
                                                                           'winner_saved_at': None}))
                    self.prove(b, mine, clean)
                    out = await b.close_channel_from_saved_state(mine.channel_id, trigger=trigger)
                    pub = b._ss_entry(h)['published']
                    self.assertEqual(('proven', 'withdrawn', None, None, 1),
                                     (out.refusal, pub['state'], pub['raw'], b.wallet.adb.db.get_transaction(txid),
                                      len(self.broadcast)))

    async def test_k1d_the_node_s_own_close_and_a_proof(self):
        """fix1 F-A3: the funding is spent by the NODE's own close (not ours) and a proof arrives → ours is withdrawn
        (M7 lifts); only OUR txid seen as the spender keeps it"""
        a, mine, b, clean, txid = await self.sent_and_local()
        a_theirs = self._theirs_close
        b.wallet.adb.add_transaction(a_theirs)
        b.wallet.adb.add_unverified_or_unconfirmed_tx(a_theirs.txid(), 0)
        self.assertEqual(a_theirs.txid(), b.wallet.adb.get_spender(mine.funding_outpoint.to_str()))
        self.prove(b, mine, clean)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('proven', 'withdrawn', 'proven', None), (out.refusal, pub['state'], pub['reason'], pub['raw']))

    async def test_k1c_a_seen_commitment_stays(self):
        a, mine, b, clean, txid = await self.sent_and_local()
        b.wallet.adb.add_unverified_or_unconfirmed_tx(txid, 0)  # a server holds it in its mempool
        self.assertEqual(txid, b.wallet.adb.get_spender(mine.funding_outpoint.to_str()))
        self.prove(b, mine, clean)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        pub = b._ss_entry(mine.channel_id.hex())['published']
        self.assertEqual(('proven', 'sent', False, txid),
                         (out.refusal, pub['state'], b.channel_backups[mine.channel_id].can_be_deleted(),
                          b.wallet.adb.get_spender(mine.funding_outpoint.to_str())))


class TestK2K3EvidenceOverAPublishedCommitment(_Restore):
    """BR-296 K2/K3 (re-review A-2, plan v1 D2): a retry of a published, dropped commitment meets, at the re-read before
    the attempt (step 3) or after it (step 7), a state that is POSITIVE evidence ours is revoked — `stale`, `final`, a
    newer clean one (`newer`, step 7 only) — and withdraws; a `conflict` (two devices at one ctn) is ambiguity: refused,
    the commitment stays due (M7: the backup cannot be deleted), and no local copy is left between tries"""

    async def sent_and_local(self, payments=1):
        a, mine, theirs = self.old_phone(payments)
        clean = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, clean.to_bytes(), seq=7))
        adb = b.wallet.adb
        real_add = adb.add_transaction
        adb.add_transaction = lambda tx, **kw: real_add(tx, allow_unrelated=True)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        txid = mine.force_close_tx().txid()
        self.assertEqual(('sent', TX_HEIGHT_LOCAL), (out.state, adb.get_tx_height(txid).height()))
        return a, mine, theirs, b, clean, txid

    @staticmethod
    def at_step(step, first, later):
        """the provider: step 3 → `later` at once; step 7 → `first` at the re-read before the attempt, `later` after it"""
        calls = []

        def provider():
            calls.append(1)
            return list(later if step == 3 or len(calls) >= 2 else first)
        return provider, calls

    @staticmethod
    def of_kind(clean, kind):
        return ChannelStateRecord(**{**clean.__dict__, 'kind': kind, 'commitment': None, 'remote_sig': None})

    async def retry(self, b, mine, provider):
        b.set_saved_state_reread(provider)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')
        return out, b._ss_entry(mine.channel_id.hex())['published']

    async def test_k3a_final_withdraws_at_step_3_and_at_step_7(self):
        # fix1 F-A5: `stale` too — found after the attempt (step 7) it withdraws as at step 3
        for kind in ('final', 'stale'):
          for step in (3, 7):
            with self.subTest(kind=kind, step=step):
                a, mine, theirs, b, clean, txid = await self.sent_and_local()
                first = list(self.sources)
                later = [SavedStateReading('file://a', True, ChannelBackupSource(
                    'records', (self.pkg(a, mine, self.of_kind(clean, kind).to_bytes(), seq=8),)), False)]
                provider, calls = self.at_step(step, first, later)
                out, pub = await self.retry(b, mine, provider)
                self.assertEqual((kind, 'withdrawn', kind, None, None, 1, 2 if step == 7 else 1),
                                 (out.refusal, pub['state'], pub['reason'], pub['raw'],
                                  b.wallet.adb.db.get_transaction(txid), len(self.broadcast), len(calls)))

    async def test_k3b_a_newer_clean_state_found_after_the_attempt_withdraws(self):
        a, mine, theirs, b, clean, txid = await self.sent_and_local()
        first = list(self.sources)
        self.pay(mine, theirs, 9)  # A moved on: one more payment, a newer clean state
        newer = self.clean_record(mine)
        self.assertEqual(clean.ctn + 2, newer.ctn)  # one payment = two commitments (the HTLC added, then settled)
        later = [SavedStateReading('file://a', True, ChannelBackupSource(
            'records', (self.pkg(a, mine, newer.to_bytes(), seq=8),)), False)]
        provider, calls = self.at_step(7, first, later)
        out, pub = await self.retry(b, mine, provider)
        self.assertEqual(('newer', 'withdrawn', 'newer', None, None, 1, 2),
                         (out.refusal, pub['state'], pub['reason'], pub['raw'], b.wallet.adb.db.get_transaction(txid),
                          len(self.broadcast), len(calls)))

    async def test_k2_a_conflict_keeps_it_due_at_step_3_and_at_step_7(self):
        other_node = bytes([3]) + b'\x33' * 32
        for step in (3, 7):
            with self.subTest(step=step):
                a, mine, theirs, b, clean, txid = await self.sent_and_local()
                first = list(self.sources)
                # another device's record at the same ctn, in a package with no node in common: a conflict (О8)
                later = first + [SavedStateReading('file://other', True, ChannelBackupSource(
                    'records', (self.pkg(a, mine, self.of_kind(clean, 'stale').to_bytes(), seq=3, node=other_node),)),
                    False)]
                provider, calls = self.at_step(step, first, later)
                out, pub = await self.retry(b, mine, provider)
                self.assertEqual(('conflict', 'sent', txid, None, 1, False, 2 if step == 7 else 1),
                                 (out.refusal, pub['state'], pub['txid'], b.wallet.adb.db.get_transaction(txid),
                                  len(self.broadcast), b.channel_backups[mine.channel_id].can_be_deleted(), len(calls)))


# --- track state-restore-ui-2 (BR-302), plan v2 + edits E1–E5 of its check v2: the core side of the WAIT ---

async def _settle():
    """the callbacks of util.trigger_callback are scheduled on this loop: let them run"""
    for _ in range(5):
        await asyncio.sleep(0)


class TestBR302TheWait(_Restore):
    """BR-302 (plan v2 D1, D2′ + E4, D3′): the 'channel' event after a written / cancelled choice and after a reach that
    cleared choices; the F5 guard at a due deadline (the ordinary request, never a self-publish behind a proxy); the
    read-only getters; the deadline lengths of the owner. Expected values: literals of the plan and the owner's words,
    the channel ids and A's own force_close_tx()."""

    async def ready(self):
        a, mine, theirs = self.old_phone()
        r = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        return a, mine, b, cb

    def two_channels(self):
        """A with TWO channels to the same node, both with a clean saved state in one package (the F-a group)"""
        a = self.wallet()
        peer = self.create_mock_lnwallet(name='peer')
        peer.config.TEST_LN_OPEN_SRK_CHANNELS = a.config.TEST_LN_OPEN_SRK_CHANNELS
        pairs = []
        for seed in (b'\x61', b'\x62'):
            mine, theirs = create_test_channels(alice_lnwallet=a, bob_lnwallet=peer, random_seed=seed * 32)
            a._add_channel(mine)
            self.pay(mine, theirs, 0)
            pairs.append(mine)
        statics = tuple(a.create_channel_backup(m.channel_id).to_bytes() for m in pairs)
        states = tuple(self.clean_record(m).to_bytes() for m in pairs)
        pkg = ChannelBackupSourcePackage(records=statics, seq=7, node=a.node_keypair.pubkey, states=states,
                                         states_field=True, legacy=False)
        b, cb = self.new_phone(a, pairs[0], pkg)
        self.assertNotEqual(pairs[0].channel_id, pairs[1].channel_id)
        return a, pairs, b, cb

    def events(self, b, name='channel'):
        got = []

        def on_event(wallet, *args):
            if wallet is b.wallet:
                got.append(args)
        util.register_callback(on_event, [name])
        self.addCleanup(util.unregister_callback, on_event)
        self._kept = getattr(self, '_kept', []) + [on_event]  # the registry holds callbacks weakly
        return got

    async def test_c_e1_a_written_choice_is_announced(self):
        a, mine, b, cb = await self.ready()
        got = self.events(b)
        t0 = 1_800_000_000
        self.assertIsNone(b.set_saved_state_choice(mine.channel_id, '1d', now=t0))
        await _settle()
        self.assertEqual('earlier', b.set_saved_state_choice(mine.channel_id, '1d', now=t0 - 10))  # not written
        await _settle()
        self.assertEqual([mine.channel_id], [c.channel_id for (c,) in got])

    async def test_c_e2_a_cancel_is_announced_once(self):
        a, mine, b, cb = await self.ready()
        b.set_saved_state_choice(mine.channel_id, '7d', now=1_800_000_000)
        await _settle()
        got = self.events(b)
        b.cancel_saved_state_choice(mine.channel_id)
        await _settle()
        b.cancel_saved_state_choice(mine.channel_id)  # nothing to cancel: no event
        await _settle()
        self.assertEqual(([mine.channel_id], None),
                         ([c.channel_id for (c,) in got], b._ss_entry(mine.channel_id.hex())['choice']))

    async def test_c_e3_one_reach_clears_two_choices_two_events(self):
        """the check's predicted break (one event per reach, for the last cleared channel only) — the group wait's
        shape: both channels of the node wait, one reach clears both, one event PER channel"""
        a, pairs, b, cb = self.two_channels()
        for m in pairs:
            self.assertIsNone(b.set_saved_state_choice(m.channel_id, '1d', now=time.time()))
        await _settle()
        got = self.events(b)
        b._ss_note_reach(bytes(cb.node_id))
        await _settle()
        self.assertEqual((sorted(m.channel_id for m in pairs), [None, None]),
                         (sorted(c.channel_id for (c,) in got),
                          [b._ss_entry(m.channel_id.hex())['choice'] for m in pairs]))

    async def test_c_f5a_a_due_deadline_behind_a_proxy(self):
        """D2′ + E4: proxy on, the deadline due — node silent: ONE ordinary request, refused `proxy`, nothing broadcast,
        the choice kept, the auto note and the event say `proxy`; node answering: the request delivered, `reachable`,
        the choice cleared (and announced); a node already connected: `reachable` without a second request"""
        a, mine, b, cb = await self.ready()
        cid, t0 = mine.channel_id, 1_800_000_000
        b.network.proxy.enabled = True
        events = self.events(b, 'saved_state')
        b.set_saved_state_choice(cid, '1d', now=t0)
        out = await b.close_channel_from_saved_state(cid, trigger='deadline', now=t0 + 86400)
        await _settle()
        e = b._ss_entry(cid.hex())
        self.assertEqual(('proxy', [cid], [], t0 + 86400, 'proxy', True, False, ['proxy']),
                         (out.refusal, self.requests, self.broadcast, (e['choice'] or {}).get('deadline_ts'), e['auto']['refusal'],
                          out.attempted, out.delivered, [o.refusal for (_c, o) in events]))
        with self.subTest('the node answers'):
            self.node_on = True
            self.requests.clear()
            channel_events = self.events(b)
            out = await b.close_channel_from_saved_state(cid, trigger='deadline', now=t0 + 86400 + 300)
            await _settle()
            self.assertEqual(('reachable', True, [cid], [], None, [cid]),
                             (out.refusal, out.delivered, self.requests, self.broadcast,
                              b._ss_entry(cid.hex())['choice'], [c.channel_id for (c,) in channel_events]))
        with self.subTest('a node already connected'):
            self.node_on = False
            b._ss_reach.clear()
            b._ss_update(cid.hex(), lambda x: x.__setitem__('last_ok_ts', None))
            b.set_saved_state_choice(cid, '1d', now=t0)
            self.requests.clear()
            b._ss_live_peer_reached = lambda node: True
            out = await b.close_channel_from_saved_state(cid, trigger='deadline', now=t0 + 86400)
            self.assertEqual(('reachable', [], []), (out.refusal, self.requests, self.broadcast))

    async def test_c_f5b_the_person_and_the_retry_pass_a_proxy(self):
        """F-i: only the deadline is held by a proxy — «Close now» publishes, a retry of a signed commitment resends"""
        a, mine, b, cb = await self.ready()
        b.network.proxy.enabled = True
        real = b.network.broadcast_transaction

        async def refuse(tx):
            raise RuntimeError('the server said no')
        b.network.broadcast_transaction = refuse
        first = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        b.network.broadcast_transaction = real
        retry = await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')
        self.assertEqual(('not_accepted', 'sent', [mine.force_close_tx().txid()]),
                         (first.state, retry.state, self.broadcast))

    async def test_c_g1_the_read_only_getters(self):
        """D3′: the earliest deadline and «a tick has something to do»; a row's light facts — no commitment built"""
        a, pairs, b, cb = self.two_channels()
        built = []
        real_build = b._ss_build
        b._ss_build = lambda *args: built.append(1) or real_build(*args)
        self.assertEqual((None, False), b.saved_state_wake())
        b.set_saved_state_choice(pairs[0].channel_id, '7d', now=1_800_000_000)
        b.set_saved_state_choice(pairs[1].channel_id, '1d', now=1_800_000_000)
        built.clear()
        self.assertEqual((1_800_000_000 + 86400, True), b.saved_state_wake())
        s = b.saved_state_summary(pairs[0].channel_id)
        self.assertEqual((1_700_000_123, True, True, '7d', 1_800_000_000 + 7 * 86400, None, None),
                         (s['saved_at'], s['clean'], s['records'], s['choice']['kind'], s['choice']['deadline_ts'],
                          s['published'], s['auto']))
        self.assertEqual((None, []), (b.saved_state_summary(b'\x00' * 32), built))

    def test_c_g2_the_owner_s_deadlines(self):
        """check-v1 F4 c: «сутки», «7 дней» — a test day leaking into the product makes this red"""
        from electrum.lnworker import LNWallet
        self.assertEqual({'1d': 86400, '7d': 604800}, LNWallet.SAVED_STATE_DELAYS)

    async def test_fix1_a2_a_reach_inside_the_write_window(self):
        """fix1 decision 2 (review A A2, probe P2): the node answers after the core's check, before its write — with the
        request's `since` the write refuses `reachable`, nothing is written; without `since` (the core's old callers)
        the choice is written as before"""
        a, mine, b, cb = await self.ready()
        since = time.time() - 1
        real = b.check_close_from_saved_state

        def check_then_reach(c):
            out = real(c)
            b._ss_note_reach(bytes(cb.node_id))
            return out
        b.check_close_from_saved_state = check_then_reach
        refusal = b.set_saved_state_choice(mine.channel_id, '1d', since=since)
        self.assertEqual(('reachable', None), (refusal, b._ss_entry(mine.channel_id.hex())['choice']))
