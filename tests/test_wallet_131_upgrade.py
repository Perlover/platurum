"""Platurum, track upstream-490 (BR-639; brief acceptance 3, plan v1 C1): a wallet file WRITTEN BY PLATURUM 1.3.1 (seed
version 74) opens on this tree, is upgraded to 75, and keeps Platurum's own data.

The fixture tests/fixtures_wallet_131/wallet_1_3_1_seed74.json was written by 1.3.1's own code: the generator
(upstream-490 report, «C1») ran on the tree of tag v1.3.1 through the project's test queue (a commit-tree object of
v1.3.1 + the generator, its sha in the report), with the test seed '9dk' / passphrase 'alice' of the suite. It holds an
imported channel backup and its meta, a place of the channel backup, an LNURL-pay record, liquidity hints, five
invoices and a request; `keys` names them. Two entries 1.4.0 can write and 1.3.1 cannot are added here by hand: a
BOLT12 invoice (the CLN vector of tests/test_bolt12.py) and a payment info of a BOLT12 payment (the int tuple
PaymentInfo is, as tests/test_bolt12_pay.py test_d1 describes it).

Expected values, by hand: seed 75; kept — the sane on-chain invoice, the one with exp = 2**35 - 1, the Lightning
invoice, the BOLT12 invoice, the request; deleted — exp = 2**35 and time = -1; every Platurum key byte for byte as
written (JSON compared before and after); and the file opens as a wallet: its imported channel backup is a channel
backup of the wallet's Lightning worker.
"""
import json
import os

from electrum.simple_config import SimpleConfig
from electrum.wallet import Wallet
from electrum.wallet_db import WalletDB

from . import ElectrumTestCase
from .test_storage_upgrade_75 import LNI

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures_wallet_131', 'wallet_1_3_1_seed74.json')
PLATURUM_KEYS = ('platurum_channel_backup', 'platurum_lnurl_pay_records', 'imported_channel_backups',
                 'imported_channel_backup_meta', 'imported_channel_states', 'imported_channel_floor',
                 'lightning_liquidity_hints', 'lightning_payments', 'channels', 'onchain_channel_backups')
BOLT12_PAYMENT = ('bb' * 32 + ':0', [30_000_000, 1, 144, 7200, 1797000000, 16640])


class TestAWalletOf131(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        with open(FIXTURE, encoding='utf-8') as f:
            fx = json.load(f)
        self.keys = fx['keys']
        self.data = fx['db']
        self.data['invoices']['lni_by_hand'] = {
            'amount_msat': None, 'message': 'bolt12', 'time': 1765000000, 'exp': 0, 'outputs': None, 'height': 0,
            'bip70': None, 'lightning_invoice': LNI}
        self.data['lightning_payments'][BOLT12_PAYMENT[0]] = BOLT12_PAYMENT[1]

    def upgrade(self) -> WalletDB:
        return WalletDB(json.dumps(self.data), storage=None, upgrade=True)

    def test_c1_the_fixture_is_seed_74(self):
        self.assertEqual(74, self.data['seed_version'])

    def test_c1_upgraded_to_75_with_the_insane_invoices_gone(self):
        db = self.upgrade()
        k = self.keys
        self.assertEqual((75, sorted([k['sane_onchain'], k['exp_2_35_minus_1'], k['sane_ln'], 'lni_by_hand']),
                          [k['sane_request']]),
                         (db.get('seed_version'), sorted(db.get_dict('invoices')), list(db.get_dict('payment_requests'))))

    def test_c1_platurum_keys_byte_for_byte(self):
        before = {key: json.dumps(self.data.get(key), sort_keys=True) for key in PLATURUM_KEYS}
        db = self.upgrade()
        after = json.loads(db.dump())
        self.assertEqual(before, {key: json.dumps(after.get(key), sort_keys=True) for key in PLATURUM_KEYS})
        self.assertIn(BOLT12_PAYMENT[0], after['lightning_payments'])

    async def test_c1_the_file_opens_as_a_wallet(self):
        db = self.upgrade()
        config = SimpleConfig({'electrum_path': self.electrum_path})
        wallet = Wallet(db, config=config)
        imported = sorted(self.data['imported_channel_backups'])
        self.assertEqual((1, imported), (len(imported), sorted(cid.hex() for cid in wallet.lnworker.channel_backups)))
        self.assertEqual(4, len(wallet.get_invoices()))
