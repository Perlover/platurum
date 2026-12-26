"""Platurum, track closed-judge (BR-773), plan v1 + edits E1-E8 of its check: a channel closed on the chain, whose newer state
lies in a backup place, does not stop the copy of the other channels — and that newer state is not lost.

Behaviour: copies of ONE wallet (one seed), channels driven by the core's commitment steps, the closing in the wallet's real
address synchronizer, the real QEChannelBackup over files; then the pure judge. The expected values come from outside the code
under test: ctns counted from the payments a cell makes, the first copy's own channel for what must be kept, the other node's
own channel for the output a new phone may take, the verdicts of today's tables, the English text of BR-296 typed here.

X is the channel that gets closed, Y another one, open.
"""
import asyncio
import dataclasses
import os
import threading
from unittest import mock

from PyQt6.QtCore import Qt

from electrum import util
from electrum.crypto import sha256
from electrum.lnchannel import ChannelState, ChanCloseOption
from electrum.lnutil import LOCAL, ChannelStateRecord, UpdateAddHtlc
from electrum.lnworker import SavedStateReading
from electrum.transaction import tx_from_any
from electrum.util import TxMinedInfo

from electrum.gui.qml import qesaf
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml.qechannelbackup import judge, note_import, update_store
from electrum.gui.qml.qechanneldetails import QEChannelDetails
from electrum.gui.qml.qewallet import QEWallet

from . import test_qml_channel_state_backup as _state_backup
from . import test_qml_channel_state_carry as _state_carry
from .test_qml_channel_backup_writer import _Case, sha, NODE_A, NODE_B, CID1, CID2
from .test_qml_channel_state_backup import _StateCase
from .test_qml_channel_state_carry import place_reading, rec, summ
from .qt_util import delete_qobject
from ..test_lnchannel import pay_alice_to_bob

SEED_X, SEED_Y, SEED_Z = b'\x51' * 32, b'\x52' * 32, b'\x53' * 32
FINAL, CLEAN = 'final', 'clean'


class _Docs(qesaf.PlainDocuments):
    """counts the writes; fails on demand"""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.writes = []
        self.fail = False

    def write_truncate(self, uri, data):
        if self.fail:
            raise qesaf.DocumentIOError('no')
        self.writes.append(uri)
        return super().write_truncate(uri, data)


class _Closed(_StateCase):

    # --- the chain, as the wallet's address synchronizer knows it

    @staticmethod
    def seen(lw, ctx, how: str) -> None:
        adb = lw.wallet.adb
        adb.add_transaction(ctx, allow_unrelated=True)
        tip = adb.get_local_height()
        if how == 'mined':
            adb.add_verified_tx(ctx.txid(), TxMinedInfo(_height=tip, timestamp=1, txpos=1, header_hash='00' * 32))
        else:  # in a block by the server's word, without a proof; or in the mempool (also: a reorganisation took it out)
            adb.db.remove_verified_tx(ctx.txid())
            adb.add_unverified_or_unconfirmed_tx(ctx.txid(), {'claimed': tip, 'mempool': 0}[how])

    def on_chain(self, lw, chan, ctx, how: str = 'mined') -> None:
        """the closing tx is seen, and lnwatcher tells the channel; something is left to sweep"""
        self.seen(lw, ctx, how)
        chan.update_onchain_state(
            funding_txid=chan.funding_outpoint.txid,
            funding_height=TxMinedInfo(_height=500_000, conf=1000, timestamp=1, txpos=1),
            closing_txid=ctx.txid(), closing_height=lw.wallet.adb.get_tx_height(ctx.txid()), keep_watching=True)

    @staticmethod
    def commitment_of(chan):
        return tx_from_any(chan.force_close_tx().serialize())

    # --- the copies of the wallet

    def paid(self, mine, theirs, tag: int) -> None:
        """one payment: our ctn grows by 2"""
        preimage = bytes([tag]) * 32
        a_id, b_id = pay_alice_to_bob(mine, theirs, preimage)
        self.settle(mine, theirs, preimage, a_id, b_id)

    @staticmethod
    def leaves_calm(mine, theirs, tag: int) -> None:
        """a payment of ours is signed for the other node, which has not answered: `stale` at our same ctn"""
        htlc = UpdateAddHtlc(payment_hash=sha256(bytes([tag]) * 32), amount_msat=50_000_000, cltv_abs=5, timestamp=0)
        mine.add_htlc(htlc)
        theirs.receive_htlc(htlc)
        theirs.receive_new_commitment(*mine.sign_next_commitment())

    async def wrote(self, lw, path) -> None:
        """this copy writes the place once and stops"""
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        b.stop(join=3)

    async def first_copy(self, payments: int = 1, name: str = 'backup.txt'):
        """(the copy that went on, its X, the other node's X, the place it wrote)"""
        a = self.alice()
        xa, xa_peer = self.pair(a, own=True, seed=SEED_X)
        for i in range(payments):
            self.paid(xa, xa_peer, 0x61 + i)
        path = self.file(name)
        await self.wrote(a, path)
        return a, xa, xa_peer, path

    def older_copy(self, path, *, imported: bool = False, seq: int = 1):
        """(the older copy, its X, its Y, the other node's Y): X as it was before the payments, or imported from the place"""
        old = self.alice()
        if imported:
            source = self.source(old, path)
            old.import_channel_backup_packages(source.packages)
            (x,) = [cb for cb in old.channel_backups.values()]
        else:
            x, _peer = self.pair(old, own=True, seed=SEED_X)
        note_import(old.wallet.db, seq=seq, gone=(), wallet=old.wallet)
        y, y_peer = self.pair(old, own=True, seed=SEED_Y)
        self.add_place(old, path)
        return old, x, y, y_peer

    async def copies(self, *, imported: bool = False):
        """(the older copy, its X and Y, the other node's Y, the place the first copy wrote, the tx that closes X)"""
        _a, xa, _xa_peer, path = await self.first_copy()
        old, x, y, y_peer = self.older_copy(path, imported=imported)
        return old, x, y, y_peer, path, self.commitment_of(xa)

    @staticmethod
    def source(lw, path):
        with open(path, 'rb') as f:
            return lw.read_channel_backup_source(f.read(), legacy=False)

    def reread_from(self, lw, path, *, is_place: bool = True) -> None:
        """the file that the wallet reads again before it closes from a saved state: its place, or the file it was restored from
        (a run needs one of these)"""
        lw.set_saved_state_reread(
            lambda: [SavedStateReading(key=path, ok=True, source=self.source(lw, path), is_place=is_place)])

    def new_phone(self, *paths):
        c = self.alice()
        for path in paths:
            c.import_channel_backup_packages(self.source(c, path).packages)
        return c

    # --- what the place holds: a writer may put the same bytes there once more, and a write empties the file first (BR-653)

    async def copy_of(self, lw, path) -> str:
        """a file with what the place holds, one complete read of it"""
        got = []

        def look():
            with open(path, 'rb') as f:
                data = f.read()
            copy = self.file('copy of ' + os.path.basename(path), data)
            if self.complete_package(lw, copy) is not None:
                got.append(copy)
            return bool(got)
        await self.until(look)
        self.assertTrue(got, 'the file never held a complete package')
        return got[0]

    async def recs(self, lw, path, *chans):
        """(kind, ctn) of the place's record of each channel, None without one"""
        st = await self.states_when(lw, path)
        return [(st[c.channel_id].kind, st[c.channel_id].ctn) if c.channel_id in st else None for c in chans]

    async def settled(self, lw, b, *pids) -> None:
        """a hang guard: every place holds the current package, or stopped"""
        def done(p):
            return p['error'] or (b.package().hash is not None and p['written_hash'] == b.package().hash.hex())
        await self.until(lambda: b.rounds_run and all(done(self.place(lw, pid)) for pid in pids or ('f1',)))

    async def a_round(self, lw, b, chan, *pids) -> None:
        n = b.rounds_run
        util.trigger_callback('channel', lw.wallet, chan)
        await self.until(lambda: b.rounds_run > n)
        await self.settled(lw, b, *pids)
        await asyncio.sleep(0.3)  # what must not happen has its time

    @staticmethod
    def errors_told(b) -> list:
        """every error the writers record from now on"""
        told = []
        real = b._set_place_error
        b._set_place_error = lambda pid, error, **kw: (told.append(error), real(pid, error, **kw))[1]
        return told


