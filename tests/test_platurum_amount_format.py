"""Platurum, track sats-display (BR-31): how an amount in sat or BTC looks on the phone (plan v2 of the track, D1-D3).

The owner's rule: the whole bitcoins together, then exactly eight sat digits in groups 2-3-3; below one bitcoin only the
sat part, in groups of three; non-breaking spaces between the groups (plan D2). The look is switched on only in the QML
process (QEConfig sets a runtime flag on its SimpleConfig): the desktop GUI and the CLI keep Electrum's format.

Every expected value is a literal written by hand from the brief (acceptance 3 and 4) or the plan (D1, E5, E6), never
taken from the code. A literal is written with ordinary spaces and passed through nb(), which puts U+00A0 where the
spaces are (the plan's separator, review edit E12); TestSeparator checks the character itself.

- TestGroupedFormatter: util.format_satoshis_grouped directly — sat and BTC, zero, sign, is_diff, msat fractions,
  negative amounts with msat, the largest supply.
- TestShippedPath: what the app calls — QEConfig(config).formatSats / formatMilliSats, SimpleConfig.format_amount and
  format_amount_and_units with the flag (the strings the core builds for notifications and warnings take this path).
- TestOldPaths: the flag off (a fresh SimpleConfig: the desktop, the CLI), an explicit add_thousands_sep (the amount
  field's text), a column (whitespaces), mBTC and bits — Electrum's format, as at the base.
- TestFlagWriter: a fresh SimpleConfig has the flag off; QEConfig turns it on; it is never stored.
"""
import os
import shutil
import tempfile
import unittest
from decimal import Decimal

from electrum import util
from electrum.simple_config import SimpleConfig

from . import ElectrumTestCase

NBSP = '\u00a0'


def nb(text: str) -> str:
    """a hand-written literal with its spaces as the separator of the plan (U+00A0)"""
    return text.replace(' ', NBSP)


def grouped(x, dp=0, **kw):
    return util.format_satoshis_grouped(x, decimal_point=dp, **kw)


class TestGroupedFormatter(unittest.TestCase):

    def test_sat_examples_of_the_brief(self):
        for sats, text in ((0, '0'), (1, '1'), (999, '999'), (20_000, '20 000'), (99_999_999, '99 999 999'),
                           (100_000_000, '1 00 000 000'), (150_000_000, '1 50 000 000'),
                           (2_300_000_000, '23 00 000 000'), (123_456_789_012, '1234 56 789 012'),
                           (20_000_000, '20 000 000'), (2_100_000_000_000_000, '21000000 00 000 000')):
            with self.subTest(sats=sats):
                self.assertEqual(nb(text), grouped(sats))

    def test_sat_sign(self):
        self.assertEqual(nb('-1 50 000 000'), grouped(-150_000_000))
        self.assertEqual(nb('-20 000'), grouped(-20_000))
        self.assertEqual(nb('+20 000'), grouped(20_000, is_diff=True))
        self.assertEqual(nb('-5 000'), grouped(-5_000, is_diff=True))

    def test_sat_msat(self):
        self.assertEqual(nb('1 00 001 234.567'), grouped(Decimal('100001234.567'), precision=3))
        self.assertEqual(nb('1 234.5'), grouped(Decimal('1234.5'), precision=3))
        self.assertEqual(nb('1 234'), grouped(Decimal('1234.000'), precision=3))  # a zero fraction is not shown
        self.assertEqual(nb('-1 50 000 000.567'), grouped(Decimal('-150000000.567'), precision=3))
        self.assertEqual(nb('-999.001'), grouped(Decimal('-999.001'), precision=3))

    def test_btc_examples(self):
        for sats, text in ((150_000_000, '1.50 000 000'), (20_000, '0.00 020 000'), (0, '0'),
                           (123_456_789_012, '1234.56 789 012'), (2_100_000_000_000_000, '21000000.00 000 000'),
                           (-150_000_000, '-1.50 000 000')):
            with self.subTest(sats=sats):
                self.assertEqual(nb(text), grouped(sats, dp=8))

    def test_btc_msat_is_a_group_of_three(self):
        # plan v2, E6: a fourth group of exactly three digits, only when not zero
        self.assertEqual(nb('1.50 000 000 500'), grouped(Decimal('150000000.5'), dp=8, precision=3))
        self.assertEqual(nb('0.00 000 000 500'), grouped(Decimal('0.5'), dp=8, precision=3))
        self.assertEqual(nb('-1.50 000 000 567'), grouped(Decimal('-150000000.567'), dp=8, precision=3))
        self.assertEqual(nb('1.50 000 000'), grouped(Decimal('150000000.000'), dp=8, precision=3))

    def test_none_and_max_as_electrum(self):
        self.assertEqual('unknown', grouped(None))
        self.assertEqual('max(!)', grouped('!'))

    def test_other_units_refused(self):
        with self.assertRaises(ValueError):
            grouped(1, dp=5)


class TestSeparator(unittest.TestCase):

    def test_the_separator_is_a_non_breaking_space(self):
        text = grouped(20_000)
        self.assertIn('\xa0', text)
        self.assertNotIn(' ', text)
        self.assertEqual(['20', '000'], text.split('\xa0'))


