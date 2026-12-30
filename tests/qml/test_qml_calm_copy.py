"""Platurum, track calm-copy (BR-794, BR-801, BR-798), plan v1 + edits E1-E10 of its check: how often a payment rewrites the places of
the channel backup, how long a place holds a closable state that is revoked already, and what the wallet says meanwhile.

Behaviour: the real QEChannelBackup over real channels, driven step by step through the core's commitment exchange with the core's
event after each step (as lnpeer saves the channel). The places are files; every finished write is logged with its time and bytes and
read by the package's own parser. TestTheRule: the rule alone, over records and times typed here.

Where a count is asserted, the wait for calm is an hour and its end is given by hand, so the load of the machine does not enter. Every
time-out is a hang guard; the bound on the exposure (BOUND) is wide for the same reason: a broken rule leaves a revoked state in the file
for the whole payment.

Not measured here: a real provider, the freeze of an Android process (the emulator's S17)."""
import asyncio
import dataclasses
import gc
import os
import threading
import time
import types
import weakref
from unittest import mock

from PyQt6.QtCore import QCoreApplication, QObject, Qt, pyqtSignal

from electrum import util
from electrum.crypto import sha256
from electrum.lnutil import (ChannelStateRecord, UpdateAddHtlc, LOCAL, channel_backup_body,
                             decrypt_channel_backup_package_with_tail)
from electrum.gui.qml import qesaf, qeapp, qecloud
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml.qechannelbackup import update_store
from electrum.lnchannel import ChannelState

from . import test_qml_copy_heals as H
from .test_qml_channel_state_backup import _StateCase

PLACES = ('a.txt', 'b.txt', 'c.txt')
ATTEMPTS = 40
TRIP, FLIGHT = 0.005, 0.01
HOUR = 3600.0
BOUND = 2.0                     # s: the longest a place may hold a revoked closable state in these cells
IN_PROGRESS = 'Payment in progress: the state is written when it ends'
UNCHECKED = 'The backup could not be checked just now. The wallet will retry by itself.'
CHANGED = 'The backup has changed and is not written yet. The wallet will retry by itself.'
NEW_CHANNEL = 'A new channel is not in the backup yet. The wallet will retry by itself.'
LOCKED = 'The wallet is not unlocked yet: the backup is written once it is.'
NOT_YET = 'Not in the backup yet'


class Logged(qesaf.PlainDocuments):
    """every finished write: (monotonic time, the file's name, its bytes); switches per file name"""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.log, self.tries = [], []
        self.slow = 0.0             # s: a read takes that long
        self.refused = set()        # files whose write is refused before it begins
        self.refuse_close = {}      # name -> how many writes are refused at their close: the local file has the bytes, the cloud not
        self.cloud = {}             # name -> the bytes of the last write that closed

    def read(self, uri, max_bytes):
        time.sleep(self.slow)
        return super().read(uri, max_bytes)

    def write_truncate(self, uri, data):
        name = uri.rsplit('/', 1)[-1]
        self.tries.append(name)
        if name in self.refused:
            raise qesaf.DocumentIOError('refused')
        super().write_truncate(uri, data)
        self.log.append((time.monotonic(), name, data))
        if self.refuse_close.get(name):
            self.refuse_close[name] -= 1
            raise qesaf.DocumentIOError('the provider refused the file at its close')
        self.cloud[name] = data


class _Payments(_StateCase):
    maxDiff = None

    async def ready(self, channels=3, places=PLACES, *, quiet=HOUR, hold_max=HOUR, delays=(0.2, 0.2, 0.2)):
        self.lw = lw = self.alice()
        self.pairs = [self.pair(lw, own=True, seed=bytes([0x51 + i]) * 32) for i in range(channels)]
        for i, name in enumerate(places):
            self.add_place(lw, self.file(name), pid=f'f{i + 1}')
        self.docs = Logged(self.dir)
        b = self.make(lw, self.docs, start=False)
        b.quiet = b.quiet_away = quiet
        b.hold_max, b.retry_delays = hold_max, delays
        b.io_stall = 60.0           # a loaded machine is no provider that hangs
        b.start()
        self.assertTrue(await self.until(lambda: len(b._verified) == len(places)))
        self.revoked = []     # (monotonic time, channel id, our ctn that is the only valid one from now on)
        self.start = self.states_in(lw, os.path.join(self.dir, places[0]))
        self.docs.log.clear()
        self.docs.tries.clear()
        return b

    def event(self, mine):
        util.trigger_callback('channel', self.lw.wallet, mine)

    async def at_rest(self, b):
        """the rounds of the events so far, and their jobs, are over"""
        since = None
        while since is None or time.monotonic() - since[1] < 0.3:
            now = b.rounds_run, b._dirty.is_set() or any(w.busy() for w in b._writers.values())
            if since is None or now[1] or now[0] != since[0]:
                since = now[0], time.monotonic()
            await asyncio.sleep(0.02)

    async def a_round(self, b, act):
        n = b.rounds_run
        act()
        self.assertTrue(await self.until(lambda: b.rounds_run > n))
        await asyncio.sleep(0.15)       # its jobs end

    def exchange(self, signer, other, mine):
        """force_state_transition (tests/test_lnchannel.py) in halves: what the wallet does before and after a round trip"""
        def revoke(chan):
            rev = chan.revoke_current_commitment()
            if chan is mine:
                self.revoked.append((time.monotonic(), mine.channel_id, mine.get_latest_ctn(LOCAL)))
            return rev
        sig = signer.sign_next_commitment()
        if signer is mine:              # the other node signs first: we have nothing to save before we revoke
            yield
        other.receive_new_commitment(*sig)
        rev = revoke(other)
        sig = other.sign_next_commitment()
        yield
        signer.receive_revocation(rev)
        signer.receive_new_commitment(*sig)
        other.receive_revocation(revoke(signer))
        yield

    async def steps(self, exchange, mine):
        for _ in exchange:
            self.event(mine)
            await asyncio.sleep(TRIP)

    async def adds(self, payer, payee, mine, n: int):
        """an HTLC on its way: (its preimage, the ids)"""
        preimage = n.to_bytes(32, 'big')
        htlc = UpdateAddHtlc(payment_hash=sha256(preimage), amount_msat=50_000_000, cltv_abs=5, timestamp=0)
        ids = payer.add_htlc(htlc).htlc_id, payee.receive_htlc(htlc).htlc_id
        await self.steps(self.exchange(payer, payee, mine), mine)
        return preimage, ids

    async def ends(self, payer, payee, mine, added, *, paid: bool):
        preimage, (a_id, b_id) = added
        if paid:
            payee.settle_htlc(preimage, b_id)
            payer.receive_htlc_settle(preimage, a_id)
        else:
            payee.fail_htlc(b_id)
            payer.receive_fail_htlc(a_id, error_bytes=None)
        await self.steps(self.exchange(payee, payer, mine), mine)

    async def attempt(self, mine, theirs, n: int, *, paid: bool = False):
        added = await self.adds(mine, theirs, mine, n)
        await asyncio.sleep(FLIGHT)
        await self.ends(mine, theirs, mine, added, paid=paid)

    def states_of_bytes(self, data):
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(data.decode().strip()), self.lw._channel_backup_key())
        return {r.channel_id: r for r in map(ChannelStateRecord.from_bytes, pkg.states)}

    def writes(self, places=PLACES):
        return {name: sum(n == name for _t, n, _d in self.docs.log) for name in places}

    def last(self, name='a.txt'):
        """what the last write put there: channel id -> (kind, ctn)"""
        data = [d for _t, n, d in self.docs.log if n == name][-1:]
        return {c: (r.kind, r.ctn) for c, r in self.states_of_bytes(data[0]).items()} if data else None

    def live(self, kind='clean'):
        return {mine.channel_id: (kind, mine.get_latest_ctn(LOCAL)) for mine, _t in self.pairs}

    async def calm_now(self, b, places=PLACES):
        """the wait is over (an hour in these cells): every place gets the live state"""
        b.quiet = 0
        self.event(self.pairs[0][0])
        want = self.live()
        self.assertTrue(await self.until(lambda: all(self.last(name) == want for name in places)), (want, self.last()))
        self.assertTrue(await self.until(lambda: len(b._verified) == len(places) and all(
            p['written_hash'] == b.package().hash.hex() and not p['error'] for p in self.store(self.lw)['places'])))
        b.quiet = HOUR

    def hold_reads(self, *names):
        """the reads of these places hang until the event is set; go.began: one of them hangs now"""
        real, go = self.docs.read, threading.Event()
        go.began = threading.Event()

        def read(uri, n):
            if uri.rsplit('/', 1)[-1] in names:
                go.began.set()
                go.wait(60)
            return real(uri, n)
        self.docs.read = read
        self.addCleanup(go.set)
        return go

    def exposure(self, places=PLACES):
        """the longest time a place held a closable state of a channel that was revoked"""
        spans = [0.0]
        for name in places:
            held = [(0.0, self.start)] + [(t, self.states_of_bytes(d)) for t, n, d in self.docs.log if n == name]
            for i, (t, states) in enumerate(held):
                end = held[i + 1][0] if i + 1 < len(held) else time.monotonic()
                for cid, r in states.items():
                    dead = min((at for at, c, ctn in self.revoked if c == cid and ctn > r.ctn), default=None)
                    if r.kind == 'clean' and dead is not None and dead < end:
                        spans.append(end - max(t, dead))
        return max(spans)


