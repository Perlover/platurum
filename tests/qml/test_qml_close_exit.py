"""Platurum, Android: the closing app ends promptly and leaves the screen before its process ends (track close-exit,
BR-110 and BR-106; plan v2 + edits E11-E17 of its check).

Two parts of the change are measured here:
- asyncio's default executor with daemon workers (electrum.util.DaemonThreadPoolExecutor, installed by run_electrum on
  Android): a name lookup of that executor no longer holds the end of the process, and a job of it cannot write a
  wallet file;
- leave_android_screen (electrum/gui/qml/__init__.py): after the daemon has stopped, the window leaves the screen
  (org.electrum.launch.CloseExit, faked here) before run_electrum ends the process;
- track exit-anim (BR-103, BR-118, plan v2 D2b + edit E13 of its check): on every way out of leave_android_screen the
  last call into the Java class is quiet(500) (the moving mark stops before the process ends), its answer in the last
  log line; quiet_android_screen never raises.

Behaviour cells run the real event loop of the app (util.create_and_start_event_loop), real threads, a real JsonDB and,
for the end of the interpreter, a subprocess. Their expected values are literals of the plan (2500 for the wait after
the leave, the reason strings of the Java class, the thread name prefix 'asyncio'), never read from the code under
test. A cell waits for an event with a hang guard only; what it asserts is state at return or the recorded calls.

TestCloseExitLinters is a linter: it reads run_electrum, CloseExit.java, LaunchMotion.java and the Python sources of
electrum/ as text. It is not behaviour coverage (the Java runs only on the device: the track's device runs).
"""
import asyncio
import concurrent.futures
import concurrent.futures.thread
import hashlib
import importlib.util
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


# BR-640 (review B I3): Lib/concurrent/futures/thread.py of the Python-3.14.10.tgz the python3 recipe pins (sha512
# 78e34663…), recorded byte for byte with its sha256 (tests/fixtures_android/README.md)
CPYTHON_3_14_THREAD = os.path.join(ROOT, 'tests', 'fixtures_android', 'cpython-3.14.10', 'thread.py')
CPYTHON_3_14_THREAD_SHA256 = '7f95079dda8064cd372c9c0ea60c7e172b34c8f2aa0c3d9213e85b8584aa033c'


