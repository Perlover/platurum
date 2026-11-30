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
from electrum.util import register_callback, unregister_callback
from electrum.lnchannel import ChannelState, ChanCloseOption
from electrum.lnutil import OnchainChannelBackupStorage
from electrum.lnworker import ChannelBackupImportStopped, ChannelBackupPeerUnreachable, SavedStateReading

from .auth import AuthMixin, auth_protect
from . import qesaf
from .qechannelbackup import WalletStopped, MAX_READ

if TYPE_CHECKING:
    from .qewallet import QEWallet

_logger = get_logger(__name__)

# the outcome of the last close request per (wallet path, channel id), for this process only (plan v2 Р9): the channel
# page reads it (QEChannelDetails.backupRequestState) to show [restore.offline] and «Retry»
REQUEST_SENT, REQUEST_OFFLINE, REQUEST_FAILED = 'sent', 'offline', 'failed'
_requests: Dict[Tuple[str, str], str] = {}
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
    relay().requestNoted.emit(path or '', cid.hex())


def same_node(a: bytes, b: bytes) -> bool:
    """review A N2: a channel found from the seed knows only the prefix of its node, an imported record the whole id"""
    return bool(a) and bool(b) and (a.startswith(b) or b.startswith(a))


# the outcomes of an import that bring something the person can use (review A N7: only these pass the step)
USABLE = ('imported', 'replaced', 'imported_cannot_sweep', 'already_present', 'live_channel', 'older_than_present')


def request_state(path: Optional[str], cid: bytes) -> str:
    with _requests_lock:
        return _requests.get((path or '', cid.hex()), '')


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
    if n:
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
        self._ref = weakref.ref(self)
        relay()  # made here, on the GUI thread, before any worker thread needs it
        # the registry keeps weak references: held here
        self._cb_channels = self._on_core_event
        register_callback(self._cb_channels, ['channels_updated', 'channel'])

    # --- life ---

    @pyqtSlot()
    def stop(self):
        try:
            unregister_callback(self._cb_channels)
        except Exception:
            pass

    def _on_core_event(self, wallet, *args):
        w = self._wallet
        if w is not None and wallet is w.wallet:
            _post(self._ref, '_on_rebuild')

    @pyqtSlot()
    def _on_rebuild(self):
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
            tx = self.lnworker.wallet.adb.get_transaction(closing[0])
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
        req = request_state(self._path(), cid)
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
                                'state': self.state_text(cid)})
        rows = []
        for key in sorted(order, key=lambda k: (k is not None, order.index(k))):
            if key is not None:
                rows.append({'kind': 'header', 'cid': '', 'name': key.hex()[:16],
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
        self._read_document(place['uri'], legacy=False)

    def _documents(self):
        backup = self.backup
        return backup.documents if backup is not None else qesaf.get_documents()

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
        packages = list(source.packages)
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
        if not cid_hex:
            self._requesting = False
            self.requestsDone.emit()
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
            jobs = [(uri, True) for uri in sorted(lw.saved_state_sources())]
            try:
                places = [p for p in load_store(wallet.db)['places'] if p.get('kind') == 'file' and p.get('uri')]
            except Exception:
                places = []
            jobs += [(p['uri'], False) for p in places if p['uri'] not in dict(jobs)]
            for uri, legacy in jobs:
                try:
                    data = docs.read(uri, MAX_READ)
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