class TestTheCount(_Payments):

    async def test_a_payment_of_many_attempts_and_the_next_one(self):  # BR-794, acceptance 1; edit E8
        b = await self.ready()
        counts = []
        for payment in (1, 2):
            for n in range(ATTEMPTS):
                await self.attempt(*self.pairs[n % 3], 100 * payment + n, paid=n == ATTEMPTS - 1)
            await asyncio.sleep(0.3)
            counts.append(self.writes())
            await self.calm_now(b)
            counts.append(self.writes())
        self.assertEqual([dict.fromkeys(PLACES, n) for n in (3, 4, 7, 8)], counts)  # three channels leave calm, one end; twice
        self.assertLess(self.exposure(), BOUND)

    async def test_the_end_comes_by_itself(self):
        """the product's own wake: no event after the payment's last one"""
        b = await self.ready(quiet=0.5, hold_max=15.0)
        for n in range(6):
            await self.attempt(*self.pairs[n % 3], n + 1)
        self.assertTrue(await self.until(lambda: all(self.last(name) == self.live() for name in PLACES)))
        self.assertLess(self.exposure(), BOUND)

    async def test_an_incoming_payment(self):
        """the first thing the wallet saves of it is its own revocation: the closable state in the file is dead at that moment"""
        b = await self.ready(channels=1)
        mine, theirs = self.pairs[0]
        await self.attempt(mine, theirs, 1, paid=True)      # the other node has something to send
        await self.calm_now(b)
        before = len(self.docs.log)
        added = await self.adds(theirs, mine, mine, 2)
        self.assertTrue(await self.until(lambda: self.last()[mine.channel_id][0] == 'stale'))
        await self.ends(theirs, mine, mine, added, paid=True)
        await asyncio.sleep(0.3)
        self.assertEqual(3, len(self.docs.log) - before)    # one `stale` in each place, nothing at the end yet
        await self.calm_now(b)
        self.assertEqual(6, len(self.docs.log) - before)
        self.assertTrue(0 < self.exposure() < BOUND, self.exposure())

    async def test_a_channel_the_payment_does_not_touch_and_parts_that_hang(self):  # acceptance 2
        b = await self.ready()
        idle, hangs = self.pairs[2][0], self.pairs[1][0]
        await self.adds(*self.pairs[1], hangs, 1)
        await self.attempt(*self.pairs[0], 2, paid=True)
        self.assertTrue(await self.until(lambda: (self.last() or {}).get(self.pairs[0][0].channel_id, ('',))[0] == 'stale'))
        during = self.last()
        b.hold_max = 0                                      # the longest wait is over; the HTLC still hangs
        b.quiet = 0
        self.event(hangs)
        paid = self.pairs[0][0].channel_id
        self.assertTrue(await self.until(lambda: self.last()[paid][0] == 'clean'))
        self.assertEqual([('clean', 0)] * 2, [during[idle.channel_id], self.last()[idle.channel_id]])
        self.assertEqual({paid: ('clean', 2), hangs.channel_id: ('stale', 1), idle.channel_id: ('clean', 0)}, self.last())


def record(cid, kind='clean', ctn=0, secrets=0, saved_at=100):
    clean = kind == 'clean'
    return ChannelStateRecord(channel_id=cid, kind=kind, ctn=ctn, saved_at=saved_at, remote_multisig=b'\2' * 33,
                              remote_delayed_basepoint=b'\2' * 33, revocation_index=1000 - secrets, revocation_buckets=(),
                              commitment=b'tx%d' % ctn if clean else None, remote_sig=b'\7' * 64 if clean else None)


