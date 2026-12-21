"""Platurum, track lnurl-safety (BR-585, plan v2 D4 + its revision row N7): the «Provider» row of the LNURL-pay window
names the callback's host — in ASCII, without userinfo or port — never the callback's raw netloc. BR-676 (track
lnurl-pay-page): the Material 3 window is gone; the row of its page (LnurlPayPage, its object's `provider`) is measured
by tests/qml/test_lnurl_pay_real_page.py (test_r1_rows, test_r2_idn_and_fixed); the key below is the parser's, which the
classic GUI reads.

Behaviour:
- test_the_key: a real PaymentIdentifier of a bech32 LNURL (tests/pay_parse_inputs.py), its real _do_resolve with only
  Network.async_send_http_on_proxy replaced (the service's answer: a callback with userinfo and a port, or an IDN host),
  handed to the REAL QEInvoiceParser.on_lnurl_pay: the key the row reads.
Expected values: literals by hand (the host of the made-up callback; the ASCII form of «кафе.example» of
tests/pay_parse_inputs.py, IDN_ASCII).
"""
import json
from unittest import mock

from electrum.gui.qml.qeinvoice import QEInvoiceParser
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier

from .. import ElectrumTestCase
from ..pay_parse_inputs import lnurl_of, PAY_URL
from .qt_util import create_qcoreapplication, delete_qobject

PAY = {'tag': 'payRequest', 'minSendable': 1000, 'maxSendable': 1000000000, 'metadata': '[["text/plain","coffee"]]'}
SPOOFING_CALLBACK = 'https://trusted.example@other.example:8443/cb'


class TestThePayWindowProvider(ElectrumTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def lnurl_data(self, callback):
        """the parser's lnurlData after a real resolution answered with `callback`"""
        reply = dict(PAY, callback=callback)

        async def send(method, url, **kwargs):
            return json.dumps(reply)
        pi = PaymentIdentifier(None, lnurl_of(PAY_URL))
        with mock.patch.object(Network, 'async_send_http_on_proxy', new=send):
            await pi._do_resolve()
        p = QEInvoiceParser()
        self.addCleanup(delete_qobject, p)
        self.addCleanup(p.unregister_callbacks)
        p.on_lnurl_pay(pi.lnurl_data)
        return dict(p.lnurlData)

    async def test_the_key(self):
        self.assertEqual(('other.example', 'xn--80akn5b.example'),
                         ((await self.lnurl_data(SPOOFING_CALLBACK)).get('service_host'),
                          (await self.lnurl_data('https://кафе.example/cb')).get('service_host')))
