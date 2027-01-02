"""Platurum, track one-coin (BR-882, BR-885, BR-887): payment windows and invoice pages while another payment of the wallet is on
its way: nobody takes its coin, whoever lacks it says so, and is asked again by every end of it.

Behaviour: the harness of test_qml_send_outcome (a real wallet with one coin of 1 000 000 sat, its QEWallet, real QETxFinalizer
and QEInvoice objects, real signing, a stand-in network; 2 sat/vB). The pages re-check on balanceChanged as InvoicePage.qml does.
What becomes of the other payment is given by hand, or by the answers of the stand-in network.
- TestWhoeverWaits: the surface of «whatever is waiting is asked again at every change of what is on its way»: who × which end;
  no other event comes.
- TestTheWindow: from the press on; the coin taken while the window is open, under its question, under a 2FA code, since a refusal.
- TestACoSigner: a window that signs or saves and does not send.
- TestThePage: a neighbour page, Max, the flag that turns a payment window off.
Expected values: literals, by hand: 50 000 paid with a fee of 500: 949 500 come back; Max of one coin is 110 vbytes: 220 sat of fee.
"""
import asyncio
import sys
import threading
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from electrum import bitcoin, keystore, util
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.fee_policy import FixedFeePolicy
from electrum.gui.qml import qewallet as qewallet_module
from electrum.gui.qml.qeinvoice import QEInvoice
from electrum.gui.qml.qetxfinalizer import FeeSlider, QETxFinalizer
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qewallet import QEWallet, funding_note
from electrum.invoices import (Invoice, PR_BROADCAST, PR_BROADCASTING, PR_FAILED, PR_INFLIGHT, PR_PAID, PR_ROUTING,
                               PR_UNCONFIRMED, PR_UNPAID)
from electrum.transaction import PartialTxOutput, Transaction, tx_from_any
from electrum.util import OldTaskGroup

from ..explain_next_helpers import bolt11
from ..hard_timeout import HardTimeout
from ..test_wallet_vertical import WalletIntegrityHelper
from .qt_util import delete_qobject, receive_incoming_tx
from .test_qml_bg_notify import NB
from .test_qml_send_outcome import Refused, _SendCase

HELD = f'Held for a pending transaction: 1{NB}000{NB}000 sat'
FOREIGN_KEY = 'p2wpkh:cVDXzzQg6RoCTfiKpe8MBvmm5d5cJc6JLuFApsFDKwWa6F5TVHpD'
CO_SIGNER = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'


def place(n):
    """an address from outside"""
    return bitcoin.hash_to_segwit_addr(bytes([n]) * 20, witver=0)


def coins_of(tx):
    return {txin.prevout for txin in tx.inputs()}


def signatures(tx):
    return sum(len(txin.sigs_ecdsa) for txin in tx.inputs())


