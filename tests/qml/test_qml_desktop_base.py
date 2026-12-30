"""Platurum on a computer, what everything else of it stands on: the two words of the theme (`m3.desktop`, `m3.wide`), the
Enter key and the frame of the focus on buttons and cards, «No» in focus of a question, one way back (`app.goBack()`).

- TestTheOption: the real main() of run_electrum up to the options it builds (the harness of test_android_start_gossip):
  only the app with the Material 3 window on a computer gets the option.
- TestTheProgram: the real program in a process of its own (the harness of test_desktop_start): the window knows.
- TestTheWindow: the REAL app in a process of its own - the real Daemon, ElectrumGui, main.qml over a real regtest wallet
  (offscreen Qt, no network) -, with the option, without it, and without it where isAndroid() is true (its answer is a
  stand-in). The controls stand on a page pushed on the app's own stack, the keys are Qt's own events; a held key is a
  press, its repeats marked as such, and a release, as X11 and Wayland send it. The colours of a frame are read from the
  picture of the window.
- TestTheEndOnAPhone: the same app, isAndroid() true, through the real main() to its end; TestTheNameOnAPhone: a real
  QGuiApplication made with name_the_program(). What a computer has besides in either is not done on a phone.
Not measured here: a real keyboard on X11 and Wayland, a platform theme that presses buttons with Enter by itself.
Expected values: written by hand.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests import test_android_start_gossip as android
from tests import test_desktop_start as program

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_DRIVER = r'''
import importlib.machinery, importlib.util, json, os, signal, sys, time, traceback
root, folder, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
sys.path.insert(0, root)
sys.argv = ['run_electrum']
loader = importlib.machinery.SourceFileLoader('platurum_run_electrum_under_test', os.path.join(root, 'run_electrum'))
run_electrum = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(run_electrum)
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QEventLoop, QPoint, QRectF, Qt, QTimer
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtQml import QQmlExpression
from PyQt6.QtTest import QTest
from electrum import constants, platform, util
from electrum.daemon import Daemon
from electrum.plugin import Plugins
from electrum.simple_config import SimpleConfig
from electrum.wallet import restore_wallet_from_text
from electrum.gui.qml import ElectrumGui, qeapp

constants.BitcoinRegtest.set_as_network()
config = run_electrum.read_config({
    'verbosity': '', 'cmd': 'gui', SimpleConfig.GUI_NAME.key(): 'qml', 'electrum_path': folder, 'regtest': True,
    **args['options']})
config.TERMS_OF_USE_ACCEPTED = 10 ** 6
config.NETWORK_AUTO_CONNECT = True
config.GUI_QML_M3_THEME = 'light'
util.create_and_start_event_loop()
path = os.path.join(config.path, 'wallets', 'wallet_1')
os.makedirs(os.path.dirname(path), exist_ok=True)
restore_wallet_from_text('bitter grass shiver impose acquire brush forget axis eager alone wine silver', path=path,
                         config=config, gap_limit=2)['wallet'].save_db()
config.CURRENT_WALLET = path
daemon = Daemon(config, listen_jsonrpc=False, start_network=False)
daemon.start_network = lambda: None
gui = ElectrumGui(config=config, daemon=daemon, plugins=Plugins(config, 'qml'))
app = gui.app
window = app.engine.rootObjects()[0]
crashes = []
app.appController.showException.connect(lambda data: crashes.append(str(data)[:1500]))
RETURN, ENTER, SPACE, TAB = Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Tab
NONE, CTRL, SHIFT, KEYPAD = (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier,
                             Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.KeypadModifier)


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if until():
            return True
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.003)
    return until()


def js(code):
    e = QQmlExpression(app.engine.contextForObject(window), window, code)
    value, _undefined = e.evaluate()
    if e.hasError():
        raise Exception(code + ': ' + e.error().toString())
    return value.toVariant() if hasattr(value, 'toVariant') else value


def js_of(item, code):
    e = QQmlExpression(app.engine.contextForObject(item), item, code)
    return e.evaluate()[0]


def items(item):
    yield item
    for child in item.childItems():
        yield from items(child)


def page():
    return window.property('stack').property('currentItem')


def still():
    assert pump(20, lambda: not js('app.stack.busy'))


def send(type_, key, modifiers=NONE, repeat=False):
    text = {RETURN: '\r', ENTER: '\r', SPACE: ' '}.get(key, '')
    QCoreApplication.sendEvent(window, QKeyEvent(type_, key, modifiers, text, repeat))


def press(key, modifiers=NONE, *, repeats=0):
    if key == TAB and modifiers == SHIFT:
        key = Qt.Key.Key_Backtab
    send(QEvent.Type.KeyPress, key, modifiers)
    for _ in range(repeats):
        send(QEvent.Type.KeyRelease, key, modifiers, True)
        send(QEvent.Type.KeyPress, key, modifiers, True)
    send(QEvent.Type.KeyRelease, key, modifiers)


def close_dialogs():
    js('(function() { app.activeDialogs.slice().forEach(function(d) { d.close() }) })()')
    assert pump(5, lambda: js('app.activeDialogs.length') == 0)
    pump(0.5)


def owner(frame):
    """the control the frame belongs to"""
    while frame.objectName() in ('', 'focusFrame'):
        frame = frame.parentItem()
    return frame


def in_focus():
    item = window.activeFocusItem()
    if item.property('tooltip') == 'Back':
        return 'the arrow of the top bar'
    if item.objectName() == 'focusFrame':   # a card's frame has the card's focus
        item = owner(item)
    return item.objectName() or item.property('text') or item.metaObject().className().split('_QML')[0]


def by_name(name):
    found = [i for i in items(page()) if i.objectName() == name]
    assert len(found) == 1, (name, found)
    return found[0]


def focus(name, reason=Qt.FocusReason.TabFocusReason):
    item = by_name(name)
    if name == 'card':
        item = [i for i in items(item) if i.objectName() == 'focusFrame'][0]
    item.forceActiveFocus(reason)
    assert in_focus() == name, in_focus()


def framed():
    """the controls of the page that show the frame"""
    return [owner(i).objectName() for i in items(page())
            if i.objectName() == 'focusFrame' and i.isVisible() and js_of(i, 'border.width') == 2]


SCENE = """
import QtQuick
import QtQuick.Controls
import "components_m3/controls"
Component {
    M3Page {
        id: scene
        property var log: []
        property var asked: null
        function note(what) { log = log.concat([what]) }
        function ask(yesno) {
            asked = app.messageDialog.createObject(app, { title: 'Pay?', text: 'All of it', yesno: yesno })
            asked.accepted.connect(function() { scene.note('accepted') })
            asked.rejected.connect(function() { scene.note('rejected') })
            asked.open()
        }
        Column {
            x: 20; y: 20
            spacing: 20
            Item {   // what the button in it leaves of the Enter key
                width: 200; height: 48
                Keys.onReturnPressed: scene.note('Return went on')
                Keys.onEnterPressed: scene.note('Enter went on')
                M3Button { objectName: 'filled'; text: 'Filled'; onClicked: scene.note(objectName) }
            }
            M3Button { objectName: 'big'; text: 'Big'; variant: 'tonal'; size: 56; onClicked: scene.note(objectName) }
            M3IconButton { objectName: 'icon'; iconName: 'close'; onClicked: scene.note(objectName) }
            M3Card {
                objectName: 'card'
                width: 200
                clickable: true
                onClicked: scene.note(objectName)
                Column {
                    TextInput { objectName: 'inner'; width: 100; height: 20; activeFocusOnTab: true }
                }
            }
            M3Card {
                objectName: 'plain card'
                width: 200
                onClicked: scene.note(objectName)
                M3Text { text: 'nothing to press' }
            }
            M3Button { objectName: 'asks'; text: 'Pay...'; onClicked: scene.ask(true) }
            M3Button { objectName: 'off'; text: 'Off'; enabled: false; onClicked: scene.note(objectName) }
        }
    }
}
"""
NAMES = ['filled', 'big', 'icon', 'card']


def beside_the_app():
    """the address of a file next to components_m3, for the imports of a scene"""
    return js('String(Qt.resolvedUrl(".."))').rstrip('/') + '/scene.qml'


def open_scene():
    js('app.stack.push(Qt.createQmlObject(%s, app, %s))' % (json.dumps(SCENE), json.dumps(beside_the_app())))
    still()
    pump(0.2)


def log():
    """what was pressed since the last look"""
    value = page().property('log')
    value = value.toVariant() if hasattr(value, 'toVariant') else value
    page().setProperty('log', [])
    return value


def flags():
    return js('[AppController.desktop, m3.desktop, m3.wide]')


def widths():
    out = {}
    for scale, sizes in ((100, (480, 839, 840, 1000)), (150, (1259, 1260))):
        js('Config.m3TextScale = %d' % scale)
        for width in sizes:
            window.setProperty('width', width)
            window.setProperty('height', 700)
            pump(0.05)
            r = js('app.pane')
            out['%d %d' % (scale, width)] = [*flags(), [r.x(), r.y(), r.width(), r.height()]]
    js('Config.m3TextScale = 100')
    window.setProperty('width', 480)
    window.setProperty('height', 800)
    pump(0.2)
    return out


def column(item, rows):
    """the colours of the window's picture in the middle of the item's top edge, from `rows[0]` to `rows[1]` below it"""
    pump(0.3)
    picture = window.grabWindow()
    at = item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))
    x = round(at.x() + at.width() / 2)
    return [picture.pixelColor(x, round(at.y()) + dy).name() for dy in range(*rows)]


def keys():
    open_scene()
    out = {'enter': {}, 'keypad': {}, 'space': {}, 'held': {}, 'modifiers': {}, 'framed': {}, 'tab': []}
    for name in NAMES if args['options'] else NAMES[:3]:
        focus(name)
        pump(0.05)
        out['framed'][name] = framed()
        for what, press_it in (('enter', lambda: press(RETURN)), ('keypad', lambda: press(ENTER, KEYPAD)),
                               ('space', lambda: press(SPACE)), ('held', lambda: press(RETURN, repeats=5)),
                               ('modifiers', lambda: (press(RETURN, CTRL), press(RETURN, SHIFT)))):
            press_it()
            out[what][name] = log()
    # a key held on the card
    if args['options']:
        press(SPACE, repeats=5)
        out['card, space held'] = log()
    focus('filled')
    order = [in_focus()]
    while len(order) < 9:
        press(TAB)
        order.append(in_focus())
        if order[-1] == order[0]:
            break
    out['tab'] = order
    focus('asks')
    out['tab back'] = [press(TAB, SHIFT) or in_focus() for _ in range(5)]
    focus('inner')   # Enter in a field of a card is the field's
    press(RETURN)
    out['in the field'] = [log(), framed()]
    focus('filled', Qt.FocusReason.MouseFocusReason)
    out['mouse'] = framed()
    # the pictures: what stands above and at the top edge of each control
    out['pixels'] = {}
    for name, rows in () if not args['options'] else (('filled', (-2, 6)), ('big', (-6, 2)), ('icon', (0, 6)), ('card', (-2, 4))):
        focus('inner')   # (a control that has the focus already keeps the reason of it)
        focus(name)
        out['pixels'][name] = column(by_name(name), rows)
    return out


def log_questions():
    """the two questions about the log have buttons of their own"""
    out = {}
    for name in ('ShareLogDialog', 'FullLogConsentDialog'):
        dialog = js('Qt.createComponent(Qt.resolvedUrl("%s.qml")).createObject(app)' % name)
        answers = []
        dialog.accepted.connect(lambda: answers.append('accepted'))
        dialog.rejected.connect(lambda: answers.append('rejected'))
        dialog.open()
        assert pump(5, lambda: dialog.property('opened'))
        pump(1.2)   # (the consent of the second is armed a second after it opened)
        out[name] = [in_focus()]
        press(RETURN)
        pump(1, lambda: not dialog.property('visible'))
        out[name].append(answers)
        dialog.close()
        pump(1, lambda: not dialog.property('visible'))
    return out


def question():
    out = {}
    open_scene()
    dialogs = lambda: js('app.activeDialogs.length')
    # Enter held on the button that asks: its repeats meet the question
    focus('asks')
    send(QEvent.Type.KeyPress, RETURN)
    out['at once'] = in_focus()   # no event was handled since the question was opened
    send(QEvent.Type.KeyPress, RETURN, NONE, True)
    pump(5, lambda: page().property('asked') is not None and page().property('asked').property('opened'))
    for _ in range(3):
        send(QEvent.Type.KeyPress, RETURN, NONE, True)
    send(QEvent.Type.KeyRelease, RETURN)
    pump(0.3)
    out['held'] = [in_focus(), log(), dialogs()]
    # a new press answers with «No»
    press(RETURN)
    pump(1, lambda: dialogs() == 0)
    out['enter'] = [log(), dialogs()]
    close_dialogs()
    log()
    out['back on the page'] = [in_focus(), framed()]
    # «Yes»: by Tab, then Enter
    js('app.stack.currentItem.ask(true)')
    pump(5, lambda: page().property('asked').property('opened'))
    for _ in range(4):
        press(TAB)
        if in_focus() == 'Yes':
            break
    out['tab'] = in_focus()
    press(RETURN)
    pump(1, lambda: dialogs() == 0)
    out['yes'] = [log(), dialogs()]
    close_dialogs()
    log()
    # a message with «Ok» alone is no question: it is not answered by a stray Enter
    js('app.stack.currentItem.ask(false)')
    pump(5, lambda: page().property('asked').property('opened'))
    press(RETURN)
    pump(0.5)
    out['message'] = [log(), dialogs()]
    return out


def question_on_a_phone():
    open_scene()
    focus('asks')
    js('app.stack.currentItem.ask(true)')
    pump(5, lambda: page().property('asked').property('opened'))
    before = in_focus()
    press(RETURN)
    pump(0.5)
    out = [before, log(), js('app.activeDialogs.length')]
    close_dialogs()
    return out


def contract():
    """the values before anybody writes them, and the one way of the X"""
    make = lambda text: js('Qt.createQmlObject(%s, app, %s)' % (
        json.dumps('import QtQuick\nimport QtQuick.Controls\nimport "components_m3/controls"\n' + text),
        json.dumps(beside_the_app())))
    window.made = [make('M3Page { visible: false }'), make('M3FullScreenDialog { title: "x" }'), make('M3Dialog { }'),
                   make('M3FullScreenDialog { id: d; title: "y"; property int asked: 0; function askClose() { asked++ } }')]
    a_page, form, dialog, asks = window.made
    out = {'page': [a_page.property(p) for p in ('listBody', 'holdsInput', 'stays', 'atRest')],
           'form': [form.property(p) for p in ('holdsInput', 'place')],
           'dialog': [dialog.property(p) for p in ('holdsInput', 'safeButton')]}
    for name, d in (('x', form), ('x of its own', asks)):
        rejected = []
        d.rejected.connect(lambda: rejected.append(1))
        d.open()
        pump(5, lambda: d.property('opened'))
        x = [i for i in items(d.property('header')) if i.property('tooltip') == 'Close'][0]
        at = x.mapRectToScene(QRectF(0, 0, x.width(), x.height())).center()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, NONE, QPoint(round(at.x()), round(at.y())))
        pump(1, lambda: not d.property('visible'))
        out[name] = [len(rejected), bool(d.property('visible')), d.property('asked')]
        d.close()
        pump(1, lambda: not d.property('visible'))
    return out


def back(how):
    """the same steps by goBack() and by the close request of the window"""
    def step():
        closed = window.close() if how == 'close' else js('app.goBack()')
        still()
        pump(0.6)
        titles = js('app.activeDialogs.map(function(d) { return String(d.title) })')
        root_ = js('app.stack.get(0)')
        return [closed if how == 'close' else None, js('app.stack.depth'), root_.property('currentTab'), titles]
    out = []
    js('app.stack.get(0).currentTab = 2')
    js('app.pushPage(app.routes.about)')
    still()
    window.locked = js("app.messageDialog.createObject(app, { title: 'locked', allowClose: false })")
    window.locked.open()
    pump(0.6)
    window.free = js("app.messageDialog.createObject(app, { title: 'free' })")
    window.free.open()
    pump(0.6)
    out.append(step())   # the window on top closes
    out.append(step())   # the next one does not let itself be closed
    close_dialogs()
    out.append(step())   # the page
    out.append(step())   # another tab -> the first one
    out.append(step())   # the question
    out.append(step())   # and back from the question
    out.append(step())   # the question again, answered with «Yes»
    js('app.activeDialogs.length > 0 && app.activeDialogs[0].doAccept()')
    pump(1, lambda: not window.isVisible())
    out.append([app.appController.wantClose, window.isVisible()])
    return out


def end_on_a_phone():
    """main() to its end: the app is asked to quit from outside, then the person says «Yes». The last part of a run"""
    out = {}
    signals = [signal.SIGTERM, signal.SIGHUP]
    for signum in signals:   # (nohup hands an ignored SIGHUP down)
        signal.signal(signum, signal.SIG_DFL)

    def in_the_main_loop():
        out['signals'] = {s.name: 'default' if signal.getsignal(s) == signal.SIG_DFL else 'replaced' for s in signals}
        QCoreApplication.quit()
        pump(5, lambda: js('app.activeDialogs.length > 0 && app.activeDialogs[0].opened'))
        out['asked to quit'] = {'questions': js('app.activeDialogs.map(function(d) { return String(d.title) })'),
                                'wantClose': app.appController.wantClose, 'visible': window.isVisible()}
        js('app.activeDialogs.length > 0 && app.activeDialogs[0].doAccept()')
    QTimer.singleShot(0, in_the_main_loop)
    guard = QTimer()
    guard.setSingleShot(True)
    guard.timeout.connect(lambda: app.exit(3))
    guard.start(60000)
    gui.main()
    assert guard.isActive(), 'the main loop did not end by itself'
    out['window after the main loop'] = 'deleted' if sip.isdeleted(window) else 'there'
    return out


def run():
    pump(60, lambda: page() is not None and js('app.stack.get(0).m3WalletRoot === true') and not js('app.stack.busy'))
    pump(1)
    close_dialogs()
    window.requestActivate()
    assert pump(5, window.isActive)
    if args.get('android'):
        platform.is_android = lambda: True
        qeapp.systemSdkVersion = 35
    out = {'android': js('AppController.isAndroid()')}
    stopped = ''
    for what in args['what']:
        part = {'widths': widths, 'keys': keys, 'question': question,
                     'question_on_a_phone': question_on_a_phone, 'log_questions': log_questions, 'contract': contract,
                     'back': lambda: back('goBack'), 'close': lambda: back('close'),
                     'end_on_a_phone': end_on_a_phone}[what]
        try:
            out[what] = part()
        except Exception:   # the other parts still say what they see
            stopped += what + ': ' + traceback.format_exc()
        if what not in ('back', 'close', 'end_on_a_phone'):
            close_dialogs()
            js('app.stack.pop(null, 0)')
            still()
    return dict(out, stopped=stopped) if stopped else out


try:
    result = run()
except Exception:
    result = {'stopped': traceback.format_exc()}
print('JSON ' + json.dumps({'result': result, 'crashes': crashes}), flush=True)
os._exit(0)
'''


def play(*what, desktop, **more):
    folder = tempfile.mkdtemp()
    args = dict(what=what, options={'desktop': True} if desktop else {}, **more)
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', LANGUAGE='en', LANG='C.UTF-8', HOME=folder)
    try:
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, folder, json.dumps(args)], cwd=ROOT,
                              capture_output=True, text=True, timeout=300, env=env)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'the app failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'stopped' in out['result'] or out['crashes']:
        raise AssertionError(json.dumps(out, indent=1)[:4000].replace('\\n', '\n') + proc.stderr[-4000:])
    return out['result']


ONCE = {'filled': ['filled'], 'big': ['big'], 'icon': ['icon'], 'card': ['card']}
NEVER = {'filled': [], 'big': [], 'icon': [], 'card': []}


class TestTheOption(android.TestDesktop):

    test_the_app_uses_the_map_and_the_others_read_the_file = None   # (runs where it is written)

    def test_only_the_app_on_a_computer_has_it(self):
        for argv, expected in ((['gui'], True), ([], True), (['gui', '-g', 'text'], None), (['daemon'], None),
                               (['getconfig', 'use_gossip'], None)):
            with self.subTest(argv=argv):
                self.assertIs(expected, self.options_of(['run_electrum', *argv]).get('desktop'))


class TestTheOptionOnAndroid(android.TestAndroidStart):

    test_every_android_process_uses_the_map = None   # (runs where it is written)

    def test_android_has_none(self):
        options, _config, stopped = self.start(None)
        self.assertEqual(('gui', 'language'), (options['cmd'], stopped))   # the branch of the app ran
        self.assertNotIn('desktop', options)


class TestTheProgram(program._Desktop):

    PROBE = program._Desktop.PROBE.replace(
        '    pending: pendingIntent,', '    pending: pendingIntent, flags: [AppController.desktop, m3.desktop, m3.wide, width],')

    def test_the_window_knows(self):
        self.make_wallet()
        process, _said = self.open_wallet()
        self.assertEqual([True, True, False, 480], self.state(process)['flags'])


class TestTheWindow(unittest.TestCase):

    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.computer = play('widths', 'contract', 'keys', 'question', 'log_questions', 'back', desktop=True)
        cls.phone = play('widths', 'contract', 'keys', 'question_on_a_phone', 'close', desktop=False)

    def test_the_two_words(self):
        pane = {width: [0, 0, width, 700] for width in (480, 839, 840, 1000, 1259, 1260)}
        # (a wide window: beside the navigation, 80, and the section)
        self.assertEqual({'100 480': [True, True, False, pane[480]], '100 839': [True, True, False, pane[839]],
                          '100 840': [True, True, True, [440, 0, 400, 700]],
                          '100 1000': [True, True, True, [485, 0, 515, 700]],
                          '150 1259': [True, True, False, pane[1259]],
                          '150 1260': [True, True, True, [599, 0, 661, 700]]},
                         self.computer['widths'])
        # the real ElectrumGui without the option, on the computer that runs this cell
        self.assertIs(False, self.phone['android'])
        self.assertEqual({'100 480': [False, False, False, pane[480]], '100 839': [False, False, False, pane[839]],
                          '100 840': [False, False, False, pane[840]], '100 1000': [False, False, False, pane[1000]],
                          '150 1259': [False, False, False, pane[1259]], '150 1260': [False, False, False, pane[1260]]},
                         self.phone['widths'])

    def test_a_wide_android_is_a_phone(self):
        seen = play('widths', desktop=False, android=True)
        self.assertIs(True, seen['android'])
        self.assertEqual([False, False, False, [0, 0, 1000, 700]], seen['widths']['100 1000'])

    def test_a_config_file_does_not_make_a_computer(self):
        config = program.RUN_ELECTRUM_MODULE.SimpleConfig(
            {'electrum_path': tempfile.gettempdir()}, read_user_config_function=lambda _path: {'desktop': True})
        self.assertIs(True, config.get('desktop'))   # the file has the word
        from electrum.gui.qml.qeapp import QEAppController
        controller = mock.Mock(config=config)
        self.assertIs(False, QEAppController.desktop.fget(controller))

    def test_before_anybody_writes(self):
        for seen in (self.computer['contract'], self.phone['contract']):
            self.assertEqual([None, False, False, False], seen['page'])
            self.assertEqual([False, ''], seen['form'])
            self.assertEqual([False, None], seen['dialog'])
            self.assertEqual([1, False, None], seen['x'])            # the X rejects, as ever
            self.assertEqual([0, True, 1], seen['x of its own'])     # and asks askClose() first

    def test_keys_on_a_computer(self):
        seen = self.computer['keys']
        self.assertEqual(ONCE, seen['enter'])
        self.assertEqual(ONCE, seen['keypad'])
        self.assertEqual(ONCE, seen['space'])
        self.assertEqual(ONCE, seen['held'])
        self.assertEqual(NEVER, seen['modifiers'])
        self.assertEqual(['card'], seen['card, space held'])
        self.assertEqual(['filled', 'big', 'icon', 'card', 'inner', 'asks', 'the arrow of the top bar', 'filled'],
                         seen['tab'])
        self.assertEqual(['inner', 'card', 'icon', 'big', 'filled'], seen['tab back'])
        self.assertEqual([[], []], seen['in the field'])

    def test_the_frame_on_a_computer(self):
        seen = self.computer['keys']
        self.assertEqual(ONCE, seen['framed'])
        self.assertEqual([], seen['mouse'])
        page, frame = '#f8f9ff', '#36618e'
        # the container of the button of 40 begins 4 below its top edge, that of 56 at its edge; the frame is 2 wide, 2 away
        self.assertEqual([page, page, frame, frame, page, page, frame, frame], seen['pixels']['filled'])
        self.assertEqual([page, page, frame, frame, page, page, '#d7e3f7', '#d7e3f7'], seen['pixels']['big'])
        # a circle: the rows at its two edges are smoothed; the row between them, and those next to them
        self.assertEqual([page, frame, page], seen['pixels']['icon'][1::2])
        self.assertEqual([page, page, frame, frame, '#f2f3fa', '#f2f3fa'], seen['pixels']['card'])

    def test_keys_and_frame_on_a_phone(self):
        seen = self.phone['keys']
        never = {'filled': [], 'big': [], 'icon': []}
        # Enter is nothing to a button, and goes on to what is around it
        self.assertEqual(dict(never, filled=['Return went on']), seen['enter'])
        self.assertEqual(dict(never, filled=['Enter went on']), seen['keypad'])
        self.assertEqual({'filled': ['filled'], 'big': ['big'], 'icon': ['icon']}, seen['space'])
        self.assertEqual(dict(never, filled=6 * ['Return went on']), seen['held'])
        self.assertEqual(never, seen['framed'])
        self.assertEqual(['filled', 'big', 'icon', 'inner', 'asks', 'the arrow of the top bar', 'filled'],
                         seen['tab'])

    def test_a_question_on_a_computer(self):
        seen = self.computer['question']
        self.assertEqual('No', seen['at once'])
        self.assertEqual(['No', [], 1], seen['held'])
        self.assertEqual([['rejected'], 0], seen['enter'])
        self.assertEqual(['asks', ['asks']], seen['back on the page'])
        self.assertEqual('Yes', seen['tab'])
        self.assertEqual([['accepted'], 0], seen['yes'])
        self.assertEqual([[], 1], seen['message'])

    def test_the_questions_about_the_log_on_a_computer(self):
        self.assertEqual({'ShareLogDialog': ['shareLogNo', ['rejected']],
                          'FullLogConsentDialog': ['fullLogConsentCancel', ['rejected']]},
                         self.computer['log_questions'])

    def test_a_question_on_a_phone(self):
        # as before: the dialog itself has the focus, none of its buttons, and Enter answers nothing
        self.assertEqual(['MessageDialog', [], 1], self.phone['question_on_a_phone'])

    def test_one_step_back(self):
        """goBack() (seen on the computer) and the close request of the window (seen on the phone) do the same"""
        steps = [[2, 2, ['locked']], [2, 2, ['locked']], [1, 2, []], [1, 0, []], [1, 0, ['Close Platurum?']], [1, 0, []],
                 [1, 0, ['Close Platurum?']]]
        self.assertEqual([[None, *s] for s in steps] + [[True, False]], self.computer['back'])
        self.assertEqual([[False, *s] for s in steps] + [[True, False]], self.phone['close'])


class TestTheEndOnAPhone(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        seen = play('end_on_a_phone', desktop=False, android=True)
        assert seen['android'] is True, seen
        cls.seen = seen['end_on_a_phone']

    def test_the_signals_are_left_alone(self):
        self.assertEqual({'SIGTERM': 'default', 'SIGHUP': 'default'}, self.seen['signals'])

    def test_a_request_to_quit_asks_the_person(self):
        """as the back button does; on a computer it ends the program without a question"""
        self.assertEqual({'questions': ['Close Platurum?'], 'wantClose': False, 'visible': True},
                         self.seen['asked to quit'])

    def test_the_window_outlives_the_main_loop(self):
        """it is on the screen until the daemon has saved the wallets (leave_android_screen, BR-106)"""
        self.assertEqual('there', self.seen['window after the main loop'])


_NAMES = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
sys.argv = ['main.py', 'more']
from electrum import platform
from electrum.gui import qml
platform.is_android = lambda: True
app = qml.QGuiApplication(qml.name_the_program())
print('JSON ' + json.dumps([app.applicationName(), app.applicationDisplayName(), app.arguments()]))
'''


class TestTheNameOnAPhone(unittest.TestCase):

    def test_qt_names_the_app_as_ever(self):
        """by its script: nobody tells Qt another name"""
        proc = subprocess.run([sys.executable, '-c', _NAMES, ROOT], cwd=ROOT, capture_output=True, text=True, timeout=120,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen'))
        self.assertEqual(['JSON ["main.py", "main.py", ["main.py", "more"]]'],
                         [x for x in proc.stdout.splitlines() if x.startswith('JSON ')], proc.stderr[-4000:])


if __name__ == '__main__':
    unittest.main()
