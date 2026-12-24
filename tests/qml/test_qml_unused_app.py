"""Platurum (BR-539, 1.1.1, the owner's variant 2): no window at the start any more; the quiet card «Channel checks in
the background» of the Channels tab, its dot on the tab, «Done» / «The switch is still on» on the way back from the
settings, «Hide» for good. The Settings row of BR-391 stays (TestTheSettingsRow).

- TestNoWindowAtTheStart - linter (§C rule 3: it reads main.qml as text): main.qml's own startupWarningsDone and
  maybeShowRestoreStep, cut from the file and run in a QJSEngine over stand-ins (as BR-26's and BR-259's cells do), with
  a Network that would have asked in 1.1.0 (Android may pause the app, never asked): nothing opens, nothing is
  marked; the restore step still comes when due; the window's function and texts are gone from the file.
- TestTheWayBack - linter (reads main.qml as text): main.qml's own handler of the application's state, cut from the file
  and run in a QJSEngine: the app coming to the front asks Network for the card's state again, no other state does.
- TestTheCard: scenes (offscreen Qt, Material style, Roboto; the driver and the window of test_qml_whats_new_scenes):
  the REAL UnusedAppCard.qml over a Network whose properties and slots are the REAL ones of QENetwork (its functions
  bound to a scene object with the same signal), over the REAL ChannelWatchManager and a REAL SimpleConfig in a
  temporary directory (its config file read back from the disk); only the Java job service is a stand-in (whether
  Android may pause the app, how the phone names the switch, the screen it opens) and the count of watched channels.
  Real touches on the card's buttons.
- TestTheDot: the REAL WalletMainView.qml (its four tabs plain stand-ins, as test_qml_whats_new_scenes) over the same
  Network: the dot of the Channels tab while the card asks and was never seen; opening the tab puts it out for good;
  a card that appears while the tab is open never lights it; leaving the tab ends «Done».
- TestTheTopOfTheTab: the REAL ChannelsTab.qml inside the REAL WalletMainView.qml over the same Network, with a wallet of
  channels (its model, amounts and the state of its channel backup are stand-ins): the card stands below the backup's
  row, and the tab shows its beginning - «You have N open channels», that row, the card's top - however its header grew:
  the card there since the start, «The switch is still on» after it, the card appearing while the app is alive (on the
  open tab and while another tab is open), no card at all, «Hide», a list with no channel. A list the person scrolled
  away stays where it is while the card comes and goes; once they are back at the top it stays at the top again; opened
  by the tab's dot it shows its beginning, what the dot is for. Real touches and drags.
- TestTheDotInside, TestTheDotsPlace (BR-729, track channels-dot): the same tab over the REAL QEChannelBackup (its store, its
  end of a round, its properties; no thread of it runs), the real page «Channel backup» on the same stack: where the dot of
  the tab leads, what puts each dot out, and where it stands (against M3ListItem, TextMetrics and the drawn capitals).
- TestTheCardsDotInTheRealNetwork (BR-729): a QML binding to the real QENetwork follows the dot of the card's title.
- TestNothingCut: the card at 320 and 360 dp, x1 and x3 (system font 2.0 x «Text size» 150 %), light and dark,
  English, Russian and Arabic from the shipped catalog (the app's translator): every text whole and inside the card,
  the buttons inside the card, the card inside the window; Arabic mirrored (the window given main.qml's two
  LayoutMirroring lines as text - a linter part): the title's icon on the right of the title.
- TestTheSettingsRow (BR-391 K3, kept): the real SettingsTab of a COPY of the Material 3 QML in the scene of
  test_qml_full_log, with a `Network` stand-in; a real touch on the row's button.

Expected values are literals: the English texts of the design sheet of variant 2 (notes/design/br539-variants,
VARIANT['en_UK']), the Russian ones of the same sheet and of the catalog (the stock switch's name: the string
unused_apps_switch of the Settings app of the emulator's Android 14 image, aapt2 dump; Android 15 names it
«Manage app if unused», unused_apps_switch_v2 of its image), the colours of M3Theme written by hand
(surfaceContainerLow light, successContainer light and dark), the names of the config keys.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from PyQt6.QtCore import QUrl
from PyQt6.QtQml import QQmlComponent, QQmlEngine

from electrum.channel_watch import ChannelWatchManager
from electrum.gui.qml.qenetwork import QENetwork

from . import test_qml_full_log as full_log
from . import test_qml_gossip_default as gossip
from . import test_qml_whats_new_scenes as wn
from .qt_util import create_qcoreapplication, delete_qobject
from .test_qml_full_log import M3, ROOT, ICONS

TITLE = 'Channel checks in the background'
BODY = 'If Platurum is not opened for a few months, Android may pause it, and the channel checks stop.'
LEAD = "In Platurum's settings, turn off:"
STOCK = '“Pause app activity if unused”'
SAMSUNG = '“Remove permissions if app is unused”'
MANAGE = '“Manage app if unused”'
STILL = 'The switch is still on'
DONE = 'Done: Platurum will keep checking your channels'
ASK_TEXTS = [TITLE, BODY, LEAD, STOCK, 'Open settings', 'Hide']
RU_ASK = ['Проверка каналов в фоне',
          'Если Platurum не открывать несколько месяцев, Android может его приостановить, и проверка каналов '
          'остановится.',
          'В настройках Platurum выключите:',
          '«Приостановить работу в неактивный период»', 'Открыть настройки', 'Скрыть']
ROW_TEXT = ('Android may pause Platurum if it is not opened for a few months, and then it cannot check your channels '
            'while it is closed. Turn off pausing for Platurum in its settings.')


class TestNoWindowAtTheStart(unittest.TestCase):
    """linter (reads main.qml as text and runs two of its functions)."""

    STANDS = r'''
var calls = [];
var later = [];
var Qt = { callLater: function (f) { later.push(f) }, ApplicationActive: 4, application: { state: 4 } };
function qsTranslate(context, text) { return context + '|' + text }
// what 1.1.0 asked on: Android may pause the app, channels watched, never asked
var Network = {
    unusedAppRestricted: true, unusedAppAskDue: true, unusedAppCard: 'ask', unusedAppCardDot: true,
    markUnusedAppAsked: function () { calls.push('marked') },
    markUnusedAppCardSeen: function () { calls.push('seen') },
    openUnusedAppSettings: function () { calls.push('settings') }
};
var wallet = { name: 'w1', isLightning: true, channelBackup: { restorePending: @RESTORE@, walletPath: '/w/w1' } };
var Daemon = { currentWallet: wallet };
var app = {
    _restoreStepShown: {},
    routes: { channelBackupRestore: 'restore' },
    pushPage: function (url) { calls.push('push:' + url) },
    stack: { depth: 1 },
    activeDialogs: [],
    pendingIntent: '',
    Overlay: { overlay: { children: [] } },
    messageDialog: { createObject: function (parent, props) { calls.push('dialog'); return { open: function () {
        calls.push('open') }, accepted: { connect: function () {} } } } },
    maybeShowRestoreStep: function () { return maybeShowRestoreStep() }
};
'''
    WARNINGS_DONE = "startupWarningsDone();\ncalls.push('handlers-done');\nwhile (later.length) later.shift()();\n"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)  # (a QJSEngine needs the application, as BR-26's cell)
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'main.qml'), encoding='utf-8') as f:
            cls.src = f.read()

    def run_js(self, restore):
        from PyQt6.QtQml import QJSEngine

        def cut(head):
            start = self.src.index(head)
            return self.src[start:self.src.index('\n    }\n', start) + len('\n    }\n')]
        code = cut('    function startupWarningsDone() {') + cut('    function maybeShowRestoreStep() {')
        engine = QJSEngine()
        result = engine.evaluate('(function () {\n' + self.STANDS.replace('@RESTORE@', restore) + code
                                 + self.WARNINGS_DONE + 'return JSON.stringify(calls);\n})()')
        self.assertFalse(result.isError(), result.toString())
        return json.loads(result.toString())

    def test_nothing_opens_after_the_warnings(self):
        # brief item 1: no window, nothing marked, at the first start as after an update
        self.assertEqual(self.run_js('false'), ['handlers-done'])

    def test_the_restore_step_still_comes(self):
        self.assertEqual(self.run_js('true'), ['handlers-done', 'push:restore'])

    def test_the_window_is_gone_from_the_file(self):
        for gone in ('maybeAskUnusedApp', 'markUnusedAppAsked', 'unusedAppAskDue', 'Keep Platurum checking your channels'):
            with self.subTest(gone):
                self.assertNotIn(gone, self.src)


class TestTheWayBack(unittest.TestCase):
    """linter (reads main.qml as text and runs one of its functions): the card's «Done» and «still on» come from here."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'main.qml'), encoding='utf-8') as f:
            cls.src = f.read()

    def calls(self, state):
        from PyQt6.QtQml import QJSEngine
        # the handler of Connections { target: Qt.application }
        block = self.src[self.src.index('        target: Qt.application\n'):]
        start = block.index('        function onStateChanged() {')
        code = block[start:block.index('\n        }\n', start) + len('\n        }\n')]
        engine = QJSEngine()
        result = engine.evaluate('''(function () {
var calls = [];
var Qt = { ApplicationActive: 4, application: { state: @STATE@ } };
var Network = { refreshBackgroundRestricted: function () { calls.push('battery') },
                refreshUnusedAppRestricted: function () { calls.push('pausing') } };
'''.replace('@STATE@', str(state)) + code + '''onStateChanged();
return JSON.stringify(calls);
})()''')
        self.assertFalse(result.isError(), result.toString())
        return json.loads(result.toString())

    def test_the_app_in_front_again_reads_the_switch(self):
        self.assertEqual(self.calls(4), ['battery', 'pausing'])

    def test_no_other_state_does(self):
        for state in (0, 1, 2):  # suspended, hidden, inactive
            with self.subTest(state=state):
                self.assertEqual(self.calls(state), [])


