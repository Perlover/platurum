"""Platurum, track app-texts (BR-203, BR-213, BR-214): what the first release's user reads is true and grammatical.

Where the expected values come from. From outside the code: the English texts are written here by hand (the brief:
the English expiry output stays byte for byte as before the track — the literals below are the outputs of the base
d5f241aca, typed by hand from the bucket rules of util.delta_time_str; the channel state words are the brief's
decision 4, one per core value of lnchannel.ChannelState / PeerState / 'FORCE-CLOSING', written here); the company
name is the key DN's spelling (contrib/platurum/release/release-key.sh); the Electrum label "Expires" per language is
Electrum's catalog at the submodule commit 687a38c82 (a recorded text: the tests run without Electrum's catalog, so a
stand-in catalog holding only that entry plays Electrum's part). NOT from outside: the Russian and the per-language
phrases are the reviewed catalog's own texts pinned as of this track (a regression trap that turns red on any change of
the text, not a proof of its meaning; the meaning rests on the track's readers and blind back translation, recorded
in contrib/platurum/locale/money-review/ and the track's report).

Behaviour (the real code):
- TestExpiryEnglish: the real Invoice.get_status_str (invoices.py: _('Expires') + ' ' + util.age) of an unpaid invoice
  expiring in 1 hour, 5 hours and 3 days, and util.age of a future time at every bucket, in English: byte for byte the
  base's text; the past («… ago») unchanged. Fix round 1 (review finding 2): util.age at the edges of every bucket and
  at its rounding points (EN_EDGES, typed by hand from the base's rules), the future and the past, include_seconds
  both ways.
- TestExpiryInEveryLanguage: the shipped fork catalog (contrib/platurum/locale/po compiled by the shipped compiler)
  over a stand-in Electrum catalog of the one label; per language the phrase of the real get_status_str at 1 hour is
  the pinned one; at every bucket and every plural form the language reaches, the future text is the fork's own (not
  the English) and carries the number; Russian: the whole table pinned.
- TestChannelStateWords: platurum_messages.channel_state_text for every core value in English (the brief's words),
  in Russian (pinned), and in every language of the catalog: a translation, never a Latin code, never the English; an
  unknown value is shown as it comes. The real QEChannelListModel and QEChannelDetails over real channels (OPEN, a
  disconnected peer, an unconfirmed force-close, CLOSED): `state` stays the core's value, `state_text` / `stateText`
  the word. Fix round 1 (review finding 3): the values the core can give — from its enums, and from a real channel
  put in every ChannelState x PeerState with and without an unconfirmed closing transaction — are the keys of
  STATE_EN, each with its word (a state a later Electrum adds turns them red).
- TestDelegateShowsTheWord: the real M3ChannelDelegate in the scene runner of test_qml_amounts_never_cut: the row
  shows the role state_text, not the code; the colour follows the raw state (m3.success for OPEN only).
- TestTermsNotAskedAgain: a config that accepted version 1 reads as accepted (QEConfig.termsOfUseAccepted): the new
  publisher's name does not ask again.
- TestAboutDeveloperInEveryLanguage: About|Developer is translated in every language of the catalog.
- TestUnverifiedOpeningInEveryLanguage (BR-666, locale-490): the real qechannelgate._unverified_text through the real
  loader over the shipped fork catalog: the English as typed here, the languages the brief names as the track approved
  them, and no language of the catalog shows the English.

Linters (they read product sources as text): TestDetailsPageStateRow — the State row of ChannelDetailsPage.qml cut out
as text and run over a stand-in channeldetails (the page needs the whole app); TestNoOldPublisher — no 'Gracias' in
electrum/ (Python and QML) nor in an active entry of contrib/platurum/locale/po (obsolete entries and the money
journal's history rows are not looked at).
"""
import glob
import os
import re
import time
import unittest
from datetime import timedelta

from electrum import i18n, util
from electrum.invoices import Invoice, PR_UNPAID
from electrum.lnchannel import ChannelState, PeerState

from .. import ElectrumTestCase
from ..i18n_fixtures import LoaderStateMixin, TOOL, po_text
from . import test_qml_amounts_never_cut as runner
from .qt_util import create_qcoreapplication, delete_qobject

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
PO_DIR = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')

# the brief: «in English and in every one of the 34 languages» (the language files of contrib/platurum/locale/po)
CATALOG_LANGUAGES = ['ar_SA', 'bg_BG', 'cs_CZ', 'da_DK', 'de_DE', 'el_GR', 'eo_UY', 'es_ES', 'fa_IR', 'fr_FR', 'hu_HU',
                     'hy_AM', 'id_ID', 'it_IT', 'ja_JP', 'ky_KG', 'lv_LV', 'nb_NO', 'nl_NL', 'pl_PL', 'pt_BR', 'pt_PT',
                     'ro_RO', 'ru_RU', 'sk_SK', 'sl_SI', 'sv_SE', 'ta_IN', 'th_TH', 'tr_TR', 'uk_UA', 'vi_VN', 'zh_CN',
                     'zh_TW']

