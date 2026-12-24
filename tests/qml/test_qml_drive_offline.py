"""Platurum, track drive-offline (BR-722), plan v2 + edits E1-E7 of its check, and round 1 of its two reviews: a start without a connection does not switch the
Google Drive copy off, and the dot of the Channels tab goes out with its cause.

Behaviour: the real QEChannelBackup over the real PlayCloud (its HTTP on a fake Drive on 127.0.0.1) and a stand-in of the Java
glue whose answers the cell sets; `online` is the wallet's connection as PlayCloud asks it. Channels, files and stores as in
test_qml_channel_backup_writer. Expected values are literals of the plan (errors, state numbers, the dot). Waits are hang guards;
where a cell says «nothing more happens» it counts calls or rounds over a second whose schedule allows none.

What was NOT measured here: the real Play services without a connection (the owner's phone; the log line «refused, connected /
not connected, counted N» is what refutes the hypothesis).
"""
import asyncio
import os
import socket
import threading
import time
import unittest
from unittest import mock

from electrum import util
from electrum.lnchannel import ChannelState
from electrum.network import ProxySettings
from electrum.util import InvalidPassword

from electrum.gui.qml import qechannelgate, qesaf, qecloud
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml.qechannelbackup import update_store, PlaceResult
from electrum.gui.qml.play.cloud import PlayCloud

from ..test_lnchannel import pay_alice_to_bob
from .test_qml_channel_state_backup import _StateCase
from .test_qml_drive_account import capture_logs
from .test_qml_cloud_play import FakeDrive, FakeGlue, _LoopThread, _drive_error

REFUSED = ['resolution', '']        # Play services' answer, with a taken access and without a connection alike
NO_TOKEN = ['status', '7']          # NETWORK_ERROR: no refusal, no token
LATER = 60.0                        # s: a delay no cell lives to see


class Glue(FakeGlue):
    """silent_token answers `mode` (None: the current token), after `delay` s; `meanwhile`: called while it is being asked"""

    def __init__(self):
        super().__init__()
        self.mode = None
        self.delay = 0.0
        self.meanwhile = lambda: None

    def silent_token(self, keep, account=''):
        self._rec('silent_token', keep)
        if self.delay:
            time.sleep(self.delay)
        self.meanwhile()
        if self.silent:
            return self.silent.pop(0)
        return list(self.mode) if self.mode is not None else ['token', self.current]


class _Offline(_StateCase):
    maxDiff = None

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.drive = FakeDrive()
        self.addCleanup(self.drive.close)
        self.glue = Glue()
        self.online = True
        self.cloud = PlayCloud(self.glue, base_url=self.drive.url, proxy=lambda: ProxySettings(),
                               connected=lambda: self.online)
        self.addCleanup(qesaf.set_documents, None)
        self.addCleanup(qecloud.set_cloud, None)
        qesaf.set_documents(qesaf.PlainDocuments(self.dir))
        qecloud.set_cloud(self.cloud)
        self.file_id = self.drive.put('cloud.txt')

    def add_drive(self, lw, **fields):
        def fn(st):
            st['places'].append(dict(cbm.PLACE_DEFAULTS, id='d1', uri=f'drive:{self.file_id}', name='cloud.txt', **fields))
        update_store(lw.wallet.db, fn)

    def backup(self, lw, delays=(0.3, LATER), start=True):
        b = self.make(lw, qesaf.get_documents(), start=False)
        b.retry_delays = delays
        if start:
            b.start()
        return b

    async def written_wallet(self, *, delays=(0.3, LATER), others=()):
        """a wallet whose Drive place (and the file places `others`) hold its copy"""
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        for pid in others:
            self.add_place(lw, self.file(f'{pid}.txt'), pid=pid)
        self.add_drive(lw)
        b = self.backup(lw, delays)
        self.assertTrue(await self.until(lambda: {'d1', *others} <= b._verified and not self.place(lw, 'd1')['error']))
        return lw, mine, theirs, b

    def again(self, lw, b, delays=(0.3, LATER)):
        """the app started again over the same store"""
        b.stop(join=3)
        return self.backup(lw, delays)

    def change_store(self, lw, dot=None, **fields):
        def fn(st):
            for p in st['places']:
                if p['id'] == 'd1':
                    p.update(fields)
            if dot is not None:
                st['dot'] = dot
        update_store(lw.wallet.db, fn)

    def asks(self):
        return len([c for c in self.glue.java_calls() if c[0] == 'silent_token'])

    def error(self, lw, pid='d1'):
        return self.place(lw, pid)['error']

    def dot(self, lw):
        return self.store(lw)['dot']

    async def press(self, b, pid='d1'):
        """«Save now» / «Retry»: a request for the place, its result"""
        res = await asyncio.wait_for(asyncio.wrap_future(b.request_write([pid]).done), 15)
        return res[pid]

    async def is_error(self, lw, error, pid='d1'):
        self.assertTrue(await self.until(lambda: self.error(lw, pid) == error), self.place(lw, pid))

    async def new_channel(self, lw, n, *, own=True):
        """a new channel: a new package hash (one round)"""
        chan, _t = self.pair(lw, own=own, seed=bytes([0x40 + n]) * 32)
        util.trigger_callback('channel', lw.wallet, chan)
        return chan

    async def round_after(self, b, act):
        n = b.rounds_run
        act()
        self.assertTrue(await self.until(lambda: b.rounds_run > n))
        await asyncio.sleep(0.4)  # its jobs end

    async def rounds_in_a_second(self, b):
        n = b.rounds_run
        await asyncio.sleep(1.0)
        return b.rounds_run - n


# --- what the provider says of a failure (D1; check E6, E7) ----------------------------------------------------------

