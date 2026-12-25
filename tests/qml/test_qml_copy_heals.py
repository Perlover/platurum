"""Platurum, track copy-heals (BR-728, BR-725, BR-727), plan v2 + edits E1-E4 of its re-check, fix round 1 (reviews C and D): a place of
the channel copy that failed for a passing reason comes back by itself, and the opening window sees what the copy knows.

Behaviour: the real QEChannelBackup and QEChannelGate; a file place goes through the real qesaf.AndroidDocuments over a stand-in of
Android's resolver (_Phone) whose files are real files and whose failures the cell sets; Google Drive through the real PlayCloud
(test_qml_drive_offline's stand-ins). The core's end of an opening is the recorder of test_qml_channel_backup_writer. Expected values are
literals of the brief's acceptance points and of the plan. Waits are hang guards; «nothing more happens» is a count over a second whose
schedule allows none.

What was NOT measured here: what a real document provider answers while it is updated, the real Play services.
"""
import asyncio
import os
import threading
import time
import types
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from electrum import util
from electrum.lnchannel import ChannelState

from electrum.gui.qml import qesaf
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qechannelgate as gm
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml.qechannelbackup import update_store
from electrum.gui.qml.qechannelgate import QEChannelGate, ChannelOpeningCancelled

from ..test_lnchannel import pay_alice_to_bob
from ..channel_backup_helpers import wallet_from_text, ELECTRUM_WORDS
from . import test_qml_channel_backup_writer as W
from . import test_qml_drive_offline as D

LATER = 60.0                       # s: a delay no cell lives to see
UNAVAILABLE = ['availability', '2']  # Play services need an update
DENIED = ['status', '10']
HOUR = 3600

# what the phone answers for a document
NULL = 'null'          # the open: FileNotFoundException, the query: null
EMPTY = 'empty'        # … an empty list
SILENT = 'silent'      # … the query raises
LISTED = 'listed'      # … the provider still shows the document
BROKEN = 'broken'      # the open raises something else
NO_PFD = 'no pfd'      # the open gives nothing
DENY = 'deny'          # SecurityException


class _Pfd:
    def __init__(self, fd):
        self.fd = fd

    def getFd(self):
        return self.fd

    def close(self):
        os.close(self.fd)

    closeWithError = lambda self, _msg: os.close(self.fd)


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def moveToFirst(self):
        return self.rows > 0

    def getString(self, _i):
        return 'name.txt'

    def close(self):
        pass


class _Phone:
    """ContentResolver over a directory. `how[name]`: the answers of the opens for reading, in order, the last one repeats (absent or []:
    the file itself — a missing one answers NULL, as a provider does); `writes[name]`: the same for the opens for writing"""

    def __init__(self, root):
        self.root = root
        self.how, self.writes, self.last = {}, {}, {}
        self.opens = []            # (name, mode, monotonic time)
        self.held = True
        self.hang, self.hang_write = threading.Event(), threading.Event()  # cleared: every open waits; the opens for writing do
        self.hang.set()
        self.hang_write.set()

    def path(self, uri):
        return os.path.join(self.root, uri.rsplit('/', 1)[-1])

    def openFileDescriptor(self, uri, mode):
        name = os.path.basename(self.path(uri))
        self.opens.append((name, mode, time.monotonic()))
        self.hang.wait(30)
        if mode != 'r':
            self.hang_write.wait(30)
        row = (self.how if mode == 'r' else self.writes).get(name)
        answer = None
        if row:
            answer = row.pop(0) if len(row) > 1 else row[0]
        if answer is None and not os.path.exists(self.path(uri)):
            answer = NULL
        self.last[name] = answer
        if answer == NO_PFD:
            return None
        if answer == DENY:
            raise W._JavaError('java.lang.SecurityException', 'the permission was taken back')
        if answer == BROKEN:
            raise W._JavaError('java.lang.IllegalStateException', 'the provider is broken')
        if answer is not None:
            raise W._JavaError('java.io.FileNotFoundException', 'could not open it')
        return _Pfd(os.open(self.path(uri), os.O_RDONLY if mode == 'r' else os.O_WRONLY | os.O_TRUNC))

    def getPersistedUriPermissions(self):
        perm = types.SimpleNamespace(getUri=lambda: types.SimpleNamespace(equals=lambda _other: True),
                                     isWritePermission=lambda: True, isReadPermission=lambda: True)
        return types.SimpleNamespace(toArray=lambda: [perm] if self.held else [])

    def query(self, uri, _projection, _a, _b, _c):
        answer = self.last.get(os.path.basename(self.path(uri)))
        if answer == SILENT:
            raise W._JavaError('java.lang.IllegalStateException', 'the provider is not running')
        return {NULL: None, EMPTY: _Cursor(0)}.get(answer, _Cursor(1))

    def reads(self, name='backup.txt'):
        return [t for n, mode, t in self.opens if n == name and mode == 'r']


