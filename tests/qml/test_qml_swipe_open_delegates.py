"""Platurum, track swipe-guard-3 (BR-149): a vertical swipe that starts on a list delegate (Addresses: an address, a
coin; Channels: a channel; Invoices, Requests: an invoice, a request) or on a navigation chip (Home, Settings) opens
nothing; a tap opens what it opens today; a long press acts as today.

The cure is in the shared controls — controls/M3AddressDelegate.qml, M3CoinDelegate.qml, M3ChannelDelegate.qml,
M3InvoiceDelegate.qml, M3Chip.qml — the three blocks of M3ListItem (BR-76): M3SwipeGuard, a containment mask empty only
while the swipe is seen and the finger is down, a passive PointHandler. The seed keyboard's suggestion chips opt out
(swipeGuarded: false): they stay exactly as before. Behaviour only (no product file is read as text); offscreen Qt in
a subprocess with the app's Material style and Roboto; the gestures are real pointer events — touch sequences of
QtTest's TestCase (the path Qt for Android delivers a finger through) and mouse drags. The expected values are
literals written here by hand: what the cell's own model rows open (their address, txid, cid, key), the route of the
network page, the words of the seed keyboard.

The defect (the base product, no guard): a window's Flickable (StopAtBounds) takes a swipe from the item under the
finger only while it can move that way; at its top a swipe down, at its bottom a swipe up, and any swipe while the
content fits stay with the item, and Qt emits clicked when the finger is released inside it — on a row (72 high) a
swipe of 20 px, on a chip (32 high) a slide inside it or a finger that goes out and comes back.

- TestDelegates: the four delegate files in lists built as their call sites build them (AddressesPage: a Loader in a
  DelegateModel's delegate choosing M3AddressDelegate or M3CoinDelegate, with onPressAndHold; ChannelsTab: the
  delegate in an Item; InvoicesPage and RequestsPage: M3InvoiceDelegate in a DelegateModel, onPressAndHold sets the
  current row) over a stand-in model with the roles the delegates read; the pages themselves are not instantiated
  (they need a whole wallet). Each list fits its window (3 rows), or scrolls (30 rows) and stands at its top or at its
  bottom; x1 and x3. Gestures on one row: swipes of +20, -20, +300, -300 px (touch, quick and slow after a 400 ms
  rest; mouse), a slide inside the row up and down, a finger that goes 40 px out and comes back; none opens, none
  makes a long press, the window moved exactly where it can move; after each, a tap on the same row opens it (the row
  is never left dead). A tap (touch, mouse) opens the row; a long press (1200 ms) acts as today — the call site's
  onPressAndHold where it has one (no click), the click where it has none (Channels). TalkBack's double tap
  (accessiblePressAction) after a swipe the row kept and after one the window took opens the row once.
- TestDelegateMovedUnderAStillFinger: a row the finger rests on moves under it (a row inserted at the top of the
  model; the list scrolled by 40 px): the lift is a tap of that row (as before the guard), and the next two taps open
  it (review finding A-F1 of BR-76, the dead row).
- TestChipMovedUnderAStillFinger: the same for a chip (review findings A-F1, B-F1 of BR-149): real M3Chips in a list —
  Home's chips sit below content that changes its height while the wallet syncs — a chip inserted above the one the
  finger rests on (the list fits), the list scrolled by 20 and by 40 px (it scrolls, at its top); the lift is a tap of
  that chip, the next two taps open it.
- TestKeyboardAfterASwipe: Space and Select on the focused item after a vertical swipe it kept (review finding B-F2 of
  BR-149): each of the five places and a real M3Chip, in a list that fits; the swipe opened nothing, each key opens
  the item once and makes no long press, as on the base product and as with no swipe before the keys.
- TestHomeChips, TestSettingsChips: the REAL HomeTab and SettingsTab (the driver of test_qml_icon_themes, the network
  of test_qml_home_chips in the state that shows every chip): every chip — Home's six, Settings' two — slid inside
  (touch, mouse) where the tab fits opens nothing and a tap opens the network page; on the first and the last chip of
  each tab the whole set of gestures, the tab fitting and scrolling (Home: at its top and at its bottom; Settings: at
  its bottom, the chips are its last item), x1 and x3, each followed by a tap that opens; a long press opens as a tap
  (no chip has onPressAndHold); TalkBack's double tap after a swipe opens the page once.
- TestOtherChips: the seed keyboard's suggestion (the real M3SeedKeyboard over a stand-in field): a tap and a slide up
  or down inside the chip pick the word, as before the guard (the suggestions opt out); a checkable chip built as
  AddressesPage's «Show Used»: a tap toggles it once, and so does a slide inside it, as before the guard — the guard
  does not reach a checkable chip: Qt sets the check state on the release by whether the point is inside the chip,
  and the PointHandler has given the mask back by then (it gets the release first). Unchanged, not cured: the track
  report names it.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from . import test_qml_icon_themes as theme_cells
from .test_qml_home_chips import EVERYTHING, SETS as HOME_SETS
from .test_qml_swipe_open_rows import SCALES, SWIPES, TEXT_SCALE, _store_text_size

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# ------------------------------------------------------------------------------------------- pointer gestures (QML)
# _shape(g, item, p): the gesture g starting at p (the middle of what `item` shows of itself, in the window):
#   tap (20 ms), hold (1200 ms), swipe (by dy; pace quick: 20 moves of 8 ms; slow: a 400 ms rest first, 20 moves of
#   30 ms), slide (from 4 px inside the item's top edge to 4 px inside its bottom edge, dy > 0, or back up, dy < 0),
#   back (40 px out, dy's sign, and back to the start; lifted there)
_GESTURES = r"""
    TestCase { id: tc; when: false; name: 'gestures' }
    function _ev(kind, phase, x, y) {
        var target = app.contentItem
        if (kind === 'mouse') {
            if (phase === 'press') tc.mousePress(target, x, y)
            else if (phase === 'move') tc.mouseMove(target, x, y)
            else tc.mouseRelease(target, x, y)
            return
        }
        var s = tc.touchEvent(target)
        if (phase === 'press') s.press(0, target, x, y)
        else if (phase === 'move') s.move(0, target, x, y)
        else s.release(0, target, x, y)
        s.commit()
    }
    function _path(kind, x, y, path, rest, pause) {
        _ev(kind, 'press', x, y)
        tc.wait(rest)
        var at = y
        for (var k = 0; k < path.length; k++) {
            var to = y + path[k]
            for (var i = 1; i <= 20; i++) {
                tc.wait(pause)
                _ev(kind, 'move', x, at + (to - at) * i / 20)
            }
            at = to
        }
        _ev(kind, 'release', x, at)
        tc.wait(400)
    }
    function _middleIn(item, view) {
        var top = Math.max(item.mapToItem(app.contentItem, 0, 0).y, view.mapToItem(app.contentItem, 0, 0).y)
        var bottom = Math.min(item.mapToItem(app.contentItem, 0, item.height).y,
                              view.mapToItem(app.contentItem, 0, view.height).y)
        var p = item.mapToItem(app.contentItem, item.width / 2, 0)
        return { x: p.x, y: (top + bottom) / 2, top: top, bottom: bottom, shown: bottom - top }
    }
    function _shape(g, p) {
        if (g.shape === 'tap')
            _path(g.kind, p.x, p.y, [], 20, 0)
        else if (g.shape === 'hold')
            _path(g.kind, p.x, p.y, [], 1200, 0)
        else if (g.shape === 'swipe')
            _path(g.kind, p.x, p.y, [g.dy], g.pace === 'slow' ? 400 : 0, g.pace === 'slow' ? 30 : 8)
        else if (g.shape === 'slide')
            _path(g.kind, p.x, g.dy > 0 ? p.top + 4 : p.bottom - 4, [g.dy > 0 ? p.shown - 8 : 8 - p.shown], 0, 8)
        else if (g.shape === 'back')
            _path(g.kind, p.x, p.y, [g.dy, 0], 0, 8)
    }
    // the state of a Flickable: the content fits (it cannot move), or it stands at its top or its bottom
    function _state(fl) {
        return fl.atYBeginning && fl.atYEnd ? 'fits' : fl.atYBeginning ? 'top' : fl.atYEnd ? 'bottom' : 'middle'
    }
