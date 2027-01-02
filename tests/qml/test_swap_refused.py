"""Platurum (BR-836, track swap-refused, plan v3 + edits E1-E6 of its check): a normal swap (on-chain to Lightning) whose
funding transaction the network did not accept. While the swap window is open the same transaction is sent again, only
over a connection just checked and only while it is safe; the window says Success only when the network has the
transaction; otherwise the person is told that the swap most likely did not take place, and it ends as it always did.

Behaviour, with a REAL QESwapHelper over a REAL client SwapManager and a real wallet on the toy chain server
(tests/toyserver): the Electrum protocol, the interface and the swap manager's own request are real. Stand-ins: the swap
server (Transport: it answers createnormalswap as an honest server, keeps the preimage, and "pays" by putting the
held payment's HTLC set where lnpeer keeps it and calling the hold invoice callback as lnpeer does), the channel of that
set, and what the chain server answers to a broadcast. Expected values and texts are written here by hand from the plan
and its check. The headers of the toy server get the current time: with its own, the chain tip is always stale.

TestTheWindow (Qt offscreen, 360x640, the real SwapDialog.qml over a stand-in helper):
- Q1: while the wallet tries again there is no X, Escape does nothing and Cancel is there; when it ended the X is back;
- Q2: no part of the two texts, nor of any other row of the window's list, lies beyond the left or right edge of the
  window, and the list scrolls to their end: with «Choose swap provider» shown, in English and in the longest
  translations of the catalog;
- Q3: a list that is scrolled shows the last text from its beginning also when the text comes after the state and
  `resending` (in the app Qt has a thread of its own, and reads them late), but not while a finger lies on the list: on the
  text, on a row of amounts, on the margin beside them.

TestTheFirstSend: the first send of the window obeys, before each attempt, the conditions of the later ones.

TestAnErrorAboutTheInvoice: the server answers the wallet's invoice with an error: the swap ends, unless its funding has begun.

TestTheThreadOfTheRows: the real helper; the state set from another thread, as a swap that fails on the asyncio thread does.

TestFromOkOn: Qt and asyncio in a thread each, as in the app: from Ok on nothing changes what is sent, and it is sent once. The
real helper and the real arithmetic of SwapManager; the wallet and the provider are stand-ins (Terms).

TestTheRealWindow (swap_refused_scene.py): the real window over the real helper and swap manager of TestARefusedFunding.
"""
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
import types
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from aiorpcx import RPCError, ignore_after
from electrum_ecc import ECPrivkey
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication

from electrum import blockchain, network, util, wallet
from electrum.crypto import sha256
from electrum.bitcoin import DummyAddress, script_to_p2wsh
from electrum.gui.qml import qeswaphelper
from electrum.gui.qml.qeswaphelper import QESwapHelper
from electrum.gui.qml.qewallet import QEWallet
from electrum.interface import Interface, RequestTimedOut, ServerAddr
from electrum.lnonion import OnionRoutingFailure
from electrum.lnutil import RECEIVED, ReceivedMPPHtlc, ReceivedMPPStatus, RecvMPPResolution, UpdateAddHtlc
from electrum.submarine_swaps import SwapFees, SwapManager, SwapServerError, SwapServerTransport, _construct_swap_scriptcode
from electrum.transaction import PartialTxOutput, Transaction
from electrum.fee_policy import FeePolicy

from ..i18n_fixtures import TOOL
from ..test_submarine_swaps import random_address
from ..test_swap_wait_core import _SwapCase
from ..toyserver.toyserver import ToyServerSession
from .qt_util import create_qcoreapplication
from .test_qml_swipe_sliders import ROOT, run

T = ('Performing swap...\n\n'
     'The network has not accepted the transaction yet. The wallet keeps trying while this window is open. Do not keep '
     'the app closed for more than a day: if the swap goes through meanwhile, you could lose the swap amount.')
E = ('The network has not accepted the transaction. Most likely the swap did not take place, and your coins are still in '
     'the wallet. If the transaction does get through, the swap goes on as usual. Open the app again in a day or two and '
     'leave it open for a few minutes: until then your channel may receive less. Otherwise the server may close your '
     'channel, and you would lose the amount of a swap that did get through.')
READY, STARTED, FAILED, SUCCESS, CANCELLED = 3, 4, 5, 6, 7  # QESwapHelper.State, as SwapDialog.qml reads it
ONCHAIN, LIGHTNING = 100_000, 99_000
LOCKTIME = 70  # blocks from the request to the swap's locktime, chosen by the server
CHANNEL = b'\x01' * 32


class Transport(SwapServerTransport):
    """an honest swap server"""

    def __init__(self, case):
        super().__init__(config=case.alice.config, sm=case.sm)
        self.case = case
        self.is_connected.set()

    async def send_request_to_server(self, method, request_data):
        case = self.case
        if method == 'createnormalswap':
            case.preimage = os.urandom(32)
            case.server_privkey = os.urandom(32)
            case.locktime = case.server.cur_height + LOCKTIME
            script = _construct_swap_scriptcode(
                payment_hash=sha256(case.preimage), locktime=case.locktime,
                refund_pubkey=bytes.fromhex(request_data['refundPublicKey']),
                claim_pubkey=ECPrivkey(case.server_privkey).get_public_key_bytes(compressed=True))
            return {'preimageHash': sha256(case.preimage).hex(), 'expectedAmount': ONCHAIN,
                    'timeoutBlockHeight': case.locktime, 'address': script_to_p2wsh(script), 'redeemScript': script.hex()}
        assert method == 'addswapinvoice', method
        await case.before_the_payment()
        case.payment_arrives(sha256(case.preimage))
        return {}


