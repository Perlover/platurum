"""Platurum (BR-554, BR-555): the History tab's list — sections by month under a header that stays at the top while the
list is scrolled, rows that keep their place when a new day gives them new dates, dates that are never cut.

The scene (history_list_scene) runs the REAL controls/M3HistoryList and M3HistoryDelegate over a stand-in model whose
rows carry the core model's roles; their sections and dates are the brief's literals (Russian: «Сегодня», «Декабрь
2026», «10 дек, 07:36» …; the model's own rule is measured in test_qml_qetransactionlistmodel). A new day is announced as
the core's model announces it (datesAboutToChange, dataChanged of section and date, datesChanged).

Where the expected values come from (outside the code under test): the section headers' texts are the rows' section
literals (and the translator's «Сегодня» for 'today'), the header's ground is the theme's page colour of the run
(read from the scene's M3Theme, the colour the page is drawn with), what may be drawn in the header's band is that
ground and the header text's colour blended over it (a pixel off the line between the two is a row showing through,
the threshold 12 of 255 per the antialiasing of the text), and the place of the top row before a change is its place
after.

Behaviour:
- TestStickyHeader: scrolled so that rows lie under the top of the list, the header there names the month of the top
  row («Декабрь 2026», then «Ноябрь 2026», «Октябрь 2026» further down), is as wide as the list, and its band shows no
  pixel of the rows under it; at rest at the top the first header is «Сегодня»; the next month's header pushes the
  current one up (it ends where the next one starts).
- TestNewDay: the list scrolled to a December row under December's header; the rows of today become December's (their
  header «Сегодня» goes): the top row stays where it was on the screen (within 0.5 px) and the rows keep their order.
- TestMirroredDarkLarge: Arabic and Persian (the mirrored app), the dark theme, the text ×3 (150 % x 2.0): the header
  names the top row's month, its text starts at the right, its ground is the dark page colour and no row shows through.
- TestWidth (BR-554 acceptance 4): a row «+1 047 675» with «10 дек, 07:36» and one with «31 дек 2025, 14:44»: on 344, 360
  and 412 dp at 100 % neither the amount nor the second line is cut (a second line that does not fit wraps, BR-70); at
  ×3 the amount stays whole and the second line keeps BR-70's limit (at most three lines, «…» after a beginning).
"""
import math
import unittest

from .history_list_scene import run

RU = {('History', 'Today'): 'Сегодня', ('BalanceSummary', 'On-chain'): 'Ончейн'}
DEC, NOV, OCT = 'Декабрь 2026', 'Ноябрь 2026', 'Октябрь 2026'


def _rows():
    rows = [('Today %d' % i, 150_000 + i, t, 'today') for i, t in enumerate(('11:54', '09:10', '08:00'))]
    rows += [('December %d' % i, 200_000 + i, '%d дек, 07:36' % (10 - i), DEC) for i in range(6)]
    rows += [('November %d' % i, 300_000 + i, '%d нояб, 14:44' % (28 - i), NOV) for i in range(8)]
    rows += [('October %d' % i, 400_000 + i, '%d окт, 14:44' % (28 - i), OCT) for i in range(16)]
    return rows


def _rgb(hex_colour):
    return tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))


def _off_line(c, a, b):
    """the distance of the colour c from the segment a-b (the header's ground to its text's colour)"""
    d = [bi - ai for ai, bi in zip(a, b)]
    t = max(0.0, min(1.0, sum((ci - ai) * di for ci, ai, di in zip(c, a, d)) / sum(di * di for di in d)))
    return math.dist(c, [ai + t * di for ai, di in zip(a, d)])


def _showing_through(m):
    a, b = _rgb(m['surface']), _rgb(m['primary'])
    return sum(1 for c in m['band'] if _off_line(c, a, b) > 12)


def _under_header(m):
    """the rows drawn (in part) under the header at the top"""
    return [r['index'] for r in m['rows'] if r['y'] < m['sticky']['height'] and r['y'] + r['height'] > 0]


