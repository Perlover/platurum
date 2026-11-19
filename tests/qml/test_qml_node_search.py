"""Platurum, track node-search: the node search's pale completion is taken on a phone (BR-57) and a word the keyboard
still composes counts (BR-53).

Behaviour (real objects; the expected values are literals from the brief, never taken from the code):
- TestTakingTheCompletion: the real M3TextField with the real Material 3 theme in a real window (offscreen, in a
  subprocess), clicked with real mouse events and sent real key events. With completionAcceptable on and the pale hint
  drawn, a click on the typed text, on the pale part or on the empty part of the field emits completionAccepted and
  places no cursor (brief item 1); without a hint (no completion, the cursor inside the text) a click places the
  cursor as before. The arrow button: shown exactly while a completion is offered (a word still composed included),
  a touch target at least as large as the brief's minimum (asserted by the cell), its name (text), the pale
  text never under it, one click emits completionAccepted and the field keeps the focus (brief item 2). The Search
  key emits accepted once, Return and Enter once each, other keys still type (brief item 3). The same field with the
  options off (the default, for every other user of the field):
  no arrow, a click places the cursor, the Search key does nothing, the right padding of a plain field.
- The shown text (displayText) carries a word the keyboard still composes, `text` does not (brief item 4).

Linters (they read product sources as text): TestNodeSearchLinters — the dialog's search field wiring, which the
behaviour cells cannot reach without the whole dialog (its ChannelOpener, Daemon, Network); the emulator run of the
track (report) is the behaviour evidence for the dialog. TestNoAccessibleAttachedType — no QML file of the Material 3
GUI or of the plugins uses the attached type Accessible, which the app's Qt for Android lacks.
"""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


