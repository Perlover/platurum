"""Platurum, BR-375 (track backup-place-card, plan v2 + edits E1–E3 of its re-check): a tap on a backup place card never
removes the place; the failed place is framed on its tile; an unticked place stays as a row until the page is left and
the same place comes back when ticked again.

Behaviour over the REAL QEChannelBackup (the writer cells' harness, tests/qml/test_qml_channel_backup_writer.py `_Case`:
the core's LNWallet, plain files through qesaf.PlainDocuments, a hanging provider `_Docs`), the page and the sheet driven
through the same slots their QML calls (the page: removeDraftPlace / restoreDraftPlace + commitIfValid, leaving =
cancelEdit; the sheet: the same without commitIfValid, «Done» = commitEdit, closed = cancelEdit). Waits are hang guards
(`until`); every assertion reads produced state: the store, `released`, the writer objects, the per-id memory, the rows.
Expected texts are typed here from design v2 §8 / plan v2 (not read from the code); the time of «last written» is
written by a second implementation (time.strftime, as design v2 Р-12 says: yyyy-MM-dd HH:mm, local time).

Cells (plan v2 §2, check v2 E1–E3, B4–B6): C2 the permission and the writer of an unticked place (page; sheet without
and with «Done» — the sheet clause is the falsifier of D3's store term, E3); C3 the sheet closed without «Done» after an
untick and a return changes nothing (M2); C4 a hung write that ends after the untick changes nothing of the place, the
return never shows a stale «written» (fix 1, M5); C4b the returned record is `existing` (M4, B5); C4c the return clears
the per-id memory of an id that is not stored (A6, B4); C6 the failed-place rule and the row texts (D6, A9); C6b the
rows are told at the end of the state grace (A5, E2); C7 nothing new is stored (П-21, A4: literal keys); C11 the same
writer through untick → tick → «Done» in the sheet (the checker's predicted break, §5); C12 a left place's jobs are
answered at once and raise no dot (D10, B6); C13 a removed place's pending retry no longer spins the coordinator (M2,
E1: a file place and a Drive place).
Review round 1 (holds of the two cold reviews, and N2): C4d a late I/O error of a place that left the store records
nothing — no retry, no error hash, no spin of the coordinator (D4′, brief fix (1)); C4e the same for a late stall (the
writer's stall report, re-check A2); C12b leaving the page answers a job a round handed the held writer after the
untick, and that round ends (N2); C14 the place in the cloud is never held as an unticked row, a file place is (brief
decision 3, design v2 §6.2, П-11).
"""
import asyncio
import os
import threading
import time
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from electrum import util
from electrum.gui.qml import qesaf
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml.qechannelbackup import Package, PlaceResult, update_store

from .test_qml_channel_backup_writer import _Case, _Docs
from .test_qml_cloud_place import _Cloud, name_of

# typed from design v2 §8 (EN) and the base's texts the rows reuse
T_UNTICKED = 'Not used · tick to use it again'
T_COULD_NOT = 'Could not write'
T_NOT_CHECKED = 'Not checked: no answer'
T_WAITING = 'Waiting to be written'
T_CHECKING = 'Checking the file…'
T_GONE_SHEET = 'Could not write to this file: No access: the file was not found or is no longer allowed'
T_DIVERGED = 'The backup place holds channels this wallet does not have. Writing is stopped so as not to erase them.'
T_ANOTHER_WALLET = 'This file holds the backup of another wallet. Choose another file.'
T_CANNOT_OPEN = '{}: this wallet cannot open the file, so it does not overwrite it by itself.'
# П-21 (check A4, B-12): the keys of a stored place and of the store at the base d66a6e267, written by hand
PLACE_KEYS = ['id', 'kind', 'uri', 'name', 'provider', 'local', 'synced', 'written_hash', 'written_seq', 'written_ts',
              'written_ids', 'verified_ts', 'rollbacks', 'checked_ts', 'error', 'error_ts', 'added_ts', 'written_state',
              'error_cid', 'error_node',
              'written_seqs', 'rollback_open', 'clean_writes']  # BR-470 (track backup-honest, plan v2 D1)
STORE_KEYS = ['version', 'places', 'manual', 'shared_ids', 'shared_ts', 'gone_ids', 'package_seq', 'gate', 'restore', 'dot']
H1, H2 = b'\x11' * 32, b'\x22' * 32


