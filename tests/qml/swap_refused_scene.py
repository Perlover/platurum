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
- r3: the row «Mining fee» shows what the sent transaction pays (from its bytes): the estimates rise right before Ok,
  while the wallet tries again, and beside «Success!».
- r4: a list scrolled to its end shows T, and then E, from the beginning.
- r5: it does not move under a finger that lies on it.
- r6: a flick that is still running does not move it on from there.
"""
import asyncio
import os
import re
import sys
import tempfile
import unittest
from types import SimpleNamespace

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
from electrum.transaction import Transaction

from .test_swap_refused import E, ONCHAIN, RefusedFundingCase, ROOT, STARTED, T, Transport

M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
READY = 3  # QESwapHelper.State, as SwapDialog.qml reads it
PROVIDER = 'Choose swap provider'  # (shown always; off, as the stand-in transport has no offers)


def cut(source, start):
    """the block of main.qml that begins with the line(s) `start`"""
    begin, end = source.index(start), '\n    }\n'
    return source[begin:source.index(end, begin) + len(end)]


with open(os.path.join(M3, 'main.qml'), encoding='utf-8') as _f:
    _MAIN = _f.read()
_SCENE = '''
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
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
    function handleAuthRequired(object, method, message) { object.authProceed() }
    function askToQuit() { console.warn('the window was left, and Back went on to the app') }
    function swapHelper() { return activeDialogs.length ? activeDialogs[0].swaphelper : null }
''' + '\n'.join(cut(_MAIN, start) for start in (
    '    property alias messageDialog: _messageDialog\n', '    Component {\n        id: swapDialog\n',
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
            self._app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 5)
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

    def mining_fee(self):
        row = next(item for item in self.items() if item.property('label') == 'Mining fee')
        return [int(re.sub(r'\D', '', item.property('amountText'))) for item in self.items(row)
                if item.property('amountText')]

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

    async def choose_the_amount(self):
        self.window.startSwap()
        await self.until(lambda: self.window.swapHelper() is not None and int(self.window.swapHelper().state) == READY)
        self.watch(self.window.swapHelper())
        self.helper.sliderPos = ONCHAIN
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

    async def the_fee_estimates_rise(self):
        valid = []
        self.helper.validChanged.connect(lambda: valid.append(self.helper.valid))
        self.raise_the_fee_estimates()
        util.trigger_callback('fee', self.net.fee_estimates)
        await self.until(lambda: valid == [False, True])  # the window computed its rows again
        self.assertEqual([False, True], valid)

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

    async def r3_the_mining_fee_is_the_one_of_the_sent_tx(self):
        await self.choose_the_amount()
        self.raise_the_fee_estimates()  # the window is not told yet
        self.press('Ok')
        await self.refused()
        fee = COIN - sum(txout.value for txout in Transaction(self.sent[0][2]).outputs())  # the wallet's one coin: 1 BTC
        self.assertEqual([fee], self.mining_fee())
        await self.the_fee_estimates_rise()
        self.assertEqual([fee], self.mining_fee())
        self.answer = self.accept
        await self.mine_blocks(1)
        await self.assert_success()
        await self.the_fee_estimates_rise()
        self.assertEqual(('Success!', [fee]), (self.note(), self.mining_fee()))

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
        end = await self.scroll_to_the_end()
        QTest.mousePress(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, self.center(self.list))
        self.channel = SimpleNamespace(is_open=lambda: False)  # the wallet gives up by itself
        await self.assert_unknown()
        await self.drawn()
        self.assertEqual((E, end), (self.note(), self.list.property('contentY')))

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


if __name__ == '__main__':
    app = QGuiApplication(sys.argv[:1])
    app.setFont(QFont('Roboto'))
    qmlRegisterType(QESwapHelper, 'org.electrum', 1, 0, 'SwapHelper')
    result = unittest.TextTestRunner(stream=sys.stdout).run(unittest.TestSuite([InTheWindow(sys.argv[1])]))
    sys.stdout.flush()
    os._exit(0 if result.testsRun == 1 and result.wasSuccessful() else 1)
