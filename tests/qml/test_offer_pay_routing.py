"""Platurum, track bolt12-offer (BR-616, plan v2 Р2, Р3 + checks N6, E8; acceptance 1 and 3): an offer typed, pasted,
scanned or carried by a link reaches exactly ONE window — its page, or a refusal with its sentence — and nothing that
cannot be paid sends a single onion message.

The app's resolver of the «Send» field (QEPIResolver, the one entry of the scanner, the field, Paste and the links from
outside), REAL, over a real mock Lightning wallet (testnet), handing its payment identifier to the REAL QEInvoiceParser
as components_m3/PaymentFlow.qml does (onInvoiceResolved -> fromResolvedPaymentIdentifier); the offer page is what
PaymentFlow opens on invoiceParser.offerResolved. The wallet's channels are stand-ins with is_open() (an open and a
closed one); «Can send» (QEWallet.lightning_can_send_msat) is given in msat where a case needs it. Onion messages are counted at
their one sender (onion_message.send_onion_message_to) and at the one payment entry (LNWallet.pay_bolt12_offer): 0 in
every case. Expected values: literals by hand — the sentences of plan v2 Р2 and of the app (Unknown invoice), the URIs'
amounts.
"""
import asyncio
import contextlib
from unittest import mock

from electrum import onion_message, constants
from electrum.bolt12 import BOLT12Offer
from electrum_ecc import ECPrivkey
from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser
from electrum.gui.qml.qepiresolver import QEPIResolver
from electrum.gui.qml.qewallet import QEWallet
from electrum.lnworker import LNWallet
from electrum.wallet import Abstract_Wallet

from ..privacy_send_helpers import run_what_was_started
from .qt_util import delete_qobject
from .test_qml_privacy_send import _Labels, _android

ADDR = 'tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx'   # BIP-173's testnet P2WPKH vector
ONCHAIN = int(QEInvoice.Type.OnchainInvoice)
T_NO_LIGHTNING = 'This is a Lightning offer, but Lightning is not enabled in this wallet.'
T_NO_CHANNEL = 'This is a Lightning offer, but this wallet has no open Lightning channel.'
T_EXPIRED = 'This offer has expired.'
T_CURRENCY = 'The app cannot pay this offer: its price is set in a currency, not as an amount of bitcoin.'
T_NETWORK = 'This offer is for another Bitcoin network than this wallet.'
T_DAMAGED = 'This offer is damaged and cannot be read.'
MAINNET_GENESIS_REV = bytes.fromhex('6fe28c0ab6f1b372c1a6a246ae63f74f931e8365e15a089c68d6190000000000')


def offer(chains=None, **fields) -> str:
    o = BOLT12Offer(offer_issuer_id=ECPrivkey(bytes([5]) * 32).get_public_key_bytes(),
                    offer_chains=[constants.net.rev_genesis_bytes()], **fields)
    if chains is not None:
        object.__setattr__(o, 'offer_chains', chains)
    return o.encode(as_bech32=True)


class _Chan:
    def __init__(self, open_):
        self._open = open_

    def is_open(self):
        return self._open


