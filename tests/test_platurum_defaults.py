"""Platurum, track phone-fixes: the defaults every platform shares (plan v2 of the track, cells C1 and C2).

Behaviour (real SimpleConfig on a temporary electrum_path; electrum.platform.is_android patched, not the environment):
- TestUnitDefault (C1, BR-28): a config without `decimal_point` shows sat on Android and elsewhere; a stored unit
  (8/5/2/0) wins; a value outside them falls back to sat; a fresh config writes none of the defaults it reads.
- TestWholeSatDisplay (C1, Q1/D1b): SimpleConfig.format_amount at dp 0 prints a whole amount without the trailing
  point (in a column the point becomes a space, same width); a real fraction keeps it; mBTC and BTC unchanged.
- TestOwnPathfindingDefault (BR-40): `use_gossip` is on without the key on every platform; an explicit false wins;
  the description states the price instead of "not recommended".
- TestTermsOfUse (C2, BR-16): the text (acceptance 3 of the brief, point 2 as at 5a7dee95e); Platurum's acceptance
  lives under its own key: an Electrum acceptance (`terms_of_use_accepted`) is not Platurum's, accepting never
  touches Electrum's key; the desktop reader (ElectrumGui.has_accepted_terms_of_use on a stub `self`) agrees.
Every expected value is a literal written by hand from the brief or the plan, not taken from the code.
"""
import json
import os
from decimal import Decimal
from unittest import mock

from electrum.simple_config import SimpleConfig
from electrum.wizard import TermsOfUseWizard

from . import ElectrumTestCase


TERMS_TEXT = (
    "1. Platurum is distributed under the MIT licence by Gracias Bitcoin S.A.S. de C.V. It is based on Electrum. "
    "Most notably, this means that the Platurum software is provided as is, and that it comes without warranty."
    "\n\n"
    # point 2 exactly as upstream's text at 5a7dee95e
    "2. We are neither a bank nor a financial service provider. In addition, we do not store user account data, and "
    "we are not an intermediary in the interaction between our software and the Bitcoin blockchain. Therefore, we do "
    "not have the possibility to freeze funds or to undo a fraudulent transaction."
    "\n\n"
    "3. We do not provide private user support. All issue resolutions are public. If someone posing as 'Platurum "
    "support' proposes to help you via a private channel, this person is most likely an imposter trying to steal "
    "your bitcoins."
)


class _ConfigCase(ElectrumTestCase):

    def _config(self, user_config: dict = None) -> SimpleConfig:
        os.makedirs(self.electrum_path, exist_ok=True)
        if user_config:
            with open(os.path.join(self.electrum_path, 'config'), 'w', encoding='utf-8') as f:
                json.dump(dict(user_config, config_version=3), f)
        return SimpleConfig({'electrum_path': self.electrum_path})

    def _file(self) -> dict:
        path = os.path.join(self.electrum_path, 'config')
        if not os.path.exists(path):
            return {}
        with open(path, encoding='utf-8') as f:
            return json.load(f)


class TestUnitDefault(_ConfigCase):

    def test_fresh_config_shows_sat_on_every_platform(self):
        for is_android in (True, False):
            with self.subTest(is_android=is_android):
                with mock.patch('electrum.platform.is_android', return_value=is_android):
                    config = self._config()
                    self.assertEqual(0, config.BTC_AMOUNTS_DECIMAL_POINT)
                    self.assertEqual('sat', config.get_base_unit())
                    self.assertEqual('123456 sat', config.format_amount_and_units(123456))

    def test_a_stored_unit_wins(self):
        for dp, unit in ((8, 'BTC'), (5, 'mBTC'), (2, 'bits'), (0, 'sat')):
            with self.subTest(dp=dp):
                config = self._config({'decimal_point': dp})
                self.assertEqual(unit, config.get_base_unit())
                os.remove(os.path.join(self.electrum_path, 'config'))

    def test_an_unknown_unit_falls_back_to_sat(self):
        config = self._config({'decimal_point': 7})
        self.assertEqual('sat', config.get_base_unit())

    def test_fresh_config_writes_none_of_its_defaults(self):
        config = self._config()
        config.format_amount_and_units(123456)
        self.assertTrue(config.LIGHTNING_USE_GOSSIP)
        self.assertEqual(0, config.TERMS_OF_USE_ACCEPTED)
        config.save_user_config()
        for key in ('decimal_point', 'use_gossip', 'platurum_terms_of_use_accepted', 'terms_of_use_accepted'):
            with self.subTest(key=key):
                self.assertNotIn(key, config.user_config)
                self.assertNotIn(key, self._file())


