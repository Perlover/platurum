"""BR-665 (track send-outcome, plan v2 D1, D3–D6 + the edits of its two checks): an on-chain payment ends in the window that
sent it, and that payment gets ONE notice — the window's green line, not TxNotifier's snackbar as well.

Behaviour (real objects, no server): a real testnet wallet (restored from a seed, or an imported key for legacy inputs),
its real QEWallet registered as the app registers it (QEWallet.getOrCreateInstanceFor — the default lookup of TxNotifier,
check v1 m5/N9), a real QETxFinalizer as PaymentFlow.qml makes it (canRbf, address, amount, wallet; `outcomeShown` as
ConfirmTxDialog sets it in the outcome mode), real signing, the real QEWallet.broadcast coroutine on the test's loop with
the wallet's `network` a stand-in whose broadcast_transaction answers as the cell says (success, a refusal, another
exception); the notifier is made by the product's factory start_tx_notifier (the harness of test_qml_bg_notify: the real
'new_transaction' event and messages, recorders as the routes, a clock the cell moves). A tx "comes back from the
server" by adb.receive_tx_callback.

- TestTheState (C1, C2, C4, C5, C11, C14): idle → sending → sent; a second «Pay...» while sending starts nothing; a
  failure → 'failed' and the retry broadcasts the SAME signed tx with no new authentication and no signing; every way
  back to idle (auth cancelled, 2FA code cancelled, a call already pending); the failures that told nothing before
  (scheduling, set_broadcasting) told to a holding call only; a non-holding call (TxDetails, sweep) stays silent.
- TestTheHoldBeforeTheBroadcast (C3, plan v2 D4/V6 + check-2 N3, N8): at the moment the broadcast is scheduled the txid
  is held and the finalizer knows it — segwit, legacy inputs (txid known only once signed), 2FA (the OTP thread), the
  retry after a refusal; a finalizer that does not show the outcome holds nothing (V9).
- TestOneNotice (C7–C10): a tx the window showed is not announced (in front and in the background), the others are
  (another outgoing one, an incoming one, the ≥3 summary of the others); a pending tx waits and the outcome decides; a
  release (failure — check-2 E1, the coordinator's deviation —, a close while sending) announces it once; a batch of
  held txs takes no RATE_LIMIT slot; a hold that cannot be read is announced (review 1 A-F3 a: a notice too many, never
  one lost).
- TestTwoWindowsOnOneWallet (review 1 A-F1): two payment windows of one wallet — A closed while its broadcast is under
  way (detached), B in 'sending' with its authentication still asked — A's success or refusal is not B's: B stays
  'sending' and tells nothing, and B's declined authentication takes it back to idle.
- TestAnIncompleteTx (review 1 A-F3 c): a tx the wallet could not complete is not broadcast, and the attempt is over —
  the window back at idle, not left 'sending'.
Expected values: literals written here — the amounts received, the other payment's 30 000 + its fixed fee 1 000, the states,
the counts; the amount of the window's own payment, when a notice of it is expected, by a second computation (sent_text:
the coin minus the outputs back to the wallet), never TxNotifier's or the wallet's delta.
"""
import asyncio
import threading
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from electrum import bitcoin
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.gui.qml import qewallet as qewallet_module
from electrum.gui.qml.qetxfinalizer import QETxFinalizer
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qewallet import QEWallet
from electrum.network import TxBroadcastError, BestEffortRequestFailed
from electrum.fee_policy import FixedFeePolicy
from electrum.transaction import PartialTxOutput, tx_from_any

from .. import restore_wallet_from_text__for_unittest
from .qt_util import delete_qobject, receive_incoming_tx
from .test_qml_bg_notify import _Case, ACTIVE, SUSPENDED, NB, received, nb

LEGACY_KEY = 'p2pkh:cN9spWsvaxA8taS7DFMxnk1yJD2gaF2PX1npuTpy3vuZFJdwavaw'


