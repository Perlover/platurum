"""Platurum, track state-write (BR-267), plan v2 + edits R1-R8 of its re-check: the writer's side of the channel STATE —
the judge's rule (г), the rounds and their triggers, «Share», the 30 s grace of state 5, the channel page's line.

Behaviour (real objects: QEChannelBackup over a real wallet and real channels driven by the core's commitment steps,
files through qesaf.PlainDocuments, as tests/qml/test_qml_channel_backup_writer.py). The expected values come from
outside the code under test: the outcome table of plan v2 D7, the kinds of D2, ctn counted from the transitions a cell
makes, the English texts of design v2 §4.1 (§11 for [card.state_ahead]) typed here, times injected by the cell.

- TestRuleG (J1-J9): every row of D7's table, the pure judge.
- TestTheRounds (W1-W3, W5-W7, W12-W14, C11, C13, C14): the state records in the file after payments, the urgent round,
  one write for a burst, a newer state never overwritten, «Share», a removed place, a crash before the store, a job
  without states, `final`, Б2, the listener inside save_channel.
- TestTheGrace (W9, W9b, W9c, C12b, C15): state 5 after 30 s only, anchored when the place fell behind, a failed round.
- TestTheTexts (W10, W11): the channel page's second line; a store of v42; the seed of the stamps.

Fix round 1 (reviews A and B of tip baea08a73; B's probes P1-P4 taken as cells):
- TestTheGrace W9d, W9e, P1, P1c (A F1 = B F1): a place behind only in the BYTES of a state record (the same (ctn, kind)
  of every channel — a `stale` record that gained the other node's revocation secret) is in its grace too, also after
  an outdated job of the same pair lands (R1).
- TestTheRounds P2 (MA): a channel leaving calm DURING the pause after a calm event is written at once; P3 (MB): a newer
  `stale` / `final` in the place is kept; W15 (A F5): state_conflict through the real writer and the shipped digest.
- TestTheNode P4, W16 (B N2 = A N1): the node of [card.state_ahead] / [card.state_conflict] in the sheet and in state 2.
- TestTheTexts W10b (B N4): _fmt_when with expected strings typed here (BR-356: another day in ISO, yyyy-MM-dd HH:mm).
"""
import asyncio
import concurrent.futures
import dataclasses
import types
import os
import threading
import time
from unittest import mock

from PyQt6.QtCore import QCoreApplication, QThread, QDate, QDateTime, QTime, QLocale

from electrum import util
from electrum.lnchannel import ChannelState
from electrum.lnutil import (ChannelStateRecord, ChannelStateSummary, LOCAL, REMOTE, UpdateAddHtlc,
                             channel_backup_package_hash)
from electrum.crypto import sha256
from electrum.lnworker import ChannelBackupPlaceReading, ChannelBackupPackageIncomplete

from electrum.gui.qml import qesaf
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml.qechannelbackup import (judge, backup_state, update_store, load_store, Package, _Job,
                                              channel_state_line, PlaceResult)

from ..test_lnchannel import pay_alice_to_bob, force_state_transition
from .test_qml_channel_backup_writer import _Case, sha, NODE_A, NODE_B, CID1, CID2, CID3, H1, H2

D1, D2 = b'\xd1' * 32, b'\xd2' * 32


def s(ctn, kind='clean', digest=None, saved_at=100):
    return ChannelStateSummary(ctn=ctn, kind=kind, digest=(digest if kind == 'clean' else None) or (D1 if kind == 'clean' else None),
                               saved_at=saved_at)


def reading(ids=(), h=H1, seq=1, node=NODE_A, states=None, unknown=False):
    return ChannelBackupPlaceReading(kind='records', ids=frozenset(ids), hash=h, seq=seq, node=node,
                                     states=dict(states or {}), states_unknown=unknown)


AHEAD_EN = ('{} holds a newer state of the channel with {} than this phone has. Nothing is overwritten. Do not force-close '
            'the channel from this phone: ask the node to close it.')
CONFLICT_EN = '{} holds another state of the channel with {}: two devices used it. Nothing is overwritten.'
PENDING_STATE_EN = 'The latest channel state is not written yet. The wallet will retry by itself.'  # BR-340


class Flaky(qesaf.PlainDocuments):
    """a provider that fails on demand (review B's probes)"""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.fail = False

    def write_truncate(self, uri, data):
        if self.fail:
            raise qesaf.DocumentIOError('no')
        return super().write_truncate(uri, data)


