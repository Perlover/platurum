"""Platurum, track pay-label (BR-696), plan v2 + edits N1-N5: what the person sees of a sent Lightning payment — its line in
History (the real QEWallet.historyModel), «Label» and «Recipient's description» of its page (the real QELnPaymentDetails)
— and the LNURL-pay press (the real LnurlPayment, the service's answer given in place of the network). Real payments, the
wallet in a file: tests/pay_label_helpers.py. The core's side: tests/test_pay_label.py.

The expected values are the owner's acceptance table, literals here.

- TestTheTable (n1): every row of the table for an offer, an LNURL and a BOLT11 invoice, at once and in the wallet of a new
  process over the file.
- TestTheLabelByHand (n6): a label cleared or typed on the page, History's line after it.
- TestOldAndIncoming (n7): an older version's payment, with a label of its own and without one, and an incoming one, as in
  1.4.4.
- TestWhomThePersonPaid (n12): the typed Lightning address, for a bare LNURL its service's host, in the page's object: at
  once, without the invoices, in a new process; nothing for other payments.
- TestLnurl (n10, n4): an invoice with only the hash of the service's text, one with a description, texts of the service,
  one with nothing to see in it, a hostile one, a repeat from «Invoices», a second press over the same invoice, a refused
  payment with a text over 4096 characters whose invoice is deleted.
- TestTheLogOfThePage (n11): opening the page and the LNURL press log no text of the payment.
- TestThePage (q1): the REAL LightningPaymentPage, offscreen: the rows there and not there, a long text.
- TestTheRowsOfOthers (q3): the same page: whom the person paid, above the recipient's description; an older payment, whose
  «Label» may say it already; texts others wrote are plain, read only, and never push the payment hash out of reach.
- TestHistoryRow (q2): the REAL M3HistoryDelegate: long and many-line texts stay on one line.

INJECTED marks a state put in by the cell instead of being reached through the product.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from electrum.gui.qml.qelnpaymentdetails import QELnPaymentDetails
from electrum.gui.qml.qelnurlpay import LnurlPayment, QELnurlPay
from electrum.gui.qml.qewallet import QEWallet
from electrum.invoices import Invoice
from electrum.lnurl import LNURL6Data
from electrum.lnworker import PaymentDirection
from electrum.network import Network

from .. import pay_label_helpers as h
from .. import test_bolt12_pay as b12
from ..pay_parse_inputs import LUD01
from . import test_lnurl_pay_object as lpo
from . import test_lnurl_success_scenes as scenes
from .history_list_scene import run as run_history
from .lnurl_pay_scene import fresh_registry
from .qt_util import create_qcoreapplication, delete_qobject

THANKS, COFFEE, MINE, TEA = 'Thanks!', 'Coffee', 'my own words', 'for the tea'
SERVICE = 'Coffee of the service'
REFUSED = b12.OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS


class _PageCase(h.PayCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def setUp(self):
        super().setUp()
        fresh_registry()

    def gui(self, wallet) -> QEWallet:
        qw = QEWallet(wallet)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        return qw

    def page(self, qw: QEWallet, key: str) -> QELnPaymentDetails:
        """the object of the payment's page, as the page sets it up"""
        d = QELnPaymentDetails()
        self.addCleanup(delete_qobject, d)
        d.wallet = qw
        d.key = key
        return d

    @staticmethod
    def line(qw: QEWallet, key: str) -> str:
        """the label of the payment's row of History"""
        rows = [r for r in qw.historyModel.tx_history if r['key'] == key]
        assert len(rows) == 1, (key, len(rows))
        return rows[0]['label']

    def shown(self, wallet, keys: dict) -> dict:
        """name -> (History, «Label», «Recipient's description») of each payment"""
        qw = self.gui(wallet)
        out = {}
        for name, key in keys.items():
            d = self.page(qw, key)
            out[name] = (self.line(qw, key), d.label, d.recipientDescription)
        return out

    def whom(self, wallet, keys: dict) -> dict:
        """name -> (the typed address, the service's host) the page of each payment gives (None: no such property)"""
        qw = self.gui(wallet)
        pages = {name: self.page(qw, key) for name, key in keys.items()}
        return {name: (d.property('recipient'), d.property('provider')) for name, d in pages.items()}

    def lnurl_press(self, pr: str, *, comment=None, text='', to=lpo.ADDRESS) -> LnurlPayment:
        """one press of «Pay» on the LNURL-pay page: the session QELnurlPay makes; `text`: of the service's metadata; `to`:
        what the person typed or scanned"""
        pi = lpo.lnurl_pi(self.wallet, text=to)
        pi.lnurl_data = LNURL6Data(callback_url='https://pay.cb.example/cb', max_sendable_sat=100_000, min_sendable_sat=1,
                                   metadata_plaintext=text, comment_allowed=10_000)
        self.service = lpo.Service({'pr': pr})
        session = LnurlPayment(self.wallet, pi, amount_sat=h.MSAT // 1000, comment=comment)
        self.assertTrue(session.try_start())
        return session

    async def lnurl_pay(self, pr: str, **kw) -> str:
        session = self.lnurl_press(pr, **kw)
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=self.service):
            await session.run()
        await self.released(session)
        return Invoice.from_bech32(pr).rhash


