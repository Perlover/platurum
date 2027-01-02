"""Platurum, track plain-outputs (BR-101, BR-77, BR-114): what leaves the screen carries plain numbers; the «Local» and
mempool rows of History keep one order.

Behaviour:
- TestNotificationLogIsPlain (BR-101): a transaction notification made by the wallet in a QML process (the grouped
  amounts of BR-31 on) goes through QEAppController.on_wallet_usernotify and doNotify; both lines they log carry every
  amount as a plain number ('150000000 sat', '1.50000000 BTC'), while the text shown by the system notification keeps
  the grouped look. Expected texts are written by hand (U+00A0 as an escape). Only a non-breaking space between two
  digits leaves the logged text: one before a unit or after a word stays.
- TestRequestOutputsArePlain (BR-101): a payment request made by QEWallet.createRequest with the grouped amounts on —
  its BIP21 link (what ReceivePage copies, shares and puts in the QR code: QERequestDetails.bip21) carries the plain
  amount in BTC.
- TestLocalRowsKeepTheirOrder (BR-77): QETransactionListModel built twice from one wallet, the second time with the
  wallet's on-chain history handed over in the reverse order (the order of the local rows came from a set of
  addresses, which changes with every process); the rows come out in the same order both times, the order written by
  hand: local rows by nLockTime, highest first, then by txid; the mempool and mined rows keep their places. With a
  FUTURE row (waiting for its block) and a second mempool row, every row handed over in two orders: the FUTURE row
  comes after every LOCAL row whatever its nLockTime, and the two mempool rows (BR-114) come by the same stable key,
  in one order whatever order the wallet hands them over in.
- TestMempoolRowsAcrossStarts (BR-114): three starts of the history list, each a process of its own with another
  PYTHONHASHSEED; the cell checks that the wallet hands the mempool rows over in a different order in each start, and
  that the list shows them in one order, written by hand.

Linters (read product sources as text; not behaviour coverage):
- TestEveryAmountInTheLogIsClassified (BR-101, acceptance 1): the log lines of the QML process that could carry a
  formatted amount, by three signatures — a logger call with a format_amount*/formatSats result in its arguments, a
  format_amount* call site of the code that runs in the QML process (its text may be logged later), a logger call
  interpolating a variable named like an amount or a message — against tables written by hand; a new site turns it red.
The copy / share / QR outputs of ReceivePage, ShareDialog and ExportTxDialog and the shareable M3DetailRow rows are
watched by test_qml_sats_display.TestDataLeavingTheApp (linter), the BIP21 helper by
test_qml_sats_display.TestBip21PlainWithTheFlag.
"""
import ast
import gc
import logging
import os
import queue
import re
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from electrum import SimpleConfig
from electrum.bitcoin import address_to_script
from electrum.transaction import Transaction
from electrum.util import TxMinedInfo

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from .qt_util import create_qcoreapplication, delete_qobject, receive_incoming_tx

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NB = ' '
SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'


def nb(text):
    """a hand-written amount with its spaces as the formatter's non-breaking spaces"""
    return text.replace(' ', NB)


def _qml_config(testcase, electrum_path):
    """a SimpleConfig with the flag of a QML process on, set the way the app sets it (QEConfig)"""
    from electrum.gui.qml.qeconfig import QEConfig
    saved = QEConfig.instance
    testcase.addCleanup(setattr, QEConfig, 'instance', saved)
    QEConfig.instance = None
    config = SimpleConfig({'electrum_path': electrum_path})
    q = QEConfig(config)
    testcase.assertEqual(nb('20 000'), q.formatSats(20_000))  # the flag is on in this process
    return config


# --- BR-101: the log lines of a notification ---------------------------------------------------------------------------

