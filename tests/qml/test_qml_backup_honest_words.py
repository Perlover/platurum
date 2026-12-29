"""BR-726: what the card, the places' rows and the opening window say of a place of the channel backup is what the wallet knows:
a backup that only could not be checked has not «changed», a file that was not found is not «no answer», Play services that are
not there withdrew nothing, and an opening that is only too old has its backup.

Behaviour: TestTheCard — the pure texts (backup_state, place_status_text) over places written by hand. The others — the real
QEChannelBackup and QEChannelGate over the stand-ins of test_qml_copy_heals (a file provider of Android whose answers the cell
sets; the real PlayCloud over a stand-in of Play services). Expected sentences are typed here as the coordinator approved them,
the reused ones as the catalogue has them; the time by a second implementation (`when`)."""
import asyncio
import os
import tempfile
import time
import unittest

from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qechannelgate as gm
from electrum.gui.qml import qecloud
from electrum.gui.qml.qechannelbackup import Package, backup_state, place_status_text, update_store

from . import test_qml_copy_heals as H

UNCHECKED = 'The backup could not be checked just now. The wallet will retry by itself.'
CHANGED = 'The backup has changed and is not written yet. The wallet will retry by itself.'
NO_SERVICES = ('Google Play services are not available on this phone now. The backup in Google Drive will be updated once they '
               'work again.')
WITHDRAWN = 'Google Drive: access to the account was withdrawn. New changes are only on this phone.'
ROW_WITHDRAWN = 'No access: access to Google Drive was withdrawn'
NOT_FOUND = 'backup.txt: the file was not found or is no longer allowed. New changes are only on this phone.'
ROW_NOT_FOUND = 'No access: the file was not found or is no longer allowed'
NOT_SENT = 'The opening transaction has not been sent yet: your funds have not moved.'
AFTER_YES = 'The opening transaction goes to the network only after your “Yes”.'
NO_FILE, SILENT_NOW = 'No access to the file.', 'Nextcloud does not answer.'
NEW, OLD, CID = b'\x11' * 32, b'\x22' * 32, b'\x01' * 32
T = 1764700860


def when(ts) -> str:
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(int(ts)))


def place(pid, error=None, written=NEW, **fields):
    return dict(cbm.PLACE_DEFAULTS, id=pid, name=f'{pid}.txt', error=error, written_hash=written.hex(), written_ts=T,
                written_ids=[CID.hex()], **fields)


def card(*places, notes=None, package=None):
    store = dict(cbm.default_store(), places=list(places))
    v = backup_state(store, package or Package(NEW, frozenset([CID]), frozenset(), frozenset([CID]), 1), nokeys=False,
                     verified=set(), locked=False, node_alias=lambda c: 'N', **({} if notes is None else {'notes': notes}))
    return v.number, v.title, v.lines


