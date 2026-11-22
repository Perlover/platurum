"""Platurum, Android: a payment link delivered to the app is shown once (track intent-replay, BR-124 and BR-121; plan
v2 + edits E19-E24 of its check).

The links wait in org.electrum.launch.IntentInbox (Java; it decides which intent is a delivery). Python's side, measured
here as behaviour on the real functions of electrum/gui/qml/qeapp.py with a fake inbox: take_links (every waiting link
taken, oldest first, only the link schemes passed to QML), QEAppController's take gate (only into the Material 3 root,
never while the app closes), its wake-up, linkShown (the inbox told that QML consumed the link), bindIntent (no read of
the intent a restored activity still carries), and ElectrumQmlApplication.objectCreated, which says whether the root
is the Material 3 one (driven by the engine's real sequence: Material 3 fails, the startup error screen loads). The
expected values are literals of the plan (the links, the order, the counts of calls), never read from the code.

TestIntentInboxLinters is a linter: it reads IntentInbox.java, CloseExit.java, LaunchMotion.java and main.qml as
text. It is not behaviour coverage: the Java runs only on the device (the track's device runs).
"""
import os
import re
import shutil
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
    """linter: C5 (IntentInbox.java), C6 (CloseExit.java, the link's restart), C7 (LaunchMotion.java), C8 (main.qml)"""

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
        self.assertIn('state.getStringArrayList(SAVED)', state_block)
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
        self.assertEqual(['bitcoin', 'lightning', 'lnurlp', 'lnurlw'], re.findall(r'"(\w+)"', schemes))
        self.assertEqual(('bitcoin', 'lightning', 'lnurlp', 'lnurlw'), qeapp.LINK_SCHEMES)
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
