"""The cells of test_swap_refused.TestTheRealWindow: the REAL SwapDialog.qml over the REAL QESwapHelper, SwapManager and
wallet of RefusedFundingCase (test_swap_refused.py, with its stand-ins). The window is made and opened by the app's own
startSwap(), and left as Android's Back leaves it, by goBack(): both, and the components they use, are cut out of main.qml
as text. Offscreen, 360x640, the Material style, Roboto; the presses are mouse events of the window. Qt and asyncio share
one thread here; in the app they have one each.

One cell in one process: python3 -m tests.qml.swap_refused_scene <cell>; exit code 0 if it passed.

- r1: while the wallet tries again there is Cancel and no X, Escape and Back leave the window open; after Cancel the X is
  back, and closes the window.
- r2: Cancel pressed at the instant the first send ends (taken, but it stops nothing any more) does not leave the window
  without a Cancel.
- r3: the rows are the ones of the sent swap, «Mining fee» what its transaction pays (from its bytes): the estimates rise
  right before Ok; then new estimates and other terms of the provider move no row, neither while the wallet tries again nor
  beside «Success!».
- r4: a list scrolled to its end shows T, and then E, from the beginning.
- r5: it does not move under a finger that lies on the text of the note.
- r6: a flick that is still running does not move it on from there.
- r7: the same as r3 after Cancel; with another provider chosen then, the next swap has the rows of its own.
- r8, r9: estimates and terms change during an attempt that fails (the server's error; «Swap failed!»): Ok can be pressed
  again only beside the mining fee of the transaction it sends.
- r10: the same for the other direction, whose rows are computed in another way.
- r11, r12, r13: estimates and terms change under the question «Confirm Lightning swap?»: the rows stay, and what is sent, or
  asked of the server, is what they say; a server that does not agree any more is refused, and then the rows are new.
- r14: another provider under the question: after Yes nothing starts, and the rows are its own.
- r15: Ok and «Choose swap provider» pressed with two fingers: never a swap with the list of providers open over it.
- r16, r17: after Ok, while Android's prompt is not on the screen yet: no list of providers opens, and the slider stays where
  the rows are; after «No» both work again.
- r18: the server answers the invoice with an error: nothing of that swap is left behind the Ok that can be pressed again.
"""
import asyncio
import os
import re
import sys
import tempfile
import time
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from PyQt6 import sip
from PyQt6.QtCore import QEventLoop, QObject, QPointF, Qt, QUrl, pyqtProperty, pyqtSlot
from PyQt6.QtGui import QFont, QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtTest import QTest

from electrum import util
from electrum.bitcoin import COIN
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qeswaphelper import QESwapHelper
from electrum.gui.qml.qewallet import QEWallet
from electrum.simple_config import SimpleConfig
from electrum.submarine_swaps import SwapFees, SwapOffer, SwapServerError
from electrum.transaction import Transaction

from .test_swap_refused import E, FAILED, ONCHAIN, READY, RefusedFundingCase, ROOT, STARTED, SUCCESS, T, Transport

M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
PROVIDER = 'Choose swap provider'  # (shown always; off, as the stand-in transport has no offers)
PROVIDERS = 'Select Swap Provider'


def cut(source, start):
    """the block of main.qml that begins with the line(s) `start`"""
    begin, end = source.find(start), '\n    }\n'
    assert begin >= 0, f'main.qml has no block that begins with {start!r}'
    stop = source.find(end, begin)
    assert stop >= 0, f'main.qml: no end of the block that begins with {start!r}'
    return source[begin:stop + len(end)]


with open(os.path.join(M3, 'main.qml'), encoding='utf-8') as _f:
    _MAIN = _f.read()