class _Waiting(HardTimeout, _SendCase):

    async def funded(self, text=None):
        w, qw, net = await super().funded(text)
        net.get_history_for_scripthash = self.denies
        self.may_deny = asyncio.Event()
        return w, qw, net

    async def denies(self, _sh):
        await self.may_deny.wait()
        return []

    def pay(self, w, to, sat, fee=500, coins=None):
        """a complete transaction, not sent"""
        tx = w.make_unsigned_transaction(coins=coins, fee_policy=FixedFeePolicy(fee),
                                         outputs=[PartialTxOutput.from_address_and_value(to, sat)])
        w.sign_transaction(tx, None)
        return Transaction(tx.serialize())

    def window(self, qw, *, sends=True, sat=70_000):
        """the payment window of another invoice; `sends`: it shows the outcome, as for a wallet that signs alone"""
        fin = QETxFinalizer()
        self.addCleanup(delete_qobject, fin)
        fin.canRbf = True
        fin.address = place(0x44)
        fin.amount = QEAmount(is_max=True) if sat == '!' else QEAmount(amount_sat=sat)
        if sends:
            fin.outcomeShown = True
        fin.wallet = qw
        return fin

    def page(self, qw, invoice):
        page = QEInvoice()
        self.addCleanup(delete_qobject, page)
        page.wallet = qw
        page.set_effective_invoice(invoice)
        qw.balanceChanged.connect(page.recheckOnBalance)
        page.told = []
        page.statusChanged.connect(lambda: page.told.append(page.status))
        return page

    def on_chain(self, to, sat):
        return Invoice(amount_msat='!' if sat == '!' else sat * 1000, message='', time=1700000000, exp=0, height=0,
                       lightning_invoice=None, outputs=[PartialTxOutput.from_address_and_value(to, sat)])

    def lightning(self, to, sat):
        return Invoice.from_bech32(bolt11(amount_msat=sat * 1000, fallback=to))

    def sending(self, w, tx):
        w.set_broadcasting(tx, broadcasting_status=PR_BROADCASTING)

    def accepted(self, w, tx):
        w.set_broadcasting(tx, broadcasting_status=PR_BROADCAST)

    def ended(self, w, tx):
        w.set_broadcasting(tx, broadcasting_status=None)

    def hear(self, w, tx):
        w.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)

    async def until(self, cond, what):
        for _ in range(500):
            QCoreApplication.processEvents()
            if cond():
                return
            await asyncio.sleep(0.01)
        self.fail(f'did not happen: {what}')


