"""BR-767, BR-743: the app that is picked in "Share" gets a copy, never the file in Downloads, and a file that is not whole
is never seen there.

The product's own functions of electrum/gui/qml/qeapp.py and QEChannelBackup.share run here, in this process, over
- `Store`, a stand-in of Android's MediaStore: the files lie in a directory, a pending one under a hidden name; `update`
  publishes it, over a taken name as « (1)»; `delete` with 'is_pending=1' leaves a published one alone (all four measured
  on Android 14, .apk-build/emulator-runs/90c90534a-20261226-093219-smoke/part-1/s34-measure.txt); `put` refuses a bare int,
  as pyjnius does;
- a real directory as the app's cache.
The expected values are literals of the approved plan (D1-D4, edits E1-E8, E12, E14) typed here.
NOT measured here, only on the device (scenario S34): SharedFile.java, the grants, and what pyjnius makes of the calls.
"""
import hashlib
import os
import shutil
import stat
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import Qt

from electrum import platform
from electrum.gui.qml import qeapp
from electrum.gui.qml.qechannelbackup import QEChannelBackup

DAY = 24 * 60 * 60
NAMES = ('platurum-log-20261226-101112.txt', 'platurum-full-log-20261226-101112.txt',
         'platurum-channels-c52ffffac05e-20261226-1011.txt', 'platurum-channels-20261226-1011.txt')
CHUNKS = (b'first\n', 'второй\n'.encode(), b'x' * 2_500_000, b'\nlast\n')


def brief(data):
    """a big file as its length and its digest: a red comparison of megabytes takes minutes to say what differs"""
    return data if len(data) < 1000 else (len(data), hashlib.sha256(data).hexdigest())


WHOLE = brief(b''.join(CHUNKS))


class Integer:
    def __init__(self, value):
        self.value = value


class Values:
    def __init__(self):
        self.values = {}

    def put(self, name, value):
        assert isinstance(value, (str, Integer)), 'pyjnius: No methods called put matching your arguments'
        self.values[name] = value.value if isinstance(value, Integer) else value


class Uri:
    def __init__(self, text):
        self.text = text

    @staticmethod
    def parse(text):
        return Uri(text)

    def toString(self):
        return self.text


class Store:
    """Android's MediaStore; `fails`: {'insert'|'w'|'r'|'update'|'delete': an exception to raise, or 0 for `update`}"""
    ROOT = 'content://media/external/downloads'

    def __init__(self, cache, downloads):
        self.cache, self.downloads = cache, downloads
        self.rows, self.fails, self.events = {}, {}, []

    def _happened(self, what):
        """what was asked, and what lay there when it was"""
        self.events.append((what, self.visible() != {}, len(self.private('unfinished')), len(self.private('copies'))))
        if isinstance(self.fails.get(what), BaseException):
            raise self.fails[what]

    def private(self, name):
        return sorted(os.path.join(d, f) for d, _, found in os.walk(os.path.join(self.cache, 'shared', name)) for f in found)

    def visible(self):
        return {n: self.read(n) for n in os.listdir(self.downloads) if not n.startswith('.pending-')}

    def hidden(self):
        return [n for n in os.listdir(self.downloads) if n.startswith('.pending-')]

    def read(self, name):
        with open(os.path.join(self.downloads, name), 'rb') as f:
            return brief(f.read())

    def path(self, uri):
        return os.path.join(self.downloads, self.rows[uri.text]['file'])

    def insert(self, base, values):
        assert base == self.ROOT and values.values['mime_type'] == 'text/plain', values.values
        self._happened('insert')
        name, uri = values.values['_display_name'], f'{self.ROOT}/{1000000018 + len(self.rows)}'
        pending = values.values.get('is_pending', 0)
        self.rows[uri] = {'name': name, 'pending': pending, 'file': f'.pending-1798881665-{name}' if pending else name}
        open(self.path(Uri(uri)), 'x').close()
        return Uri(uri)

    def openFileDescriptor(self, uri, mode):
        self._happened(mode)
        fd = os.open(self.path(uri), {'w': os.O_WRONLY, 'r': os.O_RDONLY}[mode])
        return SimpleNamespace(detachFd=lambda: fd)

    def update(self, uri, values, where, args):
        assert (values.values, where, args) == ({'is_pending': 0}, None, None)
        self._happened('update')
        if 'update' in self.fails:
            return self.fails['update']
        row = self.rows[uri.text]
        stem, ext = os.path.splitext(row['name'])
        name, n = row['name'], 0
        while os.path.exists(os.path.join(self.downloads, name)):
            n += 1
            name = f'{stem} ({n}){ext}'
        old = self.path(uri)
        row.update(pending=0, file=name)
        os.rename(old, self.path(uri))
        return 1

    def delete(self, uri, where, args):
        assert where in (None, 'is_pending=1') and args is None
        self._happened('delete')
        row = self.rows.get(uri.text)
        if row is None or (where and not row['pending']):
            return 0
        os.unlink(self.path(uri))
        del self.rows[uri.text]
        return 1


