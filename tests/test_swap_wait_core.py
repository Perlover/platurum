"""Platurum (BR-170, track swap-wait, plan v1 + edits E1-E9 of its check): what a normal swap (on-chain to Lightning) of
this wallet tells the pause of the peers and the payment hold — LNWallet.pending_client_swaps (waiting, funded), the
term «a swap waits for its HTLCs» of LNWallet.why_peers_are_needed, and the hold's DEFAULT swap read
(qepaymenthold.swap_pending) over it.

Every cell is behaviour on a REAL client SwapManager of a wallet on the toy chain server (tests/toyserver, as
tests/test_submarine_swaps.TestSwapClaim, whose client-side helpers are copied below, not imported: importing a TestCase
re-runs it). The server is simulated: the cell keeps its key and the preimage and builds its claim tx. The expected
values are written here by hand from plan v1 and its check, never read from the module.

Labels on the filters of pending_client_swaps (check of v1, E4, lens 9): `is_reverse` and `_is_cancelled` are
UNFALSIFIABLE on a client, because a client registers no reverse swap (submarine_swaps: the load and
wait_for_htlcs_and_broadcast register only normal ones) and every cancel unregisters in the same call (_fail_swap); C2
measures that unregistration, not the filter.
"""
import os
from types import SimpleNamespace
from unittest import mock

from electrum_ecc import ECPrivkey

from electrum import lnworker as lnworker_module
from electrum.bitcoin import COIN
from electrum.crypto import sha256
from electrum.lnutil import RECEIVED
from electrum.submarine_swaps import SwapData, SwapManager, LOCKTIME_DELTA_REFUND, _construct_swap_scriptcode
from electrum.transaction import PartialTransaction, PartialTxOutput, Transaction, TxOutpoint

from electrum.gui.qml.qeawaypeers import AwayPeers
from electrum.gui.qml.qepaymenthold import PaymentHold, Phase, swap_pending

from .toyserver.testcase import ToyServerTestCase
from .test_submarine_swaps import SwapTestWalletFactory, random_address

WAITS = 'a swap waits for its HTLCs'


class _Java:
    """the Java side of the hold, as far as these cells need it"""

    def __init__(self):
        self.calls = []
        self.running = False
        self.away = 5000

    def set_app_running(self, running):
        pass

    def start(self, title, text, channel_name, end_ms, close_label):
        self.calls.append(('start', text))
        self.running = True
        return 'started'

    def update(self, text, end_ms):
        self.calls.append(('update', text))

    def stop(self, reason):
        self.calls.append(('stop', reason))
        self.running = False
        return 'stopping'

    def is_running(self):
        return self.running

    def away_ms(self):
        return self.away

    def is_background_restricted(self):
        return False

    def take_closed(self):
        return False

    def set_closing(self, closing):
        pass


class _SwapCase(ToyServerTestCase):

    def create_config(self, name: str | None = None):
        config = super().create_config(name)
        config.FEE_POLICY_SWAPS = 'feerate:5000'
        return config

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.alice = await self.create_instance("alice")
        self.wallet = self.create_wallet("alice", instance=self.alice, wallet_factory=SwapTestWalletFactory)
        self.lnw = self.wallet.lnworker
        self.sm = self.lnw.swap_manager
        await self.pay_to_address(self.wallet.get_receiving_address(), 1 * COIN)
        await self.mine_blocks(1)

    # --- the client side of a forward swap (copied from test_submarine_swaps.TestSwapClaim) ---

    def create_forward_swap(self, *, onchain_amount: int = 100_000) -> SwapData:
        self.preimage = os.urandom(32)
        self.server_privkey = os.urandom(32)
        server_pubkey = ECPrivkey(self.server_privkey).get_public_key_bytes(compressed=True)
        refund_privkey = os.urandom(32)
        refund_pubkey = ECPrivkey(refund_privkey).get_public_key_bytes(compressed=True)
        payment_hash = sha256(self.preimage)
        locktime = self.server.cur_height + LOCKTIME_DELTA_REFUND
        redeem_script = _construct_swap_scriptcode(
            payment_hash=payment_hash, locktime=locktime, refund_pubkey=refund_pubkey, claim_pubkey=server_pubkey)
        swap, invoice, _prepay = self.sm.add_normal_swap(
            redeem_script=redeem_script, locktime=locktime, onchain_amount_sat=onchain_amount,
            lightning_amount_sat=onchain_amount + 1000, payment_hash=payment_hash, our_privkey=refund_privkey,
            prepay=False)
        self.sm.lnworker.register_hold_invoice(payment_hash, self.sm.hold_invoice_callback)
        return swap

    async def client_funds_swap(self, swap: SwapData) -> Transaction:
        tx = self.sm.create_funding_tx(swap, None, password=None)
        await self.broadcast(tx)
        swap.funding_txid = tx.txid()
        return tx

    async def server_claims_utxo(self, swap: SwapData, prevout: TxOutpoint) -> Transaction:
        server_swap = SwapData(
            is_reverse=True, locktime=swap.locktime, onchain_amount=swap.onchain_amount,
            lightning_amount=swap.lightning_amount, redeem_script=swap.redeem_script, preimage=self.preimage,
            prepay_hash=None, privkey=self.server_privkey, lockup_address=swap.lockup_address, claim_to_output=None,
            funding_txid=prevout.txid.hex(), spending_txid=None, is_redeemed=False)
        txin = self.wallet.adb.get_addr_outputs(swap.lockup_address)[prevout]
        txin, _locktime = SwapManager.create_claim_txin(txin=txin, swap=server_swap)
        tx = PartialTransaction.from_io(
            [txin], [PartialTxOutput.from_address_and_value(random_address(), txin.value_sats() - 1000)], version=2)
        txin.witness = txin.make_witness(tx.sign_txin(0, server_swap.privkey))
        assert tx.is_complete(), tx
        return await self.broadcast(tx)

    async def preimage_found(self, swap: SwapData) -> None:
        """the funding mined, the server's claim mined, the client's watcher reads the preimage"""
        await self.mine_blocks(1)
        await self.sm._claim_swap(swap)
        await self.server_claims_utxo(swap, swap._funding_prevout)
        await self.mine_blocks(1)
        await self.sm._claim_swap(swap)
        self.assertEqual(self.preimage, swap.preimage)

    def expiry(self, swap: SwapData) -> int:
        return self.lnw.get_payment_info(swap.payment_hash, direction=RECEIVED).expiration_ts