class TestTheOthersAreWritten(_Closed):
    """acceptance 1, 5: the place gets the other channel's states, nothing is told, there is nothing to press"""

    async def written_beside_a_closed(self, *, imported: bool):
        old, x, y, y_peer, path, ctx = await self.copies(imported=imported)
        self.on_chain(old, x, ctx)
        b = self.make(old, start=False)
        told = self.errors_told(b)
        asked = b.request_write(None)
        b.start()
        await self.until(asked.done.done)
        answer = asked.done.result()['f1']
        self.assertEqual((True, None, [(FINAL, 2), (CLEAN, 0)]), (answer.ok, answer.error, await self.recs(old, path, x, y)))
        self.paid(y, y_peer, 0x71)
        await self.a_round(old, b, y)
        view = b.state_view()
        self.assertEqual(
            ('CLOSED', [(FINAL, 2), (CLEAN, 2)], [], None, (8, 'calm', [])),
            (x.get_state().name, await self.recs(old, path, x, y), told, self.place(old)['error'],
             (view.number, view.tone, view.buttons)))
        pkg = await self.package_when(old, path)
        self.assertEqual((self.place(old)['written_seq'], self.store(old)['package_seq']), (pkg.seq, pkg.seq))
        return x

    async def test_c1_our_own_channel(self):
        x = await self.written_beside_a_closed(imported=False)
        self.assertEqual({'ctn': 2, 'final': False}, x.storage.get('platurum_behind'))  # check E3: the mark is set, too

    async def test_c2_an_imported_copy(self):
        await self.written_beside_a_closed(imported=True)

    async def test_c5_reopened_after_it_had_finished(self):
        """BR-766: X is in gone_ids since it was REDEEMED, and in our package since it is CLOSED again"""
        old, x, y, _y_peer, path, ctx = await self.copies()
        self.on_chain(old, x, ctx)
        update_store(old.wallet.db, lambda st: st['gone_ids'].append(x.channel_id.hex()))
        b = self.make(old)
        await self.settled(old, b)
        self.assertEqual((None, [(FINAL, 2), (CLEAN, 0)]), (self.place(old)['error'], await self.recs(old, path, x, y)))

    async def test_c6_closed_for_ever(self):
        """a share that is never swept: a round without a change writes nothing, a payment is one write"""
        for imported in (False, True):
            with self.subTest(imported=imported):
                old, x, y, y_peer, path, ctx = await self.copies(imported=imported)
                self.on_chain(old, x, ctx)
                docs = _Docs(self.dir)
                b = self.make(old, docs)
                await self.settled(old, b)
                await self.a_round(old, b, x)
                steps = [(len(docs.writes), self.store(old)['package_seq'])]
                for _ in range(3):
                    await self.a_round(old, b, x)
                steps.append((len(docs.writes), self.store(old)['package_seq']))
                self.paid(y, y_peer, 0x71)
                await self.a_round(old, b, y)
                self.assertEqual((steps[0], [(FINAL, 2), (CLEAN, 2)], steps[0][0] + 1),
                                 (steps[1], await self.recs(old, path, x, y), len(docs.writes)))
                b.stop(join=3)

    async def test_c11_an_imported_copy_becomes_closed(self):
        """the package does not change by it: the stopped place is read again all the same (plan D5)"""
        old, x, y, _y_peer, path, ctx = await self.copies(imported=True)
        b = self.make(old)
        await self.until(lambda: self.place(old)['error'])
        stopped = self.place(old)['error']
        self.on_chain(old, x, ctx)  # its own event, nothing else
        await self.until(lambda: self.place(old)['written_hash'])
        self.assertEqual(('state_ahead', None, [(FINAL, 2), (CLEAN, 0)]),
                         (stopped, self.place(old)['error'], await self.recs(old, path, x, y)))

    async def test_the_card_stays_calm(self):
        """our own place, written by us; another copy puts a newer X there. From the read of it to our write, the card never says
        that something waits: the pair (ctn, final) is as old as our finding of it, not as the other copy's record"""
        _a, xa, _xa_peer, theirs = await self.first_copy(1, 'theirs.txt')
        path = self.file('ours.txt')
        old, x, y, _y_peer = self.older_copy(path)
        self.on_chain(old, x, self.commitment_of(xa))
        looks = []

        def look():
            view, p = b.state_view(), self.place(old)
            looks.append((view.number, view.tone, view.buttons, p['error']))

        class Docs(qesaf.PlainDocuments):
            def write_truncate(self, uri, data):
                if looks:
                    look()
                return super().write_truncate(uri, data)
        b = self.make(old, Docs(self.dir))
        await self.settled(old, b)
        await self.a_round(old, b, x)
        states = [c.state_backup_record(lambda *_a: 50).to_bytes() for c in (xa, y)]
        text = old.export_channel_backup_records([r for _c, r in old.wallet_channel_backup_records()],
                                                 seq=(await self.package_when(old, path)).seq,
                                                 node=old.node_keypair.pubkey, states=states)
        with open(path, 'w') as f:
            f.write(text + '\n')
        real_signal, real_keep = b._signal, b._keep_closed_states
        b._signal = lambda: (look(), real_signal())[1]
        b._keep_closed_states = lambda *a: (look(), real_keep(*a), look())[1]
        asked = b.request_write(None)
        await self.until(asked.done.done)
        await self.settled(old, b)
        self.assertEqual((True, [(8, 'calm', [], None)], [(FINAL, 2)]),
                         (len(looks) > 2, [k for i, k in enumerate(looks) if k not in looks[:i]], await self.recs(old, path, x)))

    async def test_c12_the_sheet_takes_such_a_file(self):
        async def look(closed: bool):
            old, x, _y, _y_peer, path, ctx = await self.copies()
            update_store(old.wallet.db, lambda st: st.update(places=[]))
            if closed:
                self.on_chain(old, x, ctx)
            b = self.make(old)
            await self.until(lambda: b.package().states is not None)
            got = []
            b._classified.connect(lambda _pid, error, _stop: got.append(error), Qt.ConnectionType.DirectConnection)
            b._classify(dict(cbm.PLACE_DEFAULTS, id='x', uri=qesaf.PlainDocuments.uri_for(path)))
            await self.until(lambda: got)
            return got
        self.assertEqual(([None], ['state_ahead']), (await look(True), await look(False)))

    async def test_a_place_removed_meanwhile(self):
        """the person unticks the place while the record is being kept: the job's answer is `gone`, the file is not touched"""
        old, x, _y, _y_peer, path, ctx = await self.copies()
        self.on_chain(old, x, ctx)
        before = sha(path)
        b = self.make(old, start=False)
        real = b._keep_closed_states

        def removed_then(*a):
            update_store(old.wallet.db, lambda st: st.update(places=[]))
            return real(*a)
        b._keep_closed_states = removed_then
        asked = b.request_write(None)
        b.start()
        await self.until(asked.done.done)
        self.assertEqual((False, 'gone', before), (asked.done.result()['f1'].ok, asked.done.result()['f1'].error, sha(path)))


