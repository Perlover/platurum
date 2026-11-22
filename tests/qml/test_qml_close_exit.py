"""Platurum, Android: the closing app ends promptly and leaves the screen before its process ends (track close-exit,
BR-110 and BR-106; plan v2 + edits E11-E17 of its check).

Two parts of the change are measured here:
- asyncio's default executor with daemon workers (electrum.util.DaemonThreadPoolExecutor, installed by run_electrum on
  Android): a name lookup of that executor no longer holds the end of the process, and a job of it cannot write a
  wallet file;
- leave_android_screen (electrum/gui/qml/__init__.py): after the daemon has stopped, the window leaves the screen
  (org.electrum.launch.CloseExit, faked here) before run_electrum ends the process.

Behaviour cells run the real event loop of the app (util.create_and_start_event_loop), real threads, a real JsonDB and,
for the end of the interpreter, a subprocess. Their expected values are literals of the plan (2500 for the wait after
the leave, the reason strings of the Java class, the thread name prefix 'asyncio'), never read from the code under
test. A cell waits for an event with a hang guard only; what it asserts is state at return or the recorded calls.

TestCloseExitLinters is a linter: it reads run_electrum, CloseExit.java, LaunchMotion.java and the Python sources of
electrum/ as text. It is not behaviour coverage.
"""
import asyncio
import concurrent.futures
import concurrent.futures.thread
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from electrum import util
from electrum.json_db import JsonDB
from electrum.logging import get_logger
from electrum.storage import WalletStorage
from electrum.util import DaemonThreadPoolExecutor, create_and_start_event_loop

import electrum.gui.qml as qml_gui

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HANG_GUARD = 10  # seconds; only keeps a broken cell from hanging the run


def _app_loop():
    """the app's event loop, as run_electrum makes it, with the executor of this track installed"""
    loop, stop_loop, loop_thread = create_and_start_event_loop()
    return loop, stop_loop, loop_thread


def _end_loop_like_sys_exit(loop, stop_loop, loop_thread):
    """what run_electrum's sys_exit does before sys.exit: stop the loop, join its thread for at most 1 s"""
    loop.call_soon_threadsafe(stop_loop.set_result, 1)
    loop_thread.join(timeout=1)


class TestDaemonDefaultExecutor(unittest.TestCase):
    """C2, C4, E16: the installed default executor's workers are daemon threads the interpreter's exit does not join,
    and the app's loop cleanup (shutdown_default_executor) does not wait for a blocked job."""

    def tearDown(self):
        # the app's loop must be gone for the next cell (ElectrumTestCase requires it)
        self.assertIsNone(util._asyncio_event_loop)

    def test_a_blocked_lookup_does_not_hold_the_end_of_the_loop(self):
        loop, stop_loop, loop_thread = _app_loop()
        blocker = threading.Event()
        try:
            self.assertIsNone(DaemonThreadPoolExecutor.install(loop))
            seen = {}

            def job():  # stands for socket.getaddrinfo waiting for a name server
                seen['thread'] = threading.current_thread()
                blocker.wait(HANG_GUARD)

            fut = asyncio.run_coroutine_threadsafe(self._submit(loop, job), loop).result(HANG_GUARD)
            for _ in range(1000):
                if 'thread' in seen:
                    break
                time.sleep(0.005)
            self.assertIn('thread', seen)  # the job has started on a worker
            worker = seen['thread']
            self.assertEqual('asyncio_0', worker.name)
            self.assertTrue(worker.daemon)
            self.assertNotIn(worker, concurrent.futures.thread._threads_queues)
            _end_loop_like_sys_exit(loop, stop_loop, loop_thread)
            # state at return of the join: the loop's thread has ended while the job still blocks
            self.assertFalse(loop_thread.is_alive())
            self.assertFalse(blocker.is_set())
            self.assertTrue(worker.is_alive())
            self.assertFalse(fut.done())
        finally:
            blocker.set()
            if loop_thread.is_alive():  # an assertion failed before the cell ended the loop
                _end_loop_like_sys_exit(loop, stop_loop, loop_thread)
            loop_thread.join(HANG_GUARD)

    @staticmethod
    async def _submit(loop, job):
        return loop.run_in_executor(None, job)

    def test_not_installed_over_an_executor_the_loop_already_has(self):
        loop = asyncio.new_event_loop()
        stock = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            loop.set_default_executor(stock)
            self.assertEqual('the loop already has a default executor, or is not an asyncio loop this class knows',
                             DaemonThreadPoolExecutor.install(loop))
            self.assertIs(stock, loop._default_executor)
        finally:
            stock.shutdown(wait=False)
            loop.close()

    def test_not_installed_on_a_thread_pool_it_was_not_written_for(self):
        # C5: a Python whose thread pool worker takes other arguments keeps the stock executor
        loop = asyncio.new_event_loop()
        try:
            def other_worker(executor_reference, ctx, work_queue):
                pass
            with mock.patch.object(concurrent.futures.thread, '_worker', other_worker):
                self.assertEqual("this Python's thread pool is not the one this class was written for",
                                 DaemonThreadPoolExecutor.install(loop))
            self.assertIsNone(loop._default_executor)
        finally:
            loop.close()


