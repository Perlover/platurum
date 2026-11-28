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

- TestTheDetection (BR-78): is_unacknowledged_incoming, the one condition the model and the background notifier
  share, on an incoming, an own and an acknowledged channel.

Linter harness that EXECUTES (reads a product source as text, then RUNS it — behaviour of the cut code, not only its
text): TestOnceWindowWiring (cells Ш1, Ш3-Ш9, Ш11, review B hb5; edits E5 and E8 of
incoming-channels, BR-78 plan v2 R5'/R6' and edits E3, E4, E8, E14) — the blocks of components_m3/main.qml that make
the once-window (its queue, the functions, the Connections on the current wallet's channel model, the Connections on
Daemon with onWalletLoaded) cut out as text and loaded by a real QQmlEngine over a stand-in Daemon whose
currentWallet has walletLoaded as its notify signal (as qedaemon.py), real models of two wallets, and a recorder in
place of the windows and of AppController: the key is written only when a button closes the window, into the wallet of
the announcement; one window at a time, the next after the share window closed; an announcement again while it is
open, a window that could not be made, a wallet destroyed meanwhile (and its window again on the next load). Every
cell also asserts that the engine reported no QML error. Not measured: the window as a QML object (the Component is a
stand-in), main.qml as a whole.
Linter (text only): TestTheWindowItself (cell Ш10) — the window's Component.
"""
import asyncio
import dataclasses
import os
import re
import unittest

from PyQt6.QtCore import (QCoreApplication, QMetaObject, QObject, Qt, pyqtProperty, pyqtSignal,
                          pyqtSlot)
from PyQt6.QtQml import QQmlComponent, QQmlEngine

from electrum import util
from electrum.lnchannel import Channel, ChannelBackup, ChannelState
from electrum.lnutil import ImportedChannelBackupStorage
from electrum.gui.qml.qechannellistmodel import QEChannelListModel, is_unacknowledged_incoming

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
        return ImportedChannelBackupStorage.from_bytes(  # BR-258: the core's one decoder (keyed or legacy)
            self.wallet.lnworker.decrypt_channel_backups(backup)[0]).channel_id().hex()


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


class TestTheDetection(_Case):
    """BR-78: the one condition the model and the background notifier share (qechannellistmodel.is_unacknowledged_incoming)"""

    async def test_incoming_own_acknowledged(self):
        inc, own = self.incoming(), self.own()
        self.assertIs(True, is_unacknowledged_incoming(self.wallet, inc))
        self.assertIs(False, is_unacknowledged_incoming(self.wallet, own))
        self.wallet.acknowledge_warning(KEY_PREFIX + inc.channel_id.hex())
        self.assertIs(False, is_unacknowledged_incoming(self.wallet, inc))


# --- cells Ш1-Ш10: the once-window's wiring in main.qml (linter: cut as text, then run) ---

def _cut_block(text: str, i: int) -> str:
    """from position i to the closing brace with the indentation of its line"""
    pad = text[text.rindex('\n', 0, i) + 1:i]
    end = text.index('\n' + pad + '}\n', i)
    return text[i:end + len(pad) + 2]


def _main_qml() -> str:
    with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'main.qml'), encoding='utf-8') as f:
        return f.read()


def _main_qml_blocks() -> list:
    """the once-window's blocks of main.qml, in the file's order (edit E8; BR-78: its queue, its functions), without
    the window's Component (QtQuick: measured by its own linter cell)"""
    main = _main_qml()
    starts = [
        main.index('QtObject {\n        id: incomingChannels\n'),
        main.index('function showIncomingChannelBackup('),
        main.index('function showNextIncomingChannel('),
        main.index('function acknowledgeIncomingChannel('),
        main.index('function incomingChannelLaterChosen('),
        main.index('function incomingChannelBackupChosen('),
        main.index('Connections {\n        target: Daemon.currentWallet && Daemon.currentWallet.isLightning ? '
                   'Daemon.currentWallet.channelModel : null\n'),
        # the Connections on Daemon holding onWalletLoaded
        main.rindex('Connections {\n        target: Daemon\n', 0, main.index('function onWalletLoaded()')),
    ]
    blocks = [_cut_block(main, i) for i in sorted(starts)]
    assert 'function onWalletLoaded()' in blocks[sorted(starts).index(starts[-1])]
    return blocks