class TestTheStopStays(_Closed):
    """acceptance 2, 3: a place ahead of us in a channel that is not proven closed is not written"""

    async def stopped(self, prepare):
        old, x, y, y_peer, path, ctx = await self.copies()
        prepare(old, x, ctx)
        before = sha(path)
        b = self.make(old)
        await self.settled(old, b)
        self.paid(y, y_peer, 0x71)
        await self.a_round(old, b, y)
        p = self.place(old)
        b.stop(join=3)
        return (p['error'], p['error_cid'] == x.channel_id.hex(), sha(path) == before, self.store(old).get('closed_states'))

    async def test_c3_not_closed(self):
        def state(s):
            return lambda _old, x, _ctx: setattr(x, '_state', s)

        def closed_then(how):
            def prepare(old, x, ctx):
                self.on_chain(old, x, ctx)
                self.seen(old, ctx, how)
            return prepare
        CS = ChannelState
        rows = {
            'open': lambda *_a: None,
            'in the mempool': lambda old, x, ctx: self.on_chain(old, x, ctx, 'mempool'),
            'in a block, without a proof': lambda old, x, ctx: self.on_chain(old, x, ctx, 'claimed'),
            'CLOSED, then a reorganisation': closed_then('mempool'),
            'CLOSED, then a height without a proof': closed_then('claimed'),
            'CLOSED, and no closing tx': state(CS.CLOSED),
            **{s.name: state(s) for s in (CS.SHUTDOWN, CS.CLOSING, CS.FORCE_CLOSING, CS.REQUESTED_FCLOSE, CS.WE_ARE_TOXIC)},
        }
        got = {name: await self.stopped(prepare) for name, prepare in rows.items()}
        self.assertEqual({name: ('state_ahead', True, True, None) for name in rows}, got)

    async def test_c4_an_open_channel_is_ahead_too(self):
        a = self.alice()
        xa, xa_peer = self.pair(a, own=True, seed=SEED_X)
        ya, ya_peer = self.pair(a, own=True, seed=SEED_Y)
        self.paid(xa, xa_peer, 0x61)
        self.paid(ya, ya_peer, 0x62)
        path = self.file()
        await self.wrote(a, path)
        before = sha(path)
        got = []
        for closed, still_open in ((xa, ya), (ya, xa)):  # whichever id comes first
            old, x, y, _y_peer = self.older_copy(path)
            (mine,) = [c for c in (x, y) if c.channel_id == closed.channel_id]
            self.on_chain(old, mine, self.commitment_of(closed))
            b = self.make(old)
            await self.settled(old, b)
            await asyncio.sleep(0.3)
            p = self.place(old)
            got.append((p['error'], p['error_cid'] == still_open.channel_id.hex(), sha(path) == before,
                        self.store(old).get('closed_states')))
            b.stop(join=3)
        self.assertEqual([('state_ahead', True, True, None)] * 2, got)