def _load_thread_module(path):
    """the file as a module of its own (not concurrent.futures.thread; its `from concurrent.futures import _base` is this
    Python's). Its ThreadPoolExecutor() asks os.process_cpu_count, which Python 3.13 added: on an older Python the
    module's `os` answers it with os.cpu_count"""
    spec = importlib.util.spec_from_file_location('platurum_test_cpython_thread', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.os = types.SimpleNamespace(process_cpu_count=getattr(os, 'process_cpu_count', os.cpu_count))
    return module


def _on_thread_pool(module):
    """DaemonThreadPoolExecutor's own functions — their code objects as they are — in a class of the same body whose
    base is `module`.ThreadPoolExecutor and whose global `concurrent.futures` is `module`'s pool (electrum.util's other
    globals kept; super() bound to the new class)"""
    pool = types.SimpleNamespace(futures=types.SimpleNamespace(thread=module, ThreadPoolExecutor=module.ThreadPoolExecutor))
    g = dict(vars(util), concurrent=pool)
    cell = types.CellType()
    body = {}
    for name, value in vars(DaemonThreadPoolExecutor).items():
        if name in ('__dict__', '__weakref__'):
            continue
        wrap = type(value) if isinstance(value, (classmethod, staticmethod)) else None
        f = value.__func__ if wrap else value
        if isinstance(f, types.FunctionType):
            assert set(f.__code__.co_freevars) <= {'__class__'}, f.__code__.co_freevars
            nf = types.FunctionType(f.__code__, g, f.__name__, f.__defaults__,
                                    tuple(cell for _ in f.__code__.co_freevars) or None)
            nf.__kwdefaults__, nf.__qualname__, nf.__doc__ = f.__kwdefaults__, f.__qualname__, f.__doc__
            value = wrap(nf) if wrap else nf
        body[name] = value
    cls = type(DaemonThreadPoolExecutor.__name__, (module.ThreadPoolExecutor,), body)
    cell.cell_contents = cls
    return cls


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

    def test_two_blocked_jobs_run_at_once(self):
        # review B-3: as wide as the stock executor, at least two workers: a second name lookup does not wait for a
        # first one that blocks (with one worker the second job never starts while the first blocks)
        loop, stop_loop, loop_thread = _app_loop()
        blocker = threading.Event()
        try:
            self.assertIsNone(DaemonThreadPoolExecutor.install(loop))
            names, both = [], threading.Barrier(3)

            def job():
                names.append(threading.current_thread().name)
                try:
                    both.wait(HANG_GUARD / 2)
                except threading.BrokenBarrierError:
                    pass
                blocker.wait(HANG_GUARD)

            for _ in range(2):
                asyncio.run_coroutine_threadsafe(self._submit(loop, job), loop).result(HANG_GUARD)
            try:
                both.wait(HANG_GUARD / 2)  # hang guard only: returns when both jobs run
            except threading.BrokenBarrierError:
                pass
            self.assertEqual(['asyncio_0', 'asyncio_1'], sorted(names))
        finally:
            blocker.set()
            _end_loop_like_sys_exit(loop, stop_loop, loop_thread)
            loop_thread.join(HANG_GUARD)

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

    def test_the_thread_pool_of_cpython_3_14(self):
        # BR-640 (track android-490, plan v3 D2a; review B I3): the thread pool of the phone's Python is the REAL
        # Lib/concurrent/futures/thread.py of the pinned Python-3.14.10.tgz (tests/fixtures_android/README.md: its
        # `_worker(executor_reference, ctx, work_queue)`, `_create_worker_context` set on each EXECUTOR in __init__, not on
        # the class, `submit()` calling `_adjust_thread_count`), loaded as a module of its own on this image's Python;
        # DaemonThreadPoolExecutor's own code runs on it (_on_thread_pool). Installed, it runs a job through that file's
        # real worker on a daemon thread named asyncio_0, which the module's exit join does not know. The loop is a
        # stand-in: this Python's asyncio accepts only its own ThreadPoolExecutor as the default executor
        with open(CPYTHON_3_14_THREAD, 'rb') as f:
            self.assertEqual(CPYTHON_3_14_THREAD_SHA256, hashlib.sha256(f.read()).hexdigest())
        pool = _load_thread_module(CPYTHON_3_14_THREAD)
        cls = _on_thread_pool(pool)
        loop = types.SimpleNamespace(_default_executor=None)
        loop.set_default_executor = lambda executor: setattr(loop, '_default_executor', executor)
        got = {'install': cls.install(loop)}
        executor = loop._default_executor
        threads = []
        try:
            try:
                got['job'] = executor.submit(lambda: threads.append(threading.current_thread()) or 'ran').result(HANG_GUARD)
            except Exception as e:  # e.g. an AttributeError of submit(), or the hang guard's TimeoutError: compared below
                got['job'] = repr(e)
            got['workers'] = [(t.name, t.daemon, t in pool._threads_queues) for t in threads]
            # the real worker, its queue empty again, reports itself idle through the executor its weak reference names
            got['worker idle'] = executor is not None and executor._idle_semaphore.acquire(timeout=HANG_GUARD)
            self.assertEqual({'install': None, 'job': 'ran', 'workers': [('asyncio_0', True, False)], 'worker idle': True},
                             got)
        finally:
            if executor is not None:
                executor.shutdown(wait=True)  # wakes the worker, never waits
                for t in list(executor._threads):
                    t.join(HANG_GUARD)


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

def job(sleep=time.sleep, w=os.write):
    w(fd, b'job\n')
    started.set()
    sleep(d)  # releases the GIL; wakes while the interpreter finalizes, and must then end its thread quietly
    w(fd, b'after\n')  # Python after the wake-up: never while the interpreter finalizes

class Slow:  # deleted while the interpreter finalizes (see below); holds finalization open for a second
    def __del__(self, sleep=time.sleep, w=os.write, listdir=os.listdir, finalizing=sys.is_finalizing):
        before = len(listdir('/proc/self/task'))
        now = finalizing()
        sleep(1.0)
        w(fd, b'del %d %d %d\n' % (now, before, len(listdir('/proc/self/task'))))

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
    """E15: a daemon worker whose blocking call returns while the interpreter finalizes ends its thread quietly:
    exit code 0, no signal, for every offset of the sweep. Observed, not computed: while finalization is held open
    by a __del__, the process loses exactly the worker's thread (/proc/self/task before and after the hold), and the
    worker runs no Python after its wake-up (its line after the sleep is never written). Runs the Python of the
    image that runs the cells; this cell does not run the phone's CPython. On 3.11 (the phone's up to 1.4.1) take_gil
    checks _PyThreadState_MustExit first (ceval_gil.h:200-207 of the 3.11.16 source in the p4a build tree), and review B
    of track close-exit ran the same probe with p4a's hostpython 3.11.16: the threads went from two to one there too.
    BR-640 (track android-490, plan v3 D2b): CPython 3.14, the phone's from 1.4.2, HANGS a thread that wakes while the
    interpreter finalizes instead of ending it (gh-87135): the same mechanism, with this script's executor class taken
    from electrum/util.py and run on p4a's hostpython 3.14.10 (.track/probe-314-d2.txt of the track, 19.12.2026), printed
    `del 1 2 2` and exit code 0 for every offset of the sweep, twice — the worker's thread stays until the process ends,
    still running no Python after its wake-up. A measure of the stdlib on the phone's Python, not a cell: this cell's
    literal stays the image's (3.12)."""

    def test_the_sweep(self):
        for d in (0.3, 0.45, 0.6, 0.75):
            with tempfile.TemporaryDirectory() as tmp:
                out = os.path.join(tmp, 'lines')
                p = subprocess.run([sys.executable, '-c', _END_SCRIPT, str(d), out, ROOT],
                                   capture_output=True, timeout=60)
                self.assertEqual(0, p.returncode, (d, p.stderr.decode(errors='replace')[-2000:]))
                with open(out) as f:
                    lines = f.read().splitlines()
                # the job started; the __del__ ran while finalizing (1), with the main thread and the worker (2),
                # and after the hold only the main thread was left (1); the job wrote nothing after its sleep
                self.assertEqual(['job', 'del 1 2 1'], lines, d)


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

    def __init__(self, daemon, left='left', gone='stopped after 1200 ms', leave_raises=None, activity=None,
                 quiet_raises=None):
        self.daemon, self.left, self.gone, self.leave_raises = daemon, left, gone, leave_raises
        self.quiet_raises = quiet_raises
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

    def quiet(self, bound_ms):
        self.calls.append(('quiet', bound_ms))
        if self.quiet_raises:
            raise self.quiet_raises
        return 'quiet'


def _daemon(stopped: bool):
    event = threading.Event()
    if stopped:
        event.set()
    return types.SimpleNamespace(_stopped_event=event,
                                 gui_object=types.SimpleNamespace(main_loop_ended=time.monotonic()))


UNBOUND_LINE = 'closing: activity listeners unbound: on_new_intent'


class TestLeaveTheScreen(unittest.TestCase):
    """C1, C6, E14, E18: leave_android_screen takes the activity listeners away once the stop is over (or given up on),
    leaves only after the daemon stopped, waits after a real leave only, never raises. Track exit-anim (plan v2 D2b):
    on every branch its last call into the Java class is quiet(500), whose answer ends the last line."""

    logger = get_logger('electrum.gui.qml')

    def test_leaves_after_a_stop_that_ends_later(self):
        # another caller's stop() is still running when run_gui returns: the leave waits for its end
        daemon = _daemon(stopped=False)
        activity = _app_activity()
        java = _FakeCloseExit(daemon, activity=activity)
        threading.Timer(0.2, daemon._stopped_event.set).start()
        with self.assertLogs(self.logger, level='INFO') as logs:
            qml_gui.leave_android_screen(daemon, close_exit=java, android_activity=activity)
        self.assertEqual([('leave', True), ('awaitGone', 2500), ('quiet', 500)], java.calls)
        self.assertEqual([], java.bound_at_leave)  # E18: no listener left when the window leaves
        self.assertEqual(2, len(logs.records))
        self.assertEqual(UNBOUND_LINE, logs.records[0].getMessage())
        self.assertRegex(logs.records[1].getMessage(),
                         r'^closing: the daemon stopped \d+ ms after the main loop ended, the window: left, '
                         r'stopped after 1200 ms; the mark: quiet$')

    def test_no_leave_when_the_stop_does_not_end(self):
        daemon = _daemon(stopped=False)
        activity = _app_activity()
        java = _FakeCloseExit(daemon, activity=activity)
        with mock.patch.object(qml_gui, 'STOP_WAIT_S', 0.05), self.assertLogs(self.logger, level='INFO') as logs:
            qml_gui.leave_android_screen(daemon, close_exit=java, android_activity=activity)
        self.assertEqual([('quiet', 500)], java.calls)
        self.assertEqual([], activity.bound())  # E18: also on this path
        self.assertEqual([UNBOUND_LINE,
                          'closing: the daemon did not stop within 0.05 s, the window stays; the mark: quiet'],
                         [r.getMessage() for r in logs.records])

    def test_no_wait_without_a_leave(self):
        for left in ('not shown', 'failed: java.lang.IllegalStateException'):
            daemon = _daemon(stopped=True)
            activity = _app_activity()
            java = _FakeCloseExit(daemon, left=left, activity=activity)
            with self.assertLogs(self.logger, level='INFO') as logs:
                qml_gui.leave_android_screen(daemon, close_exit=java, android_activity=activity)
            self.assertEqual([('leave', True), ('quiet', 500)], java.calls, left)
            self.assertTrue(logs.records[-1].getMessage().endswith(f'the window: {left}; the mark: quiet'), left)

    def test_a_failure_of_the_java_side_does_not_escape(self):
        daemon = _daemon(stopped=True)
        activity = _app_activity()
        java = _FakeCloseExit(daemon, leave_raises=RuntimeError('jnius'), activity=activity)
        with self.assertLogs(self.logger, level='INFO') as logs:
            try:
                qml_gui.leave_android_screen(daemon, close_exit=java, android_activity=activity)
            except Exception as e:
                self.fail(f'the failure escaped: {e!r}')
        self.assertEqual([('leave', True), ('quiet', 500)], java.calls)
        self.assertEqual([UNBOUND_LINE, 'closing: the window could not leave the screen: RuntimeError: jnius',
                          'closing: the mark: quiet'],
                         [r.getMessage() for r in logs.records])

    def test_quiet_after_a_leave_that_reached_its_bound(self):
        # plan v2 D2b: the activity did not stop after the leave (a relaunch, a refused move): the band is stopped
        # before the process ends
        daemon = _daemon(stopped=True)
        activity = _app_activity()
        java = _FakeCloseExit(daemon, gone='bound 2500 ms', activity=activity)
        with self.assertLogs(self.logger, level='INFO') as logs:
            qml_gui.leave_android_screen(daemon, close_exit=java, android_activity=activity)
        self.assertEqual([('leave', True), ('awaitGone', 2500), ('quiet', 500)], java.calls)
        self.assertTrue(logs.records[-1].getMessage().endswith('the window: left, bound 2500 ms; the mark: quiet'))

    def test_a_failing_quiet_does_not_escape(self):
        # plan v2 D2b: "never raises"; the failure is the answer in the line
        for left in ('left', 'not shown'):
            daemon = _daemon(stopped=True)
            activity = _app_activity()
            java = _FakeCloseExit(daemon, left=left, activity=activity, quiet_raises=RuntimeError('jnius'))
            with self.assertLogs(self.logger, level='INFO') as logs:
                try:
                    qml_gui.leave_android_screen(daemon, close_exit=java, android_activity=activity)
                except Exception as e:
                    self.fail(f'the failure escaped: {e!r}')
            self.assertEqual('quiet', java.calls[-1][0], left)
            self.assertTrue(logs.records[-1].getMessage().endswith('; the mark: failed: RuntimeError: jnius'), left)
            self.assertEqual(1, sum(1 for c in java.calls if c[0] == 'quiet'), left)

    def test_quiet_android_screen(self):
        # plan v2 D2b: the bound is 500 ms; the Java class's answer comes back as it is; no Java class (off Android,
        # jnius missing) is an answer, not an exception
        java = _FakeCloseExit(_daemon(stopped=True))
        self.assertEqual('quiet', qml_gui.quiet_android_screen(java))
        self.assertEqual([('quiet', 500)], java.calls)
        self.assertEqual(500, qml_gui.QUIET_BOUND_MS)
        with mock.patch.dict(sys.modules, {'jnius': None}):
            answer = qml_gui.quiet_android_screen()
        self.assertTrue(answer.startswith('failed: ModuleNotFoundError: import of jnius halted'), answer)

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
    """linter: C9 (the executor sites of electrum/), C10 (CloseExit.java, LaunchMotion.java), C11 (run_electrum);
    track exit-anim plan v2: X2 (the band stops before the stop is counted), X3 (the restart: `ending` first in
    leave(), the kill only after the fresh start, once), X4 (the Android version guards), E13 (`ended` written on
    Python's thread before the post); track intent-replay (review A1): the condition of the pre-resume kill."""

    JAVA_DIR = ('electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'launch')

    def test_the_executor_sites(self):
        # C9: every place in electrum/ that makes an executor or gives it a job, aiorpcx's run_in_thread (it is
        # loop.run_in_executor(None, ...)) and asyncio's getaddrinfo included. The default executor's jobs are cut by
        # the end of the process, and none of them writes a file: lnrater only reads memory; lnworker.maintain_db and
        # the gossip jobs change channel_db in memory and queue requests for the SQL thread (sql_db.py), which is not
        # a daemon and is joined as before (the gossip database, never a wallet file); the wallet's address
        # derivation changes the wallet db in memory only (written by save_db, not on the executor; derived again
        # at the next start); route finding reads memory; a name lookup writes nothing. The other executors are
        # their own and keep the interpreter's join. A new site turns this cell red and asks whether its job writes.
        found = []
        pattern = re.compile(r'run_in_executor\(|to_thread\(|ThreadPoolExecutor\(|ProcessPoolExecutor\(|\.submit\(|'
                             r'run_in_thread\(|\.getaddrinfo\(')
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
            ('electrum/lnworker.py', '.getaddrinfo('),              # default executor: add_peer's name lookup
            ('electrum/lnworker.py', 'run_in_thread('),             # gossip: channels absent from peers -> SQL queue
            ('electrum/lnworker.py', 'run_in_thread('),             # gossip: channel announcements -> SQL queue
            ('electrum/lnworker.py', 'run_in_thread('),             # gossip: node announcements -> SQL queue
            ('electrum/lnworker.py', 'run_in_thread('),             # gossip: channel updates -> SQL queue
            ('electrum/lnworker.py', 'run_in_thread('),             # gossip: orphaned channels forgotten -> SQL queue
            ('electrum/lnworker.py', 'run_in_thread('),             # route finding: reads memory
            ('electrum/lnworker.py', 'run_in_thread('),  # the same for a part given back, over its way (BR-780): reads memory
            ('electrum/lnworker.py', 'run_in_thread('),  # route finding to a blinded path's introduction node: reads memory
            ('electrum/wallet.py', 'run_in_thread('),               # address derivation (the synchronize loop)
            ('electrum/wallet.py', 'run_in_thread('),               # address derivation (adb up to date)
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
            ('electrum/gui/qml/qechannelbackup.py', '.submit('),  # not an executor: a place writer's slot (BR-259)
        ]), sorted(found))

    def test_the_entries_from_java_into_python(self):
        # E18: every way for Java to call the app's Python, found in electrum/. A new one turns this cell red: it
        # could call into a finalizing Python when it reaches the closing process (an intent did: SIGABRT).
        # - the listeners of p4a's android.activity: taken away by unbind_android_activity_listeners, both events;
        # - p4a's permission callback (android.permissions): its Java object, added to the activity at the first
        #   request, is never removed (PythonActivity has no removal); Java calls it only when the system's
        #   permission dialog this process opened is answered. The app asks from a Qt slot while its main loop runs,
        #   and that dialog covers the app, so neither Back nor "Close?" can be reached before it is answered.
        #   Unfalsifiable here, because only Android delivers that answer; on the device, a crash whose backtrace
        #   holds onRequestPermissionsResult would falsify it;
        # - p4a's run_on_ui_thread (android.runnable): Java calls a Python Runnable only for a call Python posted
        #   to the UI thread; the app posts from Qt slots of QML handlers while its main loop runs (the QR image's
        #   brightness, the system bars). A runnable posted before the leave runs on the UI thread's queue before the
        #   activity's onStop, which leave_android_screen waits for before the process ends. Unfalsifiable when the
        #   window did not leave (not shown, the bound, a stop that did not end) and for a QML handler that Qt might
        #   run while the interpreter finalizes, because both need Android's UI thread; on the device, a crash whose
        #   backtrace holds Runnable.run would falsify it.
        found = []
        pattern = re.compile(r'activity\.bind\(\w+=|PythonJavaClass|java_method|register_activity_lifecycle_callbacks|'
                             r'\.request_permissions?\(|@run_on_ui_thread\b|run_on_ui_thread\(')
        for top, dirs, files in os.walk(os.path.join(ROOT, 'electrum')):
            dirs[:] = [x for x in dirs if x not in ('tests', '__pycache__')]
            for name in files:
                if name.endswith('.py'):
                    rel = os.path.relpath(os.path.join(top, name), ROOT)
                    with open(os.path.join(top, name), encoding='utf-8') as f:
                        found += [(rel, m.group(0)) for line in f for m in pattern.finditer(line)]
        self.assertEqual(sorted([('electrum/gui/qml/qeapp.py', 'activity.bind(on_new_intent='),
                                 ('electrum/gui/qml/qebiometrics.py', 'activity.bind(on_activity_result='),
                                 # BR-259: the system windows of documents (SAF); unbound with every
                                 # on_activity_result listener by unbind_android_activity_listeners
                                 ('electrum/gui/qml/qesaf.py', 'activity.bind(on_activity_result='),
                                 # BR-260 (track cloud-play, plan v2 D5, E4): Google's consent window, bound lazily at
                                 # the first window (never at install), its results filtered by request code 24620;
                                 # unbound like the others by unbind_android_activity_listeners
                                 ('electrum/gui/qml/play/glue.py', 'activity.bind(on_activity_result='),
                                 ('electrum/gui/qml/qeapp.py', '.request_permission('),  # POST_NOTIFICATIONS
                                 ('electrum/gui/qml/qeapp.py', '@run_on_ui_thread'),     # screen brightness
                                 ('electrum/gui/qml/qeapp.py', 'run_on_ui_thread('),     # system bars painted
                                 ('electrum/gui/qml/qeapp.py', 'run_on_ui_thread(')]),   # system bars restored
                         sorted(found))
        code = _read('electrum', 'gui', 'qml', '__init__.py')
        self.assertIn("for event in ('on_new_intent', 'on_activity_result')", code)

    def test_close_exit_java(self):
        # C10, E9, E14
        code = _read(*self.JAVA_DIR, 'CloseExit.java')
        self.assertIn('public final class CloseExit implements Application.ActivityLifecycleCallbacks {', code)
        # classes every Android since 8 has (X4: no android.window.*, whose classes are of Android 12+)
        self.assertEqual(['android.app.Activity', 'android.app.ActivityOptions', 'android.app.Application',
                          'android.content.Intent', 'android.net.Uri', 'android.os.Build', 'android.os.Bundle',
                          'android.os.Handler',
                          'android.os.Looper', 'android.os.Process', 'android.os.SystemClock', 'android.util.Log',
                          'android.view.View', 'java.util.concurrent.CountDownLatch',
                          'java.util.concurrent.TimeUnit', 'org.kivy.android.PythonActivity'],
                         re.findall(r'^import ([\w.]+);', code, re.M))
        leave = _brace_block(code, code.index('public static String leave() {'))
        gone = _brace_block(code, code.index('public static String awaitGone(long boundMs) {'))
        started = _brace_block(code, code.index('public void onActivityStarted(Activity activity) {'))
        stopped = _brace_block(code, code.index('public void onActivityStopped(Activity activity) {'))
        resumed = _brace_block(code, code.index('public void onActivityResumed(Activity activity) {'))
        quiet = _brace_block(code, code.index('public static String quiet(long boundMs) {'))
        # intent-replay (check v2 E21): the pre-resume kill and the link's restart never throw either
        pre_resumed = _brace_block(code, code.index('public void onActivityPreResumed(Activity activity) {'))
        with_link = _brace_block(code, code.index('static boolean restartWithLink(Activity activity, String data) {'))
        for name, body in (('leave', leave), ('awaitGone', gone), ('started', started), ('stopped', stopped),
                           ('resumed', resumed), ('quiet', quiet), ('preResumed', pre_resumed),
                           ('restartWithLink', with_link)):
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
                                         r'shown = |ending = |restarted = |stoppedStart = )', code)]
        # intent-replay plan v2 D4: restartIfEnding (stoppedStart, restarted), restartWithLink (restarted after the
        # start was asked), the counts, onActivityPreResumed (restarted before the kill)
        self.assertEqual(['ending = ', 'stopsAtLeave = ', 'stoppedStart = ', 'restarted = ', 'restarted = ',
                          'started++', 'shown = ', 'started--', 'shown = ', 'stops++', 'restarted = '],
                         [m.group(0) for m in writes])
        for m in writes:
            self.assertTrue(any(a <= m.start() < b for a, b in spans), m.group(0))

    def test_the_band_stops_before_the_end(self):
        # X2: in onActivityStopped the band stops before the stop is counted (awaitGone returns on the count);
        # E13: `ended` is written once, on Python's thread, in quiet() before it posts to the UI thread, and the
        # posted runnable stops the band
        code = _read(*self.JAVA_DIR, 'CloseExit.java')
        stopped = _brace_block(code, code.index('public void onActivityStopped(Activity activity) {'))
        self.assertIn('ExitMotion.quietAll("the activity stopped");', stopped)
        self.assertLess(stopped.index('ExitMotion.quietAll('), stopped.index('stops++'))
        self.assertLess(stopped.index('ExitMotion.quietAll('), stopped.index('synchronized (LOCK)'))
        self.assertIn('static volatile boolean ended;', code)
        self.assertEqual(1, len(re.findall(r'\bended = ', code)))
        quiet = _brace_block(code, code.index('public static String quiet(long boundMs) {'))
        self.assertIn('ended = true;', quiet)
        self.assertIn('new Handler(Looper.getMainLooper()).post(', quiet)
        self.assertLess(quiet.index('ended = true;'), quiet.index('.post('))
        posted = quiet[quiet.index('.post('):]
        self.assertIn('ExitMotion.quietAll("the app ends");', posted)
        # the implementer's own mutation (0 red of 66 before this line): with a band stopped on a shown window the
        # latch is counted down by the frame commit, not at once - the runnable returns after registering it
        self.assertIn('decor.getViewTreeObserver().registerFrameCommitCallback(new Runnable() { @Override public void '
                      'run() { done.countDown(); } }); return; }', ' '.join(posted.split()))
        self.assertIn('return done.await(boundMs, TimeUnit.MILLISECONDS) ? "quiet" : "bound " + boundMs + " ms";',
                      quiet)

    def test_the_restart(self):
        # X3 (plan v2 D3, E1; plan v3 D3', E17): leave() writes `ending` first, before any return; the restart runs
        # only while ending, once (both under the lock; a resume that does nothing below Android 13 does not take the
        # one restart), from the activity's start (stoppedBefore: below Android 13 the kill only, the system restarts
        # the activity; on 13+ the start is remembered and the kill comes at pre-resume, intent-replay plan v2 D4 a)
        # and resume (the fresh start, then the kill, not when asking failed); the four kills of the class
        code = _read(*self.JAVA_DIR, 'CloseExit.java')
        leave = _brace_block(code, code.index('public static String leave() {'))
        self.assertIn('synchronized (LOCK) { ending = true;', ' '.join(leave.split()))
        self.assertLess(leave.index('ending = true;'), leave.index('return '))
        restart = _brace_block(code, code.index('private static void restartIfEnding(Activity activity, '
                                                'boolean stoppedBefore) {'))
        flat = ' '.join(restart.split())
        self.assertIn('synchronized (LOCK) { if (!ending || restarted) return; '
                      'if (!stoppedBefore && Build.VERSION.SDK_INT < 33) return; '
                      'if (stoppedBefore && Build.VERSION.SDK_INT >= 33) { stoppedStart = true; return; } '
                      'restarted = true; }', flat)
        only = ('if (stoppedBefore) { Log.i(TAG, "a launch into the closing app (started): the process ends, the system '
                'restarts the app"); Process.killProcess(Process.myPid()); return; }')
        self.assertIn(only, flat)
        self.assertLess(flat.index('restarted = true; }'), flat.index(only))
        self.assertLess(flat.index(only), flat.index('if (startFresh(activity, launch'))
        fresh = _brace_block(code, code.index('private static boolean startFresh(Activity activity, Intent launch, '
                                              'String line) {'))
        fresh_flat = ' '.join(fresh.split())
        self.assertIn('launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);', fresh_flat)
        self.assertIn('Log.w(TAG, "a launch into the closing app, not restarted: " + e); return false; }', fresh_flat)
        self.assertEqual(4, code.count('Process.killProcess('))
        self.assertEqual(2, restart.count('Process.killProcess('))
        self.assertLess(restart.index('if (startFresh(activity, launch'),
                        restart.rindex('Process.killProcess(Process.myPid());'))
        self.assertTrue(flat.endswith('Process.killProcess(Process.myPid()); } }'), flat[-80:])
        started = _brace_block(code, code.index('public void onActivityStarted(Activity activity) {'))
        resumed = _brace_block(code, code.index('public void onActivityResumed(Activity activity) {'))
        self.assertIn('restartIfEnding(activity, true);', started)
        self.assertLess(started.index('started++'), started.index('restartIfEnding('))
        self.assertIn('restartIfEnding(activity, false);', resumed)
        self.assertEqual(3, code.count('restartIfEnding('))

    def test_the_android_version_guards(self):
        # X4 (plan v2 D2/D3, E9; plan v3 D3'): the frame-commit wait only on Android 10+ (API 29), the fresh start
        # with the icon style only on Android 13+ (API 33); each call inside an `if` on SDK_INT of its own method. The
        # kill-only branch after the stop is reached only below Android 13: the 13+ early return (the start is
        # remembered) precedes it in the lock block, and it sits inside no `SDK_INT >=` block; the pre-resume kill
        # sits under no `SDK_INT >=` guard of its own method (intent-replay plan v2 D4 a, check v2 E21)
        code = _read(*self.JAVA_DIR, 'CloseExit.java')
        for call, level, method in (('registerFrameCommitCallback(', 29, 'public static String quiet(long boundMs) {'),
                                    ('setSplashScreenStyle(', 33,
                                     'private static boolean startFresh(Activity activity, Intent launch, '
                                     'String line) {')):
            body = _brace_block(code, code.index(method))
            self.assertEqual(1, code.count(call), call)
            self.assertIn(call, body, call)
            guards = [m.start() for m in re.finditer(r'if \([^{]*Build\.VERSION\.SDK_INT >= (\d+)\) \{', body)
                      if int(re.search(r'SDK_INT >= (\d+)', body[m.start():]).group(1)) == level]
            self.assertTrue(any(body.index(call) < g + len(_brace_block(body, g)) and g < body.index(call)
                                for g in guards), call)
        self.assertNotIn('import android.window.', code)
        restart = _brace_block(code, code.index('private static void restartIfEnding(Activity activity, '
                                                'boolean stoppedBefore) {'))
        kill_only = restart.index('if (stoppedBefore) {')
        for m in re.finditer(r'if \([^{]*Build\.VERSION\.SDK_INT >= \d+\) \{', restart):
            block = _brace_block(restart, m.start())
            self.assertFalse(m.start() < kill_only < m.start() + len(block), 'the kill-only branch is guarded')
        remembered = restart.index('if (stoppedBefore && Build.VERSION.SDK_INT >= 33) {')
        self.assertIn('stoppedStart = true; return; }', ' '.join(_brace_block(restart, remembered).split()))
        self.assertLess(remembered, kill_only)
        pre_resumed = _brace_block(code, code.index('public void onActivityPreResumed(Activity activity) {'))
        self.assertIn('Process.killProcess(Process.myPid());', pre_resumed)
        self.assertNotIn('SDK_INT', pre_resumed)

    def test_the_pre_resume_kill(self):
        # intent-replay plan v2 D4 a, review A1: the pre-resume kill only for a start remembered after the stop
        # (stoppedStart, set only on Android 13+), while ending, once; the restart taken under the lock before the
        # kill. Without `!stoppedStart ||` a launch before the stop (the resumed branch: the MAIN fresh start that
        # carries the waiting links) would be killed at its pre-resume, with no fresh start and no saved state
        code = _read(*self.JAVA_DIR, 'CloseExit.java')
        body = ' '.join(_brace_block(code, code.index('public void onActivityPreResumed(Activity activity) {')).split())
        lock = 'synchronized (LOCK) { if (!stoppedStart || !ending || restarted) return; restarted = true; }'
        kill = 'Process.killProcess(Process.myPid());'
        self.assertIn(lock, body)
        self.assertEqual(1, body.count(kill))
        self.assertLess(body.index('if (!(activity instanceof PythonActivity)) return;'), body.index(lock))
        self.assertLess(body.index(lock), body.index(kill))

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
                      "                if is_android:\n", code)
        # track exit-anim plan v2 D2b: on Android the failure branch stops the moving mark before sys_exit(1)
        failure = code[code.index("                _logger.exception('daemon.run_gui errored')\n"):]
        failure = failure[:failure.index('                sys_exit(1)\n')]
        self.assertIn("_logger.info(f'closing: the mark: {quiet_android_screen()}')", failure)
        self.assertEqual(1, code.count('quiet_android_screen('))
        self.assertIn("                sys_exit(1)\n"
                      "            else:\n"
                      "                if is_android:\n", code)
        branch = code[code.index("            else:\n                if is_android:\n"):]
        branch = branch[:branch.index('                sys_exit(0)\n') + len('                sys_exit(0)\n')]
        self.assertIn('leave_android_screen(d)', branch)
        self.assertEqual(1, code.count('leave_android_screen(d)'))
