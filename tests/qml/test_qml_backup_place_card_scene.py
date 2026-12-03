"""Platurum, BR-375 (track backup-place-card, plan v2): the REAL ChannelBackupPage.qml / ChannelBackupSheet.qml /
BackupPlaceSheet.qml / controls/M3CheckOpenRow.qml over the REAL QEChannelBackup (its draft, its commit into the db) —
the editors cell's stand-in wallet (tests/qml/test_qml_channel_backup_editors.py: a db with a lock, plain documents). The
gestures are real pointer events: touch sequences of QtTest's TestCase on the window (the path a finger takes on
Android), a tap = press + release at one point, a swipe = 20 moves of 120 px up or down.

Cases (each a subprocess, offscreen Qt, the app's Material style, 360 dp; every assertion reads the db, the documents'
records, the draft or what the page draws):
- kinds (П-1, П-4, П-5, П-22): a tap on the CARD of each kind of row — a ticked file place, a place in the cloud, a
  failed (framed) place, the Syncthing row of a file in the phone's memory, «Share manually» unticked and ticked — and on
  the switch of the Syncthing row; what opened, what the db holds after each;
- swipes (П-3): a swipe up and down started on a place's card, on its box, on the Syncthing row and on its switch;
- untick (П-6, П-7): the box of a ticked place → the row stays where it was, unticked; a tap on that row → the same place
  back at its index with its record;
- repick (П-9, plan check M1 = C5): untick f1, then «Add another file» → the system window gives f1's own document → the
  db holds f1 again with its record, and still after the page is left; nothing released;
- sheet (П-15, П-17, П-16 off Android, check A7): the place sheet of a file of another app, of a file in the phone's memory
  (externalstorage), of the cloud place and of a failed place — its rows; live (an error comes while it is open, the row
  is unticked → it closes itself); «Show in the system file window» calls the documents' show() with the place's URI and
  nothing else; the sheet changes no draft and no edit (the edit generation, bumped by beginEdit / cancelEdit, unchanged);
- stack (П-18): the sheet of places with f1 unticked (held) → the place sheet of f2 over it → the place sheet closed: the
  sheet of places still open, f1 still held; «Done» applies the untick;
- retick (П-7 in the sheet; review round 1): in the sheet of places f1 is unticked by its box, then ticked again — by its
  box in one run, by its card in another — the row ticked at its index, no place sheet opened; «Done» keeps f1's stored
  record unchanged and releases nothing;
- fits, at the phone's font scale 1.0 / 1.5 / 3.0 (П-19): this track's surfaces — the column of the place rows, «Share
  manually», the place sheet of the failed place and of the file in the phone's memory — no drawn text truncated or past
  the window, the box at least 48 x 48 (design v2 §3), the amber frame inside its block and clear of every text of the
  block; the measure is asserted to have seen each surface. The rest of the page is the fits / press cells' (at ×3 two
  base texts of the page are cut — the section header and «Share the backup»'s second line: reported, not this track's).
Expected values are literals typed here from design v2 §5 / §8 (EN).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

T_UNTICKED = 'Not used · tick to use it again'
T_FOLDER_UNKNOWN = 'Android gave the wallet access to this one file only, so the wallet cannot see the name of its folder.'
T_CLOUD_FOLDER = ('A hidden folder of the app in Google Drive. The Drive app does not show it; the wallet finds it when '
                  'you restore from Google Drive, also on a new phone with the same Google account.')
T_CLOUD_WHERE = 'Google Drive · hidden app folder'
T_NOT_YET = 'Not yet'
URI_EXT = ('content://com.android.externalstorage.documents/document/primary%3ASyncthing%2Fwallet%2F'
           'platurum-channels-1a2b3c4d5e6f.txt')

_SCRIPT = r'''
import copy, json, os, sys, tempfile, threading, time, types
sys.path.insert(0, os.getcwd())
CASE, M3DIR, SCALE = sys.argv[1], sys.argv[2], float(sys.argv[3])
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSlot, QCoreApplication, QEvent
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum.simple_config import SimpleConfig
from electrum.lnworker import LNWallet
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qesaf

tmp = tempfile.mkdtemp(prefix='place-card-')


class Dummy(QObject):
    pass


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return SCALE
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
    read_channel_backup_place = LNWallet.read_channel_backup_place
    def channel_backups_are_private(self): return True
    def wallet_channel_backup_records(self): return []
    def _channel_backup_key(self, password=None): return b'k' * 32


class FakeWallet:
    def __init__(self): self.db = DB(); self.lnworker = LW(); self.storage = None
    def save_db(self): pass


class Docs(qesaf.PlainDocuments):
    """plain documents; a content URI can be shown (as on Android), its show() is recorded"""
    def can_show(self, uri): return uri.startswith('content://')


CID = b'\x01' * 32
H = b'\x11' * 32
TS = 1764700860
def uri_of(name): return qesaf.PlainDocuments.uri_for(os.path.join(tmp, name))
for n in ('mine.txt', 'local.txt', 'failed.txt'):
    open(os.path.join(tmp, n), 'wb').close()
W = dict(written_hash=H.hex(), written_seq=1, written_ts=TS, written_ids=[CID.hex()])
f1 = dict(cbm.PLACE_DEFAULTS, id='f1', name='mine.txt', uri=uri_of('mine.txt'), provider='Nextcloud', **W)
f2 = dict(cbm.PLACE_DEFAULTS, id='f2', name='local.txt', uri=uri_of('local.txt'), provider='Files', local=True,
          synced=True, **W)
f3 = dict(cbm.PLACE_DEFAULTS, id='f3', name='platurum-channels-1a2b3c4d5e6f.txt', uri='drive:0123abcd', **W)
f4 = dict(cbm.PLACE_DEFAULTS, id='f4', name='platurum-channels-1a2b3c4d5e6f.txt', uri=%(ext)r, provider='Files',
          local=True, synced=True, **W)
f5 = dict(cbm.PLACE_DEFAULTS, id='f5', name='failed.txt', uri=uri_of('failed.txt'), provider='Nextcloud', error='gone',
          error_ts=TS, **W)
fw = FakeWallet()
fw.db.put(cbm.STORE_KEY, dict(cbm.default_store(), places=[f1, f2, f3, f4, f5], manual=False))
docs = Docs(tmp)
backup = cbm.QEChannelBackup(fw, documents=docs, daemon_lookup=lambda: None, start=False)
backup._package = cbm.Package(H, frozenset([CID]), frozenset(), frozenset([CID]), 1, static_hash=H, states={})
backup._verified = {'f1', 'f2', 'f3', 'f4', 'f5'}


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
    property var routes: QtObject { property url channelBackup: ''; property url channelBackupRestore: '' }
    function pushPage(u) {}
    function pushPageOnRoot(u) {}
    Loader { id: pageLoader; anchors.fill: parent; active: %(page)s; sourceComponent: Component { ChannelBackupPage {} } }
    TestCase { id: tc; when: false; name: 'gestures' }
    property var _sheet: null
    function walk(item, fn, seen) {
        seen = seen || []
        if (!item || seen.indexOf(item) >= 0) return
        seen.push(item)
        fn(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) walk(kids[i], fn, seen)
        if (item.contentItem && item.contentItem !== item) walk(item.contentItem, fn, seen)
    }
    function roots() { var r = [app.contentItem, app.overlay]; if (_sheet) r.push(_sheet.contentItem.parent); return r }
    function findAll(name, pred) {
        var out = []
        var rs = roots()
        for (var i = 0; i < rs.length; i++)
            walk(rs[i], function(it) { if (it.objectName === name && it.visible && (!pred || pred(it))) out.push(it) })
        return out
    }
    function find(name, pred) { var a = findAll(name, pred); return a.length ? a[0] : null }
    function placeRow(id) {
        // the row of a place: its delegate's modelData id (the row's parent ColumnLayout holds modelData)
        return find('channelBackupPagePlace', function(it) { return it.parent && it.parent.modelData && it.parent.modelData.id === id })
            || find('channelBackupPlaceRow', function(it) { return it.parent && it.parent.modelData && it.parent.modelData.id === id })
    }
    function syncedRowOf(id) {
        return find('channelBackupPageSynced', function(it) { return it.parent && it.parent.modelData && it.parent.modelData.id === id })
    }
    function flick() {
        var f = null
        walk(pageLoader.item, function(it) { if (!f && it.contentY !== undefined && it.contentHeight !== undefined) f = it })
        return f
    }
    // bring the item into the middle of the window (the page scrolls), then its point (fx, fy as fractions) in window coords
    function pointOf(item, fx, fy) {
        var fl = flick()
        if (fl && pageLoader.item && item && isAncestor(fl, item)) {
            var y = item.mapToItem(fl.contentItem, 0, 0).y
            fl.contentY = Math.max(0, Math.min(fl.contentHeight - fl.height, y - fl.height / 2 + item.height / 2))
        }
        var p = item.mapToItem(app.contentItem, item.width * fx, item.height * fy)
        return { x: p.x, y: p.y }
    }
    function isAncestor(a, item) { for (var p = item; p; p = p.parent) if (p === a) return true; return false }
    function gesture(item, fx, fy, dy) {
        var target = app.contentItem
        var p = pointOf(item, fx, fy)
        tc.wait(30)
        var s = tc.touchEvent(target)
        s.press(0, target, p.x, p.y); s.commit()
        for (var i = 1; i <= 20 && dy !== 0; i++) {
            tc.wait(8)
            s = tc.touchEvent(target); s.move(0, target, p.x, p.y + dy * i / 20); s.commit()
        }
        s = tc.touchEvent(target); s.release(0, target, p.x, p.y + dy); s.commit()
        tc.wait(200)
    }
    function tapRow(id) { var r = placeRow(id); if (!r) return 'no row'; gesture(r, 0.3, 0.5, 0); return 'tapped' }
    function tapBox(id) { var r = placeRow(id); if (!r || !r.trailingItem) return 'no box'; gesture(r.trailingItem, 0.5, 0.5, 0); return 'tapped' }
    function swipeRow(id, dy) { var r = placeRow(id); if (!r) return 'no row'; gesture(r, 0.3, 0.5, dy); return 'swiped' }
    function swipeBox(id, dy) { var r = placeRow(id); if (!r) return 'no box'; gesture(r.trailingItem, 0.5, 0.5, dy); return 'swiped' }
    function tapSyncedRow(id, dy) { var r = syncedRowOf(id); if (!r) return 'no row'; gesture(r, 0.3, 0.5, dy || 0); return 'tapped' }
    function tapSyncedSwitch(id, dy) { var r = syncedRowOf(id); if (!r || !r.trailingItem) return 'no switch'; gesture(r.trailingItem, 0.5, 0.5, dy || 0); return 'tapped' }
    function tapManual(onBox) { var r = find('channelBackupPageManual'); if (!r) return 'no row'; gesture(onBox ? r.trailingItem : r, onBox ? 0.5 : 0.3, 0.5, 0); return 'tapped' }
    function pressItem(name) { var r = find(name); if (!r) return 'no item'; r.clicked(); return 'pressed' }
    function inSheet(s, name) { var o = null; walk(s.contentItem, function(it) { if (!o && it.objectName === name) o = it }); return o }
    function pressInSheet(s, name) { var o = inSheet(s, name); if (!o || !o.visible) return 'no row'; o.clicked(); return 'pressed' }
    function sheetRows(s) {
        if (!s) return JSON.stringify(null)
        function shown(name) {
            var o = inSheet(s, name)
            if (!o || !o.visible) return null
            if (o.label !== undefined) return o.label + ': ' + o.text
            if (o.headline !== undefined) return '' + o.headline
            return '' + o.text
        }
        var buttons = 0
        walk(s.contentItem, function(it) { if (it.visible && it.variant !== undefined && it.text !== undefined) buttons++ })
        return JSON.stringify({ id: s.placeId, title: '' + s.title, where: shown('backupPlaceWhere'), folder: shown('backupPlaceFolder'),
                                unknown: shown('backupPlaceFolderUnknown'), file: shown('backupPlaceFile'),
                                last: shown('backupPlaceLastWritten'), trouble: shown('backupPlaceTrouble'),
                                show: shown('backupPlaceShow'), hint: shown('backupPlaceHint'), buttons: buttons })
    }
    function rowView(id) {
        var r = placeRow(id)
        if (!r) return 'null'
        var frame = null
        walk(r.parent.parent, function(it) { if (!frame && (it.objectName === 'channelBackupPagePlaceFrame' || it.objectName === 'channelBackupPlaceFrame')) frame = it })
        return JSON.stringify({ checked: r.checked, supporting: '' + r.supporting, framed: frame ? frame.visible : null,
                 icon: (function() { var i = null; walk(r, function(it) { if (!i && it.objectName === 'checkOpenRowIcon') i = it }); return i ? '' + i.iconName : null })() })
    }
    function rowsView() {
        var out = []
        findAll('channelBackupPagePlace').concat(findAll('channelBackupPlaceRow')).forEach(function(r) {
            out.push(r.parent.modelData.id + ':' + (r.checked ? 'on' : 'off'))
        })
        return JSON.stringify(out)
    }
    function openPlacesSheet() {
        var c = Qt.createComponent(Qt.resolvedUrl('ChannelBackupSheet.qml'))
        _sheet = c.createObject(app, { backup: Daemon.currentWallet.channelBackup })
        _sheet.open()
        return _sheet ? 'open' : 'none'
    }
    function placesSheetOpen() { return _sheet !== null && _sheet.visible === true }
    function pressDone() { var d = null; walk(_sheet.footer, function(it) { if (!d && it.objectName === 'channelBackupDone') d = it }); if (!d) return 'no done'; d.clicked(); return 'pressed' }
    // П-19: drawn texts, the boxes, the frames — of this track's surfaces: the column of the place rows, «Share manually»
    // and the place sheet (title included); the rest of the page is measured by the fits / press cells
    function fits(sheet) {
        var out = { cut: [], boxes: [], frames: [], seen: [] }
        var rs = [find('channelBackupPageFileRows'), find('channelBackupPageManual')]
        if (sheet) rs.push(sheet.contentItem.parent)
        rs.forEach(function(rt) {
            walk(rt, function(c) {
                if (!c.visible || c.width <= 0 || c.height <= 0) return
                if (c.lineCount !== undefined && c.text !== undefined && ('' + c.text) !== '') {
                    var p = c.mapToItem(null, 0, 0)
                    out.seen.push(('' + c.text).slice(0, 40))
                    if (c.truncated === true || p.x < -0.5 || p.x + c.width > app.width + 0.5)
                        out.cut.push(('' + c.text).slice(0, 50))
                }
                if (c.objectName === 'checkOpenRowBox') out.boxes.push([Math.round(c.width), Math.round(c.height)])
                if (c.objectName === 'channelBackupPagePlaceFrame' && c.visible) {
                    var block = c.parent, inner = { x: c.x + c.border.width, y: c.y + c.border.width,
                                                    r: c.x + c.width - c.border.width, b: c.y + c.height - c.border.width }
                    var clash = []
                    walk(block, function(t) {
                        if (t === c || !t.visible || t.lineCount === undefined || t.text === undefined || ('' + t.text) === '') return
                        var q = t.mapToItem(block, 0, 0)
                        if (q.x < inner.x || q.y < inner.y || q.x + t.width > inner.r || q.y + t.height > inner.b) clash.push(('' + t.text).slice(0, 30))
                    })
                    out.frames.push({ inside: c.x >= 0 && c.y >= 0 && c.x + c.width <= block.width && c.y + c.height <= block.height,
                                      clash: clash })
                }
            })
        })
        return JSON.stringify(out)
    }
}
"""
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport QtTest\nimport "%%s"\nimport "%%s"\n'
       %% (QUrl.fromLocalFile(M3DIR).toString(), QUrl.fromLocalFile(os.path.join(M3DIR, 'controls')).toString())
       + SCENE)
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(M3DIR, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)


