"""Platurum, track swipe-guard-2 (BR-76): a vertical swipe that starts on a row which acts on a tap — opens a dialog,
a page, or CHOOSES a value — scrolls (where the window can move) and never acts; a tap acts as today.

The cure is in the shared row, `controls/M3ListItem.qml` (every row built on it: M3SelectRow, M3SwitchRow, the history
row and the rows the screens declare), and in the one bare ItemDelegate row that chooses a value,
NostrSwapServersDialog's. Behaviour (real objects; the expected values are literals from the brief and from the
screens' own texts, written here by hand, never taken from the code under test); offscreen Qt in a subprocess with the
app's Material style and Roboto; the gestures are real pointer events — touch sequences of QtTest's TestCase (the path
Qt for Android delivers a finger through) and mouse drags.

The defect (measured on the base, see the track report): the window's Flickable takes a swipe away from the row under
the finger only while it can move that way; at its top a swipe down, at its bottom a swipe up, and any swipe while the
content fits, stayed with the row, and Qt emitted clicked when the finger was released still inside the row: «Theme»,
«Text size», «Language» of Settings opened their dialog, a value-choosing row chose its value.

- TestSettingsRows (the REAL SettingsTab over the REAL QEConfig, the driver of test_qml_icon_themes): each scale (x1 =
  100 % with the phone at 1.0, x3 = 150 % x 2.0: the «Text size» setting is written into the cell's config file and
  the cells assert the theme's m3.textScale) at the top edge of Settings, a swipe of +20, -20, +300 and -300 px
  (touch and mouse) started on «Theme», «Text size», «Language»: the row emits no clicked and no dialog opens; where the
  window can move that way it moved. A tap (and a mouse click) on each opens the row's dialog, titled as the row.
  The same swipes, touch, on EVERY row built on M3ListItem in a window where the whole tab fits (it cannot move): none
  emits clicked, no dialog opens; the rows found there are the tab's rows of that kind, listed here by hand.
- TestValueRows: the four rows that CHOOSE a value, on their real screens over stand-ins of what they read — the
  account of BIP39 recovery (BIP39RecoveryDialog, a list that fits at x1), a server of the server settings
  (controls/M3ServerConfig.qml), a provider of NostrSwapServersDialog, a node of Open channel's search results
  (OpenChannelDialog, the stand-ins of test_qml_max_switch_swipe): a swipe of +20, -20, +300, -300 px (touch and
  mouse) chooses nothing (the dialog stays open and keeps its value; no node chosen; the server field keeps its text);
  a tap chooses the row's value as today, also right after a mouse swipe up. Where the screen's list stands (it fits,
  or it stands at its top) is pinned per screen and scale. BIP39 recovery and the server settings run at x2, not x3:
  at a real x3 their scene cannot hold the row (VALUE_ROWS says why).
- TestRowMovedUnderAStillFinger: a row that moves under a finger that stays still (M3ListItem under a block that
  changes height, the rows of a list that gets a row at its top, a Nostr provider put at the top of its list) — the
  lift is a tap of the pressed row (as before the guard), and the row takes the next taps.
- TestSwitchRowAccessiblePress: after a swipe started on an M3SwitchRow (one the window takes, one the row keeps),
  TalkBack's double tap (accessiblePressAction) toggles the switch once; the swipe toggles nothing.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from .test_qml_icon_themes import _DIALOG_HELPERS, _RealSettings

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

SCALES = {'x1': {'setting': 100, 'phone': 1.0}, 'x3': {'setting': 150, 'phone': 2.0}}  # the brief: x1 and x3
TEXT_SCALE = {'x1': 1, 'x3': 3}  # m3.textScale of each where the setting is stored: setting x phone (by hand)


def _store_text_size(path, setting):
    """the «Text size» setting in the user's config file at `path`, as the app stores it (the driver's real SimpleConfig
    reads it): x3 is then 150 % for real, not the phone's 2.0 alone"""
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, 'config'), 'w', encoding='utf-8') as f:
        json.dump({'config_version': 3, 'qml_m3_text_scale': setting}, f)
SWIPES = (20, -20, 300, -300)  # the brief (px; up is negative)