def sent_text(w, tx, coin=1_000_000):
    """what TxNotifier should say of the payment `tx` from the cell's one coin, by a second computation: the coin
    (a literal) minus the outputs back to the wallet — the payee's 50 000 plus the fee"""
    back = sum(o.value for o in tx.outputs() if w.is_mine(o.address))
    return 'New transaction: sent ' + '{:,}'.format(coin - back).replace(',', NB) + ' sat'


class Refused(TxBroadcastError):
    def get_message_for_gui(self):
        return 'refused by the server'


class _Net:
    """the wallet's network as QEWallet.broadcast uses it: broadcast_transaction answers by `answers` (a list, the next
    one per call: None = accepted, an exception = raised); every call recorded. It knows no fees and no fresh tip: what a
    window reads that builds its transaction anew while it is open (BR-882)"""
    fee_estimates = mempool_fees = SimpleNamespace(has_data=lambda: False)
    relay_fee = None

    def is_connected(self):
        return True

    def has_fee_mempool(self):
        return False

    def blockchain(self):
        return SimpleNamespace(is_tip_stale=lambda: True)

    def __init__(self):
        self.answers = []
        self.calls = []

    async def broadcast_transaction(self, tx, *, timeout=None):
        self.calls.append(tx.txid())
        answer = self.answers.pop(0) if self.answers else None
        if answer is not None:
            raise answer


class _SendCase(_Case):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.config.FEE_POLICY = 'feerate:2000'  # 2 sat/vB, no network
        self.outside = bitcoin.hash_to_segwit_addr(b'\x42' * 20, witver=0)

    async def funded(self, text=None):
        """a synced wallet with one coin of 1 000 000 sat, its registered QEWallet and a stand-in network"""
        if text is None:
            w = await self.wallet()
        else:
            w = restore_wallet_from_text__for_unittest(text, path=None, config=self.config)['wallet']
            w.start_network(None)
            await self.synced(w, True)
        receive_incoming_tx(w, '61', [(w.get_receiving_addresses()[0], 1_000_000)])
        qw = QEWallet.getOrCreateInstanceFor(w)
        self.addCleanup(QEWallet._QEWallet__instances.pop, w, None)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        net = _Net()
        self.net = net  # the wallet's network once the finalizer has built its tx (finalizer())
        self.auth = []
        qw.authRequired.connect(lambda method, message: self.auth.append(method))
        self.failed = []
        qw.broadcastFailed.connect(lambda txid, code, message: self.failed.append((txid, message)))
        return w, qw, net

    def finalizer(self, qw, *, shown=True):
        fin = QETxFinalizer()
        self.addCleanup(delete_qobject, fin)
        fin.canRbf = True
        fin.address = self.outside
        fin.amount = QEAmount(amount_sat=50_000)
        fin.wallet = qw
        self.assertTrue(fin.valid)
        qw.wallet.network = self.net  # (set after the tx is built: the builder reads no stand-in)
        if shown:
            fin.outcomeShown = True  # ConfirmTxDialog.showsOutcome (only when true)
        self.states = []
        fin.sendStateChanged.connect(lambda: self.states.append(fin.sendState))
        self.succeeded, self.refused, self.sign_errors = [], [], []
        fin.sendSucceeded.connect(self.succeeded.append)
        fin.sendFailed.connect(lambda: self.refused.append(True))
        fin.signError.connect(self.sign_errors.append)
        return fin

    async def settle(self, n=8):
        for _ in range(n):
            await asyncio.sleep(0.02)
            QCoreApplication.processEvents()


