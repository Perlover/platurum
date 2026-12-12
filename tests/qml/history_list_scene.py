"""Platurum (BR-554, BR-555): the scene of the History tab's list — the REAL controls/M3HistoryList with its REAL
M3HistoryDelegate rows, offscreen Qt in a subprocess with the app's Material style and Roboto — over a stand-in model
whose rows carry the roles the core's model gives (section, date: hand-written literals of the brief) and that announces
a change of the dates as the core's model does it (datesAboutToChange, dataChanged of the rows' section and date,
datesChanged). Options: the window's width, the text size (the setting, %), the dark theme, the mirrored app (the
window's two LayoutMirroring lines cut out of main.qml, as test_qml_rtl_scenes). A step may put the top of the view a
few px above a row (on the section header in the flow above it) and make a gesture — real pointer events of QtTest's
TestCase, touch or mouse: a tap, a press held, a swipe up or down — on the header stuck at the top or on the first row
drawn whole below it; the scene records what the rows asked the window to open (app.pushPage) and which rows were
pressed while a press was held. Used by test_qml_history_month_bar."""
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

m3dir, scene, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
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
    gesture = None
    if 'gesture' in step:  # {'kind': 'touch' | 'mouse', 'on': 'sticky' | 'rowBelow', 'dy': px, 'hold': ms}
        settle()
        gesture = json.loads(w.gesture(json.dumps(step['gesture'])))
    settle()
    m = json.loads(w.measure())
    if gesture is not None:
        m['gesture'] = gesture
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
    width: 360
    height: 640
    visible: true
    color: m3.surface
    property QtObject m3: M3Theme {}
    property var routes: ({})
    property var pushed: []  // what the rows asked the window to open (a row's tap: its key)
    function pushPage(a, b) { pushed.push(b) }
    MIRROR_LINES
    M3HistoryList { id: list; anchors.fill: parent; model: History }
    readonly property var view: list.children[0]
    function scrollTo(y) { view.contentY = y; view.returnToBounds() }
    function scrollAboveRow(i, d) {
        view.positionViewAtIndex(i, ListView.Beginning)
        view.forceLayout()
        view.contentY = view.itemAtIndex(i).y - d
    }
    TestCase { id: tc; when: false; name: 'gestures' }
    function _pressedRows() {
        var out = []
        for (var i = 0; i < view.count; i++) {
            var it = view.itemAtIndex(i)
            if (it && (it.children[0].pressed || it.children[0].down))
                out.push(i)
        }
        return out
    }
    // where a gesture starts, in the window (= the view's coordinates: the list fills it): 'sticky' — the middle of the
    // header stuck at the top, and the row drawn under that point (the row it covers); 'rowBelow' — the middle of the
    // first row drawn whole below that header
    function _point(on) {
        var m = JSON.parse(measure())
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
        var p = _point(g.on)
        var target = app.contentItem
        var dy = g.dy || 0, steps = 20, held = null
        var before = view.contentY, atRelease = null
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
                                contentYAtRelease: atRelease, dragThreshold: Qt.styleHints.startDragDistance })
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


def run(rows, steps, *, width=360, height=640, setting=100, phone=1.0, dark=False, rtl=False, tr=()):
    """the scene's measures after each step (a step: {'scroll': contentY} or {'scrollAbove': [row, px]}, and/or
    {'redate': [(row, section, date)]}, and/or {'gesture': {'kind', 'on', 'dy', 'hold'}} — its result in the measure's
    'gesture'; 'band': the colours of the sticky header's band, 'grab': a file for a picture)"""
    qml = _LIST.replace('MIRROR_LINES', mirror_from_main_qml() if rtl else '')
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(qml)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'rows': rows, 'steps': list(steps), 'width': width, 'height': height, 'setting': setting,
                'phone': phone, 'dark': dark, 'rtl': rtl, 'tr': [[c, s, t] for (c, s), t in dict(tr).items()]}
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=300)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out
