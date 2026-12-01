"""Platurum (BR-260, track cloud-play, plan v2 D5/D7/D8 + edits V2-E2, V2-E3 of its re-check): the cloud of the build for Google Play —
a qecloud.CloudDocuments over the app's hidden folder in Google Drive.

Threads (the contract of qecloud.py):
- ensure_file(), list_backups(), read(), write_truncate(): on a worker thread only. A call on the Electrum event loop's thread or on the Qt
  application's thread raises DocumentIOError at once and sends nothing. On the worker: a token from Play services (the glue, one silent
  request per call: no token is kept between calls), then each HTTP request as one coroutine on the event loop, waited for at most
  CALL_TIMEOUT (then cancelled); a 401 drops the token and asks again on the worker, ONCE.
- connect(cb): on the GUI thread; its answer reaches cb on the GUI thread. The consent window is opened only for this connect's own
  silent request that asked for it.
- available(), describe(), persist(), release(), forget(), thread_done(): no I/O.

Every failure reaches the caller as one of qesaf's three exceptions (table D7 of the plan); no other exception leaves a public method.
Nothing is logged of a token, a header or a request.
"""
import asyncio
import concurrent.futures
import threading
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import aiohttp

from electrum.logging import get_logger
from electrum.util import get_asyncio_loop

from ..qecloud import CloudDocuments, cloud_id, cloud_uri
from ..qesaf import DocumentError, DocumentGone, DocumentInfo, DocumentIOError, DocumentNoAccess
from . import drive

_logger = get_logger(__name__)

DRIVE_URL = 'https://www.googleapis.com'
REQUEST_CODE = 24620     # the consent window's activity request (qebiometrics 24553, qesaf 24617/24618)
REQUEST_TIMEOUT = 30     # s, aiohttp's total per request
CALL_TIMEOUT = 45        # s, the worker's wait for one request (> REQUEST_TIMEOUT: aiohttp's fires first)
MAX_PAGES = 50           # listing pages before the listing is given up as an error

# the raw answers of the glue (plan v2 D8): [tag, value]
CONSENT_STATUSES = frozenset({4, 5, 6})   # SIGN_IN_REQUIRED, INVALID_ACCOUNT, RESOLUTION_REQUIRED
DENIED_STATUSES = frozenset({10})         # DEVELOPER_ERROR (no OAuth client matches the package and its signature)
TEMPORARY_AVAILABILITY = frozenset({18})  # SERVICE_UPDATING


def availability_kind(code) -> str:
    """'ok' (Play services usable), 'io' (temporary) or 'unavailable'"""
    try:
        code = int(code)
    except (TypeError, ValueError):
        return 'unavailable'
    if code == 0:
        return 'ok'
    return 'io' if code in TEMPORARY_AVAILABILITY else 'unavailable'


def kind_of(raw) -> Tuple[str, str]:
    """(kind, value) of a raw glue answer: kind is 'token', 'resolution' (a consent window can be opened; value: its id), 'consent' (access
    not given, no window), 'denied', 'unavailable', 'refused' (the window was closed) or 'io'"""
    try:
        tag, value = str(raw[0]), str(raw[1])
    except Exception:
        return 'io', ''
    if tag == 'token':
        return ('token', value) if value else ('io', '')
    if tag == 'resolution':
        return 'resolution', value
    if tag == 'cancel':
        return 'refused', ''
    if tag == 'availability':
        kind = availability_kind(value)
        return ('io', '') if kind == 'ok' else (kind, '')
    if tag == 'status':
        try:
            status = int(value)
        except ValueError:
            return 'io', ''
        if status in CONSENT_STATUSES:
            return 'consent', ''
        if status in DENIED_STATUSES:
            return 'denied', ''
        return 'io', ''
    return 'io', ''


def _on_app_thread() -> bool:
    """the Qt application's thread (False in a process without a QCoreApplication)"""
    try:
        from PyQt6.QtCore import QCoreApplication, QThread
    except Exception:
        return False
    if QCoreApplication.instance() is None:
        return False
    try:
        return bool(QThread.isMainThread())  # Qt 6.8 and later (the app's Qt: 6.10.2, contrib/android/p4a_recipes/qt6)
    except AttributeError:
        return threading.current_thread() is threading.main_thread()


def _network_proxy():
    from electrum.network import Network
    network = Network.get_instance()
    if network is None:
        raise DocumentIOError('no network')
    return network.proxy


