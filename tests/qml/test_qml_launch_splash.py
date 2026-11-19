"""Platurum, Android: Qt's launch splash is sticky and the app hides it after the first frame of its window
(qeapp.LaunchSplash, wired by ElectrumGui._watch_launch_splash; track launch-frame, BR-18).

The behaviour cells run in a subprocess with a QGuiApplication on the offscreen platform, because the watched roots
must be real QQuickWindow objects: LaunchSplash takes anything else for "no window". The fake roots are Python
subclasses of QQuickWindow whose isVisible()/update() are overridden where a cell needs it, and whose frameSwapped
is emitted by the cell (from a QThread where the render thread would emit it). Two cells load real QML windows
(the startup error screen; an ApplicationWindow shown by a timer, as main.qml shows itself). `hide` is a recorder of
the durations it is asked for; the Android binding is driven through a fake activity.

Expected values are literals of the plan of track launch-frame (v2 + edits of its check): 200 for the fade after the
first frame, 0 for every other path, 3000 for the bound, the reasons 'first frame', 'bound', 'no window',
'watch failed'; never read from LaunchSplash itself. A cell waits for an event with a hang guard only; what it
asserts is the list of recorded calls and the state at return.

TestLaunchSplashWiring is a linter: it reads electrum/gui/qml/__init__.py and qeapp.py as text.
"""
import json
import os
import re
import subprocess
import sys
import unittest

from electrum.gui.qml.qeapp import LaunchSplash

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STARTUP_ERROR = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'StartupError.qml')