class TestDefaultExecutorCannotWriteAWallet(unittest.TestCase):
    """C3: a job of the installed default executor runs on a daemon thread, from which json_db refuses to write; the
    same write from a thread that is not a daemon reaches the file."""

    def test_a_job_cannot_write_a_wallet_db(self):
        loop, stop_loop, loop_thread = _app_loop()
        try:
            self.assertIsNone(DaemonThreadPoolExecutor.install(loop))
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, 'w')
                db = JsonDB('', storage=WalletStorage(path))
                db.put('witness', 'from the executor')

                async def write_on_the_executor():
                    return await loop.run_in_executor(None, db.write)
                with self.assertRaises(Exception) as cm:
                    asyncio.run_coroutine_threadsafe(write_on_the_executor(), loop).result(HANG_GUARD)
                self.assertEqual('daemon thread cannot write db', str(cm.exception))
                self.assertFalse(os.path.exists(path))
                # control: a thread that is not a daemon writes it
                t = threading.Thread(target=db.write)
                t.start()
                t.join(HANG_GUARD)
                with open(path, encoding='utf-8') as f:
                    self.assertEqual('from the executor', json.loads(f.read())['witness'])
        finally:
            _end_loop_like_sys_exit(loop, stop_loop, loop_thread)
            loop_thread.join(HANG_GUARD)
        self.assertIsNone(util._asyncio_event_loop)


_END_SCRIPT = r'''
import os, sys, threading, time
sys.path.insert(0, sys.argv[3])
from electrum.util import DaemonThreadPoolExecutor, create_and_start_event_loop
d = float(sys.argv[1])
fd = os.open(sys.argv[2], os.O_WRONLY | os.O_APPEND | os.O_CREAT)  # io may be gone while finalizing; os.write is not
loop, stop_loop, loop_thread = create_and_start_event_loop()
assert DaemonThreadPoolExecutor.install(loop) is None
started = threading.Event()

def job(mono=time.monotonic, sleep=time.sleep, w=os.write):
    w(fd, b'job %r\n' % mono())
    started.set()
    sleep(d)  # releases the GIL; wakes while the interpreter finalizes, and must then end its thread quietly

class Slow:  # deleted while the interpreter finalizes (see below); holds finalization open for 0.6 s
    def __del__(self, mono=time.monotonic, sleep=time.sleep, w=os.write, finalizing=sys.is_finalizing):
        t0 = mono()
        now = finalizing()
        sleep(0.6)
        w(fd, b'del %r %r %d\n' % (t0, mono(), now))

import types
hold = types.ModuleType('close_exit_hold')  # a module of its own: cleared while the interpreter finalizes (a global
hold.holder = Slow()                        # of __main__ was not: the running job's frame keeps __main__'s globals)
sys.modules['close_exit_hold'] = hold
del hold
loop.call_soon_threadsafe(loop.run_in_executor, None, job)
started.wait(10)
loop.call_soon_threadsafe(stop_loop.set_result, 1)
loop_thread.join(timeout=1)
sys.exit(0)
'''


