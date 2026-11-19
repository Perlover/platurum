"""Platurum, track incoming-channels (BR-52), plan v2 of the track + edit E8 of its re-check: the channel list model and
the once-window about a channel another node opened to the wallet.

Behaviour (real objects; the expected values are literals from the brief or the plan, never taken from the code):
- TestIncomingChannelsInTheModel (cells М1-М10): the real QEChannelListModel over a real wallet whose lightning worker
  is the test suite's MockLNWallet, with real Channel objects made by tests/lnhelpers.create_test_channels (bob's side
  of a pair is a channel the other node opened; a pair the other way round is the wallet's own). Channel events are
  real `channel` callbacks (util.trigger_callback, the core's own path). A row is inserted for a channel the model
  does not have, its `initiator` role filled; the signal `incomingChannelOpened` goes out once per incoming channel
  for a burst of events, never for an own channel, a backup, a closed channel, a channel object that is not the stored
  one, or a channel whose key is acknowledged; announceIncomingChannels() announces again whatever an event announced
  already, until the key is acknowledged; a failed backup export announces nothing and the next event does; the
  backup a signal carries restores the channel of that signal (read back the way the core imports a backup, also in
  Ш1); a channel in OPENING (the state the core stores an accepted channel in) or FUNDED is announced; the row
  rowsInserted names holds the channel just inserted (what a view reads).

Linter (reads a product source as text, then RUNS it): TestOnceWindowWiring (cell Ш1, edits E5 and E8) — the blocks of
components_m3/main.qml that make the once-window (the function, the Connections on the current wallet's channel
model, the Connections on Daemon with onWalletLoaded) cut out as text and loaded by a real QQmlEngine over a stand-in
Daemon whose currentWallet has walletLoaded as its notify signal (as qedaemon.py), real models of two wallets, and a
recorder in place of the share dialog.
"""
import asyncio
import dataclasses
import os
import re

from PyQt6.QtCore import QCoreApplication, QObject, Qt, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtQml import QQmlComponent, QQmlEngine

from electrum import util
from electrum.lnchannel import Channel, ChannelBackup, ChannelState
from electrum.lnutil import ImportedChannelBackupStorage
from electrum.gui.qml.qechannellistmodel import QEChannelListModel

from .. import ElectrumTestCase
from ..lnhelpers import create_test_channels
from .qt_util import create_qcoreapplication, delete_qobject

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KEY_PREFIX = 'incoming_channel_backup:'  # plan v2 R5: the key in acknowledged_warnings, per channel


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

    def model(self, wallet=None) -> tuple:
        model = QEChannelListModel(wallet or self.wallet)
        self.models.append(model)
        signals = []
        model.incomingChannelOpened.connect(lambda cid, backup, key: signals.append((cid, backup, key)))
        return model, signals

    async def fire(self, wallet, chan):
        """the core's `channel` event: scheduled on the asyncio loop, then the model's Qt listener"""
        util.trigger_callback('channel', wallet, chan)
        for _ in range(3):
            await asyncio.sleep(0)
        QCoreApplication.processEvents()

    def channel_of(self, backup: str) -> str:
        """the id of the channel a backup string restores, read back the way the core imports one (review B, N1)"""
        return ImportedChannelBackupStorage.from_encrypted_str(
            backup, password=self.wallet.get_fingerprint()).channel_id().hex()