class TestTheTable(_PageCase):

    async def test_n1_every_row_at_once_and_after_reopening(self):
        self._setup()
        self._fake_requests()
        address = lpo.ADDRESS
        keys, expected = {}, {
            # (typed, described) -> History, «Label», «Recipient's description» ('' — no row)
            'offer: typed, described': (THANKS, THANKS, COFFEE),
            'offer: typed': (THANKS, THANKS, ''),
            'offer: described': (COFFEE, '', COFFEE),
            'offer: nothing': ('', '', ''),
            'lnurl: typed, described': (THANKS, THANKS, COFFEE),
            'lnurl: typed': (THANKS, THANKS, ''),
            'lnurl: described': (COFFEE, '', COFFEE),
            'lnurl: nothing': (address, '', ''),
            'lnurl: only the metadata has a text': (address, '', SERVICE),
            'bolt11: described': (COFFEE, '', COFFEE),
            'bolt11: nothing': ('', '', ''),
        }

        async def offer(name, note, description):
            item = self.b12(description)
            self.invoices = [item]
            session = self.press(description, note)
            await session.run()
            await self.released(session)
            keys[name] = self.hash_of(item)

        async def lnurl(name, comment, pr, text=''):
            keys[name] = await self.lnurl_pay(pr, comment=comment, text=text)

        async def scenario():
            await offer('offer: typed, described', THANKS, COFFEE)
            await offer('offer: typed', THANKS, None)
            await offer('offer: described', None, COFFEE)
            await offer('offer: nothing', None, None)
            await lnurl('lnurl: typed, described', THANKS, self.b11(COFFEE))
            await lnurl('lnurl: typed', THANKS, self.b11(metadata=b'[]'))
            await lnurl('lnurl: described', None, self.b11(COFFEE))
            await lnurl('lnurl: nothing', None, self.b11(metadata=b'[]'))
            await lnurl('lnurl: only the metadata has a text', None, self.b11(metadata=b'[["text/plain","x"]]'), SERVICE)
            for name, description in (('bolt11: described', COFFEE), ('bolt11: nothing', None)):
                keys[name] = await self.pay_paid(Invoice.from_bech32(self.b11(description)))
            for key in keys.values():
                await self.settled(key)
        await self.play(scenario)
        self.assertEqual(expected, self.shown(self.wallet, keys))
        self.assertEqual(expected, self.shown(self.reopen(), keys))


