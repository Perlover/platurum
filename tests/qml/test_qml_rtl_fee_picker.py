"""Platurum (BR-537; the rule of BR-138 "in amounts the unit stands right of the digits"): in Arabic and Persian the
manual fee rows of M3FeePicker read "field, then unit" as in English — the manual rate ("Rate" | "sat/vB") and the
manual total ("Total" | "sat"); the text inside the field and its floating label stay aligned as before (to the right in
Arabic and Persian, to the left in English); typing into the total still reaches the finalizer. One picker serves the
send confirmation, BumpFeeDialog, CancelTxDialog and CpfpDialog: the scene is the send confirmation.

The scene is the confirmation scene of test_qml_rtl_confirm_amount (ConfirmTxDialog over the stand-in finalizer of
test_qml_fiat_show built on the REAL TxFeeSlider, the REAL QEConfig; offscreen Qt in a subprocess with the app's Material
style and Roboto, its phone-wide window), run with the language of the run (ar_SA, fa_IR: QEConfig mirrors the app;
en_UK: it does not), its window carrying the window's two LayoutMirroring lines CUT OUT of main.qml as text (linter part:
explain_money_scene.mirror_from_main_qml). The fee method is set to Manual through the finalizer, as the picker's
"Manual" segment sets it.

Where the expected values come from (outside the code under test): the order "field left, unit right" is a literal rule
of the brief (the unit's left edge past the field's right edge); "as in English" — the Arabic and Persian x and width of
each field and each unit equal the English run's (within 1 px); the unit texts are the scene's literals ('sat/vB', 'sat');
the alignments are Qt's literal values (Qt.AlignLeft 1, Qt.AlignRight 2: right in a mirrored run, left in English, as on
the base); the run is mirrored or not by its language (the row's own LayoutMirroring.enabled is read back, so an
unmirrored Arabic run cannot pass for a cured one); the digits typed and the fee the finalizer holds after it are the
same literal string; English stays where it stood — the edges of its fields and units measured before the change and
written here as literals (EN_BASE, with the commits they were measured on).
"""
import json
import unittest

from .explain_money_scene import mirror_from_main_qml
from .test_qml_fiat_show import _HEAD, _run_light
from .test_qml_keyboard_tap import _ZONE

TOL = 1.0
LANGUAGES = ('en_UK', 'ar_SA', 'fa_IR')
RTL = {'ar_SA', 'fa_IR'}
ALIGN_LEFT, ALIGN_RIGHT = 1, 2       # Qt.AlignLeft, Qt.AlignRight
MANUAL = 3                           # FeeSlider.FSMethod.MANUAL
TYPED = '20000'                      # typed into the manual total
# English, as measured by the implementer of batch-536 on 8bae5486f (board item BR-537) and again on 74760bbc2 before
# this change: [left, right] of the field and of the unit, per row — English stays as it was
EN_BASE = {'rate': {'field': (32, 270), 'unit': (278, 328)}, 'total': {'field': (32, 296), 'unit': (304, 328)}}

