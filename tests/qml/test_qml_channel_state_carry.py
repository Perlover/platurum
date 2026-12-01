"""Platurum, track state-carry (BR-299 part 1), plan v2 + edits E1-E3 of its re-check: the writer's side of field 5 — the
judge's line «carries my live channel», rule (г) over field 4 ∪ field 5 with (г′) and its N1 form (D5.3c), `_behind_of`
over field 5, the one constant that keeps the packages the base's, and what reaches the file when the carry changes.

Behaviour: the pure judge row by row (the pairs A / B / B2 / A′ of plan v1 §4 + v2 §4), then the real QEChannelBackup over
real wallets of one seed (the suite's MockLNWallet, files through qesaf.PlainDocuments). The expected values come from
outside the code under test: verdicts typed from design state-lock §5.4 / §5.6 and plan v2 D5, the plaintext and the hash
chain typed by hand (tests/channel_carry_helpers.py), the file's sha256 and mtime, the merge verdict of a second wallet.
"""
import asyncio
import os
from unittest import mock

from PyQt6.QtCore import Qt

from electrum.lnutil import ChannelStateRecord, channel_backup_body, _decrypt_channel_backup_body
from electrum.lnworker import ChannelBackupPlaceReading, ChannelBackupSourcePackage, saved_state_verdict

from electrum.gui.qml import qesaf
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml.qechannelbackup import judge, _behind_of, update_store

from ..channel_carry_helpers import f5_by_hand, tlv, tlvs_of, hash_by_hand
from ..test_channel_state_backup import record_by_hand, field_by_hand
from ..test_channel_backup_restore import package_of, tail_of
from .test_qml_channel_backup_writer import _Case, sha, NODE_A, NODE_B, CID1, CID2, CID3, H1

CA = b'\xa1' * 32   # a channel of A′ (its own)
STAMP = 1_700_000_321


def rec(cid=CID1, kind=1, ctn=7, **kw) -> bytes:
    """a state record typed by hand: kind 1 clean, 2 stale, 3 final"""
    if kind != 1:
        kw.setdefault('buckets', ((0, b'\x51' * 32, 2 ** 48 - 1 - 3),))
    return record_by_hand(cid=cid, kind=kind, ctn=ctn, **kw)


def summ(raw: bytes):
    return ChannelStateRecord.from_bytes(raw).summary()


def cid_of(raw: bytes) -> bytes:
    return ChannelStateRecord.from_bytes(raw).channel_id


def place_reading(*, ids=(CID1,), seq=3, node=NODE_A, f4=(), f5=(), id_only=(), unknown5=False):
    """a place: field 4 `f4`, field 5 `f5` (+ ids without records `id_only`)"""
    carried = {cid: () for cid in id_only}
    for raw in f5:
        carried[cid_of(raw)] = tuple(sorted(carried.get(cid_of(raw), ()) + (raw,)))
    return ChannelBackupPlaceReading(kind='records', ids=frozenset(ids), hash=H1, seq=seq, node=node,
                                     states={cid_of(b): summ(b) for b in f4}, state_bytes={cid_of(b): b for b in f4},
                                     carried=carried, carried_ids=frozenset(carried), carried_unknown=unknown5)


K, K_STALE, K_FINAL = rec(), rec(kind=2), rec(kind=3, buckets=())
K1, K3, K_OLD = rec(ctn=8), rec(ctn=10), rec(ctn=5)
# the same (ctn, kind) as K_STALE, one more revocation secret of the other node: the same identity, other bytes
K_STALE_MORE = rec(kind=2, index=2 ** 48 - 1 - 4, buckets=((0, b'\x51' * 32, 2 ** 48 - 1 - 3), (1, b'\x52' * 32, 2 ** 48 - 1 - 2)))


