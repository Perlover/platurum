"""Platurum, track rtl-mirror (BR-138): which language mirrors the app and isolates its amounts, decided once at the
start of the process; the amount formatters while the app is mirrored; the log keeps plain text.

Where the expected values come from (outside the code under test): the list of languages written right to left is the
brief's (Arabic and Persian); the other catalog languages are listed by hand; the amounts are literals written by
hand from the phone's look (BR-31: groups of three digits joined by no-break spaces; BR-100: sat) with the isolate's two
characters U+2066 / U+2069 around them (plan v2 D3).

Behaviour (QEConfig and SimpleConfig in a subprocess, each language a fresh QEConfig):
- TestDirectionByLanguage: Config.layoutRightToLeft and SimpleConfig.amt_isolate are true for a start in ar_SA, fa_IR,
  and for "Default" on a phone whose locale is Arabic or Persian (the locale names Java gives, as default_lang reads
  them through jLocale, stubbed); false for every other language of the catalog, English, and "Default" on an English
  phone; a language chosen later in the run ("On next start") changes neither.
- TestAmountsWhileMirrored: format_amount_and_units and format_fee_rate give the isolate in Arabic, the plain text in
  English; the text an amount field gets (formatSatsForEditing) carries no isolate and reads back to the same amount.
- TestPlainLog: qeapp._plain_for_log drops the direction marks (and, as before, the no-break spaces between digits).
"""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RTL = ['ar_SA', 'fa_IR']
OTHERS = ['bg_BG', 'cs_CZ', 'da_DK', 'de_DE', 'el_GR', 'eo_UY', 'es_ES', 'fr_FR', 'hu_HU', 'hy_AM', 'id_ID', 'it_IT',
          'ja_JP', 'ky_KG', 'lv_LV', 'nb_NO', 'nl_NL', 'pl_PL', 'pt_BR', 'pt_PT', 'ro_RO', 'ru_RU', 'sk_SK', 'sl_SI',
          'sv_SE', 'ta_IN', 'th_TH', 'tr_TR', 'uk_UA', 'vi_VN', 'zh_CN', 'zh_TW']
LRI, PDI = '⁦', '⁩'

_SCRIPT = r'''
import json, os, sys, tempfile
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QCoreApplication
app = QCoreApplication(sys.argv[:1])
from electrum.simple_config import SimpleConfig
from electrum.gui import default_lang
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml import qeapp

class _Name:
    def __init__(self, name): self.name = name
    def toString(self): return self.name
class _JLocale:
    name = 'en_US'
    @classmethod
    def getDefault(cls): return _Name(cls.name)
default_lang.jLocale = _JLocale

tmp = tempfile.mkdtemp(prefix='rtl-')
def qe(language, phone='en_US'):
    _JLocale.name = phone
    QEConfig.instance = None
    config = SimpleConfig({'electrum_path': tempfile.mkdtemp(dir=tmp)})
    config.LOCALIZATION_LANGUAGE = language
    config.BTC_AMOUNTS_DECIMAL_POINT = 0
    return config, QEConfig(config)

args = json.loads(sys.argv[1])
out = {'chosen': {}, 'default': {}}
for lang in args['langs']:
    config, q = qe(lang)
    out['chosen'][lang] = [q.layoutRightToLeft, config.amt_isolate]
for phone in args['phones']:
    config, q = qe('', phone)
    out['default'][phone] = [q.layoutRightToLeft, config.amt_isolate]
# a language chosen later in a run that started in English: nothing changes until the next start
config, q = qe('en_UK')
q.language = 'ar_SA'
out['later'] = [config.LOCALIZATION_LANGUAGE, q.layoutRightToLeft, config.amt_isolate]
for lang in ('ar_SA', 'en_UK'):
    config, q = qe(lang)
    edit = q.formatSatsForEditing(381188)
    out['amounts_' + lang] = {
        'unit': config.format_amount_and_units(381188),
        'fee': config.format_fee_rate(12000),
        'qmlUnit': q.formatSats(381188, True),
        'edit': edit,
        'back': q.unitsToSats(edit).satsInt,
    }
out['log'] = qeapp._plain_for_log(args['logText'])
print('JSON ' + json.dumps(out, ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
'''


def _run(args):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    proc = subprocess.run([sys.executable, '-c', _SCRIPT, json.dumps(args)], cwd=ROOT, env=env, capture_output=True,
                          text=True, timeout=300)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'no result (exit {proc.returncode}):\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}')
    return json.loads(lines[-1][5:])


class _Run(unittest.TestCase):
    out = None

    @classmethod
    def setUpClass(cls):
        if _Run.out is None:
            _Run.out = _run({'langs': RTL + OTHERS + ['en_UK'],
                             'phones': ['ar_EG_#u-nu-arab', 'fa_IR', 'ar_SA', 'en_US', 'de_DE'],
                             'logText': 'دریافت شد: ⁦381 188 sat⁩ ‏Lightning'})
        cls.out = _Run.out


class TestDirectionByLanguage(_Run):

    def test_a_language_chosen_in_settings(self):
        got = self.out['chosen']
        for lang in RTL:
            self.assertEqual([True, True], got[lang], lang)
        for lang in OTHERS + ['en_UK']:
            self.assertEqual([False, False], got[lang], lang)

    def test_default_follows_the_phone(self):
        self.assertEqual({'ar_EG_#u-nu-arab': [True, True], 'fa_IR': [True, True], 'ar_SA': [True, True],
                          'en_US': [False, False], 'de_DE': [False, False]}, self.out['default'])

    def test_a_language_chosen_later_waits_for_the_next_start(self):
        self.assertEqual(['ar_SA', False, False], self.out['later'])


class TestAmountsWhileMirrored(_Run):

    def test_arabic(self):
        self.assertEqual({'unit': LRI + '381 188 sat' + PDI, 'fee': LRI + '12 sat/vB' + PDI,
                          'qmlUnit': LRI + '381 188 sat' + PDI, 'edit': '381188', 'back': 381188},
                         self.out['amounts_ar_SA'])

    def test_english_unchanged(self):
        self.assertEqual({'unit': '381 188 sat', 'fee': '12 sat/vB', 'qmlUnit': '381 188 sat',
                          'edit': '381188', 'back': 381188}, self.out['amounts_en_UK'])


class TestPlainLog(_Run):

    def test_marks_dropped(self):
        self.assertEqual('دریافت شد: 381188 sat Lightning', self.out['log'])


if __name__ == '__main__':
    unittest.main()
