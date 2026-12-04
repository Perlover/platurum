"""Platurum, BR-413 (track light-412-413): «Create Invoice» with the on-screen keyboard open — the field being typed
into is not hidden at the edge of the content, right above the Onchain / Lightning buttons, with its «⚡» line.

Behaviour: the real ReceiveRequestDialog over the stub wallet and fx of test_amounts_tile (its driver, mode
'receive'), with the real M3KeyboardFollower bound to the keyboard zone and the window's focus as main.qml binds it. The
geometry is the emulator's (Pixel 6 at density 480, a 360 dp wide phone; measured on the test build of f48d72d9f with
Gboard's number pad, `dumpsys window InputMethod`): the window under the status bar 360 x 733, the zone above the open
keyboard 498 high. The dialog opens, an input gets the
focus, the keyboard opens (the zone shrinks), an amount is typed; then the rectangles are read in window coordinates.
- TestKeyboardOpen: at 150 % and at 100 % text, with the fiat field or the bitcoin field focused — the field and its
  «⚡» line lie inside the visible part of the content, and above the buttons; the message field — the field and its
  supporting text.
  A view shorter than the fiat field with its line (a zone of 300) shows the field's top. The focus moving up with the
  keyboard open (fiat, then the message; review of round 0, F2): the message comes back into view.
- TestKeyboardClosed: the same focus without the keyboard (as on the desktop) scrolls nothing, also in a window so
  short that the dialog's content scrolls (450).
Expected values: containment in the visible part of the content and a scroll of 0, written here by hand; never a
position computed by the dialog's own rule.
"""
import unittest

from .test_amounts_tile import _run, _COMMON, _HELPERS

WIDTH, HEIGHT, FREE = 360, 733, 498   # dp: the emulator's window under the status bar, the zone above the keyboard

_ZONE_TODAY = "property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }"
_ZONE = ("property bool kbOpen: false\n"
         "    property Item keyboardFreeZone: Item { parent: app.contentItem; width: parent.width;"
         " height: app.kbOpen ? FREE : parent.height; property string state: app.kbOpen ? 'visible' : 'hidden' }")

_SCENE = r'''
ApplicationWindow {
    id: app
    width: WIDTH
    height: HEIGHT
    visible: true
    color: m3.surface
    readonly property var theInvoiceOrNull: null
''' + _COMMON.replace(_ZONE_TODAY, _ZONE) + _HELPERS + r'''
    M3KeyboardFollower {
        keyboardVisible: app.keyboardFreeZone.state === 'visible'
        zone: app.keyboardFreeZone
        focusItem: app.activeFocusItem
    }
    property var dlg: null
    Component { id: dialogComponent; ReceiveRequestDialog { } }
    // the tap on the input: the focus first, the keyboard then (the zone shrinks)
    Timer {
        id: tapInput
        interval: 60
        onTriggered: {
            var f = fieldOf(dlg.contentItem)
            var input = 'FOCUS' === 'fiat' ? f.fiatfield : 'FOCUS' === 'btc' ? f.btcfield
                : all(dlg.contentItem, function(x) { return x.label === 'Message' }, [])[0].field
            input.forceActiveFocus()
            app.kbOpen = KEYBOARD
        }
    }
    function openReceive() {
        dlg = dialogComponent.createObject(app, { })
        dlg.open()
        tapInput.start()
    }
    function closeDialog() { app.kbOpen = false; dlg.close(); dlg = null }
    function setAmount(t) { fieldOf(dlg.contentItem).text = t }
    function rect(item) {
        var p = item.mapToItem(null, 0, 0)
        return [p.x, p.y, item.width, item.height]
    }
    function state() {
        var f = fieldOf(dlg.contentItem)
        var flick = dlg.contentItem
        var msg = all(dlg.contentItem, function(x) { return x.label === 'Message' }, [])[0]
        return JSON.stringify({ view: rect(flick), contentY: flick.contentY, footer: rect(dlg.footer),
                                zone: rect(app.keyboardFreeZone),
                                fiat: rect(f.fiatfield), fiatLine: rect(find(flick, 'amountLimitReceiveFiat')),
                                btc: rect(f.btcfield), btcLine: rect(find(flick, 'amountLimitReceive')),
                                message: rect(msg.field), messageBlock: rect(msg),
                                focus: [f.fiatfield.activeFocus, f.btcfield.activeFocus, msg.field.activeFocus] })
    }
    function pointOf(name) { return pointIn(dlg.contentItem, name) }
}
'''

WALLETS = {'ln': [0, 350_000, True]}

