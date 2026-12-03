"""Platurum, track cloud-seam (BR-260 slice 1), plan v1 + edits E1-E4, N1-N7 of its check: a cloud place (`drive:<id>`) is
served by the writer, the judge, the open gate, the re-read before «close it yourself» and the restore source reader exactly as
a file place, its I/O routed by the URI (qesaf.get_documents()) to the cloud of qecloud; with no cloud (NoCloud) it calls
nothing and is a place whose access is lost.

Behaviour, real objects: QEChannelBackup / QEChannelGate / QEChannelBackupRestore and the core's LNWallet of the suite (the
harnesses of tests/qml/test_qml_channel_backup_writer.py and test_qml_channel_backup_restore.py), file places as plain files,
the cloud as qecloud.PlainCloud (a local directory), every one of them reached through the real router of
qesaf.get_documents() over a recording base. Waits are hang guards; the assertions read the files, the store, the provider's
logs and the objects' views. Expected values are typed from the brief and the plan (error codes, routes, thread names) and
from design v2 (states, English texts).

- K1 acceptance 1: a cloud place and a file place written in one round, the same bytes, «Written …» in Settings; a store with
  only a cloud place reads «Channel backup written».
- K2 acceptance 1, the judge: a cloud file holding the package of another node of the same words → other_node, untouched.
- K3 acceptance 1, the failures: no_access / gone / io of the cloud → the place error of that name; io is retried.
- K4 acceptance 1, the gate: an own opening waits for the cloud write, then goes; a cloud without access → «Backup not saved».
- K5 acceptance 1, the re-read provider reads the cloud place as a place; a failing cloud → not read.
- K6 acceptance 1, the restore source reader: a cloud file found → the channels, the source kept under its cloud URI.
- K7 acceptance 2, NoCloud: no socket call, the file written, the cloud place no_access, the round answers for both, state 4,
  the core's re-read refuses (`unread`), an opening with only the cloud place waits.
- K8 the router (D2, E1, E2, N1): content and file URIs reach the base unchanged, drive the cloud, any other scheme nobody;
  release and thread_done never raise; the Android stand-ins of the writer cells through get_documents() (E1).
- K9 the threads (D5): every cloud read or write of a round ran on a writer thread that called the cloud's thread_done.
- K10 the round's end and the channel page: the event of an incoming channel says «saved» and the page's first line names the
  cloud place.
- K11 the provider part (D1, N2): find-or-create by name, the list, connect's codes; NoCloud calls nothing.
- E3 a cloud installed after the backup object was made serves its places from then on.
- Two cells read product source as text and are labelled `linter`: test_linter_no_vendor_code (acceptance 4) and
  test_linter_no_place_kind_read (E4).
"""
import asyncio
import os
import re
import socket
import tempfile
import threading
import types
from unittest import mock

from electrum import util
from electrum.lnchannel import ChannelState
from electrum.util import register_callback, unregister_callback

from electrum.gui.qml import qesaf
from electrum.gui.qml import qecloud
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml.qechannelbackup import QEChannelBackup, update_store, PlaceResult
from electrum.gui.qml.qechannelgate import QEChannelGate, ChannelOpeningCancelled

from ..channel_backup_helpers import wallet_from_bip39
from .qt_util import delete_qobject
from .test_qml_channel_backup_writer import _Case as _WriterCase, sha
from .test_qml_channel_backup_restore import _Case as _RestoreCase

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# typed from design v2 (EN)
T_WRITTEN = 'Channel backup written'
T_ONE_NOT_REACHABLE = 'One of the places is not reachable'