class TestIncomingChannelsInTheModel(_Case):

    async def test_one_signal_for_a_burst_of_events(self):  # М1
        model, signals = self.model()
        chan = self.incoming()
        for _ in range(5):
            await self.fire(self.wallet, chan)
        cid = chan.channel_id.hex()
        self.assertEqual(1, len(signals))
        self.assertEqual((cid, KEY_PREFIX + cid), (signals[0][0], signals[0][2]))
        self.assertTrue(signals[0][1].startswith('channel_backup:'))

    async def test_an_acknowledged_key_announces_nothing(self):  # М2: the window was shown, the app restarted
        chan = self.incoming()
        self.wallet.acknowledge_warning(KEY_PREFIX + chan.channel_id.hex())
        model, signals = self.model()
        await self.fire(self.wallet, chan)
        model.announceIncomingChannels()
        self.assertEqual([], signals)

    async def test_what_is_not_an_unacknowledged_incoming_channel(self):  # М3
        model, signals = self.model()
        own = self.own()
        await self.fire(self.wallet, own)
        # a backup of a channel the other node opened
        inc = self.incoming()
        storage = self.bob_lw.create_channel_backup(inc.channel_id)
        storage = dataclasses.replace(storage, funding_txid=os.urandom(32).hex())
        self.assertIs(False, storage.is_initiator)
        cb = ChannelBackup(storage, lnworker=self.bob_lw)
        self.bob_lw._channel_backups[cb.channel_id] = cb
        self.bob_lw._channels.pop(inc.channel_id)
        await self.fire(self.wallet, cb)
        # a closed incoming channel
        self.assertEqual([], signals)  # nothing for the own channel and the backup (review B, N6)
        closed = self.incoming()
        closed.set_state(ChannelState.CLOSED, force=True)
        await self.fire(self.wallet, closed)
        model.announceIncomingChannels()
        self.assertEqual([], signals)

    async def test_an_incoming_channel_of_an_earlier_session(self):  # М3 (v2): announced on load, once acknowledged no more
        chan = self.incoming()
        model, signals = self.model()  # made at the wallet's load: no event for the channel
        self.assertEqual([], signals)
        model.announceIncomingChannels()
        cid = chan.channel_id.hex()
        self.assertEqual([(cid, KEY_PREFIX + cid)], [(s[0], s[2]) for s in signals])
        self.wallet.acknowledge_warning(KEY_PREFIX + cid)
        model.announceIncomingChannels()
        await self.fire(self.wallet, chan)
        self.assertEqual(1, len(signals))

    async def test_a_signal_nobody_heard_is_announced_again(self):  # М7 (v2)
        model, signals = self.model()
        chan = self.incoming()
        await self.fire(self.wallet, chan)  # heard by nobody in the app (another wallet was the current one)
        await self.fire(self.wallet, chan)
        self.assertEqual(1, len(signals))
        model.announceIncomingChannels()
        self.assertEqual(2, len(signals))
        self.assertEqual(signals[0][2], signals[1][2])
        self.wallet.acknowledge_warning(signals[0][2])
        model.announceIncomingChannels()
        await self.fire(self.wallet, chan)
        self.assertEqual(2, len(signals))

    async def test_a_failed_backup_export_announces_nothing(self):  # М4
        model, signals = self.model()
        chan = self.incoming()
        export = self.bob_lw.export_channel_backup

        def failing(channel_id):
            raise Exception('no backup')
        self.bob_lw.export_channel_backup = failing
        await self.fire(self.wallet, chan)
        self.assertEqual([], signals)
        self.bob_lw.export_channel_backup = export
        await self.fire(self.wallet, chan)
        self.assertEqual([chan.channel_id.hex()], [s[0] for s in signals])

    async def test_a_row_made_by_init_model_still_announces(self):  # М5: the model read the channel before its event
        chan = self.incoming()
        model, signals = self.model()
        self.assertEqual(1, model.rowCount(None))
        await self.fire(self.wallet, chan)
        self.assertEqual([chan.channel_id.hex()], [s[0] for s in signals])
        self.assertEqual(1, model.rowCount(None))

    async def test_rows_inserted_with_their_initiator(self):  # М6
        model, signals = self.model()
        counts = []
        model.countChanged.connect(lambda: counts.append(model.count))
        self.assertEqual(0, model.rowCount(None))
        # a channel object that is not the stored one (the acceptance's temporary channel): no row, no signal
        _a, stray = create_test_channels(alice_lnwallet=self.alice_lw, bob_lnwallet=self.bob_lw)
        await self.fire(self.wallet, stray)
        self.assertEqual((0, []), (model.rowCount(None), signals))
        inc = self.incoming()
        await self.fire(self.wallet, inc)
        own = self.own()
        await self.fire(self.wallet, own)
        self.assertEqual([1, 2], counts)
        role = Qt.ItemDataRole.UserRole + QEChannelListModel._ROLE_NAMES.index('initiator')
        cid_role = Qt.ItemDataRole.UserRole + QEChannelListModel._ROLE_NAMES.index('cid')
        rows = {model.data(model.index(i, 0), cid_role): model.data(model.index(i, 0), role) for i in range(2)}
        self.assertEqual({inc.channel_id.hex(): False, own.channel_id.hex(): True}, rows)
        self.assertEqual([inc.channel_id.hex()], [s[0] for s in signals])

    async def test_each_signal_carries_the_backup_of_its_own_channel(self):  # М8 (review B, N1)
        # both channels stored before any event: the backup of "the first" or "the last" channel of the wallet would
        # be the wrong one for one of the two signals
        model, signals = self.model()
        first, second = self.incoming(), self.incoming()
        a, b = first.channel_id.hex(), second.channel_id.hex()
        self.assertNotEqual(a, b)
        await self.fire(self.wallet, first)
        await self.fire(self.wallet, second)
        self.assertEqual([(a, a), (b, b)], [(s[0], self.channel_of(s[1])) for s in signals])

    async def test_an_incoming_channel_announced_in_every_state_before_open(self):  # М9 (review A, Н1)
        # lnpeer._on_open_channel stores an accepted channel in OPENING (set_state before add_new_channel); FUNDED
        # comes before OPEN (plan v2 R5: OPENING/FUNDED/OPEN). The state is set as create_test_channels sets OPEN.
        model, signals = self.model()
        opening, funded = self.incoming(), self.incoming()
        opening._state = ChannelState.OPENING
        funded._state = ChannelState.FUNDED
        await self.fire(self.wallet, opening)
        await self.fire(self.wallet, funded)
        c1, c2 = opening.channel_id.hex(), funded.channel_id.hex()
        self.assertEqual([(c1, KEY_PREFIX + c1), (c2, KEY_PREFIX + c2)], [(s[0], s[2]) for s in signals])

    async def test_the_row_rows_inserted_names_holds_the_inserted_channel(self):  # М10 (fix round 1, own break)
        # a view (the Channels list, its filter proxies) reads the row that rowsInserted names: it must hold the
        # channel just inserted, not a row that was there before
        model, signals = self.model()
        cid_role = Qt.ItemDataRole.UserRole + QEChannelListModel._ROLE_NAMES.index('cid')
        seen = []
        model.rowsInserted.connect(lambda parent, first, last: seen.append(
            [model.data(model.index(i, 0), cid_role) for i in range(first, last + 1)]))
        inc = self.incoming()
        await self.fire(self.wallet, inc)
        own = self.own()
        await self.fire(self.wallet, own)
        self.assertEqual([[inc.channel_id.hex()], [own.channel_id.hex()]], seen)