class TestReorg(_Closed):

    async def test_c8_the_other_copy_goes_on(self):
        """the closing is taken back, and the copy that is ahead writes a further state of X: we stop, until it is mined again"""
        old, x, y, y_peer, path, ctx = await self.copies()
        self.on_chain(old, x, ctx)
        b = self.make(old)
        await self.settled(old, b)
        self.seen(old, ctx, 'mempool')
        a = self.alice()
        xa, xa_peer = self.pair(a, own=True, seed=SEED_X)
        self.paid(xa, xa_peer, 0x61)
        self.paid(xa, xa_peer, 0x62)
        states = [c.state_backup_record(lambda *_a: 50).to_bytes() for c in (xa, y)]
        text = old.export_channel_backup_records([r for _c, r in old.wallet_channel_backup_records()],
                                                 seq=(await self.package_when(old, path)).seq,
                                                 node=old.node_keypair.pubkey, states=states)
        with open(path, 'w') as f:
            f.write(text + '\n')
        before = sha(path)
        self.paid(y, y_peer, 0x71)
        await self.a_round(old, b, y)
        undone = (x.get_state().name, self.place(old)['error'], sha(path) == before)
        self.seen(old, ctx, 'mined')
        self.paid(y, y_peer, 0x72)
        await self.a_round(old, b, y)
        self.assertEqual((('CLOSED', 'state_ahead', True), None, [(FINAL, 4), (CLEAN, 4)]),
                         (undone, self.place(old)['error'], await self.recs(old, path, x, y)))

    async def test_c16_nobody_goes_on(self):
        """the closing is taken back, and the place holds what we wrote: nothing to stop for"""
        old, x, y, y_peer, path, ctx = await self.copies()
        self.on_chain(old, x, ctx)
        b = self.make(old)
        await self.settled(old, b)
        told = self.errors_told(b)
        self.seen(old, ctx, 'mempool')
        self.paid(y, y_peer, 0x71)
        await self.a_round(old, b, y)
        self.assertEqual(([], None, [(FINAL, 2), (CLEAN, 2)]), (told, self.place(old)['error'], await self.recs(old, path, x, y)))

    async def test_n10_our_own_close_is_withdrawn(self):
        """A LIMIT, accepted (check E6): this phone imported X and closed it from the saved state; a reorganisation takes that
        closing out. The retry reads the wallet's own place again, finds `final`, and takes its commitment for a revoked one"""
        old, x, _y, _y_peer, path, ctx = await self.copies(imported=True)
        cid = x.channel_id
        self.reread_from(old, path)
        verdicts = [old.check_close_from_saved_state(cid).verdict]
        self.on_chain(old, x, ctx)
        b = self.make(old)
        await self.settled(old, b)
        old._ss_update(cid.hex(), lambda e: e.update(published={
            'txid': ctx.txid(), 'raw': str(ctx), 'ts': 1, 'trigger': 'person', 'state': 'sent', 'reason': None, 'tries': 1,
            'last_ts': 1}))
        old.wallet.adb.db.remove_verified_tx(ctx.txid())
        self.reread_from(old, await self.copy_of(old, path))
        await old._ss_reread(cid)
        verdicts.append(old.check_close_from_saved_state(cid).verdict)
        self.assertEqual(([CLEAN, FINAL], True), (verdicts, FINAL in old._SS_REVOKED_VERDICT))