_SCENE = '''
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import QtTest
import org.electrum 1.0
import "."
import "controls"
ApplicationWindow {
    id: app
    width: 360
    height: 640
    visible: true
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property bool _biometricLooking: false
    property var stack: ({ depth: 1, currentItem: null })
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property QtObject m3: M3Theme {}
    property bool question: false
    property bool prompt: false  // the question is Android's prompt, which is not there yet; the cell answers it
    function handleAuthRequired(object, method, message) {
        if (prompt)
            return
        if (question)
            handleAuthConfirmationOnly(object, message)
        else
            object.authProceed()
    }
    TestCase { id: tc; when: false; name: 'window' }
    function touch(first, x1, y1, second, x2, y2) {  // one event of two fingers
        var s = tc.touchEvent(app.contentItem)
        s[first](1, app.contentItem, x1, y1)
        if (second) s[second](2, app.contentItem, x2, y2)
        s.commit()
    }
    function askToQuit() { console.warn('the window was left, and Back went on to the app') }
    function swapHelper() { return activeDialogs.length ? activeDialogs[0].swaphelper : null }
    property var changesOfOk: []  // [it can be pressed, the mining fee beside it] at each change
    function watchOk(ok) {
        ok.enabledChanged.connect(function () { changesOfOk.push([ok.enabled, swapHelper().miningfee.satsInt]) })
    }
''' + '\n'.join(cut(_MAIN, start) for start in (
    '    property alias messageDialog: _messageDialog\n', '    Component {\n        id: swapDialog\n',
    '    property alias nostrSwapServersDialog: _nostrSwapServersDialog\n',
    '    function handleAuthConfirmationOnly(qtobject, authMessage) {\n',
    '    function goBack() {\n', '    function startSwap() {\n')) + '}\n'


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0

    @pyqtSlot(result=bool)
    def isAndroid(self): return False

    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False


class Wallet(QEWallet):
    def __init__(self, wallet):
        QObject.__init__(self)
        self.wallet = wallet


class Daemon(QObject):
    def __init__(self, wallet):
        super().__init__()
        self._wallet = Wallet(wallet)

    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._wallet


class WindowTransport(Transport):
    async def __aenter__(self):
        self.sm.is_initialized.set()
        return self


