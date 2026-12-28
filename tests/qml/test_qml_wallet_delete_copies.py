"""BR-783: a wallet with the backup (copy) of a channel is not deleted in silence. While something of ours that is worth its
sweep waits on the chain, the deletion is refused; until the channel is over, the person is asked; never for ever.

Behaviour: QEDaemon.checkThenDeleteWallet, the app's only way to delete a wallet, over the real wallet, the real copies and
real commitments; a stand-in only for QEDaemon itself. `page` does what WalletDetailsPage.qml does with an answer: a question
(`unpaid_requests`, `balance`) answered with «yes» calls again with one more flag, anything else is shown and ends it."""
import types
from unittest import mock

from electrum import bitcoin, lnsweep
from electrum.gui.qml.qedaemon import QEDaemon
from electrum.lnchannel import ChannelBackup
from electrum.lnutil import OnchainChannelBackupStorage
from electrum.transaction import PartialTransaction, PartialTxInput, PartialTxOutput, Transaction, TxOutpoint
from electrum.util import TxMinedInfo

from ..test_dust_close import _Dust
from ..test_to_remote_without_pcp import REDEEMED

CHANNELS = 'There are still channels that are not fully closed'
COINS = 'There are still coins present in this wallet. Really delete?'
REALLY = 'Really delete this wallet?'

REFUSED = ['unclosed_channels']
ASKED = ['balance', 'deleted']   # …, and «yes» deletes
SILENT = ['deleted']


