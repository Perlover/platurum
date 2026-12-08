"""Platurum, BR-260 slice 2a (track cloud-place, plan v2 + notes V1, V4, V5, V6 of its re-check): the «Google Drive» place —
the sheet's and Settings' Drive row (addCloud), the open gate over a Drive place, «Find the backup in Google Drive» on the
restore page (findInCloud), the refusal texts of E5 — over the fake cloud qecloud.PlainCloud behind the REAL router
(qesaf.get_documents()), the REAL QEChannelBackup / QEChannelGate / QEChannelBackupRestore and a mock LN wallet.

Behaviour cells (the cell names carry the plan's numbers):
- P1 the properties a Drive row is shown by: PlainCloud present and available / without services / NoCloud.
- P2 the tick → consent → this wallet's file → the stored record: `kind` 'file', URI `drive:`, the name typed here from the
  key (HMAC-SHA256 of b'file name' + the node, 6 bytes, hex), the stored fields exactly PLACE_DEFAULTS' (typed list); a
  second wallet gets another name.
- P3 an existing file of the name is taken (the earliest made of two twins, E9); none: one file is made.
- P4 refused / io / unavailable / a failing ensure_file / a URI that is not the cloud's: no place, the row's line.
- P5 the threads: ensure_file on `channel-backup-cloud`, which reached the router's thread_done (the base AND the cloud, E1).
- P6 a consent that answers later: a cancelled and reopened sheet gets no place; a second tap is one consent; Settings'
  apply during ensure_file keeps the place; «Done» waits while the cloud is asked (E7, N4).
- P7 Settings: the untick keeps the file and the account's access; the lines of a Drive place; the switch line's rule.
- P8 the open gate over a Drive place made by the tick: the waiting line names it; no access / no answer hold the opening.
- P9 the find: every file of the folder, ONE import, sources, no place, the threads (E1 + the check's predicted break);
  P9b a file that does not read fails the find (E2); P9c a file of a newer version refuses it (E6); P9d a URI that is not
  the cloud's is never read (N2); an empty folder → «Try another account».
- P10 E5: the «Close now» and deadline texts of `unread`; `attempt_old` keeps its text.
- P11 no call of the cloud before a tap, whatever is opened.
- P12 the texts with the label (V6: the sheet's line of a Drive file this wallet cannot open).
- P14 E3: a lone Drive place is removed in Settings (the store side; the row side is P13).
- P13 (scene, a subprocess) the REAL ChannelBackupSheet.qml, ChannelBackupPage.qml and ChannelBackupRestorePage.qml on
  360 dp at the text size 150 %: the Drive rows first, their lines, NoCloud without them, a lone Drive place's row
  visible, no drawn text cut.
Expected texts are typed from the plan's strings table (§5) and design v1 §7, never read from the code.
No cell reads product source as text (no linter here).
"""
import asyncio
import hashlib
import hmac
import json
import os
import subprocess
import sys
import tempfile
import threading
import types
import unittest

from PyQt6.QtCore import QCoreApplication

from electrum.lnchannel import ChannelState

from electrum.gui.qml import qesaf
from electrum.gui.qml import qecloud
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml import qechanneldetails as cdm
from electrum.gui.qml.qechannelbackup import QEChannelBackup, load_store
from electrum.gui.qml.qechannelgate import QEChannelGate, ChannelOpeningCancelled

from ..channel_backup_helpers import wallet_from_bip39
from ..test_channel_backup_restore import by_hand, package_of, RECORD
from .qt_util import delete_qobject
from .test_qml_channel_backup_writer import _Case as _WriterCase
from .test_qml_channel_backup_restore import _Case as _RestoreCase
from .test_qml_cloud_seam import _Seam, TrailCloud

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# typed from plan v2 §5 (EN)
S_DRIVE = 'Google Drive'
S_REFUSED = 'Google Drive access was not given. Choose another place or try again.'
S_NOSERVICES = 'No Google services on this phone: choose a file.'
S_SECOND = 'Google Drive · hidden app folder'
S_ST_NOACCESS = 'No access: access to Google Drive was withdrawn'
S_ST_GONE = 'No access: the file in Google Drive was deleted'
S_CARD_NOACCESS = 'Google Drive: access to the account was withdrawn. New changes are only on this phone.'
S_CARD_GONE = 'Google Drive: the backup file was deleted from it. New changes are only on this phone.'
S_CARD_OFFLINE = 'Google Drive does not answer. New changes are only on this phone for now.'
S_GATE_NOACCESS = 'No access to Google Drive.'
S_GATE_OFFLINE = 'Google Drive does not answer.'
S_NODRIVE = 'There is no backup of this wallet in Google Drive.'
S_RESTORE_REFUSED = 'Google Drive access was not given. Try again, or open a backup file.'
T_NEWER = 'This backup was made by a newer version of the app. Update the app and open it again.'
S_UNREADABLE_DRIVE = 'Google Drive: this wallet cannot open the file, so it does not overwrite it by itself.'
E5A = ('A backup file did not answer in time or cannot be read now: it may be out of reach or slow (a file in a cloud). '
       'Check access to it and try again. A backup you no longer have can be removed: a file from the list on the restore '
       'page, a place in Settings → Channel backup.')
E5B = ("A backup file — one in the list on the restore page, or this wallet's own backup place — cannot be read now. Check "
       "access to it, or remove a backup you no longer have: a file from the list on the restore page, a place in "
       "Settings → Channel backup; the wallet tries again each time it is opened.")
T_ATTEMPT_OLD = ('A backup file did not answer in time: it may be out of reach or slow (a file in a cloud). Check access to '
                 'it and try again.')
