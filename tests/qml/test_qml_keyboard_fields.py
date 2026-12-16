"""Platurum, track keyboard-fields (BR-44): the text input being typed into is kept above the on-screen keyboard.

Behaviour (the real components_m3/controls/M3KeyboardFollower.qml in a real QQuickWindow, offscreen platform, in a
subprocess; the scenes are written here with fixed geometry, so the expected scroll positions are literals computed by
hand from that geometry and the follower's documented margins, never read from the follower):
- TestFollowerScrolls: a field below the part above the keyboard comes up to it with the margin below; one already in
  view stays; one above the view comes down with the margin above; the same in a ListView; a read-only input, a
  non-input, a hidden input and a closed keyboard move nothing; a Flickable with its own rule (scrollsToFocusItself) is
  not moved; a Flickable that flicks sideways only (the wizard's SwipeView) is never scrolled up or down (found on the
  emulator); a Flickable ending above the keyboard (a bar pinned under it) and one offset from the window's top; a
  field taller than the view is made to fill it; an item kept in view below the field (keptInViewBelow: the line of
  the badge under M3AmountField, BR-618) widens the margin below to its bottom.
- TestRiseToTop: an item declaring riseToTop goes to the top of the view; a content too short gets room below it
  (bottomMargin) while the keyboard is open, and its own value back (and the view back in its bounds) once it closes,
  also after two scrolls needing room in one keyboard session.
- TestNested: a text area in its own box (M3TextArea), a TextArea in a ScrollView (the recipient box of Send): the
  outer view shows the whole box, the inner one is left alone; the box of M3TextArea is never scrolled inside, at its
  start, flicked to its end, or across the keyboard's top; a text box (M3TextArea, or a TextArea in a ScrollView)
  larger than the free part with its margins is shown whole without them, its cursor above the keyboard.
- TestRealControls: M3TextField (riseToTop), M3PasswordField with the real Material 3 theme (M3Theme.qml).
- TestTriggers: through the window's own activeFocusItem and the follower's timer: the keyboard opening scrolls, typing
  after a scroll by hand does not scroll back, the keyboard growing after it opened is followed, the animated scroll
  ends where the immediate one does.

Linters (they read product sources as text): TestKeyboardFieldsLinters — main.qml makes one follower bound to the
zone, its state and the window's focus; the node search declares riseToTop; the note and the bar of the Open Channel
dialog step aside while it is typed into, and its content stays draggable over the room given below it; a picked node
ends the typing; the dialogs with their own rule (PasswordDialog, OtpDialog) keep it.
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
elif case == 'hidden':
    # an input hidden while it has the focus keeps the window's active focus (Qt 6): nothing to show
    w = scene(flick(FIELD % (600, '')))
    keyboard(w, 400)
    focus(w, 'field')
    find(w, 'field').setProperty('visible', False)
    spin(20)
    out['r'] = [find(w, 'field').property('activeFocus'), call(find(w, 'follower'), 'follow'),
                find(w, 'flick').property('contentY')]
elif case == 'below_item':
    # BR-618 (track amount-btc fix round 2, review B N1): the field (56 at content y 600) in an item that declares
    # keptInViewBelow — a line of 48 at 660 (its bottom 108 under the field's top), shown or hidden, deeper than the
    # margin below (32) or not (a line of 10 at 660: its bottom 14 under the field's bottom)
    for name, decl, line in (('deep', 'line', 'y: 60; height: 48'), ('none', 'null', 'y: 60; height: 48'),
                             ('hidden', 'line', 'y: 60; height: 48; visible: false'),
                             ('shallow', 'line', 'y: 60; height: 10')):
        w = scene(flick('Item { y: 600; width: 300; height: 108; property Item keptInViewBelow: %s\n'
                        ' TextField { objectName: "field"; width: 300; height: 56 }\n'
                        ' Item { id: line; width: 300; %s } }' % (decl, line)))
        keyboard(w, 400)
        focus(w, 'field')
        out[name] = [call(find(w, 'follower'), 'follow'), find(w, 'flick').property('contentY')]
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
elif case == 'pinned':
    # a Flickable whose own bottom is above the keyboard's top (a bar pinned under it), offset by a title bar
    w = scene('Flickable { objectName: "flick"; y: 50; width: 400; height: 250; contentHeight: 2000\n'
              ' TextField { objectName: "field"; y: 600; width: 300; height: 56 } }\n'
              'Rectangle { y: 300; width: 400; height: 100 }')
    keyboard(w, 400)
    focus(w, 'field')
    out['r'] = [call(find(w, 'follower'), 'follow'), find(w, 'flick').property('contentY')]
elif case == 'offset_under':
    # the same offset Flickable reaching under the keyboard
    w = scene('Flickable { objectName: "flick"; y: 50; width: 400; height: 750; contentHeight: 2000\n'
              ' TextField { objectName: "field"; y: 600; width: 300; height: 56 } }')
    keyboard(w, 400)
    focus(w, 'field')
    out['r'] = [call(find(w, 'follower'), 'follow'), find(w, 'flick').property('contentY')]
elif case == 'twice':
    # one keyboard session, two scrolls of the same short Flickable that both need room below
    w = scene(flick('Item { property bool riseToTop: true; y: 300; width: 300; height: 56\n'
                    ' TextField { objectName: "field"; anchors.fill: parent } }\n'
                    ' TextField { objectName: "field2"; y: 480; width: 300; height: 56 }',
                    height=400, content_height=500))
    fl = find(w, 'flick')
    f = find(w, 'follower')
    keyboard(w, 400)
    focus(w, 'field')
    a = [call(f, 'follow'), fl.property('contentY'), fl.property('bottomMargin')]
    fl.setProperty('contentY', 0)
    find(w, 'zone').setProperty('height', 200)
    focus(w, 'field2')
    b = [call(f, 'follow'), fl.property('contentY'), fl.property('bottomMargin')]
    f.setProperty('keyboardVisible', False)
    find(w, 'zone').setProperty('height', 800)
    call(f, 'release')
    spin(50)
    out['r'] = [a, b, fl.property('bottomMargin')]
elif case == 'grow':
    # the zone shrinks again after the keyboard is already visible (an IME reporting its height in two steps)
    w = scene(flick(FIELD % (300, '')), settle='10')
    fl = find(w, 'flick')
    keyboard(w, 500)
    focus(w, 'field')
    spin(200)
    first = fl.property('contentY')
    find(w, 'zone').setProperty('height', 300)
    spin(200)
    out['r'] = [first, fl.property('contentY')]
elif case == 'tall':
    # a field taller than the view (150 in a view of 100, the keyboard below the view): scrolled to the given
    # contentY by hand first, then it takes the focus
    for name, y, start in (('sliver', 200, 330), ('inside', 50, 0), ('fills', 50, 80)):
        w = scene(flick('TextField { objectName: "field"; y: %d; width: 300; height: 150 }' % y, height=100))
        find(w, 'flick').setProperty('contentY', start)
        keyboard(w, 800)
        focus(w, 'field')
        out[name] = [call(find(w, 'follower'), 'follow'), find(w, 'flick').property('contentY')]
elif case == 'box':
    # an M3TextArea (its own box, height 120, follows its cursor itself) with a text taller than the box
    def area_scene(y, lines, settle):
        w = scene(flick('M3TextArea { objectName: "area"; y: %d; width: 300; height: 120 }' % y), settle=settle)
        area = find(w, 'area')
        area.setProperty('text', '\n'.join('line %d' % i for i in range(lines)))
        return w, area, area.property('textArea')
    # in view (100..220), the cursor at the start, the box at its start; then the keyboard opens (the follower's timer)
    w, area, edit = area_scene(100, 30, '10')
    QMetaObject.invokeMethod(edit, 'forceActiveFocus', Qt.ConnectionType.DirectConnection)
    spin(20)
    edit.setProperty('cursorPosition', 0)
    spin(20)
    before = area.property('contentY')
    keyboard(w, 400)
    spin(300)
    out['start'] = [before, area.property('contentY'), area.property('bottomMargin'),
                    find(w, 'flick').property('contentY')]
    # in view, the cursor at the end, the box flicked by hand to its very end; then the keyboard opens
    w, area, edit = area_scene(100, 30, '10')
    QMetaObject.invokeMethod(edit, 'forceActiveFocus', Qt.ConnectionType.DirectConnection)
    spin(20)
    edit.setProperty('cursorPosition', len(edit.property('text')))
    spin(20)
    end = area.property('contentHeight') - area.property('height')
    area.setProperty('contentY', end)
    spin(20)
    keyboard(w, 400)
    spin(300)
    out['end'] = [end, area.property('contentY'), area.property('bottomMargin'), find(w, 'flick').property('contentY')]
    # across the keyboard's top (350..470, the keyboard's top at 400), four lines (shorter than the box)
    w, area, edit = area_scene(350, 4, '100000')
    keyboard(w, 400)
    QMetaObject.invokeMethod(edit, 'forceActiveFocus', Qt.ConnectionType.DirectConnection)
    spin(20)
    n = call(find(w, 'follower'), 'follow')
    out['across'] = [n, area.property('contentY'), area.property('bottomMargin'), find(w, 'flick').property('contentY')]
elif case == 'box_free_small':
    # a box of 160 at 100..260, the keyboard's top at 180: the free part is smaller than the box with its margins; a
    # long text, the cursor at its end (the box follows it itself). The box: M3TextArea (never scrolled by the
    # follower), or a TextArea in a ScrollView (Send's recipient: the follower may scroll it; its text fills its view)
    for name, box in (('textarea', 'M3TextArea { id: box; y: 100; width: 300; height: 160 }'),
                      ('scrollview', 'ScrollView { id: box; y: 100; width: 300; height: 160\n TextArea { } }')):
        w = scene(flick(box)
                  + '\nfunction boxFlick() { return box.contentY !== undefined ? box : box.contentItem }'
                  + '\nfunction edit() { return box.textArea !== undefined ? box.textArea'
                  + ' : box.contentItem.contentItem.children[0] }'
                  + '\nfunction boxY() { return boxFlick().contentY }'
                  + '\nfunction cursorBottom() { var e = edit(); var c = e.cursorRectangle;'
                  + ' return e.mapToItem(null, c.x, c.y + c.height).y }')
        edit = call(w, 'edit')
        edit.setProperty('text', '\n'.join('line %d' % i for i in range(30)))
        QMetaObject.invokeMethod(edit, 'forceActiveFocus', Qt.ConnectionType.DirectConnection)
        spin(20)
        edit.setProperty('cursorPosition', len(edit.property('text')))
        spin(20)
        inner = call(w, 'boxY')
        keyboard(w, 180)
        n = call(find(w, 'follower'), 'follow')
        spin(20)
        out[name] = [n, find(w, 'flick').property('contentY'), call(w, 'boxY') - inner, call(w, 'cursorBottom') <= 180]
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

    def test_a_hidden_input_is_not_followed(self):
        # fix round 1 (F5, the visibility check): the hidden field still has the focus, the view does not move
        self.assertEqual([True, 0, 0], _run('hidden')['r'])

    def test_an_item_kept_in_view_below_the_field(self):
        # BR-618 (track amount-btc fix round 2, review B N1): the margin under the field reaches the declared item's
        # bottom when it is deeper — the line's bottom 600 + 108 must come to 400: 308 (by hand); not declared, hidden,
        # or within the margin (its bottom 670 < 656 + 32): the field with its margin as before, 288
        out = _run('below_item')
        self.assertEqual({'deep': [1, 308], 'none': [1, 288], 'hidden': [1, 288], 'shallow': [1, 288]}, out)

    def test_a_flickable_with_its_own_rule_is_left_alone(self):
        self.assertEqual([0, 0], _run('ownrule')['r'])

    def test_a_flickable_ending_above_the_keyboard(self):
        # fix round 1 (reviewer B): the Flickable at 50..300 of the window, a bar under it, the keyboard's top at 400:
        # its own bottom (250 in its coordinates) counts, not the keyboard's top (350): 656 + 32 - 250
        self.assertEqual([1, 438], _run('pinned')['r'])

    def test_an_offset_flickable_reaching_under_the_keyboard(self):
        # fix round 1 (reviewer B): the Flickable at 50..800: the keyboard's top in its coordinates is 400 - 50 = 350:
        # 656 + 32 - 350
        self.assertEqual([1, 338], _run('offset_under')['r'])

    def test_a_field_taller_than_the_view(self):
        # fix round 1 (F1, F4): a field of 150 in a view of 100 cannot be seen whole: it is made to fill the view.
        # Only a sliver of it at the top (at -130..20): its top comes to the top of the view, 330 - 130
        out = _run('tall')
        self.assertEqual([1, 200], out['sliver'])
        # it starts inside the view (50) and runs past its bottom: its top comes to the top, 0 + 50
        self.assertEqual([1, 50], out['inside'])
        # it already fills the view (at -30..120): left where it is
        self.assertEqual([0, 80], out['fills'])


class TestRiseToTop(unittest.TestCase):

    def test_the_search_goes_to_the_top_and_the_room_below_is_given_back(self):
        # view 400, content 500 (maxY 100); the item at 300: contentY 300 - 16 = 284 needs 184 more room below
        out = _run('risetotop')
        # [scrolled, contentY, bottomMargin while open, Flickables given back, bottomMargin after, contentY after]
        self.assertEqual([1, 284, 184, 1, 0, 100], out['true'])
        # without riseToTop the same field is already in view with its margins (356 + 32 <= 400): nothing moves
        self.assertEqual([0, 0, 0, 0, 0, 0], out['false'])

    def test_two_scrolls_needing_room_in_one_session_give_the_own_room_back(self):
        # fix round 1 (reviewer B): view 400, content 500. First the search (riseToTop at 300): 284, room 184. Then,
        # scrolled back to 0 by hand, the keyboard taller (zone 200) and a plain field at 480..536: 536 + 32 - 200 =
        # 368 above maxY 284 -> 84 more room (268). After the close the Flickable's own bottomMargin (0), not the 184
        # of the first scroll
        self.assertEqual([[1, 284, 184], [1, 368, 268], 0], _run('twice')['r'])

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

    def test_a_text_area_box_is_never_scrolled_inside(self):
        # fix round 1 (F1, reviewer A): the box follows its cursor itself; the follower moves only the page around it.
        # [box contentY before, after, box bottomMargin, page contentY]
        out = _run('box')
        # at its start (0): stays at 0 (the box in view at 100..220: the page does not move either)
        self.assertEqual([0, 0, 0, 0], out['start'])
        # flicked by hand to its very end (a text taller than the box): stays at its end
        self.assertGreater(out['end'][0], 120)
        self.assertEqual([out['end'][0], out['end'][0], 0, 0], out['end'])
        # across the keyboard's top: only the page moves, the box whole above the keyboard: 470 + 32 - 400
        self.assertEqual([1, 0, 0, 102], out['across'])

    def test_a_text_area_box_larger_than_the_free_part_with_its_margins(self):
        # fix round 2 (R1, reviewer A): box 160 at 100..260, keyboard's top 180 (160 + 16 + 32 does not fit). Each box
        # hands up the part of the text in its own view, cut by its own height, not by the keyboard's top; the text,
        # followed to its end, reaches the box's bottom (below it: its own bottom padding), so that part ends at 260
        # and fits without the margins: 260 - 180 = 80, and the cursor at the end comes above the keyboard's top.
        # [scrolled, page contentY, the box's own scroll change, the cursor's bottom at or above 180]
        out = _run('box_free_small')
        self.assertEqual([1, 80, 0, True], out['textarea'])    # M3TextArea (A's scene)
        self.assertEqual([1, 80, 0, True], out['scrollview'])  # a TextArea in a ScrollView (Send's recipient)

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

    def test_the_keyboard_growing_after_it_opened_is_followed(self):
        # fix round 1 (reviewer B): field at 300..356 in a view of 800; zone 500 first (388 fits: nothing), then 300
        # (the zone's height changed, the timer runs again): 388 - 300
        self.assertEqual([0, 88], _run('grow')['r'])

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
        # track keyboard-tap-427 (BR-427, plan v2 D1'): the zone is controls/M3KeyboardZone.qml, made once by main.qml
        # and fed the keyboard's top and the screen's height; its states live in the component
        zones = re.findall(r'\n    M3KeyboardZone \{\n(.*?)\n    \}\n', main, re.S)
        self.assertEqual(1, len(zones))
        self.assertEqual(sorted(['id: _keyboardFreeZone', 'parent: Overlay.overlay',
                                 'keyboardTop: Qt.inputMethod.keyboardRectangle.y / Screen.devicePixelRatio',
                                 'screenHeight: Screen.desktopAvailableHeight']),
                         sorted(x.strip() for x in zones[0].split('\n')))
        self.assertNotIn("name: 'visible'", main)
        self.assertIn("name: 'visible'", _read(M3, 'controls', 'M3KeyboardZone.qml'))

    def test_the_open_channel_dialog(self):
        dlg = _read('electrum', 'gui', 'qml', 'components_m3', 'OpenChannelDialog.qml')
        search = dlg[dlg.index('id: searchField'):dlg.index('id: searchTimer')]
        self.assertIn('\n                        riseToTop: true\n', search)
        self.assertEqual(1, dlg.count('riseToTop'))
        # track keyboard-tap-427 (BR-427, plan v2 D4): the same expression, through a Binding that keeps the last value
        # while the keyboard zone holds a press
        self.assertIn('\n    property bool _searching: false\n    Binding {\n        target: root\n'
                      "        property: '_searching'\n"
                      "        value: searchField.field.activeFocus && app.keyboardFreeZone.state === 'visible'\n"
                      '        when: app.keyboardFreeZone.held !== true\n'
                      '        restoreMode: Binding.RestoreNone\n    }\n', dlg)
        self.assertEqual(1, dlg.count('_searching:'))
        bar = dlg[dlg.index('\n        TxDialogButtonBar {\n'):]
        bar = bar[:bar.index('\n        }\n')]
        self.assertIn('\n            visible: !root._searching\n', bar)
        # the room given below the content keeps the content draggable by hand
        self.assertIn('\n            interactive: height < contentHeight + bottomMargin\n', dlg)

    def test_dialogs_with_their_own_rule_keep_it(self):
        # fix round 1 (F2): every dialog that keeps in view what matters now (_keepInView: its error row, else the
        # field) declares it on its Flickable, else the follower overrides it after its timer
        names = sorted(n for n in os.listdir(M3) if n.endswith('.qml') and 'function _keepInView(' in _read(M3, n))
        self.assertEqual(['OtpDialog.qml', 'PasswordDialog.qml', 'ReceiveRequestDialog.qml'], names)
        for name in names:
            dlg = _read(M3, name)
            start = dlg.index('contentItem: Flickable {')
            flick = dlg[start:dlg.index('ColumnLayout {', start)]
            self.assertIn('\n        readonly property bool scrollsToFocusItself: true\n', flick, name)

    def test_a_picked_node_ends_the_typing(self):
        # fix round 1 (reviewer A's observation): a list item takes no focus, so the search kept it after a pick and
        # the keyboard stayed over the note and the button bar; the pick hands the focus to the dialog and hides it
        # track channel-window (BR-50, brief item 9 / fork 15): the tap and Enter share one pick function
        dlg = _read('electrum', 'gui', 'qml', 'components_m3', 'OpenChannelDialog.qml')
        delegate = dlg[dlg.index('model: channelopener.searchResults'):]
        end = delegate.index('\n                            }\n')
        delegate = delegate[delegate.index('delegate: M3ListItem {'):end]
        clicked = delegate[delegate.index('onClicked:'):]
        lines = [x.strip() for x in clicked.split('\n') if x.strip() and not x.strip().startswith('//')]
        self.assertEqual(['onClicked: root._pickSearchResult(index)'], lines)
        pick = dlg[dlg.index('    function _pickSearchResult(i) {\n'):]
        pick = pick[:pick.index('\n    }\n') + len('\n    }\n')]
        lines = [x.strip() for x in pick.split('\n') if x.strip() and not x.strip().startswith('//')]
        self.assertEqual(['function _pickSearchResult(i) {', 'channelopener.chooseSearchResult(i)',
                          'root.contentItem.forceActiveFocus(Qt.MouseFocusReason)', 'Qt.inputMethod.hide()', '}'],
                         lines)

    def test_password_dialog_keeps_its_own_rule(self):
        dlg = _read('electrum', 'gui', 'qml', 'components_m3', 'PasswordDialog.qml')
        flick = dlg[dlg.index('contentItem: Flickable {'):dlg.index('ColumnLayout {', dlg.index('contentItem: Flickable {'))]
        self.assertIn('readonly property bool scrollsToFocusItself: true\n', flick)
