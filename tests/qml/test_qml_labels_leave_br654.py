"""BR-654 (track labels, plan v2 Р2 + E1 of the first check, E2 of the second): when the app leaves the screen, what is
being typed is saved and the open wallets are written — the second belt after set_label's own write, for every change
that only lives in memory (Android freezes the process after Home and kills it without a word: Recents, an update).

- TestWalletFilesOnLeave (w1-w5, w7): the follower (qeapp.WalletFilesOnLeave) over real wallets in encrypted files, each
  with a change in memory only (a label set with write_to_disk=False), called — as Qt calls it on its GUI thread — from
  a thread of its own (neither the asyncio thread nor a daemon one) while the test's asyncio loop runs: Suspended and
  Hidden write every loaded wallet that has one (the file opened again holds it), on the asyncio thread; Inactive and
  Active write nothing; a wallet with nothing to write is not written; a wallet whose write fails is logged and the next
  one is still written; `left_screen` comes before the first write. w7 (fix round 1, review A 2): the asyncio thread is
  in the middle of a synchronous chunk of two steps when the GUI thread asks for the write — the write lands after the
  chunk's second step, never between the two. p5, p6 (fix round 2, review A): the two other ways out of the hand-off —
  p5: the asyncio thread is busy for longer than the GUI thread's bounded wait: the call returns at the end of that
  wait with the change still in memory and a warning in the log, and the write runs once the asyncio thread is free;
  p6: the loop the app holds is not running (shutdown): the write runs at once on the thread that called.
- TestOnTheRealController (w6): the REAL QEAppController.__init__ in a subprocess (a stand-in of QGuiApplication that
  keeps a state, as test_front_state.py does; the stand-in of QEDaemon gives a real wallet in an encrypted file; the
  asyncio loop on its own thread, as the app's): Qt stores Suspended and emits — AppController.leftScreen is emitted
  while the wallet still has its change in memory (before its write), then the wallet is written on the asyncio thread
  and the file holds the label; Inactive alone writes nothing.
Expected values: literals written here (the labels, the order of the events, the thread of a write, the bounds of the
GUI thread's wait).
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from PyQt6.QtCore import Qt

from electrum import SimpleConfig
from electrum.daemon import Daemon
from electrum.gui.qml import qeapp

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KEYS = ['p2wpkh:cN9spWsvaxA8taS7DFMxnk1yJD2gaF2PX1npuTpy3vuZFJdwavaw',
        'p2wpkh:cQUdWZehnGDwGn7CSc911cJBcWTAcnyzpLoJYTsFNYW1w6iaq7Nw']
PASSWORD = '1234'
ACTIVE = Qt.ApplicationState.ApplicationActive
INACTIVE = Qt.ApplicationState.ApplicationInactive
SUSPENDED = Qt.ApplicationState.ApplicationSuspended
HIDDEN = Qt.ApplicationState.ApplicationHidden


class TestWalletFilesOnLeave(ElectrumTestCase):
    TESTNET = True

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.paths = [os.path.join(self.electrum_path, 'w%d' % i) for i in range(len(KEYS))]
        self.wallets = [restore_wallet_from_text__for_unittest(k, path=p, config=self.config, password=PASSWORD)['wallet']
                        for k, p in zip(KEYS, self.paths)]
        for w in self.wallets:
            w.save_db()
        self.events = []

    def follower(self):
        return qeapp.WalletFilesOnLeave(wallets=lambda: self.wallets,
                                        left_screen=lambda: self.events.append(
                                            ('left', [w.db.modified() for w in self.wallets])))

    def as_the_gui(self, fn, *args) -> asyncio.Future:
        """`fn(*args)` started now on a thread of its own, as Qt's GUI thread calls the follower — not the asyncio
        thread (the test's coroutine runs there) and not a daemon thread; awaited, the loop runs meanwhile"""
        loop = asyncio.get_running_loop()
        done = loop.create_future()

        def run():
            try:
                result = fn(*args)
            except BaseException as e:
                loop.call_soon_threadsafe(done.set_exception, e)
            else:
                loop.call_soon_threadsafe(done.set_result, result)
        threading.Thread(target=run, name='gui', daemon=False).start()
        return done

    def thread_of_writes(self, i, into):
        """each save_db of wallet i appends the thread it ran on: 'asyncio' (the test's loop) or its name"""
        loop_thread, real = threading.current_thread(), self.wallets[i].save_db

        def save_db():
            into.append('asyncio' if threading.current_thread() is loop_thread else threading.current_thread().name)
            real()
        self.wallets[i].save_db = save_db

    def in_memory(self, i, label):
        self.assertTrue(self.wallets[i].set_label(self.wallets[i].get_addresses()[0], label, write_to_disk=False))

    def in_file(self, i):
        w = Daemon._load_wallet(self.paths[i], PASSWORD, config=self.config)
        return w.get_label_for_address(w.get_addresses()[0])

    async def test_w1_suspended_writes_every_changed_wallet(self):
        threads = []
        self.thread_of_writes(0, threads)
        self.thread_of_writes(1, threads)
        self.in_memory(0, 'zero')
        self.in_memory(1, 'one')
        await self.as_the_gui(self.follower().on_application_state, SUSPENDED)
        self.assertEqual(['zero', 'one'], [self.in_file(0), self.in_file(1)])
        self.assertEqual([('left', [True, True])], self.events)  # leftScreen before any write
        self.assertEqual(['asyncio', 'asyncio'], threads)

    async def test_w2_hidden_writes_too(self):
        self.in_memory(0, 'zero')
        await self.as_the_gui(self.follower().on_application_state, HIDDEN)
        self.assertEqual('zero', self.in_file(0))

    async def test_w3_inactive_and_active_write_nothing(self):
        self.in_memory(0, 'zero')
        f = self.follower()
        await self.as_the_gui(f.on_application_state, INACTIVE)
        await self.as_the_gui(f.on_application_state, ACTIVE)
        self.assertEqual(('', [], True), (self.in_file(0), self.events, self.wallets[0].db.modified()))

    async def test_w4_a_wallet_with_nothing_to_write_is_not_written(self):
        writes = []
        for i, w in enumerate(self.wallets):
            real = w.save_db
            w.save_db = (lambda real, i: lambda: writes.append(i) or real())(real, i)
        self.in_memory(1, 'one')
        await self.as_the_gui(self.follower().on_application_state, SUSPENDED)
        self.assertEqual([1], writes)

    async def test_w5_one_failed_write_the_others_still_written(self):
        self.in_memory(0, 'zero')
        self.in_memory(1, 'one')

        def fails():
            raise OSError('disk full')
        self.wallets[0].save_db = fails
        with self.assertLogs('electrum', level='ERROR') as logs:
            await self.as_the_gui(self.follower().on_application_state, SUSPENDED)
        self.assertTrue(any('could not be written' in line for line in logs.output), logs.output)
        self.assertEqual(['', 'one'], [self.in_file(0), self.in_file(1)])

    async def test_w7_a_write_asked_in_the_middle_of_a_chunk_lands_after_it(self):
        w = self.wallets[0]
        first, second = w.get_addresses()[0], '2b' * 32  # an address's label, a transaction's label
        mid = threading.Event()
        at_write = []  # the second step's label as each write of the wallet saw it
        real = w.save_db

        def save_db():
            at_write.append(w.get_all_labels().get(second))
            real()
        w.save_db = save_db
        f = self.follower()

        def gui():
            self.assertTrue(mid.wait(10))
            f.on_application_state(SUSPENDED)
        gui_done = self.as_the_gui(gui)
        # a synchronous chunk of the asyncio thread (the test's coroutine runs there): two steps, each under the wallet's
        # and the db's locks alone, as add_transaction's; the GUI thread asks for the write between them
        w.set_label(first, 'first', write_to_disk=False)
        mid.set()
        time.sleep(0.5)
        w.set_label(second, 'second', write_to_disk=False)
        await gui_done
        self.assertEqual(['second'], at_write)
        in_file = Daemon._load_wallet(self.paths[0], PASSWORD, config=self.config).get_all_labels()
        self.assertEqual(['first', 'second'], [in_file.get(first), in_file.get(second)])

    async def test_p5_a_busy_asyncio_thread_is_waited_for_a_bounded_time(self):
        threads = []
        self.thread_of_writes(0, threads)
        self.in_memory(0, 'zero')
        f = self.follower()

        def gui():  # what the GUI thread sees when the call returns
            t0 = time.monotonic()
            f.on_application_state(SUSPENDED)
            return time.monotonic() - t0, self.wallets[0].db.modified(), list(threads)
        loop = asyncio.get_running_loop()
        with self.assertLogs('electrum', level='WARNING') as logs:
            # a synchronous step of the asyncio thread, longer than the GUI thread's wait: queued before anything the
            # GUI thread posts, it runs as soon as this coroutine yields
            loop.call_soon(time.sleep, 3.0)
            elapsed, modified, written = await self.as_the_gui(gui)
            self.assertTrue(1.8 <= elapsed < 2.8, f'the GUI thread returned after {elapsed:.3f} s')
            self.assertEqual((True, []), (modified, written))  # returned with the change still in memory only
        self.assertTrue(any('has not written the wallets within' in line for line in logs.output), logs.output)
        # the asyncio thread is free again (this coroutine runs on it): the write it was handed has run there
        self.assertEqual(('zero', ['asyncio'], False), (self.in_file(0), threads, self.wallets[0].db.modified()))

    async def test_p6_no_running_loop_the_write_runs_on_the_calling_thread(self):
        threads = []
        self.thread_of_writes(0, threads)
        self.in_memory(0, 'zero')
        f = self.follower()
        never_run = asyncio.new_event_loop()  # the app's loop at shutdown: there, not running

        def gui():
            t0 = time.monotonic()
            f.on_application_state(SUSPENDED)
            return time.monotonic() - t0
        try:
            with mock.patch.object(qeapp, 'get_asyncio_loop', lambda: never_run):
                elapsed = await self.as_the_gui(gui)
        finally:
            never_run.close()
        self.assertEqual((['gui'], 'zero'), (threads, self.in_file(0)))  # written in place, on the calling thread
        self.assertLess(elapsed, 1.0)


_DRIVER = r'''
import json, os, sys, threading, time, types
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QCoreApplication, QObject, Qt, pyqtSignal
from electrum import constants, util
constants.BitcoinTestnet.set_as_network()
from electrum.simple_config import SimpleConfig
from electrum.daemon import Daemon as RealDaemon
from electrum.gui.qml import qeapp
from electrum.gui.qml.qeconfig import QEConfig
from electrum.wallet import restore_wallet_from_text

ACTIVE = Qt.ApplicationState.ApplicationActive
INACTIVE = Qt.ApplicationState.ApplicationInactive
SUSPENDED = Qt.ApplicationState.ApplicationSuspended
app = QCoreApplication(sys.argv[:1])
config = SimpleConfig({'electrum_path': sys.argv[2]})


class GuiApp(QObject):  # stands for QGuiApplication: a state and its signal
    applicationStateChanged = pyqtSignal(Qt.ApplicationState)
    aboutToQuit = pyqtSignal()
    the = None
    state = ACTIVE

    @classmethod
    def instance(cls):
        return cls.the

    @classmethod
    def applicationState(cls):
        return cls.state


def qt_sets(state):  # as Qt: the state stored, then the signal
    GuiApp.state = state
    GuiApp.the.applicationStateChanged.emit(state)


GuiApp.the = GuiApp()
qeapp.QGuiApplication = GuiApp
QEConfig(config)
loop, stop_loop, loop_thread = util.create_and_start_event_loop()

path = os.path.join(sys.argv[2], 'w')
w = restore_wallet_from_text(sys.argv[3], path=path, config=config, password=sys.argv[4])['wallet']
w.save_db()


class Daemon(QObject):
    walletLoaded = pyqtSignal()
    currentWallet = None
    daemon = types.SimpleNamespace(get_wallets=lambda: {path: w})


qeapp.QEDaemon.instance = Daemon()
qeapp.notification = types.SimpleNamespace(notify=lambda *a, **k: None)
controller = qeapp.QEAppController(types.SimpleNamespace(), types.SimpleNamespace(plugins={}))
events = []
controller.leftScreen.connect(lambda: events.append(['leftScreen', w.db.modified()]))
_real_save = w.save_db


def save_db():  # each write of the wallet, with the thread it runs on
    events.append(['write', 'asyncio' if threading.current_thread() is loop_thread else threading.current_thread().name])
    _real_save()


w.save_db = save_db


def label_in_file():
    again = RealDaemon._load_wallet(path, sys.argv[4], config=config)
    return again.get_label_for_address(again.get_addresses()[0])


out = {}
w.set_label(w.get_addresses()[0], 'inactive', write_to_disk=False)
qt_sets(INACTIVE)
out['inactive'] = [list(events), w.db.modified(), label_in_file()]
w.set_label(w.get_addresses()[0], 'suspended', write_to_disk=False)
qt_sets(SUSPENDED)
out['suspended'] = [list(events), w.db.modified(), label_in_file()]
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''


class TestOnTheRealController(unittest.TestCase):
    """w6: through the REAL QEAppController.__init__ (see the module's docblock)"""

    @classmethod
    def setUpClass(cls):
        path = tempfile.mkdtemp(prefix='labels-leave-')
        try:
            env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
            env.pop('ANDROID_DATA', None)
            proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, path, KEYS[0], PASSWORD],
                                  capture_output=True, text=True, env=env, timeout=240)
        finally:
            shutil.rmtree(path, ignore_errors=True)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        cls.out = json.loads(lines[-1][5:])

    def test_w6_inactive_writes_nothing(self):
        self.assertEqual([[], True, ''], self.out['inactive'])

    def test_w6_suspended_left_screen_first_then_the_file(self):
        self.assertEqual([[['leftScreen', True], ['write', 'asyncio']], False, 'suspended'], self.out['suspended'])