# the fields of a stored place (design v2 §4.4 + BR-267), typed here: a Drive place adds none
PLACE_FIELDS = ['id', 'kind', 'uri', 'name', 'provider', 'local', 'synced', 'written_hash', 'written_seq', 'written_ts',
                'written_ids', 'verified_ts', 'rollbacks', 'checked_ts', 'error', 'error_ts', 'added_ts', 'written_state',
                'error_cid', 'error_node',
                'written_seqs', 'rollback_open', 'clean_writes']  # BR-470 (track backup-honest, plan v2 D1)
CLOUD_CALLS = {'connect', 'ensure_file', 'list_backups', 'read', 'write_truncate'}


def name_of(lw) -> str:
    """the wallet's file name, typed from plan v2 Р-Л of BR-259 (not by backup_file_stem)"""
    mac = hmac.new(lw._channel_backup_key(), b'file name' + bytes(lw.node_keypair.pubkey), hashlib.sha256).digest()
    return 'platurum-channels-' + mac[:6].hex() + '.txt'


class _Cloud(_Seam):

    def drive_rows(self, b):
        return [p for p in (b._draft or {}).get('places', []) if p['uri'].startswith('drive:')]

    async def tick(self, b, *, settle=True):
        """the person ticks «Google Drive» in the open draft; waits until the new place was read"""
        b.addCloud()
        if settle:
            await self.until(lambda: not b.cloudBusy and (b.cloudError or any(not p.get('checking')
                                                                                for p in self.drive_rows(b))))

    def raw_places(self, lw):
        value = lw.wallet.db.get(cbm.STORE_KEY)
        return [dict(p) for p in value['places']]

    def add_drive_place(self, lw, uri, *, pid, name):
        """fix round 1 (review B F6): a stored Drive place in the shape the product writes — `kind` 'file', a `drive:` URI,
        provider '', not local (typed here as P2 asserts it), never the slice-1 helper's `kind: 'drive'`"""
        def fn(st):
            st['places'].append(dict(cbm.PLACE_DEFAULTS, id=pid, kind='file', uri=uri, name=name, provider='', local=False,
                                     synced=None))
        cbm.update_store(lw.wallet.db, fn)


class TestTheProperties(_Cloud, _WriterCase):

    async def test_p1_present_and_available(self):
        lw = self.alice()
        cloud = self.new_cloud()
        b = self.make(lw, self.seam(cloud), start=False)
        b.beginEdit()
        self.assertEqual((True, True), (b.cloudPresent, b.cloudAvailable))
        cloud.is_available = False
        self.assertEqual((True, False), (b.cloudPresent, b.cloudAvailable))
        qecloud.set_cloud(None)
        self.assertEqual((False, False, False), (b.cloudPresent, b.cloudAvailable, b.switchShown))


