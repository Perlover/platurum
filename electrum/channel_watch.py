# Copyright (C) 2026 The Electrum developers
# Distributed under the MIT software license, see the accompanying
# file LICENCE or http://www.opensource.org/licenses/mit-license.php
"""Platurum (BR-135): punishes a channel peer that publishes an old channel state while the app is not running.

The wallet file is encrypted with a password that only the user can give, so nothing can open the wallet in the
background. Instead, while a wallet is open, the app keeps a store of penalty transactions next to it, signed in
advance for every revoked state of the remote (StoreFiller). The store has no keys: each set of penalties is
encrypted with the txid of the old state it punishes, which nobody knows until the peer publishes that state.
The OS runs a check from time to time (see ChannelWatchJobService.java), also when the app is not running: it asks
an Electrum server what spent each funding output, and if that is a state the store knows, it broadcasts the penalties
(run, check). If the app is alive when the check is due, the app runs it (ChannelWatchManager).
"""
import asyncio
import copy
import json
import os
import shutil
import sqlite3
import struct
import time
from typing import TYPE_CHECKING, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .crypto import chacha20_poly1305_decrypt, chacha20_poly1305_encrypt, sha256
from .gossip_catch_up import GossipDbLock
from .i18n import _
from .logging import Logger, get_logger
from .sql_db import SqlDB, sql
from .util import EventListener, event_listener, get_asyncio_loop, trigger_callback

if TYPE_CHECKING:
    from .lnchannel import Channel
    from .lnworker import LNWallet
    from .network import Network
    from .simple_config import SimpleConfig


_logger = get_logger(__name__)

STORE_FILE_NAME = 'channel_watch.sqlite'
LOCK_FILE_NAME = 'channel_watch.lock'
# the directory of the background check's own network files (headers, certificates, recent servers): the app's are
# not touched by it, nor by the background process of the gossip, which may run at the same time
NETWORK_DIR_NAME = 'channel_watch'
HISTORY_FILE_NAME = 'channel_watch_history'
NUM_HISTORY_ENTRIES_KEEP = 50
STORE_VERSION = 1
BLOB_VERSION = 1

# the feerates the penalties get signed for, in sat/vbyte. Each is about 3 times the one before: a replacement must pay
# more than what it replaces, by at least the relay fee.
FEERATE_LEVELS = (1, 3, 10, 30, 100, 300, 1000)
# what we assume when the server gives no estimate, in sat/vbyte
FEERATE_NO_ESTIMATE = 30
# Fee targets, in blocks. Only the HTLC outputs of the old state are a race: the peer can spend them with an HTLC
# transaction. Its to_local output, and the outputs of its HTLC transactions, are locked for it by to_self_delay.
TARGET_FAST = 2
TARGET_SLOW = 25
# How many blocks may be left before the peer can take what we did not punish yet. The OS may run the check up to
# about 39 hours apart (an interval of 12 h, its flex of 3 h, and up to a day of delay once the app has not been used
# for a while), so each zone is wider than that.
REMAINING_STEP_UP = 504
REMAINING_TOP = 288

KIND_TO_LOCAL = 'to_local'
KIND_HTLC = 'htlc'
KIND_HTLC_2ND = 'htlc_2nd'
_KIND_CODES = {KIND_TO_LOCAL: 0, KIND_HTLC: 1, KIND_HTLC_2ND: 2}
_KIND_NAMES = {v: k for k, v in _KIND_CODES.items()}

# what ChannelWatchService.java passes to python, to tell that it should only run the check
ANDROID_SERVICE_ARGUMENT = 'channel_watch'
CMD_NAME = 'channel_watch'
# Python stops by itself before ChannelWatchJobService.java stops the job, which the OS stops after about ten minutes
DEFAULT_TIMEOUT = 4 * 60  # seconds
CONNECT_TIMEOUT = 60  # seconds
FEE_ESTIMATES_TIMEOUT = 10  # seconds


def store_path(config: 'SimpleConfig') -> str:
    return os.path.join(config.path, STORE_FILE_NAME)


def is_store_enabled(config: 'SimpleConfig') -> bool:
    value = config.LIGHTNING_CHANNEL_WATCH_STORE
    if value is None:
        return 'ANDROID_DATA' in os.environ
    return bool(value)


def wallet_key(lnworker: 'LNWallet') -> str:
    """Which wallet a channel of the store belongs to: the same after the wallet file got renamed."""
    return sha256(b'channel_watch' + lnworker.node_keypair.pubkey)[:16].hex()


# ---- the penalties of one old state, encrypted with its txid

def hint_for_txid(txid: str) -> bytes:
    return bytes.fromhex(txid)[:16]


def _key_for_txid(txid: str) -> bytes:
    return sha256(bytes.fromhex(txid))


def encode_penalties(to_self_delay: int, outputs: Sequence[Tuple[str, Mapping[int, bytes]]]) -> bytes:
    parts = [struct.pack('>BIH', BLOB_VERSION, to_self_delay, len(outputs))]
    for kind, levels in outputs:
        parts.append(struct.pack('>BB', _KIND_CODES[kind], len(levels)))
        for feerate, raw_tx in sorted(levels.items()):
            parts.append(struct.pack('>II', feerate, len(raw_tx)))
            parts.append(raw_tx)
    return b''.join(parts)


def decode_penalties(data: bytes) -> Tuple[int, List[Tuple[str, Dict[int, bytes]]]]:
    version, to_self_delay, num_outputs = struct.unpack_from('>BIH', data, 0)
    if version != BLOB_VERSION:
        raise ValueError(f"unknown version of the penalties: {version}")
    pos = struct.calcsize('>BIH')
    outputs = []
    for _i in range(num_outputs):
        kind_code, num_levels = struct.unpack_from('>BB', data, pos)
        pos += 2
        levels = {}
        for _j in range(num_levels):
            feerate, size = struct.unpack_from('>II', data, pos)
            pos += 8
            levels[feerate] = data[pos:pos + size]
            if len(levels[feerate]) != size:
                raise ValueError("truncated penalties")
            pos += size
        outputs.append((_KIND_NAMES[kind_code], levels))
    if pos != len(data):
        raise ValueError("trailing bytes after the penalties")
    return to_self_delay, outputs


def encrypt_penalties(
        ctx_txid: str, to_self_delay: int, outputs: Sequence[Tuple[str, Mapping[int, bytes]]],
) -> Tuple[bytes, bytes, bytes]:
    """Returns (hint, nonce, blob): the blob can only be read by whoever knows the txid of the old state."""
    hint = hint_for_txid(ctx_txid)
    nonce = os.urandom(12)
    blob = chacha20_poly1305_encrypt(
        key=_key_for_txid(ctx_txid), nonce=nonce, associated_data=hint,
        data=encode_penalties(to_self_delay, outputs))
    return hint, nonce, blob


