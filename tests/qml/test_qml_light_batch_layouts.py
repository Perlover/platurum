"""Platurum, track light-batch: the last layouts of milestone 3 at a large text size on a 360 dp phone (BR-68, BR-61).

The scenes run the REAL pages and controls of components_m3 (offscreen Qt in a subprocess, the Material style and the
application font Roboto as on the phone, the fixed font PT Mono) with the Russian texts of the app given by a
translator that knows a few strings — the Russian literals below, written by hand from the fork's catalog — at the
effective text scale x1 (100 % with the phone at 1.0), x2 (200 % x 1.0), x2.6 (200 % x 1.3) and x4 (200 % x 2.0).

- TestSendPage (BR-68 1): the Send page in a 360 x 740 window: the «Получатель» field and the «Вставить» /
  «Сканировать» buttons inside the content column (16 .. 344: the screen margin of a phone is 16); at x1 both buttons on
  one line as before (the same y), at x2 and x2.6 «Сканировать» on the next line when the two do not fit one.
- TestInvoiceAddress (BR-68 2, linter): the pay page's Address row shows the whole address above 100 % (a segwit and a
  taproot regtest address, x2 / x2.6 / x4), three lines at 100 % as before.
- TestNodeFieldHint (BR-68 3, linter): the Open channel node field holds its whole Russian hint; at 100 % its height as
  before.
- TestQuestionDialog (BR-68 3): the real MessageDialog with a long text that scrolls shows whole lines only and keeps
  its scroll indicator (also after Qt hides it when the text stops moving); a short text is laid out as before.
- TestQuestionDialogKeyboardOpen (BR-68 3, fix round 1 F1): the same dialog while the keyboard is open never grows past
  the free zone above it: «Да» / «Нет» stay above the keyboard even where not one line of the text fits.
- TestOpenChannelNote (BR-61, linter): the pinned note never leaves the scrolled part less than half of the column; at
  100 % the base's geometry.
- TestOpenChannelContentWidth (BR-61, linter): at x2 / x2.6 / x4 in Russian nothing of the window's content runs past
  its column.

Linters (they read product sources as text to build their scenes, see each class): TestInvoiceAddress,
TestNodeFieldHint, TestOpenChannelNote, TestOpenChannelContentWidth.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# (context, source) -> the Russian text (hand-written; the fork's catalog has the same)
RU = {
    ('SendDialog', 'Paste'): 'Вставить',
    ('SendPage', 'Scan'): 'Сканировать',
    ('SendDialog', 'Recipient'): 'Получатель',
    ('WalletMainView', 'Send'): 'Отправить',
    ('ServerConnectWizard', 'Next'): 'Далее',
    ('OpenChannelDialog', 'Paste or scan node uri/pubkey'): 'Вставьте или отсканируйте URI узла / открытый ключ',
    ('OpenChannelDialog', 'Open Channel...'): 'Открыть канал...',
    ('InvoiceDialog', 'Address'): 'Адрес',
    ('MessageDialog', 'Question'): 'Вопрос',
    ('MessageDialog', 'Yes'): 'Да',
    ('MessageDialog', 'No'): 'Нет',
    ('OpenChannelDialog', 'Connect'): 'Подключиться',
    ('OpenChannelDialog', 'Suggest a node'): 'Предложить узел',
    ('OpenChannelDialog', 'Another node'): 'Другой узел',
    ('OpenChannelDialog', 'Allow this node to open a channel to me'): 'Разрешить этому узлу открыть канал со мной',
    ('OpenChannelDialog', 'Max'): 'Максимум',
    ('OpenChannelDialog', 'Search a node by name'): 'Поиск узла по имени',
    ('OpenChannelDialog', 'Node names are chosen by their owners and are not verified: check the node id.'):
        'Имена узлов выбирают их владельцы, и они не проверяются: сверяйте ID узла.',
}

_SCRIPT = r'''
import json, os, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QTranslator, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont, QFontDatabase
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtQuick import QQuickWindow

m3dir, scene, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
RU = {(c, s): t for c, s, t in args['ru']}


class Dummy(QObject):
    pass


class Translator(QTranslator):  # (the form of the app's ElectrumTranslator)
    def __init__(self, parent=None):
        super().__init__(parent)

    def translate(self, context, source_text, disambiguation, n):
        return RU.get((context, source_text), source_text)


class Config(QObject):
    m3TextScaleChanged = pyqtSignal()
    def __init__(self, scale):
        super().__init__()
        self._scale = scale
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self): return self._scale
    @pyqtProperty(str, constant=True)
    def baseUnit(self): return 'BTC'
    @pyqtProperty(bool, constant=True)
    def useGossip(self): return True
    @pyqtProperty(bool, constant=True)
    def useRecoverableChannels(self): return True
    @pyqtSlot(int, result=str)
    def formatSatsForEditing(self, v): return ''


class Wallet(QObject):
    @pyqtProperty(bool, constant=True)
    def lightningHasDeterministicNodeId(self): return True
    @pyqtProperty(bool, constant=True)
    def lightningHasRecoverableChannels(self): return True
    @pyqtProperty(str, constant=True)
    def seedType(self): return 'segwit'


class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._w = Wallet()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w


class Network(QObject):
    @pyqtProperty(bool, constant=True)
    def gossipMapLoading(self): return False
    @pyqtProperty(str, constant=True)
    def gossipMapNotice(self): return ''


class AppController(QObject):
    def __init__(self, scale):
        super().__init__()
        self._scale = scale
    @pyqtSlot(result=float)
    def systemFontScale(self): return self._scale
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(result=str)
    def clipboardToText(self): return ''


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
for f in ('PTMono-Regular.ttf', 'PTMono-Bold.ttf'):
    QFontDatabase.addApplicationFont(os.path.join(os.path.dirname(os.path.dirname(m3dir)), 'fonts', f))
tr = Translator()
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
engine = QQmlEngine()
ctx = engine.rootContext()
objs = [Config(args['setting']), AppController(args['phone']), Daemon(), Network()]
for name, o in zip(('Config', 'AppController', 'Daemon', 'Network'), objs):
    ctx.setContextProperty(name, o)
ctx.setContextProperty('FixedFont', 'PT Mono')
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
# installed after the compile (as test_qml_i18n_plural): the QML type loader's thread calls the translator, and a Python
# translator called from there while setData() holds the interpreter would deadlock
app.installTranslator(tr)
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)
t0 = time.monotonic()
while time.monotonic() - t0 < 0.5:
    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
    time.sleep(0.005)
print('JSON ' + w.measure(), flush=True)
if not args.get('grab'):
    os._exit(0)  # (the teardown of a scene with a Python translator may abort; the result is already out)
'''

# the walker every scene includes: the visible items that show a text (text, placeholderText) in window coordinates
_MEASURE = r'''
    function _items(item, acc) {
        if (!item || item.visible === false)
            return acc
        var label = item.text !== undefined && ('' + item.text) !== '' ? '' + item.text
            : (item.placeholderText !== undefined && ('' + item.placeholderText) !== '' ? 'placeholder:' + item.placeholderText : '')
        if (label !== '' && item.width > 0) {
            var p = item.mapToItem(app.contentItem, 0, 0)
            acc.push({ label: label.slice(0, 60), x: p.x, y: p.y, w: item.width, h: item.height,
                       type: ('' + item).split('(')[0].split('_')[0] })
        }
        var kids = item.children
        for (var i = 0; i < kids.length; i++)
            _items(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _items(item.contentItem, acc)
        return acc
    }
'''


def run(scene, setting, phone):
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(scene.replace('%MEASURE%', _MEASURE))
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': setting, 'phone': phone, 'ru': [[c, s, t] for (c, s), t in RU.items()]}
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, f.name, json.dumps(args)],
                              capture_output=True, text=True, env=env, timeout=180)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


SCALES = {'x1': (100, 1.0), 'x2': (200, 1.0), 'x2.6': (200, 1.3)}
LARGE = {'x2': (200, 1.0), 'x2.6': (200, 1.3), 'x4': (200, 2.0)}


def _read(name):
    with open(os.path.join(M3, name), encoding='utf-8') as f:
        return f.read()


def _block(src, head):
    """the text of the block that starts with `head` up to its closing brace"""
    start = src.index(head)
    depth = 0
    for j in range(src.index('{', start), len(src)):
        if src[j] == '{':
            depth += 1
        elif src[j] == '}':
            depth -= 1
            if depth == 0:
                return src[start:j + 1]
    raise AssertionError(head + ' not found')


def find(items, label):
    got = [i for i in items if i['label'] == label[:60]]  # (the walker keeps 60 characters)
    if not got:
        raise AssertionError(f'{label!r} not shown: {[i["label"] for i in items]}')
    return got[0]


_SEND = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 740
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    SendPage { id: page; anchors.fill: parent; flow: null }
%MEASURE%
    function measure() { return JSON.stringify({ items: _items(page, []) }) }
}
'''


class TestSendPage(unittest.TestCase):

    def test_field_and_buttons_inside_the_column(self):
        for name, (setting, phone) in SCALES.items():
            with self.subTest(scale=name):
                items = run(_SEND, setting, phone)['items']
                field = find(items, 'placeholder:Получатель')
                paste = find(items, 'Вставить')
                scan = find(items, 'Сканировать')
                for it in (field, paste, scan):
                    self.assertGreaterEqual(it['x'], 15.5, it)
                    self.assertLessEqual(it['x'] + it['w'], 344.5, it)
                if name == 'x1':
                    self.assertEqual(scan['y'], paste['y'])  # one line, as before
                else:
                    self.assertGreater(scan['y'], paste['y'] + paste['h'] - 0.5)  # «Сканировать» on the next line


# ---------------------------------------------------------------------------------------------- BR-68 2: pay page
ADDRESS = 'bcrt1qrah5z3w9tntl0xny3fsjkv0p35pjcwynqe63z4'  # the emulator wallet's own regtest address (44 characters)
TAPROOT = 'bcrt1p5cyxnuxmeuwuvkwfem96lqzszd02n6xdcjrs20cac6yqjjwudpxqp3mvzv'  # 64 characters

_ADDRESS = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 2000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    QtObject { id: invoice; property string address: '%ADDRESS%' }
    Component { id: shareIcon; M3Icon { source: Qt.resolvedUrl('../../icons/m3/content_copy.png') } }
    Item {
        id: root
        x: 16
        width: 328
        %MAXLINES%
        function share(a, b) {}
        ColumnLayout {
            id: column
            width: parent.width
            %ROW%
        }
    }
%MEASURE%
    function measure() {
        var row = column.children[0]
        var sup = row.contentItem.children[1].children[1]
        return JSON.stringify({ text: sup.text, truncated: sup.truncated, lineCount: sup.lineCount,
                                maxLines: sup.maximumLineCount, rowHeight: row.height,
                                supBottom: sup.mapToItem(row, 0, sup.height).y })
    }
}
"""


