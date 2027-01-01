"""Platurum (BR-259, track backup-places, plan v2 + edits E1-E7 of its re-check): ONE channel backup of all the
channels of a wallet, written by the wallet itself to the places the user ticked (files chosen through the system
window, qesaf.py), with its states for the Channels tab and Settings.

Who does what (plan v2 Р-Е):
- the listeners of the core's events 'channel' and 'channels_updated' are plain callbacks (they run on the asyncio
  thread, also in the background while Qt's GUI thread is stopped); they only mark the package "dirty" and mark an
  imported record that reached REDEEMED (gone_ids, edit E7);
- the coordinator, a non-daemon thread of the wallet, waits a pause, has the package computed on the asyncio loop (CPU
  only: the core's channel dicts are read where the core changes them), and hands it to the places;
- one writer per place, a non-daemon thread: it judges the file before EVERY write (judge(), the owner's rules
  (1)-(3) + Д5 (а)/(в)), writes it ('wt'), reads it back; the provider's call runs in a short daemon thread the writer
  waits for — after IO_STALL the place shows `timeout`, but no second call on that document starts before the first
  one returned, and at stop the writer does not wait for it (edit E4);
- the GUI thread: the sheet's draft, the states and their texts (backup_state()).

Everything the wallet keeps is ONE key of the wallet db (STORE_KEY, plan v2 §4), written only through update_store()
under the db's lock, the save in the same section, and never after the wallet stopped (edit E3).
"""
import copy
import hashlib
import hmac
import os
import queue
import threading
import time
import types
import weakref
import dataclasses
import concurrent.futures
import asyncio
from types import MappingProxyType
from typing import TYPE_CHECKING, Optional, Dict, List, Callable, Collection, Mapping, Sequence, Set, Tuple, Any, FrozenSet
from urllib.parse import urlparse, unquote

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot, pyqtProperty, Qt, QTimer, QThread

from electrum.i18n import _, ngettext
from electrum.logging import get_logger
from electrum.util import register_callback, unregister_callback, trigger_callback, get_asyncio_loop, InvalidPassword
from electrum.lnchannel import ChannelState
from electrum.lnutil import (channel_backup_package_hash, ImportedChannelBackupStorage, STATE_CLEAN, STATE_STALE, STATE_FINAL,
                             ChannelStateRecord, LOCAL)

from . import platurum_messages, qesaf

if TYPE_CHECKING:
    from electrum.wallet import Abstract_Wallet

_logger = get_logger(__name__)

STORE_KEY = 'platurum_channel_backup'
STORE_VERSION = 1

# the constants of the plan (v2 Р-Е, Р-Ж, Р-Т, Р-М); the cells shorten some of them on the class or the module
DEBOUNCE = 2.0                      # s: the pause after an event before a round
IO_STALL = 15.0                     # s: a provider's call without an answer → the place shows `timeout`
RETRY_TEMPORARY = (10, 60, 300, 900)  # s: the retries after a temporary error, then every 900 s
# BR-722 (track drive-offline, plan v2 D2): a cloud place is named `no_access` at this counted refusal of the provider; a refusal
# counts when the wallet was connected and retry_delays[0] passed since the last counted one
REFUSALS_NAMED = 2
# BR-725 (track copy-heals, plan v2 D2): a file place whose document Android does not find is named `gone` once that answer has held for
# retry_delays[GONE_HOLD] since the first one (the last delay of a shorter row)
GONE_HOLD = 1
LOCKED_POLL = 5.0                   # s: a locked wallet is looked at again (no I/O)
# Platurum (BR-299, track state-carry, plan v2 D3; design state-lock §12 Р-5 (а)): the wallet's package carries field 5 —
# the state records of channels imported from another instance — only while this is on. OFF in state-carry: the
# packages written are the base's, byte for byte; `state-lock` turns it on together with LOCK_AWARE. Read as the module
# global at each _package_facts call (the cells and the regtest stand patch it). It gates the WRITING only: the field is
# read, judged and merged whatever its value.
CARRY_STATES = False
PACKAGE_WAIT = 30.0                 # s: the bound of the coordinator's wait on the asyncio loop
VERIFY_FRESH = 600.0                # s: a place verified less long ago is not read again before "written" is shown
ROLLBACK_WINDOW = 30 * 24 * 3600    # s: two rollbacks within it show card.rollback
ROLLBACK_REPEAT = 2
ROLLBACKS_KEPT = 5
# BR-470 (track backup-honest, plan v2 D3, D4; round 1 E13): a read of a document provider (Nextcloud and the like) that
# returns one of our last LAG_KEPT copies, REPLACED there by our next copy first written less than SYNC_LAG ago, is the
# provider's sync lag, not a rollback; the line of repeated rollbacks goes out after CLEAN_WRITES clean writes in a row
SYNC_LAG = 15 * 60                  # s
LAG_KEPT = 5
CLEAN_WRITES = 3
MAX_READ = 1024 * 1024              # bytes: a bigger file is not a backup of this wallet
QR_MAX_CHARS = 1200                 # characters of the package string a QR code is shown for
STOP_DEADLINE = 5.0                 # s: ONE deadline for the joins of all wallets at the app's quit (edit E4)
# BR-794 (track calm-copy, fix round 1): how long the quit waits, inside STOP_DEADLINE, for what the wallets still have to hand out
# (stop_all): enough for a file and a document provider, and for a cloud place on a good day; and the end of it in which no file is opened
# for writing any more: a file emptied and not written is worse than the `stale` one it was
QUIT_WAIT = 3.0                     # s
QUIT_NO_OPEN = 1.0                  # s
# on a computer: nobody freezes a program that ends there, its window is closed already, and a disk that others keep busy takes seconds
# for each file that must be on it: the wallet's own (it holds the number of the copy) and then the copy. Only a shutdown or the end of
# the session may still cut the program short: what is not written by then waits for the next start. It is a limit: a quit waits for what
# it has to hand out, no longer. STOP_DEADLINE grows by as much
QUIT_WAIT_ON_COMPUTER = 10.0        # s
# BR-794 (track calm-copy, plan v1 D2 + edits E1, E2): what follows a `stale` waits until every channel has been calm for QUIET,
# at most HOLD_MAX (QEChannelBackup._said). QUIET: above the pause between two attempts of a payment, below the ~10 s after which
# Android freezes an app that was left; HOLD_MAX: a whole payment (lnworker.PAYMENT_TIMEOUT) and its settling
QUIET = 5.0                         # s
QUIET_AWAY = DEBOUNCE               # s: the same while the app is away
HOLD_MAX = 150.0                    # s
STATE_GRACE = 30.0                  # s: BR-267 (plan v2 D6): a place behind only in the channel states is not state 5 yet

# the errors of a place (PlaceResult.error, place['error']); plan v2 §2; BR-267 (plan v2 D7): the two stops of rule (г)
TEMPORARY = ('io', 'timeout', 'locked', 'package')
PERMANENT = ('no_access', 'gone', 'unreadable', 'other_node', 'second_device', 'diverged', 'nokeys',
             'state_ahead', 'state_conflict')
FAILED = ('no_access', 'gone', 'unreadable', 'other_node')   # states 3 / 4
STOPPED = ('second_device', 'diverged', 'state_ahead', 'state_conflict')  # state 5; «View» → the restore page only for diverged

PLACE_DEFAULTS = {
    'id': '', 'kind': 'file', 'uri': '', 'name': '', 'provider': '', 'local': False, 'synced': None,
    'written_hash': None, 'written_seq': None, 'written_ts': None, 'written_ids': [],
    'verified_ts': None, 'rollbacks': [], 'checked_ts': None,
    'error': None, 'error_ts': None, 'added_ts': 0,
    # BR-267 (plan v2 D5): {'hash', 'static', 'states': {cid hex: [ctn, kind, saved_at]}} of the last good write — valid
    # only while its 'hash' is the place's written_hash; the channel and its node a stop of rule (г) is about (hex)
    'written_state': None, 'error_cid': None, 'error_node': None,
    # BR-470 / BR-397 (track backup-honest, plan v2 D1): [[seq, first written ts], …] of the last LAG_KEPT distinct packages
    # written here (oldest first); a rollback was marked and no write succeeded since; clean writes since the last mark
    'written_seqs': [], 'rollback_open': False, 'clean_writes': 0,
}
# BR-368 (track drive-account, plan v2 D3): fields a place carries only when they have a value — `account`, the address of the Google
# account a place in the cloud belongs to (chosen by the person, or learned for a place of 1.0.1). A file place and a place of 1.0.1
# keep their exact key set; 1.0.1 keeps the key of a record it did not make (its _commit keeps an existing record whole).
OPTIONAL_PLACE_FIELDS = ('account',)
ACCOUNT_CHARS = 30  # characters of an address on a place's second line


def default_store() -> dict:
    return {
        'version': STORE_VERSION, 'places': [], 'manual': False, 'shared_ids': [], 'shared_ts': None,
        'gone_ids': [], 'package_seq': 0, 'gate': {}, 'restore': None, 'dot': False,
    }


def _plain(value):
    """a plain copy of a stored value (the db hands StoredDict / StoredList, which point back into the db)"""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def load_store(db) -> dict:
    """a plain copy of the stored value, every missing field at its default (a db without the key: the defaults)"""
    value = db.get(STORE_KEY)
    store = default_store()
    if isinstance(value, dict):
        for k, v in value.items():
            store[k] = _plain(v)
    places = []
    for p in store.get('places') or []:
        place = copy.deepcopy(PLACE_DEFAULTS)
        place.update(_plain(dict(p)))
        places.append(place)
    store['places'] = places
    for k in ('gate',):
        store[k] = dict(store[k] or {})
    for k in ('shared_ids', 'gone_ids'):
        store[k] = list(store[k] or [])
    if not isinstance(store.get('closed_states', {}), dict):  # BR-773: another build's, or made by hand: it ends no round
        store.pop('closed_states')
    return store


def is_cloud_place(p: dict) -> bool:
    """BR-260 (track cloud-place, plan v2 D1): a place in the cloud is known by its URI's scheme only — the router's own
    parse (qesaf.RoutedDocuments); its stored `kind` stays 'file' (older builds then refuse it, review A F4 of cloud-seam)"""
    uri = p.get('uri') if isinstance(p, dict) else None
    if not isinstance(uri, str):
        return False
    try:
        return urlparse(uri).scheme == qesaf.CLOUD_SCHEME
    except ValueError:
        return False


def cloud_label() -> str:
    return _('Google Drive', context='ChannelBackup')


def short_account(address: str, limit: int = ACCOUNT_CHARS) -> str:
    """BR-368 (plan v2 D5): an address of at most `limit` characters — the local part is cut first (`local…@domain`), the
    domain only when it alone leaves no room"""
    address = str(address or '')
    if len(address) <= limit:
        return address
    local, at, domain = address.rpartition('@')
    if not at:
        return address[:limit - 1] + '…'
    if len(domain) > limit - 3:
        domain = domain[:limit - 4] + '…'
    return local[:max(1, limit - len(domain) - 2)] + '…@' + domain


def cloud_second(p: dict) -> str:
    """BR-368 (plan v2 D5): the second line of a place in the cloud — the account it belongs to, when the place knows it (a place of
    1.0.1 not learned yet: the hidden folder, as before)"""
    account = p.get('account') if isinstance(p, dict) else None
    if account:
        return _('Google Drive · {}', context='ChannelBackup').format(short_account(account))
    return _('Google Drive · hidden app folder', context='ChannelBackup')


def bind_cloud_place(place: Optional[dict]) -> None:
    """BR-368 (plan v2 D3′): before a read or a write of a place in the cloud, the provider is told the account the place belongs to
    (no I/O). A place without one (1.0.1) is served as before. Needs no backup object: any reader of a stored place calls it"""
    if not place or not place.get('account') or not is_cloud_place(place):
        return
    try:
        from . import qecloud
        qecloud.get_cloud().bind(place['uri'], place['account'])
    except Exception as e:
        _logger.info(f'channel backup: binding a cloud place failed: {type(e).__name__}')


def place_label(p: dict) -> str:
    """BR-260 (plan v2 D2): what the texts call a place — «Google Drive» for a place in the cloud (its file is in a hidden
    folder the person never sees), the name of the document for a file"""
    return cloud_label() if is_cloud_place(p) else (p.get('name') or '')


_EXTERNAL_STORAGE = 'com.android.externalstorage.documents'
_DOWNLOADS = 'com.android.providers.downloads.documents'
_PHONE_ROOT = '/storage/emulated/0/'


def _document_id(uri: str) -> Tuple[str, str]:
    """(authority, document ID) of a content URI, read from the URI itself — no call to Android; ('', '') otherwise"""
    try:
        u = urlparse(uri)
    except ValueError:
        return '', ''
    if u.scheme != 'content' or '/document/' not in u.path:
        return (u.netloc if u.scheme == 'content' else ''), ''
    return u.netloc, unquote(u.path.rsplit('/document/', 1)[1])


def place_where(p: dict, second: str) -> Tuple[str, str]:
    """BR-375 (design v2 §5, §7.2): what the sheet «Where the backup is kept» says — («Where», «Folder») — computed from
    the place's URI for the screen only (never written, never logged). The cloud: its second line, the hidden app folder.
    The phone's own memory: «Phone memory» (another volume: «SD card»), the folder's path when the document ID is a path.
    Any other provider (Nextcloud, Drive through the system window): its stored label and no folder — Android gives the
    wallet that one document only."""
    if is_cloud_place(p):
        if no_cloud_in_build():  # BR-346: this build restores from no Drive — no «Folder» row that promises it
            return second, ''
        return second, _('A hidden folder of the app in Google Drive. The Drive app does not show it; the wallet finds it '
                         'when you restore from Google Drive, also on a new phone with the same Google account.',
                         context='ChannelBackup')
    phone = _('Phone memory', context='ChannelBackup')
    authority, doc = _document_id(p.get('uri') or '')
    if authority not in qesaf.LOCAL_AUTHORITIES:
        return p.get('provider') or '', ''
    if authority == _EXTERNAL_STORAGE and ':' in doc:
        volume, path = doc.split(':', 1)
        root = phone if volume == 'primary' else _('SD card', context='ChannelBackup')
        return root, ' / '.join([root] + [s for s in path.split('/')[:-1] if s])
    if authority == _DOWNLOADS:
        if doc.startswith('raw:' + _PHONE_ROOT):
            return phone, ' / '.join([phone] + [s for s in doc[len('raw:' + _PHONE_ROOT):].split('/')[:-1] if s])
        return phone, _('Downloads', context='ChannelBackup')
    return phone, ''


class WalletStopped(Exception):
    """the wallet stopped (or is no longer the daemon's): nothing is written into its db any more"""


def _default_daemon():
    from .qedaemon import QEDaemon
    return QEDaemon.instance.daemon if QEDaemon.instance else None


def wallet_alive(wallet, path: Optional[str] = None, daemon_lookup: Optional[Callable[[], Any]] = None) -> bool:
    """edit E3: the wallet still runs (its Lightning is not stopped) AND the daemon still holds this very wallet (a
    delete or a rename pops it from the daemon before it stops it)"""
    if getattr(wallet, 'lnworker', None) is None:
        return False
    if path is None:
        storage = getattr(wallet, 'storage', None)
        path = getattr(storage, 'path', None) if storage is not None else None
    daemon = (daemon_lookup or _default_daemon)()
    if daemon is not None and path is not None and daemon.get_wallet(path) is not wallet:
        return False
    return True


def update_store(db, fn: Callable[[dict], Any], *, wallet=None, alive: Optional[Callable[[], bool]] = None):
    """THE way to change STORE_KEY (plan v2 Р-А, edit E6 of the plan check v1, E3 of the re-check): under the db's
    lock, for the whole read-copy-modify-put, and the save of that change in the same section. `alive` is asked inside
    the lock: False → WalletStopped, nothing written. With a `wallet` and no `alive`, the guard is wallet_alive (review
    A N7: the module's writers for slices 2/3 — a write and a save after the daemon popped the wallet would bring a
    deleted or renamed wallet file back). Returns what fn returned."""
    if alive is None and wallet is not None:
        alive = lambda: wallet_alive(wallet)
    with db.lock:
        if alive is not None and not alive():
            raise WalletStopped()
        store = load_store(db)
        result = fn(store)
        db.put(STORE_KEY, store)
        if wallet is not None:
            wallet.save_db()
        return result


def mark_restore_pending(db, wallet=None) -> None:
    """slice 3: the new wallet made from a seed waits for the step "Get your Lightning funds back" (no write before)"""
    def fn(store):
        store['restore'] = 'pending'
    update_store(db, fn, wallet=wallet)


def set_gate(db, channel_id: bytes, since: int, wallet=None) -> None:
    """slice 2: an own opening waits for the backup (only the time is kept; the waiting is decided by the channel's
    facts)"""
    def fn(store):
        store['gate'][channel_id.hex()] = {'since': int(since)}
    update_store(db, fn, wallet=wallet)


def clear_gate(db, channel_id: bytes, wallet=None) -> None:
    def fn(store):
        store['gate'].pop(channel_id.hex(), None)
    update_store(db, fn, wallet=wallet)


def note_import(db, *, seq: int, gone: Sequence[bytes], wallet=None, alive: Optional[Callable[[], bool]] = None,
                done: bool = True) -> None:
    """slice 3 (track restore-lightning, plan v2 Р5): after an import, in ONE store write — the counter becomes the
    highest number this node's packages carried, the tombstones of the packages join gone_ids (the caller filtered out
    the live channels and the records of this wallet), and the step is done — only when the source brought something
    the person can use (fix round 1, review A N7: a package of unreadable records only leaves the step pending).
    WalletStopped: nothing written."""
    def fn(store):
        store['package_seq'] = max(int(store['package_seq'] or 0), int(seq or 0))
        for cid in sorted(bytes(x) for x in gone):
            if cid.hex() not in store['gone_ids']:
                store['gone_ids'].append(cid.hex())
        if done:
            store['restore'] = 'done'
    update_store(db, fn, wallet=wallet, alive=alive)


def skip_restore(db, wallet=None, alive: Optional[Callable[[], bool]] = None) -> bool:
    """slice 3: «Later» or the back gesture on the step — pending becomes skipped (a done step stays done); True when
    the mark changed"""
    def fn(store):
        if store['restore'] == 'pending':
            store['restore'] = 'skipped'
            return True
        return False
    return update_store(db, fn, wallet=wallet, alive=alive)


def note_imported_package_seq(db, seq: int, wallet=None) -> None:
    """slice 3: a package this wallet opened carried number `seq`: the wallet's counter continues from the highest number
    it saw (called for EVERY opened package, also when all its records were present)"""
    def fn(store):
        store['package_seq'] = max(int(store['package_seq'] or 0), int(seq or 0))
    update_store(db, fn, wallet=wallet)


def backup_file_stem(key: bytes, node: bytes) -> str:
    """platurum-channels-<12 hex>: the first 6 bytes of HMAC-SHA256(K, "file name" || node pubkey) (plan v2 Р-Л): one
    name per wallet and node, nothing derived from the xpub. Only a suggestion to the system window."""
    return 'platurum-channels-' + hmac.new(key, b'file name' + bytes(node), hashlib.sha256).digest()[:6].hex()


# ------------------------------------------------------------------------------------------------- the judge

@dataclasses.dataclass(frozen=True)
class Verdict:
    write: bool
    error: Optional[str] = None       # one of PERMANENT when not write
    rule: str = ''                    # 'empty' | 'a' | 'v' | the error (for the cells and the log)
    ours_readable: bool = False       # rows 2-5 passed: opens with our key, our node or none, number <= our counter
    channel: Optional[bytes] = None   # BR-267: the channel a stop of rule (г) is about
    node: Optional[bytes] = None      # and its node, from the place's own static record of it (plan v2 D5, E5)
    # BR-328 (track state-behind, plan v2 D1): every live channel of this wallet the place is AHEAD of, under any verdict of a
    # package opened with K — (channel id, the place's ctn, its record is final, the node the place's static record names)
    behind: Tuple[Tuple[bytes, int, bool, Optional[bytes]], ...] = ()
    # BR-773 (track closed-judge, plan v1 D1 + check E2): (channel id, the place's field-4 record) of every channel of ours that
    # is closed on the chain and that the place holds at our ctn or further: it does not stop the write, but the writer must not
    # lose that record (_keep_closed_states)
    kept: Tuple[Tuple[bytes, bytes], ...] = ()

    @property
    def behind_ids(self) -> FrozenSet[bytes]:
        return frozenset(cid for cid, *_rest in self.behind)


def _node_of_record(reading, cid: bytes) -> Optional[bytes]:
    """the node of channel `cid` as the place's static record names it (also a channel this wallet does not hold)"""
    for record in getattr(reading, 'records', ()) or ():
        try:
            cb = ImportedChannelBackupStorage.from_bytes(record)
        except Exception:
            continue
        if cb.channel_id() == cid:
            return bytes(cb.node_id)
    return None


def state_behind(theirs, ours) -> bool:
    """BR-328 (plan v2 D1): the place's state record `theirs` proves our state `ours` (both ChannelStateSummary) revoked —
    a larger ctn, or a `final` at our ctn while ours is not final (F2)"""
    return theirs.ctn > ours.ctn or (theirs.kind == STATE_FINAL and ours.kind != STATE_FINAL and theirs.ctn == ours.ctn)


def _carried_summary(raw: bytes):
    return ChannelStateRecord.from_bytes(raw).summary()


def _behind_of(reading, states) -> Tuple[Tuple[bytes, int, bool, Optional[bytes]], ...]:
    """BR-328 (plan v2 D1); BR-299 (track state-carry, plan v2 D6): the place's field-4 record AND its carried (field-5)
    records of a channel of ours — the one that proves ours revoked with the largest ctn (a `final` first at equal ctn)"""
    if states is None:
        return ()
    out = []
    place_states = getattr(reading, 'states', {}) or {}
    place_carried = getattr(reading, 'carried', {}) or {}
    for cid in sorted(set(place_states) | set(place_carried)):
        ours = states.get(cid)
        if ours is None:
            continue
        theirs = ([place_states[cid]] if cid in place_states else []) + [_carried_summary(r)
                                                                          for r in place_carried.get(cid, ())]
        proving = [t for t in theirs if state_behind(t, ours)]
        if proving:
            best = max(proving, key=lambda t: (t.ctn, t.kind == STATE_FINAL))
            out.append((cid, int(best.ctn), best.kind == STATE_FINAL, _node_of_record(reading, cid)))
    return tuple(out)


def _carried_ahead(theirs: Sequence[Tuple[int, Optional[bytes]]], ours: Sequence[bytes]) -> bool:
    """BR-299 (design state-lock §5.4 п. 2, Р-4 = rule (г′)): the place's records of one channel, (ctn, bytes or None),
    against our records of it: the place's largest ctn above ours, or at our largest ctn a record of the place that is not
    among ours byte for byte (None: bytes not known — never among ours) → True (state_ahead); below ours → False"""
    ours_bytes = set(bytes(r) for r in ours)
    top_ours = max(ChannelStateRecord.from_bytes(r).ctn for r in ours_bytes)
    top = max(ctn for ctn, _b in theirs)
    if top != top_ours:
        return top > top_ours
    return any(b is None or bytes(b) not in ours_bytes for ctn, b in theirs if ctn == top)


def closed_channel_record(record: ChannelStateRecord, other: Optional[ChannelStateRecord]) -> ChannelStateRecord:
    """BR-773 (plan v1 D3 + check E2): what a package says of a channel closed on the chain, made of two records of it — `final`
    (so without a commitment: nobody can publish it), the larger ctn (an older file never wins a restore), and the revocation
    secrets of the smaller revocation index (a new phone can still punish a revoked commitment of the other node)"""
    if other is None:
        other = record
    secrets = other if other.revocation_index < record.revocation_index else record
    return dataclasses.replace(record, kind=STATE_FINAL, commitment=None, remote_sig=None, ctn=max(record.ctn, other.ctn),
                               revocation_index=secrets.revocation_index, revocation_buckets=secrets.revocation_buckets)


def _state_key(record: ChannelStateRecord) -> tuple:
    return record.kind, record.ctn, record.revocation_index


def _as_stale(live: ChannelStateRecord, given: ChannelStateRecord) -> ChannelStateRecord:
    """BR-794: `live` as a package says it while its clean part waits; the pair `given` said before keeps its time (Б2)"""
    if live.kind != STATE_CLEAN:
        return live
    return dataclasses.replace(live, kind=STATE_STALE, commitment=None, remote_sig=None,
                               saved_at=given.saved_at if (given.kind, given.ctn) == (STATE_STALE, live.ctn) else live.saved_at)


def adds_to(record: ChannelStateRecord, other: Optional[ChannelStateRecord]) -> bool:
    """BR-773 (check E2): `record` has a larger ctn or more revocation secrets than `other`"""
    return other is None or record.ctn > other.ctn or record.revocation_index < other.revocation_index


def kept_closed_states(store: dict) -> Dict[bytes, ChannelStateRecord]:
    """BR-773 (plan v1 D3): the store's `closed_states`; one this version cannot read (written by a newer build) is left out: it
    must not end the rounds"""
    out = {}
    for cid_hex, raw in (store.get('closed_states') or {}).items():
        try:
            record = ChannelStateRecord.from_bytes(bytes.fromhex(raw))
            if record.channel_id == bytes.fromhex(cid_hex):
                out[record.channel_id] = record
        except Exception:
            continue
    return out


