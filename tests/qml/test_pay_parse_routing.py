"""Platurum, track pay-parse (BR-566), cell C2 of plan v1 (+ check E1, E3 is in test_pay_parse_scenes.py, E10, E11, E12,
go-ahead N1): every input reaches exactly ONE window, and the network sees only the LNURL's own URL.

The app's resolver of the «Send» field (QEPIResolver, the one entry of the scanner, the field, Paste and the links from
outside), REAL, over a real wallet (a mock Lightning wallet of the test kit), handing its payment identifier to the REAL
QEInvoiceParser and QERequestDetails as components_m3/PaymentFlow.qml hands it (PIResolver.onInvoiceResolved ->
invoiceParser.fromResolvedPaymentIdentifier, onRequestResolved -> requestDetails.fromResolvedPaymentIdentifier: the
two lines are repeated here; the real QML over the real resolver: test_pay_parse_scenes.py). The windows, as the flow
opens them: the LNURL-pay page (invoiceParser.lnurlPayResolved of an LNURLPayRequest, BR-676), the withdrawal window
(requestDetails.needsLNURLUserInput), the invoice page (invoiceParser.validationSuccess; the warning of no channels
that comes before it is recorded apart: one page, check E11), the login entry (resolver.authRequested), an error
dialog (resolver.resolveError, invoiceParser.validationError). Run as on the phone (Android: no OpenAlias); the
network of LNURL replaced and counted (tests/privacy_send_helpers.py NetHttp: one reply for any URL), DNS counted.
Expected values: literals by hand — the URLs the LNURLs encode (tests/pay_parse_inputs.py), the sentences of the plan
and of the app (Could not resolve LNURL, Unknown invoice), the hosts of the made-up servers' callbacks.
"""
import asyncio
from unittest import mock

from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser
from electrum.gui.qml.qepiresolver import QEPIResolver
from electrum.gui.qml.qerequestdetails import QERequestDetails
from electrum.gui.qml.qewallet import QEWallet
from electrum.lnworker import LNWallet

from ..i18n_fixtures import LoaderStateMixin
from ..pay_parse_inputs import (lnurl_of, K1, PAY_URL, WITHDRAW_URL, FAST_WITHDRAW_URL, LOGIN_URL, IDN_ASCII, WEB_LINK,
                                WEB_LINK_RU, login, MISMATCH)
from ..privacy_send_helpers import Dns, NetHttp, run_what_was_started
from ..test_lnurl_success import ln_invoice
from .qt_util import delete_qobject
from .test_qml_privacy_send import _Labels, _android

ADDR = 'tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx'   # BIP-173's testnet P2WPKH vector
PAY = {'tag': 'payRequest', 'callback': 'https://pay.cb.example/cb', 'minSendable': 1000, 'maxSendable': 1000000000,
       'metadata': '[["text/plain","coffee"]]'}
# N1: the callback carries userinfo and a port; the window's title names its host only
WITHDRAW = {'tag': 'withdrawRequest', 'callback': 'https://trusted.example@other.example:8443/cb', 'k1': K1,
            'minWithdrawable': 1000, 'maxWithdrawable': 2000000, 'defaultDescription': 'voucher'}
ONCHAIN = int(QEInvoice.Type.OnchainInvoice)
LIGHTNING = int(QEInvoice.Type.LightningInvoice)
LNURL_PAY = int(QEInvoice.Type.LNURLPayRequest)
NOT_RESOLVED_LNURL = 'Could not resolve LNURL\n\n'


class _ChannelsPresent(dict):
    """the wallet's channels as the parser tests them (qeinvoice.py: `if ... lnworker.channels`): present to `bool`;
    no channel in it, so no channel's figures are read (the run's subject is the choice of the page, not the amounts)"""

    def __bool__(self):
        return True