# util.age of a future time, at a distance per bucket (seconds), and the English the base gave (typed by hand)
SINCE = 1767268800  # any fixed instant (2026-01-01)
EN_FUTURE = [
    (1, True, 'in 1 second'), (2, True, 'in 2 seconds'), (10, False, 'in less than a minute'),
    (60, True, 'in about 1 minute'), (7 * 60, True, 'in about 7 minutes'), (3600, True, 'in about 1 hour'),
    (5 * 3600, True, 'in about 5 hours'), (30 * 3600, True, 'in about 1 day'), (3 * 86400, True, 'in about 3 days'),
    (45 * 86400, True, 'in about 1 month'), (4 * 30 * 86400, True, 'in about 4 months'),
    (400 * 86400, True, 'in about 1 year'), (3 * 365 * 86400, True, 'in over 3 years'),
]
EN_PAST = [(7 * 60, 'about 7 minutes ago'), (3600, 'about 1 hour ago'), (3 * 86400, 'about 3 days ago')]

# fix round 1 (review finding 2): util.age at the edges of the buckets and at the rounding points, in English, the
# future and the past; typed by hand from the base d5f241aca (delta_time_str: s = whole seconds of the distance,
# m = round(s / 60); m == 0: "{s} seconds" with include_seconds, else "less than a minute"; m < 45 minutes; < 90
# "about 1 hour"; < 1440 hours = round(m / 60); < 2880 "about 1 day"; < 43220 days = round(m / 1440); < 86400 "about
# 1 month"; < 525600 months = round(m / 43200); < 1051200 "about 1 year"; else years = round(m / 525600); round is
# Python's, a half to the even number; age: "in {}" for the future and a distance of 0, "{} ago" for the past).
# (seconds, include_seconds, the future, the past; None: no past at a distance of 0)
EN_EDGES = [
    (0, True, 'in 0 seconds', None),
    (0, False, 'in less than a minute', None),
    (1, True, 'in 1 second', '1 second ago'),
    (29, True, 'in 29 seconds', '29 seconds ago'),
    (30, True, 'in 30 seconds', '30 seconds ago'),  # m = round(0.5) = 0
    (30, False, 'in less than a minute', 'less than a minute ago'),
    (31, True, 'in about 1 minute', 'about 1 minute ago'),
    (31, False, 'in about 1 minute', 'about 1 minute ago'),
    (89, True, 'in about 1 minute', 'about 1 minute ago'),
    (90, True, 'in about 2 minutes', 'about 2 minutes ago'),  # round(1.5) = 2
    (150, True, 'in about 2 minutes', 'about 2 minutes ago'),  # round(2.5) = 2
    (151, True, 'in about 3 minutes', 'about 3 minutes ago'),
    (44 * 60 + 30, True, 'in about 44 minutes', 'about 44 minutes ago'),  # round(44.5) = 44
    (44 * 60 + 31, True, 'in about 1 hour', 'about 1 hour ago'),  # m = 45
    (89 * 60 + 29, True, 'in about 1 hour', 'about 1 hour ago'),  # m = 89
    (89 * 60 + 30, True, 'in about 2 hours', 'about 2 hours ago'),  # m = round(89.5) = 90, round(1.5) = 2
    (89 * 60 + 30, False, 'in about 2 hours', 'about 2 hours ago'),
    (89 * 60 + 59, True, 'in about 2 hours', 'about 2 hours ago'),  # m = 90
    (150 * 60, True, 'in about 2 hours', 'about 2 hours ago'),  # round(2.5) = 2
    (151 * 60, True, 'in about 3 hours', 'about 3 hours ago'),
    (210 * 60, True, 'in about 4 hours', 'about 4 hours ago'),  # round(3.5) = 4
    (1409 * 60, True, 'in about 23 hours', 'about 23 hours ago'),
    (1410 * 60, True, 'in about 24 hours', 'about 24 hours ago'),  # round(23.5) = 24
    (1439 * 60 + 29, True, 'in about 24 hours', 'about 24 hours ago'),  # m = 1439
    (1439 * 60 + 30, True, 'in about 1 day', 'about 1 day ago'),  # m = round(1439.5) = 1440
    (2879 * 60 + 29, True, 'in about 1 day', 'about 1 day ago'),
    (2879 * 60 + 30, True, 'in about 2 days', 'about 2 days ago'),  # m = 2880
    (3600 * 60, True, 'in about 2 days', 'about 2 days ago'),  # 2.5 days: round(2.5) = 2
    (3744 * 60, True, 'in about 3 days', 'about 3 days ago'),  # 2.6 days
    (5040 * 60, True, 'in about 4 days', 'about 4 days ago'),  # 3.5 days: round(3.5) = 4
    (43219 * 60, True, 'in about 30 days', 'about 30 days ago'),
    (43220 * 60, True, 'in about 1 month', 'about 1 month ago'),
    (86399 * 60, True, 'in about 1 month', 'about 1 month ago'),
    (86400 * 60, True, 'in about 2 months', 'about 2 months ago'),
    (108000 * 60, True, 'in about 2 months', 'about 2 months ago'),  # 2.5 months: round(2.5) = 2
    (151200 * 60, True, 'in about 4 months', 'about 4 months ago'),  # 3.5 months: round(3.5) = 4
    (525599 * 60, True, 'in about 12 months', 'about 12 months ago'),
    (525600 * 60, True, 'in about 1 year', 'about 1 year ago'),
    (1051199 * 60, True, 'in about 1 year', 'about 1 year ago'),
    (1051200 * 60, True, 'in over 2 years', 'over 2 years ago'),
    (1314000 * 60, True, 'in over 2 years', 'over 2 years ago'),  # 2.5 years: round(2.5) = 2
    (1839600 * 60, True, 'in over 4 years', 'over 4 years ago'),  # 3.5 years: round(3.5) = 4
]

