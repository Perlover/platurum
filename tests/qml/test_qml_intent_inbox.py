"""Platurum, Android: a payment link delivered to the app is shown once (track intent-replay, BR-124 and BR-121; plan
v2 + edits E19-E24 of its check).

The links wait in org.electrum.launch.IntentInbox (Java; it decides which intent is a delivery). Python's side, measured
here as behaviour on the real functions of electrum/gui/qml/qeapp.py with a fake inbox: take_links (every waiting link
taken, oldest first, only the link schemes passed to QML), QEAppController's take gate (only into the Material 3 root,
never while the app closes), its wake-up, linkShown (the inbox told that QML consumed the link), bindIntent (no read of
the intent a restored activity still carries), and ElectrumQmlApplication.objectCreated, which says whether the root
is the Material 3 one (driven by the engine's real sequence: Material 3 fails, the startup error screen loads), with a
failing lookup of the Java class too (review A3). TestTheWakeUpOnTheRealController builds the REAL QEAppController in a
subprocess with a Qt core application (its own __init__ makes the wake-up's queued connection, review B1): a wake-up
from a thread that is not Qt's takes nothing there, and the event loop then takes the link on Qt's main thread; the same
where isAndroid() is true and the controller has to look the Java class up by itself. The
expected values are literals of the plan (the links, the order, the counts of calls), never read from the code.

TestIntentInboxLinters is a linter: it reads IntentInbox.java, CloseExit.java, LaunchMotion.java and main.qml as
text. It is not behaviour coverage: the Java runs only on the device (the track's device runs).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from electrum import SimpleConfig
from electrum.logging import get_logger
from electrum.gui.qml import ElectrumGui
from electrum.gui.qml import qeapp
from electrum.gui.qml.qeapp import QEAppController, take_links

from .test_qml_uistyle import _FakeAppWithRealSlot

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MATERIAL3 = 'electrum/gui/qml/components_m3/main.qml'
STARTUP_ERROR = 'electrum/gui/qml/components_m3/StartupError.qml'
LINK_A = 'bitcoin:bcrt1qg84kmezl3xxndhf6ge5kl8qfa7w4rqtr0qcmw0?amount=0.00123'
LINK_B = 'lightning:lnbcrt10u1pexample'


class _Inbox:
    """stands for org.electrum.launch.IntentInbox: take() gives the links it was made with, oldest first, then None;
    every call counted"""

    def __init__(self, links=()):
        self.links = list(links)
        self.takes = 0
        self.dones = 0

    def take(self):
        self.takes += 1
        return self.links.pop(0) if self.links else None

    def done(self):
        self.dones += 1


class _Signal:
    """a signal that records what it emits; `slot` (if any) runs at once, as the queued connection runs it later"""

    def __init__(self, slot=None):
        self.emitted = []
        self.slot = slot

    def emit(self, *args):
        self.emitted.append(args)
        if self.slot:
            self.slot()


class _Controller:
    """the intent part of QEAppController on a plain object: the REAL methods, recorded signals, a fake inbox"""
    on_new_intent = QEAppController.on_new_intent
    _take_links = QEAppController._take_links
    _intent_inbox = QEAppController._intent_inbox
    linkShown = QEAppController.linkShown
    startup_finished = QEAppController.startup_finished
    bindIntent = QEAppController.bindIntent

    def __init__(self, inbox, *, android=True, m3_root=False, want_close=False):
        self._link_inbox = inbox
        self._android = android
        self._m3_root = m3_root
        self._want_close = want_close
        self.uriReceived = _Signal()
        self.startupFinished = _Signal()
        self.pluginLoaded = _Signal()
        self._linksWaiting = _Signal(self._take_links)
        self._plugins = types.SimpleNamespace(plugins={})
        self.logger = get_logger('test_qml_intent_inbox')

    def isAndroid(self):
        return self._android

    def resetSystemBarColors(self):  # called by objectCreated when the Material 3 root failed
        pass


def _emitted(controller):
    return [args[0] for args in controller.uriReceived.emitted]


class TestTakeLinks(unittest.TestCase):

    def test_every_link_oldest_first_only_link_schemes(self):
        # C1: a page link is taken (and dropped), a scheme in capitals passes as Python compared it before
        inbox = _Inbox([LINK_A, 'https://example.com/x', LINK_B, 'LNURLP:kotest'])
        out, logged = [], []
        taken = take_links(inbox, out.append, logged.append)
        self.assertEqual([LINK_A, LINK_B, 'LNURLP:kotest'], out)
        self.assertEqual([LINK_A, 'https://example.com/x', LINK_B, 'LNURLP:kotest'], logged)
        self.assertEqual(4, taken)
        self.assertEqual(5, inbox.takes)
        self.assertEqual([], inbox.links)

    def test_a_login_link_is_taken(self):
        # BR-567 (plan lnurl-auth v2 D6): LUD-17's login scheme is a link of the app, in any case
        inbox = _Inbox(['keyauth://site.example?tag=login&k1=5a', 'KEYAUTH://site.example/l?k1=5a', 'keyauthx://x'])
        out, logged = [], []
        self.assertEqual(3, take_links(inbox, out.append, logged.append))
        self.assertEqual(['keyauth://site.example?tag=login&k1=5a', 'KEYAUTH://site.example/l?k1=5a'], out)

    def test_the_manifest_admits_the_link_schemes(self):
        # linter (reads contrib/android/bitcoin_intent.xml as text): BR-567, the VIEW filter's schemes are the app's
        xml = _read('contrib', 'android', 'bitcoin_intent.xml')
        self.assertEqual(sorted(qeapp.LINK_SCHEMES), sorted(re.findall(r'android:scheme="(\w+)"', xml)))

    def test_an_empty_inbox(self):
        inbox = _Inbox()
        out, logged = [], []
        self.assertEqual(0, take_links(inbox, out.append, logged.append))
        self.assertEqual([], out)
        self.assertEqual([], logged)
        self.assertEqual(1, inbox.takes)


class TestTheTakeGate(unittest.TestCase):

    def test_nothing_taken_before_the_material3_root(self):
        # C2: a wake-up before the root was created takes nothing; the links wait in the inbox
        inbox = _Inbox([LINK_A, LINK_B])
        c = _Controller(inbox, m3_root=False)
        c.on_new_intent(object())
        c.startup_finished()
        self.assertEqual(0, inbox.takes)
        self.assertEqual([], _emitted(c))
        self.assertEqual([LINK_A, LINK_B], inbox.links)

    def test_every_waiting_link_at_startup_finished(self):
        # C2: with the Material 3 root, startup_finished takes every waiting link, oldest first
        inbox = _Inbox([LINK_A, LINK_B])
        c = _Controller(inbox, m3_root=True)
        c.startup_finished()
        self.assertEqual([LINK_A, LINK_B], _emitted(c))
        self.assertEqual(3, inbox.takes)
        self.assertEqual([()], c.startupFinished.emitted)

    def test_a_wake_up_takes_a_link_that_came_later(self):
        inbox = _Inbox()
        c = _Controller(inbox, m3_root=True)
        c.startup_finished()
        inbox.links.append(LINK_B)
        c.on_new_intent(object())
        self.assertEqual([()], c._linksWaiting.emitted)
        self.assertEqual([LINK_B], _emitted(c))

    def test_a_text_without_a_scheme_is_no_link_on_android(self):
        # only a computer passes everything on: its texts come from the command line, and run_electrum looked at them
        address, invoice = 'bcrt1qg84kmezl3xxndhf6ge5kl8qfa7w4rqtr0qcmw0', 'lnbcrt10u1pexample'
        for android, passed_on in ((True, [LINK_A]), (False, [address, LINK_A, invoice])):
            with self.subTest(android=android):
                inbox = _Inbox([address, LINK_A, invoice])
                c = _Controller(inbox, android=android, m3_root=True)
                c.on_new_intent(object())
                self.assertEqual(passed_on, _emitted(c))
                self.assertEqual([], inbox.links)

    def test_nothing_taken_while_the_app_closes(self):
        # C3 (check v1 E5): wantClose is set before every Material 3 quit; a wake-up then takes nothing, the link
        # stays for the saved state
        inbox = _Inbox([LINK_A])
        c = _Controller(inbox, m3_root=True, want_close=True)
        c.on_new_intent(object())
        c.startup_finished()
        self.assertEqual(0, inbox.takes)
        self.assertEqual([], _emitted(c))
        self.assertEqual([LINK_A], inbox.links)

    def test_a_failing_inbox_does_not_escape(self):
        inbox = _Inbox()
        inbox.take = mock.Mock(side_effect=RuntimeError('jnius'))
        c = _Controller(inbox, m3_root=True)
        c.on_new_intent(object())
        self.assertEqual([], _emitted(c))
        self.assertEqual(1, inbox.take.call_count)


class TestLinkShown(unittest.TestCase):

    def test_done_once_on_android(self):
        # C4b
        inbox = _Inbox()
        c = _Controller(inbox)
        c.linkShown()
        self.assertEqual(1, inbox.dones)

    def test_nothing_off_android(self):
        c = _Controller(None, android=False)
        c.linkShown()  # no inbox looked up off Android, nothing raised
        self.assertIsNone(c._link_inbox)

    def test_a_failing_done_does_not_escape(self):
        inbox = _Inbox()
        inbox.done = mock.Mock(side_effect=RuntimeError('jnius'))
        c = _Controller(inbox)
        c.linkShown()
        self.assertEqual(1, inbox.done.call_count)


class TestBindIntent(unittest.TestCase):

    def test_binds_the_wake_up_and_never_reads_the_activity_intent(self):
        # C4: the intent a restored activity still carries is not Python's to read any more (plan v2 D1/D3)
        inbox = _Inbox([LINK_A])
        c = _Controller(inbox)
        p4a_activity = mock.Mock()
        python_activity = mock.Mock()
        with mock.patch.object(qeapp, 'activity', p4a_activity, create=True), \
                mock.patch.object(qeapp, 'jpythonActivity', python_activity, create=True):
            c.bindIntent()
        self.assertEqual([mock.call(on_new_intent=c.on_new_intent)], p4a_activity.bind.call_args_list)
        self.assertEqual(0, python_activity.getIntent.call_count)
        self.assertEqual(0, inbox.takes)
        self.assertEqual([], _emitted(c))

    def test_nothing_off_android(self):
        c = _Controller(_Inbox(), android=False)
        p4a_activity = mock.Mock()
        with mock.patch.object(qeapp, 'activity', p4a_activity, create=True):
            c.bindIntent()
        self.assertEqual(0, p4a_activity.bind.call_count)


class TestTheMaterial3Root(unittest.TestCase):
    """C2b (check v1 E3, check v2 E19): the REAL ElectrumQmlApplication.objectCreated, called by the engine's fake for
    each load, with this file's controller in place of the app's"""

    def setUp(self):
        self._base = tempfile.mkdtemp(prefix="electrum-unittest-base-")
        self.addCleanup(shutil.rmtree, self._base)
        self.config = SimpleConfig({'electrum_path': os.path.join(self._base, "electrum")})

    def _load(self, fail):
        app = _FakeAppWithRealSlot(self.config, fail=fail)
        inbox = _Inbox([LINK_A])
        app.appController = _Controller(inbox)
        gui = types.SimpleNamespace(config=self.config, logger=get_logger('test_qml_intent_inbox'), app=app,
                                    M3_MAIN_QML=ElectrumGui.M3_MAIN_QML, STARTUP_ERROR_QML=ElectrumGui.STARTUP_ERROR_QML)
        ElectrumGui._load_main_qml(gui)
        return app, inbox

    def test_the_startup_error_screen_takes_nothing(self):
        app, inbox = self._load(fail=(MATERIAL3,))
        self.assertEqual([MATERIAL3, STARTUP_ERROR], [x['path'] for x in app.engine.loads])
        self.assertIs(False, app.appController._m3_root)
        self.assertEqual(0, inbox.takes)
        self.assertEqual([], _emitted(app.appController))
        self.assertEqual([LINK_A], inbox.links)

    def test_the_material3_root_takes(self):
        app, inbox = self._load(fail=())
        self.assertEqual([MATERIAL3], [x['path'] for x in app.engine.loads])
        self.assertIs(True, app.appController._m3_root)
        self.assertEqual([LINK_A], _emitted(app.appController))
        self.assertEqual(2, inbox.takes)

    def test_a_failing_lookup_of_the_inbox_does_not_escape(self):
        # review A3: the lookup of the Java class fails (an APK without it, a jnius error) while the Material 3 root is
        # created: the real objectCreated returns, startup_finished has run, nothing is taken, one error line says why
        app = _FakeAppWithRealSlot(self.config, fail=())
        c = _Controller(None)  # on Android, the inbox not looked up yet
        app.appController = c
        lookup = mock.Mock(side_effect=RuntimeError('Class not found'))
        gui = types.SimpleNamespace(config=self.config, logger=get_logger('test_qml_intent_inbox'), app=app,
                                    M3_MAIN_QML=ElectrumGui.M3_MAIN_QML, STARTUP_ERROR_QML=ElectrumGui.STARTUP_ERROR_QML)
        with mock.patch.object(qeapp, 'autoclass', lookup, create=True), self.assertLogs(c.logger, 'ERROR') as said:
            try:
                ElectrumGui._load_main_qml(gui)
            except Exception as e:
                self.fail(f'the failing lookup escaped the creation of the root: {type(e).__name__}: {e}')
        self.assertEqual(['payment links not taken: RuntimeError: Class not found'],
                         [r.getMessage() for r in said.records])
        self.assertEqual([mock.call('org.electrum.launch.IntentInbox')], lookup.call_args_list)
        self.assertEqual([MATERIAL3], [x['path'] for x in app.engine.loads])
        self.assertIs(True, c._m3_root)
        self.assertEqual([()], c.startupFinished.emitted)
        self.assertEqual([], _emitted(c))
        self.assertIsNone(c._link_inbox)


_WAKE_DRIVER = r'''
import json, sys, threading, time, types
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QCoreApplication, QEventLoop, QObject, Qt, QUrl, pyqtSignal
from electrum.simple_config import SimpleConfig
from electrum.gui.qml import qeapp
from electrum.gui.qml.qeconfig import QEConfig

app = QCoreApplication(sys.argv[:1])
QEConfig(SimpleConfig({'electrum_path': sys.argv[2]}))


class Daemon(QObject):  # QEDaemon.instance: only what the controller's __init__ connects to
    walletLoaded = pyqtSignal()


qeapp.QEDaemon.instance = Daemon()


class Inbox:  # the Java side (IntentInbox): the links it filed; each take() recorded: did it run on Qt's main thread
    def __init__(self):
        self.links = []
        self.takes = []

    def take(self):
        self.takes.append(threading.current_thread() is threading.main_thread())
        return self.links.pop(0) if self.links else None


class Marker(QObject):  # posted after a wake-up: once it has run, the wake-up's own queued event has run too
    ping = pyqtSignal()


inbox = Inbox()
looked_up = []


def autoclass(name):  # jnius: the Java class of that name
    looked_up.append(name)
    return {'org.electrum.launch.IntentInbox': inbox}[name]


android = sys.argv[6:] == ['android']
if android:
    qeapp.platform.is_android = lambda: True
    qeapp.autoclass = autoclass
    qeapp.activity = types.SimpleNamespace(bind=lambda **listeners: None)
    qeapp.systemSdkVersion = 28  # (no shared files to look after)
controller = qeapp.QEAppController(types.SimpleNamespace(), types.SimpleNamespace(plugins={}))  # the REAL __init__
if not android:
    controller._link_inbox = inbox  # the lookup's answer (off Android there is no Java class to look up)
emitted = []
controller.uriReceived.connect(emitted.append)
marker, seen = Marker(), []
marker.ping.connect(lambda: seen.append(True), Qt.ConnectionType.QueuedConnection)


def wake_up():  # p4a calls on_new_intent on Android's UI thread, never Qt's
    android_ui = threading.Thread(target=controller.on_new_intent, args=(None,))
    android_ui.start()
    android_ui.join()


def run_the_loop():  # the event loop, until the marker posted now has run
    del seen[:]
    marker.ping.emit()
    t0 = time.monotonic()
    while not seen and time.monotonic() - t0 < 5:  # a hang guard only
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)


class Application:  # what the REAL objectCreated uses of ElectrumQmlApplication
    objectCreated = qeapp.ElectrumQmlApplication.objectCreated

    def __init__(self):
        self._valid = True
        self.appController = controller
        self.engine = types.SimpleNamespace(objectCreated=types.SimpleNamespace(disconnect=lambda slot: None))


out = {}
inbox.links.append(sys.argv[4])  # a link filed at the activity's creation (a cold start by a link)
wake_up()
run_the_loop()
out['before_the_root'] = len(inbox.takes)
Application().objectCreated(QObject(), QUrl(sys.argv[3]))  # the Material 3 root: the take at startup_finished
out['at_startup'] = len(inbox.takes)
inbox.links.append(sys.argv[5])  # a link IntentInbox's listener filed while the app is open
wake_up()
out['after_the_wake_up'] = len(inbox.takes)
run_the_loop()
out.update(after_the_events=len(inbox.takes), on_the_main_thread=inbox.takes, emitted=emitted, marker=len(seen))
if android:
    out['looked_up'] = looked_up
print('JSON ' + json.dumps(out), flush=True)
'''


class TestTheWakeUpOnTheRealController(unittest.TestCase):
    """review B1: the wake-up's wiring is the product's (QEAppController.__init__ connects _linksWaiting to _take_links,
    queued), not a double's; and the take gate starts closed in the product's own __init__ (the fixer's mutation). The
    REAL controller in a subprocess (a Qt core application, a stub Java side): a link filed, the wake-up called from a
    thread that is not Qt's (as p4a calls it from Android's UI thread) and the event loop run, all before the root
    exists; the root created through the real objectCreated; a second link, a wake-up, the event loop."""

    def play(self, *how):
        path = tempfile.mkdtemp(prefix='intent-inbox-data-')
        self.addCleanup(shutil.rmtree, path)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        proc = subprocess.run([sys.executable, '-c', _WAKE_DRIVER, ROOT, path, MATERIAL3, LINK_A, LINK_B, *how],
                              capture_output=True, text=True, env=env, timeout=240)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        return json.loads(lines[-1][5:])

    def test_a_link_before_the_root_and_a_link_while_the_app_is_open(self):
        # nothing taken before the root, though the loop ran; at the root the first link and the empty answer; none on
        # the waking thread; then, from the event loop, the second link and the empty answer; every take on Qt's main
        # thread; the marker ran once after each run of the loop
        self.assertEqual({'before_the_root': 0, 'at_startup': 2, 'after_the_wake_up': 2, 'after_the_events': 4,
                          'on_the_main_thread': [True, True, True, True], 'emitted': [LINK_A, LINK_B], 'marker': 1},
                         self.play())

    def test_on_android_the_controller_finds_the_java_inbox(self):
        # the same steps; nobody gives the controller an inbox: its own __init__ must leave the place to the Java class
        seen = self.play('android')
        self.assertEqual((['org.electrum.launch.IntentInbox'], [LINK_A, LINK_B]), (seen['looked_up'], seen['emitted']))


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


def _flat(text: str) -> str:
    return ' '.join(text.split())


class TestIntentInboxLinters(unittest.TestCase):
    """linter: C5 (IntentInbox.java), C6 (CloseExit.java, the link's restart), C7 (LaunchMotion.java), C8 (main.qml)

    The two caps of the inbox (review B4) are pinned here as text only; no cell runs the Java, and no device run of
    the track reached either. Their closure, each with what would falsify it on a device:
    - MAX_LINKS (links kept, in flight and waiting). Links delivered before the take (a cold start, links sent during
      the splash): the one beyond the cap drops the OLDEST waiting link with the line "... the oldest waiting
      dropped", and QML receives every later link and not the first. Links taken while no wallet view consumes them
      (all in flight): the one beyond the cap is itself not kept, with the line "a link not kept (...), ... in flight,
      none waiting". A device run of MAX_LINKS + 1 links that shows a newer link lost, the first one shown, or a loss
      with neither line falsifies it.
    - MAX_SAVED_TOTAL (chars saved or carried in all) and MAX_SAVED_CHARS (one link): a link that does not fit is
      skipped with the line "a link of ... chars is not saved" and the links after it are still saved, in order.
      Links whose total exceeds MAX_SAVED_TOTAL, Home, the process killed, the app reopened from recents: a restore
      whose "saved links" count is not the number of links that fit, or a skipped link with no line, falsifies it."""

    JAVA_DIR = ('electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'launch')

    def test_the_offer_rule(self):
        # C5, plan v2 D1 + check v1 E1: the activity's own intent is a delivery only when created without saved state
        # and not from the recents history; the listener is registered first; the saved links are read only then
        code = _read(*self.JAVA_DIR, 'IntentInbox.java')
        created = _brace_block(code, code.index('public void onActivityCreated(final Activity activity, Bundle state) {'))
        flat = _flat(created)
        listener = flat.index('registerNewIntentListener(')
        restored = flat.index('if (state != null) {')
        state_block = _flat(_brace_block(created, created.index('if (state != null) {')))
        self.assertTrue(state_block.endswith('return; }'), state_block[-60:])
        self.assertNotIn('getIntent()', state_block)
        # review A2: the saved links are read back at the first creation of the process only (plan v2 D2)
        self.assertIn('ArrayList<String> saved = first ? state.getStringArrayList(SAVED) : null;', state_block)
        latch = flat.index('boolean first; synchronized (LOCK) { first = !created; created = true; }')
        self.assertLess(listener, latch)
        self.assertLess(latch, restored)
        self.assertEqual(1, len(re.findall(r'\bcreated = ', code)))
        history = flat.index('if ((intent.getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0) {')
        history_block = _flat(_brace_block(created, created.index('if ((intent.getFlags()')))
        self.assertTrue(history_block.endswith('return; }'), history_block[-60:])
        carried = flat.index('intent.getStringArrayExtra(CARRIED)')
        own = flat.index('offer(intent.getDataString(), "created");')
        self.assertLess(listener, restored)
        self.assertLess(restored, flat.index('activity.getIntent()'))
        self.assertLess(flat.index('activity.getIntent()'), history)
        self.assertLess(history, carried)
        self.assertLess(carried, own)
        self.assertEqual(1, code.count('activity.getIntent()'))

    def test_the_keys_caps_and_schemes(self):
        # C5, check v1 E8 and check v2 E24: the keys, the caps (literals of the plan), the schemes equal to Python's
        # and compared in lower case
        code = _read(*self.JAVA_DIR, 'IntentInbox.java')
        self.assertIn('static final String SAVED = "org.electrum.launch.IntentInbox.waiting";', code)
        self.assertIn('static final String CARRIED = "org.electrum.launch.IntentInbox.carried";', code)
        self.assertIn('static final int MAX_LINKS = 16;', code)
        self.assertIn('static final int MAX_SAVED_CHARS = 4096;', code)
        self.assertIn('static final int MAX_SAVED_TOTAL = 32768;', code)
        schemes = re.search(r'static final String\[\] SCHEMES = \{([^}]*)\};', code).group(1)
        self.assertEqual(['bitcoin', 'lightning', 'lnurlp', 'lnurlw', 'keyauth'], re.findall(r'"(\w+)"', schemes))
        self.assertEqual(('bitcoin', 'lightning', 'lnurlp', 'lnurlw', 'keyauth'), qeapp.LINK_SCHEMES)  # BR-567
        is_link = _flat(_brace_block(code, code.index('static boolean isLink(String data) {')))
        self.assertIn('String scheme = data.substring(0, colon).toLowerCase(Locale.ROOT);', is_link)
        kept = _flat(_brace_block(code, code.index('static ArrayList<String> kept() {')))
        self.assertIn('all.addAll(inFlight); all.addAll(waiting);', kept)
        self.assertIn('if (data.length() > MAX_SAVED_CHARS || total + data.length() > MAX_SAVED_TOTAL) {', kept)
        save = _flat(_brace_block(code, code.index('public void onActivitySaveInstanceState(Activity activity, '
                                                   'Bundle state) {')))
        self.assertIn('ArrayList<String> links = kept(); if (!links.isEmpty()) state.putStringArrayList(SAVED, links);',
                      save)
        take = _flat(_brace_block(code, code.index('public static String take() {')))
        self.assertIn('String data = waiting.remove(0); inFlight.add(data); return data;', take)
        done = _flat(_brace_block(code, code.index('public static void done() {')))
        self.assertIn('synchronized (LOCK) { inFlight.clear(); }', done)

    def test_the_caps_drop_the_oldest_and_skip_what_does_not_fit(self):
        # C5, review B4 (and A4): beyond MAX_LINKS the OLDEST waiting link goes (index 0 of the FIFO), or, when none
        # waits, the new link is not kept, with a warning that counts and names no link; a saved or carried link
        # that does not fit is skipped and the rest kept in order (continue, not break). The caps' values are pinned
        # by test_the_keys_caps_and_schemes (literals of the plan, check v1 E8)
        code = _read(*self.JAVA_DIR, 'IntentInbox.java')
        offer = _flat(_brace_block(code, code.index('static void offer(String data, String how) {')))
        self.assertIn('synchronized (LOCK) { if (waiting.size() + inFlight.size() >= MAX_LINKS) { '
                      'if (waiting.isEmpty()) { '
                      'Log.w(TAG, "a link not kept (" + how + "), " + inFlight.size() + " in flight, none waiting"); '
                      'return; } '
                      'waiting.remove(0); dropped = true; } '
                      'waiting.add(data); kept = waiting.size(); }', offer)
        self.assertIn('(dropped ? "; the oldest waiting dropped" : "")', offer)
        kept =_flat(_brace_block(code, code.index('static ArrayList<String> kept() {')))
        self.assertIn('for (String data : all) { '
                      'if (data.length() > MAX_SAVED_CHARS || total + data.length() > MAX_SAVED_TOTAL) { '
                      'Log.w(TAG, "a link of " + data.length() + " chars is not saved"); continue; } '
                      'out.add(data); total += data.length(); }', kept)

    def test_the_closing_hand_over(self):
        # C5, check v2 E20: while the app closes the link goes to CloseExit unfiled; it is filed only when nothing
        # was started
        code = _read(*self.JAVA_DIR, 'IntentInbox.java')
        delivered = _flat(_brace_block(code, code.index('static void delivered(Activity activity, Intent intent) {')))
        self.assertIn('if (CloseExit.restartWithLink(activity, data)) return; offer(data, "new intent");', delivered)
        self.assertEqual(1, code.count('CloseExit.restartWithLink('))
        self.assertEqual(1, code.count('offer(data, "new intent")'))
        for method in ('public void onActivityCreated(final Activity activity, Bundle state) {',
                       'public void onActivitySaveInstanceState(Activity activity, Bundle state) {',
                       'static void delivered(Activity activity, Intent intent) {'):
            body = _brace_block(code, code.index(method))
            self.assertTrue(body.split('{', 1)[1].lstrip().startswith('try {'), method)
            self.assertIn('catch (Throwable e)', body, method)

    def test_the_restart_with_a_link(self):
        # C6, plan v2 D4 b + check v1 E7: Android 13+, while ending and not restarted; our class, the link as data;
        # the restart taken only once the start was asked, then the kill; the fresh start carries the inbox's links
        # and grants nothing
        code = _read(*self.JAVA_DIR, 'CloseExit.java')
        body = _flat(_brace_block(code, code.index('static boolean restartWithLink(Activity activity, String data) {')))
        self.assertIn('synchronized (LOCK) { if (!ending || restarted || Build.VERSION.SDK_INT < 33) return false; }',
                      body)
        self.assertIn('Intent launch = new Intent(Intent.ACTION_VIEW, Uri.parse(data)); '
                      'launch.setClass(activity, activity.getClass());', body)
        start = body.index('if (!startFresh(activity, launch, ')
        taken = body.index('synchronized (LOCK) { restarted = true; }')
        kill = body.index('Process.killProcess(Process.myPid()); return true;')
        self.assertLess(start, taken)
        self.assertLess(taken, kill)
        fresh = _flat(_brace_block(code, code.index('private static boolean startFresh(Activity activity, '
                                                    'Intent launch, String line) {')))
        self.assertIn('String[] carried = IntentInbox.carried(); if (carried.length > 0) '
                      'launch.putExtra(IntentInbox.CARRIED, carried);', fresh)
        self.assertLess(fresh.index('launch.putExtra(IntentInbox.CARRIED'), fresh.index('activity.startActivity('))
        self.assertNotIn('FLAG_GRANT', code)
        self.assertEqual(2, code.count('startFresh(activity, launch'))

    def test_launch_motion_registers_the_inbox(self):
        # C7
        code = _read(*self.JAVA_DIR, 'LaunchMotion.java')
        on_create = _brace_block(code, code.index('public boolean onCreate() {'))
        reg = 'registerActivityLifecycleCallbacks(new IntentInbox());'
        self.assertEqual(1, on_create.count(reg))
        tries = [_brace_block(on_create, m.start()) for m in re.finditer(r'try \{', on_create)]
        own = [t for t in tries if reg in t]
        self.assertEqual(1, len(own))
        self.assertNotIn('new CloseExit()', own[0])

    def test_main_qml_says_when_the_link_was_consumed(self):
        # C8, plan v2 D3 + check v1 E2: pendingIntent emptied by the payment flow -> linkShown; nowhere else
        code = _read('electrum', 'gui', 'qml', 'components_m3', 'main.qml')
        self.assertIn('onPendingIntentChanged: { if (!pendingIntent) AppController.linkShown() }', _flat(code))
        self.assertEqual(1, code.count('AppController.linkShown()'))