class TestPendingClientSwaps(_SwapCase):
    """C1-C3, C5, C6, C6b, C6c, C8"""

    async def test_c1_waiting_then_funded_then_done(self):
        self.assertEqual((0, 0), self.lnw.pending_client_swaps())
        self.assertIsNone(self.lnw.why_peers_are_needed())
        swap = self.create_forward_swap()
        self.assertEqual((1, 0), self.lnw.pending_client_swaps())
        self.assertEqual(WAITS, self.lnw.why_peers_are_needed())
        await self.client_funds_swap(swap)
        self.assertEqual((0, 1), self.lnw.pending_client_swaps())
        self.assertIsNone(self.lnw.why_peers_are_needed())
        await self.preimage_found(swap)
        self.assertEqual((0, 0), self.lnw.pending_client_swaps())
        self.assertIsNone(self.lnw.why_peers_are_needed())

    async def test_c1b_funded_by_the_load_s_callback_counts_as_funded(self):  # check of v1, E4c
        swap = self.create_forward_swap()
        await self.sm.hold_invoice_callback(swap.payment_hash)  # sets only _payment_pending (the txbatcher funds)
        self.assertIsNone(swap.funding_txid)
        self.assertEqual((0, 1), self.lnw.pending_client_swaps())

    async def test_c2_a_cancelled_swap_is_no_longer_counted(self):  # measures the unregistration (docblock)
        swap = self.create_forward_swap()
        self.assertTrue(self.sm.cancel_normal_swap(swap))
        self.assertEqual((0, 0), self.lnw.pending_client_swaps())
        self.assertIsNone(self.lnw.why_peers_are_needed())

    async def test_c3_waiting_until_the_hold_invoice_expires(self):  # check of v1, E4d: lnpeer's comparison
        swap = self.create_forward_swap()
        end = self.expiry(swap)
        with mock.patch.object(lnworker_module.time, 'time', return_value=float(end)):
            self.assertEqual((1, 0), self.lnw.pending_client_swaps())
        with mock.patch.object(lnworker_module.time, 'time', return_value=float(end + 1)):
            self.assertEqual((0, 0), self.lnw.pending_client_swaps())
            self.assertIsNone(self.lnw.why_peers_are_needed())

    async def test_c3b_a_funded_swap_does_not_expire_with_its_invoice(self):
        swap = self.create_forward_swap()
        await self.client_funds_swap(swap)
        with mock.patch.object(lnworker_module.time, 'time', return_value=float(self.expiry(swap) + 3600)):
            self.assertEqual((0, 1), self.lnw.pending_client_swaps())

    async def test_c5_a_swap_server_counts_nothing(self):
        self.create_forward_swap()
        self.sm.is_server = True
        try:
            self.assertEqual((0, 0), self.lnw.pending_client_swaps())
        finally:
            self.sm.is_server = False

    async def test_c6_no_swap_manager_counts_nothing(self):
        self.create_forward_swap()
        sm, self.lnw.swap_manager = self.lnw.swap_manager, None
        try:
            self.assertEqual((0, 0), self.lnw.pending_client_swaps())
            self.assertIsNone(self.lnw.why_peers_are_needed())
        finally:
            self.lnw.swap_manager = sm

    async def test_c6b_a_failing_read_counts_nothing_and_warns_once(self):  # check of v1, E4f
        self.create_forward_swap()
        with mock.patch.object(self.sm, 'get_swap', side_effect=RuntimeError('db gone')), \
                mock.patch.object(self.lnw.logger, 'warning') as warning:
            for _ in range(3):
                self.assertEqual((0, 0), self.lnw.pending_client_swaps())
        self.assertEqual(1, warning.call_count)

    async def test_c6c_a_read_that_recovers_ends_its_streak(self):
        """review round 1, A-F3 = B-F3 (reviewer A's RB1): a good read ends the streak of the one warning — a read that
        fails, recovers and fails again warns twice"""
        self.create_forward_swap()
        with mock.patch.object(self.lnw.logger, 'warning') as warning:
            with mock.patch.object(self.sm, 'get_swap', side_effect=RuntimeError('db gone')):
                for _ in range(2):
                    self.assertEqual((0, 0), self.lnw.pending_client_swaps())
            self.assertEqual((1, 0), self.lnw.pending_client_swaps())  # one good read
            with mock.patch.object(self.sm, 'get_swap', side_effect=RuntimeError('db gone')):
                for _ in range(2):
                    self.assertEqual((0, 0), self.lnw.pending_client_swaps())
        self.assertEqual(2, warning.call_count)

    async def test_c8_a_refunded_swap_after_a_restart_is_not_counted(self):
        """review round 1, B-F2 (reviewer B's r3): the count walks the REGISTERED hold invoices, not the swaps the
        manager keeps. A funded swap whose refund confirmed is unregistered by _fail_swap but stays in the manager; in a
        new process its `_is_cancelled` is unset (not a stored field of SwapData) and the load registers no redeemed
        swap, so the cell unsets it by hand ⇒ not counted"""
        swap = self.create_forward_swap()
        await self.client_funds_swap(swap)
        self.assertEqual((0, 1), self.lnw.pending_client_swaps())
        swap.is_redeemed = True  # the refund tx confirmed (_claim_swap), which then fails the swap:
        self.sm._fail_swap(swap, 'refund tx confirmed')
        swap._is_cancelled = False  # a new process
        self.assertIs(swap, self.sm.get_swap(swap.payment_hash))  # still kept by the manager
        self.assertEqual((0, 0), self.lnw.pending_client_swaps())


