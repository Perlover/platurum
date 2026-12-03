"""Platurum, track cloud-play (BR-260 slice 2b), plan v2 + edits V2-E1..V2-E3 of its re-check: the cloud of the build for Google Play
(electrum/gui/qml/play/) — the Drive REST client, its error map, the token's threads, the consent window's state machine, the install
at app start, and the router's F2.

Behaviour, real objects: PlayCloud, the router of qesaf.get_documents(), QEChannelBackup's writer and the restore reader, Electrum's
make_aiohttp_session. Stand-ins only for what the phone or Google provides: a fake Drive (stdlib HTTP server on 127.0.0.1, its files in
memory, every request recorded), a fake glue (the Java side's raw answers, every call recorded with its thread), a fake SOCKS5 proxy on
127.0.0.1, a fake `jnius` module (autoclass/detach recorded with their threads). Expected values are typed from plan v2 (D6 requests,
D7 error map, D8 status table, request code) — never read from the product's constants. Waits are hang guards; the assertions read the
recorded requests, calls, stores and results.

- C1 the requests (find, create, overwrite, read, list with pages, a name with a quote).
- C2 two files of one name: the oldest, no create.
- C3 the error map (D7) for every public I/O method; C3b a 403 that also carries Google's ErrorInfo in `details` is judged by its
  `errors[]` reasons alone (fix round 1: review A's F-A, review B's B-F1 and its probes P1).
- C4 a 401: the token dropped and asked again on the worker, one retry; never in the log.
- C5 the token's raw answers (D8) row by row; available().
- C6 limits and guards: max_bytes + 1, aiohttp's timeout, a closed port, no Network, the event loop's thread, the GUI thread; C6b the
  worker's CALL_TIMEOUT with the loop held busy cancels the request.
- C7 the person's proxy: a SOCKS5 proxy with remote DNS carries the request; C7b a proxy that refuses the connection is a temporary
  error and nothing reaches Drive (review B's probe P2).
- C8 connect: codes, the consent window only for its own request (V2-E3), the answer on the GUI thread, one silent request for two taps.
- C9 describe / forget / release do no I/O; no token kept between calls (E11).
- C10 the writer over the router: a drive place written; 404 / 403 / 503 read as gone / no_access / io; C10b a rate-limit 403 with
  Google's ErrorInfo reads io — the writer's temporary error, retried — not no_access (review B's probe P1b).
- C11 the router's F2 (review B's two probes of cloud-seam, now cells).
- C12 the install: only in a real Play runtime (Android, jnius, both classes) — through the real loader; C12b the loader's silence
  (plan v2 D2): an extension whose import raises and one whose install raises are logged, never raised, and the next one is still
  installed (review B's B-F2, its probe P3).
- C13 a copy of electrum/: play/ as .pyc only is found; play/ deleted → NoCloud, nothing raised.
- C14 zero calls: a file place's round, its re-read: no request, no glue method, no activity listener.
- C15 the classes looked up once on the main thread; a worker's call looks up nothing (fake jnius, the real AndroidGlue).
- C16 detach: a thread that called the glue is detached once; a thread that did not, and the main thread, never (V2-E2).
- C17 the real ElectrumGui.__init__ with ANDROID_DATA set, no jnius → NoCloud (the hook ran).
- C18 a failed search never creates a file.
- C19 a listing that never ends stops at plan v2 D6's page bound with DocumentIOError, and creates nothing (review B's B-F4, its
  probe P4).
"""
import asyncio
import http.server
import json
import logging
import os
import re
import select
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.parse
from collections import namedtuple
from unittest import mock

from PyQt6.QtCore import QCoreApplication, QLocale

from electrum import util
from electrum.network import ProxySettings
from electrum.gui import qml as qml_gui
from electrum.gui.qml import qesaf, qecloud
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml.qechannelbackup import QEChannelBackup, update_store, PlaceResult
from electrum.gui.qml import play as play_pkg
from electrum.gui.qml.play import cloud as play_cloud
from electrum.gui.qml.play.cloud import PlayCloud
from electrum.gui.qml.play.glue import AndroidGlue

from .qt_util import create_qcoreapplication, delete_qobject
from .test_qml_channel_backup_writer import _Case as _WriterCase
from .test_qml_channel_backup_restore import _Case as _RestoreCase
from .test_qml_privacy_send import _Labels, _android

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# typed from plan v2
REQUEST_CODE = 24620
REQUEST_CODE_ACCOUNT = 24621  # BR-368 (track drive-account, plan v2 D1): Android's account chooser — typed here, not imported
ACCT = 'bob@example.com'      # the account the stand-in chooser answers (an invented address)
JAVA_CLASSES = ['org.electrum.cloud.DriveAuth', 'org.kivy.android.PythonActivity']
LIST_FIELDS = 'nextPageToken,files(id,name,createdTime)'
FOLDER_Q = "'appDataFolder' in parents and trashed = false"

Req = namedtuple('Req', 'method path query auth ctype body')


# --- the fake Drive -------------------------------------------------------------------------------------------------

def _drive_error(code, *reasons):
    err = {'code': code, 'message': 'x'}
    if reasons:
        err['errors'] = [{'domain': 'usageLimits', 'reason': r, 'message': 'x'} for r in reasons]
    return json.dumps({'error': err}).encode()


def _drive_error_info(code, *reasons, info):
    """a Drive error that ALSO carries Google's ErrorInfo in `details` (Google's error model, AIP-193: its reason is UPPER_SNAKE),
    typed from that model, not recorded from Drive (H1: the owner's phone decides whether Drive sends it)"""
    return json.dumps({'error': {
        'code': code, 'message': 'x', 'status': 'PERMISSION_DENIED',
        'errors': [{'domain': 'usageLimits', 'reason': r, 'message': 'x'} for r in reasons],
        'details': [{'@type': 'type.googleapis.com/google.rpc.ErrorInfo', 'reason': info, 'domain': 'googleapis.com',
                     'metadata': {'service': 'drive.googleapis.com'}}]}}).encode()


