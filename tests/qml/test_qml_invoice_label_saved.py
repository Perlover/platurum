"""Platurum, track label-saved (BR-673; plan v2 + edits RE1-RE6 of its re-check): the label typed on the amount screen of
an on-chain invoice survives «Save» and comes back when the invoice is opened from the list.

Q — the objects of the Material 3 GUI over a REAL wallet (no network): QEInvoiceParser (the recipient validated from a
real PaymentIdentifier, the amount typed as the page writes it into amountOverride, «Save» = saveInvoiceWithLabel) and the
base QEInvoice that PaymentFlow.openInvoice sets by key (the invoice opened from the list); QEWallet.deleteInvoice.
  q1 the amount typed (also Max): the id moves during the save, the label kept under the id after it, bip21Label of the
     invoice opened by that key is the label; q2 the same after the wallet file is closed and opened again; q3 an empty
     field keeps nothing; q4 saveInvoice() (the classic dialog, the other doors) keeps nothing; q5 a Lightning invoice
     opened by key brings no label; q6 a URI without an amount and with `label` (acceptance 4: the field prefilled, left
     as is) — saved with it; q7 deleteInvoice of the list leaves no label, in memory and in the file; q8 the base
     object without a wallet or key answers ''.
P — the REAL InvoicePage over a stand-in invoice (the scene of tests/qml/test_qml_keyboard_tap.py without its forced
amount editing: the page enters it by its own rule, an invoice without an amount not shown as expired). The stand-in
takes from the cell: its amount, isSaved, canSave, status, shownExpired (turned on by the `expire` step), bip21Label and
type; its saveInvoiceWithLabel records the label and the entered amount (sat) it was called with. Steps: the amount and
the label written into the page's fields, «Save» clicked (its button's clicked signal), the measure (amount editing on or
off, the field shown — itself and every parent —, its text, enabled, the page's labelFieldShown and takeLabel()).
  p1 typed label → «Save» hands it and the typed amount; p2 the URI's label left as is → handed; p3 a saved invoice
  with its amount and a kept label: no amount editing, the field shown with it; p4 saved without a label: no field;
  p5 paid: none; p6 Lightning: none; p7 not saved, the URI's amount and label: none (acceptance 6); p8 shown as expired:
  none; p9 under way (Unconfirmed): none; p10 amount editing, the invoice turns expired: the field disabled with the
  editor; p11 the URI's amount (no field) → «Save» hands ''.
Expected values: literals written here (labels, URIs, amounts typed in BTC and their sat by hand, statuses of the
stand-in: Paid 6, Unconfirmed 7).
"""
import gc
import json
import os
import subprocess
import sys
import tempfile
import unittest

from electrum import SimpleConfig, bitcoin
from electrum.daemon import Daemon
from electrum.invoices import Invoice
from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qewallet import QEWallet
from electrum.payment_identifier import PaymentIdentifier
from electrum.storage import WalletStorage
from electrum.wallet_db import WalletDB

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from ..test_lnurl_success import ln_invoice
from .qt_util import create_qcoreapplication, delete_qobject
from .test_qml_keyboard_tap import _SCENE, _INVOICE, _swipe_script, WIDTH, HEIGHT, FREE, NAV, STATUS, ROOT, M3

KEY = 'p2wpkh:cN9spWsvaxA8taS7DFMxnk1yJD2gaF2PX1npuTpy3vuZFJdwavaw'
STORE = 'platurum_invoice_labels'


