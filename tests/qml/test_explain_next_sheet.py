"""Platurum, track explain-next (BR-164; plan v1 S1, v2 + E1, E6): the REAL ExplainMoneySheet.qml on its new topics —
'pay' (the sheet «Not enough for this invoice») and 'onchain' (the "On-chain" window) — in the first batch's scene
(explain_money_scene: the app's style, translator, catalogue and number formatting, a 360 x 800 phone) with an invoice
object that carries the explainPay map and the page's flags.

Inputs: the maps are RECORDED from the real objects (explain_next_scene.record_pay / record_onchain: QEInvoiceParser
after the real update_status, QEWallet over real channels and coins). Expected values: the English texts of design-v2
§6 (with §13 p.4) as literals, the figures from the recorded inputs (the page's «Can send», the invoice's amount) and
hand arithmetic on them (written next to each); the on-chain rows by hand from the coins of the set.
The scene cuts the factory app.explainMoney out of main.qml AS TEXT (explain_money_scene, a linter part); the window,
its controls and the maps are the real ones.
"""
import json

from .. import ElectrumTestCase
from .explain_money_scene import digits
from .explain_next_scene import record_pay, record_onchain, run_pay_sheet
from .qt_util import create_qcoreapplication


def sat(n):
    return '{:,}'.format(n).replace(',', ' ') + ' sat'


def num(n):
    return '{:,}'.format(n).replace(',', ' ')


def norm(x):
    if isinstance(x, list):
        return [norm(v) for v in x]
    if isinstance(x, str):
        return x.replace(' ', ' ').replace(' ', ' ').replace(' ', ' ')
    return x