_SCRIPT = r'''
import json, os, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QMetaObject, Qt, pyqtProperty, QEvent, QPoint, \
    Q_RETURN_ARG, Q_ARG
from PyQt6.QtGui import QGuiApplication, QInputMethodEvent, QKeyEvent
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtTest import QTest

class Dummy(QObject):  # M3Theme imports org.electrum
    pass

class Config(QObject):
    @pyqtProperty(str, constant=True)
    def m3Theme(self):
        return 'light'

app = QGuiApplication(sys.argv[:1])
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
m3dir = sys.argv[1]
engine = QQmlEngine()
config = Config()
engine.rootContext().setContextProperty('Config', config)
engine.rootContext().setContextProperty('FixedFont', 'monospace')

def spin(ms):
    t0 = time.monotonic()
    while (time.monotonic() - t0) * 1000 < ms:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Window\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + 'Window {\n id: win\n width: 400\n height: 500\n visible: true\n'
       + ' property QtObject m3: M3Theme {}\n'
       + ' property int accepted: 0\n property int taken: 0\n property int offAccepted: 0\n property int offTaken: 0\n'
       + ' M3TextField { id: tf; objectName: "tf"; y: 20; width: 300; label: "Search"; completion: "NQ";'
       + ' completionAcceptable: true; completionActionName: "Take the name"; searchKeyAccepts: true;'
       + ' onAccepted: win.accepted++; onCompletionAccepted: win.taken++ }\n'
       + ' M3TextField { id: off; objectName: "off"; y: 160; width: 300; label: "Off"; completion: "NQ";'
       + ' onAccepted: win.offAccepted++; onCompletionAccepted: win.offTaken++ }\n'
       + ' M3TextField { id: plain; objectName: "plain"; y: 300; width: 300; label: "Plain" }\n'
       + ' function toScene(item, x, y) { return item.mapToItem(null, x, y) }\n'
       + ' function iconOnly(b) { return b.display === AbstractButton.IconOnly }\n'
       + '}\n')
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)
w.requestActivate()
spin(50)

def parts(name):
    t = w.findChild(QObject, name)
    return t, t.property('field'), t.findChild(QObject, 'completionHint'), t.findChild(QObject, 'completionButton')

tf, field, hint, button = parts('tf')
off, off_field, off_hint, off_button = parts('off')
plain, plain_field, _, plain_button = parts('plain')

def click(item, x, y):
    p = QMetaObject.invokeMethod(w, 'toScene', Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'),
                                 Q_ARG('QVariant', item), Q_ARG('QVariant', x), Q_ARG('QVariant', y))
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(p.x()), round(p.y())))
    spin(40)

def key(item, k, text=''):
    for etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QGuiApplication.sendEvent(item, QKeyEvent(etype, k, Qt.KeyboardModifier.NoModifier, text))
    spin(30)

def char_xs(item):  # the x of each cursor position of the typed text, in the field's coordinates (padding included)
    end = item.property('cursorPosition')
    xs = []
    for i in range(item.property('length') + 1):
        item.setProperty('cursorPosition', i)
        xs.append(item.property('cursorRectangle').x())
    item.setProperty('cursorPosition', end)
    spin(30)
    return xs

def inside(xs, i):  # a quarter into the character after position i: a click there places the cursor at i
    return xs[i] + (xs[i + 1] - xs[i]) / 4

def typed(item, text):
    item.setProperty('text', text)
    QMetaObject.invokeMethod(item, 'forceActiveFocus', Qt.ConnectionType.DirectConnection)
    item.setProperty('cursorPosition', len(text))
    spin(30)

def counts():
    return [w.property('taken'), w.property('accepted')]

out = {}
mid = field.property('height') / 2

# brief item 1: the hint drawn, a click on any part of the field takes it and places no cursor
typed(field, 'ACI')
xs = char_xs(field)
out['hint_shown'] = [hint.property('visible'), button.property('visible')]
click(field, inside(xs, 1), mid)  # on the typed text, between 'A' and 'C'
out['tap_typed'] = counts() + [field.property('cursorPosition'), field.property('text')]
click(field, hint.property('x') + 4, mid)  # on the pale part
out['tap_pale'] = counts() + [field.property('cursorPosition')]
painted_end = hint.property('x') + hint.property('contentWidth')
click(field, (painted_end + button.property('x')) / 2, mid)  # the empty part between the pale text and the arrow
out['tap_empty'] = counts() + [field.property('cursorPosition')]
click(field, inside(xs, 2), 6)  # the top of the field, above the text line
out['tap_top'] = counts() + [field.property('cursorPosition')]

# brief item 2: the arrow
geo = {'w': button.property('width'), 'h': button.property('height'), 'x': button.property('x'),
       'hint_right': hint.property('x') + hint.property('width'),
       'field_right_padding': field.property('rightPadding'),
       'name': button.property('text'),
       'icon_only': QMetaObject.invokeMethod(w, 'iconOnly', Qt.ConnectionType.DirectConnection,
                                             Q_RETURN_ARG('QVariant'), Q_ARG('QVariant', button))}
out['arrow_geo'] = geo
click(button, button.property('width') / 2, button.property('height') / 2)
out['arrow_click'] = counts() + [field.property('activeFocus'), field.property('cursorPosition')]
tf.setProperty('completion', 'X' * 40)
spin(30)
out['long'] = [hint.property('visible'), hint.property('x') + hint.property('width'), button.property('x')]
tf.setProperty('completion', 'NQ')
spin(30)

# without a hint the field behaves as before: no completion, then the cursor inside the text
tf.setProperty('completion', '')
spin(30)
out['no_completion'] = [hint.property('visible'), button.property('visible')]
click(field, inside(xs, 1), mid)
out['no_completion_click'] = counts() + [field.property('cursorPosition')]
tf.setProperty('completion', 'NQ')
spin(30)
out['cursor_inside'] = [hint.property('visible'), button.property('visible')]
click(field, inside(xs, 2), mid)
out['cursor_inside_click'] = counts() + [field.property('cursorPosition')]
field.setProperty('cursorPosition', 3)
spin(30)
out['cursor_back'] = [hint.property('visible'), button.property('visible')]

# brief item 4: a word the keyboard still composes; the hint and the arrow stay, a click takes it
QGuiApplication.sendEvent(field, QInputMethodEvent('n', []))
spin(30)
out['composing'] = [hint.property('visible'), button.property('visible'), tf.property('displayText'),
                    tf.property('text')]
click(field, hint.property('x') + 4, mid)
out['composing_click'] = counts()
QGuiApplication.sendEvent(field, QInputMethodEvent('', []))
spin(30)

# brief item 3: the action keys
before = counts()
key(field, Qt.Key.Key_Search)
out['search_key'] = [counts()[1] - before[1], field.property('text')]
key(field, Qt.Key.Key_Return, '\r')
out['return_key'] = counts()[1] - before[1]
key(field, Qt.Key.Key_Enter, '\r')
out['enter_key'] = counts()[1] - before[1]
key(field, Qt.Key.Key_A, 'a')
out['letter'] = [field.property('text'), counts()[1] - before[1], counts()[0] - before[0]]

# the options off (the default): a hint, no arrow, a click places the cursor, the Search key does nothing
typed(off_field, 'ACI')
off_xs = char_xs(off_field)
out['off_shown'] = [off_hint.property('visible'), off_button.property('visible')]
click(off_field, inside(off_xs, 1), mid)
out['off_click'] = [w.property('offTaken'), w.property('offAccepted'), off_field.property('cursorPosition')]
off_field.setProperty('cursorPosition', 3)
key(off_field, Qt.Key.Key_Search)
out['off_search'] = w.property('offAccepted')
key(off_field, Qt.Key.Key_Return, '\r')
out['off_return'] = w.property('offAccepted')
out['paddings'] = [off_field.property('rightPadding'), plain_field.property('rightPadding'),
                   plain_button.property('visible')]
print('JSON ' + json.dumps(out))
'''


