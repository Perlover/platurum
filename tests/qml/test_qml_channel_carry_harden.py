"""Platurum, track carry-harden (BR-337, BR-338), plan v1 + edits E1-E5 of its check: the writer's side, through the REAL
QEChannelBackup over real wallets of one seed (the suite's MockLNWallet, files through qesaf.PlainDocuments).

- TestAnUnreadableCarry (D1, F-A4; edit E3): B's stored merge record of a channel is one this build cannot read — with the
  constant ON one round writes EVERY place, the channel travels as its id only, the stored entry is untouched, the sheet
  reads the place; with it OFF (the product) the package is the base's byte for byte and `known` holds the readable one.
- TestTheDowngrade (D2, R-CARRY-DOWNGRADE — the successor of J-DOWN): B wrote its own Z with field 5 (constant ON); with
  it OFF the next round writes Z again, exactly the base's bytes; the sheet reads Z as writable.
- TestTheCarryReachesThePlaces (D3, F13): after a proof, a re-read merge and an already-present import merge the place is
  rewritten WITHOUT any request of the cell; a fresh import of another channel likewise (the existing event).
- TestAStoppedPlace (D4, E1): a place stopped `state_ahead` is judged again when `known` changes at the SAME package hash
  (the constant OFF: `known` never moves the hash), and is not read again when `known` did not change.
- TestTheJudgeRows (E4 R-OFF-FOREIGN; D4's narrowing): pure judge rows.

The expected values come from outside the code under test: the plaintext and the hash typed by hand
(tests/channel_carry_helpers.py, test_channel_backup_restore.package_of / tail_of, test_channel_state_backup.field_by_hand),
verdicts typed from design state-lock §5.4 and plan v1 D1-D4.
"""
import asyncio
from unittest import mock

from PyQt6.QtCore import Qt

from electrum.lnutil import BCDataStream, ChannelStateRecord, channel_backup_body, _decrypt_channel_backup_body
from electrum.lnworker import ChannelBackupSourcePackage, ChannelBackupSource, SavedStateReading, _plain

from electrum.gui.qml import qesaf
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml.qechannelbackup import judge, update_store

from ..channel_carry_helpers import f5_by_hand, tlv, tlvs_of, hash_by_hand
from ..test_channel_state_backup import field_by_hand
from ..test_channel_backup_restore import package_of, tail_of
from .test_qml_channel_backup_writer import _Case, NODE_A, CID1
from .test_qml_channel_state_carry import place_reading, K, STAMP

SEED2 = b'\x52' * 32


def records_of(plain: bytes):
    """the records of a package's plaintext, sorted — a splitter typed here (version u16, compact n, n × (compact len,
    bytes))"""
    vds = BCDataStream()
    vds.write(plain)
    vds.read_uint16()
    return sorted(vds.read_bytes(vds.read_compact_size()) for _i in range(vds.read_compact_size()))


class _Harden(_Case):

    def carry_on(self):
        p = mock.patch.object(cbm, 'CARRY_STATES', True)
        p.start()
        self.addCleanup(p.stop)
        return p

    def a_with(self, n=1):
        """A with `n` live channels of its own: [(channel, its static record, its state record)]"""
        a = self.alice()
        out = []
        for seed in [None, SEED2][:n]:
            mine, _theirs = self.pair(a, own=True, **({} if seed is None else {'seed': seed}))
            out.append((mine, a.create_channel_backup(mine.channel_id).to_bytes(),
                        mine.state_backup_record(lambda *x: STAMP).to_bytes()))
        return a, out

    def b_of(self, a, statics, states=(), *, seq=3, states_field=True):
        b = self.alice()
        b.import_channel_backup_packages([ChannelBackupSourcePackage(
            records=tuple(statics), seq=seq, node=a.node_keypair.pubkey, states=tuple(states), states_field=states_field)])
        return b

    def plain(self, lw, path) -> bytes:
        with open(path, 'rb') as f:
            text = f.read().decode().strip()
        return _decrypt_channel_backup_body(channel_backup_body(text), lw._channel_backup_key())

    def f5(self, lw, path):
        """field 5 of the file's package, or 'no package' (a file never written) — a value for the assertion"""
        try:
            plain = self.plain(lw, path)
        except Exception:
            return 'no package'
        return dict(tlvs_of(plain)).get(5)

    @staticmethod
    def unreadable(b, cid, raw):
        """B's stored top of `cid` replaced by `raw` (a record this build cannot read), straight into the store"""
        with b.db.lock:
            b._ss_states()[cid.hex()] = dict(b._ss_entry(cid.hex()), records=[{'r': raw.hex(), 'seen': {}}])

    async def classify(self, qb, path):
        got = []
        qb._classified.connect(lambda pid, error, stop: got.append((pid, error)), Qt.ConnectionType.DirectConnection)
        qb._classify(dict(cbm.PLACE_DEFAULTS, id='x', uri=qesaf.PlainDocuments.uri_for(path)))
        await self.until(lambda: bool(got))
        return got

    async def moved(self, lw, pid, before):
        """a hang guard: wait until the place's written hash moves or it has an error; returns nothing"""
        await self.until(lambda: self.place(lw, pid)['error'] is not None
                         or self.place(lw, pid)['written_hash'] not in (None, before))