def judge(reading, place: dict, *, our_ids: FrozenSet[bytes], gone_ids: FrozenSet[bytes], node: bytes,
          package_seq: int, states: Optional[Dict[bytes, Any]] = None, live_ids: Optional[FrozenSet[bytes]] = None,
          carried: Optional[Dict[bytes, Tuple[bytes, ...]]] = None,
          known: Optional[Dict[bytes, Tuple[bytes, ...]]] = None, closed: FrozenSet[bytes] = frozenset()) -> Verdict:
    """plan v2 §3.1, rows 1-8 (row 0, InvalidPassword, is the caller's). `reading` — lnworker.ChannelBackupPlaceReading
    or None for a file bigger than MAX_READ.
    BR-267 (track state-write, plan v2 D7): a field 4 this version cannot read → diverged (§11 М8); `states` — the state
    summaries of the package about to be written ({channel id: ChannelStateSummary}); with them, rule (г) before (а) and
    (в): the place holds a newer state of a channel, or a state of a channel this wallet did not write there →
    state_ahead; the same ctn, both clean, another commitment → state_conflict. None: rule (г) is not applied (the sheet's
    look before the first round, the cells' wrapper — a writing job always carries states, plan v2 D10).
    BR-299 (track state-carry, plan v2 D5): a field 5 this version cannot read → diverged; `live_ids` — every channel this
    wallet holds itself: a place carrying one of them for another instance was written by another instance →
    second_device whatever its number («carries my live channel»; None: not applied); rule (г) runs over field 4 ∪ field 5
    of the place — `carried` {channel: our carried records} (rule (г′)), `known` {channel: our merge top of a channel we
    carry as its id only} (rule (г′) over the place's field 5 only, D5.3c).
    BR-773 (track closed-judge, plan v1 D1): `closed` — the channels of our package that are closed on the chain, the closing
    proven now. A newer field-4 record of one of them is no `state_ahead`: it goes into the write verdict's `kept`. Any other stop
    wins, and so does a field-5 record that is ahead (check E8)."""
    if reading is None:
        return Verdict(False, 'unreadable', 'unreadable')
    if reading.kind == 'empty':
        return Verdict(True, None, 'empty')
    if reading.kind == 'unreadable':
        return Verdict(False, 'unreadable', 'unreadable')
    behind = _behind_of(reading, states)  # BR-328 (plan v2 D1): opened with K — under every verdict below
    first = dict(channel=behind[0][0], node=behind[0][3]) if behind else {}
    if (reading.kind == 'newer_package' or reading.unreadable_records or getattr(reading, 'states_unknown', False)
            or getattr(reading, 'carried_unknown', False)):
        return Verdict(False, 'diverged', 'diverged', behind=behind)
    if reading.node is not None and reading.node != node:
        return Verdict(False, 'other_node', 'other_node', behind=behind, **first)
    if live_ids is not None and frozenset(getattr(reading, 'carried_ids', None) or ()) & frozenset(live_ids):
        return Verdict(False, 'second_device', 'carried_live', behind=behind, **first)  # BR-299 (plan v2 D5.2)
    if reading.seq > package_seq:
        return Verdict(False, 'second_device', 'second_device', behind=behind, **first)
    written_ids = {bytes.fromhex(x) for x in place.get('written_ids') or []}
    kept = []
    if states is not None:  # rule (г); BR-299 (plan v2 D5.3): over field 4 ∪ field 5 of the place
        skip = set(gone_ids) - set(our_ids)  # E10: as channel_backup_tombstones — never a channel of our package
        place_states = getattr(reading, 'states', {}) or {}
        place_bytes = getattr(reading, 'state_bytes', {}) or {}
        place_carried = getattr(reading, 'carried', {}) or {}
        carried, known = carried or {}, known or {}
        for cid in sorted(set(place_states) | {c for c, recs in place_carried.items() if recs}):
            if cid in skip:
                continue
            p4 = place_states.get(cid)
            p5 = tuple(place_carried.get(cid, ()))
            ours = states.get(cid)
            error = None
            if ours is not None:  # a: a live channel of ours — every record of the place against our state
                for theirs in ([p4] if p4 is not None else []) + [_carried_summary(r) for r in p5]:
                    if state_behind(theirs, ours):  # BR-328: a larger ctn, or F2 (a final at our ctn, ours not final)
                        error = 'state_ahead'
                    elif theirs.ctn == ours.ctn and theirs.kind == ours.kind == STATE_CLEAN and theirs.digest != ours.digest:
                        error = 'state_conflict'
                    if error:
                        break
            elif carried.get(cid):  # b: a channel we carry with records — rule (г′) over field 4 ∪ field 5
                theirs = ([(p4.ctn, place_bytes.get(cid))] if p4 is not None else []) + [
                    (_carried_summary(r).ctn, r) for r in p5]
                if _carried_ahead(theirs, carried[cid]):
                    error = 'state_ahead'
            elif cid in known and p4 is None:  # c: carried as its id only, a merge record exists — (г′) over field 5
                if _carried_ahead([(_carried_summary(r).ctn, r) for r in p5], known[cid]):
                    error = 'state_ahead'
            elif cid in written_ids and cid not in our_ids:
                continue  # Б3: it left our package without a tombstone; (в) decides
            else:  # d (and c with a field-4 record): −1 (Ф1: also a channel of our package that has no state of ours)
                error = 'state_ahead'
            if (cid in closed and cid in our_ids and p4 is not None and cid in place_bytes and not carried.get(cid)
                    and (not p5 if ours is None else not any(state_behind(_carried_summary(r), ours) for r in p5))
                    and (error == 'state_ahead' or (error is None and ours is not None and p4.ctn == ours.ctn))):
                kept.append((cid, bytes(place_bytes[cid])))  # BR-773
                continue
            if error is None:
                continue
            return Verdict(False, error, error, ours_readable=True, channel=cid, node=_node_of_record(reading, cid),
                           behind=behind)
    if place.get('written_hash') and reading.hash.hex() == place['written_hash']:
        return Verdict(True, None, 'a', ours_readable=True, kept=tuple(kept), behind=behind if kept else ())
    allowed = set(our_ids) | set(gone_ids) | written_ids
    if set(reading.ids) <= allowed:
        return Verdict(True, None, 'v', ours_readable=True, kept=tuple(kept), behind=behind if kept else ())
    return Verdict(False, 'diverged', 'diverged', ours_readable=True)


def is_rollback(reading, place: dict, verdict: Verdict) -> bool:
    """edit E1 of the re-check: a rollback is OUR own older copy only — rows 2-5 passed and its number is below the one
    this place last got from us"""
    if reading is None or reading.kind != 'records' or not verdict.ours_readable:
        return False
    written_seq = place.get('written_seq')
    return written_seq is not None and reading.seq < written_seq


def place_class(p: dict) -> str:
    """BR-470 (track backup-honest, plan v2 D3, E4): what kind of place this is, read from its URI as place_where reads it —
    'cloud' (Google Drive), 'memory' (a content URI of the phone's own memory), 'provider' (any other content URI: Nextcloud
    and the like, through the system window), 'file' (anything else: the desktop's file://)"""
    if is_cloud_place(p):
        return 'cloud'
    uri = p.get('uri') or ''
    try:
        scheme = urlparse(uri).scheme
    except ValueError:
        return 'file'
    if scheme != 'content':
        return 'file'
    authority, _doc = _document_id(uri)
    return 'memory' if authority in qesaf.LOCAL_AUTHORITIES else 'provider'


def _written_pairs(place: dict) -> List[Tuple[int, int]]:
    """the place's stored [seq, first written ts] pairs, oldest first (a malformed one skipped)"""
    pairs = []
    for pair in place.get('written_seqs') or []:
        try:
            pairs.append((int(pair[0]), int(pair[1])))
        except (TypeError, ValueError, IndexError):
            continue
    return pairs


def _lag_pair(reading, place: dict) -> Optional[Tuple[int, int]]:
    """round 1 E13: the stored [seq, first written ts] of the copy that REPLACED, here, the copy this reading holds — the
    next distinct package written after it among the last LAG_KEPT; None when the reading's copy is not among them, or
    nothing replaced it yet"""
    if reading is None or reading.kind != 'records':
        return None
    pairs = _written_pairs(place)
    for i, (seq, _first) in enumerate(pairs):
        if seq == reading.seq:
            return pairs[i + 1] if i + 1 < len(pairs) else None
    return None


def is_sync_lag(reading, place: dict, now: float) -> bool:
    """BR-470 (plan v2 D3, round 1 E13): a document provider returned one of our last LAG_KEPT copies, and the copy that
    replaced it here was first written less than SYNC_LAG ago — its upload or its cache lags behind that write; not a
    rollback. The time is the replacing copy's FIRST write (a rewrite of the same number never refreshes it), so a provider
    stuck on an old copy is marked SYNC_LAG after the write it lost — or earlier, once LAG_KEPT newer packages were
    written here: its copy falls out of the last LAG_KEPT and is a rollback however recent the write it lost (round 2
    N5). Never for the phone's memory, Google Drive or a plain file: there an older copy is a rollback as before"""
    if place_class(place) != 'provider':
        return False
    pair = _lag_pair(reading, place)
    return pair is not None and 0 <= now - pair[1] < SYNC_LAG


# ------------------------------------------------------------------------------------------------- the states

@dataclasses.dataclass
class Package:
    """the wallet's package as the last round (or the GUI thread) saw it"""
    hash: Optional[bytes]             # None: no record at all; else channel_backup_package_hash (records + tombstones
                                      # + the state records, BR-267)
    ids: FrozenSet[bytes]
    incoming_ids: FrozenSet[bytes]    # live channels another node opened (not closed)
    own_ids: FrozenSet[bytes]         # live channels this wallet opened
    count: int
    gone: FrozenSet[bytes] = frozenset()  # the tombstones it carries (TLV 3): gone_ids minus its own records
    # BR-267 (plan v2 D3): the hash without the states; the states {channel id: ChannelStateSummary} (None: not computed
    # — the GUI thread's first look) and their bytes (what field 4 carries)
    static_hash: Optional[bytes] = None
    states: Optional[Dict[bytes, Any]] = None
    state_bytes: Tuple[bytes, ...] = ()
    # BR-299 (track state-carry, plan v2 D4, D5): the channels this wallet holds itself (the judge's «carries my live
    # channel»; None: not known); field 5 — None while CARRY_STATES is off: the carried ids and records (in the hash
    # when there is an id), per channel {cid: records} for rule (г′), and `known` (judge only, never written)
    live_ids: Optional[FrozenSet[bytes]] = None
    carried_ids: FrozenSet[bytes] = frozenset()
    carried_bytes: Tuple[bytes, ...] = ()
    carried: Optional[Dict[bytes, Tuple[bytes, ...]]] = None
    known: Optional[Dict[bytes, Tuple[bytes, ...]]] = None
    # BR-773 (track closed-judge, plan v1 D2): the channels of the package closed on the chain, the closing proven now (judge only)
    closed: FrozenSet[bytes] = frozenset()

    def __post_init__(self):
        if self.static_hash is None:  # E2: a package without states — its hash IS the static hash
            self.static_hash = self.hash


@dataclasses.dataclass
class StateView:
    number: int                       # 0: no row; 2-8 as design v2 §2.8
    tone: str                         # 'error' | 'warn' | 'progress' | 'calm'
    title: str
    lines: List[str]
    buttons: List[Dict[str, str]]     # [{'action': ..., 'text': ...}]


def _fmt_time(ts) -> str:
    """Platurum (BR-356): local time written as the History tab writes an older date (yyyy-MM-dd HH:mm, the same in
    every language), not by the process locale (en_GB whatever the app's language, __init__.py: its short format
    was 24/11/2025 22:45) — as the invoice and request pages since BR-353"""
    if not ts:
        return ''
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(int(ts)))


def _fmt_when(ts) -> str:
    """design v2 §4 (К16): the time when it is today, else the date and the time; Platurum (BR-356): as History, its
    `today` (HH:mm) and `older` (yyyy-MM-dd HH:mm) formats, local time"""
    if not ts:
        return ''
    when = time.localtime(int(ts))
    if when[:3] == time.localtime()[:3]:
        return time.strftime('%H:%M', when)
    return _fmt_time(ts)


def on_this_device(place: dict) -> bool:
    """its file is in the memory of this very device, as far as the wallet can tell; whether an app copies it elsewhere, the person
    says (`synced`). On a computer every file is, also a place stored without `local`"""
    if not platurum_messages.on_computer():
        return bool(place.get('local'))
    return bool(place.get('local')) or place_class(place) == 'file'


def outside(place: dict) -> bool:
    return not on_this_device(place) or place.get('synced') is True


def manual_counts(store: dict) -> bool:
    """«Share manually» is a choice of where the backup is kept: on a phone. On a computer nothing stands behind it that would take the
    file anywhere, so it neither chooses a place nor lets an opening go"""
    return bool(store.get('manual')) and not platurum_messages.on_computer()


def valid_written_state(place: dict) -> Optional[dict]:
    """BR-267 (plan v2 D5): the place's written_state while it belongs to its written_hash (a build without BR-267 that
    wrote the place since changed written_hash, and so voided it)"""
    ws = place.get('written_state')
    if isinstance(ws, dict) and ws.get('hash') and ws.get('hash') == place.get('written_hash'):
        return ws
    return None


def place_static_hash(place: dict) -> Optional[str]:
    """the static hash (records + tombstones) of what the place last got from us: a place written before BR-267 has only
    written_hash, which IS its static hash"""
    ws = valid_written_state(place)
    return ws.get('static') if ws else place.get('written_hash')


def behind_pairs(place: dict, package: Package) -> List[int]:
    """the saved_at of the package's state pairs the place does not hold (plan v2 D6)"""
    if not package.states:
        return []
    ws = valid_written_state(place)
    written = (ws or {}).get('states') or {}
    out = []
    for cid, s in package.states.items():
        w = written.get(cid.hex())
        if not w or [w[0], w[1]] != [s.ctn, s.kind]:
            out.append(int(s.saved_at))
    return out


def behind_since(place: dict, package: Package, now: float) -> List[float]:
    """when the place fell behind in the channel states (plan v2 D6; fix round 1, reviews A F1 = B F1): the saved_at
    of the package's pairs the place does not hold; none such while the place is still behind in the states (the
    same (ctn, kind) of every channel, other bytes — a `stale` record that gained the other node's revocation secret,
    Ф5, or another stamp of a recurring pair, D4) → `now`: the pair's saved_at is when the pair began, not when its
    bytes changed. "Behind in the states" is the full hash, as for the row (state_only_behind): no second notion"""
    behind = [float(t) for t in behind_pairs(place, package)]
    if not behind and state_only_behind(place, package):
        behind = [float(now)]
    return behind


def dot_settled(store: dict, package_hash: Optional[bytes]) -> bool:
    """BR-722 (track drive-offline, plan v2 D6): nothing is left for the dot of the Channels tab to say — every place holds the
    package without an error, one of them outside the phone, no opening waits for its backup. A pure look at the store: it runs
    under the db's lock, where nothing of the gate, lnworker or gossip may be called (the gate takes the db's lock under its own)"""
    places = store['places']
    return (bool(package_hash) and _nothing_waits(store)
            and bool(places) and any(outside(p) for p in places)
            and all(not p.get('error') and p.get('written_hash') == package_hash.hex() for p in places))


def _nothing_waits(store: dict) -> bool:
    """no restore step pending, no opening held for its backup (a mark of the gate not `sent`)"""
    return store['restore'] != 'pending' and all(isinstance(m, dict) and m.get('sent') for m in store['gate'].values())


def place_written(place: dict, package: Package, verified: Set[str]) -> bool:
    if not package.hash or place.get('error'):
        return False
    if package.states is None:  # the states are not known yet (the GUI thread's first look): the static part
        return place_static_hash(place) == (package.static_hash.hex() if package.static_hash else None)
    return place.get('written_hash') == package.hash.hex()


def in_state_grace(place: dict, package: Package, anchors: Optional[Dict[str, float]], now: float) -> bool:
    """plan v2 D6 (+ R1): a place behind only in the channel states, without an error or with a temporary one, counts
    as written until STATE_GRACE after it fell behind (its anchor)"""
    if not package.hash or package.states is None or not anchors:
        return False
    anchor = anchors.get(place.get('id'))
    if anchor is None:
        return False
    if place.get('error') and place.get('error') not in TEMPORARY:
        return False
    if place_static_hash(place) != (package.static_hash.hex() if package.static_hash else None):
        return False
    return 0 <= now - anchor < STATE_GRACE


def shown_written(place: dict, package: Package, verified: Set[str], anchors, now: float) -> bool:
    return place_written(place, package, verified) or in_state_grace(place, package, anchors, now)


def place_trouble(place: dict, package: Package, verified: Set[str], anchors, now: float,
                  note: Collection[str] = ()) -> bool:
    """BR-375 (design v2 §4.1, plan v2 D6): the place's tile is framed — something is really not in this place now, or
    it cannot be written: a refusal (FAILED) or a stop (STOPPED) always; `io` / `timeout` only while the place is behind
    the package and out of its state grace. Never: no error, `locked` (waits for the unlock), `package` (the wallet's own
    trouble, the card says it), `io` / `timeout` of a place that holds the current package (a failed check of a copy that
    is up to date — offline; BR-726: unless `note` has 'unwritten', see place_notes: it was read, and holds something
    else), a file being read. The caller passes ticked places only (an unticked row is never framed)."""
    if place.get('checking'):
        return False
    err = place.get('error')
    if err in FAILED or err in STOPPED:
        return True
    if err in ('io', 'timeout'):
        if not package.hash:
            return False
        if place_written(dict(place, error=None), package, verified):
            return 'unwritten' in note
        return not in_state_grace(place, package, anchors, now)
    return False


def state_only_behind(place: dict, package: Package) -> bool:
    """the place holds this package's static part, only the channel states are newer"""
    return (package.states is not None and bool(package.hash)
            and place_static_hash(place) == (package.static_hash.hex() if package.static_hash else None)
            and place.get('written_hash') != package.hash.hex())


def _recent_rollbacks(place: dict, now: float) -> List[int]:
    return [t for t in place.get('rollbacks') or [] if now - t <= ROLLBACK_WINDOW]


def rollback_warning(place: dict, now: float) -> bool:
    """BR-470 (track backup-honest, plan v2 D4): a repeated rollback within the window, not cured by CLEAN_WRITES clean writes
    in a row since the last one"""
    return (len(_recent_rollbacks(place, now)) >= ROLLBACK_REPEAT
            and int(place.get('clean_writes') or 0) < CLEAN_WRITES)


def rollback_text(place: dict, now: float) -> str:
    """the line of rollback_warning (BR-470, plan v2 D4; recheck n4): the file in quotes and when the last case was, in the
    date style of «last written»; '' when there is no line"""
    if not rollback_warning(place, now):
        return ''
    return _('The sync app returned an older copy of “{}” ({}). If this keeps happening, check that the sync app finishes '
             'uploading and does not bring back old versions.', context='ChannelBackup').format(
        place.get('name') or place_label(place), _fmt_time(max(_recent_rollbacks(place, now))))


def _node_name_default(node: bytes) -> str:
    return node.hex()[:16]


def _error_node(p: dict, node_name: Optional[Callable[[bytes], str]]) -> str:
    h = p.get('error_node')
    if not h:
        return '?'
    try:
        return (node_name or _node_name_default)(bytes.fromhex(h))
    except Exception:
        return h[:16]


def _state_ahead_text(p: dict, node_name=None) -> str:
    text = _('{} holds a newer state of the channel with {} than this computer has. Nothing is overwritten. Do not '
             'force-close the channel from this computer: ask the node to close it.',
             context='ChannelBackup') if platurum_messages.on_computer() else \
        _('{} holds a newer state of the channel with {} than this phone has. Nothing is overwritten. Do not '
          'force-close the channel from this phone: ask the node to close it.', context='ChannelBackup')
    return text.format(place_label(p), _error_node(p, node_name))


def _state_conflict_text(p: dict, node_name=None) -> str:
    return _('{} holds another state of the channel with {}: two devices used it. Nothing is overwritten.',
             context='ChannelBackup').format(place_label(p), _error_node(p, node_name))


def no_cloud_in_build() -> bool:
    """BR-346: this build has no cloud (qecloud.NoCloud — the build without Google code); a place in the cloud kept from a
    build that had one can never be reached here"""
    from . import qecloud
    return not qecloud.get_cloud().present


def nocloud_line() -> str:
    """BR-346: the one line of a place in the cloud in a build without a cloud — nobody withdrew anything, the build has no
    Drive at all; the way out is a file (Settings → untick the place, choose a file)"""
    return _('This version of the app has no Google Drive. Save the backup to a file.', context='ChannelBackup')


def unchecked_text() -> str:
    """BR-726: the place holds the current backup as far as the wallet knows, and gave nothing at the last look"""
    return _('The backup could not be checked just now. The wallet will retry by itself.', context='ChannelBackup')


def changed_text() -> str:
    return _('The backup has changed and is not written yet. The wallet will retry by itself.', context='ChannelBackup')


def locked_text() -> str:
    return _('The wallet is not unlocked yet: the backup is written once it is.', context='ChannelBackup')


def _no_services_text() -> str:
    """BR-726: Play services are missing, disabled or outdated: nobody took the access away (the note 'unavailable')"""
    return _('Google Play services are not available on this phone now. The backup in Google Drive will be updated once they '
             'work again.', context='ChannelBackup')


def _noaccess_line(p: dict, note: Collection[str] = ()) -> str:
    """BR-260 (track cloud-place, plan v2 D2): the line of a place without access — a place in the cloud says what
    happened to the account or to its file (design v1 card.noaccess.*), a file place as before; BR-346: in a build
    without a cloud, whatever its stored error, the line that says so"""
    if is_cloud_place(p):
        if no_cloud_in_build():
            return nocloud_line()
        if p.get('error') == 'gone':
            return _('{}: the backup file was deleted from it. New changes are only on this phone.',
                     context='ChannelBackup').format(place_label(p))
        if p.get('error') in TEMPORARY:
            return _('{} does not answer. New changes are only on this phone for now.',
                     context='ChannelBackup').format(place_label(p))
        if 'unavailable' in note:
            return _no_services_text()
        return _('{}: access to the account was withdrawn. New changes are only on this phone.',
                 context='ChannelBackup').format(place_label(p))
    text = _('{}: the file was not found or is no longer allowed. New changes are only on this computer.',
             context='ChannelBackup') if platurum_messages.on_computer() else \
        _('{}: the file was not found or is no longer allowed. New changes are only on this phone.', context='ChannelBackup')
    return text.format(place_label(p))


def not_saved_text(why: str) -> str:
    """on a computer: why the backup was not saved to the file the person chose ('': it was)"""
    if not why:
        return ''
    if why == 'locked':
        return _('The backup was not saved: the wallet is locked.', context='ChannelBackup')
    if why == 'held':
        return _('The wallet writes its backup to this file by itself. Choose another file.', context='ChannelBackup')
    if why == 'not_empty':
        return _('The backup was not saved: this file is not empty. Choose another name.', context='ChannelBackup')
    if why == 'no_access':
        return _('The backup was not saved: no access to the file.', context='ChannelBackup')
    if why == 'differs':
        return _('The backup was not saved: the file does not hold what was written to it.', context='ChannelBackup')
    return _('The backup was not saved: the file could not be written.', context='ChannelBackup')


def _checking_text(p: Optional[dict]) -> str:
    """«Checking the file…» — for a place in the cloud «Checking Google Drive…» (plan v2 D2)"""
    if p is not None and is_cloud_place(p):
        return _('Checking Google Drive…', context='ChannelBackup')
    return _('Checking the file…', context='ChannelBackup')


def _is_unchecked(p: dict, package: Package, verified: Set[str], note: Collection[str] = ()) -> bool:
    """BR-726: the place gave no answer, but what it got from us last is the current package. Not 'unwritten' in `note`
    (QEChannelBackup.place_notes): it was read since, and holds something else. BR-798: `package` — the wallet could not put its
    package together, so there is nothing to compare the place with"""
    return (p.get('error') in ('io', 'timeout', 'package') and 'unwritten' not in note
            and place_written(dict(p, error=None), package, verified))


