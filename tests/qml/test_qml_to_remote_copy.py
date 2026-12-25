"""Platurum, track to-remote (BR-329), plan v2 D6: a channel that still waits for its money is in the channel backup as a
record, not as a finished one ("tombstone") — also one that an older version had marked REDEEMED.

The place is a plain file written by the real QEChannelBackup (the harness of test_qml_channel_backup_writer.py); it
holds no newer state of the channel than ours. What a place with a newer one gets is TestRuleG of
test_qml_channel_state_backup.py."""
from unittest import mock

from electrum.gui.qml.qechannelbackup import QEChannelBackup
from electrum.lnchannel import ChannelState
from electrum.lnutil import ImportedChannelBackupStorage
from electrum.transaction import tx_from_any
from electrum.util import TxMinedInfo

from ..lnhelpers import create_test_channels
from ..test_channel_state_behind import pay_and_settle
from .test_qml_channel_backup_writer import _Case, sha


class TestAWaitingChannelInTheCopy(_Case):

    def in_file(self, lw, path):
        """(the channels with a record, the finished ones)"""
        package = self.records_in(lw, path)
        return ({ImportedChannelBackupStorage.from_bytes(r).channel_id() for r in package.records}, set(package.gone))

    async def test_a_reopened_channel_is_a_record_again(self):
        lw = self.alice()
        other, _theirs = self.pair(lw, own=True, seed=b'\x07' * 32)
        chan, _theirs = self.pair(lw, own=True, seed=b'\x08' * 32)
        peer = self.create_mock_lnwallet(name='peer')
        new, theirs = create_test_channels(alice_lnwallet=lw, bob_lnwallet=peer, random_seed=b'\x08' * 32)  # the same one
        for tag in (b'\x01', b'\x02'):
            pay_and_settle(new, theirs, tag)
        ctx = tx_from_any(theirs.force_close_tx().serialize())
        adb = lw.wallet.adb
        height = adb.get_local_height() - 30
        adb.add_transaction(ctx, allow_unrelated=True)
        adb.add_verified_tx(ctx.txid(), TxMinedInfo(_height=height, timestamp=1, txpos=1, header_hash='00' * 32))
        path = self.file()
        self.add_place(lw, path)
        self.make(lw)
        await self.written(lw, path)
        both, first = {other.channel_id, chan.channel_id}, sha(path)
        self.assertEqual((both, set()), self.in_file(lw, path))

        chan.storage['closing_height'] = (ctx.txid(), height, None)
        chan.set_state(ChannelState.CLOSED)
        chan.set_state(ChannelState.REDEEMED)  # as an older version did
        await self.until(lambda: (p := self.complete_package(lw, path)) is not None and p.gone)
        finished = ({other.channel_id}, {chan.channel_id})
        self.assertEqual(finished, self.in_file(lw, path))

        second = sha(path)
        with mock.patch.object(adb, 'is_up_to_date', return_value=True):
            _is_local, infos = chan.get_ctx_sweep_info(ctx)
            self.assertTrue(lw.reopen_redeemed_channel(chan, ctx, infos))
        await self.rewritten(lw, path, second)
        self.assertEqual((both, set()), self.in_file(lw, path))

        third = sha(path)
        chan.set_state(ChannelState.REDEEMED)  # the sweep is deep
        await self.rewritten(lw, path, third)
        self.assertEqual(finished, self.in_file(lw, path))

    async def test_a_package_never_calls_its_own_record_finished(self):
        lw = self.alice()
        chan, _theirs = self.pair(lw, own=True)
        cid = chan.channel_id
        record = (cid, lw.create_channel_backup(cid).to_bytes())
        gone = [cid.hex(), 'cc' * 32]
        self.assertEqual(frozenset([b'\xcc' * 32]), QEChannelBackup._package_of([record], (), (), gone).gone)
