"""Platurum, track text-size (BR-55), the connection after the track translations: the Open channel window stays as wide
as the screen with a large text size.

linter: this cell reads OpenChannelDialog.qml as TEXT to cut out the window's scrolled content column and its real
`_nodeDetails` (the supporting text of the result rows, a plural string since the track translations); the measurement
itself runs those real children (offscreen Qt, in a subprocess) with a stand-in `channelopener` in the state after a
search result was picked (a suggestion is set, so the one suggestion button reads «Suggest another node», BR-373), on a 360 dp window, at 100 %
and at an effective x2 (the setting 200 % with the phone at 1.0, and 100 % with the phone at 2.0). The content column
is 360 - 2 * 16 (the screen margin below 600 dp) = 328 wide; the column of the node choice (suggestion buttons, chosen
node, search field, results) and the search field must be exactly that wide, and no visible item of that column may
reach past it (the buttons included). Before the cure the two buttons in one RowLayout, which cannot shrink them,
widened that column past the screen at x2.
"""
import json
import re
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

_RUN = r'''
import json, os, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType


class Dummy(QObject):
    pass


class Config(QObject):
    m3TextScaleChanged = pyqtSignal()

    def __init__(self, scale, theme='light'):
        super().__init__()
        self._scale = scale
        self._theme = theme

    @pyqtProperty(str, constant=True)
    def m3Theme(self): return self._theme

    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self): return self._scale

    @pyqtProperty(bool, constant=True)
    def useGossip(self): return True

    @pyqtProperty(bool, constant=True)
    def useRecoverableChannels(self): return True

    @pyqtProperty(str, constant=True)
    def baseUnit(self): return 'BTC'

    @pyqtSlot(int, result=str)
    def formatSatsForEditing(self, v): return ''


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


app = QGuiApplication(sys.argv[:1])
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
m3dir, scene, setting, phone = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
theme = sys.argv[5] if len(sys.argv) > 5 else 'light'
engine = QQmlEngine()
ctx = engine.rootContext()
objs = [Config(setting, theme), AppController(phone), Daemon(), Network()]
for name, o in zip(('Config', 'AppController', 'Daemon', 'Network'), objs):
    ctx.setContextProperty(name, o)
ctx.setContextProperty('FixedFont', 'monospace')
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)
t0 = time.monotonic()
while time.monotonic() - t0 < 0.4:
    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
    time.sleep(0.005)
print('JSON ' + w.measure())
'''

_HEAD = r'''ApplicationWindow {
    id: app
    width: 360
    height: 2400
    visible: true
    property int statusBarHeight: 0
    property int paints: 0
    property QtObject m3: M3Theme {}
    property QtObject keyboardFreeZone: QtObject { property string state: 'hidden' }

    QtObject {
        id: channelopener
        property var suggestion: ({ alias: 'Kestrel', nodeIdPrefix: '033cb14bb7e2bf74', channels: 20 })
        property string suggestionError: ''
        property bool suggesting: false
        property bool connecting: false
        property bool opening: false
        property bool connectStrValid: true
        property string connectError: ''
        property string connectResult: ''
        property string connectStr: '033cb14bb7e2bf74@203.0.113.11:9735'
        property string searchText: 'kes'
        property string searchCompletion: 'trel'
        property bool searchBusy: false
        property string searchError: ''
        property bool searchIndexReady: true
        property var searchResults: [
            { alias: 'Kestrel', nodeIdPrefix: '033cb14bb7e2bf74', channels: 20 },
            { alias: 'Kestrel Mountain', nodeIdPrefix: '02a1b2c3d4e5f60718', channels: 7 }
        ]
        property var trampolineNodeNames: []
        property QtObject amount: QtObject { property int satsInt: 0; property bool isMax: false }
        property string warning: ''
        function suggestPeer() {}
        function suggestAnother() {}
        function connectPeer(a) {}
        function chooseSearchResult(i) {}
        function updateMaxAmount() {}
    }

    Item {
        id: root
        width: parent.width
        height: 2000
        property string _trampolineNode
        // track open-gate: the badge's data as QEChannelGate.badge gives it (the cell sets the texts)
        property var _badge: ({ "chosen": true, "tone": "calm", "title": "Channel backup", "line": "backup.txt \u00b7 updates by itself", "sub": "" })  // BADGE
        property bool _placeChosen: _badge.chosen
        property bool _resultsShown: true  // BR-498: the search in use, its results shown (measured as before)
        property var _gate: null
        function _openPlacesSheet() {}
%NODE_DETAILS%
        function _pickSearchResult(i) {}
        function _acceptSearch() {}
        Flickable {
            id: flickable
            anchors.fill: parent
'''

