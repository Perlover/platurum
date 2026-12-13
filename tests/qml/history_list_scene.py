"""Platurum (BR-554, BR-555): the scene of the History tab's list — the REAL controls/M3HistoryList with its REAL
M3HistoryDelegate rows, offscreen Qt in a subprocess with the app's Material style and Roboto — over a stand-in model
whose rows carry the roles the core's model gives (section, date: hand-written literals of the brief) and that announces
a change of the dates as the core's model does it (datesAboutToChange, dataChanged of the rows' section and date,
datesChanged). Options: the window's width, the text size (the setting, %), the dark theme, the mirrored app (the
window's two LayoutMirroring lines cut out of main.qml, as test_qml_rtl_scenes). A step may put the top of the view a
few px above a row (on the section header in the flow above it) and make a gesture — real pointer events of QtTest's
TestCase, touch or mouse: a tap, a press held, a swipe up or down — on the header stuck at the top or on the first row
drawn whole below it; the scene records what the rows asked the window to open (app.pushPage) and which rows were
pressed while a press was held. BR-556: a step may drive the scrubber of a long list (`scrub`: a swipe on the list
that shows it, then the handle held and dragged to a place of its track — what the bubble, the handle and the view said
at each move, the time each move took and the window's frames meanwhile, the view after the release) and wait (`wait`,
ms); the scene records the areas the list asked AppController to keep from the edge gestures. BR-561: the scene's
window stands away from the screen's origin, and an option puts the list below the window's top. Used by
test_qml_history_month_bar and test_qml_history_scrubber."""
import json
import os
import subprocess
import sys
import tempfile

from .explain_money_scene import mirror_from_main_qml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

_SCRIPT = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[4])
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, QTranslator, QAbstractListModel, QModelIndex, Qt,
                          pyqtProperty, pyqtSignal, pyqtSlot)
from PyQt6.QtGui import QGuiApplication, QFont, QColor
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum.gui.qml.qetypes import QEAmount

m3dir, scene = sys.argv[1], sys.argv[2]
with open(sys.argv[3], encoding='utf-8') as _f:  # the arguments in a file: 2000 rows do not fit a command line
    args = json.load(_f)
TR = {(c, s): t for c, s, t in args['tr']}


class Dummy(QObject):
    pass


class Translator(QTranslator):
    def translate(self, context, source_text, disambiguation, n):
        return TR.get((context, source_text), source_text)


class Config(QObject):
    m3TextScaleChanged = pyqtSignal()
    baseUnitChanged = pyqtSignal()
    thousandsSeparatorChanged = pyqtSignal()
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'dark' if args['dark'] else 'light'
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self): return args['setting']
    @pyqtProperty(bool, constant=True)
    def layoutRightToLeft(self): return args['rtl']
    @pyqtProperty(str, constant=True)
    def baseUnit(self): return 'sat'
    @pyqtProperty(str, constant=True)
    def decimalSign(self): return '.'
    @pyqtProperty(bool, constant=True)
    def useGossip(self): return True
    @pyqtProperty(bool, constant=True)
    def userKnowsPressAndHold(self): return True
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def formatSats(self, v, with_unit=False):  # groups of three with no-break spaces, as the app's formatter
        n = v.satsInt if hasattr(v, 'satsInt') else 0
        s = '{:,}'.format(abs(n)).replace(',', ' ')
        return ('-' if n < 0 else '') + s


class Fx(QObject):
    enabledUpdated = pyqtSignal()
    quotesUpdated = pyqtSignal()
    historyUpdated = pyqtSignal()
    historicRatesChanged = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'