class TestAnUnreadableCarry(_Harden):

    async def test_on_every_place_written_the_channel_as_its_id_only(self):
        self.carry_on()
        a, [(mine, static, k)] = self.a_with()
        c = mine.channel_id
        b = self.b_of(a, [static], [k])
        self.unreadable(b, c, b'\x02' + k[1:])  # another record version (a build older than the one that wrote it)
        stored = _plain(b._ss_states()[c.hex()])
        z1, z2 = self.file('z1.txt'), self.file('z2.txt')
        self.add_place(b, z1, pid='z1')
        self.add_place(b, z2, pid='z2')
        qb = self.make(b)
        await self.until(lambda: all(self.place(b, p)['written_hash'] or self.place(b, p)['error'] for p in ('z1', 'z2')))
        self.assertEqual(((None, f5_by_hand([c], [])), (None, f5_by_hand([c], [])), True),
                         ((self.place(b, 'z1')['error'], self.f5(b, z1)), (self.place(b, 'z2')['error'], self.f5(b, z2)),
                          _plain(b._ss_states()[c.hex()]) == stored))
        self.assertEqual([('x', None)], await self.classify(qb, z1))

    async def test_off_the_base_bytes_and_known_of_the_readable_one(self):  # edit E3
        a, [(m1, s1, k1), (m2, s2, k2)] = self.a_with(2)
        b = self.b_of(a, [s1, s2], [k1, k2])
        self.unreadable(b, m1.channel_id, k1[:-1])  # a cut record
        z1, z2 = self.file('z1.txt'), self.file('z2.txt')
        self.add_place(b, z1, pid='z1')
        self.add_place(b, z2, pid='z2')
        qb = self.make(b)
        await self.until(lambda: all(self.place(b, p)['written_hash'] or self.place(b, p)['error'] for p in ('z1', 'z2')))
        node = a.node_keypair.pubkey
        base = (sorted([s1, s2]), [(1, (1).to_bytes(8, 'big')), (2, node), (4, field_by_hand())])
        self.assertEqual((None, base, None, base, hash_by_hand([s1, s2]), {m2.channel_id: (k2,)}),
                         (self.place(b, 'z1')['error'], (records_of(self.plain(b, z1)), tlvs_of(self.plain(b, z1))),
                          self.place(b, 'z2')['error'], (records_of(self.plain(b, z2)), tlvs_of(self.plain(b, z2))),
                          qb.package().hash, qb.package().known))


class TestTheDowngrade(_Harden):

    async def test_b_s_own_z_written_with_field_5_is_written_again_with_the_constant_off(self):
        on = self.carry_on()
        a, [(mine, static, k)] = self.a_with()
        b = self.b_of(a, [static], [k])
        z = self.file('z.txt')
        self.add_place(b, z)
        qb = self.make(b)
        first = (await self.written(b, z))['written_hash']
        self.assertEqual(f5_by_hand([mine.channel_id], [k]), self.f5(b, z))  # Z carries K (constant ON)
        on.stop()
        self.assertFalse(cbm.CARRY_STATES)
        qb.request_write()
        await self.moved(b, 'f1', first)
        node = a.node_keypair.pubkey
        self.assertEqual((None, package_of(static) + tail_of(seq=2, node=node) + tlv(4, field_by_hand()), hash_by_hand([static])),
                         (self.place(b)['error'], self.plain(b, z), qb.package().hash))
        self.assertEqual([('x', None)], await self.classify(qb, z))

    async def test_the_sheet_reads_z_as_the_on_build_left_it(self):
        on = self.carry_on()
        a, [(mine, static, k)] = self.a_with()
        b = self.b_of(a, [static], [k])
        z = self.file('z.txt')
        self.add_place(b, z)
        qb = self.make(b)
        await self.written(b, z)
        with open(z, 'rb') as f:
            old = self.file('z-on.txt', f.read())
        on.stop()
        update_store(b.wallet.db, lambda st: st['gone_ids'].append('ee' * 32))  # any change: a round with the constant off
        qb.request_write()
        await self.until(lambda: qb.package().carried == {})
        self.assertEqual(({}, {mine.channel_id: (k,)}), (qb.package().carried, qb.package().known))
        self.assertEqual([('x', None)], await self.classify(qb, old))