# ------------------------------------------------------------------------------------------- the rows of Settings
_SETTINGS = r"""
ApplicationWindow {
    id: app
    width: 360
    height: JSON.parse(SCENE_JSON).height
    visible: true
    color: m3.surface
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn
    property var pushed: []
    function pushPage(page, props) { pushed.push('' + page) }

    SettingsTab { id: tab; anchors.fill: parent }
""" + _DIALOG_HELPERS + r"""
    function _flick() {
        return _findBy(tab, function (it) { return it.contentY !== undefined && it.boundsBehavior !== undefined })
    }
    function _findBy(item, pred) {
        if (!item)
            return null
        if (pred(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = _findBy(kids[i], pred)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return _findBy(item.contentItem, pred)
        return null
    }
    // every visible row built on M3ListItem: a headline, supportingMaxLines and the clicked signal of a button
    function _rows(item, out) {
        if (!item)
            return out
        if (item.headline !== undefined && item.supportingMaxLines !== undefined && item.clicked !== undefined
                && item.visible)
            out.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _rows(kids[i], out)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _rows(item.contentItem, out)
        return out
    }
    property var clicks: ({})
    function _row(headline) {
        var rows = _rows(tab, [])
        for (var i = 0; i < rows.length; i++)
            if (rows[i].headline === headline)
                return rows[i]
        return null
    }
    function _count(row) {
        if (clicks[row.headline] === undefined) {
            clicks[row.headline] = 0
            row.clicked.connect(function () { app.clicks[row.headline]++ })
        }
    }
    function _closeAll() {
        while (activeDialogs.length > 0) {
            var d = activeDialogs[activeDialogs.length - 1]
            d.close()
            tc.wait(400)
            if (activeDialogs.length > 0 && activeDialogs[activeDialogs.length - 1] === d)
                activeDialogs.pop()
        }
    }
    function rows() {
        return JSON.stringify(_rows(tab, []).map(function (r) { return r.headline }))
    }
    // g: { headline, kind: touch|mouse, dy, at: top|fits }
    function gesture(json) {
        var g = JSON.parse(json)
        _closeAll()
        pushed = []
        var fl = _flick()
        var maxY = Math.max(0, fl.contentHeight - fl.height)
        fl.contentY = 0
        tc.wait(50)
        var row = _row(g.headline)
        if (!row)
            return JSON.stringify({ found: false })
        _count(row)
        clicks[row.headline] = 0
        var top = Math.max(row.mapToItem(null, 0, 0).y, fl.mapToItem(null, 0, 0).y)
        var bottom = Math.min(row.mapToItem(null, 0, row.height).y, fl.mapToItem(null, 0, fl.height).y)
        var p = row.mapToItem(null, row.width / 2, 0)
        var y = (top + bottom) / 2
        var y0 = fl.contentY
        var state = !fl.interactive || maxY === 0 ? 'fits' : fl.contentY === 0 ? 'top' : 'other'
        _drag(g.kind, p.x, y, 0, g.dy)
        var top_ = activeDialogs.length > 0 ? activeDialogs[activeDialogs.length - 1] : null
        var out = { found: true, shown: bottom - top, clicked: clicks[row.headline], dialogs: activeDialogs.length,
                    title: top_ ? top_.title : null, pushed: pushed.slice(), moved: fl.contentY - y0, state: state,
                    drag: Qt.styleHints.startDragDistance, down: row.down, textScale: m3.textScale }
        _closeAll()
        return JSON.stringify(out)
    }
}
"""

# «Theme», «Text size», «Language» of the brief (SettingsTab's English headlines; their dialog has the same title)
NAMED = ['Theme', 'Text size', 'Language']


class TestSettingsRows(_RealSettings):
    SCENE = _SETTINGS
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        def one(scale, height, gestures):
            base = tempfile.mkdtemp(prefix='electrum-unittest-base-')
            try:
                path = os.path.join(base, 'electrum')
                _store_text_size(path, SCALES[scale]['setting'])
                steps = [['call', ['rows']]] + [['call', ['gesture', json.dumps(g)]] for g in gestures]
                return cls.play(steps, config='real', path=path, scene={'height': height}, **SCALES[scale])
            finally:
                shutil.rmtree(base, ignore_errors=True)

        cls.named = {}
        cls.every = {}
        named = [{'headline': h, 'kind': kind, 'dy': dy} for h in NAMED for kind in ('touch', 'mouse')
                 for dy in SWIPES + (0,)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            fn = {scale: pool.submit(one, scale, 800, named) for scale in SCALES}
            # a window where the whole tab fits: first the rows it shows, then the swipes on each
            listed = {scale: pool.submit(one, scale, 9000, []) for scale in SCALES}
            for scale in SCALES:
                cls.named[scale] = (named, fn[scale].result())
            fe = {}
            for scale in SCALES:
                found = listed[scale].result()[0]
                gestures = [{'headline': h, 'kind': 'touch', 'dy': dy} for h in found for dy in SWIPES]
                fe[scale] = (found, gestures, pool.submit(one, scale, 9000, gestures))
            for scale in SCALES:
                found, gestures, f = fe[scale]
                cls.every[scale] = (found, gestures, f.result())

    def test_a_swipe_at_the_top_opens_nothing_and_a_tap_opens_the_dialog(self):
        for scale, (gestures, results) in self.named.items():
            for g, r in zip(gestures, results[1:]):
                with self.subTest(scale=scale, **g):
                    self.assertEqual((r['found'], r['state'], r['textScale']), (True, 'top', TEXT_SCALE[scale]))
                    self.assertGreater(r['shown'], 0)
                    if g['dy'] == 0:
                        self.assertEqual((r['clicked'], r['dialogs'], r['title']), (1, 1, g['headline']))
                        continue
                    self.assertGreater(abs(g['dy']), r['drag'])
                    self.assertEqual((r['clicked'], r['dialogs'], r['pushed'], r['down']), (0, 0, [], False))
                    # the window is at its top: a finger moving up moves it, one moving down cannot
                    self.assertEqual(r['moved'] > 0, g['dy'] < 0, r['moved'])

    def test_a_swipe_on_every_row_acts_on_nothing(self):
        for scale, (found, gestures, results) in self.every.items():
            with self.subTest(scale=scale):
                self.assertEqual(found, EVERY_ROW)
            for g, r in zip(gestures, results[1:]):
                with self.subTest(scale=scale, **g):
                    self.assertEqual((r['found'], r['state'], r['textScale']), (True, 'fits', TEXT_SCALE[scale]))
                    self.assertGreater(abs(g['dy']), r['drag'])
                    self.assertEqual((r['clicked'], r['dialogs'], r['pushed'], r['moved']), (0, 0, [], 0))


# the rows built on M3ListItem the real Settings tab shows over a new config, no wallet and not on Android
# (SettingsTab.qml, read by hand, in the order of the tab; select rows, switch rows and the rows with their own
# onClicked). Not shown there, so not in the list: the rows SettingsTab shows on Android only («Update the network
# graph in the background», «Update every», «Only on unmetered networks (Wi-Fi)», «Only while charging» — with the
# gossip on as well —, «Write a log file…», «Share log file», «Share full log file»). Not there since track privacy-send
# (BR-276): «Synchronize labels», between «Create recoverable channels» and «Nostr Cosigner».
EVERY_ROW = ['Theme', 'Icon theme', 'Text size', 'Language', 'Increase brightness when displaying QR codes',
             'Base unit', 'Fiat Currency', 'Currency', 'Historic rates', 'Exchange rate provider',
             'Request authentication for payments', 'Biometric authentication', 'Protect secrets from screenshots',
             'Spend unconfirmed', 'Avoid spending from used addresses',
             'Create recoverable channels', 'Nostr Cosigner',
             'Enable debug logs (for developers)', 'Network', 'About']


# ------------------------------------------------------------------------------------- the rows that choose a value
_VALUE_SCRIPT = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[4])
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, QAbstractListModel, QModelIndex, Qt, pyqtProperty, pyqtSignal,
                          pyqtSlot)
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

