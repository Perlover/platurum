"""Platurum (BR-259, track open-gate, plan v2 + edits E1-E3 of its re-check): an OWN channel opening of the Android
window waits until the wallet's one channel backup (qechannelbackup.py) is written to every ticked file, and only then
its funding transaction goes to the network.

Who does what:
- the core (lnworker._open_channel_coroutine) calls begin() / abandon() / mark_sent() / refused() / hold() / end() of
  the gate it was handed, on the asyncio thread; the ONE way a held opening ends — sent or cancelled — is
  lnworker.finish_held_opening, for the live gate and after a restart alike (plan v2 Р9);
- a channel is held ONLY by its mark gate[cid] (written by begin() before the funding tx enters the wallet) without
  `sent` (plan v2 Р7, the coordinator's decision on F1): a channel with no mark goes as upstream's;
- the gate resolves ONCE (_resolve, on the asyncio thread only): the first of "every ticked file holds a package with
  the channel" (П), «Yes» after the return from "Share", «Cancel opening» (Р3);
- after a restart, a held channel is sent by itself only while the mark is younger than AUTO_SEND_AGE, its inputs are
  unspent and it is OPENING; else the person decides on the state row of the Channels tab (Р8);
- the GUI thread: the badge of the opening window, the states of the progress window, the rows of state 1.

BR-727 (track copy-heals, plan v2 D4-D6): the window follows the places, not only its own request. A write or an error any round records
is looked at again on the asyncio thread; the condition of the sending is the same (a round of the gate done, every place holds the
channel and has no error); the reason shown is the place's stored error. Once the round the opening or «Retry» asked for ended without a
sending, an opening — in its window or in its row — is sent by itself only while its mark is younger than AUTO_SEND_AGE.

Every value it keeps is in the `gate` field of the one store key of slice 1 (qechannelbackup.update_store).
"""
import asyncio
import dataclasses
import threading
import time
import weakref
from types import MappingProxyType
from typing import TYPE_CHECKING, Optional, Dict, List, Callable, Collection, Mapping, Any, Tuple

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot, pyqtProperty

from electrum.i18n import _, ngettext
from electrum.logging import get_logger
from electrum.util import register_callback, unregister_callback, get_asyncio_loop
from electrum.lnchannel import ChannelState
from electrum.address_synchronizer import TX_HEIGHT_LOCAL

from . import platurum_messages
from .qechannelbackup import (load_store, update_store, set_gate, clear_gate, WalletStopped, StateView, FAILED, STOPPED,
                              place_status_text, PlaceResult, place_label, is_cloud_place, no_cloud_in_build,
                              nocloud_line, manual_counts)

if TYPE_CHECKING:
    from electrum.wallet import Abstract_Wallet
    from electrum.lnchannel import Channel
    from .qechannelbackup import QEChannelBackup

_logger = get_logger(__name__)

# every live gate object of the process (a release of the registry wakes the others of the same wallet, edit E1)
_live_objects = weakref.WeakSet()

# the thresholds of the plan (v2 Р4, Р8); the cells shorten them on the instance
GATE_WAIT = 15.0                 # s: no decision within it, or a place failed -> backup_failed (the gate's own wait)
AUTO_SEND_AGE = 24 * 3600        # s: after a restart a held opening is sent by itself only while its mark is younger
ABANDON_BLOCKS = 1000            # blocks since the opening (init_height): older -> only «Cancel opening»


class GateStopped(Exception):
    """the wallet stopped before the gate's mark was saved: nothing entered the wallet, nothing was sent"""


class ChannelOpeningCancelled(Exception):
    pass


class ChannelOpeningNotSent(Exception):
    pass


def _cancelled_text() -> str:
    return _('Opening cancelled. Your funds have not moved.', context='ChannelBackup')


def _unverified_text() -> str:
    return _('The opening transaction did not pass its signature check and was not sent. Your funds have not moved.',
             context='ChannelBackup')


def _question_text() -> str:
    """what the person answers for, before the opening goes on their word: on a computer the wallet has seen the file itself"""
    if platurum_messages.on_computer():
        return _('Is the saved file kept outside this computer?', context='ChannelBackup')
    return _('Did you send the backup?', context='ChannelBackup')


def _not_in_file_text() -> str:
    return _('The saved file does not hold this channel. Save it again.', context='ChannelBackup')


def _notsent_text() -> str:
    return _('The opening transaction was not sent: this channel cannot be opened any more. Cancel the opening: your '
             'funds have not moved.', context='ChannelBackup')


# ------------------------------------------------------------------------------------------------- the facts

def funding_height(wallet, chan) -> int:
    return wallet.adb.get_tx_height(chan.funding_outpoint.txid).height()


def held(wallet, chan, store: dict) -> bool:
    """plan v2 Р7: own ∧ the mark ∧ no `sent` ∧ the funding tx LOCAL (a missing tx reads LOCAL) ∧ not REDEEMED"""
    if chan.is_backup() or not chan.is_initiator():
        return False
    mark = store['gate'].get(chan.channel_id.hex())
    if not isinstance(mark, dict) or mark.get('sent'):
        return False
    if chan.get_state() == ChannelState.REDEEMED:
        return False
    return funding_height(wallet, chan) == TX_HEIGHT_LOCAL


def held_funding_txids(wallet) -> Dict[str, bytes]:
    """txid -> channel id of every held opening of the wallet (the transaction page hides its five actions, Р10)"""
    lw = getattr(wallet, 'lnworker', None)
    if lw is None:
        return {}
    store = load_store(wallet.db)
    if not store['gate']:
        return {}
    out = {}
    for cid, chan in lw.channels.items():
        if held(wallet, chan, store):
            out[chan.funding_outpoint.txid] = cid
    return out