class TestNothingNewerIsLost(_Closed):
    """acceptance 4: what the place knew better of the closed channel is still there after our write"""

    def penalty(self, path, peer, revoked):
        """what a new phone makes of the other node's revoked commitment, from this file: (the output, its value) or None"""
        cb = self.new_phone(path).channel_backups[peer.channel_id]
        found = cb.revoked_ctx_sweep(revoked)
        return found and (found[0], found[1].name, found[1].txin.value_sats())

    @staticmethod
    def to_local_of(peer, ctx):
        """the other node's own view of its to_local"""
        (found,) = [(prevout, info.txin.value_sats()) for prevout, info in peer.create_sweeptxs_for_our_ctx(ctx).items()
                    if info.name == 'our_ctx_to_local']
        return found[0], 'to_local_for_revoked_ctx', found[1]

    async def test_c7_a_new_phone_still_punishes(self):
        a = self.alice()
        xa, xa_peer = self.pair(a, own=True, seed=SEED_X)
        revoked = self.commitment_of(xa_peer)
        to_local = self.to_local_of(xa_peer, revoked)
        self.paid(xa, xa_peer, 0x61)
        path = self.file()
        await self.wrote(a, path)
        old, x, _y, _y_peer = self.older_copy(path)
        self.on_chain(old, x, revoked)
        b = self.make(old)
        await self.settled(old, b)
        place = await self.copy_of(old, path)
        kept, theirs = self.states_in(old, place)[x.channel_id], xa.state_backup_record(lambda *_a: 50)
        self.assertEqual(
            (FINAL, 2, None, None, theirs.revocation_index, theirs.revocation_buckets, theirs.remote_multisig,
             theirs.remote_delayed_basepoint),
            (kept.kind, kept.ctn, kept.commitment, kept.remote_sig, kept.revocation_index, kept.revocation_buckets,
             kept.remote_multisig, kept.remote_delayed_basepoint))
        self.assertEqual(to_local, self.penalty(place, xa_peer, revoked))
        check = self.new_phone(place).check_close_from_saved_state(x.channel_id)
        self.assertEqual((FINAL, 2, None), (check.verdict, check.ctn, check.digest))  # and nothing to publish

    async def test_c7_equal_ctn_one_more_secret(self):
        """check E2: the place holds X at our own ctn, and the secret of the commitment that the other node then publishes"""
        a = self.alice()
        xa, xa_peer = self.pair(a, own=True, seed=SEED_X)
        revoked = self.commitment_of(xa_peer)
        to_local = self.to_local_of(xa_peer, revoked)
        self.leaves_calm(xa, xa_peer, 0x63)
        xa.receive_revocation(xa_peer.revoke_current_commitment())
        path = self.file()
        await self.wrote(a, path)
        old, x, y, _y_peer = self.older_copy(path)
        before = (await self.recs(old, path, x), self.penalty(path, xa_peer, revoked))
        self.on_chain(old, x, revoked)
        b = self.make(old)
        await self.settled(old, b)
        self.assertEqual(((([('stale', 0)], to_local)), ([(FINAL, 0), (CLEAN, 0)], to_local)),
                         (before, (await self.recs(old, path, x, y),
                                   self.penalty(await self.copy_of(old, path), xa_peer, revoked))))

    async def test_c9_two_places(self):
        """X at 2 in one place and at 4 in the other: both end at 4"""
        _a, _xa, _peer, p2 = await self.first_copy(1, 'p2.txt')
        _a, xa4, _peer, p4 = await self.first_copy(2, 'p4.txt')
        old, x, y, _y_peer = self.older_copy(p2)
        self.add_place(old, p4, pid='f2')
        self.on_chain(old, x, self.commitment_of(xa4))
        b = self.make(old)
        await self.settled(old, b, 'f1', 'f2')
        await self.a_round(old, b, y, 'f1', 'f2')
        self.assertEqual([[(FINAL, 4), (CLEAN, 0)]] * 2, [await self.recs(old, p, x, y) for p in (p2, p4)])

    async def two_closed(self):
        """(the first copy's X and Z, the older copy, its X, Z and Y, the place, their closing txs): X at 2, Z at 4"""
        a = self.alice()
        pairs = [self.pair(a, own=True, seed=seed) for seed in (SEED_X, SEED_Z)]
        self.paid(*pairs[0], 0x61)
        self.paid(*pairs[1], 0x62)
        self.paid(*pairs[1], 0x63)
        path = self.file()
        await self.wrote(a, path)
        old, x, y, _y_peer = self.older_copy(path)
        z, _peer = self.pair(old, own=True, seed=SEED_Z)
        theirs = [mine for mine, _peer in pairs]
        ctxs = [self.commitment_of(c) for c in theirs]
        for chan, ctx in zip((x, z), ctxs):
            self.on_chain(old, chan, ctx)
        b = self.make(old)
        await self.settled(old, b)
        return theirs, old, b, (x, z), y, path, ctxs

    async def test_two_closed_channels(self):
        theirs, old, _b, chans, y, path, _ctxs = await self.two_closed()
        self.assertEqual([(FINAL, 2), (FINAL, 4), (CLEAN, 0)], await self.recs(old, path, *chans, y))
        kept = await self.states_when(old, path)
        first = [c.state_backup_record(lambda *_a: 50) for c in theirs]
        self.assertEqual([(r.revocation_index, r.revocation_buckets) for r in first],
                         [(kept[c.channel_id].revocation_index, kept[c.channel_id].revocation_buckets) for c in chans])

    async def test_one_of_two_leaves(self):
        """the other's record stays kept: it is in the package also when its closing is not proven at the moment"""
        for i in (0, 1):  # whichever id comes first
            with self.subTest(i):
                _theirs, old, b, chans, _y, path, ctxs = await self.two_closed()
                leaves, stays = chans[i], chans[1 - i]
                self.seen(old, ctxs[1 - i], 'mempool')
                leaves._state = ChannelState.REDEEMED
                await self.a_round(old, b, leaves)
                self.assertEqual(
                    ([stays.channel_id.hex()], None, [None, [(FINAL, 4), (FINAL, 2)][i]]),
                    (list(self.store(old).get('closed_states') or ()), self.place(old)['error'],
                     await self.recs(old, path, leaves, stays)))
                b.stop(join=3)

    async def test_n9_no_older_state_under_a_larger_number(self):
        """check E1: the writer of f1 is held up while Y leaves calm and f2 is written. Whatever f1 then gets, a new phone that
        reads both files must not take Y for calm"""
        old, x, y, y_peer, path, ctx = await self.copies()
        f2 = self.file('f2.txt')
        self.add_place(old, f2, pid='f2')
        self.on_chain(old, x, ctx)
        wrote = {}

        class Docs(qesaf.PlainDocuments):
            def write_truncate(self, uri, data):
                name = 'f2' if uri.endswith('f2.txt') else 'f1'
                if name == 'f1' and 'f1' not in wrote:
                    wrote['f2 then'] = wrote['f2']
                wrote.setdefault(name, bytes(data)) if name == 'f1' else wrote.update({name: bytes(data)})
                super().write_truncate(uri, data)
        b = self.make(old, Docs(self.dir), start=False)
        real, held, go = b._note_behind, threading.Event(), threading.Event()
        self.addCleanup(go.set)

        def slow(behind):
            real(behind)
            if behind and not held.is_set():
                held.set()
                go.wait(20)
        b._note_behind = slow
        b.start()
        await self.until(held.is_set)
        await self.until(lambda: self.place(old, 'f2')['written_hash'])
        self.leaves_calm(y, y_peer, 0x72)
        util.trigger_callback('channel', old.wallet, y)
        await self.until(lambda: (st := self.complete_states(old, f2)) and st[y.channel_id].kind == 'stale')
        go.set()
        await self.until(lambda: 'f1' in wrote)
        files = [self.file('1.txt', wrote['f1']), self.file('2.txt', wrote['f2 then'])]
        self.assertEqual((True, [[('stale', 0)]] * 2, 'stale'),
                         (held.is_set(), [await self.recs(old, p, y) for p in files],
                          self.new_phone(*files).check_close_from_saved_state(y.channel_id).verdict))

    async def test_c14_it_goes_with_the_channel(self):
        old, x, y, _y_peer, path, ctx = await self.copies()
        self.on_chain(old, x, ctx)
        b = self.make(old)
        await self.settled(old, b)
        steps = [list(self.store(old).get('closed_states') or ())]
        x._state = ChannelState.REDEEMED  # (its closing_height is a mined one: a tombstone)
        await self.a_round(old, b, x)
        steps.append(self.store(old).get('closed_states'))
        self.assertEqual(([[x.channel_id.hex()], None], [None, (CLEAN, 0)], frozenset([x.channel_id])),
                         (steps, await self.recs(old, path, x, y), (await self.package_when(old, path)).gone))


