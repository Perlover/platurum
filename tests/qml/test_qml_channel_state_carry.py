"""Platurum, track state-carry (BR-299 part 1), plan v2 + edits E1-E3 of its re-check: the writer's side of field 5 — the
judge's line «carries my live channel», rule (г) over field 4 ∪ field 5 with (г′) and its N1 form (D5.3c), `_behind_of`
over field 5, the one constant that keeps the packages the base's, and what reaches the file when the carry changes.

Behaviour: the pure judge row by row (the pairs A / B / B2 / A′ of plan v1 §4 + v2 §4), then the real QEChannelBackup over
real wallets of one seed (the suite's MockLNWallet, files through qesaf.PlainDocuments). The expected values come from
outside the code under test: verdicts typed from design state-lock §5.4 / §5.6 and plan v2 D5, the plaintext and the hash
chain typed by hand (tests/channel_carry_helpers.py), the file's sha256 and mtime, the merge verdict of a second wallet.

Fix round 1 (cause PROOF — the cells of the reviews): TestTheRealPlaceReading (B P-1: the judge over the REAL place
reading), TestTheRestoreFromZ (B P-3: a restore through the REAL source reader), TestAnIdOnlyEntry (B P-2: an id-only
entry of field 5 is not a record, also in the rounds after C-ZM3/4), TestTheLineOverEveryChannel (A F-A1: the line for
a channel A did not open), TestTheJobCarriesTheCarry (A F-A2: the writer's job and the sheet hand the judge the carry).
"""
import asyncio
import os
from unittest import mock

from PyQt6.QtCore import Qt

from electrum.lnchannel import ChannelState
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
            # R-CARRY-DOWNGRADE (F6), closed by carry-harden plan v1 D2: a build with the constant off on its own place
            # written with it on — the job now carries the core's `known` (and no carry); N1-5 keeps «no known → stop»
            ('J-DOWN with the core\'s known', self.j(place_reading(f5=[K]), carried={}, known={CID1: (K,)}, live=set(),
                                                    place=own_z),
             (True, None, 'v', None)),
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
        self.assertEqual(f5_by_hand([mine.channel_id], [k]), dict(tlvs_of(self.plain(b, path))).get(5))  # B N-7
        drop(a, b, mine, static)
        qb.request_write()
        await self.until(lambda: self.place(b)['written_hash'] not in (None, first))
        self.assertEqual((None, f5_by_hand([mine.channel_id], [])),
                         (self.place(b)['error'], dict(tlvs_of(self.plain(b, path))).get(5)))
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


# --- fix round 1 (cause PROOF): the cells of review B (P-1, P-2, P-3) and of review A (F-A1, F-A2) -------------------

class TestTheRealPlaceReading(_Carry):
    """review B P-1 (its mutations place-ids-only, place-no-bytes): the judge's inputs `carried` (WITH the records) and
    `state_bytes` as the REAL read_channel_backup_place hands them over, and the judge's verdicts on those real readings —
    the rows of TestTheCarryJudge build their readings by hand. Expected: typed from design state-lock §5.4 п. 2 (rule (г′),
    Р-4), §5.6 and plan v2 D1, D5; the records are typed by hand (rec)."""

    async def test_the_real_reader_feeds_field_5_and_field_4_bytes_to_the_judge(self):
        a, mine, static, k = self.setup_a()
        c = mine.channel_id
        ctn = ChannelStateRecord.from_bytes(k).ctn          # an input, not an expectation
        stale = rec(c, kind=2, ctn=ctn)                      # A's stale K that B never saw (typed by hand)
        newer = rec(c, kind=1, ctn=ctn + 2)                  # a carried state newer than A's live one (typed by hand)
        node = a.node_keypair.pubkey
        # A′'s package: A's channel carried in field 5 — K and the stale K
        r18b = a.read_channel_backup_place(a.export_channel_backup_records(
            [static], seq=4, node=node, states=[], carried_ids=[c], carried=[k, stale]))
        # A's X: field 4 = K byte for byte
        rx = a.read_channel_backup_place(a.export_channel_backup_records([static], seq=4, node=node, states=[k]))
        # B2's package carrying A's channel at a ctn above A's
        rb2 = a.read_channel_backup_place(a.export_channel_backup_records(
            [static], seq=4, node=node, states=[], carried_ids=[c], carried=[newer]))
        self.assertEqual(({c: tuple(sorted([k, stale]))}, {c: k}, {c: (newer,)}),
                         (dict(r18b.carried), dict(rx.state_bytes), dict(rb2.carried)))

        def j(reading, **kw):
            v = judge(reading, dict(cbm.PLACE_DEFAULTS), our_ids=frozenset({c}), gone_ids=frozenset(), node=node,
                      package_seq=5, **kw)
            return v.write, v.error, v.channel, tuple(b[:3] for b in v.behind)

        rows = [
            ('P18b on the real reading: a record at our top we do not carry',
             j(r18b, states={}, live_ids=frozenset(), carried={c: (k,)}, known={}), (False, 'state_ahead', c, ())),
            ('P6 on the real reading: X holds our carried bytes',
             j(rx, states={}, live_ids=frozenset(), carried={c: (k,)}, known={}), (True, None, None, ())),
            ('B6 on the real reading: A is behind by a carried newer record',
             j(rb2, states={c: ChannelStateRecord.from_bytes(k).summary()}, live_ids=frozenset({c}), carried=None,
               known=None), (False, 'second_device', c, ((c, ctn + 2, False),))),  # `**first`: the channel of the proof
        ]
        self.assertEqual([(n, e) for n, _g, e in rows], [(n, g) for n, g, _e in rows])