def decrypt_penalties(
        ctx_txid: str, nonce: bytes, blob: bytes,
) -> Tuple[int, List[Tuple[str, Dict[int, bytes]]]]:
    data = chacha20_poly1305_decrypt(
        key=_key_for_txid(ctx_txid), nonce=nonce, associated_data=hint_for_txid(ctx_txid), data=blob)
    return decode_penalties(data)


def make_penalty_rows(chan: 'Channel', ctn: int, *, sweep_address: str) -> List[Tuple[bytes, bytes, bytes]]:
    """The rows of the store for the revoked state `ctn` of the remote: none if it has nothing we could take."""
    from .lnutil import LOCAL
    ctx_txid, outputs = chan.create_penalty_txs(ctn, FEERATE_LEVELS, sweep_address=sweep_address)
    if not outputs:
        return []
    # the delay in the peer's to_local is the one we require of it (penalty_presign.sweep_their_ctx_watchtower)
    return [encrypt_penalties(ctx_txid, chan.config[LOCAL].to_self_delay, outputs)]


# ---- the store

class StoreUnavailable(Exception):
    pass


class ChannelWatchStore(SqlDB):
    """The penalties of the channels of all wallets on the device. Written by the app (StoreFiller), read by the
    check, which writes only what it saw (breaches). Never dropped: a wallet that is not opened for a while would
    lose its penalties."""

    _instances = {}  # type: Dict[str, ChannelWatchStore]  # the store of the app, by path

    def __init__(self, asyncio_loop: asyncio.AbstractEventLoop, path: str):
        self.open_error = None  # type: Optional[str]
        super().__init__(asyncio_loop, path)

    @classmethod
    def for_config(cls, config: 'SimpleConfig') -> 'ChannelWatchStore':
        """The store of this process, created the first time: in the app, the fillers and the check share it."""
        path = store_path(config)
        store = cls._instances.get(path)
        if store is None:
            store = cls(get_asyncio_loop(), path)
            cls._instances[path] = store
        return store

    def create_database(self):
        previous = self.open_error
        try:
            self._open()
        except Exception as e:
            # (a sql thread that raises here would stop, and every request would wait forever)
            self.open_error = repr(e)
            # said at the first failure and when the cause changes, not again for the same one: while the store
            # cannot be opened, every request tries to open it again (_check_open) and the filler fails each pass
            # (BR-146 R1). Once opened, this is not called again: a later error comes from the request itself
            if self.open_error != previous:
                self.logger.warning(f"the store cannot be used: {self.open_error}")

    def _open(self):
        c = self.conn.cursor()
        version = c.execute("PRAGMA user_version").fetchone()[0]
        if version > STORE_VERSION:
            raise StoreUnavailable(f"the store is of a newer version: {version}")
        # (a channel between two wallets of the device is in it twice: each side punishes the other's old states)
        c.execute("""CREATE TABLE IF NOT EXISTS channels (
            funding_outpoint TEXT NOT NULL, wallet_key TEXT NOT NULL, funding_address TEXT NOT NULL,
            ctn_done INTEGER NOT NULL, PRIMARY KEY (funding_outpoint, wallet_key))""")
        c.execute("""CREATE TABLE IF NOT EXISTS penalties (
            hint BLOB PRIMARY KEY, funding_outpoint TEXT NOT NULL, wallet_key TEXT NOT NULL,
            nonce BLOB NOT NULL, blob BLOB NOT NULL)""")
        c.execute("CREATE INDEX IF NOT EXISTS penalties_by_channel ON penalties (funding_outpoint, wallet_key)")
        c.execute("""CREATE TABLE IF NOT EXISTS breaches (
            hint BLOB PRIMARY KEY, funding_outpoint TEXT NOT NULL, first_seen INTEGER NOT NULL)""")
        # the breaches the user was told about: a table of its own, not a column of `breaches`, so that a store of
        # this version written before it keeps every row, and an older app or check still reads the store
        c.execute("CREATE TABLE IF NOT EXISTS breaches_notified (hint BLOB PRIMARY KEY)")
        if version < STORE_VERSION:
            c.execute(f"PRAGMA user_version = {STORE_VERSION}")
        self.conn.commit()
        self.open_error = None

    def _check_open(self):
        if self.open_error is not None:
            self.create_database()  # a later attempt: the disk may have had no space
        if self.open_error is not None:
            raise StoreUnavailable(self.open_error)

    @sql
    def list_wallet_channels(self, wallet_key: str) -> Dict[str, int]:
        self._check_open()
        c = self.conn.execute("SELECT funding_outpoint, ctn_done FROM channels WHERE wallet_key=?", (wallet_key,))
        return {r[0]: r[1] for r in c.fetchall()}

    @sql
    def add_channel(self, funding_outpoint: str, wallet_key: str, funding_address: str) -> bool:
        """Returns whether the channel is new to the store."""
        self._check_open()
        try:
            c = self.conn.execute(
                "INSERT OR IGNORE INTO channels (funding_outpoint, wallet_key, funding_address, ctn_done) "
                "VALUES (?,?,?,-1)", (funding_outpoint, wallet_key, funding_address))
            self.conn.commit()
        except BaseException:
            self.conn.rollback()  # (else the next request of the SQL thread runs on in this transaction, BR-153)
            raise
        return c.rowcount == 1

    @sql
    def write_ctn(
            self, funding_outpoint: str, wallet_key: str, ctn: int, rows: Sequence[Tuple[bytes, bytes, bytes]],
    ) -> bool:
        """Stores the penalties of the state `ctn` and marks it done, in one transaction. Returns False, writing
        nothing, if the state before it is not done (another copy of the wallet got further, or the channel is gone)."""
        self._check_open()
        try:
            r = self.conn.execute(
                "SELECT ctn_done FROM channels WHERE funding_outpoint=? AND wallet_key=?",
                (funding_outpoint, wallet_key)).fetchone()
            if r is None or r[0] != ctn - 1:
                return False
            for hint, nonce, blob in rows:
                self.conn.execute(
                    "INSERT OR REPLACE INTO penalties (hint, funding_outpoint, wallet_key, nonce, blob) "
                    "VALUES (?,?,?,?,?)", (hint, funding_outpoint, wallet_key, nonce, blob))
            self.conn.execute(
                "UPDATE channels SET ctn_done=? WHERE funding_outpoint=? AND wallet_key=?",
                (ctn, funding_outpoint, wallet_key))
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
        return True

    @sql
    def remove_channel(self, funding_outpoint: str, wallet_key: str) -> None:
        """All of it or nothing: a removal that fails (a damaged page under the channel's rows) deletes nothing and
        leaves no transaction open - else the next request of the SQL thread runs inside it (on a damaged page the
        write of another channel then fails as well), and the thread's last commit fails, so the store never stops
        (BR-153)."""
        self._check_open()
        try:
            for table in ('breaches', 'breaches_notified'):
                self.conn.execute(
                    f"DELETE FROM {table} WHERE hint IN "
                    "(SELECT hint FROM penalties WHERE funding_outpoint=? AND wallet_key=?)",
                    (funding_outpoint, wallet_key))
            self.conn.execute(
                "DELETE FROM penalties WHERE funding_outpoint=? AND wallet_key=?", (funding_outpoint, wallet_key))
            self.conn.execute(
                "DELETE FROM channels WHERE funding_outpoint=? AND wallet_key=?", (funding_outpoint, wallet_key))
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    @sql
    def list_channels(self) -> List[Tuple[str, str]]:
        """(funding outpoint, funding address) of each channel watched, once even if two wallets have it."""
        self._check_open()
        c = self.conn.execute(
            "SELECT DISTINCT funding_outpoint, funding_address FROM channels ORDER BY funding_outpoint")
        return [(r[0], r[1]) for r in c.fetchall()]

    @sql
    def get_penalty(self, hint: bytes) -> Optional[Tuple[str, bytes, bytes]]:
        self._check_open()
        r = self.conn.execute(
            "SELECT funding_outpoint, nonce, blob FROM penalties WHERE hint=?", (hint,)).fetchone()
        return (r[0], r[1], r[2]) if r else None

    @sql
    def count_penalties(self, wallet_key: Optional[str] = None) -> int:
        self._check_open()
        if wallet_key is None:
            return self.conn.execute("SELECT count(*) FROM penalties").fetchone()[0]
        return self.conn.execute(
            "SELECT count(*) FROM penalties WHERE wallet_key=?", (wallet_key,)).fetchone()[0]

    @sql
    def add_breach(self, hint: bytes, funding_outpoint: str, first_seen: int) -> bool:
        """Returns whether the breach is new. A write that fails leaves no transaction open: in the app the fillers share
        this SQL thread, and in the background process the thread's last commit would fail, so the store never stops
        (BR-154)."""
        self._check_open()
        try:
            c = self.conn.execute(
                "INSERT OR IGNORE INTO breaches (hint, funding_outpoint, first_seen) VALUES (?,?,?)",
                (hint, funding_outpoint, first_seen))
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
        return c.rowcount == 1

    @sql
    def is_breach_notified(self, hint: bytes) -> bool:
        self._check_open()
        return self.conn.execute("SELECT 1 FROM breaches_notified WHERE hint=?", (hint,)).fetchone() is not None

    @sql
    def mark_breaches_notified(self, hints: Sequence[bytes]) -> None:
        """Only once the notification was posted: until then, every check tries again. All of them or none: a write that
        fails marks none and leaves no transaction open (as add_breach, BR-154)."""
        self._check_open()
        try:
            for hint in hints:
                self.conn.execute("INSERT OR IGNORE INTO breaches_notified (hint) VALUES (?)", (hint,))
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise


