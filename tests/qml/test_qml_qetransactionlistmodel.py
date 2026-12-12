import gc
import os
import time
from datetime import date, datetime, timezone
from unittest.mock import patch

from electrum import SimpleConfig
from electrum.gui.qml import qetransactionlistmodel as qetlm
from electrum.gui.qml.qetransactionlistmodel import QETransactionListModel
from electrum.util import LightningHistoryItem, TxMinedInfo

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from .qt_util import create_qcoreapplication, delete_qobject, receive_incoming_tx

FSI, PDI = '\u2068', '\u2069'


class TestQETransactionListModel(ElectrumTestCase):

    # Platurum (BR-554, BR-555): the date of a row and its section. The expected texts are literals: the brief's
    # («11:54», «10 дек, 07:36», «31 дек 2025, 14:44», «12月10日», «dec. 10.»), and for every language of the app the
    # output of a second implementation — ICU 78.2 / CLDR 48 (node's Intl.DateTimeFormat, Gregorian calendar, Latin
    # digits, 24-hour clock), recorded 11.12.2026 — with the deviations the track chose, each named below the table
    TODAY = date(2026, 12, 11)  # (the brief's «now»: 11.12.2026, 11:56)

    # language: (10.12.2026 07:36, 31.12.2025 14:44, the section of December 2026)
    EVERY_LANGUAGE = {
        'ar_SA': ('10 ديسمبر، 07:36', '31 ديسمبر 2025، 14:44', 'ديسمبر 2026'),
        'bg_BG': ('10 дек, 07:36', '31 дек 2025, 14:44', 'Декември 2026'),
        'cs_CZ': ('10. pro 07:36', '31. pro 2025 14:44', 'Prosinec 2026'),
        'da_DK': ('10. dec., 07:36', '31. dec. 2025, 14:44', 'December 2026'),
        'de_DE': ('10. Dez., 07:36', '31. Dez. 2025, 14:44', 'Dezember 2026'),
        'el_GR': ('10 Δεκ, 07:36', '31 Δεκ 2025, 14:44', 'Δεκέμβριος 2026'),
        'eo_UY': ('10 Dec, 07:36', '31 Dec 2025, 14:44', 'Decembro 2026'),
        'en_UK': ('10 Dec, 07:36', '31 Dec 2025, 14:44', 'December 2026'),
        'es_ES': ('10 dic, 07:36', '31 dic 2025, 14:44', 'Diciembre de 2026'),
        'fa_IR': ('10 دسامبر، 07:36', '31 دسامبر 2025، 14:44', 'دسامبر 2026'),
        'fr_FR': ('10 déc., 07:36', '31 déc. 2025, 14:44', 'Décembre 2026'),
        'hu_HU': ('dec. 10. 07:36', '2025. dec. 31. 14:44', '2026. december'),
        'hy_AM': ('10 դեկ, 07:36', '31 դեկ, 2025 թ., 14:44', '2026 թ\u2024 դեկտեմբեր'),
        'id_ID': ('10 Des, 07:36', '31 Des 2025, 14:44', 'Desember 2026'),
        'it_IT': ('10 dic, 07:36', '31 dic 2025, 14:44', 'Dicembre 2026'),
        'ja_JP': ('12月10日 07:36', '2025年12月31日 14:44', '2026年12月'),
        'ky_KG': ('10-дек. 07:36', '2025-ж. 31-дек. 14:44', '2026-ж., декабрь'),
        'lv_LV': ('10. dec. 07:36', '2025. g. 31. dec. 14:44', '2026. g. decembris'),
        'nb_NO': ('10. des., 07:36', '31. des. 2025, 14:44', 'Desember 2026'),
        'nl_NL': ('10 dec, 07:36', '31 dec 2025, 14:44', 'December 2026'),
        'pl_PL': ('10 gru, 07:36', '31 gru 2025, 14:44', 'Grudzień 2026'),
        'pt_BR': ('10 de dez., 07:36', '31 de dez. de 2025, 14:44', 'Dezembro de 2026'),
        'pt_PT': ('10 de dez., 07:36', '31 de dez. de 2025, 14:44', 'Dezembro de 2026'),
        'ro_RO': ('10 dec., 07:36', '31 dec. 2025, 14:44', 'Decembrie 2026'),
        'ru_RU': ('10 дек, 07:36', '31 дек 2025, 14:44', 'Декабрь 2026'),
        'sk_SK': ('10. dec, 07:36', '31. dec 2025, 14:44', 'December 2026'),
        'sl_SI': ('10. dec., 07:36', '31. dec. 2025, 14:44', 'December 2026'),
        'sv_SE': ('10 dec. 07:36', '31 dec. 2025 14:44', 'December 2026'),
        'ta_IN': ('டிச. 10, 07:36', '31 டிச., 2025, 14:44', 'டிசம்பர் 2026'),
        'th_TH': ('10 ธ.ค. 07:36', '31 ธ.ค. 2025 14:44', 'ธันวาคม 2026'),
        'tr_TR': ('10 Ara 07:36', '31 Ara 2025 14:44', 'Aralık 2026'),
        'uk_UA': ('10 груд., 07:36', '31 груд. 2025, 14:44', 'Грудень 2026'),
        'vi_VN': ('07:36 10 thg 12', '14:44 31 thg 12, 2025', 'Tháng 12 năm 2026'),
        'zh_CN': ('12月10日 07:36', '2025年12月31日 14:44', '2026年12月'),
        'zh_TW': ('12月10日 07:36', '2025年12月31日 14:44', '2026年12月'),
    }
    # where the table differs from ICU's output, and why: every header starts with a capital (the owner's «Декабрь
    # 2026»); the time is HH:MM with a colon in every language (as the app's rows before: da, id have «07.36» in ICU);
    # ru: no abbreviation dot, no «г.» (the brief's «10 дек, 07:36», «31 дек 2025», «Декабрь 2026»), uk and bg the same
    # convention (no «р.» / «г.»); bg, cs, sk, pt_PT: the month as a word (ICU: «10.12», «10. 12.», «10/12»; the brief:
    # the month's abbreviation in every language), in the language's order of «d MMMM»; the month names are Qt's
    # (the app's CLDR data): en «Sep» (ICU en-GB «Sept»)

    def test_the_brief_examples(self):
        f = QETransactionListModel.format_date
        ru = dict(today=self.TODAY, language='ru_RU')
        self.assertEqual(f(datetime(2026, 12, 11, 11, 54), **ru), '11:54')
        self.assertEqual(f(datetime(2026, 12, 10, 7, 36), **ru), '10 дек, 07:36')
        self.assertEqual(f(datetime(2026, 10, 12, 14, 44), **ru), '12 окт, 14:44')
        self.assertEqual(f(datetime(2025, 12, 31, 14, 44), **ru), '31 дек 2025, 14:44')
        self.assertEqual(f(datetime(2026, 9, 12, 14, 44), **ru), '12 сент, 14:44')
        self.assertEqual(f(datetime(2026, 5, 3, 9, 5), **ru), '3 мая, 09:05')  # (the day's genitive: «мая»)
        # 2 January 2027: a payment of 31.12.2026 has its year
        self.assertEqual(f(datetime(2026, 12, 31, 14, 44), today=date(2027, 1, 2), language='ru_RU'),
                         '31 дек 2026, 14:44')
        self.assertEqual(f(datetime(2026, 12, 10, 7, 36), today=self.TODAY, language='ja_JP'), '12月10日 07:36')
        self.assertEqual(f(datetime(2026, 12, 10, 7, 36), today=self.TODAY, language='zh_CN'), '12月10日 07:36')
        self.assertEqual(f(datetime(2026, 12, 10, 7, 36), today=self.TODAY, language='hu_HU'), 'dec. 10. 07:36')
        # the Gregorian year also in Thai and Persian (not their own calendars: 2569, 1404)
        self.assertEqual(f(datetime(2025, 12, 31, 14, 44), today=self.TODAY, language='th_TH'), '31 ธ.ค. 2025 14:44')
        self.assertIn('2025', f(datetime(2025, 12, 31, 14, 44), today=self.TODAY, language='fa_IR'))

    def test_today_is_the_calendar_day(self):
        # «today» is the calendar day, not the last 24 hours: at 00:30 a payment of 23:00 the day before has its date
        f = QETransactionListModel.format_date
        s = QETransactionListModel.get_section_by_timestamp
        ru = dict(today=self.TODAY, language='ru_RU')
        self.assertEqual(f(datetime(2026, 12, 11, 0, 0, 0), **ru), '00:00')
        self.assertEqual(f(datetime(2026, 12, 10, 23, 59, 59), **ru), '10 дек, 23:59')
        self.assertEqual(s(datetime(2026, 12, 11, 0, 0, 0).timestamp(), **ru), 'today')
        self.assertEqual(s(datetime(2026, 12, 10, 23, 59, 59).timestamp(), **ru), 'Декабрь 2026')
        # a block's time ahead of the phone's clock (tomorrow) stays a row of today, as before
        self.assertEqual(f(datetime(2026, 12, 12, 0, 20), **ru), '00:20')
        self.assertEqual(s(datetime(2026, 12, 12, 0, 20).timestamp(), **ru), 'today')

    def test_the_sections_are_the_months(self):
        s = QETransactionListModel.get_section_by_timestamp
        ru = dict(today=self.TODAY, language='ru_RU')
        self.assertEqual(s(datetime(2026, 12, 1, 0, 0).timestamp(), **ru), 'Декабрь 2026')
        self.assertEqual(s(datetime(2026, 11, 30, 23, 59).timestamp(), **ru), 'Ноябрь 2026')
        self.assertEqual(s(datetime(2026, 5, 3, 12, 0).timestamp(), **ru), 'Май 2026')  # the nominative, not «мая»
        self.assertEqual(s(datetime(2025, 12, 31, 12, 0).timestamp(), **ru), 'Декабрь 2025')
        self.assertEqual(s(datetime(2026, 12, 10, 12, 0).timestamp(), today=self.TODAY, language='en_UK'),
                         'December 2026')
        # no language: English, as before
        self.assertEqual(s(datetime(2026, 12, 10, 12, 0).timestamp(), today=self.TODAY), 'December 2026')
        self.assertEqual(QETransactionListModel.format_date(datetime(2026, 12, 10, 7, 36), today=self.TODAY),
                         '10 Dec, 07:36')

    def test_every_language_of_the_app(self):
        from electrum.i18n import languages
        f = QETransactionListModel.format_date
        s = QETransactionListModel.get_section_by_timestamp
        self.assertEqual(sorted(self.EVERY_LANGUAGE), sorted(code for code in languages if code))
        for lang, (this_year, other_year, header) in self.EVERY_LANGUAGE.items():
            with self.subTest(lang=lang):
                plain = lambda text: text.replace(FSI, '').replace(PDI, '')
                self.assertEqual(plain(f(datetime(2026, 12, 10, 7, 36), today=self.TODAY, language=lang)), this_year)
                self.assertEqual(plain(f(datetime(2025, 12, 31, 14, 44), today=self.TODAY, language=lang)), other_year)
                self.assertEqual(f(datetime(2026, 12, 11, 11, 54), today=self.TODAY, language=lang), '11:54')
                self.assertEqual(s(datetime(2026, 12, 10, 7, 36).timestamp(), today=self.TODAY, language=lang), header)

    def test_a_language_written_right_to_left_isolates_its_date(self):
        # Arabic, Persian: the date is one isolate (FSI … PDI), so «Lightning · date» keeps the date's own order; the
        # others get no mark (the time of today has none either)
        f = QETransactionListModel.format_date
        when = datetime(2026, 12, 10, 7, 36)
        self.assertEqual(f(when, today=self.TODAY, language='ar_SA'), FSI + '10 ديسمبر، 07:36' + PDI)
        self.assertEqual(f(when, today=self.TODAY, language='fa_IR'), FSI + '10 دسامبر، 07:36' + PDI)
        self.assertEqual(f(when, today=self.TODAY, language='ru_RU'), '10 дек, 07:36')
        self.assertEqual(f(datetime(2026, 12, 11, 7, 36), today=self.TODAY, language='ar_SA'), '07:36')


