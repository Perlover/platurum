"""Platurum (BR-259, track restore-lightning, plan v2 + edits E1-E5 of its re-check): the step «Get your Lightning funds
back» — a file, a pasted string or a QR code read with this wallet's key, the merge by channel of every package read in
the visit (lnworker.import_channel_backup_packages), an honest outcome per record, the list of the channels found (the
records and the channels found from the seed, live), and a close request ONLY after the person confirmed.

Who does what:
- the GUI thread: the reading of a text (the core's read_channel_backup_source), the import (as the import of a backup
  string always ran), the store write after it (QEChannelBackup.note_import), the texts;
- a short daemon thread: the reading of a document the person picked (a provider may hang) and the close requests (one
  after another; no db write on it);
- the core's events 'channels_updated' / 'channel' (asyncio thread) only ask the GUI thread to rebuild the list.
"""
import threading
import time
import weakref
from typing import TYPE_CHECKING, Optional, Dict, List, Tuple, FrozenSet, Set, Callable

from PyQt6 import sip
from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot, pyqtProperty, Qt, QVariant, QCoreApplication

from electrum.i18n import _, ngettext
from electrum.logging import get_logger
from electrum.util import register_callback, unregister_callback, format_time, format_short_id
from electrum.lnchannel import ChannelState, ChanCloseOption
from electrum.lnutil import OnchainChannelBackupStorage
from electrum.lnworker import ChannelBackupImportStopped, ChannelBackupPeerUnreachable, SavedStateReading

from .auth import AuthMixin, auth_protect
from . import platurum_messages, qesaf
from .qechannelbackup import WalletStopped, MAX_READ, is_cloud_place, cloud_label, bind_cloud_place
from .qetypes import QEAmount

if TYPE_CHECKING:
    from .qewallet import QEWallet

_logger = get_logger(__name__)

# the outcome of the last close request per (wallet path, channel id), for this process only (plan v2 Р9): the channel
# page reads it (QEChannelDetails.backupRequestState) to show [restore.offline] and «Retry»
REQUEST_SENT, REQUEST_OFFLINE, REQUEST_FAILED = 'sent', 'offline', 'failed'
_requests: Dict[Tuple[str, str], str] = {}
_request_ts: Dict[Tuple[str, str], float] = {}  # BR-302: the wall time of the last note (a later reach outdates «offline»)
_requests_lock = threading.Lock()


class _Relay(QObject):
    """fix round 1 (review B F1, F3): the ONE way a worker thread reaches an object of this module — never deleted (made
    at import, on the GUI thread), it delivers on the GUI thread, and only to an object that still lives. A thread that
    emitted a signal of the object itself crashed the app when the page had been left meanwhile (SIGSEGV: the emit went
    to freed memory). `requestNoted` tells every channel page that the last request of a channel changed (F3)."""
    deliver = pyqtSignal(object, str, object)   # a weak reference to the object, the name of its method, the arguments
    requestNoted = pyqtSignal(str, str)         # wallet path, channel id (hex)

    def __init__(self):
        QObject.__init__(self)
        self.deliver.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot(object, str, object)
    def _deliver(self, ref, name, args):
        obj = ref()
        if obj is None or sip.isdeleted(obj):
            return
        getattr(obj, name)(*args)


_relay = None  # type: Optional[_Relay]
_relay_lock = threading.Lock()


def relay() -> _Relay:
    """the relay, made again if Qt deleted it (a test's QCoreApplication goes with its class), always living on the
    application's thread"""
    global _relay
    with _relay_lock:
        if _relay is None or sip.isdeleted(_relay):
            _relay = _Relay()
            app = QCoreApplication.instance()
            if app is not None and _relay.thread() is not app.thread():
                _relay.moveToThread(app.thread())
        return _relay


def _post(ref, name: str, *args) -> None:
    """from any thread: obj.name(*args) on the GUI thread, if obj still lives then"""
    relay().deliver.emit(ref, name, args)


def note_request(path: Optional[str], cid: bytes, state: str) -> None:
    with _requests_lock:
        _requests[(path or '', cid.hex())] = state
        _request_ts[(path or '', cid.hex())] = time.time()
    relay().requestNoted.emit(path or '', cid.hex())


def same_node(a: bytes, b: bytes) -> bool:
    """review A N2: a channel found from the seed knows only the prefix of its node, an imported record the whole id"""
    return bool(a) and bool(b) and (a.startswith(b) or b.startswith(a))


# the outcomes of an import that bring something the person can use (review A N7: only these pass the step)
USABLE = ('imported', 'replaced', 'imported_cannot_sweep', 'already_present', 'live_channel', 'older_than_present')


def request_state(path: Optional[str], cid: bytes) -> str:
    with _requests_lock:
        return _requests.get((path or '', cid.hex()), '')


def request_note_ts(path: Optional[str], cid: bytes) -> float:
    with _requests_lock:
        return _request_ts.get((path or '', cid.hex()), 0.0)


def request_state_now(lw, path: Optional[str], cid: bytes, node_id: Optional[bytes]) -> str:
    """the last request's note, but «offline» only while the node has not answered since it (BR-302: the wallet asks the
    node by itself — the timer, the return, the load; frames R2-F4, fix1 review B B9) — one rule for the channel page and
    the restore rows"""
    state = request_state(path, cid)
    if state == REQUEST_OFFLINE and lw is not None and node_id:
        try:
            if lw.node_reached_since(bytes(node_id), request_note_ts(path, cid)):
                return ''
        except Exception:
            pass
    return state


def kind_text(kind: str, message: str = '') -> str:
    """the line of a source that brought no package of this wallet (design v2 §2.9, Р23)"""
    if kind == 'foreign':
        return _('This backup is from another wallet or from other custom words, or the file is damaged.',
                 context='ChannelBackup')
    if kind == 'newer':
        return _('This backup was made by a newer version of the app. Update the app and open it again.',
                 context='ChannelBackup')
    if kind == 'locked':
        return _('The wallet is not unlocked: unlock it and try again.', context='ChannelBackup')
    if kind == 'nokeys':
        return message
    return _('This is not a channel backup.', context='ChannelBackup')


def summary_lines(results) -> List[Dict[str, str]]:
    """the outcome of one source: only the lines that are not zero, in the order of acceptance 4 (unreadable and
    cannot-sweep warn, never hidden); 'replaced' counts in «added» (Д9); 'redeemed' has no line (its row says closed)"""
    count = {}
    for _index, _cid, outcome in results:
        count[outcome] = count.get(outcome, 0) + 1
    lines = []
    n = count.get('unreadable', 0)
    if n:
        lines.append({'tone': 'warn', 'text': ngettext(
            '{} record could not be read: update the app and open this backup again.',
            '{} records could not be read: update the app and open this backup again.', n,
            context='ChannelBackup').format(n)})
    n = count.get('imported_cannot_sweep', 0)
    if n and platurum_messages.on_computer():
        lines.append({'tone': 'warn', 'text': _(
            'Channels added from a backup that is too old to get their funds back: {}. Make a new backup on the old device, '
            'if you still have it.', context='ChannelBackup').format(n)})
    elif n:
        lines.append({'tone': 'warn', 'text': ngettext(
            '{} channel added, but this backup is too old to get its funds back. Make a new backup on the old phone, '
            'if you still have it.',
            '{} channels added, but this backup is too old to get their funds back. Make a new backup on the old '
            'phone, if you still have it.', n, context='ChannelBackup').format(n)})
    n = count.get('imported', 0) + count.get('replaced', 0)
    if n:
        lines.append({'tone': 'info', 'text': ngettext('Added or updated: {}', 'Added or updated: {}', n,
                                                       context='ChannelBackup').format(n)})
    n = count.get('live_channel', 0)
    if n:
        lines.append({'tone': 'info', 'text': ngettext(
            'Already in this wallet as a working channel: {}', 'Already in this wallet as a working channel: {}', n,
            context='ChannelBackup').format(n)})
    n = count.get('already_present', 0)
    if n:
        lines.append({'tone': 'info', 'text': ngettext('Already loaded before: {}', 'Already loaded before: {}', n,
                                                       context='ChannelBackup').format(n)})
    n = count.get('older_than_present', 0)
    if n:
        lines.append({'tone': 'info', 'text': ngettext(
            'This wallet already has a newer backup of {} channel: it is kept.',
            'This wallet already has a newer backup of {} channels: it is kept.', n,
            context='ChannelBackup').format(n)})
    return lines