def count_watched_channels(config: 'SimpleConfig') -> Optional[int]:
    """How many channels the store watches, read directly: 0 without a store, None if it cannot be read."""
    path = store_path(config)
    if not os.path.exists(path):
        return 0
    try:
        conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version > STORE_VERSION:
                _logger.warning(f"the store is of a newer version: {version}")
                return None
            if version == 0:
                return 0  # created, not filled yet
            return conn.execute("SELECT count(DISTINCT funding_outpoint) FROM channels").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as e:
        _logger.warning(f"could not read the store: {e!r}")
        return None


# ---- the app's side: keeping the store up to date

class StoreFiller(Logger, EventListener):
    """Writes the penalties of the channels of one open wallet into the store: of every state the remote revoked,
    from the first (ctn 0) on, so also those of channels opened before this version. Woken up when a channel
    changes, which is when a revocation was received and the wallet saved (LNWallet.save_channel)."""

    RETRY_INTERVAL = 60  # seconds, after a pass that failed

    def __init__(self, lnworker: 'LNWallet', store: ChannelWatchStore):
        self.lnworker = lnworker
        Logger.__init__(self)
        self.store = store
        self.wallet_key = wallet_key(lnworker)
        self._wake = asyncio.Event()
        self.num_ctns_written = 0
        self.num_passes = 0

    def diagnostic_name(self):
        return self.lnworker.diagnostic_name()

    def wake_up(self) -> None:
        self._wake.set()

    @event_listener
    def on_event_channel(self, wallet, chan) -> None:
        if wallet is self.lnworker.wallet:
            self.wake_up()

    @event_listener
    def on_event_channels_updated(self, wallet) -> None:
        if wallet is self.lnworker.wallet:
            self.wake_up()

    async def run(self) -> None:
        self.register_callbacks()
        try:
            while True:
                self._wake.clear()
                try:
                    await self.reconcile()
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    # e.g. a full disk or a broken file: what is not written gets written by a later pass
                    self.logger.warning(f"could not update the store of the background check: {e!r}")
                    try:
                        await asyncio.wait_for(self._wake.wait(), self.RETRY_INTERVAL)
                    except asyncio.TimeoutError:
                        pass
                    continue
                await self._wake.wait()
        finally:
            self.unregister_callbacks()

    async def reconcile(self) -> None:
        from .lnchannel import ChannelState
        self.num_passes += 1
        store = self.store
        stored = await store.list_wallet_channels(self.wallet_key)
        channels = {}  # type: Dict[str, Channel]
        changed = False
        errors = []  # each said in a line of its own
        store_errors = []  # said by the running filler only, in the one line of the pass (BR-146 R1)
        for chan in list(self.lnworker.channels.values()):
            # a store error of one channel here does not keep the others from being written either: a damaged page
            # under the rows of a swept channel fails its removal in every pass (BR-153) - nor an error of the channel
            # itself, as in the loop of the writes below
            try:
                if chan.is_backup():
                    continue
                outpoint = chan.funding_outpoint.to_str()
                if chan.get_state() == ChannelState.REDEEMED:
                    # all its money is swept: the peer cannot cheat any more
                    if outpoint in stored:
                        try:
                            await store.remove_channel(outpoint, self.wallet_key)
                        except (StoreUnavailable, sqlite3.Error) as e:
                            store_errors.append(e)  # nothing of it removed; a later pass removes it
                            continue
                        changed = True
                    continue
                if outpoint not in stored:
                    try:
                        await store.add_channel(outpoint, self.wallet_key, chan.get_funding_address())
                    except (StoreUnavailable, sqlite3.Error) as e:
                        store_errors.append(e)  # not in the store: nothing of it is written; a later pass adds it
                        continue
                    stored[outpoint] = -1
                    changed = True
                channels[outpoint] = chan
            except Exception as e:
                # nothing of it is written in this pass; a later pass tries it again
                self.logger.warning(f"could not write the old states of a channel: {e!r}")
                errors.append(e)
        if changed:
            trigger_callback('channel_watch_channels')
        for outpoint, chan in channels.items():
            # one channel that fails does not keep the others from being written - an error of the store neither:
            # it can hit some writes only (a full disk fails a big write and lets a smaller one in; a damaged page
            # fails the writes that touch it), BR-146 review A F1
            try:
                await self._write_channel(outpoint, chan, stored[outpoint])
            except (StoreUnavailable, sqlite3.Error) as e:
                store_errors.append(e)
            except Exception as e:
                self.logger.warning(f"could not write the old states of a channel: {e!r}")
                errors.append(e)
        if store_errors or errors:
            # the running filler says it and tries again after RETRY_INTERVAL; an error of the store first, as it has
            # no line of its own
            raise (store_errors + errors)[0]

    async def _write_channel(self, outpoint: str, chan: 'Channel', ctn_done: int) -> None:
        from .lnutil import REMOTE
        store = self.store
        last_revoked = chan.get_oldest_unrevoked_ctn(REMOTE) - 1
        if ctn_done >= last_revoked:
            return
        sweep_address = chan.get_sweep_address()
        t0, cpu, num = time.monotonic(), 0.0, 0
        for ctn in range(ctn_done + 1, last_revoked + 1):
            t_ctn = time.monotonic()
            rows = make_penalty_rows(chan, ctn, sweep_address=sweep_address)
            cpu += time.monotonic() - t_ctn  # the time the event loop is held for this state
            if not await store.write_ctn(outpoint, self.wallet_key, ctn, rows):
                break
            num += 1
            self.num_ctns_written += 1
            await asyncio.sleep(0)  # the payments go on meanwhile
        if num:
            self.logger.info(
                f"store: {num} old states of a channel written in {time.monotonic() - t0:.1f} s, "
                f"{1000 * cpu / num:.1f} ms each on the event loop; {len(chan.hm.all_htlcs_ever())} HTLCs in its "
                f"history; store file {os.path.getsize(store.path)} bytes")

    async def forget_channel(self, funding_outpoint: str) -> None:
        """For a channel removed from the wallet."""
        try:
            await self.store.remove_channel(funding_outpoint, self.wallet_key)
        except Exception as e:
            self.logger.warning(f"could not remove a channel from the store of the background check: {e!r}")
            return
        trigger_callback('channel_watch_channels')