_SCRIPT = r'''
import gc, json, logging, os, sys, time
sys.path.insert(0, os.getcwd())
from types import SimpleNamespace
from PyQt6.QtCore import QObject, QThread, QTimer, QEventLoop, QUrl, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQuick import QQuickWindow
from PyQt6.QtQml import QQmlApplicationEngine

app = QGuiApplication(sys.argv[:1])
from electrum.gui.qml import qeapp, ElectrumGui
from electrum.gui.qml.qeapp import LaunchSplash

logs = []
class _H(logging.Handler):
    def emit(self, record):
        logs.append(record.getMessage())
_lg = logging.getLogger('electrum')
_lg.addHandler(_H())
_lg.setLevel(logging.INFO)

calls = []
state = {}
def recorder(ms):
    calls.append(ms)
    w = state.get('window')
    if w is not None:
        state.setdefault('visible_at_hide', w.isVisible())

def spin(until, guard_ms):
    t0 = time.monotonic()
    while not until() and (time.monotonic() - t0) * 1000 < guard_ms:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        time.sleep(0.005)

def settle(ms):
    spin(lambda: False, ms)

class FakeWin(QQuickWindow):
    def __init__(self, visible=False, update_emits=False, update_raises=False, name=''):
        super().__init__()
        self._visible = visible
        self._update_emits = update_emits
        self._update_raises = update_raises
        self.update_calls = 0
        self.setObjectName(name)
    def isVisible(self):
        return self._visible
    def update(self):
        self.update_calls += 1
        if self._update_raises:
            raise RuntimeError('update failed')
        if self._update_emits:
            QTimer.singleShot(0, self.frameSwapped.emit)

class Emitter(QThread):
    def __init__(self, w):
        super().__init__()
        self.w = w
    def run(self):
        self.w.frameSwapped.emit()

def emit_from_thread(w):
    t = Emitter(w)
    t.start()
    t.wait()

out = {}
case = sys.argv[1]

if case == 'frame_first':
    w = FakeWin()
    s = LaunchSplash(recorder, bound_ms=5000)
    s.watch(w)
    out['at_return'] = list(calls)
    emit_from_thread(w)
    spin(lambda: calls, 3000)
    out['after_frame'] = list(calls)
    emit_from_thread(w)
    settle(200)
    out['timer_active'] = s._timer.isActive()

elif case == 'bound_first':
    w = FakeWin()
    s = LaunchSplash(recorder, bound_ms=50)
    s.watch(w)
    out['at_return'] = list(calls)
    spin(lambda: calls, 3000)
    out['after_bound'] = list(calls)
    emit_from_thread(w)
    settle(200)

elif case == 'none':
    s = LaunchSplash(recorder, bound_ms=50)
    s.watch(None)
    out['at_return'] = list(calls)
    settle(200)

elif case == 'not_a_window':
    class Obj(QObject):
        frameSwapped = pyqtSignal()
    o = Obj()
    s = LaunchSplash(recorder, bound_ms=50)
    s.watch(o)
    out['at_return'] = list(calls)
    o.frameSwapped.emit()
    settle(200)

elif case == 'hide_raises':
    def raising(ms):
        calls.append(ms)
        if ms > 0:
            raise RuntimeError('no such method')
    w = FakeWin()
    s = LaunchSplash(raising, bound_ms=5000)
    s.watch(w)
    emit_from_thread(w)
    spin(lambda: len(calls) >= 2, 3000)
    settle(200)

elif case == 'drawn_before':
    w = FakeWin(visible=True, update_emits=True)
    w.frameSwapped.emit()  # its first frame, drawn before anybody watched
    app.processEvents()
    s = LaunchSplash(recorder, bound_ms=2000)
    s.watch(w)
    spin(lambda: calls, 3000)
    out['update_calls'] = w.update_calls

elif case == 'update_raises':
    w = FakeWin(visible=True, update_raises=True)
    s = LaunchSplash(recorder, bound_ms=100)
    s.watch(w)
    out['at_return'] = list(calls)
    emit_from_thread(w)
    settle(400)

elif case == 'visible_no_frame':
    w = FakeWin(visible=True)  # shown at load (as StartupError.qml), and update() brings no frame
    s = LaunchSplash(recorder, bound_ms=50)
    s.watch(w)
    out['at_return'] = list(calls)
    spin(lambda: calls, 3000)
    out['update_calls'] = w.update_calls

elif case == 'binding':
    class Activity:
        def __init__(self):
            self.args = []
        def hideSplashScreen(self, ms):
            self.args.append(ms)
    a1, a2 = Activity(), Activity()
    w1, w2 = FakeWin(), FakeWin()
    s1 = LaunchSplash(qeapp.make_android_hide(a1), bound_ms=5000)
    s1.watch(w1)
    emit_from_thread(w1)
    spin(lambda: a1.args, 3000)
    s2 = LaunchSplash(qeapp.make_android_hide(a2), bound_ms=50)
    s2.watch(w2)
    spin(lambda: a2.args, 3000)
    out['frame_args'] = a1.args
    out['bound_args'] = a2.args

elif case in ('real_startup_error', 'real_shown_by_timer'):
    engine = QQmlApplicationEngine()
    if case == 'real_startup_error':
        engine.load(QUrl.fromLocalFile(sys.argv[2]))
    else:
        engine.loadData(b'import QtQuick\nimport QtQuick.Controls\n'
                        b'ApplicationWindow { id: win; visible: false; width: 200; height: 300\n'
                        b'  Timer { interval: 10; running: true; onTriggered: win.visible = true } }')
    roots = engine.rootObjects()
    out['roots'] = len(roots)
    state['window'] = roots[-1]
    out['visible_at_watch'] = roots[-1].isVisible()
    s = LaunchSplash(recorder, bound_ms=10000)
    s.watch(roots[-1])
    spin(lambda: calls, 8000)
    out['visible_at_hide'] = state.get('visible_at_hide')

elif case.startswith('wire_'):
    # ElectrumGui._load_main_qml + _watch_launch_splash on a fake GUI object whose app is a QObject (the watcher's
    # parent) and whose engine makes FakeWin roots: the Material 3 root not yet visible (main.qml shows itself after
    # app.exec()), the startup error root visible at load (StartupError.qml: visible: true), whose frame comes only
    # when it is asked for one
    M3 = ElectrumGui.M3_MAIN_QML
    SE = ElectrumGui.STARTUP_ERROR_QML
    fail = {'wire_m3': (), 'wire_m3_bound': (), 'wire_startup_error': (M3,), 'wire_both_failed': (M3, SE),
            'wire_desktop': ()}[case]
    class Sig:
        def __init__(self):
            self.slots = []
        def connect(self, f):
            self.slots.append(f)
        def disconnect(self, f):
            if f not in self.slots:
                raise TypeError('not connected')
            self.slots.remove(f)
    class Engine:
        def __init__(self, app):
            self.app = app
            self.roots = []
            self.objectCreated = Sig()
        def load(self, path):
            if path in fail:
                for f in list(self.objectCreated.slots):
                    f(None, path)
                return
            w = FakeWin(visible=(path == SE), update_emits=True, name=os.path.basename(path))
            self.roots.append(w)
        def rootObjects(self):
            return list(self.roots)
    class App(QObject):
        def __init__(self):
            super().__init__()
            self._valid = True
            self.engine = Engine(self)
            self.engine.objectCreated.connect(self.objectCreated)
        def objectCreated(self, obj, url):
            self.engine.objectCreated.disconnect(self.objectCreated)
            if obj is None:
                self._valid = False
    fake_app = App()
    gui = SimpleNamespace(app=fake_app, logger=logging.getLogger('electrum.test'), M3_MAIN_QML=M3,
                          STARTUP_ERROR_QML=SE)
    # this process imported qeapp fresh and is not Android: the desktop case keeps the module's own default, every
    # other case puts the recorder in its place
    out['default_hide'] = repr(qeapp.android_hide_splash)
    if case != 'wire_desktop':
        qeapp.android_hide_splash = recorder
    ElectrumGui._load_main_qml(gui)
    ElectrumGui._watch_launch_splash(gui)
    out['at_return'] = list(calls)
    out['has_handle'] = hasattr(gui, '_launch_splash')
    out['watchers_in_app'] = len([c for c in fake_app.children() if isinstance(c, LaunchSplash)])
    if out['has_handle']:
        out['parent_is_app'] = gui._launch_splash.parent() is fake_app
        del gui._launch_splash  # from here only the Qt parent can keep the watcher alive
    gc.collect()
    roots = fake_app.engine.rootObjects()
    out['roots'] = [r.objectName() for r in roots]
    if case in ('wire_m3', 'wire_startup_error'):
        if case == 'wire_m3':
            emit_from_thread(roots[-1])
        spin(lambda: calls, 3000)
        out['update_calls'] = [r.update_calls for r in roots]
    elif case == 'wire_m3_bound':
        spin(lambda: calls, 6000)
    else:
        settle(300)

out['calls'] = calls
out['logs'] = [m for m in logs if 'launch splash' in m]
print('JSON ' + json.dumps(out))
'''


