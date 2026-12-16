"""Platurum, track decimal-sign (BR-383; plan v1 + edits E1-E9 of its check): the decimal sign of the amounts follows
the app's language — on a language whose sign is a comma (ru as the example) the app shows «1 840,00 RUB», «0,00 050 000
BTC», «1 234,5 sat», and a typed «12,5» is the same amount as «12.5» on en; on en nothing changes; the core and every
external format keep the dot.

Behaviour, each in a process of its own (QEConfig is one per process): the REAL QEConfig started on a SimpleConfig whose
language is set BEFORE the start (the state is produced by the real start, QEConfig.__init__), the REAL QEFX over an
FxThread whose network job is cut (its exchange is the real default one, CoinGecko; the cell fills its cache as a
download would — the quote_s style of test_qml_fiat_nan.py).
- TestTheSignOfEachLanguage (C1, V14): the sign of every app language against a table written here by hand (CLDR);
  starts on ru, de, en, ar, and on "Default" under a Russian and a C system locale. BR-618 (fix round 1): which of them
  group the thousands by the point (the table POINT_GROUP_LANGUAGES, by hand).
- TestTheSignStaysForTheProcess (E3): a process started on ru, then the language set to English (the setting's own
  setter, as «On next start» does): the shown amounts, the parse and the validator keep the comma rule — QEConfig's
  and QEFX's readers of the sign, each.
- TestTypedOnRu (C2, C3, V5, V6, V9, V20): Config.unitsToSats, the validators of the bitcoin and the fiat field.
- TestShownOnRu (C4, E1): formatSats / formatMilliSats / formatSatsForEditing / satsToUnits, the four fiat paths of
  QEFX (fiatValue and fiatValueHistoric, plain and not), «No data» and «NaN» untouched, a currency without decimals,
  satoshiValue; every shown amount parses back to itself (seeded random amounts).
- TestEnglishAsAtTheBase (C8, E7): on en (chosen, and "Default" under the C locale) the outputs equal the outputs of
  the base 173771e24 RECORDED by running the same probe on that tree (BASE_EN below); a comma typed on en is refused.
- TestExternalFormatsKeepTheDot (C9, D5): with the process started on ru — BIP21, the CLI's amount, Satoshis, Fiat,
  ccy_amount_str, util's formatters, an «address,amount» line, bolt11's amount.
- TestTheFieldOnRu (C5, E4): the REAL controls/M3AmountField.qml (the scene of test_qml_amount_units.py, started on
  ru): typed, focus out and in, a prefill by the app, an msat prefill, a unit change (edited and not), Max read-only,
  groups wider than the field; at every state the field's own text parses back (Config.unitsToSats) to the amount.
- TestTheFiatFieldOnRu (C6, V12): the REAL control with the REAL QEFX (the scene of test_qml_amount_fiat_quote.py,
  started on ru): «12,5» and «12.5» typed in the fiat field give the sats of «12.5» on en; a typed point shows the
  comma once the field is left; a text with both signs is refused.
- TestTheMissedQuoteOnRu (BR-384 K2 on ru): a quote missed while the fiat field has the focus is written, with the
  comma, when the field is left — before the field's own rewrite of a typed point.
- TestFiatShownOnRuScreens (E1): the History row (its historic branch) and the confirmation of a payment (fiatValue
  with plain=false) of test_qml_fiat_show.py, started on ru.
- TestHomeOnRu (E1, C10): the home tab of test_qml_home_fiat_tiles.py, started on ru: the fiat of both parts, and the
  texts of its hidden probes of the «≈» lines (the worst case it measures the card's grid by).

Expected values: literals computed by hand (the amounts and a MADE-UP rate below); the en outputs are a recorded
response of the base (BASE_EN, the sha in its name). No cell reads a product file as text.
"""
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NB = ' '

# the app's languages whose decimal sign is the comma (CLDR), written here by hand; every other app language: the point
COMMA_LANGUAGES = {'bg_BG', 'cs_CZ', 'da_DK', 'de_DE', 'el_GR', 'eo_UY', 'es_ES', 'fr_FR', 'hu_HU', 'hy_AM', 'id_ID',
                   'it_IT', 'ky_KG', 'lv_LV', 'nb_NO', 'nl_NL', 'pl_PL', 'pt_BR', 'pt_PT', 'ro_RO', 'ru_RU', 'sk_SK',
                   'sl_SI', 'sv_SE', 'tr_TR', 'uk_UA', 'vi_VN'}
POINT_LANGUAGES = {'ar_SA', 'en_UK', 'fa_IR', 'ja_JP', 'ta_IN', 'th_TH', 'zh_CN', 'zh_TW'}
# BR-618 (track amount-btc, fix round 1, review A F3): the comma languages whose thousands are grouped by the POINT
# (CLDR, by hand) — the others group by a space (a no-break or narrow one)
POINT_GROUP_LANGUAGES = {'da_DK', 'de_DE', 'el_GR', 'es_ES', 'id_ID', 'it_IT', 'nl_NL', 'pt_BR', 'ro_RO', 'sl_SI',
                         'tr_TR', 'vi_VN'}

RATE = '9200000'         # made-up RUB per bitcoin: 20 000 sat = 0.0002 BTC = 1840.00 RUB
HIST_RATE = '9000000'    # made-up RUB per bitcoin on HIST_DAY: 20 000 sat = 1800.00 RUB
HIST_DAY = '2026-01-15'
JPY_RATE = '14000000'    # made-up JPY per bitcoin: 20 000 sat = 2800 JPY (no decimals)

