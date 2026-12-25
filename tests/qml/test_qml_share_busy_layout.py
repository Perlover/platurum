"""BR-733, acceptance 7: the two windows that ask before a log is shared, while the log is collected, in
the languages whose words are the longest (LANGUAGES), at the smallest and the largest text size of the setting (100 and
150 %), on a phone 360 wide and on a narrow one (328); Arabic and Persian from right to left.

The scene is that of tests/qml/test_qml_share_busy.py. The words come from the compiled catalogue read with Python's own
gettext, not through the app. The geometry is what the items say (their boxes, the painted text), not pixels.

The word of the button that cancels is Electrum's catalogue, which the test image has not: in every language but English
the longest of its translations is put there (LONGEST_CANCEL).

Tamil: the test image draws it as boxes wider than letters (no Tamil font, as test_qml_log_file_row_whole notes), so that
its longest word does not fit a line of the button and is broken: of Tamil this one expectation is not asserted (a
phone has the font), every other one is."""
import gettext

from . import test_qml_full_log as fl
from .test_qml_share_busy import Scenes, FULL, ANONYMISED, CONSENT, COLLECTING, the_button

RIGHT_TO_LEFT = ('ar_SA', 'fa_IR')
# read from the catalogues at 580ba7760: the longest «Collecting the log...» (el, eo, es, fr), the longest single word in it
# (th, hu, ky, ta), the longest names of the full window's button (eo, el, es); right to left; the owner's Russian. All the
# languages of the catalogue were measured once by this cell, at three text sizes, when it was written (BR-733)
LANGUAGES = ('ar_SA', 'el_GR', 'eo_UY', 'es_ES', 'fa_IR', 'fr_FR', 'hu_HU', 'ky_KG', 'ru_RU', 'ta_IN', 'th_TH')
LONGEST_CANCEL = 'Жокко чыгаруу'  # Kyrgyz
SIZES = [(width, scale) for width in (360, 328) for scale in (100, 150)]


def _right(box):
    return box[0] + box[2]


def _bottom(box):
    return box[1] + box[3]


class TestTheBusyWindowInTheLongestLanguages(Scenes):

    def _check(self, rest, busy, row, words, rtl, no_font):
        consent, waiting = the_button(rest, row), the_button(busy, row)
        self.assertEqual((busy['collecting'], waiting['enabled'], waiting['text']), (True, False, words))
        # the words are whole in the button: nothing cut, no word broken, beside the mark
        label, mark = waiting['label'], waiting['mark']['box']
        self.assertEqual((label['text'], label['truncated']), (words, False))
        if not no_font:
            self.assertLessEqual(waiting['widestWord'], label['box'][2] + 0.5)
        self.assertLessEqual(waiting['painted'][0], label['box'][2] + 0.5)
        self.assertLessEqual(waiting['painted'][1], label['box'][3] + 0.5)
        for box in (label['box'], mark):
            self.assertTrue(fl._inside(box, waiting['box']), (box, waiting['box']))
        self.assertGreater(mark[2], 0)
        middle, half = label['box'][0] + label['box'][2] / 2, waiting['painted'][0] / 2
        if rtl:
            self.assertGreaterEqual(mark[0], middle + half)
        else:
            self.assertLessEqual(_right(mark), middle - half)
        # the window keeps its place and its height
        for a, b in zip(rest['box'], busy['box']):
            self.assertAlmostEqual(a, b, delta=0.5)
        # the button takes at least the place it had, from the same bottom
        self.assertAlmostEqual(_bottom(waiting['box']), max(_bottom(b['box']) for b in rest['buttons']), delta=0.5)
        self.assertGreaterEqual(waiting['box'][2] + 0.5, consent['box'][2])
        self.assertGreaterEqual(waiting['box'][3] + 0.5, consent['box'][3])
        # one other button, that cancels: whole, on the window, beside or above, and nowhere under the finger that
        # has just consented
        (other,) = [b for b in busy['buttons'] if b['name'] != CONSENT[row]]
        self.assertEqual((other['enabled'], other['label']['truncated'], other['label']['text']),
                         (True, False, other['text']))
        for b in busy['buttons']:
            self.assertTrue(fl._inside(b['box'], busy['box']), (b['name'], b['box'], busy['box']))
        for place in (consent['box'], waiting['box']):
            apart = (_right(other['box']) <= place[0] + 0.5 or _right(place) <= other['box'][0] + 0.5
                     or _bottom(other['box']) <= place[1] + 0.5 or _bottom(place) <= other['box'][1] + 0.5)
            self.assertTrue(apart, (other['box'], place))
        # the text of the window stops above the buttons, and scrolls if it has given them its room
        body = busy['body']
        self.assertLessEqual(_bottom(body['box']), min(b['box'][1] for b in busy['buttons']) + 0.5)
        self.assertEqual(body['interactive'], body['contentHeight'] > body['box'][3])
        self.assertGreaterEqual(body['box'][3], min(3 * body['line'], body['contentHeight']) - 0.5)
        if body['interactive']:  # whole lines (BR-68)
            self.assertAlmostEqual(body['box'][3] / body['line'], round(body['box'][3] / body['line']), delta=0.05)

    def _language(self, language):
        args, words, name = {}, COLLECTING, {FULL: FULL, ANONYMISED: ANONYMISED}
        if language:
            args = dict(language=language, locale=self.locale(), rtl=language in RIGHT_TO_LEFT)
            catalogue = gettext.translation('platurum', args['locale'], [language])
            words = catalogue.gettext(COLLECTING)
            self.assertNotEqual(words, COLLECTING)
            name = {row: next(text for text in (catalogue.pgettext(context, row) for context in
                                                ('Preferences|', 'Preferences')) if text != row) for row in name}
        cancel = LONGEST_CANCEL if language else ''
        steps = [['gate', ['collect', True]]]
        for size in SIZES:
            steps += [['size', size], ['q', ['layout', name[FULL], cancel]], ['q', ['layout', name[ANONYMISED], cancel]]]
        results = self.play(steps, **args)[1:]
        for n, size in enumerate(SIZES):
            for row, r in zip((FULL, ANONYMISED), results[3 * n + 1:3 * n + 3]):
                with self.subTest(language=language, width=size[0], scale=size[1], row=row):
                    self._check(r['rest'], r['busy'], row, words, rtl=args.get('rtl', False),
                                no_font=language == 'ta_IN')
                    (other,) = [b for b in r['busy']['buttons'] if b['name'] != CONSENT[row]]
                    self.assertEqual(other['text'], cancel or 'Cancel')
                    if language is None:
                        self.assertEqual([b['text'] for b in r['rest']['buttons']],
                                         ['Yes', 'No'] if row == ANONYMISED else ['Cancel', FULL])

    def test_in_english(self):
        self._language(None)

    def test_in_the_languages_with_the_longest_words(self):
        for language in LANGUAGES:
            self._language(language)