class SpyBase(qesaf.PlainDocuments):
    """the base of the router (the file places' documents), recording every call with its URI"""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.calls = []
        self.done = []

    def create(self, suggested_name, mime, on_result):
        self.calls.append(('create', suggested_name))
        super().create(suggested_name, mime, on_result)

    def open(self, mimes, on_result, *, writable=False):
        self.calls.append(('open', writable))
        super().open(mimes, on_result, writable=writable)

    def persist(self, uri, *, write=True):
        self.calls.append(('persist', uri, write))
        super().persist(uri, write=write)

    def release(self, uri):
        self.calls.append(('release', uri))
        super().release(uri)

    def describe(self, uri):
        self.calls.append(('describe', uri))
        return super().describe(uri)

    def read(self, uri, max_bytes):
        self.calls.append(('read', uri))
        return super().read(uri, max_bytes)

    def write_truncate(self, uri, data):
        self.calls.append(('write_truncate', uri))
        super().write_truncate(uri, data)

    def thread_done(self):
        self.done.append(threading.current_thread().name)

    def drive_calls(self):
        return [c for c in self.calls if len(c) > 1 and isinstance(c[1], str) and c[1].startswith('drive:')]


class TrailCloud(qecloud.PlainCloud):
    """PlainCloud appending 'write:cloud' to a shared trail after each write it accepted"""

    def __init__(self, *a, trail=None, **kw):
        super().__init__(*a, **kw)
        self.trail = trail if trail is not None else []

    def write_truncate(self, uri, data):
        super().write_truncate(uri, data)
        self.trail.append('write:cloud')


class _Seam:
    """the router's set-up of every cell; reset in cleanup"""

    def seam(self, cloud=None, base_dir=None):
        self.addCleanup(qesaf.set_documents, None)
        self.addCleanup(qecloud.set_cloud, None)
        self.base = SpyBase(base_dir or self.dir)
        qesaf.set_documents(self.base)
        qecloud.set_cloud(cloud)
        return qesaf.get_documents()

    def new_cloud(self, cls=qecloud.PlainCloud, **kw):
        return cls(tempfile.mkdtemp(prefix='cloud-', dir=self.unittest_base_path), **kw)

    def add_cloud_place(self, lw, uri, *, pid='d1', name='cloud.txt'):
        def fn(st):
            st['places'].append(dict(cbm.PLACE_DEFAULTS, id=pid, kind='drive', uri=uri, name=name,
                                     provider='Plain cloud', local=False, synced=None))
        update_store(lw.wallet.db, fn)

    @staticmethod
    def cloud_bytes(cloud, uri) -> bytes:
        with open(cloud.path_of(uri), 'rb') as f:
            return f.read()