class TestRuleG(_Case):
    """J1-J9: plan v2 D7's table, row by row"""

    def j(self, r, place=None, our=(), gone=(), states=None, seq=5):
        return judge(r, place or dict(cbm.PLACE_DEFAULTS), our_ids=frozenset(our), gone_ids=frozenset(gone),
                     node=NODE_A, package_seq=seq, states=states)

    async def test_the_table(self):
        wrote_1 = dict(cbm.PLACE_DEFAULTS, written_hash=H2.hex(), written_ids=[CID1.hex()], written_seq=4)
        rows = [
            # (name, verdict, (write, error, rule, channel))
            ('J1 the place is ahead', self.j(reading([CID1], states={CID1: s(8)}), our=[CID1], states={CID1: s(7)}),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('J1 the place is behind (rollback)', self.j(reading([CID1], states={CID1: s(6)}), our=[CID1], states={CID1: s(7)}),
             (True, None, 'v', None)),
            ('J2 −1: never written here', self.j(reading([CID1, CID2], states={CID2: s(3)}), our=[CID1, CID2],
                                                  states={CID1: s(7)}),
             (False, 'state_ahead', 'state_ahead', CID2)),
            ('J2 −1: not ours at all (design §2.8)', self.j(reading([CID2], states={CID2: s(3)}), our=[CID1],
                                                             states={CID1: s(7)}),
             (False, 'state_ahead', 'state_ahead', CID2)),
            ('J3 Б3: left the package, we wrote it', self.j(reading([CID1], states={CID1: s(9)}), wrote_1, our=[],
                                                             states={}),
             (True, None, 'v', None)),
            ('J4 Ф1: still ours, no state of ours', self.j(reading([CID1], states={CID1: s(9)}), wrote_1, our=[CID1],
                                                            states={}),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('J5 gone and not ours', self.j(reading([CID2], states={CID2: s(9)}), our=[CID1], gone=[CID2],
                                            states={CID1: s(7)}),
             (True, None, 'v', None)),
            ('J6 same ctn, other commitment', self.j(reading([CID1], states={CID1: s(7, digest=D2)}), our=[CID1],
                                                     states={CID1: s(7)}),
             (False, 'state_conflict', 'state_conflict', CID1)),
            ('J6 same ctn, same commitment, other saved_at', self.j(reading([CID1], states={CID1: s(7, saved_at=1)}),
                                                                    our=[CID1], states={CID1: s(7, saved_at=999)}),
             (True, None, 'v', None)),
            ('J7 same ctn, clean → stale', self.j(reading([CID1], states={CID1: s(7)}), our=[CID1],
                                                  states={CID1: s(7, 'stale')}),
             (True, None, 'v', None)),
            ('J7 same ctn, clean → final', self.j(reading([CID1], states={CID1: s(7)}), our=[CID1],
                                                  states={CID1: s(7, 'final')}),
             (True, None, 'v', None)),
            ('J7 same ctn, stale → clean', self.j(reading([CID1], states={CID1: s(7, 'stale')}), our=[CID1],
                                                  states={CID1: s(7)}),
             (True, None, 'v', None)),
            ('J8 an unknown field 4', self.j(reading([CID1], unknown=True), our=[CID1], states={CID1: s(7)}),
             (False, 'diverged', 'diverged', None)),
            ('J8 unknown, before other_node', self.j(reading([CID1], node=NODE_B, unknown=True), our=[CID1]),
             (False, 'diverged', 'diverged', None)),
            ('J9 a live id stray in gone_ids', self.j(reading([CID1], states={CID1: s(9)}), our=[CID1], gone=[CID1],
                                                      states={CID1: s(7)}),
             (False, 'state_ahead', 'state_ahead', CID1)),
            ('no states: the rows of before', self.j(reading([CID1], states={CID1: s(9)}), our=[CID1], states=None),
             (True, None, 'v', None)),
            # BR-328 (plan v2 D1): second_device carries the first behind channel (was None before BR-328)
            ('(г) after second_device', self.j(reading([CID1], seq=6, states={CID1: s(9)}), our=[CID1], states={CID1: s(7)}),
             (False, 'second_device', 'second_device', CID1)),
        ]
        for name, v, expected in rows:
            with self.subTest(name):
                self.assertEqual(expected, (v.write, v.error, v.rule, v.channel))

    async def test_behind_ids_under_every_verdict(self):
        """BR-328 (track state-behind, plan v2 D1, acceptance 1): the judge lists EVERY live channel the place is ahead of
        (a larger ctn; or F2 — a `final` at our ctn while ours is not final), whatever the verdict; (write, error, channel,
        behind as (id, the place's ctn, final))"""
        def bad(states, seq=1):
            return ChannelBackupPlaceReading(kind='records', ids=frozenset([CID1]), hash=H1, seq=seq, node=NODE_A,
                                             unreadable_records=1, states=dict(states))
        rows = [
            ('second_device, the place ahead', self.j(reading([CID1], seq=6, states={CID1: s(9)}), our=[CID1],
                                                      states={CID1: s(7)}),
             (False, 'second_device', CID1, ((CID1, 9, False),))),
            ('second_device, the place older', self.j(reading([CID1], seq=6, states={CID1: s(6)}), our=[CID1],
                                                      states={CID1: s(7)}),
             (False, 'second_device', None, ())),
            ('other_node, the place ahead', self.j(reading([CID1], node=NODE_B, states={CID1: s(9)}), our=[CID1],
                                                   states={CID1: s(7)}),
             (False, 'other_node', CID1, ((CID1, 9, False),))),
            ('diverged, the place ahead', self.j(bad({CID1: s(9)}), our=[CID1], states={CID1: s(7)}),
             (False, 'diverged', None, ((CID1, 9, False),))),
            ('(г): a −1 stop first, the behind one listed', self.j(reading([CID1, CID2], states={CID1: s(3), CID2: s(9)}),
                                                                   our=[CID1, CID2], states={CID2: s(7)}),
             (False, 'state_ahead', CID1, ((CID2, 9, False),))),
            ('(г): two behind', self.j(reading([CID1, CID2], states={CID1: s(8), CID2: s(9)}), our=[CID1, CID2],
                                       states={CID1: s(7), CID2: s(7)}),
             (False, 'state_ahead', CID1, ((CID1, 8, False), (CID2, 9, False)))),
            ('F2: final at our ctn, ours clean', self.j(reading([CID1], states={CID1: s(7, 'final')}), our=[CID1],
                                                        states={CID1: s(7)}),
             (False, 'state_ahead', CID1, ((CID1, 7, True),))),
            ('F2: final at our ctn, ours stale', self.j(reading([CID1], states={CID1: s(7, 'final')}), our=[CID1],
                                                        states={CID1: s(7, 'stale')}),
             (False, 'state_ahead', CID1, ((CID1, 7, True),))),
            ('final vs our final', self.j(reading([CID1], states={CID1: s(7, 'final')}), our=[CID1],
                                          states={CID1: s(7, 'final')}),
             (True, None, None, ())),
            ('final below our ctn', self.j(reading([CID1], states={CID1: s(6, 'final')}), our=[CID1], states={CID1: s(7)}),
             (True, None, None, ())),
            ('equal, the same commitment', self.j(reading([CID1], states={CID1: s(7)}), our=[CID1], states={CID1: s(7)}),
             (True, None, None, ())),
            ('equal, another commitment', self.j(reading([CID1], states={CID1: s(7, digest=D2)}), our=[CID1],
                                                 states={CID1: s(7)}),
             (False, 'state_conflict', CID1, ())),
            ('J-OPENING: our id, no state of ours', self.j(reading([CID1], seq=6, states={CID1: s(9)}), our=[CID1],
                                                           states={}),
             (False, 'second_device', None, ())),
            ('no states (the sheet before a round)', self.j(reading([CID1], seq=6, states={CID1: s(9)}), our=[CID1],
                                                            states=None),
             (False, 'second_device', None, ())),
            ('unreadable', self.j(ChannelBackupPlaceReading(kind='unreadable'), our=[CID1], states={CID1: s(7)}),
             (False, 'unreadable', None, ())),
        ]
        for name, v, expected in rows:
            with self.subTest(name):
                self.assertEqual(expected, (v.write, v.error, v.channel, tuple((c, n, f) for c, n, f, _node in v.behind)))

    async def test_a_forced_rewrite_never_passes_a_stop(self):  # J8, L10: «Write again» forces only `unreadable`
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        # a file of a newer package version (authentic, unknown field 4): the forced rewrite must not overwrite it
        records = [r for _c, r in lw.wallet_channel_backup_records()]
        text = lw.export_channel_backup_records(records, seq=1, node=lw.node_keypair.pubkey)
        bad_field = text  # replace field 4 by a field of version 2 written by hand
        from electrum.lnutil import encrypt_channel_backup_package
        key = lw._channel_backup_key()
        with mock.patch('electrum.lnutil._channel_states_field', lambda states, omitted: bytes([2, 0, 0])):
            bad_field = encrypt_channel_backup_package(records, key, seq=1, node=lw.node_keypair.pubkey, states=[])
        with open(path, 'w') as f:
            f.write(bad_field + '\n')
        before = (sha(path), os.stat(path).st_mtime_ns)
        b.write_again('f1')
        await self.until(lambda: self.place(lw)['error'] == 'diverged')
        await asyncio.sleep(0.3)
        self.assertEqual(('diverged', before), (self.place(lw)['error'], (sha(path), os.stat(path).st_mtime_ns)))


class _StateCase(_Case):

    def states_in(self, lw, path):
        pkg = self.records_in(lw, path)
        return {ChannelStateRecord.from_bytes(r).channel_id: ChannelStateRecord.from_bytes(r) for r in pkg.states}

    def complete_states(self, lw, path):
        try:
            return self.states_in(lw, path)
        except Exception:
            return None

    async def states_when(self, lw, path, cond=lambda st: True, timeout=15.0):
        """the states of ONE complete read of the file for which `cond` holds. A second read after the wait may meet the next
        write, which empties the file first (BR-653). A hang guard: the last complete read when cond never held"""
        seen = {}

        def look():
            st = self.complete_states(lw, path)
            if st is None:
                return False
            seen['st'] = st
            return cond(st)
        await self.until(look, timeout=timeout)
        self.assertIn('st', seen, 'the file never held a complete package')
        return seen['st']

    def settle(self, payer, payee, preimage, payer_id, payee_id):
        payee.settle_htlc(preimage, payee_id)
        payer.receive_htlc_settle(preimage, payer_id)
        force_state_transition(payee, payer)

    @staticmethod
    def our_htlc_signed(mine, theirs, tag: bytes):
        """lnpeer :212: our HTLC signed, commitment_signed not answered yet — `stale` of our ctn 0"""
        htlc = UpdateAddHtlc(payment_hash=sha256(tag * 32), amount_msat=50_000_000, cltv_abs=5, timestamp=0)
        mine.add_htlc(htlc)
        theirs.receive_htlc(htlc)
        theirs.receive_new_commitment(*mine.sign_next_commitment())

    def a_file_with_our_record_and(self, lw, state: ChannelStateRecord, name: str):
        """a place holding our static record and `state` as its field 4, number 3 below our counter 5 (so no
        second_device): what another copy of this wallet could have written"""
        update_store(lw.wallet.db, lambda st: st.update(package_seq=5))
        records = [r for _c, r in lw.wallet_channel_backup_records()]
        text = lw.export_channel_backup_records(records, seq=3, node=lw.node_keypair.pubkey, states=[state.to_bytes()])
        return self.file(name=name, content=(text + '\n').encode())


class TestTheRounds(_StateCase):

    async def test_five_payments_both_ways(self):  # W1 (acceptance 1, S1 half «in the place»)
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        for i in range(5):
            preimage = bytes([0x10 + i]) * 32
            if i % 2 == 0:  # we pay
                a_id, b_id = pay_alice_to_bob(mine, theirs, preimage)
                self.settle(mine, theirs, preimage, a_id, b_id)
            else:  # we are paid
                b_id, a_id = pay_alice_to_bob(theirs, mine, preimage)
                self.settle(theirs, mine, preimage, b_id, a_id)
        # every payment is two transitions: ctn 10 after the 5th
        util.trigger_callback('channel', lw.wallet, mine)
        r = (await self.states_when(lw, path, lambda st: st[mine.channel_id].ctn == 10))[mine.channel_id]
        self.assertEqual(('clean', 10), (r.kind, r.ctn))

    async def test_leaving_calm_does_not_wait(self):  # W2 (S4, L16): debounce 60 s, the stale lands at once
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        b.debounce = 60.0
        pay_alice_to_bob(mine, theirs, b'\x21' * 32)
        util.trigger_callback('channel', lw.wallet, mine)
        r = (await self.states_when(lw, path, lambda st: st[mine.channel_id].kind == 'stale'))[mine.channel_id]
        self.assertEqual(('stale', 1), (r.kind, r.ctn))

    async def test_an_urgent_event_during_the_compute(self):  # C14 (E8): `_urgent` cleared BEFORE the compute
        lw = self.alice()
        m1, t1 = self.pair(lw, own=True, seed=b'\x31' * 32)
        m2, t2 = self.pair(lw, own=True, seed=b'\x32' * 32)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        b.debounce = 60.0
        real = b._compute_on_loop
        armed = []

        def hooked():
            if armed:
                armed.clear()
                pay_alice_to_bob(m2, t2, b'\x23' * 32)  # the second channel leaves calm while the round computes
                b._on_channel_event(lw.wallet, m2)
            return real()
        b._compute_on_loop = hooked
        armed.append(1)
        pay_alice_to_bob(m1, t1, b'\x22' * 32)
        util.trigger_callback('channel', lw.wallet, m1)
        st = await self.states_when(lw, path, lambda st: st[m2.channel_id].kind == 'stale')
        self.assertEqual(('stale', 'stale'), (st[m1.channel_id].kind, st[m2.channel_id].kind))

    async def test_a_return_to_calm_is_one_write(self):  # W3 (MPP: a burst is one write)
        writes = []

        class Counting(qesaf.PlainDocuments):
            def write_truncate(self, uri, data):
                writes.append(1)
                return super().write_truncate(uri, data)
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw, Counting(self.dir))
        await self.written(lw, path)
        b.debounce = 0.3
        preimage = b'\x24' * 32
        a_id, b_id = pay_alice_to_bob(mine, theirs, preimage)
        self.settle(mine, theirs, preimage, a_id, b_id)  # back in calm at ctn 2, no event yet
        n0 = len(writes)
        util.trigger_callback('channel', lw.wallet, mine)
        await asyncio.sleep(0.05)
        util.trigger_callback('channel', lw.wallet, mine)
        await self.until(lambda: (st := self.complete_states(lw, path)) and st[mine.channel_id].ctn == 2)
        await asyncio.sleep(0.6)
        r = (await self.states_when(lw, path))[mine.channel_id]
        self.assertEqual((1, 'clean', 2), (len(writes) - n0, r.kind, r.ctn))

    async def test_a_newer_state_in_the_place_is_kept(self):  # W5 (S11 write half, acceptance 1)
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        update_store(lw.wallet.db, lambda st: st.update(package_seq=5))
        records = [r for _c, r in lw.wallet_channel_backup_records()]
        ours = mine.state_backup_record(lambda *a: 50)
        import dataclasses
        newer = dataclasses.replace(ours, ctn=ours.ctn + 2, saved_at=60)
        text = lw.export_channel_backup_records(records, seq=3, node=lw.node_keypair.pubkey, states=[newer.to_bytes()])
        path = self.file(content=(text + '\n').encode())
        self.add_place(lw, path)
        before = (sha(path), os.stat(path).st_mtime_ns)
        b = self.make(lw)
        await self.until(lambda: self.place(lw)['error'] == 'state_ahead')
        b.request_write(None)
        r0 = b.rounds_run
        await self.until(lambda: b.rounds_run > r0)
        await asyncio.sleep(0.3)
        QCoreApplication.processEvents()
        p = self.place(lw)
        self.assertEqual(('state_ahead', mine.channel_id.hex(), mine.node_id.hex(), before),
                         (p['error'], p['error_cid'], p['error_node'], (sha(path), os.stat(path).st_mtime_ns)))
        v = b.state_view()
        node = b._node_name(mine.node_id)
        self.assertEqual((5, [], AHEAD_EN.format('backup.txt', node)), (v.number, v.buttons, v.lines[0]))
        self.assertEqual(AHEAD_EN.format('backup.txt', node), b.places[0]['status'])

    async def test_share_carries_no_state(self):  # W6 (S12 write half, Д7, M10)
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        cache = b._cache
        seq0 = self.store(lw)['package_seq']
        text = b.share_text()
        again = b.shareString
        from electrum.lnutil import decrypt_channel_backup_package_with_tail, channel_backup_body
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(text), lw._channel_backup_key())
        self.assertEqual((True, True, (), False), (pkg.states_field, pkg.states_omitted, pkg.states, pkg.states_unknown))
        self.assertEqual((text, seq0 + 1, cache, seq0 + 1),
                         (again, pkg.seq, b._cache, self.store(lw)['package_seq']))
        # the round's own package does carry the state
        self.assertEqual(1, len(await self.states_when(lw, path)))

    async def test_a_removed_place_is_not_written(self):  # W7 (acceptance 5, plan v2 D10)
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file(content=b'')
        self.add_place(lw, path)
        before = (sha(path), os.stat(path).st_mtime_ns)
        real = cbm.is_rollback

        def removed_meanwhile(*a, **k):  # the person unticks the place between the judge and the write
            update_store(lw.wallet.db, lambda st: st.update(places=[]))
            return real(*a, **k)
        with mock.patch.object(cbm, 'is_rollback', removed_meanwhile):
            b = self.make(lw)
            r = b.request_write(['f1'])
            await self.until(lambda: r.done.done())
            await asyncio.sleep(0.2)
        self.assertEqual((before, 'gone'), ((sha(path), os.stat(path).st_mtime_ns), r.done.result()['f1'].error))

    async def test_a_crash_before_the_store(self):  # W12 (E9, R7): written, the store not updated, a restart
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        preimage = b'\x25' * 32
        a_id, b_id = pay_alice_to_bob(mine, theirs, preimage)
        self.settle(mine, theirs, preimage, a_id, b_id)  # the pair (2, clean) — absent from the stored written_state
        stored = dict(self.place(lw))
        b._place_written = lambda pid, job: int(time.time())  # Android killed the app before the store's write
        util.trigger_callback('channel', lw.wallet, mine)
        crashed = (await self.states_when(lw, path, lambda st: st[mine.channel_id].ctn == 2))[mine.channel_id]
        b.stop(join=3)
        self.assertEqual(stored['written_state'], self.place(lw)['written_state'])
        await asyncio.sleep(1.1)  # another second: the new object stamps the pair anew
        b2 = self.make(lw)
        await self.until(lambda: self.place(lw)['written_hash'] != stored['written_hash'])
        await self.until(lambda: self.place(lw)['error'] is None and b2.rounds_run > 0)
        again = (await self.states_when(lw, path))[mine.channel_id]
        self.assertEqual((None, 2, 'clean', crashed.commitment), (self.place(lw)['error'], again.ctn, again.kind,
                                                                 again.commitment))
        self.assertNotEqual(crashed.saved_at, again.saved_at)

    async def test_a_job_without_states_writes_nothing(self):  # W13 (E6, R4)
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file(content=b'')
        self.add_place(lw, path)
        b = self.make(lw, start=False)
        before = (sha(path), os.stat(path).st_mtime_ns)
        done = []
        job = _Job(purpose='write', text='channel_backup:x', hash=H1, ids=frozenset(), seq=1, states=None,
                   on_finished=[lambda pid, res: done.append(res)])
        b._writer('f1').submit(job)
        await self.until(lambda: done)
        self.assertEqual(('package', 'package', before), (done[0].error, self.place(lw)['error'],
                                                          (sha(path), os.stat(path).st_mtime_ns)))

    async def test_final_overwrites_a_clean_of_the_same_ctn(self):  # W14 (E8 M5, Д17 «place not newer → final written»)
        lw = self.alice()
        mine, _theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        r = (await self.states_when(lw, path))[mine.channel_id]
        self.assertEqual(('clean', 0), (r.kind, r.ctn))
        mine._state = ChannelState.WE_ARE_TOXIC
        util.trigger_callback('channel', lw.wallet, mine)
        r = (await self.states_when(lw, path, lambda st: st[mine.channel_id].kind == 'final'))[mine.channel_id]
        self.assertEqual(('final', 0, None, None), (r.kind, r.ctn, r.commitment, self.place(lw)['error']))

    async def test_b2_the_same_pair_the_same_bytes(self):  # C11
        lw = self.alice()
        mine, _theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        first = b.package().state_bytes
        await asyncio.sleep(1.1)
        r0 = b.rounds_run
        util.trigger_callback('channel', lw.wallet, mine)
        await self.until(lambda: b.rounds_run > r0)
        self.assertEqual(first, b.package().state_bytes)

    async def test_the_listener_inside_save_channel(self):  # C13 (E4, R3): synchronous, never raising into the core
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        b = self.make(lw, start=False)
        # on the asyncio thread a plain callback runs at once (util.run_sync_function_on_asyncio_thread)
        self.assertIs(util.get_asyncio_loop(), asyncio.get_running_loop())
        b._dirty.clear()
        lw.save_channel(mine)
        self.assertEqual((True, False), (b._dirty.is_set(), b._urgent.is_set()))
        # lnpeer :212 — our HTLC signed, commitment_signed not answered yet: the urgent round is asked for there
        mine.add_htlc(UpdateAddHtlc(payment_hash=sha256(b'\x26' * 32), amount_msat=50_000_000, cltv_abs=5, timestamp=0))
        theirs.receive_htlc(UpdateAddHtlc(payment_hash=sha256(b'\x26' * 32), amount_msat=50_000_000, cltv_abs=5,
                                          timestamp=0))
        theirs.receive_new_commitment(*mine.sign_next_commitment())
        lw.save_channel(mine)
        self.assertTrue(b._urgent.is_set())
        # a listener line raising, a missing attribute: save_channel returns, the round is still asked for
        b._urgent.clear()
        b._dirty.clear()
        with mock.patch.object(type(mine), 'is_calm', side_effect=RuntimeError('x')):
            lw.save_channel(mine)
        self.assertTrue(b._dirty.is_set())
        del b._calm_seen
        b._dirty.clear()
        lw.save_channel(mine)
        self.assertTrue(b._dirty.is_set())

    async def test_the_listener_state_exists_before_register_callback(self):  # C13 (E4): init order
        lw = self.alice()
        mine, _theirs = self.pair(lw, own=True)
        seen = []
        real = cbm.register_callback

        def at_once(cb, events):  # an event arrives the moment the listener is registered
            real(cb, events)
            if 'channel' in events:
                cb(lw.wallet, mine)
                seen.append(dict(cb.__self__._calm_seen))  # what the listener recorded (it swallows its errors)
        with mock.patch.object(cbm, 'register_callback', at_once):
            b = self.make(lw, start=False)
        self.assertEqual([{mine.channel_id: True}], seen)
        self.assertEqual({mine.channel_id: True}, b._calm_seen)

    async def test_p2_leaving_calm_during_the_pause(self):  # fix round 1, review B P2 (MA): the pause wakes on _urgent
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        await self.until(lambda: 'f1' in b._verified)
        b.debounce = 60.0
        util.trigger_callback('channel', lw.wallet, mine)  # calm → calm: not urgent; the coordinator pauses 60 s
        await asyncio.sleep(0.5)
        pay_alice_to_bob(mine, theirs, b'\x5b' * 32)  # leaves calm during the pause: our ctn 1 with the HTLC
        util.trigger_callback('channel', lw.wallet, mine)
        r = (await self.states_when(lw, path, lambda st: st[mine.channel_id].kind == 'stale',
                                    timeout=10.0)).get(mine.channel_id)
        self.assertEqual(('stale', 1), (r.kind if r else None, r.ctn if r else None))

    async def test_p3_a_newer_stale_or_final_is_kept(self):  # fix round 1, review B P3 (MB): (г) for every kind
        for kind in ('stale', 'final'):  # the place's record read through the real reader
            with self.subTest(kind):
                lw = self.alice()
                mine, _theirs = self.pair(lw, own=True)
                ours = mine.state_backup_record(lambda *a: 50)
                self.assertEqual(('clean', 0), (ours.kind, ours.ctn))
                newer = dataclasses.replace(ours, kind=kind, ctn=ours.ctn + 2, saved_at=60, commitment=None,
                                            remote_sig=None)
                path = self.a_file_with_our_record_and(lw, newer, f'b-{kind}.txt')
                self.add_place(lw, path, pid='f1')
                before = (sha(path), os.stat(path).st_mtime_ns)
                b = self.make(lw)
                await self.until(lambda: self.place(lw)['error'] is not None or self.place(lw)['written_hash'])
                await asyncio.sleep(0.3)
                p = self.place(lw)
                self.assertEqual(('state_ahead', mine.channel_id.hex(), before),
                                 (p['error'], p['error_cid'], (sha(path), os.stat(path).st_mtime_ns)))
                b.stop(join=3)

    async def test_w15_a_conflict_through_the_real_writer(self):  # fix round 1, review A F5: the shipped digests
        lw = self.alice()
        mine, _theirs = self.pair(lw, own=True)
        ours = mine.state_backup_record(lambda *a: 50)
        self.assertEqual(('clean', 0), (ours.kind, ours.ctn))
        other = bytearray(ours.commitment)
        other[-1] ^= 0x01  # the last byte of nLockTime: another commitment of the same ctn, still a transaction
        path = self.a_file_with_our_record_and(lw, dataclasses.replace(ours, commitment=bytes(other)), 'c.txt')
        self.add_place(lw, path)
        before = (sha(path), os.stat(path).st_mtime_ns)
        b = self.make(lw)
        await self.until(lambda: self.place(lw)['error'] is not None or self.place(lw)['written_hash'])
        await asyncio.sleep(0.3)
        p = self.place(lw)
        self.assertEqual(('state_conflict', mine.channel_id.hex(), mine.node_id.hex(), before),
                         (p['error'], p['error_cid'], p['error_node'], (sha(path), os.stat(path).st_mtime_ns)))
        QCoreApplication.processEvents()
        self.assertEqual((5, [], CONFLICT_EN.format('c.txt', mine.node_id.hex()[:16])),
                         (b.state_view().number, b.state_view().buttons, b.state_view().lines[0]))


