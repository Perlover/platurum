"""Platurum, track light-batch (BR-60): a list row's headline limited to several lines ends with "…" when it does not fit.

Behaviour (the real controls/M3ListItem.qml and M3SwitchRow in a 360 dp window, offscreen Qt in a subprocess, the
Material style and Roboto as on the phone — the scene driver of test_qml_text_scale.run_scene): rows of Settings in
their column (328 wide, as the M3ListGroup of Settings on a 360 dp phone), at the phone's font 1.3 (the Settings case of
the board item) and at 1.0 (long Russian and German titles).

- a headline that does not fit its lines is shown as a beginning of the headline followed by "…", drawn whole (Qt cuts
  nothing more: `truncated` is false) in its lines; the beginning is the longest one that fits, found in the scene by a
  SECOND implementation (a linear scan with a separate Text of the same font and width, not the control's own search);
- a headline that fits is shown exactly as written (the literal of the scene), in the lines it needs, and the row keeps
  the height it had before the cure (at 1.0 a two-line row is 64 high, a one-line row 56: literals of the design —
  max(56, 2 lines of 24 + 2 * 8));
- a one-line headline (headlineMaxLines 1) keeps Qt's own elide: its text is the headline as written.
- a headline that changes AFTER the row was created and fitted (the chosen node's alias after «Another node», an
  invoice turning Expired, a history label edited) is shown new: a one-line row, a shortened headline replaced by one
  that fits, a fitting one replaced by one that is shortened again (the beginning from the second implementation).

Cause (measured on the base, see the track's report): Qt drops the "…" of a wrapped text cut by maximumLineCount when
the font has a letter spacing (the tracking of the Material 3 type scale); the control now shortens such a headline itself.
"""
import json
import unittest

from .test_qml_text_scale import run_scene

ELLIPSIS = '…'

_ROWS = [
    ('en', 'Add thousands separators to bitcoin amounts', 2),
    ('en2', 'Increase brightness when displaying QR codes', 2),
    ('ru', 'Добавлять разделители разрядов к суммам в биткоинах', 2),
    ('de', 'Tausendertrennzeichen zu Bitcoin-Beträgen hinzufügen', 2),
    ('short', 'Short', 2),
    ('three', 'Restore an existing wallet from its seed words and a passphrase you chose', 3),
    ('one', 'Fiat Currency with a very long one-line headline here', 1),
]

