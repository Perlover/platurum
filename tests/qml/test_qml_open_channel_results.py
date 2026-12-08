"""Platurum, batch ui-batch-105a (BR-498): in «Open channel», the list of the node search's results shows while the
search is in use — after a pick it is gone, the typed text and the chosen node stay; a tap on the field brings the same
results back; the focus leaving the field (a tap elsewhere, the keyboard's Back) hides it.

Behaviour (real objects; the expected values are literals written here by hand — the aliases of the stand-in results,
one pick per tap, «moved 0 px» — never read from the code under test): the REAL OpenChannelDialog in the scene of
test_qml_keyboard_tap (offscreen Qt in a subprocess, the app's Material style; the REAL controls/M3KeyboardZone.qml
bound as main.qml binds it with a fake keyboard, and M3KeyboardFollower), over the stand-in opener of
test_qml_max_switch_swipe given a search: three results for any text, the pale completion of the first one for «kes»
(as the real opener: «Kestrel» starts with it), chooseSearchResult recorded and turning the result into the chosen node.
The fake keyboard opens 150 ms after a text input takes the focus (as a phone's does: a moment later, not at the same
instant) and closes 30 ms after the focus leaves one; the gestures are real touch sequences of QtTest's TestCase (a press, a wait, a move of 1 px, the release); keys
are QtTest key clicks.
- R1 a tap on the second result with the keyboard open: the pick (one chooseSearchResult(1)), the result did not move
  under the finger; then the list is hidden, the field still reads «kes», the chosen node «Kestrel Mountain» shows,
  the keyboard closed. R2 then a tap on the field: the field has the focus and the same three results show again.
- R3 Enter: the pick of the first result, the list hidden, the text kept, the chosen node «Kestrel».
- R4 a tap on the dialog's title with the keyboard open: the field loses the focus, the list is hidden, nothing picked.
- R5 the keyboard closed by itself (its Back): the focus leaves the field, the list is hidden and no pale completion
  is drawn; then a real tap on the field: nothing picked, the field has the focus, the keyboard open, the same three
  results show again (the path of R2).
- R6 a press on «Max» (below the list) with the keyboard open: the switch takes the focus from the search at the press,
  yet the list stays while the finger is down (the zone's hold, BR-427): the switch moved by 0, one toggle; after the
  lift the list is hidden.
- R7 (review NF1) the keyboard closed by itself, and a tap on the field 100 ms later, while the zone still keeps the
  closed keyboard's height (the press is held: 'closing'): nothing picked, the field has the focus, the keyboard open,
  the same three results.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .test_qml_keyboard_tap import (ROOT, M3, WIDTH, HEIGHT, FREE, NAV, STATUS, TALL, TALL_FREE, _ZONE,
                                    _swipe_script)

RESULTS = [
    {'alias': 'Kestrel', 'nodeIdPrefix': '033cb14bb7e2bf74', 'channels': 20, 'channelOpen': False, 'otherDevice': False},
    {'alias': 'Kestrel Mountain', 'nodeIdPrefix': '02a1b2c3d4e5f607', 'channels': 7, 'channelOpen': False,
     'otherDevice': False},
    {'alias': 'Old Kestrel', 'nodeIdPrefix': '03ffeeddccbbaa99', 'channels': 3, 'channelOpen': False,
     'otherDevice': False},
]
ALIASES = ['Kestrel', 'Kestrel Mountain', 'Old Kestrel']


def _script():
    script = _swipe_script()
    for old, new in (
            ('    def suggestion(self): return {}',
             '    def suggestion(self): return getattr(self, "_chosen", None) or {}'),
            ("    def searchText(self): return ''\n    @searchText.setter\n    def searchText(self, t): pass",
             "    def searchText(self): return getattr(self, '_search', '')\n    @searchText.setter\n"
             "    def searchText(self, t):\n        self._search = t\n        self.searchChanged.emit()"),
            ('    def searchResults(self): return []',
             "    def searchResults(self): return args['results'] if getattr(self, '_search', '').strip() else []"),
            ("    def searchCompletion(self): return ''",
             "    def searchCompletion(self): return 'trel' if getattr(self, '_search', '') == 'kes' else ''"),
            ('    def chooseSearchResult(self, i): pass',
             "    def chooseSearchResult(self, i):\n        CALLS.append(('chooseSearchResult', i))\n"
             "        self._chosen = args['results'][i]\n        self.suggestionChanged.emit()"),
    ):
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    return script


_SCENE = r'''
ApplicationWindow {
    id: app
    width: %WIDTH%
    height: %HEIGHT%
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: %NAV%
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: _keyboardFreeZone
''' + _ZONE + r'''
    // the phone's keyboard opens a moment after a text input takes the focus (review NF1: not at the same instant)
    property int kbOpenDelay: 150
    Timer { id: kbOpening; interval: app.kbOpenDelay; onTriggered: if (app._typing(app.activeFocusItem)) app.kbOpen = true }
    Connections {
        target: app
        function onActiveFocusItemChanged() {
            if (app._typing(app.activeFocusItem))
                kbOpening.restart()
        }
    }
    // a fresh window (and opener) for every row: nothing a row leaves behind (the chosen node, the place the content
    // was scrolled to) carries into the next
    Component { id: dialogComponent; OpenChannelDialog { } }
    property var dialog: null
    function _fresh() {
        if (dialog) {
            dialog.close()
            dialog.destroy()
            dialog = null
            tc.wait(400)
        }
        app.kbOpen = false
        dialog = dialogComponent.createObject(app)
        dialog.open()
        tc.wait(400)
    }

    TestCase { id: tc; when: false; name: 'results' }
    function _all(item, pred, acc) {
        if (!item)
            return acc
        if (pred(item))
            acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _all(kids[i], pred, acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _all(item.contentItem, pred, acc)
        return acc
    }
    function _search() { return _all(dialog.contentItem, function(x) { return x.riseToTop === true }, [])[0] }
    // the search field's pale completion drawn (BR-50; while drawn, a tap on the field takes it: BR-57)
    function _hint() { return _all(_search(), function(x) { return x.objectName === 'completionHint' }, [])[0].visible }
    function _group() { return _all(dialog.contentItem, function(x) { return x.objectName === 'searchResults' }, [])[0] }
    function _rows() {
        return _all(_group(), function(x) { return x.headline !== undefined && x.supporting !== undefined }, [])
    }
    // the shown list: its visible rows' headlines ([] when the list is hidden)
    function _shown() {
        var g = _group()
        if (!g.visible)
            return []
        return _rows().filter(function(x) { return x.visible }).map(function(x) { return '' + x.headline })
    }
    // the chosen node's card: the visible node row outside the list of results
    function _chosen() {
        var rows = _rows()
        var l = _all(dialog.contentItem, function(x) { return x.headline !== undefined && x.supporting !== undefined
                                                              && x.visible && rows.indexOf(x) < 0 }, [])
        return l.map(function(x) { return '' + x.headline })
    }
    function _row(alias) { return _rows().filter(function(x) { return '' + x.headline === alias })[0] }
    function _max() {
        return _all(dialog.contentItem, function(x) { return x.text === 'Max' && x.checkable !== undefined
                                                             && x.indicator !== undefined }, [])[0]
    }
    function _title() {
        // (the scene's root: the Overlay, where the dialog's header is, and the content)
        return _all(_keyboardFreeZone.Window.contentItem, function(x) {
            return x.text === 'Open Lightning Channel' && x.font !== undefined && x.visible }, [])[0]
    }
    function _mid(item) { return item.mapToItem(app.contentItem, item.width / 2, item.height / 2) }
    function _touch(phase, x, y) {
        var s = tc.touchEvent(app.contentItem)
        if (phase === 'press') s.press(0, app.contentItem, x, y)
        else if (phase === 'move') s.move(0, app.contentItem, x, y)
        else s.release(0, app.contentItem, x, y)
        s.commit()
    }
    // a tap: the press, `wait` ms, a move of 1 px, the release; `during` is called while the finger is down
    function _tap(item, wait, during) {
        var p = _mid(item)
        _touch('press', p.x, p.y)
        var held = _keyboardFreeZone.held === true
        tc.wait(wait)
        var d = during ? during(p) : null
        _touch('move', p.x, p.y + 1)
        _touch('release', p.x, p.y + 1)
        tc.wait(500)
        return { held: held, during: d }
    }
    function _state() {
        var f = _search()
        return { shown: _shown(), focus: f.field.activeFocus, text: '' + f.text, chosen: _chosen(), kbOpen: app.kbOpen }
    }
    // the search typed into with the keyboard open: «kes», the debounce over
    function _typed() {
        _fresh()
        var f = _search()
        f.field.forceActiveFocus()
        tc.wait(400)
        tc.keyClick('k')
        tc.keyClick('e')
        tc.keyClick('s')
        tc.wait(600)
        return _state()
    }
    function gesture(json) {   // (a script error is returned as the row, for the cell to show)
        try {
            return _gesture(json)
        } catch (e) {
            return JSON.stringify({ scriptError: '' + e + ' ' + e.stack })
        }
    }
    function _gesture(json) {
        var g = JSON.parse(json)
        var r = { before: _typed() }
        if (g.scenario === 'tapPick') {          // R1, R2
            var row = _row('Kestrel Mountain')
            // the row above the keyboard (where a finger can reach it)
            r.rowInView = _mid(row).y + row.height / 2 <= _keyboardFreeZone.height
            var t = _tap(row, 300, function(p) { return _mid(row).y - p.y })
            r.held = t.held
            r.movedBy = t.during
            r.after = _state()
            r.fieldInView = _mid(_search()).y + _search().height / 2 <= _keyboardFreeZone.height
            var tf = _tap(_search(), 50)
            r.again = _state()
            // (recorded, not asserted: how many of the results shown again are above the keyboard)
            r.againRowsInView = _rows().filter(function(x) {
                return x.visible && _mid(x).y + x.height / 2 <= _keyboardFreeZone.height }).length
        } else if (g.scenario === 'enter') {     // R3
            tc.keyClick(Qt.Key_Return)
            tc.wait(500)
            r.after = _state()
        } else if (g.scenario === 'away') {      // R4
            var tt = _tap(_title(), 50)
            r.held = tt.held
            r.after = _state()
        } else if (g.scenario === 'back') {      // R5
            app.kbOpen = false                    // the keyboard's Back: it closes by itself
            tc.wait(500)
            r.after = _state()
            r.hintAfter = _hint()
            _tap(_search(), 50)                   // then a real tap on the field
            r.again = _state()
        } else if (g.scenario === 'backQuick') { // R7
            app.kbOpen = false                    // the keyboard's Back: it closes by itself
            tc.wait(100)                          // inside the zone's closing pause (it keeps the old height)
            var tq = _tap(_search(), 50, function(p) { return '' + _keyboardFreeZone.state })
            r.held = tq.held
            r.during = tq.during
            r.again = _state()
        } else if (g.scenario === 'max') {       // R6
            var sw = _max()
            var tm = _tap(sw, 300, function(p) {
                return { movedBy: _mid(sw).y - p.y, shown: _shown(), switchFocus: sw.activeFocus }
            })
            r.held = tm.held
            r.during = tm.during
            r.checked = sw.checked
            r.after = _state()
        }
        return JSON.stringify(r)
    }
}
'''


def run(gestures, height=HEIGHT, free=FREE):
    text = (_SCENE.replace('%WIDTH%', str(WIDTH)).replace('%HEIGHT%', str(height)).replace('%FREE%', str(free))
            .replace('%NAV%', str(NAV)).replace('%STATUS%', str(STATUS)))
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': 100, 'phone': 1.0, 'ru': [], 'gestures': gestures, 'max_sats': 0, 'results': RESULTS}
        proc = subprocess.run([sys.executable, '-c', _script(), M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=600, cwd=ROOT)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    print('OPEN-CHANNEL-RESULTS', json.dumps(out['results']))
    return out['results']


class TestTheResultsList(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run([{'scenario': s} for s in ('away', 'tapPick', 'enter', 'back', 'backQuick')])
        cls.tall = run([{'scenario': 'max'}], height=TALL, free=TALL_FREE)

    def test_the_search_shows_its_results(self):
        # the state every row starts from: the search focused, «kes» typed, the keyboard open, the three results
        got = [(x['before']['shown'], x['before']['focus'], x['before']['text'], x['before']['kbOpen'])
               for x in self.r + self.tall]
        self.assertEqual([(ALIASES, True, 'kes', True)] * 6, got, self.r + self.tall)

    def test_r1_a_tap_on_a_result_picks_it_and_hides_the_list(self):
        r = self.r[1]
        self.assertEqual(([['chooseSearchResult', 1]], True, True, 0),
                         (r['calls'], r['rowInView'], r['held'], r['movedBy']), r)
        self.assertEqual({'shown': [], 'focus': False, 'text': 'kes', 'chosen': ['Kestrel Mountain'], 'kbOpen': False},
                         r['after'], r)

    def test_r2_a_tap_on_the_field_shows_the_same_results(self):
        r = self.r[1]
        self.assertEqual({'shown': ALIASES, 'focus': True, 'text': 'kes', 'chosen': ['Kestrel Mountain'],
                          'kbOpen': True}, r['again'], r)
        # the field tapped where a finger reaches it; the tap picked nothing
        self.assertEqual(([['chooseSearchResult', 1]], True), (r['calls'], r['fieldInView']), r)

    def test_r3_enter_picks_the_first_and_hides_the_list(self):
        r = self.r[2]
        self.assertEqual([['chooseSearchResult', 0]], r['calls'], r)
        self.assertEqual({'shown': [], 'focus': False, 'text': 'kes', 'chosen': ['Kestrel'], 'kbOpen': False},
                         r['after'], r)

    def test_r4_a_tap_elsewhere_hides_the_list(self):
        r = self.r[0]
        self.assertEqual(([], True), (r['calls'], r['held']), r)
        self.assertEqual({'shown': [], 'focus': False, 'text': 'kes', 'chosen': [], 'kbOpen': False}, r['after'], r)

    def test_r5_the_keyboards_back_hides_it_and_a_tap_shows_it(self):
        r = self.r[3]
        # one comparison of the whole row: the tap's pick, the state after Back and after the tap, each seen in a red
        self.assertEqual({'calls': [],
                          'after': {'shown': [], 'focus': False, 'text': 'kes', 'chosen': [], 'kbOpen': False},
                          'hintAfter': False,
                          'again': {'shown': ALIASES, 'focus': True, 'text': 'kes', 'chosen': [], 'kbOpen': True}},
                         {k: r.get(k) for k in ('calls', 'after', 'hintAfter', 'again')}, r)

    def test_r7_a_tap_on_the_field_in_the_closing_pause_shows_the_results(self):
        r = self.r[4]
        # the state produced: the press came while the zone still kept the closed keyboard's height (held, 'closing');
        # one comparison of the whole row, each part seen in a red
        self.assertEqual({'calls': [], 'held': True, 'during': 'closing',
                          'again': {'shown': ALIASES, 'focus': True, 'text': 'kes', 'chosen': [], 'kbOpen': True}},
                         {k: r.get(k) for k in ('calls', 'held', 'during', 'again')}, r)

    def test_r6_a_press_below_the_list_does_not_move_under_the_finger(self):
        r = self.tall[0]
        self.assertEqual(([['updateMaxAmount']], True, True),
                         (r['calls'], r['held'], r['checked']), r)
        self.assertEqual({'movedBy': 0, 'shown': ALIASES, 'switchFocus': True}, r['during'], r)
        self.assertEqual([], r['after']['shown'], r)


if __name__ == '__main__':
    unittest.main()