class RefusedFundingCase(_SwapCase):
    """the scene, without cells"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)   # (one held by a cell went amid another file's cells, with their objects)

    async def asyncSetUp(self):
        now = int(time.time())
        self.header_time = lambda: now
        serialize = blockchain.serialize_header

        def with_time(header):
            if header['timestamp'] == 1_500_000_000:  # the toy server's constant
                header = dict(header, timestamp=int(self.header_time()))
            return serialize(header)
        self.patch(blockchain, 'serialize_header', with_time)
        self.sent = []  # (height, the connection's name, raw tx) of each broadcast that reached the chain server
        self.answer = self.refuse
        accept = ToyServerSession._handle_transaction_broadcast

        async def on_broadcast(session, raw_tx):
            self.sent.append((self.server.cur_height, session.client_name, raw_tx))
            return await self.answer(session, lambda: accept(session, raw_tx))
        self.patch(ToyServerSession, '_handle_transaction_broadcast', on_broadcast)
        await super().asyncSetUp()
        self.net = self.alice.network
        self.connections = [self.net.interface]
        self.sm.RESEND_POLL_SEC = 0.01
        self.sm.update_pairs(SwapFees(percentage=0, mining_fee=0, min_amount=1, max_forward=10**8, max_reverse=10**8))
        self.sm.is_initialized.set()
        self.channel = SimpleNamespace(is_open=lambda: True)
        self.patch(self.lnw, 'get_channel_by_id', lambda channel_id: self.channel if channel_id == CHANNEL else None)
        self.looks = 0  # how many times the loop asked whether it may send again
        may = self.sm._may_resend_funding

        def counted(*args):
            self.looks += 1
            return may(*args)
        self.sm._may_resend_funding = counted
        self.coins = self.spendable()

    async def asyncTearDown(self):
        for interface in self.connections:  # the toy server does not end while a connection it does not list is open
            await interface.close()  # the main one too: in a red cell a swap that still runs may take it out of the network
        await super().asyncTearDown()

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def until(self, predicate):
        """wait_until as a hang guard only: when the time is up the cell goes on, and its next assertion shows the state"""
        try:
            await self.wait_until(predicate, timeout=10)
        except TimeoutError:
            pass

    # --- the answers of the chain server ---

    async def refuse(self, session, accept):
        raise RPCError(1, 'min relay fee not met')

    async def accept(self, session, accept):
        return await accept()

    async def silent(self, session, accept):
        await asyncio.sleep(1000)

    async def drop(self, session, accept):
        session.transport._asyncio_transport.abort()
        await asyncio.sleep(1000)

    def held(self, answer):
        """from now on the chain server keeps its answer back until the returned event is set"""
        gate = asyncio.Event()

        async def answer_later(session, accept):
            await gate.wait()
            return await answer(session, accept)
        self.answer = answer_later
        return gate

    def requests_time_out_when_told(self):
        """a broadcast on the main connection from now on ends when the returned event is set, by a timeout: the moment is the
        cell's"""
        old, dead = self.net.interface, asyncio.Event()
        send_request = old.session.send_request

        async def times_out(method, *args, **kwargs):
            if method != 'blockchain.transaction.broadcast':
                return await send_request(method, *args, **kwargs)
            request = asyncio.create_task(send_request(method, *args, **kwargs))
            await dead.wait()
            request.cancel()
            raise RequestTimedOut()
        old.session.send_request = times_out
        return dead

    async def frozen_for_days(self, dead):
        """450 blocks that the main connection does not hear of; then its request times out, and there is a new one"""
        self.server.sessions.discard(self.server.get_session_by_name('alice'))
        for _ in range(450):
            await self.server.mine_block()
        self.answer = self.accept
        self.net.interface = await self.new_connection('second')
        dead.set()

    def over_the_real_network_method(self):
        self.net.default_server_changed_event = asyncio.Event()
        self.net.get_network_timeout_seconds = lambda request_type=None: 10  # (asked without a type for many headers)
        self.net.broadcast_transaction = types.MethodType(network.Network.broadcast_transaction, self.net)

    def spend_the_coin(self):
        """another transaction of the wallet, known to it only"""
        other = self.wallet.make_unsigned_transaction(
            outputs=[PartialTxOutput.from_address_and_value(random_address(), 50_000)], fee_policy=FeePolicy('feerate:5000'))
        self.wallet.sign_transaction(other, None)
        self.assertTrue(self.wallet.adb.add_transaction(other))

    # --- the swap ---

    async def before_the_payment(self):
        """between the wallet's invoice and the server's payment"""

    def put_the_payment(self, payment_hash, resolution=RecvMPPResolution.SETTLING):
        htlc = UpdateAddHtlc(amount_msat=LIGHTNING * 1000, payment_hash=payment_hash,
                             cltv_abs=self.server.cur_height + 432, htlc_id=0)
        self.payment_key = self.lnw._get_payment_key(payment_hash).hex()
        self.lnw.received_mpp_htlcs[self.payment_key] = ReceivedMPPStatus(
            resolution=resolution, htlcs=frozenset({ReceivedMPPHtlc(channel_id=CHANNEL, htlc=htlc, unprocessed_onion='00')}))

    def payment_arrives(self, payment_hash):
        self.put_the_payment(payment_hash)
        self.callback = asyncio.create_task(self.lnw.hold_invoice_callbacks[payment_hash](payment_hash))

    def start(self):
        """the person confirmed the swap in the window"""
        helper = QESwapHelper()
        helper._wallet = SimpleNamespace(wallet=self.wallet, password=None)
        helper.swap_transport = Transport(self)
        helper.requestTxUpdate.disconnect()  # after Failed it starts the timer of the rows, which a later cell would fire
        helper._tx = self.wallet.make_unsigned_transaction(  # the one of the rows
            coins=self.wallet.get_spendable_coins(), fee_policy=FeePolicy('eta:2'),
            outputs=[PartialTxOutput.from_address_and_value(DummyAddress.SWAP, ONCHAIN)])
        self.watch(helper)
        helper.do_normal_swap(LIGHTNING, ONCHAIN)

    def watch(self, helper):
        self.helper = helper
        helper._logger = mock.Mock()
        self.states = []
        helper.stateChanged.connect(lambda: self.states.append(int(helper.state)))

    async def start_and_be_refused(self):
        self.start()
        await self.until(lambda: self.helper.userinfo == T)
        self.assertEqual(([STARTED], T), (self.states, self.helper.userinfo))
        self.assertEqual((True, True), (self.helper.resending, self.helper.canCancel))
        self.assertEqual(1, len(self.sent))

    async def assert_ended(self, states, userinfo):
        """the coroutine of the window ended, and this is what the person sees"""
        await self.until(lambda: self.helper._swap is None and self.states not in ([], [STARTED]))
        self.assertEqual((states, userinfo), (self.states, self.helper.userinfo))
        self.assertEqual((False, False), (self.helper.resending, self.helper.canCancel))
        self.assertEqual([], self.helper._logger.error.call_args_list)

    async def assert_success(self):
        await self.assert_ended([STARTED, SUCCESS], 'Success!')

    async def assert_unknown(self):
        await self.assert_ended([STARTED, CANCELLED], E)

    async def looked(self, times=3):
        """the loop looked again that many times from now on"""
        wanted = self.looks + times
        await self.until(lambda: self.looks >= wanted)

    @property
    def swap(self):
        return self.sm.get_swap(sha256(self.preimage))

    def heights(self):
        """blocks from the locktime at which each send reached the server"""
        return [self.locktime - height for height, _name, _raw in self.sent]

    def names(self):
        return [name for _height, name, _raw in self.sent]

    def payment(self):
        return self.lnw.received_mpp_htlcs[self.payment_key].resolution.name

    def left(self):
        """what the wallet still has of the swap"""
        payment_hash, stored = sha256(self.preimage), self.wallet.db.get_dict('submarine_swaps')
        return [what for what, there in dict(
            callback=payment_hash in self.lnw.hold_invoice_callbacks, stored=payment_hash.hex() in stored,
            swap=self.swap is not None, address=len(self.sm._swaps_by_lockup_address) > 0,
            payment=self.lnw.get_payment_info(payment_hash, direction=RECEIVED) is not None,
            awaited=self.lnw.pending_client_swaps() != (0, 0)).items() if there]

    def spendable(self):
        return sum(coin.value_sats() for coin in self.wallet.get_spendable_coins())

    async def new_connection(self, name):
        interface = Interface(network=self.net, server=ServerAddr(host='127.0.0.1', port=self.server.server_port, protocol='t'))
        interface.client_name = lambda: name
        await interface.ready
        self.connections.append(interface)
        await self.until(lambda: interface._blockchain.height() == self.server.cur_height == interface.tip)
        return interface

    def lose_the_main_connection(self):
        """as after every disconnect: Network.interface is None, and the chain is that of the last connection"""
        self.net._blockchain = self.net.interface._blockchain
        self.net.blockchain = types.MethodType(network.Network.blockchain, self.net)
        self.net.default_server = None
        self.net.interface = None


def logged(logs):
    """(message, the class of the error whose traceback is in the log)"""
    return [(record.getMessage(), record.exc_info[0] if record.exc_info else None) for record in logs.records]


