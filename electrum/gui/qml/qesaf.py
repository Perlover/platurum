"""Platurum (BR-259, track backup-places, plan v2 Р-К): the documents a wallet writes its channel backup to.

One interface, two implementations:
- AndroidDocuments: the Storage Access Framework. The system window "Create document" (ACTION_CREATE_DOCUMENT) or
  "Open document" (ACTION_OPEN_DOCUMENT) gives the URI of ONE document the user chose; the app takes a persistable
  permission on it (read and write). No permission in the manifest, never "all files". The window is started from the
  GUI thread, its result comes back on Android's UI thread and is handed to the Qt GUI thread by a signal. Reading and
  writing go through ContentResolver.openFileDescriptor (any thread; a Python thread that used jnius calls
  thread_done() before it ends).
- PlainDocuments: plain paths (file://...), for the cells and the regtest stand, and on every platform that is not
  Android.
get_documents() gives them behind RoutedDocuments (BR-260): a cloud place's URI (drive:...) goes to the cloud of qecloud.py.

A place is a URI the user chose: no folder is ever listed, and a sync program's conflict copies (*.sync-conflict-*)
are never searched (the owner's rule (5), design v2 §10).
"""
import errno
import os
import threading
import dataclasses
from typing import Callable, Optional, Sequence
from urllib.parse import unquote, urlparse, quote

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot, Qt

from electrum import platform
from electrum.logging import get_logger

_logger = get_logger(__name__)


class DocumentError(Exception):
    """reading or writing a document failed"""


class DocumentGone(DocumentError):
    """the document does not exist any more (FileNotFoundException)"""
    # BR-725 (track copy-heals, plan v2 D2): Android's word alone — a document provider that is being updated or crashed looks the same
    # for a while; the channel backup's writer names the document gone only once this answer has held
    unconfirmed = False


class DocumentNoAccess(DocumentError):
    """the app has no access to the document any more (SecurityException: the permission was taken back, or a
    reinstall)"""


class DocumentIOError(DocumentError):
    """any other failure: the provider does not answer, an I/O error (temporary)"""
    unanswered = False  # BR-725 (plan v2 D2): the provider said nothing of the document (not even that it is there)


@dataclasses.dataclass(frozen=True)
class DocumentInfo:
    name: str        # the document's name as its provider shows it
    provider: str    # the name of the provider app ('' when unknown)
    local: bool      # the provider is the phone's own memory (internal storage, SD card, Downloads, media)


# the providers of the phone's own memory (design v2 §2.3): a document there asks the Syncthing question
LOCAL_AUTHORITIES = (
    'com.android.externalstorage.documents',
    'com.android.providers.downloads.documents',
    'com.android.providers.media.documents',
)


class Documents:
    """the interface. create/open call on_result(uri or None) on the Qt GUI thread; None: the user cancelled"""

    def create(self, suggested_name: str, mime: str, on_result: Callable[[Optional[str]], None]) -> None:
        raise NotImplementedError

    def open(self, mimes: Sequence[str], on_result: Callable[[Optional[str]], None], *, writable: bool = False) -> None:
        raise NotImplementedError

    def persist(self, uri: str, *, write: bool = True) -> None:
        raise NotImplementedError

    def release(self, uri: str) -> None:
        raise NotImplementedError

    def describe(self, uri: str) -> DocumentInfo:
        raise NotImplementedError

    def read(self, uri: str, max_bytes: int) -> bytes:
        """at most max_bytes + 1 bytes (so that the caller sees a document that is too big)"""
        raise NotImplementedError

    def write_truncate(self, uri: str, data: bytes) -> None:
        """the whole document replaced by data (mode 'wt'); never creates a document that is gone"""
        raise NotImplementedError

    def thread_done(self) -> None:
        """called by a thread that read or wrote, before it ends"""

    def can_show(self, uri: str) -> bool:
        """BR-375 (design v2 §5, step 6): Android's «Open» window can be started at this document's folder"""
        return False

    def show(self, uri: str) -> None:
        """BR-375 (design v2 §5, plan v2 D11): Android's «Open» window at the folder of this document, «if the app that
        keeps it allows this»; its answer is thrown away — no permission taken, no place, nothing written, no URI logged"""