class TestTheLabelByHand(_PageCase):

    async def test_n6_cleared_and_typed(self):
        self._setup()
        described, silent = Invoice.from_bech32(self.b11(COFFEE + '\nand cake')), Invoice.from_bech32(self.b11())

        async def scenario():
            await self.pay_paid(described, message=THANKS)
            await self.pay_paid(silent, message=THANKS)
        await self.play(scenario)
        qw = self.gui(self.wallet)
        got = {}
        sent = len(self.sent)
        for invoice in (described, silent):
            key, d = invoice.rhash, self.page(qw, invoice.rhash)
            got[key] = [(self.line(qw, key), d.label)]
            for text in ('', MINE):
                d.setLabel(text)
                await lpo._ObjectCells.settle()  # the model's event runs on the loop
                got[key].append((self.line(qw, key), d.label))
        self.assertEqual({described.rhash: [(THANKS, THANKS), ('Coffee and cake', ''), (MINE, MINE)],
                          silent.rhash: [(THANKS, THANKS), ('', ''), (MINE, MINE)]}, got)
        self.assertEqual(sent, len(self.sent))
        self.assertEqual((True, MINE), self.in_file(described.rhash))


class TestOldAndIncoming(_PageCase):

    async def test_n7_as_in_1_4_4(self):
        self._setup()
        old = Invoice.from_bech32(self.b11(COFFEE))

        async def scenario():
            await self.pay_paid(old)
        await self.play(scenario)

        def as_1_4_4_left_it(db):  # INJECTED: the description is the label, no record
            db.get_dict(h.NOTES).pop(old.rhash)
            db.get_dict('labels')[old.rhash] = COFFEE
        again = self.reopen(change=as_1_4_4_left_it)
        self.assertEqual({'old': (COFFEE, COFFEE, '')}, self.shown(again, {'old': old.rhash}))
        # INJECTED: an incoming payment, with a record of the same hash (no payment of the app's makes one)
        key = 'ab' * 32
        again._payment_notes[key] = {'description': COFFEE, 'service_text': SERVICE, 'message': ''}
        item = SimpleNamespace(fee_msat=None, amount_msat=5000, label='for the rent', timestamp=1_700_000_000,
                               payment_hash=key, preimage='00' * 32, direction=PaymentDirection.RECEIVED)
        with mock.patch.object(again.lnworker, 'get_lightning_history', new=lambda: {key: item}):
            d = self.page(self.gui(again), key)
        self.assertEqual(('for the rent', ''), (d.label, d.recipientDescription))

    async def test_n7_an_older_payment_without_a_label_of_its_own(self):
        """its page shows what History shows"""
        self._setup()

        async def scenario():
            keys = {'lnurl': await self.lnurl_pay(self.b11(metadata=b'x'), text=SERVICE),
                    'bolt11': await self.pay_paid(Invoice.from_bech32(self.b11()))}
            for key in keys.values():
                await self.settled(key)
            return keys
        keys = await self.play(scenario)

        def as_1_4_4_left_it(db):  # INJECTED: no record; an empty description made no label
            for key in keys.values():
                db.get_dict(h.NOTES).pop(key)
        self.assertEqual({'lnurl': ('pay@coffee.example', 'pay@coffee.example', ''), 'bolt11': ('', '', '')},
                         self.shown(self.reopen(change=as_1_4_4_left_it), keys))


class TestWhomThePersonPaid(_PageCase):

    async def test_n12_at_once_without_the_invoices_and_after_reopening(self):
        self._setup()

        async def scenario():
            keys = {'address': await self.lnurl_pay(self.b11(metadata=b'x'), comment=THANKS, text=SERVICE),
                    'bare LNURL': await self.lnurl_pay(self.b11(metadata=b'x'), comment=THANKS, to=LUD01),
                    'bolt11': await self.pay_paid(Invoice.from_bech32(self.b11(COFFEE)))}
            for key in keys.values():
                await self.settled(key)
            return keys
        keys = await self.play(scenario)
        expected = {'address': ('pay@coffee.example', ''), 'bare LNURL': ('', 'pay.cb.example'), 'bolt11': ('', '')}
        self.assertEqual(expected, self.whom(self.wallet, keys))
        self.wallet.clear_invoices()
        self.assertEqual(expected, self.whom(self.wallet, keys))
        again = self.reopen()
        self.assertEqual(expected, self.whom(again, keys))
        self.assertEqual({'address': (THANKS, THANKS, SERVICE), 'bare LNURL': (THANKS, THANKS, ''),
                          'bolt11': (COFFEE, '', COFFEE)}, self.shown(again, keys))
        # INJECTED: an incoming payment with the record of an LNURL payment (the wallet's own invoice, had through one)
        record = dict(again._lnurl_records[keys['address']])
        key = 'ab' * 32
        again._lnurl_records[key] = record
        item = SimpleNamespace(fee_msat=None, amount_msat=5000, label='for the rent', timestamp=1_700_000_000,
                               payment_hash=key, preimage='00' * 32, direction=PaymentDirection.RECEIVED)
        with mock.patch.object(again.lnworker, 'get_lightning_history', new=lambda: {key: item}):
            self.assertEqual({'incoming': ('', '')}, self.whom(again, {'incoming': key}))