class TestDeletingAWalletWithCopies(_Dust):

    def setUp(self):
        super().setUp()
        self.texts = []

    def page(self, *, coins: int = 0, from_flags: int = 0) -> list[str]:
        """the codes the person meets, each question answered with «yes»; `from_flags`: how many were answered before"""
        met = []
        self.texts = []
        app = types.SimpleNamespace(
            walletDeleteError=types.SimpleNamespace(emit=lambda code, text: (met.append(code), self.texts.append(text))),
            delete_wallet=lambda _wallet: met.append('deleted'))
        flags = [True] * from_flags
        with mock.patch.object(self.alice.wallet, 'get_balance', lambda: (coins, 0, 0)):
            while True:
                QEDaemon.checkThenDeleteWallet(app, types.SimpleNamespace(wallet=self.alice.wallet), *flags)
                if met[-1] not in ('unpaid_requests', 'balance'):
                    return met
                self.assertLess(len(met), 5, met)
                flags = [True] if met[-1] == 'unpaid_requests' else [True, True]

    def from_the_chain(self, seed: int, sat: int):
        """(a copy that the wallet found by its words, the node's commitment, the funding key of the test channel)"""
        _old, b, a = self.left_with(seed, sat)
        ctx = self.ctx_of(b)
        self.alice._channels.clear()
        self.alice._add_channel(a)
        st = self.alice.create_channel_backup(a.channel_id)
        self.alice._channels.clear()
        copy = ChannelBackup(OnchainChannelBackupStorage(
            node_id_prefix=st.node_id[:16], funding_txid=st.funding_txid, funding_index=st.funding_index,
            funding_address=st.funding_address, is_initiator=st.is_initiator), lnworker=self.alice)
        copy.get_funding_tx = lambda: types.SimpleNamespace(locktime=0)
        self.alice._channel_backups[copy.channel_id] = copy
        return copy, ctx, a.keys.multisig_key

    async def test_from_the_open_channel_to_the_end(self):
        """an imported copy; the node closes the channel, 50 000 sat of it are ours"""
        copy, ctx = self.balance(0x51, 'copy', 50_000, theirs=True)
        got = {'open': self.page()}
        sweep = self.spend(self.info(copy, ctx, 'their_ctx_to_remote').txin)
        self.in_mempool(ctx)
        got['closed, in the mempool'] = self.page()
        self.mined(ctx)
        got['closed'] = self.page()
        self.in_mempool(sweep)
        got['swept, in the mempool'] = self.page()
        self.mined(sweep)
        got['swept'] = self.page()
        states = await self.after(copy, ctx, 20)
        got['over'] = self.page()
        self.assertEqual([REDEEMED], states)
        self.assertEqual({'open': ASKED, 'closed, in the mempool': REFUSED, 'closed': REFUSED,
                          'swept, in the mempool': REFUSED, 'swept': ASKED, 'over': SILENT}, got)

    async def test_refused_whatever_was_answered_before(self):
        _copy, ctx = self.balance(0x52, 'copy', 50_000, theirs=True)
        self.mined(ctx)
        self.assertEqual([REFUSED] * 3, [self.page(from_flags=n) for n in range(3)])
        self.assertEqual([CHANNELS], self.texts)

    async def test_a_copy_found_by_the_words(self):
        """the app itself never deletes such a copy before its channel is over: that alone does not refuse"""
        copy, ctx, funding_key = self.from_the_chain(0x53, 50_000)
        got = [(copy.can_be_deleted(), self.page())]
        # the funding key of the test channels is not made from the words
        with mock.patch.object(lnsweep, 'derive_multisig_funding_key_if_they_opened', lambda **kw: funding_key):
            self.mined(ctx)
            got.append((copy.can_be_deleted(), self.page()))
        self.assertEqual([(False, ASKED), (False, REFUSED)], got)

    async def test_a_payment_that_is_not_resolved_yet(self):
        """our commitment; to_local is back, a payment that we sent is not: nobody can take it for us yet, or only another
        copy of the wallet could. Its second stage makes it ours to sweep"""
        a, _b, _old = self.payment(0x54, 100_000, sent=True)
        ctx = self.ctx_of(a)
        first = self.first_stage([self.info(a, ctx, 'offered-htlc')])
        to_local = self.spend(self.info(a, ctx, 'our_ctx_to_local').txin)
        sweep = self.spend(self.second(a, ctx, first)[0])
        self.only_a_copy(a, ctx)
        got = []
        for txs in ((ctx, to_local), (first,), (sweep,)):
            for tx in txs:
                self.mined(tx)
            got.append(self.page())
        self.assertEqual([ASKED, REFUSED, ASKED], got)

    async def test_a_check_that_fails(self):
        """a damaged copy, or a closing tx that the server has cut: with the funding tx it is a question, not a refusal"""
        copy, ctx = self.balance(0x55, 'copy', 50_000, theirs=True)
        self.mined(ctx)
        copy.create_sweeptxs_for_their_ctx = mock.Mock(side_effect=ZeroDivisionError)
        got = [self.page()]
        copy.get_funding_tx = lambda: None   # the history is not complete
        got.append(self.page())
        self.assertEqual([ASKED, REFUSED], got)

    async def test_an_unconfirmed_spender_with_nothing_of_ours(self):
        """it proves nothing: the channel may still be open"""
        copy, _ctx = self.balance(0x56, 'copy', 50_000, theirs=True)
        funding = PartialTxInput(prevout=TxOutpoint.from_str(copy.funding_outpoint.to_str()), script_sig=b'', witness=b'\x01\x01\x51')
        funding._trusted_value_sats = 100_000
        tx = Transaction(PartialTransaction.from_io(
            [funding], [PartialTxOutput.from_address_and_value(bitcoin.script_to_p2wsh(b'\x51'), 90_000)],
            version=2, BIP69_sort=False).serialize())
        self.in_mempool(tx)
        self.assertEqual(tx.txid(), self.adb.get_spender(copy.funding_outpoint.to_str()))
        self.assertEqual(ASKED, self.page())

    async def test_our_commitment_that_the_network_has_not_seen(self):
        """closed from the saved state, but no server has the tx: the app keeps the copy, and tries again without an end"""
        got = {}
        copy, _ctx = self.balance(0x57, 'copy', 50_000, theirs=False)
        for state in ('signed', 'sent', 'not_accepted'):
            self.alice.db.get_dict('imported_channel_states')[copy.channel_id.hex()] = {'published': {'state': state}}
            got[state] = copy.can_be_deleted(), self.page()
        self.assertEqual(dict.fromkeys(('signed', 'sent', 'not_accepted'), (False, ASKED)), got)

    async def test_one_among_several(self):
        copies = []
        for seed in (0x58, 0x59, 0x5a):
            kept = dict(self.alice._channel_backups)
            copies.append(self.balance(seed, 'copy', 50_000, theirs=True))
            self.alice._channel_backups.update(kept)
        self.assertEqual(3, len(self.alice.channel_backups))
        got = [self.page()]
        self.mined(copies[1][1])
        got.append(self.page())
        self.assertEqual([ASKED, REFUSED], got)

    async def test_the_words_of_the_question(self):
        got = {}
        for name, coins in (('coins only', 1000), ('nothing', 0)):
            got[name] = self.page(coins=coins), self.texts
        self.balance(0x5b, 'copy', 50_000, theirs=True)
        for name, coins in (('a copy', 0), ('a copy and coins', 1000)):
            got[name] = self.page(coins=coins), self.texts
        self.assertEqual({
            'coins only': (ASKED, [COINS]),
            'nothing': (SILENT, []),
            'a copy': (ASKED, [CHANNELS + '\n\n' + REALLY]),
            'a copy and coins': (ASKED, [CHANNELS + '\n\n' + COINS]),
        }, got)

    async def test_the_states_of_the_app(self):
        """the watcher runs after each step: the copy is CLOSED, as in the app"""
        copy, ctx = self.balance(0x61, 'copy', 50_000, theirs=True)
        copy.update_onchain_state(
            funding_txid=copy.funding_outpoint.txid,
            funding_height=TxMinedInfo(_height=500_000, conf=1000, timestamp=1, txpos=1),
            closing_txid=None, closing_height=TxMinedInfo(_height=-2, conf=0), keep_watching=True)
        got = {'open': (copy.get_state().name, self.page())}
        sweep = self.spend(self.info(copy, ctx, 'their_ctx_to_remote').txin)
        with self.up_to_date():
            self.mined(ctx)
            got['closed'] = (await self.watch(copy, ctx)).name, self.page()
            self.mined(sweep)
            got['swept'] = (await self.watch(copy, ctx)).name, self.page()
            self.mine_blocks(20)
            got['over'] = (await self.watch(copy, ctx)).name, self.page()
        self.assertEqual({'open': ('FUNDED', ASKED), 'closed': ('CLOSED', REFUSED),
                          'swept': ('CLOSED', ASKED), 'over': ('REDEEMED', SILENT)}, got)

    async def test_a_payment_not_resolved_in_a_closed_copy(self):
        a, _b, _old = self.payment(0x62, 100_000, sent=True)
        ctx = self.ctx_of(a)
        first = self.first_stage([self.info(a, ctx, 'offered-htlc')])
        to_local = self.spend(self.info(a, ctx, 'our_ctx_to_local').txin)
        copy = self.only_a_copy(a, ctx)
        got = []
        with self.up_to_date():
            for txs in ((ctx, to_local), (first,)):
                for tx in txs:
                    self.mined(tx)
                got.append(((await self.watch(copy, ctx)).name, self.page()))
        self.assertEqual([('CLOSED', ASKED), ('CLOSED', REFUSED)], got)

    async def test_the_requests_first(self):
        """«yes» to the unpaid requests is no «yes» to the channel"""
        self.balance(0x6e, 'copy', 50_000, theirs=True)
        with mock.patch.object(self.alice.wallet, 'get_unpaid_requests', lambda: [1]):
            self.assertEqual((['unpaid_requests', 'balance', 'deleted'], 2), (self.page(coins=1000), len(self.texts)))
            self.assertEqual(CHANNELS + '\n\n' + COINS, self.texts[1])
