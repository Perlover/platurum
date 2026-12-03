"""Platurum (BR-260 slice 1, track cloud-seam, plan v1 D1 + D5, edits N2-N4 of its check): the «cloud» place — a copy of the
channel backup in the app's own hidden folder of a cloud account — behind the documents interface of qesaf.

A cloud place is a place like a file place: its URI is `drive:<id>` and qesaf.get_documents() (the router, qesaf.RoutedDocuments)
hands every call on such a URI to the cloud get_cloud() returns at the moment of the call. The writer, the judge, the open gate,
the re-read before «close it yourself» and the restore source reader do not know which kind of place they read or write.

Three classes:
- CloudDocuments: the interface. The documents part is qesaf.Documents (the same three exceptions); the provider part is what the
  next slices call: `present`, available(), connect(), ensure_file(), list_backups(), forget(), bind(), account_of().
- NoCloud: the default, and the build without any cloud code forever. It calls nothing: every reading or writing method raises
  DocumentNoAccess at once, so a cloud place there is a place whose access is lost (plan v1 D4).
- PlainCloud: a cloud kept in a local directory, with switches for its failures, for the cells and the regtest stand.

The rules every implementation keeps (plan v1 D5):
- read(), write_truncate(), ensure_file() and list_backups() may block: they are called on a worker thread, never on the Qt GUI
  thread and never on the Electrum asyncio loop's thread; a thread that called one calls thread_done() before it ends (the router
  forwards it to the cloud);
- describe(), persist(), release() and forget() do no I/O (describe() may run on the GUI thread); release() never raises; the
  file in the cloud is never deleted by the wallet;
- create() and open() are the system windows of the file places: the router never hands them to a cloud (a cloud's own place is
  made by ensure_file());
- connect(on_result) is started on the GUI thread and calls on_result(code[, account]) on the GUI thread, code one of
  CONNECT_CODES; BR-368 (track drive-account, plan v2 D2′ + check A1): the person chooses the account in the provider's window, and
  the callback gets that account's address as a second argument only when it is not empty — every callback takes `account=''`;
- BR-368 (plan v2 D3′ + check A2): a cloud document belongs to ONE account. bind(uri, account) tells the provider which, before a
  read or a write of that document (no I/O; '' never clears a binding); a document never bound is served as before this track — by
  the account the provider would choose by itself (the places of 1.0.1). ensure_file() and list_backups() name their account; what
  they return is bound to it. account_of(uri): the account bound or learned (no I/O; '' unknown). An address is never logged and
  never put into an exception's text;
- no implementation takes a lock of the wallet, its lnworker or its db, and none is called under the db's lock;
- every method of qesaf.Documents is overridden: a NotImplementedError reaching the writer would read as a temporary error
  retried forever, not as a lost access.

A QEChannelBackup (or a QEChannelRestore, a stand) given its documents explicitly gets no router: a cloud place is served only
through qesaf.get_documents() or a qesaf.RoutedDocuments made by the caller.

Nothing of any cloud vendor's code lives in this module or is imported by it; the build that has a cloud installs its provider
with set_cloud().
"""
import hashlib
import os
import threading
import time
import uuid
from typing import Callable, Dict, List, Optional, Tuple

from .qesaf import Documents, DocumentInfo, DocumentGone, DocumentNoAccess, DocumentIOError, CLOUD_SCHEME

PREFIX = CLOUD_SCHEME + ':'

# connect(): the person allowed it / refused it / there is no cloud on this phone / the cloud did not answer
CONNECT_CODES = ('ok', 'refused', 'unavailable', 'io')


def cloud_id(uri: str) -> str:
    """the provider's id of a cloud place's URI (DocumentNoAccess: not a cloud URI)"""
    if not isinstance(uri, str) or not uri.startswith(PREFIX) or not uri[len(PREFIX):]:
        raise DocumentNoAccess(f'not a cloud document: {uri!r}')
    return uri[len(PREFIX):]


def cloud_uri(file_id: str) -> str:
    return PREFIX + file_id