def backup_state(store: dict, package: Package, *, nokeys: bool, verified: Set[str], locked: bool,
                 node_alias: Callable[[bytes], str], now: Optional[float] = None,
                 gated: Sequence[StateView] = (), anchors: Optional[Dict[str, float]] = None,
                 node_name: Optional[Callable[[bytes], str]] = None,
                 notes: Mapping[str, Collection[str]] = MappingProxyType({}),
                 seen: Mapping[str, FrozenSet[bytes]] = MappingProxyType({})) -> StateView:
    """plan v2 §3.2 (+ edit E2: nothing says "written" before the place's first verification in this process);
    `gated`: the rows of state 1 an own opening waiting for its backup shows (track open-gate, plan v2 Р13 — made by
    qechannelgate.QEChannelGate.gated_rows), first of all. BR-267 (plan v2 D6): `anchors` — {place id: when it fell
    behind in the channel states}; such a place counts as written for STATE_GRACE. BR-726: `notes` — see
    QEChannelBackup.place_notes; BR-798: `seen` — see QEChannelBackup.seen_ids"""
    now = time.time() if now is None else now
    on_computer = platurum_messages.on_computer()

    def note(p):
        return notes.get(p.get('id'), ())
    if package.hash is None:
        return StateView(0, 'calm', '', [], [])
    if gated:
        return gated[0]
    places = list(store['places'])  # BR-260 (plan v1 D3): every place; its URI decides who serves it
    if nokeys:
        return StateView(7, 'warn', _('This wallet does not back up its channels by itself', context='ChannelBackup'),
                         [_('It has no private keys. Save the backup to a file after each new channel.', context='ChannelBackup')
                          if on_computer else
                          _('It has no private keys. Share the backup after each new channel.', context='ChannelBackup')],
                         [{'action': 'share', 'text': _('Save to a file', context='ChannelBackup') if on_computer
                           else _('Share', context='ChannelBackup')}])
    written = [p for p in places if shown_written(p, package, verified, anchors, now)]
    in_written = set()
    for p in places:
        in_written |= {bytes.fromhex(x) for x in p.get('written_ids') or []}
    rollback_lines = [rollback_text(p, now) for p in places if rollback_warning(p, now)][:1]
    # 2: an incoming channel no place holds, every place in error
    unprotected = [cid for cid in package.incoming_ids if cid not in in_written]
    # a locked wallet is waiting, not failing (Д12; plan v2 §3.2 row 5): never state 2 for it
    if places and unprotected and not locked and all(p.get('error') and p.get('error') != 'locked' for p in places):
        cid = sorted(unprotected)[0]
        failing = places[0]
        # fix round 1 (B N2 = A N1): the node's alias
        line, action = _failing_place_line(failing, node_name, note(failing))
        return StateView(2, 'warn', _('The channel from {} is not protected yet', context='ChannelBackup').format(node_alias(cid)),
                         [_('Until it is saved outside this computer, the funds in this channel can be lost with the '
                            'computer; recovery from the words alone is not guaranteed.', context='ChannelBackup')
                          if on_computer else
                          _('Until it is saved outside this phone, the funds in this channel can be lost with the phone; '
                            'recovery from the words alone is not guaranteed.', context='ChannelBackup'), line],
                         ([action] if action else [])
                         + [{'action': 'share', 'text': _('Save manually', context='ChannelBackup')}])
    failed = [p for p in places if p.get('error') in FAILED]
    written_outside = [p for p in written if outside(p)]
    only_phone_written = bool(failed) and bool(written) and not written_outside \
        and len(failed) + len(written) == len(places)  # Д11: what was written is only in the phone's memory
    if (places and len(failed) == len(places)) or only_phone_written:
        return _failed_state(3, failed[0], node_name, note(failed[0]))
    if failed and written_outside:
        p = failed[0]
        if p.get('error') == 'unreadable':
            sub = _('{}: this wallet cannot open the file, so it does not overwrite it by itself.',
                    context='ChannelBackup').format(place_label(p))
        elif p.get('error') == 'other_node':
            sub = _state_ahead_text(p, node_name) if p.get('error_cid') else _othernode_text(p)  # BR-328 D5
        else:
            verified_outside = [w for w in written_outside if w.get('id') in verified]
            if verified_outside:
                sub = _('The backup is written to {}. {}: no access.', context='ChannelBackup').format(
                    place_label(verified_outside[0]), place_label(p))
            else:  # edit E2: not "written" before the place's first verification in this process
                sub = _noaccess_line(p, note(p))
        return StateView(4, 'warn', _('One of the places is not reachable', context='ChannelBackup'),
                         [sub] + rollback_lines, [{'action': 'look', 'text': _('View', context='ChannelBackup')}])
    pending = [p for p in places if not shown_written(p, package, verified, anchors, now)]
    if pending:
        # BR-398 (audit A-10): the place the card speaks of — the first stop or place waiting for the unlock (its
        # warning: do not force-close; «locked» stays first), else the first place without a refusal (a refused place has
        # its own states 3 and 4, also while a cloud place is retried, BR-722); a refused place only when nothing else is pending (states 3 and 4 take that case)
        # BR-726: of the places without a refusal, first one that is behind, then one that only could not be checked
        p = next((q for q in pending if q.get('error') in STOPPED or q.get('error') == 'locked'), None) \
            or next((q for q in pending
                     if q.get('error') not in FAILED and not _is_unchecked(q, package, verified, note(q))), None) \
            or next((q for q in pending if q.get('error') not in FAILED), None) or pending[0]
        err = p.get('error')
        new_ids = package.ids - in_written - frozenset().union(*seen.values())  # (neither written nor seen in any place)
        title = _('Changes waiting to be saved', context='ChannelBackup')
        if locked or err == 'locked':
            sub = locked_text()
        elif err == 'diverged':
            sub = _('The backup place holds channels this wallet does not have. Writing is stopped so as not to erase '
                    'them.', context='ChannelBackup')
        elif err == 'second_device' and p.get('error_cid'):  # BR-328 (plan v2 D5): S11 — this wallet is behind
            sub = _state_ahead_text(p, node_name)
        elif err == 'second_device':
            sub = _('Another device with this wallet writes to {}. Nothing is overwritten. Its channels can be added '
                    'with “Get your Lightning funds back”.', context='ChannelBackup').format(place_label(p))
        elif err == 'state_ahead':
            sub = _state_ahead_text(p, node_name)
        elif err == 'state_conflict':
            sub = _state_conflict_text(p, node_name)
        elif _is_unchecked(p, package, verified, note(p)):  # BR-726: nothing has changed
            title, sub = _('Channel backup', context='ChannelBackup'), unchecked_text()
        elif p.get('written_hash') and seen.get(p.get('id')) == frozenset():  # BR-801: the file is empty, whatever else is new
            sub = changed_text()
        elif new_ids:
            sub = _('A new channel is not in the backup yet. The wallet will retry by itself.', context='ChannelBackup')
        elif state_only_behind(p, package):  # BR-267 [card.pending.state]
            # BR-340: not only a payment changes the state (a channel that learned it is behind writes `stale` too)
            sub = _('The latest channel state is not written yet. The wallet will retry by itself.',
                    context='ChannelBackup')
        else:
            sub = changed_text()
        if p.get('written_ts'):
            where = _('{} · last written {}', context='ChannelBackup').format(place_label(p), _fmt_time(p['written_ts']))
        else:
            where = _('{} · {}', context='ChannelBackup').format(place_label(p), _('Waiting to be written', context='ChannelBackup'))
        # track restore-lightning (plan v2 Р11; fix round 1, review A A2 — the coordinator's decision): only the stop
        # «diverged» leads to the restore page (design v2 §10: «расхождение» … «Посмотреть» → «Найдено»); a file of a
        # second device with this wallet is never imported from a «View» (the owner's rule §10 (1): do not overwrite,
        # warn) — its text says how to add its channels on purpose
        if err == 'diverged':
            buttons = [{'action': 'found', 'text': _('View', context='ChannelBackup'), 'place': p.get('id')}]
        elif err in STOPPED:
            buttons = []
        else:
            buttons = [{'action': 'savenow', 'text': _('Save now', context='ChannelBackup')}]
        return StateView(5, 'progress', title, [sub, where] + rollback_lines, buttons)
    if not written_outside:
        lines = [_('If this computer is lost, the funds in your channels can be lost.', context='ChannelBackup') if on_computer
                 else _('If the phone is lost, the funds in your channels can be lost.', context='ChannelBackup')]
        if store.get('shared_ts'):
            by_hand = _('Saved manually: {}', context='ChannelBackup') if on_computer \
                else _('Sent manually: {}', context='ChannelBackup')
            lines.append(by_hand.format(_fmt_time(store['shared_ts'])))
        notsent = manual_counts(store) and not package.ids <= {bytes.fromhex(x) for x in store.get('shared_ids') or []}
        if notsent:
            lines.append(_('The new channel has not been sent yet.', context='ChannelBackup'))
        for p in places:
            if on_this_device(p) and p.get('synced') is not True:
                only_here = _('The file “{}” is only on this computer.', context='ChannelBackup') if on_computer \
                    else _('The file “{}” is only on this phone.', context='ChannelBackup')
                lines.append(only_here.format(place_label(p)))
        button = ({'action': 'share', 'text': _('Share', context='ChannelBackup')} if notsent
                  else {'action': 'protect', 'text': _('Protect', context='ChannelBackup')})
        title = _('Backup only on this computer', context='ChannelBackup') if on_computer \
            else _('Backup only on this phone', context='ChannelBackup')
        return StateView(6, 'warn', title, lines, [button])
    unverified = [p for p in written_outside if p.get('id') not in verified]
    if unverified:
        return StateView(8, 'calm', _checking_text(unverified[0]), rollback_lines, [])
    first = written_outside[0]
    others = len(written) - 1
    name = place_label(first) if others <= 0 else ngettext(
        '{} and {} more place', '{} and {} more places', others, context='ChannelBackup').format(place_label(first), others)
    when = _('{} · {}', context='ChannelBackup').format(name, _fmt_time(first.get('written_ts')))
    return StateView(8, 'calm', _('Channel backup written', context='ChannelBackup'), [when] + rollback_lines, [])


def _failing_place_line(p: dict, node_name: Optional[Callable[[bytes], str]] = None,
                        note: Collection[str] = ()) -> Tuple[str, Optional[dict]]:
    """state 2 (review B F8): the line of the failing place and its button, by the kind of its error — "the wallet will
    retry" only for an error the wallet retries by itself; `node_name`: the {node} of a stop of rule (г), as state 5"""
    err, name = p.get('error'), place_label(p)
    if err in ('no_access', 'gone'):
        return (_noaccess_line(p, note),
                {'action': 'choose', 'text': _('Choose a place', context='ChannelBackup')})
    if err == 'unreadable':
        return (_('{}: this wallet cannot open the file, so it does not overwrite it by itself.',
                  context='ChannelBackup').format(name),
                {'action': 'rewrite', 'text': _('Write again', context='ChannelBackup'), 'place': p.get('id')})
    if err == 'other_node':  # BR-328 (plan v2 D5): with a behind channel, [card.state_ahead]
        return (_state_ahead_text(p, node_name) if p.get('error_cid') else _othernode_text(p),
                {'action': 'choose', 'text': _('Choose a place', context='ChannelBackup')})
    if err == 'diverged':
        return _('The backup place holds channels this wallet does not have. Writing is stopped so as not to erase '
                 'them.', context='ChannelBackup'), None
    if err == 'second_device' and p.get('error_cid'):  # BR-328 (plan v2 D5): S11
        return _state_ahead_text(p, node_name), None
    if err == 'second_device':
        return _('Another device with this wallet writes to {}. Nothing is overwritten. Its channels can be added '
                 'with “Get your Lightning funds back”.', context='ChannelBackup').format(name), None
    if err == 'state_ahead':
        return _state_ahead_text(p, node_name), None
    if err == 'state_conflict':
        return _state_conflict_text(p, node_name), None
    if is_cloud_place(p):  # BR-260 (plan v2 D2): a temporary error of the cloud — «Google Drive does not answer»
        return (_noaccess_line(dict(p, error='io')),
                {'action': 'retry', 'text': _('Retry', context='ChannelBackup')})
    return (_('{}: no access · the wallet will retry', context='ChannelBackup').format(name),
            {'action': 'retry', 'text': _('Retry', context='ChannelBackup')})


def _othernode_text(p: dict) -> str:
    return _('{} is written by the Lightning node of another device with the same seed. The wallet does not overwrite '
             'it: choose another file.', context='ChannelBackup').format(place_label(p))


def _failed_state(number: int, p: dict, node_name: Optional[Callable[[bytes], str]] = None,
                  note: Collection[str] = ()) -> StateView:
    err = p.get('error')
    if err == 'unreadable':
        return StateView(number, 'error', _('The backup file is damaged or not this wallet’s', context='ChannelBackup'),
                         [_('{}: this wallet cannot open the file, so it does not overwrite it by itself.',
                            context='ChannelBackup').format(place_label(p))],
                         [{'action': 'rewrite', 'text': _('Write again', context='ChannelBackup'), 'place': p.get('id')}])
    if err == 'other_node':  # BR-328 (plan v2 D5): with a behind channel, [card.state_ahead]
        line = _state_ahead_text(p, node_name) if p.get('error_cid') else _othernode_text(p)
        return StateView(number, 'error', _('No access to the backup place', context='ChannelBackup'), [line],
                         [{'action': 'choose', 'text': _('Choose a place', context='ChannelBackup')}])
    return StateView(number, 'error', _('No access to the backup place', context='ChannelBackup'),
                     [_noaccess_line(p, note)],
                     [{'action': 'choose', 'text': _('Choose a place', context='ChannelBackup')}])


def place_status_text(place: dict, package: Package, verified: Set[str], *, in_sheet: bool,
                      anchors: Optional[Dict[str, float]] = None, now: Optional[float] = None,
                      node_name: Optional[Callable[[bytes], str]] = None, note: Collection[str] = ()) -> str:
    """the line of a file under its name: in the sheet (opt.file.*) or in Settings (settings.file.*); BR-267: a place
    in its state grace (plan v2 D6) reads as written; BR-346: a place in the cloud in a build without a cloud — one line,
    whatever its stored state (it can be neither checked nor written here); BR-726: `note` — see
    QEChannelBackup.place_notes"""
    now = time.time() if now is None else now
    cloud = is_cloud_place(place)
    if cloud and no_cloud_in_build():
        return nocloud_line()
    if place.get('checking'):
        return _checking_text(place)
    err = place.get('error')
    if err == 'no_access' and cloud and 'unavailable' in note:
        return _above_last_written(_no_services_text(), place)
    if err in ('no_access', 'gone') and cloud:  # BR-260 (plan v2 D2): the same line in the sheet and in Settings
        text = (_('No access: the file in Google Drive was deleted', context='ChannelBackup') if err == 'gone'
                else _('No access: access to Google Drive was withdrawn', context='ChannelBackup'))
        return _with_last_written(text, place)
    if err in ('no_access', 'gone'):
        text = _('No access: the file was not found or is no longer allowed', context='ChannelBackup')
        text = _('Could not write to this file: {}', context='ChannelBackup').format(text) if in_sheet else text
        return _with_last_written(text, place)
    if err == 'unreadable':  # a place in the cloud: no other file to choose there (plan v2 N7) — the untick is the exit
        # BR-375 (bird's-eye v2 В-10, plan v2 D6): «another wallet» only for a file chosen in this edit; a place the wallet
        # already wrote reads as the card says (this wallet cannot open it: another wallet's, or a torn write)
        if in_sheet and not cloud and not place.get('existing'):
            return _('This file holds the backup of another wallet. Choose another file.', context='ChannelBackup')
        return _('{}: this wallet cannot open the file, so it does not overwrite it by itself.',
                 context='ChannelBackup').format(place_label(place))
    if err in ('other_node', 'second_device') and place.get('error_cid'):  # BR-328 (plan v2 D5): S11
        return _state_ahead_text(place, node_name)
    if err == 'other_node':
        return _('This file belongs to another device with the same seed. Choose another file.', context='ChannelBackup')
    if err == 'diverged':
        return _('The backup place holds channels this wallet does not have. Writing is stopped so as not to erase '
                 'them.', context='ChannelBackup')
    if err == 'second_device':
        return _('Another device with this wallet writes to {}. Nothing is overwritten. Its channels can be added '
                 'with “Get your Lightning funds back”.', context='ChannelBackup').format(place_label(place))
    if err == 'state_ahead':
        return _state_ahead_text(place, node_name)
    if err == 'state_conflict':
        return _state_conflict_text(place, node_name)
    if package.hash is None:
        return _('will be written when the first channel opens', context='ChannelBackup')
    if shown_written(place, package, verified, anchors, now):
        if place.get('id') not in verified:
            return _checking_text(place)
        ts = _fmt_time(place.get('written_ts'))
        return (_('written {}', context='ChannelBackup') if in_sheet
                else _('Written {}', context='ChannelBackup')).format(ts)
    if err in ('io', 'timeout'):  # BR-375 (design v2 §4.1, §7.2 (б)): behind → could not write; up to date → not checked
        if not _is_unchecked(place, package, verified, note):
            return _with_last_written(_('Could not write', context='ChannelBackup'), place)
        if 'missing' in note:  # BR-726: there was an answer
            return _above_last_written(unchecked_text(), place)
        return _with_last_written(_('Not checked: no answer', context='ChannelBackup'), place)
    if _is_unchecked(place, package, verified, note):  # BR-798: `package`: nobody asked the place
        return _above_last_written(unchecked_text(), place)
    return _('Waiting to be written', context='ChannelBackup')


def _with_last_written(text: str, place: dict) -> str:
    """BR-375 (design v2 §7.2): «<text> · last written T» when the place was ever written (the reused key)"""
    if not place.get('written_ts'):
        return text
    return _('{} · last written {}', context='ChannelBackup').format(text, _fmt_time(place.get('written_ts')))


def _above_last_written(sentence: str, place: dict) -> str:
    """BR-726: `sentence` ends with a full stop, so when the place was last written goes on a line of its own"""
    if not place.get('written_ts'):
        return sentence
    # (the label of the sheet «Where the backup is kept», under the key it has in the catalogue)
    return sentence + '\n' + _('{} · {}', context='ChannelBackup').format(
        _('Last written', context='ChannelBackup|'), _fmt_time(place.get('written_ts')))


def unticked_text() -> str:
    """BR-375 (design v2 §6.1): the line of a place unticked in this visit"""
    return _('Not used · tick to use it again', context='ChannelBackup')


# ------------------------------------------------------------------------------------------------- the API types

@dataclasses.dataclass(frozen=True)
class PlaceResult:
    ok: bool
    error: Optional[str] = None
    written_ts: Optional[int] = None
    # BR-722 (check of plan v2, E3): the place kept its stored refusal and this try learned nothing of it (no connection, no
    # answer) — never news, also in the first round of the process
    kept: bool = False


class WriteRound:
    """request_write's answer (plan v2 §2): package_ids is known once the round computed the package (round.done)"""

    def __init__(self, place_ids: Sequence[str]):
        self.place_ids = list(place_ids)
        self.package_ids = frozenset()  # type: FrozenSet[bytes]
        self.results = {pid: concurrent.futures.Future() for pid in self.place_ids}  # type: Dict[str, concurrent.futures.Future]
        self.done = concurrent.futures.Future()  # Dict[place_id, PlaceResult]
        self._lock = threading.Lock()
        for pid, fut in self.results.items():
            fut.add_done_callback(self._maybe_done)
        if not self.place_ids:
            self.done.set_result({})

    def resolve(self, place_id: str, result: PlaceResult) -> None:
        fut = self.results.get(place_id)
        if fut is not None and not fut.done():
            fut.set_result(result)

    def resolve_all(self, result: PlaceResult) -> None:
        for pid in self.place_ids:
            self.resolve(pid, result)

    def _maybe_done(self, _fut):
        with self._lock:
            if self.done.done() or not all(f.done() for f in self.results.values()):
                return
            self.done.set_result({pid: f.result() for pid, f in self.results.items()})


@dataclasses.dataclass
class _Job:
    purpose: str                          # 'write' | 'verify' | 'rewrite'
    text: Optional[str]                   # the package string (None: verify of a place without a package)
    hash: Optional[bytes]
    ids: FrozenSet[bytes]
    seq: int
    rounds: List[WriteRound] = dataclasses.field(default_factory=list)
    on_finished: List[Callable[[str, PlaceResult], None]] = dataclasses.field(default_factory=list)
    # BR-267 (plan v2 D10): the package's static hash and its states {channel id: ChannelStateSummary}; a job that has a
    # text and no states writes nothing (fail closed — rule (г) is never skipped by a job built without them)
    static_hash: Optional[bytes] = None
    states: Optional[Dict[bytes, Any]] = None
    # BR-299 (plan v2 D5): the judge's inputs — the channels this wallet holds, the carried records per channel, `known`
    live_ids: Optional[FrozenSet[bytes]] = None
    carried: Optional[Dict[bytes, Tuple[bytes, ...]]] = None
    known: Optional[Dict[bytes, Tuple[bytes, ...]]] = None
    # BR-773 (plan v1 D4, check E1): the package the text is of; None (a job made by hand): the judge is told of no closed channel
    package: Optional[Package] = None
    # BR-375 (plan v2 D10, re-check B2): the job's futures were answered — set once, under its writer's _cond, by whoever
    # answers first (the writer's _finish, or abandon() when the place left the store); the other answers nothing
    answered: bool = False
    # BR-470 (track backup-honest, plan v2 D4, check E8): this job's read-before-write was clean — our latest copy here (rule
    # (а)) or an excused sync lag; set by _execute before _place_written, which counts it
    clean: bool = False


class _IOStuck(Exception):
    """the writer was stopped while a provider's call still hung"""


# ------------------------------------------------------------------------------------------------- the writer