# ----------------------------------------------------------------------------------------------------- the scenes
# the Network of the scenes: QENetwork's own functions of the card, bound to a scene object with the same signal, over
# the real ChannelWatchManager and the scene's real SimpleConfig (`sc`); the Java job service and the count of watched
# channels are stand-ins
_NETWORK = r'''
import logging
import electrum.channel_watch as channel_watch
from electrum.gui.qml.qenetwork import QENetwork
from electrum.channel_watch import ChannelWatchManager
channel_watch.count_watched_channels = lambda config: args.get('channels', 1)


class JobService:  # ChannelWatchJobService.java: the three calls of the card
    def __init__(self):
        self.paused = bool(args.get('paused', True))
        self.kind = args.get('kind', 'pause')
        self.opened = 0

    def isPausedIfUnused(self, context):
        return self.paused

    def unusedAppSwitchKind(self):
        return self.kind

    def openUnusedAppSettings(self, context):
        self.opened += 1
        return bool(args.get('opens', True))


job = JobService()


class Network(QObject):
    unusedAppRestrictedChanged = pyqtSignal()
    unusedAppCardTitleDotChanged = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.unusedAppRestrictedChanged.connect(self.unusedAppCardTitleDotChanged)
        self._channel_watch = ChannelWatchManager(sc, job_service=job, context='context')
        self._unused_app_card_opened = False
        self._unused_app_card_lit = None
        self._logger = logging.getLogger('scene.network')

    _unused_app_card = QENetwork._unused_app_card
    unusedAppRestricted = pyqtProperty(bool, QENetwork.__dict__['unusedAppRestricted'].fget,
                                       notify=unusedAppRestrictedChanged)
    unusedAppCard = pyqtProperty(str, QENetwork.__dict__['unusedAppCard'].fget, notify=unusedAppRestrictedChanged)
    unusedAppCardDot = pyqtProperty(bool, QENetwork.__dict__['unusedAppCardDot'].fget,
                                    notify=unusedAppRestrictedChanged)
    unusedAppCardTitleDot = pyqtProperty(bool, QENetwork.__dict__['unusedAppCardTitleDot'].fget,
                                         notify=unusedAppCardTitleDotChanged)
    unusedAppSwitchKind = pyqtProperty(str, QENetwork.__dict__['unusedAppSwitchKind'].fget,
                                       notify=unusedAppRestrictedChanged)

    @pyqtProperty(bool, constant=True)
    def isConnected(self):
        return False

    @pyqtProperty(str, constant=True)
    def server(self):
        return ''

    @pyqtProperty(bool, constant=True)
    def isTestNet(self):
        return False

    @pyqtProperty(str, constant=True)
    def networkName(self):
        return 'regtest'

    @pyqtSlot()
    def markUnusedAppCardSeen(self):
        QENetwork.markUnusedAppCardSeen(self)

    @pyqtSlot()
    def hideUnusedAppCard(self):
        QENetwork.hideUnusedAppCard(self)

    @pyqtSlot()
    def unusedAppCardPressed(self):
        QENetwork.unusedAppCardPressed(self)

    @pyqtSlot()
    def openUnusedAppSettingsFromCard(self):
        QENetwork.openUnusedAppSettingsFromCard(self)

    @pyqtSlot(result=bool)
    def openUnusedAppSettings(self):
        return QENetwork.openUnusedAppSettings(self)

    @pyqtSlot()
    def leaveUnusedAppCard(self):
        QENetwork.leaveUnusedAppCard(self)

    @pyqtSlot()
    def refreshUnusedAppRestricted(self):
        QENetwork.refreshUnusedAppRestricted(self)


'''

_STEPS = r'''
    elif op == 'back':  # back from the settings of Android: the switch as arg left it (main.qml's onStateChanged)
        job.paused = bool(arg)
        network.refreshUnusedAppRestricted()
        settle(0.2)
        out.append(None)
    elif op == 'opened':
        out.append(job.opened)
    elif op == 'keys':  # the app's config file as read back from the disk: the card's keys
        with open(os.path.join(args['data'], 'config'), encoding='utf-8') as f:
            d = json.load(f)
        out.append({k: d.get(k) for k in ('platurum_unused_app_card_hidden', 'platurum_unused_app_card_seen')})
    elif op == 'png':
        w.grabWindow().save(arg)
        out.append(None)
    else:
        raise SystemExit('unknown step ' + op)'''


def _driver():
    d = wn._DRIVER
    a = d.index('class Network(QObject):')
    b = d.index("sc = SimpleConfig({'electrum_path': args['data']})")
    d = d[:a] + d[b:]
    old = "config = QEConfig(sc)\n"
    assert d.count(old) == 1
    d = d.replace(old, old + _NETWORK)
    old = "    else:\n        raise SystemExit('unknown step ' + op)"
    assert d.count(old) == 1
    d = d.replace(old, _STEPS)
    return d


_DRIVER = _driver()

# the wallet of the Channels tab's scene: what ChannelsTab.qml and M3ChannelDelegate read of it (args: `nchan` channels;
# `backup`: whether the backup has its state row; `backup_dot`: whether it lights the tab's dot)
_WALLET_OF_CHANNELS = r'''
from PyQt6.QtCore import QAbstractListModel, QModelIndex, Qt
from electrum.gui.qml.qetypes import QEAmount


class Channels(QAbstractListModel):
    numChanged = pyqtSignal()
    ROLES = ('cid', 'state', 'state_code', 'initiator', 'capacity', 'can_send', 'can_receive', 'l_csv_delay',
             'r_csv_delay', 'send_frozen', 'receive_frozen', 'type', 'node_id', 'node_alias', 'short_cid',
             'funding_tx', 'is_backup', 'is_imported', 'local_capacity', 'remote_capacity', 'state_text')

    def __init__(self):
        super().__init__()
        self.n = args.get('nchan', 6)
        self.amount = QEAmount(amount_sat=300000)

    def rowCount(self, index=QModelIndex()):
        return self.n

    @pyqtProperty(int, notify=numChanged)
    def count(self):
        return self.n

    @pyqtProperty(int, notify=numChanged)
    def numOpenChannels(self):
        return self.n

    def roleNames(self):
        return {int(Qt.ItemDataRole.UserRole) + i: x.encode() for i, x in enumerate(self.ROLES)}

    def data(self, index, role):
        name = self.ROLES[role - int(Qt.ItemDataRole.UserRole)]
        if name in ('capacity', 'can_send', 'can_receive', 'local_capacity', 'remote_capacity'):
            return self.amount
        return {'cid': 'c%d' % index.row(), 'state': 'OPEN', 'state_text': 'Open', 'state_code': 4,
                'node_id': '02' + 'ab' * 32, 'node_alias': '', 'short_cid': '122x1x1', 'send_frozen': False,
                'receive_frozen': False, 'is_backup': False, 'is_imported': False}.get(name)


class Backup(QObject):
    changed = pyqtSignal()

    @pyqtProperty('QVariantMap', notify=changed)
    def state(self):
        if not args.get('backup', True):
            return {'number': 0}
        return {'number': 2, 'tone': 'warn', 'title': 'Backup only on this phone',
                'lines': ['If the phone is lost, the funds in your channels can be lost.'],
                'buttons': [{'text': 'Protect', 'action': 'protect'}]}

    @pyqtProperty(bool, notify=changed)
    def dot(self):
        return bool(args.get('backup_dot', False))

    @pyqtSlot()
    def dotSeen(self):
        pass

    @pyqtSlot()
    def verifyIfStale(self):
        pass


class Wallet(QObject):
    nameChanged = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._channels, self._backup = Channels(), Backup()
        self._amount = QEAmount(amount_sat=1500000)

    @pyqtProperty(str, constant=True)
    def name(self):
        return 'w'

    @pyqtProperty(bool, constant=True)
    def isLightning(self):
        return True

    @pyqtProperty(bool, constant=True)
    def canHaveLightning(self):
        return True

    @pyqtProperty(bool, constant=True)
    def isWatchOnly(self):
        return False

    @pyqtProperty(QObject, constant=True)
    def channelModel(self):
        return self._channels

    @pyqtProperty(QObject, constant=True)
    def channelBackup(self):
        return self._backup

    @pyqtProperty(QEAmount, constant=True)
    def lightningCanSend(self):
        return self._amount

    @pyqtProperty(QEAmount, constant=True)
    def lightningCanReceive(self):
        return self._amount

    @pyqtProperty(QEAmount, constant=True)
    def lightningCanReceiveParts(self):
        return self._amount

    @pyqtProperty(QEAmount, constant=True)
    def confirmedBalance(self):
        return self._amount

    @pyqtProperty(str, constant=True)
    def lightningNodePubkey(self):
        return '03' + 'cd' * 32

    @pyqtProperty(str, constant=True)
    def channelFundingNote(self):
        return ''

    @pyqtSlot(str, result=bool)
    def isValidChannelBackup(self, s):
        return False


'''


