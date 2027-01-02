"""QEWallet.broadcast marks every transaction it has on its way to the server (`_broadcasts`): the one place that knows of all
of them - a payment, a fee bump, a cancellation, a sweep, the button of the transaction page.

Real objects, no server: a real wallet and its real QEWallet, the real coroutine on the test's loop; the `network` of the
wallet is a stand-in whose broadcast_transaction waits until the cell lets it go, and then answers as the cell says (the
harness of test_qml_send_outcome).
Expected values: literals.
"""
import asyncio
import threading
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from electrum.gui.qml import qewallet as qewallet_module
from electrum.invoices import Invoice, PR_BROADCAST, PR_BROADCASTING, PR_UNPAID
from electrum.network import BestEffortRequestFailed
from electrum.transaction import PartialTxOutput

from .test_qml_send_outcome import Refused, _SendCase


class _SlowNet:

    def __init__(self):
        self.sent = []   # one future per call: its answer
        self.tasks = []

    async def broadcast_transaction(self, tx, *, timeout=None):
        answer = asyncio.get_running_loop().create_future()
        self.sent.append(answer)
        self.tasks.append(asyncio.current_task())
        await answer


class TestTheMarks(_SendCase):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.w, self.qw, _net = await self.funded()
        fin = self.finalizer(self.qw)
        self.tx = self.w.sign_transaction(fin._tx, None, ignore_warnings=True)
        self.assertTrue(self.tx.is_complete())
        self.net = self.w.network = _SlowNet()
        self.told = []
        self.qw.broadcastSucceeded.connect(lambda txid: self.told.append(('sent', self.marks())))
        self.qw.broadcastFailed.connect(lambda *_a: self.told.append(('failed', self.marks())))

    def marks(self):
        return len(self.qw._broadcasts)

    def invoice(self):
        """what the transaction pays, stored"""
        inv = Invoice(amount_msat=50_000_000, message='', time=1700000000, exp=0, height=0, lightning_invoice=None,
                      outputs=[PartialTxOutput.from_address_and_value(self.outside, 50_000)])
        self.w.save_invoice(inv)
        return inv

    async def asked(self, calls=1):
        for _ in range(100):
            QCoreApplication.processEvents()
            if len(self.net.sent) == calls:
                return
            await asyncio.sleep(0.01)
        self.fail(f'{len(self.net.sent)} calls of {calls}')

    async def test_every_answer_of_the_server_takes_it_away(self):
        for answer, told in ((None, [('sent', 1)]), (Refused('no'), [('failed', 1)]), (RuntimeError('other'), [('failed', 1)])):
            with self.subTest(answer=answer):
                self.told.clear()
                self.assertEqual(0, self.marks())
                self.qw.broadcast(self.tx, hold_notice=True)
                self.assertEqual(1, self.marks())   # from the call on, before the coroutine runs
                await self.asked(len(self.net.sent) + 1)
                self.assertEqual(1, self.marks())
                future = self.net.sent[-1]
                future.set_result(None) if answer is None else future.set_exception(answer)
                await self.settle()
                self.assertEqual(0, self.marks())
                # (the outcome is told before the mark goes, as it was told before there was one)
                self.assertEqual(told, self.told)

    async def test_an_exception_before_and_after_the_server(self):
        for raises_at in (1, 2):
            with self.subTest(raises_at=raises_at):
                calls, seen = [], []

                def set_broadcasting(tx, *, broadcasting_status):
                    calls.append(broadcasting_status)
                    seen.append(self.marks())
                    if len(calls) == raises_at:
                        raise ValueError('boom')
                before = len(self.net.sent)
                with mock.patch.object(self.w, 'set_broadcasting', set_broadcasting):
                    self.qw.broadcast(self.tx)
                    if raises_at == 2:
                        await self.asked(before + 1)
                        self.net.sent[-1].set_result(None)
                    await self.settle()
                self.assertEqual([1, 1], seen)   # the mark goes after the status of the invoices is put back
                self.assertEqual(0, self.marks())

    async def test_a_call_that_is_not_scheduled(self):
        def refuse(_coro, _loop):
            raise RuntimeError('loop closed')
        with mock.patch.object(qewallet_module.asyncio, 'run_coroutine_threadsafe', refuse):
            self.qw.broadcast(self.tx)
        self.assertEqual([0, 0], [self.marks(), len(self.net.sent)])

    async def test_the_server_answers_before_the_call_returns(self):
        """the GUI thread is held up as soon as the coroutine is scheduled: the mark stands by then, so it goes"""
        late = []

        def run(coro):
            try:
                asyncio.run(asyncio.wait_for(coro, 10))
            except asyncio.TimeoutError:
                late.append(coro.__name__)

        real = asyncio.run_coroutine_threadsafe

        def held_up(coro, loop):
            if coro.__name__ != 'broadcast_coro':   # (the mark tells its event by the same call)
                return real(coro, loop)
            thread = threading.Thread(target=run, args=(coro,), daemon=True)   # (the thread of the network)
            thread.start()
            thread.join(20)

        class Net:
            async def broadcast_transaction(net, tx, *, timeout=None):
                self.told.append(('asked', self.marks()))
        self.w.network = Net()
        with mock.patch.object(qewallet_module.asyncio, 'run_coroutine_threadsafe', held_up):
            self.qw.broadcast(self.tx)
        await self.settle()
        self.assertEqual([], late)
        self.assertEqual([('asked', 1), ('sent', 0)], self.told)
        self.assertEqual(0, self.marks())

    async def test_a_cancelled_coroutine(self):
        self.qw.broadcast(self.tx)
        await self.asked()
        self.assertEqual(1, self.marks())
        self.net.tasks[0].cancel()
        await self.settle()
        self.assertEqual(0, self.marks())

    async def test_the_same_transaction_twice(self):
        self.qw.broadcast(self.tx)
        self.qw.broadcast(self.tx)
        await self.asked(2)
        self.assertEqual(2, self.marks())
        self.net.sent[0].set_exception(Refused('no'))
        await self.settle()
        self.assertEqual(1, self.marks())   # the other one is still on its way
        self.net.sent[1].set_result(None)
        await self.settle()
        self.assertEqual(0, self.marks())

    # --- BR-831 (track paid-once): the wallet keeps what was accepted ---
    async def test_the_invoice_from_the_press_to_the_answer(self):
        inv = self.invoice()
        silent = BestEffortRequestFailed('gave up')   # no server answered
        for answer, after in ((Refused('no'), PR_UNPAID), (RuntimeError('other'), PR_UNPAID), (silent, PR_UNPAID),
                              (None, PR_BROADCAST),
                              (Refused('no'), PR_BROADCAST), (silent, PR_BROADCAST)):   # (sent again after it was accepted)
            with self.subTest(answer=answer):
                before = self.w.get_invoice_status(inv)
                self.qw.broadcast(self.tx)
                await self.asked(len(self.net.sent) + 1)
                self.assertEqual(PR_BROADCAST if before == PR_BROADCAST else PR_BROADCASTING, self.w.get_invoice_status(inv))
                future = self.net.sent[-1]
                future.set_result(None) if answer is None else future.set_exception(answer)
                await self.settle()
                self.assertEqual(after, self.w.get_invoice_status(inv))

    async def test_there_is_no_moment_between_sending_and_accepted(self):
        inv = self.invoice()
        seen = []
        self.qw.broadcastSucceeded.connect(lambda _txid: seen.append(self.w.get_invoice_status(inv)))
        real = self.w.set_broadcasting

        def set_broadcasting(tx, **kw):
            real(tx, **kw)
            seen.append(self.w.get_invoice_status(inv))
        with mock.patch.object(self.w, 'set_broadcasting', set_broadcasting):
            self.qw.broadcast(self.tx)
            await self.asked()
            self.net.sent[0].set_result(None)
            await self.settle()
        self.assertEqual([PR_BROADCASTING, PR_BROADCASTING, PR_BROADCAST], seen)

    async def test_accepted_whatever_fails_after_it(self):
        inv = self.invoice()

        class History:
            @property
            def requestRefresh(self):
                raise ValueError('boom')
        self.qw._historyModel = History()
        self.qw.broadcast(self.tx)
        await self.asked()
        self.net.sent[0].set_result(None)
        await self.settle()
        self.qw._historyModel = None
        self.assertEqual((PR_BROADCAST, 0), (self.w.get_invoice_status(inv), self.marks()))

    async def test_a_cancelled_sending_leaves_nothing(self):
        inv = self.invoice()
        self.qw.broadcast(self.tx)
        await self.asked()
        self.net.tasks[0].cancel()
        await self.settle()
        self.assertEqual(PR_UNPAID, self.w.get_invoice_status(inv))