class SharedFiles(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='share-copy-')
        self.addCleanup(shutil.rmtree, self.tmp)
        cache, downloads = os.path.join(self.tmp, 'cache'), os.path.join(self.tmp, 'Download')
        os.mkdir(cache)
        os.mkdir(downloads)
        self.store = Store(cache, downloads)
        self.intents = []
        activity = SimpleNamespace(
            getContentResolver=lambda: self.store, getPackageName=lambda: 'app.platurum.test.electrum',
            getCacheDir=lambda: SimpleNamespace(getAbsolutePath=lambda: cache), startActivity=self.intents.append)
        classes = {'android.provider.MediaStore$Downloads': SimpleNamespace(EXTERNAL_CONTENT_URI=Store.ROOT),
                   'android.content.ContentValues': Values, 'java.lang.Integer': Integer, 'android.net.Uri': Uri,
                   'android.content.ClipData': SimpleNamespace(newRawUri=lambda label, uri: ('clip', label, uri.text))}
        logged = self.logged = mock.Mock()
        for name, value in (('jpythonActivity', activity), ('autoclass', classes.__getitem__), ('systemSdkVersion', 34),
                            ('get_logger', lambda _name: logged)):
            patch = mock.patch.object(qeapp, name, value, create=True)
            patch.start()
            self.addCleanup(patch.stop)

    def copies(self):
        """{the name of a copy: its bytes}, each in a directory of its own: 32 hex digits"""
        out = {}
        for path in self.store.private('copies'):
            self.assertRegex(os.path.relpath(path, os.path.join(self.store.cache, 'shared', 'copies')), r'^[0-9a-f]{32}/[^/]+$')
            with open(path, 'rb') as f:
                out[os.path.basename(path)] = brief(f.read())
        return out

    def assertNothingIsLeft(self):
        self.assertEqual((self.store.visible(), self.store.hidden(), self.store.rows, self.store.private('')),
                         ({}, [], {}, []))
        copies = os.path.join(self.store.cache, 'shared', 'copies')
        self.assertEqual(os.listdir(copies) if os.path.isdir(copies) else [], [])

    def old_copy(self, age, n):
        """a copy made `age` seconds ago"""
        directory = os.path.join(self.store.cache, 'shared', 'copies', f'{n:032x}')
        os.makedirs(directory)
        with open(os.path.join(directory, f'{n}.txt'), 'w') as f:
            f.write(str(n))
        os.utime(directory, (time.time() - age,) * 2)