class _Unauthorized(Exception):
    pass


class PlayCloud(CloudDocuments):
    """the cloud of the Play build; `glue`: the Java side (glue.AndroidGlue, or a stand-in)"""

    present = True

    def __init__(self, glue, *, base_url: str = DRIVE_URL, call_timeout: float = CALL_TIMEOUT,
                 request_timeout: float = REQUEST_TIMEOUT, proxy: Optional[Callable[[], object]] = None):
        self._glue = glue
        self._base_url = base_url.rstrip('/')
        self._call_timeout = call_timeout
        self._request_timeout = request_timeout
        self._proxy = proxy or _network_proxy
        self._lock = threading.Lock()
        self._names = {}  # type: Dict[str, str]   # file id -> name, learned by this process
        self._waiters = []  # type: List[Callable[[str], None]]
        self._connecting = False
        self._bridge = None

    # --- no I/O ---

    def available(self):
        try:
            return availability_kind(self._glue.availability()) == 'ok'
        except Exception:
            return False

    def describe(self, uri):
        file_id = cloud_id(uri)
        with self._lock:
            name = self._names.get(file_id)
        if name is None:
            raise DocumentIOError('the name of this cloud document is not known yet')
        return DocumentInfo(name=name, provider='', local=False)

    def persist(self, uri, *, write=True):
        pass

    def release(self, uri):
        pass

    def forget(self):
        with self._lock:
            self._names.clear()

    def thread_done(self):
        try:
            self._glue.thread_done()
        except Exception:
            _logger.info('cloud: thread_done failed')

    # --- connect (GUI thread) ---

    def connect(self, on_result):
        self._waiters.append(on_result)
        if self._connecting:
            return
        self._connecting = True
        if self._bridge is None:
            from ..qesaf import _ResultBridge
            self._bridge = _ResultBridge()  # made on the GUI thread
        threading.Thread(target=self._connect_silent, name='cloud-connect', daemon=True).start()

    def _connect_silent(self):
        try:
            try:
                kind, value = kind_of(self._glue.silent_token(True))
            except Exception as e:
                _logger.info(f'cloud: connect: the silent request failed: {type(e).__name__}')
                kind, value = 'io', ''
        finally:
            self.thread_done()
        _logger.info(f'cloud: connect: silent answer {kind}')
        if kind == 'resolution':
            self._bridge.result.emit(self._start_window, value)
            return
        self._post({'token': 'ok', 'unavailable': 'unavailable'}.get(kind, 'io'))

    def _start_window(self, intent_id):  # GUI thread
        try:
            self._glue.bind_activity_result(self._on_activity_result)
            started = bool(self._glue.start_consent(REQUEST_CODE, intent_id))
        except Exception as e:
            _logger.info(f'cloud: connect: the consent window failed: {type(e).__name__}')
            started = False
        if not started:
            self._finish('io')

    def _on_activity_result(self, request_code, result_code, intent):  # Android's UI thread
        if request_code != REQUEST_CODE:
            return  # another window's result
        try:
            kind, _value = kind_of(self._glue.token_from_intent(result_code, intent))
        except Exception as e:
            _logger.info(f'cloud: connect: the window answer failed: {type(e).__name__}')
            kind = 'io'
        _logger.info(f'cloud: connect: window answer {kind}')
        self._post({'token': 'ok', 'refused': 'refused', 'consent': 'refused', 'resolution': 'refused'}.get(kind, 'io'))

    def _post(self, code: str) -> None:
        self._bridge.result.emit(self._finish, code)

    def _finish(self, code: str) -> None:  # GUI thread
        waiters, self._waiters = self._waiters, []
        self._connecting = False
        for cb in waiters:
            try:
                cb(code)
            except Exception:
                _logger.exception('cloud: a connect callback')

    # --- I/O (worker threads) ---

    def _guard(self) -> asyncio.AbstractEventLoop:
        try:
            loop = get_asyncio_loop()
        except Exception as e:
            raise DocumentIOError('no event loop') from e
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            raise DocumentIOError('a cloud call on the event loop thread')
        if _on_app_thread():
            raise DocumentIOError('a cloud call on the GUI thread')
        return loop

    def _token(self) -> str:
        try:
            raw = self._glue.silent_token(False)
        except Exception as e:
            raise DocumentIOError(f'the token request failed: {type(e).__name__}') from e
        kind, value = kind_of(raw)
        if kind == 'token':
            return value
        _logger.info(f'cloud: no token: {kind}')
        if kind in ('resolution', 'consent', 'denied', 'unavailable'):
            raise DocumentNoAccess(f'no access: {kind}')
        raise DocumentIOError(f'no token: {kind}')

    def _send(self, loop, request: drive.Request, token: str) -> drive.Reply:
        proxy = self._proxy()
        coro = drive.send(self._base_url, request, token, proxy=proxy,
                          timeout=aiohttp.ClientTimeout(total=self._request_timeout))
        fut = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            reply = fut.result(self._call_timeout)
        except concurrent.futures.TimeoutError as e:
            fut.cancel()
            raise DocumentIOError('the request did not end in time') from e
        except concurrent.futures.CancelledError as e:
            raise DocumentIOError('the request was cancelled') from e
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            raise DocumentIOError(f'the request failed: {type(e).__name__}') from e
        self._check(reply, request)
        return reply

    @staticmethod
    def _check(reply: drive.Reply, request: drive.Request) -> None:
        status = reply.status
        if 200 <= status < 300:
            return
        what = f'{request.method} {status}'
        if status == 401:
            raise _Unauthorized()
        if status == 404:
            raise DocumentGone(what)
        if status == 403:
            reasons = drive.error_reasons(reply.body)
            if reasons is None:
                _logger.info(f'cloud: {what}, not a Drive error')
                raise DocumentIOError(f'{what}: not a Drive error')
            _logger.info(f'cloud: {what}, reasons {",".join(reasons)}')
            if reasons and all(r in drive.TEMPORARY_403 for r in reasons):
                raise DocumentIOError(f'{what}: {",".join(reasons)}')
            raise DocumentNoAccess(f'{what}: {",".join(reasons)}')
        _logger.info(f'cloud: {what}')
        raise DocumentIOError(what)

    def _call(self, op):
        """op(loop, token) on this worker: the token, the op, and on a 401 one more try with a fresh token; every failure as one of
        the three"""
        try:
            loop = self._guard()
            token = self._token()
            try:
                return op(loop, token)
            except _Unauthorized:
                _logger.info('cloud: 401, asking for a fresh token')
            try:
                self._glue.clear_token(token)
            except Exception as e:
                _logger.info(f'cloud: clearing the token failed: {type(e).__name__}')
            token = self._token()
            try:
                return op(loop, token)
            except _Unauthorized:
                raise DocumentNoAccess('401 with a fresh token')
        except DocumentError:
            raise
        except drive.BadAnswer as e:
            raise DocumentIOError(f'a bad answer: {e}') from e
        except Exception as e:
            _logger.info(f'cloud: unexpected {type(e).__name__}')
            raise DocumentIOError(f'unexpected {type(e).__name__}') from e

    def _list(self, loop, token, name: Optional[str]) -> List[Dict[str, str]]:
        files, page_token = [], None
        for _ in range(MAX_PAGES):
            reply = self._send(loop, drive.list_request(name, page_token), token)
            page, page_token = drive.parse_page(reply.body)
            files += page
            if page_token is None:
                return files
        raise DocumentIOError('too many listing pages')

    def _learn(self, files: Sequence[Dict[str, str]]) -> None:
        with self._lock:
            for f in files:
                self._names[f['id']] = f['name']

    def ensure_file(self, name):
        def op(loop, token):
            found = [f for f in self._list(loop, token, name) if f['name'] == name]
            if found:
                chosen = drive.oldest(found)  # a failed find raised above: never a create after it
            else:
                chosen = drive.parse_created(self._send(loop, drive.create_request(name), token).body)
                chosen['name'] = chosen['name'] or name
            self._learn([chosen])
            return cloud_uri(chosen['id'])
        return self._call(op)

    def list_backups(self):
        def op(loop, token):
            files = self._list(loop, token, None)
            self._learn(files)
            return sorted(((cloud_uri(f['id']), f['name']) for f in files), key=lambda x: (x[1], x[0]))
        return self._call(op)

    def read(self, uri, max_bytes):
        file_id = cloud_id(uri)

        def op(loop, token):
            return self._send(loop, drive.read_request(file_id, max_bytes), token).body[:max_bytes + 1]
        return self._call(op)

    def write_truncate(self, uri, data):
        file_id = cloud_id(uri)

        def op(loop, token):
            self._send(loop, drive.write_request(file_id, bytes(data)), token)
        self._call(op)
