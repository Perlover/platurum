"""Platurum, BR-591: in uk_UA and bg_BG Home's «Receive» button shows the same word as the withdrawal button, and the
two hints that name that button by its word say the same word.

linter (reads the committed catalog po/<lang>.po as text, through the shipped parser of i18n_tool.py). It closes what
the catalog check cannot see: a hint put back to Electrum's old noun («кнопку «Отримання»») keeps an OK row of the money
registry from its earlier check, so `update.sh --check` stays at 0.

Which text shows: the keys are asked as the app asks them (Home: qsTranslate('WalletMainView', 'Receive'),
HomeTab.qml; the hints: _() with no context, qewallet.py, and qsTranslate('ReceiveRequests', ...), RequestsPage.qml),
their key forms in the real loader's order (electrum.i18n._key_forms), the fork's entry before Electrum's under each
form. Electrum's catalog is not in the test image (a submodule); its entries for these three keys sit under the "|"
form or no context (electrum.po of the submodule, by hand), so a fork entry found at or before that form is the text
shown. Expected texts: typed by hand (the glossaries' button forms: uk the infinitive, bg the short imperative).
"""
import os
import unittest

from electrum.i18n import _key_forms

from .i18n_fixtures import TOOL, ROOT

HOME = ('WalletMainView', 'Receive')
SEE = (None, 'To see the list, press and hold the Receive button.')
ACCESS = ('ReceiveRequests', 'To access this list from the main screen, press and hold the Receive button')
# the texts by hand: Home's word as the withdrawal button's (BR-586), the hints quoting it as each language quotes a
# button's name (uk «…», bg „…“)
SHOWN = {
    'uk_UA': {HOME: 'Отримати',
              SEE: 'Щоб побачити список, натисніть і утримуйте кнопку «Отримати».',
              ACCESS: 'Щоб відкрити цей список із головного екрана, натисніть і утримуйте кнопку «Отримати»'},
    'bg_BG': {HOME: 'Получи',
              SEE: 'За да видите списъка, натиснете и задръжте бутона „Получи“.',
              ACCESS: 'За достъп до този списък от главния екран натиснете и задръжте бутона „Получи“'},
}


def _shown_by_fork(entries: dict, context, msgid):
    """the fork's entry the loader takes first (its key forms in order), or None"""
    for ctx in _key_forms(context):
        e = entries.get((ctx, msgid))
        if e is not None and e.translated():
            return e.strs[0]
    return None


class TestHomeReceiveWord(unittest.TestCase):

    def entries(self, lang):
        _h, entries = TOOL.parse_po(os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po', f'{lang}.po'))
        return {e.key: e for e in entries if not e.obsolete}

    def test_home_and_its_hints_say_the_button_word(self):
        for lang, texts in SHOWN.items():
            entries = self.entries(lang)
            for (context, msgid), text in texts.items():
                with self.subTest(lang=lang, context=context, msgid=msgid[:24]):
                    self.assertEqual(text, _shown_by_fork(entries, context, msgid))
