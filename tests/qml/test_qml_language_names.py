"""Platurum, track light-batch (BR-63): Settings > Language of the mobile GUI names each language in its own language.

The mobile list names each language in its own language, without a percentage, in the order Default, English, then by
the names themselves (accents ignored; scripts other than Latin after Latin); the "Default" entry is translated when the
list is asked for (a small .po written in the cell, compiled with the shipped compiler — tests/i18n_fixtures.py); the
codes are those the desktop list has; a code from the list is stored as it is (QEConfig.language over a real
SimpleConfig); the desktop list (get_gui_lang_names) still names languages in English. Every expected name and the
order are literals written by hand.
"""
import os
import shutil
import tempfile

from electrum import i18n
from electrum import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig

from ..i18n_fixtures import LoaderStateMixin
from .qt_util import QETestCase, qt_test

EXPECTED_ORDER = ['', 'en_UK',
                  'id_ID', 'cs_CZ', 'da_DK', 'de_DE', 'es_ES', 'eo_UY', 'fr_FR', 'it_IT', 'lv_LV', 'hu_HU', 'nl_NL',
                  'nb_NO', 'pl_PL', 'pt_BR', 'pt_PT', 'ro_RO', 'sk_SK', 'sl_SI', 'sv_SE', 'vi_VN', 'tr_TR',
                  'el_GR', 'bg_BG', 'ky_KG', 'ru_RU', 'uk_UA', 'hy_AM', 'ar_SA', 'fa_IR', 'ta_IN', 'th_TH',
                  'ja_JP', 'zh_CN', 'zh_TW']


class TestLanguageNames(LoaderStateMixin):

    def test_own_names_no_percent_in_order(self):
        self.install('ru_RU')  # no catalog: "Default" stays English
        names = i18n.get_native_lang_names()
        self.assertEqual(list(names), EXPECTED_ORDER)
        self.assertEqual(sorted(names), sorted(i18n.languages))
        self.assertEqual(names[''], 'Default')
        for code, name in (('ru_RU', 'Русский'), ('de_DE', 'Deutsch'), ('ja_JP', '日本語'), ('en_UK', 'English'),
                           ('uk_UA', 'Українська'), ('pt_BR', 'Português (Brasil)'), ('zh_TW', '繁體中文'),
                           ('ar_SA', 'العربية'), ('cs_CZ', 'Čeština')):
            self.assertEqual(names[code], name)
        self.assertEqual([n for n in names.values() if '%' in n], [])

    def test_default_translated_when_asked(self):
        self.install('ru_RU', electrum=[{'id': 'Default', 'str': 'По умолчанию'}])
        self.assertEqual(i18n.get_native_lang_names()[''], 'По умолчанию')
        self.assertEqual(i18n.get_native_lang_names()['ru_RU'], 'Русский')

    def test_the_mobile_list_is_the_native_one(self):
        self.install('ru_RU', electrum=[{'id': 'Default', 'str': 'По умолчанию'}])
        rows = QEConfig.languagesAvailable.fget(None)
        self.assertEqual([r['value'] for r in rows], EXPECTED_ORDER)
        self.assertEqual(rows[0], {'value': '', 'text': 'По умолчанию'})
        self.assertEqual(rows[EXPECTED_ORDER.index('ru_RU')], {'value': 'ru_RU', 'text': 'Русский'})

    def test_the_desktop_list_unchanged(self):
        names = i18n.get_gui_lang_names(show_completion_percent=False)
        self.assertEqual(names['ru_RU'], 'Russian')
        self.assertEqual(names['de_DE'], 'German')
        self.assertEqual(list(names)[:3], ['', 'en_UK', 'ar_SA'])


class TestLanguageStoredAsBefore(QETestCase):
    """QEConfig.language over a real SimpleConfig: a code of the list is written as it is"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._base = tempfile.mkdtemp(prefix="electrum-unittest-base-")
        cls._config = SimpleConfig({'electrum_path': os.path.join(cls._base, 'electrum')})
        cls._saved_instance = QEConfig.instance

    @classmethod
    def tearDownClass(cls):
        QEConfig.instance = cls._saved_instance
        shutil.rmtree(cls._base)
        i18n._language = i18n._get_null_translations()
        i18n._fork_language = i18n._get_null_translations()
        super().tearDownClass()

    @qt_test
    def test_codes_are_stored_unchanged(self):
        QEConfig.instance = None
        q = QEConfig(self._config)
        for code in ('ru_RU', 'de_DE', ''):
            q.language = code
            self.assertEqual(self._config.LOCALIZATION_LANGUAGE, code)
            self.assertEqual(q.language, code)
        q.language = 'xx_XX'  # not in the list: refused, as before
        self.assertEqual(self._config.LOCALIZATION_LANGUAGE, '')
        QEConfig.instance = None