def _address_scene(address):
    """linter: the address row and the page's _addressMaxLines are cut out of InvoicePage.qml as text"""
    src = _read('InvoicePage.qml')
    row = _block(src, "M3ListItem {\n                        visible: invoice.invoiceType == Invoice.OnchainInvoice")
    row = row.replace('invoice.invoiceType == Invoice.OnchainInvoice', 'true')
    maxlines = [x.strip() for x in src.split('\n') if 'property int _addressMaxLines' in x]
    return (_ADDRESS.replace('%ROW%', row).replace('%MAXLINES%', maxlines[0] if maxlines else '')
            .replace('%ADDRESS%', address))


class TestInvoiceAddress(unittest.TestCase):
    """linter (the scene is built from InvoicePage.qml read as text; the row is the real M3ListItem)"""

    def test_the_whole_address_at_a_large_text_size(self):
        for address in (ADDRESS, TAPROOT):
            for name, (setting, phone) in LARGE.items():
                with self.subTest(address=len(address), scale=name):
                    out = run(_address_scene(address), setting, phone)
                    self.assertEqual(out['text'], address)
                    self.assertEqual(out['truncated'], False, out)
                    self.assertLessEqual(out['supBottom'], out['rowHeight'], out)  # inside its row

    def test_three_lines_at_100(self):
        out = run(_address_scene(ADDRESS), 100, 1.0)
        self.assertEqual(out['maxLines'], 3)
        self.assertEqual(out['truncated'], False)