m3dir, scene, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))

from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qebip39recovery import QEBip39RecoveryListModel


class Dummy(QObject):
    pass


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['phone']
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False


class Fx(QObject):  # what M3Amount reads (fiat off)
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'


class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._fx = Fx()
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx


class Servers(QAbstractListModel):  # the roles M3ServerConfig's list reads (qeserverlistmodel.py)
    ROLES = ('name', 'address', 'is_primary', 'is_connected', 'chain')
    ROWS = [{'name': 'one.example.org:50002:s', 'address': 'one.example.org', 'is_primary': True,
             'is_connected': True, 'chain': 'abc'},
            {'name': 'two.example.org:50002:s', 'address': 'two.example.org', 'is_primary': False,
             'is_connected': True, 'chain': 'abc'},
            {'name': 'three.example.org:50002:s', 'address': 'three.example.org', 'is_primary': False,
             'is_connected': False, 'chain': ''}]
    def rowCount(self, index=QModelIndex()): return len(self.ROWS)
    def roleNames(self): return {Qt.ItemDataRole.UserRole + i: r.encode() for i, r in enumerate(self.ROLES)}
    def data(self, index, role):
        return self.ROWS[index.row()][self.ROLES[role - Qt.ItemDataRole.UserRole]]
    @pyqtProperty(int, constant=True)
    def chaintips(self): return 1


class Network(QObject):
    def __init__(self):
        super().__init__()
        self._servers = Servers()
        self.calls = []
    @pyqtProperty(QObject, constant=True)
    def serverListModel(self): return self._servers
    @pyqtProperty(bool, constant=True)
    def autoConnectDefined(self): return True
    @pyqtProperty(bool, constant=True)
    def autoConnect(self): return False
    @pyqtProperty(bool, constant=True)
    def oneServer(self): return False
    @pyqtProperty(str, constant=True)
    def server(self): return 'initial.example.org:50002:s'
    @pyqtSlot(str, result=bool)
    def isValidServerAddress(self, a): return True
    @pyqtSlot(str, bool, bool)
    def setServerParameters(self, server, auto, one): self.calls.append(server)


class Bip39(QEBip39RecoveryListModel):
    # the real list model; its scan gives three accounts at once (no seed is derived)
    def __init__(self, parent=None):
        super().__init__(None, parent)
    @pyqtSlot(str, str)
    @pyqtSlot(str, str, str)
    def startScan(self, wallet_type, seed, seed_extra_words=None):
        for n in range(3):
            self.addAccount({'description': 'Account %d' % n, 'derivation_path': "m/84'/0'/%d'" % n,
                             'script_type': 'p2wpkh'})
        self.state = QEBip39RecoveryListModel.State.Success


qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(Bip39, 'org.electrum', 1, 0, 'Bip39RecoveryListModel')
sc = SimpleConfig({'electrum_path': args['path']})
if args.get('store'):  # the «Text size» setting stored as the user stores it (else the theme reads 100 %)
    sc.set_key('qml_m3_text_scale', args['setting'], save=True)
config = QEConfig(sc)
engine = QQmlEngine()
ctx = engine.rootContext()
objs = [config, AppController(), Daemon(), Network()]
for name, o in zip(('Config', 'AppController', 'Daemon', 'Network'), objs):
    ctx.setContextProperty(name, o)
ctx.setContextProperty('FixedFont', QFont('Roboto'))
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       'import QtTest\nimport org.electrum 1.0\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)
t0 = time.monotonic()
while time.monotonic() - t0 < 0.8:
    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
    time.sleep(0.005)
results = []
for g in args['gestures']:
    r = json.loads(getattr(w, g.get('fn', 'gesture'))(json.dumps(g)))
    r['setServer'] = objs[3].calls[:]
    results.append(r)