class TestStickyHeader(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = run(_rows(), [{}, {'scroll': 300, 'band': True}, {'scroll': 900, 'band': True},
                                {'scroll': 1600, 'band': True}, {'scroll': 716}], tr=RU)['steps']

    def test_at_rest_today_first(self):
        m = self.out[0]
        self.assertEqual(['Сегодня', DEC], [h['text'] for h in sorted(m['heads'], key=lambda h: h['y'])][:2])

    def test_the_header_names_the_top_rows_month(self):
        for m, month in zip(self.out[1:4], (DEC, NOV, OCT)):
            with self.subTest(month=month):
                self.assertIsNotNone(m['sticky'], m['heads'])
                self.assertEqual(month, m['sticky']['text'])
                top = m['rows'][[r['index'] for r in m['rows']].index(m['topRow'])]
                self.assertEqual(month, _rows()[top['index']][3])
                self.assertEqual(m['viewWidth'], m['sticky']['width'])
                self.assertEqual(m['surface'], m['sticky']['color'])

    def test_no_row_shows_through(self):
        for m in self.out[1:4]:
            with self.subTest(contentY=m['contentY']):
                self.assertNotEqual([], _under_header(m))  # rows do lie under it
                self.assertGreater(len(m['band']), 1000)
                self.assertEqual(0, _showing_through(m))

    def test_the_next_month_pushes_it_out(self):
        m = self.out[4]
        heads = {h['text']: h for h in m['heads']}
        nov = heads[NOV]
        self.assertGreater(nov['y'], 0)  # (the state: November's header comes up inside the header's height)
        self.assertLess(nov['y'], heads[DEC]['height'])
        current = min((h for h in m['heads'] if h['text'] == DEC), key=lambda h: abs(h['y'] + h['height'] - nov['y']))
        self.assertAlmostEqual(nov['y'], current['y'] + current['height'], delta=0.5)
        self.assertLess(current['y'], 0)


MIDNIGHT = [(0, DEC, '11 дек, 11:54'), (1, DEC, '11 дек, 09:10'), (2, DEC, '11 дек, 08:00')]


class TestNewDay(unittest.TestCase):

    def test_the_top_row_keeps_its_place(self):
        for scroll in (300, 380, 0):
            with self.subTest(contentY=scroll):
                before, after = run(_rows(), [{'scroll': scroll}, {'redate': MIDNIGHT}], tr=RU)['steps']
                top = before['topRow']
                y = {r['index']: r['y'] for r in before['rows']}
                y2 = {r['index']: r['y'] for r in after['rows']}
                self.assertAlmostEqual(y[top], y2[top], delta=0.5)
                self.assertEqual([r['supporting'] for r in after['rows'] if r['index'] == 0],
                                 ['Ончейн · 11 дек, 11:54'])
                self.assertNotIn('Сегодня', [h['text'] for h in after['heads']])
                self.assertEqual(sorted(y2), [r['index'] for r in after['rows']])  # the order of the rows


class TestMirroredDarkLarge(unittest.TestCase):

    def test_arabic_and_persian_dark_x3(self):
        """linter part: the window's mirroring is cut out of main.qml as text (explain_money_scene.mirror_from_main_qml)"""
        months = {'ar': ('ديسمبر 2026', 'نوفمبر 2026'), 'fa': ('دسامبر 2026', 'نوامبر 2026')}
        for lang, (dec, nov) in months.items():
            rows = [(label, sats, date, {DEC: dec, NOV: nov}.get(section, section))
                    for label, sats, date, section in _rows() if section in ('today', DEC, NOV)]
            with self.subTest(lang=lang):
                m = run(rows, [{'scroll': 1400, 'band': True}], rtl=True, dark=True, setting=150, phone=2.0)['steps'][0]
                self.assertTrue(m['mirrored'])
                self.assertEqual('#111418', m['surface'])  # (the dark page colour of M3Theme: the run is dark)
                self.assertIsNotNone(m['sticky'], m['heads'])
                top = [r for r in m['rows'] if r['index'] == m['topRow']][0]
                self.assertEqual(rows[top['index']][3], m['sticky']['text'])
                self.assertEqual(m['surface'], m['sticky']['color'])
                # the header's text at the right (the start of the mirrored app): it ends at the list's right margin
                self.assertGreater(m['sticky']['textX'] + m['sticky']['textWidth'], m['viewWidth'] / 2)
                self.assertNotEqual([], _under_header(m))
                self.assertEqual(0, _showing_through(m))


class TestWidth(unittest.TestCase):

    ROWS = [('Salary', 1_047_675, '10 дек, 07:36', DEC), ('Rent', -1_047_675, '31 дек 2025, 14:44', 'Декабрь 2025')]

    def _rows(self, width, setting, phone):
        m = run(self.ROWS, [{}], width=width, setting=setting, phone=phone, tr=RU)['steps'][0]
        self.assertEqual(2, len(m['rows']))
        out = []
        for r, (label, sats, date, _) in zip(m['rows'], self.ROWS):
            self.assertEqual('Ончейн · ' + date, r['supporting'])
            amount = [t for t in r['texts']
                      if t['text'].replace('&nbsp;', ' ').replace('\u00a0', ' ').endswith('047 675')]
            self.assertEqual(1, len(amount), r['texts'])
            self.assertFalse(amount[0]['truncated'])  # the amount whole, inside the row
            self.assertLessEqual(amount[0]['x'] + amount[0]['w'], r['right'] + 0.5)
            out.append(r)
        return out

    def test_nothing_is_cut_at_100(self):
        for width in (344, 360, 412):
            with self.subTest(width=width):
                for r in self._rows(width, 100, 1.0):
                    self.assertEqual(r['supporting'], r['shown'])  # the whole second line (wrapped if it must)
                    self.assertFalse(r['truncated'], r)

    def test_x3_as_br70_made_it(self):
        # ×3 (150 % x 2.0): the amount stays whole; the second line takes at most three lines and, where it needs more,
        # ends with «…» after a beginning of it (BR-70: the row stays lower than a phone's screen)
        shortened = {}
        for width in (344, 360, 412):
            with self.subTest(width=width):
                for r, row in zip(self._rows(width, 150, 2.0), self.ROWS):
                    self.assertLessEqual(r['lines'], 3, r)
                    shortened[width, row[0]] = r['shown'] != r['supporting']
                    if shortened[width, row[0]]:
                        self.assertTrue(r['shown'].endswith('\u2026'), r['shown'])
                        self.assertTrue(r['supporting'].startswith(r['shown'][:-1].rstrip()), r['shown'])
                    else:  # the whole line, drawn whole
                        self.assertFalse(r['truncated'], r)
        # the state of the branch above is produced: on 344 dp the salary's line needs more than three lines
        self.assertTrue(shortened[344, 'Salary'], shortened)