class History(QAbstractListModel):  # the stand-in of QETransactionListModel: the roles the list and its rows read
    countChanged = pyqtSignal()
    datesAboutToChange = pyqtSignal()
    datesChanged = pyqtSignal()
    ROLES = ('lightning', 'label', 'value', 'date', 'timestamp', 'confirmations', 'section', 'complete', 'key')
    def __init__(self, rows):
        super().__init__()
        self._rows = [dict(lightning=False, label=label, value=QEAmount(amount_sat=sats, parent=self), date=date,
                           timestamp=0, confirmations=100, section=section, complete=True, key='k%d' % i)
                      for i, (label, sats, date, section) in enumerate(rows)]
    def roleNames(self):
        return {Qt.ItemDataRole.UserRole + 1 + i: r.encode() for i, r in enumerate(self.ROLES)}
    def rowCount(self, parent=QModelIndex()):
        return len(self._rows)
    def data(self, index, role):
        return self._rows[index.row()][self.ROLES[role - Qt.ItemDataRole.UserRole - 1]]
    @pyqtProperty(int, notify=countChanged)
    def count(self): return len(self._rows)
    @pyqtSlot()
    @pyqtSlot(bool)
    def initModel(self, force=False): pass
    def redate(self, changes):  # [(row, section, date)]: as the core's model announces a new day
        self.datesAboutToChange.emit()
        roles = [Qt.ItemDataRole.UserRole + 1 + self.ROLES.index(r) for r in ('section', 'date')]
        for i, section, date in changes:
            self._rows[i].update(section=section, date=date)
            ix = self.index(i, 0)
            self.dataChanged.emit(ix, ix, roles)
        self.datesChanged.emit()


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
tr = Translator()
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
engine = QQmlEngine()
ctx = engine.rootContext()
history = History(args['rows'])
config, fx = Config(), Fx()


class Daemon(QObject):
    @pyqtProperty(QObject, constant=True)
    def fx(self): return fx


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['phone']
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    exclusions = []  # BR-556: the calls of setGestureExclusion, in order: [owner, x, y, width, height]
    @pyqtSlot(str, float, float, float, float)
    def setGestureExclusion(self, owner, x, y, w, h): self.exclusions.append([owner, x, y, w, h])


daemon, controller = Daemon(), AppController()
ctx.setContextProperty('Config', config)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('AppController', controller)
ctx.setContextProperty('History', history)
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtTest\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
app.installTranslator(tr)
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)
w.setWidth(args['width'])
w.setHeight(args['height'])


def settle(s=0.6):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


def pixels(img, y0, y1):  # the colours of a band of the window, as (r, g, b)
    out = []
    for y in range(int(y0), int(y1)):
        for x in range(0, img.width(), 2):
            c = QColor(img.pixel(x, y))
            out.append((c.red(), c.green(), c.blue()))
    return out


settle()
out = {'steps': []}
for step in args['steps']:
    if 'scroll' in step:  # the list scrolled to this place (contentY, px)
        w.scrollTo(step['scroll'])
    if 'scrollAbove' in step:  # [row, px]: the top of the view that many px above the row's top
        w.scrollAboveRow(*step['scrollAbove'])
    if 'redate' in step:
        history.redate(step['redate'])
    scrub = None
    if 'scrub' in step:  # {'to': fraction of the track, 'moves': n, 'every': ms, 'tapAfter': {...}}
        settle()
        scrub = json.loads(w.scrub(json.dumps(step['scrub'])))
    if 'minScreens' in step:  # the scrubber's minScreens: a list stops (or starts) being long, e.g. while held
        w.setMinScreens(step['minScreens'])
    if 'wait' in step:
        settle(step['wait'] / 1000.0)
    if step.get('scrubRelease'):
        w.scrubRelease()
    swipe = json.loads(w.swipeMeasure(json.dumps(step['swipeMeasure']))) if 'swipeMeasure' in step else None
    gesture = None
    if 'gesture' in step:  # {'kind': 'touch' | 'mouse', 'on': 'sticky' | 'rowBelow', 'dy': px, 'hold': ms}
        settle()
        gesture = json.loads(w.gesture(json.dumps(step['gesture'])))
    settle()
    m = json.loads(w.measure())
    if gesture is not None:
        m['gesture'] = gesture
    if scrub is not None:
        m['scrub'] = scrub
    if swipe is not None:
        m['swipe'] = swipe
    m['scrubber'] = json.loads(w.scrubberState())
    m['exclusions'] = list(controller.exclusions)
    if step.get('band'):  # the colours drawn in the band of the sticky header (its whole height)
        img = w.grabWindow()
        m['band'] = (pixels(img, max(0, m['sticky']['y'] + 1), m['sticky']['y'] + m['sticky']['height'] - 1)
                     if m['sticky'] else [])
    if step.get('grab'):
        w.grabWindow().save(step['grab'])
    out['steps'].append(m)
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''