class _Heals(W._Case):
    maxDiff = None
    recorder, ends, live = W.TestTheOpenGate.recorder, W.TestTheOpenGate.ends, W.TestTheOpenGate.live

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.phone = _Phone(self.dir)
        self.docs = qesaf.AndroidDocuments.__new__(qesaf.AndroidDocuments)
        self.docs._activity = types.SimpleNamespace(getContentResolver=lambda: self.phone)
        self.docs._Uri = types.SimpleNamespace(parse=lambda s: s)
        self.docs._String = str
        self.docs._autoclass = lambda _name: types.SimpleNamespace(DISPLAY_NAME='_display_name')
        self.addCleanup(self.phone.hang.set)
        self.addCleanup(self.phone.hang_write.set)

    @staticmethod
    def uri(name):
        return f'content://org.nextcloud.documents/document/{name}'

    def add_file(self, lw, name='backup.txt', pid='f1', **fields):
        path = self.file(name)

        def fn(st):
            st['places'].append(dict(cbm.PLACE_DEFAULTS, id=pid, uri=self.uri(name), name=name, provider='Nextcloud', **fields))
        update_store(lw.wallet.db, fn)
        return path

    def backup(self, lw, delays, start=True):
        b = self.make(lw, self.docs, start=False)
        b.retry_delays = delays
        self.trail = []      # (error, the dot) of f1 as each report of a writer left them, the repeats dropped

        def note():
            now = (self.error(lw), self.store(lw)['dot'])
            if not self.trail or self.trail[-1] != now:
                self.trail.append(now)
        b.recorded_listeners.append(note)
        if start:
            b.start()
        return b

    def error(self, lw, pid='f1'):
        return self.place(lw, pid)['error']

    async def is_error(self, lw, error, pid='f1'):
        self.assertTrue(await self.until(lambda: self.error(lw, pid) == error), (self.place(lw, pid)['error'], self.trail))

    def change(self, lw, dot=None, pid='f1', **fields):
        def fn(st):
            for p in st['places']:
                if p['id'] == pid:
                    p.update(fields)
            if dot is not None:
                st['dot'] = dot
        update_store(lw.wallet.db, fn)

    async def written_wallet(self, delays, names=('backup.txt',)):
        """a wallet whose file places hold its copy; nothing failed yet"""
        for old in self.objects:                          # of a subtest that ended early
            old.stop(join=3)
        self.phone.how.clear()
        self.phone.writes.clear()
        lw = self.alice()
        self.mine, self.theirs = self.pair(lw, own=True)
        for i, name in enumerate(names):
            self.add_file(lw, name, pid=f'f{i + 1}')
        b = self.backup(lw, delays)
        self.assertTrue(await self.until(lambda: len(b._verified) == len(names)))
        self.phone.opens.clear()
        self.trail.clear()
        return lw, b

    def new_state(self, lw, n):
        """a new channel: a new package"""
        chan, _t = self.pair(lw, own=True, seed=bytes([0x40 + n]) * 32)
        util.trigger_callback('channel', lw.wallet, chan)
        return chan

    async def press(self, b, pid='f1'):
        res = await asyncio.wait_for(asyncio.wrap_future(b.request_write([pid]).done), 15)
        return res[pid].error

    def dots(self, b):
        return b.dot, b.rowDot, b.dotPlaces

    async def named(self, lw, b):
        """`gone` told, its dot lit"""
        await self.is_error(lw, 'gone')
        self.assertTrue(await self.until(lambda: self.store(lw)['dot']))


# --- Google Drive: Play services unavailable (BR-728; plan v2 D1) ------------------------------------------------------

class TestPlayServicesUnavailable(D._Offline):

    async def test_h1_written_without_a_restart_with_the_newest_state(self):  # acceptance 1
        lw, mine, theirs, b = await self.written_wallet(delays=(0.3, 0.3))
        self.glue.mode = UNAVAILABLE
        for tag in (b'\x31', b'\x32'):  # two payments, two transitions each: ctn 4
            a_id, b_id = pay_alice_to_bob(mine, theirs, tag * 32)
            self.settle(mine, theirs, tag * 32, a_id, b_id)
            util.trigger_callback('channel', lw.wallet, mine)
        await self.is_error(lw, 'no_access')
        self.assertTrue(await self.until(lambda: self.dot(lw)))
        self.glue.mode = None
        self.assertTrue(await self.until(lambda: not self.error(lw) and not self.dot(lw)))
        r = self.states_in(lw, self.file('read.txt', self.drive.files[self.file_id]['data']))[mine.channel_id]
        self.assertEqual((4, 8), (r.ctn, b.state_view().number))

    async def test_h2_without_end_it_is_told_at_once_and_asked_by_the_row(self):  # acceptance 2
        lw, _m, _t, b = await self.written_wallet(delays=(0.2, 0.7, LATER))
        self.glue.log.clear()
        self.glue.mode = UNAVAILABLE
        first = (await self.press(b)).error
        self.assertTrue(await self.until(lambda: self.dot(lw)))
        told = (first, self.error(lw), b.state_view().number)
        b.dotSeen()
        await asyncio.sleep(2.0)
        self.assertEqual((('no_access', 'no_access', 3), 3, False), (told, self.asks(), self.dot(lw)))  # the press, 0.2 s, 0.7 s
        self.assertEqual({('silent_token', False)}, {c[:2] for c in self.glue.java_calls()})

    async def test_h3_denied_is_final(self):  # acceptance 3
        lw, _m, _t, b = await self.written_wallet(delays=(0.2, 0.2))
        self.glue.mode = DENIED
        n = self.asks()
        self.assertEqual('no_access', (await self.press(b)).error)
        await self.new_channel(lw, 1)
        await asyncio.sleep(1.0)
        self.assertEqual((n + 1, 'no_access', {}), (self.asks(), self.error(lw), b._retry))

    async def test_h3_it_is_no_counted_refusal(self):
        lw, _m, _t, b = await self.written_wallet(delays=(0.2, LATER))
        got = []
        for mode in (D.REFUSED, UNAVAILABLE):
            self.glue.mode = mode
            await self.press(b)
            got.append(b._refused['d1'][0])
        self.assertEqual([1, 1], got)


# --- a file place: a moment, a deleted document (BR-725; plan v2 D2, D3) -----------------------------------------------