class TestLnurl(_PageCase):

    async def test_n10_the_text_of_the_service(self):
        """the text of the service on the payment's page is the one the paying page shows; the two exceptions of N4: a lone
        surrogate and a text over 4096 characters"""
        self._setup()
        texts = {'plain': SERVICE, 'lines': 'Coffee\nand cake\u2028«ё»', 'a surrogate': 'Coffee \ud83d here',
                 'long': 'x' * 5000}
        kept = dict(texts, **{'a surrogate': 'Coffee \ufffd here', 'long': 'x' * 4096 + '…'})
        keys = {}

        async def scenario():
            for name, text in texts.items():
                keys[name] = await self.lnurl_pay(self.b11(metadata=name.encode()), text=text)
                await self.settled(keys[name])
        await self.play(scenario)
        expected = {name: (lpo.ADDRESS, '', text) for name, text in kept.items()}
        self.assertEqual(expected, self.shown(self.wallet, keys))
        self.assertEqual(expected, self.shown(self.reopen(), keys))
        for name in ('plain', 'lines'):
            paying = QELnurlPay()
            self.addCleanup(delete_qobject, paying)
            paying.wallet = self.gui(self.wallet)
            paying.pi = self.lnurl_press(self.b11(), text=texts[name]).pi
            fresh_registry()
            self.assertEqual(kept[name], paying.description)

    async def test_n10_the_invoices_description_wins(self):
        self._setup()

        async def scenario():
            key = await self.lnurl_pay(self.b11(COFFEE), text=SERVICE)
            await self.settled(key)
            return key
        key = await self.play(scenario)
        self.assertEqual({'d': (COFFEE, '', COFFEE)}, self.shown(self.wallet, {'d': key}))

    async def test_n10_a_description_with_nothing_to_see_is_none(self):
        """it hides neither the service's text on the page nor History's line of a payment without a description"""
        self._setup()

        async def scenario():
            keys = {'the service has a text': await self.lnurl_pay(self.b11('\n'), text=SERVICE),
                    'nor has the service': await self.lnurl_pay(self.b11(' '), text=' \u200b\n'),
                    'bolt11': await self.pay_paid(Invoice.from_bech32(self.b11('\n')))}
            for key in keys.values():
                await self.settled(key)
            return keys
        keys = await self.play(scenario)
        expected = {'the service has a text': ('pay@coffee.example', '', SERVICE),
                    'nor has the service': ('pay@coffee.example', '', ''), 'bolt11': ('', '', '')}
        self.assertEqual(expected, self.shown(self.wallet, keys))
        self.assertEqual(expected, self.shown(self.reopen(), keys))

    async def test_n10_what_the_page_shows_of_a_hostile_text(self):
        """at most forty lines and a line «…», no control characters, no marks of direction; the record keeps the text"""
        self._setup()
        invoice = Invoice.from_bech32(self.b11())
        key = await self.play(lambda: self.pay_paid(invoice))
        lines = [f'line {i}' for i in range(1, 42)]
        texts = {
            'forty lines': ('\n'.join(lines[:40]), '\n'.join(lines[:40])),
            'one more': ('\n'.join(lines), '\n'.join(lines[:40]) + '\n…'),
            'line separators': ('\u2028'.join(lines), '\u2028'.join(lines[:40]) + '\n…'),
            'CR LF': ('\r\n'.join(lines), '\n'.join(lines[:40]) + '\n…'),
            'a word far down': ('\n' * 4000 + 'x', '\n' * 40 + '…'),
            'marks and controls': ('Cof\u202efee\x07\r\nand\tcake\u2067', 'Coffee\nand cake'),
        }
        qw = self.gui(self.wallet)
        for field in ('description', 'service_text'):
            for name, (text, shown) in texts.items():
                with self.subTest(name, field=field):  # INJECTED: the texts of the record of a payment really made
                    self.wallet.note_outgoing_payment(key, **dict({'description': '', 'service_text': ''}, **{field: text}))
                    self.assertEqual(shown, self.page(qw, key).recipientDescription)
                    self.assertEqual(text, self.wallet.get_payment_note(key)[field])

    async def test_n10_the_text_of_a_second_press_over_the_same_invoice_is_the_label(self):
        self._setup()
        pr = self.b11(metadata=b'x')
        self._answers(('fail', REFUSED), ('fulfill',))
        first = []

        async def scenario():
            key = await self.lnurl_pay(pr, comment=THANKS, text=SERVICE)
            first.append(self.in_file(key))
            self.assertEqual(key, await self.lnurl_pay(pr, comment=TEA, text=SERVICE))
            await self.settled(key)
            return key
        key = await self.play(scenario)
        self.assertEqual([(True, THANKS)], first)  # the premise: the first press left its text
        self.assertEqual({'again': (TEA, TEA, SERVICE)}, self.shown(self.wallet, {'again': key}))

    async def test_n10_a_repeat_from_invoices_keeps_the_texts(self):
        self._setup()
        pr = self.b11(metadata=b'x')
        self._answers(('fail', REFUSED), ('fulfill',))

        async def scenario():
            key = await self.lnurl_pay(pr, comment=THANKS, text=SERVICE)
            await self.pay_paid(self.wallet.get_invoice(key))  # (as QEWallet.pay_lightning_invoice: the invoice alone)
            return key
        key = await self.play(scenario)
        self.assertEqual({'again': (THANKS, THANKS, SERVICE)}, self.shown(self.wallet, {'again': key}))

    async def test_n4_a_long_comment_goes_with_the_deleted_invoice(self):
        self._setup()
        pr, comment = self.b11(metadata=b'x'), 'long words ' * 500
        self._answers(('fail', REFUSED))

        async def scenario():
            return await self.lnurl_pay(pr, comment=comment, text=SERVICE)
        key = await self.play(scenario)
        self.assertEqual(5500, len(comment))
        self.assertEqual((True, comment), self.in_file(key))
        self.wallet.delete_invoice(key)
        self.assertEqual((False, None), self.in_file(key))