class _PlaceWriter:
    """one per place, a non-daemon thread; the slot holds the latest job (a newer one replaces a waiting one and takes
    its futures). The provider's call runs in a short daemon thread; while it hangs, no other call on this document
    starts (plan v2 Р-Е)."""

    def __init__(self, owner: 'QEChannelBackup', place_id: str):
        self.owner = owner
        self.place_id = place_id
        self._cond = threading.Condition()
        self._job = None  # type: Optional[_Job]
        self._running = None  # type: Optional[_Job]  # BR-375 (plan v2 D10): the job being executed (abandon() answers it)
        self._stop = False
        self._io_busy = False  # a provider's call is under way (maybe hung)
        self.io_calls = 0      # the provider's calls started (a cell reads it)
        self.thread = threading.Thread(target=self._run, name=f'channel-backup-{place_id}', daemon=False)
        self.thread.start()

    def submit(self, job: _Job) -> None:
        closed = False
        with self._cond:
            # BR-381 (track backup-honest, plan v2 D5a): a writer already stopped (its place left the store meanwhile — the
            # round took it before _commit popped it — or its wallet stops) never takes a job it will not run: answered now
            if self._stop:
                closed = not job.answered
                job.answered = True
            else:
                if self._job is not None:
                    job.rounds = self._job.rounds + job.rounds
                    job.on_finished = self._job.on_finished + job.on_finished
                    if self._job.purpose == 'rewrite' and job.purpose == 'write':
                        job.purpose = 'rewrite'
                self._job = job
                self._cond.notify()
        if closed:
            self._answer(job, self._closing_answer())

    def stop(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify()
            # BR-381 (plan v2 D5b): the job waiting in the slot is never run now — answered here (a submit between _commit's
            # abandon() and stop() lands there)
            waiting = self._claim_slot()
        self._answer_closing(waiting)

    def _claim_slot(self, *, running: bool = False) -> List[_Job]:
        """under _cond: the slot's job (and the running one) not answered yet, marked answered and taken out"""
        jobs = []
        for job in ((self._job, self._running) if running else (self._job,)):
            if job is not None and not job.answered:
                job.answered = True
                jobs.append(job)
        self._job = None
        return jobs

    def _answer_closing(self, jobs: List[_Job]) -> None:
        if not jobs:
            return
        result = self._closing_answer()
        for job in jobs:
            self._answer(job, result)

    def _closing_answer(self) -> PlaceResult:
        """BR-381 (plan v2 D5, check F12): the answer of a job a stopped writer will never run — computed outside _cond:
        `timeout` while the wallet stops (as request_write after stop), `gone` when the place left the store (as BR-379),
        else `io` — the place is still stored and this job wrote nothing to it. Not always a failure for the opening gate
        (review A N2): it decides by the store first, so when every stored place already holds the channel without an
        error (this one included, by an earlier write) it may send — lawful by the store rule (BR-369/E3: a written
        backup exists); otherwise this `io` counts as a failure"""
        try:
            if not self.owner.alive():
                return PlaceResult(False, 'timeout')
            if self.owner._place(self.place_id) is None:
                return PlaceResult(False, 'gone')
        except Exception:
            return PlaceResult(False, 'timeout')
        return PlaceResult(False, 'io')

    def _take(self) -> Optional[_Job]:
        with self._cond:
            while self._job is None and not self._stop:
                self._cond.wait()
            if self._stop:
                return None
            job, self._job = self._job, None
            self._running = job
            return job

    def busy(self) -> bool:
        with self._cond:
            return self._job is not None or (self._running is not None and not self._running.answered)

    def hands_out(self) -> bool:
        """a job that writes is waiting or under way; a check does not count: it finds the place as it should be, as a rule"""
        with self._cond:
            return any(j is not None and not j.answered and j.purpose != 'verify' for j in (self._job, self._running))

    def _newer_waiting(self) -> bool:
        with self._cond:
            return self._job is not None

    def _same_waiting(self, job: _Job) -> bool:
        """BR-794 (edit E5): every round hands out a job while the place is behind; one of the same package does not stop the job that
        runs, or a place whose read is slower than the rounds is never written"""
        with self._cond:
            return self._job is not None and (self._job.hash, self._job.purpose) == (job.hash, job.purpose)

    def _io(self, fn):
        """fn() in a daemon thread; waits for it; after IO_STALL reports the stall once; never starts a second call while
        one hangs; at stop returns without waiting (raises _IOStuck)"""
        box = {}
        done = threading.Event()
        docs = self.owner.documents

        def target():
            try:
                box['value'] = fn()
            except BaseException as e:
                box['error'] = e
            finally:
                done.set()
                docs.thread_done()

        with self._cond:
            self._io_busy = True
            self.io_calls += 1
        threading.Thread(target=target, name=f'channel-backup-io-{self.place_id}', daemon=True).start()
        stalled = False
        start = time.monotonic()
        while not done.wait(0.05):
            if self._stop:
                raise _IOStuck()
            if not stalled and time.monotonic() - start >= self.owner.io_stall:
                stalled = True
                self.owner._place_stalled(self.place_id)
        with self._cond:
            self._io_busy = False
        if 'error' in box:
            raise box['error']
        return box.get('value')

    def _run(self):
        try:
            while True:
                job = self._take()
                if job is None:
                    return
                try:
                    result = self._execute(job)
                except _IOStuck:
                    self._finish(job, PlaceResult(False, 'timeout'))
                    return
                except WalletStopped:
                    self._finish(job, PlaceResult(False, 'timeout'))
                    return
                except Exception as e:
                    _logger.exception(f'channel backup: the writer of {self.place_id}')
                    result = PlaceResult(False, 'io')
                    try:
                        self.owner._set_place_error(self.place_id, 'io')
                    except WalletStopped:
                        self._finish(job, result)
                        return
                if result is None:  # a newer job took over: its futures carry on
                    continue
                self._finish(job, result)
        finally:
            # BR-381 (plan v2 D5c, check F13): whatever ended this thread (stop, WalletStopped, an unexpected exception), it
            # takes no job any more and leaves none unanswered — the slot's and the running one
            with self._cond:
                self._stop = True
                left = self._claim_slot(running=True)
            self._answer_closing(left)
            self.owner._writer_ended(self)

    def abandon(self) -> None:
        """BR-375 (plan v2 D10): the place left the store while this writer lives on (an untick on the page, held until the
        page is left): its waiting and running jobs are answered `gone` at once — a round, its notification and the
        opening gate do not wait for a provider's call that may hang; the late result of that call answers nothing"""
        jobs = []
        with self._cond:
            for job in (self._job, self._running):
                if job is not None and not job.answered:
                    job.answered = True
                    jobs.append(job)
            self._job = None
        for job in jobs:
            self._answer(job, PlaceResult(False, 'gone'))

    def _claim(self, job: _Job) -> bool:
        with self._cond:
            if job.answered:
                return False
            job.answered = True
            return True

    def _finish(self, job: _Job, result: PlaceResult) -> None:
        if self._claim(job):
            self._answer(job, result)

    def _answer(self, job: _Job, result: PlaceResult) -> None:
        for r in job.rounds:
            r.resolve(self.place_id, result)
        for cb in job.on_finished:
            try:
                cb(self.place_id, result)
            except Exception:
                _logger.exception('channel backup: a finish callback')

    def _carry_over(self, job: _Job) -> None:
        """a newer job waits: it takes this one's futures (their answer is about a package at least as new)"""
        with self._cond:
            if self._job is not None and not job.answered:  # BR-375 (D10): an abandoned job has no futures to hand on
                self._job.rounds = job.rounds + self._job.rounds
                self._job.on_finished = job.on_finished + self._job.on_finished
                if job.purpose == 'rewrite' and self._job.purpose != 'rewrite':
                    self._job.purpose = 'rewrite'
                job.answered = True  # recheck n1: its futures are the newer job's now — nobody answers them through it

    def _ask_again(self, job: _Job) -> None:
        """BR-773 (check E1): nothing is written by this job: the store has something its package lacks. A round computes a new
        package AFTER this call — the coordinator alone makes packages and gives numbers, so that a larger number never stands on
        an older state of another channel — and what it answers for this place is this job's answer"""
        again = self.owner.request_write([self.place_id]).results.get(self.place_id)
        if not self._claim(job):
            return
        if again is None:
            self._answer(job, PlaceResult(False, 'gone'))
        else:
            again.add_done_callback(lambda fut: self._answer(job, fut.result()))

    def _doc_failed(self, e: Exception, step: str) -> PlaceResult:
        """a provider's refusal at `step` (read | write | read-back) → the place's error; an `io` names its step in the log
        (BR-470, plan v2 D7, recheck n5) — never the URI"""
        if getattr(e, 'opened', False):  # BR-801: the file was open for writing, so it is empty
            self.owner._note_seen(self.place_id, frozenset())
            self.owner._note_content(self.place_id, False)  # whatever was read there before the write
        error = 'gone' if isinstance(e, qesaf.DocumentGone) else (
            'no_access' if isinstance(e, qesaf.DocumentNoAccess) else 'io')
        if error == 'io':
            _logger.info(f'channel backup: place {self.place_id}: io at {step}')
        if not getattr(e, 'passing', False):
            # BR-728, BR-725 (track copy-heals, plan v2 D1, D2): a cause that may pass although it is told at once; a document not
            # found that is not confirmed yet; a provider that did not answer — on the read only (check E2): a document that was read
            # is there, whatever its write or its read-back says
            marks = {k: True for k, on in (('heals', getattr(e, 'heals', False)), ('unconfirmed', getattr(e, 'unconfirmed', False)),
                                           ('unanswered', step == 'read' and getattr(e, 'unanswered', False))) if on}
            recorded = self.owner._set_place_error(self.place_id, error, **marks)
            return (recorded if marks else None) or PlaceResult(False, error)
        # BR-722 (plan v2 D4): what a passing failure of the cloud means is decided where it is recorded
        recorded = self.owner._set_place_error(self.place_id, error, passing=True, connected=getattr(e, 'connected', False))
        return recorded or PlaceResult(False, error)  # None: the place left the store, nothing was recorded

    def _execute(self, job: _Job) -> Optional[PlaceResult]:
        owner = self.owner
        place = owner._place(self.place_id)
        if place is None:
            return PlaceResult(False, 'gone')
        if job.text is not None and job.states is None:  # BR-267 plan v2 D10 (E6, R4): fail closed, and say so
            owner._set_place_error(self.place_id, 'package')
            return PlaceResult(False, 'package')
        uri, failed_before = place['uri'], place.get('error')
        docs = owner.documents
        owner._bind_cloud(place)  # BR-368 (plan v2 D3′): the provider knows the place's account before the first call of this job
        try:
            data = self._io(lambda: docs.read(uri, MAX_READ))
        except (qesaf.DocumentGone, qesaf.DocumentNoAccess, qesaf.DocumentIOError) as e:
            return self._doc_failed(e, 'read')
        if self._newer_waiting() and not self._same_waiting(job):
            self._carry_over(job)
            return None
        try:
            reading = None if len(data) > MAX_READ else owner._read_place(data)
        except InvalidPassword:
            owner._set_place_error(self.place_id, 'locked')
            return PlaceResult(False, 'locked')
        store = owner._store()
        place = next((p for p in store['places'] if p['id'] == self.place_id), None)
        if place is None:
            return PlaceResult(False, 'gone')
        # the counter the file's number is compared with: the highest number this wallet gave out BEFORE the package
        # it is about to write (that one's number was reserved for it, plan v2 Р-С; no file can hold it yet unless
        # this wallet wrote this very package — same records, rule (а)) — so a second device's first number is seen
        counter = int(store['package_seq'] or 0)
        ours_already = place.get('written_seq') == job.seq or (
            reading is not None and reading.kind == 'records' and reading.hash == job.hash and reading.seq == job.seq)
        if job.seq and counter == job.seq and not ours_already:
            counter = job.seq - 1
        verdict = judge(reading, place, our_ids=job.ids, gone_ids=frozenset(bytes.fromhex(x) for x in store['gone_ids']),
                        node=owner.node_id(), package_seq=counter,
                        states=job.states if job.text is not None else None, live_ids=job.live_ids,
                        carried=job.carried if job.text is not None else None,
                        known=job.known if job.text is not None else None,
                        closed=job.package.closed if job.text is not None and job.package is not None else frozenset())
        owner._document_there(self.place_id)  # BR-725 (check of plan v2, E2): read and judged, whatever comes next
        owner._note_behind(verdict.behind)  # BR-328 (plan v2 D3): the core's mark BEFORE the place's text, every verdict
        owner._note_seen(self.place_id, None if reading is None else reading.ids if reading.kind == 'records' else (
            frozenset() if reading.kind == 'empty' else None))
        # BR-470 / BR-397 (track backup-honest, plan v2 D2-D4): an older copy of ours is a rollback — unless a document provider
        # lags behind our own recent write (D3); one case is one mark (D2); the write below goes on in every case
        rollback = is_rollback(reading, place, verdict)
        lag = rollback and is_sync_lag(reading, place, time.time())
        if rollback:
            owner._rollback_read(self.place_id, reading, place, lag)
        job.clean = bool(reading is not None and reading.kind == 'records' and verdict.ours_readable and (
            lag or (place.get('written_hash') and reading.hash.hex() == place['written_hash'])))
        # (a check answers for a place without an error only: another job's write may have failed since this one was made. The error it
        # had when this job began: a read that takes longer than IO_STALL leaves one itself)
        if job.purpose == 'verify' and not failed_before and reading is not None and reading.kind == 'records' \
                and verdict.ours_readable and place.get('written_hash') == reading.hash.hex() \
                and place.get('written_seq') == reading.seq:
            if place.get('rollback_open'):
                # review B N1 (plan v2 D2): the place holds our latest copy again — the write after the mark landed but
                # was not recorded (the wallet stopped in its read-back, the place left and came back): the case is over
                owner._close_rollback(self.place_id)
            owner._note_finished(self.place_id, uri, reading.hash)
            if place.get('error') != 'timeout':
                owner._place_verified(self.place_id)
                return PlaceResult(True, None, place.get('written_ts'))
            # (this very read left it, _place_stalled: it goes away below, where the place «holds it already», without a write)
        force = job.purpose == 'rewrite' and verdict.error == 'unreadable'
        if not verdict.write and not force:
            # BR-267 (plan v2 D5, E5): the channel and its node of a stop of rule (г), taken from the reading here,
            # before the store section (nothing of lnworker or gossip is read under the db's lock)
            owner._set_place_error(self.place_id, verdict.error,
                                   cid=verdict.channel.hex() if verdict.channel else None,
                                   node=verdict.node.hex() if verdict.node else None)
            return PlaceResult(False, verdict.error)
        if job.text is None:  # a verification without a package to write: nothing to do
            return PlaceResult(True, None, place.get('written_ts'))
        if verdict.kept and owner._keep_closed_states(verdict.kept, job.package):
            _logger.info(f'channel backup: place {self.place_id}: it knows more of a closed channel: kept, a new round')
            self._ask_again(job)
            return None
        # BR-267 (plan v2 D10, acceptance 5): a place the person removed meanwhile is not ours any more
        if self._stop or owner._place(self.place_id) is None:
            return PlaceResult(False, 'gone')
        if reading is not None and reading.kind == 'records' and reading.hash == job.hash \
                and owner._finished_here(self.place_id, uri, job.hash):
            # BR-801 (track calm-copy, plan v1 D6 + edit E3): the file is not emptied to write what it holds. This read is the read-back
            return PlaceResult(True, None, owner._place_written(self.place_id, job, found=reading.seq))
        if owner.open_until is not None and (place.get('error') or time.monotonic() > owner.open_until):
            return PlaceResult(False, 'timeout')  # the app quits: a write that nobody waits for, or no longer for sure, is not begun
        payload = (job.text + '\n').encode('ascii')
        owner._note_finished(self.place_id, uri, None)
        owner._note_content(self.place_id, reading is not None and reading.kind == 'records' and reading.hash == job.hash)
        try:
            self._io(lambda: docs.write_truncate(uri, payload))
        except (qesaf.DocumentGone, qesaf.DocumentNoAccess, qesaf.DocumentIOError) as e:
            return self._doc_failed(e, 'write')
        owner._note_finished(self.place_id, uri, job.hash)  # (kept when nothing answers below: the provider took the write and closed)
        owner._note_seen(self.place_id, job.ids)
        try:
            back = self._io(lambda: docs.read(uri, MAX_READ))
        except (qesaf.DocumentGone, qesaf.DocumentNoAccess, qesaf.DocumentIOError) as e:
            return self._doc_failed(e, 'read-back')
        if back != payload:
            _logger.info(f'channel backup: place {self.place_id}: io at mismatch (read back {len(back)} bytes, '
                         f'wrote {len(payload)})')
            owner._note_content(self.place_id, False)
            owner._note_finished(self.place_id, uri, None)  # it has an answer, and that is not our write
            owner._note_seen(self.place_id, None if back.strip() else frozenset())
            owner._set_place_error(self.place_id, 'io')
            return PlaceResult(False, 'io')
        ts = owner._place_written(self.place_id, job)
        return PlaceResult(True, None, ts)


# ------------------------------------------------------------------------------------------------- the object

class QEChannelBackup(QObject):
    """the channel backup of ONE loaded wallet (plan v2 Р-П): made by QEWallet at once, not lazily, so that a channel
    opened to a wallet that is not the current one is written too"""

    # every live object, held WEAKLY (the app's quit stops them all within ONE deadline, edit E4): a strong list kept
    # every wallet a QEWallet was ever made for alive (tests/test_daemon.py counts the wallets left in memory)
    _instances = weakref.WeakSet()

    changed = pyqtSignal()
    # BR-569: the notify of the state row (`state`, `stateNumber`): emitted with every `changed`, and alone when the
    # network map names a node the row showed by its key. Only the row listens: the opening gate listens to `changed`
    # (QEChannelGate._on_backup_changed evaluates every pending gate again), which a map event never emits
    stateChanged = pyqtSignal()
    _threadChanged = pyqtSignal()
    _mapChanged = pyqtSignal()
    shareRequested = pyqtSignal()
    dotsChanged = pyqtSignal()  # BR-729: rowDot, dotPlaces (with every `changed`, and a press alone)

    # the app sets it (qeapp.ElectrumQmlApplication): an object made by QEWallet starts its threads only then — a QEWallet
    # made by a cell does not leave non-daemon threads behind; the cells start the object they measure themselves
    autostart = False

    # the cells shorten these on the instance
    debounce = DEBOUNCE
    quiet = QUIET
    quiet_away = QUIET_AWAY
    hold_max = HOLD_MAX
    quit_wait = QUIT_WAIT
    io_stall = IO_STALL
    retry_delays = RETRY_TEMPORARY
    locked_poll = LOCKED_POLL

    def __init__(self, wallet: 'Abstract_Wallet', *, documents: Optional[qesaf.Documents] = None,
                 daemon_lookup: Optional[Callable[[], Any]] = None, start: Optional[bool] = None, parent=None):
        QObject.__init__(self, parent)
        self.wallet = wallet
        self.documents = documents or qesaf.get_documents()
        self._daemon_lookup = daemon_lookup
        self._path = wallet.storage.path if getattr(wallet, 'storage', None) else None
        self._lock = threading.RLock()
        self._dirty = threading.Event()
        self._stopping = threading.Event()
        self._requests = queue.Queue()
        self._writers = {}  # place_id -> _PlaceWriter
        self._writers_ended = set()
        self._cache = None  # (hash, seq, text) of the current package
        self._pending_seq = {}  # hash -> seq reserved (the counter grows once per new package)
        self._prev_round_ids = None  # edit E5: the package of the previous round (None: no round yet, the baseline)
        self._prev_live_ids = None   # edit E7: the live channels of the previous round
        self._prev_unfunded_ids = frozenset()  # restore-lightning Р15.3: the live channels never funded then
        self._verified = set()       # places verified in this process (edit E2)
        self._verified_at = {}       # place id -> monotonic time (memory only, edit E2)
        self._retry = {}             # place id -> (attempts, due monotonic)
        # BR-722 (track drive-offline, plan v2 D2, D6; check E4, E5), under self._lock: place id -> (counted refusals, monotonic
        # time of the last one; None: before this process); and the places whose refusal the dot has not told yet
        self._refused = {}           # type: Dict[str, Tuple[int, Optional[float]]]
        self._untold = set()         # type: Set[str]
        # BR-725 (track copy-heals, plan v2 D2), under self._lock: file place id -> the monotonic time its document was first not found
        self._missing = {}           # type: Dict[str, float]
        # BR-726, changed under self._lock, never stored: what the last look at a place told beyond its error (place_notes)
        self._notes = {}             # type: Dict[str, str]
        self._unwritten = set()      # type: Set[str]  # the places read since they last held our copy, which is not back yet
        # BR-801 (track calm-copy), under self._lock, never stored: place id -> (package hash, URI) of a write of ours that returned
        # without an error and nothing was written since (_finished_here); place id -> the channels its file holds as far as the last
        # look or write tells, empty: an empty file (seen_ids)
        self._finished = {}          # type: Dict[str, Tuple[bytes, str]]
        self._seen_ids = {}          # type: Dict[str, FrozenSet[bytes]]
        # BR-798: the places whose refusal by Play services was told and that only did not answer since
        self._services = set()       # type: Set[str]
        # BR-727 (plan v2 D4): called after a place's write or error is in the store, on the writer's thread, maybe under self._lock: a
        # listener only posts its work elsewhere (QEChannelGate; not the Qt signal — its queue stands while Android has the app away)
        self.recorded_listeners = []  # type: List[Callable[[], None]]
        # BR-729 (track channels-dot): where the dot of the Channels tab leads — the backup's row on the tab and the places on its
        # page. Memory of the running app only, never stored. Changed together with the store's `dot` (inside its section) under a
        # leaf lock: nothing else is locked while it is held
        self._dots_lock = threading.Lock()
        self._row_seen = False       # the tab put the button's dot out, the row was not pressed since
        self._row_pressed = False    # the row was pressed while the button's dot is still lit (the page opened past the tab)
        # the places that lit it; after a start with a stored dot: those that refuse
        st = self._store()
        self._lit_places = frozenset(p['id'] for p in st['places'] if st['dot'] and p.get('error') in FAILED)
        self._err_hash = {}          # place id -> (package hash, _live_rev) its error was found with
        # track carry-harden (plan v1 D4, BR-338 E1): place id -> the `known` its last submitted job was judged with
        # (the coordinator thread only: _round → _due)
        self._due_known = {}
        self._due_closed = {}  # BR-773 (plan v1 D5): the same for `closed`
        self._resched = threading.Event()
        self._stalled = set()
        self._locked = False
        self._first_round_done = False
        self._package = None         # type: Optional[Package]
        self._draft = None
        # BR-375 (plan v2 D1′): the existing file places unticked in this visit of the page / sheet — id → the stored
        # record at the untick (the ONE source of a returned place, D2) — and the visit's row order (ids). Outside _draft,
        # which every apply of the page rebuilds; memory only, never stored; cleared when the visit ends (_clear_unticked)
        self._unticked = {}  # type: Dict[str, dict]
        self._visit = []     # type: List[str]
        self._share_pending = None
        self._follows_state = False
        self._round_seq = 0
        self.rounds_run = 0          # (a cell reads it)
        # BR-267 (track state-write, plan v2): everything the listener reads exists BEFORE register_callback (D8, E4)
        self._calm_seen = {}         # channel id -> calm at its last event (the asyncio thread only)
        self._urgent = threading.Event()  # a channel left calm: the next round without the pause
        # BR-794 (track calm-copy, D1, D2, D4): what the last package said of each channel, and since when a record waits — the
        # coordinator's thread only; the channel's (calm, ctn, revocation index) at its last event and the time it last changed —
        # written on the asyncio thread; a counter of the live states' changes, read by the writers
        self._given = {}             # type: Dict[bytes, ChannelStateRecord]
        self._given_hash = None      # type: Optional[bytes]
        self._hold_since = None      # type: Optional[float]
        self._changed = {}           # type: Dict[bytes, Tuple[tuple, float]]
        self._live_keys = {}         # type: Dict[bytes, tuple]
        self._live_rev = 0
        self._again_at = None        # type: Optional[float]  # monotonic: the next round by itself (the end of the hold)
        self._raised = 0             # the rounds that raised in a row
        # the leaves of the app (_note_away): counted by the GUI thread; the last one a round read, and the last one whose round handed
        # its jobs out (the coordinator). Nothing is cleared, so a leave that comes meanwhile, or whose round raises, is not lost
        self._leaves = 0
        self._leaves_read = 0
        self._leaves_out = 0
        self._away = False
        self._in_round = False       # (read by the quit on a computer only: _has_an_event, _is_handing_out)
        self.open_until = None       # type: Optional[float]  # monotonic: the app quits; no write begins after it (_quit)
        self._stamps = {}            # channel id -> (ctn, kind, saved_at) of the last round (rebound, never mutated; D4)
        self._stamp_seed = self._seed_stamps()  # (channel id, ctn, kind) -> the earliest saved_at the places hold (R5)
        self._anchors = {}           # place id -> when it fell behind in the channel states (D6; leaf lock, R6)
        self._anchor_lock = threading.Lock()
        self._share_cache = None     # (static hash, seq, text) of «Share» (D9)
        self._share_pending_seq = {}
        self._grace_timer = None     # a QTimer of the GUI thread (D6)
        self.grace_timer_threads = []  # the QThreads the grace timer was made on (a cell reads it)
        self._threadChanged.connect(self._on_thread_changed, Qt.ConnectionType.QueuedConnection)
        # BR-569 (review F1): the state row as its readers were last told it — set by the first read after a notification
        # and by a map event that notifies; None: no read since the last `changed`. Never by every read: a page read while
        # the map loads (the name already there) would hide the change from a row told the key
        self._shown_state = None
        # one slot of the GUI thread drops the row and then notifies — `changed` comes on the GUI thread (direct) and from
        # another thread (record_shared on the asyncio thread: queued), the drop always BEFORE the readers read again
        self.changed.connect(self._on_changed_state)
        self._mapChanged.connect(self._on_map_changed, Qt.ConnectionType.QueuedConnection)
        # plain callbacks of the core's events (asyncio thread); the registry keeps weak references: held here
        self._cb_channel = self._on_channel_event
        self._cb_channels_updated = self._on_channels_updated_event
        register_callback(self._cb_channel, ['channel'])
        # track carry-harden (plan v1 D3, BR-338 F13): the core's own event after a stored carry fact changed (a proof, a
        # merge) — the same handler; a dedicated name, so that no other listener of channels_updated runs for it
        register_callback(self._cb_channels_updated, ['channels_updated', 'saved_state_carry'])
        # BR-569 (as BR-559 for the channel list): the network map is read from disk after the start and grows while it
        # syncs; a node the state row named by its key may get its name then
        self._cb_map = self._on_map_event
        register_callback(self._cb_map, ['gossip_db_loaded', 'ln_gossip_sync_progress'])
        self._coordinator = None
        QEChannelBackup._instances.add(self)
        self._package = self._compute_package_here()
        if start if start is not None else QEChannelBackup.autostart:
            self.start()

    # --- life ---

    def start(self):
        if self._coordinator is None:
            self._follow_app_state()
            self._coordinator = threading.Thread(target=self._run_coordinator, name='channel-backup', daemon=False)
            self._coordinator.start()
            self._dirty.set()

    def alive(self) -> bool:
        """edit E3: the wallet still runs AND the daemon still holds this very wallet (a delete or a rename pops it from
        the daemon before it stops it)"""
        if self._stopping.is_set():
            return False
        if self._path is None:  # no file: only the Lightning check (the daemon holds wallets by their path)
            return getattr(self.wallet, 'lnworker', None) is not None
        return wallet_alive(self.wallet, self._path, self._daemon_lookup)

    def stop(self, *, join: float = 0.0) -> None:
        """no new round, no write; the writers end at once even with a hung provider call (edit E4)"""
        if self._stopping.is_set() and join <= 0:
            return
        self._stopping.set()
        self._dirty.set()
        try:
            unregister_callback(self._cb_channel)
            unregister_callback(self._cb_channels_updated)
            unregister_callback(self._cb_map)
        except Exception:
            pass
        with self._lock:
            writers = list(self._writers.values())
        for w in writers:
            w.stop()
        if join > 0:
            deadline = time.monotonic() + join
            for t in [self._coordinator] + [w.thread for w in writers]:
                if t is not None and t is not threading.current_thread():
                    t.join(max(0.0, deadline - time.monotonic()))
        QEChannelBackup._instances.discard(self)

    @classmethod
    def stop_all(cls, deadline: float = STOP_DEADLINE) -> None:
        """the app's quit: every object stopped, ONE deadline for all the joins (edit E4). BR-794 (fix round 1): the quit is a leave of
        the app: a wallet in which a record waits, or is on its way to a place, makes one round first, and its places without an error are
        waited for, `quit_wait` at most for all wallets together, inside `deadline`. Neither: not a round, not a moment.
        Not covered: a quit in the pause after the last event (DEBOUNCE: no round has seen the calm state yet), and one wallet that is
        unloaded while the app goes on (stop()). On a computer the pause is covered: there an event that no round has seen, or that came
        during one, makes the wallet wait too (_has_an_event), and a round that ends without a package does not hold the quit
        (_settle_leaves); and both limits are longer (QUIT_WAIT_ON_COMPUTER)"""
        objects = list(cls._instances)
        start = time.monotonic()
        longer = QUIT_WAIT_ON_COMPUTER - QUIT_WAIT if platurum_messages.on_computer() else 0.0
        end, until = start + deadline + longer, start + min(cls.quit_wait, deadline) + longer
        # read in the order the work goes, from the event to the writer: what ends meanwhile is seen at the next step
        with_event = [o for o in objects if o._coordinator is not None and not o._stopping.is_set() and o._has_an_event()]
        waiting = [o for o in objects if o._coordinator is not None and not o._stopping.is_set()
                   and (o._again_at is not None or o._has_jobs())]
        waiting += [o for o in with_event if o not in waiting]
        for o in objects:
            if o in waiting:
                o.open_until = until - QUIT_NO_OPEN
                o._leave()
            else:
                o.stop()
        while time.monotonic() < until and any(o._is_handing_out() for o in waiting):
            time.sleep(0.02)
        if waiting:
            _logger.info(f'channel backup: the quit: {len(waiting)} wallets had something to hand out, '
                         f'{sum(o._is_handing_out() for o in waiting)} not done, {time.monotonic() - start:.1f} s')
        for o in waiting:
            o.stop()
        for o in objects:
            with o._lock:
                writers = list(o._writers.values())
            for t in [o._coordinator] + [w.thread for w in writers]:
                if t is not None and t is not threading.current_thread():
                    t.join(max(0.0, end - time.monotonic()))

    def _has_an_event(self) -> bool:
        """on a computer: an event waits for its round, or a round is under way"""
        return platurum_messages.on_computer() and (self._dirty.is_set() or self._in_round) and not self.nokeys()

    def _settle_leaves(self, leaves: int) -> None:
        """the end of a round, whatever its end; `leaves`: those counted when it began. While the app quits on a computer, a round answers
        these and no other: one that handed nothing out (no package, it raised) as well, for the next one would come after the quit;
        and never a leave during it, which may tell of an event the round did not see (it looks at the channels first, at the counter
        later)"""
        if platurum_messages.on_computer() and self.open_until is not None and self._leaves_out != leaves:
            self._leaves_read = self._leaves_out = leaves

    def _is_handing_out(self) -> bool:
        """the round of the last leave is not out yet, or a place without an error still has a job (one that fails gets its error).
        On a computer also while a round is under way: one that has nothing to write counts a leave that came during it as answered, and
        takes that back only at its very end (_settle_leaves), which may wait for the wallet's file on a busy disk. Asked before the
        counters: the round may put them right a moment later"""
        if platurum_messages.on_computer() and self._in_round:
            return True
        if not self._coordinator.is_alive():
            return False
        return self._leaves_out != self._leaves or self._has_jobs()

    def _has_jobs(self) -> bool:
        good = {p['id'] for p in self._store()['places'] if not p.get('error')}
        with self._lock:
            writers = [w for pid, w in self._writers.items() if pid in good]
        return any(w.hands_out() for w in writers)

    def threads(self) -> List[threading.Thread]:
        with self._lock:
            return [t for t in [self._coordinator] + [w.thread for w in self._writers.values()] if t is not None]

    # --- the db ---

    def _store(self) -> dict:
        return load_store(self.wallet.db)

    def _update(self, fn):
        return update_store(self.wallet.db, fn, wallet=self.wallet, alive=self.alive)

    def _place(self, place_id: str) -> Optional[dict]:
        return next((p for p in self._store()['places'] if p['id'] == place_id), None)

    # --- facts of the wallet ---

    @property
    def lnworker(self):
        return self.wallet.lnworker

    def nokeys(self) -> bool:
        lw = self.lnworker
        return lw is None or not lw.channel_backups_are_private()

    def node_id(self) -> bytes:
        return self.lnworker.node_keypair.pubkey

    def _read_place(self, data: bytes):
        return self.lnworker.read_channel_backup_place(data)

    @staticmethod
    def _mined(height_info) -> bool:
        """a stored (txid, height, timestamp) of a transaction the wallet saw mined"""
        return bool(height_info) and int(height_info[1] or 0) > 0

    @classmethod
    def finished_for_good(cls, chan) -> bool:
        """track restore-lightning, plan v2 Р15 (F1): a REDEEMED channel is a tombstone only when the wallet SAW it
        finish — its closing mined (the funding output spent), or, for a live channel, a proven double spend of its
        funding inputs (update_unfunded_state). An import before the history sync never gets here (Р15.1)."""
        if chan.get_state() != ChannelState.REDEEMED:
            return False
        if cls._mined(chan.get_closing_height()):
            return True
        return not chan.is_backup() and bool(chan.storage.get('funding_inputs'))

    def _package_facts(self, with_states: bool = True):
        """(records, live ids, live ids finished for good, incoming live ids, own live ids, live ids never funded,
        state records, carry, ids closed on the chain) — on the thread that may read the core's channels (the asyncio loop, or
        the GUI thread for the first look). BR-267 (plan v2 D2, E11): the state records [(channel id, ChannelStateRecord)] of the live channels
        the package carries; with_states=False (the GUI thread's first look, fork 5): None. BR-299 (plan v2 D3, D4):
        carry — (ids, records, known) of field 5 from the core, asked only with states; else None. Track carry-harden
        (plan v1 D2, BR-337 R-CARRY-DOWNGRADE): asked in every round; while CARRY_STATES is off (the module global, read
        here at each call) only `known` is handed on — (no ids, no records, known): the judge's input, nothing written,
        the package and its hash the base's"""
        lw = self.lnworker
        records = lw.wallet_channel_backup_records()
        live = lw.channels
        finished = frozenset(cid for cid, c in live.items() if self.finished_for_good(c))
        open_states = (ChannelState.OPENING, ChannelState.FUNDED, ChannelState.OPEN)
        incoming = frozenset(cid for cid, c in live.items() if not c.is_initiator() and c.get_state() in open_states)
        own = frozenset(cid for cid, c in live.items() if c.is_initiator() and c.get_state() != ChannelState.REDEEMED)
        unfunded = frozenset(cid for cid, c in live.items()
                             if c.get_state() in (ChannelState.PREOPENING, ChannelState.OPENING)
                             and not self._mined(c.storage.get('funding_height')))
        states = None
        carry = None
        closed = frozenset()
        if with_states:
            states = lw.wallet_channel_state_records(frozenset(cid for cid, _r in records), self._saved_at_for)
            carry = lw.wallet_carried_state_records(frozenset(cid for cid, _r in records))
            if not CARRY_STATES:
                carry = (frozenset(), (), carry[2])
            closed = lw.channels_closed_on_chain(frozenset(cid for cid, _r in records))  # BR-773 (plan v1 D2)
        return records, frozenset(live), finished, incoming, own, unfunded, states, carry, closed

    def _saved_at_for(self, cid: bytes, ctn: int, kind: str) -> int:
        """Б2 (plan v2 D4, R5): the time a (ctn, kind) pair of a channel was first put together — the last round's, else
        the earliest one a place holds, else now"""
        stamp = self._stamps.get(cid)
        if stamp is not None and stamp[0] == ctn and stamp[1] == kind:
            return int(stamp[2])
        seed = self._stamp_seed.get((cid, ctn, kind))
        if seed is not None:
            return int(seed)
        return int(time.time())

    def _seed_stamps(self) -> Dict[Tuple[bytes, int, str], int]:
        """(channel id, ctn, kind) -> the earliest saved_at of that pair in the places' valid written_state (R5)"""
        seed = {}
        try:
            places = self._store()['places']
        except Exception:
            return seed
        for p in places:
            ws = valid_written_state(p)
            for cid_hex, pair in ((ws or {}).get('states') or {}).items():
                try:
                    key = (bytes.fromhex(cid_hex), int(pair[0]), str(pair[1]))
                    ts = int(pair[2])
                except Exception:
                    continue
                if key not in seed or ts < seed[key]:
                    seed[key] = ts
        return seed

    def _compute_package_here(self) -> Package:
        try:
            records, live, _fin, incoming, own, _unf, _st, _carry, _closed = self._package_facts(with_states=False)
            gone = self._store()['gone_ids']
        except Exception:
            return Package(None, frozenset(), frozenset(), frozenset(), 0)
        return self._package_of(records, incoming, own, gone, live_ids=live)  # F9: the line before the first round

    @staticmethod
    def _package_of(records, incoming, own, gone=(), states=None, *, carry=None, live_ids=None, closed=frozenset(),
                    closed_states=None) -> Package:
        """the package of these records; its tombstones: `gone` (hex or bytes) minus its own records (plan v2 Р4);
        BR-267 (plan v2 D3): `states` — [(channel id, ChannelStateRecord)] or None (not computed).
        BR-299 (plan v2 D2, D4): `carry` — (ids, records, known) of field 5, or None (CARRY_STATES off: the package of
        before); `live_ids` — the channels this wallet holds.
        BR-773 (plan v1 D3): `closed` — see Package; `closed_states` {channel id: record} — what a place knew better of a closed
        channel: it goes in with our own record of it, also while the closing is not proven (a start before the chain is
        looked at, a reorganisation): the places hold it already"""
        ids = frozenset(cid for cid, _r in records)
        tombstones = frozenset(bytes.fromhex(x) if isinstance(x, str) else bytes(x) for x in gone) - ids
        static = channel_backup_package_hash([r for _cid, r in records], tombstones) if records else None
        live_ids = frozenset(live_ids) if live_ids is not None else None
        if states is None:
            return Package(static, ids, frozenset(incoming) & ids, frozenset(own) & ids, len(records), tombstones,
                           live_ids=live_ids)
        better = {cid: rec for cid, rec in (closed_states or {}).items() if cid in ids and adds_to(rec, dict(states).get(cid))}
        if better:
            own_states = dict(states)
            states = sorted({**own_states, **{cid: closed_channel_record(rec, own_states.get(cid))
                                              for cid, rec in better.items()}}.items())
        state_bytes = tuple(r.to_bytes() for _cid, r in states)
        carried_ids, carried_bytes, carried, known = frozenset(), (), None, None
        if carry is not None:
            carried_ids, carried_bytes, known = frozenset(carry[0]), tuple(carry[1]), dict(carry[2])
            carried = {cid: () for cid in carried_ids}
            for raw in carried_bytes:
                cid = ChannelStateRecord.from_bytes(raw).channel_id
                carried[cid] = carried[cid] + (raw,)
        h = channel_backup_package_hash([r for _cid, r in records], tombstones, state_bytes, carried_ids,
                                        carried_bytes) if records else None
        return Package(h, ids, frozenset(incoming) & ids, frozenset(own) & ids, len(records), tombstones,
                       static_hash=static, states={cid: r.summary() for cid, r in states}, state_bytes=state_bytes,
                       live_ids=live_ids, carried_ids=carried_ids, carried_bytes=carried_bytes, carried=carried,
                       known=known, closed=frozenset(closed) & ids)

    def _keep_closed_states(self, kept, package: Package) -> bool:
        """BR-773 (plan v1 D3 + check E2), a writer's thread: a place's records of channels closed on the chain (Verdict.kept) go
        into the store where they have a larger ctn or more secrets than `package`. True: they do, so that package must not be
        written over them. Nothing here is logged: the records carry the other node's revocation secrets"""
        ours = {r.channel_id: r for r in map(ChannelStateRecord.from_bytes, package.state_bytes)}
        news = [r for r in (ChannelStateRecord.from_bytes(raw) for _cid, raw in kept) if adds_to(r, ours.get(r.channel_id))]
        if not news:
            return False
        now = int(time.time())  # Б2: when the pair (ctn, final) was first put together

        def fn(st):
            stored = kept_closed_states(st)
            st['closed_states'] = dict(st.get('closed_states') or {})
            for record in news:
                cid = record.channel_id
                if adds_to(record, stored.get(cid)):  # (another place's writer may have stored it meanwhile)
                    record = closed_channel_record(closed_channel_record(record, ours.get(cid)), stored.get(cid))
                    st['closed_states'][cid.hex()] = dataclasses.replace(record, saved_at=now).to_bytes().hex()
        self._update(fn)
        return True

    # --- events (asyncio thread) ---

    def _on_channel_event(self, wallet, chan) -> None:
        if wallet is not self.wallet or self._stopping.is_set():
            return
        try:
            # edit E7: the listener path of imports; track restore-lightning (plan v2 Р15.2): only a backup the wallet saw
            # finish (its closing mined) — never one an import before the history sync left unfunded
            if chan.is_backup() and self.finished_for_good(chan):
                cid = chan.channel_id.hex()
                def fn(store):
                    if cid not in store['gone_ids']:
                        store['gone_ids'].append(cid)
                self._update(fn)
            elif not chan.is_backup():
                # BR-267 (plan v2 D8): this runs SYNCHRONOUSLY inside the core's save_channel (lnpeer before sending
                # commitment_signed, and between the revoke and revoke_and_ack): only cheap reads, inside this try —
                # nothing raised here may abort the core. A channel that left calm: the next round without the pause.
                calm = chan.is_calm(signature=False)
                was = self._calm_seen.get(chan.channel_id, True)
                self._calm_seen[chan.channel_id] = calm
                if was and not calm:
                    self._urgent.set()
                # BR-794 (edit E1): when the state changed, not when the last event came: the core tells of a channel also when its
                # peer is gone or back, and an app that was left closes its peers a moment before Android freezes it
                key = calm, chan.get_latest_ctn(LOCAL), int(chan.revocation_store.storage['index'])
                if self._changed.get(chan.channel_id, (None,))[0] != key:
                    self._changed[chan.channel_id] = key, time.monotonic()
        except WalletStopped:
            return
        except Exception:
            _logger.exception('channel backup: a channel event')
        self._dirty.set()

    def _on_channels_updated_event(self, wallet) -> None:
        if wallet is self.wallet and not self._stopping.is_set():
            self._dirty.set()

    # --- the coordinator ---

    def _run_coordinator(self):
        try:
            first = True
            while not self._stopping.is_set():
                try:  # review A N6: nothing outside a round may end the coordinator for the whole process
                    timeout = self._next_wake()
                except Exception:
                    _logger.exception('channel backup: the next wake')
                    timeout = min(self.retry_delays)
                woke = self._wait(timeout)
                if self._stopping.is_set():
                    break
                if woke == 'resched':
                    continue
                if woke == 'dirty' and not first and self._requests.empty() and not self._urgent.is_set():
                    # the pause after an event (a burst is one round); a request does not wait, nor a channel that
                    # left calm (BR-267, plan v2 D8) — also one that leaves it during the pause
                    if self._debounce_wait():
                        break
                self._in_round = True  # before the event is taken: one of the two always tells of it
                self._dirty.clear()
                self._urgent.clear()  # before the compute (E8): an urgent event during the round makes the next urgent
                first = False
                leaves = self._leaves
                try:
                    self._round()
                    self._raised = 0
                except WalletStopped:
                    break
                except Exception:
                    _logger.exception('channel backup: a round')
                    self._reschedule_overdue()
                    # BR-794 (edit E4): what it had to hand out is not lost: it comes again by itself, later each time it raises in a
                    # row. Only this wake is put off: an event, a request and the leave of the app start a round as ever
                    self._again_at = time.monotonic() + self.retry_delays[min(self._raised, len(self.retry_delays) - 1)]
                    self._raised += 1
                finally:
                    self._settle_leaves(leaves)
                    self._in_round = False
        finally:
            for r, _pids, _f in self._drain_requests():
                r.resolve_all(PlaceResult(False, 'timeout'))
            with self._lock:
                writers = list(self._writers.values())
            for w in writers:
                w.stop()

    def _debounce_wait(self) -> bool:
        """the pause after an event; ends early on a request or an urgent event; True when the object stops"""
        end = time.monotonic() + self.debounce
        while True:
            if self._stopping.is_set():
                return True
            if self._urgent.is_set() or not self._requests.empty():
                return False
            left = end - time.monotonic()
            if left <= 0:
                return self._stopping.is_set()
            self._urgent.wait(min(0.05, left))

    def _wait(self, timeout: Optional[float]) -> str:
        """'dirty' (an event or a request), 'resched' (only the schedule changed) or 'due' (a retry is due)"""
        end = None if timeout is None else time.monotonic() + timeout
        next_look = time.monotonic() + 1.0
        while True:
            if time.monotonic() >= next_look:  # a wallet stopped without stop() (edit E3): the coordinator ends too
                next_look = time.monotonic() + 1.0
                if not self.alive():
                    self._stopping.set()
            if self._stopping.is_set():
                return 'stop'
            if self._dirty.is_set():
                return 'dirty'
            if self._resched.is_set():
                self._resched.clear()
                return 'resched'
            left = None if end is None else end - time.monotonic()
            if left is not None and left <= 0:
                return 'due'
            self._dirty.wait(0.05 if left is None else min(0.05, left))

    def _drain_requests(self) -> List[Tuple[WriteRound, Optional[Set[str]], bool]]:
        out = []
        while True:
            try:
                out.append(self._requests.get_nowait())
            except queue.Empty:
                return out

    def _next_wake(self) -> Optional[float]:
        now = time.monotonic()
        # writer threads add and pop entries: a copy made in one C call (no Python code runs during it) first
        dues = [due for _n, due in list(self._retry.values())]
        if self._locked:
            dues.append(now + self.locked_poll)
        if self._again_at is not None:
            dues.append(self._again_at)
        if not dues:
            return None
        return max(0.0, min(dues) - now)

    def _compute_on_loop(self):
        loop = get_asyncio_loop()
        async def compute():
            return self._package_facts()
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            return self._package_facts()
        return asyncio.run_coroutine_threadsafe(compute(), loop).result(timeout=PACKAGE_WAIT)

    def _round(self) -> None:
        requests = self._drain_requests()
        if not self.alive():
            raise WalletStopped()
        self.rounds_run += 1
        store = self._store()
        places = list(store['places'])  # BR-260 (plan v1 D3): every place; its URI decides who serves it
        # BR-379 (track drive-account, plan v2 D7(b)′): an id the request asked for (explicitly, or every place stored at its call)
        # that left the store before this round is answered `gone` now — no job of this round will answer it
        stored_ids = {p['id'] for p in places}
        for r, _pids, _f in requests:
            for pid in r.place_ids:
                if pid not in stored_ids:
                    r.resolve(pid, PlaceResult(False, 'gone'))
        explicit = set()
        rewrite = set()
        for r, pids, force in requests:
            explicit |= set(pids if pids is not None else [p['id'] for p in places])
            if force:
                rewrite |= set(pids or [])
        if self.nokeys():
            for r, _pids, _f in requests:
                r.resolve_all(PlaceResult(False, 'nokeys'))
            self._again_at = None
            self._signal()
            return
        try:
            records, live, finished, incoming, own, unfunded, states, carry, closed = self._compute_on_loop()
        except Exception as e:
            _logger.warning(f'channel backup: no package this round: {type(e).__name__}')  # never the whole object
            # BR-267 (plan v2 D2, E3 + R2): nothing is written, so no place may read "written" — a place without an
            # error or with a temporary one gets 'package' (its retry is scheduled there); a PERMANENT error stays
            self._again_at = None  # (BR-794: the retry of a place brings the next round, what waits is looked at again there)
            for p in places:
                if not p.get('error') or p.get('error') in TEMPORARY:
                    try:
                        self._set_place_error(p['id'], 'package')
                    except WalletStopped:
                        raise
                    except Exception:
                        _logger.exception('channel backup: marking a place')
            self._reschedule_overdue()
            for r, _pids, _f in requests:
                r.resolve_all(PlaceResult(False, 'package'))
            self._signal()
            return
        record_ids = frozenset(cid for cid, _r in records)
        own_in_package = frozenset(own) & record_ids
        # edit E7 + track restore-lightning (plan v2 Р15.3): the live ids finished for good, and the ids that left
        # _channels while they were never funded (a funding timeout, a cancelled opening); a REDEEMED channel the
        # wallet did not see finish is no tombstone
        gone_now = set(finished)
        if self._prev_live_ids is not None:
            gone_now |= set((self._prev_live_ids - live) & self._prev_unfunded_ids)
        self._prev_live_ids = live
        self._prev_unfunded_ids = unfunded

        def fn(st):
            for cid in sorted(gone_now):
                if cid.hex() not in st['gone_ids']:
                    st['gone_ids'].append(cid.hex())
            if st['restore'] == 'pending' and own_in_package:  # Д7: an own channel never waits on the mark
                st['restore'] = 'skipped'
            for cid_hex in left:
                st['closed_states'].pop(cid_hex, None)
            if left and not st['closed_states']:
                st.pop('closed_states')
        # BR-773 (plan v1 D3): a kept record goes when its channel leaves the package (REDEEMED, removed)
        left = set(store.get('closed_states') or {}) - {cid.hex() for cid in record_ids}
        if gone_now or left or (store['restore'] == 'pending' and own_in_package):
            self._update(fn)
            store = self._store()
        # ONE snapshot of the store for the hash and the tombstones of this round's package (plan v2 Р4, F8)
        def package_with(said) -> Package:
            return self._package_of(records, incoming, own, store['gone_ids'], said, carry=carry, live_ids=live, closed=closed,
                                    closed_states=kept_closed_states(store))
        now = time.monotonic()
        said, waiting = self._said(states or [], closed, now)
        package = package_with(said)
        if waiting and (package.hash != self._given_hash or any(
                p['id'] in explicit and (p.get('error') or p.get('written_hash') != package.hash.hex()) for p in places)):
            # BR-794 (plan v1 D3): it is written anyway (another channel, a request for a place that lacks it): with the newest secrets
            live_states = dict(states)
            said = [(cid, _as_stale(live_states[cid], r) if cid in waiting else r) for cid, r in said]
            waiting = {cid for cid, r in said if cid in waiting and _state_key(r) != _state_key(live_states[cid])}
            package = package_with(said)
        self._given, self._given_hash = dict(said), package.hash
        again_at = self._hold_ends(states or [], waiting, now)
        self._package = package
        # BR-267: the stamps of this round's pairs (rebound, D4) and when each place fell behind in the states (D6)
        self._stamps = {cid: (s.ctn, s.kind, s.saved_at) for cid, s in (package.states or {}).items()}
        self._update_anchors(places, package)
        new_incoming = frozenset()
        if self._prev_round_ids is not None:  # edit E5: the first round after a load is the baseline
            new_incoming = package.incoming_ids - self._prev_round_ids
        self._prev_round_ids = package.ids
        for r, _pids, _f in requests:
            r.package_ids = package.ids
        if store['restore'] == 'pending':
            for r, _pids, _f in requests:
                r.resolve_all(PlaceResult(False, 'restore_pending'))
            self._first_round_done = True
            self._handed_out(again_at)
            self._signal()
            return
        if package.hash is None:
            for r, _pids, _f in requests:
                r.resolve_all(PlaceResult(True))
            self._first_round_done = True
            self._handed_out(again_at)
            self._reschedule_overdue()
            self._settle_dot(store, _nothing_waits)  # BR-722 (plan v2 D6): no channel, nothing to protect
            self._signal()
            return
        text, seq = self._text_for(package, records, store)
        if text is None:  # locked: nothing is written, never the legacy format (R11)
            self._locked = True
            self._handed_out(again_at)
            for p in places:
                if p.get('written_hash') != package.hash.hex():
                    self._set_place_error(p['id'], 'locked')
            self._reschedule_overdue()
            for r, _pids, _f in requests:
                r.resolve_all(PlaceResult(False, 'locked'))
            self._signal()
            return
        self._locked = False
        finishing = _RoundFinish(self, package, new_incoming, [p['id'] for p in places],
                                 before={p['id']: p.get('error') for p in places},
                                 explicit=explicit, first=not self._first_round_done)
        for p in places:
            pid = p['id']
            due = self._due(p, package, explicit, now)
            if not due:
                finishing.skip(pid)
                for r, pids, _f in requests:
                    if pids is None or pid in pids:
                        r.resolve(pid, PlaceResult(not p.get('error'), p.get('error'), p.get('written_ts')))
                continue
            purpose = 'rewrite' if pid in rewrite else (
                'verify' if p.get('written_hash') == package.hash.hex() and not p.get('error') else 'write')
            job = _Job(purpose=purpose, text=text, hash=package.hash, ids=package.ids, seq=seq,
                       rounds=[r for r, pids, _f in requests if pids is None or pid in pids],
                       on_finished=[finishing.finished], static_hash=package.static_hash,
                       states=dict(package.states or {}), live_ids=package.live_ids,
                       carried=dict(package.carried) if package.carried is not None else None,
                       known=dict(package.known) if package.known is not None else None, package=package)
            with self._lock:
                if not self._first_round_done and is_cloud_place(p) and p.get('error') in ('io', 'timeout'):
                    # BR-722 (check E5): the process before did not write it either — its first counted refusal names it
                    self._refused.setdefault(pid, (REFUSALS_NAMED - 1, None))
                if not self._first_round_done and not is_cloud_place(p) and p.get('error') in ('io', 'timeout') and p.get('error_ts'):
                    # BR-725 (plan v2 D2): sessions shorter than the hold: the process before failed at error_ts already
                    self._missing.setdefault(pid, now - max(0.0, time.time() - p['error_ts']))
                if p.get('error') and pid in self._retry:
                    # BR-722 (plan v2 D5): not due again while this job runs; the writer's report puts the real time. BEFORE
                    # submit (a report may come at once), and never for a place without an error (a verification reports none)
                    self._retry[pid] = (self._retry[pid][0], time.monotonic() + max(self.retry_delays))
            self._writer(pid).submit(job)
        self._first_round_done = True
        self._handed_out(again_at)
        finishing.armed()
        self._signal()

    # --- BR-794 (track calm-copy): what a package says of a channel in motion ---

    def _said(self, states, closed: FrozenSet[bytes], now: float) -> Tuple[List[Tuple[bytes, ChannelStateRecord]], Set[bytes]]:
        """THE RULE (plan v1 D1, D2 + edits of its check): a channel that left calm is `stale` in the package at once; what follows —
        newer `stale` bytes, the return to calm — waits until every channel has been calm for `quiet`, at most `hold_max`, or until
        the app is left. So the package stands still while a payment makes its attempts, and the places are not written.

        `states`: the live records of this round. Returns what the package says of each of them, and the channels whose record waits.
        A clean record goes out only as the live one: a place may lack the closable state, never keep a revoked one longer than
        its write takes. The price: until the wait ends the copy lacks the other node's newest revocation secrets, and an older
        copy that a sync app brings back meanwhile is noticed at the end of the wait only, at most `hold_max` later."""
        live = dict(states)
        keys = {cid: _state_key(r) for cid, r in states}
        if keys != self._live_keys:
            self._live_keys, self._live_rev = keys, self._live_rev + 1
        self._leaves_read = self._leaves
        left = self._leaves_read != self._leaves_out
        quiet = min(self.quiet, self.quiet_away) if self._away else self.quiet

        def settled(cid) -> bool:
            return live[cid].kind != STATE_STALE and (left or now >= self._changed_at(cid) + quiet)
        said, waiting = {}, set()
        for cid, record in states:
            given = self._given.get(cid)
            if given is None or record.kind == STATE_FINAL or given.kind == STATE_FINAL or cid in closed:
                said[cid] = record
            elif keys[cid] == _state_key(given):
                said[cid] = given
            elif given.kind == STATE_CLEAN:  # it is revoked, or about to be: never kept
                said[cid] = record if record.kind == STATE_STALE or record.ctn == given.ctn or settled(cid) \
                    else _as_stale(record, given)
                if _state_key(said[cid]) != keys[cid]:
                    waiting.add(cid)
            else:
                said[cid] = given
                waiting.add(cid)
        if waiting and (left or now >= self._blocked_until(states, quiet)
                        or now >= (now if self._hold_since is None else self._hold_since) + self.hold_max):
            for cid in waiting:
                said[cid] = live[cid] if settled(cid) else _as_stale(live[cid], said[cid])
            waiting = {cid for cid in waiting if _state_key(said[cid]) != keys[cid]}
            self._hold_since = None
        return [(cid, said[cid]) for cid, _r in states], waiting

    def _handed_out(self, again_at: Optional[float]) -> None:
        """(edit E4) the end of a round, not before: one that raised comes again, and knows the leave it was started by"""
        self._again_at = again_at
        self._leaves_out = self._leaves_read

    def _changed_at(self, cid: bytes) -> float:
        return self._changed.get(cid, (None, float('-inf')))[1]

    def _blocked_until(self, states, quiet: float) -> float:
        """when nothing in motion is left: a channel that is not calm counts as one payment for `hold_max` after its last change"""
        return max((self._changed_at(cid) + (self.hold_max if r.kind == STATE_STALE else quiet)
                    for cid, r in states if r.kind != STATE_FINAL), default=float('-inf'))

    def _hold_ends(self, states, waiting: Set[bytes], now: float) -> Optional[float]:
        """the wait begins with the first record that waits and is forgotten when none does; when the next round is due for it"""
        if not waiting:
            self._hold_since = None
            return None
        if self._hold_since is None:
            self._hold_since = now
        quiet = min(self.quiet, self.quiet_away) if self._away else self.quiet
        return max(now + 0.01, min(self._blocked_until(states, quiet), self._hold_since + self.hold_max))

    def _due(self, p: dict, package: Package, explicit: Set[str], now: float) -> bool:
        """plan v2 Р-Ж: the first round after a load takes every place; then a place written with this hash waits for
        verify_if_stale; a temporary error waits for its retry or a new hash; no_access / gone / unreadable / other_node
        wait for the next load or the user — but a refusal that has a retry is taken as a temporary error is (BR-722: a cloud
        place refused without Drive's own answer; BR-728: Play services unavailable; BR-725: a file place gone);
        second_device / diverged are read again at a new hash. Track carry-harden
        (plan v1 D4, BR-338 E1): a place stopped `state_ahead` is also read again when `known` differs from the one its
        last submitted job was judged with (rule (г) branches b/c read `known` and give only `state_ahead`); every True
        keeps the `known` that job carries. BR-773 (plan v1 D5): the same for `closed` — an imported copy that becomes CLOSED
        does not change the package"""
        due = self._due_of(p, package, explicit, now)
        if due:
            self._due_known[p['id']] = package.known
            self._due_closed[p['id']] = package.closed
        return due

    def _due_of(self, p: dict, package: Package, explicit: Set[str], now: float) -> bool:
        pid = p['id']
        if not self._first_round_done or pid in explicit:
            return True
        err = p.get('error')
        changed = self._err_hash.get(pid) != (package.hash, self._live_rev)  # BR-794 (D4): the live states, not only the package's
        if err in FAILED and not (err in ('no_access', 'gone') and pid in self._retry):
            return False
        if err in STOPPED:
            return changed or (err == 'state_ahead' and (self._due_known.get(pid) != package.known
                                                         or self._due_closed.get(pid) != package.closed))
        if err in TEMPORARY or err in FAILED:
            retry = self._retry.get(pid)
            return changed or retry is None or retry[1] <= now
        return p.get('written_hash') != package.hash.hex()

    def _text_for(self, package: Package, records, store) -> Tuple[Optional[str], int]:
        """the package string of this hash: the cached one, or a new one with the next number, saved BEFORE any write
        (plan v2 Р-С); None while the wallet is locked"""
        h = package.hash
        with self._lock:
            if self._cache and self._cache[0] == h:
                return self._cache[2], self._cache[1]
            seq = self._pending_seq.get(h)
            if seq is None:
                def fn(st):
                    st['package_seq'] = int(st['package_seq'] or 0) + 1
                    return st['package_seq']
                seq = self._update(fn)  # saved before any write of this package
                self._pending_seq = {h: seq}
            # BR-299 (plan v2 D3): field 5 only from a package that carries an id (CARRY_STATES on, k > 0), flags 0 —
            # this build has no lock; else the call of before, so that the package is the base's byte for byte
            carry = {} if not package.carried_ids else dict(carried_ids=package.carried_ids,
                                                             carried=list(package.carried_bytes), carried_flags=0)
            try:  # BR-267 (fork 9): a writer of this version always writes field 4, also with no state record
                text = self.lnworker.export_channel_backup_records([r for _cid, r in records], seq=seq,
                                                                    node=self.node_id(), gone=package.gone,
                                                                    states=list(package.state_bytes), **carry)
            except InvalidPassword:
                return None, seq
            self._cache = (h, seq, text)
            return text, seq

    def _writer(self, place_id: str) -> _PlaceWriter:
        with self._lock:
            w = self._writers.get(place_id)
            if w is None or not w.thread.is_alive():
                w = self._writers[place_id] = _PlaceWriter(self, place_id)
            return w

    def _writer_ended(self, writer: _PlaceWriter) -> None:
        pass

    # --- what the writers report (writer threads) ---

    def _schedule_retry(self, place_id: str) -> None:
        attempts, _due = self._retry.get(place_id, (0, 0))
        delays = self.retry_delays
        now = time.monotonic()
        due = now + delays[min(attempts, len(delays) - 1)]
        first = self._missing.get(place_id)
        if first is not None and now < first + self._gone_hold() < due:
            due = first + self._gone_hold()  # BR-725 (plan v2 D2): nothing puts off the try that names the document gone
        self._retry[place_id] = (attempts + 1, due)

    def _gone_hold(self) -> float:
        return self.retry_delays[min(GONE_HOLD, len(self.retry_delays) - 1)]

    def _still_missing(self, place_id: str) -> bool:
        """BR-725 (plan v2 D2): the document of a file place was not found (again); True once that has held long enough to say
        `gone`. The caller holds self._lock"""
        now = time.monotonic()
        held = now - self._missing.setdefault(place_id, now)
        _logger.info(f'channel backup: place {place_id}: not found, {held:.0f} s')
        return held >= self._gone_hold()

    def _document_there(self, place_id: str) -> None:
        with self._lock:
            self._missing.pop(place_id, None)
            self._notes.pop(place_id, None)

    def _note_content(self, place_id: str, current: bool) -> None:
        """BR-726: the place was read before a write, or after it: does it hold the copy it should? If not, that stays known,
        whatever becomes of the write and of the tries after it, until our copy is read there or is written (_place_verified)"""
        with self._lock:
            if current:
                self._unwritten.discard(place_id)
            elif self._place(place_id) is not None:
                self._unwritten.add(place_id)

    def _note_seen(self, place_id: str, ids: Optional[FrozenSet[bytes]]) -> None:
        """BR-801, BR-798: the channels the place's file holds now, empty for an empty file; None: not known"""
        with self._lock:
            if ids is None or self._place(place_id) is None:
                self._seen_ids.pop(place_id, None)
            else:
                self._seen_ids[place_id] = frozenset(ids)

    def seen_ids(self) -> Dict[str, FrozenSet[bytes]]:
        """what _note_seen was last told of each place; a place that is not here holds what its `written_ids` say. No lock, as place_notes"""
        return dict(self._seen_ids)

    def _note_finished(self, place_id: str, uri: str, package_hash: Optional[bytes]) -> None:
        """BR-801 (edit E3): a write of this package returned here, or a check found it in a place without an error; None: a write begins"""
        with self._lock:
            if package_hash is None or self._place(place_id) is None:
                self._finished.pop(place_id, None)
            else:
                self._finished[place_id] = package_hash, uri

    def _finished_here(self, place_id: str, uri: str, package_hash: bytes) -> bool:
        """BR-801 (edit E3): that this package is READ in a place proves the copy only if our last write there returned: the bytes of a
        write that broke may be all in the provider's local file and never in its cloud"""
        return self._finished.get(place_id) == (package_hash, uri)

    def place_notes(self) -> Dict[str, FrozenSet[str]]:
        """BR-726: place id -> what the texts need besides the place's stored error, of this process only: 'missing' (`io`: the
        provider answered that the document is not there, not long enough to name it `gone`), 'unavailable' (`no_access`: Play
        services are missing, disabled or outdated), 'unwritten' (_note_content; with one of the others or alone). Takes no lock:
        the gate asks while it holds its own"""
        out = {pid: frozenset((note,)) for pid, note in dict(self._notes).items()}
        for pid in self._unwritten.copy():
            out[pid] = out.get(pid, frozenset()) | {'unwritten'}
        return out

    def _tell_recorded(self) -> None:
        for listener in list(self.recorded_listeners):
            try:
                listener()
            except Exception:
                _logger.exception('channel backup: a listener of the places')

    def _reschedule_overdue(self) -> None:
        """BR-722 (check of plan v2, E1): a round that gave out no job leaves no retry in the past — the coordinator would run
        round after round without a pause. Rescheduled, never dropped: a refused cloud place is taken only while it has a retry.
        Never raises: the coordinator calls it outside a round's try as well"""
        try:
            with self._lock:
                now = time.monotonic()
                for pid, (_attempts, due) in list(self._retry.items()):
                    if due <= now:
                        self._schedule_retry(pid)
        except Exception:
            _logger.exception('channel backup: moving the overdue retries')

    def _count_refusal(self, place_id: str, connected: bool) -> bool:
        """BR-722 (plan v2 D2 + check E2): a refusal of the cloud's provider counted (or not) and its retry scheduled; True when the
        refusals counted name the place `no_access`. The caller holds self._lock"""
        count, last = self._refused.get(place_id, (0, None))
        now = time.monotonic()
        if connected and (last is None or now - last >= self.retry_delays[0]):
            if last is None:  # the first one counted in this process: the delays from their beginning
                self._retry.pop(place_id, None)
            count = min(count + 1, REFUSALS_NAMED)
            self._refused[place_id] = (count, now)
            self._schedule_retry(place_id)
        elif connected and count < REFUSALS_NAMED:  # too early to count: the retry that will count stays where it is
            attempts, _due = self._retry.get(place_id, (0, 0))
            self._retry[place_id] = (attempts, last + self.retry_delays[0])
        else:
            self._schedule_retry(place_id)
        _logger.info(f'channel backup: place {place_id}: refused, {"connected" if connected else "not connected"}, '
                     f'counted {count}')
        return count >= REFUSALS_NAMED

    def _note_behind(self, behind) -> None:
        """BR-328 (track state-behind, plan v2 D3, F12): the verdict's behind channels → the core's mark, written on the
        asyncio loop (the core's channels live there) and waited for (bounded), so that the place never says «do not
        force-close» before the core refuses. Called from a writer or the sheet's thread holding NO lock."""
        if not behind or self._stopping.is_set():
            return
        marks = {bytes(cid): (int(ctn), bool(final), bytes(node) if node else None) for cid, ctn, final, node in behind}

        def mark():
            if not self.alive():  # review A N7 of state-write: no write and save into a wallet the daemon popped
                return
            self.lnworker.note_channels_behind(marks)

        async def on_loop():
            mark()
        loop = get_asyncio_loop()
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        try:
            if running is loop:
                mark()
            else:
                asyncio.run_coroutine_threadsafe(on_loop(), loop).result(timeout=PACKAGE_WAIT)
        except Exception as e:
            _logger.warning(f'channel backup: the behind mark was not set: {type(e).__name__}')  # R-STUCK

    def _set_place_error(self, place_id: str, error: str, *, cid: Optional[str] = None,
                         node: Optional[str] = None, passing: bool = False, connected: bool = False, heals: bool = False,
                         unconfirmed: bool = False, unanswered: bool = False) -> Optional[PlaceResult]:
        """`cid` / `node` (hex): the channel and its node of a stop of rule (г) — computed by the caller BEFORE this
        store section (BR-267 plan v2 D5, E5). BR-375 (plan v2 D4′): one `self._lock` section with _commit's — a place
        that is not stored then (it left the store: an untick on the page, its writer held until the page is left) gets
        nothing: no store write, no retry, no error hash. THE RULE of these sections (re-check B1): they never wait on the
        asyncio loop or on a provider's call (_note_behind and the _io waits stay outside) — the GUI's _commit waits on them.
        BR-722 (track drive-offline, plan v2 D2-D4 + check E2-E4): `passing` — the cloud failed without an answer of Drive;
        `connected` — with it, a refusal of the provider came while the wallet was connected. A refusal is `io` until it is named
        (_count_refusal); a refusal already stored for a cloud place is not taken back by a passing failure or a `timeout`: only
        its retry moves. Returns what the place's error is now (None: not stored).
        BR-728, BR-725 (track copy-heals, plan v2 D1-D3): `heals` — told at once, retried all the same; `unconfirmed` — a document not
        found is `io` until that has held (_still_missing), a refusal stored for the file place stays meanwhile; `unanswered` — the
        provider said nothing: nothing is counted, a named `gone` stays. A file place `gone` is retried without an end"""
        with self._lock:
            current = self._place(place_id)
            if current is None:
                return None
            stored, cloud = current.get('error'), is_cloud_place(current)
            if not (unconfirmed or unanswered or error in ('timeout', 'package', 'locked')):
                self._missing.pop(place_id, None)  # an answer about the document
            waits = unconfirmed and not self._still_missing(place_id)
            if waits:
                error = 'io'
            refusal = passing and error == 'no_access'
            named = refusal and self._count_refusal(place_id, connected)
            if refusal and not named:
                error = 'io'
            if not cloud:
                kept = (stored in ('no_access', 'gone') and waits) or (stored == 'gone' and (unanswered or error == 'timeout'))
            else:
                kept = (stored in ('no_access', 'gone') and (passing or error == 'timeout')
                        and not (named and stored == 'gone'))
                if kept and not refusal and error in ('io', 'timeout') and self._notes.get(place_id) == 'unavailable':
                    # BR-798: Play services were missing and now something else fails: the refusal is over, the place only does not answer
                    kept = False
                    self._services.add(place_id)
            again = heals and place_id in self._services  # the same cause as the refusal told before: no news for the dot
            if error in FAILED and not heals:
                self._services.discard(place_id)
            if waits or heals:  # BR-726
                self._notes[place_id] = 'missing' if waits else 'unavailable'
            elif not kept or named:  # (`kept`, not named: the wallet was offline, nothing new is known of the place)
                self._notes.pop(place_id, None)
            if kept:
                error = stored
            if not passing and not kept and not heals and error not in ('timeout', 'package', 'locked'):
                # the place answered: the refusals before it are over (`kept`: a `timeout` over a stored refusal is no answer)
                self._refused.pop(place_id, None)
            if error in ('no_access', 'gone') and stored not in FAILED and not again:
                self._untold.add(place_id)
            if not kept and not (current.get('error') == error and error in ('locked', 'timeout', 'package')):
                def fn(st):
                    for p in st['places']:
                        if p['id'] == place_id:
                            p['error'] = error
                            p['error_ts'] = int(time.time())
                            p['error_cid'] = cid
                            p['error_node'] = node
                self._update(fn)  # (a poll of the same 'locked' writes nothing)
                _logger.info(f'channel backup: place {place_id}: {error}')
            self._err_hash[place_id] = self._package.hash if self._package else None, self._live_rev
            if refusal:
                self._resched.set()  # (scheduled by _count_refusal)
            elif error in TEMPORARY or kept or passing or heals or (error == 'gone' and not cloud):
                self._schedule_retry(place_id)
                self._resched.set()  # the coordinator recomputes when to wake
            else:
                self._retry.pop(place_id, None)
            self._verified.discard(place_id)
        self._signal()
        self._tell_recorded()
        return PlaceResult(False, error, kept=again or (kept and not (refusal and connected) and not waits))

    def _place_stalled(self, place_id: str) -> None:
        """the provider's call hangs past IO_STALL: the place shows `timeout` (the call goes on); BR-375 (D4′, re-check A2):
        nothing for a place that is not stored"""
        try:
            with self._lock:
                if self._place(place_id) is None:
                    return
                self._stalled.add(place_id)
                self._set_place_error(place_id, 'timeout')
        except WalletStopped:
            pass

    def _place_written(self, place_id: str, job: _Job, *, found: Optional[int] = None) -> int:
        """`found` (BR-801): nothing was written, the package was read there under this number; the clean writes are not counted, and a
        place that is known to hold it keeps the time it was written"""
        ts = int(time.time())
        seq = job.seq if found is None else int(found)
        # BR-267 (plan v2 D5): what this write put there — valid while written_hash stays this one
        written_state = {'hash': job.hash.hex(),
                         'static': (job.static_hash or job.hash).hex(),
                         'states': {cid.hex(): [int(s.ctn), str(s.kind), int(s.saved_at)]
                                    for cid, s in (job.states or {}).items()}}

        def fn(st):
            for p in st['places']:
                if p['id'] == place_id:
                    # BR-470 / BR-397 (track backup-honest, plan v2 D1-D4): the first time of each distinct package here (a
                    # rewrite of the same number keeps its first time, check F2), the open rollback closed, the clean count
                    seqs = [list(x) for x in p.get('written_seqs') or [] if isinstance(x, (list, tuple)) and len(x) == 2]
                    if all(x[0] != seq for x in seqs):
                        seqs = (seqs + [[int(seq), ts]])[-LAG_KEPT:]
                    clean = min(int(p.get('clean_writes') or 0) + 1, CLEAN_WRITES) if job.clean else 0
                    when = ts
                    if found is not None:
                        clean = int(p.get('clean_writes') or 0)
                        if p.get('written_hash') == job.hash.hex():
                            when = p.get('written_ts') or ts
                    p.update(written_hash=job.hash.hex(), written_seq=seq, written_ts=when,
                             written_ids=sorted(cid.hex() for cid in job.ids), error=None, error_ts=None,
                             written_state=written_state, error_cid=None, error_node=None,
                             written_seqs=seqs, rollback_open=False, clean_writes=clean)
        with self._lock:  # BR-375 (plan v2 D4′): one section with _commit's; a place not stored then gets nothing (B1 rule)
            if self._place(place_id) is None:
                return ts
            self._update(fn)
            # R1: a job that was already writing when a newer round came lands here outdated — the place is still behind
            # the current package from that newer pair on, never "caught up" (no flash of state 5 after a good write)
            place = dict(PLACE_DEFAULTS, id=place_id, written_hash=job.hash.hex(), written_state=written_state)
            self._set_anchor(place_id, behind_since(place, self.package(), time.time()), reset=True)  # fix round 1 F1
            self._retry.pop(place_id, None)
            self._untold.discard(place_id)
            self._put_place_out(place_id)  # BR-729: its cause is gone, whatever keeps the row's dot
            self._stalled.discard(place_id)
            self._place_verified(place_id)
        self._tell_recorded()
        _logger.info(f'channel backup: place {place_id} ' + ('written and read back' if found is None else 'holds it already')
                     + f': number {seq}, {len(job.ids)} records')
        return ts

    # --- BR-267 (plan v2 D6 + R1, R6, R8): when a place fell behind in the channel states ---

    def _set_anchor(self, place_id: str, behind: List[float], *, reset: bool) -> None:
        """`behind` (behind_since): the saved_at of the pairs the place lacks, or the time it was seen behind in the
        states' bytes only. Not behind → no anchor; behind → the anchor stays where it is (it marks when the place FELL
        behind), or — `reset`, after a write — the earliest of these. A leaf lock, held only for the dict operation."""
        with self._anchor_lock:
            if not behind:
                self._anchors.pop(place_id, None)
            elif reset or place_id not in self._anchors:
                self._anchors[place_id] = float(min(behind))

    def _update_anchors(self, places: List[dict], package: Package) -> None:
        now = time.time()
        for p in places:
            self._set_anchor(p['id'], behind_since(p, package, now), reset=False)

    def _drop_anchor(self, place_id: str) -> None:
        with self._anchor_lock:
            self._anchors.pop(place_id, None)

    def anchors(self) -> Dict[str, float]:
        with self._anchor_lock:
            anchors = dict(self._anchors)
        for pid, ids in self.seen_ids().items():
            if not ids:  # BR-801: the grace is for a copy that is only a moment old, not for a file our own write emptied
                anchors.pop(pid, None)
        return anchors

    def _place_verified(self, place_id: str) -> None:
        with self._lock:  # BR-375 (plan v2 D4′): a place that is not stored is never «verified»
            place = self._place(place_id)
            if place is None:
                return
            self._verified.add(place_id)
            self._verified_at[place_id] = time.monotonic()
            self._refused.pop(place_id, None)  # BR-722: the access is there
            self._missing.pop(place_id, None)
            self._notes.pop(place_id, None)
            self._unwritten.discard(place_id)
            self._seen_ids.pop(place_id, None)  # (what `written_ids` says)
            self._services.discard(place_id)
            self._note_account(place)
        self._signal()

    # --- BR-368 (track drive-account, plan v2 D3′, D4′): the account of a place in the cloud ---

    @staticmethod
    def _bind_cloud(place: Optional[dict]) -> None:
        bind_cloud_place(place)

    def _note_account(self, place: dict) -> None:
        """a place in the cloud stored without an account (1.0.1) gets the account the provider learned for its document — the
        provider learns only after a good answer (plan v2 D4′). Once: a stored account is never replaced. Under self._lock, the
        place stored (the caller's check)"""
        if place.get('account') or not is_cloud_place(place):
            return
        try:
            learned = self._cloud().account_of(place['uri'])
        except Exception:
            return
        if not learned:
            return
        pid = place['id']

        def fn(st):
            for p in st['places']:
                if p['id'] == pid and is_cloud_place(p) and not p.get('account'):
                    p['account'] = learned
        try:
            self._update(fn)
        except WalletStopped:
            return
        _logger.info(f'channel backup: place {pid}: its account recorded')

    def _forget_place_memory(self, place_id: str) -> None:
        """BR-375 (plan v2 D4′, re-check B3): the per-id memory below, dropped when the id leaves the store, when the visit
        of an unticked place ends (_clear_unticked) and at a return of an id that is not stored — a removed id's pending
        retry made _next_wake 0.0 for ever (measured on the base, plan check M2). The writers' reports never write it for
        an id that is not stored; a round that read the store before the id left may still write two entries after
        this: its anchor (_update_anchors) and the `known` of its job (_due). They are read only for a place in the
        store or the draft: a return clears them again; a new place that gets the id has its `known` rewritten by its
        first round (explicit) and its anchor replaced at its first write. The caller holds self._lock."""
        self._verified.discard(place_id)
        self._verified_at.pop(place_id, None)
        self._retry.pop(place_id, None)
        self._refused.pop(place_id, None)
        self._missing.pop(place_id, None)
        self._notes.pop(place_id, None)
        self._unwritten.discard(place_id)
        self._finished.pop(place_id, None)
        self._seen_ids.pop(place_id, None)
        self._services.discard(place_id)
        self._untold.discard(place_id)
        self._put_place_out(place_id)
        self._stalled.discard(place_id)
        self._err_hash.pop(place_id, None)
        self._due_known.pop(place_id, None)
        self._due_closed.pop(place_id, None)
        self._drop_anchor(place_id)

    def _rollback_read(self, place_id: str, reading, place: dict, lag: bool) -> None:
        """BR-470 (track backup-honest, plan v2 D3, D7): a read of an older copy of ours — marked, or excused as a provider's
        lag; one log line either way, with the numbers and the place's class only (never its URI or name): the copy that
        replaced the one read here and the age of its first write (round 1 E13's measure), the age of our last write here
        (review B N2: the falsifier of BR-470 — a mark soon after our previous write)"""
        now = time.time()
        pair = _lag_pair(reading, place)
        seqs = [seq for seq, _first in _written_pairs(place)]
        if pair is not None:
            replaced = f'replaced here by number {pair[0]} first written {int(now - pair[1])} s ago'
        else:
            replaced = 'not replaced here' if reading.seq in seqs else 'not among the last written'
        try:
            last = f'{int(now - int(place["written_ts"]))} s ago' if place.get('written_ts') else 'never'
        except (TypeError, ValueError):
            last = 'unknown'
        what = f'number {reading.seq} read, {place.get("written_seq")} written, last written {seqs}, {replaced}, ' \
               f'our last write {last}, {place_class(place)}'
        if lag:
            _logger.info(f'channel backup: place {place_id}: sync lag excused, no rollback mark: {what}')
            return
        marked = self._note_rollback(place_id)
        _logger.info(f'channel backup: place {place_id}: rollback '
                     f'{"marked" if marked else "seen again, not marked (one case, one mark)"}: {what}')

    def _close_rollback(self, place_id: str) -> None:
        """review B N1 (plan v2 D2): a verify read our latest copy here — the open case is closed (the clean count stays:
        a verify is no write, D4)"""
        def fn(st):
            for p in st['places']:
                if p['id'] == place_id and p.get('rollback_open'):
                    p['rollback_open'] = False
        self._update(fn)
        _logger.info(f'channel backup: place {place_id}: our latest copy read again, the rollback case closed')

    def _note_rollback(self, place_id: str) -> bool:
        """BR-397 (track backup-honest, plan v2 D2): one case is one mark — a mark only when no mark is open since the last
        successful write here (or a verify that read our latest copy, review B N1); the mark opens one and starts the
        clean count again. True: a mark was added"""
        now = int(time.time())
        added = []

        def fn(st):
            for p in st['places']:
                if p['id'] == place_id and not p.get('rollback_open'):
                    p['rollbacks'] = (list(p.get('rollbacks') or []) + [now])[-ROLLBACKS_KEPT:]
                    p['rollback_open'] = True
                    p['clean_writes'] = 0
                    added.append(True)
        self._update(fn)
        return bool(added)

    def _signal(self) -> None:
        self._threadChanged.emit()

    @pyqtSlot()
    def _on_thread_changed(self):
        if self._draft is not None:  # the rows of an open sheet / page follow what the writers recorded
            stored = {p['id']: p for p in self._store()['places']}
            for p in self._draft['places']:
                if p.get('existing') and p['id'] in stored:
                    for k in ('written_hash', 'written_seq', 'written_ts', 'written_ids', 'error', 'error_ts',
                              'rollbacks', 'checked_ts', 'written_state', 'error_cid', 'error_node',  # Ф2
                              'written_seqs', 'rollback_open', 'clean_writes'):  # BR-470 (plan v2 E9)
                        p[k] = stored[p['id']].get(k)
            self.draftChanged.emit()
        self.changed.emit()
        self._arm_grace_timer()

    def _arm_grace_timer(self) -> None:
        """BR-267 (plan v2 D6): the GUI thread only — one single-shot at the earliest end of a place's state grace, so
        that state 5 shows on time without an event"""
        now = time.time()
        package = self.package()
        store = self._store()
        anchors = self.anchors()
        ends = [anchors[p['id']] + STATE_GRACE for p in store['places']
                if p.get('id') in anchors and in_state_grace(p, package, anchors, now)]
        if not ends:
            return
        if self._grace_timer is None:
            self._grace_timer = QTimer(self)
            self._grace_timer.setSingleShot(True)
            self._grace_timer.timeout.connect(self._on_grace_end)
            self.grace_timer_threads.append(QThread.currentThread())
        ms = max(0, int((min(ends) - now) * 1000) + 100)
        if not self._grace_timer.isActive() or self._grace_timer.remainingTime() > ms:
            self._grace_timer.start(ms)

    def _on_grace_end(self) -> None:
        self.changed.emit()
        if self._draft is not None:  # BR-375 (plan check A5): the rows of the page / sheet frame the place on time
            self.draftChanged.emit()
        self._arm_grace_timer()

    # --- the notification and the dot (edit E5) ---

    def _round_finished(self, package: Package, new_incoming: FrozenSet[bytes], results: Dict[str, PlaceResult],
                        ran: FrozenSet[str] = frozenset(), before: Optional[Dict[str, Optional[str]]] = None):
        """`ran`: the places whose job ran in this round (a skipped place reports its STORED error, nothing new);
        `before`: the places' errors when the round began. BR-722 (track drive-offline, plan v2 D6 + check E4): here the dot also
        goes out by itself, and a refusal recorded while another place kept the card in state 5 is told by the first round that
        ends in state 3 or 4. The store is written by the places first, the dot after them, in a section of its own"""
        store = self._store()
        places = list(store['places'])  # BR-260 (plan v1 D3): every place; its URI decides who serves it
        # BR-375 (plan v2 D10): only a place still stored at the round's end counts as «ran» — a place that left the store
        # (its jobs answered `gone` by abandon(), or base's `gone` of a job for an absent place) never raises the dot
        ran = frozenset(ran) & {p['id'] for p in places}
        saved = bool(places) and all(results.get(p['id'], PlaceResult(False)).ok for p in places)
        state = self.state_view(store=store)
        before = dict(before or {})
        untold = set()
        if state.number in (3, 4):
            errors = {p['id']: p.get('error') for p in places}
            with self._lock:
                untold = {pid for pid in self._untold if errors.get(pid) in ('no_access', 'gone')}
                self._untold -= untold
            results = {**results, **{pid: PlaceResult(False, errors[pid]) for pid in untold}}
            before.update({pid: None for pid in untold})
            ran |= untold
        written_before = {p['id'] for p in places if p.get('written_ts')}
        raise_dot = False
        lit = set()  # BR-729: the places that light it — for an incoming channel those that did not take it
        if new_incoming and state.number in (2, 3, 6):
            raise_dot = True
            lit |= {p['id'] for p in places if not results.get(p['id'], PlaceResult(False)).ok}
        # review B F6 = A N3: only a write that ran in this round (in state 3 the dot came back after every round)
        refused = {pid for pid in ran if state.number == 3 and not results[pid].ok and results[pid].error in FAILED}
        # design v2 §4 and §6 E5 (the coordinator's decision, fix round 1): in state 4, once — a place the wallet HAD
        # written fails by itself in a write of this round (not a file the user saw refused in the sheet)
        refused |= {pid for pid in ran if state.number == 4 and results[pid].error in ('gone', 'no_access')
                    and pid in written_before and before.get(pid) not in FAILED}
        if refused:
            raise_dot = True
            lit |= refused
        if raise_dot:
            with self._lock:
                self._untold.clear()  # the dot tells them all

            def fn(st):  # the store read again: a later round may have written everything meanwhile
                if not dot_settled(st, self.package().hash):
                    st['dot'] = True
                    self._light_inside({p['id'] for p in st['places'] if p['id'] in lit and p.get('error')})
            try:
                self._update(fn)
            except WalletStopped:
                return
        elif not self._settle_dot(store, lambda st: dot_settled(st, self.package().hash)):
            return
        for cid in sorted(new_incoming):
            try:
                trigger_callback('channel_backup_incoming', self.wallet, cid, saved)
            except Exception:
                _logger.exception('channel backup: the incoming channel event')
        self._signal()

    def _settle_dot(self, store: dict, settled: Callable[[dict], bool]) -> bool:
        """BR-722 (plan v2 D6): the dot goes out when its cause is gone, judged again inside the store section (`settled` is a pure
        look at the store); False: the wallet stopped. `store`: a snapshot — no section at all while there is nothing to do.
        BR-729: the dots inside go out with it, also when the opened tab put the button's dot out before (nothing is stored then)"""
        if not settled(store):
            return True
        if not store['dot']:
            if self._row_seen or self._row_pressed or self._lit_places:
                with self.wallet.db.lock:
                    st = self._store()
                    if not st['dot'] and settled(st):
                        self._settle_inside()
            return True

        def fn(st):
            if settled(st):
                st['dot'] = False
                self._settle_inside()
        try:
            self._update(fn)
        except WalletStopped:
            return False
        return True

    # --- BR-729: the dots inside the Channels tab. _light_inside and _settle_inside go with the store's `dot`: their callers hold
    # the db's lock (QEChannelGate._show too). _put_place_out touches no `dot`: any thread calls it, _dots_lock is enough ---

    def _light_inside(self, place_ids: Set[str]) -> None:
        """the button's dot was lit (again): the row carries it whatever was pressed before, and so do these places"""
        with self._dots_lock:
            self._row_pressed = False
            self._lit_places |= place_ids

    def _settle_inside(self) -> None:
        with self._dots_lock:
            self._row_seen = self._row_pressed = False
            self._lit_places = frozenset()

    def _put_place_out(self, place_id: str) -> bool:
        with self._dots_lock:
            was = place_id in self._lit_places
            self._lit_places -= {place_id}
            return was

    # --- the API for slices 2 and 3 (plan v2 §2) ---

    def place_chosen(self) -> bool:
        store = self._store()
        if self.nokeys():
            return bool(store['manual'])
        return bool(store['places']) or manual_counts(store)

    def request_write(self, place_ids: Optional[Sequence[str]] = None, *, _force: bool = False) -> WriteRound:
        """a round on a package computed AFTER this call; returns at once (safe on the asyncio thread)"""
        store = self._store()
        pids = [p['id'] for p in store['places'] if place_ids is None or p['id'] in place_ids]
        r = WriteRound(pids)
        if self._stopping.is_set():
            r.resolve_all(PlaceResult(False, 'timeout'))
            return r
        self._requests.put((r, None if place_ids is None else set(pids), _force))
        self._dirty.set()
        return r

    def write_again(self, place_id: str) -> WriteRound:
        """the user's action on a file the wallet cannot open (the owner's rule (3)): read again at the tap, overwrite
        only while it still does not open with our key"""
        return self.request_write([place_id], _force=True)

    def verify_if_stale(self) -> None:
        """before "written" is shown (the Channels tab or the page visible, the app back in front): a place verified
        longer than VERIFY_FRESH ago is read again"""
        now = time.monotonic()
        store = self._store()
        stale = [p['id'] for p in store['places'] if p.get('written_hash') and not p.get('error')
                 and now - self._verified_at.get(p['id'], -1e18) > VERIFY_FRESH]
        if stale:
            self.request_write(stale)

    # --- the GUI thread: the state, the dot, the share ---

    def package(self) -> Package:
        return self._package or Package(None, frozenset(), frozenset(), frozenset(), 0)

    def _node_alias(self, cid: bytes) -> str:
        try:
            chan = self.lnworker.get_channel_by_id(cid)
            node_id = chan.node_id
            alias = self.lnworker.lnpeermgr.get_node_alias(node_id)
            return alias or node_id.hex()[:16]
        except Exception:
            return cid.hex()[:16]

    def state_view(self, *, store: Optional[dict] = None) -> StateView:
        store = self._store() if store is None else store
        return backup_state(store, self.package(), nokeys=self.nokeys(), verified=set(self._verified),
                            locked=self._locked, node_alias=self._node_alias,
                            gated=getattr(self, 'gated_rows', lambda: [])(),  # track open-gate (plan v2 Р13)
                            anchors=self.anchors(), node_name=self._node_name,  # BR-267 (plan v2 D6, D5)
                            notes=self.place_notes(), seen=self.seen_ids())

    def _node_name(self, node: bytes) -> str:
        """the alias of a node by its id (the {node} of [card.state_ahead] / [card.state_conflict]; never under the db's
        lock — at text time)"""
        try:
            alias = self.lnworker.lnpeermgr.get_node_alias(node)
            return alias or node.hex()[:16]
        except Exception:
            return node.hex()[:16]

    def refresh_package(self) -> None:
        """the GUI thread's own look at the package (the state row before the first round)"""
        self._package = self._compute_package_here()
        self.changed.emit()

    @pyqtSlot()
    def _on_changed_state(self):
        """BR-569: every `changed` notifies the state row; the row its readers read now is the next comparison's base"""
        self._shown_state = None
        self.stateChanged.emit()
        self.dotsChanged.emit()

    def _on_map_event(self, *args) -> None:
        """BR-569: gossip_db_loaded / ln_gossip_sync_progress (the asyncio thread): the GUI thread looks again"""
        if not self._stopping.is_set():
            self._mapChanged.emit()

    @pyqtSlot()
    def _on_map_changed(self):
        """BR-569: the state row drawn again only if its text changed with the map (a node's name for its key);
        never `changed`: the opening gate is not evaluated again for a name"""
        if self._stopping.is_set() or self._shown_state is None:
            return
        fresh = self._state_map()
        if fresh != self._shown_state:
            self._shown_state = fresh  # what the readers are told now, kept BEFORE the signal (their reads keep it)
            self.stateChanged.emit()

    def _state_map(self) -> dict:
        v = self.state_view()
        return {'number': v.number, 'tone': v.tone, 'title': v.title, 'lines': v.lines, 'buttons': v.buttons}

    @pyqtProperty(int, notify=stateChanged)
    def stateNumber(self):
        return self.state_view().number

    @pyqtProperty('QVariantMap', notify=stateChanged)
    def state(self):
        fresh = self._state_map()
        if self._shown_state is None:  # the first read since the last notification (review F1: only then)
            self._shown_state = fresh
        return fresh

    @pyqtProperty(bool, notify=changed)
    def placeChosen(self):
        return self.place_chosen()

    @pyqtProperty(bool, notify=changed)
    def noKeys(self):
        return self.nokeys()

    @pyqtProperty(bool, notify=changed)
    def dot(self):
        return bool(self._store()['dot'])

    @pyqtProperty(bool, notify=dotsChanged)
    def rowDot(self):
        """BR-729: the dot at the title of the backup's row on the Channels tab: what lit the button's dot, until the row is
        pressed (dotRowPressed) or the cause is gone — the opened tab puts out the button's alone (dotSeen)"""
        return self._row_seen or (not self._row_pressed and bool(self._store()['dot']))

    @pyqtProperty('QVariantList', notify=dotsChanged)
    def dotPlaces(self):
        """BR-729: the ids of the places that carry a dot on the page «Channel backup»: those that lit the button's dot, not
        pressed since (dotPlacePressed) and still in trouble (framed as well: place_trouble)"""
        lit = self._lit_places
        if not lit:
            return []
        package, verified, anchors, now = self.package(), set(self._verified), self.anchors(), time.time()
        notes = self.place_notes()
        return [p['id'] for p in self._store()['places']
                if p['id'] in lit and place_trouble(p, package, verified, anchors, now, notes.get(p['id'], ()))]

    @pyqtProperty(bool, notify=changed)
    def hasPackage(self):
        return self.package().hash is not None

    @pyqtProperty(int, notify=changed)
    def recordCount(self):
        return self.package().count

    @pyqtProperty(str, notify=changed)
    def insideText(self):
        n = self.package().count
        return ngettext('In the backup: {} channel', 'In the backup: {} channels', n, context='ChannelBackup').format(n)

    @pyqtProperty(bool, notify=changed)
    def manual(self):
        return bool(self._store()['manual'])

    @pyqtProperty('QVariantList', notify=changed)
    def places(self):
        package = self.package()
        verified = set(self._verified)
        out = []
        anchors, notes = self.anchors(), self.place_notes()
        for p in self._store()['places']:
            out.append(self._row_of(p, package, verified, in_sheet=False, anchors=anchors, node_name=self._node_name,
                                    note=notes.get(p.get('id'), ())))
        return out

    def _row_of(self, p: dict, package: Package, verified: Set[str], *, in_sheet: bool, anchors=None, node_name=None,
                ticked: bool = True, can_show: bool = False, note: Collection[str] = ()) -> dict:
        """a row of the places; BR-375 (plan v2 D9): reads nothing of `self` (the cells call it unbound, with None) —
        `ticked` (False: unticked in this visit), `can_show` and `note` (place_notes) come from the caller"""
        provider = p.get('provider') or ''
        cloud = is_cloud_place(p)
        if cloud:  # BR-260 (plan v2 D2): the headline is the stored name (no quotes), the second line says where it is — BR-368
            second = cloud_second(p)  # (plan v2 D5): the account, when the place knows it
        elif on_this_device(p):
            if p.get('synced') is True:
                second = _('Phone memory · copied by Syncthing or another app', context='ChannelBackup')
            elif p.get('synced') is False:
                second = _('Phone memory only: it does not protect against losing the phone.', context='ChannelBackup')
            else:
                second = ''
        else:
            second = provider
        now = time.time()
        if ticked:
            status = p.get('status_text') or place_status_text(p, package, verified, in_sheet=in_sheet,
                                                               anchors=anchors, node_name=node_name, note=note)
        else:
            status = unticked_text()
        where, folder = place_where(p, second)
        return {'id': p.get('id'), 'name': p.get('name'), 'provider': provider, 'second': second,
                # never None: a None reaches QML as undefined, not null (the emulator, session 2)
                'status': status, 'local': on_this_device(p), 'synced': p.get('synced') is True,
                'answered': p.get('synced') is not None,
                'error': p.get('error') or '', 'checking': bool(p.get('checking')),
                'rollback': ticked and rollback_warning(p, now),
                'blocking': ticked and p.get('error') in ('unreadable', 'other_node'),
                'cloud': cloud,
                # BR-375 (design v2 §7.2): at the END (BR-368 edits `second` above)
                'ticked': bool(ticked),
                'trouble': bool(ticked) and place_trouble(p, package, verified, anchors, now, note),
                'lastWritten': _fmt_time(p.get('written_ts')),
                'where': where, 'folder': folder, 'canShow': bool(ticked and can_show),
                # BR-470 (track backup-honest, plan v2 D4): the line of a repeated rollback ('' when none), at the END
                'rollbackText': rollback_text(p, now) if ticked else ''}

    # --- track restore-lightning (plan v2 Р5, Р7): the step «Get your Lightning funds back» ---

    @pyqtProperty(bool, notify=changed)
    def restorePending(self):
        return self._store()['restore'] == 'pending'

    @pyqtProperty(str, constant=True)
    def walletPath(self):
        """fix round 1 (review B N4): the step is shown once per process and wallet FILE (plan v2 Р8), not per name"""
        return self._path or ''

    @pyqtSlot()
    def skipRestore(self):
        """«Later» / back on the step: pending → skipped; nothing else is touched (no place, no round)"""
        try:
            if skip_restore(self.wallet.db, wallet=self.wallet, alive=self.alive):
                self.changed.emit()
        except WalletStopped:
            return

    def note_import(self, *, seq: int, gone: Sequence[bytes], done: bool = True) -> None:
        """after an import (plan v2 Р5): one store write, then the cached package is dropped UNDER the lock that
        _text_for holds for its whole section (edit E4: else a section under way stores the old number back), then a
        round at once. Raises WalletStopped (nothing shown as done)."""
        note_import(self.wallet.db, seq=seq, gone=gone, wallet=self.wallet, alive=self.alive, done=done)
        with self._lock:
            self._cache = None
            self._pending_seq = {}
            self._share_cache = None  # BR-267 (plan v2 D9)
            self._share_pending_seq = {}
        self.changed.emit()
        self.request_write(None)

    @pyqtSlot()
    def dotSeen(self):
        """the Channels tab was opened: the dot goes, and the notification of an incoming channel with it"""
        store = self._store()
        if store['dot']:
            try:
                def fn(st):
                    if st['dot']:  # BR-729: the row keeps it, unless it was pressed already
                        with self._dots_lock:
                            self._row_seen = self._row_seen or not self._row_pressed
                            self._row_pressed = False
                    st['dot'] = False
                self._update(fn)
            except WalletStopped:
                return
            self.changed.emit()
        try:
            from .qeapp import QEAppController
            controller = getattr(QEAppController, 'instance', None)
            if controller is not None:
                controller.cancelIncomingChannelNotification()
        except Exception:
            pass

    @pyqtSlot()
    def dotRowPressed(self):
        """BR-729: the backup's row on the Channels tab, a button in it, or the page «Channel backup» opened by any way. The
        button's dot is not touched"""
        with self.wallet.db.lock:
            dot = bool(self._store()['dot'])
            with self._dots_lock:
                was = self._row_seen or (dot and not self._row_pressed)
                self._row_seen, self._row_pressed = False, dot
        if was:
            self.dotsChanged.emit()

    @pyqtSlot(str)
    def dotPlacePressed(self, place_id):
        """BR-729: the row of a place on the page «Channel backup»"""
        if self._put_place_out(place_id):
            self.dotsChanged.emit()

    @pyqtSlot()
    def verifyIfStale(self):
        self.verify_if_stale()

    @pyqtSlot()
    def saveNow(self):
        self.request_write(None)

    @pyqtSlot(str)
    def writeAgain(self, place_id):
        self.write_again(place_id)

    # --- the package string for "Share manually" (Р-М) ---

    def share_text(self) -> Optional[str]:
        """the string a person sends: the wallet's package (the cached one, else a new one with the next number); a wallet
        without private keys: the legacy strings, one per line (BR-258's export_channel_backup, as before)"""
        return self._share_now()[0]

    def _share_now(self) -> Tuple[Optional[str], FrozenSet[bytes]]:
        """the text and the channels it holds, of one look at the wallet; no text, but channels: the wallet is locked"""
        lw = self.lnworker
        if lw is None:
            return None, frozenset()
        if self.nokeys():
            lines, ids = [], set()
            for cid, chan in lw.channels.items():
                if chan.get_state() == ChannelState.REDEEMED or not chan.is_static_remotekey_enabled():
                    continue
                lines.append(lw.export_channel_backup(cid))
                ids.add(cid)
            return '\n'.join(lines) or None, frozenset(ids)
        records = lw.wallet_channel_backup_records()
        if not records:
            return None, frozenset()
        store = self._store()
        package = self._package_of(records, frozenset(), frozenset(), store['gone_ids'])
        text, _seq = self._share_text_for(package, records)
        return text, package.ids

    def _share_text_for(self, package: Package, records) -> Tuple[Optional[str], int]:
        """BR-267 (plan v2 D9, M10, Д7): «Share»'s own cache by the static hash — the package carries field 4 with flag
        bit 0 and no state record; numbering as before (the next number on a new static hash), and reading it never
        evicts the round's cache"""
        h = package.static_hash
        with self._lock:
            if self._share_cache and self._share_cache[0] == h:
                return self._share_cache[2], self._share_cache[1]
            seq = self._share_pending_seq.get(h)
            if seq is None:
                def fn(st):
                    st['package_seq'] = int(st['package_seq'] or 0) + 1
                    return st['package_seq']
                seq = self._update(fn)
                self._share_pending_seq = {h: seq}
            try:
                text = self.lnworker.export_channel_backup_records([r for _cid, r in records], seq=seq,
                                                                    node=self.node_id(), gone=package.gone,
                                                                    states_omitted=True)
            except InvalidPassword:
                return None, seq
            self._share_cache = (h, seq, text)
            return text, seq

    def share_file_name(self) -> str:
        stamp = time.strftime('%Y%m%d-%H%M')
        if self.nokeys():
            return f'platurum-channels-{stamp}.txt'
        try:
            key = self.lnworker._channel_backup_key()
            return f'{backup_file_stem(key, self.node_id())}-{stamp}.txt'
        except Exception:
            return f'platurum-channels-{stamp}.txt'

    def suggested_name(self) -> str:
        try:
            key = self.lnworker._channel_backup_key()
            return backup_file_stem(key, self.node_id()) + '.txt'
        except Exception:
            return 'platurum-channels.txt'

    def record_shared(self, ids: FrozenSet[bytes]) -> None:
        def fn(st):
            st['shared_ids'] = sorted(set(st['shared_ids']) | {cid.hex() for cid in ids})
            st['shared_ts'] = int(time.time())
        self._update(fn)
        self.changed.emit()

    @pyqtProperty(str, notify=changed)
    def shareString(self):
        try:
            return self.share_text() or ''
        except Exception:
            return ''

    @pyqtProperty(bool, notify=changed)
    def shareQrFits(self):
        return len(self.shareString) <= QR_MAX_CHARS

    @pyqtSlot()
    def share(self, on_return: Optional[Callable[[], None]] = None):
        """the system "Share" with the package as a file (Downloads + ACTION_SEND; below Android 10 as text); the return
        to the app records "sent manually" (the plain documents: at once). With `on_return` (track open-gate, plan v2
        Р5: «Save manually» of an opening that waits) the return calls it INSTEAD and records nothing: the gate asks
        "Did you send the backup?" and records only its «Yes». BR-767: the app that is picked gets a copy of the file;
        when that could not be made no system window opens, a message names the file in Downloads, and nothing is recorded.
        On a computer: save_as."""
        if platurum_messages.on_computer():
            self.save_as()
            return
        try:
            text = self.share_text()
        except InvalidPassword:
            return
        if not text:
            return
        ids = self.package().ids
        from electrum import platform
        if not platform.is_android():
            if on_return is not None:
                on_return()
            else:
                self.record_shared(ids)
            self.shareRequested.emit()
            return
        from . import qeapp
        title = _('Share the backup', context='ChannelBackup')
        try:
            if qeapp.systemSdkVersion < 29:
                qeapp.QEAppController.instance.doShare(text, title)
            else:
                name = self.share_file_name()
                saved = qeapp._save_text_to_downloads(name, text)
                if saved.copy is None:  # BR-767: the package is in Downloads, and there is nothing to share
                    qeapp.QEAppController.instance.userNotify.emit('', _('Saved to Downloads') + f': {name}')
                    if on_return is not None:
                        on_return()  # the gate asks whether it was sent, as after the system window
                    return
                qeapp._share_file(saved, title)
        except Exception:
            _logger.exception('channel backup: share')
            return
        self._share_pending = ids
        self._share_on_return = on_return
        if not getattr(self, '_follows_state', False):
            self._follows_state = qeapp.follow_application_state(self._on_app_state)
        self.shareRequested.emit()

    # --- on a computer: «Share» saves a file, and the person takes it where they want ---

    @pyqtProperty(bool, notify=changed)
    def shareWritesFile(self):
        return platurum_messages.on_computer()

    def save_as(self, on_saved: Optional[Callable[[FrozenSet[bytes], str], None]] = None) -> None:
        """the system "Save as", then the package is written there and read back; only what came back whole is recorded as saved. The
        window closed: nothing. With `on_saved` (the gate of an opening) it is told instead and nothing is recorded: the channels the
        file holds and '', or no channel and why it was not saved. GUI thread; nothing is raised"""
        try:
            text, ids = self._share_now()
            if not text:
                if ids:
                    self._tell_saved(on_saved, frozenset(), 'locked')
                return

            def chosen(self, uri):
                try:
                    self._save_to(uri, on_saved)
                except Exception:
                    _logger.exception('channel backup: the file to save to')
                    self._not_saved(uri, on_saved, 'io')
            # (a method of this object: the documents of a computer know by it who asks)
            self.documents.create(self.share_file_name(), 'text/plain', types.MethodType(chosen, self))
        except InvalidPassword:
            self._tell_saved(on_saved, frozenset(), 'locked')
        except Exception:
            _logger.exception('channel backup: save as')
            self._tell_saved(on_saved, frozenset(), 'io')

    def _save_to(self, uri: Optional[str], on_saved) -> None:
        if uri is None:
            return
        held = list(self._store()['places']) + list(self._unticked.values()) + list(self._draft['places'] if self._draft else ())
        if uri in {p.get('uri') for p in held}:  # the wallet writes there by itself: never two that write one file
            self._tell_saved(on_saved, frozenset(), 'held')
            return
        self.documents.persist(uri, write=True)
        try:
            text, ids = self._share_now()  # as the wallet is now: the window may have been open for an hour
        except InvalidPassword:
            text, ids = None, frozenset()
        if not text:
            self._not_saved(uri, on_saved, 'locked')
            return
        if not getattr(self, '_saved_connected', False):
            self._saved.connect(self._on_saved, Qt.ConnectionType.QueuedConnection)
            self._saved_connected = True
        docs, data = self.documents, text.encode('utf8')

        def task():
            why = 'io'
            try:
                if docs.read(uri, MAX_READ):  # also: the documents of a computer write only over what they have read
                    why = 'not_empty'
                else:
                    docs.write_truncate(uri, data)
                    why = '' if docs.read(uri, len(data)) == data else 'differs'
            except (qesaf.DocumentGone, qesaf.DocumentNoAccess):
                why = 'no_access'
            except Exception as e:
                _logger.info(f'channel backup: a file saved by hand: {type(e).__name__}')
            finally:
                docs.thread_done()
            try:
                self._saved.emit(uri, on_saved, ids, why)
            except RuntimeError:  # the wallet was closed for good while the folder did not answer: nobody waits for this any more
                pass
        # a folder that does not answer holds nothing but this thread: another file can be chosen meanwhile
        threading.Thread(target=task, name='channel-backup-save-as', daemon=True).start()

    _saved = pyqtSignal(object, object, object, str)  # uri, on_saved, the channels in the file, why it was not saved

    @pyqtSlot(object, object, object, str)
    def _on_saved(self, uri, on_saved, ids, why):
        if why:
            self._not_saved(uri, on_saved, why)
        else:
            self._tell_saved(on_saved, ids, '')

    def _not_saved(self, uri: Optional[str], on_saved, why: str) -> None:
        try:
            self._release_if_unused(uri)
        except Exception:
            _logger.exception('channel backup: the release of a file')
        self._tell_saved(on_saved, frozenset(), why)

    def _tell_saved(self, on_saved, ids: FrozenSet[bytes], why: str) -> None:
        try:
            if on_saved is not None:
                on_saved(ids, not_saved_text(why))
            elif not why:
                self.record_shared(ids)
            else:
                from . import qeapp
                if qeapp.QEAppController.instance is not None:
                    qeapp.QEAppController.instance.userNotify.emit('', not_saved_text(why))
        except WalletStopped:
            pass
        except Exception:
            _logger.exception('channel backup: the answer to save as')

    def _follow_app_state(self) -> None:
        """the GUI's application state, once (held weakly there: qeapp._AppStateSource); no GUI application: nothing to follow"""
        if self._follows_state:
            return
        from . import qeapp
        self._follows_state = qeapp.follow_application_state(self._on_app_state)
        if self._follows_state:
            self._away = qeapp.QGuiApplication.instance().applicationState() in qeapp.WalletFilesOnLeave.LEFT

    def _note_away(self, state) -> None:
        """BR-794 (edit E2, K4): the app left the screen (never Inactive: a window of the system over it): Android may freeze or kill it
        in seconds, so what waits goes out now. The GUI thread only sets marks; the round is the coordinator's"""
        from . import qeapp
        if state == Qt.ApplicationState.ApplicationActive:
            self._away = False
        elif state in qeapp.WalletFilesOnLeave.LEFT and not self._stopping.is_set():
            self._away = True
            self._leave()

    def _leave(self) -> None:
        self._leaves += 1
        self._urgent.set()
        self._dirty.set()

    def _on_app_state(self, state):
        self._note_away(state)
        if state == Qt.ApplicationState.ApplicationActive and self._share_pending is not None:
            ids, self._share_pending = self._share_pending, None
            on_return, self._share_on_return = getattr(self, '_share_on_return', None), None
            if on_return is not None:  # track open-gate: the gate asks, only its «Yes» records
                try:
                    on_return()
                except Exception:
                    _logger.exception('channel backup: the return from Share')
            else:
                try:
                    self.record_shared(ids)
                except WalletStopped:
                    pass
            self.verify_if_stale()

    # --- the sheet's draft and Settings (Р-И) ---

    draftChanged = pyqtSignal()

    @pyqtSlot()
    def beginEdit(self):
        store = self._store()
        if self._draft is None:  # BR-260 (plan v2 D3, E7): a new edit; Settings' re-begin after an apply keeps the generation
            self._new_edit_generation()
            # BR-375 (plan v2 D1′): a new visit — a list left by a visit whose cancelEdit never came is cleared first; the
            # page's re-begin after an apply (the draft is set) keeps the list and the order
            self._clear_unticked()
            self._visit = [p['id'] for p in store['places']]
        self._draft = {'places': [dict(p, existing=True, checking=False) for p in store['places']],
                       'manual': bool(store['manual']), 'removed': [], 'seq': 0}
        self.draftChanged.emit()

    @pyqtSlot()
    def cancelEdit(self):
        new_uris = [p['uri'] for p in self._draft['places'] if not p.get('existing')] if self._draft is not None else []
        self._draft = None
        self._clear_unticked()
        for uri in new_uris:  # BR-375 (plan v2 D3): only a URI no place, draft or unticked row holds
            self._release_if_unused(uri)
        self._new_edit_generation()
        self.draftChanged.emit()

    def _release_if_unused(self, uri: str) -> None:
        """BR-375 (plan v2 D3): the ONE release of a document's permission — only when no stored place, no draft row and
        no unticked row of this visit holds the URI (a sheet closed without «Done» after a return keeps the live place's
        permission, bird's-eye v2 В-2)"""
        if not uri:
            return
        used = {p.get('uri') for p in self._store()['places']}
        if self._draft is not None:
            used |= {p.get('uri') for p in self._draft['places']}
        used |= {p.get('uri') for p in self._unticked.values()}
        if uri not in used:
            self.documents.release(uri)

    def _clear_unticked(self) -> None:
        """BR-375 (plan v2 D3, D4′): the visit is over — an unticked place that is not stored is forgotten as an untick
        was before: its writer stopped, its memory dropped, its permission released (if nothing else holds the URI). A
        place still stored (the sheet closed without «Done») keeps everything."""
        snapshots, self._unticked = list(self._unticked.values()), {}
        if not snapshots:
            return
        stored = {p['id'] for p in self._store()['places']}
        for snap in snapshots:
            pid = snap['id']
            if pid in stored:
                continue
            with self._lock:
                self._forget_place_memory(pid)
                w = self._writers.pop(pid, None)
            if w is not None:
                # review round 1 (N2): a job a round handed this held writer after the untick (the round read the store
                # while the place was still there) is answered `gone` first — stop() alone drops a waiting job unanswered,
                # and that round never ends (no dot, no notification of an incoming channel)
                w.abandon()
                w.stop()
            self._release_if_unused(snap.get('uri'))

    @pyqtProperty('QVariantList', notify=draftChanged)
    def draftPlaces(self):
        if self._draft is None:
            return []
        package = self.package()
        verified = set(self._verified)
        anchors, notes = self.anchors(), self.place_notes()
        # BR-375 (plan v2 D1′): the draft's rows and the rows unticked in this visit, in the visit's order (one model, one
        # Repeater: an unticked row stays where it was); an id the order does not know comes last
        order = {pid: i for i, pid in enumerate(self._visit)}
        rows = [(p, True) for p in self._draft['places']] + [(p, False) for p in self._unticked.values()]
        rows.sort(key=lambda r: order.get(r[0].get('id'), len(order)))
        return [self._row_of(p, package, verified, in_sheet=True, anchors=anchors, node_name=self._node_name,
                             ticked=ticked, can_show=ticked and self._can_show(p.get('uri')),
                             note=notes.get(p.get('id'), ()))
                for p, ticked in rows]

    def _can_show(self, uri) -> bool:
        can_show = getattr(self.documents, 'can_show', None)
        try:
            return bool(uri) and can_show is not None and bool(can_show(uri))
        except Exception:
            return False

    @pyqtProperty(bool, notify=draftChanged)
    def draftManual(self):
        return bool(self._draft and self._draft['manual'])

    @pyqtProperty(bool, notify=draftChanged)
    def draftValid(self):
        """the sheet's «Done»: a place ticked, every Syncthing question answered, no file being read, no NEW file in
        error (an existing place in error can stay ticked or be unticked: review B F2)"""
        d = self._draft
        if d is None:
            return False
        if not d['places'] and not manual_counts(d) and not (d['manual'] and self.nokeys()):
            return False  # (a wallet without keys has no other choice: place_chosen)
        if self._cloud_busy:  # BR-260 (plan v2 N4): the consent the person just gave is not dropped by «Done»
            return False
        return all(p.get('existing') or self._new_place_ready(p) for p in d['places'])

    @staticmethod
    def _new_place_ready(p: dict) -> bool:
        """a new place may become a place: read, its question answered, not another wallet's or node's file"""
        return not (p.get('checking') or (on_this_device(p) and p.get('synced') is None)
                    or p.get('error') in ('unreadable', 'other_node'))

    @pyqtSlot(bool)
    def setDraftManual(self, on):
        if self._draft is not None:
            self._draft['manual'] = bool(on)
            self.draftChanged.emit()

    @pyqtSlot(str, bool)
    def answerLocal(self, place_id, synced):
        if self._draft is not None:
            for p in self._draft['places']:
                if p['id'] == place_id:
                    p['synced'] = bool(synced)
            self.draftChanged.emit()

    @pyqtSlot(str)
    def removeDraftPlace(self, place_id):
        """BR-375 (design v2 §6, plan v2 D1′/D2): an existing file place is held as an unticked row of this visit (the
        stored record at the untick); a new place and the place in the cloud leave as before (Р-11, Р-8)"""
        if self._draft is None:
            return
        keep, dropped = [], []
        for p in self._draft['places']:
            if p['id'] == place_id:
                if p.get('existing'):
                    self._draft['removed'].append(p)
                    if is_cloud_place(p):  # BR-368 (plan v2 D5): the copy stays in that account; the Drive row says so
                        self._cloud_left = cloud_second(p) if p.get('account') else cloud_label()
                    else:
                        stored = self._place(place_id) or p
                        snap = {k: copy.deepcopy(stored.get(k, PLACE_DEFAULTS[k])) for k in PLACE_DEFAULTS}
                        snap['synced'] = p.get('synced')  # the person's answer in this edit
                        self._unticked[place_id] = snap
                else:
                    dropped.append(p['uri'])
            else:
                keep.append(p)
        self._draft['places'] = keep
        for uri in dropped:
            self._release_if_unused(uri)
        self.draftChanged.emit()

    @pyqtSlot(str)
    def showPlace(self, place_id):
        """BR-375 (design v2 §5, step 6): Android's «Open» window at the folder of a ticked place's document; changes
        nothing (the window's answer is thrown away, qesaf show)"""
        places = list(self._draft['places']) if self._draft is not None else self._store()['places']
        uri = next((p.get('uri') for p in places if p.get('id') == place_id), None)
        if uri and self._can_show(uri):
            try:
                self.documents.show(uri)
            except Exception as e:
                _logger.info(f'channel backup: the system file window did not open: {type(e).__name__}')

    @pyqtSlot(str)
    def restoreDraftPlace(self, place_id):
        """BR-375 (design v2 §6, plan v2 D2): the tick of a row unticked in this visit brings the SAME place back — its
        stored record of the untick, `existing`, at its row's place; the page applies it (commitIfValid) as an untick"""
        if self._draft is None or place_id not in self._unticked:
            return
        snap = self._unticked.pop(place_id)
        self._draft['removed'] = [p for p in self._draft['removed'] if p['id'] != place_id]
        if self._place(place_id) is None:  # the page: the id left the store at the untick (plan v2 D4′ (b))
            with self._lock:
                self._forget_place_memory(place_id)
        order = {pid: i for i, pid in enumerate(self._visit)}
        pos = order.get(place_id, len(order))
        places = self._draft['places']
        at = next((i for i, p in enumerate(places) if order.get(p.get('id'), len(order)) > pos), len(places))
        places.insert(at, dict(snap, existing=True, checking=False))
        self.draftChanged.emit()

    @pyqtSlot()
    def addFile(self):
        """the system window "Create document"; the chosen file is read and classified at once (Д6)"""
        if self._draft is None or self.nokeys():
            return
        self.documents.create(self.suggested_name(), 'text/plain', self._on_created)

    def _on_created(self, uri: Optional[str]) -> None:
        if uri is None or self._draft is None:
            return  # the window was cancelled: nothing changes (E2 of the design)
        if uri in {p['uri'] for p in self._draft['places']}:
            return  # the same document chosen again: one place, one writer (review A N9)
        back = next((pid for pid, p in self._unticked.items() if p.get('uri') == uri), None)
        if back is not None:  # BR-375 (plan v2 D5′): the document of a row unticked in this visit — that place comes back
            self.restoreDraftPlace(back)
            self.classified.emit()  # the page applies it (its onClassified); the sheet waits for «Done»
            return
        try:
            self.documents.persist(uri, write=True)
        except Exception:
            _logger.exception('channel backup: the permission of a document')
            return
        try:
            info = self.documents.describe(uri)
        except Exception:
            info = qesaf.DocumentInfo(name=uri.rsplit('/', 1)[-1], provider='', local=False)
        self._append_draft_place(uri, info.name, info.provider, bool(info.local))

    def _append_draft_place(self, uri: str, name: str, provider: str, local: bool, *, account: str = '') -> None:
        """a new place of the draft, read and judged at once (Д6); a file and a place in the cloud alike (BR-260, plan v2 D3)"""
        existing_ids = ({p['id'] for p in self._store()['places']} | {p['id'] for p in self._draft['places']}
                        | set(self._unticked))  # BR-375 (plan v2 D5): never the id of a row unticked in this visit
        n = 1
        while f'f{n}' in existing_ids:
            n += 1
        place = dict(copy.deepcopy(PLACE_DEFAULTS), id=f'f{n}', uri=uri, name=name, provider=provider,
                     local=local, synced=None, added_ts=int(time.time()), existing=False, checking=True)
        if account:  # BR-368 (plan v2 D3): a place in the cloud — the account the person chose for it
            place['account'] = account
        self._draft['places'].append(place)
        if place['id'] not in self._visit:  # BR-375 (D1′, check A1): an id freed by a dropped new place keeps its index
            self._visit.append(place['id'])
        self.draftChanged.emit()
        self._classify(place)

    # --- BR-260 (track cloud-place, plan v2 D3, D7): the place in the cloud («Google Drive») ---
    # The state of the consent lives on the class until an edit sets it (QEChannelBackup.__init__ is not this track's).

    _edit_gen = 0          # bumped by cancelEdit() and by a beginEdit() that opens a new edit — never by Settings' re-begin
    _cloud_busy = False    # the consent or the file of the cloud is being asked for
    _cloud_error = ''      # '' | 'refused' | 'unavailable': the Drive row's line
    _cloud_left = ''       # BR-368 (plan v2 D5): the second line of a Drive place unticked in this visit ('' none)

    def _new_edit_generation(self) -> None:
        self._edit_gen += 1
        self._cloud_busy = False
        self._cloud_error = ''
        self._cloud_left = ''

    @pyqtProperty(str, notify=draftChanged)
    def cloudLeftText(self):
        """BR-368 (plan v2 D5, decision 3 of BR-368): after the untick of a Drive place, until the visit ends or Drive is ticked again —
        its copy is not deleted"""
        if not self._cloud_left:
            return ''
        return _('The copy stays in {} and is no longer updated.', context='ChannelBackup').format(self._cloud_left)

    @staticmethod
    def _cloud():
        from . import qecloud
        return qecloud.get_cloud()

    @pyqtProperty(bool, notify=changed)
    def cloudPresent(self):
        """the build has a cloud (the Play build): a Drive row may be shown (no I/O)"""
        return bool(self._cloud().present)

    @pyqtProperty(bool, notify=draftChanged)
    def cloudAvailable(self):
        """the cloud can work on this phone (Google services): a local question, never a call to the cloud"""
        cloud = self._cloud()
        try:
            return bool(cloud.present and cloud.available())
        except Exception:
            return False

    @pyqtProperty(bool, notify=draftChanged)
    def cloudBusy(self):
        return bool(self._cloud_busy)

    @pyqtProperty(str, notify=draftChanged)
    def cloudError(self):
        return self._cloud_error

    @pyqtProperty(str, notify=draftChanged)
    def cloudErrorText(self):
        if self._cloud_error == 'unavailable':
            return _('No Google services on this phone: choose a file.', context='ChannelBackup')
        if self._cloud_error:
            return _('Google Drive access was not given. Choose another place or try again.', context='ChannelBackup')
        return ''

    @pyqtProperty(bool, notify=changed)
    def switchShown(self):
        """Settings' line about moving to the build without a cloud: only in that build's opposite, with a cloud place"""
        return bool(self._cloud().present) and any(is_cloud_place(p) for p in self._store()['places'])

    _cloudFile = pyqtSignal(int, object, object, str, str)  # edit generation, uri, error, the file's name, its account

    @pyqtSlot()
    def addCloud(self):
        """the person ticked «Google Drive»: the cloud's own consent window, then this wallet's file in the app's folder —
        found by its name, made only if there is none (Ф6) — read and judged as a new file place. Nothing of the cloud is
        called before this tap (BR-260)."""
        d = self._draft
        if d is None or self.nokeys() or self._cloud_busy:
            return
        if any(is_cloud_place(p) for p in d['places']):
            return
        cloud = self._cloud()
        if not cloud.present:
            return
        try:
            available = bool(cloud.available())
        except Exception:
            available = False
        if not available:
            self._cloud_error = 'unavailable'
            self.draftChanged.emit()
            return
        try:  # the wallet's own name; never the shared fallback of suggested_name()
            name = backup_file_stem(self.lnworker._channel_backup_key(), self.node_id()) + '.txt'
        except Exception:
            _logger.exception('channel backup: the name of the cloud file')
            self._cloud_error = 'refused'
            self.draftChanged.emit()
            return
        if not getattr(self, '_cloud_file_connected', False):
            self._cloudFile.connect(self._on_cloud_file, Qt.ConnectionType.QueuedConnection)
            self._cloud_file_connected = True
        gen = self._edit_gen
        self._cloud_busy = True
        self._cloud_error = ''
        self._cloud_left = ''
        self.draftChanged.emit()

        def on_result(code, account=''):  # BR-368 (plan v2 D2′): the account the person chose
            self._on_cloud_consent(gen, name, code, account)
        try:
            cloud.connect(on_result)
        except Exception:
            _logger.exception('channel backup: the consent of the cloud')
            self._on_cloud_consent(gen, name, 'io')

    def _on_cloud_consent(self, gen: int, name: str, code: str, account: str = '') -> None:
        """the consent's answer, on the GUI thread (the contract of qecloud.CloudDocuments.connect)"""
        if gen != self._edit_gen or self._draft is None:
            return  # the sheet was closed or opened again meanwhile: nobody waits for this answer
        if code != 'ok':
            self._cloud_busy = False
            self._cloud_error = 'unavailable' if code == 'unavailable' else 'refused'
            self.draftChanged.emit()
            return
        cloud = self._cloud()
        docs = self.documents

        def task():
            uri, error = None, None
            try:
                # BR-368: the folder of the account chosen, the file bound to it (check A1: passed only when there is one)
                uri = cloud.ensure_file(name, account) if account else cloud.ensure_file(name)
            except Exception as e:
                _logger.info(f'channel backup: the cloud file: {type(e).__name__}')
                error = 'refused'
            finally:
                docs.thread_done()  # the router: the base (jnius) and the cloud (plan v2 E1)
            self._cloudFile.emit(gen, uri, error, name, account or '')
        threading.Thread(target=task, name='channel-backup-cloud', daemon=True).start()

    @pyqtSlot(int, object, object, str, str)
    def _on_cloud_file(self, gen, uri, error, name, account=''):
        if gen != self._edit_gen or self._draft is None:
            return  # plan v2 E7: a sheet cancelled and opened again does not get a place nobody ticked in it
        self._cloud_busy = False
        if error is None and not is_cloud_place({'uri': uri}):
            error = 'refused'  # plan v2 N2: a provider's answer that is not a cloud document is never stored
        if error is not None:
            self._cloud_error = error
            self.draftChanged.emit()
            return
        if uri in {p['uri'] for p in self._draft['places']} or any(is_cloud_place(p) for p in self._draft['places']):
            self.draftChanged.emit()
            return
        self._cloud_error = ''
        self._append_draft_place(uri, name, '', False, account=account)

    _classified = pyqtSignal(str, object, object)  # place id, error, (channel hex, node hex) of a stop of rule (г)

    def _classify(self, place: dict) -> None:
        """read the file (only read) and judge it as a new place, on a thread of its own"""
        if not getattr(self, '_classified_connected', False):
            self._classified.connect(self._on_classified, Qt.ConnectionType.QueuedConnection)
            self._classified_connected = True
        docs = self.documents
        package = self.package()
        gone = frozenset(bytes.fromhex(x) for x in self._store()['gone_ids'])
        seq = int(self._store()['package_seq'] or 0)

        def task():
            error = None
            stop = None
            try:
                self._bind_cloud(place)  # BR-368 (plan v2 D3′)
                data = docs.read(place['uri'], MAX_READ)
                reading = None if len(data) > MAX_READ else self._read_place(data)
                verdict = judge(reading, place, our_ids=package.ids, gone_ids=gone, node=self.node_id(),
                                package_seq=seq, states=package.states,  # BR-267 fork 12 (None before a round)
                                live_ids=package.live_ids, carried=package.carried, known=package.known,  # BR-299
                                closed=package.closed)  # BR-773
                self._note_behind(verdict.behind)  # BR-328 (plan v2 D3): a proof is a proof, also in a chosen file
                error = verdict.error
                # fix round 1 (B N2 = A N1): the channel and its node of a stop of rule (г), from the file's own static
                # record (as the writer does, plan v2 D5) — the sheet's line names the node, never «?»
                stop = (verdict.channel.hex() if verdict.channel else None, verdict.node.hex() if verdict.node else None)
            except qesaf.DocumentGone:
                error = 'gone'
            except qesaf.DocumentNoAccess:
                error = 'no_access'
            except InvalidPassword:
                error = 'locked'
            except Exception:
                _logger.exception('channel backup: reading a chosen file')
                error = 'io'
            finally:
                docs.thread_done()
            self._classified.emit(place['id'], error, stop)
        threading.Thread(target=task, name='channel-backup-classify', daemon=True).start()

    @pyqtSlot(str, object, object)
    def _on_classified(self, place_id, error, stop=None):
        if self._draft is None:
            return
        for p in self._draft['places']:
            if p['id'] == place_id:
                p['checking'] = False
                p['error'] = error if error in PERMANENT else None
                # BR-328 (plan v2 D5): second_device / other_node carry the first behind channel (S11's text)
                cid, node = stop if stop and p['error'] in ('state_ahead', 'state_conflict', 'second_device',
                                                            'other_node') else (None, None)
                p['error_cid'], p['error_node'] = cid, node
                p['checked_ts'] = int(time.time())
        self.draftChanged.emit()
        self.classified.emit()

    classified = pyqtSignal()

    @pyqtSlot(result=bool)
    def commitEdit(self) -> bool:
        """the sheet's «Done»: the draft becomes the places; the restore mark → skipped (Д7); a round at once"""
        d = self._draft
        if d is None or not self.draftValid:
            return False
        if not self._commit(d['places'], d['manual'], d['removed']):
            return False
        self._draft = None
        self._clear_unticked()  # BR-375 (plan v2 D3, D4′): the sheet's visit is over
        self.draftChanged.emit()
        return True

    def _commit(self, places: List[dict], manual: bool, removed_places: List[dict]) -> bool:
        keep_fields = tuple(PLACE_DEFAULTS)
        d = {'manual': manual, 'removed': removed_places}
        new_places = [{k: copy.deepcopy(p.get(k, PLACE_DEFAULTS[k])) for k in keep_fields} for p in places]
        for src, dst in zip(places, new_places):  # BR-368 (plan v2 D3): only a field that has a value
            for k in OPTIONAL_PLACE_FIELDS:
                if src.get(k):
                    dst[k] = copy.deepcopy(src[k])
        left = {}  # BR-375 (re-check B3): id → URI of every place that leaves the store, computed in the store section

        def fn(st):
            old = {p['id']: p for p in st['places']}
            kept = {p['id'] for p in new_places}
            left.clear()
            left.update({pid: o.get('uri') for pid, o in old.items() if pid not in kept})
            merged = []
            for p in new_places:
                o = old.get(p['id'])
                if o is not None:  # an existing place: its record kept, only the answer may change
                    o = dict(o)
                    o['synced'] = p['synced']
                    merged.append(o)
                else:
                    merged.append(p)
            st['places'] = merged
            st['manual'] = bool(d['manual'])
            if st['restore'] == 'pending':
                st['restore'] = 'skipped'
        # BR-375 (plan v2 D4′): the store update and the memory of the ids that left it in ONE self._lock section — a
        # writer's report (same lock) sees the place stored and records, or sees it gone and records nothing
        with self._lock:
            try:
                self._update(fn)
            except WalletStopped:
                return False
            for pid in left:
                self._forget_place_memory(pid)  # R8: a new place may get this id again; a pending retry no longer spins
        held = []
        for pid, uri in left.items():
            if pid in self._unticked:  # BR-375 (D3, D4′, D10): held until the visit ends — its writer lives on, its
                held.append(pid)       # jobs are answered `gone` now; permission and writer go in _clear_unticked
                continue
            self._release_if_unused(uri)
            with self._lock:
                w = self._writers.pop(pid, None)
            if w is not None:
                # BR-379 (track drive-account, plan v2 D7(a)): a job a round already handed this writer is answered `gone` first —
                # stop() alone drops a waiting job unanswered and that round never ends (as _clear_unticked, review round 1 N2)
                w.abandon()
                w.stop()
        for pid in held:
            with self._lock:
                w = self._writers.get(pid)
            if w is not None:
                w.abandon()
        self.changed.emit()
        self.request_write(None)
        return True

    @pyqtSlot()
    def commitIfValid(self):
        """Settings (review B F2 = A N5): every change that may apply applies at once, the draft goes on. A new place
        not ready yet (being read, its question open) waits in the list; a new place of another wallet or node is held
        back and its row says why; nothing else waits for it. Removing the last tick applies too (design v2 §2.8)."""
        d = self._draft
        if d is None:
            return
        ready = [p for p in d['places'] if p.get('existing') or self._new_place_ready(p)]
        held = [p for p in d['places'] if not (p.get('existing') or self._new_place_ready(p))]
        store = self._store()
        same = ([(p['id'], p.get('synced')) for p in ready] == [(p['id'], p.get('synced')) for p in store['places']]
                and bool(d['manual']) == bool(store['manual']) and not d['removed'])
        if same:
            return
        if not self._commit(ready, d['manual'], d['removed']):
            return
        self.beginEdit()
        self._draft['places'].extend(held)
        self.draftChanged.emit()

    # --- the channel page's row (З1) ---

    @pyqtSlot(str, result=str)
    def detailsFor(self, cid_hex):
        try:
            cid = bytes.fromhex(cid_hex)
        except ValueError:
            return ''
        package = self.package()
        store = self._store()
        places = list(store['places'])  # BR-260 (plan v1 D3): every place; its URI decides who serves it
        verified, notes = set(self._verified), self.place_notes()
        # BR-726: the places that hold the current package and only could not be checked: nothing is missing there
        unchecked = {p['id'] for p in places if _is_unchecked(p, package, verified, notes.get(p['id'], ()))}
        first = self._details_first(cid, places, unchecked, seen=self.seen_ids(), notes=notes, locked=self._locked,
                                    node_name=self._node_name)
        if self.nokeys():
            return first
        places = [dict(p, error=None) if p['id'] in unchecked else p for p in places]
        second = channel_state_line(cid, package, places, verified, self.anchors(), time.time(),
                                    behind=self._live_behind(cid))
        return first + '\n' + second if second else first

    def _live_behind(self, cid: bytes) -> bool:
        """BR-334 (track behind-stale, plan v1 D3 = A′): a LIVE channel a backup place proved behind; a mark that
        cannot be read counts as behind (as in Channel.state_backup_record)"""
        lw = self.lnworker
        chan = lw.get_channel_by_id(cid) if lw is not None else None
        if chan is None:
            return False
        try:
            return bool(chan.is_behind())
        except Exception:
            return True

    def _details_first(self, cid: bytes, places: List[dict], unchecked: Collection[str] = (), *,
                       seen: Mapping[str, FrozenSet[bytes]] = MappingProxyType({}),
                       notes: Mapping[str, Collection[str]] = MappingProxyType({}), locked: bool = False,
                       node_name: Optional[Callable[[bytes], str]] = None) -> str:
        """BR-798 (track calm-copy, plan v1 D8): «Not in the backup yet» only of a channel no place holds: by what was last read there
        (`seen`), else by what was written there. A cell calls this unbound"""
        def holds(p) -> bool:
            ids = seen.get(p.get('id'))
            return cid in ids if ids is not None else cid.hex() in (p.get('written_ids') or [])
        holding = [p for p in places if outside(p) and holds(p)]
        verified = [p for p in holding if p.get('id') in self._verified]
        if verified:
            p = verified[0]
            return _('In the channel backup · {}, {}', context='ChannelBackup').format(place_label(p), _fmt_time(p.get('written_ts')))
        unverified = [p for p in holding if not p.get('error')]
        if unverified:  # edit E2 (review B F7): not verified in this process yet
            return _checking_text(unverified[0])
        if any(p.get('id') in unchecked for p in holding):
            return unchecked_text()
        if holding:  # the first place whose trouble may pass, else the first one
            p = next((q for q in holding if q.get('error') in TEMPORARY), holding[0])
            note = notes.get(p.get('id'), ())
            if p.get('error') not in TEMPORARY:  # a refusal or a stop: no unlock writes it
                return _failing_place_line(p, node_name, note)[0]
            if locked or p.get('error') == 'locked':
                return locked_text()
            return changed_text() if 'unwritten' in note else unchecked_text()
        if not any(outside(p) for p in places):
            return _('Only on this computer', context='ChannelBackup') if platurum_messages.on_computer() \
                else _('Only on this phone', context='ChannelBackup')
        return _('Not in the backup yet', context='ChannelBackup')


def channel_state_line(cid: bytes, package: Package, places: List[dict], verified: Set[str],
                       anchors: Optional[Dict[str, float]], now: float, behind: bool = False) -> str:
    """BR-267 (plan v2 D12): the second line of the channel page's backup row — '' when the channel has no state in
    the package (no round yet, not funded, an import) or there is no file place.
    BR-334 (track behind-stale, plan v1 D3 = A′): `behind` — a live channel a place proved behind: its saved state is
    stale (no payment is in progress) and cannot be used to close it, whatever the package holds"""
    states = package.states
    if not states or cid not in states or not places:
        return ''
    s = states[cid]
    if s.kind == STATE_FINAL or behind:
        return _('The saved state of this channel cannot be used to close it yourself', context='ChannelBackup')
    if s.kind == STATE_STALE:
        return _('Payment in progress: the state is written when it ends', context='ChannelBackup')
    holding = []
    for p in places:
        ws = valid_written_state(p)
        w = ((ws or {}).get('states') or {}).get(cid.hex())
        if w and [w[0], w[1]] == [s.ctn, STATE_CLEAN] and not p.get('error'):
            holding.append((p, w))
    for p, w in holding:
        if p.get('id') in verified:
            return _('State written · No. {} · {}', context='ChannelBackup').format(s.ctn, _fmt_when(w[2]))
    if holding:  # written, not verified in this process yet: the first line says «Checking the file…» (edit E2)
        return ''
    if any(in_state_grace(p, package, anchors, now) for p in places):
        return ''
    lacking = []
    for p in places:
        ws = valid_written_state(p)
        w = ((ws or {}).get('states') or {}).get(cid.hex())
        if not (w and [w[0], w[1]] == [s.ctn, s.kind]) and anchors and p.get('id') in anchors:
            lacking.append(anchors[p['id']])
    since = min(lacking) if lacking else s.saved_at
    return _('State not written since {}', context='ChannelBackup').format(_fmt_when(since))


class _RoundFinish:
    """collects the results of a round's places; once all came (or stalled), the notification and the dot (edit E5)"""

    def __init__(self, owner: QEChannelBackup, package: Package, new_incoming: FrozenSet[bytes], place_ids: List[str],
                 before: Optional[Dict[str, Optional[str]]] = None, *, explicit: Set[str] = frozenset(), first: bool = False):
        self.owner = owner
        self.explicit = frozenset(explicit)  # the places a request asked for
        self.first = first                   # the first round of the process
        self.package = package
        self.new_incoming = new_incoming
        self.waiting = set(place_ids)
        self.results = {}
        self.ran = set()  # the places whose job ran (finished, not skipped)
        self.before = dict(before or {})
        self._armed = False
        self._lock = threading.Lock()
        self._fired = False

    def skip(self, place_id: str) -> None:
        with self._lock:
            self.waiting.discard(place_id)
            store_place = self.owner._place(place_id) or {}
            self.results[place_id] = PlaceResult(
                store_place.get('written_hash') == (self.package.hash.hex() if self.package.hash else None)
                and not store_place.get('error'), store_place.get('error'))

    def finished(self, place_id: str, result: PlaceResult) -> None:
        with self._lock:
            self.waiting.discard(place_id)
            self.results[place_id] = result
            # BR-722 (plan v2 D6 + check E3): a retry by itself that ends with the refusal stored before it is no news (in state 3
            # the dot would come back after every one); in the first round only when the refusal was merely kept
            same = result.error in FAILED and (result.kept or result.error == self.before.get(place_id))
            if not (same and place_id not in self.explicit and (not self.first or result.kept)):
                self.ran.add(place_id)
        self._maybe_fire()

    def armed(self) -> None:
        with self._lock:
            self._armed = True
        self._maybe_fire()

    def _maybe_fire(self) -> None:
        with self._lock:
            if not self._armed or self.waiting or self._fired:
                return
            self._fired = True
            results = dict(self.results)
            ran = frozenset(self.ran)
        try:
            self.owner._round_finished(self.package, self.new_incoming, results, ran, self.before)
        except Exception:
            _logger.exception('channel backup: the end of a round')
