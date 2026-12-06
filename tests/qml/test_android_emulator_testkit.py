"""Platurum (BR-458, track emu-harness, plan v1 P1/P2 + plan check E2, E3, E6): the emulator probe
(contrib/platurum/emulator/testkit/) on the desktop. Only `build-test-apk.sh --emulator` copies it into a build as
electrum/gui/qml/testkit/; here it is loaded from its source under that name.

Behaviour:
- TestGate (acceptance 4): the probe starts only when ALL three hold — the raw config key `platurum_testkit` exactly True
  (a real SimpleConfig over a config file written as the harness writes it), Android with the package
  app.platurum.test.electrum, a debuggable build — in that order; one log line per refusal; with the key not exactly
  True nothing of Android is asked. Only the inputs are patched (Android, the package, the debuggable flag) and the
  Probe class (a spy: the cell measures the gate, the probe itself runs in TestProbeTree).
- TestHookDoor (E2, E3): the REAL install_build_extensions() finds the probe package and registers it in a hooks dict
  that has no 'init_qml' key (a fresh config loads no plugin); the REAL run_hook('init_qml') then starts the probe; a
  second run_hook('init_qml') (qeapp.setPluginEnabled calls it again) neither asks the gate again nor starts a second probe.
- TestProbeTree (E6): the real probe in a subprocess (offscreen Qt, a small scene with a distinctive text, a closed
  and an open popup): the `tree` command answers with the text, its scene rectangle and the overlay's open popup, never
  the closed one; every log record and all stderr of the run are captured, and the distinctive text is in none of them;
  the commands only read (an unknown command is an error), and `loaded` confines its paths to the app directory.
Expected values are literals of the plan (the key, the package, the order, the rectangle written in the scene).
"""
import importlib.util
import json
import logging
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TESTKIT = os.path.join(ROOT, 'contrib', 'platurum', 'emulator', 'testkit')
PKG_NAME = 'electrum.gui.qml.testkit'


def load_testkit():
    import electrum.gui.qml  # noqa: F401  (the parents of the probe's package name)
    for m in [m for m in sys.modules if m == PKG_NAME or m.startswith(PKG_NAME + '.')]:
        del sys.modules[m]
    spec = importlib.util.spec_from_file_location(PKG_NAME, os.path.join(TESTKIT, '__init__.py'),
                                                  submodule_search_locations=[TESTKIT])
    mod = importlib.util.module_from_spec(spec)
    sys.modules[PKG_NAME] = mod
    spec.loader.exec_module(mod)
    return mod


class _App:
    def __init__(self, config):
        self.config = type('QEConfigStub', (), {'config': config})()


def _config(tmp, value, write=True):
    from electrum.simple_config import SimpleConfig
    if write:
        with open(os.path.join(tmp, 'config'), 'w') as f:
            json.dump({} if value is _ABSENT else {'platurum_testkit': value}, f)
    return SimpleConfig({'electrum_path': tmp})


_ABSENT = object()


class _Records:
    def __init__(self, test):
        self.records = []
        h = logging.Handler(level=logging.DEBUG)
        h.emit = lambda rec: self.records.append(rec.getMessage())
        log = logging.getLogger('electrum')
        old = log.level
        log.setLevel(logging.DEBUG)
        log.addHandler(h)
        test.addCleanup(log.setLevel, old)
        test.addCleanup(log.removeHandler, h)

    def testkit(self):
        return [r for r in self.records if r.startswith('testkit')]