_SCENE = _HEAD.replace('    id: app\n', '    id: app\n' + mirror_from_main_qml() + '\n', 1) + r'''
    ConfirmTxDialog { id: target; finalizer: theFinalizer; satoshis: theAmount }
    Component.onCompleted: target.open()
    function manual(m) { theFinalizer.method = m }
    function find(item, test) {
        if (!item)
            return null
        if (test(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = find(kids[i], test)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return find(item.contentItem, test)
        return null
    }
    function fieldOf(label) {   // the SHOWN M3TextField of that label (its `field` is the Controls TextField)
        return find(target.contentItem, function (it) { return it.label === label && it.field !== undefined && app.shown(it) })
    }
    function pointOf(name) {
        var f = fieldOf(name === 'total' ? 'Total' : 'Rate').field
        var p = f.mapToItem(null, f.width / 2, f.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    function box(it) {
        var p = it.mapToItem(null, 0, 0)
        return { x: p.x, w: it.width, text: '' + it.text, visible: app.shown(it) }
    }
    // a manual row: its field (the M3TextField), the unit beside it (the row's other child, a text), the row's
    // mirroring, the alignment of the text inside the field and of its floating label (the field's child showing the
    // label's text)
    function row(label) {
        var f = fieldOf(label)
        if (!f)   // the row is not shown in this window
            return null
        var r = f.parent, unit = null
        for (var i = 0; i < r.children.length; i++)
            if (r.children[i] !== f && r.children[i].text !== undefined)
                unit = r.children[i]
        var ph = find(f.field, function (it) { return it !== f.field && it.text === label && it.font !== undefined })
        return { mirrored: r.LayoutMirroring.enabled, field: box(f), unit: box(unit),
                 textAlign: f.field.effectiveHorizontalAlignment,
                 labelAlign: ph ? ph.effectiveHorizontalAlignment : null }
    }
    function measure() {
        return JSON.stringify({ method: theFinalizer.method, rate: row('Rate'), total: row('Total'),
                                userFee: theFinalizer.userFee })
    }
}
'''


class TestManualFeeReadsFieldThenUnit(unittest.TestCase):
    """linter part (the window's two LayoutMirroring lines cut out of main.qml as text); the dialog, the picker, the
    fee slider and the config are the real ones"""

    @classmethod
    def setUpClass(cls):
        cls.geo, cls.typed, cls.outs = {}, {}, []
        for language in LANGUAGES:
            out = _run_light('script', _SCENE, script=[['call', 'manual', MANUAL], ['measure', 'manual'],
                                                       ['click', 'total'], ['type', TYPED], ['measure', 'typed']],
                             language=language, setting=100, system=1.0)
            cls.outs.append(out)
            cls.geo[language] = out['steps'][0]['state']
            cls.typed[language] = out['steps'][1]['state']
        print('BR-537 geo', json.dumps(cls.geo))

    def test_the_runs_are_what_they_say(self):
        """produced, not guarded: the method is Manual, both rows shown, mirrored exactly in ar/fa"""
        for language, g in self.geo.items():
            for name, unit in (('rate', 'sat/vB'), ('total', 'sat')):
                with self.subTest(language=language, row=name):
                    r = g[name]
                    self.assertEqual((MANUAL, language in RTL, True, True, unit),
                                     (g['method'], r['mirrored'], r['field']['visible'], r['unit']['visible'],
                                      r['unit']['text']))

    def test_field_then_unit(self):
        """the brief's rule: the unit stands right of the field (its left edge past the field's right edge)"""
        for language, g in self.geo.items():
            for name in ('rate', 'total'):
                with self.subTest(language=language, row=name):
                    f, u = g[name]['field'], g[name]['unit']
                    self.assertGreaterEqual(u['x'] + TOL, f['x'] + f['w'])

    def test_english_as_it_was(self):
        """English: each field and each unit where it stood before the change (the measured literals above)"""
        for name, parts in EN_BASE.items():
            for part, (left, right) in parts.items():
                with self.subTest(row=name, part=part):
                    b = self.geo['en_UK'][name][part]
                    self.assertEqual((left, right), (round(b['x']), round(b['x'] + b['w'])))

    def test_rows_stand_where_they_stand_in_english(self):
        """the field and the unit of each row in ar and fa: the x and the width of en's"""
        e = self.geo['en_UK']
        for language in RTL:
            for name in ('rate', 'total'):
                for part in ('field', 'unit'):
                    with self.subTest(language=language, row=name, part=part):
                        got, want = self.geo[language][name][part], e[name][part]
                        self.assertAlmostEqual(want['x'], got['x'], delta=TOL)
                        self.assertAlmostEqual(want['w'], got['w'], delta=TOL)

    def test_text_and_label_aligned_as_before(self):
        """inside the field: the text and its floating label to the right in a mirrored run, to the left in English"""
        for language, g in self.geo.items():
            want = ALIGN_RIGHT if language in RTL else ALIGN_LEFT
            for name in ('rate', 'total'):
                with self.subTest(language=language, row=name):
                    self.assertEqual((want, want), (g[name]['textAlign'], g[name]['labelAlign']))

    def test_typing_reaches_the_fee(self):
        """the digits typed into the manual total are the fee the finalizer holds"""
        for language, g in self.typed.items():
            with self.subTest(language=language):
                self.assertEqual(TYPED, g['userFee'])

    def test_no_errors(self):
        for out in self.outs:
            self.assertEqual((out['pythonErrors'], out['messages']), ([], []))


