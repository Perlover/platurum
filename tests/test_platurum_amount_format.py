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


# --- track amount-units (BR-102): one form of a fee rate on the phone ------------------------------------------------
# Expected values are literals written by hand from the brief (acceptance 5: "12 sat/vB" or "12.5 sat/vB"; desktop and
# CLI unchanged: the outputs of 6fbd793da, recorded by the plan's probe p1.py) — never taken from the code.

class TestShortFeeRate(unittest.TestCase):
    """S13: the phone's form of a rate text — the zeros of the fraction and a bare point go, a text without a point is
    never touched."""

    def test_literals(self):
        from electrum.simple_config import short_fee_rate
        for given, shown in (('12.0', '12'), ('12.', '12'), ('12.5', '12.5'), ('12.50', '12.5'), ('0', '0'),
                             ('0.', '0'), ('0.0', '0'), ('120', '120'), ('100.0', '100'), (0, '0'),
                             (Decimal('12.0'), '12'), ('1234.6', '1234.6')):
            with self.subTest(given=given):
                self.assertEqual(shown, short_fee_rate(given))


class TestFeeRateForms(_Configs):
    """S12, S13, S15, S19: SimpleConfig.format_fee_rate, the slider's target in Feerate mode and the history line's
    rate — the phone's form only with the QML process's flag, the desktop GUI and the CLI as at the base."""

    def test_desktop_and_cli_keep_electrums_form(self):
        config = self._config()
        self.assertEqual('12. sat/vbyte', config.format_fee_rate(12000))
        self.assertEqual('12.5 sat/vbyte', config.format_fee_rate(12500))
        self.assertEqual('12.3 sat/vbyte', config.format_fee_rate(12345.6))

    def test_the_phone_form(self):
        config = self._qeconfig().config
        self.assertEqual('12 sat/vB', config.format_fee_rate(12000))
        self.assertEqual('12.5 sat/vB', config.format_fee_rate(12500))
        self.assertEqual('0.1 sat/vB', config.format_fee_rate(100))
        self.assertEqual('1234.6 sat/vB', config.format_fee_rate(1234567))
        self.assertEqual('12.2 sat/vB', config.format_fee_rate(12250))  # the rounding of the base: 12.25 -> 12.2
        self.assertEqual('100 sat/vB', config.format_fee_rate(100000))

    def _slider(self, config, descriptor):
        from electrum.fee_policy import FeePolicy
        from electrum.gui.qml.qetxfinalizer import TxFeeSlider

        from electrum.logging import get_logger

        class Slider(TxFeeSlider):
            _logger = get_logger(__name__)  # (as the finalizers of the app declare it)

            def update(self):
                self.update_manual_fields()  # what update_from_tx ends with
        s = Slider()
        s._config = config
        s._fee_policy = FeePolicy(descriptor)
        s._fee_method = Slider.FSMethod.from_fee_method(s._fee_policy.method)
        return s

    def test_the_target_in_feerate_mode(self):  # S15
        s = self._slider(self._qeconfig().config, 'feerate:12000')
        s.update_target()
        self.assertEqual('12 sat/vB', s.target)
        s = self._slider(self._config(), 'feerate:12000')
        s.update_target()
        self.assertEqual('12. sat/vbyte', s.target)

    def test_the_shown_rates_and_the_data_beside_them(self):  # S14
        from electrum.gui.qml.qetxfinalizer import QETxRbfFeeBumper, QETxCanceller, QETxCpfpFeeBumper
        s = self._slider(self._qeconfig().config, 'feerate:12000')
        s.feeRate = '12.0'
        self.assertEqual(('12.0', '12'), (s.feeRate, s.feeRateText))
        s.feeRate = '12.5'
        self.assertEqual(('12.5', '12.5'), (s.feeRate, s.feeRateText))
        for cls in (QETxRbfFeeBumper, QETxCanceller):
            b = cls()
            self.assertEqual(('0', '0'), (b.oldfeeRate, b.oldfeeRateText))
            b.oldfeeRate = '7.0'
            self.assertEqual(('7.0', '7'), (b.oldfeeRate, b.oldfeeRateText), cls)
        c = QETxCpfpFeeBumper()
        self.assertEqual('0', c.totalFeeRateText)  # the initial int 0
        c.totalFeeRate = '21.0'
        self.assertEqual(('21.0', '21'), (c.totalFeeRate, c.totalFeeRateText))

    def test_manual_save_keeps_the_fixed_policy(self):  # S14b (K3)
        # Manual with a fixed fee of 2405 sat for 200 vB (12.025 sat/vB, shown 12.0): saving keeps the fee the user
        # set; an echo of the shortened rate would turn it into a rate of 12 sat/vB (2400 sat)
        from electrum.gui.qml.qetypes import QEAmount
        s = self._slider(self._qeconfig().config, 'fixed:2405')
        s.fee = QEAmount(amount_sat=2405)
        s.feeRate = '12.0'
        s.save_config()
        self.assertEqual('fixed:2405', s._fee_policy.get_descriptor())
        self.assertIs(False, s.isUserFeerateLast)
        self.assertEqual('12.0', s.userFeerate)

    def test_the_history_line(self):  # S19
        import types
        from electrum.wallet import Abstract_Wallet
        from electrum.util import TxMinedInfo
        from electrum.address_synchronizer import TX_HEIGHT_LOCAL
        tx = types.SimpleNamespace(is_complete=lambda: True, estimated_size=lambda: 200)

        def status(config):
            fake = types.SimpleNamespace(config=config, network=None,
                                         db=types.SimpleNamespace(get_transaction=lambda h: tx),
                                         adb=types.SimpleNamespace(get_tx_fee=lambda h: 2400))
            return Abstract_Wallet.get_tx_status(fake, 'ab' * 32, TxMinedInfo(_height=TX_HEIGHT_LOCAL, conf=0))[1]
        self.assertTrue(status(self._config()).endswith(' [12. sat/vB]'))
        self.assertTrue(status(self._qeconfig().config).endswith(' [12 sat/vB]'))
