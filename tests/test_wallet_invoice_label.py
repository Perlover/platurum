"""Platurum, track label-saved (BR-673; plan v2 + edits RE1-RE6 of its re-check): the label typed on the amount screen of
an on-chain invoice is kept with the invoice by «Save» (wallet.save_invoice(..., label=)) in the wallet file's own dict
`platurum_invoice_labels`, read back by get_saved_invoice_label, and gone with the invoice on every path that deletes it.

- W1 the typed-amount path: an invoice without an amount, the amount set as the parser sets it (set_amount_msat — the id
  moves), then saved with the label: kept under the id read AFTER the save only; also for Max; the label read back after
  the wallet file is closed and opened again (acceptance 2).
- W2 an empty or blank label keeps nothing, and removes a label kept before under the same id.
- W3 delete_invoice, with the default flag and with write_to_disk=False followed by the caller's own save_db (the desktop's
  bulk delete): the label of the deleted invoice gone in memory right after the call and in the file read right after
  the write; the other invoice's label and the wallet's labels dict (a label of an address and one of a transaction)
  untouched.
- W4 clear_invoices: nothing kept, in memory and in the file; the file's kept ids are a part of its invoices; the labels
  dict untouched.
- W5 the commands delete_invoice and clear_invoices.
- W6 a label whose invoice is gone from the file (deleted by an older build) is dropped when the wallet is loaded; the
  label of an invoice still there stays; the load says how many it dropped, not what.
- W7 save_invoice without `label` (every other caller) leaves a kept label as it is.
- W8 a Lightning invoice keeps nothing.
- W9 the label never reaches the labels dict, the labels export, the invoices export, the set_label hook or a log line.
- W10 compatibility: a file carrying the dict loads and dumps it byte for byte; a saved invoice's stored entry has exactly
  the fields an invoice had before this track (an older build builds Invoice(**entry)).
The file is read through WalletDB alone (never Wallet(...), whose load drops orphans and would hide one: RE1).
Expected values: literals written here by hand.
"""
import json
import logging
import os
import tempfile
from unittest import mock

from electrum.commands import Commands
from electrum.invoices import Invoice
from electrum.simple_config import SimpleConfig
from electrum.storage import WalletStorage
from electrum.transaction import PartialTxOutput
from electrum.wallet import restore_wallet_from_text, Wallet
from electrum.wallet_db import WalletDB, FINAL_SEED_VERSION

from . import ElectrumTestCase
from .explain_next_helpers import outside_address
from .test_lnurl_success import ln_invoice

SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
STORE = 'platurum_invoice_labels'
INVOICE_FIELDS = {'amount_msat', 'message', 'time', 'exp', 'outputs', 'height', 'bip70', 'lightning_invoice'}
CANARY = 'CANARY-saved-label-5e2d'
TXID = 'c0ffee' + '00' * 29    # a transaction's id (hex, 64 characters), the key of its label in the labels dict


class _Base(ElectrumTestCase):
    TESTNET = True

    def make_wallet(self):
        path = os.path.join(tempfile.mkdtemp(dir=self.unittest_base_path), 'w')
        config = SimpleConfig({'electrum_path': os.path.dirname(path)})
        wallet = restore_wallet_from_text(SEED, path=path, config=config, gap_limit=2)['wallet']
        wallet.save_db()
        return wallet, path, config

    def onchain(self, wallet, *, sat=None, message='Order', time=None):
        """an on-chain invoice to the outside address; `sat` None: without an amount (a URI with none)"""
        inv = Invoice(amount_msat=0 if sat is None else sat * 1000, message=message,
                      time=time if time is not None else 1765000000, exp=0,
                      outputs=[PartialTxOutput.from_address_and_value(outside_address(), sat or 0)],
                      height=0, lightning_invoice=None)
        return inv

    @staticmethod
    def file_store(path) -> dict:
        """the dict as the file holds it, read by WalletDB alone (RE1: no prune)"""
        storage = WalletStorage(path)
        db = WalletDB(storage.read(), storage=storage, upgrade=True)
        return dict(db.get_dict(STORE))

    @staticmethod
    def file_invoices(path) -> set:
        storage = WalletStorage(path)
        db = WalletDB(storage.read(), storage=storage, upgrade=True)
        return set(db.get_dict('invoices'))

    @staticmethod
    def mem_store(wallet) -> dict:
        return dict(wallet._invoice_labels)

    @staticmethod
    def reopen(path, config):
        storage = WalletStorage(path)
        return Wallet(WalletDB(storage.read(), storage=storage, upgrade=True), config=config)


