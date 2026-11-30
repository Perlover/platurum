"""Platurum, track state-restore (BR-270 part 1), plan v4 D8 = Б4 and D10: the restore page keeps the read permission of
the file the person picked (read only) and notes it as a restore source; the re-read provider reads every restore
source and every file place of the wallet's backup store, only reading. Real objects: the page (QEChannelBackupRestore),
the wallet's backup (QEChannelBackup) over plain documents in a temporary directory, the core's LNWallet. The expected
values are the paths and flags the cell itself made.
"""
import os
import types

from electrum.gui.qml import qesaf
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml.qechannelbackup import QEChannelBackup

from .test_qml_channel_backup_restore import _Case
from .qt_util import delete_qobject


class _Recording(qesaf.PlainDocuments):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.persist_calls = []
        self.reads = []

    def persist(self, uri, *, write=True):
        self.persist_calls.append((uri, write))
        super().persist(uri, write=write)

    def read(self, uri, max_bytes):
        self.reads.append(uri)
        return super().read(uri, max_bytes)


class TestTheRestoreSource(_Case):

    def backup_with(self, lw, docs):
        b = QEChannelBackup(lw.wallet, documents=docs, daemon_lookup=lambda: None, start=False)
        self.objects.append(b)
        self.addCleanup(delete_qobject, b)
        return b

    async def test_the_picked_file_is_kept_read_only(self):
        old, _chans, text = self.old_phone(channels=1, seq=7)
        path = self.file('a-backup.txt', (text + '\n').encode())
        lw = self.phone()
        docs = _Recording(self.dir)
        r = self.restore(lw, self.backup_with(lw, docs))
        docs.next_open = lambda: qesaf.PlainDocuments.uri_for(path)
        r.pickFile()
        self.assertTrue(await self.until(lambda: r.phase == 'found'))
        uri = qesaf.PlainDocuments.uri_for(path)
        self.assertEqual([(uri, False)], docs.persist_calls)
        self.assertEqual({uri: 'a-backup.txt'}, {k: v['name'] for k, v in lw.saved_state_sources().items()})

    async def test_a_file_that_brought_nothing_is_not_a_source(self):
        path = self.file('notes.txt', b'not a backup at all\n')
        lw = self.phone()
        docs = _Recording(self.dir)
        r = self.restore(lw, self.backup_with(lw, docs))
        docs.next_open = lambda: qesaf.PlainDocuments.uri_for(path)
        r.pickFile()
        self.assertTrue(await self.until(lambda: not r.busy and bool(r.sourceError)))
        self.assertEqual(([(qesaf.PlainDocuments.uri_for(path), False)], {}), (docs.persist_calls, lw.saved_state_sources()))

    async def test_the_provider_reads_sources_and_file_places(self):
        old, _chans, text = self.old_phone(channels=1, seq=7)
        src = self.file('source.txt', (text + '\n').encode())
        place = self.file('place.txt', (text + '\n').encode())
        gone = os.path.join(self.dir, 'gone.txt')
        lw = self.phone()
        docs = _Recording(self.dir)
        backup = self.backup_with(lw, docs)
        lw.note_saved_state_source(qesaf.PlainDocuments.uri_for(src), 'source.txt')
        lw.note_saved_state_source(qesaf.PlainDocuments.uri_for(gone), 'gone.txt')
        self.add_place(lw, place)
        provide = crm.saved_state_provider(types.SimpleNamespace(wallet=lw.wallet, channelBackup=backup))
        got = {os.path.basename(qesaf.PlainDocuments.path_of(x.key)): (x.ok, x.is_place, x.source.kind if x.source else None)
               for x in provide()}
        self.assertEqual({'source.txt': (True, False, 'records'), 'gone.txt': (False, False, None),
                          'place.txt': (True, True, 'records')}, got)
        self.assertEqual([], docs.persist_calls)  # only read