print('JSON ' + json.dumps({'results': results}), flush=True)
os._exit(0)
"""

# the window of every value scene, the screen as %SCREEN%, and the gesture: g { kind, dy, value } — `value` names the
# row (its headline, or a provider's npub); the answer: what the screen chose and whether it is still open
_VALUE_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: %HEIGHT%
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property int accepted: 0
%SCREEN%
    TestCase { id: tc; when: false; name: 'gestures' }
    function _drag(kind, x0, y0, dx, dy) {
        var steps = 20
        var target = app.contentItem
        if (kind === 'touch') {
            var s = tc.touchEvent(target)
            s.press(0, target, x0, y0); s.commit()
            for (var i = 1; i <= steps; i++) {
                tc.wait(8)
                s = tc.touchEvent(target); s.move(0, target, x0 + dx * i / steps, y0 + dy * i / steps); s.commit()
            }
            s = tc.touchEvent(target); s.release(0, target, x0 + dx, y0 + dy); s.commit()
        } else if (dx === 0 && dy === 0) {
            tc.mouseClick(target, x0, y0)
        } else {
            tc.mousePress(target, x0, y0)
            for (var j = 1; j <= steps; j++) {
                tc.wait(8)
                tc.mouseMove(target, x0 + dx * j / steps, y0 + dy * j / steps)
            }
            tc.mouseRelease(target, x0 + dx, y0 + dy)
        }
        tc.wait(400)
    }
    function _find(item, pred) {
        if (!item)
            return null
        if (pred(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = _find(kids[i], pred)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return _find(item.contentItem, pred)
        return null
    }
    // the nearest Flickable that can move at all (a list that fits counts as none: nothing there can move)
    function _flick(item) {
        for (var p = item.parent; p; p = p.parent)
            if (p.contentY !== undefined && p.boundsBehavior !== undefined && p.interactive
                    && p.contentHeight > p.height)
                return p
        return null
    }
    // every list of the screen at its top: a row a gesture before scrolled far away has no delegate to be found
    function _toTop(item) {
        if (!item)
            return
        if (item.contentY !== undefined && item.boundsBehavior !== undefined && item.originY !== undefined)
            item.contentY = item.originY - item.topMargin
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _toTop(kids[i])
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _toTop(item.contentItem)
    }
    function gesture(json) {
        var g = JSON.parse(json)
        _toTop(dialog.contentItem)
        tc.wait(100)
        var row = _row(g.value)
        if (!row)
            return JSON.stringify({ found: false })
        var fl = _flick(row)
        if (fl) {  // the list at its top (above its first row: its top margin)
            fl.contentY = fl.originY - fl.topMargin
            tc.wait(100)
        }
        var y0 = fl ? fl.contentY : 0
        var state = !fl ? 'fits' : fl.atYBeginning ? 'top' : 'other'
        // the middle of what the row shows of itself in the view that holds it
        var view = row.parent
        while (view && view.contentY === undefined)
            view = view.parent
        var top = Math.max(row.mapToItem(app.contentItem, 0, 0).y, view.mapToItem(app.contentItem, 0, 0).y)
        var bottom = Math.min(row.mapToItem(app.contentItem, 0, row.height).y,
                              view.mapToItem(app.contentItem, 0, view.height).y)
        var p = row.mapToItem(app.contentItem, row.width / 2, 0)
        var before = _chosen()
        _drag(g.kind, p.x, (top + bottom) / 2, 0, g.dy)
        return JSON.stringify({ found: true, state: state, moved: fl ? fl.contentY - y0 : 0, before: before,
                                chosen: _chosen(), accepted: app.accepted, shown: bottom - top,
                                drag: Qt.styleHints.startDragDistance, textScale: m3.textScale })
    }
}
"""

_SCREENS = {
    # the provider list over a stand-in helper: three providers, the second one chosen before
    'nostr': r"""
    QtObject {
        id: helper
        signal offersUpdated()
        property var availableSwapServers: ListModel {
            id: servers
            function indexFor(npub) {
                for (var i = 0; i < servers.count; i++)
                    if (servers.get(i).npub === npub)
                        return i
                return -1
            }
            ListElement { npub: 'npub-a'; server_pubkey: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'; color: '#aa0000'
                          percentage_fee: 0.5; mining_fee: 1000; timestamp: 'today'; max_forward_amount: 100000
                          max_reverse_amount: 100000 }
            ListElement { npub: 'npub-b'; server_pubkey: 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'; color: '#00aa00'
                          percentage_fee: 0.4; mining_fee: 1000; timestamp: 'today'; max_forward_amount: 100000
                          max_reverse_amount: 100000 }
            ListElement { npub: 'npub-c'; server_pubkey: 'cccccccccccccccccccccccccccccccc'; color: '#0000aa'
                          percentage_fee: 0.3; mining_fee: 1000; timestamp: 'today'; max_forward_amount: 100000
                          max_reverse_amount: 100000 }
        }
    }
    NostrSwapServersDialog {
        id: dialog
        swaphelper: helper
        selectedPubkey: 'npub-b'
        onAccepted: app.accepted++
        Component.onCompleted: open()
    }
    // a provider's row: the ItemDelegate of the list's delegate whose index holds that npub
    function _row(npub) {
        var lv = _find(dialog.contentItem, function (it) { return it.itemAtIndex !== undefined })
        for (var i = 0; i < lv.count; i++)
            if (helper.availableSwapServers.get(i).npub === npub)
                return _find(lv.itemAtIndex(i), function (it) { return it._current !== undefined })
        return null
    }
    function _chosen() { return { value: dialog.selectedPubkey, opened: dialog.opened } }
""",
    # the accounts BIP39 recovery found (the stand-in scan: three)
    'bip39': r"""
    BIP39RecoveryDialog {
        id: dialog
        parent: Overlay.overlay
        seed: 'stand-in'
        walletType: 'standard'
        onAccepted: app.accepted++
        Component.onCompleted: open()
    }
    function _row(headline) {
        return _find(dialog.contentItem, function (it) { return it.headline === headline && it.clicked !== undefined })
    }
    function _chosen() { return { value: dialog.derivationPath, opened: dialog.opened } }
""",
    # the server settings over the stand-in Network: three servers, the field starts with Network.server
    'server': r"""
    ServerConfigDialog {
        id: dialog
        Component.onCompleted: open()
    }
    function _row(headline) {
        return _find(dialog.contentItem, function (it) { return it.headline === headline && it.clicked !== undefined })
    }
    function _chosen() {
        var conf = _find(dialog.contentItem, function (it) { return it.serverConnectMode !== undefined })
        return { value: conf.address, opened: dialog.opened }
    }
""",
}