# ---- the check

def choose_feerate(
        kind: str, levels: Sequence[int], estimates: Mapping[int, Optional[float]], remaining: int,
) -> int:
    """The level to broadcast now, out of the `levels` signed for one output (ascending).
    `estimates`: sat/vbyte by target in blocks, as the server tells. `remaining`: blocks until the peer can take it."""
    levels = sorted(levels)
    top = levels[-1]
    target = TARGET_FAST if kind == KIND_HTLC else TARGET_SLOW
    estimate = estimates.get(target)
    needed = estimate if estimate is not None else FEERATE_NO_ESTIMATE
    at_least = [level for level in levels if level >= needed]
    if not at_least or remaining <= REMAINING_TOP:
        return top
    base = at_least[0]
    if remaining <= REMAINING_STEP_UP:
        return levels[min(levels.index(base) + 1, len(levels) - 1)]
    return base


def fee_estimates_of(network: 'Network') -> Dict[int, Optional[float]]:
    """sat/vbyte by target, as the server reported it (the data of FeeTimeEstimates is in sat/kbyte)."""
    out = {}
    for target in (TARGET_FAST, TARGET_SLOW):
        fee = network.fee_estimates.data.get(target)
        out[target] = fee / 1000 if fee is not None and fee > 0 else None
    return out


async def check(
        network: 'Network', store: ChannelWatchStore, *,
        notify: Optional[Callable[[], bool]] = None, now: Callable[[], float] = time.time,
) -> dict:
    """Looks at what spent the funding output of each channel of the store; broadcasts the penalties if it is an old
    state. Returns numbers of the run (no amounts, no txids of others); with `store_errors` and `store_error` (the
    first) if the store failed in it - which never keeps the penalties of a breach found from being broadcast, nor the
    other channels from being checked, nor the user from being told (BR-154)."""
    from .bitcoin import address_to_scripthash
    from .transaction import Transaction
    channels = await store.list_channels()  # (without it there is nothing to check: the run fails)
    estimates = fee_estimates_of(network)
    tip = network.get_server_height()
    num_checked = num_broadcast = num_calls = num_new_breaches = 0
    to_notify = []  # type: List[bytes]  # the breaches of this run the user was not told about yet
    store_errors = []  # said in one line of the run (as BR-146 R1), and kept in its numbers
    for outpoint, address in channels:
        try:
            history = await network.get_history_for_scripthash(address_to_scripthash(address))
        except Exception as e:
            _logger.info(f"could not get the history of a channel: {e!r}")
            continue
        num_checked += 1
        funding_txid = outpoint.split(':')[0]
        for item in history:
            txid, height = item['tx_hash'], item['height']
            if txid == funding_txid:
                continue
            hint = hint_for_txid(txid)
            try:
                row = await store.get_penalty(hint)
            except (StoreUnavailable, sqlite3.Error) as e:
                # e.g. a damaged page under the rows of a swept channel (BR-153): its penalties are that row
                store_errors.append(e)
                continue
            if row is None or row[0] != outpoint:
                continue  # not an old state: a cooperative close, the latest state, our own close
            try:
                to_self_delay, outputs = decrypt_penalties(txid, row[1], row[2])
            except Exception as e:
                _logger.warning(f"penalties that cannot be read: {e!r}")
                continue
            # the server's tip: our own headers may lag behind it (E1 of the plan's second check)
            confirmations = tip - height + 1 if height > 0 and tip >= height else 0
            remaining = to_self_delay - confirmations
            _logger.warning(f"a channel peer published an old state. blocks left: {remaining}")
            # the penalties first, what the store keeps of the breach after them: a store that cannot record it (a full
            # disk) does not withhold them
            for kind, levels in outputs:
                feerate = choose_feerate(kind, list(levels), estimates, remaining)
                tx = Transaction(levels[feerate].hex())
                num_calls += 1
                try:
                    await network.broadcast_transaction(tx)
                except Exception as e:
                    # e.g. an HTLC transaction of the peer that is not there (yet), or a level that got mined
                    _logger.info(f"penalty {kind} at {feerate} sat/vB not accepted: {tx.txid()}: {e!r}")
                    continue
                num_broadcast += 1
                _logger.info(f"penalty {kind} at {feerate} sat/vB broadcast: {tx.txid()}")
            try:
                if await store.add_breach(hint, outpoint, int(now())):
                    num_new_breaches += 1
            except (StoreUnavailable, sqlite3.Error) as e:
                store_errors.append(e)  # not recorded: the next run finds it again, as new
            try:
                notified = await store.is_breach_notified(hint)
            except (StoreUnavailable, sqlite3.Error) as e:
                store_errors.append(e)
                notified = False  # told once more rather than never
            if not notified:
                to_notify.append(hint)
    _logger.info(f"channels checked: {num_checked} channels, {num_broadcast} penalties broadcast")
    if to_notify and notify is not None:
        # marked only once posted (as BR-78, qeapp.py): notifications off, a failed post or a process killed before
        # it got posted leave the breach to the next run
        posted = False
        try:
            posted = bool(notify())
        except Exception as e:
            _logger.warning(f"could not notify about the breach: {e!r}")
        if posted:
            try:
                await store.mark_breaches_notified(to_notify)
            except (StoreUnavailable, sqlite3.Error) as e:
                store_errors.append(e)  # none marked: the next run tells it again
    result = {'channels': num_checked, 'penalties': num_broadcast, 'broadcast_calls': num_calls,
              'new_breaches': num_new_breaches}
    if num_checked < len(channels):
        # Platurum (BR-395, track watch-reminder plan v2 D6): a channel whose history could not be read was not watched
        # by this run, which then asks for a retry (is_failed_run). Absent when every channel was looked at
        result['channels_unchecked'] = len(channels) - num_checked
    if store_errors:
        # the background process logs to logcat only: the numbers of the run, kept in its history, say it too
        _logger.warning(f"store errors in this check: {len(store_errors)}, the first: {store_errors[0]!r}")
        result['store_errors'] = len(store_errors)
        result['store_error'] = repr(store_errors[0])
    return result


