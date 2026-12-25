"""Platurum (BR-260, track cloud-play, plan v2 D5/D7/D8 + edits V2-E2, V2-E3 of its re-check): the cloud of the build for Google Play —
a qecloud.CloudDocuments over the app's hidden folder in Google Drive.

Threads (the contract of qecloud.py):
- ensure_file(), list_backups(), read(), write_truncate(): on a worker thread only. A call on the Electrum event loop's thread or on the Qt
  application's thread raises DocumentIOError at once and sends nothing. On the worker: a token from Play services (the glue, one silent
  request per call: no token is kept between calls), then each HTTP request as one coroutine on the event loop, waited for at most
  CALL_TIMEOUT (then cancelled); a 401 drops the token and asks again on the worker, ONCE.
- connect(cb): on the GUI thread; its answer reaches cb on the GUI thread. The consent window is opened only for this connect's own
  silent request that asked for it.
- available(), describe(), persist(), release(), forget(), bind(), account_of(), thread_done(): no I/O.

BR-368 (track drive-account, plan v2 D2′/D3′/D4′/D8 + edits E1, E2, B2 of its check): the account.
- connect() opens Android's account chooser first (REQUEST_CODE_ACCOUNT); its answer, read on Android's UI thread, is posted to the GUI
  thread, which starts the silent request FOR THAT ACCOUNT on a worker; a resolution opens the consent window for it. Phases (GUI thread
  only): idle → chooser → silent → (consent) → idle. A connect() in `silent` joins; in `chooser` or `consent` it means the earlier
  window's answer was lost (a window covers the app): the earlier waiters get 'io' and a new chooser opens. An answer outside its own
  phase is dropped. The callback gets the account as a second argument when the code is 'ok'.
- Every document belongs to one account: `_accounts` (file id → account) is filled by bind(), by ensure_file() and list_backups()
  (which name their account), and by learning: after a 2xx answer for a document never bound, the account the token named. A document
  never bound is asked for with no account (Play services' own choice — the places of 1.0.1).
- Fail closed: a token naming an account other than the one asked for (`requested and learned and learned.casefold() !=
  requested.casefold()`) is refused — DocumentNoAccess, no request sent (logged `mismatch`); ensure_file() and list_backups() without an
  account are refused with no call to Java.
- An address is never logged and never put into an exception's text.

BR-722 (track drive-offline, plan v2 D1 + edits E6, E7 of its check): what a failure says of the place's access. Without a connection Play
services answer the silent request with a resolution, as they do when the access was taken away, so their refusal alone proves nothing. A
failure Drive did not answer carries `passing` = True (an attribute of the instance, the class stays); a refusal of Play services also
carries `connected`: the wallet reached its server both before the request and after its answer (a connection that came meanwhile
proves nothing). Without `passing`, an answer to be taken as it is: Drive's
own statuses, a bad answer, two 401 in a row, a token of another account, `denied`, `unavailable`. The channel backup's writer
(qechannelbackup._set_place_error) counts the refusals; every other caller sees the exceptions of before.
BR-728 (track copy-heals, plan v2 D1): `unavailable` (Play services missing, disabled or in need of an update) also carries `heals` =
True: it is told at once, but its cause may pass, so the writer goes on asking.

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
REQUEST_CODE = 24620     # the consent window's activity request (qebiometrics 24553, qesaf 24617/24618/24619)
REQUEST_CODE_ACCOUNT = 24621  # BR-368: Android's account chooser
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


def learned_of(raw) -> str:
    """the account a raw token answer names ('' when it names none)"""
    try:
        return str(raw[2]) if len(raw) > 2 and raw[2] else ''
    except Exception:
        return ''


def mismatch(requested: str, learned: str) -> bool:
    """BR-368 (plan v2 D8 rule (1) + edit E1): a token for an account other than the one asked for"""
    return bool(requested and learned and learned.casefold() != requested.casefold())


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


def _network_connected() -> bool:
    """BR-722 (plan v2 D1): the wallet is connected to its server now (no Network: an app running offline)"""
    from electrum.network import Network
    network = Network.get_instance()
    return network is not None and bool(network.is_connected())


def _final(e: DocumentError) -> DocumentError:
    """BR-722 (check of plan v2, E7): an answer about the document, not a passing failure (_call marks every other one)"""
    e.passing = False
    return e


class _Unauthorized(Exception):
    pass


class PlayCloud(CloudDocuments):
    """the cloud of the Play build; `glue`: the Java side (glue.AndroidGlue, or a stand-in)"""

    present = True

    def __init__(self, glue, *, base_url: str = DRIVE_URL, call_timeout: float = CALL_TIMEOUT,
                 request_timeout: float = REQUEST_TIMEOUT, proxy: Optional[Callable[[], object]] = None,
                 connected: Optional[Callable[[], bool]] = None):
        self._glue = glue
        self._base_url = base_url.rstrip('/')
        self._call_timeout = call_timeout
        self._request_timeout = request_timeout
        self._proxy = proxy or _network_proxy
        self._connected = connected or _network_connected
        self._lock = threading.Lock()
        self._names = {}  # type: Dict[str, str]   # file id -> name, learned by this process
        self._accounts = {}  # type: Dict[str, str]   # BR-368: file id -> the account it belongs to (bound or learned)
        self._waiters = []  # type: List[Callable[..., None]]
        self._phase = 'idle'  # GUI thread only: 'idle' | 'chooser' | 'silent' | 'consent'
        self._account = ''    # GUI thread only: the account chosen in this connect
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

    def bind(self, uri, account):
        if not account:
            return
        try:
            file_id = cloud_id(uri)
        except DocumentError:
            return
        with self._lock:
            self._accounts[file_id] = str(account)

    def account_of(self, uri):
        try:
            file_id = cloud_id(uri)
        except DocumentError:
            return ''
        with self._lock:
            return self._accounts.get(file_id, '')

    def thread_done(self):
        try:
            self._glue.thread_done()
        except Exception:
            _logger.info('cloud: thread_done failed')

    # --- connect (GUI thread) ---

    def connect(self, on_result):
        if self._bridge is None:
            from ..qesaf import _ResultBridge
            self._bridge = _ResultBridge()  # made on the GUI thread
        if self._phase == 'silent':
            self._waiters.append(on_result)  # a second tap while the silent request runs: one request, both answered
            return
        if self._phase in ('chooser', 'consent'):  # the window's answer was lost: its waiters are told, a new chooser opens
            _logger.info(f'cloud: connect: a new chooser over a lost {self._phase} answer')
            stale, self._waiters = self._waiters, []
            self._answer(stale, 'io', '')
        self._waiters.append(on_result)
        self._phase = 'chooser'
        self._account = ''
        try:
            self._glue.bind_activity_result(self._on_activity_result)
            started = bool(self._glue.choose_account(REQUEST_CODE_ACCOUNT))
        except Exception as e:
            _logger.info(f'cloud: connect: the account chooser failed: {type(e).__name__}')
            started = False
        if not started:
            self._finish('io')

    def _on_activity_result(self, request_code, result_code, intent):  # Android's UI thread: read the answer, post it
        if request_code == REQUEST_CODE_ACCOUNT:
            read = self._glue.account_from_intent
        elif request_code == REQUEST_CODE:
            read = self._glue.token_from_intent
        else:
            return  # another window's result
        try:
            raw = [str(x) for x in read(result_code, intent)]
        except Exception as e:
            _logger.info(f'cloud: connect: the window answer failed: {type(e).__name__}')
            raw = ['exception', type(e).__name__]
        self._bridge.result.emit(self._on_window_answer, (int(request_code), raw))

    def _on_window_answer(self, answer) -> None:  # GUI thread
        request_code, raw = answer
        if request_code == REQUEST_CODE_ACCOUNT:
            if self._phase != 'chooser':
                _logger.info(f'cloud: connect: dropped {request_code}')
                return
            tag = raw[0] if raw else ''
            _logger.info(f'cloud: connect: chooser answer {tag}')
            if tag == 'account' and len(raw) > 1 and raw[1]:
                self._account = raw[1]
                self._phase = 'silent'
                account = self._account
                threading.Thread(target=self._connect_silent, args=(account,), name='cloud-connect', daemon=True).start()
                return
            self._finish('refused' if tag == 'cancel' else 'io')
            return
        if self._phase != 'consent':
            _logger.info(f'cloud: connect: dropped {request_code}')
            return
        kind, _value = kind_of(raw)
        if kind == 'token' and mismatch(self._account, learned_of(raw)):
            _logger.info('cloud: connect: window answer mismatch')
            self._finish('refused')
            return
        _logger.info(f'cloud: connect: window answer {kind}')
        self._finish({'token': 'ok', 'refused': 'refused', 'consent': 'refused', 'resolution': 'refused'}.get(kind, 'io'))

    def _connect_silent(self, account: str):  # a worker
        raw = None
        try:
            try:
                raw = self._glue.silent_token(True, account)
                kind, value = kind_of(raw)
            except Exception as e:
                _logger.info(f'cloud: connect: the silent request failed: {type(e).__name__}')
                kind, value = 'io', ''
        finally:
            self.thread_done()
        if kind == 'token' and mismatch(account, learned_of(raw)):
            _logger.info('cloud: connect: silent answer mismatch')
            self._post('refused')
            return
        _logger.info(f'cloud: connect: silent answer {kind}')
        if kind == 'resolution':
            self._bridge.result.emit(self._start_window, value)
            return
        self._post({'token': 'ok', 'unavailable': 'unavailable'}.get(kind, 'io'))

    def _start_window(self, intent_id):  # GUI thread
        if self._phase != 'silent':
            return
        self._phase = 'consent'
        try:
            self._glue.bind_activity_result(self._on_activity_result)
            started = bool(self._glue.start_consent(REQUEST_CODE, intent_id))
        except Exception as e:
            _logger.info(f'cloud: connect: the consent window failed: {type(e).__name__}')
            started = False
        if not started:
            self._finish('io')

    def _post(self, code: str) -> None:
        self._bridge.result.emit(self._finish, code)

    def _finish(self, code: str) -> None:  # GUI thread
        waiters, self._waiters = self._waiters, []
        account = self._account if code == 'ok' else ''
        self._phase = 'idle'
        self._account = ''
        self._answer(waiters, code, account)

    @staticmethod
    def _answer(waiters, code: str, account: str) -> None:
        for cb in waiters:
            try:
                if account:
                    cb(code, account)
                else:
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

    def _token(self, account: str = '') -> Tuple[str, str]:
        """(token, the account the answer named) for `account` ('' — none named)"""
        connected = self._is_connected()
        try:
            raw = self._glue.silent_token(False, account)
        except Exception as e:
            raise DocumentIOError(f'the token request failed: {type(e).__name__}') from e
        kind, value = kind_of(raw)
        if kind == 'token':
            learned = learned_of(raw)
            if mismatch(account, learned):
                _logger.info('cloud: no token: mismatch')
                raise _final(DocumentNoAccess('no access: the token is of another account'))
            return value, learned
        if kind in ('resolution', 'consent'):  # BR-722: a taken access or no connection — the writer decides by counting
            refusal = DocumentNoAccess(f'no access: {kind}')
            refusal.connected = connected and self._is_connected()  # before the request and after its answer
            _logger.info(f'cloud: no token: {kind}, {"connected" if refusal.connected else "not connected"}')
            raise refusal
        _logger.info(f'cloud: no token: {kind}')
        if kind in ('denied', 'unavailable'):
            answer = _final(DocumentNoAccess(f'no access: {kind}'))
            answer.heals = kind == 'unavailable'  # BR-728: Play services may be updated or enabled; `denied` is for good
            raise answer
        raise DocumentIOError(f'no token: {kind}')

    def _is_connected(self) -> bool:
        try:
            return bool(self._connected())
        except Exception as e:
            _logger.info(f'cloud: the connection could not be read: {type(e).__name__}')
            return False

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
            raise _final(DocumentGone(what))
        if status == 403:
            reasons = drive.error_reasons(reply.body)
            if reasons is None:
                _logger.info(f'cloud: {what}, not a Drive error')
                raise _final(DocumentIOError(f'{what}: not a Drive error'))
            _logger.info(f'cloud: {what}, reasons {",".join(reasons)}')
            if reasons and all(r in drive.TEMPORARY_403 for r in reasons):
                raise _final(DocumentIOError(f'{what}: {",".join(reasons)}'))
            raise _final(DocumentNoAccess(f'{what}: {",".join(reasons)}'))
        _logger.info(f'cloud: {what}')
        raise _final(DocumentIOError(what))

    def _call(self, op, *, account: str = '', uri: Optional[str] = None):
        """_call_op, its failure marked (BR-722): `passing` unless _final() said otherwise"""
        try:
            return self._call_op(op, account=account, uri=uri)
        except DocumentError as e:
            e.passing = getattr(e, 'passing', True)
            raise

    def _call_op(self, op, *, account: str = '', uri: Optional[str] = None):
        """op(loop, token) on this worker: the token for `account`, the op, and on a 401 one more try with a fresh token; every
        failure as one of the three. BR-368 (plan v2 D4′): `uri` of a document never bound (account '') learns the account the
        token named — only after the op answered 2xx"""
        try:
            loop = self._guard()
            token, learned = self._token(account)
            try:
                result = op(loop, token)
            except _Unauthorized:
                _logger.info('cloud: 401, asking for a fresh token')
            else:
                self._learn(uri, account, learned)
                return result
            try:
                self._glue.clear_token(token)
            except Exception as e:
                _logger.info(f'cloud: clearing the token failed: {type(e).__name__}')
            token, learned = self._token(account)
            try:
                result = op(loop, token)
            except _Unauthorized:
                raise _final(DocumentNoAccess('401 with a fresh token'))
            self._learn(uri, account, learned)
            return result
        except DocumentError:
            raise
        except drive.BadAnswer as e:
            raise _final(DocumentIOError(f'a bad answer: {e}')) from e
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

    def _learn(self, uri: Optional[str], account: str, learned: str) -> None:
        if uri is not None and not account and learned:
            self.bind(uri, learned)

    def _learn_names(self, files: Sequence[Dict[str, str]], account: str) -> None:
        with self._lock:
            for f in files:
                self._names[f['id']] = f['name']
                self._accounts[f['id']] = account

    @staticmethod
    def _named(account: str) -> str:
        """BR-368 (plan v2 D8 rule (2)): the folder of an account the person chose — never Play services' own choice"""
        if not account:
            raise DocumentNoAccess('no account named')
        return str(account)

    def ensure_file(self, name, account=''):
        account = self._named(account)

        def op(loop, token):
            found = [f for f in self._list(loop, token, name) if f['name'] == name]
            if found:
                chosen = drive.oldest(found)  # a failed find raised above: never a create after it
            else:
                chosen = drive.parse_created(self._send(loop, drive.create_request(name), token).body)
                chosen['name'] = chosen['name'] or name
            self._learn_names([chosen], account)
            return cloud_uri(chosen['id'])
        return self._call(op, account=account)

    def list_backups(self, account=''):
        account = self._named(account)

        def op(loop, token):
            files = self._list(loop, token, None)
            self._learn_names(files, account)
            return sorted(((cloud_uri(f['id']), f['name']) for f in files), key=lambda x: (x[1], x[0]))
        return self._call(op, account=account)

    def read(self, uri, max_bytes):
        file_id = cloud_id(uri)

        def op(loop, token):
            return self._send(loop, drive.read_request(file_id, max_bytes), token).body[:max_bytes + 1]
        return self._call(op, account=self.account_of(uri), uri=uri)

    def write_truncate(self, uri, data):
        file_id = cloud_id(uri)

        def op(loop, token):
            self._send(loop, drive.write_request(file_id, bytes(data)), token)
        self._call(op, account=self.account_of(uri), uri=uri)
