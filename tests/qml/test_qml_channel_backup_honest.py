"""Platurum, track backup-honest (BR-470, BR-397, BR-381; plan v2 + edits E10-E12 of its re-check): the line of a repeated
rollback of the channel backup says when it was and goes out after clean writes; a document provider that lags behind our
own recent write is not a rollback (and the reverse: a real older copy still is); one case is one mark; a stopped writer of
a place never leaves a job unanswered, and the opening gate then decides at once.

Behaviour, over the real QEChannelBackup (and QEChannelGate) on the suite's wallets, channels by create_test_channels, places
as files through a seam of qesaf.PlainDocuments that serves a file under a `file://` URI (the desktop) or under a `content://`
URI of a chosen authority — a document provider (Nextcloud's), or the phone's own memory (externalstorage) — so the class of
a place comes from its URI as on the phone. Waits are hang guards (`until`); every assertion reads what the code produced:
the stored place, the file's bytes, the card's lines, the rows, the gate's recorder, the log records.
Expected values are typed here: the text of the line from plan v2 D4 (with the file's name and a date this cell formats
itself), the constants of plan v2 (15 min, 5 copies, 3 writes), the place classes of plan v2 D3.

The lag is measured as the coordinator's correction E13 of round 1 says: by the first write of the copy that REPLACED the one
read (the next number after it among the last 5 written here), never refreshed by a rewrite of the same number.

Cells: L-1 two cases → the line with the date, two clean writes → still, the third → none (card, stored rows, the page's draft
rows with the visit open — E9); L-2 the window; L-3 an old row; L-4 (review B P2) a successful write that is not clean (the
file emptied) starts the count again; W-a one case = one mark across a failed write, a retry and a restart; W-b a good write
between two cases → two marks; W-c (review B N1) a verify that reads our latest copy closes the case — the write after a mark
landed but was not recorded (the wallet stopped in its read-back); the verify counts no clean write and keeps the time of
the last write (round 2); a later rollback is marked; W-lag-1 one copy back →
excused, counted clean; W-lag-2 two back → excused; W-lag-3 a copy not among the last 5 → a mark (and the 5 kept); W-lag-4 the
copy that replaced the one read was first written 16 min ago → a mark (a newer copy written seconds ago does not excuse it);
W-lag-5 a same-number rewrite, the same lag again → no mark; W-lag-5b (E12, E13) a same-number rewrite does not refresh the
first time → a second mark; W-lag-6 the same lag on the phone's memory → a mark, and the classes by URI; W-lag-7 (E13) the
start of a burst — the copy read written an hour ago, the one that replaced it 2 s ago → no mark, no line; W-log the log
lines; R-a…R-d a stopped writer answers; R-e (review A N1) the place leaves while submit waits for the writer's lock → `gone`;
G-1 / G-2 the gate over two places when one leaves between the round's choice of its writer and the job.
No cell reads a product file as text.
"""
import asyncio
import hashlib
import logging
import os
import re
import threading
import time
from urllib.parse import quote, unquote, urlparse

from electrum import util
from electrum.lnchannel import ChannelState
from electrum.lnworker import ChannelBackupPlaceReading

from electrum.gui.qml import qesaf
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml.qechannelbackup import update_store, load_store, PlaceResult, WalletStopped, STORE_KEY
from electrum.gui.qml.qechannelgate import QEChannelGate

from .test_qml_channel_backup_writer import _Case, sha

NEXTCLOUD = 'com.nextcloud.client.documents'
PHONE = 'com.android.externalstorage.documents'
MIN = 60
DAY = 24 * 3600
# plan v2 D4 (recheck n4), typed here
LINE = ('The sync app returned an older copy of “{}” ({}). If this keeps happening, check that the sync app finishes '
        'uploading and does not bring back old versions.')


def when(ts) -> str:
    """«last written» as the row writes it (design v2 Р-12, BR-356) — this cell's own implementation"""
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(int(ts)))


