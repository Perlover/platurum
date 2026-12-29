"""Track honest-words, acceptance 7: every new or changed text fits where it stands on a 360 dp phone at the text size 150 %, in
every language of the catalogue.

Behaviour, in a subprocess (offscreen Qt, the app's Material style, the real QEConfig for the text size, the shipped
catalogue compiled by the shipped compiler): the REAL files
- MessageDialog.qml with the errors of a link and of a payment, and with the question before a wallet is deleted;
- ChannelOpenProgressDialog.qml with the real words of an opening that is only too old (QEChannelGate's own methods), and with the
  buttons of its other windows (BR-795): the question whether the backup was sent, the backup not saved, the channel is open;
- controls/M3CheckOpenRow.qml, 328 dp wide, with the real status of a place (qechannelbackup.place_status_text);
- ChannelsTab.qml's card of the backup, taken out of the file by its markers — the tab itself needs a whole wallet — with the
  real state (qechannelbackup.backup_state), for the title with a node's name of 32 characters too.
A text is whole when Qt does not mark it truncated, its lines are no wider than its item, and its item stays inside the window; the
text of a dialog may be longer than the dialog's view (it scrolls), its buttons may not leave the window.
Each text asked for is found among the texts drawn: nothing is measured on an empty screen.
What offscreen Qt cannot show: the phone's own fonts (a script without a font in the test image is drawn as boxes)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
LANGS = ['en_UK'] + sorted(f[:-3] for f in os.listdir(os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po'))
                           if f.endswith('.po'))

_SCRIPT = r'''
import importlib.util, json, os, sys, tempfile, time, types
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSlot, QCoreApplication, QEvent
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum import i18n
from electrum.i18n import _
from electrum.simple_config import SimpleConfig
from electrum.gui.common_qt.i18n import ElectrumTranslator
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml import qechannelbackup as cbm, qechannelgate as gm, qecloud
from electrum.gui.qml.qetypes import QEAmount

spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
tmp = tempfile.mkdtemp(prefix='honest-fit-')
fork, empty = os.path.join(tmp, 'fork'), os.path.join(tmp, 'empty')
os.makedirs(empty)
for lang in args['langs']:
    po = os.path.join('contrib', 'platurum', 'locale', 'po', lang + '.po')
    if os.path.exists(po):
        tool.compile_po(po, os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty
qecloud.set_cloud(qecloud.PlainCloud(os.path.join(tmp, 'cloud')))

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

class Daemon(QObject):
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return None

CID, H, OLD, NODE = b'\x01' * 32, b'\x11' * 32, b'\x22' * 32, 'Kestrel Mountain Lightning Node'
PKG = cbm.Package(H, frozenset([CID]), frozenset(), frozenset([CID]), 1)

def place(error, written=H, **kw):
    return dict(cbm.PLACE_DEFAULTS, id='f1', name='platurum-channels-1a2b3c4d5e6f.txt', provider='Nextcloud', error=error,
                written_hash=written.hex(), written_ts=1764700860, written_ids=[CID.hex()], **kw)

def texts():
    """the texts as the app makes them in the language now set: {'dialogs', 'rows', 'cards', 'gate'}"""
    long_host = 'payments.lightning.coffee-example.com'
    channels, coins, really = (_('There are still channels that are not fully closed'),
                               _('There are still coins present in this wallet. Really delete?'), _('Really delete this wallet?'))
    lnurl = _('Could not resolve LNURL') + '\n\n'
    dialogs = [lnurl + t for t in (
        _('The connection to {} would not be secure (no https), so the wallet did not connect.').format(long_host),
        _('The proxy from the network settings does not answer, so the wallet could not connect. If you use Tor, check that '
          'it is running.'),
        _('The address inside this link is damaged.'))] + [_(t) for t in args['payment']] + [
        channels + '\n\n' + really, channels + '\n\n' + coins]
    drive = place('no_access', OLD, uri='drive:1')
    cases = [(place('io'), 'missing'), (drive, 'unavailable'), (place('gone', OLD), None)]
    rows = [cbm.place_status_text(p, PKG, set(), in_sheet=True, note=note) for p, note in cases]
    cards = []
    for p, note in cases:
        v = cbm.backup_state(dict(cbm.default_store(), places=[p]), PKG, nokeys=False, verified=set(), locked=False,
                             node_alias=lambda c: NODE, notes={'f1': note} if note else {})
        cards.append(dict(number=v.number, tone=v.tone, title=v.title, lines=v.lines, buttons=v.buttons))
    g = types.SimpleNamespace(_ask_lines=lambda: gm.QEChannelGate._ask_lines(None))
    lines, buttons = gm.QEChannelGate._too_old_lines(g), gm.QEChannelGate._buttons_too_old(None)
    title = _('Channel backup written', context='ChannelBackup')
    cards.append(dict(number=1, tone='warn', title=title + ' · ' + NODE, lines=lines, buttons=buttons))
    share = QCoreApplication.translate('ChannelBackup', 'Share the backup')
    # the states of the base whose buttons have the same labels (cards[1]: «Choose a place» of a place without access)
    known = [('ask_sent', gm.QEChannelGate._buttons_ask(None)), ('backup_failed', gm.QEChannelGate._buttons_decide(None))]
    return dict(dialogs=dialogs, rows=rows, cards=cards, share=share,
                gate=dict(state='backup_failed', cid='01', title=title, lines=lines, buttons=buttons),
                gates=[dict(state=s, cid='01', title='x', lines=[], buttons=b) for s, b in known],
                known_cards=[dict(number=1, tone='error', title='x', lines=[], buttons=b)
                             for b in [known[0][1], known[1][1], cards[1]['buttons']]])

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
config.GUI_QML_M3_TEXT_SCALE = 150
qeconfig = QEConfig(config)
engine = QQmlEngine()
ctx = engine.rootContext()
appcontroller, daemon = AppController(), Daemon()
for name, value in (('Config', qeconfig), ('AppController', appcontroller), ('Daemon', daemon), ('FixedFont', 'monospace'),
                    ('QRIP', None)):
    ctx.setContextProperty(name, value)
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString()) + args['scene'])
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)
translator = ElectrumTranslator()
app.installTranslator(translator)

def settle(s):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.002)

out = {'scale': None, 'langs': {}}
for lang in args['langs']:
    i18n.set_language(lang)
    engine.retranslate()
    t = texts()
    got = {}
    w.showPage(json.dumps(t['rows']), json.dumps(t['cards']))
    settle(0.12)
    got['page'] = json.loads(w.measurePage())
    for i, text in enumerate(t['dialogs']):
        w.message(text)
        settle(0.12)
        got['dialog %d' % i] = json.loads(w.measureDialog())
    w.gate(json.dumps(t['gate']))
    settle(0.12)
    got['gate'] = json.loads(w.measureDialog())
    for i, gate in enumerate(t['gates']):
        w.gate(json.dumps(gate))
        settle(0.12)
        got['gate %d' % i] = json.loads(w.measureDialog())
    w.opened()
    settle(0.12)
    got['opened'] = json.loads(w.measureDialog())
    known = []
    w.showPage('[]', json.dumps(t['known_cards']))
    settle(0.12)
    known += json.loads(w.measurePage())['bad']
    out['langs'][lang] = dict(texts=t, got=got, known=known)
out['scale'] = w.property('scale')
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property real scale: m3.textScale
    property alias keyboardFreeZone: _kfz
    property var genericShareDialog: null
    property var messageDialog: null
    property var _dlg: null
    property var rows: []
    property var cards: []
    Item {
        id: _kfz
        parent: Overlay.overlay
        width: parent.width
        height: parent.height
        property string state: 'hidden'
    }
    QtObject {
        id: gateStub
        property var live: null
        function act(action, cid) {}
    }
    Column {
        id: page
        x: 16
        width: app.width - 32
        Repeater {
            model: app.rows
            M3CheckOpenRow {
                required property string modelData
                width: page.width
                headline: '“platurum-channels-1a2b3c4d5e6f.txt”'
                supporting: 'Nextcloud · ' + modelData
                checked: true
            }
        }
        Repeater {
            model: app.cards
            M3Card {
                id: backupRow
                required property var modelData
                readonly property var st: modelData
                readonly property var backup: null
                width: page.width
                contentColor: m3.surfaceOn
                function act(action, place) {}
                @CARD@
            }
        }
    }
    function showPage(r, c) { closeDialog(); rows = JSON.parse(r); cards = JSON.parse(c) }
    function closeDialog() {
        if (_dlg) { _dlg.allowClose = true; _dlg.close(); _dlg.destroy() }
        _dlg = null
    }
    function _create(file, props) {
        closeDialog()
        var component = Qt.createComponent(Qt.resolvedUrl(file))
        if (component.status !== Component.Ready) console.log('ERR ' + component.errorString())
        _dlg = component.createObject(app, props)
        _dlg.open()
    }
    function message(text) { _create('MessageDialog.qml', { text: text, yesno: true, iconName: 'warning', title: 'x' }) }
    function gate(live) {
        gateStub.live = JSON.parse(live)
        _create('ChannelOpenProgressDialog.qml', {})
        _dlg.resetDialog()
        _dlg.gate = gateStub
    }
    function opened() {
        _create('ChannelOpenProgressDialog.qml', {})
        _dlg.resetDialog()
        _dlg.shareBackup = true
        _dlg.state = 'success'
    }
    function _walk(root, scrolls) {
        var texts = [], bad = []
        function walk(item) {
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) {
                var c = kids[i]
                if (!c.visible || c.width <= 0 || c.height <= 0) continue
                var p = c.mapToItem(null, 0, 0)
                if (p.x < -0.5 || p.x + c.width > app.width + 0.5) bad.push('outside: ' + _label(c))
                if (c.lineCount !== undefined && ('' + c.text) !== '') {
                    texts.push('' + c.text)
                    if (c.truncated) bad.push('truncated: ' + c.text)
                    if (c.contentWidth > c.width + 0.5) bad.push('wider than its item: ' + c.text)
                    if (c.contentHeight > c.height + 0.5) bad.push('higher than its item: ' + c.text)
                } else if (scrolls && c.text !== undefined && ('' + c).indexOf('M3Button') === 0 && !_inContent(c)
                           && (p.y < 0 || p.y + c.height > app.height - app.navigationBarHeight + 0.5))
                    bad.push('a button out of the window: ' + c.text)
                walk(c)
            }
        }
        walk(root)
        return JSON.stringify({ texts: texts, bad: bad })
    }
    function _label(item) {   // what the item says, or the button it belongs to
        for (var p = item; p; p = p.parent) if (p.text) return '' + p.text
        return ('' + item).split('(')[0]
    }
    function _inContent(item) {
        for (var p = item; p; p = p.parent) if (p === _dlg.contentItem) return true
        return false
    }
    function measurePage() { return _walk(page, false) }
    function measureDialog() { return _walk(_dlg.contentItem.parent, true) }
}
'''


def card_of_the_tab() -> str:
    """the content of ChannelsTab.qml's card of the backup, as it ships"""
    with open(os.path.join(M3, 'ChannelsTab.qml'), encoding='utf-8') as f:
        lines = f.read().split('\n')
    at = next(i for i, line in enumerate(lines) if "objectName: 'channelBackupStateTitle'" in line)
    start = max(i for i in range(at) if lines[i].strip() == 'ColumnLayout {')
    indent = lines[start][:-len(lines[start].lstrip())]
    end = next(i for i in range(start, len(lines)) if lines[i] == indent + '}')
    return '\n'.join(lines[start:end + 1])