class TestPaySheet(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def test_s1_every_code(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text, explain_money_scene); the window, its controls and the maps are the real ones"""
        rec = {n: record_pay(self, n) for n in ('3', '1', '0', 'net', 'low', 'both', 'noln', 'chain', 'chainUnconf',
                                                 'ok')}
        jobs = [dict(name=n, topic='pay', maps=r['maps'], pay=r['pay']) for n, r in rec.items()]
        runs = {r['job']: r for r in run_pay_sheet(jobs)['runs']}
        C = rec['3']['figures']['canSend']         # the page's «Can send» of the falsifier's wallet
        self.assertEqual(C, rec['3']['pay']['map']['C'])
        N = rec['3']['pay']['map']['next'][0]['N'] // 1000   # what carol's return would bring (whole sat)

        def card(r):
            return {k: norm(v) for k, v in r['pay']['card'].items() if k != 'explainPayCard'}

        r = runs['3']
        self.assertEqual('Not enough for this invoice', r['title'])
        self.assertEqual(norm(r['lead']['text']),
                         'The invoice is 800 000 sat, but right now at most %s can be sent over Lightning. Your Lightning '
                         'balance is larger than the invoice (1 188 500 sat), but less can be sent.' % sat(C))
        self.assertEqual(dict(explainPayAmount=['Amount to send', '800 000 sat'],
                              explainPayCanSend=['Can send', sat(C), 'over Lightning'],
                              explainPayCanSpend=None,
                              explainPayShort=['Short by', sat(800_000 - C)],          # A − C, whole sat here
                              explainPayEnough=None,
                              explainPayChain=['On-chain: can spend', 'not usable',
                                               # 95 000 − 4 000 frozen − 10 000 reserve = 81 000 < 800 000
                                               '81 000, less than the invoice too; Lightning and on-chain do not add up']),
                         card(r))
        self.assertEqual(['Once regtest-carol is back online: up to %s, at least the invoice.' % sat(N)],
                         norm(r['pay']['next']))
        self.assertGreater(N, 800_000)
        # §13 p.2: the answer (Short by + the next step) before the muted on-chain row
        self.assertGreaterEqual(r['pay']['chainY'], r['pay']['answerBottom'])
        self.assertEqual(['Why less', 'Your figures'], r['pay']['parts']['explainPayWhyHead'])
        self.assertEqual(['Can send: %s, why less' % sat(C)], norm(r['pay']['parts']['explainPayWhyLink']))
        self.assertIsNone(r['pay']['parts']['explainPayDiffHead'])
        self.assertEqual(['Can send', sat(C)], norm(r['total']['texts']))   # the block: the "Can send" one
        self.assertIsNone(r['next'] and r['next']['visible'] or None)         # its own next line hidden here

        r = runs['1']
        C1 = rec['1']['figures']['canSend']
        self.assertEqual(norm(r['lead']['text']),
                         'The invoice is 800 000 sat, but right now at most %s can be sent over Lightning. Even your '
                         'whole Lightning balance (640 000 sat) is less than the invoice.' % sat(C1))
        self.assertEqual(['The node lets no more through in one payment: a swap will not help here, only another '
                          'channel will.'], norm(r['pay']['next']))
        self.assertEqual(['Short by', sat(800_000 - C1)], card(r)['explainPayShort'])

        r = runs['0']
        self.assertEqual(norm(r['lead']['text']), 'The invoice is 800 000 sat, but there are no open channels: nothing '
                         'can be sent over Lightning.')
        self.assertEqual([], r['pay']['next'])
        self.assertEqual(['Short by', '800 000 sat'], card(r)['explainPayShort'])
        self.assertIsNone(r['pay']['parts']['explainPayWhyHead'])   # C = L = 0: nothing «less»

        r = runs['net']
        Nn = rec['net']['pay']['map']['next'][0]['N'] // 1000
        self.assertEqual(norm(r['lead']['text']), 'The invoice is 300 000 sat, but the wallet is not connected to the '
                         'network: the channels are offline and nothing can go over Lightning right now.')
        self.assertEqual(['Once the wallet is connected: up to %s, still less than the invoice.' % sat(Nn)],
                         norm(r['pay']['next']))
        self.assertLess(Nn, 300_000)

        r = runs['low']
        self.assertEqual(['Once regtest-carol is back online: up to %s, still less than the invoice.' % sat(N)],
                         norm(r['pay']['next']))
        self.assertTrue(norm(r['lead']['text']).endswith('Even your whole Lightning balance (1 188 500 sat) is less '
                                                         'than the invoice.'))

        r = runs['both']
        self.assertEqual(norm(r['lead']['text']),
                         'The invoice is 800 000 sat, and right now it can be paid neither over Lightning (at most %s can '
                         'be sent) nor on-chain to its fallback address (800 000 sat can be spent).' % sat(C))
        self.assertEqual(dict(explainPayAmount=['Amount to send', '800 000 sat'],
                              explainPayCanSend=['Can send', sat(C), 'over Lightning · %s short' % num(800_000 - C)],
                              explainPayCanSpend=['Can spend', '800 000 sat', 'on-chain, to the invoice’s fallback '
                                                  'address · needs more than the amount to send'],
                              explainPayShort=None, explainPayEnough=None, explainPayChain=None), card(r))

        # no Lightning, the fallback address: the invoice of 800 000 500 msat, 800 000 on-chain (review A1: «Amount to
        # send» at the page's precision — the page draws a Lightning invoice with formatMilliSats: 800 000.5 sat)
        r = runs['noln']
        self.assertEqual(('short.noln', True), (rec['noln']['pay']['map']['code'], rec['noln']['pay']['insufficient']))
        self.assertEqual(norm(r['lead']['text']),
                         'This wallet has no Lightning, so the invoice is paid on-chain, to its fallback address, and '
                         'right now 800 000 sat can be spent: too little.')
        self.assertEqual(dict(explainPayAmount=['Amount to send', '800 000.5 sat'], explainPayCanSend=None,
                              explainPayCanSpend=['Can spend', '800 000 sat', 'on-chain, to the invoice’s fallback '
                                                  'address · needs more than the amount to send'],
                              explainPayShort=None, explainPayEnough=None, explainPayChain=None), card(r))

        r = runs['chain']
        self.assertEqual(norm(r['lead']['text']),
                         'The invoice is 90 000 sat, but right now at most 81 000 sat of your on-chain balance can be '
                         'spent. “On-chain” on the home screen is larger (95 000 sat), but not all of it can be spent.')
        self.assertEqual(dict(explainPayAmount=['Amount to send', '90 000 sat'], explainPayCanSend=None,
                              explainPayCanSpend=['Can spend', '81 000 sat'],
                              explainPayShort=['Short by', '9 000 sat'],               # 90 000 − 81 000, exactly
                              explainPayEnough=None, explainPayChain=None), card(r))
        self.assertEqual([], r['pay']['next'])
        self.assertEqual(['Where the difference comes from', 'Your figures'], r['pay']['parts']['explainPayDiffHead'])
        self.assertEqual(['Can spend: 81 000 sat, where the difference comes from'],
                         norm(r['pay']['parts']['explainPayDiffLink']))
        self.assertEqual(['Can spend', '81 000 sat'], norm(r['total']['texts']))   # the on-chain block

        r = runs['chainUnconf']
        # 71 000 confirmed + 6 000 + 3 000 incoming; the 3 000 held back by the wallet; reserve 10 000: 67 000
        self.assertEqual(['Short by', '23 000 sat'], card(r)['explainPayShort'])
        self.assertEqual(['Frozen', '− 3 000 sat', 'by the wallet'], norm(r['pay']['oc']['explainOcFrozen']))

        r = runs['ok']
        self.assertEqual('Enough now', r['title'])
        self.assertEqual(norm(r['lead']['text']), 'The invoice can be paid now: close this window and tap “Pay...”.')
        self.assertEqual(['Enough'], card(r)['explainPayEnough'])
        self.assertIsNone(card(r)['explainPayShort'])
        for job, run in runs.items():
            with self.subTest(job=job):
                self.assertEqual([], run['overflow'])

    async def test_br286_an_invoice_that_cannot_be_split(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text, explain_money_scene); the window,
        its controls and the maps are the real ones. invoice-can-send (BR-286, plan v2 D5, E1, Q3): an invoice without
        the MPP bit — the card's «Can send» is what one channel can send, and the sheet shows no figure of the wallet:
        no «Why less», no block «Right now in your wallet», also when the invoice can be paid («Enough now»); an MPP
        invoice keeps the block"""
        rec = {n: record_pay(self, n) for n in ('one', 'oneOk', '3')}
        jobs = [dict(name=n, topic='pay', maps=r['maps'], pay=r['pay']) for n, r in rec.items()]
        runs = {r['job']: r for r in run_pay_sheet(jobs)['runs']}
        one = 445_544   # Alice's channel net of its allowance (tests/qml/test_explain_next_pay.py, by hand)

        def card(r):
            return {k: norm(v) for k, v in r['pay']['card'].items() if k != 'explainPayCard'}

        # (one subTest per assertion: each is shown red on its own when its expectation is flipped)
        with self.subTest('map'):
            self.assertEqual((True, one), (rec['one']['pay']['map']['one'], rec['one']['pay']['map']['C']))
        r = runs['one']
        with self.subTest('title'):
            self.assertEqual('Not enough for this invoice', r['title'])
        with self.subTest('lead'):
            self.assertEqual(norm(r['lead']['text']),
                             'The invoice is 800 000 sat, but right now at most %s can be sent over Lightning. Your '
                             'Lightning balance is larger than the invoice (1 188 500 sat), but less can be sent.' % sat(one))
        with self.subTest('card can send'):
            self.assertEqual(['Can send', sat(one), 'over Lightning'], card(r)['explainPayCanSend'])
        with self.subTest('card short'):
            self.assertEqual(['Short by', sat(800_000 - one)], card(r)['explainPayShort'])
        with self.subTest('no why less'):
            self.assertEqual((None, None, None), (r['pay']['parts']['explainPayWhyHead'],
                                                  r['pay']['parts']['explainPayWhy'],
                                                  r['pay']['parts']['explainPayWhyLink']))
        with self.subTest('no block'):
            self.assertFalse(r['now']['visible'])
        with self.subTest('no once-online line'):
            self.assertEqual([], [t for t in norm(r['pay']['next']) if 'back online' in t])
        r = runs['oneOk']
        with self.subTest('ok title'):
            self.assertEqual(('Enough now', True), (r['title'], rec['oneOk']['pay']['map']['one']))
        with self.subTest('ok card'):
            self.assertEqual(['Can send', sat(one), 'over Lightning'], card(r)['explainPayCanSend'])
        with self.subTest('ok no block'):
            self.assertFalse(r['now']['visible'])
        r = runs['3']   # the MPP twin: the block as before
        with self.subTest('mpp block'):
            self.assertEqual((True, False), (r['now']['visible'], rec['3']['pay']['map']['one']))
        with self.subTest('mpp block total'):
            self.assertEqual(['Can send', sat(rec['3']['pay']['map']['C'])], norm(r['total']['texts']))
        for job, run in runs.items():
            with self.subTest(job=job):
                self.assertEqual([], run['overflow'])

    async def test_s1_in_russian(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text, explain_money_scene); the window, its controls and the maps are the real ones. The same sheet in Russian (the catalogue's texts, design-v2 §6 RU with §13 p.4 and the second reader's
        changes, .apk-build/evidence/explain-next/i18n/ru-review-verdict.md), literals"""
        rec = {n: record_pay(self, n) for n in ('3', 'chain', 'ok')}
        jobs = [dict(name=n, topic='pay', maps=r['maps'], pay=r['pay']) for n, r in rec.items()]
        runs = {r['job']: r for r in run_pay_sheet(jobs, langs=('ru_RU',))['runs']}
        C = rec['3']['figures']['canSend']
        N = rec['3']['pay']['map']['next'][0]['N'] // 1000
        r = runs['3']
        self.assertEqual('Не хватает на этот счёт', r['title'])
        self.assertEqual('Счёт — 800 000 sat, а через Lightning сейчас можно отправить не больше %s. Баланс Lightning '
                         '(1 188 500 sat) больше счёта, но отправить можно меньше.' % sat(C), norm(r['lead']['text']))
        self.assertEqual(['Не хватает', sat(800_000 - C)], norm(r['pay']['card']['explainPayShort']))
        self.assertEqual(['Вернётся regtest-carol на связь — станет до %s: это не меньше суммы счёта.' % sat(N)],
                         norm(r['pay']['next']))
        self.assertEqual(['Ончейн: можно потратить', 'не подходит',
                          '81 000 — тоже меньше счёта; Lightning и ончейн не складываются'],
                         norm(r['pay']['card']['explainPayChain']))
        r = runs['chain']
        self.assertEqual('Счёт — 90 000 sat, а потратить с ончейн-баланса сейчас можно не больше 81 000 sat. «Ончейн» '
                         'на главном экране больше (95 000 sat), но потратить можно не всё.', norm(r['lead']['text']))
        self.assertEqual(['Откуда разница', 'Ваши цифры'], r['pay']['parts']['explainPayDiffHead'])
        r = runs['ok']
        self.assertEqual('Теперь хватает', r['title'])
        self.assertEqual('Теперь счёт можно оплатить: закройте окно и нажмите «Оплатить...».', norm(r['lead']['text']))
        for job, run in runs.items():
            with self.subTest(job=job):
                self.assertEqual([], run['overflow'])

    async def test_s1_the_owners_case(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text, explain_money_scene); the window, its controls and the maps are the real ones. The owner's live case of BR-164 (review B, B4; the set 'owner' of explain_next_scene: his on-chain balance, three
        anchor channels, an on-chain invoice between what can be spent and «On-chain») — refused for the channel
        protection reserve alone; the real page's line and flags, the real sheet in English and Russian (the
        catalogue's texts); the figures by hand next to the literals"""
        rec = record_pay(self, 'owner')
        m, pay = rec['pay']['map'], rec['pay']
        self.assertEqual((True, False, 'Insufficient balance'), (pay['insufficient'], pay['canPay'], pay['userinfo']))
        # S = 1 117 630 − 10 000 (the reserve: LN_UTXO_RESERVE's default) = 1 107 630; D = 1 116 000 − 1 107 630 = 8 370
        # sat (msat in the map); «On-chain» 1 117 630 > the invoice: chainMore
        self.assertEqual(('short.chain', 'chain', 1_107_630, 1_117_630, 8_370 * 1000, True),
                         (m['code'], m['lead'], m['S'], m['H'], m['D'], m['chainMore']))
        oc = rec['maps']['onchain']
        self.assertEqual((1_117_630, 10_000, 1_107_630), (oc['home'], oc['reserveHeld'], oc['total']))
        jobs = [dict(name='owner', topic='pay', maps=rec['maps'], pay=pay)]
        runs = {r['lang']: r for r in run_pay_sheet(jobs, langs=('en_UK', 'ru_RU'))['runs']}
        texts = {
            'en_UK': dict(
                title='Not enough for this invoice',
                lead='The invoice is 1 116 000 sat, but right now at most 1 107 630 sat of your on-chain balance can be '
                     'spent. “On-chain” on the home screen is larger (1 117 630 sat), but not all of it can be spent.',
                short=['Short by', '8 370 sat'], head=['Where the difference comes from', 'Your figures'],
                link=['Can spend: 1 107 630 sat, where the difference comes from'],
                home=['On-chain (as on the home screen)', '1 117 630 sat'],
                reserve=['Channel protection reserve', '− 10 000 sat', 'while you have channels'],
                total=['Can spend', '1 107 630 sat']),
            'ru_RU': dict(
                title='Не хватает на этот счёт',
                lead='Счёт — 1 116 000 sat, а потратить с ончейн-баланса сейчас можно не больше 1 107 630 sat. «Ончейн» '
                     'на главном экране больше (1 117 630 sat), но потратить можно не всё.',
                short=['Не хватает', '8 370 sat'], head=['Откуда разница', 'Ваши цифры'],
                link=['Можно потратить 1 107 630 sat — откуда разница'],
                home=['Ончейн (как на главном экране)', '1 117 630 sat'],
                reserve=['Запас для защиты каналов', '− 10 000 sat', 'пока есть каналы'],
                total=['Можно потратить', '1 107 630 sat']),
        }
        for lang, t in texts.items():
            with self.subTest(lang=lang):
                r = runs[lang]
                self.assertEqual(t['title'], r['title'])
                self.assertEqual(t['lead'], norm(r['lead']['text']))
                self.assertEqual(t['short'], norm(r['pay']['card']['explainPayShort']))
                self.assertEqual(t['head'], r['pay']['parts']['explainPayDiffHead'])
                self.assertEqual(t['link'], norm(r['pay']['parts']['explainPayDiffLink']))
                self.assertEqual(dict(explainOcHome=t['home'], explainOcUnconf=None, explainOcFrozen=None,
                                      explainOcImmature=None, explainOcUnconfOff=None, explainOcReserve=t['reserve']),
                                 {k: norm(v) for k, v in r['pay']['oc'].items()})
                self.assertEqual(t['total'], norm(r['pay']['ocTotal']))
                self.assertEqual([], r['overflow'])

    async def test_s1_the_links_replace_the_sheet(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text, explain_money_scene); the window, its controls and the maps are the real ones. Review B, B1: a REAL tap (a mouse click at the control's centre, the sheet scrolled to it) on the two links
        of the sheet 'pay' — «Can send: N, why less ›» on the falsifier's wallet, «Can spend: N, where the difference
        comes from ›» on the owner's case — replaces the sheet by the window it names, one window open"""
        r3, rown = record_pay(self, '3'), record_pay(self, 'owner')
        jobs = [dict(name='why', topic='pay', maps=r3['maps'], pay=r3['pay'],
                     actions=[dict(do='realtap', name='explainPayWhyLink')]),
                dict(name='diff', topic='pay', maps=rown['maps'], pay=rown['pay'],
                     actions=[dict(do='realtap', name='explainPayDiffLink')])]
        runs = {r['job']: r for r in run_pay_sheet(jobs)['runs']}
        for name, topic in (('why', 'canSend'), ('diff', 'onchain')):
            with self.subTest(link=name):
                a = runs[name]['after'][0]
                self.assertEqual((True, True, topic, 1), (a['point']['visible'], a['replaced'], a['topic'], a['n']))

    async def test_s1_the_sheet_follows_the_page(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text, explain_money_scene); the window, its controls and the maps are the real ones. E1 / D6′: the flags of the page settle the sheet without a change of the text; a disagreement keeps the
        previous map; «gone» and another invoice close it; the re-check comes before each map"""
        r3, rok = record_pay(self, '3'), record_pay(self, 'ok')
        short, ok = r3['pay']['map'], rok['pay']['map']
        gone = dict(code='gone', why='status')
        silent = dict(map=short, insufficient=False, canPay=False)   # the page not (yet) showing the refusal
        jobs = [
            dict(name='flags', topic='pay', maps=r3['maps'], pay=silent, actions=[
                dict(do='invoice', set=dict(insufficient=True), emit=['insufficientChanged']),
                dict(do='invoice', set=dict(map=ok), emit=['userinfoChanged']),     # canPay still false: kept
                dict(do='invoice', set=dict(canPay=True, insufficient=False), emit=['canPayChanged']),
                dict(do='balance'),
                dict(do='invoice'),
                dict(do='invoice', set=dict(map=gone), emit=['statusChanged'], settle=0.5)]),
            dict(name='another', topic='pay', maps=r3['maps'], pay=r3['pay'], actions=[
                dict(do='invoice', emit=['invoiceChanged'], settle=0.5)]),
            dict(name='zero', topic='pay', maps=r3['maps'], pay=dict(r3['pay'], map=dict(short, D=0))),
        ]
        runs = {r['job']: r for r in run_pay_sheet(jobs)['runs']}
        f = runs['flags']
        # at opening the page shows no refusal: the sheet draws no figure
        self.assertEqual((False, None), (f['lead']['visible'], f['pay']['card']['explainPayShort']))
        a = f['after']
        self.assertEqual(['recheck', 'explainPay'], a[0]['log'][:2])
        self.assertEqual(['Short by', sat(800_000 - short['C'])], norm(a[0]['pay']['card']['explainPayShort']))
        self.assertEqual('Not enough for this invoice', a[1]['pay']['title'])            # kept
        self.assertEqual('Enough now', a[2]['pay']['title'])                             # canPayChanged alone
        log = a[4]['log']
        i = len(log) - 1 - log[::-1].index('recheck')
        self.assertEqual('explainPay', log[i + 1])                                       # balanceChanged: recheck first
        self.assertEqual(False, a[5]['alive'])                                           # gone: closed
        self.assertEqual(False, runs['another']['after'][0]['alive'])
        self.assertIsNone(runs['zero']['pay']['card']['explainPayShort'])                # never «Short by 0»


class TestOnchainSheet(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    # the rows by hand (sign, amount) and the items, per set of explain_next_scene.ONCHAIN_SETS
    EXPECTED = {
        # 91 000 + 4 000 frozen by you, anchor channels: 95 000 − 4 000 − 10 000 = 81 000
        'home': (dict(explainOcHome=95_000, explainOcFrozen=-4_000, explainOcReserve=-10_000), 81_000, 'by you',
                 ['Channel protection reserve.', 'Frozen.', 'Network fee.']),
        # + 20 000 incoming and 3 000 held back by the wallet: 95 000 + 23 000 − 7 000 − 10 000 = 101 000
        'unconf': (dict(explainOcHome=95_000, explainOcUnconf=23_000, explainOcFrozen=-7_000, explainOcReserve=-10_000),
                   101_000, 'by you 4 000, by the wallet 3 000',
                   ['Channel protection reserve.', 'Frozen.', 'Unconfirmed.', 'Network fee.']),
        # BR-303: + 3 000 incoming, all of it held back by the wallet: 91 000 + 3 000 − 3 000 − 10 000 = 81 000
        'auto': (dict(explainOcHome=91_000, explainOcUnconf=3_000, explainOcFrozen=-3_000, explainOcReserve=-10_000),
                 81_000, 'by the wallet', ['Channel protection reserve.', 'Frozen.', 'Unconfirmed.', 'Network fee.']),
        'first': (dict(explainOcHome=0, explainOcUnconf=100_000), 100_000, None, ['Unconfirmed.', 'Network fee.']),
        # 9 500 − 1 500 − 8 000 (the reserve holds what is left) = 0
        'ate': (dict(explainOcHome=9_500, explainOcFrozen=-1_500, explainOcReserve=-8_000), 0, 'by you',
                ['Channel protection reserve.', 'Frozen.', 'Network fee.']),
        'off': (dict(explainOcHome=91_000, explainOcUnconf=20_000, explainOcUnconfOff=-20_000, explainOcReserve=-10_000),
                81_000, None, ['Channel protection reserve.', 'Unconfirmed.', 'Network fee.']),
        'immature': (dict(explainOcHome=116_000, explainOcImmature=-25_000, explainOcReserve=-10_000), 81_000, None,
                     ['Channel protection reserve.', 'Network fee.']),
    }

    async def test_s1_the_drawn_rows_add_up(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text, explain_money_scene); the window, its controls and the maps are the real ones. E6: the rows the window DRAWS (signs and digits) add up to the drawn «Can spend», each equal to its hand
        value; the items of «Where the difference comes from» only for what the wallet has"""
        jobs = [dict(name=n, topic='onchain', maps=record_onchain(self, n)['maps']) for n in self.EXPECTED]
        for unit in ('sat', 'BTC'):
            runs = {r['job']: r for r in run_pay_sheet(jobs, units=(unit,))['runs']}
            for name, (rows, total, frozen_sub, items) in self.EXPECTED.items():
                with self.subTest(set=name, unit=unit):
                    r = runs[name]
                    drawn = {k: v for k, v in r['pay']['oc'].items() if v is not None}
                    signed = {}
                    for k, texts in drawn.items():
                        a = norm(texts[1])
                        signed[k] = -digits(a) if a.startswith('−') else digits(a)
                    self.assertEqual(rows, signed)
                    self.assertEqual(('Can spend', total), (r['pay']['ocTotal'][0], digits(norm(r['pay']['ocTotal'][1]))))
                    self.assertEqual(sum(signed.values()), digits(norm(r['pay']['ocTotal'][1])))
                    if frozen_sub and unit == 'sat':
                        self.assertEqual(frozen_sub, norm(drawn['explainOcFrozen'][2]))
                    shown = [t.split('.')[0] + '.' for t in norm(r['pay']['parts']['explainOcItems'] or [])]
                    self.assertEqual(items, shown)
                    self.assertEqual([], r['overflow'])
        r = runs['home']
        self.assertEqual('On-chain', r['title'])

    async def test_s1_the_first_sentence(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text, explain_money_scene); the window, its controls and the maps are the real ones"""
        jobs = [dict(name=n, topic='onchain', maps=record_onchain(self, n)['maps']) for n in ('home', 'unconf')]
        same = record_onchain(self, 'home')['maps']
        same['onchain'] = dict(same['onchain'], total=95_000, home=95_000)   # S = H (a hand-made map)
        jobs.append(dict(name='same', topic='onchain', maps=same))
        runs = {r['job']: r for r in run_pay_sheet(jobs)['runs']}
        self.assertEqual('95 000 sat is your regular (on-chain) bitcoin. Right now at most 81 000 sat can be spent.',
                         norm(runs['home']['lead']['text']))
        self.assertEqual('95 000 sat is your regular (on-chain) bitcoin. Right now more can be spent, up to 101 000 sat: '
                         'incoming bitcoin can be spent before it is confirmed.', norm(runs['unconf']['lead']['text']))
        self.assertEqual('95 000 sat is your regular (on-chain) bitcoin. All of it can be spent.',
                         norm(runs['same']['lead']['text']))
        self.assertIsNone(runs['same']['pay']['parts']['explainOcHead'])   # S = H: no «Where the difference…»