class TestTheHoldsDefaultRead(_SwapCase):
    """C7, C7b: a PaymentHold built WITHOUT swap_pending (the default predicate), its swap reason ended"""

    def hold_for(self):
        self.now = 1000.0
        self.java = _Java()
        return PaymentHold(self.java, post=lambda f: f(), start_ticking=lambda: None, clock=lambda: self.now,
                           wall=lambda: 1_800_000_000.0)

    def advance(self, hold):
        self.now += 1
        self.java.away += 1000
        hold.tick()

    async def test_c7_a_funded_swap_holds_until_its_preimage(self):
        swap = self.create_forward_swap()
        hold = self.hold_for()
        token = hold.note_swap(self.wallet)
        await self.client_funds_swap(swap)
        hold.payment_done(token)
        self.assertTrue(swap_pending(self.wallet))
        self.advance(hold)
        self.assertEqual(Phase.HOLDING, hold._phase)
        await self.preimage_found(swap)
        self.advance(hold)
        self.assertEqual(Phase.ENDING, hold._phase)
        self.advance(hold)
        self.assertEqual(('stop', 'the hold ends'), self.java.calls[-1])

    async def test_c7b_a_waiting_swap_holds_until_its_invoice_expires(self):  # check of v1, E5
        swap = self.create_forward_swap()
        end = self.expiry(swap)
        hold = self.hold_for()
        token = hold.note_swap(self.wallet)
        hold.payment_done(token)  # e.g. addswapinvoice raised after the registration: nothing cancels the swap
        with mock.patch.object(lnworker_module.time, 'time', return_value=float(end)):
            self.advance(hold)
            self.assertEqual(Phase.HOLDING, hold._phase)
        with mock.patch.object(lnworker_module.time, 'time', return_value=float(end + 1)):
            self.advance(hold)
            self.assertEqual(Phase.ENDING, hold._phase)
            self.advance(hold)
        self.assertEqual(('stop', 'the hold ends'), self.java.calls[-1])


class _Clock:
    def __init__(self, away):
        self.away = away

    def away_ms(self):
        return self.away


class TestAwayPeersAndTheTerm(_SwapCase):
    """E1: the term keeps an unpaused wallet's peers; a pause that landed before the swap registered is not lifted
    (the named exception of the plan, check of v1, E1: a paused wallet only repeats its pause)"""

    def peers(self):
        return AwayPeers(_Clock(5000), get_wallets=lambda: [self.wallet], post=lambda f: f(),
                         start_ticking=lambda: None, in_front=False, hold=lambda: None)

    async def test_e1_a_waiting_swap_keeps_an_unpaused_wallet(self):
        self.create_forward_swap()
        self.peers().tick()
        self.assertFalse(self.lnw.lnpeermgr.paused)

    async def test_e1_a_pause_before_the_registration_sticks(self):
        self.lnw.pause_peers()
        self.create_forward_swap()
        self.assertEqual(WAITS, self.lnw.why_peers_are_needed())
        self.peers().tick()
        self.assertTrue(self.lnw.lnpeermgr.paused)