class TestTheRestoreFromZ(_Carry):
    """review B P-3 (its mutation src-drop): B's REAL writer (the constant on) writes Z; another wallet of the words reads
    Z through the REAL read_channel_backup_source and merges it — a restore from B's files keeps A's state (Р9), and an
    echo never outranks A's live stale through the real parser (T3: different kinds, empty provenance → conflict,
    design state-lock §5.5)"""

    async def test_b2_from_b_s_file_keeps_a_s_state_and_the_echo_never_outranks(self):
        self.carry_on()
        a, mine, static, k = self.setup_a()
        c = mine.channel_id
        b = self.b_of(a, static, k)
        path = self.file('z.txt')
        self.add_place(b, path)
        self.make(b)
        await self.written(b, path)
        with open(path, 'rb') as f:
            data = f.read()
        b2 = self.alice()
        b2.import_channel_backup_packages(list(b2.read_channel_backup_source(data, legacy=False).packages))
        e = b2._ss_entry(c.hex())
        v = saved_state_verdict(e['records'], e['nostate'])
        self.assertEqual(([{'r': k.hex(), 'seen': {}}], 'clean'), (e['records'], v.verdict))
        self.assertEqual(k, v.record.to_bytes())
        # T3 through the real parser: Z (clean K) + A's X with a stale K at the same ctn → conflict
        stale = rec(c, kind=2, ctn=ChannelStateRecord.from_bytes(k).ctn)
        b3 = self.alice()
        b3.import_channel_backup_packages(list(b3.read_channel_backup_source(data, legacy=False).packages) + [
            ChannelBackupSourcePackage(records=(static,), seq=1, node=a.node_keypair.pubkey, states=(stale,),
                                       states_field=True)])
        e3 = b3._ss_entry(c.hex())
        self.assertEqual('conflict', saved_state_verdict(e3['records'], e3['nostate']).verdict)