class TestGate(unittest.TestCase):

    def start(self, value, *, android=True, package='app.platurum.test.electrum', debuggable=True):
        tk = load_testkit()
        self.addCleanup(lambda: sys.modules.pop(PKG_NAME, None))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = _App(_config(tmp.name, value))
        rec = _Records(self)
        started = []

        class Spy:
            def __init__(self, app, base, logger):
                started.append(base)

            def start(self):
                pass

        importlib.import_module(PKG_NAME + '.probe')   # the real module, its Probe replaced below
        with mock.patch('electrum.platform.is_android', return_value=android) as is_android, \
                mock.patch('electrum.util.get_android_package_name', return_value=package) as pkg, \
                mock.patch('electrum.util.is_android_debug_apk', return_value=debuggable) as dbg, \
                mock.patch.object(sys.modules[PKG_NAME + '.probe'], 'Probe', Spy), \
                mock.patch.dict(os.environ, {}, clear=False):
            r = tk.start(app)
            asked = (is_android.called, pkg.called, dbg.called)
        return {'returned': r, 'started': len(started), 'asked': asked, 'log': rec.testkit()}

    def test_all_three_hold(self):
        self.assertEqual({'returned': None, 'started': 1, 'asked': (True, True, True), 'log': ['testkit on']},
                         self.start(True))

    def test_the_key_first_and_only_true_counts(self):
        got = {repr(v) if v is not _ABSENT else 'absent': self.start(v) for v in (_ABSENT, False, 'true', 1, 'True')}
        refused = {'returned': None, 'started': 0, 'asked': (False, False, False),
                   'log': ['testkit refused: platurum_testkit is not True']}
        self.assertEqual({k: refused for k in got}, got)

    def test_not_android(self):
        self.assertEqual({'returned': None, 'started': 0, 'asked': (True, False, False),
                          'log': ['testkit refused: not Android']}, self.start(True, android=False))

    def test_another_package(self):
        got = {p: self.start(True, package=p) for p in ('app.platurum.wallet', 'org.electrum.electrum',
                                                        'app.platurum.test.electrumx')}
        self.assertEqual({p: {'returned': None, 'started': 0, 'asked': (True, True, False),
                              'log': [f'testkit refused: package {p}']} for p in got}, got)

    def test_not_debuggable(self):
        self.assertEqual({'returned': None, 'started': 0, 'asked': (True, True, True),
                          'log': ['testkit refused: not a debuggable build']}, self.start(True, debuggable=False))


class TestHookDoor(unittest.TestCase):

    def test_e2_e3_registration_on_a_fresh_hooks_dict_and_one_start(self):
        from electrum import plugin
        from electrum.gui import qml as qml_gui
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.symlink(TESTKIT, os.path.join(tmp.name, 'testkit'))
        self.addCleanup(lambda: [sys.modules.pop(m) for m in list(sys.modules) if m.startswith(PKG_NAME)])
        cfgdir = os.path.join(tmp.name, 'cfg')
        os.makedirs(cfgdir)
        app = _App(_config(cfgdir, True))
        starts = []
        asked = []
        fresh = {}
        with mock.patch.object(plugin, 'hooks', fresh), mock.patch.object(qml_gui, '__path__', [tmp.name]):
            done = qml_gui.install_build_extensions()
            registered = len(fresh.get('init_qml', []))
            tk = sys.modules[PKG_NAME]
            probe_mod = importlib.import_module(PKG_NAME + '.probe')

            class Spy:
                def __init__(self, app, base, logger):
                    starts.append(base)

                def start(self):
                    pass

            real_gate = tk.gate
            with mock.patch.object(probe_mod, 'Probe', Spy), \
                    mock.patch.object(tk, 'gate', side_effect=lambda c, l: asked.append(1) or real_gate(c, l)), \
                    mock.patch('electrum.platform.is_android', return_value=True), \
                    mock.patch('electrum.util.get_android_package_name', return_value='app.platurum.test.electrum'), \
                    mock.patch('electrum.util.is_android_debug_apk', return_value=True), \
                    mock.patch.dict(os.environ, {}, clear=False):
                first = plugin.run_hook('init_qml', app)
                second = plugin.run_hook('init_qml', app)
        self.assertEqual({'done': ['testkit'], 'registered': 1, 'results': (None, None), 'gate asked': 1, 'probes': 1},
                         {'done': done, 'registered': registered, 'results': (first, second), 'gate asked': len(asked),
                          'probes': len(starts)})


