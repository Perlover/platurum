import os
import shutil
import tempfile
from unittest import mock
from typing import TYPE_CHECKING

from electrum import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig

from .qt_util import QETestCase, qt_test

if TYPE_CHECKING:
    from PyQt6.QtCore import QRegularExpression


class TestConfig(QETestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._unittest_base_path = tempfile.mkdtemp(prefix="electrum-unittest-base-")
        electrum_path = os.path.join(cls._unittest_base_path, "electrum")
        config = SimpleConfig({'electrum_path': electrum_path})
        QEConfig(config)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._unittest_base_path)
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.q: QEConfig = QEConfig.instance
        # raise Exception()  # NOTE: exceptions in setUp() will block the test

    @qt_test
    def test_use_gossip_default(self):
        # Platurum (BR-17 C4, BR-40): own pathfinding by default on every platform; an explicit false wins
        self.addCleanup(self.q.config.set_key, 'use_gossip', None)
        self.q.config.set_key('use_gossip', None)
        with mock.patch('electrum.platform.is_android', return_value=True):
            self.assertIs(True, self.q.useGossip)
            self.q.config.set_key('use_gossip', False)
            self.assertIs(False, self.q.useGossip)
        self.q.config.set_key('use_gossip', None)
        with mock.patch('electrum.platform.is_android', return_value=False):
            self.assertIs(True, self.q.useGossip)

    @qt_test
    def test_satstounits(self):
        # Platurum (track amount-units, plan v2 R1): exact digits as a string, never a float ("1e-08")
        self.q.config.BTC_AMOUNTS_DECIMAL_POINT = 5
        self.assertEqual(self.q.satsToUnits(100_000), '1')
        self.assertEqual(self.q.satsToUnits(1), '0.00001')
        self.q.config.BTC_AMOUNTS_DECIMAL_POINT = 8
        self.assertEqual(self.q.satsToUnits(1), '0.00000001')

    @qt_test
    def test_unitstosats(self):
        qa = self.q.unitsToSats('')
        self.assertTrue(qa.isEmpty)
        qa = self.q.unitsToSats('0')
        self.assertTrue(qa.isEmpty)
        qa = self.q.unitsToSats('0.000')
        self.assertTrue(qa.isEmpty)

        self.q.config.BTC_AMOUNTS_DECIMAL_POINT = 5

        qa = self.q.unitsToSats('1')
        self.assertFalse(qa.isEmpty)
        self.assertEqual(qa.satsInt, 100_000)
        self.assertEqual(qa.msatsInt, 100_000_000)

        qa = self.q.unitsToSats('1.001')
        self.assertFalse(qa.isEmpty)
        self.assertEqual(qa.satsInt, 100_100)
        self.assertEqual(qa.msatsInt, 100_100_000)

        qa = self.q.unitsToSats('1.000001')
        self.assertFalse(qa.isEmpty)
        self.assertEqual(qa.satsInt, 100_000)
        self.assertEqual(qa.msatsInt, 100_000_100)

        self.q.config.BTC_AMOUNTS_DECIMAL_POINT = 0

        qa = self.q.unitsToSats('1.001')
        self.assertFalse(qa.isEmpty)
        self.assertEqual(qa.satsInt, 1)
        self.assertEqual(qa.msatsInt, 1001)

        qa = self.q.unitsToSats('1.0001')  # outside msat precision
        self.assertFalse(qa.isEmpty)
        self.assertEqual(qa.satsInt, 1)
        self.assertEqual(qa.msatsInt, 1000)

        self.q.config.BTC_AMOUNTS_DECIMAL_POINT = 8

        qa = self.q.unitsToSats('0.00000001001')
        self.assertFalse(qa.isEmpty)
        self.assertEqual(qa.satsInt, 1)
        self.assertEqual(qa.msatsInt, 1001)

    @qt_test
    def test_btc_amount_regexes(self):
        self.q.config.BTC_AMOUNTS_DECIMAL_POINT = 8

        a: 'QRegularExpression' = self.q.btcAmountRegex
        b: 'QRegularExpression' = self.q.btcAmountRegexMsat

        self.assertTrue(a.isValid())
        self.assertTrue(b.isValid())

        self.assertTrue(a.match('1').hasMatch())
        self.assertTrue(a.match('1.').hasMatch())
        self.assertTrue(a.match('1.00000000').hasMatch())
        self.assertFalse(a.match('1.000000000').hasMatch())
        self.assertTrue(a.match('21000000').hasMatch())
        self.assertFalse(a.match('121000000').hasMatch())

        self.assertTrue(b.match('1').hasMatch())
        self.assertTrue(b.match('1.').hasMatch())
        self.assertTrue(b.match('1.00000000').hasMatch())
        self.assertTrue(b.match('1.00000000000').hasMatch())
        self.assertFalse(b.match('1.000000000000').hasMatch())
        self.assertTrue(b.match('21000000').hasMatch())
        self.assertFalse(b.match('121000000').hasMatch())

        self.q.config.BTC_AMOUNTS_DECIMAL_POINT = 5

        a: 'QRegularExpression' = self.q.btcAmountRegex
        b: 'QRegularExpression' = self.q.btcAmountRegexMsat

        self.assertTrue(a.isValid())
        self.assertTrue(b.isValid())

        self.assertTrue(a.match('1').hasMatch())
        self.assertTrue(a.match('1.').hasMatch())
        self.assertTrue(a.match('1.00000').hasMatch())
        self.assertFalse(a.match('1.000000').hasMatch())
        self.assertTrue(a.match('21000000000').hasMatch())
        self.assertFalse(a.match('121000000000').hasMatch())

        self.assertTrue(b.match('1').hasMatch())
        self.assertTrue(b.match('1.').hasMatch())
        self.assertTrue(b.match('1.0000000').hasMatch())
        self.assertTrue(b.match('1.00000000').hasMatch())
        self.assertFalse(b.match('1.000000000000').hasMatch())
        self.assertTrue(b.match('21000000000').hasMatch())
        self.assertFalse(b.match('121000000000').hasMatch())

        self.q.config.BTC_AMOUNTS_DECIMAL_POINT = 0

        a: 'QRegularExpression' = self.q.btcAmountRegex
        b: 'QRegularExpression' = self.q.btcAmountRegexMsat

        self.assertTrue(a.isValid())
        self.assertTrue(b.isValid())

        self.assertTrue(a.match('1').hasMatch())
        self.assertFalse(a.match('1.').hasMatch())
        self.assertTrue(a.match('2100000000000000').hasMatch())
        self.assertFalse(a.match('12100000000000000').hasMatch())

        self.assertTrue(b.match('1').hasMatch())
        self.assertTrue(b.match('1.').hasMatch())
        self.assertTrue(b.match('1.000').hasMatch())
        self.assertFalse(b.match('1.0000').hasMatch())
        self.assertTrue(b.match('2100000000000000').hasMatch())
        self.assertFalse(b.match('12100000000000000').hasMatch())

    def _sat_on(self, sign, point_groups=False):
        """the base unit sat and the decimal sign of a language, and whether its thousands are grouped by the point
        (BR-618 fix round 1; all restored after the cell)"""
        c = self.q.config
        self.addCleanup(setattr, c, 'BTC_AMOUNTS_DECIMAL_POINT', c.BTC_AMOUNTS_DECIMAL_POINT)
        self.addCleanup(setattr, c, 'amt_decimal_sign', c.amt_decimal_sign)
        self.addCleanup(setattr, self.q, '_point_groups', getattr(self.q, '_point_groups', False))
        c.BTC_AMOUNTS_DECIMAL_POINT = 0
        c.amt_decimal_sign = sign
        self.q._point_groups = point_groups

    @qt_test
    def test_typed_fraction_is_btc(self):
        # Platurum (BR-618, track amount-btc, plan v2 Q1 + check E1): a text typed or pasted into the sat field is
        # bitcoins when it carries the decimal sign of the app's language, judged as the field cleans it (a pasted
        # newline, a space between digits); the point language takes only the point; another unit than sat: never
        self._sat_on(',')
        for text, want in (('0,0015', True), ('0.0015', True), ('0,0015\n', True), ('0,001 5', True), ('5,', True),
                           (',5', True), (',', False), ('1500', False), ('1 500', False), ('', False)):
            with self.subTest(sign=',', text=text):
                self.assertIs(want, self.q.typedFractionIsBtc(text))
        self.q.config.amt_decimal_sign = '.'
        for text, want in (('0.0015', True), ('0.0015\n', True), ('0,0015', False), ('1,500', False),
                           ('1500', False)):
            with self.subTest(sign='.', text=text):
                self.assertIs(want, self.q.typedFractionIsBtc(text))
        self.q.config.BTC_AMOUNTS_DECIMAL_POINT = 8
        self.assertIs(False, self.q.typedFractionIsBtc('0.0015'))

    @qt_test
    def test_a_fraction_in_btc_is_parsed_exactly(self):
        # Platurum (BR-618, plan v2 Q2): 0,0015 BTC = 150 000 sat = 150 000 000 msat (by hand); 1,500 BTC on ru =
        # 150 000 000 sat (the coordinator's ×1000 decision: on a comma language «1,500» is 1.5 bitcoins)
        self._sat_on(',')
        for text, sat in (('0,0015', 150_000), ('0.0015', 150_000), ('1,500', 150_000_000), ('0,00000001', 1)):
            with self.subTest(text=text):
                a = self.q.unitsToSats(text, 'BTC')
                self.assertEqual((sat, sat * 1000), (a.satsInt, a.msatsInt))

    @qt_test
    def test_sat_field_regex(self):
        # Platurum (BR-618, plan v2 Q3, R3, R4): the validator of the sat field, through Qt's own validator (the
        # states the field sees): sats up to 16 digits; with the sign up to 8 digits and 8 after it; on a point
        # language no comma; (fix round 2, review B N3 — the coordinator's decision; fix round 1 refused them) a
        # digit after a leading zero is typed and deleted on every language — such a text is no amount (the parse,
        # test_a_leading_zero_is_no_amount)
        from PyQt6.QtGui import QRegularExpressionValidator, QValidator
        ok, mid, bad = QValidator.State.Acceptable, QValidator.State.Intermediate, QValidator.State.Invalid

        def state(text):
            return QRegularExpressionValidator(self.q.satFieldRegex).validate(text, 0)[0]

        self._sat_on(',')
        for text, want in (('0,0015', ok), ('0.0015', ok), ('0,00150000', ok), ('0,001500001', bad),
                           ('12345678,5', ok), ('123456789,5', bad), ('2100000000000000', ok),
                           ('12100000000000000', bad), ('5,', ok), (',5', ok), ('1 500', ok), ('00015', ok),
                           ('05', ok), ('000', ok), ('0', ok), ('0,5', ok), ('00,5', ok), ('1.500', ok),
                           ('0,001 5', ok), ('0,0015\n', mid), ('1,5,0', bad), ('0.0015 BTC', bad)):
            with self.subTest(sign=',', text=text):
                self.assertEqual(want, state(text))
        # (fix round 1, review A F3) a comma language grouping its thousands by the point: the point only after a whole
        # part 0 or none (fix round 2: or zeros only, «00.5» — no amount)
        self.q._point_groups = True
        for text, want in (('10.000', bad), ('1.5', bad), ('1.', bad), ('10.', bad), ('0.0015', ok), ('.5', ok),
                           ('0.', ok), ('10,5', ok), ('0,0015', ok), ('1,500', ok), ('10000', ok), ('00.5', ok),
                           ('01.5', bad)):
            with self.subTest(sign=',', pointGroups=True, text=text):
                self.assertEqual(want, state(text))
        self.q._point_groups = False
        self.q.config.amt_decimal_sign = '.'
        for text, want in (('0.0015', ok), ('0,0015', bad), ('0,', bad), ('05', ok), ('00', ok), ('0', ok),
                           ('0.', ok), ('.5', ok), ('105', ok), ('1 500', ok), ('10.5', ok), ('0.00150000', ok),
                           ('0.001500001', bad), ('12345678.5', ok), ('123456789.5', bad), ('2100000000000000', ok)):
            with self.subTest(sign='.', text=text):
                self.assertEqual(want, state(text))

    @qt_test
    def test_a_leading_zero_is_no_amount(self):
        # Platurum (BR-618, fix round 2, review B N3 — the coordinator's decision): in sat a text whose whole part has
        # a leading zero before another digit (typed or pasted, separators and all) is no amount — the parse of the
        # field and of every screen that parses its text again gives the empty amount, and it is never bitcoins; «0»,
        # «0,5», whole sats and the other units as before (expected by hand)
        for sign in (',', '.'):
            self._sat_on(sign)
            for text in ('000', '00015', '05', '0 0015', '0\u00a0015', '00' + sign + '5'):
                with self.subTest(sign=sign, text=text):
                    a = self.q.unitsToSats(text)
                    self.assertEqual((True, 0, 0, False), (a.isEmpty, a.satsInt, a.msatsInt,
                                                           self.q.typedFractionIsBtc(text)))
            for text, sat in (('0', 0), ('15', 15), ('1500', 1500), ('100', 100), ('1 500', 1500)):
                with self.subTest(sign=sign, text=text):
                    self.assertEqual(sat, self.q.unitsToSats(text).satsInt)
            with self.subTest(sign=sign, text='0' + sign + '5'):
                self.assertEqual((True, 50_000_000), (self.q.typedFractionIsBtc('0' + sign + '5'),
                                                      self.q.unitsToSats('0' + sign + '5', 'BTC').satsInt))
        # another unit: a leading zero is read as before (0.5 BTC = 50 000 000 sat)
        self.q.config.BTC_AMOUNTS_DECIMAL_POINT = 8
        self.assertEqual(50_000_000, self.q.unitsToSats('00.5').satsInt)

    @qt_test
    def test_the_field_asks_whether_a_typed_text_is_no_amount(self):
        # Platurum (BR-618, fix round 2, review B N3): the slot M3AmountField asks of the person's text — true in sat
        # for a leading zero before another digit, as the field cleans the text (the digits and the signs it keeps);
        # false for «0», «0,5», whole sats, an empty text, and in another unit (by hand)
        for sign in (',', '.'):
            self._sat_on(sign)
            for text, want in (('000', True), ('00015', True), ('05', True), ('0 0015', True), ('00015\n', True),
                               ('00' + sign + '5', True), ('0', False), ('0' + sign + '5', False), ('15', False),
                               ('1500', False), ('100', False), ('', False), (sign + '5', False)):
                with self.subTest(sign=sign, text=text):
                    self.assertIs(want, self.q.typedTextIsNoAmount(text))
        self.q.config.BTC_AMOUNTS_DECIMAL_POINT = 8
        self.assertIs(False, self.q.typedTextIsNoAmount('00015'))

    @qt_test
    def test_gossip_background_sync_settings(self):
        # a QEConfig of our own: signals need a live QObject, and the shared one died with the app of an earlier test
        electrum_path = tempfile.mkdtemp(prefix="electrum-unittest-gossip-", dir=self._unittest_base_path)
        QEConfig.instance = None
        try:
            q = QEConfig(SimpleConfig({'electrum_path': electrum_path}))
        finally:
            QEConfig.instance = self.q
        changes = []
        q.gossipBackgroundSyncChanged.connect(lambda: changes.append(1))
        self.assertTrue(q.gossipBackgroundSync)
        self.assertEqual(120, q.gossipBackgroundSyncInterval)
        self.assertTrue(q.gossipBackgroundSyncUnmeteredOnly)
        self.assertFalse(q.gossipBackgroundSyncChargingOnly)
        q.gossipBackgroundSync = False
        q.gossipBackgroundSyncInterval = 240
        q.gossipBackgroundSyncUnmeteredOnly = False
        q.gossipBackgroundSyncChargingOnly = True
        self.assertEqual(4, len(changes))  # each one changes the schedule of the job
        config = q.config
        self.assertFalse(config.LIGHTNING_GOSSIP_BACKGROUND_SYNC)
        self.assertEqual(240, config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_INTERVAL)
        self.assertFalse(config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_UNMETERED_ONLY)
        self.assertTrue(config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_CHARGING_ONLY)
        # whether we asked the user about the battery optimizations is remembered, and is not a setting of the job
        asked = []
        q.gossipBackgroundSyncBatteryAskedChanged.connect(lambda: asked.append(1))
        self.assertFalse(q.gossipBackgroundSyncBatteryAsked)
        q.gossipBackgroundSyncBatteryAsked = True
        self.assertTrue(config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_BATTERY_ASKED)
        self.assertEqual([1], asked)
        self.assertEqual(4, len(changes))

    def test_write_logs_to_disk(self):
        from electrum import logging as electrum_logging
        if electrum_logging.get_logfile_path() is not None:
            self.skipTest('the test process writes logs to a file already')
        electrum_path = tempfile.mkdtemp(prefix="electrum-unittest-logs-", dir=self._unittest_base_path)
        QEConfig.instance = None
        try:
            q = QEConfig(SimpleConfig({'electrum_path': electrum_path}))
        finally:
            QEConfig.instance = self.q
        self.addCleanup(electrum_logging.set_file_logging, q.config, False)
        changes = []
        q.writeLogsToDiskChanged.connect(lambda: changes.append(q.logsAreWrittenToDisk))
        self.assertFalse(q.writeLogsToDisk)
        self.assertFalse(q.logsAreWrittenToDisk)
        q.writeLogsToDisk = True
        self.assertTrue(q.config.WRITE_LOGS_TO_DISK)
        self.assertTrue(q.logsAreWrittenToDisk)  # at once, not at the next start
        self.assertTrue(os.path.exists(electrum_logging.get_logfile_path()))
        q.writeLogsToDisk = False
        self.assertFalse(q.config.WRITE_LOGS_TO_DISK)
        self.assertFalse(q.logsAreWrittenToDisk)
        self.assertEqual([True, False], changes)  # (what the GUI reads when it is told)