# --- cell Ш1: the once-window's wiring in main.qml (linter: cut as text, then run) ---

def _cut_block(text: str, i: int) -> str:
    """from position i to the closing brace with the indentation of its line"""
    pad = text[text.rindex('\n', 0, i) + 1:i]
    end = text.index('\n' + pad + '}\n', i)
    return text[i:end + len(pad) + 2]


def _main_qml_blocks() -> list:
    """the once-window's blocks of main.qml, in the file's order (edit E8)"""
    with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'main.qml'), encoding='utf-8') as f:
        main = f.read()
    starts = [
        main.index('function showIncomingChannelBackup('),
        main.index('Connections {\n        target: Daemon.currentWallet && Daemon.currentWallet.isLightning ? '
                   'Daemon.currentWallet.channelModel : null\n'),
        # the Connections on Daemon holding onWalletLoaded
        main.rindex('Connections {\n        target: Daemon\n', 0, main.index('function onWalletLoaded()')),
    ]
    blocks = [_cut_block(main, i) for i in sorted(starts)]
    assert 'function onWalletLoaded()' in blocks[sorted(starts).index(starts[2])]
    return blocks


class Recorder(QObject):
    def __init__(self):
        super().__init__()
        self.log = []

    @pyqtSlot()
    def startup(self):
        self.log.append(('startup',))

    @pyqtSlot(str, str, str)
    def create(self, title, backup, help_text):
        self.log.append(('create', title, backup, help_text))

    @pyqtSlot()
    def open(self):
        self.log.append(('open',))


class WalletStandIn(QObject):
    """QEWallet's surface the blocks read: isLightning, channelModel, acknowledgeWarning (to the real wallet)"""

    def __init__(self, wallet, model, recorder):
        super().__init__()
        self._wallet, self._model, self._recorder = wallet, model, recorder

    @pyqtProperty(bool, constant=True)
    def isLightning(self):
        return True

    @pyqtProperty(QObject, constant=True)
    def channelModel(self):
        return self._model

    @pyqtSlot(str)
    def acknowledgeWarning(self, key):
        self._recorder.log.append(('ack', key))
        self._wallet.acknowledge_warning(key)