_TAIL = r'''
        }
    }

    function measure() {
        var kids = []
        function walk(item, depth) {
            if (depth > 2) return
            for (var i = 0; i < item.children.length; i++) {
                var c = item.children[i]
                if (!c.visible) continue
                kids.push({ depth: depth, type: ('' + c).split('(')[0], w: c.width, iw: c.implicitWidth,
                            min: c.Layout ? c.Layout.minimumWidth : -1, fill: c.Layout ? c.Layout.fillWidth : null,
                            text: c.text !== undefined ? ('' + c.text).slice(0, 40) : '' })
                walk(c, depth + 1)
            }
        }
        walk(content, 0)
        // every visible item of the node choice (the buttons, the chosen node, the search, the results) that is not
        // inside the content column: its left edge before 0 or its right edge past the column's width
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
        edges(nodeChoice)
        // track open-gate: the badge and every visible item in it inside the content column
        var badgeOutside = []
        var b = backupBadge.mapToItem(content, 0, 0)
        if (b.x < -0.5 || b.x + backupBadge.width > content.width + 0.5)
            badgeOutside.push({ type: 'badge', x: b.x, w: backupBadge.width })
        function badgeEdges(item) {
            for (var i = 0; i < item.children.length; i++) {
                var c = item.children[i]
                if (!c.visible || c.width <= 0)
                    continue
                var p = c.mapToItem(content, 0, 0)
                if (p.x < -0.5 || p.x + c.width > content.width + 0.5)
                    badgeOutside.push({ type: ('' + c).split('(')[0], x: p.x, w: c.width,
                                        text: c.text !== undefined ? ('' + c.text).slice(0, 40) : '' })
                badgeEdges(c)
            }
        }
        badgeEdges(backupBadge)
        var first = null
        for (var k = 0; k < content.children.length; k++) {
            if (content.children[k].visible) { first = content.children[k]; break }
        }
        return JSON.stringify({ contentWidth: content.width, nodeChoiceWidth: nodeChoice.width,
                                searchFieldWidth: searchField.width, outside: outside, kids: kids,
                                badgeOutside: badgeOutside, badgeFirst: first === backupBadge,
                                badgeColor: '' + backupBadge.color, tertiary: '' + m3.tertiaryContainer,
                                errorColor: '' + m3.errorContainer, calm: '' + m3.surfaceContainerLow,
                                badgeHeight: backupBadge.height })
    }
}
'''


def _block(src, head, what):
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
    raise AssertionError(what + ' not found')


def _source():
    with open(os.path.join(M3, 'OpenChannelDialog.qml'), encoding='utf-8') as f:
        return f.read()


def _content_column():
    return _block(_source(), '            ColumnLayout {\n                id: content', 'content column')


def _node_details():
    """the window's real supporting text of a node row (the result rows of the search show it)"""
    return _block(_source(), '    function _nodeDetails(node)', '_nodeDetails')