class TestTheGrace(_StateCase):

    def pkg(self, *, ctn=3, saved_at=1000.0, static=H1, full=H2, kind='clean'):
        return Package(full, frozenset([CID1]), frozenset(), frozenset([CID1]), 1, static_hash=static,
                       states={CID1: s(ctn, kind, saved_at=int(saved_at))})

    def gplace(self, *, error=None, ctn=2, static=H1, kind='clean'):
        ws = {'hash': b'\x99'.hex() * 32, 'static': static.hex(), 'states': {CID1.hex(): [ctn, kind, 900]}}
        return dict(cbm.PLACE_DEFAULTS, id='f1', name='a.txt', written_hash=ws['hash'], written_seq=2, written_ts=900,
                    written_ids=[CID1.hex()], error=error, written_state=ws)

    def view(self, place, pkg, anchors, now):
        store = dict(cbm.default_store(), places=[place])
        return backup_state(store, pkg, nokeys=False, verified={'f1'}, locked=False, node_alias=lambda c: 'n',
                            now=now, anchors=anchors)

    async def test_w9_the_rule(self):  # W9 (plan v2 D6)
        pkg = self.pkg()
        p = self.gplace()
        self.assertEqual(8, self.view(p, pkg, {'f1': 1000.0}, 1010.0).number)
        v = self.view(p, pkg, {'f1': 1000.0}, 1031.0)
        self.assertEqual((5, PENDING_STATE_EN), (v.number, v.lines[0]))
        # a static change: at once
        self.assertEqual(5, self.view(p, self.pkg(static=H2, full=CID3), {'f1': 1000.0}, 1001.0).number)
        # a STOPPED place is never in its grace; a TEMPORARY one is
        self.assertEqual(5, self.view(self.gplace(error='second_device'), pkg, {'f1': 1000.0}, 1001.0).number)
        self.assertEqual(8, self.view(self.gplace(error='io'), pkg, {'f1': 1000.0}, 1001.0).number)
        # no anchor: no grace; a clock that went back: no grace
        self.assertEqual(5, self.view(p, pkg, {}, 1001.0).number)
        self.assertEqual(5, self.view(p, pkg, {'f1': 1000.0}, 990.0).number)

    async def test_w9b_anchored_when_it_fell_behind(self):  # W9b (E1)
        lw = self.alice()
        b = self.make(lw, start=False)
        p = self.gplace(error='io')
        b._update_anchors([p], self.pkg(ctn=3, saved_at=1000.0))
        b._update_anchors([p], self.pkg(ctn=4, saved_at=1040.0))  # a second change 40 s later: the anchor stays
        anchors = b.anchors()
        self.assertEqual({'f1': 1000.0}, anchors)
        later = self.pkg(ctn=4, saved_at=1040.0)
        self.assertEqual([5, 5, 5], [self.view(p, later, anchors, t).number for t in (1031.0, 1045.0, 1069.0)])
        line = channel_state_line(CID1, later, [dict(p, error=None)], {'f1'}, anchors, 1069.0)
        self.assertEqual('State not written since ' + cbm._fmt_when(1000), line)
        # caught up: no anchor any more. Fix round 1 (A F1): «caught up» is the place holding the package's own hash —
        # the same pairs under another hash are a place behind in the states' bytes (W9d)
        b._update_anchors([dict(p, written_hash=H2.hex(), written_state={'hash': H2.hex(), 'static': H1.hex(),
                                                                         'states': {CID1.hex(): [4, 'clean', 1040]}})],
                          later)
        self.assertEqual({}, b.anchors())

    async def test_w9c_an_outdated_job_lands(self):  # W9c (R1): no flash of state 5 after a good write
        gate = threading.Event()
        flags = {'block': False, 'fail': False}

        class Slow(qesaf.PlainDocuments):
            def write_truncate(self, uri, data):
                if flags['fail']:
                    raise qesaf.DocumentIOError('no')
                if flags['block']:
                    flags['block'] = False
                    gate.wait(15)
                    flags['fail'] = True  # the job after this one fails
                return super().write_truncate(uri, data)
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw, Slow(self.dir))
        await self.written(lw, path)
        await self.until(lambda: 'f1' in b._verified)
        flags['block'] = True
        preimage = b'\x27' * 32
        a_id, b_id = pay_alice_to_bob(mine, theirs, preimage)
        util.trigger_callback('channel', lw.wallet, mine)  # J1: the stale, blocked in its write
        await asyncio.sleep(0.3)
        self.settle(mine, theirs, preimage, a_id, b_id)
        util.trigger_callback('channel', lw.wallet, mine)  # J2: the clean of ctn 2, waiting in the slot
        await self.until(lambda: b.package().states and b.package().states[mine.channel_id].ctn == 2)
        j2_pair = b.package().states[mine.channel_id].saved_at
        seen = []
        gate.set()
        end = time.monotonic() + 3
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            seen.append(b.state_view().number)
            if self.place(lw)['error'] == 'io':
                break
            await asyncio.sleep(0.01)
        for _i in range(20):
            QCoreApplication.processEvents()
            seen.append(b.state_view().number)
            await asyncio.sleep(0.01)
        self.assertEqual(('io', []), (self.place(lw)['error'], [n for n in seen if n == 5]))
        self.assertEqual({'f1': float(j2_pair)}, b.anchors())
        store = load_store(lw.wallet.db)
        self.assertEqual(5, backup_state(store, b.package(), nokeys=False, verified=set(b._verified), locked=False,
                                         node_alias=lambda c: 'n', now=j2_pair + 31, anchors=b.anchors()).number)

    async def test_w9d_the_same_pair_other_bytes(self):  # fix round 1 (A F1 = B F1): D6, behind in the bytes only
        lw = self.alice()
        b = self.make(lw, start=False)
        for error in (None, 'io'):
            with self.subTest(error=error):
                b._drop_anchor('f1')
                # the place holds (8, stale) under its hash, the package (8, stale) of the same stamp under another
                p = self.gplace(error=error, ctn=8, kind='stale')
                pkg = self.pkg(ctn=8, kind='stale', saved_at=900.0)
                t0 = time.time()
                b._update_anchors([p], pkg)
                t1 = time.time()
                anchors = b.anchors()
                self.assertEqual(['f1'], sorted(anchors))
                a = anchors['f1']
                self.assertTrue(t0 <= a <= t1, (t0, a, t1))  # when it was seen behind — not the pair's saved_at 900
                v10, v31 = (self.view(p, pkg, anchors, a + d) for d in (10.0, 31.0))
                self.assertEqual((8, 5, PENDING_STATE_EN), (v10.number, v31.number, v31.lines[0]))

    async def test_w9e_an_outdated_job_of_the_same_pair_lands(self):  # fix round 1 (A F1): W9c's same-pair variant (R1)
        gate = threading.Event()
        flags = {'block': False, 'fail': False}

        class Slow(qesaf.PlainDocuments):
            def write_truncate(self, uri, data):
                if flags['fail']:
                    raise qesaf.DocumentIOError('no')
                if flags['block']:
                    flags['block'] = False
                    gate.wait(15)
                    flags['fail'] = True  # the job after this one fails
                return super().write_truncate(uri, data)
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw, Slow(self.dir))
        await self.written(lw, path)
        await self.until(lambda: 'f1' in b._verified)
        flags['block'] = True
        self.our_htlc_signed(mine, theirs, b'\x5c')
        util.trigger_callback('channel', lw.wallet, mine)  # J1: the stale of ctn 0, blocked in its write
        await self.until(lambda: b.package().states and b.package().states[mine.channel_id].kind == 'stale')
        j1 = b.package().hash
        await asyncio.sleep(0.3)
        mine.receive_revocation(theirs.revoke_current_commitment())  # a new secret of the other node; our ctn stays 0
        util.trigger_callback('channel', lw.wallet, mine)  # J2: the same pair (0, stale), other bytes, waiting
        await self.until(lambda: b.package().hash != j1)
        s2 = b.package().states[mine.channel_id]
        self.assertEqual((0, 'stale'), (s2.ctn, s2.kind))
        seen = []
        t0 = time.time()
        gate.set()
        end = time.monotonic() + 3
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            seen.append(b.state_view().number)
            if self.place(lw)['error'] == 'io':
                break
            await asyncio.sleep(0.01)
        for _i in range(20):
            QCoreApplication.processEvents()
            seen.append(b.state_view().number)
            await asyncio.sleep(0.01)
        t1 = time.time()
        anchors = b.anchors()
        self.assertEqual(('io', [], ['f1']), (self.place(lw)['error'], [n for n in seen if n == 5], sorted(anchors)))
        self.assertTrue(t0 <= anchors['f1'] <= t1, (t0, anchors['f1'], t1))  # J1's write: R1's reset
        store = load_store(lw.wallet.db)
        self.assertEqual(5, backup_state(store, b.package(), nokeys=False, verified=set(b._verified), locked=False,
                                         node_alias=lambda c: 'n', now=anchors['f1'] + 31, anchors=anchors).number)

    async def _stale_written(self):  # review B's probes P1 / P1c: a stale of ctn 0 written, the place verified, row 8
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        docs = Flaky(self.dir)
        b = self.make(lw, docs)
        await self.written(lw, path)
        await self.until(lambda: 'f1' in b._verified)
        self.our_htlc_signed(mine, theirs, b'\x5a')
        util.trigger_callback('channel', lw.wallet, mine)
        await self.until(lambda: (st := self.complete_states(lw, path)) and st[mine.channel_id].kind == 'stale')
        await self.until(lambda: self.place(lw)['written_hash'] == b.package().hash.hex())
        await self.until(lambda: b.state_view().number == 8)
        self.assertEqual(8, b.state_view().number)
        return lw, mine, theirs, path, docs, b

    async def _after(self, lw, mine, b, old_hash):
        util.trigger_callback('channel', lw.wallet, mine)
        await self.until(lambda: b.package().hash != old_hash and self.place(lw)['error'] == 'io')
        for _i in range(5):
            QCoreApplication.processEvents()
            await asyncio.sleep(0.02)
        s = b.package().states[mine.channel_id]
        return (s.ctn, s.kind), self.place(lw)['error'], b.state_view().number, sorted(b.anchors())

    async def test_p1_bytes_only_change_of_a_stale(self):  # fix round 1, review B P1 (A F1): E1 / D6
        # a place behind only in the states, with a TEMPORARY error, is not state 5 before 30 s
        lw, mine, theirs, path, docs, b = await self._stale_written()
        old_hash = b.package().hash
        docs.fail = True
        mine.receive_revocation(theirs.revoke_current_commitment())  # a new revocation secret; LOCAL ctn stays 0
        self.assertEqual(((0, 'stale'), 'io', 8, ['f1']), await self._after(lw, mine, b, old_hash))

    async def test_p1c_a_pair_change_keeps_the_grace(self):  # review B P1c: P1's positive control
        lw, mine, theirs, path, docs, b = await self._stale_written()
        old_hash = b.package().hash
        docs.fail = True
        mine.receive_revocation(theirs.revoke_current_commitment())
        mine.receive_new_commitment(*theirs.sign_next_commitment())  # LOCAL ctn 1: the pair changes
        self.assertEqual(((1, 'stale'), 'io', 8, ['f1']), await self._after(lw, mine, b, old_hash))

    async def test_c12b_a_failed_round(self):  # C12b (E3, R2)
        lw = self.alice()
        mine, _theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        await self.until(lambda: b.state_view().number == 8)
        before = (sha(path), os.stat(path).st_mtime_ns)
        with mock.patch.object(type(lw), 'wallet_channel_state_records',
                               side_effect=ChannelBackupPackageIncomplete(mine.channel_id)):
            r = b.request_write(None)
            await self.until(lambda: r.done.done())
            QCoreApplication.processEvents()
            p = self.place(lw)
            numbers = (b.state_view().number,
                       backup_state(self.store(lw), b.package(), nokeys=False, verified=set(b._verified),
                                    locked=False, node_alias=lambda c: 'n', now=time.time() + 31,
                                    anchors=b.anchors()).number)
        self.assertEqual(('package', before), (p['error'], (sha(path), os.stat(path).st_mtime_ns)))
        self.assertEqual((5, 5), numbers)
        r = b.request_write(None)
        await self.until(lambda: r.done.done())
        await self.until(lambda: b.state_view().number == 8)
        self.assertEqual((None, 8), (self.place(lw)['error'], b.state_view().number))
        # a place with a PERMANENT error keeps it through a failed round, and the dot is not raised (R2)
        update_store(lw.wallet.db, lambda st: st['places'][0].update(error='second_device'))
        with mock.patch.object(type(lw), 'wallet_channel_state_records',
                               side_effect=ChannelBackupPackageIncomplete(mine.channel_id)):
            r = b.request_write(None)
            await self.until(lambda: r.done.done())
        self.assertEqual(('second_device', False), (self.place(lw)['error'], self.store(lw)['dot']))

    async def test_c15_the_timer_lives_on_the_gui_thread(self):  # C15 (E1)
        lw = self.alice()
        b = self.make(lw, start=False)
        p = self.gplace(error='io')
        update_store(lw.wallet.db, lambda st: st.update(places=[p]))
        now = time.time()
        b._package = self.pkg(saved_at=now - 5)
        b._update_anchors([p], b._package)
        worker = threading.Thread(target=b._signal)
        worker.start()
        worker.join()
        await self.until(lambda: b._grace_timer is not None)
        self.assertEqual([QCoreApplication.instance().thread()], b.grace_timer_threads)
        self.assertTrue(b._grace_timer.isActive())
        self.assertGreater(b._grace_timer.remainingTime(), 20_000)