class PlainDocuments(Documents):
    """documents as plain files. create(): a new empty file in `directory` under the suggested name, a name taken already
    getting " (1)", " (2)"... as Android's providers do; no directory → the user "cancelled". A cell may replace
    `next_create` / `next_open` by a callable returning the URI (or None) for the next window."""

    def __init__(self, directory: Optional[str] = None, *, local: bool = False, provider: str = 'Files'):
        self.directory = directory
        self.local = local
        self.provider = provider
        self.next_create = None  # type: Optional[Callable[[str], Optional[str]]]
        self.next_open = None    # type: Optional[Callable[[], Optional[str]]]
        self.persisted = set()
        self.released = []
        self.shown = []  # BR-375: the URIs show() was called with (the cells)

    @staticmethod
    def uri_for(path: str) -> str:
        return 'file://' + quote(os.path.abspath(path))

    @staticmethod
    def path_of(uri: str) -> str:
        parsed = urlparse(uri)
        if parsed.scheme != 'file':
            raise DocumentNoAccess(f'not a plain document: {uri}')
        return unquote(parsed.path)

    def create(self, suggested_name, mime, on_result):
        if self.next_create is not None:
            maker, self.next_create = self.next_create, None
            on_result(maker(suggested_name))
            return
        if not self.directory:
            on_result(None)
            return
        base, ext = os.path.splitext(suggested_name)
        path = os.path.join(self.directory, suggested_name)
        n = 0
        while os.path.exists(path):
            n += 1
            path = os.path.join(self.directory, f'{base} ({n}){ext}')
        with open(path, 'wb'):
            pass
        on_result(self.uri_for(path))

    def open(self, mimes, on_result, *, writable=False):
        if self.next_open is not None:
            maker, self.next_open = self.next_open, None
            on_result(maker())
            return
        on_result(None)

    def persist(self, uri, *, write=True):
        self.persisted.add(uri)

    def release(self, uri):
        self.persisted.discard(uri)
        self.released.append(uri)

    def show(self, uri):
        """(the cells) the call is recorded; can_show stays False here — no window to open without Android"""
        self.shown.append(uri)

    def describe(self, uri):
        return DocumentInfo(name=os.path.basename(self.path_of(uri)), provider=self.provider, local=self.local)

    def read(self, uri, max_bytes):
        path = self.path_of(uri)
        try:
            with open(path, 'rb') as f:
                return f.read(max_bytes + 1)
        except FileNotFoundError as e:
            raise DocumentGone(str(e)) from e
        except PermissionError as e:
            raise DocumentNoAccess(str(e)) from e
        except OSError as e:
            raise DocumentIOError(str(e)) from e

    def write_truncate(self, uri, data):
        path = self.path_of(uri)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_TRUNC)  # no O_CREAT: a document that is gone stays gone
        except FileNotFoundError as e:
            raise DocumentGone(str(e)) from e
        except PermissionError as e:
            raise DocumentNoAccess(str(e)) from e
        except OSError as e:
            raise DocumentIOError(str(e)) from e
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(data)
        except OSError as e:
            raise _opened(DocumentIOError(str(e))) from e


class _ResultBridge(QObject):
    """hands an activity result from Android's UI thread to the Qt GUI thread (the object lives there)"""
    result = pyqtSignal(object, object)

    def __init__(self):
        QObject.__init__(self)
        self.result.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot(object, object)
    def _deliver(self, callback, uri):
        try:
            callback(uri)
        except Exception:
            _logger.exception('the result of a document window')


