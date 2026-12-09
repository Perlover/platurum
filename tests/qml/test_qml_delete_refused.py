"""Platurum, BR-333 (brief batch-528): «Delete channel» on the page of a channel backup after the delete rule turned —
the page's slot asks the rule again and refuses quietly, on the REAL core.

Behaviour, real objects (the fixture of test_qml_close_from_state._Window: the new phone B of
tests/test_channel_state_restore._Restore — the core's LNWallet over an Electrum wallet, a restored backup of a real
channel with a clean saved state — QEWallet over it, QEChannelDetails): the page is opened while the rule allows
deletion (its canDelete is True: the menu offers «Delete channel»); then the chain moves as the page does not hear
(no event of the channel): the node's revoked commitment is confirmed in B's history (BR-322), or our own commitment
from the saved state is published (BR-270, M7); then the person confirms «Delete channel» — the slot is called as
ChannelDetailsPage.qml calls it.
- refused: no exception; the slot answers False; the backup is still there (lnworker.channel_backups, its stored
  record, its state entry, its watcher's callback); the page re-read: canDelete False, and its progress line says why
  (the node's old state: the BR-297 justice line, typed here by hand);
- the rule holding: the slot answers True and the backup is gone, as before.
Expected values: by hand (booleans, the English line of the justice state as test_qml_close_from_state types it).
"""
from electrum.util import TxMinedInfo

from . import test_qml_close_from_state as _cfs

# the justice line (qechanneldetails.from_state_progress_text 'justice'), typed by hand for the node of the fixture
P_JUSTICE = ('Kestrel published an old state of the channel. The wallet takes the funds of that state, as the protocol '
             'allows.')


class TestTheDeleteRefusedAfterTheRuleTurned(_cfs._Window):

    def confirm(self, b, tx, height):
        b.wallet.adb.add_transaction(tx)
        b.wallet.adb.add_verified_tx(tx.txid(), TxMinedInfo(_height=height, timestamp=1, txpos=1, header_hash='00' * 32))

    def kept(self, b, cb):
        """the backup still there: in the lnworker, its stored record, its state entry, its watcher's callback"""
        cid = cb.channel_id
        return (cid in b.channel_backups, cid.hex() in b.db.get_dict('imported_channel_backups'),
                cid.hex() in b.db.get_dict('imported_channel_states'),
                cb.funding_outpoint.to_str() in b.lnwatcher.callbacks)

    def press_delete(self, d):
        """the slot as the page calls it after «Are you sure?» → Yes; (answer, the exception's type name or None)"""
        try:
            return d.deleteChannel(), None
        except Exception as e:  # what the app's crash window would show
            return None, type(e).__name__

    async def test_the_nodes_old_state_confirmed_after_the_menu(self):
        b, cb = self.restored(node_ctx=True)
        d = self.details()
        offered = d.canDelete
        reread = []
        d.channelChanged.connect(lambda: reread.append(1))
        self.confirm(b, self.old_ctx, b.wallet.adb.get_local_height() - 1)  # no channel event: the page is not told
        told = len(reread)
        answer = self.press_delete(d)
        self.assertEqual({'told before the press': 0, 'offered': True, 'answer': (False, None),
                          'kept': (True, True, True, True), 'page re-read by the press': 1, 'canDelete': False,
                          'line': ('justice', P_JUSTICE)},
                         {'told before the press': told, 'offered': offered, 'answer': answer, 'kept': self.kept(b, cb),
                          'page re-read by the press': len(reread) - told, 'canDelete': d.canDelete,
                          'line': (d.fromStateProgress, d.fromStateProgressText)})

    async def test_our_commitment_from_the_copy_published_after_the_menu(self):
        b, cb = self.restored()
        d = self.details()
        offered = d.canDelete
        out = await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
        answer = self.press_delete(d)
        self.assertEqual({'offered': True, 'sent': 'sent', 'answer': (False, None), 'kept': (True, True, True, True),
                          'canDelete': False},
                         {'offered': offered, 'sent': out.state, 'answer': answer, 'kept': self.kept(b, cb),
                          'canDelete': d.canDelete})

    async def test_the_rule_holding_deletes_as_before(self):
        b, cb = self.restored()
        d = self.details()
        offered = d.canDelete
        answer = self.press_delete(d)
        self.assertEqual({'offered': True, 'answer': (True, None), 'gone': (False, False)},
                         {'offered': offered, 'answer': answer,
                          'gone': (cb.channel_id in b.channel_backups,
                                   cb.channel_id.hex() in b.db.get_dict('imported_channel_backups'))})