def settle(s=0.4):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)


def stored():
    st = cbm.load_store(fw.db)
    return {'places': [(p['id'], p['written_hash'], p['synced']) for p in st['places']], 'manual': st['manual']}


def place_sheets():
    return [s for s in w.findChildren(QObject, 'backupPlaceSheet') if s.property('visible')]


def sheet_ids():
    return [s.property('placeId') for s in place_sheets()]


def close_sheets():
    from PyQt6.QtCore import QMetaObject
    for s in place_sheets():
        QMetaObject.invokeMethod(s, 'closeNow')


def sheet_rows():
    s = place_sheets()
    return json.loads(call('sheetRows', s[-1] if s else None))


def call(name, *a):
    from PyQt6.QtCore import QMetaObject, Q_RETURN_ARG, Q_ARG
    args = [Q_ARG('QVariant', x) for x in a]
    return QMetaObject.invokeMethod(w, name, Q_RETURN_ARG('QVariant'), *args)


out = {'case': CASE}
settle(0.8)
if CASE == 'kinds':
    out['stored0'] = stored()
    for key, fn, a in (('file', 'tapRow', ('f1',)), ('cloud', 'tapRow', ('f3',)), ('failed', 'tapRow', ('f5',)),
                       ('syncedRow', 'tapSyncedRow', ('f2', 0))):
        out[key] = call(fn, *a)
        settle()
        out[key + 'Sheets'] = sheet_ids()
        out[key + 'Stored'] = stored()
        close_sheets()
        settle(0.4)
    out['framed'] = {pid: json.loads(call('rowView', pid)) for pid in ('f1', 'f3', 'f5')}
    out['syncedSwitch'] = call('tapSyncedSwitch', 'f2', 0)
    settle()
    out['syncedSwitchStored'] = stored()
    out['manualOff'] = call('tapManual', False)
    settle()
    out['manualOffStored'] = stored()['manual']
    out['manualOn'] = call('tapManual', False)    # (with a package to share, the «Share the backup» window opens)
    settle()
    out['manualOnStored'] = stored()['manual']