# a second tap, on the message, 300 ms after the first input got the focus (the review's cell, F2)
_SECOND = '''
    Timer { id: second; interval: 300
        onTriggered: all(dlg.contentItem, function(x) { return x.label === 'Message' }, [])[0]
            .field.forceActiveFocus() }
    function openReceive() {'''


def measure(focus, keyboard=True, setting=150, height=HEIGHT, free=FREE):
    scene = (_SCENE.replace('WIDTH', str(WIDTH)).replace('HEIGHT', str(height)).replace('FOCUS', focus)
             .replace('KEYBOARD', 'true' if keyboard else 'false').replace('FREE', str(free)))
    out = _run('receive', scene, setting=setting, wallets=WALLETS, fx=(True, True),
               jobs=[dict(wallet='ln', fx=(True, True), amounts=['100000'])])
    assert out['pythonErrors'] == [], out['pythonErrors']
    return out['jobs'][0]['100000']


def seen(r, *names):
    """for each named rectangle: (its top inside the visible part of the content, its bottom inside it, its bottom
    above the buttons); 0.5 dp for the rounding of the positions"""
    view_top, view_bottom = r['view'][1], r['view'][1] + r['view'][3]
    footer_top = r['footer'][1]
    got = []
    for name in names:
        top, bottom = r[name][1], r[name][1] + r[name][3]
        got.append((top >= view_top - 0.5, bottom <= view_bottom + 0.5, bottom <= footer_top + 0.5))
    return got


class TestKeyboardOpen(unittest.TestCase):

    def test_the_fiat_field_and_its_line_at_150(self):
        r = measure('fiat')
        self.assertEqual([True, False, False], r['focus'])
        self.assertEqual([(True, True, True), (True, True, True)], seen(r, 'fiat', 'fiatLine'))

    def test_the_bitcoin_field_and_its_line_at_150(self):
        r = measure('btc')
        self.assertEqual([False, True, False], r['focus'])
        self.assertEqual([(True, True, True), (True, True, True)], seen(r, 'btc', 'btcLine'))

    def test_the_fiat_field_and_its_line_at_100(self):
        r = measure('fiat', setting=100)
        self.assertEqual([(True, True, True), (True, True, True)], seen(r, 'fiat', 'fiatLine'))

    def test_a_block_taller_than_the_view_is_shown_from_the_field(self):
        # a zone of 300 (a short phone, a tall keyboard): at 150 % the view is shorter than the fiat field with its line
        r = measure('fiat', free=300)
        view, field, line = r['view'][3], r['fiat'], r['fiatLine']
        self.assertEqual((True, True), (line[1] + line[3] - field[1] > view, seen(r, 'fiat')[0][0]))

    def test_the_message_and_its_supporting_text_at_150(self):
        r = measure('message')
        self.assertEqual([False, False, True], r['focus'])
        self.assertEqual([(True, True, True), (True, True, True)], seen(r, 'message', 'messageBlock'))


    def test_the_focus_moving_up_to_the_message_at_150(self):
        scene = (_SCENE.replace('    function openReceive() {', _SECOND, 1)
                 .replace('app.kbOpen = KEYBOARD', 'app.kbOpen = KEYBOARD; second.start()')
                 .replace('WIDTH', str(WIDTH)).replace('HEIGHT', str(HEIGHT)).replace('FOCUS', 'fiat')
                 .replace('KEYBOARD', 'true').replace('FREE', str(FREE)))
        out = _run('receive', scene, setting=150, wallets=WALLETS, fx=(True, True),
                   jobs=[dict(wallet='ln', fx=(True, True), amounts=['100000', '100001'])])
        self.assertEqual([], out['pythonErrors'])
        r = out['jobs'][0]['100001']   # two amounts: the state is read after the second scroll
        self.assertEqual([False, False, True], r['focus'])
        self.assertEqual([(True, True, True)], seen(r, 'message'))


class TestKeyboardClosed(unittest.TestCase):

    def test_nothing_scrolls(self):
        got = [measure(focus, keyboard=False)['contentY'] for focus in ('fiat', 'btc')]
        self.assertEqual([0, 0], got)

    def test_nothing_scrolls_in_a_dialog_that_scrolls(self):
        # a window of 450 at 150 %: the content is taller than the dialog, the fiat field's line lies below the view
        r = measure('fiat', keyboard=False, height=450)
        line_bottom = r['fiatLine'][1] + r['fiatLine'][3]
        self.assertEqual((0, True), (r['contentY'], line_bottom > r['view'][1] + r['view'][3]))


if __name__ == '__main__':
    unittest.main()
