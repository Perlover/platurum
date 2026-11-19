"""Platurum, track keyboard-fields (BR-44): the text input being typed into is kept above the on-screen keyboard.

Behaviour (the real components_m3/controls/M3KeyboardFollower.qml in a real QQuickWindow, offscreen platform, in a
subprocess; the scenes are written here with fixed geometry, so the expected scroll positions are literals computed by
hand from that geometry and the follower's documented margins, never read from the follower):
- TestFollowerScrolls: a field below the part above the keyboard comes up to it with the margin below; one already in
  view stays; one above the view comes down with the margin above; the same in a ListView; a read-only input, a
  non-input and a closed keyboard move nothing; a Flickable with its own rule (scrollsToFocusItself) is not moved; a
  Flickable that flicks sideways only (the wizard's SwipeView) is never scrolled up or down (found on the emulator).
- TestRiseToTop: an item declaring riseToTop goes to the top of the view; a content too short gets room below it
  (bottomMargin) while the keyboard is open, and its own value back (and the view back in its bounds) once it closes.
- TestNested: a text area in its own box (M3TextArea), a TextArea in a ScrollView (the recipient box of Send): the
  outer view shows the whole box, the inner one is left alone.
- TestRealControls: M3TextField (riseToTop), M3PasswordField with the real Material 3 theme (M3Theme.qml).
- TestTriggers: through the window's own activeFocusItem and the follower's timer: the keyboard opening scrolls, typing
  after a scroll by hand does not scroll back, the animated scroll ends where the immediate one does.

Linters (they read product sources as text): TestKeyboardFieldsLinters — main.qml makes one follower bound to the
zone, its state and the window's focus; the node search declares riseToTop; the note and the bar of the Open Channel
dialog step aside while it is typed into, and its content stays draggable over the room given below it; PasswordDialog
keeps its own rule.
"""
import json
import os
import re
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
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QMetaObject, Qt, Q_RETURN_ARG, Q_ARG, pyqtProperty
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

class Dummy(QObject):
    pass

class Config(QObject):
    @pyqtProperty(str, constant=True)
    def m3Theme(self):
        return 'light'

app = QGuiApplication(sys.argv[:1])
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
m3dir, case = sys.argv[1], sys.argv[2]
engine = QQmlEngine()
config = Config()
engine.rootContext().setContextProperty('Config', config)
engine.rootContext().setContextProperty('FixedFont', 'monospace')

def spin(ms):
    t0 = time.monotonic()
    while (time.monotonic() - t0) * 1000 < ms:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

def scene(content, settle='100000'):
    qml = (
        'import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Window\n'
        'import "%s"\nimport "%s"\n' % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
        + 'Window {\n id: win\n width: 400\n height: 800\n visible: true\n'
        + ' property QtObject m3: M3Theme {}\n'
        + ' Item { id: zone; objectName: "zone"; width: 400; height: 800 }\n'
        + ' M3KeyboardFollower { id: follower; objectName: "follower"; zone: zone; focusItem: win.activeFocusItem;'
        + ' scrollDuration: 0; settleDelay: %s }\n' % settle
        + content + '\n}\n')
    c = QQmlComponent(engine)
    c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
    w = c.create()
    if w is None:
        print('JSON ' + json.dumps({'error': c.errorString()}))
        sys.exit(0)
    w.requestActivate()
    spin(50)
    return w

def find(w, name):
    o = w.findChild(QObject, name)
    if o is None:
        print('JSON ' + json.dumps({'error': 'no object ' + name}))
        sys.exit(0)
    return o

def call(obj, method, *args):
    return QMetaObject.invokeMethod(obj, method, Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'),
                                    *[Q_ARG('QVariant', a) for a in args])

def focus(w, name):
    QMetaObject.invokeMethod(find(w, name), 'forceActiveFocus', Qt.ConnectionType.DirectConnection)
    spin(20)

def keyboard(w, free_height):
    find(w, 'zone').setProperty('height', free_height)
    find(w, 'follower').setProperty('keyboardVisible', True)

FIELD = 'TextField { objectName: "field"; y: %d; width: 300; height: 56 %s }'
out = {}