def notification_text() -> str:
    return _("A channel peer tried to cheat by publishing an old channel state. Open the wallet so it can claim the "
             "channel's funds.")


# ---- Platurum (BR-391, BR-395, track watch-reminder plan v2): the reminder to open the app, and the retry marker
#
# Three small files in the ROOT of the user directory (config.electrum_path_root(), on Android getFilesDir()/data): the
# one directory the app, the background process and the java job service agree on, whatever the chain (plan v2 D2).
# Not in the store, whose schema stays as it is. An older version ignores them.

LAST_OPEN_FILE_NAME = 'channel_watch_last_open'  # when the person last had the app in front; written by the app only
REMINDER_FILE_NAME = 'channel_watch_reminder'  # {"first_seen": int, "reminded": int}; written by the check only
RETRY_FILE_NAME = 'channel_watch_retry'  # a check started and did not end well: the job service asks for a retry
REMINDER_PERIOD = 7 * 24 * 60 * 60  # seconds: the owner's word (BR-391, 08.12 ~02:48)
NO_CHECK_REMINDER_PERIOD = 24 * 60 * 60  # seconds: while no check is made at all (BR-694, maybe_remind_of_no_check)


def root_file_path(config: 'SimpleConfig', name: str) -> str:
    return os.path.join(config.electrum_path_root(), name)


def _write_file(path: str, text: str) -> None:
    tmp_path = path + '.tmp'
    with open(tmp_path, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp_path, path)


def _read_last_open(config: 'SimpleConfig') -> Optional[int]:
    try:
        with open(root_file_path(config, LAST_OPEN_FILE_NAME), encoding='utf-8') as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def note_in_front(config: 'SimpleConfig', now: Optional[float] = None) -> None:
    """To be called by the app when its window comes to the front: a human use (a job never brings it there).
    Never raises."""
    try:
        _write_file(root_file_path(config, LAST_OPEN_FILE_NAME), str(int(time.time() if now is None else now)))
    except Exception as e:
        _logger.warning(f"could not record that the app is in front: {e!r}")


def _read_reminder_state(config: 'SimpleConfig') -> dict:
    try:
        with open(root_file_path(config, REMINDER_FILE_NAME), encoding='utf-8') as f:
            state = json.loads(f.read())
    except (OSError, ValueError):
        return {}
    if not isinstance(state, dict):
        return {}
    return {k: v for k, v in state.items() if k in ('first_seen', 'reminded') and type(v) is int}


def reminder_decision(
        *, now: int, num_channels: Optional[int], last_open: Optional[int], first_seen: Optional[int],
        reminded: Optional[int],
) -> Tuple[bool, Optional[int]]:
    """Whether the reminder is due now, and the `first_seen` to record (None: keep the recorded one). The count runs
    from the last time the person had the app in front - or, without that record, from the first check that found
    none -, one reminder per REMINDER_PERIOD of that count, the first after one whole period (plan v2 D3). A recorded
    time later than the clock is not trusted (E5, N1): `last_open` and `reminded` are then ignored, and `first_seen`
    is recorded again as now - once."""
    if not num_channels:
        return False, None
    if last_open is not None and last_open > now:
        last_open = None
    if reminded is not None and reminded > now:
        reminded = None
    new_first_seen = None
    if last_open is not None:
        base = last_open
    else:
        if first_seen is None or first_seen > now:
            first_seen = new_first_seen = now
        base = first_seen
    k = (now - base) // REMINDER_PERIOD
    if k < 1:
        return False, new_first_seen
    k_reminded = (reminded - base) // REMINDER_PERIOD if reminded is not None and reminded >= base else 0
    return k > k_reminded, new_first_seen


def reminder_text() -> str:
    return _("Open Platurum from time to time: Android may pause apps that are not opened for a long time, and then "
             "Platurum cannot protect your channels while it is closed.")


def reminder_channel_name() -> str:
    """The name of the reminder's own notification channel, in the system's settings of the app's notifications (a
    person who turns it off keeps the notification of a breach: review A F3 of track watch-reminder)."""
    return _("Reminders to open Platurum")


def maybe_remind(config: 'SimpleConfig', *, now: float, post: Callable[[], bool]) -> bool:
    """Posts the reminder to open the app if it is due (reminder_decision). Returns whether it got posted; recorded
    only then (notifications off: the next check tries again). May raise: the callers fence it from the check."""
    now = int(now)
    state = _read_reminder_state(config)
    due, new_first_seen = reminder_decision(
        now=now, num_channels=count_watched_channels(config), last_open=_read_last_open(config),
        first_seen=state.get('first_seen'), reminded=state.get('reminded'))
    if new_first_seen is not None:
        state['first_seen'] = new_first_seen
        _write_file(root_file_path(config, REMINDER_FILE_NAME), json.dumps(state, sort_keys=True))
    if not due:
        return False
    return _post_reminder(config, state, now=now, post=post)


def maybe_remind_of_no_check(config: 'SimpleConfig', *, now: float, post: Callable[[], bool]) -> bool:
    """Platurum (BR-694): the same reminder from a run that makes no check, and will make none until the person opens the
    app: at once, and again after each NO_CHECK_REMINDER_PERIOD without a reminder. A week without a check may be the
    whole time there is to answer a breach. To be called after maybe_remind: it shares the record `reminded`, which
    counts there only by the week it falls in, and that week's reminder was then posted already. May raise, too."""
    now = int(now)
    if not count_watched_channels(config):
        return False
    state = _read_reminder_state(config)
    reminded = state.get('reminded')
    if reminded is not None and 0 <= now - reminded < NO_CHECK_REMINDER_PERIOD:  # (later than the clock: not trusted)
        return False
    return _post_reminder(config, state, now=now, post=post)


def maybe_remind_of_no_check_in_app(config: 'SimpleConfig', *, now: float, post: Callable[[], bool]) -> bool:
    """Platurum (BR-701): maybe_remind_of_no_check while the app is alive, away from the question about the server: not
    before a whole NO_CHECK_REMINDER_PERIOD without the person having it in front, or the notification would pop up over
    the open question. A recorded time later than the clock is not trusted, as in reminder_decision. May raise, too."""
    last_open = _read_last_open(config)
    if last_open is not None and 0 <= int(now) - last_open < NO_CHECK_REMINDER_PERIOD:
        return False
    return maybe_remind_of_no_check(config, now=now, post=post)