_LIST = r'''
ApplicationWindow {
    id: app
    // BR-561: the window placed away from the screen's origin, so that the screen's coordinates (mapToGlobal) and the
    // window's (the scene's, mapToItem(null)) differ. On the device the window's shift on the screen is the content
    // view's place, which the Java side handles (GestureExclusion sets the areas on android.R.id.content): only the
    // emulator scenario S90 checks that, and it is not part of the suite (BR-573)
    x: 0
    y: 63
    width: 360
    height: 640
    visible: true
    color: m3.surface
    property QtObject m3: M3Theme {}
    property var routes: ({})
    property var pushed: []  // what the rows asked the window to open (a row's tap: its key)
    function pushPage(a, b) { pushed.push(b) }
    MIRROR_LINES
    // BR-561: run's `list_top` puts the list that many px below the window's top, so that the list's coordinates and
    // the window's differ too (on the device a bar stands above the list); 0: the list fills the window
    M3HistoryList { id: list; anchors.fill: parent; anchors.topMargin: LIST_TOP; model: History }
    readonly property var view: list.children[0]
    function scrollTo(y) { view.contentY = y; view.returnToBounds() }
    function scrollAboveRow(i, d) {
        view.positionViewAtIndex(i, ListView.Beginning)
        view.forceLayout()
        view.contentY = view.itemAtIndex(i).y - d
    }
    TestCase { id: tc; when: false; name: 'gestures' }
    // BR-556: the scrubber (the list's second child) and the window's frames (ms since the epoch, each swap)
    readonly property var scrubber: list.children[1]
    function setMinScreens(n) { scrubber.minScreens = n }
    property var frames: []
    onFrameSwapped: frames.push(Date.now())
    function scrubberState() {
        var h = scrubber.handle, t = scrubber.touchArea, b = scrubber.bubble
        var hp = h.mapToItem(view, 0, 0), tp = t.mapToItem(view, 0, 0), bp = b.mapToItem(view, 0, 0)
        var tg = t.mapToGlobal(0, 0)
        return JSON.stringify({ long: scrubber.isLong, shown: scrubber.shown, dragging: scrubber.dragging,
                                fraction: scrubber.fraction, touchEnabled: t.enabled, handleOpacity: h.opacity,
                                handle: { x: hp.x, y: hp.y, w: h.width, h: h.height, color: '' + h.color },
                                touch: { x: tp.x, y: tp.y, w: t.width, h: t.height, globalX: tg.x, globalY: tg.y },
                                atYBeginning: view.atYBeginning, atYEnd: view.atYEnd, originY: view.originY,
                                moving: view.moving, indicatorVisible: view.ScrollIndicator.vertical.visible,
                                bubble: { x: bp.x, y: bp.y, w: b.width, h: b.height, visible: b.visible,
                                          color: '' + b.color, text: scrubber.bubbleText },
                                count: view.count, contentHeight: view.contentHeight, height: view.height })
    }
    // a swipe up on the middle of the list (it scrolls: the scrubber shows), then the handle pressed in its middle and
    // dragged in `moves` equal steps (`every` ms apart) to the place `to` (0..1) of its track, then released
    // a finger (mouse) drag on the middle of the list: `moves` moves of `dy` px, `every` ms apart — the time each move
    // took and the window's frames meanwhile (the baseline of the scrubber's measure); `still` (ms): the finger stays
    // that long before it lifts (the release's time stamp that much after the last move: the list does not fling)
    function swipeMeasure(json) {
        var g = JSON.parse(json)
        var target = app.contentItem
        var x0 = view.width / 2, y0 = view.height - 20
        var moveMs = []
        tc.mousePress(target, x0, y0)
        frames = []
        for (var i = 1; i <= g.moves; i++) {
            tc.wait(g.every)
            var t0 = Date.now()
            tc.mouseMove(target, x0, y0 + g.dy * i)
            moveMs.push(Date.now() - t0)
        }
        var swaps = frames.slice()
        if (g.still) {
            tc.wait(g.still)
            tc.mouseRelease(target, x0, y0 + g.dy * g.moves, Qt.LeftButton, Qt.NoModifier, g.still)
        } else {
            tc.mouseRelease(target, x0, y0 + g.dy * g.moves)
        }
        var intervals = []
        for (var k = 1; k < swaps.length; k++)
            intervals.push(swaps[k] - swaps[k - 1])
        return JSON.stringify({ moveMs: moveMs, frameIntervals: intervals, contentY: view.contentY })
    }
    property var _held: null
    function scrubRelease() {
        tc.mouseRelease(app.contentItem, _held.x, _held.y)
        _held = null
        tc.wait(100)
    }
    function scrub(json) {
        var g = JSON.parse(json)
        var target = app.contentItem
        pushed = []
        var x0 = view.width / 2, y0 = view.height * 0.7
        tc.mousePress(target, x0, y0)
        for (var i = 1; i <= 10; i++) { tc.wait(8); tc.mouseMove(target, x0, y0 - 12 * i) }
        tc.mouseRelease(target, x0, y0 - 120)
        tc.wait(50)
        var shownBefore = scrubber.shown
        var t = scrubber.touchArea, h = scrubber.handle
        var p = t.mapToItem(target, t.width / 2, t.height / 2)
        var trackTop = scrubber._trackTop, trackHeight = scrubber._trackHeight
        var dy = trackTop + g.to * trackHeight - h.y
        var moves = g.moves || 20, every = g.every || 16
        var during = [], moveMs = [], made = [], labels = []
        function collect() {  // the row objects of the list (its delegates), each counted once
            var kids = view.contentItem.children
            for (var c = 0; c < kids.length; c++) {
                var k = kids[c]
                if (k.children.length && k.children[0].txKey !== undefined && made.indexOf(k) < 0)
                    made.push(k)
            }
        }
        collect()
        tc.mousePress(target, p.x, p.y)
        var pressed = { dragging: scrubber.dragging, bubbleVisible: scrubber.bubble.visible }
        frames = []
        for (var j = 1; j <= moves; j++) {
            tc.wait(every)
            var t0 = Date.now()
            tc.mouseMove(target, p.x, p.y + dy * j / moves)
            moveMs.push(Date.now() - t0)
            collect()
            during.push({ fraction: scrubber.fraction, row: scrubber._lastRow, bubble: scrubber.bubbleText,
                          bubbleVisible: scrubber.bubble.visible, currentSection: view.currentSection,
                          contentY: view.contentY, atYEnd: view.atYEnd })
            if (g.labels)
                labels.push(_rowTexts())
        }
        tc.wait(every)
        var swaps = frames.slice()
        var beforeRelease = { bubble: scrubber.bubbleText, currentSection: view.currentSection, contentY: view.contentY,
                              row: scrubber._lastRow, handleY: h.y }
        var inView = 0
        for (var r = 0; r < view.count; r++) {
            var ri = view.itemAtIndex(r)
            if (ri && ri.y + ri.height > view.contentY && ri.y < view.contentY + view.height)
                inView++
        }
        var rowsMade = { objects: made.length, inViewAtTheEnd: inView }
        if (g.release === false) {  // held: a picture of the bubble can be taken; the step 'scrubRelease' lets go
            _held = { x: p.x, y: p.y + dy }
            return JSON.stringify({ shownBefore: shownBefore, pressAt: p, pressed: pressed, during: during,
                                    moveMs: moveMs, beforeRelease: beforeRelease, rowsMade: rowsMade })
        }
        tc.mouseRelease(target, p.x, p.y + dy)
        tc.wait(100)
        var intervals = []
        for (var k = 1; k < swaps.length; k++)
            intervals.push(swaps[k] - swaps[k - 1])
        return JSON.stringify({ shownBefore: shownBefore, pressAt: p, pressed: pressed, during: during,
                                moveMs: moveMs, frameIntervals: intervals, beforeRelease: beforeRelease,
                                rowsMade: rowsMade, labels: labels,
                                afterRelease: { dragging: scrubber.dragging, bubbleVisible: scrubber.bubble.visible,
                                                contentY: view.contentY, pushed: pushed.slice() } })
    }
    // the rows in view now, each with the texts it shows: [{index, texts}]
    function _rowTexts() {
        var out = []
        for (var r = 0; r < view.count; r++) {
            var it = view.itemAtIndex(r)
            if (it && it.y + it.height > view.contentY && it.y < view.contentY + view.height)
                out.push({ index: r, texts: _allTexts(it.children[0], []).map(function (t) { return t.text }) })
        }
        return out
    }
    function _pressedRows() {
        var out = []
        for (var i = 0; i < view.count; i++) {
            var it = view.itemAtIndex(i)
            if (it && (it.children[0].pressed || it.children[0].down))
                out.push(i)
        }
        return out
    }
    // where a gesture starts, in the view's coordinates, used as the window's (true while the list fills the window:
    // run's list_top 0): 'sticky' — the middle of the header stuck at the top, and the row drawn under that point (the
    // row it covers); 'rowBelow' — the middle of the first row drawn whole below that header
    function _point(on, gx) {
        var m = JSON.parse(measure())
        if (on === 'handleRow') {  // BR-556: the row drawn at the middle of the scrubber's handle, at x = gx
            var h = scrubber.handle, hy = h.mapToItem(view, 0, h.height / 2).y
            var at = m.rows.filter(function (r) { return r.y <= hy && r.y + r.height > hy })
            return { x: gx, y: hy, row: at.length ? at[0].index : -1 }
        }
        if (on === 'sticky') {
            var y = m.sticky.y + m.sticky.height / 2
            var under = m.rows.filter(function (r) { return r.y <= y && r.y + r.height > y })
            return { x: view.width / 2, y: y, row: under.length ? under[0].index : -1 }
        }
        var top = m.sticky ? m.sticky.y + m.sticky.height : 0
        var r = m.rows.filter(function (r) { return r.y >= top && r.y + r.height <= view.height })[0]
        return { x: view.width / 2, y: r.y + r.height / 2, row: r.index }
    }
    function gesture(json) {
        var g = JSON.parse(json)
        var p = _point(g.on, g.x)
        if (g.x !== undefined)
            p.x = g.x
        var target = app.contentItem
        var dy = g.dy || 0, steps = 20, held = null
        var before = view.contentY, atRelease = null
        var shownAtPress = scrubber.shown  // BR-556: whether the scrubber's handle was shown when the gesture began
        pushed = []
        if (g.kind === 'touch') {
            var s = tc.touchEvent(target)
            s.press(0, target, p.x, p.y); s.commit()
            if (g.hold) { tc.wait(g.hold); held = _pressedRows() }
            for (var i = 1; dy && i <= steps; i++) {
                tc.wait(8)
                s = tc.touchEvent(target); s.move(0, target, p.x, p.y + dy * i / steps); s.commit()
            }
            atRelease = view.contentY
            s = tc.touchEvent(target); s.release(0, target, p.x, p.y + dy); s.commit()
        } else {
            tc.mousePress(target, p.x, p.y)
            if (g.hold) { tc.wait(g.hold); held = _pressedRows() }
            for (var j = 1; dy && j <= steps; j++) {
                tc.wait(8)
                tc.mouseMove(target, p.x, p.y + dy * j / steps)
            }
            atRelease = view.contentY
            tc.mouseRelease(target, p.x, p.y + dy)
        }
        tc.wait(400)
        return JSON.stringify({ at: p, pushed: pushed, pressedWhileHeld: held, contentYBefore: before,
                                contentYAtRelease: atRelease, dragThreshold: Qt.styleHints.startDragDistance,
                                scrubberShown: shownAtPress })
    }
    function _sections(item, acc) {  // the section headers the list made (each delegate has `section`)
        for (var i = 0; i < item.children.length; i++) {
            var c = item.children[i]
            if (c.section !== undefined && c.visible && c.color !== undefined)
                acc.push(c)
            _sections(c, acc)
        }
        return acc
    }
    function _text(item) {
        if (item.text !== undefined)
            return item
        for (var i = 0; i < item.children.length; i++) {
            var t = _text(item.children[i])
            if (t)
                return t
        }
        return null
    }
    function _allTexts(item, acc) {  // the visible texts of a row
        if (!item || item.visible === false)
            return acc
        if (item.text !== undefined && item.lineCount !== undefined && item.text !== '')
            acc.push(item)
        for (var i = 0; i < item.children.length; i++)
            _allTexts(item.children[i], acc)
        return acc
    }
    function measure() {
        var rows = []
        for (var i = 0; i < view.count; i++) {
            var it = view.itemAtIndex(i)
            if (!it)
                continue
            var row = it.children[0]
            var p = row.mapToItem(view, 0, 0)
            var st = row.contentItem.children[1].children[1]  // the row's second line (M3ListItem)
            var texts = _allTexts(row, []).map(function (t) {
                var q = t.mapToItem(view, 0, 0)
                return { text: t.text, truncated: t.truncated, lines: t.lineCount, x: q.x, w: t.width,
                         contentWidth: t.contentWidth, pixelSize: t.fontInfo.pixelSize }
            })
            rows.push({ index: i, y: p.y, height: row.height, supporting: row.supporting, z: it.z, shown: st.text,
                        lines: st.lineCount, truncated: st.truncated, texts: texts, right: p.x + row.width,
                        pressed: row.pressed })
        }
        var heads = _sections(view, []).map(function (s) {
            var p = s.mapToItem(view, 0, 0)
            var t = _text(s)
            return { section: s.section, text: t ? t.text : '', y: p.y, height: s.height, width: s.width, x: p.x,
                     z: s.z, color: '' + s.color, textX: t ? t.mapToItem(view, 0, 0).x : 0,
                     textWidth: t ? t.contentWidth : 0, textHeight: t ? t.contentHeight : 0, lines: t ? t.lineCount : 0 }
        })
        // the sticky header: the one over the top of the view (the list's current section; pushed up: above 0)
        var top = heads.filter(function (h) { return h.y <= 0.5 && h.y + h.height > 0.5 })
        var visibleRows = rows.filter(function (r) { return r.y + r.height > 0.5 && r.y < view.height })
        return JSON.stringify({ rows: rows, heads: heads, sticky: top.length ? top[0] : null,
                                currentSection: view.currentSection, contentY: view.contentY,
                                // the row at the top of the view (-1: a section header in the flow lies there) and
                                // whether the list has made row 0
                                indexAtTop: view.indexAt(view.width / 2, view.contentY),
                                row0Made: view.itemAtIndex(0) !== null,
                                topRow: visibleRows.length ? visibleRows[0].index : -1, surface: '' + m3.surface,
                                primary: '' + m3.primary, viewWidth: view.width, mirrored: view.LayoutMirroring.enabled })
    }
}
'''