# Electrum's label "Expires" at the submodule commit 687a38c82 (electrum/locale/locale/<lang>/electrum.po), recorded;
# None: Electrum's catalog has none (the fork's own entry, or English, shows)
EXPIRES_ELECTRUM = {
    'ar_SA': 'ينتهي', 'bg_BG': 'Валидност', 'cs_CZ': 'Expiruje', 'da_DK': 'Udløber', 'de_DE': 'Läuft ab', 'el_GR': 'Λήγει',
    'eo_UY': None, 'es_ES': 'Expira', 'fa_IR': 'انقضا', 'fr_FR': 'Expire', 'hu_HU': 'Lejárat', 'hy_AM': 'Լրանում է',
    'id_ID': 'Kedaluwarsa', 'it_IT': 'Scade', 'ja_JP': '有効期限', 'ky_KG': None, 'lv_LV': 'Beidzas', 'nb_NO': 'Utløper',
    'nl_NL': 'Verloopt', 'pl_PL': 'Wygasa', 'pt_BR': 'Expira', 'pt_PT': 'Caduca', 'ro_RO': 'Expiră', 'ru_RU': 'Истекает',
    'sk_SK': 'Platnosť vyprší', 'sl_SI': None, 'sv_SE': 'Förfaller', 'ta_IN': None, 'th_TH': None, 'tr_TR': 'Sona eriyor',
    'uk_UA': 'Завершується', 'vi_VN': None, 'zh_CN': '有效期', 'zh_TW': '過期',
}

# the brief, decision 4: the words for the core's values (lnchannel.ChannelState names, 'FORCE-CLOSING', the PeerState
# names an open channel shows for a peer that is not GOOD)
STATE_EN = {
    'PREOPENING': 'Negotiating', 'OPENING': 'Opening', 'FUNDED': 'Funding confirmed', 'OPEN': 'Open',
    'SHUTDOWN': 'Shutting down', 'CLOSING': 'Closing', 'FORCE_CLOSING': 'Force-closing', 'FORCE-CLOSING': 'Force-closing',
    'REQUESTED_FCLOSE': 'Force-close requested', 'WE_ARE_TOXIC': 'Outdated state', 'CLOSED': 'Closed',
    'REDEEMED': 'Redeemed', 'DISCONNECTED': 'No connection', 'REESTABLISHING': 'Reconnecting', 'BAD': 'Connection error',
}


def _future(seconds, include_seconds=True):
    return util.age(SINCE + seconds, since_date=util.datetime.fromtimestamp(SINCE), include_seconds=include_seconds)


def _past(seconds):
    return util.age(SINCE - seconds, since_date=util.datetime.fromtimestamp(SINCE))


def _at(seconds, include_seconds):
    """util.age of a time `seconds` away (negative: in the past), the distance exact in any time zone: since_date is
    the local time of the moment minus the distance (no clock change between the two)"""
    when = SINCE + seconds
    since = util.datetime.fromtimestamp(when) - timedelta(seconds=seconds)
    return util.age(when, since_date=since, include_seconds=include_seconds)


def _fork_text(ctx, msgid):
    """the text of the fork catalog's own entry for (ctx, msgid) in the language set now, or None"""
    catalog = getattr(i18n._fork_language, '_catalog', None) or {}
    return catalog.get(msgid if ctx is None else f'{ctx}\x04{msgid}')


def _fork_has(ctx, msgid):
    return bool(_fork_text(ctx, msgid))