class TestAnIdOnlyEntry(_Carry):
    """review B P-2 (its mutation judge-idonly): plan v2 D5.3, the last sentence — a place's field-5 id without a record is
    not a record; B's own place keeps being written in the rounds AFTER its carry dropped to the id only (the round after
    the one C-ZM3/4 measure), with and without a merge record (`known`)"""

    def j(self, reading, **kw):
        """the judge's answer as a VALUE: (write, error, rule, channel), or ('raised', 'Type: text') — a judge that raises
        fails this cell's assertion, not the cell's call (fix round 1: the `known` row went red by an exception)"""
        own_z = dict(cbm.PLACE_DEFAULTS, written_ids=[CID1.hex()], written_hash='00' * 32, written_seq=2)
        try:
            v = judge(reading, own_z, our_ids=frozenset({CID1}), gone_ids=frozenset(), node=NODE_A, package_seq=5,
                      states={}, live_ids=frozenset(), **kw)
        except Exception as e:
            return 'raised', f'{type(e).__name__}: {e}'
        return v.write, v.error, v.rule, v.channel

    async def test_an_id_only_place_entry_is_not_a_record(self):  # D5.3, the last sentence
        self.assertEqual((True, None, 'v', None), self.j(place_reading(id_only=[CID1]), carried={CID1: ()}, known={}))

    async def test_an_id_only_place_entry_with_known(self):  # the proof / gap shape
        self.assertEqual((True, None, 'v', None), self.j(place_reading(id_only=[CID1]), carried={CID1: ()},
                                                         known={CID1: (K,)}))

    async def written_again(self, b, qb, before):
        """a change of the package (a tombstone), a round; (the place's error, «its hash moved»)"""
        update_store(b.wallet.db, lambda st: st['gone_ids'].append('ee' * 32))
        qb.request_write()
        await self.until(lambda: self.place(b)['error'] is not None or self.place(b)['written_hash'] not in (None, before))
        return self.place(b)['error'], self.place(b)['written_hash'] not in (None, before)

    async def test_b_s_own_place_after_the_id_only_write_is_written_again(self):
        self.carry_on()
        a, mine, static, k = self.setup_a()
        b = self.b_of(a, static)                  # A's package without a state of c: no merge entry → c travels as its id
        path = self.file('z.txt')
        self.add_place(b, path)
        qb = self.make(b)
        first = (await self.written(b, path))['written_hash']
        self.assertEqual(f5_by_hand([mine.channel_id], []), dict(tlvs_of(self.plain(b, path))).get(5))  # the id only
        self.assertEqual((None, True), await self.written_again(b, qb, first))

    async def test_b_s_own_place_after_a_proof_is_written_again(self):
        """the `known` shape through the real writer: C-ZM3's transition (a proof → c as its id only, `known` = K), then
        one more round — the writer's judge must not take the id for a record (a judge that raises: the place's `io`)"""
        self.carry_on()
        a, mine, static, k = self.setup_a()
        b = self.b_of(a, static, k)
        path = self.file('z.txt')
        self.add_place(b, path)
        qb = self.make(b)
        first = (await self.written(b, path))['written_hash']
        with b.db.lock:
            b.db.get_dict('imported_channel_proofs')[mine.channel_id.hex()] = {'ts': 1, 'nrn': 9, 'ctn': 0}
        qb.request_write()
        await self.until(lambda: self.place(b)['error'] is not None or self.place(b)['written_hash'] not in (None, first))
        second = self.place(b)['written_hash']
        self.assertEqual((None, f5_by_hand([mine.channel_id], [])),  # C-ZM3's measure: the place holds the id only
                         (self.place(b)['error'], dict(tlvs_of(self.plain(b, path))).get(5)))
        self.assertEqual((None, True), await self.written_again(b, qb, second))


class TestTheLineOverEveryChannel(_Carry):
    """review A F-A1 (plan v2 D5: `live_ids` = EVERY channel of lnworker.channels, the round's and the first look's): the
    line «carries my live channel» for a channel A did NOT open — incoming: open, closing, still opening — that B carries
    as its id only; through the real QEChannelBackup of A: a round (the writer's job; acceptance 5, ЗМ8: the file
    untouched — sha and mtime) and the sheet's look before any round (F9). Expected: design state-lock §5.4 «carries my
    live channel» → second_device whatever the package's number."""
    maxDiff = None

    SHAPES = (('incoming, open', ChannelState.OPEN), ('incoming, closing', ChannelState.CLOSING),
              ('incoming, opening', ChannelState.OPENING))

    def a_with(self, state, name):
        """A with ONE channel, opened by the other node, in `state`; A's counter 5 above B's number 2; B's package (B
        imported A's record without a state of it) carries the channel in field 5 as its id only"""
        a = self.alice()
        mine, theirs = self.pair(a, own=False)
        static = a.create_channel_backup(mine.channel_id).to_bytes()
        mine._state = state
        update_store(a.wallet.db, lambda st: st.update(package_seq=5))
        b = self.b_of(a, static)
        text = b.export_channel_backup_records([static], seq=2, node=b.node_keypair.pubkey, states=[],
                                               carried_ids=[mine.channel_id], carried=[])
        return a, mine, self.file(name, (text + '\n').encode())

    async def test_c_zm8_a_round_never_overwrites_a_carrier_of_a_channel_a_did_not_open(self):
        got = []
        for name, state in self.SHAPES:
            a, mine, path = self.a_with(state, f'x-{state.name.lower()}.txt')
            self.add_place(a, path)
            before = (sha(path), os.stat(path).st_mtime_ns)
            self.make(a)
            await self.until(lambda: self.place(a)['error'] is not None or self.place(a)['written_hash'] is not None)
            await asyncio.sleep(0.3)
            got.append((name, mine.is_initiator(), mine.get_state(), self.place(a)['error'],
                        (sha(path), os.stat(path).st_mtime_ns) == before))
        self.assertEqual([(name, False, state, 'second_device', True) for name, state in self.SHAPES], got)

    async def test_j_cls_the_sheet_before_any_round_a_channel_a_did_not_open(self):
        got = []
        for name, state in self.SHAPES:
            a, mine, path = self.a_with(state, f'x-{state.name.lower()}.txt')
            qb = self.make(a, start=False)
            out = []
            qb._classified.connect(lambda pid, error, stop, out=out: out.append((pid, error)),
                                   Qt.ConnectionType.DirectConnection)
            qb._classify(dict(cbm.PLACE_DEFAULTS, id='x', uri=qesaf.PlainDocuments.uri_for(path)))
            await self.until(lambda: bool(out))
            got.append((name, out))
        self.assertEqual([(name, [('x', 'second_device')]) for name, _s in self.SHAPES], got)