class TestPhoneUnits(QETestCase):
    """Platurum, track amount-units (BR-100): the phone offers only BTC and sat. On Android a stored mBTC (5) or bits (2)
    is rewritten to sat (0) once, in the file, with one log line; BTC, sat and an unset unit are left alone; elsewhere
    (the QML GUI on a computer shares its config with the desktop GUI) nothing is rewritten. The setter refuses mBTC and
    bits on Android only."""

    def setUp(self):
        super().setUp()
        self.base = tempfile.mkdtemp(prefix='electrum-unittest-phone-units-')
        self.addCleanup(shutil.rmtree, self.base)
        saved = QEConfig.instance
        self.addCleanup(setattr, QEConfig, 'instance', saved)

    def _start(self, name, stored, android):
        path = os.path.join(self.base, name)
        if stored is not None:
            os.makedirs(path, exist_ok=True)
            with open(os.path.join(path, 'config'), 'w') as f:
                f.write('{"decimal_point": %d, "config_version": 3}' % stored)
        config = SimpleConfig({'electrum_path': path})
        QEConfig.instance = None
        with mock.patch('electrum.platform.is_android', return_value=android):
            with self.assertLogs('electrum.gui.qml.qeconfig', level='INFO') as logs:
                q = QEConfig(config)
                q._logger.info('start done')  # (assertLogs needs one line at least)
        return q, [r for r in logs.output if 'start done' not in r]

    def _stored(self, name):
        import json
        with open(os.path.join(self.base, name, 'config')) as f:
            return json.load(f).get('decimal_point')

    @qt_test
    def test_android_rewrites_mbtc_and_bits_once(self):
        for stored in (5, 2):
            with self.subTest(stored=stored):
                name = 'a%d' % stored
                q, lines = self._start(name, stored, True)
                self.assertEqual('sat', q.baseUnit)
                self.assertEqual(0, self._stored(name))
                self.assertEqual(1, len(lines), lines)
                self.assertIn('decimal_point %d -> 0' % stored, lines[0])
                q, lines = self._start(name, None, True)  # the next start: nothing to do
                self.assertEqual(('sat', []), (q.baseUnit, lines))

    @qt_test
    def test_android_leaves_btc_sat_and_unset(self):
        for stored, unit in ((8, 'BTC'), (0, 'sat')):
            with self.subTest(stored=stored):
                q, lines = self._start('b%d' % stored, stored, True)
                self.assertEqual((unit, []), (q.baseUnit, lines))
                self.assertEqual(stored, self._stored('b%d' % stored))
        q, lines = self._start('unset', None, True)
        self.assertEqual(('sat', []), (q.baseUnit, lines))
        q.config.save_user_config()
        self.assertNotIn('decimal_point', q.config.user_config)

    @qt_test
    def test_not_android_leaves_mbtc(self):
        q, lines = self._start('desk', 5, False)
        self.assertEqual(('mBTC', []), (q.baseUnit, lines))
        self.assertEqual(5, self._stored('desk'))

    @qt_test
    def test_the_setter(self):
        q, _lines = self._start('setter', 0, True)
        changes = []
        q.baseUnitChanged.connect(lambda: changes.append(q.baseUnit))
        with mock.patch('electrum.platform.is_android', return_value=True):
            for unit in ('mBTC', 'bits'):
                q.baseUnit = unit
            self.assertEqual(('sat', []), (q.baseUnit, changes))
            q.baseUnit = 'BTC'
            q.baseUnit = 'sat'
        self.assertEqual(['BTC', 'sat'], changes)
        with mock.patch('electrum.platform.is_android', return_value=False):
            q.baseUnit = 'mBTC'
        self.assertEqual(('mBTC', ['BTC', 'sat', 'mBTC']), (q.baseUnit, changes))