class TestTheCarryJudge(_Case):
    """every row a pair or a rule of plan v2 D5; (write, error, rule, channel)"""
    maxDiff = None

    def j(self, reading, *, our=(CID1,), states=None, live=None, carried=None, known=None, place=None, seq=5):
        v = judge(reading, place or dict(cbm.PLACE_DEFAULTS), our_ids=frozenset(our), gone_ids=frozenset(), node=NODE_A,
                  package_seq=seq, states={} if states is None else states, live_ids=live, carried=carried, known=known)
        return v.write, v.error, v.rule, v.channel

    async def test_the_pairs_and_the_rules(self):
        a_states = {CID1: summ(K)}
        own_z = dict(cbm.PLACE_DEFAULTS, written_ids=[CID1.hex()], written_hash='00' * 32, written_seq=2)
        rows = [
            # the line «carries my live channel» (D5.2) — A judges a carrier's package
            ('P1 A, B carries c, B number <= counter', self.j(place_reading(f5=[K], seq=3), states=a_states, live={CID1}),
             (False, 'second_device', 'carried_live', None)),
            ('P2 A, B number > counter', self.j(place_reading(f5=[K], seq=6), states=a_states, live={CID1}),
             (False, 'second_device', 'carried_live', None)),
            ('J-ID A, c carried as its id only', self.j(place_reading(id_only=[CID1]), states=a_states, live={CID1}),
             (False, 'second_device', 'carried_live', None)),
            ('P3 A, B2 carries c and B\'s b', self.j(place_reading(ids=(CID1, CID2), f5=[K, rec(CID2)]), states=a_states,
                                                     live={CID1}),
             (False, 'second_device', 'carried_live', None)),
            ('P4 A, A′ carries c (older)', self.j(place_reading(f5=[K_OLD]), states=a_states, live={CID1}),
             (False, 'second_device', 'carried_live', None)),
            ('the line needs live_ids (None: silent)', self.j(place_reading(f5=[K]), states=a_states, live=None),
             (True, None, 'v', None)),
            ('rule a over field 5: a newer stale of our live channel', self.j(place_reading(f5=[rec(kind=2, ctn=9)]),
                                                                             states=a_states),
             (False, 'state_ahead', 'state_ahead', CID1)),
            # B judges A's X: (г′) over field 4 (D5.3b)
            ('P5a B, X holds clean K+1', self.j(place_reading(f4=[K1]), carried={CID1: (K,)}, live=set()),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('P5b B, X holds stale K (ЗМ9)', self.j(place_reading(f4=[K_STALE]), carried={CID1: (K,)}, live=set()),
             (False, 'state_ahead', 'state_ahead', CID1)),
            # my own mutation's hole (rule (г′) by identity instead of bytes, 0 red of 276): the place's richer record of
            # the same (ctn, kind) is never erased by a poorer carry — the extra secret is what a justice needs
            ('P5c B, X holds A\'s stale K with one more secret', self.j(place_reading(f4=[K_STALE_MORE]),
                                                                        carried={CID1: (K_STALE,)}, live=set()),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('N1-7 field 5 stale K with one more secret than known', self.j(place_reading(f5=[K_STALE_MORE]),
                                                                           carried={CID1: ()}, known={CID1: (K_STALE,)},
                                                                           live=set()),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('P6 B, X holds our carried bytes', self.j(place_reading(f4=[K]), carried={CID1: (K,)}, live=set()),
             (True, None, 'v', None)),
            ('J-X-off B, the constant off: no carry in the job', self.j(place_reading(f4=[K]), carried=None, live=set()),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('(г′) the place lower than ours', self.j(place_reading(f4=[K_OLD]), carried={CID1: (K,)}, live=set()),
             (True, None, 'v', None)),
            ('P7 B, B2 carries B\'s live b', self.j(place_reading(ids=(CID2,), f5=[rec(CID2)]), our=(CID2,),
                                                    states={CID2: summ(rec(CID2))}, live={CID2}),
             (False, 'second_device', 'carried_live', None)),
            ('P8a B, own Z, the carry grew at K', self.j(place_reading(f5=[K]), carried={CID1: (K, K_STALE)}, live=set(),
                                                         place=own_z),
             (True, None, 'v', None)),
            ('P8b B, own Z, the carry moved to K+3', self.j(place_reading(f5=[K]), carried={CID1: (K3,)}, live=set(),
                                                            place=own_z),
             (True, None, 'v', None)),
            ('P9 B2, B\'s Z', self.j(place_reading(f5=[K]), carried={CID1: (K,)}, live=set()),
             (True, None, 'v', None)),
            ('P18a B, A′\'s package within our carry', self.j(place_reading(f5=[K]), carried={CID1: (K,)}, live=set()),
             (True, None, 'v', None)),
            ('P18b B, A′ holds a record at our top we do not carry', self.j(place_reading(f5=[K, K_STALE]),
                                                                           carried={CID1: (K,)}, live=set()),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('P18c B, A′\'s own channel in its field 4', self.j(place_reading(ids=(CID1, CA), f4=[rec(CA)], f5=[K]),
                                                               carried={CID1: (K,)}, live=set()),
             (False, 'state_ahead', 'state_ahead', CA)),
            ('P19 B2, A wrote after the import', self.j(place_reading(f4=[K1]), carried={CID1: (K,)}, live=set()),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('P20 B2, A did not write', self.j(place_reading(f4=[K]), carried={CID1: (K,)}, live=set()),
             (True, None, 'v', None)),
            # N1 in the checker's form (D5.3c): an id-only carry with a merge record
            ('N1-1 own Z, field 5 = known', self.j(place_reading(f5=[K]), carried={CID1: ()}, known={CID1: (K,)},
                                                  live=set(), place=own_z),
             (True, None, 'v', None)),
            ('N1-2 own Z, known moved to K+3', self.j(place_reading(f5=[K]), carried={CID1: ()}, known={CID1: (K3,)},
                                                     live=set(), place=own_z),
             (True, None, 'v', None)),
            ('N1-3 an echo stale K not seen (A′)', self.j(place_reading(f5=[K, K_STALE]), carried={CID1: ()},
                                                         known={CID1: (K,)}, live=set()),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('N1-3f an echo final K not seen', self.j(place_reading(f5=[K_FINAL]), carried={CID1: ()}, known={CID1: (K,)},
                                                     live=set()),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('N1-4 A\'s own record in field 4', self.j(place_reading(f4=[K]), carried={CID1: ()}, known={CID1: (K,)},
                                                      live=set()),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('N1-5 no merge record', self.j(place_reading(f5=[K]), carried={CID1: ()}, known={}, live=set(), place=own_z),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('N1-6 field 5 above known', self.j(place_reading(f5=[K1]), carried={CID1: ()}, known={CID1: (K,)},
                                               live=set(), place=own_z),
             (False, 'state_ahead', 'state_ahead', CID1)),
            # R-CARRY-DOWNGRADE (F6): pinned — a build with the constant off on its own place written with it on
            ('J-DOWN the residual', self.j(place_reading(f5=[K]), carried=None, known=None, live=set(), place=own_z),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('an unknown field 5', self.j(place_reading(unknown5=True), states=a_states, live={CID1}),
             (False, 'diverged', 'diverged', None)),
        ]
        self.assertEqual([(name, expected) for name, _got, expected in rows], [(name, got) for name, got, _e in rows])

    async def test_b6_behind_of_field_5(self):
        ours = {CID1: summ(K)}
        rows = [
            ('a carried record newer than ours', _behind_of(place_reading(f5=[rec(ctn=9)]), ours), ((CID1, 9, False, None),)),
            ('a carried final at our ctn', _behind_of(place_reading(f5=[K_FINAL]), ours), ((CID1, 7, True, None),)),
            ('the same state carried', _behind_of(place_reading(f5=[K]), ours), ()),
            ('field 4 at 8, field 5 at 9', _behind_of(place_reading(f4=[K1], f5=[rec(ctn=9)]), ours),
             ((CID1, 9, False, None),)),
        ]
        self.assertEqual([(n, e) for n, _g, e in rows], [(n, g) for n, g, _e in rows])


class _Carry(_Case):
    """A: a wallet with a live channel; B (and B2): further wallets of the same words importing A's package"""

    def setup_a(self):
        a = self.alice()
        mine, theirs = self.pair(a, own=True)
        static = a.create_channel_backup(mine.channel_id).to_bytes()
        k = mine.state_backup_record(lambda *x: STAMP).to_bytes()
        return a, mine, static, k

    def b_of(self, a, static, *states, seq=3, states_field=True):
        b = self.alice()
        b.import_channel_backup_packages([ChannelBackupSourcePackage(
            records=(static,), seq=seq, node=a.node_keypair.pubkey, states=tuple(states), states_field=states_field)])
        return b

    def plain(self, lw, path) -> bytes:
        with open(path, 'rb') as f:
            text = f.read().decode().strip()
        return _decrypt_channel_backup_body(channel_backup_body(text), lw._channel_backup_key())

    def carry_on(self):
        p = mock.patch.object(cbm, 'CARRY_STATES', True)
        p.start()
        self.addCleanup(p.stop)


class TestTheConstant(_Carry):
    """K, K-Share (D3, F4): the constant off — the base's bytes; on — field 5"""

    async def test_k_off_the_package_of_before(self):
        self.assertFalse(cbm.CARRY_STATES)
        a, mine, static, k = self.setup_a()
        b = self.b_of(a, static, k)
        path = self.file('z.txt')
        self.add_place(b, path)
        qb = self.make(b)
        await self.written(b, path)
        node = a.node_keypair.pubkey
        self.assertEqual(package_of(static) + tail_of(seq=1, node=node) + tlv(4, field_by_hand()), self.plain(b, path))
        self.assertEqual(hash_by_hand([static]), qb.package().hash)
        share = self.plain_of_text(b, qb.share_text())
        self.assertEqual([(1, (2).to_bytes(8, 'big')), (2, node), (4, bytes([1, 1, 0]))], tlvs_of(share))

    async def test_k_on_field_5_with_the_merge_top(self):
        self.carry_on()
        a, mine, static, k = self.setup_a()
        b = self.b_of(a, static, k)
        path = self.file('z.txt')
        self.add_place(b, path)
        qb = self.make(b)
        await self.written(b, path)
        node = a.node_keypair.pubkey
        self.assertEqual(package_of(static) + tail_of(seq=1, node=node) + tlv(4, field_by_hand())
                         + tlv(5, f5_by_hand([mine.channel_id], [k])), self.plain(b, path))
        self.assertEqual(hash_by_hand([static], [], [mine.channel_id], [k]), qb.package().hash)
        share = self.plain_of_text(b, qb.share_text())  # «Share» never carries field 5 (F4)
        self.assertEqual([(1, (2).to_bytes(8, 'big')), (2, node), (4, bytes([1, 1, 0]))], tlvs_of(share))

    @staticmethod
    def plain_of_text(lw, text):
        return _decrypt_channel_backup_body(channel_backup_body(text.strip()), lw._channel_backup_key())


class TestWhatReachesTheFile(_Carry):
    """C-ZM3/4 (F1 = E1, ЗМ3, ЗМ4 end to end; N1's «does not freeze»): the carry drops to the id only → the next round
    rewrites B's own file; a restore from it has no state of the channel"""

    async def _carry_drops(self, drop):
        self.carry_on()
        a, mine, static, k = self.setup_a()
        b = self.b_of(a, static, k)
        path = self.file('z.txt')
        self.add_place(b, path)
        qb = self.make(b)
        first = (await self.written(b, path))['written_hash']
        self.assertEqual(f5_by_hand([mine.channel_id], [k]), dict(tlvs_of(self.plain(b, path)))[5])
        drop(a, b, mine, static)
        qb.request_write()
        await self.until(lambda: self.place(b)['written_hash'] not in (None, first))
        self.assertEqual((None, f5_by_hand([mine.channel_id], [])),
                         (self.place(b)['error'], dict(tlvs_of(self.plain(b, path)))[5]))
        self.assertEqual(hash_by_hand([static], [], [mine.channel_id], []), qb.package().hash)
        b2 = self.alice()
        with open(path, 'rb') as f:
            src = b2.read_channel_backup_source(f.read(), legacy=False)
        b2.import_channel_backup_packages(list(src.packages))
        e = b2._ss_entry(mine.channel_id.hex())
        self.assertEqual(([], 'none'), (e['records'], saved_state_verdict(e['records'], e['nostate']).verdict))

    async def test_c_zm3_a_proof(self):
        def proof(a, b, mine, static):
            with b.db.lock:
                b.db.get_dict('imported_channel_proofs')[mine.channel_id.hex()] = {'ts': 1, 'nrn': 9, 'ctn': 0}
        await self._carry_drops(proof)

    async def test_c_zm4_a_gap(self):
        def gap(a, b, mine, static):  # a newer package of the node without field 4: the merge verdict becomes `gap`
            b.import_channel_backup_packages([ChannelBackupSourcePackage(records=(static,), seq=9,
                                                                         node=a.node_keypair.pubkey, states_field=False)])
            e = b._ss_entry(mine.channel_id.hex())
            self.assertEqual('gap', saved_state_verdict(e['records'], e['nostate']).verdict)
        await self._carry_drops(gap)


class TestTheCarrierFile(_Carry):

    def carrier_file(self, a, mine, static, *, seq):
        """B's package written by B's core into A's file: field 4 empty (B has no channel of its own), B's ids ⊆ A's ids,
        field 5 = A's channel with A's own state record (F3)"""
        b = self.b_of(a, static, mine.state_backup_record(lambda *x: STAMP).to_bytes())
        k = mine.state_backup_record(lambda *x: STAMP).to_bytes()
        text = b.export_channel_backup_records([static], seq=seq, node=b.node_keypair.pubkey, states=[],
                                               carried_ids=[mine.channel_id], carried=[k])
        return self.file('x.txt', (text + '\n').encode())

    async def test_c_zm8_a_never_overwrites_a_carrier(self):
        a, mine, static, k = self.setup_a()
        update_store(a.wallet.db, lambda st: st.update(package_seq=5))  # A's counter 5 > B's number 2
        path = self.carrier_file(a, mine, static, seq=2)
        self.add_place(a, path)
        before = (sha(path), os.stat(path).st_mtime_ns)
        self.make(a)
        await self.until(lambda: self.place(a)['error'] is not None)
        await asyncio.sleep(0.3)
        self.assertEqual(('second_device', before), (self.place(a)['error'], (sha(path), os.stat(path).st_mtime_ns)))

    async def test_j_cls_the_sheet_before_any_round(self):  # F9
        a, mine, static, k = self.setup_a()
        update_store(a.wallet.db, lambda st: st.update(package_seq=5))
        path = self.carrier_file(a, mine, static, seq=2)
        qb = self.make(a, start=False)
        got = []
        qb._classified.connect(lambda pid, error, stop: got.append((pid, error)), Qt.ConnectionType.DirectConnection)
        qb._classify(dict(cbm.PLACE_DEFAULTS, id='x', uri=qesaf.PlainDocuments.uri_for(path)))
        await self.until(lambda: bool(got))
        self.assertEqual([('x', 'second_device')], got)