def _post_reminder(config: 'SimpleConfig', state: dict, *, now: int, post: Callable[[], bool]) -> bool:
    posted = bool(post())
    _logger.info(f"reminder to open the app posted: {posted}")
    if posted:
        state['reminded'] = now
        _write_file(root_file_path(config, REMINDER_FILE_NAME), json.dumps(state, sort_keys=True))
    return posted


def _fenced_reminder(config: 'SimpleConfig', post: Callable[[], bool], *,
                     rule: Callable[..., bool] = maybe_remind) -> None:
    """The reminder, never in the way of the check: its failure is only logged (plan v2 D4, E2)."""
    try:
        rule(config, now=time.time(), post=post)
    except Exception as e:
        _logger.warning(f"the reminder to open the app failed: {e!r}")


def _is_unchecked_only(entry: Optional[dict]) -> bool:
    return bool(entry) and 'error' not in entry and bool(entry.get('channels_unchecked'))


def is_failed_run(entry: dict, previous: Optional[dict]) -> bool:
    """Whether a run asks for a retry (plan v2 D6): an error; or channels it could not look at, unless the run before
    it failed only that way too - a channel that always fails then waits for the period (E9)."""
    if 'error' in entry:
        return True
    if entry.get('channels_unchecked'):
        return not _is_unchecked_only(previous)
    return False


def _last_history_entry(config: 'SimpleConfig') -> Optional[dict]:
    history = read_history(config)
    return history[-1] if history else None


def set_retry_marker(config: 'SimpleConfig') -> None:
    try:
        _write_file(root_file_path(config, RETRY_FILE_NAME), 'retry\n')
    except Exception as e:
        _logger.warning(f"could not write the retry marker: {e!r}")


def clear_retry_marker(config: 'SimpleConfig') -> None:
    """(the java side may have deleted it first)"""
    try:
        os.remove(root_file_path(config, RETRY_FILE_NAME))
    except FileNotFoundError:
        pass
    except Exception as e:
        _logger.warning(f"could not remove the retry marker: {e!r}")


_java = {}  # the java classes and objects the notification needs, looked up on the main thread


def preload_java_classes() -> None:
    """To be called on the main thread. jnius finds the app's own classes only from there: from the event loop's thread,
    which posts the notification, the lookup fails (ClassNotFoundException, measured on the emulator)."""
    if 'ANDROID_DATA' not in os.environ:
        return
    from jnius import autoclass
    _java['job_service'] = autoclass('org.electrum.watch.ChannelWatchJobService')
    try:
        _java['service'] = autoclass('org.kivy.android.PythonService').mService  # None in the app's own process
    except Exception as e:
        _logger.info(f"no python service: {e!r}")


def post_penalty_notification(context=None) -> bool:
    """Shows the notification of a breach (Android). `context`: the activity in the app, else the service."""
    if 'ANDROID_DATA' not in os.environ:
        _logger.info("no notification: not on Android")
        return False
    if context is None:
        context = _java.get('service')
    job_service = _java.get('job_service')
    if job_service is None or context is None:
        _logger.warning("no notification: the java classes were not looked up on the main thread")
        return False
    posted = bool(job_service.postPenaltyNotification(context, 'Platurum', notification_text()))
    _logger.info(f"notification of the breach posted: {posted}")
    return posted


def post_reminder_notification(context=None) -> bool:
    """Shows the reminder to open the app (Android). `context`: the activity in the app, else the service."""
    if 'ANDROID_DATA' not in os.environ:
        _logger.info("no reminder: not on Android")
        return False
    if context is None:
        context = _java.get('service')
    job_service = _java.get('job_service')
    if job_service is None or context is None:
        _logger.warning("no reminder: the java classes were not looked up on the main thread")
        return False
    return bool(job_service.postReminderNotification(context, reminder_channel_name(), 'Platurum', reminder_text()))


async def wait_until_connected(network: 'Network', *, timeout: Optional[float] = None) -> bool:
    deadline = time.monotonic() + (CONNECT_TIMEOUT if timeout is None else timeout)
    while not (network.is_connected() and network.get_server_height() > 0):
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(0.5)
    return True


async def wait_for_fee_estimates(network: 'Network', *, timeout: Optional[float] = None) -> None:
    deadline = time.monotonic() + (FEE_ESTIMATES_TIMEOUT if timeout is None else timeout)
    while not network.fee_estimates.has_data() and time.monotonic() < deadline:
        await asyncio.sleep(0.5)


# ---- the background process

class ChannelWatchLock(GossipDbLock):
    """Held by the background check for all its run, and by the app for all its life: they never run together."""

    def __init__(self, config: 'SimpleConfig'):
        super().__init__(config)
        self.path = os.path.join(config.path, LOCK_FILE_NAME)


def _history_path(config: 'SimpleConfig') -> str:
    return os.path.join(config.path, HISTORY_FILE_NAME)


def read_history(config: 'SimpleConfig') -> List[dict]:
    entries = []
    try:
        with open(_history_path(config), encoding='utf-8') as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and isinstance(entry.get('started'), int):
                    entries.append(entry)
    except OSError:
        pass
    return entries


def save_history_entry(config: 'SimpleConfig', entry: dict) -> None:
    entries = [e for e in read_history(config) if e['started'] != entry['started']] + [entry]
    entries = entries[-NUM_HISTORY_ENTRIES_KEEP:]
    path = _history_path(config)
    tmp_path = path + '.tmp'
    with open(tmp_path, 'w', encoding='utf-8') as f:
        for e in entries:
            f.write(json.dumps(e, sort_keys=True) + '\n')
    os.replace(tmp_path, path)


def set_config_options_for_android_service(config_options: dict) -> bool:
    """If the OS started us as the background check (ChannelWatchService.java), sets the options for that."""
    if os.environ.get('PYTHON_SERVICE_ARGUMENT') != ANDROID_SERVICE_ARGUMENT:
        return False
    from .simple_config import SimpleConfig
    config_options['cmd'] = CMD_NAME
    # the config file belongs to the app
    config_options[SimpleConfig.CONFIG_FORGET_CHANGES.key()] = True
    return True


def make_network_config(config: 'SimpleConfig') -> 'SimpleConfig':
    """The config of the check's network: the user's settings as they are (server, auto_connect or a pinned server,
    proxy), read in memory, and its own directory for the files the network writes. Nothing is forced on top of them:
    with auto_connect, forcing oneserver would make the Network reset the server to localhost:1:s
    (network.py _init_parameters_from_config; coordinator's decision of 23.11, option A)."""
    from .simple_config import SimpleConfig
    options = {k: v for k, v in config.cmdline_options.items() if k not in ('electrum_path', 'cmd')}
    options['electrum_path'] = os.path.join(config.path, NETWORK_DIR_NAME)
    options[SimpleConfig.CONFIG_FORGET_CHANGES.key()] = True
    user_config = copy.deepcopy(config.user_config)
    return SimpleConfig(options, read_user_config_function=lambda _path: copy.deepcopy(user_config))