class TestTheAnswers(_Heals):

    async def test_h11_what_android_says_of_a_document(self):
        self.file('there.txt', b'x')
        rows = [  # the answer → (class, unconfirmed, unanswered)
            (NULL, ('DocumentGone', True, False)), (EMPTY, ('DocumentGone', True, False)),
            (LISTED, ('DocumentIOError', False, False)), (SILENT, ('DocumentIOError', False, True)),
            (BROKEN, ('DocumentIOError', False, True)), (NO_PFD, ('DocumentIOError', False, True)),
            (DENY, ('DocumentNoAccess', False, False)),
        ]

        def said(call):
            try:
                call()
                return 'no failure'
            except qesaf.DocumentError as e:
                return type(e).__name__, getattr(e, 'unconfirmed', False), getattr(e, 'unanswered', False)
        got = []
        for answer, _want in rows:
            self.phone.how['there.txt'] = self.phone.writes['there.txt'] = [answer]
            got.append((answer, said(lambda: self.docs.read(self.uri('there.txt'), 10)),
                        said(lambda: self.docs.write_truncate(self.uri('there.txt'), b'y'))))
        self.assertEqual([(a, want, want) for a, want in rows], got)
        plain = qesaf.PlainDocuments.uri_for(os.path.join(self.dir, 'missing.txt'))
        self.assertEqual(('DocumentGone', False, False), said(lambda: qesaf.PlainDocuments(self.dir).read(plain, 10)))


class TestAMoment(_Heals):

    async def test_h4_a_moment_is_never_gone(self):  # acceptance 4
        for answer in (NULL, EMPTY, SILENT, BROKEN):
            with self.subTest(answer):
                lw, b = await self.written_wallet((0.3, 5.0, LATER))
                self.phone.how['backup.txt'] = [answer, None]
                chan = self.new_state(lw, 1)
                await self.until(lambda: chan.channel_id.hex() in self.place(lw)['written_ids'] and not self.error(lw))
                self.assertEqual([('io', False), (None, False)], self.trail)
                b.stop(join=3)

    async def test_h9_a_permission_taken_away_is_final(self):  # acceptance 7
        for how in ('SecurityException', 'the grant no longer held'):
            with self.subTest(how):
                lw, b = await self.written_wallet((0.2, 0.2))
                if how == 'SecurityException':
                    self.phone.how['backup.txt'] = [DENY]
                else:
                    self.phone.how['backup.txt'], self.phone.held = [NULL], False
                got = await self.press(b)
                self.new_state(lw, 1)
                await asyncio.sleep(1.0)
                self.assertEqual(('no_access', 'no_access', 1, {}), (got, self.error(lw), len(self.phone.reads()), b._retry))
                self.phone.how.clear()
                self.phone.held = True
                b.stop(join=3)


class TestADeletedDocument(_Heals):

    async def test_h5_it_is_told_by_the_places_own_retry(self):  # acceptance 5
        lw, b = await self.written_wallet((0.2, 1.0, LATER))
        os.remove(os.path.join(self.dir, 'backup.txt'))
        self.new_state(lw, 1)
        await self.named(lw, b)
        reads = self.phone.reads()
        self.assertEqual(['io', 'gone'], [e for e, _dot in self.trail])
        self.assertEqual((False, 3), (self.trail[0][1], len(reads)))  # the first look, 0.2 s, and the one that names it
        self.assertGreaterEqual(reads[2] - reads[0], 1.0)             # not before the hold (a bound, not a duration)
        self.assertEqual(('No access to the backup place', []), (b.state_view().title, os.listdir(self.dir)))

    async def test_h6_nothing_puts_the_name_off_or_brings_it_on(self):  # check of v1, F3
        for label in ('presses', 'new states', 'a row grown by failures before'):
            with self.subTest(label):
                lw, b = await self.written_wallet((0.3, 3.0, LATER))
                early = []
                if label.startswith('a row'):
                    self.phone.how['backup.txt'] = [LISTED]
                    for _ in range(3):
                        await self.press(b)
                    self.phone.opens.clear()
                self.phone.how['backup.txt'] = [NULL]
                early.append(await self.press(b))
                for n in range(4):
                    if label == 'presses':
                        early.append(await self.press(b))
                    elif label == 'new states':
                        asked = len(self.phone.reads())
                        self.new_state(lw, n)
                        await self.until(lambda: len(self.phone.reads()) > asked)
                        early.append(self.error(lw))
                self.assertEqual({'io'}, set(early))
                await self.named(lw, b)  # by its own retry: the next one of the row is LATER
                reads = self.phone.reads()
                self.assertGreaterEqual(reads[-1] - reads[0], 3.0)
                self.phone.how.clear()
                b.stop(join=3)

    async def test_h14_a_provider_silent_in_turn_does_not_hide_it(self):  # check of v1, F4
        lw, b = await self.written_wallet((0.1, 1.0, 0.3))
        self.phone.how['backup.txt'] = [NULL, SILENT] * 50
        self.new_state(lw, 1)
        await self.named(lw, b)
        self.assertEqual(3, len(self.phone.reads()))  # not found, silent, not found once the hold is over
        # the control: the provider shows the document in between — it is there
        b.stop(join=3)
        self.phone.how.clear()
        lw, b = await self.written_wallet((0.1, 1.0, 0.3))
        self.phone.how['backup.txt'] = [NULL, LISTED] * 50
        self.new_state(lw, 1)
        await self.until(lambda: len(self.phone.reads()) >= 9)
        self.assertEqual([('io', False)], self.trail)

    async def test_h15_sessions_shorter_than_the_hold(self):  # check of v1, F2
        rows = [  # the last answer of the session before, how long ago it failed → what the first look of this one says, the dot
            (NULL, 100, ('gone', True)), (SILENT, 100, ('gone', True)), (NULL, 5, ('io', False)),
            (NULL, None, ('io', False)), (NULL, -100, ('io', False)),
        ]
        for last, ago, want in rows:
            with self.subTest((last, ago)):
                lw, b = await self.written_wallet((LATER, 60.0))
                self.phone.how['backup.txt'] = [last]
                first = (await self.press(b), self.store(lw)['dot'])
                b.stop(join=3)
                self.change(lw, error_ts=None if ago is None else int(time.time()) - ago)
                self.phone.how['backup.txt'] = [NULL]
                self.phone.opens.clear()
                b = self.backup(lw, (LATER, 60.0))
                await self.until(lambda: self.trail)
                await self.until(lambda: self.store(lw)['dot'] == want[1])
                await asyncio.sleep(0.2)
                self.assertEqual((('io', False), want, 1),
                                 (first, (self.error(lw), self.store(lw)['dot']), len(self.phone.reads())))
                self.phone.how.clear()
                b.stop(join=3)

    async def test_h16_a_file_just_chosen_is_judged_as_before(self):  # _classify: no waiting in the sheet
        lw, b = await self.written_wallet((LATER,))
        self.phone.how['new.txt'] = [NULL]
        b.beginEdit()
        b._append_draft_place(self.uri('new.txt'), 'new.txt', 'Nextcloud', False)
        await self.until(lambda: not b._draft['places'][-1]['checking'])
        self.assertEqual(('new.txt', 'gone'), (b._draft['places'][-1]['name'], b._draft['places'][-1]['error']))
        b.cancelEdit()

    async def test_h12_the_re_read_of_a_closing_sees_what_it_saw(self):  # qechannelrestore over the same exceptions
        lw, b = await self.written_wallet((LATER,))
        provide = crm.saved_state_provider(types.SimpleNamespace(wallet=lw.wallet, channelBackup=b))
        got = {}
        for answer in (None, NULL, SILENT):
            self.phone.how['backup.txt'] = [answer]
            got[answer] = [(x.ok, x.is_place) for x in provide()]
        self.assertEqual({None: [(True, True)], NULL: [(False, True)], SILENT: [(False, True)]}, got)