class TestTheEndWithAWorkerWaking(unittest.TestCase):
    """E15: a daemon worker whose blocking call returns while the interpreter finalizes ends its thread quietly
    (CPython 3.11: take_gil checks _PyThreadState_MustExit first, ceval_gil.h:200-207; the image's Python here):
    exit code 0, no signal, for every offset of the sweep, and the wake-ups fell inside finalization."""

    def test_the_sweep(self):
        inside = 0
        for d in (0.15, 0.25, 0.35, 0.45):
            with tempfile.TemporaryDirectory() as tmp:
                out = os.path.join(tmp, 'times')
                p = subprocess.run([sys.executable, '-c', _END_SCRIPT, str(d), out, ROOT],
                                   capture_output=True, timeout=60)
                self.assertEqual(0, p.returncode, (d, p.stderr.decode(errors='replace')[-2000:]))
                rows = dict((r.split(' ', 1)[0], r.split(' ')[1:]) for r in open(out).read().splitlines())
                wake = float(rows['job'][0]) + d
                del0, del1, finalizing = rows['del']
                self.assertEqual('1', finalizing, d)  # the __del__ ran while the interpreter was finalizing
                if float(del0) < wake < float(del1):
                    inside += 1
        # the cell is about wake-ups during finalization: every offset of the sweep lands inside the held window
        self.assertEqual(4, inside)


class _FakeP4aActivity:
    """p4a's android.activity as the app uses it: bind/unbind and the module's own list `_callbacks` of listeners,
    each holding the Python `callback` it calls (python-for-android, android/activity.py)"""

    def __init__(self, unbind_raises=()):
        self._callbacks = {'on_new_intent': [], 'on_activity_result': []}
        self.unbind_raises = set(unbind_raises)

    def bind(self, **kwargs):
        for event, callback in kwargs.items():
            self._callbacks[event].append(types.SimpleNamespace(callback=callback))

    def unbind(self, **kwargs):
        for event, callback in kwargs.items():
            if event in self.unbind_raises:
                raise RuntimeError('jnius')
            for listener in self._callbacks[event][:]:
                if listener.callback == callback:
                    self._callbacks[event].remove(listener)

    def bound(self):
        return sorted(event for event, listeners in self._callbacks.items() for _ in listeners)


def _app_activity():
    """the listeners the app binds on the phone: qeapp's on_new_intent (always)"""
    activity = _FakeP4aActivity()
    activity.bind(on_new_intent=lambda intent: None)
    return activity


class _FakeCloseExit:
    """stands for org.electrum.launch.CloseExit; records calls, whether the daemon had stopped at the leave, and the
    activity listeners still bound then"""

    def __init__(self, daemon, left='left', gone='stopped after 1200 ms', leave_raises=None, activity=None):
        self.daemon, self.left, self.gone, self.leave_raises = daemon, left, gone, leave_raises
        self.activity = activity
        self.calls = []
        self.bound_at_leave = None

    def leave(self):
        self.calls.append(('leave', self.daemon._stopped_event.is_set()))
        self.bound_at_leave = self.activity.bound() if self.activity else None
        if self.leave_raises:
            raise self.leave_raises
        return self.left

    def awaitGone(self, bound_ms):
        self.calls.append(('awaitGone', bound_ms))
        return self.gone


def _daemon(stopped: bool):
    event = threading.Event()
    if stopped:
        event.set()
    return types.SimpleNamespace(_stopped_event=event,
                                 gui_object=types.SimpleNamespace(main_loop_ended=time.monotonic()))


UNBOUND_LINE = 'closing: activity listeners unbound: on_new_intent'