# ------------------------------------------------------------------------------- BR-68 3: the node field's hint
_NODE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 1200
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    QtObject { id: channelopener; property string connectStr: ''; function validateConnectString(s) { return false } }
    FontMetrics { id: independent; font.family: FixedFont; font.pixelSize: m3.textStyle('bodyLarge').size }
    Item {
        id: root
        ColumnLayout {
            id: content
            x: 16
            width: 328
            %ROW%
        }
        %FONTMETRICS%
    }
%MEASURE%
    function measure() {
        return JSON.stringify({ items: _items(content, []), fourLines: independent.lineSpacing * 4 + 2 * 16 })
    }
}
"""


def _node_scene():
    """linter: the node field's row and its FontMetrics are cut out of OpenChannelDialog.qml as text"""
    src = _read('OpenChannelDialog.qml')
    row = _block(src, '                RowLayout {\n                    Layout.fillWidth: true\n'
                      '                    visible: Config.useGossip\n                    spacing: m3.space4')
    assert 'id: nodeUri' in row
    fm = _block(src, '    FontMetrics {\n        id: nodeUriFontMetrics')
    return _NODE.replace('%ROW%', row).replace('%FONTMETRICS%', fm)


HINT = 'Вставьте или отсканируйте URI узла / открытый ключ'


