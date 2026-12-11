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
  Fix round 1 (review finding 3): the top of the view on November's header in the flow (10 px above its first row: no row
  lies there) so far down that the list has not made row 0; another time zone moves that first November row
  («30 нояб, 23:30») into December («1 дек, 01:30»), its header goes: that row stays where it was on the screen.
- TestTheHeaderTakesTheTap (fix round 1, review finding 1): the list scrolled so that the header stuck at the top covers
  a December row; a tap on the header (touch and mouse) opens nothing, a press held on it lights up no row; the same tap
  on the first row drawn whole below the header opens that row (its key), the same press lights it up; a swipe up that
  starts on the header scrolls the list by the finger's way less the drag threshold, at least, and opens nothing (as
  one that starts on that row: the contrast).
- TestMirroredDarkLarge: Arabic and Persian (the mirrored app), the dark theme, the text ×3 (150 % x 2.0): the header
  names the top row's month, its text starts at the right, its ground is the dark page colour and no row shows through.
  Fix round 1 (review finding 5): the rows are those the product gives in that language — their sections and dates by
  the core model's own rule (QETransactionListModel.get_section_by_timestamp / format_date of the language, the date one
  isolate), «On-chain» and «Today» translated as the shipped catalog has them — and a row shows «On-chain · its date».
- TestWidth (BR-554 acceptance 4): a row «+1 047 675» with «10 дек, 07:36» and one with «31 дек 2025, 14:44»: on 344, 360
  and 412 dp at 100 % neither the amount nor the second line is cut (a second line that does not fit wraps, BR-70); at
  ×3 the amount stays whole and the second line keeps BR-70's limit (at most three lines, «…» after a beginning).
"""
import importlib.util
import math
import os
import unittest
from datetime import date, datetime

from .history_list_scene import run, ROOT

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

    def test_the_top_row_keeps_its_place_under_a_header_far_down(self):
        rows = _rows()
        rows[9] = ('November 0', 300_000, '30 нояб, 23:30', NOV)
        before, after = run(rows, [{'scrollAbove': [9, 10]}, {'redate': [(9, DEC, '1 дек, 01:30')]}], tr=RU)['steps']
        # (the state: no row at the top of the view — a section header in the flow lies there —, row 0 not made, and
        # the first November row the top row, 10 px below the top)
        self.assertEqual((-1, False, 9), (before['indexAtTop'], before['row0Made'], before['topRow']))
        y = {r['index']: r['y'] for r in before['rows']}
        y2 = {r['index']: r['y'] for r in after['rows']}
        self.assertAlmostEqual(10, y[9], delta=0.5)
        self.assertAlmostEqual(y[9], y2[9], delta=0.5)
        self.assertEqual(['Ончейн · 1 дек, 01:30'], [r['supporting'] for r in after['rows'] if r['index'] == 9])
        self.assertEqual(sorted(y2), [r['index'] for r in after['rows']])


class TestTheHeaderTakesTheTap(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        steps = []
        for kind in ('touch', 'mouse'):
            for on in ('sticky', 'rowBelow'):
                steps += [{'scroll': 300, 'gesture': {'kind': kind, 'on': on}},
                          {'scroll': 300, 'gesture': {'kind': kind, 'on': on, 'hold': 1200}}]
        steps += [{'scroll': 300, 'gesture': {'kind': 'touch', 'on': on, 'dy': -200}}
                  for on in ('sticky', 'rowBelow')]
        cls.steps = run(_rows(), steps, tr=RU)['steps']
        cls.out = [m['gesture'] for m in cls.steps]

    def test_a_tap_on_the_header_opens_nothing(self):
        for kind, i in (('touch', 0), ('mouse', 4)):
            g = self.out[i]
            with self.subTest(kind=kind):
                self.assertEqual(DEC, _rows()[g['at']['row']][3])  # (the state: a December row lies under the tap)
                self.assertEqual([], g['pushed'])

    def test_a_press_held_on_the_header_lights_up_no_row(self):
        for kind, i in (('touch', 1), ('mouse', 5)):
            g = self.out[i]
            with self.subTest(kind=kind):
                self.assertEqual(DEC, _rows()[g['at']['row']][3])
                self.assertEqual([], g['pressedWhileHeld'])
                self.assertEqual([], g['pushed'])

    def test_the_row_below_takes_them(self):
        for kind, i in (('touch', 2), ('mouse', 6)):
            tap, held = self.out[i], self.out[i + 1]
            with self.subTest(kind=kind):
                self.assertEqual([{'txid': 'k%d' % tap['at']['row']}], tap['pushed'])
                self.assertEqual([held['at']['row']], held['pressedWhileHeld'])

    def test_a_swipe_from_the_header_scrolls_the_list(self):
        g = self.out[8]
        self.assertEqual([], g['pushed'])
        self.assertGreaterEqual(self.steps[8]['contentY'] - g['contentYBefore'], 200 - g['dragThreshold'] - 1, g)

    def test_a_swipe_from_a_row_scrolls_the_list(self):
        # (the contrast: the scene's swipe moves the list from a row as from the header)
        g = self.out[9]
        self.assertEqual([], g['pushed'])
        self.assertGreaterEqual(self.steps[9]['contentY'] - g['contentYBefore'], 200 - g['dragThreshold'] - 1, g)


def _msgstr(lang, keys):
    """the shipped catalog's translations of `keys` ((context, English)) in `lang`, as the app's translator is asked"""
    spec = importlib.util.spec_from_file_location(
        'i18n_tool', os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'i18n_tool.py'))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    _header, entries = tool.parse_po(os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po', lang + '.po'))
    found = {e.key: e.strs.get(0, '') for e in entries if not e.obsolete}
    return {(c, s): found[(c + '|', s)] for c, s in keys}


def _product_rows(language):
    """_rows()'s rows as the core model gives them on 11.12.2026 in `language`: (label, sats, date, section)"""
    from electrum.gui.qml.qetransactionlistmodel import QETransactionListModel as Model
    today = date(2026, 12, 11)
    whens = ([datetime(2026, 12, 11, h, m) for h, m in ((11, 54), (9, 10), (8, 0))]
             + [datetime(2026, 12, 10 - i, 7, 36) for i in range(6)]
             + [datetime(2026, 11, 28 - i, 14, 44) for i in range(8)])
    return [(label, sats, Model.format_date(when, today=today, language=language),
             Model.get_section_by_timestamp(when.timestamp(), today=today, language=language))
            for (label, sats, _, _), when in zip(_rows(), whens)]