class TestTheState(_SendCase):

    async def test_c1_idle_sending_sent(self):
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        self.assertEqual('', fin.sendState)
        fin.signAndSend()
        self.assertEqual(('sending', ['payment_auth']), (fin.sendState, self.auth))
        qw.authProceed()
        await self.settle()
        txid = fin._signed_tx.txid()
        self.assertEqual((['sending', 'sent'], [txid], [txid]), (self.states, net.calls, self.succeeded))
        self.assertEqual('quiet', qw.notice_state_of(txid))

    async def test_c2_a_second_press_while_sending_starts_nothing(self):
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        fin.signAndSend()
        fin.signAndSend()
        qw.authProceed()
        fin.signAndSend()
        await self.settle()
        fin.signAndSend()  # 'sent'
        await self.settle()
        self.assertEqual((['payment_auth'], 1), (self.auth, len(net.calls)))

    async def test_c5_the_retry_broadcasts_the_same_signed_tx(self):
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        net.answers = [Refused('x'), None]
        fin.signAndSend()
        qw.authProceed()
        await self.settle()
        txid = fin._signed_tx.txid()
        self.assertEqual(('failed', [True], [(txid, 'refused by the server')]), (fin.sendState, self.refused, self.failed))
        self.assertIsNone(qw.notice_state_of(txid))  # released before the failure was told
        with mock.patch.object(w, 'sign_transaction', wraps=w.sign_transaction) as signing:
            fin.signAndSend()
            await self.settle()
        self.assertEqual(0, signing.call_count)
        self.assertEqual((['payment_auth'], [txid, txid]), (self.auth, net.calls))  # no new authentication
        self.assertEqual((['sending', 'failed', 'sending', 'sent'], [txid]), (self.states, self.succeeded))

    async def test_c5b_best_effort_failure_is_a_failure(self):
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        net.answers = [BestEffortRequestFailed('gave up')]
        fin.signAndSend()
        qw.authProceed()
        await self.settle()
        self.assertEqual(['sending', 'failed'], self.states)

    async def test_c11_auth_cancelled_back_to_idle(self):
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        fin.signAndSend()
        qw.authCancel()
        self.assertEqual((['sending', ''], [], []), (self.states, net.calls, self.sign_errors))
        fin.signAndSend()  # «Pay...» again: a new attempt
        self.assertEqual(['payment_auth', 'payment_auth'], self.auth)

    async def test_c11_otp_cancelled_back_to_idle(self):
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        hooks = []
        with mock.patch.object(qewallet_module, 'run_hook',
                               lambda name, *a: (lambda tx: hooks.append(a)) if name == 'tc_sign_wrapper' else None):
            fin.signAndSend()
            qw.authProceed()
        self.assertEqual((1, 'sending'), (len(hooks), fin.sendState))
        qw.cancelOtp()  # PaymentFlow: the OTP window rejected
        self.assertEqual((['sending', ''], []), (self.states, net.calls))
        qw.cancelOtp()  # nothing more
        self.assertEqual(['sending', ''], self.states)

    async def test_c11_another_authenticated_call_pending(self):
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        setattr(qw, '__auth_fcall', (None, (), {}, None))  # auth_protect raises for a second pending call
        self.addCleanup(lambda: hasattr(qw, '__auth_fcall') and delattr(qw, '__auth_fcall'))
        fin.signAndSend()
        self.assertEqual((['sending', ''], 1), (self.states, len(self.sign_errors)))

    async def test_c11_a_loop_that_takes_no_coroutine(self):  # E5 path 5
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        fin.signAndSend()
        with mock.patch.object(qewallet_module.asyncio, 'run_coroutine_threadsafe',
                               side_effect=RuntimeError('loop closed')):
            qw.authProceed()
        QCoreApplication.processEvents()
        txid = fin._signed_tx.txid()
        self.assertEqual((['sending', 'failed'], [(txid, "RuntimeError('loop closed')")]), (self.states, self.failed))
        self.assertIsNone(qw.notice_state_of(txid))

    async def test_c11_set_broadcasting_raises(self):  # E5 path 4
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        calls = []

        def set_broadcasting(tx, *, broadcasting_status):
            calls.append(broadcasting_status)
            if broadcasting_status is not None:
                raise ValueError('boom')
        with mock.patch.object(w, 'set_broadcasting', set_broadcasting):
            fin.signAndSend()
            qw.authProceed()
            await self.settle()
        self.assertEqual((['sending', 'failed'], []), (self.states, net.calls))
        self.assertEqual(1, len(self.failed))

    async def test_c14_a_call_that_holds_nothing_stays_silent(self):  # E7 + check-2 N4
        w, qw, net = await self.funded()
        fin = self.finalizer(qw, shown=False)
        fin.signAndSend()
        net.answers = [RuntimeError('other')]
        qw.authProceed()
        await self.settle()
        signed = fin._signed_tx
        self.assertEqual([], self.failed)  # as today for TxDetails / sweep: logged only
        net.answers = [RuntimeError('other')]
        qw.broadcast(signed)  # TxDetails «Broadcast»
        await self.settle()
        self.assertEqual([], self.failed)
        net.answers = [RuntimeError('other')]
        qw.broadcast(signed, hold_notice=True)  # the window's call
        await self.settle()
        self.assertEqual([(signed.txid(), "RuntimeError('other')")], self.failed)

    async def test_c11_a_detached_window_releases_on_its_outcome(self):  # check-2 N2
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        fin.signAndSend()
        fin.releaseNotice()  # closed before the txid is known (the 2FA detach-before-hold race)
        qw.authProceed()
        txid = fin._signed_tx.txid()
        self.assertEqual('pending', qw.notice_state_of(txid))  # held by QEWallet after the close
        await self.settle()
        self.assertEqual(('sent', None), (fin.sendState, qw.notice_state_of(txid)))


