"""Platurum, track pay-again-2 (BR-884): WHEN the stored Lightning invoice takes what is paid for it: the transaction is made
and nothing has left yet.

Behaviour: the harness of test_qml_send_outcome (a real wallet, QEWallet and QETxFinalizer, real signing, a stand-in
network), the finalizer told the invoice as PaymentFlow.qml tells it. The order is read as state: what is stored at the first
call of the network's broadcast_transaction, or of adb.add_transaction for a wallet that only saves, or when the transaction is
handed on to be signed elsewhere (`finished`). TestTheFile: the wallet's file is read from the disk; for 2FA the callback of the
signing runs on a real daemon thread, the 2FA service and its plugin are not run.
Expected values: literals.
"""
import os
import threading
from unittest import mock

from electrum import util
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.daemon import Daemon
from electrum.gui.qml import qewallet as qewallet_module
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qewallet import QEWallet
from electrum.invoices import Invoice, PR_BROADCAST, PR_BROADCASTING, PR_UNPAID, PR_UNCONFIRMED
from electrum.transaction import tx_from_any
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
        for name in ('declined', 'the signing fails'):
            with self.subTest(name):
                w, qw, _net = await self.funded()
                key = self.invoice(w, 700)
                fin = self.told(qw, key)
                fin.signAndSend()
                if name == 'declined':
                    qw.authCancel()
                else:
                    with mock.patch.object(w, 'sign_transaction', side_effect=ValueError('no key')):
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

    async def test_refused_and_sent_again_from_its_own_window(self):
        """two payment windows of one invoice, 50 000 and 60 000 sat: the first was refused, and sends its transaction again after
        the second: accepted, when that one was refused too; or never sent, when that one was accepted: it takes the one coin
        (BR-882; the neighbour: the invoice is being paid by it)"""
        for name, second, third, stored, state, calls in (
                ('the second refused', Refused('2'), None, [50_000_000, 60_000_000, 50_000_000], 'sent', 3),
                ('the second accepted', None, Refused('3'), [50_000_000, 60_000_000, 60_000_000], '', 2)):
            with self.subTest(name):
                w, qw, net = await self.funded()
                key = self.invoice(w)
                one = self.told(qw, key)
                w.network = None   # (the builder reads no stand-in)
                two = self.told(qw, key)
                w.network = None
                two.amount = QEAmount(amount_sat=60_000)
                two.update()
                w.network = net
                net.answers = [Refused('1'), second, third]
                seen, broadcast = [], qw.broadcast

                def scheduled(tx, **kw):   # (in the app the sending runs on another thread from here on)
                    seen.append(self.stored(w, key))
                    broadcast(tx, **kw)
                with mock.patch.object(qw, 'broadcast', scheduled):
                    for fin in (one, two, one):
                        asked = len(self.auth)
                        fin.signAndSend()
                        if len(self.auth) > asked:
                            qw.authProceed()
                        await self.settle()
                # the silence of the server, then the wallet hears of the accepted one
                self.assertEqual(PR_BROADCAST, w.get_invoice_status(w.get_invoice(key)))
                self.assertEqual((stored, state, calls), (seen, one.sendState, len(net.calls)))
                accepted = one if state == 'sent' else two
                w.adb.receive_tx_callback(tx_from_any(accepted._signed_tx.serialize()), tx_height=TX_HEIGHT_UNCONFIRMED)
                self.assertEqual(PR_UNCONFIRMED, w.get_invoice_status(w.get_invoice(key)))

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
        """p2pkh, not signed to the end: it has no txid and is not saved; the window shows it, to be signed and sent elsewhere.
        Its invoice has it by then, and stays payable: perhaps nobody signs"""
        # a co-signer; watch-only; a wallet that sends, whose signing was not enough (no wallet here does that: by hand)
        for door, signed in (('sign', True), ('saveOrShow', False), ('signAndSend', True)):
            with self.subTest(door):
                w, qw, _net = await self.funded(LEGACY_KEY)
                key = self.invoice(w, 700)
                fin = self.told(qw, key)
                shown = []
                fin.finished.connect(lambda *how: shown.append((how, self.stored(w, key))))
                with mock.patch.object(w, 'sign_transaction', lambda tx, *a, **kw: tx):   # a co-signer's part only
                    getattr(fin, door)()
                    if signed:
                        self.assertEqual(([], 700_000), (shown, self.stored(w, key)))   # the question is asked
                        qw.authProceed()
                await self.settle()
                self.assertEqual([], self.net.calls)
                self.assertEqual([((signed, False, False), 50_000_000)], shown)   # signed, saved, complete
                self.assertEqual(PR_UNPAID, w.get_invoice_status(w.get_invoice(key)))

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

    def files_at_the_server(self):
        """the file at each call of the server"""
        seen = []

        async def broadcast_transaction(tx, **kw):
            seen.append(self.in_the_file())
        self.net.broadcast_transaction = broadcast_transaction
        return seen

    def asked_for_the_code(self):
        """«Pay...» of a 2FA wallet, up to the question for the code; -> what runs when the code is right"""
        hooks = []
        with mock.patch.object(qewallet_module, 'run_hook',
                               lambda name, *a: (lambda tx: hooks.append(a)) if name == 'tc_sign_wrapper' else None):
            self.fin.signAndSend()
            self.qw.authProceed()
        _wallet, tx, on_complete, _on_failed = hooks[0]
        return lambda: on_complete(tx)

    async def test_written_before_the_server_is_asked(self):
        seen = self.files_at_the_server()
        self.fin.signAndSend()
        self.assertEqual((None, []), self.in_the_file())
        self.qw.authProceed()
        await self.settle()
        self.assertEqual([(50_000_000, [(self.outside, 50_000)])], seen)

    async def test_written_before_the_server_is_asked_2fa(self):
        """the daemon thread hands the write over, and it still comes before the sending"""
        seen = self.files_at_the_server()
        the_code_is_right = self.asked_for_the_code()
        self.assertEqual((None, []), self.in_the_file())
        self.assertEqual([], self.on_a_daemon_thread(the_code_is_right))
        await self.settle()
        self.assertEqual([(50_000_000, [(self.outside, 50_000)])], seen)

    def told_to_the_list(self):
        """each event of the invoice's status: the status it carries, what is stored by then"""
        told = []

        def on_status(_wallet, key, status):
            if key == self.key:
                told.append((status, self.stored(self.w, key)))
        util.register_callback(on_status, ['invoice_status'])
        self.addCleanup(util.unregister_callback, on_status)   # (it holds the listener too: the events keep a weak reference)
        return told

    # the row of the list takes the status its event carries: the new amount is told first, then «being sent»; told later, the row
    # would say «Unpaid» of an invoice that is being paid
    TOLD = [(PR_UNPAID, 50_000_000), (PR_BROADCASTING, 50_000_000), (PR_BROADCAST, 50_000_000)]

    async def test_the_list_is_told_before_the_sending(self):
        told = self.told_to_the_list()
        self.fin.signAndSend()
        self.qw.authProceed()
        await self.settle()
        self.assertEqual(self.TOLD, told)

    async def test_the_list_is_told_before_the_sending_2fa(self):
        told = self.told_to_the_list()
        the_code_is_right = self.asked_for_the_code()
        self.assertEqual([], self.on_a_daemon_thread(the_code_is_right))
        await self.settle()
        self.assertEqual(self.TOLD, told)

    async def test_written_from_the_daemon_thread_of_2fa(self):
        seen = self.watch_the_network(self.w, self.key)
        the_code_is_right = self.asked_for_the_code()
        self.assertEqual((None, []), (self.stored(self.w, self.key), seen))   # the code is asked
        self.assertEqual([], self.on_a_daemon_thread(the_code_is_right))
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