class TestARefusedFunding(RefusedFundingCase):

    # --- sent again ---

    async def test_w1_refused_and_accepted_at_the_next_block(self):
        await self.start_and_be_refused()
        self.answer = self.accept
        await self.mine_blocks(1)
        await self.assert_success()
        self.assertEqual([70, 69], self.heights())
        self.assertEqual(self.sent[0][2], self.sent[1][2])  # the same bytes
        await self.until(lambda: self.adb_funding() == [Transaction(self.sent[0][2]).txid()])
        self.assertEqual('SETTLING', self.payment())

    def adb_funding(self):
        return [prevout.txid.hex() for prevout in self.wallet.adb.get_addr_outputs(self.swap.lockup_address)]

    async def test_w2_a_dropped_connection_and_the_next_one_at_the_same_height(self):
        self.answer = self.drop
        with self.assertLogs(self.sm.logger.name, level='ERROR') as logs:
            await self.start_and_be_refused()
        self.assertEqual([('failed to broadcast swap funding transaction: CancelledError()', None)], logged(logs))
        self.answer = self.accept
        self.net.interface = await self.new_connection('second')
        await self.assert_success()
        self.assertEqual(([70, 70], ['alice', 'second']), (self.heights(), self.names()))

    async def test_w2_no_connection_at_all_and_then_a_new_one(self):
        await self.start_and_be_refused()
        self.answer = self.accept
        self.lose_the_main_connection()
        await self.looked()
        self.assertEqual(([70], [STARTED], T), (self.heights(), self.states, self.helper.userinfo))
        self.net.interface = await self.new_connection('second')
        await self.assert_success()
        self.assertEqual(([70, 70], ['alice', 'second']), (self.heights(), self.names()))

    async def test_w2_offline_from_the_start(self):
        """over the real wrapper of Network.broadcast_transaction: it waits ten times for a connection, then gives up"""
        self.net.default_server_changed_event = asyncio.Event()
        self.net.broadcast_transaction = types.MethodType(network.Network.broadcast_transaction, self.net)
        self.patch(network, 'ignore_after', lambda _seconds: ignore_after(0.01))  # not the cell's time
        payment_arrives = self.payment_arrives

        def arrives_offline(payment_hash):
            self.lose_the_main_connection()
            payment_arrives(payment_hash)
        self.payment_arrives = arrives_offline
        self.answer = self.accept
        with self.assertLogs(self.sm.logger.name, level='ERROR') as logs:
            self.start()
            await self.until(lambda: self.helper.userinfo == T)
            await self.looked()
        self.assertEqual([("failed to broadcast swap funding transaction: "
                           "BestEffortRequestFailed('cannot establish a connection... gave up.')", None)], logged(logs))
        self.assertEqual(([], [STARTED], T), (self.sent, self.states, self.helper.userinfo))
        self.net.interface = await self.new_connection('second')
        await self.assert_success()
        self.assertEqual(([70], ['second']), (self.heights(), self.names()))

    async def test_w3_a_server_that_never_answers_gets_one_send_per_height(self):
        self.answer = self.silent
        self.net.get_network_timeout_seconds = lambda request_type: 0.2
        with self.assertLogs(self.sm.logger.name, level='ERROR') as logs:
            await self.start_and_be_refused()
            for count in (2, 3):
                await self.mine_blocks(1)
                await self.until(lambda: len(self.sent) == count and self.swap._funding_send.done())
                await self.looked()
        self.assertEqual([None] * 3, [traceback for _message, traceback in logged(logs)])
        self.assertEqual(([70, 69, 68], ['alice'] * 3), (self.heights(), self.names()))
        self.assertEqual((STARTED, T), (self.helper.state, self.helper.userinfo))

    async def test_w4_a_resend_that_raises_does_not_stop_the_next(self):
        interface = self.net.interface
        send, calls = interface.broadcast_transaction, []

        async def broadcast(tx, **kwargs):
            calls.append(self.locktime - self.server.cur_height)
            if len(calls) == 2:
                raise RuntimeError('a defect')
            await send(tx, **kwargs)
        interface.broadcast_transaction = broadcast
        with self.assertLogs(self.sm.logger.name, level='ERROR') as logs:
            await self.start_and_be_refused()
            self.answer = self.accept
            await self.mine_blocks(1)
            await self.until(lambda: len(calls) == 2)
            await self.looked()
        # the server's refusal, then the defect: only that one with its traceback
        self.assertEqual([None, RuntimeError], [traceback for _message, traceback in logged(logs)])
        self.assertEqual((STARTED, T), (self.helper.state, self.helper.userinfo))
        await self.mine_blocks(1)
        await self.assert_success()
        self.assertEqual([70, 69, 68], calls)

    # --- not sent again when it is not safe ---

    async def test_w5_the_last_send_is_41_blocks_before_the_locktime(self):
        await self.start_and_be_refused()
        for count in range(2, 31):
            await self.mine_blocks(1)
            await self.until(lambda: len(self.sent) == count)
        self.assertEqual([STARTED], self.states)
        await self.mine_blocks(1)
        await self.assert_unknown()
        self.assertEqual(list(range(70, 40, -1)), self.heights())
        self.assertEqual('SETTLING', self.payment())

    async def test_w5_the_servers_tip_is_known_before_our_headers(self):
        """the state between the two halves of interface.py's new tip, put in by hand: the tip is known, the headers are
        not here yet"""
        await self.start_and_be_refused()
        self.net.interface.tip += 450
        self.assertEqual(70, self.locktime - self.net.get_local_height())
        await self.assert_unknown()
        self.assertEqual([70], self.heights())

    async def test_w5_the_main_connection_is_behind_the_headers_of_another_one(self):
        """30 blocks came over a connection that is not the main one any more; the new main one still shows the old tip. (No
        main connection in between: while headers come one by one the wallet may send at the height it knows by then)"""
        self.net.get_network_timeout_seconds = lambda request_type=None: 10  # (asked without a type for many headers)
        lagging = await self.new_connection('lagging')
        await self.start_and_be_refused()
        self.server.sessions.discard(self.server.get_session_by_name('lagging'))  # it hears of no block from here on
        self.answer = self.accept
        self.lose_the_main_connection()
        await self.mine_blocks(30)
        self.net.interface = lagging
        self.assertEqual((40, 70), (self.locktime - self.net.get_local_height(), self.locktime - lagging.tip))
        await self.assert_unknown()
        self.assertEqual(([70], ['alice']), (self.heights(), self.names()))

    async def test_w5_a_resend_never_moves_to_a_connection_that_was_not_checked(self):
        """the app was frozen for days with a resend under way: the old connection is dead, the request on it times out, and
        there is a new one. Over the real Network method. The moment of the timeout is the cell's"""
        self.over_the_real_network_method()
        await self.start_and_be_refused()
        old, dead = self.net.interface, self.requests_time_out_when_told()
        self.answer = self.silent
        await self.mine_blocks(1)
        await self.until(lambda: len(self.sent) == 2)
        await self.frozen_for_days(dead)
        try:
            await self.assert_unknown()
            self.assertEqual(([70, 69], ['alice', 'alice']), (self.heights(), self.names()))
        finally:
            await old.close()  # the toy server does not end while a connection it does not list is open

    async def test_w5_a_stale_tip_waits_for_a_fresh_one(self):
        await self.start_and_be_refused()
        self.answer = self.accept
        self.header_time = lambda: time.time() - 9 * 3600
        await self.mine_blocks(1)
        await self.looked()
        self.assertEqual(([70], STARTED, T), (self.heights(), self.helper.state, self.helper.userinfo))
        self.header_time = time.time
        await self.mine_blocks(1)
        await self.assert_success()
        self.assertEqual([70, 68], self.heights())

    async def test_w6_the_channel_is_not_open(self):
        await self.start_and_be_refused()
        self.answer = self.accept
        self.channel = SimpleNamespace(is_open=lambda: False)
        await self.assert_unknown()
        await self.mine_blocks(1)
        self.assertEqual([70], self.heights())

    async def test_w6_the_payment_is_not_held_any_more(self):
        for gone in ('failed', 'removed'):
            with self.subTest(gone):
                self.sent.clear()
                self.answer = self.refuse
                await self.start_and_be_refused()
                self.answer = self.accept
                if gone == 'failed':  # it is being given back
                    self.lnw.set_mpp_resolution(self.payment_key, RecvMPPResolution.FAILED)
                else:
                    del self.lnw.received_mpp_htlcs[self.payment_key]
                await self.assert_unknown()
                await self.mine_blocks(1)
                self.assertEqual([70], self.heights())

    async def test_w6_another_tx_of_the_wallet_spends_the_coin(self):
        await self.start_and_be_refused()
        self.answer = self.accept
        other = self.wallet.make_unsigned_transaction(
            outputs=[PartialTxOutput.from_address_and_value(random_address(), 50_000)], fee_policy=FeePolicy('feerate:5000'))
        self.wallet.sign_transaction(other, None)
        self.assertTrue(self.wallet.adb.add_transaction(other))
        await self.assert_unknown()
        await self.mine_blocks(1)
        self.assertEqual([70], self.heights())
        self.assertIsNotNone(self.wallet.db.get_transaction(other.txid()))

    # --- the server answered an error, but the transaction went out ---

    async def test_w7_an_error_and_the_wallet_sees_the_tx_itself(self):
        async def accept_and_say_no(session, accept):
            await accept()
            raise RPCError(1, 'rejected')
        self.answer = accept_and_say_no
        self.start()
        await self.assert_success()
        self.assertEqual([70], self.heights())
        self.assertFalse(self.swap._funding_accepted)  # no server said so
        self.assertEqual('SETTLING', self.payment())

    async def test_w7_an_error_and_the_tx_is_mined_after_the_window_gave_up(self):
        await self.start_and_be_refused()
        self.helper.cancelNormalSwap()
        await self.assert_unknown()
        swap = self.swap
        await self.server.mine_block(extra_txs=[Transaction(self.sent[0][2])])
        await self.sync()
        self.assertEqual('SETTLING', self.payment())
        await self.preimage_found(swap)  # the server claims, the wallet learns the preimage: it can take the payment
        self.assertEqual(self.preimage, self.lnw.get_preimage(sha256(self.preimage)))
        self.assertEqual('SETTLING', self.payment())  # with the preimage known, lnpeer settles it

    # --- Cancel, and the window gone ---

    async def test_w8_cancel_while_the_wallet_tries_again(self):
        await self.start_and_be_refused()
        self.answer = self.accept
        self.helper.cancelNormalSwap()
        await self.assert_unknown()
        await self.mine_blocks(69)
        self.assertEqual(([70], 'SETTLING'), (self.heights(), self.payment()))
        await self.mine_blocks(1)
        await self.until(lambda: self.payment() == 'FAILED')  # given back at the locktime, as always
        self.assertEqual(([70], 'FAILED', self.coins), (self.heights(), self.payment(), self.spendable()))

    async def cancel_during_the_first_send(self, answer):
        gate = asyncio.Event()

        async def gated(session, accept):
            await gate.wait()
            return await answer(session, accept)
        self.answer = gated
        self.start()
        await self.until(lambda: len(self.sent) == 1)
        self.helper.cancelNormalSwap()
        await self.until(lambda: self.helper.resending)
        self.assertEqual(([STARTED], 'Performing swap...', True),
                         (self.states, self.helper.userinfo, self.helper.resending))
        gate.set()

    async def test_w8_cancel_during_the_first_send_that_is_then_refused(self):
        await self.cancel_during_the_first_send(self.refuse)
        await self.assert_unknown()
        await self.mine_blocks(2)
        self.assertEqual(([70], 0), (self.heights(), self.looks))

    async def test_w8_cancel_during_the_first_send_that_is_then_accepted(self):
        await self.cancel_during_the_first_send(self.accept)
        await self.assert_ended([STARTED, SUCCESS], 'Swap was already funded, refusing to cancel')
        self.assertEqual([70], self.heights())

    async def cancel_during_a_resend(self, answer):
        await self.start_and_be_refused()
        gate = self.held(answer)
        await self.mine_blocks(1)
        await self.until(lambda: len(self.sent) == 2)
        loop = self.helper._fut_htlc_wait
        self.helper.cancelNormalSwap()
        await self.until(loop.done)
        await asyncio.sleep(0.1)  # enough for a window that would not wait for the send
        self.assertEqual(([STARTED], T, True), (self.states, self.helper.userinfo, self.helper.resending))
        gate.set()

    async def test_w8_cancel_during_a_resend_that_is_then_refused(self):
        await self.cancel_during_a_resend(self.refuse)
        await self.assert_unknown()
        await self.mine_blocks(2)
        self.assertEqual([70, 69], self.heights())

    async def test_w8_cancel_during_a_resend_that_is_then_accepted(self):
        await self.cancel_during_a_resend(self.accept)
        await self.assert_ended([STARTED, SUCCESS], 'Swap was already funded, refusing to cancel')
        self.assertEqual([70, 69], self.heights())

    async def test_w8_cancelled_before_there_is_a_swap(self):
        async def cancelled(transport, method, request_data):
            raise asyncio.CancelledError()
        self.patch(Transport, 'send_request_to_server', cancelled)
        self.start()
        await self.assert_ended([STARTED, CANCELLED], 'Swap cancelled')
        self.assertEqual([], self.sent)

    async def test_w8_cancel_waits_for_a_silent_server_ten_seconds_at_most(self):
        wait, seen = self.sm.funding_send_ended, []

        async def ended(swap, *, timeout=None):
            seen.append(timeout)
            await wait(swap, timeout=0.05)  # not the cell's time: what the window asks for is read below
        self.sm.funding_send_ended = ended
        self.answer = self.silent
        self.start()
        await self.until(lambda: len(self.sent) == 1)
        self.helper.cancelNormalSwap()
        await self.assert_unknown()
        self.assertEqual(([10], False, 0), (seen, self.swap._funding_send.done(), self.looks))

    async def test_w9_the_window_is_destroyed_while_the_wallet_tries_again(self):
        await self.start_and_be_refused()
        task = self.helper._fut_htlc_wait
        self.answer = self.accept
        sip.delete(self.helper)
        await self.until(task.done)
        self.assertTrue(task.done() and not task.result())
        await self.mine_blocks(2)
        self.assertEqual(([70], [STARTED], 'SETTLING'), (self.heights(), self.states, self.payment()))

    async def test_w9_the_window_is_destroyed_during_the_first_send(self):
        gate = asyncio.Event()

        async def gated(session, accept):
            await gate.wait()
            raise RPCError(1, 'min relay fee not met')
        self.answer = gated
        self.start()
        await self.until(lambda: len(self.sent) == 1)
        sip.delete(self.helper)
        gate.set()
        await self.until(self.callback.done)
        self.answer = self.accept
        await self.mine_blocks(2)
        self.assertEqual(([70], 0, 'SETTLING'), (self.heights(), self.looks, self.payment()))

    async def test_w9_the_wallet_is_stopped(self):
        await self.start_and_be_refused()
        self.answer = self.accept
        await self.sm.stop()
        await self.assert_unknown()
        await self.mine_blocks(1)
        self.assertEqual([70], self.heights())

    async def test_w9_the_wallet_is_stopped_and_its_peers_do_not_end_in_time(self):
        """Abstract_Wallet.stop then gives up on its Lightning part, whose swap manager was not told yet"""
        async def never():
            await asyncio.sleep(1000)
        self.lnw.lnpeermgr.stop = never
        self.patch(wallet, 'ignore_after', lambda _seconds: ignore_after(0.1))  # not the cell's time
        await self.start_and_be_refused()
        self.answer = self.accept
        self.alice.wallets.remove(self.wallet)  # (stopped here, not by the end of the cell)
        await self.wallet.stop()
        self.assertFalse(self.sm._stopped)
        await self.server.mine_block()
        await self.assert_unknown()
        self.assertEqual([70], self.heights())

    # --- the rest ---

    async def test_w10_nothing_new_in_the_wallet(self):
        """read from the wallet's db in memory: what is not there cannot be in the file"""
        def stored():
            db = json.loads(self.wallet.db.dump())
            return sorted(db['transactions']), sorted(db['spent_outpoints']), len(self.wallet.get_full_history())
        before = stored()
        await self.start_and_be_refused()
        await self.mine_blocks(1)
        await self.until(lambda: len(self.sent) == 2)
        self.helper.cancelNormalSwap()
        await self.assert_unknown()
        self.assertEqual((before, self.coins), (stored(), self.spendable()))
        swap = json.loads(self.wallet.db.dump())['submarine_swaps'][sha256(self.preimage).hex()]
        self.assertEqual({'is_reverse', 'locktime', 'onchain_amount', 'lightning_amount', 'redeem_script', 'preimage',
                          'prepay_hash', 'privkey', 'lockup_address', 'claim_to_output', 'funding_txid', 'spending_txid',
                          'is_redeemed'}, set(swap))

    async def test_w11_accepted_at_once(self):
        self.answer = self.accept
        self.start()
        said, resending = [], []
        self.helper.userinfoChanged.connect(lambda: said.append(self.helper.userinfo))
        self.helper.resendingChanged.connect(lambda: resending.append(self.helper.resending))
        await self.assert_success()
        self.assertEqual((['Performing swap...', 'Success!'], [], [70], 0), (said, resending, self.heights(), self.looks))

    async def test_w12_the_invoice_expires_during_the_first_send(self):
        """nothing is sent, and nothing is said, before the first send ended"""
        gate = asyncio.Event()

        async def gated(session, accept):
            await gate.wait()
            return await accept()
        self.answer = gated
        later = time.time() + 298.5  # the hold invoice lives 300 s
        with mock.patch('electrum.submarine_swaps.now', lambda: later):
            self.start()
            await self.until(lambda: self.helper.resending)
        self.assertEqual(('Performing swap...', True, 1, 0),
                         (self.helper.userinfo, self.helper.resending, len(self.sent), self.looks))
        gate.set()
        await self.assert_success()
        self.assertEqual([70], self.heights())