class TestTheOtherWindowsOfThePicker(unittest.TestCase):
    """Arabic, the three other windows of the picker (the REAL dialogs over the same stand-in fee slider: their own
    figures are absent, so the QML messages are not asserted): the one manual row each of them shows stands at the
    literals of EN_BASE, mirrored. linter part: as in the class above."""

    # dialog -> its finalizer property, the manual row it shows, the one it does not
    WINDOWS = {'BumpFeeDialog': ('rbffeebumper', 'rate', 'total'), 'CancelTxDialog': ('txcanceller', 'rate', 'total'),
               'CpfpDialog': ('cpfpfeebumper', 'total', 'rate')}
    _CONFIRM = 'ConfirmTxDialog { id: target; finalizer: theFinalizer; satoshis: theAmount }'

    def test_field_then_unit(self):
        self.assertEqual(1, _SCENE.count(self._CONFIRM))
        for dialog, (prop, shown, hidden) in self.WINDOWS.items():
            with self.subTest(dialog=dialog):
                scene = _SCENE.replace(self._CONFIRM, '%s { id: target; %s: theFinalizer }' % (dialog, prop))
                out = _run_light('script', scene, script=[['call', 'manual', MANUAL], ['measure', 'manual']],
                                 language='ar_SA', setting=100, system=1.0)
                g = out['steps'][0]['state']
                self.assertIsNone(g[hidden])
                r = g[shown]
                edges = {k: (round(r[k]['x']), round(r[k]['x'] + r[k]['w'])) for k in ('field', 'unit')}
                self.assertEqual((True, EN_BASE[shown], ALIGN_RIGHT), (r['mirrored'], edges, r['textAlign']))


# --- the keyboard (the rule of BR-427): the row with the field changed, so one tap with the keyboard open ------------

HEIGHT, FREE, STATUS = 733, 498, 67   # dp: the emulator's window, the zone above the keyboard, the screen above the window

_KB_HEAD = _HEAD.replace('    height: 900\n', '    height: %d\n' % HEIGHT, 1).replace(
    "    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }\n",
    '    property Item keyboardFreeZone: _keyboardFreeZone\n', 1)
assert _KB_HEAD.count('_keyboardFreeZone') == 1 and ('height: %d\n' % HEIGHT) in _KB_HEAD, 'the head of test_qml_fiat_show changed'

