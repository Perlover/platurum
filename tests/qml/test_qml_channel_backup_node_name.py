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

Measured: the row's title before and after the event, the emissions of `stateChanged` and `changed`, and the calls of
the gate's `_evaluate` (a counting wrapper over the real method). Waits are hang guards; every assertion reads a state
the code produced. Expected texts: the English source of the row by hand, the key = the start of the node id of the
scene's channel in hex, as the row's fallback writes it (by hand), names made up here.
"""
import asyncio
import threading

from PyQt6.QtCore import QCoreApplication, QUrl
from PyQt6.QtQml import QQmlComponent, QQmlEngine

from electrum import util

from . import test_qml_channel_backup_writer as W

ROW = 'The channel with {} is waiting for its backup'
QML = b"""
import QtQml
QtObject {
    property string title: backup.state.title
}
"""


class TestTheStateRowNamesTheNode(W._Case):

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
        engine = QQmlEngine()
        engine.rootContext().setContextProperty('backup', b)
        component = QQmlComponent(engine)
        component.setData(QML, QUrl())
        row = component.create()
        self.assertEqual([], [e.toString() for e in component.errors()])
        self.addCleanup(lambda: (row.deleteLater(), engine.deleteLater()))
        self._keep = (engine, component, row)
        counts = {'stateChanged': 0, 'changed': 0}
        b.stateChanged.connect(lambda: counts.__setitem__('stateChanged', counts['stateChanged'] + 1))
        b.changed.connect(lambda: counts.__setitem__('changed', counts['changed'] + 1))
        evaluated = []
        real = g._evaluate

        def counting(gate):
            evaluated.append(gate.cid)
            return real(gate)
        g._evaluate = counting
        return chan, b, g, names, row, counts, evaluated

    async def event(self, name):
        util.trigger_callback(name)
        for _ in range(5):
            await asyncio.sleep(0)
        for _ in range(3):
            QCoreApplication.processEvents()

    async def settle(self):
        for _ in range(5):
            await asyncio.sleep(0)
        for _ in range(3):
            QCoreApplication.processEvents()
        for _ in range(5):
            await asyncio.sleep(0)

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
        b.stateChanged.connect(
            lambda: order.append(('stateChanged', threading.current_thread() is threading.main_thread())))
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