elif CASE == 'swipes':
    out['stored0'] = stored()
    got = []
    for fn, a in (('swipeRow', 'f1'), ('swipeBox', 'f1'), ('tapSyncedRow', 'f2'), ('tapSyncedSwitch', 'f2')):
        for dy in (-120, 120):
            got.append(call(fn, a, dy))
            settle(0.3)
    out['gestures'] = got
    out['sheets'] = sheet_ids()
    out['stored'] = stored()
elif CASE == 'untick':
    out['rows0'] = json.loads(call('rowsView'))
    out['box'] = call('tapBox', 'f1')
    settle()
    out['rows1'] = json.loads(call('rowsView'))
    out['row1'] = json.loads(call('rowView', 'f1'))
    out['stored1'] = stored()
    out['released1'] = list(docs.released)
    out['back'] = call('tapRow', 'f1')
    settle()
    out['rows2'] = json.loads(call('rowsView'))
    out['stored2'] = stored()
    out['sheets2'] = sheet_ids()
elif CASE == 'repick':
    out['box'] = call('tapBox', 'f1')
    settle()
    out['stored1'] = [p[0] for p in stored()['places']]
    docs.next_create = lambda name: f1['uri']   # the system window gives f1's own document
    out['add'] = call('pressItem', 'channelBackupPageAddFile')
    settle(0.8)
    out['stored2'] = stored()
    backup.cancelEdit()                         # the page is left
    out['stored3'] = stored()
    out['released'] = list(docs.released)
    out['persisted'] = sorted(docs.persisted)
