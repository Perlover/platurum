"""Platurum (BR-391, track watch-reminder plan v2 D5): the one-time ask to turn off «Pause app activity if unused», and
the Settings row that stays.

- TestTheAskAfterTheWarnings (K2) - linter (§C rule 3: it reads main.qml as text): main.qml's own startupWarningsDone,
  maybeShowRestoreStep and maybeAskUnusedApp, cut from the file and run in a QJSEngine over stand-ins (as BR-26's and
  BR-259's cells do). The ask on the real window: the report's emulator steps.
- TestTheSettingsRow (K3): a scene - the real SettingsTab of a COPY of the Material 3 QML in the scene of
  test_qml_full_log (its driver: the product's QEAppController over a real QEConfig, Material style, Roboto), with a
  `Network` stand-in that has the row's property and slot; a real touch on the row's button.

Expected values are literals: the texts of the plan, the names of the slots, the conditions of D5.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from . import test_qml_full_log as full_log
from .qt_util import create_qcoreapplication
from .test_qml_full_log import M3, ROOT, ICONS

TITLE = 'Keep Platurum checking your channels'
TEXT = ('Android pauses apps that are not opened for a few months, and a paused Platurum cannot protect your Lightning '
        'channels while it is closed. Turn off pausing for Platurum in its settings.')
ROW_TEXT = ('Android may pause Platurum if it is not opened for a few months, and then it cannot check your channels '
            'while it is closed. Turn off pausing for Platurum in its settings.')


class TestTheAskAfterTheWarnings(unittest.TestCase):
    """K2 - linter (reads main.qml as text and runs three of its functions)."""

    STANDS = r'''
var calls = [];
var later = [];
var dialogs = [];
var Qt = { callLater: function (f) { later.push(f) }, ApplicationActive: 4, application: { state: @STATE@ } };
function qsTranslate(context, text) { return context + '|' + text }
var Network = {
    unusedAppAskDue: @DUE@,
    markUnusedAppAsked: function () { calls.push('marked'); Network.unusedAppAskDue = false },
    openUnusedAppSettings: function () { calls.push('settings') }
};
var wallet = { name: 'w1', isLightning: true, channelBackup: { restorePending: @RESTORE@, walletPath: '/w/w1' } };
var Daemon = { currentWallet: wallet };
var app = {
    _restoreStepShown: {},
    routes: { channelBackupRestore: 'restore' },
    pushPage: function (url) { calls.push('push:' + url) },
    stack: { depth: @DEPTH@ },
    activeDialogs: @DIALOGS@,
    pendingIntent: @LINK@,
    Overlay: { overlay: { children: @POPUPS@ } },
    messageDialog: { createObject: function (parent, props) {
        calls.push('dialog');
        var d = { props: props, accepted: { connect: function (f) { d.accept = f } },
                  open: function () { calls.push('open') } };
        dialogs.push(d);
        return d;
    } },
    maybeAskUnusedApp: function () { return maybeAskUnusedApp() }
};
'''
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)  # (a QJSEngine needs the application, as BR-26's cell)

    QUIET = {'STATE': '4', 'DUE': 'true', 'RESTORE': 'false', 'DEPTH': '1', 'DIALOGS': '[]', 'LINK': '""',
             'POPUPS': '[]'}
    WARNINGS_DONE = "startupWarningsDone();\ncalls.push('handlers-done');\nwhile (later.length) later.shift()();\n"

    def run_js(self, tail, **changes):
        from PyQt6.QtQml import QJSEngine
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'main.qml'), encoding='utf-8') as f:
            src = f.read()

        def cut(head):
            start = src.index(head)
            return src[start:src.index('\n    }\n', start) + len('\n    }\n')]
        code = (cut('    function startupWarningsDone() {') + cut('    function maybeShowRestoreStep() {')
                + cut('    function maybeAskUnusedApp() {'))
        stands = self.STANDS
        for key, value in dict(self.QUIET, **changes).items():
            stands = stands.replace('@' + key + '@', value)
        engine = QJSEngine()
        result = engine.evaluate('(function () {\n' + stands + code + self.WARNINGS_DONE + tail + '\n})()')
        self.assertFalse(result.isError(), result.toString())
        return json.loads(result.toString())

    def test_asked_once_when_quiet_and_due(self):
        out = self.run_js("dialogs[0].accept();\ncalls.push('again:' + maybeAskUnusedApp());\n"
                          "return JSON.stringify({calls: calls, props: dialogs[0].props});")
        # later, after the handlers; marked before it opens; «Open settings» opens the app's screen; never twice
        self.assertEqual(out['calls'], ['handlers-done', 'marked', 'dialog', 'open', 'settings', 'again:false'])
        self.assertEqual(out['props'], {'title': 'Preferences|' + TITLE, 'text': 'Preferences|' + TEXT, 'yesno': True,
                                        'yesText': 'Preferences|Open settings', 'noText': 'Preferences|Not now'})

    def test_never_over_something_and_never_when_not_due(self):
        popup = "[{visible: true, toString: function () { return 'QQuickPopupItem(0x1)' }}]"
        hidden = "[{visible: false, toString: function () { return 'QQuickPopupItem(0x1)' }}]"
        for name, changes, expected in (
                ('not due', {'DUE': 'false'}, ['handlers-done']),
                ('a dialog open', {'DIALOGS': '[{}]'}, ['handlers-done']),
                ('a page above the root', {'DEPTH': '2'}, ['handlers-done']),
                ('a link waiting to be paid', {'LINK': '"lightning:lnbc1"'}, ['handlers-done']),
                ('a popup shown', {'POPUPS': popup}, ['handlers-done']),
                ('the app not in front', {'STATE': '2'}, ['handlers-done']),
                ('the restore step shown', {'RESTORE': 'true'}, ['handlers-done', 'push:restore']),
                ('a hidden popup is no obstacle', {'POPUPS': hidden}, ['handlers-done', 'marked', 'dialog', 'open'])):
            with self.subTest(name):
                self.assertEqual(self.run_js("return JSON.stringify({calls: calls});", **changes)['calls'], expected)


_ROW_SCENE_FUNCTIONS = r'''
    function unusedRow() {
        var row = _named(tab, 'unusedAppRow')
        if (!row)
            return JSON.stringify({ found: false })
        if (row.visible)
            _reveal(row)
        return JSON.stringify({ found: true, visible: row.visible, texts: _texts(row, []).map(function (t) {
            return t.text }) })
    }
    function tapUnusedRowButton() {
        var row = _named(tab, 'unusedAppRow')
        _reveal(row)
        var kids = row.children[0].children
        var button = null
        for (var i = 0; i < kids.length; i++)
            if (kids[i].variant === 'text')
                button = kids[i]
        var p = button.mapToItem(null, button.width / 2, button.height / 2)
        _tap(p.x, p.y)
        return JSON.stringify({ tapped: true })
    }

    TestCase { id: tc; when: false; name: 'gestures' }'''

_NETWORK_STAND_IN = r'''
ctx.setContextProperty('Config', config)
from PyQt6.QtCore import pyqtProperty


class NetworkStandIn(QObject):  # what SettingsTab's rows read of Network
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.restricted = bool(args.get('restricted'))
        self.opened = 0

    @pyqtProperty(bool, notify=changed)
    def unusedAppRestricted(self):
        return self.restricted

    @pyqtProperty(bool, notify=changed)
    def backgroundRestricted(self):
        return False

    @pyqtSlot()
    def openUnusedAppSettings(self):
        self.opened += 1


network_stand_in = NetworkStandIn()
ctx.setContextProperty('Network', network_stand_in)
'''

_NETWORK_STEPS = r'''
    if op == 'restrict':
        network_stand_in.restricted = arg
        network_stand_in.changed.emit()
        return settle(0.3)
    if op == 'opened':
        return network_stand_in.opened
    raise SystemExit('unknown step ' + op)'''


class TestTheSettingsRow(unittest.TestCase):
    """K3"""

    @classmethod
    def setUpClass(cls):
        scene = full_log._SCENE
        anchor = "    TestCase { id: tc; when: false; name: 'gestures' }"
        assert scene.count(anchor) == 1
        scene = scene.replace(anchor, _ROW_SCENE_FUNCTIONS)
        driver = full_log._DRIVER
        for old, new in (("ctx.setContextProperty('Config', config)\n", _NETWORK_STAND_IN),
                         ("    raise SystemExit('unknown step ' + op)", _NETWORK_STEPS)):
            assert driver.count(old) == 1, old
            driver = driver.replace(old, new)
        cls.driver = driver
        cls.tmp = tempfile.mkdtemp(prefix='unused-app-scene-')
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        cls.m3 = os.path.join(cls.tmp, 'electrum', 'gui', 'qml', 'components_m3')
        shutil.copytree(M3, cls.m3)
        shutil.copytree(ICONS, os.path.join(cls.tmp, 'electrum', 'gui', 'icons', 'm3'))
        shutil.copytree(os.path.join(ROOT, 'electrum', 'gui', 'fonts'), os.path.join(cls.tmp, 'electrum', 'gui', 'fonts'))
        with open(os.path.join(cls.m3, 'main.qml'), 'w', encoding='utf-8') as f:
            f.write(scene)

    def play(self, steps, **args):
        path = tempfile.mkdtemp(prefix='unused-app-data-')
        self.addCleanup(shutil.rmtree, path)
        args = dict(args, steps=steps, path=path)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', self.driver, self.m3, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=240)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        out = json.loads(lines[-1][5:])
        if 'error' in out:
            raise AssertionError('scene did not load: %r' % out['error'])
        return out['results']

    def test_the_row_follows_the_restriction_and_its_button_opens_the_screen(self):
        hidden, _, shown, tapped, opened, _, gone = self.play(
            [['q', ['unusedRow']], ['restrict', True], ['q', ['unusedRow']], ['q', ['tapUnusedRowButton']],
             ['opened', None], ['restrict', False], ['q', ['unusedRow']]], restricted=False)
        self.assertEqual(hidden, {'found': True, 'visible': False, 'texts': []})
        self.assertEqual(shown, {'found': True, 'visible': True, 'texts': [ROW_TEXT, 'Open settings']})
        self.assertEqual(tapped, {'tapped': True})
        self.assertEqual(opened, 1)
        self.assertEqual(gone, {'found': True, 'visible': False, 'texts': []})