class TestNotificationLogIsPlain(ElectrumTestCase):
    TESTNET = True

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.config = _qml_config(self, self.electrum_path)
        self.wallet = restore_wallet_from_text__for_unittest(SEED, path=None, config=self.config, gap_limit=4)['wallet']
        addr_a, addr_b = self.wallet.get_receiving_addresses()[:2]
        self.big = self._tx(receive_incoming_tx(self.wallet, '21', [(addr_a, 150_000_000)]))
        self.small = self._tx(receive_incoming_tx(self.wallet, '22', [(addr_b, 20_000)]))
        self.tiny = self._tx(receive_incoming_tx(self.wallet, '23', [(addr_b, 1_000)]))

    def _tx(self, txid):
        return self.wallet.db.get_transaction(txid)

    def _through_the_app(self, message):
        """the message through QEAppController as the app sends it: logged when the wallet hands it over, logged again
        when it is posted to the OS. Returns (the messages logged, the text the system notification shows)"""
        from electrum.gui.qml import qeapp
        from electrum.gui.qml.qeapp import QEAppController
        app = SimpleNamespace(
            logger=logging.getLogger('tests.plain_outputs.app'),
            user_notification_queue=queue.Queue(),
            notification_timer=SimpleNamespace(isActive=lambda: True),
            isAndroid=lambda: False,
        )
        shown = MagicMock()
        with patch.object(qeapp, 'notification', shown), self.assertLogs(app.logger, 'DEBUG') as logs:
            QEAppController.on_wallet_usernotify(app, 'wallet_1', message)
            QEAppController.doNotify(app, 'wallet_1', message)
        self.assertEqual(1, shown.notify.call_count)
        return [r.getMessage() for r in logs.records], shown.notify.call_args.args[1]

    async def test_sat_amounts(self):
        cases = [
            (self.big, nb('1 50 000 000'), '150000000'),
            (self.small, nb('20 000'), '20000'),
        ]
        for tx, grouped, plain in cases:
            with self.subTest(plain=plain):
                [message] = self.wallet.get_user_notifications_for_new_txns([tx])
                self.assertEqual('New transaction: received ' + grouped + ' sat', message)
                logged, shown = self._through_the_app(message)
                self.assertEqual([
                    'New transaction: received ' + plain + ' sat',
                    "sending push notification to OS: message='New transaction: received " + plain + " sat'",
                ], logged)
                self.assertEqual('New transaction: received ' + grouped + ' sat', shown)

    async def test_btc_amounts(self):
        self.config.BTC_AMOUNTS_DECIMAL_POINT = 8
        cases = [
            (self.big, nb('1.50 000 000'), '1.50000000'),
            (self.small, nb('0.00 020 000'), '0.00020000'),
        ]
        for tx, grouped, plain in cases:
            with self.subTest(plain=plain):
                [message] = self.wallet.get_user_notifications_for_new_txns([tx])
                self.assertEqual('New transaction: received ' + grouped + ' BTC', message)
                logged, shown = self._through_the_app(message)
                self.assertEqual([
                    'New transaction: received ' + plain + ' BTC',
                    "sending push notification to OS: message='New transaction: received " + plain + " BTC'",
                ], logged)
                self.assertEqual('New transaction: received ' + grouped + ' BTC', shown)

    async def test_three_transactions_in_one_message(self):
        [message] = self.wallet.get_user_notifications_for_new_txns([self.big, self.small, self.tiny])
        self.assertEqual('3 new transactions:\nTotal amount received ' + nb('1 50 021 000') + ' sat', message)
        logged, shown = self._through_the_app(message)
        self.assertEqual([
            '3 new transactions:\nTotal amount received 150021000 sat',
            "sending push notification to OS: message='3 new transactions:\\nTotal amount received 150021000 sat'",
        ], logged)
        self.assertEqual(message, shown)

    def test_only_a_space_between_two_digits_goes(self):
        """_plain_for_log keeps a non-breaking space that is not between two digits: before a unit, after a word,
        before a number"""
        from electrum.gui.qml.qeapp import _plain_for_log
        cases = [
            ('received 1' + NB + '50' + NB + '000' + NB + 'sat', 'received 150000' + NB + 'sat'),
            ('Wallet' + NB + '2:' + NB + 'sent 0.00' + NB + '020' + NB + '000' + NB + 'BTC',
             'Wallet' + NB + '2:' + NB + 'sent 0.00020000' + NB + 'BTC'),
            ('fee 12 345 sat', 'fee 12 345 sat'),  # ordinary spaces: not the formatter's, untouched
        ]
        for text, logged in cases:
            with self.subTest(text=text):
                self.assertEqual(logged, _plain_for_log(text))