"""

# ------------------------------------------------------------------------------------- the delegates: the driver
_DRIVER = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[4])
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, QAbstractListModel, QModelIndex, Qt, pyqtProperty, pyqtSignal,
                          pyqtSlot, qInstallMessageHandler)
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

m3dir, scene, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))

from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qechanneldetails import QEChannelDetails
from electrum.gui.qml.qetypes import QEAmount


class Dummy(QObject):
    pass


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['phone']
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot()
    def haptic(self): pass


class Fx(QObject):  # what M3Amount and the invoice row read (fiat off)
    quotesUpdated = pyqtSignal()
    enabledUpdated = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return ''
    @pyqtSlot('QVariant', int, result=str)
    def fiatValueHistoric(self, v, t): return ''
    @pyqtSlot(int, result=bool)
    def isRecent(self, t): return True


class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._fx = Fx()
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx


def _real(row):  # an amount of the cell's rows ({'satsInt': …}) as the app's models give it: a QEAmount
    return {k: QEAmount(amount_sat=v['satsInt']) if isinstance(v, dict) else v for k, v in row.items()}


class Rows(QAbstractListModel):  # the rows of the cell, every role the delegates read
    def __init__(self, rows):
        super().__init__()
        self._rows = [_real(r) for r in rows]
        self._names = sorted({k for r in rows for k in r})
    def rowCount(self, index=QModelIndex()): return len(self._rows)
    def roleNames(self): return {Qt.ItemDataRole.UserRole + i: n.encode() for i, n in enumerate(self._names)}
    def data(self, index, role):
        return self._rows[index.row()].get(self._names[role - Qt.ItemDataRole.UserRole])
    @pyqtSlot(str)
    def insertTop(self, row):
        self.beginInsertRows(QModelIndex(), 0, 0)
        self._rows.insert(0, _real(json.loads(row)))
        self.endInsertRows()


said = []
qInstallMessageHandler(lambda _type, _context, text: said.append(text))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QEChannelDetails, 'org.electrum', 1, 0, 'ChannelDetails')
sc = SimpleConfig({'electrum_path': args['path']})
sc.set_key('qml_m3_text_scale', args['setting'], save=True)  # the «Text size» setting, as the user stores it
config = QEConfig(sc)
engine = QQmlEngine()
ctx = engine.rootContext()
keep = [config, AppController(), Daemon()]
for name, o in zip(('Config', 'AppController', 'Daemon'), keep):
    ctx.setContextProperty(name, o)
ctx.setContextProperty('FixedFont', QFont('Roboto'))
for name, rows in args.get('models', {}).items():
    keep.append(Rows(rows))
    ctx.setContextProperty(name, keep[-1])
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       'import QtQml.Models\nimport QtTest\nimport org.electrum 1.0\nimport "%s"\nimport "%s"\n'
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
results = [json.loads(getattr(w, g['fn'])(json.dumps(g))) for g in args['gestures']]
print('JSON ' + json.dumps({'results': results, 'said': said}), flush=True)
os._exit(0)
"""