class TestTheDocumentIsBack(_Heals):

    async def test_h7_h17_written_by_itself_and_every_dot_goes_out(self):  # acceptance 6; a moment longer than the hold
        for how in ('the file came back', 'the provider came back'):
            with self.subTest(how):
                lw, b = await self.written_wallet((0.2, 0.5))
                path, aside = os.path.join(self.dir, 'backup.txt'), os.path.join(self.dir, 'aside')
                if how == 'the file came back':
                    os.rename(path, aside)
                else:
                    self.phone.how['backup.txt'] = [NULL]
                chan = self.new_state(lw, 1)
                await self.named(lw, b)
                b.dotSeen()
                lit = self.dots(b)
                if how == 'the file came back':
                    os.rename(aside, path)
                self.phone.how.clear()
                self.assertTrue(await self.until(lambda: not self.error(lw) and not b.rowDot))
                self.assertEqual(((False, True, ['f1']), (False, False, []), 8), (lit, self.dots(b), b.state_view().number))
                self.assertIn(chan.channel_id, {i for i in self.lw_ids(lw, path)})
                # and the button's own dot, not seen this time
                self.phone.how['backup.txt'] = [NULL]
                self.new_state(lw, 2)
                await self.named(lw, b)
                self.phone.how.clear()
                self.assertTrue(await self.until(lambda: not self.store(lw)['dot']))
                b.stop(join=3)

    def lw_ids(self, lw, path):
        with open(path, 'rb') as f:
            return lw.read_channel_backup_place(f.read()).ids

    async def test_h7_another_content_is_not_overwritten(self):  # acceptance 6: judged before every write, as before

        def text(lw, seq, *chans):
            for c in chans:
                self.pair(lw, own=True, seed=c * 32)
            records = [r for _c, r in lw.wallet_channel_backup_records()]
            return (lw.export_channel_backup_records(records, seq=seq, node=lw.node_keypair.pubkey) + '\n').encode()

        def newer(lw):
            records = [r for _c, r in lw.wallet_channel_backup_records()]
            return (lw.export_channel_backup_records(records, seq=99, node=lw.node_keypair.pubkey) + '\n').encode()
        contents = {
            'unreadable': lambda lw: b'a shopping list\n',
            'second_device': newer,
            'diverged': lambda lw: text(self.alice(), 1, b'\x0c'),
        }
        got = {}
        for want, content in contents.items():
            lw, b = await self.written_wallet((0.2, 0.4))
            path = os.path.join(self.dir, 'backup.txt')
            os.remove(path)
            self.assertTrue(await self.press(b) == 'io')
            await self.named(lw, b)
            data = content(lw)
            with open(path + '.new', 'wb') as f:
                f.write(data)
            os.rename(path + '.new', path)
            await self.until(lambda: self.error(lw) not in ('gone', 'io'))
            await asyncio.sleep(0.6)
            with open(path, 'rb') as f:
                got[want] = (self.error(lw), f.read() == data, [m for _n, m, _t in self.phone.opens if m != 'r'])
            b.stop(join=3)
        self.assertEqual({k: (k, True, []) for k in contents}, got)

    async def test_h8_a_new_state_takes_it_and_nothing_spins(self):
        lw, b = await self.written_wallet((0.2, 0.5, LATER))
        path, aside = os.path.join(self.dir, 'backup.txt'), os.path.join(self.dir, 'aside')
        os.rename(path, aside)
        await self.press(b)
        await self.named(lw, b)
        self.new_state(lw, 1)     # taken at once, still missing: read, never written
        n = len(self.phone.reads())
        await self.until(lambda: len(self.phone.reads()) > n)
        await asyncio.sleep(0.2)
        self.assertEqual(('gone', {'r'}, ['aside']), (self.error(lw), {m for _n, m, _t in self.phone.opens}, os.listdir(self.dir)))
        os.rename(aside, path)
        chan = self.new_state(lw, 2)
        self.assertTrue(await self.until(lambda: chan.channel_id.hex() in self.place(lw)['written_ids'] and not self.error(lw)))

    async def test_h8_a_round_without_a_job_leaves_no_retry_in_the_past(self):
        lw, b = await self.written_wallet((0.2, 0.5, 0.6))
        self.phone.how['backup.txt'] = [NULL]
        await self.press(b)
        await self.named(lw, b)
        real = b._compute_on_loop

        def failing():
            raise RuntimeError('no package')
        b._compute_on_loop = failing
        await asyncio.sleep(0.8)
        n = b.rounds_run
        await asyncio.sleep(1.0)
        self.assertLessEqual(b.rounds_run - n, 2)
        b._compute_on_loop = real
        self.phone.how.clear()
        self.assertTrue(await self.until(lambda: not self.error(lw)))

    async def test_h10_what_was_told_is_not_told_again(self):  # plan v2 D3; acceptance 11
        lw, b = await self.written_wallet((0.2, 0.4, 0.2))
        self.phone.how['backup.txt'] = [NULL]
        await self.press(b)
        await self.named(lw, b)
        b.dotSeen()
        self.trail.clear()
        for answer in (SILENT, BROKEN, NULL):
            self.phone.how['backup.txt'] = [answer]
            n = len(self.phone.reads())
            await self.until(lambda: len(self.phone.reads()) >= n + 2)
        self.phone.hang.clear()                           # a call slower than io_stall, then the same answer
        await self.until(lambda: 'f1' in b._stalled)
        self.phone.hang.set()
        n = len(self.phone.reads())
        await self.until(lambda: len(self.phone.reads()) >= n + 2)
        self.assertEqual([('gone', False)], self.trail)
        # the control: the person's own try is told, as before
        await self.press(b)
        self.assertTrue(await self.until(lambda: self.store(lw)['dot']))

    async def test_h10_a_place_that_left_starts_anew(self):
        lw, b = await self.written_wallet((LATER, 0.6))
        self.phone.how['backup.txt'] = [NULL]
        await self.press(b)
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.setDraftManual(True)
        self.assertTrue(b.commitEdit())
        await asyncio.sleep(0.8)                          # longer than the hold
        self.add_file(lw)
        self.assertEqual('io', await self.press(b))

    async def test_h18_a_document_that_reads_is_not_gone(self):  # re-check, E2
        for answer in (BROKEN, SILENT, LISTED):
            with self.subTest(answer):
                lw, b = await self.written_wallet((0.2, 0.4, 0.2))
                self.phone.how['backup.txt'] = [NULL]
                self.new_state(lw, 1)
                await self.named(lw, b)
                self.phone.writes['backup.txt'] = [answer]
                self.phone.how.clear()                    # the file is there and reads; its open for writing fails
                await self.is_error(lw, 'io')
                await asyncio.sleep(0.6)
                self.assertEqual(('io', {}), (self.error(lw), b._missing))
                self.phone.writes.clear()
                self.assertTrue(await self.until(lambda: not self.error(lw)))
                b.stop(join=3)

    async def test_h19_a_document_just_read_is_not_named_by_an_older_answer(self):  # re-check, E2; review C, F3
        lw, b = await self.written_wallet((0.3, 1.0, 0.3))
        self.phone.how['backup.txt'] = [NULL, None]       # not found once, then it reads
        self.phone.writes['backup.txt'] = [NULL]          # … and its open for writing finds nothing
        self.new_state(lw, 1)
        self.assertTrue(await self.until(lambda: len(self.phone.reads()) >= 5))
        reads = self.phone.reads()
        self.assertGreaterEqual(reads[3] - reads[0], 1.0)  # the hold of the first answer ran out before the last refusals (a bound)
        self.assertEqual([('io', False)], self.trail)