# --- BR-101: the BIP21 link of a payment request ------------------------------------------------------------------------

class TestRequestOutputsArePlain(ElectrumTestCase):
    TESTNET = True

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.config = _qml_config(self, self.electrum_path)
        self.wallet = restore_wallet_from_text__for_unittest(SEED, path=None, config=self.config, gap_limit=4)['wallet']

    def _create_request(self, sats):
        """QEWallet.createRequest as ReceivePage calls it (on-chain), the Qt signals and models replaced"""
        from electrum.gui.qml.qetypes import QEAmount
        from electrum.gui.qml.qewallet import QEWallet
        qewallet = SimpleNamespace(
            wallet=self.wallet, _logger=logging.getLogger('tests.plain_outputs.wallet'),
            deleteExpiredRequests=lambda: None, addressCoinModel=MagicMock(), requestModel=MagicMock(),
            requestCreateSuccess=MagicMock(), requestCreateError=MagicMock(),
        )
        amount = QEAmount(amount_sat=sats)
        self.addCleanup(delete_qobject, amount)
        QEWallet.createRequest(qewallet, amount, 'rent', 3600, False, False)
        self.assertEqual(0, qewallet.requestCreateError.emit.call_count)
        [[key]] = [c.args for c in qewallet.requestCreateSuccess.emit.call_args_list]
        return self.wallet.get_request(key)

    async def test_the_link_carries_the_plain_amount(self):
        from electrum.gui.qml.qerequestdetails import QERequestDetails
        for sats, btc in ((150_000_000, '1.5'), (20_000, '0.0002')):
            with self.subTest(sats=sats):
                req = self._create_request(sats)
                link = QERequestDetails.bip21.fget(SimpleNamespace(_req=req))
                query = parse_qs(urlparse(link).query)
                self.assertEqual([btc], query['amount'])
                self.assertEqual(['rent'], query['message'])
                self.assertNotIn(NB, link)


# --- BR-77: the order of the «Local» rows -----------------------------------------------------------------------------

def _add_local_tx(wallet, prevout_byte: str, addr: str, value: int, locktime: int) -> str:
    """a local (never broadcast) tx paying `addr`, with one dummy (not ismine) input and the given nLockTime"""
    spk = address_to_script(addr)
    tx = Transaction(
        '02000000' + '01' + prevout_byte * 32 + '00000000' + '00' + 'fdffffff'
        + '01' + value.to_bytes(8, 'little').hex() + bytes([len(spk)]).hex() + spk.hex()
        + locktime.to_bytes(4, 'little').hex())
    assert wallet.adb.add_transaction(tx)
    return tx.txid()