class TestWhoeverWaits(_Waiting):
    WAITS = {'on-chain page': (False, HELD), 'Lightning page': (False, HELD), 'page with Max': (False, HELD, True),
             'window': (False, HELD), 'window of a co-signer': (False, HELD), 'window with Max': (False, HELD),
             'neighbour page': (False, 'Payment in progress... (broadcast successfully)', PR_BROADCAST)}

    def after(self, max_sat, neighbour=(True, '', PR_UNPAID)):
        return {'on-chain page': (True, ''), 'Lightning page': (True, ''), 'page with Max': (True, '', True, max_sat),
                'window': (True, ''), 'window of a co-signer': (True, ''), 'window with Max': (True, '', max_sat),
                'neighbour page': neighbour}

    async def end(self, end):
        """(what they say while the first payment is on its way, what they say after `end`)"""
        w, qw, net = await self.funded()
        w.network = net
        first, other = self.pay(w, place(0x42), 50_000), self.pay(w, place(0x43), 60_000, fee=5000)
        neighbour = self.page(qw, self.lightning(place(0x42), 50_000))
        w.taskgroup, w.ACCEPTED_TX_ASK_INTERVAL = OldTaskGroup(), 0.01
        self.sending(w, first)
        if end != 'refused':
            self.accepted(w, first)
        pages = {'on-chain page': self.page(qw, self.on_chain(place(0x45), 70_000)),
                 'Lightning page': self.page(qw, self.lightning(place(0x46), 70_000)),
                 'page with Max': self.page(qw, self.on_chain(place(0x47), '!'))}
        with_max = pages['page with Max']
        with_max.amountOverride.isMax = True
        with_max.updateMaxAmount()
        windows = {'window': self.window(qw), 'window of a co-signer': self.window(qw, sends=False),
                   'window with Max': self.window(qw, sat='!')}
        await self.until(lambda: not with_max._updating_max, 'the estimate of Max')
        await self.settle()

        def said(whole):
            r = {name: (p.canPay, p.userinfo) for name, p in pages.items()}
            r['page with Max'] += (with_max.amountOverride.isMax,)
            r.update({name: (f.valid, f.warning) for name, f in windows.items()})
            r['neighbour page'] = (neighbour.canPay, neighbour.userinfo, neighbour.status)
            if whole:
                r['page with Max'] += (with_max.amountOverride.satsInt,)
                r['window with Max'] += (windows['window with Max'].effectiveAmount.satsInt,)
            self.assertEqual(neighbour.told[-1], neighbour.status)   # (colour and icon follow the status told)
            return r
        waiting = said(False)
        if end == 'heard':
            self.hear(w, first)
        elif end == 'refused':
            self.ended(w, first)
        elif end == 'replaced':
            self.hear(w, other)
        else:
            self.may_deny.set()
            await self.until(lambda: not w._txs_accepted, 'the second denial')
        await self.settle(20)
        after = said(True)
        await w.taskgroup.cancel_remaining()
        w.taskgroup = w.network = None
        return waiting, after

    async def test_heard(self):
        # 949 500 - 220
        self.assertEqual((self.WAITS, self.after(949_280, (False, 'Payment in progress... (waiting for confirmation)', PR_UNCONFIRMED))),
                         await self.end('heard'))

    async def test_refused(self):
        waits = dict(self.WAITS, **{'neighbour page': (False, 'Payment in progress... (broadcasting)', PR_BROADCASTING)})
        self.assertEqual((waits, self.after(999_780)), await self.end('refused'))

    async def test_replaced(self):
        # 1 000 000 - 60 000 - 5 000 - 220
        self.assertEqual((self.WAITS, self.after(934_780)), await self.end('replaced'))

    async def test_denied_twice(self):
        self.assertEqual((self.WAITS, self.after(999_780)), await self.end('denied twice'))

    async def test_an_amount_that_will_never_fit(self):
        """more than comes back: the old words, which are true; it is asked again all the same"""
        w, qw, _net = await self.funded()
        first = self.pay(w, place(0x42), 50_000)
        self.sending(w, first)
        page, fin = self.page(qw, self.on_chain(place(0x45), 960_000)), self.window(qw, sat=960_000)
        self.assertEqual((False, 'Insufficient balance', True, False, 'Not enough funds'),
                         (page.canPay, page.userinfo, page.insufficient, fin.valid, fin.warning))
        self.ended(w, first)
        await self.settle()
        self.assertEqual((True, '', False, True), (page.canPay, page.userinfo, page.insufficient, fin.valid))

    async def test_the_wallet_of_the_window_changes(self):
        w, qw, _net = await self.funded()
        w2, qw2, _net = await self.funded(FOREIGN_KEY)
        first, first2 = self.pay(w, place(0x42), 50_000), self.pay(w2, place(0x42), 50_000)
        self.sending(w2, first2)
        fin = self.window(qw)
        fin.wallet = qw2
        fin.update()
        await self.settle()
        self.assertEqual((False, HELD), (fin.valid, fin.warning))
        builds, update = [], fin.update
        with mock.patch.object(fin, 'update', lambda: builds.append(1) or update()):
            self.sending(w, first)   # of the old wallet
            await self.settle()
            self.assertEqual(([], False), (builds, fin.valid))
            self.ended(w2, first2)
            await self.settle()
        self.assertEqual(([1], True), (builds, fin.valid))

    async def test_the_outcomes_of_the_old_wallet_are_not_listened_to(self):
        """«Pay...» in one wallet, declined, then in another one"""
        _w, qw, _net = await self.funded()
        _w2, qw2, _net = await self.funded(FOREIGN_KEY)

        def listeners(wallet):
            return [wallet.receivers(signal) for signal in (wallet.broadcastSucceeded, wallet.broadcastFailed,
                                                            wallet.broadcastNotClaimed)]
        self.assertEqual(([0, 1, 0], [0, 1, 0]), (listeners(qw), listeners(qw2)))   # (the harness listens to refusals)
        fin, seen = self.window(qw), []
        for wallet in (qw, qw2):
            fin.wallet = wallet
            fin.update()
            fin.signAndSend()
            wallet.authCancel()
            seen.append((listeners(qw), listeners(qw2)))
        self.assertEqual([([1, 2, 1], [0, 1, 0]), ([0, 1, 0], [1, 2, 1])], seen)

    async def test_the_note_of_the_channel_button(self):
        w, _qw, _net = await self.funded()
        confirmed, receive_some = QEWallet.funding_note_for(0, 1), QEWallet.funding_note_for(0, 0)
        self.assertNotEqual(confirmed, receive_some)
        self.assertEqual('', funding_note(w))
        for sat, note in ((50_000, confirmed), (995_000, receive_some)):   # 949 500 come back, or 4 500
            tx = self.pay(w, place(0x42), sat)
            self.sending(w, tx)
            self.assertEqual(note, funding_note(w))
            self.ended(w, tx)