class _Seam(qesaf.PlainDocuments):
    """plain files under a `file://` URI (authority None) or a `content://<authority>/document/<id>` URI; switches: a write
    that fails with an I/O error, a read that hangs until released, the read-back of the next write hanging (the write
    itself lands)"""

    def __init__(self, root, authority=None):
        super().__init__(root)
        self.authority = authority
        self.write_io = threading.Event()
        self.refuse = set()  # file names whose write raises DocumentNoAccess
        self.read_go = threading.Event()
        self.read_go.set()
        self.in_read = threading.Event()
        self.hang_back = threading.Event()  # set: the read after the next write hangs until read_go
        self.in_back = threading.Event()    # that read has started
        self._back = False

    def uri(self, path):
        if self.authority is None:
            return qesaf.PlainDocuments.uri_for(path)
        doc = ('primary:Sync/' if self.authority == PHONE else 'wallet/') + os.path.basename(path)
        return f'content://{self.authority}/document/' + quote(doc, safe='')

    def path_of(self, uri):
        u = urlparse(uri)
        if u.scheme != 'content':
            return qesaf.PlainDocuments.path_of(uri)
        doc = unquote(u.path.rsplit('/document/', 1)[1])
        return os.path.join(self.directory, doc.rsplit('/', 1)[-1].rsplit(':', 1)[-1])

    def read(self, uri, max_bytes):
        if self._back:
            self._back = False
            self.in_back.set()
        self.in_read.set()
        self.read_go.wait(30)
        return super().read(uri, max_bytes)

    def write_truncate(self, uri, data):
        if self.write_io.is_set():
            raise qesaf.DocumentIOError('busy')
        if os.path.basename(self.path_of(uri)) in self.refuse:
            raise qesaf.DocumentNoAccess('withdrawn')
        super().write_truncate(uri, data)
        if self.hang_back.is_set():
            self.hang_back.clear()
            self.read_go.clear()
            self._back = True


class _FirstEnter:
    """a writer's lock, wrapped: the FIRST enter from one thread (the one that calls submit) first runs `hook` — while
    that thread holds nothing — and only then takes the lock; every other call goes to the real Condition"""

    def __init__(self, cond, thread_id, hook):
        self._real, self._thread, self._hook, self._fired = cond, thread_id, hook, False

    def __enter__(self):
        if not self._fired and threading.get_ident() == self._thread:
            self._fired = True
            self._hook()
        return self._real.__enter__()

    def __exit__(self, *exc):
        return self._real.__exit__(*exc)

    def __getattr__(self, name):
        return getattr(self._real, name)


class _Honest(_Case):

    def at(self, lw, docs, path, pid='f1'):
        def fn(st):
            st['places'].append(dict(cbm.PLACE_DEFAULTS, id=pid, uri=docs.uri(path), name=os.path.basename(path),
                                     provider='Nextcloud' if docs.authority == NEXTCLOUD else 'Files', local=False))
        update_store(lw.wallet.db, fn)

    def edit(self, lw, pid, **fields):
        def fn(st):
            for p in st['places']:
                if p['id'] == pid:
                    p.update(fields)
        update_store(lw.wallet.db, fn)

    async def new_package(self, lw, k):
        """one more own channel → the k-th package is written here"""
        self.pair(lw, own=True, seed=bytes([0x40 + k]) * 32)
        util.trigger_callback('channels_updated', lw.wallet)
        await self.until(lambda: self.place(lw)['written_seq'] == k and self.place(lw)['error'] is None)
        self.assertEqual(k, self.place(lw)['written_seq'])  # the state the cell stands on, produced

    async def copies(self, lw, docs, n=2, name='backup.txt'):
        """a place written n times (numbers 1..n): (the object, the path, {number: the file's bytes})"""
        path = self.file(name)
        self.at(lw, docs, path)
        self.pair(lw, own=True, seed=b'\x07' * 32)
        b = self.make(lw, docs)
        await self.until(lambda: self.place(lw)['written_seq'] == 1)
        self.assertEqual(1, self.place(lw)['written_seq'])
        kept = {1: open(path, 'rb').read()}
        for k in range(2, n + 1):
            await self.new_package(lw, k)
            kept[k] = open(path, 'rb').read()
        return b, path, kept

    async def bring_back(self, lw, b, path, data):
        """the sync app (or the provider) hands an older copy: the next read of the place finds it (an explicit round)"""
        with open(path, 'wb') as f:
            f.write(data)
        r = b.request_write(['f1'])
        await self.until(lambda: r.done.done())
        self.assertTrue(r.done.done())
        return r.done.result()['f1']

    def marks(self, lw):
        return len(self.place(lw)['rollbacks'])