class TestTheTexts(_StateCase):

    def pkg(self, kind='clean', ctn=3, saved_at=1000):
        return Package(H2, frozenset([CID1]), frozenset(), frozenset([CID1]), 1, static_hash=H1,
                       states={CID1: s(ctn, kind, saved_at=saved_at)})

    def tplace(self, pairs, *, error=None):
        ws = {'hash': H2.hex(), 'static': H1.hex(), 'states': pairs}
        return dict(cbm.PLACE_DEFAULTS, id='f1', name='a.txt', written_hash=H2.hex(), written_ids=[CID1.hex()],
                    written_state=ws, error=error)

    async def test_w10_the_second_line(self):  # W10 (plan v2 D12, design v2 §4.1)
        written = self.tplace({CID1.hex(): [3, 'clean', 1000]})
        self.assertEqual('State written · No. 3 · ' + cbm._fmt_when(1000),
                         channel_state_line(CID1, self.pkg(), [written], {'f1'}, {}, 2000))
        self.assertEqual('', channel_state_line(CID1, self.pkg(), [written], set(), {}, 2000))  # not verified yet
        self.assertEqual('Payment in progress: the state is written when it ends',
                         channel_state_line(CID1, self.pkg('stale'), [written], {'f1'}, {}, 2000))
        self.assertEqual('The saved state of this channel cannot be used to close it yourself',
                         channel_state_line(CID1, self.pkg('final'), [written], {'f1'}, {}, 2000))
        behind = self.tplace({CID1.hex(): [2, 'clean', 900]})
        self.assertEqual('State not written since ' + cbm._fmt_when(1000),
                         channel_state_line(CID1, self.pkg(), [behind], {'f1'}, {'f1': 1000.0}, 2000))
        self.assertEqual('', channel_state_line(CID1, self.pkg(), [behind], {'f1'}, {'f1': 1990.0}, 2000))  # its grace
        self.assertEqual('', channel_state_line(CID1, Package(H1, frozenset([CID1]), frozenset(), frozenset(), 1),
                                                [written], {'f1'}, {}, 2000))  # no round yet
        self.assertEqual('', channel_state_line(CID1, self.pkg(), [], set(), {}, 2000))  # no file place
        # today: the time only; another day: the date too (К16)
        today = time.time()
        self.assertNotEqual(cbm._fmt_when(today), cbm._fmt_when(today - 3 * 24 * 3600))

    async def test_w11_a_store_of_v42_and_the_seed(self):  # W11 (D4, D5, R5)
        legacy = dict(cbm.PLACE_DEFAULTS, written_hash=H1.hex())
        self.assertEqual(H1.hex(), cbm.place_static_hash(legacy))
        voided = dict(legacy, written_state={'hash': H2.hex(), 'static': CID3.hex(), 'states': {}})
        self.assertEqual((None, H1.hex()), (cbm.valid_written_state(voided), cbm.place_static_hash(voided)))
        # a GUI-thread package (states unknown) is judged by the static part: a v42 place is written
        gui_pkg = Package(H1, frozenset([CID1]), frozenset(), frozenset(), 1)
        self.assertTrue(cbm.place_written(legacy, gui_pkg, set()))
        lw = self.alice()
        p1 = dict(cbm.PLACE_DEFAULTS, id='f1', written_hash=H1.hex(), written_state={
            'hash': H1.hex(), 'static': H1.hex(), 'states': {CID1.hex(): [5, 'clean', 300], CID2.hex(): [1, 'stale', 50]}})
        p2 = dict(cbm.PLACE_DEFAULTS, id='f2', written_hash=H2.hex(), written_state={
            'hash': H2.hex(), 'static': H1.hex(), 'states': {CID1.hex(): [5, 'clean', 200]}})
        p3 = dict(cbm.PLACE_DEFAULTS, id='f3', written_hash=H2.hex(), written_state={
            'hash': H2.hex(), 'static': H1.hex(), 'states': {CID1.hex(): [6, 'stale', 400]}})
        update_store(lw.wallet.db, lambda st: st.update(places=[p1, p2, p3]))
        b = self.make(lw, start=False)
        self.assertEqual({(CID1, 5, 'clean'): 200, (CID2, 1, 'stale'): 50, (CID1, 6, 'stale'): 400}, b._stamp_seed)
        self.assertEqual((200, 400), (b._saved_at_for(CID1, 5, 'clean'), b._saved_at_for(CID1, 6, 'stale')))

    async def test_w10b_fmt_when_typed_here(self):  # fix round 1, review B N4 (К16): expected strings typed by hand
        saved = QLocale()
        QLocale.setDefault(QLocale('en_GB'))  # as ElectrumGui sets it for the whole process
        try:
            today = QDateTime(QDate.currentDate(), QTime(14, 5)).toSecsSinceEpoch()  # local time, as _fmt_when reads it
            another_day = QDateTime(QDate(2001, 3, 7), QTime(9, 4)).toSecsSinceEpoch()
            # BR-356: another day as History writes an older date (yyyy-MM-dd HH:mm), not by the en_GB process locale
            self.assertEqual(('14:05', '2001-03-07 09:04'), (cbm._fmt_when(today), cbm._fmt_when(another_day)))
        finally:
            QLocale.setDefault(saved)