elif CASE == 'sheet':
    gen0, draft0 = backup._edit_gen, backup._draft
    out['sheets'] = {}
    for pid in ('f1', 'f4', 'f3', 'f5'):
        call('tapRow', pid)
        settle()
        out['sheets'][pid] = sheet_rows()
        out['status_' + pid] = next(r['status'] for r in backup.draftPlaces if r['id'] == pid)
        if pid == 'f4':
            out['show'] = call('pressInSheet', place_sheets()[-1], 'backupPlaceShow')
            settle()
        close_sheets()
        settle(0.4)
    out['shown'] = list(docs.shown)
    out['persisted'] = sorted(docs.persisted)
    out['gen'] = (backup._edit_gen == gen0, backup._draft is draft0)
    out['stored'] = stored()
    # live: an error comes while the sheet is open, then the row is unticked
    call('tapRow', 'f1')
    settle()
    out['liveBefore'] = sheet_rows()['trouble']
    def fn(st):
        for p in st['places']:
            if p['id'] == 'f1':
                p['error'] = 'no_access'
    backup._update(fn)
    backup._signal()
    settle()
    out['liveAfter'] = sheet_rows()['trouble']
    out['liveRowStatus'] = next(r['status'] for r in backup.draftPlaces if r['id'] == 'f1')
    backup.removeDraftPlace('f1')
    backup.commitIfValid()
    settle(0.6)
    out['liveSheets'] = sheet_ids()