def _tab_driver():
    d = _DRIVER
    return d[:d.index('class Wallet(QObject):')] + _WALLET_OF_CHANNELS + d[d.index('class Daemon(QObject):'):]


_TAB_DRIVER = _tab_driver()

_CARD_HELPERS = r'''
    function _tap(x, y) {
        var target = app.contentItem
        var s = tc.touchEvent(target)
        s.press(0, target, x, y); s.commit()
        tc.wait(30)
        s = tc.touchEvent(target); s.release(0, target, x, y); s.commit()
        tc.wait(300)
    }
    function _press(name) {
        var b = _named(card, name)
        var p = b.mapToItem(null, b.width / 2, b.height / 2)
        _tap(p.x, p.y)
        return JSON.stringify({ tapped: name })
    }
    function _inside(item, outer) {
        var a = _box(item), b = _box(outer)
        return a[0] >= b[0] - 0.5 && a[1] >= b[1] - 0.5 && a[0] + a[2] <= b[0] + b[2] + 0.5
            && a[1] + a[3] <= b[1] + b[3] + 0.5
    }
    // every visible text and button of the card: its text, whether it is cut or outside the card
    function _parts(item, acc) {
        if (!item || !item.visible)
            return acc
        if (item.lineCount !== undefined && ('' + item.text) !== '' && item.width > 0)
            acc.push({ text: '' + item.text, truncated: item.truncated, inside: _inside(item, card),
                       wider: item.contentWidth > item.width + 0.5, box: _box(item), lines: item.lineCount })
        else if (item.variant !== undefined && item.text !== undefined && item.width > 0)
            acc.push({ button: '' + item.text, inside: _inside(item, card), box: _box(item) })
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _parts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _parts(item.contentItem, acc)
        return acc
    }
    function measure() {
        var parts = card.visible ? _parts(card, []) : []
        var title = _named(card, 'unusedAppCardTitle')
        var icon = title.parent.children[0]
        return JSON.stringify({ visible: card.visible, state: card.cardState, color: ('' + card.color).toLowerCase(),
                                texts: parts.filter(function(p) { return p.text !== undefined })
                                            .map(function(p) { return p.text }),
                                parts: parts, card: _box(card), window: [0, 0, app.width, app.height],
                                // across: the column scrolls down, as the tab's list does
                                inWindow: card.mapToItem(null, 0, 0).x >= 0
                                          && card.mapToItem(null, 0, 0).x + card.width <= app.width + 0.5,
                                titleBox: _box(title), iconBox: _box(icon), mirrored: card.LayoutMirroring.enabled })
    }
'''

# the card as the Channels tab places it on a phone (the summary column: 16 dp margins)
_CARD = wn._WINDOW_HEAD.replace('import "controls"', 'import QtTest\n\nimport "controls"') + r'''
    @MIRRORING@
    Flickable {
        anchors.fill: parent
        contentHeight: column.implicitHeight + 32
        ColumnLayout {
            id: column
            x: 16
            y: 16
            width: app.width - 32
            UnusedAppCard { id: card; Layout.fillWidth: true }
        }
    }
    TestCase { id: tc; when: false; name: 'card' }
''' + _CARD_HELPERS + r'''
    function tapOpen() { return _press('unusedAppCardOpen') }
    function tapHide() { return _press('unusedAppCardHide') }
    function leave() { Network.leaveUnusedAppCard(); return measure() }
}
'''


def _mirroring_lines():
    """linter: main.qml's two LayoutMirroring lines of the window, as text"""
    with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'main.qml'), encoding='utf-8') as f:
        lines = [x.strip() for x in f if x.strip().startswith('LayoutMirroring.')]
    assert len(lines) == 2, lines
    return '\n    '.join(lines)


_CARD_MIRRORED = _CARD.replace('@MIRRORING@', _mirroring_lines())
_CARD = _CARD.replace('@MIRRORING@', '')

# the real WalletMainView with its tabs as stand-ins, and the card beside it (hidden from view, as the real tab is
# when another tab is current)
assert wn._WALLET.endswith('}\n')
_WALLET = wn._WALLET[:-2] + r'''
    function tab(i) { view.currentTab = i; return dot() }
    // the slot the card's «Open settings» calls
    function openFromCard() { Network.openUnusedAppSettingsFromCard(); return dot() }
    function dot() {
        return JSON.stringify({ badge: view._channelsBadge, tab: view.currentTab, card: Network.unusedAppCard,
                                cardDot: Network.unusedAppCardDot, drawn: _all(view, 'm3Badge', []).filter(
                                    function(d) { return d.visible }).length })
    }
}
'''

# the same with the real ChannelsTab: where the parts of its top stand, down from the list's top edge
assert _WALLET.endswith('}\n')
_TAB = _WALLET.replace('import "controls"', 'import QtTest\n\nimport "controls"')[:-2] + r'''
    TestCase { id: tc; when: false; name: 'tab' }
    function explainMoney(topic, flag) {}
    function startSwap() {}
    function _starting(item, text) {  // the visible text that starts so
        if (!item || !item.visible)
            return null
        if (item.lineCount !== undefined && ('' + item.text).indexOf(text) === 0)
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var found = _starting(kids[i], text)
            if (found)
                return found
        }
        return null
    }
    function _tabList(item) {  // the tab's list: the one with a header
        if (item.headerItem)
            return item
        for (var i = 0; i < item.children.length; i++) {
            var found = _tabList(item.children[i])
            if (found)
                return found
        }
        return null
    }
    function top() {
        var list = _tabList(view)
        var edge = list.mapToItem(null, 0, 0).y
        function at(item) {
            return item && item.visible ? [Math.round((item.mapToItem(null, 0, 0).y - edge) * 10) / 10, item.height]
                                        : null
        }
        var card = _named(view, 'unusedAppCard')
        return JSON.stringify({ card: card ? card.cardState : 'no card in the tab', badge: view._channelsBadge,
                                height: list.height, title: at(_starting(list, 'You have ')),
                                backup: at(_named(view, 'channelBackupStateRow')), box: at(card),
                                still: at(_named(view, 'unusedAppCardStill')),
                                node: at(_starting(list, 'Lightning Node ID')) })
    }
    function _touch(kind, x, y) {
        var s = tc.touchEvent(app.contentItem)
        s[kind](0, app.contentItem, x, y)
        s.commit()
    }
    function press(name) {
        var b = _named(view, name)
        if (!b)
            return top()
        var p = b.mapToItem(null, b.width / 2, b.height / 2)
        _touch('press', p.x, p.y)
        tc.wait(30)
        _touch('release', p.x, p.y)
        tc.wait(300)
        return top()
    }
    // a finger moving by dy (up: the list goes down) and resting before it is lifted: no flick
    function drag(dy) {
        var y = dy < 0 ? 600 : 200
        _touch('press', 180, y)
        for (var i = 1; i <= 20; i++) {
            tc.wait(10)
            _touch('move', 180, y + dy * i / 20)
        }
        for (i = 0; i < 5; i++) {
            tc.wait(40)
            _touch('move', 180, y + dy)
        }
        _touch('release', 180, y + dy)
        tc.wait(300)
        return top()
    }
}
'''

M = ['q', ['measure']]


class _Scenes(wn._Scenes):

    def play(self, scene, steps, copy='real', driver=None, **args):
        return _play(self.tmp, self.notes, self.addCleanup, self, scene, steps, copy, driver, **args)


def _play(tmp, default_notes, cleanup, owner, scene, steps, copy='real', driver=None, **args):
    saved = wn._DRIVER
    wn._DRIVER = driver or _DRIVER
    try:
        return wn._play(tmp, default_notes, cleanup, owner, scene, steps, copy, **args)
    finally:
        wn._DRIVER = saved