class TestLeaveTheScreen(unittest.TestCase):
    """C1, C6, E14, E18: leave_android_screen takes the activity listeners away once the stop is over (or given up on),
    leaves only after the daemon stopped, waits after a real leave only, never raises."""

    logger = get_logger('electrum.gui.qml')

    def test_leaves_after_a_stop_that_ends_later(self):
        # another caller's stop() is still running when run_gui returns: the leave waits for its end
        daemon = _daemon(stopped=False)
        activity = _app_activity()
        java = _FakeCloseExit(daemon, activity=activity)
        threading.Timer(0.2, daemon._stopped_event.set).start()
        with self.assertLogs(self.logger, level='INFO') as logs:
            qml_gui.leave_android_screen(daemon, close_exit=java, android_activity=activity)
        self.assertEqual([('leave', True), ('awaitGone', 2500)], java.calls)
        self.assertEqual([], java.bound_at_leave)  # E18: no listener left when the window leaves
        self.assertEqual(2, len(logs.records))
        self.assertEqual(UNBOUND_LINE, logs.records[0].getMessage())
        self.assertRegex(logs.records[1].getMessage(),
                         r'^closing: the daemon stopped \d+ ms after the main loop ended, the window: left, '
                         r'stopped after 1200 ms$')

    def test_no_leave_when_the_stop_does_not_end(self):
        daemon = _daemon(stopped=False)
        activity = _app_activity()
        java = _FakeCloseExit(daemon, activity=activity)
        with mock.patch.object(qml_gui, 'STOP_WAIT_S', 0.05), self.assertLogs(self.logger, level='INFO') as logs:
            qml_gui.leave_android_screen(daemon, close_exit=java, android_activity=activity)
        self.assertEqual([], java.calls)
        self.assertEqual([], activity.bound())  # E18: also on this path
        self.assertEqual([UNBOUND_LINE, 'closing: the daemon did not stop within 0.05 s, the window stays'],
                         [r.getMessage() for r in logs.records])

    def test_no_wait_without_a_leave(self):
        for left in ('not shown', 'failed: java.lang.IllegalStateException'):
            daemon = _daemon(stopped=True)
            activity = _app_activity()
            java = _FakeCloseExit(daemon, left=left, activity=activity)
            with self.assertLogs(self.logger, level='INFO') as logs:
                qml_gui.leave_android_screen(daemon, close_exit=java, android_activity=activity)
            self.assertEqual([('leave', True)], java.calls, left)
            self.assertTrue(logs.records[-1].getMessage().endswith(f'the window: {left}'), left)

    def test_a_failure_of_the_java_side_does_not_escape(self):
        daemon = _daemon(stopped=True)
        activity = _app_activity()
        java = _FakeCloseExit(daemon, leave_raises=RuntimeError('jnius'), activity=activity)
        with self.assertLogs(self.logger, level='INFO') as logs:
            try:
                qml_gui.leave_android_screen(daemon, close_exit=java, android_activity=activity)
            except Exception as e:
                self.fail(f'the failure escaped: {e!r}')
        self.assertEqual([('leave', True)], java.calls)
        self.assertEqual([UNBOUND_LINE, 'closing: the window could not leave the screen: RuntimeError: jnius'],
                         [r.getMessage() for r in logs.records])

    def test_the_bounds(self):
        # plan v2 D2': 15 s for the stop, 2500 ms for the stop of the activity after the leave
        self.assertEqual(15, qml_gui.STOP_WAIT_S)
        self.assertEqual(2500, qml_gui.GONE_BOUND_MS)


class TestUnbindActivityListeners(unittest.TestCase):
    """E18: every listener the process bound with p4a's android.activity is taken away; each unbind on its own; one
    line; never raises."""

    logger = get_logger('electrum.gui.qml')

    def test_every_bound_listener_goes(self):
        activity = _FakeP4aActivity()
        activity.bind(on_new_intent=lambda intent: None)
        activity.bind(on_activity_result=lambda request, result, intent: None)  # a biometric prompt open
        with self.assertLogs(self.logger, level='INFO') as logs:
            qml_gui.unbind_android_activity_listeners(activity)
        self.assertEqual([], activity.bound())
        self.assertEqual(['closing: activity listeners unbound: on_new_intent, on_activity_result'],
                         [r.getMessage() for r in logs.records])

    def test_one_failure_does_not_keep_the_others(self):
        activity = _FakeP4aActivity(unbind_raises=['on_new_intent'])
        activity.bind(on_new_intent=lambda intent: None)
        activity.bind(on_activity_result=lambda request, result, intent: None)
        with self.assertLogs(self.logger, level='INFO') as logs:
            try:
                qml_gui.unbind_android_activity_listeners(activity)
            except Exception as e:
                self.fail(f'the failure escaped: {e!r}')
        self.assertEqual(['on_new_intent'], activity.bound())
        self.assertEqual(['closing: activity listeners unbound: on_activity_result; not unbound: on_new_intent '
                          '(RuntimeError: jnius)'], [r.getMessage() for r in logs.records])

    def test_nothing_bound(self):
        with self.assertLogs(self.logger, level='INFO') as logs:
            qml_gui.unbind_android_activity_listeners(_FakeP4aActivity())
        self.assertEqual(['closing: activity listeners unbound: none'], [r.getMessage() for r in logs.records])

    def test_no_p4a_module(self):
        # off the phone there is no `android` module: one line, no exception
        with self.assertLogs(self.logger, level='INFO') as logs:
            try:
                qml_gui.unbind_android_activity_listeners()
            except Exception as e:
                self.fail(f'the failure escaped: {e!r}')
        self.assertEqual(1, len(logs.records))
        self.assertTrue(logs.records[0].getMessage().startswith('closing: the activity listeners could not be read: '))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


