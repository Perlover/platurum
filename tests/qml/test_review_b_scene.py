"""Reviewer B probe S (lens 2; taken into the track by fix round 1 with two stub lines adapted — `note_import(done=)`
and `requestable()` leaving out the channels already sent, both as the real object now does): the REAL ChannelBackupRestorePage.qml / ChannelBackupRestoreDialog.qml /
ChannelBackupRestoreResult.qml / ChannelBackupPage.qml on a 360 dp window (offscreen, Material, QEConfig text scale),
every control PRESSED in each state. The backend is the REAL QEChannelBackupRestore (its slots addText, pickFile,
openPlace, later, requestClose → do_request_close with auth_protect, stop, the reading thread, the request thread, the
properties) — only its sources of facts are stubbed (the core LNWallet, the QEChannelBackup it writes through, the
document provider, the network): what is measured is the QML wiring and the real object's state machine together.
Prints one JSON line; the cell asserts nothing it did not see."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

_SCRIPT = r'''
import json, os, sys, tempfile, threading, time, types
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, QCoreApplication, QEvent
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml.qechannelbackup import WalletStopped
from electrum.lnworker import ChannelBackupSource, ChannelBackupSourcePackage, ChannelBackupImportStopped
from electrum.lnworker import ChannelBackupPeerUnreachable

LOG = []
C1, C2 = b'\x01' * 32, b'\x02' * 32
OWN = b'\x02' + b'\x11' * 32
FLAGS = {'stop_import': False, 'stop_note': False, 'offline': set(), 'read_gate': threading.Event(),
         'req_gate': threading.Event(), 'read_data': b'channel_backup:AAAA'}
FLAGS['read_gate'].set(); FLAGS['req_gate'].set()

class Docs:
    def open(self, types_, cb, writable=False):
        LOG.append('docs.open')
        cb('content://picked')
    def read(self, uri, n):
        LOG.append('docs.read:' + uri)
        FLAGS['read_gate'].wait(20)
        return FLAGS['read_data']
    def thread_done(self):
        pass

class Network:
    def run_from_another_thread(self, coro):
        cid = coro.cid
        coro.close()
        FLAGS['req_gate'].wait(20)
        LOG.append('request:' + cid.hex()[:2])
        print('REQUEST', cid.hex()[:2], threading.current_thread().name, file=sys.stderr, flush=True)
        if cid in FLAGS['offline']:
            raise ChannelBackupPeerUnreachable(b'\x03' * 33)

class LW:
    CB_WRITTEN = ('imported', 'replaced', 'imported_cannot_sweep')
    def __init__(self):
        self.wallet = types.SimpleNamespace(network=Network(), storage=None)
        self.node_keypair = types.SimpleNamespace(pubkey=OWN)
        self.channel_backups = {}
    def read_channel_backup_source(self, data, *, legacy):
        if isinstance(data, (bytes, bytearray)):
            data = bytes(data).decode('utf-8', 'replace')
        LOG.append('read_source:' + ('legacy' if legacy else 'keyed'))
        if 'channel_backup:' in data:
            return ChannelBackupSource(kind='records', packages=(ChannelBackupSourcePackage(records=(b'r1', b'r2'), seq=3, node=OWN),))
        if 'foreign' in data:
            return ChannelBackupSource(kind='foreign')
        return ChannelBackupSource(kind='notbackup')
    def import_channel_backup_packages(self, packages, *, tombstones, alive):
        LOG.append('import')
        if FLAGS['stop_import']:
            raise ChannelBackupImportStopped()
        return [(0, C1, 'imported'), (1, C2, 'imported')]
    def request_force_close(self, cid):
        class Coro:
            def __init__(self, cid):
                self.cid = cid
            def close(self):
                pass
        return Coro(cid)
    # track state-restore-ui-2 (BR-302, plan v2 §5): the read-only getters of the saved state — «no saved state»
    def check_close_from_saved_state(self, cid):
        from electrum.lnworker import SavedStateCheck
        return SavedStateCheck('not_backup')
    def our_network_refusal(self):
        return None
    def node_reached_since(self, node_id, ts):
        return False
    def saved_state_sources(self):
        return {}
    def saved_state_summary(self, cid):
        return None
    def saved_state_wake(self):
        return (None, False)

class Backup:
    documents = Docs()
    def alive(self):
        return True
    def _place(self, pid):
        return {'uri': 'content://place-' + pid} if pid == 'f1' else None
    def _store(self):
        return {'gone_ids': []}
    def skipRestore(self):
        LOG.append('skipRestore')
    def note_import(self, *, seq, gone, done=True):  # fix round 1 (review A N7): `done` added
        LOG.append('note_import:%d' % seq)
        if FLAGS['stop_note']:
            raise WalletStopped()

THE_LW, THE_BACKUP = LW(), Backup()
OBJECTS = []

class Restore(crm.QEChannelBackupRestore):
    """the real object; only where its facts come from is replaced"""
    def __init__(self, parent=None):
        super().__init__(parent)
        OBJECTS.append(self)
        self._found_rows = []
    @property
    def lnworker(self):
        return THE_LW if self._wallet is not None else None
    @property
    def backup(self):
        return THE_BACKUP if self._wallet is not None else None
    def _path(self):
        return 'w'
    def _held_ids(self):
        return frozenset()
    def _visit_ids(self):
        return [C1, C2] if self._packages else []
    def _seed_found_ids(self):
        return []
    def _name_of(self, cid):
        return {C1: 'Kestrel Mountain Lightning Node of a long name', C2: 'Node B'}[cid]
    def _node_of(self, cid):
        return cid
    def requestable(self):
        # as the real one after fix round 1 (review B F4): a channel whose request reached its node leaves the list
        return [c for c in self._visit_ids() if c not in self.__dict__.get('_sent', ())]  # _sent: fix round 1 (F4); absent on 15a473151
    def channel_rows(self):
        if not self._packages:
            return []
        return [{'kind': 'row', 'cid': c.hex(), 'name': self._name_of(c),
                 'state': crm.request_state('w', c) or 'Open · needs a request to close', 'saved': ''}
                for c in self._visit_ids()]
    @pyqtSlot()
    def stop(self):
        LOG.append('stop')
        super().stop()
    @pyqtSlot()
    def later(self):
        LOG.append('later')
        super().later()

class AppController(QObject):
    clip = ''
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(str)
    def textToClipboard(self, s): pass
    @pyqtSlot(result=str)
    def clipboardToText(self):
        LOG.append('clipboard')
        return AppController.clip

class Wallet(QObject):
    @pyqtProperty(QObject, constant=True)
    def channelBackup(self): return None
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
if args.get('lang'):
    import importlib.util
    from electrum import i18n
    from electrum.gui.common_qt.i18n import ElectrumTranslator
    spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    ltmp = tempfile.mkdtemp(prefix='rvb-i18n-')
    fork, empty = os.path.join(ltmp, 'fork'), os.path.join(ltmp, 'empty')
    os.makedirs(empty)
    tool.compile_po(os.path.join('contrib', 'platurum', 'locale', 'po', args['lang'] + '.po'),
                    os.path.join(fork, args['lang'], 'LC_MESSAGES', 'platurum.mo'))
    i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty
    i18n.set_language(args['lang'])
    _translator = ElectrumTranslator()  # installed after the scene is created, see below
qmlRegisterType(Restore, 'org.electrum', 1, 0, 'ChannelBackupRestore')
tmp = tempfile.mkdtemp(prefix='rvb-scene-')
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
config.GUI_QML_M3_TEXT_SCALE = args['setting']
qeconfig = QEConfig(config)
engine = QQmlEngine()
warnings = []
engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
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
if args.get('lang'):
    # restore-lightning fix round 1: a Python translator installed BEFORE create() deadlocks it (the QML type loader's
    # thread calls translate() and waits for the GIL that the main thread keeps inside create()); installed after it,
    # with retranslate(), as test_qml_channel_backup_ui.py does
    app.installTranslator(_translator)
    engine.retranslate()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)

def settle(s=0.3):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

def until(cond, s=10):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        settle(0.02)
        if cond():
            return True
    return False

out = {'steps': []}
from PyQt6.QtCore import QMetaObject
NAMES = ['channelBackupRestoreFile', 'channelBackupRestorePaste', 'channelBackupRestoreScan', 'channelBackupRestoreAdd',
         'channelBackupRestoreError', 'channelBackupRestoreRequest', 'channelBackupRestoreLater', 'channelBackupRestoreFound',
         'channelBackupRestoreRow', 'channelBackupRestoreConfirmGo', 'channelBackupRestoreDialogMore',
         'channelBackupRestoreDialogError']

def ctl(name):
    objs = list(w.findChildren(QObject, name))
    vis = [o for o in objs if o.property('visible')]
    return (vis or objs or [None])[0]

def snap(name):
    settle(0.2)
    r = OBJECTS[-1] if OBJECTS else None
    st = json.loads(w.measure())
    m = {}
    for n in NAMES:
        o = ctl(n)
        if o is None:
            m[n] = None
            continue
        t = o.property('text')
        if t in (None, ''):
            t = o.property('headline')
        m[n] = {'v': bool(o.property('visible')), 'e': bool(o.property('enabled')), 't': ('' if t is None else str(t))[:70]}
    st['controls'] = m
    st['step'] = name
    st['log'] = list(LOG)
    if r is not None:
        st['backend'] = {'phase': r.phase, 'busy': r.busy, 'error': r.sourceError, 'count': r.requestCount,
                         'button': r.buttonText, 'stopped': r._stopped}
    LOG.clear()
    out['steps'].append(st)

def press(name):
    print('PRESS', name, file=sys.stderr, flush=True)
    if name == 'channelBackupRestoreConfirmCancel':
        w.setProperty('goButton', ctl('channelBackupRestoreConfirmGo'))
        res = w.press(name)
    else:
        o = ctl(name)
        if o is None:
            res = 'absent'
        elif not o.property('visible'):
            res = 'hidden'
        elif not o.property('enabled'):
            res = 'disabled'
        else:
            QMetaObject.invokeMethod(o, 'clicked')
            res = 'pressed'
    LOG.append('press:' + name + ':' + res)

# 1. empty (Find), first run
w.openPage(True, '')
snap('find')
# 2. Paste with an empty clipboard: the error on the screen
AppController.clip = ''
press('channelBackupRestorePaste'); snap('paste-empty')
# 3. Paste with a foreign string
AppController.clip = 'channel_backup:foreign'
AppController.clip = 'foreign'
press('channelBackupRestorePaste'); snap('paste-foreign')
# 4. the file: the reading thread held — importing (busy)
FLAGS['read_gate'].clear()
press('channelBackupRestoreFile'); snap('file-reading')
press('channelBackupRestorePaste'); snap('paste-while-reading')
FLAGS['read_gate'].set()
until(lambda: OBJECTS[-1].phase == 'found'); snap('found')
# 5. Add another backup → Scan → a QR string
press('channelBackupRestoreAdd'); snap('adding')
press('channelBackupRestoreScan'); settle(0.2)
w.scanFound('channel_backup:BBBB'); snap('scanned')
# 6. a row → the channel page
press('channelBackupRestoreRow'); snap('row')
# 7. the button → confirm → Cancel → nothing sent
press('channelBackupRestoreRequest'); snap('confirm-open')
press('channelBackupRestoreConfirmCancel'); snap('confirm-cancel')
# 8. the button → confirm → Go: auth → the requests (held: requesting)
FLAGS['req_gate'].clear()
FLAGS['offline'] = {C2}
press('channelBackupRestoreRequest'); settle(0.2)
press('channelBackupRestoreConfirmGo'); snap('requesting')
press('channelBackupRestoreRequest'); snap('request-press-while-requesting')
FLAGS['req_gate'].set()
until(lambda: not OBJECTS[-1].busy); snap('requests-done')
# 9. Later → pop; the page destroyed → later() + stop()
press('channelBackupRestoreLater'); w.closePage(); snap('later-and-closed')
# 10. a page closed in the middle of the requests: crash_probe.py (it kills the process)
# 11. the wallet stops in the middle: the import, then the store write
crm._requests.clear()
w.openPage(False, '')
FLAGS['stop_import'] = True
AppController.clip = 'channel_backup:DDDD'
press('channelBackupRestorePaste'); snap('stopped-import')
FLAGS['stop_import'] = False; FLAGS['stop_note'] = True
press('channelBackupRestorePaste'); snap('stopped-note')
FLAGS['stop_note'] = False
w.closePage(); settle(0.3); LOG.clear()
# 12. «View» of a stopped place, and of a place that is gone
w.openPage(False, 'f1'); until(lambda: OBJECTS[-1].phase == 'found'); snap('view-place')
w.closePage(); settle(0.2); LOG.clear()
w.openPage(False, 'nope'); snap('view-missing-place')
w.closePage(); settle(0.2); LOG.clear()
# 13. the old path's dialog: a backup, then not a backup
w.openDialog('channel_backup:EEEE'); snap('dialog-found')
press('channelBackupRestoreDialogMore'); snap('dialog-more')
w.openDialog('lnbc1nothing'); snap('dialog-error')
out['warnings'] = [x for x in warnings if 'ChannelBackupRestore' in x or 'scene.qml' in x][:30]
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
    property Item keyboardFreeZone: kfz
    Item { id: kfz; anchors.fill: parent }
    property var routes: QtObject {
        property url channelDetails: 'route:channelDetails'
        property url channelBackupRestore: 'route:channelBackupRestore'
    }
    property var calls: []
    function log(s) { var c = app.calls; c.push(s); app.calls = c }
    function pushPage(u, props) { log('pushPage:' + u + ':' + JSON.stringify(props || {})) }
    property QtObject stack: QtObject { function pop() { app.log('stack.pop') } }
    function handleAuthRequired(obj, method, msg) { log('auth:' + method + ':' + msg); obj.authProceed() }
    property Component scanDialog: Component {
        QtObject {
            id: sd
            property string hint
            signal foundText(string data)
            function open() { app.log('scan.open:' + hint); app._scan = sd }
            function close() { app.log('scan.close') }
        }
    }
    property var _scan: null
    function scanFound(data) { if (_scan) _scan.foundText(data) }

    property Component pageComponent: Component { ChannelBackupRestorePage { anchors.fill: parent } }
    property var page: null
    function openPage(firstRun, place) {
        page = pageComponent.createObject(app.contentItem, { firstRun: firstRun, place: place })
    }
    function closePage() { if (page) { page.destroy(); page = null } }
    property var dialog: null
    property var goButton: null
    function openDialog(data) {
        var component = Qt.createComponent(Qt.resolvedUrl('ChannelBackupRestoreDialog.qml'))
        if (component.status !== Component.Ready) { log('dialog-error:' + component.errorString()); return }
        dialog = component.createObject(app, { data: data })
        dialog.open()
    }

    function find(item, name) {
        if (!item) return null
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
    function findAll(item, name, out) {
        if (!item) return out
        if (item.objectName === name) out.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) findAll(kids[i], name, out)
        return out
    }
    function where(name) {
        return find(kfz, name) || (page ? find(page, name) : null)
    }
    function press(name) {
        if (name === 'channelBackupRestoreConfirmCancel') {
            var go = app.goButton
            if (!go) return 'absent'
            var row = go.parent
            for (var i = 0; i < row.children.length; i++)
                if (row.children[i] !== go && row.children[i].visible) { row.children[i].clicked(); return 'pressed' }
            return 'absent'
        }
        var o = where(name)
        if (!o) return 'absent'
        if (!o.visible) return 'hidden'
        if (!o.enabled) return 'disabled'
        o.clicked()
        return 'pressed'
    }
    readonly property var names: ['channelBackupRestoreFile', 'channelBackupRestorePaste', 'channelBackupRestoreScan',
        'channelBackupRestoreAdd', 'channelBackupRestoreError', 'channelBackupRestoreRequest', 'channelBackupRestoreLater',
        'channelBackupRestoreFound', 'channelBackupRestoreRow', 'channelBackupRestoreConfirmGo',
        'channelBackupRestoreDialogMore', 'channelBackupRestoreDialogError']
    function enabledUp(o) { while (o) { if (o.enabled === false) return false; o = o.parent } return true }
    function outside(root, width) {
        var bad = [], cut = []
        function walk(item) {
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) {
                var c = kids[i]
                if (!c.visible || c.width <= 0 || c.height <= 0) continue
                var p = c.mapToItem(null, 0, 0)
                if (p.x < -0.5 || p.x + c.width > width + 0.5)
                    bad.push({ type: ('' + c).split('(')[0], x: Math.round(p.x), w: Math.round(c.width),
                               text: c.text !== undefined ? ('' + c.text).slice(0, 40) : '' })
                if (c.truncated === true)
                    cut.push(('' + c.text).slice(0, 60) + ' [w ' + Math.round(c.width) + ' < ' + Math.round(c.implicitWidth) + ']')
                walk(c)
            }
        }
        if (root) walk(root)
        return { bad: bad, cut: cut }
    }
    function measure() {
        var m = {}
        for (var i = 0; i < names.length; i++) {
            var o = where(names[i])
            m[names[i]] = o ? { v: o.visible, e: o.enabled && enabledUp(o.parent),
                                t: (o.text !== undefined ? ('' + o.text) : (o.headline !== undefined ? '' + o.headline : '')).slice(0, 70) }
                            : null
        }
        var po = outside(page, app.width), ko = outside(kfz, app.width)
        var c = app.calls
        app.calls = []
        return JSON.stringify({ controls: m, bad: po.bad.concat(ko.bad), cut: po.cut.concat(ko.cut), qml: c })
    }
}
'''


def run(setting, lang=''):
    with tempfile.TemporaryDirectory(prefix='rvb-scene-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, setting=setting, lang=lang), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result (rc %s):\n' % proc.returncode + proc.stdout[-3000:] + proc.stderr[-6000:])
    return json.loads(line[5:])


class TestReviewBScene(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {}
        for setting in (100, 150):
            r = run(setting)
            print('SCENE', setting, json.dumps(r, ensure_ascii=False))
            cls.runs[setting] = r
        cls.runs['ru150'] = run(150, 'ru_RU')
        print('SCENE ru150', json.dumps(cls.runs['ru150'], ensure_ascii=False))

    def step(self, setting, name):
        r = self.runs[setting]
        self.assertNotIn('error', r, r.get('error'))
        return next(st for st in r['steps'] if st['step'] == name)

    def test_no_request_before_the_confirmation(self):
        """acceptance 4 «Until the person confirms, not one close request is sent»: the button opens the confirmation;
        Cancel sends nothing; only «Request closing» (through auth) sends, one request per channel"""
        for setting in (100, 150):
            with self.subTest(setting=setting):
                opened, cancelled = self.step(setting, 'confirm-open'), self.step(setting, 'confirm-cancel')
                requesting, done = self.step(setting, 'requesting'), self.step(setting, 'requests-done')
                sent_before = [x for x in opened['log'] + cancelled['log'] if x.startswith('request:')]
                go = opened['controls']['channelBackupRestoreConfirmGo']
                self.assertEqual(([], True, ['press:channelBackupRestoreConfirmCancel:pressed']),
                                 (sent_before, bool(go and go['v']), cancelled['log']))
                # fix round 1 (review B N3): with payment authentication off (the scene's default) the page's own window
                # is the one confirmation — the app's yes/no «Request closing» is not asked a second time
                self.assertEqual(([], ['request:01', 'request:02']),
                                 (requesting['qml'], [x for x in requesting['log'] + done['log'] if x.startswith('request:')]))

    def test_busy_holds_the_sources_and_the_button(self):
        for setting in (100, 150):
            with self.subTest(setting=setting):
                reading = self.step(setting, 'paste-while-reading')
                requesting = self.step(setting, 'request-press-while-requesting')
                self.assertEqual((['press:channelBackupRestorePaste:disabled'], ['press:channelBackupRestoreRequest:disabled']),
                                 (reading['log'], requesting['log']))

    def test_nothing_past_360_dp(self):
        for setting in (100, 150, 'ru150'):
            for st in self.runs[setting]['steps']:
                with self.subTest(setting=setting, step=st['step']):
                    self.assertEqual([], st['bad'])

    def test_no_cut_text_at_150(self):
        """design v1 9 (the page's own comment at :185): no cut text at 150 %"""
        cut = sorted({c for key in (150, 'ru150') for st in self.runs[key]['steps'] for c in st['cut']})
        self.assertEqual([], cut)
