"""Platurum (BR-135, track channel-watch, plan v2 + edits E1-E5 of its second check): penalties signed in advance in a
store outside the encrypted wallet, and a check that publishes them without the wallet (electrum/channel_watch.py).

Kinds of cells:
- the store and its filler (C2, C3) on a REAL pair of test channels: alice holds bob's old states revoked; the expected
  commitments are bob's own, saved while each was his latest (test_lnchannel.build_breachable_history), never alice's
  rebuild. Every count below is written by hand from that history: 4 states revoked (0 initial, 1 with an HTLC, 2 after
  the settle, 3 after a fee update), bob's 5th state current; alice's to_self_delay 5, bob's 4 (lnhelpers).
- the check (C4, C6) with a recording stand-in for the network: what it broadcasts, counted as CALLS.
- the fee level (C5): choose_feerate, table-driven, every boundary of the plan's zones written here by hand.
- the background process (C7, C-lock, C-path) through the real run() and a real Network that reaches no server
  (the container has no network): no wallet opened, the network files in their own directory.
- the schedule and the job in the app (C8, C9) with a recording stand-in for the java class.
- a store of a newer version or broken (C14).
- linters (rule 3: they read product files as text): the contract between the java classes, python and the manifest.

What only a device or regtest shows (the track's report): that a penalty is valid for bitcoind and confirms, the OS
running the job, the notification, the process being killed by the app.
"""
import asyncio
import contextlib
import hashlib
import os
import re
import sqlite3
import struct
from types import SimpleNamespace
from unittest import mock

from electrum import channel_watch, util
from electrum.bitcoin import address_to_script
from electrum.channel_watch import (
    ChannelWatchLock, ChannelWatchManager, ChannelWatchStore, StoreFiller, StoreUnavailable, choose_feerate,
    count_watched_channels, decrypt_penalties, encrypt_penalties, hint_for_txid, make_network_config, read_history,
    store_path,
)
from electrum.lnchannel import ChannelState
from electrum.lnutil import LOCAL, REMOTE
from electrum.simple_config import SimpleConfig
from electrum.sql_db import sql
from electrum.transaction import Transaction

from . import ElectrumTestCase
from .lnhelpers import create_test_channels
from .test_lnchannel import PENALTY_FEERATES, build_breachable_history, force_state_transition, pay_alice_to_bob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JAVA_DIR = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum')
LOG = 'electrum.channel_watch'


def scripthash_of(address: str) -> str:
    """The script hash of the Electrum protocol, written out here: sha256 of the output script, bytes reversed, hex."""
    return hashlib.sha256(address_to_script(address)).digest()[::-1].hex()


class FakeNetwork:
    """What the check uses of a Network: the history of an address, the tips, fee estimates, broadcasting.
    As a server, it has a history only for the script hashes in `histories` (an empty one for any other), and it
    refuses the broadcast calls whose index (from 0) is in `refuse`."""

    def __init__(self, histories, *, tip, local_height=None, estimates=None, fail=False, refuse=()):
        self.histories = histories  # type: dict[str, list]
        self.tip = tip
        self.local_height = tip if local_height is None else local_height
        self.fee_estimates = SimpleNamespace(data=dict(estimates or {}), has_data=lambda: bool(estimates))
        self.fail = fail
        self.refuse = set(refuse)
        self.asked = []  # type: list[str]  # the script hashes whose history was asked
        self.calls = []  # type: list[Transaction]  # every broadcast tried
        self.broadcast = []  # type: list[Transaction]  # those the server accepted

    def get_server_height(self):
        return self.tip

    def get_local_height(self):
        return self.local_height

    def is_connected(self):
        return True

    async def get_history_for_scripthash(self, sh):
        self.asked.append(sh)
        if self.fail:
            raise Exception("not connected")
        return self.histories.get(sh, [])

    async def broadcast_transaction(self, tx):
        self.calls.append(tx)
        if len(self.calls) - 1 in self.refuse:
            raise Exception("the server refused it")
        self.broadcast.append(tx)


class FakeJobService:
    """A recording stand-in for org.electrum.watch.ChannelWatchJobService."""

    def __init__(self, order=None):
        self.calls = [] if order is None else order
        self.running = False
        self.failed = []  # the argument of each finishJobInApp

    def schedule(self, context, interval_minutes):
        self.calls.append(('schedule', interval_minutes))
        return True

    def cancel(self, context):
        self.calls.append(('cancel',))

    def onAppStarted(self, context):
        self.calls.append(('onAppStarted',))

    def isJobRunningInApp(self):
        return self.running

    def finishJobInApp(self, failed):
        # Platurum (BR-395, track watch-reminder): whether the run asks for a retry
        self.calls.append('finish')
        self.failed.append(failed)


class _ChannelsBase(ElectrumTestCase):

    CHANNEL_SEED = None  # of bob's channel; None: a random one (its funding outpoint, so the order of the check, too)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.alice_lnwallet = self.create_mock_lnwallet(name="alice")
        self.bob_lnwallet = self.create_mock_lnwallet(name="bob")
        self.alice, self.bob = create_test_channels(
            alice_lnwallet=self.alice_lnwallet, bob_lnwallet=self.bob_lnwallet, random_seed=self.CHANNEL_SEED)
        self.alice_lnwallet._add_channel(self.alice)
        self.bob_lnwallet._add_channel(self.bob)
        self.outpoint = self.alice.funding_outpoint.to_str()
        self.stores = []
        self.store = self.new_store(os.path.join(self.electrum_path, channel_watch.STORE_FILE_NAME))
        self.filler = StoreFiller(self.alice_lnwallet, self.store)

    def new_store(self, path):
        store = ChannelWatchStore(util.get_asyncio_loop(), path)
        self.stores.append(store)
        return store

    async def asyncTearDown(self):
        for store in self.stores + list(ChannelWatchStore._instances.values()):
            store.stop()
            await store.stopped_event.wait()
        ChannelWatchStore._instances.clear()
        await super().asyncTearDown()

    async def ctn_done(self, filler=None):
        filler = filler or self.filler
        return (await self.store.list_wallet_channels(filler.wallet_key)).get(self.outpoint)


class TestStoreFiller(_ChannelsBase):
    """C2, C3: what the filler writes, keeps and drops."""

    async def test_every_revoked_state_gets_its_penalties_and_nothing_else(self):
        seen = build_breachable_history(self.alice, self.bob)
        await self.filler.reconcile()
        self.assertEqual(await self.ctn_done(), 3)
        self.assertEqual(await self.store.count_penalties(), 4)
        self.assertEqual(self.filler.num_ctns_written, 4)
        for ctn in range(4):
            txid = seen[ctn].txid()
            row = await self.store.get_penalty(hint_for_txid(txid))
            self.assertIsNotNone(row, f"ctn {ctn}")
            to_self_delay, outputs = decrypt_penalties(txid, row[1], row[2])
            self.assertEqual(to_self_delay, 5)  # alice's: the delay of bob's to_local; bob's own is 4
            for _kind, levels in outputs:
                for raw in levels.values():
                    self.assertEqual(Transaction(raw.hex()).inputs()[0].prevout.txid.hex() == txid,
                                     _kind != 'htlc_2nd')
        # bob's current state, and alice's own, are not punishable
        self.assertIsNone(await self.store.get_penalty(hint_for_txid(seen[4].txid())))
        self.assertIsNone(await self.store.get_penalty(hint_for_txid(self.alice.get_latest_commitment(LOCAL).txid())))
        # a second pass writes nothing more
        await self.filler.reconcile()
        self.assertEqual(self.filler.num_ctns_written, 4)

    async def test_the_store_reveals_no_transaction_and_no_address(self):
        build_breachable_history(self.alice, self.bob)
        await self.filler.reconcile()
        with open(self.store.path, 'rb') as f:
            data = f.read()
        conn = sqlite3.connect(self.store.path)
        hints = [r[0] for r in conn.execute("SELECT hint FROM penalties")]
        conn.close()
        self.assertEqual(len(hints), 4)
        for hint in hints:
            self.assertIn(hint, data)  # control: the bytes of the file hold what the table holds
        sweep_script = address_to_script(self.alice.get_sweep_address())
        self.assertNotIn(sweep_script, data)
        # addresses are kept as text: the sweep address is not there (review B7), the funding address is (control)
        self.assertNotIn(self.alice.get_sweep_address().encode(), data)
        self.assertIn(self.bob.get_funding_address().encode(), data)
        for ctn in range(4):
            ctx_txid, outputs = self.alice.create_penalty_txs(
                ctn, PENALTY_FEERATES, sweep_address=self.alice.get_sweep_address())
            self.assertNotIn(bytes.fromhex(ctx_txid), data)  # the full txid: only its hint is there
            for _kind, levels in outputs:
                for raw in levels.values():
                    self.assertNotIn(raw[-60:], data)

    async def test_a_state_with_nothing_to_take_writes_no_row_but_is_done(self):
        carol = self.create_mock_lnwallet(name="carol")
        dave = self.create_mock_lnwallet(name="dave")
        c_chan, d_chan = create_test_channels(
            alice_lnwallet=carol, bob_lnwallet=dave, local_msat=1_000_000 * 1000, remote_msat=0)
        carol._add_channel(c_chan)
        filler = StoreFiller(carol, self.store)
        outpoint = c_chan.funding_outpoint.to_str()
        preimage = b'\x05' * 32
        carol_htlc_id, dave_htlc_id = pay_alice_to_bob(c_chan, d_chan, preimage)  # dave's state 0 revoked: empty
        await filler.reconcile()
        self.assertEqual(await self.store.list_wallet_channels(filler.wallet_key), {outpoint: 0})
        self.assertEqual(await self.store.count_penalties(), 0)
        d_chan.settle_htlc(preimage, dave_htlc_id)
        c_chan.receive_htlc_settle(preimage, carol_htlc_id)
        force_state_transition(d_chan, c_chan)  # dave's state 1 revoked: the HTLC only
        await filler.reconcile()
        self.assertEqual(await self.store.list_wallet_channels(filler.wallet_key), {outpoint: 1})
        self.assertEqual(await self.store.count_penalties(), 1)

    async def test_rows_stay_while_closing_and_go_when_redeemed(self):
        build_breachable_history(self.alice, self.bob)
        await self.filler.reconcile()
        for state in (ChannelState.SHUTDOWN, ChannelState.CLOSING, ChannelState.FORCE_CLOSING,
                      ChannelState.REQUESTED_FCLOSE, ChannelState.WE_ARE_TOXIC, ChannelState.CLOSED):
            self.alice._state = state
            await self.filler.reconcile()
            self.assertEqual(await self.store.count_penalties(), 4, state.name)
            self.assertEqual(len(await self.store.list_channels()), 1, state.name)
        self.alice._state = ChannelState.REDEEMED
        await self.filler.reconcile()
        self.assertEqual(await self.store.count_penalties(), 0)
        self.assertEqual(await self.store.list_channels(), [])

    async def test_a_removed_channel_leaves_the_store(self):
        build_breachable_history(self.alice, self.bob)
        await self.filler.reconcile()
        self.alice_lnwallet.channel_watch_filler = self.filler
        self.alice._state = ChannelState.REDEEMED
        self.alice_lnwallet.db.get('channels')[self.alice.channel_id.hex()] = {}
        self.alice_lnwallet.remove_channel(self.alice.channel_id)
        await self.wait_until(lambda: self.alice.channel_id not in self.alice_lnwallet.channels)
        for _i in range(100):
            if not await self.store.list_channels():
                break
            await asyncio.sleep(0.01)
        self.assertEqual(await self.store.list_channels(), [])
        self.assertEqual(await self.store.count_penalties(), 0)

    async def test_backups_are_not_written(self):
        build_breachable_history(self.alice, self.bob)
        with mock.patch.object(self.alice, 'is_backup', return_value=True):
            await self.filler.reconcile()
        self.assertEqual(await self.store.list_channels(), [])
        self.assertEqual(await self.store.count_penalties(), 0)

    async def test_a_failed_write_is_retried_and_nothing_half_written(self):
        build_breachable_history(self.alice, self.bob)
        original = self.store.write_ctn
        attempts = []

        def flaky(*args, **kwargs):
            attempts.append(args[2])
            if len(attempts) == 1:
                raise OSError("no space left on device")
            return original(*args, **kwargs)
        with mock.patch.object(self.store, 'write_ctn', side_effect=flaky):
            with self.assertRaises(OSError):
                await self.filler.reconcile()
            self.assertEqual(await self.ctn_done(), -1)
            self.assertEqual(await self.store.count_penalties(), 0)
            # the running filler tries again by itself
            with mock.patch.object(StoreFiller, 'RETRY_INTERVAL', 0.05):
                task = asyncio.ensure_future(self.filler.run())
                try:
                    await self.wait_until(lambda: self.filler.num_ctns_written == 4)
                finally:
                    task.cancel()
        self.assertEqual(await self.ctn_done(), 3)
        self.assertEqual(attempts, [0, 0, 1, 2, 3])

    async def test_a_channel_that_fails_does_not_keep_the_others_from_the_store(self):
        """review A2: an exception while the old states of one channel are signed is logged, the next channel is still
        written; the pass ends in that exception, so the running filler tries the failed channel again."""
        build_breachable_history(self.alice, self.bob)  # bob's states 0..3 revoked
        carol = self.create_mock_lnwallet(name="carol")
        a2, c2 = create_test_channels(alice_lnwallet=self.alice_lnwallet, bob_lnwallet=carol)
        self.alice_lnwallet._add_channel(a2)
        pay_alice_to_bob(a2, c2, b'\x11' * 32)  # carol's state 0 revoked
        outpoint2 = a2.funding_outpoint.to_str()
        self.assertEqual(list(self.alice_lnwallet.channels.values()), [self.alice, a2])  # the failing one comes first
        original = channel_watch.make_penalty_rows

        def failing(chan, ctn, *, sweep_address):
            if chan is self.alice:
                raise ValueError("cannot sign this one")
            return original(chan, ctn, sweep_address=sweep_address)
        with mock.patch.object(channel_watch, 'make_penalty_rows', failing):
            with self.assertLogs('electrum.channel_watch', level='WARNING') as logs:
                with self.assertRaises(ValueError):
                    await self.filler.reconcile()
                stored = await self.store.list_wallet_channels(self.filler.wallet_key)
                self.assertEqual(stored, {self.outpoint: -1, outpoint2: 0})
        self.assertEqual(await self.store.count_penalties(), 1)  # carol's state 0: her to_local
        self.assertEqual(len([line for line in logs.output if 'could not write the old states of a channel' in line]), 1)
        # the next pass, the failure gone, writes the channel that failed
        await self.filler.reconcile()
        stored = await self.store.list_wallet_channels(self.filler.wallet_key)
        self.assertEqual(stored, {self.outpoint: 3, outpoint2: 0})
        self.assertEqual(await self.store.count_penalties(), 5)  # 4 of bob's states and carol's one

    async def test_a_revocation_the_wallet_saves_wakes_the_running_filler(self):
        """review A1 / B3: the path lnpeer.on_revoke_and_ack -> LNWallet.save_channel -> event 'channel' -> the running
        filler, without wake_up() or reconcile() by hand."""
        task = asyncio.ensure_future(self.filler.run())
        try:
            # its first pass puts the channel into the store, nothing revoked yet; then it waits for an event
            for _i in range(300):
                if self.filler.num_passes == 1 and await self.ctn_done() == -1:
                    break
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.2)
            self.assertEqual((self.filler.num_passes, await self.ctn_done()), (1, -1))
            pay_alice_to_bob(self.alice, self.bob, b'\x07' * 32)  # bob's state 0 revoked
            self.assertEqual(self.alice.get_oldest_unrevoked_ctn(REMOTE), 1)
            self.assertEqual(self.filler.num_passes, 1)
            self.alice_lnwallet.save_channel(self.alice)  # what lnpeer does once a revocation was received
            for _i in range(300):
                if self.filler.num_ctns_written:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(self.filler.num_ctns_written, 1)
        finally:
            task.cancel()
        self.assertEqual(self.filler.num_passes, 2)
        self.assertEqual(await self.ctn_done(), 0)

    async def test_rows_and_the_done_mark_are_written_together(self):
        await self.store.add_channel(self.outpoint, self.filler.wallet_key, self.alice.get_funding_address())
        good = (b'h' * 16, b'n' * 12, b'blob')
        bad = (b'i' * 16, b'n' * 12, object())  # sqlite cannot store it: the write fails after the first row
        with self.assertRaises(Exception):
            await self.store.write_ctn(self.outpoint, self.filler.wallet_key, 0, [good, bad])
        self.assertEqual(await self.store.count_penalties(), 0)
        self.assertEqual(await self.ctn_done(), -1)
        # and a state out of order writes nothing
        self.assertFalse(await self.store.write_ctn(self.outpoint, self.filler.wallet_key, 1, [good]))
        self.assertEqual(await self.store.count_penalties(), 0)

    async def test_the_backfill_lets_others_run_and_catches_a_revocation_meanwhile(self):
        build_breachable_history(self.alice, self.bob)
        order = []
        original = self.store.write_ctn

        def recording(outpoint, wallet_key, ctn, rows):
            order.append(('write', ctn))
            if ctn == 0:  # a payment, so a new revocation, while the backfill runs
                pay_alice_to_bob(self.alice, self.bob, b'\x09' * 32)
                self.filler.wake_up()
            return original(outpoint, wallet_key, ctn, rows)

        async def ticker():
            while True:
                order.append('tick')
                await asyncio.sleep(0)
        tick_task = asyncio.ensure_future(ticker())
        with mock.patch.object(self.store, 'write_ctn', side_effect=recording):
            task = asyncio.ensure_future(self.filler.run())
            try:
                await self.wait_until(lambda: self.filler.num_ctns_written == 5)
            finally:
                task.cancel()
                tick_task.cancel()
        self.assertEqual(self.alice.get_oldest_unrevoked_ctn(REMOTE), 5)
        self.assertEqual(await self.ctn_done(), 4)
        writes = [i for i, x in enumerate(order) if x != 'tick']
        self.assertEqual([order[i][1] for i in writes], [0, 1, 2, 3, 4])
        for a, b in zip(writes, writes[1:]):
            self.assertIn('tick', order[a + 1:b], f"nothing else ran between {order[a]} and {order[b]}")

    async def test_both_sides_of_a_channel_in_one_store(self):
        build_breachable_history(self.alice, self.bob)
        bob_filler = StoreFiller(self.bob_lnwallet, self.store)
        await self.filler.reconcile()
        await bob_filler.reconcile()
        self.assertNotEqual(self.filler.wallet_key, bob_filler.wallet_key)
        self.assertEqual(await self.store.count_penalties(self.filler.wallet_key), 4)
        self.assertEqual(await self.store.count_penalties(bob_filler.wallet_key), 4)
        self.assertEqual(len(await self.store.list_channels()), 1)
        self.alice._state = ChannelState.REDEEMED
        await self.filler.reconcile()
        self.assertEqual(await self.store.count_penalties(), 4)
        self.assertEqual(await self.store.count_penalties(bob_filler.wallet_key), 4)
        self.assertEqual(len(await self.store.list_channels()), 1)


