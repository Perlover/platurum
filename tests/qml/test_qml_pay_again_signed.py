"""Platurum, track pay-again-2 (BR-884): WHEN the stored Lightning invoice takes what is paid for it: the transaction is made
and nothing has left yet.

Behaviour: the harness of test_qml_send_outcome (a real wallet, QEWallet and QETxFinalizer, real signing, a stand-in
network), the finalizer told the invoice as PaymentFlow.qml tells it. The order is read as state: what is stored at the first
call of the network's broadcast_transaction, or of adb.add_transaction for a wallet that only saves. TestTheFile: the
wallet's file is read from the disk; for 2FA the callback of the signing runs on a real daemon thread, the 2FA service and its
plugin are not run.
Expected values: literals.
"""
import os
import threading
from unittest import mock

from electrum.daemon import Daemon
from electrum.gui.qml import qewallet as qewallet_module
from electrum.gui.qml.qewallet import QEWallet
from electrum.invoices import Invoice, PR_BROADCAST, PR_UNPAID, PR_UNCONFIRMED
from electrum.wallet import Abstract_Wallet

from .. import restore_wallet_from_text__for_unittest
from ..explain_next_helpers import bolt11
from .qt_util import delete_qobject, receive_incoming_tx
from .test_qml_bg_notify import SEED
from .test_qml_send_outcome import LEGACY_KEY, Refused, _Net, _SendCase


class _Signed(_SendCase):

    def invoice(self, w, typed=None):
        """stored: no amount of its own, 700 typed or nothing"""
        inv = Invoice.from_bech32(bolt11(amount_msat=None, fallback=self.outside))
        if typed:
            inv.set_amount_msat(typed * 1000)
        w.save_invoice(inv)
        return inv.rhash

    def stored(self, w, key):
        return w.get_invoice(key).amount_msat

    def told(self, qw, key):
        """the payment window of 50 000 sat, told its invoice"""
        fin = self.finalizer(qw)
        fin.invoiceKey = key
        return fin

    def watch_the_network(self, w, key):
        seen = []
        real = self.net.broadcast_transaction

        async def broadcast_transaction(tx, **kw):
            seen.append(self.stored(w, key))
            await real(tx, **kw)
        self.net.broadcast_transaction = broadcast_transaction
        return seen


class TestTheOrder(_Signed):

    async def test_stored_before_the_server_is_asked(self):
        for text in (None, LEGACY_KEY):   # (p2pkh: its txid is known only when it is signed)
            for typed in (None, 700):
                with self.subTest(legacy=text is not None, typed=typed):
                    w, qw, _net = await self.funded(text)
                    key = self.invoice(w, typed)
                    fin = self.told(qw, key)
                    seen = self.watch_the_network(w, key)
                    fin.signAndSend()
                    # the question is asked: nothing is written yet
                    self.assertEqual(typed and typed * 1000, self.stored(w, key))
                    qw.authProceed()
                    await self.settle()
                    self.assertEqual(([50_000_000], 'sent'), (seen, fin.sendState))
                    self.assertEqual(PR_BROADCAST, w.get_invoice_status(w.get_invoice(key)))

    async def test_nothing_is_written_when_nothing_was_signed(self):
        for name in ('declined', 'the signing fails', 'not complete'):
            with self.subTest(name):
                w, qw, _net = await self.funded()
                key = self.invoice(w, 700)
                fin = self.told(qw, key)
                fin.signAndSend()
                if name == 'declined':
                    qw.authCancel()
                elif name == 'the signing fails':
                    with mock.patch.object(w, 'sign_transaction', side_effect=ValueError('no key')):
                        qw.authProceed()
                else:   # a co-signer's part only
                    with mock.patch.object(w, 'sign_transaction', lambda tx, *a, **kw: tx):
                        qw.authProceed()
                await self.settle()
                self.assertEqual((700_000, [], ''), (self.stored(w, key), self.net.calls, fin.sendState))
                self.assertEqual(PR_UNPAID, w.get_invoice_status(w.get_invoice(key)))

    async def test_refused_the_amount_of_the_refused_transaction_stays(self):
        w, qw, net = await self.funded()
        key = self.invoice(w)
        fin = self.told(qw, key)
        net.answers = [Refused('no')]
        fin.signAndSend()
        qw.authProceed()
        await self.settle()
        self.assertEqual((50_000_000, 'failed', PR_UNPAID),
                         (self.stored(w, key), fin.sendState, w.get_invoice_status(w.get_invoice(key))))

    async def test_a_payment_without_an_invoice_writes_nothing(self):
        """the neighbour: another payment to the same address, its window told nothing"""
        w, qw, _net = await self.funded()
        key = self.invoice(w, 700)
        fin = self.finalizer(qw)
        fin.signAndSend()
        qw.authProceed()
        await self.settle()
        self.assertEqual(('sent', 700_000), (fin.sendState, self.stored(w, key)))

    async def test_a_wallet_that_only_saves(self):
        for door in ('sign', 'saveOrShow'):   # a co-signer; watch-only
            with self.subTest(door):
                w, qw, _net = await self.funded()
                key = self.invoice(w, 700)
                fin = self.told(qw, key)
                seen, real = [], w.adb.add_transaction

                def add_transaction(tx, **kw):
                    seen.append(self.stored(w, key))
                    return real(tx, **kw)
                with mock.patch.object(w.adb, 'add_transaction', add_transaction):
                    getattr(fin, door)()
                    if door == 'sign':
                        self.assertEqual(700_000, self.stored(w, key))
                        qw.authProceed()
                    await self.settle()
                self.assertEqual(([50_000_000], []), (seen, self.net.calls))
                self.assertEqual(PR_UNCONFIRMED, w.get_invoice_status(w.get_invoice(key)))

    async def test_a_transaction_that_cannot_be_saved(self):
        """p2pkh, not signed: it has no txid, nothing is saved, so nothing is written"""
        w, qw, _net = await self.funded(LEGACY_KEY)
        key = self.invoice(w, 700)
        self.told(qw, key).saveOrShow()
        await self.settle()
        self.assertEqual(700_000, self.stored(w, key))

    async def test_a_write_that_fails_does_not_stop_the_sending(self):
        w, qw, net = await self.funded()
        key = self.invoice(w, 700)
        fin = self.told(qw, key)

        def fails(_wallet, inv, **_kw):
            raise ValueError(f'{inv.get_address()} {inv.amount_msat}')
        fin.signAndSend()
        with mock.patch.object(Abstract_Wallet, 'save_invoice', fails), self.assertLogs(level='ERROR') as logs:
            qw.authProceed()
            await self.settle()
        self.assertEqual((1, 'sent', 700_000), (len(net.calls), fin.sendState, self.stored(w, key)))
        self.assertEqual(['what is paid could not be kept with its invoice: ValueError'], [r.getMessage() for r in logs.records])