def measure(setting, phone, badge=None, theme='light'):
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        head = _HEAD.replace('%NODE_DETAILS%', _node_details())
        if badge is not None:  # the default line of _HEAD (other cells build their scene from _HEAD as it is)
            start = head.index('        property var _badge: (')
            end = head.index('// BADGE\n', start) + len('// BADGE\n')
            head = head[:start] + '        property var _badge: (' + json.dumps(badge) + ')\n' + head[end:]
        scene.write(head + _content_column() + _TAIL)
        scene.close()
        proc = subprocess.run([sys.executable, '-c', _RUN, M3, scene.name, str(setting), str(phone), theme],
                              capture_output=True, text=True, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                              timeout=180)
    finally:
        os.unlink(scene.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


class TestOpenChannelWindowWidth(unittest.TestCase):
    """linter (reads OpenChannelDialog.qml as text to build the scene; see the module docblock)"""

    def test_the_node_choice_column_is_as_wide_as_the_content(self):
        for setting, phone in ((100, 1.0), (200, 1.0), (100, 2.0)):
            with self.subTest(setting=setting, phone=phone):
                out = measure(setting, phone)
                self.assertEqual(out['contentWidth'], 328)
                self.assertEqual(out['nodeChoiceWidth'], 328)
                self.assertEqual(out['searchFieldWidth'], 328)
                # and nothing inside it runs past the column (a row of buttons that does not wrap would)
                self.assertEqual(out['outside'], [])


# design v2 §3.1 (EN / RU), the longest texts of the badge — literals of the design, not read from the code
_BADGES = {
    'none en': {'chosen': False, 'tone': 'none', 'title': 'Channel backup',
                'line': 'First choose where to keep it. Until then you cannot connect or open a channel.', 'sub': ''},
    'none ru': {'chosen': False, 'tone': 'none', 'title': 'Копия каналов',
                'line': 'Сначала выберите, где её хранить. До этого подключиться и открыть канал нельзя.', 'sub': ''},
    'noaccess ru': {'chosen': True, 'tone': 'noaccess', 'title': 'Копия каналов',
                    'line': 'Нет доступа к platurum-channels-0a1b2c3d4e5f.txt',
                    'sub': 'Открытие подождёт записи копии. Проверьте место или выберите другое.'},
    'calm ru, a long name': {'chosen': True, 'tone': 'calm', 'title': 'Копия каналов',
                             'line': 'platurum-channels-0a1b2c3d4e5f.txt и ещё 2 · обновляется сама · и вручную',
                             'sub': ''},
}


class TestTheBackupBadge(unittest.TestCase):
    """track open-gate (design v2 §2.1, brief item 8): the badge is the first item of the window, amber
    (tertiaryContainer) until a place is chosen, errorContainer when the place does not work, calm after; at 360 dp,
    light and dark, 100 % and 150 % neither it nor anything in it reaches past the content column.
    linter (the scene is built from OpenChannelDialog.qml read as text, as the cell above)"""

    def test_the_badge_fits_and_is_first(self):
        for name, badge in _BADGES.items():
            for setting, theme in ((100, 'light'), (150, 'dark')):
                with self.subTest(badge=name, setting=setting, theme=theme):
                    out = measure(setting, 1.0, badge, theme)
                    want = {'none': out['tertiary'], 'noaccess': out['errorColor'], 'calm': out['calm']}[badge['tone']]
                    self.assertEqual((True, [], want, 328),
                                     (out['badgeFirst'], out['badgeOutside'], out['badgeColor'], out['contentWidth']))
                    self.assertEqual(out['outside'], [])



_PROGRESS_SCENE = r"""ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property alias keyboardFreeZone: _kfz
    Item {  // as main.qml: the first child of the overlay, the dialogs' parent
        id: _kfz
        parent: Overlay.overlay
        width: parent.width
        height: parent.height
    }

    QtObject {
        id: gateStub
        property var live: (%LIVE%)
        function act(action, cid) {}
    }

    ChannelOpenProgressDialog {
        id: dlg
    }
    Component.onCompleted: Qt.callLater(function() {
        dlg.gate = gateStub
        dlg.peer = '033cb14bb7e2bf74@203.0.113.11:9735'
        dlg.open()
    })

    function measure() {
        var outside = []
        var buttons = []
        function walk(item) {
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) {
                var c = kids[i]
                if (!c.visible || c.width <= 0 || c.height <= 0) continue
                var p = c.mapToItem(null, 0, 0)
                if (c.objectName === 'channelGateButton') buttons.push('' + c.text)
                if (p.x < -0.5 || p.x + c.width > app.width + 0.5)
                    outside.push({ type: ('' + c).split('(')[0], x: p.x, w: c.width,
                                   text: c.text !== undefined ? ('' + c.text).slice(0, 40) : '' })
                walk(c)
            }
        }
        walk(dlg.contentItem.parent)
        var top = dlg.contentItem.mapToItem(null, 0, 0)
        return JSON.stringify({ outside: outside, buttons: buttons, allowClose: dlg.allowClose, title: dlg.title,
                                shown: dlg.visible && dlg.contentItem.visible && dlg.contentItem.width > 0,
                                fitsHeight: top.y >= 0 && top.y + dlg.contentItem.height <= app.height + 0.5 })
    }
}
"""

# design v2 §3.1 RU (and v1 §7 for own.fail.title / own.fail.funds / own.retry / own.manual / own.cancel): the longest
# forms, literals of the design
_LIVE = {
    'saving': {'state': 'saving', 'cid': '01', 'title': 'Сохраняем копию каналов…', 'buttons': [],
               'lines': ['Транзакция открытия уйдёт в сеть, когда копия будет записана в '
                         'platurum-channels-0a1b2c3d4e5f.txt и ещё 2 места.']},
    'backup_failed': {'state': 'backup_failed', 'cid': '01', 'title': 'Копия не сохранена',
                      'lines': ['Канал с Kestrel Mountain готов, но его копию не удалось записать в '
                                'platurum-channels-0a1b2c3d4e5f.txt.', 'Нет доступа к файлу.',
                                'Транзакция открытия ещё не отправлена — средства на месте.'],
                      'buttons': [{'action': 'retry', 'text': 'Повторить'},
                                  {'action': 'manual', 'text': 'Сохранить вручную'},
                                  {'action': 'cancel', 'text': 'Отменить открытие'}]},
    'ask_sent': {'state': 'ask_sent', 'cid': '01', 'title': 'Копию отправили?',
                 'lines': ['Транзакция открытия уйдёт в сеть только после вашего «Да».'],
                 'buttons': [{'action': 'yes', 'text': 'Да, открыть канал'}, {'action': 'no', 'text': 'Нет'}]},
}


def measure_progress(live, setting, theme):
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(_PROGRESS_SCENE.replace('%LIVE%', json.dumps(live)))
        scene.close()
        proc = subprocess.run([sys.executable, '-c', _RUN, M3, scene.name, str(setting), '1.0', theme],
                              capture_output=True, text=True, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                              timeout=180)
    finally:
        os.unlink(scene.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


class TestTheProgressWindowWhileTheOpeningWaits(unittest.TestCase):
    """track open-gate (design v2 §2.4, brief item 8): the REAL ChannelOpenProgressDialog.qml (loaded as it ships) driven
    by a stand-in of QEChannelGate.live in `saving`, `backup_failed`, `ask_sent`: at 360 dp, 100 % light and 150 % dark
    nothing reaches past the window, the dialog does not close, its title is the gate's, the buttons are the gate's"""

    def test_the_three_states(self):
        for name, live in _LIVE.items():
            for setting, theme in ((100, 'light'), (150, 'dark')):
                with self.subTest(state=name, setting=setting, theme=theme):
                    out = measure_progress(live, setting, theme)
                    self.assertEqual((True, [], False, live['title'], [b['text'] for b in live['buttons']], True),
                                     (out['shown'], out['outside'], out['allowClose'], out['title'], out['buttons'],
                                      out['fitsHeight']))


# ---- track open-gate, fix round 1: review B's probe (I3, I4), adopted

LONG = 'platurum-channels-0a1b2c3d4e5f.txt'
SUCCESS_INFO = ('Канал установлен. Канал можно будет использовать после 3 подтверждений\n\n'
                f'Копия каналов записана: {LONG} и ещё 2 места.\n'
                'Отправьте копию каналов — в ней теперь новый канал.')
CANCELLED = 'Открытие отменено. Средства на месте.'


def _outcome_scene(state, info, error, share):
    s = _PROGRESS_SCENE.replace('%LIVE%', json.dumps({'state': '', 'cid': '', 'title': '', 'lines': [], 'buttons': []}))
    s = s.replace("        dlg.open()\n    })",
                  "        dlg.open()\n        dlg.state = %s\n        dlg.info = %s\n        dlg.error = %s\n"
                  "        dlg.shareBackup = %s\n    })" % (json.dumps(state), json.dumps(info), json.dumps(error),
                                                       'true' if share else 'false'))
    s = s.replace("        walk(dlg.contentItem.parent)\n",
                  "        walk(dlg.contentItem.parent)\n        if (dlg.footer) walk(dlg.footer)\n"
                  "        var fb = []\n        function fwalk(item) { var k = item.children || [];"
                  " for (var i = 0; i < k.length; i++) { var c = k[i]; if (!c.visible) continue;"
                  " if (('' + c).indexOf('M3Button') === 0) fb.push('' + c.text); fwalk(c) } }\n"
                  "        if (dlg.footer) fwalk(dlg.footer)\n")
    s = s.replace("return JSON.stringify({ outside: outside,", "return JSON.stringify({ footerButtons: fb, outside: outside,")
    assert 'dlg.state =' in s and 'footerButtons' in s and 'fwalk' in s
    return s


def _run_scene(scene_text, setting, theme):
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(scene_text)
        scene.close()
        proc = subprocess.run([sys.executable, '-c', _RUN, M3, scene.name, str(setting), '1.0', theme],
                              capture_output=True, text=True, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                              timeout=180)
    finally:
        os.unlink(scene.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


def _cut_backup_row():
    src = open(os.path.join(M3, 'ChannelsTab.qml'), encoding='utf-8').read()
    start = src.index('M3Card {\n                    id: backupRow')
    depth = 0
    for i in range(start, len(src)):
        if src[i] == '{':
            depth += 1
        elif src[i] == '}':
            depth -= 1
            if depth == 0:
                return src[start:i + 1].replace('Daemon.currentWallet.channelBackup', 'backupStub').replace('var gate = Daemon.currentWallet ? Daemon.currentWallet.channelGate : null', 'var gate = gateStub')
    raise AssertionError('no end of backupRow')


_ROW_SCENE = r'''ApplicationWindow {
    id: app
    width: 360
    height: 2400
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    property var routes: ({ channelBackup: '' })
    function pushPageOnRoot(x) {}
    QtObject {
        id: backupStub
        property var state: (%STATE%)
        function share() {}
        function saveNow() {}
        function writeAgain(p) {}
    }
    Item { id: root; property bool _lightning: true }
    QtObject {
        id: gateStub
        property var calls: []
        function act(a, p) { calls = calls.concat([a + ':' + p]) }
    }
    ColumnLayout {
        id: col
        x: 16
        width: 328
%ROW%
    }
    function measure() {
        var outside = []
        var buttons = []
        function walk(item) {
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) {
                var c = kids[i]
                if (!c.visible || c.width <= 0 || c.height <= 0) continue
                var p = c.mapToItem(null, 0, 0)
                if (c.objectName === 'channelBackupStateButton') buttons.push({ text: '' + c.text, x: p.x, y: p.y, w: c.width, h: c.height })
                if (p.x < col.x - 0.5 || p.x + c.width > col.x + col.width + 0.5)
                    outside.push({ type: ('' + c).split('(')[0], x: p.x, w: c.width,
                                   text: c.text !== undefined ? ('' + c.text).slice(0, 40) : '' })
                walk(c)
            }
        }
        walk(backupRow)
        var pressed = []
        function press(item) {
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) {
                if (kids[i].objectName === 'channelBackupStateButton' && kids[i].visible) kids[i].clicked()
                press(kids[i])
            }
        }
        press(backupRow)
        var overlaps = []
        for (var a = 0; a < buttons.length; a++)
            for (var b = a + 1; b < buttons.length; b++) {
                var A = buttons[a], B = buttons[b]
                if (A.x < B.x + B.w - 0.5 && B.x < A.x + A.w - 0.5 && A.y < B.y + B.h - 0.5 && B.y < A.y + A.h - 0.5)
                    overlaps.push([A.text, B.text])
            }
        return JSON.stringify({ shown: backupRow.visible && backupRow.height > 0, outside: outside,
                                buttons: buttons.map(function(x) { return x.text }), overlaps: overlaps,
                                rowWidth: backupRow.width, calls: gateStub.calls })
    }
}
'''

TITLE = 'Канал с Kestrel Mountain ждёт копии'
_ROWS = {
    '(a) decide': {'number': 1, 'tone': 'error', 'title': TITLE,
                   'lines': [f'Канал с Kestrel Mountain готов, но его копию не удалось записать в {LONG}.',
                             'Нет доступа к файлу.', 'Транзакция открытия ещё не отправлена — средства на месте.'],
                   'buttons': [{'action': 'gate_retry', 'text': 'Повторить', 'place': '01'},
                               {'action': 'gate_manual', 'text': 'Сохранить вручную', 'place': '01'},
                               {'action': 'gate_cancel', 'text': 'Отменить открытие', 'place': '01'}]},
    '(b) ask': {'number': 1, 'tone': 'error', 'title': TITLE,
                'lines': ['Копию отправили?', 'Транзакция открытия уйдёт в сеть только после вашего «Да».'],
                'buttons': [{'action': 'gate_yes', 'text': 'Да, открыть канал', 'place': '01'},
                            {'action': 'gate_no', 'text': 'Нет', 'place': '01'}]},
    '(c) cancel only': {'number': 1, 'tone': 'error', 'title': TITLE,
                        'lines': ['Транзакция открытия не отправлена: этот канал уже не открыть. Отмените открытие — '
                                  'средства на месте.'],
                        'buttons': [{'action': 'gate_cancel', 'text': 'Отменить открытие', 'place': '01'}]},
}


class TestTheGateRowsAndOutcomes(unittest.TestCase):
    """track open-gate, fix round 1 (review B I3 / I4, its probe adopted): at 360 dp, 100 % light and 150 % dark —
    the REAL ChannelOpenProgressDialog.qml in `success` (own.* lines + "Share the backup") and `failed` ([own.cancelled])
    stays inside the window and offers its buttons; the Channels-tab state row in the three forms of state 1 (cut out of
    ChannelsTab.qml as TEXT: linter for that part) stays inside its column, its buttons do not overlap, and a press on
    each reaches the gate with its action; the progress window's buttons reach the gate. Texts: the Russian of the
    catalogue (the longer of the design's two languages)."""

    def test_progress_success_and_failed(self):
        for name, (state, info, error, share, want) in {
                # the scene runs without the app's translator: the button's English (design v1 §7 settings.share)
                'success + share': ('success', SUCCESS_INFO, '', True, ['Ok', 'Share the backup']),
                'failed cancelled': ('failed', '', CANCELLED, False, ['Ok'])}.items():
            for setting, theme in ((100, 'light'), (150, 'dark')):
                with self.subTest(case=name, setting=setting, theme=theme):
                    out = _run_scene(_outcome_scene(state, info, error, share), setting, theme)
                    self.assertEqual((True, [], True), (out['shown'], out['outside'], out['allowClose']))
                    self.assertEqual(sorted(want), sorted(out['footerButtons']))

    def test_row_of_state_1(self):
        row = _cut_backup_row()
        for name, st in _ROWS.items():
            for setting, theme in ((100, 'light'), (150, 'dark')):
                with self.subTest(form=name, setting=setting, theme=theme):
                    scene = _ROW_SCENE.replace('%STATE%', json.dumps(st)).replace('%ROW%', row)
                    out = _run_scene(scene, setting, theme)
                    self.assertEqual((True, [], [], [b['text'] for b in st['buttons']],
                                      [b['action'] + ':01' for b in st['buttons']]),
                                     (out['shown'], out['outside'], out['overlaps'], out['buttons'], out['calls']))


    def test_positive_control_the_row_probe_sees_an_overflow(self):
        """the scene is live: a button wider than the column (one unbreakable word) IS reported outside"""
        row = _cut_backup_row()
        st = dict(_ROWS['(c) cancel only'], buttons=[{'action': 'gate_cancel', 'text': 'Ж' * 60, 'place': '01'}])
        out = _run_scene(_ROW_SCENE.replace('%STATE%', json.dumps(st)).replace('%ROW%', row), 150, 'dark')
        self.assertNotEqual([], out['outside'])


    def test_progress_buttons_reach_the_gate(self):
        for name in ('backup_failed', 'ask_sent'):
            live = _LIVE[name]
            scene = _PROGRESS_SCENE.replace('%LIVE%', json.dumps(live))
            scene = scene.replace("        function act(action, cid) {}\n",
                                  "        property var calls: []\n"
                                  "        function act(action, cid) { calls = calls.concat([action + ':' + cid]) }\n")
            scene = scene.replace("        walk(dlg.contentItem.parent)\n",
                                  "        walk(dlg.contentItem.parent)\n"
                                  "        function press(item) { var k = item.children || []; for (var i = 0; i < k.length; i++)"
                                  " { if (k[i].objectName === 'channelGateButton' && k[i].visible) k[i].clicked(); press(k[i]) } }\n"
                                  "        press(dlg.contentItem.parent)\n")
            scene = scene.replace("return JSON.stringify({ outside: outside,", "return JSON.stringify({ calls: gateStub.calls, outside: outside,")
            assert 'gateStub.calls' in scene and 'press(dlg' in scene
            out = _run_scene(scene, 150, 'dark')
            with self.subTest(state=name):
                self.assertEqual([b['action'] + ':01' for b in live['buttons']], out['calls'])

if __name__ == '__main__':
    unittest.main()
