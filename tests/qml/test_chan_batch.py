"""Platurum, light-lane batch chan-batch (BR-177, BR-180; BR-179's cells: test_channel_event_no_wallet.py).

BR-177 — the words of the channel page and of its explanation windows in hy_AM, tr_TR, vi_VN, through the real
loader (electrum/i18n.py) over the committed fork catalogue compiled by the shipped compiler (tests/i18n_fixtures).
The expected texts are literals written by hand from the brief's item: ONE word for "capacity" (the section header
and the field and its window agree; in Armenian the word of capacity, not of throughput) and ONE word for "n/a" in
the six n/a states and in the two window sentences that quote the row's n/a.

BR-180 — the item «Limit per payment.» of the «Can receive» window says that each side limits an AMOUNT on its way
at once, not one payment at a time (the coordinator's addendum, acceptance 4; the English and Russian texts written
here by hand from it):
- L1  the real window (explain_money_scene.run_sheet over an empty map: the general items are drawn without one) in
      English and Russian draws the item with the new phrase, and the old phrase nowhere;
- L2  in every language of the committed catalogue (the real loader over the compiled fork catalogue) the new phrase is
      translated — not the English, not empty — and the old key has no entry left (it shows its English msgid).
- L3  (fix round 1, review F1) ONE name for that limit in every language of the committed catalogue (the real loader):
      the item's term without its final full stop, the card row of the channel's window and the counted row's
      sub-line «the node has … · limit per payment …» of the «Can receive» window say the same words (compared
      case-folded; the sub-line holds them), and none of the three is the English; in ru_RU and vi_VN the three texts
      are literals written by hand from the fix round's design (the item's new term carried into the other two), in
      ja_JP and th_TH the literals of the round's translator (the name read «per time / at a time» in its money
      round and was rewritten in all three).
- L4  (fix round 1, the coordinator's addition) the owner's misread wording «за раз» («at a time») is gone from the
      limit texts of ru_RU and uk_UA (the two languages that used it): the send card row «The node lets through at
      once», the «Lightning» window's sentence «… nodes limit each payment …», the send item's phrase, the receive
      item's term, card row and sub-line (the real loader); in ru_RU the send card row and the sentence are literals
      written by hand from that addition («за один платёж» — the words of ru's send item; «каждый платёж»).
"""
import os

from electrum import i18n

from .. import ElectrumTestCase
from ..i18n_fixtures import LoaderStateMixin, ROOT
from .explain_money_scene import run_sheet


# the six n/a states of the channel page (ChannelDetailsPage.qml naText / _naWord), English keys
NA_KEYS = ['n/a (offline)', 'n/a (connecting)', 'n/a (frozen)', 'n/a (trampoline)', 'n/a (closing)',
           'n/a (channel not open)']
OPENING = ('While the channel is opening this row says “n/a”, but this money is already in your Lightning balance.')
CLOSING = ('The channel is closing: this money is no longer in your Lightning balance, so the row says “n/a”; ≈ %1 '
           'will come back as regular (on-chain) bitcoin.')

# by hand (brief chan-batch, BR-177): per language the one capacity word, the one n/a word, the six n/a texts, and the
# quoted n/a of the two window sentences; OLD = the words the board item names as the second word ("throughput" in
# Armenian, "none" in all three), which none of these texts may hold any more
WORDS = {
    'hy_AM': dict(capacity='Տարողություն', header='Տարողություն և հարաբերակցություն',
                  na=['անհասանելի (անցանց)', 'անհասանելի (միանում է)', 'անհասանելի (սառեցված)',
                      'անհասանելի (տրամպլին)', 'անհասանելի (փակվում է)', 'անհասանելի (ալիքը բաց չէ)'],
                  quoted='«անհասանելի»', old=['Թողունակություն', 'չկա']),
    'tr_TR': dict(capacity='Kapasite', header='Kapasite ve oran',
                  na=['kullanılamaz (çevrimdışı)', 'kullanılamaz (bağlanıyor)', 'kullanılamaz (dondurulmuş)',
                      'kullanılamaz (trampoline)', 'kullanılamaz (kapanıyor)', 'kullanılamaz (kanal açık değil)'],
                  quoted='“kullanılamaz”', old=['yok']),
    'vi_VN': dict(capacity='Dung lượng', header='Dung lượng và tỷ lệ',
                  na=['không khả dụng (ngoại tuyến)', 'không khả dụng (đang kết nối)', 'không khả dụng (đã đóng băng)',
                      'không khả dụng (trampoline)', 'không khả dụng (đang đóng)', 'không khả dụng (kênh chưa mở)'],
                  quoted='“không khả dụng”', old=['không có']),
}