class TestTheSeconds(_Heals):
    """the other cells shorten the delays; here they are the product's: the object as the wallet makes it, its clock set by hand to every
    try the place asks for"""

    async def test_h20_the_row_of_the_retries_and_the_hold(self):  # plan v2: the row, the hold; review D, 5
        got = {}
        for answer in (SILENT, NULL):
            lw = self.alice()
            self.add_file(lw)
            b = cbm.QEChannelBackup(lw.wallet, documents=self.docs, daemon_lookup=lambda: None, start=False)
            self.objects.append(b)
            self.phone.how['backup.txt'] = [answer]
            clock, got[answer] = 0, []
            with mock.patch.object(cbm, 'time', mock.Mock(wraps=time, monotonic=lambda: clock)):
                for _try in range(6):
                    with self.assertRaises(qesaf.DocumentError) as said:
                        self.docs.read(self.uri('backup.txt'), 10)
                    b._writer('f1')._doc_failed(said.exception, 'read')
                    got[answer].append((clock, self.error(lw)))
                    clock = b._retry['f1'][1]
        self.assertEqual({
            # 10, 60, 300, 900 s after the try before, then every 900 s
            SILENT: [(0, 'io'), (10, 'io'), (70, 'io'), (370, 'io'), (1270, 'io'), (2170, 'io')],
            # not found: named 60 s after the first answer, then the same row
            NULL: [(0, 'io'), (10, 'io'), (60, 'gone'), (360, 'gone'), (1260, 'gone'), (2160, 'gone')],
        }, got)