class TestWhatTheProviderSays(_LoopThread, unittest.TestCase):
    maxDiff = None

    def said(self, call):
        """(class, passing, connected) of the failure of call(), made on a worker"""
        box = []

        def target():
            try:
                call()
                box.append('no failure')
            except Exception as e:
                box.append((type(e).__name__, getattr(e, 'passing', None), getattr(e, 'connected', None)))
        t = threading.Thread(target=target, daemon=True)
        t.start()
        t.join(30)
        return box[0]

    def cloud(self, **kw):
        kw.setdefault('base_url', self.drive.url)
        kw.setdefault('connected', lambda: True)
        return PlayCloud(self.glue, proxy=lambda: ProxySettings(), call_timeout=10, request_timeout=5, **kw)

    def test_n2_the_answers_of_play_services(self):
        no, io = 'DocumentNoAccess', 'DocumentIOError'
        c = self.cloud()
        rows = [
            (['resolution', ''], (no, True, True)), (['status', '4'], (no, True, True)), (['status', '5'], (no, True, True)),
            (['status', '6'], (no, True, True)),
            (['status', '10'], (no, False, None)), (['availability', '1'], (no, False, None)),
            (['availability', '18'], (io, True, None)), (['status', '7'], (io, True, None)),
            (['exception', 'java.util.concurrent.TimeoutException'], (io, True, None)), (RuntimeError('glue'), (io, True, None)),
        ]
        got = []
        for raw, _want in rows:
            self.glue.silent = [raw]
            got.append((repr(raw), self.said(lambda: c.read('drive:f1', 10))))
        self.assertEqual([(repr(raw), want) for raw, want in rows], got)
        self.assertEqual([], self.drive.requests())  # nothing asked of Drive to tell the two apart
        # a token of another account: an answer, never a passing failure
        c.bind('drive:f1', 'bob@example.com')
        self.glue.silent = [['token', 'tok-1', 'alice@example.com']]
        self.assertEqual((no, False, None), self.said(lambda: c.read('drive:f1', 10)))

    def test_n2_the_answers_of_drive(self):
        c = self.cloud()
        got = {}
        for label, answer in (('404', (404, b'')), ('403', (403, _drive_error(403, 'insufficientPermissions'))),
                              ('403 limit', (403, _drive_error(403, 'rateLimitExceeded'))), ('403 page', (403, b'<html>')),
                              ('503', (503, b'')), ('401 twice', (401, b''))):
            self.drive.inject = lambda req, a=answer: a
            got[label] = self.said(lambda: c.read('drive:f1', 10))
        self.drive.inject = lambda req: (200, b'not JSON')
        got['bad listing'] = self.said(lambda: c.list_backups('bob@example.com'))
        self.assertEqual({'404': ('DocumentGone', False, None), '403': ('DocumentNoAccess', False, None),
                          '403 limit': ('DocumentIOError', False, None), '403 page': ('DocumentIOError', False, None),
                          '503': ('DocumentIOError', False, None), '401 twice': ('DocumentNoAccess', False, None),
                          'bad listing': ('DocumentIOError', False, None)}, got)
        # no answer of Drive at all: a closed port, a request cut by its timeout, no Network
        self.drive.inject = lambda req: (200, b'late', 1.5)
        quick = PlayCloud(self.glue, base_url=self.drive.url, proxy=lambda: ProxySettings(), request_timeout=0.3)
        self.assertEqual([('DocumentIOError', True, None)] * 3,
                         [self.said(lambda: self.cloud(base_url=closed_port()).read('drive:f1', 10)),
                          self.said(lambda: quick.read('drive:f1', 10)),
                          self.said(lambda: PlayCloud(self.glue, base_url=self.drive.url).read('drive:f1', 10))])
        # 401, then the fresh token is refused: Play services' refusal, counted as one
        self.drive.inject = lambda req: (401, b'')
        self.glue.silent = [['token', 'tok-1'], ['resolution', '']]
        self.assertEqual(('DocumentNoAccess', True, True), self.said(lambda: c.read('drive:f1', 10)))

    def test_n2_the_connection_the_app_asks_by_default(self):  # check E6: the app makes PlayCloud without `connected`
        c = PlayCloud(self.glue, base_url=self.drive.url, proxy=lambda: ProxySettings())
        got = []
        for network in (None, mock.Mock(is_connected=lambda: False), mock.Mock(is_connected=lambda: True)):
            self.glue.silent = [['resolution', '']]
            with mock.patch('electrum.network.Network.get_instance', lambda n=network: n):
                got.append(self.said(lambda: c.read('drive:f1', 10)))
        self.assertEqual([('DocumentNoAccess', True, x) for x in (False, False, True)], got)

    def test_n2_the_connection_before_the_request_and_after_the_answer(self):  # round 1, A2
        got = {}
        for before, after in ((False, True), (True, False), (True, True), (False, False)):
            state = {'online': before}

            def answer():
                state['online'] = after  # while Play services are being asked
                return ['resolution', '']
            self.glue.silent = [answer]
            c = self.cloud(connected=lambda: state['online'])
            got[before, after] = self.said(lambda: c.read('drive:f1', 10))[2]
        self.assertEqual({(False, True): False, (True, False): False, (True, True): True, (False, False): False}, got)


def closed_port() -> str:
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return f'http://127.0.0.1:{port}'


# --- the retries and the count (D2-D5; check E1, E2, E5) -------------------------------------------------------------

