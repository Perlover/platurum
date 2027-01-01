"""Platurum, track pay-again-2 (BR-884, BR-889): a Lightning invoice paid on-chain («Pay on-chain instead?») is offered by no
page any more, whatever amount and address were stored for it; and what was not sent can be paid, with the amount on the page.

Behaviour: the scene and the stand-ins of test_qml_second_link.py (its docstring, there also how a state is written), with a few
more links and steps (_MORE below). The wallet without a GUI: tests/test_pay_again.py; the moment of the write:
test_qml_pay_again_signed.py.
The links: lnA0fb: an invoice without an amount, its address inside; uni00: without an amount, the address in the link; lnA0:
the same invoice as uni00, alone; uni / unim: 50 000 and 50 000.5 sat, the address in the link, no amount there; unim1: 50 000.5,
the link asks 50 001; uniA: 50 000 in both; lnA: the invoice of uni and uniA alone; mfb: 50 000.5, its address inside.
Expected values: literals by hand from the brief and the plan.
"""
from unittest import mock

from . import test_qml_second_link
from .test_qml_second_link import Stories, SEND, SAVE, BROADCASTING, WAITING
from .test_qml_second_link_same import ACCEPTED, CLOSE, ln_page

# more links; `stored`: the stored Lightning invoice [amount in msat, the amount it asks on-chain], the amount of its row in the
# list, what was stored at each call of the server; `rich`: Lightning can send again; `restart`: the wallet read from its file again:
# the status of the invoice, the texts of what was sent; `signed elsewhere`: the text the window «Share Transaction» holds is signed
# by the other device (SIGNER) and sent by it, and the wallet hears of it: [txid, complete] before that, complete after it.
# Two more wallets: `watchlegacy` (p2pkh) and `cosignerlegacy` (p2sh): their transactions have no txid until they are signed to the end
_MORE = (
    ("elif kind == 'watch':\n", '''elif kind == 'watchlegacy':
    SIGNER = restore('cycle rocket west magnet parrot shuffle foot correct salt library feed song')
    wallet = restore(SIGNER.get_master_public_key())
elif kind == 'cosignerlegacy':
    from tests.test_wallet_vertical import WalletIntegrityHelper
    k1, k2 = (keystore.from_seed('cycle rocket west magnet parrot shuffle foot correct salt library feed song', passphrase=p, for_multisig=True)
              for p in ('', 'second'))
    pub = lambda k: keystore.from_master_key(k.get_master_public_key())
    wallet, SIGNER = (WalletIntegrityHelper.create_multisig_wallet(ks, '2of2', gap_limit=2, gap_limit_for_change=1, config=config)
                      for ks in ([k1, pub(k2)], [pub(k1), k2]))
elif kind == 'watch':
'''),
    ("def names(h):\n", '''b11['m'] = bolt11(amount_msat=50_000_500)
b11['mfb'] = bolt11(amount_msat=50_000_500, fallback=ADDR['A'])
for n, amount, t in (('uni', '', 'A'), ('uniA', 'amount=0.0005&', 'A'), ('unim', '', 'm'), ('unim1', 'amount=0.00050001&', 'm'),
                     ('uni00', '', 'A0')):
    LINKS[n] = 'bitcoin:%s?%smessage=coffee&lightning=%s' % (ADDR['A'], amount, b11[t])
LINKS['mfb'] = 'lightning:' + b11['mfb']
AT_THE_SERVER = []
def ln_stored(w):
    i, = [i for i in w.get_invoices() if i.is_lightning()]
    return i
def names(h):
'''),
    ("        broadcast.append([[o.address", '''        AT_THE_SERVER.append([i.amount_msat for i in wallet.get_invoices() if i.is_lightning()])
        broadcast.append([[o.address'''),
    ("      elif op == 'settle': settle(arg); r = None\n", '''      elif op == 'settle': settle(arg); r = None
      elif op == 'stored':
          i = ln_stored(wallet)
          row, = [x for x in qw.invoiceModel._invoices if x['key'] == i.rhash]
          r = [i.amount_msat, [o.value for o in i.get_outputs()], row['amount'].msatsInt, list(AT_THE_SERVER)]
      elif op == 'rich': args['lnmax'] = 1_000_000; r = None
      elif op == 'signed elsewhere':
          from PyQt6.QtQml import QQmlEngine, QQmlExpression
          from electrum.transaction import tx_from_any
          text, _ = QQmlExpression(QQmlEngine.contextForObject(w), w, 'activeDialogs[activeDialogs.length - 1].text').evaluate()
          t = tx_from_any(text)
          before = [t.txid(), t.is_complete()]
          SIGNER.sign_transaction(t, None)
          r = [before, t.is_complete()]
          t = Transaction(t.serialize())
          broadcast.append([[o.address, o.value] for o in t.outputs() if not wallet.is_mine(o.address)] + [t.txid()])
          wallet.adb.receive_tx_callback(t, tx_height=TX_HEIGHT_UNCONFIRMED); settle(0.5)
      elif op == 'restart':
          from electrum.wallet_db import WalletDB
          w2 = Wallet(WalletDB(wallet.db.dump(), storage=None, upgrade=True), config=config)
          r = [w2.get_invoice_status(ln_stored(w2)), [w2.get_label_for_txid(b[-1]) for b in broadcast]]
'''))