_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 900
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    property var rows: %ROWS%

    Column {
        id: column
        x: 16
        width: 328
        Repeater {
            id: rep
            model: app.rows
            M3SwitchRow {
                width: column.width
                headline: modelData[1]
                headlineMaxLines: modelData[2]
                checked: true
            }
        }
    }

    // the second implementation: the longest beginning (by code points, trailing spaces dropped) whose text with "…"
    // fits `lines` lines of a Text with the headline's font and width; a plain linear scan
    Text { id: probe; visible: false; wrapMode: Text.Wrap; textFormat: Text.PlainText }
    function expected(headline, font, width, lines) {
        probe.font = font
        probe.width = width
        probe.text = headline
        if (probe.lineCount <= lines)
            return headline
        var chars = Array.from(headline)
        var best = ''
        for (var n = 0; n < chars.length; n++) {
            var t = chars.slice(0, n).join('').replace(/\s+$/, '') + '…'
            probe.text = t
            if (probe.lineCount <= lines)
                best = t
        }
        return best
    }

    function measure() {
        var out = {}
        for (var i = 0; i < rep.count; i++) {
            var row = rep.itemAt(i)
            var h = row.contentItem.children[1].children[0]
            out[app.rows[i][0]] = { text: h.text, truncated: h.truncated, lineCount: h.lineCount,
                                    rowHeight: row.height,
                                    expected: app.rows[i][2] > 1
                                        ? expected(app.rows[i][1], h.font, h.width, app.rows[i][2]) : null }
        }
        return JSON.stringify(out)
    }
}
'''


def _scene(phone):
    return run_scene(100, phone, qml=_SCENE.replace('%ROWS%', json.dumps(_ROWS, ensure_ascii=False)))


class TestListItemHeadlineElide(unittest.TestCase):

    def test_at_phone_font_1_3_the_long_titles_end_with_an_ellipsis(self):
        out = _scene(1.3)
        for key in ('en', 'ru', 'de', 'en2'):
            with self.subTest(row=key):
                row = out[key]
                headline = dict((k, t) for k, t, _n in _ROWS)[key]
                self.assertTrue(row['text'].endswith(ELLIPSIS), row)
                self.assertTrue(headline.startswith(row['text'][:-1]), row)
                self.assertEqual(row['text'], row['expected'])
                self.assertEqual(row['truncated'], False)
                self.assertEqual(row['lineCount'], 2)
        # the English Settings title of the board item: the beginning shown is "Add thousands separators to bitco"
        # (the second implementation's result, recorded from this scene; not "…separators to" without "…")
        self.assertEqual(out['en']['text'], 'Add thousands separators to bitco' + ELLIPSIS)

    def test_a_title_that_fits_is_shown_as_written(self):
        out = _scene(1.0)
        self.assertEqual(out['en']['text'], 'Add thousands separators to bitcoin amounts')
        self.assertEqual(out['en']['lineCount'], 2)
        self.assertEqual(out['en']['rowHeight'], 64)
        self.assertEqual(out['short']['text'], 'Short')
        self.assertEqual(out['short']['rowHeight'], 56)
        self.assertEqual(out['three']['text'],
                         'Restore an existing wallet from its seed words and a passphrase you chose')
        self.assertEqual(out['one']['text'], 'Fiat Currency with a very long one-line headline here')
        self.assertEqual(out['one']['rowHeight'], 56)

    def test_long_russian_and_german_titles_at_100(self):
        out = _scene(1.0)
        for key in ('ru', 'de'):
            with self.subTest(row=key):
                row = out[key]
                self.assertTrue(row['text'].endswith(ELLIPSIS), row)
                self.assertEqual(row['text'], row['expected'])
                self.assertEqual(row['truncated'], False)
                self.assertEqual(row['lineCount'], 2)



# the rows are created and fitted first; the headlines change later (a timer of the scene, well before the measure)
_CHANGE_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 600
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    property string h1: 'Alpha node'
    property string h2: 'Tausendertrennzeichen zu Bitcoin-Beträgen hinzufügen und noch viel mehr Text hier'
    property string h3: 'Short'
    property var before: null

    Column {
        id: column
        x: 16
        width: 328
        M3ListItem { id: one; width: column.width; headline: app.h1 }
        M3ListItem { id: two; width: column.width; headline: app.h2; headlineMaxLines: 2 }
        M3ListItem { id: three; width: column.width; headline: app.h3; headlineMaxLines: 2 }
    }

    function _shown(row) { return row.contentItem.children[1].children[0] }

    Timer {
        interval: 100
        running: true
        onTriggered: {
            app.before = [app._shown(one).text, app._shown(two).text, app._shown(three).text]
            app.h1 = 'Beta node'
            app.h2 = 'Kurz'
            app.h3 = 'Добавлять разделители разрядов к суммам в биткоинах на всех экранах кошелька'
        }
    }

    // the second implementation (as in the scene above): the longest beginning whose text with "…" fits the lines
    Text { id: probe; visible: false; wrapMode: Text.Wrap; textFormat: Text.PlainText }
    function expected(headline, font, width, lines) {
        probe.font = font
        probe.width = width
        probe.text = headline
        if (probe.lineCount <= lines)
            return headline
        var chars = Array.from(headline)
        var best = ''
        for (var n = 0; n < chars.length; n++) {
            var t = chars.slice(0, n).join('').replace(/\s+$/, '') + '…'
            probe.text = t
            if (probe.lineCount <= lines)
                best = t
        }
        return best
    }

    function measure() {
        var h3 = app._shown(three)
        return JSON.stringify({ before: app.before, one: app._shown(one).text, two: app._shown(two).text,
                                three: h3.text, threeTruncated: h3.truncated, threeLines: h3.lineCount,
                                threeExpected: expected(app.h3, h3.font, h3.width, 2) })
    }
}
"""


class TestListItemHeadlineChangedLater(unittest.TestCase):

    def test_a_headline_changed_after_creation_is_shown_new(self):
        out = run_scene(100, 1.0, qml=_CHANGE_SCENE)
        # the scene's first h2 and its later h3
        german = 'Tausendertrennzeichen zu Bitcoin-Beträgen hinzufügen und noch viel mehr Text hier'
        russian = 'Добавлять разделители разрядов к суммам в биткоинах на всех экранах кошелька'
        # the state before the change: created and fitted (the German title shortened, the others as written)
        self.assertEqual(out['before'][0], 'Alpha node')
        self.assertTrue(out['before'][1].endswith(ELLIPSIS), out)
        self.assertTrue(german.startswith(out['before'][1][:-1]), out)
        self.assertEqual(out['before'][2], 'Short')
        # after the change
        self.assertEqual(out['one'], 'Beta node')
        self.assertEqual(out['two'], 'Kurz')
        self.assertTrue(out['three'].endswith(ELLIPSIS), out)
        self.assertTrue(russian.startswith(out['three'][:-1]), out)
        self.assertEqual(out['three'], out['threeExpected'])
        self.assertEqual(out['threeTruncated'], False)
        self.assertEqual(out['threeLines'], 2)


if __name__ == '__main__':
    unittest.main()