def _inputs_unspent(wallet, tx) -> bool:
    txid = tx.txid()
    for txin in tx.inputs():
        spender = wallet.db.get_spent_outpoint(txin.prevout.txid.hex(), txin.prevout.out_idx)
        if spender is not None and spender != txid:
            return False
    return True


def _complete_tx(wallet, chan):
    tx = wallet.db.get_transaction(chan.funding_outpoint.txid)
    if tx is None or not tx.is_complete() or tx.txid() != chan.funding_outpoint.txid:
        return None
    return tx


def _places(store) -> List[dict]:
    """every place of the backup (BR-260, plan v1 D3): a cloud place is waited for as a file place; one no build serves is a
    place without access — the opening waits, never «written» without it"""
    return list(store['places'])


def _names(places: List[dict]) -> str:
    first = place_label(places[0])  # BR-260 (plan v2 D4): «Google Drive» for a place in the cloud
    others = len(places) - 1
    if others <= 0:
        return first
    return ngettext('{} and {} more place', '{} and {} more places', others,
                    context='ChannelBackup').format(first, others)


def _is_missing(p: dict, notes: Mapping[str, Collection[str]]) -> bool:
    """BR-726: the provider answered that the file is not there, not long enough to name it `gone`"""
    return p.get('error') == 'io' and 'missing' in notes.get(p.get('id'), ())


def all_written(store: dict, cid: bytes) -> bool:
    """П (plan v2 Р3), read from the store: every file place holds a package with the channel, without an error"""
    h = cid.hex()
    return all(h in (p.get('written_ids') or []) and not p.get('error') for p in _places(store))


def badge_view(store: dict, *, nokeys: bool,
               notes: Mapping[str, Collection[str]] = MappingProxyType({})) -> Dict[str, Any]:
    """the badge of the opening window (design v2 §2.1); BR-726: `notes` — see QEChannelBackup.place_notes"""
    places = [] if nokeys else _places(store)
    manual = bool(store.get('manual')) if nokeys else manual_counts(store)
    title = _('Channel backup', context='ChannelBackup')
    if not places and not manual:
        return {'chosen': False, 'tone': 'none', 'title': title,
                'line': _('First choose where to keep it. Until then you cannot connect or open a channel.',
                          context='ChannelBackup'), 'sub': ''}
    failing = [p for p in places if p.get('error') in FAILED or _is_missing(p, notes)]
    if failing:
        return {'chosen': True, 'tone': 'noaccess', 'title': title,
                'line': (nocloud_line() if is_cloud_place(failing[0]) and no_cloud_in_build()  # BR-346
                         else _('No access to {}', context='ChannelBackup').format(place_label(failing[0]))),
                'sub': _('Opening will wait until the backup is written. Check the place or choose another.',
                         context='ChannelBackup')}
    # on a computer also a file that was not written for another reason (a full disk, a folder that does not answer): the card that says
    # why is not seen from the window of the opening
    unwritten = [p for p in places if p.get('error') in ('io', 'timeout')] if platurum_messages.on_computer() else []
    if unwritten:
        return {'chosen': True, 'tone': 'noaccess', 'title': title, 'line': place_label(unwritten[0]),
                'sub': _('Opening will wait until the backup is written. Check the place or choose another.',
                         context='ChannelBackup')}
    if not places:
        line = (_('Save manually · you save it to a file after opening', context='ChannelBackup') if platurum_messages.on_computer()
                else _('Share manually · you send it after opening', context='ChannelBackup'))
    elif manual:
        line = _('{} · updates by itself · and manually', context='ChannelBackup').format(place_label(places[0]))
    elif len(places) == 1:
        line = _('{} · updates by itself', context='ChannelBackup').format(place_label(places[0]))
    else:
        n = len(places) - 1
        line = ngettext('{} and {} more · updates by itself', '{} and {} more · updates by itself', n,
                        context='ChannelBackup').format(place_label(places[0]), n)
    return {'chosen': True, 'tone': 'calm', 'title': title, 'line': line, 'sub': ''}


# ------------------------------------------------------------------------------------------------- one opening

@dataclasses.dataclass
class _Gate:
    cid: bytes
    chan: Any
    live: bool                              # held by the coroutine of this process' opening
    phase: str = 'new'                      # new | saving | backup_failed | ask_sent | sending | cancelling |
                                            # restart | decide | cancel_only
    resolution: Optional[str] = None        # written | yes | cancel
    auto: bool = False                      # nobody's request is under way (a restart's first look; the asked round
                                            # ended without a sending): П sends only while the mark is fresh
    rounds_done: int = 0
    round_no: int = 0
    results: Dict[str, PlaceResult] = dataclasses.field(default_factory=dict)
    future: Optional[asyncio.Future] = None
    timer: Any = None
    timed_out: bool = False
    share_ids: frozenset = frozenset()
    not_saved: str = ''                     # on a computer: why the last «Save manually» saved nothing
    shown: bool = False                     # its row was shown in this process (the dot is raised once)
    told: Optional[tuple] = None            # BR-727, BR-726: what the window was last redrawn for (_window_facts)


