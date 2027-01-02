"""Platurum, track own-version (BR-136): the app shows its own version, and Electrum's only as the one it is based on.

Expected values are literals of the track's brief and of BR-136: the app's version is 1.4.17 (BR-905; 1.4.16: BR-881;
1.4.15: BR-868; 1.4.14: BR-849; 1.4.13: BR-815; 1.4.12: BR-788; 1.4.11: BR-774; 1.4.10: BR-761; 1.4.9: BR-741;
1.4.8: BR-730; 1.4.7: BR-719; 1.4.6: BR-706; 1.4.5: BR-693; 1.4.4: BR-686; 1.4.3: BR-678; 1.4.2: BR-674;
1.4.1: BR-661; 1.4.0: BR-634; 1.3.1: BR-628; 1.3.0: BR-609; 1.2.1: BR-604; 1.2.0: BR-587; 1.1.2: BR-575;
1.1.1: BR-551; 1.1.0: track notes-110; 1.0.4: BR-494; 1.0.3: BR-414; 1.0.2: BR-378; 1.0.1 was the first version with
"What's new", BR-256);
Electrum's number stays the upstream one, 4.9.0 (electrum/version.py at the track's base); the APK versionCode is
computed by hand from that number with the formula of contrib/android/get_apk_versioncode.py (see each cell).

Behaviour (the real code):
- TestAboutPage: the real AboutPage.qml of components_m3 in an offscreen scene (subprocess, Material style) with a BUILD
  map made of the real electrum.version constants, in the keys qeapp.py hands to the QML, and no News (the scene has
  no release notes): the page's details row "Version" (the M3DetailRow it shows without notes; with notes the app
  shows the row of "What's new" instead, whose «Version …» tests/qml/test_qml_whats_new_scenes.py measures) shows
  1.4.17, the Electrum item of "Based on Electrum" is headed "Electrum 4.9.0", and 4.9.0 is shown nowhere else; the row
  "Developer" shows "Perlover Traffic s.r.o.", the only text with that name, and no row is labelled "Author" (app-texts).
- TestElectrumNumberUnchanged: what reads ELECTRUM_VERSION keeps Electrum's number - the client name for servers
  (Interface.client_name), the CLI command version, a new wallet file's first_electrum_version_used, the plugins'
  compatibility check, and the APK versionCode of get_apk_versioncode.py.

Linters (they read product sources as text):
- TestBuildMapLinter: the BUILD map of qeapp.py, cut out of the source and evaluated, gives the app's version 1.4.17
  and Electrum's 4.9.0.
- TestVersionNameLinter: the versionName buildozer reads - the spec's version.regex searched in its version.filename,
  as buildozer does - is 1.4.17.
"""
import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

from electrum import version
from electrum.commands import Commands
from electrum.interface import Interface
from electrum.plugin import PluginMetadata
from electrum.simple_config import SimpleConfig
from electrum.wallet_db import upgrade_wallet_db

from .. import ElectrumTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

_SCRIPT = r'''
import json, os, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

m3dir, scene, build = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])


class Dummy(QObject):
    pass


class Config(QObject):
    m3TextScaleChanged = pyqtSignal()
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self): return 100


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
engine = QQmlEngine()
ctx = engine.rootContext()
objs = [Config(), AppController()]
for name, o in zip(('Config', 'AppController'), objs):
    ctx.setContextProperty(name, o)
ctx.setContextProperty('BUILD', build)  # a dict, as qeapp.py sets it
ctx.setContextProperty('FixedFont', 'Roboto')
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)
t0 = time.monotonic()
while time.monotonic() - t0 < 0.5:
    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
    time.sleep(0.005)
print('JSON ' + w.measure(), flush=True)
os._exit(0)
'''