class TestLocalRowsKeepTheirOrder(ElectrumTestCase):
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.addClassCleanup(gc.collect)
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        config = SimpleConfig({'electrum_path': self.electrum_path})
        self.wallet = restore_wallet_from_text__for_unittest(SEED, path=None, config=config, gap_limit=8)['wallet']
        addrs = self.wallet.get_receiving_addresses()
        patcher = patch.object(self.wallet.adb, 'get_local_height', return_value=200)
        patcher.start()
        self.addCleanup(patcher.stop)
        # two mined, one in the mempool
        self.mined_1 = receive_incoming_tx(self.wallet, '31', [(addrs[0], 10_000)])
        self.mined_2 = receive_incoming_tx(self.wallet, '32', [(addrs[1], 11_000)])
        for txid, height, ts in ((self.mined_1, 150, 1_700_000_000), (self.mined_2, 160, 1_700_100_000)):
            self.wallet.adb.add_verified_tx(txid, TxMinedInfo(
                _height=height, conf=200 - height + 1, timestamp=ts, txpos=1, header_hash='00' * 32))
        self.mempool = receive_incoming_tx(self.wallet, '33', [(addrs[2], 12_000)])
        # five local ones: (nLockTime) 190, 199, 195, 195, 0
        self.local = {
            name: _add_local_tx(self.wallet, byte, addrs[3 + i], 20_000 + i, locktime)
            for i, (name, byte, locktime) in enumerate((
                ('lt190', '41', 190), ('lt199', '42', 199), ('lt195a', '43', 195), ('lt195b', '44', 195),
                ('lt0', '45', 0)))
        }

    def _keys(self, *, reverse_history: bool) -> list:
        from electrum.gui.qml.qetransactionlistmodel import QETransactionListModel
        original = self.wallet.get_onchain_history

        def reversed_history(*args, **kwargs):
            items = list(original(*args, **kwargs).items())
            return dict(reversed(items))

        with patch.object(self.wallet, 'get_onchain_history', reversed_history if reverse_history else original):
            model = QETransactionListModel(self.wallet)
            self.addCleanup(delete_qobject, model)
            model.initModel(True)
            keys = [item['key'] for item in model.tx_history]
            # the positions the model keeps for its updates point at the same rows
            self.assertEqual({k: i for i, k in enumerate(keys)}, model._tx_positions)
            return keys

    async def test_the_same_order_whatever_the_order_of_the_history(self):
        lo, hi = sorted((self.local['lt195a'], self.local['lt195b']))  # equal nLockTime: by txid
        expected = [self.local['lt199'], lo, hi, self.local['lt190'], self.local['lt0'],
                    self.mempool, self.mined_2, self.mined_1]
        self.assertEqual(expected, self._keys(reverse_history=False))
        self.assertEqual(expected, self._keys(reverse_history=True))

    def _keys_handed(self, order: list) -> list:
        """the model built from the wallet's on-chain history handed over in the given order of txids"""
        original = self.wallet.get_onchain_history

        def handed(*args, **kwargs):
            items = original(*args, **kwargs)
            self.assertEqual(sorted(order), sorted(items))
            return {txid: items[txid] for txid in order}

        with patch.object(self.wallet, 'get_onchain_history', handed):
            return self._keys(reverse_history=False)

    async def test_future_rows_after_local_ones_and_mempool_rows_by_a_stable_key(self):
        from electrum.address_synchronizer import TX_HEIGHT_UNCONF_PARENT
        addrs = self.wallet.get_receiving_addresses()
        # a second mempool row, and a FUTURE one (waiting for block 300; the tip is 200) whose nLockTime (250) is higher
        # than every local row's
        mp_lo, mp_hi = sorted((self.mempool, receive_incoming_tx(self.wallet, '34', [(addrs[2], 13_000)])))
        future = _add_local_tx(self.wallet, '46', addrs[3], 30_000, 250)
        self.wallet.adb.set_future_tx(future, wanted_height=300)
        # a mempool row whose parent is unconfirmed too (UNCONF_PARENT, as the server reports it; nLockTime 0, as the
        # UNCONFIRMED ones), with a txid that sorts after theirs: only its class can put it before them
        parent = receive_incoming_tx(self.wallet, '9d', [(addrs[2], 14_000)])
        self.wallet.adb.add_unverified_or_unconfirmed_tx(parent, TX_HEIGHT_UNCONF_PARENT)
        self.assertEqual(TX_HEIGHT_UNCONF_PARENT, self.wallet.adb.get_tx_height(parent).height())
        self.assertGreater(parent, mp_hi)
        loc = self.local
        lo, hi = sorted((loc['lt195a'], loc['lt195b']))  # equal nLockTime: by txid
        # every row handed over in two different orders: as the wallet sorts them, and reversed
        as_the_wallet = [self.mined_1, self.mined_2, mp_lo, mp_hi, parent, future,
                         loc['lt0'], loc['lt190'], loc['lt195a'], loc['lt195b'], loc['lt199']]
        for name, order in (('as the wallet', as_the_wallet), ('reversed', as_the_wallet[::-1])):
            with self.subTest(handed=name):
                keys = self._keys_handed(order)
                # LOCAL rows (by nLockTime, highest first, then txid), then the FUTURE one, whatever its nLockTime
                self.assertEqual([loc['lt199'], lo, hi, loc['lt190'], loc['lt0'], future], keys[:6])
                # the UNCONF_PARENT row between FUTURE and the UNCONFIRMED ones: the order the wallet gives the classes
                # (Electrum sorts unconfirmed, then unconfirmed parent, then future, then local; the list shows it
                # reversed), whatever order the rows come in
                self.assertEqual(parent, keys[6])
                # the mempool rows (BR-114): both have nLockTime 0, so by txid, whatever order they come in
                self.assertEqual([mp_lo, mp_hi], keys[7:9])
                self.assertEqual([self.mined_2, self.mined_1], keys[9:])