class TestTheLogOfThePage(_PageCase):

    async def test_n11_no_text_in_the_log(self):
        self._setup()
        words = ('Zebrathanks', 'Zebracoffee', 'Zebraservice')
        with h.logged() as lines:
            async def scenario():
                keys = [await self.lnurl_pay(self.b11(words[1]), comment=words[0], text=words[2]),
                        await self.lnurl_pay(self.b11(metadata=b'x'), comment=words[0], text=words[2])]
                for key in keys:
                    await self.settled(key)
                return keys
            keys = await self.play(scenario)
            shown = self.shown(self.wallet, dict(enumerate(keys)))
        self.assertEqual({0: (words[0], words[0], words[1]), 1: (words[0], words[0], words[2])}, shown)
        self.assertIn(f'key set -> {keys[0]}', '\n'.join(lines))  # the contrast: the page's own log was caught
        self.assertEqual([], [line for line in lines if any(word in line for word in words)])


# -- the scenes ------------------------------------------------------------------------------------------------------

_TAIL = "else:\n    from electrum.invoices import Invoice, PR_PAID, PR_UNPAID, PR_INFLIGHT\n"
_JOBS = r'''
else:
    from types import SimpleNamespace
    from electrum.lnworker import PaymentDirection
    for i, job in enumerate(args['jobs']):
        key = bytes([i + 1] * 32).hex()
        if 'payee' in job:
            wallet._lnurl_records[key] = dict({'v': 1, 'address': '', 'domain': 'coffee.example', 'action': None},
                                              **job['payee'])
        if job.get('older'):  # an older version's: no record, a label or none
            wallet.set_label(key, job['message'], write_to_disk=False)
        else:
            wallet.note_outgoing_payment(key, description=job['description'], message=job['message'],
                                         service_text=job.get('service'))
        item = SimpleNamespace(fee_msat=1_000, amount_msat=-21_000_000, label=wallet.get_label_for_rhash(key),
                               timestamp=1_700_000_000, payment_hash=key, preimage='00' * 32,
                               direction=PaymentDirection.SENT)
        wallet.lnworker.get_lightning_history = lambda: {key: item}
        w.showPayment(key)
        settle(0.6)
        r = dict(json.loads(w.state()), name=job['name'])
        if 'type' in job:
            w.edit(job['type'])
            settle(0.4)
            r['edited'] = json.loads(w.state())
            r['stored'] = wallet.get_all_labels().get(key)
        out.setdefault('jobs', []).append(r)
        w.hidePage()
    loop.call_soon_threadsafe(stop_loop.set_result, 1)
out['pythonErrors'] = python_errors
out['qmlMessages'] = [m for m in qml_messages if 'pipewire' not in m][:40]
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
''' + scenes._COMMON + r'''
    property Item page: null
    Component { id: pageComponent; LightningPaymentPage { } }
    function showPayment(key) {
        page = pageComponent.createObject(app.contentItem, { key: key, width: 360, height: 776 })
        return 'null'
    }
    function hidePage() { page.visible = false; return 'null' }
    function all(match) {
        var stack = [page], out = []
        while (stack.length) {
            var it = stack.pop()
            if (match(it)) out.push(it)
            var kids = it.children || []
            for (var i = 0; i < kids.length; i++) stack.push(kids[i])
            if (it.contentItem && it.contentItem !== it && kids.indexOf(it.contentItem) < 0) stack.push(it.contentItem)
        }
        return out
    }
    function rowOf(label) {  // the shown detail rows with this name
        return all(function (it) { return it.label === label && it.shareable !== undefined && shown(it) })
    }
    function edit(text) {
        all(function (it) { return it.iconName === 'edit' && shown(it) })[0].clicked()
        all(function (it) { return it.field !== undefined && it.label === 'Label' && shown(it) })[0].text = text
        all(function (it) { return it.iconName === 'check' && shown(it) })[0].clicked()
        return 'null'
    }
    function inside(item, row) {
        for (var it = item; it; it = it.parent)
            if (it === row) return true
        return false
    }
    function state() {
        var rows = all(function (it) { return it.label !== undefined && it.shareable !== undefined && shown(it) })
        rows.sort(function (a, b) { return yIn(a, page) - yIn(b, page) })
        var others = rows.filter(function (r) {
            return ['Recipient', 'Provider', "Recipient's description"].indexOf(r.label) >= 0 })
        var labels = rowOf('Label'), said = rowOf("Recipient's description")
        var flick = all(function (it) { return it.contentY !== undefined && it.contentHeight !== undefined })[0]
        var last = said.length ? said[0] : null
        var drawn = last ? all(function (it) { return it.truncated !== undefined && it.text === last.text && shown(it) }) : []
        return JSON.stringify({
            rows: rows.map(function (r) { return [r.label, r.text] }),
            formats: others.map(function (r) {  // of the texts drawn in each row others wrote
                return all(function (it) { return it.truncated !== undefined && inside(it, r) && shown(it) }).map(
                    function (it) { return it.textFormat }) }),
            pressable: all(function (it) {
                return shown(it) && (it.clicked !== undefined || it.activeFocusOnPress !== undefined)
                    && others.some(function (r) { return inside(it, r) }) }).map(function (it) { return '' + it }),
            label: labels.map(function (r) { return r.text }), said: said.map(function (r) { return r.text }),
            under: last ? yIn(last, page) >= yIn(labels[0], page) + labels[0].height : null,
            cut: drawn.map(function (t) { return t.truncated || t.contentWidth > t.width + 0.5 }),
            lines: drawn.map(function (t) { return t.lineCount }),
            inside: last ? yIn(last, flick.contentItem) + last.height <= flick.contentHeight : null,
            scrolls: flick.contentHeight > flick.height && flick.interactive })
    }
}
'''