elif CASE == 'stack':
    out['open'] = call('openPlacesSheet')
    settle(0.8)
    out['box'] = call('tapBox', 'f1')
    settle()
    out['card'] = call('tapRow', 'f2')
    settle()
    out['sheets'] = sheet_ids()
    close_sheets()                              # back closes the top window only (the place sheet)
    settle(0.6)
    out['after'] = (sheet_ids(), call('placesSheetOpen'), json.loads(call('rowsView')))
    out['stored1'] = [p[0] for p in stored()['places']]
    out['done'] = call('pressDone')
    settle(0.6)
    out['stored2'] = [p[0] for p in stored()['places']]
elif CASE in ('retickBox', 'retickCard'):
    record0 = next(p for p in cbm.load_store(fw.db)['places'] if p['id'] == 'f1')
    out['open'] = call('openPlacesSheet')
    settle(0.8)
    out['untick'] = call('tapBox', 'f1')
    settle()
    out['rows1'] = json.loads(call('rowsView'))
    out['back'] = call('tapBox' if CASE == 'retickBox' else 'tapRow', 'f1')
    settle()
    out['rows2'] = json.loads(call('rowsView'))
    out['sheets2'] = sheet_ids()
    out['done'] = call('pressDone')
    settle(0.6)
    out['stored'] = stored()
    out['same'] = [p == record0 for p in cbm.load_store(fw.db)['places'] if p['id'] == 'f1']
    out['released'] = list(docs.released)