class TestTheRetries(_Offline):

    async def test_n1_a_start_without_a_connection_is_written_once_it_comes(self):  # acceptance 1
        lw, mine, theirs, b = await self.written_wallet()
        self.online, self.glue.mode = False, REFUSED
        b = self.again(lw, b, delays=(0.2, 0.2))
        await self.is_error(lw, 'io')
        for tag in (b'\x31', b'\x32'):  # two payments, two transitions each: ctn 4
            a_id, b_id = pay_alice_to_bob(mine, theirs, tag * 32)
            self.settle(mine, theirs, tag * 32, a_id, b_id)
            util.trigger_callback('channel', lw.wallet, mine)
        n = self.asks()
        await self.until(lambda: self.asks() >= n + 4)
        self.assertEqual(('io', False), (self.error(lw), self.dot(lw)))
        self.online, self.glue.mode = True, None
        self.assertTrue(await self.until(lambda: self.place(lw, 'd1')['written_hash'] == b.package().hash.hex()
                                         and not self.error(lw)))
        path = self.file('read.txt', self.drive.files[self.file_id]['data'])
        r = self.states_in(lw, path)[mine.channel_id]
        self.assertEqual(('clean', 4, 8), (r.kind, r.ctn, b.state_view().number))

    async def test_n3_refusals_without_a_connection_do_not_count(self):
        lw, _m, _t, b = await self.written_wallet(delays=(0.5, LATER))
        self.online, self.glue.mode = False, REFUSED
        got = [(await self.press(b)).error for _ in range(4)]
        await asyncio.sleep(0.6)  # past retry_delays[0]: with a connection the next one would count
        got += [(await self.press(b)).error for _ in range(4)]
        self.online = True
        got.append((await self.press(b)).error)
        self.assertEqual(['io'] * 9, got)
        await self.is_error(lw, 'no_access')  # the control: the second counted one names it

    async def test_n4_early_refusals_neither_count_nor_put_the_retry_off(self):  # check E2
        lw, _m, _t, b = await self.written_wallet(delays=(1.0, LATER))
        self.glue.mode = REFUSED
        n = self.asks()
        got = [(await self.press(b)).error for _ in range(3)]
        await self.new_channel(lw, 1)  # and by a new package
        await self.until(lambda: self.asks() == n + 4)
        got.append(self.error(lw))
        self.assertEqual(['io'] * 4, got)
        await self.is_error(lw, 'no_access')  # its own retry, not the one LATER
        self.assertEqual(n + 5, self.asks())

    async def test_n5_a_refusal_slower_than_the_stall_is_named(self):
        lw, _m, _t, b = await self.written_wallet(delays=(0.3, 0.3, LATER))
        b.io_stall = 0.2
        said = []
        real = b._set_place_error

        def recorded(place_id, error, **kw):
            r = real(place_id, error, **kw)
            said.append((error, r.error))
            return r
        b._set_place_error = recorded
        self.glue.mode, self.glue.delay = REFUSED, 0.6
        b.request_write(['d1'])
        await self.is_error(lw, 'no_access')
        await self.until(lambda: len(said) >= 4)  # the store is written before the report returns
        self.assertEqual([('timeout', 'timeout'), ('no_access', 'io'), ('timeout', 'timeout'), ('no_access', 'no_access')], said)

    async def test_n6_the_retries_go_on_after_the_name_and_stay_silent(self):  # acceptance 2, 6
        lw, _m, _t, b = await self.written_wallet(delays=(0.2, 0.2))
        self.glue.log.clear()
        self.glue.mode = REFUSED
        b.request_write(['d1'])
        await self.is_error(lw, 'no_access')
        n = self.asks()
        self.assertTrue(await self.until(lambda: self.asks() >= n + 3))
        self.assertEqual({('silent_token', False)}, {c[:2] for c in self.glue.java_calls()})
        # Drive's own answer (the file deleted) is final: nothing is asked again, also for a new package
        self.glue.mode = None
        self.drive.files.clear()
        await self.is_error(lw, 'gone')
        await asyncio.sleep(0.3)
        n = self.asks()
        await self.new_channel(lw, 2)
        await asyncio.sleep(1.0)
        self.assertEqual((n, 'gone'), (self.asks(), self.error(lw)))

    async def test_n6_the_row_grows_after_the_name(self):  # acceptance 2: no endless requests (review B, B1)
        lw, _m, _t, b = await self.written_wallet(delays=(0.2, 0.7, LATER))
        self.glue.mode = REFUSED
        n = self.asks()
        b.request_write(['d1'])
        await self.is_error(lw, 'no_access')
        await asyncio.sleep(2.0)
        self.assertEqual(n + 3, self.asks())  # the press, its retry (the name), one more; the next one LATER
        self.glue.mode = None  # and a new package does not wait for it (plan v2 D2)
        await self.new_channel(lw, 2)
        self.assertTrue(await self.until(lambda: not self.error(lw)))

    async def test_c4_a_stall_over_a_named_refusal_keeps_the_count(self):  # review A, A1
        lw, _m, _t, b = await self.written_wallet(delays=(0.3, 0.6, 1.5, LATER))
        b.io_stall = 0.2
        self.glue.mode, self.glue.delay = REFUSED, 0.5
        b.request_write(['d1'])
        await self.is_error(lw, 'no_access')
        n = self.asks()
        await asyncio.sleep(6.0)
        self.assertEqual((2, 1), (b._refused.get('d1', (0, None))[0], self.asks() - n))

    async def test_c3_a_stalled_file_place_says_timeout_as_before(self):  # review A, A7: only a cloud place keeps its refusal
        lw = self.alice()
        self.pair(lw, own=True)
        self.add_place(lw, self.file())
        b = self.backup(lw)
        await self.until(lambda: 'f1' in b._verified)
        b._set_place_error('f1', 'no_access')
        b._place_stalled('f1')
        self.assertEqual('timeout', self.error(lw, 'f1'))

    async def test_the_log_line_of_a_refusal(self):  # what the owner's phone tests the hypothesis by
        logs = capture_logs(self)
        address = 'bob@example.com'
        lw, _m, _t, b = await self.written_wallet(delays=(0.3, LATER))
        self.change_store(lw, account=address)
        token = self.glue.current
        self.online, self.glue.mode = False, REFUSED
        await self.press(b)
        self.online = True
        await self.press(b)
        await self.is_error(lw, 'no_access')
        writer = 'channel backup: place d1: refused, '
        await self.until(lambda: len([x for x in logs.lines if x.startswith(writer)]) >= 3)
        self.assertEqual(['not connected, counted 0', 'connected, counted 1', 'connected, counted 2'],
                         [x[len(writer):] for x in logs.lines if x.startswith(writer)])
        self.assertEqual(['not connected', 'connected', 'connected'],
                         [x.split(', ', 1)[1] for x in logs.lines if x.startswith('cloud: no token: resolution, ')])
        self.assertEqual([], [x for x in logs.lines if address in x or token in x])

    async def test_n7_an_answer_of_drive_between_refusals_starts_the_count_again(self):
        for label, inject in (('503', lambda req: (503, b'')), ('written', None)):
            with self.subTest(label):
                self.file_id = self.drive.put('cloud.txt')
                lw, _m, _t, b = await self.written_wallet()
                self.glue.mode = REFUSED
                first = (await self.press(b)).error
                self.glue.mode, self.drive.inject = None, inject
                between = (await self.press(b)).error
                await asyncio.sleep(0.5)  # past retry_delays[0] since the first refusal
                self.glue.mode, self.drive.inject = REFUSED, None
                after = (await self.press(b)).error
                self.assertEqual(('io', None if label == 'written' else 'io', 'io'), (first, between, after))
                await self.is_error(lw, 'no_access')
                self.glue.mode = None
                b.stop(join=3)

    async def test_n8_n9_what_was_said_is_not_taken_back_by_a_passing_failure(self):  # D3, D4
        lw, _m, _t, b = await self.written_wallet(others=('f2',))
        b.stop(join=3)
        self.change_store(lw, error='no_access')
        self.online, self.glue.mode = False, REFUSED
        b = self.again(lw, b)
        got = {}

        async def step(label):
            r = await self.press(b)
            got[label] = (r.ok, r.error, self.error(lw), b.state_view().number, self.dot(lw))
        await step('refused, not connected')
        self.online = True
        await step('refused, connected')
        await asyncio.sleep(0.4)
        await step('refused again')
        self.glue.mode = NO_TOKEN
        await step('no token')
        self.glue.mode, self.cloud._base_url = None, closed_port()
        await step('Drive not reached')
        self.cloud._base_url = self.drive.url
        self.glue.mode, self.glue.delay = REFUSED, 1.0
        reported, real = [], b._set_place_error

        def recorded(place_id, error, **kw):
            res = real(place_id, error, **kw)
            reported.append(error)
            return res
        b._set_place_error = recorded
        r = b.request_write(['d1'])
        await self.until(lambda: 'timeout' in reported)  # the stall is recorded, the call still runs
        stalled = (self.error(lw), r.done.done())
        await self.until(lambda: r.done.done())
        self.glue.delay = 0.0
        self.assertEqual({k: (False, 'no_access', 'no_access', 4, False) for k in got}, got)
        self.assertEqual((5, ('no_access', False)), (len(got), stalled))
        self.glue.mode, self.drive.inject = None, lambda req: (503, b'')  # the control: Drive's answer is news
        r = await self.press(b)
        self.assertEqual(('io', 'io', 5), (r.error, self.error(lw), b.state_view().number))

    async def test_n10_one_call_per_retry(self):  # D5
        lw, _m, _t, b = await self.written_wallet()
        self.glue.mode = NO_TOKEN
        await self.press(b)
        self.glue.delay = 1.0
        n, r = self.asks(), b.rounds_run
        await asyncio.sleep(2.2)  # the retry is due after 0.3 s and runs for 1 s
        self.assertEqual((n + 1, True), (self.asks(), b.rounds_run - r <= 2))
        self.glue.mode, self.glue.delay = None, 0.0
        await self.press(b)   # written
        ok = await self.press(b)   # verified
        self.assertEqual((True, {}, True), (ok.ok, b._retry, await self.rounds_in_a_second(b) <= 1))

    async def test_n11_a_writer_that_died_without_a_report(self):
        lw, _m, _t, b = await self.written_wallet(delays=(0.3, 0.8))
        self.glue.mode = REFUSED
        await self.press(b)
        real, broken = b._set_place_error, []

        def raising(*a, **kw):
            broken.append(1)
            raise RuntimeError('the store')
        b._set_place_error = raising
        await self.until(lambda: len(broken) >= 2)  # the report and the writer's own handler: its thread ends
        b._set_place_error = real
        self.glue.mode = None
        self.assertTrue(await self.until(lambda: not self.error(lw)))
        self.assertFalse(self.dot(lw))

    async def test_n12_a_place_that_left_starts_anew(self):
        lw, _m, _t, b = await self.written_wallet(delays=(0.3, LATER))
        self.glue.mode = REFUSED
        self.assertEqual('io', (await self.press(b)).error)
        b.beginEdit()
        b.removeDraftPlace('d1')
        b.setDraftManual(True)
        self.assertTrue(b.commitEdit())
        await asyncio.sleep(0.5)
        self.add_drive(lw)
        self.assertEqual('io', (await self.press(b)).error)
        await self.is_error(lw, 'no_access')

    async def test_e5_two_starts_with_one_refusal_each(self):
        lw, _m, _t, b = await self.written_wallet()
        self.glue.mode = REFUSED
        b = self.again(lw, b, delays=(LATER,))
        await self.is_error(lw, 'io')
        await asyncio.sleep(0.3)
        first = (self.error(lw), self.dot(lw))
        b = self.again(lw, b, delays=(LATER,))
        await self.is_error(lw, 'no_access')
        await self.until(lambda: self.dot(lw))
        self.assertEqual((('io', False), ('no_access', True)), (first, (self.error(lw), self.dot(lw))))

    async def test_e5_the_connection_comes_while_play_services_answer(self):  # round 1, A2: one refusal lights nothing
        lw, _m, _t, b = await self.written_wallet()
        self.online, self.glue.mode = False, REFUSED
        await self.press(b)                               # the process before wrote `io`
        b.stop(join=3)
        self.glue.log.clear()
        self.glue.meanwhile = lambda: setattr(self, 'online', True)
        b = self.backup(lw, delays=(1.0, LATER))
        await self.until(lambda: self.asks() == 1 and 'd1' in b._retry)
        await asyncio.sleep(0.3)
        first = (self.asks(), self.error(lw), self.dot(lw))
        await self.is_error(lw, 'no_access')
        await self.until(lambda: self.dot(lw))
        self.assertEqual(((1, 'io', False), (2, 'no_access', True)), (first, (self.asks(), self.error(lw), self.dot(lw))))