class TestTakingTheCompletion(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3], capture_output=True, text=True, env=env,
                              cwd=ROOT, timeout=180)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if proc.returncode != 0 or not lines:
            raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
        cls.out = json.loads(lines[-1][5:])
        if 'error' in cls.out:
            raise AssertionError(cls.out['error'] + '\n' + proc.stderr[-3000:])

    def test_a_tap_on_any_part_takes_the_completion(self):  # brief item 1
        self.assertEqual([True, True], self.out['hint_shown'])
        # [taken, accepted, cursor, text]: taken once per tap, Enter's signal untouched, the cursor stays at the end
        self.assertEqual([1, 0, 3, 'ACI'], self.out['tap_typed'])
        self.assertEqual([2, 0, 3], self.out['tap_pale'])
        self.assertEqual([3, 0, 3], self.out['tap_empty'])
        self.assertEqual([4, 0, 3], self.out['tap_top'])

    def test_the_arrow(self):  # brief item 2
        geo = self.out['arrow_geo']
        self.assertGreaterEqual(geo['w'], 48)
        self.assertGreaterEqual(geo['h'], 48)
        # its name: the button's text (a ToolButton's accessible name), drawn as the icon only
        self.assertEqual('Take the name', geo['name'])
        self.assertIs(True, geo['icon_only'])
        self.assertLessEqual(geo['hint_right'], geo['x'])  # the pale text ends where the arrow begins
        self.assertGreaterEqual(geo['field_right_padding'], 48)
        # one click: taken (5th), Enter's signal untouched, the field keeps the focus and its cursor
        self.assertEqual([5, 0, True, 3], self.out['arrow_click'])
        visible, hint_right, arrow_x = self.out['long']
        self.assertIs(True, visible)
        self.assertLessEqual(hint_right, arrow_x)

    def test_without_a_hint_the_field_behaves_as_before(self):  # brief item 1, last sentence
        self.assertEqual([False, False], self.out['no_completion'])
        self.assertEqual([5, 0, 1], self.out['no_completion_click'])  # the cursor goes between 'A' and 'C'
        self.assertEqual([False, False], self.out['cursor_inside'])
        self.assertEqual([5, 0, 2], self.out['cursor_inside_click'])
        self.assertEqual([True, True], self.out['cursor_back'])

    def test_a_composed_word(self):  # brief item 4
        self.assertEqual([True, True, 'ACIn', 'ACI'], self.out['composing'])
        self.assertEqual([6, 0], self.out['composing_click'])

    def test_the_action_keys(self):  # brief item 3
        self.assertEqual([1, 'ACI'], self.out['search_key'])
        self.assertEqual(2, self.out['return_key'])  # one each, not twice
        self.assertEqual(3, self.out['enter_key'])
        self.assertEqual(['ACIa', 3, 0], self.out['letter'])

    def test_off_by_default(self):
        self.assertEqual([True, False], self.out['off_shown'])
        self.assertEqual([0, 0, 1], self.out['off_click'])
        self.assertEqual(0, self.out['off_search'])
        self.assertEqual(1, self.out['off_return'])
        off_padding, plain_padding, plain_arrow = self.out['paddings']
        self.assertEqual(plain_padding, off_padding)
        self.assertIs(False, plain_arrow)
        self.assertLess(plain_padding, 48)