class QEChannelBackupRestore(AuthMixin, QObject):
    """one visit of the restore page (or of the old Send → paste path's dialog); made by QML"""

    changed = pyqtSignal()
    walletChanged = pyqtSignal()
    requestsDone = pyqtSignal()

    def __init__(self, parent=None):
        QObject.__init__(self, parent)
        self._wallet = None  # type: Optional[QEWallet]
        self._phase = 'find'
        self._error = ''
        self._busy = False
        self._requesting = False
        self._summary = []   # type: List[Dict[str, str]]
        self._packages = []  # every package read in this visit
        self._origin = {}    # cid -> the node of the package its record came from (None: legacy / no node)
        self._imported = set()  # type: Set[bytes]  # channels whose record this visit wrote
        self._stopped = False
        self._sent = set()   # type: Set[bytes]  # channels whose request reached the node in this visit (review B F4)
        # BR-302 (plan v2 D5 a): the batch's start (wall time), the channels the node did not answer, the groups offered
        self._batch_ts = 0.0
        self._batch_offline = []  # type: List[bytes]
        self._choice_groups = []  # type: List[Dict]
        self._ref = weakref.ref(self)
        relay()  # made here, on the GUI thread, before any worker thread needs it
        # the registry keeps weak references: held here
        self._cb_channels = self._on_core_event
        # BR-302 (plan v2 D8): a deadline / retry run of the core changes a row too
        register_callback(self._cb_channels, ['channels_updated', 'channel', 'saved_state'])
        # BR-559: the names this visit has shown (channel id -> name); the network map, read from disk after the start
        # and growing while it syncs, can name a node later — then the page is drawn again, only if a name changed
        self._names = {}  # type: Dict[bytes, str]
        self._cb_map = self._on_map_event
        register_callback(self._cb_map, ['gossip_db_loaded', 'ln_gossip_sync_progress'])

    # --- life ---

    @pyqtSlot()
    def stop(self):
        try:
            unregister_callback(self._cb_channels)
            unregister_callback(self._cb_map)
        except Exception:
            pass

    def _on_core_event(self, wallet, *args):
        w = self._wallet
        if w is not None and wallet is w.wallet:
            _post(self._ref, '_on_rebuild')

    @pyqtSlot()
    def _on_rebuild(self):
        self.changed.emit()

    def _on_map_event(self, *args):
        _post(self._ref, '_on_map_changed')

    @pyqtSlot()
    def _on_map_changed(self):
        """BR-559: a shown name the map now gives otherwise -> `changed` (the same redraw a channel event makes);
        nothing else is touched (no request, no phase, no selection: the page keeps none).
        Fix round 1 (review A, A1): the fresh names are kept BEFORE the signal — a channel no longer on the page (its
        record removed) is not read again by the redraw, and its old name would differ at every later batch of the
        map's sync: a redraw of the whole page each time. Kept here, a name that changed draws the page once."""
        fresh = {cid: self._lookup_name(cid) for cid in list(self._names)}
        if fresh != self._names:
            self._names = fresh
            self.changed.emit()

    # --- properties ---

    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self):
        return self._wallet

    @wallet.setter
    def wallet(self, wallet):
        if self._wallet is not wallet:
            self._wallet = wallet
            self.walletChanged.emit()
            self.changed.emit()

    @property
    def lnworker(self):
        return self._wallet.wallet.lnworker if self._wallet is not None else None

    @property
    def backup(self):
        return self._wallet.channelBackup if self._wallet is not None else None

    def _path(self) -> Optional[str]:
        storage = getattr(self._wallet.wallet, 'storage', None) if self._wallet is not None else None
        return getattr(storage, 'path', None)

    @pyqtProperty(str, notify=changed)
    def phase(self):
        return self._phase

    @pyqtProperty(bool, notify=changed)
    def stepDone(self):
        """fix round 1 (review B N6): the step is passed — «Later» becomes «Close»"""
        backup = self.backup
        try:
            return backup is not None and backup._store()['restore'] == 'done'
        except Exception:
            return False

    @pyqtProperty(str, notify=changed)
    def sourceError(self):
        return self._error

    @pyqtProperty(bool, notify=changed)
    def busy(self):
        return self._busy or self._requesting

    @pyqtProperty('QVariantList', notify=changed)
    def summary(self):
        return list(self._summary)

    @pyqtProperty(str, notify=changed)
    def foundTitle(self):
        n = len(self._visit_ids())
        return ngettext('{} channel in the backup', '{} channels in the backup', n,
                        context='ChannelBackup').format(n)

    @pyqtProperty('QVariantList', notify=changed)
    def channels(self):
        return self.channel_rows()

    @pyqtProperty(bool, notify=changed)
    def otherNode(self):
        own = self._own_node()
        return any(p.node is not None and p.node != own for p in self._packages)

    @pyqtProperty(int, notify=changed)
    def requestCount(self):
        return len(self.requestable())

    @pyqtProperty(str, notify=changed)
    def buttonText(self):
        n = len(self.requestable())
        return ngettext('Close {} channel and get the funds back…', 'Close {} channels and get the funds back…', n,
                        context='ChannelBackup').format(n)

    @pyqtProperty(str, notify=changed)
    def confirmTitle(self):
        n = len(self.requestable())
        return ngettext('Request to close {} channel?', 'Request to close {} channels?', n,
                        context='ChannelBackup').format(n)

    @pyqtProperty(str, notify=changed)
    def confirmText(self):
        names = sorted({self._name_of(cid) for cid in self.requestable()})
        return _('{} will be asked to close the channel. The request cannot be undone.',
                 context='ChannelBackup').format(', '.join(names))

    # --- the facts ---

    def _own_node(self) -> Optional[bytes]:
        lw = self.lnworker
        return lw.node_keypair.pubkey if lw is not None else None

    def _visit_tombstones(self) -> FrozenSet[bytes]:
        out = set()
        for p in self._packages:
            out |= set(p.gone)
        return frozenset(out)

    def _held_ids(self) -> FrozenSet[bytes]:
        """the live channels and the imported records of this wallet: never a tombstone of T (plan v2 §2, F1 (в))"""
        lw = self.lnworker
        live = set(lw.channels) | {bytes.fromhex(x) for x in lw.db.get_dict('channels')}
        records = {bytes.fromhex(x) for x in lw.db.get_dict('imported_channel_backups')}
        return frozenset(live | records)

    def tombstones(self) -> FrozenSet[bytes]:
        """T: this wallet's gone_ids and every tombstone of the packages read in this visit, minus what it holds"""
        store = self.backup._store() if self.backup is not None else {'gone_ids': []}
        gone = {bytes.fromhex(x) for x in store['gone_ids']}
        return frozenset((gone | self._visit_tombstones()) - self._held_ids())

    def _visit_ids(self) -> List[bytes]:
        """the channels of the packages read in this visit (records and tombstones), in the order read"""
        from electrum.lnutil import ImportedChannelBackupStorage
        seen, out = set(), []
        for p in self._packages:
            for blob in p.records:
                try:
                    cid = ImportedChannelBackupStorage.from_bytes(blob).channel_id()
                except Exception:
                    continue
                if cid not in seen:
                    seen.add(cid)
                    out.append(cid)
            for cid in sorted(p.gone):
                if cid not in seen:
                    seen.add(cid)
                    out.append(cid)
        return out

    def _seed_found_ids(self) -> List[bytes]:
        lw = self.lnworker
        if lw is None:
            return []
        return [cid for cid, cb in lw.channel_backups.items() if isinstance(cb.cb, OnchainChannelBackupStorage)]

    def _name_of(self, cid: bytes) -> str:
        name = self._lookup_name(cid)
        self._names[cid] = name
        return name

    def _lookup_name(self, cid: bytes) -> str:
        lw = self.lnworker
        node_id = None
        cb = lw.channel_backups.get(cid) if lw is not None else None
        chan = lw.get_channel_by_id(cid) if lw is not None else None
        if chan is not None:
            node_id = chan.node_id
        elif cb is not None:
            node_id = cb.node_id
        if node_id is None:
            return cid.hex()[:16]
        try:
            alias = lw.lnpeermgr.get_node_alias(node_id)
        except Exception:
            alias = None
        return alias or node_id.hex()[:16]

    def _closing_ours(self, cb) -> bool:
        """the old phone closed the channel itself: our part waits for the channel delay"""
        try:
            closing = cb.get_closing_height()
            if not closing:
                return False
            tx = self.lnworker.wallet.adb.db.get_transaction(closing[0])
            return bool(tx) and bool(cb.create_sweeptxs_for_our_ctx(tx))
        except Exception:
            return False

    def _requestable_backup(self, cb) -> bool:
        return ChanCloseOption.REQUEST_REMOTE_FCLOSE in cb.get_close_options()

    def requestable(self) -> List[bytes]:
        """the channels a close request makes sense for (plan v2 Р9 + F5): the records of this visit and the channels
        found from the seed that can request a force close, not live, without a tombstone"""
        lw = self.lnworker
        if lw is None:
            return []
        t = self.tombstones()
        out = []
        for cid in self._visit_ids() + [c for c in self._seed_found_ids() if c not in self._visit_ids()]:
            if cid in t or cid in self._sent or lw.get_channel_by_id(cid) is not None:
                continue
            cb = lw.channel_backups.get(cid)
            if cb is not None and self._requestable_backup(cb):
                out.append(cid)
        return out

    def state_text(self, cid: bytes) -> str:
        lw = self.lnworker
        if lw.get_channel_by_id(cid) is not None or cid.hex() in lw.db.get_dict('channels'):
            return _('Already in this wallet', context='ChannelBackup')
        cb = lw.channel_backups.get(cid)
        if cb is None:  # finished for good (a tombstone), or REDEEMED and removed during the visit (F15)
            return _('Already closed · the funds will come by themselves', context='ChannelBackup')
        req = request_state_now(lw, self._path(), cid, cb.node_id)
        if req == REQUEST_OFFLINE:
            return _('{} did not answer. Try again later.', context='ChannelBackup').format(self._name_of(cid))
        if req == REQUEST_SENT and cb.get_state() == ChannelState.FUNDED:
            return _('Request sent', context='CloseChannelDialog|')  # the reviewed key of the channel's close dialog
        state = cb.get_state()
        if state == ChannelState.OPENING:
            return _('Checking the wallet’s history', context='ChannelBackup')
        if state == ChannelState.FUNDED and cb.unconfirmed_closing_txid:
            return _('Closing · waiting for the network', context='ChannelBackup')
        if state == ChannelState.FUNDED:
            if isinstance(cb.cb, OnchainChannelBackupStorage):
                return _('Found from the seed', context='ChannelBackup')
            return _('Open · needs a request to close', context='ChannelBackup')
        if state in (ChannelState.FORCE_CLOSING, ChannelState.REQUESTED_FCLOSE):
            return _('Closing · waiting for the network', context='ChannelBackup')
        if state == ChannelState.CLOSED and self._closing_ours(cb):
            return _('Already closed · the funds come after the channel delay', context='ChannelBackup')
        return _('Already closed · the funds will come by themselves', context='ChannelBackup')

    def saved_text(self, cid: bytes) -> str:
        """BR-302 (plan v2 D8): the row's second line about the saved state of an imported channel that is still open —
        its deadline, our own closing, «State saved {date}», or «comes back the usual way»; '' for any other row"""
        lw = self.lnworker
        if lw is None or lw.get_channel_by_id(cid) is not None:
            return ''
        cb = lw.channel_backups.get(cid)
        if cb is None or not getattr(cb, 'is_imported', False) or cb.get_state() != ChannelState.FUNDED:
            return ''
        from .qechanneldetails import deadline_text, from_state_progress_text
        summary = lw.saved_state_summary(cid)
        if summary is None or not summary['records']:
            return usual_way_text()
        pub = summary['published'] or {}
        if pub.get('state') in ('signed', 'sent', 'not_accepted'):
            return from_state_progress_text(pub['state'], self._name_of(cid))
        if summary['choice']:
            # BR-433: behind a proxy the deadline run only asks the node (BR-318 a)
            return deadline_text(summary['choice'], summary['auto'], self._name_of(cid), self._now(),
                                 up_to_date=lw.wallet.is_up_to_date(), proxy=lw._ss_proxy_on())
        if summary['clean'] and summary['saved_at']:
            return state_saved_text(summary['saved_at'])
        return usual_way_text()

    _now = staticmethod(time.time)  # a seam for the cells

    @pyqtProperty(bool, notify=changed)
    def waiting(self):
        """a row shows a deadline: the page refreshes its «in about N h» every minute"""
        lw = self.lnworker
        if lw is None:
            return False
        for cid in self._visit_ids():
            summary = lw.saved_state_summary(cid) if cid in lw.channel_backups else None
            if summary is not None and summary['choice']:
                return True
        return False

    @pyqtSlot()
    def refresh(self):
        self.changed.emit()

    def channel_rows(self) -> List[Dict]:
        """the list (plan v2 Р10): this node's group first (no header), then one group per other node with its header"""
        lw = self.lnworker
        if lw is None:
            return []
        own = self._own_node()
        ids = self._visit_ids()
        ids += [c for c in self._seed_found_ids() if c not in ids]
        groups = {}  # node (or None = this wallet's) -> rows
        order = []
        for cid in ids:
            node = self._origin.get(cid)
            key = None if node is None or node == own else node
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append({'kind': 'row', 'cid': cid.hex(), 'name': self._name_of(cid),
                                'state': self.state_text(cid), 'saved': self.saved_text(cid)})
        rows = []
        for key in sorted(order, key=lambda k: (k is not None, order.index(k))):
            if key is not None:
                rows.append({'kind': 'header', 'cid': '', 'name': key.hex()[:16], 'saved': '',
                             'state': _('One set of words — Lightning on one device', context='ChannelBackup'),
                             'sub': _('These channels were opened by the Lightning node of another device with the '
                                      'same seed.', context='ChannelBackup')})
            rows.extend(groups[key])
        return rows

    # --- adding a source ---

    @pyqtSlot(str)
    def addText(self, text):
        self.add(text, legacy=True)

    @pyqtSlot()
    def pickFile(self):
        """the system window «Open document», any type (Nextcloud, a Syncthing folder, a mail attachment)"""
        if self._busy:
            return
        self._documents().open(['*/*'], self._on_picked, writable=False)

    def _on_picked(self, uri: Optional[str]) -> None:
        if uri is None:
            return  # the window was cancelled
        # BR-270 (track state-restore, plan v4 D8 = Б4): the read permission of the file is kept (read only), so that the
        # wallet can read it again right before it closes a channel from the saved state; a provider that refuses →
        # the file is not kept as a restore source
        persisted = False
        try:
            self._documents().persist(uri, write=False)
            persisted = True
        except Exception as e:
            _logger.info(f'channel restore: the read permission of a chosen file is not kept: {type(e).__name__}')
        self._read_document(uri, legacy=True, source=persisted)

    @pyqtSlot(str)
    def openPlace(self, place_id):
        """«View» of a stopped place (plan v2 Р11): its file, read as a place — the keyed format only"""
        backup = self.backup
        place = backup._place(place_id) if backup is not None else None
        if place is None:
            self._error = kind_text('notbackup')
            self.changed.emit()
            return
        bind_cloud_place(place)  # BR-368 (plan v2 D3′, check M1): a stored place in the cloud is read in ITS account
        self._read_document(place['uri'], legacy=False)

    def _documents(self):
        backup = self.backup
        return backup.documents if backup is not None else qesaf.get_documents()

    # --- BR-260 (track cloud-place, plan v2 D5): «Find the backup in Google Drive» ---

    _cloud_empty = False   # the last find in the cloud found no backup of this wallet: «Try another account» is offered

    @staticmethod
    def _cloud():
        from . import qecloud
        return qecloud.get_cloud()

    @pyqtProperty(bool, notify=changed)
    def cloudShown(self):
        """the Drive row: a build with a cloud that can work on this phone, a wallet with private keys (V4); no I/O"""
        cloud = self._cloud()
        backup = self.backup
        if not cloud.present or backup is None or backup.nokeys():
            return False
        try:
            return bool(cloud.available())
        except Exception:
            return False

    @pyqtProperty(bool, notify=changed)
    def cloudEmpty(self):
        return bool(self._cloud_empty)

    @pyqtSlot()
    def findInCloud(self):
        """the cloud's consent, then EVERY file of the app's folder through the same reader and ONE import; the files that
        brought this wallet's packages become restore sources. Nothing of the cloud is called before this tap. BR-368 (track
        drive-account, plan v2 D2′, D3): the consent starts with the person's choice of the account; the folder read is that
        account's, and each source remembers it."""
        if self._busy or not self.cloudShown:
            return
        self._busy = True
        self._error = ''
        self._cloud_empty = False
        self.changed.emit()
        ref = self._ref
        try:
            self._cloud().connect(lambda code, account='': _post(ref, '_on_cloud_consent', code, account))
        except Exception:
            _logger.exception('channel restore: the consent of the cloud')
            self._on_cloud_consent('io')

    @pyqtSlot()
    def findInCloudAgain(self):
        """«Try another account»: what the provider caches is dropped (no I/O), then the find again — its first window is the
        account chooser (BR-368)"""
        if self._busy:
            return
        try:
            self._cloud().forget()
        except Exception:
            _logger.exception('channel restore: forgetting the cloud account')
        self.findInCloud()

    def _cloud_failed(self, code: str) -> None:
        self._busy = False
        if code == 'unavailable':
            self._error = _('No Google services on this phone: choose a file.', context='ChannelBackup')
        elif code == 'refused':
            self._error = _('Google Drive access was not given. Try again, or open a backup file.', context='ChannelBackup')
        else:
            self._error = _('{} does not answer.', context='ChannelBackup').format(cloud_label())
        self.changed.emit()

    def _on_cloud_consent(self, code: str, account: str = '') -> None:
        if code != 'ok':
            self._cloud_failed(code)
            return
        cloud = self._cloud()
        docs = self._documents()
        ref = self._ref

        def task():
            items, error = [], None
            try:
                # BR-368: that account's folder, its files bound to it (check A1: the account passed only when there is one)
                for uri, name in (cloud.list_backups(account) if account else cloud.list_backups()):
                    if not is_cloud_place({'uri': uri}):
                        continue  # plan v2 N2: never a document the router would hand to the base
                    try:
                        items.append((uri, name, docs.read(uri, MAX_READ + 1)))
                    except qesaf.DocumentGone:
                        continue  # gone between the list and the read: it holds nothing
            except qesaf.DocumentNoAccess:
                error = 'refused'
            except Exception as e:  # plan v2 E2: one file that does not read ends the whole find — never a silent drop
                _logger.info(f'channel restore: the cloud folder did not read: {type(e).__name__}')
                error = 'io'
            finally:
                docs.thread_done()  # the router: the base (jnius) and the cloud (plan v2 E1)
            _post(ref, '_on_cloud_read', items, error, account)
        threading.Thread(target=task, name='channel-restore-cloud', daemon=True).start()

    def _on_cloud_read(self, items, error, account: str = ''):
        if error is not None:
            self._cloud_failed(error)
            return
        lw, backup = self.lnworker, self.backup
        if lw is None or backup is None:
            self._busy = False
            self._error = kind_text('notbackup')
            self.changed.emit()
            return
        packages, sources, refusal = [], [], None
        for uri, name, data in items:
            source = lw.read_channel_backup_source(data, legacy=False) if len(data) <= MAX_READ else None
            kind = source.kind if source is not None else 'notbackup'
            if kind in ('newer', 'locked', 'nokeys'):  # plan v2 E6 (+ V4): this wallet's file the app cannot use now
                refusal = refusal or (kind, source.message)
            elif kind == 'records' and source.packages:
                packages.extend(source.packages)
                sources.append((uri, name))
            # else: another wallet's file, empty, not a backup — not this wallet's
        self._busy = False
        if refusal is not None:
            self._error = kind_text(*refusal)
            self.changed.emit()
            return
        if not packages:
            self._cloud_empty = True
            self._error = _('There is no backup of this wallet in Google Drive.', context='ChannelBackup')
            self.changed.emit()
            return
        if self._import_packages(packages):
            for uri, name in sources:
                lw.note_saved_state_source(uri, name, account=account)  # BR-368: a found source remembers its account

    def _read_document(self, uri: str, *, legacy: bool, source: bool = False) -> None:
        docs = self._documents()
        self._busy = True
        self._error = ''
        self.changed.emit()
        ref = self._ref

        def task():
            data, error, kept = b'', '', None
            try:
                data = docs.read(uri, MAX_READ + 1)
                if source:  # BR-270 (Б4): the file's name for the source list, read here (a provider may be slow)
                    try:
                        kept = (uri, docs.describe(uri).name)
                    except Exception:
                        kept = (uri, '')
            except qesaf.DocumentError:
                error = 'notbackup'
            except Exception:
                _logger.exception('channel restore: reading a chosen file')
                error = 'notbackup'
            finally:
                docs.thread_done()
            if kept is not None:
                _post(ref, '_on_text_read', data, legacy, error, kept)  # nothing, if the page was left meanwhile
            else:
                _post(ref, '_on_text_read', data, legacy, error)
        threading.Thread(target=task, name='channel-restore-read', daemon=True).start()

    def _on_text_read(self, data, legacy, error, source=None):
        self._busy = False
        if error:
            self._error = kind_text(error)
            self.changed.emit()
            return
        if self.add(data, legacy=legacy) and source is not None:
            lw = self.lnworker
            if lw is not None:  # BR-270 (Б4): a file that brought this wallet's packages is a restore source
                lw.note_saved_state_source(source[0], source[1])

    def add(self, data, *, legacy: bool) -> bool:
        """one source: read, merge, import, ONE store write; True when it brought a package of this wallet"""
        lw, backup = self.lnworker, self.backup
        self._error = ''
        if lw is None or backup is None:
            self._error = kind_text('notbackup')
            self.changed.emit()
            return False
        source = lw.read_channel_backup_source(data, legacy=legacy)
        if source.kind not in ('records', 'legacy'):
            self._error = kind_text(source.kind, source.message)
            self.changed.emit()
            return False
        return self._import_packages(list(source.packages))

    def _import_packages(self, packages) -> bool:
        """the packages of one source (a file, a string) or of every file of the cloud's folder (BR-260, plan v2 D5):
        merge, import, ONE store write; True when it brought a package of this wallet"""
        lw, backup = self.lnworker, self.backup
        self._error = ''
        self._packages.extend(packages)
        from electrum.lnutil import ImportedChannelBackupStorage
        for p in packages:  # where each channel's record comes from (the groups of the list)
            for blob in p.records:
                try:
                    self._origin.setdefault(ImportedChannelBackupStorage.from_bytes(blob).channel_id(), p.node)
                except Exception:
                    pass
        try:
            results = lw.import_channel_backup_packages(packages, tombstones=self.tombstones(), alive=backup.alive)
        except ChannelBackupImportStopped:
            return self._stopped_now(packages)
        for _index, cid, outcome in results:
            if cid is not None and outcome in lw.CB_WRITTEN:
                self._imported.add(cid)
        own = self._own_node()
        seq = max([p.seq for p in packages if p.node is None or p.node == own] or [0])
        gone = self._visit_tombstones() - self._held_ids()
        usable = any(outcome in USABLE for _i, _c, outcome in results)
        try:
            backup.note_import(seq=seq, gone=gone, done=usable)
        except WalletStopped:
            return self._stopped_now(packages)
        self._summary = summary_lines(results)
        self._phase = 'found'
        self.changed.emit()
        return True

    def _stopped_now(self, packages) -> bool:
        """review B N2: the wallet stopped during this source — a line on the screen, and its packages do not count"""
        self._stopped = True
        if packages:
            del self._packages[-len(packages):]
        self._error = _('The wallet stopped before the backup was loaded. Open the wallet and add the backup again.',
                        context='ChannelBackup')
        self.changed.emit()
        return False

    @pyqtSlot()
    def later(self):
        backup = self.backup
        if backup is not None:
            backup.skipRestore()

    # --- the close requests: only after the person confirmed (plan v2 Р9) ---

    @pyqtSlot()
    def requestClose(self):
        self.do_request_close()

    @auth_protect(message=_('Request closing', context='ChannelBackup'))
    def do_request_close(self):
        cids = self.requestable()
        lw = self.lnworker
        if not cids or lw is None or self._requesting:
            return
        self._requesting = True
        self._batch_ts = time.time()  # BR-302 (plan v2 D5 a)
        self._batch_offline = []
        self._choice_groups = []
        self.changed.emit()
        network = lw.wallet.network
        path = self._path()
        ref = self._ref
        nodes = {cid: self._node_of(cid) for cid in cids}
        gap, retry_after, sleep = self.SAME_NODE_GAP, self.RETRY_AFTER, self._sleep

        def one(cid):
            try:
                network.run_from_another_thread(lw.request_force_close(cid))
                return REQUEST_SENT
            except ChannelBackupPeerUnreachable:
                return REQUEST_OFFLINE
            except Exception as e:
                _logger.info(f'channel restore: a close request failed: {type(e).__name__}')
                return REQUEST_FAILED

        def task():
            # amendment A1 of the coordinator: the other node keeps the connection of the previous request a moment
            # and refuses a new one from the same node id (LNPeerManager._add_peer_from_transport) — a pause between
            # two requests to the same node, and one retry when a request to a node that answered in this batch did not
            # reach it; requests to different nodes are not delayed
            # (review A N2: one node is the same whether a record knows its whole id or a seed-found channel its prefix)
            sent_to = []    # the nodes a request of this batch went to
            answered = []   # the nodes a request of this batch reached
            for cid in cids:
                node = nodes[cid]
                if any(same_node(node, n) for n in sent_to):
                    sleep(gap)
                state = one(cid)
                if state == REQUEST_OFFLINE and any(same_node(node, n) for n in answered):
                    sleep(retry_after)
                    state = one(cid)
                sent_to.append(node)
                if state == REQUEST_SENT:
                    answered.append(node)
                note_request(path, cid, state)
                _post(ref, '_on_request_done', cid.hex(), state)  # nothing, if the page was left meanwhile
            _post(ref, '_on_request_done', '', '')
        threading.Thread(target=task, name='channel-restore-request', daemon=True).start()

    # amendment A1 (the coordinator): the pause between two requests to the same node and the wait before the one
    # retry, in seconds; the cells replace `_sleep` with a recorder
    SAME_NODE_GAP = 5.0
    RETRY_AFTER = 10.0
    _sleep = staticmethod(time.sleep)

    def _node_of(self, cid: bytes) -> bytes:
        cb = self.lnworker.channel_backups.get(cid)
        return bytes(cb.node_id) if cb is not None else b''

    def _on_request_done(self, cid_hex, state):
        if cid_hex and state == REQUEST_SENT:
            self._sent.add(bytes.fromhex(cid_hex))
        if cid_hex and state == REQUEST_OFFLINE:
            self._batch_offline.append(bytes.fromhex(cid_hex))
        if not cid_hex:
            self._requesting = False
            self._choice_groups = self._groups_to_offer()
            self.requestsDone.emit()
        self.changed.emit()

    def _groups_to_offer(self) -> List[Dict]:
        """BR-302 (plan v2 D4, D5 a; F-a): the channels the node did not answer in this batch, one group per REMOTE node in
        the order of first appearance, kept only when the offer has rows (a saved state)"""
        lw = self.lnworker
        if lw is None:
            return []
        groups = []  # [(node, [cid])]
        for cid in self._batch_offline:
            node = self._node_of(cid)
            for g in groups:
                if same_node(node, g[0]):
                    g[1].append(cid)
                    break
            else:
                groups.append((node, [cid]))
        out = []
        for _node, cids in groups:
            try:
                offer = saved_state_offer(lw, cids, self._batch_ts)
            except Exception as e:
                _logger.info(f'saved state: the offer failed: {type(e).__name__}')
                continue
            if offer['rows']:
                out.append({'cids': [c.hex() for c in cids], 'since': float(self._batch_ts)})
        return out

    @pyqtProperty('QVariantList', notify=changed)
    def choiceGroups(self):
        return list(self._choice_groups)

    # --- BR-302 (plan v2 D11′, О15): the backup files the closing is checked against ---

    def _waiting_ids(self) -> Set[str]:
        """the imported channels of this wallet with a choice or a live publish (hex)"""
        lw = self.lnworker
        out = set()
        for cid, cb in list(lw.channel_backups.items()):
            if not getattr(cb, 'is_imported', False):
                continue
            summary = lw.saved_state_summary(cid)
            pub = (summary or {}).get('published') or {}
            if summary is not None and (summary['choice'] or pub.get('state') in ('signed', 'sent', 'not_accepted')):
                out.add(cid.hex())
        return out

    def source_rows(self) -> List[Dict]:
        lw = self.lnworker
        if lw is None:
            return []
        sources = lw.saved_state_sources()
        waiting = self._waiting_ids() if sources else set()
        rows = []
        for uri, e in sorted(sources.items(), key=lambda kv: (int(kv[1].get('added_ts') or 0), kv[0])):
            kind = depends_kind(uri, sources, waiting)
            depends = kind is not None
            if e.get('read_ts') is None:
                read = _('Not read yet', context='ChannelBackup')
            elif e.get('ok'):
                read = _('Read {date}', context='ChannelBackup').format(date=format_time(int(e['read_ts'])))
            else:
                read = _('Could not be read {date}', context='ChannelBackup').format(date=format_time(int(e['read_ts'])))
            name = e.get('name') or uri
            if is_cloud_place({'uri': uri}):  # BR-260 (plan v2 S-U): a file of the hidden folder, where it is
                name = _('{} · {}', context='ChannelBackup').format(cloud_label(), e.get('name') or uri)
            rows.append({'uri': uri, 'name': name, 'read': read, 'depends': depends,
                         'dependsText': depends_text(kind) if depends else ''})
        return rows

    @pyqtProperty('QVariantList', notify=changed)
    def sources(self):
        return self.source_rows()

    @pyqtProperty(bool, notify=changed)
    def sourcesShown(self):
        lw = self.lnworker
        if lw is None:
            return False
        if lw.saved_state_sources():
            return True
        for cid, cb in list(lw.channel_backups.items()):
            summary = lw.saved_state_summary(cid) if getattr(cb, 'is_imported', False) else None
            if summary is not None and summary['records']:
                return True
        return False

    @pyqtSlot(str)
    def forgetSource(self, uri):
        """«Remove from the list» (plan v2 D11′; the one deletion of this track): the list entry only — never the file,
        a channel's entry, or the kept read permission"""
        lw = self.lnworker
        if lw is None or not uri:
            return
        lw.forget_saved_state_source(uri)
        self.changed.emit()