class TestTheCard(unittest.TestCase):
    maxDiff = None

    def setUp(self):   # a build with Google Drive
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(qecloud.set_cloud, None)
        qecloud.set_cloud(qecloud.PlainCloud(folder.name))

    def test_only_not_checked(self):
        got = {error: card(place('a', error)) for error in ('io', 'timeout')}
        self.assertEqual(dict.fromkeys(got, (5, 'Channel backup', [UNCHECKED, 'a.txt · last written ' + when(T)])), got)

    def test_really_changed(self):
        got = {error: card(place('a', error, OLD)) for error in ('io', 'timeout', None)}
        self.assertEqual(dict.fromkeys(got, (5, 'Changes waiting to be saved', [CHANGED, 'a.txt · last written ' + when(T)])), got)

    def test_which_place_it_speaks_of(self):
        changed = [CHANGED, 'b.txt · last written ' + when(T)]
        got = {
            'behind after not checked': card(place('a', 'io'), place('b', 'io', OLD))[2],
            'behind before not checked': card(place('b', 'io', OLD), place('a', 'io'))[2],
            'behind without an error': card(place('a', 'timeout'), place('b', None, OLD))[2],
            'refused, not checked': card(place('a', 'no_access', OLD), place('b', 'io'))[2],
            'a stop first': card(place('a', 'io'), place('b', 'diverged', OLD))[2][1],
        }
        self.assertEqual({
            'behind after not checked': changed, 'behind before not checked': changed, 'behind without an error': changed,
            'refused, not checked': [UNCHECKED, 'b.txt · last written ' + when(T)],
            'a stop first': 'b.txt · last written ' + when(T),
        }, got)

    def test_play_services(self):
        drive = place('d', 'no_access', OLD, uri='drive:1')
        incoming = Package(NEW, frozenset([CID, b'\x02' * 32]), frozenset([b'\x02' * 32]), frozenset([CID]), 1)
        notes = {'d': {'unavailable'}}
        got = {
            'the only place': card(drive, notes=notes)[::2],
            'an unprotected channel': card(drive, notes=notes, package=incoming)[2][1],
            'beside a file not looked at yet': card(place('a'), drive, notes=notes)[2],
            'without the note': card(drive)[::2],
            'the note of another place': card(drive, notes={'a': {'unavailable'}})[2],
        }
        self.assertEqual({
            'the only place': (3, [NO_SERVICES]), 'an unprotected channel': NO_SERVICES,
            'beside a file not looked at yet': [NO_SERVICES],
            'without the note': (3, [WITHDRAWN]), 'the note of another place': [WITHDRAWN],
        }, got)

    def test_the_rows(self):
        package = Package(NEW, frozenset([CID]), frozenset(), frozenset([CID]), 1)
        at = '\nLast written · ' + when(T)

        def row(p, note):
            return [place_status_text(p, package, set(), in_sheet=sheet, note=note) for sheet in (True, False)]
        self.assertEqual({
            'missing': [UNCHECKED + at] * 2,
            'missing, behind': ['Could not write · last written ' + when(T)] * 2,
            'silent': ['Not checked: no answer · last written ' + when(T)] * 2,
            'no services': [NO_SERVICES + at] * 2,
            'no services, never written': [NO_SERVICES] * 2,
        }, {
            'missing': row(place('a', 'io'), {'missing'}),
            'missing, behind': row(place('a', 'io', OLD), {'missing'}),
            'silent': row(place('a', 'io'), ()),
            'no services': row(place('d', 'no_access', uri='drive:1'), {'unavailable'}),
            'no services, never written': row(dict(place('d', 'no_access', uri='drive:1'), written_ts=None), {'unavailable'}),
        })


class TestAFileThatIsNotFound(H._Heals):
    """the provider's answer, look by look; `gone` is told after GONE_HOLD"""

    def says(self, b):
        """(the card's first line, the row without its time, the badge's tone)"""
        row = b.places[0]['status'].split('\n')[0].split(' · last')[0]
        return b.state_view().lines[0], row, self.tone(b)

    @staticmethod
    def tone(b):
        return gm.badge_view(b._store(), nokeys=False, notes=b.place_notes())['tone']

    async def test_from_the_first_look_to_the_file_back(self):
        lw, b = await self.written_wallet((H.LATER, 60.0))
        got = []
        for answer in (H.NULL, H.SILENT, H.EMPTY, H.LISTED, H.NULL):
            self.phone.how['backup.txt'] = [answer]
            await self.press(b)
            got.append((answer, *self.says(b)))
        with b._lock:
            b._missing['f1'] -= 100       # it has been missing for longer than the hold
        self.assertEqual('gone', await self.press(b))
        got.append(('for long', *self.says(b)))
        self.phone.how.clear()
        await self.press(b)
        self.assertTrue(await self.until(lambda: 'f1' in b._verified))
        self.assertEqual(({}, 8, 'calm'), (b.place_notes(), b.state_view().number, self.tone(b)))
        self.assertEqual([
            (H.NULL, UNCHECKED, UNCHECKED, 'noaccess'),
            (H.SILENT, UNCHECKED, 'Not checked: no answer', 'calm'),
            (H.EMPTY, UNCHECKED, UNCHECKED, 'noaccess'),
            (H.LISTED, UNCHECKED, 'Not checked: no answer', 'calm'),
            (H.NULL, UNCHECKED, UNCHECKED, 'noaccess'),
            ('for long', NOT_FOUND, ROW_NOT_FOUND, 'noaccess'),
        ], got)

    async def test_a_silent_provider_after_a_start_is_not_a_missing_file(self):
        """the session before ended on `io`: the hold counts from then on, but nobody has said that the file is not there"""
        lw, b = await self.written_wallet((H.LATER, 60.0))
        b.stop(join=3)
        self.change(lw, error='io', error_ts=int(time.time()) - 5)
        self.phone.how['backup.txt'] = [H.SILENT]
        b = self.backup(lw, (H.LATER, 60.0))
        self.assertTrue(await self.until(lambda: self.trail))
        self.assertIn('f1', b._missing)
        self.assertEqual(({}, (UNCHECKED, 'Not checked: no answer', 'calm')), (b.place_notes(), self.says(b)))


