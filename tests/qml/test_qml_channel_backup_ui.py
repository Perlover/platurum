"""Platurum, track backup-places (BR-259 slice 1), plan v2 §7 (QML) + acceptance 8: the REAL ChannelBackupSheet.qml and
ChannelBackupPage.qml on a 360 dp phone, ru and en, light and dark, text 100 % and 150 % (E3 of design v2 §6).

Behaviour, in a subprocess (offscreen Qt, the app's Material style, the real QEConfig for the text scale and the theme,
the app's translator over the shipped catalog compiled by the shipped compiler — as tests/qml/explain_money_scene.py):
the files are loaded as they ship (not cut out as text); a stand-in of QEChannelBackup gives them what the real object
gives — its state and rows COMPUTED BY THE REAL qechannelbackup.backup_state / place_status_text under the language of
the run (the longest states: 2 "an incoming channel not protected", 5, 3 "damaged"; a sheet with two files, one in the
phone's memory with the Syncthing question, and "Share manually"). Measured:
- no visible item of the sheet, of the page or of the state card reaches past the window's 360 dp (nor before 0);
- the sheet's «Done» stays inside the sheet's visible area at every scale (pinned under the scroll, design v1 9);
- «Done» is disabled while the Syncthing question is open, enabled once it is answered (draftValid);
- the texts shown are the translated ones (ru: the Russian of the state title is on the screen).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

_SCRIPT = r'''
import importlib.util, json, os, sys, tempfile, time
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, QCoreApplication, QEvent
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum import i18n
from electrum.simple_config import SimpleConfig
from electrum.gui.common_qt.i18n import ElectrumTranslator
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml import qechannelbackup as cbm

spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
tmp = tempfile.mkdtemp(prefix='backup-ui-')
fork, empty = os.path.join(tmp, 'fork'), os.path.join(tmp, 'empty')
os.makedirs(empty)
for lang in args['langs']:
    po = os.path.join('contrib', 'platurum', 'locale', 'po', lang + '.po')
    if os.path.exists(po):
        tool.compile_po(po, os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty

class Dummy(QObject):
    pass

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(str)
    def textToClipboard(self, s): pass

CID = b'\x01' * 32
H = b'\x11' * 32

def views():
    """the state and rows the real backend computes in the language now set"""
    store = cbm.default_store()
    pkg_in = cbm.Package(H, frozenset([CID]), frozenset([CID]), frozenset(), 1)
    long_name = 'platurum-channels-1a2b3c4d5e6f.txt'
    store['places'] = [dict(cbm.PLACE_DEFAULTS, id='f1', name=long_name, provider='Nextcloud', error='io'),
                       dict(cbm.PLACE_DEFAULTS, id='f2', name='platurum-channels-1a2b3c4d5e6f (1).txt',
                            local=True, synced=None, error='io')]
    alias = lambda c: 'Kestrel Mountain Lightning Node'
    s2 = cbm.backup_state(store, pkg_in, nokeys=False, verified=set(), locked=False, node_alias=alias)
    s3 = cbm.backup_state(dict(store, places=[dict(cbm.PLACE_DEFAULTS, id='f1', name=long_name, error='unreadable')]),
                          pkg_in, nokeys=False, verified=set(), locked=False, node_alias=alias)
    s5 = cbm.backup_state(dict(store, places=[dict(cbm.PLACE_DEFAULTS, id='f1', name=long_name, error='second_device')]),
                          pkg_in, nokeys=False, verified=set(), locked=False, node_alias=alias)
    # the rows exactly as the real object hands them to QML (QEChannelBackup._row_of: it reads nothing of the object)
    rows = [cbm.QEChannelBackup._row_of(None, dict(p, error=None, checking=False), pkg_in, set(), in_sheet=True)
            for p in store['places']]
    as_map = lambda v: {'number': v.number, 'tone': v.tone, 'title': v.title, 'lines': v.lines, 'buttons': v.buttons}
    return [as_map(s2), as_map(s3), as_map(s5)], rows

class Backup(QObject):
    changed = pyqtSignal()
    draftChanged = pyqtSignal()
    classified = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._states, self._rows = views()
        self._i = 0
        self._answered = False
        self._hidden = False  # state-write (BR-285): no file yet, the rows come later (as on the device)
    def relabel(self):
        self._states, self._rows = views()
        self.changed.emit(); self.draftChanged.emit()
    @pyqtProperty('QVariantMap', notify=changed)
    def state(self): return self._states[self._i]
    @pyqtSlot(int)
    def pick(self, i):
        self._i = i
        self.changed.emit()
    @pyqtProperty('QVariantList', notify=draftChanged)
    def draftPlaces(self):
        if self._hidden:
            return []
        rows = [dict(r) for r in self._rows]
        if self._answered:
            rows[1]['synced'] = True
            rows[1]['answered'] = True
        return rows
    @pyqtProperty(bool, notify=draftChanged)
    def draftManual(self): return True
    @pyqtProperty(bool, notify=draftChanged)
    def draftValid(self): return self._answered
    @pyqtProperty(bool, notify=changed)
    def noKeys(self): return False
    @pyqtProperty(bool, notify=changed)
    def hasPackage(self): return True
    @pyqtProperty(str, notify=changed)
    def insideText(self): return cbm.ngettext('In the backup: {} channel', 'In the backup: {} channels', 3,
                                              context='ChannelBackup').format(3)
    @pyqtProperty(str, notify=changed)
    def shareString(self): return 'channel_backup:' + 'A' * 600
    @pyqtProperty(bool, notify=changed)
    def shareQrFits(self): return True
    @pyqtSlot()
    def beginEdit(self): pass
    @pyqtSlot()
    def cancelEdit(self): pass
    @pyqtSlot()
    def verifyIfStale(self): pass
    commits = 0
    @pyqtSlot()
    def commitIfValid(self):
        Backup.commits += 1
    @pyqtSlot(result=bool)
    def commitEdit(self): return True
    @pyqtSlot(str, bool)
    def answerLocal(self, pid, synced):
        self._answered = True
        self.draftChanged.emit()

class Wallet(QObject):
    def __init__(self):
        super().__init__()
        self._b = Backup()
    @pyqtProperty(QObject, constant=True)
    def channelBackup(self): return self._b
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return True

class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._w = Wallet()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
config.GUI_QML_M3_TEXT_SCALE = args['setting']
config.GUI_QML_M3_THEME = args['theme']
qeconfig = QEConfig(config)
engine = QQmlEngine()
ctx = engine.rootContext()
appcontroller, daemon = AppController(), Daemon()
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('FixedFont', 'monospace')
ctx.setContextProperty('QRIP', None)
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(args['scene'], encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)
translator = ElectrumTranslator()
app.installTranslator(translator)

def settle(s=0.5):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

out = []
for lang in args['langs']:
    i18n.set_language(lang)
    engine.retranslate()
    daemon._w._b.relabel()
    settle()
    for i in range(3):
        daemon._w._b._answered = False
        daemon._w._b.draftChanged.emit()  # state-write: the page follows the reset too (its rows are draftPlaces)
        daemon._w._b.pick(i)
        w.openSheet()
        settle()
        before = json.loads(w.measure())
        daemon._w._b.answerLocal('f2', True)
        settle(0.2)
        after = json.loads(w.measure())
        w.closeAll()
        settle(0.3)
        out.append(dict(lang=lang, state=i, before=before, after=after))
# state-write (BR-285, the emulator's E3): the page first without a file, then the file row comes — the divider must not
# appear above it then either
b = daemon._w._b
b._hidden = True
b.draftChanged.emit()
settle(0.3)
empty = json.loads(w.measure())
b._hidden = False
b.draftChanged.emit()
settle(0.3)
later = json.loads(w.measure())
out[-1]['dynamic'] = {'empty': empty['firstRowDividers'], 'later': later['firstRowDividers']}
flip = w.flipPageSwitch()
settle(0.3)
out.append({'flip': flip, 'commits': Backup.commits})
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
    property QtObject keyboardFreeZone: QtObject { property string state: 'hidden' }
    property var routes: QtObject { property url channelBackup: '' }
    property var _sheet: null
    function pushPage(u) {}
    function pushPageOnRoot(u) {}

    ChannelBackupPage {
        id: page
        anchors.fill: parent
    }

    function openSheet() {
        var component = Qt.createComponent(Qt.resolvedUrl('ChannelBackupSheet.qml'))
        _sheet = component.createObject(app, { backup: Daemon.currentWallet.channelBackup })
        _sheet.open()
    }
    // Settings' switch "Syncthing or another app copies this folder" of the file in the phone's memory, as a finger
    // flips it: its handler answers and commits, though the answer rebuilds the row it runs in
    function flipPageSwitch() {
        var found = null
        function walk(item) {
            if (found) return
            if (item.objectName === 'channelBackupPageSynced' && item.visible) { found = item; return }
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) walk(kids[i])
        }
        walk(page)
        if (!found) return 'no switch'
        found.userToggled(true)
        return 'flipped'
    }
    function closeAll() {
        if (_sheet) _sheet.closeNow()
        _sheet = null
    }

    function find(item, name) {
        if (item.objectName === name) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var r = find(kids[i], name)
            if (r) return r
        }
        if (item.contentItem && item.contentItem !== item) {
            var r2 = find(item.contentItem, name)
            if (r2) return r2
        }
        return null
    }

    function outside(root, width) {
        var bad = []
        var texts = []
        function walk(item) {
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) {
                var c = kids[i]
                if (!c.visible || c.width <= 0 || c.height <= 0) continue
                var p = c.mapToItem(null, 0, 0)
                if (c.text !== undefined && ('' + c.text) !== '') texts.push('' + c.text)
                if (p.x < -0.5 || p.x + c.width > width + 0.5)
                    bad.push({ type: ('' + c).split('(')[0], x: p.x, w: c.width,
                               text: c.text !== undefined ? ('' + c.text).slice(0, 50) : '' })
                walk(c)
            }
        }
        walk(root)
        return { bad: bad, texts: texts }
    }

    function measure() {
        var sheetRoot = _sheet ? _sheet.contentItem.parent : null
        var done = _sheet ? find(_sheet.footer, 'channelBackupDone') : null
        var d = done ? done.mapToItem(null, 0, 0) : { x: 0, y: 0 }
        var pageState = find(page, 'channelBackupPageState')
        // every file row has its question item (shown for a file in the phone's memory only): any one shown?
        var questions = []
        function all(item, name) {
            if (item.objectName === name) questions.push(item)
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) all(kids[i], name)
            if (item.contentItem && item.contentItem !== item) all(item.contentItem, name)
        }
        if (_sheet) all(_sheet.contentItem, 'channelBackupLocalQuestion')
        var po = outside(page, app.width)
        var so = sheetRoot ? outside(sheetRoot, app.width) : { bad: [], texts: [] }
        // track state-write: BR-285 — the dividers M3ListGroup draws at the y of the first file row (a stray line: 1);
        // BR-267 — the notes [settings.state] and [settings.state.local] of the page
        var firstRow = find(page, 'channelBackupPagePlace')
        var group = find(page, 'channelBackupPageWhereGroup')
        var dividers = -1
        if (firstRow && group) {
            // the group's own dividers (its direct children 1 px high) at the y of the first file row, in the group
            var rowY = firstRow.parent.mapToItem(group, 0, 0).y
            dividers = 0
            var gk = group.children || []
            for (var j = 0; j < gk.length; j++)
                if (gk[j].visible && gk[j].height === 1 && Math.abs(gk[j].y - rowY) < 0.5) dividers++
        }
        var addFile = find(page, 'channelBackupPageAddFile'), addDividers = -1
        if (addFile && group && addFile.visible) {
            var addY = addFile.mapToItem(group, 0, 0).y
            addDividers = 0
            var ak = group.children || []
            for (var q = 0; q < ak.length; q++)
                if (ak[q].visible && ak[q].height === 1 && Math.abs(ak[q].y - addY) < 0.5) addDividers++
        }
        var localNotes = [], rowDividers = []
        function notes(item) {
            if (item.objectName === 'channelBackupPageStateLocalNote' && item.visible) localNotes.push(item)
            if (item.objectName === 'channelBackupPageRowDivider' && item.visible) rowDividers.push(item)
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) notes(kids[i])
        }
        notes(page)
        var stateNote = find(page, 'channelBackupPageStateNote')
        return JSON.stringify({
            firstRowDividers: dividers, localNotes: localNotes.length, rowDividers: rowDividers.length, addFileDividers: addDividers,
            stateNoteShown: stateNote ? stateNote.visible : null,
            pageBad: po.bad, sheetBad: so.bad, texts: po.texts.concat(so.texts),
            doneEnabled: done ? done.enabled : null, doneTop: d.y, doneBottom: d.y + (done ? done.height : 0),
            windowBottom: app.height - app.navigationBarHeight, sheetHeight: _sheet ? _sheet.height : 0,
            stateWidth: pageState ? pageState.width : -1,
            questionShown: questions.length ? questions.some(function(q) { return q.visible }) : null
        })
    }
}
'''


def run(setting, theme, langs=('en_UK', 'ru_RU')):
    with tempfile.TemporaryDirectory(prefix='backup-ui-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, setting=setting, theme=theme, langs=list(langs)), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


class TestTheSheetAndThePageFit(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {(s, t): run(s, t) for s in (100, 150) for t in ('light', 'dark')}

    def test_the_runs_ran(self):
        for key, r in self.runs.items():
            with self.subTest(key=key):
                self.assertIsInstance(r, list, r)
                self.assertEqual(7, len(r))  # 2 languages x 3 states + the switch of the page

    def test_nothing_past_360_dp(self):
        for key, r in self.runs.items():
            for one in r[:-1]:
                for phase in ('before', 'after'):
                    with self.subTest(key=key, lang=one['lang'], state=one['state'], phase=phase):
                        self.assertEqual(([], []), (one[phase]['pageBad'], one[phase]['sheetBad']))

    def test_done_is_pinned_and_follows_the_question(self):
        for key, r in self.runs.items():
            for one in r[:-1]:
                with self.subTest(key=key, lang=one['lang'], state=one['state']):
                    b, a = one['before'], one['after']
                    self.assertEqual((False, True), (b['doneEnabled'], a['doneEnabled']))
                    # the Syncthing question of the file in the phone's memory: shown, then gone once answered
                    self.assertEqual((True, False), (b['questionShown'], a['questionShown']))
                    self.assertLessEqual(a['doneBottom'], a['windowBottom'] + 0.5)
                    self.assertGreater(a['doneTop'], 0)

    def test_the_texts_are_translated(self):
        for key, r in self.runs.items():
            ru = [one for one in r[:-1] if one['lang'] == 'ru_RU' and one['state'] == 0][0]
            en = [one for one in r[:-1] if one['lang'] == 'en_UK' and one['state'] == 0][0]
            with self.subTest(key=key):
                self.assertIn('Канал от Kestrel Mountain Lightning Node пока не защищён копией', ru['before']['texts'])
                self.assertIn('Где хранить копию каналов', ru['before']['texts'])
                self.assertIn('The channel from Kestrel Mountain Lightning Node is not protected yet', en['before']['texts'])

    def test_the_state_notes_and_no_stray_line(self):
        # track state-write: BR-285 (no divider above the first file row, as the restore page since slice 3) and the two
        # notes of BR-267 (design v2 §2.4, §4.1): [settings.state] under «In the backup», [settings.state.local] under the
        # file in the phone's memory once its sync answer is «copied» — inside 360 dp at every scale (test above)
        # BR-296 (brief acceptance 5, plan v1 D8): «close it yourself» is offered as soon as the node does not answer
        state_en = ('With the channels, the backup keeps their state between payments. If the other node does not '
                    'answer, you can close a channel yourself from its saved state: at once, or after a wait you choose. If '
                    'the phone is lost during a '
                    'payment, only the node can close the channel.')
        local_en = ('The wallet cannot see whether this file has left the phone. If the phone is lost before the sync '
                    'app copies it, the saved state may miss the last payments.')
        for key, r in self.runs.items():
            for one in r[:-1]:
                with self.subTest(key=key, lang=one['lang'], state=one['state']):
                    b, a = one['before'], one['after']
                    self.assertEqual((0, 0, True, 0, 1), (b['firstRowDividers'], a['firstRowDividers'],
                                                          b['stateNoteShown'], b['localNotes'], a['localNotes']))
                    # two file rows: one line between them (the row's own), one above «Add another file» (the group's)
                    self.assertEqual((1, 1), (a['rowDividers'], a['addFileDividers']))
                    if one['lang'] == 'en_UK':
                        self.assertEqual((True, False, True), (state_en in b['texts'], local_en in b['texts'],
                                                               local_en in a['texts']))
        # the emulator's E3: no file row at first (-1: none to measure), then the row comes — still no divider above it
        for key, r in self.runs.items():
            with self.subTest(key=key, phase='rows later'):
                self.assertEqual({'empty': -1, 'later': 0}, r[-2]['dynamic'])

    def test_the_page_s_switch_answers_and_commits(self):
        # the emulator, session 2: the handler ran on in a row the answer had rebuilt ("root is not defined"), and the
        # commit never came
        for key, r in self.runs.items():
            with self.subTest(key=key):
                self.assertEqual({'flip': 'flipped', 'commits': 1}, r[-1])