class TestTheTick(_Cloud, _WriterCase):

    async def test_p2_the_stored_record_and_the_name(self):
        lw = self.alice()
        cloud = self.new_cloud()
        b = self.make(lw, self.seam(cloud))
        b.beginEdit()
        await self.tick(b)
        self.assertTrue(b.commitEdit())
        [raw] = self.raw_places(lw)
        self.assertEqual(('file', True, name_of(lw), '', False), (raw['kind'], raw['uri'].startswith('drive:'), raw['name'],
                                                                raw['provider'], raw['local']))
        self.assertEqual(sorted(PLACE_FIELDS), sorted(raw))
        self.assertEqual([name_of(lw)], [n for _u, n in cloud.list_backups()])
        # a second wallet: another name in the same folder
        other = wallet_from_bip39(self)
        b2 = self.make(other, qesaf.get_documents())
        b2.beginEdit()
        await self.tick(b2)
        self.assertTrue(b2.commitEdit())
        self.assertNotEqual(name_of(lw), name_of(other))
        self.assertEqual(sorted([name_of(lw), name_of(other)]), sorted(n for _u, n in cloud.list_backups()))
        self.assertEqual(name_of(other), self.raw_places(other)[0]['name'])

    async def test_p3_an_existing_file_of_the_name_is_taken(self):
        lw = self.alice()
        cloud = self.new_cloud()
        first = cloud.put(name_of(lw))
        twin = cloud.put(name_of(lw))
        b = self.make(lw, self.seam(cloud))
        b.beginEdit()
        await self.tick(b)
        self.assertEqual([first], [p['uri'] for p in self.drive_rows(b)])
        self.assertEqual(2, len(cloud.list_backups()))  # nothing made
        self.assertNotEqual(first, twin)
        # none of the name: one is made
        cloud2 = self.new_cloud()
        qecloud.set_cloud(cloud2)
        b.cancelEdit()
        b.beginEdit()
        await self.tick(b)
        self.assertEqual([(self.drive_rows(b)[0]['uri'], name_of(lw))], cloud2.list_backups())

    async def test_p4_no_place_without_consent(self):
        lw = self.alice()
        cloud = self.new_cloud()
        b = self.make(lw, self.seam(cloud), start=False)
        got = {}
        for case in ('refused', 'io', 'unavailable', 'ensure_no_access', 'ensure_io', 'not_cloud'):
            cloud.consent = case if case in ('refused', 'io', 'unavailable') else 'ok'
            cloud.fail = {'ensure_no_access': 'no_access', 'ensure_io': 'io'}.get(case)
            real = cloud.ensure_file
            if case == 'not_cloud':
                cloud.ensure_file = lambda name: 'file:///tmp/x.txt'
            b.beginEdit()
            await self.tick(b)
            got[case] = (b.cloudError, b.cloudErrorText, len(b._draft['places']))
            b.cancelEdit()
            cloud.ensure_file = real
        refused = ('refused', S_REFUSED, 0)
        self.assertEqual({'refused': refused, 'io': refused, 'unavailable': ('unavailable', S_NOSERVICES, 0),
                          'ensure_no_access': refused, 'ensure_io': refused, 'not_cloud': refused}, got)
        # without services the tap asks nothing
        cloud.consent, cloud.fail = 'ok', None
        cloud.is_available = False
        n = len(cloud.cloud_calls())
        b.beginEdit()
        b.addCloud()
        self.assertEqual(('unavailable', n), (b.cloudError, len(cloud.cloud_calls())))

    async def test_p5_the_threads(self):
        lw = self.alice()
        cloud = self.new_cloud()
        b = self.make(lw, self.seam(cloud))
        b.beginEdit()
        await self.tick(b)
        gui = threading.current_thread().name
        by = {m: t for m, _u, t in cloud.calls if m in ('connect', 'ensure_file')}
        self.assertEqual({'connect': gui, 'ensure_file': 'channel-backup-cloud'}, by)
        self.assertIn('channel-backup-cloud', self.base.done)
        self.assertIn('channel-backup-cloud', cloud.done_threads)
        reads = {t for m, _u, t in cloud.calls if m == 'read'}
        self.assertEqual({'channel-backup-classify'}, reads)

    async def test_p6_a_late_answer(self):
        lw = self.alice()
        cloud = self.new_cloud()
        b = self.make(lw, self.seam(cloud))
        cloud.defer = True
        b.beginEdit()
        b.addCloud()
        b.addCloud()  # a second tap while asked: one consent
        self.assertEqual((True, 1, False), (b.cloudBusy, len(cloud.pending), b.draftValid))
        b.cancelEdit()
        b.beginEdit()
        cloud.answer('ok')
        await self.until(lambda: False, timeout=0.3)
        self.assertEqual(([], [], False), (self.drive_rows(b), [c for c in cloud.calls if c[0] == 'ensure_file'],
                                           b.cloudBusy))
        b.cancelEdit()
        # ensure_file held: the sheet cancelled and opened again meanwhile → no place nobody ticked in it
        cloud.defer = False
        cloud.hold = threading.Event()
        b.beginEdit()
        b.setDraftManual(True)
        b.addCloud()
        self.assertEqual((True, False), (b.cloudBusy, b.draftValid))  # «Done» waits for the consent given
        b.cancelEdit()
        b.beginEdit()
        cloud.hold.set()
        await self.until(lambda: self.base.done.count('channel-backup-cloud') >= 1)
        await self.until(lambda: False, timeout=0.3)
        self.assertEqual([], self.drive_rows(b))
        b.cancelEdit()
        # Settings: an apply during ensure_file keeps the place the person consented to
        cloud.hold = threading.Event()
        b.beginEdit()
        b.addCloud()
        b.setDraftManual(True)
        b.commitIfValid()
        cloud.hold.set()
        await self.until(lambda: any(not p.get('checking') for p in self.drive_rows(b)))
        self.assertEqual(1, len(self.drive_rows(b)))
        b.commitIfValid()
        self.assertEqual([True], [p['uri'].startswith('drive:') for p in self.raw_places(lw)])


class TestSettings(_Cloud, _WriterCase):

    async def test_p7_untick_and_lines(self):
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.new_cloud()
        b = self.make(lw, self.seam(cloud))
        self.assertEqual(False, b.switchShown)
        b.beginEdit()
        await self.tick(b)
        b.commitIfValid()
        [p] = self.raw_places(lw)
        await self.until(lambda: self.place(lw, p['id'])['written_hash'] is not None and p['id'] in b._verified)
        uri = p['uri']
        row = next(r for r in b.places if r['id'] == p['id'])
        self.assertEqual((True, S_SECOND, name_of(lw)), (row['cloud'], row['second'], row['name']))
        self.assertEqual(True, b.switchShown)
        before = self.cloud_bytes(cloud, uri)
        b.removeDraftPlace(p['id'])
        b.commitIfValid()
        self.assertEqual(([], before, 0), (self.raw_places(lw), self.cloud_bytes(cloud, uri), cloud.forgotten))
        self.assertEqual(False, b.switchShown)
        # the lines of a Drive place in error, Settings and sheet alike
        package = b.package()
        place = dict(cbm.PLACE_DEFAULTS, id='f9', uri=uri, name=name_of(lw))
        got = [cbm.place_status_text(dict(place, error=e), package, set(), in_sheet=s)
               for e in ('no_access', 'gone') for s in (False, True)]
        self.assertEqual([S_ST_NOACCESS, S_ST_NOACCESS, S_ST_GONE, S_ST_GONE], got)