class DaemonStandIn(QObject):
    walletLoaded = pyqtSignal([str, str], arguments=['name', 'path'])

    def __init__(self):
        super().__init__()
        self._current = None

    @pyqtProperty(QObject, notify=walletLoaded)  # as qedaemon.py: currentWallet notifies on walletLoaded
    def currentWallet(self):
        return self._current

    def load(self, wallet):
        self._current = wallet
        self.walletLoaded.emit('w', '')


WRAPPER = '''import QtQml
QtObject {
    id: app
    property var _loadingWalletContext: null
    property QtObject _dialog: QtObject { function open() { Recorder.open() } }
    property QtObject genericShareDialog: QtObject {
        function createObject(parent, props) {
            Recorder.create(props.title, props.text_qr, props.text_help)
            return app._dialog
        }
    }
    function showStartupWarnings() { Recorder.startup() }
%s
}
'''


class TestOnceWindowWiring(_Case):
    """linter: reads components_m3/main.qml as text (its once-window blocks), then runs them in a QQmlEngine."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.recorder = Recorder()
        self.daemon = DaemonStandIn()
        self.model_a, _ = self.model(self.wallet)  # wallet A: bob's, it gets incoming channels
        self.model_b, _ = self.model(self.alice_lw.wallet)  # wallet B: alice's, nothing
        self.wallet_a = WalletStandIn(self.wallet, self.model_a, self.recorder)
        self.wallet_b = WalletStandIn(self.alice_lw.wallet, self.model_b, self.recorder)
        self.engine = QQmlEngine()
        self.engine.rootContext().setContextProperty('Daemon', self.daemon)
        self.engine.rootContext().setContextProperty('Recorder', self.recorder)
        blocks = []
        for n, block in enumerate(_main_qml_blocks()):
            blocks.append(block if block.lstrip().startswith('function') else 'property QtObject _b%d: %s' % (n, block))
        component = QQmlComponent(self.engine)
        component.setData((WRAPPER % '\n'.join(blocks)).encode(), self.engine.baseUrl())
        self.assertEqual([], [e.toString() for e in component.errors()])
        self.root = component.create()
        self.assertIsNotNone(self.root, [e.toString() for e in component.errors()])

    def tearDown(self):
        del self.root
        self.engine.deleteLater()
        super().tearDown()

    def settle(self):
        for _ in range(5):
            QCoreApplication.processEvents()

    def windows(self) -> list:
        return [entry for entry in self.recorder.log if entry[0] != 'startup']

    async def test_the_window_once_through_both_paths(self):
        self.daemon.load(self.wallet_b)
        self.settle()
        self.assertEqual([('startup',)], self.recorder.log)
        # an incoming channel of wallet A while B is the current one: nobody shows it
        inc = self.incoming()
        cid = inc.channel_id.hex()
        await self.fire(self.wallet, inc)
        self.settle()
        self.assertEqual([], self.windows())
        # back to A (a real walletLoaded): its window, the key written before the window is made
        self.daemon.load(self.wallet_a)
        self.settle()
        log = self.windows()
        self.assertEqual(['ack', 'create', 'open'], [entry[0] for entry in log])
        self.assertEqual(('ack', KEY_PREFIX + cid), log[0])
        self.assertEqual('Save Channel Backup', log[1][1])
        self.assertEqual(cid, self.channel_of(log[1][2]))  # the backup of THIS channel (review B, N1)
        self.assertEqual('Another node opened a channel to you. This channel cannot be recovered from your seed. '
                         'To prevent fund losses, please save this backup on another device.', log[1][3])
        # more events, B and back to A: no second window for it
        await self.fire(self.wallet, inc)
        self.daemon.load(self.wallet_b)
        self.settle()
        self.daemon.load(self.wallet_a)
        self.settle()
        await self.fire(self.wallet, inc)
        self.settle()
        self.assertEqual(3, len(self.windows()))
        # a new incoming channel while A is the current one: its window at once (the Connections on the model)
        inc2 = self.incoming()
        await self.fire(self.wallet, inc2)
        self.settle()
        log = self.windows()
        self.assertEqual(['ack', 'create', 'open'] * 2, [entry[0] for entry in log])
        self.assertEqual(('ack', KEY_PREFIX + inc2.channel_id.hex()), log[3])
        self.assertEqual(inc2.channel_id.hex(), self.channel_of(log[4][2]))  # not the first channel's (N1)