class TestTheCloudPlace(_Seam, _WriterCase):

    async def written_and_verified(self, lw, b, *pids):
        await self.until(lambda: all(self.place(lw, pid)['written_hash'] is not None for pid in pids)
                         and set(pids) <= set(b._verified))

    async def test_k1_a_cloud_place_is_written_as_a_file_place(self):
        lw = self.alice()
        own, _t = self.pair(lw, own=True)
        path = self.file('file.txt')
        self.add_place(lw, path, pid='f1')
        cloud = self.new_cloud()
        uri = cloud.put('cloud.txt')
        self.add_cloud_place(lw, uri)
        b = self.make(lw, self.seam(cloud))
        await self.written_and_verified(lw, b, 'f1', 'd1')
        with open(path, 'rb') as f:
            file_bytes = f.read()
        self.assertEqual(file_bytes, self.cloud_bytes(cloud, uri))
        pkg = self.records_in(lw, cloud.path_of(uri))
        self.assertEqual(1, len(pkg.records))
        d1 = self.place(lw, 'd1')
        self.assertEqual(([own.channel_id.hex()], None), (d1['written_ids'], d1['error']))
        row = next(r for r in b.places if r['id'] == 'd1')
        self.assertEqual(('cloud.txt', True), (row['name'], row['status'].startswith('Written ')))
        self.assertEqual([], self.base.drive_calls())
        # K9 (D5): the threads of the cloud's reads and writes
        io = [(m, t) for m, u, t in cloud.log if m in ('read', 'write_truncate')]
        self.assertEqual({'read', 'write_truncate'}, {m for m, _t in io})
        self.assertEqual(set(), {t for _m, t in io if not t.startswith('channel-backup-io-d1')})
        self.assertEqual(set(), {t for _m, t in io} - set(cloud.done_threads))

    async def test_k1_only_a_cloud_place_reads_written(self):
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.new_cloud()
        self.add_cloud_place(lw, cloud.put('cloud.txt'))
        b = self.make(lw, self.seam(cloud))
        await self.written_and_verified(lw, b, 'd1')
        view = b.state_view()
        self.assertEqual((8, T_WRITTEN), (view.number, view.title))

    async def test_k2_another_node_of_the_same_words_stops_it(self):
        b1 = wallet_from_bip39(self)
        self.pair(b1, own=True, seed=b'\x09' * 32)
        records = [r for _c, r in b1.wallet_channel_backup_records()]
        text = b1.export_channel_backup_records(records, seq=1, node=b1.node_keypair.pubkey)
        cloud = self.new_cloud()
        uri = cloud.put('cloud.txt', (text + '\n').encode())
        before = self.cloud_bytes(cloud, uri)
        b2 = wallet_from_bip39(self)
        self.assertNotEqual(b1.node_keypair.pubkey, b2.node_keypair.pubkey)
        self.pair(b2, own=True, seed=b'\x0a' * 32)
        self.add_cloud_place(b2, uri)
        self.make(b2, self.seam(cloud))
        await self.until(lambda: self.place(b2, 'd1')['error'] is not None)
        self.assertEqual(('other_node', before), (self.place(b2, 'd1')['error'], self.cloud_bytes(cloud, uri)))

    async def test_k3_the_failures_of_the_cloud(self):
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.new_cloud()
        self.add_cloud_place(lw, cloud.put('cloud.txt'))
        b = self.make(lw, self.seam(cloud))
        await self.written_and_verified(lw, b, 'd1')
        got = {}
        for mode in ('no_access', 'gone', 'io'):
            cloud.fail = mode
            res = await asyncio.wait_for(asyncio.wrap_future(b.request_write(['d1']).done), 10)
            got[mode] = (res['d1'], self.place(lw, 'd1')['error'])
        self.assertEqual({'no_access': (PlaceResult(False, 'no_access'), 'no_access'),
                          'gone': (PlaceResult(False, 'gone'), 'gone'),
                          'io': (PlaceResult(False, 'io'), 'io')}, got)
        self.assertIn('d1', b._retry)  # a temporary error is retried
        self.assertEqual([], self.base.drive_calls())

    async def test_k5_the_re_read_provider_reads_the_cloud_place(self):
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file('file.txt')
        self.add_place(lw, path, pid='f1')
        cloud = self.new_cloud()
        uri = cloud.put('cloud.txt')
        self.add_cloud_place(lw, uri)
        b = self.make(lw, self.seam(cloud))
        await self.written_and_verified(lw, b, 'f1', 'd1')
        provide = crm.saved_state_provider(types.SimpleNamespace(wallet=lw.wallet, channelBackup=b))
        file_uri = qesaf.PlainDocuments.uri_for(path)

        def got():
            return {x.key: (x.ok, x.is_place, x.source.kind if x.source else None) for x in provide()}
        self.assertEqual({file_uri: (True, True, 'records'), uri: (True, True, 'records')}, got())
        cloud.fail = 'no_access'
        self.assertEqual({file_uri: (True, True, 'records'), uri: (False, True, None)}, got())

    async def test_k10_the_round_end_and_the_channel_page(self):
        events = []

        def on_incoming(wallet, cid, saved):
            events.append((cid, saved))
        register_callback(on_incoming, ['channel_backup_incoming'])
        self.addCleanup(unregister_callback, on_incoming)
        lw = self.alice()
        own, _t = self.pair(lw, own=True)
        cloud = self.new_cloud()
        self.add_cloud_place(lw, cloud.put('cloud.txt'))
        b = self.make(lw, self.seam(cloud))
        await self.written_and_verified(lw, b, 'd1')
        first = b.detailsFor(own.channel_id.hex()).split('\n')[0]
        # BR-260 (track cloud-place, plan v2 D2): a place in the cloud is named «Google Drive», not by its hidden file
        self.assertEqual((True, first), (first.startswith('In the channel backup · Google Drive, '), first))
        inc, _p = self.pair(lw, own=False, seed=b'\x08' * 32)
        util.trigger_callback('channel', lw.wallet, inc)
        await self.until(lambda: events)
        self.assertEqual([(inc.channel_id, True)], events)

    async def test_e3_a_cloud_installed_later_serves_the_place(self):
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.new_cloud()
        uri = cloud.put('cloud.txt')
        self.add_cloud_place(lw, uri)
        b = self.make(lw, self.seam(None))  # the router is made under NoCloud
        await self.until(lambda: self.place(lw, 'd1')['error'] is not None)
        self.assertEqual('no_access', self.place(lw, 'd1')['error'])
        qecloud.set_cloud(cloud)
        res = await asyncio.wait_for(asyncio.wrap_future(b.request_write(['d1']).done), 10)
        self.assertEqual((True, None), (res['d1'].ok, self.place(lw, 'd1')['error']))
        self.assertEqual(1, len(self.records_in(lw, cloud.path_of(uri)).records))


