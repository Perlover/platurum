"""Platurum (BR-135, track channel-watch, plan v2 edit E8): a wallet whose channels still have penalties in the store
of the background check cannot be deleted in the app, so the store never keeps the penalties of a deleted wallet that
was not REDEEMED first — and a REDEEMED channel has none (tests/test_channel_watch.py,
test_rows_stay_while_closing_and_go_when_redeemed).

Behaviour: QEDaemon.checkThenDeleteWallet, the app's only way to delete a wallet, on a stand-in for itself and for the
QEWallet, with the real channel of a test pair whose penalties are in a real store.
"""
from types import SimpleNamespace

from electrum.gui.qml.qedaemon import QEDaemon
from electrum.lnchannel import ChannelState

from ..test_channel_watch import _ChannelsBase
from ..test_lnchannel import build_breachable_history


class TestDeletingAWalletWithPenalties(_ChannelsBase):

    async def test_refused_while_a_channel_is_not_redeemed(self):
        build_breachable_history(self.alice, self.bob)
        await self.filler.reconcile()
        self.assertEqual(await self.store.count_penalties(), 4)
        errors, deleted = [], []
        qedaemon = SimpleNamespace(
            walletDeleteError=SimpleNamespace(emit=lambda code, message: errors.append(code)),
            delete_wallet=lambda wallet: deleted.append(wallet))
        qewallet = SimpleNamespace(wallet=self.alice_lnwallet.wallet)
        for state in (ChannelState.OPEN, ChannelState.CLOSED):
            self.alice._state = state
            QEDaemon.checkThenDeleteWallet(qedaemon, qewallet)
        self.assertEqual(errors, ['unclosed_channels', 'unclosed_channels'])
        self.assertEqual(deleted, [])
        self.assertEqual(await self.store.count_penalties(), 4)