class TestTheFile(_Signed):
    """a wallet with a file; the file is read from the disk while the wallet runs (never stopped: its end writes the file too)"""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.path = os.path.join(self.electrum_path, 'br884_wallet')
        self.w = restore_wallet_from_text__for_unittest(SEED, path=self.path, config=self.config)['wallet']
        self.w.start_network(None)
        await self.synced(self.w, True)
        receive_incoming_tx(self.w, '61', [(self.w.get_receiving_addresses()[0], 1_000_000)])
        self.qw = QEWallet.getOrCreateInstanceFor(self.w)
        self.addCleanup(QEWallet._QEWallet__instances.pop, self.w, None)
        self.addCleanup(delete_qobject, self.qw)
        self.addCleanup(self.qw.unregister_callbacks)
        self.net = _Net()
        self.key = self.invoice(self.w)
        self.fin = self.told(self.qw, self.key)

    def in_the_file(self):
        inv = Daemon._load_wallet(self.path, None, config=self.config).get_invoice(self.key)
        return inv.amount_msat, [(o.address, o.value) for o in inv.outputs or []]

    async def test_written_before_the_server_is_asked(self):
        seen = []

        async def broadcast_transaction(tx, **kw):
            seen.append(self.in_the_file())
        self.net.broadcast_transaction = broadcast_transaction
        self.fin.signAndSend()
        self.assertEqual((None, []), self.in_the_file())
        self.qw.authProceed()
        await self.settle()
        self.assertEqual([(50_000_000, [(self.outside, 50_000)])], seen)

    async def test_written_from_the_daemon_thread_of_2fa(self):
        seen = self.watch_the_network(self.w, self.key)
        hooks = []
        with mock.patch.object(qewallet_module, 'run_hook',
                               lambda name, *a: (lambda tx: hooks.append(a)) if name == 'tc_sign_wrapper' else None):
            self.fin.signAndSend()
            self.qw.authProceed()
        _wallet, tx, on_complete, _on_failed = hooks[0]
        self.assertEqual((None, []), (self.stored(self.w, self.key), seen))   # the code is asked
        self.assertEqual([], self.on_a_daemon_thread(lambda: on_complete(tx)))
        self.assertEqual(50_000_000, self.stored(self.w, self.key))
        # the premise: such a thread cannot write the file itself
        self.assertEqual(['daemon thread cannot write db'], self.on_a_daemon_thread(self.w.db.write))
        await self.settle()
        self.assertEqual(([50_000_000], 'sent'), (seen, self.fin.sendState))
        self.assertEqual((50_000_000, [(self.outside, 50_000)]), self.in_the_file())

    def on_a_daemon_thread(self, do):
        """what it raised"""
        raised = []

        def run():
            try:
                do()
            except Exception as e:
                raised.append(str(e))
        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(20)
        self.assertFalse(t.is_alive())
        return raised