class TestSaveKeepsTheLabel(_Base):

    async def test_w1_typed_amount_the_id_moves_the_label_follows(self):
        for amount in (50_000 * 1000, '!'):
            with self.subTest(amount=amount):
                wallet, path, config = self.make_wallet()
                inv = self.onchain(wallet)
                before = inv.get_id()
                inv.set_amount_msat(amount)            # as QEInvoiceParser._save_invoice does before save_invoice
                wallet.save_invoice(inv, label='coffee')
                after = inv.get_id()
                self.assertNotEqual(before, after)
                self.assertEqual(({after: 'coffee'}, {after: 'coffee'}), (self.mem_store(wallet), self.file_store(path)))
                self.assertEqual('', wallet.get_saved_invoice_label(before))
                await wallet.stop()
                again = self.reopen(path, config)       # acceptance 2: the app stopped between Save and opening
                self.assertEqual('coffee', again.get_saved_invoice_label(after))

    async def test_w1_stripped(self):
        wallet, path, config = self.make_wallet()
        inv = self.onchain(wallet, sat=50_000)
        wallet.save_invoice(inv, label='  coffee \n')
        self.assertEqual({inv.get_id(): 'coffee'}, self.mem_store(wallet))

    async def test_w2_empty_or_blank_keeps_nothing_and_removes(self):
        for empty in ('', '   '):
            with self.subTest(empty=empty):
                wallet, path, config = self.make_wallet()
                inv = self.onchain(wallet, sat=50_000)
                wallet.save_invoice(inv, label=empty)
                self.assertEqual(({}, {}), (self.mem_store(wallet), self.file_store(path)))
                wallet.save_invoice(inv, label='coffee')
                wallet.save_invoice(inv, label=empty)  # the same id saved again with nothing in the field
                self.assertEqual(({}, {}), (self.mem_store(wallet), self.file_store(path)))
                self.assertEqual('', wallet.get_saved_invoice_label(inv.get_id()))

    async def test_w7_no_label_argument_leaves_the_kept_label(self):
        wallet, path, config = self.make_wallet()
        inv = self.onchain(wallet, sat=50_000)
        wallet.save_invoice(inv, label='coffee')
        wallet.save_invoice(inv)                       # commands, import_invoices, the Qt send tab, nwc, ...
        self.assertEqual(({inv.get_id(): 'coffee'}, {inv.get_id(): 'coffee'}),
                         (self.mem_store(wallet), self.file_store(path)))

    async def test_w8_lightning_keeps_nothing(self):
        wallet, path, config = self.make_wallet()
        inv = Invoice.from_bech32(ln_invoice())
        wallet.save_invoice(inv, label='coffee')
        self.assertEqual(({}, {}, ''), (self.mem_store(wallet), self.file_store(path),
                                        wallet.get_saved_invoice_label(inv.get_id())))


class TestDeletionLeavesNoLabel(_Base):

    def two(self, wallet):
        a = self.onchain(wallet, sat=50_000, time=1765000000)
        b = self.onchain(wallet, sat=60_000, time=1765000001)
        wallet.save_invoice(a, label='coffee')
        wallet.save_invoice(b, label='tea')
        wallet.set_label(outside_address(), 'the shop')   # a label of an address, as History and Addresses keep them
        wallet.set_label(TXID, 'paid at the shop')        # and of a transaction (fix round 1, review A F2 / B F2)
        return a.get_id(), b.get_id()

    async def test_w3_delete_invoice_default_flag(self):
        wallet, path, config = self.make_wallet()
        ka, kb = self.two(wallet)
        labels = dict(wallet._labels)
        wallet.delete_invoice(ka)
        self.assertEqual({kb: 'tea'}, self.mem_store(wallet))           # (a) right after the call
        self.assertEqual({kb: 'tea'}, self.file_store(path))            # (b) the file, right after its write
        self.assertEqual({outside_address(): 'the shop', TXID: 'paid at the shop'}, dict(wallet._labels))
        self.assertEqual(labels, dict(wallet._labels))

    async def test_w3_delete_invoice_without_write_then_the_callers_write(self):
        wallet, path, config = self.make_wallet()
        ka, kb = self.two(wallet)
        labels = dict(wallet._labels)
        wallet.delete_invoice(ka, write_to_disk=False)                  # gui/qt/invoice_list.py delete_invoices
        self.assertEqual({kb: 'tea'}, self.mem_store(wallet))           # (a)
        wallet.save_db()                                                # the caller's own write
        self.assertEqual({kb: 'tea'}, self.file_store(path))            # (b)
        self.assertEqual({outside_address(): 'the shop', TXID: 'paid at the shop'}, dict(wallet._labels))
        self.assertEqual(labels, dict(wallet._labels))

    async def test_w4_clear_invoices(self):
        wallet, path, config = self.make_wallet()
        self.two(wallet)
        wallet.clear_invoices()
        self.assertEqual({}, self.mem_store(wallet))                    # (a)
        self.assertEqual({}, self.file_store(path))                     # (b)
        self.assertTrue(set(self.file_store(path)) <= self.file_invoices(path))
        self.assertEqual({outside_address(): 'the shop', TXID: 'paid at the shop'}, dict(wallet._labels))

    async def test_w5_commands(self):
        wallet, path, config = self.make_wallet()
        ka, kb = self.two(wallet)
        cmds = Commands(config=config)
        await cmds.delete_invoice(ka, wallet=wallet)
        self.assertEqual(({kb: 'tea'}, {kb: 'tea'}), (self.mem_store(wallet), self.file_store(path)))
        await cmds.clear_invoices(wallet=wallet)
        self.assertEqual(({}, {}), (self.mem_store(wallet), self.file_store(path)))

    async def test_w6_an_orphan_from_an_older_build_is_dropped_at_load(self):
        wallet, path, config = self.make_wallet()
        ka, kb = self.two(wallet)
        await wallet.stop()
        # an older build deletes invoice a: it removes the invoice and knows nothing of the kept labels
        storage = WalletStorage(path)
        db = WalletDB(storage.read(), storage=storage, upgrade=True)
        db.get_dict('invoices').pop(ka)
        db.write()
        self.assertEqual({ka: 'coffee', kb: 'tea'}, self.file_store(path))
        with self.assertLogs('electrum', level='INFO') as logs:
            again = self.reopen(path, config)
        self.assertEqual({kb: 'tea'}, self.mem_store(again))
        self.assertEqual('', again.get_saved_invoice_label(ka))
        self.assertIn('invoice labels: dropped 1 of invoices that are gone', '\n'.join(logs.output))