# --- BR-270 (track state-restore, plan v4 D8, D10): the re-read before the wallet closes a channel from the saved state ---

def saved_state_provider(qewallet, documents=None) -> Callable[[], List[SavedStateReading]]:
    """the provider of lnworker.set_saved_state_reread: it reads (only reads) every restore source the core keeps and
    every file place of this wallet's backup store. The core calls it on a thread of its own (a provider may hang);
    the documents' thread_done() is called here, before that thread ends."""
    wallet_ref = weakref.ref(qewallet.wallet)
    backup = getattr(qewallet, 'channelBackup', None)
    docs_fixed = documents or getattr(backup, 'documents', None)

    def provide() -> List[SavedStateReading]:
        wallet = wallet_ref()
        lw = getattr(wallet, 'lnworker', None) if wallet is not None else None
        if lw is None:
            return []
        from .qechannelbackup import load_store
        docs = docs_fixed or qesaf.get_documents()
        out = []
        try:
            sources = lw.saved_state_sources()
            jobs = [(uri, True) for uri in sorted(sources)]
            try:
                places = [p for p in load_store(wallet.db)['places'] if p.get('uri')]  # BR-260 (plan v1 D3)
            except Exception:
                places = []
            jobs += [(p['uri'], False) for p in places if p['uri'] not in dict(jobs)]
            # BR-368 (track drive-account, plan v2 D3′, D4′): a document in the cloud is read in ITS account — the one its source
            # or its place remembers; one that remembers none (1.0.1) as before, and learns it after a good answer
            accounts = {p['uri']: p.get('account') or '' for p in places if is_cloud_place(p)}
            for uri, e in sources.items():
                if is_cloud_place({'uri': uri}) and (e or {}).get('account'):
                    accounts[uri] = e['account']
            cloud = None
            if any(accounts.values()) or any(is_cloud_place({'uri': u}) for u, _l in jobs):
                from . import qecloud
                cloud = qecloud.get_cloud()
            for uri, legacy in jobs:
                try:
                    if cloud is not None and accounts.get(uri):
                        cloud.bind(uri, accounts[uri])
                    data = docs.read(uri, MAX_READ)
                    if (legacy and cloud is not None and is_cloud_place({'uri': uri})
                            and not (sources.get(uri) or {}).get('account')):
                        learned = cloud.account_of(uri)
                        if learned:
                            lw.note_saved_state_account(uri, learned)
                    if len(data) > MAX_READ:
                        out.append(SavedStateReading(key=uri, ok=False, is_place=not legacy))
                        continue
                    source = lw.read_channel_backup_source(data, legacy=legacy)
                    out.append(SavedStateReading(key=uri, ok=True, source=source, is_place=not legacy))
                except Exception as e:
                    _logger.info(f'saved state: a file did not read: {type(e).__name__}')
                    out.append(SavedStateReading(key=uri, ok=False, is_place=not legacy))
        finally:
            docs.thread_done()
        return out
    return provide