class TestNodeFieldHint(unittest.TestCase):
    """linter (the scene is built from OpenChannelDialog.qml read as text; the field is the real M3TextArea)"""

    def test_the_hint_is_whole_inside_the_field(self):
        for name, (setting, phone) in dict(SCALES, x4=(200, 2.0)).items():
            with self.subTest(scale=name):
                out = run(_node_scene(), setting, phone)
                field = find(out['items'], 'placeholder:' + HINT)
                hint = find(out['items'], HINT)
                self.assertLessEqual(hint['y'] + hint['h'], field['y'] + field['h'] - 0.5, (hint, field))
                if name == 'x1':
                    # as before: the box's own implicit height 120 (M3TextArea), above four lines of its font
                    self.assertLess(out['fourLines'], 120)
                    self.assertEqual(field['h'], 120)


# --------------------------------------------------------------------- BR-68 3: the question before the window
LONG_QUESTION = ('Платурум использует статические резервные копии каналов. Если вы потеряете устройство, вы сможете '
                 'восстановить кошелёк из сида, но каналы будут закрыты принудительно, и средства вернутся на ваш '
                 'кошелёк после задержки. Резервная копия не хранит состояние канала: для возврата средств ваш '
                 'партнёр должен быть в сети и не потерять свои данные.\n\nВы хотите создать свой первый канал?')
SHORT_MESSAGE = 'Неверный идентификатор узла или строка подключения'

_QUESTION = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    MessageDialog { id: dialog; text: %TEXT%; yesno: true; Component.onCompleted: open() }
%MEASURE%
    function measure() {
        // (the contentItem is the scrolled box itself, or holds it)
        var ci = dialog.contentItem
        var flick = ci.contentHeight !== undefined ? ci : ci.children[0]
        var message = flick.contentItem.children[0]
        var ind = flick.ScrollIndicator.vertical
        var shown = ind ? ind.active : null
        // what Qt does when the text stops moving after a drag: it writes the indicator's `active` itself
        if (ind) ind.active = false
        return JSON.stringify({ flickHeight: flick.height, boxHeight: dialog.contentItem.height,
                                indicatorAfterStop: ind ? ind.active : null,
                                textHeight: message.implicitHeight, lineCount: message.lineCount,
                                interactive: flick.interactive,
                                indicator: shown, opened: dialog.opened,
                                items: _items(dialog.footer, []) })
    }
}
"""


class TestQuestionDialog(unittest.TestCase):
    """the real MessageDialog (yesno), with the long first-channel text, on an 800 dp high phone"""

    def test_scrolled_text_shows_whole_lines_and_its_indicator(self):
        for name, (setting, phone) in LARGE.items():
            with self.subTest(scale=name):
                out = run(_QUESTION.replace('%TEXT%', json.dumps(LONG_QUESTION, ensure_ascii=False)), setting, phone)
                self.assertTrue(out['opened'], out)
                self.assertEqual(out['interactive'], True)  # the state: the text is longer than its box
                # the pitch of the message's own lines (its laid-out height over its line count)
                lines = out['flickHeight'] / (out['textHeight'] / out['lineCount'])
                self.assertAlmostEqual(lines, round(lines), delta=0.02, msg=out)  # whole lines, none cut through
                self.assertLessEqual(out['flickHeight'], out['boxHeight'])
                self.assertEqual(out['indicator'], True)  # the scroll indicator shows while the text scrolls
                self.assertEqual(out['indicatorAfterStop'], True)  # and comes back after Qt hid it at a stop
                labels = [i['label'] for i in out['items']]
                self.assertIn('Да', labels)
                self.assertIn('Нет', labels)

    def test_a_text_that_fits_is_laid_out_as_before(self):
        out = run(_QUESTION.replace('%TEXT%', json.dumps(SHORT_MESSAGE, ensure_ascii=False)), 100, 1.0)
        self.assertEqual(out['interactive'], False)
        self.assertEqual(out['flickHeight'], out['textHeight'])
        self.assertEqual(out['indicator'], False)
        self.assertEqual(out['indicatorAfterStop'], False)


# the same dialog while the keyboard is open: the free zone is the part of the window above the keyboard
_QUESTION_KEYBOARD = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item {
        parent: app.contentItem; width: parent.width; height: %ZONE%; property string state: 'visible'
    }
    MessageDialog { id: dialog; text: %TEXT%; yesno: true; Component.onCompleted: open() }
%MEASURE%
    function measure() {
        var ci = dialog.contentItem
        var flick = ci.contentHeight !== undefined ? ci : ci.children[0]
        var message = flick.contentItem.children[0]
        return JSON.stringify({ opened: dialog.opened, dialogY: dialog.y, dialogHeight: dialog.height,
                                flickHeight: flick.height, textHeight: message.implicitHeight,
                                lineCount: message.lineCount, interactive: flick.interactive,
                                items: _items(dialog.footer, []) })
    }
}
"""