class _Route(_Labels):

    async def route(self, text, reply=None, *, channels=False):
        """the «Send» field given `text`: (the windows opened, the warnings, the HTTP requests, the DNS queries)"""
        qw = QEWallet(self.wallet())
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        resolver, parser, details = QEPIResolver(), QEInvoiceParser(), QERequestDetails()
        for o in (resolver, parser, details):
            self.addCleanup(delete_qobject, o)
            o.wallet = qw
        windows, warnings = [], []
        # as components_m3/PaymentFlow.qml (PIResolver.onInvoiceResolved / onRequestResolved)
        resolver.invoiceResolved.connect(parser.fromResolvedPaymentIdentifier)
        resolver.requestResolved.connect(details.fromResolvedPaymentIdentifier)
        resolver.resolveError.connect(lambda code, message: windows.append(('error', code, message)))
        resolver.authRequested.connect(lambda pi, message: windows.append(('login', message)))
        parser.validationError.connect(lambda code, message: windows.append(('invalid', code, message)))
        parser.validationWarning.connect(lambda code, message: warnings.append(code))
        parser.validationSuccess.connect(lambda: windows.append(('invoice', parser.invoiceType)))
        # BR-676 (track lnurl-pay-page plan v2 D8): the LNURL-pay page opens on lnurlPayResolved (PaymentFlow.qml)
        parser.lnurlPayResolved.connect(
            lambda pi: windows.append(('pay', parser.invoiceType, parser.lnurlData['domain'])))
        details.needsLNURLUserInput.connect(lambda: windows.append(('withdraw', details.lnurlData['service_host'])))
        net = NetHttp(reply if reply is not None else {})
        chans = _ChannelsPresent() if channels else {}
        with _android(True), Dns() as dns_, net, \
                mock.patch.object(LNWallet, 'channels', new=property(lambda self: chans)):
            resolver.recipient = text
            for _ in range(200):
                if not resolver.busy:
                    break
                await asyncio.sleep(0)
            await run_what_was_started()
        self.assertFalse(resolver.busy)
        return windows, warnings, net.calls, dns_.calls


