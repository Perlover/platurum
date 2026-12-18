"""Platurum, track pay-parse (BR-566), cell C4 of plan v1 (+ go-ahead N1, N7): the withdrawal window says RECEIVE.

The real LnurlWithdrawDialog.qml in the scene of tests/qml/test_can_receive_lnurl.py (its script, with two changes made
here by text: the request's data comes from a REAL resolution instead of the scene's hand-made dict, and the scene
gains a function that reads the window's texts). The resolution: a real PaymentIdentifier of a bech32 LNURL
(tests/pay_parse_inputs.py), its real _do_resolve with only Network.async_send_http_on_proxy replaced (the service's
answer below, its callback with userinfo and a port), handed to the REAL QERequestDetails.fromResolvedPaymentIdentifier
(the key 'service_host' the title reads). In English: the title «Receive from other.example» (the callback's host, no
userinfo, no port: N1), the first line says the money comes to this wallet, the button «Receive». In Russian (the
shipped contrib/platurum/locale/po/ru_RU.po compiled by the shipped compiler, Electrum's catalog absent): the title,
the line and the button in Russian (the button is the fork's own «Получить», a verb as on Home's Receive button, in
place of Electrum's context-free noun «Получение»: BR-566 review A6).
Track lnurl-safety (BR-585, plan v2 D4): the «Provider» row (read by its objectName) names the same host as the title —
«other.example», never the callback's raw «trusted.example@other.example:8443».
Expected values: literals by hand (the plan's strings and their Russian, tests/pay_parse_inputs.py's URL).
"""
import json
import os
import subprocess
import sys
import unittest

from ..pay_parse_inputs import lnurl_of, K1, WITHDRAW_URL
from .test_can_receive_lnurl import _SCRIPT, ROOT

REPLY = {'tag': 'withdrawRequest', 'callback': 'https://trusted.example@other.example:8443/cb', 'k1': K1,
         'minWithdrawable': 1000, 'maxWithdrawable': 2000000, 'defaultDescription': 'voucher'}

_HAND_MADE = ("from electrum.lnurl import LNURL3Data\n"
              "# upstream-490 D3: the object itself (upstream #11384), as on_pi_resolved keeps it\n"
              "details._lnurlData = LNURL3Data(callback_url='https://example.org/cb', k1='00', default_description='test',\n"
              "                                min_withdrawable_sat=P['min'], max_withdrawable_sat=P['max'])\n"
              "details._wallet = SimpleNamespace(wallet=SimpleNamespace(create_request=create_request), name='w')\n")