class TestNoDisclosure(_Base):

    async def test_w9_the_label_goes_nowhere_else(self):
        wallet, path, config = self.make_wallet()
        hooks = []
        with self.assertLogs('electrum', level='DEBUG') as logs, \
                mock.patch('electrum.wallet.run_hook', side_effect=lambda *a, **k: hooks.append(a)):
            inv = self.onchain(wallet, sat=50_000)
            wallet.save_invoice(inv, label=CANARY)
            other = self.onchain(wallet, sat=60_000, time=1765000001)
            wallet.save_invoice(other, label=CANARY + '-2')
            export_dir = tempfile.mkdtemp(dir=self.unittest_base_path)
            wallet.export_labels(os.path.join(export_dir, 'labels.json'))
            wallet.export_invoices(os.path.join(export_dir, 'invoices.json'))
            wallet.delete_invoice(inv.get_id())
            await wallet.stop()
            storage = WalletStorage(path)
            db = WalletDB(storage.read(), storage=storage, upgrade=True)
            db.get_dict('invoices').pop(other.get_id())
            db.write()
            self.reopen(path, config)                  # the prune's line: the capture is live (RE6)
        text = '\n'.join(logs.output)
        self.assertIn('invoice labels: dropped 1 of invoices that are gone', text)
        self.assertNotIn(CANARY, text)
        for name in ('labels.json', 'invoices.json'):
            with open(os.path.join(export_dir, name), encoding='utf-8') as f:
                self.assertNotIn(CANARY, f.read(), name)
        self.assertNotIn(CANARY, json.dumps(wallet.get_all_labels()))
        self.assertNotIn(CANARY, repr(hooks))


class TestCompatibility(ElectrumTestCase):
    TESTNET = True

    def test_w10a_the_dict_is_kept_through_load_and_dump(self):
        data = {'seed_version': FINAL_SEED_VERSION, STORE: {'0123456789': 'coffee', 'abcdefabcd': 'tea'}}
        db = WalletDB(json.dumps(data), storage=None, upgrade=True)
        self.assertEqual({'0123456789': 'coffee', 'abcdefabcd': 'tea'}, json.loads(db.dump())[STORE])

    async def test_w10b_the_invoice_entry_gains_no_field(self):
        path = os.path.join(tempfile.mkdtemp(dir=self.unittest_base_path), 'w')
        config = SimpleConfig({'electrum_path': os.path.dirname(path)})
        wallet = restore_wallet_from_text(SEED, path=path, config=config, gap_limit=2)['wallet']
        inv = _Base.onchain(None, wallet, sat=50_000)
        wallet.save_invoice(inv, label='coffee')
        entry = json.loads(wallet.db.dump())['invoices'][inv.get_id()]
        self.assertEqual(INVOICE_FIELDS, set(entry))
        Invoice(**entry)                               # what an older build does with it at load