class TestTheSave(SharedFiles):

    def test_the_file_and_its_copy_are_whole_and_nobody_saw_a_piece(self):
        for name in NAMES:
            with self.subTest(name=name):
                self.setUp()
                saved = qeapp._save_chunks_to_downloads(name, CHUNKS)
                self.assertEqual((self.store.visible(), self.store.hidden()), ({name: WHOLE}, []))
                self.assertEqual(self.copies(), {name: WHOLE})
                self.assertEqual([saved.copy], self.store.private('copies'))
                # (asked; a file is seen in Downloads; notes; copies): the note is there from the first byte to the
                # publishing, and goes after it
                self.assertEqual(self.store.events, [('insert', False, 0, 0), ('w', False, 1, 0), ('r', False, 1, 0),
                                                     ('update', False, 1, 1)])
                self.assertEqual(self.store.private('unfinished'), [])
                self.logged.exception.assert_not_called()

    def test_the_text_goes_the_same_way(self):
        saved = qeapp._save_text_to_downloads(NAMES[2], 'пакет\n')
        self.assertEqual((self.store.visible(), self.copies()), ({NAMES[2]: 'пакет\n'.encode()},) * 2)
        self.assertEqual(os.path.basename(saved.copy), NAMES[2])

    def test_a_taken_name_is_not_overwritten(self):
        """two packages of the channel backup in one minute"""
        for text in ('one', 'two'):
            qeapp._save_text_to_downloads(NAMES[2], text)
        self.assertEqual(self.store.visible(), {NAMES[2]: b'one', NAMES[2][:-4] + ' (1).txt': b'two'})

    def test_an_error_anywhere_but_in_the_copy_leaves_nothing(self):
        boom = OSError('no room')
        for step, what in (('insert', boom), ('w', boom), ('update', boom), ('update', 0)):
            with self.subTest(step=step, what=what):
                self.setUp()
                self.store.fails[step] = what
                with self.assertRaises(Exception) as raised:
                    qeapp._save_chunks_to_downloads(NAMES[0], CHUNKS)
                self.assertEqual(str(raised.exception), 'could not finish the file in Downloads' if what == 0 else 'no room')
                self.assertNothingIsLeft()

    def test_a_piece_that_android_fails_to_delete_keeps_its_note(self):
        self.store.fails.update(w=OSError('no room'), delete=RuntimeError('boom'))
        with self.assertRaises(OSError):
            qeapp._save_chunks_to_downloads(NAMES[0], CHUNKS)
        self.assertEqual((len(self.store.hidden()), len(self.store.private('unfinished'))), (1, 1))
        self.store.fails.clear()
        qeapp._drop_unfinished_downloads()
        self.assertNothingIsLeft()

    def test_no_note_no_file(self):
        """what cannot be noted would stay in Downloads when the app is killed"""
        os.mkdir(os.path.join(self.store.cache, 'shared'))
        open(os.path.join(self.store.cache, 'shared', 'unfinished'), 'w').close()
        with self.assertRaises(OSError):
            qeapp._save_chunks_to_downloads(NAMES[0], CHUNKS)
        self.assertEqual((self.store.visible(), self.store.hidden(), self.copies()), ({}, [], {}))

    def test_a_cancel_leaves_nothing(self):
        """between the parts as they are written (4) and as the copy is made (3 parts of a million bytes)"""
        for at in range(7):
            with self.subTest(at=at):
                self.setUp()
                left = [at]

                def each(parts):
                    for part in parts:
                        if left[0] == 0:
                            raise qeapp._LogRunCancelled()
                        left[0] -= 1
                        yield part
                with self.assertRaises(qeapp._LogRunCancelled):
                    qeapp._save_chunks_to_downloads(NAMES[1], CHUNKS, each)
                self.assertEqual([e[0] for e in self.store.events], ['insert', 'w', 'delete'] if at < 4 else
                                 ['insert', 'w', 'r', 'delete'])
                self.assertNothingIsLeft()
                self.logged.exception.assert_not_called()

    def test_a_copy_that_cannot_be_made_does_not_cost_the_file(self):
        def nothing_to_read():
            self.store.fails['r'] = OSError('no room')

        def cut_short():  # an old size, as /sdcard told it for half a minute (README of the emulator, H2)
            opened = self.store.openFileDescriptor

            def open_file(uri, mode):
                pfd = opened(uri, mode)
                if mode == 'r':
                    fd = pfd.detachFd()
                    os.lseek(fd, 1000, os.SEEK_SET)
                return pfd
            self.store.openFileDescriptor = open_file

        def no_directory():
            os.mkdir(os.path.join(self.store.cache, 'shared'))
            open(os.path.join(self.store.cache, 'shared', 'copies'), 'w').close()
        for breaks, name in ((nothing_to_read, NAMES[0]), (cut_short, NAMES[0]), (no_directory, NAMES[0]),
                             (lambda: None, 'два слова.txt'), (lambda: None, '.hidden')):
            with self.subTest(breaks=breaks.__name__, name=name):
                self.setUp()
                breaks()
                saved = qeapp._save_chunks_to_downloads(name, CHUNKS)
                self.assertEqual((saved.copy, self.store.visible()), (None, {name: WHOLE}))
                if breaks is not no_directory:
                    self.assertEqual(self.copies(), {})
                    self.assertEqual(self.store.private('unfinished'), [])
                self.logged.exception.assert_called()

    def test_what_was_made_is_dropped_whole(self):
        saved = qeapp._save_chunks_to_downloads(NAMES[0], CHUNKS)
        qeapp._drop_saved_file(saved)
        self.assertNothingIsLeft()

    def test_the_copy_is_dropped_when_android_refuses_to_delete_the_file(self):
        saved = qeapp._save_chunks_to_downloads(NAMES[0], CHUNKS)
        self.store.fails['delete'] = RuntimeError('boom')
        qeapp._drop_saved_file(saved)
        self.assertEqual((self.copies(), list(self.store.visible())), ({}, [NAMES[0]]))