class TestTheRule(_Payments):
    """what a package says (plan v1 D1-D3): `rounds` is a script of (time, {channel: live record}, the channels that changed since)"""
    X, Y = b'\x0a' * 32, b'\x0b' * 32

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.b = self.make(self.alice(), start=False)
        del self.b.quiet, self.b.quiet_away     # the product's own waits: the times typed below are 5, 2 and 150 s

    def round(self, now, live, closed=frozenset()):
        """one round of the coordinator without its places: channel -> (kind, ctn, secrets) of the package; when the next is due"""
        b = self.b
        for cid, r in live.items():
            key = r.kind, r.ctn, r.revocation_index
            if b._changed.get(cid, (None,))[0] != key:
                b._changed[cid] = key, now
        said, waiting = b._said(sorted(live.items()), closed, now)
        b._given = dict(said)
        due = b._hold_ends(sorted(live.items()), waiting, now)
        b._handed_out(due)
        return {cid: (r.kind, r.ctn, 1000 - r.revocation_index) for cid, r in said}, due

    def test_a_row_each(self):
        X = self.X
        rows = {   # given, live -> what the package says ten milliseconds after the change
            'the same': (record(X, ctn=3), record(X, ctn=3, saved_at=7), ('clean', 3, 0)),
            'left calm': (record(X, ctn=3), record(X, 'stale', 3), ('stale', 3, 0)),
            'calm again already': (record(X, ctn=3), record(X, ctn=5, secrets=2), ('stale', 5, 2)),
            'only secrets': (record(X, ctn=3), record(X, ctn=3, secrets=1), ('clean', 3, 1)),
            'newer stale': (record(X, 'stale', 3), record(X, 'stale', 4, 1), ('stale', 3, 0)),
            'calm after stale': (record(X, 'stale', 3), record(X, ctn=5, secrets=2), ('stale', 3, 0)),
            'final after clean': (record(X, ctn=3), record(X, 'final', 3), ('final', 3, 0)),
            'final after stale': (record(X, 'stale', 3), record(X, 'final', 5), ('final', 5, 0)),
        }
        got = {}
        for name, (given, live, _want) in rows.items():
            self.b._given, self.b._hold_since, self.b._changed = {X: given}, None, {X: (None, 1000.0)}
            got[name] = self.round(1000.01, {X: live})[0][X]
        self.assertEqual({name: want for name, (_g, _l, want) in rows.items()}, got)
        self.b._given, self.b._changed = {X: record(X, 'stale', 3)}, {}
        self.assertEqual(('clean', 5, 0), self.round(1000.0, {X: record(X, ctn=5)}, frozenset([X]))[0][X])   # closed on the chain

    def test_a_closable_state_is_the_live_one_or_none(self):
        b, X = self.b, self.X
        said, _w = b._said([(X, record(X, ctn=1))], frozenset(), 1.0)
        b._given = dict(said)
        b._changed[X] = 'x', 2.0
        (_cid, r), = b._said([(X, record(X, ctn=3, saved_at=9))], frozenset(), 2.0)[0]
        self.assertEqual(('stale', 3, None, None), (r.kind, r.ctn, r.commitment, r.remote_sig))
        r.to_bytes()    # a record a reader takes

    def test_until_every_channel_is_calm(self):
        X, Y, idle = self.X, self.Y, {self.Y: record(self.Y)}
        got = [
            self.round(0, {X: record(X), **idle}),
            self.round(10, {X: record(X, 'stale'), **idle}),
            self.round(11, {X: record(X, ctn=2), **idle}),                          # calm: due 5 s later
            self.round(13, {X: record(X, ctn=2), Y: record(Y, 'stale')}),           # another part leaves: X waits with it
            self.round(40, {X: record(X, ctn=2), Y: record(Y, 'stale')}),           # it hangs
            self.round(41, {X: record(X, ctn=2), Y: record(Y, ctn=2)}),
            self.round(45.9, {X: record(X, ctn=2), Y: record(Y, ctn=2)}),
            self.round(46, {X: record(X, ctn=2), Y: record(Y, ctn=2)}),
        ]
        c0, c2, s0 = ('clean', 0, 0), ('clean', 2, 0), ('stale', 0, 0)
        self.assertEqual([
            ({X: c0, Y: c0}, None), ({X: s0, Y: c0}, None), ({X: s0, Y: c0}, 16), ({X: s0, Y: s0}, 161), ({X: s0, Y: s0}, 161),
            ({X: s0, Y: s0}, 46), ({X: s0, Y: s0}, 46), ({X: c2, Y: c2}, None)], got)

    def test_at_most_hold_max_and_then_anew(self):
        """X was used once, Y never rests: at the end X gets its clean state, Y its newest secrets, and the next wait is a whole one"""
        X, Y = self.X, self.Y
        self.round(0, {X: record(X), Y: record(Y)})
        self.round(1, {X: record(X, 'stale'), Y: record(Y, 'stale')})
        got = {}
        for t in range(2, 400):
            said, due = self.round(t, {X: record(X, ctn=2), Y: record(Y, 'stale' if t % 2 else 'clean', t, t)})
            if not got or said != got[max(got)]:
                got[t] = said
        s = 'stale'
        self.assertEqual({2: {X: (s, 0, 0), Y: (s, 0, 0)}, 152: {X: ('clean', 2, 0), Y: (s, 152, 152)},
                          302: {X: ('clean', 2, 0), Y: (s, 302, 302)}}, got)

    def test_a_second_payment_waits_as_the_first_did(self):  # the check's predicted break
        X = self.X
        self.round(0, {X: record(X)})
        for start in (1, 200):
            self.round(start, {X: record(X, 'stale', start)})
            for t in range(start + 1, start + 100):
                said, _due = self.round(t, {X: record(X, 'stale' if t % 2 else 'clean', t)})
                self.assertEqual((t, ('stale', start, 0)), (t, said[X]))
            self.round(start + 100, {X: record(X, ctn=start + 100)})
            self.assertEqual('clean', self.round(start + 105, {X: record(X, ctn=start + 100)})[0][X][0])

    def test_a_wait_that_ended_otherwise_is_forgotten(self):  # edit E10
        """X was closed while it waited; Y's wait, minutes later, is a whole one"""
        X, Y, c0 = self.X, self.Y, record(self.Y)
        self.round(0, {X: record(X), Y: c0})
        self.round(1, {X: record(X, 'stale'), Y: c0})
        self.assertEqual(152, self.round(2, {X: record(X, 'stale', 1), Y: c0})[1])
        final = record(X, 'final', 1)
        self.assertEqual(({X: ('final', 1, 0), Y: ('clean', 0, 0)}, None), self.round(3, {X: final, Y: c0}))
        self.round(200, {X: final, Y: record(Y, 'stale')})
        self.assertEqual(({X: ('final', 1, 0), Y: ('stale', 0, 0)}, 351), self.round(201, {X: final, Y: record(Y, 'stale', 1)}))

    def test_the_app_is_left(self):  # edit E2
        X, Y, b = self.X, self.Y, self.b
        self.round(0, {X: record(X), Y: record(Y)})
        self.round(1, {X: record(X, 'stale'), Y: record(Y, 'stale')})
        live = {X: record(X, ctn=2), Y: record(Y, 'stale', 1, 1)}
        self.assertEqual({X: ('stale', 0, 0), Y: ('stale', 0, 0)}, self.round(2, live)[0])
        b._note_away(Qt.ApplicationState.ApplicationInactive)
        self.assertEqual({X: ('stale', 0, 0), Y: ('stale', 0, 0)}, self.round(2.1, live)[0])
        b._note_away(Qt.ApplicationState.ApplicationSuspended)
        self.assertEqual({X: ('clean', 2, 0), Y: ('stale', 1, 1)}, self.round(2.2, live)[0])
        live[Y] = record(Y, ctn=2, secrets=2)               # away: the pause of the base
        self.assertEqual((('stale', 1, 1), 5.0), (self.round(3, live)[0][Y], self.round(3, live)[1]))
        self.assertEqual(('clean', 2, 2), self.round(5, live)[0][Y])
        self.round(6, {**live, Y: record(Y, 'stale', 2, 2)})
        b._note_away(Qt.ApplicationState.ApplicationActive)
        live[Y] = record(Y, ctn=4)
        self.assertEqual(12, self.round(7, live)[1])        # in front again: 5 s


class TestTheEvents(_Payments):

    async def test_an_event_that_changes_nothing_puts_nothing_off(self):  # edit E1
        b = await self.ready(channels=1)
        mine, theirs = self.pairs[0]
        await self.attempt(mine, theirs, 1)
        at = b._changed[mine.channel_id][1]
        for _ in range(5):          # its peer gone, back, reestablished
            await asyncio.sleep(0.01)
            self.event(mine)
        self.assertEqual(at, b._changed[mine.channel_id][1])
        await self.adds(mine, theirs, mine, 2)
        self.assertGreater(b._changed[mine.channel_id][1], at)


class _App(QObject):
    """stands for QGuiApplication: a state and its signal"""
    applicationStateChanged = pyqtSignal(Qt.ApplicationState)
    the = None
    state = Qt.ApplicationState.ApplicationActive

    @classmethod
    def instance(cls):
        return cls.the

    @classmethod
    def applicationState(cls):
        return cls.state

    def sets(self, state):
        _App.state = state
        self.applicationStateChanged.emit(state)


class TestTheAppIsLeft(_Payments):  # edit E2, K4

    async def asyncSetUp(self):
        await super().asyncSetUp()
        _App.the, _App.state = _App(), Qt.ApplicationState.ApplicationActive
        patch = mock.patch.object(qeapp, 'QGuiApplication', _App)
        patch.start()
        self.addCleanup(patch.stop)

    async def test_what_waits_goes_out(self):
        b = await self.ready(channels=2)
        (calm, calm_peer), (hangs, hangs_peer) = self.pairs
        await self.adds(hangs, hangs_peer, hangs, 1)
        await self.attempt(calm, calm_peer, 2, paid=True)
        self.assertTrue(await self.until(lambda: {k for k, _n in (self.last('c.txt') or {}).values()} == {'stale'}))
        await self.at_rest(b)
        real, go, threads = b._compute_on_loop, threading.Event(), []

        def compute():
            threads.append(threading.current_thread())
            go.wait(15)
            return real()
        b._compute_on_loop = compute
        _App.the.sets(Qt.ApplicationState.ApplicationInactive)
        await asyncio.sleep(0.2)
        inactive = len(threads)
        _App.the.sets(Qt.ApplicationState.ApplicationSuspended)
        returned = len(self.docs.log)       # the slot is back on this (the GUI) thread while the round stands in its first step
        self.assertTrue(await self.until(lambda: threads))
        stands = len(self.docs.log)
        go.set()
        want = {calm.channel_id: ('clean', 2), hangs.channel_id: ('stale', 1)}
        self.assertTrue(await self.until(lambda: all(self.last(n) == want for n in PLACES)), self.last())
        self.assertEqual((0, stands, True), (inactive, returned, threads[0] is b._coordinator))

    async def test_a_leave_with_nothing_waiting(self):
        """a leave is a round, not a look at the places: no read, no write"""
        b = await self.ready(channels=1)
        reads, real = [], self.docs.read
        self.docs.read = lambda uri, n: (reads.append(uri), real(uri, n))[1]
        for state in (Qt.ApplicationState.ApplicationSuspended, Qt.ApplicationState.ApplicationHidden):
            await self.a_round(b, lambda: _App.the.sets(state))
            _App.the.sets(Qt.ApplicationState.ApplicationActive)
        self.assertEqual(([], []), (reads, self.docs.tries))

    async def test_its_round_raises(self):
        """before its package is made: the repeat still knows that the app was left"""
        b = await self.ready(channels=2, delays=(0.3, HOUR))
        (calm, calm_peer), (hangs, hangs_peer) = self.pairs
        await self.adds(hangs, hangs_peer, hangs, 1)
        await self.attempt(calm, calm_peer, 2, paid=True)
        self.assertTrue(await self.until(lambda: {k for k, _n in (self.last('c.txt') or {}).values()} == {'stale'}))
        await self.at_rest(b)
        real, raised = b._package_of, []

        def package_of(*a, **k):
            if not raised:
                raised.append(1)
                raise RuntimeError('the package')
            return real(*a, **k)
        b._package_of = package_of
        _App.the.sets(Qt.ApplicationState.ApplicationSuspended)
        want = {calm.channel_id: ('clean', 2), hangs.channel_id: ('stale', 1)}
        self.assertTrue(await self.until(lambda: all(self.last(n) == want for n in PLACES), timeout=5.0), self.last())
        self.assertEqual([1], raised)

    async def test_an_object_that_is_gone_follows_nothing(self):
        b = self.make(self.alice(), start=False)
        b._follow_app_state()
        source = qeapp._APP_STATE_SOURCES[_App.the]
        self.assertEqual((True, 1), (b._follows_state, len(source._followers)))
        b.stop()
        _App.the.sets(Qt.ApplicationState.ApplicationSuspended)
        self.assertEqual((0, False), (b._leaves, b._away))       # stopped: nothing is asked of it
        self.objects.remove(b)
        gone = weakref.ref(b)
        H.W.delete_qobject(b)
        del b
        gc.collect()
        _App.the.sets(Qt.ApplicationState.ApplicationActive)
        self.assertEqual((None, 0), (gone(), len(source._followers)))

    async def test_a_wallet_opened_while_the_app_is_away(self):
        _App.state = Qt.ApplicationState.ApplicationSuspended
        b = self.make(self.alice(), start=False)
        b._follow_app_state()
        self.assertEqual(True, b._away)


