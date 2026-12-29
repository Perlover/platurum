"""BR-797: what the person reads when the second request of a withdrawal comes to nothing, and how the service is named when the
address it gave for that request has free text for a host.

Behaviour: the real QERequestDetails and the real record (qeapp.LnurlWithdrawals) over the real request
(lnurl.request_lnurl_withdraw_callback, aiohttp) to the servers of test_lnurl_redirects.py on 127.0.0.1; the wallet and the window
are the stand-ins of test_withdraw_wait.py; a timeout and the proxy's refusal are raised as in test_lnurl_refusals.py. The desktop
dialog (TestTheDesktop): its real method over stand-ins of the widgets.
Expected: the sentences typed here, those of the first request as test_lnurl_refusals.py has them."""
import asyncio
import json
from types import SimpleNamespace
from unittest import mock

import aiohttp

from electrum import i18n
from electrum.gui.qml.qeapp import LnurlWithdrawals
from electrum.gui.qml.qeinvoice import QEInvoiceParser
from electrum.gui.qml.qelnurlpay import QELnurlPay
from electrum.gui.qml.qerequestdetails import QERequestDetails
from electrum.lnurl import LNURL3Data, LNURLError
from electrum.network import Network, ProxySettings
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType

from ..pay_parse_inputs import lnurl_of
from ..test_lnurl_refusals import (COULD_NOT_CONNECT, LNURL_500, NOT_CONNECTED, NOT_UNDERSTOOD, PROXY, SILENT, _Refusals,
                                   proxy_refusal)
from .qt_util import create_qcoreapplication, delete_qobject
from .test_withdraw_wait import StandInWallet, T0, Win, pump

K1 = '5a' * 32
WORDS = 'your wallet is out of date. write to help.example now'
SERVER_SAYS = ("The LNURL server answered with an error:\n'no funds here'", "Сервер LNURL ответил ошибкой:\n'no funds here'")


def withdraw_data(callback):
    return LNURL3Data(callback_url=callback, k1=K1, default_description='voucher', min_withdrawable_sat=1000,
                      max_withdrawable_sat=500_000)


class _Withdraw(_Refusals):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.clock, self.msgs = [T0], []
        LnurlWithdrawals.reset_for_tests()
        self.record = LnurlWithdrawals(now=lambda: self.clock[0], notify=lambda w, m: self.msgs.append(m))
        LnurlWithdrawals._instance = self.record
        self.addCleanup(LnurlWithdrawals.reset_for_tests)
        self.details = d = QERequestDetails()
        self.addCleanup(delete_qobject, d)
        d._wallet = SimpleNamespace(wallet=StandInWallet(self.clock), name='w')
        self.errors = []
        d.lnurlError.connect(lambda code, text: self.errors.append((code, text)))

    def link(self, callback, link='https://voucher.example/w'):
        """the link was resolved: its answer names `callback`"""
        self.details.fromResolvedPaymentIdentifier(SimpleNamespace(
            type=PaymentIdentifierType.LNURLW, lnurl=link, lnurl_data=withdraw_data(callback)))

    async def tap(self, window=None):
        """«Receive», until the request has its outcome; returns the request's key"""
        self.details.lnurlRequestWithdrawal(150_000, window)
        key = self.details._wallet.wallet.created[-1]
        for _ in range(400):
            pump()
            if key not in self.record._entries:
                return key
            await asyncio.sleep(0.01)
        self.fail('the request has no outcome')


