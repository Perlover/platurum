"""Platurum (BR-821, track emu-daily): the thread of an SQL store (electrum/sql_db.py) and the end of the asyncio loop.

A real SqlDB on a real file, a real loop in a thread of its own. The app's quit closes the loop first, and the thread of a
store nobody stopped (the background check's) ends after it: it must end without an error, what was written committed.
- the loop closed while the thread waits for a request: the last call of run_sql meets a closed loop;
- the loop closed while a request runs: its outcome meets a closed loop, before the last commit;
- a request that fails there: the same, by the other branch;
- the loop runs: a stopped store still says so (channel_db and the background check wait for it), and not before the last
  commit: who waited finds everything in the file.
The order is produced by gates, never by a pause.
"""
import asyncio
import os
import queue
import shutil
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

from electrum.sql_db import SqlDB, sql

BOUND_S = 20      # a hang guard


class Store(SqlDB):
    def create_database(self):
        self.running, self.go_on = threading.Event(), threading.Event()
        self.conn.execute('CREATE TABLE words (word TEXT)')
        self.conn.commit()

    @sql
    def add(self, word):
        self.conn.execute('INSERT INTO words VALUES (?)', (word,))

    @sql
    def add_and_wait(self, word, error=None):
        self.conn.execute('INSERT INTO words VALUES (?)', (word,))
        self.running.set()
        self.go_on.wait(BOUND_S)
        if error:
            raise error


class GatedQueue(queue.Queue):
    """no request ever; the thread stands in `get` until it is let go"""

    def __init__(self):
        super().__init__()
        self.waited, self.let_go = threading.Event(), threading.Event()

    def get(self, block=True, timeout=None):
        self.waited.set()
        self.let_go.wait(BOUND_S)
        raise queue.Empty()


class HeldCommit:
    """the store's connection, its commit held until somebody was told of the end (then too early), 1 s at most"""

    def __init__(self, conn, told):
        self.conn, self.told, self.closed = conn, told, False

    def __getattr__(self, name):
        return getattr(self.conn, name)

    def commit(self):
        self.told.wait(1)
        self.conn.commit()

    def close(self):
        self.conn.close()
        self.closed = True


class TestTheEndOfTheThread(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, 'store')
        self.errors = []
        patch = mock.patch('threading.excepthook', lambda args: self.errors.append(repr(args.exc_value)))
        patch.start()
        self.addCleanup(patch.stop)
        self.loop = asyncio.new_event_loop()
        self.loop_thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.loop_thread.start()
        self.store = None
        self.addCleanup(self.join_store)      # after the loop is closed, before the folder goes: no thread outlives its cell
        self.addCleanup(self.close_loop)
        self.store = self.in_loop(self.new_store())

    async def new_store(self):
        return Store(self.loop, self.path)

    def in_loop(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(BOUND_S)

    async def request(self, func, *args):
        """the request put into the queue; its future is not waited for"""
        func(*args)

    async def awaited(self, func, *args):
        await func(*args)

    def close_loop(self):
        if self.loop.is_closed():
            return
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.loop_thread.join(BOUND_S)
        self.loop.close()

    def join_store(self):
        if self.store is not None:
            self.store.sql_thread.join(BOUND_S)
            self.assertFalse(self.store.sql_thread.is_alive())

    def words(self):
        """what another connection reads in the file"""
        conn = sqlite3.connect(self.path)
        try:
            return [w for (w,) in conn.execute('SELECT word FROM words ORDER BY rowid')]
        finally:
            conn.close()

    def outcome(self):
        """the thread waited to its end: (it is over, what it raised, the words in the file)"""
        self.store.sql_thread.join(BOUND_S)
        return not self.store.sql_thread.is_alive(), self.errors, self.words()

    def test_a_loop_closed_before_the_thread_ends(self):
        self.in_loop(self.awaited(self.store.add, 'kept'))
        gate = GatedQueue()
        self.store.db_requests = gate
        self.assertTrue(gate.waited.wait(BOUND_S))
        self.close_loop()
        gate.let_go.set()
        self.assertEqual((True, [], ['kept']), self.outcome())

    def closed_while_a_request_runs(self, error):
        self.in_loop(self.awaited(self.store.add, 'first'))
        self.in_loop(self.request(self.store.add_and_wait, 'second', error))
        self.assertTrue(self.store.running.wait(BOUND_S))
        self.close_loop()
        self.store.go_on.set()
        return self.outcome()

    def test_a_loop_closed_while_a_request_runs(self):
        self.assertEqual((True, [], ['first', 'second']), self.closed_while_a_request_runs(None))

    def test_a_loop_closed_while_a_request_fails(self):
        self.assertEqual((True, [], ['first', 'second']), self.closed_while_a_request_runs(ValueError('refused')))

    def test_a_store_stopped_while_the_loop_runs_says_so(self):
        async def stop():
            await self.store.add('kept')
            before = self.store.stopped_event.is_set()
            self.store.stop()
            await asyncio.wait_for(self.store.stopped_event.wait(), BOUND_S)
            return before, self.store.stopped_event.is_set()
        self.assertEqual((False, True), self.in_loop(stop()))
        self.assertEqual((True, [], ['kept']), self.outcome())

    def test_the_end_is_said_after_the_last_commit(self):
        told = threading.Event()

        async def stop():
            await self.store.add('kept')
            self.store.conn = HeldCommit(self.store.conn, told)
            self.store.stop()
            await asyncio.wait_for(self.store.stopped_event.wait(), BOUND_S)
            try:
                return self.words(), self.store.conn.closed
            finally:
                told.set()
        self.assertEqual((['kept'], True), self.in_loop(stop()))

    def test_another_error_of_the_call_is_not_hidden(self):
        """only a CLOSED loop is passed over: a RuntimeError of an open one goes on"""
        with mock.patch.object(self.loop, 'call_soon_threadsafe', side_effect=RuntimeError('another')):
            with self.assertRaisesRegex(RuntimeError, 'another'):
                self.store._tell_loop(lambda: None)


if __name__ == '__main__':
    unittest.main()