class TestNoCloud(_Seam, _WriterCase):

    async def test_k7_no_cloud_calls_nothing_and_breaks_nothing(self):
        sockets = []
        real_connect, real_create, real_gai = socket.socket.connect, socket.create_connection, socket.getaddrinfo

        def connect(sock, *a, **kw):
            sockets.append(('connect', a))
            return real_connect(sock, *a, **kw)

        def create_connection(*a, **kw):
            sockets.append(('create_connection', a))
            return real_create(*a, **kw)

        def getaddrinfo(*a, **kw):
            sockets.append(('getaddrinfo', a))
            return real_gai(*a, **kw)
        lw = self.alice()
        own, _t = self.pair(lw, own=True)
        path = self.file('file.txt')
        self.add_place(lw, path, pid='f1')
        self.add_cloud_place(lw, 'drive:0123abcd')
        with mock.patch.object(socket.socket, 'connect', connect), \
                mock.patch.object(socket, 'create_connection', create_connection), \
                mock.patch.object(socket, 'getaddrinfo', getaddrinfo):
            b = self.make(lw, self.seam(None))
            res = await asyncio.wait_for(asyncio.wrap_future(b.request_write(None).done), 10)
            await self.until(lambda: 'f1' in b._verified)
            provide = crm.saved_state_provider(types.SimpleNamespace(wallet=lw.wallet, channelBackup=b))
            lw.set_saved_state_reread(provide)
            self.addCleanup(lw.set_saved_state_reread, None)
            refusal = await lw._ss_reread(own.channel_id)
        self.assertEqual({'f1': (True, None), 'd1': (False, 'no_access')},
                         {pid: (r.ok, r.error) for pid, r in res.items()})
        self.assertEqual((None, 'no_access'), (self.place(lw, 'f1')['error'], self.place(lw, 'd1')['error']))
        view = b.state_view()
        self.assertEqual((4, T_ONE_NOT_REACHABLE), (view.number, view.title))
        self.assertEqual('unread', refusal)
        self.assertEqual([], sockets)
        self.assertEqual([], self.base.drive_calls())  # N1: NoCloud, not the base, answered
        self.assertEqual(False, qecloud.get_cloud().present)