def when(ts) -> str:
    """«last written» as design v2 Р-12 writes it — the cell's own implementation"""
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(int(ts)))


class _HangThenFail(_Docs):
    """review round 1: a write that hangs until `hang` is set and then fails with an I/O error once `broken` is set;
    `in_write` is set when a write begins (the hang is then in the write itself, past the read and the judge)"""

    def __init__(self, root):
        super().__init__(root)
        self.broken = False
        self.in_write = threading.Event()

    def write_truncate(self, uri, data):
        self.in_write.set()
        self.hang.wait(30)
        if self.broken:
            raise qesaf.DocumentIOError('no answer')
        super().write_truncate(uri, data)


class _Card(_Case):

    def row(self, b, pid='f1'):
        return next((r for r in b.draftPlaces if r['id'] == pid), None)

    async def written_place(self, docs=None, *, io_stall=0.5):
        """a wallet with an own channel and one file place f1, written and verified in this process"""
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file('a.txt')
        self.add_place(lw, path)
        b = self.make(lw, docs, start=False)
        b.io_stall = io_stall
        b.start()
        await self.written(lw, path)
        await self.until(lambda: 'f1' in b._verified)
        return lw, b, path, qesaf.PlainDocuments.uri_for(path)

    def new_channel(self, lw, seed: bytes):
        """a new own channel and the core's event: the package changes (a static change), a round follows"""
        self.pair(lw, own=True, seed=seed * 32)
        util.trigger_callback('channels_updated', lw.wallet)

    async def hanging_write(self, lw, b, docs):
        """a new own channel; f1's write of the new package hangs in the provider (until docs.hang is set)"""
        docs.hang.clear()
        self.new_channel(lw, b'\x08')
        await self.until(lambda: 'f1' in b._writers and b._writers['f1']._io_busy and b._writers['f1']._running is not None
                         and b._writers['f1']._running.text is not None)
        self.assertTrue(b._writers['f1']._io_busy)  # produced: the write hangs now