# a whole start of the app's history list, in a process of its own: the wallet restored from SEED, two mempool
# transactions (nLockTime 190 and 199) and two more with the same nLockTime (0), each at an address of its own; prints
# the rows of the list
_START = r"""
import asyncio, sys
from unittest.mock import patch
from PyQt6.QtCore import QCoreApplication
from electrum import SimpleConfig, constants, util
from electrum.gui.qml.qetransactionlistmodel import QETransactionListModel
from tests import restore_wallet_from_text__for_unittest
from tests.qml.test_qml_plain_outputs import SEED, _mempool_tx

async def main():
    util._asyncio_event_loop = asyncio.get_running_loop()  # as ElectrumTestCase does: callbacks need a running loop
    wallet = restore_wallet_from_text__for_unittest(
        SEED, path=None, config=SimpleConfig({'electrum_path': sys.argv[1]}), gap_limit=8)['wallet']
    addrs = wallet.get_receiving_addresses()
    with patch.object(wallet.adb, 'get_local_height', return_value=200):
        txids = [_mempool_tx(wallet, b, addrs[i], 10_000 + i, lt) for i, (b, lt) in enumerate(
            (('51', 190), ('52', 199), ('53', 0), ('54', 0)))]
        model = QETransactionListModel(wallet)
        model.initModel(True)
        print('TXIDS', ' '.join(txids))
        print('HANDED', ' '.join(t for t in wallet.get_onchain_history() if t in txids))
        print('ROWS', ' '.join(item['key'] for item in model.tx_history))

constants.BitcoinTestnet.set_as_network()
app = QCoreApplication([])
asyncio.run(main())
"""


def _mempool_tx(wallet, prevout_byte: str, addr: str, value: int, locktime: int) -> str:
    """an unconfirmed (mempool) tx paying `addr`, with one dummy (not ismine) input and the given nLockTime"""
    from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
    spk = address_to_script(addr)
    tx = Transaction(
        '02000000' + '01' + prevout_byte * 32 + '00000000' + '00' + 'fdffffff'
        + '01' + value.to_bytes(8, 'little').hex() + bytes([len(spk)]).hex() + spk.hex()
        + locktime.to_bytes(4, 'little').hex())
    wallet.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)
    return tx.txid()


