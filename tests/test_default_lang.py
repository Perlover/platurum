"""Platurum (BR-127): the language the mobile app opens in when the user chose none ("Default") — the phone's locale,
as Java's Locale.toString() spells it, mapped to a catalogue of electrum.i18n.languages.

The expected catalogues are the brief's (notes/briefs/2026-11-23-locale-match.md, acceptance 1 and 2), written here by
hand; the Java spellings are those of java.util.Locale.toString() (language_REGION_VARIANT_#Script-extensions)."""
from unittest import mock

from PyQt6.QtCore import QLocale

from electrum.gui import default_lang

from . import ElectrumTestCase


class _JavaLocale:
    """a stand-in for jnius' java.util.Locale class: getDefault().toString() is the phone's locale"""

    def __init__(self, name: str):
        self.name = name

    def getDefault(self):
        return self

    def toString(self):
        return self.name


def _phone_language(java_name: str) -> str:
    """the language the mobile GUI starts in on a phone whose locale is `java_name` (the real get_default_language,
    with only the Java class replaced)"""
    with mock.patch.object(default_lang, 'jLocale', _JavaLocale(java_name)):
        return default_lang.get_default_language(gui_name='qml')


class TestPhoneLocaleFindsItsCatalogue(ElectrumTestCase):

    # acceptance 1: a region or a script the catalogue does not spell out
    REGION_OR_SCRIPT = (
        ('zh_CN_#Hans', 'zh_CN'),
        ('zh_SG_#Hans', 'zh_CN'),
        ('zh_TW_#Hant', 'zh_TW'),
        ('zh_HK_#Hant', 'zh_TW'),
        ('de_AT', 'de_DE'),
        ('de_CH', 'de_DE'),
        ('es_MX', 'es_ES'),
        ('es_US', 'es_ES'),
        ('fr_CA', 'fr_FR'),
        ('ar_EG', 'ar_SA'),
        ('ru_UA', 'ru_RU'),
        ('pt_BR', 'pt_BR'),
        ('pt_AO', 'pt_PT'),
        ('de', 'de_DE'),
    )

    def test_a_region_or_a_script_finds_the_catalogue_of_its_language(self):
        for java_name, catalogue in self.REGION_OR_SCRIPT:
            with self.subTest(java_name):
                self.assertEqual(_phone_language(java_name), catalogue)

    def test_chinese_without_a_script_follows_its_region(self):
        # older Androids (and a locale set without a script) report no "#Hans"/"#Hant": the region tells the script
        for java_name, catalogue in (('zh_CN', 'zh_CN'), ('zh_SG', 'zh_CN'), ('zh', 'zh_CN'),
                                     ('zh_TW', 'zh_TW'), ('zh_HK', 'zh_TW'), ('zh_MO', 'zh_TW'),
                                     ('zh__#Hant', 'zh_TW'), ('zh__#Hans', 'zh_CN')):
            with self.subTest(java_name):
                self.assertEqual(_phone_language(java_name), catalogue)

    def test_chinese_script_wins_over_its_region(self):
        # reviewer A (BR-127): Android offers Simplified Chinese for Hong Kong and Macau; the script, when named, decides
        for java_name, catalogue in (('zh_HK_#Hans', 'zh_CN'), ('zh_MO_#Hans', 'zh_CN'), ('zh_TW_#Hans', 'zh_CN'),
                                     ('zh_CN_#Hant', 'zh_TW'), ('zh_SG_#Hant', 'zh_TW')):
            with self.subTest(java_name):
                self.assertEqual(_phone_language(java_name), catalogue)

    def test_portuguese_follows_its_region(self):
        for java_name, catalogue in (('pt_PT', 'pt_PT'), ('pt_MZ', 'pt_PT'), ('pt', 'pt_BR')):
            with self.subTest(java_name):
                self.assertEqual(_phone_language(java_name), catalogue)

    def test_a_language_without_a_catalogue_stays_english(self):
        for java_name in ('sr_RS_#Latn', 'he_IL', 'iw_IL', 'ko_KR', ''):
            with self.subTest(java_name):
                # '' is a code of `languages` itself ("Default"): returned as it was before BR-127, English all the same
                self.assertEqual(_phone_language(java_name), '' if java_name == '' else 'en_GB')

    def test_english_stays_english(self):
        for java_name in ('en_US', 'en_GB', 'en_IN', 'en', 'en_US_#u-mu-celsius'):
            with self.subTest(java_name):
                self.assertEqual(_phone_language(java_name), 'en_GB')

    def test_an_exact_catalogue_code_as_before(self):
        for java_name in ('ru_RU', 'de_DE', 'ja_JP', 'uk_UA', 'fa_IR', 'ta_IN', 'nb_NO', 'id_ID'):
            with self.subTest(java_name):
                self.assertEqual(_phone_language(java_name), java_name)

    def test_legacy_codes_and_extensions(self):
        # acceptance 2: Java's withdrawn codes for Indonesian ("in") and Norwegian ("no"); Unicode extensions after
        # "#" (the numbering system, Android 14's regional preferences) and a variant are not a script
        for java_name, catalogue in (('in_ID', 'id_ID'), ('in', 'id_ID'), ('no_NO', 'nb_NO'), ('nb', 'nb_NO'),
                                     ('ar_EG_#u-nu-arab', 'ar_SA'), ('de_AT_#u-fw-mon-mu-celsius', 'de_DE'),
                                     ('zh_CN_#Hans-u-nu-hanidec', 'zh_CN'), ('zh_HK_#u-nu-hanidec', 'zh_TW'),
                                     ('zh_TW_#u-fw-mon', 'zh_TW'), ('th_TH_TH_#u-nu-thai', 'th_TH'),
                                     ('ja_JP_JP_#u-ca-japanese', 'ja_JP')):
            with self.subTest(java_name):
                self.assertEqual(_phone_language(java_name), catalogue)

    def test_qt_locale_when_java_is_absent(self):
        # off Android (jLocale is None) the mobile GUI reads Qt's system locale, mapped the same way
        with mock.patch.object(default_lang, 'jLocale', None), \
                mock.patch.object(QLocale, 'system', return_value=QLocale('de_AT')):
            self.assertEqual(default_lang.get_default_language(gui_name='qml'), 'de_DE')

    def test_the_log_line_names_the_locale_and_the_catalogue(self):
        with self.assertLogs('electrum.gui.default_lang', level='INFO') as logs:
            _phone_language('zh_CN_#Hans')
        self.assertIn("get_default_language: the system locale 'zh_CN_#Hans' reads the catalogue 'zh_CN'",
                      logs.output[-1])


class TestDesktopLanguageUnchanged(ElectrumTestCase):
    """the desktop GUI's default stays an exact match (the owner, 19.11: desktop is out of this milestone)"""

    def test_desktop_keeps_the_exact_match(self):
        for system_name, expected in (('de_AT', 'en_UK'), ('de_DE', 'de_DE'), ('zh_HK', 'en_UK')):
            with self.subTest(system_name), mock.patch.object(QLocale, 'system', return_value=QLocale(system_name)):
                self.assertEqual(default_lang.get_default_language(gui_name='qt'), expected)

    def test_no_gui_has_no_default(self):
        self.assertEqual(default_lang.get_default_language(gui_name=None), '')