_WINDOW = r"""
ApplicationWindow {
    id: app
    width: 360
    height: %HEIGHT%
    visible: true
    color: m3.surface
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property var opened: []  // what the call site's onClicked opens
    property var held: []    // what the call site's onPressAndHold does
%SCREEN%
""" + _GESTURES + r"""
    // the list where g wants it (its top, its bottom; a list that fits stands at both), no row current
    function _placed(g) {
        listview.currentIndex = -1
        // (a ListView estimates the height of the rows it has not made yet: once there, it may need another call)
        for (var i = 0; i < 5; i++) {
            if (g.edge === 'bottom') {
                listview.positionViewAtEnd()
                tc.wait(20)  // (positionViewAtEnd leaves the bottom margin out)
                listview.contentY = listview.originY + listview.contentHeight + listview.bottomMargin - listview.height
            } else {
                listview.positionViewAtBeginning()
            }
            tc.wait(50)
            if (g.edge === 'bottom' ? listview.atYEnd : listview.atYBeginning)
                break
        }
        tc.wait(50)
        return _row(g.index)
    }
    // g: { index, edge, kind, shape, dy, pace, a11y }
    function gesture(json) {
        var g = JSON.parse(json)
        var row = _placed(g)
        if (!row)
            return JSON.stringify({ found: false })
        var state = _state(listview)
        var y0 = listview.contentY
        var p = _middleIn(row, listview)
        opened = []
        held = []
        _shape(g, p)
        var out = { found: true, state: state, moved: listview.contentY - y0, opened: opened.slice(),
                    held: held.slice(), shown: p.shown, drag: Qt.styleHints.startDragDistance,
                    down: row.down === true, textScale: m3.textScale }
        if (g.a11y) {  // TalkBack's double tap: clicked with no press
            opened = []
            row.accessiblePressAction()
            tc.wait(100)
            out.a11y = opened.slice()
        }
        // then a tap on the same row, the list put back where it was
        row = _placed(g)
        var q = _middleIn(row, listview)
        opened = []
        held = []
        _path(g.kind, q.x, q.y, [], 20, 0)
        out.tapAfter = opened.slice()
        out.heldAfter = held.slice()
        return JSON.stringify(out)
    }
    // g: { index, kind, how: insert|scroll, row (the row inserted), by (the scroll) }: the row moves under a finger
    // that stays still; then two taps
    function shift(json) {
        var g = JSON.parse(json)
        var row = _placed({ edge: 'top', index: g.index })
        var y0 = row.mapToItem(app.contentItem, 0, 0).y
        var p = _middleIn(row, listview)
        var out = { state: _state(listview), drag: Qt.styleHints.startDragDistance, textScale: m3.textScale }
        opened = []
        _ev(g.kind, 'press', p.x, p.y)
        tc.wait(50)
        if (g.how === 'insert')
            _insert(JSON.stringify(g.row))
        else
            listview.contentY += g.by
        tc.wait(100)
        out.shifted = row.mapToItem(app.contentItem, 0, 0).y - y0
        _ev(g.kind, 'release', p.x, p.y)
        tc.wait(400)
        out.onRelease = opened.slice()
        var q = _middleIn(row, listview)
        out.shown = q.shown
        opened = []
        _path(g.kind, q.x, q.y, [], 20, 0)
        out.tap1 = opened.slice()
        opened = []
        _path(g.kind, q.x, q.y, [], 20, 0)
        out.tap2 = opened.slice()
        return JSON.stringify(out)
    }
    // g: { index, edge, kind, shape (none: no gesture), dy, pace }: the gesture on the row, then the row given the
    // keyboard focus and Space clicked, then Select
    function keys(json) {
        var g = JSON.parse(json)
        var row = _placed(g)
        if (!row)
            return JSON.stringify({ found: false })
        var state = _state(listview)
        var y0 = listview.contentY
        var p = _middleIn(row, listview)
        opened = []
        held = []
        if (g.shape !== 'none')
            _shape(g, p)
        var out = { found: true, state: state, moved: listview.contentY - y0, bySwipe: opened.slice(),
                    heldBySwipe: held.slice(), shown: p.shown, drag: Qt.styleHints.startDragDistance,
                    textScale: m3.textScale }
        row = _placed(g)
        row.forceActiveFocus()
        tc.wait(50)
        out.focus = row.activeFocus
        opened = []
        held = []
        tc.keyClick(Qt.Key_Space)
        tc.wait(100)
        out.space = opened.slice()
        opened = []
        tc.keyClick(Qt.Key_Select)
        tc.wait(100)
        out.select = opened.slice()
        out.held = held.slice()
        return JSON.stringify(out)
    }
}
"""