class TestQuestionDialogKeyboardOpen(unittest.TestCase):
    """the real MessageDialog (yesno) with the long first-channel text while the keyboard is open: the free zone above
    the keyboard is short, the dialog and its «Да» / «Нет» stay inside it at every large scale (x4 included, where not
    even one line of the text fits); where whole lines fit, whole lines"""

    def test_the_dialog_and_its_buttons_stay_above_the_keyboard(self):
        for zone in (360, 420):
            # the dialog's height limit with the keyboard open: the zone less a margin of space8 (8) + the status bar
            # (24 in the scene) above and below
            free = zone - 2 * (8 + 24)
            for name, (setting, phone) in LARGE.items():
                with self.subTest(zone=zone, scale=name):
                    out = run(_QUESTION_KEYBOARD.replace('%TEXT%', json.dumps(LONG_QUESTION, ensure_ascii=False))
                              .replace('%ZONE%', str(zone)), setting, phone)
                    self.assertTrue(out['opened'], out)
                    self.assertEqual(out['interactive'], True)  # the state: the text is longer than its box
                    self.assertLessEqual(out['dialogHeight'], free, out)
                    self.assertGreaterEqual(out['dialogY'], 0, out)
                    self.assertLessEqual(out['dialogY'] + out['dialogHeight'], zone, out)
                    buttons = [i for i in out['items'] if i['label'] in ('Да', 'Нет')]
                    self.assertEqual(sorted({i['label'] for i in buttons}), ['Да', 'Нет'])
                    for b in buttons:
                        self.assertGreaterEqual(b['y'], 0, b)
                        self.assertLessEqual(b['y'] + b['h'], zone, b)
                    if name == 'x4':
                        # not one line of the text fits under the x4 title and buttons: the free height, as the base
                        # gave it (379ef542a, the same scene: 296 / 356)
                        self.assertEqual(out['dialogHeight'], free)
                    else:
                        lines = out['flickHeight'] / (out['textHeight'] / out['lineCount'])
                        self.assertGreaterEqual(round(lines), 1, out)
                        self.assertAlmostEqual(lines, round(lines), delta=0.02, msg=out)  # whole lines


# --------------------------------------------------------------------------- BR-61: the pinned note of the window
NOTE = ('Канал открывается на обычные (ончейн) биткоины этого кошелька. Сейчас подтверждённых средств нет: '
        'пополните кошелёк и дождитесь хотя бы одного подтверждения, тогда кнопка «Открыть канал...» станет доступна.')

_NOTE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 600
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    property string note: %NOTE%
    QtObject { id: channelopener; property bool valid: false; property bool connecting: false }
    Item {
        id: root
        anchors.fill: parent
        property bool _searching: false
        ColumnLayout {
            id: dialogColumn
            anchors.fill: parent
            spacing: 0
            Flickable { id: flickable; Layout.fillWidth: true; Layout.fillHeight: true; clip: true; contentHeight: 1200 }
%NOTEBLOCK%
%BAR%
        }
    }