def _unpaid(exp_seconds):
    """an unpaid on-chain invoice created now that expires in exp_seconds (a real Invoice)"""
    return Invoice(amount_msat=10_000_000, message='', time=int(time.time()), exp=exp_seconds, outputs=[], height=0,
                   lightning_invoice=None)


class TestExpiryEnglish(ElectrumTestCase):

    def test_the_status_of_an_unpaid_invoice(self):
        self.assertEqual('Expires in about 1 hour', _unpaid(3600).get_status_str(PR_UNPAID))
        self.assertEqual('Expires in about 5 hours', _unpaid(5 * 3600).get_status_str(PR_UNPAID))
        self.assertEqual('Expires in about 3 days', _unpaid(3 * 86400).get_status_str(PR_UNPAID))

    def test_every_bucket_of_the_future(self):
        self.assertEqual([en for _s, _inc, en in EN_FUTURE], [_future(s, inc) for s, inc, _en in EN_FUTURE])

    def test_the_past_is_unchanged(self):
        self.assertEqual([en for _s, en in EN_PAST], [_past(s) for s, _en in EN_PAST])

    def test_the_edges_and_the_rounding_are_the_base_s(self):
        """fix round 1 (review finding 2): EN_EDGES, the future and the past"""
        self.assertEqual([(s, inc, future) for s, inc, future, _p in EN_EDGES],
                         [(s, inc, _at(s, inc)) for s, inc, _f, _p in EN_EDGES])
        self.assertEqual([(s, inc, past) for s, inc, _f, past in EN_EDGES if past is not None],
                         [(s, inc, _at(-s, inc)) for s, inc, _f, past in EN_EDGES if past is not None])


