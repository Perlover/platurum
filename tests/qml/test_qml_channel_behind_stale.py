"""Platurum, track behind-stale (BR-334), plan v1 + edits E3, E5, E6 of its check + the coordinator's D3 = A′: the
writer's side — a channel a backup place proved behind reaches no place as `clean`.

Behaviour, real objects (the harness of tests/qml/test_qml_channel_state_backup.py): QEChannelBackup over a real wallet
and real channels of tests/lnhelpers.create_test_channels, files through qesaf.PlainDocuments; the proof is a place
holding a newer state of the channel (BR-328's S11: a second device's number), the mark is the core's (note_channels_behind
through the writer's judge) unless a cell says it puts it itself (the key typed here). The restoring phone B is a second
wallet of the same words reading the written file through the core's own reader, as the restore page does. Expected
values come from outside the code under test: kinds and ctns typed from plan v1 D1 and counted from the transitions a cell
makes, the English texts of the channel page typed here.

- W1 (acceptance 1, 2): the order's path — S11 marks x; a NEW place added through the sheet («Create document») is
  written with x `stale` at our ctn and y (not behind) `clean`; B, from that file alone, gets x's verdict `stale`.
- W2 (residual R-ROUND, recorded — edit E6): the round that first proves x behind writes ANOTHER place with the round's
  package built before the mark (x `clean`); the next round, which the mark's own channel event starts (no request in the
  cell), rewrites it with x `stale`. The writes are recorded by the provider, in order.
- W3 (decision D1b — edit E3): a place holding ANOTHER `clean` of x at our ctn: without the mark the writer stops
  (state_conflict) and leaves the file; with a mark two ctns ahead it overwrites the file — x `stale`, the other clean gone.
- W4 (D3 = A′): the channel page's second line of a behind channel is «cannot be used to close it yourself»; a real HTLC
  still shows the payment line; the mark removed, the line is the one of before.
"""
import asyncio
import dataclasses
import os
import threading

from electrum.lnutil import LOCAL

from electrum.gui.qml import qesaf
from electrum.gui.qml.qechannelbackup import update_store

from ..channel_backup_helpers import wallet_from_text, ELECTRUM_WORDS
from .test_qml_channel_backup_writer import sha
from .test_qml_channel_state_backup import _StateCase

BEHIND = 'platurum_behind'  # BR-328's mark, typed here
FINAL_LINE = 'The saved state of this channel cannot be used to close it yourself'
PAYMENT_LINE = 'Payment in progress: the state is written when it ends'


class Recording(qesaf.PlainDocuments):
    """the provider, recording every write (uri, payload) in order; a read of `hold_uri` waits until `release` is set
    (bounded: a hang guard, never an assertion)"""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.writes = []
        self.hold_uri = None
        self.release = threading.Event()

    def read(self, uri, limit):
        if uri == self.hold_uri:
            self.release.wait(10)
        return super().read(uri, limit)

    def write_truncate(self, uri, data):
        out = super().write_truncate(uri, data)
        self.writes.append((uri, bytes(data)))
        if self.hold_uri is not None:
            self.release.set()
        return out


class _Behind(_StateCase):
    maxDiff = None

    def two_channels(self, lw):
        x, tx = self.pair(lw, own=True)
        y, ty = self.pair(lw, own=True, seed=b'\x61' * 32)  # its own seed: CHANNEL_SEED again is the same channel id
        return x, tx, y, ty

    def place_with(self, lw, *states, seq, name):
        """a place holding our static records and `states` as field 4, its number `seq` (the wallet's counter is 5)"""
        update_store(lw.wallet.db, lambda st: st.update(package_seq=5))
        records = [r for _c, r in lw.wallet_channel_backup_records()]
        text = lw.export_channel_backup_records(records, seq=seq, node=lw.node_keypair.pubkey,
                                                states=[state.to_bytes() for state in states])
        return self.file(name=name, content=(text + '\n').encode())

    def ahead_of(self, chan, by=2):
        ours = chan.state_backup_record(lambda *a: 50)
        return dataclasses.replace(ours, ctn=ours.ctn + by, saved_at=60)

    @staticmethod
    def kinds(states):
        return {cid: (r.kind, r.ctn, r.commitment is None) for cid, r in states.items()}

    def states_of_text(self, lw, data: bytes):
        path = self.file(name='probe.txt', content=data)
        try:
            return self.states_in(lw, path)
        finally:
            os.remove(path)