class _DamagedStore:
    """The helpers of the cells that meet the store's own errors (a read-only store, a damaged page): moved here
    unchanged from TestStoreFillerLogVolume, to be shared with TestCheckStoreErrors (BR-154). The class using it has
    bob's channel (A, self.outpoint) and carol's (B, self.outpoint2), self.filler, self.store and
    self.damaged_stores."""

    async def make_read_only(self):
        """sqlite's read-only mode on the store's own connection: every write of the store fails in sqlite"""
        def query_only(store):
            store.conn.execute("PRAGMA query_only = 1")
        await sql(query_only)(self.store)

    async def asyncTearDown(self):
        # a store left with a transaction open (a failed removal before BR-153) never completes its stop: the last
        # commit of its SQL thread fails. Waited for with a bound here, so that this reads as the red of the cell that
        # asserts the stop, not as a hang of the others
        for store in self.damaged_stores:
            await self.stop_store(store)
        await super().asyncTearDown()

    async def stop_store(self, store):
        store.stop()
        waiter = asyncio.ensure_future(store.stopped_event.wait())
        await asyncio.wait({waiter}, timeout=10)  # a hang guard: what is asserted is the event
        waiter.cancel()

    def named(self, stored):
        return {('A' if k == self.outpoint else 'B' if k == self.outpoint2 else k): v for k, v in stored.items()}

    async def stored(self):
        return self.named(await self.store.list_wallet_channels(self.filler.wallet_key))

    async def in_transaction(self):
        def read(store):
            return store.conn.in_transaction
        return await sql(read)(self.store)

    async def damage_a_and_give_b_a_new_state(self):
        """Probe P5 of review A round 1 of watch-alive: a REAL damaged page under the rows of ONE channel - the
        leftmost leaf of the penalties table, which holds the first state of bob's channel (A) alone. A's rows are then
        unreadable; carol's channel (B) gets a new state to write, which goes to another page."""
        await self.filler.reconcile()  # bob's states 0..3, carol's state 0
        self.assertEqual(await self.stored(), {'A': 3, 'B': 0})
        pay_alice_to_bob(self.a2, self.c2, b'\x22' * 32)  # carol's state 1 revoked
        conn = sqlite3.connect(f'file:{self.store.path}?mode=ro', uri=True)
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        root = conn.execute("SELECT rootpage FROM sqlite_master WHERE type='table' AND name='penalties'").fetchone()[0]
        first_hint = conn.execute("SELECT hint FROM penalties ORDER BY rowid LIMIT 1").fetchone()[0]
        a_hints = [r[0] for r in conn.execute("SELECT hint FROM penalties WHERE funding_outpoint=?", (self.outpoint,))]
        conn.close()
        self.assertIn(first_hint, a_hints)  # the first row is A's
        self.a_first_hint = first_hint
        with open(self.store.path, 'r+b') as f:
            f.seek((root - 1) * page_size)
            page = f.read(page_size)
            self.assertEqual(page[0], 0x05)  # the root of penalties is an interior page: its leaves are pages apart
            first_cell = struct.unpack('>H', page[12:14])[0]
            leftmost = struct.unpack('>I', page[first_cell:first_cell + 4])[0]
            f.seek((leftmost - 1) * page_size)
            f.write(b'\xff' * page_size)
            f.seek(24)  # the file change counter: the store's connection drops what it cached of the file
            counter = struct.unpack('>I', f.read(4))[0]
            f.seek(24)
            f.write(struct.pack('>I', counter + 1))
        self.stores.remove(self.store)
        self.damaged_stores.append(self.store)

    def committed(self, query, *args):
        """what another connection sees of the store's file: only what was committed"""
        conn = sqlite3.connect(f'file:{self.store.path}?mode=ro', uri=True)
        try:
            return conn.execute(query, args).fetchall()
        finally:
            conn.close()