class TestTheHoldBeforeTheBroadcast(_SendCase):

    async def scheduled(self, fin, qw, start):
        """what the finalizer and the registry say at the moment the broadcast is scheduled"""
        seen = []
        real = asyncio.run_coroutine_threadsafe

        def recorder(coro, loop):
            if coro.__name__ == 'broadcast_coro':  # (the mark tells its event by the same call: BR-882)
                seen.append((fin._sending_txid, qw.notice_state_of(fin._sending_txid)))
            return real(coro, loop)
        with mock.patch.object(qewallet_module.asyncio, 'run_coroutine_threadsafe', recorder):
            start()
        return seen

    async def test_c3_segwit(self):
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)

        def start():
            fin.signAndSend()
            qw.authProceed()
        seen = await self.scheduled(fin, qw, start)
        self.assertEqual([(fin._signed_tx.txid(), 'pending')], seen)
        self.assertTrue(fin._signed_tx.txid())

    async def test_c3_legacy_inputs(self):
        w, qw, net = await self.funded(LEGACY_KEY)
        fin = self.finalizer(qw)
        self.assertIsNone(fin._tx.txid())  # unknown before signing

        def start():
            fin.signAndSend()
            qw.authProceed()
        seen = await self.scheduled(fin, qw, start)
        self.assertEqual([(fin._signed_tx.txid(), 'pending')], seen)
        self.assertTrue(fin._signed_tx.txid())

    async def test_c3_two_factor_on_the_otp_thread(self):
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        hooks = []
        with mock.patch.object(qewallet_module, 'run_hook',
                               lambda name, *a: (lambda tx: hooks.append(a)) if name == 'tc_sign_wrapper' else None):
            fin.signAndSend()
            qw.authProceed()
        _wallet, tx, on_complete, _on_failed = hooks[0]

        def start():
            t = threading.Thread(target=on_complete, args=(tx,))  # Wallet_2fa.on_otp → on_success(tx)
            t.start()
            t.join()
        seen = await self.scheduled(fin, qw, start)
        self.assertEqual([(tx.txid(), 'pending')], seen)
        await self.settle()
        self.assertEqual(['sending', 'sent'], self.states)

    async def test_c3_the_retry_after_a_refusal(self):  # check-2 N8
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        net.answers = [Refused('x')]
        fin.signAndSend()
        qw.authProceed()
        await self.settle()
        txid = fin._signed_tx.txid()
        self.assertIsNone(qw.notice_state_of(txid))
        seen = await self.scheduled(fin, qw, fin.signAndSend)
        self.assertEqual([(txid, 'pending')], seen)

    async def test_c4_a_finalizer_that_does_not_show_the_outcome_holds_nothing(self):  # V9
        w, qw, net = await self.funded()
        fin = self.finalizer(qw, shown=False)

        def start():
            fin.signAndSend()
            qw.authProceed()
        seen = await self.scheduled(fin, qw, start)
        self.assertEqual([(fin._signed_tx.txid(), None)], seen)