class TestTheWindow(_Waiting):

    async def two_coins(self):
        """1 000 000 and 400 000, a window, and another payment that takes the coin of the window: the one of 400 000"""
        w, qw, net = await self.funded()
        receive_incoming_tx(w, '62', [(w.get_receiving_addresses()[1], 400_000)])
        fin = self.window(qw)
        self.states = []
        fin.sendStateChanged.connect(lambda: self.states.append(fin.sendState))
        self.sign_errors = []
        fin.signError.connect(self.sign_errors.append)
        rival = self.pay(w, place(0x42), 50_000, coins=[c for c in w.get_utxos() if c.prevout in coins_of(fin._tx)])
        self.assertEqual([400_000], [c.value_sats() for c in w.get_utxos() if c.prevout in coins_of(rival)])
        w.network = net
        return w, qw, net, fin, rival

    async def test_held_from_the_press(self):
        """the call that sends returns, nothing else has run yet: the coin is held"""
        w, qw, net, fin, _rival = await self.two_coins()
        taken = coins_of(fin._tx)
        fin.signAndSend()
        self.assertEqual(2, len(w.get_spendable_coins()))   # asked, not signed
        qw.authProceed()
        self.assertEqual(([], 1), (net.calls, len(w.get_spendable_coins())))
        self.assertNotIn(list(taken)[0], [c.prevout for c in w.get_spendable_coins()])

    async def test_an_open_window_takes_another_coin(self):
        w, qw, net, fin, rival = await self.two_coins()
        before = fin._tx
        self.accepted(w, rival)
        await self.settle()
        self.assertEqual((set(), True, '', 70_000), (coins_of(fin._tx) & coins_of(rival), fin.valid, fin.warning,
                                                     fin.effectiveAmount.satsInt))
        now = fin._tx
        self.hear(w, rival)   # its coins are still free: the figures do not move under the finger
        await self.settle()
        self.assertIs(now, fin._tx)
        self.assertIsNot(before, now)
        fin.signAndSend()
        qw.authProceed()
        await self.settle()
        self.assertEqual((['sending', 'sent'], 1), (self.states, len(net.calls)))

    async def test_pressed_before_the_window_is_told(self):
        w, _qw, net, fin, rival = await self.two_coins()
        with mock.patch.object(w, '_tell_txs_on_their_way_changed', lambda: None):   # (it is still on its way to this thread)
            self.sending(w, rival)
        self.assertEqual(coins_of(rival), coins_of(fin._tx))
        fin.signAndSend()
        self.assertEqual(([], [], [], set()), (self.auth, self.states, net.calls, coins_of(fin._tx) & coins_of(rival)))
        fin.signAndSend()
        self.assertEqual((['payment_auth'], ['sending']), (self.auth, self.states))

    async def test_taken_under_the_question(self):
        """the coin goes while «Sign and send?» or the 2FA code is asked: never sent; the next press pays from the other coin"""
        for answer in ('No', 'Yes', 'code'):
            with self.subTest(answer):
                w, qw, net, fin, rival = await self.two_coins()
                asked = []
                fin.signAndSend()
                if answer == 'code':
                    with mock.patch.object(qewallet_module, 'run_hook',
                                           lambda name, *a: (lambda tx: asked.append(a)) if name == 'tc_sign_wrapper' else None):
                        qw.authProceed()
                self.sending(w, rival)
                await self.settle()
                self.assertEqual(('sending', coins_of(rival)), (fin.sendState, coins_of(fin._tx)))   # nothing moves under it
                if answer == 'No':
                    qw.authCancel()
                elif answer == 'Yes':
                    qw.authProceed()
                else:
                    _wallet, tx, on_complete, _on_failed = asked[0]
                    thread = threading.Thread(target=on_complete, args=(tx,), daemon=True)
                    thread.start()
                    thread.join(10)
                await self.settle()
                self.assertEqual((['sending', ''], True, set(), [], [], {}),
                                 (self.states, fin.valid, coins_of(fin._tx) & coins_of(rival), net.calls, self.failed, qw._notice_holds))
                fin.signAndSend()
                qw.authProceed()
                await self.settle()
                self.assertEqual((['sending', '', 'sending', 'sent'], [fin._signed_tx.txid()], []),
                                 (self.states, net.calls, self.sign_errors))

    async def test_the_window_was_closed_meanwhile(self):
        """nothing shows that the payment did not go: it is said"""
        w, qw, net, fin, rival = await self.two_coins()
        fin.signAndSend()
        self.sending(w, rival)
        fin.releaseNotice()   # ConfirmTxDialog.onAboutToHide while sending
        qw.authProceed()
        await self.settle()
        self.assertEqual(([f'Held for a pending transaction: 400{NB}000 sat'], [], ''), (self.sign_errors, net.calls, fin.sendState))

    async def test_a_retry_after_a_refusal(self):
        w, qw, net = await self.funded()
        fin, rival = self.window(qw), self.pay(w, place(0x42), 50_000)
        w.network = net
        net.answers = [Refused('x')]
        fin.signAndSend()
        qw.authProceed()
        await self.settle()
        self.assertEqual(('failed', 1_000_000), (fin.sendState, w.get_spendable_balance_sat()))   # the coin is back
        self.sending(w, rival)
        fin.signAndSend()
        await self.settle()
        self.assertEqual(('', False, HELD, 1), (fin.sendState, fin.valid, fin.warning, len(net.calls)))
        self.hear(w, rival)
        await self.settle()
        self.assertEqual((True, '', set()), (fin.valid, fin.warning, coins_of(fin._tx) & coins_of(rival)))

    async def test_a_retry_while_nobody_took_the_coin(self):
        w, qw, net = await self.funded()
        fin = self.window(qw)
        w.network = net
        net.answers = [Refused('x')]
        fin.signAndSend()
        qw.authProceed()
        await self.settle()
        fin.signAndSend()   # the same transaction, no second question
        await self.settle()
        self.assertEqual(('sent', 2, 1, 1), (fin.sendState, len(net.calls), len(set(net.calls)), len(self.auth)))

    async def test_never_scheduled(self):
        """the sending cannot be given to the loop: told, and the coin is free"""
        w, qw, _net, fin, _rival = await self.two_coins()
        real = asyncio.run_coroutine_threadsafe

        def refuse(coro, loop):
            if coro.__name__ == 'broadcast_coro':
                raise RuntimeError('loop closed')
            return real(coro, loop)
        fin.signAndSend()
        with mock.patch.object(qewallet_module.asyncio, 'run_coroutine_threadsafe', refuse):
            qw.authProceed()
        self.assertEqual((['sending', 'failed'], 1, 2), (self.states, len(self.failed), len(w.get_spendable_coins())))

    async def test_a_typed_fee_stays(self):
        w, qw, _net, fin, rival = await self.two_coins()
        w.network = None
        fin.method = int(FeeSlider.FSMethod.MANUAL)
        fin.userFeerate = '7'
        before = fin._tx
        self.assertEqual((1000, '7'), (fin.fee.satsInt, fin.userFeerate))   # 141 vbytes at 7, rounded up to 100 sat
        self.sending(w, rival)
        await self.settle()
        self.assertIsNot(before, fin._tx)
        self.assertEqual((1000, '7', set()), (fin.fee.satsInt, fin.userFeerate, coins_of(fin._tx) & coins_of(rival)))

    async def test_max_while_one_of_two_coins_is_on_its_way(self):
        """1 000 000 is free: not everything"""
        w, qw, _net, _fin, rival = await self.two_coins()
        self.accepted(w, rival)
        fin = self.window(qw, sat='!')
        self.assertEqual((False, f'Held for a pending transaction: 400{NB}000 sat'), (fin.valid, fin.warning))
        self.hear(w, rival)
        await self.settle()
        # 1 000 000 + 400 000 - 50 000 - 500, and 178 vbytes at 2
        self.assertEqual((True, '', 1_349_144), (fin.valid, fin.warning, fin.effectiveAmount.satsInt))

    async def test_max_while_only_a_sweep_is_on_its_way(self):
        w, qw, _net = await self.funded()
        foreign, _qw, _net = await self.funded(FOREIGN_KEY)
        sweep = self.pay(foreign, w.get_receiving_addresses()[3], '!')
        self.sending(w, sweep)
        self.accepted(w, sweep)
        self.assertEqual(1, len(w._txs_accepted))
        fin = self.window(qw, sat='!')
        self.assertEqual((True, '', 999_780), (fin.valid, fin.warning, fin.effectiveAmount.satsInt))
        page = self.page(qw, self.on_chain(place(0x47), '!'))
        page.amountOverride.isMax = True
        page.updateMaxAmount()
        await self.until(lambda: not page._updating_max, 'the estimate of Max')
        self.assertEqual((True, 999_780), (page.canPay, page.amountOverride.satsInt))


