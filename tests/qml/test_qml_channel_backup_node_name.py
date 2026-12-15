"""Platurum, BR-569: the channel backup's state row names a node by its key until the network map is loaded; when the
map gives the name (the core's events gossip_db_loaded and ln_gossip_sync_progress, as BR-559 for the channel list),
the row shows the name — and the opening gate is NOT evaluated again for it.

Behaviour (real objects): the scene of track open-gate's restart cells (tests/qml/test_qml_channel_backup_writer.py,
TestTheOpenGate.restart — reused, not copied): the real QEChannelBackup and the real QEChannelGate over the suite's
wallet, an own opening that waited (its mark saved more than a day ago), so the row of state 1 «The channel with
<node> is waiting for its backup» stands and its gate is pending (not live, unresolved) — exactly the gate
QEChannelGate._on_backup_changed evaluates again on `changed`. The map is the alias source of the lnworker
(`lnpeermgr.get_node_alias`, a dict the cell fills, as test_home_pending.py does for BR-559); the events go through the
core's own util.trigger_callback. The row's text is read through a real QML binding (`backup.state.title` in a QtObject
of a QQmlEngine), so it is the text the notify signal makes QML read again.

Fix round 1 of the review (notes/tracks/polish-121/review-1.md):
- F1: several readers of the row. The map's loader puts the names in before it fires its events; a page opened in that
  window (the backup page, a channel's page) reads the row with the name already, while the row of the Channels tab,
  bound since the start, still shows the key — the event must still draw it again (two real bindings over one object).
- F2: the node in the row's LINES (`_node_name`: states 2-5 and the gate's reason line), not only in the gate's title
  (`_node_alias`). TestTheStopLineNamesTheNode: a place stopped as `state_ahead` at the start — the stop the store kept
  from the last process, the row before the first round (the object is not started, so no round judges the place
  again) — state 5, whose title names no node and whose first line does.
- The order of the comparison's reset: `changed` comes on the GUI thread (a new look at the package) and from another
  thread (the gate's «Yes» records the share on the asyncio thread: QEChannelGate._act_on_loop → record_shared); after
  either, a later map event still draws the row.

Measured: the row's title or first line before and after the event, the emissions of `stateChanged` and `changed`, and
the calls of the gate's `_evaluate` (a counting wrapper over the real method). Waits are hang guards; every assertion
reads a state the code produced. Expected texts: the English source of the row and of the stop's line by hand, the key
= the start of the node id of the scene's channel in hex, as the row's fallback writes it (by hand), names made up here.
"""
import asyncio
import threading

from PyQt6.QtCore import QCoreApplication, Qt, QUrl
from PyQt6.QtQml import QQmlComponent, QQmlEngine

from electrum import util
from electrum.gui.qml.qechannelbackup import update_store

from . import test_qml_channel_backup_writer as W

ROW = 'The channel with {} is waiting for its backup'
QML = b"""
import QtQml
QtObject {
    property string title: backup.state.title
}
"""
WAITING = 'Changes waiting to be saved'
AHEAD = ('{} holds a newer state of the channel with {} than this phone has. Nothing is overwritten. Do not force-close '
         'the channel from this phone: ask the node to close it.')
LINE = b"""
import QtQml
QtObject {
    property string title: backup.state.title
    property string line: backup.state.lines[0]
}
"""


class _NameCase(W._Case):

    def reader(self, b, qml=QML):
        """a real QML binding over the object (a QtObject of its own engine): a reader of the row as QML reads it"""
        engine = QQmlEngine()
        engine.rootContext().setContextProperty('backup', b)
        component = QQmlComponent(engine)
        component.setData(qml, QUrl())
        obj = component.create()
        self.assertEqual([], [e.toString() for e in component.errors()])
        self.addCleanup(lambda: (obj.deleteLater(), engine.deleteLater()))
        self._keep = getattr(self, '_keep', []) + [(engine, component, obj)]
        return obj

    def count(self, b):
        counts = {'stateChanged': 0, 'changed': 0}
        b.stateChanged.connect(lambda: counts.__setitem__('stateChanged', counts['stateChanged'] + 1))
        b.changed.connect(lambda: counts.__setitem__('changed', counts['changed'] + 1))
        return counts

    async def event(self, name):
        util.trigger_callback(name)
        await self.settle()  # review I1: ends with turns of the loop — an `_evaluate` a `changed` posted has run

    async def settle(self):
        for _ in range(5):
            await asyncio.sleep(0)
        for _ in range(3):
            QCoreApplication.processEvents()
        for _ in range(5):
            await asyncio.sleep(0)