def install_saved_state(qewallet) -> None:
    """the provider of this wallet's re-read, once (wallet load, and each return to the screen)"""
    lw = getattr(qewallet.wallet, 'lnworker', None) if qewallet is not None else None
    if lw is not None and getattr(lw, '_ss_provider', None) is None:
        lw.set_saved_state_reread(saved_state_provider(qewallet))


# --- BR-302 (track state-restore-ui-2, plan v2 D4, D6′, D8, D11′): the wait — texts, the offer, the sheet's object ---

def state_saved_text(saved_at: int) -> str:
    return _('State saved {date}', context='ChannelBackup').format(date=format_time(int(saved_at)))


def usual_way_text() -> str:
    return _('Comes back the usual way: the wallet asks the node to close the channel', context='ChannelBackup')


def depends_kind(uri: str, sources: Dict[str, dict], waiting: Set[str]) -> Optional[str]:
    """fix1 (review A A1 = B B2, the coordinator's decision 1; design §4.3 why.unread allows the removal), fix2 (re-review
    B N1 = A N1, B N2): what removing this listed file changes for a closing that waits (a choice or a live publish) — the
    core's O15 rule (`_ss_reread`: ANY listed file that does not read refuses `unread`; a channel no listed file carries
    refuses `no_source`). Another listed file «may carry» a channel when it was read well and holds it, or was not read
    yet (the next run reads it):
    - 'unreadable': read and failed; every waiting channel may be carried by another listed file and no other listed file
      failed — removed, the wallet closes at the deadline without checking it (the risk is said);
    - 'unreadable_others' (BR-314): read and failed, and another listed file failed too — removing this one alone does
      not unblock (still `unread`); the way out is to add a readable file first, then remove the failed ones;
    - 'unreadable_stuck': read and failed, and removing it does not unblock (no other file may carry a waiting channel —
      `no_source`);
    - 'only': readable (or not read yet), it carries (or may carry) a waiting channel no OTHER listed file may carry —
      removed, the wallet has nothing to check and does not close by itself;
    - None: nothing waits, or another listed file may carry every waiting channel it carries (nothing changes)"""
    if not waiting:
        return None
    e = sources.get(uri) or {}
    others = [o for k, o in sources.items() if k != uri]

    def may_carry(o, h):
        return (o.get('ok') is True and h in (o.get('ids') or [])) or o.get('read_ts') is None

    if e.get('read_ts') is not None and e.get('ok') is not True:
        other_failed = any(o.get('read_ts') is not None and o.get('ok') is not True for o in others)
        carried_elsewhere = all(any(may_carry(o, h) for o in others) for h in waiting)
        if other_failed:  # BR-314: display only — `depends` (the removal gate) is the same as before
            return 'unreadable_others'
        return 'unreadable' if carried_elsewhere else 'unreadable_stuck'
    ids = set(e.get('ids') or [])
    carried = (waiting & ids) if e.get('ok') is True else set(waiting)  # never read well: it may carry any of them
    for h in carried:
        if not any(may_carry(o, h) for o in others):
            return 'only'
    return None