class TestTheQuit(_Payments):  # fix round 1, B-N1
    """stop_all on a thread of its own: in the app it stands on the GUI thread, and the asyncio loop runs on another one"""

    async def quits(self, deadline=cbm.STOP_DEADLINE):
        task = asyncio.ensure_future(asyncio.to_thread(cbm.QEChannelBackup.stop_all, deadline))
        self.assertTrue(await self.until(task.done), 'the quit does not end')
        await task

    async def a_payment_waits(self, places=PLACES, channels=2):
        b = await self.ready(channels=channels, places=places)
        if channels > 1:
            hangs, peer = self.pairs[1]
            await self.adds(hangs, peer, hangs, 1)
        await self.attempt(*self.pairs[0], 2, paid=True)
        self.assertTrue(await self.until(lambda: all('stale' in {k for k, _n in (self.last(n) or {}).values()} for n in places)))
        await self.at_rest(b)
        self.assertIsNotNone(b._again_at)
        self.docs.tries.clear()
        return b

    async def test_what_waits_is_written(self):
        b = await self.a_payment_waits()
        threads = b.threads()
        await self.quits()
        want = {self.pairs[0][0].channel_id: ('clean', 2), self.pairs[1][0].channel_id: ('stale', 1)}
        self.assertEqual([want] * 3, [self.last(n) for n in PLACES])
        self.assertEqual((sorted(PLACES), []), (sorted(self.docs.tries), [t.name for t in threads if t.is_alive()]))

    async def test_nothing_waits(self):
        b = await self.ready(channels=1)
        reads, real, rounds = [], self.docs.read, b.rounds_run
        self.docs.read = lambda uri, n: (reads.append(uri), real(uri, n))[1]
        with mock.patch.object(cbm.QEChannelBackup, '_leave', side_effect=AssertionError('a round')):
            await self.quits()
        self.assertEqual((0, [], []), (b.rounds_run - rounds, reads, self.docs.tries))

    async def test_a_place_too_slow_is_not_emptied(self):
        """its read ends in the last second of the wait, or not at all: the file keeps what it has, and the quit ends"""
        got = {}
        for name in ('slow', 'hangs'):
            b = await self.a_payment_waits(places=('a.txt',), channels=1)
            b.io_stall = 60.0
            before = self.last()
            if name == 'slow':
                self.docs.slow = cbm.QUIT_WAIT - cbm.QUIT_NO_OPEN / 2
            go = self.hold_reads('a.txt') if name == 'hangs' else threading.Event()
            await self.quits()
            held = go.is_set()
            go.set()
            await asyncio.sleep(1.0)
            got[name] = held, self.docs.tries, self.states_in(self.lw, os.path.join(self.dir, 'a.txt')).keys() == before.keys(), self.last() == before
        self.assertEqual(dict.fromkeys(('slow', 'hangs'), (False, [], True, True)), got)

    async def test_a_place_with_an_error_is_not_waited_for(self):
        """one good place, one that does not answer: the quit would wait for an hour, and ends when the good one is written"""
        b = await self.a_payment_waits(places=('a.txt', 'b.txt'), channels=1)
        b.io_stall = HOUR
        update_store(self.lw.wallet.db, lambda st: st['places'][1].update(error='io'))
        go = self.hold_reads('b.txt')
        with mock.patch.object(cbm.QEChannelBackup, 'quit_wait', HOUR):
            try:
                await self.quits(deadline=HOUR)
            finally:
                held = go.is_set()
                go.set()
        await asyncio.sleep(0.3)
        self.assertEqual((False, ['a.txt'], 'clean'), (held, self.docs.tries, self.last('a.txt')[self.pairs[0][0].channel_id][0]))

    async def test_a_place_with_an_error_is_not_opened(self):
        """it answers again just now, while another one is still waited for: nobody waits for its write, so it is not begun"""
        b = await self.a_payment_waits(places=('a.txt', 'b.txt'), channels=1)
        update_store(self.lw.wallet.db, lambda st: st['places'][1].update(error='io'))
        self.docs.slow = 0.2
        await self.quits()
        self.assertEqual(['a.txt'], self.docs.tries)

    async def test_a_write_under_way_is_waited_for(self):  # review B, N5
        """the wait for calm is over and nothing waits any more: the clean state is on its way to the place when the app quits"""
        b = await self.a_payment_waits(places=('a.txt',), channels=1)
        go = self.hold_reads('a.txt')
        b.quiet = 0
        self.event(self.pairs[0][0])
        self.assertTrue(await self.until(lambda: b._again_at is None and b._writers['f1'].busy()))
        threading.Timer(0.5, go.set).start()
        await self.quits()
        self.assertEqual((['a.txt'], {self.pairs[0][0].channel_id: ('clean', 2)}), (self.docs.tries, self.last()))

    async def test_a_check_is_not_waited_for(self):  # review B, N10
        """the app starts without a connection and is closed again: its first look at the place hangs, nothing is there to be written"""
        b = await self.ready(channels=1, places=('a.txt',))
        b.stop(join=5)
        go = self.hold_reads('a.txt')
        b = self.make(self.lw, self.docs, start=False)
        b.io_stall = HOUR
        b.start()
        self.assertTrue(await self.until(lambda: 'f1' in b._writers and b._writers['f1'].busy()))
        with mock.patch.object(cbm.QEChannelBackup, 'quit_wait', HOUR):
            try:
                await self.quits(deadline=HOUR)
            finally:
                held = go.is_set()
                go.set()
        self.assertEqual((False, []), (held, self.docs.tries))

    async def test_the_jobs_go_out_slowly(self):  # review B, P4
        """the quit waits for the round until its jobs are out: a writer's thread that takes its time to start loses nothing"""
        b = await self.a_payment_waits(places=('a.txt',), channels=1)
        real = b._writer
        b._writer = lambda pid: (time.sleep(0.5), real(pid))[1]
        await self.quits()
        self.assertEqual({self.pairs[0][0].channel_id: ('clean', 2)}, self.last())

    async def test_the_quit_does_not_wait_for_the_pause(self):  # review B, P5
        """its round starts at once, not after the pause that follows an event (2 s in the app, next to nothing in these cells)"""
        b = await self.a_payment_waits(places=('a.txt',), channels=1)
        b.debounce = HOUR
        await self.quits()
        self.assertEqual({self.pairs[0][0].channel_id: ('clean', 2)}, self.last())

    async def test_a_read_of_two_and_a_half_seconds(self):  # review B, P6
        """3 s of waiting, no file opened in the last one: the times are typed here"""
        await self.a_payment_waits(places=('a.txt',), channels=1)
        self.docs.slow = 2.5
        await self.quits()
        await asyncio.sleep(0.5)
        self.assertEqual([], self.docs.tries)