class AndroidDocuments(Documents):
    REQUEST_CODE_CREATE = 24617  # random 16 bit ints, other than the biometric activity's (qebiometrics.py)
    REQUEST_CODE_OPEN = 24618
    REQUEST_CODE_SHOW = 24619  # BR-375 (plan v2 D11): «Show in the system file window»; its answer is thrown away
    RESULT_OK = -1

    def __init__(self):
        from jnius import autoclass
        self._autoclass = autoclass
        self._activity = autoclass('org.kivy.android.PythonActivity').mActivity
        self._Intent = autoclass('android.content.Intent')
        self._Uri = autoclass('android.net.Uri')
        self._String = autoclass('java.lang.String')
        self._bridge = _ResultBridge()  # made on the GUI thread
        self._pending = {}  # request code -> on_result
        self._bound = False
        self._lock = threading.Lock()

    # --- the system windows (GUI thread) ---

    def _bind(self):
        if not self._bound:
            from android import activity
            activity.bind(on_activity_result=self._on_activity_result)
            self._bound = True

    def _start(self, intent, code, on_result):
        with self._lock:
            self._pending[code] = on_result
        self._bind()
        self._activity.startActivityForResult(intent, code)

    def _flags(self, write: bool) -> int:
        I = self._Intent
        flags = I.FLAG_GRANT_READ_URI_PERMISSION | I.FLAG_GRANT_PERSISTABLE_URI_PERMISSION
        if write:
            flags |= I.FLAG_GRANT_WRITE_URI_PERMISSION
        return flags

    def create(self, suggested_name, mime, on_result):
        I = self._Intent
        intent = I(I.ACTION_CREATE_DOCUMENT)
        intent.addCategory(I.CATEGORY_OPENABLE)
        intent.setType(self._String(mime))
        intent.putExtra(I.EXTRA_TITLE, self._String(suggested_name))
        intent.addFlags(self._flags(True))
        self._start(intent, self.REQUEST_CODE_CREATE, on_result)

    def open(self, mimes, on_result, *, writable=False):
        I = self._Intent
        intent = I(I.ACTION_OPEN_DOCUMENT)
        intent.addCategory(I.CATEGORY_OPENABLE)
        intent.setType(self._String('*/*'))
        intent.addFlags(self._flags(writable))
        self._start(intent, self.REQUEST_CODE_OPEN, on_result)

    def can_show(self, uri):
        try:
            return urlparse(uri).scheme == 'content'
        except ValueError:
            return False

    def show(self, uri):
        """BR-375 (plan v2 D11): ACTION_OPEN_DOCUMENT with EXTRA_INITIAL_URI = the document (API 26, the app's minimum), no
        grant flags; the result goes to a no-op — the chosen document, if any, is never persisted, stored or logged"""
        I = self._Intent
        intent = I(I.ACTION_OPEN_DOCUMENT)
        intent.addCategory(I.CATEGORY_OPENABLE)
        intent.setType(self._String('*/*'))
        contract = self._autoclass('android.provider.DocumentsContract')
        intent.putExtra(contract.EXTRA_INITIAL_URI, self._cast_parcelable(self._uri(uri)))
        self._start(intent, self.REQUEST_CODE_SHOW, lambda _uri: None)

    def _cast_parcelable(self, obj):
        """putExtra(String, Parcelable): jnius picks an overload by the Java type of the argument"""
        from jnius import cast
        return cast('android.os.Parcelable', obj)

    def _on_activity_result(self, requestCode, resultCode, intent):
        with self._lock:
            on_result = self._pending.pop(requestCode, None)
        if on_result is None:
            return  # another window's result (the biometric activity binds too)
        uri = None
        try:
            if resultCode == self.RESULT_OK and intent is not None and intent.getData() is not None:
                uri = intent.getData().toString()
        except Exception:
            _logger.exception('the result of a document window')
        _logger.info(f'document window {requestCode}: {"a document chosen" if uri else "cancelled"}')
        self._bridge.result.emit(on_result, uri)

    # --- the documents (any thread) ---

    def _resolver(self):
        return self._activity.getContentResolver()

    def _uri(self, uri: str):
        return self._Uri.parse(uri)

    def _flags_rw(self) -> int:
        I = self._Intent
        return I.FLAG_GRANT_READ_URI_PERMISSION | I.FLAG_GRANT_WRITE_URI_PERMISSION

    def persist(self, uri, *, write=True):
        I = self._Intent
        flags = self._flags_rw() if write else I.FLAG_GRANT_READ_URI_PERMISSION
        self._resolver().takePersistableUriPermission(self._uri(uri), flags)

    def release(self, uri):
        try:
            self._resolver().releasePersistableUriPermission(self._uri(uri), self._flags_rw())
        except Exception:
            _logger.info('could not release the permission of a document (gone already?)')

    def describe(self, uri):
        authority = urlparse(uri).netloc
        name = ''
        try:
            columns = self._autoclass('android.provider.OpenableColumns')
            cursor = self._resolver().query(self._uri(uri), [columns.DISPLAY_NAME], None, None, None)
            if cursor is not None:
                try:
                    if cursor.moveToFirst():
                        name = cursor.getString(0) or ''
                finally:
                    cursor.close()
        except Exception:
            _logger.info('could not read the name of a document')
        provider = ''
        try:
            pm = self._activity.getPackageManager()
            info = pm.resolveContentProvider(self._String(authority), 0)
            if info is not None:
                # BR-429: pyjnius already turns the returned CharSequence into a Python str (`.toString()` on it raised
                # AttributeError and the name was always empty); a Java object is still asked for its string
                label = info.loadLabel(pm)
                provider = label if isinstance(label, str) else (label.toString() if label is not None else '')
        except Exception:
            _logger.info('could not read the name of a document provider')
        if not name:
            name = unquote(uri.rsplit('/', 1)[-1])
        return DocumentInfo(name=name, provider=provider, local=authority in LOCAL_AUTHORITIES)

    def _mapped(self, e: Exception, uri: str, *, write: bool) -> DocumentError:
        classname = getattr(e, 'classname', '') or ''
        if 'FileNotFoundException' in classname:
            return self._not_found(e, uri, write=write)
        if 'SecurityException' in classname:
            return DocumentNoAccess(str(e))
        return self._unanswered(str(e))

    @staticmethod
    def _unanswered(text: str) -> DocumentIOError:
        e = DocumentIOError(text)
        e.unanswered = True
        return e

    def _not_found(self, e: Exception, uri: str, *, write: bool) -> DocumentError:
        """review B F9: DocumentsProvider.openDocument may throw only FileNotFoundException, so a cloud provider's
        passing failure arrives as one too. Decided by the evidence the system keeps: the permission no longer held →
        no access; the provider no longer lists the document → gone; it still lists it → a temporary error (retried).
        BR-725 (track copy-heals, plan v2 D2): «no longer lists» is `unconfirmed` — a provider that is not there for a moment
        may answer the same null (not measured)"""
        try:
            held = self._permission_held(uri, write=write)
        except Exception:
            held = None
        if held is False:
            return DocumentNoAccess(str(e))
        try:
            listed = self._listed(uri)
        except Exception:
            listed = None  # the provider does not answer either: temporary
        if listed is None:
            return self._unanswered(str(e))
        if listed is False:
            gone = DocumentGone(str(e))
            gone.unconfirmed = True
            return gone
        return DocumentIOError(str(e))

    def _permission_held(self, uri: str, *, write: bool) -> bool:
        wanted = self._uri(uri)
        for perm in self._resolver().getPersistedUriPermissions().toArray():
            if perm.getUri().equals(wanted) and (perm.isWritePermission() if write else perm.isReadPermission()):
                return True
        return False

    def _listed(self, uri: str) -> bool:
        """the provider's own row of the document (DocumentsProvider.query answers null for a document it no longer
        has)"""
        columns = self._autoclass('android.provider.OpenableColumns')
        cursor = self._resolver().query(self._uri(uri), [columns.DISPLAY_NAME], None, None, None)
        if cursor is None:
            return False
        try:
            return bool(cursor.moveToFirst())
        finally:
            cursor.close()

    def _open(self, uri: str, mode: str):
        try:
            pfd = self._resolver().openFileDescriptor(self._uri(uri), mode)
        except Exception as e:
            raise self._mapped(e, uri, write=mode != 'r') from e
        if pfd is None:
            raise self._unanswered('no descriptor')
        return pfd

    def read(self, uri, max_bytes):
        pfd = self._open(uri, 'r')
        return read_descriptor(pfd, max_bytes)

    def write_truncate(self, uri, data):
        pfd = self._open(uri, 'wt')
        write_descriptor(pfd, data)

    def thread_done(self):
        try:
            import jnius
            jnius.detach()
        except Exception:
            pass