FB = dict(lnmax=10_000)
LOW = dict(lnmax=100)
ASK = (['click', 'Pay...'], ['click', 'Yes'])   # the page's «Pay...», «Pay on-chain instead?»
WHILE_SENDING = (['click', 'Pay...'], ['click', 'Yes'], ['close'])
NO = (['click', 'Pay...'], ['click', 'No'])
OTHER = (['link', 'A40'], ['click', 'Pay...'], *SEND, CLOSE)   # 40 000 to A by another invoice
STORED = ['stored']


def typed(link, first, second):
    """the invoice stored with `first` ('': no amount) by «Save»; then `second` typed on its page (from the list, or of the link
    again) and the payment window open"""
    save = [['link', link], *([['type', 'amount', first]] if first else []), ['click', 'Save']]
    return [*save, ['link', link] if first else ['row'], ['type', 'amount', second], *ASK]


CASES = {f'{link}, {first or "nothing"} stored, {second} paid': (link, first, second)
         for link in ('lnA0fb', 'uni00') for first, second in (('', '900'), ('700', '500'), ('700', '900'), ('900', '500'))}
WHOLE = {'uni': 50_000, 'unim': 50_001, 'unim1': 50_001, 'uniA': 50_000, 'mfb': 50_001}


class _More(Stories):

    @classmethod
    def setUpClass(cls):
        driver = test_qml_second_link._DRIVER
        for old, new in _MORE:
            assert driver.count(old) == 1, old
            driver = driver.replace(old, new)
        with mock.patch.object(test_qml_second_link, '_DRIVER', driver):
            super().setUpClass()

    def page(self, name, n):
        return self.after(name, n)[2]

    def sent(self, name, n=-1):
        """what was sent: to whom, how much (the texts apart)"""
        return [p[:2] for p in self.after(name, n)[4]]

    def step(self, name, n):
        self.after(name, n)
        return self.answer(name, n)