class TestMempoolRowsAcrossStarts(unittest.TestCase):
    """BR-114: three starts of the history list, each a process with another PYTHONHASHSEED (the order of a set of
    addresses changes with it, and with it the order the wallet hands its mempool rows over in): the four mempool rows
    come out in one order every time, the order written by hand — nLockTime 199, 190, then the two with nLockTime 0 by
    txid. The seeds are ones under which the wallet hands the rows over in different orders (printed by the cell)."""

    SEEDS = ('1', '2', '3')

    def _start(self, seed: str) -> tuple:
        import subprocess, sys
        with tempfile.TemporaryDirectory() as path:
            env = dict(os.environ, PYTHONHASHSEED=seed, QT_QPA_PLATFORM='offscreen')
            out = subprocess.run([sys.executable, '-c', _START, path], cwd=ROOT, env=env, capture_output=True,
                                 text=True, timeout=300)
        self.assertEqual(0, out.returncode, out.stderr[-3000:])
        lines = dict(line.split(' ', 1) for line in out.stdout.splitlines() if line.startswith(('TXIDS ', 'HANDED ', 'ROWS ')))
        return tuple(lines['TXIDS'].split()), tuple(lines['HANDED'].split()), tuple(lines['ROWS'].split())

    def test_the_same_order_on_three_starts(self):
        starts = [self._start(seed) for seed in self.SEEDS]
        lt190, lt199, a, b = starts[0][0]
        lo, hi = sorted((a, b))  # equal nLockTime: by txid
        handed = [h for _t, h, _r in starts]
        print('handed over by the wallet, per seed:', handed)
        # the starts differ where the bug lives: the wallet hands the rows over in another order under another seed
        self.assertEqual(len(self.SEEDS), len(set(handed)))
        for seed, (txids, _handed, rows) in zip(self.SEEDS, starts):
            with self.subTest(seed=seed):
                self.assertEqual((lt190, lt199, a, b), txids)  # the same transactions in every start
                self.assertEqual((lt199, lt190, lo, hi), rows)


# --- BR-101, acceptance 1: every log line of the QML process that could carry a formatted amount (linter) ------------

def _read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        return f.read()


def _py_files(*, qml_only=False):
    """the python files of the code that runs in the QML process: the core and the QML GUI (not the desktop GUI, the
    text GUI, the plugins' desktop parts, the tests)"""
    top = os.path.join(ROOT, 'electrum', 'gui', 'qml') if qml_only else os.path.join(ROOT, 'electrum')
    out = []
    for base, dirs, names in os.walk(top):
        rel = os.path.relpath(base, ROOT)
        if qml_only and rel != os.path.join('electrum', 'gui', 'qml'):
            continue
        if rel.startswith((os.path.join('electrum', 'gui', 'qt'), os.path.join('electrum', 'tests'))):
            continue
        for n in names:
            path = os.path.join(rel, n)
            if n.endswith('.py') and n != 'qt.py' and path != os.path.join('electrum', 'gui', 'text.py'):
                out.append(path)
    return sorted(out)


def _call_args(src, start):
    """the text between the parenthesis that opens at src[start - 1] and the one that closes it"""
    depth, i = 1, start
    while depth:
        depth += {'(': 1, ')': -1}.get(src[i], 0)
        i += 1
    return src[start:i - 1]


_LOG_LEVELS = {'debug', 'info', 'warning', 'error', 'exception', 'critical'}


def _logger_calls(src):
    """every call `<...>logger.<level>(...)` of a python source (self.logger, self._logger, _logger, ...)"""
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _LOG_LEVELS:
            owner = node.func.value
            name = owner.attr if isinstance(owner, ast.Attribute) else getattr(owner, 'id', '')
            if name.endswith('logger'):
                yield node


def _interpolated(call):
    """the expressions a logger call puts into its message: the {...} of an f-string, the right side of a %, an
    argument that is not a literal"""
    for arg in call.args:
        if isinstance(arg, ast.JoinedStr):
            yield from (ast.unparse(v.value) for v in arg.values if isinstance(v, ast.FormattedValue))
        elif isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Mod):
            yield ast.unparse(arg.right)
        elif not isinstance(arg, ast.Constant):
            yield ast.unparse(arg)


