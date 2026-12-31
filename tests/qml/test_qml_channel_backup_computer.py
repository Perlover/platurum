"""Platurum on a computer: the channel backup there. One switch, platurum_messages.on_computer(), off in every other file.

- TestTheFile: «Share» saves a file and reads it back; every way it can fail, said in words.
- TestTheOpening: «Save manually» of an opening that waits: the question comes only of a file that holds the channel, «Yes» needs it.
- TestNotAPlace: «Share manually» alone lets no opening go, in the three ways it could, and each has a way out.
- TestOnThisDevice: a file is on this computer until the person says it is copied elsewhere.
- TestTheWords: the words of a computer, and those of a phone letter by letter.
- TestTheDot: the dot of the tab agrees with the card. TestTheBadge: the window of an opening tells of a file that is not written.
- TestTheQuit, TestTheGap: a change that no round has seen yet is in the file when the program ends; a wallet with nothing to give holds nothing.
- TestTheSwitch: off in a fresh process.

Behaviour: the real QEChannelBackup and QEChannelGate over real channels and real files; the end of an opening is the recorder of
test_qml_channel_backup_writer. The file is read by the core's own parser. The expected texts are typed here. Every wait is a hang
guard; where the end of a wait is the subject, the product's own limit is set to an hour.

Not measured here: the file window of the system, a real network folder."""
import asyncio
import os
import re
import subprocess
import sys
import threading
import time
import types
from unittest import mock

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication

from electrum import util
from electrum.util import InvalidPassword
from electrum.gui.qml import install_build_extensions, platurum_messages, qeapp, qechannelrestore, qechanneldetails, qecloud, qesaf
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qechannelgate as gm
from electrum.gui.qml.qechannelbackup import Package, WalletStopped, update_store

from . import test_qml_calm_copy as C
from . import test_qml_channel_backup_writer as W

HOUR = 3600.0
CID = b'\x01' * 32
H1, H2 = b'\x11' * 32, b'\x22' * 32
SENT_NOT = 'The opening transaction has not been sent yet: your funds have not moved.'
QUESTION = 'Is the saved file kept outside this computer?'
LACKS = 'The saved file does not hold this channel. Save it again.'
NO_DRIVE = 'This version of the app has no Google Drive. Save the backup to a file.'
WHY = {
    'locked': 'The backup was not saved: the wallet is locked.',
    'held': 'The wallet writes its backup to this file by itself. Choose another file.',
    'not empty': 'The backup was not saved: this file is not empty. Choose another name.',
    'no access': 'The backup was not saved: no access to the file.',
    'differs': 'The backup was not saved: the file does not hold what was written to it.',
    'cut': 'The backup was not saved: the file does not hold what was written to it.',
    'io': 'The backup was not saved: the file could not be written.',
}


def tearDownModule():
    assert platurum_messages.on_computer() is False, 'the switch was left on'


def on_a_computer(case):
    case.addCleanup(platurum_messages.set_on_computer, False)
    platurum_messages.set_on_computer(True)