class TestTheGate(_Seam, _WriterCase):
    """the real QEChannelGate over the real QEChannelBackup through the router; the core's end of a held opening is a recorder
    (as in TestTheOpenGate of the writer cells)"""

    def recorder(self, lw, trail):
        async def finish(c, *, send, mark_sent=None):
            if send:
                if mark_sent is not None:
                    mark_sent()
                trail.append('broadcast')
                return True
            trail.append('cancel')
            return True
        lw.finish_held_opening = finish

    async def opening(self, lw, cloud_or_none, uri):
        trail = []
        self.add_cloud_place(lw, uri)
        if cloud_or_none is not None:
            cloud_or_none.trail = trail
        b = self.make(lw, self.seam(cloud_or_none))
        await self.until(lambda: b.rounds_run >= 1 and b._first_round_done)
        g = QEChannelGate(lw.wallet, b)
        g.gate_wait = 2.0
        self.addCleanup(g.stop)
        chan, _t = self.pair(lw, own=True)
        chan.set_state(ChannelState.OPENING, force=True)
        self.recorder(lw, trail)
        g.begin(chan)

        async def run():
            try:
                await g.hold(chan, None)
            finally:
                g.end(chan)
        return chan, b, g, trail, asyncio.ensure_future(run())

    async def test_k4_an_opening_waits_for_the_cloud_write(self):
        lw = self.alice()
        cloud = self.new_cloud(TrailCloud)
        chan, b, g, trail, task = await self.opening(lw, cloud, cloud.put('cloud.txt'))
        await asyncio.wait_for(task, 10)
        ends = [x for x in trail if x in ('write:cloud', 'broadcast')]
        self.assertEqual(['write:cloud', 'broadcast'], [x for i, x in enumerate(ends) if x not in ends[:i]])
        self.assertEqual(1, trail.count('broadcast'))
        self.assertEqual([chan.channel_id.hex()], self.place(lw, 'd1')['written_ids'])

    async def test_k4_a_cloud_without_access_holds_the_opening(self):
        lw = self.alice()
        cloud = self.new_cloud(TrailCloud)
        uri = cloud.put('cloud.txt')
        chan, b, g, trail, task = await self.opening(lw, cloud, uri)
        cloud.fail = 'no_access'
        await self.until(lambda: g.live_view()['state'] == 'backup_failed' or task.done())
        self.assertEqual(('backup_failed', []), (g.live_view()['state'], [x for x in trail if x != 'write:cloud']))
        g.act('cancel', '')
        with self.assertRaises(ChannelOpeningCancelled):
            await asyncio.wait_for(task, 10)
        self.assertEqual(['cancel'], [x for x in trail if x != 'write:cloud'])

    async def test_k7_no_cloud_an_opening_with_only_the_cloud_place_waits(self):
        lw = self.alice()
        chan, b, g, trail, task = await self.opening(lw, None, 'drive:0123abcd')
        await self.until(lambda: g.live_view()['state'] == 'backup_failed' or task.done())
        self.assertEqual(('backup_failed', []), (g.live_view()['state'], trail))
        # BR-346 (brief light-fdroid-texts, fix round 1): the build without Drive says so; with a cloud: test_qml_cloud_place p8
        self.assertEqual('This version of the app has no Google Drive. Save the backup to a file.', g.live_view()['lines'][1])
        g.act('cancel', '')
        with self.assertRaises(ChannelOpeningCancelled):
            await asyncio.wait_for(task, 10)
        self.assertEqual(['cancel'], trail)


class TestTheRestoreReader(_Seam, _RestoreCase):

    async def test_k6_a_cloud_file_is_a_restore_source(self):
        old, chans, text = self.old_phone(channels=2, seq=7)
        cloud = self.new_cloud()
        uri = cloud.put('old-phone.txt', (text + '\n').encode())
        lw = self.phone()
        docs = self.seam(cloud)
        backup = QEChannelBackup(lw.wallet, documents=docs, daemon_lookup=lambda: None, start=False)
        self.objects.append(backup)
        self.addCleanup(delete_qobject, backup)
        r = self.restore(lw, backup)
        r._read_document(uri, legacy=False, source=True)
        self.assertTrue(await self.until(lambda: r.phase == 'found'))
        self.assertEqual({uri: 'old-phone.txt'}, {k: v['name'] for k, v in lw.saved_state_sources().items()})
        self.assertEqual({c.channel_id for c in chans}, set(lw.channel_backups))
        self.assertEqual([], self.base.drive_calls())