class TestRestarts(_Closed):

    async def restarted(self, *, imported: bool):
        """one more start over a settled wallet: (same package, numbers taken, writes, errors told, X and Y in the place)"""
        old, x, y, _y_peer, path, ctx = await self.copies(imported=imported)
        self.on_chain(old, x, ctx)
        docs = _Docs(self.dir)
        b = self.make(old, docs)
        await self.settled(old, b)
        await self.a_round(old, b, x)
        b.stop(join=3)
        before = (b.package().hash, self.store(old)['package_seq'], len(docs.writes))
        if imported:
            x._state = ChannelState.OPENING  # the state of a backup is not stored: each start gives it this one
        b = self.make(old, docs, start=False)
        told = self.errors_told(b)
        b.start()
        await self.until(lambda: 'f1' in b._verified)
        await asyncio.sleep(0.3)
        return (b.package().hash == before[0], self.store(old)['package_seq'] - before[1], len(docs.writes) - before[2], told,
                await self.recs(old, path, x, y))

    async def test_c10_our_own_channel(self):
        # every start takes one number, with or without a closed channel
        self.assertEqual((True, 1, 0, [], [(FINAL, 2), (CLEAN, 0)]), await self.restarted(imported=False))

    async def test_c15_an_imported_copy_not_looked_at_yet(self):
        self.assertEqual((True, 1, 0, [], [(FINAL, 2), (CLEAN, 0)]), await self.restarted(imported=True))

    async def test_c10_killed_before_the_write(self):
        old, x, y, _y_peer, path, ctx = await self.copies()
        self.on_chain(old, x, ctx)
        before = sha(path)
        # stopped in the writer itself: the event of the «behind» mark asks for one more round, too
        with mock.patch.object(cbm._PlaceWriter, '_ask_again', lambda self, job: self.owner.stop()):
            b = self.make(old)
            await self.until(b._stopping.is_set)
            b.stop(join=3)
        kept = list(self.store(old).get('closed_states') or ())
        untouched = sha(path) == before
        b = self.make(old)
        await self.settled(old, b)
        self.assertEqual(([x.channel_id.hex()], True, None, [(FINAL, 2), (CLEAN, 0)]),
                         (kept, untouched, self.place(old)['error'], await self.recs(old, path, x, y)))

    async def test_c10_the_write_fails(self):
        old, x, y, _y_peer, path, ctx = await self.copies()
        self.on_chain(old, x, ctx)
        before = sha(path)
        docs = _Docs(self.dir)
        docs.fail = True
        b = self.make(old, docs, start=False)
        asked = b.request_write(None)
        b.start()
        await self.until(asked.done.done)
        answer = asked.done.result()['f1']
        failed = (answer.ok, answer.error, self.place(old)['error'], sha(path) == before)
        docs.fail = False
        await self.until(lambda: self.place(old)['written_hash'])
        self.assertEqual(((False, 'io', 'io', True), None, [(FINAL, 2), (CLEAN, 0)]),
                         (failed, self.place(old)['error'], await self.recs(old, path, x, y)))

    async def test_a_kept_record_of_a_newer_build(self):
        """a record that this version cannot read ends no round, and is replaced by what the place says"""
        old, x, y, _y_peer, path, ctx = await self.copies()
        self.on_chain(old, x, ctx)
        update_store(old.wallet.db, lambda st: st.update(closed_states={x.channel_id.hex(): '02' * 60}))
        b = self.make(old)
        await self.settled(old, b)
        self.assertEqual((None, [(FINAL, 2), (CLEAN, 0)]), (self.place(old)['error'], await self.recs(old, path, x, y)))

    async def test_kept_records_that_are_no_dict(self):
        """made by another build, or by hand: the rounds go on, and what the place says is kept"""
        got = {}
        for value in (['a'], 'a', 5, None):
            old, x, y, _y_peer, path, ctx = await self.copies()
            self.on_chain(old, x, ctx)
            update_store(old.wallet.db, lambda st: st.update(closed_states=value))
            b = self.make(old, start=False)
            asked = b.request_write(None)
            b.start()
            await self.until(asked.done.done, timeout=5)
            got[repr(value)] = (asked.done.done(), self.place(old)['error'], await self.recs(old, path, x, y))
            b.stop(join=3)
        self.assertEqual({v: (True, None, [(FINAL, 2), (CLEAN, 0)]) for v in ("['a']", "'a'", '5', 'None')}, got)