class TestAPlaceInTrouble(_Payments):

    async def test_a_place_that_lacks_the_mark_is_tried_at_every_change(self):  # plan v1 D4
        """its `stale` was refused; the package stands still, the next retry is far away"""
        b = await self.ready(channels=1, delays=(60.0,))
        mine, theirs = self.pairs[0]
        self.docs.refused.add('b.txt')
        await self.adds(mine, theirs, mine, 1)
        self.assertTrue(await self.until(lambda: self.place(self.lw, 'f2')['error'] == 'io'))
        package = b.package().hash
        tries = self.docs.tries.count('b.txt')
        self.docs.refused.clear()
        await self.adds(mine, theirs, mine, 2)
        self.assertTrue(await self.until(lambda: (self.last('b.txt') or {}).get(mine.channel_id, ('',))[0] == 'stale'))
        self.assertTrue(await self.until(lambda: self.writes()['a.txt'] == 1))
        await self.at_rest(b)
        self.assertEqual((package, 1), (b.package().hash, self.writes()['a.txt']))
        self.assertGreaterEqual(tries, 1)

    async def test_a_round_that_fails_after_its_package(self):  # edit E4
        """the end of the wait comes, the number cannot be saved: that round comes again, once, without an event"""
        b = await self.ready(channels=1)
        mine, theirs = self.pairs[0]
        await self.attempt(mine, theirs, 1, paid=True)
        self.assertTrue(await self.until(lambda: self.writes() == dict.fromkeys(PLACES, 1)))
        real, failed = b._text_for, []

        def text_for(package, *a):
            if not failed and package.states[mine.channel_id].kind == 'clean':
                failed.append(1)
                raise RuntimeError('the number could not be saved')
            return real(package, *a)
        b._text_for = text_for
        b.quiet = 0
        self.event(mine)
        self.assertTrue(await self.until(lambda: all(self.last(n) == self.live() for n in PLACES)))
        rounds = b.rounds_run
        await asyncio.sleep(1.0)
        self.assertEqual(([1], 0, None), (failed, b.rounds_run - rounds, b._again_at))

    async def raising(self, b, raises):
        """`raises()`: whether this round raises; the rounds so far: (monotonic time, raised)"""
        real, rounds = b._text_for, []

        def text_for(*a):
            rounds.append((time.monotonic(), bool(raises())))
            if rounds[-1][1]:
                raise RuntimeError('the round')
            return real(*a)
        b._text_for = text_for
        return rounds

    async def test_a_round_that_raises_when_a_channel_left_calm(self):
        """its event is spent: the closable state in the places is dead until the first repeat, no longer"""
        b = await self.ready(channels=1, delays=(0.5, HOUR))
        mine, theirs = self.pairs[0]
        rounds = await self.raising(b, lambda: not rounds)
        mine.add_htlc(UpdateAddHtlc(payment_hash=sha256(b'x'), amount_msat=50_000_000, cltv_abs=5, timestamp=0))
        mine.sign_next_commitment()
        self.event(mine)            # one event, and no other
        self.assertTrue(await self.until(lambda: all(self.last(n) == {mine.channel_id: ('stale', 0)} for n in PLACES)))
        self.assertEqual([True, False], [raised for _t, raised in rounds])
        self.assertGreaterEqual(rounds[1][0] - rounds[0][0], 0.5)

    async def test_what_a_raised_round_puts_off(self):
        """its own repeat only: the row is an hour long after the first one"""
        b = await self.ready(channels=1, delays=(0.1, HOUR))
        mine, _theirs = self.pairs[0]
        raises = [True]
        rounds = await self.raising(b, lambda: raises[0])
        self.event(mine)
        self.assertTrue(await self.until(lambda: len(rounds) == 2))
        await asyncio.sleep(0.5)
        self.assertEqual(2, len(rounds))
        got = []
        for act in (lambda: self.event(mine), lambda: b.request_write(None),
                    lambda: b._note_away(Qt.ApplicationState.ApplicationSuspended)):
            n = len(rounds)
            act()
            got.append(await self.until(lambda: len(rounds) > n, timeout=5))
        self.assertEqual([True] * 3, got)
        raises[0] = False                                   # a good one: from the beginning of the row again
        n = len(rounds)
        self.event(mine)
        self.assertTrue(await self.until(lambda: len(rounds) > n and b._again_at is None))
        raises[0], n = True, len(rounds)
        self.event(mine)
        self.assertTrue(await self.until(lambda: len(rounds) == n + 2, timeout=5))

    async def test_no_package_during_the_wait(self):  # plan v1 D5
        b = await self.ready(channels=1, quiet=0.6)
        mine, theirs = self.pairs[0]
        await self.attempt(mine, theirs, 1, paid=True)
        self.assertTrue(await self.until(lambda: self.writes() == dict.fromkeys(PLACES, 1)))
        real, b._compute_on_loop = b._compute_on_loop, mock.Mock(side_effect=RuntimeError('no package'))
        await asyncio.sleep(1.2)
        rounds = b._compute_on_loop.call_count
        b._compute_on_loop = real
        self.assertTrue(await self.until(lambda: all(self.last(n) == self.live() for n in PLACES)))
        self.assertTrue(1 <= rounds <= 10, rounds)      # the retries of the places, every 0.2 s here; never a spin

    async def test_a_slow_place(self):  # K1 (edit E5)
        """its read takes longer than the time between two rounds, for the whole payment"""
        b = await self.ready(channels=1, places=('a.txt',))
        b.io_stall = 30.0
        self.docs.slow = 0.4
        mine, theirs = self.pairs[0]
        t0 = time.monotonic()
        n = 0
        while time.monotonic() - t0 < 5.0:
            n += 1
            await self.attempt(mine, theirs, n)
            await asyncio.sleep(0.1)
        ended = time.monotonic()
        self.assertEqual(['stale'], [r[0] for r in (self.last() or {}).values()])
        self.assertLess(self.docs.log[0][0] - t0, (ended - t0) / 2)
        self.assertEqual({'a.txt': 1}, self.writes(('a.txt',)))


    async def test_a_channel_leaves_calm_while_its_clean_state_is_on_the_way(self):
        """the other side of K1: a job of ANOTHER package that waits does stop the one that runs"""
        b = await self.ready(channels=1, places=('a.txt',))
        b.io_stall = 60.0
        mine, theirs = self.pairs[0]
        await self.attempt(mine, theirs, 1, paid=True)
        self.assertTrue(await self.until(lambda: self.writes(('a.txt',)) == {'a.txt': 1} and self.place(self.lw)['written_hash'] == b.package().hash.hex()))
        await self.at_rest(b)
        real, reading, go = self.docs.read, threading.Event(), threading.Event()

        def read(uri, n):
            reading.set()
            go.wait(30)
            return real(uri, n)
        self.docs.read = read
        self.addCleanup(go.set)
        b.quiet = 0
        self.event(mine)
        self.assertTrue(await self.until(reading.is_set))       # the clean state's job reads
        running = b.package().states[mine.channel_id].kind
        b.quiet = HOUR
        await self.adds(mine, theirs, mine, 2)
        self.assertTrue(await self.until(lambda: b._writers['f1']._newer_waiting()))
        go.set()
        self.assertTrue(await self.until(lambda: len(self.docs.log) >= 2))
        await asyncio.sleep(0.3)
        kinds = [self.states_of_bytes(d)[mine.channel_id].kind for _t, _n, d in self.docs.log]
        self.assertEqual(('clean', ['stale', 'stale']), (running, kinds))