class TestTheRouter(_Seam, _WriterCase):
    """D2 + E1, E2, N1: who gets each call"""

    CONTENT = ('content://com.android.externalstorage.documents/document/primary%3Abackup.txt',
               'content://com.android.providers.downloads.documents/document/msf%3A42',
               'content://org.example.cloud.documents/document/acc%3D1%3Bdoc%3Dencoded%3Dabc')

    class Base(SpyBase):
        """a base that answers for any URI (the Android provider's place in a cell)"""

        def describe(self, uri):
            self.calls.append(('describe', uri))
            return qesaf.DocumentInfo(name='n', provider='p', local=False)

        def read(self, uri, max_bytes):
            self.calls.append(('read', uri))
            return b'data'

        def write_truncate(self, uri, data):
            self.calls.append(('write_truncate', uri))

    def all_calls(self, docs, uri):
        docs.read(uri, 10)
        docs.write_truncate(uri, b'x')
        docs.describe(uri)
        docs.persist(uri, write=False)
        docs.persist(uri, write=True)
        docs.release(uri)

    @staticmethod
    def expected(uri):
        return [('read', uri), ('write_truncate', uri), ('describe', uri), ('persist', uri, False),
                ('persist', uri, True), ('release', uri)]

    async def test_k8_content_and_file_uris_reach_the_base_unchanged(self):
        cloud = self.new_cloud()
        docs = self.seam(cloud)
        base = self.Base(self.dir)
        qesaf.set_documents(base)
        docs = qesaf.get_documents()
        uris = list(self.CONTENT) + ['Content://com.android.externalstorage.documents/document/primary%3AUP.txt',
                                     'file:///tmp/x.txt']
        for uri in uris:
            self.all_calls(docs, uri)
        self.assertEqual([c for uri in uris for c in self.expected(uri)], base.calls)
        self.assertEqual([], cloud.log)
        got = []
        docs.create('n.txt', 'text/plain', got.append)
        docs.open(['*/*'], got.append, writable=True)
        self.assertEqual([('create', 'n.txt'), ('open', True)], base.calls[-2:])

    async def test_k8_drive_uris_reach_the_cloud_only(self):
        for cloud in (self.new_cloud(), None):
            docs = self.seam(cloud)
            uri = cloud.put('c.txt', b'abc') if cloud is not None else 'drive:0123abcd'
            if cloud is not None:
                docs.write_truncate(uri, b'xyz')
                self.assertEqual((b'xyz', 'c.txt'), (docs.read(uri, 10), docs.describe(uri).name))
                self.assertEqual([('write_truncate', uri), ('read', uri)], [(m, u) for m, u, _t in cloud.log])
            else:
                for call in (lambda: docs.read(uri, 10), lambda: docs.write_truncate(uri, b'x'),
                             lambda: docs.describe(uri)):
                    with self.assertRaises(qesaf.DocumentNoAccess):
                        call()
            self.assertEqual((None, None), (docs.persist(uri), docs.release(uri)))
            self.assertEqual([], self.base.calls)  # N1: never the base

    async def test_k8_other_schemes_reach_nobody_and_release_never_raises(self):
        cloud = self.new_cloud()
        docs = self.seam(cloud)
        for uri in ('webdav:x', '', 'x', 'http://example.org/a'):
            for call in (lambda: docs.read(uri, 10), lambda: docs.write_truncate(uri, b'x'), lambda: docs.describe(uri),
                         lambda: docs.persist(uri)):
                with self.assertRaises(qesaf.DocumentNoAccess):
                    call()
            self.assertIsNone(docs.release(uri))
        self.assertIsNone(docs.release(None))
        self.assertEqual(([], []), (self.base.calls, cloud.log))

    async def test_k8_release_and_thread_done_never_raise(self):
        class Raising(qecloud.PlainCloud):
            def release(self, uri):
                raise RuntimeError('release')

            def thread_done(self):
                raise RuntimeError('thread_done')
        cloud = Raising(tempfile.mkdtemp(prefix='cloud-', dir=self.unittest_base_path))
        docs = self.seam(cloud)
        self.assertEqual((None, None), (docs.release('drive:abc'), docs.thread_done()))
        self.assertEqual([threading.current_thread().name], self.base.done)  # the base still got its thread_done

    async def test_k8_thread_done_reaches_both(self):
        cloud = self.new_cloud()
        docs = self.seam(cloud)
        t = threading.Thread(target=docs.thread_done, name='a-worker')
        t.start()
        t.join(5)
        self.assertEqual((['a-worker'], ['a-worker']), (self.base.done, cloud.done_threads))

    async def test_k8_the_android_stand_ins_through_get_documents(self):  # E1 (2)
        calls = []
        path = self.file('a.txt', b'held')

        class Intent:
            FLAG_GRANT_READ_URI_PERMISSION, FLAG_GRANT_WRITE_URI_PERMISSION, FLAG_GRANT_PERSISTABLE_URI_PERMISSION = 1, 2, 64

        class Pfd:
            def __init__(self, fd):
                self.fd = fd

            def getFd(self):
                return self.fd

            def close(self):
                os.close(self.fd)

        class Resolver:
            def takePersistableUriPermission(self, uri, flags): calls.append(('take', uri, flags))
            def releasePersistableUriPermission(self, uri, flags): calls.append(('release', uri, flags))
            def openFileDescriptor(self, uri, mode):
                calls.append(('open', uri, mode))
                return Pfd(os.open(path, os.O_RDONLY) if mode == 'r' else os.open(path, os.O_WRONLY | os.O_TRUNC))

        activity = types.SimpleNamespace(getContentResolver=lambda: Resolver())
        android = qesaf.AndroidDocuments.__new__(qesaf.AndroidDocuments)
        android._activity, android._Intent, android._String = activity, Intent, str
        android._Uri = types.SimpleNamespace(parse=lambda s: s)
        android._bridge, android._pending, android._bound, android._lock = None, {}, True, threading.Lock()
        self.addCleanup(qesaf.set_documents, None)
        self.addCleanup(qecloud.set_cloud, None)
        qesaf.set_documents(android)
        docs = qesaf.get_documents()
        self.assertIsInstance(docs, qesaf.RoutedDocuments)
        uri = self.CONTENT[0]
        docs.persist(uri, write=False)
        docs.persist(uri)
        held = docs.read(uri, 100)
        docs.write_truncate(uri, b'new')
        docs.release(uri)
        self.assertEqual([('take', uri, 1), ('take', uri, 3), ('open', uri, 'r'), ('open', uri, 'wt'),
                          ('release', uri, 3)], calls)
        with open(path, 'rb') as f:
            self.assertEqual((b'held', b'new'), (held, f.read()))

    async def test_k8_set_documents_none_makes_a_new_router(self):
        first = self.seam(None)
        held_base = first.base
        qesaf.set_documents(None)
        second = qesaf.get_documents()
        self.assertEqual((False, True, False), (first is second, held_base is first.base, second.base is held_base))