def flick(content, height=800, content_height=2000, extra=''):
    return ('Flickable { objectName: "flick"; width: 400; height: %d; contentHeight: %d; %s\n %s\n}'
            % (height, content_height, extra, content))

if case == 'below':
    for h in (800, 400):  # the Flickable under the keyboard, or shrunk above it as the zone shrinks the pages
        w = scene(flick(FIELD % (600, ''), height=h))
        keyboard(w, 400)
        focus(w, 'field')
        n = call(find(w, 'follower'), 'follow')
        out[str(h)] = [n, find(w, 'flick').property('contentY')]
elif case == 'inview':
    w = scene(flick(FIELD % (100, '')))
    keyboard(w, 400)
    focus(w, 'field')
    out['r'] = [call(find(w, 'follower'), 'follow'), find(w, 'flick').property('contentY')]
elif case == 'above':
    w = scene(flick(FIELD % (600, '')))
    find(w, 'flick').setProperty('contentY', 1000)
    keyboard(w, 400)
    focus(w, 'field')
    out['r'] = [call(find(w, 'follower'), 'follow'), find(w, 'flick').property('contentY')]
elif case == 'listview':
    w = scene('ListView { id: lv; objectName: "flick"; width: 400; height: 800; model: 20; '
              'delegate: Item { width: 400; height: 100; required property int index; '
              'TextField { width: 300; height: 56 } } }\n'
              'function focusRow(i) { lv.itemAtIndex(i).children[0].forceActiveFocus(); '
              'return lv.itemAtIndex(i).children[0].mapToItem(lv.contentItem, 0, 0).y }')
    keyboard(w, 400)
    out['row_y'] = call(w, 'focusRow', 6)
    spin(20)
    out['r'] = [call(find(w, 'follower'), 'follow'), find(w, 'flick').property('contentY')]
elif case == 'swipeview':
    # the wizard's pages: a horizontal SwipeView (a ListView flicking sideways) around each page's own Flickable
    for y in (600, 8):
        w = scene('SwipeView { id: sv; width: 400; height: 800\n'
                  ' Item { Flickable { objectName: "flick"; width: 400; height: 790; contentHeight: 2000\n'
                  '  TextField { objectName: "field"; y: %d; width: 300; height: 56 } } } }\n'
                  'function svState() { var l = sv.contentItem; return [l.contentY, l.bottomMargin, l.flickableDirection] }'
                  % y)
        keyboard(w, 400)
        focus(w, 'field')
        n = call(find(w, 'follower'), 'follow')
        r = [n, find(w, 'flick').property('contentY')] + call(w, 'svState').toVariant()
        find(w, 'follower').setProperty('keyboardVisible', False)
        call(find(w, 'follower'), 'release')
        out[str(y)] = r + call(w, 'svState').toVariant()[:2]
elif case == 'nothing':
    w = scene(flick(FIELD % (600, '; readOnly: true') + '\n Rectangle { objectName: "box"; y: 700; width: 100; height: 50; focus: true }'
                    + '\n TextField { objectName: "other"; y: 900; width: 300; height: 56 }'))
    f = find(w, 'follower')
    focus(w, 'other')
    out['closed'] = [call(f, 'follow'), find(w, 'flick').property('contentY')]
    keyboard(w, 400)
    focus(w, 'field')
    out['readonly'] = [call(f, 'follow'), find(w, 'flick').property('contentY')]
    focus(w, 'box')
    out['noinput'] = [call(f, 'follow'), find(w, 'flick').property('contentY')]
elif case == 'ownrule':
    w = scene(flick(FIELD % (600, ''), extra='readonly property bool scrollsToFocusItself: true'))
    keyboard(w, 400)
    focus(w, 'field')
    out['r'] = [call(find(w, 'follower'), 'follow'), find(w, 'flick').property('contentY')]
elif case == 'risetotop':
    for rise in ('true', 'false'):
        w = scene(flick('Item { objectName: "box"; property bool riseToTop: %s; y: 300; width: 300; height: 56\n'
                        ' TextField { objectName: "field"; anchors.fill: parent } }' % rise,
                        height=400, content_height=500))
        keyboard(w, 400)
        focus(w, 'field')
        fl = find(w, 'flick')
        r = [call(find(w, 'follower'), 'follow'), fl.property('contentY'), fl.property('bottomMargin')]
        find(w, 'follower').setProperty('keyboardVisible', False)
        find(w, 'zone').setProperty('height', 800)
        r.append(call(find(w, 'follower'), 'release'))
        spin(50)
        out[rise] = r + [fl.property('bottomMargin'), fl.property('contentY')]