class QEChannelGate(QObject):
    """the gate of ONE loaded wallet (made by QEWallet beside its QEChannelBackup)"""

    # (wallet path, channel id) -> the object that holds that opening live (edit E1: the whole process)
    _registry = {}  # type: Dict[Tuple[Any, bytes], 'QEChannelGate']
    _registry_lock = threading.Lock()

    liveChanged = pyqtSignal()
    badgeChanged = pyqtSignal()
    _liveSignal = pyqtSignal()

    gate_wait = GATE_WAIT
    auto_send_age = AUTO_SEND_AGE
    abandon_blocks = ABANDON_BLOCKS

    def __init__(self, wallet: 'Abstract_Wallet', backup: 'QEChannelBackup', *, parent=None):
        QObject.__init__(self, parent)
        self.wallet = wallet
        self.backup = backup
        self._key = wallet.storage.path if getattr(wallet, 'storage', None) else id(wallet)
        self._lock = threading.RLock()
        self._gates = {}  # type: Dict[bytes, _Gate]
        self._outcomes = {}  # cid -> 'written' | 'yes' | 'manual_only'
        self._live_cid = None  # type: Optional[bytes]
        self._rebroadcast = set()
        self._stopping = False
        self._synced = False
        _live_objects.add(self)
        backup.gated_rows = self.gated_rows
        backup.changed.connect(self._on_backup_changed)
        backup.recorded_listeners.append(self._on_recorded)
        self._liveSignal.connect(self.liveChanged)
        self._cb_up_to_date = self._on_up_to_date
        self._cb_channels = self._on_channels_updated
        # the wallet sets its own "up to date" in ITS handler of adb_set_up_to_date and then fires wallet_updated (the
        # regtest stand, R5: a handler of adb_set_up_to_date alone ran first and saw it still false)
        register_callback(self._cb_up_to_date, ['adb_set_up_to_date', 'wallet_updated'])
        register_callback(self._cb_channels, ['channels_updated'])
        try:
            if wallet.is_up_to_date():
                self._synced = True
                self._post(self._scan)
        except Exception:
            pass

    # --- life ---

    def stop(self) -> None:
        """no send after this: the waits end with an exception in their coroutine, the listeners go (edit F11)"""
        if self._stopping:
            return
        self._stopping = True
        try:
            unregister_callback(self._cb_up_to_date)
            unregister_callback(self._cb_channels)
        except Exception:
            pass
        if self._on_recorded in self.backup.recorded_listeners:
            self.backup.recorded_listeners.remove(self._on_recorded)
        with self._lock:
            gates = list(self._gates.values())
        for g in gates:
            if g.timer is not None:
                g.timer.cancel()
            if g.future is not None:
                fut = g.future
                try:
                    fut.get_loop().call_soon_threadsafe(lambda f=fut: f.done() or f.cancel())
                except RuntimeError:
                    pass
        with QEChannelGate._registry_lock:
            released = [k for k, v in QEChannelGate._registry.items() if v is self]
            for k in released:
                QEChannelGate._registry.pop(k, None)
            others = [o for o in list(_live_objects) if o is not self and o._key == self._key]
        if released:  # edit E1: the release wakes the evaluation of every other object of this wallet
            for o in others:
                o._post(o._scan)
        if getattr(self.backup, 'gated_rows', None) == self.gated_rows:
            self.backup.gated_rows = lambda: []

    def _alive(self) -> bool:
        return not self._stopping and self.backup.alive()

    @property
    def lnworker(self):
        return self.wallet.lnworker

    def _store(self) -> dict:
        return load_store(self.wallet.db)

    def _post(self, fn, *args) -> None:
        try:
            get_asyncio_loop().call_soon_threadsafe(fn, *args)
        except RuntimeError:
            pass

    def _changed(self) -> None:
        self._liveSignal.emit()
        try:
            self.backup._signal()
        except Exception:
            pass

    # --- the registry (edit E1) ---

    def _take(self, cid: bytes) -> None:
        with QEChannelGate._registry_lock:
            QEChannelGate._registry[(self._key, cid)] = self

    def _release(self, cid: bytes) -> None:
        with QEChannelGate._registry_lock:
            if QEChannelGate._registry.get((self._key, cid)) is self:
                QEChannelGate._registry.pop((self._key, cid), None)
            others = [o for o in list(_live_objects) if o is not self and o._key == self._key]
        for o in others:  # the release wakes the restart evaluation of every other object of this wallet
            o._post(o._scan)

    def _taken_elsewhere(self, cid: bytes) -> bool:
        with QEChannelGate._registry_lock:
            owner = QEChannelGate._registry.get((self._key, cid))
        return owner is not None and owner is not self

    # --- the core's calls (asyncio thread) ---

    def begin(self, chan: 'Channel') -> None:
        """plan v2 Р2 (2): the mark, saved, BEFORE the funding tx enters the wallet; any exception -> nothing enters it"""
        cid = chan.channel_id
        self._take(cid)
        try:
            if not self._alive():
                raise WalletStopped()
            set_gate(self.wallet.db, cid, int(time.time()), wallet=self.wallet)
        except WalletStopped as e:
            self._release(cid)
            raise GateStopped() from e
        except BaseException:
            self._release(cid)
            raise
        with self._lock:
            self._gates[cid] = _Gate(cid=cid, chan=chan, live=True)
            self._live_cid = cid

    def abandon(self, chan: 'Channel') -> None:
        """the funding tx is not complete (no keys to sign): nothing to hold"""
        try:
            clear_gate(self.wallet.db, chan.channel_id, wallet=self.wallet)
        except WalletStopped:
            pass

    def mark_sent(self, chan: 'Channel') -> None:
        """plan v2 Р9: "a send was attempted", saved before the broadcast; a stopped wallet raises (nothing is sent)"""
        cid = chan.channel_id.hex()
        now = int(time.time())

        def fn(store):
            mark = dict(store['gate'].get(cid) or {'since': now})
            mark['sent'] = now
            store['gate'][cid] = mark
        update_store(self.wallet.db, fn, wallet=self.wallet, alive=self._alive)
        with self._lock:
            self._rebroadcast.add(chan.channel_id)  # sent in this process: no "repeated send" of Р8 here
            self._outcomes.setdefault(chan.channel_id, 'recoverable')

    def refused(self, chan: 'Channel') -> None:
        raise ChannelOpeningNotSent(_notsent_text())

    def unverified(self, chan: 'Channel') -> None:
        """upstream-490 E10: the signed funding tx failed the wallet's script check (its local copy is gone already):
        nothing to hold, nothing is sent"""
        self.abandon(chan)
        raise ChannelOpeningNotSent(_unverified_text())

    def end(self, chan: 'Channel') -> None:
        """edit E2: whatever ended the coroutine after begin(), the opening is released; one still held is handed to
        the evaluation of this process at once (its row shows without a restart)"""
        cid = chan.channel_id
        with self._lock:
            g = self._gates.get(cid)
            if g is not None and g.live:
                if g.timer is not None:
                    g.timer.cancel()
                del self._gates[cid]
            if self._live_cid == cid:
                self._live_cid = None
        self._release(cid)
        if not self._stopping:
            self._post(self._scan, cid)
        self._changed()

    async def hold(self, chan: 'Channel', funding_tx) -> None:
        """plan v2 Р2 (7б), Р3, Р4: request the write, wait for the ONE decision, end through finish_held_opening"""
        cid = chan.channel_id
        loop = asyncio.get_running_loop()
        with self._lock:
            g = self._gates[cid]
            g.future = loop.create_future()
        if self._stopping:  # fix round 1 (A N2): stop() ran before the future existed — it could not cancel it
            raise GateStopped()
        store = self._store()
        if not _places(store) and manual_counts(store):
            self._resolve(g, 'written')  # only "Share manually": no saving (design v2 §2.4)
        else:
            # review round 1 A-F2 (drive-account): no place and no «Share manually» — the last place was unticked after
            # "Open Channel…" passed — is no "written": the round and _evaluate (E3's guard) decide, nothing is sent
            self._request(g, None)
        try:
            kind = await g.future
        except asyncio.CancelledError:  # stop(): the wallet goes, nothing is sent
            if g.future.cancelled():
                raise GateStopped()
            raise
        if kind in ('written', 'yes'):
            with self._lock:
                self._outcomes[cid] = kind if _places(self._store()) else 'manual_only'
            ok = await self.lnworker.finish_held_opening(chan, send=True, mark_sent=lambda: self.mark_sent(chan))
            if not ok:
                raise ChannelOpeningNotSent(_notsent_text())
            return
        await self.lnworker.finish_held_opening(chan, send=False)
        self._clear(cid)
        raise ChannelOpeningCancelled(_cancelled_text())

    # --- the decision (asyncio thread) ---

    def _resolve(self, g: _Gate, kind: str) -> bool:
        """edit D3 / plan v2 Р3: the first resolution wins; every later one is a no-op"""
        with self._lock:
            if g.resolution is not None:
                _logger.info(f'channel gate {g.cid.hex()[:16]}: {kind} after {g.resolution}: ignored')
                return False
            g.resolution = kind
            g.phase = 'sending' if kind in ('written', 'yes') else 'cancelling'
            if g.timer is not None:
                g.timer.cancel()
                g.timer = None
        _logger.info(f'channel gate {g.cid.hex()[:16]}: resolved {kind}')
        if g.live:
            if g.future is not None and not g.future.done():
                g.future.set_result(kind)
        else:
            asyncio.ensure_future(self._finish_restart(g, kind), loop=get_asyncio_loop())
        self._changed()
        return True

    def _request(self, g: _Gate, place_ids) -> None:
        loop = get_asyncio_loop()
        with self._lock:
            g.round_no += 1
            n = g.round_no
            if g.live:
                g.phase = 'saving'
            g.timed_out = False
            if g.timer is not None:
                g.timer.cancel()
            g.timer = loop.call_later(self.gate_wait, self._on_timeout, g.cid, n)
        r = self.backup.request_write(place_ids)
        for pid, fut in r.results.items():
            fut.add_done_callback(lambda f, pid=pid: self._post(self._on_place_result, g.cid, n, pid, f.result()))
        r.done.add_done_callback(lambda _f: self._post(self._on_round_done, g.cid, n))
        self._changed()

    def _gate(self, cid: bytes) -> Optional[_Gate]:
        with self._lock:
            return self._gates.get(cid)

    def _on_place_result(self, cid, n, pid, result: PlaceResult) -> None:
        g = self._gate(cid)
        if g is None or g.resolution is not None:
            return
        with self._lock:
            # BR-379 (track drive-account, plan v2 A6 + check B1): `gone` of a place that left the store is no result of a place
            # the gate waits for — kept, it would count again if the id came back (a return on the page, a new place's id, R8)
            if result.error == 'gone' and pid not in {p['id'] for p in _places(self._store())}:
                g.results.pop(pid, None)
            else:
                g.results[pid] = result
        self._evaluate(g)

    def _on_round_done(self, cid, n) -> None:
        g = self._gate(cid)
        if g is None:
            return
        with self._lock:
            g.rounds_done += 1
        self._evaluate(g)
        with self._lock:
            if g.resolution is None and n == g.round_no:  # BR-727 (plan v2 D6): the asked round sent nothing — after _evaluate
                g.auto = True

    def _on_timeout(self, cid, n) -> None:
        g = self._gate(cid)
        if g is None or g.resolution is not None or n != g.round_no:
            return
        with self._lock:
            g.timed_out = True
            g.timer = None
        self._evaluate(g)

    def _evaluate(self, g: _Gate) -> None:
        """П and what the window or the row shows (plan v2 Р3, Р4, Р8)"""
        if g.resolution is not None or self._stopping:
            return
        store = self._store()
        store['manual'] = manual_counts(store)
        if g.phase == 'cancel_only':
            return
        # BR-379 (plan v2 check E3): `written` only with a place stored (or «Share manually») — all_written of no place is True,
        # and a gate whose last place was removed while it waited would send a funding transaction with no backup anywhere
        if g.rounds_done >= 1 and (_places(store) or store.get('manual')) and all_written(store, g.cid):
            if not g.auto or self._fresh(store, g.cid):
                self._resolve(g, 'written')
                return
        stored = {p['id'] for p in _places(store)}  # BR-379 (plan v2 A6): a place that left the store fails nothing
        failed = any(not r.ok for pid, r in g.results.items() if pid in stored)
        # BR-382 (track backup-honest, plan v2 D6): no place and no «Share manually» after a round — nothing can be written,
        # the window says so at once, not after gate_wait; the timer stays armed (a later success still decides above)
        nowhere = g.rounds_done >= 1 and not _places(store) and not store.get('manual')
        if g.live:
            if g.phase == 'saving' and (failed or g.timed_out or nowhere):
                with self._lock:
                    g.phase = 'backup_failed'
                g.told = self._window_facts(g, store)
                self._changed()
            return
        if g.phase in ('saving', 'restart') and (failed or g.timed_out or g.rounds_done >= 1):
            with self._lock:
                g.phase = 'decide'  # `auto` stays: only the person's Retry / «Yes» sends an opening older than 24 h
            self._show(g)

    def _on_recorded(self) -> None:
        """BR-727 (plan v2 D4): a place's write or error is in the store. The writer's thread, maybe under the backup's lock: only
        posted, nothing of the gate or the store is touched here"""
        self._post(self._look_again)

    def _look_again(self) -> None:
        if self._stopping:
            return
        with self._lock:
            waiting = [g for g in self._gates.values() if g.resolution is None]
        for g in waiting:
            self._evaluate(g)
            if g.live and g.phase == 'backup_failed' and g.resolution is None:
                facts = self._window_facts(g, self._store())
                if facts != g.told:  # only a new reason redraws the window: its buttons are made anew then
                    g.told = facts
                    self._liveSignal.emit()

    def _failing(self, g: _Gate, store) -> List[Tuple[str, str]]:
        """BR-727 (plan v2 D5): (place id, error) of every place that holds the opening, the first to name first: the place's stored
        error; the gate's own answer only for a place without one that does not hold the channel"""
        h = g.cid.hex()
        with self._lock:  # fix round 1 (B N1): the asyncio thread writes g.results; this runs on the GUI thread too
            results = dict(g.results)
        out = []
        for p in _places(store):
            error, r = p.get('error'), results.get(p['id'])
            if not error and r is not None and not r.ok and h not in (p.get('written_ids') or []):
                error = r.error
            if error:
                out.append((p['id'], error))

        def rank(item):
            return next((i for i, kinds in enumerate((FAILED, STOPPED, ('locked',))) if item[1] in kinds), 3)
        return sorted(out, key=rank)

    def _window_facts(self, g: _Gate, store) -> tuple:
        failing, notes = self._failing(g, store), self.backup.place_notes()
        return failing, [notes.get(pid) for pid, _error in failing], self._is_only_too_old(g, store)

    def _is_only_too_old(self, g: _Gate, store) -> bool:
        """BR-726: every place holds the opening, so its backup is saved; it is not sent only because it is older than
        AUTO_SEND_AGE: the person decides. (all_written of no place is True: «Share manually» alone saved nothing)"""
        return bool(_places(store)) and all_written(store, g.cid) and not self._fresh(store, g.cid)

    def _fresh(self, store, cid: bytes) -> bool:
        mark = store['gate'].get(cid.hex()) or {}
        since = mark.get('since')
        return bool(since) and time.time() - int(since) < self.auto_send_age

    # --- after a restart (asyncio thread) ---

    def _own_event(self, source) -> bool:
        """fix round 2: the callbacks are process-wide — an event of ANOTHER wallet costs nothing (the identity test comes
        first); an event of its own wallet after that wallet stopped ends this gate (no further callback reaches it)"""
        if self._stopping or (source is not self.wallet and source is not getattr(self.wallet, 'adb', None)):
            return False
        if not self._alive():
            self.stop()
            return False
        return True

    def _on_up_to_date(self, source=None, *args) -> None:
        # adb_set_up_to_date carries the wallet's adb, wallet_updated the wallet
        if not self._own_event(source):
            return
        try:
            if not self.wallet.is_up_to_date():
                return
        except Exception:
            return
        self._synced = True
        self._scan()

    def _on_channels_updated(self, wallet=None, *args) -> None:
        if not self._own_event(wallet) or not self._synced:
            return
        self._scan()

    def _scan(self, handed: Optional[bytes] = None) -> None:
        """plan v2 Р7, Р8 + edits E1, E2: the marked openings without a live owner — a cid handed over by end() at once,
        the others only after the wallet was synchronised in this process (before it, "LOCAL" and "inputs unspent" mean
        nothing); the marks of channels that left are cleared"""
        if self._stopping:
            return
        lw = self.lnworker
        if lw is None:
            return
        store = self._store()
        channels = lw.channels
        changed = False
        for hexid, mark in list(store['gate'].items()):
            cid = bytes.fromhex(hexid)
            with self._lock:
                g = self._gates.get(cid)
            if (g is not None and g.live) or self._taken_elsewhere(cid):
                continue  # an opening going on now: never taken by the evaluation (edit E1)
            chan = channels.get(cid)
            if chan is None or chan.get_state() == ChannelState.REDEEMED \
                    or funding_height(self.wallet, chan) != TX_HEIGHT_LOCAL:
                self._clear(cid)  # gone, redeemed, or its funding tx was seen: the mark goes (Р7)
                if g is not None:
                    with self._lock:
                        self._gates.pop(cid, None)
                changed = True
                continue
            if not self._synced and cid != handed:
                continue
            if isinstance(mark, dict) and mark.get('sent'):
                self._maybe_rebroadcast(chan, store)
                continue
            if g is not None:
                if g.phase != 'cancel_only' and g.resolution is None and self._cancel_only(chan):
                    with self._lock:
                        g.phase = 'cancel_only'
                    changed = True
                continue
            if not held(self.wallet, chan, store):
                continue
            g = _Gate(cid=cid, chan=chan, live=False, phase='restart', auto=True)
            with self._lock:
                self._gates[cid] = g
            changed = True
            if self._cancel_only(chan):
                g.phase = 'cancel_only'
                self._show(g)
            else:
                self._request(g, None)
        if changed:
            self._changed()

    def _cancel_only(self, chan) -> bool:
        """plan v2 Р8: no complete tx, older than ABANDON_BLOCKS, an input spent elsewhere, or no longer OPENING"""
        tx = _complete_tx(self.wallet, chan)
        if tx is None or chan.get_state() != ChannelState.OPENING or not _inputs_unspent(self.wallet, tx):
            return True
        init_height = chan.storage.get('init_height')
        if not init_height:
            return True
        return self.wallet.adb.get_local_height() - int(init_height) > self.abandon_blocks

    def _maybe_rebroadcast(self, chan, store) -> None:
        """plan v2 Р8: a send was attempted and the tx is still LOCAL: one more send under the same freshness rule"""
        cid = chan.channel_id
        if not self._alive():  # fix round 1 (A N4): a stopped wallet never broadcasts (brief item 7)
            return
        if cid in self._rebroadcast or funding_height(self.wallet, chan) != TX_HEIGHT_LOCAL:
            return
        if not self._fresh(store, cid):
            return
        self._rebroadcast.add(cid)

        async def again():
            if not self._alive():
                return
            try:
                await self.lnworker.finish_held_opening(chan, send=True)
            except Exception:
                _logger.exception('channel gate: the repeated send')
        asyncio.ensure_future(again(), loop=get_asyncio_loop())

    async def _finish_restart(self, g: _Gate, kind: str) -> None:
        try:
            if kind in ('written', 'yes') and self._cancel_only(g.chan):
                # fix round 1 (A N3): the ~1000 blocks (or a spent input) crossed while the row waited: nothing is sent
                with self._lock:
                    g.phase = 'cancel_only'
                    g.resolution = None
                self._show(g)
            elif kind in ('written', 'yes'):
                ok = await self.lnworker.finish_held_opening(g.chan, send=True, mark_sent=lambda: self.mark_sent(g.chan))
                if ok:
                    with self._lock:
                        self._gates.pop(g.cid, None)
                else:  # refused before any send was attempted (no `sent`): only «Cancel opening» (edit F3)
                    with self._lock:
                        g.phase = 'cancel_only'
                        g.resolution = None
                    self._show(g)
            else:
                await self.lnworker.finish_held_opening(g.chan, send=False)
                self._clear(g.cid)
                with self._lock:
                    self._gates.pop(g.cid, None)
        except Exception:
            _logger.exception('channel gate: the end of a held opening after a restart')
        self._changed()

    def _clear(self, cid: bytes) -> None:
        try:
            clear_gate(self.wallet.db, cid, wallet=self.wallet)
        except WalletStopped:
            pass

    def _show(self, g: _Gate) -> None:
        """the row of state 1 is shown; the dot of the Channels tab once per process and channel (plan v2 Р8)"""
        first = not g.shown
        g.shown = True
        if first:
            try:
                def fn(st):
                    st['dot'] = True
                    self.backup._light_inside(set())  # BR-729: the backup's row leads to it, also one pressed before
                update_store(self.wallet.db, fn, wallet=self.wallet, alive=self._alive)
            except WalletStopped:
                pass
        self._changed()

    # --- the person's actions ---

    @pyqtSlot(str, str)
    def act(self, action: str, cid_hex: str) -> None:
        """the buttons of the progress window (retry, manual, cancel, yes, no) and of the row of state 1 (gate_*)"""
        action = action[5:] if action.startswith('gate_') else action
        try:
            cid = bytes.fromhex(cid_hex) if cid_hex else self._live_cid
        except ValueError:
            return
        if cid is None:
            return
        if action == 'manual':
            g = self._gate(cid)
            if g is None or g.resolution is not None or g.phase == 'cancel_only':
                return
            if platurum_messages.on_computer():
                with self._lock:
                    g.not_saved = ''
                self.backup.save_as(lambda ids, why: self._post(self._saved, cid, ids, why))
                return
            ids = self.backup.package().ids
            self.backup.share(on_return=lambda: self._post(self._asked, cid, ids))
            return
        self._post(self._act_on_loop, action, cid)

    def _asked(self, cid: bytes, ids) -> None:
        g = self._gate(cid)
        if g is None or g.resolution is not None or g.phase == 'cancel_only':  # fix round 1 (A N3)
            return
        with self._lock:
            g.share_ids = frozenset(ids)
            g.phase = 'ask_sent'
        self._changed()

    def _saved(self, cid: bytes, ids, why: str) -> None:
        """on a computer: a «Save manually» has ended, maybe not the last one that was begun. The question is asked only of a file that
        holds this channel"""
        g = self._gate(cid)
        if g is None or g.resolution is not None or g.phase == 'cancel_only':
            return
        if not why and cid not in ids:
            why = _not_in_file_text()
        with self._lock:
            if why and g.phase == 'ask_sent':
                return  # another file is saved already
            g.not_saved = why
            if not why:
                g.share_ids = frozenset(ids)
                g.phase = 'ask_sent'
        self._changed()

    def _act_on_loop(self, action: str, cid: bytes) -> None:
        g = self._gate(cid)
        if g is None:
            return
        if action == 'cancel':
            self._resolve(g, 'cancel')
            return
        if g.phase == 'cancel_only' or g.resolution is not None:
            return
        if action == 'retry':
            failed = [pid for pid, _error in self._failing(g, self._store())]
            with self._lock:
                g.auto = False
                g.not_saved = ''
                for pid in [pid for pid, r in g.results.items() if not r.ok]:  # also of a place written since (check E6)
                    g.results.pop(pid, None)
            # nothing fails: every place is asked, but the sending does not wait for their reads: `rounds_done` counts the rounds before
            # too, so the store may decide at the first place's answer in the window, at once in the row (BR-748)
            self._request(g, failed or None)
            if not g.live:
                with self._lock:
                    g.phase = 'decide'
        elif action == 'yes' and g.phase == 'ask_sent' and platurum_messages.on_computer() and cid not in g.share_ids:
            with self._lock:
                g.not_saved = _not_in_file_text()
                g.phase = 'backup_failed' if g.live else 'decide'
            self._changed()
        elif action == 'yes' and g.phase == 'ask_sent':
            if self._resolve(g, 'yes'):
                try:
                    self.backup.record_shared(g.share_ids)
                except WalletStopped:
                    pass
        elif action == 'no' and g.phase == 'ask_sent':
            with self._lock:
                g.phase = 'backup_failed' if g.live else 'decide'
            self._changed()

    # --- what the GUI shows ---

    def _alias(self, cid: bytes) -> str:
        return self.backup._node_alias(cid)

    def _reason(self, p: dict, error: Optional[str]) -> str:
        """the line under [own.fail.text]: why this place failed (plan v2 Р4)"""
        cloud = is_cloud_place(p)
        if cloud and no_cloud_in_build():  # BR-346: the build without Drive — one line, whatever the error
            return nocloud_line()
        if error in ('no_access', 'gone'):
            return (_('No access to Google Drive.', context='ChannelBackup') if cloud
                    else _('No access to the file.', context='ChannelBackup'))
        if _is_missing(dict(p, error=error), self.backup.place_notes()):
            return _('No access to the file.', context='ChannelBackup')
        if error == 'io':  # BR-260 (plan v2 E8): a place in the cloud is «Google Drive» whatever its provider field holds
            return _('{} does not answer.', context='ChannelBackup').format(
                # (on a computer the provider of a file is its whole path)
                place_label(p) if cloud or platurum_messages.on_computer() else (p.get('provider') or p.get('name')))
        # the sheet's line of slice 1; BR-267 (plan v2 D7): the two stops of rule (г)
        if error in ('unreadable', 'other_node', 'diverged', 'second_device', 'state_ahead', 'state_conflict'):
            return place_status_text(dict(p, error=error), self.backup.package(), set(), in_sheet=True,
                                     node_name=self.backup._node_name)
        return _('Writing takes too long.', context='ChannelBackup')

    def _fail_lines(self, g: _Gate, store) -> List[str]:
        places = {p['id']: p for p in _places(store)}
        failing = self._failing(g, store)
        with self._lock:
            answered, timed_out = set(g.results), g.timed_out
        if not failing and timed_out:
            failing = [(pid, 'timeout') for pid in places if pid not in answered]
        lines = []
        if failing:
            pid, err = failing[0]
            p = places.get(pid, {'name': pid})
            lines.append(_('The channel with {} is ready, but its backup could not be written to {}.',
                           context='ChannelBackup').format(self._alias(g.cid), place_label(p)))
            lines.append(self._reason(p, err))
        if g.not_saved:
            lines.append(g.not_saved)
        lines.append(_('The opening transaction has not been sent yet: your funds have not moved.',
                       context='ChannelBackup'))
        return lines

    def _buttons_decide(self) -> List[Dict[str, str]]:
        return [{'action': 'retry', 'text': _('Retry', context='ChannelBackup')},
                {'action': 'manual', 'text': _('Save manually', context='ChannelBackup')},
                {'action': 'cancel', 'text': _('Cancel opening', context='ChannelBackup')}]

    def _buttons_too_old(self) -> List[Dict[str, str]]:
        # «retry»: every place is asked again; when the opening is sent then: _act_on_loop
        return [{'action': 'retry', 'text': _('Yes, open the channel', context='ChannelBackup')},
                {'action': 'cancel', 'text': _('Cancel opening', context='ChannelBackup')}]

    def _too_old_lines(self) -> List[str]:
        return [_('The opening transaction has not been sent yet: your funds have not moved.',
                  context='ChannelBackup')] + self._ask_lines()

    def _buttons_ask(self) -> List[Dict[str, str]]:
        return [{'action': 'yes', 'text': _('Yes, open the channel', context='ChannelBackup')},
                {'action': 'no', 'text': _('No', context='ChannelBackup')}]

    def _ask_lines(self) -> List[str]:
        return [_('The opening transaction goes to the network only after your “Yes”.', context='ChannelBackup')]

    def live_view(self) -> Dict[str, Any]:
        with self._lock:
            cid = self._live_cid
            g = self._gates.get(cid) if cid is not None else None
            if g is None:
                return {'state': '', 'cid': '', 'title': '', 'lines': [], 'buttons': []}
            phase = g.phase
        store = self._store()
        if phase == 'saving':
            return {'state': 'saving', 'cid': cid.hex(),
                    'title': _('Saving the channel backup…', context='ChannelBackup'),
                    # BR-382 (plan v2 D6): no place to name — no «…written to .»
                    'lines': [_('The opening transaction goes to the network once the backup is written to {}.',
                                context='ChannelBackup').format(_names(_places(store)))] if _places(store) else [],
                    'buttons': []}
        if phase == 'backup_failed' and self._is_only_too_old(g, store):
            return {'state': 'backup_failed', 'cid': cid.hex(),
                    'title': _('Channel backup written', context='ChannelBackup'),
                    'lines': self._too_old_lines(), 'buttons': self._buttons_too_old()}
        if phase == 'backup_failed':
            return {'state': 'backup_failed', 'cid': cid.hex(),
                    'title': _('Backup not saved', context='ChannelBackup'),
                    'lines': self._fail_lines(g, store), 'buttons': self._buttons_decide()}
        if phase == 'ask_sent':
            return {'state': 'ask_sent', 'cid': cid.hex(), 'title': _question_text(),
                    'lines': self._ask_lines(), 'buttons': self._buttons_ask()}
        return {'state': '', 'cid': cid.hex(), 'title': '', 'lines': [], 'buttons': []}

    def gated_rows(self) -> List[StateView]:
        """the rows of state 1 (plan v2 Р13): (а) decide, (б) ask, (в) cancel only; the live opening is in its window"""
        with self._lock:
            gates = [g for g in self._gates.values() if not g.live and g.phase in ('decide', 'ask_sent', 'cancel_only')
                     and g.resolution is None]
        if not gates:
            return []
        gates.sort(key=lambda g: g.cid)
        g = gates[0]
        store = self._store()
        title = _('The channel with {} is waiting for its backup', context='ChannelBackup').format(self._alias(g.cid))

        def tag(buttons):
            return [dict(b, action='gate_' + b['action'], place=g.cid.hex()) for b in buttons]
        if g.phase == 'ask_sent':
            return [StateView(1, 'error', title, [_question_text()]
                              + self._ask_lines(), tag(self._buttons_ask()))]
        if g.phase == 'cancel_only':
            return [StateView(1, 'error', title, [_notsent_text()],
                              tag([{'action': 'cancel', 'text': _('Cancel opening', context='ChannelBackup')}]))]
        if self._is_only_too_old(g, store):
            title = _('{} · {}', context='ChannelBackup').format(
                _('Channel backup written', context='ChannelBackup'), self._alias(g.cid))
            return [StateView(1, 'warn', title, self._too_old_lines(), tag(self._buttons_too_old()))]
        return [StateView(1, 'error', title, self._fail_lines(g, store), tag(self._buttons_decide()))]

    @pyqtProperty('QVariantMap', notify=liveChanged)
    def live(self):
        return self.live_view()

    @pyqtProperty('QVariantMap', notify=badgeChanged)
    def badge(self):
        return badge_view(self._store(), nokeys=self.backup.nokeys(), notes=self.backup.place_notes())

    @pyqtProperty(str, notify=badgeChanged)
    def noteChoose(self):
        if badge_view(self._store(), nokeys=self.backup.nokeys())['chosen']:
            return ''
        return _('First choose where to keep the channel backup: the “Channel backup” line at the top.',
                 context='ChannelBackup')

    @pyqtSlot()
    def _on_backup_changed(self):
        self.badgeChanged.emit()
        with self._lock:
            restart = [g for g in self._gates.values() if not g.live and g.resolution is None]
        for g in restart:  # a place added while the row shows (edit F10)
            self._post(self._evaluate, g)

    @pyqtSlot(str, result='QVariantList')
    def outcomeLines(self, cid_hex: str) -> List[str]:
        """the lines the success window adds (design v2 §2.4/§2.5)"""
        store = self._store()
        with self._lock:
            outcome = self._outcomes.get(bytes.fromhex(cid_hex)) if cid_hex else None
        lines = []
        places = _places(store)
        if outcome == 'recoverable':
            lines.append(_('This channel can also be found from your seed. Its backup is written in the background.',
                           context='ChannelBackup'))
        elif outcome == 'written' and places:
            lines.append(_('Channel backup written: {}.', context='ChannelBackup').format(_names(places)))
        if manual_counts(store):
            lines.append(_('Send the channel backup: it now holds the new channel.', context='ChannelBackup'))
        return lines

    @pyqtProperty(bool, notify=badgeChanged)
    def manualTicked(self):
        return manual_counts(self._store())

    @pyqtProperty(str, notify=badgeChanged)
    def shareText(self):
        if platurum_messages.on_computer():
            return _('Save the backup to a file', context='ChannelBackup')
        return _('Share the backup', context='ChannelBackup')