class CloudDocuments(Documents):
    """the interface (module docstring)"""

    present = True  # the build has a cloud (a row for it can be shown)

    def available(self) -> bool:
        """the cloud can work on this phone (no I/O)"""
        raise NotImplementedError

    def connect(self, on_result: Callable[..., None]) -> None:
        raise NotImplementedError

    def ensure_file(self, name: str, account: str = '') -> str:
        """the URI of the file `name` in the app's folder of `account`: an existing one of that name, else a new empty one"""
        raise NotImplementedError

    def list_backups(self, account: str = '') -> List[Tuple[str, str]]:
        """(uri, name) of every file in the app's folder of `account`"""
        raise NotImplementedError

    def forget(self) -> None:
        """drop what the provider caches (the names of the documents it listed; no I/O). BR-368: the account is chosen again at
        every connect(), so nothing of it is kept to forget"""
        raise NotImplementedError

    def bind(self, uri: str, account: str) -> None:
        """the account the document `uri` belongs to (no I/O); '' changes nothing"""
        pass

    def account_of(self, uri: str) -> str:
        """the account bound to, or learned for, `uri` (no I/O); '' unknown"""
        return ''

    # the system windows are the file places' (the router never calls these)
    def create(self, suggested_name, mime, on_result):
        on_result(None)

    def open(self, mimes, on_result, *, writable=False):
        on_result(None)

    def persist(self, uri, *, write=True):
        pass

    def release(self, uri):
        pass

    def thread_done(self):
        pass


class NoCloud(CloudDocuments):
    """no cloud in this build: nothing is called, a cloud place reads as a place whose access is lost"""

    present = False

    @staticmethod
    def _none(uri=None) -> DocumentNoAccess:
        return DocumentNoAccess('no cloud in this build')

    def available(self):
        return False

    def connect(self, on_result):
        on_result('unavailable')

    def ensure_file(self, name, account=''):
        raise self._none()

    def list_backups(self, account=''):
        raise self._none()

    def forget(self):
        pass

    def describe(self, uri):
        raise self._none(uri)  # its callers fall back to the URI (qechannelbackup._on_created, the restore reader)

    def read(self, uri, max_bytes):
        raise self._none(uri)

    def write_truncate(self, uri, data):
        raise self._none(uri)


_id_lock = threading.Lock()
_last_id_ns = 0


def _creation_ordered_id() -> str:
    """an id that sorts by creation (BR-260 track cloud-place, plan v2 E9: of two files of one name the provider takes the
    earliest made, as the Play provider does by createdTime)"""
    global _last_id_ns
    with _id_lock:
        _last_id_ns = max(time.time_ns(), _last_id_ns + 1)
        return f'{_last_id_ns:020d}{uuid.uuid4().hex[:8]}'