class Files(W._Docs):
    """the documents of a computer: a file is written only over what was read of it last"""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.read_since = set()
        self.how = {}      # file name -> 'io' | 'cut': half of it is there | 'differs': its length is right, its bytes are not
        self.hold = {}     # file name -> its reads wait for this event
        self.threads_done = 0

    def read(self, uri, max_bytes):
        go = self.hold.get(os.path.basename(self.path_of(uri)))
        if go is not None:
            go.wait(60)
        data = super().read(uri, max_bytes)
        self.read_since.add(uri)
        return data

    def write_truncate(self, uri, data):
        name = os.path.basename(self.path_of(uri))
        if uri not in self.read_since or self.how.get(name) == 'io':
            raise qesaf.DocumentIOError('not read since it was written' if uri not in self.read_since else 'refused')
        self.read_since.discard(uri)
        super().write_truncate(uri, data)
        if self.how.get(name) in ('cut', 'differs'):
            with open(self.path_of(uri), 'r+b') as f:
                if self.how[name] == 'cut':
                    f.truncate(len(data) // 2)
                else:
                    f.write(b'\0' * len(data))

    def thread_done(self):
        self.threads_done += 1
        super().thread_done()


class _Computer(W._Case):
    maxDiff = None
    recorder, gate, opening, ends, live, restart = (getattr(W.TestTheOpenGate, n) for n in (
        'recorder', 'gate', 'opening', 'ends', 'live', 'restart'))

    async def asyncSetUp(self):
        await super().asyncSetUp()
        on_a_computer(self)
        self.told = []
        controller = types.SimpleNamespace(userNotify=types.SimpleNamespace(emit=lambda _w, text: self.told.append(text)))
        for patch in (mock.patch.object(W, '_Docs', Files), mock.patch.object(qeapp.QEAppController, 'instance', controller)):
            patch.start()
            self.addCleanup(patch.stop)

    def in_file(self, lw, name):
        """the channels the file holds"""
        with open(os.path.join(self.dir, name), 'rb') as f:
            return lw.read_channel_backup_place(f.read()).ids

    def choose(self, b, name, content=None):
        """the window's next answer; None: it is closed. The file is there, empty, as the documents of a computer make it"""
        path = None if name is None else os.path.join(self.dir, name)
        if path is not None and (content is not None or not os.path.exists(path)):
            self.file(name, content or b'')
        b.documents.next_create = lambda _name: None if path is None else qesaf.PlainDocuments.uri_for(path)

    async def settled(self, seconds=0.4):
        """nothing more comes"""
        await self.until(lambda: False, timeout=seconds)

    def prepare(self, b, how):
        """the file window answers with a file that fails so; its name"""
        name = how.replace(' ', '-') + '.txt'
        self.choose(b, name, b'something of the person' if how == 'not empty' else b'')
        if how == 'no access':
            b.documents.fail.add(name)
        elif how in ('io', 'cut', 'differs'):
            b.documents.how[name] = how
        elif how == 'held':
            self.add_place(b, os.path.join(self.dir, name), pid='f9')
        return name

    def add_place(self, lw, path, **kw):
        super().add_place(lw if hasattr(lw, 'channels') else lw.lnworker, path, **kw)


class TestTheFile(_Computer):

    async def wallet(self):
        lw = self.alice()
        mine, _theirs = self.pair(lw, own=True)
        b = self.make(lw, Files(self.dir))
        await self.until(lambda: b._first_round_done)
        return lw, b, mine.channel_id

    async def test_it_is_written_read_back_and_recorded(self):
        lw, b, cid = await self.wallet()
        self.choose(b, 'mine.txt')
        b.share()
        self.assertTrue(await self.until(lambda: self.store(lw)['shared_ids']))
        self.assertEqual(({cid}, [cid.hex()], [], 1), (set(self.in_file(lw, 'mine.txt')), self.store(lw)['shared_ids'], self.told,
                                                       b.documents.threads_done))

    async def test_the_window_closed(self):
        lw, b, _cid = await self.wallet()
        self.choose(b, None)
        b.share()
        await self.settled()
        self.assertEqual(([], None, [], set()), (self.store(lw)['shared_ids'], self.store(lw)['shared_ts'], self.told,
                                                 b.documents.persisted))

    async def test_every_failure_says_why_and_records_nothing(self):
        for how in ('not empty', 'no access', 'io', 'cut', 'differs', 'held'):
            with self.subTest(how):
                lw, b, _cid = await self.wallet()
                self.told.clear()
                name = self.prepare(b, how)
                uri = qesaf.PlainDocuments.uri_for(os.path.join(self.dir, name))
                b.share()
                self.assertTrue(await self.until(lambda: self.told))
                await self.settled(0.2)
                self.assertEqual(([WHY[how]], [], False, how != 'held'),
                                 (self.told, self.store(lw)['shared_ids'], uri in b.documents.persisted, uri in b.documents.released))
                if how == 'not empty':
                    with open(os.path.join(self.dir, name), 'rb') as f:
                        self.assertEqual(b'something of the person', f.read())
                b.stop(join=3)

    async def test_a_file_of_the_draft_and_one_just_unticked(self):
        """both may be written by the wallet any moment: refused like a place"""
        lw, b, _cid = await self.wallet()
        for name, holds in (('draft.txt', lambda p: b._draft['places'].append(p)), ('off.txt', lambda p: b._unticked.update(f8=p))):
            with self.subTest(name):
                self.told.clear()
                b.beginEdit()
                self.choose(b, name)
                holds(dict(cbm.PLACE_DEFAULTS, id='f8', uri=qesaf.PlainDocuments.uri_for(os.path.join(self.dir, name)), existing=False))
                b.share()
                await self.settled(0.3)
                self.assertEqual(([WHY['held']], [], b''), (self.told, self.store(lw)['shared_ids'],
                                                            open(os.path.join(self.dir, name), 'rb').read()))
                b._unticked.clear()
                b.cancelEdit()

    async def test_a_locked_wallet_before_the_window_and_during_it(self):
        lw, b, cid = await self.wallet()
        asked = []
        real = b.documents.create
        b.documents.create = lambda *a: (asked.append(1), real(*a))
        answers = [(None, frozenset({cid}))]
        with mock.patch.object(b, '_share_now', lambda: answers.pop(0)):
            b.share()
            before = asked[:], self.told[:]
            answers[:] = ('text', frozenset({cid})), (None, frozenset({cid}))
            self.choose(b, 'late.txt')
            b.share()
        await self.settled(0.2)
        self.assertEqual((([], [WHY['locked']]), [1], [WHY['locked']] * 2, []), (before, asked, self.told, self.store(lw)['shared_ids']))

    async def test_a_locked_wallet(self):
        """the way it really is: the text cannot be made"""
        lw, b, _cid = await self.wallet()
        asked, real = [], b.documents.create
        b.documents.create = lambda *a: (asked.append(1), real(*a))
        with mock.patch.object(lw, 'export_channel_backup_records', side_effect=InvalidPassword()):
            b.share()
        await self.settled(0.2)
        self.assertEqual(([], [WHY['locked']]), (asked, self.told))

    async def test_the_wallet_is_gone_when_the_folder_answers(self):
        lw, b, _cid = await self.wallet()
        b.documents.hold['stuck.txt'] = go = threading.Event()
        self.addCleanup(go.set)
        self.choose(b, 'stuck.txt')
        raised = []
        with mock.patch.object(threading, 'excepthook', lambda a: raised.append(repr(a.exc_value))):
            b.save_as()
            saving = [t for t in threading.enumerate() if t.name == 'channel-backup-save-as']
            b.stop(join=3)
            self.objects.remove(b)
            sip.delete(b)
            go.set()
            self.assertTrue(await self.until(lambda: not saving[0].is_alive()))
        self.assertEqual((1, []), (len(saving), raised))

    async def test_a_wallet_that_stopped_raises_nothing(self):
        lw, b, cid = await self.wallet()
        with mock.patch.object(b, 'record_shared', side_effect=WalletStopped()):
            b._on_saved('file:///x', None, frozenset({cid}), '')
        with mock.patch.object(b, 'share_file_name', side_effect=RuntimeError('anything')):
            b.share()
        self.assertEqual([WHY['io']], self.told)

    async def test_a_folder_that_does_not_answer(self):
        """the read of the first file hangs: the call returns, the main thread goes on, a second file is saved; then the first one, late"""
        lw, b, cid = await self.wallet()
        b.documents.hold['stuck.txt'] = go = threading.Event()
        self.addCleanup(go.set)
        saved = []
        for name in ('stuck.txt', 'good.txt'):
            self.choose(b, name)
            b.save_as(lambda ids, why, name=name: saved.append((name, set(ids), why)))
        self.assertTrue(await self.until(lambda: saved))
        first = saved[:]
        go.set()
        self.assertTrue(await self.until(lambda: len(saved) == 2))
        self.assertEqual(([('good.txt', {cid}, '')], [('good.txt', {cid}, ''), ('stuck.txt', {cid}, '')], {cid}),
                         (first, saved, set(self.in_file(lw, 'stuck.txt'))))

    async def test_what_the_pages_ask(self):
        lw, b, _cid = await self.wallet()
        g = self.gate(lw, b, 0.4)
        got = {}
        for on in (True, False):
            platurum_messages.set_on_computer(on)
            got[on] = b.shareWritesFile, g.shareText
        self.assertEqual({True: (True, 'Save the backup to a file'), False: (False, 'Share the backup')}, got)


class _Openings(_Computer):
    KINDS = ('live', 'held')

    async def waits(self, kind, *, manual=False, wait=0.4):
        """an own opening without a place: in its window (live), or in its row after a restart (held)"""
        lw = self.alice()
        if kind == 'live':
            chan, b, g, _docs, log = await self.opening(lw, places=(), manual=manual, wait=wait)
            task = await self.live(g, chan)
        else:
            if manual:
                update_store(lw.wallet.db, lambda st: st.update(manual=True))
            chan, b, g, log, patches = await self.restart(lw, since_ago=3600, places=())
            for p in patches:
                self.addCleanup(p.stop)
            task = None
        o = types.SimpleNamespace(kind=kind, lw=lw, chan=chan, cid=chan.channel_id, b=b, g=g, log=log, task=task)
        self.assertTrue(await self.until(lambda: self.view(o)[0] == 'waits'), self.view(o))
        return o

    def view(self, o):
        """(waits | asks | '', the lines, the buttons), of the window or of the row"""
        if o.kind == 'live':
            v = o.g.live_view()
            state, lines, buttons = {'backup_failed': 'waits', 'ask_sent': 'asks'}.get(v['state'], v['state']), list(v['lines']), v['buttons']
            if state == 'asks':
                lines = [v['title']] + lines
        else:
            v = o.b.state_view()
            buttons = [dict(x, action=x['action'].removeprefix('gate_')) for x in v.buttons]
            actions, lines = [x['action'] for x in buttons], list(v.lines)
            state = '' if v.number != 1 else 'asks' if 'yes' in actions else 'waits'
        return state, lines, [x['action'] for x in buttons]

    async def act(self, o, action):
        o.g.act(action if o.kind == 'live' else 'gate_' + action, o.cid.hex())
        await self.settled(0.1)

    async def over(self, o):
        o.g.stop()
        if o.task is not None:
            await asyncio.gather(o.task, return_exceptions=True)
        o.b.stop(join=3)


WAITS = ['retry', 'manual', 'cancel']


class TestTheOpening(_Openings):

    async def test_a_saved_file_the_question_and_yes(self):
        for kind in self.KINDS:
            with self.subTest(kind):
                o = await self.waits(kind)
                await self.act(o, 'yes')               # nothing is saved yet
                self.choose(o.b, f'{kind}.txt')
                await self.act(o, 'manual')
                self.assertTrue(await self.until(lambda: self.view(o)[0] == 'asks'))
                asked = self.view(o), self.ends(o.log), self.store(o.lw)['shared_ids'], set(self.in_file(o.lw, f'{kind}.txt'))
                await self.act(o, 'yes')
                self.assertTrue(await self.until(lambda: self.ends(o.log)))
                self.assertEqual((('asks', [QUESTION, 'The opening transaction goes to the network only after your “Yes”.'],
                                   ['yes', 'no']), [], [], {o.cid}), asked)
                self.assertEqual((['broadcast'], [o.cid.hex()]), (self.ends(o.log), self.store(o.lw)['shared_ids']))
                await self.over(o)

    async def test_every_failure_is_a_line_and_the_buttons_stay(self):
        for kind in self.KINDS:
            o = await self.waits(kind)
            for how in ('closed', 'not empty', 'no access', 'io', 'cut', 'differs', 'locked', 'held'):
                with self.subTest(kind, how=how):
                    if how == 'closed':
                        self.choose(o.b, None)
                    elif how != 'locked':
                        self.prepare(o.b, how)
                    with mock.patch.object(o.b, '_share_now', (lambda: (None, frozenset({o.cid}))) if how == 'locked'
                                           else o.b._share_now):
                        await self.act(o, 'manual')
                        if how != 'closed':
                            self.assertTrue(await self.until(lambda: WHY[how] in self.view(o)[1]), self.view(o))
                    await self.act(o, 'yes')
                    state, lines, buttons = self.view(o)
                    said = [x for x in lines if x in WHY.values()]
                    self.assertEqual(('waits', [] if how == 'closed' else [WHY[how]], SENT_NOT, WAITS), (state, said, lines[-1], buttons))
            self.assertEqual(([], [], []), (self.ends(o.log), self.store(o.lw)['shared_ids'], self.told))
            await self.over(o)

    async def test_a_file_without_this_channel(self):
        """not asked about; and a «Yes» that comes all the same puts the buttons back"""
        for kind in self.KINDS:
            with self.subTest(kind):
                o = await self.waits(kind)
                self.choose(o.b, f'{kind}-other.txt')
                with mock.patch.object(o.b, '_share_now', lambda: ('some text', frozenset({CID}))):
                    await self.act(o, 'manual')
                    self.assertTrue(await self.until(lambda: LACKS in self.view(o)[1]), self.view(o))
                got = [self.view(o)]
                gate = o.g._gate(o.cid)
                gate.not_saved, gate.phase, gate.share_ids = '', 'ask_sent', frozenset({CID})
                self.assertEqual('asks', self.view(o)[0])
                await self.act(o, 'yes')
                got.append(self.view(o))
                self.assertEqual([('waits', [LACKS, SENT_NOT], WAITS)] * 2, got)
                self.assertEqual(([], []), (self.ends(o.log), self.store(o.lw)['shared_ids']))
                await self.over(o)

    async def test_no_round_can_make_its_package(self):
        """the state of another channel cannot be read, so nothing is written by itself, and the last package is older than this channel:
        the file saved by hand holds it, and is enough"""
        lw = self.alice()
        with mock.patch.object(lw, 'wallet_channel_state_records', side_effect=RuntimeError('a broken record')):
            chan, b, g, _docs, log = await self.opening(lw)
            o = types.SimpleNamespace(kind='live', lw=lw, cid=chan.channel_id, b=b, g=g, log=log, task=await self.live(g, chan))
            self.assertTrue(await self.until(lambda: self.view(o)[0] == 'waits'))
            self.assertNotIn(o.cid, b.package().ids)
            self.choose(b, 'by-hand.txt')
            await self.act(o, 'manual')
            self.assertTrue(await self.until(lambda: self.view(o)[0] == 'asks'), self.view(o))
            await self.act(o, 'yes')
            self.assertTrue(await self.until(lambda: self.ends(log)))
        self.assertEqual((['broadcast'], {o.cid}), (self.ends(log), set(self.in_file(lw, 'by-hand.txt'))))

    async def test_a_place_that_does_not_answer(self):
        """named by its name: on a computer the provider of a file is its whole path"""
        got = {}
        for on in (True, False):
            platurum_messages.set_on_computer(on)
            lw = self.alice()
            b = self.make(lw)
            g = self.gate(lw, b, 0.4)
            place = dict(cbm.PLACE_DEFAULTS, id='f1', uri='file:///home/x/a.txt', name='a.txt', provider='/home/x/a.txt')
            got[on] = g._reason(place, 'io')
        self.assertEqual({True: 'a.txt does not answer.', False: '/home/x/a.txt does not answer.'}, got)

    async def test_a_reason_goes_with_the_next_try(self):
        """after a failure: the window is closed this time, or «Retry» is pressed: the old reason is not said again"""
        for kind in self.KINDS:
            for then in ('closed', 'retry'):
                with self.subTest(kind, then=then):
                    o = await self.waits(kind)
                    self.prepare(o.b, 'no access')
                    await self.act(o, 'manual')
                    self.assertTrue(await self.until(lambda: WHY['no access'] in self.view(o)[1]))
                    if then == 'closed':
                        self.choose(o.b, None)
                    await self.act(o, 'manual' if then == 'closed' else 'retry')
                    await self.settled(0.3)
                    self.assertNotIn(WHY['no access'], self.view(o)[1])
                    await self.over(o)

    async def test_a_late_answer(self):
        """the folder answers after a minute: good while the opening waits; its failure takes back no question already asked"""
        o = await self.waits('live')
        for name in ('late.txt', 'late-bad.txt'):
            o.b.documents.hold[name] = threading.Event()
            self.addCleanup(o.b.documents.hold[name].set)
            self.choose(o.b, name)
            await self.act(o, 'manual')
        o.b.documents.how['late-bad.txt'] = 'io'
        await self.settled(0.3)
        got = [self.view(o)[0]]
        for name in ('late.txt', 'late-bad.txt'):
            o.b.documents.hold[name].set()
            await self.settled()
            got.append(self.view(o)[0])
        await self.act(o, 'yes')
        self.assertTrue(await self.until(lambda: self.ends(o.log)))
        self.assertEqual((['waits', 'asks', 'asks'], ['broadcast']), (got, self.ends(o.log)))


class TestNotAPlace(_Openings):

    async def out(self, o, way):
        """the opening goes: a place is added and written, or a file is saved and «Yes» said"""
        if way == 'a place':
            self.add_place(o.lw, self.file(f'{o.kind}-place.txt'), pid='f5')
            o.b.request_write()
        else:
            self.choose(o.b, f'{o.kind}-hand.txt')
            await self.act(o, 'manual')
            self.assertTrue(await self.until(lambda: self.view(o)[0] == 'asks'), self.view(o))
            await self.act(o, 'yes')
        self.assertTrue(await self.until(lambda: self.ends(o.log)), self.view(o))
        self.assertEqual(['broadcast'], self.ends(o.log))
        await self.over(o)

    async def test_it_is_ticked_and_there_is_no_place(self):
        """said at once: the gate's own wait is an hour"""
        for kind in self.KINDS:
            for way in ('a place', 'a file'):
                with self.subTest(kind, way=way):
                    o = await self.waits(kind, manual=True, wait=HOUR)
                    title = o.g.live_view()['title'] if kind == 'live' else 'Backup not saved'
                    await self.settled()
                    self.assertEqual(([], 'Backup not saved', ('waits', [SENT_NOT], WAITS)), (self.ends(o.log), title, self.view(o)))
                    await self.out(o, way)

    async def test_the_last_place_is_taken_away_meanwhile(self):
        for kind in self.KINDS:
            for way in ('a place', 'a file'):
                with self.subTest(kind, way=way):
                    o = await self.waits(kind, manual=True)
                    name = f'{kind}-bad.txt'
                    o.b.documents.fail.add(name)
                    self.add_place(o.lw, self.file(name), pid='f1')
                    o.b.request_write()
                    self.assertTrue(await self.until(lambda: self.place(o.lw)['error'] == 'no_access'))
                    o.b.beginEdit()
                    o.b.removeDraftPlace('f1')
                    o.b.commitIfValid()
                    o.b.cancelEdit()
                    await self.act(o, 'retry')
                    await self.settled()
                    self.assertEqual(([], [], ('waits', [SENT_NOT], WAITS)), (self.store(o.lw)['places'], self.ends(o.log), self.view(o)))
                    await self.out(o, way)

    async def test_what_it_still_decides(self):
        """a wallet without keys has no other choice: it may begin, as on a phone"""
        lw = self.alice()
        self.pair(lw, own=True)
        update_store(lw.wallet.db, lambda st: st.update(manual=True))
        b = self.make(lw)
        g = self.gate(lw, b, 0.4)
        got = {}
        for on in (True, False):
            platurum_messages.set_on_computer(on)
            for nokeys in (False, True):
                with mock.patch.object(b, 'nokeys', lambda: nokeys):
                    b.beginEdit()
                    got[on, nokeys] = b.place_chosen(), g.badge['chosen'], b.draftValid, g.badge['line'][:11], g.manualTicked
                    b.cancelEdit()
        self.assertEqual({(True, False): (False, False, False, 'First choos', False), (True, True): (True, True, True, 'Save manual', False),
                          (False, False): (True, True, True, 'Share manua', True), (False, True): (True, True, True, 'Share manua', True)}, got)

    async def test_the_card_offers_a_place(self):
        got = {}
        for on in (True, False):
            platurum_messages.set_on_computer(on)
            v = W.TestStates.view(self, [], manual=True)
            got[on] = v.number, v.buttons, 'The new channel has not been sent yet.' in v.lines
        self.assertEqual({True: (6, [{'action': 'protect', 'text': 'Protect'}], False),
                          False: (6, [{'action': 'share', 'text': 'Share'}], True)}, got)


class TestTheBadge(_Computer):

    async def test_a_file_that_is_not_written(self):
        """the window of an opening says before anything is chosen in it that the opening would wait; on a phone, as before"""
        waits = 'Opening will wait until the backup is written. Check the place or choose another.'
        got = {}
        for on in (True, False):
            platurum_messages.set_on_computer(on)
            for error in (None, 'io', 'timeout', 'gone'):
                place = dict(cbm.PLACE_DEFAULTS, id='f1', uri='file:///a.txt', name='a.txt', error=error)
                b = gm.badge_view(dict(cbm.default_store(), places=[place]), nokeys=False)
                got[on, error] = b['chosen'], b['tone'], b['line'], b['sub']
        calm, gone = (True, 'calm', 'a.txt · updates by itself', ''), (True, 'noaccess', 'No access to a.txt', waits)
        unwritten = True, 'noaccess', 'a.txt', waits
        self.assertEqual({(True, None): calm, (True, 'io'): unwritten, (True, 'timeout'): unwritten, (True, 'gone'): gone,
                          (False, None): calm, (False, 'io'): calm, (False, 'timeout'): calm, (False, 'gone'): gone}, got)


class TestOnThisDevice(_Computer):

    async def test_a_file_is_here_until_the_person_says_otherwise(self):
        uris = {'file': 'file:///home/x/a.txt', 'content': 'content://org.nextcloud.documents/document/a.txt', 'cloud': 'drive:abc'}
        got = {}
        for on in (True, False):
            platurum_messages.set_on_computer(on)
            for kind, uri in uris.items():
                for synced in (None, False, True):
                    p = dict(id='f1', uri=uri, name='a.txt', synced=synced, written_hash=W.H1.hex(), written_ts=1,
                             written_ids=[W.CID1.hex()])
                    v = W.TestStates.view(self, [p])
                    p = dict(cbm.PLACE_DEFAULTS, **p)
                    row = cbm.QEChannelBackup._row_of(None, p, Package(W.H1, frozenset([W.CID1]), frozenset(), frozenset(), 1), {'f1'},
                                                      in_sheet=True)
                    page = cbm.QEChannelBackup._details_first(types.SimpleNamespace(_verified={'f1'}), W.CID1, [p])
                    got[on, kind, synced] = (v.number, 'The file “a.txt” is only on this computer.' in v.lines, row['local'],
                                             cbm.QEChannelBackup._new_place_ready(p), page.startswith('In the channel backup'))
        elsewhere = 8, False, False, True, True
        want = {(on, kind, synced): elsewhere for on in (True, False) for kind in uris for synced in (None, False, True)}
        want.update({(True, 'file', None): (6, True, True, False, False), (True, 'file', False): (6, True, True, True, False),
                     (True, 'file', True): (8, False, True, True, True)})
        self.assertEqual(want, got)


class TestTheDot(_Computer):

    async def test_a_file_without_an_answer(self):
        """the dot of the tab agrees with the card: it goes out once a file is outside this computer"""
        got = {}
        for on in (True, False):
            platurum_messages.set_on_computer(on)
            for synced in (None, False, True):
                p = dict(cbm.PLACE_DEFAULTS, id='f1', uri='file:///a.txt', name='a.txt', synced=synced, written_hash=W.H1.hex())
                got[on, synced] = cbm.dot_settled(dict(cbm.default_store(), places=[p], dot=True), W.H1)
        self.assertEqual({(True, None): False, (True, False): False, (True, True): True, (False, None): True, (False, False): True,
                          (False, True): True}, got)


PHONE = {   # as they were before a computer had words of its own
    'nokeys': 'It has no private keys. Share the backup after each new channel.',
    'incoming': 'Until it is saved outside this phone, the funds in this channel can be lost with the phone; recovery from the words '
                'alone is not guaranteed.',
    'only here': 'The file “a.txt” is only on this phone.',
    'the channel page': 'Only on this phone',
    'too old': '2 channels added, but this backup is too old to get their funds back. Make a new backup on the old phone, if you still '
               'have it.',
    'copies': 'These copies were saved at the times shown above. If payments were sent or received on the old phone after that, or a copy '
              'had not left the phone yet (for example, without Wi-Fi), that copy is out of date. Then, if Kestrel comes back before the '
              'wallet takes the funds and notices it, it takes everything in that channel. If Kestrel is gone for good and has no '
              'watchtower, nobody can take them. Not sure? Wait instead: the wallet then asks Kestrel again while it is open, closes '
              'nothing while Kestrel answers, and closes the channels from these copies only at the deadline you choose (one day or '
              '7 days).',
    'window': 'This copy was saved on 2025-11-24 at 22:45. If payments were sent or received on the old phone after that moment, or the '
              'copy had not left the phone yet (for example, without Wi-Fi), the copy is out of date. Then, if Kestrel comes back before '
              'the wallet takes the funds and notices it, it takes everything in this channel, including your part shown above. If '
              'Kestrel is gone for good and has no watchtower, nobody can take them. Not sure? Choose Request Force-close instead: if '
              'Kestrel does not answer, the wallet offers to wait one day or 7 days, and asks Kestrel again meanwhile.',
    'copy': 'This copy was saved on 2025-11-24 at 22:45. If payments were sent or received on the old phone after that moment, or the copy '
            'had not left the phone yet (for example, without Wi-Fi), the copy is out of date. Then, if Kestrel comes back before the '
            'wallet takes the funds and notices it, it takes everything in this channel, including your part shown above. If Kestrel is '
            'gone for good and has no watchtower, nobody can take them. Not sure? Wait instead: the wallet then asks Kestrel again while '
            'it is open, closes nothing while Kestrel answers, and closes the channel from this copy only at the deadline you choose '
            '(one day or 7 days).',
    'lightning': "Your channels are backed up in the places you tick in Settings → Channel backup: the backup of your channels and of their "
                 "latest state, updated by the wallet itself. A new channel's backup is written there when you open it: the opening waits "
                 "until it is written, or until you confirm you saved it yourself, unless your seed words alone can find that channel. With "
                 "“Share manually” only, the wallet asks you to send the backup right after the opening. If you lose this phone, your seed "
                 "words and the backup in a place you ticked get your Lightning funds back: you can close a channel yourself, even if its "
                 "node does not answer, as long as that backup is up to date. A backup you send yourself only lets you ask the node to "
                 "close the channel.",
}


class TestTheWords(_Computer):

    def nine(self):
        """the texts of PHONE as the product makes them now"""
        view = lambda *a, **k: W.TestStates.view(self, *a, **k)  # noqa: E731
        here = dict(id='f1', uri='file:///a.txt', name='a.txt', local=True, synced=False, written_hash=W.H1.hex(), written_ts=1,
                    written_ids=[W.CID1.hex()])
        incoming = Package(W.H1, frozenset([W.CID1]), frozenset([W.CID1]), frozenset(), 1)
        choice = types.SimpleNamespace(_o=lambda: {'rows': [{'takes': True}, {'takes': True}], 'name': 'Kestrel'})
        at = int(time.mktime((2025, 11, 24, 22, 45, 0, 0, 0, -1)))
        return {
            'nokeys': view([], nokeys=True).lines[0],
            'incoming': view([dict(id='f1', name='a.txt', error='io')], package=incoming).lines[0],
            'only here': view([here]).lines[-1],
            'the channel page': cbm.QEChannelBackup._details_first(types.SimpleNamespace(_verified=set()), W.CID1, []),
            'too old': qechannelrestore.summary_lines([(i, CID, 'imported_cannot_sweep') for i in range(2)])[0]['text'],
            'copies': qechannelrestore.QESavedStateChoice.warning.fget(choice),
            'window': qechanneldetails.from_state_warning_text(at, 'Kestrel', window=True),
            'copy': qechanneldetails.from_state_warning_text(at, 'Kestrel'),
            'lightning': platurum_messages.message('MSG_LIGHTNING_WARNING'),
        }

    async def test_a_phone_says_what_it_said(self):
        platurum_messages.set_on_computer(False)
        self.assertEqual(PHONE, self.nine())

    async def test_how_many_channels(self):
        """one text for any number on a computer; on a phone the two forms it had"""
        got = {}
        for on in (True, False):
            platurum_messages.set_on_computer(on)
            got[on] = [qechannelrestore.summary_lines([(i, CID, 'imported_cannot_sweep') for i in range(n)]) for n in (1, 2)]
        computer = ('Channels added from a backup that is too old to get their funds back: {}. Make a new backup on the old device, if you '
                    'still have it.')
        phone = ('1 channel added, but this backup is too old to get its funds back. Make a new backup on the old phone, if you still have '
                 'it.', PHONE['too old'])
        self.assertEqual({True: [[{'tone': 'warn', 'text': computer.format(n)}] for n in (1, 2)],
                          False: [[{'tone': 'warn', 'text': t}] for t in phone]}, got)

    async def test_a_computer_speaks_of_a_computer(self):
        """every state of the card, of a place and of the page of a channel, the gate, the way back. Not here: what names a place of a
        phone (`second`, «Where»)"""
        texts = dict(self.nine())
        incoming = Package(W.H1, frozenset([W.CID1]), frozenset([W.CID1]), frozenset(), 1)
        errors = (None,) + tuple(cbm.PERMANENT) + tuple(cbm.TEMPORARY) + ('locked',)
        base = dict(id='f1', uri='file:///a.txt', name='a.txt', error_cid=W.CID1.hex(), error_node='02' * 33)
        written = dict(base, written_hash=W.H1.hex(), written_ts=1, written_ids=[W.CID1.hex()])
        other = dict(written, id='f2', uri='file:///b.txt', name='b.txt', synced=True)
        numbers = set()
        for error in errors:
            for kind, places in {'new': [dict(base, error=error)], 'written': [dict(written, error=error)],
                                 'two': [dict(written, error=error), other], 'none': []}.items():
                for more in ({}, {'package': incoming}, {'manual': True}, {'locked': True}, {'verified': set()}, {'nokeys': True}):
                    v = W.TestStates.view(self, places, **more)
                    numbers.add(v.number)
                    texts[error, kind, str(more)] = ' '.join([v.title] + v.lines + [x['text'] for x in v.buttons])
                for p in places:
                    p = dict(cbm.PLACE_DEFAULTS, **p)
                    for sheet in (True, False):
                        texts[error, kind, 'status', sheet] = cbm.place_status_text(p, incoming, {'f1'}, in_sheet=sheet)
                    texts[error, kind, 'page'] = cbm.QEChannelBackup._details_first(types.SimpleNamespace(_verified=set()), W.CID1, [p])
        shared = dict(cbm.default_store(), shared_ts=1)
        texts['by hand'] = ' '.join(cbm.backup_state(shared, incoming, nokeys=False, verified=set(), locked=False,
                                                     node_alias=lambda c: 'N').lines)
        for why in ('locked', 'held', 'not_empty', 'no_access', 'differs', 'io'):
            texts['not saved', why] = cbm.not_saved_text(why)
        for nokeys in (True, False):
            for places in ([], [other], [dict(written, error='gone')]):
                b = gm.badge_view(dict(cbm.default_store(), manual=True, places=places), nokeys=nokeys)
                texts['badge', nokeys, len(texts)] = b['line'] + b['sub']
        o = await _Openings.waits(self, 'live')
        for phase in ('saving', 'backup_failed', 'ask_sent'):
            o.g._gate(o.cid).phase = phase
            v = o.g.live_view()
            texts['gate', phase] = ' '.join([v['title']] + v['lines'] + [x['text'] for x in v['buttons']])
        texts['gate', 'share'], texts['gate', 'choose'] = o.g.shareText, o.g.noteChoose
        await _Openings.over(self, o)
        self.assertEqual({2, 3, 4, 5, 6, 7, 8}, numbers)
        self.assertEqual({}, {k: t for k, t in texts.items() if re.search(r'phone|android|google|wi-fi|send|sent manually|\bshare\b',
                                                                          t.replace(SENT_NOT, ''), re.I)})
        self.assertIn('Saved manually: ', texts['by hand'])

    async def test_a_place_in_google_drive(self):
        """a wallet that comes from a phone may bring one. The program has no Google Drive on a computer, and that is what it says in place
        of every line that would end with «only on this phone»"""
        self.addCleanup(qecloud.set_cloud, None)
        install_build_extensions()       # as at the start of the program
        self.assertFalse(qecloud.get_cloud().present)
        incoming = Package(W.H1, frozenset([W.CID1]), frozenset([W.CID1]), frozenset(), 1)
        lw = self.alice()
        g = self.gate(lw, self.make(lw), 0.4)
        base = dict(id='f1', uri='drive:abc', name='a.txt', error_cid=W.CID1.hex(), error_node='02' * 33)
        written = dict(base, written_hash=W.H1.hex(), written_ts=1, written_ids=[W.CID1.hex()])
        other = dict(written, id='f2', uri='file:///b.txt', name='b.txt', synced=True)
        texts, says = {}, {}
        for error in (None,) + tuple(cbm.PERMANENT) + tuple(cbm.TEMPORARY):
            for note in ((), ('unavailable',), ('unwritten',)):
                for kind, places in {'new': [dict(base, error=error)], 'written': [dict(written, error=error)],
                                     'two': [dict(written, error=error), other]}.items():
                    store = dict(cbm.default_store(), places=[dict(cbm.PLACE_DEFAULTS, **p) for p in places])
                    drive = store['places'][0]
                    for package in (incoming, Package(W.H1, frozenset([W.CID1]), frozenset(), frozenset(), 1)):
                        for verified in ({'f1', 'f2'}, set()):
                            v = cbm.backup_state(store, package, nokeys=False, verified=verified, locked=False,
                                                 node_alias=lambda c: 'N', notes={'f1': note})
                            texts[error, note, kind, len(texts)] = ' '.join([v.title] + v.lines)
                    badge = gm.badge_view(store, nokeys=False, notes={'f1': note})
                    texts[error, note, kind, 'badge'] = badge['line'] + badge['sub']
                    for sheet in (True, False):
                        texts[error, note, kind, sheet] = cbm.place_status_text(drive, incoming, {'f1'}, in_sheet=sheet, note=note)
                says[error, note] = {cbm._noaccess_line(drive, note), g._reason(drive, error)} | {
                    texts[error, note, 'two', sheet] for sheet in (True, False)}
        self.assertEqual({}, {k: t for k, t in texts.items() if re.search('phone|android', t, re.I)})
        self.assertEqual(dict.fromkeys(says, {NO_DRIVE}), says)

    view = _Openings.view


class _Quit(C._Payments):
    """stop_all runs on a thread of its own, as in test_qml_calm_copy"""
    quits, a_payment_waits = C.TestTheQuit.quits, C.TestTheQuit.a_payment_waits

    async def asyncSetUp(self):
        await super().asyncSetUp()
        on_a_computer(self)

    async def one(self):
        """a wallet with one place, all written, and nothing under way"""
        b = await self.ready(channels=1, places=('a.txt',), delays=(HOUR,) * 3)
        await self.at_rest(b)
        return b

    def new_channel(self, n=0x71):
        """an event that starts no urgent round"""
        mine, _theirs = self.pair(self.lw, own=True, seed=bytes([n]) * 32)
        util.trigger_callback('channel', self.lw.wallet, mine)
        return mine.channel_id

    def held(self):
        with open(os.path.join(self.dir, 'a.txt'), 'rb') as f:
            return self.lw.read_channel_backup_place(f.read()).ids


class TestTheQuit(_Quit):

    async def test_a_change_in_the_pause(self):
        """on a computer it is in the file; on a phone, as before, the next start writes it"""
        got = {}
        for on in (True, False):
            platurum_messages.set_on_computer(on)
            b = await self.one()
            b.debounce = HOUR
            cid = self.new_channel()
            await asyncio.sleep(0.2)
            waits = b._has_an_event()
            with mock.patch.object(cbm.QEChannelBackup, 'quit_wait', 30.0):
                await self.quits(deadline=60.0)
            got[on] = waits, cid in self.held(), [t.name for t in b.threads() if t.is_alive()]
        self.assertEqual({True: (True, True, []), False: (False, False, [])}, got)

    def stop_in(self, b, name):
        """the next call of this step of a round waits for the event; what it is called with is made already"""
        real, came, go = getattr(b, name), threading.Event(), threading.Event()
        self.addCleanup(go.set)

        def step(*a, **k):
            came.set()
            go.wait(60)
            return real(*a, **k)
        setattr(b, name, step)
        return came, go

    def release_at_the_quit(self, b, go):
        def wait():
            while b.open_until is None and not b._stopping.is_set():
                time.sleep(0.01)
            time.sleep(0.2)
            go.set()
        threading.Thread(target=wait, daemon=True).start()

    async def test_a_change_during_a_round(self):
        b = await self.one()
        came, go = self.stop_in(b, '_text_for')
        first = self.new_channel()
        self.assertTrue(await self.until(came.is_set))
        second = self.new_channel(0x72)       # the round has its package already
        self.release_at_the_quit(b, go)
        with mock.patch.object(cbm.QEChannelBackup, 'quit_wait', 30.0):
            await self.quits(deadline=60.0)
        self.assertEqual({self.pairs[0][0].channel_id, first, second}, set(self.held()))

    async def test_the_round_ends_while_the_quit_looks(self):
        """its job is on the way when the quit has already asked whether there is one"""
        b = await self.one()
        came, go = self.stop_in(b, '_text_for')
        cid = self.new_channel()
        self.assertTrue(await self.until(came.is_set))
        real = b._has_jobs

        def has_jobs():
            b._has_jobs = real
            was = real()
            go.set()
            end = time.monotonic() + 10
            while b._in_round and time.monotonic() < end:
                time.sleep(0.01)
            return was
        b._has_jobs = has_jobs
        self.docs.slow = 0.5     # (the writer is stopped before it writes, unless somebody waits for it)
        self.release_at_the_quit(b, go)
        with mock.patch.object(cbm.QEChannelBackup, 'quit_wait', 30.0):
            await self.quits(deadline=60.0)
        self.assertIn(cid, self.held())

    async def test_a_busy_disk(self):
        """the wallet's own file, saved before each copy, takes 2.5 s; the product's own limits. On a phone, as before, that is too long:
        the file keeps the `stale` state it has"""
        got = {}
        for on in (True, False):
            platurum_messages.set_on_computer(on)
            b = await self.a_payment_waits(places=('a.txt',), channels=1)
            real = self.lw.wallet.save_db

            def save_db():
                if threading.current_thread().name == 'channel-backup':
                    time.sleep(2.5)
                return real()
            with mock.patch.object(self.lw.wallet, 'save_db', save_db):
                await self.quits()
            got[on] = self.states_in(self.lw, os.path.join(self.dir, 'a.txt'))[self.pairs[0][0].channel_id].kind
        self.assertEqual({True: 'clean', False: 'stale'}, got)

    async def test_a_wallet_without_keys_is_not_waited_for(self):
        b = await self.one()
        b.debounce = HOUR
        self.new_channel()
        await asyncio.sleep(0.2)
        b.nokeys = lambda: True
        rounds = b.rounds_run
        with mock.patch.object(cbm.QEChannelBackup, 'quit_wait', HOUR), \
                mock.patch.object(cbm.QEChannelBackup, '_leave', side_effect=AssertionError('waited for')):
            await self.quits(deadline=HOUR)
        self.assertEqual(0, b.rounds_run - rounds)

    async def test_a_round_that_gives_nothing_ends_the_wait(self):
        """no package, or it raises: one round, and the quit (which would wait for an hour) goes on. The app is left once more during
        the round: one round more"""
        got = {}
        for step in ('_compute_on_loop', '_said'):
            for again in (False, True):
                b = await self.one()
                b.debounce = HOUR
                self.new_channel()
                await asyncio.sleep(0.2)
                rounds, calls = b.rounds_run, []

                def fails(*_a, **_k):
                    calls.append(1)
                    if again and len(calls) == 1:
                        b._leave()
                    raise RuntimeError('no package')
                setattr(b, step, fails)
                with mock.patch.object(cbm.QEChannelBackup, 'quit_wait', HOUR):
                    await self.quits(deadline=HOUR)
                got[step, again] = b.rounds_run - rounds
        self.assertEqual({('_compute_on_loop', False): 1, ('_compute_on_loop', True): 2, ('_said', False): 1, ('_said', True): 2}, got)

    async def test_the_program_is_only_left(self):
        """no quit: the leave whose round gave nothing is not forgotten, the next round answers it"""
        b = await self.one()
        real, b._compute_on_loop = b._compute_on_loop, mock.Mock(side_effect=RuntimeError('no package'))
        await self.a_round(b, b._leave)
        got = [b._leaves - b._leaves_out]
        b._compute_on_loop = real
        await self.a_round(b, b._dirty.set)
        got.append(b._leaves - b._leaves_out)
        self.assertEqual([1, 0], got)

    async def test_one_of_two_wallets(self):
        b = await self.one()
        b.debounce = HOUR
        cid = self.new_channel()
        idle = self.make(W.wallet_from_text(self, W.ELECTRUM_WORDS, passphrase='idle'))
        self.assertTrue(await self.until(lambda: idle.rounds_run and not idle._dirty.is_set() and not idle._in_round))
        await asyncio.sleep(0.2)
        rounds = idle.rounds_run
        with mock.patch.object(cbm.QEChannelBackup, 'quit_wait', 30.0):
            await self.quits(deadline=60.0)
        self.assertEqual((True, 0, 0), (cid in self.held(), idle.rounds_run - rounds, idle._leaves))


class TestTheGap(_Quit):
    """a round looks at the channels first, and later at the counter of the leaves; between the two a channel changes and the program is
    told to end. The limits of the quit are the product's own: 10 s and 12 s"""

    async def a_change_in_it(self, b, begin):
        """`begin` starts a round, which stops in the gap until the program is told to end; the channel that comes meanwhile"""
        real = b._said
        came, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)

        def said(*a, **k):
            b._said = real
            came.set()
            go.wait(60)
            return real(*a, **k)
        b._said = said
        begin()
        self.assertTrue(await self.until(came.is_set))
        cid = self.new_channel(0x72)
        leaves = b._leaves

        def release():
            while b._leaves == leaves:
                time.sleep(0.001)
            go.set()
        threading.Thread(target=release, daemon=True).start()
        return cid

    async def gap(self, slow):
        b = await self.one()
        first = []
        second = await self.a_change_in_it(b, lambda: first.append(self.new_channel(0x71)))
        if slow:
            compute = b._compute_on_loop
            b._compute_on_loop = lambda: (time.sleep(slow), compute())[1]
        await self.quits()
        return first[0] in self.held(), second in self.held()

    async def test_the_next_round_is_quick(self):
        self.assertEqual([(True, True)] * 5, [await self.gap(0) for _ in range(5)])

    async def test_the_next_round_takes_its_time(self):
        self.assertEqual([(True, True)] * 3, [await self.gap(0.3) for _ in range(3)])

    async def test_the_round_has_nothing_to_write(self):
        """it has answered for the leave and hands nothing out, and it is not over: it puts the dot of the tab out, and the wallet's file
        takes 0.3 s"""
        got = []
        for _ in range(5):
            b = await self.one()
            update_store(self.lw.wallet.db, lambda st: (st.update(dot=True), st['places'][0].update(synced=True)))
            self.docs.tries.clear()
            cid = await self.a_change_in_it(b, lambda: util.trigger_callback('channels_updated', self.lw.wallet))
            real, saved = self.lw.wallet.save_db, []

            def save_db():
                if threading.current_thread().name == 'channel-backup':
                    if not saved:       # the end of the round; those of the next one follow
                        saved.append((cbm.load_store(self.lw.wallet.db)['dot'], self.docs.tries[:]))
                    time.sleep(0.3)
                return real()
            with mock.patch.object(self.lw.wallet, 'save_db', save_db):
                await self.quits()
            got.append((saved, cid in self.held()))
        self.assertEqual([([(False, [])], True)] * 5, got)


class TestTheSwitch(W._Case):

    async def test_off_unless_the_start_of_the_window_sets_it(self):
        done = subprocess.run([sys.executable, '-c', 'from electrum.gui.qml import platurum_messages as p\n'
                               'print(p.on_computer()); p.set_on_computer(); print(p.on_computer())'],
                              capture_output=True, text=True, timeout=120, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                              cwd=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        self.assertEqual(['False', 'True'], done.stdout.split(), done.stderr[-2000:])