class TestTheStoreOf148(_Heals):

    async def test_h13_a_start_over_a_named_place(self):  # acceptance 11
        rows = [  # stored, the answers → the error and the dot (put out before the start) after the first look
            ('gone', [None], (None, False)), ('no_access', [None], (None, False)),
            ('gone', [SILENT], ('gone', False)),   # nothing learned
            ('gone', [NULL], ('gone', True)),      # as before this track: still missing at a start is told
            ('no_access', [NULL], ('no_access', True)),
        ]
        keys = None
        for stored, answers, want in rows:
            with self.subTest((stored, answers)):
                lw, b = await self.written_wallet((LATER, LATER))
                b.stop(join=3)
                keys = keys or (set(lw.wallet.db.get(cbm.STORE_KEY)), set(lw.wallet.db.get(cbm.STORE_KEY)['places'][0]))
                self.change(lw, error=stored, error_ts=1, dot=False)
                self.phone.how['backup.txt'] = answers
                b = self.backup(lw, (LATER, LATER))
                await self.until(lambda: self.trail)
                await self.until(lambda: self.store(lw)['dot'] == want[1])
                await asyncio.sleep(0.3)
                self.assertEqual(want, (self.error(lw), self.store(lw)['dot']))
                self.assertEqual(keys, (set(lw.wallet.db.get(cbm.STORE_KEY)), set(lw.wallet.db.get(cbm.STORE_KEY)['places'][0])))
                self.phone.how.clear()
                b.stop(join=3)
        self.assertEqual(set(cbm.PLACE_DEFAULTS), keys[1])


# --- the opening (BR-727; plan v2 D4-D6) -------------------------------------------------------------------------------

class _Openings(_Heals):

    def gate(self, lw, b, wait=0.4):
        g = QEChannelGate(lw.wallet, b)
        g.gate_wait = wait
        self.addCleanup(g.stop)
        return g

    async def quiet(self, cond, timeout=15.0):
        """until() without Qt's queue: an app that is away gets no signal"""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            await asyncio.sleep(0.02)
        return False

    async def held(self, *, names=('backup.txt',), delays=(1.0, 0.3), answer=SILENT, hours=None, failing=None):
        """an own opening whose request failed: its window says «Backup not saved», the gate's timer has run out"""
        lw = self.alice()
        for i, name in enumerate(names):
            self.add_file(lw, name, pid=f'f{i + 1}')
        b = self.backup(lw, delays)
        await self.until(lambda: b._first_round_done)
        g = self.gate(lw, b)
        chan, _t = self.pair(lw, own=True)
        chan.set_state(ChannelState.OPENING, force=True)
        log = []
        self.recorder(lw, log)
        real = lw.finish_held_opening

        self.decided = []   # the sendings somebody decided; the repeated one of a mark `sent` (plan v2 Р8 of open-gate) has no mark_sent

        async def finish(c, *, send, mark_sent=None):
            if mark_sent is not None:
                self.decided.append(send)
            log.append([(p['id'], c.channel_id.hex() in p['written_ids'], p['error']) for p in self.store(lw)['places']])
            return await real(c, send=send, mark_sent=mark_sent)
        lw.finish_held_opening = finish
        for name in failing or names:
            self.phone.how[name] = [answer]
        task = await self.live(g, chan)
        if hours is not None:
            self.age(lw, chan, hours)
        self.assertTrue(await self.until(lambda: g.live_view()['state'] == 'backup_failed' and g._gate(chan.channel_id).timed_out))
        self.assertEqual([], self.ends(log))
        return lw, b, g, chan, log, task

    def age(self, lw, chan, hours):
        def fn(st):
            st['gate'][chan.channel_id.hex()] = {'since': int(time.time() - hours * HOUR)}
        update_store(lw.wallet.db, fn)

    def may_send(self, lw, chan):
        """what an object asks before it sends an opening it did not begin: the complete transaction, its inputs unspent, a young one"""
        chan.storage['init_height'] = 1000
        for patch in (mock.patch.object(gm, '_complete_tx', lambda w, c: object()),
                      mock.patch.object(gm, '_inputs_unspent', lambda w, tx: True),
                      mock.patch.object(lw.wallet.adb, 'get_local_height', lambda: 1010)):
            patch.start()
            self.addCleanup(patch.stop)

    def holds(self, lw, chan, pid='f1'):
        p = self.place(lw, pid)
        return chan.channel_id.hex() in p['written_ids'] and not p['error']

    async def end(self, g, task):
        g.stop()
        await asyncio.gather(task, return_exceptions=True)