class TestTheFirstSend(RefusedFundingCase):
    """over the real Network.broadcast_transaction, which goes on over another connection by itself"""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.over_the_real_network_method()
        self.said = []

    def watch(self, helper):
        super().watch(helper)
        helper.userinfoChanged.connect(lambda: self.said.append(helper.userinfo))

    async def started_without_a_connection(self, blocks):
        """the payment comes while there is none; that many blocks later there is one"""
        self.patch(network, 'ignore_after', lambda _seconds: ignore_after(10))  # the wait for a connection: the cell ends it

        async def lose():
            self.lose_the_main_connection()
        self.before_the_payment = lose
        self.answer = self.accept
        self.callback = None
        self.start()
        await self.until(lambda: self.callback is not None and self.swap._funding_send is not None)
        for _ in range(blocks):
            await self.server.mine_block()
        self.net.interface = await self.new_connection('second')
        self.net.default_server_changed_event.set()

    async def test_f1_frozen_during_the_request(self):
        old, dead = self.net.interface, self.requests_time_out_when_told()
        self.answer = self.silent
        self.start()
        await self.until(lambda: len(self.sent) == 1)
        await self.frozen_for_days(dead)
        try:
            await self.assert_unknown()
            self.assertEqual(([70], ['alice']), (self.heights(), self.names()))
        finally:
            await old.close()

    async def the_first_server_never_answers(self):
        """and the network has another one"""
        self.net.get_network_timeout_seconds = lambda request_type=None: 0.5
        second, old = await self.new_connection('second'), self.net.interface
        close = old.close

        async def close_and_go_on(**kwargs):  # what Network.connection_down does
            self.net.interface = second
            await close(**kwargs)
        old.close = close_and_go_on

        async def answer(session, accept):
            await (self.silent if session.client_name == 'alice' else self.accept)(session, accept)
            return Transaction(self.sent[-1][2]).txid()
        self.answer = answer

    async def test_f1_a_server_that_never_answers_and_the_next_one(self):
        await self.the_first_server_never_answers()
        self.start()
        await self.assert_success()
        self.assertEqual((['Performing swap...', 'Success!'], [70, 70], ['alice', 'second']),
                         (self.said, self.heights(), self.names()))

    async def test_f1_the_same_with_the_window_closed(self):
        await self.the_first_server_never_answers()
        self.start()
        await self.until(lambda: len(self.sent) == 1)
        sip.delete(self.helper)
        await self.until(self.callback.done)
        self.assertEqual(([70, 70], ['alice', 'second'], True), (self.heights(), self.names(), self.swap._funding_accepted))

    async def test_f1_the_conditions_are_those_of_the_attempt(self):
        """not of the moment the payment came"""
        await self.started_without_a_connection(35)
        await self.assert_unknown()
        self.assertEqual([], self.sent)

    async def test_f3_a_connection_comes_in_time(self):
        await self.started_without_a_connection(0)
        await self.assert_success()
        self.assertEqual((['Performing swap...', 'Success!'], [70], ['second']), (self.said, self.heights(), self.names()))

    async def payment_after(self, blocks):
        self.before_the_payment = lambda: self.mine_blocks(blocks)
        self.answer = self.accept
        self.start()

    async def test_f2_the_payment_comes_41_blocks_before_the_locktime(self):
        await self.payment_after(29)
        await self.assert_success()
        self.assertEqual([41], self.heights())

    async def test_f2_the_payment_comes_40_blocks_before_the_locktime(self):
        await self.payment_after(30)
        with self.assertLogs(self.sm.logger.name, level='ERROR') as logs:
            await self.assert_unknown()
        self.assertEqual(([], 'SETTLING'), (self.sent, self.payment()))
        self.assertEqual([("failed to broadcast swap funding transaction: "
                           "FundingNotSent('it must not be sent anymore')", None)], logged(logs))

    async def test_f3_a_stale_tip_waits_for_a_fresh_one(self):
        async def stale():
            self.header_time = lambda: time.time() - 9 * 3600
            await self.mine_blocks(1)
        self.before_the_payment = stale
        self.answer = self.accept
        self.start()
        await self.until(lambda: self.helper.userinfo == T)
        await self.looked()
        self.assertEqual(([], [STARTED], T), (self.sent, self.states, self.helper.userinfo))
        self.header_time = time.time
        await self.mine_blocks(1)
        await self.assert_success()
        self.assertEqual([68], self.heights())

    async def nothing_is_sent_after(self, change):
        async def before():
            change()
        self.before_the_payment = before
        self.answer = self.accept
        self.start()
        await self.assert_unknown()
        await self.mine_blocks(1)
        self.assertEqual([], self.sent)

    async def test_f4_the_channel_is_not_open(self):
        await self.nothing_is_sent_after(lambda: setattr(self, 'channel', SimpleNamespace(is_open=lambda: False)))

    async def test_f4_another_tx_of_the_wallet_spends_the_coin(self):
        await self.nothing_is_sent_after(self.spend_the_coin)

    async def test_f4_the_swap_manager_is_stopped(self):
        await self.nothing_is_sent_after(lambda: setattr(self.sm, '_stopped', True))

    async def test_f4_the_wallet_is_stopped(self):
        await self.nothing_is_sent_after(lambda: setattr(self.wallet, '_stopped', True))

    async def closed_before_the_payment(self, blocks):
        async def close():
            sip.delete(self.helper)
            await self.mine_blocks(blocks)
        self.before_the_payment = close
        self.answer = self.accept
        self.callback = None
        self.start()
        await self.until(lambda: self.callback is not None and self.callback.done())
        self.assertEqual((True, 'SETTLING'), (self.callback.done(), self.payment()))

    async def test_f5_the_window_is_closed_before_the_payment(self):
        await self.closed_before_the_payment(0)
        self.assertEqual(([70], True), (self.heights(), self.swap._funding_accepted))

    async def test_f5_the_window_is_closed_and_the_payment_comes_late(self):
        await self.closed_before_the_payment(30)
        self.assertEqual(([], False), (self.sent, self.swap._funding_accepted))