class TestTheUntickedPlace(_Card):

    async def test_c2_the_page_holds_permission_and_writer_until_it_is_left(self):  # П-6, П-8 (page)
        lw, b, path, uri = await self.written_place()
        w = b._writers['f1']
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()
        rows = [(r['id'], r['ticked'], r['status']) for r in b.draftPlaces]
        held = ([p['id'] for p in self.store(lw)['places']], list(b.documents.released), b._writers.get('f1') is w,
                w.thread.is_alive())
        b.cancelEdit()
        w.thread.join(5)
        left = ([p['id'] for p in self.store(lw)['places']], list(b.documents.released), 'f1' in b._writers,
                w.thread.is_alive())
        self.assertEqual(([('f1', False, T_UNTICKED)], ([], [], True, True), ([], [uri], False, False)),
                         (rows, held, left))

    async def test_c2_the_sheet_releases_only_at_done(self):  # П-8 (sheet), E3: the falsifier of D3's store term
        lw, b, path, uri = await self.written_place()
        w = b._writers['f1']
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.cancelEdit()                                  # the sheet closed without «Done»: the live place keeps all
        closed = ([p['id'] for p in self.store(lw)['places']], list(b.documents.released))
        self.assertEqual((True, True, True), ('f1' in b._verified, b._writers.get('f1') is w, w.thread.is_alive()))
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.setDraftManual(True)
        done = b.commitEdit()                           # «Done»
        self.assertEqual(((['f1'], []), True, ([], [uri])),
                         (closed, done, ([p['id'] for p in self.store(lw)['places']], list(b.documents.released))))

    async def test_c3_the_sheet_closed_after_a_return_changes_nothing(self):  # M2 (no clear before «Done»), В-2
        lw, b, path, uri = await self.written_place()
        before = (b.state_view().number, self.place(lw)['written_hash'])
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.restoreDraftPlace('f1')
        b.cancelEdit()
        after = (b.state_view().number, self.place(lw)['written_hash'])
        self.assertEqual((True, before, [], ['f1']),
                         ('f1' in b._verified, after, list(b.documents.released),
                          [p['id'] for p in self.store(lw)['places']]))
        old = self.place(lw)['written_hash']
        self.new_channel(lw, b'\x09')                   # the next write still goes
        await self.until(lambda: self.place(lw)['written_hash'] not in (None, old))
        self.assertNotEqual(old, self.place(lw)['written_hash'])

    async def test_c4_a_hung_write_that_ends_after_the_untick_changes_nothing(self):  # fix 1, M5
        # preconditions (written down, M5): the hang is shorter than io_stall (60 s: no `timeout` on the place), and the
        # package change is a static one (a new own channel) — the place is behind when it is unticked
        docs = _Docs(self.dir)
        lw, b, path, uri = await self.written_place(docs, io_stall=60.0)
        await self.hanging_write(lw, b, docs)
        w = b._writers['f1']
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()                                # the page applies the untick
        docs.hang.set()                                  # the hung write ends now, the place out of the store
        await self.until(lambda: not w._io_busy)
        await asyncio.sleep(0.3)
        probe = ('f1' in b._verified, 'f1' in b.anchors(), 'f1' in b._retry, self.store(lw)['places'])
        n0 = w.io_calls
        b.restoreDraftPlace('f1')
        b.commitIfValid()
        samples = []
        end = time.monotonic() + 10
        while w.io_calls == n0 and time.monotonic() < end:  # from the return until the new job's first call
            r = self.row(b)
            samples.append((r['status'], 'f1' in b._verified))
            QCoreApplication.processEvents()
            await asyncio.sleep(0.005)
        stale = [s for s in samples if s[0].lower().startswith('written') or s[1]]
        self.assertEqual(((False, False, False, []), True, [], True),
                         (probe, bool(samples), stale, b._writers.get('f1') is w))
        await self.until(lambda: self.row(b)['status'].startswith('written'))
        self.assertTrue(self.row(b)['status'].startswith('written'))

    async def test_c4b_the_returned_record_is_existing(self):  # M4, B5
        lw, b, path, uri = await self.written_place()
        b.beginEdit()                                    # the sheet
        b.removeDraftPlace('f1')
        b.restoreDraftPlace('f1')

        def fn(st):
            st['places'][0]['written_ts'] = 1          # a writer report while the sheet is open (an old literal time)
        update_store(lw.wallet.db, fn)
        b._signal()
        await self.until(lambda: b._draft['places'][0]['written_ts'] == 1, timeout=3)
        refreshed = b._draft['places'][0]['written_ts']
        b.removeDraftPlace('f1')                         # unticked again: held, not dropped as a new place
        rows = [(r['id'], r['ticked']) for r in b.draftPlaces]
        self.assertEqual((1, [('f1', False)], []), (refreshed, rows, list(b.documents.released)))

    async def test_c4c_a_return_clears_the_memory_of_an_id_that_is_not_stored(self):  # A6, B4
        lw, b, path, uri = await self.written_place()
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()
        b._verified.add('f1')                            # the footprint of a late writer / a round's snapshot
        b._set_anchor('f1', [time.time()], reset=True)
        b.restoreDraftPlace('f1')
        self.assertEqual((False, False, False),
                         ('f1' in b._verified, 'f1' in b.anchors(), self.row(b)['status'].lower().startswith('written')))

    async def untick_during_a_hung_write(self, docs):
        """f1 written; a new package's write to f1 hangs in the write itself; the page unticks f1 (it leaves the store,
        its writer is held). Returns (lw, b, the held writer)"""
        lw, b, path, uri = await self.written_place(docs, io_stall=60.0)
        b.retry_delays = (0.2,)
        docs.in_write.clear()
        await self.hanging_write(lw, b, docs)
        await self.until(docs.in_write.is_set)
        w = b._writers['f1']
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()                                # the page applies the untick
        return lw, b, w

    async def test_c4d_a_late_io_error_of_a_place_that_left_the_store_changes_nothing(self):  # D4′, brief fix (1)
        docs = _HangThenFail(self.dir)
        lw, b, w = await self.untick_during_a_hung_write(docs)
        with mock.patch.object(b, '_set_place_error', wraps=b._set_place_error) as reported:
            docs.broken = True
            docs.hang.set()                              # the hung write ends now — with an I/O error
            await self.until(lambda: not w._io_busy)
            await asyncio.sleep(0.5)                     # past the due of a retry, had one been scheduled
            n = b.rounds_run
            await asyncio.sleep(1.0)
            spun = b.rounds_run - n
        # the late error did reach the object (first term); it recorded nothing for the absent id and nothing spins
        self.assertEqual(([('f1', 'io')], False, False, True, []),
                         ([c.args for c in reported.call_args_list], 'f1' in b._retry, 'f1' in b._err_hash, spun <= 1,
                          self.store(lw)['places']))

    async def test_c4e_a_late_stall_of_a_place_that_left_the_store_changes_nothing(self):  # D4′, re-check A2
        docs = _HangThenFail(self.dir)
        lw, b, w = await self.untick_during_a_hung_write(docs)
        with mock.patch.object(b, '_place_stalled', wraps=b._place_stalled) as stalled:
            b.io_stall = 0.3                             # the write already hangs longer: the writer reports a stall now
            await self.until(lambda: stalled.called)
            await asyncio.sleep(0.5)
            n = b.rounds_run
            await asyncio.sleep(1.0)
            spun = b.rounds_run - n
        busy = w._io_busy
        docs.hang.set()
        # the stall was reported for the absent id while its write still hung; nothing of the place was recorded
        self.assertEqual(([('f1',)], True, False, False, False, True, []),
                         ([c.args for c in stalled.call_args_list], busy, 'f1' in b._stalled, 'f1' in b._retry,
                          'f1' in b._err_hash, spun <= 1, self.store(lw)['places']))

    async def test_c5b_a_new_file_never_gets_the_id_of_an_unticked_place(self):  # П-9 (first half), plan v2 D5
        lw, b, path, uri = await self.written_place()
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()                                # the page: f1 out of the store, held as an unticked row
        other = self.file('b.txt')
        b.documents.next_create = lambda name: qesaf.PlainDocuments.uri_for(other)
        b.addFile()                                      # «Add another file»: a new, empty file
        await self.until(lambda: any(p['uri'].endswith('b.txt') and not p.get('checking') for p in b._draft['places']))
        b.commitIfValid()                                # the page's onClassified
        new_id = next(p['id'] for p in self.store(lw)['places'] if p['uri'].endswith('b.txt'))
        b.restoreDraftPlace('f1')
        b.commitIfValid()
        self.assertEqual(('f2', [('f1', uri), ('f2', qesaf.PlainDocuments.uri_for(other))]),
                         (new_id, [(p['id'], p['uri']) for p in self.store(lw)['places']]))

    async def test_c7_nothing_new_is_stored(self):  # П-21, A4
        lw, b, path, uri = await self.written_place()
        db_keys = sorted(lw.wallet.db.data.keys())
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()
        b.restoreDraftPlace('f1')
        b.commitIfValid()
        b.removeDraftPlace('f1')
        b.commitIfValid()
        mid = sorted(cbm.load_store(lw.wallet.db).keys())
        b.restoreDraftPlace('f1')
        b.commitIfValid()
        b.cancelEdit()
        raw = lw.wallet.db.get(cbm.STORE_KEY)
        self.assertEqual((sorted(STORE_KEYS), sorted(STORE_KEYS), [sorted(PLACE_KEYS)], db_keys),
                         (mid, sorted(raw.keys()), [sorted(dict(p).keys()) for p in raw['places']],
                          sorted(lw.wallet.db.data.keys())))

    async def test_c11_the_same_writer_through_untick_tick_done_in_the_sheet(self):  # check v1 §5
        busy, peak = [0], [0]
        lock = threading.Lock()

        class Counting(_Docs):
            def write_truncate(self, uri, data):
                with lock:
                    busy[0] += 1
                    peak[0] = max(peak[0], busy[0])
                try:
                    super().write_truncate(uri, data)
                finally:
                    with lock:
                        busy[0] -= 1
        docs = Counting(self.dir)
        lw, b, path, uri = await self.written_place(docs, io_stall=60.0)
        await self.hanging_write(lw, b, docs)
        w = b._writers['f1']
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.restoreDraftPlace('f1')
        done = b.commitEdit()
        same = b._writers.get('f1') is w
        await asyncio.sleep(0.5)                         # a round after «Done» (a second writer would start a write now)
        docs.hang.set()
        await self.until(lambda: not w._io_busy)
        await asyncio.sleep(0.5)
        self.assertEqual((True, True, ['f1'], [], 1),
                         (done, same, [p['id'] for p in self.store(lw)['places']], list(docs.released), peak[0]))