class TestTheCarryReachesThePlaces(_Harden):
    """no request_write, no other event: only the core's own one"""

    async def z_with_k(self, *, states=True):
        self.carry_on()
        a, [(mine, static, k)] = self.a_with()
        b = self.b_of(a, [static], [k] if states else [])
        z = self.file('z.txt')
        self.add_place(b, z)
        qb = self.make(b)
        first = (await self.written(b, z))['written_hash']
        self.assertEqual(f5_by_hand([mine.channel_id], [k] if states else []), self.f5(b, z))
        return a, b, qb, mine, static, k, z, first

    async def test_after_a_proof(self):
        a, b, qb, mine, static, k, z, first = await self.z_with_k()
        c = mine.channel_id
        cb = b.channel_backups[c]
        ctn = ChannelStateRecord.from_bytes(k).ctn
        b.note_backup_reestablish(bytes(cb.node_id), c, ctn + 1, mine.keys.per_commitment_secret(ctn))
        b._ss_check_proof(bytes(cb.node_id), c)
        self.assertIn(c.hex(), b.db.get_dict('imported_channel_proofs'))
        await self.moved(b, 'f1', first)
        self.assertEqual((None, f5_by_hand([c], [])), (self.place(b)['error'], self.f5(b, z)))

    async def test_after_a_reread_merge(self):
        a, b, qb, mine, static, k, z, first = await self.z_with_k(states=False)
        c = mine.channel_id
        x = ChannelBackupSourcePackage(records=(static,), seq=4, node=a.node_keypair.pubkey, states=(k,),
                                       states_field=True)
        b.set_saved_state_reread(lambda: [SavedStateReading('file://a', True, ChannelBackupSource('records', (x,)), False)])
        await b._ss_reread(c)
        await self.moved(b, 'f1', first)
        self.assertEqual((None, f5_by_hand([c], [k])), (self.place(b)['error'], self.f5(b, z)))

    async def test_after_an_already_present_import_merge(self):  # W2: C-ZM4's gap, without its request_write
        a, b, qb, mine, static, k, z, first = await self.z_with_k()
        c = mine.channel_id
        b.import_channel_backup_packages([ChannelBackupSourcePackage(records=(static,), seq=9,
                                                                     node=a.node_keypair.pubkey, states_field=False)])
        await self.moved(b, 'f1', first)
        self.assertEqual((None, f5_by_hand([c], [])), (self.place(b)['error'], self.f5(b, z)))

    async def test_after_a_fresh_import_of_another_channel(self):  # F4: the existing channels_updated
        self.carry_on()
        a, [(m1, s1, k1), (m2, s2, k2)] = self.a_with(2)
        b = self.b_of(a, [s1], [k1])
        z = self.file('z.txt')
        self.add_place(b, z)
        self.make(b)
        first = (await self.written(b, z))['written_hash']
        b.import_channel_backup_packages([ChannelBackupSourcePackage(records=(s2,), seq=4, node=a.node_keypair.pubkey,
                                                                     states=(k2,), states_field=True)])
        await self.moved(b, 'f1', first)
        self.assertEqual((None, sorted([s1, s2]), f5_by_hand([m1.channel_id, m2.channel_id], [k1, k2])),
                         (self.place(b)['error'], records_of(self.plain(b, z)), self.f5(b, z)))