class TestNoAccessibleAttachedType(unittest.TestCase):
    """linter: reads the QML sources of the Material 3 GUI as text. The app's Qt for Android is built without
    accessibility: there the attached type `Accessible` does not exist, a file using it fails to load, and with
    M3TextField that took the whole GUI down on the emulator (track node-search, first final build). The desktop Qt of
    the tests has the type, so only a reading of the sources catches it."""

    def test_no_qml_file_uses_it(self):
        roots = [M3, os.path.join(ROOT, 'electrum', 'plugins')]
        offenders = []
        for root in roots:
            for dirpath, _dirs, files in os.walk(root):
                for name in files:
                    if not name.endswith('.qml'):
                        continue
                    path = os.path.join(dirpath, name)
                    with open(path, encoding='utf-8') as f:
                        for n, line in enumerate(f, 1):
                            code = line.split('//', 1)[0]
                            if 'Accessible.' in code or 'Accessible {' in code:
                                offenders.append(f'{os.path.relpath(path, ROOT)}:{n}')
        self.assertEqual([], offenders)


class TestNodeSearchLinters(unittest.TestCase):
    """linter: reads product sources as text (OpenChannelDialog.qml)."""

    def setUp(self):
        dlg = _read('electrum', 'gui', 'qml', 'components_m3', 'OpenChannelDialog.qml')
        self.dlg = dlg
        start = dlg.index('id: searchField')
        self.field = dlg[start:dlg.index('\n                    }\n', start)]

    def _lines(self, text):
        return [x.strip() for x in text.split('\n') if x.strip() and not x.strip().startswith('//')]

    def test_the_search_runs_on_the_shown_text(self):  # brief item 4 (BR-53)
        lines = self._lines(self.field)
        self.assertIn('onDisplayTextChanged: searchTimer.restart()', lines)
        self.assertIn('onTriggered: channelopener.searchText = searchField.displayText', lines)
        self.assertIn("completion: channelopener.searchText === searchField.displayText"
                      " ? channelopener.searchCompletion : ''", lines)
        self.assertNotIn('searchField.text', self.dlg)
        empty = self.dlg[self.dlg.index("text: qsTranslate('OpenChannelDialog', 'No node found')") - 400:]
        self.assertIn("visible: channelopener.searchIndexReady && searchField.displayText.trim() !== ''", empty)
        self.assertIn('&& channelopener.searchText === searchField.displayText', empty)

    def test_every_way_to_take_it_picks_as_enter(self):  # brief items 1-3 (BR-57)
        lines = self._lines(self.field)
        for line in ('field.EnterKey.type: Qt.EnterKeySearch', 'searchKeyAccepts: true', 'completionAcceptable: true',
                     "completionActionName: qsTranslate('OpenChannelDialog', 'Choose the suggested node')",
                     'onAccepted: root._acceptSearch()', 'onCompletionAccepted: root._acceptSearch()'):
            with self.subTest(line=line):
                self.assertIn(line, lines)
        body = self.dlg[self.dlg.index('    function _acceptSearch() {\n'):]
        body = body[:body.index('\n    }\n') + len('\n    }\n')]
        self.assertEqual(['function _acceptSearch() {', 'searchTimer.stop()',
                          'channelopener.searchText = searchField.displayText',
                          'if (channelopener.searchResults.length > 0)', 'root._pickSearchResult(0)', '}'],
                         self._lines(body))