class TestTheLine(_Honest):

    async def test_l1_two_cases_the_date_then_three_clean_writes(self):  # L-1 (acceptance 1, E9)
        lw = self.alice()
        docs = _Seam(self.dir)
        b, path, kept = await self.copies(lw, docs)
        b.beginEdit()                                    # the page is open for the whole run (E9): its rows are the draft's
        self.assertTrue((await self.bring_back(lw, b, path, kept[1])).ok)
        before = int(time.time())
        await self.bring_back(lw, b, path, kept[1])      # the second case, after a good rewrite in between
        after = int(time.time())
        mark = self.place(lw)['rollbacks'][-1]
        self.assertEqual((2, True), (self.marks(lw), before <= mark <= after))
        line = LINE.format('backup.txt', when(mark))
        await self.until(lambda: b.draftPlaces and b.draftPlaces[0]['rollbackText'] == line)
        seen = [(line in b.state_view().lines, b.places[0]['rollbackText'], b.draftPlaces[0]['rollbackText'])]
        for k in (3, 4, 5):                              # three clean writes in a row
            await self.new_package(lw, k)
            await self.until(lambda: b.draftPlaces[0]['rollbackText'] == ('' if k == 5 else line))
            seen.append((line in b.state_view().lines, b.places[0]['rollbackText'], b.draftPlaces[0]['rollbackText']))
        b.cancelEdit()
        self.assertEqual([(True, line, line), (True, line, line), (True, line, line), (False, '', '')], seen)
        self.assertEqual((2, 3), (self.marks(lw), self.place(lw)['clean_writes']))

    async def test_l4_a_write_that_is_not_clean_starts_the_count_again(self):  # L-4 (review B P2; plan v2 D4)
        lw = self.alice()
        docs = _Seam(self.dir)
        b, path, kept = await self.copies(lw, docs)
        await self.bring_back(lw, b, path, kept[1])
        await self.bring_back(lw, b, path, kept[1])      # two cases
        line = LINE.format('backup.txt', when(self.place(lw)['rollbacks'][-1]))
        seen = []
        for k in (3, 4):                                 # two clean writes
            await self.new_package(lw, k)
        seen.append((self.place(lw)['clean_writes'], b.places[0]['rollbackText'] == line))
        res = await self.bring_back(lw, b, path, b'')   # the file emptied: the next write succeeds, but not clean
        seen.append((res.ok, self.place(lw)['clean_writes'], b.places[0]['rollbackText'] == line))
        await self.new_package(lw, 5)                    # one clean write: the count starts again — the line stays
        seen.append((self.place(lw)['clean_writes'], b.places[0]['rollbackText'] == line))
        self.assertEqual(([(2, True), (True, 0, True), (1, True)], 2), (seen, self.marks(lw)))

    async def test_l2_the_window(self):  # L-2
        lw = self.alice()
        docs = _Seam(self.dir)
        b, path, kept = await self.copies(lw, docs, n=1)
        await self.until(lambda: 'f1' in b._verified)
        now = time.time()
        cases = {'both 31 days old': [int(now - 31 * DAY), int(now - 31 * DAY + 60)],
                 'one in the window': [int(now - 31 * DAY), int(now - 60)],
                 'both in the window': [int(now - 120), int(now - 60)]}
        out = {}
        for name, marks in cases.items():
            self.edit(lw, 'f1', rollbacks=marks, clean_writes=0)
            out[name] = (b.places[0]['rollback'], b.places[0]['rollbackText'], any('older copy' in x for x in b.state_view().lines))
        self.assertEqual({'both 31 days old': (False, '', False), 'one in the window': (False, '', False),
                          'both in the window': (True, LINE.format('backup.txt', when(int(now - 60))), True)}, out)

    async def test_l3_an_old_row(self):  # L-3: a place stored by 1.0.4 (no new keys)
        lw = self.alice()
        now = int(time.time())
        old = {'id': 'f1', 'kind': 'file', 'uri': 'file:///x/a.txt', 'name': 'a.txt', 'provider': '', 'local': False,
               'synced': None, 'written_hash': None, 'written_seq': 3, 'written_ts': now - 300, 'written_ids': [],
               'verified_ts': None, 'rollbacks': [now - 200, now - 100], 'checked_ts': None, 'error': None,
               'error_ts': None, 'added_ts': 0, 'written_state': None, 'error_cid': None, 'error_node': None}
        raw = dict(cbm.default_store(), places=[old])
        lw.wallet.db.put(STORE_KEY, raw)
        place = load_store(lw.wallet.db)['places'][0]
        self.assertEqual(([], False, 0, True, LINE.format('a.txt', when(now - 100))),
                         (place['written_seqs'], place['rollback_open'], place['clean_writes'],
                          cbm.rollback_warning(place, now), cbm.rollback_text(place, now)))


