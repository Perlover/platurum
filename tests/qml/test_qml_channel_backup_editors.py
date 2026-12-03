"""Platurum, track backup-places (BR-259 slice 1), fix round 1, items 1 and 2 (reviews B F1/F2 = A N4/N5): the REAL
ChannelBackupPage.qml (and, when it opens, the REAL ChannelBackupSheet.qml) over the REAL QEChannelBackup — its draft,
its classification of a chosen file, its commit into the wallet's db. Under the object: a wallet stand-in (a db with a
lock, an lnworker that answers the few facts the draft needs; reading a chosen file is the real
LNWallet.read_channel_backup_place) and the plain documents of qesaf (a file chosen in "Create document" is a file of a
temporary directory). A stand-in of the draft methods hid both defects in the first cell (the page's switch of
tests/qml/test_qml_channel_backup_ui.py): here nothing of the draft is replaced.

Each case presses the page's own controls in a subprocess (offscreen Qt, the app's Material style, 360 dp) and reports
what the page shows and what the wallet's db holds:
- protect_cancel: the page's state card in state 6 → «Protect» → the system window is cancelled (and a sheet, had one
  opened, is closed without «Done»); the page still lists its place, and its «Share manually» row still saves;
- protect_file: the same with a file chosen: the page lists both places, the db holds both;
- foreign_existing: an existing place another wallet wrote (state 3); «Add another file» with an empty file: the new
  place is saved (B F2: nothing was saved while an existing place was foreign);
- refused_new: a chosen file that is not this wallet's: its row says why it is refused, the db does not get it, and the
  page's «Share manually» row still saves;
- remove_last: one place, manual sharing off, its tick removed on the page: the db holds no place (design v2 §2.8:
  removing the last tick is allowed);
- local_no / local_yes (fix round 2, review B2 F-B2-1): «Protect» on the page with a file in the phone's memory: the
  page asks the Syncthing question in the file's row (design v2 §2.3, as the sheet does); «No» / «Yes, it is copied»
  makes the file a place with that answer, the question gives way to the page's switch.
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
import copy, json, os, sys, tempfile, threading, time, types
sys.path.insert(0, os.getcwd())
CASE, M3DIR = sys.argv[1], sys.argv[2]
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSlot, QCoreApplication, QEvent, QMetaObject
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum.simple_config import SimpleConfig
from electrum.lnworker import LNWallet
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qesaf

tmp = tempfile.mkdtemp(prefix='backup-editors-')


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


class DB:
    def __init__(self): self.d = {}; self.lock = threading.RLock()
    def get(self, k, default=None): return copy.deepcopy(self.d.get(k, default))
    def put(self, k, v): self.d[k] = copy.deepcopy(v)


class LW:
    channels = {}
    node_keypair = types.SimpleNamespace(pubkey=b'\x02' * 33)
    read_channel_backup_place = LNWallet.read_channel_backup_place  # the real reading of a chosen file
    def channel_backups_are_private(self): return True
    def wallet_channel_backup_records(self): return []
    def _channel_backup_key(self, password=None): return b'k' * 32


class FakeWallet:
    def __init__(self): self.db = DB(); self.lnworker = LW(); self.storage = None
    def save_db(self): pass


CID = b'\x01' * 32
H = b'\x11' * 32
f1 = dict(cbm.PLACE_DEFAULTS, id='f1', name='mine.txt', uri=qesaf.PlainDocuments.uri_for(os.path.join(tmp, 'mine.txt')),
          local=True, synced=False, written_hash=H.hex(), written_seq=1, written_ts=1, written_ids=[CID.hex()])
if CASE == 'foreign_existing':  # another wallet's file: state 3
    f1 = dict(f1, written_hash=None, written_seq=None, written_ts=None, written_ids=[], error='unreadable', local=False)
fw = FakeWallet()
fw.db.put(cbm.STORE_KEY, dict(cbm.default_store(), places=[f1], manual=False))
docs = qesaf.PlainDocuments(tmp, local=CASE.startswith('local_'))  # local_*: every new document in the phone's memory
creates = []
def chosen(content):
    def maker(name):
        creates.append(name)
        if content is None:
            return None  # the system window cancelled
        path = os.path.join(tmp, 'chosen-%d.txt' % len(creates))
        with open(path, 'wb') as f:
            f.write(content)
        return qesaf.PlainDocuments.uri_for(path)
    return maker
backup = cbm.QEChannelBackup(fw, documents=docs, daemon_lookup=lambda: None, start=False)
backup._package = cbm.Package(H, frozenset([CID]), frozenset(), frozenset([CID]), 1)
backup._verified = {'f1'}


class Wallet(QObject):
    @pyqtProperty(QObject, constant=True)
    def channelBackup(self): return backup
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return True


class Daemon(QObject):
    def __init__(self):
        super().__init__(); self._w = Wallet()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
qeconfig = QEConfig(config)
engine = QQmlEngine()
ctx = engine.rootContext()
appcontroller, daemon = AppController(), Daemon()
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('FixedFont', 'monospace')
ctx.setContextProperty('QRIP', None)
SCENE = r"""ApplicationWindow {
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
    function pushPage(u) {}
    function pushPageOnRoot(u) {}
    ChannelBackupPage { id: page; anchors.fill: parent }
    // every item once (an item is reached both as a child and as a contentItem)
    function walk(item, fn, seen) {
        seen = seen || []
        if (seen.indexOf(item) >= 0) return
        seen.push(item)
        fn(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) walk(kids[i], fn, seen)
        if (item.contentItem && item.contentItem !== item) walk(item.contentItem, fn, seen)
    }
    function find(name, pred) {
        var found = null
        walk(page, function(it) { if (!found && it.objectName === name && it.visible && (!pred || pred(it))) found = it })
        return found
    }
    function visibleCount(name) {
        var n = 0
        walk(page, function(it) { if (it.objectName === name && it.visible) n++ })
        return n
    }
    function pressStateButton(text) {
        var found = null, seen = []
        walk(page, function(it) {
            if (found || it.text === undefined || it.variant !== 'tonal' || !it.visible) return
            seen.push('' + it.text)
            if (('' + it.text) === text) found = it
        })
        if (!found) return 'none of ' + seen.join('|')
        found.clicked()
        return 'pressed'
    }
    // a finger on a check row: Qt's CheckDelegate changes its state, then emits toggled(); BR-375: a row with its own
    // box (M3CheckOpenRow: a backup place, «Share manually») is ticked and unticked by that box only
    function toggleRow(name, headline) {
        var row = find(name, function(it) { return !headline || it.headline === headline })
        if (!row) return 'no row'
        var target = row.trailingItem ? row.trailingItem : row
        target.toggle()
        target.toggled()
        return 'toggled'
    }
    function pressItem(name) {
        var row = find(name)
        if (!row) return 'no item'
        row.clicked()
        return 'pressed'
    }
    function rowsSupporting() {
        var out = []
        walk(page, function(it) { if (it.objectName === 'channelBackupPagePlace' && it.visible) out.push('' + it.supporting) })
        return JSON.stringify(out)
    }
    function measure() {
        var manual = find('channelBackupPageManual')
        return JSON.stringify({ placeRows: visibleCount('channelBackupPagePlace'),
                                emptyFileRow: visibleCount('channelBackupPageFileRow'),
                                manualChecked: manual ? manual.checked : null })
    }
}
"""
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(M3DIR).toString(), QUrl.fromLocalFile(os.path.join(M3DIR, 'controls')).toString())
       + SCENE)
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(M3DIR, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)


def settle(s=0.5):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)


def close_sheet_if_open():
    s = w.findChild(QObject, 'channelBackupSheet')
    if s is None:
        return False
    QMetaObject.invokeMethod(s, 'closeNow')
    settle(0.6)
    return True


def stored():
    st = cbm.load_store(fw.db)
    return {'places': [p['id'] for p in st['places']], 'manual': st['manual']}


out = {'case': CASE}
settle()
out['state'] = backup.state_view().number
if CASE in ('protect_cancel', 'protect_file'):
    docs.next_create = chosen(None if CASE == 'protect_cancel' else b'')
    out['press'] = w.pressStateButton('Protect')
    settle(1.0)
    out['sheet'] = close_sheet_if_open()
    out['creates'] = len(creates)
    out['page'] = json.loads(w.measure())
    out['stored'] = stored()
    out['manual'] = w.toggleRow('channelBackupPageManual', '')
    settle(0.4)
    out['stored after manual'] = stored()
elif CASE in ('foreign_existing', 'refused_new'):
    docs.next_create = chosen(b'' if CASE == 'foreign_existing' else b'not a channel backup\n')
    out['press'] = w.pressItem('channelBackupPageAddFile')
    settle(1.5)
    out['creates'] = len(creates)
    out['page'] = json.loads(w.measure())
    out['supporting'] = json.loads(w.rowsSupporting())
    out['stored'] = stored()
    out['manual'] = w.toggleRow('channelBackupPageManual', '')
    settle(0.4)
    out['stored after manual'] = stored()
elif CASE in ('local_no', 'local_yes'):
    docs.next_create = chosen(b'')
    out['press'] = w.pressStateButton('Protect')
    settle(1.5)
    out['sheet'] = close_sheet_if_open()
    out['question before'] = w.visibleCount('channelBackupPageLocalQuestion')
    out['switch before'] = w.visibleCount('channelBackupPageSynced')
    out['stored before'] = stored()
    out['answer'] = w.pressItem('channelBackupPageLocalNo' if CASE == 'local_no' else 'channelBackupPageLocalYes')
    settle(0.6)
    out['question after'] = w.visibleCount('channelBackupPageLocalQuestion')
    out['switch after'] = w.visibleCount('channelBackupPageSynced')
    st = cbm.load_store(fw.db)
    out['stored after'] = [(p['id'], p['synced']) for p in st['places']]
elif CASE == 'remove_last':
    out['untick'] = w.toggleRow('channelBackupPagePlace', '')
    settle(0.6)
    out['page'] = json.loads(w.measure())
    out['stored'] = stored()
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''


def run(case):
    with tempfile.TemporaryDirectory(prefix='backup-editors-'):
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, case, M3], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=300)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


class TestThePageKeepsItsOwnList(unittest.TestCase):
    """item 1 (B F1 = A N4): the page's state card never hands the page's draft to a sheet"""

    def test_protect_with_the_window_cancelled(self):
        r = run('protect_cancel')
        self.assertEqual((6, 'pressed'), (r['state'], r['press']), r)
        # «Protect» opens the system window from the page itself, the page keeps its list and its rows still save
        self.assertEqual((False, 1, {'placeRows': 1, 'emptyFileRow': 0, 'manualChecked': False}),
                         (r['sheet'], r['creates'], r['page']), r)
        self.assertEqual({'places': ['f1'], 'manual': True}, r['stored after manual'], r)

    def test_protect_with_a_file_chosen(self):
        r = run('protect_file')
        self.assertEqual((False, 1), (r['sheet'], r['creates']), r)
        self.assertEqual((2, ['f1', 'f2']), (r['page']['placeRows'], r['stored']['places']), r)


class TestThePageSavesWhatItMay(unittest.TestCase):
    """item 2 (B F2 = A N5): only a NEW foreign place is held back, and its row says so; everything else is saved"""

    def test_a_new_file_next_to_a_foreign_one(self):
        r = run('foreign_existing')
        self.assertEqual((3, 1), (r['state'], r['creates']), r)
        self.assertEqual(['f1', 'f2'], r['stored']['places'], r)

    def test_a_refused_new_file_is_visible_and_holds_nothing_else_back(self):
        r = run('refused_new')
        self.assertEqual(1, r['creates'], r)
        self.assertEqual(['f1'], r['stored']['places'], r)
        self.assertEqual(2, r['page']['placeRows'], r)
        self.assertIn('This file holds the backup of another wallet. Choose another file.', r['supporting'][1], r)
        self.assertEqual({'places': ['f1'], 'manual': True}, r['stored after manual'], r)

    def test_the_last_tick_can_be_removed(self):
        r = run('remove_last')
        self.assertEqual('toggled', r['untick'], r)
        # BR-375 (design v2 §6.2): the unticked row stays until the page is left — «A file you choose» is not shown
        self.assertEqual(([], 0, 1), (r['stored']['places'], r['page']['emptyFileRow'], r['page']['placeRows']), r)


class TestThePageAsksTheSyncthingQuestion(unittest.TestCase):
    """fix round 2 (review B2 F-B2-1): a file in the phone's memory chosen on the page"""

    def test_no(self):
        r = run('local_no')
        self.assertEqual((6, 'pressed', False), (r['state'], r['press'], r['sheet']), r)
        self.assertEqual((1, 1, ['f1'], 'pressed', 0, 2, [['f1', False], ['f2', False]]),
                         (r['question before'], r['switch before'], r['stored before']['places'], r['answer'],
                          r['question after'], r['switch after'], r['stored after']), r)

    def test_yes(self):
        r = run('local_yes')
        self.assertEqual((1, 'pressed', 0, [['f1', False], ['f2', True]]),
                         (r['question before'], r['answer'], r['question after'], r['stored after']), r)