class TestAnAmountTypedForIt(_More):
    """BR-884: no amount of its own; stored with nothing or with another amount than the paid one"""
    STORIES = {}
    for _name, _case in CASES.items():
        STORIES[_name] = dict(LOW, broadcast=['untold'], steps=[
            *typed(*_case), *SEND, CLOSE, STORED, ['row'], ['link', _case[0]], ['told'], STORED, ['restart']])
        STORIES[_name + ', while sending'] = dict(LOW, broadcast=['holdlong'], steps=[
            *typed(*_case), *WHILE_SENDING, ['link', _case[0]], ['busy'], ['settle', 8]])

    def test_in_the_silence_and_heard(self):
        for name, (_link, _first, second) in CASES.items():
            with self.subTest(name):
                sat = int(second)
                # the row shows what is paid; at the server's first call it was stored already
                for n in (-6, -2):
                    self.assertEqual([sat * 1000, [sat], sat * 1000, [[sat * 1000]]], self.step(name, n))
                self.assertEqual(f'- | {second} sat | - | {ACCEPTED} | Pay... off', self.page(name, -5))       # from the list
                self.assertEqual(f'- | [] | - | {ACCEPTED} | Pay... off', self.page(name, -4))                 # the link again
                self.assertEqual(f'- | [] | - | {WAITING} | Pay... off', self.page(name, -3))
                self.assertEqual([7, ['explain-next']], self.step(name, -1))
                self.assertEqual([('A', sat, 'explain-next')], self.after(name, -1)[4])

    def test_while_it_is_being_sent(self):
        for name, (_link, _first, second) in CASES.items():
            with self.subTest(name):
                name += ', while sending'
                self.assertEqual(f'- | [{second}] | - | {BROADCASTING} | Pay... off', self.page(name, -4))     # the page that pays
                self.assertEqual(f'- | [] | - | {BROADCASTING} | Pay... off', self.page(name, -3))
                self.assertEqual(f'- | {second} sat | - | {BROADCASTING} | Pay... off', self.page(name, -2))
                self.assertEqual(f'- | {second} sat | - | {WAITING} | Pay... off', self.page(name, -1))


class TestTheAmountOfTheInvoice(_More):
    """BR-889: the invoice has its amount, the link none or another one"""
    STORIES = {}
    for _link in WHOLE:
        STORIES[_link] = dict(FB, broadcast=['untold'], steps=[['link', _link], *ASK, *SEND, CLOSE, STORED, ['link', _link], ['told'],
                                                              STORED, ['restart']])
        STORIES[_link + ', while sending'] = dict(FB, broadcast=['holdlong'], steps=[['link', _link], *ASK, *WHILE_SENDING, ['link', _link],
                                                                                 ['busy'], ['settle', 8]])
        STORIES[_link + ', refused'] = dict(FB, broadcast=['no'], steps=[['link', _link], *ASK, ['click', 'Pay...'], ['click', 'Yes'],
                                                                         ['click', 'Ok'], ['close'], STORED, *ASK, *SEND])
    shown = staticmethod(lambda link: '50 000.5 sat' if 'm' in link else '50 000 sat')

    def test_the_window_pays_what_is_asked(self):
        for link, sat in WHOLE.items():
            with self.subTest(link):
                window = f'A 50 {sat % 1000:03d} sat 5.00 EUR explain-next Pay...'
                self.assertEqual(([window], f'- | {self.shown(link)} | - | - | Pay... ON'), self.after(link, 2)[::2][:2])
                self.assertEqual([('A', sat)], self.sent(link))

    def test_in_the_silence_and_heard(self):
        for link, sat in WHOLE.items():
            with self.subTest(link):
                msat = 50_000_500 if 'm' in link else 50_000_000
                for n in (-5, -2):
                    self.assertEqual([msat, [sat], msat, [[msat]]], self.step(link, n))
                self.assertEqual(f'- | {self.shown(link)} | - | {ACCEPTED} | Pay... off', self.page(link, -4))
                self.assertEqual(f'- | {self.shown(link)} | - | {WAITING} | Pay... off', self.page(link, -3))
                self.assertEqual([7, ['explain-next']], self.step(link, -1))

    def test_while_it_is_being_sent(self):
        for link in WHOLE:
            with self.subTest(link):
                name = link + ', while sending'
                for n, status in ((-4, BROADCASTING), (-3, BROADCASTING), (-2, BROADCASTING), (-1, WAITING)):
                    self.assertEqual(f'- | {self.shown(link)} | - | {status} | Pay... off', self.page(name, n))

    def test_refused_it_is_paid_from_the_same_page(self):
        for link, sat in WHOLE.items():
            with self.subTest(link):
                name = link + ', refused'
                self.assertEqual(f'- | {self.shown(link)} | - | - | Pay... ON', self.page(name, 6))
                self.assertEqual([('A', sat)] * 2, self.sent(name))