# the descriptor stays attached to its ParcelFileDescriptor (review A N1 = B F3): detachFd() tells the provider at once
# that the descriptor was DETACHED (its OnCloseListener gets FileDescriptorDetachedException, before a byte is written),
# and a provider that uploads on a clean close (a cloud provider) then never uploads. The bytes go through a dup of the
# descriptor; then ParcelFileDescriptor.close() — the clean close the provider waits for. A failed close is an error of
# the place, never "written".

def read_descriptor(pfd, max_bytes: int) -> bytes:
    """at most max_bytes + 1 bytes of an open ParcelFileDescriptor, which is then closed"""
    try:
        try:
            with os.fdopen(os.dup(pfd.getFd()), 'rb') as f:
                return f.read(max_bytes + 1)
        except OSError as e:
            raise DocumentIOError(str(e)) from e
    finally:
        try:
            pfd.close()
        except Exception:
            _logger.info('the close of a read document reported an error')


def _opened(e: DocumentIOError) -> DocumentIOError:
    """BR-801: the write failed after the open for writing had emptied the document"""
    e.opened = True
    return e


def write_descriptor(pfd, data: bytes) -> None:
    """write `data` through an open ParcelFileDescriptor, then close it cleanly; any failure → DocumentIOError (and the
    provider is told the write failed, so it keeps nothing half written)"""
    try:
        with os.fdopen(os.dup(pfd.getFd()), 'wb') as f:
            f.write(data)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError as e:
                if e.errno not in (errno.EINVAL, errno.EROFS, errno.ENOTSUP):  # a pipe or a socket: nothing to sync
                    raise
    except OSError as e:
        try:
            pfd.closeWithError(str(e))
        except Exception:
            pass
        raise _opened(DocumentIOError(str(e))) from e
    try:
        pfd.close()
    except Exception as e:  # the provider refused the file at its close (java.io.IOException)
        raise _opened(DocumentIOError(f'the provider refused the file at its close: {e}')) from e