_FORMATTED = re.compile(r'format_amount|formatSats|formatMilliSats|format_satoshis|format_fiat|fiatValue')
_AMOUNT_NAME = re.compile(r'amount|amt|sats|value|balance|fee|reserve|total|delta|msg|message|text|label|warning', re.I)

# signature 2: every format_amount* call of the code that runs in the QML process, per file, and where its text goes
_FORMAT_SITES = {
    'electrum/wallet.py': 9,  # notifications (get_user_notifications_for_new_txns: screen + the two log lines of qeapp,
    # plain since BR-101); «Not enough funds (… are frozen)» (get_text_not_enough_funds_mentioning_frozen: the phone's
    # screen — QEWallet.determine_max → QEInvoice.maxAmountMessage and QEChannelOpener.setWarning, and
    # QETxFinalizer.warning; never logged); the help text of a receive request (get_help_texts_for_receive_request)
    # and the frozen balance (get_frozen_balance_str): read only by the desktop GUI, electrum/gui/qt
    'electrum/submarine_swaps.py': 8,  # the group labels of swaps (3: the History row's headline, screen only — see
    # the report of plain-outputs); the message on swap change (3: read only by the desktop GUI); upstream-490: the
    # prepayment refusal of upstream #11369 (2: a UserFacingException — the swap window's userinfo, and QESwapHelper's
    # log line of a failed swap)
    'electrum/simple_config.py': 1,  # format_amount_and_units calls format_amount
    'electrum/gui/qml/qeconfig.py': 5,  # Config.formatSats & co: the screen
    'electrum/gui/qml/qefx.py': 1,  # the screen
    'electrum/gui/qml/qewallet.py': 1,  # held_text (BR-882): the screen: the status line of an invoice page, the warning of
    # the payment window, the error window of QETxFinalizer.signError; none of them is logged
    'electrum/gui/qml/qechannelopener.py': 2,  # warnings: the screen
    'electrum/gui/qml/qetxfinalizer.py': 1,  # a warning: the screen
    'electrum/gui/qml/qeaddresslistmodel.py': 1,  # the filter of addresses: add_thousands_sep=False, plain
    'electrum/gui/qml/qeapp.py': 2,  # the announcement of a received Lightning payment (TxNotifier, BR-167, track
    # hold-outgoing): a notification, the screen; logged at debug, plain since BR-101, by the post and the app's queue
    # it takes (_post_tx_notification, on_wallet_usernotify, doNotify: the _plain_for_log lines of signature 3), as the
    # transactions' messages are; BR-595 (track withdraw-wait): + 1, LnurlWithdrawals' message of an expired withdrawal
    # (its amount named) — the screen through on_wallet_usernotify, logged plain there as the others
}