class TestQETransactionListModelDateLanguage(ElectrumTestCase):
    """Platurum (BR-71, BR-554): the history rows' dates follow the language the app shows (the model's two paths that
    format a date: a row made from the history, and a row whose transaction was verified later)"""
    TESTNET = True
    THU = datetime(2023, 6, 15, 14, 30, 45)  # a Thursday

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.addClassCleanup(gc.collect)
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.wallet = restore_wallet_from_text__for_unittest(
            'bitter grass shiver impose acquire brush forget axis eager alone wine silver',
            path=None, config=self.config, gap_limit=4)['wallet']
        self.addr_a = self.wallet.get_receiving_addresses()[0]
        self.txid_x = receive_incoming_tx(self.wallet, '11', [(self.addr_a, 30_000)])  # unverified: no date yet
        self.payment_hash = 'cd' * 32
        lightning_history = {self.payment_hash: LightningHistoryItem(
            type='payment', payment_hash=self.payment_hash, preimage=None, amount_msat=5_000_000, fee_msat=0,
            group_id=None, timestamp=int(self.THU.timestamp()), label='', direction=None)}
        for patcher in (
                patch.object(self.wallet.lnworker, 'get_lightning_history', return_value=lightning_history),
                # (BR-554) the model's clock: five days after the payment (an older row: its day and month)
                patch.object(QETransactionListModel, 'today', return_value=date(2023, 6, 20))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _model(self):
        model = QETransactionListModel(self.wallet)
        self.addCleanup(delete_qobject, model)
        return model

    def _row(self, model, key):
        return [item for item in model.tx_history if item['key'] == key][0]

    def _dates(self, language):
        """the date of the lightning row, and of the on-chain row after its transaction was verified"""
        self.config.LOCALIZATION_LANGUAGE = language
        model = self._model()
        ln = self._row(model, self.payment_hash)['date']
        model.on_tx_verified(self.txid_x, TxMinedInfo(_height=100, conf=3, timestamp=int(self.THU.timestamp())))
        return ln, self._row(model, self.txid_x)['date']

    async def test_the_chosen_language(self):
        self.assertEqual(self._dates('ru_RU'), ('15 июн, 14:30', '15 июн, 14:30'))
        self.assertEqual(self._dates('fr_FR'), ('15 juin, 14:30', '15 juin, 14:30'))

    async def test_english_as_before(self):
        self.assertEqual(self._dates('en_UK'), ('15 Jun, 14:30', '15 Jun, 14:30'))

    async def test_default_is_the_language_the_app_detected(self):
        # "Default": the language run_electrum gave the app at its start (get_default_language of the qml GUI)
        with patch('electrum.gui.qml.qetransactionlistmodel.get_default_language', return_value='de_DE') as detect:
            qetlm._default_language.cache_clear()
            self.addCleanup(qetlm._default_language.cache_clear)
            self.assertEqual(self._dates(''), ('15. Juni, 14:30', '15. Juni, 14:30'))
        self.assertEqual([c.kwargs for c in detect.call_args_list], [{'gui_name': 'qml'}])

    async def test_default_on_a_phone_with_a_regional_locale(self):
        # Platurum (BR-127): a phone set to Austrian German ("de_AT", a region no catalogue spells out) shows the dates
        # in German, the language the rest of the app reads (the real get_default_language, only Java's class stood in)
        class AustrianPhone:
            def getDefault(self):
                return self

            def toString(self):
                return 'de_AT'
        with patch('electrum.gui.default_lang.jLocale', AustrianPhone()):
            qetlm._default_language.cache_clear()
            self.addCleanup(qetlm._default_language.cache_clear)
            self.assertEqual(self._dates(''), ('15. Juni, 14:30', '15. Juni, 14:30'))


class TestQETransactionListModelLabels(ElectrumTestCase):
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # free the QObjects (and the wallets they hold) before other tests check for lingering wallets
        cls.addClassCleanup(gc.collect)
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        config = SimpleConfig({'electrum_path': self.electrum_path})
        self.wallet = restore_wallet_from_text__for_unittest(
            'bitter grass shiver impose acquire brush forget axis eager alone wine silver',
            path=None, config=config, gap_limit=4)['wallet']
        self.addr_a, self.addr_b = self.wallet.get_receiving_addresses()[:2]
        self.txid_x = receive_incoming_tx(self.wallet, '11', [(self.addr_a, 30_000)])
        # claim tx of a reverse swap, pays B
        self.txid_claim = receive_incoming_tx(self.wallet, '13', [(self.addr_b, 60_000)])

        # group the claim tx with the lightning payment of the swap, as SwapManager does it
        lnworker = self.wallet.lnworker
        payment_hash = 'ab' * 32
        swap_groups = {self.txid_claim: {
            'group_id': self.txid_claim,
            'label': 'Claim transaction',
            'group_label': 'Reverse swap 0.0006 tBTC',
        }}
        lightning_history = {payment_hash: LightningHistoryItem(
            type='payment', payment_hash=payment_hash, preimage=None, amount_msat=-61_000_000, fee_msat=0,
            group_id=self.txid_claim, timestamp=int(time.time()), label='', direction=None)}
        for patcher in (
                patch.object(lnworker.swap_manager, 'get_groups_for_onchain_history', return_value=swap_groups),
                patch.object(lnworker, 'get_lightning_history', return_value=lightning_history)):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.model = QETransactionListModel(self.wallet)
        self.addCleanup(delete_qobject, self.model)
        self.assertEqual(2, len(self._row(self.txid_claim)['children']))
        self.assertEqual('Reverse swap 0.0006 tBTC', self._row(self.txid_claim)['label'])

    def _row(self, key: str) -> dict:
        for item in self.model.tx_history:
            if item['key'] == key:
                return item
        raise Exception(f'no row for {key=}')

    async def test_address_label_updates_tx_label_derived_from_it(self):
        self.wallet.set_label(self.addr_a, 'rent')
        self.assertEqual('rent', self._row(self.txid_x)['label'])

    async def test_address_label_keeps_group_label(self):
        # the claim tx pays to B, so its label may derive from the label of B
        self.wallet.set_label(self.addr_b, 'savings')
        self.assertEqual('Reverse swap 0.0006 tBTC', self._row(self.txid_claim)['label'])

    async def test_tx_label_keeps_group_label(self):
        self.wallet.set_label(self.txid_claim, 'my claim')
        self.assertEqual('Reverse swap 0.0006 tBTC', self._row(self.txid_claim)['label'])
        self.wallet.set_label(self.txid_claim, None)
        self.assertEqual('Reverse swap 0.0006 tBTC', self._row(self.txid_claim)['label'])


class TestQETransactionListModelNewDay(ElectrumTestCase):
    """Platurum (BR-554): a model that computed its rows' dates on one day shows the next day's dates — after midnight
    (its clock, read once a minute; a view shown again) and after the time zone changed — by announcing the rows whose
    section or date changed, without rebuilding the list: no reset, no row inserted, removed or moved. The day is the
    model's clock (QETransactionListModel.today, set here); the dates are literals of the brief's rule (Russian)"""
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.addClassCleanup(gc.collect)
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.config.LOCALIZATION_LANGUAGE = 'ru_RU'
        self.wallet = restore_wallet_from_text__for_unittest(
            'bitter grass shiver impose acquire brush forget axis eager alone wine silver',
            path=None, config=self.config, gap_limit=4)['wallet']
        self.addr_a = self.wallet.get_receiving_addresses()[0]
        self.txid_x = receive_incoming_tx(self.wallet, '11', [(self.addr_a, 30_000)])  # unverified: no date
        times = {'aa': datetime(2026, 12, 11, 9, 0), 'bb': datetime(2026, 12, 10, 23, 0),
                 'cc': datetime(2026, 11, 20, 12, 0)}
        self.keys = {name: name * 32 for name in times}
        lightning_history = {h: LightningHistoryItem(
            type='payment', payment_hash=h, preimage=None, amount_msat=5_000_000, fee_msat=0, group_id=None,
            timestamp=int(times[name].timestamp()), label='', direction=None) for name, h in self.keys.items()}
        self.day = date(2026, 12, 11)
        for patcher in (
                patch.object(self.wallet.lnworker, 'get_lightning_history', return_value=lightning_history),
                patch.object(QETransactionListModel, 'today', side_effect=lambda: self.day)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.model = QETransactionListModel(self.wallet)
        self.addCleanup(delete_qobject, self.model)
        self.signals = []
        m = self.model
        m.modelReset.connect(lambda: self.signals.append('reset'))
        m.rowsInserted.connect(lambda *a: self.signals.append('inserted'))
        m.rowsRemoved.connect(lambda *a: self.signals.append('removed'))
        m.rowsMoved.connect(lambda *a: self.signals.append('moved'))
        m.layoutChanged.connect(lambda *a: self.signals.append('layout'))
        m.datesAboutToChange.connect(lambda: self.signals.append('about'))
        m.datesChanged.connect(lambda: self.signals.append('changed'))
        m.dataChanged.connect(lambda a, b, roles: self.signals.append(
            ('data', a.row(), b.row(), sorted(m._ROLE_NAMES[r - m._ROLE_KEYS[0]] for r in roles))))

    def _rows(self):
        return [(item['key'], item.get('section'), item.get('date')) for item in self.model.tx_history]

    def _row(self, name):
        return [r for r in self._rows() if r[0] == self.keys[name]][0][1:]

    async def test_the_rows_of_the_day_the_model_was_built(self):
        self.assertEqual(self._row('aa'), ('today', '09:00'))
        self.assertEqual(self._row('bb'), ('Декабрь 2026', '10 дек, 23:00'))
        self.assertEqual(self._row('cc'), ('Ноябрь 2026', '20 нояб, 12:00'))

    async def test_the_same_day_changes_nothing(self):
        before = self._rows()
        self.model.refreshDates()
        self.model._clock.timeout.emit()
        self.model.initModel()
        self.assertEqual(self.signals, [])
        self.assertEqual(self._rows(), before)

    async def test_midnight_while_open(self):
        before = self._rows()
        self.day = date(2026, 12, 12)
        self.model._clock.timeout.emit()  # the minute's tick of the open app
        self.assertEqual(self._row('aa'), ('Декабрь 2026', '11 дек, 09:00'))
        self.assertEqual(self._row('bb'), ('Декабрь 2026', '10 дек, 23:00'))
        self.assertEqual(self._row('cc'), ('Ноябрь 2026', '20 нояб, 12:00'))
        row = [k for k, _, _ in before].index(self.keys['aa'])
        self.assertEqual(self.signals, ['about', ('data', row, row, ['date', 'section']), 'changed'])
        # the same rows in the same order; the rows without a time (unverified) untouched
        self.assertEqual([k for k, _, _ in self._rows()], [k for k, _, _ in before])
        unverified = [r for r in before if r[0] == self.txid_x]
        self.assertEqual(len(unverified), 1)
        self.assertEqual([r for r in self._rows() if r[0] == self.txid_x], unverified)

    async def test_shown_again_on_another_day(self):
        self.day = date(2027, 1, 2)  # the app came back to the front: a tab shown asks the model (initModel)
        self.model.initModel()
        self.assertEqual(self._row('aa'), ('Декабрь 2026', '11 дек 2026, 09:00'))
        self.assertEqual(self._row('cc'), ('Ноябрь 2026', '20 нояб 2026, 12:00'))
        self.assertNotIn('reset', self.signals)
        self.assertNotIn('inserted', self.signals)
        self.assertEqual(self.signals.count('about'), 1)
        self.assertEqual(self.signals.count('changed'), 1)

    async def test_the_clock_is_read_once_a_minute(self):
        # the brief: no timer more often than once a minute
        self.assertEqual(self.model._clock.interval(), 60_000)
        self.assertTrue(self.model._clock.isActive())
        self.assertFalse(self.model._clock.isSingleShot())

    async def test_a_new_time_zone(self):
        # the phone's time zone changed (POSIX TZ strings: no zone database needed): a payment of 22:00 UTC is 07:00 the
        # next day in Tokyo; the day of the clock is the same, the hour of the row is not
        old_tz = os.environ.get('TZ')

        def restore():
            if old_tz is None:
                os.environ.pop('TZ', None)
            else:
                os.environ['TZ'] = old_tz
            time.tzset()
        self.addCleanup(restore)
        os.environ['TZ'] = 'UTC0'
        time.tzset()
        ts = int(datetime(2026, 12, 10, 22, 0, tzinfo=timezone.utc).timestamp())
        self.wallet.lnworker.get_lightning_history.return_value[self.keys['cc']] = LightningHistoryItem(
            type='payment', payment_hash=self.keys['cc'], preimage=None, amount_msat=5_000_000, fee_msat=0,
            group_id=None, timestamp=ts, label='', direction=None)
        self.day = date(2026, 12, 20)
        self.model.initModel(True)
        self.assertEqual(self._row('cc'), ('Декабрь 2026', '10 дек, 22:00'))
        self.signals.clear()
        os.environ['TZ'] = 'JST-9'  # (the model calls time.tzset itself)
        self.model._clock.timeout.emit()
        self.assertEqual(self._row('cc'), ('Декабрь 2026', '11 дек, 07:00'))
        self.assertNotIn('reset', self.signals)
        self.assertEqual(self.signals.count('changed'), 1)