# what each screen holds before a gesture (written by hand from the scenes above), the row the gestures start on, and
# what a tap on it chooses: the provider and the account close their dialog (accepted), a server goes into the field.
# `x3`: the text scale of the screen's x3 run. The Nostr providers run at a real x3 (150 % stored x the phone's 2.0).
# BIP39 recovery and the server settings run at x2 (the phone's 2.0 alone, the setting not stored): at a real x3 the
# scene cannot hold the row — BIP39's list gets no height in the 360 x 800 window, ServerConfig's Ok button stands
# over its footer and takes the press (review B of this track, at its tip and at the base alike; not this track's
# screens to change). `state`: where the screen's list stands at the gestures' start, each scale (the scene's
# geometry, read on the base product, which has no guard): the list fits, or it scrolls and stands at its top.
VALUE_ROWS = {
    'nostr': {'row': 'npub-a', 'before': 'npub-b', 'tapped': 'npub-a', 'closes': True, 'x3': 3,
              'state': {'x1': 'fits', 'x3': 'top'}},
    'bip39': {'row': 'Account 0', 'before': '', 'tapped': "m/84'/0'/0'", 'closes': True, 'x3': 2,
              'state': {'x1': 'fits', 'x3': 'top'}},
    'server': {'row': 'two.example.org', 'before': 'initial.example.org:50002:s', 'tapped': 'two.example.org:50002:s',
               'closes': False, 'x3': 2, 'state': {'x1': 'fits', 'x3': 'fits'}},
}


def run_value(screen, scale, gestures):
    return run_scene(_SCREENS[screen], scale, gestures, store=VALUE_ROWS[screen]['x3'] == 3)