class TestTheWindowGoesOn(_Openings):

    async def test_g1_a_retry_in_the_background_sends_it_once(self):  # acceptance 8
        lw, b, g, chan, log, task = await self.held()
        self.phone.how.clear()
        self.assertTrue(await self.quiet(task.done))       # the gate's timer ran out before; Qt's queue is not touched
        await asyncio.sleep(0.5)
        self.assertEqual([[('f1', True, None)], 'broadcast'], log)
        self.assertIsInstance(self.store(lw)['gate'][chan.channel_id.hex()].get('sent'), int)

    async def test_g2_never_with_a_place_unwritten_or_in_error(self):
        lw, b, g, chan, log, task = await self.held(names=('a.txt', 'b.txt'))
        self.phone.how['a.txt'] = [None]
        self.assertTrue(await self.until(lambda: self.holds(lw, chan, 'f1')))
        await asyncio.sleep(0.5)
        got = {'one of two': self.ends(log)}
        # written, but a copy without this channel (its package was computed before)
        self.change(lw, pid='f2', error=None, written_ids=[])
        b._tell_recorded()
        await asyncio.sleep(0.1)
        got['without the channel'] = self.ends(log)
        self.change(lw, pid='f2', error='second_device', written_ids=[chan.channel_id.hex()])
        b._tell_recorded()
        await asyncio.sleep(0.1)
        got['in error'] = self.ends(log)
        self.assertEqual({'one of two': [], 'without the channel': [], 'in error': []}, got)
        self.phone.how['b.txt'] = [None]                    # the control: the second one too
        self.change(lw, pid='f2', error='io')
        self.assertTrue(await self.until(task.done))
        self.assertEqual(['broadcast'], self.ends(log))

    async def test_g3_cancelled_first_sent_first(self):
        lw, b, g, chan, log, task = await self.held()
        g.act('cancel', '')
        with self.assertRaises(ChannelOpeningCancelled):
            await asyncio.wait_for(task, 10)
        self.phone.how.clear()
        self.assertTrue(await self.until(lambda: self.holds(lw, chan)))
        await asyncio.sleep(0.4)
        got = [self.ends(log)]
        b.stop(join=3)
        lw, b, g, chan, log, task = await self.held()
        real, release = lw.finish_held_opening, asyncio.Event()

        async def slow(c, **kw):
            await release.wait()                            # the broadcast is on its way
            return await real(c, **kw)
        lw.finish_held_opening = slow
        self.phone.how.clear()
        await self.until(lambda: g._gate(chan.channel_id).resolution == 'written')
        g.act('cancel', '')
        b._tell_recorded()
        await asyncio.sleep(0.2)
        release.set()
        await asyncio.wait_for(task, 10)
        got.append(self.ends(log))
        self.assertEqual([['cancel'], ['broadcast']], got)

    async def test_g3_two_gates_of_one_wallet(self):
        lw, b, g, chan, log, task = await self.held()
        self.may_send(lw, chan)                             # so that only the registry keeps the second one from it (review D, 2)
        other = self.gate(lw, b)                            # a QEWallet made again
        other._synced = True
        other._scan()
        self.phone.how.clear()
        self.assertTrue(await self.until(task.done))
        await asyncio.sleep(0.4)
        self.assertEqual((1, 'written', None), (len(self.decided), g._outcomes.get(chan.channel_id), other._outcomes.get(chan.channel_id)))

    async def test_g4_outside_the_waiting_nothing_is_sent(self):
        lw = self.alice()
        self.add_file(lw)
        b = self.backup(lw, (LATER,))
        await self.until(lambda: b._first_round_done)
        g = self.gate(lw, b, wait=LATER)
        chan, _t = self.pair(lw, own=True)
        chan.set_state(ChannelState.OPENING, force=True)
        log = []
        self.recorder(lw, log)
        g.begin(chan)                                       # begin() ran, hold() did not yet: no round of the gate
        self.change(lw, written_ids=[chan.channel_id.hex()], error=None)
        b._tell_recorded()
        await asyncio.sleep(0.1)
        early = (self.ends(log), g._gate(chan.channel_id).resolution)
        # a stall is reported under the backup's lock while the loop's thread holds the gate's: neither waits for the other
        with g._lock:
            t = threading.Thread(target=b._place_stalled, args=('f1',), daemon=True)
            t.start()
            t.join(5)
            stuck = t.is_alive()
        g._gate(chan.channel_id).rounds_done = 1            # as after a round
        self.change(lw, error=None)
        g.stop()
        b._tell_recorded()
        await asyncio.sleep(0.1)
        self.assertEqual((([], None), False, [], False),
                         (early, stuck, self.ends(log), g._on_recorded in b.recorded_listeners))


class TestTheReason(_Openings):

    def line(self, g):
        return g.live_view()['lines'][1]

    async def test_g5_the_window_says_what_the_card_knows(self):  # acceptance 9
        lw, b, g, chan, log, task = await self.held(delays=(0.3, 1.0, 0.3), answer=NULL)
        redraws = []
        g.liveChanged.connect(lambda: redraws.append(1))
        got = [self.line(g)]
        await self.is_error(lw, 'gone')
        await self.until(lambda: redraws)
        got.append(self.line(g))
        n, asked = len(redraws), len(self.phone.reads())
        await self.until(lambda: len(self.phone.reads()) >= asked + 3)
        same = len(redraws) - n                             # the same reason again: the buttons are not made anew
        self.phone.how['backup.txt'] = [LISTED]
        await self.is_error(lw, 'io')
        await self.until(lambda: len(redraws) > n)
        got.append(self.line(g))
        self.phone.how['backup.txt'] = [DENY]
        await self.is_error(lw, 'no_access')
        await self.until(lambda: len(redraws) > n + 1)
        got.append(self.line(g))
        self.assertEqual((['Nextcloud does not answer.', 'No access to the file.', 'Nextcloud does not answer.', 'No access to the file.'],
                          0, 'backup_failed', []), (got, same, g.live_view()['state'], self.ends(log)))
        await self.end(g, task)

    async def test_g5_which_of_several_is_named(self):  # check of v1, F7
        lw, b, g, chan, log, task = await self.held(names=('a.txt', 'b.txt', 'c.txt'), delays=(LATER,))
        named = []
        for error in ('no_access', 'locked', 'diverged', None):
            self.change(lw, pid='f3', error=error)
            named.append(g.live_view()['lines'][0].split(' to ')[-1])
        self.assertEqual(['c.txt.', 'c.txt.', 'c.txt.', 'a.txt.'], named)
        await self.end(g, task)

    def asked(self, b):
        ids, real = [], b.request_write
        b.request_write = lambda pids=None, **kw: (ids.append(pids), real(pids, **kw))[1]
        return ids

    async def test_g6_retry_asks_for_the_places_that_fail_now(self):  # check of v1, F6
        lw, b, g, chan, log, task = await self.held(names=('a.txt', 'b.txt'), delays=(1.0,))
        self.phone.how['a.txt'] = [None]                    # written in the background
        self.assertTrue(await self.until(lambda: self.holds(lw, chan, 'f1')))
        ids = self.asked(b)
        g.gate_wait = LATER
        self.phone.hang.clear()                             # b.txt is being written
        self.phone.how['b.txt'] = [None]
        g.act('retry', '')
        await self.until(lambda: g.live_view()['state'] == 'saving')
        b._tell_recorded()
        await asyncio.sleep(0.2)
        state = g.live_view()['state']                      # the old answer of a.txt does not bring the failure back
        self.phone.hang.set()
        self.assertTrue(await self.until(task.done))
        self.assertEqual(([['f2']], 'saving', ['broadcast']), (ids, state, self.ends(log)))