def run(rows, steps, *, width=360, height=640, setting=100, phone=1.0, dark=False, rtl=False, tr=(), list_top=0):
    """the scene's measures after each step (a step: {'scroll': contentY} or {'scrollAbove': [row, px]}, and/or
    {'redate': [(row, section, date)]}, and/or {'gesture': {'kind', 'on', 'dy', 'hold'}} — its result in the measure's
    'gesture'; 'band': the colours of the sticky header's band, 'grab': a file for a picture); BR-556: {'scrub':
    {'to', 'moves', 'every', 'release', 'labels'}} — its result in 'scrub' ('release': False keeps the handle held,
    {'scrubRelease': True} lets it go; 'labels': the texts of the rows in view right after each move), {'wait': ms},
    {'minScreens': n} (the scrubber's), {'swipeMeasure': {'moves', 'dy', 'every', 'still'}} (a finger drag on the list);
    every measure carries 'scrubber' (its state, the view's `moving`, whether the list's scroll indicator is visible)
    and 'exclusions' (AppController's calls). BR-561: `list_top` puts the list that many px below the window's top
    (0: it fills the window); the places the scene reports stay the view's, and a 'gesture' starts at a place of the
    view taken as the window's — with list_top it lands that much higher, so use it with 'scrub' and 'wait'"""
    qml = (_LIST.replace('MIRROR_LINES', mirror_from_main_qml() if rtl else '')
           .replace('LIST_TOP', repr(list_top)))
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    a = None
    try:
        f.write(qml)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'rows': rows, 'steps': list(steps), 'width': width, 'height': height, 'setting': setting,
                'phone': phone, 'dark': dark, 'rtl': rtl, 'tr': [[c, s, t] for (c, s), t in dict(tr).items()]}
        a = tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8')
        json.dump(args, a)
        a.close()
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, f.name, a.name, ROOT],
                              capture_output=True, text=True, env=env, timeout=300)
    finally:
        os.unlink(f.name)
        if a is not None:
            os.unlink(a.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out