elif case == 'risetotop_own_margin':
    w = scene(flick('Item { property bool riseToTop: true; y: 300; width: 300; height: 56\n'
                    ' TextField { objectName: "field"; anchors.fill: parent } }',
                    height=400, content_height=500, extra='bottomMargin: 10'))
    keyboard(w, 400)
    focus(w, 'field')
    fl = find(w, 'flick')
    r = [call(find(w, 'follower'), 'follow'), fl.property('contentY'), fl.property('bottomMargin')]
    find(w, 'follower').setProperty('keyboardVisible', False)
    r.append(call(find(w, 'follower'), 'release'))
    spin(50)
    out['r'] = r + [fl.property('bottomMargin'), fl.property('contentY')]
elif case == 'trigger_release':
    w = scene(flick('Item { property bool riseToTop: true; y: 300; width: 300; height: 56\n'
                    ' TextField { objectName: "field"; anchors.fill: parent } }',
                    height=400, content_height=500), settle='10')
    fl = find(w, 'flick')
    keyboard(w, 400)
    focus(w, 'field')
    spin(300)
    out['open'] = [fl.property('contentY'), fl.property('bottomMargin')]
    find(w, 'follower').setProperty('keyboardVisible', False)
    find(w, 'zone').setProperty('height', 800)
    spin(300)
    out['closed'] = [fl.property('contentY'), fl.property('bottomMargin')]
elif case == 'textarea':
    for lines in (1, 30):
        w = scene(flick('M3TextArea { objectName: "area"; y: 600; width: 300; height: 120 }'))
        area = find(w, 'area')
        area.setProperty('text', '\n'.join('line %d' % i for i in range(lines)))
        keyboard(w, 400)
        QMetaObject.invokeMethod(area.property('textArea'), 'forceActiveFocus', Qt.ConnectionType.DirectConnection)
        spin(20)
        inner = area.property('contentY')
        n = call(find(w, 'follower'), 'follow')
        out[str(lines)] = [n, find(w, 'flick').property('contentY'), area.property('contentY') == inner]
elif case == 'scrollview':
    w = scene(flick('ScrollView { objectName: "sv"; y: 600; width: 300; height: 100\n'
                    ' TextArea { objectName: "field"; text: "bc1q" } }'))
    keyboard(w, 400)
    focus(w, 'field')
    out['r'] = [call(find(w, 'follower'), 'follow'), find(w, 'flick').property('contentY')]
elif case == 'm3textfield':
    w = scene(flick('M3TextField { objectName: "tf"; riseToTop: true; y: 300; width: 300 }', height=400, content_height=500))
    keyboard(w, 400)
    QMetaObject.invokeMethod(find(w, 'tf').property('field'), 'forceActiveFocus', Qt.ConnectionType.DirectConnection)
    spin(20)
    fl = find(w, 'flick')
    out['r'] = [call(find(w, 'follower'), 'follow'), fl.property('contentY'), fl.property('bottomMargin')]
elif case == 'm3password':
    w = scene(flick('M3PasswordField { objectName: "pw"; y: 600; width: 300 }'))
    keyboard(w, 400)
    field = find(w, 'pw').property('field')
    QMetaObject.invokeMethod(field, 'forceActiveFocus', Qt.ConnectionType.DirectConnection)
    spin(20)
    out['field_height'] = field.property('height')
    out['field_y'] = field.property('y')
    out['r'] = [call(find(w, 'follower'), 'follow'), find(w, 'flick').property('contentY')]
elif case == 'trigger':
    w = scene(flick(FIELD % (600, '')), settle='10')
    fl = find(w, 'flick')
    focus(w, 'field')
    spin(100)
    out['focused_no_keyboard'] = fl.property('contentY')
    keyboard(w, 400)
    spin(300)
    out['keyboard_open'] = fl.property('contentY')
    fl.setProperty('contentY', 0)  # the user scrolls back by hand
    QMetaObject.invokeMethod(find(w, 'field'), 'insert', Qt.ConnectionType.DirectConnection, Q_ARG(int, 0), Q_ARG(str, 'abc'))
    spin(300)
    out['after_typing'] = [find(w, 'field').property('text'), fl.property('contentY')]