class TestTheLeftPlaceAndTheCoordinator(_Cloud, _Card):

    async def test_c12_a_left_place_is_answered_at_once_and_raises_no_dot(self):  # D10, B6
        docs = _Docs(self.dir)
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file('a.txt')
        self.add_place(lw, path)
        self.add_place(lw, os.path.join(self.dir, 'missing', 'b.txt'), pid='f2')   # gone: refused; its retries (BR-725) are no news
        b = self.make(lw, docs, start=False)
        b.io_stall = 60.0
        b.start()
        await self.written(lw, path)
        await self.until(lambda: self.place(lw, 'f2')['error'] == 'gone')
        await self.hanging_write(lw, b, docs)
        r = b.request_write(['f1'])                      # waits in the slot behind the hung call
        await asyncio.sleep(0.3)
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()                                # the page applies the untick: the place leaves the store
        # read at once, in the same turn: abandon() answered both jobs inside _commit, so the two rounds that waited for
        # f1 ended there (state 3 — f2 alone, refused; no new incoming channel: the new channel is our own). The NEXT
        # round (_commit's request_write(None)) reads f2 again and, refused in state 3, raises the dot by base's rule
        answered = (r.results['f1'].done(), r.results['f1'].result(timeout=0) if r.results['f1'].done() else None)
        state = b.state_view().number
        dot = self.store(lw)['dot']
        docs.hang.set()
        self.assertEqual(((True, PlaceResult(False, 'gone')), 3, False), (answered, state, dot))

    async def test_c12b_leaving_the_page_answers_a_job_waiting_in_the_held_writer(self):  # N2 (review round 1), D10
        docs = _Docs(self.dir)
        lw, b, path, uri = await self.written_place(docs, io_stall=60.0)
        await self.hanging_write(lw, b, docs)
        w = b._writers['f1']
        entered, go = threading.Event(), threading.Event()
        due = b._due

        def gated(p, package, explicit, now):
            # holds the round of the request below (f1 explicit) between its read of the store and f1's job
            if p['id'] == 'f1' and 'f1' in explicit and not go.is_set():
                entered.set()
                go.wait(10)
            return due(p, package, explicit, now)
        b._due = gated
        r = b.request_write(['f1'])                      # a round reads the store while f1 is still there …
        await self.until(entered.is_set)
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()                                # … the page unticks f1 before the round hands it the job
        fired = []
        finished = b._round_finished

        def recorded(package, new_incoming, results, ran=frozenset(), before=None):
            fired.append(dict(results))
            return finished(package, new_incoming, results, ran, before)
        b._round_finished = recorded
        go.set()
        await self.until(lambda: w._job is not None)     # the job waits in the held writer's slot, behind the hung write
        waiting = (w._job is not None, r.results['f1'].done(), [x['f1'] for x in fired if 'f1' in x])
        b.cancelEdit()                                   # the page is left
        await self.until(lambda: r.done.done() and any('f1' in x for x in fired), timeout=3)
        answered = r.results['f1'].result(timeout=0) if r.results['f1'].done() else None
        ends = [x['f1'] for x in fired if 'f1' in x]
        docs.hang.set()
        # the round's own future and its end (_RoundFinish → _round_finished: the dot, the incoming notification)
        self.assertEqual(((True, False, []), PlaceResult(False, 'gone'), [PlaceResult(False, 'gone')]),
                         (waiting, answered, ends))

    async def test_c14_the_cloud_place_is_never_held(self):  # П-11, brief decision 3, design v2 §6.2 (review round 1)
        lw = self.alice()
        self.pair(lw, own=True)
        self.add_place(lw, self.file('a.txt'))
        cloud = self.new_cloud()
        b = self.make(lw, self.seam(cloud), start=False)
        self.add_drive_place(lw, cloud.put(name_of(lw)), pid='f2', name=name_of(lw))
        got = {}
        for how in ('sheet', 'page'):
            b.beginEdit()
            b.removeDraftPlace('f1')
            b.removeDraftPlace('f2')
            if how == 'page':
                b.commitIfValid()
            got[how] = ([(r['id'], r['ticked'], r['status']) for r in b.draftPlaces],
                        [p['id'] for p in self.store(lw)['places']])
            b.cancelEdit()
        # the file place stays as an unticked row; the place in the cloud leaves the list at once (as on the base)
        self.assertEqual({'sheet': ([('f1', False, T_UNTICKED)], ['f1', 'f2']),
                          'page': ([('f1', False, T_UNTICKED)], [])}, got)

    async def test_c13_a_removed_place_s_retry_does_not_spin(self):  # M2, E1
        class IOFail(_Docs):
            def write_truncate(self, uri, data):
                raise qesaf.DocumentIOError('no answer')
        got = {}
        for how in ('page', 'sheet'):
            lw = self.alice()
            self.pair(lw, own=True)
            path = self.file(how + '.txt')
            self.add_place(lw, path)
            b = self.make(lw, IOFail(self.dir))
            b.retry_delays = (0.2, 0.2, 0.2)
            await self.until(lambda: 'f1' in b._retry)
            b.beginEdit()
            b.removeDraftPlace('f1')
            if how == 'page':
                b.commitIfValid()
            else:
                b.setDraftManual(True)
                b.commitEdit()
            await asyncio.sleep(0.5)                     # past the retry's due
            n = b.rounds_run
            await asyncio.sleep(1.0)
            got[how] = ('f1' in b._retry, b.rounds_run - n <= 1)
        # E1: a place in the cloud — never held as an unticked row — with `io` and a pending retry
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.new_cloud()
        b = self.make(lw, self.seam(cloud), start=False)
        b.retry_delays = (0.2, 0.2, 0.2)
        uri = cloud.put(name_of(lw))
        self.add_drive_place(lw, uri, pid='f1', name=name_of(lw))
        cloud.fail = 'io'
        b.start()
        await self.until(lambda: 'f1' in b._retry)
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()
        await asyncio.sleep(0.5)
        n = b.rounds_run
        await asyncio.sleep(1.0)
        got['cloud'] = ('f1' in b._retry, b.rounds_run - n <= 1)
        self.assertEqual({'page': (False, True), 'sheet': (False, True), 'cloud': (False, True)}, got)