class TestAStoppedPlace(_Harden):
    """the constant OFF: B imported A's record WITHOUT a state; its own place Z holds a package of B's with field 5 = K
    (as a constant-ON build of B wrote it) → `state_ahead` (no merge record, rule −1); then K enters B's merge"""

    async def stopped(self):
        a, [(mine, static, k)] = self.a_with()
        c = mine.channel_id
        b = self.b_of(a, [static])
        update_store(b.wallet.db, lambda st: st.update(package_seq=5))
        text = b.export_channel_backup_records([static], seq=2, node=b.node_keypair.pubkey, states=[],
                                               carried_ids=[c], carried=[k])
        z = self.file('z.txt', (text + '\n').encode())
        self.add_place(b, z)
        update_store(b.wallet.db, lambda st: st['places'][0].update(written_ids=[c.hex()]))
        qb = self.make(b)
        await self.until(lambda: self.place(b)['error'] is not None)
        self.assertEqual(('state_ahead', {}), (self.place(b)['error'], qb.package().known))
        return a, b, qb, mine, static, k, z

    async def test_known_changes_at_the_same_hash(self):
        a, b, qb, mine, static, k, z = await self.stopped()
        c = mine.channel_id
        h = qb.package().hash
        with b.db.lock:
            b._ss_states()[c.hex()] = dict(b._ss_entry(c.hex()), records=[{'r': k.hex(), 'seen': {}}])
        qb._on_channels_updated_event(b.wallet)  # an existing event: a round, nothing else changed
        await self.until(lambda: self.place(b)['error'] is None)
        node = a.node_keypair.pubkey
        self.assertEqual((None, h, h.hex(), package_of(static) + tail_of(seq=6, node=node) + tlv(4, field_by_hand())),
                         (self.place(b)['error'], qb.package().hash, self.place(b)['written_hash'], self.plain(b, z)))

    async def test_known_unchanged_the_place_is_not_read(self):
        a, b, qb, mine, static, k, z = await self.stopped()
        reads = []
        real = qb.documents.read
        uri = qesaf.PlainDocuments.uri_for(z)

        def counted(u, *args, **kw):
            if u == uri:
                reads.append(u)
            return real(u, *args, **kw)
        qb.documents.read = counted
        before = qb.rounds_run
        qb._on_channels_updated_event(b.wallet)
        await self.until(lambda: qb.rounds_run > before)
        await asyncio.sleep(0.3)  # a job of that round, if one were submitted, reads at once
        self.assertEqual((before + 1, [], 'state_ahead'), (qb.rounds_run, reads, self.place(b)['error']))


class TestTheJudgeRows(_Case):

    def j(self, reading, *, place=None, carried=None, known=None, states=None, live=None):
        v = judge(reading, place or dict(cbm.PLACE_DEFAULTS), our_ids=frozenset({CID1}), gone_ids=frozenset(), node=NODE_A,
                  package_seq=5, states={} if states is None else states, live_ids=live, carried=carried, known=known)
        return v.write, v.error, v.rule, v.channel

    async def test_r_off_foreign(self):
        """edit E4, R-OFF-FOREIGN (carried to BR-280 by the coordinator): with the constant OFF a FOREIGN place (no
        written_* of ours) whose field 5 holds only records equal to our `known`, no field-4 record of a channel we do
        not hold, and a number <= our counter is overwritten without field 5; the base (no `known`) stopped it"""
        foreign = place_reading(f5=[K], seq=3)
        self.assertEqual([('after D2', (True, None, 'v', None)), ('the base', (False, 'state_ahead', 'state_ahead', CID1))],
                         [('after D2', self.j(foreign, carried={}, known={CID1: (K,)}, live=frozenset())),
                          ('the base', self.j(foreign, carried=None, known=None, live=frozenset()))])

    async def test_verdicts_known_does_not_move(self):
        """D4's narrowing: a stop other than state_ahead is never turned into a WRITE by `known` — second_device,
        diverged (an unknown field 5), diverged (rule в, also with field 5 of a known channel) and state_conflict stay stops
        with and without it, so not re-reading them on a change of `known` misses no write"""
        from .test_qml_channel_state_carry import summ, rec
        ours = {CID1: summ(K)}
        rows = [
            ('second_device (carries my live channel)', dict(reading=place_reading(f5=[K]), states=ours, live={CID1})),
            ('diverged (an unknown field 5)', dict(reading=place_reading(unknown5=True), live=frozenset())),
            ('diverged (rule в)', dict(reading=place_reading(ids=(CID1, b'\x09' * 32), f5=[K]), live=frozenset())),
            ('state_conflict', dict(reading=place_reading(f4=[rec(commitment=b'\xab' * 125)]), states=ours,
                                    live=frozenset())),
        ]
        got = [(name, self.j(known={}, carried={}, **kw)[:2], self.j(known={CID1: (K,)}, carried={}, **kw)[:2])
               for name, kw in rows]
        self.assertEqual([('second_device (carries my live channel)', (False, 'second_device'), (False, 'second_device')),
                          ('diverged (an unknown field 5)', (False, 'diverged'), (False, 'diverged')),
                          ('diverged (rule в)', (False, 'state_ahead'), (False, 'diverged')),
                          ('state_conflict', (False, 'state_conflict'), (False, 'state_conflict'))], got)