_REAL = r'''
import asyncio
import faulthandler
from unittest import mock
faulthandler.dump_traceback_later(120, exit=True)   # a hang is shown with its stack, not as a timeout
from electrum import i18n
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier
if P.get('lang'):
    import importlib.util
    _spec = importlib.util.spec_from_file_location(
        'platurum_i18n_tool', os.path.join(os.getcwd(), 'contrib', 'platurum', 'locale', 'i18n_tool.py'))
    TOOL = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(TOOL)
    fork, empty = tempfile.mkdtemp(), tempfile.mkdtemp()
    TOOL.compile_po(os.path.join(os.getcwd(), 'contrib', 'platurum', 'locale', 'po', P['lang'] + '.po'),
                    os.path.join(fork, P['lang'], 'LC_MESSAGES', 'platurum.mo'))
    i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty
    i18n.set_language(P['lang'])
    from electrum.gui.common_qt.i18n import ElectrumTranslator
    translator = ElectrumTranslator()   # installed after the window is made, as the other scenes do (below)
async def _send(method, url, **kwargs):
    return json.dumps(P['reply'])
pi = PaymentIdentifier(None, P['text'])
with mock.patch.object(Network, 'async_send_http_on_proxy', new=_send):
    asyncio.run(pi._do_resolve())
details._wallet = SimpleNamespace(wallet=SimpleNamespace(create_request=create_request), name='w')
details.fromResolvedPaymentIdentifier(pi)
'''
_TEXTS = r'''    function findDirection(item) {
        if (!item) return null
        if (item.objectName === 'withdrawDirection') return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var r = findDirection(kids[i]); if (r) return r }
        if (item.contentItem && item.contentItem !== item) return findDirection(item.contentItem)
        return null
    }
    function texts() {
        var d = findDirection(dlg ? dlg.contentItem : null)
        var bs = dlg ? dlg.buttons : []
        // BR-595 (withdraw-wait, plan v2 D7): «Close» is read apart (its text only in English: E2)
        var close = bs.filter(function(b) { return b.objectName === 'withdrawClose' })[0]
        return JSON.stringify({ title: dlg ? dlg.title : null, direction: d ? d.text : null,
                                buttons: bs.filter(function(b) { return b.objectName !== 'withdrawClose' })
                                           .map(function(b) { return b.text }),
                                close: close ? close.enabled : null, closeText: close ? close.text : null })
    }
    function findNamed(item, name) {
        if (!item) return null
        if (item.objectName === name) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var r = findNamed(kids[i], name); if (r) return r }
        if (item.contentItem && item.contentItem !== item) return findNamed(item.contentItem, name)
        return null
    }
    function provider() {   // BR-585 (plan lnurl-safety v2 D4): the text of the «Provider» row
        var p = findNamed(dlg ? dlg.contentItem : null, 'lnurlProvider')
        return JSON.stringify(p ? p.text : null)
    }
    function withdraw() {'''


_SETTLE = "pump(300)\n\ndef call(name):"
_TRANSLATED = ("if P.get('lang'):\n    app.installTranslator(translator)\n    engine.retranslate()\n"
               "pump(300)\n\ndef call(name):")


def _script():
    s = _SCRIPT
    for old, new in ((_HAND_MADE, _REAL), ('    function withdraw() {', _TEXTS), (_SETTLE, _TRANSLATED),
                     ("out = {'opened': call('state'),",
                      "out = {'texts': call('texts'), 'provider': call('provider'), 'opened': call('state'),")):
        assert s.count(old) == 1, old
        s = s.replace(old, new)
    return s


def _run(params):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _script(), json.dumps(params)], capture_output=True, text=True,
                          env=env, cwd=ROOT, timeout=300)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if proc.returncode != 0 or not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-3000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    return out


class TestTheWithdrawalWindowSaysReceive(unittest.TestCase):
    """behaviour: the real window over a real resolution"""

    def test_in_english(self):
        out = _run({'min': 1000, 'max': 2000, 'can': 1_000_000, 'steps': [], 'text': lnurl_of(WITHDRAW_URL),
                    'reply': REPLY})
        self.assertEqual({'title': 'Receive from other.example',
                          'direction': 'other.example sends the money to this wallet. Nothing is paid from your balance.',
                          'buttons': ['Receive'], 'close': True, 'closeText': 'Close'}, out['texts'])

    def test_in_russian(self):
        out = _run({'min': 1000, 'max': 2000, 'can': 1_000_000, 'steps': [], 'text': lnurl_of(WITHDRAW_URL),
                    'reply': REPLY, 'lang': 'ru_RU'})
        self.assertEqual({'title': 'Получить с other.example',
                          'direction': 'other.example переводит деньги в этот кошелёк. С вашего баланса ничего не '
                                       'списывается.',
                          'buttons': ['Получить'], 'close': True},
                         {k: v for k, v in out['texts'].items() if k != 'closeText'})

    def test_the_provider_row(self):
        # BR-585 (plan lnurl-safety v2 D4): the row names the host the title names — no userinfo, no port
        out = _run({'min': 1000, 'max': 2000, 'can': 1_000_000, 'steps': [], 'text': lnurl_of(WITHDRAW_URL),
                    'reply': REPLY})
        self.assertEqual('other.example', out['provider'])


if __name__ == '__main__':
    unittest.main()
