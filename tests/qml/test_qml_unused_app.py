"""Platurum (BR-539, 1.1.1, the owner's variant 2): no window at the start any more; the quiet card «Channel checks in
the background» of the Channels tab, its dot on the tab, «Done» / «The switch is still on» on the way back from the
settings, «Hide» for good. The Settings row of BR-391 stays (TestTheSettingsRow).

- TestNoWindowAtTheStart - linter (§C rule 3: it reads main.qml as text): main.qml's own startupWarningsDone and
  maybeShowRestoreStep, cut from the file and run in a QJSEngine over stand-ins (as BR-26's and BR-259's cells do), with
  a Network that would have asked in 1.1.0 (Android may pause the app, never asked): nothing opens, nothing is
  marked; the restore step still comes when due; the window's function and texts are gone from the file.
- TestTheCard: scenes (offscreen Qt, Material style, Roboto; the driver and the window of test_qml_whats_new_scenes):
  the REAL UnusedAppCard.qml over a Network whose properties and slots are the REAL ones of QENetwork (its functions
  bound to a scene object with the same signal), over the REAL ChannelWatchManager and a REAL SimpleConfig in a
  temporary directory (its config file read back from the disk); only the Java job service is a stand-in (whether
  Android may pause the app, how the phone names the switch, the screen it opens) and the count of watched channels.
  Real touches on the card's buttons.
- TestTheDot: the REAL WalletMainView.qml (its four tabs plain stand-ins, as test_qml_whats_new_scenes) over the same
  Network: the dot of the Channels tab while the card asks and was never seen; opening the tab puts it out for good;
  a card that appears while the tab is open never lights it; leaving the tab ends «Done».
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

from . import test_qml_full_log as full_log
from . import test_qml_whats_new_scenes as wn
from .qt_util import create_qcoreapplication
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
        return True


job = JobService()


class Network(QObject):
    unusedAppRestrictedChanged = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._channel_watch = ChannelWatchManager(sc, job_service=job, context='context')
        self._unused_app_card_opened = False
        self._logger = logging.getLogger('scene.network')

    _unused_app_card = QENetwork._unused_app_card
    unusedAppRestricted = pyqtProperty(bool, QENetwork.__dict__['unusedAppRestricted'].fget,
                                       notify=unusedAppRestrictedChanged)
    unusedAppCard = pyqtProperty(str, QENetwork.__dict__['unusedAppCard'].fget, notify=unusedAppRestrictedChanged)
    unusedAppCardDot = pyqtProperty(bool, QENetwork.__dict__['unusedAppCardDot'].fget,
                                    notify=unusedAppRestrictedChanged)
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
    def openUnusedAppSettingsFromCard(self):
        QENetwork.openUnusedAppSettingsFromCard(self)

    @pyqtSlot()
    def openUnusedAppSettings(self):
        QENetwork.openUnusedAppSettings(self)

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

M = ['q', ['measure']]


class _Scenes(wn._Scenes):

    def play(self, scene, steps, copy='real', **args):
        return _play(self.tmp, self.notes, self.addCleanup, self, scene, steps, copy, **args)


def _play(tmp, default_notes, cleanup, owner, scene, steps, copy='real', **args):
    saved = wn._DRIVER
    wn._DRIVER = _DRIVER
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