class _Shipped(LoaderStateMixin):

    def install_language(self, lang):
        """the shipped fork catalog of lang over a stand-in Electrum catalog holding only Electrum's label "Expires"
        of that language (recorded); returns the language's Plural-Forms"""
        pf = TOOL.PLURAL_FORMS[lang]
        self._n += 1
        fork = os.path.join(self.tmp, f'fork-{self._n}')
        TOOL.compile_po(os.path.join(PO_DIR, f'{lang}.po'), os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
        label = EXPIRES_ELECTRUM[lang]
        ele = self.compile_dir('electrum', lang, po_text([{'id': 'Expires', 'str': label}] if label else [], pf, lang))
        i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, ele
        i18n.set_language(lang)
        return pf


# the reviewed catalog's texts pinned as of this track (regression trap; see the docblock): the Russian future at the
# distances of EN_FUTURE (+ 21 hours: the form of 21), the Russian state words, and per language the phone's line for
# an invoice that expires in 1 hour (the label of the language + its "in about 1 hour")
RU_FUTURE = ['через 1 секунду', 'через 2 секунды', 'менее чем через минуту', 'примерно через 1 минуту',
             'примерно через 7 минут', 'примерно через 1 час', 'примерно через 5 часов', 'примерно через 1 день',
             'примерно через 3 дня', 'примерно через 1 месяц', 'примерно через 4 месяца', 'примерно через 1 год',
             'более чем через 3 года']
RU_STATES = {
    'PREOPENING': 'Согласование', 'OPENING': 'Открывается', 'FUNDED': 'Финансирование подтверждено', 'OPEN': 'Открыт',
    'SHUTDOWN': 'Начато закрытие', 'CLOSING': 'Закрывается', 'FORCE_CLOSING': 'Принудительное закрытие',
    'FORCE-CLOSING': 'Принудительное закрытие', 'REQUESTED_FCLOSE': 'Запрошено принудительное закрытие',
    'WE_ARE_TOXIC': 'Устаревшее состояние', 'CLOSED': 'Закрыт', 'REDEEMED': 'Средства возвращены',
    'DISCONNECTED': 'Нет подключения', 'REESTABLISHING': 'Переподключение', 'BAD': 'Ошибка подключения',
}
ONE_HOUR = {
    'ar_SA': 'ينتهي بعد حوالي ساعة', 'bg_BG': 'Изтича след около 1 час', 'cs_CZ': 'Expiruje za přibližně 1 hodinu',
    'da_DK': 'Udløber om ca. 1 time', 'de_DE': 'Läuft ab in ungefähr 1 Stunde', 'el_GR': 'Λήγει σε περίπου 1 ώρα',
    'eo_UY': 'Eksvalidiĝas post ĉirkaŭ 1 horo', 'es_ES': 'Expira dentro de aproximadamente 1 hora',
    'fa_IR': 'انقضا در حدود 1 ساعت دیگر', 'fr_FR': 'Expire dans environ 1 heure',
    'hu_HU': 'Lejárat körülbelül 1 óra múlva', 'hy_AM': 'Լրանում է մոտ 1 ժամ հետո',
    'id_ID': 'Kedaluwarsa dalam sekitar 1 jam', 'it_IT': 'Scade tra circa 1 ora', 'ja_JP': '有効期限 あと約1時間',
    'ky_KG': 'Мөөнөтүнүн бүтүшү болжол менен 1 сааттан кийин', 'lv_LV': 'Beidzas pēc aptuveni 1 stundas',
    'nb_NO': 'Utløper om omtrent 1 time', 'nl_NL': 'Verloopt over ongeveer 1 uur',
    'pl_PL': 'Wygasa za mniej więcej 1 godzinę', 'pt_BR': 'Expira em cerca de 1 hora',
    'pt_PT': 'Caduca daqui a cerca de 1 hora', 'ro_RO': 'Expiră în aproximativ 1 oră',
    'ru_RU': 'Истекает примерно через 1 час', 'sk_SK': 'Platnosť vyprší približne o 1 hodinu',
    'sl_SI': 'Poteče čez približno 1 uro', 'sv_SE': 'Löper ut om ungefär 1 timme',
    'ta_IN': 'காலாவதி சுமார் 1 மணிநேரத்தில்', 'th_TH': 'หมดอายุ ในอีกประมาณ 1 ชั่วโมง',
    'tr_TR': 'Sona erme yaklaşık 1 saat sonra', 'uk_UA': 'Спливає приблизно через 1 годину',
    'vi_VN': 'Hết hạn sau khoảng 1 giờ', 'zh_CN': '有效期 还剩大约 1 小时', 'zh_TW': '到期 大約 1 小時後',
}
# the counted buckets of util.delta_time_str and a distance (seconds) for a count n in each (hand-written thresholds)
COUNTED = {'seconds': (range(1, 30), lambda n: n), 'minutes': (range(1, 45), lambda n: n * 60),
           'hours': (range(2, 24), lambda n: n * 3600), 'days': (range(2, 31), lambda n: n * 86400),
           'months': (range(2, 12), lambda n: n * 30 * 86400), 'years': (range(2, 30), lambda n: n * 365 * 86400)}
SINGLE = [(10, False), (3600, True), (30 * 3600, True), (45 * 86400, True), (400 * 86400, True)]


class TestExpiryInEveryLanguage(_Shipped):

    def test_the_line_of_an_invoice_expiring_in_1_hour(self):
        for lang in CATALOG_LANGUAGES:
            self.install_language(lang)
            with self.subTest(lang=lang):
                self.assertEqual(ONE_HOUR[lang], _unpaid(3600).get_status_str(PR_UNPAID))

    def test_every_bucket_and_form_is_the_forks_own_text_with_its_number(self):
        for lang in CATALOG_LANGUAGES:
            pf = self.install_language(lang)
            fn = TOOL.plural_function(pf)
            i18n.set_language('en_UK')
            english = {}
            for bucket, (ns, dist) in COUNTED.items():
                for n in ns:
                    english.setdefault((bucket, fn(n)), (n, _future(dist(n))))
            english_single = [_future(s, inc) for s, inc in SINGLE]
            self.install_language(lang)
            with self.subTest(lang=lang):
                # the state: every counted bucket was reached, with one n per plural form it reaches
                self.assertEqual(set(COUNTED), {bucket for bucket, _form in english})
                for (bucket, form), (n, en) in sorted(english.items()):
                    shown = _future(COUNTED[bucket][1](n))
                    self.assertNotEqual(en, shown, (bucket, n))
                    if not re.search(r'(^|\D)%d(\D|$)' % n, shown):
                        self.assertIn(n, (1, 2), (bucket, n, shown))  # only a form of one number may drop it
                for (s, inc), en in zip(SINGLE, english_single):
                    self.assertNotEqual(en, _future(s, inc), s)

    def test_russian(self):
        self.install_language('ru_RU')
        self.assertEqual(RU_FUTURE, [_future(s, inc) for s, inc, _en in EN_FUTURE])
        self.assertEqual('примерно через 21 час', _future(21 * 3600))
        self.assertEqual('Истекает примерно через 5 часов', _unpaid(5 * 3600).get_status_str(PR_UNPAID))


class TestCatalogLanguages(unittest.TestCase):

    def test_the_languages_are_the_catalogs(self):
        self.assertEqual(CATALOG_LANGUAGES, sorted(os.path.basename(p)[:-3] for p in glob.glob(PO_DIR + '/*.po')))
        self.assertEqual(34, len(CATALOG_LANGUAGES))
        self.assertEqual(sorted(EXPIRES_ELECTRUM), CATALOG_LANGUAGES)


class TestChannelStateWords(LoaderStateMixin):

    def test_english(self):
        from electrum.gui.qml.platurum_messages import channel_state_text
        i18n.set_language('en_UK')
        self.assertEqual(STATE_EN, {code: channel_state_text(code) for code in STATE_EN})

    def test_russian(self):
        from electrum.gui.qml.platurum_messages import channel_state_text
        self.install_shipped_fork('ru_RU')
        self.assertEqual(RU_STATES, {code: channel_state_text(code) for code in STATE_EN})

    def test_an_unknown_value_is_shown_as_it_comes(self):
        from electrum.gui.qml.platurum_messages import channel_state_text
        self.assertEqual('SOMETHING_NEW', channel_state_text('SOMETHING_NEW'))

    def test_every_value_of_the_core_has_its_word(self):
        """fix round 1 (review finding 3): the values get_state_for_GUI can give, from the core's enums (every
        ChannelState name, every PeerState name but GOOD, the special 'FORCE-CLOSING' of
        AbstractChannel.get_state_for_GUI), are the values of STATE_EN, and each shows its word, not itself: a state or
        a peer state a later Electrum adds turns this red instead of showing a Latin code"""
        from electrum.gui.qml.platurum_messages import channel_state_text
        core = ({s.name for s in ChannelState} | {p.name for p in PeerState if p != PeerState.GOOD}
                | {'FORCE-CLOSING'})
        self.assertEqual(sorted(STATE_EN), sorted(core))
        i18n.set_language('en_UK')
        self.assertEqual({v: STATE_EN.get(v) for v in sorted(core)}, {v: channel_state_text(v) for v in sorted(core)})

    def test_every_language_shows_a_translated_word(self):
        from electrum.gui.qml.platurum_messages import channel_state_text
        for lang in CATALOG_LANGUAGES:
            self.install_shipped_fork(lang)
            words = {code: channel_state_text(code) for code in STATE_EN}
            with self.subTest(lang=lang):
                self.assertEqual([], [c for c, w in words.items() if re.fullmatch(r'[A-Z_-]+', w)])
                # every word is the fork's own entry (a word equal to the English, nl «Open», is a translation too)
                self.assertEqual([], [c for c in STATE_EN if not _fork_has('ChannelState', STATE_EN[c])])
                self.assertEqual([], [c for c, w in words.items() if w == '' or w != _fork_text('ChannelState',
                                                                                                 STATE_EN[c])])
                self.assertEqual(words['FORCE_CLOSING'], words['FORCE-CLOSING'])
                self.assertEqual(len(set(STATE_EN.values())), len(set(words.values())), words)


class TestChannelModelsCarryBoth(ElectrumTestCase):
    """the real QEChannelListModel and QEChannelDetails over real channels (tests/lnhelpers.create_test_channels), in
    English: `state` is the core's value (what the QML compares), `state_text` / `stateText` the word"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        from ..lnhelpers import create_test_channels
        self.alice_lw = self.create_mock_lnwallet(name='alice')
        self.bob_lw = self.create_mock_lnwallet(name='bob')
        self.chans = {}
        for name in ('open', 'disconnected', 'unconfirmed_close', 'closed'):
            bob_side, _alice_side = create_test_channels(alice_lnwallet=self.bob_lw, bob_lnwallet=self.alice_lw)
            self.bob_lw._add_channel(bob_side)
            bob_side.peer_state = PeerState.GOOD
            self.chans[name] = bob_side
        self.chans['disconnected'].peer_state = PeerState.DISCONNECTED
        self.chans['unconfirmed_close'].unconfirmed_closing_txid = 'ab' * 32
        self.chans['closed']._state = ChannelState.CLOSED
        i18n.set_language('en_UK')

    EXPECTED = {'open': ('OPEN', 'Open'), 'disconnected': ('DISCONNECTED', 'No connection'),
                'unconfirmed_close': ('FORCE-CLOSING', 'Force-closing'), 'closed': ('CLOSED', 'Closed')}

    def test_the_states_were_produced(self):
        self.assertEqual({n: e[0] for n, e in self.EXPECTED.items()},
                         {n: c.get_state_for_GUI() for n, c in self.chans.items()})

    def test_every_value_a_real_channel_gives_has_its_word(self):
        """fix round 1 (review finding 3): a real channel in every ChannelState x every PeerState, with and without an
        unconfirmed closing transaction — every value its get_state_for_GUI gives is a value of STATE_EN and shows its
        word"""
        from electrum.gui.qml.platurum_messages import channel_state_text
        chan = self.chans['open']
        given = set()
        for cs in ChannelState:
            for ps in PeerState:
                for closing in (None, 'ab' * 32):
                    chan._state, chan.peer_state, chan.unconfirmed_closing_txid = cs, ps, closing
                    given.add(chan.get_state_for_GUI())
        self.assertEqual(sorted(STATE_EN), sorted(given))
        self.assertEqual({v: STATE_EN.get(v) for v in sorted(given)}, {v: channel_state_text(v) for v in sorted(given)})

    def test_the_list_model(self):
        from PyQt6.QtCore import Qt
        from electrum.gui.qml.qechannellistmodel import QEChannelListModel
        model = QEChannelListModel(self.bob_lw.wallet)
        self.addCleanup(delete_qobject, model)
        model.initModel()
        role = {n: Qt.ItemDataRole.UserRole + QEChannelListModel._ROLE_NAMES.index(n)
                for n in ('cid', 'state', 'state_text')}
        rows = {}
        for i in range(model.rowCount(None)):
            idx = model.index(i, 0)
            rows[model.data(idx, role['cid'])] = (model.data(idx, role['state']), model.data(idx, role['state_text']))
        self.assertEqual({c.channel_id.hex(): self.EXPECTED[n] for n, c in self.chans.items()}, rows)

    def test_the_channel_page_object(self):
        from electrum.gui.qml.qechanneldetails import QEChannelDetails
        from electrum.gui.qml.qewallet import QEWallet
        qw = QEWallet(self.bob_lw.wallet)
        self.addCleanup(delete_qobject, qw)
        got = {}
        for n, c in self.chans.items():
            ds = QEChannelDetails()
            self.addCleanup(delete_qobject, ds)
            self.addCleanup(ds.unregister_callbacks)
            ds.wallet = qw
            ds.channelid = c.channel_id.hex()
            got[n] = (ds.state, ds.stateText)
        self.assertEqual(self.EXPECTED, got)


_DELEGATE_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 2000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    Column {
        width: parent.width
        M3ChannelDelegate { id: channel; width: parent.width }
    }
''' + runner._MEASURE + r'''
    function _find(item, text) {
        if (!item) return null
        if (item.lineCount !== undefined && ('' + item.text) === text) return item
        for (var i = 0; i < item.children.length; i++) {
            var f = _find(item.children[i], text)
            if (f) return f
        }
        if (item.contentItem && item.contentItem !== item) return _find(item.contentItem, text)
        return null
    }
    function measure() {
        var t = _find(channel, model.state_text)
        return JSON.stringify({ texts: boxes(channel).map(function(b) { return b.text }),
                                found: t !== null, success: t !== null && Qt.colorEqual(t.color, m3.success) })
    }
}
'''


def _delegate(state, state_text):
    script = runner._SCRIPT.replace("state='OPEN', state_code=3, state_text='Open',",
                                    f"state={state!r}, state_code=3, state_text={state_text!r},")
    assert script != runner._SCRIPT or (state, state_text) == ('OPEN', 'Open')
    saved = runner._SCRIPT
    runner._SCRIPT = script
    try:
        return runner.run_scene(_DELEGATE_SCENE, 100, 1.0, '150000', 'sat')
    finally:
        runner._SCRIPT = saved


class TestDelegateShowsTheWord(unittest.TestCase):
    """the real M3ChannelDelegate: the row shows state_text; the colour compares the raw state"""

    def test_an_open_channel(self):
        out = _delegate('OPEN', 'Открыт')
        self.assertIn('Открыт', out['texts'])
        self.assertNotIn('OPEN', out['texts'])
        self.assertEqual((True, True), (out['found'], out['success']))

    def test_a_disconnected_open_channel(self):
        out = _delegate('DISCONNECTED', 'Нет связи')
        self.assertIn('Нет связи', out['texts'])
        self.assertNotIn('DISCONNECTED', out['texts'])
        self.assertEqual((True, False), (out['found'], out['success']))


_STATE_ROW_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 600
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    QtObject { id: channeldetails; property string state: '%STATE%'; property string stateText: '%TEXT%' }
    Column {
        id: col
        width: parent.width
%ROW%
    }
''' + runner._MEASURE + r'''
    function measure() {
        var row = col.children[0]
        return JSON.stringify({ texts: boxes(col).map(function(b) { return b.text }),
                                success: Qt.colorEqual(row.valueColor, m3.success) })
    }
}
'''


def _state_row():
    """linter: the State row of ChannelDetailsPage.qml, cut out as text"""
    src = open(os.path.join(M3, 'ChannelDetailsPage.qml'), encoding='utf-8').read()
    at = src.index("label: qsTranslate('ChannelDetails', 'State')")
    start = src.rindex('M3DetailRow {', 0, at)
    end = src.index('\n                    }', at) + len('\n                    }')
    return src[start:end]


class TestDetailsPageStateRow(unittest.TestCase):
    """linter (the row is cut out of ChannelDetailsPage.qml as text) run over a stand-in channeldetails"""

    def _run(self, state, text):
        qml = (_STATE_ROW_SCENE.replace('%ROW%', _state_row()).replace('%STATE%', state).replace('%TEXT%', text))
        return runner.run_scene(qml, 100, 1.0, '150000', 'sat')

    def test_the_word_and_the_colour_of_the_raw_value(self):
        out = self._run('OPEN', 'Открыт')
        self.assertEqual(['State', 'Открыт'], out['texts'])
        self.assertIs(True, out['success'])
        out = self._run('DISCONNECTED', 'Нет связи')
        self.assertEqual(['State', 'Нет связи'], out['texts'])
        self.assertIs(False, out['success'])


class TestTermsNotAskedAgain(ElectrumTestCase):
    """BR-203 (brief decision 1): the version stays 1, so a config that accepted it is not asked again"""

    def test_an_acceptance_of_version_1_still_counts(self):
        from electrum.simple_config import SimpleConfig
        from electrum.gui.qml.qeconfig import QEConfig
        create_qcoreapplication(type(self))
        config = SimpleConfig({'electrum_path': self.electrum_path})
        config.TERMS_OF_USE_ACCEPTED = 1
        qc = QEConfig(config)
        self.addCleanup(delete_qobject, qc)
        # the singleton's class attribute too: a later QEConfig() of this process must not refuse (track open-gate, round 2)
        self.addCleanup(setattr, QEConfig, 'instance', None)
        self.assertIs(True, qc.termsOfUseAccepted)


class TestAboutDeveloperInEveryLanguage(LoaderStateMixin):

    def test_translated(self):
        for lang in CATALOG_LANGUAGES:
            self.install_shipped_fork(lang)
            with self.subTest(lang=lang):
                self.assertTrue(_fork_has('About|', 'Developer'))
                self.assertEqual(_fork_text('About|', 'Developer'), i18n._('Developer', context='About'))
                self.assertNotEqual('', i18n._('Developer', context='About'))


# BR-666 (locale-490): the refusal of a channel opening whose transaction failed the wallet's own signature check
# (qechannelgate._unverified_text). The English is the code's msgid typed here; the four languages the brief names are
# the texts the track approved (ru written by the track's author, de/ja/ar by its translators; each back-translated blind
# and judged OK, money-review/<lang>.tsv): a regression trap of the catalog, the meaning rests on that check.
UNVERIFIED_EN = ('The opening transaction did not pass its signature check and was not sent. Your funds have not '
                 'moved.')
UNVERIFIED = {
    'ru_RU': 'Транзакция открытия не прошла проверку подписей и не отправлена. Средства на месте.',
    'de_DE': 'Die Eröffnungstransaktion bestand die Signaturprüfung nicht und wurde nicht gesendet. Ihr Guthaben wurde '
             'nicht bewegt.',
    'ja_JP': 'オープンのトランザクションは署名の検証に失敗し、送信されていません。資金は移動していません。',
    'ar_SA': 'لم تجتز حوالة الفتح التحقق من التواقيع ولم تُرسَل. لم تتحرك أموالك.',
}


class TestUnverifiedOpeningInEveryLanguage(LoaderStateMixin):
    """the real text function through the real loader over the shipped fork catalog (no Electrum catalog: Electrum has
    no such key)"""

    def test_english(self):
        from electrum.gui.qml.qechannelgate import _unverified_text
        i18n.set_language('en_UK')
        self.assertEqual(UNVERIFIED_EN, _unverified_text())

    def test_the_languages_the_brief_names(self):
        from electrum.gui.qml.qechannelgate import _unverified_text
        for lang, text in UNVERIFIED.items():
            self.install_shipped_fork(lang)
            with self.subTest(lang=lang):
                self.assertEqual(text, _unverified_text())

    def test_no_language_of_the_catalog_shows_the_english(self):
        from electrum.gui.qml.qechannelgate import _unverified_text
        shown = {}
        for lang in CATALOG_LANGUAGES:
            self.install_shipped_fork(lang)
            shown[lang] = _unverified_text()
        self.assertEqual([], sorted(lang for lang, text in shown.items() if text == UNVERIFIED_EN))


class TestNoOldPublisher(unittest.TestCase):
    """linter (reads product sources and the catalog as text): brief acceptance 3"""

    def test_not_in_the_code(self):
        hits = []
        for pattern in ('electrum/**/*.py', 'electrum/**/*.qml'):
            for path in glob.glob(os.path.join(ROOT, pattern), recursive=True):
                if '/electrum/locale/' in path:
                    continue
                if 'Gracias' in open(path, encoding='utf-8', errors='replace').read():
                    hits.append(os.path.relpath(path, ROOT))
        self.assertEqual([], hits)

    def test_not_in_an_active_catalog_entry(self):
        hits = []
        for path in sorted(glob.glob(PO_DIR + '/*.po')):
            _h, entries = TOOL.parse_po(path)
            for e in entries:
                texts = [e.id or '', e.id_plural or '', e.prev_id or ''] + list(e.strs.values())
                if not e.obsolete and any('Gracias' in t for t in texts):
                    hits.append((os.path.basename(path), (e.id or '')[:40]))
        self.assertEqual([], hits)
        self.assertEqual(34, len(glob.glob(PO_DIR + '/*.po')))


if __name__ == '__main__':
    unittest.main()