class TestTheLifeOfTheCopies(SharedFiles):

    def left(self):
        return sorted(self.copies())

    def test_a_day_and_three(self):
        rows = {'young': ([10, 20, 30], ['0.txt', '1.txt', '2.txt']),
                'the fourth goes': ([40, 10, 20, 30], ['1.txt', '2.txt', '3.txt']),
                'a day old': ([DAY - 60, DAY + 60], ['0.txt']),
                'the clock was set back': ([-DAY + 60, -DAY - 60], ['0.txt']),
                'set back an hour, then one more': ([-3400, -3500, -3600, 10], ['0.txt', '1.txt', '3.txt'])}
        for what, (ages, left) in rows.items():
            with self.subTest(what=what):
                self.setUp()
                for n, age in enumerate(ages):
                    self.old_copy(age, n)
                qeapp._sweep_shared_copies()
                self.assertEqual(self.left(), left)

    def test_a_new_one_is_one_of_the_three(self):
        for n, age in enumerate((40, 10, 20, 30)):
            self.old_copy(age, n)
        qeapp._save_chunks_to_downloads(NAMES[0], CHUNKS)
        self.assertEqual(self.left(), ['1.txt', '2.txt', NAMES[0]])
        # the sweeps while the person is in the app that got it, and after, leave it
        for _ in range(3):
            qeapp._sweep_shared_copies()
        self.assertEqual(self.left(), ['1.txt', '2.txt', NAMES[0]])

    def test_a_copy_that_is_being_read_is_read_to_its_end(self):
        self.old_copy(DAY + 60, 7)
        with open(self.store.private('copies')[0]) as f:
            qeapp._sweep_shared_copies()
            self.assertEqual((self.left(), f.read()), ([], '7'))

    def test_it_never_raises(self):
        qeapp._sweep_shared_copies()  # nothing was ever shared
        self.logged.exception.assert_not_called()
        self.old_copy(DAY + 60, 1)
        self.old_copy(10, 2)
        real = os.scandir

        class Gone:  # the thread of a log deletes a copy while the sweep looks at them
            def __init__(self, entries):
                self.entries = entries

            def __enter__(self):
                return iter([SimpleNamespace(stat=mock.Mock(side_effect=FileNotFoundError), path='/nowhere'), *self.entries])

            def __exit__(self, *_):
                self.entries.close()
        with mock.patch.object(qeapp.os, 'scandir', lambda path: Gone(real(path)) if str(path).endswith('copies') else real(path)):
            qeapp._sweep_shared_copies()
        self.assertEqual(self.left(), ['2.txt'])
        self.logged.exception.assert_not_called()
        copies = os.path.join(self.store.cache, 'shared', 'copies')
        os.chmod(copies, 0)
        self.addCleanup(os.chmod, copies, stat.S_IRWXU)
        qeapp._sweep_shared_copies()
        self.logged.exception.assert_called_once()