class TestSavedInvoiceObjects(ElectrumTestCase):
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.addClassCleanup(gc.collect)
        create_qcoreapplication(cls)

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.path = os.path.join(self.electrum_path, 'wallets', 'br673_wallet')
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.outside = bitcoin.hash_to_segwit_addr(b'\x42' * 20, witver=0)

    def wallet(self, path=None):
        wallet = restore_wallet_from_text__for_unittest(KEY, path=path or self.path, config=self.config)['wallet']
        wallet.save_db()
        return wallet, self.qewallet(wallet)

    def qewallet(self, wallet):
        qewallet = QEWallet(wallet)
        self.addCleanup(delete_qobject, qewallet)
        self.addCleanup(qewallet.unregister_callbacks)
        return qewallet

    def parser(self, wallet, qewallet, text):
        parser = QEInvoiceParser()
        self.addCleanup(delete_qobject, parser)
        parser.wallet = qewallet
        parser.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, text))
        return parser

    def opened(self, qewallet, key):
        """PaymentFlow.openInvoice: the base Invoice object, its key set"""
        inv = QEInvoice()
        self.addCleanup(delete_qobject, inv)
        inv.wallet = qewallet
        inv.key = key
        return inv

    def file_store(self, path=None) -> dict:
        storage = WalletStorage(path or self.path)
        return dict(WalletDB(storage.read(), storage=storage, upgrade=True).get_dict(STORE))

    def typed_and_saved(self, wallet, qewallet, label, *, max_=False, uri=None):
        parser = self.parser(wallet, qewallet, uri or ('bitcoin:%s' % self.outside))
        before = parser._effectiveInvoice.get_id()
        if max_:
            parser.amountOverride.isMax = True
        else:
            parser.amountOverride = QEAmount(amount_sat=50_000)     # InvoicePage._takeEnteredAmount
        self.assertTrue(parser.saveInvoiceWithLabel(label))
        return parser, before, parser.key

    async def test_q1_typed_amount_saved_and_opened_again(self):
        for max_ in (False, True):
            with self.subTest(max=max_):
                wallet, qewallet = self.wallet(self.path + ('_max' if max_ else ''))
                parser, before, after = self.typed_and_saved(wallet, qewallet, 'coffee', max_=max_)
                self.assertNotEqual(before, after)
                self.assertEqual({after: 'coffee'}, dict(wallet._invoice_labels))
                self.assertEqual('coffee', self.opened(qewallet, after).bip21Label)

    async def test_q2_after_the_wallet_file_is_opened_again(self):
        wallet, qewallet = self.wallet()
        parser, before, after = self.typed_and_saved(wallet, qewallet, 'coffee')
        await wallet.stop()
        again = Daemon._load_wallet(self.path, None, config=self.config)
        self.assertEqual('coffee', self.opened(self.qewallet(again), after).bip21Label)

    async def test_q3_an_empty_field_keeps_nothing(self):
        wallet, qewallet = self.wallet()
        parser, before, after = self.typed_and_saved(wallet, qewallet, '')
        self.assertEqual(({}, {}, ''), (dict(wallet._invoice_labels), self.file_store(),
                                        self.opened(qewallet, after).bip21Label))

    async def test_q4_save_invoice_keeps_nothing(self):
        wallet, qewallet = self.wallet()
        parser = self.parser(wallet, qewallet, 'bitcoin:%s?amount=0.0005&label=Luke' % self.outside)
        self.assertTrue(parser.saveInvoice())
        self.assertEqual(({}, ''), (dict(wallet._invoice_labels), self.opened(qewallet, parser.key).bip21Label))

    async def test_q5_a_lightning_invoice_brings_no_label(self):
        wallet, qewallet = self.wallet()
        inv = Invoice.from_bech32(ln_invoice())
        wallet.save_invoice(inv)
        wallet._invoice_labels[inv.get_id()] = 'coffee'    # planted: the getter's own type rule is measured
        self.assertEqual('', self.opened(qewallet, inv.get_id()).bip21Label)

    async def test_q6_the_uri_label_left_as_is(self):
        wallet, qewallet = self.wallet()
        uri = 'bitcoin:%s?label=Luke' % self.outside
        self.assertEqual('Luke', self.parser(wallet, qewallet, uri).bip21Label)
        parser, before, after = self.typed_and_saved(wallet, qewallet, 'Luke', uri=uri)
        self.assertEqual(({after: 'Luke'}, {after: 'Luke'}), (dict(wallet._invoice_labels), self.file_store()))

    async def test_q7_delete_from_the_list(self):
        wallet, qewallet = self.wallet()
        parser, before, after = self.typed_and_saved(wallet, qewallet, 'coffee')
        qewallet.deleteInvoice(after)                     # InvoicesPage: Daemon.currentWallet.deleteInvoice(key)
        self.assertEqual({}, dict(wallet._invoice_labels))
        self.assertEqual({}, self.file_store())

    async def test_q8_no_wallet_no_key(self):
        inv = QEInvoice()
        self.addCleanup(delete_qobject, inv)
        self.assertEqual('', inv.bip21Label)


