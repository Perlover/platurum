"""Platurum (BR-556): the scrubber of a long history — a handle at the end edge of the History tab's list (and the
address history's: the same controls/M3HistoryList) that a finger drags to travel the list at once, a bubble beside it
naming the month and year reached, the same label as the sticky month header (BR-555).

The scene (history_list_scene) runs the REAL controls/M3HistoryList, M3HistoryDelegate and M3HistoryScrubber over a
stand-in model whose rows carry the core model's roles. The long history is that of the brief's falsifier: 2000 rows
over two years — rows 0..9 of today, then the months from «Декабрь 2026» back to «Январь 2025», 83 rows each for the
first 22 months and 82 for the last two (written out by _rows below, the stand-in's data); every fifth row has a long
date, so its second line wraps and the rows' heights differ. Real pointer events (QtTest's TestCase: mouse, and touch
for the taps).

Where the expected values come from (outside the code under test): the month of a row is the stand-in's literal for that
row (row 960 lies in the twelfth month, «Январь 2026», rows 923..1005, counted by hand from the layout above); the place
of the handle and of its touch area are the brief's (the end edge: the right, the left in Arabic and Persian); the
geometry of the touch area is the one the head of M3HistoryScrubber promises (32 dp wide, the handle's 48 dp + 16 dp
high), the screen of the scene is 360 × 640; «longer than about four screens» is the brief's.

Behaviour:
- TestDragTravels: a swipe shows the scrubber; the handle held and dragged to the place of row 960: at every move the
  list has moved (the view's top changes with the finger, before the release), the bubble is shown and names the month
  of the row now at the top; at the release the bubble said «Январь 2026», the sticky header says «Январь 2026», the top
  row is one of January's; the release hides the bubble, opens no row. To the end of the track: the list at its end;
  back to the top: «Сегодня» (the translator's 'Today'), the list at its beginning.
  Right after each move (no wait), every row in view shows its own label and state (the stand-in's literals for that
  row), not those of the row it was handed on from.
- TestShowsAndHides: a long list (2000 rows) shows the scrubber when swiped and hides it about 2 s after; hidden, its
  touch area takes no press; a short list (30 rows, fewer than four screens) shows nothing after a swipe and keeps the
  list's scroll indicator.
- TestFingerScroll: a list of MEDIUM length (a few months, longer than four screens) put at a row by the program, then
  scrolled by a finger: a swipe that keeps that row at the top shows the handle and asks to keep exactly one area, the
  handle's (its place set before it shows); a longer swipe moves the list several rows on — at rest the handle stands
  for the row at the top (row / (count - 1)) and the last area asked for is where the handle now is; the list shows no
  scroll indicator (the handle is its marker).
- TestHeldWhileItStopsBeingLong: the handle held while the list stops being long (the scrubber's minScreens raised
  under the finger): the handle stays shown under the finger; the release hides it about 2 s after.
- TestRowsStillOpen: with the handle shown, a tap on the amount of the row beside the handle and in that row's empty
  end padding outside the handle's area opens that row (its key); a tap on the handle opens nothing.
- TestEdgeGesture: while shown, the list asks AppController to keep the handle's touch area from the edge gestures
  (x 328, 32 wide, 64 high on 360 dp), and asks to keep nothing once hidden. BR-561: the area is asked for in the
  window's coordinates (the scene's). The list stands 56 px below the window's top (the scene's option, the cell's own
  input) and the scene's window away from the screen's origin, so that the list's, the window's and the screen's
  coordinates all differ: the area is the touch area's place in the list plus 56, neither its place in the list nor on
  the screen. On the device the window's shift on the screen is the content view's place, which the Java side handles
  (GestureExclusion sets the areas on android.R.id.content): only the emulator scenario S90 checks that, and it is not
  part of the suite (BR-573); here the Java is held by a linter alone (TestGestureExclusionJava).
- TestMirroredDarkLarge: Arabic (the mirrored app): the handle and its touch area at the left edge, the bubble to the
  handle's right; the dark theme: the bubble light, its text dark; the text ×3: the bubble stays on the screen, its text
  whole (wrapped, not cut).
- TestSmooth: 2000 rows, the handle dragged from the top to the end in 60 moves, 16 ms apart: the time each move took
  (the list's jump included) and the window's frames are printed as warnings (the measure of the brief's item 5; a
  duration is not asserted); the cell asserts that each move moved the list and that the drag made fewer row objects
  than moves (the rows are handed on while the handle is dragged, not made anew at each move).
- TestExclusionSlot: QEAppController.setGestureExclusion on a stand-in: the areas in physical px (× the screen's ratio:
  that of the window in focus, else the primary screen's) to the Java class, all owners together, a removal sends the
  rest, off Android nothing goes to Java.
- TestGestureExclusionJava (linter): the Java class posts to the UI thread and does nothing below API 29; it sets the
  areas on the content view as given, nothing of the screen subtracted (BR-561).
"""
import os
import re
import statistics
import unittest
import warnings
from types import SimpleNamespace
from unittest import mock

