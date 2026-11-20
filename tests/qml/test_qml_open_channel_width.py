"""Platurum, track text-size (BR-55), the connection after the track translations: the Open channel window stays as wide
as the screen with a large text size.

linter: this cell reads OpenChannelDialog.qml as TEXT to cut out the window's scrolled content column and its real
`_nodeDetails` (the supporting text of the result rows, a plural string since the track translations); the measurement
itself runs those real children (offscreen Qt, in a subprocess) with a stand-in `channelopener` in the state after a
search result was picked (a suggestion is set, so the «Another node» button is shown), on a 360 dp window, at 100 %
and at an effective x2 (the setting 200 % with the phone at 1.0, and 100 % with the phone at 2.0). The content column
is 360 - 2 * 16 (the screen margin below 600 dp) = 328 wide; the column of the node choice (suggestion buttons, chosen
node, search field, results) and the search field must be exactly that wide, and no visible item of that column may
reach past it (the buttons included). Before the cure the two buttons in one RowLayout, which cannot shrink them,
widened that column past the screen at x2.
"""
import json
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

    def __init__(self, scale):
        super().__init__()
        self._scale = scale

    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'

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
engine = QQmlEngine()
ctx = engine.rootContext()
objs = [Config(setting), AppController(phone), Daemon(), Network()]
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
        return JSON.stringify({ contentWidth: content.width, nodeChoiceWidth: nodeChoice.width,
                                searchFieldWidth: searchField.width, outside: outside, kids: kids })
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


def measure(setting, phone):
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(_HEAD.replace('%NODE_DETAILS%', _node_details()) + _content_column() + _TAIL)
        scene.close()
        proc = subprocess.run([sys.executable, '-c', _RUN, M3, scene.name, str(setting), str(phone)],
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


if __name__ == '__main__':
    unittest.main()
