"""Platurum, track lnurl-error (BR-271): what the mobile dialog is given when the recipient's server answers the
second LNURL-pay step with an error. A REAL PaymentIdentifier finalized through the real callback_lnurl (only the
network call replaced), then the LNURL end of QEInvoiceParser (_on_lnurl_finished, called as the queued signal calls
it): its lnurlError signal — the text components_m3/PaymentFlow.qml (InvoiceParser.onLnurlError) puts into the
«Error» dialog — carries the server's reason after our sentence, the page stays the LNURL request and nothing waits in
the wallet to be paid.
Expected values: literals written by hand (the sentences of tests/test_lnurl_error.py).
"""
from unittest import mock

from electrum.network import Network
from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser
from electrum.gui.qml.qetypes import QEAmount

from .qt_util import delete_qobject
from .test_explain_next_pay import _PayKit
from ..test_lnurl_error import RECORDED, PAY_ERROR, NO_INVOICE, RECORDED_SHOWN, finalize_pi
from ..test_lnurl_success import _Http


class TestTheDialogText(_PayKit):

    def parser_at_lnurl(self):
        p = QEInvoiceParser()
        self.addCleanup(delete_qobject, p)
        self.addCleanup(p.unregister_callbacks)
        p.wallet = self.qw
        p._lnurlData = dict(domain='pay.cb.example', callback_url='https://pay.cb.example/cb', min_sendable_sat=1,
                            max_sendable_sat=10_000, metadata_plaintext='', comment_allowed=0)
        p.setValidLNURLPayRequest()
        p.amountOverride = QEAmount(amount_sat=1000, amount_msat=1_000_000)
        return p

    async def test_the_servers_reason_reaches_the_dialog(self):
        self.wallet_of('3')
        for reply, text in ((RECORDED, PAY_ERROR + '\n' + RECORDED_SHOWN), ({'pr': ''}, NO_INVOICE)):
            with self.subTest(reply=reply):
                pi = finalize_pi()
                p = self.parser_at_lnurl()
                got, ok = [], []
                p.lnurlError.connect(lambda code, message: got.append((code, message)))
                p.validationSuccess.connect(lambda: ok.append(True))
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=_Http(reply)):
                    await pi._do_finalize(amount_sat=1000, can_show_success_action=True)
                p._on_lnurl_finished(pi, 1_000)   # the amount its request asked (BR-392 D3)
                self.assertEqual(([('lnurl', text)], [], QEInvoice.Type.LNURLPayRequest, {}),
                                 (got, ok, p.invoiceType, self.wallet._lnurl_pending))