class TestTheStartOfTheApp(SharedFiles):
    """What a process that was killed has left."""

    def killed_at(self, step):
        """the app dies as it asks Android for this"""
        class Killed(BaseException):
            pass
        store = self.store
        with mock.patch.object(qeapp, '_drop_saved_file', lambda saved: None), \
                mock.patch.object(qeapp, '_remove_file', lambda path: None):  # (nothing cleans up after a kill)
            store.fails[step] = Killed()
            try:
                qeapp._save_chunks_to_downloads(NAMES[1], CHUNKS)
            except Killed:
                pass
        store.fails.clear()
        del store.events[:]

    def test_a_piece_goes_with_its_note(self):
        for step in ('w', 'r', 'update'):
            with self.subTest(step=step):
                self.setUp()
                self.killed_at(step)
                self.assertEqual((self.store.visible(), len(self.store.hidden())), ({}, 1))
                qeapp._drop_unfinished_downloads()
                self.assertEqual((self.store.rows, self.store.hidden(), self.store.private('unfinished')), ({}, [], []))

    def test_a_published_file_stays_whatever_a_note_says(self):
        """killed between the publishing and the end of the note, or a note that has outlived its file"""
        with mock.patch.object(qeapp, '_remove_file', lambda path: None):
            qeapp._save_chunks_to_downloads(NAMES[2], CHUNKS)
        self.assertEqual(len(self.store.private('unfinished')), 1)
        qeapp._drop_unfinished_downloads()
        self.assertEqual((self.store.visible(), self.store.private('unfinished')), ({NAMES[2]: WHOLE}, []))

    def test_android_is_asked_about_nothing_but_a_file_in_downloads(self):
        qeapp._drop_unfinished_downloads()  # no note was ever made
        directory = os.path.join(self.store.cache, 'shared', 'unfinished')
        os.makedirs(directory)
        qeapp._drop_unfinished_downloads()  # none is there
        for n, note in enumerate(('', Store.ROOT, Store.ROOT + '/', Store.ROOT + '/18/x', Store.ROOT + '/18?x=1', Store.ROOT + '/1٣',
                                  'content://media/external/images/media/18', 'content://com.evil/downloads/18')):
            with open(os.path.join(directory, str(n)), 'w', encoding='utf-8') as f:
                f.write(note)
        qeapp._drop_unfinished_downloads()
        self.assertEqual((self.store.events, os.listdir(directory)), ([], []))

    def controller(self):
        fake = SimpleNamespace(logger=mock.Mock())
        fake._on_state_for_shared_files = lambda state: qeapp.QEAppController._on_state_for_shared_files(fake, state)
        return fake

    def start(self, sdk=34):
        followed, fake = [], self.controller()
        with mock.patch.object(qeapp, 'systemSdkVersion', sdk), \
                mock.patch.object(qeapp, 'follow_application_state', followed.append):
            qeapp.QEAppController._start_shared_files(fake)
        return followed, fake

    def test_the_start_cleans_up_and_each_return_sweeps(self):
        self.killed_at('r')
        self.old_copy(DAY + 60, 1)
        self.old_copy(DAY - 60, 2)
        (on_state,), _ = self.start()
        self.assertEqual((self.store.hidden(), list(self.copies())), ([], ['2.txt']))
        later = time.time() + 120
        with mock.patch.object(qeapp.time, 'time', lambda: later):
            for state in (Qt.ApplicationState.ApplicationInactive, Qt.ApplicationState.ApplicationSuspended):
                on_state(state)
                self.assertEqual(list(self.copies()), ['2.txt'])
            on_state(Qt.ApplicationState.ApplicationActive)
        self.assertEqual(self.copies(), {})

    def test_a_return_while_a_file_is_written_leaves_it(self):
        """pending is what the thread of a log writes right now too: only a start may take it for a leftover"""
        (on_state,), _ = self.start()

        def each(parts):
            for part in parts:
                on_state(Qt.ApplicationState.ApplicationActive)
                yield part
        qeapp._save_chunks_to_downloads(NAMES[1], CHUNKS, each)
        self.assertEqual((self.store.visible(), self.copies()), ({NAMES[1]: WHOLE},) * 2)

    def test_nothing_of_it_stops_the_start(self):
        self.killed_at('w')
        self.store.fails['delete'] = RuntimeError('boom')
        copies = os.path.join(self.store.cache, 'shared', 'copies')
        os.makedirs(copies, exist_ok=True)
        os.chmod(copies, 0)
        self.addCleanup(os.chmod, copies, stat.S_IRWXU)
        followed, _ = self.start()
        self.assertEqual((len(followed), self.logged.exception.call_count, len(self.store.private('unfinished'))), (1, 2, 1))
        self.store.fails.clear()  # the note has stayed: the next start asks again
        qeapp._drop_unfinished_downloads()
        self.assertEqual((self.store.hidden(), self.store.private('unfinished')), ([], []))

    def test_below_android_10_nothing_is_looked_at(self):
        self.killed_at('w')
        followed, _ = self.start(sdk=28)
        self.assertEqual((followed, self.store.events, len(self.store.private('unfinished'))), ([], [], 1))


class Intent:
    ACTION_SEND, EXTRA_STREAM, FLAG_GRANT_READ_URI_PERMISSION = 'SEND', 'stream', 1

    def __init__(self):
        self.said = {'flags': 0}

    def setAction(self, v): self.said['action'] = v
    def setType(self, v): self.said['type'] = v
    def putExtra(self, k, v): self.said[k] = v.text
    def setClipData(self, v): self.said['clip'] = v
    def addFlags(self, v): self.said['flags'] |= v

    @staticmethod
    def createChooser(intent, title):
        """takes the ClipData and the flags of the intent as it is now"""
        it = Intent()
        it.said.update(action='CHOOSER', title=title, inner=intent, clip=intent.said.get('clip'), flags=intent.said['flags'])
        return it