class TestTheGate(_Cloud, _WriterCase):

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

    async def opening(self, cloud, before_begin=None):
        lw = self.alice()
        b = self.make(lw, self.seam(cloud))
        b.beginEdit()
        await self.tick(b)
        self.assertTrue(b.commitEdit())  # the Drive place first …
        self.add_place(lw, self.file('file.txt'), pid='f7')  # … then a file
        await self.until(lambda: b.rounds_run >= 1 and b._first_round_done)
        g = QEChannelGate(lw.wallet, b)
        g.gate_wait = 2.0
        self.addCleanup(g.stop)
        chan, _t = self.pair(lw, own=True)
        chan.set_state(ChannelState.OPENING, force=True)
        trail = cloud.trail
        self.recorder(lw, trail)
        if before_begin is not None:
            before_begin()
        g.begin(chan)

        async def run():
            try:
                await g.hold(chan, None)
            finally:
                g.end(chan)
        return lw, chan, g, trail, asyncio.ensure_future(run())

    async def test_p8_the_opening_waits_and_names_drive(self):
        held = threading.Event()
        held.set()

        class Held(TrailCloud):
            def write_truncate(self, uri, data):
                held.wait(10)
                super().write_truncate(uri, data)
        cloud = self.new_cloud(Held)
        lw, chan, g, trail, task = await self.opening(cloud, before_begin=held.clear)
        await self.until(lambda: g.live_view()['state'] == 'saving')
        self.assertEqual(['The opening transaction goes to the network once the backup is written to Google Drive and '
                          '1 more place.'], g.live_view()['lines'])
        self.assertEqual([], [x for x in trail if x == 'broadcast'])
        held.set()
        await asyncio.wait_for(task, 10)
        ends = [x for x in trail if x in ('write:cloud', 'broadcast')]
        self.assertEqual(['write:cloud', 'broadcast'], [x for i, x in enumerate(ends) if x not in ends[:i]])

    async def test_p8_no_access_and_no_answer_hold_it(self):
        got = {}
        for mode in ('no_access', 'io'):
            cloud = self.new_cloud(TrailCloud)
            lw, chan, g, trail, task = await self.opening(cloud)
            cloud.fail = mode
            await self.until(lambda: g.live_view()['state'] == 'backup_failed' or task.done(), timeout=20)
            v = g.live_view()
            got[mode] = (v['state'], v['lines'][1], [x['text'] for x in v['buttons']],
                         [x for x in trail if x == 'broadcast'])
            g.act('cancel', '')
            with self.assertRaises(ChannelOpeningCancelled):
                await asyncio.wait_for(task, 10)
        buttons = ['Retry', 'Save manually', 'Cancel opening']
        self.assertEqual({'no_access': ('backup_failed', S_GATE_NOACCESS, buttons, []),
                          'io': ('backup_failed', S_GATE_OFFLINE, buttons, [])}, got)


class TestTheFind(_Cloud, _RestoreCase):

    def backup_over(self, lw, cloud):
        docs = self.seam(cloud)
        backup = QEChannelBackup(lw.wallet, documents=docs, daemon_lookup=lambda: None, start=False)
        self.objects.append(backup)
        self.addCleanup(delete_qobject, backup)
        return backup

    def folder(self):
        """A's newest file (3 channels, number 8), A's older twin of the same name (2 of them, number 7), another wallet's
        file and an empty one"""
        old, chans, newest = self.old_phone(channels=3, seq=8)
        recs = [r for _c, r in old.wallet_channel_backup_records()]
        older = old.export_channel_backup_records(recs[:2], seq=7, node=old.node_keypair.pubkey)
        other = wallet_from_bip39(self)
        self.pair(other, own=True, seed=b'\x31' * 32)
        foreign = other.export_channel_backup_records([r for _c, r in other.wallet_channel_backup_records()], seq=1,
                                                      node=other.node_keypair.pubkey)
        cloud = self.new_cloud()
        name = name_of(old)
        uris = {'newest': cloud.put(name, (newest + '\n').encode()), 'older': cloud.put(name, (older + '\n').encode()),
                'foreign': cloud.put(name_of(other), (foreign + '\n').encode()), 'empty': cloud.put('x.txt', b'')}
        return chans, cloud, uris

    async def test_p9_every_file_one_import(self):
        chans, cloud, uris = self.folder()
        lw = self.phone()
        r = self.restore(lw, self.backup_over(lw, cloud))
        self.assertEqual(True, r.cloudShown)
        r.findInCloud()
        self.assertTrue(await self.until(lambda: r.phase == 'found'))
        self.assertEqual([{'tone': 'info', 'text': 'Added or updated: 3'}], r.summary)
        self.assertEqual({uris['newest'], uris['older']}, set(lw.saved_state_sources()))
        self.assertEqual({c.channel_id for c in chans}, set(lw.channel_backups))
        self.assertEqual([], load_store(lw.wallet.db)['places'])
        self.assertEqual(set(), {m for m, _u, _t in cloud.calls} & {'ensure_file', 'write_truncate'})
        # every list and read on the find's own thread, which reached the router's thread_done (E1, predicted break)
        threads = {t for m, _u, t in cloud.calls if m in ('list_backups', 'read')}
        self.assertEqual({'channel-restore-cloud'}, threads)
        self.assertEqual((True, True), ('channel-restore-cloud' in self.base.done,
                                        'channel-restore-cloud' in cloud.done_threads))
        self.assertEqual(False, r.busy)

    async def test_p9b_a_file_that_does_not_read_fails_the_find(self):
        chans, cloud, uris = self.folder()
        lw = self.phone()
        r = self.restore(lw, self.backup_over(lw, cloud))
        cloud.fail_uris[uris['newest']] = 'io'
        r.findInCloud()
        self.assertTrue(await self.until(lambda: not r.busy and r.sourceError != ''))
        self.assertEqual(('find', S_GATE_OFFLINE, {}, {}), (r.phase, r.sourceError, dict(lw.channel_backups),
                                                           lw.saved_state_sources()))
        cloud.fail_uris[uris['newest']] = 'no_access'
        r.findInCloud()
        self.assertTrue(await self.until(lambda: not r.busy and r.sourceError == S_RESTORE_REFUSED))
        self.assertEqual({}, dict(lw.channel_backups))
        # a file gone between the list and the read holds nothing: the twin is found
        cloud.fail_uris[uris['newest']] = 'gone'
        r.findInCloud()
        self.assertTrue(await self.until(lambda: r.phase == 'found'))
        self.assertEqual(({uris['older']}, 2), (set(lw.saved_state_sources()), len(lw.channel_backups)))

    async def test_p9c_a_file_of_a_newer_version_refuses_the_find(self):
        chans, cloud, uris = self.folder()
        lw = self.phone()
        cloud.put(name_of(lw), (by_hand(lw._channel_backup_key(), package_of(RECORD, version=2)) + '\n').encode())
        r = self.restore(lw, self.backup_over(lw, cloud))
        r.findInCloud()
        self.assertTrue(await self.until(lambda: not r.busy and r.sourceError != ''))
        self.assertEqual(('find', T_NEWER, {}, {}), (r.phase, r.sourceError, dict(lw.channel_backups),
                                                    lw.saved_state_sources()))

    async def test_p9d_only_the_cloud_s_documents_are_read(self):
        lw = self.phone()
        cloud = self.new_cloud()
        r = self.restore(lw, self.backup_over(lw, cloud))
        path = self.file('local.txt', b'x')
        cloud.list_backups = lambda: [(qesaf.PlainDocuments.uri_for(path), 'local.txt')]
        r.findInCloud()
        self.assertTrue(await self.until(lambda: not r.busy))
        self.assertEqual(([], S_NODRIVE), ([c for c in self.base.calls if c[0] == 'read'], r.sourceError))

    async def test_p9_an_empty_folder_and_another_account(self):
        lw = self.phone()
        cloud = self.new_cloud()
        r = self.restore(lw, self.backup_over(lw, cloud))
        r.findInCloud()
        self.assertTrue(await self.until(lambda: not r.busy))
        self.assertEqual(('find', S_NODRIVE, True), (r.phase, r.sourceError, r.cloudEmpty))
        r.findInCloudAgain()
        self.assertTrue(await self.until(lambda: not r.busy))
        self.assertEqual((1, 2), (cloud.forgotten, [c[0] for c in cloud.calls].count('connect')))
        cloud.consent = 'unavailable'
        r.findInCloud()
        self.assertTrue(await self.until(lambda: not r.busy))
        self.assertEqual(S_NOSERVICES, r.sourceError)