class TestTheProvider(_Seam, _WriterCase):
    """D1, N2: the provider part of the interface"""

    async def test_k11_plain_cloud(self):
        cloud = self.new_cloud()
        a = cloud.ensure_file('a.txt')
        self.assertEqual(a, cloud.ensure_file('a.txt'))  # an existing name is taken, not made again
        b = cloud.ensure_file('b.txt')
        self.assertEqual(sorted([('a.txt', a), ('b.txt', b)]), sorted((n, u) for u, n in cloud.list_backups()))
        got = []
        cloud.consent = 'refused'
        cloud.connect(got.append)
        self.assertEqual((['refused'], True, True), (got, cloud.present, cloud.available()))
        self.assertEqual(('a.txt', 'Plain cloud', False), tuple(dataclass_values(cloud.describe(a))))
        cloud.fail = 'io'
        with self.assertRaises(qesaf.DocumentIOError):
            cloud.list_backups()

    async def test_k11_no_cloud(self):
        nc = qecloud.NoCloud()
        got = []
        nc.connect(got.append)
        self.assertEqual((['unavailable'], False, False), (got, nc.present, nc.available()))
        for call in (lambda: nc.ensure_file('a.txt'), nc.list_backups, lambda: nc.describe('drive:a'),
                     lambda: nc.read('drive:a', 10), lambda: nc.write_truncate('drive:a', b'x')):
            with self.assertRaises(qesaf.DocumentNoAccess):
                call()
        self.assertEqual((None, None, None, None), (nc.persist('drive:a'), nc.release('drive:a'), nc.forget(),
                                                    nc.thread_done()))
        # N2: no method of the documents interface is left to the interface's NotImplementedError
        names = ('create', 'open', 'persist', 'release', 'describe', 'read', 'write_truncate', 'thread_done')
        for cls in (qecloud.NoCloud, qecloud.PlainCloud):
            self.assertEqual([], [n for n in names if getattr(cls, n) is getattr(qesaf.Documents, n)], cls.__name__)


