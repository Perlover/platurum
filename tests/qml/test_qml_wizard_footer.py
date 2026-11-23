"""Platurum (BR-126): the bottom bar of the Material 3 wizards («Cancel» and the main button «Next» / «Finish») at the
largest text on a 360 dp phone.

The scene: the real components_m3/wizard/Wizard.qml (the frame of New wallet, Server and Terms of use) as the terms of
use open it — no top bar, so «Cancel» is in the bottom bar on the first page — in a 360 dp window, offscreen Qt with the
Material style and Roboto, through the scene runner of test_qml_amounts_never_cut (a stub Config gives the "Text size"
setting, a stub AppController the phone's font scale); x3 is the brief's 150 % with the phone at 2.0. The labels of the
buttons are the translations of the catalogs written here by hand (Electrum's ru_RU catalog and Platurum's ta_IN one, the
keys Wizard|Cancel, Wizard|Next, Wizard|Finish); the scene puts them on the buttons as the translator would.

Behaviour:
- TestFooterAtLargeText: in en, ru and ta, with «Next» and with «Finish», at x3: the label of the main button is whole
  (not elided, as wide as its text) and inside the window, the button inside the window; «Cancel» likewise; the two do
  not overlap and both are at least 48 high and wide (tappable). Where they do not fit side by side (ru and ta; en with
  «Finish») the main button takes the full width of the bar's column on top and «Cancel» is below it, as wide; where
  they fit (en with «Next») they stay side by side, «Cancel» at the left margin, the main button at the right one.
- TestFooterAtDefaultText: at x1 in every language the bar is as before the change: «Cancel» at the left margin and the
  main button at the right one, in one row.
"""
import json
import unittest

from .test_qml_amounts_never_cut import scene

X3 = (150, 2.0)
X1 = (100, 1.0)
WIDTH = 360
MARGIN = 16  # m3.screenMargin below 600 dp, by hand

# the labels of the buttons, from the catalogs (by hand): Cancel, Next, Finish
LABELS = {
    'en': ('Cancel', 'Next', 'Finish'),
    'ru': ('Отмена', 'Далее', 'Готово'),
    'ta': ('ரத்து', 'அடுத்து', 'முடி'),
}

_SCENE = r'''
import "wizard"
ApplicationWindow {
    id: app
    width: 360
    height: 760
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    function showScreenError() {}
    readonly property var cases: JSON.parse(Daemon.fx.fiatValue(0))

    Wizard {
        id: wizard
        topBarVisible: false
        canCancel: false
        Component.onCompleted: {
            var b = app.footerButtons()
            b.cancel.text = app.cases.labels[0]
            b.next.text = app.cases.labels[1]
            b.finish.text = app.cases.labels[2]
            wizard.pages.lastpage = app.cases.last
            open()
        }
    }

    // the buttons of the bottom bar by their place in it: «Cancel» (a text button), then the two filled ones, «Next»
    // before «Finish»
    function footerButtons() {
        var found = []
        function walk(item) {
            if (item.variant !== undefined && item.text !== undefined && item.contentItem)
                found.push(item)
            for (var i = 0; i < item.children.length; i++)
                walk(item.children[i])
        }
        walk(wizard.footer)
        var cancel = found.filter(function (b) { return b.variant === 'text' })
        var filled = found.filter(function (b) { return b.variant === 'filled' })
        return { cancel: cancel[0], next: filled[0], finish: filled[1], count: found.length }
    }
    function labelOf(button) {
        var kids = button.contentItem.children
        for (var i = 0; i < kids.length; i++)
            if (kids[i].text !== undefined && kids[i].elide !== undefined)
                return kids[i]
        return null
    }
    TextMetrics { id: natural }
    function boxOf(button) {
        var p = button.mapToItem(null, 0, 0)
        var t = labelOf(button)
        var q = t.mapToItem(null, 0, 0)
        natural.font = t.font
        natural.text = t.text
        return { visible: button.visible, text: t.text, x: p.x, y: p.y, w: button.width, h: button.height,
                 labelX: q.x, labelW: t.width, labelNatural: natural.advanceWidth, truncated: t.truncated }
    }
    function measure() {
        var b = footerButtons()
        return JSON.stringify({ textScale: m3.textScale, count: b.count, cancel: boxOf(b.cancel),
                                main: boxOf(app.cases.last ? b.finish : b.next),
                                other: (app.cases.last ? b.next : b.finish).visible })
    }
}
'''


