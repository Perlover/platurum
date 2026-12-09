"""Platurum, BR-528 (brief batch-528): the REAL HelpDialog.qml at a large text size — when its headline, fixed above the
text, would leave the text less than half of the dialog, the headline scrolls at the top of the text (the rule of
BR-526, ChannelOpenProgressDialog.qml) — on a 360 x 800 dp phone with a 24 dp status bar and a 48 dp navigation bar.

Behaviour, in a subprocess per text size (offscreen Qt, the app's Material style with Roboto, the real QEConfig and
M3Theme: the phone's font scale x the «Text size» setting); the dialog made as M3HelpButton makes it
(app.helpDialog.createObject(app, {heading, text}).open()); the keyboard's free zone a stand-in of main.qml's (its height
and state: closed — the window; open — 420 dp above the keyboard). Two help buttons of the app: the longest heading of
the catalog (el_GR: «Enable output value rounding» of BumpFeeDialog / ConfirmTxDialog, with its text) and CpfpDialog's
in English.
- at ×3 (font scale 2.0, text size 150 %), keyboard closed and open, both helps: the headline is at the top of the
  text's view, which starts right under the dialog's top padding (16) and is at least half of the dialog; finger drags
  (QTest press / ten moves / release on the text: real input) scroll to the text's end, where the headline is above the
  view and the text's last line inside it; the dialog and its Close button inside the free zone;
- laid out as before — the dialog's rectangle, the headline's and the text's (window coordinates) equal the ones
  measured on the base QML (sha d0d69161f, the run named in the track's report): at ×1 both helps with the keyboard
  closed (they fit) and CPFP with it open (the text scrolls, its view keeps at least half); at ×3 CPFP in a window of
  1600 dp (the text scrolls under the fixed headline and keeps at least half);
- at ×1, keyboard open, the Greek help: its fixed headline left the text less than half — it scrolls with the text;
- the zone changing while the dialog is open (×1, CPFP, keyboard open, the text scrolled to its end; the zone 420 →
  400 dp): the headline moves into the text and is seen whole at its top, the view at the top.
Every run's stderr is kept: a binding loop or any other QML warning of the scene fails a cell of its own.
Expected bounds are worked out by hand from the scene's inputs (window 800, status bar 24, navigation bar 48, the zone).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# the longest heading of a help button in the catalog (el_GR.po: Config.shortDescFor('WALLET_COIN_CHOOSER_OUTPUT_ROUNDING'),
# BumpFeeDialog / ConfirmTxDialog) and its text (longDescFor: the three sentences of simple_config.py, joined by
# messages.to_rtf's line breaks), as el_GR.po translates them
EL_HEAD = 'Ενεργοποίηση στρογγυλοποίησης της αξίας των εκροών'
EL_TEXT = ('Ορισμός της αξίας της εκροής ρέστων ώστε να έχει παρόμοια ακρίβεια με τις άλλες εκροές.<br/>'
           'Αυτό μπορεί να βελτιώσει κάπως το απόρρητό σας.<br/>'
           'Αν είναι ενεργοποιημένο, μπορεί να χαθούν εξαιτίας αυτού το πολύ 100 satoshi ανά συναλλαγή.')
# CpfpDialog.qml's help button, in English (the source strings)
CPFP_HEAD = 'CPFP - Child Pays For Parent'
CPFP_TEXT = ('A CPFP is a transaction that sends an unconfirmed output back to yourself, with a high fee. The goal is to '
             'have miners confirm the parent transaction in order to get the fee attached to the child transaction.'
             '<br/><br/>The proposed fee is computed using your fee/vkB settings, applied to the total size of both '
             'child and parent transactions. After you broadcast a CPFP transaction, it is normal to see a new '
             'unconfirmed transaction in your history.')
ZONE = 420  # dp: the free zone above an open keyboard (test_qml_light_batch_layouts.py's larger zone)

_SCRIPT = r'''
import json, os, sys, tempfile, time
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSlot, QCoreApplication, QEvent, QPoint, Qt
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtTest import QTest
from electrum.gui.qml.qetypes import QEAmount
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig

tmp = tempfile.mkdtemp(prefix='help-scroll-')

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['font_scale']
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')
config = SimpleConfig({'qml_m3_text_scale': args['text_scale']}, read_user_dir_function=lambda: tmp)
qeconfig = QEConfig(config)
engine = QQmlEngine()
ctx = engine.rootContext()
appcontroller = AppController()
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', appcontroller)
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

L, N = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier

def drag(x, y0, dy):  # a finger: press, ten moves upwards (20 ms apart), release; then the content settles
    QTest.mousePress(w, L, N, QPoint(round(x), round(y0)))
    for k in range(1, 11):
        QTest.mouseMove(w, QPoint(round(x), round(y0 - dy * k / 10)), 20)
    QTest.mouseRelease(w, L, N, QPoint(round(x), round(y0 - dy)), 20)
    settle(1.5)

def scroll_to_end():
    """finger drags until the text's end: each starts on the text's view (near its left edge, at 85 % of its height)
    and goes up to 24 dp below the dialog's top. The number of drags it took (0: the text fits), -1 if a drag moved
    nothing, 60 if the end was not reached in 60"""
    for i in range(60):
        cur = json.loads(w.measure())
        if cur['contentY'] >= cur['contentHeight'] - cur['height'] - 0.5:
            return i
        v = cur['content']
        y0 = v[1] + v[3] * 0.85
        drag(v[0] + 4, y0, y0 - (cur['dialog'][1] + 24))
        if json.loads(w.measure())['contentY'] <= cur['contentY']:
            return -1
    return 60

out = {}
for case in args['cases']:
    w.showCase(case['height'], case['zone'], case['heading'], case['text'])
    settle()
    r = json.loads(w.measure())
    r['drags'] = scroll_to_end()
    r['after'] = json.loads(w.measure())
    if case.get('zoneThen'):  # the zone above the keyboard changes while the dialog is open
        w.setZone(case['zoneThen'])
        settle(1.0)
        r['then'] = json.loads(w.measure())
    out[case['name']] = r
print('JSON ' + json.dumps(out, ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property alias keyboardFreeZone: _kfz
    property var _dlg: null
    Item {  // as main.qml: the first child of the overlay, the dialogs' parent; `height` is the zone above the keyboard
        id: _kfz
        parent: Overlay.overlay
        width: parent.width
        height: parent.height
        property string state: 'hidden'
    }

    function setZone(zone) {
        _kfz.height = zone > 0 ? zone : Qt.binding(function() { return _kfz.parent.height })
        _kfz.state = zone > 0 ? 'visible' : 'hidden'
    }

    // what M3HelpButton does: app.helpDialog.createObject(app, {heading, text}).open(); `zone` 0: the keyboard closed,
    // else the height of the free zone above the open keyboard
    function showCase(height, zone, heading, text) {
        if (_dlg) { _dlg.close(); _dlg.destroy(); _dlg = null }
        app.height = height
        setZone(zone)
        var component = Qt.createComponent(Qt.resolvedUrl('HelpDialog.qml'))
        if (component.status !== Component.Ready) console.log('ERR ' + component.errorString())
        _dlg = component.createObject(app, { heading: heading, text: text })
        _dlg.open()
    }

    function r1(v) { return Math.round(v * 10) / 10 }
    function rect(i) { var p = i.mapToItem(null, 0, 0); return [r1(p.x), r1(p.y), r1(i.width), r1(i.height)] }
    // the part of the window where an item of the dialog can be seen: the text's view (it clips) for an item inside
    // the text, the dialog for one in its header
    function seenWhole(i) {
        var clip = rect(_dlg.contentItem.parent)
        for (var p = i.parent; p; p = p.parent)
            if (p === _dlg.contentItem) { clip = rect(p); break }
        var r = rect(i)
        return r[1] >= clip[1] - 0.5 && r[1] + r[3] <= clip[1] + clip[3] + 0.5
    }

    function measure() {
        var head = null, msg = null, close = null, headKind = null, headSeen = null
        function walk(item) {
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) {
                var c = kids[i]
                if (!c.visible || c.width <= 0 || c.height <= 0) continue
                if (c.text !== undefined && c.lineCount !== undefined) {
                    if (('' + c.text) === ('' + _dlg.heading)) head = rect(c)
                    if (('' + c.text) === ('' + _dlg.text)) msg = rect(c)
                }
                if (c.text === 'Close' && c.lineCount === undefined) close = rect(c)
                // the headline shown: the one in the header or the one at the top of the text
                if (c.objectName === 'helpFixedHeadline' || c.objectName === 'helpScrollingHeadline') {
                    headKind = c.objectName === 'helpFixedHeadline' ? 'fixed' : 'scrolling'
                    headSeen = seenWhole(c)
                }
                walk(c)
            }
        }
        walk(_dlg.contentItem.parent)
        var f = _dlg.contentItem
        return JSON.stringify({ dialog: [r1(_dlg.x), r1(_dlg.y), r1(_dlg.width), r1(_dlg.height)],
                                content: rect(f), head: head, msg: msg, close: close,
                                headKind: headKind, headSeen: headSeen,
                                contentY: r1(f.contentY || 0), contentHeight: r1(f.contentHeight || 0),
                                height: r1(f.height) })
    }
}
'''


def run(font_scale, text_scale, cases):
    with tempfile.TemporaryDirectory(prefix='help-scroll-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, cases=cases, font_scale=font_scale, text_scale=text_scale), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=900)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    res = json.loads(line[5:])
    if 'error' in res:
        raise AssertionError(res['error'])
    # the QML engine reports a binding loop, a layout's endless rearrange or any other warning of a QML file (with its
    # place: «….qml:<line>») on stderr only: kept for the cell that wants none
    res['_qml_warnings'] = [l for l in proc.stderr.splitlines()
                            if 'Binding loop' in l or 'recursive rearrange' in l or '.qml:' in l]
    return res


def _case(name, heading, text, *, zone=0, height=800, zone_then=0):
    return dict(name=name, height=height, zone=zone, heading=heading, text=text, zoneThen=zone_then)


def _bottom(r):
    return r[1] + r[3]


# the free zone of the window: below the status bar, above the navigation bar; with the keyboard open, the zone itself
FREE = {0: (24, 800 - 48), ZONE: (0, ZONE)}


class TestTheHelpHeadlineScrolls(unittest.TestCase):

    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.x3 = run(2.0, 150, [_case('el', EL_HEAD, EL_TEXT), _case('cpfp', CPFP_HEAD, CPFP_TEXT),
                                _case('el-kb', EL_HEAD, EL_TEXT, zone=ZONE),
                                _case('cpfp-kb', CPFP_HEAD, CPFP_TEXT, zone=ZONE),
                                _case('cpfp-tall', CPFP_HEAD, CPFP_TEXT, height=1600)])
        cls.x1 = run(1.0, 100, [_case('el', EL_HEAD, EL_TEXT), _case('cpfp', CPFP_HEAD, CPFP_TEXT),
                                _case('el-kb', EL_HEAD, EL_TEXT, zone=ZONE),
                                _case('cpfp-kb', CPFP_HEAD, CPFP_TEXT, zone=ZONE),
                                _case('cpfp-kb-shrinks', CPFP_HEAD, CPFP_TEXT, zone=ZONE, zone_then=400)])

    def _scrolls_with_the_text(self, r, zone):
        """the text's view starts under the dialog's top padding (no fixed headline above it) and is at least half of
        the dialog; the headline is in the view before the drags and above it after them; the drags reached the end,
        where the text's last line is inside the view; the dialog and its Close button inside the free zone"""
        after = r['after']
        top, bottom = FREE[zone]
        return {'the headline scrolls': r['headKind'] == 'scrolling',
                'the view starts at the dialog top + 16': r['content'][1] == r['dialog'][1] + 16,
                'the view is at least half of the dialog': r['content'][3] >= r['dialog'][3] / 2,
                'headline in the view before': r['head'] is not None and r['head'][1] >= r['content'][1] - 0.5
                and r['head'][1] < _bottom(r['content']),
                'finger drags reached the end': 1 <= r['drags'] < 60
                and after['contentY'] >= after['contentHeight'] - after['height'] - 0.5,
                'headline above the view after': after['head'] is not None
                and _bottom(after['head']) <= after['content'][1] + 0.5,
                'the last line in the view after': after['msg'] is not None
                and after['content'][1] <= _bottom(after['msg']) <= _bottom(after['content']) + 0.5,
                'dialog in the free zone': r['dialog'][1] >= top - 0.5 and _bottom(r['dialog']) <= bottom + 0.5,
                'Close in the free zone after': after['close'] is not None and after['close'][1] >= top - 0.5
                and _bottom(after['close']) <= bottom + 0.5}

    def test_x3_the_headline_scrolls_with_the_text(self):
        got = {}
        for name, zone in (('el', 0), ('cpfp', 0), ('el-kb', ZONE), ('cpfp-kb', ZONE)):
            got.update({name + ': ' + k: v for k, v in self._scrolls_with_the_text(self.x3[name], zone).items()})
        self.assertEqual({k: True for k in got}, got, self.x3)

    def test_x1_the_greek_help_over_the_keyboard_scrolls_its_headline(self):
        # its fixed headline (three lines) left the text 148 of 356 dp on the base QML (sha d0d69161f, the report's base run)
        # with it the text's view is 356 − 16 − 8 − the footer: the content (the headline, 8 + 3 lines × 32, the column's
        # 16, the text) passes it by a few dp only, so the headline cannot leave the view: that key is left out
        r = self.x1['el-kb']
        got = self._scrolls_with_the_text(r, ZONE)
        del got['headline above the view after']
        self.assertEqual({k: True for k in got}, got, r)

    def test_laid_out_as_before(self):
        # measured on the base QML (sha d0d69161f) by this scene: the dialog's rectangle, the headline's and the text's
        got = {'x1 ' + n: self._layout(self.x1[n]) for n in ('el', 'cpfp', 'cpfp-kb')}
        got['x3 cpfp-tall'] = self._layout(self.x3['cpfp-tall'])
        self.assertEqual(BASE, got)

    @staticmethod
    def _layout(r):
        return {'dialog': r['dialog'], 'head': r['head'], 'msg': r['msg'], 'content': r['content'],
                'headKind': r['headKind']}

    def test_x1_the_zone_shrinks_the_headline_moves_into_the_text_at_its_top(self):
        r = self.x1['cpfp-kb-shrinks']
        then = r['then']
        got = {'fixed headline, scrolled before': r['after']['headKind'] == 'fixed' and r['after']['contentY'] > 0,
               'the headline in the text': then['headKind'] == 'scrolling',
               'view at the top of the text': then['contentY'] == 0, 'headline seen whole': then['headSeen'] is True}
        self.assertEqual({k: True for k in got}, got, r)

    def test_no_qml_warning(self):
        self.assertEqual({'x3': [], 'x1': []}, {'x3': self.x3['_qml_warnings'], 'x1': self.x1['_qml_warnings']})


# recorded by this scene on the base QML (sha d0d69161f; the base run's output, see the track's report): [x, y, w, h]
# of the dialog, the headline, the text and the text's view; the base headline is the header's (`fixed`)
BASE = {
    'x1 el': {'dialog': [24, 220, 312, 360], 'head': [24, 220, 312, 120], 'msg': [48, 356, 264, 152],
              'content': [48, 356, 264, 152], 'headKind': 'fixed'},
    'x1 cpfp': {'dialog': [24, 179, 312, 442], 'head': [24, 179, 312, 88], 'msg': [48, 283, 264, 266],
                'content': [48, 283, 264, 266], 'headKind': 'fixed'},
    'x1 cpfp-kb': {'dialog': [24, 32, 312, 356], 'head': [24, 32, 312, 88], 'msg': [48, 136, 264, 266],
                   'content': [48, 136, 264, 180], 'headKind': 'fixed'},
    'x3 cpfp-tall': {'dialog': [24, 72, 312, 1456], 'head': [24, 72, 312, 499], 'msg': [48, 587, 264, 2240],
                     'content': [48, 587, 264, 837], 'headKind': 'fixed'},
}


if __name__ == '__main__':
    unittest.main()