_ABOUT = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 3000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    AboutPage { id: page; anchors.fill: parent }
    // the visible text items (a Text has lineCount; the rows that hand their text to one have not), in the order of
    // the item tree (a row's label comes before its value)
    function _texts(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.lineCount !== undefined && ('' + item.text) !== '' && item.width > 0)
            acc.push('' + item.text)
        var kids = item.children
        for (var i = 0; i < kids.length; i++)
            _texts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _texts(item.contentItem, acc)
        return acc
    }
    function measure() { return JSON.stringify({ texts: _texts(page, []) }) }
}
'''


def run_about(build):
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(_ABOUT)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, f.name, json.dumps(build)],
                              capture_output=True, text=True, env=env, timeout=180)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out['texts']


class TestAboutPage(unittest.TestCase):
    """behaviour: the real AboutPage.qml, BUILD made of the real electrum.version constants"""

    @classmethod
    def setUpClass(cls):
        cls.texts = run_about({
            'app_version': version.PLATURUM_VERSION,
            'electrum_version': version.ELECTRUM_VERSION,
            'protocol_version': f"[{version.PROTOCOL_VERSION_MIN}, {version.PROTOCOL_VERSION_MAX}]",
            'qt_version': 'qt-x',
            'pyqt_version': 'pyqt-x',
        })

    def _after(self, label):
        self.assertEqual(self.texts.count(label), 1, self.texts)
        return self.texts[self.texts.index(label) + 1]

    def test_the_version_row_is_the_apps_own(self):
        self.assertEqual(self._after('Version'), '1.4.17')

    def test_the_electrum_item_names_electrums_version(self):
        self.assertEqual(self._after('Based on Electrum'), 'Electrum 4.9.0')
        self.assertEqual(self._after('Electrum 4.9.0'), 'https://electrum.org')

    def test_electrums_number_is_shown_only_in_the_electrum_item(self):
        self.assertEqual([t for t in self.texts if '4.9.0' in t], ['Electrum 4.9.0'])

    def test_one_row_names_the_developer_company(self):
        # track app-texts (BR-203, brief acceptance 2): «Developer: Perlover Traffic s.r.o.» where «Author: Perlover» was;
        # no other author or publisher row (the names written here by hand, as the key DN of the release key spells it)
        self.assertEqual(self._after('Developer'), 'Perlover Traffic s.r.o.')
        # BR-472: and the addresses of the rows «Source code» and «Report a problem» (the repository, its issues, its
        # private vulnerability report) — addresses, not a name row
        self.assertEqual([t for t in self.texts if 'Perlover' in t],
                         ['Perlover Traffic s.r.o.', 'https://github.com/Perlover/platurum',
                          'https://github.com/Perlover/platurum/issues',
                          'https://github.com/Perlover/platurum/security/advisories/new'])
        self.assertEqual([t for t in self.texts if t in ('Author', 'Publisher', 'Authors', 'Developers')], [])


class TestElectrumNumberUnchanged(ElectrumTestCase):
    """behaviour: the readers of ELECTRUM_VERSION keep Electrum's number 4.9.0, never the app's 1.4.17"""

    def test_the_constants(self):
        self.assertEqual(version.PLATURUM_VERSION, '1.4.17')
        self.assertEqual(version.ELECTRUM_VERSION, '4.9.0')

    def test_the_client_name_for_servers(self):
        self.assertEqual(Interface.client_name(), 'electrum/4.9.0')

    async def test_the_cli_version(self):
        cmds = Commands(config=SimpleConfig({'electrum_path': self.electrum_path}))
        self.assertEqual(await cmds.version(), '4.9.0')

    def test_a_new_wallet_file_records_electrums_version(self):
        data, upgraded = upgrade_wallet_db({}, do_upgrade=True)
        self.assertTrue(upgraded)
        self.assertEqual(data['db_metadata']['first_electrum_version_used'], '4.9.0')

    def test_plugins_are_checked_against_electrums_version(self):
        def compatible(lo, hi):
            return PluginMetadata(name='p', fullname='P', path='/nowhere', min_electrum_version=lo,
                                  max_electrum_version=hi).is_electrum_version_compatible()
        self.assertTrue(compatible('4.9.0', '4.9.0'))
        self.assertFalse(compatible('4.9.1', None))
        # the two below would be the other way round if the check read the app's version (1.4.17); the second takes the
        # app's version itself, so it keeps telling the two apart after the next bump, as long as the two numbers differ
        self.assertFalse(compatible(None, '4.8.4'))
        self.assertNotEqual(version.PLATURUM_VERSION, version.ELECTRUM_VERSION)
        self.assertFalse(compatible(version.PLATURUM_VERSION, version.PLATURUM_VERSION))

    def test_the_apk_version_code(self):
        # by hand: 4.9.0 -> ((4 * 100 + 9) * 100 + 0) = 40900; * 10 + arch digit; + 45000000 (legacy offset)
        spec = importlib.util.spec_from_file_location(
            'get_apk_versioncode', os.path.join(ROOT, 'contrib', 'android', 'get_apk_versioncode.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.get_android_versioncode(arch_name='x86_64'), 45409004)
        self.assertEqual(mod.get_android_versioncode(arch_name='arm64-v8a'), 45409003)


class TestBuildMapLinter(unittest.TestCase):
    """linter: the BUILD map of qeapp.py, cut out of the source as text and evaluated"""

    def test_build_map(self):
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'qeapp.py'), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        maps = [node.args[1] for node in ast.walk(tree)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'setContextProperty' and len(node.args) == 2
                and isinstance(node.args[0], ast.Constant) and node.args[0].value == 'BUILD']
        self.assertEqual(len(maps), 1)
        build = eval(compile(ast.Expression(maps[0]), 'qeapp.py', 'eval'),
                     {'version': version, 'QT_VERSION_STR': 'qt-x', 'PYQT_VERSION_STR': 'pyqt-x'})
        self.assertEqual(build['app_version'], '1.4.17')
        self.assertEqual(build['electrum_version'], '4.9.0')
        # D8 + E9 of upstream-490: the three rows AboutPage.qml reads, which upstream 4.9.0 dropped from the map
        self.assertEqual(('[1.4, 1.6]', 'qt-x', 'pyqt-x'),
                         (build.get('protocol_version'), build.get('qt_version'), build.get('pyqt_version')))


class TestVersionNameLinter(unittest.TestCase):
    """linter: the spec's version.regex and version.filename, applied as buildozer applies them (re.search)"""

    def test_version_name(self):
        with open(os.path.join(ROOT, 'contrib', 'android', 'buildozer_qml.spec'), encoding='utf-8') as f:
            spec = dict(re.findall(r'^(version\.regex|version\.filename) = (.*)$', f.read(), re.M))
        self.assertEqual(spec['version.filename'], '%(source.dir)s/electrum/version.py')
        with open(os.path.join(ROOT, 'electrum', 'version.py'), encoding='utf-8') as f:
            m = re.search(spec['version.regex'], f.read())
        self.assertEqual(m.group(1), '1.4.17')