class TestTheBehindWriter(_Behind):

    async def test_w1_the_order_path_a_new_place_after_s11(self):
        lw = self.alice()
        x, _tx, y, _ty = self.two_channels(lw)
        n_x, n_y = x.get_latest_ctn(LOCAL), y.get_latest_ctn(LOCAL)
        self.assertEqual((0, 0), (n_x, n_y))  # fresh channels: ctn 0 each
        p1 = self.place_with(lw, self.ahead_of(x), seq=9, name='one.txt')  # S11: a second device's number, x at 2
        p1_before = sha(p1)
        self.add_place(lw, p1)
        b = self.make(lw)
        await self.until(lambda: self.place(lw)['error'] is not None and x.is_behind())
        self.assertEqual(('second_device', True, False), (self.place(lw)['error'], x.is_behind(), y.is_behind()))
        # «Create document»: the sheet classifies the new empty file, «Done» commits it, the writer writes it
        new = self.file(name='new.txt')
        b.beginEdit()
        b.documents.next_create = lambda name: qesaf.PlainDocuments.uri_for(new)
        b.addFile()
        await self.until(lambda: b._draft and not b._draft['places'][-1].get('checking'))
        draft = b._draft['places'][-1]
        self.assertEqual(None, draft['error'])
        self.assertTrue(b.commitEdit())
        pid = draft['id']
        await self.until(lambda: self.place(lw, pid)['written_hash'] is not None
                         and self.complete_states(lw, new) is not None)
        written = self.kinds(await self.states_when(lw, new))
        self.assertEqual({x.channel_id: ('stale', 0, True), y.channel_id: ('clean', 0, False)}, written)
        self.assertEqual(p1_before, sha(p1))  # the proving place is not touched
        # B: a second wallet of the same words restores from the new file alone
        bw = wallet_from_text(self, ELECTRUM_WORDS, passphrase='alice')
        self.assertEqual(lw.node_keypair.pubkey, bw.node_keypair.pubkey)
        with open(new, 'rb') as f:
            src = bw.read_channel_backup_source(f.read(), legacy=False)
        bw.import_channel_backup_packages(list(src.packages))
        cx, cy = bw.check_close_from_saved_state(x.channel_id), bw.check_close_from_saved_state(y.channel_id)
        self.assertEqual((('stale', 'stale', 0), 'clean'), ((cx.refusal, cx.verdict, cx.ctn), cy.verdict))

    async def test_w2_r_round_recorded(self):
        lw = self.alice()
        x, _tx = self.pair(lw, own=True)
        p1 = self.place_with(lw, self.ahead_of(x), seq=9, name='one.txt')
        p3 = self.file(name='three.txt')  # an empty place of the same first round
        self.add_place(lw, p1, pid='f1')
        self.add_place(lw, p3, pid='f3')
        docs = Recording(self.dir)
        docs.hold_uri = qesaf.PlainDocuments.uri_for(p1)  # the proof is read after f3's first write (the order fixed)
        b = self.make(lw, docs)
        uri3 = qesaf.PlainDocuments.uri_for(p3)

        def p3_kinds():
            return [self.states_of_text(lw, data)[x.channel_id].kind for uri, data in list(docs.writes) if uri == uri3]
        await self.until(lambda: len(p3_kinds()) >= 2)  # a hang guard: round 2 comes from the mark, never from the cell
        await self.until(lambda: self.place(lw, 'f3')['written_hash'] is not None and x.is_behind())
        self.assertEqual((['clean', 'stale'], True, 'second_device'),
                         (p3_kinds(), x.is_behind(), self.place(lw, 'f1')['error']))
        r = (await self.states_when(lw, p3, lambda st: st[x.channel_id].kind == 'stale'))[x.channel_id]
        self.assertEqual(('stale', 0), (r.kind, r.ctn))
        self.assertEqual([], [uri for uri, _d in docs.writes if uri != uri3])  # the proving place: never written
        b.stop(join=3)

    async def test_w3_another_clean_at_our_ctn_stops_without_the_mark(self):
        lw = self.alice()
        x, _tx = self.pair(lw, own=True)
        ours = x.state_backup_record(lambda *a: 50)
        other = dataclasses.replace(ours, commitment=b'\xab' * len(ours.commitment), saved_at=60)
        path = self.a_file_with_our_record_and(lw, other, 'c.txt')
        before = (sha(path), os.stat(path).st_mtime_ns)
        self.add_place(lw, path)
        self.make(lw)
        await self.until(lambda: self.place(lw)['error'] is not None)
        await asyncio.sleep(0.2)
        self.assertEqual(('state_conflict', x.channel_id.hex(), before),
                         (self.place(lw)['error'], self.place(lw)['error_cid'], (sha(path), os.stat(path).st_mtime_ns)))

    async def test_w3_another_clean_at_our_ctn_is_overwritten_when_behind(self):
        """D1b: our ctn 0, a mark at 2 (a place two ahead: commitment 0 is revoked, the node holds 2 — BOLT 2 sends
        commitment 2 only after the revocation of 0); the place's other clean at 0 is overwritten by our stale"""
        lw = self.alice()
        x, _tx = self.pair(lw, own=True)
        ours = x.state_backup_record(lambda *a: 50)
        other = dataclasses.replace(ours, commitment=b'\xab' * len(ours.commitment), saved_at=60)
        path = self.a_file_with_our_record_and(lw, other, 'c.txt')
        self.assertEqual({x.channel_id: ('clean', 0, False)}, self.kinds(self.states_in(lw, path)))
        x.storage[BEHIND] = {'ctn': 2, 'final': False}
        self.add_place(lw, path)
        self.make(lw)
        await self.until(lambda: self.place(lw)['written_hash'] is not None and self.complete_states(lw, path) is not None)
        st = await self.states_when(lw, path)
        self.assertEqual((None, {x.channel_id: ('stale', 0, True)}),
                         (self.place(lw)['error'], self.kinds(st)))
        self.assertNotIn(other.commitment, [r.commitment for r in st.values()])

    async def test_w4_the_channel_page_line(self):
        lw = self.alice()
        x, _tx, y, ty = self.two_channels(lw)
        self.our_htlc_signed(y, ty, b'\x05')  # y: a real payment in progress (stale, not behind)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.until(lambda: self.place(lw)['written_hash'] is not None and self.complete_states(lw, path) is not None)

        def second(chan):
            lines = b.detailsFor(chan.channel_id.hex()).split('\n')
            return lines[1] if len(lines) > 1 else ''
        before = second(x)
        payment = second(y)
        x.storage[BEHIND] = {'ctn': 2, 'final': False}
        behind = second(x)
        x.storage.pop(BEHIND)
        after = second(x)
        self.assertEqual((FINAL_LINE, PAYMENT_LINE, True), (behind, payment, before not in (FINAL_LINE, PAYMENT_LINE)))
        self.assertEqual(before, after)