class _Configs(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.base = tempfile.mkdtemp(prefix='electrum-unittest-amount-format-')
        self.addCleanup(shutil.rmtree, self.base)

    def _config(self, decimal_point=0) -> SimpleConfig:
        config = SimpleConfig({'electrum_path': os.path.join(self.base, 'electrum')})
        config.set_base_unit({0: 'sat', 2: 'bits', 5: 'mBTC', 8: 'BTC'}[decimal_point])
        return config

    def _qeconfig(self, decimal_point=0):
        from electrum.gui.qml.qeconfig import QEConfig
        saved = QEConfig.instance
        self.addCleanup(setattr, QEConfig, 'instance', saved)
        QEConfig.instance = None
        return QEConfig(self._config(decimal_point))


class TestShippedPath(_Configs):

    def test_format_sats_of_the_app(self):
        q = self._qeconfig()
        self.assertEqual(nb('1234 56 789 012'), q.formatSats(123_456_789_012))
        self.assertEqual(nb('20 000'), q.formatSats(20_000))
        self.assertEqual(nb('-1 50 000 000'), q.formatSats(-150_000_000))
        self.assertEqual('0', q.formatSats(0))
        self.assertEqual(nb('1 50 000 000') + ' sat', q.formatSats(150_000_000, True))

    def test_format_milli_sats_of_the_app(self):
        from electrum.gui.qml.qetypes import QEAmount
        q = self._qeconfig()
        self.assertEqual(nb('1 00 001 234.567'), q.formatMilliSats(QEAmount(amount_msat=100_001_234_567)))
        self.assertEqual(nb('-1 50 000 000.567'), q.formatMilliSats(QEAmount(amount_msat=-150_000_000_567)))
        self.assertEqual(nb('1 234'), q.formatMilliSats(QEAmount(amount_msat=1_234_000)))
        # the largest supply with msat: exact (a float division loses the last digits)
        self.assertEqual(nb('21000000 00 000 000.001'),
                         q.formatMilliSats(QEAmount(amount_msat=2_100_000_000_000_000_001)))

    def test_btc_unit_of_the_app(self):
        from electrum.gui.qml.qetypes import QEAmount
        q = self._qeconfig(8)
        self.assertEqual(nb('1.50 000 000'), q.formatSats(150_000_000))
        self.assertEqual(nb('-1.50 000 000'), q.formatSats(-150_000_000))
        self.assertEqual(nb('-1.50 000 000 567'), q.formatMilliSats(QEAmount(amount_msat=-150_000_000_567)))
        self.assertEqual(nb('0.00 020 000') + ' BTC', q.formatSats(20_000, True))

    def test_the_core_strings_take_the_same_path(self):
        # wallet notifications, "Not enough funds", the channel's minimum: config.format_amount_and_units
        config = self._qeconfig().config
        self.assertEqual(nb('20 000') + ' sat', config.format_amount_and_units(20_000))
        self.assertEqual(nb('20 000') + ' sat', config.format_amount_and_units(amount_sat=20_000))
        self.assertEqual(nb('-1 00 000 000'), config.format_amount(-100_000_000, is_diff=True))

    def test_editing_text_stays_plain(self):
        q = self._qeconfig()
        self.assertEqual('123456789012', q.formatSatsForEditing(123_456_789_012))


class TestOldPaths(_Configs):

    def test_flag_off_is_electrums_format(self):
        config = self._config()
        self.assertEqual('123456789012', config.format_amount(123_456_789_012))
        self.assertEqual('150000000 sat', config.format_amount_and_units(150_000_000))
        config = self._config(8)
        self.assertEqual('1.5', config.format_amount(150_000_000))

    def test_with_the_flag_explicit_separators_columns_and_other_units_stay(self):
        config = self._qeconfig().config
        self.assertEqual('20000', config.format_amount(20_000, add_thousands_sep=False))
        self.assertEqual('1 234 567', config.format_amount(1_234_567, add_thousands_sep=True))
        self.assertEqual('        123456 ', config.format_amount(123_456, whitespaces=True))
        config.set_base_unit('mBTC')
        self.assertEqual('1500.', config.format_amount(150_000_000))
        config.set_base_unit('bits')
        self.assertEqual('1500000.', config.format_amount(150_000_000))

    def test_util_format_satoshis_unchanged(self):
        self.assertEqual('1.5', util.format_satoshis(150_000_000))
        self.assertEqual('20000.', util.format_satoshis(20_000, decimal_point=0))


class TestFlagWriter(_Configs):

    def test_only_qeconfig_turns_it_on_and_it_is_never_stored(self):
        config = self._config()
        self.assertIs(False, config.amt_grouped_sats)
        q = self._qeconfig()
        self.assertIs(True, q.config.amt_grouped_sats)
        q.config.save_user_config()
        self.assertNotIn('amt_grouped_sats', q.config.user_config)
        with open(os.path.join(self.base, 'electrum', 'config'), encoding='utf-8') as f:
            self.assertNotIn('grouped', f.read())