class TestACoSigner(_Waiting):

    async def multisig(self):
        """2 of 2, one key here; two coins of 1 000 000"""
        k1 = keystore.from_seed(CO_SIGNER, passphrase='', for_multisig=True)
        k2 = keystore.from_master_key(keystore.from_seed(CO_SIGNER, passphrase='second', for_multisig=True).get_master_public_key())
        w = WalletIntegrityHelper.create_multisig_wallet([k1, k2], '2of2', gap_limit=2, gap_limit_for_change=1, config=self.config)
        w.start_network(None)
        await self.synced(w, True)
        for i, n in enumerate(('61', '62')):
            receive_incoming_tx(w, n, [(w.get_receiving_addresses()[i], 1_000_000)])
        qw = QEWallet.getOrCreateInstanceFor(w)
        self.addCleanup(QEWallet._QEWallet__instances.pop, w, None)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        self.auth = []
        qw.authRequired.connect(lambda method, message: self.auth.append(method))
        return w, qw

    def rival(self, w, coins):
        """what the other device made of the same coin"""
        return w.make_unsigned_transaction(
            coins=[c for c in w.get_utxos() if c.prevout in coins], fee_policy=FixedFeePolicy(500),
            outputs=[PartialTxOutput.from_address_and_value(place(0x42), 900_000)])

    def heard(self, w, tx):
        with mock.patch.object(w.adb, '_verify_new_inputs', lambda *a, **k: None):   # (it is not signed here)
            self.hear(w, tx)

    async def test_both_doors(self):
        for door in ('sign', 'saveOrShow'):
            for taken, says in (('held', HELD), ('spent', 'It conflicts with current history.'), ('frozen', None), ('free', None)):
                with self.subTest(door=door, coin=taken):
                    w, qw = await self.multisig()
                    fin = self.window(qw, sends=False)
                    made, coins = fin._tx, coins_of(fin._tx)
                    said, done = [], []
                    fin.signError.connect(said.append)
                    fin.finished.connect(lambda *a: done.append(a))
                    if taken == 'held':
                        self.sending(w, self.rival(w, coins))
                    elif taken == 'spent':
                        self.heard(w, self.rival(w, coins))
                    elif taken == 'frozen':
                        w.set_frozen_state_of_coins([c.to_str() for c in coins], True)
                    await self.settle()
                    self.assertIs(made, fin._tx)
                    getattr(fin, door)()
                    asked = len(self.auth)
                    if asked:
                        qw.authProceed()
                    if says:
                        self.assertEqual(([says], [], 0, None), (said, done, asked, w.db.get_transaction(made.txid())))
                    else:
                        self.assertEqual(([], 1, int(door == 'sign')), (said, len(done), asked))

    async def test_what_is_exported_is_what_was_signed(self):
        """the coin is spent by the other device while «Sign?» is open: the window does not change its transaction under it"""
        w, qw = await self.multisig()
        fin = self.window(qw, sends=False)
        made, exported = fin._tx, []
        fin.finished.connect(lambda *_a: exported.append(tx_from_any(fin.getSerializedTx()[0])))
        fin.sign()
        self.heard(w, self.rival(w, coins_of(made)))
        await self.settle()
        qw.authProceed()
        self.assertEqual([(made.txid(), 1)], [(tx.txid(), signatures(tx)) for tx in exported])