# the lists, built as their call sites build them (AddressesPage.qml, ChannelsTab.qml, InvoicesPage.qml,
# RequestsPage.qml): the same wrappers, the same handlers; what a handler would open is recorded
_SCREENS = {
    'addresses': r"""
    ListView {
        id: listview
        anchors.fill: parent
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        model: DelegateModel {
            model: Addresses
            delegate: Loader {
                id: loader
                width: listview.width
                sourceComponent: model.outpoint ? _coinDelegate : _addressDelegate
                Component {
                    id: _addressDelegate
                    M3AddressDelegate {
                        width: listview.width
                        onClicked: app.opened.push('address ' + model.address)
                        onPressAndHold: app.held.push('select ' + model.address)
                    }
                }
                Component {
                    id: _coinDelegate
                    M3CoinDelegate {
                        width: listview.width
                        indent: m3.space16 * 2
                        tint: m3.surfaceContainerLow
                        onClicked: app.opened.push('tx ' + model.txid)
                        onPressAndHold: app.held.push('select ' + model.outpoint)
                    }
                }
            }
        }
    }
    function _row(i) { var l = listview.itemAtIndex(i); return l ? l.item : null }
    function _insert(row) { Addresses.insertTop(row) }
""",
    'channels': r"""
    ListView {
        id: listview
        anchors.fill: parent
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        bottomMargin: m3.space16
        model: Channels
        delegate: Item {
            width: ListView.view.width
            height: row.height
            M3ChannelDelegate {
                id: row
                width: parent.width
                anchors.horizontalCenter: parent.horizontalCenter
                onClicked: app.opened.push('channel ' + model.cid)
            }
        }
    }
    function _row(i) { var it = listview.itemAtIndex(i); return it ? it.children[0] : null }
    function _insert(row) { Channels.insertTop(row) }
""",
    'invoices': r"""
    ListView {
        id: listview
        anchors.fill: parent
        clip: true
        currentIndex: -1
        boundsBehavior: Flickable.StopAtBounds
        model: DelegateModel {
            model: Invoices
            delegate: M3InvoiceDelegate {
                onClicked: {
                    app.opened.push('invoice ' + model.key)
                    listview.currentIndex = -1
                }
                onPressAndHold: {
                    listview.currentIndex = index
                    app.held.push('current ' + listview.currentItem.getKey())
                }
            }
        }
    }
    function _row(i) { return listview.itemAtIndex(i) }
    function _insert(row) { Invoices.insertTop(row) }
""",
}
# RequestsPage: the same control and the same list as InvoicesPage, over the requests
_SCREENS['requests'] = _SCREENS['invoices'].replace('Invoices', 'Requests').replace("'invoice '", "'request '")
# real chips in a list (the shape of review B's probe 2 of BR-149): Home's chips sit in a Flow below content that
# changes its height while the wallet syncs; the list moves a chip under a finger the same way (a chip inserted
# above it, the list scrolled)
_SCREENS['chips'] = r"""
    ListView {
        id: listview
        anchors.fill: parent
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        spacing: m3.space8
        model: Chips
        delegate: M3Chip {
            x: m3.space16
            iconName: 'check_circle'
            text: model.chip
            onClicked: app.opened.push('chip ' + model.chip)
        }
    }
    function _row(i) { return listview.itemAtIndex(i) }
    function _insert(row) { Chips.insertTop(row) }
"""

AMOUNT = {'satsInt': 150000}  # (a QEAmount in the driver)


def _address(n):
    return {'address': 'bcrt1qaddress%02d' % n, 'outpoint': '', 'txid': '', 'addridx': n, 'held': False, 'numtx': 1,
            'balance': AMOUNT, 'amount': AMOUNT, 'type': 'receive', 'label': '', 'short_id': ''}


def _coin(n):
    return {'address': 'bcrt1qaddress%02d' % n, 'outpoint': '%064x:0' % n, 'txid': '%064x' % n, 'addridx': n,
            'held': False, 'numtx': 1, 'balance': AMOUNT, 'amount': AMOUNT, 'type': 'receive', 'label': '',
            'short_id': '123x4x%d' % n}


def _channel(n):
    return {'cid': 'cid%02d' % n, 'state': 'OPEN', 'state_code': 3, 'state_text': 'Open', 'is_backup': False,
            'is_imported': False,
            'is_trampoline': False, 'node_alias': 'Node %d' % n, 'node_id': '02' + '%02d' % n * 32,
            'short_cid': '123x4x%d' % n, 'capacity': AMOUNT, 'local_capacity': AMOUNT, 'remote_capacity': AMOUNT,
            'can_send': AMOUNT, 'can_receive': AMOUNT, 'receive_frozen': False, 'send_frozen': False}


def _invoice(n):
    return {'key': 'key%02d' % n, 'is_lightning': False, 'onchain_fallback': False, 'message': 'Invoice %d' % n,
            'address': 'bcrt1qaddress%02d' % n, 'amount': AMOUNT, 'status': 0, 'status_str': 'Unpaid', 'label': '',
            'date': '2026-11-20 12:34', 'timestamp': 0}


def _chip(n):
    return {'chip': 'chip%02d' % n}


# the models of each screen: a list that fits its window (3 rows) and one that scrolls (30 rows); Addresses holds
# addresses and coins in turn (a coin after each address)
FITS, SCROLLS = 3, 30
# the window: phone-high at x1; at x3 three channel rows are higher than that, so the window is taller there (the
# list of 3 rows still fits it, the one of 30 rows still scrolls)
HEIGHT = {'x1': 800, 'x3': 1600}
_ROWS = {
    'addresses': lambda n: [(_address if i % 2 == 0 else _coin)(i) for i in range(n)],
    'channels': lambda n: [_channel(i) for i in range(n)],
    'invoices': lambda n: [_invoice(i) for i in range(n)],
}
_ROWS['requests'] = _ROWS['invoices']
_ROWS['chips'] = lambda n: [_chip(i) for i in range(n)]
MODEL = {'addresses': 'Addresses', 'channels': 'Channels', 'invoices': 'Invoices', 'requests': 'Requests',
         'chips': 'Chips'}

# the places of the brief and the rows the gestures start on: (screen, the row's index in the list that fits and in
# the list that scrolls standing at its top, its index in the list that scrolls standing at its bottom, the place);
# in Addresses an even row is an address, an odd one a coin
PLACES = [('addresses', 2, 28, 'address'), ('addresses', 1, 29, 'coin'), ('channels', 1, 28, 'channel'),
          ('invoices', 1, 28, 'invoice'), ('requests', 1, 28, 'request')]
# in the list that scrolls, at its top, the rows the gestures start on are lower (index + 4): a swipe of 300 px up
# stays inside the window; at its bottom the one as far from the end
TOP_SHIFT = 4