class TestTheStateRowNamesTheNode(_NameCase):

    recorder = W.TestTheOpenGate.recorder
    gate = W.TestTheOpenGate.gate
    restart = W.TestTheOpenGate.restart

    async def scene(self):
        """the restart scene with an empty map; returns (chan, backup, gate, names, row, counts, evaluated)"""
        lw = self.alice()
        names = {}
        lw.lnpeermgr.get_node_alias = lambda node_id: names.get(bytes(node_id))
        chan, b, g, log, patches = await self.restart(lw, since_ago=25 * 3600)
        self.addCleanup(lambda: [p.stop() for p in reversed(patches)])
        await self.until(lambda: b.state_view().number == 1)
        await asyncio.sleep(1.0)  # the first rounds of the backup and the gate end before anything is counted
        QCoreApplication.processEvents()
        row = self.reader(b)
        counts = self.count(b)
        evaluated = []
        real = g._evaluate

        def counting(gate):
            evaluated.append(gate.cid)
            return real(gate)
        g._evaluate = counting
        return chan, b, g, names, row, counts, evaluated

    async def test_the_map_loads_the_row_names_the_node_the_gate_is_not_evaluated(self):
        chan, b, g, names, row, counts, evaluated = await self.scene()
        key = chan.node_id.hex()[:16]
        with self.subTest('name.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual(ROW.format(key), row.property('title'))   # the row built before the map: the key
        names[bytes(chan.node_id)] = 'Alice node'
        await self.event('gossip_db_loaded')
        with self.subTest('name.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual(ROW.format('Alice node'), row.property('title'))
        with self.subTest('name.a3'):   # (rule 1: each assertion red on its own)
            self.assertEqual(({'stateChanged': 1, 'changed': 0}, []), (counts, evaluated))
        # the counter counts: an ordinary `changed` (a new look at the package) evaluates the pending gate again, and
        # the row still follows it
        b.refresh_package()
        await self.settle()
        with self.subTest('name.a4'):   # (rule 1: each assertion red on its own)
            self.assertEqual(({'stateChanged': 2, 'changed': 1}, [chan.channel_id]), (counts, evaluated))

    async def test_a_page_read_while_the_map_loads_does_not_keep_the_name_from_the_row(self):  # review F1 (probe P3)
        chan, b, g, names, row, counts, evaluated = await self.scene()
        key = chan.node_id.hex()[:16]
        names[bytes(chan.node_id)] = 'Erin node'   # the loader has read the names; its events come after the policies
        page = self.reader(b)   # the backup page (or a channel's page) opened in that window: its first read
        with self.subTest('window.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual((ROW.format(key), ROW.format('Erin node')), (row.property('title'), page.property('title')))
        await self.event('gossip_db_loaded')
        with self.subTest('window.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual((ROW.format('Erin node'), ROW.format('Erin node'), {'stateChanged': 1, 'changed': 0}, []),
                             (row.property('title'), page.property('title'), counts, evaluated))

    async def test_a_sync_batch_draws_the_row_only_when_its_text_changed(self):
        chan, b, g, names, row, counts, evaluated = await self.scene()
        await self.event('ln_gossip_sync_progress')   # the map knows no name yet: the text is the same
        with self.subTest('sync.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual({'stateChanged': 0, 'changed': 0}, counts)
        names[bytes(chan.node_id)] = 'Bob node'
        await self.event('ln_gossip_sync_progress')
        with self.subTest('sync.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual((ROW.format('Bob node'), {'stateChanged': 1, 'changed': 0}),
                             (row.property('title'), counts))
        await self.event('ln_gossip_sync_progress')   # the next batch: the name is the same
        await self.event('gossip_db_loaded')
        with self.subTest('sync.a3'):   # (rule 1: each assertion red on its own)
            self.assertEqual(({'stateChanged': 1, 'changed': 0}, []), (counts, evaluated))
        names[bytes(chan.node_id)] = 'Bob node 2'   # a node announcement renames it while the map syncs
        await self.event('ln_gossip_sync_progress')
        with self.subTest('sync.a4'):   # (rule 1: each assertion red on its own)
            self.assertEqual((ROW.format('Bob node 2'), {'stateChanged': 2, 'changed': 0}, []),
                             (row.property('title'), counts, evaluated))

    async def test_the_event_of_another_thread_draws_on_the_gui_thread(self):
        # in the app the core's callbacks run on the asyncio thread, not the GUI thread: the handler only posts
        chan, b, g, names, row, counts, evaluated = await self.scene()
        order = []
        # Direct: the recorder runs on the thread that emits (a default connection would queue the lambda to the
        # thread that connected it, the main one, and report True whatever thread emitted — re-review R1)
        b.stateChanged.connect(
            lambda: order.append(('stateChanged', threading.current_thread() is threading.main_thread())),
            Qt.ConnectionType.DirectConnection)
        names[bytes(chan.node_id)] = 'Carol node'

        def core():
            b._on_map_event()
            order.append(('returned', threading.current_thread() is threading.main_thread()))
        t = threading.Thread(target=core, name='core-loop')
        t.start()
        t.join(5)
        await self.settle()
        with self.subTest('thread.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual([('returned', False), ('stateChanged', True)], order)
        with self.subTest('thread.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual((ROW.format('Carol node'), []), (row.property('title'), evaluated))


class TestTheStopLineNamesTheNode(_NameCase):
    """review F2 and the order of the reset: the node in the row's first line (state 5, a place stopped as `state_ahead`)"""
    maxDiff = None  # a red shows the whole line

    async def scene(self):
        """returns (chan, backup, names, row, counts): the row is read through a real binding of its title and first line"""
        lw = self.alice()
        names = {}
        lw.lnpeermgr.get_node_alias = lambda node_id: names.get(bytes(node_id))
        chan, _theirs = self.pair(lw, own=True)
        self.add_place(lw, self.file('backup.txt'))

        def stopped(st):  # the stop as the writer stores it: the channel and the node of the file's newer state
            st['places'][0].update(error='state_ahead', error_cid=chan.channel_id.hex(), error_node=chan.node_id.hex())
        update_store(lw.wallet.db, stopped)
        b = self.make(lw, start=False)
        await self.settle()
        row = self.reader(b, LINE)
        counts = self.count(b)
        return chan, b, names, row, counts

    async def test_the_line_of_a_stopped_place_names_the_node_once_the_map_loads(self):  # review F2 (probe P1)
        chan, b, names, row, counts = await self.scene()
        key = chan.node_id.hex()[:16]
        with self.subTest('line.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual((WAITING, AHEAD.format('backup.txt', key)), (row.property('title'), row.property('line')))
        names[bytes(chan.node_id)] = 'Dave node'
        await self.event('gossip_db_loaded')
        with self.subTest('line.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual((WAITING, AHEAD.format('backup.txt', 'Dave node'), {'stateChanged': 1, 'changed': 0}),
                             (row.property('title'), row.property('line'), counts))

    async def test_a_changed_on_the_gui_thread_keeps_the_next_map_event(self):
        chan, b, names, row, counts = await self.scene()
        b.refresh_package()   # `changed` on the GUI thread: the row is told and reads again
        await self.settle()
        names[bytes(chan.node_id)] = 'Frank node'
        await self.event('gossip_db_loaded')
        with self.subTest('order.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual((AHEAD.format('backup.txt', 'Frank node'), {'stateChanged': 2, 'changed': 1}),
                             (row.property('line'), counts))

    async def test_a_changed_of_another_thread_keeps_the_next_map_event(self):
        # the gate's «Yes» records the share on the asyncio thread (QEChannelGate._act_on_loop → record_shared)
        chan, b, names, row, counts = await self.scene()
        order = []
        # Direct: the recorder runs on the thread that emits (a default connection would queue the lambda to the
        # thread that connected it, the main one, and report True whatever thread emitted — re-review R1)
        b.stateChanged.connect(
            lambda: order.append(('stateChanged', threading.current_thread() is threading.main_thread())),
            Qt.ConnectionType.DirectConnection)

        def core():
            b.record_shared(frozenset([chan.channel_id]))
            order.append(('returned', threading.current_thread() is threading.main_thread()))
        t = threading.Thread(target=core, name='core-loop')
        t.start()
        t.join(5)
        await self.settle()
        names[bytes(chan.node_id)] = 'Grace node'
        await self.event('gossip_db_loaded')
        with self.subTest('order.b1'):   # (rule 1: each assertion red on its own)
            self.assertEqual([('returned', False), ('stateChanged', True), ('stateChanged', True)], order)
        with self.subTest('order.b2'):   # (rule 1: each assertion red on its own)
            self.assertEqual((AHEAD.format('backup.txt', 'Grace node'), {'stateChanged': 2, 'changed': 1}),
                             (row.property('line'), counts))