class TestTheAge(_Openings):
    """plan v2 D6, re-check E1: by itself only while the mark is younger than 24 hours, in the window and in the row"""

    async def test_g8_a_window_written_in_the_background(self):
        got = {}
        for hours in (1, 25):
            lw, b, g, chan, log, task = await self.held(hours=hours)
            self.phone.how.clear()
            await self.until(lambda: self.holds(lw, chan))
            await asyncio.sleep(0.5)
            got[hours] = self.ends(log)
            if hours == 25:                                 # everything is written: «Retry» asks for every place, then sends
                # one place in the window is read before that; not measured: several places, the row — nothing waits for them (BR-748)
                ids, reads, real = [], len(self.phone.reads()), b.request_write
                state = g.live_view()['state']
                b.request_write = lambda pids=None, **kw: (ids.append(pids), real(pids, **kw))[1]
                g.act('retry', '')
                await self.until(task.done)
                got['retry'] = (state, ids, len(self.phone.reads()) > reads, self.ends(log))
            await self.end(g, task)
            b.stop(join=3)
        self.assertEqual({1: ['broadcast'], 25: [], 'retry': ('backup_failed', [None], True, ['broadcast'])}, got)

    async def test_g8_a_late_answer_to_the_openings_own_request(self):  # as before, whatever its age
        lw = self.alice()
        self.add_file(lw)
        b = self.backup(lw, (LATER,))
        await self.until(lambda: b._first_round_done)
        g = self.gate(lw, b, wait=0.3)
        chan, _t = self.pair(lw, own=True)
        chan.set_state(ChannelState.OPENING, force=True)
        log = []
        self.recorder(lw, log)
        self.phone.hang.clear()
        task = await self.live(g, chan)
        self.age(lw, chan, 25)
        await self.until(lambda: g.live_view()['state'] == 'backup_failed')
        early = self.ends(log)
        self.phone.hang.set()
        self.assertTrue(await self.until(task.done))
        self.assertEqual(([], ['broadcast']), (early, self.ends(log)))

    async def test_g9_the_request_before_ends_after_retry(self):  # plan v2 D6, `n == g.round_no`; review C, F2
        lw = self.alice()
        self.add_file(lw)
        b = self.backup(lw, (LATER,))
        await self.until(lambda: b._first_round_done)
        b.debounce = LATER                                  # no round of the channel's own event: the first write is the opening's request
        g = self.gate(lw, b, wait=0.3)
        chan, _t = self.pair(lw, own=True)
        chan.set_state(ChannelState.OPENING, force=True)
        log = []
        self.recorder(lw, log)
        self.phone.hang_write.clear()                       # the opening's own request hangs in its write …
        self.phone.writes['backup.txt'] = [BROKEN, None]    # … which fails in the end; the next one is good
        task = await self.live(g, chan)
        self.age(lw, chan, 25)
        self.assertTrue(await self.until(lambda: g.live_view()['state'] == 'backup_failed' and self.error(lw) == 'timeout'))
        g.act('retry', '')
        self.assertTrue(await self.until(lambda: g._gate(chan.channel_id).round_no == 2 and b._writers['f1']._newer_waiting()))
        self.phone.hang_write.set()
        await self.until(lambda: self.holds(lw, chan))
        await self.until(task.done, timeout=3)              # not asserted: the sending is the measure
        writes = [name for name, mode, _t in self.phone.opens if mode != 'r']
        self.assertEqual((['backup.txt'] * 2, True, ['broadcast']), (writes, self.holds(lw, chan), self.ends(log)))
        await self.end(g, task)

    async def row(self, name, hours):
        """the wallet loaded again with an opening that waited: its file does not answer, the row of the Channels tab shows"""
        lw = wallet_from_text(self, ELECTRUM_WORDS, passphrase=name)
        chan, _t = self.pair(lw, own=True)
        chan.set_state(ChannelState.OPENING, force=True)
        self.add_file(lw)
        self.age(lw, chan, hours)
        log = []
        self.recorder(lw, log)
        self.may_send(lw, chan)
        self.phone.how['backup.txt'] = [SILENT]
        b = self.backup(lw, (0.8, 0.8))
        g = self.gate(lw, b)
        g._synced = True
        g._scan()
        self.assertTrue(await self.until(lambda: b.state_view().number == 1))
        return lw, b, g, chan, log

    async def test_g7_the_row_of_the_channels_tab(self):  # acceptance 10
        # the sendings while Qt's queue stood, as while Android has the app away (review D, 3); the same after it ran; the row shows
        got = {}
        for name, hours, retry in (('1 h', 1, None), ('25 h', 25, None), ('25 h, a failed Retry', 25, 'fails'),
                                   ('25 h, a good Retry', 25, 'good')):
            lw, b, g, chan, log = await self.row(name, hours)
            cid = chan.channel_id
            if retry == 'good':
                b.retry_delays = (LATER,)
                self.phone.how.clear()
                g.act('gate_retry', cid.hex())
            elif retry == 'fails':
                n = g._gate(cid).rounds_done
                g.act('gate_retry', cid.hex())
                await self.quiet(lambda: g._gate(cid).rounds_done > n)
            self.phone.how.clear()
            await self.quiet(lambda: self.holds(lw, chan))
            await asyncio.sleep(0.6)
            away = self.ends(log)
            QCoreApplication.processEvents()
            await asyncio.sleep(0.2)                        # what the queue held posts to the loop
            got[name] = (away, self.ends(log), b.state_view().number == 1)
            g.stop()
            b.stop(join=3)
        self.assertEqual({'1 h': (['broadcast'], ['broadcast'], False), '25 h': ([], [], True), '25 h, a failed Retry': ([], [], True),
                          '25 h, a good Retry': (['broadcast'], ['broadcast'], False)}, got)