# Platurum (BR-260 slice 1, track cloud-seam, plan v1 D2 + edits E2, N3-N5 of its check): the router. A place's URI decides who
# serves it — the scheme as urllib.parse.urlparse reads it (lowercased): CLOUD_SCHEME → the cloud of qecloud.get_cloud(),
# looked up at every call; BASE_SCHEMES → the documents of the file places (SAF on Android, plain paths elsewhere), unchanged;
# any other scheme → nobody: a reading or writing call raises DocumentNoAccess (fail closed), release() and thread_done() do
# nothing. qecloud is imported inside the call (it imports this module).

CLOUD_SCHEME = 'drive'
BASE_SCHEMES = ('content', 'file')


class RoutedDocuments(Documents):
    """the documents of the app's places, routed by the URI's scheme (above); the system windows are the base's"""

    def __init__(self, base: Documents):
        self.base = base

    @staticmethod
    def _cloud() -> Documents:
        from . import qecloud
        return qecloud.get_cloud()

    def _target(self, uri) -> Optional[Documents]:
        try:
            scheme = urlparse(uri).scheme if isinstance(uri, str) else ''
        except ValueError:
            scheme = ''
        if scheme == CLOUD_SCHEME:
            return self._cloud()
        if scheme in BASE_SCHEMES:
            return self.base
        return None

    def _served(self, uri) -> Documents:
        target = self._target(uri)
        if target is None:
            raise DocumentNoAccess(f'no documents serve this URI: {uri!r}')
        return target

    def create(self, suggested_name, mime, on_result):
        self.base.create(suggested_name, mime, on_result)

    def open(self, mimes, on_result, *, writable=False):
        self.base.open(mimes, on_result, writable=writable)

    def persist(self, uri, *, write=True):
        self._served(uri).persist(uri, write=write)

    def release(self, uri):
        """never raises (edit E2: the sheet's «remove» calls it after the store changed); the cloud is looked up inside the try
        (cloud-play plan v2 D9, review A F2)"""
        try:
            target = self._target(uri)
            if target is not None:
                target.release(uri)
        except Exception:
            _logger.info('could not release a document')

    def describe(self, uri):
        return self._served(uri).describe(uri)

    def read(self, uri, max_bytes):
        return self._served(uri).read(uri, max_bytes)

    def write_truncate(self, uri, data):
        self._served(uri).write_truncate(uri, data)

    def can_show(self, uri):
        """BR-375: only a document of the base (a place in the cloud has no folder to open)"""
        try:
            return self._target(uri) is self.base and bool(self.base.can_show(uri))
        except Exception:
            return False

    def show(self, uri):
        if self.can_show(uri):
            self.base.show(uri)

    def thread_done(self):
        """the base's first, in its own try: a failing cloud lookup never skips it (cloud-play plan v2 D9, review A F2)"""
        try:
            self.base.thread_done()
        except Exception:
            _logger.info('a documents thread_done failed')
        try:
            self._cloud().thread_done()
        except Exception:
            _logger.info('a documents thread_done failed')


_documents = None  # type: Optional[Documents]       # the base: SAF on Android, plain paths elsewhere
_router = None  # type: Optional[RoutedDocuments]


def get_documents() -> Documents:
    """the documents of this app: the router over the base (SAF on Android, plain paths elsewhere), made on first use, on the
    GUI thread"""
    global _documents, _router
    if _router is None:
        if _documents is None:
            _documents = AndroidDocuments() if platform.is_android() else PlainDocuments()
        _router = RoutedDocuments(_documents)
    return _router


def set_documents(documents: Optional[Documents]) -> None:
    """for the cells and the regtest stand: the BASE the router of get_documents() serves the file places with; None: the next
    get_documents() makes a new base and a new router (a router a live QEChannelBackup holds keeps its base, as before)"""
    global _documents, _router
    _documents = documents
    _router = None