class TestTheCard(_Scenes):
    """behaviour: the real card over the real state of QENetwork, the real manager and config"""

    def test_it_asks_with_the_stock_name(self):
        r = self.play(_CARD, [M, ['keys', None]], paused=True)
        self.assertEqual((r[0]['visible'], r[0]['state']), (True, 'ask'))
        self.assertEqual(r[0]['texts'], ASK_TEXTS)
        self.assertEqual([p['button'] for p in r[0]['parts'] if 'button' in p], ['Open settings', 'Hide'])
        self.assertEqual(r[0]['color'], '#f2f3fa')  # surfaceContainerLow, light
        # shown, never marked: nothing written
        self.assertEqual(r[1], {'platurum_unused_app_card_hidden': None, 'platurum_unused_app_card_seen': None})

    def test_samsung_and_android_15_name_their_switch(self):
        r = self.play(_CARD, [M], paused=True, kind='samsung')
        self.assertEqual(r[0]['texts'], [TITLE, BODY, LEAD, SAMSUNG, 'Open settings', 'Hide'])
        r = self.play(_CARD, [M], paused=True, kind='manage')
        self.assertEqual(r[0]['texts'], [TITLE, BODY, LEAD, MANAGE, 'Open settings', 'Hide'])

    def test_not_shown_when_android_cannot_pause_it(self):
        for name, kw in (('switch off', dict(paused=False)), ('no channel', dict(paused=True, channels=0))):
            with self.subTest(name):
                r = self.play(_CARD, [M], **kw)
                self.assertEqual((r[0]['visible'], r[0]['state'], r[0]['texts']), (False, '', []))

    def test_back_with_the_switch_still_on(self):
        r = self.play(_CARD, [['q', ['tapOpen']], ['opened', None], ['back', True], M], paused=True)
        self.assertEqual(r[1], 1)
        self.assertEqual(r[3]['state'], 'still')
        self.assertEqual(r[3]['texts'], [TITLE, BODY, LEAD, STOCK, STILL, 'Open settings', 'Hide'])
        self.assertEqual([p['button'] for p in r[3]['parts'] if 'button' in p], ['Open settings', 'Hide'])

    def test_the_card_stays_as_it_is_until_the_person_is_back(self):
        # brief item 5: the app coming to the front changes the card, not the press on «Open settings»
        r = self.play(_CARD, [['q', ['tapOpen']], ['settle', 0.2], M, ['back', True], M], paused=True)
        self.assertEqual((r[2]['state'], r[2]['texts']), ('ask', ASK_TEXTS))
        self.assertEqual(r[4]['state'], 'still')

    def test_a_screen_android_did_not_show_is_no_way_back(self):
        r = self.play(_CARD, [['q', ['tapOpen']], ['opened', None], ['back', True], M], paused=True, opens=False)
        self.assertEqual(r[1], 1)
        self.assertEqual((r[3]['state'], r[3]['texts']), ('ask', ASK_TEXTS))

    def test_back_with_the_switch_off_says_done_until_the_tab_is_left(self):
        r = self.play(_CARD, [['q', ['tapOpen']], ['back', False], M, ['q', ['leave']], ['back', False], M],
                      paused=True)
        self.assertEqual((r[2]['visible'], r[2]['state'], r[2]['texts']), (True, 'done', [DONE]))
        self.assertEqual([p for p in r[2]['parts'] if 'button' in p], [])
        self.assertEqual(r[2]['color'], '#a3f5ac')  # successContainer, light
        self.assertEqual((r[3]['visible'], r[3]['state']), (False, ''))
        self.assertEqual((r[5]['visible'], r[5]['state']), (False, ''))

    def test_done_is_green_in_the_dark_too(self):
        r = self.play(_CARD, [['q', ['tapOpen']], ['back', False], M], paused=True, keys={'qml_m3_theme': 'dark'})
        self.assertEqual((r[2]['state'], r[2]['color']), ('done', '#01531e'))  # successContainer, dark

    def test_hide_is_for_good(self):
        r = self.play(_CARD, [['q', ['tapHide']], M, ['keys', None]], paused=True)
        self.assertEqual((r[1]['visible'], r[1]['state']), (False, ''))
        self.assertEqual(r[2]['platurum_unused_app_card_hidden'], True)
        # the next start reads the config file it wrote
        again = self.play(_CARD, [M], paused=True, keys={'platurum_unused_app_card_hidden': True})
        self.assertEqual((again[0]['visible'], again[0]['state']), (False, ''))

    def test_who_saw_the_window_of_1_1_0_gets_the_card(self):
        r = self.play(_CARD, [M], paused=True, keys={'platurum_unused_app_asked': True})
        self.assertEqual((r[0]['visible'], r[0]['state'], r[0]['texts']), (True, 'ask', ASK_TEXTS))


class TestTheDot(_Scenes):
    """behaviour: the real WalletMainView over the real state of QENetwork"""

    def walk(self, steps, **kw):
        return self.play(_WALLET, [['q', ['open']]] + steps, copy='wallet', **kw)[1:]

    def test_the_dot_until_the_tab_is_opened(self):
        r = self.walk([['q', ['dot']], ['keys', None], ['q', ['tab', 1]], ['keys', None], ['q', ['tab', 0]],
                       ['q', ['tab', 2]]], paused=True)
        self.assertEqual((r[0]['badge'], r[0]['drawn'], r[0]['card']), (True, 1, 'ask'))
        self.assertEqual(r[1]['platurum_unused_app_card_seen'], None)
        self.assertEqual((r[2]['badge'], r[2]['card']), (False, 'ask'))
        self.assertEqual(r[3]['platurum_unused_app_card_seen'], True)
        self.assertEqual((r[4]['badge'], r[4]['drawn'], r[4]['card']), (False, 0, 'ask'))
        self.assertEqual(r[5]['badge'], False)

    def test_seen_before_means_no_dot(self):
        r = self.walk([['q', ['dot']]], paused=True, keys={'platurum_unused_app_card_seen': True})
        self.assertEqual((r[0]['badge'], r[0]['drawn'], r[0]['card']), (False, 0, 'ask'))

    def test_no_dot_without_a_card(self):
        for name, kw in (('switch off', dict(paused=False)),
                         ('hidden', dict(paused=True, keys={'platurum_unused_app_card_hidden': True}))):
            with self.subTest(name):
                r = self.walk([['q', ['dot']]], **kw)
                self.assertEqual((r[0]['badge'], r[0]['drawn'], r[0]['card']), (False, 0, ''))

    def test_a_card_appearing_on_the_open_tab_never_lights_it(self):
        r = self.walk([['q', ['tab', 1]], ['back', True], ['q', ['dot']], ['keys', None]], paused=False)
        self.assertEqual((r[0]['badge'], r[0]['card']), (False, ''))
        self.assertEqual((r[2]['badge'], r[2]['drawn'], r[2]['card']), (False, 0, 'ask'))
        self.assertEqual(r[3]['platurum_unused_app_card_seen'], True)

    def test_leaving_the_tab_ends_done(self):
        r = self.walk([['q', ['tab', 1]], ['q', ['dot']]], paused=True)
        self.assertEqual(r[1]['card'], 'ask')
        r = self.play(_WALLET, [['q', ['open']], ['q', ['tab', 1]], ['q', ['openFromCard']], ['back', False],
                                ['q', ['dot']], ['q', ['tab', 0]], ['q', ['tab', 1]]], copy='wallet', paused=True)
        self.assertEqual(r[4]['card'], 'done')
        self.assertEqual(r[5]['card'], '')
        self.assertEqual(r[6]['card'], '')


T = ['q', ['top']]
REST = ['settle', 0.4]