def _run_page(jobs):
    head, tail = scenes._DRIVER.split(_TAIL)  # (one place: a changed driver fails here, not silently)
    assert 'get_lightning_history' in tail
    tmp = tempfile.mkdtemp(prefix='pay-label-scenes-')
    try:
        a = dict(mode='payment', jobs=jobs, m3=scenes.M3, scene=_SCENE, tmp=tmp, seed=scenes.SEED, setting=100)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', head + _JOBS.lstrip('\n'), scenes.ROOT, json.dumps(a)],
                              capture_output=True, text=True, env=env, timeout=600, cwd=scenes.ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'] + '\n' + proc.stderr[-3000:])
    return out


class TestThePage(unittest.TestCase):
    """INJECTED: the payments of the scene are records made by the driver (note_outgoing_payment called directly) and an item
    of the history in place of the wallet's own"""
    LONG = 'word ' * 819 + '\n' + '\n'.join(['a line <b>of</b> many'] * 40)

    @classmethod
    def setUpClass(cls):
        cls.out = _run_page([
            dict(name='both', message=THANKS, description=COFFEE),
            dict(name='typed', message=THANKS, description=''),
            dict(name='described', message=None, description=COFFEE, type=MINE),
            dict(name='nothing', message=None, description=''),
            dict(name='of the service', message=None, description='', service=SERVICE),
            dict(name='long', message=None, description='', service=cls.LONG[:4096]),
        ])
        cls.jobs = {j['name']: j for j in cls.out['jobs']}

    def test_q1_the_two_rows(self):
        self.assertEqual({'both': ([THANKS], [COFFEE]), 'typed': ([THANKS], []), 'described': ([''], [COFFEE]),
                          'nothing': ([''], []), 'of the service': ([''], [SERVICE]), 'long': ([''], [self.LONG[:4096]])},
                         {name: (j['label'], j['said']) for name, j in self.jobs.items()})
        self.assertEqual([True, True, True, True],
                         [self.jobs[n]['under'] for n in ('both', 'described', 'of the service', 'long')])

    def test_q1_the_empty_label_is_edited(self):
        j = self.jobs['described']
        self.assertEqual(([MINE], [COFFEE], MINE), (j['edited']['label'], j['edited']['said'], j['stored']))

    def test_q1_a_long_text_is_whole_and_scrolls(self):
        j = self.jobs['long']
        self.assertEqual(([False], True, True), (j['cut'], j['inside'], j['scrolls']))
        self.assertGreater(j['lines'][0], 40)

    def test_q1_no_messages(self):
        self.assertEqual(([], []), (self.out['pythonErrors'], scenes._qml_messages(self.out)))