class TestNothingWasSent(_More):
    """point 4 of the brief: shown = checked = paid = stored, and nothing is changed by what was not sent"""
    STORIES = {
        'nothing stored, No': dict(LOW, steps=[*typed('lnA0fb', '', '900'), *NO, STORED, ['close'], ['retype', 'amount', '800'],
                                               *ASK, *SEND, CLOSE, STORED]),
        'nothing stored, No, the row again': dict(LOW, steps=[*typed('lnA0fb', '', '900'), *NO, ['close'], ['back'], ['row']]),
        '700 stored, No': dict(LOW, steps=[*typed('lnA0fb', '700', '900'), *NO, STORED, ['close'], ['back'], ['row']]),
        '700 stored, the window closed': dict(LOW, steps=[*typed('lnA0fb', '700', '900'), ['close'], STORED]),
        'not stored, the window closed': dict(LOW, steps=[['link', 'lnA0fb'], ['type', 'amount', '900'], *ASK, ['close']]),
        'nothing stored, refused': dict(LOW, broadcast=['no'], steps=[
            *typed('lnA0fb', '', '900'), ['click', 'Pay...'], ['click', 'Yes'], ['click', 'Ok'], STORED, ['close'],
            ['retype', 'amount', '800'], *ASK, *SEND, CLOSE, STORED]),
        'nothing stored, refused, the row again': dict(LOW, broadcast=['no'], steps=[
            *typed('lnA0fb', '', '900'), ['click', 'Pay...'], ['click', 'Yes'], ['click', 'Ok'], ['close'], ['back'], ['row'],
            *ASK, *SEND]),
    }

    def test_no_then_another_amount_from_the_same_page(self):
        name = 'nothing stored, No'
        self.assertEqual([None, [], 0, []], self.step(name, 8))
        self.assertEqual('- | [900] | - | - | Pay... ON', self.page(name, 9))
        self.assertEqual('- | [800] | - | - | Pay... ON', self.page(name, 10))
        self.assertEqual(['A 800 sat 0.08 EUR explain-next Pay...'], self.after(name, 12)[0])
        self.assertEqual([('A', 800)], self.sent(name))
        self.assertEqual([800_000, [800], 800_000, [[800_000]]], self.step(name, -1))

    def test_no_then_from_the_list(self):
        self.assertEqual('- | [] | - | Enter the amount you want to send | Pay... off',
                         self.page('nothing stored, No, the row again', -1))
        self.assertEqual([700_000, [700], 700_000, []], self.step('700 stored, No', 9))
        self.assertEqual('- | 700 sat | - | - | Pay... ON', self.page('700 stored, No', -1))

    def test_a_window_that_was_closed(self):
        self.assertEqual([700_000, [700], 700_000, []], self.step('700 stored, the window closed', -1))
        after = self.after('not stored, the window closed', -1)
        self.assertEqual(('- | [900] | - | - | Pay... ON', [], []), after[2:])

    def test_refused_then_another_amount_from_the_same_page(self):
        """(the second window shows its own amount, not the emptied one of the first)"""
        name = 'nothing stored, refused'
        self.assertEqual([900_000, [900], 900_000, [[900_000]]], self.step(name, 9))
        self.assertEqual('- | [900] | - | - | Pay... ON', self.page(name, 10))
        self.assertEqual(['A 800 sat 0.08 EUR explain-next Pay...'], self.after(name, 13)[0])
        self.assertEqual([('A', 900), ('A', 800)], self.sent(name))
        self.assertEqual([800_000, [800], 800_000, [[900_000], [800_000]]], self.step(name, -1))

    def test_refused_then_from_the_list(self):
        name = 'nothing stored, refused, the row again'
        self.assertEqual('- | 900 sat | - | - | Pay... ON', self.page(name, 11))
        self.assertEqual([('A', 900)] * 2, self.sent(name))