class TestPlayServices(H.D._Offline):

    def says(self, b):
        return b.state_view().lines[0], b.places[0]['status'].split('\n')[0].split(' · last')[0]

    async def test_missing_then_offline_then_denied_then_back(self):
        lw, _m, _t, b = await self.written_wallet(delays=(H.LATER,))
        got = {}
        for name, mode, online in (('unavailable', H.UNAVAILABLE, True), ('offline', H.D.NO_TOKEN, False),
                                   ('denied', H.DENIED, True), ('unavailable again', H.UNAVAILABLE, True)):
            self.glue.mode, self.online = mode, online
            self.assertEqual('io' if name == 'offline' else 'no_access', (await self.press(b)).error)  # BR-798: it only does not answer
            got[name] = self.says(b)
        self.glue.mode = None
        await self.press(b)
        self.assertTrue(await self.until(lambda: 'd1' in b._verified))
        self.assertEqual(({}, 8), (b.place_notes(), b.state_view().number))
        no_services = (NO_SERVICES, NO_SERVICES)
        self.assertEqual({'unavailable': no_services, 'offline': (UNCHECKED, 'Not checked: no answer'), 'denied': (WITHDRAWN, ROW_WITHDRAWN),
                          'unavailable again': no_services}, got)

    async def test_services_that_refuse_for_real_afterwards(self):
        """they work again and refuse while the wallet is connected: once that is named, it is the access"""
        lw, _m, _t, b = await self.written_wallet(delays=(0.1,))
        self.glue.mode = H.UNAVAILABLE
        await self.press(b)
        first = self.says(b)[0]
        self.glue.mode = H.D.REFUSED
        self.assertTrue(await self.until(lambda: self.says(b)[0] != NO_SERVICES))
        self.assertEqual((NO_SERVICES, WITHDRAWN, 'no_access'), (first, self.says(b)[0], self.error(lw)))