class TestTheRowsOfOthers(unittest.TestCase):
    """INJECTED: as in TestThePage; the LNURL records are written by the driver too"""
    ADDRESS = dict(address='pay@coffee.example', callback_host='pay.cb.example')
    BARE = dict(callback_host='pay.cb.example')
    HOSTILE = '<b>Coffee</b> <img src="http://127.0.0.1:9/a.png"> <a href="https://evil.example">here</a> &lt;'
    HOSTILE_HOST = '<b>pay</b>.<a href="x">evil.example'
    SAID = "Recipient's description"

    @classmethod
    def setUpClass(cls):
        cls.out = _run_page([
            dict(name='address', message=THANKS, description='', payee=cls.ADDRESS),
            dict(name='address, described', message=None, description='', service=SERVICE, payee=cls.ADDRESS),
            dict(name='bare LNURL', message=THANKS, description=COFFEE, payee=cls.BARE),
            dict(name='no LNURL', message=THANKS, description=COFFEE),
            dict(name='older', older=True, message=None, payee=cls.ADDRESS),
            dict(name='older, bare LNURL', older=True, message=None, payee=cls.BARE),
            dict(name='older, labelled', older=True, message=MINE, payee=cls.ADDRESS),
            dict(name='older, labelled now', older=True, message=None, payee=cls.ADDRESS, type=MINE),
            dict(name='hostile', message=THANKS, description=cls.HOSTILE, payee=dict(callback_host=cls.HOSTILE_HOST)),
        ] + [dict(name=name, message=THANKS, description='', service=('x' + mark) * 2000)
             for name, mark in (('LF', '\n'), ('LS', '\u2028'))])
        cls.jobs = {j['name']: j for j in cls.out['jobs']}

    @classmethod
    def rows(cls, state: dict) -> list:
        """«Label» and the rows under it, from the top"""
        return [tuple(r) for r in state['rows'] if r[0] in ('Label', 'Recipient', 'Provider', cls.SAID)]

    def test_q3_whom_the_person_paid(self):
        self.assertEqual({
            'address': [('Label', THANKS), ('Recipient', 'pay@coffee.example')],
            'address, described': [('Label', ''), ('Recipient', 'pay@coffee.example'), (self.SAID, SERVICE)],
            'bare LNURL': [('Label', THANKS), ('Provider', 'pay.cb.example'), (self.SAID, COFFEE)],
            'no LNURL': [('Label', THANKS), (self.SAID, COFFEE)],
        }, {name: self.rows(self.jobs[name]) for name in ('address', 'address, described', 'bare LNURL', 'no LNURL')})

    def test_q3_an_older_payment(self):
        self.assertEqual({
            'older': [('Label', 'pay@coffee.example')],
            'older, bare LNURL': [('Label', 'pay.cb.example')],
            'older, labelled': [('Label', MINE), ('Recipient', 'pay@coffee.example')],
            'older, labelled now': [('Label', 'pay@coffee.example')],
        }, {name: self.rows(self.jobs[name]) for name in ('older', 'older, bare LNURL', 'older, labelled',
                                                          'older, labelled now')})
        self.assertEqual([('Label', MINE), ('Recipient', 'pay@coffee.example')],
                         self.rows(self.jobs['older, labelled now']['edited']))

    def test_q3_a_hostile_text_is_drawn_as_it_is_and_cannot_be_pressed(self):
        j = self.jobs['hostile']
        self.assertEqual([('Label', THANKS), ('Provider', self.HOSTILE_HOST), (self.SAID, self.HOSTILE)], self.rows(j))
        plain = 0  # Text.PlainText
        self.assertEqual(([[plain, plain], [plain, plain]], []), (j['formats'], j['pressable']))  # (the name, the text)

    def test_q3_a_text_of_many_lines_is_cut(self):
        self.assertEqual({'LF': [41], 'LS': [41]}, {n: self.jobs[n]['lines'] for n in ('LF', 'LS')})

    def test_q3_no_messages(self):
        self.assertEqual(([], []), (self.out['pythonErrors'], scenes._qml_messages(self.out)))


class TestHistoryRow(unittest.TestCase):

    def test_q2_one_line(self):
        texts = [COFFEE, 'long words ' * 400, 'Coffee\u2028and cake', 'Coffee\r\nand cake', 'Coffee\nand cake']
        rows = [(text, 1000 + i, '10:0%d' % i, 'today') for i, text in enumerate(texts)]
        measured = run_history(rows, [{}])['steps'][0]['rows']
        self.assertEqual(len(texts), len(measured))
        got = []
        for text, row in zip(texts, measured):
            drawn = [t for t in row['texts'] if t['text'] == text]
            self.assertEqual(1, len(drawn), text[:20])
            got.append((drawn[0]['lines'], row['height']))
        self.assertEqual([(1, measured[0]['height'])] * len(texts), got)