def run_scene(screen, scale, gestures, store=True, height=800):
    """the window of _VALUE_SCENE with `screen` in it; `store`: the «Text size» setting stored in the config"""
    text = _VALUE_SCENE.replace('%SCREEN%', screen).replace('%HEIGHT%', str(height))
    base = tempfile.mkdtemp(prefix='electrum-unittest-swipe-rows-')
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = dict(SCALES[scale], gestures=gestures, path=base, store=store)
        proc = subprocess.run([sys.executable, '-c', _VALUE_SCRIPT, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=600, cwd=ROOT)
    finally:
        os.unlink(f.name)
        shutil.rmtree(base, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    warnings = [x for x in proc.stderr.splitlines() if 'qml' in x.lower() and ('error' in x.lower() or 'unable' in x.lower()
                                                                               or 'typeerror' in x.lower())]
    if warnings:
        raise AssertionError('QML warnings: ' + '\n'.join(warnings[:10]))
    return out['results']


class TestValueRows(unittest.TestCase):
    """BIP39 recovery, the server settings, the Nostr providers: swipes first (touch and mouse), then one tap (a touch
    tap in one run; in another run a mouse swipe up and then a mouse click: the tap may end the dialog). Where the
    list stands at its top, the swipe up before each tap is one the list takes: the tap then measures that the row
    is not left dead by it (the Nostr providers at x3)"""

    @classmethod
    def setUpClass(cls):
        runs = []
        for screen, row in VALUE_ROWS.items():
            for scale in SCALES:
                swipes = [{'kind': kind, 'dy': dy, 'value': row['row']} for kind in ('touch', 'mouse') for dy in SWIPES]
                runs.append((screen, scale, swipes + [{'kind': 'touch', 'dy': 0, 'value': row['row']}]))
                runs.append((screen, scale, [{'kind': 'mouse', 'dy': -300, 'value': row['row']},
                                             {'kind': 'mouse', 'dy': 0, 'value': row['row']}]))
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [(r, pool.submit(run_value, *r)) for r in runs]
            cls.results = [(r, f.result()) for r, f in futures]

    def test_a_swipe_chooses_nothing_and_a_tap_chooses(self):
        for (screen, scale, gestures), results in self.results:
            want = VALUE_ROWS[screen]
            for g, r in zip(gestures, results):
                with self.subTest(screen=screen, scale=scale, **g):
                    self.assertTrue(r['found'])
                    self.assertEqual(r['textScale'], want['x3'] if scale == 'x3' else TEXT_SCALE[scale])
                    self.assertGreater(r['shown'], 0)
                    self.assertEqual(r['before'], {'value': want['before'], 'opened': True})
                    if g['dy'] == 0:
                        self.assertEqual(r['chosen'], {'value': want['tapped'], 'opened': not want['closes']})
                        self.assertEqual(r['accepted'], 1 if want['closes'] else 0)
                        continue
                    self.assertGreater(abs(g['dy']), r['drag'])
                    self.assertEqual((r['chosen'], r['accepted'], r['setServer']),
                                     ({'value': want['before'], 'opened': True}, 0, []))
                    # the screen's list where the row is: it fits (the defect's case), or it stands at its top
                    self.assertEqual(r['state'], want['state'][scale])
                    self.assertEqual(r['moved'] > 0, r['state'] == 'top' and g['dy'] < 0, r['moved'])


# Open channel: the driver and the stand-ins of test_qml_max_switch_swipe (the real OpenChannelDialog over a recording
# ChannelOpener), with the search giving three nodes and the choice of one recorded
_NODES = "[{'alias': 'Node %d' % n, 'nodeIdPrefix': '02%02d' % n, 'channels': 10 + n, 'channelOpen': False, " \
         "'otherDevice': False} for n in range(3)]"


def _open_channel_script():
    from .test_qml_max_switch_swipe import _SCRIPT
    script = _SCRIPT
    for old, new in (('    def searchResults(self): return []', '    def searchResults(self): return ' + _NODES),
                     ('    def chooseSearchResult(self, i): pass',
                      "    def chooseSearchResult(self, i): CALLS.append(('chooseSearchResult', i))")):
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    return script


_OPEN_CHANNEL_SCREEN = r"""
    OpenChannelDialog { id: dialog; Component.onCompleted: open() }
    function _row(headline) {
        // the search in use (its field focused): the results show only then (BR-498)
        _find(dialog.contentItem, function (it) { return it.riseToTop === true }).field.forceActiveFocus()
        tc.wait(50)
        return _find(dialog.contentItem, function (it) { return it.headline === headline && it.clicked !== undefined })
    }
    function _chosen() { return { value: '', opened: dialog.opened } }
    function info() { return '{}' }
"""


# the window of Open channel: phone-high at x1; at x3 the results stand lower than a phone shows at the window's top,
# so the window is taller there; where the results stand at the gestures' start (the scene's geometry, read on the
# base product, which has no guard)
OPEN_CHANNEL_HEIGHT = {'x1': 800, 'x3': 1600}
OPEN_CHANNEL_STATE = {'x1': 'top', 'x3': 'top'}


def run_open_channel(scale, gestures):
    from .test_qml_max_switch_swipe import RU, MAX_SATS
    text = _VALUE_SCENE.replace('%SCREEN%', _OPEN_CHANNEL_SCREEN).replace('%HEIGHT%', str(OPEN_CHANNEL_HEIGHT[scale]))
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = dict(SCALES[scale], ru=[[c, s, t] for (c, s), t in RU.items()], max_sats=MAX_SATS,
                    gestures=[dict(g, start='off') for g in gestures])
        proc = subprocess.run([sys.executable, '-c', _open_channel_script(), M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=600, cwd=ROOT)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out['results']


class TestSearchResultRow(unittest.TestCase):
    """Open channel: a node of the search results (the second of three); a swipe chooses no node, a tap chooses it
    (chooseSearchResult(1) asked of the opener once)"""

    @classmethod
    def setUpClass(cls):
        swipes = [{'kind': kind, 'dy': dy, 'value': 'Node 1'} for kind in ('touch', 'mouse') for dy in SWIPES]
        taps = [{'kind': kind, 'dy': 0, 'value': 'Node 1'} for kind in ('touch', 'mouse')]
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {scale: pool.submit(run_open_channel, scale, swipes + taps) for scale in SCALES}
            cls.results = {scale: (swipes + taps, f.result()) for scale, f in futures.items()}

    def test_a_swipe_chooses_no_node_and_a_tap_chooses_it(self):
        for scale, (gestures, results) in self.results.items():
            for g, r in zip(gestures, results):
                with self.subTest(scale=scale, kind=g['kind'], dy=g['dy']):
                    self.assertTrue(r['found'])
                    self.assertEqual(r['textScale'], TEXT_SCALE[scale])
                    self.assertGreater(r['shown'], 0)
                    self.assertEqual(r['before'], {'value': '', 'opened': True})
                    if g['dy'] == 0:
                        self.assertEqual((r['calls'], r['chosen']),
                                         ([['chooseSearchResult', 1]], {'value': '', 'opened': True}))
                        continue
                    self.assertGreater(abs(g['dy']), r['drag'])
                    self.assertEqual((r['calls'], r['chosen']), ([], {'value': '', 'opened': True}))
                    self.assertEqual(r['state'], OPEN_CHANNEL_STATE[scale])
                    self.assertEqual(r['moved'] > 0, r['state'] == 'top' and g['dy'] < 0, r['moved'])


# ------------------------------------------------------------------- a row that moves under a finger that stays still
# A finger down on a row, the row moved under it while it stays still (content above it changed: a row inserted at the
# top of a list — a new transaction in History —, a layout change), the finger lifted where it was put down. No finger
# moved: that is a tap, and the row the finger pressed emits clicked, as before the guard (when it is lifted Qt
# measures the press point in the row's new place, past startDragDistance from where it was). Then the row must take
# the next taps: before review round 1 the guard took that measure for a swipe after the finger was up and left the
# row's mask empty for good (review finding A-F1).
_POINTER = r"""
    function _at(kind, phase, x, y) {
        var target = app.contentItem
        if (kind === 'mouse') {
            if (phase === 'press') tc.mousePress(target, x, y)
            else tc.mouseRelease(target, x, y)
            return
        }
        var s = tc.touchEvent(target)
        if (phase === 'press') s.press(0, target, x, y)
        else s.release(0, target, x, y)
        s.commit()
    }
    // the middle of what `row` shows of itself in `view` (the item that clips it), in the window
    function _middleIn(row, view) {
        var top = Math.max(row.mapToItem(app.contentItem, 0, 0).y, view.mapToItem(app.contentItem, 0, 0).y)
        var bottom = Math.min(row.mapToItem(app.contentItem, 0, row.height).y,
                              view.mapToItem(app.contentItem, 0, view.height).y)
        var p = row.mapToItem(app.contentItem, row.width / 2, 0)
        return { x: p.x, y: (top + bottom) / 2, shown: bottom - top }
    }
    function _tapAt(kind, p) {
        _at(kind, 'press', p.x, p.y)
        tc.wait(20)
        _at(kind, 'release', p.x, p.y)
        tc.wait(400)
    }
"""

# M3ListItem rows: one in a Flickable under a block whose height changes (`by` px), and the rows of a ListView whose
# model gets a row at the top
_SHIFT_SCREEN = r"""
    property var clicked: []
    Flickable {
        id: fl
        anchors.fill: parent
        contentHeight: col.implicitHeight
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds
        ColumnLayout {
            id: col
            width: parent.width
            spacing: 0
            Item { id: above; Layout.fillWidth: true; Layout.preferredHeight: 100 }
            M3ListItem { id: single; Layout.fillWidth: true; headline: 'Row'; supporting: 'Light'
                         onClicked: app.clicked.push('Row') }
            ListView {
                id: lv
                Layout.fillWidth: true
                Layout.preferredHeight: contentHeight
                interactive: false
                model: ListModel { id: lm }
                delegate: M3ListItem { width: ListView.view.width; headline: name; supporting: 'tx'
                                       onClicked: app.clicked.push(name) }
            }
        }
    }
""" + _POINTER + r"""
    // g: { shape: shift|insert, kind: touch|mouse, by }
    function shiftRow(json) {
        var g = JSON.parse(json)
        above.Layout.preferredHeight = 100
        lm.clear()
        lm.append({ name: 'a' })
        lm.append({ name: 'b' })
        tc.wait(100)
        var row = g.shape === 'shift' ? single : lv.itemAtIndex(0)
        var y0 = row.mapToItem(app.contentItem, 0, 0).y
        var p = _middleIn(row, app.contentItem)
        clicked = []
        _at(g.kind, 'press', p.x, p.y)
        tc.wait(50)
        if (g.shape === 'shift')
            above.Layout.preferredHeight = 100 + g.by
        else
            lm.insert(0, { name: 'new' })
        tc.wait(100)
        var out = { name: row.headline, shifted: row.mapToItem(app.contentItem, 0, 0).y - y0,
                    inserted: g.shape === 'insert' ? lv.itemAtIndex(0).height : 0, drag: Qt.styleHints.startDragDistance,
                    textScale: m3.textScale, state: fl.interactive ? 'scrolls' : 'fits' }
        _at(g.kind, 'release', p.x, p.y)
        tc.wait(400)
        out.onRelease = clicked.slice()
        clicked = []
        var q = _middleIn(row, app.contentItem)
        out.shown = q.shown
        _tapAt(g.kind, q)
        out.tap1 = clicked.slice()
        clicked = []
        _tapAt(g.kind, q)
        out.tap2 = clicked.slice()
        return JSON.stringify(out)
    }
"""

# the Nostr providers (the screen of TestValueRows): a provider put at the top of the list under the still finger;
# the click chooses and closes the dialog, so the dialog is opened again (M3DialogBase takes a new choice then), the
# row brought into view at the list's top and tapped once more
_NOSTR_SHIFT = r"""
    function shiftProvider(json) {
        var g = JSON.parse(json)
        var lv = _find(dialog.contentItem, function (it) { return it.itemAtIndex !== undefined })
        lv.contentY = lv.originY - lv.topMargin
        tc.wait(100)
        var row = _row(g.value)
        var y0 = row.mapToItem(app.contentItem, 0, 0).y
        var p = _middleIn(row, lv)
        _at(g.kind, 'press', p.x, p.y)
        tc.wait(50)
        helper.availableSwapServers.insert(0, { npub: 'npub-new', server_pubkey: 'dddddddddddddddddddddddddddddddd',
                                                color: '#aaaa00', percentage_fee: 0.2, mining_fee: 1000,
                                                timestamp: 'today', max_forward_amount: 100000,
                                                max_reverse_amount: 100000 })
        tc.wait(100)
        var out = { shifted: row.mapToItem(app.contentItem, 0, 0).y - y0, drag: Qt.styleHints.startDragDistance,
                    textScale: m3.textScale }
        _at(g.kind, 'release', p.x, p.y)
        tc.wait(400)
        out.onRelease = _chosen()
        out.accepted = app.accepted
        dialog.open()
        tc.wait(400)
        dialog.selectedPubkey = 'npub-b'
        lv.positionViewAtIndex(helper.availableSwapServers.indexFor(g.value), ListView.Beginning)
        tc.wait(100)
        var q = _middleIn(row, lv)
        out.shown = q.shown
        _tapAt(g.kind, q)
        out.tapAfter = _chosen()
        out.acceptedAfter = app.accepted
        return JSON.stringify(out)
    }
"""


class TestRowMovedUnderAStillFinger(unittest.TestCase):
    """M3ListItem (a row under a block that grows or shrinks; the rows of a list that gets a row at its top) and the
    Nostr provider row (a provider put at the top of the list), touch and mouse, x1 and x3: the finger's lift is a
    tap of the row it pressed, and the next taps on that row act (review finding A-F1)"""
    ROWS = [{'fn': 'shiftRow', 'shape': 'shift', 'by': 30, 'kind': 'touch'},
            {'fn': 'shiftRow', 'shape': 'shift', 'by': -30, 'kind': 'touch'},
            {'fn': 'shiftRow', 'shape': 'shift', 'by': 30, 'kind': 'mouse'},
            {'fn': 'shiftRow', 'shape': 'insert', 'kind': 'touch'},
            {'fn': 'shiftRow', 'shape': 'insert', 'kind': 'mouse'}]

    @classmethod
    def setUpClass(cls):
        with ThreadPoolExecutor(max_workers=6) as pool:
            rows = {scale: pool.submit(run_scene, _SHIFT_SCREEN, scale, cls.ROWS, height=1600) for scale in SCALES}
            # (one process per gesture: the click ends the dialog's first choice)
            nostr = {(scale, kind): pool.submit(run_scene, _SCREENS['nostr'] + _POINTER + _NOSTR_SHIFT, scale,
                                                [{'fn': 'shiftProvider', 'kind': kind, 'value': 'npub-a'}])
                     for scale in SCALES for kind in ('touch', 'mouse')}
            cls.rows = {scale: f.result() for scale, f in rows.items()}
            cls.nostr = {k: f.result()[0] for k, f in nostr.items()}

    def test_a_row_moved_under_a_still_finger_is_tapped_and_takes_the_next_taps(self):
        for scale, results in self.rows.items():
            for g, r in zip(self.ROWS, results):
                with self.subTest(scale=scale, shape=g['shape'], by=g.get('by'), kind=g['kind']):
                    self.assertEqual((r['textScale'], r['state']), (TEXT_SCALE[scale], 'fits'))
                    name = 'Row' if g['shape'] == 'shift' else 'a'
                    self.assertEqual(r['name'], name)
                    # the state is produced: the row moved past startDragDistance under the finger, it is in view
                    self.assertEqual(r['shifted'], g['by'] if g['shape'] == 'shift' else r['inserted'])
                    self.assertGreater(abs(r['shifted']), r['drag'])
                    self.assertGreater(r['shown'], 0)
                    self.assertEqual((r['onRelease'], r['tap1'], r['tap2']), ([name], [name], [name]))

    def test_a_provider_row_moved_under_a_still_finger_is_tapped_and_takes_the_next_tap(self):
        for (scale, kind), r in self.nostr.items():
            with self.subTest(scale=scale, kind=kind):
                self.assertEqual(r['textScale'], TEXT_SCALE[scale])
                self.assertGreater(abs(r['shifted']), r['drag'])
                self.assertGreater(r['shown'], 0)
                self.assertEqual((r['onRelease'], r['accepted']), ({'value': 'npub-a', 'opened': False}, 1))
                # the dialog opened again, npub-b chosen by hand: the tap chooses npub-a and closes it (a second accept)
                self.assertEqual((r['tapAfter'], r['acceptedAfter']), ({'value': 'npub-a', 'opened': False}, 2))


# --------------------------------------------------------------------------------- M3SwitchRow and TalkBack's tap
# TalkBack's double tap calls the row's accessiblePressAction(): clicked with no press. After a swipe that starts on
# the row — one the window takes (at its top, a swipe up), one the row keeps (a swipe down) — it toggles the switch
# once, as after no gesture at all; the swipe itself toggles nothing (review finding A-F3)
_SWITCH_SCREEN = r"""
    Flickable {
        id: fl
        anchors.fill: parent
        contentHeight: col.implicitHeight
        interactive: true
        boundsBehavior: Flickable.StopAtBounds
        ColumnLayout {
            id: col
            width: parent.width
            spacing: 0
            M3SwitchRow {
                id: sw
                property bool value: false
                property int n: 0
                Layout.fillWidth: true
                headline: 'Switch row'
                checked: value
                onUserToggled: (c) => { value = c; n++ }
            }
            Item { Layout.fillWidth: true; Layout.preferredHeight: 3000 }
        }
    }
    function switchA11y(json) {
        var g = JSON.parse(json)
        fl.contentY = 0
        sw.value = false
        sw.n = 0
        tc.wait(100)
        var p = sw.mapToItem(app.contentItem, sw.leftPadding + 8, sw.height / 2)  // on the headline
        var out = { state: fl.contentY === 0 ? 'top' : 'other', drag: Qt.styleHints.startDragDistance,
                    textScale: m3.textScale }
        if (g.dy !== 0)
            _drag(g.kind, p.x, p.y, 0, g.dy)
        out.moved = fl.contentY
        out.bySwipe = sw.n
        sw.accessiblePressAction()
        tc.wait(100)
        out.byPress = sw.n - out.bySwipe
        out.value = sw.value
        return JSON.stringify(out)
    }
"""


class TestSwitchRowAccessiblePress(unittest.TestCase):
    GESTURES = [{'fn': 'switchA11y', 'kind': kind, 'dy': dy} for kind in ('touch', 'mouse') for dy in (-40, 40)] \
        + [{'fn': 'switchA11y', 'kind': 'touch', 'dy': 0}]

    @classmethod
    def setUpClass(cls):
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {scale: pool.submit(run_scene, _SWITCH_SCREEN, scale, cls.GESTURES) for scale in SCALES}
            cls.results = {scale: f.result() for scale, f in futures.items()}

    def test_talkback_toggles_after_a_swipe_on_the_row(self):
        for scale, results in self.results.items():
            for g, r in zip(self.GESTURES, results):
                with self.subTest(scale=scale, kind=g['kind'], dy=g['dy']):
                    self.assertEqual((r['textScale'], r['state']), (TEXT_SCALE[scale], 'top'))
                    if g['dy'] != 0:
                        self.assertGreater(abs(g['dy']), r['drag'])
                    # at its top the window moves for a finger going up only
                    self.assertEqual(r['moved'] > 0, g['dy'] < 0, r['moved'])
                    self.assertEqual((r['bySwipe'], r['byPress'], r['value']), (0, 1, True))


if __name__ == '__main__':
    unittest.main()