class InTheWindow(RefusedFundingCase):

    async def asyncSetUp(self):
        self.helper = None
        await super().asyncSetUp()
        self.patch(self.lnw, 'num_sats_can_receive', lambda *args, **kwargs: 500_000)
        self.patch(self.lnw, 'num_sats_can_send', lambda *args, **kwargs: 0)
        self.patch(self.sm, 'create_transport', lambda: WindowTransport(self))
        self.warnings = []
        self.engine = QQmlEngine()
        self.engine.warnings.connect(lambda errors: self.warnings.extend(error.toString() for error in errors))
        self.context = dict(
            Config=QEConfig(SimpleConfig({'electrum_path': tempfile.mkdtemp(dir=self.electrum_path)})),
            AppController=AppController(), Daemon=Daemon(self.wallet), FixedFont=QFont('Roboto'),
            UI_UNIT_NAME={'FEERATE_SAT_PER_VB': util.UI_UNIT_NAME_FEERATE_SAT_PER_VB,
                          'FIXED_SAT': util.UI_UNIT_NAME_FIXED_SAT})
        for name, value in self.context.items():
            self.engine.rootContext().setContextProperty(name, value)
        component = QQmlComponent(self.engine)
        component.setData(_SCENE.encode(), QUrl.fromLocalFile(os.path.join(M3, 'scene.qml')))
        self.window = component.create()
        self.assertIsNotNone(self.window, component.errorString())
        self.qt = asyncio.create_task(self.run_qt())

    async def asyncTearDown(self):
        self.qt.cancel()
        if self.helper is not None and not sip.isdeleted(self.helper) and self.helper.transport_task is not None:
            self.helper.transport_task.cancel()
        await super().asyncTearDown()
        self.assertEqual([], self.warnings)

    async def run_qt(self):
        while True:
            QGuiApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 5)
            await asyncio.sleep(0.002)

    # --- what the person sees and does ---

    def items(self, item=None):
        for child in (item or self.window.contentItem()).childItems():
            if child.isVisible() and child.opacity() > 0:
                yield child
                yield from self.items(child)

    def button_items(self):
        for item in self.items():
            if item.metaObject().className().startswith(('M3Button_', 'M3IconButton_')):
                yield item.property('text') or {'close': 'X'}[item.property('iconName')], item

    def buttons(self):
        """the buttons on the screen: label -> can be pressed"""
        return {label: item.isEnabled() for label, item in self.button_items()}

    def press(self, label):
        item = dict(self.button_items())[label]
        QTest.mouseClick(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, self.center(item))

    def center(self, item):
        return item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()

    def note(self):
        return next(item.property('text') for item in self.items()
                    if item.metaObject().className().startswith('M3InfoText_'))

    def rows(self):
        """the rows of amounts as they are drawn: label -> the amount, and the percent below it"""
        def shown(row):
            for item in self.items(row):
                if item.property('amountText'):
                    yield int(re.sub(r'\D', '', item.property('amountText')))
                elif str(item.property('text')).startswith('+ '):
                    yield item.property('text')
        return {row.property('label'): list(shown(row)) for row in self.items() if row.property('label')}

    def sent_fee(self):
        """what the last sent transaction pays, from its bytes: it spends the wallet's one coin, 1 BTC"""
        return COIN - sum(txout.value for txout in Transaction(self.sent[-1][2]).outputs())

    def changes_of_ok(self):
        """[Ok can be pressed, the mining fee beside it] at each change since watchOk"""
        return self.window.property('changesOfOk').toVariant()

    @property
    def list(self):
        return next(item for item in self.items() if item.property('contentY') is not None)

    async def drawn(self):
        await asyncio.sleep(0.5)

    async def scroll_to_the_end(self):
        await self.drawn()
        end = self.list.property('contentHeight') - self.list.height()
        self.assertGreater(end, 0)
        self.list.setProperty('contentY', end)
        return end

    async def choose_the_amount(self, amount=ONCHAIN):
        self.window.startSwap()
        await self.until(lambda: self.window.swapHelper() is not None and int(self.window.swapHelper().state) == READY)
        self.watch(self.window.swapHelper())
        self.helper.sliderPos = amount
        await self.until(lambda: self.buttons().get('Ok'))

    async def confirm(self):
        await self.choose_the_amount()
        self.press('Ok')

    async def confirm_and_be_refused(self):
        await self.confirm()
        await self.refused()

    async def refused(self):
        await self.until(lambda: self.note() == T and 'X' not in self.buttons())
        self.assertEqual((T, [STARTED]), (self.note(), self.states))

    def raise_the_fee_estimates(self):
        for target, fee in list(self.net.fee_estimates.data.items()):
            self.net.fee_estimates.set_data(target, 3 * fee)

    async def everything_changes(self, *, max_reverse=10**8):
        """the provider publishes other terms, the fee estimates rise, and the window is told"""
        self.sm.update_pairs(SwapFees(
            percentage=Decimal(1), mining_fee=4000, min_amount=1, max_forward=10**8, max_reverse=max_reverse))
        self.raise_the_fee_estimates()
        util.trigger_callback('fee', self.net.fee_estimates)
        await self.drawn()

    async def assert_the_rows_stand_still(self):
        rows = {'You send': [100_000], 'You receive': [100_000], 'Server fee': [0, '+ 0.00%'], 'Mining fee': [self.sent_fee()]}
        self.assertEqual(rows, self.rows())
        await self.everything_changes(max_reverse=50_000)  # less than the amount: computed again, the swap would not be valid
        self.assertEqual(rows, self.rows())
        self.helper.tx_update_pushback_timer()  # as if a fee event right before Ok had started it, and it fires only now
        await self.drawn()
        self.assertEqual(rows, self.rows())

    async def assert_ok_sends_what_the_rows_say(self):
        """after everything_changes. «You receive» by hand: 100000 - 4000, less 1/101 of that, rounded up"""
        rows = self.rows()
        self.states.clear()
        self.press('Ok')
        await self.refused()
        self.assertEqual({'You send': [100_000], 'You receive': [95_049], 'Server fee': [4000, '+ 1.00%'],
                          'Mining fee': [self.sent_fee()]}, rows)

    # --- the cells ---

    async def r1_left_only_through_cancel(self):
        await self.confirm_and_be_refused()
        self.assertEqual({PROVIDER: False, 'Cancel': True}, self.buttons())
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self.window.goBack()
        await self.drawn()
        self.assertEqual(({PROVIDER: False, 'Cancel': True}, T), (self.buttons(), self.note()))
        self.press('Cancel')
        await self.assert_unknown()
        await self.until(lambda: 'X' in self.buttons())
        self.assertEqual(({PROVIDER: False, 'Ok': False, 'X': True}, E), (self.buttons(), self.note()))
        self.press('X')
        await self.until(lambda: sip.isdeleted(self.helper))
        self.assertTrue(sip.isdeleted(self.helper))

    async def r2_cancel_at_the_instant_the_first_send_ends(self):
        gate, first, can_cancel_after = self.held(self.refuse), [], []

        def press(_first_ended):  # before the coroutine of the window goes on
            self.press('Cancel')
            can_cancel_after.append(self.helper.canCancel)

        def on_can_cancel():
            if not first:
                first.append(self.helper._fut_htlc_wait)
                first[0].add_done_callback(press)
        await self.confirm()
        self.helper.canCancelChanged.connect(on_can_cancel)
        await self.until(lambda: len(self.sent) == 1 and 'Cancel' in self.buttons())
        gate.set()
        await self.until(lambda: self.note() == T and 'X' not in self.buttons())
        self.assertEqual([False], can_cancel_after)  # pressed, and taken
        self.assertEqual((T, {PROVIDER: False, 'Cancel': True}), (self.note(), self.buttons()))
        self.press('Cancel')
        await self.assert_unknown()

    async def r3_the_rows_are_the_ones_of_the_sent_swap(self):
        await self.choose_the_amount()
        self.raise_the_fee_estimates()  # the window is not told yet
        self.press('Ok')
        await self.refused()
        await self.assert_the_rows_stand_still()
        self.answer = self.accept
        await self.mine_blocks(1)
        await self.assert_success()
        await self.assert_the_rows_stand_still()
        self.assertEqual('Success!', self.note())

    async def r4_a_new_note_is_shown_from_its_beginning(self):
        gate = self.held(self.refuse)
        await self.confirm()
        await self.until(lambda: len(self.sent) == 1 and 'Cancel' in self.buttons())
        await self.scroll_to_the_end()
        gate.set()
        await self.until(lambda: self.note() == T)
        await self.drawn()
        self.assertEqual((T, 0), (self.note(), self.list.property('contentY')))
        await self.scroll_to_the_end()
        self.press('Cancel')
        await self.assert_unknown()
        await self.drawn()
        self.assertEqual((E, 0), (self.note(), self.list.property('contentY')))

    async def r5_the_list_is_not_taken_from_under_a_finger(self):
        await self.confirm_and_be_refused()
        await self.drawn()
        text = next(item for item in self.items() if item.property('text') == T and item.property('lineCount'))
        scrolled = text.mapToItem(self.list, QPointF(0, text.height())).y() - 40  # its last lines at the top of the list
        self.list.setProperty('contentY', scrolled)
        QTest.mousePress(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         self.list.mapToScene(QPointF(self.list.width() / 2, 20)).toPoint())
        self.channel = SimpleNamespace(is_open=lambda: False)  # the wallet gives up by itself
        await self.assert_unknown()
        await self.drawn()
        self.assertEqual((E, scrolled), (self.note(), self.list.property('contentY')))

    async def r6_a_new_note_stops_a_running_flick(self):
        await self.confirm_and_be_refused()
        await self.drawn()
        flicking = []

        def is_open():  # the wallet's last look: it gives up by itself
            flicking.append(self.list.property('flicking'))
            return False
        self.list.flick(0, -1500)
        await self.until(lambda: self.list.property('contentY') > 0)
        self.channel = SimpleNamespace(is_open=is_open)
        await self.assert_unknown()
        await self.drawn()
        self.assertEqual([True], flicking)
        self.assertEqual((E, 0), (self.note(), self.list.property('contentY')))

    async def r7_the_rows_after_cancel_and_of_the_next_swap(self):
        await self.confirm_and_be_refused()
        self.press('Cancel')
        await self.assert_unknown()
        await self.assert_the_rows_stand_still()
        await self.everything_changes()
        self.window.watchOk(dict(self.button_items())['Ok'])
        self.helper.setReadyState()  # as the window does when another provider was chosen
        await self.until(lambda: self.buttons().get('Ok'))
        changes = self.changes_of_ok()
        await self.assert_ok_sends_what_the_rows_say()
        self.assertEqual([[True, self.sent_fee()]], changes)

    async def fail_while_everything_changes(self, method, answer, amount=ONCHAIN):
        """Ok is pressed, everything changes while the provider keeps its answer to `method` back, and it answers. ->
        the rows before Ok, the rows during the attempt, the changes of Ok until the rows were computed again"""
        on_state_changed = QESwapHelper.on_state_changed  # in the app Qt has a thread of its own, and runs it later
        self.patch(QESwapHelper, 'on_state_changed',
                   lambda helper: asyncio.get_running_loop().call_later(0.05, on_state_changed, helper))
        await self.choose_the_amount(amount)
        transport, gate, asked = self.helper.swap_transport, asyncio.Event(), []
        honest = transport.send_request_to_server

        async def answer_later(asked_method, request_data):
            if asked_method != method:
                return await honest(asked_method, request_data)
            asked.append(method)
            await gate.wait()
            return answer()
        transport.send_request_to_server = answer_later
        before = self.rows()
        self.window.watchOk(dict(self.button_items())['Ok'])
        self.press('Ok')
        await self.until(lambda: asked)
        self.assertEqual(([method], [STARTED]), (asked, self.states))
        await self.everything_changes()
        during = self.rows()
        gate.set()
        await self.until(lambda: self.states == [STARTED, FAILED])
        self.assertEqual([STARTED, FAILED], self.states)
        await self.drawn()
        del transport.send_request_to_server
        return before, during, self.changes_of_ok()

    async def assert_failed_and_again(self, said, before, during, changes):
        self.assertEqual(said, self.note())
        await self.assert_ok_sends_what_the_rows_say()
        self.assertEqual([[False, *before['Mining fee']], [True, self.sent_fee()]], changes)
        self.assertNotEqual([self.sent_fee()], before['Mining fee'])  # the estimates did change
        self.assertEqual(before, during)

    async def r8_after_an_error_of_the_server(self):
        def busy():
            raise SwapServerError('busy')
        await self.assert_failed_and_again('Error: busy', *await self.fail_while_everything_changes('createnormalswap', busy))

    async def r9_after_a_payment_that_never_came(self):
        later = time.time() + 301  # the hold invoice lives 300 s
        with mock.patch('electrum.submarine_swaps.now', lambda: later):
            rows = await self.fail_while_everything_changes('addswapinvoice', dict)
        await self.assert_failed_and_again('Swap failed!', *rows)

    async def r10_the_other_direction(self):
        self.alice.config.FEE_POLICY_SWAPS = 'eta:2'  # 25 sat/vB here, for the 150 vB of a claim; then three times that
        self.sm.percentage = Decimal(0)
        self.patch(self.lnw, 'num_sats_can_send', lambda *args, **kwargs: 300_000)

        def busy():
            raise SwapServerError('busy')
        before, during, changes = await self.fail_while_everything_changes('createswap', busy, -50_000)
        self.assertEqual({'You send': [50_000], 'You receive': [46_250], 'Server fee': [0, '+ 0.00%'], 'Mining fee': [3750]},
                         before)
        self.assertEqual(('Error: busy', {'You send': [50_000], 'You receive': [34_250], 'Server fee': [4000, '+ 1.00%'],
                                          'Mining fee': [11_250]}), (self.note(), self.rows()))
        self.assertEqual([[False, 3750], [True, 11_250]], changes)
        self.assertEqual(before, during)
        sent = []

        async def reverse_swap(*, transport, **amounts):
            sent.append(amounts)
        self.sm.reverse_swap = reverse_swap
        self.press('Ok')
        await self.until(lambda: self.note() == 'Swap failed!')
        self.assertEqual([dict(lightning_amount_sat=50_000, expected_onchain_amount_sat=45_500, prepayment_sat=8000)], sent)

    # --- under the question ---

    def dialogs(self):
        return [dialog.property('title') for dialog in self.window.property('activeDialogs').toVariant()]

    async def ok_and_the_question(self, amount=ONCHAIN):
        self.window.setProperty('question', True)
        await self.choose_the_amount(amount)
        self.press('Ok')
        await self.until(lambda: 'Yes' in self.buttons())
        await self.drawn()
        self.assertEqual((['Lightning Swap', 'Confirm Lightning swap?'], []), (self.dialogs(), self.states))

    def ask_the_server(self, change=lambda answer: None):
        """-> what the window asks of the honest server, whose answer is changed"""
        transport, asked = self.helper.swap_transport, []
        honest = transport.send_request_to_server

        async def ask(method, data):
            asked.append((method, data.get('invoiceAmount')))
            answer = await honest(method, data)
            change(answer)
            return answer
        transport.send_request_to_server = ask
        return asked

    async def r11_new_terms_under_the_question(self):
        await self.ok_and_the_question()
        asked = self.ask_the_server()
        rows = self.rows()
        await self.everything_changes(max_reverse=50_000)
        self.assertEqual(rows, self.rows())
        self.helper.tx_update_pushback_timer()  # as in r3
        await self.drawn()
        self.assertEqual(rows, self.rows())
        self.press('Yes')
        await self.refused()
        self.assertEqual({'You send': [100_000], 'You receive': [100_000], 'Server fee': [0, '+ 0.00%'],
                          'Mining fee': [self.sent_fee()]}, rows)
        self.assertEqual((rows, ('createnormalswap', 100_000)), (self.rows(), asked[0]))
        sent = [txout.value for txout in Transaction(self.sent[0][2]).outputs()]
        self.assertIn(100_000, sent)

    async def r12_the_server_does_not_agree_any_more(self):
        await self.ok_and_the_question()

        def dearer(answer):
            if 'expectedAmount' in answer:
                answer['expectedAmount'] = 105_000
        self.ask_the_server(dearer)
        await self.everything_changes()
        self.press('Yes')
        await self.until(lambda: self.states == [STARTED, FAILED] and self.buttons().get('Ok'))
        self.assertEqual(('Error: fswap check failed: onchain_amount is not what we estimated: onchain_amount=105000 != '
                          'expected_onchain_amount_sat=100000', []), (self.note(), self.sent))
        del self.helper.swap_transport.send_request_to_server
        self.window.setProperty('question', False)
        await self.drawn()  # a question that is still fading takes the press
        await self.assert_ok_sends_what_the_rows_say()

    async def r13_the_other_direction_under_the_question(self):
        self.alice.config.FEE_POLICY_SWAPS = 'eta:2'  # as r10
        self.sm.percentage, self.sm.mining_fee = Decimal(0), 500
        self.patch(self.lnw, 'num_sats_can_send', lambda *args, **kwargs: 300_000)
        sent = []

        async def reverse_swap(*, transport, **amounts):
            sent.append(amounts)
        self.sm.reverse_swap = reverse_swap
        await self.ok_and_the_question(-50_000)
        rows = {'You send': [50_000], 'You receive': [45_750], 'Server fee': [500, '+ 0.00%'], 'Mining fee': [3750]}
        self.assertEqual(rows, self.rows())
        await self.everything_changes()
        self.assertEqual(rows, self.rows())
        self.press('Yes')
        await self.until(lambda: self.note() == 'Swap failed!')
        self.assertEqual([dict(lightning_amount_sat=50_000, expected_onchain_amount_sat=49_500, prepayment_sat=1000)], sent)
        await self.drawn()
        self.assertEqual({'You send': [50_000], 'You receive': [34_250], 'Server fee': [4000, '+ 1.00%'],
                          'Mining fee': [11_250]}, self.rows())

    async def r14_another_provider_under_the_question(self):
        await self.ok_and_the_question()
        asked = self.ask_the_server()
        await self.everything_changes()
        self.helper.setReadyState()  # as the window does when another provider was chosen
        self.press('Yes')
        await self.until(lambda: self.dialogs() == ['Lightning Swap'] and self.buttons().get('Ok'))
        self.assertEqual(([], [], ['Lightning Swap']), (asked, self.states, self.dialogs()))
        del self.helper.swap_transport.send_request_to_server
        self.window.setProperty('question', False)
        await self.drawn()  # as r12
        await self.assert_ok_sends_what_the_rows_say()

    async def offer_two_providers(self):
        """and scroll to the button that shows them"""
        terms = SwapFees(percentage=Decimal(0), mining_fee=0, min_amount=1, max_forward=10**8, max_reverse=10**8)
        self.helper.recent_offers = [
            SwapOffer(pairs=terms, relays=[], pow_bits=20, server_pubkey=key * 32, timestamp=1) for key in ('aa', 'bb')]
        self.helper.offersUpdated.emit()
        await self.until(lambda: self.buttons().get(PROVIDER))
        await self.scroll_to_the_end()
        await self.drawn()

    async def r15_two_fingers_on_ok_and_on_the_providers(self):
        self.held(self.refuse)
        question = 'Confirm Lightning swap?'
        await self.choose_the_amount()
        await self.offer_two_providers()
        at = {label: self.center(item) for label, item in self.button_items() if label in (PROVIDER, 'Ok')}

        async def press_both(first, second, together):
            a, b = (at[first].x(), at[first].y()), (at[second].x(), at[second].y())
            self.window.touch('press', *a, '', 0, 0)
            self.window.touch('stationary', *a, 'press', *b)
            await asyncio.sleep(0.05)
            self.window.touch('release', *a, 'release' if together else 'stationary', *b)
            if not together:
                self.window.touch('stationary', *a, 'release', *b)
            await self.drawn()
            return self.dialogs()[1:], list(self.states)
        for together in (True, False):
            for asks in (True, False):
                self.window.setProperty('question', asks)
                with self.subTest(together=together, asks=asks):
                    self.assertEqual(([PROVIDERS], []), await press_both(PROVIDER, 'Ok', together))
                    self.window.goBack()
                    await self.until(lambda: len(self.dialogs()) == 1)
                    await self.drawn()
        self.window.setProperty('question', True)
        for together in (True, False):
            with self.subTest(together=together):
                self.assertEqual(([question], []), await press_both('Ok', PROVIDER, together))
                self.press('No')
                await self.until(lambda: len(self.dialogs()) == 1 and self.buttons().get('Ok'))
                await self.drawn()
        self.window.setProperty('question', False)
        self.assertEqual(([], [STARTED]), await press_both('Ok', PROVIDER, True))
        self.assertFalse(self.buttons()[PROVIDER])

    # --- between Ok and Android's prompt ---

    async def tap(self, label):
        """with one finger -> the dialogs over the swap window"""
        at = self.center(dict(self.button_items())[label])
        self.window.touch('press', at.x(), at.y(), '', 0, 0)
        await asyncio.sleep(0.05)
        self.window.touch('release', at.x(), at.y(), '', 0, 0)
        await self.drawn()
        return self.dialogs()[1:]

    async def r16_the_providers_before_the_prompt(self):
        async def the_list_opens():
            self.assertEqual([PROVIDERS], await self.tap(PROVIDER))
            self.window.goBack()
            await self.until(lambda: not self.dialogs()[1:] and self.buttons().get('Ok'))
            await self.drawn()

        async def ok_and_no_list():
            self.assertEqual([], await self.tap('Ok'))
            self.assertEqual(([], []), (await self.tap(PROVIDER), self.states))
        await self.choose_the_amount()
        await self.offer_two_providers()
        self.window.setProperty('prompt', True)
        await the_list_opens()
        await ok_and_no_list()
        self.helper.authCancel()
        await the_list_opens()
        await ok_and_no_list()
        self.helper.authProceed()
        await self.refused()
        self.assertEqual(([70], []), (self.heights(), self.dialogs()[1:]))

    async def r17_the_slider_before_the_prompt(self):
        await self.choose_the_amount()
        await self.scroll_to_the_end()
        await self.drawn()
        slider = next(item for item in self.items() if item.property('usable') is not None)

        def look():
            return int(slider.property('value')), int(self.helper.sliderPos), self.rows()['You send']

        async def drag():
            """the handle, to the right"""
            at = self.center(slider.property('handle'))
            self.window.touch('press', at.x(), at.y(), '', 0, 0)
            for step in range(1, 11):
                self.window.touch('move', at.x() + 3 * step, at.y(), '', 0, 0)
                await asyncio.sleep(0.02)
            self.window.touch('release', at.x() + 30, at.y(), '', 0, 0)
            await self.drawn()
        self.window.setProperty('prompt', True)
        await self.tap('Ok')
        await drag()
        self.assertEqual((100_000, 100_000, [100_000]), look())
        self.helper.authCancel()
        await drag()
        value, position, sent = look()
        self.assertGreater(value, 100_000)
        self.assertEqual((value, [value]), (position, sent))

    # --- an error after the swap is registered ---

    async def r18_an_error_about_the_invoice(self):
        async def busy():
            raise SwapServerError('busy')
        self.before_the_payment = busy
        self.answer = self.accept
        await self.confirm()
        await self.until(lambda: self.states == [STARTED, FAILED] and self.buttons().get('Ok'))
        self.assertEqual(('Error: busy', [STARTED, FAILED], []), (self.note(), self.states, self.left()))
        del self.before_the_payment
        self.press('Ok')
        await self.until(lambda: len(self.states) == 4)
        self.assertEqual(([STARTED, FAILED, STARTED, SUCCESS], [70]), (self.states, self.heights()))


if __name__ == '__main__':
    app = QGuiApplication(sys.argv[:1])
    app.setFont(QFont('Roboto'))
    qmlRegisterType(QESwapHelper, 'org.electrum', 1, 0, 'SwapHelper')
    result = unittest.TextTestRunner(stream=sys.stdout).run(unittest.TestSuite([InTheWindow(sys.argv[1])]))
    sys.stdout.flush()
    os._exit(0 if result.testsRun == 1 and result.wasSuccessful() else 1)
