"""Platurum, track text-size (BR-55) fix round 1, the connection after the track translations: the "You can send" /
"You can receive" rows of the Channels tab at a large text size — the amounts never cut, the titles wrapped between
their words.

linter: this cell reads ChannelsTab.qml as TEXT to cut out its inline component ChannelsAmountRow; the measurement runs
that real component (offscreen Qt, the app's Material style and fonts, the stubs and the check of
test_qml_amounts_never_cut.py) as the tab places it on a 360 dp phone: in the real M3ListGroup (it clips its rows) in
the tab's summary column (x 16, 360 - 2 x 16 = 328 wide; the rows have 16 px margins of their own, so a row is
328 - 2 x 16 = 296 wide, from x 32 to x 328).
- TestChannelsAmountRows: a long amount ('100000000.123' sat, '1.50000000' BTC) with its fiat value, at an effective
  x2, x2.6 and x4: the amount, its unit and its fiat value whole — not elided, inside the window and the group, not
  wider than their items (the fiat value as one text, or as the value and its currency code below it when one line
  does not fit: fix round 2). Before the cure the amount's Loader kept the amount's one-line width in a RowLayout and
  pushed it past the screen (x2.6: the unit cut at the right edge).
- TestChannelsRowTitles: the titles, English and Russian (the fork's ru catalog: 'Можно отправить', 'Можно получить'),
  beside a short amount ('0' sat, as on a wallet without channels) at 100 % and at x2, x2.6, x4: inside their row, and a
  title on more than one line breaks inside a word only when that word alone is wider than the row. The state is
  produced: at x2.6 the Russian titles are laid out on exactly two lines, broken at their space. Before the
  connection's title rule a title kept the rest of the row beside the amount and broke in the middle of a word (the
  emulator, x2.6: 'Можно отправит' / 'ь').
- TestChannelsRowsAt100 (fix round 3: reviewer A's closing cell for mutation C1): at 100 % the rows draw exactly as the
  row before the track (kept in this file as the reference, a RowLayout of the title and the amount).
"""
from .test_qml_amounts_never_cut import AMOUNTS, FIAT, SCALES, _MEASURE, _WholeTexts, _component, _fiat_shown, scene
import unittest

TITLES = (('send', 'You can send'), ('receive', 'You can receive'),
          ('sendRu', 'Можно отправить'), ('receiveRu', 'Можно получить'))


def _scene(rows):
    return r'''
ApplicationWindow {
    id: app
    width: 360
    height: 3000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    readonly property var amt: ({ satsInt: 150000000, msatsInt: 0, isEmpty: false, isMax: false })
''' + _component('ChannelsTab.qml', 'ChannelsAmountRow') + r'''
    // the tab's summary column on a 360 dp phone (listview._columnWidth: 360 - 2 x 16) and its group of rows
    ColumnLayout {
        x: 16
        width: 328
        M3ListGroup {
            Layout.fillWidth: true
''' + '\n'.join("            ChannelsAmountRow { id: %s; title: '%s'; amount: app.amt }" % row for row in rows) + r'''
        }
    }
''' + _MEASURE + r'''
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, controls: { ''' + ', '.join(
        '%s: boxes(%s)' % (name, name) for name, _title in rows) + r''' } })
    }
}
'''


class TestChannelsAmountRows(_WholeTexts):
    """linter: reads ChannelsTab.qml as text to build its scene."""

    def test_the_amounts_of_the_channels_tab_are_whole(self):
        """linter"""
        qml = _scene((('canSend', 'You can send'), ('canReceive', 'You can receive')))
        for amount, unit in AMOUNTS:
            for setting, phone in SCALES:
                controls = scene('channels', qml, setting, phone, amount, unit)['controls']
                for name in ('canSend', 'canReceive'):
                    with self.subTest(amount=amount, setting=setting, phone=phone, row=name):
                        # the fiat value: one text while it fits its place, else the value and the code below it
                        # (fix round 2, R-1)
                        self.assert_whole((name, setting, phone), controls[name],
                                          [amount, unit] + _fiat_shown(controls[name], FIAT, 'EUR'))


class TestChannelsRowTitles(unittest.TestCase):
    """linter: reads ChannelsTab.qml as text to build its scene."""

    def test_a_title_breaks_only_between_its_words(self):
        """linter"""
        qml = _scene(TITLES)
        # bodyLarge: 16 px at 100 %, 42 px at x2.6 (Roboto). 'Можно отправить' is about 8.5 em: about 358 px at x2.6,
        # more than the row (296): two lines, broken at the space ('отправить' about 4.9 em, 205 px, fits the row);
        # 'Можно получить' about 8.1 em: 340 px > 296, 'получить' about 4.3 em, 181 px
        exact = {(200, 1.3): {'sendRu': ['Можно ', 'отправить'], 'receiveRu': ['Можно ', 'получить']}}
        for setting, phone in ((100, 1.0),) + SCALES:
            controls = scene('channels-titles', qml, setting, phone, '0', 'sat', fiat='')['controls']
            for name, title in TITLES:
                with self.subTest(setting=setting, phone=phone, title=title):
                    shown = [b for b in controls[name] if b['text'] == title]
                    self.assertEqual(len(shown), 1, controls[name])
                    b = shown[0]
                    self.assertFalse(b['truncated'], b)
                    self.assertGreaterEqual(b['x'], 32 - 0.5, b)
                    self.assertLessEqual(b['x'] + b['w'], 328 + 0.5, b)
                    # every break inside a word: that word alone is wider than the row (no break could keep it whole)
                    for c in b['cuts']:
                        self.assertGreater(c['width'], 296 + 0.5, (b['split'], c))
                    if name in exact.get((setting, phone), {}):
                        self.assertEqual(b['split'], exact[(setting, phone)][name], b)