# signature 3: every logger call of the QML GUI interpolating a name like an amount or a message, and what it holds
_LOGGED_NAMES = [
    ('electrum/gui/qml/qeapp.py', '_plain_for_log(message)'),  # a notification, plain (BR-101)
    ('electrum/gui/qml/qeapp.py', '_plain_for_log(message)'),  # a notification, plain (BR-101)
    # BR-108: TxNotifier (notified / kept for the app in front) and QEAppController._post_tx_notification
    ('electrum/gui/qml/qeapp.py', '_plain_for_log(message)'),  # a notification, plain (BR-101)
    ('electrum/gui/qml/qeapp.py', '_plain_for_log(message)'),  # a notification, plain (BR-101)
    ('electrum/gui/qml/qeapp.py', '_plain_for_log(message)'),  # a notification, plain (BR-101)
    ('electrum/gui/qml/qebiometrics.py', 'action.value'),  # the name of an action
    ('electrum/gui/qml/qechanneldetails.py', 'messages.MSG_NON_TRAMPOLINE_CHANNEL_FROZEN_WITHOUT_GOSSIP'),  # no amount
    ('electrum/gui/qml/qechanneldetails.py', 'messages.MSG_NON_TRAMPOLINE_CHANNEL_FROZEN_WITHOUT_GOSSIP'),
    ('electrum/gui/qml/qechannelopener.py', 'self._amount'),  # QEAmount: str() of its integers
    ('electrum/gui/qml/qechannelopener.py', 'str(amount)'),  # satsInt or '!'
    ('electrum/gui/qml/qeconfig.py', 'self.M3_TEXT_SCALES'),  # not an amount
    ('electrum/gui/qml/qeconfig.py', 'text_scale'),  # not an amount
    ('electrum/gui/qml/qeinvoice.py', 'repr(new_amount)'),  # QEAmount: repr of its integers
    ('electrum/gui/qml/qetxfinalizer.py', 'str(amount)'),  # QEAmount: str() of its integers
    ('electrum/gui/qml/qetxfinalizer.py', 'amount'),  # make_tx: an integer or '!'
    ('electrum/gui/qml/qetxfinalizer.py', '(tx.get_fee(), len(tx.inputs()), len(tx.outputs()))'),  # integers
    ('electrum/gui/qml/qetxfinalizer.py', '_("Can\'t CPFP: unknown fee for parent transaction.")'),  # no amount
    ('electrum/gui/qml/qetxfinalizer.py', '_("Can\'t CPFP: unknown fee for parent transaction.")'),
    ('electrum/gui/qml/qetxfinalizer.py', '(tx.get_fee(), len(tx.inputs()), len(tx.outputs()))'),  # integers
]


class TestEveryAmountInTheLogIsClassified(ElectrumTestCase):

    def test_no_logger_call_takes_a_formatted_amount(self):
        """linter — signature 1"""
        calls = 0
        for rel in _py_files():
            src = _read(rel)
            for call in _logger_calls(src):
                calls += 1
                self.assertIsNone(_FORMATTED.search(ast.unparse(call)), (rel, ast.unparse(call)))
        print(f'signature 1: {calls} logger calls, none with a formatted amount')

    def test_every_format_amount_site_is_known(self):
        """linter — signature 2"""
        sites = {}
        for rel in _py_files():
            src = _read(rel)
            n = 0
            for m in re.finditer(r'\bformat_amount(?:_and_units)?\(', src):
                line = src[src.rfind('\n', 0, m.start()) + 1:m.start()]
                if not re.search(r'\bdef\s+$', line):
                    n += 1
            if n:
                sites[rel.replace(os.sep, '/')] = n
        self.assertEqual(_FORMAT_SITES, sites)

    def test_every_logged_amount_name_is_known(self):
        """linter — signature 3"""
        found = []
        for rel in _py_files(qml_only=True):
            src = _read(rel)
            for call in sorted(_logger_calls(src), key=lambda c: c.lineno):
                for expr in _interpolated(call):
                    if _AMOUNT_NAME.search(expr):
                        found.append((rel.replace(os.sep, '/'), expr))
        self.assertEqual(_LOGGED_NAMES, found)

    def test_no_qml_console_line_takes_a_formatted_amount(self):
        """linter — the QML side: console.* lines of components_m3 never log a formatted amount"""
        top = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
        calls = 0
        for base, _dirs, names in os.walk(top):
            for n in names:
                if n.endswith(('.qml', '.js')):
                    with open(os.path.join(base, n), encoding='utf-8') as f:
                        src = f.read()
                    for m in re.finditer(r'\bconsole\.(?:log|debug|info|warn|error)\(', src):
                        calls += 1
                        args = _call_args(src, m.end())
                        self.assertIsNone(re.search(r'Config\.format|\.fiatValue|Daemon\.fx', args), (n, args))
        self.assertGreater(calls, 0)
        print(f'components_m3: {calls} console calls, none with a formatted amount')