elif CASE == 'fits':
    out['page'] = json.loads(call('fits', None))
    call('tapRow', 'f5')
    settle(0.8)
    out['sheet5'] = json.loads(call('fits', place_sheets()[-1]))
    close_sheets()
    settle(0.4)
    call('tapRow', 'f4')
    settle(0.8)
    out['sheet4'] = json.loads(call('fits', place_sheets()[-1]))
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''


def run(case, scale=1.0):
    script = _SCRIPT % {'ext': URI_EXT, 'page': 'false' if case in ('stack', 'retickBox', 'retickCard') else 'true'}
    with tempfile.TemporaryDirectory(prefix='place-card-'):
        proc = subprocess.run([sys.executable, '-c', script, case, M3, str(scale)], capture_output=True, text=True,
                              cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM='offscreen',
                                                 QT_QUICK_CONTROLS_STYLE='Material'), timeout=300)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    r = json.loads(line[5:])
    if 'error' in r:
        raise AssertionError(r['error'])
    return r


H = '11' * 32
PLACES0 = [('f1', H, None), ('f2', H, True), ('f3', H, None), ('f4', H, True), ('f5', H, None)]


class TestACardTapNeverRemoves(unittest.TestCase):

    def test_the_card_of_each_kind(self):  # П-1, П-4, П-5, П-22 (the other switch rows: test_qml_swipe_rows)
        r = run('kinds')
        s0 = {'places': PLACES0, 'manual': False}
        self.assertEqual(s0, {'places': [tuple(p) for p in r['stored0']['places']], 'manual': r['stored0']['manual']})
        got = {k: (r[k], r[k + 'Sheets'], [tuple(p) for p in r[k + 'Stored']['places']]) for k in
               ('file', 'cloud', 'failed', 'syncedRow')}
        self.assertEqual({'file': ('tapped', ['f1'], PLACES0), 'cloud': ('tapped', ['f3'], PLACES0),
                          'failed': ('tapped', ['f5'], PLACES0), 'syncedRow': ('tapped', ['f2'], PLACES0)}, got)
        # «Share manually»: unticked, a tap on the card ticks it; ticked, a tap on the card never unticks it
        self.assertEqual(('tapped', True, 'tapped', True),
                         (r['manualOff'], r['manualOffStored'], r['manualOn'], r['manualOnStored']))
        # the Syncthing switch itself still changes the answer at once
        self.assertEqual(('tapped', ('f2', H, False)),
                         (r['syncedSwitch'], tuple(r['syncedSwitchStored']['places'][1])))
        # the frame and the warning icon only on the failed place
        self.assertEqual({'f1': (False, 'save'), 'f3': (False, 'cloud'), 'f5': (True, 'warning')},
                         {k: (v['framed'], v['icon']) for k, v in r['framed'].items()})

    def test_swipes_change_nothing(self):  # П-3
        r = run('swipes')
        self.assertEqual((['swiped'] * 4 + ['tapped'] * 4, [], PLACES0),
                         (r['gestures'], r['sheets'], [tuple(p) for p in r['stored']['places']]))