# --- P: the REAL InvoicePage over a stand-in invoice ---

_FORCED = '            Component.onCompleted: _editmode = true\n'
assert _INVOICE.count(_FORCED) == 1
_PAGE = _INVOICE.replace(_FORCED, '')

_STEPS = r'''
    function _labelField() { return _all(page, function(x) { return x.objectName === 'invoiceLabelField' }, [])[0] }
    function stepAmount(t) { _field().btcfield.text = t }
    function stepLabel(t) { _labelField().text = t }
    function stepSave() {
        var b = _all(page, function(x) { return x.text === 'Save' && x.clicked !== undefined && x.visible }, [])[0]
        if (!b || !b.enabled)
            return JSON.stringify({ save: b ? 'disabled' : 'missing' })
        b.clicked()
        return JSON.stringify({ save: 'clicked' })
    }
    function measure() {
        var lf = _labelField()
        if (!lf)
            return JSON.stringify({ found: false })
        var shownAll = function(it) { for (; it; it = it.parent) if (!it.visible) return false; return true }
        return JSON.stringify({ found: true, editmode: page._editmode, shown: shownAll(lf), text: lf.text,
                                enabled: lf.enabled, pageShown: page.labelFieldShown, taken: page.takeLabel() })
    }
'''

_STAND_IN = (
    ("    def isSaved(self): return False", "    def isSaved(self): return args.get('saved', False)"),
    ("    def canSave(self): return False", "    def canSave(self): return args.get('can_save', False)"),
    ("    def status(self): return 0", "    def status(self): return args.get('status', 0)"),
    ("    def invoiceType(self): return 0\n", "    def invoiceType(self): return args.get('invoice_type', 0)\n"),
    ("        self._override = QEAmount(parent=self)\n",
     "        self._override = QEAmount(parent=self)\n"
     "        self._amount.satsInt = args.get('amount_sats', 0)\n"
     "        self._expired = args.get('expired', False)\n"),
    ("    @pyqtProperty(str, notify=invoiceChanged)\n    def message(self): return ''\n",
     "    @pyqtProperty(str, notify=invoiceChanged)\n    def message(self): return ''\n"
     "    @pyqtProperty(str, notify=invoiceChanged)\n    def bip21Label(self): return args.get('bip21', '')\n"
     "    maxAmountMessage = pyqtSignal([str], arguments=['message'])\n"
     "    @pyqtProperty(bool, notify=statusChanged)\n    def shownExpired(self): return self._expired\n"
     "    @pyqtProperty(bool, notify=statusChanged)\n    def pastExpiry(self): return self._expired\n"
     "    def expire(self):\n        self._expired = True\n        self.statusChanged.emit()\n"
     "    @pyqtSlot(str, result=bool)\n"
     "    def saveInvoiceWithLabel(self, label):\n"
     "        CALLS.append(('saveInvoiceWithLabel', label, self._override.satsInt))\n"
     "        return False\n"
     "    @pyqtSlot(result=bool)\n"
     "    def saveInvoice(self):\n"
     "        CALLS.append(('saveInvoice', self._override.satsInt))\n"
     "        return False\n"),
)

_TAIL = r'''
def settle():
    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.4:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


steps = []
for op, arg in args['steps']:
    if op == 'amount':
        w.stepAmount(arg)
    elif op == 'label':
        w.stepLabel(arg)
    elif op == 'save':
        steps.append(json.loads(w.stepSave()))
    elif op == 'expire':
        invoice.expire()
    elif op == 'measure':
        steps.append(json.loads(w.measure()))
    settle()
print('JSON ' + json.dumps({'steps': steps, 'calls': [list(x) for x in CALLS]}), flush=True)
os._exit(0)
'''