class TestTheSecondRequest(_Withdraw):

    async def said(self, callback, expected, *, raises=None, cause: str, host='127.0.0.1'):
        """in the window, in English and in Russian; the cause is in one line of the log, the invoice and k1 in none"""
        for column, lang in enumerate(('en_UK', 'ru_RU')):
            self.install_shipped_fork(lang) if column else i18n.set_language(lang)
            with self.subTest(callback=callback[:60], raises=raises, lang=lang):
                self.link(callback)
                win = Win()
                real = Network.async_send_http_on_proxy
                stand_in = mock.AsyncMock(side_effect=raises) if raises else real
                with self.assertLogs('electrum', 'DEBUG') as logs, \
                        mock.patch.object(Network, 'async_send_http_on_proxy', new=stand_in):
                    await self.tap(win)
                self.assertEqual(('error', expected[column], False),
                                 (self.details.withdrawState, self.details.withdrawText, self.details.busy))
                self.assertEqual(1, sum(cause in line for line in logs.output), logs.output)
                self.assertEqual([], [x for x in (K1, 'lnbcrt1standin') if x in '\n'.join(logs.output)])
        self.assertEqual([], self.errors)

    async def test_it_fails(self):
        self.a.routes['/long'] = (200, {}, b'[' + b' ' * 1_000_000 + b']')
        self.a.routes['/list'] = (200, {}, b'[]')
        self.a.routes['/moved'] = (302, {'Location': 'https://elsewhere.example/'}, {'status': 'OK'})
        cases = self.cases()
        for name, expected, cause in (
                ('http 500', LNURL_500, 'HTTP status 500'), ('a page', NOT_UNDERSTOOD, 'Invalid response from LNURL server'),
                ('closed port', NOT_CONNECTED, 'Cannot connect to host'), ('dropped', SILENT, 'Server disconnected'),
                ('timeout', SILENT, 'did not reply in time'), ('proxy', PROXY, 'ProxyConnectionError')):
            url, raises = cases[name]
            await self.said(url, expected, raises=raises, cause='a withdrawal request failed: LNURLError(' if name == 'timeout'
                            else cause)
        await self.said(self.a.url('/long'), NOT_UNDERSTOOD, cause='HTTP response body exceeds 1000000 bytes')
        await self.said(self.a.url('/list'), NOT_UNDERSTOOD, cause='Invalid response from LNURL server')
        await self.said(self.a.url('/moved'), tuple(s.replace('500', '302') for s in LNURL_500),
                        cause='Invalid response from LNURL server')

    async def test_what_is_not_an_lnurl_error(self):
        """nobody was asked (a proxy that hangs up, a host name that cannot be looked up); an exception without a text"""
        long = 'a' * 60
        for raises, expected, name in ((EOFError(), NOT_CONNECTED, 'EOFError'), (UnicodeError('label'), NOT_CONNECTED, 'UnicodeError'),
                                       (TypeError(long), NOT_UNDERSTOOD, 'TypeError'),
                                       (RuntimeError(), ('Unknown error', 'Unknown error'), 'RuntimeError')):
            await self.said(self.a.url('/x'), expected, raises=raises, cause='a withdrawal request failed: ' + name)

    async def test_the_service_answers_with_its_own_words(self):
        self.a.routes['/no'] = (200, {}, {'status': 'ERROR', 'reason': 'no funds here'})
        await self.said(self.a.url('/no'), SERVER_SAYS, cause='a withdrawal request failed: LNURLServerError')

    async def test_the_request_was_delivered(self):
        """the service has the invoice, the connection is dropped, and when aiohttp asks again nobody is there any more, or the proxy hangs
        up: it may still pay, so never «could not connect», nor that the proxy does not answer"""
        onion = 'a' * 56 + '.onion'
        for column, lang in enumerate(('en_UK', 'ru_RU')):
            self.install_shipped_fork(lang) if column else i18n.set_language(lang)
            for proxied, hangs_up in ((False, False), (True, False), (True, True)):
                with self.subTest(lang=lang, proxied=proxied, hangs_up=hangs_up):
                    got = []

                    async def handle(reader, writer):
                        if proxied:
                            await reader.readexactly(3)
                            writer.write(b'\x05\x00')
                            if got:
                                writer.close()
                                return
                            await reader.read(100)
                            writer.write(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
                        got.append(await reader.readuntil(b'\r\n\r\n'))
                        if not hangs_up:
                            server.close()
                        writer.close()
                    server = await asyncio.start_server(handle, '127.0.0.1', 0)
                    port = server.sockets[0].getsockname()[1]
                    self.link(f'http://{onion}/cb' if proxied else f'http://127.0.0.1:{port}/cb')
                    settings = ProxySettings()
                    settings.enabled, settings.mode, settings.host, settings.port = proxied, 'socks5', '127.0.0.1', str(port)
                    with mock.patch.object(Network, 'get_instance', return_value=SimpleNamespace(proxy=settings)):
                        await self.tap(Win())
                    server.close()
                    self.assertEqual([True], [b'lnbcrt1standin' in request for request in got])
                    self.assertEqual(SILENT[column].replace('127.0.0.1', onion if proxied else '127.0.0.1'), self.details.withdrawText)

    async def test_an_address_that_cannot_be_asked(self):
        """a callback that is no web address; the real aiohttp refuses it, nobody is asked"""
        onion = 'a' * 56 + '.onion'
        said = tuple(s.replace('127.0.0.1', '{}') for s in NOT_UNDERSTOOD)
        await self.said(f'ftp://{onion}/x', tuple(s.format(onion) for s in said), cause='Invalid LNURL url')
        # its host is free text: the service is named by the link's
        await self.said(f'https://{WORDS}/x', tuple(s.format('voucher.example') for s in said), cause='a withdrawal request failed: LNURLError(')

    async def test_the_window_is_closed(self):
        self.link(self.a.url('/page'))
        self.a.routes['/page'] = (200, {}, b'<html>')
        await self.tap()
        self.assertEqual([('lnurl_late', 'Withdrawal from 127.0.0.1 failed: ' + NOT_UNDERSTOOD[0])], self.errors)


class TestTheName(_Withdraw):
    """(the callback, the link) -> the name of the service"""
    NAMES = (
        ('https://trusted.example@Other.example:8443/cb', 'https://voucher.example/w', 'other.example'),
        ('https://кафе.example/cb', 'https://voucher.example/w', 'xn--80akn5b.example'),
        ('https://[2001:db8::1]/cb', 'https://voucher.example/w', '2001:db8::1'),
        (f'https://{WORDS}/cb', 'https://voucher.example/w', 'voucher.example'),
        ('https://[fe80::1%' + WORDS + ']/cb', 'https://voucher.example/w', 'voucher.example'),
        (f'https://{WORDS}/cb', f'https://{WORDS}/w', 'Unknown'),
        (f'https://{WORDS}/cb', None, 'Unknown'),
    )

    async def test_the_withdrawal(self):
        """the window's name, the late error and the expiry"""
        for callback, link, name in self.NAMES:
            with self.subTest(callback=callback, link=link):
                self.errors.clear(), self.msgs.clear()
                self.link(callback, link)
                self.assertEqual(name, self.details.lnurlData['service_host'])
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=mock.AsyncMock(side_effect=aiohttp.ClientError('x'))):
                    await self.tap()
                self.assertEqual([('lnurl_late', f'Withdrawal from {name} failed: ' + (
                    f'Could not connect: {name}' if WORDS not in callback
                    else f'{name} gave an answer the wallet does not understand.'))], self.errors)
                hold = asyncio.Event()

                async def silent(*args, **kwargs):
                    await hold.wait()
                    return b'{"status": "OK"}'
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=silent):
                    self.details.lnurlRequestWithdrawal(150_000)
                    key = self.details._wallet.wallet.created[-1]
                    self.clock[0] += 121
                    self.record._check(key)
                    hold.set()
                    await asyncio.sleep(0.05)
                pump()
                self.assertEqual([f'The withdrawal of 150 000 sat from {name} has not arrived, and its invoice has expired.'],
                                 self.msgs)

    async def test_a_payment(self):
        """the page of an LNURL payment and the invoice parser, after a real first request"""
        for callback, link, name in self.NAMES:
            if link != 'https://voucher.example/w':
                continue   # (a link without a host name is refused at the first request: test_lnurl_refusals.py)
            with self.subTest(callback=callback):
                answer = {'tag': 'payRequest', 'callback': callback, 'minSendable': 1000, 'maxSendable': 1000000,
                          'metadata': '[["text/plain","coffee"]]'}
                pi = PaymentIdentifier(None, lnurl_of(link))
                with mock.patch.object(Network, 'async_send_http_on_proxy', new=mock.AsyncMock(return_value=json.dumps(answer))):
                    await pi._do_resolve()
                self.assertEqual(PaymentIdentifierType.LNURLP, pi.type)
                page, parser = QELnurlPay(), QEInvoiceParser()
                for o in (page, parser):
                    self.addCleanup(delete_qobject, o)
                self.addCleanup(parser.unregister_callbacks)
                page.pi = pi
                parser._pi = pi
                parser.on_lnurl_pay(pi.lnurl_data)
                self.assertEqual((name, name), (page.provider, parser.lnurlData['service_host']))