class TestUntickAndReturn(unittest.TestCase):

    def test_the_box_unticks_the_row_stays_the_card_brings_it_back(self):  # П-6, П-7
        r = run('untick')
        self.assertEqual(['f1:on', 'f2:on', 'f3:on', 'f4:on', 'f5:on'], r['rows0'])
        self.assertEqual((['f1:off', 'f2:on', 'f3:on', 'f4:on', 'f5:on'], False, T_UNTICKED, PLACES0[1:], []),
                         (r['rows1'], r['row1']['checked'], r['row1']['supporting'].split(' · ', 1)[1],
                          [tuple(p) for p in r['stored1']['places']], r['released1']))
        self.assertEqual((['f1:on', 'f2:on', 'f3:on', 'f4:on', 'f5:on'], PLACES0, []),
                         (r['rows2'], [tuple(p) for p in r['stored2']['places']], r['sheets2']))

    def test_the_same_document_from_the_window_is_the_same_place(self):  # П-9, plan check M1 (C5)
        r = run('repick')
        self.assertEqual(('tapped', ['f2', 'f3', 'f4', 'f5'], 'pressed'), (r['box'], r['stored1'], r['add']))
        self.assertEqual((PLACES0, PLACES0, [], []),
                         ([tuple(p) for p in r['stored2']['places']], [tuple(p) for p in r['stored3']['places']],
                          r['released'], r['persisted']))


