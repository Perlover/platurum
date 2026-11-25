"""Platurum, track front-state (BR-160; plan v1 + edits E1-E12 of its check): the Python consumers of the application state
follow the state Qt holds (qeapp.follow_application_state, one source per application), never the argument of
applicationStateChanged — Qt's Android screen flushes the window-system events inside an emission, so a launch intent to
the app in front gives the Python slots `Active, Inactive` while Qt holds Active (measured on the emulator, step 0 of the
track), and the mirror, a late Active while Qt holds Inactive or Suspended (check E2).

The stand-in of QGuiApplication keeps a state; `qt_sets(s)` stores it, then emits (as Qt does: setApplicationState),
`stale(*args)` emits arguments the state no longer is (the flush inside an emission).

- TestOnTheRealController (subprocess: the REAL QEAppController.__init__ on «Android» (ANDROID_DATA, check E6), its real
  incoming-channel notifier, TxNotifier and take-back over a real wallet and real transactions on a running loop; the
  hold's and the peers' starters are recorders, so their wirings are made; the posts are recorders):
  C1 inversion in front: the next transaction is handed to the app, nothing is posted, a channel is not announced, the
  peers' decider is told nothing; C5 the hold is not told a return by the inversion — closure (a) of check E5 (the
  coordinator's decision), in review A1's words: the hold is told a return exactly when the source delivers Active
  (its last delivered state was not Active); the inverted intent never does, the ordered intent, a dialog round trip,
  a real return and every entry made in front still do; C6 a late Suspended while Qt holds Active: nothing taken
  back, still in front; C2 a real leave (Inactive, Suspended): the waiting message taken back and posted, the
  transaction posted, the channel announced (BR-78), the peers' decider told twice «away» (as today), the hold
  nothing; C10 the mirror, away: a late Active (flat, and the argument order of the nested shape Suspended, Inactive,
  Active with Qt Suspended, emitted flat — the nesting itself is C3's) — the peers' decider not told «front», the hold
  not told a return, the transaction posted, not handed to the stopped Qt; then a real return: each told once; then
  the ordered intent in front (Inactive, then Active, each stored before its signal): the hold told a return, the
  peers' decider «away» then «front», the transaction handed to the app.
- TestTheSource (unit, the source itself): C3 a newer state handed from inside a follower ends the older delivery; C4
  the same state twice is one delivery, stale arguments none (a leave, Inactive then Suspended, is two); C8 a follower
  that is gone is not kept and not called, a follower whose QObject is deleted is skipped; C8b a follower that raises
  is logged and the next one gets the state; under a bare QCoreApplication nothing is followed; the mirror over
  Inactive (review B, p1); a function and a builtin bound method follow (strongly held: review A3, B2); an application
  started away is told its first return (`_last` read at the source's creation: review B5).
- TestTheNetwork (C7): QENetwork._init_background_catch_up's wiring: the inversion and the mirror leave the manager's
  «in the background» as it was; a real leave and return set it.
- TestOneSourceLinter (C9, linter): reads the QML Python sources as text.
Not measured here: that Android delivers the inversion and that the cure cancels it there — the device step of the
track's report (offscreen has no application state).
"""
import gc
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import QObject, Qt, pyqtSignal

from electrum.gui.qml import qeapp, qenetwork

from .qt_util import create_qcoreapplication

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
NB = ' '

ACTIVE = Qt.ApplicationState.ApplicationActive
INACTIVE = Qt.ApplicationState.ApplicationInactive
SUSPENDED = Qt.ApplicationState.ApplicationSuspended


def follow_application_state(slot):
    return qeapp.follow_application_state(slot)  # (looked up at the call: the behaviour cells also run on the base)


def received(grouped):
    return 'New transaction: received ' + grouped.replace(' ', NB) + ' sat'