class TestTheClosedImport(_Closed):
    """the wallet's own place holds an imported copy of a closed channel as `final`; what a person sees is still that it is
    closed: no «Close channel» on its page (BR-296: V20, E3), and a deadline that ran out says why"""

    CLOSED_EN = 'The channel is already being closed on the blockchain.'

    @staticmethod
    def funding_known(lw):
        """the funding tx of the test channels does not exist"""
        return mock.patch.object(lw, '_ss_funding', lambda cb: (1_000_000, 'address', 1000))

    def page(self, lw, chan):
        qw = QEWallet(lw.wallet)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        d = QEChannelDetails()
        self.addCleanup(delete_qobject, d)
        self.addCleanup(d.unregister_callbacks)
        d.wallet = qw
        d.channelid = chan.channel_id.hex()
        with self.funding_known(lw):
            verdict = lw.check_close_from_saved_state(chan.channel_id).verdict
            return verdict, d.fromStateRow, d.fromStateReason, d.canClose, d.closeShown

    async def final_in_the_place(self):
        """(this phone, its imported X, a file with what its place holds, the closing tx)"""
        old, x, _y, _y_peer, path, ctx = await self.copies(imported=True)
        self.on_chain(old, x, ctx)
        b = self.make(old)
        await self.settled(old, b)
        place = await self.copy_of(old, path)
        self.reread_from(old, place)
        return old, x, place, ctx

    async def test_the_page(self):
        old, x, place, ctx = await self.final_in_the_place()
        got = {'imported': self.page(old, x)}
        await old._ss_reread(x.channel_id)
        got['its own place read again'] = self.page(old, x)
        x._state = ChannelState.OPENING  # the state of a backup is not stored: a start, the watcher has not looked yet
        got['after a restart'] = self.page(old, x)
        third = self.new_phone(place)
        x3 = third.channel_backups[x.channel_id]
        got['a new phone, no closing seen yet'] = self.page(third, x3)[:2] + self.page(third, x3)[3:]
        self.on_chain(third, x3, ctx)
        got['a new phone'] = self.page(third, x3)
        closed = ('refused', self.CLOSED_EN, False, False)
        self.assertEqual({
            'imported': (CLEAN,) + closed,
            'its own place read again': (FINAL,) + closed,
            'after a restart': (FINAL,) + closed,
            'a new phone, no closing seen yet': (FINAL, 'refused', False, True),  # its reason is for the dialog
            'a new phone': (FINAL,) + closed,
        }, got)

    async def test_the_deadline(self):
        """«wait 1 day» was chosen, and the node closed the channel meanwhile; nothing is signed"""
        old, x, _y, _y_peer, path, ctx = await self.copies(imported=True)
        cid = x.channel_id
        check = old.check_close_from_saved_state(cid)
        now = 1_800_000_000
        old._ss_update(cid.hex(), lambda e: e.update(choice={
            'kind': '1d', 'ts': now - 90_000, 'deadline_ts': now - 3_600, 'winner_digest': check.digest,
            'winner_ctn': check.ctn, 'winner_saved_at': check.saved_at}))
        self.on_chain(old, x, ctx)
        b = self.make(old)
        await self.settled(old, b)
        self.reread_from(old, await self.copy_of(old, path), is_place=False)  # its place is the file it was restored from

        async def map_ready():
            return None
        with self.funding_known(old), mock.patch.object(old, 'our_network_refusal', lambda: None), \
                mock.patch.object(old, '_ss_map_ready', map_ready), mock.patch.object(old, '_ss_proxy_on', lambda: False):
            outcome = await old.close_channel_from_saved_state(cid, trigger='deadline', now=now)
        self.assertEqual((CLEAN, FINAL, 'closed', None),
                         (check.verdict, old.check_close_from_saved_state(cid).verdict, outcome.refusal, outcome.txid))


class TestTwoLivePhones(_Closed):

    async def test_n4_the_limit(self):
        """A LIMIT, accepted (check E7: Lightning on one set of words is for one device). A is ahead in X and has not seen its
        closing; B is behind and has. B writes; then A, paying through Y, is the second device: until A sees the closing, a new
        phone finds B's older Y in the place"""
        a = self.alice()
        xa, xa_peer = self.pair(a, own=True, seed=SEED_X)
        ya, ya_peer = self.pair(a, own=True, seed=SEED_Y)
        self.paid(xa, xa_peer, 0x61)
        path = self.file()
        self.add_place(a, path)
        ba = self.make(a)
        await self.settled(a, ba)
        old, x, y, _y_peer = self.older_copy(path)
        ctx = self.commitment_of(xa)
        self.on_chain(old, x, ctx)
        b = self.make(old)
        await self.settled(old, b)
        steps = {'B': (self.place(old)['error'], await self.recs(old, path, x, y))}
        self.paid(ya, ya_peer, 0x71)
        await self.a_round(a, ba, ya)
        check = self.new_phone(await self.copy_of(a, path)).check_close_from_saved_state(ya.channel_id)
        steps['A paid'] = (self.place(a)['error'], (check.verdict, check.ctn), ya.get_latest_ctn(LOCAL),
                           ChanCloseOption.LOCAL_FCLOSE in xa.get_close_options())
        self.on_chain(a, xa, ctx)
        for tag in (0x72, 0x73, 0x74):  # A's number catches up with B's
            self.paid(ya, ya_peer, tag)
            await self.a_round(a, ba, ya)
        steps['A saw the closing'] = (self.place(a)['error'], await self.recs(a, path, xa, ya))
        self.assertEqual({
            'B': (None, [(FINAL, 2), (CLEAN, 0)]),
            'A paid': ('second_device', (CLEAN, 0), 2, False),
            'A saw the closing': (None, [(FINAL, 2), (CLEAN, 8)]),
        }, steps)