class TestThePlaceSheet(unittest.TestCase):

    def test_what_it_shows_and_that_it_changes_nothing(self):  # П-15, П-16 (off Android), П-17, check A7
        r = run('sheet')
        s = r['sheets']
        self.assertEqual({'where': 'Where: Nextcloud', 'folder': None, 'unknown': T_FOLDER_UNKNOWN,
                          'file': 'File: mine.txt', 'show': None, 'trouble': None, 'buttons': 0},
                         {k: s['f1'][k] for k in ('where', 'folder', 'unknown', 'file', 'show', 'trouble', 'buttons')})
        self.assertEqual({'where': 'Where: Phone memory', 'folder': 'Folder: Phone memory / Syncthing / wallet',
                          'unknown': None, 'show': 'Show in the system file window', 'buttons': 0},
                         {k: s['f4'][k] for k in ('where', 'folder', 'unknown', 'show', 'buttons')})
        self.assertEqual({'where': 'Where: ' + T_CLOUD_WHERE, 'folder': 'Folder: ' + T_CLOUD_FOLDER, 'unknown': None,
                          'show': None, 'buttons': 0},
                         {k: s['f3'][k] for k in ('where', 'folder', 'unknown', 'show', 'buttons')})
        self.assertEqual((r['status_f5'], 0), (s['f5']['trouble'], s['f5']['buttons']))
        self.assertEqual(('Where the backup is kept', 'To stop keeping the backup here, clear its tick in the list. '
                          'The file itself is not deleted.'), (s['f1']['title'], s['f1']['hint']))
        self.assertEqual(('pressed', [URI_EXT], [], [True, True], PLACES0),
                         (r['show'], r['shown'], r['persisted'], r['gen'], [tuple(p) for p in r['stored']['places']]))
        self.assertEqual((None, r['liveRowStatus'], []), (r['liveBefore'], r['liveAfter'], r['liveSheets']))

    def test_over_the_sheet_of_places(self):  # П-18
        r = run('stack')
        self.assertEqual(('open', 'tapped', 'tapped', ['f2']), (r['open'], r['box'], r['card'], r['sheets']))
        self.assertEqual(([], True, ['f1:off', 'f2:on', 'f3:on', 'f4:on', 'f5:on']),
                         (r['after'][0], r['after'][1], r['after'][2]))
        self.assertEqual((['f1', 'f2', 'f3', 'f4', 'f5'], 'pressed', ['f2', 'f3', 'f4', 'f5']),
                         (r['stored1'], r['done'], r['stored2']))


class TestTheSheetTicksBack(unittest.TestCase):
    maxDiff = None

    def test_an_unticked_place_comes_back_by_its_box_and_by_its_card(self):  # design v2 §2.2, §3, П-7 (the sheet)
        got = {}
        for case in ('retickBox', 'retickCard'):
            r = run(case)
            got[case] = (r['open'], r['untick'], r['rows1'], r['back'], r['rows2'], r['sheets2'], r['done'],
                         [tuple(p) for p in r['stored']['places']], r['same'], r['released'])
        unticked = ['f1:off', 'f2:on', 'f3:on', 'f4:on', 'f5:on']
        ticked = ['f1:on', 'f2:on', 'f3:on', 'f4:on', 'f5:on']
        # ticked again at its index, no place sheet opened; «Done» keeps f1's stored record as it was, releases nothing
        want = ('open', 'tapped', unticked, 'tapped', ticked, [], 'pressed', PLACES0, [True], [])
        self.assertEqual({'retickBox': want, 'retickCard': want}, got)


class TestItFits(unittest.TestCase):
    maxDiff = None

    def test_360_dp_at_three_font_scales(self):  # П-19 (font scale of the phone 1.0 / 1.5 / 3.0)
        got, seen = {}, {}
        for scale in (1.0, 1.5, 3.0):
            r = run('fits', scale)
            seen[scale] = ('Where the backup is kept' in r['sheet5']['seen'],
                           'Show in the system file window' in r['sheet4']['seen'], 'Share manually' in r['page']['seen'])
            got[scale] = {k: (r[k]['cut'], sorted(set(min(b) >= 48 for b in r[k]['boxes'])),
                              [(f['inside'], f['clash']) for f in r[k]['frames']]) for k in ('page', 'sheet5', 'sheet4')}
        want = {k: ([], [True], [(True, [])]) for k in ('page', 'sheet5', 'sheet4')}  # the page's rows are measured each time
        self.assertEqual({1.0: want, 1.5: want, 3.0: want}, got)
        self.assertEqual({1.0: (True,) * 3, 1.5: (True,) * 3, 3.0: (True,) * 3}, seen)  # the measures saw the surfaces