class TestARequest(_Payments):  # acceptance 3; plan v1 D3

    async def test_in_the_middle_of_a_payment(self):
        b = await self.ready(channels=1)
        mine, theirs = self.pairs[0]
        behind = []
        self.lw.note_channels_behind = behind.append
        await self.attempt(mine, theirs, 1)
        self.assertTrue(await self.until(lambda: self.writes() == dict.fromkeys(PLACES, 1)))
        await self.attempt(mine, theirs, 2)
        first = self.last()[mine.channel_id]
        await self.a_round(b, lambda: b.request_write(None))        # a check: every place holds what the package says
        checked = self.writes()
        path = self.file('new.txt')                                 # a new place
        self.add_place(self.lw, path, pid='f9')
        res = await asyncio.wait_for(asyncio.wrap_future(b.request_write(['f9']).done), 15)
        self.assertTrue(await self.until(lambda: self.writes() == dict.fromkeys(PLACES, 2)))
        want = 'stale', mine.get_latest_ctn(LOCAL)
        r = self.states_of_bytes(self.docs.cloud['new.txt'])[mine.channel_id]
        self.assertEqual(('stale', 4), want)
        self.assertEqual((dict.fromkeys(PLACES, 1), True, want, want, mine.revocation_store.storage['index'], []),
                         (checked, res['f9'].ok, (r.kind, r.ctn), self.last()[mine.channel_id], r.revocation_index, behind))
        self.assertNotEqual(first, want)
        with open(path, 'wb') as f:                                 # «Write again» on a file that does not open
            f.write(b'garbage')
        self.assertEqual('unreadable', (await asyncio.wrap_future(b.request_write(['f9']).done))['f9'].error)
        self.assertTrue((await asyncio.wrap_future(b.write_again('f9').done))['f9'].ok)
        await self.calm_now(b, (*PLACES, 'new.txt'))

    async def test_a_channel_opened_and_one_closed(self):
        b = await self.ready(channels=2)
        (used, peer), (closes, _p) = self.pairs
        await self.attempt(used, peer, 1)
        self.assertTrue(await self.until(lambda: self.writes() == dict.fromkeys(PLACES, 1)))
        opened, _t = self.pair(self.lw, own=True, seed=b'\x61' * 32)
        self.event(opened)
        self.assertTrue(await self.until(lambda: all(opened.channel_id in self.last(n) for n in PLACES)))
        after_opening = self.last()
        closes._state = ChannelState.CLOSED
        self.event(closes)
        self.assertTrue(await self.until(lambda: self.last()[closes.channel_id][0] == 'final'))
        self.assertEqual({used.channel_id: ('stale', 2), closes.channel_id: ('clean', 0), opened.channel_id: ('clean', 0)}, after_opening)
        self.assertEqual({used.channel_id: ('stale', 2), closes.channel_id: ('final', 0), opened.channel_id: ('clean', 0)}, self.last())

    async def test_killed_in_the_middle(self):
        b = await self.ready(channels=2)
        (used, peer), (idle, _p) = self.pairs
        await self.attempt(used, peer, 1)
        self.assertTrue(await self.until(lambda: self.writes() == dict.fromkeys(PLACES, 1)))
        b.stop(join=3)
        left = self.last()
        b = self.make(self.lw, self.docs, start=False)
        b.quiet = b.hold_max = HOUR
        b.start()
        self.assertTrue(await self.until(lambda: all(self.last(n) == self.live() for n in PLACES)))
        self.assertEqual({used.channel_id: 'stale', idle.channel_id: 'clean'}, {c: k for c, (k, _n) in left.items()})


class TestWhatIsReadIsNotWrittenAgain(_Payments):  # BR-801; plan v1 D6, edit E3 as altered

    async def one(self, **kw):
        b = await self.ready(channels=1, places=('a.txt',), **kw)
        return b, self.pairs[0][0]

    async def press(self, b):
        return (await asyncio.wait_for(asyncio.wrap_future(b.request_write(['f1']).done), 15))['f1']

    def fails(self, error='io'):
        update_store(self.lw.wallet.db, lambda st: st['places'][0].update(error=error))

    async def test_a_check_slower_than_the_stall(self):  # review B, N6
        """the app starts, the place holds our current copy, and its read takes longer than IO_STALL: the error that the slow read itself
        leaves is no reason to write the copy again"""
        b, _mine = await self.one()
        b.stop(join=5)
        self.docs.slow = 1.0
        b = self.make(self.lw, self.docs, start=False)
        b.io_stall, b.retry_delays = 0.1, (HOUR,)
        b.start()
        self.assertTrue(await self.until(lambda: self.place(self.lw)['error'] == 'timeout'))
        await self.at_rest(b)
        self.assertEqual((None, []), (self.place(self.lw)['error'], self.docs.tries))

    async def test_a_check_leaves_an_error_that_is_not_its_own(self):  # review B, N9
        """a round cannot put the package together while a check reads: the place keeps that error and its retry"""
        b, _mine = await self.one(delays=(HOUR,))
        go = self.hold_reads('a.txt')
        look = b.request_write(['f1'])
        self.assertTrue(await self.until(go.began.is_set))  # (not busy(): that is true while the check still waits for its thread)
        b._set_place_error('f1', 'package')
        go.set()
        answer = (await asyncio.wait_for(asyncio.wrap_future(look.done), 15))['f1']
        self.assertEqual((True, 'package', True, []), (answer.ok, self.place(self.lw)['error'], 'f1' in b._retry, self.docs.tries))

    async def test_a_write_refused_at_its_close(self):
        """the provider's local file has our bytes, its cloud has the revoked state: only a write that returned is a copy"""
        b, mine = await self.one()
        self.docs.refuse_close['a.txt'] = 1
        self.docs.cloud['a.txt'] = None
        await self.adds(mine, self.pairs[0][1], mine, 1)
        self.assertTrue(await self.until(lambda: self.docs.cloud['a.txt']))
        self.assertTrue(await self.until(lambda: self.place(self.lw)['error'] is None))
        self.assertEqual(('stale', 2), (self.states_of_bytes(self.docs.cloud['a.txt'])[mine.channel_id].kind, len(self.docs.tries)))

    async def test_the_same_package_again_over_an_older_copy(self):
        """written once, brought back by a sync, written again and refused: that it was written before proves nothing"""
        b, mine = await self.one(delays=(0.3,))
        path = os.path.join(self.dir, 'a.txt')
        with open(path, 'rb') as f:
            older = f.read()
        await self.attempt(mine, self.pairs[0][1], 1, paid=True)
        await self.calm_now(b, ('a.txt',))
        self.assertEqual(b.package().hash.hex(), self.place(self.lw)['written_hash'])
        with open(path, 'wb') as f:
            f.write(older)
        self.docs.cloud['a.txt'] = older
        self.docs.refuse_close['a.txt'], self.docs.tries[:] = 1, []
        first = await self.press(b)
        self.assertEqual(('io', older), (first.error, self.docs.cloud['a.txt']))
        self.assertTrue(await self.until(lambda: self.place(self.lw)['error'] is None))
        self.assertEqual((2, ('clean', 2)), (len(self.docs.tries), self.last()[mine.channel_id]))
        self.assertNotEqual(older, self.docs.cloud['a.txt'])

    async def test_two_looks_a_moment_apart(self):
        """a sync app brought an older copy back; the first look writes ours over it and is refused at the close, the second one then reads our
        bytes in the local file: they are no copy, so it writes them again"""
        b, mine = await self.one(delays=(1.0,) * 3)
        path = os.path.join(self.dir, 'a.txt')
        with open(path, 'rb') as f:
            older = f.read()
        await self.attempt(mine, self.pairs[0][1], 1, paid=True)
        await self.calm_now(b, ('a.txt',))
        await asyncio.sleep(0.3)
        with open(path, 'wb') as f:
            f.write(older)
        self.docs.cloud['a.txt'] = older
        self.docs.refuse_close['a.txt'], self.docs.tries[:] = 1, []
        real, reading, go = self.docs.read, threading.Event(), threading.Event()

        def read(uri, n):
            reading.set()
            go.wait(30)
            return real(uri, n)
        self.docs.read = read
        self.addCleanup(go.set)
        b.io_stall = 60.0
        looks = [b.request_write(['f1'])]
        self.assertTrue(await self.until(reading.is_set))
        looks.append(b.request_write(['f1']))
        self.assertTrue(await self.until(b._writers['f1']._newer_waiting))
        go.set()
        answers = [(await asyncio.wait_for(asyncio.wrap_future(r.done), 15))['f1'] for r in looks]
        self.assertTrue(await self.until(lambda: self.place(self.lw)['error'] is None))
        r = self.states_of_bytes(self.docs.cloud['a.txt'])[mine.channel_id]
        self.assertEqual((('clean', 2), 'io', 2), ((r.kind, r.ctn), answers[0].error, len(self.docs.tries)))

    async def test_no_answer_to_the_read_back(self):
        """the write returned; the next look finds it there"""
        b, mine = await self.one(delays=(0.3,))
        real, silent = self.docs.read, []

        def read(uri, n):
            if self.docs.tries and not silent:
                silent.append(1)
                raise qesaf.DocumentIOError('no answer')
            return real(uri, n)
        self.docs.read = read
        opened, _t = self.pair(self.lw, own=True, seed=b'\x61' * 32)
        self.event(opened)
        self.assertTrue(await self.until(lambda: self.place(self.lw)['error'] == 'io'))
        meanwhile = b.state_view().lines[0], b.detailsFor(opened.channel_id.hex()).split('\n')[0]
        self.assertTrue(await self.until(lambda: self.place(self.lw)['error'] is None))
        p = self.place(self.lw)
        self.assertEqual((1, b.package().hash.hex(), sorted(c.hex() for c in b.package().ids), 2),
                         (len(self.docs.tries), p['written_hash'], p['written_ids'], p['written_seq']))
        self.assertEqual((CHANGED, CHANGED), meanwhile)         # never «A new channel is not in the backup yet»

    async def test_after_a_restart_with_a_stored_error(self):
        b, _mine = await self.one()
        b.stop(join=3)
        self.fails()
        b = self.make(self.lw, self.docs, start=False)
        b.start()
        self.assertTrue(await self.until(lambda: 'f1' in b._verified))
        self.fails()
        self.assertTrue((await self.press(b)).ok)               # known now: read only
        self.assertEqual(1, len(self.docs.tries))

    async def test_the_proof_is_of_this_place(self):
        """the time and the number of the write stay; another URI, or the place unticked: written again"""
        b, _mine = await self.one()
        update_store(self.lw.wallet.db, lambda st: st['places'][0].update(written_ts=1000, clean_writes=1))
        self.fails()
        self.assertTrue((await self.press(b)).ok)
        p = self.place(self.lw)
        self.assertEqual((0, 1000, 1, 1, None), (len(self.docs.tries), p['written_ts'], p['written_seq'], p['clean_writes'], p['error']))
        with open(os.path.join(self.dir, 'a.txt'), 'rb') as f:
            other = self.file('other.txt', f.read())
        update_store(self.lw.wallet.db, lambda st: st['places'][0].update(uri=qesaf.PlainDocuments.uri_for(other)))
        self.fails()
        self.assertTrue((await self.press(b)).ok)
        self.assertEqual(['other.txt'], self.docs.tries)
        stored = dict(self.place(self.lw))
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.setDraftManual(True)
        self.assertTrue(b.commitEdit())
        update_store(self.lw.wallet.db, lambda st: st.update(places=[dict(stored, error='io')]))
        self.assertTrue((await self.press(b)).ok)
        self.assertEqual(['other.txt'] * 2, self.docs.tries)