class TestTheTopOfTheTab(_Scenes):
    """behaviour: the real ChannelsTab in the real WalletMainView over the real state of QENetwork. At rest at its
    beginning the tab starts with its title 16 dp (m3.space16, the column's margin) below the edge; the parts of the
    column are 16 dp apart (its spacing)"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        shutil.copy(os.path.join(M3, 'ChannelsTab.qml'),
                    os.path.join(cls.tmp, 'wallet', 'electrum', 'gui', 'qml', 'components_m3', 'ChannelsTab.qml'))

    def walk(self, steps, **kw):
        """the answers of the steps that have one, after the wallet's page was opened on its first tab"""
        r = self.play(_TAB, [['q', ['open']], REST] + steps, copy='wallet', driver=_TAB_DRIVER, **kw)
        return [x for x in r[1:] if x is not None]

    def assert_at_the_top(self, r, card, *, backup=True):
        """the beginning of the tab in view: the title, the backup's row, then the card, whole above the list's end"""
        self.assertEqual(r['card'], card, r)
        self.assertIsNotNone(r['title'], r)
        self.assertEqual(r['title'][0], 16, r)
        end = sum(r['title'])
        if backup:
            self.assertIsNotNone(r['backup'], r)
            self.assertEqual(r['backup'][0], end + 16, r)
            end = sum(r['backup'])
        else:
            self.assertIsNone(r['backup'], r)
        if card:
            self.assertIsNotNone(r['box'], r)
            self.assertEqual(r['box'][0], end + 16, r)
            end = sum(r['box'])
        else:
            self.assertIsNone(r['box'], r)
        self.assertLess(end, r['height'], r)

    def test_the_card_there_since_the_start_and_the_way_back(self):
        _tab, ask, pressed, still, _pressed, done = self.walk([
            ['q', ['tab', 1]], REST, T, ['q', ['press', 'unusedAppCardOpen']], ['back', True], REST, T,
            ['q', ['press', 'unusedAppCardOpen']], ['back', False], REST, T], paused=True)
        self.assert_at_the_top(ask, 'ask')
        self.assert_at_the_top(pressed, 'ask')  # the press itself changes nothing
        self.assertEqual((pressed['box'], pressed['still']), (ask['box'], None))
        self.assert_at_the_top(still, 'still')
        self.assertIsNotNone(still['still'], still)
        self.assertGreater(still['box'][1], ask['box'][1])  # its line «The switch is still on»
        self.assert_at_the_top(done, 'done')

    def test_the_card_appears_while_another_tab_is_open(self):
        for visited in (False, True):
            with self.subTest(visited=visited):
                before = [['q', ['tab', 1]], REST, ['q', ['tab', 0]]] if visited else []
                r = self.walk(before + [['back', True], REST, ['q', ['dot']], ['q', ['tab', 1]], REST, T], paused=False)
                self.assertEqual((r[-3]['badge'], r[-3]['tab'], r[-3]['card']), (True, 0, 'ask'))
                self.assert_at_the_top(r[-1], 'ask')
                self.assertIs(r[-1]['badge'], False)

    def test_the_card_appears_on_the_open_tab_and_is_hidden(self):
        for backup in (True, False):
            with self.subTest(backup=backup):
                _tab, before, here, _pressed, hidden = self.walk([
                    ['q', ['tab', 1]], REST, T, ['back', True], REST, T, ['q', ['press', 'unusedAppCardHide']], REST, T],
                    paused=False, backup=backup)
                self.assert_at_the_top(before, '', backup=backup)
                self.assert_at_the_top(here, 'ask', backup=backup)
                self.assert_at_the_top(hidden, '', backup=backup)

    def test_a_wallet_without_a_channel(self):
        # the channels are counted over all wallets: the card asks in a wallet that has none too
        _tab, before, here = self.walk([['q', ['tab', 1]], REST, T, ['back', True], REST, T], paused=False, nchan=0)
        self.assert_at_the_top(before, '')
        self.assert_at_the_top(here, 'ask')

    def test_a_list_the_person_scrolled_stays_where_it_is(self):
        _tab, _drag, away, here, gone, _drag, back, again = self.walk([
            ['q', ['tab', 1]], REST, ['q', ['drag', -150]], REST, T, ['back', True], REST, T, ['back', False], REST, T,
            ['q', ['drag', 300]], REST, T, ['back', True], REST, T], paused=False)
        self.assertLess(away['title'][0], 0, away)  # the drag moved the list
        self.assertGreater(away['node'][0], 0, away)
        self.assertEqual((here['card'], here['node']), ('ask', away['node']))
        self.assertEqual((gone['card'], gone['node']), ('', away['node']))
        # back at the beginning by hand: it stays there again
        self.assert_at_the_top(back, '')
        self.assert_at_the_top(again, 'ask')

    def test_opened_by_its_dot_the_tab_shows_its_beginning(self):
        # brief item 4: the dot goes out for good, so the card it stood for has to be seen - also when the person had
        # scrolled the tab away and left it
        _tab, _drag, away, _tab, dot, _tab, here, _tab, _tab, stays = self.walk([
            ['q', ['tab', 1]], REST, ['q', ['drag', -300]], REST, T, ['q', ['tab', 0]], ['back', True], REST,
            ['q', ['dot']], ['q', ['tab', 1]], REST, T, ['q', ['tab', 0]], ['q', ['tab', 1]], REST, T], paused=False)
        self.assertLess(away['title'][0], 0, away)
        self.assertEqual((dot['badge'], dot['card']), (True, 'ask'))
        self.assert_at_the_top(here, 'ask')
        self.assertEqual(stays['box'], here['box'])

    def test_the_list_brought_back_by_the_card_that_went_stays_at_the_top(self):
        # the person scrolled less than the card's height: the card going away brings the list back to its beginning with
        # no movement of theirs; it stays there when the header grows again
        _tab, _drag, away, gone, again = self.walk([
            ['q', ['tab', 1]], REST, ['q', ['drag', -60]], REST, T, ['back', False], REST, T, ['back', True], REST, T],
            paused=True)
        self.assertLess(away['title'][0], 16, away)
        self.assert_at_the_top(gone, '')
        self.assert_at_the_top(again, 'ask')

    def test_a_card_above_a_scrolled_list_keeps_its_dot_until_it_is_seen(self):
        # seen at the next opening of the tab, which shows its beginning, or when the person scrolls back to the top
        for way in ('opened again', 'scrolled back'):
            with self.subTest(way=way):
                back = [['q', ['tab', 0]], ['q', ['tab', 1]]] if way == 'opened again' else [['q', ['drag', 600]]]
                r = self.walk([['q', ['tab', 1]], REST, ['q', ['drag', -300]], ['back', True], REST, T, ['keys', None]]
                              + back + [REST, T, ['keys', None]], paused=False)
                above, kept, here, seen = r[2], r[3], r[-2], r[-1]
                self.assertEqual(above['card'], 'ask')
                self.assertLess(sum(above['box']), 0, above)  # wholly above the edge
                self.assertEqual((above['badge'], kept['platurum_unused_app_card_seen']), (True, None))
                self.assert_at_the_top(here, 'ask')
                self.assertEqual((here['badge'], seen['platurum_unused_app_card_seen']), (False, True))

    def test_opened_by_the_dot_of_the_backup_too(self):
        _tab, _drag, away, _tab, _tab, here = self.walk([
            ['q', ['tab', 1]], REST, ['q', ['drag', -300]], REST, T, ['q', ['tab', 0]], ['q', ['tab', 1]], REST, T],
            paused=False, backup_dot=True)
        self.assertLess(away['title'][0], 0, away)
        self.assert_at_the_top(here, '')

    def test_opened_without_a_dot_it_is_where_it_was_left(self):
        _tab, _drag, away, _tab, _tab, here = self.walk([
            ['q', ['tab', 1]], REST, ['q', ['drag', -300]], REST, T, ['q', ['tab', 0]], ['q', ['tab', 1]], REST, T],
            paused=True)
        self.assertLess(away['title'][0], 0, away)
        self.assertEqual(here['title'], away['title'])


WIDTHS = ((360, 1.0, 100), (320, 2.0, 150), (360, 2.0, 150))


class TestNothingCut(_Scenes):
    """behaviour: the real card at a phone's widths and text sizes, light and dark, three languages"""

    def check_whole(self, m, where):
        self.assertTrue(m['visible'], where)
        self.assertTrue(m['inWindow'], (where, m['card'], m['window']))
        for p in m['parts']:
            with self.subTest(where=where, part=p.get('text', p.get('button'))):
                self.assertTrue(p['inside'], (p, m['card']))
                if 'text' in p:
                    self.assertFalse(p['truncated'], p)
                    self.assertFalse(p['wider'], p)

    def test_english_and_russian(self):
        for width, system, scale in WIDTHS:
            for theme in ('light', 'dark'):
                for lang, texts in (('en_UK', ASK_TEXTS), ('ru_RU', RU_ASK)):
                    where = (width, system, theme, lang)
                    steps = [['translate', lang]] if lang != 'en_UK' else []
                    r = self.play(_CARD, steps + [M], paused=True, system=system, width=width,
                                  keys=dict(qml_m3_text_scale=scale, qml_m3_theme=theme))
                    m = r[-1]
                    self.assertEqual(m['texts'], texts, where)
                    self.check_whole(m, where)
                    if lang == 'ru_RU':
                        self.assertEqual([p['button'] for p in m['parts'] if 'button' in p], RU_ASK[4:], where)

    def test_still_and_done_at_three(self):
        for theme in ('light', 'dark'):
            r = self.play(_CARD, [['q', ['tapOpen']], ['back', True], M], paused=True, system=2.0, width=320,
                          keys=dict(qml_m3_text_scale=150, qml_m3_theme=theme))
            self.assertEqual(r[2]['texts'][4:], [STILL, 'Open settings', 'Hide'])
            self.check_whole(r[2], ('still', theme))
            r = self.play(_CARD, [['q', ['tapOpen']], ['back', False], M], paused=True, system=2.0, width=320,
                          keys=dict(qml_m3_text_scale=150, qml_m3_theme=theme))
            self.assertEqual(r[2]['texts'], [DONE])
            self.check_whole(r[2], ('done', theme))

    def test_arabic_is_mirrored(self):
        """linter part: the window's two LayoutMirroring lines are cut out of main.qml as text (_mirroring_lines)"""
        for width, system, scale in WIDTHS:
            r = self.play(_CARD_MIRRORED, [['translate', 'ar_SA'], M], paused=True, system=system, width=width,
                          keys=dict(language='ar_SA', qml_m3_text_scale=scale))
            m = r[-1]
            where = (width, system, 'ar')
            self.assertTrue(m['mirrored'], where)
            self.check_whole(m, where)
            # the title's icon on the right of the title, as an Arabic line starts on the right
            self.assertGreater(m['iconBox'][0], m['titleBox'][0] + m['titleBox'][2] - 0.5, (where, m))
            self.assertNotEqual(m['texts'][0], TITLE, where)  # translated, not the English fallback