class TestOneCaseOneMark(_Honest):

    async def test_wa_a_failed_write_a_retry_and_a_restart_are_one_case(self):  # W-a (BR-397, acceptance 3)
        lw = self.alice()
        docs = _Seam(self.dir)
        b, path, kept = await self.copies(lw, docs)
        docs.write_io.set()                              # the write after the read fails (the sync app holds the file)
        first = await self.bring_back(lw, b, path, kept[1])
        retry = b.request_write(['f1'])                  # the retry reads the same old copy
        await self.until(lambda: retry.done.done())
        counts = [(first.error, self.marks(lw)), (retry.done.result()['f1'].error, self.marks(lw))]
        b.stop(join=3)
        b = self.make(lw, docs)                          # a restart: the same old copy, still not written
        await self.until(lambda: b.rounds_run >= 1 and b._first_round_done and self.place(lw)['error'] == 'io')
        counts.append((self.place(lw)['error'], self.marks(lw)))
        docs.write_io.clear()
        r = b.request_write(['f1'])
        await self.until(lambda: r.done.done())
        counts.append((r.done.result()['f1'].error, self.marks(lw)))
        self.assertEqual([('io', 1), ('io', 1), ('io', 1), (None, 1)], counts)
        # the latest package is written (a restart may number a new one): the file holds what the place says it holds
        pkg = await self.package_when(lw, path, lambda pkg: pkg.seq == self.place(lw)['written_seq'])
        self.assertEqual((self.place(lw)['written_seq'], False),
                         (pkg.seq, sha(path) == hashlib.sha256(kept[1]).hexdigest()))

    async def test_wb_a_good_write_between_two_cases(self):  # W-b (the reverse of D2)
        lw = self.alice()
        docs = _Seam(self.dir)
        b, path, kept = await self.copies(lw, docs)
        await self.bring_back(lw, b, path, kept[1])
        one = (self.marks(lw), self.place(lw)['rollback_open'])
        await self.bring_back(lw, b, path, kept[1])
        self.assertEqual(((1, False), (2, False)), (one, (self.marks(lw), self.place(lw)['rollback_open'])))

    async def test_wc_a_verify_of_our_latest_copy_closes_the_case(self):  # W-c (review B N1)
        lw = self.alice()
        docs = _Seam(self.dir)
        b, path, kept = await self.copies(lw, docs)
        b.io_stall = 60.0                                # no `timeout` error from a stall: only the stop ends the job
        docs.hang_back.set()                             # the write after the mark lands, its read-back hangs
        with open(path, 'wb') as f:
            f.write(kept[1])
        r = b.request_write(['f1'])
        await self.until(docs.in_back.is_set)
        b.stop(join=3)                                   # the wallet closes in the read-back: the write is not recorded
        docs.read_go.set()
        await self.until(lambda: r.done.done())
        landed = (r.done.result()['f1'].error, self.marks(lw), self.place(lw)['rollback_open'],
                  self.place(lw)['error'], self.records_in(lw, path).seq, self.place(lw)['written_seq'])
        # round 2 N4: the last write's time put 10 min back, so a rewrite of the same number (it stamps «now») differs
        ts = int(time.time()) - 10 * MIN
        self.edit(lw, 'f1', written_ts=ts)
        b = self.make(lw, docs)                          # the next start: its first round verifies the place
        await self.until(lambda: 'f1' in b._verified)
        # read, not written: the number and the time of the last write stay; the clean count stays 0 (D4, round 2 M-B1)
        closed = ('f1' in b._verified, self.place(lw)['written_seq'], self.place(lw)['rollback_open'],
                  self.place(lw)['clean_writes'], self.place(lw)['written_ts'])
        await self.bring_back(lw, b, path, kept[1])      # a later real rollback, before any new write
        self.assertEqual((('timeout', 1, True, None, 2, 2), (True, 2, False, 0, ts), 2), (landed, closed, self.marks(lw)))