class TestTheOpeningWindow(H._Openings):

    row = H.TestTheAge.row

    @staticmethod
    def view(v):
        return v['title'], v['lines'], [(x['action'], x['text']) for x in v['buttons']]

    async def test_a_file_not_found_is_no_silence_and_redraws(self):
        """the place's error is `io` all the time: only what is known of it changes"""
        lw, b, g, chan, log, task = await self.held(delays=(H.LATER, H.LATER))
        redraws = []
        g.liveChanged.connect(lambda: redraws.append(1))
        got = [(g.live_view()['lines'][1], 0)]
        for answer in (H.NULL, H.NULL, H.SILENT):
            before = len(redraws)
            self.phone.how['backup.txt'] = [answer]
            await self.press(b)
            await self.until(lambda: len(redraws) > before, timeout=1.0)
            await asyncio.sleep(0.2)
            got.append((g.live_view()['lines'][1], len(redraws) - before))
        self.assertEqual(('io', [(SILENT_NOW, 0), (NO_FILE, 1), (NO_FILE, 0), (SILENT_NOW, 1)]), (self.error(lw), got))
        await self.end(g, task)

    async def test_only_too_old(self):
        """25 hours, everything written: its own words; a place that fails then brings the old ones back, nothing is sent"""
        lw, b, g, chan, log, task = await self.held(hours=25, delays=(H.LATER, H.LATER))
        redraws = []
        g.liveChanged.connect(lambda: redraws.append(1))
        self.phone.how.clear()
        await self.press(b)
        self.assertTrue(await self.until(lambda: self.holds(lw, chan) and redraws))
        written = self.view(g.live_view())
        self.phone.how['backup.txt'] = [H.DENY]
        g.act('retry', '')
        self.assertTrue(await self.until(lambda: self.error(lw) == 'no_access' and g.live_view()['state'] == 'backup_failed'))
        failed = self.view(g.live_view())
        self.assertEqual([], self.ends(log))
        self.assertEqual(('Channel backup written', [NOT_SENT, AFTER_YES],
                          [('retry', 'Yes, open the channel'), ('cancel', 'Cancel opening')]), written)
        self.assertEqual(('Backup not saved', NO_FILE, ['retry', 'manual', 'cancel']),
                         (failed[0], failed[1][1], [a for a, _t in failed[2]]))
        self.phone.how.clear()
        g.act('retry', '')
        self.assertTrue(await self.until(task.done))
        self.assertEqual(['broadcast'], self.ends(log))

    async def test_too_old_and_no_place_left(self):
        """nothing is saved anywhere, with «Share manually» too"""
        lw, b, g, chan, log, task = await self.held(hours=25, delays=(H.LATER,))
        got = []
        for manual in (False, True):
            update_store(lw.wallet.db, lambda st: st.update(places=[], manual=manual))
            title, lines, buttons = self.view(g.live_view())
            got.append((title, lines, [a for a, _t in buttons]))
        self.assertEqual([('Backup not saved', [NOT_SENT], ['retry', 'manual', 'cancel'])] * 2, got)
        await self.end(g, task)

    async def test_the_row_of_the_tab(self):
        lw, b, g, chan, log = await self.row('words, 25 h', 25)
        cid = chan.channel_id
        name = b._node_alias(cid)
        v = b.state_view()
        failing = v.title, v.tone, [x['action'] for x in v.buttons]
        self.phone.how.clear()
        self.assertTrue(await self.until(lambda: self.holds(lw, chan)))
        await asyncio.sleep(0.3)
        v = b.state_view()
        self.assertEqual((f'The channel with {name} is waiting for its backup', 'error',
                          ['gate_retry', 'gate_manual', 'gate_cancel']), failing)
        self.assertEqual((f'Channel backup written · {name}', 'warn', [NOT_SENT, AFTER_YES],
                          [('gate_retry', 'Yes, open the channel'), ('gate_cancel', 'Cancel opening')]),
                         (v.title, v.tone, v.lines, [(x['action'], x['text']) for x in v.buttons]))
        self.assertEqual([], self.ends(log))
        g.act('gate_retry', cid.hex())
        self.assertTrue(await self.until(lambda: self.ends(log) == ['broadcast']))


class TestTheNotesReachTheScreen(H._Openings):
    async def test_a_missing_file_on_the_page_and_in_the_badge(self):
        lw, b = await self.written_wallet((H.LATER, 60.0))
        g = self.gate(lw, b)
        b.beginEdit()
        got = []
        for answer in (H.NULL, H.SILENT):
            self.phone.how['backup.txt'] = [answer]
            await self.press(b)
            self.assertTrue(await self.until(lambda: b._draft['places'][0]['error'] == 'io'))
            badge = g.badge
            got.append((b.draftPlaces[0]['status'].split('\n')[0].split(' · last')[0], badge['tone'], badge['line']))
        b.cancelEdit()
        self.assertEqual([(UNCHECKED, 'noaccess', 'No access to backup.txt'),
                          ('Not checked: no answer', 'calm', 'backup.txt · updates by itself')], got)