# ------------------------------------------------------------------------- BR-729: the dots inside the Channels tab
# the tab's wallet with the real QEChannelBackup: `places` (id: file name) all written; a second wallet beside it
_REAL_BACKUPS = r"""
import copy, tempfile, threading, types
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qesaf

CID, H = b'\x01' * 32, b'\x11' * 32


class DB:
    def __init__(self): self.d = {}; self.lock = threading.RLock()
    def get(self, k, default=None): return copy.deepcopy(self.d.get(k, default))
    def put(self, k, v): self.d[k] = copy.deepcopy(v)


class LW:
    channels = {}
    node_keypair = types.SimpleNamespace(pubkey=b'\x02' * 33)
    def channel_backups_are_private(self): return True
    def wallet_channel_backup_records(self): return []


class CoreWallet:
    def __init__(self): self.db = DB(); self.lnworker = LW(); self.storage = None
    def save_db(self): pass


def Backup(places=None):
    folder = tempfile.mkdtemp(prefix='channels-dot-')
    made = []
    for pid, name in (places or args.get('places', {'f1': 'mine.txt', 'f2': 'cloud.txt'})).items():
        made.append(dict(cbm.PLACE_DEFAULTS, id=pid, name=name, provider='Files', uri=qesaf.PlainDocuments.uri_for(
                         os.path.join(folder, name)), local=pid == 'phone', synced=False if pid == 'phone' else None,
                         written_hash=H.hex(), written_seq=1, written_ts=1764700860, written_ids=[CID.hex()]))
    core = CoreWallet()
    core.db.put(cbm.STORE_KEY, dict(cbm.default_store(), places=made))
    b = cbm.QEChannelBackup(core, documents=qesaf.PlainDocuments(folder), daemon_lookup=lambda: None, start=False)
    b._package = cbm.Package(H, frozenset([CID]), frozenset(), frozenset([CID]), 1, static_hash=H, states={})
    b._verified = {p['id'] for p in made}
    return b


def end_of_round(b, errors, ran, incoming=()):
    # what the writers and the coordinator do: the places' errors into the store, then the end of the round
    before = {p['id']: p['error'] for p in b._store()['places']}
    def fn(st):
        for p in st['places']:
            if p['id'] in errors:
                p['error'] = errors[p['id']]
    b._update(fn)
    results = {p['id']: cbm.PlaceResult(not p['error'], p['error']) for p in b._store()['places']}
    b._round_finished(b._package, frozenset(incoming), results, frozenset(ran), before)
    settle(0.2)


"""

_BACKUP_STEPS = r"""
    elif op == 'fail':
        end_of_round(daemon._w._backup, {arg: 'no_access'}, [arg])
        out.append(None)
    elif op == 'write':
        end_of_round(daemon._w._backup, {arg: None}, [arg])
        out.append(None)
    elif op == 'incoming':
        end_of_round(daemon._w._backup, {}, [], incoming=[CID])
        out.append(None)
    elif op == 'closeSheets':  # the sheets of the places («Where the backup is kept»)
        from PyQt6.QtCore import QMetaObject
        sheets = [x for x in w.findChildren(QObject, 'backupPlaceSheet') if x.property('visible')]
        assert sheets
        for x in sheets:
            QMetaObject.invokeMethod(x, 'closeNow')
        settle(0.4)
        out.append(None)
    elif op == 'wallet':  # another wallet opened, or the first one again
        daemon.open(arg)
        settle(0.2)
        out.append(None)
    else:
        raise SystemExit('unknown step ' + op)"""


def _dots_driver():
    d = _TAB_DRIVER
    a, b = d.index('class Backup(QObject):'), d.index('class Wallet(QObject):')
    d = d[:a] + _REAL_BACKUPS + d[b:]
    a, b = d.index('class Daemon(QObject):'), d.index("sc = SimpleConfig({'electrum_path': args['data']})")
    d = d[:a] + """class Daemon(QObject):
    walletLoaded = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.wallets = [Wallet(), Wallet()]
        self._w = self.wallets[0]

    def open(self, n):
        self._w = self.wallets[n]
        self.walletLoaded.emit()

    @pyqtProperty(QObject, notify=walletLoaded)
    def currentWallet(self):
        return self._w


""" + d[b:]
    old = "    else:\n        raise SystemExit('unknown step ' + op)"
    assert d.count(old) == 1
    return d.replace(old, _BACKUP_STEPS)


_DOTS_DRIVER = _dots_driver()

assert _TAB.endswith('}\n') and _TAB.count('    property var routes: ({})\n') == 1
_DOTS = _TAB.replace('    property var routes: ({})\n', """    property var routes: ({ channelBackup: Qt.resolvedUrl('ChannelBackupPage.qml') })
    function pushPageOnRoot(url) { stackView.push(url, {}, StackView.Immediate) }
""")[:-2] + r"""
    // the dots after a text that are drawn now: whose title carries one (the bottom bar's are in `badge`)
    function dots() {
        var inside = _all(stackView, 'm3Badge', []).filter(function(d) { return d.visible && d.parent.text !== undefined })
        return JSON.stringify({ badge: view._channelsBadge, inside: inside.map(function(d) { return '' + d.parent.text }),
                                page: stackView.currentItem.objectName })
    }
    function leavePage() { stackView.pop(StackView.Immediate); return dots() }
    function place(name) {  // the row of a place on the page
        return _all(stackView, 'channelBackupPagePlace', []).filter(function(r) { return r.headline.indexOf(name) >= 0 })[0]
    }
    function _tapAt(item, fx) {
        var p = item.mapToItem(null, item.width * fx, item.height / 2)
        _touch('press', p.x, p.y)
        tc.wait(30)
        _touch('release', p.x, p.y)
        tc.wait(400)
        return dots()
    }
    function tapPlace(name) { return _tapAt(place(name), 0.3) }
    function tapBox(name) { return _tapAt(place(name).trailingItem, 0.5) }
    function tapSynced(fx) {
        var r = _all(stackView, 'channelBackupPageSynced', []).filter(function(x) { return x.visible })[0]
        return fx < 0 ? _tapAt(r.trailingItem, 0.5) : _tapAt(r, fx)
    }
    function tapRow() { return _tapAt(_named(view, 'channelBackupStateTitle'), 0.3) }
    function tapButton(name) { return _tapAt(_named(view, name), 0.5) }
    function dragged(dy) { drag(dy); return dots() }
}
"""

D = ['q', ['dots']]
COPY4 = 'One of the places is not reachable'
COPY3 = 'No access to the backup place'