class TestOneNotice(_SendCase):

    async def paid(self, qw, fin, net, *, answers=()):
        net.answers = list(answers)
        fin.signAndSend()
        qw.authProceed()
        await self.settle()
        return tx_from_any(fin._signed_tx.serialize())

    def back_from_the_server(self, w, tx):
        w.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)

    async def another_payment(self, w, value=30_000):
        """an outgoing payment made elsewhere (another device of this seed), from a coin of its own (its own notice
        made and cleared first): sent = value + 1 000"""
        receive_incoming_tx(w, '62', [(w.get_receiving_addresses()[1], 500_000)])
        await self.ticks()
        self.fronts.clear()
        self.clock[0] += 20
        saved, w.network = w.network, None  # the builder reads no stand-in
        try:
            tx = w.make_unsigned_transaction(
                coins=[c for c in w.get_spendable_coins(None) if c.value_sats() == 500_000],
                outputs=[PartialTxOutput.from_address_and_value(self.outside, value)], fee_policy=FixedFeePolicy(1000))
        finally:
            w.network = saved
        w.sign_transaction(tx, None)
        return tx_from_any(tx.serialize())

    async def test_c7_the_shown_tx_is_not_announced_the_others_are(self):
        w, qw, net = await self.funded()
        self.notifier(state=ACTIVE)
        await self.ticks()
        self.clock[0] += 20
        fin = self.finalizer(qw)
        sent = await self.paid(qw, fin, net)
        other = await self.another_payment(w)
        self.fronts.clear()
        self.clock[0] += 20
        self.back_from_the_server(w, sent)
        self.back_from_the_server(w, other)
        await self.ticks()
        self.assertEqual(['New transaction: sent ' + nb('31 000') + ' sat'], [m for _w, m in self.fronts])

    async def test_c7_an_incoming_tx_beside_it(self):
        w, qw, net = await self.funded()
        self.notifier(state=ACTIVE)
        await self.ticks()
        self.clock[0] += 20
        fin = self.finalizer(qw)
        sent = await self.paid(qw, fin, net)
        self.fronts.clear()
        self.back_from_the_server(w, sent)
        receive_incoming_tx(w, '63', [(w.get_receiving_addresses()[2], 70_000)])
        await self.ticks()
        self.assertEqual([received('70 000')], [m for _w, m in self.fronts])

    async def test_c8_in_the_background_no_post(self):
        w, qw, net = await self.funded()
        self.notifier(state=SUSPENDED)
        await self.ticks()
        self.clock[0] += 20
        self.posts.clear()
        fin = self.finalizer(qw)
        sent = await self.paid(qw, fin, net)
        self.back_from_the_server(w, sent)
        await self.ticks()
        self.assertEqual(([], []), (self.posts, self.fronts))

    async def test_c8_the_summary_counts_the_others(self):
        w, qw, net = await self.funded()
        self.notifier(state=ACTIVE)
        await self.ticks()
        self.clock[0] += 20
        fin = self.finalizer(qw)
        sent = await self.paid(qw, fin, net)
        self.fronts.clear()
        self.back_from_the_server(w, sent)
        receive_incoming_tx(w, '64', [(w.get_receiving_addresses()[2], 70_000)])
        receive_incoming_tx(w, '65', [(w.get_receiving_addresses()[3], 80_000)])
        await self.ticks()
        self.assertEqual([received('70 000'), received('80 000')], [m for _w, m in self.fronts])

    async def test_c9_a_pending_tx_waits_and_the_green_line_drops_it(self):
        w, qw, net = await self.funded()
        self.notifier(state=ACTIVE)
        await self.ticks()
        self.clock[0] += 20
        fin = self.finalizer(qw)
        gate = asyncio.Event()
        real = net.broadcast_transaction

        async def slow(tx, *, timeout=None):
            await gate.wait()
            return await real(tx)
        net.broadcast_transaction = slow
        fin.signAndSend()
        qw.authProceed()
        await self.settle()
        sent = tx_from_any(fin._signed_tx.serialize())
        self.fronts.clear()
        self.back_from_the_server(w, sent)  # the server's notification before the broadcast's answer
        await self.ticks()
        self.assertEqual(('sending', 'pending', []), (fin.sendState, qw.notice_state_of(sent.txid()), self.fronts))
        gate.set()
        await self.settle()
        await self.ticks()
        self.assertEqual(('sent', 'quiet', []), (fin.sendState, qw.notice_state_of(sent.txid()), self.fronts))

    async def test_c9_a_failure_then_the_tx_arrives_announced_once(self):  # check-2 E1, the coordinator's deviation
        w, qw, net = await self.funded()
        self.notifier(state=ACTIVE)
        await self.ticks()
        self.clock[0] += 20
        fin = self.finalizer(qw)
        sent = await self.paid(qw, fin, net, answers=[BestEffortRequestFailed('gave up')])
        self.assertEqual('failed', fin.sendState)
        self.fronts.clear()
        self.back_from_the_server(w, sent)  # it had reached the network after all
        await self.ticks()
        self.clock[0] += 20
        await self.ticks()
        self.assertEqual([sent_text(w, sent)], [m for _w, m in self.fronts])

    async def test_c9_a_close_while_sending_announces_it(self):
        w, qw, net = await self.funded()
        self.notifier(state=ACTIVE)
        await self.ticks()
        self.clock[0] += 20
        fin = self.finalizer(qw)
        gate = asyncio.Event()
        real = net.broadcast_transaction

        async def slow(tx, *, timeout=None):
            await gate.wait()
            return await real(tx)
        net.broadcast_transaction = slow
        fin.signAndSend()
        qw.authProceed()
        await self.settle()
        sent = tx_from_any(fin._signed_tx.serialize())
        self.fronts.clear()
        self.back_from_the_server(w, sent)
        await self.ticks()
        self.assertEqual([], self.fronts)
        fin.releaseNotice()  # ConfirmTxDialog.onClosed while sending
        await self.ticks()
        gate.set()
        await self.settle()
        await self.ticks()
        self.assertEqual([sent_text(w, sent)], [m for _w, m in self.fronts])

    async def test_c10_a_batch_of_shown_txs_takes_no_slot(self):
        w, qw, net = await self.funded()
        self.notifier(state=ACTIVE)
        await self.ticks()
        self.clock[0] += 20
        fin = self.finalizer(qw)
        sent = await self.paid(qw, fin, net)
        self.fronts.clear()
        self.back_from_the_server(w, sent)
        await self.ticks()
        self.clock[0] += 1  # far inside RATE_LIMIT
        receive_incoming_tx(w, '66', [(w.get_receiving_addresses()[2], 70_000)])
        await self.ticks()
        self.assertEqual([received('70 000')], [m for _w, m in self.fronts])

    async def test_c12_a_hold_that_cannot_be_read_is_announced(self):  # review 1 A-F3 (a)
        w, qw, net = await self.funded()
        self.notifier(state=ACTIVE)
        await self.ticks()
        self.clock[0] += 20
        fin = self.finalizer(qw)
        sent = await self.paid(qw, fin, net)
        self.assertEqual('quiet', qw.notice_state_of(sent.txid()))  # the window showed it: silent if the hold were read
        self.fronts.clear()
        with mock.patch.object(qw, 'notice_state_of', side_effect=RuntimeError('the registry broke')):
            self.back_from_the_server(w, sent)
            await self.ticks()
        self.assertEqual([sent_text(w, sent)], [m for _w, m in self.fronts])