class TestTheLag(_Honest):

    async def test_lag1_one_copy_back_is_excused_and_clean(self):  # W-lag-1 (acceptance 2)
        lw = self.alice()
        docs = _Seam(self.dir, NEXTCLOUD)
        b, path, kept = await self.copies(lw, docs)
        clean = self.place(lw)['clean_writes']
        res = await self.bring_back(lw, b, path, kept[1])
        self.assertEqual((1, True, [], 2, hashlib.sha256(kept[2]).hexdigest()),
                         (clean, res.ok, self.place(lw)['rollbacks'], self.place(lw)['clean_writes'], sha(path)))

    async def test_lag2_two_copies_back_is_excused(self):  # W-lag-2 (check F4)
        lw = self.alice()
        docs = _Seam(self.dir, NEXTCLOUD)
        b, path, kept = await self.copies(lw, docs, n=3)
        await self.bring_back(lw, b, path, kept[1])
        self.assertEqual(([], hashlib.sha256(kept[3]).hexdigest()), (self.place(lw)['rollbacks'], sha(path)))

    async def test_lag3_a_copy_not_among_the_last_five_is_a_rollback(self):  # W-lag-3 (the reverse side)
        lw = self.alice()
        docs = _Seam(self.dir, NEXTCLOUD)
        b, path, kept = await self.copies(lw, docs, n=6)
        kept_seqs = [s for s, _t in self.place(lw)['written_seqs']]
        await self.bring_back(lw, b, path, kept[1])
        self.assertEqual(([2, 3, 4, 5, 6], 1, 0), (kept_seqs, self.marks(lw), self.place(lw)['clean_writes']))

    async def test_lag4_the_replacing_copy_first_written_16_minutes_ago_is_a_rollback(self):  # W-lag-4 (reverse side, E13)
        lw = self.alice()
        docs = _Seam(self.dir, NEXTCLOUD)
        b, path, kept = await self.copies(lw, docs, n=3)
        now = int(time.time())
        newest = self.place(lw)['written_seqs'][2]       # number 3, written seconds ago
        # number 2 replaced number 1 here 16 min ago; the provider hands number 1
        self.edit(lw, 'f1', written_seqs=[[1, now - 30 * MIN], [2, now - 16 * MIN], newest])
        await self.bring_back(lw, b, path, kept[1])
        self.assertEqual((3, 1), (newest[0], self.marks(lw)))

    async def test_lag5_a_same_number_rewrite_then_the_same_lag(self):  # W-lag-5 (check F2)
        lw = self.alice()
        docs = _Seam(self.dir, NEXTCLOUD)
        b, path, kept = await self.copies(lw, docs)
        await self.bring_back(lw, b, path, kept[1])      # excused; number 2 rewritten (the same number)
        await self.bring_back(lw, b, path, kept[1])      # the provider still lags: excused again
        self.assertEqual(([], 2), (self.place(lw)['rollbacks'], self.place(lw)['written_seq']))

    async def test_lag5b_a_same_number_rewrite_keeps_the_first_time(self):  # W-lag-5b (recheck E12, re-aimed by E13)
        lw = self.alice()
        docs = _Seam(self.dir, NEXTCLOUD)
        b, path, kept = await self.copies(lw, docs)
        now = int(time.time())
        old = now - 16 * MIN
        self.edit(lw, 'f1', written_seqs=[[1, now - 17 * MIN], [2, old]])  # number 2 replaced number 1 here 16 min ago
        await self.bring_back(lw, b, path, kept[1])      # a mark; number 2 rewritten NOW (the same number)
        pair_2 = [p for p in self.place(lw)['written_seqs'] if p[0] == 2]
        await self.bring_back(lw, b, path, kept[1])      # number 1 again: number 2's FIRST write is still 16 min old
        self.assertEqual(([[2, old]], 2), (pair_2, self.marks(lw)))

    async def test_lag7_the_start_of_a_burst_is_excused(self):  # W-lag-7 (E13, acceptance 2)
        lw = self.alice()
        docs = _Seam(self.dir, NEXTCLOUD)
        b, path, kept = await self.copies(lw, docs)
        now = int(time.time())
        # an hour of quiet after number 1, then number 2 written 2 s ago; one earlier case in the window, so that a
        # mark now would light the line
        self.edit(lw, 'f1', written_seqs=[[1, now - 60 * MIN], [2, now - 2]], rollbacks=[now - DAY],
                  rollback_open=False, clean_writes=0)
        await self.bring_back(lw, b, path, kept[1])      # the provider still hands number 1
        self.assertEqual((1, '', False, hashlib.sha256(kept[2]).hexdigest()),
                         (self.marks(lw), b.places[0]['rollbackText'],
                          any('older copy' in x for x in b.state_view().lines), sha(path)))

    async def test_lag6_the_phone_memory_is_never_excused(self):  # W-lag-6 (the reverse side) + the classes (D3)
        lw = self.alice()
        docs = _Seam(self.dir, PHONE)
        b, path, kept = await self.copies(lw, docs)
        await self.bring_back(lw, b, path, kept[1])
        classes = {name: cbm.place_class(dict(cbm.PLACE_DEFAULTS, uri=uri)) for name, uri in (
            ('nextcloud', 'content://com.nextcloud.client.documents/document/wallet%2Fa.txt'),
            ('memory', 'content://com.android.externalstorage.documents/document/primary%3ASync%2Fa.txt'),
            ('downloads', 'content://com.android.providers.downloads.documents/document/raw%3A%2Fa.txt'),
            ('drive', 'drive:0001'), ('desktop', 'file:///home/u/a.txt'))}
        now = int(time.time())
        older = ChannelBackupPlaceReading(kind='records', ids=frozenset(), hash=b'\x11' * 32, seq=1, node=None,
                                          unreadable_records=0)
        lag = {name: cbm.is_sync_lag(older, dict(cbm.PLACE_DEFAULTS, uri=uri, written_seq=2,
                                                 written_seqs=[[1, now - 60], [2, now - 30]]), now)
               for name, uri in (('drive', 'drive:0001'), ('desktop', 'file:///home/u/a.txt'),
                                 ('nextcloud', 'content://com.nextcloud.client.documents/document/wallet%2Fa.txt'))}
        self.assertEqual((1, {'nextcloud': 'provider', 'memory': 'memory', 'downloads': 'memory', 'drive': 'cloud',
                              'desktop': 'file'}, {'drive': False, 'desktop': False, 'nextcloud': True}),
                         (self.marks(lw), classes, lag))

    async def test_log_the_numbers_never_the_uri(self):  # W-log (D7, recheck n5)
        lw = self.alice()
        docs = _Seam(self.dir, NEXTCLOUD)
        b, path, kept = await self.copies(lw, docs)
        logs = []
        handler = logging.Handler()
        handler.emit = lambda record: logs.append(record.getMessage())
        root = logging.getLogger()
        root.addHandler(handler)
        t0 = int(time.time())
        # number 2 replaced number 1 here 300 s ago; our last write (a same-number rewrite) 120 s ago
        self.edit(lw, 'f1', written_seqs=[[1, t0 - 900], [2, t0 - 300]], written_ts=t0 - 120)
        try:
            await self.bring_back(lw, b, path, kept[1])  # excused
            spent = int(time.time()) - t0 + 1
            self.edit(lw, 'f1', written_seqs=[])
            docs.write_io.set()
            await self.bring_back(lw, b, path, kept[1])  # marked; the write fails
            r = b.request_write(['f1'])                  # the same case again: not marked
            await self.until(lambda: r.done.done())
        finally:
            root.removeHandler(handler)
        mine = [m for m in logs if 'place f1' in m and ('rollback' in m or 'lag' in m or 'io at' in m)]
        kinds = [('excused' if 'excused' in m else 'marked' if 'rollback marked' in m else
                  'again' if 'seen again' in m else 'io write' if 'io at write' in m else m) for m in mine]
        self.assertEqual(['excused', 'marked', 'io write', 'again', 'io write'], kinds)
        self.assertIn('number 1 read, 2 written, last written [1, 2]', mine[0])
        self.assertIn('provider', mine[0])
        # E13's measure and review B N2's: the copy that replaced the one read, its first write, and our last write
        m = re.search(r'replaced here by number (\d+) first written (\d+) s ago, our last write (\d+) s ago', mine[0])
        ages = (int(m.group(1)), 300 <= int(m.group(2)) <= 300 + spent, 120 <= int(m.group(3)) <= 120 + spent) if m \
            else mine[0]
        mark = 'number 1 read, 2 written, last written [], not among the last written, our last write ' in mine[1]
        self.assertEqual(((2, True, True), True), (ages, mark), mine[:2])
        self.assertEqual([], [m for m in logs if 'content://' in m or 'backup.txt' in m or 'wallet%2F' in m])