class PlainCloud(CloudDocuments):
    """a cloud kept in `directory`: a file `<id>` holds a document, `<id>.name` its name (names may repeat, as in a real cloud
    folder; ids never, and they sort by creation). Switches: `fail` — None, or the error every reading and writing call raises
    ('no_access', 'gone', 'io'); `fail_uris` — {uri: one of those}: the error read() of that one document raises;
    `consent` — connect()'s code; `is_available`; `defer` — connect() keeps its callback in `pending` (answer() calls them)
    instead of answering at once, as a consent window does; `hold` — an Event ensure_file() waits on.
    BR-368 (track drive-account, plan v2 §2): accounts. The account '' is `directory` itself (every cell before this track); another
    account has a folder of its own under it. `choose` — the account connect() answers (passed to the callback only when not empty);
    `remembered` — the account a document never bound is served by (what Play services remember); `reports_account` — after a good read
    or write of a document never bound, the provider learns `remembered` for it (as a token naming its account); `bound` — uri →
    account; `unbound` — (method, uri) of every read or write of a document never bound; `served` — (method, uri, account) of every
    read and write: the account whose folder served it.
    `log`: (method, uri, thread name) of every reading or writing call; `calls`: (method, uri, thread name) of EVERY call of
    the provider (connect, available, describe, forget… — what «no call before the person's tap» is measured with);
    `done_threads`: the names of the threads that called thread_done()."""

    FAILURES = {'no_access': DocumentNoAccess, 'gone': DocumentGone, 'io': DocumentIOError}

    def __init__(self, directory: str, *, provider: str = 'Plain cloud'):
        self.directory = directory
        os.makedirs(directory, exist_ok=True)
        self.provider = provider
        self.fail = None  # type: Optional[str]
        self.fail_uris = {}  # type: Dict[str, str]
        self.consent = 'ok'
        self.is_available = True
        self.defer = False
        self.pending = []  # type: List[Callable[[str], None]]
        self.hold = None  # type: Optional[threading.Event]
        self.choose = ''
        self.remembered = ''
        self.reports_account = False
        self.bound = {}  # type: Dict[str, str]
        self.unbound = []  # type: List[Tuple[str, str]]
        self.served = []  # type: List[Tuple[str, str, str]]
        self.forgotten = 0
        self.log = []  # type: List[Tuple[str, str, str]]
        self.calls = []  # type: List[Tuple[str, str, str]]
        self.done_threads = []  # type: List[str]
        self._lock = threading.Lock()

    def _call(self, method: str, uri: str = '') -> None:
        with self._lock:
            self.calls.append((method, uri, threading.current_thread().name))

    def cloud_calls(self) -> List[Tuple[str, str, str]]:
        """the calls that may reach the account or the network (plan v2 D7)"""
        with self._lock:
            return [c for c in self.calls if c[0] in ('connect', 'ensure_file', 'list_backups', 'read', 'write_truncate')]

    def answer(self, code: str) -> None:
        """the deferred consent windows answer `code` (on the caller's thread: the cells call it on the GUI thread)"""
        pending, self.pending = self.pending, []
        for cb in pending:
            self._answer_one(cb, code)

    def _answer_one(self, cb, code: str) -> None:
        if code == 'ok' and self.choose:
            cb(code, self.choose)
        else:
            cb(code)

    # --- accounts (no I/O) ---

    def folder_of(self, account: str) -> str:
        if not account:
            return self.directory
        folder = os.path.join(self.directory, 'account-' + hashlib.sha256(account.encode('utf-8')).hexdigest()[:16])
        os.makedirs(folder, exist_ok=True)
        return folder

    def bind(self, uri, account):
        self._call('bind', uri)
        if account:
            with self._lock:
                self.bound[uri] = account

    def account_of(self, uri):
        with self._lock:
            return self.bound.get(uri, '')

    def _serving(self, method: str, uri: str) -> str:
        """the account whose folder serves `uri` now, recorded"""
        with self._lock:
            account = self.bound.get(uri)
            if account is None:
                self.unbound.append((method, uri))
                account = self.remembered
            self.served.append((method, uri, account))
        return account

    def _learn(self, uri: str) -> None:
        with self._lock:
            if self.reports_account and self.remembered and uri not in self.bound:
                self.bound[uri] = self.remembered

    # --- the cells' and the stand's helpers ---

    def path_of(self, uri: str, account: Optional[str] = None) -> str:
        """the file of `uri` in the folder of `account` (None: the account bound to it, else `remembered`)"""
        file_id = cloud_id(uri)
        if os.sep in file_id or file_id.startswith('.') or file_id.endswith('.name'):
            raise DocumentNoAccess(f'not a document of this cloud: {uri!r}')
        if account is None:
            with self._lock:
                account = self.bound.get(uri, self.remembered)
        return os.path.join(self.folder_of(account), file_id)

    def put(self, name: str, data: bytes = b'', account: str = '') -> str:
        """a new file `name` holding `data` in the folder of `account` (another device's copy, a twin of a name); its URI"""
        file_id = _creation_ordered_id()
        path = os.path.join(self.folder_of(account), file_id)
        with open(path + '.name', 'w', encoding='utf-8') as f:
            f.write(name)
        with open(path, 'wb') as f:
            f.write(data)
        return cloud_uri(file_id)

    # --- the provider part ---

    def _record(self, method: str, uri: str = '') -> None:
        self._call(method, uri)
        with self._lock:
            self.log.append((method, uri, threading.current_thread().name))
        if self.fail is not None:
            raise self.FAILURES[self.fail](f'{self.fail} (plain cloud)')

    def available(self):
        self._call('available')
        return bool(self.is_available)

    def connect(self, on_result):
        self._call('connect')
        if self.defer:
            self.pending.append(on_result)
            return
        self._answer_one(on_result, self.consent)

    def _names(self, account: str = '') -> List[Tuple[str, str]]:
        folder = self.folder_of(account)
        out = []
        for entry in sorted(os.listdir(folder)):
            if entry.endswith('.name') and os.path.exists(os.path.join(folder, entry[:-5])):
                with open(os.path.join(folder, entry), encoding='utf-8') as f:
                    out.append((cloud_uri(entry[:-5]), f.read()))
        return out

    def ensure_file(self, name, account=''):
        self._record('ensure_file')
        hold = self.hold
        if hold is not None:
            hold.wait(30)
        try:
            found = next((uri for uri, n in self._names(account) if n == name), None)
            uri = found if found is not None else self.put(name, account=account)
        except OSError as e:
            raise DocumentIOError(str(e)) from e
        if account:
            with self._lock:
                self.bound[uri] = account
        return uri

    def list_backups(self, account=''):
        self._record('list_backups')
        try:
            out = sorted(self._names(account), key=lambda x: (x[1], x[0]))
        except OSError as e:
            raise DocumentIOError(str(e)) from e
        if account:
            with self._lock:
                for uri, _n in out:
                    self.bound[uri] = account
        return out

    def forget(self):
        self._call('forget')
        self.forgotten += 1

    # --- the documents part ---

    def describe(self, uri):
        self._call('describe', uri)
        path = self.path_of(uri)
        try:
            with open(path + '.name', encoding='utf-8') as f:
                name = f.read()
        except FileNotFoundError as e:
            raise DocumentGone(str(e)) from e
        except OSError as e:
            raise DocumentIOError(str(e)) from e
        return DocumentInfo(name=name, provider=self.provider, local=False)

    def read(self, uri, max_bytes):
        self.path_of(uri)  # not a document of this cloud: DocumentNoAccess before anything is recorded
        path = self.path_of(uri, self._serving('read', uri))
        self._record('read', uri)
        if uri in self.fail_uris:
            raise self.FAILURES[self.fail_uris[uri]](f'{self.fail_uris[uri]} (plain cloud, this document)')
        try:
            with open(path, 'rb') as f:
                data = f.read(max_bytes + 1)
        except FileNotFoundError as e:
            raise DocumentGone(str(e)) from e
        except OSError as e:
            raise DocumentIOError(str(e)) from e
        self._learn(uri)
        return data

    def write_truncate(self, uri, data):
        self.path_of(uri)
        path = self.path_of(uri, self._serving('write_truncate', uri))
        self._record('write_truncate', uri)
        if not os.path.exists(path):  # a document that is gone stays gone
            raise DocumentGone(f'no such document: {uri}')
        try:
            with open(path, 'r+b') as f:
                f.truncate(0)
                f.write(data)
        except FileNotFoundError as e:
            raise DocumentGone(str(e)) from e
        except OSError as e:
            raise DocumentIOError(str(e)) from e
        self._learn(uri)

    def persist(self, uri, *, write=True):
        self._call('persist', uri)

    def release(self, uri):
        self._call('release', uri)

    def thread_done(self):
        with self._lock:
            self.done_threads.append(threading.current_thread().name)


_NO_CLOUD = NoCloud()
_cloud = None  # type: Optional[CloudDocuments]


def get_cloud() -> CloudDocuments:
    """the cloud of this app: the one set_cloud() installed, else NoCloud"""
    cloud = _cloud
    return cloud if cloud is not None else _NO_CLOUD


def set_cloud(cloud: Optional[CloudDocuments]) -> None:
    """the build that has a cloud, the cells and the regtest stand install it here (None: NoCloud again); the router looks it up
    at every call, so a cloud installed after the first wallet loaded is the one its places get"""
    global _cloud
    _cloud = cloud