class TestTwoWindowsOnOneWallet(_SendCase):
    """review 1 A-F1: the outcome of one window's broadcast reaches every finalizer of the wallet (QEWallet's
    broadcastSucceeded / broadcastFailed carry the txid); a finalizer takes only its own"""

    def recorder(self, fin):
        r = {'states': [], 'succeeded': [], 'refused': []}
        fin.sendStateChanged.connect(lambda: r['states'].append(fin.sendState))
        fin.sendSucceeded.connect(r['succeeded'].append)
        fin.sendFailed.connect(lambda: r['refused'].append(True))
        return r

    async def two(self, answers):
        """A's broadcast held behind a gate, A detached (its window closed with ✕), B «Pay...» with its authentication
        asked; then A's broadcast answers as `answers` say"""
        w, qw, net = await self.funded()
        receive_incoming_tx(w, '62', [(w.get_receiving_addresses()[1], 1_000_000)])
        a = self.finalizer(qw)
        ra = self.recorder(a)
        gate = asyncio.Event()
        real = net.broadcast_transaction

        async def slow(tx, *, timeout=None):
            await gate.wait()
            return await real(tx)
        net.broadcast_transaction = slow
        net.answers = list(answers)
        a.signAndSend()
        qw.authProceed()
        await self.settle()
        txa = a._signed_tx.txid()
        qw.wallet.network = None  # B's tx built as A's was (the builder reads no stand-in), from the other coin (BR-882)
        b = self.finalizer(qw)
        rb = self.recorder(b)
        a.releaseNotice()  # ConfirmTxDialog.onAboutToHide while sending
        b.signAndSend()
        self.assertEqual((['sending'], ['sending'], ['payment_auth', 'payment_auth'], '', []),
                         (ra['states'], rb['states'], self.auth, b._sending_txid, net.calls))
        gate.set()
        await self.settle()
        return qw, txa, ra, rb

    async def test_a_success_of_another_window_is_not_this_ones(self):
        qw, txa, ra, rb = await self.two([None])
        self.assertEqual((['sending', 'sent'], [txa]), (ra['states'], ra['succeeded']))
        self.assertEqual((['sending'], []), (rb['states'], rb['succeeded']))
        qw.authCancel()  # B's authentication declined
        self.assertEqual((['sending', ''], []), (rb['states'], rb['succeeded']))

    async def test_a_refusal_of_another_window_is_not_this_ones(self):
        qw, txa, ra, rb = await self.two([Refused('x')])
        self.assertEqual((['sending', 'failed'], [True], [(txa, 'refused by the server')]),
                         (ra['states'], ra['refused'], self.failed))
        self.assertEqual((['sending'], []), (rb['states'], rb['refused']))
        qw.authCancel()
        self.assertEqual((['sending', ''], []), (rb['states'], rb['refused']))


class TestAnIncompleteTx(_SendCase):
    """review 1 A-F3 (c): QEWallet.do_sign broadcasts only a complete tx; the finalizer's on_signed_tx then ends the
    attempt (QETxFinalizer, the branch of a tx that is not complete): back to idle on the GUI thread"""

    async def test_not_broadcast_and_back_to_idle(self):
        w, qw, net = await self.funded()
        fin = self.finalizer(qw)
        finished = []
        fin.finished.connect(lambda signed, saved, complete: finished.append((signed, complete)))
        with mock.patch.object(w, 'sign_transaction', lambda tx, password, **kw: tx):  # signs nothing: not complete
            fin.signAndSend()
            qw.authProceed()
            await self.settle()
        self.assertEqual((['sending', ''], [], [(True, False)], []), (self.states, net.calls, finished, self.succeeded))
