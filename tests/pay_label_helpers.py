"""Platurum, track pay-label (BR-696): the harness of tests/test_pay_label.py and tests/qml/test_pay_label_page.py.

Real payments of a wallet kept in a FILE: the peers and channels of tests/test_bolt12_pay.py (`alice -- ip`, the answers of
`ip` scripted per htlc; BOLT12 and BOLT11 alike), with alice's wallet restored over a path and her channel put into its
db by the product's add_new_channel — so the file, as the product left it, opened again gives a wallet with the channel
and its payments (N2 of the plan's second check). Test helpers only.
"""
import asyncio
import contextlib
import logging
import os
import time
from decimal import Decimal
from unittest import mock

from electrum import constants
from electrum.bitcoin import COIN
from electrum.bolt11 import BOLT11Addr, encode_bolt11_invoice
from electrum.bolt12 import BOLT12Offer
from electrum.crypto import sha256
from electrum.invoices import Invoice
from electrum.logging import file_formatter
from electrum.lnutil import LnFeatures
from electrum.offer_pay import OfferPayment
from electrum.storage import WalletStorage
from electrum.wallet_db import WalletDB

from electrum_ecc import ECPrivkey

from . import lnhelpers
from . import restore_wallet_from_text__for_unittest
from . import test_bolt12_pay as _b12
from .channel_backup_helpers import AnyKeystoreFactory, ELECTRUM_WORDS, _config, _finish

NOTES = 'platurum_payment_notes'
MSAT = 1_000_000