class TestTheTransactionOfTheRows(RefusedFundingCase):
    """what is sent is the transaction of the rows, or nothing"""

    async def nothing_is_asked_after(self, change, said):
        do_normal_swap = QESwapHelper.do_normal_swap

        def changed_before(helper, *amounts):
            change(helper)
            do_normal_swap(helper, *amounts)
        self.patch(QESwapHelper, 'do_normal_swap', changed_before)
        asked = []

        async def ask(_transport, method, _data):
            asked.append(method)
        self.patch(Transport, 'send_request_to_server', ask)
        self.start()
        await self.until(lambda: self.states == [STARTED, FAILED])
        self.assertEqual(([STARTED, FAILED], 'Error: fswap check failed: ' + said, []),
                         (self.states, self.helper.userinfo, asked))

    async def test_t1_a_coin_was_spent(self):
        await self.nothing_is_asked_after(lambda _helper: self.spend_the_coin(), 'a coin of the transaction cannot be spent any more')

    async def test_t2_the_transaction_of_the_whole_balance(self):
        """the one initSwapSliderRange makes to know the range"""
        await self.nothing_is_asked_after(lambda helper: helper.update_tx('!'), 'the transaction is not the one of the amount')

    async def test_t3_the_transaction_of_a_swap_before(self):
        await self.nothing_is_asked_after(
            lambda helper: helper._tx.replace_output_address(DummyAddress.SWAP, random_address()),
            'the transaction is not the one of the amount')