class TestAStoppedWriterAnswers(_Honest):
    """BR-381 (plan v2 D5): a job given to a writer that no longer runs jobs is answered, never kept"""

    def job(self, r):
        # states given (empty): a job with a text and no states is refused `package` before any read (BR-267 D10)
        return cbm._Job(purpose='write', text='x', hash=b'\x00' * 32, ids=frozenset(), seq=1, rounds=[r], states={})

    async def test_ra_a_submit_after_the_place_left(self):  # R-a (acceptance 3, BR-381's race, deterministic)
        lw = self.alice()
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw, start=False)
        w = b._writer('f1')                              # the round took the place's writer…
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()
        b.cancelEdit()                                   # …then the place left: _clear_unticked popped, abandoned, stopped it
        r = cbm.WriteRound(['f1'])
        w.submit(self.job(r))                            # …and only now the round's job reaches it
        fut = r.results['f1']
        self.assertEqual((True, PlaceResult(False, 'gone')), (fut.done(), fut.result() if fut.done() else None))

    async def test_rb_a_job_between_abandon_and_stop(self):  # R-b
        lw = self.alice()
        path = self.file()
        self.add_place(lw, path)
        docs = _Seam(self.dir)
        b = self.make(lw, docs, start=False)
        b.io_stall = 60.0
        w = b._writer('f1')
        docs.read_go.clear()
        busy = cbm.WriteRound(['f1'])
        w.submit(self.job(busy))                         # the writer is busy: its read hangs
        await self.until(docs.in_read.is_set)
        self.assertTrue(docs.in_read.is_set())           # the state the cell stands on: the writer is busy in a read
        late = cbm.WriteRound(['f1'])
        real_abandon = w.abandon
        calls = []

        def abandon():                                   # a round's submit lands between abandon() and stop() — of the
            real_abandon()                               # visit's end (the 2nd call; the 1st is «Done»'s hold)
            calls.append(1)
            if len(calls) == 2:
                w.submit(self.job(late))
        w.abandon = abandon
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()
        b.cancelEdit()
        fut = late.results['f1']
        answered = (fut.done(), fut.result() if fut.done() else None)
        docs.read_go.set()
        self.assertEqual(((True, PlaceResult(False, 'gone')), PlaceResult(False, 'gone')),
                         (answered, busy.results['f1'].result(timeout=5)))

    async def test_rc_a_writer_ended_by_a_stopped_wallet(self):  # R-c
        lw = self.alice()
        path = self.file()
        self.add_place(lw, path)
        docs = _Seam(self.dir)
        b = self.make(lw, docs, start=False)
        os.remove(path)
        b.alive = lambda: False

        def stopped(*a, **k):
            raise WalletStopped()
        b._set_place_error = stopped
        w = b._writer('f1')
        first = cbm.WriteRound(['f1'])
        w.submit(self.job(first))                        # the read fails, recording it finds the wallet stopped
        await self.until(lambda: not w.thread.is_alive())
        later = cbm.WriteRound(['f1'])
        w.submit(self.job(later))
        fut = later.results['f1']
        self.assertEqual((False, PlaceResult(False, 'timeout'), (True, PlaceResult(False, 'timeout'))),
                         (w.thread.is_alive(), first.results['f1'].result(timeout=5),
                          (fut.done(), fut.result() if fut.done() else None)))

    async def test_rd_a_writer_ended_by_an_unexpected_error(self):  # R-d (check F13)
        lw = self.alice()
        path = self.file()
        self.add_place(lw, path)
        docs = _Seam(self.dir)
        b = self.make(lw, docs, start=False)
        os.remove(path)

        def broken(*a, **k):
            raise RuntimeError('the store is broken')
        b._set_place_error = broken
        w = b._writer('f1')
        first = cbm.WriteRound(['f1'])
        w.submit(self.job(first))
        await self.until(lambda: not w.thread.is_alive())
        later = cbm.WriteRound(['f1'])
        w.submit(self.job(later))
        got = [(f.done(), f.result() if f.done() else None) for f in (first.results['f1'], later.results['f1'])]
        self.assertEqual([(True, PlaceResult(False, 'io')), (True, PlaceResult(False, 'io'))], got)

    async def test_re_the_place_leaves_inside_submit(self):  # R-e (review A N1: the check and the slot are one step)
        lw = self.alice()
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw, start=False)
        w = b._writer('f1')                              # the round took the place's writer
        place = load_store(lw.wallet.db)['places']
        ran = []

        def leave():                                     # in another thread: the person's removal pops, abandons and
            t = threading.Thread(target=b._commit, args=([], False, place))  # stops this writer; its thread ends
            t.start()
            t.join(10)
            w.thread.join(10)
            ran.append((t.is_alive(), w.thread.is_alive()))
        w._cond = _FirstEnter(w._cond, threading.get_ident(), leave)
        r = cbm.WriteRound(['f1'])
        w.submit(self.job(r))                            # its first enter of the lock lets the removal run whole
        fut = r.results['f1']
        self.assertEqual(([(False, False)], True, PlaceResult(False, 'gone')),
                         (ran, fut.done(), fut.result() if fut.done() else None))