def _footer(lang, last, setting, phone):
    cases = {'labels': list(LABELS[lang]), 'last': last}
    return scene('wizard-footer', _SCENE, setting, phone, '0', 'sat', fiat=json.dumps(cases, ensure_ascii=False))


class TestFooterAtLargeText(unittest.TestCase):

    def _inside(self, box):
        self.assertTrue(box['visible'], box)
        # the label whole: not elided, as wide as its text (within the half pixel of a layout)
        self.assertFalse(box['truncated'], box)
        self.assertGreaterEqual(box['labelW'] + 0.5, box['labelNatural'], box)
        # the label and the button inside the window
        self.assertGreaterEqual(box['labelX'], 0, box)
        self.assertLessEqual(box['labelX'] + box['labelW'], WIDTH, box)
        self.assertGreaterEqual(box['x'], 0, box)
        self.assertLessEqual(box['x'] + box['w'], WIDTH, box)
        # tappable
        self.assertGreaterEqual(min(box['w'], box['h']), 48, box)

    def test_the_main_button_is_whole_and_inside_the_screen(self):
        for lang in LABELS:
            for last in (False, True):
                out = _footer(lang, last, *X3)
                with self.subTest(lang=lang, last=last):
                    self.assertEqual(out['textScale'], 3)
                    self.assertEqual(out['count'], 3, out)  # «Cancel», «Next», «Finish»
                    self.assertFalse(out['other'], out)  # one main button at a time
                    cancel, main = out['cancel'], out['main']
                    self.assertEqual((cancel['text'], main['text']), (LABELS[lang][0], LABELS[lang][2 if last else 1]))
                    self._inside(cancel)
                    self._inside(main)
                    # no overlap: one below the other, or one beside the other
                    apart = (cancel['y'] >= main['y'] + main['h'] or main['y'] >= cancel['y'] + cancel['h']
                             or cancel['x'] + cancel['w'] <= main['x'] or main['x'] + main['w'] <= cancel['x'])
                    self.assertTrue(apart, out)

    def test_stacked_only_where_the_two_do_not_fit(self):
        # ru and ta do not fit side by side at x3 (the defect of BR-126); en «Cancel» + «Next» does; en «Cancel» +
        # «Finish» does not either (the cell prints the widths: the row also holds two spacings of 8)
        for lang, last, stacked in (('en', False, False), ('en', True, True), ('ru', False, True), ('ru', True, True),
                                    ('ta', False, True), ('ta', True, True)):
            out = _footer(lang, last, *X3)
            cancel, main = out['cancel'], out['main']
            print(lang, 'Finish' if last else 'Next', 'x3: cancel', cancel['w'], 'main', main['w'], 'stacked' if
                  stacked else 'side by side')
            with self.subTest(lang=lang, last=last):
                if stacked:
                    # the main button the full width of the column on top, «Cancel» below it, as wide
                    self.assertEqual((main['x'], main['w']), (MARGIN, WIDTH - 2 * MARGIN), out)
                    self.assertEqual((cancel['x'], cancel['w']), (MARGIN, WIDTH - 2 * MARGIN), out)
                    self.assertGreaterEqual(cancel['y'], main['y'] + main['h'], out)
                else:
                    self.assertEqual(cancel['y'], main['y'], out)
                    self.assertEqual(cancel['x'], MARGIN, out)
                    self.assertEqual(main['x'] + main['w'], WIDTH - MARGIN, out)


class TestFooterAtDefaultText(unittest.TestCase):

    def test_one_row_cancel_left_main_right(self):
        for lang in LABELS:
            for last in (False, True):
                out = _footer(lang, last, *X1)
                cancel, main = out['cancel'], out['main']
                with self.subTest(lang=lang, last=last):
                    self.assertEqual(out['textScale'], 1)
                    self.assertEqual(cancel['y'], main['y'], out)
                    self.assertEqual(cancel['x'], MARGIN, out)
                    self.assertEqual(main['x'] + main['w'], WIDTH - MARGIN, out)
                    self.assertFalse(cancel['truncated'] or main['truncated'], out)
                    # each as wide as its label needs, not stretched (a text button pads 12 + 12, a filled one 24 + 24)
                    self.assertLess(main['w'], (WIDTH - 2 * MARGIN) / 2, out)


if __name__ == '__main__':
    unittest.main()