class PayCase(_b12.TestBolt12Payment):
    """alice's payments over her channel with ip; `self.path`: alice's wallet file"""

    def _setup(self, graph_definition=None):
        super()._setup(graph_definition or _b12.DIRECT)
        self.wallet = self.alice.wallet

    def prepare_chans_and_peers_in_graph(self, graph_definition):
        self.path = os.path.join(self.unittest_base_path, 'alice-file')
        self.wallet_config = _config(self, self.TEST_ANCHOR_CHANNELS)
        alice = _finish(self, restore_wallet_from_text__for_unittest(
            ELECTRUM_WORDS, path=self.path, passphrase='alice', password=None, config=self.wallet_config,
            wallet_factory=AnyKeystoreFactory, encrypt_file=False)['wallet'], self.wallet_config, None)
        ip = self.create_mock_lnwallet(name='ip')
        channels = {('alice', 'ip'): [], ('ip', 'alice'): []}
        for definition in graph_definition['alice']['channels']['ip']:
            temp, theirs = lnhelpers.create_test_channels(
                alice_lnwallet=alice, bob_lnwallet=ip, local_msat=definition['local_balance_msat'],
                remote_msat=definition['remote_balance_msat'])
            ours = alice.add_new_channel(temp)
            ours.name = 'alice->ip'  # (as create_test_channels names it; the peers' transports are named by it)
            channels[('alice', 'ip')].append(ours)
            channels[('ip', 'alice')].append(theirs)
        return lnhelpers.prepare_chans_and_peers_in_graph(
            self, graph_definition, workers={'alice': alice, 'ip': ip}, channels=channels)

    # -- the wallet file --

    def db_of_file(self) -> WalletDB:
        """the file as it is now, read apart from the live wallet; never written"""
        return WalletDB(WalletStorage(self.path).read(), storage=None, upgrade=True)

    def in_file(self, key: str) -> tuple:
        """(is there a note of the payment, its label or None) in the wallet file"""
        db = self.db_of_file()
        return key in db.get_dict(NOTES), db.get_dict('labels').get(key)

    def in_memory(self, key: str, wallet=None) -> tuple:
        wallet = wallet or self.wallet
        return key in wallet._payment_notes, wallet._labels.get(key)

    def reopen(self, *, change=None, writable=False):
        """the wallet of a new process over the file as it is now (nothing is written for it first), with alice's one
        channel; `change(db)`: a state put into the db before the wallet is made (an injected one)"""
        storage = WalletStorage(self.path)
        db = WalletDB(storage.read(), storage=storage if writable else None, upgrade=True)
        if change is not None:
            change(db)
            if not writable:
                db = WalletDB(db.dump(), storage=None, upgrade=True)
        wallet = _finish(self, AnyKeystoreFactory(db, config=self.wallet_config), self.wallet_config, None).wallet
        self.assertEqual(1, len(wallet.lnworker.channels))
        return wallet

    # -- invoices of ip --

    def b12(self, description=None, *, hops: int = 2) -> tuple:
        """what alice's request gives: (invoice, tlv); its payment hash: hash_of"""
        def offer(**kw):
            return BOLT12Offer(**dict(kw, offer_description=description))
        with mock.patch.object(_b12, 'BOLT12Offer', new=offer):
            return self.invoice([_b12.blinded_path(self.ip, _b12.payinfo(), hops=hops)], amount_msat=MSAT)

    @staticmethod
    def hash_of(item) -> str:
        return item[0].invoice_payment_hash.hex()

    def b11(self, description: str = None, *, metadata: bytes = None) -> str:
        """`description`: in the invoice ('' or None: an empty one); `metadata`: only its hash is (LUD-06)"""
        preimage = os.urandom(32)
        self.preimages[sha256(preimage)] = preimage
        said = ('h', sha256(metadata)) if metadata is not None else ('d', description or '')
        addr = BOLT11Addr(
            paymenthash=sha256(preimage), amount=Decimal(MSAT) / (COIN * 1000),
            tags=[said, ('c', 144), ('x', 3600), ('9', LnFeatures.VAR_ONION_REQ | LnFeatures.PAYMENT_SECRET_REQ)],
            date=int(time.time()), payment_secret=os.urandom(32))
        return encode_bolt11_invoice(addr, self.graph.workers['ip'].node_keypair.privkey)

    # -- payments (inside a scenario: self.play) --

    async def play(self, scenario):
        """runs `scenario()` with the peers' loops; its exception is the cell's"""
        result = await self._pay(scenario)
        if isinstance(result, Exception):
            raise result
        return result

    async def until(self, condition, what: str):
        for _ in range(400):
            if condition():
                return
            await asyncio.sleep(0.02)
        self.fail(f'not reached: {what}')

    async def settled(self, key: str):
        await self.until(lambda: bytes.fromhex(key) in self.alice.get_payments(status='settled'), f'{key} settled')

    async def resolved(self, key: str):
        await self.until(lambda: not self.alice.has_unresolved_sent_htlcs(bytes.fromhex(key)), f'{key} resolved')

    @staticmethod
    def offer(description=None, *, amount_msat=None) -> BOLT12Offer:
        return BOLT12Offer(offer_description=description, offer_chains=[constants.net.rev_genesis_bytes()],
                           offer_issuer_id=ECPrivkey(_b12.ISSUER_PRIV).get_public_key_bytes())

    def press(self, description=None, note=None) -> OfferPayment:
        """one press of «Pay» on the offer's page: the session QEOfferPay makes"""
        session = OfferPayment(self.wallet, self.offer(description), amount_msat=MSAT, quantity=None, payer_note=note)
        self.assertTrue(session.try_start())
        return session

    async def released(self, session: OfferPayment):
        await self.until(lambda: session.released, 'the session released')

    async def pay_failing(self, invoice: Invoice, **kw) -> str:
        """a payment ip refuses, its htlc resolved; the payment hash"""
        before = self.ip_script
        self.ip_script = lambda entry: ('fail', _b12.OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS)
        success, _log = await self.alice.pay_invoice(invoice, **kw)
        self.ip_script = before
        self.assertIs(False, success)
        await self.resolved(invoice.rhash)
        return invoice.rhash

    async def pay_paid(self, invoice: Invoice, **kw) -> str:
        success, _log = await self.alice.pay_invoice(invoice, **kw)
        self.assertIs(True, success)
        await self.settled(invoice.rhash)
        return invoice.rhash


for _name in [n for n in dir(PayCase) if n.startswith('test_')]:
    setattr(PayCase, _name, None)  # the harness only: its own cells run in tests/test_bolt12_pay.py


@contextlib.contextmanager
def logged():
    """every line Electrum logs meanwhile, at debug level, as the log file gets it"""
    lines = []

    class Collect(logging.Handler):
        def emit(self, record):
            lines.append(file_formatter.format(record))
    handler, root = Collect(level=logging.DEBUG), logging.getLogger()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield lines
    finally:
        root.removeHandler(handler)
        root.setLevel(level)