class TestChannelPageWords(LoaderStateMixin):

    def shown(self, lang):
        self.install_shipped_fork(lang)
        return dict(
            header=i18n._('Capacity and ratio', context='ChannelDetails|'),
            capacity=i18n._('Capacity', context='ChannelDetails|'),
            window_capacity=i18n._('Capacity', context='ExplainMoney|'),
            na=[i18n._(k, context='ChannelDetails|') for k in NA_KEYS],
            opening=i18n._(OPENING, context='ExplainMoney|'),
            closing=i18n._(CLOSING, context='ExplainMoney|'))

    def test_one_capacity_word(self):
        for lang, w in WORDS.items():
            got = self.shown(lang)
            with self.subTest(lang=lang):
                self.assertEqual((w['header'], w['capacity'], w['capacity']),
                                 (got['header'], got['capacity'], got['window_capacity']))
                self.assertEqual(w['capacity'], got['header'][:len(w['capacity'])])

    def test_one_na_word(self):
        for lang, w in WORDS.items():
            got = self.shown(lang)
            word = w['quoted'][1:-1]
            with self.subTest(lang=lang):
                self.assertEqual(w['na'], got['na'])
                self.assertEqual([word] * 6, [t.split(' (')[0] for t in got['na']])
                self.assertEqual((1, 1), (got['opening'].count(w['quoted']), got['closing'].count(w['quoted'])))

    def test_no_second_word_left(self):
        for lang, w in WORDS.items():
            got = self.shown(lang)
            texts = [got['header'], got['capacity'], got['window_capacity'], got['opening'], got['closing']] + got['na']
            with self.subTest(lang=lang):
                self.assertEqual([], [(old, t) for old in w['old'] for t in texts if old in t])


# by hand from the coordinator's addendum (acceptance 4) — its English with "each payment" for "one payment" and its
# Russian with the second reader's fix («каждый входящий платёж»: «один» could still read as «only one»)
LIMIT_EN = ('Each side of a channel sets how much money can be on its way through the channel at once — an amount, not a '
            'number of payments; each payment to you can be at most the smaller of the two.')
LIMIT_RU = ('Каждая сторона канала задаёт, сколько денег может одновременно идти через него, — это сумма, а не число '
            'платежей; каждый входящий платёж — не больше меньшего из двух пределов.')
LIMIT_OLD = 'Both sides of a channel limit one payment.'
LIMIT_OLD_RU = 'Один платёж ограничивают обе стороны канала.'