class TestTheNode(_StateCase):
    """fix round 1 (review B N2 = A N1): the {node} of [card.state_ahead] / [card.state_conflict] — the node of the
    file's own static record of the channel, by its alias, wherever the line is shown"""
    maxDiff = None  # a red shows the whole line

    async def test_p4_a_chosen_file_with_a_newer_state_names_the_node(self):  # review B P4: the sheet, never «?»
        lw = self.alice()
        mine, _theirs = self.pair(lw, own=True)
        ours = mine.state_backup_record(lambda *a: 50)
        path = self.a_file_with_our_record_and(lw, dataclasses.replace(ours, ctn=ours.ctn + 2, saved_at=60), 'n.txt')
        b = self.make(lw)
        await self.until(lambda: b.rounds_run > 0 and b.package().states is not None)
        b.beginEdit()
        b.documents.next_create = lambda name: qesaf.PlainDocuments.uri_for(path)
        b.addFile()
        await self.until(lambda: b._draft and not b._draft['places'][-1].get('checking'))
        p = b._draft['places'][-1]
        row = b.draftPlaces[-1]
        # the mock node has no alias in the wallet's view: the alias resolver's fallback, its id's first 16 hex
        self.assertEqual(('state_ahead', mine.channel_id.hex(), mine.node_id.hex(),
                          AHEAD_EN.format('n.txt', mine.node_id.hex()[:16])),
                         (p['error'], p['error_cid'], p['error_node'], row['status']))

    async def test_w16_state_2_names_the_node_by_its_alias(self):  # state 2's failing-place line, as state 5's
        names = {NODE_B: 'Kestrel Mountain Lightning Node'}
        for error, text in (('state_ahead', AHEAD_EN), ('state_conflict', CONFLICT_EN)):
            with self.subTest(error):
                place = dict(cbm.PLACE_DEFAULTS, id='f1', kind='file', name='a.txt', error=error, error_cid=CID1.hex(),
                             error_node=NODE_B.hex())
                # an incoming channel no place holds, every place in error: state 2
                pkg = Package(H1, frozenset([CID1]), frozenset([CID1]), frozenset(), 1)
                v = backup_state(dict(cbm.default_store(), places=[place]), pkg, nokeys=False, verified=set(),
                                 locked=False, node_alias=lambda c: 'Peer', node_name=lambda n: names.get(n, '?'))
                self.assertEqual((2, text.format('a.txt', 'Kestrel Mountain Lightning Node')), (v.number, v.lines[1]))


