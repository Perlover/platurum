"""Platurum, track lnurl-pay-page (BR-676, plan v2 D8 + check N14; acceptance 1, 6): where an LNURL-pay request goes.

- TestLnurlPayRoute (behaviour, QML): the REAL WalletMainView.qml with the REAL PaymentFlow.qml, the scene of
  test_qml_whats_new_scenes (its stand-ins: the tabs, the invoice page, the LNURL-pay page, the withdrawal and login
  windows; the parser emits lnurlRetrieved, then lnurlPayResolved, as qeinvoice.py on_lnurl_pay): the request opens
  ONE page, the LNURL-pay page — no window, no invoice page; an invoice page of the shared parser under it is marked
  superseded once it stands (it no longer holds what it was opened for), an invoice page of another object is not;
  nothing in the flow asks the parser for an invoice (its lnurlGetInvoice: 0 calls, the stand-in records it); the page
  holds the very identifier the parser emitted, not another object and not none (fix round 1, review P1).
- TestEveryCarrierOnePage (behaviour, Python): the app's resolver (REAL QEPIResolver) over a real mock Lightning wallet,
  its identifier handed to the REAL QEInvoiceParser as PaymentFlow does (test_pay_parse_routing's kit): a Lightning
  address, `lightning:` with it (check N13), a bech32 LNURL and `lightning:` with it — each gives exactly one
  lnurlPayResolved, with the identifier whose first-step URL is the request's.
Expected values: literals by hand (the stand-ins' objectNames, the URLs of tests/pay_parse_inputs).
"""
import os
from unittest import mock

from electrum.gui.qml.qeinvoice import QEInvoiceParser

from . import test_qml_whats_new_scenes as _wn
from .test_pay_parse_routing import _Route, PAY
from ..pay_parse_inputs import lnurl_of, PAY_URL

_STUB_PAGE = 'import QtQuick\nItem { objectName: "stubInvoicePage"; property var flow; property var invoice; ' \
             'property bool payImmediately; property bool superseded: false; ' \
             'readonly property bool m3InvoicePage: true; function paymentUnderway() { return false } }\n'

assert _wn._WALLET.endswith('}\n')
_SCENE = _wn._WALLET[:-2] + r'''
    Component { id: invoicePageComponent; InvoicePage {} }
    // an invoice page over the view: of the flow's shared parser, or of another object
    function pushPage(ofParser) {
        stackView.push(invoicePageComponent, { invoice: ofParser ? view.paymentFlow.invoiceParser
                                                                 : view.paymentFlow.requestDetails }, StackView.Immediate)
        return state()
    }
    function pages() {
        var r = []
        for (var i = 0; i < stackView.depth; i++) {
            var it = stackView.get(i)
            r.push([it.objectName, it.superseded === undefined ? null : it.superseded])
        }
        return JSON.stringify({ pages: r, dialog: app.lastDialog === null ? null : app.lastDialog.objectName,
                                asked: view.paymentFlow.invoiceParser.lnurlInvoicesAsked })
    }
    // the identifier the page on top was given: is it the one the parser emitted?
    function handed() {
        var pi = stackView.currentItem.pi
        return JSON.stringify({ top: stackView.currentItem.objectName, given: !!pi,
                                emitted: !!pi && view.paymentFlow.invoiceParser.isEmitted(pi) })
    }
}
'''

_ASK_RECORDER = (
    "    @pyqtSlot()\n    def announceLnurlPay(self):\n",
    "    lnurlInvoicesAskedChanged = pyqtSignal()\n"
    "    @pyqtProperty(int, notify=lnurlInvoicesAskedChanged)\n"
    "    def lnurlInvoicesAsked(self):\n        return getattr(self, '_asked', 0)\n\n"
    "    @pyqtSlot()\n    @pyqtSlot(str)\n"
    "    def lnurlGetInvoice(self, comment=None):   # recorded: the flow must never call it (BR-676)\n"
    "        self._asked = getattr(self, '_asked', 0) + 1\n\n"
    "    @pyqtSlot(object, result=bool)\n"
    "    def isEmitted(self, pi):\n        return pi is self._emitted\n\n"
    "    @pyqtSlot()\n    def announceLnurlPay(self):\n")