_PROBE = r'''
import json, os, sys, tempfile, time
from datetime import datetime
from decimal import Decimal
sys.path.insert(0, sys.argv[1])
args = json.loads(open(sys.argv[2], encoding='utf-8').read())
from PyQt6.QtGui import QGuiApplication, QRegularExpressionValidator
app = QGuiApplication(sys.argv[:1])
from electrum import SimpleConfig
from electrum.exchange_rate import FxThread, CoinGecko
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qefx import QEFX
from electrum.gui.qml.qetypes import QEAmount

config = SimpleConfig({'electrum_path': tempfile.mkdtemp(prefix='electrum-unittest-decimal-sign-')})
if args.get('language'):
    config.LOCALIZATION_LANGUAGE = args['language']
config.FX_USE_EXCHANGE_RATE = True
config.FX_CURRENCY = 'RUB'
q = QEConfig(config)

class StandFxThread(FxThread):
    """FxThread without its network job and its disk cache; every rate and value method is FxThread's own"""
    def __init__(self, config):
        self.config = config
        self.ccy = self.get_currency()
        self.history_used_spot = False
        self.exchange = CoinGecko(lambda **_k: None, lambda: None)
    def trigger_update(self):
        pass
    def on_quotes(self, *, received_new_data=False):
        pass

fx = StandFxThread(config)
qefx = QEFX(fx, config, is_android=False)
STATE = {0: 'Invalid', 1: 'Intermediate', 2: 'Acceptable'}

def regex(which):
    return {'btc': lambda: q.btcAmountRegex, 'msat': lambda: q.btcAmountRegexMsat,
            'fiat': lambda: qefx.fiatAmountRegex}[which]()

def day(d):
    return str(int(datetime.strptime(d + ' 12:00', '%Y-%m-%d %H:%M').timestamp()))

def external():
    from electrum import util, commands
    from electrum.bip21 import create_bip21_uri
    from electrum.bolt11 import shorten_amount
    from electrum.payment_identifier import PaymentIdentifier
    pi = PaymentIdentifier(None, '')
    pi.config = config
    addr = 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq'
    return {
        'flag': config.amt_decimal_sign,
        'bip21': create_bip21_uri(addr, 50000, 'tea'),
        'plain': util.format_satoshis_plain(50000),
        'satoshis': util.format_satoshis(50000),
        'satoshisSep': util.format_satoshis(123456789, add_thousands_sep=True),
        'grouped': util.format_satoshis_grouped(150000000, decimal_point=8),
        'Satoshis': str(util.Satoshis(50000)),
        'cli': commands.format_satoshis(50000),
        'ccy': fx.ccy_amount_str(Decimal('1840'), add_thousands_sep=True),
        'Fiat': str(util.Fiat(Decimal('1840'), 'RUB')),
        'line': pi.parse_address_and_amount(addr + ', 0.0005').value,
        'bolt11': shorten_amount(Decimal('0.0005')),
    }

out = {}
for op in args['ops']:
    key, name, rest = op[0], op[1], op[2:]
    if name == 'sign':
        out[key] = [q.decimalSign, config.amt_decimal_sign]
    elif name == 'signOf':
        from electrum.gui.qml.qeconfig import decimal_sign_of
        from electrum.i18n import languages
        out[key] = {code: decimal_sign_of(code) for code in languages if code}
    elif name == 'pointGroupsOf':   # BR-618 (fix round 1, review A F3)
        from electrum.gui.qml.qeconfig import thousands_point_of
        from electrum.i18n import languages
        out[key] = {code: thousands_point_of(code) for code in languages if code}
    elif name == 'setLanguage':
        q.language = rest[0]
        out[key] = config.LOCALIZATION_LANGUAGE
    elif name == 'unit':
        config.BTC_AMOUNTS_DECIMAL_POINT = rest[0]
    elif name == 'validate':
        v = QRegularExpressionValidator(regex(rest[0]))
        out[key] = STATE[v.validate(rest[1], len(rest[1]))[0].value]
    elif name == 'pattern':
        out[key] = regex(rest[0]).pattern()
    elif name == 'parse':
        a = q.unitsToSats(rest[0])
        out[key] = [a.satsInt, a.msatsInt, a.isEmpty]
    elif name == 'units':
        out[key] = q.satsToUnits(rest[0])
    elif name == 'fmt':
        fn, v = rest
        if fn == 'formatSats':
            out[key] = q.formatSats(v)
        elif fn == 'formatSatsUnit':
            out[key] = q.formatSats(v, True)
        elif fn == 'formatMilliSats':
            out[key] = q.formatMilliSats(QEAmount(amount_msat=v))
        elif fn == 'formatSatsForEditing':
            out[key] = q.formatSatsForEditing(v)
    elif name == 'quote':
        ccy, rate = rest
        config.FX_CURRENCY = ccy
        fx.ccy = ccy
        fx.exchange._quotes = {ccy: Decimal(rate)}
        fx.exchange._quotes_timestamp = time.time()
    elif name == 'noQuote':
        fx.exchange._quotes = {}
    elif name == 'history':
        fx.exchange._history = {rest[0]: {rest[1]: rest[2]}}
    elif name == 'fiat':
        out[key] = qefx.fiatValue(str(rest[0]), rest[1])
    elif name == 'fiatHist':
        out[key] = qefx.fiatValueHistoric(str(rest[0]), day(rest[1]), rest[2])
    elif name == 'sv':
        out[key] = qefx.satoshiValue(rest[0])
    elif name == 'roundtrip':
        dp, msat, amounts = rest
        config.BTC_AMOUNTS_DECIMAL_POINT = dp
        bad = []
        for x in amounts:
            if msat:
                text = q.formatMilliSats(QEAmount(amount_msat=x))
                got = q.unitsToSats(text).msatsInt
            else:
                text = q.formatSats(x)
                got = q.unitsToSats(text).satsInt
            edit = q.formatSatsForEditing(x // 1000 if msat else x)
            got_edit = q.unitsToSats(edit).satsInt
            if got != x or got_edit != (x // 1000 if msat else x):
                bad.append([x, text, got, edit, got_edit])
        out[key] = bad
    elif name == 'external':
        out[key] = external()
    else:
        raise Exception('unknown op %r' % name)
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''


def probe(ops, language=None, root=ROOT, lang_env=None):
    """runs `ops` in a fresh process: QEConfig started with `language` (None: "Default"), `lang_env` as LANG/LC_ALL"""
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as f:
        json.dump({'language': language, 'ops': ops}, f)
    try:
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        if lang_env:
            env.update(LANG=lang_env, LC_ALL=lang_env)
        proc = subprocess.run([sys.executable, '-c', _PROBE, root, f.name], capture_output=True, text=True, env=env,
                              timeout=300, cwd=root)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'probe failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
    return json.loads(lines[-1][5:])


# --- C1, E3 ----------------------------------------------------------------------------------------------------------

class TestTheSignOfEachLanguage(unittest.TestCase):

    def test_every_app_language(self):
        got = probe([['all', 'signOf']], language='en_UK')['all']
        want = {**{c: ',' for c in COMMA_LANGUAGES}, **{c: '.' for c in POINT_LANGUAGES}}
        self.assertEqual(want, got)

    def test_the_point_groups_of_every_app_language(self):
        # BR-618 (fix round 1, review A F3): which languages group the thousands by the point (the sat field then reads
        # a point as the decimal sign only after a whole part 0 or none) — against the table written here by hand
        got = probe([['all', 'pointGroupsOf']], language='en_UK')['all']
        want = {c: c in POINT_GROUP_LANGUAGES for c in COMMA_LANGUAGES | POINT_LANGUAGES}
        self.assertEqual(want, got)

    def test_the_start_decides(self):
        got = {lang: probe([['s', 'sign']], language=lang)['s'] for lang in ('ru_RU', 'de_DE', 'en_UK', 'ar_SA')}
        self.assertEqual({'ru_RU': [',', ','], 'de_DE': [',', ','], 'en_UK': ['.', '.'], 'ar_SA': ['.', '.']}, got)

    def test_default_follows_the_system_language(self):
        ru = probe([['s', 'sign']], lang_env='ru_RU.UTF-8')['s']
        c = probe([['s', 'sign']], lang_env='C.UTF-8')['s']
        self.assertEqual(([',', ','], ['.', '.']), (ru, c))


class TestTheSignStaysForTheProcess(unittest.TestCase):
    """E3: the language set later («On next start», the setter calls set_language live) changes nothing of the sign —
    the shown amounts, the parse and the validator of the process keep the rule of its start. Each reader of the sign
    on its own (reviews A1 = B1): QEConfig's (the sign, formatSats, unitsToSats, the bitcoin validator; satsToUnits)
    and QEFX's (fiatValue plain and not, the fiat validator, satoshiValue)"""

    @classmethod
    def setUpClass(cls):
        # the readers the first cell below does not call, in a process of their own: started on ru, then English set
        cls.later = probe([['lang', 'setLanguage', 'en_UK'], ['u', 'unit', 8], ['units', 'units', 50000],
                           ['q', 'quote', 'RUB', RATE], ['fiat plain', 'fiat', 20000, True],
                           ['fiat', 'fiat', 20000, False], ['fiat valid', 'validate', 'fiat', '12,5'],
                           ['sv', 'sv', '12,5']], language='ru_RU')

    def test_after_english_is_chosen(self):
        got = probe([['lang', 'setLanguage', 'en_UK'], ['s', 'sign'], ['u', 'unit', 8],
                     ['shown', 'fmt', 'formatSats', 50000], ['parsed', 'parse', '0,0005'],
                     ['valid', 'validate', 'btc', '0,0005']], language='ru_RU')
        self.assertEqual({'lang': 'en_UK', 's': [',', ','], 'shown': '0,00' + NB + '050' + NB + '000',
                          'parsed': [50000, 50000000, False], 'valid': 'Acceptable'}, got)

    def test_the_bitcoin_text_written_into_a_field(self):
        # satsToUnits (what the fiat field writes into the bitcoin field): 50 000 sat in BTC = 0.0005, with the comma
        self.assertEqual(('en_UK', '0,0005'), (self.later['lang'], self.later['units']))

    def test_the_fiat_shown_typed_and_validated(self):
        # QEFX: 20 000 sat at 9 200 000 RUB/BTC = 1840.00 (plain: no thousands sign; not plain: an ASCII space);
        # 12.5 RUB: 12.5 / 9 200 000 x 10^8 = 135.87 -> 136 sat
        got = {k: self.later[k] for k in ('lang', 'fiat plain', 'fiat', 'fiat valid', 'sv')}
        self.assertEqual({'lang': 'en_UK', 'fiat plain': '1840,00', 'fiat': '1 840,00', 'fiat valid': 'Acceptable',
                          'sv': '136'}, got)


# --- C2, C3, V20 -----------------------------------------------------------------------------------------------------

class TestTypedOnRu(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        btc = [['u8', 'unit', 8]] + [[t, 'parse', t] for t in (
            '12,5', '12.5', '0,0005', '0.0005', '12,', ',5', '1,840.00', '1.840,00', '1,2,3', '1e5', '-1', ',', '')]
        sat = [['u0', 'unit', 0], ['sat 1' + NB + '234,5', 'parse', '1' + NB + '234,5'],
               ['sat 20 000', 'parse', '20 000']]
        valid = [['u8b', 'unit', 8]] + [['btc ' + t, 'validate', 'btc', t] for t in (
            '0,0005', '12.5', '12,', '1,840.00', '1,,5', '1.2.3', '0,000000001')]
        valid += [['u0b', 'unit', 0]] + [['msat ' + t, 'validate', 'msat', t] for t in (
            '1' + NB + '234,5', '1234.567', '1234,5678', '1234,5')]
        valid += [['q', 'quote', 'RUB', RATE]] + [['fiat ' + t, 'validate', 'fiat', t] for t in (
            '12,5', '12.5', '12,55', '12,555', '1,840.00')]
        cls.ru = probe(btc + sat + valid, language='ru_RU')
        cls.de = probe([['u8', 'unit', 8], ['1.840', 'parse', '1.840'], ['1,840', 'parse', '1,840']],
                       language='de_DE')

    def test_the_parse(self):
        empty = [0, 0, True]
        got = {k: self.ru[k] for k in ('12,5', '12.5', '0,0005', '0.0005', '12,', ',5', '1,840.00', '1.840,00',
                                       '1,2,3', '1e5', '-1', ',', '')}
        self.assertEqual({'12,5': [1250000000, 1250000000000, False], '12.5': [1250000000, 1250000000000, False],
                          '0,0005': [50000, 50000000, False], '0.0005': [50000, 50000000, False],
                          '12,': [1200000000, 1200000000000, False], ',5': [50000000, 50000000000, False],
                          '1,840.00': empty, '1.840,00': empty, '1,2,3': empty, '1e5': empty, '-1': empty, ',': empty,
                          '': empty}, got)

    def test_the_parse_in_sat_with_msat(self):
        self.assertEqual(([1234, 1234500, False], [20000, 20000000, False]),
                         (self.ru['sat 1' + NB + '234,5'], self.ru['sat 20 000']))

    def test_the_validators(self):
        got = {k: v for k, v in self.ru.items() if k.split(' ')[0] in ('btc', 'msat', 'fiat')}
        self.assertEqual({'btc 0,0005': 'Acceptable', 'btc 12.5': 'Acceptable', 'btc 12,': 'Acceptable',
                          'btc 1,840.00': 'Invalid', 'btc 1,,5': 'Invalid', 'btc 1.2.3': 'Invalid',
                          'btc 0,000000001': 'Invalid',
                          'msat 1' + NB + '234,5': 'Acceptable', 'msat 1234.567': 'Acceptable',
                          'msat 1234,5678': 'Invalid', 'msat 1234,5': 'Acceptable',
                          'fiat 12,5': 'Acceptable', 'fiat 12.5': 'Acceptable', 'fiat 12,55': 'Acceptable',
                          'fiat 12,555': 'Invalid', 'fiat 1,840.00': 'Invalid'}, got)

    def test_a_point_is_decimal_on_de_too(self):
        # V20, the decided rule (plan D3): on a language whose thousands sign is a point, «1.840» is 1.84 — never 1840
        self.assertEqual({'1.840': [184000000, 184000000000, False], '1,840': [184000000, 184000000000, False]},
                         {k: self.de[k] for k in ('1.840', '1,840')})


# --- C4, E1 ----------------------------------------------------------------------------------------------------------

class TestShownOnRu(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        ops = [['u8', 'unit', 8],
               ['btc 50000', 'fmt', 'formatSats', 50000], ['btc 150000000', 'fmt', 'formatSats', 150000000],
               ['btc unit', 'fmt', 'formatSatsUnit', 50000], ['btc edit', 'fmt', 'formatSatsForEditing', 50000],
               ['btc edit whole', 'fmt', 'formatSatsForEditing', 100000000], ['btc units', 'units', 50000],
               ['btc msat', 'fmt', 'formatMilliSats', 50000500],
               ['u0', 'unit', 0],
               ['sat msat', 'fmt', 'formatMilliSats', 1234500], ['sat 20000', 'fmt', 'formatSats', 20000],
               ['sat whole msat', 'fmt', 'formatMilliSats', 1234000],
               ['sat edit', 'fmt', 'formatSatsForEditing', 20000],
               ['sat units', 'units', 20000],
               ['none', 'noQuote'], ['fiat nan plain', 'fiat', 20000, True], ['fiat nan', 'fiat', 20000, False],
               ['q', 'quote', 'RUB', RATE], ['h', 'history', 'RUB', HIST_DAY, HIST_RATE],
               ['fiat plain', 'fiat', 20000, True], ['fiat', 'fiat', 20000, False],
               ['fiat neg', 'fiat', -20000, False],
               ['hist plain', 'fiatHist', 20000, HIST_DAY, True], ['hist', 'fiatHist', 20000, HIST_DAY, False],
               ['hist none', 'fiatHist', 20000, '2020-01-01', False],
               ['sv 12,5', 'sv', '12,5'], ['sv 12.5', 'sv', '12.5'], ['sv 12,', 'sv', '12,'],
               ['sv mixed', 'sv', '1,840.00'], ['sv exp', 'sv', '1e3'],
               ['qj', 'quote', 'JPY', JPY_RATE], ['jpy plain', 'fiat', 20000, True], ['jpy', 'fiat', 20000, False]]
        cls.ru = probe(ops, language='ru_RU')
        cls.en = probe([['q', 'quote', 'RUB', RATE], ['sv 12.5', 'sv', '12.5']], language='en_UK')
        rnd = random.Random(383)
        sats = [1, 9, 10, 999, 1000, 50000, 99999999, 100000000, 123456789, 2100000000000000]
        sats += [rnd.randrange(1, 21 * 10 ** 14) for _ in range(150)]
        msats = [1, 500, 1000, 1234500, 99999999999, 100000000500]
        msats += [rnd.randrange(1, 21 * 10 ** 17) for _ in range(150)]
        cls.back = probe([['btc', 'roundtrip', 8, False, sats], ['sat', 'roundtrip', 0, False, sats],
                          ['btc msat', 'roundtrip', 8, True, msats], ['sat msat', 'roundtrip', 0, True, msats]],
                         language='ru_RU')

    def test_bitcoin_and_sat(self):
        got = {k: v for k, v in self.ru.items() if k.split(' ')[0] in ('btc', 'sat')}
        self.assertEqual({'btc 50000': '0,00' + NB + '050' + NB + '000',
                          'btc 150000000': '1,50' + NB + '000' + NB + '000',
                          'btc unit': '0,00' + NB + '050' + NB + '000 BTC',
                          'btc edit': '0,0005', 'btc edit whole': '1,', 'btc units': '0,0005',
                          'btc msat': '0,00' + NB + '050' + NB + '000' + NB + '500',
                          'sat msat': '1' + NB + '234,5', 'sat 20000': '20' + NB + '000',
                          'sat whole msat': '1' + NB + '234',
                          'sat edit': '20000', 'sat units': '20000'}, got)

    def test_the_four_fiat_paths(self):
        # E1: fiatValue and fiatValueHistoric, plain (no thousands sign) and not (an ASCII space); 20 000 sat at
        # 9 200 000 RUB/BTC = 1840.00, at 9 000 000 = 1800.00
        got = {k: self.ru[k] for k in ('fiat plain', 'fiat', 'fiat neg', 'hist plain', 'hist')}
        self.assertEqual({'fiat plain': '1840,00', 'fiat': '1 840,00', 'fiat neg': '-1 840,00',
                          'hist plain': '1800,00', 'hist': '1 800,00'}, got)

    def test_placeholders_and_a_currency_without_decimals_are_untouched(self):
        got = {k: self.ru[k] for k in ('fiat nan plain', 'fiat nan', 'hist none', 'jpy plain', 'jpy')}
        self.assertEqual({'fiat nan plain': 'NaN', 'fiat nan': 'No data', 'hist none': 'No data',
                          'jpy plain': '2800', 'jpy': '2 800'}, got)

    def test_typed_fiat_gives_the_sats_of_en(self):
        # 12.5 RUB at 9 200 000 RUB/BTC: 12.5 / 9 200 000 x 10^8 = 135.87 -> 136 sat; 12 RUB: 130.43 -> 130 sat
        got = {k: self.ru[k] for k in ('sv 12,5', 'sv 12.5', 'sv 12,', 'sv mixed', 'sv exp')}
        self.assertEqual(({'sv 12,5': '136', 'sv 12.5': '136', 'sv 12,': '130', 'sv mixed': '', 'sv exp': ''}, '136'),
                         (got, self.en['sv 12.5']))

    def test_every_shown_amount_parses_back(self):
        self.assertEqual({'btc': [], 'sat': [], 'btc msat': [], 'sat msat': []}, self.back)


# --- C8, E7 ----------------------------------------------------------------------------------------------------------

# the probe's en ops, and their outputs RECORDED at 173771e24 (the base of the track: the same probe run on a tree of
# that commit, `git archive 173771e24`, language en_UK; and "Default" under the C locale gave the same)
EN_OPS = [
    ['p btc8', 'unit', 8], ['pattern btc8', 'pattern', 'btc'], ['pattern msat8', 'pattern', 'msat'],
    ['p btc0', 'unit', 0], ['pattern btc0', 'pattern', 'btc'], ['pattern msat0', 'pattern', 'msat'],
    ['q', 'quote', 'RUB', RATE], ['h', 'history', 'RUB', HIST_DAY, HIST_RATE],
    ['pattern fiat', 'pattern', 'fiat'],
    ['u8', 'unit', 8],
    ['f 50000', 'fmt', 'formatSats', 50000], ['f 150000000', 'fmt', 'formatSats', 150000000],
    ['fu 50000', 'fmt', 'formatSatsUnit', 50000], ['fe 50000', 'fmt', 'formatSatsForEditing', 50000],
    ['fe 100000000', 'fmt', 'formatSatsForEditing', 100000000], ['fm 50000500', 'fmt', 'formatMilliSats', 50000500],
    ['units 50000', 'units', 50000], ['parse 0.0005', 'parse', '0.0005'], ['parse 12.5', 'parse', '12.5'],
    ['parse 12,5', 'parse', '12,5'], ['parse 1,840.00', 'parse', '1,840.00'],
    ['valid 0.0005', 'validate', 'btc', '0.0005'], ['valid 0,0005', 'validate', 'btc', '0,0005'],
    ['valid 12,5', 'validate', 'btc', '12,5'],
    ['fiat valid 12.5', 'validate', 'fiat', '12.5'], ['fiat valid 12,5', 'validate', 'fiat', '12,5'],
    ['u0', 'unit', 0],
    ['f 20000', 'fmt', 'formatSats', 20000], ['fm 1234500', 'fmt', 'formatMilliSats', 1234500],
    ['fe 20000', 'fmt', 'formatSatsForEditing', 20000], ['units 20000', 'units', 20000],
    ['parse 1 234.5', 'parse', '1' + NB + '234.5'],
    ['fiat plain', 'fiat', 20000, True], ['fiat', 'fiat', 20000, False],
    ['hist plain', 'fiatHist', 20000, HIST_DAY, True], ['hist', 'fiatHist', 20000, HIST_DAY, False],
    ['sv 12.5', 'sv', '12.5'], ['sv 12,5', 'sv', '12,5'], ['sv 1e3', 'sv', '1e3'],
    ['none', 'noQuote'], ['fiat nan', 'fiat', 20000, False],
]
# recorded 09.12.2026 by this probe on `git archive 173771e24` (en_UK; "Default" under C.UTF-8 gave the same)
BASE_EN_173771E24 = {'f 150000000': '1.50\xa0000\xa0000',
                     'f 20000': '20\xa0000',
                     'f 50000': '0.00\xa0050\xa0000',
                     'fe 100000000': '1.',
                     'fe 20000': '20000',
                     'fe 50000': '0.0005',
                     'fiat': '1 840.00',
                     'fiat nan': 'No data',
                     'fiat plain': '1840.00',
                     'fiat valid 12,5': 'Invalid',
                     'fiat valid 12.5': 'Acceptable',
                     'fm 1234500': '1\xa0234.5',
                     'fm 50000500': '0.00\xa0050\xa0000\xa0500',
                     'fu 50000': '0.00\xa0050\xa0000 BTC',
                     'hist': '1 800.00',
                     'hist plain': '1800.00',
                     'parse 0.0005': [50000, 50000000, False],
                     'parse 1 234.5': [1234, 1234500, False],
                     'parse 1,840.00': [0, 0, True],
                     'parse 12,5': [0, 0, True],
                     'parse 12.5': [1250000000, 1250000000000, False],
                     'pattern btc0': '^(?:[0-9](?:[\\x{0020}\\x{00a0}\\x{202f}\\x{2009}](?=[0-9]))?){0,16}$',
                     'pattern btc8': '^(?:[0-9](?:[\\x{0020}\\x{00a0}\\x{202f}\\x{2009}](?=[0-9]))?){0,8}'
                         '(\\.(?:[0-9](?:[\\x{0020}\\x{00a0}\\x{202f}\\x{2009}](?=[0-9]))?){0,8})?$',
                     'pattern fiat': '[0-9]*\\.[0-9]{0,2}',
                     'pattern msat0': '^(?:[0-9](?:[\\x{0020}\\x{00a0}\\x{202f}\\x{2009}](?=[0-9]))?){0,16}'
                         '(\\.(?:[0-9](?:[\\x{0020}\\x{00a0}\\x{202f}\\x{2009}](?=[0-9]))?){0,3})?$',
                     'pattern msat8': '^(?:[0-9](?:[\\x{0020}\\x{00a0}\\x{202f}\\x{2009}](?=[0-9]))?){0,8}'
                         '(\\.(?:[0-9](?:[\\x{0020}\\x{00a0}\\x{202f}\\x{2009}](?=[0-9]))?){0,11})?$',
                     'sv 12,5': '',
                     'sv 12.5': '136',
                     'sv 1e3': '10870',
                     'units 20000': '20000',
                     'units 50000': '0.0005',
                     'valid 0,0005': 'Invalid',
                     'valid 0.0005': 'Acceptable',
                     'valid 12,5': 'Invalid'}


class TestEnglishAsAtTheBase(unittest.TestCase):

    def test_chosen_english(self):
        self.assertEqual(BASE_EN_173771E24, probe(EN_OPS, language='en_UK'))

    def test_default_under_the_c_locale(self):
        self.assertEqual(BASE_EN_173771E24, probe(EN_OPS, lang_env='C.UTF-8'))

    def test_a_comma_is_refused_on_en(self):
        # E7, a guard of the RECORDING (it runs no product code; review B3): the recorded base refuses a comma on en in
        # each of its readers, and the two cells above hold this tree's en to that recording; a recording made again on
        # a tree whose comma gate leaked to en (an English «1,234» read as 1.234) fails here
        b = BASE_EN_173771E24
        self.assertEqual(([0, 0, True], [0, 0, True], 'Invalid', 'Invalid', 'Invalid', ''),
                         (b['parse 12,5'], b['parse 1,840.00'], b['valid 0,0005'], b['valid 12,5'],
                          b['fiat valid 12,5'], b['sv 12,5']))


# --- C9 --------------------------------------------------------------------------------------------------------------

class TestExternalFormatsKeepTheDot(unittest.TestCase):

    def test_with_the_process_started_on_ru(self):
        got = probe([['u8', 'unit', 8], ['q', 'quote', 'RUB', RATE], ['x', 'external']], language='ru_RU')['x']
        self.assertEqual({'flag': ',',
                          'bip21': 'bitcoin:bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq?amount=0.0005&message=tea',
                          'plain': '0.0005', 'satoshis': '0.0005', 'satoshisSep': '1.234 567 89',
                          'grouped': '1.50' + NB + '000' + NB + '000', 'Satoshis': '0.0005', 'cli': '0.0005',
                          'ccy': '1 840.00', 'Fiat': '1840.00', 'line': 50000, 'bolt11': '500u'}, got)


# --- C5, E4: the bitcoin field --------------------------------------------------------------------------------------

S = ['state']


class TestTheFieldOnRu(unittest.TestCase):
    """the REAL M3AmountField started on ru; every state carries `parsed`: Config.unitsToSats of the text the field
    shows (E4 — the money paths, InvoicePage and the request, re-parse the TEXT)"""

    @classmethod
    def setUpClass(cls):
        from .test_qml_amount_units import _fields
        ru = dict(language='ru_RU')
        sc = {
            # p1: typed with the comma, out (groups), the cursor after «5», back in (plain, the cursor on that digit)
            'typed': dict(ru, unit='BTC', steps=[['focus'], ['insert', '0,0005'], S, ['blur'], S, ['cursor', 7],
                                                 ['focus'], S]),
            # p2: typed with the point
            'point': dict(ru, unit='BTC', steps=[['focus'], ['insert', '0.0005'], S, ['blur'], S]),
            # p3 / p6: the app's text (formatSatsForEditing), and as Max writes it (read-only)
            'prefill': dict(ru, unit='BTC', prefill='0,0005', steps=[S]),
            'max': dict(ru, unit='BTC', steps=[['set', '0,0005'], ['readOnly', True], S]),
            # p4: an msat amount written by the app (InvoicePage: formatMilliSats), in and out
            'msat': dict(ru, unit='sat', msat=True, steps=[['set', '1' + NB + '234,5'], S, ['focus'], S, ['blur'], S]),
            # p5: a unit change, not edited and edited
            'unit': dict(ru, unit='sat', steps=[['set', '50000'], ['unit', 'BTC'], S, ['unit', 'sat'], S]),
            'unitEdited': dict(ru, unit='sat', steps=[['focus'], ['insert', '50000'], ['unit', 'BTC'], S]),
            # p7: x3 in the page column, an msat amount whose groups do not fit: plain digits with the fraction
            'wide': dict(ru, unit='sat', msat=True, setting=150, system=2.0, column=328,
                         steps=[['set', '1234567,891'], S]),
            # pasting: the language's sign, the point, the groups; both signs refused
            'pasteComma': dict(ru, unit='BTC', steps=[['focus'], ['clip', '0,00 020 000'], ['paste'], S]),
            'pastePoint': dict(ru, unit='BTC', steps=[['focus'], ['clip', '0.0002'], ['paste'], S]),
            'pasteMixed': dict(ru, unit='BTC', steps=[['focus'], ['clip', '1,840.00'], ['paste'], S]),
        }
        cls.out = _fields(sc)

    def seen(self, name):
        return [(st['text'], st['sats'], st['msats'], st['parsed']) for st in self.out[name]]

    def test_typed_with_the_comma(self):
        a = [50000, 50000000]
        self.assertEqual([('0,0005', 50000, 50000000, a), ('0,00' + NB + '050' + NB + '000', 50000, 50000000, a),
                          ('0,00050000', 50000, 50000000, a)], self.seen('typed'))
        self.assertEqual(6, self.out['typed'][2]['cursor'])   # after «0,0005»: the comma counted, as the point is

    def test_typed_with_the_point(self):
        a = [50000, 50000000]
        self.assertEqual([('0.0005', 50000, 50000000, a), ('0,00' + NB + '050' + NB + '000', 50000, 50000000, a)],
                         self.seen('point'))

    def test_written_by_the_app(self):
        a = [50000, 50000000]
        shown = ('0,00' + NB + '050' + NB + '000', 50000, 50000000, a)
        self.assertEqual(([shown], [shown]), (self.seen('prefill'), self.seen('max')))

    def test_an_msat_amount_in_and_out(self):
        a = [1234, 1234500]
        self.assertEqual([('1' + NB + '234,5', 1234, 1234500, a), ('1234,5', 1234, 1234500, a),
                          ('1' + NB + '234,5', 1234, 1234500, a)], self.seen('msat'))

    def test_a_unit_change(self):
        self.assertEqual([('0,00' + NB + '050' + NB + '000', 50000, 50000000, [50000, 50000000]),
                          ('50' + NB + '000', 50000, 50000000, [50000, 50000000])], self.seen('unit'))
        self.assertEqual([('0,00050000', 50000, 50000000, [50000, 50000000])], self.seen('unitEdited'))

    def test_groups_wider_than_the_field(self):
        (st,) = self.out['wide']
        self.assertEqual((3, '1234567,891', 1234567891, [1234567, 1234567891]),
                         (st['textScale'], st['text'], st['msats'], st['parsed']))

    def test_pasted(self):
        self.assertEqual({'pasteComma': [('0,00020000', 20000, 20000000, [20000, 20000000])],
                          'pastePoint': [('0.0002', 20000, 20000000, [20000, 20000000])],
                          'pasteMixed': [('', 0, 0, [0, 0])]},
                         {k: self.seen(k) for k in ('pasteComma', 'pastePoint', 'pasteMixed')})


# --- C6, V12: the fiat field with the real QEFX -----------------------------------------------------------------------

class TestTheFiatFieldOnRu(unittest.TestCase):
    """12.5 RUB at 9 200 000 RUB/BTC: 12.5 / 9 200 000 x 10^8 = 135.87 -> 136 sat (the field's unit: sat)"""

    @classmethod
    def setUpClass(cls):
        from .test_qml_amount_fiat_quote import field

        def typed(t):
            return [['quote', RATE], ['click', 'fiat'], ['type', t], ['measure', 'typed'], ['click', 'btc'],
                    ['measure', 'left']]
        cls.comma = field(typed('12,5'), ccy='RUB', language='ru_RU')[1]
        cls.point = field(typed('12.5'), ccy='RUB', language='ru_RU')[1]
        cls.en = field(typed('12.5'), ccy='RUB')[1]
        texts = sorted({s['btc'] for run in (cls.comma, cls.point) for s in run.values()})
        cls.parsed = probe([['u0', 'unit', 0]] + [[t, 'parse', t] for t in texts], language='ru_RU')

    @staticmethod
    def seen(steps):
        return {n: (s['fiat'], s['sats'], s['fiatFocus'], s['btc']) for n, s in steps.items()}

    def test_the_comma_typed(self):
        self.assertEqual({'typed': ('12,5', 136, True, '136'), 'left': ('12,5', 136, False, '136')},
                         self.seen(self.comma))

    def test_the_point_typed_shows_the_comma_once_left(self):
        self.assertEqual({'typed': ('12.5', 136, True, '136'), 'left': ('12,5', 136, False, '136')},
                         self.seen(self.point))

    def test_the_same_sats_as_en(self):
        self.assertEqual({'typed': ('12.5', 136, True, '136'), 'left': ('12.5', 136, False, '136')},
                         self.seen(self.en))

    def test_the_bitcoin_text_parses_back(self):
        self.assertEqual({'136': [136, 136000, False]}, {k: v for k, v in self.parsed.items() if k != 'u0'})


class TestTheMissedQuoteOnRu(unittest.TestCase):
    """review B2: K2 of test_qml_amount_fiat_quote.py (BR-384: a quote missed while the fiat field has the focus is
    written when the field loses it) started on ru, where the field's own focus-out branch of this track (a typed point
    shown as the comma) is due at the same moment: a figure typed with the point, a quote, the field left"""

    @classmethod
    def setUpClass(cls):
        from .test_qml_amount_fiat_quote import field
        cls.s = field([['quote', '100000'], ['click', 'fiat'], ['type', '1.2'], ['measure', 'typed'],
                       ['quote', '100400'], ['measure', 'quote'], ['click', 'btc'], ['measure', 'left']],
                      ccy='USD', language='ru_RU')[1]

    def test_the_quote_is_written_with_the_comma_when_the_field_is_left(self):
        # 1.2 USD at 100 000 USD/BTC = 1200 sat; at 100 400: 1200 x 100 400 / 10^8 = 1.2048 -> «1,20»
        got = {n: (self.s[n]['fiat'], self.s[n]['sats'], self.s[n]['fiatFocus']) for n in ('typed', 'quote', 'left')}
        self.assertEqual({'typed': ('1.2', 1200, True), 'quote': ('1.2', 1200, True), 'left': ('1,20', 1200, False)},
                         got)


# --- E1: the fiat a person sees on the screens ------------------------------------------------------------------------

def _figures(texts):
    """the fiat figures among [text, x, y]: a number with two decimals after a comma or a point (a code may follow)"""
    return [t for t, _x, _y in texts if re.fullmatch(r'[+-]?[0-9][0-9 ]*[.,][0-9]{2}( CZK)?', t)]


class TestFiatShownOnRuScreens(unittest.TestCase):
    """the History row (its historic branch: rows 1 and 3; the current-rate branch: row 2) and the confirmation
    (fiatValue, plain=false) of test_qml_fiat_show.py, started on ru: 150 000 sat at 2 000 000 CZK/BTC = 3000.00"""

    @classmethod
    def setUpClass(cls):
        import time
        from .test_qml_fiat_show import _run_light, _SCENE_HISTORY, _SCENE_CONFIRM, SATS
        now = int(time.time())
        rows = [dict(label='Sent an hour ago', sats=-SATS, ts=now - 3600, date='today', conf=6, section='today'),
                dict(label='Sent, unconfirmed', sats=-SATS, ts=0, date='', conf=0, section='mempool'),
                dict(label='Sent', sats=-SATS, ts=now - 3600, date='2025-03-10 12:00', conf=6, section='older')]
        cls.history = _run_light('history', _SCENE_HISTORY, arm=[-SATS, True], rows=rows, historic=True,
                                 language='ru_RU')
        cls.confirm = _run_light('confirm', _SCENE_CONFIRM, arm=[SATS, False], valid=True, language='ru_RU')

    def test_the_history_rows(self):
        steps = {s['name']: s['state'] for s in self.history['steps']}
        self.assertEqual([['-3000,00 CZK']] * 3, [_figures(r) for r in steps['quote']['rows']])

    def test_the_confirmation(self):
        steps = {s['name']: s['state'] for s in self.confirm['steps']}
        self.assertEqual(['3 000,00'], _figures(steps['quote']['texts']))

    def test_no_errors(self):
        for out in (self.history, self.confirm):
            self.assertEqual((out['pythonErrors'], out['messages']), ([], []))


# --- E1, C10: Home ----------------------------------------------------------------------------------------------------

class TestHomeOnRu(unittest.TestCase):
    """the home tab of test_qml_home_fiat_tiles.py, started on ru: 21 000 sat on-chain and in Lightning at the made-up
    8 123 456.78 RUB/BTC = 1705.93 (0.00021 x 8 123 456.78 = 1705.926); «can send» 20 790 sat = 1688.87 (1688.866)"""

    @classmethod
    def setUpClass(cls):
        from .test_qml_home_fiat_tiles import _run, SUMS
        f = dict(name='ru-21k', sum='21k', ccy='RUB', width=360, scale='x1.0', theme='light', fx='on',
                 sums=SUMS['21k'], setting=100, system=1.0, probes=True)
        (cls.m,) = _run([f], language='ru_RU')

    def test_the_fiat_of_both_parts(self):
        got = [(self.m['tiles'][p]['fiatAmount']['text'], self.m['tiles'][p]['fiatUnit']['text']) for p in ('on', 'ln')]
        self.assertEqual([('≈' + NB + '1 705,93', 'RUB')] * 2, got)

    def test_the_hidden_probes_of_the_lines(self):
        # C10: the worst case «≈ <sats>,00» and the real «≈ <fiat>» lines the card measures, with the comma; no point
        probes = self.m['probes']
        self.assertEqual((True, True, True, []),
                         ('≈' + NB + '21' + NB + '000,00' in probes, '≈' + NB + '1 705,93' in probes,
                          '≈' + NB + '1 688,87' in probes, [p for p in probes if '.' in p]), probes)

    def test_no_messages(self):
        self.assertEqual([], self.m['messages'])