CX = b'\xee' * 32  # the closed channel of the judge's rows: after the others in the order of ids
CX_9 = rec(cid=CX, kind=3, ctn=9)


def beside(reading, kw):
    """the same reading and the same facts, with a closed channel at our ctn in both"""
    if reading.kind == 'records' and kw.get('states') is not None:
        reading = dataclasses.replace(reading, ids=reading.ids | {CX}, states={**reading.states, CX: summ(CX_9)},
                                      state_bytes={**reading.state_bytes, CX: CX_9})
        kw = dict(kw, our_ids=kw['our_ids'] | {CX}, states={**kw['states'], CX: summ(CX_9)}, closed=frozenset([CX]))
    return reading, kw


class TestTheOtherVerdicts(_state_backup.TestRuleG):
    """C13, acceptance 6: every row of BR-267's and BR-328's tables again, with a closed channel beside it"""
    test_a_forced_rewrite_never_passes_a_stop = None

    def j(self, r, place=None, our=(), gone=(), states=None, seq=5):
        r, kw = beside(r, dict(our_ids=frozenset(our), states=states))
        v = judge(r, place or dict(cbm.PLACE_DEFAULTS), gone_ids=frozenset(gone), node=NODE_A, package_seq=seq, **kw)
        self.assertEqual(((CX, CX_9),) if v.write and states is not None else (), v.kept)
        return v


class TestTheOtherVerdictsOfTheCarry(_state_carry.TestTheCarryJudge):
    """C13: BR-299's rows likewise"""
    test_b6_behind_of_field_5 = None

    def j(self, reading, *, our=(CID1,), states=None, live=None, carried=None, known=None, place=None, seq=5):
        reading, kw = beside(reading, dict(our_ids=frozenset(our), states=states or {}))
        v = judge(reading, place or dict(cbm.PLACE_DEFAULTS), gone_ids=frozenset(), node=NODE_A, package_seq=seq,
                  live_ids=live, carried=carried, known=known, **kw)
        return v.write, v.error, v.rule, v.channel


class TestTheRows(_Case):
    """the judge, CID1 closed on the chain and the place at 9 of it, CID2 open"""

    async def test_the_rows(self):
        def j(reading, *, ours=rec(kind=3, ctn=7), other=None, our=(CID1, CID2), closed=(CID1,), seq=5, **kw):
            states = {CID1: summ(ours)} if ours else {}
            if other:
                states[CID2] = summ(other)
            v = judge(reading, dict(cbm.PLACE_DEFAULTS), our_ids=frozenset(our), gone_ids=frozenset(), node=NODE_A,
                      package_seq=seq, states=states, closed=frozenset(closed), **kw)
            return v.write, v.error, v.channel, [ChannelStateRecord.from_bytes(raw).ctn for _cid, raw in v.kept]
        c9 = rec(ctn=9)
        other_2 = rec(cid=CID2, ctn=2)
        both = dict(ids=(CID1, CID2))
        written, ahead = (True, None, None, [9]), (False, 'state_ahead', CID1, [])
        rows = {
            'ahead': (j(place_reading(f4=[c9])), written),
            'ahead, not closed': (j(place_reading(f4=[c9]), closed=()), ahead),
            'ahead, no state of ours': (j(place_reading(f4=[c9]), ours=None), written),
            'no state of ours, not closed': (j(place_reading(f4=[c9]), ours=None, closed=()), ahead),
            'no channel of ours': (j(place_reading(f4=[c9]), ours=None, our=(CID2,)), ahead),
            'behind us': (j(place_reading(f4=[rec(ctn=6)])), (True, None, None, [])),
            'another node': (j(place_reading(f4=[c9], node=NODE_B)), (False, 'other_node', CID1, [])),
            'a second device': (j(place_reading(f4=[c9], seq=6)), (False, 'second_device', CID1, [])),
            'carries my live channel': (j(place_reading(f4=[c9], id_only=[CID2]), live_ids=frozenset([CID1, CID2])),
                                        (False, 'second_device', CID1, [])),
            'a field 5 not read': (j(place_reading(f4=[c9], unknown5=True)), (False, 'diverged', None, [])),
            'a channel not ours': (j(place_reading(ids=(CID1, b'\x99' * 32), f4=[c9])), (False, 'diverged', None, [])),
            'the open one is ahead': (j(place_reading(f4=[c9, rec(cid=CID2, ctn=3)], **both), other=other_2),
                                      (False, 'state_ahead', CID2, [])),
            'the open one is in conflict': (
                j(place_reading(f4=[c9, rec(cid=CID2, ctn=2, commitment=b'\x77' * 60)], **both), other=other_2),
                (False, 'state_conflict', CID2, [])),
            # check E8: field 5 of the closed channel itself
            'field 5 alone is ahead': (j(place_reading(f5=[c9])), ahead),
            'field 5 is further': (j(place_reading(f4=[c9], f5=[rec(ctn=11)])), ahead),
            'field 5 is ahead of us, not of field 4': (j(place_reading(f4=[c9], f5=[rec(ctn=8)])), ahead),
            'field 5 is not ahead': (j(place_reading(f4=[c9], f5=[rec(ctn=7)])), written),
            'field 5, no state of ours': (j(place_reading(f4=[c9], f5=[rec(ctn=9)]), ours=None), ahead),
            'we carry its records': (j(place_reading(f4=[c9]), ours=None, carried={CID1: (rec(ctn=7),)}), ahead),
        }
        self.assertEqual({name: expected for name, (_got, expected) in rows.items()},
                         {name: got for name, (got, _expected) in rows.items()})