class FakeDrive:
    """Drive's appDataFolder in memory on 127.0.0.1. `inject(req)` → None (serve) or (status, body[, delay]); `listing_order`
    'insertion' or 'reversed'; `page_size` overrides the request's pageSize"""

    def __init__(self):
        self.files = {}   # id -> {'name', 'data', 'created'}
        self.order = []
        self.log = []
        self.inject = None
        self.page_size = None
        self.listing_order = 'insertion'
        self._n = 0
        self.lock = threading.Lock()
        drive = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *a):
                pass

            def _any(self):
                drive.handle(self)
            do_GET = do_POST = do_PATCH = _any

        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.httpd.server_address[1]}'
        self.thread = threading.Thread(target=self.httpd.serve_forever, name='fake-drive', daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def put(self, name, data=b'', created=None):
        with self.lock:
            self._n += 1
            file_id = f'f{self._n}'
            self.files[file_id] = {'name': name, 'data': data,
                                   'created': created or f'2026-12-01T10:{self._n:02d}:00.000Z'}
            self.order.append(file_id)
        return file_id

    def requests(self, method=None):
        with self.lock:
            return [r for r in self.log if method is None or r.method == method]

    def handle(self, h):
        length = int(h.headers.get('Content-Length') or 0)
        body = h.rfile.read(length) if length else b''
        url = urllib.parse.urlsplit(h.path)
        query = urllib.parse.parse_qs(url.query, keep_blank_values=True)
        req = Req(h.command, url.path, {k: v[0] for k, v in query.items()}, h.headers.get('Authorization'),
                  h.headers.get('Content-Type'), body)
        with self.lock:
            self.log.append(req)
        answer = self.inject(req) if self.inject else None
        if answer is None:
            answer = self.serve(req)
        status, out = answer[0], answer[1]
        if len(answer) > 2 and answer[2]:
            time.sleep(answer[2])
        try:
            h.send_response(status)
            h.send_header('Content-Type', 'application/json')
            h.send_header('Content-Length', str(len(out)))
            h.end_headers()
            h.wfile.write(out)
        except OSError:
            pass

    def serve(self, req):
        with self.lock:
            m = re.fullmatch(r'/drive/v3/files/([^/]+)', req.path)
            if req.method == 'GET' and m:
                f = self.files.get(m.group(1))
                return (404, _drive_error(404, 'notFound')) if f is None else (200, f['data'])
            if req.method == 'GET' and req.path == '/drive/v3/files':
                q = req.query.get('q', '')
                nm = re.match(r"name = '((?:[^'\\]|\\.)*)' and ", q)
                name = re.sub(r'\\(.)', r'\1', nm.group(1)) if nm else None
                ids = [i for i in self.order if name is None or self.files[i]['name'] == name]
                if self.listing_order == 'reversed':
                    ids = ids[::-1]
                size = self.page_size or int(req.query.get('pageSize', '100'))
                start = int(req.query.get('pageToken') or 0)
                page = ids[start:start + size]
                out = {'files': [{'id': i, 'name': self.files[i]['name'], 'createdTime': self.files[i]['created']}
                                 for i in page]}
                if start + size < len(ids):
                    out['nextPageToken'] = str(start + size)
                return 200, json.dumps(out).encode()
            if req.method == 'POST' and req.path == '/upload/drive/v3/files':
                meta = json.loads(re.search(rb'\r\n\r\n(\{.*?\})\r\n--', req.body, re.S).group(1))
                self._n += 1
                file_id = f'f{self._n}'
                self.files[file_id] = {'name': meta['name'], 'data': b'', 'created': f'2026-12-01T11:{self._n:02d}:00.000Z'}
                self.order.append(file_id)
                return 200, json.dumps({'id': file_id, 'name': meta['name'],
                                        'createdTime': self.files[file_id]['created']}).encode()
            m = re.fullmatch(r'/upload/drive/v3/files/([^/]+)', req.path)
            if req.method == 'PATCH' and m:
                f = self.files.get(m.group(1))
                if f is None:
                    return 404, _drive_error(404, 'notFound')
                f['data'] = req.body
                return 200, json.dumps({'id': m.group(1)}).encode()
        return 400, _drive_error(400, 'badRequest')


# --- the fake glue --------------------------------------------------------------------------------------------------

JAVA_METHODS = ('availability', 'silent_token', 'clear_token', 'start_consent', 'token_from_intent', 'bind_activity_result',
                'choose_account', 'account_from_intent')


class FakeGlue:
    """the Java side's raw answers. silent_token: the next item of `silent` (an exception instance is raised; a callable is
    called), else ['token', current]; clear_token moves `current` on (tok-1 → tok-2 …), as Play services forgets a token.
    BR-368 (track drive-account, plan v2 + check A1): silent_token's account is logged only when it is not empty (the cells before
    the track keep their exact logs); choose_account answers `choose_ok`, account_from_intent `chooser_answer`"""

    def __init__(self):
        self.n = 1
        self.silent = []
        self.avail = 0
        self.start_ok = True
        self.intent_answer = ['token', 'tok-w']
        self.choose_ok = True
        self.chooser_answer = ['account', 'bob@example.com']
        self.callback = None
        self.log = []
        self.lock = threading.Lock()

    @property
    def current(self):
        return f'tok-{self.n}'

    def _rec(self, *call):
        with self.lock:
            self.log.append(call + (threading.current_thread().name,))

    def java_calls(self):
        with self.lock:
            return [c for c in self.log if c[0] in JAVA_METHODS]

    def availability(self):
        self._rec('availability')
        if isinstance(self.avail, BaseException):
            raise self.avail
        return self.avail

    def silent_token(self, keep, account=''):
        self._rec('silent_token', keep, *((account,) if account else ()))
        if self.silent:
            item = self.silent.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item() if callable(item) else item
        return ['token', self.current]

    def clear_token(self, token):
        self._rec('clear_token', token)
        if token == self.current:
            self.n += 1

    def start_consent(self, code, intent_id):
        self._rec('start_consent', code, intent_id)
        return self.start_ok

    def choose_account(self, code):
        self._rec('choose_account', code)
        return self.choose_ok

    def account_from_intent(self, result_code, intent):
        self._rec('account_from_intent', result_code)
        return self.chooser_answer

    def token_from_intent(self, result_code, intent):
        self._rec('token_from_intent', result_code)
        return self.intent_answer

    def bind_activity_result(self, cb):
        self._rec('bind_activity_result')
        self.callback = cb

    def thread_done(self):
        self._rec('thread_done')


# --- helpers --------------------------------------------------------------------------------------------------------

def run_in_thread(fn, name='worker', timeout=30):
    """fn() on a new thread named `name`: ('ok', value) or ('err', exception class name); `timeout` is a hang guard"""
    box = {}

    def target():
        try:
            box['r'] = ('ok', fn())
        except Exception as e:
            box['r'] = ('err', type(e).__name__)
    t = threading.Thread(target=target, name=name, daemon=True)
    t.start()
    t.join(timeout)
    assert not t.is_alive(), 'hang guard'
    return box['r']


class _LoopThread:
    """Electrum's event loop on its own thread (as in the app); the test's thread is the Qt application's thread"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def setUp(self):
        super().setUp()
        self.assertIsNone(util._asyncio_event_loop)
        self.loop = asyncio.new_event_loop()
        self.loop_thread = threading.Thread(target=self.loop.run_forever, name='event-loop', daemon=True)
        self.loop_thread.start()
        util._asyncio_event_loop = self.loop
        self.addCleanup(self._stop_loop)
        self.drive = FakeDrive()
        self.addCleanup(self.drive.close)
        self.glue = FakeGlue()
        self.addCleanup(qecloud.set_cloud, None)

    def _stop_loop(self):
        util._asyncio_event_loop = None
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.loop_thread.join(10)
        self.loop.close()

    def cloud(self, **kw):
        kw.setdefault('base_url', self.drive.url)
        kw.setdefault('proxy', lambda: ProxySettings())  # a Network whose proxy is off (N3)
        kw.setdefault('call_timeout', 10)
        kw.setdefault('request_timeout', 5)
        return PlayCloud(self.glue, **kw)

    def pump(self, cond, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return False


class TestRequests(_LoopThread, unittest.TestCase):
    maxDiff = None

    def test_c1_the_requests(self):
        c = self.cloud()
        self.assertEqual(('ok', 'drive:f1'), run_in_thread(lambda: c.ensure_file('backup.txt', ACCT)))
        self.assertEqual(('ok', None), run_in_thread(lambda: c.write_truncate('drive:f1', b'abc')))
        self.assertEqual(('ok', b'abc'), run_in_thread(lambda: c.read('drive:f1', 100)))
        find, create, patch, get = self.drive.requests()
        self.assertEqual(('GET', '/drive/v3/files', {'spaces': 'appDataFolder', 'fields': LIST_FIELDS, 'pageSize': '100',
                                                      'q': "name = 'backup.txt' and " + FOLDER_Q}, 'Bearer tok-1'),
                         (find.method, find.path, find.query, find.auth))
        meta = json.loads(re.search(rb'\r\n\r\n(\{.*?\})\r\n--', create.body, re.S).group(1))
        self.assertEqual(('POST', '/upload/drive/v3/files', {'uploadType': 'multipart', 'fields': 'id,name,createdTime'},
                          {'name': 'backup.txt', 'parents': ['appDataFolder'], 'mimeType': 'text/plain'}, True),
                         (create.method, create.path, create.query, meta, create.ctype.startswith('multipart/related; boundary=')))
        self.assertEqual(('PATCH', '/upload/drive/v3/files/f1', {'uploadType': 'media'}, 'text/plain', b'abc'),
                         (patch.method, patch.path, patch.query, patch.ctype, patch.body))
        self.assertEqual(('GET', '/drive/v3/files/f1', {'alt': 'media'}), (get.method, get.path, get.query))
        self.assertEqual({'Bearer tok-1'}, {r.auth for r in self.drive.requests()})

    def test_c1_a_listing_of_two_pages_and_a_quoted_name(self):
        for name in ('b.txt', 'a.txt', 'c.txt'):
            self.drive.put(name)
        self.drive.page_size = 2
        c = self.cloud()
        self.assertEqual(('ok', [('drive:f2', 'a.txt'), ('drive:f1', 'b.txt'), ('drive:f3', 'c.txt')]),
                         run_in_thread(lambda: c.list_backups(ACCT)))
        first, second = self.drive.requests()
        self.assertEqual((FOLDER_Q, None, FOLDER_Q, '2'),
                         (first.query['q'], first.query.get('pageToken'), second.query['q'], second.query.get('pageToken')))
        self.assertEqual(('ok', 'drive:f4'), run_in_thread(lambda: c.ensure_file("it's\\.txt", ACCT)))
        self.assertEqual("name = 'it\\'s\\\\.txt' and " + FOLDER_Q, self.drive.requests('GET')[-1].query['q'])

    def test_c2_two_files_of_one_name_the_oldest_no_create(self):
        newer = self.drive.put('b.txt', created='2026-12-01T10:05:00.000Z')
        older = self.drive.put('b.txt', created='2026-12-01T10:01:00.000Z')
        self.drive.put('b.txt', created='2026-12-01T10:09:00.000Z')
        self.drive.listing_order = 'reversed'
        c = self.cloud()
        self.assertEqual(('f1', 'f2'), (newer, older))
        self.assertEqual(('ok', 'drive:f2'), run_in_thread(lambda: c.ensure_file('b.txt', ACCT)))
        # a tie of the time: the smaller id
        self.drive.files['f1']['created'] = '2026-12-01T10:01:00.000Z'
        self.assertEqual(('ok', 'drive:f1'), run_in_thread(lambda: c.ensure_file('b.txt', ACCT)))
        self.assertEqual([], self.drive.requests('POST'))

    def test_c3_the_error_map(self):
        rows = [
            ('404', (404, _drive_error(404, 'notFound')), 'DocumentGone'),
            ('403 insufficientPermissions', (403, _drive_error(403, 'insufficientPermissions')), 'DocumentNoAccess'),
            ('403 appNotAuthorizedToFile', (403, _drive_error(403, 'appNotAuthorizedToFile')), 'DocumentNoAccess'),
            ('403 accessNotConfigured', (403, _drive_error(403, 'accessNotConfigured')), 'DocumentNoAccess'),
            ('403 without a reason', (403, _drive_error(403)), 'DocumentNoAccess'),
            # a lost access together with a limit is a lost access (own mutation M1: «any reason temporary» → 0 red before)
            ('403 insufficientPermissions + rateLimitExceeded',
             (403, _drive_error(403, 'insufficientPermissions', 'rateLimitExceeded')), 'DocumentNoAccess'),
            ('403 storageQuotaExceeded', (403, _drive_error(403, 'storageQuotaExceeded')), 'DocumentIOError'),
            ('403 rateLimitExceeded', (403, _drive_error(403, 'rateLimitExceeded')), 'DocumentIOError'),
            ('403 userRateLimitExceeded', (403, _drive_error(403, 'userRateLimitExceeded')), 'DocumentIOError'),
            ('403 dailyLimitExceeded', (403, _drive_error(403, 'dailyLimitExceeded')), 'DocumentIOError'),
            ('403 quotaExceeded', (403, _drive_error(403, 'quotaExceeded')), 'DocumentIOError'),
            ('403 sharingRateLimitExceeded', (403, _drive_error(403, 'sharingRateLimitExceeded')), 'DocumentIOError'),
            ('403 not JSON', (403, b'<html>blocked</html>'), 'DocumentIOError'),
            ('429', (429, _drive_error(429, 'rateLimitExceeded')), 'DocumentIOError'),
            ('500', (500, b''), 'DocumentIOError'),
            ('503', (503, b'unavailable'), 'DocumentIOError'),
            ('400', (400, _drive_error(400, 'badRequest')), 'DocumentIOError'),
        ]
        self.drive.put('x.txt', b'data')
        c = self.cloud()
        calls = {'read': lambda: c.read('drive:f1', 100), 'write_truncate': lambda: c.write_truncate('drive:f1', b'z'),
                 'ensure_file': lambda: c.ensure_file('x.txt', ACCT), 'list_backups': lambda: c.list_backups(ACCT)}
        got, want = {}, {}
        for label, answer, exc in rows:
            self.drive.inject = lambda req, a=answer: a
            for m, fn in calls.items():
                got[(label, m)] = run_in_thread(fn)
                want[(label, m)] = ('err', exc)
        # a 2xx that is not the answer asked for
        self.drive.inject = lambda req: (200, b'not json')
        for m in ('ensure_file', 'list_backups'):
            got[('200 not JSON', m)] = run_in_thread(calls[m])
            want[('200 not JSON', m)] = ('err', 'DocumentIOError')
        self.assertEqual(want, got)

    def test_c3b_a_403_with_google_s_error_info_is_judged_by_its_errors(self):
        # D7: a 403 whose Drive reasons are all temporary is temporary; Google's ErrorInfo beside them changes nothing
        rows = [
            ('control: userRateLimitExceeded, no details', (403, _drive_error(403, 'userRateLimitExceeded')), 'DocumentIOError'),
            ('userRateLimitExceeded + ErrorInfo RATE_LIMIT_EXCEEDED',
             (403, _drive_error_info(403, 'userRateLimitExceeded', info='RATE_LIMIT_EXCEEDED')), 'DocumentIOError'),
            ('rateLimitExceeded + ErrorInfo RATE_LIMIT_EXCEEDED',
             (403, _drive_error_info(403, 'rateLimitExceeded', info='RATE_LIMIT_EXCEEDED')), 'DocumentIOError'),
            ('storageQuotaExceeded + ErrorInfo STORAGE_QUOTA_EXCEEDED',
             (403, _drive_error_info(403, 'storageQuotaExceeded', info='STORAGE_QUOTA_EXCEEDED')), 'DocumentIOError'),
            ('control: insufficientPermissions + ErrorInfo ACCESS_TOKEN_SCOPE_INSUFFICIENT',
             (403, _drive_error_info(403, 'insufficientPermissions', info='ACCESS_TOKEN_SCOPE_INSUFFICIENT')), 'DocumentNoAccess'),
        ]
        self.drive.put('x.txt', b'data')
        c = self.cloud()
        calls = {'read': lambda: c.read('drive:f1', 100), 'write_truncate': lambda: c.write_truncate('drive:f1', b'z'),
                 'ensure_file': lambda: c.ensure_file('x.txt', ACCT), 'list_backups': lambda: c.list_backups(ACCT)}
        got, want = {}, {}
        for label, answer, exc in rows:
            self.drive.inject = lambda req, a=answer: a
            for m, fn in calls.items():
                got[(label, m)] = run_in_thread(fn)
                want[(label, m)] = ('err', exc)
        self.assertEqual(want, got)

    def test_c4_a_401_drops_the_token_and_asks_again_once(self):
        self.drive.put('x.txt', b'data')
        c = self.cloud()
        seen = []
        self.drive.inject = lambda req: (401, _drive_error(401)) if not seen and not seen.append(1) else None
        records = []
        handler = logging.Handler(level=logging.DEBUG)
        handler.emit = lambda rec: records.append(rec.getMessage())
        log = logging.getLogger('electrum')
        old_level = log.level
        log.setLevel(logging.DEBUG)
        log.addHandler(handler)
        self.addCleanup(log.setLevel, old_level)
        self.addCleanup(log.removeHandler, handler)
        self.assertEqual(('ok', b'data'), run_in_thread(lambda: c.read('drive:f1', 100), name='worker-a'))
        self.assertEqual(['Bearer tok-1', 'Bearer tok-2'], [r.auth for r in self.drive.requests()])
        self.assertEqual([('silent_token', False, 'worker-a'), ('clear_token', 'tok-1', 'worker-a'),
                          ('silent_token', False, 'worker-a')], self.glue.java_calls())
        # 401 for every request: two requests, then no access
        self.drive.log.clear()
        self.glue.log.clear()
        self.drive.inject = lambda req: (401, _drive_error(401))
        self.assertEqual(('err', 'DocumentNoAccess'), run_in_thread(lambda: c.read('drive:f1', 100), name='worker-b'))
        self.assertEqual(2, len(self.drive.requests()))
        self.assertEqual({'worker-b'}, {c_[-1] for c_ in self.glue.java_calls()})
        # E13: the log was captured (the 401 lines) and holds no token
        self.assertTrue(any('401' in m for m in records))
        self.assertEqual([], [m for m in records if 'tok-' in m or 'Bearer' in m])

    def test_c5_the_raw_answers_of_the_token(self):
        rows = [
            (['availability', '1'], 'DocumentNoAccess'), (['availability', '2'], 'DocumentNoAccess'),
            (['availability', '3'], 'DocumentNoAccess'), (['availability', '9'], 'DocumentNoAccess'),
            (['availability', '18'], 'DocumentIOError'),
            (['resolution', ''], 'DocumentNoAccess'),
            (['status', '4'], 'DocumentNoAccess'), (['status', '5'], 'DocumentNoAccess'), (['status', '6'], 'DocumentNoAccess'),
            (['status', '10'], 'DocumentNoAccess'),
            (['status', '7'], 'DocumentIOError'), (['status', '8'], 'DocumentIOError'), (['status', '13'], 'DocumentIOError'),
            (['status', '14'], 'DocumentIOError'), (['status', '15'], 'DocumentIOError'), (['status', '16'], 'DocumentIOError'),
            (['status', '17'], 'DocumentIOError'), (['status', '99'], 'DocumentIOError'),
            (['exception', 'java.util.concurrent.TimeoutException'], 'DocumentIOError'),
            (['token', ''], 'DocumentIOError'), ([], 'DocumentIOError'),
            (RuntimeError('glue'), 'DocumentIOError'),
        ]
        c = self.cloud()
        got, want = [], []
        for raw, exc in rows:
            self.glue.silent = [raw]
            got.append((repr(raw), run_in_thread(lambda: c.read('drive:f1', 10), name='worker-c')))
            want.append((repr(raw), ('err', exc)))
        self.assertEqual(want, got)
        self.assertEqual([], self.drive.requests())
        self.assertEqual({'worker-c'}, {x[-1] for x in self.glue.java_calls()})
        # available(): the availability code (D8)
        got = []
        for code in (0, 18, 1, 2, RuntimeError('glue')):
            self.glue.avail = code
            got.append(c.available())
        self.assertEqual([True, False, False, False, False], got)

    def test_c6_limits_and_guards(self):
        self.drive.put('x.txt', b'0123456789' * 10)
        c = self.cloud()
        self.assertEqual(('ok', b'01234567890'), run_in_thread(lambda: c.read('drive:f1', 10)))
        # aiohttp's own timeout (C6a)
        quick = self.cloud(request_timeout=0.5, call_timeout=5)
        self.drive.inject = lambda req: (200, b'late', 2.0)
        self.assertEqual(('err', 'DocumentIOError'), run_in_thread(lambda: quick.read('drive:f1', 10)))
        self.drive.inject = None
        # a closed port
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
        s.close()
        self.assertEqual(('err', 'DocumentIOError'),
                         run_in_thread(lambda: self.cloud(base_url=f'http://127.0.0.1:{port}').read('drive:f1', 10)))
        self.drive.log.clear()
        # no Network: nothing sent
        offline = PlayCloud(self.glue, base_url=self.drive.url)
        self.assertEqual(('err', 'DocumentIOError'), run_in_thread(lambda: offline.read('drive:f1', 10)))
        self.assertEqual([], self.drive.requests())
        # on the event loop's thread: nothing sent, no glue call
        self.glue.log.clear()

        async def on_loop():
            try:
                c.read('drive:f1', 10)
                return 'returned'
            except Exception as e:
                return type(e).__name__
        self.assertEqual('DocumentIOError', asyncio.run_coroutine_threadsafe(on_loop(), self.loop).result(30))
        # on the Qt application's thread (this one): nothing sent, no glue call
        with self.assertRaises(qesaf.DocumentIOError):
            c.write_truncate('drive:f1', b'x')
        self.assertEqual(([], []), (self.drive.requests(), self.glue.java_calls()))

    def test_c6b_the_call_timeout_cancels_the_request(self):
        self.drive.put('x.txt', b'data')
        c = self.cloud(call_timeout=0.5, request_timeout=5)
        self.loop.call_soon_threadsafe(time.sleep, 2.0)  # the loop held busy past the worker's wait
        self.assertEqual(('err', 'DocumentIOError'), run_in_thread(lambda: c.write_truncate('drive:f1', b'new')))
        asyncio.run_coroutine_threadsafe(asyncio.sleep(0), self.loop).result(10)  # the loop is free again
        time.sleep(1.0)  # what was left on it had time to run
        self.assertEqual(([], b'data'), (self.drive.requests(), self.drive.files['f1']['data']))

    def test_c9_describe_forget_release_do_no_io_and_no_token_is_kept(self):
        self.drive.put('a.txt')
        c = self.cloud()
        with self.assertRaises(qesaf.DocumentIOError):
            c.describe('drive:f1')
        self.assertEqual(([], []), (self.drive.requests(), self.glue.java_calls()))
        self.assertEqual(('ok', [('drive:f1', 'a.txt')]), run_in_thread(lambda: c.list_backups(ACCT)))
        n = len(self.drive.requests())
        self.assertEqual(qesaf.DocumentInfo(name='a.txt', provider='', local=False), c.describe('drive:f1'))
        c.persist('drive:f1')
        c.release('drive:f1')
        c.forget()
        self.assertEqual(n, len(self.drive.requests()))
        with self.assertRaises(qesaf.DocumentIOError):
            c.describe('drive:f1')
        # E11: every call asks Play services for the token; none is kept by the provider
        self.glue.log.clear()
        run_in_thread(lambda: c.read('drive:f1', 10))
        run_in_thread(lambda: c.read('drive:f1', 10))
        self.assertEqual(2, len([x for x in self.glue.java_calls() if x[0] == 'silent_token']))

    def test_c18_a_failed_search_never_creates(self):
        c = self.cloud(request_timeout=0.5)
        got = []
        for label, answer, exc in (('503', (503, b''), 'DocumentIOError'),
                                   ('timeout', (200, b'{"files": []}', 2.0), 'DocumentIOError'),
                                   ('401', (401, _drive_error(401)), 'DocumentNoAccess')):
            self.drive.log.clear()
            self.drive.inject = lambda req, a=answer: a if req.method == 'GET' else (200, b'{"id": "x9", "name": "n"}')
            got.append((label, run_in_thread(lambda: c.ensure_file('n.txt', ACCT)), len(self.drive.requests('POST'))))
        self.assertEqual([('503', ('err', 'DocumentIOError'), 0), ('timeout', ('err', 'DocumentIOError'), 0),
                          ('401', ('err', 'DocumentNoAccess'), 0)], got)

    def test_c19_a_listing_that_never_ends_stops_at_the_page_bound(self):
        c = self.cloud()
        served = []

        def pages(req):  # each listing page names a next one, sixty times, then the end: without the bound the call RETURNS
            if req.method != 'GET':
                return 200, b'{"id": "x9", "name": "n.txt"}'
            served.append(1)
            more = {'nextPageToken': f'p{len(served)}'} if len(served) <= 60 else {}
            return 200, json.dumps(dict({'files': []}, **more)).encode()
        self.drive.inject = pages
        got = {}
        for m, fn in (('list_backups', lambda: c.list_backups(ACCT)), ('ensure_file', lambda: c.ensure_file('n.txt', ACCT))):
            self.drive.log.clear()
            served.clear()
            got[m] = (run_in_thread(fn, timeout=120), len(self.drive.requests('GET')), len(self.drive.requests('POST')))
        # D6: more than 50 pages → DocumentIOError after the 50th request; a failed find creates nothing (E8)
        self.assertEqual({'list_backups': (('err', 'DocumentIOError'), 50, 0),
                          'ensure_file': (('err', 'DocumentIOError'), 50, 0)}, got)


# --- C7 the proxy ---------------------------------------------------------------------------------------------------

class FakeSocks5(socketserver.ThreadingTCPServer):
    """a SOCKS5 proxy on 127.0.0.1 without authentication: records the address asked for (a name: remote DNS) and carries the
    connection to `target` whatever was asked"""
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, target):
        self.target = target
        self.asked = []

        class Handler(socketserver.BaseRequestHandler):
            def handle(h):
                s = h.request
                n = s.recv(2)[1]
                s.recv(n)
                s.sendall(b'\x05\x00')
                ver, cmd, _rsv, atyp = s.recv(4)
                if atyp == 3:
                    host = s.recv(s.recv(1)[0]).decode()
                elif atyp == 1:
                    host = socket.inet_ntoa(s.recv(4))
                else:
                    host = socket.inet_ntop(socket.AF_INET6, s.recv(16))
                port = int.from_bytes(s.recv(2), 'big')
                self.asked.append((host, port))
                up = socket.create_connection(self.target)
                s.sendall(b'\x05\x00\x00\x01' + socket.inet_aton('127.0.0.1') + (0).to_bytes(2, 'big'))
                socks = [s, up]
                while True:
                    r, _w, _x = select.select(socks, [], [], 5)
                    if not r:
                        break
                    done = False
                    for x in r:
                        data = x.recv(65536)
                        if not data:
                            done = True
                            break
                        (up if x is s else s).sendall(data)
                    if done:
                        break
                up.close()

        super().__init__(('127.0.0.1', 0), Handler)


class TestProxy(_LoopThread, unittest.TestCase):

    def test_c7_the_persons_socks_proxy_carries_the_request(self):
        self.drive.put('x.txt', b'via proxy')
        proxy_server = FakeSocks5(('127.0.0.1', int(self.drive.url.rsplit(':', 1)[1])))
        threading.Thread(target=proxy_server.serve_forever, daemon=True).start()
        self.addCleanup(proxy_server.server_close)
        self.addCleanup(proxy_server.shutdown)
        proxy = ProxySettings()
        proxy.enabled = True
        proxy.mode = 'socks5'
        proxy.host = '127.0.0.1'
        proxy.port = str(proxy_server.server_address[1])
        c = self.cloud(base_url='http://drive.invalid', proxy=lambda: proxy)
        self.assertEqual(('ok', b'via proxy'), run_in_thread(lambda: c.read('drive:f1', 100)))
        self.assertEqual([('drive.invalid', 80)], proxy_server.asked)
        self.assertEqual(1, len(self.drive.requests()))

    def test_c7b_a_proxy_that_refuses_is_a_temporary_error(self):
        got, want = {}, {}
        for code in (1, 4):  # RFC 1928's replies: general SOCKS server failure, host unreachable
            proxy_server = RefusingSocks5(code)
            threading.Thread(target=proxy_server.serve_forever, daemon=True).start()
            self.addCleanup(proxy_server.server_close)
            self.addCleanup(proxy_server.shutdown)
            proxy = ProxySettings()
            proxy.enabled = True
            proxy.mode = 'socks5'
            proxy.host = '127.0.0.1'
            proxy.port = str(proxy_server.server_address[1])
            c = self.cloud(base_url='http://drive.invalid', proxy=lambda p=proxy: p)
            got[code] = (run_in_thread(lambda: c.read('drive:f1', 100)), proxy_server.asked)
            want[code] = (('err', 'DocumentIOError'), [('drive.invalid', 80)])
        self.assertEqual(want, got)
        self.assertEqual([], self.drive.requests())


class RefusingSocks5(socketserver.ThreadingTCPServer):
    """a SOCKS5 proxy on 127.0.0.1 without authentication that answers every CONNECT with the reply code it was made with,
    recording the address asked for"""
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, reply_code):
        self.asked = []

        class Handler(socketserver.BaseRequestHandler):
            def handle(h):
                s = h.request
                n = s.recv(2)[1]
                s.recv(n)
                s.sendall(b'\x05\x00')
                _ver, _cmd, _rsv, atyp = s.recv(4)
                if atyp == 3:
                    host = s.recv(s.recv(1)[0]).decode()
                elif atyp == 1:
                    host = socket.inet_ntoa(s.recv(4))
                else:
                    host = socket.inet_ntop(socket.AF_INET6, s.recv(16))
                self.asked.append((host, int.from_bytes(s.recv(2), 'big')))
                s.sendall(bytes([5, reply_code, 0, 1]) + socket.inet_aton('0.0.0.0') + (0).to_bytes(2, 'big'))

        super().__init__(('127.0.0.1', 0), Handler)


# --- C8 connect -----------------------------------------------------------------------------------------------------

class TestConnect(_LoopThread, unittest.TestCase):

    def connect(self, c):
        """BR-368 (plan v2 D2′): the callback's (code, account — '' when none was passed, on the GUI thread)"""
        got = []
        c.connect(lambda code, account='': got.append((code, account, threading.current_thread() is threading.main_thread())))
        return got

    def from_ui(self, *answers):
        """activity results delivered as Android does: on its UI thread (a thread of its own here)"""
        ui = threading.Thread(target=lambda: [self.glue.callback(*a) for a in answers], name='android-ui')
        ui.start()
        ui.join(10)

    def chosen(self, c):
        """connect() → the chooser opened → the person picks ACCT; the callback's list"""
        res = self.connect(c)
        self.assertTrue(self.pump(lambda: self.glue.callback is not None and any(x[0] == 'choose_account' for x in self.glue.log)))
        self.from_ui((24617, -1, None), (REQUEST_CODE_ACCOUNT, -1, 'intent'))  # another window's result first: not ours
        return res

    def test_c8_codes_of_the_silent_answer(self):
        rows = [(['token', 'tok-1'], 'ok'), (['availability', '1'], 'unavailable'), (['availability', '18'], 'io'),
                (['status', '4'], 'io'), (['status', '5'], 'io'), (['status', '10'], 'io'),
                (['exception', 'java.lang.InterruptedException'], 'io'), (RuntimeError('glue'), 'io')]
        c = self.cloud()
        got, want = [], []
        for raw, code in rows:
            self.glue.silent = [raw]
            res = self.chosen(c)
            self.pump(lambda: res)
            got.append((repr(raw), res))
            want.append((repr(raw), [(code, ACCT if code == 'ok' else '', True)]))
        self.assertEqual(want, got)
        # V2-E3: no consent window without this connect's own resolution; BR-368: one chooser per connect, on the GUI thread,
        # its answer read on Android's UI thread (E2), the silent request names the account chosen
        self.assertEqual([], [x for x in self.glue.log if x[0] == 'start_consent'])
        self.assertEqual([('choose_account', REQUEST_CODE_ACCOUNT, 'MainThread')] * len(rows),
                         [x for x in self.glue.log if x[0] == 'choose_account'])
        self.assertEqual([('account_from_intent', -1, 'android-ui')] * len(rows),
                         [x for x in self.glue.log if x[0] == 'account_from_intent'])
        self.assertEqual({'cloud-connect'}, {x[-1] for x in self.glue.log if x[0] in ('silent_token', 'thread_done')})
        self.assertEqual([(True, ACCT)] * len(rows), [x[1:3] for x in self.glue.log if x[0] == 'silent_token'])
        # the chooser closed without a choice, and one that did not open
        self.glue.log.clear()
        self.glue.chooser_answer = ['cancel', '']
        res = self.chosen(c)
        self.pump(lambda: res)
        self.glue.choose_ok = False
        res2 = self.connect(c)
        self.pump(lambda: res2)
        self.assertEqual(([('refused', '', True)], [('io', '', True)], []),
                         (res, res2, [x for x in self.glue.log if x[0] == 'silent_token']))

    def test_c8_the_consent_window(self):
        c = self.cloud()
        # a worker's earlier resolution (no window kept for it) is never opened
        self.glue.silent = [['resolution', '']]
        self.assertEqual(('err', 'DocumentNoAccess'), run_in_thread(lambda: c.read('drive:f1', 10)))
        got = {}
        for answer, code in ((['token', 'tok-9'], 'ok'), (['cancel', ''], 'refused'), (['status', '4'], 'refused'),
                             (['status', '7'], 'io')):
            self.glue.log.clear()
            self.glue.silent = [['resolution', '7']]
            self.glue.intent_answer = answer
            res = self.chosen(c)
            self.pump(lambda: any(x[0] == 'start_consent' for x in self.glue.log))
            self.assertEqual([], res)  # waiting for the window
            self.from_ui((24617, -1, None), (REQUEST_CODE, -1, 'intent'))
            self.pump(lambda: res)
            starts = [x for x in self.glue.log if x[0] == 'start_consent']
            got[repr(answer)] = (res, starts, [x[-1] for x in self.glue.log if x[0] == 'token_from_intent'],
                                 [x[1:3] for x in self.glue.log if x[0] == 'silent_token'])
        want = {repr(a): ([(code, ACCT if code == 'ok' else '', True)], [('start_consent', REQUEST_CODE, '7', 'MainThread')],
                          ['android-ui'], [(True, ACCT)])
                for a, code in ((['token', 'tok-9'], 'ok'), (['cancel', ''], 'refused'), (['status', '4'], 'refused'),
                                (['status', '7'], 'io'))}
        self.assertEqual(want, got)

    def test_c8_a_window_that_does_not_open_and_two_taps(self):
        c = self.cloud()
        self.glue.silent = [['resolution', '3']]
        self.glue.start_ok = False
        res = self.chosen(c)
        self.pump(lambda: res)
        self.assertEqual([('io', '', True)], res)
        # two taps while the silent request runs: one request, both answered
        gate = threading.Event()

        def slow():
            gate.wait(10)
            return ['token', 'tok-1']
        self.glue.log.clear()
        self.glue.silent = [slow]
        first = self.chosen(c)
        self.assertTrue(self.pump(lambda: any(x[0] == 'silent_token' for x in self.glue.log)))
        second = self.connect(c)  # the silent request runs: this tap joins it
        time.sleep(0.2)
        gate.set()
        self.pump(lambda: first and second)
        self.assertEqual(([('ok', ACCT, True)], [('ok', ACCT, True)]), (first, second))
        self.assertEqual((1, 1), (len([x for x in self.glue.log if x[0] == 'silent_token']),
                                  len([x for x in self.glue.log if x[0] == 'choose_account'])))


# --- C10, C14 the writer over the router ----------------------------------------------------------------------------

class _OverRouter:

    def setUp(self):
        super().setUp()
        self.drive = FakeDrive()
        self.addCleanup(self.drive.close)
        self.glue = FakeGlue()
        self.addCleanup(qesaf.set_documents, None)
        self.addCleanup(qecloud.set_cloud, None)

    def router(self):
        qesaf.set_documents(qesaf.PlainDocuments(self.dir))
        qecloud.set_cloud(PlayCloud(self.glue, base_url=self.drive.url, proxy=lambda: ProxySettings()))
        return qesaf.get_documents()


class TestWriter(_OverRouter, _WriterCase):
    maxDiff = None

    async def test_c10_a_drive_place_is_written_and_its_failures_read(self):
        lw = self.alice()
        own, _t = self.pair(lw, own=True)
        file_id = self.drive.put('cloud.txt')

        def fn(st):
            st['places'].append(dict(cbm.PLACE_DEFAULTS, id='d1', uri=f'drive:{file_id}', name='cloud.txt', provider='',
                                     local=False, synced=None))
        update_store(lw.wallet.db, fn)
        b = self.make(lw, self.router())
        await self.until(lambda: self.place(lw, 'd1')['written_hash'] is not None and 'd1' in b._verified)
        path = self.file('copy.txt', self.drive.files[file_id]['data'])
        self.assertEqual((1, [own.channel_id.hex()]), (len(self.records_in(lw, path).records),
                                                       self.place(lw, 'd1')['written_ids']))
        self.assertEqual({'GET', 'PATCH'}, {r.method for r in self.drive.requests()})
        got = {}
        for label, answer in (('404', (404, _drive_error(404, 'notFound'))),
                              ('403', (403, _drive_error(403, 'insufficientPermissions'))),
                              ('503', (503, b''))):
            self.drive.inject = lambda req, a=answer: a
            res = await asyncio.wait_for(asyncio.wrap_future(b.request_write(['d1']).done), 15)
            got[label] = (res['d1'], self.place(lw, 'd1')['error'])
        self.assertEqual({'404': (PlaceResult(False, 'gone'), 'gone'),
                          '403': (PlaceResult(False, 'no_access'), 'no_access'),
                          '503': (PlaceResult(False, 'io'), 'io')}, got)

    async def test_c10b_a_rate_limit_403_with_google_s_error_info_reads_io(self):
        lw = self.alice()
        self.pair(lw, own=True)
        file_id = self.drive.put('cloud.txt')

        def fn(st):
            st['places'].append(dict(cbm.PLACE_DEFAULTS, id='d1', uri=f'drive:{file_id}', name='cloud.txt', provider='',
                                     local=False, synced=None))
        update_store(lw.wallet.db, fn)
        b = self.make(lw, self.router())
        await self.until(lambda: self.place(lw, 'd1')['written_hash'] is not None and 'd1' in b._verified)
        got = {}
        for label, body in (('control: userRateLimitExceeded, no details', _drive_error(403, 'userRateLimitExceeded')),
                            ('userRateLimitExceeded + ErrorInfo RATE_LIMIT_EXCEEDED',
                             _drive_error_info(403, 'userRateLimitExceeded', info='RATE_LIMIT_EXCEEDED'))):
            self.drive.inject = lambda req, a=(403, body): a
            res = await asyncio.wait_for(asyncio.wrap_future(b.request_write(['d1']).done), 15)
            got[label] = (res['d1'], self.place(lw, 'd1')['error'])
        # D7 / acceptance 3: a rate limit is temporary — the writer's 'io', never 'no_access'
        self.assertEqual({'control: userRateLimitExceeded, no details': (PlaceResult(False, 'io'), 'io'),
                          'userRateLimitExceeded + ErrorInfo RATE_LIMIT_EXCEEDED': (PlaceResult(False, 'io'), 'io')}, got)

    async def test_c14_a_file_place_sends_nothing_to_the_cloud(self):
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file('file.txt')
        self.add_place(lw, path, pid='f1')
        b = self.make(lw, self.router())
        await self.until(lambda: self.place(lw, 'f1')['written_hash'] is not None and 'f1' in b._verified)
        provide = crm.saved_state_provider(types.SimpleNamespace(wallet=lw.wallet, channelBackup=b))
        self.assertEqual([(True, True)], [(x.ok, x.is_place) for x in provide()])
        self.assertEqual(([], []), (self.drive.requests(), self.glue.java_calls()))
        self.assertIsNone(self.glue.callback)
        self.assertTrue(any(x[0] == 'thread_done' for x in self.glue.log))  # the router did reach the cloud


# --- C11 the router's F2 (review B of cloud-seam, its two probes) ---------------------------------------------------

class _Recording(qesaf.PlainDocuments):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.done = []

    def thread_done(self):
        self.done.append(threading.current_thread().name)


def _no_lookup(*_a, **_kw):
    raise ImportError('no provider module in this build')


class TestRouterF2(_RestoreCase):

    async def test_c11_thread_done_and_release_with_a_failing_lookup(self):
        self.addCleanup(qesaf.set_documents, None)
        base = _Recording(self.dir)
        qesaf.set_documents(base)
        docs = qesaf.get_documents()
        uri = qesaf.PlainDocuments.uri_for(os.path.join(self.dir, 'x.txt'))
        got = []
        with mock.patch.object(qesaf.RoutedDocuments, '_cloud', staticmethod(_no_lookup)):
            for name, call in (('thread_done', docs.thread_done), ('release', lambda: docs.release(uri)),
                               ('release drive', lambda: docs.release('drive:x'))):
                try:
                    call()
                    got.append((name, 'returned'))
                except Exception as e:
                    got.append((name, type(e).__name__))
        self.assertEqual(([('thread_done', 'returned'), ('release', 'returned'), ('release drive', 'returned')],
                          [threading.current_thread().name], [uri]),
                         (got, base.done, base.released))

    async def test_c11_the_restore_reader_of_a_file_with_a_failing_lookup(self):
        old, chans, text = self.old_phone(channels=1, seq=3)
        path = os.path.join(self.dir, 'old.txt')
        with open(path, 'w') as f:
            f.write(text + '\n')
        self.addCleanup(qesaf.set_documents, None)
        qesaf.set_documents(qesaf.PlainDocuments(self.dir))
        docs = qesaf.get_documents()
        lw = self.phone()
        backup = QEChannelBackup(lw.wallet, documents=docs, daemon_lookup=lambda: None, start=False)
        self.objects.append(backup)
        self.addCleanup(delete_qobject, backup)
        r = self.restore(lw, backup)
        with mock.patch.object(qesaf.RoutedDocuments, '_cloud', staticmethod(_no_lookup)):
            r._read_document(qesaf.PlainDocuments.uri_for(path), legacy=False, source=True)
            await self.until(lambda: r.phase == 'found', timeout=5.0)
        self.assertEqual('found', r.phase)


# --- C12, C15, C16 the install and the Java glue's Python half (a fake jnius) ---------------------------------------

class FakeJnius:
    """a stand-in for pyjnius: autoclass(name) → a fake class, recorded with its thread; detach() recorded with its thread"""

    def __init__(self, missing=()):
        self.module = types.ModuleType('jnius')
        self.looked_up = []
        self.detached = []
        self.activity_reads = []
        self.java_calls = []
        self.missing = set(missing)
        outer = self

        class _Meta(type):
            @property
            def mActivity(cls):
                outer.activity_reads.append(threading.current_thread().name)
                return 'the-activity'

        class PythonActivity(metaclass=_Meta):
            pass

        class DriveAuth:
            @staticmethod
            def availability(ctx):
                outer.java_calls.append(('availability', ctx, threading.current_thread().name))
                return 0

            @staticmethod
            def silentToken(act, ms, keep, account):  # BR-368: the account (logged only when not empty, check A1)
                outer.java_calls.append(('silentToken', act, ms, keep) + ((account,) if account else ())
                                        + (threading.current_thread().name,))
                return ['token', 'tok-j']

            @staticmethod
            def clearToken(ctx, token):
                outer.java_calls.append(('clearToken', ctx, token, threading.current_thread().name))

        self.classes = {'org.electrum.cloud.DriveAuth': DriveAuth, 'org.kivy.android.PythonActivity': PythonActivity}

        def autoclass(name):
            outer.looked_up.append((name, threading.current_thread().name))
            if name in outer.missing or name not in outer.classes:
                raise Exception(f'java.lang.ClassNotFoundException: {name}')
            return outer.classes[name]

        def detach():
            outer.detached.append(threading.current_thread().name)
        self.module.autoclass = autoclass
        self.module.detach = detach


class TestInstall(_LoopThread, unittest.TestCase):

    def install(self, jnius_module, android=True):
        with _android(android), mock.patch.dict(sys.modules, {'jnius': jnius_module}):
            done = qml_gui.install_build_extensions()
        return done, type(qecloud.get_cloud()).__name__

    def test_c12_only_a_real_play_runtime_installs(self):
        ok = FakeJnius()
        got = {'play runtime': self.install(ok.module)}
        installed_by_thread = list(ok.looked_up)
        qecloud.set_cloud(None)
        got['no jnius'] = self.install(None)
        qecloud.set_cloud(None)
        missing = FakeJnius(missing={'org.electrum.cloud.DriveAuth'})
        got['no glue class'] = self.install(missing.module)
        qecloud.set_cloud(None)
        desktop = FakeJnius()
        got['not android'] = self.install(desktop.module, android=False)
        self.assertEqual({'play runtime': (['play'], 'PlayCloud'), 'no jnius': (['play'], 'NoCloud'),
                          'no glue class': (['play'], 'NoCloud'), 'not android': (['play'], 'NoCloud')}, got)
        self.assertEqual([(n, 'MainThread') for n in JAVA_CLASSES], installed_by_thread)
        self.assertEqual([], desktop.looked_up)

    def test_c15_the_classes_are_looked_up_once_on_the_main_thread(self):
        j = FakeJnius()
        self.assertEqual((['play'], 'PlayCloud'), self.install(j.module))
        cloud = qecloud.get_cloud()
        self.assertEqual([], j.java_calls)  # E1: no Java method at install
        cloud._base_url = self.drive.url
        cloud._proxy = lambda: ProxySettings()
        self.drive.put('x.txt', b'data')
        with mock.patch.dict(sys.modules, {'jnius': j.module}):
            self.assertEqual(('ok', b'data'), run_in_thread(lambda: cloud.read('drive:f1', 10), name='worker-j'))
        self.assertEqual([(n, 'MainThread') for n in JAVA_CLASSES], j.looked_up)
        self.assertEqual([('silentToken', 'the-activity', 20000, False, 'worker-j')], j.java_calls)
        self.assertEqual(['worker-j'], j.activity_reads)  # V2-N4: the activity read at the call

    def test_c16_detach(self):
        j = FakeJnius()
        self.install(j.module)
        cloud = qecloud.get_cloud()
        cloud._base_url = self.drive.url
        cloud._proxy = lambda: ProxySettings()
        self.drive.put('x.txt', b'data')
        seen = []
        self.drive.inject = lambda req: (401, _drive_error(401)) if not seen and not seen.append(1) else None

        def direct():  # the neighbour's call shape: the cloud's own thread_done
            cloud.read('drive:f1', 10)
            cloud.thread_done()
            cloud.thread_done()

        class AndroidBase(qesaf.PlainDocuments):
            thread_done = qesaf.AndroidDocuments.thread_done  # the base's real detach

        qesaf.set_documents(AndroidBase(tempfile.mkdtemp()))
        self.addCleanup(qesaf.set_documents, None)
        router = qesaf.get_documents()

        def routed():
            router.read('drive:f1', 10)
            router.thread_done()

        with mock.patch.dict(sys.modules, {'jnius': j.module}):
            run_in_thread(direct, name='direct')
            run_in_thread(routed, name='routed')
            run_in_thread(cloud.thread_done, name='no-glue')
            cloud.available()  # the main (Qt GUI) thread calls the glue …
            cloud.thread_done()  # … and is never detached (V2-E2)
        self.assertEqual(['clearToken'], [x[0] for x in j.java_calls if x[0] == 'clearToken'])
        self.assertEqual(['direct', 'routed', 'routed'], j.detached)


class TestTheRealHook(_Labels):

    async def test_c17_the_real_gui_start_with_android_data_and_no_jnius(self):
        self.addCleanup(qecloud.set_cloud, None)
        self.assertNotIn('jnius', sys.modules)
        plugins = self.plugins()
        apps = []

        def make_app(*args, **kwargs):
            apps.append(self.app())
            return apps[-1]
        calls = []
        real = play_pkg.install_build_extension

        def spy():
            calls.append(threading.current_thread().name)
            return real()
        with _android(True), \
                mock.patch.object(play_pkg, 'install_build_extension', new=spy), \
                mock.patch.object(qml_gui, 'ElectrumQmlApplication', new=make_app), \
                mock.patch.object(qml_gui, 'ElectrumTranslator', new=lambda: None), \
                mock.patch.object(qml_gui.Exception_Hook, 'maybe_setup'), \
                mock.patch.object(qml_gui.ElectrumGui, '_load_main_qml', new=lambda gui: None):
            saved = QLocale()
            qml_gui.ElectrumGui(config=plugins.config, daemon=None, plugins=plugins)
            QLocale.setDefault(saved)
        self.assertEqual(([threading.current_thread().name], 'NoCloud'), (calls, type(qecloud.get_cloud()).__name__))


class TestLoaderSilence(unittest.TestCase):

    def test_c12b_an_extension_that_raises_never_stops_the_start(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        bodies = {'cpl_a_import_raises': 'raise RuntimeError("import")\n',
                  'cpl_b_install_raises': 'def install_build_extension():\n    raise ValueError("install")\n',
                  'cpl_c_works': 'CALLED = []\n\ndef install_build_extension():\n    CALLED.append(1)\n'}
        for name, body in bodies.items():
            os.makedirs(os.path.join(tmp.name, name))
            with open(os.path.join(tmp.name, name, '__init__.py'), 'w', encoding='utf-8') as f:
                f.write(body)
        self.addCleanup(lambda: [sys.modules.pop(f'{qml_gui.__name__}.{n}', None) for n in bodies])
        records = []
        handler = logging.Handler(level=logging.WARNING)
        handler.emit = lambda rec: records.append(rec.getMessage())
        log = logging.getLogger('electrum')
        old_level = log.level
        log.setLevel(logging.DEBUG)
        log.addHandler(handler)
        self.addCleanup(log.setLevel, old_level)
        self.addCleanup(log.removeHandler, handler)
        try:
            with mock.patch.object(qml_gui, '__path__', [tmp.name]):
                done = qml_gui.install_build_extensions()
            outcome = ('returned', done, sys.modules[f'{qml_gui.__name__}.cpl_c_works'].CALLED)
        except Exception as e:
            outcome = ('raised', type(e).__name__)
        logged = [n for n in bodies if any(n in m for m in records)]
        # D2: each in try, logged, never raised — the one that works is installed once
        self.assertEqual((('returned', ['cpl_c_works'], [1]), ['cpl_a_import_raises', 'cpl_b_install_raises']),
                         (outcome, logged))


# --- C13 a copy of electrum/ ------------------------------------------------------------------------------------------

class TestTheDirectoryDeleted(unittest.TestCase):
    SCRIPT = '''
import os, sys, types
from electrum.gui import qml
from electrum.gui.qml import qecloud
os.environ['ANDROID_DATA'] = '/data'  # after the imports: modules that read it on import would want the real jnius
j = types.ModuleType('jnius')
j.autoclass = lambda name: type(name.rsplit('.', 1)[1], (), {})
sys.modules['jnius'] = j
done = qml.install_build_extensions()
pkgs = sorted(m for m, mod in list(sys.modules.items())
              if m.startswith('electrum.gui.qml.') and m.count('.') == 3 and hasattr(mod, '__path__'))
print('RESULT', done, type(qecloud.get_cloud()).__name__, pkgs)
'''

    def run_copy(self, tmp, play):
        dst = os.path.join(tmp, play)
        shutil.copytree(os.path.join(ROOT, 'electrum'), os.path.join(dst, 'electrum'),
                        ignore=shutil.ignore_patterns('__pycache__'))
        pdir = os.path.join(dst, 'electrum', 'gui', 'qml', 'play')
        if play == 'pyc-only':
            r = subprocess.run([sys.executable, '-m', 'compileall', '-q', '-b', pdir], capture_output=True, text=True,
                               timeout=120)
            self.assertEqual(0, r.returncode, r.stderr)
            for n in os.listdir(pdir):
                if n.endswith('.py'):
                    os.remove(os.path.join(pdir, n))
        elif play == 'deleted':
            shutil.rmtree(pdir)
        env = dict(os.environ, PYTHONPATH=dst, PYTHONDONTWRITEBYTECODE='1')
        r = subprocess.run([sys.executable, '-c', self.SCRIPT], cwd=dst, capture_output=True, text=True, timeout=300,
                           env=env)
        lines = [line for line in r.stdout.splitlines() if line.startswith('RESULT ')]
        return r.returncode, lines, r.stderr[-2000:]

    def test_c13_found_as_pyc_only_and_gone_when_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            got = {k: self.run_copy(tmp, k)[:2] for k in ('pyc-only', 'deleted')}
        self.assertEqual({'pyc-only': (0, ["RESULT ['play'] PlayCloud ['electrum.gui.qml.play']"]),
                          'deleted': (0, ['RESULT [] NoCloud []'])}, got)