# --- a round that gives out no job (check E1) ------------------------------------------------------------------------

class TestNoSpin(_Offline):
    """a refused place always has a retry: a round that ends before its jobs must not leave it due for ever"""

    async def refused(self):
        lw, mine, _t, b = await self.written_wallet(delays=(0.3, 0.6, 1.5))
        self.glue.mode = REFUSED
        b.request_write(['d1'])
        await self.is_error(lw, 'no_access')
        await self.until(lambda: self.dot(lw))
        return lw, mine, b  # the next retry is due 0.6 s after the name, then every 1.5 s

    async def test_the_last_channel_closed(self):  # scene A; N18
        lw, mine, b = await self.refused()
        n = self.asks()
        mine._state = ChannelState.REDEEMED
        await self.round_after(b, lambda: util.trigger_callback('channel', lw.wallet, mine))
        self.assertEqual((None, False), (b.package().hash, self.dot(lw)))  # no channel: the dot has nothing to say
        await asyncio.sleep(0.4)
        self.assertLessEqual(await self.rounds_in_a_second(b), 2)
        self.assertLessEqual(self.asks(), n + 1)
        self.glue.mode = None
        await self.new_channel(lw, 3)
        self.assertTrue(await self.until(lambda: not self.error(lw)))

    async def test_no_package(self):  # scene B
        lw, _mine, b = await self.refused()
        real = b._compute_on_loop

        def failing():
            raise RuntimeError('no package')
        b._compute_on_loop = failing
        await asyncio.sleep(0.8)
        self.assertLessEqual(await self.rounds_in_a_second(b), 2)
        self.assertEqual('no_access', self.error(lw))
        b._compute_on_loop, self.glue.mode = real, None
        self.assertTrue(await self.until(lambda: not self.error(lw)))

    async def test_a_locked_wallet(self):  # review A, A6
        lw, _mine, b = await self.refused()
        b.locked_poll = LATER
        b._cache = None
        with mock.patch.object(b.lnworker, 'export_channel_backup_records', side_effect=InvalidPassword()):
            self.assertTrue(await self.until(lambda: b._locked))  # its retry is due: the round ends at the lock
            self.assertLessEqual(await self.rounds_in_a_second(b), 2)
            self.assertEqual('no_access', self.error(lw))  # its hash is the package's: no `locked` over the refusal
        self.glue.mode = None
        self.assertTrue(await self.until(lambda: not self.error(lw)))

    async def test_a_round_that_raises(self):  # the third way, agreed with the coordinator 24.12
        lw, _mine, b = await self.refused()
        real, calls = b._round, []

        def raising():
            calls.append(1)
            raise RuntimeError('the round')
        b._round = raising
        await self.until(lambda: calls)
        n = len(calls)
        await asyncio.sleep(1.0)
        self.assertLessEqual(len(calls) - n, 2)
        b._round, self.glue.mode = real, None
        self.assertTrue(await self.until(lambda: not self.error(lw)))
        self.assertTrue(b._coordinator.is_alive())