class TestServicesOnThePage(H.D._Offline):
    async def test_no_services(self):
        lw, _m, _t, b = await self.written_wallet(delays=(H.LATER,))
        self.glue.mode = H.UNAVAILABLE
        await self.press(b)
        b.beginEdit()
        status = b.draftPlaces[0]['status'].split('\n')[0]
        b.cancelEdit()
        self.assertEqual(NO_SERVICES, status)


class TestAPlaceThatWasRead(H._Heals):
    async def test_it_is_not_a_failed_check(self):
        got = {}
        for name in ('older', 'empty'):
            lw, b = await self.written_wallet((H.LATER, 60.0))
            path = os.path.join(self.dir, 'backup.txt')
            with open(path, 'rb') as f:
                old = f.read()
            chan = self.new_state(lw, 1)
            self.assertTrue(await self.until(
                lambda: chan.channel_id.hex() in self.place(lw)['written_ids'] and 'f1' in b._verified))
            with open(path, 'wb') as f:
                f.write(old if name == 'older' else b'')
            self.phone.writes['backup.txt'] = [H.NO_PFD]
            self.assertEqual('io', await self.press(b))
            got[name] = b.state_view().lines[0]
            b.stop(join=3)
        self.assertEqual([], [n for n, line in got.items() if line == UNCHECKED], got)

    async def test_that_stays_known_until_our_copy_is_back(self):
        """an older copy is read and the write fails; then the provider is silent: the last look that told anything still counts,
        in the card, the row with its frame and the channel's own page. Then the provider is there again, and silent once more"""
        lw, b = await self.written_wallet((H.LATER, 60.0))
        path = os.path.join(self.dir, 'backup.txt')
        with open(path, 'rb') as f:
            old = f.read()
        chan = self.new_state(lw, 1)
        self.assertTrue(await self.until(
            lambda: chan.channel_id.hex() in self.place(lw)['written_ids'] and 'f1' in b._verified))

        def says():
            row = b.places[0]
            return (b.state_view().lines[0], row['status'].split(' · last')[0], row['trouble'],
                    b.detailsFor(chan.channel_id.hex()).split('\n')[0])
        got = []
        with open(path, 'wb') as f:
            f.write(old)
        self.phone.writes['backup.txt'] = [H.NO_PFD]
        await self.press(b)
        got.append(says())
        self.phone.how['backup.txt'] = [H.SILENT]
        await self.press(b)
        got.append(says())
        self.phone.how.clear()
        self.phone.writes.clear()
        await self.press(b)
        self.assertTrue(await self.until(lambda: 'f1' in b._verified))
        self.assertEqual({}, b.place_notes())
        self.phone.how['backup.txt'] = [H.SILENT]
        await self.press(b)
        got.append(says())
        self.assertEqual([(CHANGED, 'Could not write', True, 'Not in the backup yet')] * 2
                         + [(UNCHECKED, 'Not checked: no answer', False, UNCHECKED)], got)
        self.assertEqual(1, len(b.detailsFor(chan.channel_id.hex()).split('\n')))   # and no «State not written since …»


