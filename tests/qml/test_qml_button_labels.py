"""BR-795: the label of a button (M3Button) that is wider than the button goes on in a second line; a button whose label fits is as
it was.

Behaviour, in a subprocess (offscreen Qt, the app's Material style, the real QEConfig for the text size): real M3Button controls of a
given width, read after Qt laid them out. «As it was»: beside each one stands the same button with `wrapLabel` off, which is the layout
M3MenuItem and the home tab keep (test_qml_icons.py holds it to Qt's own label).
The windows of a channel opening in every language: test_qml_honest_words_fit.py."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONTROLS = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'controls')

_SCRIPT = r'''
import json, os, sys, tempfile, time
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtSlot, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum import i18n
from electrum.simple_config import SimpleConfig
from electrum.gui.common_qt.i18n import ElectrumTranslator
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetypes import QEAmount
if args['dirs']:
    i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = args['dirs']
said = []
qInstallMessageHandler(lambda _t, _c, text: said.append(text))

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['system']
    @pyqtSlot(result=bool)
    def isAndroid(self): return False

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')   # (the theme's files import the module)
config = SimpleConfig({}, read_user_dir_function=lambda: tempfile.gettempdir())
config.GUI_QML_M3_TEXT_SCALE = args['scale']
qeconfig, controller = QEConfig(config), AppController()
engine = QQmlEngine()
for name, value in (('Config', qeconfig), ('AppController', controller)):
    engine.rootContext().setContextProperty(name, value)
c = QQmlComponent(engine)
c.setData(args['scene'].encode(), QUrl.fromLocalFile(os.path.join(args['controls'], 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)
translator = ElectrumTranslator()
app.installTranslator(translator)

def settle():
    for _ in range(4):
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

out = {}
for lang in args['langs']:
    i18n.set_language(lang)
    w.show_(json.dumps(args['buttons']))
    settle()
    if any('first' in b for b in args['buttons']):
        w.change()
        settle()
    out[lang] = json.loads(w.measure())
print('JSON ' + json.dumps({'said': said, 'langs': out}), flush=True)
os._exit(0)
'''

_SCENE = r'''import QtQuick
import QtQuick.Controls
import ".."
import "."
ApplicationWindow {
    id: app
    width: 800
    height: 800
    visible: true
    property QtObject m3: M3Theme {}
    property var model: []
    property bool changed: false
    Column {
        id: rows
        Repeater {
            model: app.model
            Row {
                id: row
                required property var modelData
                spacing: 10
                component Case: M3Button {
                    variant: row.modelData.variant || 'filled'
                    size: row.modelData.size || 40
                    iconName: row.modelData.icon || ''
                    text: row.modelData.first && !app.changed ? row.modelData.first : row.modelData.context !== undefined ? qsTranslate(row.modelData.context, row.modelData.text)
                                                              : row.modelData.text
                    leftPadding: row.modelData.padding || (variant === 'text' ? 12 : 24)
                    rightPadding: leftPadding
                    width: row.modelData.width === undefined ? implicitWidth : implicitWidth + row.modelData.width
                }
                component Fixed: Case { width: row.modelData.room }
                Loader { sourceComponent: row.modelData.room ? fixed : free }
                Loader { sourceComponent: row.modelData.room ? fixed : free; onLoaded: item.contentItem.wrapLabel = false }
                Component { id: free; Case {} }
                Component { id: fixed; Fixed {} }
            }
        }
    }
    function show_(text) { changed = false; model = []; model = JSON.parse(text) }
    function change() { changed = true }
    function _read(b) {
        var label = null, icon = null, kids = b.contentItem.children
        for (var i = 0; i < kids.length; i++)
            if (kids[i].lineCount !== undefined) label = kids[i]
            else if (kids[i].iconName !== undefined) icon = kids[i]
        function at(item) {   // (mapped through the window: rounded to a thousandth)
            var p = item.mapToItem(b, 0, 0)
            return [Math.round(p.x * 1000) / 1000, Math.round(p.y * 1000) / 1000, item.width, item.height]
        }
        return { text: b.text, width: b.width, height: b.height, natural: b.implicitWidth,
                 label: at(label), icon: icon.visible ? at(icon) : null,
                 lines: label.lineCount, drawn: label.contentWidth,
                 // (`truncated` stays false when the wrapping was taken off after the button was made)
                 cut: label.truncated || label.lineCount === 1 && label.contentWidth < label.implicitWidth - 1 }
    }
    function measure() {
        var r = []
        for (var i = 0; i < rows.children.length; i++)
            if (rows.children[i].modelData)
                r.push([_read(rows.children[i].children[0].item), _read(rows.children[i].children[1].item)])
        return JSON.stringify(r)
    }
}
'''


def measure(buttons, *, scale=150, system=1.0, langs=('en_UK',), dirs=None):
    """{language: [(the button, the same with its label in one line) of each of `buttons`]}; buttons: {'text', 'context'?, 'variant'?,
    'size'?, 'icon'?, 'padding'?, 'first'? (the text it has before this one), 'room' (its width) or 'width' (what is added to the width it asks for)}"""
    with tempfile.TemporaryDirectory(prefix='button-labels-') as d:
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(controls=CONTROLS, scene=_SCENE, buttons=buttons, scale=scale, system=system, langs=list(langs), dirs=dirs), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=300)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    r = json.loads(line[5:])
    if 'error' in r:
        raise AssertionError(r['error'])
    said = [x for x in r['said'] if not x.startswith('OpenType support missing')]   # (a script Roboto has no glyphs for)
    if said:   # «Binding loop detected» and the like
        raise AssertionError(said[:5])
    return r['langs']


LOOKS = [dict(variant=v, size=s, icon=i) for v in ('filled', 'tonal', 'outlined', 'text') for s in (40, 56) for i in ('', 'bolt')]
LONG = 'Yes, open the channel now'


class TestTheLabel(unittest.TestCase):
    maxDiff = None

    def test_a_label_that_fits(self):
        """the height and every place, at the width the button asks for and wider"""
        buttons = [dict(look, text='Open the channel', width=more) for look in LOOKS for more in (0, 0.4, 37)]
        for scale, system in ((100, 1.0), (150, 1.0), (150, 2.0)):   # (the app's text size and the phone's)
            got = measure(buttons, scale=scale, system=system)['en_UK']
            self.assertEqual(48, len(got))
            for button, (new, old) in zip(buttons, got):
                with self.subTest(scale=scale, system=system, button=button):
                    self.assertEqual(old, new)
                    self.assertEqual((1, False), (new['lines'], new['cut']))
                    if scale == 100:
                        self.assertEqual({40: 48, 56: 56}[button['size']], new['height'])

    def test_a_label_that_was_cut(self):
        """two lines, whole, inside the button's paddings; the button is one line higher than its label in one line needs"""
        buttons = [dict(look, text=LONG, width=-60) for look in LOOKS]
        for button, (new, old) in zip(buttons, measure(buttons)['en_UK']):
            with self.subTest(button=button):
                self.assertEqual((1, True), (old['lines'], old['cut']))
                self.assertEqual((2, False), (new['lines'], new['cut']))
                self.assertEqual(old['natural'], new['natural'])   # what it asks of a layout
                x, y, w, h = new['label']
                line = old['label'][3]
                self.assertEqual(2 * line, h)
                inset, pad = (0 if button['size'] == 56 else 4), (12 if button['variant'] == 'text' else 24)
                self.assertEqual(max(button['size'] + 2 * inset, 2 * line + 2 * (inset + 8)), new['height'])
                self.assertGreaterEqual(y, inset + 8)
                self.assertAlmostEqual(new['height'] / 2, y + h / 2)
                self.assertGreaterEqual(x, pad - 0.01)
                self.assertLessEqual(x + w, new['width'] - pad + 0.01)
                self.assertLessEqual(new['drawn'], w + 0.01)
                if button['icon']:
                    ix, iy, iw, ih = new['icon']
                    self.assertGreaterEqual(ix, pad - 1)
                    self.assertLessEqual(ix + iw, x)
                    self.assertLessEqual(abs(new['height'] / 2 - (iy + ih / 2)), 1)

    def test_a_button_whose_label_changes(self):
        """a button on the screen gets another label, as «Connect» does: it is as if made with that one"""
        looks = [dict(size=s, icon=i, room=200) for s in (40, 56) for i in ('', 'bolt')]
        for first, then, lines in (('Yes', LONG, 2), (LONG, 'Yes', 1)):
            made = measure([dict(look, text=then) for look in looks])['en_UK']
            changed = measure([dict(look, text=then, first=first) for look in looks])['en_UK']
            for look, (a, _), (b, _) in zip(looks, made, changed):
                with self.subTest(look=look, first=first):
                    self.assertEqual((then, lines), (b['text'], b['lines']))
                    self.assertEqual(a, b)

    def test_no_more_than_two_lines(self):
        (new, old), = measure([dict(text=' '.join([LONG] * 4), room=200)])['en_UK']
        self.assertEqual((2, True), (new['lines'], new['cut']))
        self.assertEqual(2 * old['label'][3], new['label'][3])
        self.assertLessEqual(new['drawn'], new['label'][2] + 0.01)

    def test_a_word_wider_than_the_button(self):
        """no place to break, alone or beside another word: as it was, never broken inside the word"""
        buttons = [dict(text='Zahlungsaufforderung', width=-40), dict(text='Отменить транзакцию...', room=160, icon='cancel')]
        for new, old in measure(buttons)['en_UK']:
            with self.subTest(text=old['text']):
                self.assertEqual((1, True), (old['lines'], old['cut']))
                self.assertEqual(old, new)