def depends_text(kind: Optional[str]) -> str:
    if kind == 'unreadable_others':  # BR-314: the order of the steps, and the risk of the removal (as 'unreadable')
        return _('This file and another file in the list cannot be read now: while either is in the list, the wallet '
                 'does not close the channel by itself, and removing only this one does not change that. Give the '
                 'wallet access to these files, or first add a backup file that can be read and then remove the ones '
                 'that cannot be read. Without them, the wallet closes the channel at the deadline without checking '
                 'them — if one of them holds a newer copy of the channel, the node can take everything in it.',
                 context='ChannelBackup')
    if kind == 'unreadable_stuck':
        return _('This file cannot be read now: while it is in the list, the wallet does not close the channel by itself, '
                 'and removing it does not let the wallet close the channel by itself either. Add a backup file that can '
                 'be read, or give the wallet access to this one.', context='ChannelBackup')
    if kind == 'unreadable':
        return _('This file cannot be read now: while it is in the list, the wallet does not close the channel by itself. '
                 'Without it, the wallet closes the channel at the deadline without checking this file — if the file '
                 'holds a newer copy of the channel, the node can take everything in it.', context='ChannelBackup')
    return _('This is the only backup file the wallet checks before it closes the channel by itself: without it the '
             'wallet does not close the channel by itself until you add a backup file again.', context='ChannelBackup')