class TestWholeSatDisplay(_ConfigCase):

    def test_dp0_whole_amounts_have_no_point(self):
        config = self._config({'decimal_point': 0})
        self.assertEqual('123456', config.format_amount(123456))
        self.assertEqual('123456 sat', config.format_amount_and_units(123456))
        self.assertEqual('-5000', config.format_amount(-5000, is_diff=True))
        self.assertEqual('+5000', config.format_amount(5000, is_diff=True))
        self.assertEqual('1 234 567', config.format_amount(1234567, add_thousands_sep=True))
        self.assertEqual('0', config.format_amount(0))

    def test_dp0_column_keeps_its_width(self):
        config = self._config({'decimal_point': 0})
        # upstream's column text is '        123456.' (15 characters); the point becomes a space
        self.assertEqual('        123456 ', config.format_amount(123456, whitespaces=True))
        self.assertEqual('     1234.567', config.format_amount(Decimal('1234.567'), whitespaces=True, precision=3)[-13:])

    def test_dp0_column_with_msat_precision_whole_and_fraction_align(self):
        # review A I-7, review B M2: at msat precision 3 the column is 18 wide (14 + the point + 3 decimals); a whole
        # amount ends in four spaces where the point and the decimals stand ("123456.   " -> "123456    ", plan v2
        # check §1), a fraction keeps its point, and both are as wide
        config = self._config({'decimal_point': 0})
        whole = config.format_amount(123456, whitespaces=True, precision=3)
        fraction = config.format_amount(Decimal('1234.567'), whitespaces=True, precision=3)
        self.assertEqual('        123456    ', whole)
        self.assertEqual('          1234.567', fraction)
        self.assertEqual(len(fraction), len(whole))

    def test_dp0_real_fractions_keep_their_point(self):
        config = self._config({'decimal_point': 0})
        self.assertEqual('1234.567', config.format_amount(Decimal('1234.567'), precision=3))
        self.assertEqual('1234', config.format_amount(Decimal('1234'), precision=3))

    def test_other_units_unchanged(self):
        config = self._config({'decimal_point': 5})
        self.assertEqual('1.', config.format_amount(100000))
        self.assertEqual('1.23456', config.format_amount(123456))
        config = self._config({'decimal_point': 8})
        self.assertEqual('1.5', config.format_amount(150000000))
        self.assertEqual('1.', config.format_amount(100000000))


class TestOwnPathfindingDefault(_ConfigCase):

    def test_on_without_the_key_everywhere_and_an_explicit_false_wins(self):
        for is_android in (True, False):
            with self.subTest(is_android=is_android):
                with mock.patch('electrum.platform.is_android', return_value=is_android):
                    self.assertIs(True, self._config().LIGHTNING_USE_GOSSIP)
                    self.assertIs(False, self._config({'use_gossip': False}).LIGHTNING_USE_GOSSIP)
                    os.remove(os.path.join(self.electrum_path, 'config'))

    def test_description_states_the_price(self):
        desc = SimpleConfig.LIGHTNING_USE_GOSSIP.get_long_desc()
        self.assertNotIn('not recommended', desc)
        self.assertIn('the first download takes tens of megabytes and a few minutes, then only small updates', desc)


class TestTermsOfUse(_ConfigCase):
    TESTNET = True  # the desktop exempts regtest only

    def test_the_text(self):
        from electrum.gui import messages
        self.assertEqual(TERMS_TEXT, messages.MSG_TERMS_OF_USE)

    def test_an_electrum_acceptance_is_not_platurums(self):
        config = self._config({'terms_of_use_accepted': 1})
        self.assertEqual(0, config.TERMS_OF_USE_ACCEPTED)

    def test_accepting_writes_platurums_key_and_leaves_electrums(self):
        config = self._config({'terms_of_use_accepted': 1})
        TermsOfUseWizard(config).accept_terms_of_use({})
        self.assertEqual(1, config.user_config.get('platurum_terms_of_use_accepted'))
        self.assertEqual(1, config.user_config.get('terms_of_use_accepted'))
        self.assertEqual(1, self._file().get('platurum_terms_of_use_accepted'))
        self.assertEqual(1, self._file().get('terms_of_use_accepted'))

    def test_accepting_on_a_fresh_config_never_writes_electrums_key(self):
        config = self._config()
        TermsOfUseWizard(config).accept_terms_of_use({})
        self.assertEqual(1, self._file().get('platurum_terms_of_use_accepted'))
        self.assertNotIn('terms_of_use_accepted', self._file())

    def test_desktop_reader(self):
        from electrum.gui.qt import ElectrumGui
        for user_config, expected in (({'terms_of_use_accepted': 1}, False), ({}, False),
                                      ({'platurum_terms_of_use_accepted': 1}, True),
                                      ({'platurum_terms_of_use_accepted': 1, 'terms_of_use_accepted': 1}, True)):
            with self.subTest(user_config=user_config):
                stub = mock.Mock(config=self._config(user_config))
                self.assertIs(expected, ElectrumGui.has_accepted_terms_of_use(stub))
                path = os.path.join(self.electrum_path, 'config')
                if os.path.exists(path):
                    os.remove(path)
