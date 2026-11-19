"""The startup error screen (components_m3/StartupError.qml), shown when the Material 3 root fails to load.

TestStartupErrorLoads loads the real file in a real QQmlApplicationEngine in a subprocess (QGuiApplication,
offscreen platform, QT_QUICK_CONTROLS_STYLE=Material as electrum/gui/qml/__init__.py sets it) and checks the root
object and its text against literals (plan v2 of track app-face, D2; the text of fix round 1, item 3). The second
cell clicks the screen's only button ("Close", found by its text) and records the engine's quit signal (which the
QQmlApplicationEngine of the app turns into QCoreApplication.quit).

TestStartupErrorImports is a linter (it reads the QML source as text): the screen imports only QtQuick modules,
none of the Material 3 kit of components_m3 ("controls") and nothing of the classic components/, so that what
breaks the main window cannot break this one.
"""
import json
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STARTUP_ERROR = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'StartupError.qml')

_SCRIPT = r'''
import json, sys
from PyQt6.QtCore import QObject, QUrl, QMetaObject
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlApplicationEngine

app = QGuiApplication(sys.argv[:1])
engine = QQmlApplicationEngine()
quits = []
engine.quit.connect(lambda: quits.append('quit'))
engine.load(QUrl.fromLocalFile(sys.argv[1]))
roots = engine.rootObjects()
out = {'roots': len(roots)}
if roots:
    root = roots[0]
    out['objectName'] = root.objectName()
    out['visible'] = root.property('visible')
    label = root.findChild(QObject, 'startupErrorText')
    out['text'] = label.property('text') if label is not None else None
    if sys.argv[2:] == ['click']:
        buttons = [o for o in root.findChildren(QObject)
                   if o.metaObject().indexOfMethod('click()') >= 0 and o.property('text') is not None]
        out['buttons'] = [b.property('text') for b in buttons]
        out['quits_before'] = list(quits)
        out['clicked'] = 0
        for b in buttons:
            if b.property('text') == 'Close':
                QMetaObject.invokeMethod(b, 'click')  # raises if it cannot be invoked
                out['clicked'] += 1
        app.processEvents()
        out['quits'] = quits
print('JSON ' + json.dumps(out))
'''


def load_startup_error(*args):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _SCRIPT, STARTUP_ERROR, *args],
                          capture_output=True, text=True, env=env, timeout=120)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if proc.returncode != 0 or not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-2000:]}')
    return json.loads(lines[-1][5:]), proc.stderr


class TestStartupErrorLoads(unittest.TestCase):

    def test_one_visible_root_with_the_message(self):
        out, stderr = load_startup_error()
        self.assertEqual(out['roots'], 1, stderr[-2000:])
        self.assertEqual(out['objectName'], 'startupError')
        self.assertIs(out['visible'], True)
        self.assertEqual(out['text'], 'Platurum could not start its interface.\n\nDo not uninstall the app: that would '
                                      'delete your wallets from this device. Check for an update, or contact us at '
                                      'platurum.app.')

    def test_close_button_quits_the_app(self):
        out, stderr = load_startup_error('click')
        self.assertEqual(out['roots'], 1, stderr[-2000:])
        self.assertEqual(out['buttons'], ['Close'])
        self.assertEqual(out['quits_before'], [])
        self.assertEqual(out['clicked'], 1)
        self.assertEqual(out['quits'], ['quit'])


class TestStartupErrorImports(unittest.TestCase):
    """linter: reads StartupError.qml as text."""

    def test_imports_only_qtquick_modules(self):
        with open(STARTUP_ERROR, encoding='utf-8') as f:
            source = f.read()
        imports = re.findall(r'^\s*import\s+(\S+)', source, re.M)
        self.assertEqual(sorted(imports), ['QtQuick', 'QtQuick.Controls', 'QtQuick.Layouts', 'QtQuick.Window'])
        self.assertNotIn('components', source.replace('components_m3/main.qml', ''))
        self.assertNotRegex(source, r'\bM3[A-Z]\w*\s*\{')  # no Material 3 kit type is used


if __name__ == '__main__':
    unittest.main()