class Recorder(QObject):
    def __init__(self):
        super().__init__()
        self.log = []

    @pyqtSlot()
    def startup(self):
        self.log.append(('startup',))

    @pyqtSlot(str, str)
    def window(self, key, backup):
        self.log.append(('window', key, backup))

    @pyqtSlot(str, str, str)
    def share(self, title, backup, help_text):
        self.log.append(('share', title, backup, help_text))

    @pyqtSlot()
    def open(self):
        self.log.append(('open',))

    @pyqtSlot()
    def cancelIncomingChannelNotification(self):  # AppController's slot (edit E12)
        self.log.append(('cancel',))


class WalletStandIn(QObject):
    """QEWallet's surface the blocks read: isLightning, channelModel, acknowledgeWarning (to the real wallet)"""

    def __init__(self, wallet, model, recorder, name):
        super().__init__()
        self._wallet, self._model, self._recorder, self._name = wallet, model, recorder, name

    @pyqtProperty(bool, constant=True)
    def isLightning(self):
        return True

    @pyqtProperty(QObject, constant=True)
    def channelModel(self):
        return self._model

    @pyqtSlot(str)
    def acknowledgeWarning(self, key):
        self._recorder.log.append(('ack', key, self._name))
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


# the stand-ins of what the blocks call outside themselves: the window's Component (records the item it gets and
# opens; fails as many times as failCreates says), the share window (a fresh object with a `closed` signal each time),
# startup warnings; and the two buttons of the window and the close of the share window, as functions to invoke
WRAPPER = '''import QtQml
QtObject {
    id: app
    property var _loadingWalletContext: null
    property var items: []
    property int failCreates: 0
    property QtObject lastShare: null
    property QtObject _dialog: QtObject { function open() { Recorder.open() } }
    property QtObject incomingChannelDialog: QtObject {
        function createObject(parent, props) {
            if (app.failCreates > 0) {
                app.failCreates -= 1
                return null
            }
            app.items.push(props.item)
            Recorder.window(props.item.key, props.item.backup)
            return app._dialog
        }
    }
    property Component _shareComponent: Component {
        QtObject {
            signal closed()
            function open() { Recorder.open() }
        }
    }
    property QtObject genericShareDialog: QtObject {
        function createObject(parent, props) {
            Recorder.share(props.title, props.text_qr, props.text_help)
            app.lastShare = app._shareComponent.createObject(app)
            return app.lastShare
        }
    }
    function showStartupWarnings() { Recorder.startup() }
    function later() { app.incomingChannelLaterChosen(app.items[app.items.length - 1]) }
    function backup() { app.incomingChannelBackupChosen(app.items[app.items.length - 1]) }
    function closeShare() { app.lastShare.closed() }
%s
}
'''


