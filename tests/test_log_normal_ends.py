"""Platurum, BR-479 (brief batch-111a item 3): the NORMAL ends of a channel opening and of a payment are logged as one
INFO line without a traceback; a real bug still at ERROR with its traceback; the exception reaches the caller unchanged.

- TestOpeningCancelledByThePerson: the real LNWallet._open_channel_coroutine (its decorator and its body down to the
  gate) on a stand-in of what it reads of its wallet, a stand-in peer and a stand-in gate whose hold() raises what the
  real gate raises at «Cancel opening» — the real ChannelOpeningCancelled of gui/qml/qechannelgate.py, with its real
  text. Expected: one INFO record of the opening, no record at ERROR or above, no traceback, the same exception object
  at the caller. The reverse side: hold() raising RuntimeError, or an exception of another module that only shares the
  class's name — one ERROR record with its traceback, the same object at the caller.
- TestPaymentEnds: the real pay loop of LNWallet with peers in memory (the harness of test_pay_ceiling.py's square
  graph). No path (both of alice's channels frozen for sending) and the fee budget (the case of C3c, test_pay_ceiling)
  — one INFO record of pay_to_node naming the reason, no record at ERROR or above, the exception class pay_invoice gets
  from pay_to_node is the one raised; the reverse side (an unexpected RuntimeError) is C5b of test_pay_ceiling.py.

The expected texts are written here by hand.
"""
import asyncio
import logging
import types

from electrum import util
from electrum.lnutil import NoPathFound, FeeBudgetExceeded
from electrum.lnworker import LNWallet
from electrum.gui.qml.qechannelgate import ChannelOpeningCancelled

from . import ElectrumTestCase
from . import test_pay_ceiling as pc  # (the module, not its class: pytest would collect that class here again)
from .test_pay_ceiling import _LogRecords
from .test_pay_own_refusal import Done
from . import test_lnpeer

CANCELLED_TEXT = 'Opening cancelled. Your funds have not moved.'


def _capture(case) -> _LogRecords:
    h = _LogRecords()
    logging.getLogger('electrum').addHandler(h)
    case.addCleanup(logging.getLogger('electrum').removeHandler, h)
    return h


class _Core:
    """what LNWallet._open_channel_coroutine reads of its self on the path of a held opening"""

    def __init__(self):
        self.logger = logging.getLogger('electrum.lnworker.LNWallet.[cell]')
        self.config = types.SimpleNamespace(LIGHTNING_MAX_FUNDING_SAT=16_777_215)
        self.wallet = types.SimpleNamespace(adb=types.SimpleNamespace(add_transaction=lambda tx: None),
                                            sign_transaction=lambda tx, password: None, save_db=lambda: None)

    def is_truly_recoverable(self, chan):
        return False  # the opening waits in gate.hold()


class _NamesakeModule:
    class ChannelOpeningCancelled(Exception):
        """an exception of another module that shares only the class's name"""


class TestOpeningCancelledByThePerson(ElectrumTestCase):

    async def _open(self, raises):
        """the real coroutine; the gate's hold() raises `raises`. Returns (the exception at the caller, the gate's
        calls, the records of the opening's logger)"""
        logs = _capture(self)
        calls = []
        chan, tx = object(), types.SimpleNamespace(is_complete=lambda: True)

        async def channel_establishment_flow(**kwargs):
            return chan, tx

        async def hold(c, funding_tx):
            calls.append('hold')
            raise raises
        gate = types.SimpleNamespace(begin=lambda c: calls.append('begin'), end=lambda c: calls.append('end'),
                                     hold=hold)
        peer = types.SimpleNamespace(channel_establishment_flow=channel_establishment_flow)
        try:
            await LNWallet._open_channel_coroutine(
                _Core(), peer=peer, funding_tx=tx, funding_sat=100_000, push_sat=0, public=False, password=None,
                gate=gate)
        except BaseException as e:
            got = e
        else:
            got = None
        records = [r for r in logs.records if r.name == 'electrum.lnworker.LNWallet.[cell]']
        return got, calls, records

    async def test_cancel_opening_is_one_info_line_without_a_traceback(self):
        exc = ChannelOpeningCancelled(CANCELLED_TEXT)
        got, calls, records = await self._open(exc)
        self.assertIs(exc, got)
        self.assertEqual(['begin', 'hold', 'end'], calls)
        self.assertEqual([(logging.INFO, '_open_channel_coroutine: opening cancelled by the user: '
                                         'Opening cancelled. Your funds have not moved.', None)],
                         [(r.levelno, r.getMessage(), r.exc_info) for r in records])

    async def test_a_real_error_is_still_logged_with_its_traceback(self):
        for exc, line in ((RuntimeError('boom'), "Exception in _open_channel_coroutine: RuntimeError('boom')"),
                          (_NamesakeModule.ChannelOpeningCancelled(CANCELLED_TEXT),
                           "Exception in _open_channel_coroutine: "
                           "ChannelOpeningCancelled('Opening cancelled. Your funds have not moved.')")):
            with self.subTest(exc=type(exc).__qualname__):
                got, calls, records = await self._open(exc)
                self.assertIs(exc, got)
                self.assertEqual([(logging.ERROR, line, True)],
                                 [(r.levelno, r.getMessage(), r.exc_info is not None and r.exc_info[1] is exc)
                                  for r in records])