class TestStoreFillerLogVolume(_DamagedStore, _ChannelsBase):
    """BR-146 R1 (review A round 1): a store that cannot be used makes the running filler fail every pass, one pass per
    RETRY_INTERVAL; each failed pass writes ONE line at WARNING or above, of any electrum logger, whatever the number of
    channels and wherever the store fails (opening it again, or a write of each channel). And review A F1 of BR-146:
    a store error of one channel does not keep the other channels from being written - every channel is tried in
    every pass. The store errors here are sqlite's own, met by the real store (its writes recorded, never replaced).
    BR-153: the same for the store's errors where a pass adds a channel to the store or removes a swept one from it -
    an add or a removal that fails changes nothing and leaves no transaction open - and for a channel that fails on its
    own there."""

    PASSES = 10

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.damaged_stores = []
        carol = self.create_mock_lnwallet(name="carol")
        self.a2, self.c2 = create_test_channels(alice_lnwallet=self.alice_lnwallet, bob_lnwallet=carol)
        self.alice_lnwallet._add_channel(self.a2)
        self.outpoint2 = self.a2.funding_outpoint.to_str()
        build_breachable_history(self.alice, self.bob)  # bob's states 0..3 revoked
        pay_alice_to_bob(self.a2, self.c2, b'\x11' * 32)  # carol's state 0 revoked: both channels have a state to write
        # the order the filler goes through them: bob's channel (A) first, carol's (B) second
        self.assertEqual(list(self.alice_lnwallet.channels.values()), [self.alice, self.a2])

    async def add_both_channels(self):
        """the channels in the store, as an earlier pass left them, nothing written yet"""
        for chan in (self.alice, self.a2):
            await self.store.add_channel(chan.funding_outpoint.to_str(), self.filler.wallet_key,
                                         chan.get_funding_address())
        self.assertEqual(await self.store.list_wallet_channels(self.filler.wallet_key),
                         {self.outpoint: -1, self.outpoint2: -1})

    def filler_line(self, error):
        """the running filler's line for a failed pass, written out here"""
        return ("WARNING:electrum.channel_watch.StoreFiller.[alice]:"
                f"could not update the store of the background check: {error}")

    def tried_writes(self):
        """records the channel of every write the filler tries; the real write runs"""
        tried = []
        original = self.store.write_ctn

        def write(outpoint, wallet_key, ctn, rows):
            tried.append('A' if outpoint == self.outpoint else 'B' if outpoint == self.outpoint2 else outpoint)
            return original(outpoint, wallet_key, ctn, rows)
        return tried, mock.patch.object(self.store, 'write_ctn', side_effect=write)

    def store_file(self, name, *, content=None, version=None):
        path = os.path.join(self.electrum_path, name)
        if content is not None:
            with open(path, 'wb') as f:
                f.write(content)
        if version is not None:
            conn = sqlite3.connect(path)
            conn.execute(f"PRAGMA user_version = {version}")
            conn.commit()
            conn.close()
        return path

    async def warnings_of_failed_passes(self, filler):
        """Runs the filler's own loop (StoreFiller.run) for PASSES failed passes, woken by hand; returns every line of
        the electrum loggers at WARNING or above written meanwhile (any module, any level from WARNING up: review B
        F2), and the passes that failed."""
        failed = []
        original = filler.reconcile

        async def counted():
            try:
                await original()
            except BaseException:
                failed.append(1)
                raise
        with mock.patch.object(filler, 'reconcile', counted), mock.patch.object(StoreFiller, 'RETRY_INTERVAL', 3600):
            with self.assertLogs('electrum', level='WARNING') as logs:
                task = asyncio.ensure_future(filler.run())
                try:
                    for n in range(1, self.PASSES + 1):
                        await self.wait_until(lambda: len(failed) == n)
                        if n < self.PASSES:
                            filler.wake_up()  # the next pass now rather than after RETRY_INTERVAL
                finally:
                    task.cancel()
        return logs.output, len(failed)

    async def test_a_store_of_a_newer_version(self):
        store = self.new_store(self.store_file('newer.sqlite', version=2))
        with self.assertRaises(StoreUnavailable):
            await store.list_channels()  # the store's first warning, when it got opened, is behind us
        warnings, failed = await self.warnings_of_failed_passes(StoreFiller(self.alice_lnwallet, store))
        self.assertEqual(failed, 10)
        self.assertEqual(len(warnings), 10, warnings)

    async def test_a_file_that_is_not_a_store(self):
        store = self.new_store(self.store_file('broken.sqlite', content=b'not a database' * 100))
        with self.assertRaises(StoreUnavailable):
            await store.list_channels()  # the store's first warning, when it got opened, is behind us
        warnings, failed = await self.warnings_of_failed_passes(StoreFiller(self.alice_lnwallet, store))
        self.assertEqual(failed, 10)
        self.assertEqual(len(warnings), 10, warnings)

    async def test_the_store_says_its_error_once_and_a_different_one_again(self):
        """the reverse side of saying it once: the store tries to open again at each request, quietly while the error
        stays the same, and says it when the cause changed (here: a broken file replaced, in place, by a store of a
        newer version)"""
        path = self.store_file('changing.sqlite', content=b'not a database' * 100)
        store = self.new_store(path)
        with self.assertRaises(StoreUnavailable):
            await store.list_channels()  # the first warning, when it got opened, is behind us
        newer = self.store_file('newer.sqlite', version=2)
        with open(newer, 'rb') as f:
            newer_bytes = f.read()
        with self.assertLogs(LOG, level='WARNING') as logs:
            for _ in range(3):
                with self.assertRaises(StoreUnavailable):
                    await store.list_channels()
            with open(path, 'r+b') as f:  # the same file, which the store keeps open
                f.truncate(0)
                f.write(newer_bytes)
            for _ in range(3):
                with self.assertRaises(StoreUnavailable):
                    await store.list_channels()
        self.assertEqual(
            logs.output,
            ["WARNING:electrum.channel_watch.ChannelWatchStore:the store cannot be used: "
             "StoreUnavailable('the store is of a newer version: 2')"])

    async def test_the_store_says_its_first_failure(self):
        """review A F2, the other side of saying it once: a store that cannot be used from its first opening says so
        at that opening, and not again at the requests after it"""
        path = self.store_file('broken.sqlite', content=b'not a database' * 100)
        with self.assertLogs('electrum', level='WARNING') as logs:
            store = self.new_store(path)
            for _ in range(4):
                with self.assertRaises(StoreUnavailable):
                    await store.list_channels()
        self.assertEqual(
            logs.output,
            ["WARNING:electrum.channel_watch.ChannelWatchStore:the store cannot be used: "
             "DatabaseError('file is not a database')"])

    async def test_a_store_that_fails_each_write(self):
        """opened fine, then every write fails in sqlite (the store's connection made read-only after the start): one
        line per pass, and every channel is tried in every pass"""
        await self.add_both_channels()
        await self.make_read_only()
        tried, writes = self.tried_writes()
        with writes:
            warnings, failed = await self.warnings_of_failed_passes(self.filler)
        self.assertEqual(failed, 10)
        self.assertEqual(warnings, [self.filler_line("OperationalError('attempt to write a readonly database')")] * 10)
        self.assertEqual(tried, ['A', 'B'] * 10)  # both channels, in every pass
        self.assertEqual(await self.store.list_wallet_channels(self.filler.wallet_key),
                         {self.outpoint: -1, self.outpoint2: -1})

    async def test_a_store_damaged_after_it_opened(self):
        """review B F1: the file damaged under the open store (the pages of the penalties overwritten in place): every
        write fails with sqlite's DatabaseError, which is not an OperationalError; one line per pass, every channel
        tried in every pass"""
        await self.add_both_channels()
        conn = sqlite3.connect(f'file:{self.store.path}?mode=ro', uri=True)
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        roots = [r[0] for r in conn.execute(
            "SELECT rootpage FROM sqlite_master WHERE tbl_name='penalties' AND rootpage > 0")]
        conn.close()
        self.assertEqual(len(roots), 3)  # the table, its primary key, penalties_by_channel
        with open(self.store.path, 'r+b') as f:
            for root in roots:
                f.seek((root - 1) * page_size)
                f.write(b'\xff' * page_size)
            f.seek(24)  # the file change counter: the store's connection drops what it cached of the file
            counter = struct.unpack('>I', f.read(4))[0]
            f.seek(24)
            f.write(struct.pack('>I', counter + 1))
        tried, writes = self.tried_writes()
        with writes:
            warnings, failed = await self.warnings_of_failed_passes(self.filler)
        self.assertEqual(failed, 10)
        self.assertEqual(warnings, [self.filler_line("DatabaseError('database disk image is malformed')")] * 10)
        self.assertEqual(tried, ['A', 'B'] * 10)
        self.assertEqual(await self.store.list_wallet_channels(self.filler.wallet_key),
                         {self.outpoint: -1, self.outpoint2: -1})

    async def test_a_full_store_lets_the_smaller_write_of_another_channel_in(self):
        """review A F1: a store error that hits the writes of one channel only. The file cannot grow any more
        (sqlite's own page limit stands in for a full disk; the error is sqlite's): bob's next state, with an HTLC in
        flight, does not fit, carol's first state, smaller, fits in the room the file has. Bob's channel comes first
        and fails in every pass; carol's gets written all the same"""
        wallet = self.filler.wallet_key
        await self.add_both_channels()
        rows = channel_watch.make_penalty_rows(self.alice, 0, sweep_address=self.alice.get_sweep_address())
        self.assertTrue(await self.store.write_ctn(self.outpoint, wallet, 0, rows))  # bob's state 0, written before

        def no_more_pages(store):
            pages = store.conn.execute("PRAGMA page_count").fetchone()[0]
            store.conn.execute(f"PRAGMA max_page_count = {pages}")
        await sql(no_more_pages)(self.store)
        errors = []
        for _ in range(3):  # three passes
            with self.assertRaises(sqlite3.OperationalError) as cm:
                await self.filler.reconcile()
            errors.append(repr(cm.exception))
        self.assertEqual(errors, ["OperationalError('database or disk is full')"] * 3)
        self.assertEqual(await self.store.list_wallet_channels(wallet), {self.outpoint: 0, self.outpoint2: 0})

    async def test_the_line_of_the_pass_names_the_store_error_after_a_channel_failed_on_its_own(self):
        """a channel that fails on its own (signing) has its own line; the store's error, which has none, is the one
        the line of the pass names - a store that fails is not hidden behind one channel's fault"""
        await self.add_both_channels()
        await self.make_read_only()
        original = channel_watch.make_penalty_rows

        def failing(chan, ctn, *, sweep_address):
            if chan is self.alice:
                raise ValueError("cannot sign this one")
            return original(chan, ctn, sweep_address=sweep_address)
        tried, writes = self.tried_writes()
        with writes, mock.patch.object(channel_watch, 'make_penalty_rows', failing):
            warnings, failed = await self.warnings_of_failed_passes(self.filler)
        self.assertEqual(failed, 10)
        self.assertEqual(warnings, [
            "WARNING:electrum.channel_watch.StoreFiller.[alice]:could not write the old states of a channel: "
            "ValueError('cannot sign this one')",
            self.filler_line("OperationalError('attempt to write a readonly database')"),
        ] * 10)
        self.assertEqual(tried, ['B'] * 10)  # bob's channel fails before its write

    # ---- BR-153: the store's errors where a pass adds or removes a channel

    async def refuse_to_add_a(self, refuse=True):
        """sqlite refuses to insert bob's channel (A) only - a trigger of the store's own file, its error sqlite's"""
        def change(store):
            if refuse:
                store.conn.execute(
                    "CREATE TRIGGER refuse_a BEFORE INSERT ON channels WHEN NEW.funding_outpoint = "
                    f"'{self.outpoint}' BEGIN SELECT RAISE(ABORT, 'no room for this one'); END")
            else:
                store.conn.execute("DROP TRIGGER refuse_a")
            store.conn.commit()
        await sql(change)(self.store)

    async def refuse_to_remove_a(self):
        """sqlite refuses to delete the row of bob's channel (A) in `channels` only - the last statement of a removal,
        after its breaches and penalties were deleted in the same transaction"""
        def change(store):
            store.conn.execute(
                "CREATE TRIGGER refuse_removing_a BEFORE DELETE ON channels WHEN OLD.funding_outpoint = "
                f"'{self.outpoint}' BEGIN SELECT RAISE(ABORT, 'cannot remove this one'); END")
            store.conn.commit()
        await sql(change)(self.store)

    def rows_of_a(self):
        """A's penalties, and the breaches and notified breaches (all of them A's here), as committed"""
        return (self.committed("SELECT count(*) FROM penalties WHERE funding_outpoint=?", self.outpoint)[0][0],
                self.committed("SELECT count(*) FROM breaches")[0][0],
                self.committed("SELECT count(*) FROM breaches_notified")[0][0])

    async def no_busy_wait(self):
        """the store's connection does not wait for a lock another connection holds (sqlite3 of python waits for it
        by default): sqlite says 'database is locked' at once"""
        def change(store):
            store.conn.execute("PRAGMA busy_timeout = 0")
        await sql(change)(self.store)

    @contextlib.contextmanager
    def another_reader(self):
        """another connection reads the store and keeps its shared lock until the end of its transaction: a write of the
        store's own connection goes through, its COMMIT cannot take the file"""
        reader = sqlite3.connect(self.store.path, isolation_level=None)
        try:
            reader.execute("BEGIN")
            self.assertEqual(reader.execute("SELECT count(*) FROM channels").fetchone()[0], 2)
            yield
        finally:
            if reader.in_transaction:
                reader.execute("ROLLBACK")
            reader.close()

    async def test_control_a_damaged_page_under_a_channel_with_nothing_to_write(self):
        """control of P5: A not swept, nothing new to write for it - B's new state goes in despite the damaged page,
        which is there all the same: A's first row cannot be read (review B F4 of BR-153)"""
        await self.damage_a_and_give_b_a_new_state()
        await self.filler.reconcile()
        self.assertEqual(await self.stored(), {'A': 3, 'B': 1})
        with self.assertRaises(sqlite3.DatabaseError) as cm:
            await self.store.get_penalty(self.a_first_hint)
        self.assertEqual(repr(cm.exception), "DatabaseError('database disk image is malformed')")

    async def test_a_swept_channel_on_a_damaged_page_lets_the_others_be_written(self):
        """P5: A swept (REDEEMED), its removal reads its damaged rows and fails in every pass; B's new state is written
        all the same, in the first pass"""
        await self.damage_a_and_give_b_a_new_state()
        self.alice._state = ChannelState.REDEEMED
        errors = []
        for _ in range(3):  # three passes
            with self.assertRaises(sqlite3.DatabaseError) as cm:
                await self.filler.reconcile()
            errors.append(repr(cm.exception))
        self.assertEqual(errors, ["DatabaseError('database disk image is malformed')"] * 3)
        self.assertEqual(await self.stored(), {'A': 3, 'B': 1})  # A stays, removed by a pass that can

    async def test_a_failed_removal_leaves_no_transaction_and_the_store_stops(self):
        """the failed removal is rolled back: no transaction is left open, the next request of the SQL thread (another
        channel's breach) is committed - seen by another connection - and the store's stop completes. Two passes: in
        the second, B has nothing left to write, so the removal is the last request of the pass (in the first, B's
        write after it would roll back on its own failure and hide a removal without its own rollback)"""
        await self.damage_a_and_give_b_a_new_state()
        self.alice._state = ChannelState.REDEEMED
        for _ in range(2):  # two passes
            with self.assertRaises(sqlite3.DatabaseError):
                await self.filler.reconcile()
        self.assertEqual(await self.stored(), {'A': 3, 'B': 1})
        self.assertIs(await self.in_transaction(), False)
        self.assertIs(await self.store.add_breach(b'\x33' * 32, self.outpoint2, 1234), True)
        conn = sqlite3.connect(f'file:{self.store.path}?mode=ro', uri=True)
        try:
            seen = conn.execute("SELECT funding_outpoint, first_seen FROM breaches").fetchall()
        finally:
            conn.close()
        self.assertEqual(seen, [(self.outpoint2, 1234)])
        await self.stop_store(self.store)
        self.assertIs(self.store.stopped_event.is_set(), True)

    async def test_a_channel_the_store_cannot_add_lets_the_others_in_and_catches_up(self):
        """the store refuses to add A: B is added and written in the same pass, A is tried again in the next pass, with
        no line of its own (the running filler says the pass); once the store takes it, A catches up"""
        await self.refuse_to_add_a()
        with self.assertNoLogs('electrum', level='WARNING'):
            for _ in range(2):  # two passes
                with self.assertRaises(sqlite3.IntegrityError) as cm:
                    await self.filler.reconcile()
                self.assertEqual(repr(cm.exception), "IntegrityError('no room for this one')")
        self.assertEqual(await self.stored(), {'B': 0})
        self.assertEqual(await self.store.count_penalties(), 1)  # carol's state 0: her to_local
        self.assertIs(await self.in_transaction(), False)
        await self.refuse_to_add_a(refuse=False)
        await self.filler.reconcile()
        self.assertEqual(await self.stored(), {'A': 3, 'B': 0})
        self.assertEqual(await self.store.count_penalties(), 5)  # bob's 4 states and carol's 1

    async def test_a_failed_removal_is_one_line_of_the_pass(self):
        """the running filler, the removal of A failing in every pass: one line per pass, B written in the first"""
        await self.damage_a_and_give_b_a_new_state()
        self.alice._state = ChannelState.REDEEMED
        tried, writes = self.tried_writes()
        with writes:
            warnings, failed = await self.warnings_of_failed_passes(self.filler)
        self.assertEqual(failed, 10)
        self.assertEqual(warnings, [self.filler_line("DatabaseError('database disk image is malformed')")] * 10)
        self.assertEqual(tried, ['B'])  # B's new state, in the first pass; then nothing is left to write
        self.assertEqual(await self.stored(), {'A': 3, 'B': 1})

    async def test_a_failed_add_is_one_line_of_the_pass(self):
        """the running filler, the store refusing to add A in every pass: one line per pass, B written in the first"""
        await self.refuse_to_add_a()
        tried, writes = self.tried_writes()
        with writes:
            warnings, failed = await self.warnings_of_failed_passes(self.filler)
        self.assertEqual(failed, 10)
        self.assertEqual(warnings, [self.filler_line("IntegrityError('no room for this one')")] * 10)
        self.assertEqual(tried, ['B'])
        self.assertEqual(await self.stored(), {'B': 0})

    async def test_a_channel_added_in_a_pass_where_another_add_failed_gets_the_job_scheduled(self):
        """review A F1 / review B F5 of BR-153: a pass that adds B while the store refuses to add A tells that the store's
        channels changed, so the background job gets scheduled (the real ChannelWatchManager, a recording stand-in for
        the java class): on the store with no channel yet the job is cancelled, after the pass it is scheduled"""
        config = SimpleConfig({'electrum_path': self.electrum_path})
        config.TERMS_OF_USE_ACCEPTED = 1  # BR-248: the person accepted the terms of use
        self.assertEqual(store_path(config), self.store.path)
        job = FakeJobService()
        manager = ChannelWatchManager(config, job_service=job, context='context')
        try:
            await self.refuse_to_add_a()
            manager.update_schedule()
            with self.assertRaises(sqlite3.IntegrityError):
                await self.filler.reconcile()
            self.assertEqual(await self.stored(), {'B': 0})
            self.assertEqual(job.calls, [('cancel',), ('schedule', 720)])
        finally:
            manager.unregister_callbacks()

    async def test_a_removal_refused_at_its_last_statement_removes_nothing(self):
        """review A F2 of BR-153, all of a removal or nothing: sqlite refuses to delete A's row of `channels` (the last
        statement), after A's breaches and penalties went in the same transaction - none of A's rows is gone, as another
        connection sees it, and no transaction is left open; B's new state is written. Two passes: in the second, B has
        nothing left to write, so the removal is the last request of the pass"""
        await self.filler.reconcile()  # bob's states 0..3, carol's state 0
        hint = self.committed("SELECT hint FROM penalties WHERE funding_outpoint=? ORDER BY hint", self.outpoint)[0][0]
        self.assertIs(await self.store.add_breach(hint, self.outpoint, 1234), True)
        await self.store.mark_breaches_notified([hint])
        self.assertEqual(self.rows_of_a(), (4, 1, 1))  # before: bob's 4 states, a breach of one, told
        pay_alice_to_bob(self.a2, self.c2, b'\x22' * 32)  # carol's state 1 revoked
        await self.refuse_to_remove_a()
        self.alice._state = ChannelState.REDEEMED
        errors = []
        for _ in range(2):  # two passes
            with self.assertRaises(sqlite3.IntegrityError) as cm:
                await self.filler.reconcile()
            errors.append(repr(cm.exception))
        self.assertEqual(errors, ["IntegrityError('cannot remove this one')"] * 2)
        self.assertIs(await self.in_transaction(), False)
        self.assertEqual(self.rows_of_a(), (4, 1, 1))
        self.assertEqual(await self.stored(), {'A': 3, 'B': 1})

    async def test_a_removal_whose_commit_fails_leaves_no_transaction(self):
        """review B F1 of BR-153 (its probe PB1): the statements of a removal go through, its COMMIT fails (another
        connection reads the store) - rolled back: no transaction left open, nothing removed"""
        await self.filler.reconcile()
        self.assertEqual(await self.stored(), {'A': 3, 'B': 0})
        await self.no_busy_wait()
        with self.another_reader():
            with self.assertRaises(sqlite3.OperationalError) as cm:
                await self.store.remove_channel(self.outpoint, self.filler.wallet_key)
        self.assertEqual(repr(cm.exception), "OperationalError('database is locked')")
        self.assertIs(await self.in_transaction(), False)
        self.assertEqual(await self.stored(), {'A': 3, 'B': 0})

    async def test_an_add_whose_commit_fails_leaves_no_transaction(self):
        """the same for the other writer of the first loop (BR-153 round 1, the fixer's own mutation: add_channel's
        commit out of its guarded block): the INSERT of an add goes through, its COMMIT fails - rolled back: no
        transaction left open, the channel not added"""
        await self.filler.reconcile()
        self.assertEqual(await self.stored(), {'A': 3, 'B': 0})
        await self.no_busy_wait()
        with self.another_reader():
            with self.assertRaises(sqlite3.OperationalError) as cm:
                await self.store.add_channel(
                    'ef' * 32 + ':0', self.filler.wallet_key, 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq')
        self.assertEqual(repr(cm.exception), "OperationalError('database is locked')")
        self.assertIs(await self.in_transaction(), False)
        self.assertEqual(await self.stored(), {'A': 3, 'B': 0})

    async def test_a_channel_forgotten_on_a_damaged_page_leaves_no_transaction(self):
        """review A F4 of BR-153: A removed from the wallet while its rows sit on the damaged page of P5 - the store
        cannot forget it (one line), no transaction is left open, and B's next state is written and committed"""
        await self.damage_a_and_give_b_a_new_state()
        with self.alice_lnwallet.lock:
            self.alice_lnwallet._channels.pop(self.alice.channel_id)  # as LNWallet.remove_channel does
        with self.assertLogs('electrum', level='WARNING') as logs:
            await self.filler.forget_channel(self.outpoint)
        self.assertEqual(logs.output, [
            "WARNING:electrum.channel_watch.StoreFiller.[alice]:could not remove a channel from the store of the "
            "background check: DatabaseError('database disk image is malformed')"])
        self.assertIs(await self.in_transaction(), False)
        await self.filler.reconcile()
        self.assertEqual(self.named(dict(self.committed("SELECT funding_outpoint, ctn_done FROM channels"))),
                         {'A': 3, 'B': 1})

    async def test_a_channel_that_fails_on_its_own_before_the_store_lets_the_others_be_written(self):
        """report element 8 of BR-153 (review A D2): A, new to the store, fails on its own before the store is asked
        (what tells whether it is a backup, its state, its funding address): it has its own line and is skipped for
        the pass; B is added and written in the same pass; once A's fault is gone, A catches up"""
        for method in ('is_backup', 'get_state', 'get_funding_address'):
            with self.subTest(method):
                store = self.new_store(os.path.join(self.electrum_path, f'{method}.sqlite'))
                filler = StoreFiller(self.alice_lnwallet, store)
                with mock.patch.object(self.alice, method, side_effect=ValueError(f"no {method} today")):
                    with self.assertLogs('electrum', level='WARNING') as logs:
                        with self.assertRaises(ValueError) as cm:
                            await filler.reconcile()
                self.assertEqual(repr(cm.exception), f"ValueError('no {method} today')")
                self.assertEqual(logs.output, [
                    "WARNING:electrum.channel_watch.StoreFiller.[alice]:could not write the old states of a channel: "
                    f"ValueError('no {method} today')"])
                self.assertEqual(self.named(await store.list_wallet_channels(filler.wallet_key)), {'B': 0})
                await filler.reconcile()
                self.assertEqual(self.named(await store.list_wallet_channels(filler.wallet_key)), {'A': 3, 'B': 0})


class TestStoreFillerNoAnchors(TestStoreFiller):
    TEST_ANCHOR_CHANNELS = False


class TestCheck(_ChannelsBase):
    """C4, C6: what the check broadcasts for what spent the funding output."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.seen = build_breachable_history(self.alice, self.bob)
        await self.filler.reconcile()
        self.funding_txid = self.outpoint.split(':')[0]

    def network_with_spender(self, txid, height=100, tip=100, **kwargs):
        """The history of the funding output, under the script hash of the funding address as bob (the other side)
        has it: a check that asks another script hash gets an empty one."""
        history = [{'tx_hash': self.funding_txid, 'height': 90}]
        if txid is not None:
            history.append({'tx_hash': txid, 'height': height})
        return FakeNetwork({scripthash_of(self.bob.get_funding_address()): history}, tip=tip, **kwargs)

    async def test_an_old_state_gets_its_penalty(self):
        network = self.network_with_spender(self.seen[0].txid())
        with self.assertLogs(LOG, level='INFO') as logs:
            result = await channel_watch.check(network, self.store)
        self.assertEqual(result['broadcast_calls'], 1)
        self.assertEqual(result['penalties'], 1)
        self.assertEqual(result['channels'], 1)
        self.assertIn(f"INFO:{LOG}:channels checked: 1 channels, 1 penalties broadcast", logs.output)
        self.assertEqual(network.asked, [scripthash_of(self.bob.get_funding_address())])
        tx = network.broadcast[0]
        prevout = tx.inputs()[0].prevout
        self.assertEqual(prevout.txid.hex(), self.seen[0].txid())
        value_in = self.seen[0].outputs()[prevout.out_idx].value
        # 4 blocks left of alice's delay of 5: the top level, 1000 sat/vB for 121 vbytes
        self.assertEqual(value_in - tx.outputs()[0].value, 121_000)
        self.assertTrue(self.alice_lnwallet.wallet.is_mine(tx.outputs()[0].address))

    async def test_an_old_state_with_an_htlc_gets_a_penalty_per_output(self):
        network = self.network_with_spender(self.seen[1].txid())
        result = await channel_watch.check(network, self.store)
        self.assertEqual(result['broadcast_calls'], 2 if self.TEST_ANCHOR_CHANNELS else 3)
        spent = sorted(tx.inputs()[0].prevout.txid.hex() == self.seen[1].txid() for tx in network.broadcast)
        self.assertEqual(spent, [True, True] if self.TEST_ANCHOR_CHANNELS else [False, True, True])

    async def test_a_refused_penalty_does_not_stop_the_others(self):
        """review B2: the server refuses the first penalty of an old state with an HTLC; the next ones of that state
        are still broadcast."""
        network = self.network_with_spender(self.seen[1].txid(), refuse={0})
        with self.assertLogs(LOG, level='INFO') as logs:
            result = await channel_watch.check(network, self.store)
        # to_local and the HTLC output; without anchors also the output of bob's HTLC transaction
        num_outputs = 2 if self.TEST_ANCHOR_CHANNELS else 3
        self.assertEqual(result['broadcast_calls'], num_outputs)
        self.assertEqual(result['penalties'], num_outputs - 1)
        self.assertEqual(len(network.calls), num_outputs)
        self.assertEqual(network.broadcast, network.calls[1:])
        self.assertIn(
            f"INFO:{LOG}:channels checked: 1 channels, {num_outputs - 1} penalties broadcast", logs.output)

    async def test_a_notification_not_posted_is_tried_again_by_the_next_run(self):
        """review A3: a breach counts as told only once its notification was posted (as BR-78): no notifier (the
        process killed before it), a post that raised or one not shown leave it to the next run; once posted, never
        again."""
        calls = []

        def notifier(result):
            def post():
                calls.append(result)
                if result == 'raises':
                    raise Exception("ClassNotFoundException")
                return result
            return post
        network = self.network_with_spender(self.seen[0].txid())
        for notify in (None, notifier('raises'), notifier(False), notifier(True), notifier(True)):
            await channel_watch.check(network, self.store, notify=notify)
        self.assertEqual(calls, ['raises', False, True])
        self.assertEqual(len(network.broadcast), 5)  # every run broadcasts it again, told or not

    async def test_nothing_is_broadcast_for_a_legitimate_close(self):
        cases = {
            'cooperative close': 'ab' * 32,
            "bob's latest state": self.seen[4].txid(),
            "alice's own force close": self.alice.get_latest_commitment(LOCAL).txid(),
            'unchanged channel': None,
        }
        for name, txid in cases.items():
            network = self.network_with_spender(txid)
            with self.assertLogs(LOG, level='INFO') as logs:
                result = await channel_watch.check(network, self.store)
            self.assertEqual(result['broadcast_calls'], 0, name)
            self.assertEqual(network.broadcast, [], name)
            self.assertIn(f"INFO:{LOG}:channels checked: 1 channels, 0 penalties broadcast", logs.output, name)

    async def test_no_network_checks_nothing(self):
        network = self.network_with_spender(self.seen[0].txid(), fail=True)
        with self.assertLogs(LOG, level='INFO') as logs:
            result = await channel_watch.check(network, self.store)
        self.assertEqual(result['channels'], 0)
        self.assertEqual(result['broadcast_calls'], 0)
        self.assertIn(f"INFO:{LOG}:channels checked: 0 channels, 0 penalties broadcast", logs.output)

    async def test_one_notification_per_breach(self):
        notified = []
        network = self.network_with_spender(self.seen[0].txid())
        await channel_watch.check(network, self.store, notify=lambda: notified.append(1) or True)
        await channel_watch.check(network, self.store, notify=lambda: notified.append(1) or True)
        self.assertEqual(len(notified), 1)
        self.assertEqual(len(network.broadcast), 2)  # it is broadcast again: that is harmless, a replacement may be due
        # another old state of the same channel is another breach
        network = self.network_with_spender(self.seen[2].txid())
        await channel_watch.check(network, self.store, notify=lambda: notified.append(1) or True)
        self.assertEqual(len(notified), 2)


class TestCheckNoAnchors(TestCheck):
    TEST_ANCHOR_CHANNELS = False


class _CheckStoreErrorsBase(_DamagedStore, _ChannelsBase):
    """BR-154: the store's own errors met by the check (sqlite's: a read-only connection - the suite's full disk -, a
    damaged page, a trigger of the store's file), the real store and the real check, a recording stand-in network.
    Every count is written by hand: a breach of the first state of a channel (no HTLC) has one penalty, to_local;
    alice's delay is 5 and the breach has 1 confirmation (height 100, tip 100), so 4 blocks are left."""

    BREACH_LINE = f"WARNING:{LOG}:a channel peer published an old state. blocks left: 4"
    READ_ONLY = "OperationalError('attempt to write a readonly database')"
    MALFORMED = "DatabaseError('database disk image is malformed')"

    def store_line(self, num, first):
        """the one line of a run in which the store failed, written out here"""
        return f"WARNING:{LOG}:store errors in this check: {num}, the first: {first}"

    def notifier(self):
        """a notification that gets posted; returns the list of its posts"""
        posts = []

        def post():
            posts.append(1)
            return True
        return posts, post

    def damage_root(self, name):
        """the root page of a table or an index of the store overwritten in place (review B's PB2)"""
        conn = sqlite3.connect(f'file:{self.store.path}?mode=ro', uri=True)
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        root = conn.execute("SELECT rootpage FROM sqlite_master WHERE name=?", (name,)).fetchone()[0]
        conn.close()
        with open(self.store.path, 'r+b') as f:
            f.seek((root - 1) * page_size)
            f.write(b'\xff' * page_size)
            f.seek(24)  # the file change counter: the store's connection drops what it cached of the file
            counter = struct.unpack('>I', f.read(4))[0]
            f.seek(24)
            f.write(struct.pack('>I', counter + 1))
        self.stores.remove(self.store)
        self.damaged_stores.append(self.store)

    async def refuse(self, table, when, message):
        """sqlite refuses the inserts into `table` that match `when` - a trigger of the store's own file"""
        def change(store):
            store.conn.execute(
                f"CREATE TRIGGER refuse_{table} BEFORE INSERT ON {table} WHEN {when} "
                f"BEGIN SELECT RAISE(ABORT, '{message}'); END")
            store.conn.commit()
        await sql(change)(self.store)

    async def stops(self):
        """whether the store's stop completes (bounded: a store left with a transaction open never completes it)"""
        await self.stop_store(self.store)
        return self.store.stopped_event.is_set()

    def history(self, funding_outpoint, txid):
        h = [{'tx_hash': funding_outpoint.split(':')[0], 'height': 90}]
        if txid is not None:
            h.append({'tx_hash': txid, 'height': 100})
        return h

    def prevouts(self, network):
        """the old state each broadcast call spends, in the order of the calls"""
        return [tx.inputs()[0].prevout.txid.hex() for tx in network.calls]


class TestCheckStoreErrorsOneChannel(_CheckStoreErrorsBase):
    """One channel (bob's), a breach of its state 0."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.damaged_stores = []
        self.seen = build_breachable_history(self.alice, self.bob)
        await self.filler.reconcile()
        self.hint = hint_for_txid(self.seen[0].txid())

    def network(self):
        return FakeNetwork({scripthash_of(self.bob.get_funding_address()): self.history(
            self.outpoint, self.seen[0].txid())}, tip=100)

    async def test_a_store_that_refuses_every_write_still_gets_the_penalty_broadcast(self):
        """C1, review B's PB3: add_breach fails - the penalty goes out all the same, the run says the store's error"""
        await self.make_read_only()
        network = self.network()
        result = await channel_watch.check(network, self.store)
        self.assertEqual(self.prevouts(network), [self.seen[0].txid()])
        self.assertEqual(result, {'channels': 1, 'penalties': 1, 'broadcast_calls': 1, 'new_breaches': 0,
                                  'store_errors': 1, 'store_error': self.READ_ONLY})

    async def test_a_breach_whose_bookkeeping_failed_is_found_and_told_again(self):
        """C9: run 1 on a read-only store (the breach not recorded, its notification posted but not marked); runs 2
        and 3 on the store writable again: run 2 counts it new and tells it again, run 3 neither"""
        await self.make_read_only()
        network = self.network()
        posts, post = self.notifier()
        results, num_posts = [], []
        for run in range(3):
            if run == 1:
                def writable(store):
                    store.conn.execute("PRAGMA query_only = 0")
                await sql(writable)(self.store)
            results.append(await channel_watch.check(network, self.store, notify=post))
            num_posts.append(len(posts))
        self.assertEqual(results, [
            {'channels': 1, 'penalties': 1, 'broadcast_calls': 1, 'new_breaches': 0,
             'store_errors': 2, 'store_error': self.READ_ONLY},  # add_breach, then the mark
            {'channels': 1, 'penalties': 1, 'broadcast_calls': 1, 'new_breaches': 1},
            {'channels': 1, 'penalties': 1, 'broadcast_calls': 1, 'new_breaches': 0},
        ])
        self.assertEqual(num_posts, [1, 2, 2])
        self.assertEqual(self.prevouts(network), [self.seen[0].txid()] * 3)

    async def test_a_told_mark_that_cannot_be_read_counts_as_not_told(self):
        """C10: the index the told breaches are looked up by is damaged - the penalty goes out, the user is told (once
        more rather than never), the mark fails too, the run says both"""
        self.damage_root('sqlite_autoindex_breaches_notified_1')
        with self.assertRaises(sqlite3.DatabaseError) as cm:
            await self.store.is_breach_notified(self.hint)
        self.assertEqual(repr(cm.exception), self.MALFORMED)
        network = self.network()
        posts, post = self.notifier()
        with self.assertLogs('electrum', level='WARNING') as logs:
            result = await channel_watch.check(network, self.store, notify=post)
        self.assertEqual(self.prevouts(network), [self.seen[0].txid()])
        self.assertEqual(posts, [1])
        self.assertEqual(logs.output, [self.BREACH_LINE, self.store_line(2, self.MALFORMED)])
        self.assertEqual(result, {'channels': 1, 'penalties': 1, 'broadcast_calls': 1, 'new_breaches': 1,
                                  'store_errors': 2, 'store_error': self.MALFORMED})

    async def test_the_penalties_go_out_before_the_store_records_the_breach(self):
        """C11: nothing fails - the broadcast first, the bookkeeping after it; the numbers of the run are today's four,
        and the only line at WARNING is the breach's"""
        network = self.network()
        order = []
        broadcast = network.broadcast_transaction

        async def recorded_broadcast(tx):
            order.append('broadcast')
            return await broadcast(tx)

        def recorded(name):
            original = getattr(self.store, name)

            def call(*args):
                order.append(name)
                return original(*args)
            return mock.patch.object(self.store, name, side_effect=call)
        network.broadcast_transaction = recorded_broadcast
        with recorded('add_breach'), recorded('is_breach_notified'):
            with self.assertLogs('electrum', level='WARNING') as logs:
                result = await channel_watch.check(network, self.store)
        self.assertEqual(order, ['broadcast', 'add_breach', 'is_breach_notified'])
        self.assertEqual(logs.output, [self.BREACH_LINE])
        self.assertEqual(result, {'channels': 1, 'penalties': 1, 'broadcast_calls': 1, 'new_breaches': 1})

    async def test_a_store_that_cannot_be_opened_fails_the_run(self):
        """C12: without the list of its channels there is nothing to check - the run fails, as before BR-154"""
        path = os.path.join(self.electrum_path, 'broken.sqlite')
        with open(path, 'wb') as f:
            f.write(b'not a database' * 100)
        store = self.new_store(path)
        network = self.network()
        with self.assertRaises(StoreUnavailable):
            await channel_watch.check(network, store)
        self.assertEqual(network.asked, [])


    async def test_a_breach_whose_penalties_are_all_refused_is_still_recorded_and_told(self):
        """review A F1 of BR-154: the server refuses every penalty of the breach (e.g. one already mined) - the breach
        is still recorded and the user told: the bookkeeping does not wait for an accepted broadcast"""
        network = FakeNetwork({scripthash_of(self.bob.get_funding_address()): self.history(
            self.outpoint, self.seen[0].txid())}, tip=100, refuse={0})
        posts, post = self.notifier()
        result = await channel_watch.check(network, self.store, notify=post)
        self.assertEqual(result, {'channels': 1, 'penalties': 0, 'broadcast_calls': 1, 'new_breaches': 1})
        self.assertEqual(posts, [1])
        self.assertEqual(self.committed("SELECT hint FROM breaches_notified"), [(self.hint,)])

    async def test_every_penalty_of_a_breach_goes_out_before_the_store_records_it(self):
        """review A F1 of BR-154 (C11 with several penalties): bob's state 1 has an HTLC - every broadcast of the breach
        comes before its bookkeeping, not only the first; to_local and the HTLC output, without anchors also the
        output of bob's HTLC transaction"""
        network = FakeNetwork({scripthash_of(self.bob.get_funding_address()): self.history(
            self.outpoint, self.seen[1].txid())}, tip=100)
        order = []
        broadcast = network.broadcast_transaction

        async def recorded_broadcast(tx):
            order.append('broadcast')
            return await broadcast(tx)

        def recorded(name):
            original = getattr(self.store, name)

            def call(*args):
                order.append(name)
                return original(*args)
            return mock.patch.object(self.store, name, side_effect=call)
        network.broadcast_transaction = recorded_broadcast
        with recorded('add_breach'), recorded('is_breach_notified'):
            await channel_watch.check(network, self.store)
        num_outputs = 2 if self.TEST_ANCHOR_CHANNELS else 3
        self.assertEqual(order, ['broadcast'] * num_outputs + ['add_breach', 'is_breach_notified'])


class TestCheckStoreErrors(_CheckStoreErrorsBase):
    """Two channels, the check going through bob's (A) first: its funding outpoint sorts before carol's (B) - produced
    by the seeds, asserted in the setUp."""

    CHANNEL_SEED = b'seed 0'
    CAROL_SEED = b'seed 1'

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.damaged_stores = []
        carol = self.create_mock_lnwallet(name="carol")
        self.a2, self.c2 = create_test_channels(
            alice_lnwallet=self.alice_lnwallet, bob_lnwallet=carol, random_seed=self.CAROL_SEED)
        self.alice_lnwallet._add_channel(self.a2)
        self.outpoint2 = self.a2.funding_outpoint.to_str()
        self.assertLess(self.outpoint, self.outpoint2)  # the order of the check (ORDER BY funding_outpoint)
        self.seen = build_breachable_history(self.alice, self.bob)  # bob's states 0..3 revoked
        self.carol_state_0 = self.c2.get_latest_commitment(LOCAL)  # carol's own, while it is her latest
        pay_alice_to_bob(self.a2, self.c2, b'\x11' * 32)  # revokes it
        self.hint_a = hint_for_txid(self.seen[0].txid())
        self.hint_b = hint_for_txid(self.carol_state_0.txid())
        await self.filler.reconcile()
        self.assertEqual(await self.stored(), {'A': 3, 'B': 0})

    def network(self, a, b):
        """the histories of both funding outputs; `a`, `b`: what spent each, None for nothing"""
        return FakeNetwork({
            scripthash_of(self.bob.get_funding_address()): self.history(self.outpoint, a),
            scripthash_of(self.c2.get_funding_address()): self.history(self.outpoint2, b),
        }, tip=100)

    async def test_a_swept_channel_on_a_damaged_page_lets_the_next_one_be_punished_and_told(self):
        """C2 (review A F5): A swept, its removal failing on the damaged page under its rows, which the check reads
        for A's breach; B's breach, checked after A, is broadcast, recorded and told; the run says A's error"""
        await self.damage_a_and_give_b_a_new_state()
        self.assertEqual(self.a_first_hint, self.hint_a)  # A's breach is the row on the damaged page
        self.alice._state = ChannelState.REDEEMED
        with self.assertRaises(sqlite3.DatabaseError):
            await self.filler.reconcile()
        self.assertEqual(await self.stored(), {'A': 3, 'B': 1})  # A stays
        network = self.network(self.seen[0].txid(), self.carol_state_0.txid())
        posts, post = self.notifier()
        with self.assertLogs('electrum', level='WARNING') as logs:
            result = await channel_watch.check(network, self.store, notify=post)
        self.assertEqual(self.prevouts(network), [self.carol_state_0.txid()])
        self.assertEqual(logs.output, [self.BREACH_LINE, self.store_line(1, self.MALFORMED)])
        self.assertEqual(result, {'channels': 2, 'penalties': 1, 'broadcast_calls': 1, 'new_breaches': 1,
                                  'store_errors': 1, 'store_error': self.MALFORMED})
        self.assertEqual(posts, [1])
        self.assertEqual(self.committed("SELECT hint FROM breaches_notified"), [(self.hint_b,)])
        self.assertIs(await self.in_transaction(), False)
        self.assertIs(await self.stops(), True)

    async def test_a_breach_the_store_cannot_record_on_a_later_channel(self):
        """C3: A's breach found and broadcast first; B's breach, whose record sqlite refuses, is broadcast all the
        same, and the user is told of both"""
        await self.refuse('breaches', f"NEW.funding_outpoint = '{self.outpoint2}'", 'no room for this breach')
        network = self.network(self.seen[0].txid(), self.carol_state_0.txid())
        posts, post = self.notifier()
        result = await channel_watch.check(network, self.store, notify=post)
        self.assertEqual(self.prevouts(network), [self.seen[0].txid(), self.carol_state_0.txid()])
        self.assertEqual(result, {'channels': 2, 'penalties': 2, 'broadcast_calls': 2, 'new_breaches': 1,
                                  'store_errors': 1, 'store_error': "IntegrityError('no room for this breach')"})
        self.assertEqual(posts, [1])
        self.assertEqual(sorted(self.committed("SELECT hint FROM breaches_notified")),
                         sorted([(self.hint_a,), (self.hint_b,)]))
        self.assertEqual(self.committed("SELECT hint FROM breaches"), [(self.hint_a,)])
        self.assertIs(await self.in_transaction(), False)

    async def test_a_read_only_store_is_one_line_of_the_run(self):
        """C8: both breaches, every write refused (two records, then the mark): one line of the store for the run"""
        await self.make_read_only()
        network = self.network(self.seen[0].txid(), self.carol_state_0.txid())
        posts, post = self.notifier()
        with self.assertLogs('electrum', level='WARNING') as logs:
            result = await channel_watch.check(network, self.store, notify=post)
        self.assertEqual(logs.output, [self.BREACH_LINE, self.BREACH_LINE, self.store_line(3, self.READ_ONLY)])
        self.assertEqual(result, {'channels': 2, 'penalties': 2, 'broadcast_calls': 2, 'new_breaches': 0,
                                  'store_errors': 3, 'store_error': self.READ_ONLY})
        self.assertEqual(posts, [1])

    async def test_the_run_names_its_first_store_error(self):
        """C14 (the implementer's mutation: the run named its last store error - 0 red before this cell): A's record
        refused, then the mark refused, each with its own message - the line and the numbers of the run name A's"""
        await self.refuse('breaches', f"NEW.funding_outpoint = '{self.outpoint}'", 'no room for this breach')
        await self.refuse('breaches_notified', '1', 'cannot mark this one')
        network = self.network(self.seen[0].txid(), self.carol_state_0.txid())
        posts, post = self.notifier()
        with self.assertLogs('electrum', level='WARNING') as logs:
            result = await channel_watch.check(network, self.store, notify=post)
        first = "IntegrityError('no room for this breach')"
        self.assertEqual(logs.output, [self.BREACH_LINE, self.BREACH_LINE, self.store_line(2, first)])
        self.assertEqual(result, {'channels': 2, 'penalties': 2, 'broadcast_calls': 2, 'new_breaches': 1,
                                  'store_errors': 2, 'store_error': first})
        self.assertEqual(posts, [1])
        self.assertEqual(self.committed("SELECT count(*) FROM breaches_notified"), [(0,)])

    async def test_a_failed_record_of_a_breach_leaves_no_transaction_for_the_filler(self):
        """C4, review B's PB2: add_breach fails on the damaged root of `breaches` (in the app the fillers share the SQL
        thread): no transaction is left open, the filler's next pass writes B's new state, the store stops"""
        pay_alice_to_bob(self.a2, self.c2, b'\x22' * 32)  # carol's state 1 revoked: B has a state to write
        self.damage_root('breaches')
        with self.assertRaises(sqlite3.DatabaseError) as cm:
            await self.store.add_breach(b'\x33' * 16, self.outpoint, 1234)
        self.assertEqual(repr(cm.exception), self.MALFORMED)
        self.assertIs(await self.in_transaction(), False)
        await self.filler.reconcile()
        self.assertEqual(await self.stored(), {'A': 3, 'B': 1})
        self.assertIs(await self.stops(), True)

    async def test_a_failed_record_of_a_breach_then_the_stop(self):
        """C5, review B's PB2c: nothing follows the failed add_breach (the background process): the store stops"""
        self.damage_root('breaches')
        with self.assertRaises(sqlite3.DatabaseError):
            await self.store.add_breach(b'\x33' * 16, self.outpoint, 1234)
        self.assertIs(await self.stops(), True)

    async def test_a_failed_mark_leaves_no_transaction(self):
        """C6: the mark fails on the damaged root of `breaches_notified`: no transaction left open, the store stops"""
        self.damage_root('breaches_notified')
        with self.assertRaises(sqlite3.DatabaseError) as cm:
            await self.store.mark_breaches_notified([self.hint_a])
        self.assertEqual(repr(cm.exception), self.MALFORMED)
        self.assertIs(await self.in_transaction(), False)
        self.assertIs(await self.stops(), True)

    async def test_a_mark_refused_for_its_second_breach_marks_none(self):
        """C7 (review A F6 b): the first breach inserted, the second refused - neither is marked, no transaction is
        left open: both get told again"""
        await self.refuse('breaches_notified', f"NEW.hint = X'{self.hint_b.hex()}'", 'cannot mark this one')
        with self.assertRaises(sqlite3.IntegrityError):
            await self.store.mark_breaches_notified([self.hint_a, self.hint_b])
        self.assertIs(await self.in_transaction(), False)
        self.assertEqual(self.committed("SELECT count(*) FROM breaches_notified"), [(0,)])

    async def test_a_failed_lookup_does_not_skip_a_later_item_of_the_same_channel(self):
        """review B F1 of BR-154 (reviewer B's PC1): A's history has the funding, its state 0 (row on the damaged page)
        and its state 1 (row readable, another page) - the failed lookup of the first item does not skip the second"""
        await self.damage_a_and_give_b_a_new_state()
        with self.assertRaises(sqlite3.DatabaseError):
            await self.store.get_penalty(self.hint_a)
        row = await self.store.get_penalty(hint_for_txid(self.seen[1].txid()))  # readable: on another page
        self.assertEqual(row[0], self.outpoint)
        funding = {'tx_hash': self.outpoint.split(':')[0], 'height': 90}
        network = FakeNetwork({
            scripthash_of(self.bob.get_funding_address()): [
                funding, {'tx_hash': self.seen[0].txid(), 'height': 100}, {'tx_hash': self.seen[1].txid(), 'height': 100}],
        }, tip=100)
        result = await channel_watch.check(network, self.store)
        self.assertEqual(set(self.prevouts(network)), {self.seen[1].txid()})
        self.assertEqual(result['store_errors'], 1)

    async def test_a_store_error_without_a_breach_tells_nobody(self):
        """review B F2 of BR-154 (reviewer B's PC2): a store error on A and no breach anywhere - nothing is posted"""
        await self.damage_a_and_give_b_a_new_state()
        network = self.network(self.seen[0].txid(), None)
        posts, post = self.notifier()
        result = await channel_watch.check(network, self.store, notify=post)
        self.assertEqual(result, {'channels': 2, 'penalties': 0, 'broadcast_calls': 0, 'new_breaches': 0,
                                  'store_errors': 1, 'store_error': self.MALFORMED})
        self.assertEqual(posts, [])


class TestFeeLevel(_ChannelsBase):
    """C5: the level chosen, and E1 of the plan's second check: blocks left are counted from the server's tip."""

    LEVELS = [1, 3, 10, 30, 100, 300, 1000]

    def test_choose_feerate(self):
        none = {2: None, 25: None}
        rows = [
            # kind, levels, estimates (sat/vB), remaining -> level
            ('to_local', self.LEVELS, none, 1000, 30),             # no estimate: 30
            ('to_local', self.LEVELS, {2: 50, 25: 7}, 1000, 10),  # the slow target for to_local
            ('htlc', self.LEVELS, {2: 50, 25: 7}, 1000, 100),     # the fast one for an HTLC output
            ('htlc_2nd', self.LEVELS, {2: 50, 25: 7}, 1000, 10),  # the slow one for a second stage
            ('to_local', self.LEVELS, {2: 50, 25: 30}, 1000, 30), # an estimate equal to a level
            ('to_local', self.LEVELS, {2: 50, 25: 7}, 505, 10),
            ('to_local', self.LEVELS, {2: 50, 25: 7}, 504, 30),   # one level up
            ('to_local', self.LEVELS, {2: 50, 25: 7}, 289, 30),
            ('to_local', self.LEVELS, {2: 50, 25: 7}, 288, 1000), # the top affordable
            ('to_local', self.LEVELS, {2: 50, 25: 2000}, 1000, 1000),  # an estimate above every level
            ('to_local', [1, 3, 10, 30, 100], {2: 50, 25: 7}, 100, 100),  # the top of what this output affords
            ('to_local', [1, 3, 10, 30, 100], {2: 50, 25: 7}, 400, 30),
            ('to_local', [1, 3, 10, 30, 100], {2: 50, 25: 500}, 1000, 100),
            ('to_local', [1], none, 1000, 1),
        ]
        for kind, levels, estimates, remaining, expected in rows:
            self.assertEqual(choose_feerate(kind, levels, estimates, remaining), expected,
                             (kind, levels, estimates, remaining))

    async def test_blocks_left_are_counted_from_the_servers_tip(self):
        build_breachable_history(self.alice, self.bob)
        _ctx_txid, outputs = self.alice.create_penalty_txs(0, PENALTY_FEERATES, sweep_address=self.alice.get_sweep_address())
        kind, levels = outputs[0]
        self.assertEqual(kind, 'to_local')
        breach_txid = 'cd' * 32
        funding_outpoint = 'ef' * 32 + ':0'
        hint, nonce, blob = encrypt_penalties(breach_txid, 1008, [('to_local', levels)])
        await self.store.add_channel(funding_outpoint, 'k', self.alice.get_funding_address())
        self.assertTrue(await self.store.write_ctn(funding_outpoint, 'k', 0, [(hint, nonce, blob)]))
        rows = [
            # breach height, server tip, our own headers, estimates (sat/kB) -> level
            (201, 1000, 500, {}, 1000),   # 800 confirmations by the server: 208 left. by our headers it would be 30
            (0, 1000, 1000, {}, 30),      # still in the mempool: the whole delay left
            (498, 1000, 1000, {25: 7000}, 10),  # 503 confirmations: 505 left
            (497, 1000, 1000, {25: 7000}, 30),  # 504 left: one level up
        ]
        for height, tip, local, estimates, expected in rows:
            history = [{'tx_hash': 'ef' * 32, 'height': 10}, {'tx_hash': breach_txid, 'height': height}]
            network = FakeNetwork({scripthash_of(self.alice.get_funding_address()): history},
                                  tip=tip, local_height=local, estimates=estimates)
            await channel_watch.check(network, self.store)
            self.assertEqual(len(network.broadcast), 1, (height, tip))
            self.assertEqual(bytes.fromhex(network.broadcast[0].serialize()), levels[expected], (height, tip))


class TestStoreVersion(ElectrumTestCase):
    """C14: a store of a newer version, or a broken one, is never read nor dropped."""

    async def test_a_newer_or_broken_store(self):
        config = SimpleConfig({'electrum_path': self.electrum_path})
        path = store_path(config)
        self.assertEqual(count_watched_channels(config), 0)  # no store
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE channels (funding_outpoint TEXT)")
        conn.execute("INSERT INTO channels VALUES ('x:0')")
        conn.execute("PRAGMA user_version = 2")
        conn.commit()
        conn.close()
        self.assertIsNone(count_watched_channels(config))
        store = ChannelWatchStore(util.get_asyncio_loop(), path)
        try:
            with self.assertRaises(StoreUnavailable):
                await store.list_channels()
        finally:
            store.stop()
            await store.stopped_event.wait()
        conn = sqlite3.connect(path)
        self.assertEqual(conn.execute("SELECT count(*) FROM channels").fetchone()[0], 1)  # not dropped
        conn.close()
        with open(path, 'wb') as f:
            f.write(b'not a database' * 100)
        self.assertIsNone(count_watched_channels(config))
        store = ChannelWatchStore(util.get_asyncio_loop(), path)
        try:
            with self.assertRaises(StoreUnavailable):
                await store.list_channels()
        finally:
            store.stop()
            await store.stopped_event.wait()


class TestStoreWrittenBeforeTheNotifiedTable(ElectrumTestCase):
    """review A3: the breaches told about got a table of their own, the version of the store stays the same. A store
    of that version written before the table (its schema at 6575e7d3c, written out here) keeps every row, gets the
    table, and its breach counts as not told yet."""

    async def test_its_rows_stay_and_its_breach_is_not_told_yet(self):
        config = SimpleConfig({'electrum_path': self.electrum_path})
        path = store_path(config)
        outpoint, address, hint = 'ef' * 32 + ':0', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq', b'h' * 16
        conn = sqlite3.connect(path)
        conn.execute("""CREATE TABLE channels (
            funding_outpoint TEXT NOT NULL, wallet_key TEXT NOT NULL, funding_address TEXT NOT NULL,
            ctn_done INTEGER NOT NULL, PRIMARY KEY (funding_outpoint, wallet_key))""")
        conn.execute("""CREATE TABLE penalties (
            hint BLOB PRIMARY KEY, funding_outpoint TEXT NOT NULL, wallet_key TEXT NOT NULL,
            nonce BLOB NOT NULL, blob BLOB NOT NULL)""")
        conn.execute("""CREATE TABLE breaches (
            hint BLOB PRIMARY KEY, funding_outpoint TEXT NOT NULL, first_seen INTEGER NOT NULL)""")
        conn.execute("INSERT INTO channels VALUES (?, 'k', ?, 3)", (outpoint, address))
        conn.execute("INSERT INTO penalties VALUES (?, ?, 'k', ?, ?)", (hint, outpoint, b'n' * 12, b'blob'))
        conn.execute("INSERT INTO breaches VALUES (?, ?, 1)", (hint, outpoint))
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
        conn.close()
        store = ChannelWatchStore(util.get_asyncio_loop(), path)
        try:
            self.assertEqual(await store.list_channels(), [(outpoint, address)])
            self.assertEqual(await store.list_wallet_channels('k'), {outpoint: 3})
            self.assertEqual(await store.get_penalty(hint), (outpoint, b'n' * 12, b'blob'))
            self.assertFalse(await store.is_breach_notified(hint))
        finally:
            store.stop()
            await store.stopped_event.wait()
        conn = sqlite3.connect(path)
        try:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM breaches").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM breaches_notified").fetchone()[0], 0)
        finally:
            conn.close()
        self.assertEqual(count_watched_channels(config), 1)