class TestSignedElsewhere(_More):
    """a transaction that has no txid here is not saved: it is shown, to be signed by another device, and the wallet hears of it
    from the server"""
    FINALIZE = (['click', 'Finalize...'], ['settle', 0.5])
    CASES = {'watch-only, nothing stored, 900 paid': ('watchlegacy', FINALIZE, '', '900'),
             'watch-only, 700 stored, 500 paid': ('watchlegacy', FINALIZE, '700', '500'),
             'co-signer, 700 stored, 500 paid': ('cosignerlegacy', SAVE, '700', '500')}
    STORIES = {name: dict(wallet=wallet, steps=[
        *typed('lnA0fb', first, second), *press, STORED, ['signed elsewhere'], ['close'], STORED, ['back'], ['row'],
        ['link', 'lnA0fb'], ['restart']]) for name, (wallet, press, first, second) in CASES.items()}

    def test_handed_on_and_heard(self):
        for name, (_wallet, _press, _first, second) in self.CASES.items():
            with self.subTest(name):
                sat = int(second)
                self.assertEqual([[None, False], True], self.step(name, -7))   # the premise: no txid; the other one completes it
                self.assertEqual(['Share Transaction'], self.after(name, -7)[0])
                for n in (-8, -5):   # as it is handed on; heard
                    self.assertEqual([sat * 1000, [sat], sat * 1000, []], self.step(name, n))
                self.assertEqual(f'- | [{second}] | - | {WAITING} | Pay... off', self.page(name, -6))    # the page that paid
                self.assertEqual(f'- | {second} sat | - | {WAITING} | Pay... off', self.page(name, -3))  # from the list
                self.assertEqual(f'- | [] | - | {WAITING} | Pay... off', self.page(name, -2))            # the link again
                self.assertEqual([7, ['explain-next']], self.step(name, -1))
                self.assertEqual([('A', sat, 'explain-next')], self.after(name, -1)[4])