class TestPaymentEnds(test_lnpeer.TestPeer):

    _setup = pc.TestBudgetAndDeadline._setup
    _given_splits = pc.TestBudgetAndDeadline._given_splits
    _pay_bounded = pc.TestBudgetAndDeadline._pay_bounded
    _run = pc.TestBudgetAndDeadline._run
    _invoice = pc.TestBudgetAndDeadline._invoice

    def _what_pay_invoice_gets(self) -> list:
        """the exceptions pay_to_node (its decorator included) hands to pay_invoice"""
        got = []
        inner = self.alice.pay_to_node

        async def pay_to_node(**kwargs):
            try:
                return await inner(**kwargs)
            except BaseException as e:
                got.append(e)
                raise
        self.alice.pay_to_node = pay_to_node
        return got

    def _pay_to_node_records(self, logs):
        return [(r.levelno, r.getMessage(), r.exc_info) for r in logs.records
                if 'pay_to_node' in r.getMessage() and ('ended' in r.getMessage() or r.levelno >= logging.ERROR)]

    async def test_no_path_is_one_info_line_without_a_traceback(self):
        self._setup()
        self.chan_ab.set_frozen_for_sending(True)
        self.chan_ac.set_frozen_for_sending(True)
        got = self._what_pay_invoice_gets()
        logs = _capture(self)

        async def scenario():
            lnaddr, invoice = self._invoice(30_000_000)
            result, log = await self._pay_bounded(invoice)
            self.assertIs(False, result)
            self.assertEqual([NoPathFound], [type(e) for e in got])
            # the class and its detail as the base's ERROR line had them (recorded: «Exception in pay_to_node:
            # NoPathFound('Cannot distribute payment over channels.')»), then the reason a user is told
            self.assertEqual([(logging.INFO, "pay_to_node: the payment ended: NoPathFound('Cannot distribute payment "
                                             "over channels.'): No path found", None)],
                             self._pay_to_node_records(logs))
            self.assertEqual([], logs.messages(level=logging.ERROR, at_least=True))
            raise Done()
        await self._run(scenario)

    async def test_the_fee_budget_is_one_info_line_without_a_traceback(self):
        # the case of C3c (test_pay_ceiling.py, whose docstring works out why every share is below bob's fee)
        self._setup(budget_msat=2_000)
        self._given_splits({0: [(self.chan_ab, [50_000_000]), (self.chan_ac, [50_000_000])]})
        got = self._what_pay_invoice_gets()
        logs = _capture(self)

        async def scenario():
            lnaddr, invoice = self._invoice(100_000_000)
            result, log = await self._pay_bounded(invoice, budget=self.budget)
            self.assertIs(False, result)
            self.assertEqual([FeeBudgetExceeded], [type(e) for e in got])
            # (the base's ERROR line, recorded: «Exception in pay_to_node: FeeBudgetExceeded()»)
            self.assertEqual([(logging.INFO, 'pay_to_node: the payment ended: FeeBudgetExceeded(): Fee budget exceeded',
                               None)], self._pay_to_node_records(logs))
            self.assertEqual([], logs.messages(level=logging.ERROR, at_least=True))
            raise Done()
        await self._run(scenario)