class TestWhatWasReadBeforeAWrite(H._Heals):
    """what the card and the row say when a write fails depends on what was read before it, not on the write; our current copy is
    not written again (BR-801)"""

    async def _ready(self):
        lw, b = await self.written_wallet((H.LATER, 60.0))
        self.path = os.path.join(self.dir, 'backup.txt')
        older = self._read()
        self.chan = self.new_state(lw, 1)
        self.assertTrue(await self.until(
            lambda: self.chan.channel_id.hex() in self.place(lw)['written_ids'] and 'f1' in b._verified))
        return lw, b, older

    def _read(self) -> bytes:
        with open(self.path, 'rb') as f:
            return f.read()

    def _write(self, data: bytes) -> None:
        with open(self.path, 'wb') as f:
            f.write(data)

    def _says(self, b):
        row = b.places[0]
        return b.state_view().lines[0], row['status'].split(' · last')[0], row['trouble']

    async def _failed_write(self, lw, b, how):
        """the provider answers, the file is read; then: the write is refused, or hangs, or cannot be read back"""
        self.phone.how.clear()
        if how == 'refused':
            self.phone.writes['backup.txt'] = [H.NO_PFD]
            self.assertEqual('io', await self.press(b))
        elif how == 'no read-back':
            self.phone.how['backup.txt'] = [None, H.SILENT]
            self.assertEqual('io', await self.press(b))
        else:
            self.phone.hang_write.clear()
            b.request_write(['f1'])
            self.assertTrue(await self.until(lambda: self.error(lw) == 'timeout'))
        said, self.in_the_file = self._says(b), self._read()
        self.phone.hang_write.set()
        b.stop(join=3)
        self.phone.how.clear()
        self.phone.writes.clear()
        return said

    async def test_our_current_copy(self):
        """BR-801: it is not written again, so there is no write to refuse or to hang, and nothing to empty"""
        got = {}
        for how in ('refused', 'hangs'):
            lw, b, _older = await self._ready()
            current = self._read()
            self.phone.how['backup.txt'] = [H.SILENT]     # a failed look: the next job is a write
            await self.press(b)
            silent = self._says(b)
            opens = len(self.phone.opens)
            self.phone.how.clear()
            self.phone.writes['backup.txt'] = [H.NO_PFD]
            if how == 'hangs':
                self.phone.hang_write.clear()
            error = await self.press(b)
            self.assertTrue(await self.until(lambda: 'f1' in b._verified))
            got[how] = (silent, error, b.state_view().title, [mode[0] for _name, mode, _t in self.phone.opens[opens:]],
                        self._read() == current, self.error(lw))
            self.phone.hang_write.set()
            b.stop(join=3)
            self.phone.writes.clear()
        self.assertEqual(dict.fromkeys(got, ((UNCHECKED, 'Not checked: no answer', False), None, 'Channel backup written', ['r'], True, None)),
                         got)

    async def test_an_older_copy(self):
        got = {}
        for how in ('refused', 'hangs', 'no read-back'):
            lw, b, older = await self._ready()
            self._write(older)
            got[how] = await self._failed_write(lw, b, how)
        self.assertEqual(dict.fromkeys(got, (CHANGED, 'Could not write', True)), got)

    async def test_an_older_copy_then_ours_again(self):
        """an older copy is read, the write is refused; then somebody else (a sync) brings our copy back, which is read before
        the next write is refused"""
        lw, b, older = await self._ready()
        current = self._read()
        self._write(older)
        self.phone.writes['backup.txt'] = [H.NO_PFD]
        await self.press(b)
        before = self._says(b)
        self._write(current)
        await self.press(b)
        self.assertEqual([(CHANGED, 'Could not write', True), (UNCHECKED, 'Not checked: no answer', False)], [before, self._says(b)])

    async def test_something_else_is_read_back(self):
        """an older copy is read, the write goes through, then somebody else (a sync) empties the file: that was read last"""
        _lw, b, older = await self._ready()
        self._write(older)
        real = self.docs.write_truncate

        def write_truncate(uri, data):
            real(uri, data)
            self._write(b'')
        self.docs.write_truncate = write_truncate
        self.assertEqual('io', await self.press(b))
        self.assertEqual((b'', (CHANGED, 'Could not write', True)), (self._read(), self._says(b)))