# what a tap on row i opens and what a long press on it does (the call sites' handlers; by hand from the rows above)
OPENS = {
    'address': lambda i: 'address bcrt1qaddress%02d' % i,
    'coin': lambda i: 'tx ' + '%064x' % i,
    'channel': lambda i: 'channel cid%02d' % i,
    'invoice': lambda i: 'invoice key%02d' % i,
    'request': lambda i: 'request key%02d' % i,
    'chip': lambda i: 'chip chip%02d' % i,
}
HOLDS = {
    'address': lambda i: ['select bcrt1qaddress%02d' % i],
    'coin': lambda i: ['select ' + '%064x:0' % i],
    'channel': lambda i: [],  # ChannelsTab has no onPressAndHold: the long press is a click
    'invoice': lambda i: ['current key%02d' % i],
    'request': lambda i: ['current key%02d' % i],
}


def _swipes(index, edge, a11y_kept):
    """the gestures on one row: swipes, slides, a finger that goes out and back; a tap, a long press"""
    out = [dict(shape='swipe', kind=kind, dy=dy, pace='quick') for kind in ('touch', 'mouse') for dy in SWIPES]
    out += [dict(shape='swipe', kind='touch', dy=dy, pace='slow') for dy in (20, -20)]
    out += [dict(shape='slide', kind='touch', dy=1), dict(shape='slide', kind='touch', dy=-1),
            dict(shape='slide', kind='mouse', dy=1)]
    # out and back: first toward the edge the window cannot move past (where it can move, it takes the finger)
    out += [dict(shape='back', kind='touch', dy=d) for d in {'fits': (40, -40), 'top': (40,), 'bottom': (-40,)}[edge]]
    # TalkBack's double tap after a swipe the row keeps and after one the window takes (where the window can move)
    out += [dict(shape='swipe', kind='touch', dy=a11y_kept, pace='quick', a11y=True)]
    if edge != 'fits':
        out += [dict(shape='swipe', kind='touch', dy=-a11y_kept, pace='quick', a11y=True)]
    out += [dict(shape='tap', kind='touch', dy=0), dict(shape='tap', kind='mouse', dy=0),
            dict(shape='hold', kind='touch', dy=0)]
    return [dict(g, fn='gesture', index=index, edge=edge) for g in out]