def _run(steps, **stand_in):
    text = (_SCENE.replace('%SCREEN%', _PAGE + _STEPS).replace('%WIDTH%', str(WIDTH))
            .replace('%HEIGHT%', str(HEIGHT)).replace('%FREE%', str(FREE)).replace('%NAV%', str(NAV))
            .replace('%STATUS%', str(STATUS)))
    script = _swipe_script()
    for old, new in _STAND_IN:
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    script = script[:script.index('results = []')] + _TAIL
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = dict({'setting': 100, 'phone': 1.0, 'ru': [], 'gestures': [], 'max_sats': 0, 'steps': steps},
                    **stand_in)
        proc = subprocess.run([sys.executable, '-c', script, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=600, cwd=ROOT)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


SAVED = dict(saved=True, amount_sats=50_000, bip21='coffee')
HIDDEN = {'found': True, 'editmode': False, 'shown': False, 'pageShown': False}


def _hidden(r):
    m = r['steps'][0]
    return {k: m[k] for k in HIDDEN}


class TestSaveOnThePage(unittest.TestCase):

    def test_p1_the_typed_label_and_amount_are_handed_to_save(self):
        r = _run([['amount', '0.0005'], ['label', 'coffee'], ['save', None]], can_save=True)
        self.assertEqual(([{'save': 'clicked'}], [['saveInvoiceWithLabel', 'coffee', 50000]]), (r['steps'], r['calls']))

    def test_p2_the_uri_label_left_as_is(self):
        r = _run([['amount', '0.0005'], ['save', None]], can_save=True, bip21='Luke')
        self.assertEqual(([{'save': 'clicked'}], [['saveInvoiceWithLabel', 'Luke', 50000]]), (r['steps'], r['calls']))

    def test_p11_the_uris_amount_no_field_hands_nothing(self):
        r = _run([['measure', None], ['save', None]], can_save=True, amount_sats=50_000, bip21='Luke')
        self.assertEqual((False, False), (r['steps'][0]['editmode'], r['steps'][0]['shown']))
        self.assertEqual(({'save': 'clicked'}, [['saveInvoiceWithLabel', '', 0]]), (r['steps'][1], r['calls']))


class TestTheSavedInvoiceOpenedAgain(unittest.TestCase):

    def test_p3_the_kept_label_is_shown(self):
        r = _run([['measure', None]], **SAVED)
        self.assertEqual([{'found': True, 'editmode': False, 'shown': True, 'text': 'coffee', 'enabled': True,
                           'pageShown': True, 'taken': 'coffee'}], r['steps'])

    def test_p4_saved_without_a_label(self):
        self.assertEqual(HIDDEN, _hidden(_run([['measure', None]], **dict(SAVED, bip21=''))))

    def test_p5_paid(self):
        self.assertEqual(HIDDEN, _hidden(_run([['measure', None]], status=6, **SAVED)))

    def test_p6_lightning(self):
        self.assertEqual(HIDDEN, _hidden(_run([['measure', None]], invoice_type=1, **SAVED)))

    def test_p7_not_saved_with_the_uris_amount_and_label(self):
        self.assertEqual(HIDDEN, _hidden(_run([['measure', None]], **dict(SAVED, saved=False))))

    def test_p8_shown_as_expired(self):
        self.assertEqual(HIDDEN, _hidden(_run([['measure', None]], expired=True, **SAVED)))

    def test_p9_under_way(self):
        self.assertEqual(HIDDEN, _hidden(_run([['measure', None]], status=7, **SAVED)))

    def test_p10_in_amount_editing_disabled_with_the_editor(self):
        r = _run([['measure', None], ['expire', None], ['measure', None]], bip21='Luke')
        self.assertEqual([(True, True, True), (True, True, False)],
                         [(m['editmode'], m['shown'], m['enabled']) for m in r['steps']])