%MEASURE%
    function measure() {
        var box = dialogColumn.children[1], bar = dialogColumn.children[2]
        var ind = box.ScrollIndicator.vertical
        var shown = ind.active
        ind.active = false  // what Qt does when the note stops moving after a drag
        return JSON.stringify({ column: dialogColumn.height, flick: flickable.height, note: box.height,
                                scrolls: box.interactive, indicator: shown, indicatorAfterStop: ind.active,
                                noteY: box.y, bar: bar.height, barY: bar.y, visible: box.visible })
    }
}
"""


def _note_scene():
    """linter: the note box and the button bar are cut out of OpenChannelDialog.qml as text (under a stand-in scrolled
    content, in a column 600 high); the note text comes from the scene instead of the wallet"""
    src = _read('OpenChannelDialog.qml')
    box = _block(src, '        Flickable {\n            id: fundingNoteBox')
    box = box.replace("Daemon.currentWallet ? Daemon.currentWallet.channelFundingNote : ''", 'app.note')
    bar = _block(src, '        TxDialogButtonBar {')
    return (_NOTE.replace('%NOTE%', json.dumps(NOTE, ensure_ascii=False)).replace('%NOTEBLOCK%', box)
            .replace('%BAR%', bar))


class TestOpenChannelNote(unittest.TestCase):
    """linter (see _note_scene)"""

    def test_the_scrolled_part_keeps_half_the_window(self):
        for name, (setting, phone) in LARGE.items():
            with self.subTest(scale=name):
                out = run(_note_scene(), setting, phone)
                self.assertTrue(out['visible'])
                self.assertGreaterEqual(out['flick'], 300 - 0.5, out)  # half of the column (600)
                self.assertGreater(out['note'], 0, out)
                self.assertLessEqual(out['barY'] + out['bar'], 600.5, out)  # the bar on screen
                self.assertEqual(out['scrolls'], True)  # the state: this note is taller than its share
                self.assertEqual(out['indicator'], True)  # its scroll indicator shows
                self.assertEqual(out['indicatorAfterStop'], True)  # and comes back after Qt hid it at a stop

    def test_at_100_as_before(self):
        # recorded on the base (sha 379ef542a) with the same note (the base's note block, same column and bar)
        out = run(_note_scene(), 100, 1.0)
        self.assertEqual((out['flick'], out['note'], out['noteY'], out['bar'], out['barY']), (339, 157, 347, 88, 512))


# ----------------------------------------------------- BR-61: the window's content at x4 in Russian, nothing past it
_CONTENT_MEASURE = r'''
    function measure() {
        // every visible item of the content column whose right edge runs past the column (or left edge before it)
        var outside = []
        function edges(item) {
            for (var i = 0; i < item.children.length; i++) {
                var c = item.children[i]
                if (!c.visible || c.width <= 0)
                    continue
                var p = c.mapToItem(content, 0, 0)
                if (p.x < -0.5 || p.x + c.width > content.width + 0.5)
                    outside.push({ type: ('' + c).split('(')[0], x: p.x, w: c.width,
                                   text: c.text !== undefined ? ('' + c.text).slice(0, 40) : '' })
                edges(c)
            }
        }
        edges(content)
        return JSON.stringify({ contentWidth: content.width, outside: outside, items: _items(content, []) })
    }
}
'''


def _content_scene():
    """linter: the window's scrolled content column cut out of OpenChannelDialog.qml as text, in the scene of
    test_qml_open_channel_width (a search result picked: both suggestion buttons shown) — without its measure(), with
    the app window's font"""
    from . import test_qml_open_channel_width as ocw
    head = ocw._HEAD.replace('%NODE_DETAILS%', ocw._node_details())
    # the font the app's window gives the standard controls (main.qml: m3theme.scaled(15)): the Switch «Максимум»
    # of the amount field and the CheckBox take their label size from it, and only then are they as wide as on the phone
    head = head.replace('    visible: true\n', '    visible: true\n    font.pixelSize: m3.scaled(15)\n', 1)
    assert 'm3.scaled(15)' in head
    tail = ocw._TAIL[:ocw._TAIL.index('    function measure()')]
    return head + ocw._content_column() + tail + '%MEASURE%' + _CONTENT_MEASURE


class TestOpenChannelContentWidth(unittest.TestCase):
    """linter (see _content_scene): at x4 on a 360 dp phone, in Russian, nothing of the window's content runs past its
    column (328 = 360 - 2 * 16), so every control can be reached by scrolling up and down; a button whose label is
    wider than the column is as wide as the column (its label ends with "…" inside it)"""

    def test_nothing_past_the_column_at_x4(self):
        for name, (setting, phone) in (('x2', (200, 1.0)), ('x2.6', (200, 1.3)), ('x4', (200, 2.0))):
            with self.subTest(scale=name):
                out = run(_content_scene(), setting, phone)
                self.assertEqual(out['contentWidth'], 328)
                self.assertEqual(out['outside'], [])
                connect = find(out['items'], 'Подключиться')
                self.assertLessEqual(connect['x'] + connect['w'], 16 + 328.5, connect)  # (window coordinates)


if __name__ == '__main__':
    unittest.main()
