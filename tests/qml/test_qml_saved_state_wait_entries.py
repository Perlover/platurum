"""Platurum, track state-restore-ui-2 (BR-302), fix round 1 (review B B1, B8): the person's ENTRY points of the wait,
PRESSED in the REAL QML files on a 360 dp window (offscreen, Material + Roboto, the real QEConfig):
- the restore page (`ChannelBackupRestorePage.qml` whole): the backup-files section shown on a LATER visit (phase
  «find», B1); «Remove from the list» of a row nothing depends on → the slot at once; of a row a closing depends on → the
  confirm first, «Cancel» removes nothing, «Remove from the list» removes it; «Add the backup file» → the file picker
  slot; the end of a request batch (`requestsDone` with one group) → the sheet of the three choices exists with that group;
- the close window (`CloseChannelDialog.qml` whole): its object's `savedStateOffered` → the sheet exists for that channel;
- the channel page: the deadline block and the page's own `openSavedStateChoice()` cut from `ChannelDetailsPage.qml` as
  text (linter part), its «Close now» → the sheet exists; «Do not close by itself» → the object's cancel slot, once.
Stand-ins (registered under the product's QML names): ChannelBackupRestore, ChannelDetails, SavedStateChoice — they record
the calls; the sheet file itself is the product's. Prints one JSON line; the cells assert what it saw."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .test_qml_close_from_state_scene import _SCRIPT as _CLOSE_SCRIPT, _enclosing, _block_from, M3, ROOT

_HEAD = _CLOSE_SCRIPT.split("app = QGuiApplication(sys.argv[:1])")[0]  # AppController, FX, Daemon, Details, LIVE, STATE

_SCRIPT = _HEAD + r'''
from electrum.gui.qml.qetypes import QEAmount as _QEAmount
CALLS = []
RESTORES, CHOICES = [], []
DEP_TEXT = 'This file cannot be read now: while it is in the list, the wallet does not close the channel by itself.'

class Restore(QObject):
    changed = pyqtSignal()
    walletChanged = pyqtSignal()
    requestsDone = pyqtSignal()
    authRequired = pyqtSignal([str, str], arguments=['method', 'authMessage'])
    def __init__(self, parent=None):
        super().__init__(parent)
        self._w = None
        self.groups = []
        RESTORES.append(self)
    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self): return self._w
    @wallet.setter
    def wallet(self, w): self._w = w
    phase = pyqtProperty(str, lambda self: 'find', notify=changed)  # a LATER visit: nothing added in this one
    stepDone = pyqtProperty(bool, lambda self: True, notify=changed)
    sourceError = pyqtProperty(str, lambda self: '', notify=changed)
    busy = pyqtProperty(bool, lambda self: False, notify=changed)
    summary = pyqtProperty('QVariantList', lambda self: [], notify=changed)
    foundTitle = pyqtProperty(str, lambda self: '', notify=changed)
    channels = pyqtProperty('QVariantList', lambda self: [], notify=changed)
    otherNode = pyqtProperty(bool, lambda self: False, notify=changed)
    requestCount = pyqtProperty(int, lambda self: 0, notify=changed)
    buttonText = pyqtProperty(str, lambda self: '', notify=changed)
    confirmTitle = pyqtProperty(str, lambda self: '', notify=changed)
    confirmText = pyqtProperty(str, lambda self: '', notify=changed)
    waiting = pyqtProperty(bool, lambda self: True, notify=changed)
    sourcesShown = pyqtProperty(bool, lambda self: True, notify=changed)
    @pyqtProperty('QVariantList', notify=changed)
    def sources(self):
        return [{'uri': 'file://a', 'name': 'a.txt', 'read': 'Read', 'depends': False, 'dependsText': ''},
                {'uri': 'file://z', 'name': 'z.txt', 'read': 'Could not be read', 'depends': True, 'dependsText': DEP_TEXT}]
    @pyqtProperty('QVariantList', notify=changed)
    def choiceGroups(self): return self.groups
    @pyqtSlot(str)
    def forgetSource(self, uri): CALLS.append('forget:' + uri)
    @pyqtSlot()
    def pickFile(self): CALLS.append('pickFile')
    @pyqtSlot(str)
    def addText(self, t): CALLS.append('addText')
    @pyqtSlot(str)
    def openPlace(self, p): pass
    @pyqtSlot()
    def later(self): pass
    @pyqtSlot()
    def stop(self): pass
    @pyqtSlot()
    def requestClose(self): CALLS.append('requestClose')
    @pyqtSlot()
    def refresh(self): pass
    @pyqtSlot()
    def authProceed(self): pass

class Choice(QObject):
    changed = pyqtSignal()
    authRequired = pyqtSignal([str, str], arguments=['method', 'authMessage'])
    def __init__(self, parent=None):
        super().__init__(parent)
        self.args = None
        self._amount = _QEAmount(amount_sat=1336115)
        CHOICES.append(self)
    @pyqtSlot(QVariant, 'QVariantList', float)
    def setup(self, wallet, cids, since):
        self.args = (list(cids), since)
        self.changed.emit()
    for _n, _t, _v in (('shown', bool, True), ('canChoose', bool, True), ('canWait1d', bool, True),
                       ('canWait7d', bool, True), ('busy', bool, False), ('done', bool, False),
                       ('amountShown', bool, True), ('mode', str, 'choose'), ('title', str, 'Kestrel does not answer'),
                       ('lead', str, 'Choose when:'), ('line', str, ''), ('warning', str, 'This copy was saved.'),
                       ('f5', str, 'F5'), ('proxyLine', str, ''), ('waitText', str, 'Wait text'),
                       ('busyText', str, ''), ('delay', str, 'in about 7 days')):
        locals()[_n] = pyqtProperty(_t, (lambda v: (lambda self: v))(_v), notify=changed)
    rows = pyqtProperty('QVariantList', lambda self: [{'name': '104x1x0', 'saved': 'State saved', 'reason': ''}],
                        notify=changed)
    results = pyqtProperty('QVariantList', lambda self: [], notify=changed)
    @pyqtProperty(_QEAmount, notify=changed)
    def amount(self): return self._amount
    @pyqtSlot()
    def refresh(self): pass
    @pyqtSlot(str)
    def wait(self, k): CALLS.append('wait:' + k)
    @pyqtSlot()
    def closeNow(self): CALLS.append('closeNow')
    @pyqtSlot()
    def authProceed(self): pass

class PageDetails(QObject):
    changed = pyqtSignal()
    def __init__(self, parent=None):
        super().__init__(parent)
        self.line = 'We will close the channel ourselves in about 2 hours (2026-11-30 16:44) if Kestrel does not answer.'
    isBackup = pyqtProperty(bool, lambda self: True, notify=changed)
    backupRequestState = pyqtProperty(str, lambda self: '', notify=changed)
    backupOfflineText = pyqtProperty(str, lambda self: '', notify=changed)
    canRequestForceClose = pyqtProperty(bool, lambda self: True, notify=changed)
    fromStateProgress = pyqtProperty(str, lambda self: '', notify=changed)
    fromStateDeadline = pyqtProperty(str, lambda self: self.line, notify=changed)
    @pyqtSlot()
    def refreshDeadline(self): pass
    @pyqtSlot()
    def cancelSavedStateChoice(self): CALLS.append('cancelSavedStateChoice')

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Details, 'org.electrum', 1, 0, 'ChannelDetails')
qmlRegisterType(Restore, 'org.electrum', 1, 0, 'ChannelBackupRestore')
qmlRegisterType(Choice, 'org.electrum', 1, 0, 'SavedStateChoice')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
qeconfig = QEConfig(config)
engine = QQmlEngine()
ctx = engine.rootContext()
appcontroller, daemon = AppController(), Daemon()
pagedetails = PageDetails()
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('FixedFont', 'monospace')
ctx.setContextProperty('QRIP', None)
ctx.setContextProperty('pageDetails', pagedetails)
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

def settle(s=0.4):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

from PyQt6.QtCore import QMetaObject

def objs(name):
    return list(w.findAllNamed(name).toVariant()) if hasattr(w.findAllNamed(name), 'toVariant') else list(w.findAllNamed(name))

def count(name):
    return int(w.countVisible(name))

def press(name, index=0):
    r = w.pressNamed(name, index)
    settle()
    return r

def sheets():
    return [c.args for c in CHOICES if c.args is not None]

def open_sheets():
    return [o for o in w.findChildren(QObject, 'savedStateChoiceSheet') if o.property('visible')]

def close_sheets():
    for o in open_sheets():
        QMetaObject.invokeMethod(o, 'close')
    settle(0.6)
    out.setdefault('open_after_close', []).append(len(open_sheets()))

out = {}
# --- the restore page, a later visit ---
w.openRestore()
settle()
out['b1_section_visible'] = count('channelBackupRestoreFiles') == 1
out['b1_rows'] = count('channelBackupRestoreFileRow')
CALLS.clear()
out['remove_a'] = press('channelBackupRestoreFileRemove', 0)
out['calls_remove_a'] = list(CALLS); CALLS.clear()
out['remove_z'] = press('channelBackupRestoreFileRemove', 1)
out['calls_remove_z_before_confirm'] = list(CALLS)
out['confirm_shown'] = count('channelBackupRestoreRemoveGo')
out['cancel'] = w.cancelConfirm(); settle(0.6)
out['calls_after_cancel'] = list(CALLS)
out['confirm_after_cancel'] = count('channelBackupRestoreRemoveGo')
press('channelBackupRestoreFileRemove', 1)
out['confirm_go'] = press('channelBackupRestoreRemoveGo')
out['calls_after_go'] = list(CALLS); CALLS.clear()
out['add'] = press('channelBackupRestoreFileAdd')
out['calls_add'] = list(CALLS); CALLS.clear()
# the end of a batch with one silent node
n0 = len(sheets())
RESTORES[-1].groups = [{'cids': ['11' * 32, '22' * 32], 'since': 1234.5}]
RESTORES[-1].requestsDone.emit()
settle(0.8)
out['batch_sheets'] = sheets()[n0:]
close_sheets()
# --- the close window ---
n0 = len(sheets())
w.openDialog()
settle()
INSTANCES[-1].savedStateOffered.emit('ab' * 32, 99.5)
settle(0.8)
out['dialog_sheets'] = sheets()[n0:]
close_sheets(); w.closeDialog(); settle()
# --- the channel page's deadline block ---
n0 = len(sheets())
CALLS.clear()
out['page_close_now'] = press('channelDetailsDeadlineNow')
out['page_sheets'] = sheets()[n0:]
close_sheets()
out['page_cancel'] = press('channelDetailsDeadlineCancel')
out['calls_page'] = list(CALLS)
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''


def _scene():
    src = open(os.path.join(M3, 'ChannelDetailsPage.qml'), encoding='utf-8').read()
    block = _enclosing(src, 'ColumnLayout', "objectName: 'channelDetailsDeadline'")
    fn_at = src.index('    function openSavedStateChoice() {')
    fn = _block_from(src, fn_at)
    return r'''ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property alias keyboardFreeZone: _kfz
    property var genericShareDialog: null
    property var messageDialog: null
    Item {
        id: _kfz
        parent: Overlay.overlay
        width: parent.width
        height: parent.height
        property string state: 'hidden'
    }
    property var routes: QtObject {
        property url channelDetails: 'route:channelDetails'
        property url channelBackupRestore: 'route:channelBackupRestore'
    }
    function pushPage(u, props) {}
    property QtObject stack: QtObject { function pop() {} }
    function handleAuthRequired(o, m, t) { o.authProceed() }
    property Component scanDialog: null
    property Component restoreComponent: Component { ChannelBackupRestorePage { anchors.fill: parent } }
    property var restorePage: null
    function openRestore() { restorePage = restoreComponent.createObject(app.contentItem, {}) }
    property var _dlg: null
    function openDialog() {
        var component = Qt.createComponent(Qt.resolvedUrl('CloseChannelDialog.qml'))
        if (component.status !== Component.Ready) console.log('ERR ' + component.errorString())
        _dlg = component.createObject(app, { channelid: 'ab' })
        _dlg.open()
    }
    function closeDialog() { if (_dlg) { _dlg.allowClose = true; _dlg.close(); _dlg.destroy() } _dlg = null }

    function cancelConfirm() {
        // the confirm's other button («Cancel»): the sibling of «Remove from the list» in the dialog's button row
        var a = visibleNamed('channelBackupRestoreRemoveGo')
        if (!a.length) return 'absent'
        var go = a[a.length - 1], kids = go.parent ? go.parent.children : []
        for (var i = 0; i < kids.length; i++)
            if (kids[i] !== go && kids[i].clicked !== undefined && kids[i].visible) { kids[i].clicked(); return 'pressed' }
        return 'absent'
    }
    function findAll(item, name, out) {
        if (!item) return out
        if (item.objectName === name && out.indexOf(item) < 0) out.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) findAll(kids[i], name, out)
        if (item.contentItem && item.contentItem !== item) findAll(item.contentItem, name, out)
        if (item.popupItem) findAll(item.popupItem, name, out)
        return out
    }
    function allNamed(name) {
        var out = findAll(app.contentItem, name, [])
        findAll(Overlay.overlay, name, out)
        var d = app.data || []
        for (var i = 0; i < d.length; i++) if (d[i] && d[i].objectName === name && out.indexOf(d[i]) < 0) out.push(d[i])
        return out
    }
    function visibleNamed(name) {
        var a = allNamed(name), v = []
        for (var i = 0; i < a.length; i++) if (a[i].visible) v.push(a[i])
        return v
    }
    function countVisible(name) { return visibleNamed(name).length }
    function pressNamed(name, i) {
        var v = visibleNamed(name)
        if (v.length <= i) return 'absent'
        if (!v[i].enabled) return 'disabled'
        v[i].clicked()
        return 'pressed'
    }
    function find(item, name) {
        if (!item) return null
        if (item.objectName === name) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var r = find(kids[i], name); if (r) return r }
        return null
    }
    // the channel page's deadline block and its own function, cut from ChannelDetailsPage.qml
    Item {
        id: root
        y: 0
        width: app.width
        height: 300
        property string channelid: 'cd'
        property var channeldetails: pageDetails
''' + fn.replace('\n    ', '\n        ') + r'''
        ColumnLayout {
            width: root.width
''' + block.replace('channeldetails.', 'root.channeldetails.') + r'''
        }
    }
}
'''


class TestTheEntries(unittest.TestCase):
    """the entries pressed (B8) and the list on a later visit (B1); the channel page's part is a linter (it cuts
    ChannelDetailsPage.qml as text), the restore page and the close window are their whole files"""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory(prefix='sru2-entries-') as d:
            scene = os.path.join(d, 'scene.qml')
            with open(scene, 'w', encoding='utf-8') as f:
                f.write(_scene())
            argf = os.path.join(d, 'args.json')
            with open(argf, 'w', encoding='utf-8') as f:
                json.dump(dict(m3=M3, scene=scene, setting=100, theme='light', langs=[]), f)
            proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                                  env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                                  timeout=600)
        line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
        if line is None:
            raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
        cls.out = json.loads(line[5:])
        cls.stderr = proc.stderr

    def test_b1_the_list_on_a_later_visit(self):
        self.assertEqual((True, 2), (self.out.get('b1_section_visible'), self.out.get('b1_rows')), self.out)

    def test_b8_remove_add_and_the_confirm(self):
        o = self.out
        self.assertEqual(('pressed', ['forget:file://a'], 'pressed', [], 1, 'pressed', [], 0, 'pressed',
                          ['forget:file://z'], 'pressed', ['pickFile']),
                         (o['remove_a'], o['calls_remove_a'], o['remove_z'], o['calls_remove_z_before_confirm'],
                          o['confirm_shown'], o['cancel'], o['calls_after_cancel'], o['confirm_after_cancel'],
                          o['confirm_go'], o['calls_after_go'], o['add'], o['calls_add']), o)

    def test_b8_the_batch_opens_the_sheet(self):
        self.assertEqual([[['11' * 32, '22' * 32], 1234.5]], self.out['batch_sheets'], self.out)

    def test_b8_the_close_window_opens_the_sheet(self):
        self.assertEqual([[['ab' * 32], 99.5]], self.out['dialog_sheets'], self.out)

    def test_the_sheets_are_closed_between_the_parts(self):
        """fix2 B-N3: each part starts with no sheet open over the page (a modal sheet would block a real press)"""
        self.assertEqual([0, 0, 0], self.out.get('open_after_close'), self.out)

    def test_b8_the_deadline_buttons(self):
        o = self.out
        self.assertEqual(('pressed', [[['cd'], 0.0]], 'pressed', ['cancelSavedStateChoice']),
                         (o['page_close_now'], o['page_sheets'], o['page_cancel'], o['calls_page']), o)