def dataclass_values(info):
    return (info.name, info.provider, info.local)


class TestTheLinters(_WriterCase):

    def sources(self, top, exts):
        for base, _dirs, names in os.walk(os.path.join(ROOT, top)):
            for n in names:
                if n.endswith(exts):
                    yield os.path.join(base, n)

    async def test_linter_no_vendor_code(self):
        """linter (acceptance 4): the common modules carry nothing of a cloud vendor's code — the pattern over
        electrum/**/*.py, *.qml, *.java (a directory of the build with a cloud, electrum/gui/qml/play/, is outside the scope)"""
        pattern = re.compile(r'com\.google|\bgms\b|googleapis|play-services|gui\.qml\.play|gui/qml/play')
        play = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'play') + os.sep
        files = [p for p in self.sources('electrum', ('.py', '.qml', '.java')) if not p.startswith(play)]
        hits = []
        for p in files:
            with open(p, encoding='utf-8', errors='replace') as f:
                for i, line in enumerate(f, 1):
                    if pattern.search(line):
                        hits.append(f'{os.path.relpath(p, ROOT)}:{i}')
        print(f'linter: {pattern.pattern} over {len(files)} files of electrum/ (py, qml, java)')
        self.assertTrue(any(p.endswith(os.path.join('qml', 'qecloud.py')) for p in files))
        self.assertEqual([], hits)

    async def test_linter_no_place_kind_read(self):
        """linter (E4): no code of the three modules of the backup reads a place's `kind` in this slice — cloud-place changes
        this expectation on purpose when its texts read it"""
        pattern = re.compile(r"""get\(\s*['"]kind['"]|\[\s*['"]kind['"]\s*\]""")
        hits = []
        for name in ('qechannelbackup.py', 'qechannelgate.py', 'qechannelrestore.py'):
            p = os.path.join(ROOT, 'electrum', 'gui', 'qml', name)
            with open(p, encoding='utf-8') as f:
                for i, line in enumerate(f, 1):
                    if pattern.search(line):
                        hits.append(f'{name}:{i}')
        print(f'linter: {pattern.pattern} over qechannelbackup.py, qechannelgate.py, qechannelrestore.py')
        self.assertEqual([], hits)