class TestAnErrorAboutTheInvoice(RefusedFundingCase):
    """r18 is the error before any payment"""

    def an_error_after(self, what):
        async def before_the_payment():
            await what()
            self.raised = True
            raise SwapServerError('busy')
        self.raised = False
        self.before_the_payment = before_the_payment

    async def assert_failed(self):
        await self.until(lambda: self.states == [STARTED, FAILED])
        self.assertEqual(([STARTED, FAILED], 'Error: busy'), (self.states, self.helper.userinfo))

    async def test_e1_the_payment_came_and_its_callback_has_not_begun(self):
        async def comes():
            self.payment_arrives(sha256(self.preimage))
        self.an_error_after(comes)
        self.answer = self.accept
        self.start()
        await self.assert_failed()
        await self.until(self.callback.done)
        self.assertEqual(([], [], 'FAILED'), (self.sent, self.left(), self.payment()))
        self.assertIsInstance(self.callback.exception(), OnionRoutingFailure)

    async def test_e2_a_part_of_the_payment_came(self):
        for resolution in (RecvMPPResolution.WAITING, RecvMPPResolution.EXPIRED, RecvMPPResolution.FAILED):
            async def comes():
                self.put_the_payment(sha256(self.preimage), resolution)
            with self.subTest(resolution.name):
                self.an_error_after(comes)
                self.start()
                await self.assert_failed()
                self.assertEqual(([], 'FAILED'), (self.left(), self.payment()))

    async def test_e3_the_funding_is_under_way(self):
        async def sent():
            self.payment_arrives(sha256(self.preimage))
            await self.until(lambda: len(self.sent) == 1)
        self.an_error_after(sent)
        gate = self.held(self.accept)
        self.start()
        await self.until(lambda: self.raised)
        gate.set()
        await self.assert_success()
        self.assertEqual(([70], 'SETTLING'), (self.heights(), self.payment()))

    async def test_e4_the_first_send_was_refused(self):
        async def refused():
            self.payment_arrives(sha256(self.preimage))
            await self.callback
        self.an_error_after(refused)
        await self.start_and_be_refused()
        self.answer = self.accept
        await self.mine_blocks(1)
        await self.assert_success()
        self.assertEqual(([70, 69], True), (self.heights(), self.raised))

    async def test_e6_no_answer(self):
        for error in (asyncio.TimeoutError(), ConnectionError('gone')):
            async def before_the_payment():
                raise error
            with self.subTest(repr(error)):
                self.before_the_payment = before_the_payment
                self.start()
                await self.until(lambda: self.states == [STARTED, FAILED])
                self.assertEqual(([STARTED, FAILED], []), (self.states, self.left()))

    async def test_e5_broadcast_again_in_the_classic_window(self):
        """its transaction dialog is still open after the error"""
        from electrum.gui.qt.send_tab import SendTab
        self.an_error_after(lambda: asyncio.sleep(0))
        self.start()
        await self.assert_failed()
        self.sm.create_transport = lambda: self.fail('the server is asked again')
        window = mock.Mock()
        SendTab.broadcast_transaction(
            SimpleNamespace(wallet=self.wallet, window=window), SimpleNamespace(swap_payment_hash=sha256(self.preimage)))
        self.assertEqual([mock.call.show_message('Swap cancelled')], window.mock_calls)