class TestTheTexts(_Cloud, _WriterCase):

    async def test_p10_e5(self):
        self.assertEqual((E5A, T_ATTEMPT_OLD, E5B), (cdm.from_state_reason_text('unread', 'N'),
                                                    cdm.from_state_reason_text('attempt_old', 'N'),
                                                    cdm.deadline_reason_text('unread', 'N')))

    async def test_p12_the_label(self):
        lw = self.alice()
        own, _t = self.pair(lw, own=True)
        cloud = self.new_cloud()
        uri = cloud.put(name_of(lw))
        drive = dict(cbm.PLACE_DEFAULTS, id='f2', uri=uri, name=name_of(lw))
        self.make(lw, self.seam(cloud), start=False)
        package = cbm.Package(b'\x11' * 32, frozenset([own.channel_id]), frozenset(), frozenset([own.channel_id]), 1)
        store = cbm.default_store()
        got = {}
        for err in ('no_access', 'gone'):
            store['places'] = [dict(drive, error=err)]
            v = cbm.backup_state(store, package, nokeys=False, verified=set(), locked=False, node_alias=lambda c: 'N')
            got[err] = (v.number, v.lines)
        self.assertEqual({'no_access': (3, [S_CARD_NOACCESS]), 'gone': (3, [S_CARD_GONE])}, got)
        line, action = cbm._failing_place_line(dict(drive, error='io'))
        self.assertEqual((S_CARD_OFFLINE, 'retry'), (line, action['action']))
        # V6 (N7): the sheet's line of a Drive file this wallet cannot open
        self.assertEqual(S_UNREADABLE_DRIVE, cbm.place_status_text(dict(drive, error='unreadable'), package, set(),
                                                                   in_sheet=True))
        # the channel page's first line
        self.add_drive_place(lw, uri, pid='d1', name=name_of(lw))
        b2 = self.make(lw, qesaf.get_documents())
        await self.until(lambda: self.place(lw, 'd1')['written_hash'] is not None and 'd1' in b2._verified)
        first = b2.detailsFor(own.channel_id.hex()).split('\n')[0]
        self.assertEqual('In the channel backup · Google Drive, ', first[:len('In the channel backup · Google Drive, ')])


class TestNoCallBeforeTheTap(_Cloud, _WriterCase):

    async def test_p11_nothing_reaches_the_cloud(self):
        lw = self.alice()
        own, _t = self.pair(lw, own=True)
        self.add_place(lw, self.file('file.txt'), pid='f1')
        cloud = self.new_cloud()
        b = self.make(lw, self.seam(cloud))
        await self.until(lambda: 'f1' in b._verified)
        b.beginEdit()
        _ = (b.cloudPresent, b.cloudAvailable, b.cloudBusy, b.cloudErrorText, b.draftPlaces, b.places, b.switchShown)
        b.cancelEdit()
        b.beginEdit()
        b.verifyIfStale()
        await asyncio.wait_for(asyncio.wrap_future(b.request_write(None).done), 10)
        r = crm.QEChannelBackupRestore()
        self.addCleanup(delete_qobject, r)
        self.addCleanup(r.stop)
        r.wallet = types.SimpleNamespace(wallet=lw.wallet, channelBackup=b)
        _ = (r.cloudShown, r.cloudEmpty, r.sources, r.phase)
        provide = crm.saved_state_provider(types.SimpleNamespace(wallet=lw.wallet, channelBackup=b))
        provide()
        b.cancelEdit()
        QCoreApplication.processEvents()
        self.assertEqual([], cloud.cloud_calls())
        self.assertEqual({'available'}, {m for m, _u, _t in cloud.calls})