# --- the dot (D6; check E3, E4) --------------------------------------------------------------------------------------

class TestTheDot(_Offline):

    async def test_n13_it_goes_out_when_a_retry_writes_the_place(self):  # acceptance 2, 3
        lw, _m, _t, b = await self.written_wallet(delays=(0.3, 0.3), others=('f2',))
        self.glue.mode = REFUSED
        b.request_write(['d1'])
        self.assertTrue(await self.until(lambda: self.dot(lw)))
        self.assertEqual(('no_access', 4, 'One of the places is not reachable'),
                         (self.error(lw), b.state_view().number, b.state_view().title))
        self.glue.mode = None
        self.assertTrue(await self.until(lambda: not self.dot(lw)))
        self.assertEqual((None, 8, False), (self.error(lw), b.state_view().number, b.dot))

    async def test_n13_a_store_of_1_4_7(self):
        for label, error, online in (('no_access, connected', 'no_access', True), ('no_access, no connection', 'no_access', False),
                                     ('no error left, only the dot', None, True)):
            with self.subTest(label):
                self.file_id = self.drive.put('cloud.txt')
                self.glue.mode = None
                lw, _m, _t, b = await self.written_wallet(others=('f2',))
                b.stop(join=3)
                self.change_store(lw, error=error, dot=True)
                n = self.asks()
                if not online:
                    self.online, self.glue.mode = False, REFUSED
                b = self.backup(lw, delays=(0.3, 0.3))
                if not online:
                    await self.until(lambda: self.asks() >= n + 3)
                    self.assertEqual((4, True, 'no_access'), (b.state_view().number, self.dot(lw), self.error(lw)))
                    self.online, self.glue.mode = True, None
                self.assertTrue(await self.until(lambda: not self.dot(lw)))
                self.assertEqual((None, 8), (self.error(lw), b.state_view().number))
                b.stop(join=3)

    async def test_n14_it_stays_for_an_incoming_channel_until_it_is_written(self):  # acceptance 4
        lw, _m, _t, b = await self.written_wallet(delays=(0.2, 0.2))
        self.online, self.glue.mode = False, REFUSED
        await self.new_channel(lw, 4, own=False)
        self.assertTrue(await self.until(lambda: self.dot(lw)))
        n = self.asks()
        await self.until(lambda: self.asks() >= n + 3)
        self.assertEqual((True, 2), (self.dot(lw), b.state_view().number))
        self.online, self.glue.mode = True, None
        self.assertTrue(await self.until(lambda: not self.dot(lw)))
        self.assertEqual(8, b.state_view().number)

    async def test_n14_it_stays_while_the_copy_is_only_on_the_phone(self):  # state 6
        lw = self.alice()
        self.pair(lw, own=True)
        self.add_place(lw, self.file(), local=True, synced=False)
        b = self.backup(lw)
        await self.until(lambda: 'f1' in b._verified)
        await self.new_channel(lw, 5, own=False)
        await self.until(lambda: self.dot(lw))
        await self.round_after(b, lambda: util.trigger_callback('channels_updated', lw.wallet))
        self.assertEqual((6, True, None), (b.state_view().number, self.dot(lw), self.error(lw, 'f1')))

    async def test_n14_it_stays_while_an_opening_waits(self):
        lw, _m, _t, b = await self.written_wallet()
        event = lambda: util.trigger_callback('channels_updated', lw.wallet)
        got = []
        for mark in ({'since': 1}, {'since': 1, 'sent': 2}):
            update_store(lw.wallet.db, lambda st: st.update(gate={'ab' * 32: mark}, dot=True))
            await self.round_after(b, event)
            got.append(self.dot(lw))
        self.assertEqual([True, False], got)

    async def test_n15_seen_in_state_3_it_does_not_come_back(self):
        lw, _m, _t, b = await self.written_wallet(delays=(0.3, 0.3))
        self.glue.mode = REFUSED
        b.request_write(['d1'])
        await self.until(lambda: self.dot(lw))
        first = (b.state_view().number, self.dot(lw))
        b.dotSeen()
        n = self.asks()
        await self.until(lambda: self.asks() >= n + 2)     # by its time
        await self.new_channel(lw, 6)                      # by a new package
        n = self.asks()
        await self.until(lambda: self.asks() >= n + 2)
        seen = self.dot(lw)
        await self.press(b)                                # the control: the person's own try is told, as before
        await self.until(lambda: self.dot(lw))
        self.assertEqual(((3, True), False, True), (first, seen, self.dot(lw)))

    async def test_n16_a_start_with_a_stored_refusal(self):  # check E3
        rows = [  # stored error, other places, connected, the provider's answer → error, state, dot
            ('no_access', (), True, REFUSED, ('no_access', 3, True)),    # as before this track
            ('no_access', (), False, REFUSED, ('no_access', 3, False)),
            ('no_access', (), True, NO_TOKEN, ('no_access', 3, False)),
            ('gone', ('f2',), False, REFUSED, ('gone', 4, False)),
            ('gone', ('f2',), True, REFUSED, ('no_access', 4, False)),
        ]
        for error, others, online, mode, want in rows:
            with self.subTest((error, online, mode[0])):
                self.file_id = self.drive.put('cloud.txt')
                self.online, self.glue.mode = True, None
                lw, _m, _t, b = await self.written_wallet(others=others)
                b.stop(join=3)
                self.change_store(lw, error=error)
                self.online, self.glue.mode = online, mode
                n = self.asks()
                b = self.backup(lw, delays=(0.3, 0.3))
                await self.until(lambda: self.asks() >= n + 4)
                await asyncio.sleep(0.1)
                self.assertEqual(want, (self.error(lw), b.state_view().number, self.dot(lw)))
                b.stop(join=3)

    async def test_e4_named_while_another_place_does_not_answer(self):  # scene C
        lw, _m, _t, b = await self.written_wallet(others=('f2',))
        real, down = qesaf.PlainDocuments.read, [True]

        def read(docs, uri, max_bytes):
            if down[0]:
                raise qesaf.DocumentIOError('no answer')
            return real(docs, uri, max_bytes)
        with mock.patch.object(qesaf.PlainDocuments, 'read', read):
            self.glue.mode = REFUSED
            await self.new_channel(lw, 7)
            await self.is_error(lw, 'no_access')
            await asyncio.sleep(0.3)
            first = (b.state_view().number, self.error(lw, 'f2'), self.dot(lw))
            down[0] = False
            await self.press(b, 'f2')
            await self.until(lambda: self.dot(lw))
            self.assertEqual(((5, 'io', False), (4, None, True)),
                             (first, (b.state_view().number, self.error(lw, 'f2'), self.dot(lw))))
            b.dotSeen()                                  # told once
            await self.new_channel(lw, 8)
            await self.until(lambda: self.place(lw, 'f2')['written_hash'] == b.package().hash.hex())
            await asyncio.sleep(0.3)
            self.assertEqual((4, False), (b.state_view().number, self.dot(lw)))

    async def test_c1_deleted_while_another_place_does_not_answer(self):  # check E4 for `gone`; review A, A7
        lw, _m, _t, b = await self.written_wallet(others=('f2',))
        real, down = qesaf.PlainDocuments.read, [True]

        def read(docs, uri, max_bytes):
            if down[0]:
                raise qesaf.DocumentIOError('no answer')
            return real(docs, uri, max_bytes)
        with mock.patch.object(qesaf.PlainDocuments, 'read', read):
            self.drive.files.clear()
            await self.new_channel(lw, 7)
            await self.is_error(lw, 'gone')
            await self.is_error(lw, 'io', 'f2')
            await asyncio.sleep(0.3)
            first = (b.state_view().number, self.dot(lw))
            down[0] = False
            await self.press(b, 'f2')
            await self.until(lambda: self.dot(lw), timeout=5)
            self.assertEqual(((5, False), (4, True)), (first, (b.state_view().number, self.dot(lw))))

    async def test_c2_a_copy_of_the_package_before_settles_nothing(self):  # review A, A7
        old, new = b'\x01' * 32, b'\x02' * 32
        store = dict(cbm.default_store(), places=[dict(cbm.PLACE_DEFAULTS, id='d1', uri='drive:x', written_hash=old.hex())])
        self.assertEqual((True, False), (cbm.dot_settled(store, old), cbm.dot_settled(store, new)))

    async def test_limit_3_an_incoming_channel_with_a_copy_only_on_the_phone(self):  # scene D, the coordinator's condition
        lw = self.alice()
        self.pair(lw, own=True)
        self.add_place(lw, self.file(), local=True, synced=False)
        self.add_drive(lw)
        b = self.backup(lw, delays=(1.0, LATER))
        await self.until(lambda: {'f1', 'd1'} <= b._verified)
        self.glue.mode = REFUSED
        inc = await self.new_channel(lw, 9, own=False)
        await self.is_error(lw, 'io')
        await self.until(lambda: inc.channel_id.hex() in self.place(lw, 'f1')['written_ids'])
        await asyncio.sleep(0.2)
        first = (b.state_view().number, self.dot(lw))
        await self.is_error(lw, 'no_access')
        await self.until(lambda: self.dot(lw))
        self.assertEqual(((5, False), (3, True)), (first, (b.state_view().number, self.dot(lw))))

    async def test_n17_the_store_is_read_again_in_the_dots_section(self):
        lw, _m, _t, b0 = await self.written_wallet(others=('f2',))
        b0.stop(join=3)
        package = b0.package()
        b = self.backup(lw, start=False)
        b._package = package
        lock, owned = lw.wallet.db.lock, []
        b.gated_rows = lambda: owned.append(lock._is_owned()) or []
        alias = b._node_alias
        b._node_alias = lambda cid: owned.append(lock._is_owned()) or alias(cid)
        ok, bad = PlaceResult(True), PlaceResult(False, 'no_access')
        real = b._update

        def end(results, before, meanwhile):
            """the end of a round; `meanwhile` happens after it read the store and before its own section"""
            entered = []

            def update(fn):
                b._update = real
                entered.append(1)
                meanwhile()
                return real(fn)
            b._update = update
            b._round_finished(package, frozenset(), results, frozenset({'d1'}), before)
            b._update = real
            if not entered:  # a round that decided by its old look alone: the same thing happens, after it
                meanwhile()
            return self.dot(lw)
        failed, fine = ({'d1': bad, 'f2': ok}, {'d1': 'io', 'f2': None}), ({'d1': ok, 'f2': ok}, {'d1': None, 'f2': None})
        got = {}
        # a late round with a failure, everything written meanwhile: no dot without a cause
        self.change_store(lw, error='no_access', dot=False)
        got['raise, written meanwhile'] = end(*failed, lambda: self.change_store(lw, error=None))
        # the last round wrote everything, a new failure meanwhile: its dot is not lost
        self.change_store(lw, error=None, dot=True)
        got['settle, failed meanwhile'] = end(*fine, lambda: self.change_store(lw, error='no_access'))
        # the dot was lit when the round looked, the person opened the tab meanwhile: the new cause lights it
        self.change_store(lw, error='no_access', dot=True)
        got['raise, seen meanwhile'] = end(*failed, lambda: self.change_store(lw, dot=False))
        self.assertEqual({'raise, written meanwhile': False, 'settle, failed meanwhile': True, 'raise, seen meanwhile': True}, got)
        self.assertEqual({False}, set(owned))  # nothing of the gate or gossip under the db's lock