from .history_list_scene import run, ROOT

TR = {('History', 'Today'): 'Сегодня'}
MONTHS = ('Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь', 'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь',
          'Декабрь')
SHORT = ('янв', 'февр', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сент', 'окт', 'нояб', 'дек')


def _rows(n_months=24, per_month=83, today=10, notes=True):
    """today's rows, then the months from December 2026 back: per_month rows each, the last two one fewer (2000 in all
    with the defaults); every fifth row's date long enough to wrap"""
    rows = [('Today %d' % i, 100_000 + i, '1%d:00' % (i % 10), 'today') for i in range(today)]
    for k in range(n_months):
        month, year = (11 - k) % 12, (2026 if k < 12 else 2025)
        count = per_month if k < n_months - 2 else per_month - 1
        for j in range(count):
            i = len(rows)
            date = '%d %s %d, 14:44' % (28 - j % 28, SHORT[month], year)
            if notes and i % 5 == 0:
                date += ' · a long note of the row that does not fit its line'
            rows.append(('Row %d' % i, 200_000 + i, date, '%s %d' % (MONTHS[month], year)))
    return rows


LONG = _rows()
assert len(LONG) == 2000
JANUARY_2026 = range(923, 1006)  # the rows of «Январь 2026», by hand: 10 + 11 × 83 = 923 .. 923 + 83 - 1


def _fraction(row, count=2000):
    return row / (count - 1)


def _plain(text):  # a row's text as read: no markup, no-break spaces as spaces
    return re.sub(r'<[^>]+>', '', text).replace('&nbsp;', ' ').replace('\u00a0', ' ')


def _key(row):  # what a row asks the window to open (M3HistoryDelegate.onClicked: the page's properties)
    return {'txid': 'k%d' % row}


class TestDragTravels(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        out = run(LONG, [{'scrub': {'to': _fraction(960), 'moves': 20, 'labels': True}},
                         # past the track's end, as TestSmooth: QtTest rounds the touch points to whole pixels, and
                         # exactly 1.0 could land a fraction of a pixel short of the last row
                         {'scrub': {'to': 1.05, 'moves': 10}},
                         {'scrub': {'to': 0.0, 'moves': 10}}], tr=TR)
        cls.mid, cls.end, cls.top = out['steps']

    def test_the_bubble_names_the_month_reached_and_the_header_agrees(self):
        s = self.mid['scrub']
        self.assertTrue(s['shownBefore'])
        self.assertEqual(s['beforeRelease']['bubble'], 'Январь 2026')
        self.assertEqual(self.mid['sticky']['text'], 'Январь 2026')
        self.assertIn(s['beforeRelease']['row'], JANUARY_2026)

    def test_the_top_row_is_the_row_reached(self):
        s = self.mid['scrub']
        # the first row drawn whole under the sticky header is the row the drag put there
        below = [r for r in self.mid['rows'] if r['y'] >= self.mid['sticky']['height'] - 0.5]
        self.assertEqual(below[0]['index'], s['beforeRelease']['row'])
        self.assertIn(below[0]['index'], JANUARY_2026)

    def test_every_row_in_view_shows_its_own_label_and_amount(self):
        # while the handle is dragged the list hands the rows that leave the view to the rows that come (reuseItems):
        # each row drawn after the drag shows its own label and amount (the stand-in's literals for that row)
        drawn = [r for r in self.mid['rows'] if r['y'] + r['height'] > 0 and r['y'] < 640]
        self.assertGreaterEqual(len(drawn), 6)
        for r in drawn:
            texts = [_plain(t['text']) for t in r['texts']]
            label, sats = LONG[r['index']][0], LONG[r['index']][1]
            self.assertIn(label, texts, r['index'])
            self.assertIn('+' + '{:,}'.format(sats).replace(',', ' '), texts, r['index'])

    def test_each_row_shows_its_own_label_and_state_right_after_each_move(self):
        # read right after each move, with no wait: a row handed on to another row (reuseItems) shows the new row's
        # label at once, and its state («On-chain · date», for the rows whose date fits its line) — the stand-in's
        # literals for that row, not the texts of the row it served before
        moves = self.mid['scrub']['labels']
        self.assertEqual(len(moves), 20)
        wrong = []
        for k, rows in enumerate(moves):
            for r in rows:
                texts = [_plain(t) for t in r['texts']]
                label, date = LONG[r['index']][0], LONG[r['index']][2]
                if label not in texts or (r['index'] % 5 and 'On-chain \u00b7 ' + date not in texts):
                    wrong.append((k, r['index'], texts))
        self.assertEqual(wrong, [])
        self.assertGreaterEqual(min(len(rows) for rows in moves), 6)

    def test_the_list_moves_with_every_move_before_the_release(self):
        during = self.mid['scrub']['during']
        ys = [d['contentY'] for d in during]
        self.assertEqual(len(ys), 20)
        self.assertEqual([b > a for a, b in zip(ys, ys[1:])], [True] * 19)
        self.assertEqual([d['bubbleVisible'] for d in during], [True] * 20)

    def test_the_bubble_always_names_the_section_at_the_top(self):
        for d in self.mid['scrub']['during']:
            self.assertEqual(d['bubble'], 'Сегодня' if d['currentSection'] == 'today' else d['currentSection'])
            self.assertEqual(d['bubble'], LONG[d['row']][3] if LONG[d['row']][3] != 'today' else 'Сегодня')

    def test_the_release_hides_the_bubble_and_opens_nothing(self):
        a = self.mid['scrub']['afterRelease']
        self.assertEqual((a['dragging'], a['bubbleVisible'], a['pushed']), (False, False, []))
        self.assertEqual(a['contentY'], self.mid['scrub']['beforeRelease']['contentY'])

    def test_the_end_and_the_top(self):
        self.assertEqual(self.end['scrub']['beforeRelease']['row'], 1999)
        last = max(r['index'] for r in self.end['rows'])
        self.assertEqual(last, 1999)
        self.assertEqual(self.end['sticky']['text'], self.end['scrub']['beforeRelease']['bubble'])
        self.assertEqual(self.end['sticky']['text'], 'Январь 2025')
        self.assertEqual(self.top['scrub']['beforeRelease']['bubble'], 'Сегодня')
        # back at the top: row 0 drawn first, below its own header «Сегодня» in the flow (nothing above it hidden)
        self.assertEqual((self.top['topRow'], self.top['scrubber']['fraction']), (0, 0))
        head = [h for h in self.top['heads'] if h['section'] == 'today'][0]
        self.assertEqual(head['text'], 'Сегодня')
        self.assertGreaterEqual(head['y'], 0)
        self.assertEqual(self.top['rows'][0]['y'], head['y'] + head['height'])
        self.assertEqual(self.end['scrubber']['atYEnd'], True)


class TestShowsAndHides(unittest.TestCase):

    def test_long_list_shows_then_hides(self):
        out = run(LONG, [{'scrub': {'to': _fraction(500), 'moves': 5}},
                         {'wait': 2600},
                         {'gesture': {'kind': 'touch', 'on': 'handleRow', 'x': 336}}], tr=TR)
        shown, hidden, tapped = out['steps']
        self.assertEqual((shown['scrubber']['long'], shown['scrubber']['shown'], shown['scrubber']['touchEnabled']),
                         (True, True, True))
        self.assertEqual((hidden['scrubber']['shown'], hidden['scrubber']['touchEnabled'],
                          hidden['scrubber']['handleOpacity']), (False, False, 0))
        # hidden, a tap where the handle was (x 336: in its touch area and in the row's end padding) opens the row there
        self.assertEqual(tapped['gesture']['scrubberShown'], False)
        self.assertEqual(tapped['gesture']['pushed'], [_key(tapped['gesture']['at']['row'])])

    def test_short_list_shows_nothing(self):
        out = run(_rows(n_months=1, per_month=23, today=8, notes=False), [{'scrub': {'to': 0.5, 'moves': 5}}], tr=TR)
        m = out['steps'][0]
        self.assertEqual(m['scrubber']['count'], 30)
        self.assertLess(m['scrubber']['contentHeight'], 4 * 640)  # produced: fewer than four screens of 640
        self.assertEqual((m['scrubber']['long'], m['scrubber']['shown'], m['scrub']['shownBefore']),
                         (False, False, False))
        self.assertEqual(m['exclusions'], [])
        self.assertEqual(m['scrubber']['indicatorVisible'], True)  # the list's scroll indicator, as before


class TestRowsStillOpen(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # each tap right after its own scrub (the handle is shown for 2 s after a release)
        steps = []
        for on, x in (('handleRow', 300), ('rowBelow', 336), ('handleRow', 336)):
            steps.append({'scrub': {'to': _fraction(700), 'moves': 5}})
            steps.append({'gesture': {'kind': 'touch', 'on': on, 'x': x}})
        cls.out = run(LONG, steps, tr=TR)

    def test_the_amount_beside_the_handle_opens_its_row(self):
        g = self.out['steps'][1]['gesture']
        self.assertEqual(g['scrubberShown'], True)
        self.assertEqual(g['pushed'], [_key(g['at']['row'])])

    def test_the_end_padding_of_a_row_away_from_the_handle_opens_it(self):
        # x 336: the row's empty end padding (the row ends at 344 on 360 dp), in the column of the handle's touch area
        # (from 328) but above or below it: the row opens
        m = self.out['steps'][3]
        g = m['gesture']
        t = self.out['steps'][2]['scrubber']['touch']
        self.assertEqual(g['scrubberShown'], True)
        self.assertTrue(g['at']['y'] < t['y'] or g['at']['y'] > t['y'] + t['h'], (g['at'], t))
        self.assertEqual(g['pushed'], [_key(g['at']['row'])])

    def test_a_tap_on_the_handle_opens_nothing(self):
        # x 336 at the handle's middle: the handle takes it — the row under it (there is one) does not open
        g = self.out['steps'][5]['gesture']
        self.assertEqual(g['scrubberShown'], True)
        self.assertGreaterEqual(g['at']['row'], 0)
        self.assertEqual(g['pushed'], [])


class TestEdgeGesture(unittest.TestCase):

    def test_the_shown_handle_is_kept_from_the_edge_gestures_then_nothing(self):
        # BR-561: the list 56 px below the window's top, the scene's window away from the screen's origin: the list's,
        # the window's and the screen's coordinates all differ, and the area asked for is the window's
        out = run(LONG, [{'scrub': {'to': _fraction(300), 'moves': 5}}, {'wait': 2600}], tr=TR, list_top=56)
        shown, hidden = out['steps']
        calls = shown['exclusions']
        self.assertTrue(calls)
        owner, x, y, w, h = calls[-1]
        t = shown['scrubber']['touch']  # the touch area's place in the list (the view's)
        self.assertEqual((t['x'], t['w'], t['h']), (328, 32, 64))  # in the list: the right edge of 360 dp
        # produced: on the screen the touch area lies lower than in the list by the list's 56 px and the window's 63
        # (the scene's `y: 63`)
        self.assertEqual(round(t['globalY'] - t['y'], 3), 63 + 56)
        # the window's place: the list's plus 56 — neither the list's (t['y']) nor the screen's (t['globalY'])
        self.assertEqual((x, round(y, 3), w, h), (328, round(t['y'] + 56, 3), 32, 64))
        self.assertEqual(hidden['exclusions'][-1][1:], [0, 0, 0, 0])
        self.assertEqual(hidden['exclusions'][-1][0], owner)


MEDIUM = _rows(n_months=2, per_month=60)  # today's rows, then December and November 2026: longer than four screens


class TestFingerScroll(unittest.TestCase):
    """the list put at row 60 by the program (the scrubber hidden: it does not follow a list it does not show), then a
    short finger swipe (the top row stays row 60), then a longer one; the finger stays still before it lifts (no fling:
    the list is at rest where the finger left it)"""

    @classmethod
    def setUpClass(cls):
        out = run(MEDIUM, [{'scrollAbove': [60, 0]},
                           {'swipeMeasure': {'moves': 4, 'dy': -10, 'every': 100, 'still': 200}},
                           {'swipeMeasure': {'moves': 30, 'dy': -20, 'every': 30, 'still': 200}}], tr=TR)
        cls.put, cls.short, cls.rest = out['steps']

    def test_the_first_area_kept_is_the_handle_s(self):
        # the handle shows at the place of row 60 (set before it shows): one area asked for, where the handle is
        self.assertEqual((self.put['scrubber']['shown'], self.put['exclusions']), (False, []))
        s = self.short['scrubber']
        self.assertEqual((s['shown'], s['moving'], self.short['topRow']), (True, False, 60))
        t = s['touch']
        self.assertEqual([c[1:] for c in self.short['exclusions']], [[t['x'], t['y'], 32, 64]])  # the window's place

    def test_the_handle_follows_the_list(self):
        # at rest after the longer swipe: the handle's place stands for the row now at the top (the scene's own reading
        # of the rows drawn; the handle's row covers the view's first px, the scene's top row has its bottom below
        # half a px: they may name neighbours)
        s = self.rest['scrubber']
        self.assertEqual((s['shown'], s['moving']), (True, False))
        top = self.rest['topRow']
        self.assertGreaterEqual(top - 60, 4)  # produced: the swipe moved the list several rows on
        self.assertLessEqual(abs(round(s['fraction'] * (len(MEDIUM) - 1)) - top), 1, (s['fraction'], top))

    def test_the_area_kept_follows_the_handle(self):
        # at rest: the last area asked for is the handle's touch area where it is now, not where it showed
        s = self.rest['scrubber']
        self.assertEqual((s['shown'], s['moving']), (True, False))
        t = s['touch']
        calls = self.rest['exclusions']
        self.assertNotEqual(calls[0][2], t['y'])  # produced: the handle moved after it showed
        self.assertEqual(calls[-1][1:], [t['x'], t['y'], 32, 64], (calls, t))

    def test_a_long_list_shows_no_scroll_indicator(self):
        self.assertEqual((self.rest['scrubber']['long'], self.rest['scrubber']['indicatorVisible']), (True, False))


class TestHeldWhileItStopsBeingLong(unittest.TestCase):

    def test_the_held_handle_stays_then_hides_after_the_release(self):
        out = run(MEDIUM, [{'scrub': {'to': 0.5, 'moves': 5, 'release': False}},
                           {'minScreens': 1000},
                           {'scrubRelease': True},
                           {'wait': 2600}], tr=TR)
        held, shrunk, released, later = (m['scrubber'] for m in out['steps'])
        self.assertEqual((held['dragging'], held['long'], held['shown']), (True, True, True))
        self.assertEqual((shrunk['dragging'], shrunk['long'], shrunk['shown'], shrunk['handleOpacity']),
                         (True, False, True, 1))
        self.assertEqual((released['dragging'], later['shown'], later['handleOpacity']), (False, False, 0))


class TestMirroredDarkLarge(unittest.TestCase):

    def test_arabic_left_edge(self):
        out = run(LONG, [{'scrub': {'to': _fraction(960), 'moves': 5}}], rtl=True, tr=TR)
        s = out['steps'][0]['scrubber']
        self.assertEqual(s['touch']['x'], 0)
        self.assertEqual(s['handle']['x'], 4)
        self.assertGreater(s['bubble']['x'], s['handle']['x'] + s['handle']['w'])
        self.assertEqual(out['steps'][0]['scrub']['beforeRelease']['bubble'], 'Январь 2026')

    def test_dark_bubble_is_light(self):
        def lightness(c):
            return sum(int(c[i:i + 2], 16) for i in (1, 3, 5)) / 3 / 255
        dark = run(LONG, [{'scrub': {'to': 0.3, 'moves': 3}}], dark=True, tr=TR)['steps'][0]['scrubber']
        light = run(LONG, [{'scrub': {'to': 0.3, 'moves': 3}}], dark=False, tr=TR)['steps'][0]['scrubber']
        self.assertGreater(lightness(dark['bubble']['color']), 0.7)
        self.assertLess(lightness(light['bubble']['color']), 0.3)

    def test_large_text_bubble_on_screen(self):
        out = run(LONG, [{'scrub': {'to': _fraction(960), 'moves': 5}}], setting=150, phone=2.0, tr=TR)
        b = out['steps'][0]['scrubber']['bubble']
        self.assertGreaterEqual(b['x'], 0)
        self.assertLessEqual(b['x'] + b['w'], 360)


class TestSmooth(unittest.TestCase):

    def test_drag_through_two_thousand_rows(self):
        # the baseline: the same list dragged by a finger (60 moves of 10 px), then the handle from the top past the
        # end of its track (60 moves)
        out = run(LONG, [{'swipeMeasure': {'moves': 60, 'dy': -10, 'every': 16}},
                         {'scrub': {'to': 1.05, 'moves': 60, 'every': 16}}], tr=TR)
        for name, s in (('finger', out['steps'][0]['swipe']), ('scrubber', out['steps'][1]['scrub'])):
            ms, frames = s['moveMs'], s['frameIntervals']
            # a warning: pytest prints it in its summary (the run's log keeps the measure of a passing cell)
            warnings.warn('BR-556 smooth %s: moves %d, ms per move median %.1f max %d; frames %d, interval median %.1f max %d, '
                  'over 33 ms %d' % (name, len(ms), statistics.median(ms), max(ms), len(frames) + 1,
                                     statistics.median(frames) if frames else -1, max(frames) if frames else -1,
                                     sum(1 for f in frames if f > 33)), stacklevel=1)
        made = out['steps'][1]['scrub']['rowsMade']
        warnings.warn('BR-556 rows made during the drag: %d objects, %d rows in view at the end'
                      % (made['objects'], made['inViewAtTheEnd']), stacklevel=1)
        # the drag makes no new rows at each move (60 jumps of more than a screen each: made anew, a screen of row
        # objects per move): the rows that leave the view serve the rows that come — fewer row objects in all than
        # moves, where rows made anew would be several per move
        moves = len(out['steps'][1]['scrub']['during'])
        self.assertEqual(moves, 60)
        self.assertLess(made['objects'], moves)
        during = out['steps'][1]['scrub']['during']
        rows = [d['row'] for d in during]
        self.assertEqual(rows[-1], 1999)
        # every move that reached a further row moved the list down at once (but at the end of the list: the last
        # rows cannot come to the top)
        steps = [(a, b) for a, b in zip(during, during[1:]) if b['row'] > a['row'] and not a['atYEnd']]
        self.assertGreater(len(steps), 50)
        self.assertEqual([b['contentY'] > a['contentY'] for a, b in steps], [True] * len(steps))


class TestExclusionSlot(unittest.TestCase):
    """QEAppController.setGestureExclusion on a stand-in object (the controller itself needs the whole app)."""

    def setUp(self):
        from electrum.gui.qml import qeapp
        self.qeapp = qeapp
        self.sent = []
        java = SimpleNamespace(set=lambda activity, rects: self.sent.append((activity, list(rects))))
        self.autoclass = mock.Mock(return_value=java)
        self.me = SimpleNamespace(isAndroid=lambda: True, logger=mock.Mock(), _gesture_exclusions={},
                                  _gesture_exclusion_class=None)
        self.window = None  # the window in focus (none: the primary screen's ratio)

    def _call(self, *a, android=True):
        self.me.isAndroid = lambda: android
        screen = SimpleNamespace(devicePixelRatio=lambda: 2.75)
        with mock.patch.object(self.qeapp, 'autoclass', self.autoclass, create=True), \
                mock.patch.object(self.qeapp, 'jpythonActivity', 'ACTIVITY', create=True), \
                mock.patch.object(self.qeapp.QGuiApplication, 'primaryScreen', lambda: screen), \
                mock.patch.object(self.qeapp.QGuiApplication, 'focusWindow', lambda: self.window):
            self.qeapp.QEAppController.setGestureExclusion(self.me, *a)

    def test_areas_in_physical_px_all_owners(self):
        self._call('a', 328.0, 200.0, 32.0, 64.0)
        self.assertEqual(self.sent, [('ACTIVITY', [902, 550, 88, 176])])
        self.assertEqual(self.autoclass.call_args_list, [mock.call('org.electrum.ui.GestureExclusion')])
        self._call('b', 0.0, 100.0, 32.0, 64.0)
        self.assertEqual(self.sent[-1], ('ACTIVITY', [902, 550, 88, 176, 0, 275, 88, 176]))
        self._call('a', 0.0, 0.0, 0.0, 0.0)
        self.assertEqual(self.sent[-1], ('ACTIVITY', [0, 275, 88, 176]))
        self._call('b', 0.0, 0.0, 0.0, 0.0)
        self.assertEqual(self.sent[-1], ('ACTIVITY', []))
        self.assertEqual(len(self.sent), 4)
        self.assertEqual(self.autoclass.call_count, 1)  # looked up once

    def test_the_ratio_of_the_window_s_screen(self):
        # the window in focus on a screen of ratio 3 (an external display), the primary screen's 2.75: the window's
        self.window = SimpleNamespace(screen=lambda: SimpleNamespace(devicePixelRatio=lambda: 3.0))
        self._call('a', 328.0, 200.0, 32.0, 64.0)
        self.assertEqual(self.sent, [('ACTIVITY', [984, 600, 96, 192])])  # by hand: 328, 200, 32, 64 × 3

    def test_nothing_new_sends_nothing(self):
        self._call('a', 328.0, 200.0, 32.0, 64.0)
        self._call('a', 328.0, 200.0, 32.0, 64.0)
        self._call('z', 0.0, 0.0, 0.0, 0.0)
        self.assertEqual(len(self.sent), 1)

    def test_off_android_nothing_goes_to_java(self):
        self._call('a', 328.0, 200.0, 32.0, 64.0, android=False)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.me._gesture_exclusions, {'a': (328.0, 200.0, 32.0, 64.0)})

    def test_a_java_error_is_logged_not_raised(self):
        self.autoclass.side_effect = RuntimeError('no class')
        self._call('a', 328.0, 200.0, 32.0, 64.0)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.me.logger.warning.call_count, 1)


class TestGestureExclusionJava(unittest.TestCase):
    """linter: reads GestureExclusion.java as text (no Android here; the device is the test of the behaviour)."""

    def test_posts_to_the_ui_thread_and_needs_api_29(self):
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'ui',
                               'GestureExclusion.java'), encoding='utf-8') as f:
            code = f.read()
        self.assertIn('if (Build.VERSION.SDK_INT < 29 || activity == null)\n            return;', code)
        self.assertIn('activity.runOnUiThread(new Runnable() {', code)
        # BR-561: on the content view (Qt's window is drawn there), the areas as given — no screen place subtracted
        self.assertIn('View content = activity.findViewById(android.R.id.content);', code)
        self.assertIn('content.setSystemGestureExclusionRects(rects);', code)
        self.assertNotIn('getLocationOnScreen', code)
        self.assertNotIn('getDecorView', code)
        self.assertEqual(re.findall(r'^import ([\w.]+);', code, re.M),
                         ['android.app.Activity', 'android.graphics.Rect', 'android.os.Build', 'android.util.Log',
                          'android.view.View', 'java.util.ArrayList', 'java.util.List'])