class TestTheDotInside(_Scenes):
    """behaviour: the real tab and the real page over the real QEChannelBackup and the real state of QENetwork; real touches"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        shutil.copy(os.path.join(M3, 'ChannelsTab.qml'),
                    os.path.join(cls.tmp, 'wallet', 'electrum', 'gui', 'qml', 'components_m3', 'ChannelsTab.qml'))

    def walk(self, steps, **kw):
        kw.setdefault('paused', False)
        r = self.play(_DOTS, [['q', ['open']], REST] + steps, copy='wallet', driver=_DOTS_DRIVER, **kw)
        self.assertEqual([], [x for x in self.said if 'Binding loop' in x])  # (what QML logged in the scene)
        return [(x['badge'], x['inside']) for x in r[1:] if x is not None and 'inside' in x]

    def test_the_copys_row_then_the_place(self):  # acceptance 1, 3, 5
        got = self.walk([
            ['fail', 'f2'], D, ['q', ['tab', 1]], REST, D,                              # the tab opened
            ['q', ['dragged', -60]], ['q', ['dragged', 300]], ['q', ['tab', 0]], D, ['q', ['tab', 1]], REST, D,
            ['q', ['tapRow']], ['q', ['leavePage']], ['q', ['tapRow']],                 # the page, back, the page again
            ['q', ['tapPlace', 'mine.txt']], ['closeSheets', None], ['q', ['tapPlace', 'cloud.txt']]])
        row, name = [COPY4], ['“cloud.txt”']
        self.assertEqual([(True, []), (False, row), (False, row), (False, row), (False, []), (False, row),
                          (False, name), (False, []), (False, name), (False, name), (False, [])], got)

    def test_the_box_of_the_place_is_its_row_too(self):
        got = self.walk([['fail', 'f2'], ['q', ['tab', 1]], REST, ['q', ['tapRow']], ['q', ['tapBox', 'cloud.txt']],
                         ['q', ['tapBox', 'cloud.txt']]])  # unticked, then ticked again: the same place, no new dot
        self.assertEqual([(False, ['“cloud.txt”']), (False, []), (False, [])], got)

    def test_the_syncthing_row_and_its_switch_belong_to_the_place(self):
        for fx in (0.3, -1):  # the row (it opens the place's sheet), its switch
            with self.subTest(fx=fx):
                got = self.walk([['fail', 'phone'], ['q', ['tab', 1]], REST, ['q', ['tapRow']], ['q', ['tapSynced', fx]]],
                                places={'f1': 'cloud.txt', 'phone': 'mine.txt'})
                self.assertEqual([(False, ['“mine.txt”']), (False, [])], got)

    def test_a_button_of_the_row(self):  # state 3: «Retry» opens nothing
        got = self.walk([['fail', 'f2'], ['q', ['tab', 1]], REST, D, ['q', ['tapButton', 'channelBackupStateButton']]],
                        places={'f2': 'cloud.txt'})
        self.assertEqual([(False, [COPY3]), (False, [])], got)

    def test_the_card_and_both(self):  # acceptance 2, 3
        card = self.walk([D, ['q', ['tab', 1]], REST, D, ['q', ['tab', 0]], ['q', ['tab', 1]], REST, D,
                          ['q', ['tapButton', 'unusedAppCardOpen']], ['back', True], D], paused=True)
        self.assertEqual([(True, []), (False, [TITLE]), (False, [TITLE]), (False, []), (False, [])], card)
        both = self.walk([['fail', 'f2'], ['q', ['tab', 1]], REST, D, ['q', ['tapButton', 'unusedAppCardHide']],
                          ['q', ['tapRow']], ['q', ['leavePage']]], paused=True)
        self.assertEqual([(False, [COPY4, TITLE]), (False, [COPY4]), (False, ['“cloud.txt”']), (False, [])], both)

    def test_a_card_seen_in_an_earlier_run_has_none(self):  # decision 1
        got = self.walk([['q', ['tab', 1]], REST, D], paused=True, keys={'platurum_unused_app_card_seen': True})
        self.assertEqual([(False, [])], got)

    def test_the_card_pressed_above_which_the_tab_kept_its_dot(self):
        """the card partly above the edge of a list scrolled away: the tab's own dot stays, as before; the pressed card has none"""
        got = self.walk([['q', ['tab', 1]], REST, ['q', ['dragged', -40]], ['back', True], REST, D,
                         ['q', ['tapButton', 'unusedAppCardOpen']]])
        self.assertEqual([(False, []), (True, [TITLE]), (True, [])], got)

    def test_a_pressed_card_stays_without_it_when_the_tab_is_opened_again(self):
        """pressed before the tab counted it as seen: the next opening, at the tab's beginning, puts out the button's dot only"""
        got = self.walk([['q', ['tab', 1]], REST, ['q', ['dragged', -40]], ['back', True], REST, D,
                         ['q', ['tapButton', 'unusedAppCardOpen']], ['back', True], ['q', ['tab', 0]], D, ['q', ['tab', 1]],
                         REST, D])
        self.assertEqual([(False, []), (True, [TITLE]), (True, []), (True, []), (False, [])], got)

    def test_the_cause_gone_on_the_open_tab_and_on_the_page(self):  # acceptance 4
        got = self.walk([['fail', 'f2'], ['q', ['tab', 1]], REST, D, ['write', 'f2'], D, ['back', False], D,
                         ['back', True], REST, D, ['fail', 'f2'], ['q', ['tapRow']], ['write', 'f2'], D], paused=True)
        self.assertEqual([(False, [COPY4, TITLE]), (False, [TITLE]), (False, []), (False, []),
                          (True, ['“cloud.txt”']), (False, [])], got)

    def test_an_incoming_channel_no_place_failed(self):  # acceptance 6: state 6, the file only on this phone
        got = self.walk([['incoming', None], D, ['q', ['tab', 1]], REST, D, ['q', ['tapRow']]], places={'phone': 'mine.txt'})
        self.assertEqual([(True, []), (False, ['Backup only on this phone']), (False, [])], got)

    def test_it_arises_on_the_open_tab(self):  # acceptance 7; the button's own is lit there, as before
        got = self.walk([['q', ['tab', 1]], REST, D, ['fail', 'f2'], D])
        self.assertEqual([(False, []), (True, [COPY4])], got)

    def test_another_wallet_has_its_own(self):  # acceptance 8
        got = self.walk([['fail', 'f2'], ['q', ['tab', 1]], REST, D, ['wallet', 1], D, ['q', ['tab', 1]], REST, D,
                         ['wallet', 0], ['q', ['tab', 1]], REST, D])
        self.assertEqual([(False, [COPY4]), (False, []), (False, []), (False, [COPY4])], got)


class TestTheCardsDotInTheRealNetwork(gossip._QEConfigMixin, unittest.TestCase):
    """behaviour: a QML binding to the real QENetwork (the scenes above have a stand-in of it with the signals of their own) over
    the real ChannelWatchManager and config; the job service and the count of watched channels are stand-ins"""

    def test_a_binding_follows_the_card(self):
        patcher = mock.patch('electrum.channel_watch.count_watched_channels', lambda config: 1)
        patcher.start()
        self.addCleanup(patcher.stop)
        job = mock.Mock()
        job.isPausedIfUnused.return_value = False
        job.openUnusedAppSettings.return_value = True
        net = QENetwork(gossip.FakeNetwork())
        self.addCleanup(delete_qobject, net)
        self.addCleanup(net.unregister_callbacks)
        net._channel_watch = ChannelWatchManager(self.config, job_service=job, context='context')
        engine = QQmlEngine()
        self.addCleanup(delete_qobject, engine)
        engine.rootContext().setContextProperty('Network', net)
        component = QQmlComponent(engine)
        self.addCleanup(delete_qobject, component)
        component.setData(b'import QtQml\nQtObject { property bool dot: Network.unusedAppCardTitleDot }', QUrl())
        item = component.create()
        self.assertIsNotNone(item, component.errorString())
        self.addCleanup(delete_qobject, item)
        got = [item.property('dot')]
        job.isPausedIfUnused.return_value = True    # the card appears in the running app
        for step in (net.refreshUnusedAppRestricted, net.markUnusedAppCardSeen, net.unusedAppCardPressed):
            step()
            got.append(item.property('dot'))
        net.openUnusedAppSettingsFromCard()
        net.refreshUnusedAppRestricted()            # come back, the switch still on
        self.assertEqual('still', net.unusedAppCard)
        got.append(item.property('dot'))
        self.assertEqual([False, True, True, False, False], got)


# a row of a place and M3ListItem's own dot over the same headline and the same trailing box, at a width set from here
_PLACES = wn._WINDOW_HEAD.replace('import "controls"', 'import QtTest\n\nimport "controls"') + r"""
    @MIRRORING@
    TestCase { id: tc; when: false; name: 'places' }
    TextMetrics { id: tm }
    property real w: 360
    property bool on: false
    property string name: SCENE_NAME
    M3CheckOpenRow { id: row; width: app.w; headline: app.name; supporting: 'x'; iconName: 'save'; trouble: true; checked: true; dot: app.on }
    M3ListItem {
        id: ref; y: 400; width: app.w; headline: app.name; supporting: 'x'; headlineMaxLines: 100; badge: app.on
        leadingIconName: 'save'; trailing: boxed
    }
    // as wide again as the dot and its gap: M3ListItem takes them from its headline, whose lines are then the row's
    M3ListItem {
        id: wide; y: 600; width: app.w + 4 + badgeItem.width; headline: app.name; supporting: 'x'; headlineMaxLines: 100
        badge: true; leadingIconName: 'save'; trailing: boxed
    }
    Component { id: boxed; CheckBox { implicitWidth: Math.max(48, implicitContentWidth + leftPadding + rightPadding, implicitIndicatorWidth); implicitHeight: 48 } }
    function _of(r) {
        var dot = _all(r, 'm3Badge', []).filter(function(d) { return d.visible })[0]
        var head = r.badgeItem.parent
        var a = r.mapToItem(null, 0, 0), t = r.trailingItem.mapToItem(null, 0, 0)
        return { width: r.width, height: r.implicitHeight, lines: head.lineCount, cut: head.truncated, trailing: [t.x - a.x, r.trailingItem.width],
                 dot: dot ? [dot.mapToItem(null, 0, 0).x - a.x, dot.mapToItem(null, 0, 0).y - a.y, dot.width] : null }
    }
    function sweep(from, to, step) {
        var out = []
        for (var x = from; x <= to; x += step) {
            app.w = x
            app.on = false
            tc.wait(15)
            var off = [_of(row), _of(ref)]
            app.on = true
            tc.wait(15)
            out.push({ w: x, row: [off[0], _of(row)], ref: [off[1], _of(ref)], wide: _of(wide) })
        }
        return JSON.stringify(out)
    }
}
"""

# a title of a card: an M3Text of the role titleSmall with the dot
_CARD_TITLE = wn._WINDOW_HEAD + r"""
    M3Text { id: title; x: 16; y: 40; width: 300; role: 'titleSmall'; wrapMode: Text.Wrap; text: 'VERSION'
             M3Badge { id: dot; inRow: true; afterText: true } }
    TextMetrics { id: tm; font: title.font; text: title.text }
    function measure() { return JSON.stringify({ head: _box(title), box: _box(title), dot: _box(dot), advance: tm.advanceWidth }) }
    function hideDot() { dot.visible = false; return measure() }
}
"""


