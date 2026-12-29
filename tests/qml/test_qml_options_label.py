"""Platurum (BR-818, review): where the label of an option stands in controls/M3OptionsDialog.qml — what every settings
choice opens (language, base unit, currency). The dialog draws the label itself (M3IconLabel, plain text) in the place of
the Material RadioDelegate's own, so its room beside the radio circle is the dialog's to keep.

Behaviour (offscreen Qt in a subprocess, the scene runner of test_qml_swipe_rows): the REAL dialog in a narrow window with
an option far longer than its row, as it is and mirrored (Arabic, Persian): the drawn label starts at the row's margin,
ends in an ellipsis, and does not cross the circle, which stands at the other side.
Expected values: the margin is the design's (space24), typed here; the sides are the reading direction's.
"""
import unittest

from .test_qml_swipe_rows import run

MARGIN = 24

_SCENE = r'''
ApplicationWindow {
    id: app
    width: 280
    height: 600
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    TestCase { id: tc; when: false; name: 'wait' }
    Component { id: dialogComponent; M3OptionsDialog {} }

    function _label(item) {
        if (item.truncated !== undefined && item.visible && item.text !== '')
            return item
        for (var i = 0; i < item.children.length; i++) {
            var found = _label(item.children[i])
            if (found)
                return found
        }
        return null
    }
    function _span(item, row) {
        var x = item.mapToItem(row, 0, 0).x
        return [Math.round(x + (item.leftPadding || 0)), Math.round(x + item.width - (item.rightPadding || 0))]
    }
    function gesture(json) {
        var g = JSON.parse(json)
        var dlg = dialogComponent.createObject(app, { title: 'Language', currentValue: 'b',
            model: [{ text: 'An option whose words are far longer than the row that has to hold them', value: 'a' },
                    { text: 'Short', value: 'b' }] })
        dlg.contentItem.LayoutMirroring.enabled = g.mirrored
        dlg.contentItem.LayoutMirroring.childrenInherit = true
        dlg.open()
        for (var t = 0; t < 100 && !dlg.opened; t++)
            tc.wait(20)
        tc.wait(100)
        var row = dlg.contentItem.itemAtIndex(0)
        var label = _label(row.contentItem)
        var r = { mirrored: row.mirrored, cut: label.truncated, label: _span(label, row),
                  circle: _span(row.indicator, row), row: Math.round(row.width) }
        dlg.close()
        dlg.destroy()
        return JSON.stringify(r)
    }
}
'''


class TestTheLabelBesideTheCircle(unittest.TestCase):

    def test_a_long_option_keeps_clear_of_the_circle(self):
        for setting, phone in ((100, 1.0), (150, 1.0)):
            plain, mirrored = run(_SCENE, setting, phone, [{'mirrored': False}, {'mirrored': True}])
            with self.subTest(scale=setting, r=plain):
                self.assertEqual((False, True), (plain['mirrored'], plain['cut']))
                self.assertEqual(MARGIN, plain['label'][0])
                self.assertLess(plain['label'][1], plain['circle'][0])
            with self.subTest(scale=setting, r=mirrored):
                self.assertEqual((True, True), (mirrored['mirrored'], mirrored['cut']))
                self.assertEqual(mirrored['row'] - MARGIN, mirrored['label'][1])
                self.assertGreater(mirrored['label'][0], mirrored['circle'][1])


if __name__ == '__main__':
    unittest.main()