class TestBackgroundProcess(ElectrumTestCase):
    """C7, C-lock, C-path: the real run(), with a real Network that reaches no server."""

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.config.NETWORK_AUTO_CONNECT = True  # BR-694: the person chose the server

    async def make_store_with_a_channel(self):
        store = ChannelWatchStore(util.get_asyncio_loop(), store_path(self.config))
        try:
            await store.add_channel('ef' * 32 + ':0', 'k', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq')
        finally:
            store.stop()
            await store.stopped_event.wait()

    async def test_the_check_opens_no_wallet_and_keeps_to_its_own_files(self):
        import electrum.network
        await self.make_store_with_a_channel()
        wallet_dir = os.path.join(self.config.path, 'wallets')
        os.makedirs(wallet_dir)
        wallet_path = os.path.join(wallet_dir, 'default_wallet')
        with open(wallet_path, 'wb') as f:
            f.write(b'an encrypted wallet')
        certs = os.path.join(self.config.path, 'certs')
        os.makedirs(certs)
        with open(os.path.join(certs, 'example.org'), 'wb') as f:
            f.write(b'the pinned certificate')
        opened = mock.MagicMock(side_effect=AssertionError("a wallet got opened"))
        try:
            with mock.patch('electrum.wallet_db.WalletDB.__init__', opened), \
                    mock.patch('electrum.storage.WalletStorage.__init__', opened), \
                    mock.patch('electrum.daemon.Daemon.__init__', opened), \
                    mock.patch.object(channel_watch, 'CONNECT_TIMEOUT', 1):
                entry = await asyncio.to_thread(channel_watch.run, self.config, timeout=30)
        finally:
            electrum.network._INSTANCE = None
        self.assertEqual(opened.call_count, 0)
        self.assertIn('no server could be reached', entry['error'])
        with open(wallet_path, 'rb') as f:
            self.assertEqual(f.read(), b'an encrypted wallet')
        history = read_history(self.config)
        self.assertEqual(len(history), 1)
        self.assertIn('finished', history[0])
        # the network files of the check are in its own directory, none in the app's
        net_dir = os.path.join(self.config.path, channel_watch.NETWORK_DIR_NAME)
        self.assertTrue(os.path.exists(os.path.join(net_dir, 'blockchain_headers')))
        self.assertFalse(os.path.exists(os.path.join(self.config.path, 'blockchain_headers')))
        self.assertFalse(os.path.exists(os.path.join(self.config.path, 'recent_servers')))
        with open(os.path.join(net_dir, 'certs', 'example.org'), 'rb') as f:
            self.assertEqual(f.read(), b'the pinned certificate')

    def test_the_network_config_reads_the_users_settings_in_memory(self):
        self.config.NETWORK_SERVER = 'electrum.example.org:50002:s'
        self.config.NETWORK_PROXY = 'socks5:127.0.0.1:9050'
        net_config = make_network_config(self.config)
        self.assertEqual(net_config.path, os.path.join(self.config.path, 'channel_watch'))
        self.assertEqual(net_config.NETWORK_SERVER, 'electrum.example.org:50002:s')
        self.assertEqual(net_config.NETWORK_PROXY, 'socks5:127.0.0.1:9050')
        self.assertFalse(net_config.NETWORK_ONESERVER)  # the user's default, not forced
        net_config.NETWORK_SERVER = 'other.example.org:50002:s'  # the check's changes are forgotten
        self.assertEqual(self.config.NETWORK_SERVER, 'electrum.example.org:50002:s')
        self.assertFalse(os.path.exists(os.path.join(net_config.path, 'config')))

    async def test_the_server_the_checks_network_picks(self):
        """coordinator's decision of 23.11 (D4, option A): the user's server settings as they are. The server a
        Network built on the check's config actually picks, not only the config values."""
        import electrum.network
        from electrum import constants
        cases = []
        try:
            # a fresh install: auto_connect, no server pinned -> one of the chain's servers, not localhost:1:s
            network = electrum.network.Network(make_network_config(self.config))
            cases.append(('default', network.default_server, network.auto_connect, network.oneserver))
        finally:
            electrum.network._INSTANCE = None
        default_server = cases[0][1]
        self.assertNotEqual(str(default_server), 'localhost:1:s')
        self.assertIn(default_server.host, constants.net.DEFAULT_SERVERS)
        self.assertEqual(cases[0][2:], (True, False))
        # a user who pinned one server -> exactly that server, alone
        self.config.NETWORK_AUTO_CONNECT = False
        self.config.NETWORK_ONESERVER = True
        self.config.NETWORK_SERVER = 'electrum.example.org:50002:s'
        try:
            network = electrum.network.Network(make_network_config(self.config))
            self.assertEqual(str(network.default_server), 'electrum.example.org:50002:s')
            self.assertEqual((network.auto_connect, network.oneserver), (False, True))
        finally:
            electrum.network._INSTANCE = None

    async def test_histories_are_asked_only_through_the_main_interface(self):
        """the check asks the history of each funding address as the app does: through the main interface alone."""
        import electrum.network
        asked = []

        class Interface:
            def __init__(self, name):
                self.name = name
                self.ready = asyncio.get_running_loop().create_future()
                self.ready.set_result(1)
                self.got_disconnected = asyncio.Event()

            async def get_history_for_scripthash(self, sh):
                asked.append(self.name)
                return []
        try:
            network = electrum.network.Network(make_network_config(self.config))
            main, other = Interface('main'), Interface('other')
            network.interface = main
            network.interfaces = {'main': main, 'other': other}
            self.assertEqual(await network.get_history_for_scripthash('ab' * 32), [])
        finally:
            electrum.network._INSTANCE = None
        self.assertEqual(asked, ['main'])

    async def test_nothing_runs_while_the_app_holds_the_lock(self):
        await self.make_store_with_a_channel()
        lock = ChannelWatchLock(self.config)
        self.assertTrue(lock.acquire())
        try:
            with mock.patch('electrum.network.Network') as network_class:
                result = await asyncio.to_thread(channel_watch.run, self.config, timeout=5)
            self.assertEqual(result, {})
            self.assertEqual(network_class.call_count, 0)
            self.assertEqual(read_history(self.config), [])
        finally:
            lock.release()

    async def test_no_store_no_network(self):
        with mock.patch('electrum.network.Network') as network_class:
            with self.assertLogs(LOG, level='INFO') as logs:
                result = await asyncio.to_thread(channel_watch.run, self.config, timeout=5)
        self.assertEqual(result, {})
        self.assertEqual(network_class.call_count, 0)
        self.assertIn(f"INFO:{LOG}:channels checked: 0 channels, 0 penalties broadcast", logs.output)


class TestTheConnectedCheck(_ChannelsBase):
    """C7 on the connected path (review B4): the real run() with a stand-in Network that is connected and serves a
    breach, the wallet constructors raising: the penalty is broadcast, no wallet is opened."""

    async def test_the_connected_check_broadcasts_and_opens_no_wallet(self):
        import electrum.network
        seen = build_breachable_history(self.alice, self.bob)
        await self.filler.reconcile()
        config = SimpleConfig({'electrum_path': self.electrum_path})
        config.NETWORK_AUTO_CONNECT = True  # BR-694: the person chose the server
        self.assertEqual(store_path(config), self.store.path)
        history = [{'tx_hash': self.outpoint.split(':')[0], 'height': 90}, {'tx_hash': seen[0].txid(), 'height': 100}]
        histories = {scripthash_of(self.bob.get_funding_address()): history}
        networks = []

        class ConnectedNetwork(FakeNetwork):
            run_from_another_thread = electrum.network.Network.run_from_another_thread

            def __init__(self, network_config):
                # estimates in sat/kB, as the server gives them
                super().__init__(histories, tip=100, estimates={2: 30_000, 25: 30_000})
                self.path = network_config.path
                self.events = []
                networks.append(self)

            def start(self):
                self.events.append('start')

            async def stop(self, *, full_shutdown=False):
                self.events.append('stop')

        opened = mock.MagicMock(side_effect=AssertionError("a wallet got opened"))
        with mock.patch('electrum.wallet_db.WalletDB.__init__', opened), \
                mock.patch('electrum.storage.WalletStorage.__init__', opened), \
                mock.patch('electrum.daemon.Daemon.__init__', opened), \
                mock.patch('electrum.network.Network', ConnectedNetwork):
            entry = await asyncio.to_thread(channel_watch.run, config, timeout=30)
        self.assertEqual(opened.call_count, 0)
        self.assertNotIn('error', entry)
        self.assertEqual({k: entry[k] for k in ('channels', 'penalties', 'broadcast_calls', 'new_breaches')},
                         {'channels': 1, 'penalties': 1, 'broadcast_calls': 1, 'new_breaches': 1})
        self.assertEqual(len(networks), 1)
        self.assertEqual(networks[0].events, ['start', 'stop'])
        self.assertEqual(networks[0].path, os.path.join(self.electrum_path, 'channel_watch'))
        self.assertEqual(networks[0].broadcast[0].inputs()[0].prevout.txid.hex(), seen[0].txid())

    async def test_a_store_error_of_the_background_run_is_kept_in_its_history(self):
        """C13 (BR-154): the real run(), its own store refusing to record the breach (a trigger of the store's file):
        the penalty goes out, the run does not fail, and its entry in the history - which the app logs at its next
        start, the background process logging to logcat only - says the store's error"""
        import electrum.network
        seen = build_breachable_history(self.alice, self.bob)
        await self.filler.reconcile()

        def refuse(store):
            store.conn.execute(
                "CREATE TRIGGER refuse_breaches BEFORE INSERT ON breaches "
                "BEGIN SELECT RAISE(ABORT, 'no room for this breach'); END")
            store.conn.commit()
        await sql(refuse)(self.store)
        config = SimpleConfig({'electrum_path': self.electrum_path})
        config.NETWORK_AUTO_CONNECT = True  # BR-694: the person chose the server
        history = [{'tx_hash': self.outpoint.split(':')[0], 'height': 90}, {'tx_hash': seen[0].txid(), 'height': 100}]
        histories = {scripthash_of(self.bob.get_funding_address()): history}
        networks = []

        class ConnectedNetwork(FakeNetwork):
            run_from_another_thread = electrum.network.Network.run_from_another_thread

            def __init__(self, network_config):
                super().__init__(histories, tip=100, estimates={2: 30_000, 25: 30_000})
                networks.append(self)

            def start(self):
                pass

            async def stop(self, *, full_shutdown=False):
                pass

        with mock.patch('electrum.network.Network', ConnectedNetwork):
            entry = await asyncio.to_thread(channel_watch.run, config, timeout=30)
        expected = {'channels': 1, 'penalties': 1, 'broadcast_calls': 1, 'new_breaches': 0,
                    'store_errors': 1, 'store_error': "IntegrityError('no room for this breach')"}
        self.assertNotIn('error', entry)
        self.assertEqual({k: entry.get(k) for k in expected}, expected)
        recorded = read_history(config)[-1]
        self.assertEqual({k: recorded.get(k) for k in expected}, expected)
        self.assertNotIn('error', recorded)
        self.assertIn('finished', recorded)
        self.assertEqual(networks[0].broadcast[0].inputs()[0].prevout.txid.hex(), seen[0].txid())


class TestLightningStartsWithoutTheStore(ElectrumTestCase):
    """review A4: LNWallet.start_network when the store cannot be opened: Lightning starts without it. The store's
    path cannot be used here because a directory stands there: util.test_read_write_permissions raises, as it does on
    a full disk. The other parts of Lightning are stand-ins: only what start_network spawns counts."""

    async def start(self, *, usable: bool):
        from electrum import lnworker as lnworker_module
        lnw = self.create_mock_lnwallet(name="alice")
        lnw.config.LIGHTNING_CHANNEL_WATCH_STORE = True
        if not usable:
            os.makedirs(store_path(lnw.config))
        spawned = []

        async def reestablish():
            spawned.append('reestablish')
        network = mock.MagicMock()
        network.config = lnw.config
        error = None
        try:
            with mock.patch.object(lnw.lnpeermgr, 'start_network'), \
                    mock.patch.object(lnw.lnwatcher, 'start_network'), \
                    mock.patch.object(lnw.swap_manager, 'start_network'), \
                    mock.patch.object(lnw.onion_message_manager, 'start_network'), \
                    mock.patch.object(lnworker_module, 'LNRater'), \
                    mock.patch.object(lnw, 'reestablish_peers_and_channels', reestablish), \
                    mock.patch.object(lnw, 'main_loop', mock.AsyncMock()):
                with self.assertLogs('electrum', level='INFO') as logs:
                    try:
                        lnw.start_network(network)
                    except Exception as e:
                        error = e
                    self.assertIsNone(error)
                    for _i in range(100):
                        if spawned:
                            break
                        await asyncio.sleep(0.01)
                    self.assertEqual(spawned, ['reestablish'])
        finally:
            await lnw.taskgroup.cancel_remaining()
            for store in list(ChannelWatchStore._instances.values()):
                store.stop()
                await store.stopped_event.wait()
            ChannelWatchStore._instances.clear()
        return lnw, logs.output

    async def test_a_store_that_cannot_be_opened_leaves_lightning_running_without_it(self):
        lnw, logs = await self.start(usable=False)
        self.assertIsNone(lnw.channel_watch_filler)
        self.assertEqual(len([line for line in logs if 'the store of the background check cannot be used' in line]), 1)

    async def test_control_a_usable_store_gets_its_filler(self):
        lnw, logs = await self.start(usable=True)
        self.assertIsInstance(lnw.channel_watch_filler, StoreFiller)
        self.assertEqual([line for line in logs if 'the store of the background check cannot be used' in line], [])


class TestManager(ElectrumTestCase):
    """C8, C9: the schedule, and the job when the app is alive."""

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.config.TERMS_OF_USE_ACCEPTED = 1  # BR-248: the person accepted the terms of use
        self.config.NETWORK_AUTO_CONNECT = True  # BR-701: the person chose the server
        self.job = FakeJobService()

    async def asyncTearDown(self):
        for store in list(ChannelWatchStore._instances.values()):
            store.stop()
            await store.stopped_event.wait()
        ChannelWatchStore._instances.clear()
        await super().asyncTearDown()

    async def add_channel(self):
        store = ChannelWatchStore.for_config(self.config)
        await store.add_channel('ef' * 32 + ':0', 'k', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq')

    def manager(self):
        return ChannelWatchManager(self.config, job_service=self.job, context='context')

    async def test_scheduled_only_with_channels_and_regardless_of_gossip(self):
        manager = self.manager()
        manager.update_schedule()
        self.assertEqual(self.job.calls, [('cancel',)])
        await self.add_channel()
        self.job.calls.clear()
        manager.update_schedule()
        self.assertEqual(self.job.calls, [('schedule', 720)])
        self.config.LIGHTNING_USE_GOSSIP = False
        self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC = False
        self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_UNMETERED_ONLY = True
        self.job.calls.clear()
        manager.update_schedule()
        self.assertEqual(self.job.calls, [('schedule', 720)])
        self.config.LIGHTNING_CHANNEL_WATCH_INTERVAL = 5
        self.job.calls.clear()
        manager.update_schedule()
        self.assertEqual(self.job.calls, [('schedule', 15)])

    async def test_the_store_changing_its_channels_updates_the_schedule(self):
        manager = self.manager()
        await self.add_channel()
        util.trigger_callback('channel_watch_channels')
        await self.wait_until(lambda: self.job.calls)
        self.assertEqual(self.job.calls, [('schedule', 720)])
        del manager

    async def test_an_unreadable_store_leaves_the_job_as_it_is(self):
        with open(store_path(self.config), 'wb') as f:
            f.write(b'not a database' * 100)
        self.manager().update_schedule()
        self.assertEqual(self.job.calls, [])

    async def test_the_app_start_stops_the_background_process_then_takes_the_lock(self):
        await self.add_channel()
        manager = self.manager()
        manager.on_app_start()
        try:
            self.assertEqual(self.job.calls, [('onAppStarted',), ('schedule', 720)])
            self.assertFalse(ChannelWatchLock(self.config).acquire())
        finally:
            manager.lock.release()

    async def test_the_job_in_the_app_checks_lets_the_wallets_catch_up_and_finishes(self):
        await self.add_channel()
        order = []
        self.job = FakeJobService(order)
        manager = self.manager()

        class Wallet:
            def __init__(self):
                self.n = 0

            def is_up_to_date(self):
                self.n += 1
                order.append('wallet')
                return self.n > 2
        wallet = Wallet()
        manager.get_wallets = lambda: [wallet]

        async def fake_check(network, store, **kwargs):
            order.append('check')
            return {'channels': 1, 'penalties': 0, 'broadcast_calls': 0, 'new_breaches': 0}

        async def connected(network, **kwargs):
            return True

        async def no_wait(network, **kwargs):
            return None
        self.job.running = True
        with mock.patch.object(channel_watch, 'check', fake_check), \
                mock.patch.object(channel_watch, 'wait_until_connected', connected), \
                mock.patch.object(channel_watch, 'wait_for_fee_estimates', no_wait):
            manager.poll(object())
            manager.poll(object())  # the same job: no second check
            entry = await manager._job_task
        self.assertEqual(order[0], 'check')
        self.assertEqual(order[-1], 'finish')
        self.assertEqual(self.job.failed, [False])  # a good check asks for no retry (BR-395, plan v2 §4.2)
        self.assertEqual(order.count('check'), 1)
        self.assertEqual(order.count('finish'), 1)
        self.assertEqual(order[1:-1], ['wallet'] * (len(order) - 2))
        self.assertTrue(entry['wallets_up_to_date'])
        self.assertTrue(entry['in_app'])


class TestNotificationFromTheLoopThread(ElectrumTestCase):
    """The notification is posted from the event loop's thread; jnius finds the app's classes only on the main thread
    (ClassNotFoundException on the emulator, device run 1). A stand-in jnius whose autoclass fails off the main thread."""

    def setUp(self):
        super().setUp()
        channel_watch._java.clear()

    def tearDown(self):
        channel_watch._java.clear()
        super().tearDown()

    async def test_classes_looked_up_on_the_main_thread_serve_the_post(self):
        import sys
        import threading
        posted = []
        answers = [True, False]  # what java answers: shown, then not shown (the channel turned off, BR-146 R2)

        class JobService:
            @staticmethod
            def postPenaltyNotification(context, title, text):
                posted.append((context, title, text, threading.current_thread() is threading.main_thread()))
                return answers.pop(0)

        def autoclass(name):
            if threading.current_thread() is not threading.main_thread():
                raise Exception(f"ClassNotFoundException: {name}")
            return {'org.electrum.watch.ChannelWatchJobService': JobService,
                    'org.kivy.android.PythonService': SimpleNamespace(mService='the service')}[name]
        jnius = SimpleNamespace(autoclass=autoclass)
        with mock.patch.dict(os.environ, {'ANDROID_DATA': '/data'}), mock.patch.dict(sys.modules, {'jnius': jnius}):
            # without the lookup on the main thread: no notification, and no lookup off it
            self.assertFalse(await asyncio.to_thread(channel_watch.post_penalty_notification))
            self.assertEqual(posted, [])
            self.assertIs(threading.current_thread(), threading.main_thread())
            channel_watch.preload_java_classes()
            self.assertTrue(await asyncio.to_thread(channel_watch.post_penalty_notification))
            # java's «not shown» reaches the check as such (review B F4, R2.5): the breach then stays unmarked
            self.assertFalse(await asyncio.to_thread(channel_watch.post_penalty_notification))
        self.assertEqual(posted, [('the service', 'Platurum', channel_watch.notification_text(), False)] * 2)


class TestJavaContractLinter(ElectrumTestCase):
    """linter (rule 3: reads product files as text): the java classes, python and the manifest agree."""

    def read(self, *parts):
        with open(os.path.join(*parts), encoding='utf-8') as f:
            return f.read()

    def test_the_contract(self):
        job = self.read(JAVA_DIR, 'watch', 'ChannelWatchJobService.java')
        service = self.read(JAVA_DIR, 'watch', 'ChannelWatchService.java')
        gossip_job = self.read(JAVA_DIR, 'gossip', 'GossipSyncJobService.java')
        hook = self.read(ROOT, 'contrib', 'android', 'p4a_hook.py')
        self.assertIn('PYTHON_ARGUMENT = "channel_watch"', service)
        self.assertEqual(channel_watch.ANDROID_SERVICE_ARGUMENT, 'channel_watch')
        self.assertIn('PROCESS_NAME_SUFFIX = ":channelwatch"', service)
        self.assertIn('android:process=":channelwatch"', hook)
        self.assertIn('JOB_ID = 7615;', job)
        self.assertIn('JOB_ID = 7614;', gossip_job)
        self.assertIn('NOTIFICATION_ID = 3;', job)
        self.assertIn('.setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)', job)
        self.assertIn('builder.setPersisted(true);', job)
        self.assertNotIn('setRequiresCharging', job)
        self.assertNotIn('setRequiresBatteryNotLow', job)
        self.assertNotIn('getApkUpdateTime', job)  # it runs after an update too (plan v2 D4)
        # an unchanged pending job is left alone: scheduling it again would restart its interval
        schedule = job[job.index('public static boolean schedule('):job.index('public static void cancel(')]
        early = schedule.index('return true;')
        self.assertLess(early, schedule.index('scheduler.schedule('))
        self.assertIn('getPendingJob(JOB_ID)', schedule[:early])
        self.assertIn('postPenaltyNotification(Context context, String title, String text)', job)
        # BR-146 R2: a channel turned off is «not shown», checked before the post (the device measures the behaviour)
        post = job[job.index('postPenaltyNotification(Context context'):job.index('public boolean onStartJob(')]
        self.assertIn('channel.getImportance() == NotificationManager.IMPORTANCE_NONE', post)
        self.assertIn('nm.getNotificationChannel(packageName)', post)
        none = post.index('channel.getImportance() == NotificationManager.IMPORTANCE_NONE')
        self.assertLess(post.index('nm.getNotificationChannel(packageName)'), none)
        self.assertLess(none, post.index('return false;', none))
        self.assertLess(post.index('return false;', none), post.index('nm.notify('))
        # review A F3 / review B MB5: the channel whose importance is read is the one created and the one posted on -
        # the package name, the channel of the app's other notifications (qeapp.py _notify_android) - and the guard
        # reads what getNotificationChannel returned
        created = re.search(r'new NotificationChannel\(([^,()]+),', post)
        read = re.search(r'NotificationChannel (\w+) = nm\.getNotificationChannel\(([^()]+)\);', post)
        posted = re.search(r'new Notification\.Builder\(context, ([^()]+)\)', post)
        self.assertIsNotNone(created, 'new NotificationChannel(<id>, …)')
        self.assertIsNotNone(read, 'NotificationChannel <name> = nm.getNotificationChannel(<id>);')
        self.assertIsNotNone(posted, 'new Notification.Builder(context, <id>)')
        self.assertEqual([created.group(1), read.group(2), posted.group(1)], ['packageName'] * 3)
        name = read.group(1)
        self.assertIn(f'if ({name} != null && {name}.getImportance() == NotificationManager.IMPORTANCE_NONE) {{', post)
        # the python side looks the class up by this name (on the main thread, preload_java_classes)
        self.assertRegex(channel_watch.preload_java_classes.__code__.co_consts.__repr__(),
                         re.escape("'org.electrum.watch.ChannelWatchJobService'"))
        self.assertIn('package org.electrum.watch;', job)
        self.assertIn('public class ChannelWatchJobService extends JobService', job)