def _brace_block(code: str, start: int) -> str:
    """the text from `start` to the brace that closes the first '{' at or after it"""
    i = code.index('{', start)
    depth = 0
    for j in range(i, len(code)):
        if code[j] == '{':
            depth += 1
        elif code[j] == '}':
            depth -= 1
            if depth == 0:
                return code[start:j + 1]
    raise ValueError('unbalanced')


class TestCloseExitLinters(unittest.TestCase):
    """linter: C9 (the executor sites of electrum/), C10 (CloseExit.java, LaunchMotion.java), C11 (run_electrum)."""

    JAVA_DIR = ('electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'launch')

    def test_the_executor_sites(self):
        # C9: every place in electrum/ that makes an executor or gives it a job. The default executor's jobs are
        # cut by the end of the process: lnrater only reads memory; lnworker.maintain_db only queues requests for
        # the SQL thread (sql_db.py), which is not a daemon and is joined as before. The other executors are their
        # own and keep the interpreter's join. A new site turns this cell red and asks whether its job writes.
        found = []
        pattern = re.compile(r'run_in_executor\(|to_thread\(|ThreadPoolExecutor\(|ProcessPoolExecutor\(|\.submit\(')
        for top, dirs, files in os.walk(os.path.join(ROOT, 'electrum')):
            dirs[:] = [x for x in dirs if x not in ('tests', '__pycache__')]
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(top, name)
                rel = os.path.relpath(path, ROOT)
                with open(path, encoding='utf-8') as f:
                    for line in f:
                        for m in pattern.finditer(line):
                            found.append((rel, m.group(0)))
        self.assertEqual(sorted([
            ('electrum/lnrater.py', 'run_in_executor('),            # default executor: reads memory
            ('electrum/lnworker.py', 'to_thread('),                 # default executor: queues SQL requests
            ('electrum/util.py', 'ThreadPoolExecutor('),            # DaemonThreadPoolExecutor(...ThreadPoolExecutor)
            ('electrum/util.py', 'ThreadPoolExecutor('),            # its probe, no thread
            ('electrum/util.py', 'ProcessPoolExecutor('),           # nostr proof of work, own executor
            ('electrum/util.py', 'run_in_executor('),               # ... its jobs
            ('electrum/plugin.py', 'ThreadPoolExecutor('),          # hardware wallets, own executor
            ('electrum/plugin.py', '.submit('),
            ('electrum/plugin.py', '.submit('),
            ('electrum/gui/qt/wizard/wizard.py', '.submit('),       # not an executor (the desktop wizard)
            ('electrum/gui/qt/wizard/wizard.py', '.submit('),
            ('electrum/gui/qml/qeqr.py', 'ThreadPoolExecutor('),    # QR decoding, own executor
            ('electrum/gui/qml/qeqr.py', '.submit('),
            ('electrum/gui/qml/qeqr.py', '.submit('),
        ]), sorted(found))

    def test_the_entries_from_java_into_python(self):
        # E18: the listeners p4a's android.activity calls Python through are bound only here, and
        # unbind_android_activity_listeners takes every one of its two events away; no other way for Java to call the
        # app's Python (a PythonJavaClass, a lifecycle callback) exists in electrum/. A new one turns this cell red: it
        # would call into a finalizing Python when an intent reaches the closing process.
        found = []
        pattern = re.compile(r'activity\.bind\(\w+=|PythonJavaClass|java_method|register_activity_lifecycle_callbacks')
        for top, dirs, files in os.walk(os.path.join(ROOT, 'electrum')):
            dirs[:] = [x for x in dirs if x not in ('tests', '__pycache__')]
            for name in files:
                if name.endswith('.py'):
                    rel = os.path.relpath(os.path.join(top, name), ROOT)
                    with open(os.path.join(top, name), encoding='utf-8') as f:
                        found += [(rel, m.group(0)) for line in f for m in pattern.finditer(line)]
        self.assertEqual(sorted([('electrum/gui/qml/qeapp.py', 'activity.bind(on_new_intent='),
                                 ('electrum/gui/qml/qebiometrics.py', 'activity.bind(on_activity_result=')]),
                         sorted(found))
        code = _read('electrum', 'gui', 'qml', '__init__.py')
        self.assertIn("for event in ('on_new_intent', 'on_activity_result')", code)

    def test_close_exit_java(self):
        # C10, E9, E14
        code = _read(*self.JAVA_DIR, 'CloseExit.java')
        self.assertIn('public final class CloseExit implements Application.ActivityLifecycleCallbacks {', code)
        self.assertEqual(['android.app.Activity', 'android.app.Application', 'android.os.Bundle',
                          'android.os.SystemClock', 'android.util.Log', 'org.kivy.android.PythonActivity'],
                         re.findall(r'^import ([\w.]+);', code, re.M))
        leave = _brace_block(code, code.index('public static String leave() {'))
        gone = _brace_block(code, code.index('public static String awaitGone(long boundMs) {'))
        started = _brace_block(code, code.index('public void onActivityStarted(Activity activity) {'))
        stopped = _brace_block(code, code.index('public void onActivityStopped(Activity activity) {'))
        for name, body in (('leave', leave), ('awaitGone', gone), ('started', started), ('stopped', stopped)):
            self.assertTrue(body.split('{', 1)[1].lstrip().startswith('try {'), name)
            self.assertIn('catch (Throwable e)', body, name)
        # E14: the stops are counted at the leave, before the move is posted; the move only in leave's runnable
        self.assertIn('stopsAtLeave = stops;', leave)
        self.assertIn('activity.runOnUiThread(', leave)
        self.assertLess(leave.index('stopsAtLeave = stops;'), leave.index('activity.runOnUiThread('))
        self.assertEqual(1, code.count('moveTaskToBack('))
        self.assertIn('activity.moveTaskToBack(true);', leave[leave.index('activity.runOnUiThread('):])
        self.assertIn('return "not shown";', leave)
        # the wait: for a stop after the leave, bounded
        self.assertIn('while (stops <= stopsAtLeave) {', gone)
        self.assertIn('LOCK.wait(rest);', gone)
        self.assertIn('return "bound " + boundMs + " ms";', gone)
        self.assertIn('LOCK.notifyAll();', stopped)
        for body in (started, stopped):
            self.assertIn('if (!(activity instanceof PythonActivity))', body)
        # every write of the shared counts under the lock
        spans = [(m.start(), m.start() + len(_brace_block(code, m.start())))
                 for m in re.finditer(r'synchronized \(LOCK\) \{', code)]
        writes = [m for m in re.finditer(r'(?<!static long )\b(started\+\+|started--|stops\+\+|stopsAtLeave = |'
                                         r'shown = )', code)]
        self.assertEqual(['stopsAtLeave = ', 'started++', 'shown = ', 'started--', 'shown = ', 'stops++'],
                         [m.group(0) for m in writes])
        for m in writes:
            self.assertTrue(any(a <= m.start() < b for a, b in spans), m.group(0))

    def test_launch_motion_registers_close_exit(self):
        code = _read(*self.JAVA_DIR, 'LaunchMotion.java')
        on_create = _brace_block(code, code.index('public boolean onCreate() {'))
        reg = 'registerActivityLifecycleCallbacks(new CloseExit());'
        self.assertEqual(1, on_create.count(reg))
        tries = [_brace_block(on_create, m.start()) for m in re.finditer(r'try \{', on_create)]
        own = [t for t in tries if reg in t]
        self.assertEqual(1, len(own))
        self.assertNotIn('new ExitMotion()', own[0])
        self.assertNotIn('registerActivityLifecycleCallbacks(this)', own[0])

    def test_run_electrum(self):
        # C11: installed on Android right after the app's loop is made; the leave only after a normal run_gui, on
        # Android, before sys_exit(0); the failure branch as before
        code = _read('run_electrum')
        self.assertIn('    loop, stop_loop, loop_thread = create_and_start_event_loop()\n'
                      '    if is_android:\n'
                      '        # BR-110: a name lookup of the default executor must not hold the end of the app'
                      ' (logged in handle_cmd)\n'
                      "        android_default_executor = DaemonThreadPoolExecutor.install(loop) or 'daemon workers'\n",
                      code)
        self.assertEqual(1, code.count('DaemonThreadPoolExecutor.install('))
        self.assertIn("            try:\n"
                      "                d.run_gui()\n"
                      "            except BaseException as e:\n"
                      "                _logger.exception('daemon.run_gui errored')\n"
                      "                sys_exit(1)\n"
                      "            else:\n"
                      "                if is_android:\n", code)
        branch = code[code.index("            else:\n                if is_android:\n"):]
        branch = branch[:branch.index('                sys_exit(0)\n') + len('                sys_exit(0)\n')]
        self.assertIn('leave_android_screen(d)', branch)
        self.assertEqual(1, code.count('leave_android_screen(d)'))
