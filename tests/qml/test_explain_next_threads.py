"""Platurum, track explain-next (BR-164; plan v3 T1, E21, + E22, E24 of re-check v3): on which thread the invoice
page's state is written.

The core's event loop runs in its own thread, exactly as in the app (util.create_and_start_event_loop), the Qt objects
on the main thread — so a cell can tell the two apart (inside ElectrumTestCase the loop runs on the main thread, and a
queued delivery is direct). That loop is process-wide and would break the next ElectrumTestCase of the shard, so the
driver runs in a subprocess (E22, the pattern of test_front_state.py).

- T1: a saved on-chain invoice on its page (QEInvoice with the real wallet); a transaction paying its address is added
  ON THE LOOP THREAD by the real adb.receive_tx_callback (the synchronizer's call: add_transaction fires adb_added_tx
  inside adb.lock, the wallet fires invoice_status inline). When that call has returned, no update_status has run on
  the loop thread (a value read after the call, no time window); after one processEvents() on the main thread it has
  run there, and the page shows the new status. The same for remove_transaction.
- the four handlers (review A2 / B9): each of the four events of QEInvoice (channel, payment_succeeded,
  payment_failed, invoice_status) triggered on the loop thread through util.trigger_callback: no update_status on the
  loop thread when the call has returned, one on the main thread after one processEvents().
- E21: an LNURL-pay finalize that ends on the loop thread (its on_finished) runs on_lnurl_invoice on the main thread
  only, and the invoice object becomes the Lightning invoice.
- E24: an exception of on_lnurl_invoice there (the server's invoice has another amount) is logged and reaches no
  sys.excepthook (the crash reporter); the busy mark goes, as before.
Expected values: literals (the thread names, the status text of userinfo_for_invoice_status for a paid-unconfirmed
invoice, the invoice type).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_DRIVER = r'''
import asyncio, json, sys, threading
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QCoreApplication
app = QCoreApplication([])
from electrum import constants, util
constants.BitcoinTestnet.set_as_network()
from electrum.simple_config import SimpleConfig
from electrum.invoices import Invoice
from electrum.transaction import PartialTxOutput
from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qewallet import QEWallet
from tests import restore_wallet_from_text__for_unittest
from tests.explain_next_helpers import _raw, bolt11, outside_address
from electrum.transaction import Transaction
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED

out = {}
loop, stop_loop, loop_thread = util.create_and_start_event_loop()
try:
    config = SimpleConfig({'electrum_path': sys.argv[2]})
    wallet = restore_wallet_from_text__for_unittest(sys.argv[3], path=None, config=config)['wallet']
    wallet.db.put('stored_height', 1010)
    qw = QEWallet(wallet)

    where = []
    original = QEInvoice.update_status
    def recorder(inv):
        where.append(threading.current_thread().name if threading.current_thread() is not threading.main_thread()
                     else 'main')
        return original(inv)
    QEInvoice.update_status = recorder

    def on_loop(fn):
        async def run():
            return fn()
        return asyncio.run_coroutine_threadsafe(run(), loop).result(timeout=60)

    # T1 -----------------------------------------------------------------------------------------------------------
    to = outside_address()
    inv = wallet.create_invoice(outputs=[PartialTxOutput.from_address_and_value(to, 50_000)], message='', URI=None)
    wallet.save_invoice(inv)
    page = QEInvoice()
    page.wallet = qw
    page.key = inv.get_id()
    out['before'] = dict(status=page.status, userinfo=page.userinfo)
    where.clear()
    mine = wallet.get_receiving_addresses()[0]
    tx = Transaction(_raw([('ab' * 32, 0)], [(50_000, to), (10_000, mine)]))
    on_loop(lambda: wallet.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED))
    out['added_on_loop'] = list(where)
    app.processEvents()
    out['added_after'] = list(where)
    out['added'] = dict(status=page.status, userinfo=page.userinfo)
    where.clear()
    on_loop(lambda: wallet.adb.remove_transaction(tx.txid()))
    out['removed_on_loop'] = list(where)
    app.processEvents()
    out['removed_after'] = list(where)
    out['removed'] = dict(status=page.status, userinfo=page.userinfo)

    # the four handlers (review A, A2 = review B, B9) ---------------------------------------------------------------
    # each event through the core's own util.trigger_callback, called ON THE LOOP THREAD: a plain (sync) callback then
    # runs there before trigger_callback returns (run_sync_function_on_asyncio_thread) — so an @event_listener body
    # would have run update_status on the loop by then; a @qt_event_listener only queued it to the main thread
    out['handlers'] = {}
    for name, cb_args in (('channel', (wallet, None)), ('payment_succeeded', (wallet, page.key)),
                          ('payment_failed', (wallet, page.key, 'x')), ('invoice_status', (wallet, page.key, 0))):
        where.clear()
        on_loop(lambda: util.trigger_callback(name, *cb_args))
        r = dict(on_loop=list(where))
        app.processEvents()
        r['after'] = list(where)
        out['handlers'][name] = r

    # invoice-can-send (BR-287, plan v2 D4, T) ------------------------------------------------------------------------
    # the wallet's balanceChanged emitted ON THE LOOP THREAD (as QEWallet's @event_listener handlers of 'channel' and
    # 'channels_updated' do) reaches the page's recheckOnBalance on the main thread only: the page's slot is connected
    # as QML's Connections is (an auto connection to an object of the main thread)
    rechecks = []
    qw.balanceChanged.connect(page.recheckOnBalance)
    page.lightningCanSendChanged.connect(lambda: rechecks.append(
        threading.current_thread().name if threading.current_thread() is not threading.main_thread() else 'main'))
    where.clear()
    on_loop(lambda: qw._balance_changed())
    out['balance'] = dict(on_loop=list(where), read_on_loop=list(rechecks))
    app.processEvents()
    out['balance'].update(after=list(where), read_after=list(rechecks))
    qw.balanceChanged.disconnect(page.recheckOnBalance)

    # E21, E24 -----------------------------------------------------------------------------------------------------
    QEInvoice.update_status = original
    lnurl_where, hooked = [], []
    sys.excepthook = lambda kind, value, tb: hooked.append(repr(value))
    real_on_lnurl_invoice = QEInvoiceParser.on_lnurl_invoice
    def on_lnurl_recorder(self, orig_amount, invoice):
        lnurl_where.append('main' if threading.current_thread() is threading.main_thread() else 'loop')
        return real_on_lnurl_invoice(self, orig_amount, invoice)
    QEInvoiceParser.on_lnurl_invoice = on_lnurl_recorder

    class Done:
        def __init__(self, text):
            self.bolt11 = Invoice.from_bech32(text)
            self.state = None
            # lnurl-success (plan v2 D4', E2): the fields of a finished LNURL-pay PaymentIdentifier the record is built from
            from electrum.lnurl import LNURL6Data
            self.emaillike = None
            self.lnurl = 'https://coffee.example/.well-known/lnurlp/pay'
            self.lnurl_data = LNURL6Data(callback_url='https://coffee.example/cb', max_sendable_sat=10**6,
                                         min_sendable_sat=1, metadata_plaintext='', comment_allowed=0)
            self.lnurl_success_action = None
        def is_error(self):
            return False

    class Request:
        def __init__(self, done):
            self.done = done
        def need_finalize(self):
            return True
        def need_resolve(self):
            return False
        def finalize(self, *, amount_sat, comment, on_finished, can_show_success_action=False):  # lnurl-success D2
            # as PaymentIdentifier.finalize: the end comes on the loop thread
            asyncio.run_coroutine_threadsafe(self._end(on_finished), loop).result(timeout=60)
        async def _end(self, on_finished):
            on_finished(self.done)

    def lnurl(amount_in_invoice):
        parser = QEInvoiceParser()
        parser.wallet = qw
        parser._lnurlData = dict(domain='x', callback_url='https://x/cb', min_sendable_sat=1, max_sendable_sat=10**6,
                                 metadata_plaintext='', comment_allowed=0)
        parser._pi = Request(Done(bolt11(amount_msat=amount_in_invoice * 1000, fallback=to)))
        parser.setValidLNURLPayRequest()
        parser.amountOverride = QEAmount(amount_sat=1_000, amount_msat=1_000_000)
        parser.lnurlGetInvoice()
        r = dict(on_loop=list(lnurl_where), busy_on_loop=parser.busy)
        app.processEvents()
        r.update(after=list(lnurl_where), type=int(parser.invoiceType), busy=parser.busy, hooked=list(hooked))
        lnurl_where.clear()
        return r
    out['lnurl'] = lnurl(1_000)
    out['lnurl_wrong_amount'] = lnurl(2_000)
finally:
    loop.call_soon_threadsafe(stop_loop.set_result, 1)
    loop_thread.join(timeout=20)
    out['loop_stopped'] = not loop_thread.is_alive()
print('JSON ' + json.dumps(out))
'''

SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'


class TestThreadOfThePage(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        path = tempfile.mkdtemp(prefix='explain-next-threads-')
        try:
            env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
            proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, path, SEED], capture_output=True, text=True,
                                  env=env, timeout=300, cwd=ROOT)
        finally:
            shutil.rmtree(path, ignore_errors=True)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        cls.out = json.loads(lines[-1][5:])
        print('T1', cls.out)

    def test_t1_a_transaction_added_on_the_loop(self):
        o = self.out
        # PR_UNPAID; the wallet has no coin for the 50 000 of the invoice: refused
        self.assertEqual(dict(status=0, userinfo='Insufficient balance'), o['before'])
        self.assertEqual([], o['added_on_loop'])
        self.assertEqual(['main'], o['added_after'])
        # PR_UNCONFIRMED (7): paid by a transaction not mined yet
        self.assertEqual(dict(status=7, userinfo='Payment in progress... (waiting for confirmation)'), o['added'])

    def test_t1_a_transaction_removed_on_the_loop(self):
        o = self.out
        self.assertEqual([], o['removed_on_loop'])
        self.assertEqual(['main'], o['removed_after'])
        self.assertEqual(dict(status=0, userinfo='Insufficient balance'), o['removed'])

    def test_the_four_handlers_run_on_the_main_thread(self):
        # review A, A2 / review B, B9 (plan v3's surface row «the four handlers of QEInvoice are qt_event_listener»,
        # measured by run, not read as text): each of the four events triggered on the loop thread runs update_status
        # nowhere before trigger_callback returned, once on the main thread after one processEvents()
        for name in ('channel', 'payment_succeeded', 'payment_failed', 'invoice_status'):
            with self.subTest(event=name):
                self.assertEqual(dict(on_loop=[], after=['main']), self.out['handlers'][name])

    def test_br287_balance_changed_on_the_loop_rechecks_on_the_main_thread(self):
        # invoice-can-send (BR-287, plan v2 D4, T): the page's re-check (here an on-chain page: its clause holds) and
        # the new reading of its «Can send» run on the main thread only, after the loop's emit was queued
        self.assertEqual(dict(on_loop=[], read_on_loop=[], after=['main'], read_after=['main']), self.out['balance'])

    def test_e21_the_lnurl_end_runs_on_the_main_thread(self):
        r = self.out['lnurl']
        self.assertEqual(([], True), (r['on_loop'], r['busy_on_loop']))
        self.assertEqual(['main'], r['after'])
        self.assertEqual((1, False, []), (r['type'], r['busy'], r['hooked']))   # Type.LightningInvoice

    def test_e24_an_exception_there_is_logged_not_hooked(self):
        r = self.out['lnurl_wrong_amount']
        self.assertEqual(['main'], r['after'])
        self.assertEqual((2, False, []), (r['type'], r['busy'], r['hooked']))   # stays LNURLPayRequest

    def test_the_loop_was_stopped(self):
        self.assertTrue(self.out['loop_stopped'])