def run_delegates(screen, scale, rows, gestures):
    """the window of _WINDOW with the list of `screen` over `rows`; returns the answers to `gestures`"""
    text = _WINDOW.replace('%SCREEN%', _SCREENS[screen]).replace('%HEIGHT%', str(HEIGHT[scale]))
    base = tempfile.mkdtemp(prefix='electrum-unittest-swipe-delegates-')
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = dict(SCALES[scale], gestures=gestures, path=base, models={MODEL[screen]: rows})
        proc = subprocess.run([sys.executable, '-c', _DRIVER, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=900, cwd=ROOT)
    finally:
        os.unlink(f.name)
        shutil.rmtree(base, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    bad = [x for x in out['said'] if any(w in x for w in ('Error', 'Unable', 'not defined', 'undefined'))]
    if bad:
        raise AssertionError('QML said: ' + '\n'.join(bad[:10]))
    return out['results']


def _moves(edge, g, moved):
    """the window moved only where it can: at its top for a finger going up, at its bottom for one going down, never
    where the content fits nor for a finger going out and back toward the edge (the defect's cases: moved 0); where it
    can, a finger moves it (a mouse drag may leave it, offscreen at x3: no move the other way is all that is asked)"""
    can = (edge == 'top' and g['dy'] < 0) or (edge == 'bottom' and g['dy'] > 0)
    if g['shape'] in ('tap', 'hold', 'back') or edge == 'fits' or not can:
        return moved == 0
    if g['kind'] == 'mouse':
        return moved * (1 if edge == 'top' else -1) >= 0
    return moved != 0


class TestDelegates(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        runs = []
        for screen, index, bottom, place in PLACES:
            for scale in SCALES:
                runs.append((screen, place, scale, 'fits', index, _ROWS[screen](FITS), _swipes(index, 'fits', 20)))
                runs.append((screen, place, scale, 'scrolls', index, _ROWS[screen](SCROLLS),
                             _swipes(index + TOP_SHIFT, 'top', 20) + _swipes(bottom - TOP_SHIFT, 'bottom', -20)))
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [(r, pool.submit(run_delegates, r[0], r[2], r[5], r[6])) for r in runs]
            cls.results = [(r, f.result()) for r, f in futures]

    def test_a_swipe_opens_nothing_a_tap_opens_a_long_press_acts_as_today(self):
        for (screen, place, scale, size, _index, _rows, gestures), results in self.results:
            for g, r in zip(gestures, results):
                with self.subTest(place=place, scale=scale, size=size, **{k: g[k] for k in
                                                                       ('edge', 'index', 'shape', 'kind', 'dy')},
                                  pace=g.get('pace'), a11y=g.get('a11y')):
                    self.assertTrue(r['found'])
                    self.assertEqual((r['textScale'], r['state']), (TEXT_SCALE[scale], g['edge']))
                    self.assertGreater(r['shown'], 0)
                    opens = OPENS[place](g['index'])
                    # the row is never left dead: a tap after every gesture opens it
                    self.assertEqual((r['tapAfter'], r['heldAfter']), ([opens], []))
                    self.assertTrue(_moves(g['edge'], g, r['moved']), r['moved'])
                    if g['shape'] == 'tap':
                        self.assertEqual((r['opened'], r['held']), ([opens], []))
                        continue
                    if g['shape'] == 'hold':
                        hold = HOLDS[place](g['index'])
                        self.assertEqual((r['opened'], r['held']), ([] if hold else [opens], hold))
                        continue
                    if g['shape'] == 'swipe':
                        self.assertGreater(abs(g['dy']), r['drag'])
                    self.assertEqual((r['opened'], r['held'], r['down']), ([], [], False))
                    if g.get('a11y'):
                        self.assertEqual(r['a11y'], [opens])


class TestDelegateMovedUnderAStillFinger(unittest.TestCase):
    """the rows of each place moved under a finger that stays still (touch and mouse, x1 and x3): a row inserted at
    the top of the model (the list fits), the list scrolled by 40 px (the list scrolls, at its top)"""

    @classmethod
    def setUpClass(cls):
        runs = []
        for screen, index, _bottom, place in PLACES:
            new = _ROWS[screen](FITS + 1)[FITS]  # a row of the kind of the list, not yet in it
            if screen == 'addresses':
                new = dict(_address(90))
            for scale in SCALES:  # (one process per gesture: an insert changes the model)
                for kind in ('touch', 'mouse'):
                    runs.append((place, scale, index, 'fits', [dict(fn='shift', index=index, kind=kind, how='insert',
                                                                    row=new)], _ROWS[screen](FITS), screen))
                    runs.append((place, scale, index, 'top', [dict(fn='shift', index=index, kind=kind, how='scroll',
                                                                   by=40)], _ROWS[screen](SCROLLS), screen))
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [(r, pool.submit(run_delegates, r[6], r[1], r[5], r[4])) for r in runs]
            cls.results = [(r, f.result()) for r, f in futures]

    def test_a_row_moved_under_a_still_finger_is_tapped_and_takes_the_next_taps(self):
        for (place, scale, index, state, gestures, _rows, _screen), results in self.results:
            for g, r in zip(gestures, results):
                with self.subTest(place=place, scale=scale, how=g['how'], kind=g['kind']):
                    self.assertEqual((r['textScale'], r['state']), (TEXT_SCALE[scale], state))
                    # the state is produced: the row moved past startDragDistance under the finger, it is in view
                    if g['how'] == 'scroll':
                        self.assertEqual(r['shifted'], -40)
                    self.assertGreater(abs(r['shifted']), r['drag'])
                    self.assertGreater(r['shown'], 0)
                    opens = OPENS[place](index)
                    self.assertEqual((r['onRelease'], r['tap1'], r['tap2']), ([opens], [opens], [opens]))


class TestChipMovedUnderAStillFinger(unittest.TestCase):
    """a chip the finger rests on moves under it (review findings A-F1 and B-F1 of BR-149): real M3Chips in a list —
    a chip inserted above it (the list fits), the list scrolled by 20 and by 40 px (the list scrolls, at its top);
    touch and mouse, x1 and x3. The lift is a tap of that chip (as before the guard), and the next two taps open it:
    the chip is never left dead"""
    INDEX = 1
    SHIFTS = [dict(how='insert', row=_chip(90))] + [dict(how='scroll', by=by) for by in (20, 40)]
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        runs = []
        for scale in SCALES:  # (one process per gesture: an insert changes the model)
            for kind in ('touch', 'mouse'):
                for s in cls.SHIFTS:
                    state, n = ('fits', FITS) if s['how'] == 'insert' else ('top', SCROLLS)
                    runs.append((scale, state, dict(s, fn='shift', index=cls.INDEX, kind=kind), _ROWS['chips'](n)))
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [(r, pool.submit(run_delegates, 'chips', r[0], r[3], [r[2]])) for r in runs]
            cls.results = [(r, f.result()) for r, f in futures]

    def test_a_chip_moved_under_a_still_finger_is_tapped_and_takes_the_next_taps(self):
        opens = OPENS['chip'](self.INDEX)
        for (scale, state, g, _rows), results in self.results:
            with self.subTest(scale=scale, how=g['how'], by=g.get('by'), kind=g['kind']):
                self.assertEqual(len(results), 1)
                r = results[0]
                self.assertEqual((r['textScale'], r['state']), (TEXT_SCALE[scale], state))
                # the state is produced: the chip moved past startDragDistance under the finger, it is in view
                if g['how'] == 'scroll':
                    self.assertEqual(r['shifted'], -g['by'])
                self.assertGreater(abs(r['shifted']), r['drag'])
                self.assertGreater(r['shown'], 0)
                self.assertEqual((r['onRelease'], r['tap1'], r['tap2']), ([opens], [opens], [opens]))


# the gestures before the keys, in a list that fits its window (the item keeps each of them): none (the keys alone),
# swipes of +20 and -20 px, a slide inside the item down and up (touch) and down (mouse)
KEY_GESTURES = ([dict(shape='none', kind='touch', dy=0)]
                + [dict(shape='swipe', kind='touch', dy=dy, pace='quick') for dy in (20, -20)]
                + [dict(shape='slide', kind='touch', dy=1), dict(shape='slide', kind='touch', dy=-1),
                   dict(shape='slide', kind='mouse', dy=1)])
KEY_PLACES = [(screen, index, place) for screen, index, _bottom, place in PLACES] + [('chips', 1, 'chip')]


class TestKeyboardAfterASwipe(unittest.TestCase):
    """keyboard activation after a vertical swipe the item kept (review finding B-F2 of BR-149; the F2 class of BR-76):
    each of the five places and a real M3Chip, in a list that fits its window, x1 and x3. The item given the keyboard
    focus opens once on Space and once on Select, and makes no long press, after each gesture as with none — as on the
    base product; the gesture itself opened nothing"""
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        runs = []
        for screen, index, place in KEY_PLACES:
            for scale in SCALES:
                gestures = [dict(g, fn='keys', index=index, edge='fits') for g in KEY_GESTURES]
                runs.append((place, scale, index, gestures, _ROWS[screen](FITS), screen))
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [(r, pool.submit(run_delegates, r[5], r[1], r[4], r[3])) for r in runs]
            cls.results = [(r, f.result()) for r, f in futures]

    def test_space_and_select_open_a_focused_item_once_after_a_swipe_it_kept(self):
        for (place, scale, index, gestures, _rows, _screen), results in self.results:
            opens = OPENS[place](index)
            with self.subTest(place=place, scale=scale):
                self.assertEqual(len(results), len(gestures))
            for g, r in zip(gestures, results):
                with self.subTest(place=place, scale=scale, shape=g['shape'], kind=g['kind'], dy=g['dy']):
                    self.assertTrue(r['found'])
                    # the window kept still: the item kept the gesture
                    self.assertEqual((r['textScale'], r['state'], r['moved']), (TEXT_SCALE[scale], 'fits', 0))
                    self.assertTrue(r['focus'])
                    self.assertEqual((r['space'], r['select'], r['held']), ([opens], [opens], []))
                    if g['shape'] == 'swipe':
                        self.assertGreater(abs(g['dy']), r['drag'])
                    if g['shape'] == 'slide':  # a slide inside the item passes startDragDistance
                        self.assertGreater(r['shown'], r['drag'] + 8)
                    # the gesture itself opened nothing (the guard; on the base product a kept swipe opens the item)
                    self.assertEqual((r['bySwipe'], r['heldBySwipe']), ([], []))


# ---------------------------------------------------------------------------------- the chips of Home and Settings
_TAB_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn
    property var routes: ({ networkOverview: 'networkOverview', about: 'about' })
    property var opened: []
    function pushPage(page, props) { opened.push('' + page) }
    function pushPageOnRoot(page, props) { opened.push('' + page) }

    %TAB% { id: tab; anchors.fill: parent }
""" + _GESTURES + r"""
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
    // the chips of the tab that are shown (M3Chip: a tone and iconMono)
    function _chips(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.tone !== undefined && item.iconMono !== undefined) {
            acc.push(item)
            return acc
        }
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _chips(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _chips(item.contentItem, acc)
        return acc
    }
    function chips() {
        return JSON.stringify(_chips(tab, []).map(function (c) { return c.text }))
    }
    // the window as high as the tab's content and `more` px (more < 0: the content scrolls by -more px)
    function resizeTo(more) {
        var fl = _flick()
        app.height = fl.contentHeight + more
        tc.wait(300)
        return JSON.stringify({ height: app.height })
    }
    // g: { chip (its text), edge, kind, shape, dy, pace, a11y }
    function gesture(json) {
        var g = JSON.parse(json)
        var fl = _flick()
        fl.contentY = g.edge === 'bottom' ? Math.max(0, fl.contentHeight - fl.height) : 0
        tc.wait(100)
        var chip = _chips(tab, []).filter(function (c) { return c.text === g.chip })[0]
        if (!chip)
            return JSON.stringify({ found: false })
        var state = _state(fl)
        var y0 = fl.contentY
        var p = _middleIn(chip, fl)
        opened = []
        var clicks = 0
        var count = function () { clicks++ }
        chip.clicked.connect(count)
        _shape(g, p)
        var out = { found: true, state: state, moved: fl.contentY - y0, opened: opened.slice(), clicked: clicks,
                    shown: p.shown, drag: Qt.styleHints.startDragDistance, down: chip.down, textScale: m3.textScale }
        chip.clicked.disconnect(count)
        if (g.a11y) {
            opened = []
            chip.accessiblePressAction()
            tc.wait(100)
            out.a11y = opened.slice()
        }
        fl.contentY = g.edge === 'bottom' ? Math.max(0, fl.contentHeight - fl.height) : 0
        tc.wait(100)
        var q = _middleIn(chip, fl)
        opened = []
        _path(g.kind, q.x, q.y, [], 20, 0)
        out.tapAfter = opened.slice()
        return JSON.stringify(out)
    }
}
"""

# the chips each tab shows with the network of test_qml_home_chips.EVERYTHING (their texts, by hand); each opens the
# network page
HOME_CHIPS = ['Connected', 'Server is lagging', 'Chain tips: 2', 'Proxy', 'regtest', 'Gossip 45%']
SETTINGS_CHIPS = ['regtest', 'Connected']
NETWORK = 'networkOverview'


def _chip_gestures(chip, edge):
    gestures = _swipes(0, edge, 20 if edge != 'bottom' else -20)
    return [dict({k: v for k, v in g.items() if k != 'index'}, chip=chip) for g in gestures]


class _TabChips(theme_cells._Scenes):
    """the real tab: in a window where it fits (every chip slid inside, a tap; the first and the last chip every
    gesture) and in one where it scrolls by SCROLL px (the first and the last chip every gesture, at EDGES)"""
    SETS = HOME_SETS
    TAB = ''
    CHIPS = []
    EDGES = ()
    SCROLL = 60
    maxDiff = None

    @classmethod
    def play_tab(cls, scale, steps):
        raise NotImplementedError

    @classmethod
    def setUpClass(cls):
        cls.SCENE = _TAB_SCENE.replace('%TAB%', cls.TAB)
        super().setUpClass()
        ends = [cls.CHIPS[0], cls.CHIPS[-1]]
        cls.runs = []
        for scale in SCALES:
            every = [dict(fn='gesture', chip=c, edge='fits', shape=s, kind=k, dy=d) for c in cls.CHIPS
                     for s, k, d in (('slide', 'touch', 1), ('slide', 'mouse', -1), ('tap', 'touch', 0))]
            fits = every + [g for c in ends for g in _chip_gestures(c, 'fits')]
            cls.runs.append((scale, 'fits', 100, fits))
            for edge in cls.EDGES:
                cls.runs.append((scale, edge, -cls.SCROLL, [g for c in ends for g in _chip_gestures(c, edge)]))
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(cls.play_tab, scale,
                                   [['call', ['chips']], ['call', ['resizeTo', more]]]
                                   + [['call', ['gesture', json.dumps(g)]] for g in gestures])
                       for scale, _edge, more, gestures in cls.runs]
            cls.results = [f.result() for f in futures]


class _ChipCells:
    def test_the_tab_shows_its_chips(self):
        for (scale, edge, _more, _gestures), results in zip(self.runs, self.results):
            with self.subTest(scale=scale, edge=edge):
                self.assertEqual(results[0], self.CHIPS)

    def test_a_swipe_opens_nothing_a_tap_opens_the_network_page(self):
        for (scale, _edge, _more, gestures), results in zip(self.runs, self.results):
            for g, r in zip(gestures, results[2:]):
                with self.subTest(scale=scale, **{k: g[k] for k in ('chip', 'edge', 'shape', 'kind', 'dy')},
                                  pace=g.get('pace'), a11y=g.get('a11y')):
                    self.assertTrue(r['found'])
                    self.assertEqual((r['textScale'], r['state']), (TEXT_SCALE[scale], g['edge']))
                    self.assertGreater(r['shown'], 0)
                    self.assertEqual(r['tapAfter'], [NETWORK])
                    self.assertTrue(_moves(g['edge'], g, r['moved']), r['moved'])
                    if g['shape'] in ('tap', 'hold'):  # no chip has onPressAndHold: a long press is a click
                        self.assertEqual((r['opened'], r['clicked']), ([NETWORK], 1))
                        continue
                    if g['shape'] == 'swipe':
                        self.assertGreater(abs(g['dy']), r['drag'])
                    self.assertEqual((r['opened'], r['clicked'], r['down']), ([], 0, False))
                    if g.get('a11y'):
                        self.assertEqual(r['a11y'], [NETWORK])


class TestHomeChips(_ChipCells, _TabChips):
    TAB = 'HomeTab'
    CHIPS = HOME_CHIPS
    EDGES = ('top', 'bottom')
    SCROLL = 20  # the chips end Home's content with no wallet: at its top the last one is shown but for 20 px

    @classmethod
    def play_tab(cls, scale, steps):
        return cls.play(steps, home=EVERYTHING, **SCALES[scale])


class TestSettingsChips(_ChipCells, _TabChips):
    TAB = 'SettingsTab'
    CHIPS = SETTINGS_CHIPS
    EDGES = ('bottom',)  # the chips are the tab's last item: at its top they are not shown

    @classmethod
    def play_tab(cls, scale, steps):
        base = tempfile.mkdtemp(prefix='electrum-unittest-base-')
        try:
            path = os.path.join(base, 'electrum')
            _store_text_size(path, SCALES[scale]['setting'])
            return cls.play(steps, config='real', path=path, home=EVERYTHING, **SCALES[scale])
        finally:
            shutil.rmtree(base, ignore_errors=True)


# ------------------------------------------------------------------------- the other chips: seed keyboard, Show Used
_OTHER_SCREEN = r"""
    Item { id: field; property string text: ''; property var suggestions: ['abandon', 'ability', 'able'] }
    M3SeedKeyboard { id: keyboard; anchors.bottom: parent.bottom; width: parent.width; target: field }
    M3Chip {
        id: showUsed
        y: 100
        x: 16
        checkable: true
        text: 'Show Used'
        iconName: checked ? 'check' : ''
        property int toggles: 0
        onToggled: toggles++
    }
    property var listview: null
    function _row(i) { return null }
    function _insert(row) {}
    function _chipOf(word) {
        return _findChip(keyboard, word)
    }
    function _findChip(item, word) {
        if (!item)
            return null
        if (item.tone !== undefined && item.iconMono !== undefined && item.text === word && item.visible)
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = _findChip(kids[i], word)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return _findChip(item.contentItem, word)
        return null
    }
    // g: { chip: a word | 'Show Used', kind, shape, dy }
    function other(json) {
        var g = JSON.parse(json)
        field.text = 'the aban'
        showUsed.checked = false
        showUsed.toggles = 0
        tc.wait(100)
        var chip = g.chip === 'Show Used' ? showUsed : _chipOf(g.chip)
        if (!chip)
            return JSON.stringify({ found: false })
        var p = _middleIn(chip, app.contentItem)
        _shape(g, p)
        return JSON.stringify({ found: true, text: field.text, checked: showUsed.checked, toggles: showUsed.toggles,
                                shown: p.shown, drag: Qt.styleHints.startDragDistance, textScale: m3.textScale })
    }
"""

_SCREENS['other'] = _OTHER_SCREEN
MODEL['other'] = 'Unused'


class TestOtherChips(unittest.TestCase):
    GESTURES = [dict(fn='other', chip=c, shape=s, kind=k, dy=d) for c in ('ability', 'Show Used')
                for s, k, d in (('tap', 'touch', 0), ('tap', 'mouse', 0), ('slide', 'touch', 1), ('slide', 'touch', -1),
                                ('slide', 'mouse', 1))]

    @classmethod
    def setUpClass(cls):
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {scale: pool.submit(run_delegates, 'other', scale, [], cls.GESTURES) for scale in SCALES}
            cls.results = {scale: f.result() for scale, f in futures.items()}

    def test_a_suggestion_picks_its_word_and_show_used_toggles_on_a_tap_and_a_slide_as_before(self):
        for scale, results in self.results.items():
            for g, r in zip(self.GESTURES, results):
                with self.subTest(scale=scale, chip=g['chip'], shape=g['shape'], kind=g['kind'], dy=g['dy']):
                    self.assertTrue(r['found'])
                    self.assertEqual(r['textScale'], TEXT_SCALE[scale])
                    self.assertGreater(r['shown'], r['drag'] + 8)  # a slide inside the chip passes startDragDistance
                    if g['chip'] == 'ability':  # the suggestion replaces the last word, as before the guard
                        self.assertEqual((r['text'], r['toggles']), ('the ability ', 0))
                    else:  # «Show Used» toggles once, on a tap and on a slide inside it alike, as before the guard
                        self.assertEqual((r['text'], r['checked'], r['toggles']), ('the aban', True, 1))


if __name__ == '__main__':
    unittest.main()