_KB_SCENE = 'import QtTest\n' + _KB_HEAD.replace('    id: app\n', '    id: app\n' + mirror_from_main_qml() + '\n', 1) + (
    _ZONE.replace('%HEIGHT%', str(HEIGHT)).replace('%FREE%', str(FREE)).replace('%STATUS%', str(STATUS))) + r'''
    ConfirmTxDialog { id: target; finalizer: theFinalizer; satoshis: theAmount }
    Component.onCompleted: target.open()
    function manual(m) { theFinalizer.method = m }
    TestCase { id: tc; when: false; name: 'tap' }
    function find(item, test) {
        if (!item)
            return null
        if (test(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = find(kids[i], test)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return find(item.contentItem, test)
        return null
    }
    function _mid(item) { return item.mapToItem(app.contentItem, item.width / 2, item.height / 2) }
    function _touch(phase, x, y) {
        var s = tc.touchEvent(app.contentItem)
        if (phase === 'press') s.press(0, app.contentItem, x, y)
        else if (phase === 'move') s.move(0, app.contentItem, x, y)
        else s.release(0, app.contentItem, x, y)
        s.commit()
    }
    property string result: ''
    // the manual total focused, the keyboard opened (or not), the digits typed; then one finger on the send button:
    // a press, a wait, a move of 1 px (a finger is never still), the release
    function tap(keyboard, digits) {
        var root = _keyboardFreeZone.Window.contentItem
        var f = find(root, function (it) { return it.label === 'Total' && it.field !== undefined }).field
        f.forceActiveFocus()
        tc.wait(50)
        app.kbOpen = keyboard
        tc.wait(400)
        f.selectAll()   // the field shows the current fee: the typed digits replace it
        for (var i = 0; i < digits.length; i++)
            tc.keyClick(digits[i])
        tc.wait(100)
        var b = find(root, function (it) { return it.text === 'Pay...' && it.clicked !== undefined
                                                  && it.pressed !== undefined && it.visible })
        var r = { found: !!b, mirrored: f.LayoutMirroring.enabled, state: '' + _keyboardFreeZone.state,
                  zone: _keyboardFreeZone.height, clicks: [] }
        b.clicked.connect(function () { r.clicks.push(theFinalizer.userFee) })
        var p = _mid(b)
        _touch('press', p.x, p.y)
        r.heldAtPress = _keyboardFreeZone.held === true
        tc.wait(300)
        r.movedBy = _mid(b).y - p.y
        r.kbOpenAtWait = app.kbOpen
        _touch('move', p.x, p.y + 1)
        _touch('release', p.x, p.y + 1)
        tc.wait(400)
        r.kbOpenAfter = app.kbOpen
        r.zoneAfter = _keyboardFreeZone.height
        result = JSON.stringify(r)
    }
    function measure() { return result }
}
'''


class TestManualFeeOneTapWithTheKeyboard(unittest.TestCase):
    """Behaviour (the rule of BR-427 for a changed row with a field): Arabic, the send confirmation with the manual
    fee, the REAL controls/M3KeyboardZone.qml bound as main.qml binds it with a fake keyboard (test_qml_keyboard_tap's
    zone: the keyboard closes a moment after the focus leaves a text input), the touch sequence of QtTest's TestCase. The
    total typed with the keyboard open, ONE tap on "Pay..." = one action on the typed fee, the button not moved while
    the finger is down; the keyboard closed afterwards and the zone back at the window. Expected values are literals
    written here: one action, the typed digits, 0 px, the window's height. linter part: the window's two
    LayoutMirroring lines cut out of main.qml as text, as in the class above."""

    @classmethod
    def setUpClass(cls):
        cls.outs, cls.r = [], {}
        for keyboard in (True, False):
            out = _run_light('script', _KB_SCENE, script=[['call', 'manual', MANUAL], ['call', 'tap', keyboard, TYPED],
                                                          ['measure', 'tap']],
                             language='ar_SA', setting=100, system=1.0)
            cls.outs.append(out)
            cls.r[keyboard] = out['steps'][0]['state']
        print('BR-537 keyboard', json.dumps(cls.r))

    def test_the_run_is_what_it_says(self):
        """produced, not guarded: the button found, the run mirrored, the keyboard open before the press"""
        r = self.r[True]
        self.assertEqual((True, True, 'visible', FREE), (r['found'], r['mirrored'], r['state'], round(r['zone'])), r)

    def test_one_tap_one_action_button_still(self):
        r = self.r[True]
        self.assertEqual(([TYPED], 0, True), (r['clicks'], round(r['movedBy']), r['heldAtPress']), r)
        self.assertEqual((False, HEIGHT), (r['kbOpenAfter'], round(r['zoneAfter'])), r)

    def test_without_the_keyboard_as_before(self):
        r = self.r[False]
        self.assertEqual(([TYPED], 0, False), (r['clicks'], round(r['movedBy']), r['heldAtPress']), r)

    def test_no_errors(self):
        for out in self.outs:
            self.assertEqual((out['pythonErrors'], out['messages']), ([], []))


if __name__ == '__main__':
    unittest.main()