def run_case(case, *args):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _SCRIPT, case, *args], capture_output=True, text=True, env=env,
                          cwd=ROOT, timeout=120)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if proc.returncode != 0 or not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    return json.loads(lines[-1][5:])


def hidden_lines(out):
    return [m for m in out['logs'] if m.startswith('launch splash hidden: ')]


def reasons(out):
    return [re.match(r'launch splash hidden: ([a-z ]+), -?\d+ ms after the root loaded$', m).group(1)
            for m in hidden_lines(out)]


class TestLaunchSplashPaths(unittest.TestCase):

    def test_first_frame_hides_with_the_fade_once(self):  # B2
        out = run_case('frame_first')
        self.assertEqual(out['at_return'], [])
        self.assertEqual(out['after_frame'], [200])
        self.assertEqual(out['calls'], [200])  # a second frame changes nothing
        self.assertIs(out['timer_active'], False)
        self.assertEqual(reasons(out), ['first frame'])

    def test_bound_hides_at_once_when_no_frame_comes(self):  # B3
        out = run_case('bound_first')
        self.assertEqual(out['at_return'], [])
        self.assertEqual(out['after_bound'], [0])
        self.assertEqual(out['calls'], [0])  # a late frame changes nothing
        self.assertEqual(reasons(out), ['bound'])

    def test_no_root_hides_at_once(self):  # B4
        out = run_case('none')
        self.assertEqual(out['at_return'], [0])
        self.assertEqual(out['calls'], [0])
        self.assertEqual(reasons(out), ['no window'])

    def test_a_root_that_is_not_a_window_hides_at_once(self):  # B10: step 1 of watch() only
        out = run_case('not_a_window')
        self.assertEqual(out['at_return'], [0])
        self.assertEqual(out['calls'], [0])
        self.assertEqual(reasons(out), ['no window'])

    def test_a_failed_fade_is_retried_once_at_once(self):  # B5
        out = run_case('hide_raises')
        self.assertEqual(out['calls'], [200, 0])
        self.assertEqual(reasons(out), ['first frame'])
        self.assertEqual([m for m in out['logs'] if 'hide failed' in m], ['launch splash: hide failed (200 ms)'])

    def test_a_window_drawn_before_the_watch_is_asked_for_a_frame(self):  # B9
        out = run_case('drawn_before')
        self.assertEqual(out['calls'], [200])
        self.assertEqual(out['update_calls'], 1)
        self.assertEqual(reasons(out), ['first frame'])

    def test_a_failed_watch_hides_at_once_and_only_once(self):  # B10b
        out = run_case('update_raises')
        self.assertEqual(out['at_return'], [0])
        self.assertEqual(out['calls'], [0])  # neither the frame nor the bound hides again
        self.assertEqual(reasons(out), ['watch failed'])
        self.assertEqual([m for m in out['logs'] if not m.startswith('launch splash hidden: ')],
                         ['launch splash: watch failed'])

    def test_bound_hides_a_visible_window_that_never_draws(self):  # the StartupError path when update() brings no frame
        out = run_case('visible_no_frame')
        self.assertEqual(out['at_return'], [])
        self.assertEqual(out['calls'], [0])
        self.assertEqual(out['update_calls'], 1)
        self.assertEqual(reasons(out), ['bound'])

    def test_android_binding_passes_the_duration_to_the_activity(self):  # B11
        out = run_case('binding')
        self.assertEqual(out['frame_args'], [200])
        self.assertEqual(out['bound_args'], [0])


