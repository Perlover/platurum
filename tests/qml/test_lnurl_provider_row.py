"""Platurum, track lnurl-safety (BR-585, plan v2 D4 + its revision row N7): the «Provider» row of the LNURL-pay window
names the callback's host — in ASCII, without userinfo or port — never the callback's raw netloc.

Behaviour:
- test_the_key: a real PaymentIdentifier of a bech32 LNURL (tests/pay_parse_inputs.py), its real _do_resolve with only
  Network.async_send_http_on_proxy replaced (the service's answer: a callback with userinfo and a port, or an IDN host),
  handed to the REAL QEInvoiceParser.on_lnurl_pay: the key the row reads.
- test_the_row: the whole chain of tests/qml/test_lnurl_amount.py (its driver and scene, changed here by text only: the
  callback of its LNURL-pay request comes from this cell, the scene gains a reader of the row by its objectName): the
  request reaches the REAL QEInvoiceParser through fromResolvedPaymentIdentifier, which opens the REAL LnurlPayDialog
  as PaymentFlow does; its job is that file's «u1» (the window alone). Plan v2 N7 said the composite would be measured
  by that file's `messages == []`; that file asserts the messages of its page-alone jobs only, and under «on_lnurl_pay
  without service_host» it stayed green (this track's report), so the cell stands on that scene itself.
Expected values: literals by hand (the host of the made-up callback; the ASCII form of «кафе.example» of
tests/pay_parse_inputs.py, IDN_ASCII).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from unittest import mock

from electrum.gui.qml.qeinvoice import QEInvoiceParser
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier

from .. import ElectrumTestCase
from ..pay_parse_inputs import lnurl_of, PAY_URL
from .qt_util import create_qcoreapplication, delete_qobject
from . import test_lnurl_amount as amount

PAY = {'tag': 'payRequest', 'minSendable': 1000, 'maxSendable': 1000000000, 'metadata': '[["text/plain","coffee"]]'}
SPOOFING_CALLBACK = 'https://trusted.example@other.example:8443/cb'

_READER = r'''    function providerText() {   // track lnurl-safety: the text of the «Provider» row (null: no row)
        function findNamed(item, name) {
            if (!item) return null
            if (item.objectName === name) return item
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) { var r = findNamed(kids[i], name); if (r) return r }
            if (item.contentItem && item.contentItem !== item) return findNamed(item.contentItem, name)
            return null
        }
        var p = dlg ? findNamed(dlg.contentItem, 'lnurlProvider') : null
        return JSON.stringify(p ? p.text : null)
    }
    function openedCount() { return _opened }'''


def _patched(text, pairs):
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def _run(job, callback):
    driver = _patched(amount._DRIVER, (
        ("callback_url='https://pay.coffee.example/cb'", "callback_url=args['callback']"),
        ("    r['dialogOpened'] = json.loads(w.dialogState())\n",
         "    r['dialogOpened'] = json.loads(w.dialogState())\n    r['provider'] = json.loads(w.providerText())\n")))
    scene = _patched(amount._SCENE, (('    function openedCount() { return _opened }', _READER),))
    tmp = tempfile.mkdtemp(prefix='lnurl-provider-')
    try:
        a = dict(jobs=[job], texts={}, m3=amount.M3, scene=scene, tmp=tmp, seed=amount.SEED, callback=callback)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', driver, amount.ROOT, json.dumps(a)], capture_output=True, text=True,
                              env=env, timeout=600, cwd=amount.ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'] + '\n' + proc.stderr[-3000:])
    return out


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

    def test_the_row(self):
        out = _run(dict(name='prov', page=False, range=[100, 100_000], dialogTyped='7000', reply='now'),
                   SPOOFING_CALLBACK)
        self.assertEqual('other.example', out['prov']['provider'])