class TestThePage(_Waiting):

    async def test_a_neighbour_page_of_a_refused_payment(self):
        """a Lightning page stands open while its address is paid from an on-chain page: off, and on again"""
        w, qw, _net = await self.funded()
        w.save_invoice(self.on_chain(place(0x42), 50_000))
        page = self.page(qw, self.lightning(place(0x42), 50_000))
        tx, seen = self.pay(w, place(0x42), 50_000), []
        for do in (self.sending, self.ended, self.sending, self.accepted, self.hear):
            do(w, tx)
            await self.settle()
            seen.append((page.canPay, page.status, page.beingPaid))
        self.assertEqual([(False, PR_BROADCASTING, True), (True, PR_UNPAID, False), (False, PR_BROADCASTING, True),
                          (False, PR_BROADCAST, True), (False, PR_UNCONFIRMED, True)], seen)
        self.assertEqual([PR_BROADCASTING, PR_UNPAID, PR_BROADCASTING, PR_BROADCAST, PR_UNCONFIRMED], page.told)

    async def test_a_failed_payment_keeps_its_line(self):
        w, qw, _net = await self.funded()
        page = self.page(qw, self.lightning(place(0x42), 50_000))
        with mock.patch.object(w, 'get_invoice_status', lambda _inv: PR_FAILED):
            page.updateStatusString()
            page.set_userinfo('Payment failed: no route', QEInvoice.UserinfoStatus.Error)
            self.sending(w, self.pay(w, place(0x43), 10_000))
            await self.settle()
            self.assertEqual('Payment failed: no route', page.userinfo)

    async def test_the_flag_follows_the_status_that_is_told(self):
        """on at «being paid» of any kind, off at «can be paid»; any other status leaves it: of an address used before the wallet
        says «waiting for confirmation» or «paid» about another payment"""
        _w, qw, _net = await self.funded()
        page = self.page(qw, self.on_chain(place(0x42), 50_000))
        seen = []
        for status in (PR_UNCONFIRMED, PR_PAID, PR_BROADCASTING, PR_UNCONFIRMED, PR_PAID, PR_UNPAID, PR_BROADCAST, PR_FAILED,
                       PR_INFLIGHT, PR_FAILED, PR_ROUTING):
            page._note_being_paid(status)
            seen.append(page.beingPaid)
        self.assertEqual([False, False, True, True, True, False, True, False, True, False, True], seen)

    async def test_the_status_the_event_carries(self):
        """«being sent» is told after the wallet has heard of the transaction already: the flag is on all the same"""
        w, qw, _net = await self.funded()
        invoice = self.on_chain(place(0x42), 50_000)
        w.save_invoice(invoice)
        page = self.page(qw, invoice)
        page.key = invoice.get_id()
        tx, late = self.pay(w, place(0x42), 50_000), []
        with mock.patch.object(util, 'trigger_callback', lambda *a: late.append(a)):
            self.sending(w, tx)
        self.hear(w, tx)
        await self.settle()
        self.assertEqual((PR_UNCONFIRMED, False), (page.status, page.beingPaid))   # (it may be another payment's)
        for event in late:
            util.trigger_callback(*event)
        await self.settle()
        self.assertEqual((PR_UNCONFIRMED, True), (page.status, page.beingPaid))

    async def test_sending_elsewhere_is_taken_back(self):
        _w, qw, _net = await self.funded()
        page = self.page(qw, self.on_chain(place(0x42), 50_000))
        page.setSendingElsewhere(True)
        qw.balanceChanged.emit()
        self.assertTrue(page.beingPaid)
        page.setSendingElsewhere(False)
        self.assertFalse(page.beingPaid)

    async def test_an_estimate_of_max_under_a_change(self):
        """the money changes while the estimate runs: it is made again, also when it raised"""
        for raises in (False, True):
            with self.subTest(raises=raises):
                w, qw, _net = await self.funded()
                page = self.page(qw, self.on_chain(place(0x47), '!'))
                page.amountOverride.isMax = True
                go, runs, real = threading.Event(), [], qw.determine_max

                def determine_max(**kw):
                    runs.append(1)
                    if len(runs) == 1:
                        go.wait(10)
                        if raises:
                            raise ValueError('boom')
                        return 5, None   # of the money before
                    return real(**kw)
                with mock.patch.object(qw, 'determine_max', determine_max), mock.patch.object(threading, 'excepthook', lambda _a: None):
                    page.updateMaxAmount()
                    await self.until(lambda: runs, 'the estimate')
                    qw.balanceChanged.emit()
                    go.set()
                    await self.until(lambda: len(runs) == 2 and not page._updating_max, 'the second estimate')
                    await self.settle()
                self.assertEqual(([1, 1], True, 999_780), (runs, page.amountOverride.isMax, page.amountOverride.satsInt))

    async def test_the_wallet_is_closed_while_an_estimate_of_max_runs(self):
        """as Daemon.currentWallet then goes from the page (None): the end of the estimate finds no wallet to ask"""
        for meanwhile in ('a payment is sent', 'the money changes', 'nothing'):
            with self.subTest(meanwhile):
                w, qw, _net = await self.funded()
                page = self.page(qw, self.on_chain(place(0x47), '!'))
                page.amountOverride.isMax = True
                go, runs, landed, raised = threading.Event(), [], [], []
                end = QEInvoice._on_max_estimated

                def determine_max(**_kw):
                    runs.append(1)
                    go.wait(10)
                    return 999_780, None

                def lands(page_, *args):
                    landed.append(1)
                    return end(page_, *args)
                with mock.patch.object(qw, 'determine_max', determine_max), \
                        mock.patch.object(QEInvoice, '_on_max_estimated', lands), \
                        mock.patch.object(sys, 'excepthook', lambda *a: raised.append(a[0].__name__)), \
                        mock.patch.object(threading, 'excepthook', lambda a: raised.append(a.exc_type.__name__)):
                    page.updateMaxAmount()
                    await self.until(lambda: runs, 'the estimate')
                    if meanwhile == 'a payment is sent':
                        self.sending(w, self.pay(w, place(0x42), 50_000))
                        await self.settle()
                    elif meanwhile == 'the money changes':
                        qw.balanceChanged.emit()
                    page.wallet = None
                    go.set()
                    await self.until(lambda: landed, 'the end of the estimate')
                    await self.settle()
                self.assertEqual(([], [1], [1]), (raised, runs, landed))