DRIVER = textwrap.dedent(r'''
    import importlib.util, io, json, logging, os, sys
    sys.path.insert(0, sys.argv[1])
    tk_dir, base, app_dir = sys.argv[2], sys.argv[3], sys.argv[4]
    records = []
    class H(logging.Handler):
        def emit(self, rec):
            records.append(rec.getMessage())
    logging.getLogger().addHandler(H(level=logging.DEBUG))
    logging.getLogger().setLevel(logging.DEBUG)
    spec = importlib.util.spec_from_file_location('electrum.gui.qml.testkit', os.path.join(tk_dir, '__init__.py'),
                                                  submodule_search_locations=[tk_dir])
    tk = importlib.util.module_from_spec(spec); sys.modules['electrum.gui.qml.testkit'] = tk; spec.loader.exec_module(tk)
    from electrum.gui.qml.testkit import probe as P
    from PyQt6.QtCore import QObject, QUrl
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtQml import QQmlApplicationEngine
    qapp = QGuiApplication(sys.argv[:1])
    QML = b"""
    import QtQuick
    import QtQuick.Controls
    import QtQuick.Window
    Window {
        width: 400; height: 300; visible: true
        Text { objectName: 'distinct'; x: 10; y: 20; width: 200; height: 30; text: '<b>zebra-quartz</b>&nbsp;71' }
        Text { objectName: 'hidden'; visible: false; text: 'invisible-text-xyz' }
        Popup { objectName: 'shut'; Text { text: 'closed-popup-text' } }
        Popup { id: open1; objectName: 'open'; x: 50; y: 100; width: 100; height: 50; Text { text: 'open-popup-text' } }
        Component.onCompleted: open1.open()
    }
    """
    engine = QQmlApplicationEngine()
    engine.loadData(QML)
    class App(QObject):
        pass
    app = App()
    app.engine = engine
    app.appController = type('C', (), {'secureWindow': False})()
    os.chdir(app_dir)
    logger = logging.getLogger('electrum.gui.qml.testkit')
    probe = P.Probe(app, base, logger)
    probe.start()
    for _ in range(20):
        qapp.processEvents()
    out = {}
    for seq, cmd in ((1, {'cmd': 'tree'}), (2, {'cmd': 'loaded', 'paths': ['a.txt', '../outside.txt', '/etc/hostname']}),
                     (3, {'cmd': 'exec', 'code': 'print(1)'}), (4, {'cmd': 'hello'})):
        with open(os.path.join(base, 'cmd', f'{seq}.json'), 'w') as f:
            json.dump(cmd, f)
        probe.tick()
        with open(os.path.join(base, 'out', f'{seq}.json')) as f:
            out[seq] = json.load(f)
    print('RESULT ' + json.dumps({'out': out, 'records': records, 'left': sorted(os.listdir(os.path.join(base, 'cmd')))}))
''')


class TestProbeTree(unittest.TestCase):

    def test_e6_tree_and_no_text_in_any_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = os.path.join(tmp, 'testkit')
            app_dir = os.path.join(tmp, 'app')
            os.makedirs(app_dir)
            with open(os.path.join(app_dir, 'a.txt'), 'w') as f:
                f.write('a')
            with open(os.path.join(tmp, 'outside.txt'), 'w') as f:
                f.write('o')
            env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Basic')
            r = subprocess.run([sys.executable, '-c', DRIVER, ROOT, TESTKIT, base, app_dir], capture_output=True,
                               text=True, timeout=120, env=env)
        line = [l for l in r.stdout.split('\n') if l.startswith('RESULT ')]
        self.assertEqual(1, len(line), r.stdout[-2000:] + r.stderr[-2000:])
        res = json.loads(line[0][len('RESULT '):])
        items = res['out']['1']['result']['items']
        texts = [it.get('text') for it in items if it.get('text')]
        distinct = [it for it in items if it.get('name') == 'distinct'][0]
        self.assertEqual({'texts': ['zebra-quartz 71', 'open-popup-text'], 'rect': [10, 20, 200, 30],
                          'secure': False},
                         {'texts': texts, 'rect': distinct['rect'], 'secure': res['out']['1']['secure']})
        self.assertEqual({'a.txt': 'ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb',  # sha256 of "a"
                          '../outside.txt': None, '/etc/hostname': None}, res['out']['2']['result']['files'])
        self.assertEqual((False, 'ValueError'), (res['out']['3']['ok'], res['out']['3']['error']))
        self.assertEqual([], res['left'])
        logged = '\n'.join(res['records']) + r.stderr
        self.assertEqual({'zebra': False, 'open-popup-text': False, 'testkit 1 tree ok': True},
                         {'zebra': 'zebra' in logged, 'open-popup-text': 'open-popup-text' in logged,
                          'testkit 1 tree ok': 'testkit 1 tree ok' in logged})


if __name__ == '__main__':
    unittest.main()