class TestTheWords(_Payments):  # acceptance 4

    async def test_the_phases_of_a_payment(self):
        b = await self.ready(channels=2)
        (mine, theirs), (other, _p) = self.pairs
        got = {}

        def says(name):
            QCoreApplication.processEvents()
            page = b.detailsFor(mine.channel_id.hex()).split('\n')
            got[name] = b.state_view().title, page[0].split(' · ')[0], page[1].split(' · T')[0] if len(page) > 1 else ''
        self.docs.refused.update(PLACES)
        added = await self.adds(mine, theirs, mine, 1)
        self.assertTrue(await self.until(lambda: self.place(self.lw)['error'] == 'io'))
        self.docs.refused.clear()
        self.assertTrue(await self.until(lambda: self.writes() == dict.fromkeys(PLACES, 1) and len(b._verified) == 3))
        says('marked')
        await self.ends(mine, theirs, mine, added, paid=False)
        await asyncio.sleep(0.2)
        says('between two attempts')
        await self.attempt(mine, theirs, 2, paid=True)
        await asyncio.sleep(0.2)
        says('over')
        now = time.time()
        await self.calm_now(b)
        says('written')
        written = 'Channel backup written', 'In the channel backup'
        self.assertEqual({'marked': (*written, IN_PROGRESS), 'between two attempts': (*written, IN_PROGRESS), 'over': (*written, IN_PROGRESS),
                          'written': (*written, f'State written · No. 4 · {cbm._fmt_when(now)}')}, got)

    async def test_a_long_wait_does_not_use_up_the_grace(self):
        """the clean state of a channel calm for minutes is handed out now: the card does not say that it is late"""
        b = await self.ready(channels=1)
        await self.attempt(*self.pairs[0], 1, paid=True)
        self.assertTrue(await self.until(lambda: self.writes() == dict.fromkeys(PLACES, 1) and len(b._verified) == 3))
        await self.at_rest(b)
        self.docs.refused.update(PLACES)
        with mock.patch.object(cbm.time, 'time', lambda real=time.time: real() + 100):
            b.quiet = 0
            self.event(self.pairs[0][0])
            self.assertTrue(await self.until(lambda: [p['error'] for p in self.store(self.lw)['places']] == ['io'] * 3))
            QCoreApplication.processEvents()
            self.assertEqual((8, 'Checking the file…'), (b.state_view().number, b.state_view().title))


class _Files(H._Heals):
    """one place through the real AndroidDocuments"""

    def says(self, b, chan):
        """the card's line, the row, whether it is framed, the first line of the channel's page"""
        row = b.places[0]
        return (b.state_view().lines[0], row['status'].split('\n')[0].split(' · last')[0], row['trouble'],
                b.detailsFor(chan.channel_id.hex()).split('\n')[0].split(' · ')[0])

    def no_room(self):
        """every open for writing empties the file, as Android's «wt» does, and the disk is full"""
        real = self.phone.openFileDescriptor

        def opened(uri, mode):
            if mode == 'r':
                return real(uri, mode)
            os.truncate(self.phone.path(uri), 0)
            return H._Pfd(os.open('/dev/full', os.O_WRONLY))
        self.phone.openFileDescriptor = opened

    async def two_channels(self):
        lw, b = await self.written_wallet((H.LATER, 60.0))
        self.path = os.path.join(self.dir, 'backup.txt')
        with open(self.path, 'rb') as f:
            self.older = f.read()
        chan = self.new_state(lw, 1)
        self.assertTrue(await self.until(lambda: chan.channel_id.hex() in self.place(lw)['written_ids'] and 'f1' in b._verified))
        return lw, b, chan


class TestAnEmptiedFile(_Files):  # BR-801; plan v1 D7, edit E6

    async def test_our_own_write_emptied_it(self):
        """a new state of the channel, no other change: the grace is not for an empty file"""
        lw, b = await self.written_wallet((H.LATER, 60.0))
        self.no_room()
        mine = self.mine
        H.pay_alice_to_bob(mine, self.theirs, b'\x31' * 32)
        util.trigger_callback('channel', lw.wallet, mine)
        await self.is_error(lw, 'io')
        got = [self.says(b, mine)]
        self.phone.how['backup.txt'] = [H.SILENT]
        await self.press(b)
        got.append(self.says(b, mine))
        self.assertEqual((0, [(CHANGED, 'Could not write', True, NOT_YET)] * 2),
                         (os.path.getsize(os.path.join(self.dir, 'backup.txt')), got))

    async def started_again(self, lw, b):
        """a look without an answer, then a new process: it reads our current copy, does not know that its write was finished, and writes"""
        self.phone.how['backup.txt'] = [H.SILENT]
        self.assertEqual('io', await self.press(b))
        b.stop(join=3)
        self.phone.how.clear()
        b = self.backup(lw, (H.LATER, 60.0))
        self.assertTrue(await self.until(lambda: os.path.getsize(self.path) == 0 and self.trail))
        await asyncio.sleep(0.2)
        return b

    async def test_emptied_after_our_current_copy_was_read(self):
        lw, b, chan = await self.two_channels()
        self.no_room()
        b = await self.started_again(lw, b)
        self.assertEqual((CHANGED, 'Could not write', True, NOT_YET), self.says(b, chan))
        self.assertNotIn('State written', b.detailsFor(chan.channel_id.hex()))

    async def test_something_else_is_read_back_after_our_current_copy(self):
        """the write goes through, then somebody else (a sync) empties the file"""
        lw, b, chan = await self.two_channels()
        real = self.docs.write_truncate

        def write_truncate(uri, data):
            real(uri, data)
            os.truncate(self.phone.path(uri), 0)
        self.docs.write_truncate = write_truncate
        b = await self.started_again(lw, b)
        self.assertEqual((CHANGED, 'Could not write', True, NOT_YET), self.says(b, chan))

    async def test_which_failure_says_that_it_was_emptied(self):
        def failed(call):
            with self.assertRaises(qesaf.DocumentError) as e:
                call()
            return getattr(e.exception, 'opened', False)

        class Refuses(H._Pfd):
            def close(self):
                super().close()
                raise OSError('refused')
        path = self.file('x.txt', b'old')
        plain = qesaf.PlainDocuments(self.dir)
        uri = plain.uri_for(path)
        got = {
            'no room': failed(lambda: qesaf.write_descriptor(H._Pfd(os.open('/dev/full', os.O_WRONLY)), b'x')),
            'refused at the close': failed(lambda: qesaf.write_descriptor(Refuses(os.open(path, os.O_WRONLY)), b'x')),
            'a plain file, no such file': failed(lambda: plain.write_truncate(uri + 'z', b'x')),
        }
        os.unlink(path)
        os.symlink('/dev/full', path)
        got['a plain file, no room'] = failed(lambda: plain.write_truncate(uri, b'x'))
        self.phone.writes['x.txt'] = [H.NO_PFD]
        got['not opened'] = failed(lambda: self.docs.write_truncate(self.uri('x.txt'), b'x'))
        self.assertEqual({'no room': True, 'refused at the close': True, 'a plain file, no such file': False,
                          'a plain file, no room': True, 'not opened': False}, got)