class TestTheBehindMark(_StateCase):
    """BR-328 (track state-behind, plan v2 D3, D5 + edits): the writer's and the sheet's judge hand every behind channel to
    the core — the mark lands on the asyncio loop with no lock held, BEFORE the place's text, under every stop verdict;
    the window then offers no «Local Force-close»; S11's line is [card.state_ahead]"""
    maxDiff = None

    def place_with(self, lw, *states, seq, name='p.txt'):
        """a place holding our static records and `states` as field 4, its number `seq` (the wallet's counter is 5)"""
        update_store(lw.wallet.db, lambda st: st.update(package_seq=5))
        records = [r for _c, r in lw.wallet_channel_backup_records()]
        text = lw.export_channel_backup_records(records, seq=seq, node=lw.node_keypair.pubkey,
                                                states=[state.to_bytes() for state in states])
        return self.file(name=name, content=(text + '\n').encode())

    @staticmethod
    def final_of(rec):
        return dataclasses.replace(rec, kind='final', commitment=None, remote_sig=None)

    async def run_writer(self, lw, path):
        self.add_place(lw, path)
        before = (sha(path), os.stat(path).st_mtime_ns)
        b = self.make(lw)
        await self.until(lambda: self.place(lw)['error'] is not None)
        await asyncio.sleep(0.2)
        QCoreApplication.processEvents()
        return b, before

    async def test_c8_three_stops_through_the_writer(self):
        from electrum.lnchannel import ChanCloseOption
        rows = []
        cids = []
        for name in ('second_device (S11)', 'state_ahead (W5)', 'F2: final at our ctn, ours clean',
                     'F2: final at our ctn, ours stale'):
            lw = self.alice()
            mine, theirs = self.pair(lw, own=True)
            cids.append(mine.channel_id.hex())
            if name.endswith('stale'):
                self.our_htlc_signed(mine, theirs, b'\x05')
            ours = mine.state_backup_record(lambda *a: 50)
            if name.startswith('second_device'):
                path = self.place_with(lw, dataclasses.replace(ours, ctn=ours.ctn + 2, saved_at=60), seq=9)
            elif name.startswith('state_ahead'):
                path = self.place_with(lw, dataclasses.replace(ours, ctn=ours.ctn + 2, saved_at=60), seq=3)
            else:
                path = self.place_with(lw, self.final_of(ours), seq=3)
            b, before = await self.run_writer(lw, path)
            p = self.place(lw)
            rows.append((name, ours.kind, p['error'], p['error_cid'] == mine.channel_id.hex(), mine.is_behind(),
                         ChanCloseOption.LOCAL_FCLOSE in mine.get_close_options(),
                         (sha(path), os.stat(path).st_mtime_ns) == before))
            b.stop(join=3)
        self.assertEqual([
            ('second_device (S11)', 'clean', 'second_device', True, True, False, True),
            ('state_ahead (W5)', 'clean', 'state_ahead', True, True, False, True),
            ('F2: final at our ctn, ours clean', 'clean', 'state_ahead', True, True, False, True),
            ('F2: final at our ctn, ours stale', 'stale', 'state_ahead', True, True, False, True),
        ], rows)

    async def test_c8_contrast_an_equal_place_marks_nothing(self):
        from electrum.lnchannel import ChanCloseOption
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        ours = mine.state_backup_record(lambda *a: 50)
        path = self.place_with(lw, ours, seq=9)  # a second device's number, the SAME state as ours
        b, _before = await self.run_writer(lw, path)
        self.assertEqual(('second_device', None, False, True),
                         (self.place(lw)['error'], self.place(lw)['error_cid'], mine.is_behind(),
                          ChanCloseOption.LOCAL_FCLOSE in mine.get_close_options()))
        self.assertEqual('Another device with this wallet writes to p.txt. Nothing is overwritten. Its channels can be '
                         'added with “Get your Lightning funds back”.', b.state_view().lines[0])

    async def test_c8_two_behind_channels_both_marked(self):
        """acceptance 1 «EVERY channel» → acceptance 2 (state-behind fix round 1, review B2): two channels behind in
        one place, through the real writer — the hand-off marks both, and neither keeps «Local Force-close»"""
        from electrum.lnchannel import ChanCloseOption
        lw = self.alice()
        m1, _t1 = self.pair(lw, own=True)
        m2, _t2 = self.pair(lw, own=True, seed=b'\x61' * 32)  # its own seed: CHANNEL_SEED again is the same channel id
        ahead = [dataclasses.replace(m.state_backup_record(lambda *a: 50), ctn=m.get_latest_ctn(LOCAL) + 2, saved_at=60)
                 for m in (m1, m2)]
        path = self.place_with(lw, *ahead, seq=9)
        b, _before = await self.run_writer(lw, path)
        await self.until(lambda: m1.is_behind() and m2.is_behind(), timeout=3)
        self.assertEqual((True, 'second_device', True, True, False, False),
                         (m1.channel_id != m2.channel_id, self.place(lw)['error'], m1.is_behind(), m2.is_behind(),
                          ChanCloseOption.LOCAL_FCLOSE in m1.get_close_options(),
                          ChanCloseOption.LOCAL_FCLOSE in m2.get_close_options()))

    async def test_s11_text_and_the_mark_stay_on_the_channel(self):
        """acceptance 5; then a NEW backup object over the SAME in-memory Channel: the mark is the channel's, not the
        backup object's (not a restart: a restart is the stand's phase c)"""
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        ours = mine.state_backup_record(lambda *a: 50)
        path = self.place_with(lw, dataclasses.replace(ours, ctn=ours.ctn + 2, saved_at=60), seq=9)
        b, _before = await self.run_writer(lw, path)
        v = b.state_view()
        node = b._node_name(mine.node_id)
        self.assertEqual((5, [], AHEAD_EN.format('p.txt', node)), (v.number, v.buttons, v.lines[0]))
        b.stop(join=3)
        self.make(lw, start=False)  # a new object over the same wallet: the mark is the channel's, not the object's
        self.assertEqual((True, {'ctn': ours.ctn + 2, 'final': False}),
                         (mine.is_behind(), dict(mine.storage['platurum_behind'])))

    async def test_c8b_the_sheet_marks_too(self):
        lw = self.alice()
        mine, _theirs = self.pair(lw, own=True)
        ours = mine.state_backup_record(lambda *a: 50)
        path = self.a_file_with_our_record_and(lw, dataclasses.replace(ours, ctn=ours.ctn + 2, saved_at=60), 'n.txt')
        b = self.make(lw)
        await self.until(lambda: b.rounds_run > 0 and b.package().states is not None)
        not_yet = mine.is_behind()  # no place: nothing read
        b.beginEdit()
        b.documents.next_create = lambda name: qesaf.PlainDocuments.uri_for(path)
        b.addFile()
        await self.until(lambda: b._draft and not b._draft['places'][-1].get('checking'))
        self.assertEqual((False, 'state_ahead', True), (not_yet, b._draft['places'][-1]['error'], mine.is_behind()))

    async def test_c10_the_loop_no_lock_and_mark_before_text(self):
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        ours = mine.state_backup_record(lambda *a: 50)
        path = self.place_with(lw, dataclasses.replace(ours, ctn=ours.ctn + 2, saved_at=60), seq=9)
        loop_thread = threading.get_ident()
        seen = []
        real_note = lw.note_channels_behind

        def note(marks):
            seen.append(('note', threading.get_ident() == loop_thread, lw.wallet.db.lock._is_owned()))
            return real_note(marks)
        lw.note_channels_behind = note
        self.add_place(lw, path)
        b = self.make(lw, start=False)
        real_err = b._set_place_error

        def set_error(place_id, error, **kw):
            seen.append(('text', error, mine.is_behind(), threading.get_ident() == loop_thread))
            return real_err(place_id, error, **kw)
        b._set_place_error = set_error
        b.start()
        await self.until(lambda: self.place(lw)['error'] is not None)
        self.assertEqual([('note', True, False), ('text', 'second_device', True, False)], seen[:2])

    async def test_r_stuck_recorded(self):
        """R-STUCK: the loop does not answer within the writer's wait — the writer gives up waiting (logged) and records
        the place's error; the mark still lands when the loop runs it (then «mark before text» is not guaranteed)"""
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        ours = mine.state_backup_record(lambda *a: 50)
        path = self.place_with(lw, dataclasses.replace(ours, ctn=ours.ctn + 2, saved_at=60), seq=9)
        self.add_place(lw, path)
        b = self.make(lw, start=False)
        real_compute = b._compute_on_loop
        self.addCleanup(setattr, cbm, 'asyncio', cbm.asyncio)
        warned = []
        real_warning = cbm._logger.warning

        class Late:  # the loop runs the coroutine, but later than the wait (a loop busy for PACKAGE_WAIT)
            def __init__(self, fut):
                self.fut = fut

            def result(self, timeout=None):
                raise concurrent.futures.TimeoutError()
        stuck = types.ModuleType('asyncio')
        stuck.__dict__.update(asyncio.__dict__)
        stuck.run_coroutine_threadsafe = lambda coro, loop: Late(asyncio.run_coroutine_threadsafe(coro, loop))

        def compute():  # the round's package is computed as usual; the writer's wait on the loop then times out
            facts = real_compute()
            cbm.asyncio = stuck
            return facts
        b._compute_on_loop = compute
        with mock.patch.object(cbm._logger, 'warning', lambda msg, *a, **k: (warned.append(msg), real_warning(msg, *a, **k))):
            b.start()
            await self.until(lambda: self.place(lw)['error'] is not None and mine.is_behind())
        self.assertEqual((['channel backup: the behind mark was not set: TimeoutError'], 'second_device', True),
                         ([w for w in warned if 'behind mark' in w], self.place(lw)['error'], mine.is_behind()))

    async def test_c4_the_window_and_its_request(self):
        from electrum.gui.qml.qewallet import QEWallet
        from electrum.gui.qml.qechanneldetails import QEChannelDetails
        from electrum.lnchannel import PeerState
        from .qt_util import delete_qobject
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        mine.peer_state = PeerState.DISCONNECTED  # the node is offline
        loop = asyncio.get_running_loop()
        lw.wallet.network.run_from_another_thread = lambda coro, **kw: asyncio.run_coroutine_threadsafe(coro, loop).result()
        qw = QEWallet(lw.wallet)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        d = QEChannelDetails()
        self.addCleanup(delete_qobject, d)
        self.addCleanup(d.unregister_callbacks)
        d.wallet = qw
        d.channelid = mine.channel_id.hex()
        changed = []
        d.channelChanged.connect(lambda: changed.append(1))
        before = (d.canLocalForceClose, d.canRequestForceClose, d.canCoopClose)
        lw.note_channels_behind({mine.channel_id: (mine.get_latest_ctn(LOCAL) + 1, False, mine.node_id)})
        await self.until(lambda: changed)
        after = (d.canLocalForceClose, d.canRequestForceClose, d.canCoopClose)
        asked = []
        d.authRequired.connect(lambda method, message: asked.append(method))
        d.closeChannel('remote_force')
        QCoreApplication.processEvents()
        if not asked:
            raise AssertionError('the window asked for nothing')
        d.authProceed()
        await self.until(lambda: getattr(mine, 'request_after_proof', False))
        self.assertEqual(((True, False, False), (False, True, False), True, False),
                         (before, after, getattr(mine, 'request_after_proof', None), mine.should_request_force_close))


