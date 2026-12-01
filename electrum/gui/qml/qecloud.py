"""Platurum (BR-260 slice 1, track cloud-seam, plan v1 D1 + D5, edits N2-N4 of its check): the «cloud» place — a copy of the
channel backup in the app's own hidden folder of a cloud account — behind the documents interface of qesaf.

A cloud place is a place like a file place: its URI is `drive:<id>` and qesaf.get_documents() (the router, qesaf.RoutedDocuments)
hands every call on such a URI to the cloud get_cloud() returns at the moment of the call. The writer, the judge, the open gate,
the re-read before «close it yourself» and the restore source reader do not know which kind of place they read or write.

Three classes:
- CloudDocuments: the interface. The documents part is qesaf.Documents (the same three exceptions); the provider part is what the
  next slices call: `present`, available(), connect(), ensure_file(), list_backups(), forget().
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
- connect(on_result) is started on the GUI thread and calls on_result(code) on the GUI thread, code one of CONNECT_CODES;
- no implementation takes a lock of the wallet, its lnworker or its db, and none is called under the db's lock;
- every method of qesaf.Documents is overridden: a NotImplementedError reaching the writer would read as a temporary error
  retried forever, not as a lost access.

A QEChannelBackup (or a QEChannelRestore, a stand) given its documents explicitly gets no router: a cloud place is served only
through qesaf.get_documents() or a qesaf.RoutedDocuments made by the caller.

Nothing of any cloud vendor's code lives in this module or is imported by it; the build that has a cloud installs its provider
with set_cloud().
"""
import os
import threading
import uuid
from typing import Callable, List, Optional, Tuple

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

    def connect(self, on_result: Callable[[str], None]) -> None:
        raise NotImplementedError

    def ensure_file(self, name: str) -> str:
        """the URI of the file `name` in the app's folder: an existing one of that name, else a new empty one"""
        raise NotImplementedError

    def list_backups(self) -> List[Tuple[str, str]]:
        """(uri, name) of every file in the app's folder"""
        raise NotImplementedError

    def forget(self) -> None:
        """drop what the provider keeps of the account's access (no I/O)"""
        raise NotImplementedError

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

    def ensure_file(self, name):
        raise self._none()

    def list_backups(self):
        raise self._none()

    def forget(self):
        pass

    def describe(self, uri):
        raise self._none(uri)  # its callers fall back to the URI (qechannelbackup._on_created, the restore reader)

    def read(self, uri, max_bytes):
        raise self._none(uri)

    def write_truncate(self, uri, data):
        raise self._none(uri)


class PlainCloud(CloudDocuments):
    """a cloud kept in `directory`: a file `<id>` holds a document, `<id>.name` its name (names may repeat, as in a real cloud
    folder; ids never). Switches: `fail` — None, or the error every reading and writing call raises ('no_access', 'gone', 'io');
    `consent` — connect()'s code; `is_available`. `log`: (method, uri, thread name) of every reading or writing call;
    `done_threads`: the names of the threads that called thread_done()."""

    FAILURES = {'no_access': DocumentNoAccess, 'gone': DocumentGone, 'io': DocumentIOError}

    def __init__(self, directory: str, *, provider: str = 'Plain cloud'):
        self.directory = directory
        os.makedirs(directory, exist_ok=True)
        self.provider = provider
        self.fail = None  # type: Optional[str]
        self.consent = 'ok'
        self.is_available = True
        self.forgotten = 0
        self.log = []  # type: List[Tuple[str, str, str]]
        self.done_threads = []  # type: List[str]
        self._lock = threading.Lock()

    # --- the cells' and the stand's helpers ---

    def path_of(self, uri: str) -> str:
        file_id = cloud_id(uri)
        if os.sep in file_id or file_id.startswith('.') or file_id.endswith('.name'):
            raise DocumentNoAccess(f'not a document of this cloud: {uri!r}')
        return os.path.join(self.directory, file_id)

    def put(self, name: str, data: bytes = b'') -> str:
        """a new file `name` holding `data` (another device's copy, a twin of a name); its URI"""
        file_id = uuid.uuid4().hex[:20]
        path = os.path.join(self.directory, file_id)
        with open(path + '.name', 'w', encoding='utf-8') as f:
            f.write(name)
        with open(path, 'wb') as f:
            f.write(data)
        return cloud_uri(file_id)

    # --- the provider part ---

    def _record(self, method: str, uri: str = '') -> None:
        with self._lock:
            self.log.append((method, uri, threading.current_thread().name))
        if self.fail is not None:
            raise self.FAILURES[self.fail](f'{self.fail} (plain cloud)')

    def available(self):
        return bool(self.is_available)

    def connect(self, on_result):
        on_result(self.consent)

    def _names(self) -> List[Tuple[str, str]]:
        out = []
        for entry in sorted(os.listdir(self.directory)):
            if entry.endswith('.name') and os.path.exists(os.path.join(self.directory, entry[:-5])):
                with open(os.path.join(self.directory, entry), encoding='utf-8') as f:
                    out.append((cloud_uri(entry[:-5]), f.read()))
        return out

    def ensure_file(self, name):
        self._record('ensure_file')
        try:
            for uri, n in self._names():
                if n == name:
                    return uri
            return self.put(name)
        except OSError as e:
            raise DocumentIOError(str(e)) from e

    def list_backups(self):
        self._record('list_backups')
        try:
            return sorted(self._names(), key=lambda x: (x[1], x[0]))
        except OSError as e:
            raise DocumentIOError(str(e)) from e

    def forget(self):
        self.forgotten += 1

    # --- the documents part ---

    def describe(self, uri):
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
        path = self.path_of(uri)
        self._record('read', uri)
        try:
            with open(path, 'rb') as f:
                return f.read(max_bytes + 1)
        except FileNotFoundError as e:
            raise DocumentGone(str(e)) from e
        except OSError as e:
            raise DocumentIOError(str(e)) from e

    def write_truncate(self, uri, data):
        path = self.path_of(uri)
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
