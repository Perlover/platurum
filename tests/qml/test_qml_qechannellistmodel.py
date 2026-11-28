"""Platurum, track incoming-channels (BR-52), plan v2 of the track + edit E8 of its re-check; track backup-places
(BR-259, plan v2 Р-О): the channel list model. The once-window "a channel was opened to you" (BR-78) and the model's
announcement of an incoming channel are gone with BR-259 — an incoming channel is written into the wallet's channel
backup in the background and shown by the state row of the Channels tab (tests/qml/test_qml_channel_backup_writer.py:
Ц9, Ц16-Ц18).

Behaviour (real objects; the expected values are literals from the brief or the plan, never taken from the code):
- TestIncomingChannelsInTheModel (cells М6, М10): the real QEChannelListModel over a real wallet whose lightning worker
  is the test suite's MockLNWallet, with real Channel objects made by tests/lnhelpers.create_test_channels (bob's side
  of a pair is a channel the other node opened; a pair the other way round is the wallet's own). Channel events are
  real `channel` callbacks (util.trigger_callback, the core's own path). A row is inserted for a channel the model
  does not have, its `initiator` role filled; a channel object that is not the stored one makes no row; the row
  rowsInserted names holds the channel just inserted (what a view reads).
Linter (text only, BR-259 Ц-L1): TestTheWindowIsGone — main.qml holds neither the window nor its announcement.
"""
import asyncio
import os
import unittest

from PyQt6.QtCore import QCoreApplication, Qt

from electrum import util
from electrum.lnchannel import Channel
from electrum.gui.qml.qechannellistmodel import QEChannelListModel

from .. import ElectrumTestCase
from ..lnhelpers import create_test_channels
from .qt_util import create_qcoreapplication, delete_qobject

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _Case(ElectrumTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.alice_lw = self.create_mock_lnwallet(name='alice')
        self.bob_lw = self.create_mock_lnwallet(name='bob')
        self.wallet = self.bob_lw.wallet  # the wallet under test: bob's
        self.models = []

    def tearDown(self):
        for model in self.models:
            delete_qobject(model)
        super().tearDown()

    def incoming(self) -> Channel:
        """a channel alice opened to bob: bob's side, stored in bob's lightning worker"""
        _alice_side, bob_side = create_test_channels(alice_lnwallet=self.alice_lw, bob_lnwallet=self.bob_lw)
        self.bob_lw._add_channel(bob_side)
        return bob_side

    def own(self) -> Channel:
        """a channel bob opened to alice: bob's side, stored"""
        bob_side, _alice_side = create_test_channels(alice_lnwallet=self.bob_lw, bob_lnwallet=self.alice_lw)
        self.bob_lw._add_channel(bob_side)
        return bob_side

    def model(self, wallet=None) -> QEChannelListModel:
        model = QEChannelListModel(wallet or self.wallet)
        self.models.append(model)
        return model

    async def fire(self, wallet, chan):
        """the core's `channel` event: scheduled on the asyncio loop, then the model's Qt listener"""
        util.trigger_callback('channel', wallet, chan)
        for _ in range(3):
            await asyncio.sleep(0)
        QCoreApplication.processEvents()


class TestIncomingChannelsInTheModel(_Case):

    async def test_rows_inserted_with_their_initiator(self):  # М6
        model = self.model()
        counts = []
        model.countChanged.connect(lambda: counts.append(model.count))
        self.assertEqual(0, model.rowCount(None))
        # a channel object that is not the stored one (the acceptance's temporary channel): no row
        _a, stray = create_test_channels(alice_lnwallet=self.alice_lw, bob_lnwallet=self.bob_lw)
        await self.fire(self.wallet, stray)
        self.assertEqual(0, model.rowCount(None))
        inc = self.incoming()
        await self.fire(self.wallet, inc)
        own = self.own()
        await self.fire(self.wallet, own)
        self.assertEqual([1, 2], counts)
        role = Qt.ItemDataRole.UserRole + QEChannelListModel._ROLE_NAMES.index('initiator')
        cid_role = Qt.ItemDataRole.UserRole + QEChannelListModel._ROLE_NAMES.index('cid')
        rows = {model.data(model.index(i, 0), cid_role): model.data(model.index(i, 0), role) for i in range(2)}
        self.assertEqual({inc.channel_id.hex(): False, own.channel_id.hex(): True}, rows)

    async def test_the_row_rows_inserted_names_holds_the_inserted_channel(self):  # М10 (fix round 1, own break)
        # a view (the Channels list, its filter proxies) reads the row that rowsInserted names: it must hold the
        # channel just inserted, not a row that was there before
        model = self.model()
        cid_role = Qt.ItemDataRole.UserRole + QEChannelListModel._ROLE_NAMES.index('cid')
        seen = []
        model.rowsInserted.connect(lambda parent, first, last: seen.append(
            [model.data(model.index(i, 0), cid_role) for i in range(first, last + 1)]))
        inc = self.incoming()
        await self.fire(self.wallet, inc)
        own = self.own()
        await self.fire(self.wallet, own)
        self.assertEqual([[inc.channel_id.hex()], [own.channel_id.hex()]], seen)


class TestTheWindowIsGone(unittest.TestCase):
    """linter (reads product sources as text), BR-259 Ц-L1: the BR-78 window and its announcement left main.qml and the
    model (brief item 4)"""

    def test_main_qml_and_the_model(self):
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'main.qml'), encoding='utf-8') as f:
            main = f.read()
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'qechannellistmodel.py'), encoding='utf-8') as f:
            model = f.read()
        found = [w for w in ('announceIncomingChannels', 'incomingChannelOpened', 'incomingChannelDialog',
                             "'Channel opened to you'", 'showIncomingChannelBackup') if w in main]
        found += [w for w in ('incomingChannelOpened', 'announceIncomingChannels', 'is_unacknowledged_incoming',
                              'incoming_channel_backup:') if w in model]
        self.assertEqual([], found)