PAYMENT = ['The connection was weak, so the payment did not go through in time. Try again when the connection is better.',
           'The recipient did not accept the payment: this invoice may already be paid, cancelled or expired. The money '
           'returns to your wallet.']


def run(langs):
    with tempfile.TemporaryDirectory(prefix='honest-fit-') as d:
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=_SCENE.replace('@CARD@', card_of_the_tab()), langs=langs, payment=PAYMENT), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=300)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


class TestTheTextsFit(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.r = run(LANGS)

    def test_the_run(self):
        self.assertEqual((None, 1.5, 35), (self.r.get('error'), self.r.get('scale'), len(self.r.get('langs', ()))))

    def test_every_text_is_there(self):
        for lang, r in self.r['langs'].items():
            t, got = r['texts'], r['got']
            asked = {'page': ['Nextcloud · ' + x for x in t['rows']] + [x for c in t['cards'] for x in [c['title'], *c['lines']]],
                     'gate': [t['gate']['title'], *t['gate']['lines']]}
            asked.update({f'dialog {i}': [x] for i, x in enumerate(t['dialogs'])})
            asked.update({f'gate {i}': [b['text'] for b in g['buttons']] for i, g in enumerate(t['gates'])}, opened=[t['share']])
            self.assertEqual([2, 3], [len(g['buttons']) for g in t['gates']])
            self.assertEqual(12, len(asked))
            with self.subTest(lang=lang):
                self.assertEqual({}, {k: [x for x in v if x not in got[k]['texts']] for k, v in asked.items()
                                      if not set(v) <= set(got[k]['texts'])})

    def test_every_text_is_whole(self):
        """but for a button of the card in ChannelsTab.qml that is wider than the card on the base too (a Flow does not narrow it); in
        Tamil also for the cut label of a button: the test image has no Tamil font, its boxes are wider than the letters"""
        for lang, r in self.r['langs'].items():
            boxes = ['truncated: ' + b['text'] for g in [r['texts']['gate'], *r['texts']['gates']] for b in g['buttons']] + [
                'truncated: ' + r['texts']['share']]
            with self.subTest(lang=lang):
                bad = {k: [x for x in v['bad'] if not (k == 'page' and x in r['known'] or lang == 'ta_IN' and x in boxes)]
                       for k, v in r['got'].items()}
                self.assertEqual({}, {k: v for k, v in bad.items() if v})

    def test_every_language_has_its_own_words(self):
        """no text of the track falls back to English"""
        english = self.r['langs']['en_UK']['texts']
        for lang, r in self.r['langs'].items():
            if lang == 'en_UK':
                continue
            t = r['texts']
            with self.subTest(lang=lang):
                # (not the question before a deletion: some languages have it from Electrum's catalogue, which is not here)
                self.assertEqual([], [a for a, b in zip(t['dialogs'][:5] + t['rows'] + t['gate']['lines'],
                                                       english['dialogs'][:5] + english['rows'] + english['gate']['lines']) if a == b])