elif case == 'animated':
    w = scene(flick(FIELD % (600, '')))
    find(w, 'follower').setProperty('scrollDuration', 150)
    keyboard(w, 400)
    focus(w, 'field')
    fl = find(w, 'flick')
    n = call(find(w, 'follower'), 'follow')
    out['at_return'] = [n, fl.property('contentY')]
    spin(600)
    out['after'] = fl.property('contentY')
print('JSON ' + json.dumps(out))
'''


def _run(case: str) -> dict:
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, case], capture_output=True, text=True, env=env, cwd=ROOT,
                          timeout=180)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if proc.returncode != 0 or not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'] + '\n' + proc.stderr[-3000:])
    return out


# The scenes: a window 400 x 800; the keyboard leaves the top 400 free (the zone's bottom); the follower's margins of
# main.qml are 16 above and 32 below (M3KeyboardFollower defaults, the same values main.qml passes as m3.space16 and
# m3.space32). A field of height 56 at content y 600: its bottom 656 + 32 must come to 400 -> contentY 288.

class TestFollowerScrolls(unittest.TestCase):

    def test_a_field_below_comes_up_to_the_keyboard_with_the_margin(self):
        out = _run('below')
        self.assertEqual([1, 288], out['800'])  # the Flickable reaches under the keyboard: the keyboard's top counts
        self.assertEqual([1, 288], out['400'])  # the Flickable shrunk above the keyboard: its own bottom counts

    def test_a_field_in_view_stays(self):
        self.assertEqual([0, 0], _run('inview')['r'])

    def test_a_field_above_the_view_comes_down_with_the_margin_above(self):
        # contentY 1000, the field's top 600 - 16
        self.assertEqual([1, 584], _run('above')['r'])

    def test_a_field_in_a_listview_delegate(self):
        # delegate 6 of height 100: the field at 600..656
        out = _run('listview')
        self.assertEqual(600, out['row_y'])
        self.assertEqual([1, 288], out['r'])

    def test_a_sideways_flickable_is_not_scrolled_up(self):
        # found on the emulator (the wizard's password page moved up by 16 dp): the page's own Flickable comes to 288,
        # the SwipeView's ListView (flickableDirection 1 = Flickable.HorizontalFlick) keeps contentY 0 and no room
        # [scrolled, page contentY, SwipeView contentY, its bottomMargin, its flickableDirection, then after the close:
        # SwipeView contentY, bottomMargin]
        out = _run('swipeview')
        self.assertEqual([1, 288, 0, 0, 1, 0, 0], out['600'])
        # a field at the top of the page (8): nothing to scroll anywhere
        self.assertEqual([0, 0, 0, 0, 1, 0, 0], out['8'])

    def test_nothing_moves_without_an_input_taking_typing(self):
        out = _run('nothing')
        self.assertEqual([0, 0], out['closed'])     # a field below the keyboard's place, the keyboard closed
        self.assertEqual([0, 0], out['readonly'])   # a read-only field
        self.assertEqual([0, 0], out['noinput'])    # the focus on an item that is not a text input

    def test_a_flickable_with_its_own_rule_is_left_alone(self):
        self.assertEqual([0, 0], _run('ownrule')['r'])


class TestRiseToTop(unittest.TestCase):

    def test_the_search_goes_to_the_top_and_the_room_below_is_given_back(self):
        # view 400, content 500 (maxY 100); the item at 300: contentY 300 - 16 = 284 needs 184 more room below
        out = _run('risetotop')
        # [scrolled, contentY, bottomMargin while open, Flickables given back, bottomMargin after, contentY after]
        self.assertEqual([1, 284, 184, 1, 0, 100], out['true'])
        # without riseToTop the same field is already in view with its margins (356 + 32 <= 400): nothing moves
        self.assertEqual([0, 0, 0, 0, 0, 0], out['false'])

    def test_a_flickables_own_bottom_margin_comes_back(self):
        # bottomMargin 10: maxY 110, 284 needs 174 more; after the close: 10 again, contentY 110
        self.assertEqual([1, 284, 184, 1, 10, 110], _run('risetotop_own_margin')['r'])


class TestNested(unittest.TestCase):

    def test_a_text_area_in_its_own_box(self):
        out = _run('textarea')
        # the box (M3TextArea, height 120 at 600) whole: 720 + 32 - 400 = 352; the box's own scroll is untouched,
        # with one line and with a text taller than the box
        self.assertEqual([1, 352, True], out['1'])
        self.assertEqual([1, 352, True], out['30'])

    def test_a_text_area_in_a_scroll_view(self):
        # the ScrollView (height 100 at 600) whole: 700 + 32 - 400 = 332
        self.assertEqual([1, 332], _run('scrollview')['r'])


class TestRealControls(unittest.TestCase):

    def test_m3_text_field_rises_to_top(self):
        # the M3TextField at 300 in a view of 400 over a content of 500: 284, room 184
        self.assertEqual([1, 284, 184], _run('m3textfield')['r'])

    def test_m3_password_field(self):
        out = _run('m3password')
        # the TextField of the control (its height is the Material style's, read from the scene) at the top of the
        # control: its bottom + 32 comes to 400
        self.assertEqual(0, out['field_y'])
        self.assertGreater(out['field_height'], 30)
        self.assertEqual([1, 600 + out['field_height'] + 32 - 400], out['r'])


class TestTriggers(unittest.TestCase):

    def test_the_keyboard_opening_scrolls_typing_does_not(self):
        out = _run('trigger')
        self.assertEqual(0, out['focused_no_keyboard'])
        self.assertEqual(288, out['keyboard_open'])
        self.assertEqual(['abc', 0], out['after_typing'])

    def test_the_room_below_comes_back_when_the_keyboard_closes(self):
        out = _run('trigger_release')
        self.assertEqual([284, 184], out['open'])
        self.assertEqual([100, 0], out['closed'])

    def test_the_animated_scroll_ends_at_the_same_place(self):
        out = _run('animated')
        self.assertEqual([1, 0], out['at_return'])  # the animation has only started
        self.assertEqual(288, out['after'])


class TestKeyboardFieldsLinters(unittest.TestCase):
    """linter: reads product sources as text (QML)."""

    def test_main_qml_makes_one_follower_bound_to_the_zone(self):
        main = _read('electrum', 'gui', 'qml', 'components_m3', 'main.qml')
        blocks = re.findall(r'\n    M3KeyboardFollower \{\n(.*?)\n    \}\n', main, re.S)
        self.assertEqual(1, len(blocks))
        lines = sorted(x.strip() for x in blocks[0].split('\n'))
        self.assertEqual(sorted(["keyboardVisible: _keyboardFreeZone.state === 'visible'",
                                 'zone: _keyboardFreeZone', 'focusItem: app.activeFocusItem',
                                 'marginAbove: m3.space16', 'marginBelow: m3.space32']), lines)
        self.assertIn("name: 'visible'", main)

    def test_the_open_channel_dialog(self):
        dlg = _read('electrum', 'gui', 'qml', 'components_m3', 'OpenChannelDialog.qml')
        search = dlg[dlg.index('id: searchField'):dlg.index('id: searchTimer')]
        self.assertIn('\n                        riseToTop: true\n', search)
        self.assertEqual(1, dlg.count('riseToTop'))
        self.assertIn("readonly property bool _searching: searchField.field.activeFocus && "
                      "app.keyboardFreeZone.state === 'visible'\n", dlg)
        bar = dlg[dlg.index('\n        TxDialogButtonBar {\n'):]
        bar = bar[:bar.index('\n        }\n')]
        self.assertIn('\n            visible: !root._searching\n', bar)
        # the room given below the content keeps the content draggable by hand
        self.assertIn('\n            interactive: height < contentHeight + bottomMargin\n', dlg)

    def test_password_dialog_keeps_its_own_rule(self):
        dlg = _read('electrum', 'gui', 'qml', 'components_m3', 'PasswordDialog.qml')
        flick = dlg[dlg.index('contentItem: Flickable {'):dlg.index('ColumnLayout {', dlg.index('contentItem: Flickable {'))]
        self.assertIn('readonly property bool scrollsToFocusItself: true\n', flick)