_WINDOW = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 640
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property QtObject m3: M3Theme {}
    TestCase { id: tc; when: false; name: 'window' }
    QtObject {
        id: helper
        property int state: SwapHelper.Started
        property real rangeMin: -1000
        property real rangeMax: 1000
        property real leftVoid: 0
        property real rightVoid: 0
        property real sliderPos: 0
        property bool isReverse: false
        property bool valid: true
        property bool canCancel: true
        property bool resending: false
        property string userinfo: ''
        property int tosend: 1000
        property int toreceive: 900
        property int serverMiningfee: 50
        property string serverfeeperc: '0.5%'
        property int miningfee: 50
        property var availableSwapServers: ({ count: 0 })
        function isNostr() { return true }  // as the real helper: «Choose swap provider» is always shown
        function executeSwap() {}
        function cancelNormalSwap() {}
        function setReadyState() {}
    }
    SwapDialog { id: dialog; swaphelper: helper; Component.onCompleted: open() }
    function _find(it, test) {
        if (test(it)) return it
        for (var i = 0; i < it.children.length; i++) {
            var found = _find(it.children[i], test)
            if (found) return found
        }
        return null
    }
    // Q3: the list is scrolled (at least the last 40 px of what is under the finger are in view), a finger is put on it, and
    // the next text comes
    function _nextNote(g) {
        var list = _find(dialog.contentItem, function (it) { return it.contentY !== undefined && it.boundsBehavior !== undefined })
        var under = _find(list.contentItem, g.finger === 'note'
            ? function (it) { return it.text === g.text && it.lineCount !== undefined }
            : function (it) { return it.label === 'Server fee' })
        var end = under.mapToItem(list.contentItem, 0, under.height).y
        var from = Math.min(list.contentHeight - list.height, end - 40)
        list.contentY = from
        tc.wait(50)
        var at = list.mapToItem(app.contentItem, g.finger === 'margin' ? 4 : list.width / 2, end - from - 20)
        var finger = function (what, y) { var s = tc.touchEvent(app.contentItem); s[what](0, app.contentItem, at.x, y); s.commit() }
        if (g.finger)
            finger('press', at.y)
        for (var i = 0; g.drag && i < 40 && list.contentY === from; i++) {  // down, until the list moves with the finger
            at.y += 4
            finger('move', at.y)
            tc.wait(16)
        }
        tc.wait(50)
        var dragged = list.contentY !== from
        from = list.contentY
        helper.state = g.next.state
        helper.canCancel = helper.resending = g.next.resending
        helper.userinfo = g.next.text
        tc.wait(100)
        var out = { scrolled: from > 0, inView: end - from <= list.height, dragged: dragged,
                    fromItsBeginning: list.contentY === 0, moved: list.contentY !== from }
        if (g.finger)
            finger('release', at.y)
        tc.wait(50)
        return out
    }
    function gesture(json) {
        var g = JSON.parse(json)
        helper.state = g.state
        helper.canCancel = g.canCancel
        helper.resending = g.resending
        helper.userinfo = g.text
        tc.wait(100)
        if (g.finger !== undefined)
            return JSON.stringify(_nextNote(g))
        var info = _find(dialog.contentItem, function (it) { return it.text === g.text && it.lineCount !== undefined })
        var close = _find(dialog.header, function (it) { return it.iconName === 'close' })
        var cancel = _find(dialog.contentItem, function (it) { return it.text === 'Cancel' && it.iconName === 'close' })
        var ok = _find(dialog.contentItem, function (it) { return it.text === 'Ok' && it.iconName === 'check' })
        var list = _find(dialog.contentItem, function (it) { return it.contentY !== undefined && it.boundsBehavior !== undefined })
        if (g.provider === undefined) {
            var out = { close: close.visible, cancel: cancel.visible, ok: ok.visible && ok.enabled,
                        allowClose: dialog.allowClose, textScale: m3.textScale }
            tc.keyClick(Qt.Key_Escape)
            tc.wait(400)
            out.openAfterEscape = dialog.opened
            return JSON.stringify(out)
        }
        // Q2: the label of the provider button in another language; then what lies beyond the window's edges
        var provider = _find(dialog.contentItem, function (it) { return it.iconName === 'dns' && it.variant === 'tonal' })
        provider.text = g.provider
        tc.wait(100)
        var beyond = function (it) {
            var x = it.mapToItem(app.contentItem, 0, 0).x
            return Math.round(Math.max(0, -x, x + it.width - app.width))
        }
        var rows = info.parent
        while (rows.parent !== list.contentItem)
            rows = rows.parent
        return JSON.stringify({
            textScale: m3.textScale, provider: provider.visible, labelIsWider: provider.implicitWidth > app.width,
            noteBeyond: beyond(info), rowsBeyond: rows.children.filter(it => it.visible).map(beyond),
            wrapped: !info.truncated && info.lineCount > 1 && info.contentWidth <= info.width,
            scrollsToItsEnd: info.mapToItem(list.contentItem, 0, info.contentHeight).y <= list.contentHeight
        })
    }
}
'''


def words(lang):
    """of the committed catalog: T and E as the helper builds them, the label of the provider button; '' is English"""
    entries = {}
    if lang:
        _header, parsed = TOOL.parse_po(os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po', lang + '.po'))
        entries = {e.key: e.strs.get(0) for e in parsed if not e.obsolete}

    def _(text, context=None):
        return entries.get((context, text)) or text
    performing, trying = T.split('\n\n')
    return _(performing) + '\n\n' + _(trying), _(E), _('Choose swap provider', 'SwapDialog|')


class TestTheWindow(unittest.TestCase):
    """the phone at its own text size, and at the largest"""

    def look(self, setting, phone, *states):
        return [{k: v for k, v in r.items() if k not in ('saves', 'sliderPos', 'policy', 'onDisk')}
                for r in run(_WINDOW, setting, phone, list(states))]

    def test_q1_left_only_through_cancel_while_the_wallet_tries_again(self):
        for setting, phone, scale in ((100, 1.0, 1), (150, 2.0, 3)):
            with self.subTest(scale=scale):
                trying, ended = self.look(
                    setting, phone,
                    dict(state=STARTED, canCancel=True, resending=True, text=T),
                    dict(state=CANCELLED, canCancel=False, resending=False, text=E))
                self.assertEqual(dict(close=False, cancel=True, ok=False, allowClose=False, textScale=scale,
                                      openAfterEscape=True), trying)
                self.assertEqual(dict(close=True, cancel=False, ok=False, allowClose=True, textScale=scale,
                                      openAfterEscape=False), ended)

    # of the 34 translations, measured in this window at the largest text size: Tamil, Armenian and Latvian have the widest
    # labels of «Choose swap provider»; Tamil, Armenian and German the longest T and E
    LONGEST = ('ta_IN', 'hy_AM', 'lv_LV', 'de_DE')

    def test_q2_the_texts_lie_inside_the_window(self):
        states, names = [], []
        for lang in ('', *self.LONGEST):
            trying, ended, provider = words(lang)
            self.assertEqual([not lang] * 2, [trying == T, ended == E], lang)  # translated, not English again
            states += [dict(state=STARTED, canCancel=True, resending=True, text=trying, provider=provider),
                       dict(state=CANCELLED, canCancel=False, resending=False, text=ended, provider=provider)]
            names += [f'{lang} T', f'{lang} E']
        # the languages whose label alone is wider than the window
        for setting, phone, scale, wider in ((100, 1.0, 1, ('ta_IN',)), (150, 2.0, 3, ('', *self.LONGEST))):
            with self.subTest(scale=scale):
                expected = {name: dict(textScale=scale, provider=True, labelIsWider=name[:-2] in wider, noteBeyond=0,
                                       rowsBeyond=[0] * 5, wrapped=True, scrollsToItsEnd=True) for name in names}
                self.assertEqual(expected, dict(zip(names, self.look(setting, phone, *states), strict=True)))

    def test_q3_the_next_text_is_shown_from_its_beginning_but_not_from_under_a_finger(self):
        trying = dict(state=STARTED, canCancel=True, resending=True, text=T)
        ended = dict(state=CANCELLED, resending=False, text=E)
        # where, does it drag the list; '' is no finger. The drag comes first: right after a still press the list does not follow
        fingers = (('note', True), ('note', False), ('row', False), ('margin', False), ('', False))
        for setting, phone in ((100, 1.0), (150, 2.0)):
            seen = self.look(setting, phone, *(dict(trying, finger=at, drag=drag, next=ended) for at, drag in fingers))
            for (at, drag), result in zip(fingers, seen, strict=True):
                with self.subTest(setting=setting, finger=at, drag=drag):
                    self.assertEqual(dict(scrolled=True, inView=True, dragged=drag, fromItsBeginning=not at, moved=not at),
                                     result)


class TestTheThreadOfTheRows(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def test_the_rows_after_a_failure_are_computed_on_the_thread_of_the_window(self):
        """in the app a swap fails on the asyncio thread; computed there, Ok would come back before the window drew the rows"""
        helper, computed = QESwapHelper(), []
        self.addCleanup(helper.on_destroy)
        helper._state = STARTED
        with mock.patch.object(QESwapHelper, 'swap_slider_moved', lambda _helper: computed.append(threading.current_thread())):
            swap = threading.Thread(target=lambda: setattr(helper, 'state', FAILED))
            swap.start()
            swap.join()
            self.assertEqual([], computed)
            QCoreApplication.processEvents()
        self.assertEqual([threading.main_thread()], computed)


class Terms(SwapManager):
    """the arithmetic is the real one"""

    def __init__(self):
        self.percentage, self.mining_fee, self.claim_fee = Decimal(0), 500, 3750
        self._min_amount, self._max_forward, self._max_reverse = 1, 10**8, 10**8
        self.is_initialized = asyncio.Event()
        self.is_initialized.set()
        self.asked = []

    def get_fee_for_txbatcher(self):
        return self.claim_fee

    async def request_normal_swap(self, *, transport, **amounts):
        self.asked.append(amounts)
        raise SwapServerError('busy')

    async def reverse_swap(self, *, transport, **amounts):
        self.asked.append(amounts)
        raise SwapServerError('busy')


class OneCoin:
    """a wallet whose every transaction pays the same fee"""
    network = object()
    coin = SimpleNamespace(prevout='coin')

    def __init__(self):
        self.lnworker = SimpleNamespace(swap_manager=Terms())
        self.fee = 3900

    def get_spendable_coins(self, _domain=None):
        return [self.coin]

    def make_unsigned_transaction(self, *, coins, outputs, fee_policy):
        fee = self.fee
        return SimpleNamespace(get_fee=lambda: fee, inputs=lambda: coins, outputs=lambda: outputs)


class TestFromOkOn(unittest.TestCase):

    FORWARD = dict(lightning_amount_sat=99_500, expected_onchain_amount_sat=100_000)
    REVERSE = dict(lightning_amount_sat=50_000, expected_onchain_amount_sat=49_500, prepayment_sat=1000)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def setUp(self):
        self.loop = asyncio.new_event_loop()
        thread = threading.Thread(target=self.loop.run_forever)
        thread.start()
        self.addCleanup(self.loop.close)
        self.addCleanup(thread.join)
        self.addCleanup(self.loop.call_soon_threadsafe, self.loop.stop)
        patcher = mock.patch.object(util, '_asyncio_event_loop', self.loop)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.wallet = OneCoin()
        self.terms = self.wallet.lnworker.swap_manager
        self.questions, self.errors, self.answer = [], [], None
        self.helper = QESwapHelper()
        self.addCleanup(self.helper.on_destroy)
        self.helper._logger = mock.Mock()
        self.helper._wallet = SimpleNamespace(wallet=self.wallet, password=None)
        self.helper.swap_transport = object()
        self.helper.authRequired.connect(self.ask)
        self.helper.error.connect(self.errors.append)

    def ask(self, _method, message):
        self.questions.append(message)
        if self.answer is not None:  # as main.qml, if payments are confirmed by a password and the wallet has none
            self.answer()

    def until(self, predicate):
        """a hang guard only: the next assertion shows the state"""
        end = time.monotonic() + 10
        while not predicate() and time.monotonic() < end:
            QCoreApplication.processEvents()
            time.sleep(0.001)

    def a_while(self):
        """longer than the timer of the rows"""
        end = time.monotonic() + 0.4
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            time.sleep(0.001)

    def ready(self, amount):
        self.helper._sliderPos = amount
        self.helper.state = READY
        self.helper.swap_slider_moved()
        self.until(lambda: self.helper.valid)
        self.assertTrue(self.helper.valid)

    def rows(self):
        helper = self.helper
        return (helper.tosend.satsInt, helper.toreceive.satsInt, helper.serverMiningfee.satsInt, helper.serverfeeperc,
                helper.miningfee.satsInt)

    def other_terms(self):
        """asyncio thread: the provider's and the network's, and the window is told"""
        self.terms.percentage, self.terms.mining_fee, self.terms.claim_fee, self.wallet.fee = Decimal(1), 4000, 11_250, 11_700
        util.trigger_callback('fee', None)

    def in_the_loop(self, function):
        done = threading.Event()
        self.loop.call_soon_threadsafe(lambda: (function(), done.set()))
        self.assertTrue(done.wait(10))

    def hold_the_loop(self):
        """the asyncio thread does nothing until the event is set: what is scheduled meanwhile waits"""
        held, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)
        self.loop.call_soon_threadsafe(lambda: (held.set(), go.wait(30)))
        self.assertTrue(held.wait(10))
        return go

    def test_n1_two_oks_before_the_swap_runs(self):
        self.answer = self.helper.authProceed
        for amount, asked in ((100_000, self.FORWARD), (-50_000, self.REVERSE)):
            with self.subTest(amount):
                self.terms.asked.clear()
                self.questions.clear()
                self.ready(amount)
                go = self.hold_the_loop()
                self.helper.executeSwap()
                self.assertEqual((STARTED, []), (self.helper.state, self.terms.asked))
                self.helper.executeSwap()
                go.set()
                self.until(lambda: self.helper.state == FAILED)
                self.in_the_loop(lambda: None)  # whatever was scheduled before has begun
                self.assertEqual(([asked], ['Confirm Lightning swap?'], []), (self.terms.asked, self.questions, self.errors))

    def test_n1_a_swap_that_ends_before_its_schedule_returns(self):
        """the asyncio thread is quick: the window is not left in Started"""
        self.answer = self.helper.authProceed
        schedule = asyncio.run_coroutine_threadsafe

        def ended(coro, loop):
            future = schedule(coro, loop)
            future.result(10)
            return future
        for amount, asked in ((100_000, self.FORWARD), (-50_000, self.REVERSE)):
            with self.subTest(amount):
                self.terms.asked.clear()
                self.ready(amount)
                with mock.patch.object(qeswaphelper.asyncio, 'run_coroutine_threadsafe', ended):
                    self.helper.executeSwap()
                self.until(lambda: self.helper.state == FAILED and self.helper.valid)
                self.assertEqual(([asked], FAILED, True), (self.terms.asked, self.helper.state, self.helper.valid))

    def test_n2_everything_changes_before_the_swap_runs(self):
        self.answer = self.helper.authProceed
        for amount, asked, rows in ((100_000, self.FORWARD, (100_000, 99_500, 500, '0.00%', 3900)),
                                    (-50_000, self.REVERSE, (50_000, 45_750, 500, '0.00%', 3750))):
            with self.subTest(amount):
                self.terms.asked.clear()
                self.terms.percentage, self.terms.mining_fee = Decimal(0), 500
                self.terms.claim_fee, self.wallet.fee = 3750, 3900
                self.ready(amount)
                self.assertEqual(rows, self.rows())
                go, told, go_on = self.hold_the_loop(), threading.Event(), threading.Event()
                self.addCleanup(go_on.set)
                # runs before the swap, which is scheduled behind it
                self.loop.call_soon_threadsafe(lambda: (self.other_terms(), told.set(), go_on.wait(30)))
                self.helper.executeSwap()
                go.set()
                self.assertTrue(told.wait(10))
                self.helper.sliderPos = 250_000
                self.a_while()
                self.assertEqual((rows, STARTED, []), (self.rows(), self.helper.state, self.terms.asked))
                go_on.set()
                self.until(lambda: self.terms.asked)
                self.assertEqual([asked], self.terms.asked)
                self.until(lambda: self.helper.state == FAILED and self.helper.valid)

    def test_n3_ok_again_under_the_question(self):
        self.ready(100_000)
        self.helper.executeSwap()
        self.helper.executeSwap()
        self.assertEqual((['Confirm Lightning swap?'], []), (self.questions, self.errors))
        self.helper.authProceed()
        self.until(lambda: self.helper.state == FAILED)
        self.assertEqual([self.FORWARD], self.terms.asked)

    def test_n3_ok_that_cannot_be_pressed(self):
        """the slot itself: the window disables its button a moment later than the rows are out of date"""
        self.ready(100_000)
        self.helper.sliderPos = 50_000  # its transaction comes 250 ms later
        self.helper.executeSwap()
        self.assertEqual([], self.questions)

    def test_n6_the_question_is_cancelled(self):
        self.ready(100_000)
        self.helper.executeSwap()
        self.in_the_loop(self.other_terms)
        self.a_while()
        self.assertEqual(((100_000, 99_500, 500, '0.00%', 3900), True), (self.rows(), self.helper.valid))
        self.helper.authCancel()
        self.assertFalse(self.helper.valid)
        self.until(lambda: self.helper.valid)
        self.assertEqual((100_000, 95_049, 4000, '1.00%', 11_700), self.rows())  # 96000, less 1/101 of it, rounded up
        self.helper.executeSwap()
        self.helper.authProceed()
        self.until(lambda: self.terms.asked)
        self.assertEqual([dict(lightning_amount_sat=95_049, expected_onchain_amount_sat=100_000)], self.terms.asked)

    def test_n7_a_wallet_without_lightning_under_the_question(self):
        class Wallet(QEWallet):
            def __init__(self):
                super(QEWallet, self).__init__()
                self.wallet = SimpleNamespace(lnworker=None, network=object())
        self.ready(100_000)
        self.helper.executeSwap()
        self.helper.wallet = Wallet()
        self.helper.authProceed()
        self.in_the_loop(lambda: None)
        self.assertEqual(([], READY, False), (self.terms.asked, self.helper.state, self.helper.valid))

    def test_n8_the_swap_cannot_be_scheduled(self):
        self.answer = self.helper.authProceed
        for amount in (100_000, -50_000):
            with self.subTest(amount):
                self.ready(amount)

                def closed(coro, _loop):
                    coro.close()
                    raise RuntimeError('Event loop is closed')
                with mock.patch.object(qeswaphelper.asyncio, 'run_coroutine_threadsafe', closed):
                    with self.assertRaises(RuntimeError):
                        self.helper._do_execute_swap.__wrapped__(self.helper)
                self.assertEqual(FAILED, self.helper.state)

    def test_n8_no_transport(self):
        self.helper.swap_transport = None
        for amount in (100_000, -50_000):
            with self.subTest(amount):
                self.ready(amount)
                with self.assertRaises(AssertionError):
                    self.helper._do_execute_swap.__wrapped__(self.helper)
                self.assertEqual(READY, self.helper.state)


class TestTheRealWindow(unittest.TestCase):
    """the cells of swap_refused_scene.py, each in a process of its own (one QGuiApplication, and what Qt does at its end)"""

    def run_the_cell(self, name):
        proc = subprocess.run(
            [sys.executable, '-m', 'tests.qml.swap_refused_scene', name], capture_output=True, text=True, timeout=120,
            env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'), cwd=ROOT)
        if proc.returncode != 0:  # (the report of the cell is in stdout; there is none if it did not come to it)
            self.fail(f'exit {proc.returncode}: ' + (proc.stdout[-6000:] or proc.stderr[-6000:]))

    def test_r1_left_only_through_cancel(self):
        self.run_the_cell('r1_left_only_through_cancel')

    def test_r2_cancel_at_the_instant_the_first_send_ends(self):
        self.run_the_cell('r2_cancel_at_the_instant_the_first_send_ends')

    def test_r3_the_rows_are_the_ones_of_the_sent_swap(self):
        self.run_the_cell('r3_the_rows_are_the_ones_of_the_sent_swap')

    def test_r4_a_new_note_is_shown_from_its_beginning(self):
        self.run_the_cell('r4_a_new_note_is_shown_from_its_beginning')

    def test_r5_the_list_is_not_taken_from_under_a_finger(self):
        self.run_the_cell('r5_the_list_is_not_taken_from_under_a_finger')

    def test_r6_a_new_note_stops_a_running_flick(self):
        self.run_the_cell('r6_a_new_note_stops_a_running_flick')

    def test_r7_the_rows_after_cancel_and_of_the_next_swap(self):
        self.run_the_cell('r7_the_rows_after_cancel_and_of_the_next_swap')

    def test_r8_after_an_error_of_the_server(self):
        self.run_the_cell('r8_after_an_error_of_the_server')

    def test_r9_after_a_payment_that_never_came(self):
        self.run_the_cell('r9_after_a_payment_that_never_came')

    def test_r10_the_other_direction(self):
        self.run_the_cell('r10_the_other_direction')

    def test_r11_new_terms_under_the_question(self):
        self.run_the_cell('r11_new_terms_under_the_question')

    def test_r12_the_server_does_not_agree_any_more(self):
        self.run_the_cell('r12_the_server_does_not_agree_any_more')

    def test_r13_the_other_direction_under_the_question(self):
        self.run_the_cell('r13_the_other_direction_under_the_question')

    def test_r14_another_provider_under_the_question(self):
        self.run_the_cell('r14_another_provider_under_the_question')

    def test_r15_two_fingers_on_ok_and_on_the_providers(self):
        self.run_the_cell('r15_two_fingers_on_ok_and_on_the_providers')

    def test_r16_the_providers_before_the_prompt(self):
        self.run_the_cell('r16_the_providers_before_the_prompt')

    def test_r17_the_slider_before_the_prompt(self):
        self.run_the_cell('r17_the_slider_before_the_prompt')

    def test_r18_an_error_about_the_invoice(self):
        self.run_the_cell('r18_an_error_about_the_invoice')

    def test_a_lost_block_of_main_qml_is_named(self):
        from .swap_refused_scene import cut
        for source, message in (('', "main.qml has no block that begins with '    function startSwap() {\\n'"),
                                ('    function startSwap() {\n', "main.qml: no end of the block that begins with "
                                                                 "'    function startSwap() {\\n'")):
            with self.subTest(source=source), self.assertRaises(AssertionError) as lost:
                cut(source, '    function startSwap() {\n')
            self.assertEqual(message, str(lost.exception))


if __name__ == '__main__':
    unittest.main()