_DRIVER = r'''
import json, os, sys, time, types
from unittest import mock
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QCoreApplication, QEventLoop, QObject, Qt, pyqtSignal
from electrum import constants, util
constants.BitcoinTestnet.set_as_network()
from electrum.simple_config import SimpleConfig
from electrum.gui.qml import qeapp, qepaymenthold, qeawaypeers
from electrum.gui.qml.qeconfig import QEConfig
sys.path.insert(0, os.path.join(sys.argv[1], 'tests'))
from electrum.wallet import restore_wallet_from_text
from tests.qml.qt_util import receive_incoming_tx

ACTIVE = Qt.ApplicationState.ApplicationActive
INACTIVE = Qt.ApplicationState.ApplicationInactive
SUSPENDED = Qt.ApplicationState.ApplicationSuspended
app = QCoreApplication(sys.argv[:1])
config = SimpleConfig({'electrum_path': sys.argv[2]})


class GuiApp(QObject):  # stands for QGuiApplication: a state, its signal, aboutToQuit (the hold's and peers' wirings)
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


def stale(*args):  # emissions whose argument is not the state Qt holds (Qt's flush inside an emission)
    for a in args:
        GuiApp.the.applicationStateChanged.emit(a)


GuiApp.the = GuiApp()
qeapp.QGuiApplication = GuiApp
QEConfig(config)
loop, stop_loop, loop_thread = util.create_and_start_event_loop()


class Daemon(QObject):
    walletLoaded = pyqtSignal()
    currentWallet = None
    daemon = None


qeapp.QEDaemon.instance = Daemon()
qeapp.notification = types.SimpleNamespace(notify=lambda *a, **k: None)
os.environ['ANDROID_DATA'] = '/data'  # check E6: Android at __init__ (the hold and the peers are wired) and at each tx
posts, channel_posts, calls, hold, peers = [], [], [], [], []
qeapp.QEAppController._post_tx_notification = lambda self, message: posts.append(message) or True
qeapp.QEAppController._post_incoming_channel_notification = lambda self, text: channel_posts.append(text) or True
qeapp.QEAppController.on_wallet_usernotify = lambda self, wallet, message: calls.append(message)


class Hold:
    def on_app_active(self):
        hold.append('on_app_active')

    def on_closing(self):
        pass


class Peers:
    def on_app_state(self, active):
        peers.append(active)

    def on_closing(self):
        pass


qepaymenthold.PaymentHold.start_for_android_app = classmethod(lambda cls, loop, get_wallets=None: Hold())
qeawaypeers.AwayPeers.start_for_android_app = classmethod(lambda cls, loop, *, get_wallets, in_front: Peers())
controller = qeapp.QEAppController(types.SimpleNamespace(), types.SimpleNamespace(plugins={}))
assert isinstance(controller._payment_hold, Hold) and isinstance(controller._away_peers, Peers), 'not wired'
notifier = controller._tx_notifier
clock = [1000.0]
notifier._now = lambda: clock[0]
notifier.TICK = 0.01

w = restore_wallet_from_text(sys.argv[3], path=None, config=config, gap_limit=8, gap_limit_for_change=1)['wallet']
w.start_network(None)
w.adb.is_up_to_date = lambda: True
util.trigger_callback('adb_set_up_to_date', w.adb)
t0 = time.monotonic()
while not w.is_up_to_date() and time.monotonic() - t0 < 5:
    time.sleep(0.02)
assert w.is_up_to_date()
addrs = w.get_receiving_addresses()


def run_qt(seconds=0.6):  # Qt's events run (the queued hand-over to the app)
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        time.sleep(0.01)


def settle(seconds=1.5):  # the notifier's ticks run; its clock moves past every rate limit
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        clock[0] += 21
        time.sleep(0.05)


def tx(byte, amount):
    p, c = len(posts), len(calls)
    clock[0] += 30
    receive_incoming_tx(w, byte, [(addrs[int(byte) % 8], amount)])
    settle()
    if GuiApp.state == ACTIVE:
        run_qt()
    return {'posts': posts[p:], 'calls': calls[c:]}


lnwallet = types.SimpleNamespace(lnworker=types.SimpleNamespace(lnpeermgr=types.SimpleNamespace(paused=False)),
                                 basename=lambda: 'w')


def channel(n):
    k = len(channel_posts)
    with mock.patch('electrum.gui.qml.qechannellistmodel.is_unacknowledged_incoming', return_value=True):
        controller._incoming_channel_notifier.on_channel(
            lnwallet, types.SimpleNamespace(channel_id=bytes([n]) * 32, peer_state=None))
    return len(channel_posts[k:])


def marks():
    return len(hold), len(peers)


def since(m):
    return {'hold': hold[m[0]:], 'peers': peers[m[1]:]}


out = {}
# C1, C5: the inversion in front — Qt handled the Active inside the Inactive's emission, then the Inactive reached Python
m = marks()
GuiApp.state = ACTIVE
stale(ACTIVE, INACTIVE)
out['c1_told'] = since(m)
out['c1_in_front'] = [notifier.in_front, notifier.seen, controller._incoming_channel_notifier.in_front]
out['c1_tx'] = tx('51', 10_000)
out['c1_channel'] = channel(1)
# C6: a late Suspended while Qt holds Active; a message waits in the app's queue
controller.user_notification_queue.put((w, 'waiting in the app'))
m = marks()
GuiApp.state = ACTIVE
stale(SUSPENDED)
out['c6_waiting'] = controller.user_notification_queue.qsize()
out['c6_in_front'] = notifier.in_front
out['c6_told'] = since(m)
while controller.user_notification_queue.qsize():
    controller.user_notification_queue.get_nowait()
settle()
# C2: a real leave (Inactive, then Suspended, each stored before its signal), a message waiting in the app's queue
controller.user_notification_queue.put((w, 'waiting at the leave'))
m, p = marks(), len(posts)
qt_sets(INACTIVE)
qt_sets(SUSPENDED)
out['c2_waiting'] = controller.user_notification_queue.qsize()
out['c2_in_front'] = [notifier.in_front, notifier.seen, controller._incoming_channel_notifier.in_front]
settle()
out['c2_taken_back'] = posts[p:]
out['c2_tx'] = tx('52', 20_000)
out['c2_channel'] = channel(2)
out['c2_told'] = since(m)
# C10: the mirror, away (Qt Suspended): a late Active — flat, then the argument order of the nested shape, emitted flat
# (what every Python slot sees of Qt's nesting; a nesting from inside a follower is C3's)
m = marks()
GuiApp.state = SUSPENDED
stale(ACTIVE)
out['c10_flat_told'] = since(m)
out['c10_flat_in_front'] = [notifier.in_front, controller._incoming_channel_notifier.in_front]
out['c10_flat_tx'] = tx('53', 30_000)
m = marks()
GuiApp.state = SUSPENDED
stale(SUSPENDED, INACTIVE, ACTIVE)
out['c10_nested_told'] = since(m)
out['c10_nested_in_front'] = [notifier.in_front, controller._incoming_channel_notifier.in_front]
out['c10_nested_tx'] = tx('54', 40_000)
# the real return
m = marks()
qt_sets(ACTIVE)
out['return_told'] = since(m)
out['return_tx'] = tx('55', 50_000)
# the ordered intent in front (review A1): Qt stores Inactive, then Active, each before its signal
m = marks()
qt_sets(INACTIVE)
qt_sets(ACTIVE)
out['ordered_told'] = since(m)
out['ordered_tx'] = tx('56', 60_000)
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''


class TestOnTheRealController(unittest.TestCase):
    """C1, C2, C5, C6, C10 through the REAL QEAppController.__init__ (see the module's docblock)"""

    @classmethod
    def setUpClass(cls):
        path = tempfile.mkdtemp(prefix='front-state-data-')
        try:
            env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
            env.pop('ANDROID_DATA', None)
            proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, path, SEED],
                                  capture_output=True, text=True, env=env, timeout=240)
        finally:
            shutil.rmtree(path, ignore_errors=True)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        cls.out = json.loads(lines[-1][5:])

    def test_c1_the_inversion_in_front_changes_nothing(self):
        out = self.out
        self.assertEqual({'hold': [], 'peers': []}, out['c1_told'])
        self.assertEqual([True, True, True], out['c1_in_front'])
        self.assertEqual({'posts': [], 'calls': [received('10 000')]}, out['c1_tx'])  # the app's own message
        self.assertEqual(0, out['c1_channel'])

    def test_c5_the_hold_is_not_told_a_return_by_the_inversion(self):
        """closure (a) of check E5 (the coordinator's decision), in review A1's words: the hold is told a return exactly
        when the source delivers Active — its last delivered state was not Active; the inverted intent never does, the
        ordered intent, a dialog round trip, a real return and every entry made in front still do (an entry — a request
        page shown or created, a payment sent, a wallet loaded in front — by its own _evaluate(in_front=True), not by a
        return). Falsifiers: this cell (red on the base: the nested Active, one call), test_the_real_return and
        test_the_ordered_intent_in_front"""
        self.assertEqual([], self.out['c1_told']['hold'])

    def test_c6_a_late_suspended_while_qt_holds_active(self):
        out = self.out
        self.assertEqual(1, out['c6_waiting'])  # not taken back
        self.assertIs(True, out['c6_in_front'])
        self.assertEqual({'hold': [], 'peers': []}, out['c6_told'])

    def test_c2_a_real_leave_is_as_today(self):
        out = self.out
        self.assertEqual(0, out['c2_waiting'])
        self.assertEqual([False, False, False], out['c2_in_front'])  # Suspended: not seen either
        self.assertEqual(['waiting at the leave'], out['c2_taken_back'])
        self.assertEqual({'posts': [received('20 000')], 'calls': []}, out['c2_tx'])
        self.assertEqual(1, out['c2_channel'])  # BR-78's notice
        self.assertEqual({'hold': [], 'peers': [False, False]}, out['c2_told'])  # Inactive, Suspended: as today

    def test_c10_the_mirror_away(self):
        """«nested» is the argument order of Qt's nesting (Suspended, Inactive, Active), emitted FLAT — what every Python
        slot sees, Qt's own slot running first (check E1); a nesting from inside a follower is produced only by C3"""
        out = self.out
        for shape in ('flat', 'nested'):
            self.assertEqual({'hold': [], 'peers': []}, out[f'c10_{shape}_told'], shape)
            self.assertEqual([False, False], out[f'c10_{shape}_in_front'], shape)
        self.assertEqual({'posts': [received('30 000')], 'calls': []}, out['c10_flat_tx'])
        self.assertEqual({'posts': [received('40 000')], 'calls': []}, out['c10_nested_tx'])

    def test_the_real_return(self):
        out = self.out
        self.assertEqual({'hold': ['on_app_active'], 'peers': [True]}, out['return_told'])
        self.assertEqual({'posts': [], 'calls': [received('50 000')]}, out['return_tx'])

    def test_the_ordered_intent_in_front(self):
        """review A1: the ordered shape of a launch intent in front (Inactive, then Active, each stored) is two changes,
        as on the base: the hold is told a return, the peers' decider «away» then «front», the next transaction is the
        app's own message"""
        out = self.out
        self.assertEqual({'hold': ['on_app_active'], 'peers': [False, True]}, out['ordered_told'])
        self.assertEqual({'posts': [], 'calls': [received('60 000')]}, out['ordered_tx'])


class _App(QObject):
    """stands for QGuiApplication: a state and its signal"""
    applicationStateChanged = pyqtSignal(Qt.ApplicationState)
    state = ACTIVE
    the = None

    @classmethod
    def instance(cls):
        return cls.the

    @classmethod
    def applicationState(cls):
        return cls.state


def qt_sets(state):
    _App.state = state
    _App.the.applicationStateChanged.emit(state)


class _Recorder:
    def __init__(self, calls, name):
        self.calls, self.name = calls, name

    def on_state(self, state):
        self.calls.append((self.name, state))


class _Case(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        create_qcoreapplication(cls)

    def setUp(self):
        _App.state = ACTIVE
        _App.the = _App()
        self.addCleanup(setattr, _App, 'the', None)
        patcher = mock.patch.object(qeapp, 'QGuiApplication', _App)
        patcher.start()
        self.addCleanup(patcher.stop)


class TestTheSource(_Case):
    """unit cells of the source (red only under a mutation of it: on the base it does not exist)"""

    def test_c3_a_newer_state_from_inside_a_follower_ends_the_older_delivery(self):
        calls = []

        class Nesting(_Recorder):
            def on_state(self, state):
                super().on_state(state)
                if state == INACTIVE:
                    qt_sets(ACTIVE)  # Qt handles the next state from inside this call
        first, second = Nesting(calls, 'first'), _Recorder(calls, 'second')
        follow_application_state(first.on_state)
        follow_application_state(second.on_state)
        qt_sets(INACTIVE)
        self.assertEqual([('first', INACTIVE), ('first', ACTIVE), ('second', ACTIVE)], calls)

    def test_c4_one_delivery_per_change(self):
        calls = []
        r = _Recorder(calls, 'r')
        follow_application_state(r.on_state)
        _App.the.applicationStateChanged.emit(INACTIVE)  # the state is still Active: nothing
        qt_sets(INACTIVE)
        _App.the.applicationStateChanged.emit(INACTIVE)  # the same state again
        _App.the.applicationStateChanged.emit(SUSPENDED)  # stale: the state is Inactive
        qt_sets(SUSPENDED)  # a leave is two changes: Inactive, then Suspended (the take-back acts on the second)
        self.assertEqual([('r', INACTIVE), ('r', SUSPENDED)], calls)

    def test_c8_a_follower_that_is_gone_is_neither_kept_nor_called(self):
        import weakref
        calls = []
        r = _Recorder(calls, 'gone')
        kept = _Recorder(calls, 'kept')
        follow_application_state(r.on_state)
        follow_application_state(kept.on_state)
        ref = weakref.ref(r)
        del r
        gc.collect()
        self.assertIsNone(ref())
        qt_sets(INACTIVE)
        self.assertEqual([('kept', INACTIVE)], calls)

    def test_c8_a_follower_whose_qobject_is_deleted_is_skipped(self):
        from PyQt6 import sip
        calls = []

        class Q(QObject):
            def on_state(self, state):
                calls.append(('q', state))
        q = Q()
        follow_application_state(q.on_state)
        kept = _Recorder(calls, 'kept')
        follow_application_state(kept.on_state)
        sip.delete(q)
        with mock.patch.object(qeapp, '_app_state_logger') as log:
            qt_sets(INACTIVE)
        log.exception.assert_not_called()
        self.assertEqual([('kept', INACTIVE)], calls)

    def test_c8b_a_follower_that_raises_is_logged_and_the_next_one_still_follows(self):
        calls = []

        class Raising:
            def on_state(self, state):
                raise ValueError('boom')
        raising, kept = Raising(), _Recorder(calls, 'kept')
        follow_application_state(raising.on_state)
        follow_application_state(kept.on_state)
        with mock.patch.object(qeapp, '_app_state_logger') as log:
            qt_sets(INACTIVE)
        self.assertEqual(1, log.exception.call_count)
        self.assertEqual([('kept', INACTIVE)], calls)

    def test_a_bare_core_application_follows_nothing(self):
        with mock.patch.object(_App, 'the', QObject()):  # an instance that is not the stand-in's class
            self.assertIs(False, follow_application_state(lambda state: None))

    def test_the_mirror_over_inactive(self):
        """review B, p1: a late Active while Qt holds Inactive (a dialog over the app, or the first step of a leave) is
        not «front»"""
        calls = []
        r = _Recorder(calls, 'r')
        follow_application_state(r.on_state)
        qt_sets(INACTIVE)
        _App.the.applicationStateChanged.emit(ACTIVE)  # stale: the state is Inactive
        self.assertEqual([('r', INACTIVE)], calls)

    def test_a_function_and_a_builtin_bound_method_follow(self):
        """review A3, B2 (p2, p5 made positive): only a bound Python method is held weakly; a function and a builtin
        bound method (WeakMethod refuses it) are held strongly and handed each change"""
        got, appended = [], []
        follow_application_state(lambda state: got.append(state))
        self.assertIs(True, follow_application_state(appended.append))
        qt_sets(INACTIVE)
        self.assertEqual([INACTIVE], got)
        self.assertEqual([INACTIVE], appended)

    def test_an_application_started_away_is_told_its_first_return(self):
        """review B, p3 (B5): the source's last state is the one the application holds when the source is made"""
        _App.state = SUSPENDED  # the application starts away (setUp made a new one: its source is made below)
        calls = []
        r = _Recorder(calls, 'r')
        follow_application_state(r.on_state)
        qt_sets(ACTIVE)
        self.assertEqual([('r', ACTIVE)], calls)


class TestTheNetwork(_Case):
    """C7: QENetwork._init_background_catch_up's wiring (the manager a recorder): Qt's own state decides"""

    def test_c7_the_network_follows_the_state_qt_holds(self):
        calls = []
        manager = SimpleNamespace(is_started=True, update_schedule=lambda *a: None,
                                  set_app_in_background=lambda value: calls.append(value),
                                  poll_safely=lambda network: None, poll_loop=lambda network: None)

        class Net:  # what the method uses of QENetwork
            def __init__(self):
                self.network = SimpleNamespace(config=None, asyncio_loop=SimpleNamespace(
                    call_soon_threadsafe=lambda f, *a: None))
                self._logger = mock.Mock()

            def backgroundRestrictedChanged(self):
                pass
        net = Net()
        net._on_application_state_changed = types.MethodType(qenetwork.QENetwork._on_application_state_changed, net)
        config = SimpleNamespace(useGossipChanged=SimpleNamespace(connect=lambda f: None),
                                 gossipBackgroundSyncChanged=SimpleNamespace(connect=lambda f: None))
        # qenetwork.QGuiApplication: alive only when this file runs on the base (its wiring read that name, and C7 is
        # red there by its assertion); the cure has no such name (create=True) and follows qeapp's, patched by _Case
        with mock.patch.object(qenetwork.BackgroundCatchUpManager, 'for_android_app', return_value=manager), \
                mock.patch.object(qenetwork.asyncio, 'run_coroutine_threadsafe'), \
                mock.patch.object(qenetwork.QEConfig, 'instance', config), \
                mock.patch.object(qenetwork, 'QGuiApplication', _App, create=True):
            qenetwork.QENetwork._init_background_catch_up(net)
        net._logger.exception.assert_not_called()
        _App.state = ACTIVE
        _App.the.applicationStateChanged.emit(ACTIVE)  # the inversion in front: nothing
        _App.the.applicationStateChanged.emit(INACTIVE)
        self.assertEqual([], calls)
        qt_sets(INACTIVE)  # a real leave
        qt_sets(SUSPENDED)
        self.assertEqual([True, True], calls)
        _App.the.applicationStateChanged.emit(ACTIVE)  # the mirror: Qt holds Suspended
        self.assertEqual([True, True], calls)
        qt_sets(ACTIVE)  # the real return
        self.assertEqual([True, True, False], calls)


class TestOneSourceLinter(unittest.TestCase):
    """linter (C9): reads the QML Python sources as text — the only connection to applicationStateChanged is the
    source's own (qeapp._AppStateSource); not behaviour coverage (the cells above are)"""

    def test_one_source(self):
        qml = os.path.join(ROOT, 'electrum', 'gui', 'qml')
        sites = []
        for name in sorted(os.listdir(qml)):
            if name.endswith('.py'):
                with open(os.path.join(qml, name), encoding='utf-8') as f:
                    src = f.read()
                sites += [(name, m.start()) for m in re.finditer(r'applicationStateChanged\.connect\(', src)]
        self.assertEqual(['qeapp.py'], [name for name, _ in sites])
        with open(os.path.join(qml, 'qeapp.py'), encoding='utf-8') as f:
            src = f.read()
        source = src[src.index('class _AppStateSource:'):src.index('\ndef follow_application_state(')]
        self.assertIn('app.applicationStateChanged.connect(self._on_state_changed)', source)