class TestEveryInputOneWindow(_Route):

    async def check(self, text, reply, windows, gets, *, warnings=(), channels=False):
        with self.subTest(text=text):
            self.assertEqual((windows, list(warnings), gets, []),
                             await self.route(text, reply, channels=channels))

    async def test_onchain(self):
        await self.check(ADDR, None, [('invoice', ONCHAIN)], [])
        await self.check(f'bitcoin:{ADDR}?amount=0.00001', None, [('invoice', ONCHAIN)], [])

    async def test_bip21_with_an_invoice_as_today(self):
        uri = f'bitcoin:{ADDR}?amount=0.00001&lightning={ln_invoice(amount_msat=1_000_000)}'
        await self.check(uri, None, [('invoice', ONCHAIN)], [])                    # no channels: on-chain
        await self.check(uri, None, [('invoice', LIGHTNING)], [], channels=True)   # channels: Lightning

    async def test_bolt11(self):
        b11 = ln_invoice()
        await self.check(b11, None, [('invoice', LIGHTNING)], [], warnings=['no_channels'])
        await self.check(f'lightning:{b11}', None, [('invoice', LIGHTNING)], [], channels=True)

    async def test_lightning_address(self):
        await self.check('pay@coffee.example', PAY, [('pay', LNURL_PAY, 'pay.cb.example')],
                         [('get', 'https://coffee.example/.well-known/lnurlp/pay', None)])

    async def test_bech32_lnurl_pay_and_withdraw(self):
        for text in (lnurl_of(PAY_URL), 'lightning:' + lnurl_of(PAY_URL).lower()):
            await self.check(text, PAY, [('pay', LNURL_PAY, 'pay.cb.example')], [('get', PAY_URL, None)])
        for text in (lnurl_of(WITHDRAW_URL), 'lightning:' + lnurl_of(WITHDRAW_URL)):
            await self.check(text, WITHDRAW, [('withdraw', 'other.example')], [('get', WITHDRAW_URL, None)])

    async def test_lnurl_carried_by_bip21_and_web_links(self):
        w = lnurl_of(WITHDRAW_URL)
        for text in (f'bitcoin:{ADDR}?amount=0.001&lightning={w}', f'https://shop.example/landing?id=1&lightning={w}&x=2',
                     f'domain.example?LIGHTNING={w}'):
            await self.check(text, WITHDRAW, [('withdraw', 'other.example')], [('get', WITHDRAW_URL, None)])
        await self.check(f'https://shop.example/?lightning={lnurl_of(PAY_URL)}', PAY,
                         [('pay', LNURL_PAY, 'pay.cb.example')], [('get', PAY_URL, None)])

    async def test_lud17_schemes_and_their_kind(self):
        await self.check('lnurlp://pay.coffee.example/lnurlp/7', PAY, [('pay', LNURL_PAY, 'pay.cb.example')],
                         [('get', PAY_URL, None)])
        await self.check('lnurlw://svc.example/lnurlw/9', WITHDRAW, [('withdraw', 'other.example')],
                         [('get', WITHDRAW_URL, None)])
        # D4: the scheme and the server's tag disagree -> an error, never the other window
        await self.check('lnurlw://svc.example/lnurlw/9', PAY, [('error', 'resolve', NOT_RESOLVED_LNURL + MISMATCH)],
                         [('get', WITHDRAW_URL, None)])
        await self.check('lnurlp://pay.coffee.example/lnurlp/7', WITHDRAW,
                         [('error', 'resolve', NOT_RESOLVED_LNURL + MISMATCH)], [('get', PAY_URL, None)])

    async def test_an_idn_callback_host_in_ascii(self):
        # N1: the withdrawal window names a callback at «кафе.example» by its ASCII form
        await self.check(lnurl_of(WITHDRAW_URL), dict(WITHDRAW, callback='https://кафе.example/cb'),
                         [('withdraw', IDN_ASCII)], [('get', WITHDRAW_URL, None)])

    async def test_a_fast_withdraw_tag_is_not_a_login(self):
        # E10: LUD-08's tag=withdrawRequest in the URL: asked and withdrawn as today
        await self.check(lnurl_of(FAST_WITHDRAW_URL), WITHDRAW, [('withdraw', 'other.example')],
                         [('get', FAST_WITHDRAW_URL, None)])

    async def test_a_lud08_link_opens_only_the_kind_it_names(self):
        # BR-584 (plan lnurl-safety v2 D3): the fast-withdraw voucher answered with a payRequest never opens Pay; a URL
        # naming payRequest, answered so, opens it
        await self.check(lnurl_of(FAST_WITHDRAW_URL), PAY, [('error', 'resolve', NOT_RESOLVED_LNURL + MISMATCH)],
                         [('get', FAST_WITHDRAW_URL, None)])
        fast_pay = 'https://pay.coffee.example/p?tag=payRequest'
        await self.check(lnurl_of(fast_pay), PAY, [('pay', LNURL_PAY, 'pay.cb.example')], [('get', fast_pay, None)])

    async def test_login_asks_nobody(self):
        for text in (f'keyauth://auth.other.example/l?tag=login&k1={K1}', lnurl_of(LOGIN_URL),
                     f'https://shop.example/r?lightning={lnurl_of(LOGIN_URL)}'):   # E1: the LNURL's host, not shop's
            await self.check(text, PAY, [('login', login('auth.other.example'))], [])
        await self.check(f'keyauth://site.example?tag=login&k1={K1}', PAY, [('login', login('site.example'))], [])
        # keyauth:// is a login by its scheme alone (no `tag`): nobody is asked, though the server would answer a
        # withdrawal
        await self.check(f'keyauth://site.example/l?k1={K1}', WITHDRAW, [('login', login('site.example'))], [])

    async def test_a_web_link_asks_nobody(self):
        for text in ('https://shop.example/landing', f'https://mempool.space/address/{ADDR}'):
            await self.check(text, PAY, [('error', 'not_payment', WEB_LINK)], [])

    async def test_an_invoice_inside_a_web_link(self):
        # E12 (beyond the brief's table, taken by the coordinator)
        await self.check(f'https://shop.example/r?lightning={ln_invoice()}', None, [('invoice', LIGHTNING)], [],
                         channels=True)

    async def test_anything_else_as_today(self):
        for text in ('garbage text', f'https://shop.example/r?lightning={lnurl_of(PAY_URL)}&lightning={lnurl_of(PAY_URL)}'):
            await self.check(text, PAY, [('invalid', 'unknown', 'Unknown invoice')], [])


class TestWebLinkInRussian(LoaderStateMixin, _Route):
    """E1: the sentence of a web link from the shipped Russian catalog (contrib/platurum/locale/po/ru_RU.po)"""

    async def test_web_link_in_russian(self):
        self.install_shipped_fork('ru_RU')
        self.assertEqual(([('error', 'not_payment', WEB_LINK_RU)], [], [], []),
                         await self.route('https://shop.example/landing', {}))