def _node_name(lw, node_id: bytes) -> str:
    try:
        alias = lw.lnpeermgr.get_node_alias(node_id)
    except Exception:
        alias = None
    return alias or node_id.hex()[:16]


def _channel_label(cb, cid: bytes) -> str:
    """a channel of the sheet: its short id once known, else the start of its channel id (no word to translate)"""
    scid = getattr(cb, 'short_channel_id', None) if cb is not None else None
    return format_short_id(scid) if scid else cid.hex()[:16]


def offer_live(lw, node_id: bytes, since_ts: float) -> Optional[str]:
    """plan v2 D4 steps 2–3: 'no_network' | 'history' (our own network, as «Close now» splits it), 'reachable' (the node
    answered since `since_ts`, or is connected now), or None (our network works and the node is silent)"""
    if lw.our_network_refusal() is not None:
        try:
            up_to_date = lw.wallet.is_up_to_date()
        except Exception:
            up_to_date = False
        return 'no_network' if up_to_date else 'history'
    peer = lw.lnpeermgr.get_peer_by_pubkey(node_id)
    if (peer is not None and peer.is_initialized()) or lw.node_reached_since(node_id, since_ts):
        return 'reachable'
    return None


def saved_state_offer(lw, cids, since_ts: float, *, now: Optional[float] = None, checks=None) -> Dict:
    """plan v2 D4 (F-a, F-b): what the one message about a silent node offers — {node, name, mode ('none' | 'choose' |
    'wait'), line, rows [{cid, check, takes}], waits}. No row (no saved state) → no message at all. `checks`: the rows'
    checks from an earlier call (the sheet's refresh recomputes only steps 2–3)"""
    from .qechanneldetails import from_state_reason_text
    now = time.time() if now is None else now
    rows, node = [], None
    for cid in cids:
        cb = lw.channel_backups.get(cid)
        if cb is None:
            continue
        check = checks.get(cid) if checks is not None else None
        if check is None:
            try:
                check = lw.check_close_from_saved_state(cid)
            except Exception as e:
                _logger.info(f'saved state: the check failed: {type(e).__name__}')
                continue
        if check.refusal in ('not_backup', 'none'):
            continue
        node = node or bytes(cb.node_id)
        rows.append({'cid': cid, 'check': check, 'takes': check.refusal is None})
    out = {'node': node, 'name': _node_name(lw, node) if node else '', 'mode': 'none', 'line': '', 'rows': rows,
           'waits': [], 'live': None}
    if not rows:
        return out
    live = offer_live(lw, node, since_ts)
    if live is not None:
        out['line'] = from_state_reason_text(live, out['name'])
        out['live'] = live
        return out
    taking = [r for r in rows if r['takes']]
    if not taking:
        return out
    chosen = [int(r['check'].choice['deadline_ts']) for r in taking if r['check'].choice]
    out['mode'] = 'wait' if len(chosen) == len(taking) else 'choose'
    latest = max(chosen) if chosen else None
    out['waits'] = [k for k in ('1d', '7d') if latest is None or now + int(lw.SAVED_STATE_DELAYS[k]) > latest]
    return out