class TestOtherDoors(_More):
    """the wallets that do not send by themselves, one invoice by two links, pages opened before, other invoices"""
    STORIES = {
        'co-signer, No': dict(wallet='cosigner', steps=[
            *typed('lnA0fb', '700', '900'), ['click', 'Finalize...'], ['click', 'No'], STORED]),
        'co-signer': dict(wallet='cosigner', steps=[*typed('lnA0fb', '700', '500'), *SAVE, STORED, ['close'], ['link', 'lnA0fb']]),
        'watch-only': dict(wallet='watch', steps=[*typed('lnA0fb', '', '900'), ['click', 'Finalize...'], STORED, ['close'],
                                                  ['link', 'lnA0fb']]),
        'p2pkh': dict(LOW, wallet='legacy', broadcast=['untold'], steps=[*typed('lnA0fb', '', '900'), *SEND, CLOSE, STORED,
                                                                         ['link', 'lnA0fb']]),
        # the invoice alone is stored: it has no address
        'stored alone, paid by the link': dict(FB, broadcast=['untold'], steps=[
            ['link', 'lnA'], ['click', 'Save'], ['link', 'uniA'], *ASK, *SEND, CLOSE, ['rich'], ['link', 'lnA'], ['told'], STORED,
            ['restart']]),
        'stored alone without an amount, paid by the link': dict(LOW, broadcast=['untold'], steps=[
            ['link', 'lnA0'], ['click', 'Save'], ['link', 'uni00'], ['type', 'amount', '900'], *ASK, *SEND, CLOSE, ['rich'],
            ['link', 'lnA0'], ['told'], STORED, ['restart']]),
        'paid by the link, then the invoice alone': dict(FB, broadcast=['untold'], steps=[
            ['link', 'uniA'], *ASK, *SEND, CLOSE, ['rich'], ['link', 'lnA'], ['told']]),
        'paid by the link, then another invoice': dict(FB, broadcast=['untold'], steps=[
            ['link', 'uniA'], *ASK, *SEND, CLOSE, ['rich'], ['link', 'lnB'], ['told']]),
        # the page of 700 from the list is there, 900 is paid from another one
        'a page with the old amount': dict(LOW, broadcast=['untold'], steps=[
            ['link', 'lnA0fb'], ['type', 'amount', '700'], ['click', 'Save'], ['row'], ['about'], ['link', 'lnA0fb'],
            ['type', 'amount', '900'], *ASK, *SEND, CLOSE, ['back'], ['told']]),
        # 40 000 to the same address by another invoice
        'another paid, the link without an amount': dict(FB, steps=[*OTHER, ['link', 'uni00'], ['type', 'amount', '20000']]),
        'another paid, the amount in the invoice': dict(FB, steps=[*OTHER, ['link', 'uni'], *ASK, *SEND]),
    }

    def test_a_co_signer_and_a_watch_only_wallet(self):
        self.assertEqual([700_000, [700], 700_000, []], self.step('co-signer, No', -1))
        for name, sat in (('co-signer', 500), ('watch-only', 900)):
            with self.subTest(name):
                self.assertEqual([sat * 1000, [sat], sat * 1000, []], self.step(name, -3))
                self.assertEqual(f'- | [] | - | {WAITING} | Pay... off', self.page(name, -1))

    def test_a_txid_known_only_when_signed(self):
        self.assertEqual([900_000, [900], 900_000, [[900_000]]], self.step('p2pkh', -2))
        self.assertEqual(f'- | [] | - | {ACCEPTED} | Pay... off', self.page('p2pkh', -1))

    def test_one_invoice_by_two_links(self):
        """(Lightning can send again: «Pay...» would pay it a second time)"""
        for name, drawn, sat in (('stored alone, paid by the link', '50 000 sat', 50_000),
                                 ('stored alone without an amount, paid by the link', '[]', 900)):
            with self.subTest(name):
                self.assertEqual(f'- | {drawn} | - | {ACCEPTED} | Pay... off', self.page(name, -4))
                self.assertEqual(f'- | {drawn} | - | {WAITING} | Pay... off', self.page(name, -3))
                self.assertEqual([sat * 1000, [sat], sat * 1000, [[sat * 1000]]], self.step(name, -2))
                self.assertEqual([7, ['explain-next']], self.step(name, -1))
        name = 'paid by the link, then the invoice alone'
        self.assertEqual((ln_page(ACCEPTED), ln_page(WAITING)), (self.page(name, -2), self.page(name, -1)))

    def test_another_invoice_can_be_paid(self):
        name = 'paid by the link, then another invoice'
        for n in (-2, -1):
            self.assertEqual('- | 70 000 sat | - | - | Pay... ON', self.page(name, n))

    def test_a_page_with_the_old_amount(self):
        name = 'a page with the old amount'
        self.assertEqual('- | 700 sat | - | - | Pay... ON', self.page(name, 3))
        self.assertEqual(f'- | 700 sat | - | {ACCEPTED} | Pay... off', self.page(name, -2))
        self.assertEqual(f'- | 700 sat | - | {WAITING} | Pay... off', self.page(name, -1))

    def test_a_payment_of_another_sum_by_another_invoice(self):
        self.assertEqual('- | [20000] | - | - | Pay... ON', self.page('another paid, the link without an amount', -1))
        name = 'another paid, the amount in the invoice'
        self.assertEqual('- | 50 000 sat | - | - | Pay... ON', self.page(name, 6))
        self.assertEqual([('A', 40_000), ('A', 50_000)], self.sent(name))