class TestOfferRouting(_Labels):

    async def route(self, text, *, channels=('open',), can_send_msat=None, lightning=True, open_channel=None):
        """`open_channel` (True/False): the parser's answer «an open channel?» given and no channel in the wallet — the
        cases that go on to an on-chain invoice, whose making reads the channels' figures (a stand-in channel has none)"""
        qw = QEWallet(self.wallet())
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        resolver, parser = QEPIResolver(), QEInvoiceParser()
        for o in (resolver, parser):
            self.addCleanup(delete_qobject, o)
            o.wallet = qw
        windows = []
        resolver.invoiceResolved.connect(parser.fromResolvedPaymentIdentifier)
        resolver.resolveError.connect(lambda code, message: windows.append(('error', code, message)))
        parser.validationError.connect(lambda code, message: windows.append(('invalid', code, message)))
        parser.validationWarning.connect(lambda code, message: windows.append(('warning', code)))
        parser.validationSuccess.connect(
            lambda: windows.append(('invoice', parser.invoiceType, parser._effectiveInvoice.get_amount_sat())))
        parser.offerResolved.connect(lambda pi: windows.append(('offer', pi.bolt12_offer.offer_amount)))
        chans = {} if open_channel is not None else {i: _Chan(kind == 'open') for i, kind in enumerate(channels)}
        sends, pays = [], []

        async def no_pay(*args, **kwargs):
            pays.append(args)
        patches = [
            _android(True),
            mock.patch.object(LNWallet, 'channels', new=property(lambda self: chans)),
            mock.patch.object(onion_message, 'send_onion_message_to', side_effect=lambda *a, **k: sends.append(a)),
            mock.patch.object(LNWallet, 'pay_bolt12_offer', new=no_pay),
            mock.patch.object(Abstract_Wallet, 'has_lightning', new=lambda self: lightning),
        ]
        if open_channel is not None:
            patches.append(mock.patch.object(QEInvoiceParser, '_has_open_channel', new=lambda self: open_channel))
        if can_send_msat is not None:
            patches.append(mock.patch.object(QEWallet, 'lightning_can_send_msat', new=lambda self: can_send_msat))
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            resolver.recipient = text
            for _ in range(50):
                await asyncio.sleep(0)
            await run_what_was_started()
        self.assertEqual(([], []), (sends, pays), text)   # acceptance 3: no message, no payment, in any case
        return windows

    async def check(self, text, windows, **kwargs):
        with self.subTest(text=text, **{k: str(v) for k, v in kwargs.items()}):
            self.assertEqual(windows, await self.route(text, **kwargs))

    async def test_an_offer_opens_its_page(self):
        o = offer(offer_amount=12_000, offer_description='coffee')
        for text in (o, f'lightning:{o}', o.upper(), f'LIGHTNING:{o.upper()}', f'bitcoin:?lno={o}'):
            await self.check(text, [('offer', 12_000)])
        await self.check(offer(offer_description='tips'), [('offer', None)])

    async def test_the_wallet_cannot_pay(self):
        o = offer(offer_amount=12_000, offer_description='coffee')
        await self.check(o, [('invalid', 'no_lightning', T_NO_LIGHTNING)], lightning=False)
        await self.check(o, [('invalid', 'no_channels', T_NO_CHANNEL)], channels=())
        await self.check(o, [('invalid', 'no_channels', T_NO_CHANNEL)], channels=('closed',))   # N6

    async def test_the_offer_cannot_be_paid(self):
        cases = [
            (offer(offer_amount=12_000, offer_description='old', offer_absolute_expiry=1_000_000_000), T_EXPIRED),
            (offer(offer_amount=500, offer_description='usd', offer_currency='USD'), T_CURRENCY),
            (offer(offer_amount=500, offer_description='btc', offer_currency='BTC'), T_CURRENCY),
            (offer(offer_description='mainnet', chains=[MAINNET_GENESIS_REV]), T_NETWORK),
            (offer(offer_description='cut')[:-7], T_DAMAGED),
        ]
        for text, sentence in cases:
            await self.check(text, [('invalid', 'offer', sentence)])
            await self.check(f'bitcoin:?lno={text}', [('invalid', 'offer', sentence)])

    async def test_other_prefixes_are_unknown(self):
        o = offer(offer_amount=12_000, offer_description='coffee')
        for text in ('lni1' + o[4:], 'lnr1' + o[4:]):
            await self.check(text, [('invalid', 'unknown', 'Unknown invoice')])

    async def test_bip21_with_an_address(self):
        fixed = offer(offer_amount=50_000, offer_description='coffee')
        free = offer(offer_description='tips')
        uri = f'bitcoin:{ADDR}?amount=0.0000005&lno={fixed}'   # 50 sat, the offer's 50 000 msat
        await self.check(uri, [('offer', 50_000)], can_send_msat=50_000, open_channel=True)
        # E8: «Can send» below the amount: on-chain, the URI's 50 sat (the offer's page could not pay it)
        await self.check(uri, [('invoice', ONCHAIN, 50)], can_send_msat=10_000, open_channel=True)
        # without Lightning or an open channel: on-chain, as `lightning=` today
        await self.check(uri, [('invoice', ONCHAIN, 50)], can_send_msat=50_000, lightning=False, open_channel=True)
        await self.check(uri, [('invoice', ONCHAIN, 50)], can_send_msat=50_000, open_channel=False)
        # an offer without an amount: the URI's amount is the known one; none at all: the offer
        await self.check(f'bitcoin:{ADDR}?amount=0.0000005&lno={free}', [('invoice', ONCHAIN, 50)], can_send_msat=10_000,
                         open_channel=True)
        await self.check(f'bitcoin:{ADDR}?amount=0.0000005&lno={free}', [('offer', None)], can_send_msat=50_000,
                         open_channel=True)
        await self.check(f'bitcoin:{ADDR}?lno={free}', [('offer', None)], can_send_msat=0, open_channel=True)
        # the URI's amount differs from the offer's: refused as `lightning=` is (Unknown invoice)
        await self.check(f'bitcoin:{ADDR}?amount=0.001&lno={fixed}', [('invalid', 'unknown', 'Unknown invoice')],
                         open_channel=True)
        # an offer the wallet cannot pay, with an address: on-chain
        old = offer(offer_amount=50_000, offer_description='old', offer_absolute_expiry=1_000_000_000)
        await self.check(f'bitcoin:{ADDR}?amount=0.0000005&lno={old}', [('invoice', ONCHAIN, 50)],
                         open_channel=True)