class TestLaunchSplashRealWindows(unittest.TestCase):
    """B6: frameSwapped of real QML windows reaches the watcher."""

    def test_startup_error_screen(self):  # B6a: visible at load
        out = run_case('real_startup_error', STARTUP_ERROR)
        self.assertEqual(out['roots'], 1)
        self.assertIs(out['visible_at_watch'], True)
        self.assertEqual(out['calls'], [200])
        self.assertIs(out['visible_at_hide'], True)
        self.assertEqual(reasons(out), ['first frame'])

    def test_window_shown_by_a_timer_after_the_watch(self):  # B6b: as main.qml (coverTimer -> app.visible)
        out = run_case('real_shown_by_timer')
        self.assertEqual(out['roots'], 1)
        self.assertIs(out['visible_at_watch'], False)
        self.assertEqual(out['calls'], [200])
        self.assertIs(out['visible_at_hide'], True)
        self.assertEqual(reasons(out), ['first frame'])


class TestLaunchSplashWiringBehaviour(unittest.TestCase):
    """B7: ElectrumGui._load_main_qml + _watch_launch_splash with the REAL watcher; after the handle is deleted and
    gc.collect(), only the watcher's Qt parent (the app) keeps it alive."""

    def test_material3_root_first_frame(self):
        out = run_case('wire_m3')
        self.assertEqual(out['roots'], ['main.qml'])
        self.assertIs(out['has_handle'], True)
        self.assertIs(out['parent_is_app'], True)
        self.assertEqual(out['watchers_in_app'], 1)
        self.assertEqual(out['at_return'], [])
        self.assertEqual(out['calls'], [200])
        self.assertEqual(out['update_calls'], [0])  # not visible yet: no frame asked for
        self.assertEqual(reasons(out), ['first frame'])

    def test_material3_root_bound(self):
        out = run_case('wire_m3_bound')
        self.assertIs(out['parent_is_app'], True)
        self.assertEqual(out['calls'], [0])
        self.assertEqual(reasons(out), ['bound'])

    def test_startup_error_root_after_material3_failed(self):
        out = run_case('wire_startup_error')
        self.assertEqual(out['roots'], ['StartupError.qml'])
        self.assertIs(out['parent_is_app'], True)
        self.assertEqual(out['calls'], [200])
        self.assertEqual(out['update_calls'], [1])
        self.assertEqual(reasons(out), ['first frame'])

    def test_both_roots_failed(self):
        out = run_case('wire_both_failed')
        self.assertEqual(out['roots'], [])
        self.assertEqual(out['at_return'], [0])
        self.assertEqual(out['calls'], [0])
        self.assertEqual(reasons(out), ['no window'])

    def test_desktop_builds_no_watcher(self):
        out = run_case('wire_desktop')
        self.assertEqual(out['default_hide'], 'None')  # qeapp's own default off Android, not set by this cell
        self.assertIs(out['has_handle'], False)
        self.assertEqual(out['watchers_in_app'], 0)
        self.assertEqual(out['calls'], [])
        self.assertEqual(out['logs'], [])


class TestLaunchSplashConstants(unittest.TestCase):
    """B8: the bound and the fade of the plan."""

    def test_bound_and_fade(self):
        self.assertEqual(LaunchSplash.BOUND_MS, 3000)
        self.assertEqual(LaunchSplash.FADE_MS, 200)


class TestLaunchSplashWiring(unittest.TestCase):
    """linter: reads electrum/gui/qml/__init__.py and electrum/gui/qml/qeapp.py as text."""

    def test_the_gui_watches_right_after_loading_the_root(self):  # L1
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', '__init__.py'), encoding='utf-8') as f:
            source = f.read()
        init = source[source.index('    def __init__(self, config'):source.index('    def _load_main_qml(self)')]
        self.assertEqual(re.findall(r'^        self\._(?:load_main_qml|watch_launch_splash)\(\)$', init, re.M),
                         ['        self._load_main_qml()', '        self._watch_launch_splash()'])
        self.assertIn('        self._load_main_qml()\n        self._watch_launch_splash()\n', init)

    def test_the_android_block_binds_the_activity(self):  # L2
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'qeapp.py'), encoding='utf-8') as f:
            source = f.read()
        start = source.index('\nif platform.is_android():\n') + 1
        block = re.match(r'if platform\.is_android\(\):\n((?:(?:    .*)?\n)+)', source[start:]).group(1)
        self.assertEqual(re.findall(r'^    android_hide_splash = .*$', block, re.M),
                         ['    android_hide_splash = make_android_hide(jpythonActivity)'])


if __name__ == '__main__':
    unittest.main()