class TestTheCardAndThePage(_Files):  # BR-798; plan v1 D8 (3)

    async def test_side_by_side(self):
        """the two may differ in words, never in fact"""
        got = {}
        lw, b, chan = await self.two_channels()
        with open(self.path, 'wb') as f:         # a sync app brings back a copy without the second channel; the write is refused
            f.write(self.older)
        self.phone.writes['backup.txt'] = [H.NO_PFD]
        await self.press(b)
        got['older, the channel it lacks'] = self.says(b, chan)
        got['older, the channel it has'] = self.says(b, self.mine)
        open(self.path, 'wb').close()
        await self.press(b)
        got['emptied'] = self.says(b, self.mine)
        b.stop(join=3)
        lw, b, chan = await self.two_channels()     # another channel is new, its write is refused: the old ones are in the copy
        self.phone.writes['backup.txt'] = [H.NO_PFD]
        new = self.new_state(lw, 2)
        await self.is_error(lw, 'io')
        got['a third is new: itself'] = self.says(b, new)
        got['a third is new: the second'] = self.says(b, chan)
        b.stop(join=3)
        self.phone.writes['backup.txt'] = [H.NO_PFD]
        lw = self.alice()
        mine, _t = self.pair(lw, own=True)
        self.add_file(lw)
        b = self.backup(lw, (H.LATER,))
        await self.is_error(lw, 'io')
        got['a new place, still empty'] = self.says(b, mine)
        could_not = 'Could not write', True
        self.assertEqual({
            'older, the channel it lacks': (CHANGED, *could_not, NOT_YET), 'older, the channel it has': (CHANGED, *could_not, CHANGED),
            'emptied': (CHANGED, *could_not, NOT_YET),
            'a third is new: itself': (NEW_CHANNEL, *could_not, NOT_YET), 'a third is new: the second': (NEW_CHANNEL, *could_not, CHANGED),
            'a new place, still empty': (NEW_CHANNEL, *could_not, NOT_YET)}, got)

    async def test_the_page_by_the_error_of_the_place(self):
        lw, b = await self.written_wallet((H.LATER, 60.0))
        cid = self.mine.channel_id
        got = {}
        b._verified.clear()
        refused = {error: b._details_first(cid, [dict(self.place(lw), error=error)], locked=True) for error in ('gone', 'diverged', 'io')}
        for error in ('io', 'timeout', 'package', 'locked', 'gone', 'diverged', None):
            place = dict(self.place(lw), error=error, written_hash='00' * 32)
            got[error] = b._details_first(cid, [place]) if error else None
        got[None] = b._details_first(cid, [self.place(lw)])
        self.assertEqual({
            'io': UNCHECKED, 'timeout': UNCHECKED, 'package': UNCHECKED, 'locked': LOCKED,
            'gone': 'backup.txt: the file was not found or is no longer allowed. New changes are only on this phone.',
            'diverged': 'The backup place holds channels this wallet does not have. Writing is stopped so as not to erase them.',
            None: 'Checking the file…'}, got)
        self.assertEqual({'gone': got['gone'], 'diverged': got['diverged'], 'io': LOCKED}, refused)    # no unlock writes a refused place

    async def test_locked_and_refused(self):
        """the card and the page side by side: the wallet is locked, the file is gone"""
        lw, b = await self.written_wallet((H.LATER, 60.0))
        self.change(lw, error='gone')
        b._locked = True
        b._verified.clear()
        card = b.state_view()
        gone = 'backup.txt: the file was not found or is no longer allowed. New changes are only on this phone.'
        self.assertEqual((3, [gone], gone), (card.number, card.lines, b.detailsFor(self.mine.channel_id.hex()).split('\n')[0]))

    async def test_the_wallet_cannot_put_its_package_together(self):  # BR-798, 2
        lw, b = await self.written_wallet((H.LATER, 60.0))
        real, b._compute_on_loop = b._compute_on_loop, mock.Mock(side_effect=RuntimeError('no package'))
        self.assertEqual('package', await self.press(b))
        said = self.says(b, self.mine)
        b._compute_on_loop = real
        self.assertEqual((UNCHECKED, UNCHECKED, False, UNCHECKED), said)
        self.assertIsNone(await self.press(b))


class TestPlayServicesAreBack(H.D._Offline):  # BR-798, 1; K2

    async def refused(self, delays=(H.LATER,), others=()):
        lw, _m, _t, b = await self.written_wallet(delays=delays, others=others)
        self.glue.mode = H.UNAVAILABLE
        await self.new_channel(lw, 1)
        await self.is_error(lw, 'no_access')
        self.assertTrue(await self.until(lambda: self.dot(lw)))
        b.dotSeen()
        self.assertFalse(self.dot(lw))
        return lw, b

    async def silent(self, lw, b, n):
        """the services give access again, Drive does not answer"""
        self.glue.mode = None
        with mock.patch.object(qecloud.get_cloud(), '_base_url', H.D.closed_port()):
            await self.new_channel(lw, n)
            await self.is_error(lw, 'io')
            row = b.places[0]['status'].split(' · last')[0]
            await asyncio.sleep(0.3)
        return b.state_view().lines[0], row

    async def test_the_same_cause_is_told_once(self):
        lw, b = await self.refused()
        said = await self.silent(lw, b, 2)
        self.glue.mode = H.UNAVAILABLE
        await self.new_channel(lw, 3)
        await self.is_error(lw, 'no_access')
        await asyncio.sleep(0.5)
        self.assertEqual(((NEW_CHANNEL, 'Could not write'), False), (said, self.dot(lw)))

    async def test_another_cause_is_told(self):
        lw, b = await self.refused()
        await self.silent(lw, b, 2)
        self.glue.mode = H.DENIED
        await self.new_channel(lw, 3)
        await self.is_error(lw, 'no_access')
        self.assertTrue(await self.until(lambda: self.dot(lw)))

    async def test_another_cause_while_a_file_does_not_answer(self):
        """the card speaks of the file then; the new cause is told once the file is back"""
        lw, b = await self.refused(others=('f2',))
        await self.silent(lw, b, 2)
        real, down = qesaf.PlainDocuments.read, [True]

        def read(docs, uri, max_bytes):
            if down[0]:
                raise qesaf.DocumentIOError('no answer')
            return real(docs, uri, max_bytes)
        with mock.patch.object(qesaf.PlainDocuments, 'read', read):
            self.glue.mode = H.DENIED
            await self.new_channel(lw, 3)
            await self.is_error(lw, 'no_access')
            await self.is_error(lw, 'io', 'f2')
            await asyncio.sleep(0.3)
            before = self.dot(lw)
            down[0] = False
            await self.press(b, 'f2')
            self.assertTrue(await self.until(lambda: self.dot(lw)))
        self.assertFalse(before)

    async def test_a_good_write_between(self):
        lw, b = await self.refused()
        await self.silent(lw, b, 2)
        await self.new_channel(lw, 3)
        self.assertTrue(await self.until(lambda: not self.error(lw)))
        self.glue.mode = H.UNAVAILABLE
        await self.new_channel(lw, 4)
        await self.is_error(lw, 'no_access')
        self.assertTrue(await self.until(lambda: self.dot(lw)))
