"""Platurum, BR-524 (brief batch-111a item 2): the REAL ChannelOpenProgressDialog.qml never grows past the free zone of
the window — its content scrolls — on a 360 x 800 dp phone with a 24 dp status bar and a 48 dp navigation bar.

Behaviour, in a subprocess per text size (offscreen Qt, the app's Material style with Roboto, the real QEConfig and
M3Theme: the phone's font scale x the «Text size» setting): the dialog in its state `failed`, the Russian refusal for
a small channel with a node's reply of 300 characters (the most the screen shows of one, BR-493), the same text in
both runs:
- at ×3 (font scale 2.0, text size 150 %): the whole dialog and its «Ok» button inside the window, clear of both bars;
  the content is taller than its view, and finger drags (QTest press / ten moves / release on the content, real input:
  a Flickable that is not interactive does not move) scroll it to its end, where the last line of the reply is inside
  the visible part of the content and «Ok» is still inside the window;
- at ×1: the dialog does not reach under the navigation bar, and the same holds after the same drags;
- the short states at ×1 — the progress (spinner and peer), `failed` with a short reply, `success` with its info — are
  laid out as before: the dialog's rectangle and the rectangle of every text in it (window coordinates) equal the ones
  measured on the base QML (sha 543e4ae4d, the run named in the report).
No input field in the dialog: the keyboard's free zone does not apply to it. Expected bounds are worked out by hand from
the scene's inputs (window 800, status bar 24, navigation bar 48).

BR-526 (brief batch-526): at ×3 the headline with its icon took most of the dialog and only a slot under it scrolled.
Now, when the dialog scrolls and the fixed headline would leave its content less than half of the dialog, the
headline scrolls at the top of the content:
- at ×3 in `failed` (the same refusal): the content's view starts right under the dialog's top padding (window
  coordinates: the dialog's top 24 + 48 = 72, plus the padding 16), the headline is inside it before scrolling and
  above it after the finger drags to the end, and the view holds at least N_LINES whole lines of the node's reply;
- at ×3 in `backup_failed` (the longest gate state of the design, a stand-in of QEChannelGate.live): the same for the
  headline, and the last of the gate's buttons is inside the view after the drags;
- at ×1 the long refusal keeps the headline fixed above the content: the headline stands where M3Dialog puts it (the
  dialog's top + 24 margin + 24 icon + 16 spacing) before and after the drags.

BR-526 fix round 1: the app keeps ONE instance of the dialog (main.qml) and changes its state while it is open; the
content is shown from its top, with the headline of the new state, whenever what it shows changes. On that one instance,
after finger drags scrolled the content away from its top:
- at ×3 the gate's live view changes as its actions change it (`backup_failed` → Retry → `saving` → `backup_failed`
  again; drags → Save manually → `ask_sent`; drags → «No» → `backup_failed`): after each change the view is at the top
  of the content and the new headline (icon and title) is seen whole;
- at ×3 `failed` read to its end, a tap on «Ok» closes it, the next opening reuses it (what OpenChannelDialog.qml's
  handlers do) and fails with a short reply: the opening's headline and then the failure's are seen whole, the view at
  the top;
- at ×1 the long refusal, drags first, then the window gets shorter (800 → 560 dp): the headline moves into the content
  and is seen whole at its top.
Every run's stderr is kept: a binding loop or any other QML warning of the scene fails a cell of its own (the engine
reports them only there).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
PEER = '02a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90@203.0.113.7:9735'
T1 = 'The node refused to open the channel. Try another node, or try this one again later.'
# a reply of 300 characters: the CLN answer of BR-493 (tests/test_refusal_text_shown.py) and, by hand, its minimum
REPLY_300 = ('You gave bad parameters: channel capacity with funding 200000sat, reserves 2000sat/2000sat, '
             'max_htlc_value_in_flight_msat is 200000000msat, htlc_minimum_msat is 0msat, max_accepted_htlcs is 30, '
             'to_self_delay is 1008/144, channel capacity is 195000sat, which is below 250000sat (min_funding=250000sat)')
# the Russian screen of a refusal for a small channel (T2), as tests/qml/test_qml_open_refusal_scene.py types it from
# ru_RU.po — the longer of the two languages there
LONG = ('Узел отказался открыть канал: он принимает только каналы большего размера. Попробуйте сумму больше или '
        'другой узел.\n\nОтвет узла: «' + REPLY_300 + '»')
SHORT = T1 + '\n\nThe node\'s reply: “internal error 42”'
INFO = 'Channel established.'
# design v2 §3.1 RU, the longest gate state (as tests/qml/test_qml_open_channel_width.py types it)
LIVE_BACKUP_FAILED = {'state': 'backup_failed', 'cid': '01', 'title': 'Копия не сохранена',
                      'lines': ['Канал с Kestrel Mountain готов, но его копию не удалось записать в '
                                'platurum-channels-0a1b2c3d4e5f.txt.', 'Нет доступа к файлу.',
                                'Транзакция открытия ещё не отправлена — средства на месте.'],
                      'buttons': [{'action': 'retry', 'text': 'Повторить'},
                                  {'action': 'manual', 'text': 'Сохранить вручную'},
                                  {'action': 'cancel', 'text': 'Отменить открытие'}]}
# design v2 §3.1 RU, the other two states of the gate (as tests/qml/test_qml_open_channel_width.py types them)
LIVE_SAVING = {'state': 'saving', 'cid': '01', 'title': 'Сохраняем копию каналов…', 'buttons': [],
               'lines': ['Транзакция открытия уйдёт в сеть, когда копия будет записана в '
                         'platurum-channels-0a1b2c3d4e5f.txt и ещё 2 места.']}
LIVE_ASK_SENT = {'state': 'ask_sent', 'cid': '01', 'title': 'Копию отправили?',
                 'lines': ['Транзакция открытия уйдёт в сеть только после вашего «Да».'],
                 'buttons': [{'action': 'yes', 'text': 'Да, открыть канал'}, {'action': 'no', 'text': 'Нет'}]}


def _live(v):
    return json.dumps(v, ensure_ascii=False)


# BR-526 fix round 1: what the app does to the one instance after the case's drags (the scene's `then` steps)
STEPS_GATE = [dict(do='live', live=_live(LIVE_SAVING)),         # Retry: the gate writes the backup again
              dict(do='live', live=_live(LIVE_BACKUP_FAILED)),  # and fails again
              dict(do='drags'),
              dict(do='live', live=_live(LIVE_ASK_SENT)),       # Save manually, back from the share sheet
              dict(do='drags'),
              dict(do='live', live=_live(LIVE_BACKUP_FAILED))]  # «No»
STEPS_REUSE = [dict(do='ok'),      # a finger taps «Ok»
               dict(do='reopen'),  # the next opening: onChannelOpening of OpenChannelDialog.qml on the same instance
               dict(do='outcome', state='failed', text=SHORT)]  # onChannelOpenError
STEPS_SHRINK = [dict(do='height', height=560)]
# BR-526: whole lines of the node's reply the content's view holds at ×3 in `failed` (the brief's N; the reason is in
# the track's report)
N_LINES = 8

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

tmp = tempfile.mkdtemp(prefix='open-progress-')

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['font_scale']
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

class Daemon(QObject):
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return None

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')
config = SimpleConfig({'qml_m3_text_scale': args['text_scale']}, read_user_dir_function=lambda: tmp)
qeconfig = QEConfig(config)
engine = QQmlEngine()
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

def scroll_to_end(given):
    """finger drags until the content's end: each starts on the content (near its left edge, at 85 % of its height)
    and goes up to 24 dp below the dialog's top, past the content's top as a finger swipes on a phone (the Flickable
    keeps the grab; the release stays inside the dialog). The number of drags it took (0: the content fits), -1 if a
    drag moved nothing, 60 if the end was not reached in 60"""
    for i in range(60):
        cur = json.loads(w.measure(given))
        if cur['contentY'] >= cur['contentHeight'] - cur['height'] - 0.5:
            return i
        v = cur['content']
        y0 = v[1] + v[3] * 0.85
        drag(v[0] + 4, y0, y0 - (cur['dialog'][1] + 24))
        if json.loads(w.measure(given))['contentY'] <= cur['contentY']:
            return -1
    return 60

def step(s, given):
    """(BR-526 fix round 1) one thing the app or the person does to the SAME instance, then its measure"""
    n = None
    if s['do'] == 'drags':
        n = scroll_to_end(given)
    elif s['do'] == 'live':  # the gate's live view changes, as QEChannelGate.live after an action
        w.setLive(s['live'])
    elif s['do'] == 'ok':  # a finger taps «Ok» (none found: no tap, the dialog stays open and a cell says so)
        ok = json.loads(w.measure(given))['ok']
        if ok is not None:
            QTest.mouseClick(w, L, N, QPoint(round(ok[0] + ok[2] / 2), round(ok[1] + ok[3] / 2)))
    elif s['do'] == 'reopen':
        w.reopen(args['peer'])
    elif s['do'] == 'outcome':
        w.outcome(s['state'], s['text'])
    elif s['do'] == 'height':
        w.setHeight(s['height'])
    settle(1.0)
    m = json.loads(w.measure(s.get('text', given)))
    m['drags'] = n
    return m

out = {}
for case in args['cases']:
    w.showCase(args["peer"], case["state"], case["text"])
    settle()
    r = json.loads(w.measure(case['text']))
    r['drags'] = scroll_to_end(case['text'])
    r['after'] = json.loads(w.measure(case['text']))
    if args.get('shots'):
        w.grabWindow().save(os.path.join(args['shots'], 'open-progress-%s.png' % case['name']))
    r['then'] = [step(s, case['text']) for s in case.get('then', [])]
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
    property var genericShareDialog: null
    property var messageDialog: null
    property var _dlg: null
    Item {  // as main.qml: the first child of the overlay, the dialogs' parent
        id: _kfz
        parent: Overlay.overlay
        width: parent.width
        height: parent.height
        property string state: 'hidden'
    }
    function handleAuthRequired(o, m, t) {}
    QtObject {  // a stand-in of the wallet's QEChannelGate: its live view, set by a case of the gate
        id: gateStub
        property var live: null
        function act(action, cid) {}
    }

    // `state`: '', 'success', 'failed', or the live view of the gate as JSON
    function showCase(peer, state, text) {  // what OpenChannelDialog.qml's handlers do
        if (_dlg) { _dlg.allowClose = true; _dlg.close(); _dlg.destroy() }
        var component = Qt.createComponent(Qt.resolvedUrl('ChannelOpenProgressDialog.qml'))
        if (component.status !== Component.Ready) console.log('ERR ' + component.errorString())
        _dlg = component.createObject(app)
        _dlg.resetDialog()
        if (state.charAt(0) === '{') {
            gateStub.live = JSON.parse(state)
            _dlg.gate = gateStub
        }
        _dlg.peer = peer
        _dlg.open()
        if (state === 'failed') { _dlg.state = 'failed'; _dlg.error = text }
        if (state === 'success') { _dlg.info = text; _dlg.state = 'success' }
    }

    // (BR-526 fix round 1) on the SAME instance, as the app does: the gate's live view changes; the next opening
    // (OpenChannelDialog.qml onChannelOpening: resetDialog, the gate — its live view empty at the start —, the peer,
    // open); its outcome (onChannelOpenError / onChannelOpenSuccess)
    function setLive(state) { gateStub.live = JSON.parse(state) }
    function reopen(peer) {
        gateStub.live = { state: '', cid: '', title: '', lines: [], buttons: [] }
        _dlg.resetDialog()
        _dlg.gate = gateStub
        _dlg.peer = peer
        _dlg.open()
    }
    function outcome(state, text) {
        if (state === 'failed') { _dlg.state = 'failed'; _dlg.error = text }
        if (state === 'success') { _dlg.info = text; _dlg.state = 'success' }
    }

    function r1(v) { return Math.round(v * 10) / 10 }
    function rect(i) { var p = i.mapToItem(null, 0, 0); return [r1(p.x), r1(p.y), r1(i.width), r1(i.height)] }
    // (BR-526 fix round 1) the part of the window where an item of the dialog can be seen: the content's view (it
    // clips) for an item inside the content, the dialog for one in its header
    function seenWhole(i) {
        var clip = rect(_dlg.contentItem.parent)
        for (var p = i.parent; p; p = p.parent)
            if (p === _dlg.contentItem) { clip = rect(p); break }
        var r = rect(i)
        return r[1] >= clip[1] - 0.5 && r[1] + r[3] <= clip[1] + clip[3] + 0.5
    }

    function measure(given) {
        var texts = [], outside = [], ok = null, shown = null, head = null, lastGate = null, replyLine = null
        var headKind = null, headSeen = null
        function walk(item) {
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) {
                var c = kids[i]
                if (!c.visible || c.width <= 0 || c.height <= 0) continue
                var p = c.mapToItem(null, 0, 0)
                if (p.x < -0.5 || p.x + c.width > app.width + 0.5)
                    outside.push(('' + c).split('(')[0])
                if (c.text !== undefined && ('' + c.text) !== '' && c.lineCount !== undefined) {
                    texts.push({ t: ('' + c.text).slice(0, 24), r: rect(c) })
                    if (('' + c.text) === given) {
                        shown = rect(c)
                        replyLine = c.lineCount > 0 ? r1(c.contentHeight / c.lineCount) : null
                    }
                    if (('' + c.text) === ('' + _dlg.title)) head = rect(c)
                }
                if (c.objectName === 'channelGateButton') lastGate = rect(c)
                if (c.text === 'Ok' && c.lineCount === undefined) ok = rect(c)
                // the headline shown (icon and title): the one in the header or the one at the top of the content
                if (c.objectName === 'channelOpenFixedHeadline' || c.objectName === 'channelOpenScrollingHeadline') {
                    headKind = c.objectName === 'channelOpenFixedHeadline' ? 'fixed' : 'scrolling'
                    headSeen = seenWhole(c)
                }
                walk(c)
            }
        }
        walk(_dlg.contentItem.parent)
        var f = _dlg.contentItem  // the content: a Flickable (contentY etc. undefined → 0: nothing to scroll)
        return JSON.stringify({ dialog: [r1(_dlg.x), r1(_dlg.y), r1(_dlg.width), r1(_dlg.height)],
                                content: rect(f), texts: texts, shown: shown, ok: ok, head: head,
                                lastGate: lastGate, replyLine: replyLine, headKind: headKind, headSeen: headSeen,
                                opened: _dlg.opened === true,
                                outside: outside, title: '' + _dlg.title,
                                contentY: r1(f.contentY || 0), contentHeight: r1(f.contentHeight || 0),
                                height: r1(f.height), interactive: f.interactive === true })
    }
}
'''


def run(font_scale, text_scale, cases, shots=None):
    with tempfile.TemporaryDirectory(prefix='open-progress-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, peer=PEER, cases=cases, shots=shots, font_scale=font_scale,
                           text_scale=text_scale), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    res = json.loads(line[5:])
    if 'error' in res:
        raise AssertionError(res['error'])
    # (BR-526 fix round 1) the QML engine reports a binding loop, a layout's endless rearrange or any other warning of a
    # QML file (with its place: «….qml:<line>») on stderr only: kept for the cell that wants none
    res['_qml_warnings'] = [l for l in proc.stderr.splitlines()
                            if 'Binding loop' in l or 'recursive rearrange' in l or '.qml:' in l]
    return res


TOP, BOTTOM = 24, 800 - 48  # the free zone of the window: below the status bar, above the navigation bar


def _bottom(r):
    return r[1] + r[3]


class TestTheDialogScrolls(unittest.TestCase):

    maxDiff = None

    @classmethod
    def setUpClass(cls):
        shots = os.environ.get('PLATURUM_SHOTS') or None
        cls.x3 = run(2.0, 150, [dict(name='x3-long', state='failed', text=LONG, then=STEPS_REUSE),
                                dict(name='x3-backup', state=_live(LIVE_BACKUP_FAILED),
                                     text=LIVE_BACKUP_FAILED['lines'][-1], then=STEPS_GATE)], shots)
        # x1-shrink last: its step leaves the window shorter
        cls.x1 = run(1.0, 100, [dict(name='x1-long', state='failed', text=LONG),
                                dict(name='x1-progress', state='', text=''),
                                dict(name='x1-short', state='failed', text=SHORT),
                                dict(name='x1-success', state='success', text=INFO),
                                dict(name='x1-shrink', state='failed', text=LONG, then=STEPS_SHRINK)], shots)

    def test_the_fixture(self):
        self.assertEqual(300, len(REPLY_300))
        self.assertEqual(('Problem opening channel', 'Problem opening channel'),
                         (self.x3['x3-long']['title'], self.x1['x1-long']['title']))

    def _inside(self, r):
        """the dialog (before and after scrolling) inside the free zone; the content's end reached by finger drags
        (none needed if it fits); the reply's last line, after that, inside the visible part of the content"""
        after = r['after']
        got = {'dialog top': r['dialog'][1] >= TOP - 0.5, 'dialog bottom': _bottom(r['dialog']) <= BOTTOM + 0.5,
               'after: dialog bottom': _bottom(after['dialog']) <= BOTTOM + 0.5,
               'finger drags reached the end of the content': 0 <= r['drags'] < 60
               and after['contentY'] >= after['contentHeight'] - after['height'] - 0.5,
               'reply shown': r['after']['shown'] is not None,
               'after: last line above the content end': r['after']['shown'] is not None
               and _bottom(r['after']['shown']) <= _bottom(r['after']['content']) + 0.5,
               'after: last line below the content top': r['after']['shown'] is not None
               and _bottom(r['after']['shown']) >= r['after']['content'][1],
               'nothing past 360 dp': r['outside'] == []}
        return got

    def test_x3_the_last_line_of_the_reply_after_scrolling_and_ok_in_the_window(self):
        r = self.x3['x3-long']
        got = self._inside(r)
        got['Ok in the window'] = (r['ok'] is not None and r['ok'][1] >= TOP - 0.5
                                   and _bottom(r['ok']) <= BOTTOM + 0.5)
        # at x3 the content is taller than its view, and a finger moved it: not a scroll set from code
        got['the content overflows its view'] = r['contentHeight'] > r['height'] + 0.5
        got['a finger drag scrolled the content'] = r['drags'] >= 1 and r['after']['contentY'] > 0
        got['after: Ok in the window'] = (r['after']['ok'] is not None and r['after']['ok'][1] >= TOP - 0.5
                                          and _bottom(r['after']['ok']) <= BOTTOM + 0.5)
        self.assertEqual({k: True for k in got}, got, r)

    def test_x1_the_long_reply_stays_above_the_navigation_bar(self):
        r = self.x1['x1-long']
        got = self._inside(r)
        got['Ok in the window'] = (r['ok'] is not None and _bottom(r['ok']) <= BOTTOM + 0.5)
        self.assertEqual({k: True for k in got}, got, r)

    def _scrolls_with_the_content(self, r):
        """(BR-526) the content's view starts under the dialog's top padding — no fixed headline above it —, the
        headline is in the view before the drags and above it after them"""
        after = r['after']
        return {'the view starts at 72 + 16': r['content'][1] == 88,
                'headline in the view before': r['head'] is not None and r['head'][1] >= r['content'][1]
                and r['head'][1] < _bottom(r['content']),
                'a finger drag moved the content': r['drags'] >= 1 and after['contentY'] > 0,
                'headline above the view after': after['head'] is not None
                and _bottom(after['head']) <= after['content'][1] + 0.5}

    def test_x3_failed_the_headline_scrolls_and_the_reply_has_room(self):
        r = self.x3['x3-long']
        got = self._scrolls_with_the_content(r)
        lines = int((r['content'][3] + 0.5) // r['replyLine']) if r['replyLine'] else 0
        got['the view holds N_LINES lines of the reply'] = lines >= N_LINES
        self.assertEqual({k: True for k in got}, got, dict(lines=lines, r=r))

    def test_x3_backup_failed_the_headline_scrolls_and_the_last_button_is_reached(self):
        r = self.x3['x3-backup']
        self.assertEqual('Копия не сохранена', r['title'])
        got = self._scrolls_with_the_content(r)
        after = r['after']
        got['finger drags reached the end'] = 0 <= r['drags'] < 60 \
            and after['contentY'] >= after['contentHeight'] - after['height'] - 0.5
        got['the last gate button in the view after'] = after['lastGate'] is not None \
            and after['lastGate'][1] >= after['content'][1] - 0.5 \
            and _bottom(after['lastGate']) <= _bottom(after['content']) + 0.5
        got['dialog in the free zone'] = r['dialog'][1] >= TOP - 0.5 and _bottom(r['dialog']) <= BOTTOM + 0.5
        self.assertEqual({k: True for k in got}, got, r)

    def test_x1_the_headline_of_the_long_reply_stays_fixed(self):
        # (BR-526) at 100 % the headline is M3Dialog's: dialog top (the same 72 as at ×3: the dialog is capped)
        # + 24 margin + 24 icon + 16 spacing, before and after the drags
        r = self.x1['x1-long']
        self.assertEqual((72, 136, 136, True), (r['dialog'][1], r['head'][1], r['after']['head'][1],
                                                r['after']['contentY'] > 0), r)

    def test_x1_the_short_states_are_laid_out_as_before(self):
        # measured on the base QML (sha 543e4ae4d) by this scene: the dialog's rectangle and every text's. The texts
        # in any order (BR-526: the headline's header is the dialog's own now and the walk meets it last; the order of
        # the items in the tree is not seen on the screen)
        def key(t):
            return (t['r'], t['t'])
        got = {n: {'dialog': self.x1[n]['dialog'], 'texts': sorted(self.x1[n]['texts'], key=key)}
               for n in ('x1-progress', 'x1-short', 'x1-success')}
        want = {n: {'dialog': v['dialog'], 'texts': sorted(v['texts'], key=key)} for n, v in BASE_SHORT.items()}
        self.assertEqual(want, got)

    # (BR-526 fix round 1) the one instance, its content scrolled away from the top, then changed

    @staticmethod
    def _new_state_from_the_top(m, title):
        """after a change: the state's headline, the content's view at the content's top, the headline (icon and
        title) seen whole — in the header, or at the top of the content's view"""
        return {'title': m['title'] == title, 'view at the top of the content': m['contentY'] == 0,
                'headline seen whole': m['headSeen'] is True}

    def test_x3_a_new_state_of_the_gate_shows_its_headline(self):
        r = self.x3['x3-backup']
        a_saving, a_failed, drags1, b_ask, drags2, c_failed = r['then']
        got = {'scrolled before Retry': r['after']['contentY'] > 0,
               'scrolled before Save manually': drags1['drags'] >= 1 and drags1['contentY'] > 0,
               'scrolled before «No»': drags2['drags'] >= 1 and drags2['contentY'] > 0}
        for name, m, title in (('saving', a_saving, LIVE_SAVING['title']),
                               ('backup_failed again', a_failed, LIVE_BACKUP_FAILED['title']),
                               ('ask_sent', b_ask, LIVE_ASK_SENT['title']),
                               ('backup_failed after «No»', c_failed, LIVE_BACKUP_FAILED['title'])):
            got.update({name + ': ' + k: v for k, v in self._new_state_from_the_top(m, title).items()})
        self.assertEqual({k: True for k in got}, got, r['then'])

    def test_x3_the_reused_dialog_shows_the_next_opening_from_its_headline(self):
        r = self.x3['x3-long']
        tapped, opening, failed = r['then']
        got = {'read to its end': 0 <= r['drags'] < 60 and r['after']['contentY'] > 0,
               '«Ok» closed it': tapped['opened'] is False, 'opened again': opening['opened'] is True}
        got.update({'opening: ' + k: v for k, v in self._new_state_from_the_top(opening, 'Opening Channel...').items()})
        got.update({'failed: ' + k: v for k, v in self._new_state_from_the_top(failed, 'Problem opening channel').items()})
        self.assertEqual({k: True for k in got}, got, r['then'])

    def test_x1_a_shorter_window_moves_the_headline_into_the_content_at_its_top(self):
        r = self.x1['x1-shrink']
        shorter, = r['then']
        got = {'fixed headline, scrolled before': r['after']['headKind'] == 'fixed' and r['after']['contentY'] > 0,
               'the headline in the content': shorter['headKind'] == 'scrolling'}
        got.update(self._new_state_from_the_top(shorter, 'Problem opening channel'))
        self.assertEqual({k: True for k in got}, got, shorter)

    def test_no_qml_warning(self):
        # a binding loop (or any QML warning) changes no number the cells above measure: it is only on stderr
        self.assertEqual({'x3': [], 'x1': []}, {'x3': self.x3['_qml_warnings'], 'x1': self.x1['_qml_warnings']})


# recorded by this scene on the base QML (sha 543e4ae4d; the base run's assertion output, see the report): [x, y, w, h]
BASE_SHORT = {
    'x1-progress': {'dialog': [24, 270, 312, 260],
                    'texts': [{'r': [24, 270, 312, 56], 't': 'Opening Channel...'},
                              {'r': [60, 418, 240, 60], 't': '02a1b2c3d4e5f60718293a4b'}]},
    'x1-short': {'dialog': [24, 161, 312, 478],
                 'texts': [{'r': [24, 225, 312, 64], 't': 'Problem opening channel'},
                           {'r': [278.9, 589.5, 18.1, 19], 't': 'Ok'},
                           {'r': [60, 317, 240, 60], 't': '02a1b2c3d4e5f60718293a4b'},
                           {'r': [96, 421, 200, 114], 't': 'The node refused to open'}]},
    'x1-success': {'dialog': [24, 224, 312, 352],
                   'texts': [{'r': [24, 288, 312, 32], 't': 'Success!'},
                             {'r': [278.9, 526.5, 18.1, 19], 't': 'Ok'},
                             {'r': [60, 348, 240, 60], 't': '02a1b2c3d4e5f60718293a4b'},
                             {'r': [96, 453, 200, 19], 't': 'Channel established.'}]},
}