class TestTheDesktop(_Withdraw):

    def ask(self, callback, link, error):
        """the dialog is accepted and the request ends with `error`: (what the row «Provider» shows, the message)"""
        from electrum.gui.qt import send_tab
        labels, shown = [], []

        def run(coro, text):
            coro.close()
            raise error
        tab = mock.MagicMock()
        tab.wallet.lnworker.num_sats_can_receive.return_value = 1_000_000
        tab.wallet.lnworker.get_bolt11_invoice.return_value = (None, 'lnbcrt1standin')
        tab.format_amount_and_units = str
        tab.window.run_coroutine_dialog = run
        tab.show_error = shown.append
        widgets = {w: mock.MagicMock() for w in ('WindowModalDialog', 'QVBoxLayout', 'QGridLayout', 'QLabel', 'OkButton',
                                                 'CancelButton', 'Buttons', 'EnterButton', 'char_width_in_lineedit')}
        edit = mock.MagicMock()
        edit.return_value.get_amount.return_value = 2000
        with mock.patch.multiple(send_tab, WWLabel=lambda text: labels.append(text), BTCAmountEdit=edit, **widgets):
            send_tab.SendTab.request_lnurl_withdraw_dialog(tab, withdraw_data(callback), link)
        return labels[0], shown

    async def test_the_dialog(self):
        refused = LNURLError('Client error: x')
        refused.__cause__ = proxy_refusal()
        silent = LNURLError('LNURL server did not reply in time.')
        silent.__cause__ = asyncio.TimeoutError()
        self.assertEqual(('pay.example', ['Failed to request withdrawal:\n' + PROXY[0]]),
                         self.ask('https://pay.example:8443/cb', 'https://voucher.example/w', refused))
        self.assertEqual(('voucher.example', ['Failed to request withdrawal:\nvoucher.example gave an answer the wallet does not '
                                              'understand.']),
                         self.ask(f'https://{WORDS}/cb', 'https://voucher.example/w', silent))
        self.assertEqual(('pay.example', ['Failed to request withdrawal:\npay.example did not answer. Try again later.']),
                         self.ask('https://pay.example/cb', None, silent))

    async def test_the_link_reaches_the_dialog(self):
        """the send tab, once the link is resolved: the dialog has the link itself, by which the service is named here"""
        from electrum.gui.qt import send_tab
        asked = []
        tab = mock.MagicMock()
        pi = SimpleNamespace(type=PaymentIdentifierType.LNURLW, state=PaymentIdentifierState.LNURLW_FINALIZE, error=None,
                             lnurl='https://voucher.example/w', lnurl_data=withdraw_data(f'https://{WORDS}/cb'))
        tab.payto_e.payment_identifier = pi
        tab.request_lnurl_withdraw_dialog = lambda *args: asked.append(args)
        send_tab.SendTab.on_resolve_done(tab, pi)
        self.assertEqual([(pi.lnurl_data, 'https://voucher.example/w')], asked)