class TestTheS11Texts(_StateCase):
    """BR-328 (plan v2 D5, acceptance 5): a place stopped second_device / other_node WITH a behind channel shows
    [card.state_ahead] at every site; without one, the line of before (contrast)"""
    maxDiff = None

    async def test_every_site(self):
        names = {NODE_B: 'Kestrel Mountain Lightning Node'}
        node = 'Kestrel Mountain Lightning Node'
        ahead = AHEAD_EN.format('a.txt', node)
        second = ('Another device with this wallet writes to a.txt. Nothing is overwritten. Its channels can be added '
                  'with “Get your Lightning funds back”.')
        other = ('a.txt is written by the Lightning node of another device with the same seed. The wallet does not '
                 'overwrite it: choose another file.')
        other_sheet = 'This file belongs to another device with the same seed. Choose another file.'

        def nn(n):
            return names.get(n, '?')
        got = {}
        for error in ('second_device', 'other_node'):
            for behind in (True, False):
                place = dict(cbm.PLACE_DEFAULTS, id='f1', kind='file', name='a.txt', error=error,
                             error_cid=CID1.hex() if behind else None, error_node=NODE_B.hex() if behind else None)
                store = dict(cbm.default_store(), places=[place])
                # state 2: an incoming channel no place holds, every place in error
                s2 = backup_state(store, Package(H1, frozenset([CID1]), frozenset([CID1]), frozenset(), 1), nokeys=False,
                                  verified=set(), locked=False, node_alias=lambda c: 'Peer', node_name=nn)
                # state 3 / 5: no incoming channel unprotected
                s35 = backup_state(store, Package(H1, frozenset([CID1]), frozenset(), frozenset(), 1), nokeys=False,
                                   verified=set(), locked=False, node_alias=lambda c: 'Peer', node_name=nn)
                sheet = cbm.place_status_text(place, Package(H1, frozenset([CID1]), frozenset(), frozenset(), 1), set(),
                                              in_sheet=True, node_name=nn)
                got[(error, behind)] = ((s2.number, s2.lines[1]), (s35.number, s35.lines[0]), sheet)
        self.assertEqual({
            ('second_device', True): ((2, ahead), (5, ahead), ahead),
            ('second_device', False): ((2, second), (5, second), second),
            ('other_node', True): ((2, ahead), (3, ahead), ahead),
            ('other_node', False): ((2, other), (3, other), other_sheet),
        }, got)
        # state 4: another place written outside and verified, this one other_node
        written = dict(cbm.PLACE_DEFAULTS, id='f2', kind='file', name='b.txt', written_hash=H1.hex(),
                       written_ids=[CID1.hex()], written_ts=1, verified_ts=1)
        got4 = []
        for behind in (True, False):
            place = dict(cbm.PLACE_DEFAULTS, id='f1', kind='file', name='a.txt', error='other_node',
                         error_cid=CID1.hex() if behind else None, error_node=NODE_B.hex() if behind else None)
            v = backup_state(dict(cbm.default_store(), places=[place, written]),
                             Package(H1, frozenset([CID1]), frozenset(), frozenset(), 1), nokeys=False, verified={'f2'},
                             locked=False, node_alias=lambda c: 'Peer', node_name=nn)
            got4.append((v.number, v.lines[0]))
        self.assertEqual([(4, ahead), (4, other)], got4)
