"""Platurum, light-lane batch chan-batch (BR-179): no exception from a channel event the channel page cannot attribute.

The channel page's event handler (QEChannelDetails.on_event_channel) is reached through the real callback manager
(electrum.util.trigger_callback 'channel', which runs a listener in place on the asyncio thread, so whatever it raises
comes out of the call). The REAL QEChannelDetails and QEWallet over a MockLNWallet with real channels
(tests/explain_money_helpers.ChannelKit). Each state is produced, never guarded on:
- W0  an event while the page object has no wallet yet: nothing raised, nothing emitted;
- W1  an event after the page lost its wallet (wallet set back to None): nothing raised, nothing emitted;
- W2  an event of ANOTHER wallet carrying the page's own channel id (the peer's side of the same channel): nothing
      emitted, with a wallet and without one;
- W3  with a wallet: an event of its own channel emits channelChanged once; an event of another channel of the same
      wallet emits nothing (today's behaviour, unchanged).
- D0  a page that never had a wallet is destroyed: its destroyed handler raises nothing (sys.excepthook recording what
      PyQt hands it from a slot; without a hook PyQt aborts the process), and a channel event after that raises
      nothing (the handler had raised before it unregistered the listeners).
- D1  (fix round 1, review F3) a page WITH a wallet, showing a channel, is destroyed: an event of that very channel
      afterwards raises nothing and emits nothing — the destroyed handler unregistered the listener (a listener left
      registered runs on the deleted object, and its channelChanged.emit() raises).
"""
import sys

from electrum import util
from electrum.gui.qml.qechanneldetails import QEChannelDetails
from electrum.gui.qml.qewallet import QEWallet

from .. import ElectrumTestCase
from ..explain_money_helpers import ChannelKit
from .qt_util import create_qcoreapplication, delete_qobject

SAT = 1000


class TestChannelEventWithoutWallet(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.kit = ChannelKit(self)
        self.me = self.kit.me
        self.a = self.kit.chan(0, local_msat=640_000 * SAT, remote_msat=360_000 * SAT)
        self.b = self.kit.chan(1, local_msat=300_000 * SAT, remote_msat=200_000 * SAT)
        self.qw = QEWallet(self.me.wallet)
        self.addCleanup(delete_qobject, self.qw)
        self.addCleanup(self.qw.unregister_callbacks)

    def page(self, chan=None):
        ds = QEChannelDetails()
        self.addCleanup(delete_qobject, ds)
        self.addCleanup(ds.unregister_callbacks)
        if chan is not None:
            ds.wallet = self.qw
            ds.channelid = chan.channel_id.hex()
        seen = []
        ds.channelChanged.connect(lambda: seen.append('channelChanged'))
        return ds, seen

    def event(self, wallet, chan):
        """the 'channel' event through the real callback manager; -> what it raised (repr) or None"""
        try:
            util.trigger_callback('channel', wallet, chan)
        except Exception as e:
            return repr(e)
        return None

    async def test_w0_an_event_before_the_wallet_is_set(self):
        ds, seen = self.page()
        self.assertIsNone(ds.wallet)
        self.assertEqual((None, []), (self.event(self.me.wallet, self.a), seen))

    async def test_w1_an_event_after_the_wallet_is_gone(self):
        ds, seen = self.page(self.a)
        self.assertEqual((None, ['channelChanged']), (self.event(self.me.wallet, self.a), seen))
        seen.clear()
        ds.wallet = None
        self.assertEqual((None, []), (self.event(self.me.wallet, self.a), seen))

    async def test_w2_an_event_of_another_wallet(self):
        peer_wallet = self.kit.peers[0].wallet
        self.assertIsNot(peer_wallet, self.me.wallet)
        ds, seen = self.page(self.a)
        self.assertEqual((None, []), (self.event(peer_wallet, self.a), seen))
        bare, bare_seen = self.page()
        self.assertEqual((None, [], []), (self.event(peer_wallet, self.a), seen, bare_seen))

    async def test_w3_with_a_wallet_its_own_channel_refreshes(self):
        ds, seen = self.page(self.a)
        self.assertEqual((None, []), (self.event(self.me.wallet, self.b), seen))
        self.assertEqual((None, ['channelChanged']), (self.event(self.me.wallet, self.a), seen))

    async def test_d0_a_page_without_a_wallet_is_destroyed(self):
        ds = QEChannelDetails()
        self.assertIsNone(ds.wallet)
        hooked = []
        saved = sys.excepthook
        sys.excepthook = lambda kind, value, tb: hooked.append(repr(value))
        try:
            delete_qobject(ds)
        finally:
            sys.excepthook = saved
        self.assertEqual([], hooked)
        self.assertIsNone(self.event(self.me.wallet, self.a))

    async def test_d1_a_page_with_a_wallet_is_destroyed(self):
        ds = QEChannelDetails()
        self.addCleanup(ds.unregister_callbacks)
        ds.wallet = self.qw
        ds.channelid = self.a.channel_id.hex()
        seen = []
        ds.channelChanged.connect(lambda: seen.append('channelChanged'))
        # the listener is live before: its own channel's event refreshes the page
        self.assertEqual((None, ['channelChanged']), (self.event(self.me.wallet, self.a), seen))
        seen.clear()
        hooked = []
        saved = sys.excepthook
        sys.excepthook = lambda kind, value, tb: hooked.append(repr(value))
        try:
            delete_qobject(ds)
        finally:
            sys.excepthook = saved
        self.assertEqual([], hooked)
        self.assertEqual((None, []), (self.event(self.me.wallet, self.a), seen))