def copy_pinned_certificates(config: 'SimpleConfig', network_config: 'SimpleConfig') -> int:
    """The app pinned the certificates of self-signed servers when it first connected to them: so does the check."""
    src = os.path.join(config.path, 'certs')
    dst = os.path.join(network_config.path, 'certs')
    if not os.path.isdir(src):
        return 0
    os.makedirs(dst, exist_ok=True)
    num = 0
    for name in os.listdir(src):
        path = os.path.join(src, name)
        if os.path.isfile(path):
            shutil.copyfile(path, os.path.join(dst, name))
            num += 1
    return num


def _set_language(config: 'SimpleConfig') -> None:
    from .i18n import set_language
    lang = config.LOCALIZATION_LANGUAGE
    if not lang:
        try:
            from .gui.default_lang import get_default_language
            lang = get_default_language(gui_name='qml')
        except Exception as e:
            _logger.info(f"no default language: {e!r}")
    set_language(lang)


async def _check_in_background(network: 'Network', store: ChannelWatchStore, *, timeout: float) -> dict:
    async def go():
        network.start()
        if not await wait_until_connected(network):
            raise Exception("no server could be reached")
        await wait_for_fee_estimates(network)
        return await check(network, store, notify=post_penalty_notification)
    try:
        return await asyncio.wait_for(go(), timeout)
    finally:
        try:
            await network.stop(full_shutdown=True)
        finally:
            store.stop()
            await store.stopped_event.wait()


def run(config: 'SimpleConfig', *, timeout: Optional[float] = None) -> dict:
    """Runs the check once and records the outcome. To be called with the event loop running, in a process that
    does nothing else. Opens no wallet."""
    from .network import Network
    timeout = DEFAULT_TIMEOUT if timeout is None else timeout
    lock = ChannelWatchLock(config)
    if not lock.acquire():
        _logger.info("the app is running. nothing to do")
        return {}
    entry = {'started': int(time.time())}
    try:
        if not os.path.exists(store_path(config)):
            _logger.info("no store: no channel to check")
            _logger.info("channels checked: 0 channels, 0 penalties broadcast")
            return {}
        _set_language(config)
        try:
            preload_java_classes()  # (run() is called on the main thread)
        except Exception as e:
            _logger.warning(f"could not look up the java classes: {e!r}")
        # Platurum (BR-391, plan v2 D4): after the language and the java classes, before the network; fenced
        _fenced_reminder(config, post_reminder_notification)
        if not config.cv.NETWORK_AUTO_CONNECT.is_set():
            # Platurum (BR-694): the app asks for the server and the proxy before it connects (main.qml): so do we. Here:
            # the reminder needs no network, and no retry is asked for (a retry would find the same)
            _logger.info("the server and the proxy are not chosen yet: no check")
            _fenced_reminder(config, post_reminder_notification, rule=maybe_remind_of_no_check)
            _logger.info("channels checked: 0 channels, 0 penalties broadcast")
            return {}
        previous = _last_history_entry(config)  # (read before this run's own entry: plan v2 D6, E9)
        save_history_entry(config, entry)
        # Platurum (BR-395, plan v2 D6): left by a check that dies half-way too; the job service then asks for a retry
        set_retry_marker(config)
        t0 = time.monotonic()
        try:
            network_config = make_network_config(config)
            copy_pinned_certificates(config, network_config)
            network = Network(network_config)
            store = ChannelWatchStore(get_asyncio_loop(), store_path(config))
            entry.update(Network.run_from_another_thread(
                _check_in_background(network, store, timeout=timeout), timeout=timeout + 30))
        except BaseException as e:
            _logger.exception("the check failed")
            _logger.info("channels checked: 0 channels, 0 penalties broadcast")
            entry['error'] = repr(e)
        if not is_failed_run(entry, previous):
            clear_retry_marker(config)
        entry['seconds'] = round(time.monotonic() - t0)
        entry['finished'] = int(time.time())
        save_history_entry(config, entry)
        _logger.info(f"done: {json.dumps(entry, sort_keys=True)}")
        return entry
    finally:
        lock.release()


# ---- the app's side on Android: the schedule, and the check when the app is alive

def was_any_terms_of_use_accepted(config: 'SimpleConfig') -> bool:
    """Platurum (BR-248): whether the person ever accepted a version of the terms of use. When it cannot be told: no."""
    try:
        return config.TERMS_OF_USE_ACCEPTED > 0
    except Exception as e:
        _logger.warning(f"could not tell whether the terms of use were accepted: {e!r}")
        return False