# ChannelsAmountRow before the track (ChannelsTab.qml of b7a433f1f, lines 279-307, renamed): the reference of
# TestChannelsRowsAt100 (a second implementation of the row at 100 %)
_ROW_BEFORE = r"""
    component ChannelsAmountRowBefore: RowLayout {
        id: amountRow
        property string title
        property var amount

        Layout.fillWidth: true
        Layout.leftMargin: m3.space16
        Layout.rightMargin: m3.space16
        Layout.topMargin: m3.space12
        Layout.bottomMargin: m3.space12
        spacing: m3.space16

        M3Text {
            Layout.fillWidth: true
            role: 'bodyLarge'
            wrapMode: Text.Wrap
            text: amountRow.title
        }
        Loader {
            Layout.alignment: Qt.AlignRight
            active: amountRow.amount !== null && amountRow.amount !== undefined
            sourceComponent: M3Amount {
                amount: amountRow.amount
                role: 'titleMedium'
                unitRole: 'bodyMedium'
                fiatRole: 'bodySmall'
            }
        }
    }
"""


def _scene_at_100():
    rows = (('send', 'You can send'), ('receive', 'You can receive'), ('sendRu', 'Можно отправить'),
            ('receiveRu', 'Можно получить'))
    def group(prefix, component):
        return r"""
        M3ListGroup {
            Layout.fillWidth: true
""" + '\n'.join("            %s { id: %s%s; title: '%s'; amount: app.amt }" % (component, prefix, name, title)
                for name, title in rows) + r"""
        }
"""
    measures = ', '.join("%s%s: rel(%s%s)" % (p, n, p, n) for p in ('now', 'before') for n, _t in rows)
    return r"""
ApplicationWindow {
    id: app
    width: 360
    height: 3000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    readonly property var amt: ({ satsInt: 150000000, msatsInt: 0, isEmpty: false, isMax: false })
""" + _component('ChannelsTab.qml', 'ChannelsAmountRow') + _ROW_BEFORE + r"""
    ColumnLayout {
        x: 16
        width: 328
        spacing: 16
""" + group('now', 'ChannelsAmountRow') + group('before', 'ChannelsAmountRowBefore') + r"""
    }
""" + _MEASURE + r"""
    function rel(row) {
        var p = row.mapToItem(app.contentItem, 0, 0)
        var b = boxes(row)
        for (var i = 0; i < b.length; i++)
            b[i].y -= p.y
        return { x: p.x, w: row.width, h: row.height, texts: b }
    }
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, rows: { """ + measures + r""" } })
    }
}
"""


class TestChannelsRowsAt100(unittest.TestCase):
    """linter (reviewer A's closing cell for mutation C1, round 2, moved here): at 100 % (the phone at 1.0 and at 0.85)
    the Channels amount rows — ChannelsAmountRow cut out of ChannelsTab.qml as text — are drawn exactly as the row
    before the track (the RowLayout above, in the same scene): every text at the same x, y, width, height, font size and
    line count, the row as high (brief acceptance 1: at 1.0 the app looks exactly as before); English and Russian titles,
    a short and a long amount with fiat. The rule «the amount goes below its title» is for a text size above 100 % only:
    without its condition the Russian title beside the long amount sends the amount below at 100 %."""

    def test_the_rows_are_drawn_as_before(self):
        """linter"""
        qml = _scene_at_100()
        keys = ('text', 'x', 'y', 'w', 'h', 'pixelSize', 'lines', 'truncated')
        for amount, unit in (('150000', 'sat'), ('100000000.123', 'sat')):
            for phone in (1.0, 0.85):
                rows = scene('channels-at-100', qml, 100, phone, amount, unit)['rows']
                for name, _title in (('send', 0), ('receive', 0), ('sendRu', 0), ('receiveRu', 0)):
                    with self.subTest(amount=amount, phone=phone, row=name):
                        now, before = rows['now' + name], rows['before' + name]
                        self.assertEqual([{k: b[k] for k in keys} for b in now['texts']],
                                         [{k: b[k] for k in keys} for b in before['texts']])
                        self.assertEqual((now['x'], now['w'], now['h']), (before['x'], before['w'], before['h']))
                        self.assertEqual(len(now['texts']), 4, now)   # title, amount, unit, fiat


if __name__ == '__main__':
    unittest.main()