class TestTheFailedPlace(_Card):
    """C6 (D6, A9): the frame rule and the row's line, over places written by hand"""

    def test_c6_the_rule_and_the_lines(self):
        ts = 1764700860
        pkg = Package(H2, frozenset(), frozenset(), frozenset(), 1, static_hash=H2, states={})
        base = dict(cbm.PLACE_DEFAULTS, id='f1', name='a.txt', written_ts=ts, existing=True)
        behind = dict(base, written_hash=H1.hex())
        current = dict(base, written_hash=H2.hex())
        cases = {
            'written': (current, None),
            'io behind': (dict(behind, error='io'), None),
            'timeout behind': (dict(behind, error='timeout'), None),
            'io up to date': (dict(current, error='io'), None),
            'locked behind': (dict(behind, error='locked'), None),
            'package': (dict(behind, error='package'), None),
            'gone': (dict(behind, error='gone'), None),
            'diverged': (dict(behind, error='diverged'), None),
            'unreadable existing': (dict(behind, error='unreadable'), None),
            'unreadable new': (dict(behind, error='unreadable', existing=False, written_ts=None), None),
            'checking': (dict(behind, error='io', checking=True), None),
        }
        got = {k: (cbm.place_trouble(p, pkg, {'f1'}, {}, time.time()),
                   cbm.place_status_text(p, pkg, {'f1'}, in_sheet=True, anchors={}))
               for k, (p, _x) in cases.items()}
        self.assertEqual({
            'written': (False, 'written ' + when(ts)),
            'io behind': (True, T_COULD_NOT + ' · last written ' + when(ts)),
            'timeout behind': (True, T_COULD_NOT + ' · last written ' + when(ts)),
            'io up to date': (False, T_NOT_CHECKED + ' · last written ' + when(ts)),
            'locked behind': (False, T_WAITING),
            'package': (False, T_WAITING),
            'gone': (True, T_GONE_SHEET + ' · last written ' + when(ts)),
            'diverged': (True, T_DIVERGED),
            'unreadable existing': (True, T_CANNOT_OPEN.format('a.txt')),
            'unreadable new': (True, T_ANOTHER_WALLET),
            'checking': (False, T_CHECKING),
        }, got)

    def test_c6_the_state_grace_has_no_frame(self):
        # behind only in the states (the static hash is the place's), `io`: in the grace no frame, after it a frame
        pkg = Package(H2, frozenset(), frozenset(), frozenset(), 1, static_hash=H1, states={})
        p = dict(cbm.PLACE_DEFAULTS, id='f1', name='a.txt', written_hash=H1.hex(), written_ts=1764700860, error='io')
        now = time.time()
        self.assertEqual((False, True), (cbm.place_trouble(p, pkg, {'f1'}, {'f1': now - 5}, now),
                                         cbm.place_trouble(p, pkg, {'f1'}, {'f1': now - 40}, now)))
        # BR-726: the same when a write was tried and failed: the row reads as written while the grace lasts
        self.assertEqual((False, True), (cbm.place_trouble(p, pkg, {'f1'}, {'f1': now - 5}, now, {'unwritten'}),
                                         cbm.place_trouble(p, pkg, {'f1'}, {'f1': now - 40}, now, {'unwritten'})))

    async def test_c6b_the_rows_are_told_at_the_end_of_the_grace(self):  # A5, E2
        lw = self.alice()
        path = self.file('a.txt')
        self.add_place(lw, path)

        def fn(st):
            st['places'][0].update(written_hash=H1.hex(), written_ts=1764700860, error='io')
        update_store(lw.wallet.db, fn)
        b = self.make(lw, start=False)
        with mock.patch.object(cbm, 'STATE_GRACE', 0.4):
            b._package = Package(H2, frozenset(), frozenset(), frozenset(), 1, static_hash=H1, states={})
            b._set_anchor('f1', [time.time()], reset=True)
            b.beginEdit()
            told = []
            b.draftChanged.connect(lambda: told.append(time.monotonic()))
            framed_before = self.row(b)['trouble']
            t0 = time.monotonic()
            b._arm_grace_timer()
            await self.until(lambda: told, timeout=3)  # no writer report: the coordinator is not started
            self.assertEqual((False, True, True), (framed_before, bool(told) and told[0] - t0 >= 0.3, self.row(b)['trouble']))