class TestTheGateOverAStoppedWriter(_Honest):
    """check F6: D5 answers a job of a place that left at once, so the round ends and the gate decides — on the places
    still stored"""

    async def gate_round(self, *, fail_first: bool):
        lw = self.alice()
        for name, pid in (('a.txt', 'f1'), ('b.txt', 'f2')):
            self.add_place(lw, self.file(name), pid=pid)
        docs = _Seam(self.dir)
        b = self.make(lw, docs)
        await self.until(lambda: b.rounds_run >= 1 and b._first_round_done)
        g = QEChannelGate(lw.wallet, b)
        g.gate_wait = 60.0
        self.addCleanup(g.stop)
        trail, timeouts = [], []

        async def finish(c, *, send, mark_sent=None):
            trail.append('broadcast' if send else 'cancel')
            if send and mark_sent is not None:
                mark_sent()
            return True
        lw.finish_held_opening = finish
        real_timeout = g._on_timeout

        def on_timeout(*a):
            timeouts.append(a)
            real_timeout(*a)
        g._on_timeout = on_timeout
        if fail_first:
            docs.refuse.add('a.txt')                     # f1 refuses the write (no access)
        gate_rounds, armed, removed = [], [], []
        real_request, real_drain, real_writer = b.request_write, b._drain_requests, b._writer

        def request(ids=None, **kw):
            r = real_request(ids, **kw)
            gate_rounds.append(r)
            return r

        def drain():
            reqs = real_drain()
            if any(r in gate_rounds for r, _p, _f in reqs):
                armed.append(True)
            return reqs

        def writer(pid):
            w = real_writer(pid)                         # recheck n7: after _writer() returned (it holds self._lock)
            if pid == 'f2' and armed and not removed:
                removed.append(True)                     # the person unticks b.txt between the choice and the job
                st = load_store(lw.wallet.db)
                keep = [p for p in st['places'] if p['id'] == 'f1']
                b._commit(keep, False, [p for p in st['places'] if p['id'] == 'f2'])
            return w
        b.request_write, b._drain_requests, b._writer = request, drain, writer
        chan, _t = self.pair(lw, own=True)
        chan.set_state(ChannelState.OPENING, force=True)
        g.begin(chan)

        async def run():
            try:
                await g.hold(chan, None)
            finally:
                g.end(chan)
        task = asyncio.ensure_future(run())
        await self.until(lambda: trail or g.live_view()['state'] == 'backup_failed', timeout=10)  # a hang guard
        state = g.live_view()['state']
        task.cancel()
        return trail, state, timeouts, bool(removed), [p['id'] for p in load_store(lw.wallet.db)['places']]

    async def test_g1_the_place_left_the_other_holds_the_channel(self):  # G-1
        trail, _state, timeouts, removed, places = await self.gate_round(fail_first=False)
        self.assertEqual((['broadcast'], [], True, ['f1']), (trail, timeouts, removed, places))

    async def test_g2_the_place_left_the_other_failed(self):  # G-2 (a reverse-side guard: green on the base too)
        trail, state, timeouts, removed, places = await self.gate_round(fail_first=True)
        self.assertEqual(([], 'backup_failed', [], True, ['f1']), (trail, state, timeouts, removed, places))