class TestMirroredDarkLarge(unittest.TestCase):

    def test_arabic_and_persian_dark_x3(self):
        """linter part: the window's mirroring is cut out of main.qml as text (explain_money_scene.mirror_from_main_qml),
        the two words are read out of the shipped catalogs as text"""
        months = {'ar_SA': ('ديسمبر 2026', 'نوفمبر 2026'), 'fa_IR': ('دسامبر 2026', 'نوامبر 2026')}
        for lang, (dec, nov) in months.items():
            rows = _product_rows(lang)
            tr = _msgstr(lang, [('BalanceSummary', 'On-chain'), ('History', 'Today')])
            with self.subTest(lang=lang):
                # (the state: the product's sections of the rows — today, then the two months of the language — and a
                # date of the language, one isolate)
                self.assertEqual(['today'] * 3 + [dec] * 6 + [nov] * 8, [r[3] for r in rows])
                self.assertEqual(('\u2068', '\u2069'), (rows[3][2][0], rows[3][2][-1]))
                self.assertEqual(2, len([t for t in tr.values() if t and t not in ('On-chain', 'Today')]))
                m = run(rows, [{'scroll': 1400, 'band': True}], rtl=True, dark=True, setting=150, phone=2.0,
                        tr=tr)['steps'][0]
                self.assertTrue(m['mirrored'])
                self.assertEqual('#111418', m['surface'])  # (the dark page colour of M3Theme: the run is dark)
                self.assertIsNotNone(m['sticky'], m['heads'])
                top = [r for r in m['rows'] if r['index'] == m['topRow']][0]
                self.assertEqual(rows[top['index']][3], m['sticky']['text'])
                self.assertEqual(tr['BalanceSummary', 'On-chain'] + ' · ' + rows[top['index']][2], top['supporting'])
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