class TestTheSystemFileWindow(_Card):
    """C10 (plan v2 D11, П-7): AndroidDocuments.show over a stand-in of the Android objects (what Android does with the
    window is the owner's phone, П-16): the «Open» window with the place's document as its initial URI, NO grant flag,
    its own request code 24619 (typed here); its answer goes nowhere — no persist, no place — and the log names neither
    the place's URI nor the chosen one"""

    def test_c10_the_window_takes_nothing_and_logs_no_uri(self):
        import logging
        import types
        calls = []

        class Intent:
            ACTION_OPEN_DOCUMENT = 'OPEN'
            CATEGORY_OPENABLE = 'OPENABLE'

            def __init__(self, action): calls.append(('intent', action))
            def addCategory(self, c): calls.append(('category', c))
            def setType(self, t): calls.append(('type', t))
            def putExtra(self, k, v): calls.append(('extra', k, v))
            def addFlags(self, f): calls.append(('flags', f))

        docs = qesaf.AndroidDocuments.__new__(qesaf.AndroidDocuments)
        docs._Intent = Intent
        docs._Uri = types.SimpleNamespace(parse=lambda s: ('uri', s))
        docs._String = str
        docs._autoclass = lambda name: types.SimpleNamespace(EXTRA_INITIAL_URI='android.provider.extra.INITIAL_URI')
        docs._cast_parcelable = lambda obj: obj
        docs._pending, docs._lock, docs._bound = {}, threading.Lock(), True
        emitted = []
        docs._bridge = types.SimpleNamespace(result=types.SimpleNamespace(emit=lambda cb, uri: emitted.append((cb, uri))))
        docs._activity = types.SimpleNamespace(startActivityForResult=lambda intent, code: calls.append(('start', code)))
        place = 'content://com.nextcloud.client.documents/document/secret%2Fwallet%2Fa.txt'
        chosen = 'content://com.nextcloud.client.documents/document/other%2Fb.txt'
        docs.show(place)
        logs = []
        handler = logging.Handler()
        handler.emit = lambda record: logs.append(record.getMessage())
        root = logging.getLogger()
        root.addHandler(handler)
        try:
            intent = types.SimpleNamespace(getData=lambda: types.SimpleNamespace(toString=lambda: chosen))
            docs._on_activity_result(24619, -1, intent)
        finally:
            root.removeHandler(handler)
        (cb, uri), = emitted
        answer = cb(uri)                                 # the window's answer reaches a no-op
        self.assertEqual(([('intent', 'OPEN'), ('category', 'OPENABLE'), ('type', '*/*'),
                           ('extra', 'android.provider.extra.INITIAL_URI', ('uri', place)), ('start', 24619)],
                          None, {}),
                         (calls, answer, docs._pending))
        self.assertEqual([], [m for m in logs if 'secret' in m or 'other' in m or 'content://' in m])
        # the one line the window writes (base's text, kept as is by plan check v1 П-7)
        self.assertEqual(['document window 24619: a document chosen'], [m for m in logs if 'document window' in m])