class TestTheLoneDrivePlace(_Cloud, _WriterCase):

    async def test_p14_removed_in_settings(self):
        for cloud_or_none in ('none', 'plain'):
            lw = self.alice()
            cloud = self.new_cloud() if cloud_or_none == 'plain' else None
            self.make(lw, self.seam(cloud), start=False)
            uri = cloud.put(name_of(lw)) if cloud else 'drive:0123abcd'
            self.add_drive_place(lw, uri, pid='f1', name=name_of(lw))
            b = self.make(lw, qesaf.get_documents())
            b.beginEdit()
            rows = b.draftPlaces
            self.assertEqual([(True, name_of(lw))], [(r['cloud'], r['name']) for r in rows])
            b.removeDraftPlace('f1')
            b.commitIfValid()
            self.assertEqual([], self.raw_places(lw), cloud_or_none)


# ------------------------------------------------------------------------------------------------- P13: the scenes

_SCRIPT = r'''
import json, os, sys, tempfile, time, types
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, QCoreApplication, QEvent
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml import qecloud

CID = b'\x01' * 32
H = b'\x11' * 32
NAME = 'platurum-channels-1a2b3c4d5e6f.txt'
CALLS = []

class Cloud(qecloud.PlainCloud):
    pass

def rows(kind):
    """the rows exactly as the real object hands them to QML (QEChannelBackup._row_of reads nothing of the object)"""
    pkg = cbm.Package(H, frozenset([CID]), frozenset(), frozenset(), 1)
    places = {'none': [],
              'drive': [dict(cbm.PLACE_DEFAULTS, id='f1', uri='drive:0001', name=NAME, error='no_access')],
              'drive_file': [dict(cbm.PLACE_DEFAULTS, id='f1', uri='drive:0001', name=NAME),
                             dict(cbm.PLACE_DEFAULTS, id='f2', uri='file:///x/b.txt', name='b.txt', provider='Nextcloud')]}[kind]
    return [cbm.QEChannelBackup._row_of(None, dict(p, checking=False), pkg, set(), in_sheet=True) for p in places]

class Backup(QObject):
    changed = pyqtSignal()
    draftChanged = pyqtSignal()
    classified = pyqtSignal()
    def __init__(self):
        super().__init__()
        self.mode = dict(rows='none', present=True, available=True, busy=False, error='')
        self.log = []
    def set(self, **kw):
        self.mode.update(kw)
        self.changed.emit(); self.draftChanged.emit()
    @pyqtProperty('QVariantMap', notify=changed)
    def state(self): return {'number': 0, 'tone': 'calm', 'title': '', 'lines': [], 'buttons': []}
    @pyqtProperty('QVariantList', notify=draftChanged)
    def draftPlaces(self): return rows(self.mode['rows'])
    @pyqtProperty('QVariantList', notify=changed)
    def places(self): return rows(self.mode['rows'])
    @pyqtProperty(bool, notify=draftChanged)
    def draftManual(self): return False
    @pyqtProperty(bool, notify=draftChanged)
    def draftValid(self): return False
    @pyqtProperty(bool, notify=changed)
    def noKeys(self): return False
    @pyqtProperty(bool, notify=changed)
    def hasPackage(self): return True
    @pyqtProperty(str, notify=changed)
    def insideText(self): return 'In the backup: 1 channel'
    @pyqtProperty(str, notify=changed)
    def shareString(self): return 'channel_backup:' + 'A' * 60
    @pyqtProperty(bool, notify=changed)
    def shareQrFits(self): return True
    @pyqtProperty(bool, notify=changed)
    def cloudPresent(self): return self.mode['present']
    @pyqtProperty(bool, notify=draftChanged)
    def cloudAvailable(self): return self.mode['present'] and self.mode['available']
    @pyqtProperty(bool, notify=draftChanged)
    def cloudBusy(self): return self.mode['busy']
    @pyqtProperty(str, notify=draftChanged)
    def cloudErrorText(self):
        return {'': '', 'refused': 'Google Drive access was not given. Choose another place or try again.'}[self.mode['error']]
    @pyqtProperty(bool, notify=changed)
    def switchShown(self): return self.mode['present'] and self.mode['rows'] != 'none'
    @pyqtSlot()
    def beginEdit(self): pass
    @pyqtSlot()
    def cancelEdit(self): pass
    @pyqtSlot()
    def verifyIfStale(self): pass
    @pyqtSlot()
    def commitIfValid(self): self.log.append('commitIfValid')
    @pyqtSlot(result=bool)
    def commitEdit(self): return True
    @pyqtSlot(str)
    def removeDraftPlace(self, pid): self.log.append('remove:' + pid)
    @pyqtSlot()
    def addCloud(self): self.log.append('addCloud')
    @pyqtSlot()
    def addFile(self): self.log.append('addFile')
    def nokeys(self): return False
    def _store(self): return {'gone_ids': [], 'restore': None, 'places': []}
    def alive(self): return True
    def skipRestore(self): pass
    documents = None

THE_BACKUP = Backup()

class LW:
    def saved_state_sources(self): return {}
    channel_backups = {}
    def saved_state_summary(self, cid): return None
    def saved_state_wake(self): return (None, False)
    def our_network_refusal(self): return None

class Restore(crm.QEChannelBackupRestore):
    @property
    def lnworker(self): return LW() if self._wallet is not None else None
    @property
    def backup(self): return THE_BACKUP if self._wallet is not None else None
    def _path(self): return 'w'
    def _visit_ids(self): return []
    def _seed_found_ids(self): return []
    def _held_ids(self): return frozenset()
    def requestable(self): return []
    def channel_rows(self): return []

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(str)
    def textToClipboard(self, s): pass
    @pyqtSlot(result=str)
    def clipboardToText(self): return ''

class Wallet(QObject):
    @pyqtProperty(QObject, constant=True)
    def channelBackup(self): return THE_BACKUP
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return True

class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._w = Wallet()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Restore, 'org.electrum', 1, 0, 'ChannelBackupRestore')
tmp = tempfile.mkdtemp(prefix='cloud-place-scene-')
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
config.GUI_QML_M3_TEXT_SCALE = args['setting']
qeconfig = QEConfig(config)
cloud = Cloud(os.path.join(tmp, 'cloud'))
qecloud.set_cloud(cloud if args['cloud'] else None)
engine = QQmlEngine()
warnings = []
engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
ctx = engine.rootContext()
appcontroller, daemon = AppController(), Daemon()
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('FixedFont', 'monospace')
ctx.setContextProperty('QRIP', None)
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(args['scene'], encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)

def settle(s=0.4):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

out = {}
b = THE_BACKUP
for key, mode in args['modes']:
    b.set(**mode)
    settle()
    w.openSheet()
    settle()
    out[key] = json.loads(w.measure())
# the lone Drive place's row toggled in Settings
b.set(rows='drive', present=args['cloud'], available=True, busy=False, error='')
settle()
out['toggle'] = w.togglePagePlace()
settle()
out['toggleLog'] = list(b.log)
w.openRestore()
settle(0.8)
out['restore'] = json.loads(w.measureRestore())
out['cloudCalls'] = [list(x) for x in cloud.cloud_calls()]
out['warnings'] = [x for x in warnings if 'ChannelBackup' in x or 'scene.qml' in x][:20]
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property QtObject keyboardFreeZone: QtObject { property string state: 'hidden' }
    property var routes: QtObject { property url channelBackup: ''; property url channelBackupRestore: ''; property url channelDetails: '' }
    property var _sheet: null
    property var _restore: null
    property Component restoreComponent: Component { ChannelBackupRestorePage { anchors.fill: parent } }
    function pushPage(u) {}
    function pushPageOnRoot(u) {}

    ChannelBackupPage {
        id: page
        anchors.fill: parent
    }

    function find(item, name) {
        if (item.objectName === name) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var r = find(kids[i], name)
            if (r) return r
        }
        if (item.contentItem && item.contentItem !== item) {
            var r2 = find(item.contentItem, name)
            if (r2) return r2
        }
        return null
    }
    function row(root, name) {
        var o = find(root, name)
        if (!o) return null
        var p = o.mapToItem(null, 0, 0)
        return { visible: o.visible, enabled: o.enabled, y: p.y, headline: '' + (o.headline || ''),
                 supporting: '' + (o.supporting || '') }
    }
    function drawn(root) {
        var out = []
        function walk(item) {
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) {
                var c = kids[i]
                if (!c.visible || c.width <= 0 || c.height <= 0) continue
                var p = c.mapToItem(null, 0, 0)
                if (c.lineCount !== undefined && c.text !== undefined && ('' + c.text) !== '')
                    out.push({ text: ('' + c.text).slice(0, 60), truncated: c.truncated === true,
                               outside: p.x < -0.5 || p.x + c.width > app.width + 0.5 })
                walk(c)
            }
        }
        walk(root)
        return out
    }
    // BR-375: the sheet is opened first and measured after the driver let it lay out (a walk in the same call as
    // open() read the rows before any layout pass: heights of 28 against implicit heights of 224)
    function openSheet() {
        var component = Qt.createComponent(Qt.resolvedUrl('ChannelBackupSheet.qml'))
        _sheet = component.createObject(app, { backup: Daemon.currentWallet.channelBackup })
        _sheet.open()
    }
    function measure() {
        var sroot = _sheet.contentItem.parent
        var res = {
            sheetCloud: row(sroot, 'channelBackupCloudRow'), sheetFile: row(sroot, 'channelBackupFileRow'),
            sheetPlace: row(sroot, 'channelBackupPlaceRow'), sheetAdd: row(sroot, 'channelBackupAddFile'),
            pageCloud: row(page, 'channelBackupPageCloudRow'), pageFile: row(page, 'channelBackupPageFileRow'),
            pagePlace: row(page, 'channelBackupPagePlace'), pageRows: row(page, 'channelBackupPageFileRows'),
            pageAdd: row(page, 'channelBackupPageAddFile'),
            pageSwitch: (function () { var o = find(page, 'channelBackupPageSwitch'); return o ? { visible: o.visible, text: '' + o.text } : null })(),
            pageRestoreSub: row(page, 'channelBackupPageRestore'),
            drawn: drawn(page).concat(drawn(sroot))
        }
        _sheet.closeNow()
        _sheet = null
        return JSON.stringify(res)
    }
    function togglePagePlace() {
        var o = find(page, 'channelBackupPagePlace')
        if (!o || !o.visible) return 'no row'
        // BR-375 (design v2 §3): a place is unticked by its own box only — a finger on the box
        var box = o.trailingItem
        if (!box) return 'no box'
        box.toggle()
        box.toggled()
        return 'toggled'
    }
    function openRestore() {
        _restore = restoreComponent.createObject(app)
    }
    function measureRestore() {
        return JSON.stringify({ cloud: row(_restore, 'channelBackupRestoreCloud'), file: row(_restore, 'channelBackupRestoreFile'),
                                again: row(_restore, 'channelBackupRestoreCloudAgain'), drawn: drawn(_restore) })
    }
}
'''