# --- the dots inside the Channels tab (BR-729, track channels-dot) ---------------------------------------------------

class TestTheDotInside(_Offline):
    """behaviour: where the dot of the tab leads — (the button's dot, the row's, the places with one). Expected values are the
    acceptance points of the brief 2026-12-24-channels-dot, written by hand"""

    def dots(self, b):
        return b.dot, b.rowDot, b.dotPlaces

    def lose(self, pid):
        """the file of a place is deleted by someone else: its next write or check answers `gone`"""
        os.remove(os.path.join(self.dir, f'{pid}.txt'))

    async def refused(self, others=('f2',), delays=(0.3, LATER)):
        """the Drive place refuses: the dot is lit by it"""
        lw, _m, _t, b = await self.written_wallet(delays=delays, others=others)
        self.glue.mode = REFUSED
        b.request_write(['d1'])
        self.assertTrue(await self.until(lambda: self.dot(lw)))
        return lw, b

    def count(self, b):
        """how often the dots and everything else of the object were announced from now on"""
        told = {'dots': 0, 'changed': 0}
        b.dotsChanged.connect(lambda: told.update(dots=told['dots'] + 1))
        b.changed.connect(lambda: told.update(changed=told['changed'] + 1))
        return told

    async def test_the_row_and_the_place_until_each_is_pressed(self):  # acceptance 1, 3, 5
        lw, b = await self.refused()
        keys = set(lw.wallet.db.get(cbm.STORE_KEY))
        got = [self.dots(b)]
        b.dotSeen()                       # the tab opened
        got.append(self.dots(b))
        b.dotSeen()                       # left and opened again
        got.append(self.dots(b))
        b.dotRowPressed()
        got.append(self.dots(b))
        b.dotPlacePressed('f2')           # another place
        got.append(self.dots(b))
        b.dotPlacePressed('d1')
        got.append(self.dots(b))
        b.dotSeen()
        got.append(self.dots(b))
        self.assertEqual([(True, True, ['d1']), (False, True, ['d1']), (False, True, ['d1']), (False, False, ['d1']),
                          (False, False, ['d1']), (False, False, []), (False, False, [])], got)
        self.assertEqual({'version', 'places', 'manual', 'shared_ids', 'shared_ts', 'gone_ids', 'package_seq', 'gate',
                          'restore', 'dot'}, keys | set(lw.wallet.db.get(cbm.STORE_KEY)))  # nothing new is stored

    async def test_a_press_is_told_once_and_alone(self):
        _lw, b = await self.refused()
        b.dotSeen()
        b.stop(join=3)
        await asyncio.sleep(0.2)
        told = self.count(b)
        for _i in range(2):
            b.dotRowPressed()
            b.dotPlacePressed('d1')
        self.assertEqual({'dots': 2, 'changed': 0}, told)

    async def test_they_go_out_with_their_cause(self):  # acceptance 4: the button lit, and put out by the tab before
        for seen in (False, True):
            with self.subTest(seen=seen):
                self.file_id = self.drive.put('cloud.txt')
                self.glue.mode = None
                lw, b = await self.refused(delays=(0.3, 0.3))
                if seen:
                    b.dotSeen()
                first = self.dots(b)
                self.glue.mode = None
                self.assertTrue(await self.until(lambda: not self.error(lw)))
                await self.until(lambda: not b.rowDot)
                self.assertEqual(((not seen, True, ['d1']), (False, False, [])), (first, self.dots(b)))
                self.assertEqual((False, False, frozenset()), (b._row_seen, b._row_pressed, b._lit_places))
                b.stop(join=3)

    async def test_one_of_two_places_comes_back(self):  # acceptance 5: its own cause
        lw, b = await self.refused(others=('f2', 'f3'), delays=(0.3, 0.3))
        self.lose('f2')
        b.request_write(['f2'])
        self.assertTrue(await self.until(lambda: len(b.dotPlaces) == 2))
        b.dotSeen()
        first = self.dots(b)
        self.glue.mode = None
        self.assertTrue(await self.until(lambda: not self.error(lw)))
        await asyncio.sleep(0.3)
        self.assertEqual(((False, True, ['f2', 'd1']), (False, True, ['f2'])), (first, self.dots(b)))

    async def test_a_place_that_failed_before_is_not_what_lit_it(self):  # decision 2: not every amber place
        lw, _m, _t, b = await self.written_wallet(others=('f2', 'f3'))
        b.stop(join=3)
        self.change_store(lw, error='no_access')
        self.glue.mode = REFUSED
        b = self.again(lw, b)
        await self.until(lambda: b.rounds_run >= 1)
        await asyncio.sleep(0.4)
        first = self.dots(b)
        self.lose('f2')
        b.request_write(['f2'])
        self.assertTrue(await self.until(lambda: self.dot(lw)))
        framed = [r['id'] for r in b.places if r['trouble']]
        self.assertEqual(((False, False, []), ['f2', 'd1'], (True, True, ['f2'])), (first, framed, self.dots(b)))

    async def test_an_incoming_channel_and_no_place_that_failed(self):  # acceptance 6: only on the phone
        lw = self.alice()
        self.pair(lw, own=True)
        self.add_place(lw, self.file(), local=True, synced=False)
        b = self.backup(lw)
        await self.until(lambda: 'f1' in b._verified)
        await self.new_channel(lw, 5, own=False)
        self.assertTrue(await self.until(lambda: self.dot(lw)))
        self.assertEqual((True, True, []), self.dots(b))

    async def test_an_incoming_channel_and_the_place_that_did_not_take_it(self):
        lw, _m, _t, b = await self.written_wallet(delays=(0.2, 0.2))
        self.online, self.glue.mode = False, REFUSED
        await self.new_channel(lw, 4, own=False)
        self.assertTrue(await self.until(lambda: self.dot(lw)))
        self.assertEqual(('io', (True, True, ['d1'])), (self.error(lw), self.dots(b)))

    async def test_pressed_before_the_tab_was_opened(self):  # acceptance 3: the page by another way; the button is not touched
        lw, b = await self.refused()
        b.dotRowPressed()
        pressed = self.dots(b)
        b.dotSeen()
        opened = self.dots(b)
        self.glue.mode = None
        await self.press(b)                 # written, then it fails again: a new dot
        self.glue.mode = REFUSED
        b.request_write(['d1'])
        self.assertTrue(await self.until(lambda: self.dot(lw)))
        self.assertEqual([(True, False, ['d1']), (False, False, ['d1']), (True, True, ['d1'])],
                         [pressed, opened, self.dots(b)])

    async def test_a_new_failure_lights_a_pressed_row_again(self):  # the button's dot still lit, the row pressed
        lw, b = await self.refused(others=('f2', 'f3'))
        b.dotRowPressed()
        b.dotPlacePressed('d1')
        first = self.dots(b)
        self.lose('f2')
        b.request_write(['f2'])
        self.assertTrue(await self.until(lambda: b.rowDot))
        self.assertEqual(((True, False, []), (True, True, ['f2'])), (first, self.dots(b)))

    async def test_an_opening_that_waits_lights_the_row_alone(self):
        """the third who lights the button: the real gate of an own opening shows its row (QEChannelGate._show; the opening itself is
        a stand-in) after the row was pressed — with the tab opened before the gate, and with the button still lit"""
        got = {}
        for opened in (True, False):
            self.file_id = self.drive.put('cloud.txt')
            self.glue.mode = None
            lw, b = await self.refused()
            if opened:
                b.dotSeen()
            b.dotRowPressed()
            b.dotPlacePressed('d1')
            seen = [self.dots(b)]
            gate = qechannelgate.QEChannelGate(lw.wallet, b)
            self.addCleanup(gate.stop)
            gate._show(qechannelgate._Gate(cid=b'\xab' * 32, chan=None, live=False))
            seen.append(self.dots(b))
            b.dotSeen()                   # the tab opened by the button's dot
            got[opened] = seen + [self.dots(b)]
            b.stop(join=3)
        self.assertEqual({True: [(False, False, []), (True, True, []), (False, True, [])],
                          False: [(True, False, []), (True, True, []), (False, True, [])]}, got)

    async def test_after_a_restart(self):  # decision 1
        for dot, want in ((True, (True, True, ['d1'])), (False, (False, False, []))):
            with self.subTest(dot=dot):
                self.file_id = self.drive.put('cloud.txt')
                self.glue.mode = None
                lw, _m, _t, b = await self.written_wallet(others=('f2',))
                b.stop(join=3)
                self.change_store(lw, error='no_access', dot=dot)
                b = self.backup(lw, start=False)
                b.refresh_package()
                self.assertEqual(want, self.dots(b))

    async def test_a_place_taken_away_leaves_no_dot(self):
        lw, b = await self.refused()
        b.beginEdit()
        b.removeDraftPlace('d1')
        b.commitIfValid()
        b.cancelEdit()
        self.assertEqual(([], frozenset()), (b.dotPlaces, b._lit_places))
        self.assertTrue(await self.until(lambda: not self.dot(lw)))
        await self.until(lambda: not b.rowDot)
        self.assertEqual((False, False, []), self.dots(b))

    async def test_written_while_the_round_ends(self):  # as n17: no dot inside without a cause, none lost
        lw, _m, _t, b0 = await self.written_wallet(others=('f2', 'f3'))
        b0.stop(join=3)
        b = self.backup(lw, start=False)
        b._package = package = b0.package()
        real = b._update

        def end(results, before, meanwhile):
            def update(fn):
                b._update = real
                meanwhile()
                return real(fn)
            b._update = update
            b._round_finished(package, frozenset(), results, frozenset(results), before)
            b._update = real
            return self.dots(b)
        ok, bad = PlaceResult(True), PlaceResult(False, 'no_access')
        failed = {'d1': bad, 'f2': ok, 'f3': ok}, {'d1': 'io', 'f2': None, 'f3': None}
        self.change_store(lw, error='no_access', dot=False)
        got = [end(*failed, lambda: self.change_store(lw, error=None))]
        self.change_store(lw, error='no_access', dot=False)
        got.append(end(*failed, lambda: None))
        b.dotSeen()
        # everything written by the round's look, a new failure meanwhile: the seen dots stay
        self.change_store(lw, error=None, dot=False)
        fine = dict.fromkeys(('d1', 'f2', 'f3'), ok)
        store = b._store
        looks = []

        def look():
            looks.append(1)
            if len(looks) == 2:  # the look inside the section
                self.change_store(lw, error='no_access')
            return store()
        b._store = look
        b._round_finished(package, frozenset(), fine, frozenset(fine), dict.fromkeys(fine))
        b._store = store
        got.append(self.dots(b))
        self.assertEqual([(False, False, []), (True, True, ['d1']), (False, True, ['d1'])], got)