class TestReceiveLimitItem(ElectrumTestCase):
    TESTNET = True

    async def test_l1_the_window_draws_the_new_phrase(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); the window and its controls are
        the real ones"""
        out = run_sheet([dict(name='empty', topic='canReceive', maps={})], langs=('en_UK', 'ru_RU'), units=('sat',),
                        keep_texts=True)
        got = {r['lang']: r for r in out['runs']}
        self.assertEqual({'en_UK', 'ru_RU'}, set(got))
        for lang, term, phrase, old in (('en_UK', 'Limit per payment.', LIMIT_EN, LIMIT_OLD),
                                        ('ru_RU', 'Предел на платёж.', LIMIT_RU, LIMIT_OLD_RU)):
            r = got[lang]
            with self.subTest(lang=lang):
                self.assertEqual(term + ' ' + phrase, r['items']['texts'][2])
                self.assertEqual([], [t['text'] for t in r['textsKept'] if old in t['text']])


class TestReceiveLimitTranslated(LoaderStateMixin):

    def test_l2_every_language(self):
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        self.assertEqual(34, len(langs))
        wrong = []
        for lang in langs:
            self.install_shipped_fork(lang)
            new = i18n._(LIMIT_EN, context='ExplainMoney|')
            old = i18n._(LIMIT_OLD, context='ExplainMoney|')
            if new in (LIMIT_EN, '') or old != LIMIT_OLD:
                wrong.append((lang, new, old))
        self.assertEqual([], wrong)
        self.install_shipped_fork('ru_RU')
        self.assertEqual(LIMIT_RU, i18n._(LIMIT_EN, context='ExplainMoney|'))


# by hand (fix round 1, review F1): the item's term, the card row and the counted row's sub-line of the receive limit
TERM_KEY, ROW_KEY, SUB_KEY = 'Limit per payment.', 'Limit per payment', 'the node has %1 · limit per payment %2'
ONE_NAME = {
    'ru_RU': ('Предел на платёж.', 'Предел на платёж', 'у узла %1 · предел на платёж %2'),
    'vi_VN': ('Giới hạn mỗi khoản thanh toán.', 'Giới hạn mỗi khoản thanh toán',
              'nút có %1 · giới hạn mỗi khoản thanh toán %2'),
    'ja_JP': ('支払いごとの上限。', '支払いごとの上限', 'ノード側 %1 · 支払いごとの上限 %2'),
    'th_TH': ('ขีดจำกัดต่อการชำระเงิน', 'ขีดจำกัดต่อการชำระเงิน', 'โหนดมี %1 · ขีดจำกัดต่อการชำระเงิน %2'),
}
FULL_STOPS = '.。։'


class TestReceiveLimitOneName(LoaderStateMixin):

    def test_l3_one_name_for_the_limit(self):
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        self.assertEqual(34, len(langs))
        got, wrong = {}, []
        for lang in langs:
            self.install_shipped_fork(lang)
            term, row, sub = got[lang] = tuple(i18n._(k, context='ExplainMoney|') for k in (TERM_KEY, ROW_KEY, SUB_KEY))
            name = term[:-1] if term[-1:] in FULL_STOPS else term
            if (name.casefold() != row.casefold() or name.casefold() not in sub.casefold()
                    or {term, row, sub} & {TERM_KEY, ROW_KEY, SUB_KEY}):
                wrong.append((lang, term, row, sub))
        self.assertEqual([], wrong)
        self.assertEqual(ONE_NAME, {lang: got[lang] for lang in ONE_NAME})


# by hand (fix round 1, the coordinator's addition): the send card row and the «Lightning» window's sentence
SEND_ROW_KEY = 'The node lets through at once'
ONE_PAYMENT_KEY = ('One payment carries less: every channel keeps its reserve and channel fees, nodes limit each '
                   'payment, and offline channels take no part.')
SEND_PHRASE_KEY = 'The node decides how much it lets through in one payment, sometimes less than half the channel.'
SEND_ROW_RU = 'Узел пропускает за один платёж'
ONE_PAYMENT_RU = ('Одним платежом уходит меньше: в каждом канале остаются резерв и комиссии канала, узлы ограничивают '
                  'каждый платёж, а каналы не на связи не участвуют.')


class TestNoAtATime(LoaderStateMixin):

    def test_l4_no_at_a_time_in_ru_uk(self):
        keys = (SEND_ROW_KEY, ONE_PAYMENT_KEY, SEND_PHRASE_KEY, TERM_KEY, ROW_KEY, SUB_KEY)
        got = {}
        for lang in ('ru_RU', 'uk_UA'):
            self.install_shipped_fork(lang)
            got[lang] = [i18n._(k, context='ExplainMoney|') for k in keys]
        self.assertEqual([], [(lang, t) for lang, ts in got.items() for t in ts if 'за раз' in t or t in keys])
        self.assertEqual((SEND_ROW_RU, ONE_PAYMENT_RU), tuple(got['ru_RU'][:2]))