class ChannelWatchManager(EventListener):
    """`job_service` is the java class ChannelWatchJobService, which has the details."""

    LOCK_TIMEOUT = 10  # seconds
    MIN_INTERVAL = 15  # minutes
    POLL_INTERVAL = 5  # seconds
    WALLETS_SYNC_TIMEOUT = 120  # seconds
    NUM_HISTORY_ENTRIES_TO_LOG = 30

    _android_app_instance = None  # type: Optional[ChannelWatchManager]

    def __init__(self, config: 'SimpleConfig', *, job_service, context,
                 post_notification: Optional[Callable[[], bool]] = None,
                 post_reminder: Optional[Callable[[], bool]] = None):
        self.config = config
        self.job_service = job_service
        self.context = context
        self.post_notification = post_notification
        self.post_reminder = post_reminder
        self.lock = ChannelWatchLock(config)
        self.is_started = False
        self.get_wallets = lambda: []  # type: Callable[[], Sequence]  # the loaded wallets; set by the GUI
        self._job_seen = False
        self._job_task = None  # type: Optional[asyncio.Task]
        self.register_callbacks()

    @classmethod
    def for_android_app(cls, config: 'SimpleConfig') -> 'ChannelWatchManager':
        if cls._android_app_instance is None:
            from jnius import autoclass
            preload_java_classes()  # (called on the main thread, run_electrum)
            activity = autoclass('org.kivy.android.PythonActivity').mActivity
            cls._android_app_instance = cls(
                config,
                job_service=autoclass('org.electrum.watch.ChannelWatchJobService'),
                context=activity,
                post_notification=lambda: post_penalty_notification(activity),
                post_reminder=lambda: post_reminder_notification(activity))
        return cls._android_app_instance

    def on_app_start(self) -> None:
        """To be called when the app starts, before it uses its files."""
        self.is_started = True
        self.job_service.onAppStarted(self.context)  # stops the background check if it runs
        if not self.lock.acquire(timeout=self.LOCK_TIMEOUT):
            # should not happen. The store is sqlite, the check's network files are its own: harmless
            _logger.warning("could not get the lock of the background check: is it still running?")
        # Platurum (BR-395, plan v2 D6): the app checks by itself from now on: a marker of a background run is stale
        clear_retry_marker(self.config)
        try:
            for entry in read_history(self.config)[-self.NUM_HISTORY_ENTRIES_TO_LOG:]:
                _logger.info(f"channel check in the background: {json.dumps(entry, sort_keys=True)}")
        except Exception as e:
            _logger.warning(f"could not read the history of the channel checks: {e!r}")
        self.update_schedule()

    def update_schedule(self) -> None:
        if not was_any_terms_of_use_accepted(self.config):
            if self.config.were_settings_reset():
                # Platurum (BR-694): the config file was damaged, the channels are still there. Cancelled now, the check
                # would come back only at the app's next start. run() makes no network before the server is chosen.
                _logger.info("the settings were reset: the channel check in the background stays as it is")
                return
            # Platurum (BR-248): nothing in the background before the person accepted the terms of use once. A later
            # version of the terms keeps the check: it guards the money already in the channels.
            self.job_service.cancel(self.context)
            _logger.info("no channel check in the background: the terms of use were never accepted")
            return
        num = count_watched_channels(self.config)
        if num is None:
            return  # the store cannot be read now: the job stays as it is
        if num > 0:
            interval = max(self.MIN_INTERVAL, self.config.LIGHTNING_CHANNEL_WATCH_INTERVAL)
            is_scheduled = self.job_service.schedule(self.context, interval)
            _logger.info(f"channel check in the background every {interval} minutes, "
                         f"for {num} channels. {is_scheduled=}")
        else:
            self.job_service.cancel(self.context)
            _logger.info("no channel to check in the background")

    def is_paused_if_unused(self) -> bool:
        """Platurum (BR-391, plan v2 D5): whether Android (12 and later) may pause the app when it is not used for a
        long time - which stops this check -, while channels are watched. The Settings row is shown then."""
        if not count_watched_channels(self.config):
            return False
        return bool(self.job_service.isPausedIfUnused(self.context))

    def is_unused_app_switch_off(self) -> bool:
        """BR-539: channels are watched and Android will not pause the app: the person turned the switch off. Not the
        opposite of is_paused_if_unused(), which is also False with no channel or a store that cannot be read."""
        return bool(count_watched_channels(self.config)) and not self.job_service.isPausedIfUnused(self.context)

    def is_unused_app_card_hidden(self) -> bool:
        """BR-539: the person pressed «Hide» on the card of the Channels tab: it never comes back."""
        return bool(self.config.PLATURUM_UNUSED_APP_CARD_HIDDEN)

    def hide_unused_app_card(self) -> None:
        self.config.PLATURUM_UNUSED_APP_CARD_HIDDEN = True

    def is_unused_app_card_seen(self) -> bool:
        """BR-539: the card was on the screen once (the Channels tab opened while it showed): the tab's dot is out."""
        return bool(self.config.PLATURUM_UNUSED_APP_CARD_SEEN)

    def mark_unused_app_card_seen(self) -> None:
        if not self.config.PLATURUM_UNUSED_APP_CARD_SEEN:
            self.config.PLATURUM_UNUSED_APP_CARD_SEEN = True

    def unused_app_switch_kind(self) -> str:
        """How this phone's settings name the switch (BR-539): 'samsung', 'manage' (Android 15+) or 'pause'."""
        return str(self.job_service.unusedAppSwitchKind())

    def open_unused_app_settings(self) -> bool:
        """Shows the app's system screen that holds «Pause app activity if unused» (BR-539: with the key of that row,
        for a Settings app that scrolls to it). Returns whether it got shown."""
        return bool(self.job_service.openUnusedAppSettings(self.context))

    @event_listener
    def on_event_channel_watch_channels(self) -> None:
        try:
            self.update_schedule()
        except Exception as e:
            _logger.warning(f"could not update the schedule of the channel check: {e!r}")

    def poll(self, network: Optional['Network']) -> None:
        if not self.job_service.isJobRunningInApp():
            self._job_seen = False
            return
        if self._job_seen:
            return
        self._job_seen = True
        self._job_task = asyncio.ensure_future(self.run_job_in_app(network))

    async def run_job_in_app(self, network: Optional['Network']) -> dict:
        """The OS woke the app up to check the channels: it does so on its own network, lets the loaded wallets
        catch up (their lnwatcher has keys: it can sweep what the store cannot), and tells the OS it is done."""
        if not self.config.cv.NETWORK_AUTO_CONNECT.is_set():
            # Platurum (BR-701): as in run(): the person has not answered the question about the server (the settings were
            # reset), so the network is not started and no wallet is open: nothing to wait for, and no retry is asked for
            # (it would find the same). The rule of the day alone: it covers the week's, and one record keeps it to one
            # reminder a day
            _logger.info("woken up to check the channels: the server and the proxy are not chosen yet: no check")
            _fenced_reminder(self.config, self.post_reminder or (lambda: False), rule=maybe_remind_of_no_check_in_app)
            self.job_service.finishJobInApp(False)
            return {}
        entry = {'started': int(time.time()), 'in_app': True}
        # Platurum (BR-391, plan v2 D4): fenced from the check
        _fenced_reminder(self.config, self.post_reminder or (lambda: False))
        try:
            previous = _last_history_entry(self.config)
        except Exception:
            previous = None
        t0 = time.monotonic()
        try:
            if network is not None and os.path.exists(store_path(self.config)):
                if await wait_until_connected(network):
                    await wait_for_fee_estimates(network)
                    store = ChannelWatchStore.for_config(self.config)
                    entry.update(await check(network, store, notify=self.post_notification))
                else:
                    entry['error'] = 'no server could be reached'
                    _logger.info("channels checked: 0 channels, 0 penalties broadcast")
            deadline = time.monotonic() + self.WALLETS_SYNC_TIMEOUT
            while time.monotonic() < deadline:
                wallets = list(self.get_wallets())
                if all(w.is_up_to_date() for w in wallets):
                    break
                await asyncio.sleep(1)
            entry['wallets_up_to_date'] = all(w.is_up_to_date() for w in self.get_wallets())
        except Exception as e:
            _logger.warning(f"the channel check in the app failed: {e!r}")
            entry['error'] = repr(e)
        finally:
            entry['seconds'] = round(time.monotonic() - t0)
            entry['finished'] = int(time.time())
            try:
                save_history_entry(self.config, entry)
            except Exception as e:
                _logger.warning(f"could not record the channel check: {e!r}")
            _logger.info(f"woken up to check the channels: {json.dumps(entry, sort_keys=True)}")
            # Platurum (BR-395, plan v2 D6): a failed run asks the OS for a retry
            self.job_service.finishJobInApp(is_failed_run(entry, previous))
        return entry

    async def poll_loop(self, network: Optional['Network']) -> None:
        while True:
            await asyncio.sleep(self.POLL_INTERVAL)
            try:
                self.poll(network)
            except Exception as e:
                _logger.warning(f"poll failed: {e!r}")