class TestTheJobCarriesTheCarry(_Carry):
    """review A F-A2: the writer's job (_execute) and the sheet (_classify) hand the judge the carry (and `known`, the
    last cell — a hole of the fixer's own mutation). With the constant on,
    B's own Z — field 5 = A's channel WITH A's record — is written again on B's next round and is a writable place for the
    sheet; a judge without the carry would take that record for one B does not vouch for (rule −1 → state_ahead, plan
    v2 D5.3; rows P8a / P9 of TestTheCarryJudge as pure rows)."""

    async def b_wrote_z(self):
        self.carry_on()
        a, mine, static, k = self.setup_a()
        b = self.b_of(a, static, k)
        path = self.file('z.txt')
        self.add_place(b, path)
        qb = self.make(b)
        first = (await self.written(b, path))['written_hash']
        self.assertEqual(f5_by_hand([mine.channel_id], [k]), dict(tlvs_of(self.plain(b, path))).get(5))  # Z carries K
        return b, qb, path, first, mine, k

    async def test_b_s_own_z_with_records_is_written_again(self):
        b, qb, path, first, mine, k = await self.b_wrote_z()
        update_store(b.wallet.db, lambda st: st['gone_ids'].append('ee' * 32))  # any change of the package
        qb.request_write()
        await self.until(lambda: self.place(b)['error'] is not None or self.place(b)['written_hash'] not in (None, first))
        self.assertEqual((None, True, f5_by_hand([mine.channel_id], [k])),
                         (self.place(b)['error'], self.place(b)['written_hash'] not in (None, first),
                          dict(tlvs_of(self.plain(b, path))).get(5)))

    async def test_the_sheet_reads_b_s_own_z_as_writable(self):
        b, qb, path, first, mine, k = await self.b_wrote_z()
        got = []
        qb._classified.connect(lambda pid, error, stop: got.append((pid, error)), Qt.ConnectionType.DirectConnection)
        qb._classify(dict(cbm.PLACE_DEFAULTS, id='x', uri=qesaf.PlainDocuments.uri_for(path)))
        await self.until(lambda: bool(got))
        self.assertEqual([('x', None)], got)

    async def test_the_sheet_after_a_proof_reads_a_copy_holding_known_as_writable(self):
        """row N1-1 of TestTheCarryJudge through the sheet (plan v2 D4, D5.3c): after a proof B carries the channel as its id
        only and its merge record K is `known`; a chosen file that still holds K in field 5 (a copy of Z from before the
        proof) is a writable place — a sheet whose judge lost `known` would stop it as state_ahead"""
        b, qb, path, first, mine, k = await self.b_wrote_z()
        with open(path, 'rb') as f:
            old = self.file('z-old.txt', f.read())
        with b.db.lock:
            b.db.get_dict('imported_channel_proofs')[mine.channel_id.hex()] = {'ts': 1, 'nrn': 9, 'ctn': 0}
        qb.request_write()
        await self.until(lambda: self.place(b)['error'] is not None or self.place(b)['written_hash'] not in (None, first))
        c = mine.channel_id
        self.assertEqual((None, {c: ()}, {c: (k,)}), (self.place(b)['error'], qb.package().carried, qb.package().known))
        got = []
        qb._classified.connect(lambda pid, error, stop: got.append((pid, error)), Qt.ConnectionType.DirectConnection)
        qb._classify(dict(cbm.PLACE_DEFAULTS, id='x', uri=qesaf.PlainDocuments.uri_for(old)))
        await self.until(lambda: bool(got))
        self.assertEqual([('x', None)], got)