class TestTheDotsPlace(_Scenes):
    """acceptance 9: the dot stands where M3ListItem puts its own, nothing is cut, no height changes when it comes"""

    NAMES = {'file': '“platurum-channels-1a2b3c4d5e6f backup of my phone.txt”', 'arabic': 'النسخة الاحتياطية للقنوات على هاتفي القديم'}

    def sweep(self, name, scale=100, mirrored=False):
        scene = _PLACES.replace('SCENE_NAME', json.dumps(name)).replace('@MIRRORING@', _mirroring_lines() if mirrored else '')
        keys = dict(qml_m3_text_scale=scale, **({'language': 'ar_SA'} if mirrored else {}))
        r = self.play(scene, [['q', ['sweep', 220, 412, 6]]], keys=keys)[0]
        self.assertEqual([], [x for x in self.said if 'Binding loop' in x])
        return r

    def test_the_row_of_a_place(self):
        """linter part: in the mirrored runs the window's two LayoutMirroring lines are main.qml's, cut out as text"""
        for label, scale, mirrored in (('file', 100, False), ('file', 150, False), ('file', 100, True), ('arabic', 100, True),
                                       ('arabic', 150, True)):
            with self.subTest(label=label, scale=scale, mirrored=mirrored):
                rows = self.sweep(self.NAMES[label], scale, mirrored)
                size = 6 if scale == 100 else 8
                grown = 0
                for r in rows:
                    off, on = r['row']
                    wide = r['wide']
                    self.assertIsNone(off['dot'], r)
                    self.assertEqual((off['height'], off['lines'], False, size), (on['height'], on['lines'], on['cut'], on['dot'][2]), r)
                    # clear of the box beside it, inside the row
                    x, (box, width) = on['dot'][0], on['trailing']
                    if mirrored:
                        self.assertGreaterEqual(x, box + width, r)
                    else:
                        self.assertLessEqual(x + size, box, r)
                    # where M3ListItem puts its own over the same lines (in the mirrored app measured from the row's start, the right)
                    self.assertEqual(wide['lines'], on['lines'], r)
                    shift = wide['width'] - on['width'] if mirrored else 0
                    self.assertAlmostEqual(wide['dot'][0] - shift, x, delta=0.5, msg=r)
                    self.assertAlmostEqual(wide['dot'][1], on['dot'][1], delta=0.5, msg=r)
                    grown += r['ref'][1]['height'] != r['ref'][0]['height']
                # the control: the widths see a headline that its dot makes a line longer (M3ListItem narrows it)
                self.assertGreater(grown, 0)

    def test_the_title_of_a_card_at_the_top_of_its_capitals(self):
        for scale, size in ((100, 6), (150, 8)):
            with self.subTest(scale=scale):
                r = self.play(_CARD_TITLE, [M, ['q', ['hideDot']], ['settle', 0.3], ['grab', 0]], keys={'qml_m3_text_scale': scale})
                m, ink = r[0], r[3]
                self.assertEqual(m['dot'][2], size)
                self.assertAlmostEqual(m['dot'][0], m['head'][0] + m['advance'] + 4, delta=1)
                self.assertAlmostEqual(m['dot'][1] - m['head'][1], ink, delta=1)

    def test_the_card_narrow_large_and_mirrored(self):
        """linter part as above. The last line of the title by a word wrap of its own over TextMetrics"""
        measure = r"""
    TextMetrics { id: tm }
    function dotted() {
        var t = _named(card, 'unusedAppCardTitle')
        var d = _all(card, 'm3Badge', []).filter(function(x) { return x.visible })[0]
        tm.font = t.font
        var line = '', lines = 1
        ;('' + t.text).split(' ').forEach(function(word) {
            tm.text = line === '' ? word : line + ' ' + word
            if (tm.advanceWidth > t.width && line !== '') { lines++; line = word } else { line = tm.text }
        })
        tm.text = line
        return JSON.stringify({ title: _box(t), card: _box(card), dot: d ? _box(d) : null, last: tm.advanceWidth, lines: lines,
                                drawn: t.lineCount, cut: t.truncated })
    }
}
"""
        for width, system, scale in WIDTHS:
            for lang in ('en_UK', 'ru_RU', 'ar_SA'):
                with self.subTest(width=width, scale=scale, lang=lang):
                    ar = lang == 'ar_SA'
                    scene = _CARD_MIRRORED if ar else _CARD
                    steps = [['translate', lang]] if lang != 'en_UK' else []
                    keys = dict(qml_m3_text_scale=scale, **({'language': lang} if ar else {}))
                    r = self.play(scene[:-2] + measure, steps + [['q', ['dotted']], ['q', ['tapOpen']], ['q', ['dotted']]],
                                  paused=True, system=system, width=width, keys=keys)
                    lit, out = r[-3], r[-1]
                    title, card, dot = lit['title'], lit['card'], lit['dot']
                    self.assertEqual((lit['lines'], False), (lit['drawn'], lit['cut']))
                    self.assertGreaterEqual(dot[0], card[0])
                    self.assertLessEqual(dot[0] + dot[2], card[0] + card[2])
                    end = title[0] + title[2] - lit['last'] - 4 - dot[2] if ar else title[0] + lit['last'] + 4
                    self.assertAlmostEqual(dot[0], end, delta=1.5)
                    line = title[3] / lit['drawn']
                    self.assertGreaterEqual(dot[1], title[1] + line * (lit['drawn'] - 1))   # on the last line
                    self.assertLess(dot[1], title[1] + line * (lit['drawn'] - 0.5))
                    self.assertEqual((None, title, card), (out['dot'], out['title'], out['card']))


# ------------------------------------------------------------------------------------- BR-391's Settings row, kept
_ROW_SCENE_FUNCTIONS = r'''
    function unusedRow() {
        var row = _named(tab, 'unusedAppRow')
        if (!row)
            return JSON.stringify({ found: false })
        if (row.visible)
            _reveal(row)
        return JSON.stringify({ found: true, visible: row.visible, texts: _texts(row, []).map(function (t) {
            return t.text }) })
    }
    function tapUnusedRowButton() {
        var row = _named(tab, 'unusedAppRow')
        _reveal(row)
        var kids = row.children[0].children
        var button = null
        for (var i = 0; i < kids.length; i++)
            if (kids[i].variant === 'text')
                button = kids[i]
        var p = button.mapToItem(null, button.width / 2, button.height / 2)
        _tap(p.x, p.y)
        return JSON.stringify({ tapped: true })
    }

    TestCase { id: tc; when: false; name: 'gestures' }'''

_NETWORK_STAND_IN = r'''
ctx.setContextProperty('Config', config)
from PyQt6.QtCore import pyqtProperty


class NetworkStandIn(QObject):  # what SettingsTab's rows read of Network
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.restricted = bool(args.get('restricted'))
        self.opened = 0

    @pyqtProperty(bool, notify=changed)
    def unusedAppRestricted(self):
        return self.restricted

    @pyqtProperty(bool, notify=changed)
    def backgroundRestricted(self):
        return False

    @pyqtSlot()
    def openUnusedAppSettings(self):
        self.opened += 1


network_stand_in = NetworkStandIn()
ctx.setContextProperty('Network', network_stand_in)
'''

_NETWORK_STEPS = r'''
    if op == 'restrict':
        network_stand_in.restricted = arg
        network_stand_in.changed.emit()
        return settle(0.3)
    if op == 'opened':
        return network_stand_in.opened
    raise SystemExit('unknown step ' + op)'''


class TestTheSettingsRow(unittest.TestCase):
    """K3 (BR-391): the row stays as it was (brief item 6)"""

    @classmethod
    def setUpClass(cls):
        scene = full_log._SCENE
        anchor = "    TestCase { id: tc; when: false; name: 'gestures' }"
        assert scene.count(anchor) == 1
        scene = scene.replace(anchor, _ROW_SCENE_FUNCTIONS)
        driver = full_log._DRIVER
        for old, new in (("ctx.setContextProperty('Config', config)\n", _NETWORK_STAND_IN),
                         ("    raise SystemExit('unknown step ' + op)", _NETWORK_STEPS)):
            assert driver.count(old) == 1, old
            driver = driver.replace(old, new)
        cls.driver = driver
        cls.tmp = tempfile.mkdtemp(prefix='unused-app-scene-')
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        cls.m3 = os.path.join(cls.tmp, 'electrum', 'gui', 'qml', 'components_m3')
        shutil.copytree(M3, cls.m3)
        shutil.copytree(ICONS, os.path.join(cls.tmp, 'electrum', 'gui', 'icons', 'm3'))
        shutil.copytree(os.path.join(ROOT, 'electrum', 'gui', 'fonts'), os.path.join(cls.tmp, 'electrum', 'gui', 'fonts'))
        with open(os.path.join(cls.m3, 'main.qml'), 'w', encoding='utf-8') as f:
            f.write(scene)

    def play(self, steps, **args):
        path = tempfile.mkdtemp(prefix='unused-app-data-')
        self.addCleanup(shutil.rmtree, path)
        args = dict(args, steps=steps, path=path)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', self.driver, self.m3, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=240)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        out = json.loads(lines[-1][5:])
        if 'error' in out:
            raise AssertionError('scene did not load: %r' % out['error'])
        return out['results']

    def test_the_row_follows_the_restriction_and_its_button_opens_the_screen(self):
        hidden, _, shown, tapped, opened, _, gone = self.play(
            [['q', ['unusedRow']], ['restrict', True], ['q', ['unusedRow']], ['q', ['tapUnusedRowButton']],
             ['opened', None], ['restrict', False], ['q', ['unusedRow']]], restricted=False)
        self.assertEqual(hidden, {'found': True, 'visible': False, 'texts': []})
        self.assertEqual(shown, {'found': True, 'visible': True, 'texts': [ROW_TEXT, 'Open settings']})
        self.assertEqual(tapped, {'tapped': True})
        self.assertEqual(opened, 1)
        self.assertEqual(gone, {'found': True, 'visible': False, 'texts': []})