class TestOnceWindowWiring(_Case):
    """linter harness that executes: reads components_m3/main.qml as text (the once-window's blocks), then RUNS the cut
    functions and Connections in a real QQmlEngine over a stand-in Daemon, real models of two wallets (A gets the
    incoming channels), a recorder in place of the windows and of AppController — the cells measure the behaviour of
    the cut code, not only its text. A button of the window is pressed by calling the function it calls (its own
    linter cell checks that it calls exactly that function)."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.recorder = Recorder()
        self.daemon = DaemonStandIn()
        self.model_a, self.signals_a = self.model(self.wallet)
        self.model_b, _ = self.model(self.alice_lw.wallet)
        self.wallet_a = WalletStandIn(self.wallet, self.model_a, self.recorder, 'A')
        self.wallet_b = WalletStandIn(self.alice_lw.wallet, self.model_b, self.recorder, 'B')
        self.engine = QQmlEngine()
        self.engine.rootContext().setContextProperty('Daemon', self.daemon)
        self.engine.rootContext().setContextProperty('Recorder', self.recorder)
        self.engine.rootContext().setContextProperty('AppController', self.recorder)
        self.qml_errors = []
        self.engine.warnings.connect(lambda warnings: self.qml_errors.extend(w.toString() for w in warnings))
        blocks = []
        for n, block in enumerate(_main_qml_blocks()):
            blocks.append(block if block.lstrip().startswith('function') else 'property QtObject _b%d: %s' % (n, block))
        component = QQmlComponent(self.engine)
        component.setData((WRAPPER % '\n'.join(blocks)).encode(), self.engine.baseUrl())
        self.assertEqual([], [e.toString() for e in component.errors()])
        self.root = component.create()
        self.assertIsNotNone(self.root, [e.toString() for e in component.errors()])
        # the warnings of making the blocks (the stand-in Daemon has not every signal they listen to) are not the cells'
        del self.qml_errors[:]

    def tearDown(self):
        del self.root
        self.engine.deleteLater()
        super().tearDown()

    def settle(self):
        for _ in range(5):
            QCoreApplication.processEvents()

    def press(self, name):
        """'later', 'backup' (the window's buttons) or 'closeShare' (the share window closed)"""
        n = len(self.recorder.log)
        QMetaObject.invokeMethod(self.root, name, Qt.ConnectionType.DirectConnection)
        self.settle()
        return self.recorder.log[n:]

    def log(self) -> list:
        return [entry for entry in self.recorder.log if entry[0] != 'startup']

    def kinds(self) -> list:
        return [entry[0] for entry in self.log()]

    def acked(self) -> list:
        return [k for k in self.wallet.db.get('acknowledged_warnings', []) if k.startswith(KEY_PREFIX)]

    async def test_the_window_once_through_both_paths(self):  # Ш1 (BR-78: acknowledged when closed)
        self.daemon.load(self.wallet_b)
        self.settle()
        self.assertEqual([('startup',)], self.recorder.log)
        # an incoming channel of wallet A while B is the current one: nobody shows it
        inc = self.incoming()
        cid = inc.channel_id.hex()
        await self.fire(self.wallet, inc)
        self.settle()
        self.assertEqual([], self.log())
        # back to A (a real walletLoaded): its window; nothing acknowledged before the user closes it
        self.daemon.load(self.wallet_a)
        self.settle()
        self.assertEqual(['window', 'open'], self.kinds())
        self.assertEqual(KEY_PREFIX + cid, self.log()[0][1])
        self.assertEqual(cid, self.channel_of(self.log()[0][2]))  # the backup of THIS channel (review B, N1)
        self.assertEqual([], self.acked())
        # Later: the key of this channel into wallet A, the notification off the shade
        self.press('later')
        self.assertEqual(['window', 'open', 'ack', 'cancel'], self.kinds())
        self.assertEqual(('ack', KEY_PREFIX + cid, 'A'), self.log()[2])
        self.assertEqual([KEY_PREFIX + cid], self.acked())
        # more events, B and back to A: no second window for it
        await self.fire(self.wallet, inc)
        self.daemon.load(self.wallet_b)
        self.settle()
        self.daemon.load(self.wallet_a)
        self.settle()
        await self.fire(self.wallet, inc)
        self.settle()
        self.assertEqual(4, len(self.log()))
        self.assertEqual([], self.qml_errors)

    async def test_backup_acknowledges_then_shows_the_backup(self):  # Ш3
        self.daemon.load(self.wallet_a)
        self.settle()
        inc = self.incoming()
        cid = inc.channel_id.hex()
        await self.fire(self.wallet, inc)  # A is the current one: its window at once (the Connections on the model)
        self.settle()
        self.assertEqual(['window', 'open'], self.kinds())
        self.assertEqual([], self.acked())
        self.press('backup')
        self.assertEqual(['window', 'open', 'ack', 'cancel', 'share', 'open'], self.kinds())
        self.assertEqual(('ack', KEY_PREFIX + cid, 'A'), self.log()[2])
        share = self.log()[4]
        self.assertEqual('Save Channel Backup', share[1])
        self.assertEqual(cid, self.channel_of(share[2]))
        self.assertEqual('To prevent fund losses, please save this backup on another device.', share[3])
        self.assertEqual([KEY_PREFIX + cid], self.acked())
        self.assertEqual([], self.qml_errors)

    async def test_an_announcement_again_while_the_window_is_open(self):  # Ш4
        self.daemon.load(self.wallet_a)
        self.settle()
        inc = self.incoming()
        await self.fire(self.wallet, inc)
        self.settle()
        self.assertEqual(['window', 'open'], self.kinds())
        # not acknowledged yet: A -> B -> A announces it again (announceIncomingChannels), and another event comes
        self.daemon.load(self.wallet_b)
        self.settle()
        self.daemon.load(self.wallet_a)
        self.settle()
        await self.fire(self.wallet, inc)
        self.settle()
        self.assertEqual(2, len(self.signals_a))  # the model did announce it twice (the event, the load)
        self.assertEqual(['window', 'open'], self.kinds())  # one window all the same
        self.assertEqual([], self.qml_errors)

    async def test_two_channels_one_window_at_a_time(self):  # Ш5
        self.daemon.load(self.wallet_a)
        self.settle()
        inc1, inc2 = self.incoming(), self.incoming()
        await self.fire(self.wallet, inc1)
        await self.fire(self.wallet, inc2)
        self.settle()
        self.assertEqual(['window', 'open'], self.kinds())  # the second waits
        self.assertEqual(KEY_PREFIX + inc1.channel_id.hex(), self.log()[0][1])
        # Backup on the first: the share window, and still not the second window over it
        self.press('backup')
        self.assertEqual(['window', 'open', 'ack', 'cancel', 'share', 'open'], self.kinds())
        # the share window closed: now the second
        self.press('closeShare')
        self.assertEqual(['window', 'open', 'ack', 'cancel', 'share', 'open', 'window', 'open'], self.kinds())
        self.assertEqual(KEY_PREFIX + inc2.channel_id.hex(), self.log()[6][1])
        self.assertEqual(inc2.channel_id.hex(), self.channel_of(self.log()[6][2]))
        self.press('later')
        self.assertEqual(sorted([KEY_PREFIX + inc1.channel_id.hex(), KEY_PREFIX + inc2.channel_id.hex()]),
                         sorted(self.acked()))
        self.assertEqual([], self.qml_errors)

    async def test_a_window_never_closed_comes_again(self):  # Ш6: the process killed before the user saw it
        self.daemon.load(self.wallet_a)
        self.settle()
        inc = self.incoming()
        await self.fire(self.wallet, inc)
        self.settle()
        self.assertEqual(['window', 'open'], self.kinds())
        # the app dies here: no button was pressed. The next start: a new model of the same wallet announces it
        self.assertEqual([], self.acked())
        model, signals = self.model(self.wallet)
        model.announceIncomingChannels()
        self.assertEqual([inc.channel_id.hex()], [s[0] for s in signals])
        self.assertEqual([], self.qml_errors)

    async def test_the_key_goes_to_the_wallet_of_the_announcement(self):  # Ш7
        self.daemon.load(self.wallet_a)
        self.settle()
        inc1, inc2 = self.incoming(), self.incoming()
        await self.fire(self.wallet, inc1)
        await self.fire(self.wallet, inc2)
        self.settle()
        # the user loads wallet B while the first window is open and the second waits in the queue
        self.daemon.load(self.wallet_b)
        self.settle()
        self.press('later')
        self.press('later')
        acks = [entry for entry in self.log() if entry[0] == 'ack']
        self.assertEqual([('ack', KEY_PREFIX + inc1.channel_id.hex(), 'A'),
                          ('ack', KEY_PREFIX + inc2.channel_id.hex(), 'A')], acks)
        self.assertEqual([], [k for k in self.alice_lw.wallet.db.get('acknowledged_warnings', [])
                              if k.startswith(KEY_PREFIX)])
        self.assertEqual([], self.qml_errors)

    async def test_a_window_that_could_not_be_made_comes_again(self):  # Ш8
        self.root.setProperty('failCreates', 1)
        self.daemon.load(self.wallet_a)
        self.settle()
        inc = self.incoming()
        await self.fire(self.wallet, inc)
        self.settle()
        self.assertEqual([], self.kinds())  # the window could not be made
        self.assertEqual(1, len(self.signals_a))
        # the next load of the wallet announces it again, and now it is shown
        self.daemon.load(self.wallet_b)
        self.settle()
        self.daemon.load(self.wallet_a)
        self.settle()
        self.assertEqual(['window', 'open'], self.kinds())
        self.assertEqual(KEY_PREFIX + inc.channel_id.hex(), self.log()[0][1])
        self.assertEqual([], self.qml_errors)

    async def test_a_wallet_gone_meanwhile_does_not_stop_the_queue(self):  # Ш9 (edit E14)
        gone = WalletStandIn(self.wallet, self.model_a, self.recorder, 'gone')
        self.daemon.load(gone)
        self.settle()
        inc1, inc2 = self.incoming(), self.incoming()
        await self.fire(self.wallet, inc1)
        await self.fire(self.wallet, inc2)
        self.settle()
        self.assertEqual(['window', 'open'], self.kinds())
        # the QEWallet of both items is destroyed (as a rename does: deleteLater), the user presses Later
        self.daemon.load(self.wallet_b)
        self.settle()
        delete_qobject(gone)
        self.settle()
        self.press('later')
        # nothing written for the first (its wallet is gone), the window closed all the same and the second is shown
        self.assertEqual(['window', 'open', 'cancel', 'window', 'open'], self.kinds())
        self.assertEqual(KEY_PREFIX + inc2.channel_id.hex(), self.log()[3][1])
        self.assertEqual([], self.acked())
        self.assertEqual([], self.qml_errors)

    async def test_a_window_closed_without_a_write_comes_again_on_the_next_load(self):  # review B N5, hb5 (plan v2 R6')
        gone = WalletStandIn(self.wallet, self.model_a, self.recorder, 'gone')
        self.daemon.load(gone)
        self.settle()
        inc = self.incoming()
        await self.fire(self.wallet, inc)
        self.settle()
        self.assertEqual(['window', 'open'], self.kinds())
        self.daemon.load(self.wallet_b)
        self.settle()
        delete_qobject(gone)
        self.settle()
        self.press('later')  # nothing written: its wallet is gone; the key leaves the set all the same
        self.assertEqual([], self.acked())
        # the wallet loaded again (a new QEWallet over it): not acknowledged, so its window again
        self.daemon.load(self.wallet_a)
        self.settle()
        self.assertEqual(['window', 'open', 'cancel', 'window', 'open'], self.kinds())
        self.assertEqual(KEY_PREFIX + inc.channel_id.hex(), self.log()[3][1])
        self.assertEqual([], self.qml_errors)

    async def test_a_new_channel_after_the_window_was_closed(self):  # Ш11 (the implementer's own mutation: k = 0)
        self.daemon.load(self.wallet_a)
        self.settle()
        inc1 = self.incoming()
        await self.fire(self.wallet, inc1)
        self.settle()
        self.press('later')
        self.assertEqual(['window', 'open', 'ack', 'cancel'], self.kinds())
        # the queue is empty and no window is open: the next channel's window comes at once
        inc2 = self.incoming()
        await self.fire(self.wallet, inc2)
        self.settle()
        self.assertEqual(['window', 'open', 'ack', 'cancel', 'window', 'open'], self.kinds())
        self.assertEqual(KEY_PREFIX + inc2.channel_id.hex(), self.log()[4][1])
        self.assertEqual([], self.qml_errors)


class TestTheWindowItself(unittest.TestCase):
    """linter: reads components_m3/main.qml as text — the window's Component (Ш10): only its two buttons close it,
    Backup first (the right end of the row), each button keeps the item, closes the window and calls its function."""

    def test_the_component(self):
        main = _main_qml()
        block = _cut_block(main, main.index('Component {\n        id: incomingChannelDialog\n'))
        lines = [x.strip() for x in block.split('\n')]
        for line in ('M3Dialog {', 'property var item', 'allowClose: false', "iconName: 'warning'",
                     "title: qsTranslate('Channels', 'Channel opened to you')", 'onClosed: destroy()'):
            with self.subTest(line=line):
                self.assertIn(line, lines)
        self.assertEqual(2, block.count('M3Button {'))
        buttons = block[block.index('buttons: ['):]
        i = buttons.index('M3Button {')
        j = buttons.index('M3Button {', i + 1)
        first, second = buttons[i:j], buttons[j:]
        for button, text, fn in ((first, "qsTranslate('ChannelDetails', 'Backup')", 'incomingChannelBackupChosen'),
                                 (second, "qsTranslate('Channels', 'Later')", 'incomingChannelLaterChosen')):
            with self.subTest(fn=fn):
                self.assertIn('text: ' + text, [x.strip() for x in button.split('\n')])
                clicked = _cut_block(button, button.index('onClicked: {'))
                self.assertEqual(1, button.count('onClicked'))
                self.assertEqual(['onClicked: {', 'var item = incomingDialog.item', 'incomingDialog.close()',
                                  'app.%s(item)' % fn, '}'], [x.strip() for x in clicked.split('\n') if x.strip()])
        self.assertIn("text: qsTranslate('Channels', 'Another node opened a channel to you. This channel cannot be "
                      "recovered from your seed.')", block)
        self.assertIn("+ ' ' + qsTranslate('Channels', 'Save its backup on another device: without it, the funds in "
                      "this channel can be lost together with this device.')", block)