class Shares(SharedFiles):

    def setUp(self):
        super().setUp()
        for name, value in (('jIntent', Intent), ('jString', str), ('cast', lambda _cls, v: v)):
            patch = mock.patch.object(qeapp, name, value, create=True)
            patch.start()
            self.addCleanup(patch.stop)

    def assertSharesTheCopy(self, name, title):
        (chooser,) = self.intents
        (path,) = self.store.private('copies')
        token = os.path.basename(os.path.dirname(path))
        address = f'content://app.platurum.test.electrum.sharedfile/{token}/{name}'
        inner = chooser.said.pop('inner').said
        self.assertEqual(inner, {'action': 'SEND', 'type': 'text/plain', 'stream': address, 'clip': ('clip', None, address),
                                 'flags': 1})
        self.assertEqual(chooser.said, {'action': 'CHOOSER', 'title': title, 'clip': ('clip', None, address), 'flags': 1})


class TestTheShareOfALog(Shares):

    def test_the_address_of_the_copy_is_granted(self):
        saved = qeapp._save_chunks_to_downloads(NAMES[1], CHUNKS)
        qeapp._share_file(saved, 'Share full log file')
        self.assertSharesTheCopy(NAMES[1], 'Share full log file')


class TestTheShareOfTheChannelBackup(Shares):

    def share(self, sdk=34, **more):
        toasts, plain, self.told = [], [], []
        fake = SimpleNamespace(
            share_text=lambda: 'the package', package=lambda: SimpleNamespace(ids=frozenset({b'\x01' * 32})),
            share_file_name=lambda: NAMES[2], record_shared=lambda ids: self.told.append('recorded'),
            shareRequested=SimpleNamespace(emit=lambda: None), _share_pending=None, _follows_state=True, _on_app_state=None)
        controller = SimpleNamespace(userNotify=SimpleNamespace(emit=lambda _wallet, message: toasts.append(message)),
                                     doShare=lambda text, title: plain.append((text, title)))
        with mock.patch.object(platform, 'is_android', lambda: True), mock.patch.object(qeapp, 'systemSdkVersion', sdk), \
                mock.patch.object(qeapp.QEAppController, 'instance', controller):
            QEChannelBackup.share(fake, **more)
        return fake, toasts, plain

    def on_return(self):
        self.told.append('asked')

    def test_the_copy_of_the_package_is_shared(self):
        for more in ({}, {'on_return': self.on_return}):
            with self.subTest(more=list(more)):
                self.setUp()
                fake, toasts, plain = self.share(**more)
                self.assertSharesTheCopy(NAMES[2], 'Share the backup')
                self.assertEqual((self.store.visible(), self.copies()), ({NAMES[2]: b'the package'},) * 2)
                # as before: what follows waits for the return to the app
                self.assertEqual((toasts, plain, self.told, fake._share_pending), ([], [], [], {b'\x01' * 32}))

    def test_without_a_copy_the_person_is_told_where_the_file_is(self):
        for more, told in (({}, []), ({'on_return': self.on_return}, ['asked'])):
            with self.subTest(more=list(more)):
                self.setUp()
                self.store.fails['r'] = OSError('no room')
                fake, toasts, plain = self.share(**more)
                self.assertEqual((self.intents, self.store.visible()), ([], {NAMES[2]: b'the package'}))
                self.assertEqual((toasts, plain, self.told, fake._share_pending),
                                 (['Saved to Downloads: ' + NAMES[2]], [], told, None))

    def test_a_file_that_cannot_be_saved_says_nothing_and_asks_nothing(self):
        self.store.fails['w'] = OSError('no room')
        fake, toasts, _ = self.share(on_return=self.on_return)
        self.assertEqual((self.intents, toasts, self.told, fake._share_pending), ([], [], [], None))
        self.assertNothingIsLeft()

    def test_below_android_10_it_is_shared_as_text(self):
        _, toasts, plain = self.share(sdk=28)
        self.assertEqual((plain, self.intents, toasts, self.store.events), ([('the package', 'Share the backup')], [], [], []))
