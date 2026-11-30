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
import threading
import time
from unittest import mock

from electrum import util
from electrum.lnchannel import ChannelState
from electrum.lnutil import ChannelStateRecord, RevocationStore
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
        self.assertEqual(('reachable', [], None), (out.refusal, self.broadcast, b.wallet.adb.get_transaction(mine.force_close_tx().txid())))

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
        self.assertIsNone(b.wallet.adb.get_transaction(pub['txid']))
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

    async def test_v14_v13_not_accepted_then_the_node_answers(self):  # Б1
        a, mine, b, cb = await self.ready()
        adb = b.wallet.adb
        real_add = adb.add_transaction
        adb.add_transaction = lambda tx, **kw: real_add(tx, allow_unrelated=True)  # B has no history in a cell
        seen = []

        async def refuse(tx):
            seen.append(adb.get_transaction(tx.txid()) is not None)  # added right before the broadcast
            raise RuntimeError('the server said no')
        b.network.broadcast_transaction = refuse
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        txid = mine.force_close_tx().txid()
        self.assertEqual(('not_accepted', txid, [True]), (out.state, out.txid, seen))
        self.assertIsNone(b.wallet.adb.get_transaction(txid))  # V14: no local commitment between tries
        self.node_on = True
        retry = await b.close_channel_from_saved_state(mine.channel_id, trigger='retry')
        self.assertEqual(('reachable', 'withdrawn'), (retry.refusal, b._ss_entry(mine.channel_id.hex())['published']['state']))
        self.assertIsNone(b.wallet.adb.get_transaction(txid))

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