def wait_result_text(code: Optional[str], choice, node: str, now: float, *, proxy: bool = False) -> str:
    """plan v2 D6′: the line of a row after a wait was chosen — its deadline, `earlier`, or the reason (`earlier` never
    goes through from_state_reason_text); `proxy` (BR-433): a proxy is on now, the deadline line says so (BR-318 a)"""
    from .qechanneldetails import deadline_text, from_state_reason_text
    if code is None:
        return deadline_text(choice, None, node, now, proxy=proxy)
    if code == 'earlier':
        return _('A later deadline is already set: the wallet keeps it.', context='ChannelBackup')
    return from_state_reason_text(code, node)


class QESavedStateChoice(AuthMixin, QObject):
    """plan v2 D6′ (F-b): the object of the sheet «{node} does not answer» — the three choices for the channels of one silent
    node, opened from the restore page after its batch, from the close window after a failed request, and from the
    channel page's deadline line. Order of a choice: the ack (QML) → the button → the wallet's authentication → (a wait)
    our network and the node's silence once more → the core call per channel → its 'channel' event → the results here."""

    changed = pyqtSignal()

    def __init__(self, parent=None):
        QObject.__init__(self, parent)
        self._wallet = None
        self._cids = []      # type: List[bytes]
        self._since = 0.0
        self._checks = {}    # cid -> SavedStateCheck (steps 1 and 4, kept while the sheet is open)
        self._offer = None
        self._busy = False
        self._results = []   # type: List[str]
        self._done = False
        self._core_reached = False
        self._amount = QEAmount()
        self._ref = weakref.ref(self)
        relay()

    _now = staticmethod(time.time)  # a seam for the cells

    @property
    def lnworker(self):
        return self._wallet.wallet.lnworker if self._wallet is not None else None

    @pyqtSlot(QVariant, 'QVariantList', float)
    def setup(self, wallet, cids, since):
        """the wallet, the channels (hex) and the wall time the failed request started (0: the reach window, the
        dialog's live rule)"""
        self._wallet = wallet
        self._cids = [bytes.fromhex(str(c)) for c in cids]
        lw = self.lnworker
        window = lw.SAVED_STATE_REACH_WINDOW if lw is not None else 600
        self._since = float(since) if since else self._now() - window
        self._checks = {}
        self._compute()

    def _compute(self, *, live_only: bool = False) -> None:
        lw = self.lnworker
        if lw is None:
            self._offer = None
        else:
            self._offer = saved_state_offer(lw, self._cids, self._since, now=self._now(),
                                            checks=self._checks if live_only else None)
            self._checks = {r['cid']: r['check'] for r in self._offer['rows']}
        self.changed.emit()

    @pyqtSlot()
    def refresh(self):
        """the sheet's 5 s timer: our network and the node's silence again (the checks are kept)"""
        if self._busy or self._done or self._offer is None or self._core_reached:
            return
        self._compute(live_only=True)

    # --- what the sheet shows ---

    def _o(self):
        return self._offer or {'node': None, 'name': '', 'mode': 'none', 'line': '', 'rows': [], 'waits': [],
                               'live': None}

    @pyqtProperty(bool, notify=changed)
    def shown(self):
        return bool(self._o()['rows'])

    @pyqtProperty(str, notify=changed)
    def mode(self):
        return self._o()['mode']

    @pyqtProperty(str, notify=changed)
    def title(self):
        # fix1 (review B B5): the title follows what the sheet knows — the node answers, or our own network cannot tell
        o = self._o()
        if o.get('live') == 'reachable':
            return _('{node} answers', context='ChannelBackup').format(node=o['name'])
        if o.get('live') in ('no_network', 'history'):
            return _('The wallet cannot tell whether {node} answers', context='ChannelBackup').format(node=o['name'])
        return _('{node} does not answer', context='ChannelBackup').format(node=o['name'])

    @pyqtProperty(str, notify=changed)
    def lead(self):
        o = self._o()
        if o['mode'] == 'wait':
            return _('The wallet waits for {node} until the deadline. You can close the channel now, or wait longer.',
                     context='ChannelBackup').format(node=o['name'])
        return _('The wallet asked {node} to close the channel, but the node did not answer. The backup holds the saved '
                 'state of the channel, so the wallet can close it from that copy. Choose when:',
                 context='ChannelBackup').format(node=o['name'])

    @pyqtProperty('QVariantList', notify=changed)
    def rows(self):
        from .qechanneldetails import from_state_reason_text, deadline_text
        o, out = self._o(), []
        lw = self.lnworker
        for r in o['rows']:
            check = r['check']
            cb = lw.channel_backups.get(r['cid']) if lw is not None else None
            name = _channel_label(cb, r['cid'])
            saved = state_saved_text(check.saved_at) if check.saved_at else ''
            if r['takes']:
                # BR-433: behind a proxy the deadline run only asks the node (BR-318 a)
                reason = deadline_text(check.choice, check.auto, o['name'], self._now(),
                                       proxy=lw is not None and lw._ss_proxy_on()) if check.choice else ''
            else:
                reason = from_state_reason_text(check.refusal, o['name'])
            out.append({'name': name, 'saved': saved, 'reason': reason})
        return out

    @pyqtProperty(str, notify=changed)
    def line(self):
        return self._o()['line']

    def _single_taking_check(self):
        taking = [r for r in self._o()['rows'] if r['takes']]
        return taking[0]['check'] if len(taking) == 1 else None

    @pyqtProperty(bool, notify=changed)
    def amountShown(self):
        """one channel offered (the warning speaks of «your part shown above»): its to_local, as the close window shows
        it; several channels: no figure (their warning names none)"""
        check = self._single_taking_check()
        return check is not None and check.to_local_sat is not None

    @pyqtProperty(QEAmount, notify=changed)
    def amount(self):
        check = self._single_taking_check()
        sat = check.to_local_sat if check is not None and check.to_local_sat is not None else 0
        self._amount.copyFrom(QEAmount(amount_sat=int(sat)))
        return self._amount

    @pyqtProperty(str, notify=changed)
    def delay(self):
        from .qechanneldetails import from_state_delay_text
        check = self._single_taking_check()
        return from_state_delay_text(check.remote_delay) if check is not None and check.remote_delay else ''

    @pyqtProperty(bool, notify=changed)
    def canChoose(self):
        return self._o()['mode'] in ('choose', 'wait') and not self._busy and not self._done

    @pyqtProperty(bool, notify=changed)
    def canWait1d(self):
        return '1d' in self._o()['waits']

    @pyqtProperty(bool, notify=changed)
    def canWait7d(self):
        return '7d' in self._o()['waits']

    @pyqtProperty(str, notify=changed)
    def warning(self):
        from .qechanneldetails import from_state_warning_text
        o = self._o()
        taking = [r for r in o['rows'] if r['takes']]
        if not taking:
            return ''
        if len(taking) == 1:
            return from_state_warning_text(taking[0]['check'].saved_at or 0, o['name'])
        if platurum_messages.on_computer():
            return _('These copies were saved at the times shown above. If payments were sent or received on the old device '
                     'after that, or a copy had not left that device yet (for example, without the Internet), that copy is out '
                     'of date. Then, if {node} comes back before the wallet takes the funds and notices it, it takes '
                     'everything in that channel. If {node} is gone for good and has no watchtower, nobody can take them. Not '
                     'sure? Wait instead: the wallet then asks {node} again while it is open, closes nothing while {node} '
                     'answers, and closes the channels from these copies only at the deadline you choose (one day or 7 days).',
                     context='ChannelBackup').format(node=o['name'])
        return _('These copies were saved at the times shown above. If payments were sent or received on the old phone '
                 'after that, or a copy had not left the phone yet (for example, without Wi-Fi), that copy is out of date. '
                 'Then, if {node} comes back before the wallet takes the funds and notices it, it takes everything in '
                 'that channel. If {node} is gone for good and has no watchtower, nobody can take them. Not sure? Wait '
                 'instead: the wallet then asks {node} again while it is open, closes nothing while {node} answers, and '
                 'closes the channels from these copies only at the deadline you choose (one day or 7 days).',
                 context='ChannelBackup').format(node=o['name'])

    @pyqtProperty(str, notify=changed)
    def f5(self):
        from .qechanneldetails import from_state_f5_text
        return from_state_f5_text()

    @pyqtProperty(str, notify=changed)
    def proxyLine(self):
        lw = self.lnworker
        if lw is None or not lw._ss_proxy_on():
            return ''
        return _('While a proxy is on, the wallet does not close the channel by itself at the deadline: it only asks '
                 '{node} again.', context='ChannelBackup').format(node=self._o()['name'])

    @pyqtProperty(str, notify=changed)
    def waitText(self):
        return _('If {node} answers before the deadline, the wallet asks it to close the channel and publishes nothing '
                 'itself. If it does not, the wallet closes the channel from the saved copy at the deadline — while it '
                 'is open then, or the next time it is opened.', context='ChannelBackup').format(node=self._o()['name'])

    @pyqtProperty(bool, notify=changed)
    def busy(self):
        return self._busy

    @pyqtProperty(str, notify=changed)
    def busyText(self):
        from .qechanneldetails import from_state_busy_text
        return from_state_busy_text(self._o()['name']) if self._busy else ''

    @pyqtProperty('QVariantList', notify=changed)
    def results(self):
        return list(self._results)

    @pyqtProperty(bool, notify=changed)
    def done(self):
        return self._done

    # --- the choices ---

    def _taking(self) -> List[bytes]:
        return [r['cid'] for r in self._o()['rows'] if r['takes']]

    def _label(self, cid: bytes, text: str) -> str:
        if len(self._o()['rows']) < 2:
            return text
        lw = self.lnworker
        cb = lw.channel_backups.get(cid) if lw is not None else None
        return '{}: {}'.format(_channel_label(cb, cid), text)

    @pyqtSlot(str)
    def wait(self, kind):
        if kind not in ('1d', '7d') or not self.canChoose or kind not in self._o()['waits']:
            return
        self.do_wait(kind)

    @auth_protect(method='wallet', message=_('Let the wallet close the channel by itself at the deadline?',
                                              context='ChannelBackup'))
    def do_wait(self, kind):
        lw = self.lnworker
        if lw is None or self._busy or self._done:
            return
        node = self._o()['node']
        # check-v1 F6: the node may have answered, or our network gone, while the person authenticated
        live = offer_live(lw, node, self._since) if node is not None else None
        if live is not None:
            self._compute(live_only=True)
            return
        results, codes = [], []
        for cid in self._taking():
            try:
                # fix1 (review A A2): the core refuses `reachable` inside its write when the node answered since the
                # failed request (the same db.lock section as the reach's own write)
                code = lw.set_saved_state_choice(cid, kind, since=self._since)
            except Exception as e:
                _logger.info(f'saved state: the choice failed: {type(e).__name__}')
                code = 'error'
            codes.append(code)
            summary = lw.saved_state_summary(cid) if code is None else None
            results.append(self._label(cid, wait_result_text(code, (summary or {}).get('choice'), self._o()['name'],
                                                             self._now(), proxy=lw._ss_proxy_on())))
        if codes and all(c == 'reachable' for c in codes):
            # the node answered: the core's refusal is the verdict (fix2, re-review A N2 — a reach in the same whole
            # second before the request is refused by the core yet not seen by offer_live's precise time): the sheet
            # shows the «answers» line and title, no choice
            from .qechanneldetails import from_state_reason_text
            o = dict(self._o())
            o.update({'mode': 'none', 'live': 'reachable', 'waits': [],
                      'line': from_state_reason_text('reachable', o['name'])})
            self._offer = o
            self._core_reached = True  # the 5-s refresh keeps this verdict (its precise time would say «silent»)
            self.changed.emit()
            return
        self._results = results
        self._done = True
        self.changed.emit()

    @pyqtSlot()
    def closeNow(self):
        if not self.canChoose:
            return
        self.do_close_now()

    @auth_protect(method='wallet', message=_('Close the channel from the saved copy?', context='ChannelBackup'))
    def do_close_now(self):
        """slice 1's path (trigger 'person') per channel, one after another on a thread; the outcomes through the relay"""
        lw = self.lnworker
        if lw is None or self._busy or self._done:
            return
        cids = self._taking()
        if not cids:
            return
        from .qechanneldetails import from_state_request_note
        self._busy = True
        self.changed.emit()
        network = lw.wallet.network
        path = getattr(getattr(lw.wallet, 'storage', None), 'path', None)
        ref = self._ref

        def work():
            outcomes = []
            for cid in cids:
                try:
                    outcome = network.run_from_another_thread(lw.close_channel_from_saved_state(cid, trigger='person'))
                except Exception as e:
                    _logger.info(f'saved state: «Close now» failed: {type(e).__name__}')
                    outcome = None
                note = from_state_request_note(outcome)
                if note:
                    note_request(path, cid, note)
                outcomes.append((cid, outcome))
            _post(ref, '_on_closed', outcomes)
        threading.Thread(target=work, name='saved-state-close-now', daemon=True).start()

    def _on_closed(self, outcomes) -> None:
        from .qechanneldetails import from_state_reason_text, from_state_sent_text, from_state_progress_text
        lw = self.lnworker
        name = self._o()['name']
        results = []
        for cid, outcome in outcomes:
            cb = lw.channel_backups.get(cid) if lw is not None else None
            if outcome is None:
                text = from_state_reason_text('error', name)
            elif outcome.published:
                text = from_state_sent_text(int(cb.cb.remote_delay) if cb is not None else 0)
            elif outcome.state in ('signed', 'not_accepted'):
                text = from_state_progress_text(outcome.state, name)
            else:
                code = outcome.refusal
                if code == 'our_network':
                    code = 'history' if lw is not None and not lw.wallet.is_up_to_date() else 'no_network'
                text = from_state_reason_text(code, name, delivered=outcome.delivered)
            results.append(self._label(cid, text))
        self._busy = False
        self._results = results
        self._done = True
        self.changed.emit()