_EMITTED = (
    "        self.lnurlPayResolved.emit(object())\n",
    "        self._emitted = object()   # kept: isEmitted\n        self.lnurlPayResolved.emit(self._emitted)\n")


class TestLnurlPayRoute(_wn._Scenes):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        w = os.path.join(cls.tmp, 'wallet', 'electrum', 'gui', 'qml', 'components_m3')
        with open(os.path.join(w, 'InvoicePage.qml'), 'w', encoding='utf-8') as f:
            f.write(_STUB_PAGE)

    def walk(self, steps):
        driver = _wn._DRIVER
        try:
            for old, new in (_ASK_RECORDER, _EMITTED):
                assert _wn._DRIVER.count(old) == 1, old
                _wn._DRIVER = _wn._DRIVER.replace(old, new)
            return self.play(_SCENE, steps, copy='wallet', keys=_wn.UPDATE)
        finally:
            _wn._DRIVER = driver

    def test_the_request_opens_its_page(self):
        r = self.walk([['q', ['open']], ['q', ['lnurlPay']], ['settle', 0.3], ['q', ['pages']]])
        self.assertEqual({'pages': [['M3WalletMainView', None], ['stubLnurlPayPage', None]], 'dialog': None,
                          'asked': 0}, r[3])

    def test_the_page_holds_the_request(self):
        r = self.walk([['q', ['open']], ['q', ['lnurlPay']], ['settle', 0.3], ['q', ['handed']]])
        self.assertEqual({'top': 'stubLnurlPayPage', 'given': True, 'emitted': True}, r[3])

    def test_an_invoice_page_of_the_parser_is_superseded(self):
        r = self.walk([['q', ['open']], ['q', ['pushPage', True]], ['q', ['lnurlPay']], ['settle', 0.3],
                       ['q', ['pages']]])
        self.assertEqual([['M3WalletMainView', None], ['stubInvoicePage', True], ['stubLnurlPayPage', None]],
                         r[4]['pages'])

    def test_an_invoice_page_of_another_object_is_not(self):
        r = self.walk([['q', ['open']], ['q', ['pushPage', False]], ['q', ['lnurlPay']], ['settle', 0.3],
                       ['q', ['pages']]])
        self.assertEqual([['M3WalletMainView', None], ['stubInvoicePage', False], ['stubLnurlPayPage', None]],
                         r[4]['pages'])


class TestEveryCarrierOnePage(_Route):

    async def resolved(self, text, reply):
        got = []   # the first-step URL of every identifier lnurlPayResolved hands on
        orig = QEInvoiceParser.on_lnurl_pay

        def on_lnurl_pay(parser, data):
            parser.lnurlPayResolved.connect(lambda pi: got.append(pi.lnurl))
            return orig(parser, data)
        with mock.patch.object(QEInvoiceParser, 'on_lnurl_pay', new=on_lnurl_pay):
            windows, warnings, gets, dns = await self.route(text, reply)
        return windows, got

    async def test_each_carrier_one_page(self):
        for text, first_step in (('pay@coffee.example', 'https://coffee.example/.well-known/lnurlp/pay'),
                                 ('lightning:pay@coffee.example', 'https://coffee.example/.well-known/lnurlp/pay'),
                                 (lnurl_of(PAY_URL), PAY_URL),
                                 ('lightning:' + lnurl_of(PAY_URL).lower(), PAY_URL)):
            with self.subTest(text=text):
                windows, got = await self.resolved(text, PAY)
                self.assertEqual(([('pay', 2, 'pay.cb.example')], [first_step]), (windows, got))