MODES = [('empty', dict(rows='none', present=True, available=True, busy=False, error='')),
         ('busy', dict(rows='none', present=True, available=True, busy=True, error='')),
         ('refused', dict(rows='none', present=True, available=True, busy=False, error='refused')),
         ('noservices', dict(rows='none', present=True, available=False, busy=False, error='')),
         ('ticked', dict(rows='drive_file', present=True, available=True, busy=False, error='')),
         ('nocloud', dict(rows='none', present=False, available=False, busy=False, error='')),
         ('nocloud_lone', dict(rows='drive', present=False, available=False, busy=False, error=''))]


def run_scene(setting, cloud):
    with tempfile.TemporaryDirectory(prefix='cloud-place-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, setting=setting, cloud=cloud, modes=MODES), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


S_SUB = ('Encrypted with a key from your seed words (and custom words, if you added them): Google cannot read it. Kept in a '
         'hidden app folder of your account and updated by itself when a channel is added and after payments.')
S_CONNECTING = 'Connecting Google Drive…'
S_SWITCH = 'Moving to the F-Droid version? Save the backup file first: that version does not find the backup in Google Drive.'


class TestP13TheScenes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.plain = run_scene(150, True)
        cls.none = run_scene(150, False)

    def test_p13_ran(self):
        self.assertEqual((None, None), (self.plain.get('error'), self.none.get('error')))
        self.assertEqual([], self.plain['warnings'] + self.none['warnings'])

    def test_p13_the_drive_row_first_and_its_lines(self):
        p = self.plain
        e = p['empty']
        self.assertEqual((True, True, S_DRIVE, S_SUB), (e['sheetCloud']['visible'], e['sheetCloud']['enabled'],
                                                       e['sheetCloud']['headline'], e['sheetCloud']['supporting']))
        self.assertLess(e['sheetCloud']['y'], e['sheetFile']['y'])
        self.assertEqual((True, S_DRIVE), (e['pageCloud']['visible'], e['pageCloud']['headline']))
        self.assertLess(e['pageCloud']['y'], e['pageFile']['y'])
        self.assertEqual((False, S_CONNECTING), (p['busy']['sheetCloud']['enabled'], p['busy']['sheetCloud']['supporting']))
        self.assertEqual((True, 'Google Drive access was not given. Choose another place or try again.'),
                         (p['refused']['sheetCloud']['enabled'], p['refused']['sheetCloud']['supporting']))
        self.assertEqual((True, False, S_NOSERVICES), (p['noservices']['sheetCloud']['visible'],
                                                      p['noservices']['sheetCloud']['enabled'],
                                                      p['noservices']['sheetCloud']['supporting']))
        self.assertEqual('A file, a string, a QR code or Google Drive', e['pageRestoreSub']['supporting'])

    def test_p13_ticked(self):
        t = self.plain['ticked']
        self.assertEqual((False, False), (t['sheetCloud']['visible'], t['pageCloud']['visible']))
        # the file rows count without the Drive place: «Add another file» under the one file, no first-file row
        self.assertEqual((False, True, False, True), (t['sheetFile']['visible'], t['sheetAdd']['visible'],
                                                      t['pageFile']['visible'], t['pageAdd']['visible']))
        self.assertEqual((True, 'platurum-channels-1a2b3c4d5e6f.txt'), (t['sheetPlace']['visible'], t['sheetPlace']['headline']))
        self.assertEqual(S_SECOND + ' · ', t['sheetPlace']['supporting'][:len(S_SECOND) + 3])
        self.assertEqual({'visible': True, 'text': S_SWITCH}, t['pageSwitch'])

    def test_p13_no_cloud(self):
        for res in (self.plain['nocloud'], self.none['nocloud']):
            self.assertEqual((False, False, True, True), (res['sheetCloud']['visible'], res['pageCloud']['visible'],
                                                          res['sheetFile']['visible'], res['pageFile']['visible']))
            self.assertEqual(False, res['pageSwitch']['visible'])
            self.assertEqual('A file, a string or a QR code', res['pageRestoreSub']['supporting'])
        self.assertEqual((False, None), (self.none['restore']['cloud']['visible'], None))

    def test_p13_a_lone_drive_place_stays_in_settings(self):  # E3
        for res in (self.plain, self.none):
            lone = res['nocloud_lone']
            self.assertEqual((True, True, 'platurum-channels-1a2b3c4d5e6f.txt'),
                             (lone['pageRows']['visible'], lone['pagePlace']['visible'], lone['pagePlace']['headline']))
            self.assertEqual(('toggled', ['remove:f1', 'commitIfValid']), (res['toggle'], res['toggleLog']))

    def test_p13_the_restore_page(self):
        r = self.plain['restore']
        self.assertEqual((True, 'Find the backup in Google Drive', 'The same Google account as on the old phone'),
                         (r['cloud']['visible'], r['cloud']['headline'], r['cloud']['supporting']))
        self.assertLess(r['cloud']['y'], r['file']['y'])
        self.assertEqual(False, r['again']['visible'])
        self.assertEqual([], self.plain['cloudCalls'] + self.none['cloudCalls'])  # opening the pages called nothing

    def test_p13_nothing_cut(self):
        for res, shown in ((self.plain, S_DRIVE), (self.none, 'A file you choose')):
            texts = [d for k, v in res.items() if isinstance(v, dict) and 'drawn' in v for d in v['drawn']]
            self.assertIn(shown, {d['text'] for d in texts})  # the measure saw the rows (never an empty pass)
            self.assertEqual([], [d['text'] for d in texts if d['truncated'] or d['outside']])
